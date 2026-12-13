import asyncio
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mtdrive.core import account, channel, db_manager, storage, telegram_client
from mtdrive.core import transfer_queue as queue


class Services(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (account, db_manager, telegram_client):
            self.enterContext(patch.object(module, "DATA_DIR", self.root))

    def test_device_credentials_and_environment_override(self):
        (self.root / ".env").write_text("TELEGRAM_API_ID=42\nTELEGRAM_API_HASH=test\n")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(telegram_client._get_credentials(), (42, "test"))
        with patch.dict(os.environ, {"TELEGRAM_API_ID": "9"}, clear=True):
            self.assertEqual(telegram_client._get_credentials(), (9, "test"))

    def test_import_without_presentation(self):
        subprocess.run(
            [sys.executable, "-c", """
import sys
for name in ("rich", "argparse", "mtdrive.cli", "mtdrive.commands", "mtdrive.utils"):
    sys.modules[name] = None
from mtdrive.core import account, backup, channel, shared, storage, transfer_queue, telegram_client
"""],
            check=True,
        )

    async def test_login_is_supplied_by_caller(self):
        client = AsyncMock()
        client.get_me.return_value = SimpleNamespace(
            id=1, bot=False, first_name="Test", username=None, premium=False
        )

        def create_client(path, *args):
            Path(path).touch()
            return client

        login = AsyncMock()
        self.enterContext(patch.object(telegram_client, "_get_credentials", return_value=(1, "test")))
        self.enterContext(patch.object(telegram_client, "TelegramClient", create_client))
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(await account.add_account(login), ("Test", 1))
            await account.switch_account(1)
            self.assertEqual(account.get_account_status()[0], 1)
            await account.logout_account(1)
        login.assert_awaited_once_with(client)
        client.start.assert_not_called()
        self.assertEqual(output.getvalue(), "")

    async def test_new_connection_timeout_cleans_up_before_sign_in(self):
        client = AsyncMock()
        client.connect.side_effect = asyncio.Event().wait
        login = AsyncMock()
        with (
            patch.object(telegram_client, "_get_credentials", return_value=(1, "test")),
            patch.object(telegram_client, "TelegramClient", return_value=client),
            patch.object(telegram_client, "SESSION_TIMEOUT", 0.02),
            self.assertRaisesRegex(RuntimeError, "connection timed out"),
        ):
            await asyncio.wait_for(account.add_account(login), 1)
        login.assert_not_awaited()
        client.disconnect.assert_awaited_once()
        self.assertEqual(list(self.root.iterdir()), [])

    async def test_saved_session_timeout_disconnects_without_switching(self):
        db_manager.register_account(1)
        db_manager.register_account(2)
        account._session_path(2).touch()
        client = AsyncMock()
        client.is_user_authorized.return_value = True
        client.get_me.side_effect = asyncio.Event().wait
        with (
            patch.object(telegram_client, "_get_credentials", return_value=(1, "test")),
            patch.object(telegram_client, "TelegramClient", return_value=client),
            patch.object(telegram_client, "SESSION_TIMEOUT", 0.02),
            self.assertRaisesRegex(RuntimeError, "verification timed out"),
        ):
            await asyncio.wait_for(account.switch_account(2), 1)
        client.disconnect.assert_awaited_once()
        self.assertEqual(db_manager.get_active_account(), 1)

    async def test_cancel_bounds_stalled_disconnect(self):
        db_manager.register_account(1)
        account._session_path(1).touch()
        client = AsyncMock()
        client.is_user_authorized.return_value = True
        client.get_me.return_value = SimpleNamespace(id=1, bot=False)
        client.disconnect.side_effect = asyncio.Event().wait
        entered = asyncio.Event()

        async def operation():
            async with telegram_client.connect_account():
                entered.set()
                await asyncio.Event().wait()

        with (
            patch.object(telegram_client, "_get_credentials", return_value=(1, "test")),
            patch.object(telegram_client, "TelegramClient", return_value=client),
            patch.object(telegram_client, "_register"),
            patch.object(telegram_client, "SESSION_TIMEOUT", 0.05),
            self.assertLogs(telegram_client.logger, "WARNING"),
        ):
            task = asyncio.create_task(operation())
            await asyncio.wait_for(entered.wait(), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
        client.disconnect.assert_awaited_once()

    def seed(self):
        db_manager.register_account(1)
        db_manager.save_channel(1, 22, "Archive", 123, make_default=True)
        self.source = self.root / "notes.txt"
        self.source.write_bytes(b"abc")

    def test_filename_order_before_limit(self):
        self.seed()
        for i, name in enumerate(("Day10.mkv", "day2.mkv", "Apple.txt", "zebra.txt")):
            db_manager.record_file(
                1, file_id=str(i), filename=name, size_bytes=1,
                channel_id=22, caption=None, parts=[(i + 1, 1, None)],
            )

        def names(**options):
            return [f.filename for f in storage.list_files(**options)[1]]

        ordered = ["Apple.txt", "day2.mkv", "Day10.mkv", "zebra.txt"]
        self.assertEqual(names(sort="name"), ordered)
        self.assertEqual(names(sort="name-desc"), ordered[::-1])
        self.assertEqual(names(sort="name", limit=2), ordered[:2])
        self.assertEqual(names(limit=1), ["zebra.txt"])
        with self.assertRaises(ValueError):
            names(sort="name", limit=0)
        with self.assertRaises(ValueError):
            names(sort="invalid")

    async def test_headless_upload_and_listing(self):
        self.seed()
        phases = []
        client = AsyncMock()
        client.send_file.return_value.id = 42
        connection = self.enterContext(patch.object(storage, "connect_account"))
        connection.return_value.__aenter__.return_value = client
        self.enterContext(patch.object(storage, "fast_upload", AsyncMock()))
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            default = await channel.initialize_storage()
            self.assertEqual(channel.list_channels(), [default])
            file_id = await storage.upload(
                self.source, channel_id=None, caption=None, workers=1,
                progress=lambda phase, done, total: phases.append(phase),
            )
            selected, files = storage.list_files(limit=1)
        self.assertEqual(output.getvalue(), "")
        self.assertEqual(selected, default)
        self.assertEqual(files[0].file_id, file_id)
        self.assertEqual(files[0].size_bytes, 3)
        self.assertIn(storage.TransferPhase.UPLOAD, phases)

    async def test_queue_failure_retry_and_lock(self):
        self.seed()
        ids = [
            queue.add_upload(1, self.source, channel_id=None, workers=1, caption=None)
            for _ in range(3)
        ]
        with patch.object(storage, "upload", side_effect=["first", OSError("offline")]):
            results = queue.run_pending(1)
            self.assertEqual((await anext(results))[1], "first")
            with self.assertRaisesRegex(RuntimeError, "already running"):
                queue.remove_item(1, ids[2])
            with self.assertRaisesRegex(RuntimeError, "remains pending"):
                await anext(results)
        self.assertEqual([job.id for job in queue.list_pending(1)], ids[1:])
        queue.remove_item(1, ids[1])
        with patch.object(storage, "upload", return_value="third"):
            self.assertEqual([r async for _, r in queue.run_pending(1)], ["third"])
        self.assertEqual(queue.list_pending(1), [])

    async def test_filtered_download_leaves_upload_pending(self):
        self.seed()
        db_manager.record_file(
            1, file_id="stored", channel_id=22, filename="notes.txt",
            size_bytes=3, caption=None, parts=[(42, 3, None)],
        )
        upload_id = queue.add_upload(
            1, self.source, channel_id=None, workers=1, caption=None
        )
        output = self.root / "download.txt"
        queue.add_download(1, "stored", output=output, workers=1)
        client = AsyncMock()
        connection = self.enterContext(patch.object(storage, "connect_account"))
        connection.return_value.__aenter__.return_value = client

        async def download(client, document, writer, **kwargs):
            writer.write(b"abc")

        with patch.object(storage, "download_document", download):
            results = queue.run_pending(1, kind="download")
            self.assertEqual([r async for _, r in results], [str(output)])
        self.assertEqual(output.read_bytes(), b"abc")
        self.assertEqual([job.id for job in queue.list_pending(1)], [upload_id])

    async def test_cli_renders_results(self):
        from mtdrive.cli import create_parser

        self.seed()
        parser = create_parser()
        output = io.StringIO()
        with redirect_stdout(output), patch.object(storage, "upload", return_value="abc"):
            for argv in (
                ["init"], ["channel", "list"], ["ls"], ["status"],
                ["uploadqueue", "add", str(self.source)], ["queue", "list"],
                ["queue", "start"], ["queue", "start"],
            ):
                args = parser.parse_args(argv)
                await args.handler(args)
        for label in ("Archive", "No saved files", "Running upload", "File ID: abc", "No pending"):
            self.assertIn(label, output.getvalue())
