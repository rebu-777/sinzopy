# Deploy on the VPS (aap.sinzopy.com)

Two things run on the server, and they deploy separately:

| Piece | How it runs | Deployed by |
| --- | --- | --- |
| App (frontend + backend API + mongo) | Docker, compose project `sinzopyapp` | `scripts/deploy.sh` |
| Telegram bot | systemd unit `paygate-bot`, own Python venv | the steps below |

The bot is **not** in the backend image (`deploy/Dockerfile` copies only `backend/`) and
`scripts/deploy.sh` knows nothing about it, so a bot change needs its own restart.

## Server layout

| Path | What |
| --- | --- |
| `/opt/sinzopy-app` | the repo checkout on the server (branch `main`) |
| `deploy/docker-compose.sinzopy.yml` | **the live stack** (untracked, project `sinzopyapp`), file lives on the server |
| `127.0.0.1:8002` | the live backend port |
| `/opt/sinzopy-app/frontend/build` | frontend build output that nginx serves |
| `/opt/sinzopy-app/telegram-bot` | bot checkout + `venv/` + `.env` |

### Three stacks, and only one of them is live

| Compose file | Project | What it is |
| --- | --- | --- |
| `deploy/docker-compose.sinzopy.yml` (server only) | `sinzopyapp` | **the live app.sinzopy.com stack** |
| `/opt/paygate/...` | `paygate` | the sinzopy.com stack, backend on 8001 |
| `deploy/docker-compose.yml` (in the repo) | `sinzopy` | a third stack with an **empty** mongo volume; publishes 8001 by default |

Running the repo's `deploy/docker-compose.yml` is what causes two confusing symptoms: it
creates `sinzopy-mongo-1` + `sinzopy-backend-1` with a warning about "port is already
allocated" on 8001, and because the health check points at **8002** (the live backend,
still serving while untouched) the deploy still prints `deployed ... healthy`. The script
now refuses to fall back to that file and verifies the container it actually rebuilt.

If that stack has been created, remove it (it holds no data — its volume was made empty
seconds earlier). Confirm the names first:

```bash
docker ps -a --format '{{.Names}}\t{{.ProjectLabel}}\t{{.Status}}' | grep -w sinzopy
```

Then, only if you see `sinzopy-mongo-1` and `sinzopy-backend-1` with project label `sinzopy`:

```bash
cd /opt/sinzopy-app && sudo docker compose -p sinzopy -f deploy/docker-compose.yml down -v
```

`-v` deletes that new, empty volume. Never run it against `sinzopyapp` (the live stack) or
`paygate`.

### Find the live stack's real identity

```bash
docker inspect "$(docker ps -qf name=sinzopyapp-backend)" \
  --format 'project={{index .Config.Labels "com.docker.compose.project"}} file={{index .Config.Labels "com.docker.compose.project.config_files"}}'
```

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
The bot's own `.env` must carry the **same** value.

Write a real key — do not paste the placeholder text itself, and do not leave a
`BOT_API_KEY=<...>` literal in the file:

```bash
cd /opt/sinzopy-app/backend
sudo sed -i '/^BOT_API_KEY=/d' .env
KEY=$(openssl rand -hex 24)
printf 'BOT_API_KEY=%s\n' "$KEY" | sudo tee -a .env >/dev/null
printf '%s\n' "$KEY" | sudo tee /root/.bot_api_key >/dev/null && sudo chmod 600 /root/.bot_api_key
echo "BOT_API_KEY written (stored in /root/.bot_api_key for the bot's .env)"
```

Then recreate the backend so it picks the value up — with the live compose file:

```bash
cd /opt/sinzopy-app && sudo docker compose -f deploy/docker-compose.sinzopy.yml up -d backend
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
