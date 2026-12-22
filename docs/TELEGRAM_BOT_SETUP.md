# Telegram bot setup from scratch (new VPS)

Everything below was proven on a live server. Follow it in order; each step has a check so a
failure stops you at its cause, not three steps later.

The bot is a standalone Python service. It does not talk to Telegram *and* the payment
gateway itself - it talks to your PayGate backend, which creates the orders:

```
Telegram  <->  bot.py (this service)  <->  PayGate backend (FastAPI)  <->  payment gateway (YLpay / RWPayPro / ...)
```

So a bot problem is one of: the bot cannot reach the backend, the backend cannot reach the
gateway, or Telegram does not deliver the message. The steps below separate those.

## 0. What you need

| Item | Where |
|---|---|
| The app running with a public HTTPS domain | e.g. `https://app.sinzopy.com` |
| A Telegram bot token | @BotFather -> `/newbot` |
| A PayGate account for the bot | Admin -> Users (role `user`, approved, **MFA off**) |
| Server root access | SSH |

> **One token = one process.** Never run the same bot token on two servers or in two
> services: Telegram gives each update to only one poller, the other gets
> `Conflict: terminated by other getUpdates request`, and the bot answers randomly. A second
> bot needs a second @BotFather bot.

## 1. Backend side: the bot key

The bot authenticates to `/api/bot/config` with the header `X-Bot-Key`. The backend checks it
against `BOT_API_KEY` in `backend/.env`.

```bash
cd /opt/<app-dir>/backend
grep -c '^BOT_API_KEY=' .env
```

- `1` - a key exists, reuse it.
- `0` - create one:

```bash
cd /opt/<app-dir>/backend
KEY=$(openssl rand -hex 24)
printf 'BOT_API_KEY=%s\n' "$KEY" | sudo tee -a .env >/dev/null
echo "$KEY"
```

Restart the backend so it loads the key (only its own container):

```bash
cd /opt/<app-dir> && sudo BACKEND_PORT=<port> docker compose -p <project> -f deploy/docker-compose.yml -f deploy/docker-compose.games.yml up -d backend
```

Prove the key works before touching the bot:

```bash
curl -s -H "X-Bot-Key: <KEY>" https://<domain>/api/bot/config | head -c 200; echo
```

`{"enabled":true,...}` is good. `{"detail":"Invalid bot key"}` means the key is not loaded:
the line in `.env` is wrong or the backend was not restarted.

## 2. Create the bot and the PayGate account

Timeline:

1. @BotFather -> `/newbot` -> name -> username ending in `bot` -> copy the token.
2. In Admin -> Users, create the bot's account: role `user`, approved, **MFA disabled**.
   With MFA on, login returns `{"mfa_required": true}` and the bot cannot automate it.

## 3. Install the bot on the server

```bash
sudo useradd -r -s /usr/sbin/nologin paygate 2>/dev/null || true
sudo apt install -y python3-venv
```

```bash
cd /opt/<app-dir>/telegram-bot
sudo python3 -m venv venv
sudo venv/bin/pip install -r requirements.txt
```

`python3-venv` is required; without it venv fails with `ensurepip is not available`.

## 4. The bot's `.env`

```bash
sudo nano /opt/<app-dir>/telegram-bot/.env
```

```ini
BOT_TOKEN=<token from @BotFather>
PAYGATE_BASE_URL=https://<domain>
BOT_API_KEY=<key from step 1>
BOT_USERNAME=<bot PayGate account>
BOT_PASSWORD=<its password>
```

Then:

```bash
sudo chmod 600 /opt/<app-dir>/telegram-bot/.env
```

Rules:

- `PAYGATE_BASE_URL` must be the public `https://` origin. The login cookie is `Secure`, and
  in production the login response has no bearer token, so plain HTTP ends in
  `401 Not authenticated` forever.
- `BOT_TOKEN` can be left empty if you save the token in Admin -> Telegram Bot: the panel
  token wins over the env value. But one panel token per site - see the warning in step 7.
- Every line must be `NAME=value`. A bare token on its own line is ignored by systemd
  (`Ignoring invalid environment assignment`).

## 5. The systemd unit

```bash
sudo sed -e 's#/opt/sinzopy-app/telegram-bot#/opt/<app-dir>/telegram-bot#g' \
  /opt/<app-dir>/telegram-bot/deploy/paygate-bot.service \
  | sudo tee /etc/systemd/system/paygate-bot.service >/dev/null
```

```bash
sudo chown -R paygate:paygate /opt/<app-dir>/telegram-bot
sudo systemctl daemon-reload
sudo systemctl enable --now paygate-bot
```

```bash
sudo journalctl -u paygate-bot -n 40 --no-pager
```

Good log:

```
Telegram token: Admin -> Telegram Bot      (or: BOT_TOKEN env)
Application started
```

## 6. Telegram settings (@BotFather)

- **Group privacy** - required for a bot used in groups. `/setprivacy` -> bot -> **Disable**.
  Then **remove the bot from the group and add it again**: the setting applies on join.
  With privacy on, the bot only gets `/commands`, mentions and replies - the amount after
  "Amount?" is never delivered and the bot silently ignores it.
- **Commands** - optional; the bot registers them at startup.

## 7. Admin panel configuration

On `https://<domain>` -> Admin -> Telegram Bot:

| Setting | Effect |
|---|---|
| Telegram bot token | Used by the bot and by "Send test message". Overrides `BOT_TOKEN`. Empty to use each unit's env token. |
| Bot enabled | Off = the bot ignores everyone (silent). |
| Allowed Telegram user IDs | Empty = nobody is allowed. Add each user. |
| Allowed chat IDs | Empty = all groups. Add a group id to restrict. One bot can serve many groups - add each group's id. |
| Active / default gateway | What the "Default" button resolves to. Must be Pay-In-ready. |
| Hidden gateways | Gateways not shown as buttons. |
| Message templates | Order / status / final text with `{order_id} {amount} {upi} {pay_url} {status} {utr}`. |

> Saving a token here overrides `BOT_TOKEN` in every bot service of this site. With one bot
> service that is fine. With two services, clear this field, or both will poll the same bot.

## 8. Test

In the group (or private chat):

```
/create_order 100   ->  100  ->  Gateway -> pick a gateway
```

Expected: an order message with order id, amount, the UPI (when the gateway returns one) and
a UTR submission button. Then `/status` -> Order ID -> paste it.

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Panel shows Offline, site fine | No bot process, or it cannot reach `/api/bot/config`. `journalctl -u paygate-bot`. |
| Restart loop: `No Telegram bot token` | Bad/missing `BOT_API_KEY`, backend not restarted, or `.env` line malformed. Re-run the curl of step 1. |
| `Ignoring invalid environment assignment` | A line in `.env` without `NAME=`. Delete it. |
| `Conflict: terminated by other getUpdates request` | Same token polled by another process. `ps aux \| grep "[b]ot.py"`, stop the extra unit. |
| Commands answer, plain amounts ignored in a group | Privacy mode still on, or the bot was in the group before it was disabled. `/setprivacy` -> Disable, remove + re-add the bot. |
| `401 Not authenticated` in the log | `PAYGATE_BASE_URL` is http or wrong, or the account has MFA. |
| Order created but the UPI line is missing | The gateway did not return a VPA (hosted checkout) or the adapter does not parse it. YLpay returns `payee_upi`; RWPayPro only has it inside `data.pay_url` (`upi://pay?pa=...`). |
| Order stays CREATED after payment | Webhook not received. Register `https://<domain>/api/webhooks/gateway-<slot>` at the provider and whitelist the server IP there. The reconciler still polls open orders. |
| `Bind for 127.0.0.1:<port> failed: port is already allocated` | Another stack owns that port, or `sudo -E` dropped `BACKEND_PORT`. Write it after sudo: `sudo BACKEND_PORT=8002 docker compose ...`. |

Useful commands:

```bash
sudo systemctl status paygate-bot --no-pager
sudo journalctl -u paygate-bot -n 100 --no-pager
sudo systemctl restart paygate-bot
docker logs --tail 80 <backend-container>
```

## 10. Code checks on a server

Both gateway fixes are markers in `backend/gateways.py`:

```bash
docker exec <backend-container> grep -c _payee_upi /app/gateways.py
```

```bash
docker exec <backend-container> grep -c _rw_vpa /app/gateways.py
```

`3` and `3` = YLpay VPA and RWPayPro deep-link VPA are both present. A `0` means old code:

```bash
cd /opt/<app-dir> && git pull --ff-only origin main && <your deploy command>
```

## 11. Updating later

```bash
cd /opt/<app-dir> && git pull --ff-only origin main
```

```bash
cd /opt/<app-dir> && sudo BACKEND_PORT=<port> docker compose -p <project> -f deploy/docker-compose.yml -f deploy/docker-compose.games.yml up -d --build backend
```

```bash
cd /opt/<app-dir>/telegram-bot && sudo venv/bin/pip install -r requirements.txt && sudo systemctl restart paygate-bot
```

The bot needs no restart for backend-only changes; it reads everything through the API.

## 12. What "adding another key in the admin panel" does

The token field stores **one** token per site (encrypted in the settings document). Saving a
new one **replaces** the old one - it does not add a second bot. Consequences:

- Every bot service of this site receives the new token from `/api/bot/config` within one
  poll (`poll_seconds`, default 30 s here, 5 s on the live config) and restarts itself onto it.
- If two services run, both restart onto the same token -> `Conflict` -> random replies. One
  site can host one bot identity through the panel; a second bot needs its own env token and
  the panel field cleared.
- The old token is simply no longer used by the app. The bot it belonged to keeps existing in
  Telegram; revoke it in @BotFather if it was exposed.
- The token is validated first (`getMe`). A wrong or revoked token is kept only in memory as
  rejected - the running bot logs `not accepted by Telegram` and keeps its current token
  instead of crashing.

`✶ Insight ─────────────────────────────────────`
- The bot never needs a gateway key: it only calls the backend as a user, and the backend holds the gateway credentials. That is why a bot can serve the YLpay and C-Pay buttons with the same setup.
- The panel token winning over `BOT_TOKEN` is what makes rotation possible without touching files - and exactly what makes two bot units on one site collide.
- Telegram privacy mode is enforced server-side: the message never reaches the bot, so "it ignores me" leaves no trace in the logs.
`─────────────────────────────────────────────────`
