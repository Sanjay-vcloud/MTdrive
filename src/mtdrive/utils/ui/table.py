from rich.filesize import decimal
from rich.table import Table
from rich.text import Text

from ...core.channel import Channel
from ...core.storage import FileSummary
from ...core.transfer_queue import TransferJob
from .console import console


def channels_table(channels: list[Channel]) -> None:
    """Display the account's registered storage channels.

    Args:
        channels: Saved channel rows.

    Returns:
        None.
    """
    if not channels:
        console.print(
            "No storage channels. Run 'mtdrive init' to create a default channel."
        )
        return

    table = Table(title="MTDrive Storage Channels", header_style="heading")
    table.add_column("Name")
    table.add_column("Channel ID", justify="right")
    table.add_column("Default")
    for channel in channels:
        table.add_row(
            Text(channel.name),
            str(channel.channel_id),
            "Yes" if channel.is_default else "",
        )
    console.print(table)


def files_table(channel_name: str, channel_id: int, files: list[FileSummary]) -> None:
    """Display saved file summaries for a channel.

    Args:
        channel_name: Channel title.
        channel_id: Telegram channel ID.
        files: Saved file rows.

    Returns:
        None.
    """
    title = Text(f"{channel_name} (ID: {channel_id})", style="heading")
    if not files:
        console.print(title)
        console.print("No saved files in this channel.", style="muted")
        return

    table = Table(title=title, header_style="heading")
    table.add_column("Filename", overflow="fold")
    table.add_column("File ID", style="fileid", no_wrap=True)
    table.add_column("Size", justify="right")
    table.add_column("Parts", justify="right")
    for file in files:
        table.add_row(
            Text(file.filename),
            Text(file.file_id),
            decimal(file.size_bytes),
            str(file.total_parts),
        )
    console.print(table)


def queue_table(jobs: list[TransferJob]) -> None:
    """Display pending transfers in queue order.

    Args:
        jobs: Pending transfer rows.

    Returns:
        None.
    """
    if not jobs:
        console.print("No pending transfers.", style="muted")
        return

    table = Table(title="MTDrive Transfer Queue", header_style="heading")
    table.add_column("ID", justify="right")
    table.add_column("Transfer")
    table.add_column("Source → Destination", overflow="fold")
    table.add_column("Workers", justify="right")
    for job in jobs:
        if job.kind == "upload":
            route = f"{job.path} → Channel {job.channel_id}"
        else:
            source = f"Shared {job.drive_id} · " if job.drive_id else ""
            route = f"{source}{job.file_id} → {job.path}"
        table.add_row(str(job.id), job.kind, Text(route), str(job.workers))
    console.print(table)
