# Spinify Ads Bot V3

Modular Telegram ad-scheduling SaaS built on **aiogram 3 + Telethon + MongoDB** (with optional Redis).

## Highlights

- **Smart Button-Driven UX:** Adaptive 0/3→3/3 setup checklist, contextual primary CTA, 1-tap Start/Pause, and multi-account switcher — only `/start` for regular users.
- **Owner Controls:** Admin panel + owner-only slash commands scoped to `OWNER_ID` (including live global group-limit upgrades via `/setgrouplimit`).
- **Hardened Sending Engine:** Adaptive jitter/warm-up anti-ban, `FloodWait` decay, `PeerFlood` cooldown, per-account proxy support, and **3-strike auto-removal** for dead groups (`TOPIC_CLOSED`, `ENTITY_NOT_FOUND`, `DISCUSSION_GROUP_REQUIRED`).
- **Clean Observability & Security:** Formatted HTML log-channel cards with fix hints & dedupe throttling, strict TLS MongoDB, secret-redacted logs, and auto-deleted 2FA messages.
- **SaaS Features:** Referral rewards, clean text-invoice billing (no QR, optional Razorpay links), promo codes, support tickets, analytics, and CSV export.

## Project Structure

```text
.
├── .github/workflows/ci.yml   # Compile & pytest CI
├── docs/
│   ├── ARCHITECTURE.md
│   ├── CONFIGURATION.md
│   └── DEPLOYMENT.md
├── spinify/
│   ├── core/                  # Config, logging, security, cache, DB & indexes
│   ├── db/repositories/       # MongoDB data access layer
│   ├── services/              # Errors, log cards, proxy, referrals, payments
│   ├── engine/                # Telethon WorkerManager & anti-ban loop
│   ├── bot_main/              # Control panel & admin routers
│   └── bot_login/             # OTP keypad & 2FA login bot
├── tests/                     # Unit & end-to-end tests
├── run_all.py                 # Single-process launcher
├── run_main_bot.py
├── run_login_bot.py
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

Run checks:

```bash
python -m pytest -q
```

## Docs

- [Architecture](docs/ARCHITECTURE.md)
- [Configuration & Owner Commands](docs/CONFIGURATION.md)
- [Deployment & Rollback](docs/DEPLOYMENT.md)
