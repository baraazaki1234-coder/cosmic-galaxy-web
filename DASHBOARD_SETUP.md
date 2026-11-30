# Cosmic Galaxy Dashboard API

The dashboard frontend is `dashboard.html`. This API must be served on the same HTTPS origin as the website (same-origin `/api` paths).

## Environment variables
- `MONGO_URI`: the same MongoDB Atlas URI used by the Discord bot.
- `DISCORD_CLIENT_ID`: Discord application ID.
- `DISCORD_CLIENT_SECRET`: OAuth2 client secret from Discord Developer Portal (keep secret).
- `DISCORD_REDIRECT_URI`: exact OAuth2 redirect URL, e.g. `https://YOUR_DOMAIN/api/auth/callback`.

In Discord Developer Portal, add the exact redirect URI under OAuth2 Redirects. Run with `uvicorn server:app --host 0.0.0.0 --port 8080`.

## Important
The API expects the bot to maintain `cosmic_galaxy.dashboard_meta` document `_id=bot_guilds` with `guild_ids` array. It stores website settings in `cosmic_galaxy.dashboard_configs`. Bot-side sync/apply integration is a separate required step before settings can affect live bot behavior. Do not expose secrets in frontend files.
