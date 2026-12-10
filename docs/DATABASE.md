# Database (MongoDB)

The platform runs MongoDB (the original brief suggested PostgreSQL). Equivalent guarantees are implemented:
UUID string `_id`s, exact `Decimal128` money, explicit `currency` (INR), UTC timestamps, unique indexes for
order IDs / gateway references / idempotency keys / webhook nonces, conditional (compare-and-set) status updates.
Indexes are created idempotently on every start (`server.py: INDEXES`) — this is the migration mechanism.

| Collection | Key fields |
|---|---|
| users | _id, full_name, username (uq), email (uq), mobile, role (admin/user), status, password_hash, must_change_password, mfa_enabled, mfa_secret_enc, failed_logins, locked_until, created_at, updated_at, last_login_at |
| sessions (admin & user sessions) | _id (=JWT jti), user_id, role, ip, user_agent, created_at, expires_at (TTL), revoked |
| payment_gateways (+ encrypted credentials) | _id gateway_1/2, slot, provider, name, integrated, enabled, payin_enabled, payout_enabled, credentials_enc{merchant_no, api_key, base_url, proxy_url}, api_status, last_check_at, last_success_at, last_error, webhook_path |
| system_settings | _id "global", active_gateway_id, payin_min/max/step, payout_min/max, payout_daily_limit, public_base_url |
| payin_transactions | _id, order_id (uq), user_id, username, amount, currency, gateway_id, gateway_name, payment_method, status, gateway_order_no (uq per gateway), gateway_status, utr, pay_url, merchant_fee, idempotency_key (uq per user), gateway_response, created_at, updated_at, last_checked_at |
| payout_transactions | _id, order_id (uq), idempotency_key (uq), beneficiary_*, account_no_enc, account_masked, account_hash, ifsc, bank_name, amount, currency, remarks, reference, gateway_*, status, utr, merchant_fee, freeze_amount, created_by |
| beneficiaries | _id, name, account_no_enc, account_masked, account_hash, ifsc, bank_name, mobile, active |
| webhook_events | _id, gateway_id, nonce, dedupe_key (uq), raw_body, payload, signature_valid, processed, result, received_at |
| transaction_status_history | txn_type, txn_id, from_status, to_status, gateway_status, source (api_create/status_check/webhook/reconcile), note, created_at |
| admin_audit_logs | actor_id, actor_username, actor_role, action, target_type, target_id, details, ip, created_at |

Roles are a field on `users` (admin, user). There are no wallet or balance collections.
