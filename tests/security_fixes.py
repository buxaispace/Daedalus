"""Audit fixes: admin XSS, Cash App sender auth, session rollback, paid-model fallback logging, Groq stream cuts, vision routing."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from email import message_from_string

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-security-fixes"
os.environ["OWNER_EMAILS"] = "owner@gmail.com"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)

import main
from fastapi.testclient import TestClient

XSS = "<img src=x onerror=alert(1)>"
PAID = "anthropic/claude-haiku-5.5"


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def captured(fn, *a, **k):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        out = fn(*a, **k)
    return out, buf.getvalue()


# ---------- 1. admin XSS ----------
def test_admin_xss():
    with TestClient(main.app) as client:
        bad = client.post("/register", data={"email": "x1@gmail.com", "password": "secret12", "display_name": XSS, "agreed": "yes"})
        check("register rejects < > in display name", bad.status_code == 400, bad.text[:200])
        ok = client.post("/register", data={"email": "x2@gmail.com", "password": "secret12", "display_name": "Sam", "agreed": "yes"})
        check("normal register still works", ok.status_code == 200, ok.text[:200])
        h = {"Authorization": "Bearer " + ok.json()["token"]}
        upd = client.post("/update-profile", data={"display_name": XSS}, headers=h)
        check("update-profile rejects < > in display name", upd.status_code == 400, upd.text[:200])
        upd2 = client.post("/update-profile", data={"display_name": "Sam B"}, headers=h)
        check("update-profile still saves a normal name", upd2.status_code == 200)
        # A legacy row saved before the fix must still render escaped.
        db = main.SessionLocal()
        try:
            u = db.query(main.User).filter(main.User.email == "x2@gmail.com").first()
            u.display_name = XSS
            db.commit()
        finally:
            db.close()
        owner = client.post("/register", data={"email": "owner@gmail.com", "password": "secret12", "display_name": "Owner", "agreed": "yes"})
        oh = {"Authorization": "Bearer " + owner.json()["token"]}
        data = client.get("/admin/users/data?q=x2", headers=oh).json()
        row = next(r for r in data["users"] if r["email"] == "x2@gmail.com")
        check("legacy malicious name is in the admin data", row["display_name"] == XSS)
        owner_cookie = {"daedalus_session": owner.json()["token"]}
        for path in ("/admin/users", "/admin/payments", "/admin/usage", "/admin/abuse"):
            page = client.get(path, cookies=owner_cookie).text
            raw = re.findall(r'\+ (?:u\.(?!id\b)\w+|row\.\w+|plan|res\.d\.by_plan\[plan\]) \+', page)
            check(path + " has no unescaped concatenation", not raw, str(raw))
        page = client.get("/admin/users", cookies=owner_cookie).text
        esc_fn = re.search(r"function esc\(v\) \{.*?\}\n", page).group(0)
        row_js = re.search(r'tr\.innerHTML = ("<td>" \+ esc\(u\.email\).*?);\n', page).group(1)
        js = esc_fn + "var u = " + json.dumps(row) + ";\nprocess.stdout.write(" + row_js + ");"
        html_out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20).stdout
        check("/admin/users renders the name escaped", "&lt;img src=x onerror=alert(1)&gt;" in html_out and "<img" not in html_out, html_out[:300])


# ---------- 2. Cash App sender auth ----------
def _mail(from_h, auth=None, extra_auth=None):
    lines = ["From: " + from_h]
    if auth is not None:
        lines.append("Authentication-Results: " + auth)
    if extra_auth is not None:
        lines.append("Authentication-Results: " + extra_auth)
    lines += ["Subject: Sam sent you $8.00", "Date: " + time.strftime("%a, %d %b %Y %H:%M:%S +0000", time.gmtime()), "Content-Type: text/plain", "", "Sam sent you $8.00 for DAEDALUS-AB12CD. Payment completed."]
    return "\r\n".join(lines)


GOOD_AUTH = "mx.google.com; dkim=pass header.i=@square.com header.s=k1 header.b=abc; spf=pass (google.com: domain of cash@square.com designates 1.2.3.4) smtp.mailfrom=cash@square.com; dmarc=pass (p=REJECT) header.from=square.com"


def test_cashapp():
    v = main.cashapp_sender_verified
    ok, why = v(message_from_string(_mail('"Cash App" <cash@square.com>', GOOD_AUTH)))
    check("valid Cash App receipt accepted", ok, why)
    ok, why = v(message_from_string(_mail('"cash.app square.com" <pay@attacker.tld>', GOOD_AUTH)))
    check("forged display name rejected", not ok and "sender domain" in why, why)
    ok, why = v(message_from_string(_mail('"Cash App" <cash@cash.app.evil.tld>', GOOD_AUTH)))
    check("lookalike domain rejected", not ok, why)
    ok, why = v(message_from_string(_mail('"Cash App" <cash@square.com>')))
    check("unauthenticated receipt rejected", not ok and "Authentication-Results" in why, why)
    ok, why = v(message_from_string(_mail('"Cash App" <cash@square.com>', "mx.google.com; dkim=fail header.d=square.com; spf=softfail smtp.mailfrom=x@evil.tld; dmarc=fail header.from=square.com")))
    check("failed dkim rejected", not ok, why)
    ok, why = v(message_from_string(_mail('"Cash App" <cash@square.com>', "mx.google.com; dkim=pass header.d=evil.tld; dmarc=fail", GOOD_AUTH)))
    check("forged lower Authentication-Results ignored", not ok, why)
    ok, why = v(message_from_string(_mail('"Cash App" <cash@square.com>', "mx.google.com; dkim=pass header.d=square.com; spf=pass smtp.mailfrom=bounce@mail.square.com; dmarc=none")))
    check("aligned spf accepted when dmarc is absent", ok, why)

    class FakeIMAP:
        def __init__(self, raw):
            self.raw = raw.encode()
        def login(self, *a): pass
        def select(self, *a): pass
        def search(self, *a): return "OK", [b"1"]
        def fetch(self, *a): return "OK", [(b"1", self.raw)]
        def logout(self): pass

    real = main.imaplib.IMAP4_SSL
    old_u, old_p = main.EMAIL_USER, main.EMAIL_APP_PASSWORD
    main.EMAIL_USER, main.EMAIL_APP_PASSWORD = "inbox@example.com", "pw"
    try:
        main.imaplib.IMAP4_SSL = lambda *a, **k: FakeIMAP(_mail('"cash.app" <pay@attacker.tld>', GOOD_AUTH))
        plan, log = captured(main.check_imap_for_cashapp_receipt, "DAEDALUS-AB12CD", "premium", 8)
        check("forged receipt does not unlock a plan", plan is None)
        check("forged receipt logs a reason", "[cashapp] rejected receipt" in log and "sender domain" in log, log)
        main.imaplib.IMAP4_SSL = lambda *a, **k: FakeIMAP(_mail('"Cash App" <cash@square.com>'))
        plan, log = captured(main.check_imap_for_cashapp_receipt, "DAEDALUS-AB12CD", "premium", 8)
        check("unauthenticated receipt does not unlock a plan", plan is None and "Authentication-Results" in log, log)
        main.imaplib.IMAP4_SSL = lambda *a, **k: FakeIMAP(_mail('"Cash App" <cash@square.com>', GOOD_AUTH))
        plan, _ = captured(main.check_imap_for_cashapp_receipt, "DAEDALUS-AB12CD", "premium", 8)
        check("valid receipt unlocks the plan", plan == "premium", str(plan))
    finally:
        main.imaplib.IMAP4_SSL = real
        main.EMAIL_USER, main.EMAIL_APP_PASSWORD = old_u, old_p


# ---------- 3. rollback on unlimited plans ----------
def test_rollback():
    db = main.SessionLocal()
    try:
        u = db.query(main.User).filter(main.User.email == "owner@gmail.com").first()
        u.plan = "dev"
        db.commit()
        check("owner is on an unlimited plan", main.usage_window(u.plan) is None)
        db.add(main.User(email="owner@gmail.com", display_name="dup"))
        try:
            db.flush()
        except Exception:
            pass
        main.usage_refund(db, u, 0)
        st = main.usage_status(db, u)
        check("session usable after a failure on an unlimited plan", isinstance(st, dict))
    finally:
        db.close()
    gen = main.get_db()
    s = next(gen)
    s.add(main.User(email="owner@gmail.com", display_name="dup"))
    try:
        s.flush()
    except Exception as exc:
        try:
            gen.throw(exc)
        except Exception:
            pass
    check("get_db rolled back on exception", not s.in_transaction() or not s.new)

    with TestClient(main.app) as client:
        tok = client.post("/login", data={"email": "owner@gmail.com", "password": "secret12"}).json()["token"]
        real = main.call_llm_with_failover

        def boom(*a, **k):
            raise ValueError("synthetic failure for the rollback test")
        conv = client.post("/conversations", headers={"Authorization": "Bearer " + tok}).json()
        main.call_llm_with_failover = boom
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                r = client.post("/chat", data={"message": "hello there", "conversation_id": str(conv["id"])}, headers={"Authorization": "Bearer " + tok})
            log = buf.getvalue()
        finally:
            main.call_llm_with_failover = real
        check("/chat failure on Dev returns a clean error", r.status_code in (500, 502, 503), str(r.status_code) + r.text[:200])
        check("/chat logs the original exception with traceback", "PendingRollbackError" not in log and ("Traceback" in log or "synthetic failure" in log), log[-600:])
        me = client.get("/me", headers={"Authorization": "Bearer " + tok})
        check("next request works after the failure", me.status_code == 200)


# ---------- 4 + 6. paid model logging, cooldown, vision ----------
def test_paid_and_vision():
    main.PAID_CODING_MODEL = PAID
    os.environ["OPENROUTER_API_KEY"] = "test"
    os.environ["ALLOW_PAID_12"] = "1"
    calls = {"or": 0, "cascade": []}
    real_or, real_cascade = main.call_openrouter, main._call_llm_cascade

    def fake_cascade(*a, **k):
        calls["cascade"].append((a, k))
        main._LLM_TL.model = main.VISION_MODEL if (k.get("vision_mode") or (len(a) > 4 and a[4])) else "openai/gpt-oss-20b"
        return "fallback reply"
    try:
        main._call_llm_cascade = fake_cascade
        main.call_openrouter = lambda *a, **k: (calls.__setitem__("or", calls["or"] + 1), None)[1]
        out, log = captured(main.call_llm_with_failover, PAID, [{"role": "user", "content": "build a solar system"}], 0.2, 1000)
        check("failed paid call logs reason and replacement", "[paid-coding] " + PAID + " skipped: OpenRouter call failed" in log and "replaced by openai/gpt-oss-20b" in log, log)
        main._OR_COOLDOWN_UNTIL[PAID] = time.monotonic() + 30
        out, log = captured(main.call_llm_with_failover, PAID, [{"role": "user", "content": "x"}], 0.2, 1000)
        check("cooldown skip is logged", "skipped: cooldown" in log, log)
        main._OR_COOLDOWN_UNTIL.pop(PAID, None)

        calls["or"] = 0
        calls["cascade"].clear()
        img = [{"role": "user", "content": [{"type": "text", "text": "what is this"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]}]
        out, log = captured(main.call_llm_with_failover, PAID, img, 0.2, 1000)
        check("image turn never calls the paid text model", calls["or"] == 0)
        a, k = calls["cascade"][-1]
        check("image turn goes to the vision path", k.get("vision_mode") is True or (len(a) > 4 and a[4] is True))
        out, log = captured(main.call_llm_with_failover, PAID, [{"role": "user", "content": "x"}], 0.2, 1000, True)
        a, k = calls["cascade"][-1]
        check("vision_mode=True positional skips the paid model", calls["or"] == 0 and len(a) > 4 and a[4] is True)
    finally:
        main.call_openrouter, main._call_llm_cascade = real_or, real_cascade

    class Resp:
        status_code = 429
        headers = {}
        text = "rate limited"
        def json(self): return {}
    real_post = main.httpx.post
    main.httpx.post = lambda *a, **k: Resp()
    try:
        main._OR_FAIL_STREAK.pop(PAID, None)
        main._OR_COOLDOWN_UNTIL.pop(PAID, None)
        captured(main.call_openrouter, [{"role": "user", "content": "x"}], 0.2, 100, None, model=PAID)
        first = main._OR_COOLDOWN_UNTIL.get(PAID, 0) - time.monotonic()
        check("single 429 on the paid model cools down briefly", 0 < first <= main._PAID_FIRST_FAIL_COOLDOWN_S + 0.1, str(first))
        captured(main.call_openrouter, [{"role": "user", "content": "x"}], 0.2, 100, None, model=PAID, ignore_cooldown=True)
        second = main._OR_COOLDOWN_UNTIL.get(PAID, 0) - time.monotonic()
        check("repeated 429 keeps the full cooldown", second > 10, str(second))
    finally:
        main.httpx.post = real_post
        main._OR_FAIL_STREAK.pop(PAID, None)
        main._OR_COOLDOWN_UNTIL.pop(PAID, None)


# ---------- 5. Groq stream cut ----------
class _Delta:
    def __init__(self, c): self.content = c
class _Choice:
    def __init__(self, c, f=None): self.delta = _Delta(c); self.finish_reason = f
class _Chunk:
    def __init__(self, c, f=None): self.choices = [_Choice(c, f)]
class _Msg:
    def __init__(self, c): self.content = c
class _Full:
    def __init__(self, c): self.choices = [type("C", (), {"message": _Msg(c), "finish_reason": "stop"})()]


class FakeGroq:
    def __init__(self, mode):
        self.mode = mode
        self.chat = type("X", (), {})()
        self.chat.completions = self

    def create(self, **kw):
        if self.mode == "ok":
            if kw.get("stream"):
                return iter([_Chunk("complete "), _Chunk("answer", "stop")])
            return _Full("complete answer")

        def gen():
            yield _Chunk("partial code ")
            raise ConnectionError("stream reset")
        return gen()


def test_stream_cut():
    real_clients, real_order = list(main.groq_clients), main._next_key_order
    token = main.STREAM_CONV.set(999999)
    try:
        main._next_key_order = lambda model: list(range(len(main.groq_clients)))
        main.groq_clients[:] = [FakeGroq("cut"), FakeGroq("ok")]
        try:
            main._groq_complete(main.groq_clients[0], model=main.MODEL_FREE, messages=[], max_tokens=10)
            check("cut stream raises", False)
        except main.GroqStreamCut as e:
            check("cut stream raises GroqStreamCut with the partial", e.partial == "partial code ")
        out, log = captured(main._call_llm_cascade, main.MODEL_FREE, [{"role": "user", "content": "hi"}], 0.2, 4000)
        check("cut stream retries on the next key", out == "complete answer", out)
        main.groq_clients[:] = [FakeGroq("cut"), FakeGroq("cut")]
        out, log = captured(main._call_llm_cascade, main.MODEL_FREE, [{"role": "user", "content": "hi"}], 0.2, 4000)
        check("partial only as a flagged last resort", out.startswith("partial code") and out.endswith(main.STREAM_CUT_NOTE) and "flagged partial" in log, out)
    finally:
        main.STREAM_CONV.reset(token)
        main.groq_clients[:] = real_clients
        main._next_key_order = real_order


if __name__ == "__main__":
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run against a non-sqlite database.")
    test_admin_xss()
    test_cashapp()
    test_rollback()
    test_paid_and_vision()
    test_stream_cut()
    print("ALL PASS")
