# Troubleshooting

Check which account and data directory you are using before changing
anything. These commands read local account and channel information.

```sh
uv run mtdrive status
uv run mtdrive channel list
```

## Setup and accounts

| Symptom | What to check |
| --- | --- |
| `uv` cannot find the project | Run from the directory containing `pyproject.toml` and `uv.lock`. Run `uv sync --locked` there. |
| Missing Telegram API credentials | Check the variable names and values in [configuration](../README.md#configure-telegram). The API ID must be a positive integer. |
| An account seems to have disappeared | Check the OS user and exported `MTDRIVE_DATA_DIR`. A new directory starts with an empty registry. |
| Login requires interactive input | Run `uv run mtdrive account add` in a terminal where you can enter the code and password. |
| No active account | Use `uv run mtdrive account switch ACCOUNT_ID` for an existing login or `uv run mtdrive account add` for a new one. |
| Saved session missing | Verify the data directory. A restored index or registry cannot authenticate a user. Sign in on the new device. |
| No default channel | Choose a saved channel with `uv run mtdrive channel set-default CHANNEL_ID`. On a first installation run `uv run mtdrive init`. On a second device pull or restore first. You can also select a registered channel with `--channel`. |

## Interactive terminal

If the launcher reports missing Textual, run `uv run --extra tui mtdrive -i`.
Use a real terminal with both input and output attached. Over SSH, request a
terminal and remember that the picker sees paths on the remote computer.
Press Ctrl+P to find an action when the toolbar is narrow. Press **Ctrl+C** to stop a
running operation or **Ctrl+Q** to quit. Confirm with **Stop** or **Stop and
quit**. In an input form these shortcuts discard the form without submitting
it. Unfinished transfers remain queued. Allow time for connection cleanup.

**Add account** asks for a phone number before connecting. Each interactive
sign-in network step has a 30-second timeout. The timer does not include time
spent entering your code or password. Press Esc to cancel a pending sign-in,
check connectivity and retry. Restart an already-running interface after
updating MTDrive to load the connection fix.

On **Accounts**, highlight the desired account and click **Switch** or press
Enter. The Active column identifies the selected account. The interactive
switch works offline. The one-shot `account switch` command still verifies the
session online. If Telegram does not finish verifying a saved session within
30 seconds, check connectivity and retry. This timeout does not limit transfers.

## Files and queues

**An upload fails before transferring.** Check that the source is a nonempty
regular file. For a queued upload, verify the source still exists at the
saved absolute path. Staging also requires temporary disk space.

**A download cannot find a file.** Check the account and file ID. Use
`uv run mtdrive ls --channel CHANNEL_ID` to inspect the original channel.
If another device uploaded the file, sync that device first and pull here.
A missing Telegram document cannot be reconstructed from a database alone.

**The destination already exists.** Choose a new `--output` path. The parent
directory must exist. For an interrupted queued download, inspect any existing
file before removing the pending job or choosing another destination.

**Verification fails.** Confirm the original Telegram messages still exist
and that the index belongs to the correct account. The downloader checks
the ordered parts and assembled output before publishing the file. Retain
your independent copy while investigating.

**Telegram requests a wait on SaveBigFilePartRequest.** This can happen
during large batches on non-premium accounts. MTDrive waits automatically
for short upload limits. If you see a failure on an older version, restart
the updated app and select **Queue → Start / retry** once. Completed jobs
stay completed. The interrupted file starts over. If Telegram requests more
than five minutes, wait the full requested time before restarting the queue.

**The queue is locked or stops at one job.** Let any running transfer finish.
A lock database can remain on disk after a normal run. Avoid deleting it.
Inspect pending jobs with `uv run mtdrive queue list`, resolve the failing
job and retry with `uv run mtdrive queue start`. To skip a job, remove its
ID with `uv run mtdrive queue remove JOB_ID`.

## Backup and synchronization

| Symptom | Next action |
| --- | --- |
| Several owned channels named `backup_mtdrive` | Identify the channel with the intended history. Rename duplicates in Telegram and preserve their contents. |
| Channel privacy check fails | Verify ownership, visibility, subscriber count and the absence of a linked discussion group. Treat data previously shared with other members as exposed. |
| No synchronized metadata | Run `uv run mtdrive sync` on the original device. If only backups exist, use `uv run mtdrive restore --list`. |
| Push reports pending remote changes | Inspect `sync status`. Run `sync pull` and review the result before pushing, or use two-way `sync`. |
| Another device published during sync | Run `sync status` and retry `sync`. Independent pending changes can still merge. |
| Sync conflict | Compare both devices. Follow [the conflict example](recovery.md#resolve-a-conflict) before choosing a preference. |
| Automatic sync failed | The local operation completed. Check `sync status` and retry `sync` before repeating the original upload. |
| Missing revision, changed channel or invalid checksum | Preserve the local database and Telegram history. Check the account and original channel. Avoid deleting messages or forcing a merge. Review available snapshots on a fresh installation if recovery is needed. |

## Diagnostic logs

The CLI writes to `logs/mtdrive.log` relative to the working directory,
independently of `MTDRIVE_DATA_DIR`. Logs rotate at 5 MiB with up to three
older copies. When reporting a problem, include the version, command with
private arguments removed, exit code and relevant redacted error. Keep raw
logs, databases, credentials, login codes and session files private.

[Documentation index](README.md) · [Project README](../README.md)
