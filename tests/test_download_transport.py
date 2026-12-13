"""Exercise Telegram request offsets and cleanup with offline senders."""

import asyncio
import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telethon import types

from mtdrive.core import download_transport as transport


class DownloadTransport(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = SimpleNamespace(
            loop=asyncio.get_running_loop(), session=SimpleNamespace(dc_id=1, auth_key=True)
        )
        self.data = b"a" * 1024 + b"b" * 1024 + b"c" * 37
        self.document = types.Document(
            id=1, access_hash=2, file_reference=b"", date=None, mime_type="text/plain",
            size=len(self.data), dc_id=1, attributes=[],
        )
        self.senders = [AsyncMock(), AsyncMock()]
        self.enterContext(patch.object(
            transport.ParallelTransferrer, "_make_sender", side_effect=self.senders,
        ))
        self.enterContext(patch.object(transport.utils, "get_appropriated_part_size", return_value=1))

    async def test_fast_worker_finishes_tail_while_first_chunk_is_blocked(self):
        tail = asyncio.Event()
        offsets = []

        async def send(request):
            offsets.append(request.offset)
            if request.offset == 0:
                await tail.wait()
            if request.offset == 2048:
                tail.set()
            return SimpleNamespace(bytes=self.data[request.offset:request.offset + request.limit])

        for sender in self.senders:
            sender.send.side_effect = send
        progress = []
        writer = io.BytesIO(b"prefix")
        await asyncio.wait_for(transport.download_document(
            self.client, self.document, writer, start=6, workers=2, progress=progress.append,
        ), 2)
        self.assertEqual(offsets, [0, 1024, 2048])
        self.assertEqual(progress, [1024, 1061, len(self.data)])
        self.assertEqual(writer.getvalue(), b"prefix" + self.data)
        for sender in self.senders:
            sender.disconnect.assert_awaited_once()

    async def test_cancellation_releases_all_connections(self):
        started = asyncio.Event()

        async def wait_for_network(request):
            started.set()
            await asyncio.Future()

        for sender in self.senders:
            sender.send.side_effect = wait_for_network
        task = asyncio.create_task(transport.download_document(
            self.client, self.document, io.BytesIO(), start=0, workers=2,
        ))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        for sender in self.senders:
            sender.disconnect.assert_awaited_once()

    async def test_short_chunk_cancels_blocked_worker(self):
        stopped = asyncio.Event()

        async def stalled(request):
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        self.senders[0].send.side_effect = stalled
        self.senders[1].send.return_value = SimpleNamespace(bytes=b"x")
        with self.assertRaisesRegex(RuntimeError, "size verification"):
            await asyncio.wait_for(transport.download_document(
                self.client, self.document, io.BytesIO(), start=0, workers=2,
            ), 2)
        self.assertTrue(stopped.is_set())
        for sender in self.senders:
            sender.disconnect.assert_awaited_once()
