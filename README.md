# PayGate — Centralized Pay-In & Payout Management

Admin-controlled UPI Pay-In and bank Payout system. FastAPI + MongoDB backend, React (CRA + Tailwind + shadcn/ui) frontend.
No wallets, no balances: every Pay-In and Payout is an independent, gateway-verified transaction.

## Architecture
```
React (admin console + user pay page)  ──HTTPS──►  FastAPI /api  ──►  MongoDB
                                                      │
                                   Gateway abstraction (backend/gateways.py)
                                     ├─ gateway_1: YLpay (MerchantCenter Open API v2) — Pay-In UPI, Payout BANK
                                     └─ gateway_2: slot reserved (integration pending documentation)
Gateway ──signed webhook──► /api/webhooks/gateway-1 | gateway-2
Background reconciler (every 60 s) re-queries all open transactions with their own gateway.
```
| File | Purpose |
|---|---|
| `backend/server.py` | App, indexes ("migrations"), seed (gateways, settings, first admin), reconciler startup |
| `backend/core.py` | DB, money (Decimal128), encryption (Fernet), audit log, status history, rate limiting |
| `backend/auth.py` | Login/logout/me/change-password, sessions, CSRF, admin TOTP MFA, role guards |
| `backend/gateways.py` | `PaymentGateway` interface + `YLPayGateway` (signing, pay-in, payout, status, webhook verify, balance) |
| `backend/transactions.py` | Active-gateway resolution (no silent fallback), verified status transitions, reconciliation |
| `backend/payments.py` | Pay-In APIs (user) + webhooks |
| `backend/payouts.py` | Admin-only payouts, beneficiaries |
| `backend/admin.py` | Users, gateways, settings, dashboard, reports, all-transactions, CSV/XLSX export, audit logs |
| `tests/mock_ylpay.py` | **TEST-ONLY** local YLpay stand-in that validates signatures and pushes signed webhooks |

## Security model
- Passwords: bcrypt (12 rounds). Account locked 15 min after 5 failed logins. Rate limits on login, pay-in, payout and status endpoints.
- Sessions: HS256 JWT in an `HttpOnly; Secure; SameSite=Lax` cookie backed by a revocable server-side `sessions` record. Suspending/deactivating a user revokes all sessions immediately.
- CSRF: double-submit token (`pg_csrf` cookie ⇄ `X-CSRF-Token` header) on every state-changing request.
- Roles enforced server-side on every route (`require_admin` / `require_user`). Users only see their own Pay-Ins; gateway internals are stripped from user responses.
- Admin MFA (TOTP). When enabled it is required at login **and** for every payout. Payouts also require password re-entry, explicit confirmation, an `Idempotency-Key`, per-txn/daily limits and a 5-minute duplicate guard.
- Gateway credentials are never stored in the database or code: they are read from environment secrets `GATEWAY_<slot>_MERCHANT_NO`, `GATEWAY_<slot>_API_KEY`, `GATEWAY_<slot>_BASE_URL` (optional `GATEWAY_<slot>_PROXY_URL`). Beneficiary account numbers are Fernet-encrypted at rest.
- Webhooks: HMAC-SHA256 v2 signature, merchant check, ±300 s timestamp window, nonce replay protection (unique index), amount/currency cross-check. Browser redirects are never treated as proof of payment.
- Money stored as `Decimal128` (2 dp); all timestamps UTC.

## Development setup
```
cd backend && pip install -r requirements.txt && cp .env.example .env   # fill values
uvicorn server:app --host 0.0.0.0 --port 8001 --reload
cd frontend && yarn install && yarn start                                # REACT_APP_BACKEND_URL=<backend origin>
pytest backend/tests                                                     # signing unit tests
```
First start seeds the admin from `ADMIN_USERNAME / ADMIN_EMAIL / ADMIN_PASSWORD` (only if missing — never overwritten).

### Testing the gateway flow without real money
`python tests/mock_ylpay.py`, then set `ALLOW_LOCAL_MOCK_GATEWAY=1`, `GATEWAY_1_BASE_URL=http://127.0.0.1:8765`, `GATEWAY_1_MERCHANT_NO=TESTMERCHANT`, `GATEWAY_1_API_KEY=TESTKEY` in the local environment only
(http/localhost is accepted only when `APP_ENV != production`). `POST http://127.0.0.1:8765/__test/settle {"merchantOrderNo": "...", "status": "SUCCESS"}` pushes a signed webhook.

## Going live with YLpay
1. YLpay merchant back-office: generate the API Key; get Merchant No and the platform Base URL.
2. **IP whitelist**: YLpay rejects calls from unregistered IPs. Register the production server's fixed public egress IP, or set the gateway's *Outbound proxy URL* to a proxy on an already-whitelisted host (e.g. 107.173.250.180 / 43.205.131.254).
3. Set the `GATEWAY_1_*` environment secrets on the server, restart → Admin → Gateway Management → Test connection (balance API) → Enable → select as Active.
4. Admin → System Settings → *Public application URL* = your HTTPS domain (used for `notifyUrl` `<url>/api/webhooks/gateway-1` and `returnUrl`).
5. YLpay payouts are BANK only (UPI payouts are not yet opened by the provider).

## Production deployment (Linux)
- `APP_ENV=production` (disables localhost gateway URLs and the token echo in the login response); strong unique `JWT_SECRET` and `ENCRYPTION_KEY` (`python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`). **Back up `ENCRYPTION_KEY`** — without it stored credentials and beneficiary accounts cannot be decrypted.
- `gunicorn -k uvicorn.workers.UvicornWorker -w 1 server:app -b 0.0.0.0:8001` behind Nginx + TLS (Let's Encrypt). Route `/api` to the backend, everything else to the built frontend (`yarn build`).
- `CORS_ORIGINS` = your exact frontend origin. Keep server time NTP-synced (YLpay requires < 300 s skew).

## Backup & recovery
- Nightly: `mongodump --uri "$MONGO_URL" --db "$DB_NAME" --gzip --archive=/backups/paygate-$(date +%F).gz`; keep 30 days off-host.
- Restore: `mongorestore --uri "$MONGO_URL" --gzip --archive=<file> --nsInclude "$DB_NAME.*"`.
- Keep `.env` secrets in a secret manager. Transactions are never deleted; every status change is appended to `transaction_status_history`.
- Lost admin password: `python backend/scripts/reset_admin_password.py <username> <new-password>` on the server.

## Logging & monitoring
- Logs to stdout (`paygate.*`): gateway errors, rejected webhooks, amount mismatches, reconciler errors.
- `GET /api/health` for uptime checks. Alert on rejected webhooks (`webhook_events.signature_valid=false`), transactions stuck in INITIATED/PROCESSING > 1 h, gateway `api_status=ERROR`.

See `docs/API.md` and `docs/DATABASE.md`.
