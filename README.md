# MTDrive

MTDrive is a Python command-line tool for storing personal files in private
Telegram channels. Upload a file, keep its MTDrive file ID, and use that ID
to download and verify the file later.

Telegram holds the documents. A local SQLite index maps each file ID to its
channel, ordered message IDs, sizes and SHA-256 hashes. **Back up the index**
so you can recover that mapping after losing a device.

[Installation](#installation) · [Quick start](#quick-start) · [Command reference](docs/cli.md) · [Backup and sync](docs/recovery.md) · [Troubleshooting](docs/troubleshooting.md) · [Python API](docs/development.md)

## Features

- Switch between Telegram accounts with separate indexes and transfer queues.
- Organize files across private channels and list them from local metadata.
- Split large files into documents of up to 2,000,000,000 bytes each and
  verify the parts before publishing a download.
- Queue transfers for later and retry jobs that failed or were interrupted.
- Save SQLite snapshots and restore a selected version of the file index.
- Merge metadata across devices with conflict detection and optional automatic sync.

## Installation

Use Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), and a Telegram
user account. Run the following from the project root, where `pyproject.toml`
and `uv.lock` live.

```sh
uv sync --locked
uv run mtdrive --version
uv run mtdrive --help
```

### Configure Telegram

Obtain an API ID and API hash for your application from
[Telegram's developer portal](https://my.telegram.org/apps). Set them in
your shell or edit a local `.env` file in the project root. Replace both
example values with your own.

```dotenv
TELEGRAM_API_ID=12345678
TELEGRAM_API_HASH=replace_with_your_api_hash
```

| Setting | Purpose |
| --- | --- |
| `TELEGRAM_API_ID` | Positive numeric application ID for Telegram connections. |
| `TELEGRAM_API_HASH` | Application credential paired with the API ID. |
| `MTDRIVE_DATA_DIR` | Optional data directory. Defaults to `~/.mtdrive`. Export this in the shell before launching MTDrive. |

The data directory is resolved before MTDrive loads Telegram credentials
from `.env`. Changing directories gives you a different account registry.
Keep credentials, login codes and session files private.

## Quick start

### 1. Sign in

```sh
uv run mtdrive account add
uv run mtdrive status
```

Follow the phone, verification code and two-step password prompts as
applicable. Check the active account in `status`. If you already had an
active account, use `uv run mtdrive account switch ACCOUNT_ID` to change it.

### 2. Choose the right starting point

| Situation | Next command |
| --- | --- |
| First time using MTDrive | `uv run mtdrive init` creates the default private channel. |
| Second device with an existing sync history | `uv run mtdrive sync pull` retrieves the shared index. |
| Lost local data and have a backup | `uv run mtdrive restore --list` shows snapshots. Use `uv run mtdrive restore` for the latest. |

On a new device, pull or restore **before** running `init` to avoid creating
a second default channel. Check the result with `uv run mtdrive channel list`.

### 3. Upload and download a file

Try an existing, nonempty file. This example uses the project's README.

```sh
uv run mtdrive upload ./README.md --caption "MTDrive guide"
uv run mtdrive ls --limit 10
```

Copy the **file ID** from the upload result or listing. Replace `FILE_ID`
below with that value. Choose a new output filename in an existing directory.

```sh
uv run mtdrive download FILE_ID --output ./README.downloaded.md
```

MTDrive refuses to overwrite an existing destination. The upload stages
parts in a temporary directory. Allow enough free space on download for
both the parts and the assembled file.

### 4. Protect the index

```sh
uv run mtdrive backup
```

This saves the active account's `metadata.db`, including pending queue jobs,
in an owner-only Telegram channel named `backup_mtdrive`. Reserve that name
for backups and sync. MTDrive creates
that channel if it is missing. Each run adds a new snapshot.

**Keep an independent copy of important files.** Backups and sync revisions
contain metadata. They cannot recover documents deleted from Telegram.
MTDrive adds no application-level encryption to uploaded files, database
snapshots or sync documents. Keep the backup channel private.

## Everyday commands

Replace uppercase placeholders with your own values. Use `--help` after any
command to see its options.

| Task | Command |
| --- | --- |
| Show signed-in accounts | `uv run mtdrive status` |
| Create a separate channel | `uv run mtdrive channel create "Photos"` |
| Change the default channel | `uv run mtdrive channel set-default CHANNEL_ID` |
| List a channel's files | `uv run mtdrive ls --channel CHANNEL_ID` |
| Upload to that channel | `uv run mtdrive upload ./photo.jpg --channel CHANNEL_ID` |
| Queue an upload | `uv run mtdrive uploadqueue add ./archive.zip` |
| Queue a download | `uv run mtdrive downloadqueue add FILE_ID --output ./copy.zip` |
| Inspect pending jobs | `uv run mtdrive queue list` |
| Run pending jobs in order | `uv run mtdrive queue start` |
| Remove a pending job | `uv run mtdrive queue remove JOB_ID` |
| Preview file deletion | `uv run mtdrive delete FILE_ID --dry-run` |
| Preview channel deletion | `uv run mtdrive channel delete CHANNEL_ID --dry-run` |

Changing the default affects future operations. Already queued uploads retain
their original destinations. Both deletion previews use only the local index.
Removing a queue job leaves the source file intact. **File and channel
deletion removes Telegram content without a confirmation prompt.** Review
the [command reference](docs/cli.md#delete-files) before deleting anything.

## Backup, restore and sync

| Goal | Command | Effect |
| --- | --- | --- |
| Save a historical copy | `uv run mtdrive backup` | Posts a new per-account SQLite snapshot. |
| Include all local account profiles | `uv run mtdrive backup --include-global` | Also posts `global.db` to the active account's channel. |
| Recover a specific snapshot | `uv run mtdrive restore --message-id MESSAGE_ID` | Imports the selected index. An existing index requires `--replace` and gets a local safety copy. |
| Compare device and shared indexes | `uv run mtdrive sync status` | Reports pending changes and conflicts. |
| Merge both directions | `uv run mtdrive sync` | Combines independent changes and stops on conflicts. |
| Publish or fetch changes | `uv run mtdrive sync push` or `uv run mtdrive sync pull` | Transfers metadata in the chosen direction. |

To start using multiple devices, run `uv run mtdrive sync` on the original
device. Sign in to the same account on the other device and run
`uv run mtdrive sync pull`. Check `sync status` on both devices.

Automatic sync defaults to off. Enable it on each device with
`uv run mtdrive sync auto on`. It runs after successful uploads, file
deletions, channel creation or deletion, and default channel changes. It does not poll in the
background. Use `uv run mtdrive sync auto off` to disable it.

The transfer queue, account registry and login sessions stay local during
sync. Restore preserves the current device's queue. See the
[recovery guide](docs/recovery.md) for conflict resolution and snapshot limits.

## Development

MTDrive exposes Python services independently of the CLI and Rich UI. The
[development guide](docs/development.md) covers the service API, SQLite
layout, test suite and contribution workflow.

```sh
uv run --locked python -m unittest discover -s tests -v
```

The tests use temporary databases and simulated Telegram clients. See the
[documentation index](docs/README.md) for all guides.
