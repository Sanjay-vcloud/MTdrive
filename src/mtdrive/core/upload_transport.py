"""Parallel Telegram uploads with cancellable, per-request rate-limit handling."""

import asyncio
import hashlib
import logging
from collections.abc import Callable
from pathlib import Path
from time import monotonic

from techlabtools import ParallelTransferrer
from telethon import errors, helpers, types

logger = logging.getLogger(__name__)
MAX_RETRIES = 5
MAX_WAIT_SECONDS = 300


async def fast_upload(
    client, file_path: str, *, name: str, connection_count: int,
    progress_bar_function: Callable[[int, int], None] | None = None,
    on_wait: Callable[[int, int], None] | None = None,
) -> types.InputFile | types.InputFileBig:
    """Upload one staged document. Never retry publication of a Telegram message."""
    path = Path(file_path)
    size = path.stat().st_size
    file_id = helpers.generate_random_long()
    pool = ParallelTransferrer(client)
    chunk_size, count, big = await pool.init_upload(file_id, size, connection_count)
    digest = hashlib.md5(usedforsecurity=False)
    completed = 0
    resume_at = 0.0

    async def send(sender, request):
        nonlocal resume_at
        for attempt in range(MAX_RETRIES + 1):
            # A limit on one connection pauses new sends on every connection.
            while (delay := resume_at - monotonic()) > 0:
                await asyncio.sleep(delay)
            try:
                if not await sender.send(request):
                    raise RuntimeError("Telegram rejected an upload chunk.")
                return
            except (errors.FloodWaitError, errors.FloodPremiumWaitError) as exc:
                if attempt == MAX_RETRIES or exc.seconds > MAX_WAIT_SECONDS:
                    raise
                resume_at = max(resume_at, monotonic() + max(1, exc.seconds))
                logger.info("Telegram upload paused for %s seconds.", exc.seconds)
                if on_wait:
                    on_wait(completed, size)
            except OSError:
                if attempt >= 3:
                    raise
                await asyncio.sleep(2 ** attempt)

    async def upload_chunks(worker, source):
        nonlocal completed
        # TechLabTools 2.0's pipelined sender misses FloodPremiumWaitError and
        # suppresses final sends' errors during disconnect. Await each reply
        # here, retaining its connection pool and Telegram request types.
        request = worker.request
        while True:
            offset = source.tell()
            data = source.read(chunk_size)
            if not data:
                return
            if not big:
                digest.update(data)
            request.file_part = offset // chunk_size
            request.bytes = data
            await send(worker.sender, request)
            completed += len(data)
            if progress_bar_function and monotonic() >= resume_at:
                progress_bar_function(completed, size)

    try:
        with path.open("rb") as source:
            tasks = [asyncio.create_task(upload_chunks(w, source)) for w in pool.workers]
            try:
                await asyncio.gather(*tasks)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        await pool.finish_upload()

    if completed != size:
        raise RuntimeError("Staged document size changed during upload.")
    if big:
        return types.InputFileBig(file_id, count, name)
    return types.InputFile(file_id, count, name, digest.hexdigest())
