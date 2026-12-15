# Deploy on the VPS (aap.sinzopy.com)

Two things run on the server, and they deploy separately:

| Piece | How it runs | Deployed by |
| --- | --- | --- |
| App (frontend + backend API + mongo) | Docker, compose project `sinzopy` | `scripts/deploy.sh` |
| Telegram bot | systemd unit `paygate-bot`, own Python venv | the steps below |

The bot is **not** in the backend image (`deploy/Dockerfile` copies only `backend/`) and
`scripts/deploy.sh` knows nothing about it, so a bot change needs its own restart.

## Server layout (values `scripts/deploy.sh` assumes)

| Path | What |
| --- | --- |
| `/opt/sinzopy-app` | the repo checkout on the server |
| `deploy/docker-compose.yml` | backend + mongo, compose project `sinzopy` |
| `127.0.0.1:8002` | the backend port (`BACKEND_PORT=8002`) |
| `/opt/sinzopy-app/frontend/build` | frontend build output that nginx serves |
| `/opt/sinzopy-app/telegram-bot` | bot checkout + `venv/` + `.env` |

Check the nginx root before the first deploy — `deploy.sh` builds the frontend but never
copies it anywhere, so nginx must serve `frontend/build` in place:

```bash
sudo nginx -T | grep -B2 -A6 "server_name aap.sinzopy.com"
```

## 1. Deploy the app

```bash
cd /opt/sinzopy-app && bash scripts/deploy.sh
```

It pulls `main`, runs `yarn install --frozen-lockfile && yarn build`, rebuilds and
restarts the backend, hits `http://127.0.0.1:8002/api/health`, and rolls back the code if
the health check fails. It refuses to run on a dirty working tree.

Override any of it with env vars:

```bash
cd /opt/sinzopy-app && BACKEND_PORT=8002 BRANCH=main bash scripts/deploy.sh
```

## 2. Backend env for the bot

`/api/bot/*` is gated by `X-Bot-Key`, compared against `BOT_API_KEY` in
`/opt/sinzopy-app/backend/.env`. Without it every bot request is `401 Invalid bot key`.

```bash
grep -n "BOT_API_KEY\|TELEGRAM_BOT_TOKEN" /opt/sinzopy-app/backend/.env
```

If `BOT_API_KEY` is missing, add a long random value to that file, then restart the
backend so it picks it up:

```bash
sudo docker compose -p sinzopy -f /opt/sinzopy-app/deploy/docker-compose.yml up -d --build backend
```

`TELEGRAM_BOT_TOKEN` is optional and used only by the admin "send test message" action.

## 3. Bot: PayGate account

The bot logs in as a normal user (`/api/auth/login` + `/api/payments/*`), so it needs an
account with:

- role `user`, approval `APPROVED` (a pending or rejected account cannot pay in)
- **MFA disabled** — with MFA on, login answers `{"mfa_required": true}` and the bot
  cannot automate it
- a password that passes the server's own rules (12+ chars, upper, lower, digit, symbol)

Create or reset it inside the backend container (from the repo root on the server):

```bash
sudo docker exec -it sinzopy-backend-1 python scripts/ensure_admin.py paygate bot_bot bot@example.com 9000000000 "Bot Account" 'ChangeMe-Str0ng-Pass!'
```

`ensure_admin.py` creates the user if missing and resets the password if it exists. Check
the role/approval afterwards:

```bash
sudo docker exec -it sinzopy-backend-1 python -c "
import asyncio
from core import db
async def m():
    u = await db.users.find_one({'username': 'bot_bot'})
    print({k: u.get(k) for k in ('username','role','approval','status')})
asyncio.run(m())"
```

`role` should be `user` (not `admin`) and `approval` `APPROVED`. Set it if needed:

```bash
sudo docker exec -it sinzopy-backend-1 python -c "
import asyncio
from core import db, now
async def m():
    r = await db.users.update_one({'username': 'bot_bot'}, {'\$set': {'role': 'user', 'approval': 'APPROVED', 'status': 'ACTIVE', 'updated_at': now()}})
    print('matched', r.matched_count)
asyncio.run(m())"
```

## 4. Bot: `.env`

Create `/opt/sinzopy-app/telegram-bot/.env` (never committed — `.env` is gitignored):

```ini
BOT_TOKEN=<token from @BotFather>
PAYGATE_BASE_URL=http://127.0.0.1:8002
BOT_API_KEY=<same value as the backend's BOT_API_KEY>
BOT_USERNAME=bot_bot
BOT_PASSWORD=<the account password from step 3>
```

`PAYGATE_BASE_URL` is the backend's host port `8002` — the same port `deploy.sh` health
checks. Setting `8001` (the compose default) points at nothing on this box.

```bash
sudo chmod 600 /opt/sinzopy-app/telegram-bot/.env
```

## 5. Bot: install and start

```bash
sudo useradd -r -s /usr/sbin/nologin paygate 2>/dev/null || true
cd /opt/sinzopy-app/telegram-bot
sudo python3 -m venv venv
sudo venv/bin/pip install -r requirements.txt
sudo chown -R paygate:paygate /opt/sinzopy-app/telegram-bot
sudo cp deploy/paygate-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now paygate-bot
sudo systemctl status paygate-bot --no-pager
```

Logs (this is where a crash before any reply shows up):

```bash
sudo journalctl -u paygate-bot -n 80 --no-pager
sudo journalctl -u paygate-bot -f
```

After a code update, reinstall dependencies and restart:

```bash
cd /opt/sinzopy-app && sudo git pull origin main
cd telegram-bot && sudo venv/bin/pip install -r requirements.txt && sudo systemctl restart paygate-bot
```

Migrations that touch the frontend or backend need `bash scripts/deploy.sh` as well.

## 6. Configure the bot in the panel

On aap.sinzopy.com -> Admin -> Telegram Bot:

- **Bot enabled** on. While it is off, or the Telegram user/chat is not allowed, the bot
  stays **completely silent** — this is the usual cause of "the bot does not answer".
- **Allowed Telegram user IDs**: your own id (empty = nobody is allowed).
- **Allowed chat IDs**: the group id, or empty for all groups.
- **Active / default gateway**: what the bot's `Default` button resolves to. It must be a
  Pay-In-ready gateway.
- **Gateways in the bot's menu**: hide the ones you do not want offered as buttons.
- **Message templates**: order / status / final, filled with live values at command time.
  Allowed tags: `<b> <code> <a href> <tg-emoji emoji-id>`. Placeholders: order takes
  `{order_id} {amount} {upi} {pay_url}`; status and final also take `{status} {utr}`.
  A line whose value is empty is dropped, and a bad template falls back to the built-in
  message instead of losing the reply.
- **Telegram bot token**: only used by the "send test message" card. The running bot reads
  `BOT_TOKEN` from its own `.env`, so saving it here does not change the bot's token.

## 7. Verify

```bash
sudo systemctl is-active paygate-bot
sudo journalctl -u paygate-bot -n 20 --no-pager
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8002/api/health
```

Then in Telegram: `/create-order 269` -> pick a gateway -> the order message with the
**UTR submission** button -> `/status` -> Order ID -> paste it -> the status reply. Success
means the bot account, `BOT_API_KEY` and the panel's allow-list are all correct.

## Notes

- The bot's mongo state lives in the compose volume `sinzopy_mongo_data`; `docker compose
  down -v` deletes it. Never run `-v` on the production stack.
- `docker compose up -d --build backend` is enough for a backend-only change; the frontend
  build is only needed when `frontend/` changed (`deploy.sh` does both).
- Gateway credentials: the panel's Configure dialog writes Fernet-encrypted values to the
  DB, and `GATEWAY_<slot>_*` env vars are the fallback. RWPayPro (slot 7) needs two keys:
  `API_KEY` (your DSA private key, signs your requests) and `CALLBACK_PUB_KEY` (theirs,
  verifies their callbacks).
