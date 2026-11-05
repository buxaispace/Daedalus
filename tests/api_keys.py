"""Personal API keys: create, list prefix+last4, revoke, 401, and mocked /api/v1/chat."""
import hashlib
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-api-keys"
os.environ["API_KEY_PEPPER"] = "test-api-key-pepper"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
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


def signup(client, email, name="Pat"):
    created = client.post("/register", data={"email": email, "password": "secret12", "display_name": name, "agreed": "yes"}, headers={"X-Forwarded-For": "203.0.113.88"})
    check("signup " + email, created.status_code == 200, str(created.json())[:240])
    return created.json()


def main_check():
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run against a non-sqlite database.")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    src = open(os.path.join(root, "main.py"), encoding="utf-8").read()

    check("settings control exists", 'id="settings-btn"' in page and 'id="settings-modal"' in page)
    settings = page[page.find('id="settings-modal"'):page.find('id="invite-modal"')]
    check("settings names AstroVectAI", "AstroVectAI" in settings)
    check("settings UI is black white grey", all(x not in settings for x in ("#00d632", "var(--green)", "var(--cashapp)", "var(--amber)", "var(--danger)", "#f87171", "#34d399")))
    check("faq has curl example", "POST /api/v1/chat" in page and "Authorization: Bearer dk_your_key" in page and "curl https://astrovect.online/api/v1/chat" in page)
    check("keys are hashed with a pepper", "API_KEY_PEPPER" in src and "def hash_api_key" in src and "def authenticate_personal_api_key" in src)
    check("api chat reuses chat and upload", "await chat(" in src[src.find("async def api_v1_chat"):] and "upload_file_or_image(" in src[src.find("async def api_v1_chat"):])
    check("cors wildcard is stripped on credentialed requests", 'acao == "*"' in src and 'request.headers.get("authorization")' in src)
    check("status text is stripped from api replies", "def strip_api_status_text" in src)
    check("strip drops leftover thinking", main.strip_api_status_text("Thinking…\nHello") == "Hello")
    png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
    data, mime, fname = main.decode_data_image(png)
    check("data image decodes", mime == "image/png" and fname.endswith(".png") and len(data) > 8)

    saved_fast = main.call_fast_llm
    saved_fail = main.call_llm_with_failover
    saved_or = main.call_openrouter
    saved_retry = main.answer_or_busy_retry
    saved_title = main.summarize_title
    main.call_fast_llm = lambda *a, **k: "Hello from the mock."
    main.call_llm_with_failover = lambda *a, **k: "Hello from the mock."
    main.call_openrouter = lambda *a, **k: "Hello from the mock."

    async def fake_retry(*a, **k):
        return "Hello from the mock.", False

    main.answer_or_busy_retry = fake_retry
    main.summarize_title = lambda *a, **k: "Hello"

    try:
        with TestClient(main.app) as client:
            body = signup(client, "keys@gmail.com")
            token = body["token"]
            headers = {"Authorization": "Bearer " + token}
            denied = client.get("/me/api-keys")
            check("list requires login", denied.status_code == 401)

            created = client.post("/me/api-keys", data={"name": "game mod"}, headers=headers)
            check("create returns the full key once", created.status_code == 200, str(created.json())[:240])
            payload = created.json()
            raw = payload.get("key") or ""
            check("key uses dk_ prefix", raw.startswith("dk_") and len(raw) > 12)
            check("create includes prefix and last4", payload.get("prefix") == raw[:10] and payload.get("last4") == raw[-4:])
            check("create does not echo the hash", payload.get("key_hash") in (None, "") and raw not in str(payload.get("prefix")))

            db = main.SessionLocal()
            try:
                row = db.query(main.UserApiKey).filter(main.UserApiKey.id == payload["id"]).one()
                check("plaintext is not stored", row.key_hash == main.hash_api_key(raw) and raw not in (row.key_hash or "") and row.key_prefix == raw[:10] and row.last4 == raw[-4:] and row.revoked_at is None)
                check("hash uses the pepper", row.key_hash != hashlib.sha256(raw.encode()).hexdigest())
            finally:
                db.close()

            listed = client.get("/me/api-keys", headers=headers)
            check("list works", listed.status_code == 200, str(listed.json())[:240])
            keys = listed.json().get("keys") or []
            check("list hides the full key", len(keys) == 1 and raw not in listed.text and keys[0]["prefix"] == raw[:10] and keys[0]["last4"] == raw[-4:] and keys[0].get("key") is None)
            check("list has dates", keys[0].get("created_at") and keys[0].get("last_used_at") in (None, ""))
            check("list reports the cap", listed.json().get("cap") == main.API_KEY_CAP)

            jwt_chat = client.post("/api/v1/chat", json={"message": "hello"}, headers=headers)
            check("session jwt is not an api key", jwt_chat.status_code == 401, str(jwt_chat.json())[:200])
            missing = client.post("/api/v1/chat", json={"message": "hello"})
            check("missing key is 401", missing.status_code == 401)
            unknown = client.post("/api/v1/chat", json={"message": "hello"}, headers={"Authorization": "Bearer dk_notarealkeyvalue000"})
            check("unknown key is 401", unknown.status_code == 401)
            cors = client.post("/api/v1/chat", json={"message": "hello"}, headers={"Authorization": "Bearer dk_notarealkeyvalue000", "Origin": "https://evil.example"})
            check("no cors wildcard on credentialed 401", cors.headers.get("access-control-allow-origin") != "*")

            key_headers = {"Authorization": "Bearer " + raw, "Origin": "https://evil.example"}
            usage_before = client.get("/usage", headers=headers).json()
            chat = client.post("/api/v1/chat", json={"message": "hello"}, headers=key_headers)
            out = chat.json()
            check("chat with api key works", chat.status_code == 200, str(out)[:300])
            check("chat json shape", out.get("reply") and "conversation_id" in out and "model" in out, str(out)[:300])
            check("chat reply is the mock", "Hello from the mock" in (out.get("reply") or ""), str(out)[:300])
            check("chat has no leftover status", "Thinking" not in (out.get("reply") or "") and "Searching" not in (out.get("reply") or ""))
            check("chat does not leak the key", raw not in chat.text)
            check("no cors wildcard on credentialed chat", chat.headers.get("access-control-allow-origin") != "*")
            conv_id = out["conversation_id"]
            usage_after = client.get("/usage", headers=headers).json()
            check("key uses the account quota", int(usage_after.get("used") or 0) == int(usage_before.get("used") or 0) + 1, str(usage_before)[:160] + " -> " + str(usage_after)[:160])

            listed2 = client.get("/me/api-keys", headers=headers).json()["keys"][0]
            check("last_used is set after chat", bool(listed2.get("last_used_at")))

            again = client.post("/api/v1/chat", json={"message": "hello", "conversation_id": conv_id}, headers=key_headers)
            check("conversation_id is reused", again.status_code == 200 and again.json().get("conversation_id") == conv_id, str(again.json())[:240])

            img = client.post("/api/v1/chat", json={"message": "what is this", "image": png}, headers=key_headers)
            check("image uses the existing upload gate", img.status_code == 403, str(img.json())[:240])
            bad_img = client.post("/api/v1/chat", json={"message": "hi", "image": "not-an-image"}, headers=key_headers)
            check("bad image is 400", bad_img.status_code == 400, str(bad_img.json())[:200])

            revoked = client.delete("/me/api-keys/%d" % payload["id"], headers=headers)
            check("revoke works", revoked.status_code == 200 and revoked.json().get("ok") is True)
            listed3 = client.get("/me/api-keys", headers=headers)
            check("revoked key leaves the list", listed3.status_code == 200 and listed3.json().get("keys") == [])
            dead = client.post("/api/v1/chat", json={"message": "hello"}, headers=key_headers)
            check("revoked key is 401", dead.status_code == 401, str(dead.json())[:200])

            for i in range(main.API_KEY_CAP):
                made = client.post("/me/api-keys", data={"name": "k%d" % i}, headers=headers)
                check("key %d created" % i, made.status_code == 200, str(made.json())[:200])
            sixth = client.post("/me/api-keys", data={"name": "too many"}, headers=headers)
            check("cap is enforced", sixth.status_code == 400 and str(main.API_KEY_CAP) in (sixth.json().get("error") or ""), str(sixth.json())[:240])
    finally:
        main.call_fast_llm = saved_fast
        main.call_llm_with_failover = saved_fail
        main.call_openrouter = saved_or
        main.answer_or_busy_retry = saved_retry
        main.summarize_title = saved_title


if __name__ == "__main__":
    try:
        main_check()
        print("ALL PASS")
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
