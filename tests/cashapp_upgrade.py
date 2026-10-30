"""Cash App confirmation unlocks the plan that was checked out, and the right pool."""
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("APP_URL", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["SIGNUP_GLOBAL_PER_10MIN"] = "100"
os.environ["SIGNUP_GLOBAL_PER_HOUR"] = "100"
os.environ["SIGNUP_IP_PER_10MIN"] = "20"

import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    code = "DAED-PLUS-9-AB"
    plus_note = "Alex sent you $4.00 for %s. Your Cash App balance is $20.00" % code
    check("a $4 receipt with a $20 balance stays Plus", main.cashapp_plan_from_receipt(plus_note, code, "plus", 4) == "plus")
    check("that same $4 receipt does not buy Premium", main.cashapp_plan_from_receipt(plus_note, code, "premium", 8) is None)
    check("the paid amount is $4, not the balance", main.cashapp_paid_amount(plus_note) == 4.0)
    premium_note = "Alex sent you $8.00 for %s. Balance $3.00" % code
    check("an $8 receipt confirms Premium", main.cashapp_plan_from_receipt(premium_note, code, "premium", 8) == "premium")
    check("a receipt without the code does not confirm", main.cashapp_plan_from_receipt("Alex sent you $8.00", code, "premium", 8) is None)

    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run the Cash App test against a non-sqlite database.")

    receipt = {"body": ""}

    def fake_imap(payment_code, expected_plan, min_dollars):
        return main.cashapp_plan_from_receipt(receipt["body"].replace("{code}", payment_code), payment_code, expected_plan, min_dollars)

    main.check_imap_for_cashapp_receipt = fake_imap
    main.CASHAPP_TAG = "DaedalusTest"
    main.EMAIL_USER = "receipts@example.com"
    main.EMAIL_APP_PASSWORD = "test-password"

    with TestClient(main.app) as client:
        home = client.get("/")
        check("home explains Cash App and how to report a problem", home.status_code == 200 and "Report a problem" in home.text and "buxai@astrovect.online" in home.text and 'id="welcome-modal"' in home.text and 'id="cashapp-next"' in home.text)
        for path in ("/terms", "/privacy", "/refund"):
            page = client.get(path)
            check(path + " has no placeholder", page.status_code == 200 and "[PLACEHOLDER:" not in page.text and "buxai@astrovect.online" in page.text)

        ip = {"X-Forwarded-For": "203.0.113.40"}
        created = client.post("/register", data={"email": "plus@gmail.com", "password": "secret12", "display_name": "Plus", "agreed": "yes"}, headers=ip)
        body = created.json()
        check("signup is ready for a first welcome", created.status_code == 200 and body.get("welcome_seen") is False, str(body)[:240])
        token = body["token"]
        headers = {"Authorization": "Bearer " + token}

        checkout = client.post("/create-checkout", data={"plan": "plus"}, headers=headers)
        paid = checkout.json()
        check("Plus checkout is $4", checkout.status_code == 200 and paid.get("amount") == 4 and str(paid.get("code", "")).startswith("DAED-PLUS-") and paid.get("plan") == "plus", str(paid)[:240])
        receipt["body"] = "Alex sent you $4.00 for {code}. Your Cash App balance is $80.00"
        verified = client.post("/verify-cashapp", headers=headers)
        upgraded = verified.json()
        check("Plus payment unlocks Plus, not Premium", verified.status_code == 200 and upgraded.get("verified") is True and upgraded.get("plan") == "plus", str(upgraded)[:300])
        check("Plus days are about a month", 28 <= int(upgraded.get("days_left") or 0) <= 31, str(upgraded.get("days_left")))
        usage = upgraded.get("usage") or {}
        check("Plus weekly pool applies", usage.get("plan") == "plus" and usage.get("unlimited") is False and usage.get("period") == "week" and usage.get("limit") == main.PLUS_WEEKLY_LIMIT and usage.get("remaining") == main.PLUS_WEEKLY_LIMIT, str(usage)[:300])
        me = client.get("/me", headers=headers).json()
        allowed = me.get("allowed_models") or []
        check("Plus can use 1.1 and not 1.2", "daedalus-1.1" in allowed and "daedalus-1.2" not in allowed, str(allowed))
        seen = client.post("/welcome-seen", headers=headers)
        again = client.get("/me", headers=headers).json()
        check("welcome is once per account", seen.status_code == 200 and seen.json().get("welcome_seen") is True and again.get("welcome_seen") is True)

        premium_ip = {"X-Forwarded-For": "203.0.113.41"}
        premium_user = client.post("/register", data={"email": "prem@gmail.com", "password": "secret12", "display_name": "Prem", "agreed": "yes"}, headers=premium_ip)
        prem_headers = {"Authorization": "Bearer " + premium_user.json()["token"]}
        prem_checkout = client.post("/create-checkout", data={"plan": "premium"}, headers=prem_headers)
        prem_paid = prem_checkout.json()
        check("Premium first-month checkout is $4.50", prem_checkout.status_code == 200 and float(prem_paid.get("amount") or 0) == 4.5 and "PREMI" in str(prem_paid.get("code")), str(prem_paid)[:240])
        receipt["body"] = "Alex sent you $4.00 for {code}. Available balance $80.00"
        short = client.post("/verify-cashapp", headers=prem_headers).json()
        still = client.get("/me", headers=prem_headers).json()
        check("a $4 receipt does not unlock Premium", short.get("verified") is not True and still.get("plan") == "free", str(short)[:240])
        receipt["body"] = "Alex ($AlexPay) sent you $4.50 for {code}. Balance $3.00"
        full = client.post("/verify-cashapp", headers=prem_headers).json()
        check("a $4.50 intro receipt unlocks unlimited Premium", full.get("verified") is True and full.get("plan") == "premium" and (full.get("usage") or {}).get("unlimited") is True, str(full)[:300])
        prem_me = client.get("/me", headers=prem_headers).json()
        check("Premium includes 1.2", "daedalus-1.2" in (prem_me.get("allowed_models") or []), str(prem_me.get("allowed_models")))

        up_ip = {"X-Forwarded-For": "203.0.113.42"}
        up_user = client.post("/register", data={"email": "upgrade@gmail.com", "password": "secret12", "display_name": "Up", "agreed": "yes"}, headers=up_ip)
        up_headers = {"Authorization": "Bearer " + up_user.json()["token"]}
        db = main.SessionLocal()
        try:
            row = db.query(main.User).filter(main.User.email == "upgrade@gmail.com").one()
            row.plan = "plus"
            row.plan_expires_at = datetime.now(timezone.utc) + timedelta(days=12)
            db.commit()
        finally:
            db.close()
        up_checkout = client.post("/create-checkout", data={"plan": "premium"}, headers=up_headers)
        up_paid = up_checkout.json()
        check("an active Plus member pays $4 to move to Premium", up_checkout.status_code == 200 and up_paid.get("amount") == 4 and up_paid.get("is_prorated_upgrade") is True and "UPG4" in str(up_paid.get("code")), str(up_paid)[:240])
        receipt["body"] = "Alex sent you $4.00 for {code}. Balance $50.00"
        moved = client.post("/verify-cashapp", headers=up_headers).json()
        check("the $4 upgrade unlocks Premium without adding a new month", moved.get("verified") is True and moved.get("plan") == "premium" and 1 <= int(moved.get("days_left") or 0) <= 14 and (moved.get("usage") or {}).get("unlimited") is True, str(moved)[:300])


if __name__ == "__main__":
    main_check()
    print("ALL PASS")
