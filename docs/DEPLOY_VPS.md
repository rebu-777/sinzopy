# Deploy on the VPS (app.sinzopy.com)

Two things run on the server, and they deploy separately:

| Piece | How it runs | Deployed by |
| --- | --- | --- |
| App (frontend + backend API + mongo) | Docker, compose project `sinzopyapp` | `scripts/deploy.sh` |
| Telegram bot | systemd unit `paygate-bot`, own Python venv | the steps below |

The bot is **not** in the backend image (`deploy/Dockerfile` copies only `backend/`) and
`scripts/deploy.sh` knows nothing about it, so a bot change needs its own restart. The live
host is `app.sinzopy.com` (there is no `aap.` host).

## Server layout

| Path | What |
| --- | --- |
| `/opt/sinzopy-app` | repo checkout on the server (branch `main`) |
| `deploy/docker-compose.sinzopy.yml` | **the live stack** (untracked, project `sinzopyapp`, file lives on the server) |
| `127.0.0.1:8003` | the live backend port (fixed by the live compose file; `8002` is only the script's default) |
| `/opt/sinzopy-app/frontend/build` | frontend build output that nginx serves |
| `/opt/sinzopy-app/telegram-bot` | bot checkout + `venv/` + `.env` |

### Three stacks, and only one of them is live

| Compose file | Project | What it is |
| --- | --- | --- |
| `deploy/docker-compose.sinzopy.yml` (server only) | `sinzopyapp` | **the live app.sinzopy.com stack** |
| `/opt/paygate/...` | `paygate` | the sinzopy.com stack, backend on 8001 |
| `deploy/docker-compose.yml` (in the repo) | `sinzopy` | a third stack with an **empty** mongo volume; publishes 8001 by default |

Run `git log -1 scripts/deploy.sh` before deploying: only commits from `d47c210` on are safe.
The old script hardcoded the repo's compose file, which is how the run on 2026-12-15 created
the third stack and still printed `deployed main ... healthy`.

## 1. Repair: the first deploy ran the pre-fix script

It created `sinzopy-mongo-1` + `sinzopy-backend-1` (project `sinzopy`), whose backend never
started (`Bind for 127.0.0.1:8001 failed: port is already allocated`), and its health check
passed against the **live** backend on 8003 — so nothing on app.sinzopy.com changed.

Confirm the container names first. This lists them; nothing is deleted:

```bash
docker ps -a --format '{{.Names}}\t{{.Label "com.docker.compose.project"}}' | grep -w sinzopy
```

(`{{.ProjectLabel}}` is not a valid field on older Docker — use the `.Label` form above.)

Only if you see `sinzopy-backend-1` and `sinzopy-mongo-1` with project label `sinzopy`, remove
that stack and the empty volume it created. This is safe **only** for that project name:

```bash
cd /opt/sinzopy-app && docker compose -p sinzopy -f deploy/docker-compose.yml down -v
```

Never run `down -v` against `sinzopyapp` (live) or `paygate`: that deletes their data.

## 2. Replace the placeholder that went into the live env

The earlier command wrote the literal text `BOT_API_KEY=<long-random-value>` into
`/opt/sinzopy-app/backend/.env`. Use a real key — reuse the one from your laptop's
`backend/.env`, or generate a fresh one (safer: the local file has sat in plaintext):

```bash
cd /opt/sinzopy-app/backend
sudo sed -i '/^BOT_API_KEY=/d' .env
KEY=$(openssl rand -hex 24)
printf 'BOT_API_KEY=%s\n' "$KEY" | sudo tee -a .env >/dev/null
printf '%s\n' "$KEY" | sudo tee /root/.bot_api_key >/dev/null
sudo chmod 600 /root/.bot_api_key
grep -c '^BOT_API_KEY=' .env
```

## 3. Deploy the app

```bash
cd /opt/sinzopy-app && git pull origin main
```

```bash
cd /opt/sinzopy-app && ls -la deploy/docker-compose.sinzopy.yml
```

That file must exist — the fixed script refuses to deploy without it (it will not fall back
to the empty stack). Then:

```bash
cd /opt/sinzopy-app && bash scripts/deploy.sh
```

Expect the container's published port to be printed, followed by `healthy` and
`deployed main at <sha>`. The script reads the host port from the container itself
(`8001/tcp -> 127.0.0.1:8003` on this server) and health checks that port, so the
`BACKEND_PORT` default is only a fallback — an earlier version asserted 8002 and failed a
deploy that had in fact started correctly.

## 4. Bot: the PayGate account

The bot logs in as an ordinary user, so it needs an account that is `role: user`,
`approval: APPROVED` (missing counts as approved), `status: ACTIVE`, **MFA off**.

The account in the laptop's `.env` (`majdoor`) is a row in the **local** database — see the
last section. Check whether the live server accepts those credentials before creating
anything; the bot needs a 200 here:

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://app.sinzopy.com/api/auth/login \
  -H 'Content-Type: application/json' \
  --data-binary '{"username":"majdoor","password":"<the password from the bot .env>"}'
```

`200` means the bot can log in and nothing else is needed. `401` means create or reset the
account in the panel (**Admin -> Users -> Add user**, or reset its password), then confirm
from the server:

```bash
docker exec -it sinzopyapp-backend-1 python -c "
import asyncio
from core import db
async def m():
    u = await db.users.find_one({'username': 'majdoor'})
    print({k: (u or {}).get(k) for k in ('username','role','approval','status','mfa_enabled')})
asyncio.run(m())"
```

Do not use `backend/scripts/ensure_admin.py` for this — it creates an **admin**, and the bot
only needs a normal user. Mobile must be 10-16 digits; the panel enforces that.

## 5. Bot: `.env`

```bash
sudo nano /opt/sinzopy-app/telegram-bot/.env
```

```ini
BOT_TOKEN=<token from @BotFather>
PAYGATE_BASE_URL=https://app.sinzopy.com
BOT_API_KEY=<the value from step 2>
BOT_USERNAME=majdoor
BOT_PASSWORD=<the account password from the panel>
```

**`PAYGATE_BASE_URL` must be the public HTTPS origin**, not `http://127.0.0.1:8003`. Two
reasons, both in the login path:

- the session cookie is always set `Secure` (`auth.py:_set_cookies`), so an httpx client
  talking plain HTTP stores it but never sends it back — verified locally, the cookie is
  absent from a request to `http://127.0.0.1:8002` and to `http://app.sinzopy.com`, and
  present only over `https://`
- with `APP_ENV=production` the login response carries **no** bearer token (`token` is only
  returned when `APP_ENV != "production"`), so the cookie plus `X-CSRF-Token` is the only
  way in

Over plain HTTP every bot call would end in `401 Not authenticated`, and the bot would
re-login in a loop until the login rate limit (`20/60s` per IP) locks it out.

```bash
sudo chmod 600 /opt/sinzopy-app/telegram-bot/.env
```

## 6. Bot: install and start

**The OS user is not optional.** The unit runs as `paygate` (`User=paygate`). Without it,
systemd fails with `status=217/USER` — `Failed to determine credentials for user 'paygate':
Unknown user` — and the service restart-loops.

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

Logs — this is where a crash before any reply shows up:

```bash
sudo journalctl -u paygate-bot -n 80 --no-pager
```

After a code update:

```bash
cd /opt/sinzopy-app && sudo git pull origin main
```

```bash
cd /opt/sinzopy-app/telegram-bot && sudo venv/bin/pip install -r requirements.txt && sudo systemctl restart paygate-bot
```

## 7. Configure the bot in the panel

On app.sinzopy.com -> Admin -> Telegram Bot:

> These settings live in the **database**, and the server's database is not the copy on your
> laptop. Everything you configured locally — enable toggle, allow-list, active gateway,
> hidden gateways, all three templates — must be entered again here.

- **Bot enabled** on. While it is off, or the Telegram user/chat is not allowed, the bot
  stays **completely silent** — the usual cause of "the bot does not answer".
- **Allowed Telegram user IDs**: your own id (empty = nobody is allowed).
- **Allowed chat IDs**: the group id, or empty for all groups.
- **Active / default gateway**: what the bot's `Default` button resolves to; must be
  Pay-In-ready. **Set this**: with it empty the `Default` entry answers "No payment gateway
  is configured for the bot" (the explicit gateway buttons still work).
- **Gateways in the bot's menu**: hide the ones you do not want offered as buttons.
- **Message templates**: order / status / final, filled with live values at command time.
  Allowed tags `<b> <code> <a href> <tg-emoji emoji-id>`; placeholders
  `{order_id} {amount} {upi} {pay_url}` for the order, plus `{status} {utr}` for status and
  final. A line whose value is empty is dropped, and an invalid template falls back to the
  built-in message instead of losing the reply.
- **Telegram bot token**: used only by the "send test message" card. The running bot reads
  `BOT_TOKEN` from its own `.env`.

## 8. Verify

```bash
sudo systemctl is-active paygate-bot
```

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8003/api/health
```

Then in Telegram: `/create-order 269` -> pick a gateway -> order message with the **UTR
submission** button -> `/status` -> Order ID -> paste it -> the status reply. Success means
the bot account, `BOT_API_KEY` and the panel's allow-list are all correct.

## What can and cannot be reused from the laptop

| Value | Reusable on the server? |
| --- | --- |
| `BOT_TOKEN` (Telegram) | **Yes, identical** — one bot, one token |
| `BOT_API_KEY` | **Yes** — an arbitrary shared secret; the server's `backend/.env` and the bot's `.env` just have to match |
| `BOT_USERNAME` / `BOT_PASSWORD` | **Only after creating the same account on live** — the user row lives in the database, and the laptop's database is a copy |
| `bot_*` panel settings | **No** — they live in the database; re-enter them in the panel |

The laptop's setup is **not** connected to live: `backend/.env` has
`MONGO_URL=mongodb://localhost:27017` with `DB_NAME=paygate_dev`, that mongo runs on the
laptop (hostname `DESKTOP-1C81IED`), and the bot points at `http://127.0.0.1:8001`. It is a
restored copy of the live dump, so local writes — including the `majdoor` account — never
reach the server.

## Notes

- The live mongo data lives in the compose volume `sinzopyapp_mongo_data`; `docker compose
  down -v` deletes it. Never run `-v` on the live stack.
- A backend-only change needs `bash scripts/deploy.sh` (or
  `docker compose -f deploy/docker-compose.sinzopy.yml up -d --build backend`); the frontend
  build is only needed when `frontend/` changed.
- Gateway credentials: the panel's Configure dialog writes Fernet-encrypted values to the DB
  and `GATEWAY_<slot>_*` env vars are the fallback. RWPayPro (slot 7) needs two keys —
  `API_KEY` (your DSA private key, signs your requests) and `CALLBACK_PUB_KEY` (theirs,
  verifies their callbacks).
