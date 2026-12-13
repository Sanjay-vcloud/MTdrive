"""Offline command workflows through the real entry point and SQLite layer."""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telethon import functions, types

from mtdrive import main
from mtdrive.core import account, db_manager as db, storage, telegram_client


class CLI(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (account, db, telegram_client):
            self.enterContext(patch.object(module, "DATA_DIR", self.root))
        self.enterContext(patch.object(main, "setup_logging"))
        self.enterContext(patch.object(telegram_client, "_get_credentials", return_value=(1, "test")))
        self.enterContext(patch.object(storage, "CHUNK_SIZE", 3))
        self.source = self.root / "sample.txt"
        self.source.write_bytes(b"abcdefgh")
        self.output = self.root / "received.txt"
        self.channels = {}
        self.messages = {}
        self.client = AsyncMock(side_effect=self.request)
        self.client.get_me.return_value = SimpleNamespace(
            id=1, first_name="Test", username=None, bot=False, premium=False
        )
        self.client.iter_dialogs = self.dialogs
        self.client.iter_messages = self.history
        self.client.send_file.side_effect = self.send
        self.client.download_media.side_effect = self.document
        self.client.get_messages.side_effect = lambda target, ids: self.messages[ids]
        self.factory = self.enterContext(patch.object(
            telegram_client, "TelegramClient", side_effect=self.open_client
        ))
        self.enterContext(patch.object(storage, "fast_upload", self.upload))
        self.enterContext(patch.object(storage, "download_document", self.download))

    def open_client(self, path, *_):
        Path(path).touch()
        return self.client

    def request(self, request):
        if isinstance(request, functions.channels.CreateChannelRequest):
            key = len(self.channels) + 10
            self.channels[key] = types.Channel(
                id=key, title=request.title, broadcast=True, creator=True,
                access_hash=456, photo=types.ChatPhotoEmpty(), date=None,
            )
            return SimpleNamespace(chats=[self.channels[key]])
        if isinstance(request, functions.channels.DeleteChannelRequest):
            return self.channels.pop(request.channel.channel_id)
        self.assertIsInstance(request, functions.channels.GetFullChannelRequest)
        return SimpleNamespace(
            chats=list(self.channels.values()),
            full_chat=SimpleNamespace(participants_count=1, linked_chat_id=None),
        )

    async def dialogs(self):
        for channel in self.channels.values():
            yield SimpleNamespace(entity=channel)

    async def history(self, target, reverse=False, **kwargs):
        for key in sorted(self.messages, reverse=not reverse):
            if self.messages[key].channel == target.id:
                yield self.messages[key]

    async def upload(self, client, filename, **options):
        data = Path(filename).read_bytes()
        options["progress_bar_function"](len(data), len(data))
        return data

    async def download(self, client, document, writer, *, start, **options):
        writer.seek(start)
        writer.write(document)
        options["progress"](len(document))

    def send(self, target, document, *, caption, **options):
        name = getattr(document, "name", None)
        if isinstance(document, str):
            document = Path(document).read_bytes()
        elif isinstance(document, io.BytesIO):
            document = document.read()
        key = len(self.messages) + 1
        owner = target.id if isinstance(target, types.Channel) else target.channel_id
        self.messages[key] = SimpleNamespace(
            id=key, document=document, raw_text=caption, channel=owner, file=SimpleNamespace(name=name)
        )
        return self.messages[key]

    def document(self, message, *, file):
        if file is bytes:
            return message.document
        Path(file).write_bytes(message.document)
        return file

    def cli(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["mtdrive", *map(str, args)]), redirect_stdout(out), redirect_stderr(err):
            try:
                actual = main.run()
            except SystemExit as exit:
                actual = exit.code
        output = out.getvalue() + err.getvalue()
        self.assertEqual(actual, code, (args, output))
        self.assertNotIn("Traceback", output)
        return output

    def test_configure_preserves_settings_and_reuses_saved_credentials(self):
        path = self.root / ".env"
        path.write_text("OTHER=keep\n")
        secret = "ab" * 16
        with patch("builtins.input", return_value="42"), patch(
            "mtdrive.commands.configure.getpass", side_effect=["invalid", secret]
        ):
            self.cli("configure", code=1)
            self.assertEqual(path.read_text(), "OTHER=keep\n")
            self.assertNotIn(secret, self.cli("configure"))
        self.assertIn("OTHER=keep", path.read_text())
        self.assertIn("already configured", self.cli("configure"))
        self.factory.assert_not_called()

    def login(self):
        self.cli("account", "add")
        self.cli("init")

    def test_accounts_channels_and_queued_destinations(self):
        self.cli("status")
        self.cli("ls", code=1)
        self.login()
        self.cli("account", "switch", 1)
        self.cli("init", "--name", "Ignored")
        self.cli("channel", "create", "Photos")
        self.cli("uploadqueue", "add", self.source, "--worker", 1)
        self.cli("channel", "set-default", 11)
        self.assertEqual(db.get_default_channel(1)["channel_id"], 11)
        self.assertEqual(db.list_transfers(1)[0]["channel_id"], 10)
        self.cli("channel", "set-default", 99, code=1)
        self.assertEqual(db.get_default_channel(1)["channel_id"], 11)
        self.assertIn("Photos", self.cli("channel", "list"))
        self.factory.reset_mock()
        self.assertIn("Photos", self.cli("channel", "delete", 11, "--dry-run"))
        self.factory.assert_not_called()
        self.cli("channel", "delete", 11)
        self.assertNotIn(11, self.channels)
        self.cli("ls", code=1)
        self.cli("channel", "set-default", 10)
        self.cli("account", "logout", 1)
        self.assertIsNone(db.get_active_account())

    def test_shared_drives_through_cli(self):
        from mtdrive.core import shared

        self.login()
        self.cli("shared", "enable", 10)
        self.cli("upload", self.source)
        file_id = db.list_files(1, 10)[0]["file_id"]
        self.assertIn("Publisher", self.cli("shared", "list"))
        self.assertEqual(self.messages[5].file.name, shared.NAME)
        self.assertNotIn(b"access_hash", self.messages[5].document)
        # Simulate another login receiving its own channel entity.
        db.register_account(2)
        db.set_active_account(2)
        self.client.get_me.return_value.id = 2
        account._session_path(2).touch()
        self.channels[10].creator = False
        self.channels[10].access_hash = 765
        manifest = self.messages[5]
        raw = manifest.document
        manifest.document = SimpleNamespace(size=len(raw))
        self.client.download_media.side_effect = lambda *a, **kw: raw
        self.assertIn("Read only", self.cli("shared", "discover"))
        self.cli("shared", "connect", 10)
        self.cli("shared", "refresh", 10)
        self.assertIn("sample.txt", self.cli("shared", "ls", 10, "--search", "SAMPLE", "--sort", "name"))
        self.cli("shared", "download", 10, file_id, "--output", self.output)
        self.assertEqual(self.output.read_bytes(), self.source.read_bytes())
        self.cli("shared", "queue", 10, file_id, "--output", self.root / "queued")
        self.cli("queue", "start")
        self.assertEqual((self.root / "queued").read_bytes(), self.source.read_bytes())
        self.cli("shared", "enable", 10, code=1)
        self.cli("shared", "disconnect", 10)
        self.cli("shared", "ls", 10, code=1)
        self.cli("shared", "connect", 0, code=2)
        self.cli("shared", "queue", 10, file_id, "--workers", 0, code=2)
        db.set_active_account(1)
        self.client.get_me.return_value.id = 1
        self.channels[10].creator = True
        self.cli("shared", "disable", 10)
        self.assertEqual(self.messages[6].raw_text, shared.TAG + " off")

    def test_ls_sort_by_name(self):
        self.login()
        for i, name in enumerate(("Day2.mkv", "day10.mkv")):
            db.record_file(
                1, file_id=f"file{i}", filename=name, size_bytes=1,
                channel_id=10, caption=None, parts=[(i + 1, 1, None)],
            )
        first = self.cli("ls", "--sort", "name", "--limit", 1)
        self.assertIn("Day2.mkv", first)
        self.assertNotIn("day10.mkv", first)
        self.assertIn("day10.mkv", self.cli("ls", "--sort", "name-desc", "--limit", 1))
        self.cli("ls", "--sort", "unknown", code=2)

    def test_multipart_and_delete_preview(self):
        self.login()
        self.cli("upload", self.source, "--caption", "sample", "--workers", 2)
        file_id = db.list_files(1, 10)[0]["file_id"]
        self.assertIn(file_id, self.cli("ls", "--limit", 1, "--channel", 10))
        self.assertEqual([m.document for m in self.messages.values()], [b"abc", b"def", b"gh"])
        self.cli("download", file_id, "--output", self.output)
        self.assertEqual(self.output.read_bytes(), self.source.read_bytes())
        self.cli("download", file_id, "--output", self.output, code=1)
        self.factory.reset_mock()
        preview = self.cli("delete", file_id, file_id, "--dry-run")
        self.assertEqual(preview.count("sample.txt"), 1)
        self.cli("delete", file_id, "missing", code=1)
        self.cli("delete", file_id, "missing", "--dry-run", code=1)
        self.factory.assert_not_called()
        self.assertIsNotNone(db.get_file(1, file_id))
        self.cli("delete", file_id, file_id)
        self.client.delete_messages.assert_awaited_once()
        self.assertIsNone(db.get_file(1, file_id))

    def test_queue_variants(self):
        self.login()
        self.cli("uploadqueue", "add", self.source)
        self.cli("uploadqueue", "list")
        self.cli("uploadqueue", "start")
        file_id = db.list_files(1, 10)[0]["file_id"]
        for scope in ("uploadqueue", "downloadqueue", "queue"):
            if scope == "downloadqueue":
                self.cli(scope, "add", file_id, "--output", self.output)
            else:
                self.cli("uploadqueue", "add", self.source)
            job = db.list_transfers(1)[0]["id"]
            self.cli(scope, "list")
            self.cli(scope, "remove", job)
            self.cli(scope, "remove", job, code=1)
        self.cli("downloadqueue", "add", file_id, "--output", self.output)
        self.cli("downloadqueue", "start")
        self.assertEqual(self.output.read_bytes(), self.source.read_bytes())
        self.cli("queue", "start")
        self.assertFalse(db.list_transfers(1))

    def test_backup_restore_and_sync(self):
        self.login()
        self.cli("channel", "create", "backup_mtdrive", code=1)
        self.cli("channel", "create", "Other")
        self.cli("backup", "--include-global")
        self.assertIn("Message 1", self.cli("restore", "--list"))
        self.cli("restore", code=1)
        self.cli("restore", "--message-id", 1, "--replace")
        self.cli("sync", "status")
        self.cli("sync", "push")
        self.cli("sync", "pull")
        self.cli("sync", "auto", "on")
        self.cli("channel", "set-default", 11)
        self.assertIn("Revision 4", self.cli("sync", "status"))
        self.cli("sync", "auto", "off")
        self.cli("sync")
        self.cli("sync", "--prefer", "local", "push", code=1)

    def test_validation(self):
        self.cli("--version")
        self.cli("--help")
        self.cli("channel", "delete", 2**64, code=2)
        self.cli("upload", self.source, "--workers", 0, code=2)
        self.cli("restore", "--list", "--message-id", 3, code=2)
        self.login()
        self.source.write_bytes(b"")
        self.cli("uploadqueue", "add", self.source, code=1)
        self.cli("upload", self.source, code=1)
        self.assertEqual(db.list_transfers(1), [])
        self.assertEqual(storage.resolve_download_destination("~notes", None), Path("~notes"))

    def test_failed_upload_cleanup_and_corrupt_download(self):
        self.login()
        with patch.object(self.client, "send_file", new_callable=AsyncMock) as send:
            send.side_effect = [SimpleNamespace(id=50), OSError("interrupted")]
            self.cli("upload", self.source, code=1)
        self.assertEqual(self.client.delete_messages.await_args.args[1], [50])
        self.assertEqual(db.list_files(1, 10), [])
        self.cli("upload", self.source)
        file_id = db.list_files(1, 10)[0]["file_id"]
        self.messages[1].document = b"bad"
        self.cli("download", file_id, "--output", self.output, code=1)
        self.assertFalse(self.output.exists())

    def test_backup_rejects_existing_storage_channel(self):
        self.login()
        self.channels[10].title = "backup_mtdrive"
        self.cli("backup", code=1)
        self.cli("sync", "push", code=1)
        self.client.send_file.assert_not_awaited()

    def test_interrupted_login(self):
        self.client.start.side_effect = EOFError()
        self.assertIn("interactive", self.cli("account", "add", code=1))
        self.client.start.side_effect = KeyboardInterrupt()
        self.cli("account", "add", code=130)
