# PayGate Telegram bot

Standalone service that talks to the PayGate backend (`/api/bot/*` with `X-Bot-Key`,
`/api/auth/login` + `/api/payments/*` as a normal user).

## Commands

- `/create-order` - asks for an amount, lets the user pick a gateway (or Default), creates a Pay-In order and watches it for up to 10 minutes.
- `/status <order_id>` - order status, amount, UPI and UTR.
- `/help`

Telegram command names cannot contain a hyphen, so `/create-order` arrives as the command
`create`; the service registers both `create` and `create_order`.

## Bot PayGate account

- Admin-created, role `user`, approval `APPROVED`.
- **MFA must be disabled** for this account: with MFA enabled, login returns
  `{"mfa_required": true}` and the bot cannot automate it.
- The bot uses `Authorization: Bearer` on http (development) and the session cookie +
  `X-CSRF-Token` on https (production), as the backend requires.

## Setup

```bash
cd telegram-bot
python -m venv venv && venv/bin/pip install -r requirements.txt
cp .env.example .env   # fill in the values
```

| Variable | Meaning |
|---|---|
| `BOT_TOKEN` | Telegram bot token from @BotFather. Optional: a valid token saved in Admin -> Telegram Bot (or the backend's `TELEGRAM_BOT_TOKEN`) takes precedence; the running bot also switches over within one poll when the panel token changes |
| `PAYGATE_BASE_URL` | Backend origin, e.g. `https://pay.yourdomain.com` |
| `BOT_API_KEY` | Same value as the backend's `BOT_API_KEY` |
| `BOT_USERNAME` / `BOT_PASSWORD` | PayGate bot account credentials |

Then configure the bot in Admin -> Telegram Bot: enable it, set the active/default gateway
and add the allowed Telegram user ids (and chat ids for groups; empty = all groups). While
`bot_enabled` is off, or the user/chat is not allowed, the bot stays silent.

## Run

```bash
python bot.py
```

## Deploy on the VPS (systemd)

```bash
sudo useradd -r -s /usr/sbin/nologin paygate   # once, if missing
sudo mkdir -p /opt/paygate/telegram-bot
sudo cp -r . /opt/paygate/telegram-bot/
cd /opt/paygate/telegram-bot && sudo python3 -m venv venv && sudo venv/bin/pip install -r requirements.txt
sudo cp deploy/paygate-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now paygate-bot
sudo journalctl -u paygate-bot -f
```

Keep the backend (`paygate.service`) running on the same host; the bot unit starts after it.

## Docker

```bash
docker build -t paygate-bot .
docker run --env-file .env --restart unless-stopped paygate-bot
```

## Tests

```bash
pytest
```

Unit tests use `httpx.MockTransport`; no Telegram and no backend are needed.
