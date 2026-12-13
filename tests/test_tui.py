"""Textual Pilot tests use isolated SQLite and simulated Telegram operations."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telethon import TelegramClient
from telethon.errors import SessionPasswordNeededError

from mtdrive import main
from mtdrive.core import account, backup, channel, db_manager as db, storage, sync, telegram_client
from mtdrive.core import transfer_queue as queue

try:
    import textual
except ImportError:
    textual = None


class Launcher(unittest.TestCase):
    def test_optional_dependency_and_alias(self):
        for cmd in ("interactive", "-i"):
            with (
                patch.object(sys, "argv", ["mtdrive", cmd]),
                patch.dict(sys.modules, {"textual": None, "mtdrive.tui.app": None}),
                patch.object(main, "setup_logging"),
                patch.object(main, "print_error") as error,
            ):
                del sys.modules["mtdrive.tui.app"]
                sys.modules["textual.app"] = None
                sys.modules["textual.widgets"] = None
                self.assertEqual(main.run(), 1)
                self.assertIn("--extra tui", error.call_args.args[0])


@unittest.skipUnless(textual, "Install the tui extra to run Textual tests")
class InteractiveLauncher(unittest.IsolatedAsyncioTestCase):
    async def test_startup_sync_and_idle_refresh(self):
        from mtdrive.tui.app import MTDrive

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (account, db):
            self.enterContext(patch.object(module, "DATA_DIR", root))
        db.register_account(1)
        sync.set_automatic(True)
        entered, release = asyncio.Event(), asyncio.Event()

        async def merge(owner, client, mode, prefer):
            self.assertEqual((owner, mode, prefer), (1, "sync", None))
            entered.set()
            await release.wait()
            db.save_channel(1, 25, "Remote", 123, make_default=True)
            return sync.SyncResult(3, 0, 1, (), True)

        app = MTDrive()
        with (
            patch.object(sync, "connect_account"),
            patch.object(sync, "_sync", side_effect=merge) as run,
        ):
            pilot = await self.enterAsyncContext(app.run_test())
            await asyncio.wait_for(entered.wait(), 2)
            self.assertIn("Syncing", str(app.monitor.content))
            app.monitor.due = 0
            app.monitor.tick()
            self.assertEqual(run.await_count, 1)
            release.set()
            await asyncio.wait_for(app.operation.wait(), 2)
            self.assertEqual(app.selected_channel, 25)
            self.assertIn("Synced", str(app.monitor.content))
            app.monitor.tick()
            self.assertFalse(app.busy)
            await pilot.press("question_mark")
            app.monitor.due = 0
            app.monitor.tick()
            self.assertFalse(app.busy)
            await pilot.press("escape")
            app.monitor.tick()
            await asyncio.wait_for(app.operation.wait(), 2)
            self.assertEqual(run.await_count, 2)
            sync.set_automatic(False)
            app.monitor.due = 0
            app.monitor.tick()
            await asyncio.wait_for(app.operation.wait(), 2)
            self.assertEqual(run.await_count, 2)
            self.assertIn("Auto off", str(app.monitor.content))

    async def test_real_launcher_keeps_telethon_loops_running(self):
        # run_test() skips the task factory installed by Textual.run_async().
        from mtdrive.tui.app import MTDrive

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (account, db):
            self.enterContext(patch.object(module, "DATA_DIR", root))
        loop = asyncio.get_running_loop()
        previous = loop.get_task_factory()
        observed = []

        async def probe(pilot):
            # Use Telethon's actual sender with a memory session and no network.
            sender = TelegramClient(None, 1, "test")._sender
            sender.auth_key.key = bytes(256)
            transport = AsyncMock()
            transport.recv = asyncio.Event().wait
            try:
                await sender.connect(transport)
                await asyncio.sleep(0)
                observed.extend([
                    sender._send_loop_handle.done(), sender._recv_loop_handle.done()
                ])
            finally:
                await sender.disconnect()
                pilot.app.exit()

        await asyncio.wait_for(MTDrive().run_async(headless=True, auto_pilot=probe), 5)
        self.assertEqual(observed, [False, False])
        self.assertIs(loop.get_task_factory(), previous)


@unittest.skipUnless(textual, "Install the tui extra to run Textual tests")
class Interactive(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from mtdrive.tui.app import MTDrive

        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (account, db):
            self.enterContext(patch.object(module, "DATA_DIR", self.root))
        db.register_account(1)
        db.save_channel(1, 22, "Archive", 23, make_default=True)
        for i, name in enumerate(("annual.txt", "report.txt")):
            db.record_file(
                1, file_id=f"id{i}", filename=name, size_bytes=i+1,
                channel_id=22, caption=None, parts=[(i+1, i+1, None)],
            )
        self.app = MTDrive()
        self.pilot = await self.enterAsyncContext(self.app.run_test())

    async def click(self, selector):
        self.assertTrue(await self.pilot.click(selector), selector)
        await self.pilot.pause()

    async def test_sync_indicator_failure_conflict_retry_and_switch(self):
        app = self.app
        self.assertFalse(app.busy)
        sync.set_automatic(True)
        comparison = sync.SyncResult(6, 0, 1, ("f:sample",), True)
        with (
            patch.object(sync, "connect_account"),
            patch.object(sync, "_sync", side_effect=[
                OSError("offline"), sync.SyncConflict(comparison),
                sync.SyncResult(7, 0, 1, (), True),
            ]) as run,
        ):
            app.action_reload()
            await self.pilot.pause()
            self.assertIn("Sync failed", str(app.monitor.content))
            self.assertEqual(run.await_count, 1)
            app.go("Sync")
            app.monitor.due = 0
            app.monitor.tick()
            await app.operation.wait()
            self.assertIn("Conflict", str(app.monitor.content))
            self.assertEqual(app.rows, ["f:sample"])
            await self.pilot.press("s")
            self.assertIn("Synced", str(app.monitor.content))
            db.register_account(2)
            db.set_active_account(2)
            app.action_reload()
            self.assertIsNone(app.monitor.last_sync)
            self.assertIsNone(app.sync_result)
            self.assertIn("Auto off", str(app.monitor.content))

    async def test_idle_timer_defers_for_foreground_work_and_bounds_stalled_sync(self):
        app = self.app
        sync.set_automatic(True)
        with (
            patch.object(sync, "connect_account") as connection,
            patch.object(sync, "_sync") as run,
            patch("mtdrive.tui.sync_monitor.TIMEOUT", 0.05),
        ):
            async def stall(*args):
                await asyncio.Event().wait()

            run.side_effect = stall
            app.action_do("theme")
            await self.pilot.pause()
            app.monitor.configure(1)
            app.monitor.tick()
            run.assert_not_called()
            await self.pilot.press("escape")
            app.monitor.tick()
            await asyncio.wait_for(app.operation.wait(), 2)
            self.assertIn("Sync failed", str(app.monitor.content))
            connection.return_value.__aexit__.assert_awaited_once()
            app.monitor.tick()
            self.assertFalse(app.busy)

    async def test_stop_scheduled_sync_and_header_layout(self):
        app = self.app
        await self.pilot.resize_terminal(125, 34)
        await self.pilot.pause()
        self.assertGreater(app.query_one("#brand").region.y, 0)
        self.assertEqual(app.query_one("#brand").region.y, app.monitor.region.y)
        db.save_channel(1, 33, "Empty", 123)
        app.selected_channel = 33
        sync.set_automatic(True)
        entered = asyncio.Event()

        async def blocked(*args):
            entered.set()
            await asyncio.Event().wait()

        with patch.object(sync, "connect_account") as connect, patch.object(sync, "_sync", blocked):
            app.action_reload()
            await asyncio.wait_for(entered.wait(), 2)
            self.assertIn("This channel is empty", str(app.query_one("#empty").content))
            await self.pilot.press("ctrl+c")
            await self.click("#accept")
            self.assertFalse(app.busy)
            self.assertIn("Sync stopped", str(app.monitor.content))
            connect.return_value.__aexit__.assert_awaited_once()
            app.monitor.tick()
            self.assertFalse(app.busy)

    async def test_auto_sync_failure_warns_without_reverting_the_change(self):
        sync.set_automatic(True)
        with (
            patch.object(sync, "_sync", side_effect=OSError("offline")),
            patch.object(self.app, "notify") as notify,
        ):
            await sync.after_change(1, AsyncMock())
            self.assertIn("automatic sync failed", notify.call_args.args[0])
            self.assertEqual(notify.call_args.kwargs["severity"], "warning")

    async def test_navigation_search_selection_and_confirmation(self):
        from mtdrive.tui.dialogs import Prompt

        p, app = self.pilot, self.app
        await p.press("down", "enter", "space", "space")
        self.assertEqual(app.marked, {"id0", "id1"})
        with patch.object(storage, "delete_files") as delete:
            await p.press("delete")
            self.assertIsInstance(app.screen, Prompt)
            await p.press("escape")
            delete.assert_not_called()
        await p.press("slash", "a", "n", "n", "enter")
        self.assertEqual([r.filename for r in app.rows], ["annual.txt"])
        await p.press("escape")
        await self.click("#do-sort")
        self.assertEqual(app.rows[0].filename, "annual.txt")
        self.assertEqual(app.order, "Name A–Z")
        await p.pause(0.3)
        await self.click("#do-sort")
        self.assertEqual(app.order, "Name Z–A")
        self.assertEqual(app.rows[0].filename, "report.txt")
        await p.resize_terminal(50, 15)
        await p.pause()
        self.assertGreater(app.table.size.height, 2)
        await p.press("question_mark", "escape", "ctrl+p")
        self.assertEqual(type(app.screen).__name__, "CommandPalette")
        await p.press("escape")

    async def test_table_widths_after_closing_search_and_hovering(self):
        app, pilot = self.app, self.pilot
        await pilot.resize_terminal(140, 34)
        app.go("My Drive")
        await pilot.pause()

        def table_text():
            return [app.table.render_line(y).text for y in range(3)]

        before = table_text()
        self.assertTrue(all(name in "".join(before) for name in ("annual.txt", "report.txt")))
        await self.click("#do-search")
        await pilot.press("escape")
        for position in ((2, 1), (30, 2), (5, 1)):
            await pilot.hover("#items", offset=position)
            await pilot.pause()
            self.assertEqual(table_text(), before)
        for col in app.table.ordered_columns:
            self.assertFalse(col.auto_width)

    async def test_refresh_keeps_highlight_and_failed_view_clears_rows(self):
        app, p = self.app, self.pilot
        app.go("My Drive")
        await p.press("down")
        selected = app.current()
        await p.press("r")
        self.assertEqual(app.current(), selected)

        with patch.object(channel, "list_channels", side_effect=OSError("offline")):
            app.go("Accounts")
            self.assertEqual(app.rows, [])
            self.assertFalse(app.table.display)
        await p.press("r")
        self.assertEqual(app.current().account_id, 1)

    def rendered_text(self):
        return "\n".join(row.text for row in self.app.screen._compositor.render_strips())

    async def test_folder_path_visible_after_navigation_and_resize(self):
        app, p = self.app, self.pilot
        app.go("My Drive")
        base = self.root / "sample directory"
        child = base / "a longer path with spaces" / "destination"
        child.mkdir(parents=True)
        for shortcut in ("d", "u"):
            await p.resize_terminal(140, 35)
            with patch.object(Path, "cwd", return_value=base):
                await p.press(shortcut)
            self.assertIn(str(base), self.rendered_text())
            await p.press("down", "enter", "down", "enter")
            self.assertIn(str(child), self.rendered_text())
            await p.resize_terminal(40, 12)
            await p.pause()
            self.assertIn("destination", self.rendered_text())
            self.assertIn("Choose folder" if shortcut == "d" else "Add files", self.rendered_text())
            await p.press("backspace")
            self.assertIn("longer path with spaces", self.rendered_text())
            await p.press("escape")

    async def test_long_titles_toolbar_order_and_compact_theme_picker(self):
        from mtdrive.tui.navigation import PAGES

        app, p = self.app, self.pilot
        db.save_channel(1, 22, "資料 " * 60, 23)
        app.action_reload()
        for size in ((80, 25), (90, 28), (40, 12), (32, 10)):
            await p.resize_terminal(*size)
            await p.pause()
            self.assertEqual(app.query_one("#title").size.height, 1)
            self.assertIn("report.txt", self.rendered_text())
            self.assertIn("Quit", self.rendered_text())
        await p.press("t")
        self.assertIn("Iris", self.rendered_text())
        await p.press("down", "down", "down", "down", "down")
        self.assertIn("High-Contrast", self.rendered_text())
        await p.resize_terminal(80, 24)
        await p.pause()
        self.assertIn("Dark", self.rendered_text())
        await p.press("escape")
        for page, actions in PAGES.items():
            app.go(page)
            await p.pause()
            toolbar = app.query_one("#tools")
            buttons = [button for button in toolbar.children if button.display]
            self.assertEqual([button.id[3:] for button in buttons], list(actions))
            self.assertTrue(all(toolbar.region.contains_region(b.region) for b in buttons), page)

    async def test_all_theme_text_and_selection_contrast(self):
        from textual.color import Color
        from mtdrive.tui.themes import _luminance

        app, p = self.app, self.pilot
        app.go("My Drive")
        for theme in app.available_themes:
            app.theme = theme
            await p.pause()
            with self.subTest(theme=theme):
                labels = set()
                for row in app.screen._compositor.render_strips():
                    for segment in row:
                        text = segment.text.strip()
                        if not any(char.isalnum() for char in text):
                            continue
                        labels.add(text)
                        ink, paper = segment.style.color, segment.style.bgcolor
                        if app.current_theme.ansi:
                            if text == "report.txt" or "◇" in text:
                                self.assertNotEqual(ink, paper)
                            continue
                        low, high = sorted(
                            _luminance(Color(*color.get_truecolor())) + 0.05
                            for color in (ink, paper)
                        )
                        self.assertGreaterEqual(high / low, 4.5, (theme, text))
                self.assertTrue({"File", "report.txt", "Upload", "Delete"} <= labels)

    async def test_ansi_selection_in_menu_table_and_theme_preview(self):
        app, p = self.app, self.pilot
        app.go("Settings")
        for theme in ("ansi-light", "ansi-dark"):
            app.theme = theme
            app.action_reload()
            await p.pause()
            segments = [
                segment for row in app.screen._compositor.render_strips() for segment in row
                if "⚙" in segment.text or segment.text.strip() == theme.title()
            ]
            self.assertEqual(len(segments), 2)
            for segment in segments:
                self.assertNotEqual(segment.style.color, segment.style.bgcolor)
        await p.press("t")
        await p.resize_terminal(40, 12)
        await p.pause()
        self.assertIn("Ansi-Dark", self.rendered_text())
        await p.press("escape")

    async def test_short_dialog_keeps_actions_and_queue_details_visible(self):
        from mtdrive.tui.dialogs import Prompt, TransferChoice

        app, p = self.app, self.pilot
        await p.resize_terminal(40, 12)
        await app.push_screen(Prompt("Confirm", "A long description " * 25, value="sample"))
        await p.pause()
        self.assertIn("Continue", self.rendered_text())
        self.assertIn("sample", self.rendered_text())
        await p.press("escape")
        await app.push_screen(TransferChoice("A very long destination " * 25))
        await p.pause()
        for label in ("Cancel", "Queue", "Start now"):
            self.assertIn(label, self.rendered_text())
        await p.press("escape")
        dest = self.root / "download" / "report.txt"
        dest.parent.mkdir()
        queue.add_download(1, "id0", output=dest, workers=1)
        app.go("Queue")
        await p.press("enter")
        self.assertEqual(app.screen.message.splitlines()[0], str(dest))
        self.assertIn("id0", app.screen.message)
        await p.press("escape")

    async def test_picker_has_one_mark_for_manual_and_list_path(self):
        from textual.coordinate import Coordinate
        from textual.widgets import DataTable, Input

        folder = self.root / "folder"
        folder.mkdir()
        file = folder / "sample"
        file.write_bytes(b"sample")
        alias = self.root / "alias"
        alias.symlink_to(folder, target_is_directory=True)
        with patch.object(Path, "cwd", return_value=self.root):
            await self.pilot.press("u")
        field = self.app.screen.query_one(Input)
        field.focus()
        field.value = str(alias / file.name)
        await self.pilot.press("enter")
        table = self.app.screen.query_one(DataTable)
        self.assertEqual(table.get_cell_at(Coordinate(1, 0)), "✓")
        self.assertEqual(self.app.screen.marked, {file})
        await self.pilot.press("down", "space")
        self.assertEqual(self.app.screen.marked, set())

    async def test_sync_confirmation_stays_bound_to_original_account(self):
        app, p = self.app, self.pilot
        entered, release = asyncio.Event(), asyncio.Event()
        comparison = sync.SyncResult(5, 1, 2, ("f:abc",), False)

        async def synchronize(mode, **kwargs):
            if mode == "status":
                entered.set()
                await release.wait()
            return comparison

        app.go("Sync")
        await p.pause()
        with patch.object(sync, "synchronize", side_effect=synchronize) as run:
            await self.click("#do-resolve")
            await asyncio.wait_for(entered.wait(), 1)
            db.register_account(2)
            db.set_active_account(2)
            await p.press("r")
            self.assertEqual(app.owner, 2)
            release.set()
            await p.pause()
            await asyncio.wait_for(app.operation.wait(), 1)
            run.assert_awaited_once_with("status")
            self.assertIsNone(app.sync_result)

    async def test_upload_and_run_only_marked_jobs(self):
        p, app = self.pilot, self.app
        earlier = self.root / "older"
        earlier.write_bytes(b"sample")
        previous = queue.add_upload(1, earlier, workers=1, channel_id=None, caption=None)
        folder = self.root / "input"
        folder.mkdir()
        for name in ("Day10.mkv", "day2.mkv"):
            (folder / name).write_bytes(b"content")
        with patch.object(Path, "cwd", return_value=folder):
            await p.press("u")
            self.assertEqual([f.name for f in app.screen.paths[1:]], ["day2.mkv", "Day10.mkv"])
            await p.press("down", "space", "down", "space")
            self.assertEqual(len(app.screen.marked), 2)
            await self.click("#accept")
        with patch.object(storage, "upload", return_value="uploaded") as upload:
            await self.click("#now")
            self.assertEqual(
                [call.args[0].name for call in upload.await_args_list], ["day2.mkv", "Day10.mkv"]
            )
        self.assertEqual([j.id for j in queue.list_pending(1)], [previous])

    async def test_stop_backup_from_another_page_and_retry(self):
        app, p = self.app, self.pilot
        with patch.object(backup, "backup") as run:
            async def blocked(**kwargs):
                await asyncio.Event().wait()

            run.side_effect = blocked
            await p.press("b")
            app.go("Accounts")
            await p.pause()
            self.assertTrue(app.query_one("#do-stop").display)
            await p.press("ctrl+c", "ctrl+c", "escape")
            self.assertTrue(app.busy)
            await self.click("#do-stop")
            await self.click("#accept")
            self.assertFalse(app.busy)
            self.assertTrue(app.operation.is_cancelled)
            self.assertFalse(app.query_one("#do-stop").display)
            run.side_effect = None
            run.return_value = SimpleNamespace(documents=["metadata.db"])
            await p.press("b")
            self.assertIn("Backed up", str(app.activity_line.content))

    async def test_sync_finishes_while_stop_prompt_is_open(self):
        app, p = self.app, self.pilot
        release = asyncio.Event()

        async def synchronize(mode, **kwargs):
            await release.wait()
            return sync.SyncResult(5, 1, 2, (), False)

        with patch.object(sync, "synchronize", synchronize):
            await p.press("s", "ctrl+c")
            release.set()
            await asyncio.wait_for(app.operation.wait(), 1)
            await self.click("#accept")
            self.assertFalse(app.operation.is_cancelled)
            self.assertIn("Revision 5", str(app.activity_line.content))

    async def test_quit_waits_for_backup_cleanup(self):
        app, p = self.app, self.pilot
        cleaned = asyncio.Event()

        async def blocked(**kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                cleaned.set()

        with patch.object(backup, "backup", blocked), patch.object(app, "exit") as quit_app:
            await p.press("b", "q")
            quit_app.assert_not_called()
            await self.click("#accept")
            self.assertTrue(cleaned.is_set())
            quit_app.assert_called_once()

    async def test_stop_and_quit_from_account_form(self):
        app, p = self.app, self.pilot
        app.go("Accounts")
        await p.pause()
        with patch.object(app, "exit") as quit_app:
            await self.click("#do-add")
            await p.press("q", "ctrl+c")
            quit_app.assert_not_called()
            self.assertFalse(app.busy)
            await self.click("#do-add")
            await p.press("ctrl+q")
            self.assertFalse(app.busy)
            quit_app.assert_called_once()

    async def test_progress_navigation_and_stop(self):
        app, p = self.app, self.pilot
        queue.add_download(1, "id0", output=self.root / "new", workers=1)
        entered = asyncio.Event()

        async def download(*args, progress, **kwargs):
            progress(storage.TransferPhase.DOWNLOAD, 50, 100)
            entered.set()
            await asyncio.Event().wait()

        with patch.object(storage, "download", download):
            app.go("Queue")
            await p.pause()
            await self.click("#do-start")
            await asyncio.wait_for(entered.wait(), 1)
            self.assertEqual(app.bar.progress, 50)
            await p.press("escape", "up", "enter")
            self.assertEqual(app.page, "Downloads")
            self.assertTrue(app.transferring)
            await self.click("#do-stop")
            await self.click("#accept")
            self.assertFalse(app.transferring)
            self.assertEqual(len(queue.list_pending(1)), 1)
            await self.click("#do-remove")
            await self.click("#accept")
            self.assertEqual(queue.list_pending(1), [])

    async def test_backup_sync_and_restore_confirmation(self):
        app, p = self.app, self.pilot
        app.go("Backup")
        await p.pause()
        with (
            patch.object(sync, "list_backups", return_value=[(4, "Today")]),
            patch.object(sync, "restore", return_value=sync.RestoreResult(4, 1, 2, None)) as restore,
        ):
            await self.click("#do-snapshots")
            await self.click("#do-restore")
            restore.assert_not_awaited()
            await self.click("#accept")
            restore.assert_awaited_once_with(message_id=4, replace=True)
        app.go("Sync")
        await p.pause()
        comparison = sync.SyncResult(5, 1, 2, ("f:abc",), False)
        with patch.object(sync, "synchronize", return_value=comparison) as run:
            await self.click("#do-status")
            self.assertEqual(app.rows, ["f:abc"])
            await self.click("#do-resolve")
            await p.press(*"local", "enter")
            await self.click("#accept")
            run.assert_awaited_with("sync", prefer="local")

    async def test_switch_click_updates_account_and_keeps_highlight_offline(self):
        p, app = self.pilot, self.app
        db.register_account(2, first_name="Second")
        db.save_channel(2, 33, "Other", 42, make_default=True)
        for owner in (1, 2):
            account._session_path(owner).touch()
        app.go("Accounts")
        await p.pause()
        with patch("mtdrive.core.telegram_client.connect_account") as connect:
            await p.click("#items", offset=(2, 2))
            self.assertEqual(app.current().account_id, 2)
            await self.click("#do-switch")
            self.assertEqual(db.get_active_account(), 2)
            self.assertEqual(app.owner, 2)
            self.assertEqual(app.selected_channel, 33)
            self.assertEqual(app.current().account_id, 2)
            self.assertEqual(app.table.get_row_at(1)[-1].plain, "Yes")
            self.assertIn("Second", str(app.activity_line.content))
            self.assertTrue(app.operation.is_finished)
            app.table.focus()
            await p.press("enter")
            self.assertIn("already active", str(app.activity_line.content))
            app.go("My Drive")
            self.assertEqual(app.rows, [])
            app.go("Accounts")
            self.assertEqual(app.current().account_id, 2)
            await p.press("up", "enter")
            self.assertEqual(db.get_active_account(), 1)
            connect.assert_not_called()

    async def test_missing_session_keeps_previous_account_and_allows_retry(self):
        db.register_account(2)
        self.app.go("Accounts")
        await self.pilot.press("down", "enter")
        self.assertIn("No saved Telegram session", str(self.app.activity_line.content))
        self.assertEqual(db.get_active_account(), 1)
        self.assertEqual(self.app.current().account_id, 2)
        account._session_path(2).touch()
        await self.pilot.press("enter")
        self.assertEqual(db.get_active_account(), 2)

    async def test_theme_preview_cancel_and_persistence(self):
        from mtdrive.tui.app import MTDrive

        app, p = self.app, self.pilot
        self.assertEqual(app.theme, "ember")
        await p.press("t", "down")
        self.assertEqual(app.theme, "tide")
        await p.press("escape")
        self.assertEqual(app.theme, "ember")
        self.assertFalse((self.root / "theme").exists())
        await p.resize_terminal(50, 15)
        await p.press("t", "down", "down", "enter")
        self.assertEqual(app.theme, "grove")
        self.assertEqual(app.page, "Dashboard")
        self.assertEqual(MTDrive().theme, "grove")
        await p.press("t", "down")
        self.assertEqual(app.theme, "iris")
        await p.press("ctrl+c")
        self.assertEqual(app.theme, "grove")
        (self.root / "theme").write_text("unknown")
        self.assertEqual(MTDrive().theme, "ember")

    async def test_read_only_shared_drive_workflow(self):
        import hashlib
        import json
        from mtdrive.core import shared, shared_db

        app, p = self.app, self.pilot
        drive = shared.Drive(70, "Films", 44, 1)
        digest = hashlib.sha256(b"abc").hexdigest()
        payload = json.dumps({"channel_id": 70, "files": [{
            "file_id": "id0", "filename": "Movie.mkv", "total_parts": 1, "size_bytes": 3,
            "sha256": digest, "created_at": "2026", "parts": [
                {"part_index": 0, "message_id": 1, "size_bytes": 3, "sha256": digest}],
        }]}).encode()

        async def connect(channel_id, *, connect):
            self.assertTrue(connect)
            shared_db.save(1, drive, payload, None)
            return drive

        app.go("Channels")
        await p.pause()
        with patch.object(shared, "publish") as publish:
            await self.click("#do-share")
            publish.assert_not_awaited()
            await self.click("#accept")
            publish.assert_awaited_once_with(22, disable=False)
        app.go("Shared Drives")
        await p.pause()
        with patch.object(shared, "discover", return_value=[drive]), patch.object(shared, "refresh", connect):
            await self.click("#do-discover")
            await self.click("#do-connect")
            await self.click("#accept")
        self.assertEqual(app.shared_drive, 70)
        self.assertEqual(app.rows[0].filename, "Movie.mkv")
        self.assertFalse(app.query_one("#do-delete").display)
        await p.press("u", "delete")
        self.assertFalse(app.busy)
        await p.press("slash", "m", "o", "enter")
        self.assertEqual(app.page, "Shared Drives")
        with patch.object(Path, "cwd", return_value=self.root):
            await p.press("d")
            await self.click("#accept")
            await self.click("#later")
        job, = queue.list_pending(1)
        self.assertEqual(job.drive_id, 70)
        self.assertEqual(Path(job.path).name, "Movie.mkv")
        with patch.object(shared, "refresh_all") as refresh:
            app.monitor.refresh_due = 0
            app.monitor.tick()
            await app.operation.wait()
            refresh.assert_awaited_once_with(1)
        await self.click("#do-drives")
        await self.click("#do-disconnect")
        await self.click("#accept")
        self.assertEqual(shared.connections(), [])

    async def test_settings_accounts_and_channels(self):
        p, app = self.pilot, self.app
        app.go("Settings")
        await p.press("enter")
        await p.press("down", "down", "down", "down", "enter")
        self.assertEqual(app.theme, "linen")
        self.assertEqual(app.table.get_cell_at((0, 1)).plain, "Linen")
        await self.click("#do-connections")
        await p.press("ctrl+a", "ctrl+k", "6", "enter")
        self.assertEqual(app.connections, 6)
        self.enterContext(patch.object(sync, "connect_account"))
        self.enterContext(patch.object(sync, "_sync", return_value=sync.SyncResult(1, 0, 0, (), True)))
        await self.click("#do-automatic")
        await self.click("#accept")
        self.assertTrue(sync.is_automatic())
        app.go("Accounts")
        await p.pause()
        with patch.object(account, "logout_account") as logout:
            await self.click("#do-logout")
            await p.press("escape")
            logout.assert_not_awaited()
        app.go("Channels")
        with patch.object(channel, "delete_channel") as delete:
            await p.press("delete", "escape")
            delete.assert_not_awaited()
        await p.press("enter")
        self.assertEqual(app.page, "My Drive")

    async def test_add_prompts_first_cancel_connection_then_retry(self):
        app, p = self.app, self.pilot
        app.go("Accounts")
        await p.pause()
        client = AsyncMock()
        client.connect.side_effect = asyncio.Event().wait
        client.get_me.return_value = SimpleNamespace(
            id=2, first_name="New", username=None, bot=False, premium=False
        )

        def create_client(path, *args):
            Path(path).touch()
            return client

        with (
            patch.object(telegram_client, "DATA_DIR", self.root),
            patch.object(telegram_client, "_get_credentials", return_value=(1, "test")),
            patch.object(telegram_client, "TelegramClient", create_client),
        ):
            await self.click("#do-add")
            client.connect.assert_not_called()
            await p.press(*"123", "enter")
            self.assertIn("Connecting", str(app.activity_line.content))
            await p.press("escape")
            await p.pause()
            self.assertTrue(app.operation.is_finished)
            self.assertIn("cancelled", str(app.activity_line.content))
            client.disconnect.assert_awaited_once()
            self.assertEqual(db.get_active_account(), 1)
            self.assertFalse(account._session_path(2).exists())

            client.connect.side_effect = None
            await self.click("#do-add")
            await p.press(*"123", "enter")
            await p.pause()
            await p.press(*"456", "enter")
            await p.pause()
            self.assertEqual([u.account_id for u in app.rows], [1, 2])
            self.assertEqual(app.owner, 1)
            self.assertTrue(account._session_path(2).exists())
            self.assertEqual(client.connect.await_count, 2)
            client.get_me.assert_awaited_once()

    async def test_login_callbacks_are_modal_and_password_is_masked(self):
        from textual.widgets import Input

        client = AsyncMock()
        client.sign_in.side_effect = [SessionPasswordNeededError(None), None]

        async def login(callback):
            await callback(client)
            return "Sample", 1

        self.app.go("Accounts")
        await self.pilot.pause()
        with patch.object(account, "add_account", login):
            await self.click("#do-add")
            await self.pilot.press(*"12345", "enter")
            await self.pilot.pause()
            self.assertTrue(self.app.screen.query_one(Input).password)
            await self.pilot.press(*"1111", "enter")
            await self.pilot.pause()
            self.assertTrue(self.app.screen.query_one(Input).password)
            await self.pilot.press(*"test", "enter")
            client.sign_in.assert_awaited_with(password="test")

    async def test_queue_download_to_chosen_folder(self):
        self.app.go("My Drive")
        with patch.object(Path, "cwd", return_value=self.root):
            await self.pilot.press("space", "space", "d")
            await self.click("#accept")
            await self.click("#later")
        jobs = queue.list_pending(1)
        self.assertEqual({Path(job.path) for job in jobs}, {
            self.root / "annual.txt", self.root / "report.txt",
        })
        self.assertEqual({job.kind for job in jobs}, {"download"})
