# Claude Code prompt: Telegram bot for PayGate + admin control panel

## How to run this in Claude Code

1. `cd "D:/BuildYour/upi-gateway-hub-emergent-files-coppied-from-emergent-web-vs-code-with-db-dump"` then run `claude`.
2. Either paste everything below the `---` line, or run: `claude "Read docs/TELEGRAM_BOT_PROMPT.md and implement it."`
3. Approve permissions phase by phase and review each diff against its phase checks.

---

You are working on PayGate, a centralized UPI Pay-In / Payout system.

- Backend: FastAPI + MongoDB (motor) in `./backend`. Frontend: React (CRA + craco + Tailwind + shadcn/ui) in `./frontend`.
- Read first, in this order: `README.md` (repo root), `backend/server.py`, `backend/core.py`, `backend/auth.py`, `backend/payments.py`, `backend/transactions.py`, `backend/admin.py`, `docs/API.md`, `docs/DATABASE.md`. Skim `backend/gateways.py` only where Pay-In responses are shaped.
- Work in four phases. After each phase run its checks, then commit on branch `feature/telegram-bot` (see Phase 0).
- If a path, command or file mentioned below does not match what you see in the repo, STOP and report the mismatch to the user. Do not guess or silently substitute.

## Repo facts (verified against this checkout - trust these over guesses)

- Repo root is the current directory. Run commands from the repo root unless a `cd` is shown. Shell is bash (Git Bash on Windows) - use forward slashes.
- Backend venv: `backend/venv` (Python 3.12; `backend/venv/Scripts/python` on Windows, `backend/venv/bin/python` on Linux). Use it for all backend and mock commands, e.g. `backend/venv/Scripts/python -m pytest`.
- The backend needs the MongoDB from `backend/.env` (`MONGO_URL`). Verify it is reachable before starting the server; if it is not, stop and ask the user instead of guessing a fix.
- Backend tests are INTEGRATION tests against a running backend (`backend/tests/conftest.py`). Export `REACT_APP_BACKEND_URL=http://127.0.0.1:8001` AND `ADMIN_USERNAME`/`ADMIN_PASSWORD` in the shell first (without the URL conftest tries to open `/app/frontend/.env` and fails; without admin credentials every test SKIPS). `backend/pytest.ini` fixes `-n 2 --dist loadscope` - do NOT modify `addopts`. Bot backend unit tests that need no server go in their own file and run with `pytest -n 0 <file>`.
- Mock gateway: from the REPO ROOT, `backend/venv/Scripts/python tests/mock_ylpay.py` (listens on 127.0.0.1:8765). Its `sys.path.insert(0, "/app/backend")` assumes a Docker layout - if `/app/backend` does not exist locally, point it at your checkout temporarily (do not commit that change). It returns `payee_upi: "test@upi"` and a `payUrl`. Settle an order: `POST http://127.0.0.1:8765/__test/settle {"merchantOrderNo": "...", "status": "SUCCESS"}`. The local mock only works when `APP_ENV != production` - export `APP_ENV=development` for mock runs (`.env` values do not override shell exports).
- `backend/.env` already exists with real secrets, and `frontend/.env` exists. NEVER edit either - only `backend/.env.example`. For local runs export extra variables in the shell (`export BOT_API_KEY=devkey ...`); `load_dotenv` does not override shell values.
- Frontend build: `cd frontend && npm run build` (craco). `npm`/`node` are installed and `frontend/node_modules` is present. Dev server: `npm start`.
- Admin pages live in `frontend/src/pages/admin` (e.g. `Gateways.jsx`, `Settings.jsx`, `AuditLogs.jsx`); routes in `frontend/src/App.js`; nav groups in `frontend/src/components/AdminLayout.jsx`; the HTTP client is `frontend/src/lib/api.js` (axios, `withCredentials`, auto `X-CSRF-Token` captured from the login response) - use it instead of raw axios.
- Routers are registered in `backend/server.py`; Mongo indexes live in the `INDEXES` dict there; settings are seeded in `seed()`. Helpers (`serialize`, `money_str`, `d128`, `audit`, `rate_limit`, `get_settings`) live in `backend/core.py`.
- NEVER point tests, the mock gateway, or the bot at the production site. Always use `http://127.0.0.1:8001` for the backend and `http://127.0.0.1:8765` for the mock. If an env var already contains a public URL, override it in the shell for the session.

## Verified API behavior you must build on

- `POST /api/payments/create` - login required (`require_approved`, so any APPROVED user with role `user`, admin or not), optional `gateway_id`, required header `Idempotency-Key` (8-100 chars), rate limit 10/min per user, enforces `payin_min`/`payin_max`. Returns `{transaction, pay_url, duplicate}` - there is NO top-level `payee_upi`. Always read the UPI from `transaction.payee_upi` (stored on the transaction; visible to normal users). `pay_url` is always present on success (if the gateway returns none the API raises 502). Without `gateway_id` the web app's active gateway is used (`active_gateway()`) - the bot must NOT rely on that. Gateway not ready -> 503 "This payment option is currently unavailable."
- `GET /api/payments/config` - `{payin_min, payin_max, payin_step, currency, gateways: [{id, name}]}` where gateways come from `transactions.payin_gateways()` (ready for Pay-In). Name is `user_label or name`.
- `GET /api/payments/{txn_id}/status` - login + ownership check, refreshes from the gateway, rate limit 30/min per user. The path parameter is the transaction `id` (Mongo `_id`), NOT the human `order_id`. A non-admin bot account can only read its OWN transactions.
- `GET /api/payments?q=<value>` - the filter `q` matches `order_id`, `_id`, `utr`, `gateway_order_no` and more (`queries.py::txn_filter`); use it to resolve an `order_id` to a transaction `id`.
- `POST /api/auth/login` - returns `{user, csrf_token, token}`. `csrf_token` is ALWAYS returned; `token` (JWT) is returned only when `APP_ENV != production`. The session cookie is `Secure` ALWAYS (`auth.py::_set_cookies`), so a plain-http client never receives it back: in production (https) use the cookie jar + `X-CSRF-Token` header on every POST/PATCH; on local http use `Authorization: Bearer <token>` instead (bearer clients skip CSRF - see `_check_csrf`). Login succeeds for PENDING_APPROVAL accounts, but `create` then returns 403 "Your account is waiting for administrator approval." Session lifetime: 12 h for `user`, 8 h for `admin`. If the account has MFA enabled, login returns `{"mfa_required": true}` - the bot account must have MFA disabled.
- `payin_out(txn, admin=False)` hides `gateway_status`, `merchant_fee`, `gateway_order_no`, `last_check_error`, `amount_mismatch`, `gateway_amount`, `gateway_response`, `idempotency_key` from normal users. The bot sees what a normal user sees.

## Hard constraints

- Do NOT modify existing payment, gateway, webhook, reconciler or payout logic. Reuse `POST /api/payments/create` for order creation.
- Do NOT create a second settings document. Bot config lives inside the existing `system_settings` document `{_id: "global"}`.
- Bot gateway selection is `bot_active_gateway_id`, fully separate from the web app's `active_gateway_id`. Never read or write `active_gateway_id` from bot code.
- Money is `Decimal128`, 2 dp; timestamps UTC (`now()` from `core.py`).
- The bot's PayGate account is an admin-created, APPROVED `user` with MFA disabled. Only approved users can create Pay-In orders.
- If `bot_enabled` is false, or the Telegram user/chat is not allowed, the bot stays SILENT (no reply, no error message).
- Audit every admin change with the existing `audit()` helper.

## Phase 0 - Setup (do this first)

1. `git status` - the repo has uncommitted changes that are NOT yours (e.g. `M backend/requirements.txt`, untracked `.claude_state.md`). Leave them alone; never `git checkout`/`reset` them.
2. `git switch -c feature/telegram-bot` (keeps the working tree as is).
3. Start MongoDB if needed, then start the backend: `cd backend && venv/Scripts/python -m uvicorn server:app --host 0.0.0.0 --port 8001`.
4. In another shell export `REACT_APP_BACKEND_URL=http://127.0.0.1:8001 ADMIN_USERNAME=... ADMIN_PASSWORD=...` and run the test baseline: `cd backend && venv/Scripts/python -m pytest tests`. Record pass/skip counts - every later phase must match this baseline.

## Phase 1 - Backend

Create `backend/bot.py` (APIRouter) and register it in `backend/server.py` (`from bot import router as bot_router`, add `bot_router` to the `for r in (...)` tuple).

### 1.1 Settings fields (extend existing `system_settings`, seed in `server.py::seed()` with `$setOnInsert`)

| field | type | default |
|---|---|---|
| `bot_enabled` | bool | `false` |
| `bot_active_gateway_id` | str or null | null |
| `bot_default_gateway_id` | str or null | null |
| `bot_allowed_user_ids` | list[str] | `[]` |
| `bot_allowed_chat_ids` | list[str] | `[]` (empty = all groups) |
| `bot_poll_seconds` | int | 30 |
| `bot_last_seen_at` | datetime or null | null (written by the bot on each config poll) |

A gateway id is valid only if `_payin_ready(gw)` (`backend/transactions.py`: integrated, enabled, payin_enabled, credentials). Reuse it.

### 1.2 Admin endpoints (`/api/admin/bot`, `require_admin`)

- `GET /api/admin/bot/config` - bot config block plus `bot_online` (true if `bot_last_seen_at` is within 2 x `bot_poll_seconds` of now).
- `PATCH /api/admin/bot/config` - partial update of the fields above. Validate gateway ids with `_payin_ready`. Audit `bot.config.update` with changed keys and old -> new values.
- `GET /api/admin/bot/logs` - paginated `bot_logs`, filters `q`, `chat_id`, `result`, `date_from`, `date_to` (follow `admin.py::audit_logs`).
- `GET /api/admin/bot/logs/export` - CSV export (follow `admin.py::export`).
- `POST /api/admin/bot/test` - body `{chat_id, message}`. Sends via `https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/sendMessage` (httpx, timeout 15 s) if the env var is set; otherwise 400 "Telegram bot token is not configured on the server". Audit the action and return the Telegram API result or its error description.

### 1.3 Bot-facing endpoints (`/api/bot`)

Auth: header `X-Bot-Key` compared with `hmac.compare_digest` against env `BOT_API_KEY`. Missing/wrong -> 401. Use the existing `rate_limit`.

- `GET /api/bot/config` - `{enabled, active_gateway_id, default_gateway_id, allowed_user_ids, allowed_chat_ids, poll_seconds, payin_min, payin_max, gateways: [{id, name}]}` where `gateways` comes from `transactions.payin_gateways()` and name is `user_label or name`. Update `bot_last_seen_at`. Always return config (with `enabled: false`) so the bot can idle.
- `POST /api/bot/log` - insert one record into `bot_logs`; validate `result` against the allowed set.

Order creation stays on the existing user endpoint; `bot.py` must not duplicate it.

### 1.4 `bot_logs` collection

```
{_id, chat_id, chat_title, telegram_user_id, telegram_username,
 command, order_id, txn_id, amount, gateway_id,
 result: "CREATED" | "SUCCESS" | "FAILED" | "ERROR" | "REJECTED",
 error, created_at}
```

Add to the `INDEXES` dict in `server.py`: `created_at: -1`, `chat_id`, `result`.

### 1.5 Environment

Add to `backend/.env.example`: `BOT_API_KEY=`, `TELEGRAM_BOT_TOKEN=` (optional, only for the admin test message). Locally export them in the shell instead of editing `backend/.env`.

### Phase 1 checks (must all pass)

- `cd backend && venv/Scripts/python -m pytest tests` gives the same pass/skip result as the Phase 0 baseline.
- `export BOT_API_KEY=devkey` before starting the backend; then `curl -s http://127.0.0.1:8001/api/bot/config -H "X-Bot-Key: $BOT_API_KEY"` returns JSON; without the header it returns 401.
- `PATCH /api/admin/bot/config` (admin session + CSRF header, or bearer token) toggles `bot_enabled` and writes an `admin_audit_logs` entry.
- `PATCH` with a non-ready gateway id returns 400.
- Commit: `git add -A && git commit -m "bot backend: settings, admin + bot API, logs"`.

## Phase 2 - Frontend admin page

Add `frontend/src/pages/admin/Bot.jsx`, import it in `App.js` next to the other admin pages, add `<Route path="/admin/bot" element={<Bot />} />` inside the admin `Guard` block (next to `/admin/audit`), and add a nav entry `{ to: "/admin/bot", label: "Telegram Bot", icon: Bot }` (import the `Bot` icon from `lucide-react`) to the "Administration" group in `AdminLayout.jsx`. Follow `AuditLogs.jsx` / `Settings.jsx` patterns.

- Toggle `bot_enabled`.
- Dropdowns: bot active gateway and bot default gateway (only ready gateways; fetch them from `GET /api/admin/gateways`, same as `Gateways.jsx`, and filter on `integrated && enabled && payin_enabled && configured`).
- Editable chip/tag lists: allowed Telegram user ids, allowed chat ids (empty = all groups).
- Number input: `bot_poll_seconds`.
- Status badge: "Online" (green) / "Offline" (gray) from `bot_online`; reuse `StatusBadge` from `src/components/StatusBadge.jsx` where it fits.
- "Send test message" (chat id + text) calling `POST /api/admin/bot/test`.
- Log table: time, group, user, command, amount, gateway, result, order id (link to `/admin/transactions` when txn exists), error. Filters and CSV export.
- Use `usePaged` from `src/components/TxnFilters.jsx` for the log table (pattern: `AuditLogs.jsx`).
- Use `src/lib/api.js` - CSRF is handled automatically.

### Phase 2 checks (must all pass)

- `cd frontend && npm run build` succeeds.
- With the backend running: the toggle persists after reload; insert a test record (`curl -X POST http://127.0.0.1:8001/api/bot/log -H "X-Bot-Key: $BOT_API_KEY" -H "Content-Type: application/json" -d '{"chat_id":"-100123","chat_title":"Test","telegram_user_id":"1","command":"/create-order","result":"CREATED","amount":"100.00"}'`) and confirm it appears in the log table and in the CSV export.
- Commit: `git commit -m "admin: Telegram bot control page"`.

## Phase 3 - Bot service (`./telegram-bot`)

Check `python --version` first (needs 3.10+). Dependencies only: `python-telegram-bot>=20`, `httpx`, `python-dotenv`, `pytest`, `pytest-asyncio` (dev), in `telegram-bot/requirements.txt`.

Commands (group chats):

- `/create-order` - asks "Amount?" -> validate against `payin_min`/`payin_max` -> asks "Gateway?" (inline buttons: each ready gateway + "Default") -> creates the order -> replies:
  - if `transaction.payee_upi`: `Order <order_id> created. Amount: Rs <amount>. Pay to UPI: <payee_upi>`
  - if no `payee_upi`: `Direct UPI is not supported by this gateway. Use this payment link instead: <pay_url>` - never show an empty UPI.
- `/status <order_id_or_txn_id>` - resolve the argument: first the in-memory map order_id -> txn id, then try it as a txn id via `GET /api/payments/{txn_id}/status`, then resolve via `GET /api/payments?q=<value>&page_size=1` and call the status endpoint with that transaction's `id`. The status path parameter is the transaction `id`, NOT the human `order_id`.
- `/help`.

Auth (verified flow):

- `POST /api/auth/login` with `BOT_USERNAME`/`BOT_PASSWORD`. Keep an httpx cookie jar AND store `csrf_token` and `token`. If `token` is present (non-production), send `Authorization: Bearer <token>` on all calls (no CSRF needed). Otherwise (production, https) send the cookies and `X-CSRF-Token: <csrf_token>` on every POST/PATCH.
- The bot account must have MFA DISABLED - document this in the bot README.
- On 401: re-login once (user sessions last 12 h). On 403 "waiting for administrator approval": reply "Payment creation is not available for this account." and log `REJECTED`.

Behavior:

- Config from `GET /api/bot/config` on start and every `poll_seconds`; apply `bot_enabled`, allowed ids immediately without restart.
- Order creation ALWAYS passes the gateway: `bot_active_gateway_id`, or the user's pick, or `bot_default_gateway_id` as last fallback. Never omit `gateway_id`.
- Pending conversation state keyed by `chat_id` (dict), never global. Parallel groups must not interfere.
- After creating: poll `GET /api/payments/{transaction.id}/status` (the `id` from the create response's `transaction`), respecting the 30/min per-user limit (all orders share ONE bot account). With n orders watched keep total polls under 25/min: interval = max(5, ceil(60 * n / 25)) seconds, back off on 429. Stop after 10 minutes with "Still pending - use /status <order_id>".
- On terminal state post in the SAME group: result, amount, the UPI/payee it was paid to, UTR if present.
- One bot token, any number of groups. Fully async; no blocking HTTP in handlers.
- Fresh `uuid4` `Idempotency-Key` per order; reuse the key when retrying the same pending order.
- Error mapping: 400 -> "Not supported: " + backend message; 403 -> backend message; 502 -> backend message; 503 -> "This payment option is currently unavailable."; 429 -> back off, retry once; network error -> retry 3x with backoff.
- Log every command and outcome via `POST /api/bot/log`.
- `.env`: `BOT_TOKEN`, `PAYGATE_BASE_URL`, `BOT_API_KEY`, `BOT_USERNAME`, `BOT_PASSWORD`.
- `systemd` unit file, `Dockerfile`, short `README.md`.

### Phase 3 checks (must all pass)

- Unit tests with `httpx.MockTransport` (no real Telegram, no backend): amount parsing, gateway selection, error mapping, "no payee_upi" message.
- Against local backend + mock gateway: create an order through the bot code path, settle it, confirm the status message includes amount and UTR.
- Commit: `git commit -m "telegram bot service"`.

## Phase 4 - Final verification (definition of done)

- `cd backend && venv/Scripts/python -m pytest tests` - same baseline as Phase 0.
- `cd frontend && npm run build`.
- `cd telegram-bot && pytest`.
- Manual end-to-end. Start the backend with:
  `export APP_ENV=development ALLOW_LOCAL_MOCK_GATEWAY=1 GATEWAY_1_BASE_URL=http://127.0.0.1:8765 GATEWAY_1_MERCHANT_NO=TESTMERCHANT GATEWAY_1_API_KEY=TESTKEY`
  and run `backend/venv/Scripts/python tests/mock_ylpay.py` from the repo root. Create an order, settle it, confirm the UPI is shown and the success message is posted.
- Concurrency: two simulated chats create orders simultaneously; each gets its own result.
- Write a short summary of files changed and deploy steps (bot service on the VPS next to the backend, systemd units for both).
