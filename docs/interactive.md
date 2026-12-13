# Interactive terminal

MTDrive's optional Textual interface uses the same accounts, storage channels,
queues, backups and sync history as the one-shot commands. It works in a
terminal, including over SSH. Paths refer to the machine running MTDrive.

## Start

From the project root, [configure Telegram](../README.md#configure-telegram)
and run either command.

```sh
uv run --extra tui mtdrive interactive
uv run --extra tui mtdrive -i
```

With the extra installed in your active environment you can use
`mtdrive -i`. Standard commands continue to work without Textual. A terminal
with at least 80 columns and 24 rows is comfortable. Smaller terminals use
a compact sidebar and show fewer footer shortcuts. All key bindings still
work. Use Tab or Ctrl+P to reach actions that do not fit. With the table
focused, press ← or → to scroll through wide rows. Hover over a shortened
page title or activity message to see the full text.

## First session

1. Choose **Accounts → Add account**. Enter your international phone number,
   verification code and two-step password if prompted. The code and password
   fields are masked. The phone prompt opens before MTDrive connects. The
   activity line shows each network step. Press Esc to cancel a prompt or
   pending sign-in. A failed connection can be retried with **Add account**.
   Adding a second account preserves the current selection.

   Choose a saved account and press Enter or click
   **Switch**. The highlighted row, Active column and header show the current
   selection. Switching uses the local session file and registry. Telegram
   verifies the account when you next perform a network operation.
2. For a new drive, choose **Channels → Initialize**. On a second device,
   choose **Sync → Pull** first if the original machine has published a
   revision. To recover a snapshot use **Backup → List backups**.
3. In **Channels**, open a channel to browse it. **Set default** changes the
   account default for future operations. **Open** changes only the channel
   you are viewing. The dashboard totals cover all indexed channels and its
   recent files come from the open channel.
4. **My Drive** lists the channel's files. Press Enter to inspect an ID,
   size, part count and timestamp. Click **Sort** to cycle through **Newest**,
   **Name A–Z**, **Name Z–A**, **Largest** and **Smallest**. Names ignore
   case and sort numbers naturally, so `Day2.mkv` comes before `Day10.mkv` in A–Z. Search matches filenames and IDs without regard to case.

## Appearance

Press **T**, choose **Settings → Theme**, or search for **Theme** with
**Ctrl+P**. Move with ↑ and ↓ to preview the colors. The check mark shows
the saved theme. Click a theme or press **Enter** to save it. Press **Esc**
to discard a preview.

| Theme | Palette |
| --- | --- |
| Ember (default) | Charcoal with coral and amber |
| Tide | Navy with cyan and blue |
| Grove | Forest green with sage and gold |
| Iris | Dark violet with lavender and pink |
| Linen | Warm ivory with rust and ochre |
| High-Contrast | Black with white text, yellow selections and cyan accents |

Textual's built-in themes follow these six choices. The preference lives
in `$MTDRIVE_DATA_DIR/theme` (normally `~/.mtdrive/theme`) and applies to all
accounts on this device. It stays out of backups and sync. A missing or
unknown theme falls back to Ember. A true-color terminal gives the closest
match to the [dashboard preview](ember.png). Small windows hide the welcome
panel to leave more room for files. With ANSI themes, the terminal controls
the exact colors. If `NO_COLOR` is set, MTDrive uses grayscale shades for
the ANSI themes so selections stay readable.

## Keyboard and mouse

| Key | Action |
| --- | --- |
| ↑ / ↓, Enter | Move the cursor and open the highlighted item |
| Tab / Shift+Tab | Focus the next or previous control |
| Space | Mark or unmark a file in My Drive or the upload picker |
| / | Search the open channel |
| U / D | Choose files to upload or a destination folder for downloads |
| Delete | Preview removal from My Drive, Channels or a queue |
| R | Reload local information |
| T | Preview and save a theme |
| B / S | Back up the active account or start a two-way sync |
| Ctrl+P | Search the command palette for sections and actions |
| Esc | Dismiss a dialog, clear search and marks, or focus the menu |
| Ctrl+C | Stop the current task or dismiss its open form |
| Q / Ctrl+Q | Quit (use Ctrl+Q inside a form) |
| ? | Show keyboard help |

You can also click menu entries, rows and buttons. Destructive operations
ask for confirmation in interactive mode. The existing one-shot deletion
commands still execute immediately unless you use `--dry-run`.

## Stop a task or quit

Press **Ctrl+C** or click **Stop** on any page while a task runs. Choose
**Stop** to interrupt the task or **Cancel** to keep it running. Press **Q**
and choose **Stop and quit** to exit after cleanup. This works for account
connections, backup, sync and transfers. In a form, **Ctrl+C** dismisses the
form without submitting it and **Ctrl+Q** also quits.

Stopping can take a moment while MTDrive closes connections and releases
queue locks. Changes already saved locally or sent to Telegram may remain.
Check the current state before retrying. For one-shot commands outside the
interactive interface, press **Ctrl+C** to interrupt the command.

## Transfer files

The editable path above the file list shows the current folder. Long paths
scroll to the folder name. Hover to see the full path, or focus the field
and use Home and End. Press Enter to apply an edited path.

**Upload.** Press U. Open a folder with Enter or type a path and press Enter.
Backspace goes to the parent directory when the list has focus. Mark files
with Space, then choose **Add files**. The confirmation shows the destination
channel. The picker lists folders first and sorts names A–Z. Newly selected
files enter the queue in natural filename order. Existing jobs keep their
positions. The upload uses the generated file ID as its caption.

**Download.** In My Drive mark files with Space, or highlight one file.
Press D, open an existing destination folder, and choose **Choose folder**.
Existing files are preserved. For conflicting names, download separately
to different directories or use the CLI's `download --output`.

Choose **Queue** to save work for later or **Start now** to run only those
new jobs. The interface displays progress, bytes and average transfer speed.
You may switch sections while a transfer runs. Wait for the current action to finish
before starting another operation. Only one worker runs transfers at a time.

**Uploads** and **Downloads** show pending jobs of one type. **Queue** shows
both. Press Enter on a pending job to inspect its full path, file ID and
worker count. **Start / retry** runs the displayed queue in insertion order.
**Waiting for Telegram** means the upload is paused for a rate limit. Keep
the app open. It will retry the affected chunk and continue the queue. If
the wait exceeds five minutes or the retries run out, the job stays pending.
Choose **Start / retry** later without adding the files again.

**Stop** interrupts the active transfer after confirmation. Quitting during
a transfer also asks first. Unfinished jobs remain pending. Retry restarts
the job and does not guarantee byte-level resume. **Remove** drops a pending
job without deleting the source file.

## Shared Drives

Owners can publish a file index with **Channels → Sharing**. Invite members
in Telegram. Members use **Shared → Discover → Connect / open**. Search,
sort, mark and download files as in My Drive. **All drives** returns to
the connected list. **Refresh** checks Telegram and **Disconnect** forgets
the local index. See [Shared Drives](shared.md) for access and privacy.

## Live sync

Choose **Settings → Auto sync** and confirm to enable two-way metadata
sync for the active account on this device. MTDrive runs a merge immediately,
when you reopen the interface or switch to that account, and every five
minutes while the interface is open. It still syncs after local changes.
A scheduled merge waits for other operations and dialogs to finish. You can
browse while it runs, or press **Ctrl+C** and confirm to stop this attempt.

| Header | Meaning |
| --- | --- |
| Auto off | Scheduled sync is disabled. Press S to merge manually. |
| Syncing… / Checking… | A merge, transfer of metadata or comparison is underway. |
| Synced 20:06 | The last successful two-way merge in this session finished at that local time. |
| Pending / Up to date | The last status check found changes or matching indexes. |
| Conflict | Open **Sync** to review conflicts before choosing **Resolve**. |
| Sync failed / Sync stopped | Check the warning or hover over the indicator. Retry with **S** or wait for the next scheduled run. |

A failed scheduled merge never chooses a conflict winner. Automatic checks
stop when you quit the interactive app. To disable them for future sessions,
turn **Auto sync** off in Settings. On the dashboard, totals cover all
channels in the account. Recent files belong to the channel in the title.

## Backup, sync and settings

- **Backup** creates a new snapshot. **Include global** also uploads the
  registry of all local accounts after confirmation. Choose **List backups**
  to load snapshots, then select a message and choose **Restore**. Restoring
  replaces the index after confirmation, saves an existing index locally
  first and preserves the current queue.
- **Sync** compares or merges records. Choose **Check status** to load the
  current comparison. **Resolve** asks for `local` or `remote` and confirmation
  before applying the preference to all conflicts. Review the
  [recovery guide](recovery.md) first.
- **Settings** saves your theme locally. Worker count applies to new jobs
  for this session. Automatic sync persists for the active
  account on this device.

[Documentation index](README.md) · [Command reference](cli.md)
