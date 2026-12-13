"""Device-local shared drive connections, separate from the personal index."""

from contextlib import contextmanager
from dataclasses import dataclass

from .account import account_directory
from .db_manager import _connection, get_connection


@dataclass(frozen=True)
class Drive:
    channel_id: int
    name: str
    revision: int
    count: int
    publishing: bool = False


@contextmanager
def _open(owner):
    with _connection(account_directory(owner) / "shared.db") as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS drives (
                channel_id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                revision INTEGER NOT NULL, count INTEGER NOT NULL,
                publishing INTEGER NOT NULL, payload BLOB NOT NULL
            )
        """)
        yield conn


def drives(owner: int) -> list[Drive]:
    if not (account_directory(owner) / "shared.db").exists():
        return []
    with _open(owner) as conn:
        return [Drive(**row) for row in conn.execute(
            "SELECT channel_id, name, revision, count, publishing FROM drives ORDER BY name COLLATE NOCASE"
        )]


def read(owner: int, channel_id: int) -> tuple[Drive, bytes] | None:
    if not (account_directory(owner) / "shared.db").exists():
        return None
    with _open(owner) as conn:
        row = conn.execute("SELECT * FROM drives WHERE channel_id=?", (channel_id,)).fetchone()
        if row:
            return Drive(*tuple(row)[:5]), row["payload"]
    return None


def save(owner: int, drive: Drive, payload: bytes, previous: int | None) -> None:
    with _open(owner) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT revision FROM drives WHERE channel_id=?", (drive.channel_id,)).fetchone()
        if (row[0] if row else None) != previous:
            raise RuntimeError("Shared drive changed during refresh. Retry.")
        conn.execute("INSERT OR REPLACE INTO drives VALUES (?, ?, ?, ?, ?, ?)", (
            drive.channel_id, drive.name, drive.revision, drive.count, drive.publishing, payload
        ))


def forget(owner: int, channel_id: int) -> None:
    if (account_directory(owner) / "shared.db").exists():
        with _open(owner) as conn:
            conn.execute("DELETE FROM drives WHERE channel_id=?", (channel_id,))


def export_files(owner: int, channel_id: int) -> list[dict]:
    """Whitelist only the selected channel's complete files and ordered parts."""
    with get_connection(owner) as conn:
        conn.execute("BEGIN")
        files = {row["file_id"]: dict(row, parts=[]) for row in conn.execute("""
            SELECT file_id, filename, size_bytes, sha256, created_at, total_parts
            FROM files WHERE channel_id=? AND status='complete'
            ORDER BY created_at DESC, rowid DESC
        """, (channel_id,))}
        for row in conn.execute("""
            SELECT p.file_id, p.part_index, p.message_id, p.size_bytes, p.sha256
            FROM file_parts p JOIN files f ON p.file_id=f.file_id
            WHERE f.channel_id=? AND f.status='complete' ORDER BY p.part_index
        """, (channel_id,)):
            part = dict(row)
            files[part.pop("file_id")]["parts"].append(part)
        return list(files.values())
