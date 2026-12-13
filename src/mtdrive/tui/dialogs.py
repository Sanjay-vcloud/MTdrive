"""Keyboard and mouse dialogs. Escape always dismisses without accepting."""

from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.coordinate import Coordinate
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Input, Label, Static

from ..core.storage import filename_key


class Dialog(ModalScreen):
    BINDINGS = [("escape", "cancel", "Cancel")]

    def action_cancel(self) -> None:
        self.dismiss(None)


class Prompt(Dialog):
    def __init__(
        self, title: str, message: str = "", *, value: str | None = None,
        secret: bool = False, accept: str = "Continue", danger: bool = False,
    ):
        super().__init__()
        self.heading, self.message = title, message
        self.value, self.secret = value, secret
        self.accept, self.danger = accept, danger

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.heading, classes="heading", markup=False)
            if self.message:
                with VerticalScroll(classes="details"):
                    yield Static(self.message, markup=False)
            if self.value is not None:
                yield Input(value=self.value, password=self.secret, id="answer")
            with Horizontal(classes="actions"):
                if self.accept != "Close":
                    yield Button("Cancel", id="cancel")
                yield Button(
                    self.accept, id="accept", variant="error" if self.danger else "primary"
                )

    def on_mount(self):
        if self.value is not None:
            self.query_one("#answer").focus()
        else:
            self.query_one("#accept" if self.accept == "Close" else "#cancel").focus()

    def on_input_submitted(self):
        self.submit()

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "accept":
            self.submit()
        else:
            self.action_cancel()

    def submit(self):
        self.dismiss(True if self.value is None else self.query_one(Input).value)


class FolderInput(Input):
    """Keep the directory name visible when a long path no longer fits."""

    def reveal_folder(self):
        if not self.has_focus:
            self.scroll_to(x=self.max_scroll_x, animate=False, immediate=True, force=True)

    def on_resize(self):
        self.call_after_refresh(self.reveal_folder)


class Picker(Dialog):
    """Select multiple upload files or one destination directory."""

    BINDINGS = [
        ("space", "mark", "Mark"),
        ("backspace", "parent", "Parent"),
    ]

    def __init__(self, *, folders: bool = False):
        super().__init__()
        self.folders = folders
        self.folder = Path.cwd()
        self.paths: list[Path] = []
        self.marked: set[Path] = set()

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog picker"):
            yield Label("Download folder" if self.folders else "Select files", classes="heading")
            yield FolderInput(str(self.folder), id="location")
            yield DataTable(id="entries", cursor_type="row", show_header=False)
            yield Static(id="hint")
            with Horizontal(classes="actions"):
                yield Button("Cancel", id="cancel")
                yield Button("Choose folder" if self.folders else "Add files", id="accept", variant="primary")

    def on_mount(self):
        self.open_folder(self.folder)

    def open_folder(self, folder: Path):
        try:
            folder = folder.resolve()
            entries = sorted(
                (p for p in folder.iterdir() if p.is_dir() or (not self.folders and p.is_file())),
                key=lambda p: (not p.is_dir(), filename_key(p.name)),
            )
        except (OSError, RuntimeError) as exc:
            self.notify(str(exc), severity="error", markup=False)
            return
        self.folder = folder
        location = self.query_one("#location", FolderInput)
        location.value = str(folder)
        location.cursor_position = len(location.value)
        location.tooltip = Text(str(folder))
        location.call_after_refresh(location.reveal_folder)
        self.paths = [folder.parent, *entries]
        table = self.query_one(DataTable)
        table.clear(columns=True)
        table.add_columns("", "Path")
        for i, path in enumerate(self.paths):
            table.add_row(self.marker(path), Text(path.name if i else ".."))
        self.hint()
        table.focus()

    def marker(self, path):
        return "▸" if path.is_dir() else ("✓" if path in self.marked else "·")

    def hint(self):
        self.query_one("#hint", Static).update(
            "Enter opens a folder" if self.folders else
            f"{len(self.marked)} selected · Space mark · ⌫ up"
        )

    def action_parent(self):
        self.open_folder(self.folder.parent)

    def action_mark(self):
        table = self.query_one(DataTable)
        if not table.has_focus or not self.paths:
            return
        path = self.paths[table.cursor_row]
        if not self.folders and path.is_file():
            self.marked.symmetric_difference_update({path})
            table.update_cell_at(Coordinate(table.cursor_row, 0), self.marker(path))
            self.hint()

    def on_data_table_row_selected(self, event: DataTable.RowSelected):
        path = self.paths[event.cursor_row]
        if path.is_dir():
            self.open_folder(path)
        else:
            self.action_mark()

    def on_input_submitted(self, event: Input.Submitted):
        try:
            path = Path(event.value).expanduser()
            if not path.is_absolute():
                path = self.folder / path
            if not self.folders and path.is_file():
                self.marked.add(path.parent.resolve() / path.name)
                self.open_folder(path.parent)
            else:
                self.open_folder(path)
        except (OSError, RuntimeError) as error:
            self.notify(str(error), severity="error", markup=False)

    def on_button_pressed(self, event: Button.Pressed):
        if event.button.id == "cancel":
            self.action_cancel()
        elif self.query_one(Input).value != str(self.folder):
            self.notify("Press Enter in the path field first.", severity="warning")
        elif self.folders:
            self.dismiss(self.folder)
        elif self.marked:
            self.dismiss(sorted(self.marked, key=lambda p: (filename_key(p.name), str(p))))
        else:
            self.notify("Mark one or more files with Space.", severity="warning")


class TransferChoice(Dialog):
    def __init__(self, description: str):
        super().__init__()
        self.description = description

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Transfer", classes="heading")
            with VerticalScroll(classes="details"):
                yield Static(self.description, markup=False)
            with Horizontal(classes="actions"):
                yield Button("Cancel", id="cancel")
                yield Button("Queue", id="later")
                yield Button("Start now", id="now", variant="primary")

    def on_button_pressed(self, event: Button.Pressed):
        self.dismiss(None if event.button.id == "cancel" else event.button.id)
