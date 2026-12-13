# Backup, restore and sync

## Choose a workflow

| Goal | First step |
| --- | --- |
| Keep a point-in-time copy of the local index | Run `uv run mtdrive backup`. |
| Join another device to an existing sync history | Sign in, then run `uv run mtdrive sync pull` before `init`. |
| Recover a lost index when only snapshots exist | Sign in, then run `uv run mtdrive restore --list`. |
| Compare pending changes | Run `uv run mtdrive sync status` on each device. |
| Recover deleted Telegram file contents | Use an independent copy of the original files. |

Sign in with the same Telegram user on each device. Use `status` to check
the active account before proceeding. Reserve the channel title
`backup_mtdrive` for MTDrive's snapshots and sync messages. MTDrive refuses to publish
backups or sync revisions into a registered file storage channel. If an older
installation used the same channel for both roles, preserve its history and
review the existing backups before changing anything.

## Back up the SQLite databases

```sh
uv run mtdrive backup
uv run mtdrive backup --include-global
```

Run one of these commands after signing in. MTDrive checks the active
account's Telegram dialogs for an owned broadcast channel named
`backup_mtdrive` and creates it if missing. It checks that the channel is
private, has only the owner as a member, and has no linked discussion group.
If several owned channels match, rename the duplicates before retrying.
The backup channel is separate from the default file storage channel.

| Document | Contents | Destination |
| --- | --- | --- |
| `metadata.db` | Channels, files, ordered parts, hashes, and pending upload/download jobs | Active account's backup channel on every run |
| `global.db` | All local account profiles, login flags, and the active selection | Same channel only with `--include-global` |

Switch accounts and repeat `backup` for each account's metadata. Choose one
trusted account for the optional global copy. The queue is already in
`metadata.db` as `transfer_jobs`. Its local file paths may need attention
on a different machine. The queue lock, session credentials, and file
contents are excluded.

Each run posts new SQLite snapshots with the account ID and UTC time in
the captions. Earlier backups remain available. The two databases are
snapshotted and uploaded separately. If the second upload fails, the first
document can still be in the channel. MTDrive adds no password or encryption
to these documents. Keep the channel private and avoid sharing invite links.

## Restore a backup

Sign in to the same Telegram account with `uv run mtdrive account add` on a
fresh installation. Check the active account with `uv run mtdrive status`.
You can restore before running `init`.

```sh
uv run mtdrive restore --list
uv run mtdrive restore
uv run mtdrive restore --message-id 123 --replace
```

The default is the newest metadata backup for the active account. Use the
message ID from `--list` to choose an older snapshot. Replacing an existing
index requires `--replace`. MTDrive first saves a local safety copy under
`accounts/<account-id>/before-restore-*/metadata.db` and prints its path.

Restore imports channel and file metadata, deletion markers and the saved
sync baseline. It preserves this device's queue and leaves the global
registry and sessions alone. Review pending jobs after replacing the index.
Restoring an old index cannot recover deleted Telegram documents. Restore
does not publish the snapshot. Check `sync status` before merging again.

## Sync across devices

On the device with your existing index, run `uv run mtdrive sync`. On another
device sign in to the same account and run `uv run mtdrive sync pull` before
creating a new default channel. Sync and historical backups use separate
documents in the same private `backup_mtdrive` channel.

| Command (after `uv run mtdrive`) | Behavior |
| --- | --- |
| `sync status` | Compare indexes and show the remote revision, pending changes, conflicts and automatic sync setting. |
| `sync` | Merge independent edits in both directions. |
| `sync push` | Publish local changes. Stops if remote changes need to be pulled first. |
| `sync pull` | Apply remote changes while keeping independent local edits pending. |
| `sync auto on` / `sync auto off` | Toggle sync after changes and scheduled interactive merges for this account on this device. |

Automatic sync starts disabled. When enabled, it runs after channel creation
or deletion, default channel changes and each successful file upload or deletion, including queued
uploads. A sync failure produces a warning and leaves the completed operation
intact. Retry manually with `sync`.

With automatic sync enabled, the interactive app also merges when it opens,
when you switch to that account or enable the setting, and every five minutes
while open. It waits for an idle worker and no open dialog. Scheduled attempts
have a 90-second timeout and retry at the next interval. After a manual merge,
the next check is due in five minutes. One-shot commands leave no background
process running. Disable Auto sync before restoring an older index if you
want to review the restored state before the next merge.

Sync compares each channel and each file with its ordered parts against the
last shared revision. It excludes file contents, queue paths, sessions, the
global registry and device preferences. Explicit deletion markers keep stale
copies from reintroducing removed records. Sync changes the local index only
and never deletes Telegram documents.

Conflicts stop the merge. Inspect `sync status` on both devices and consider
making a backup before choosing `sync --prefer local` or `sync --prefer remote`.
The preference applies to **all** conflicting records. Competing defaults
keep both channels. If a file was added while its channel was deleted, choose
the side that deleted the channel to discard the orphaned metadata.

Each published revision is a full JSON index with a SHA-256 checksum and
the previous revision ID. Keep the channel private and retain the sync
messages. MTDrive scans that history and downloads the current index during
sync. If two devices publish concurrently, the first message wins that
revision and the other device can retry to merge its pending changes.


## Resolve a conflict

Suppose device A and device B both initialized a default storage channel
independently. Device A published its index first. On device B, inspect
the pending changes and save a snapshot of its current index.

```sh
uv run mtdrive sync status
uv run mtdrive channel list
uv run mtdrive backup
```

To keep A's published default, run the following on B **only if the remote
choice is correct for every reported conflict**.

```sh
uv run mtdrive sync --prefer remote
uv run mtdrive sync status
uv run mtdrive channel list
```

Then run `uv run mtdrive sync pull` on A. To keep B's default instead,
choose `--prefer local` on B. Avoid combining `--prefer` with a subcommand.

## What travels between devices?

| Data | SQLite backup | Restored by CLI | Synced |
| --- | --- | --- | --- |
| Channels, files, parts and hashes | Yes | Yes | Yes |
| Deletion markers | Yes | Yes | Yes |
| Pending jobs and local paths | Yes | Existing local jobs preserved | No |
| Global registry | With `--include-global` | No | No |
| Sessions and auto-sync preference | No | No | No |
| Original file contents | No | No | No |

A backup and a sync revision are different documents. A backup alone
does not create a sync revision. Sync documents also contain readable
metadata, including filenames and captions. Keep the whole history private.
A checksum detects changes to the downloaded bytes against the published
digest. It does not provide confidentiality.

[Documentation index](README.md) · [Project README](../README.md)
