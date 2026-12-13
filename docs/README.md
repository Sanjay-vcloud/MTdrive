# MTDrive documentation

Start with the [installation and first upload](../README.md#installation).
For a second device or a lost index, read the recovery guide before creating
a default channel.

| Guide | What you can do |
| --- | --- |
| [Interactive terminal](interactive.md) | Open the dashboard, browse files, run transfers and use keyboard shortcuts. |
| [Shared Drives](shared.md) | Share a channel with another account and download files as a subscriber. |
| [Command reference](cli.md) | Manage accounts, select channels, transfer files, run queues and identify the correct ID. |
| [Backup, restore and sync](recovery.md) | Choose a snapshot, connect another device, understand what travels and resolve conflicts. |
| [Troubleshooting](troubleshooting.md) | Diagnose login problems, failed transfers, queue locks and missing sync history. |
| [Development and Python API](development.md) | Call the core services, inspect the data layout and run offline tests. |

## Common tasks

- [Select another account](cli.md#accounts)
- [Choose a default storage channel](cli.md#storage-channels)
- [Preview file deletion](cli.md#delete-files)
- [Upload and verify a download](cli.md#upload-and-download)
- [Retry a queued transfer](cli.md#transfer-queue)
- [Restore a historical index](recovery.md#restore-a-backup)
- [Set up two devices](recovery.md#sync-across-devices)
- [Resolve a conflict](recovery.md#resolve-a-conflict)
- [Find the databases and session files](development.md#sqlite-and-local-state)
