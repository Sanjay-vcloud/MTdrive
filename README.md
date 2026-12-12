# MTDrive

MTDrive is a Python CLI for personal file storage backed by Telegram.

```sh
uv run mtdrive --help
uv run mtdrive status
```

`status` shows the active account and saved logins. Run `uv run mtdrive init`
to create the active account's default private storage channel. Use
`uv run mtdrive channel list` to find an alternative channel ID.

## List files

```sh
uv run mtdrive ls
uv run mtdrive ls --channel 123456789 --limit 10
```

`ls` reads saved file metadata for the active account from SQLite. It shows
the default channel unless you pass `--channel` and lists the newest files
first. Use the displayed file ID with `mtdrive download`.

## Upload and download

```sh
uv run mtdrive upload ./archive.zip
uv run mtdrive upload ./archive.zip --channel 123456789 --caption "Backup" --workers 4
uv run mtdrive download FILE_ID --output ./restored.zip --workers 4
```

Upload prints a file ID. It sends one file to the default channel unless
`--channel` is provided. The first document uses the supplied caption or
the file ID. Files up to 2 GB (2,000,000,000 bytes) use one Telegram document.
Larger files are split into 2 GB documents plus any remainder. For example,
a 5 GB file uses three documents of 2 GB, 2 GB, and 1 GB.
[TechLabTools](https://pypi.org/project/techlabtools/) transfers each document
using up to `--workers` parallel connections (default four), including files
stored as one document. Telethon uses `cryptg` for encryption acceleration.

Download defaults to the original filename in the current directory. The
destination directory must exist and the destination file must be new.
MTDrive verifies the part sizes and available SHA-256 hashes, then assembles
the file in the original order. Upload stages parts on disk. Download needs
space for both the temporary parts and the assembled file in the destination
directory.

## Delete files

```sh
uv run mtdrive delete FILE_ID
uv run mtdrive delete FILE_ID_1 FILE_ID_2 --channel 123456789
```

Use the IDs from `mtdrive ls`. Omit `--channel` to use the default channel.
MTDrive validates that every ID belongs to the selected channel before
deleting anything. It deletes the Telegram documents for each file and then
removes its local metadata. If Telegram rejects a deletion, the command stops
and any files already reported as deleted stay deleted.

## Transfer queue

```sh
uv run mtdrive uploadqueue add ./archive.zip --workers 4 --caption "Backup"
uv run mtdrive uploadqueue add ./notes.pdf --channel 123456789
uv run mtdrive downloadqueue add FILE_ID --output ./restored.zip
uv run mtdrive queue list
uv run mtdrive queue start
```

Jobs are saved per account. Adding an upload records the channel selected at
that time. Adding a download saves its absolute output path. `queue start`
runs the jobs present at startup in insertion order, one at a time. Use
`uploadqueue start` or `downloadqueue start` to run only that transfer type.
`--worker` is an alias for `--workers` on queue add commands.

A failed or interrupted job stays in the queue along with later jobs.
Successful jobs are removed. Resolve the issue and run the queue again, or
skip a job with `uv run mtdrive queue remove JOB_ID`. If a download already
published its output before interruption, MTDrive preserves the file and
reports the existing destination on retry.

## Where to read the code

1. `main.py` starts the CLI and runs the chosen async command.
2. `cli.py` defines the arguments and dispatches to `commands/`.
3. `core/account.py`, `core/channel.py`, and `core/storage.py` hold the
   account, storage channel, and file transfer services.
4. `core/db_manager.py` manages SQLite schemas and metadata.
5. `core/transfer_queue.py` prepares and executes persisted transfer jobs.
6. `core/telegram_client.py` opens a saved Telethon session or stages an
   interactive login and always disconnects when the context exits.

## Local data

MTDrive stores its data in `~/.mtdrive` by default. Set `MTDRIVE_DATA_DIR`
to use another directory. A new data directory starts with an empty account
registry.

- `global.db` stores account profiles and login state in `accounts` and the
  active account in `app_settings`.
- `accounts/<account-id>/MTDrive.session` stores the Telethon session.
- `accounts/<account-id>/metadata.db` stores channels, files, and
  ordered file parts, including file and part SHA-256 metadata. Deleting a channel from SQLite cascades to its
  files and parts.

The Telegram client reads `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from
the environment. Keep the data directory private because it contains session
credentials.
