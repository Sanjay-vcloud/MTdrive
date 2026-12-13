import tempfile
import unittest
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mtdrive.core import account, backup, channel, db_manager as db, shared, storage, sync, sync_db


class Telegram:
    """In-memory channel shared by distinct local account directories."""

    def __init__(self):
        self.messages = []
        self.channel = SimpleNamespace(id=99)

    @asynccontextmanager
    async def connect(self, *, account_id):
        assert account_id == 1
        yield self

    async def iter_messages(self, target, reverse=False):
        assert target == self.channel
        for message in self.messages if reverse else reversed(self.messages):
            yield message

    async def send_file(self, target, document, *, caption, **kwargs):
        assert target == self.channel
        data = Path(document).read_bytes() if isinstance(document, str) else document.read()
        message = SimpleNamespace(id=len(self.messages) + 1, raw_text=caption, document=data)
        self.messages.append(message)
        return message

    async def download_media(self, message, *, file):
        if file is bytes:
            return message.document
        Path(file).write_bytes(message.document)
        return file


class SyncTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.remote = Telegram()
        for module in (sync, backup, storage):
            self.enterContext(patch.object(module, "connect_account", self.remote.connect))
        for module in (sync, backup):
            self.enterContext(patch.object(module, "backup_channel", AsyncMock(
                return_value=self.remote.channel
            )))
        for device in ("a", "b"):
            with self.device(device):
                db.register_account(1)

    @contextmanager
    def device(self, name):
        root = self.root / name
        with patch.object(account, "DATA_DIR", root), patch.object(db, "DATA_DIR", root):
            yield

    def add(self, file_id):
        db.record_file(
            1, file_id=file_id, channel_id=22, filename=file_id, caption=None,
            size_bytes=5, parts=[(12, 2, "part1"), (13, 3, "part2")], sha256="whole",
        )

    async def seed(self):
        with self.device("a"):
            db.save_channel(1, 22, "Archive", 456, make_default=True)
            self.add("first")
            db.enqueue_transfer(1, "upload", "/private", workers=2, channel_id=22, file_id="job")
            await sync.synchronize("push")
            self.assertNotIn(b"/private", self.remote.messages[0].document)
        with self.device("b"):
            status = await sync.synchronize("status")
            self.assertEqual(status.incoming, 2)
            self.assertEqual(channel.list_channels(), [])
            await sync.synchronize("pull")
            self.assertEqual(db.list_transfers(1), [])
            file, parts = db.get_file(1, "first")
            self.assertEqual(file["sha256"], "whole")
            self.assertEqual([p["message_id"] for p in parts], [12, 13])

    async def test_sync_observer_reports_remote_changes_and_automatic_merges(self):
        await self.seed()
        events = []
        with self.device("a"):
            sync.set_automatic(True)
            self.add("second")
            with sync.observe(lambda *event: events.append(event)):
                await sync.after_change(1, self.remote)
        self.assertEqual(events[0], (1, "sync", None))
        self.assertEqual(events[1][2].outgoing, 1)
        with self.device("b"):
            with sync.observe(lambda *event: events.append(event)):
                result = await sync.synchronize()
            self.assertEqual(result.incoming, 1)
            self.assertEqual(events[-1], (1, "sync", result))
            self.assertIsNotNone(db.get_file(1, "second"))
            await sync.synchronize("status")
            self.assertEqual(len(events), 4)

    async def test_pull_notifies_only_changed_shared_channel(self):
        await self.seed()
        with self.device("b"):
            self.add("from-b")
            await sync.synchronize()
        with self.device("a"), patch.object(shared, "after_change") as publish:
            await sync.synchronize("pull")
            await sync.synchronize()
            publish.assert_awaited_once_with(1, 22, self.remote)

    async def test_two_way_merge_and_deletion(self):
        await self.seed()
        with self.device("a"):
            self.add("a")
            await sync.synchronize()
        with self.device("b"):
            self.add("b")
            with self.assertRaisesRegex(RuntimeError, "Remote changes"):
                await sync.synchronize("push")
            result = await sync.synchronize()
            self.assertEqual((result.incoming, result.outgoing), (1, 1))
            db.delete_file(1, 22, "first")
            await sync.synchronize()
        with self.device("a"):
            await sync.synchronize("pull")
            self.assertIsNone(db.get_file(1, "first"))
            self.assertEqual({f.file_id for f in storage.list_files()[1]}, {"a", "b"})
            self.assertEqual(len(db.list_transfers(1)), 1)
            db.delete_channel(1, 22)
            await sync.synchronize()
        with self.device("b"):
            await sync.synchronize()
            self.assertEqual(channel.list_channels(), [])
            self.assertEqual((await sync.synchronize("status")).outgoing, 0)
        self.assertEqual(len(self.remote.messages), 5)

    async def test_conflict_and_explicit_resolution(self):
        await self.seed()
        with self.device("a"):
            db.save_channel(1, 22, "A", 456)
            await sync.synchronize()
        with self.device("b"):
            db.save_channel(1, 22, "B", 456)
            self.assertEqual((await sync.synchronize("status")).conflicts, ("c:22",))
            with self.assertRaisesRegex(RuntimeError, "conflicts"):
                await sync.synchronize()
            self.assertEqual(channel.list_channels()[0].name, "B")
            await sync.synchronize(prefer="remote")
            self.assertEqual(channel.list_channels()[0].name, "A")

    async def test_restore_selected_backup_preserves_local_queue(self):
        with self.device("a"):
            db.save_channel(1, 22, "Archive", 456, make_default=True)
            self.add("one")
            await backup.backup(include_global=True)
            self.add("two")
            await backup.backup()
        with self.device("b"):
            self.assertEqual([i for i, _ in await sync.list_backups()], [3, 1])
            db.enqueue_transfer(1, "download", "/tmp/file", workers=1, file_id="one")
            with self.assertRaises(ValueError):
                await sync.restore(message_id=2)
            self.assertEqual((await sync.restore(message_id=1)).files, 1)
            with self.assertRaisesRegex(ValueError, "replacement"):
                await sync.restore()
            result = await sync.restore(replace=True)
            self.assertEqual(result.files, 2)
            self.assertTrue(result.safety_copy.is_file())
            self.assertEqual(sync_db.read_backup(result.safety_copy).records,
                             {k: v for k, v in sync_db.read_local(1).records.items() if k != "f:two"})
            self.assertEqual(len(db.list_transfers(1)), 1)

    async def test_auto_after_upload_and_failed_sync(self):
        await self.seed()
        with self.device("b"):
            sync.set_automatic(True)
            path = self.root / "data"
            path.write_bytes(b"sample")
            with patch.object(storage, "fast_upload", AsyncMock()), patch.object(
                self.remote, "send_file", side_effect=[SimpleNamespace(id=100), OSError("offline")]
            ), self.assertLogs(sync.logger, "WARNING"):
                file_id = await storage.upload(path, channel_id=None, caption=None, workers=1)
            self.assertIsNotNone(db.get_file(1, file_id))
            await sync.after_change(1, self.remote)
            sync.set_automatic(False)
        with self.device("a"):
            self.assertFalse((await sync.synchronize("status")).automatic)
            await sync.synchronize()
            self.assertIsNotNone(db.get_file(1, file_id))

    async def test_bad_document_and_missing_history(self):
        await self.seed()
        with self.device("a"):
            self.remote.messages[0].document = b"broken"
            with self.assertRaisesRegex(ValueError, "verification"):
                await sync.synchronize()
            self.remote.messages.clear()
            with self.assertRaisesRegex(RuntimeError, "missing"):
                await sync.synchronize()
            self.assertIsNotNone(db.get_file(1, "first"))

    async def test_racing_writers_keep_pending_changes(self):
        await self.seed()
        with self.device("b"):
            self.add("other")
            await sync.synchronize()
            winner = self.remote.messages.pop()
        with self.device("a"):
            self.add("mine")
            send = self.remote.send_file

            async def race(*args, **kwargs):
                self.remote.messages.append(winner)
                return await send(*args, **kwargs)

            with patch.object(self.remote, "send_file", race):
                with self.assertRaisesRegex(RuntimeError, "Another device"):
                    await sync.synchronize()
            self.assertEqual(sync_db.read_local(1).revision, 1)
            result = await sync.synchronize()
            self.assertEqual(result.revision, 4)
            self.assertEqual((result.outgoing, result.incoming), (1, 1))
        with self.device("b"):
            await sync.synchronize("pull")
            self.assertEqual({f.file_id for f in storage.list_files()[1]},
                             {"mine", "other", "first"})

    async def test_independent_defaults_and_cli(self):
        from mtdrive.cli import create_parser
        from contextlib import redirect_stdout
        import io

        parser = create_parser()
        output = io.StringIO()

        async def run(*argv):
            args = parser.parse_args(argv)
            with redirect_stdout(output):
                await args.handler(args)

        with self.device("a"):
            db.save_channel(1, 22, "Archive", 123, make_default=True)
            await run("sync")
            await backup.backup()
        with self.device("b"):
            db.save_channel(1, 33, "Second", 234, make_default=True)
            await run("sync", "status")
            self.assertIn("Conflicting default", output.getvalue())
            await run("sync", "--prefer", "remote")
            self.assertEqual([c.channel_id for c in channel.list_channels()], [22, 33])
            await run("sync", "auto", "on")
            await run("sync", "auto", "off")
            await run("restore", "--list")
            self.assertIn("Message 2", output.getvalue())

    async def test_local_change_during_pull_prevents_overwrite(self):
        await self.seed()
        with self.device("a"):
            self.add("a")
            await sync.synchronize()
        with self.device("b"):
            download = self.remote.download_media

            async def race(*args, **kwargs):
                self.add("b")
                return await download(*args, **kwargs)

            with patch.object(self.remote, "download_media", race):
                with self.assertRaisesRegex(RuntimeError, "Local metadata changed"):
                    await sync.synchronize("pull")
            self.assertIsNotNone(db.get_file(1, "b"))
            await sync.synchronize("pull")
            self.assertEqual((await sync.synchronize("status")).outgoing, 1)

    async def test_channel_deletion_conflicts_with_new_file(self):
        await self.seed()
        with self.device("a"):
            db.delete_channel(1, 22)
            await sync.synchronize()
        with self.device("b"):
            self.add("late")
            with self.assertRaisesRegex(RuntimeError, "missing channel"):
                await sync.synchronize()
            self.assertIsNotNone(db.get_file(1, "late"))
            await sync.synchronize(prefer="remote")
            self.assertEqual(channel.list_channels(), [])
            self.assertIsNone(db.get_file(1, "late"))
