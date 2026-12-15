"""Atomic guild-scoped updates for shared dashboard key-value documents."""


async def set_guild_fields(collection, key, guild_id, fields):
    """Set only the supplied fields for one guild without replacing other guilds."""
    if not fields:
        return
    updates = {
        f"data.{guild_id}.{field}": value
        for field, value in fields.items()
    }
    return await collection.update_one(
        {"_id": key},
        {"$set": updates},
        upsert=True,
    )


async def unset_guild_value(collection, key, guild_id):
    """Remove one guild's value without reading/replacing the shared document."""
    return await collection.update_one(
        {"_id": key},
        {"$unset": {f"data.{guild_id}": ""}},
        upsert=True,
    )
