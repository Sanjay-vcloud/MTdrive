"""Schedule opt-in merges on the interactive app's single operation worker."""

import asyncio
from datetime import datetime
from time import monotonic

from rich.text import Text
from textual.widgets import Static

from ..core import account, shared, sync

INTERVAL = 300
TIMEOUT = 90


class SyncMonitor(Static):
    def __init__(self):
        super().__init__("", id="sync-state", markup=False)
        self.account_id = None
        self.enabled = False
        self.has_drives = False
        self.refresh_due = 0.0
        self.due = 0.0
        self.last_sync = None

    def on_mount(self):
        # A deferred check can run promptly after a dialog or transfer closes.
        self.set_interval(5, self.tick)

    def configure(self, owner, has_drives=False):
        if owner != self.account_id or self.has_drives != has_drives:
            self.has_drives = has_drives
            self.refresh_due = 0 if owner != self.account_id else monotonic() + INTERVAL
            if has_drives:
                self.call_after_refresh(self.tick)
        enabled = bool(owner and sync.is_automatic())
        if (owner, enabled) == (self.account_id, self.enabled):
            return
        self.account_id, self.enabled = owner, enabled
        self.last_sync = None
        self.show_state("Auto ready" if enabled else "Auto off" if owner else "")
        self.due = 0
        if enabled:
            self.call_after_refresh(self.tick)

    def show_state(self, label, *, warning=False, detail=None):
        self.set_class(warning, "attention")
        self.update(label)
        self.tooltip = Text(detail or ("Auto sync on" if self.enabled else "Auto sync off"))

    def tick(self):
        app = self.app
        if app.busy or app.screen is not self.screen or not app.is_running:
            return
        if self.enabled and monotonic() >= self.due:
            self.due = monotonic() + INTERVAL
            app.operation = app.run_worker(self.run_merge(self.account_id), name="Auto sync")
        elif self.has_drives and monotonic() >= self.refresh_due:
            self.refresh_due = monotonic() + INTERVAL
            app.operation = app.run_worker(self.refresh_shared(self.account_id), name="Shared drives")

    async def refresh_shared(self, owner):
        try:
            if account.get_account_status()[0] == owner:
                async with asyncio.timeout(TIMEOUT):
                    await shared.refresh_all(owner)
        except Exception as exc:
            self.app.notify(f"Shared drive refresh failed · {exc or 'Timeout'}",
                            severity="warning", markup=False)
        finally:
            self.app.action_reload()

    async def run_merge(self, owner):
        app = self.app
        try:
            if account.get_account_status()[0] != owner or not sync.is_automatic():
                return
            with sync.observe(self.report):
                async with asyncio.timeout(TIMEOUT):
                    await sync.synchronize()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self.account_id == owner:
                detail = str(exc) or "Timed out. Check your connection."
                self.failed(exc, detail)
                app.notify(f"Auto sync · {detail}", severity="warning", markup=False)
        finally:
            app.action_reload()

    def failed(self, exc, detail):
        if isinstance(exc, sync.SyncConflict):
            self.app.sync_result = exc.result
            self.show_state("Conflict", warning=True, detail="Open Sync → Resolve")
        else:
            self.app.sync_result = None
            self.show_state("Sync failed", warning=True, detail=detail)

    def report(self, owner, mode, outcome):
        if owner != self.account_id:
            return
        if outcome is None:
            self.show_state("Checking…" if mode == "status" else "Syncing…")
            return
        if mode == "sync":
            self.due = monotonic() + INTERVAL
        if isinstance(outcome, asyncio.CancelledError):
            self.show_state("Sync stopped")
        elif isinstance(outcome, BaseException):
            self.failed(outcome, str(outcome))
        else:
            self.app.sync_result = outcome
            if outcome.conflicts:
                self.show_state("Conflict", warning=True, detail="Open Sync → Resolve")
            elif mode == "status":
                self.show_state("Pending" if outcome.incoming or outcome.outgoing else "Up to date")
            elif mode == "sync":
                self.last_sync = datetime.now().strftime("%H:%M")
                self.show_state(f"Synced {self.last_sync}")
            else:
                self.show_state("Pulled" if mode == "pull" else "Pushed")
