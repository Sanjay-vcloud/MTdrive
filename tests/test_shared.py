"""Two accounts and one private Telegram broadcast channel, all offline."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telethon import types

from mtdrive.core import account, db_manager as db, shared, storage, sync_db, transfer_queue


def digest(data):
    return hashlib.sha256(data).hexdigest()


class SharedDrives(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (account, db):
            self.enterContext(patch.object(module, "DATA_DIR", self.root))
        db.register_account(1)
        db.register_account(2)
        db.set_active_account(1)
        db.save_channel(1, 22, "Movies", 12345, make_default=True)
        db.save_channel(1, 33, "Personal", 67890)
        self.add("movie", "Day10.mkv")
        self.add("private", "personal.txt", 33)
        self.messages = []
        self.access = True
        self.public = False
        self.downloads = []
        self.client = AsyncMock(side_effect=self.request)
        for method in ("iter_dialogs", "iter_messages", "send_file", "download_media", "get_messages"):
            setattr(self.client, method, getattr(self, method))
        for module in (shared, storage):
            connection = self.enterContext(patch.object(module, "connect_account"))
            connection.return_value.__aenter__.return_value = self.client
        self.enterContext(patch.object(storage, "fast_download", self.receive))

    def add(self, key, name, channel=22):
        db.record_file(
            1, file_id=key, filename=name, channel_id=channel, caption="private caption",
            size_bytes=6, sha256=digest(b"abcdef"),
            parts=[(1, 3, digest(b"abc")), (2, 3, digest(b"def"))] if key != "second" else
                  [(3, 6, digest(b"abcdef"))],
        )

    def entity(self):
        creator = db.get_active_account() == 1
        return types.Channel(
            id=22, title="Movies", photo=types.ChatPhotoEmpty(), date=None,
            creator=creator, broadcast=True, access_hash=12345 if creator else 54321,
            username="public" if self.public else None,
        )

    async def iter_dialogs(self):
        if self.access:
            yield SimpleNamespace(entity=self.entity())

    async def request(self, request):
        return SimpleNamespace(chats=[self.entity()], full_chat=SimpleNamespace(linked_chat_id=None))

    async def iter_messages(self, channel, **kwargs):
        for msg in reversed(self.messages):
            yield msg

    async def send_file(self, channel, document, *, caption, **kwargs):
        self.assertTrue(channel.creator)
        raw = document.read()
        msg = SimpleNamespace(
            file=SimpleNamespace(name=document.name), raw_text=caption, id=100 + len(self.messages),
            document=SimpleNamespace(size=len(raw)), data=raw,
        )
        self.messages.append(msg)
        return msg

    async def download_media(self, message, *, file):
        return message.data

    async def get_messages(self, channel, *, ids):
        self.assertEqual(channel.access_hash, 54321)
        self.downloads.append(ids)
        return SimpleNamespace(document=SimpleNamespace(size=3), data={1: b"abc", 2: b"def"}[ids])

    async def receive(self, client, message, *, download_folder, name, **kw):
        (Path(download_folder) / name).write_bytes(message.data)

    async def connect(self):
        await shared.publish(22)
        db.set_active_account(2)
        self.assertEqual([d.channel_id for d in await shared.discover()], [22])
        await shared.refresh(22, connect=True)

    async def test_shared_queue_and_personal_isolation(self):
        await self.connect()
        raw = self.messages[0].data
        for forbidden in (b"access_hash", b"private", b"personal", b"12345", b"caption", b"transfer_jobs"):
            self.assertNotIn(forbidden, raw)
        self.assertEqual(sync_db.read_local(2).records, {})
        self.assertEqual(db.list_channels(2), [])
        with self.assertRaises(ValueError):
            await shared.publish(22)
        dest = self.root / "movie"
        shared.enqueue(2, 22, "movie", output=dest, workers=2)
        self.assertEqual([r async for _, r in transfer_queue.run_pending(2)], [str(dest)])
        self.assertEqual(self.downloads, [1, 2])
        self.assertEqual(dest.read_bytes(), b"abcdef")
        self.assertEqual(transfer_queue.list_pending(2), [])
        with self.assertRaises(FileExistsError):
            await shared.download(22, "movie", output=dest, workers=2)
        shared.disconnect(22)
        self.assertEqual(shared.connections(), [])

    async def test_revocation_keeps_job_pending(self):
        await self.connect()
        job = shared.enqueue(2, 22, "movie", output=self.root / "copy", workers=1)
        self.access = False
        with self.assertRaisesRegex(RuntimeError, "remains pending"):
            await anext(transfer_queue.run_pending(2))
        self.assertEqual(self.downloads, [])
        self.assertEqual(shared.connections(), [])
        self.assertEqual(transfer_queue.list_pending(2)[0].id, job)

    async def test_refresh_and_disable(self):
        await self.connect()
        db.set_active_account(1)
        self.add("second", "Day2.mkv")
        await shared.after_change(1, 22, self.client)
        db.set_active_account(2)
        await shared.refresh_all(2)
        _, files = shared.list_files(22, search="day", sort="name")
        self.assertEqual([f.filename for f in files], ["Day2.mkv", "Day10.mkv"])
        db.set_active_account(1)
        await shared.publish(22, disable=True)
        db.set_active_account(2)
        self.assertEqual(await shared.discover(), [])
        with self.assertRaises(shared.Unavailable):
            await shared.refresh(22)
        self.assertEqual(shared.connections(), [])

    async def test_stale_publisher_never_reenables_sharing(self):
        await shared.publish(22)
        # A second device has posted a newer disabled marker.
        self.messages.append(SimpleNamespace(
            id=120, raw_text=shared.TAG + " off", file=SimpleNamespace(name=shared.NAME)
        ))
        self.add("second", "Day2.mkv")
        with self.assertLogs(shared.logger, "WARNING"):
            await shared.after_change(1, 22, self.client)
        self.assertEqual(len(self.messages), 2)
        self.assertEqual(shared.connections(), [])
        self.assertIsNotNone(db.get_file(1, "second"))

    async def test_queued_download_rejects_changed_file_even_after_refresh(self):
        await self.connect()
        output = self.root / "copy"
        job = shared.enqueue(2, 22, "movie", output=output, workers=1)
        previous = self.messages[0]
        data = json.loads(previous.data)
        data["files"][0]["sha256"] = digest(b"different file")
        raw = json.dumps(data).encode()
        self.messages.append(SimpleNamespace(
            id=previous.id + 1, file=previous.file, data=raw,
            document=SimpleNamespace(size=len(raw)), raw_text=shared.TAG + " " + digest(raw),
        ))
        await shared.refresh(22)
        with self.assertRaisesRegex(RuntimeError, "shared file changed"):
            await anext(transfer_queue.run_pending(2))
        self.assertFalse(output.exists())
        self.assertEqual(self.downloads, [])
        self.assertEqual(transfer_queue.list_pending(2)[0].id, job)

    async def test_corrupt_part_never_publishes_output(self):
        await self.connect()
        output = self.root / "copy"

        async def corrupt(client, message, *, download_folder, name, **kwargs):
            (Path(download_folder) / name).write_bytes(b"bad")

        with patch.object(storage, "fast_download", corrupt), self.assertRaisesRegex(RuntimeError, "verification"):
            await shared.download(22, "movie", output=output, workers=1)
        self.assertFalse(output.exists())

    async def test_wrong_channel_or_corrupt_metadata_rejected(self):
        self.public = True
        with self.assertRaises(shared.Unavailable):
            await shared.publish(22)
        self.public = False
        await self.connect()
        previous = self.messages[0]
        for change in ({"filename": "../out"}, {"size_bytes": 4}, {"sha256": "bad"}):
            data = json.loads(previous.data)
            data["files"][0].update(change)
            raw = json.dumps(data).encode()
            self.messages.append(SimpleNamespace(
                id=previous.id+1, file=previous.file, data=raw, document=SimpleNamespace(size=len(raw)),
                raw_text=shared.TAG + " " + digest(raw),
            ))
            with self.assertRaises(ValueError):
                await shared.refresh(22)
        self.assertEqual(shared.list_files(22)[1][0].filename, "Day10.mkv")
