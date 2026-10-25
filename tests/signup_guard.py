"""Signup flood guard: generated emails, disposable inboxes, slurs, and Neon-style rate limits."""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import signup_guard


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def test_emails():
    blocked = signup_guard.signup_block_reason
    check("attack address blocked", blocked("arizona-6c712625@gmail.com", "Ari") == "email")
    check("plus-tag bypass blocked", blocked("arizona-6c712625+tag@gmail.com", "Ari") == "email")
    check("unhyphenated hex tail blocked", blocked("arizona6c712625@gmail.com", "Ari") == "email")
    check("birthday hyphen allowed", blocked("alex-19850312@gmail.com", "Alex") is None)
    check("digit suffix allowed", blocked("alex12345678@gmail.com", "Alex") is None)
    check("ordinary gmail allowed", blocked("person@gmail.com", "Sam") is None)
    check("plus alias allowed", blocked("person+news@gmail.com", "Sam") is None)
    check("mailinator blocked", blocked("bot@mailinator.com", "Bot") == "email")
    check("mailinator subdomain blocked", blocked("bot@sub.mailinator.com", "Bot") == "email")
    check("yopmail blocked", blocked("bot@yopmail.com", "Bot") == "email")
    check("privacy relay allowed", blocked("hide@duck.com", "Sam") is None)
    check("scunthorpe allowed", blocked("scunthorpe@gmail.com", "Scunthorpe") is None)
    check("therapist allowed", blocked("therapist@gmail.com", "Pat") is None)
    check("spicy allowed", blocked("spicy@gmail.com", "Spicy") is None)
    check("jessica allowed", blocked("jessica@gmail.com", "Jessica") is None)
    check("snigger allowed", blocked("snigger@gmail.com", "Sam") is None)
    check("leet email blocked", blocked("n1gg3r@gmail.com", "Sam") == "email")
    check("dotted email blocked", blocked("n.i.g.g.e.r@gmail.com", "Sam") == "email")
    check("slur name blocked", blocked("person@gmail.com", "n1gg3r") == "name")
    check("ordinary name allowed", blocked("person@gmail.com", "Alex") is None)
    check("retardant allowed", blocked("person@gmail.com", "retardant") is None)
    check("empty name blocked", blocked("person@gmail.com", "  ") == "name")
    check("invalid email blocked", signup_guard.email_block_reason("not-an-email") == "email")


def test_client_ip():
    headers = {"X-Forwarded-For": "1.2.3.4, 10.0.0.8", "CF-Connecting-IP": "203.0.113.9"}
    check("cloudflare header wins", signup_guard.client_ip(headers, "127.0.0.1") == "203.0.113.9")
    check("last forwarded hop is used", signup_guard.client_ip({"X-Forwarded-For": "1.2.3.4, 10.0.0.8"}, "127.0.0.1") == "10.0.0.8")
    check("fallback host", signup_guard.client_ip({}, "127.0.0.1") == "127.0.0.1")
    key_a = signup_guard.ip_key("10.0.0.8", "secret")
    key_b = signup_guard.ip_key("10.0.0.9", "secret")
    check("ip keys differ", key_a != key_b and len(key_a) == 40)


def _session():
    engine = create_engine("sqlite:///:memory:")
    signup_guard.ensure_schema(engine)
    return sessionmaker(bind=engine)(), engine


def test_rate_limit():
    db, _engine = _session()
    now = datetime(2026, 10, 25, 3, 1, tzinfo=timezone.utc)
    allowed = 0
    last = None
    for _ in range(10):
        last = signup_guard.consume_signup(db, "same-ip", now)
        db.commit()
        if not last.blocked:
            allowed += 1
    check("one ip stops at 5 per 10 minutes", allowed == 5, str(allowed))
    check("extra retries are an ip block", last.blocked and last.scope == "ip")
    other = signup_guard.consume_signup(db, "someone-else", now)
    db.commit()
    check("one ip's retries do not lock everyone", other.blocked is False)
    later = signup_guard.consume_signup(db, "same-ip", now + timedelta(minutes=10))
    db.commit()
    check("next 10 minute window allows the ip again", later.blocked is False)

    # The same IP already used 6 of the hourly 8 (5 allowed + the first retry
    # still counts, later retries do not raise the hour once the 10-minute
    # bucket is over). Two fresh windows of other people fill the global cap.
    allowed_ips = 0
    decision = other
    for i in range(20):
        decision = signup_guard.consume_signup(db, "flood-%02d" % i, now)
        db.commit()
        if not decision.blocked:
            allowed_ips += 1
    check("global window stops the rest of a flood", allowed_ips < 20 and decision.blocked and decision.scope == "global", str(allowed_ips))
    db.close()


def test_pending_and_purge():
    db, _engine = _session()
    now = datetime(2026, 10, 25, 3, 1, tzinfo=timezone.utc)
    signup_guard.upsert_pending(db, "person@gmail.com", "hash", "Sam", None, "tok-1", now)
    db.commit()
    signup_guard.upsert_pending(db, "person@gmail.com", "hash2", "Sam", None, "tok-2", now)
    db.commit()
    row = signup_guard.get_pending_by_token(db, "tok-2")
    check("pending replaces the same email", row and row["password_hash"] == "hash2" and signup_guard.get_pending_by_token(db, "tok-1") is None)
    check("fresh pending is kept", signup_guard.pending_is_fresh(row, now, 48))
    old = dict(row)
    old["created_at"] = now - timedelta(hours=49)
    check("old pending is stale", signup_guard.pending_is_fresh(old, now, 48) is False)
    signup_guard.upsert_pending(db, "old@gmail.com", "hash", "Old", None, "tok-old", now - timedelta(hours=50))
    db.commit()
    removed = signup_guard.purge_expired_rows(db, now)
    check("purge removes the stale pending signup", removed >= 1 and signup_guard.get_pending_by_token(db, "tok-old") is None)
    check("fresh pending survives purge", signup_guard.get_pending_by_token(db, "tok-2") is not None)
    db.close()


def test_turnstile():
    saved_site = os.environ.pop("TURNSTILE_SITE_KEY", None)
    saved_secret = os.environ.pop("TURNSTILE_SECRET_KEY", None)

    async def scenario():
        check("turnstile off without keys", await signup_guard.verify_turnstile("", "203.0.113.9") == "skip")
        check("page hides the widget without both keys", signup_guard.site_key_for_page() == "")
        os.environ["TURNSTILE_SITE_KEY"] = "site-key"
        check("one key is not enough", signup_guard.turnstile_configured() is False and signup_guard.turnstile_partial() is True)
        os.environ["TURNSTILE_SECRET_KEY"] = "secret-key"
        check("both keys enable the check", signup_guard.turnstile_configured() is True)
        check("page receives the site key", signup_guard.site_key_for_page() == "site-key")
        check("missing token is rejected", await signup_guard.verify_turnstile("  ", "203.0.113.9") == "reject")

        class Response:
            def __init__(self, status, body):
                self.status_code = status
                self._body = body

            def json(self):
                return self._body

        async def post(url, data):
            if not url.endswith("/turnstile/v0/siteverify"):
                raise AssertionError(url)
            return Response(200, {"success": data["response"] == "good"})

        check("valid token passes", await signup_guard.verify_turnstile("good", "203.0.113.9", post) == "ok")
        check("invalid token fails", await signup_guard.verify_turnstile("bad", "203.0.113.9", post) == "reject")

        async def down(url, data):
            raise RuntimeError("cloudflare down")

        check("outage fails open", await signup_guard.verify_turnstile("good", "203.0.113.9", down) == "outage")
        check("outage still counts as allowed", signup_guard.turnstile_allows("outage") is True)
        check("reject is not allowed", signup_guard.turnstile_allows("reject") is False)

    try:
        asyncio.run(scenario())
    finally:
        os.environ.pop("TURNSTILE_SITE_KEY", None)
        os.environ.pop("TURNSTILE_SECRET_KEY", None)
        if saved_site is not None:
            os.environ["TURNSTILE_SITE_KEY"] = saved_site
        if saved_secret is not None:
            os.environ["TURNSTILE_SECRET_KEY"] = saved_secret


def test_delete_users():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, plan TEXT, stripe_customer_id TEXT, "
            "stripe_subscription_id TEXT, payment_code TEXT, pending_plan TEXT, plan_expires_at TEXT)"
        ))
        conn.execute(text("CREATE TABLE conversations (id INTEGER PRIMARY KEY, user_id INTEGER)"))
        conn.execute(text("CREATE TABLE messages (id INTEGER PRIMARY KEY, conversation_id INTEGER, content TEXT)"))
        conn.execute(text("CREATE TABLE usage_counters (id INTEGER PRIMARY KEY, user_id INTEGER, units INTEGER)"))
        conn.execute(text("CREATE TABLE mcp_connections (id INTEGER PRIMARY KEY, user_id INTEGER)"))
        conn.execute(text("CREATE TABLE contact_messages (id INTEGER PRIMARY KEY, user_id INTEGER)"))
        conn.execute(text(
            "INSERT INTO users (id, email, plan) VALUES (1, 'arizona-6c712625@gmail.com', 'free'), "
            "(2, 'arizona-aaaaaaaa@gmail.com', 'free'), (3, 'person@gmail.com', 'premium'), "
            "(4, 'buxsoftware@gmail.com', 'free')"
        ))
        conn.execute(text("INSERT INTO conversations (id, user_id) VALUES (10, 1), (11, 2)"))
        conn.execute(text("INSERT INTO messages (id, conversation_id, content) VALUES (100, 11, 'hello')"))
        conn.execute(text("INSERT INTO usage_counters (id, user_id, units) VALUES (50, 1, 3)"))
        conn.execute(text("INSERT INTO mcp_connections (id, user_id) VALUES (70, 1)"))
        conn.execute(text("INSERT INTO contact_messages (id, user_id) VALUES (90, 1)"))
        signup_guard.ensure_schema(conn)
        conn.execute(text(
            "INSERT INTO pending_signups (email, password_hash, display_name, verify_token, created_at) "
            "VALUES ('arizona-bbbbbbbb@gmail.com', 'h', 'A', 't', '2026-10-25 03:01:00')"
        ))

    with engine.begin() as conn:
        rows = signup_guard.users_matching_email(conn, r"^arizona-[0-9a-f]{8}@gmail\.com$")
        check("regex finds only the generated addresses", sorted(row["email"] for row in rows) == [
            "arizona-aaaaaaaa@gmail.com", "arizona-6c712625@gmail.com",
        ] or sorted(row["email"] for row in rows) == [
            "arizona-6c712625@gmail.com", "arizona-aaaaaaaa@gmail.com",
        ])
        chosen = signup_guard.classify_email_matches(rows, ["buxsoftware@gmail.com"], include_paid=False)
        active = signup_guard.user_ids_with_messages(conn, [int(row["id"]) for row in chosen["delete"]])
        deleting = [row for row in chosen["delete"] if int(row["id"]) not in active]
        check("accounts with messages are kept", active == {2} and [row["id"] for row in deleting] == [1])
        signup_guard.delete_user_ids(conn, [int(row["id"]) for row in deleting])
        pending = signup_guard.delete_pending_matching(conn, r"^arizona-[0-9a-f]{8}@gmail\.com$")
        left_users = [row[0] for row in conn.execute(text("SELECT email FROM users ORDER BY id")).all()]
        left_usage = conn.execute(text("SELECT COUNT(*) FROM usage_counters")).scalar()
        left_mcp = conn.execute(text("SELECT COUNT(*) FROM mcp_connections")).scalar()
        contact_user = conn.execute(text("SELECT user_id FROM contact_messages")).scalar()
        left_messages = conn.execute(text("SELECT COUNT(*) FROM messages")).scalar()
        check("spam user and child rows are gone", left_users == [
            "arizona-aaaaaaaa@gmail.com", "person@gmail.com", "buxsoftware@gmail.com",
        ] and left_usage == 0 and left_mcp == 0 and contact_user is None and left_messages == 1)
        check("pending signup with the same pattern is deleted", pending == 1)

    with engine.begin() as conn:
        paid = signup_guard.classify_email_matches(
            [{"id": 3, "email": "person@gmail.com", "plan": "premium", "stripe_customer_id": None,
              "stripe_subscription_id": None, "payment_code": None, "pending_plan": None, "plan_expires_at": None}],
            [], False,
        )
        owner = signup_guard.classify_email_matches(
            [{"id": 4, "email": "buxsoftware@gmail.com", "plan": "free", "stripe_customer_id": None,
              "stripe_subscription_id": None, "payment_code": None, "pending_plan": None, "plan_expires_at": None}],
            ["buxsoftware@gmail.com"], True,
        )
        check("paid accounts are skipped", paid["delete"] == [] and paid["skip"][0]["skip_reason"] == "paid plan")
        check("owners are never deleted", owner["delete"] == [] and owner["skip"][0]["skip_reason"] == "owner")


def main_check():
    test_emails()
    test_client_ip()
    test_rate_limit()
    test_pending_and_purge()
    test_turnstile()
    test_delete_users()
    print("ALL PASS")


if __name__ == "__main__":
    main_check()
