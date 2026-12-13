"""Use real TechLabTools request construction with offline Telegram senders."""

import asyncio
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telethon import errors, types
from telethon.tl.functions.upload import SaveBigFilePartRequest

from mtdrive.core import account, db_manager as db, storage, transfer_queue as queue
from mtdrive.core import upload_transport as transport


class UploadWaits(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (account, db):
            self.enterContext(patch.object(module, "DATA_DIR", root))
        db.register_account(1)
        db.save_channel(1, 22, "Archive", 123, make_default=True)
        self.source = root / "sample"
        self.source.write_bytes(b"a" * 1024 + b"b")
        self.client = SimpleNamespace(
            loop=asyncio.get_running_loop(), session=SimpleNamespace(dc_id=1, auth_key=True),
            send_file=AsyncMock(side_effect=[SimpleNamespace(id=i) for i in range(1, 6)]),
        )
        connection = self.enterContext(patch.object(storage, "connect_account"))
        connection.return_value.__aenter__.return_value = self.client
        self.sender = AsyncMock()
        self.enterContext(patch.object(
            transport.ParallelTransferrer, "_make_sender", return_value=self.sender,
        ))
        self.enterContext(patch("techlabtools.transfer.utils.get_appropriated_part_size", return_value=1))

    def enqueue(self):
        return queue.add_upload(1, self.source, workers=1, channel_id=None, caption=None)

    async def test_nonpremium_wait_retries_only_last_chunk_and_continues_queue(self):
        jobs = [self.enqueue() for _ in range(5)]
        sends = []
        now = 0
        waits = []

        async def sleep(delay):
            nonlocal now
            waits.append(delay)
            now += delay

        async def send(request):
            self.assertIsInstance(request, SaveBigFilePartRequest)
            sends.append((request.file_id, request.file_part, request.bytes))
            if len(sends) == 8:
                raise errors.FloodPremiumWaitError(request, capture=3)
            return True

        self.sender.send.side_effect = send
        with (
            patch("techlabtools.transfer.BIG_FILE_THRESHOLD", 1),
            patch.object(transport, "monotonic", lambda: now),
            patch.object(transport, "asyncio", wraps=asyncio) as loop,
        ):
            loop.sleep = sleep
            self.assertEqual([j.id async for j, _ in queue.run_pending(1)], jobs)
        self.assertEqual(waits, [3])
        self.assertEqual(sends[7], sends[8])
        self.assertEqual(len(sends), 11)
        self.assertEqual(self.client.send_file.await_count, 5)
        self.assertEqual(self.sender.disconnect.await_count, 5)
        self.assertEqual(queue.list_pending(1), [])

    async def test_wait_pauses_other_upload_connections(self):
        sends, events = [], []

        async def send(request):
            sends.append(request.file_part)
            if len(sends) == 1:
                raise errors.FloodPremiumWaitError(request, capture=1)
            return True

        self.sender.send.side_effect = send
        task = asyncio.create_task(storage.upload(
            self.source, channel_id=None, caption=None, workers=2,
            progress=lambda phase, done, total: events.append(phase),
        ))
        await asyncio.sleep(0.1)
        self.assertEqual(events[-1], storage.TransferPhase.WAIT)
        self.assertEqual(sends, [0])
        await asyncio.wait_for(task, 2)
        self.assertCountEqual(sends, [0, 0, 1])
        self.client.send_file.assert_awaited_once()

    async def test_long_wait_stops_without_sending_again(self):
        self.sender.send.side_effect = errors.FloodPremiumWaitError(None, capture=301)
        with self.assertRaises(errors.FloodPremiumWaitError):
            await asyncio.wait_for(storage.upload(
                self.source, channel_id=None, caption=None, workers=1,
            ), 1)
        self.sender.send.assert_awaited_once()
        self.client.send_file.assert_not_awaited()

    async def test_stop_during_wait_releases_lock(self):
        job = self.enqueue()
        entered = asyncio.Event()

        async def send(request):
            entered.set()
            raise errors.FloodWaitError(request, capture=30)

        self.sender.send.side_effect = send
        task = asyncio.create_task(anext(queue.run_pending(1)))
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        self.sender.disconnect.assert_awaited_once()
        self.client.send_file.assert_not_awaited()
        self.assertEqual([j.id for j in queue.list_pending(1)], [job])
        queue.remove_item(1, job)

    async def test_exhausted_wait_preserves_queue_without_publishing(self):
        jobs = [self.enqueue(), self.enqueue()]
        self.sender.send.side_effect = [True, errors.FloodPremiumWaitError(None, capture=3)]
        with patch.object(transport, "MAX_RETRIES", 0):
            with self.assertRaisesRegex(RuntimeError, "remains pending"):
                await anext(queue.run_pending(1))
        self.client.send_file.assert_not_awaited()
        self.sender.disconnect.assert_awaited_once()
        self.assertEqual([j.id for j in queue.list_pending(1)], jobs)

    async def test_parallel_small_upload_keeps_checksum_and_part_order(self):
        chunks = {}

        async def send(request):
            chunks[request.file_part] = request.bytes
            await asyncio.sleep(0)
            return True

        self.sender.send.side_effect = send
        result = await transport.fast_upload(
            self.client, str(self.source), name="sample", connection_count=2,
        )
        self.assertIsInstance(result, types.InputFile)
        self.assertEqual(chunks, {0: b"a" * 1024, 1: b"b"})
        self.assertEqual(result.md5_checksum, hashlib.md5(self.source.read_bytes()).hexdigest())
        self.assertEqual(self.sender.disconnect.await_count, 2)
