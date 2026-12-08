from pathlib import Path

DEFAULT_WORKERS = 4


async def upload(
    file_path: Path, *, channel_id: int | None, caption: str | None, workers: int
) -> None:
    # TODO: Resolve the target channel, generate a file ID, and upload one file.
    # Split large files and store ordered message IDs after all parts succeed.
    # Use the file ID for the Telegram caption when no caption was supplied.
    raise NotImplementedError("Uploading files is not implemented yet.")


async def download(file_id: str, *, output: Path | None, workers: int) -> None:
    # TODO: Look up the file and download its parts concurrently.
    # Reassemble parts in order before exposing the completed output file.
    raise NotImplementedError("Downloading files is not implemented yet.")
