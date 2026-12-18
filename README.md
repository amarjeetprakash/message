# Spinify Ads Bot V2

Button-driven Telegram SaaS control panel for managing authorized Telegram accounts, advertisement drafts, target groups, scheduling preferences, analytics, activity logs, subscriptions, and support tickets.

## Architecture Overview

```text
Main Bot (main_bot/)  ──► MongoDB (users, sessions, plans, config, groups, send_logs,
      │                            redeem_codes, bot_actions, saved_ads_cache,
      │                            activity_events, support_tickets, payment_records, ad_drafts)
      │               ──► Redis   (optional plan/config cache + ARQ queue)
      └──► shared/action_bridge.py ◄── command_listener.py (distributed) OR worker/worker.py (monolithic)

Login Bot (login_bot/) ──► OTP / 2FA session authorization ──► MongoDB sessions
```

### `worker/` vs `services/worker/`
- **`worker/`** (legacy monolithic mode, launched by `scripts/start_all.bat`): Runs long-lived `UserSender` loops directly in one process.
- **`services/worker/` + `services/scheduler/`** (distributed mode, launched by `scripts/start_all.sh` / `docker-compose.yml`): Separates scheduling (`scheduler.py`), ARQ execution (`task_worker.py`), and command/action listening (`command_listener.py`).
- **Both** poll `bot_actions` via the single shared `shared/action_bridge.py` module (no duplicate implementation).

## Main Menus (Zero Command Dependency)

- **Dashboard:** Real-time plan, status, account switcher, masked phone numbers, 24h & lifetime stats.
- **My Accounts:** Connect via Login Bot, health score, pause/resume groups, restart worker, custom/promo PFP upload, safe disconnect.
- **My Groups:** Browse (`All`/`Active`/`Paused`/`Fail`), Search, Group Detail, Pause/Resume, Add Group (`t.me/...`, `@user`, `addlist/`), Bulk Import, Folders, DB & Live Clean, Rm Paused (Premium), Export `.txt`, Clear All (Confirm).
- **My Ads:** Real synced Saved Messages cache, Create Text or Media Ad (photo/video/GIF/document with Small Caps & Replace/Append preview), Persistent Drafts (create/edit/preview/delete/publish), Remove Ad, Clear All Ads, Wipe Groups + Ads.
- **Settings:** Interval (presets + custom), Delay Gaps, Shuffle, Copy Mode, 5 Send Modes, DM Auto-Responder, Notifications toggle, Phone Masking toggle, Timezone selector, Restore Defaults.
- **Activity & Analytics:** Real `Today` / `7 Days` / `30 Days` analytics (`db.send_logs`), Personal Activity Event Logs (filtered by type), Failed Logs, Live Health Check, Test Send, Worker Ping & task queue.
- **My Subscription:** Plan status, progress bar, perks, upgrade instructions, Promo Code redemption, Subscription History.
- **Help & Support:** 4-step Onboarding Tour, FAQ, Troubleshooting, Create Support Ticket, My Tickets & replies.
- **Admin Panel (`OWNER_ID` enforced server-side):** Users (filter/search), Subscriptions (inline controls, custom-days grant, CSV), Finance (revenue summary, record payment, CSV), Support Tickets (filter, status, reply), Promo Codes (all 6 tiers, list/delete unused), System Health (paginated), Services Monitor (Mongo/Redis/workers/actions), App Settings (Night Mode, Branding, PFP Pool), Maintenance Mode, Audit Logs, Broadcast.

## Environment Variables

Copy `.env.example` to `.env` and populate all required secrets:

| Variable | Required | Description |
|---|---|---|
| `MAIN_BOT_TOKEN` | Yes | Main Bot token from `@BotFather` |
| `LOGIN_BOT_TOKEN` | Yes | Login Bot token from `@BotFather` |
| `API_ID`, `API_HASH` | Yes | Telegram API credentials (no hardcoded defaults) |
| `OWNER_ID` | Yes | Numeric Telegram User ID of administrator |
| `MONGODB_URI` | Yes | MongoDB connection URI |
| `REDIS_URL` | Distributed | Redis URL (credentials redacted from logs) |
| `BOT_SSL_VERIFY` | Optional | TLS verification for Bot API (`true` by default) |
| `MIN_INTERVAL_MINUTES` | Optional | Minimum custom interval (default `15`) |
| `GROUP_GAP_SECONDS`, `MESSAGE_GAP_SECONDS` | Optional | Default scheduling delays |
| `MAX_GROUPS_PER_USER` | Optional | Per-user group cap (default `100`) |
| `LOG_CHANNEL_ID`, `LOG_CHANNEL_URL` | Optional | Central operational log channel |

## Database Migration

Run a read-only dry run first, then apply idempotently (preserves all existing users and subscriptions):

```bash
python scripts/migrate_v2.py           # Dry-run summary
python scripts/migrate_v2.py --apply   # Create V2 indexes & defaults
```

## Deployment

- **Windows (Monolithic):** `.\scripts\start_all.bat`
- **Linux (Distributed):** `./scripts/start_all.sh`
- **Docker Compose:** `docker compose up -d --build`

## Backup & Rollback

1. **Backup MongoDB before upgrading:**
   ```bash
   mongodump --uri="$MONGODB_URI" --out=./backup_pre_v2
   ```
2. **Rollback code:** `git checkout <previous-tag-or-commit>` and restart services. Existing V1 collections remain 100% compatible; V2 collections (`bot_actions`, `saved_ads_cache`, `activity_events`, `support_tickets`, `payment_records`, `ad_drafts`) are additive only.
3. **Restore MongoDB if needed:**
   ```bash
   mongorestore --uri="$MONGODB_URI" --drop ./backup_pre_v2
   ```
