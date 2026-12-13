# Development and Python API

## Project layout

The package lives under [src/mtdrive](../src/mtdrive/). The dependency
direction goes from interface to services. A script can import core services
without importing Rich or the argument parser.

```text
main.py → cli.py → commands/ → core/ → SQLite and Telegram
                       │
                       └────→ utils/ui/ → Rich
```

## Interactive adapter

The interactive command lazily imports `tui/app.py`. Textual is installed
only with the `tui` extra. Navigation and layout live in `tui/navigation.py`
and `tui/drive.tcss`. Dialogs handle terminal input. `tui/operations.py` runs
async actions in Textual workers. Both interfaces use the same core services.
The interactive scheduler in `tui/sync_monitor.py` uses the same operation
worker as foreground commands. The task-local `sync.observe` callback reports
the account, mode and start or outcome of each sync, including those triggered
by file and channel changes. The queue runner accepts an optional set of job IDs to isolate immediate
transfers from earlier jobs and still holds the normal per-account lock.

## Using the core from Python

With an active account and a default channel, a script can read local metadata
without a terminal or a Telegram connection.

```python
from mtdrive.core import account, channel, storage

active_id, profiles = account.get_account_status()
channels = channel.list_channels()
selected, files = storage.list_files(limit=10)
names = [file.filename for file in files]
```

The services in `mtdrive.core` return data or raise exceptions. The CLI owns
prompts, command hints, and Rich rendering. For a new login, pass an async
function to `await account.add_account(login)`. It receives a connected Telethon
client and must sign it in. Saved sessions never prompt automatically.

Uploads and downloads accept an optional `progress(phase, completed, total)`
callback. The phase is a `storage.TransferPhase` and byte totals may be
`None`. For queued work, iterate over `transfer_queue.run_pending(account_id)`
to receive each successful `(job, result)` pair. Use `contextlib.aclosing` if
the caller may exit the loop early so the account lock is released immediately.

For example, an application can inspect sync status without rendering a table.
Calling the coroutine contacts Telegram with the active account.

```python
from mtdrive.core import sync

async def pending_changes():
    result = await sync.synchronize("status")
    return result.incoming, result.outgoing, result.conflicts
```

Call `await pending_changes()` inside an existing event loop. The CLI owns
its own event loop through `asyncio.run`.

## Where to read the code

1. `main.py` starts the CLI and runs the chosen async command.
2. `cli.py` defines the arguments and dispatches to `commands/`.
3. `core/account.py`, `core/channel.py`, and `core/storage.py` hold the
   account, storage channel, and file transfer services.
4. `core/db_manager.py` manages SQLite schemas and metadata.
5. `core/transfer_queue.py` prepares and executes persisted transfer jobs.
6. `core/telegram_client.py` opens a saved Telethon session or stages a
   caller-provided login and always disconnects when the context exits.
7. `core/backup.py` verifies the backup channel and uploads SQLite snapshots.
8. `core/sync.py` merges revisions and restores backups. `core/sync_db.py`
   reads and applies the portable metadata in SQLite transactions.


## SQLite and local state

The data root defaults to `~/.mtdrive`. The process resolves
`MTDRIVE_DATA_DIR` when importing the account module. Set it in the shell
before starting Python. Files are created as needed.

```text
~/.mtdrive/
├── global.db
└── accounts/
    └── <account-id>/
        ├── MTDrive.session
        ├── metadata.db
        ├── shared.db
        ├── queue-lock.db
        ├── auto-sync
        └── before-restore-<suffix>/
            └── metadata.db
```

| Database | Tables and responsibility |
| --- | --- |
| `global.db` | `accounts` stores profiles and local login flags. `app_settings` stores the active ID. |
| `metadata.db` | `channels` → `files` → `file_parts` associates a file with ordered Telegram message IDs. Foreign keys cascade deletions. |
| `metadata.db` | `transfer_jobs` holds the per-account queue. `sync_state` stores the baseline and revision. `sync_deleted` records deleted IDs. |
| `shared.db` | Local channel subscriptions, cached member indexes and publisher revision checksums. |
| `metadata.db` | Optional `shared_downloads` rows bind queued job IDs to shared channels and expected checksums. |
| `queue-lock.db` | A separate SQLite transaction serializes queue runs and removals. |

The `auto-sync` marker enables sync for the device and account. The session
file contains authentication material. Keep the entire directory private.

## Development checks

```sh
uv sync --locked --extra tui
uv run --locked --extra tui python -m unittest discover -s tests -v
uv run --locked python -m compileall -q src/mtdrive tests
uv run --locked mtdrive --help
```

With a populated virtual environment, run
`.venv/bin/python -m unittest discover -s tests -v` offline. The suite uses
temporary SQLite databases and simulated Telegram clients. Setting a temporary
data directory alone does not prevent network calls.

- [Textual Pilot tests](../tests/test_tui.py) simulate keyboard and mouse
  interactions, confirmation dialogs and transfer cancellation. Without the
  optional extra, UI tests skip and the launcher still checks the install hint.
- [CLI workflows](../tests/test_cli.py) exercise the entry point with temporary
  SQLite databases, simulated Telegram requests and mocked transfer functions.
  They cover exit codes, dry runs, channel defaults and multipart integrity.
- [Service tests](../tests/test_services.py) cover headless imports, account
  callbacks, transfers, queue locking, retries and CLI rendering.
- [Backup tests](../tests/test_backup.py) check channel ownership, database
  snapshots and cleanup.
- [Sync tests](../tests/test_sync.py) simulate two devices, conflicting edits,
  concurrent revisions, deletion propagation and restoration.

For a new feature, add the service and regression tests, then expose it
through the parser, handler and UI. Keep prompts, CLI flags and process exit
codes out of the services. See [AGENTS.md](../AGENTS.md) for project conventions.

[Documentation index](README.md) · [Project README](../README.md)
