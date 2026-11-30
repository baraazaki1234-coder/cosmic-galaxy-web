# Cosmic Galaxy Dashboard

The website now includes a dashboard frontend and a FastAPI backend. The backend serves the existing site and dashboard from the same HTTPS origin, handles Discord OAuth2 login, checks Discord `Manage Server` / `Administrator` permissions, and stores per-guild dashboard settings in MongoDB.

## Deploy on Render
1. Open Render and create a new **Blueprint** from repository `baraazaki1234-coder/cosmic-galaxy-web` (branch `main`). Render reads `render.yaml`.
2. Add the required environment values when prompted:
   - `MONGO_URI`: the Atlas connection string (keep private).
   - `DISCORD_CLIENT_SECRET`: Discord Developer Portal → your application → OAuth2 → Client Secret.
3. In Discord Developer Portal → OAuth2 → Redirects, add this exact URL:
   `https://cosmic-galaxy-dashboard.onrender.com/api/auth/callback`
4. Deploy. The service serves the website at its Render URL and the dashboard at `/dashboard.html`.

If you use a different Render service name or custom domain, update `DISCORD_REDIRECT_URI` in Render and the matching OAuth2 Redirect URI in Discord to the exact same URL.

## Environment variables
- `MONGO_URI`: same Atlas URI as the Discord bot.
- `DISCORD_CLIENT_ID`: application ID (already set in render.yaml).
- `DISCORD_CLIENT_SECRET`: secret from Discord Developer Portal.
- `DISCORD_REDIRECT_URI`: exact OAuth callback URL.

## Bot integration
The bot repository now publishes its guild list to `cosmic_galaxy.dashboard_meta` and periodically syncs dashboard-managed welcome, leave, and ticket settings from `cosmic_galaxy.dashboard_configs`. It also applies dashboard command aliases and disabled prefix commands. Redeploy the bot from FadeHost after the recent bot commits so the website can identify bot-connected servers.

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
