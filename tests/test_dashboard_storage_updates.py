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


async def main():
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
