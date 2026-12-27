# Architecture

```text
Main Bot (aiogram 3) ──┐
                       ├──► MongoDB (15 V2-compatible collections)
Login Bot (aiogram 3) ─┤    Redis (optional cache w/ memory fallback)
                       └──► bot_actions queue ◄── Telethon WorkerManager
                                                    ├── AdaptiveDelayController
                                                    ├── Failure auto-cleanup (3-strike)
                                                    └── Formatted log-channel alerts
```

## Module Map

| Package | Responsibility |
|---|---|
| `spinify/core/` | Pydantic config, secret-redacting logging, security helpers, Redis/memory cache, strict-TLS MongoDB pool & indexes |
| `spinify/db/repositories/` | Clean CRUD & aggregations for users, sessions, groups, plans, config, logs, actions, drafts, tickets, payments |
| `spinify/services/` | Error mapping + fix hints, HTML log cards, throttled notifications, proxies, referrals, payments, formatting |
| `spinify/engine/` | `WorkerManager`, `AccountWorker`, anti-ban controller, scheduling, DM auto-responder, `bot_actions` executor |
| `spinify/bot_main/` | Button-driven user console (adaptive setup checklist, 1-tap start/pause) + owner-only admin panel & slash commands |
| `spinify/bot_login/` | OTP keypad & 2FA session connector with optional custom API credentials |

## MongoDB Compatibility

Reuses existing V2 collections unchanged: `users`, `sessions`, `config`, `groups`, `plans`, `redeem_codes`, `send_logs`, `settings`, `bot_actions`, `saved_ads_cache`, `activity_events`, `support_tickets`, `payment_records`, `ad_drafts`, `ad_sequences`.
Adds `worker_heartbeats` (TTL-indexed, 10 min) and optional fields (`referral_code`, `referred_by`, `proxy_url`, `fail_count`, `max_groups_premium`, `max_groups_free`).
