"""Regression tests for atomic guild-scoped key-value updates."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard_storage import set_guild_fields, set_guild_value, unset_guild_value


class FakeCollection:
    def __init__(self):
        self.documents = {}

    async def update_one(self, query, update, upsert=False):
        key = query["_id"]
        document = self.documents.setdefault(key, {"_id": key, "data": {}})
        for path, value in update.get("$set", {}).items():
            parts = path.split(".")
            target = document
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = value
        for path in update.get("$unset", {}):
            parts = path.split(".")
            target = document
            for part in parts[:-1]:
                target = target.get(part, {})
            target.pop(parts[-1], None)



class FakeTransaction:
    def __init__(self, database):
        self.database = database
        self.before_wallet = None
        self.before_audit = None

    async def __aenter__(self):
        self.before_wallet = dict(self.database.wallet)
        self.before_audit = list(self.database.audit)

    async def __aexit__(self, exc_type, exc, traceback):
        if exc_type is not None:
            self.database.wallet = self.before_wallet
            self.database.audit = self.before_audit
        return False


class FakeSession:
    def __init__(self, database):
        self.database = database

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False

    def start_transaction(self):
        return FakeTransaction(self.database)


class FakeClient:
    def __init__(self, database):
        self.database = database

    async def start_session(self):
        return FakeSession(self.database)


class FakeDatabase:
    def __init__(self):
        self.wallet = {"100": 20}
        self.audit = []
        self.fail_audit = False

    def __getitem__(self, name):
        return self

    async def update_one(self, query, update, upsert=False, session=None):
        user_id, amount = next(iter(update["$inc"].items()))
        key = user_id.split(".", 1)[1]
        self.wallet[key] = self.wallet.get(key, 0) + amount

    async def insert_one(self, record, session=None):
        if self.fail_audit:
            raise OSError("simulated audit insert failure")
        self.audit.append(record)


async def test_atomic_wallet_grant():
    from dashboard_storage import grant_galaxies_atomically

    database = FakeDatabase()
    client = FakeClient(database)
    record = {"action": "grant_galaxies", "target_id": "100"}
    await grant_galaxies_atomically(database, client, "100", 30, record)
    assert database.wallet["100"] == 50
    assert database.audit == [record]

    before_wallet = dict(database.wallet)
    before_audit = list(database.audit)
    database.fail_audit = True
    try:
        await grant_galaxies_atomically(
            database, client, "100", 40,
            {"action": "grant_galaxies", "target_id": "100"},
        )
    except OSError:
        pass
    else:
        raise AssertionError("Audit failure should abort the transaction")
    assert database.wallet == before_wallet
    assert database.audit == before_audit


async def main():
    await test_atomic_wallet_grant()
    collection = FakeCollection()
    collection.documents["community_starboard"] = {
        "_id": "community_starboard",
        "data": {
            "100": {"channel_id": 11, "threshold": 3, "posted": {"message": 77}},
            "200": {"channel_id": 22, "threshold": 5, "posted": {"message": 88}},
        },
    }

    await set_guild_fields(
        collection, "community_starboard", "100",
        {"channel_id": 33, "threshold": 4},
    )
    data = collection.documents["community_starboard"]["data"]
    assert data["100"] == {
        "channel_id": 33, "threshold": 4, "posted": {"message": 77}
    }
    assert data["200"] == {
        "channel_id": 22, "threshold": 5, "posted": {"message": 88}
    }

    await set_guild_value(
        collection, "community_level_settings", "100",
        {"enabled": True, "xp_min": 15, "xp_max": 25},
    )
    assert collection.documents["community_level_settings"]["data"]["100"] == {
        "enabled": True, "xp_min": 15, "xp_max": 25
    }

    await unset_guild_value(collection, "community_starboard", "100")
    data = collection.documents["community_starboard"]["data"]
    assert "100" not in data
    assert "200" in data
    print("Dashboard storage tests passed: guild isolation and bot-owned field preservation.")


if __name__ == "__main__":
    asyncio.run(main())
