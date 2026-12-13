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
uv run --locked python -m unittest discover -s tests -v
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
| `utils/ui/`, `utils/config.py` | Render Rich output and configure terminal and file logging. |
| `core/account.py`, `core/telegram_client.py` | Manage account selection, profiles, session staging, identity checks, and connection lifetime. |
| `core/channel.py` | Resolve the active account and storage channel, initialize defaults, and manage channels. |
| `core/storage.py` | List, stage, transfer, verify, assemble, and delete files. |
| `core/backup.py` | Discover or create the private backup channel and send SQLite snapshots directly. |
| `core/sync.py`, `core/sync_db.py` | Compare Telegram revisions, resolve conflicts, restore snapshots and atomically apply portable metadata. |
| `core/transfer_queue.py` | Persist transfer requests through the database layer, lock queues, execute jobs, and handle retries. |
| `core/db_manager.py` | Own SQLite schemas, queries, transactions, and metadata updates. |

When adding a feature, implement and test the service first. Then wire it into
the parser, handler, and renderer as needed. Keep these boundaries intact.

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
- Initialization reuses the default channel if one exists. Creating another
  channel must leave the existing default unchanged. `channel set-default`
  updates the active account only and preserves saved queue destinations.
  Trigger automatic sync after the local change when enabled. Reserve
  `backup_mtdrive` for backup and sync documents.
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
- Uploads split nonempty files into parts of at most 2,000,000,000 bytes.
  Preserve part order, sizes, and SHA-256 hashes. Record metadata after all
  parts succeed. Attempt cleanup of sent messages on failure or cancellation.
- Downloads verify part metadata, byte counts, and available hashes before
  publishing the assembled file. Never overwrite a destination or symlink.
- Keep file and channel deletion previews (`--dry-run`) local and read-only.
  File previews and actual deletion must share validation. A channel preview
  counts indexed files only. Telegram may hold additional messages.
- Validate the entire deletion selection against the chosen channel first.
  Delete Telegram messages before removing each file's metadata. Report each
  success independently because later deletions can fail.
- Queue runs process a snapshot in insertion order under a per-account lock.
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
