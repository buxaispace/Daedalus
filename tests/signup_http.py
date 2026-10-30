"""Register, verify, login, and Cash App checkout still fit together."""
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
os.environ["SIGNUP_IP_PER_10MIN"] = "5"

import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run the signup HTTP test against a non-sqlite database.")
    with TestClient(main.app) as client:
        home = client.get("/")
        check("home renders", home.status_code == 200 and "Daedalus" in home.text)
        check("turnstile script stays off without keys", "challenges.cloudflare.com" not in home.text)
        privacy = client.get("/privacy")
        terms = client.get("/terms")
        check("privacy publishes the policy", privacy.status_code == 200 and "AstroVectAI" in privacy.text and "13" in privacy.text and "[PLACEHOLDER:" not in privacy.text and "Groq" not in privacy.text and "Render" not in privacy.text and "buxai@astrovect.online" in privacy.text)
        check("terms name AstroVectAI and have no placeholders", terms.status_code == 200 and "AstroVectAI" in terms.text and "[PLACEHOLDER:" not in terms.text and "OWNER LEGAL NAME" not in terms.text and "Groq" not in terms.text and "Stripe" not in terms.text and "Florida" in terms.text)
        check("signup agreement is on the page", "I'm 13 or older and agree to the" in home.text and 'id="auth-agree"' in home.text)

        ip = {"X-Forwarded-For": "203.0.113.10"}
        refused = client.post("/register", data={"email": "noagree@gmail.com", "password": "secret12", "display_name": "No"}, headers={"X-Forwarded-For": "203.0.113.11"})
        check("signup without agreement is rejected", refused.status_code == 400 and "13" in refused.json().get("error", ""))
        created = client.post("/register", data={"email": "sam@gmail.com", "password": "secret12", "display_name": "Sam", "agreed": "yes"}, headers=ip)
        body = created.json()
        check("ordinary signup still returns a session", created.status_code == 200 and body.get("token") and body.get("email_verified") is True, str(body)[:240])
        token = body["token"]
        login = client.post("/login", data={"email": "sam@gmail.com", "password": "secret12"})
        check("login still works", login.status_code == 200 and login.json().get("token"))
        bad_login = client.post("/login", data={"email": "sam@gmail.com", "password": "nope"})
        check("wrong password still rejected", bad_login.status_code == 401)

        blocked = client.post("/register", data={"email": "arizona-6c712625@gmail.com", "password": "secret12", "display_name": "Ari", "agreed": "yes"}, headers=ip)
        check("generated email rejected", blocked.status_code == 400 and "regular personal email" in blocked.json().get("error", ""))
        disposable = client.post("/register", data={"email": "bot@mailinator.com", "password": "secret12", "display_name": "Bot", "agreed": "yes"}, headers=ip)
        check("disposable email rejected", disposable.status_code == 400)
        slur = client.post("/register", data={"email": "person2@gmail.com", "password": "secret12", "display_name": "n1gg3r", "agreed": "yes"}, headers=ip)
        check("slur name rejected", slur.status_code == 400 and slur.json().get("error") == main.signup_guard.NAME_MESSAGE)
        renamed = client.post("/update-profile", data={"display_name": "n1gg3r"}, headers={"Authorization": "Bearer " + token})
        check("profile rename rejects a slur", renamed.status_code == 400)
        kept = client.post("/update-profile", data={"display_name": "Sam"}, headers={"Authorization": "Bearer " + token})
        check("ordinary rename still works", kept.status_code == 200 and kept.json().get("display_name") == "Sam")

        main.CASHAPP_TAG = "DaedalusTest"
        checkout = client.post("/create-checkout", data={"plan": "plus"}, headers={"Authorization": "Bearer " + token})
        paid = checkout.json()
        check("cash app checkout still issues a code", checkout.status_code == 200 and paid.get("amount") == 4 and str(paid.get("code", "")).startswith("DAED-PLUS-") and "cash.app" in paid.get("cashapp_url", ""), str(paid)[:240])
        waiting = client.post("/verify-cashapp", headers={"Authorization": "Bearer " + token})
        check("cash app verify route still answers", waiting.status_code == 400 and "error" in waiting.json())

        db = main.SessionLocal()
        try:
            old = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=3)
            legacy = main.User(email="legacy@gmail.com", password_hash=main.hash_password("secret12"), display_name="Legacy", plan="free", email_verified=False, verify_token="legacy-token")
            spam = main.User(email="oldspam@gmail.com", password_hash="hash", display_name="Spam", plan="free", email_verified=False, created_at=old)
            paid = main.User(email="paid@gmail.com", password_hash="hash", display_name="Paid", plan="plus", email_verified=False, created_at=old, plan_expires_at=old + timedelta(days=20))
            owner = main.User(email="buxsoftware@gmail.com", password_hash="hash", display_name="Owner", plan="free", email_verified=False, created_at=old)
            db.add_all([legacy, spam, paid, owner])
            db.commit()
            db.refresh(spam)
            db.add(main.UsageCounter(user_id=spam.id, period_key="d:old", units=2))
            db.add(main.McpConnection(user_id=spam.id, slug="demo", name="Demo", url="https://example.com/mcp"))
            db.commit()
            removed = main.purge_stale_unverified_users(db)
            emails = {row[0] for row in db.query(main.User.email).all()}
            usage_left = db.query(main.UsageCounter).filter(main.UsageCounter.user_id == spam.id).count()
            mcp_left = db.query(main.McpConnection).filter(main.McpConnection.user_id == spam.id).count()
        finally:
            db.close()
        check("stale unverified spam is removed with its extra rows", removed >= 1 and "oldspam@gmail.com" not in emails and usage_left == 0 and mcp_left == 0)
        check("paid and owner accounts are kept", "paid@gmail.com" in emails and "buxsoftware@gmail.com" in emails)
        legacy_page = client.get("/verify-email", params={"token": "legacy-token"})
        legacy_again = client.get("/verify-email", params={"done": "1"})
        legacy_login = client.post("/login", data={"email": "legacy@gmail.com", "password": "secret12"})
        check("older verification links still work", legacy_page.status_code == 200 and legacy_login.status_code == 200 and legacy_login.json().get("email_verified") is True)
        check("verify page still works after refresh", legacy_again.status_code == 200 and "verified" in legacy_again.text.lower())

        flood_ip = {"X-Forwarded-For": "203.0.113.50"}
        statuses = []
        for i in range(6):
            res = client.post("/register", data={"email": "flood%d@gmail.com" % i, "password": "secret12", "display_name": "Flood", "agreed": "yes"}, headers=flood_ip)
            statuses.append(res.status_code)
        check("sixth signup from one address is rate limited", statuses[:5] == [200, 200, 200, 200, 200] and statuses[5] == 429, str(statuses))

        main.RESEND_API_KEY = "re_test"
        main.APP_URL = "https://astrovect.online"
        sent = {"n": 0}

        async def fake_send(email_addr, email_token):
            sent["n"] += 1
            return True

        main.send_verify_email = fake_send
        created = client.post("/register", data={"email": "newperson@gmail.com", "password": "secret12", "display_name": "New", "agreed": "yes"}, headers={"X-Forwarded-For": "203.0.113.60"})
        created_body = created.json()
        check("signup still opens a session when email delivery is on", created.status_code == 200 and created_body.get("token") and created_body.get("needs_verification") is True, str(created_body)[:240])
        check("verification email is still sent", sent["n"] == 1 and created_body.get("email_sent") is True)
        after = client.post("/login", data={"email": "newperson@gmail.com", "password": "secret12"})
        check("new account can sign in immediately", after.status_code == 200 and after.json().get("token"))

        os.environ["TURNSTILE_SITE_KEY"] = "site-key"
        os.environ["TURNSTILE_SECRET_KEY"] = "secret-key"
        missing = client.post("/register", data={"email": "another@gmail.com", "password": "secret12", "display_name": "Ann", "agreed": "yes"}, headers={"X-Forwarded-For": "203.0.113.70"})
        check("signup waits for turnstile when keys are set", missing.status_code == 400 and missing.json().get("error") == main.signup_guard.TURNSTILE_MESSAGE)


if __name__ == "__main__":
    main_check()
    print("ALL PASS")
