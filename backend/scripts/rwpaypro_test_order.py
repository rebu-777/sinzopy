"""Create exactly one RWPayPro test order and print every identifier.

Standalone and self-contained: it does its own DSA-SHA1 signing, so it keeps
working even if the RWPayPro adapter is reverted out of the app. Nothing is
written to the app database.

Required env:
  RWPAYPRO_BASE_URL     API base URL, e.g. https://geopaypro.com
  RWPAYPRO_MERCHANT_NO  test merchant id, e.g. 103
  RWPAYPRO_SIGN_KEY     signing DSA private key (base64 PKCS8, 1024-bit)

Optional env:
  RWPAYPRO_ORDER_AMOUNT default 1
  RWPAYPRO_EMAIL        default rwpaypro.test@gmail.com
  RWPAYPRO_NAME         default "Test User"  (English, 5-20 chars)
  RWPAYPRO_PHONE        default 9000000001
  RWPAYPRO_NOTIFY_URL   default none

Usage:
  python backend/scripts/rwpaypro_test_order.py            # create one order
  python backend/scripts/rwpaypro_test_order.py --dry-run  # build+verify locally, send nothing
  python backend/scripts/rwpaypro_test_order.py --query TESTORD20261212143000
"""
import argparse
import base64
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization


def load_key(b64):
    try:
        return serialization.load_der_private_key(base64.b64decode(b64.strip()), None)
    except Exception:
        sys.exit("RWPAYPRO_SIGN_KEY is not a valid base64 PKCS8 DSA private key")


def sign(key, message):
    return base64.b64encode(key.sign(message.encode("utf-8"), hashes.SHA1())).decode()


def call(base, path, body):
    req = urllib.request.Request(base.rstrip("/") + path, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return json.loads(exc.read().decode("utf-8") or "{}")
    except urllib.error.URLError as exc:
        sys.exit(f"Cannot reach {base}: {exc.reason}")


def env(name, default=None):
    value = os.environ.get(name, default)
    if not value:
        sys.exit(f"Missing required env {name}")
    return value


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="build and verify the request locally, send nothing")
    ap.add_argument("--query", metavar="MERCHANT_ORDER_NO", help="only query the status of an earlier order")
    args = ap.parse_args()

    base = env("RWPAYPRO_BASE_URL")
    mid = env("RWPAYPRO_MERCHANT_NO")
    key = load_key(env("RWPAYPRO_SIGN_KEY"))
    mid_value = int(mid) if mid.isdigit() else mid

    if args.query:
        body = {"merchant_id": mid_value, "merchant_order_no": args.query,
                "sign": sign(key, f"{mid}{args.query}")}
        print(json.dumps(call(base, "/open/nax/payin/findByNo", body), indent=2, ensure_ascii=False))
        return

    order_no = "TESTORD" + time.strftime("%Y%m%d%H%M%S")
    amount = os.environ.get("RWPAYPRO_ORDER_AMOUNT", "1")
    nonce = secrets.token_hex(3)
    stamp = str(int(time.time() * 1000))
    message = f"{mid}{order_no}{amount}{nonce}{stamp}payin"
    body = {
        "merchant_id": mid_value, "merchant_order_no": order_no, "order_amount": amount,
        "email": os.environ.get("RWPAYPRO_EMAIL", "rwpaypro.test@gmail.com"),
        "name": os.environ.get("RWPAYPRO_NAME", "Test User"),
        "phone": os.environ.get("RWPAYPRO_PHONE", "9000000001"),
        "deeplink_switch": "1", "noncestr": nonce, "action": "payin", "timestamp": stamp,
        "sign": sign(key, message),
    }
    if os.environ.get("RWPAYPRO_NOTIFY_URL"):
        body["notify_url"] = os.environ["RWPAYPRO_NOTIFY_URL"]

    print("== request ==")
    print(json.dumps({**body, "sign": body["sign"][:16] + "..."}, indent=2, ensure_ascii=False))
    if args.dry_run:
        key.public_key().verify(base64.b64decode(body["sign"]), message.encode("utf-8"), hashes.SHA1())
        print("\nsignature verified locally against your key's public half. Nothing sent.")
        return

    out = call(base, "/open/nax/payin", body)
    print("\n== response ==")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    if str(out.get("code")) != "200":
        # on failure `data` is a plain string (the reason), not an object
        data = out.get("data")
        reason = data if isinstance(data, str) else (data or {}).get("data") if isinstance(data, dict) else str(data)
        print(f"\nOrder NOT created. Gateway reason: {reason or out.get('msg')}")
        print("Hints: signature/IP errors are ours; 'Policy configuration exception' usually means the "
              "amount is outside the channel's band or the channel needs a notify_url.")
        return
    data = out.get("data") or {}
    print("\n== identifiers ==")
    print("merchant_order_no :", data.get("merchant_order_no") or order_no)
    print("platform order_no :", data.get("order_no"))
    print("order_amount      :", data.get("order_amount"))
    print("pay_url (UPI)     :", data.get("pay_url"))
    print("pay_url_H5        :", data.get("pay_url_H5"))
    q = call(base, "/open/nax/payin/findByNo", {"merchant_id": mid_value, "merchant_order_no": order_no,
                                               "sign": sign(key, f"{mid}{order_no}")})
    print("\n== status query ==")
    print(json.dumps(q, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
