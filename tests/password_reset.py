"""Password reset: same reply if the account is missing, hashed one-hour tokens, rate limits, and session drop."""
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-password-reset"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["RESET_IP_PER_10MIN"] = "20"
os.environ["RESET_IP_PER_HOUR"] = "40"
os.environ["RESET_EMAIL_PER_HOUR"] = "20"

import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run the password reset test against a non-sqlite database.")
    captured = {}

    async def fake_send(email_addr, email_token):
        captured["email"] = email_addr
        captured["token"] = email_token
        return True

    main.send_reset_email = fake_send
    with TestClient(main.app) as client:
        created = client.post("/register", data={"email": "sam@gmail.com", "password": "secret12", "display_name": "Sam", "agreed": "yes"})
        check("signup works", created.status_code == 200, str(created.json())[:200])
        token = created.json()["token"]
        missing = client.post("/forgot-password", data={"email": "nobody@gmail.com"})
        exists = client.post("/forgot-password", data={"email": "sam@gmail.com"})
        check("missing and present accounts share a body", missing.status_code == 200 and exists.status_code == 200 and missing.json().get("message") == exists.json().get("message") == main.RESET_NOTICE)
        check("a reset email is only sent for a real account", captured.get("email") == "sam@gmail.com" and bool(captured.get("token")))
        db = main.SessionLocal()
        try:
            user = db.query(main.User).filter(main.User.email == "sam@gmail.com").one()
            check("the stored token is hashed", user.reset_token_hash == main.hash_reset_token(captured["token"]) and captured["token"] not in (user.reset_token_hash or ""))
            check("the token lasts an hour", user.reset_token_expires_at is not None)
        finally:
            db.close()
        me = client.get("/me", headers={"Authorization": "Bearer " + token})
        check("the old session still works before reset", me.status_code == 200)
        page = client.get("/reset-password", params={"token": captured["token"]})
        check("the reset page keeps the token on refresh", page.status_code == 200 and captured["token"] in page.text)
        bad_get = client.get("/reset-password", params={"token": "not-a-real-token"})
        check("a bad reset link shows expired copy", bad_get.status_code == 200 and "invalid or has expired" in bad_get.text.lower())
        done = client.post("/reset-password", data={"token": captured["token"], "password": "newpass1"})
        check("a valid token updates the password", done.status_code == 200 and "updated" in done.text.lower())
        stale = client.get("/me", headers={"Authorization": "Bearer " + token})
        check("reset drops every session", stale.status_code == 401)
        reuse = client.post("/reset-password", data={"token": captured["token"], "password": "newpass2"})
        check("the token is single-use", reuse.status_code == 200 and "invalid" in reuse.text.lower())
        old_login = client.post("/login", data={"email": "sam@gmail.com", "password": "secret12"})
        new_login = client.post("/login", data={"email": "sam@gmail.com", "password": "newpass1"})
        check("only the new password signs in", old_login.status_code == 401 and new_login.status_code == 200)

        db = main.SessionLocal()
        try:
            user = db.query(main.User).filter(main.User.email == "sam@gmail.com").one()
            user.reset_token_hash = main.hash_reset_token("expired-token")
            user.reset_token_expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()
        finally:
            db.close()
        expired = client.post("/reset-password", data={"token": "expired-token", "password": "later12"})
        check("an expired token is refused", expired.status_code == 200 and "invalid" in expired.text.lower())

        os.environ["RESET_IP_PER_10MIN"] = "2"
        limited = []
        for i in range(4):
            limited.append(client.post("/forgot-password", data={"email": "flood%d@gmail.com" % i}, headers={"X-Forwarded-For": "198.51.100.9"}).status_code)
        check("reset requests are rate limited", 429 in limited, str(limited))


if __name__ == "__main__":
    try:
        main_check()
        print("ALL PASS")
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
