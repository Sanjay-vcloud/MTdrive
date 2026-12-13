"""Read and atomically apply the portable subset of an account database."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from .db_manager import get_connection

# One record per channel or file (including all its parts). None is a tombstone.
type Records = dict[str, dict | None]
CHANNEL = "channel_id name access_hash is_default created_at".split()
FILE = "file_id channel_id filename caption size_bytes sha256 total_parts status created_at".split()
PART = "part_index message_id size_bytes sha256".split()


@dataclass(frozen=True)
class State:
    records: Records
    baseline: Records
    revision: int
    channel_id: int | None


def _read(conn: sqlite3.Connection) -> State:
    tables = {row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    if not {"channels", "files", "file_parts"} <= tables:
        raise ValueError("Missing MTDrive metadata tables.")
    records = {}
    if "sync_deleted" in tables:
        records.update((key, None) for (key,) in conn.execute("SELECT key FROM sync_deleted"))
    for row in conn.execute(f"SELECT {','.join(CHANNEL)} FROM channels"):
        records[f"c:{row['channel_id']}"] = dict(row)
    for row in conn.execute(f"SELECT {','.join(FILE)} FROM files"):
        records[f"f:{row['file_id']}"] = dict(row, parts=[])
    for row in conn.execute(f"SELECT file_id,{','.join(PART)} FROM file_parts ORDER BY part_index"):
        file = records.get(f"f:{row['file_id']}")
        if not file:
            raise ValueError("Orphaned file part.")
        file["parts"].append({k: row[k] for k in PART})
    if "sync_state" in tables:
        state = conn.execute("SELECT baseline, revision, channel_id FROM sync_state WHERE id=1").fetchone()
        if state:
            return State(records, json.loads(state[0]), state[1], state[2])
    return State(records, {}, 0, None)


def read_local(account_id: int) -> State:
    with get_connection(account_id) as conn:
        conn.execute("BEGIN")
        return _read(conn)


def read_backup(path: Path) -> State:
    """Only read known columns. Never install a downloaded schema or its triggers."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA trusted_schema=OFF")
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("Backup failed SQLite integrity checks.")
        return _read(conn)


def _integer(value: object) -> bool:
    return type(value) is int and -(2**63) <= value < 2**63


def validate(records: Records) -> None:
    """Reject malformed records and incompatible combinations before publication."""
    if not isinstance(records, dict):
        raise ValueError("Invalid sync index.")
    defaults = 0
    for key, row in records.items():
        if not isinstance(key, str) or not key.startswith(("c:", "f:")) or not key[2:]:
            raise ValueError("Invalid sync key.")
        if row is None:
            continue
        if (
            not isinstance(row, dict)
            or not _integer(row.get("channel_id"))
            or not isinstance(row.get("created_at"), str)
        ):
            raise ValueError(f"Invalid metadata for {key}.")
        channel = f"c:{row['channel_id']}"
        if key.startswith("c:"):
            if (key != channel or set(row) != set(CHANNEL)
                    or row["is_default"] not in (0, 1)
                    or not isinstance(row["name"], str)
                    or not _integer(row["access_hash"])):
                raise ValueError(f"Invalid channel {key}.")
            defaults += row["is_default"]
            continue
        if not records.get(channel):
            raise ValueError(f"File {key} refers to missing channel {channel}.")
        if (set(row) != set(FILE) | {"parts"} or key[2:] != row["file_id"]
                or not isinstance(row["filename"], str)
                or not isinstance(row["status"], str)
                or not _integer(row["total_parts"])
                or not _integer(row["size_bytes"])
                or not isinstance(row["caption"], str | None)
                or not isinstance(row["sha256"], str | None)
                or not isinstance(row["parts"], list) or not row["parts"]
                or len(row["parts"]) != row["total_parts"]):
            raise ValueError(f"Invalid file {key}.")
        size = 0
        for index, part in enumerate(row["parts"]):
            if (not isinstance(part, dict) or set(part) != set(PART)
                    or not _integer(part["part_index"]) or part["part_index"] != index
                    or not _integer(part["message_id"]) or part["message_id"] < 1
                    or not isinstance(part["sha256"], str | None)
                    or not _integer(part["size_bytes"])
                    or part["size_bytes"] < 0):
                raise ValueError(f"Invalid part for {key}.")
            size += part["size_bytes"]
        if size != row["size_bytes"]:
            raise ValueError(f"Invalid size for {key}.")
    if defaults > 1:
        raise ValueError("Conflicting default channels.")


def apply(account_id: int, previous: State, new: State) -> None:
    """Commit only if no other operation changed the index during network I/O."""
    validate(new.records)
    validate(new.baseline)
    with get_connection(account_id) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if _read(conn) != previous:
            raise RuntimeError("Local metadata changed during sync. Retry.")
        old, records = previous.records, new.records
        changed = {k for k in old.keys() | records.keys()
                   if k not in old or k not in records or old[k] != records[k]}
        # Free the unique default before assigning a different one.
        if any(k.startswith("c:") for k in changed):
            conn.execute("UPDATE channels SET is_default=0 WHERE is_default=1")
        for key in changed:
            if old.get(key) and key.startswith("f:"):
                conn.execute("DELETE FROM files WHERE file_id=?", (key[2:],))
            if old.get(key) and key.startswith("c:") and not records.get(key):
                conn.execute("DELETE FROM channels WHERE channel_id=?", (key[2:],))
            conn.execute("DELETE FROM sync_deleted WHERE key=?", (key,))
            if key in records and records[key] is None:
                conn.execute("INSERT INTO sync_deleted VALUES (?)", (key,))
        for key, row in records.items():
            if row and key.startswith("c:") and (key in changed or row["is_default"]):
                conn.execute("""
                    INSERT INTO channels(channel_id,name,access_hash,is_default,created_at)
                    VALUES (:channel_id,:name,:access_hash,:is_default,:created_at)
                    ON CONFLICT(channel_id) DO UPDATE SET name=excluded.name,
                        access_hash=excluded.access_hash, is_default=excluded.is_default,
                        created_at=excluded.created_at
                """, row)
        for key, row in records.items():
            if row and key.startswith("f:") and key in changed:
                conn.execute("""
                    INSERT INTO files(file_id,channel_id,filename,caption,size_bytes,
                                      sha256,total_parts,status,created_at)
                    VALUES (:file_id,:channel_id,:filename,:caption,:size_bytes,
                            :sha256,:total_parts,:status,:created_at)
                """, row)
                conn.executemany("""
                    INSERT INTO file_parts(file_id,part_index,message_id,size_bytes,sha256)
                    VALUES (:file_id,:part_index,:message_id,:size_bytes,:sha256)
                """, (dict(part, file_id=row["file_id"]) for part in row["parts"]))
        conn.execute("DELETE FROM sync_state")
        if new.revision:
            conn.execute("INSERT INTO sync_state VALUES (1,?,?,?)",
                         (new.channel_id, new.revision, json.dumps(new.baseline)))
