"""Shared section, toolbar and ordering definitions."""

from ..core.storage import FileSort

PAGES = {
    "Dashboard": ("drive", "upload", "init", "add"),
    "My Drive": ("upload", "download", "search", "sort", "delete"),
    "Channels": ("open", "create", "default", "share", "init", "delete"),
    "Shared Drives": ("discover", "connect", "refresh", "disconnect"),
    "Uploads": ("upload", "start", "remove", "stop"),
    "Downloads": ("drive", "start", "remove", "stop"),
    "Queue": ("start", "remove", "stop"),
    "Backup": ("backup", "global", "snapshots", "restore"),
    "Sync": ("status", "merge", "pull", "push", "resolve"),
    "Accounts": ("add", "switch", "logout"),
    "Settings": ("theme", "connections", "automatic"),
}
SHARED_FILES = ("drives", "download", "search", "sort", "refresh")
LABELS = {
    "drives": "All drives", "share": "Sharing", "connect": "Connect / open",
    "drive": "My Drive", "init": "Initialize", "add": "Add account",
    "default": "Set default", "start": "Start / retry", "stop": "Stop",
    "backup": "Back up", "global": "Include global", "snapshots": "List backups",
    "status": "Check status", "resolve": "Resolve", "connections": "Workers",
    "automatic": "Auto sync", "theme": "Theme",
}
QUEUE_KINDS = {"Uploads": "upload", "Downloads": "download", "Queue": None}
SORTS = {
    "Newest": FileSort.NEWEST,
    "Name A–Z": FileSort.NAME,
    "Name Z–A": FileSort.NAME_DESC,
    "Largest": FileSort.LARGEST,
    "Smallest": FileSort.SMALLEST,
}
