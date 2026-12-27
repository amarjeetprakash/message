# Configuration

Copy `.env.example` to `.env` and fill required keys. If `v3/.env` is missing, V3 falls back to the parent repo `.env`.

## Required Variables

| Key | Purpose |
|---|---|
| `MAIN_BOT_TOKEN` | Main control bot token from `@BotFather` |
| `LOGIN_BOT_TOKEN` | Login connector bot token from `@BotFather` |
| `API_ID`, `API_HASH` | Global Telegram MTProto credentials (`my.telegram.org`) |
| `OWNER_ID` | Numeric Telegram ID allowed to access Admin Panel & slash commands |
| `MONGODB_URI` | MongoDB connection URI (TLS enforced automatically for `mongodb+srv://`) |

## Key Optional Variables

| Key | Default | Purpose |
|---|---|---|
| `REDIS_URL` | blank | Enables Redis cache (auto memory fallback when blank/down) |
| `LOG_CHANNEL_ID` | `0` | Receives formatted, throttled lifecycle & failure cards |
| `SESSION_ENCRYPTION_KEY` | blank | Fernet key to encrypt `session_string` at rest (legacy plaintext stays readable) |
| `DAILY_SEND_CAP_DEFAULT` | `250` | Default max sends / 24h per account (`0` = unlimited) |
| `FLOOD_AUTO_PAUSE_LIMIT` | `3` | Auto-pause account after N FloodWaits in 1 hour |
| `TELEGRAM_PROXY_URL` | blank | Global proxy (`socks5://`, `http://`, or `mtproto://host:port?secret=HEX`) |
| `MAX_GROUPS_PER_USER` / `FREE_MAX_GROUPS` | `100` / `10` | Initial caps (live-editable for all users via `/setgrouplimit`) |

## Owner-Only Slash Commands

Regular users see only `/start` (100% button-driven). `OWNER_ID` receives:

`/admin` · `/stats` · `/health` · `/upgrade <uid> <days>` · `/setgrouplimit <prem> [free]` · `/generate <tier> [count]` · `/approve <order>` · `/reject <order>` · `/nightmode <auto|on|off>` · `/maintenance <on|off>` · `/broadcast <html msg>` · `/setallpfp` (reply to photo)
