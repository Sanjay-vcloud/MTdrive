import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from telethon import functions, types

from mtdrive.core import account, backup, channel, db_manager


class Backups(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (account, db_manager):
            self.enterContext(patch.object(module, "DATA_DIR", self.root))
        self.connect = self.enterContext(patch.object(backup, "connect_account"))
        self.client = AsyncMock()
        self.connect.return_value.__aenter__.return_value = self.client
        self.target = types.Channel(
            id=55, title="backup_mtdrive", photo=types.ChatPhotoEmpty(), date=None,
            creator=True, broadcast=True, access_hash=123,
        )
        self.details = SimpleNamespace(
            chats=[self.target],
            full_chat=SimpleNamespace(participants_count=1, linked_chat_id=None),
        )
        self.client.iter_dialogs = MagicMock()
        self.client.iter_dialogs.return_value.__aiter__.return_value = [
            SimpleNamespace(entity=self.target)
        ]
        self.client.return_value = self.details

    async def test_requires_active_account(self):
        with self.assertRaises(channel.NoActiveAccount):
            await backup.backup()
        self.connect.assert_not_called()

    async def test_create_and_upload_consistent_account_snapshot(self):
        db_manager.register_account(1)
        db_manager.register_account(2)
        db_manager.save_channel(1, 42, "Files", 123, make_default=True)
        # Leave committed changes in the WAL while the snapshot is taken.
        live = self.enterContext(closing(sqlite3.connect(
            account.account_directory(1) / "metadata.db"
        )))
        live.execute("PRAGMA journal_mode=WAL")
        db_manager.enqueue_transfer(
            1, "upload", "/notes", workers=2, file_id="abc", channel_id=42
        )
        self.client.iter_dialogs.return_value.__aiter__.return_value = []
        self.client.side_effect = [SimpleNamespace(chats=[self.target]), self.details]

        async def inspect_upload(target, filename, **options):
            self.assertEqual(target.id, 55)
            self.assertTrue(options["force_document"])
            self.assertIn("account 1", options["caption"])
            with closing(sqlite3.connect(filename)) as conn:
                jobs = conn.execute("SELECT file_id FROM transfer_jobs")
                channels = conn.execute("SELECT name FROM channels")
                self.assertEqual(jobs.fetchall(), [("abc",)])
                self.assertEqual(channels.fetchall(), [("Files",)])
                check = conn.execute("PRAGMA integrity_check")
                self.assertEqual(check.fetchone(), ("ok",))

        self.client.send_file.side_effect = inspect_upload
        result = await backup.backup()
        request = self.client.await_args_list[0].args[0]
        self.assertIsInstance(request, functions.channels.CreateChannelRequest)
        self.assertEqual(request.title, "backup_mtdrive")
        self.assertTrue(request.broadcast)
        self.connect.assert_called_once_with(account_id=1)
        self.assertEqual(result.documents, ("metadata.db",))
        self.client.send_file.assert_awaited_once()
        self.assertFalse(Path(self.client.send_file.await_args.args[1]).exists())
        self.assertEqual(channel.list_channels(), [channel.Channel("Files", 42, True)])

    async def test_reuse_and_explicit_global_registry(self):
        db_manager.register_account(1)
        db_manager.register_account(2)
        db_manager.set_active_account(2)

        async def inspect_upload(target, filename, **options):
            if Path(filename).name == "global.db":
                with closing(sqlite3.connect(filename)) as conn:
                    ids = conn.execute("SELECT account_id FROM accounts ORDER BY account_id")
                    self.assertEqual(ids.fetchall(), [(1,), (2,)])

        self.client.send_file.side_effect = inspect_upload
        result = await backup.backup(include_global=True)
        self.assertEqual(result.account_id, 2)
        self.assertEqual(result.documents, ("metadata.db", "global.db"))
        self.assertEqual(self.client.send_file.await_count, 2)
        self.client.assert_awaited_once()
        self.assertIsInstance(self.client.await_args.args[0], functions.channels.GetFullChannelRequest)

    async def test_reject_unsafe_or_ambiguous_channel(self):
        db_manager.register_account(1)
        for obj, key, value in (
            (self.target, "username", "public"),
            (self.details.full_chat, "participants_count", 2),
            (self.details.full_chat, "linked_chat_id", 23),
        ):
            with patch.object(obj, key, value), self.assertRaises(RuntimeError):
                await backup.backup()
        self.client.iter_dialogs.return_value.__aiter__.return_value *= 2
        with self.assertRaisesRegex(RuntimeError, "Multiple"):
            await backup.backup()
        self.client.send_file.assert_not_awaited()

    async def test_cleanup_on_upload_error(self):
        db_manager.register_account(1)
        self.client.send_file.side_effect = OSError("offline")
        with self.assertRaisesRegex(OSError, "offline"):
            await backup.backup()
        self.assertFalse(Path(self.client.send_file.await_args.args[1]).exists())
