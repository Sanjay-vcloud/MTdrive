DEFAULT_CHANNEL_NAME = "telestore"


async def initialize_storage(name: str) -> None:
    # TODO: Authenticate, resolve or create the storage channel, and mark it as default.
    raise NotImplementedError("Initializing Telegram storage is not implemented yet.")


async def create_channel(title: str) -> None:
    # TODO: Create the channel in Telegram, then register it in the account database.
    raise NotImplementedError("Creating Telegram channels is not implemented yet.")


async def delete_channel(channel_id: int) -> None:
    # TODO: Delete the channel in Telegram, then remove its local metadata.
    raise NotImplementedError("Deleting Telegram channels is not implemented yet.")
