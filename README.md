# MTDrive

MTDrive is a Python command-line tool for storing personal files in private
Telegram channels. Upload a file, keep its MTDrive file ID, and use that ID
to download and verify the file later.

Telegram holds the documents. A local SQLite index maps each file ID to its
channel, ordered message IDs, sizes and SHA-256 hashes. **Back up the index**
so you can recover that mapping after losing a device.

[Installation](#installation) · [Quick start](#quick-start) · [Interactive terminal](docs/interactive.md) · [Command reference](docs/cli.md) · [Backup and sync](docs/recovery.md) · [Troubleshooting](docs/troubleshooting.md) · [Python API](docs/development.md)

## Features

- [Share a private channel](docs/shared.md) with read-only access for other Telegram accounts.
- Switch between Telegram accounts with separate indexes and transfer queues.
- Organize files across private channels and list them from local metadata.
- Split large files into documents of up to 2,000,000,000 bytes each and
  verify the parts before publishing a download.
- Queue transfers for later and retry jobs that failed or were interrupted.
- Save SQLite snapshots and restore a selected version of the file index.
- Merge metadata across devices with conflict detection and optional automatic sync.

## Installation

### Guided setup

Download and extract this repository (or clone it), open a terminal in its folder,
and have your application API ID and hash ready from [Telegram](https://my.telegram.org/apps).

| System | Run once |
| --- | --- |
| macOS or Linux | `sh setup.sh` |
| Windows (PowerShell or Command Prompt) | `.\setup.cmd` |

Setup finds or installs uv, installs MTDrive with the terminal interface, and
prompts for the API ID and hash. The hash is hidden while you type. Setup saves
the pair in `~/.mtdrive/.env` (or under `MTDRIVE_DATA_DIR` if set). Rerunning
setup reuses a valid saved pair. Open a new terminal and run `mtdrive -i`,
then choose **Accounts → Add account** to sign in.

### Manual installation

With [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git installed,
install MTDrive and its terminal interface once:

```sh
uv tool install --python 3.12 "mtdrive[tui] @ git+https://github.com/Sanjay-vcloud/MTdrive.git"
```

If you already have this repository, run `uv tool install --python 3.12 ".[tui]"`
from its root instead. If your shell cannot find `mtdrive` after installation,
run `uv tool update-shell` and open a new terminal.

### Configure Telegram

For a manual install, run `mtdrive configure` to save the credentials.
MTDrive also accepts credentials from the environment. For Bash or Zsh,
replace the examples with your own values in your private shell configuration
and reload it.

```sh
export TELEGRAM_API_ID=12345678
export TELEGRAM_API_HASH=replace_with_your_api_hash
```

| Setting | Purpose |
| --- | --- |
| `TELEGRAM_API_ID` | Positive numeric application ID for Telegram connections. |
| `TELEGRAM_API_HASH` | Application credential paired with the API ID. |
| `MTDRIVE_DATA_DIR` | Optional data directory. Defaults to `~/.mtdrive`. Export this in the shell before launching MTDrive. |

When running from a source checkout, you can also put the two Telegram settings
in its local `.env` file. The data directory is resolved before MTDrive loads Telegram credentials
from `.env`. Changing `MTDRIVE_DATA_DIR` selects a different account registry.
Keep credentials, login codes and session files private.

## Interactive mode

Launch the dashboard from a writable directory.

```sh
mtdrive -i
```

For a new drive, choose **Accounts → Add account**, then **Channels → Initialize**.
On a second device with a synced drive, choose **Sync → Pull** after signing in.

![MTDrive dashboard in the Ember theme with sample files](docs/ember.png)

Press **T** to preview themes with the arrow keys. Choose **Ember**, **Tide**,
**Grove**, **Iris**, **Linen**, **High-Contrast** or a built-in Textual theme. **Enter** saves
your choice locally and **Esc** restores the previous appearance.

The file picker shows the current folder above the list. In **Queue**,
highlight a job and press **Enter** to inspect the full path and file ID.

Use the arrow keys and Enter to navigate, **Ctrl+P** for the command palette
and **?** for help. Browse files, mark several with Space and press **U** to
upload or **D** to download. Press **Ctrl+C** to stop a running task or
**Q** to quit. Use **Ctrl+Q** to quit from a form. See the [interactive guide](docs/interactive.md) for first login,
keyboard shortcuts, queue controls and recovery.

In **Accounts**, select a saved login and press Enter or click **Switch**.
The selection updates locally. The next network operation verifies the session.

The ordinary CLI works without Textual. The rest of this guide uses one-shot
commands that share the same local data as interactive mode.

## Quick start

### 1. Sign in

```sh
mtdrive account add
mtdrive status
```

Follow the phone, verification code and two-step password prompts as
applicable. Check the active account in `status`. If you already had an
active account, use `mtdrive account switch ACCOUNT_ID` to change it.

### 2. Choose the right starting point

| Situation | Next command |
| --- | --- |
| First time using MTDrive | `mtdrive init` creates the default private channel. |
| Second device with an existing sync history | `mtdrive sync pull` retrieves the shared index. |
| Lost local data and have a backup | `mtdrive restore --list` shows snapshots. Use `mtdrive restore` for the latest. |

On a new device, pull or restore **before** running `init` to avoid creating
a second default channel. Check the result with `mtdrive channel list`.

### 3. Upload and download a file

Try an existing, nonempty file. Replace `./notes.txt` with a file on your computer.

```sh
mtdrive upload ./notes.txt
mtdrive ls --limit 10
```

Copy the **file ID** from the upload result or listing. Replace `FILE_ID`
below with that value. Choose a new output filename in an existing directory.

```sh
mtdrive download FILE_ID --output ./notes.downloaded.txt
```

MTDrive refuses to overwrite an existing destination. The upload stages
parts in a temporary directory. Download workers write chunks directly to
their final offsets in one temporary file. Allow space for one full file in
the destination directory. MTDrive checks its size and available hashes before
publishing it.

When Telegram asks for a short pause during upload, MTDrive waits and retries
the affected chunk automatically. If a previous run stopped, choose **Queue →
Start / retry** or run `mtdrive queue start`. Leave existing jobs in
the queue to avoid adding duplicates.

### 4. Protect the index

```sh
mtdrive backup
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
| Show signed-in accounts | `mtdrive status` |
| Create a separate channel | `mtdrive channel create "Photos"` |
| Change the default channel | `mtdrive channel set-default CHANNEL_ID` |
| List files alphabetically | `mtdrive ls --sort name` (A–Z) or `--sort name-desc` (Z–A) |
| List a channel's files | `mtdrive ls --channel CHANNEL_ID` |
| Upload to that channel | `mtdrive upload ./photo.jpg --channel CHANNEL_ID` |
| Queue an upload | `mtdrive uploadqueue add ./archive.zip` |
| Queue a download | `mtdrive downloadqueue add FILE_ID --output ./copy.zip` |
| Inspect pending jobs | `mtdrive queue list` |
| Run pending jobs in order | `mtdrive queue start` |
| Remove a pending job | `mtdrive queue remove JOB_ID` |
| Preview file deletion | `mtdrive delete FILE_ID --dry-run` |
| Preview channel deletion | `mtdrive channel delete CHANNEL_ID --dry-run` |

Changing the default affects future operations. Already queued uploads retain
their original destinations. Both deletion previews use only the local index.
Removing a queue job leaves the source file intact. **File and channel
deletion removes Telegram content without a confirmation prompt.** Review
the [command reference](docs/cli.md#delete-files) before deleting anything.

## Shared Drives

In **Channels**, choose **Sharing** to publish the selected channel's file
index. Invite a subscriber through Telegram. On their own account they can
choose **Shared → Discover → Connect / open**, then search, sort and download
files, including multipart uploads. No login or backup exchange is needed.

Everyone in the channel can see its history and future posts. Keep
`backup_mtdrive` owner-only. Remove members through Telegram to revoke
membership. See [Shared Drives](docs/shared.md) for limits and refresh behavior.

## Backup, restore and sync

| Goal | Command | Effect |
| --- | --- | --- |
| Save a historical copy | `mtdrive backup` | Posts a new per-account SQLite snapshot. |
| Include all local account profiles | `mtdrive backup --include-global` | Also posts `global.db` to the active account's channel. |
| Recover a specific snapshot | `mtdrive restore --message-id MESSAGE_ID` | Imports the selected index. An existing index requires `--replace` and gets a local safety copy. |
| Compare device and shared indexes | `mtdrive sync status` | Reports pending changes and conflicts. |
| Merge both directions | `mtdrive sync` | Combines independent changes and stops on conflicts. |
| Publish or fetch changes | `mtdrive sync push` or `mtdrive sync pull` | Transfers metadata in the chosen direction. |

To start using multiple devices, run `mtdrive sync` on the original
device. Sign in to the same account on the other device and run
`mtdrive sync pull`. Check `sync status` on both devices.

Automatic sync defaults to off. Enable it on each device with
`mtdrive sync auto on`. It runs after successful uploads, file
deletions, channel creation or deletion, and default channel changes.
In interactive mode, **Settings → Auto sync** also enables a two-way merge
on startup, when switching to that account and every five minutes while
open. The header shows progress, the last successful merge time or a
conflict or error. Use `mtdrive sync auto off` to disable it.

The transfer queue, account registry and login sessions stay local during
sync. Restore preserves the current device's queue. See the
[recovery guide](docs/recovery.md) for conflict resolution and snapshot limits.

## Development

MTDrive exposes Python services independently of the CLI and Rich UI. The
[development guide](docs/development.md) covers the service API, SQLite
layout, test suite and contribution workflow.

```sh
uv run --locked --extra tui python -m unittest discover -s tests -v
```

The tests use temporary databases and simulated Telegram clients. See the
[documentation index](docs/README.md) for all guides.
