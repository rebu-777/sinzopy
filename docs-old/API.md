# API Reference (all routes prefixed `/api`)

Auth: session cookie `pg_session` (set by login). Mutating requests must send `X-CSRF-Token: <pg_csrf cookie>`.
Errors: `{"detail": "..."}` with 400/401/403/404/409/423/429/502/503.

## Authentication
| Method | Path | Role | Notes |
|---|---|---|---|
| POST | /auth/login | public | `{username, password, mfa_code?}` → `{user}` or `{mfa_required:true}` |
| POST | /auth/logout | any | revokes session |
| GET | /auth/me | any | current user |
| POST | /auth/change-password | any | `{current_password, new_password}` |
| POST | /auth/mfa/setup · /auth/mfa/enable · /auth/mfa/disable | admin | TOTP enrolment |

## Pay-In
| POST | /payments/create | user | `{amount:"500.00"}` + header `Idempotency-Key` → `{transaction, pay_url}` |
|---|---|---|---|
| GET | /payments/config | any | min/max/step |
| GET | /payments | user: own · admin: all | `q, status, gateway_id, user_id, date_from, date_to, sort, order, page, page_size` |
| GET | /payments/{id} | owner/admin | transaction + status history |
| GET | /payments/{id}/status | owner/admin | re-verifies with the transaction's gateway |

## Payout (admin)
| POST | /admin/payouts/create | `Idempotency-Key`; `{beneficiary_id | beneficiary_name, account_no, ifsc, bank_name, mobile?}, amount, remarks?, reference?, save_beneficiary, confirm:true, password, mfa_code?}` |
|---|---|---|
| GET | /admin/payouts · /admin/payouts/{id} · /admin/payouts/{id}/status | list / detail / verify |
| GET/DELETE | /admin/beneficiaries[/{id}] | saved beneficiaries (masked) |

## Users (admin)
POST /admin/users · GET /admin/users · GET /admin/users/{id} · PATCH /admin/users/{id} · PATCH /admin/users/{id}/status `{status: ACTIVE|INACTIVE|SUSPENDED}` · POST /admin/users/{id}/reset-password

## Gateways (admin)
GET /admin/gateways (credentials come from `GATEWAY_<slot>_*` env secrets; no configure endpoint) · PATCH /admin/gateways/{id}/status `{enabled?, payin_enabled?, payout_enabled?}` · PATCH /admin/gateways/active `{gateway_id}` · POST /admin/gateways/{id}/test · GET /admin/webhook-events

## Dashboard, reports, settings (admin)
GET /admin/dashboard `date_from, date_to, tz` · GET /admin/reports `group=gateway|user` · GET /admin/transactions (pay-in + payout union, `type=PAYIN|PAYOUT`) · GET /admin/export `kind=payin|payout|all, fmt=csv|xlsx` + filters · GET /admin/audit-logs · GET/PATCH /admin/settings · GET /admin/sessions

## Webhooks (gateway → app)
POST /webhooks/gateway-1 · POST /webhooks/gateway-2 — signature-verified, replay-protected, ACK `success`.

## Status mapping (YLpay → app)
Pay-In: CREATED→INITIATED, PENDING/PAYING→PENDING, SUCCESS→SUCCESS, REJECTED/FAILED→FAILED, EXPIRED→EXPIRED, CLOSED→CANCELLED.
Payout: CREATED→INITIATED, PENDING/PAYING→PROCESSING, SUCCESS→SUCCESS, REJECTED/FAILED→FAILED, FAILED after SUCCESS→REVERSED.
