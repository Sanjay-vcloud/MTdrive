# Command reference

Run these commands from the project root after [installation](../README.md#installation).
Use `uv run mtdrive --version` to check the installed version. Append
`--help` at any level, for example `uv run mtdrive uploadqueue add --help`.

Use positive numeric IDs from MTDrive for accounts, channels, jobs and backup
messages. Numeric arguments must fit in a signed 64-bit integer. File IDs are text.

## Accounts

```sh
uv run mtdrive account add
uv run mtdrive status
uv run mtdrive account switch 123456789
uv run mtdrive account logout 123456789
```

Replace example IDs with values from your own account. The first login becomes
active. Adding another account keeps the current selection. Switching verifies
the saved session. Logout revokes that session and clears the selection if it
was active. The account's metadata and Telegram channels remain in place.

## Storage channels

```sh
uv run mtdrive init --name "My archive"
uv run mtdrive channel create "Photos"
uv run mtdrive channel list
uv run mtdrive channel set-default 123456789
```

`init` creates a private default channel named `mtdrive` unless you supply a
name. Running it again shows the existing default. It does not rename it.
`channel create` adds a separate channel. Use its numeric ID with `--channel`
on upload, list, deletion, or queued upload. `channel list` reads local metadata.

Choose an ID from `channel list` for `channel set-default`. The switch affects
only the active account. It leaves files and queued uploads in place. It works
offline when automatic sync is off. If enabled, automatic sync runs after
the local change. The title `backup_mtdrive` is reserved for backups and sync.

Preview a channel deletion with `uv run mtdrive channel delete 123456789 --dry-run`.
The preview shows its saved name, ID, default status and locally indexed file
count. Telegram may contain additional messages that are absent from SQLite.

**Destructive operation.** `uv run mtdrive channel delete 123456789` deletes
the registered Telegram channel and removes its channel, file and part rows
locally. There is no confirmation prompt. Check the active account and channel
ID first. A metadata backup cannot recreate deleted documents.

## Which ID do I use?

| Value | Where to find it | Where to use it |
| --- | --- | --- |
| Account ID | `status` | `account switch`, `account logout` |
| Channel ID | `channel list` | `--channel`, `channel set-default`, `channel delete` |
| File ID | Upload result or `ls` | `download`, `downloadqueue add`, `delete` |
| Job ID | `queue list` | `queue remove` and its filtered variants |
| Backup message ID | `restore --list` | `restore --message-id` |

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

Preview the selection before deleting. This checks the entire selection against
the local index, lists each distinct file and its document count, and makes
no Telegram requests. Include the same `--channel` in both commands if needed.

```sh
uv run mtdrive delete FILE_ID --dry-run
uv run mtdrive delete FILE_ID_1 FILE_ID_2 --channel 123456789 --dry-run
```

**Omitting `--dry-run` deletes Telegram documents immediately.** Check the IDs first.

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

The upload queue rejects empty files and saves the absolute source path. It reads the file when
the job runs, so keep it at that path. Jobs added during a run wait for the
next run. A per-account lock prevents simultaneous runs and removals.

| Scope | Inspect | Execute | Remove a pending job |
| --- | --- | --- | --- |
| All | `queue list` | `queue start` | `queue remove JOB_ID` |
| Uploads | `uploadqueue list` | `uploadqueue start` | `uploadqueue remove JOB_ID` |
| Downloads | `downloadqueue list` | `downloadqueue start` | `downloadqueue remove JOB_ID` |

## Backup, restore and sync

See [Backup, restore and sync](recovery.md) for the complete commands and
conflict examples. Use `backup` for historical snapshots, `restore` for a
selected snapshot and `sync` for changes across devices.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Command completed. Check warnings for automatic sync failures. |
| 1 | An expected operation failed, such as an unavailable session or missing file. |
| 2 | The argument parser rejected the command. |
| 130 | The user interrupted the operation. |

[Documentation index](README.md) · [Project README](../README.md)
