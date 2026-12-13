import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from .account import DATA_DIR, AccountDetails, account_directory


@contextmanager
def _connection(path: Path) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection with foreign keys and transaction cleanup.

    Args:
        path: Database file path.

    Yields:
        A connection that commits on success and rolls back on error.
    """
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            yield conn


@contextmanager
def _global_connection() -> Iterator[sqlite3.Connection]:
    """Open the global account database and create its tables if needed.

    Yields:
        A connection with an active transaction.
    """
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
    """List account IDs in the local registry.

    Returns:
        Account IDs in ascending order.
    """
    with _global_connection() as conn:
        return [
            row[0]
            for row in conn.execute(
                "SELECT account_id FROM accounts ORDER BY account_id"
            )
        ]


def get_account_status() -> tuple[int | None, list[AccountDetails]]:
    """Read the active ID and logged-in account details from one database snapshot.

    Returns:
        The selected ID, if any, and logged-in account details.
    """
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
    """Persist the authenticated Telegram profile and its local login state.

    Args:
        account_id: Telegram account ID.
        first_name: Telegram first name, if present.
        username: Telegram username, if present.
        is_premium: Whether Telegram reports an active Premium subscription.
        new_login: Whether this call created a new Telegram login.

    Returns:
        None.
    """
    initialize_database(account_id)
    with _global_connection() as conn:
        conn.execute(
            """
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
        """,
            (account_id, first_name, username, is_premium, new_login),
        )
        conn.execute(
            """
            INSERT INTO app_settings (id, active_account_id) VALUES (1, ?)
            ON CONFLICT(id) DO UPDATE SET active_account_id = excluded.active_account_id
            WHERE app_settings.active_account_id IS NULL
        """,
            (account_id,),
        )


def get_active_account() -> int | None:
    """Read the currently selected account ID.

    Returns:
        The active account ID, or None when no account is selected.
    """
    with _global_connection() as conn:
        row = conn.execute(
            "SELECT active_account_id FROM app_settings WHERE id = 1"
        ).fetchone()
        return row[0] if row else None


def set_active_account(account_id: int) -> None:
    """Select an account that is recorded as logged in.

    Args:
        account_id: Telegram account ID to select.

    Returns:
        None.
    """
    with _global_connection() as conn:
        account = conn.execute(
            """
            SELECT account_id FROM accounts WHERE account_id = ? AND is_logged_in = 1
        """,
            (account_id,),
        ).fetchone()
        if account is None:
            raise ValueError(f"Account {account_id} is not logged in.")
        conn.execute(
            """
            INSERT INTO app_settings (id, active_account_id) VALUES (1, ?)
            ON CONFLICT(id) DO UPDATE SET active_account_id = excluded.active_account_id
        """,
            (account_id,),
        )


def mark_account_logged_out(account_id: int) -> None:
    """Record a successful Telegram logout and clear the selection if needed.

    Args:
        account_id: Telegram account ID that was logged out.

    Returns:
        None.
    """
    with _global_connection() as conn:
        conn.execute(
            "UPDATE accounts SET is_logged_in = 0 WHERE account_id = ?", (account_id,)
        )
        conn.execute(
            """
            UPDATE app_settings SET active_account_id = NULL WHERE active_account_id = ?
        """,
            (account_id,),
        )


@contextmanager
def get_connection(account_id: int) -> Iterator[sqlite3.Connection]:
    """Open the metadata database for one Telegram account.

    Args:
        account_id: Owner of the account metadata.

    Yields:
        A connection with automatic commit, rollback, and close.
    """
    with _connection(account_directory(account_id) / "metadata.db") as conn:
        yield conn


def initialize_database(account_id: int) -> None:
    """Create the channel, file, and file-part metadata tables if needed.

    Args:
        account_id: Owner of the metadata database.

    Returns:
        None.
    """
    with get_connection(account_id) as conn:
        conn.executescript("""
            BEGIN IMMEDIATE;

            CREATE TABLE IF NOT EXISTS sync_deleted (
                key TEXT PRIMARY KEY NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sync_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                channel_id INTEGER NOT NULL,
                revision INTEGER NOT NULL,
                baseline TEXT NOT NULL
            );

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


def save_channel(
    account_id: int,
    channel_id: int,
    name: str,
    access_hash: int,
    *,
    make_default: bool = False,
) -> None:
    """Save a Telegram channel and optionally select it as the first default.

    Args:
        account_id: Channel owner.
        channel_id: Raw Telegram channel ID.
        name: Channel title.
        access_hash: Telegram access hash.
        make_default: Select the channel if there is no existing default.

    Returns:
        None.
    """
    with get_connection(account_id) as conn:
        conn.execute(
            """
            INSERT INTO channels (channel_id, name, access_hash, is_default)
            VALUES (?, ?, ?, ? AND NOT EXISTS (
                SELECT 1 FROM channels WHERE is_default = 1
            ))
            ON CONFLICT(channel_id) DO UPDATE SET
                name = excluded.name, access_hash = excluded.access_hash,
                is_default = MAX(channels.is_default, excluded.is_default)
        """,
            (channel_id, name, access_hash, make_default),
        )


def set_default_channel(account_id: int, channel_id: int) -> None:
    """Select a saved channel as the account's default.

    Args:
        account_id: Channel owner.
        channel_id: Saved channel ID to select.

    Returns:
        None.
    """
    with get_connection(account_id) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if (
            conn.execute(
                "SELECT 1 FROM channels WHERE channel_id = ?", (channel_id,)
            ).fetchone()
            is None
        ):
            raise ValueError(
                f"Channel {channel_id} is not registered for account {account_id}."
            )
        conn.execute("UPDATE channels SET is_default = 0 WHERE is_default = 1")
        conn.execute(
            "UPDATE channels SET is_default = 1 WHERE channel_id = ?", (channel_id,)
        )


def get_default_channel(account_id: int) -> sqlite3.Row | None:
    """Look up the default storage channel.

    Args:
        account_id: Channel owner.

    Returns:
        The saved default channel row, or None.
    """
    with get_connection(account_id) as conn:
        return conn.execute("SELECT * FROM channels WHERE is_default = 1").fetchone()


def list_channels(account_id: int) -> list[sqlite3.Row]:
    """List saved channels with the default channel first.

    Args:
        account_id: Channel owner.

    Returns:
        Channel summaries ordered by default flag and name.
    """
    with get_connection(account_id) as conn:
        return conn.execute("""
            SELECT channel_id, name, is_default
            FROM channels
            ORDER BY is_default DESC, name COLLATE NOCASE, channel_id
        """).fetchall()


def get_channel(account_id: int, channel_id: int) -> sqlite3.Row | None:
    """Look up a saved channel by ID.

    Args:
        account_id: Channel owner.
        channel_id: Raw Telegram channel ID.

    Returns:
        The channel row, or None.
    """
    with get_connection(account_id) as conn:
        return conn.execute(
            "SELECT * FROM channels WHERE channel_id = ?", (channel_id,)
        ).fetchone()


def delete_channel(account_id: int, channel_id: int) -> None:
    """Delete a channel and cascade the removal of local file metadata.

    Args:
        account_id: Channel owner.
        channel_id: Saved channel ID.

    Returns:
        None.
    """
    with get_connection(account_id) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO sync_deleted SELECT 'f:' || file_id "
            "FROM files WHERE channel_id = ?", (channel_id,)
        )
        deleted = conn.execute("DELETE FROM channels WHERE channel_id = ?", (channel_id,))
        if deleted.rowcount:
            conn.execute(
                "INSERT OR IGNORE INTO sync_deleted VALUES (?)", (f"c:{channel_id}",)
            )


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
    """Save a file and its ordered Telegram parts in one transaction.

    Args:
        account_id: File owner.
        file_id: Download identifier.
        channel_id: Channel containing the Telegram documents.
        filename: Original basename.
        size_bytes: Total file size in bytes.
        caption: First document caption. Defaults to the file ID.
        parts: Ordered triples of Telegram message ID, size in bytes, and optional SHA-256.
        sha256: Optional SHA-256 of the complete file.
        status: File metadata status.

    Returns:
        None.
    """
    if not parts or any(size < 0 for _, size, _ in parts):
        raise ValueError("A file requires at least one part with a valid size.")
    if sum(size for _, size, _ in parts) != size_bytes:
        raise ValueError("Part sizes must add up to the file size.")
    with get_connection(account_id) as conn:
        conn.execute(
            """
            INSERT INTO files (
                file_id, channel_id, filename, caption, size_bytes, sha256, total_parts, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
            (
                file_id,
                channel_id,
                filename,
                file_id if caption is None else caption,
                size_bytes,
                sha256,
                len(parts),
                status,
            ),
        )
        conn.executemany(
            """
            INSERT INTO file_parts (file_id, part_index, message_id, size_bytes, sha256)
            VALUES (?, ?, ?, ?, ?)
        """,
            (
                (file_id, index, message_id, size, part_sha256)
                for index, (message_id, size, part_sha256) in enumerate(parts)
            ),
        )


def file_totals(account_id: int) -> tuple[int, int]:
    """Return the indexed file count and byte total across all channels."""
    with get_connection(account_id) as conn:
        count, size = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(size_bytes), 0) FROM files"
        ).fetchone()
    return count, size


def list_files(
    account_id: int, channel_id: int, limit: int | None = None
) -> list[sqlite3.Row]:
    """List saved files in a channel, newest first.

    Args:
        account_id: File owner.
        channel_id: Channel containing the files.
        limit: Maximum rows to return, or None for all rows.

    Returns:
        One row per saved file in the selected channel.
    """
    if limit is not None and limit < 1:
        raise ValueError("File limit must be a positive integer.")
    row_limit = -1 if limit is None else min(limit, 2**63 - 1)
    with get_connection(account_id) as conn:
        return conn.execute(
            """
            SELECT file_id, filename, size_bytes, total_parts, created_at
            FROM files
            WHERE channel_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
        """,
            (channel_id, row_limit),
        ).fetchall()


def delete_file(account_id: int, channel_id: int, file_id: str) -> None:
    """Remove a file's local metadata after Telegram deletes its documents.

    Args:
        account_id: Owner of the file.
        channel_id: Channel that contained the file's documents.
        file_id: ID of the saved file.

    Returns:
        None. SQLite cascades the deletion to the associated part rows.
    """
    with get_connection(account_id) as conn:
        deleted = conn.execute(
            "DELETE FROM files WHERE file_id = ? AND channel_id = ?",
            (file_id, channel_id),
        )
        if deleted.rowcount:
            conn.execute("INSERT OR IGNORE INTO sync_deleted VALUES (?)", (f"f:{file_id}",))


def get_file(
    account_id: int, file_id: str
) -> tuple[sqlite3.Row, list[sqlite3.Row]] | None:
    """Look up a file and its ordered parts in one database snapshot.

    Args:
        account_id: File owner.
        file_id: Download identifier.

    Returns:
        The file row and ordered part rows, or None when absent.
    """
    with get_connection(account_id) as conn:
        conn.execute("BEGIN")
        file = conn.execute(
            "SELECT * FROM files WHERE file_id = ?", (file_id,)
        ).fetchone()
        if file is None:
            return None
        parts = conn.execute(
            """
            SELECT * FROM file_parts WHERE file_id = ? ORDER BY part_index
        """,
            (file_id,),
        ).fetchall()
        return file, parts


@contextmanager
def _queue_connection(account_id: int) -> Iterator[sqlite3.Connection]:
    """Open the metadata database and provision the transfer queue.

    Args:
        account_id: Queue owner.

    Yields:
        The account database connection.
    """
    with get_connection(account_id) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS transfer_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK (kind IN ('upload', 'download')),
                path TEXT NOT NULL,
                workers INTEGER NOT NULL CHECK (workers > 0),
                file_id TEXT NOT NULL,
                channel_id INTEGER,
                caption TEXT,
                CHECK ((kind = 'upload' AND channel_id IS NOT NULL)
                    OR (kind = 'download' AND channel_id IS NULL AND caption IS NULL))
            )
        """)
        # Optional extension for existing queue databases. Personal downloads
        # keep their original schema and never resolve a shared file by ID.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS shared_downloads (
                job_id INTEGER PRIMARY KEY REFERENCES transfer_jobs(id) ON DELETE CASCADE,
                drive_id INTEGER NOT NULL CHECK (drive_id > 0),
                digest TEXT NOT NULL
            )
        """)
        yield conn


def enqueue_transfer(
    account_id: int,
    kind: str,
    path: str,
    *,
    workers: int,
    file_id: str,
    channel_id: int | None = None,
    caption: str | None = None,
    shared: tuple[int, str] | None = None,
) -> int:
    """Insert an upload or download job and return its queue ID.

    Args:
        account_id: Owner of the queue.
        kind: Upload or download.
        path: Absolute source path for uploads or destination path for downloads.
        workers: Maximum transfer connections per document.
        file_id: Reserved upload ID or existing download ID.
        channel_id: Saved destination channel for an upload.
        caption: Optional upload caption.

    Returns:
        The new job ID.
    """
    with _queue_connection(account_id) as conn:
        cursor = conn.execute(
            """
            INSERT INTO transfer_jobs (kind, path, workers, file_id, channel_id, caption)
            VALUES (?, ?, ?, ?, ?, ?)
        """,
            (kind, path, workers, file_id, channel_id, caption),
        )
        if shared is not None:
            if kind != "download":
                raise ValueError("Shared drives are read-only.")
            conn.execute("INSERT INTO shared_downloads VALUES (?, ?, ?)", (cursor.lastrowid, *shared))
        return cursor.lastrowid


def list_transfers(account_id: int, *, kind: str | None = None) -> list[sqlite3.Row]:
    """List pending transfers in insertion order.

    Args:
        account_id: Queue owner.
        kind: Upload, download, or None for both.

    Returns:
        Pending transfer rows.
    """
    with _queue_connection(account_id) as conn:
        return conn.execute(
            """
            SELECT id, kind, path, workers, file_id, channel_id, caption, drive_id, digest
            FROM transfer_jobs LEFT JOIN shared_downloads ON job_id=id
            WHERE (? IS NULL OR kind = ?) ORDER BY id
        """,
            (kind, kind),
        ).fetchall()


def remove_transfer(account_id: int, item_id: int, *, kind: str | None = None) -> bool:
    """Delete a pending transfer that matches the requested kind.

    Args:
        account_id: Queue owner.
        item_id: Queue ID to remove.
        kind: Optional transfer kind to match.

    Returns:
        True if a pending row was removed.
    """
    with _queue_connection(account_id) as conn:
        cursor = conn.execute(
            """
            DELETE FROM transfer_jobs WHERE id = ? AND (? IS NULL OR kind = ?)
        """,
            (item_id, kind, kind),
        )
        return cursor.rowcount == 1


def snapshot_databases(
    account_id: int, directory: Path, *, include_global: bool = False
) -> list[Path]:
    """Take consistent SQLite snapshots in a fresh, private staging directory."""
    sources = [account_directory(account_id) / "metadata.db"]
    if include_global:
        sources.append(DATA_DIR / "global.db")

    snapshots = []
    for path in sources:
        target = directory / path.name
        target.touch(mode=0o600, exist_ok=False)
        # Read-only prevents quietly creating an empty DB if the source is missing.
        with (
            closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(target)) as snapshot,
        ):
            source.backup(snapshot, pages=256)
            if snapshot.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError(f"Backup integrity check failed for {path.name}.")
        snapshots.append(target)
    return snapshots
