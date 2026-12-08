import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from .account import DATA_DIR, AccountDetails, account_directory


@contextmanager
def _connection(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            yield conn


@contextmanager
def _global_connection() -> Iterator[sqlite3.Connection]:
    with _connection(DATA_DIR / "global.db") as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                account_id INTEGER PRIMARY KEY CHECK (account_id > 0),
                first_name TEXT,
                username TEXT,
                is_premium INTEGER NOT NULL DEFAULT 0 CHECK (is_premium IN (0, 1)),
                login_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_used_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                is_logged_in INTEGER NOT NULL DEFAULT 1 CHECK (is_logged_in IN (0, 1))
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                active_account_id INTEGER
                    REFERENCES accounts(account_id) ON DELETE SET NULL
            )
        """)
        yield conn


def list_accounts() -> list[int]:
    with _global_connection() as conn:
        return [row[0] for row in conn.execute(
            "SELECT account_id FROM accounts ORDER BY account_id"
        )]


def get_account_status() -> tuple[int | None, list[AccountDetails]]:
    with _global_connection() as conn:
        selection = conn.execute(
            "SELECT active_account_id FROM app_settings WHERE id = 1"
        ).fetchone()
        rows = conn.execute("""
            SELECT account_id, first_name, username, is_premium, login_at,
                   last_used_at, is_logged_in
            FROM accounts
            WHERE is_logged_in = 1
            ORDER BY account_id
        """).fetchall()

    accounts = [
        AccountDetails(
            account_id=row["account_id"],
            first_name=row["first_name"],
            username=row["username"],
            is_premium=bool(row["is_premium"]),
            login_at=row["login_at"],
            last_used_at=row["last_used_at"],
            is_logged_in=bool(row["is_logged_in"]),
        )
        for row in rows
    ]
    return selection["active_account_id"] if selection else None, accounts


def register_account(
    account_id: int,
    *,
    first_name: str | None = None,
    username: str | None = None,
    is_premium: bool = False,
    new_login: bool = False,
) -> None:
    initialize_database(account_id)
    with _global_connection() as conn:
        conn.execute("""
            INSERT INTO accounts (account_id, first_name, username, is_premium)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(account_id) DO UPDATE SET
                first_name = excluded.first_name,
                username = excluded.username,
                is_premium = excluded.is_premium,
                login_at = CASE WHEN ? OR accounts.is_logged_in = 0
                    THEN CURRENT_TIMESTAMP ELSE accounts.login_at END,
                last_used_at = CURRENT_TIMESTAMP,
                is_logged_in = 1
        """, (account_id, first_name, username, is_premium, new_login))
        conn.execute("""
            INSERT INTO app_settings (id, active_account_id) VALUES (1, ?)
            ON CONFLICT(id) DO UPDATE SET active_account_id = excluded.active_account_id
            WHERE app_settings.active_account_id IS NULL
        """, (account_id,))


def get_active_account() -> int | None:
    with _global_connection() as conn:
        row = conn.execute("SELECT active_account_id FROM app_settings WHERE id = 1").fetchone()
        return row[0] if row else None


def set_active_account(account_id: int) -> None:
    with _global_connection() as conn:
        account = conn.execute("""
            SELECT account_id FROM accounts WHERE account_id = ? AND is_logged_in = 1
        """, (account_id,)).fetchone()
        if account is None:
            raise ValueError(f"Account {account_id} is not logged in.")
        conn.execute("""
            INSERT INTO app_settings (id, active_account_id) VALUES (1, ?)
            ON CONFLICT(id) DO UPDATE SET active_account_id = excluded.active_account_id
        """, (account_id,))


def mark_account_logged_out(account_id: int) -> None:
    """Update local state after the service has revoked the Telegram session."""
    with _global_connection() as conn:
        conn.execute("UPDATE accounts SET is_logged_in = 0 WHERE account_id = ?", (account_id,))
        conn.execute("""
            UPDATE app_settings SET active_account_id = NULL WHERE active_account_id = ?
        """, (account_id,))


@contextmanager
def get_connection(account_id: int) -> Iterator[sqlite3.Connection]:
    with _connection(account_directory(account_id) / "metadata.db") as conn:
        yield conn


def initialize_database(account_id: int) -> None:
    with get_connection(account_id) as conn:
        conn.executescript("""
            BEGIN IMMEDIATE;

            CREATE TABLE IF NOT EXISTS channels (
                channel_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                access_hash INTEGER NOT NULL,
                is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE UNIQUE INDEX IF NOT EXISTS one_default_channel
                ON channels(is_default) WHERE is_default = 1;

            CREATE TABLE IF NOT EXISTS files (
                file_id TEXT PRIMARY KEY NOT NULL,
                channel_id INTEGER NOT NULL
                    REFERENCES channels(channel_id) ON DELETE CASCADE,
                filename TEXT NOT NULL,
                caption TEXT NOT NULL,
                size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
                sha256 TEXT,
                total_parts INTEGER NOT NULL CHECK (total_parts > 0),
                status TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE INDEX IF NOT EXISTS files_by_channel ON files(channel_id);

            -- A single-message file also has one part, at index 0.
            CREATE TABLE IF NOT EXISTS file_parts (
                file_id TEXT NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
                part_index INTEGER NOT NULL CHECK (part_index >= 0),
                message_id INTEGER NOT NULL CHECK (message_id > 0),
                size_bytes INTEGER NOT NULL CHECK (size_bytes >= 0),
                sha256 TEXT,
                PRIMARY KEY (file_id, part_index)
            );
        """)


def save_channel(account_id: int, channel_id: int, name: str, access_hash: int) -> None:
    with get_connection(account_id) as conn:
        conn.execute("""
            INSERT INTO channels (channel_id, name, access_hash) VALUES (?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
                name = excluded.name, access_hash = excluded.access_hash
        """, (channel_id, name, access_hash))


def set_default_channel(account_id: int, channel_id: int) -> None:
    with get_connection(account_id) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM channels WHERE channel_id = ?", (channel_id,)).fetchone() is None:
            raise ValueError(f"Channel {channel_id} is not registered for account {account_id}.")
        conn.execute("UPDATE channels SET is_default = 0 WHERE is_default = 1")
        conn.execute("UPDATE channels SET is_default = 1 WHERE channel_id = ?", (channel_id,))


def get_default_channel(account_id: int) -> sqlite3.Row | None:
    with get_connection(account_id) as conn:
        return conn.execute("SELECT * FROM channels WHERE is_default = 1").fetchone()


def delete_channel(account_id: int, channel_id: int) -> None:
    with get_connection(account_id) as conn:
        conn.execute("DELETE FROM channels WHERE channel_id = ?", (channel_id,))


def record_file(
    account_id: int,
    *,
    file_id: str,
    channel_id: int,
    filename: str,
    size_bytes: int,
    caption: str | None,
    parts: list[tuple[int, int, str | None]],
    sha256: str | None = None,
    status: str = "complete",
) -> None:
    """Save a file and its ordered (Telegram message ID, byte count, SHA-256) parts."""
    if not parts or any(size < 0 for _, size, _ in parts):
        raise ValueError("A file requires at least one part with a valid size.")
    if sum(size for _, size, _ in parts) != size_bytes:
        raise ValueError("Part sizes must add up to the file size.")
    with get_connection(account_id) as conn:
        conn.execute("""
            INSERT INTO files (
                file_id, channel_id, filename, caption, size_bytes, sha256, total_parts, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (file_id, channel_id, filename, file_id if caption is None else caption,
              size_bytes, sha256, len(parts), status))
        conn.executemany("""
            INSERT INTO file_parts (file_id, part_index, message_id, size_bytes, sha256)
            VALUES (?, ?, ?, ?, ?)
        """, ((file_id, index, message_id, size, part_sha256)
              for index, (message_id, size, part_sha256) in enumerate(parts)))


def get_file(account_id: int, file_id: str) -> tuple[sqlite3.Row, list[sqlite3.Row]] | None:
    with get_connection(account_id) as conn:
        conn.execute("BEGIN")
        file = conn.execute("SELECT * FROM files WHERE file_id = ?", (file_id,)).fetchone()
        if file is None:
            return None
        parts = conn.execute("""
            SELECT * FROM file_parts WHERE file_id = ? ORDER BY part_index
        """, (file_id,)).fetchall()
        return file, parts
