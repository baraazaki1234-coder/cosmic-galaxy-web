# Cosmic Galaxy Dashboard

The website now includes a dashboard frontend and a FastAPI backend. The backend serves the existing site and dashboard from the same HTTPS origin, handles Discord OAuth2 login, checks Discord `Manage Server` / `Administrator` permissions, and stores per-guild dashboard settings in MongoDB.

## Production on Vercel
The live website is served from `https://cosmic-galaxy-web.vercel.app/` and the dashboard is `/dashboard.html`. The Vercel project is connected to this GitHub repository's `main` branch and deploys on new commits.

### Required Vercel environment variables
Set these in the Vercel project for Production:
- `MONGO_URI`: MongoDB Atlas connection string (keep private).
- `DISCORD_CLIENT_ID`: Discord application ID.
- `DISCORD_CLIENT_SECRET`: Discord OAuth2 client secret (keep private).
- `DISCORD_REDIRECT_URI`: exactly `https://cosmic-galaxy-web.vercel.app/api/auth/callback`.

In Discord Developer Portal → OAuth2 → Redirects, add the same exact callback URL. The Vercel variable and Discord redirect must match exactly. Redeploy after changing environment variables. Do not put secrets in frontend files or commit them.

## Environment variables
- `MONGO_URI`: same Atlas URI as the Discord bot.
- `DISCORD_CLIENT_ID`: application ID (already set in render.yaml).
- `DISCORD_CLIENT_SECRET`: secret from Discord Developer Portal.
- `DISCORD_REDIRECT_URI`: exact OAuth callback URL.

## Bot integration
The bot repository publishes its guild list to `dashboard_meta` and syncs role/channel snapshots to `dashboard_resources`, then periodically applies dashboard-managed settings from `dashboard_configs`. Restart/redeploy the bot with the latest `main` code so these snapshots are refreshed every 20 seconds; otherwise channel and role dropdowns may show a stale-data warning.

Supported live controls in this first integration:
- Welcome and leave messages (channel ID and message).
- Welcome embed color and title.
- Ticket category and staff role.
- Prefix command disables and aliases (slash commands are not disabled by this switch).
- Moderation log channel.
- Anti-link filter and a simple anti-spam filter (6 messages within 6 seconds); administrators and members with Manage Messages bypass these filters.

The dashboard accent color and the separate welcome preview text are currently visual-only. The message sent by the bot is configured in the Welcome section. More granular moderation controls and slash-command management can be added in later stages.

## Security notes
- Keep `MONGO_URI` and `DISCORD_CLIENT_SECRET` only in Render environment variables; never put them in HTML/JavaScript or commit them.
- OAuth session cookies are HttpOnly and Secure; the API stores sessions server-side in MongoDB.
- The dashboard only shows guilds where the signed-in Discord user has Manage Server or Administrator permission, and only enables settings when Cosmic Galaxy is present.
- Do not share a full MongoDB connection string or database password in chat.
