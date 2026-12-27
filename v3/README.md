# Spinify Ads Bot V3

Modular Telegram ad-scheduling SaaS built on **aiogram 3 + Telethon + MongoDB** (with optional Redis).

## Highlights

- **Single Unified Bot:** Account OTP/2FA login runs inside the same Main Bot — no separate Login Bot jump required.
- **Clean 2-Column UX:** Adaptive `0/3 → 3/3` setup checklist, 1-tap `Start / Pause`, per-account `Add Group to This Account`, `Browse Groups` filter pills (`All | Active | Paused | Fail`), `Settings → Advanced`, and `Guide & FAQ`.
- **Owner Controls:** Regular users stay 100% button-driven (only `/start`, with channel join checked only on Create/Publish Ad). `OWNER_ID` gets Admin Panel + chat-scoped slash commands including live `/setgrouplimit`.
- **Anti-Ban 2.0:** Adaptive jitter/warm-up pacing, **2.5× slow Night Mode** (no overnight full stop), daily send cap per account, `FloodWait` auto-pause after repeated limits, `PeerFlood` cooldown, per-account proxies, and **3-strike auto-removal** for dead groups (`TOPIC_CLOSED`, `ENTITY_NOT_FOUND`, `DISCUSSION_GROUP_REQUIRED`).
- **Security & Observability:** Optional Fernet `session_string` encryption at rest (legacy plaintext V2 sessions stay readable), strict-TLS MongoDB, secret-redacted logs, auto-deleted 2FA messages, instant 1-line action completion DMs, worker-down watchdog alerts, and throttled HTML log-channel cards with fix hints.

## Project Structure

```text
.
├── .github/workflows/ci.yml   # Compile & pytest CI
├── docs/
│   ├── ARCHITECTURE.md
│   ├── CONFIGURATION.md
│   └── DEPLOYMENT.md
├── spinify/
│   ├── core/                  # Config, crypto, watchdog, logging, security, cache, DB
│   ├── db/repositories/       # MongoDB data access layer (100% V2 compatible)
│   ├── services/              # Errors, log cards, proxy, referrals, payments
│   ├── engine/                # Telethon WorkerManager & anti-ban loop
│   ├── bot_main/              # Unified control panel, stats & admin routers
│   └── bot_login/             # Embedded OTP keypad & 2FA login router
├── tests/                     # 39 unit & end-to-end tests
├── run_all.py                 # Unified Main Bot + Worker + Watchdog
├── run_main_bot.py
├── run_login_bot.py           # Optional standalone login bot
├── run_worker.py
├── Dockerfile
└── docker-compose.yml
```

## Quick Start

```bash
cp .env.example .env
pip install -r requirements.txt
python run_all.py
```

Run tests:

```bash
python -m pytest -q
```

## Docs

- [Architecture](docs/ARCHITECTURE.md)
- [Configuration & Owner Commands](docs/CONFIGURATION.md)
- [Deployment & Rollback](docs/DEPLOYMENT.md)
