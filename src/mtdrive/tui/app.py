"""Full-screen adapter for MTDrive's account, file and queue services."""

import asyncio
import logging
from functools import partial
from sqlite3 import Error as DatabaseError

from rich.cells import cell_len
from rich.filesize import decimal
from rich.text import Text
from textual.app import App, ComposeResult, SystemCommand
from textual.binding import Binding
from textual.containers import Horizontal, HorizontalScroll, Vertical
from textual.widgets import Button, DataTable, Footer, OptionList, ProgressBar, Static

from ..core import account, channel, shared, storage, sync, transfer_queue
from .dialogs import Prompt
from .navigation import LABELS, PAGES, QUEUE_KINDS, SHARED_FILES, SORTS
from .operations import Operations
from .sync_monitor import SyncMonitor
from .themes import install_themes, text_colors


class CoreWarnings(logging.Handler):
    """Keep warnings from completed operations visible without printing over the UI."""

    def __init__(self, app):
        super().__init__(logging.WARNING)
        self.app = app

    def emit(self, record):
        self.app.notify(record.getMessage(), severity="warning", markup=False, timeout=8)


class DriveFooter(Footer):
    """Keep complete shortcut labels as the available width decreases."""

    def compose(self) -> ComposeResult:
        for item in super().compose():
            key = getattr(item, "key", None)
            if key in ("escape", "u", "d", "slash", "t"):
                item.add_class("key-" + key)
            yield item


class MTDrive(App):
    TITLE = "MTDrive"
    CSS_PATH = "drive.tcss"
    BINDINGS = [
        ("u", "do('upload')", "Upload"),
        ("d", "do('download')", "Download"),
        ("slash", "do('search')", "Search"),
        ("t", "change_theme", "Theme"),
        Binding("r", "reload", "Refresh", show=False),
        ("question_mark", "help", "Help"),
        Binding("ctrl+c", "stop", "Stop", priority=True),
        ("q", "quit", "Quit"),
        Binding("s", "do('merge')", "Sync", show=False),
        Binding("b", "do('backup')", "Back up", show=False),
        Binding("space", "mark", "Mark", show=False),
        Binding("delete", "delete", "Delete", show=False),
        ("escape", "back", "Menu"),
    ]

    def __init__(self):
        super().__init__()
        install_themes(self)
        self.page = "Dashboard"
        self.owner = None
        self.selected_channel = None
        self.shared_drive = None
        self.discovered = []
        self.search = ""
        self.order = "Newest"
        self.marked: set[str] = set()
        self.rows = []
        self.snapshots = []
        self.sync_result = None
        self.connections = storage.DEFAULT_WORKERS
        self.operation = None
        self.stop_worker = None
        self.transferring = False
        self.ops = Operations(self)
        self.monitor = SyncMonitor()
        self.warning_handler = CoreWarnings(self)

    def get_css_variables(self):
        variables = super().get_css_variables()
        variables.update(text_colors(
            variables, self.current_theme.ansi, self.no_color,
            high_contrast=self.theme == "high-contrast",
        ))
        return variables

    def compose(self) -> ComposeResult:
        with Horizontal(id="top"):
            yield Static("  ◢◤  MTDrive", id="brand")
            yield Static(id="breadcrumb", markup=False)
            yield self.monitor
            yield Static(id="identity", markup=False)
        with Horizontal(id="body"):
            icons = ("▦", "◇", "#", "◈", "↑", "↓", "≡", "◫", "↻", "◎", "⚙")
            yield OptionList(*(f"{icon}  {'Shared' if page == 'Shared Drives' else page}" for icon, page in zip(icons, PAGES, strict=True)), id="menu")
            with Vertical(id="pane"):
                with Horizontal(id="welcome"):
                    yield Static("   ▄▄▄▄▄▄▄   \n  ▟███████▙  \n  ▌ ▬▬  • ▐  \n  ▀▀▀▀▀▀▀▀▀  ", id="logo")
                    yield Static(id="greeting", markup=False)
                yield Static(id="title", markup=False)
                yield Static(id="summary", markup=False)
                with HorizontalScroll(id="tools"):
                    for key in dict.fromkeys(k for actions in (*PAGES.values(), SHARED_FILES) for k in actions):
                        yield Button(
                            LABELS.get(key, key.capitalize()), id=f"do-{key}", compact=True,
                            variant="error" if key in {"delete", "logout", "remove"} else "default",
                        )
                yield DataTable(id="items", cursor_type="row", zebra_stripes=False)
                yield Static(id="empty", markup=False)
        yield Static("Ready  ·  Press ? for shortcuts", id="activity", markup=False)
        yield ProgressBar(id="progress", show_eta=False)
        yield DriveFooter()

    async def run_async(self, **kwargs):
        loop = asyncio.get_running_loop()
        previous = loop.get_task_factory()
        try:
            return await super().run_async(**kwargs)
        finally:
            loop.set_task_factory(previous)

    def on_unmount(self):
        logging.getLogger("mtdrive.core").removeHandler(self.warning_handler)
        self.warning_handler.close()

    def on_mount(self):
        # Textual.run_async enables eager tasks on Python 3.12+. Telethon starts
        # its send/receive tasks before setting its connected flag. Defer them
        # to the next loop turn so they don't both exit during connect().
        loop = asyncio.get_running_loop()
        if loop.get_task_factory() is asyncio.eager_task_factory:
            loop.set_task_factory(None)
        logging.getLogger("mtdrive.core").addHandler(self.warning_handler)
        self.menu = self.query_one("#menu", OptionList)
        self.table = self.query_one("#items", DataTable)
        self.bar = self.query_one(ProgressBar)
        self.activity_line = self.query_one("#activity", Static)
        self.bar.display = False
        self.update_layout(self.size)
        self.go("Dashboard", focus=False)
        self.menu.focus()

    def on_resize(self, event):
        self.update_layout(event.size)

    def update_layout(self, size):
        self.set_class(size.height < 28 or size.width < 88, "compact")
        self.set_class(size.width < 90, "trim-footer")
        self.set_class(size.width < 80, "brief-footer")
        self.set_class(size.width < 58, "minimal-footer")
        self.set_class(size.width < 39, "micro")
        self.set_class(size.width < 62, "narrow")
        self.set_class(size.width < 45, "tiny")
        self.set_class(size.height < 17, "short")
        self.set_class(size.height < 11, "shallow")
        self.set_class(size.height < 23 or size.width < 70, "small")

    def action_change_theme(self):
        self.action_do("theme")

    @property
    def actions(self):
        if self.shared_drive:
            return SHARED_FILES
        return PAGES[self.page]

    def close_shared(self):
        self.shared_drive = None
        self.search = ""
        self.marked.clear()

    def get_system_commands(self, screen):
        yield from super().get_system_commands(screen)
        for page in PAGES:
            yield SystemCommand(f"Open {page}", "Go to section", partial(self.go, page))
        if self.busy and "stop" not in self.actions:
            yield SystemCommand("Stop", "Interrupt current operation", self.action_stop)
        for key in self.actions:
            if key == "theme":
                continue
            yield SystemCommand(
                LABELS.get(key, key.capitalize()), self.page, partial(self.action_do, key)
            )

    def go(self, page: str, *, focus: bool = True):
        same_page = self.page == page
        if not same_page and "Shared Drives" in (page, self.page):
            self.close_shared()
        self.page = page
        self.menu.highlighted = list(PAGES).index(page)
        self.query_one("#tools").scroll_home(animate=False)
        if page != "My Drive" and not self.shared_drive:
            self.marked.clear()
        self.action_reload(preserve_selection=same_page)
        if focus:
            if self.rows:
                self.table.focus()
            else:
                self.query_one("#do-" + self.actions[0]).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected):
        if event.option_list is self.menu:
            self.go(list(PAGES)[event.option_index])

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id and event.button.id.startswith("do-"):
            self.action_do(event.button.id[3:])

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        if event.data_table is not self.table:
            return
        action = {
            "Dashboard": "drive", "My Drive": "details", "Channels": "open",
            "Accounts": "switch", "Backup": "restore", "Sync": "status",
        }.get(self.page)
        if self.page == "Shared Drives":
            action = "details" if self.shared_drive else "connect"
        if self.page in QUEUE_KINDS:
            job = self.current()
            self.push_screen(Prompt(
                f"{job.kind.title()} · Job #{job.id}",
                f"{job.path}\n\nFile ID · {job.file_id}\nWorkers · {job.workers}",
                accept="Close",
            ))
            return
        if self.page == "Settings":
            action = self.current()
        if action:
            self.action_do(action)

    def action_back(self):
        if self.ops.signing_in and self.busy and not self.operation.is_cancelled:
            self.operation.cancel()
            return
        if (self.page == "My Drive" or self.shared_drive) and (self.search or self.marked):
            self.search = ""
            self.marked.clear()
            self.action_reload()
        elif self.shared_drive:
            self.close_shared()
            self.go("Shared Drives")
        else:
            self.menu.focus()

    def current(self):
        if not self.rows or self.table.cursor_row >= len(self.rows):
            raise ValueError("Select a row first.")
        return self.rows[self.table.cursor_row]

    def selection(self):
        if self.page not in ("Dashboard", "My Drive") and not self.shared_drive:
            raise ValueError("Choose files in My Drive first.")
        if not self.marked:
            return [self.current()]
        return [row for row in self.rows if row.file_id in self.marked]

    def action_mark(self):
        if (self.page == "My Drive" or self.shared_drive) and self.rows and self.table.has_focus:
            file = self.current()
            self.marked.symmetric_difference_update({file.file_id})
            cursor = self.table.cursor_row
            self.action_reload()
            self.table.move_cursor(row=min(cursor + 1, len(self.rows) - 1))

    def action_delete(self):
        if self.page in ("My Drive", "Channels"):
            self.action_do("delete")
        elif self.page in QUEUE_KINDS:
            self.action_do("remove")

    def activity(self, message: str):
        if self.activity_line.is_attached:
            self.activity_line.update(message)
            self.activity_line.tooltip = Text(message)

    def action_reload(self, *, preserve_selection: bool = True):
        """Refresh local data only. Remote views are populated by explicit actions."""
        if not hasattr(self, "table") or not self.table.is_attached:
            return
        cursor = self.table.cursor_row if preserve_selection else 0
        selected = self.rows[cursor] if preserve_selection and cursor < len(self.rows) else None
        try:
            owner, profiles = account.get_account_status()
            owner_changed = owner != self.owner
            if owner_changed:
                cursor, selected = 0, None
                self.owner, self.selected_channel = owner, None
                self.discovered = []
                self.shared_drive = None
                self.search, self.marked, self.snapshots, self.sync_result = "", set(), [], None
            drives = shared.connections() if owner else []
            if self.shared_drive and not any(d.channel_id == self.shared_drive for d in drives):
                self.close_shared()
            self.monitor.configure(owner, any(not d.publishing for d in drives))
            channels = channel.list_channels() if owner else []
            if not any(c.channel_id == self.selected_channel for c in channels):
                self.selected_channel = next((c.channel_id for c in channels if c.is_default), None)
                self.marked.clear()
            self.query_one("#breadcrumb", Static).update(f"  /  {self.page}")
            self.query_one("#identity", Static).update(f"●  {owner}" if owner else "○  Offline")
            self.set_class(self.page == "Dashboard", "dashboard")
            profile = next((p for p in profiles if p.account_id == owner), None)
            name = profile.first_name if profile else None
            greeting = f"Welcome back, {name}" if name else "Welcome to MTDrive"
            hint = "U  Upload    /  Search    T  Theme" if owner else "Add an account to get started"
            welcome = Text(greeting, style="bold", overflow="ellipsis", no_wrap=True)
            welcome.append("\n" + hint, style="not bold")
            self.query_one("#greeting", Static).update(welcome)
            # Shared buttons are mounted once. Match visual and Tab order to
            # the current page, including the nested shared drive toolbar.
            tools = self.query_one("#tools")
            for index, key in enumerate(self.actions):
                button = tools.query_one("#do-" + key)
                if tools.children[index] is not button:
                    tools.move_child(button, before=index)
            for button in tools.query(Button):
                button.display = button.id[3:] in self.actions or (
                    button.id == "do-stop" and self.busy
                )
            self.table.clear(columns=True)
            self.rows = []
            self.render_page(profiles, channels, drives)
            self.table.display = bool(self.rows)
            self.query_one("#empty").display = not self.rows
            if self.rows:
                row = min(cursor, len(self.rows) - 1)
                if self.page == "Accounts" and (owner_changed or not preserve_selection):
                    row = next(
                        (i for i, user in enumerate(self.rows) if user.account_id == owner), 0
                    )
                elif selected in self.rows:
                    row = self.rows.index(selected)
                self.table.move_cursor(row=row, animate=False)
        except (OSError, ValueError, RuntimeError, DatabaseError) as exc:
            self.rows = []
            self.table.clear(columns=True)
            self.table.display = False
            empty = self.query_one("#empty", Static)
            empty.update("Could not load this view. Press R to retry.")
            empty.display = True
            self.notify(str(exc), severity="error", markup=False)

    def render_page(self, profiles, channels, drives):
        headers = ()
        cells_by_row = []

        def add_row(value, *cells):
            self.rows.append(value)
            cells_by_row.append(tuple(Text(str(cell), no_wrap=True) for cell in cells))

        page, owner = self.page, self.owner
        chosen = None
        empty = "No entries yet."
        summary = ""
        if not owner and page not in ("Accounts", "Settings"):
            summary = "No account connected"
            empty = "Choose Accounts → Add account to sign in."
        elif page in ("Dashboard", "My Drive"):
            chosen = next((c for c in channels if c.channel_id == self.selected_channel), None)
            if page == "Dashboard":
                total, size = storage.file_totals()
                pending = len(transfer_queue.list_pending(owner))
                summary = (
                    f"Account totals · Files {total} · {decimal(size)} · "
                    f"Channels {len(channels)} · Pending {pending}"
                )
            else:
                summary = f"Sort: {self.order}"
                if self.search:
                    summary += f"  ·  Search: {self.search}"
            if chosen:
                if page == "Dashboard":
                    _, files = storage.list_files(chosen.channel_id, 8)
                else:
                    _, files = storage.list_files(chosen.channel_id, sort=SORTS[self.order])
                    term = self.search.casefold()
                    files = [f for f in files if term in f.filename.casefold() or term in f.file_id.casefold()]
                    self.marked.intersection_update(f.file_id for f in files)
                    summary = f"{len(self.marked)} selected  ·  {summary}"
                headers = ("File", "Size", "Parts", "Saved (UTC)")
                for file in files:
                    mark = "✓ " if file.file_id in self.marked else ""
                    add_row(file, mark + file.filename, decimal(file.size_bytes),
                                 file.total_parts, file.created_at)
                if page == "My Drive" and self.search:
                    empty = "No matching files."
                elif page == "Dashboard" and total:
                    empty = "This channel is empty. Open Channels to browse your other files."
                else:
                    empty = "No files in this channel. Press U to upload."
            else:
                empty = "Initialize storage or open a saved channel in Channels."
        elif page == "Shared Drives":
            if self.shared_drive:
                drive, files = shared.list_files(self.shared_drive, search=self.search, sort=SORTS[self.order])
                self.marked.intersection_update(f.file_id for f in files)
                summary = f"Read only · {self.order} · {len(self.marked)} selected · Revision {drive.revision}"
                if self.search:
                    summary += f" · Search: {self.search}"
                headers = ("File", "Size", "Parts", "Saved (UTC)")
                for file in files:
                    mark = "✓ " if file.file_id in self.marked else ""
                    add_row(file, mark + file.filename, decimal(file.size_bytes),
                                 file.total_parts, file.created_at)
                empty = "No matching files." if self.search else "This shared drive is empty."
            else:
                summary = "Discover private channels · Enter to connect or open"
                headers = ("Drive", "Channel ID", "Access", "Files")
                connected = {d.channel_id for d in drives if not d.publishing}
                for drive in drives:
                    if not drive.publishing:
                        add_row(drive, drive.name, drive.channel_id, "Read only", drive.count)
                for drive in self.discovered:
                    if drive.channel_id not in connected:
                        add_row(drive, drive.name, drive.channel_id, "Available", "—")
                empty = "Join a shared channel in Telegram, then choose Discover."
        elif page == "Channels":
            summary = "Open to browse  ·  Set default for future transfers"
            publishing = {d.channel_id for d in drives if d.publishing}
            headers = ("Channel", "ID", "Default", "Publishing here")
            for item in channels:
                add_row(item, item.name, item.channel_id, "Yes" if item.is_default else "",
                             "On" if item.channel_id in publishing else "—")
        elif page in QUEUE_KINDS:
            summary = "Pending transfers  ·  Enter for full path and file ID"
            headers = ("Job", "Type", "Path", "Workers")
            for job in transfer_queue.list_pending(owner, kind=QUEUE_KINDS[page]):
                add_row(job, job.id, "Shared download" if job.drive_id else job.kind, job.path, job.workers)
            empty = "No pending transfers."
        elif page == "Accounts":
            summary = "Select a row and press Enter or Switch"
            headers = ("Name", "ID", "Username", "Active")
            for user in profiles:
                add_row(user, user.first_name or "—", user.account_id,
                             user.username or "—", "Yes" if user.account_id == owner else "")
            empty = "Add an account to get started."
        elif page == "Backup":
            summary = "Private snapshots  ·  backup_mtdrive"
            headers = ("Message", "Captured (UTC)")
            for message, date in self.snapshots:
                add_row(message, message, date)
            empty = "Choose List backups to load available snapshots."
        elif page == "Sync":
            summary = "Check status before resolving conflicts."
            empty = "No comparison loaded."
            if result := self.sync_result:
                summary = f"Revision {result.revision}  ·  Outgoing {result.outgoing}  ·  Incoming {result.incoming}"
                headers = ("Conflicts",)
                for conflict in result.conflicts:
                    add_row(conflict, conflict)
                empty = "No conflicts reported."
            if self.monitor.last_sync:
                summary += f"  ·  Last merge {self.monitor.last_sync}"
        elif page == "Settings":
            summary = "Appearance is saved on this device. Workers apply to this session."
            headers = ("Preference", "Current value")
            add_row("theme", "Theme", self.theme.title())
            add_row("connections", "Workers per document", self.connections)
            auto = ("On · startup + every 5 min" if self.monitor.enabled else "Off") if owner else "Sign in first"
            add_row("automatic", "Auto sync on this device", auto)
        # Set final widths before the first paint. A dialog can uncover the
        # table before Textual's idle-time auto-sizing has measured the rows.
        for index, header in enumerate(headers):
            width = max((row[index].cell_len for row in cells_by_row), default=0)
            self.table.add_column(header, width=max(cell_len(header), width))
        self.table.add_rows(cells_by_row)

        title = f"Shared Drives  /  {drive.name}" if self.shared_drive else page
        if chosen:
            title = ("Recent files" if page == "Dashboard" else "My Drive") + "  /  " + chosen.name
        heading = self.query_one("#title", Static)
        heading.update(Text(title, no_wrap=True, overflow="ellipsis"))
        heading.tooltip = Text(title)
        description = self.query_one("#summary", Static)
        description.update(summary)
        description.tooltip = Text(summary)
        self.query_one("#empty", Static).update(empty)

    def action_help(self):
        self.push_screen(Prompt(
            "Keyboard shortcuts",
            "↑ ↓  Move     Enter  Open / inspect     Tab  Focus next\n"
            "Esc  Clear selection or focus menu     Ctrl+P  Commands\n"
            "Space  Mark files     /  Search     U  Upload     D  Download\n"
            "Delete  Preview removal     R  Refresh local data\n"
            "S  Merge sync     B  Back up     T  Theme     Q  Quit\n\n"
            "Ctrl+C  Stop current task     Ctrl+Q  Quit from any screen",
            accept="Close",
        ))

    def action_do(self, key: str):
        if self.page == "Shared Drives" and key in ("upload", "delete"):
            self.notify("Shared drives are read-only.")
        elif key == "drive":
            self.go("My Drive")
        elif key == "stop":
            self.action_stop()
        elif self.busy:
            if self.ops.signing_in:
                self.notify("Adding account. Press Esc to cancel.", severity="warning")
                return
            task = "Transfer" if self.transferring else self.operation.name
            self.notify(f"{task} in progress. Press Ctrl+C to stop.", severity="warning")
        else:
            self.operation = self.run_worker(
                self.ops.execute(key, self.owner), name=LABELS.get(key, key.capitalize())
            )

    @property
    def busy(self):
        return self.operation is not None and not self.operation.is_finished

    def on_worker_state_changed(self, event):
        if event.worker is self.operation:
            self.query_one("#do-stop").display = self.busy or "stop" in self.actions

    def action_stop(self, quit_after=False):
        if not self.busy:
            if quit_after:
                self.exit()
            else:
                self.notify("No operation is running.")
        elif self.stop_worker is None or self.stop_worker.is_finished:
            self.stop_worker = self.run_worker(self.ops.stop(self.operation, quit_after))

    def action_quit(self):
        self.action_stop(quit_after=True)
