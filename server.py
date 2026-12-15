import os
import copy
import asyncio
import hashlib
import re
import unicodedata
import secrets
import time
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument
from pydantic import BaseModel, Field
from typing import Any
import user_system

MONGO_URI = os.getenv("MONGO_URI", "")
CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "")
ADMIN_DISCORD_IDS = {value.strip() for value in os.getenv("ADMIN_DISCORD_IDS", "").split(",") if value.strip().isdigit()}
REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI", "")
SESSION_COOKIE = "cg_dashboard_session"
STATE_COOKIE = "cg_oauth_state"
SESSION_TTL = 60 * 60 * 24 * 30

# Encrypt OAuth credentials at rest using a key derived from the configured
# Discord client secret. No additional deployment secret is required.
from cryptography.fernet import Fernet, InvalidToken
_TOKEN_CIPHER = Fernet(__import__("base64").urlsafe_b64encode(hashlib.sha256(("cosmic-dashboard:" + CLIENT_SECRET).encode()).digest()))

def encrypt_token(value: str) -> str:
    return "enc:" + _TOKEN_CIPHER.encrypt(value.encode()).decode()

def decrypt_token(value: str) -> str:
    try:
        return _TOKEN_CIPHER.decrypt(value[4:].encode()).decode()
    except (InvalidToken, ValueError) as exc:
        raise HTTPException(401, "Stored Discord session could not be decrypted; sign in again") from exc

if not MONGO_URI:
    raise RuntimeError("MONGO_URI is required")
if not (CLIENT_ID and CLIENT_SECRET and REDIRECT_URI):
    raise RuntimeError("DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET and DISCORD_REDIRECT_URI are required")

mongo = AsyncIOMotorClient(MONGO_URI)
db = mongo["cosmic_galaxy"]
user_system.configure_database(db)
app = FastAPI(title="Cosmic Galaxy Dashboard API", docs_url=None, redoc_url=None)
app.include_router(user_system.router)

DEFAULT_CONFIG = {
    "appearance": {"accent": "#9a7cff", "embed_color": "#8064ff", "welcome_title": "أهلًا بك في مجرتنا 🌌", "welcome_message": "نورت سيرفر {server} يا {user}!"},
    "commands": {"disabled": [], "aliases": {}},
    "welcome": {"enabled": False, "channel_id": "", "message": "أهلًا {user} في {server}!"},
    "leave": {"enabled": False, "channel_id": "", "message": "مع السلامة يا {user}."},
    "tickets": {"enabled": False, "category_id": "", "staff_role_id": ""},
    "roles": {"autorole_id": ""},
    "moderation": {"log_channel_id": "", "anti_spam": False, "anti_link": False, "anti_mention_spam": False},
}

class ConfigPayload(BaseModel):
    config: dict[str, Any] = Field(...)
    managed_sections: list[str] = Field(default_factory=list)

def merge_defaults(value: dict[str, Any]) -> dict[str, Any]:
    result = {k: (v.copy() if isinstance(v, dict) else v) for k, v in DEFAULT_CONFIG.items()}
    for section, fields in value.items():
        if section in result and isinstance(fields, dict):
            result[section].update(fields)
    return result

def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(config, dict) or len(str(config)) > 40000:
        raise HTTPException(400, "Invalid or oversized configuration")
    clean = merge_defaults({})
    for section, fields in config.items():
        if section not in DEFAULT_CONFIG or not isinstance(fields, dict):
            continue
        for key, value in fields.items():
            if key not in DEFAULT_CONFIG[section]:
                continue
            if key in ("enabled", "anti_spam", "anti_link", "anti_mention_spam"):
                if isinstance(value, bool):
                    clean[section][key] = value
            elif key == "disabled":
                if isinstance(value, list) and len(value) <= 300 and all(isinstance(x, str) and len(x) <= 80 for x in value):
                    clean[section][key] = list(dict.fromkeys(x.strip().lower().lstrip("!") for x in value if x.strip()))
            elif key == "aliases":
                if not isinstance(value, dict) or len(value) > 100:
                    raise HTTPException(400, "Invalid command aliases")
                normalized = {}
                token_pattern = re.compile(r"^[\w\-\u0600-\u06ff]{1,40}$", re.UNICODE)
                for alias, target in value.items():
                    if not isinstance(alias, str) or not isinstance(target, str):
                        raise HTTPException(400, "Command aliases must be text")
                    alias = alias.strip().lower().lstrip("!")
                    target = target.strip().lower().lstrip("!")
                    if not token_pattern.fullmatch(alias) or not token_pattern.fullmatch(target) or alias == target:
                        raise HTTPException(400, "Aliases must be single command words and differ from their targets")
                    if alias in normalized:
                        raise HTTPException(400, "Duplicate command alias")
                    normalized[alias] = target
                # The bot resolves one alias hop only; reject chains and cycles
                # so a saved shortcut always resolves deterministically.
                if any(target in normalized for target in normalized.values()):
                    raise HTTPException(400, "An alias cannot point to another custom alias")
                clean[section][key] = normalized
            elif isinstance(value, str) and len(value) <= 2000:
                clean[section][key] = value.strip()
    return clean

async def get_session(request: Request):
    sid = request.cookies.get(SESSION_COOKIE)
    if not sid:
        return None
    sid_hash = hashlib.sha256(sid.encode()).hexdigest()
    record = await db["dashboard_sessions"].find_one({"_id": sid_hash, "expires": {"$gt": int(time.time())}})
    if not record:
        # Migrate legacy sessions whose raw cookie ID was stored as MongoDB _id.
        legacy = await db["dashboard_sessions"].find_one({"_id": sid, "expires": {"$gt": int(time.time())}})
        if legacy:
            record = dict(legacy)
            record["_id"] = sid_hash
            await db["dashboard_sessions"].insert_one(record)
            await db["dashboard_sessions"].delete_one({"_id": sid})
    if not record:
        return None
    # Migrate older plaintext session records on first access.
    try:
        for field in ("access_token", "refresh_token"):
            value = record.get(field)
            if not value:
                continue
            if value.startswith("enc:"):
                record[field] = decrypt_token(value)
            else:
                await db["dashboard_sessions"].update_one({"_id": record["_id"]}, {"$set": {field: encrypt_token(value)}})
    except InvalidToken:
        # A rotated Discord client secret changes the encryption key; force a fresh OAuth login.
        await db["dashboard_sessions"].delete_one({"_id": record["_id"]})
        return None
    return record

async def refresh_discord_session(session):
    """Refresh once per session, even when several dashboard API calls arrive together."""
    session_id = session["_id"]
    now = int(time.time())
    if int(session.get("token_expires", 0) or 0) > now + 60:
        return

    # Discord rotates refresh tokens. A MongoDB lease prevents parallel API
    # requests (or serverless instances) from consuming the same refresh token.
    lock_until = now + 45
    lock = await db["dashboard_sessions"].find_one_and_update(
        {
            "_id": session_id,
            "$or": [
                {"refresh_lock_until": {"$exists": False}},
                {"refresh_lock_until": {"$lte": now}},
            ],
        },
        {"$set": {"refresh_lock_until": lock_until}},
        return_document=ReturnDocument.AFTER,
    )

    if not lock:
        # Another request owns the refresh. Wait for its rotated token to land.
        for _ in range(40):
            await asyncio.sleep(0.25)
            latest = await db["dashboard_sessions"].find_one({"_id": session_id})
            if not latest:
                raise HTTPException(401, "Discord session expired; sign in again")
            if int(latest.get("token_expires", 0) or 0) > int(time.time()) + 60:
                session["access_token"] = decrypt_token(latest["access_token"])
                session["refresh_token"] = decrypt_token(latest["refresh_token"])
                session["token_expires"] = int(latest["token_expires"])
                return
        raise HTTPException(503, "Discord session is being refreshed; please retry")

    try:
        # Re-read after acquiring the lease: a previous request may have
        # completed a refresh just before this request acquired the lock.
        latest = await db["dashboard_sessions"].find_one({"_id": session_id})
        if not latest:
            raise HTTPException(401, "Discord session expired; sign in again")
        latest_expiry = int(latest.get("token_expires", 0) or 0)
        if latest_expiry > int(time.time()) + 60:
            session["access_token"] = decrypt_token(latest["access_token"])
            session["refresh_token"] = decrypt_token(latest["refresh_token"])
            session["token_expires"] = latest_expiry
            return

        stored_refresh = latest.get("refresh_token", "")
        refresh_token = decrypt_token(stored_refresh) if stored_refresh.startswith("enc:") else stored_refresh
        if not refresh_token:
            raise HTTPException(401, "Discord session expired; sign in again")

        async with httpx.AsyncClient(timeout=20) as client:
            refresh_response = await client.post(
                "https://discord.com/api/v10/oauth2/token",
                data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "grant_type": "refresh_token", "refresh_token": refresh_token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        if refresh_response.status_code != 200:
            # A rejected refresh token is a real re-auth requirement; transient
            # Discord/network failures should not destroy the stored session.
            if refresh_response.status_code in (400, 401):
                raise HTTPException(401, "Discord session expired; sign in again")
            raise HTTPException(503, "Discord is temporarily unavailable; please retry")
        refreshed = refresh_response.json()
        session["access_token"] = refreshed["access_token"]
        session["refresh_token"] = refreshed.get("refresh_token") or refresh_token
        session["token_expires"] = int(time.time()) + int(refreshed.get("expires_in", 3600))
        await db["dashboard_sessions"].update_one(
            {"_id": session_id},
            {"$set": {
                "access_token": encrypt_token(session["access_token"]),
                "refresh_token": encrypt_token(session["refresh_token"]),
                "token_expires": session["token_expires"],
            }},
        )
    finally:
        await db["dashboard_sessions"].update_one(
            {"_id": session_id, "refresh_lock_until": lock_until},
            {"$unset": {"refresh_lock_until": ""}},
        )


async def get_user_guilds(session):
    if session.get("token_expires", 0) <= int(time.time()) + 60:
        await refresh_discord_session(session)

    # Dashboard initialization can call /me, config, resources and connection
    # almost simultaneously. Reuse the user's managed-guild list briefly so
    # those requests do not hammer Discord's user-guild endpoint.
    now = int(time.time())
    cached_guilds = session.get("guilds_cache")
    cached_at = int(session.get("guilds_cache_at", 0) or 0)
    if isinstance(cached_guilds, list) and 0 <= now - cached_at < 60:
        return cached_guilds

    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            "https://discord.com/api/v10/users/@me/guilds",
            headers={"Authorization": f"Bearer {session['access_token']}"},
        )

    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After", "5")
        raise HTTPException(
            status_code=503,
            detail=f"Discord is temporarily rate-limiting server-list requests. Please retry in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
    if response.status_code in (401, 403):
        raise HTTPException(401, "Discord authorization expired; sign in again")
    if response.status_code != 200:
        raise HTTPException(503, "Discord server list is temporarily unavailable; please retry")

    guilds = response.json()
    managed = []
    for guild in guilds:
        perms = int(guild.get("permissions", "0"))
        if perms & 0x20 or perms & 0x8:
            managed.append({"id": guild["id"], "name": guild["name"], "icon": guild.get("icon"), "bot_present": False})
    linked_docs = await db["dashboard_links"].find({"_id": {"$in": [g["id"] for g in managed]}}).to_list(length=500)
    linked_ids = {doc["_id"] for doc in linked_docs}
    for guild in managed:
        guild["linked"] = guild["id"] in linked_ids
    if BOT_TOKEN:
        headers = {"Authorization": f"Bot {BOT_TOKEN}"}
        semaphore = asyncio.Semaphore(8)
        async with httpx.AsyncClient(timeout=12) as client:
            async def check_guild(guild):
                async with semaphore:
                    try:
                        result = await client.get(f"https://discord.com/api/v10/guilds/{guild['id']}", headers=headers)
                        if result.status_code == 200:
                            guild["bot_present"] = True
                        elif result.status_code == 404:
                            guild["bot_present"] = False
                        else:
                            guild["bot_present"] = True if guild["linked"] else None
                    except httpx.HTTPError:
                        guild["bot_present"] = True if guild["linked"] else None
            await asyncio.gather(*(check_guild(g) for g in managed))
    else:
        # The bot publishes its live guild IDs to dashboard_meta every 20 seconds.
        # Use that fresh bot-originated cache when the dashboard host does not
        # have the bot token; this is more reliable than old dashboard links.
        bot_doc = await db["dashboard_meta"].find_one({"_id": "bot_guilds"})
        updated_at = float((bot_doc or {}).get("updated_at", 0) or 0)
        cache_is_fresh = 0 <= time.time() - updated_at <= 180
        cached_ids = {str(gid) for gid in (bot_doc or {}).get("guild_ids", [])}
        if not cached_ids:
            cached_ids = {
                str(item.get("id")) for item in (bot_doc or {}).get("guilds", [])
                if isinstance(item, dict) and item.get("id")
            }
        for guild in managed:
            if cache_is_fresh:
                guild["bot_present"] = guild["id"] in cached_ids
            else:
                # Keep a previously verified link usable during brief sync gaps,
                # but do not claim a definitive presence from stale data.
                guild["bot_present"] = True if guild["linked"] else None
    # Persist a short-lived cache across serverless function invocations.
    await db["dashboard_sessions"].update_one(
        {"_id": session["_id"]},
        {"$set": {"guilds_cache": managed, "guilds_cache_at": now}},
    )
    session["guilds_cache"] = managed
    session["guilds_cache_at"] = now
    return managed

async def require_guild_access(request: Request, guild_id: str):
    session = await get_session(request)
    if not session:
        raise HTTPException(401, "Please sign in with Discord")
    guilds = await get_user_guilds(session)
    guild = next((g for g in guilds if g["id"] == guild_id), None)
    if not guild:
        raise HTTPException(403, "You need Manage Server or Administrator permission")
    if not guild["bot_present"]:
        raise HTTPException(409, "Cosmic Galaxy is not in this server")
    return session, guild

@app.get("/api/auth/discord")
async def discord_login():
    state = secrets.token_urlsafe(32)
    params = {"client_id": CLIENT_ID, "redirect_uri": REDIRECT_URI, "response_type": "code", "scope": "identify guilds", "state": state, "prompt": "consent"}
    response = RedirectResponse("https://discord.com/oauth2/authorize?" + urlencode(params), status_code=302)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, secure=True, samesite="lax")
    return response

@app.get("/api/auth/callback")
async def discord_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    expected = request.cookies.get(STATE_COOKIE)
    is_bot_install = bool(expected and expected.startswith("install:"))
    if error:
        target = "/dashboard.html?bot_add_error=" + error if is_bot_install else "/dashboard.html?login_error=" + error
        response = RedirectResponse(target, status_code=302)
        response.delete_cookie(STATE_COOKIE)
        return response
    if not code or not state or not expected or not secrets.compare_digest(state, expected):
        raise HTTPException(400, "Invalid OAuth state")
    # Discord returns here after the user approves adding the bot.
    # The bot installation itself is completed by Discord before this redirect.
    if state.startswith("install:"):
        parts = state.split(":", 2)
        if len(parts) != 3:
            raise HTTPException(400, "Invalid bot installation state")
        guild_id = parts[1]
        response = RedirectResponse("/dashboard.html?guild=" + guild_id + "&bot_added=1", status_code=302)
        response.delete_cookie(STATE_COOKIE)
        return response
    async with httpx.AsyncClient(timeout=20) as client:
        token_response = await client.post("https://discord.com/api/v10/oauth2/token", data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT_URI}, headers={"Content-Type": "application/x-www-form-urlencoded"})
        if token_response.status_code != 200:
            raise HTTPException(502, "Discord OAuth token exchange failed")
        token = token_response.json()
        user_response = await client.get("https://discord.com/api/v10/users/@me", headers={"Authorization": f"Bearer {token['access_token']}"})
        if user_response.status_code != 200:
            raise HTTPException(502, "Could not read Discord profile")
        user = user_response.json()
    sid = secrets.token_urlsafe(40)
    now = int(time.time())
    await db["dashboard_sessions"].insert_one({"_id": hashlib.sha256(sid.encode()).hexdigest(), "user": user, "access_token": encrypt_token(token["access_token"]), "refresh_token": encrypt_token(token.get("refresh_token") or ""), "token_expires": now + int(token.get("expires_in", 3600)), "expires": now + SESSION_TTL})
    response = RedirectResponse("/dashboard.html", status_code=302)
    response.delete_cookie(STATE_COOKIE)
    response.set_cookie(SESSION_COOKIE, sid, max_age=SESSION_TTL, httponly=True, secure=True, samesite="lax")
    return response

@app.get("/api/me")
async def me(request: Request):
    session = await get_session(request)
    if not session:
        raise HTTPException(401, "Not signed in")
    guilds = await get_user_guilds(session)
    return {"user": {k: session["user"].get(k) for k in ("id", "username", "global_name", "avatar")}, "guilds": guilds}

@app.post("/api/logout")
async def logout(request: Request):
    sid = request.cookies.get(SESSION_COOKIE)
    if sid:
        sid_hash = hashlib.sha256(sid.encode()).hexdigest()
        await db["dashboard_sessions"].delete_one({"_id": sid_hash})
        await db["dashboard_sessions"].delete_one({"_id": sid})
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE)
    return response

@app.get("/api/guilds/{guild_id}/invite")
async def guild_invite(request: Request, guild_id: str):
    session = await get_session(request)
    if not session:
        raise HTTPException(401, "Please sign in with Discord")
    guilds = await get_user_guilds(session)
    guild = next((g for g in guilds if g["id"] == guild_id), None)
    if not guild:
        raise HTTPException(403, "You need Manage Server or Administrator permission")
    if guild["bot_present"]:
        raise HTTPException(409, "Cosmic Galaxy is already in this server")
    # Least-privilege baseline for core moderation, tickets, autorole, and slash commands; no Administrator permission.
    permissions = str(1099511753814 + 268435456 + 2147483648)
    install_state = "install:" + guild_id + ":" + secrets.token_urlsafe(24)
    params = {
        "client_id": CLIENT_ID,
        "scope": "bot applications.commands",
        "permissions": permissions,
        "guild_id": guild_id,
        "disable_guild_select": "true",
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "state": install_state,
    }
    response = JSONResponse({"invite_url": "https://discord.com/oauth2/authorize?" + urlencode(params)})
    response.set_cookie(STATE_COOKIE, install_state, max_age=600, httponly=True, secure=True, samesite="lax")
    return response


@app.post("/api/guilds/{guild_id}/link-code")
async def create_link_code(request: Request, guild_id: str):
    session = await get_session(request)
    if not session:
        raise HTTPException(401, "Please sign in with Discord")
    guilds = await get_user_guilds(session)
    guild = next((g for g in guilds if g["id"] == guild_id), None)
    if not guild:
        raise HTTPException(403, "You need Manage Server or Administrator permission")
    # A short-lived, single-use code binds the signed-in Discord user to this guild.
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    code_hash = hashlib.sha256(code.encode("ascii")).hexdigest()
    now = int(time.time())
    await db["dashboard_link_codes"].delete_many({"user_id": session["user"]["id"], "guild_id": guild_id, "used": False})
    await db["dashboard_link_codes"].insert_one({
        "_id": code_hash, "user_id": session["user"]["id"], "guild_id": guild_id,
        "created_at": now, "expires": now + 600, "used": False
    })
    return {"code": code, "command": "!link " + code, "expires_in": 600}

@app.get("/api/guilds/{guild_id}/resources")
async def guild_resources(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    # Prefer the bot's periodically refreshed MongoDB snapshot. This avoids
    # requiring a second Discord bot token in the dashboard's Vercel env.
    snapshot = await db["dashboard_resources"].find_one({"_id": str(guild_id)})
    updated_at = float((snapshot or {}).get("updated_at", 0) or 0)
    if not snapshot or not (0 <= time.time() - updated_at <= 180):
        if not BOT_TOKEN:
            raise HTTPException(503, "بيانات الرومات لسه ما اتزامنتش من البوت. تأكد إن البوت شغال ومحدّث.")
        headers = {"Authorization": f"Bot {BOT_TOKEN}"}
        async with httpx.AsyncClient(timeout=15) as client:
            roles_response, channels_response, bot_response = await asyncio.gather(
                client.get(f"https://discord.com/api/v10/guilds/{guild_id}/roles", headers=headers),
                client.get(f"https://discord.com/api/v10/guilds/{guild_id}/channels", headers=headers),
                client.get("https://discord.com/api/v10/users/@me", headers=headers),
            )
            if any(r.status_code != 200 for r in (roles_response, channels_response, bot_response)):
                raise HTTPException(502, "تعذر تحميل رومات ورتب السيرفر من Discord")
            bot_id = bot_response.json()["id"]
            member_response = await client.get(f"https://discord.com/api/v10/guilds/{guild_id}/members/{bot_id}", headers=headers)
            if member_response.status_code != 200:
                raise HTTPException(502, "تعذر قراءة ترتيب رتبة البوت")
        roles = roles_response.json()
        channels = channels_response.json()
        member = member_response.json()
        role_by_id = {str(role["id"]): role for role in roles}
        bot_role_ids = [guild_id, *member.get("roles", [])]
        bot_positions = [role_by_id[rid]["position"] for rid in bot_role_ids if rid in role_by_id]
        bot_top_position = max(bot_positions, default=0)
        bot_permissions = 0
        for rid in bot_role_ids:
            if rid in role_by_id:
                bot_permissions |= int(role_by_id[rid].get("permissions", "0"))
    else:
        roles = snapshot.get("roles", [])
        channels = snapshot.get("channels", [])
        bot_top_position = int(snapshot.get("bot_top_position", 0) or 0)
        bot_permissions = int(snapshot.get("bot_permissions", "0") or 0)
    can_manage_roles = bool(bot_permissions & 268435456)
    dangerous_permissions = 8 | 32 | 268435456  # Administrator, Manage Guild, Manage Roles
    safe_roles = [{"id": str(role["id"]), "name": role["name"], "position": int(role.get("position", 0))} for role in roles
        if can_manage_roles and str(role["id"]) != guild_id and not role.get("managed", False)
        and int(role.get("position", 0)) < bot_top_position
        and not (int(role.get("permissions", "0")) & dangerous_permissions)]
    safe_roles.sort(key=lambda role: role["position"], reverse=True)
    channel_list = [{"id": str(channel["id"]), "name": channel["name"], "type": int(channel["type"]), "position": int(channel.get("position", 0))}
        for channel in channels if int(channel.get("type", -1)) in (0, 4, 5)]
    channel_list.sort(key=lambda channel: (channel["type"], channel["position"]))
    return {"roles": safe_roles, "channels": channel_list, "can_manage_roles": can_manage_roles}

@app.get("/api/guilds/{guild_id}/cases")
async def get_moderation_cases(request: Request, guild_id: str, status: str = "all"):
    await require_guild_access(request, guild_id)
    legacy_query = {"guild_id": guild_id}
    if status in ("open", "reviewed", "ignored"):
        legacy_query["status"] = status
    cursor = db["moderation_cases"].find(legacy_query, {"guild_id": 0}).sort("created_at", -1).limit(50)
    cases = []
    async for doc in cursor:
        cases.append({
            "id": str(doc.get("_id", "")),
            "title": str(doc.get("title", "Moderation event"))[:180],
            "description": str(doc.get("description", ""))[:3000],
            "created_at": int(doc.get("created_at", 0)),
            "status": str(doc.get("status", "open")),
            "source": "legacy",
        })
    center_doc = await db["kv_store"].find_one({"_id": "moderation_cases"})
    center_rows = ((center_doc or {}).get("data", {}) or {}).get(str(guild_id), [])
    for row in center_rows:
        row_status = str(row.get("status", "applied"))
        if status != "all" and row_status != status and not (status == "open" and row_status == "pending_review"):
            continue
        cases.append({
            "id": str(row.get("id", "")),
            "title": f"{row.get('rule', 'Moderation')} · {row.get('action', 'case')}",
            "description": f"Target: {row.get('target_name', row.get('target_id'))} ({row.get('target_id')})\nReason: {row.get('reason', '')}\nStatus: {row_status}\nCase ID: {row.get('id')}",
            "created_at": int(row.get("created_at", 0)),
            "status": "open" if row_status == "pending_review" else row_status,
            "source": "center",
        })
    cases.sort(key=lambda item: item["created_at"], reverse=True)
    return {"cases": cases[:50]}


@app.post("/api/guilds/{guild_id}/cases/{case_id}")
async def update_moderation_case(request: Request, guild_id: str, case_id: str, payload: dict[str, Any]):
    session, guild = await require_guild_access(request, guild_id)
    status = payload.get("status")
    if status not in ("reviewed", "ignored"):
        raise HTTPException(400, "Invalid case status")
    result = await db["moderation_cases"].update_one(
        {"_id": case_id, "guild_id": guild_id},
        {"$set": {"status": status, "reviewed_at": int(time.time()), "reviewed_by": session["user"]["id"]}},
    )
    if result.matched_count:
        return {"ok": True, "status": status}
    center_doc = await db["kv_store"].find_one({"_id": "moderation_cases"})
    data = (center_doc or {}).get("data", {})
    rows = data.get(str(guild_id), [])
    record = next((row for row in rows if str(row.get("id")) == str(case_id)), None)
    if not record:
        raise HTTPException(404, "Case not found")
    record["status"] = status
    record.setdefault("review", []).append({
        "by": session["user"]["id"], "at": int(time.time()),
        "decision": status, "reason": "Reviewed from dashboard",
    })
    await db["kv_store"].update_one({"_id": "moderation_cases"}, {"$set": {"data": data}})
    return {"ok": True, "status": status}


@app.get("/api/guilds/{guild_id}/moderation-center")
async def get_moderation_center(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    doc = await db["kv_store"].find_one({"_id": "moderation_center"})
    configs = (doc or {}).get("data", {})
    return {"config": configs.get(str(guild_id), {})}


@app.put("/api/guilds/{guild_id}/moderation-center")
async def put_moderation_center(request: Request, guild_id: str):
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Origin check failed")
    session, guild = await require_guild_access(request, guild_id)
    payload = await request.json()
    config = payload.get("config")
    if not isinstance(config, dict) or len(str(config)) > 60000:
        raise HTTPException(400, "Invalid moderation configuration")
    allowed_modes = {"off", "observe", "enforce"}
    allowed_actions = {"warn", "delete_warn", "timeout", "kick", "ban", "delete_timeout"}
    rules = config.get("rules", {})
    if not isinstance(rules, dict) or len(rules) > 30:
        raise HTTPException(400, "Invalid moderation rules")
    for name, rule in rules.items():
        if not isinstance(name, str) or not isinstance(rule, dict):
            raise HTTPException(400, "Invalid moderation rule")
        if rule.get("mode", "off") not in allowed_modes or rule.get("action", "warn") not in allowed_actions:
            raise HTTPException(400, "Invalid rule mode or action")
        if "duration" in rule and (not isinstance(rule["duration"], int) or not 0 <= rule["duration"] <= 2419200):
            raise HTTPException(400, "Invalid rule duration")
    config["updated_at"] = int(time.time())
    config["updated_by"] = session["user"]["id"]
    await db["kv_store"].update_one(
        {"_id": "moderation_center"},
        {"$set": {f"data.{guild_id}": config}},
        upsert=True,
    )
    return {"ok": True, "config": config}


@app.get("/api/guilds/{guild_id}/moderation-center/cases")
async def get_moderation_center_cases(request: Request, guild_id: str, member_id: str = "", rule: str = "", limit: int = 50):
    await require_guild_access(request, guild_id)
    doc = await db["kv_store"].find_one({"_id": "moderation_cases"})
    rows = ((doc or {}).get("data", {}) or {}).get(str(guild_id), [])
    limit = max(1, min(int(limit), 200))
    if member_id:
        rows = [row for row in rows if str(row.get("target_id")) == member_id]
    if rule:
        rows = [row for row in rows if str(row.get("rule")) == rule]
    rows = sorted(rows, key=lambda row: int(row.get("created_at", 0)), reverse=True)[:limit]
    return {"cases": rows}


@app.get("/api/guilds/{guild_id}/connection")
async def guild_connection_status(request: Request, guild_id: str):
    _, guild = await require_guild_access(request, guild_id)
    now = time.time()
    bot_doc = await db["dashboard_meta"].find_one({"_id": "bot_guilds"})
    resource_doc = await db["dashboard_resources"].find_one({"_id": str(guild_id)})
    config_doc = await db["dashboard_configs"].find_one({"_id": str(guild_id)})
    linked_doc = await db["dashboard_links"].find_one({"_id": str(guild_id)})
    bot_updated = float((bot_doc or {}).get("updated_at", 0) or 0)
    resource_updated = float((resource_doc or {}).get("updated_at", 0) or 0)
    cached_ids = {str(value) for value in (bot_doc or {}).get("guild_ids", [])}
    if not cached_ids:
        cached_ids = {str(row.get("id")) for row in (bot_doc or {}).get("guilds", []) if isinstance(row, dict) and row.get("id")}
    return {
        "bot_present": bool(guild.get("bot_present")),
        "bot_seen_in_live_sync": str(guild_id) in cached_ids,
        "shared_database_detected": bool(bot_doc or resource_doc),
        "bot_sync_age_seconds": max(0, int(now - bot_updated)) if bot_updated else None,
        "resources_fresh": bool(resource_doc and 0 <= now - resource_updated <= 180),
        "resources_sync_age_seconds": max(0, int(now - resource_updated)) if resource_updated else None,
        "server_linked": bool(linked_doc),
        "config_saved": bool(config_doc),
        "config_updated_at": int(config_doc.get("updated_at", 0) or 0) if config_doc else None,
    }


@app.get("/api/guilds/{guild_id}/config")
async def get_config(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    doc = await db["dashboard_configs"].find_one({"_id": guild_id})
    return {"config": merge_defaults(doc.get("config", {}) if doc else {}), "managed_sections": doc.get("managed_sections", []) if doc else []}

@app.put("/api/guilds/{guild_id}/config")
async def put_config(request: Request, guild_id: str, payload: ConfigPayload):
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Origin check failed")
    session, guild = await require_guild_access(request, guild_id)
    config = validate_config(payload.config)
    managed_sections = [s for s in payload.managed_sections if s in DEFAULT_CONFIG]
    await db["dashboard_configs"].update_one({"_id": guild_id}, {"$set": {"config": config, "managed_sections": managed_sections, "updated_at": int(time.time()), "updated_by": session["user"]["id"]}}, upsert=True)
    return {"ok": True, "config": config}

def normalize_safety_word(value: str) -> str:
    value = str(value or "").lower()
    franco_mode = bool(re.search(r"[a-z]", value))
    for latin, arabic in (("sh", "ش"), ("ch", "تش"), ("kh", "خ"), ("gh", "غ"), ("th", "ث"), ("dh", "ذ"), ("7'", "خ"), ("3'", "غ")):
        value = value.replace(latin, arabic)
    mapping = {
        "2": "ء", "3": "ع", "4": "غ", "5": "خ", "6": "ط", "7": "ح", "8": "ق", "9": "ص",
        "a": "ا", "b": "ب", "t": "ت", "g": "ج", "d": "د", "r": "ر", "z": "ز", "s": "س",
        "f": "ف", "q": "ق", "k": "ك", "l": "ل", "m": "م", "n": "ن", "h": "ه", "w": "و",
        "y": "ي", "i": "ي", "o": "و", "u": "و", "e": "ي", "c": "ك", "j": "ج", "p": "ب", "v": "ف", "x": "كس",
        "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي",
    }
    value = unicodedata.normalize("NFKD", value).translate(str.maketrans(mapping)).replace("ـ", "")
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^a-z\u0600-\u06ff0-9]", "", value)
    if franco_mode and value.endswith("ا"):
        value = value[:-1] + "ه"
    return value


# Server templates are previewed server-side, backed up before writes, and reversible.
SERVER_TEMPLATE_CATALOG = {
    "gaming": {
        "name": "سيرفر ألعاب",
        "description": "تفاعل أسرع ورسائل بطابع الألعاب وحماية من السبام والمنشن الجماعي.",
        "welcome_message": "🎮 أهلًا {user} في {server}! جهّز لعبتك وشاركنا مغامرتك.",
        "levels": {"enabled": True, "xp_min": 18, "xp_max": 28, "cooldown_seconds": 45, "announce_level_up": True},
        "moderation": {"anti_spam": True, "anti_link": False, "anti_mention_spam": True},
    },
    "community": {
        "name": "سيرفر مجتمعي",
        "description": "إعداد متوازن يشجع المشاركة ويحافظ على نقاش مريح.",
        "welcome_message": "🌌 نورت مجتمعنا يا {user}! سعيدين بوجودك في {server}.",
        "levels": {"enabled": True, "xp_min": 15, "xp_max": 25, "cooldown_seconds": 60, "announce_level_up": True},
        "moderation": {"anti_spam": True, "anti_link": False, "anti_mention_spam": True},
    },
    "educational": {
        "name": "سيرفر تعليمي",
        "description": "تقدم أهدأ للمستويات ورسائل تشجع على السؤال والتعلم.",
        "welcome_message": "📚 أهلًا {user} في {server}! اسأل وتعلّم وشاركنا استفادتك.",
        "levels": {"enabled": True, "xp_min": 10, "xp_max": 18, "cooldown_seconds": 90, "announce_level_up": True},
        "moderation": {"anti_spam": True, "anti_link": False, "anti_mention_spam": True},
    },
}
TEMPLATE_SECTIONS = {"welcome", "roles", "levels", "moderation"}


async def _template_current_snapshot(guild_id: str, sections: list[str]):
    config_doc = await db["dashboard_configs"].find_one({"_id": str(guild_id)}) or {}
    config = config_doc.get("config", {}) if isinstance(config_doc.get("config", {}), dict) else {}
    snapshot = {"config_sections": {}, "managed_sections": list(config_doc.get("managed_sections", []))}
    for section in sections:
        if section in {"welcome", "roles", "moderation"}:
            snapshot["config_sections"][section] = {
                "exists": section in config,
                "value": copy.deepcopy(config.get(section)),
            }
    if "levels" in sections:
        doc = await db["kv_store"].find_one({"_id": "community_level_settings"}) or {}
        data = doc.get("data", {}) if isinstance(doc.get("data", {}), dict) else {}
        snapshot["levels"] = {"exists": str(guild_id) in data, "value": copy.deepcopy(data.get(str(guild_id)))}
    if "moderation" in sections:
        doc = await db["kv_store"].find_one({"_id": "community_modlog"}) or {}
        data = doc.get("data", {}) if isinstance(doc.get("data", {}), dict) else {}
        snapshot["community_modlog"] = {"exists": str(guild_id) in data, "value": copy.deepcopy(data.get(str(guild_id)))}
    return snapshot


def _template_build_after(template_id: str, sections: list[str], current: dict, mappings: dict):
    spec = SERVER_TEMPLATE_CATALOG[template_id]
    after = {}
    current_sections = current.get("config_sections", {})
    if "welcome" in sections:
        old = current_sections.get("welcome", {}).get("value") or {}
        channel_id = str(mappings.get("welcome_channel_id") or old.get("channel_id") or "")
        after["welcome"] = {
            "enabled": bool(channel_id),
            "channel_id": channel_id,
            "message": spec["welcome_message"],
        }
    if "roles" in sections:
        old = current_sections.get("roles", {}).get("value") or {}
        choice = str(mappings.get("autorole_id", "keep") or "keep")
        role_id = "" if choice == "none" else (str(old.get("autorole_id", "")) if choice == "keep" else choice)
        after["roles"] = {"autorole_id": role_id}
    if "levels" in sections:
        after["levels"] = copy.deepcopy(spec["levels"])
    if "moderation" in sections:
        old = current_sections.get("moderation", {}).get("value") or {}
        old_modlog = current.get("community_modlog", {}).get("value") or {}
        old_log = str(old.get("log_channel_id", "") or old_modlog.get("channel_id", "") or "")
        channel_id = str(mappings.get("log_channel_id") or old_log)
        after["moderation"] = {
            "log_channel_id": channel_id,
            **copy.deepcopy(spec["moderation"]),
        }
        after["community_modlog"] = {"channel_id": int(channel_id)} if channel_id.isdigit() else None
    return after


@app.get("/api/guilds/{guild_id}/templates")
async def list_server_templates(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    cursor = db["dashboard_template_backups"].find({"guild_id": str(guild_id)}).sort("created_at", -1).limit(10)
    backups = []
    async for item in cursor:
        backups.append({
            "id": str(item.get("_id", "")),
            "template_id": item.get("template_id", ""),
            "created_at": int(item.get("created_at", 0)),
            "sections": item.get("sections", []),
            "restored": bool(item.get("restored", False)),
        })
    return {"templates": SERVER_TEMPLATE_CATALOG, "backups": backups}


@app.post("/api/guilds/{guild_id}/templates/preview")
async def preview_server_template(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    await db["dashboard_template_previews"].delete_many({"expires_at": {"$lte": int(time.time())}})
    payload = await request.json()
    template_id = str(payload.get("template_id", ""))
    sections = payload.get("sections", [])
    mappings = payload.get("mappings", {})
    if template_id not in SERVER_TEMPLATE_CATALOG:
        raise HTTPException(422, "القالب المحدد غير معروف.")
    if not isinstance(sections, list) or not sections or any(not isinstance(x, str) or x not in TEMPLATE_SECTIONS for x in sections):
        raise HTTPException(422, "اختار جزءًا واحدًا على الأقل من القالب.")
    sections = list(dict.fromkeys(sections))
    if not isinstance(mappings, dict):
        raise HTTPException(422, "إعدادات ربط الرتب والقنوات غير صحيحة.")

    resources = await db["dashboard_resources"].find_one({"_id": str(guild_id)}) or {}
    role_ids = {str(x.get("id")) for x in resources.get("roles", []) if isinstance(x, dict) and x.get("id")}
    channel_types = {str(x.get("id")): int(x.get("type", -1)) for x in resources.get("channels", []) if isinstance(x, dict) and x.get("id")}
    role_choice = str(mappings.get("autorole_id", "keep") or "keep")
    if "roles" in sections and role_choice not in {"keep", "none"} and role_choice not in role_ids:
        raise HTTPException(422, "الرتبة المختارة غير موجودة في السيرفر. حدّث قائمة الرتب.")
    for field in ("welcome_channel_id", "log_channel_id"):
        value = str(mappings.get(field, "") or "")
        if value and (value not in channel_types or channel_types[value] not in (0, 5)):
            raise HTTPException(422, "القناة المختارة غير موجودة أو ليست قناة نصية. حدّث قائمة القنوات.")

    before = await _template_current_snapshot(guild_id, sections)
    after = _template_build_after(template_id, sections, before, mappings)
    preview_id = secrets.token_urlsafe(24)
    await db["dashboard_template_previews"].insert_one({
        "_id": preview_id, "guild_id": str(guild_id),
        "created_by": str((await get_session(request))["user"]["id"]),
        "template_id": template_id, "sections": sections, "mappings": mappings,
        "before": before, "after": after, "expires_at": int(time.time()) + 900,
    })
    return {
        "preview_id": preview_id, "template_id": template_id,
        "template_name": SERVER_TEMPLATE_CATALOG[template_id]["name"],
        "sections": sections, "before": before, "after": after,
        "expires_in": 900,
    }


@app.post("/api/guilds/{guild_id}/templates/apply")
async def apply_server_template(request: Request, guild_id: str):
    session, _ = await require_guild_access(request, guild_id)
    payload = await request.json()
    preview_id = str(payload.get("preview_id", ""))
    preview = await db["dashboard_template_previews"].find_one({
        "_id": preview_id, "guild_id": str(guild_id),
        "created_by": str(session["user"]["id"]), "expires_at": {"$gt": int(time.time())},
    })
    if not preview:
        raise HTTPException(410, "المعاينة انتهت أو لم تعد صالحة. اعمل معاينة جديدة.")
    claimed = await db["dashboard_template_previews"].update_one(
        {"_id": preview_id, "guild_id": str(guild_id), "created_by": str(session["user"]["id"]),
         "expires_at": {"$gt": int(time.time())}, "used_at": {"$exists": False}},
        {"$set": {"used_at": int(time.time())}},
    )
    if claimed.matched_count != 1:
        raise HTTPException(409, "المعاينة تم استخدامها بالفعل. اعمل معاينة جديدة.")
    sections = preview["sections"]
    current = await _template_current_snapshot(guild_id, sections)
    if current != preview["before"]:
        await db["dashboard_template_previews"].delete_one({"_id": preview_id})
        raise HTTPException(409, "الإعدادات اتغيرت بعد المعاينة. اعمل معاينة جديدة قبل التطبيق.")

    backup_id = secrets.token_urlsafe(18)
    backup = {
        "_id": backup_id, "guild_id": str(guild_id),
        "created_by": str(session["user"]["id"]),
        "template_id": preview["template_id"], "sections": sections,
        "snapshot": current, "created_at": int(time.time()), "restored": False,
    }
    # Persist the rollback point before touching any live configuration.
    await db["dashboard_template_backups"].insert_one(backup)
    try:
        config_doc = await db["dashboard_configs"].find_one({"_id": str(guild_id)}) or {}
        config = copy.deepcopy(config_doc.get("config", {}))
        managed = list(config_doc.get("managed_sections", []))
        for section in ("welcome", "roles", "moderation"):
            if section in sections:
                config[section] = copy.deepcopy(preview["after"][section])
                if section not in managed:
                    managed.append(section)
        if any(section in sections for section in ("welcome", "roles", "moderation")):
            clean_config = validate_config(config)
            await db["dashboard_configs"].update_one(
                {"_id": str(guild_id)},
                {"$set": {"config": clean_config, "managed_sections": managed,
                          "updated_at": int(time.time()), "updated_by": str(session["user"]["id"])}},
                upsert=True,
            )
        if "levels" in sections:
            doc = await db["kv_store"].find_one({"_id": "community_level_settings"}) or {}
            data = copy.deepcopy(doc.get("data", {}))
            data[str(guild_id)] = copy.deepcopy(preview["after"]["levels"])
            await db["kv_store"].update_one({"_id": "community_level_settings"}, {"$set": {"data": data}}, upsert=True)
        if "moderation" in sections:
            doc = await db["kv_store"].find_one({"_id": "community_modlog"}) or {}
            data = copy.deepcopy(doc.get("data", {}))
            channel = preview["after"].get("community_modlog")
            if channel:
                data[str(guild_id)] = channel
            else:
                data.pop(str(guild_id), None)
            await db["kv_store"].update_one({"_id": "community_modlog"}, {"$set": {"data": data}}, upsert=True)
    except Exception as exc:
        # Best-effort immediate recovery if a multi-document write fails.
        await _restore_template_backup(backup)
        await db["dashboard_template_backups"].update_one({"_id": backup_id}, {"$set": {"restored": True, "restore_reason": "apply_failed"}})
        raise HTTPException(500, "تعذر تطبيق القالب. حاول مرة أخرى؛ تم استرجاع الإعدادات السابقة إن أمكن.") from exc
    applied_snapshot = await _template_current_snapshot(guild_id, sections)
    await db["dashboard_template_backups"].update_one(
        {"_id": backup_id}, {"$set": {"applied_snapshot": applied_snapshot}},
    )
    await db["dashboard_template_previews"].delete_one({"_id": preview_id})
    return {"ok": True, "backup_id": backup_id, "template_id": preview["template_id"],
            "message": "تم تطبيق القالب وحفظ نسخة احتياطية. يمكنك التراجع في أي وقت."}


async def _restore_template_backup(backup: dict):
    guild_id = str(backup["guild_id"])
    sections = backup.get("sections", [])
    snapshot = backup.get("snapshot", {})
    config_doc = await db["dashboard_configs"].find_one({"_id": guild_id}) or {}
    config = copy.deepcopy(config_doc.get("config", {}))
    managed = set(config_doc.get("managed_sections", []))
    previous_managed = set(snapshot.get("managed_sections", []))
    for section in ("welcome", "roles", "moderation"):
        if section not in sections:
            continue
        saved = snapshot.get("config_sections", {}).get(section, {})
        if saved.get("exists"):
            config[section] = copy.deepcopy(saved.get("value"))
        else:
            config.pop(section, None)
        if section in previous_managed:
            managed.add(section)
        else:
            managed.discard(section)
    if any(section in sections for section in ("welcome", "roles", "moderation")):
        await db["dashboard_configs"].update_one(
            {"_id": guild_id},
            {"$set": {"config": validate_config(config), "managed_sections": sorted(managed),
                      "updated_at": int(time.time())}},
            upsert=True,
        )
    for section, key in (("levels", "community_level_settings"), ("moderation", "community_modlog")):
        if section not in sections:
            continue
        saved = snapshot.get(section) if section == "levels" else snapshot.get("community_modlog")
        doc = await db["kv_store"].find_one({"_id": key}) or {}
        data = copy.deepcopy(doc.get("data", {}))
        if saved and saved.get("exists"):
            data[guild_id] = copy.deepcopy(saved.get("value"))
        else:
            data.pop(guild_id, None)
        await db["kv_store"].update_one({"_id": key}, {"$set": {"data": data}}, upsert=True)


@app.post("/api/guilds/{guild_id}/templates/rollback")
async def rollback_server_template(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    payload = await request.json()
    backup_id = str(payload.get("backup_id", ""))
    backup = await db["dashboard_template_backups"].find_one({
        "_id": backup_id, "guild_id": str(guild_id), "restored": {"$ne": True},
    })
    if not backup:
        raise HTTPException(404, "نسخة الاستعادة غير موجودة أو تم استخدامها بالفعل.")
    claimed = await db["dashboard_template_backups"].update_one(
        {"_id": backup_id, "guild_id": str(guild_id), "restored": {"$ne": True}, "restoring": {"$ne": True}},
        {"$set": {"restoring": True}},
    )
    if claimed.matched_count != 1:
        raise HTTPException(409, "نسخة الاستعادة قيد التنفيذ أو تم استخدامها بالفعل.")
    backup = await db["dashboard_template_backups"].find_one({"_id": backup_id, "guild_id": str(guild_id)})
    try:
        applied_snapshot = backup.get("applied_snapshot")
        if applied_snapshot is not None:
            current = await _template_current_snapshot(guild_id, backup.get("sections", []))
            if current != applied_snapshot:
                raise HTTPException(409, "الإعدادات اتغيرت بعد تطبيق القالب. لم نكتب فوق التعديلات الأحدث.")
        await _restore_template_backup(backup)
    except Exception:
        await db["dashboard_template_backups"].update_one({"_id": backup_id}, {"$unset": {"restoring": ""}})
        raise
    await db["dashboard_template_backups"].update_one(
        {"_id": backup_id}, {"$set": {"restored": True, "restored_at": int(time.time()),
                                      "restored_by": str((await get_session(request))["user"]["id"])},
                              "$unset": {"restoring": ""}},
    )
    return {"ok": True, "message": "تمت استعادة الإعدادات السابقة بنجاح."}




@app.get("/api/guilds/{guild_id}/ticket-faq")
async def get_ticket_faq(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    doc = await db["kv_store"].find_one({"_id": f"ticket_faq:{guild_id}"})
    return {"entries": doc.get("data", []) if doc else []}


@app.put("/api/guilds/{guild_id}/ticket-faq")
async def put_ticket_faq(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    payload = await request.json()
    entries = payload.get("entries", [])
    if not isinstance(entries, list) or len(entries) > 100:
        raise HTTPException(422, "Provide at most 100 FAQ entries")
    cleaned = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question", "")).strip()[:250]
        answer = str(item.get("answer", "")).strip()[:1500]
        if len(question) >= 4 and len(answer) >= 3:
            cleaned.append({"question": question, "answer": answer})
    faq_key = f"ticket_faq:{guild_id}"
    await db["kv_store"].update_one({"_id": faq_key}, {"$set": {"data": cleaned}}, upsert=True)
    return {"ok": True, "entries": cleaned}


@app.get("/api/guilds/{guild_id}/tickets/transcripts")
async def list_ticket_transcripts(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    doc = await db["kv_store"].find_one({"_id": f"ticket_transcripts:{guild_id}"})
    records = doc.get("data", []) if doc else []
    return {"transcripts": [{
        "channel_id": str(record.get("channel_id", "")),
        "channel_name": str(record.get("channel_name", "ticket")),
        "opener_id": str(record.get("opener_id", "")),
        "closed_by": str(record.get("closed_by", "")),
        "closed_at": record.get("closed_at", ""),
        "message_count": len(record.get("messages", [])),
    } for record in reversed(records[-100:])]}


@app.get("/api/guilds/{guild_id}/tickets/transcripts/{ticket_id}")
async def get_ticket_transcript(request: Request, guild_id: str, ticket_id: str):
    await require_guild_access(request, guild_id)
    doc = await db["kv_store"].find_one({"_id": f"ticket_transcripts:{guild_id}"})
    records = doc.get("data", []) if doc else []
    record = next((item for item in records if str(item.get("channel_id")) == ticket_id), None)
    if not record:
        raise HTTPException(404, "Ticket transcript not found")
    return {"transcript": record}


@app.get("/api/guilds/{guild_id}/community")
async def get_community_data(request: Request, guild_id: str):
    await require_guild_access(request, guild_id)
    async def kv(key):
        doc = await db["kv_store"].find_one({"_id": key})
        return doc.get("data", {}) if doc else {}
    levels_doc = await db["kv_store"].find_one({"_id": f"community_levels:{guild_id}"})
    levels = levels_doc.get("data", {}) if levels_doc else {}
    top = sorted(levels.items(), key=lambda item: (int(item[1].get("level", 0)), int(item[1].get("xp", 0))), reverse=True)[:10]
    modlog = (await kv("community_modlog")).get(guild_id, {})
    safety = (await kv("server_safety_config")).get(guild_id, {})
    starboard = (await kv("community_starboard")).get(guild_id, {})
    public_board = (await kv("community_public_leaderboards")).get(guild_id, {})
    audit_doc = await db["kv_store"].find_one({"_id": f"community_audit_logs:{guild_id}"})
    audit = audit_doc.get("data", []) if audit_doc else []
    activity_doc = await db["kv_store"].find_one({"_id": f"community_channel_activity:{guild_id}"})
    activity = activity_doc.get("data", {}) if activity_doc else {}
    now = int(time.time())
    active_channels = sum(1 for item in activity.values() if int(item.get("last_seen", 0)) >= now - 7 * 86400)
    tracked_messages = sum(int(item.get("count", 0)) for item in activity.values())
    recommendations = []
    score = 0
    if modlog.get("channel_id"):
        score += 20
    else:
        recommendations.append("حدد قناة سجل الإدارة لمتابعة الأحداث المهمة.")
    if safety.get("enabled"):
        score += 20
    else:
        recommendations.append("فعّل فلتر الكلمات العربي/الفرانكو وأضف كلمات سيرفرك.")
    if safety.get("raid", {}).get("enabled"):
        score += 20
    else:
        recommendations.append("فعّل Anti-raid لو سيرفرك معرض لموجات دخول.")
    if starboard.get("channel_id"):
        score += 15
    else:
        recommendations.append("حدد قناة Starboard لتجميع الرسائل المميزة.")
    if active_channels:
        score += 25
    else:
        recommendations.append("شجّع الأعضاء على التفاعل؛ لسه مفيش قناة نشطة متسجلة.")
    return {
        "levels": [{"user_id": uid, "level": data.get("level", 0), "xp": data.get("xp", 0)} for uid, data in top],
        "level_members": len(levels),
        "audit_logs": list(reversed(audit[-50:])),
        "health": {"score": score, "active_channels_7d": active_channels, "tracked_messages": tracked_messages, "recommendations": recommendations},
        "config": {
            "modlog_channel_id": str(modlog.get("channel_id", "")),
            "automod_enabled": bool(safety.get("enabled", False)),
            "automod_words": safety.get("words", []),
            "raid_enabled": bool(safety.get("raid", {}).get("enabled", False)),
            "raid_threshold": int(safety.get("raid", {}).get("threshold", 8)),
            "starboard_channel_id": str(starboard.get("channel_id", "")),
            "starboard_threshold": int(starboard.get("threshold", 3)),
            "public_leaderboard_enabled": bool(public_board.get("enabled", False)),
        },
    }


@app.put("/api/guilds/{guild_id}/community")
async def put_community_data(request: Request, guild_id: str):
    session, guild = await require_guild_access(request, guild_id)
    payload = await request.json()
    def channel_value(value):
        if value in (None, "", "null"):
            return None
        if not str(value).isdigit():
            raise HTTPException(422, "Channel ID must be numeric")
        return int(value)
    modlog_channel = channel_value(payload.get("modlog_channel_id"))
    starboard_channel = channel_value(payload.get("starboard_channel_id"))
    raid_threshold = max(6, min(int(payload.get("raid_threshold", 8)), 30))
    star_threshold = max(1, min(int(payload.get("starboard_threshold", 3)), 25))
    raw_words = payload.get("automod_words", [])
    if not isinstance(raw_words, list) or len(raw_words) > 100:
        raise HTTPException(422, "Provide at most 100 filter terms")
    words = []
    for item in raw_words:
        normalized = normalize_safety_word(str(item)[:80])
        if len(normalized) >= 2 and normalized not in words:
            words.append(normalized)
    async def read_kv(key):
        doc = await db["kv_store"].find_one({"_id": key})
        return doc.get("data", {}) if doc else {}
    async def write_kv(key, data):
        await db["kv_store"].update_one({"_id": key}, {"$set": {"data": data}}, upsert=True)
    modlog = await read_kv("community_modlog")
    if modlog_channel:
        modlog[guild_id] = {"channel_id": modlog_channel}
    else:
        modlog.pop(guild_id, None)
    await write_kv("community_modlog", modlog)
    safety = await read_kv("server_safety_config")
    old_safety = safety.get(guild_id, {})
    safety[guild_id] = {
        "enabled": bool(payload.get("automod_enabled", False)),
        "words": words,
        "raid": {"enabled": bool(payload.get("raid_enabled", False)), "threshold": raid_threshold},
    }
    await write_kv("server_safety_config", safety)
    starboard = await read_kv("community_starboard")
    previous = starboard.get(guild_id, {})
    if starboard_channel:
        starboard[guild_id] = {"channel_id": starboard_channel, "threshold": star_threshold, "posted": previous.get("posted", {})}
    else:
        starboard.pop(guild_id, None)
    await write_kv("community_starboard", starboard)
    public_boards = await read_kv("community_public_leaderboards")
    if bool(payload.get("public_leaderboard_enabled", False)):
        public_boards[guild_id] = {"enabled": True, "updated_at": int(time.time()), "updated_by": str(session["user"]["id"])}
    else:
        public_boards.pop(guild_id, None)
    await write_kv("community_public_leaderboards", public_boards)
    return {"ok": True, "automod_words": words}


@app.get("/api/public/servers/{guild_id}")
async def public_server_leaderboard(guild_id: str):
    if not guild_id.isdigit():
        raise HTTPException(404, "Server not found")
    boards_doc = await db["kv_store"].find_one({"_id": "community_public_leaderboards"})
    boards = boards_doc.get("data", {}) if boards_doc else {}
    if not boards.get(guild_id, {}).get("enabled"):
        raise HTTPException(404, "This server has not published its leaderboard")
    levels_doc = await db["kv_store"].find_one({"_id": f"community_levels:{guild_id}"})
    levels = levels_doc.get("data", {}) if levels_doc else {}
    top = sorted(levels.items(), key=lambda item: (int(item[1].get("level", 0)), int(item[1].get("xp", 0))), reverse=True)[:25]
    meta_doc = await db["dashboard_meta"].find_one({"_id": "bot_guilds"})
    guild_meta = next((item for item in (meta_doc.get("guilds", []) if meta_doc else []) if str(item.get("id")) == guild_id), {})
    return {
        "server": {"id": guild_id, "name": guild_meta.get("name", "Discord Server"), "member_count": int(guild_meta.get("member_count", 0) or 0)},
        "leaderboard": [{"user_id": uid, "level": data.get("level", 0), "xp": data.get("xp", 0)} for uid, data in top],
        "updated_at": boards.get(guild_id, {}).get("updated_at"),
    }


@app.get("/api/public/stats")
async def public_stats():
    doc = await db["dashboard_meta"].find_one({"_id": "bot_guilds"})
    guilds = doc.get("guilds", []) if doc else []
    return {
        "guild_count": len(guilds),
        "member_count": sum(int(guild.get("member_count", 0) or 0) for guild in guilds),
        "updated_at": doc.get("updated_at") if doc else None,
    }


@app.get("/api/health")
async def health():
    await db.command("ping")
    return {"ok": True}

async def require_admin(request: Request):
    session = await get_session(request)
    if not session:
        raise HTTPException(401, "Please sign in with Discord")
    user_id = str(session.get("user", {}).get("id", ""))
    if not ADMIN_DISCORD_IDS:
        raise HTTPException(503, "Admin access is not configured")
    if user_id not in ADMIN_DISCORD_IDS:
        raise HTTPException(403, "Admin access denied")
    return session

@app.post("/api/admin/action")
async def admin_action(request: Request, payload: dict[str, Any]):
    origin = request.headers.get("origin")
    if origin and urlparse(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Origin check failed")
    session = await require_admin(request)
    action = payload.get("action")
    target_id = str(payload.get("id", "")).strip()
    if not target_id.isdigit() or not (17 <= len(target_id) <= 20):
        raise HTTPException(400, "Enter a valid Discord ID")
    now = int(time.time())
    if action == "leave_server":
        if not BOT_TOKEN:
            raise HTTPException(503, "Bot token is not configured on the dashboard host")
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.delete(
                f"https://discord.com/api/v10/users/@me/guilds/{target_id}",
                headers={"Authorization": f"Bot {BOT_TOKEN}"},
            )
        if response.status_code not in (204, 404):
            raise HTTPException(502, "Discord could not remove the bot from this server")
        await db["dashboard_links"].delete_one({"_id": target_id})
    elif action == "grant_galaxies":
        if str(session["user"]["id"]) != "1387471174602326077":
            raise HTTPException(403, "Only the Cosmic Galaxy owner can grant global currency")
        try:
            amount = int(payload.get("amount", 0))
        except (TypeError, ValueError):
            raise HTTPException(400, "Amount must be a whole number")
        if not 1 <= amount <= 1000000000:
            raise HTTPException(400, "Amount must be between 1 and 1,000,000,000")
        doc = await db["kv_store"].find_one({"_id": "galaxies"})
        data = doc.get("data", {}) if doc and isinstance(doc.get("data"), dict) else {}
        current = int(data.get(target_id, 0) or 0)
        data[target_id] = current + amount
        await db["kv_store"].update_one({"_id": "galaxies"}, {"$set": {"data": data}}, upsert=True)
    elif action in ("ban_user", "unban_user"):
        doc = await db["kv_store"].find_one({"_id": "blacklist"})
        data = doc.get("data", {}) if doc and isinstance(doc.get("data"), dict) else {}
        if action == "ban_user":
            reason = str(payload.get("reason", "Admin action")).strip()[:300] or "Admin action"
            data[target_id] = reason
        else:
            data.pop(target_id, None)
        await db["kv_store"].update_one({"_id": "blacklist"}, {"$set": {"data": data}}, upsert=True)
    elif action in ("grant_user_premium", "grant_server_premium"):
        try:
            days = int(payload.get("days", 30))
        except (TypeError, ValueError):
            raise HTTPException(400, "Days must be a number")
        if not 1 <= days <= 3650:
            raise HTTPException(400, "Days must be between 1 and 3650")
        key = "premium_users" if action == "grant_user_premium" else "premium_servers"
        doc = await db["kv_store"].find_one({"_id": key})
        data = doc.get("data", {}) if doc and isinstance(doc.get("data"), dict) else {}
        existing = data.get(target_id, {}) if isinstance(data.get(target_id), dict) else {}
        expires = max(int(existing.get("expires", 0)), now) + days * 86400
        if key == "premium_users":
            data[target_id] = {
                "expires": expires, "is_gift": False, "was_premium_ever": True,
                "first_subscribed": existing.get("first_subscribed", now),
                "embed_color": existing.get("embed_color"), "custom_title": existing.get("custom_title")
            }
        else:
            data[target_id] = {"expires": expires, "prefix": existing.get("prefix")}
        await db["kv_store"].update_one({"_id": key}, {"$set": {"data": data}}, upsert=True)
    elif action in ("revoke_user_premium", "revoke_server_premium"):
        key = "premium_users" if action == "revoke_user_premium" else "premium_servers"
        doc = await db["kv_store"].find_one({"_id": key})
        data = doc.get("data", {}) if doc and isinstance(doc.get("data"), dict) else {}
        if target_id in data and isinstance(data[target_id], dict):
            data[target_id]["expires"] = 0
        await db["kv_store"].update_one({"_id": key}, {"$set": {"data": data}}, upsert=True)
    else:
        raise HTTPException(400, "Unknown admin action")
    await db["admin_audit"].insert_one({
        "admin_id": str(session["user"]["id"]), "action": action,
        "target_id": target_id, "created_at": now
    })
    return {"ok": True, "action": action, "target_id": target_id}

@app.get("/api/admin/user/{user_id}")
async def admin_user_detail(request: Request, user_id: str):
    await require_admin(request)
    if not user_id.isdigit() or not (17 <= len(user_id) <= 20):
        raise HTTPException(400, "Invalid Discord user ID")
    async def read(key):
        doc = await db["kv_store"].find_one({"_id": key})
        value = doc.get("data", {}) if doc and isinstance(doc.get("data"), dict) else {}
        return value
    known, galaxies, premium_users, blacklist, stardust, bank_accounts, bank_investments, guild_doc = await asyncio.gather(
        read("known_users"), read("galaxies"), read("premium_users"), read("blacklist"), read("stardust"),
        read("bank_accounts"), read("bank_investments"),
        db["dashboard_meta"].find_one({"_id": "bot_guilds"})
    )
    account = bank_accounts.get(user_id, {}) if isinstance(bank_accounts.get(user_id), dict) else {}
    user_investments = bank_investments.get(user_id, []) if isinstance(bank_investments.get(user_id), list) else []
    bank_summary = {
        "opened": bool(account),
        "bank_id": str(account.get("bank_id", ""))[:40],
        "balance": int(account.get("balance", 0) or 0),
        "card_frozen": bool(account.get("card_frozen", False)),
        "investment_count": len(user_investments),
        "invested_amount": sum(max(0, int(item.get("principal", 0) or 0)) for item in user_investments if isinstance(item, dict) and not item.get("claimed")),
    }
    premium = premium_users.get(user_id, {}) if isinstance(premium_users.get(user_id), dict) else {}
    now = int(time.time()); expires = int(premium.get("expires", 0) or 0)
    active = expires > now
    user_stardust = []
    for gid, balances in stardust.items():
        if isinstance(balances, dict) and user_id in balances:
            user_stardust.append({"guild_id": str(gid), "amount": int(balances.get(user_id, 0) or 0)})
    guilds = (guild_doc or {}).get("guilds", [])
    return {
        "id": user_id,
        "name": str((known.get(user_id) or {}).get("name", "غير معروف"))[:100],
        "last_seen": int((known.get(user_id) or {}).get("last_seen", 0) or 0),
        "galaxies": int(galaxies.get(user_id, 0) or 0),
        "banned": user_id in blacklist,
        "ban_reason": str(blacklist.get(user_id, ""))[:300],
        "premium": {"active": active, "expires": expires, "first_subscribed": int(premium.get("first_subscribed", 0) or 0), "is_gift": bool(premium.get("is_gift", False)), "days_remaining": max(0, (expires-now+86399)//86400) if active else 0},
        "stardust": user_stardust,
        "bank": bank_summary,
        "bot_guilds": [{"id": str(g.get("id","")), "name": str(g.get("name","Server"))[:100], "icon": g.get("icon"), "member_count": int(g.get("member_count",0) or 0), "approximate_presence_count": g.get("approximate_presence_count")} for g in guilds if isinstance(g, dict)],
        "membership_note": "قائمة السيرفرات هنا هي السيرفرات التي يوجد بها البوت؛ لا يمكن تأكيد عضوية هذا العضو في كل سيرفر من دون فحص Discord لكل سيرفر."
    }


@app.get("/api/admin/overview")
async def admin_overview(request: Request):
    session = await require_admin(request)
    await db.command("ping")
    known_doc, blacklist_doc, premium_users_doc, premium_servers_doc, galaxies_doc = await asyncio.gather(
        db["kv_store"].find_one({"_id": "known_users"}),
        db["kv_store"].find_one({"_id": "blacklist"}),
        db["kv_store"].find_one({"_id": "premium_users"}),
        db["kv_store"].find_one({"_id": "premium_servers"}),
        db["kv_store"].find_one({"_id": "galaxies"}),
    )
    known = known_doc.get("data", {}) if known_doc and isinstance(known_doc.get("data"), dict) else {}
    blacklist = blacklist_doc.get("data", {}) if blacklist_doc and isinstance(blacklist_doc.get("data"), dict) else {}
    premium_users = premium_users_doc.get("data", {}) if premium_users_doc and isinstance(premium_users_doc.get("data"), dict) else {}
    premium_servers = premium_servers_doc.get("data", {}) if premium_servers_doc and isinstance(premium_servers_doc.get("data"), dict) else {}
    galaxies = galaxies_doc.get("data", {}) if galaxies_doc and isinstance(galaxies_doc.get("data"), dict) else {}
    # Global economy overview is owner/admin-only and aggregates balances without
    # exposing individual account details in the overview response.
    total_galaxies = sum(max(0, int(value or 0)) for value in galaxies.values() if isinstance(value, (int, float, str)) and str(value).lstrip("-").isdigit())
    funded_users = sum(1 for value in galaxies.values() if isinstance(value, (int, float, str)) and str(value).lstrip("-").isdigit() and int(value or 0) > 0)
    links = await db["dashboard_links"].find({}, {"_id": 1}).to_list(length=1000)
    recent_users = sorted(
        [{"id": str(uid), "name": str(info.get("name", "Unknown"))[:100],
          "last_seen": int(info.get("last_seen", 0)), "banned": str(uid) in blacklist}
         for uid, info in known.items() if isinstance(info, dict)],
        key=lambda item: item["last_seen"], reverse=True
    )[:100]
    bot_doc = await db["dashboard_meta"].find_one({"_id": "bot_guilds"})
    bot_guilds = (bot_doc or {}).get("guilds", [])
    bot_by_id = {str(g.get("id")): g for g in bot_guilds if isinstance(g, dict) and g.get("id")}
    server_ids = list(dict.fromkeys([str(g.get("id")) for g in bot_guilds if isinstance(g, dict) and g.get("id")] + [str(doc.get("_id", "")) for doc in links if doc.get("_id")]))
    servers = []
    admin_guilds = await get_user_guilds(session)
    guild_by_id = {str(guild["id"]): guild for guild in admin_guilds}
    for sid in server_ids[:500]:
        guild = guild_by_id.get(sid, {})
        snap = bot_by_id.get(sid, {})
        premium = premium_servers.get(sid, {}) if isinstance(premium_servers.get(sid), dict) else {}
        servers.append({
            "id": sid,
            "name": str(snap.get("name") or guild.get("name") or "سيرفر غير ظاهر")[:100],
            "icon": snap.get("icon") or guild.get("icon"),
            "member_count": int(snap.get("member_count", 0) or 0),
            "online_count": snap.get("approximate_presence_count"),
            "premium_expires": int(premium.get("expires", 0)),
        })
    return {
        "admin": {"id": str(session["user"]["id"]), "name": str(session["user"].get("global_name") or session["user"].get("username") or "Admin")},
        "stats": {
            "known_users": len(known), "banned_users": len(blacklist),
            "premium_users": len(premium_users), "premium_servers": len(premium_servers),
            "linked_servers": len(server_ids),
            "configured_servers": await db["dashboard_configs"].count_documents({}),
            "moderation_cases": await db["moderation_cases"].count_documents({}),
            "total_galaxies": total_galaxies, "funded_users": funded_users,
        },
        "users": recent_users,
        "servers": servers,
    }


# Security boundary: only explicitly public website assets are served from the
# repository root. Private data/config/source files are never exposed by StaticFiles.
PUBLIC_FILES = {
    "/", "/index.html", "/index-en.html", "/dashboard.html", "/admin.html",
    "/profile.html", "/privacy-policy.html", "/privacy-policy-en.html",
    "/terms-of-service.html", "/terms-of-service-en.html", "/style.css",
    "/dashboard.css", "/dashboard.js", "/server-templates.css", "/server-templates.js", "/admin.js", "/profile.css",
    "/profile.js", "/bot-avatar.png", "/premium.html", "/premium-en.html", "/commands.html", "/commands-en.html", "/server.html",
}
_RATE_BUCKETS: dict[str, list[float]] = {}

@app.middleware("http")
async def dashboard_security_middleware(request: Request, call_next):
    path = request.url.path.lower()
    if path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        if origin:
            parsed = urlparse(origin)
            if parsed.netloc.lower() != request.headers.get("host", "").lower() or parsed.scheme != "https":
                return JSONResponse({"detail": "Invalid request origin"}, status_code=403)
        elif request.headers.get("referer"):
            parsed = urlparse(request.headers["referer"])
            if parsed.netloc.lower() != request.headers.get("host", "").lower() or parsed.scheme != "https":
                return JSONResponse({"detail": "Invalid request origin"}, status_code=403)
        else:
            return JSONResponse({"detail": "Missing request origin"}, status_code=403)

    if not path.startswith("/api/") and path not in PUBLIC_FILES:
        return JSONResponse({"detail": "Not found"}, status_code=404)

    ip = request.client.host if request.client else "unknown"
    bucket = "oauth" if path.startswith("/api/auth/") else "api" if path.startswith("/api/") else "public"
    key = f"{bucket}:{ip}"
    now = time.time()
    window = 60.0
    limit = 12 if bucket == "oauth" else 120 if bucket == "api" else 300
    recent = [stamp for stamp in _RATE_BUCKETS.get(key, []) if now - stamp < window]
    if len(recent) >= limit:
        return JSONResponse({"detail": "Too many requests; try again shortly"}, status_code=429, headers={"Retry-After": "60"})
    recent.append(now)
    _RATE_BUCKETS[key] = recent
    if len(_RATE_BUCKETS) > 5000:
        for old_key in list(_RATE_BUCKETS)[:1000]:
            _RATE_BUCKETS.pop(old_key, None)
    return await call_next(request)


# Serve the existing site and dashboard from the same HTTPS origin as the API.
app.mount("/", StaticFiles(directory=os.path.dirname(os.path.abspath(__file__)), html=True), name="static")
