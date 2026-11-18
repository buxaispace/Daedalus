"""Memory, chat org/share, exports, feedback, status, referrals, extra uploads."""
import io
import os
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-run3"
os.environ["OWNER_EMAILS"] = "owner@gmail.com"
os.environ.pop("RESEND_API_KEY", None)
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
    created = client.post("/register", data={"email": email, "password": "secret12", "display_name": name, "agreed": "yes"}, headers={"X-Forwarded-For": "203.0.113.40"})
    check("signup " + email, created.status_code == 200, str(created.json())[:240])
    return created.json()


def main_check():
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run against a non-sqlite database.")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    src = open(os.path.join(root, "main.py"), encoding="utf-8").read()

    check("hero uses transparent logo", "astrovect-logo-512-clear.png" in page and "astrovect-logo-512-clear.webp" in page)
    check("memory UI is opt-in", 'id="memory-enabled"' in page and "Off by default" in page)
    check("temp chat control exists", 'id="temp-chat-btn"' in page)
    check("chat search exists", 'id="conv-search"' in page)
    check("account menu is in the header", 'id="account-btn"' in page and 'id="account-menu"' in page and "account-wrap" in page and 'id="user-label"' in page)
    header_start = page.find("<header>")
    header = page[header_start:page.find("</header>", header_start)]
    menu = header[header.find('id="account-menu"'):]
    check("connect apps is a header button", 'id="apps-btn"' in header and "Connect apps" in header and header.find('id="apps-btn"') < header.find('id="account-menu"'))
    check("connect apps is not in the dropdown", 'id="apps-btn"' not in menu)
    check("change name is a header button", 'id="edit-name-btn"' in header and "Change name" in header and header.find('id="edit-name-btn"') < header.find('id="account-menu"'))
    check("edit name is not in the dropdown", "Edit name" not in menu and 'id="edit-name-btn"' not in menu)
    check("dropdown keeps chat actions", all(x in menu for x in ('id="temp-chat-btn"', 'id="share-chat-btn"', 'id="memory-btn"', 'id="routines-btn"', 'id="plans-btn"', 'id="invite-open"', 'id="reset-btn"', 'id="logout-btn"')))
    check("dev stays in the dropdown", 'id="dev-btn"' in menu)
    check("admin stays in the dropdown", 'id="admin-link"' in menu)
    check("dev is gated to the Dev plan or owner", 'devBtn.style.display = (userPlan === "dev"' in page)
    check("admin is gated to OWNER_EMAILS", "adminLink.style.display = data && data.owner" in page)
    check("connect apps stays visible for every user", 'btn.style.display = on ? "block" : "none"' not in page and "Connect Apps" in page)
    check("empty chat greets by name", "emptyChatGreeting" in page and "Good evening" in page and "Hey, " in page)
    check("share stays in the account menu", 'id="share-chat-btn"' in page and 'id="memory-btn"' in page)
    check("models sit in the composer", 'id="model-tabs-wrap"' in page and "composer-tools" in page)
    check("status footer link", 'href="/status"' in page)
    check("office uploads accepted", ".docx" in page and ".ipynb" in page)
    check("memory defaults off in code", "memory_enabled = Column(Boolean, default=False)" in src)
    check("referral plus days", "REFERRAL_PLUS_DAYS = 7" in src)

    with TestClient(main.app) as client:
        home = client.get("/")
        check("home still renders", home.status_code == 200 and "Daedalus" in home.text)
        check("home serves clear logo path", "astrovect-logo-512-clear" in home.text)
        logo = client.get("/static/astrovect-logo-512-clear.png")
        check("clear logo is a PNG", logo.status_code == 200 and logo.content[:8] == b"\x89PNG\r\n\x1a\n")
        status = client.get("/status")
        check("public status page", status.status_code == 200 and "All systems operational" in status.text and "Database" in status.text)
        health = client.get("/health")
        check("health still public", health.status_code == 200 and health.json().get("status") == "ok")

        owner = signup(client, "owner@gmail.com", "Owner")
        host = signup(client, "host@gmail.com", "Host")
        host_headers = {"Authorization": "Bearer " + host["token"]}
        me = client.get("/me", headers=host_headers).json()
        check("memory off by default", me.get("memory_enabled") is False, str(me)[:200])
        check("referral code issued", bool(me.get("referral_code")) and str(me.get("referral_code")).startswith("DAED"), str(me.get("referral_code")))
        ref = me["referral_code"]

        mem = client.post("/update-memory", data={"enabled": "1", "memory": "I am a physicist in Austin"}, headers=host_headers)
        check("memory can be turned on", mem.status_code == 200 and mem.json().get("memory_enabled") is True and "physicist" in mem.json().get("memory", ""))
        got = client.get("/memory", headers=host_headers).json()
        check("memory can be read", got.get("memory_enabled") is True and "Austin" in (got.get("memory") or ""))
        cleared = client.post("/update-memory", data={"enabled": "0", "memory": ""}, headers=host_headers)
        check("memory can be deleted and turned off", cleared.status_code == 200 and cleared.json().get("memory_enabled") is False and not cleared.json().get("memory"))

        conv = client.post("/conversations", headers=host_headers).json()
        conv_id = conv["id"]
        db = main.SessionLocal()
        try:
            db.add(main.Message(conversation_id=conv_id, role="user", content="Orbital period of ISS"))
            db.add(main.Message(conversation_id=conv_id, role="assistant", content="About 92 minutes."))
            db.commit()
            msg_ids = [m.id for m in db.query(main.Message).filter(main.Message.conversation_id == conv_id).order_by(main.Message.id.asc()).all()]
        finally:
            db.close()
        check("seeded chat", len(msg_ids) == 2)

        renamed = client.patch("/conversations/%d" % conv_id, data={"title": "ISS period", "folder": "Space"}, headers=host_headers)
        check("rename folder", renamed.status_code == 200 and renamed.json().get("folder") == "Space" and renamed.json().get("title") == "ISS period", str(renamed.json())[:240])
        check("pin is not in chat JSON", "pinned" not in renamed.json(), str(renamed.json())[:240])
        check("pin UI is gone", 'title="Pin"' not in page and "Unpin" not in page)
        listed = client.get("/conversations?q=ISS", headers=host_headers).json()
        check("search finds title", any(c["id"] == conv_id for c in listed.get("conversations") or []), str(listed)[:240])
        listed_msg = client.get("/conversations?q=92 minutes", headers=host_headers).json()
        check("search finds message text", any(c["id"] == conv_id for c in listed_msg.get("conversations") or []), str(listed_msg)[:240])
        folded = client.get("/conversations?folder=Space", headers=host_headers).json()
        check("folder filter", any(c["id"] == conv_id for c in folded.get("conversations") or []) and "Space" in (folded.get("folders") or []))

        temp = client.post("/conversations", data={"temporary": "1"}, headers=host_headers)
        check("temporary chat", temp.status_code == 200 and temp.json().get("temporary") is True, str(temp.json())[:200])
        client.post("/update-memory", data={"enabled": "1", "memory": ""}, headers=host_headers)
        db = main.SessionLocal()
        try:
            user = db.query(main.User).filter(main.User.email == "host@gmail.com").one()
            tconv = db.query(main.Conversation).filter(main.Conversation.id == temp.json()["id"]).one()
            u_note, c_note = main.extract_memory_notes_fast("I am a rocket engineer. Remember that this project is Orion.")
            check("extractor still finds notes", bool(u_note) and bool(c_note), str((u_note, c_note)))
            if main.memory_is_on(user) and not main.conversation_is_temporary(tconv):
                raise SystemExit("FAIL temp chat should skip memory writes")
            check("temp chat skips memory context", "User notes" not in main.user_and_chat_context_block(user, tconv))
        finally:
            db.close()

        share = client.post("/conversations/%d/share" % conv_id, headers=host_headers)
        check("share link created", share.status_code == 200 and share.json().get("token"), str(share.json())[:200])
        token = share.json()["token"]
        public = client.get("/s/" + token)
        check("share is public read-only", public.status_code == 200 and "92 minutes" in public.text and "Read-only" in public.text)
        revoked = client.delete("/conversations/%d/share" % conv_id, headers=host_headers)
        check("share revoked", revoked.status_code == 200 and revoked.json().get("revoked") is True)
        gone = client.get("/s/" + token)
        check("revoked share is gone", gone.status_code == 404)

        md = client.get("/conversations/%d/export.md" % conv_id, headers=host_headers)
        check("markdown export", md.status_code == 200 and "ISS period" in md.text and "92 minutes" in md.text and "text/markdown" in md.headers.get("content-type", ""))
        pdf = client.get("/conversations/%d/export.pdf" % conv_id, headers=host_headers)
        check("pdf export", pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "application/pdf" in pdf.headers.get("content-type", ""))

        hist = client.get("/history", params={"conversation_id": conv_id}, headers=host_headers).json()
        ai_id = next(m["id"] for m in hist["messages"] if m["role"] == "assistant")
        user_id = next(m["id"] for m in hist["messages"] if m["role"] == "user")
        vote = client.post("/messages/%d/feedback" % ai_id, data={"rating": "down"}, headers=host_headers)
        check("thumbs down stored", vote.status_code == 200 and vote.json().get("feedback") == "down")
        owner_headers = {"Authorization": "Bearer " + owner["token"]}
        fb_page = client.get("/admin/feedback", cookies={"daedalus_session": owner["token"]})
        check("admin feedback page", fb_page.status_code == 200 and "Feedback" in fb_page.text)
        fb_data = client.get("/admin/feedback/data", headers=owner_headers)
        check("owner can read feedback", fb_data.status_code == 200 and any(row.get("rating") == "down" for row in (fb_data.json().get("feedback") or [])), str(fb_data.json())[:240])
        hidden = client.get("/admin/feedback/data", headers=host_headers)
        check("non-owner cannot read feedback", hidden.status_code == 404)
        db = main.SessionLocal()
        try:
            row = db.query(main.Message).filter(main.Message.id == ai_id).one()
            row.content = "Here is the explorer.\n\n```html\n<html><body>broken canvas</body></html>\n```\n"
            db.commit()
        finally:
            db.close()
        repaired = client.patch("/messages/%d" % ai_id, data={"content": "<html><body>fixed importmap</body></html>"}, headers=host_headers)
        check("assistant html repair is saved", repaired.status_code == 200 and "fixed importmap" in (repaired.json().get("content") or "") and "broken canvas" not in (repaired.json().get("content") or ""), str(repaired.json())[:240])
        hist_fix = client.get("/history", params={"conversation_id": conv_id}, headers=host_headers).json()
        ai_reload = next(m["content"] for m in hist_fix["messages"] if m["role"] == "assistant")
        check("reload shows the repaired preview", "fixed importmap" in ai_reload and "broken canvas" not in ai_reload)
        check("html repair does not drop the user turn", any(m["role"] == "user" for m in hist_fix["messages"]))
        edited = client.patch("/messages/%d" % user_id, data={"content": "What is the ISS period now?"}, headers=host_headers)
        check("user message edited", edited.status_code == 200 and "now" in edited.json().get("content", ""))
        hist2 = client.get("/history", params={"conversation_id": conv_id}, headers=host_headers).json()
        check("edit truncates later messages", len(hist2.get("messages") or []) == 1, str(hist2)[:240])

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>Hello from a docx file</w:t></w:r></w:p></w:document>')
        extracted = main.extract_text_from_uploaded_file("notes.docx", buf.getvalue())
        check("docx text is ingested", bool(extracted) and "Hello from a docx file" in extracted, str(extracted)[:200])
        notebook = main.extract_text_from_uploaded_file("nb.ipynb", b'{"cells":[{"cell_type":"code","source":["print(1)\\n"]}]}')
        check("ipynb text is ingested", bool(notebook) and "print(1)" in notebook)

        friend = client.post("/register", data={"email": "friend@gmail.com", "password": "secret12", "display_name": "Friend", "agreed": "yes", "referral_code": ref}, headers={"X-Forwarded-For": "203.0.113.41"})
        check("referred signup", friend.status_code == 200, str(friend.json())[:240])
        check("friend got plus time", friend.json().get("plan") == "plus" and (friend.json().get("days_left") or 0) >= 1, str(friend.json())[:240])
        host_me = client.get("/me", headers=host_headers).json()
        check("host got plus time", host_me.get("plan") == "plus" and (host_me.get("days_left") or 0) >= 1, str(host_me)[:240])

        pdf_bytes = main.conversation_pdf_bytes("Title", [])
        check("empty pdf still valid", pdf_bytes.startswith(b"%PDF") and b"%%EOF" in pdf_bytes)

    print("run3_features tests passed")


if __name__ == "__main__":
    main_check()
