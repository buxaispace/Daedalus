"""Search provider, Dev coding providers, routines, pricing, usage grace, self-improve."""
import asyncio
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-run4"
os.environ["OWNER_EMAILS"] = "owner@gmail.com"
os.environ["SEARXNG_URL"] = "https://searx.example.invalid"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["SIGNUP_GLOBAL_PER_10MIN"] = "100"
os.environ["SIGNUP_GLOBAL_PER_HOUR"] = "100"
os.environ["SIGNUP_IP_PER_10MIN"] = "20"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"

import main
import run4
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def signup(client, email, name="Pat"):
    created = client.post("/register", data={"email": email, "password": "secret12", "display_name": name, "agreed": "yes"}, headers={"X-Forwarded-For": "203.0.113.80"})
    check("signup " + email, created.status_code == 200, str(created.json())[:240])
    return created.json()


def main_check():
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run against a non-sqlite database.")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    src = open(os.path.join(root, "main.py"), encoding="utf-8").read()

    check("searxng env is wired", "SEARXNG_URL" in open(os.path.join(root, "run4.py"), encoding="utf-8").read())
    check("search provider prefers searxng", run4.search_provider_name() == "searxng")
    check("plus stays $4", run4.PLUS_PRICE == 4)
    check("premium list $8 intro $4.50", run4.PREMIUM_PRICE == 8 and run4.PREMIUM_INTRO_PRICE == 4.5)
    check("dev list $15 intro $7.50", run4.DEV_PRICE == 15 and run4.DEV_INTRO_PRICE == 7.5)
    check("dev models match premium", main.allowed_models_for_plan("dev") == main.allowed_models_for_plan("premium"))
    check("dev has no message cap", main.usage_window("dev") is None)
    check("dev uploads work", main.can_use_uploads("dev"))
    check("jules and devin are on", all(p["enabled"] for p in run4.CODING_PROVIDERS if p["slug"] in ("jules", "devin")))
    check("codex stays off", not next(p["enabled"] for p in run4.CODING_PROVIDERS if p["slug"] == "codex"))
    check("codex hint names the missing public API", "not a public api-key" in next(p["hint"] for p in run4.CODING_PROVIDERS if p["slug"] == "codex").lower())
    check("cursor and copilot are on", all(p["enabled"] for p in run4.CODING_PROVIDERS if p["slug"] in ("cursor", "copilot")))
    check("cursor is first pick", run4.CODING_PROVIDER_ORDER[0] == "cursor")
    check("landing shows Dev", "Get Dev" in page and "$7.50 your first month" in page)
    check("landing keeps Plus $4", "$4/mo" in page and "$8/mo" in page and "$15/mo" in page and "$4/mo+" not in page)
    check("plans modal has Dev box", 'id="dev-plan-box"' in page and 'id="btn-dev"' in page)
    check("coding providers UI", 'id="dev-modal"' in page and "Coding providers" in page)
    check("disabled providers are not double-labeled", "Disabled until this API is confirmed." not in page)
    check("dev panel is a bounded sheet", 'class="sheet-card dev-sheet"' in page and "dev-sheet-body" in page and 'id="dev-title"' in page)
    sheet_css = page[page.find("#dev-modal .dev-sheet"):page.find("#dev-modal .dev-sheet") + 500]
    body_css = page[page.find("#dev-modal .dev-sheet-body"):page.find("#dev-modal .dev-sheet-body") + 280]
    check("dev sheet max-height is viewport relative", "max-height: min(86dvh" in sheet_css and "overflow: hidden" in sheet_css)
    check("dev sheet body scrolls internally", "overflow-y: auto" in body_css and "overflow-x: hidden" in body_css)
    check("dev launch fields keep ids", 'id="dev-launch-provider"' in page and 'id="dev-launch-repo"' in page and 'id="dev-launch-prompt"' in page and 'id="dev-launch"' in page and 'id="dev-close"' in page)
    check("dev provider cards have tidy actions", "provider-head" in page and "provider-actions" in page and "provider-status" in page)
    check("routines UI", 'id="routines-modal"' in page and 'id="routine-add"' in page)
    check("live agent steps UI", 'id="agent-steps"' in page and "renderAgentSteps" in page)
    check("self-improve admin", "/admin/improve" in src)
    check("first-month uniqueness copy", "once per account and once per Cash App handle" in page)
    check("cash app pay copy", "Pay with Cash App" in page and "Doesn't auto-renew" in page)
    check("self-check is recorded", "Self-check passed" in src or "self_check" in src)
    add_src = page[page.find("function addMessage"):page.find("function showTyping")]
    check("chat does not render route or provider chips", "trace-pill" not in page and "trace-hud" not in page and "traceItems.map" not in add_src)
    check("chat shows one muted model label", 'class="model-label"' in add_src and ".model-label" in page and "#8a8a93" in page)
    check("model label is not a green check chip", "✓ " not in add_src and "#a7f3d0" not in page[page.find(".model-label"):page.find(".model-label") + 220])
    check("chat still receives traces from the server", "data.trace" in page and "data.model" in page and "displayModelName" in page)
    checks = run4.cheap_self_checks()
    failed = [n for n, ok, d in checks if not ok]
    check("cheap self-check suite", not failed, str(failed))

    saved_searx, saved_brave = run4.SEARXNG_URL, run4.BRAVE_SEARCH_API_KEY
    run4.SEARXNG_URL = ""
    run4.BRAVE_SEARCH_API_KEY = ""
    try:
        check("duckduckgo is used when searxng and brave are unset", run4.search_provider_name() == "duckduckgo")

        async def no_hits(*_a, **_k):
            return []

        async def ddg_hits(query, limit=8):
            return [{"title": "Starship update", "url": "https://example.com/starship", "snippet": "Flight 11", "site": "example.com", "provider": "duckduckgo"}]

        async def fake_read(url, max_chars=4000):
            return {"title": "Starship update", "url": url, "content": "Starship completed Flight 11.", "site": "example.com"}

        saved_search = (run4.search_searxng, run4.search_brave, run4.search_duckduckgo, run4.read_page)
        run4.search_searxng = no_hits
        run4.search_brave = no_hits
        run4.search_duckduckgo = ddg_hits
        run4.read_page = fake_read
        try:
            hits = asyncio.run(run4.search_web("latest SpaceX news"))
            sources = asyncio.run(run4.agent_research("latest SpaceX news", 1, "premium"))
        finally:
            run4.search_searxng, run4.search_brave, run4.search_duckduckgo, run4.read_page = saved_search
        check("search_web falls back to duckduckgo", hits and hits[0]["provider"] == "duckduckgo" and "Starship" in hits[0]["title"])
        check("run4 agent loop searches then reads pages", sources and "Flight 11" in (sources[0].get("content") or "") and sources[0].get("url") == "https://example.com/starship")
        note = main.live_capabilities_note([], web=True)
        check("prompt says it can search via duckduckgo", "duckduckgo" in note.lower() and "never say you cannot browse the web" in note.lower())
        check("base prompt forbids claiming no web search", "do not deny capabilities that are available on this turn" in main.BASE_SYSTEM_PROMPT.lower())
        check("dev coding prompt stays politically neutral", "partisan" in run4.format_dev_task_prompt("fix the login bug").lower())
        web_q = "Cite sources for the latest SpaceX news."
        check(
            "standard route uses web tools with duckduckgo-only config",
            main.should_use_web_tools(web_q, main.classify_task_complexity(web_q, False), False, False, False) is True
            and main.everyday_route(web_q)["everyday"] is False,
        )
        check(
            "starship duckduckgo hits stay relevant to spacex news",
            main.source_is_relevant(sources[0], web_q) is True,
        )
        kept = main.filter_live_web_sources([hits, sources], web_q)
        index_msg, cited = main.live_web_index_payload(kept, web_q)
        check(
            "duckduckgo results reach the model with citations",
            kept
            and cited
            and index_msg.startswith("LIVE WEB INDEX")
            and "[1]" in index_msg
            and "https://example.com/starship" in index_msg
            and "SOURCES (cite only these numbers)" in index_msg
            and "Flight 11" in index_msg,
        )
        check("false refusal detector catches cannot-search", main.is_false_refusal("I can't search the web."))
        href_first = run4._ddg_hits_from_html(
            '<a href="https://example.com/starship" class="result-link">Starship Flight</a>'
            '<td class="result-snippet">Flight 11</td>',
            4,
        )
        check("duckduckgo parser accepts href before class", href_first and href_first[0]["url"] == "https://example.com/starship" and href_first[0]["provider"] == "duckduckgo")
        check("captcha html is not treated as results", run4._ddg_hits_from_html('<div class="anomaly-modal"><a class="result-link" href="https://example.com/x">X</a></div>', 4) == [])
        instant = run4._ddg_hits_from_instant(
            {"Heading": "SpaceX", "AbstractURL": "https://en.wikipedia.org/wiki/SpaceX", "AbstractText": "Launch provider.", "RelatedTopics": []},
            4,
        )
        check("duckduckgo instant answer is usable when lite is blocked", instant and instant[0]["url"].endswith("/wiki/SpaceX"))
        wiki_hits = run4._wikipedia_hits_from_search(
            {"query": {"search": [{"title": "SpaceX", "snippet": "American <span>spacecraft</span> manufacturer"}]}},
            4,
        )
        check("wikipedia search parser builds wiki urls", wiki_hits and wiki_hits[0]["url"] == "https://en.wikipedia.org/wiki/SpaceX" and wiki_hits[0]["provider"] == "wikipedia")
        hn_hits = run4._hn_hits_from_payload(
            {"hits": [{"title": "Starship Flight", "url": "https://example.com/hn", "objectID": "1", "story_text": "Launch"}]},
            4,
        )
        check("hn parser keeps story urls", hn_hits and hn_hits[0]["url"] == "https://example.com/hn" and hn_hits[0]["provider"] == "hn")
        hn_ask = run4._hn_hits_from_payload({"hits": [{"title": "Ask HN", "objectID": "42"}]}, 2)
        check("hn parser falls back to item pages", hn_ask and hn_ask[0]["url"].endswith("item?id=42"))
        saved_search = (run4.search_searxng, run4.search_brave, run4.search_duckduckgo, run4.search_wikipedia, run4.search_hn)

        async def wiki_only(query, limit=8):
            return [{"title": "Bitcoin (Wikipedia)", "url": "https://en.wikipedia.org/wiki/Bitcoin", "snippet": "Cryptocurrency", "site": "en.wikipedia.org", "provider": "wikipedia"}]

        run4.search_searxng = no_hits
        run4.search_brave = no_hits
        run4.search_duckduckgo = no_hits
        run4.search_wikipedia = wiki_only
        run4.search_hn = no_hits
        try:
            wiki_web = asyncio.run(run4.search_web("bitcoin price history"))
        finally:
            run4.search_searxng, run4.search_brave, run4.search_duckduckgo, run4.search_wikipedia, run4.search_hn = saved_search
        check("search_web falls back to wikipedia when ddg is empty", wiki_web and wiki_web[0]["provider"] == "wikipedia")

        async def hn_only(query, limit=8):
            return [{"title": "Show HN: Starship", "url": "https://news.ycombinator.com/item?id=1", "snippet": "Launch", "site": "news.ycombinator.com", "provider": "hn"}]

        run4.search_searxng = no_hits
        run4.search_brave = no_hits
        run4.search_duckduckgo = no_hits
        run4.search_wikipedia = wiki_only
        run4.search_hn = hn_only
        try:
            news_web = asyncio.run(run4.search_web("latest SpaceX news headlines"))
        finally:
            run4.search_searxng, run4.search_brave, run4.search_duckduckgo, run4.search_wikipedia, run4.search_hn = saved_search
        check("news queries prefer hn over wikipedia", news_web and news_web[0]["provider"] == "hn")
        check("empty web note still lets the model search", "you can search the web" in main.empty_live_note("web").lower() and "cannot search" not in main.empty_live_note("web").lower())
    finally:
        run4.SEARXNG_URL = saved_searx
        run4.BRAVE_SEARCH_API_KEY = saved_brave

    with TestClient(main.app) as client:
        home = client.get("/")
        check("home still renders", home.status_code == 200 and "Daedalus" in home.text and "Dev" in home.text)
        terms = client.get("/terms")
        check("terms list Dev and first-month prices", terms.status_code == 200 and "$15 for 30 days" in terms.text and "$4.50" in terms.text and "$7.50" in terms.text)

        owner = signup(client, "owner@gmail.com", "Owner")
        host = signup(client, "host@gmail.com", "Host")
        owner_headers = {"Authorization": "Bearer " + owner["token"]}
        host_headers = {"Authorization": "Bearer " + host["token"]}

        blocked = client.get("/dev/providers", headers=host_headers)
        check("free cannot use coding providers", blocked.status_code == 403)

        db = main.SessionLocal()
        try:
            row = db.query(main.User).filter(main.User.email == "host@gmail.com").one()
            row.plan = "dev"
            row.plan_expires_at = datetime.now(timezone.utc) + timedelta(days=30)
            db.commit()
        finally:
            db.close()

        listed = client.get("/dev/providers", headers=host_headers)
        slugs = [p["slug"] for p in (listed.json().get("providers") or [])]
        check("dev can list providers", listed.status_code == 200 and slugs == ["cursor", "copilot", "jules", "codex", "devin"], str(listed.json())[:300])
        jules = next(p for p in listed.json()["providers"] if p["slug"] == "jules")
        check("jules is enabled", jules.get("enabled") is True)
        codex = next(p for p in listed.json()["providers"] if p["slug"] == "codex")
        check("codex stays disabled", codex.get("enabled") is False)

        saved = client.post("/dev/providers/cursor", data={"key": "crsr_test_key_123456"}, headers=host_headers)
        check("cursor key stores encrypted", saved.status_code == 200 and saved.json().get("connected") is True, str(saved.json())[:240])
        db = main.SessionLocal()
        try:
            user = db.query(main.User).filter(main.User.email == "host@gmail.com").one()
            cred = db.query(run4.CodingCredential).filter(run4.CodingCredential.user_id == user.id).one()
            secret = cred.secret_enc or ""
            check("stored key is not plaintext", "crsr_test_key_123456" not in secret and len(secret) > 20)
        finally:
            db.close()

        bad_repo = client.post("/dev/launch", data={"provider": "cursor", "repo": "https://example.com/not-github", "prompt": "fix the tests"}, headers=host_headers)
        check("launch requires a github repo", bad_repo.status_code == 400)

        queued = client.post("/dev/launch", data={"provider": "cursor", "repo": "https://github.com/host/demo", "prompt": "Add a README and open a PR"}, headers=host_headers)
        check("launch returns a confirm card", queued.status_code == 200 and queued.json().get("confirm", {}).get("id") and "will not merge" in (queued.json().get("confirm") or {}).get("warning", "").lower(), str(queued.json())[:300])
        deny = client.post("/dev/confirm", data={"decision_id": queued.json()["confirm"]["id"], "approve": "0"}, headers=host_headers)
        check("deny does not launch", deny.status_code == 200 and deny.json().get("cancelled") is True)

        jules_key = client.post("/dev/providers/jules", data={"key": "jules_test_key_123456"}, headers=host_headers)
        check("jules key stores", jules_key.status_code == 200 and jules_key.json().get("connected") is True, str(jules_key.json())[:240])
        jules_launch = client.post("/dev/launch", data={"provider": "jules", "repo": "https://github.com/host/demo", "prompt": "do a thing"}, headers=host_headers)
        check("jules can queue a confirm card", jules_launch.status_code == 200 and jules_launch.json().get("confirm", {}).get("id"), str(jules_launch.json())[:300])
        codex_launch = client.post("/dev/launch", data={"provider": "codex", "repo": "https://github.com/host/demo", "prompt": "do a thing"}, headers=host_headers)
        check("codex cannot launch", codex_launch.status_code == 400)

        db = main.SessionLocal()
        try:
            host_user = db.query(main.User).filter(main.User.email == "host@gmail.com").one()
            run4.touch_dev_context(db, host_user, "https://github.com/host/demo", "Add a README and open a PR", "cursor")
            ctx = run4.shared_dev_context(db, host_user)
            check("shared context stores one repo task", ctx.get("repo") == "https://github.com/host/demo" and "README" in (ctx.get("goal") or ""), str(ctx))
            picked = run4.pick_coding_provider(db, host_user)
            check("picker prefers cursor", picked and picked.get("slug") == "cursor", str(picked))
            copilot_only = run4.pick_coding_provider(db, host_user, "jules")
            check("preferred connected provider can be chosen", copilot_only and copilot_only.get("slug") == "jules", str(copilot_only))
        finally:
            db.close()

        conv = client.post("/conversations", headers=host_headers).json()
        launched = client.post("/chat", data={"message": "fix the login bug in https://github.com/host/demo", "conversation_id": str(conv["id"])}, headers=host_headers)
        body = launched.json()
        check(
            "dev chat launch shows a confirm card",
            launched.status_code == 200
            and bool((body.get("mcp_confirm") or {}).get("id"))
            and "nothing is merged" in (body.get("reply") or "").lower(),
            str(body)[:400],
        )
        deny_chat = client.post("/chat", data={"message": "(confirmation)", "conversation_id": str(conv["id"]), "mcp_decision": body["mcp_confirm"]["id"] + ":deny"}, headers=host_headers)
        check("denying a chat launch does not start a run", deny_chat.status_code == 200 and "cancelled" in (deny_chat.json().get("reply") or "").lower(), str(deny_chat.json())[:300])

        cap = client.get("/routines", headers=host_headers).json()
        check("dev routine cap is 15", cap.get("cap") == 15, str(cap)[:200])
        made = client.post("/routines", data={"title": "Morning brief", "prompt": "Summarize overnight spaceflight news.", "interval_hours": "24"}, headers=host_headers)
        check("routine can be created", made.status_code == 200 and made.json().get("title") == "Morning brief", str(made.json())[:240])
        rid = made.json()["id"]
        paused = client.post("/routines/%d/pause" % rid, data={"paused": "1"}, headers=host_headers)
        check("routine can be paused", paused.status_code == 200 and paused.json().get("paused") is True)
        ran_now = client.post("/routines/%d/run" % rid, headers=host_headers)
        check("routine run now exists", ran_now.status_code == 200 and ran_now.json().get("id") == rid, str(ran_now.text)[:200])
        deleted = client.post("/routines/%d/delete" % rid, headers=host_headers)
        check("routine can be deleted", deleted.status_code == 200 and deleted.json().get("deleted") is True)

        free_headers = host_headers
        db = main.SessionLocal()
        try:
            row = db.query(main.User).filter(main.User.email == "host@gmail.com").one()
            row.plan = "free"
            row.plan_expires_at = None
            db.commit()
            uid = row.id
        finally:
            db.close()
        one = client.post("/routines", data={"title": "Daily", "prompt": "Say hello", "interval_hours": "24"}, headers=free_headers)
        two = client.post("/routines", data={"title": "Daily 2", "prompt": "Say hello again", "interval_hours": "24"}, headers=free_headers)
        check("free cap is 1", one.status_code == 200 and two.status_code == 400, str(two.json())[:200])

        conv = client.post("/conversations", headers=free_headers).json()
        st = client.get("/chat/status", params={"conversation_id": conv["id"]}, headers=free_headers)
        check("status includes steps", st.status_code == 200 and "steps" in st.json(), str(st.json())[:200])

        db = main.SessionLocal()
        try:
            main.usage_charge(db, db.query(main.User).filter(main.User.id == uid).one(), main.FREE_DAILY_LIMIT)
            left = main.usage_status(db, db.query(main.User).filter(main.User.id == uid).one())
            check("limit can be exhausted", left.get("remaining") == 0, str(left)[:200])
        finally:
            db.close()
        blocked_chat = client.post("/chat", data={"message": "hello again", "conversation_id": conv["id"]}, headers=free_headers)
        check("new messages block after the pool is spent", blocked_chat.status_code == 429 and blocked_chat.json().get("limit_reached") is True and "upgrade" in blocked_chat.json(), str(blocked_chat.json())[:240])

        improve = client.get("/admin/improve", cookies={"daedalus_session": owner["token"]})
        check("self-improve page renders", improve.status_code == 200 and "Self-improve" in improve.text and "Launch Cursor run" in improve.text)
        hidden = client.get("/admin/improve/data", headers=free_headers)
        check("non-owner cannot read suggestions", hidden.status_code == 404)
        data = client.get("/admin/improve/data", headers=owner_headers)
        check("owner can read suggestions", data.status_code == 200 and "suggestions" in data.json())
        health = client.get("/admin/errors/data", headers=owner_headers)
        check("admin health includes self-check", health.status_code == 200 and "self_check" in (health.json().get("health") or {}), str(health.json())[:240])
        ran = client.post("/admin/health-suite/run", headers=owner_headers)
        check("owner can run the daily suite", ran.status_code == 200 and ran.json().get("ok") is True, str(ran.json())[:240])

        main.CASHAPP_TAG = "DaedalusTest"
        main.EMAIL_USER = "receipts@example.com"
        main.EMAIL_APP_PASSWORD = "test-password"
        receipt = {"body": ""}

        def fake_imap(payment_code, expected_plan, min_dollars):
            return main.cashapp_plan_from_receipt(receipt["body"].replace("{code}", payment_code), payment_code, expected_plan, min_dollars)

        main.check_imap_for_cashapp_receipt = fake_imap
        prem = signup(client, "prem2@gmail.com", "Prem")
        prem_headers = {"Authorization": "Bearer " + prem["token"]}
        first = client.post("/create-checkout", data={"plan": "premium"}, headers=prem_headers)
        check("new account gets premium intro", first.status_code == 200 and float(first.json().get("amount") or 0) == 4.5, str(first.json())[:240])
        receipt["body"] = "Sam ($SamCash) sent you $4.50 for {code}. Balance $9.00"
        unlocked = client.post("/verify-cashapp", headers=prem_headers)
        check("intro payment unlocks premium", unlocked.status_code == 200 and unlocked.json().get("plan") == "premium", str(unlocked.json())[:240])

        friend = signup(client, "friend2@gmail.com", "Friend")
        friend_headers = {"Authorization": "Bearer " + friend["token"]}
        again = client.post("/create-checkout", data={"plan": "premium"}, headers=friend_headers)
        check("second account still offered intro at checkout", again.status_code == 200 and float(again.json().get("amount") or 0) == 4.5, str(again.json())[:240])
        receipt["body"] = "Sam ($SamCash) sent you $4.50 for {code}. Balance $9.00"
        reused = client.post("/verify-cashapp", headers=friend_headers)
        reused_body = reused.json()
        check(
            "same cash app handle gets prorated days instead of a second intro",
            reused.status_code == 200
            and reused_body.get("verified") is True
            and reused_body.get("plan") == "premium"
            and int(reused_body.get("days_left") or 0) == 16
            and "already used on this Cash App handle" in (reused_body.get("message") or ""),
            str(reused_body)[:240],
        )

        handle = run4.cashapp_sender_handle("Alex ($AlexPay) sent you $4.50 for DAED-PREMI-1-AA")
        check("cashtag is parsed", "alexpay" in handle.lower().replace("$", ""), handle)


if __name__ == "__main__":
    try:
        main_check()
        print("ALL PASS")
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
