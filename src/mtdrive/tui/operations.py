"""Interactive actions run in Textual workers, separate from navigation."""

import asyncio
from contextlib import aclosing, contextmanager
from functools import partial
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

from rich.filesize import decimal
from telethon.errors import SessionPasswordNeededError
from textual.worker import WorkerCancelled

from ..core import account, backup, channel, shared, storage, sync, transfer_queue
from ..core.telegram_client import login_step
from .dialogs import Picker, Prompt, TransferChoice
from .themes import ThemePicker, save_theme
from .navigation import QUEUE_KINDS, SORTS

if TYPE_CHECKING:
    from .app import MTDrive


class Dismissed(Exception):
    """The user dismissed a modal before committing an action."""


class Operations:
    def __init__(self, app: "MTDrive"):
        self.app = app
        self.owner: int | None = None
        self.signing_in = False
        self.dialog = None
        self.stop_prompt = asyncio.Lock()

    def verify_owner(self):
        if account.get_account_status()[0] != self.owner:
            raise ValueError("Active account changed. Refresh and retry.")

    async def ask(self, dialog):
        # A network step may finish while the user is deciding whether to stop.
        async with self.stop_prompt:
            self.dialog = dialog
            try:
                result = await self.app.push_screen_wait(dialog)
            finally:
                self.dialog = None
        if result is None:
            raise Dismissed
        self.verify_owner()
        return result

    async def confirm(self, title, message, accept):
        await self.ask(Prompt(title, message, danger=True, accept=accept))

    async def login(self, client, *, phone: str):
        self.app.activity("Requesting a Telegram code… · Esc to cancel")
        async with login_step("code request"):
            sent = await client.send_code_request(phone)
        code = await self.ask(Prompt("Verification code", value="", secret=True))
        self.app.activity("Checking verification code… · Esc to cancel")
        try:
            async with login_step("code verification"):
                await client.sign_in(phone, code.strip(), phone_code_hash=sent.phone_code_hash)
        except SessionPasswordNeededError:
            password = await self.ask(Prompt("Two-step verification password", value="", secret=True))
            self.app.activity("Checking password… · Esc to cancel")
            async with login_step("password verification"):
                await client.sign_in(password=password)
        self.app.activity("Verifying account… · Esc to cancel")

    async def stop(self, worker, quit_after=False):
        app = self.app
        if worker is not app.operation:
            return
        if self.dialog is not None and app.screen is self.dialog:
            # Dismiss normally so the worker unwinds without leaving a modal.
            self.dialog.dismiss(None)
        elif not worker.is_finished and not worker.is_cancelled:
            async with self.stop_prompt:
                transfer = app.transferring
                ok = await app.push_screen_wait(Prompt(
                    "Stop transfer?" if transfer else f"Stop {worker.name}?",
                    "Unfinished jobs remain in the queue." if transfer else
                    "Changes already made locally or on Telegram may remain.",
                    accept="Stop and quit" if quit_after else "Stop", danger=True,
                ))
                if not ok or worker is not app.operation:
                    return
                if not worker.is_finished and not worker.is_cancelled:
                    app.activity("Stopping…")
                    worker.cancel()
        try:
            await worker.wait()
        except WorkerCancelled:
            pass
        if quit_after and worker is app.operation:
            app.exit()

    async def execute(self, key, owner: int | None):
        app = self.app
        self.owner = owner
        try:
            self.verify_owner()
            with sync.observe(app.monitor.report):
                message = await self.perform(key)
            if message:
                app.activity(message)
        except Dismissed:
            app.activity("Cancelled")
        except asyncio.CancelledError:
            if self.signing_in:
                app.activity("Sign-in cancelled")
            elif app.transferring:
                app.activity("Transfer stopped · Unfinished jobs remain pending")
            else:
                app.activity("Cancelled")
            raise
        except Exception as exc:
            # Keep expected I/O, Telegram and input failures inside the session.
            app.activity("Operation failed · " + str(exc))
            app.notify(str(exc), severity="error", markup=False, timeout=7)
        finally:
            self.signing_in = False
            app.bar.display = False
            app.transferring = False
            app.action_reload()

    async def perform(self, key):
        app = self.app
        if key == "theme":
            original = app.theme
            try:
                chosen = await self.ask(ThemePicker())
                save_theme(chosen)
            except BaseException:
                app.theme = original
                raise
            app.theme = chosen
            return f"Theme saved · {chosen.title()}"
        if key == "connections":
            value = await self.ask(Prompt("Workers per document", value=str(app.connections)))
            number = int(value)
            if not 1 <= number <= 2**63 - 1:
                raise ValueError("Use a positive worker count.")
            app.connections = number
            return
        if key == "add":
            phone = await self.ask(Prompt(
                "Telegram phone number", "Include country code.", value=""
            ))
            if not phone.strip():
                raise ValueError("Enter a phone number with country code.")
            self.signing_in = True
            app.activity("Connecting to Telegram… · Esc to cancel")
            name, owner = await account.add_account(partial(self.login, phone=phone.strip()))
            return f"Signed in as {name} ({owner})"
        if key == "switch":
            user = app.current()
            if user.account_id == self.owner:
                return f"Account {user.account_id} is already active."
            account.select_saved_account(user.account_id)
            return f"Switched to {user.first_name or 'account'} ({user.account_id})"
        if key == "logout":
            user = app.current()
            await self.confirm("Log out?", f"Revoke the session for {user.account_id}?", "Log out")
            await account.logout_account(user.account_id)
            return f"Logged out of {user.account_id}"

        owner = channel.require_active_account()
        if key == "share":
            selected = app.current()
            enabled = any(d.channel_id == selected.channel_id and d.publishing
                          for d in shared.connections())
            if enabled:
                await self.confirm("Disable sharing?", f"{selected.name} · Members still have Telegram history. "
                                   "Remove them in Telegram to revoke access.", "Disable")
            else:
                await self.confirm("Share this channel?", f"{selected.name} ({selected.channel_id})\n"
                                   "All members will see the file index and future updates. "
                                   "Manage invitations in Telegram.", "Enable sharing")
            await shared.publish(selected.channel_id, disable=enabled)
            return "Sharing disabled" if enabled else "Published shared drive · Invite members in Telegram"
        if key == "discover":
            app.activity("Looking for shared channels…")
            found = await shared.discover()
            self.verify_owner()
            app.discovered = found
            return f"Found {len(found)} shared drives"
        if key == "drives":
            app.close_shared()
            app.go("Shared Drives")
            return
        if key in ("connect", "refresh", "disconnect"):
            drive_id = app.shared_drive or app.current().channel_id
            connected = any(d.channel_id == drive_id and not d.publishing for d in shared.connections())
            if key == "disconnect":
                await self.confirm("Disconnect shared drive?", "Remove the local index only. "
                                   "Pending jobs and Telegram membership are unchanged.", "Disconnect")
                shared.disconnect(drive_id)
                app.discovered = []
                return "Disconnected locally"
            if key == "connect" and not connected:
                await self.ask(Prompt("Connect read-only drive?", f"{app.current().name} ({drive_id})\n"
                                      "Cache its file index and refresh every five minutes while open."))
            app.activity("Checking shared drive access…")
            drive = await shared.refresh(drive_id, connect=key == "connect")
            self.verify_owner()
            app.discovered = []
            if app.page == "Shared Drives" and key == "connect":
                app.shared_drive = drive_id
                app.go("Shared Drives")
            return f"{drive.name} · {drive.count} shared files"
        if key == "automatic":
            enabled = not sync.is_automatic()
            if enabled:
                await self.ask(Prompt(
                    "Enable automatic sync?",
                    "Merge metadata now, at startup, after changes and every 5 minutes while open. Uses backup_mtdrive.",
                    accept="Enable",
                ))
            sync.set_automatic(enabled)
            return "Automatic sync enabled" if enabled else "Automatic sync disabled"
        if key == "open":
            app.selected_channel = app.current().channel_id
            app.search = ""
            app.go("My Drive")
            return
        if key in ("create", "init"):
            if key == "init":
                selected = await channel.initialize_storage()
            else:
                title = await self.ask(Prompt("New private channel", value=""))
                selected = await channel.create_channel(title)
            app.selected_channel = selected.channel_id
            app.search = ""
            app.go("My Drive")
            return f"Opened {selected.name}"
        if key == "default":
            selected = app.current()
            await channel.set_default_channel(selected.channel_id)
            app.selected_channel = selected.channel_id
            return f"Default channel: {selected.name}"
        if key == "delete" and app.page == "Channels":
            selected = app.current()
            _, files = storage.list_files(selected.channel_id)
            await self.confirm(
                "Delete entire Telegram channel?",
                f"{selected.name} ({selected.channel_id})\n{len(files)} indexed files. "
                "All messages will be deleted, including unindexed documents. This cannot be undone.",
                "Delete channel",
            )
            await channel.delete_channel(selected.channel_id)
            return f"Deleted {selected.name}"
        if key == "search":
            term = await self.ask(Prompt("Find by filename or ID", "Leave empty to clear.", value=app.search))
            app.marked.clear()
            app.search = term.strip()
            app.go("Shared Drives" if app.shared_drive else "My Drive")
            return
        if key == "sort":
            options = list(SORTS)
            app.order = options[(options.index(app.order) + 1) % len(options)]
            return
        if key == "details":
            file = app.current()
            await self.ask(Prompt(
                "File details",
                f"{file.filename}\n{file.file_id}\n{file.size_bytes:,} bytes · {file.total_parts} parts"
                f"\nSaved {file.created_at} UTC", accept="Close",
            ))
            return
        if key == "delete":
            ids = [file.file_id for file in app.selection()]
            selected, targets = storage.preview_deletion(ids, channel_id=app.selected_channel)
            names = "\n".join(f"{item.filename} · {item.file_id}" for item in targets)
            await self.confirm(
                f"Delete {len(ids)} file(s)?",
                f"Telegram documents will be permanently removed from {selected.name}.\n{names}", "Delete",
            )
            async with aclosing(storage.delete_files(ids, channel_id=selected.channel_id)) as results:
                async for file_id in results:
                    app.marked.discard(file_id)
            return f"Deleted {len(ids)} file(s)"
        if key in ("upload", "download"):
            return await self.transfer(owner, key)
        if key == "start":
            return await self.run_queue(owner, kind=QUEUE_KINDS[app.page])
        if key == "remove":
            job = app.current()
            await self.confirm(f"Remove job #{job.id}?", f"{job.kind} · {job.path}", "Remove")
            transfer_queue.remove_item(owner, job.id, kind=job.kind)
            return f"Removed job #{job.id}"
        if key in ("backup", "global"):
            if key == "global":
                await self.confirm(
                    "Include global registry?",
                    "The active account will receive profiles for all local accounts.", "Include global",
                )
            app.activity("Creating SQLite snapshots…")
            result = await backup.backup(include_global=key == "global")
            app.snapshots = []
            return "Backed up " + ", ".join(result.documents)
        if key == "snapshots":
            app.activity("Loading snapshots…")
            snapshots = await sync.list_backups()
            self.verify_owner()
            app.snapshots = snapshots
            return f"{len(snapshots)} metadata backups"
        if key == "restore":
            message = app.current()
            await self.confirm(
                f"Replace index from message {message}?",
                "Existing metadata will be saved locally first. Review pending jobs after restore.",
                "Restore",
            )
            result = await sync.restore(message_id=message, replace=True)
            app.selected_channel = app.sync_result = None
            app.search = ""
            if result.safety_copy:
                app.notify(f"Previous index: {result.safety_copy}", markup=False)
            return f"Restored {result.files} files and {result.channels} channels"
        if key in ("merge", "pull", "push", "status", "resolve"):
            prefer = None
            if key == "resolve":
                comparison = await sync.synchronize("status")
                self.verify_owner()
                app.sync_result = comparison
                if not comparison.conflicts:
                    return "No conflicts to resolve"
                value = await self.ask(Prompt(
                    "Resolve all conflicts",
                    "\n".join(comparison.conflicts) + "\nType local or remote to choose a side.",
                    value="",
                ))
                prefer = value.strip().lower()
                if prefer not in ("local", "remote"):
                    raise ValueError("Choose local or remote.")
                await self.confirm("Resolve conflicts?", f"Prefer {prefer} for all conflicts.", "Merge")
            app.activity("Comparing indexes…")
            mode = "sync" if key in ("merge", "resolve") else key
            result = await sync.synchronize(mode, prefer=prefer)
            if app.owner == self.owner:
                app.sync_result = result
            return f"Revision {result.revision} · Outgoing {result.outgoing} · Incoming {result.incoming}"
        raise ValueError("Unknown action.")

    async def transfer(self, owner, kind):
        app = self.app
        upload = kind == "upload"
        if upload and app.selected_channel is None:
            raise ValueError("Initialize or open a channel before uploading.")
        drive_id = app.shared_drive
        files = [] if upload else app.selection()
        paths = await self.ask(Picker(folders=not upload))
        if upload:
            for path in paths:
                storage.validate_upload_source(path)
            selected = next(
                (c for c in channel.list_channels() if c.channel_id == app.selected_channel), None
            )
            if selected is None:
                raise ValueError("The selected channel is no longer available.")
            description = f"{len(paths)} file(s) → {selected.name} ({selected.channel_id})"
        else:
            destinations = [
                storage.resolve_download_destination(f.filename, paths / Path(f.filename).name)
                for f in files
            ]
            if len(set(destinations)) != len(files):
                raise ValueError("Duplicate filenames. Download separately to different folders.")
            description = f"{len(files)} file(s) → {paths}"
        choice = await self.ask(TransferChoice(description))
        jobs = set()
        if upload:
            for path in paths:
                jobs.add(transfer_queue.add_upload(
                    owner, path, channel_id=selected.channel_id, workers=app.connections, caption=None
                ))
        else:
            for file, path in zip(files, destinations):
                if drive_id:
                    jobs.add(shared.enqueue(owner, drive_id, file.file_id, output=path, workers=app.connections))
                else:
                    jobs.add(transfer_queue.add_download(
                        owner, file.file_id, output=path, workers=app.connections
                    ))
            app.marked.clear()
        if choice == "later":
            return f"Queued {len(jobs)} transfer(s)"
        return await self.run_queue(owner, item_ids=jobs)

    @contextmanager
    def progress(self, job):
        app = self.app
        app.bar.display = True
        started = None
        last = 0

        def update(phase, done, total):
            nonlocal started, last
            now = monotonic()
            if total and started is None:
                started = now
            waiting = phase == storage.TransferPhase.WAIT
            if not waiting and total and done != total and now - last < 0.1:
                return
            last = now
            app.bar.update(total=total, progress=done)
            status = "Waiting for Telegram" if waiting else phase.value.capitalize()
            label = f"#{job.id} · {status} · {Path(job.path).name}"
            if total:
                speed = done / max(now - started, 0.01)
                label += f" · {decimal(done)} / {decimal(total)} · {decimal(speed)}/s"
            app.activity(label)

        yield update

    async def run_queue(self, owner, **selection):
        self.app.transferring = True
        count = 0
        jobs = transfer_queue.run_pending(owner, progress=self.progress, **selection)
        async with aclosing(jobs):
            async for job, result in jobs:
                count += 1
                self.app.notify(f"#{job.id} complete · {result}", markup=False)
                self.app.action_reload()
        return f"{count} transfer(s) completed" if count else "No pending transfers"
