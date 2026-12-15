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


async def set_guild_value(collection, key, guild_id, value):
    """Replace exactly one guild's value without reading/replacing other guilds."""
    return await collection.update_one(
        {"_id": key},
        {"$set": {f"data.{guild_id}": value}},
        upsert=True,
    )


async def unset_guild_value(collection, key, guild_id):
    """Remove one guild's value without reading/replacing the shared document."""
    return await collection.update_one(
        {"_id": key},
        {"$unset": {f"data.{guild_id}": ""}},
    )


async def grant_galaxies_atomically(database, client, user_id, amount, audit_record):
    """Increment one wallet and append its audit row in one MongoDB transaction."""
    async with await client.start_session() as session:
        async with session.start_transaction():
            await database["kv_store"].update_one(
                {"_id": "galaxies"},
                {"$inc": {f"data.{user_id}": int(amount)}},
                upsert=True,
                session=session,
            )
            await database["admin_audit"].insert_one(
                audit_record,
                session=session,
            )
