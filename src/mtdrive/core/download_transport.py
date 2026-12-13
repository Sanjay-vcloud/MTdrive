"""Receive Telegram chunks independently into a private staging file."""

import asyncio
from collections.abc import Callable
from typing import BinaryIO

from techlabtools import ParallelTransferrer
from techlabtools.transfer import _send_with_retry
from telethon import utils
from telethon.tl.functions.upload import GetFileRequest


async def download_document(
    client, document, writer: BinaryIO, *, start: int, workers: int,
    progress: Callable[[int], None] | None = None,
) -> None:
    """Write one document at start, retrying transient failures on the same offset."""
    size = document.size
    limit = utils.get_appropriated_part_size(size) * 1024
    offsets = range(0, size, limit)
    pending = iter(offsets)
    location = utils.get_input_location(document)[1]
    pool = ParallelTransferrer(client, dc_id=document.dc_id)
    completed = 0

    async def receive(sender):
        nonlocal completed
        for offset in pending:
            request = GetFileRequest(location, offset=offset, limit=limit)
            response = await _send_with_retry(sender, request)
            if len(response.bytes) != min(limit, size - offset):
                raise RuntimeError("Downloaded chunk failed size verification.")
            # No await between seek and write: the shared cursor stays at this offset.
            writer.seek(start + offset)
            writer.write(response.bytes)
            completed += len(response.bytes)
            if progress:
                progress(completed)

    senders = []
    tasks = []
    try:
        # The first connection may initialize the pool's cross-DC authorization.
        for _ in range(min(workers, len(offsets))):
            senders.append(await pool._make_sender())
        tasks = [asyncio.create_task(receive(sender)) for sender in senders]
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(*(s.disconnect() for s in senders), return_exceptions=True)
