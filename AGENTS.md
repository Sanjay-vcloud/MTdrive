# MTDrive contributor guide

These instructions apply to the whole repository. MTDrive stores file contents
as Telegram documents in private channels. SQLite holds the local index that
maps file IDs to ordered Telegram messages. Protect both sides of that mapping.

## Getting started

Read `README.md` for user workflows and `pyproject.toml` for dependencies and
the console entry point. Check `git status --short` before editing. Preserve
unrelated work, including existing changes in tracked logs.

Use Python 3.12 or newer and uv. Run these commands from the repository root.

```sh
uv sync --locked
uv run --locked mtdrive --help
uv run --locked --extra tui python -m unittest discover -s tests -v
```

With a populated virtual environment, use `.venv/bin/python -m unittest
discover -s tests -v` for an offline run. The suite lives in `tests/`.
`src/test/path.py` is a standalone path experiment.

## Keep the core independent

**A Python caller must be able to use the services without importing Rich,
argparse, the CLI, or any UI module.** Keep dependencies pointing from the
interface into the core. All paths below are relative to `src/mtdrive/`.

| Location | Responsibility |
| --- | --- |
| `main.py` | Configure logging, run the async handler, translate errors into hints and exit codes. |
| `cli.py` | Define argparse options, parse input, and select handlers. |
| `commands/` | Collect interactive input, pass ordinary Python values to services, and present results. |
| `tui/` | Optional Textual app, navigation, dialogs and background actions. |
| `utils/ui/`, `utils/config.py` | Render Rich output and configure terminal and file logging. |
| `core/account.py`, `core/telegram_client.py` | Manage account selection, profiles, session staging, identity checks, and connection lifetime. |
| `core/channel.py` | Resolve the active account and storage channel, initialize defaults, and manage channels. |
| `core/storage.py` | List, stage, transfer, verify, assemble, and delete files. |
| `core/download_transport.py` | Schedule independent chunk reads and write them at their verified offsets in a staging file. |
| `core/upload_transport.py` | Send upload chunks over TechLabTools connections and honor Telegram rate limits. |
| `core/shared.py`, `core/shared_db.py` | Validate per-channel shared indexes, verify Telegram access and isolate read-only subscriptions. |
| `core/backup.py` | Discover or create the private backup channel and send SQLite snapshots directly. |
| `core/sync.py`, `core/sync_db.py` | Compare Telegram revisions, resolve conflicts, restore snapshots and atomically apply portable metadata. |
| `core/transfer_queue.py` | Persist transfer requests through the database layer, lock queues, execute jobs, and handle retries. |
| `core/db_manager.py` | Own SQLite schemas, queries, transactions, and metadata updates. |

When adding a feature, implement and test the service first. Then wire it into
the parser, handler, and renderer as needed. Keep these boundaries intact.

- Keep Textual behind the optional `tui` extra. Load it lazily through
  `commands/interactive.py` for `interactive` and `-i`. Keep both core and
  ordinary CLI commands usable without it. Run interactive I/O in Textual
  workers, confirm destructive actions and test with `tests/test_tui.py`.
  Update `docs/interactive.md` for changes to bindings or workflows.
- Validate business rules in core even when argparse also checks input.
  Commands should call services directly and leave SQL and workflow decisions
  to core. See `commands/ls.py` and `core/storage.py:list_files`.
- Return typed values, frozen dataclasses, or async iterators. Keep SQLite rows
  internal. Raise exceptions for failures. Keep prompts, prints, CLI flags,
  styling, and process exits out of core. Standard Python logging is fine.
- Pass an async login callback to `account.add_account`. The CLI supplies
  Telethon's interactive `client.start()`. A saved session must never prompt
  implicitly. Use `async with connect_account(...)` for connection cleanup.
- Keep progress optional. Transfers report `(TransferPhase, completed, total)`
  with byte counts and an unknown total of `None`. UI labels belong in
  `utils/ui/progress.py`. Use `contextlib.aclosing` when a consumer may stop
  iterating `run_pending` or `delete_files` early.

## Data and behavior to preserve

- `MTDRIVE_DATA_DIR` defaults to `~/.mtdrive` and is resolved at import time.
  `global.db` stores accounts and the active selection. Each
  `accounts/<account-id>/` contains its own `MTDrive.session`, `metadata.db`,
  and queue lock database. Keep channel, file, and job lookups account-scoped.
  Provide a migration path for existing databases when changing schemas.
- Guided setup uses `setup.sh` or `setup.ps1` and the shared `mtdrive configure`
  command. Keep the device-local credential file outside backup and sync.
- Keep terminal palettes and local theme persistence in `tui/themes.py`.
  The plain-text `theme` file under the data directory is shared across local
  accounts and excluded from backup and sync. Test preview, cancel and restart.
  Keep header and dialog selectors distinct. Check rendered text on small
  terminals and selection contrast with ANSI themes as well as RGB themes.
- Keep standard deferred asyncio task scheduling during interactive sessions.
  Textual's eager task factory can end Telethon's sender loops before connect
  finishes. Exercise the real `run_async` path alongside Pilot's `run_test`.
  Keep login timeouts around individual network waits, never user input.
- Route interactive Stop and Quit through the active worker for all operations.
  Await cleanup before exit, dismiss open forms without submitting them and
  keep unfinished jobs pending. Test cancellation with simulated network waits.
- Interactive account switching selects a locally registered login with a
  saved session file. Keep the one-shot account switch online. Verify identity
  before network operations and bound saved-session verification separately
  from the transfer itself.
- Initialization reuses the default channel if one exists. Creating another
  channel must leave the existing default unchanged. `channel set-default`
  updates the active account only and preserves saved queue destinations.
  Trigger automatic sync after the local change when enabled. Reserve
  `backup_mtdrive` for backup and sync documents.
- Only publish a channel index with explicit owner opt-in. Keep publisher
  digests and member caches in device-local `shared.db`. Never export an
  access hash, unrelated channels or personal sync records to subscribers.
  Recheck membership and shared file identity on every download. Exercise
  both roles using simulated accounts in `tests/test_shared.py`.
- Backup uses SQLite's backup API. Send only the active account's `metadata.db`
  (including queued jobs) by default. Require explicit opt-in for `global.db`.
  Keep sessions and lock files out. Verify the owner-only Telegram channel
  before sending and keep recovery independent of the file index.
- Sync uses an account-specific baseline and explicit deletion markers. Keep
  `sync_deleted` writes in the same transaction as local deletions, including
  cascades. Preserve local queues, sessions, global accounts and automatic
  sync preferences on pull and restore. Verify the index has not changed
  during network operations before committing. Automatic sync is opt-in
  and must never roll back a completed transfer. Exercise changes against
  both simulated devices in `tests/test_sync.py`.
- Keep opt-in startup and periodic merges in `tui/sync_monitor.py`. Use the
  shared operation worker, defer during dialogs and foreground jobs, and
  recheck the account and preference before connecting. Keep `sync.observe`
  task-local and independent of Textual. Never auto-resolve conflicts.
- Uploads split nonempty files into parts of at most 2,000,000,000 bytes.
  Preserve part order, sizes, and SHA-256 hashes. Record metadata after all
  parts succeed. Attempt cleanup of sent messages on failure or cancellation.
- Retry Telegram flood waits at the chunk level with the same file ID,
  index and bytes. Never blindly resend a published document. Verify
  TechLabTools worker compatibility with `tests/test_upload_transport.py`
  when upgrading the dependency.
- Downloads verify part metadata, byte counts, and available hashes before
  publishing the assembled file. Never overwrite a destination or symlink.
- Keep file and channel deletion previews (`--dry-run`) local and read-only.
  File previews and actual deletion must share validation. A channel preview
  counts indexed files only. Telegram may hold additional messages.
- Validate the entire deletion selection against the chosen channel first.
  Delete Telegram messages before removing each file's metadata. Report each
  success independently because later deletions can fail.
- Queue runs process a snapshot in insertion order under a per-account lock.
  Interactive Start now filters that snapshot to the newly enqueued IDs.
  Workers control connections per document. Keep the saved paths, channel,
  and reserved upload ID across retries. Remove only successful jobs. Stop
  on failure or interruption and leave the remaining jobs pending.

## Safe verification

Use temporary directories and real temporary SQLite databases. Set
`MTDRIVE_DATA_DIR` before imports in a fresh process, or patch the module
bindings as shown in `tests/test_services.py`. CLI logging writes to
`logs/` relative to the working directory, independently of the data directory.

Mock Telethon and TechLabTools for routine tests. A temporary data directory
does **not** disable network access. Only exercise live accounts or change
remote data when the user requests that work. Keep `.env`, Telegram API
credentials, login codes, session files, databases, and runtime logs out of
commits and responses.

Exercise new commands through `main.run()` in `tests/test_cli.py`. Verify exit
codes, invalid input and any destructive operation's preview using simulated
clients. Keep the CLI reference in `docs/cli.md` aligned with the parser.
Add regression coverage for changed behavior. Keep the import isolation test
passing and check CLI output separately when changing commands. Update
`README.md` for public behavior changes and this guide when the architecture
or development workflow changes. Report what ran and any unverified behavior.
