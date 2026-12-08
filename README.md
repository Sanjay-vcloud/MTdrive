# MTDrive

MTDrive is a Python CLI for personal file storage backed by Telegram.

```sh
uv run mtdrive --help
uv run mtdrive status
```

`status` reads the locally selected account from SQLite. Use `--help` on
`init`, `account`, `channel`, `upload`, or `download` to see the command
arguments. These commands currently stop at service TODOs. Transfer commands
accept one file at a time and default to four workers.

## Where to read the code

1. `main.py` starts the CLI and runs the chosen async command.
2. `cli.py` defines the arguments and dispatches to `commands/`.
3. `core/account.py`, `core/channel.py`, and `core/storage.py` hold the
   service entry points for future implementation.
4. `core/db_manager.py` manages the SQLite schemas and metadata operations.
5. `core/telegram_client.py` opens a saved Telethon session or stages an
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
