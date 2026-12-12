from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ...core.account import AccountDetails
from .console import console


def status_panel(active_id: int | None, accounts: list[AccountDetails]) -> None:
    """Display the active account and details for each logged-in account.

    Args:
        active_id: Selected Telegram account ID, if any.
        accounts: Account details from SQLite.

    Returns:
        None.
    """
    details = Table.grid(padding=(0, 2))
    details.add_column(style="muted")
    details.add_column()
    active = next(
        (account for account in accounts if account.account_id == active_id), None
    )

    active_label = Text("None", style="muted")
    if active is not None:
        active_label = Text(str(active.account_id), style="primary")
        active_label.append(
            f" · {active.first_name or 'Unnamed account'}", style="default"
        )
    details.add_row("Active account", active_label)

    if accounts:
        table = Table(
            title="Logged-in accounts", title_justify="left", header_style="heading"
        )
        table.add_column("Account", overflow="fold")
        table.add_column("Premium")
        table.add_column("Login (UTC)", overflow="fold")
        table.add_column("Last used (UTC)", overflow="fold")
        for account in accounts:
            name = Text(account.first_name or "Unnamed account")
            if account.username:
                name.append(f" @{account.username}", style="muted")
            name.append(f" (ID: {account.account_id})", style="muted")
            table.add_row(
                name,
                "Yes" if account.is_premium else "No",
                Text(account.login_at),
                Text(account.last_used_at),
            )
    else:
        table = Text("No logged-in accounts.", style="muted")

    console.print(
        Panel(
            details,
            title="[heading]MTDrive Status[/]",
            border_style="primary",
            expand=False,
        )
    )
    console.print(table)


def storage_panel(
    initialized: bool,
    channel_name: str | None = None,
    channel_id: int | None = None,
) -> None:
    """Display the local storage initialization state.

    Args:
        initialized: Whether the account has a storage channel.
        channel_name: Channel title, when available.
        channel_id: Channel ID, when available.

    Returns:
        None.
    """
    table = Table.grid(padding=(0, 3))

    table.add_column(style="muted")
    table.add_column()

    table.add_row(
        "Storage status",
        "[success]✓ Initialized[/]" if initialized else "[warning]✗ Not initialized[/]",
    )

    if initialized:
        table.add_row("Channel name", Text(channel_name or "N/A"))

        table.add_row(
            "Channel ID", str(channel_id) if channel_id is not None else "N/A"
        )

        table.add_row("Storage backend", "[info]Telegram[/]")

        table.add_row("Metadata backend", "[info]SQLite[/]")

    else:
        table.add_row("Action", "Run 'init' to initialize storage.")

    panel = Panel(
        table,
        title="[heading]Storage Status[/]",
        border_style="primary" if initialized else "warning",
        padding=(1, 2),
        expand=False,
    )

    console.print(panel)


def init_panel(
    channel_name: str,
    channel_id: int,
    title: str = "MTDrive",
) -> None:
    """Display details of a created or selected storage channel.

    Args:
        channel_name: Channel title.
        channel_id: Telegram channel ID.
        title: Heading to display above the channel details.

    Returns:
        None.
    """
    table = Table.grid(padding=(0, 3))

    table.add_column(style="muted")
    table.add_column()

    table.add_row("Channel name", Text(channel_name))

    table.add_row("Channel ID", str(channel_id))

    table.add_row("Storage type", "[info]Private channel[/]")

    table.add_row("Metadata backend", "[info]SQLite[/]")

    panel = Panel(
        table,
        title=title,
        border_style="success",
        padding=(1, 2),
        expand=False,
    )

    console.print(panel)
