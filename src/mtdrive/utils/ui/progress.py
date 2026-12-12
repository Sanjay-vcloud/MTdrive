from collections.abc import Callable, Iterator
from contextlib import contextmanager

from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from .console import error_console


@contextmanager
def transfer_progress() -> Iterator[Callable[[str, int, int | None], None]]:
    """Render one live progress row for the whole file.

    Yields:
        A callback accepting the phase, completed bytes, and total bytes.
        A total of None indicates a phase without a known byte count.
    """
    with Progress(
        SpinnerColumn(),
        TextColumn("{task.description}", style="heading"),
        BarColumn(bar_width=20),
        TaskProgressColumn(),
        DownloadColumn(binary_units=True),
        TransferSpeedColumn(),
        TimeRemainingColumn(elapsed_when_finished=True),
        console=error_console,
        disable=not error_console.is_terminal,
        transient=True,
    ) as progress:
        task = progress.add_task("Preparing", total=None)
        phase = "Preparing"

        def update(description: str, completed: int, total: int | None) -> None:
            nonlocal phase, task
            if description != phase:
                phase = description
                progress.remove_task(task)
                task = progress.add_task(description, completed=completed, total=total)
            else:
                progress.update(task, completed=completed)

        yield update
