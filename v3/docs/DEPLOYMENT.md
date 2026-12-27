# Deployment

## Local / Single VPS

```bash
cp .env.example .env
pip install -r requirements.txt
python run_all.py          # Main Bot + Login Bot + Worker in one process
```

## Split Services

```bash
python run_main_bot.py
python run_login_bot.py
python run_worker.py
```

## Docker Compose (with Redis)

```bash
docker compose up -d --build
docker compose logs -f worker
docker compose down
```

## Verification & Rollback

- Run tests: `python -m pytest -q`
- Backup MongoDB before major upgrades: `mongodump --uri="$MONGODB_URI" --out=./backup`
- V3 is 100% additive on V2 collections, so rolling back to V2 requires only stopping V3 and starting V2.
