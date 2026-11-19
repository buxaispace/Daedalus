"""Ladder, live-data routing, connector auth, and the engine guards shipped with this update."""
import asyncio
import json
import math
import os
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def test_ladder():
    check("1.0 stays the fast model", main.MODEL_FREE == "openai/gpt-oss-20b")
    check("1.1 stays groq 120b", main.MODEL_PAID == "openai/gpt-oss-120b")
    check("1.2 primary", main.OPENROUTER_MODEL_12 == "nvidia/nemotron-3-ultra-550b-a55b:free")
    check("1.2 fallback is gemma free", main.OPENROUTER_MODEL_12_FALLBACK == "google/gemma-4-31b-it:free")
    check("gemma is not primary", not main.OPENROUTER_MODEL_12.startswith("google/gemma"))
    check("price ceiling is zero", main.OPENROUTER_PROVIDER["max_price"] == {"prompt": 0, "completion": 0})
    check("provider fallbacks off", main.OPENROUTER_PROVIDER["allow_fallbacks"] is False)
    check("constant omits data_collection deny", main.OPENROUTER_PROVIDER.get("data_collection") != "deny" and "data_collection" not in main.OPENROUTER_PROVIDER)
    for mid in (main.OPENROUTER_MODEL_12, main.OPENROUTER_MODEL_12_FALLBACK):
        body = main.openrouter_12_body([{"role": "user", "content": "ping"}], 0.2, 64, "low", mid)
        prov = body["provider"]
        check("free 1.2 body omits data_collection deny for " + mid, prov.get("data_collection") != "deny" and "data_collection" not in prov)
        check("free 1.2 body keeps the price ceiling for " + mid, prov["max_price"] == {"prompt": 0, "completion": 0} and prov["allow_fallbacks"] is False)
    check("token knob is large", main.OPENROUTER_12_MAX_TOKENS >= 8192)
    check("trivial budget stays short", main.premium_12_max_tokens(4000, "trivial") <= 800)
    check("standard budget uses the knob", main.premium_12_max_tokens(2000, "standard") == main.OPENROUTER_12_MAX_TOKENS)
    check("non-hard effort stays at most medium", main.cap_free_12_reasoning("high", "standard") == "medium")
    check("hard effort respects the ceiling", main.cap_free_12_reasoning("high", "hard") == ("high" if main.OPENROUTER_12_REASONING == "high" else main.OPENROUTER_12_REASONING if main.OPENROUTER_12_REASONING in ("low", "medium") else "medium"))
    check("trivial effort is low", main.cap_free_12_reasoning("high", "trivial") == "low")
    check("helper budget floors", main._strict_12_budget(100) == min(4096, main.OPENROUTER_12_MAX_TOKENS))
    check("helper budget does not exceed the knob", main._strict_12_budget(10**9) == main.OPENROUTER_12_MAX_TOKENS)
    d11 = main.get_tier_directive_for_plan("plus", "1.1").lower()
    check("1.1 directive is the plus pass", "avoid repeated self-review" in d11 and "nemotron" not in d11)
    check("1.2 directive does not name a vendor", "nemotron" not in main.get_tier_directive_for_plan("premium", "1.2").lower() and "gemma" not in main.get_tier_directive_for_plan("premium", "1.2").lower())
    check("identity stays", "Daedalus" in main.static_instruction_prefix("premium", "1.2", False) and "AstroVectAI" in main.static_instruction_prefix("premium", "1.2", False))
    check("static prefix is cached", main.static_instruction_prefix("plus", "1.1", False) is main.static_instruction_prefix("plus", "1.1", False) or main.static_instruction_prefix("plus", "1.1", False) == main.static_instruction_prefix("plus", "1.1", False))
    prefix = main.static_instruction_prefix("free", "1.0", False)
    check("clock is outside the cached prefix", "Now:" not in prefix)

    calls = {"groq": 0, "models": []}
    saved_g, saved_o = main._strict_groq_120b, main.call_openrouter

    def fake_groq(*_a, **_k):
        calls["groq"] += 1
        return "from-120b"

    def fake_or(_msgs, _temp, _mt, _eff, model=None):
        calls["models"].append(model)
        return None

    main._strict_groq_120b = fake_groq
    main.call_openrouter = fake_or
    main.STRICT_RAISE.set(True)
    try:
        try:
            main._strict_call("1.2", [], 0.2, 100, "low")
            raise SystemExit("FAIL 1.2 should be busy")
        except main.DaedalusBusy:
            pass
        check("1.2 never called groq", calls["groq"] == 0)
        check("1.2 tried primary then gemma", calls["models"] == [main.OPENROUTER_MODEL_12, main.OPENROUTER_MODEL_12_FALLBACK])
        check("20b is not a 1.2 answer model", main.MODEL_FREE not in calls["models"])
        calls["models"].clear()
        out = main._strict_call("1.1", [], 0.2, 100, "medium")
        check("1.1 answers from groq 120b", out == "from-120b" and calls["groq"] == 1 and calls["models"] == [])
    finally:
        main._strict_groq_120b = saved_g
        main.call_openrouter = saved_o
        main.STRICT_RAISE.set(False)

    test_openrouter_429_order()
    test_fast_llm_fallback()
    test_repaired_html_persist()


def test_fast_llm_fallback():
    """Groq errors, rate limits, and empty text fall through to FAST_OPENROUTER_MODEL."""
    saved_key = main.API_KEY
    saved_failover = main.call_llm_with_failover
    saved_or = main.call_openrouter
    calls = {"or": []}

    def fake_or(_msgs, _temp, _mt, _eff, model=None, **_k):
        calls["or"].append(model)
        return "from-openrouter"

    mid = main.FAST_OPENROUTER_MODEL or main.OPENROUTER_MODEL_12_FALLBACK
    main.call_openrouter = fake_or
    main.API_KEY = "gsk-test"
    try:
        def boom(*_a, **_k):
            raise RuntimeError("Error code: 429 - rate limit")

        main.call_llm_with_failover = boom
        out = main.call_fast_llm([{"role": "user", "content": "hi"}])
        check("groq error falls back to openrouter", out == "from-openrouter" and calls["or"] == [mid])
        calls["or"].clear()

        main.call_llm_with_failover = lambda *_a, **_k: ""
        out = main.call_fast_llm([{"role": "user", "content": "hi"}])
        check("groq empty falls back to openrouter", out == "from-openrouter" and calls["or"] == [mid])
        calls["or"].clear()

        main.call_llm_with_failover = lambda *_a, **_k: "from-groq"
        out = main.call_fast_llm([{"role": "user", "content": "hi"}])
        check("groq success skips openrouter", out == "from-groq" and calls["or"] == [])
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read()
        fast = src[src.index("def call_fast_llm"):src.index("def get_reasoning_effort_for_task")]
        check("fast path logs one fallback line", "[fast] Groq failed or empty; falling back to OpenRouter" in fast)
        check("fast path uses call_openrouter helper", "call_openrouter(" in fast and "FAST_OPENROUTER_MODEL" in fast)
    finally:
        main.API_KEY = saved_key
        main.call_llm_with_failover = saved_failover
        main.call_openrouter = saved_or


def test_repaired_html_persist():
    reply = "Here is the explorer.\n\n```html\n<html><body>broken</body></html>\n```\nThanks."
    fixed = main.apply_repaired_html_to_reply(reply, "<html><body>fixed importmap</body></html>")
    check("repaired html replaces the stored artifact", "fixed importmap" in fixed and "broken" not in fixed)
    check("repaired html keeps surrounding prose", "Here is the explorer" in fixed and "Thanks." in fixed)
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read()
    check("fix_preview writes the repaired file", "save_repaired_assistant_html" in src[src.index("async def fix_preview"):src.index("@app.post(\"/upload\")")])
    page = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "index.html"), encoding="utf-8").read()
    check("client persist uses PATCH /messages", "function persistRepairedPreview" in page and 'fetch("/messages/" + mid' in page and "method: \"PATCH\"" in page)


class _Resp:
    def __init__(self, status, payload, headers=None):
        self.status_code = status
        self._payload = payload
        self.text = payload if isinstance(payload, str) else json.dumps(payload)
        self.headers = headers or {}

    def json(self):
        if isinstance(self._payload, str):
            return json.loads(self._payload)
        return self._payload


def test_openrouter_429_order():
    """Primary 429 still posts Gemma. Gemma 429 raises the busy message and does not call Groq."""
    posts = []
    mode = {"gemma": 429}
    groq_calls = {"n": 0}

    def fake_post(url, json=None, timeout=None, headers=None):
        posts.append(json)
        model = (json or {}).get("model")
        if model == main.OPENROUTER_MODEL_12:
            return _Resp(429, {"error": {"message": "temporarily rate-limited"}})
        if model == main.OPENROUTER_MODEL_12_FALLBACK:
            if mode["gemma"] == 429:
                return _Resp(429, {"error": {"message": "google/gemma-4-31b-it:free is temporarily rate-limited upstream"}})
            return _Resp(200, {"model": model, "choices": [{"message": {"content": "PONG"}, "finish_reason": "stop"}]})
        raise SystemExit("unexpected model " + str(model))

    def fake_groq(*_a, **_k):
        groq_calls["n"] += 1
        return "from-groq"

    old_key = os.environ.get("OPENROUTER_API_KEY")
    os.environ["OPENROUTER_API_KEY"] = "test-not-a-real-key"
    saved_post, saved_groq = main.httpx.post, main._strict_groq_120b
    main.httpx.post = fake_post
    main._strict_groq_120b = fake_groq
    main._OR_COOLDOWN_UNTIL.clear()
    main.STRICT_RAISE.set(True)
    try:
        try:
            main._strict_call("1.2", [{"role": "user", "content": "ping"}], 0.2, 64, "low")
            raise SystemExit("FAIL both-429 should be busy")
        except main.DaedalusBusy as exc:
            check("both 429s use the busy message", str(exc) == main.BUSY_MESSAGE)
        check("both 429s tried primary then gemma", [p["model"] for p in posts] == [main.OPENROUTER_MODEL_12, main.OPENROUTER_MODEL_12_FALLBACK])
        check("posted bodies omit data_collection deny", all((p.get("provider") or {}).get("data_collection") != "deny" and "data_collection" not in (p.get("provider") or {}) for p in posts))
        check("both 429s did not call groq", groq_calls["n"] == 0)
        posts.clear()
        main._OR_COOLDOWN_UNTIL.clear()
        mode["gemma"] = 200
        out = main._strict_call("1.2", [{"role": "user", "content": "ping"}], 0.2, 64, "low")
        check("primary 429 falls through to gemma", out == "PONG" and [p["model"] for p in posts] == [main.OPENROUTER_MODEL_12, main.OPENROUTER_MODEL_12_FALLBACK])
        check("gemma success did not call groq", groq_calls["n"] == 0)
        cooled = main.call_openrouter([{"role": "user", "content": "ping"}], 0.2, 64, "low", model=main.OPENROUTER_MODEL_12)
        check("a cooling primary is skipped", cooled is None and [p["model"] for p in posts] == [main.OPENROUTER_MODEL_12, main.OPENROUTER_MODEL_12_FALLBACK])
    finally:
        main.httpx.post = saved_post
        main._strict_groq_120b = saved_groq
        main.STRICT_RAISE.set(False)
        main._OR_COOLDOWN_UNTIL.clear()
        if old_key is None:
            os.environ.pop("OPENROUTER_API_KEY", None)
        else:
            os.environ["OPENROUTER_API_KEY"] = old_key


def test_live():
    price = main.lookup_plan("What is the bitcoin price right now?")
    check("crypto price skips the web crawl", price["web"] is False and "crypto" in price["kinds"])
    math_q = main.lookup_plan("Calculate the integral of x squared from 0 to 1.")
    check("pure math skips the web", math_q["web"] is False)
    news = main.lookup_plan("Cite sources for the latest SpaceX news.")
    check("cite and news use the web", news["web"] is True and "news" in news["kinds"])
    web_q = "What is the latest SpaceX news?"
    check(
        "standard web questions are not skipped",
        main.should_use_web_tools(web_q, main.classify_task_complexity(web_q, False), main.everyday_route(web_q)["everyday"], False, False) is True,
    )
    check("connected-app prompt exists", "connected app" in main.BASE_SYSTEM_PROMPT.lower() and "search the web" in main.WEB_CAPABILITY_NOTE.lower())
    neut = main.BASE_SYSTEM_PROMPT.lower()
    check("political neutrality in base prompt", "partisan" in neut and "loaded labels" in neut and "moralize" in neut and "well-established facts" in neut)
    check("political neutrality is in every cached prefix", "partisan" in main.static_instruction_prefix("free", "1.0", False).lower() and "partisan" in main.static_instruction_prefix("premium", "1.2", True).lower())
    check("political neutrality in agent prompt", "partisan" in main.AGENT_SYSTEM_PROMPT.lower() and "loaded labels" in main.AGENT_SYSTEM_PROMPT.lower())
    now = 1_800_000_000.0
    check("fresh headline passes", main.news_item_fresh(now - 3600, "latest news today", now=now))
    check("old headline fails a today question", not main.news_item_fresh(now - 10 * 86400, "latest news today", now=now))
    check("undated wiki is kept for an evergreen question", main.news_item_fresh(150.0, "who discovered penicillin", now=now))
    agree = main.reconcile_spot_prices([{"source": "A", "price": 100.0}, {"source": "B", "price": 101.0}])
    check("close quotes agree", agree["agree"] is True and abs(agree["price"] - 100.5) < 0.01)
    disagree = main.reconcile_spot_prices([{"source": "A", "price": 100.0}, {"source": "B", "price": 110.0}])
    check("wide quotes are not averaged", disagree["agree"] is False and "price" not in disagree)
    check("empty quotes fail soft", main.reconcile_spot_prices([])["ok"] is False)
    check("empty web note is honest", "do not invent" in main.empty_live_note("web").lower())
    check("weather needs a place", main.weather_place_name("weather in Tokyo") == "Tokyo")
    check("coingecko ids cover btc", main._COINGECKO_IDS.get("BTC") == "bitcoin")
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read()
    check("crypto quotes include coingecko", "api.coingecko.com/api/v3/simple/price" in src)
    check("open-meteo uses json headers", "geocoding-api.open-meteo.com" in src and "JSON_HEADERS" in src)
    check("citation inside range is clean", main.citation_issues("See [1] and [2].", 2) == [])
    bad = main.citation_issues("See [1] and [9].", 2)
    check("citation outside range is flagged", any("[9]" in item for item in bad))
    check("markdown links are not bracket citations", main.citation_issues("See [1](https://example.com).", 1) == [])
    stripped = main.strip_out_of_range_citations("Keep [1]. Drop [4]. ```\n[4]\n```", 1)
    check("out of range citations are removed outside code", "[4]" not in stripped.split("```")[0] and "```" in stripped)
    block = main.citation_block([{"title": "Page", "url": "https://example.com/a"}])
    check("citation block numbers the source", block.startswith("SOURCES") and "[1] Page" in block)


def test_apps():
    public = main.mcp_catalog_public()
    listed = {row["slug"] for row in public["catalog"]}
    hidden = {row["slug"]: row for row in public["unavailable"]}
    check("listed apps are the ones that answered", listed == {"huggingface", "deepwiki", "context7", "microsoft-learn", "open-meteo", "openstreetmap", "wikidata"})
    for row in public["catalog"]:
        plan = main.mcp_connect_plan(row["slug"])
        check(row["slug"] + " is listed with a tool", plan["listed"] and plan["verified_tool"] and plan["auth"] == "none" and plan["api_key_ui"] is False)
    check("github is hidden", "github" in hidden and "github" not in listed)
    github = main.mcp_connect_plan("github")
    check("github is a token, not an API key form", github["auth"] == "token" and github["api_key_ui"] is False and github["listed"] is False)
    check("github label is a personal access token", github["label"] == "Personal access token")
    check("github help does not sell an API key signup", "not an API key" in github["help"])
    for cat in main.MCP_CATALOG:
        plan = main.mcp_connect_plan(cat["slug"])
        check(cat["slug"] + " is listed or hidden", plan["listed"] or bool(plan["hidden_reason"]))
        check(cat["slug"] + " never uses an API key UI", plan["api_key_ui"] is False)
        if plan["auth"] == "oauth":
            check(cat["slug"] + " oauth has no token sheet", plan["needs_token"] is False and "API key" not in plan["label"])
        check(cat["slug"] + " auth is a real mode", plan["auth"] in ("none", "oauth", "token"))
    check("hidden copy is present", all(row["reason"] for row in public["unavailable"]))
    check("credential apps are coming soon", all(row.get("coming_soon") for row in public["unavailable"]))
    gmail = main.mcp_connect_plan("gmail")
    check("gmail is not listed", gmail["listed"] is False and gmail["coming_soon"] is True)
    check("gmail scope is read and draft only", "gmail.readonly" in main.gmail_oauth_scope() and "gmail.compose" in main.gmail_oauth_scope())
    check("gmail scope never includes send", all(banned not in main.gmail_oauth_scope() for banned in main.GMAIL_FORBIDDEN_SCOPES))
    check("gmail send is refused and drafts are not", main.mcp_gmail_would_send("send_email", {}) and main.mcp_gmail_would_send("create_draft", {}) is False)
    check("gmail send action is refused", main.mcp_gmail_would_send("gmail_action", {"action": "send"}) is True)
    check("build id is the git commit", main.BUILD_ID == main._git_head_commit() and len(main.BUILD_ID) >= 7)
    check("a key auth mode maps to token", main.mcp_auth_mode({"auth": "key"}) == "token")
    check("oauth stays oauth", main.mcp_auth_mode({"auth": "oauth"}) == "oauth")


def test_engine():
    pill = "• `speed_m_s` = `nan`"
    check("nan-only sandbox is not a verified pill", main.verified_math_pill(pill) is False)
    check("finite sandbox is a verified pill", main.verified_math_pill("• `speed_m_s` = `12.25`") is True)
    try:
        snapped = main.snap_to_sandbox("the result is 1.234", "• `result_value` = `0`\n• `result_value` = `1.235`")
    except Exception as exc:
        raise SystemExit("FAIL snap crashed: " + type(exc).__name__)
    check("snap survives a zero sandbox value", "1.23" in snapped)
    kept = main.snap_to_sandbox("use 1.234 here", "• `result_value` = `1.235`", "use 1.234 here")
    check("a number the user wrote is not snapped", "1.234" in kept)
    for width, drop in ((2, 1), (1, 2), (5, 0.2), (0.3, 4)):
        ref = main.curve_race_reference(width, drop, 9.81)
        check(f"race {width}x{drop} is finite", all(math.isfinite(v) and v > 0 for v in ref.values()))
        check(f"cycloid is fastest for {width}x{drop}", ref["cycloid"] < min(ref["straight"], ref["circle"], ref["parabola"]))
    awkward = main.curve_race_reference(float("nan"), float("inf"), 0)
    check("awkward race inputs stay finite", all(math.isfinite(v) and v > 0 for v in awkward.values()))
    check("non-finite draw is a trace failure", any("non-finite" in s for s in main.sim_trace_issues("brachistochrone bead race", [{"k": "lineTo", "bad": 1}])))
    check("NaN readout is a trace failure", any("NaN" in s for s in main.sim_trace_issues("bead race", [{"k": "text", "text": "NaN s", "x": 1, "y": 1}])))
    race = "<script>function frame(){ t += dt / 2; requestAnimationFrame(frame); } requestAnimationFrame(frame);</script>"
    issues = main.sim_entity_issues("brachistochrone bead race", race)
    check("a dividing race without isFinite is flagged", any("isFinite" in s for s in issues))
    safe = "<script>function frame(){ if (Number.isFinite(t)) t += dt / 2; requestAnimationFrame(frame);} requestAnimationFrame(frame);</script>"
    check("isFinite race is not flagged for that guard", not any("isFinite" in s and "without" in s for s in main.sim_entity_issues("bead race", safe)))
    calls = []
    saved = main._playwright_runtime_check
    main._playwright_runtime_check = lambda *a, **k: calls.append("pw") or {"errors": [], "draws": 1, "engine": "playwright", "trace": []}
    try:
        page = "<canvas id='c'></canvas><script>const c=document.getElementById('c'); const ctx=c.getContext('2d'); ctx.fillRect(1,1,2,2);</script>"
        main.render_check_html(page, user_text="pendulum")
        check("2d render does not call playwright", calls == [])
        gl = "<canvas id='c'></canvas><script>document.getElementById('c').getContext('webgl');</script>"
        main.render_check_html(gl, user_text="webgl scene")
        check("webgl may call playwright", calls == ["pw"])
    finally:
        main._playwright_runtime_check = saved
    test_node_nan_race()


def _or_ok(text, finish="stop", headers=None):
    return _Resp(200, {"model": "served", "choices": [{"message": {"content": text}, "finish_reason": finish}]}, headers)


def _or_err(status, message, headers=None):
    return _Resp(status, {"error": {"message": message}}, headers)


def _provider_is_free(body):
    prov = (body or {}).get("provider") or {}
    return (
        "data_collection" not in prov
        and prov.get("data_collection") != "deny"
        and prov.get("max_price") == {"prompt": 0, "completion": 0}
        and prov.get("allow_fallbacks") is False
    )


def _run_openrouter(queue, call):
    """Drive call_openrouter / _strict_call with a scripted httpx.post. Pause is instant. Groq is counted."""
    posts = []
    pauses = []
    groq_calls = {"n": 0}

    def fake_post(url, json=None, timeout=None, headers=None):
        posts.append(json)
        if not queue:
            raise SystemExit("unexpected openrouter post " + str((json or {}).get("model")))
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def fake_groq(*_a, **_k):
        groq_calls["n"] += 1
        return "from-groq"

    old_key = os.environ.get("OPENROUTER_API_KEY")
    os.environ["OPENROUTER_API_KEY"] = "test-not-a-real-key"
    saved = (main.httpx.post, main._or12_pause, main._strict_groq_120b, main.STRICT_RAISE.get(), main.STRICT_TIER.get())
    main.httpx.post = fake_post
    main._or12_pause = lambda seconds: pauses.append(seconds)
    main._strict_groq_120b = fake_groq
    main._OR_COOLDOWN_UNTIL.clear()
    main.STRICT_RAISE.set(True)
    try:
        return call(posts, pauses, groq_calls)
    finally:
        main.httpx.post, main._or12_pause, main._strict_groq_120b = saved[0], saved[1], saved[2]
        main.STRICT_RAISE.set(saved[3])
        main.STRICT_TIER.set(saved[4])
        main._OR_COOLDOWN_UNTIL.clear()
        if old_key is None:
            os.environ.pop("OPENROUTER_API_KEY", None)
        else:
            os.environ["OPENROUTER_API_KEY"] = old_key


def test_openrouter_retry_length_and_blocks():
    """502/503 retry once, 429 does not, a cut-off answer continues or falls through to Gemma, and Groq never answers 1.2."""
    primary = main.OPENROUTER_MODEL_12
    gemma = main.OPENROUTER_MODEL_12_FALLBACK
    check("tertiary stays empty", main.OPENROUTER_12_TERTIARY == "")
    check("chain is primary then gemma", main.openrouter_12_chain() == [primary, gemma])
    check("rate cooldown honors a short retry-after", main.openrouter_12_cooldown_seconds("rate", 12) == 12)
    check("rate cooldown caps a long retry-after", main.openrouter_12_cooldown_seconds("rate", 300) == 45)
    check("rate cooldown defaults to 20s", main.openrouter_12_cooldown_seconds("rate", None) == 20)
    check("transient cooldown is short", main.openrouter_12_cooldown_seconds("transient") == 8)
    check("a hard error does not cool down", main.openrouter_12_cooldown_seconds("hard") == 0)
    saved_fb = main.OPENROUTER_MODEL_12_FALLBACK
    saved_ter = main.OPENROUTER_12_TERTIARY
    try:
        for blocked in ("poolside/laguna-s-2.1:free", "z-ai/glm-4.5-air:free", "openai/gpt-oss-120b", "groq/llama-3.3-70b"):
            main.OPENROUTER_12_TERTIARY = blocked
            main.OPENROUTER_MODEL_12_FALLBACK = blocked
            chain = main.openrouter_12_chain()
            check("blocked id stays off the 1.2 chain: " + blocked, blocked not in chain and primary in chain and all(x.endswith(":free") for x in chain))
    finally:
        main.OPENROUTER_MODEL_12_FALLBACK = saved_fb
        main.OPENROUTER_12_TERTIARY = saved_ter
    check("chain restored", main.openrouter_12_chain() == [primary, gemma])

    def no_groq_names(posts):
        blob = " ".join(str(p.get("model") or "") for p in posts).lower()
        return "groq" not in blob and "glm" not in blob and "laguna" not in blob and "gpt-oss" not in blob

    def recover(posts, pauses, groq_calls):
        out = main.call_openrouter([{"role": "user", "content": "ping"}], 0.2, 64, "low", model=primary)
        check("502 retries once then keeps the answer", out == "recovered" and [p["model"] for p in posts] == [primary, primary])
        check("502 backoff is the short pause", pauses == [main._OR12_BACKOFF_S])
        check("502 bodies stay free", all(_provider_is_free(p) for p in posts) and no_groq_names(posts))
        check("502 recovery did not call groq", groq_calls["n"] == 0)

    _run_openrouter([_or_err(502, "bad gateway"), _or_ok("recovered")], recover)

    def overloaded(posts, pauses, groq_calls):
        out = main.call_openrouter([{"role": "user", "content": "ping"}], 0.2, 64, "low", model=primary)
        check("overloaded 500 retries once", out == "back" and len(posts) == 2 and pauses == [main._OR12_BACKOFF_S])
        check("overloaded retry did not call groq", groq_calls["n"] == 0)

    _run_openrouter([_or_err(500, "provider overloaded"), _or_ok("back")], overloaded)

    def both_down(posts, pauses, groq_calls):
        try:
            main._strict_call("1.2", [{"role": "user", "content": "ping"}], 0.2, 64, "low")
            raise SystemExit("FAIL both-503 should be busy")
        except main.DaedalusBusy as exc:
            check("both transient failures use the busy message", str(exc) == main.BUSY_MESSAGE)
        check("each model is retried once then Gemma", [p["model"] for p in posts] == [primary, primary, gemma, gemma])
        check("busy path did not call groq", groq_calls["n"] == 0 and no_groq_names(posts))
        check("busy bodies omit data_collection deny", all(_provider_is_free(p) for p in posts))

    _run_openrouter([_or_err(503, "temporarily unavailable")] * 4, both_down)

    def gemma_after_gateway(posts, pauses, groq_calls):
        out = main._strict_call("1.2", [{"role": "user", "content": "ping"}], 0.2, 64, "low")
        check("gateway failure still gives Gemma a real try", out == "from gemma" and [p["model"] for p in posts] == [primary, primary, gemma])
        check("Gemma after a gateway failure did not call groq", groq_calls["n"] == 0)

    _run_openrouter([_or_err(504, "gateway timeout"), _or_err(504, "gateway timeout"), _or_ok("from gemma")], gemma_after_gateway)

    def timeout_once(posts, pauses, groq_calls):
        out = main.call_openrouter([{"role": "user", "content": "ping"}], 0.2, 64, "low", model=primary)
        check("a timeout retries once", out == "after timeout" and len(posts) == 2 and pauses == [main._OR12_BACKOFF_S])
        check("timeout retry did not call groq", groq_calls["n"] == 0)
        check("a real timeout does not retry", main._or12_retry_transient(TimeoutError("timed out"), 22.0, 0) is False)
        check("an instant timeout still retries", main._or12_retry_transient(TimeoutError("timed out"), 0.01, 0) is True)

    _run_openrouter([TimeoutError("timed out"), _or_ok("after timeout")], timeout_once)

    def hard_then_gemma(posts, pauses, groq_calls):
        out = main._strict_call("1.2", [{"role": "user", "content": "ping"}], 0.2, 64, "low")
        cooled = primary in main._OR_COOLDOWN_UNTIL and main._OR_COOLDOWN_UNTIL[primary] > __import__("time").monotonic()
        check("a 404 still reaches Gemma", out == "gemma answer" and [p["model"] for p in posts] == [primary, gemma])
        check("a 404 does not cool the primary down", not cooled and pauses == [])
        check("404 path did not call groq", groq_calls["n"] == 0)

    _run_openrouter([_or_err(404, "No endpoints found"), _or_ok("gemma answer")], hard_then_gemma)

    def rate_header(posts, pauses, groq_calls):
        before = __import__("time").monotonic()
        out = main.call_openrouter([{"role": "user", "content": "ping"}], 0.2, 64, "low", model=primary)
        left = main._OR_COOLDOWN_UNTIL.get(primary, 0) - before
        check("429 posts once and skips the same model", out is None and len(posts) == 1 and pauses == [])
        check("429 cooldown follows retry-after", 11 <= left <= 14)
        check("429 body stays free", _provider_is_free(posts[0]) and groq_calls["n"] == 0)

    _run_openrouter([_or_err(429, "rate-limited", {"retry-after": "12"})], rate_header)

    long = ("The derivation keeps going and the working stays attached to the result. " * 4).strip()
    check("continuation fixture is long enough", len(long) >= 180)

    def continued(posts, pauses, groq_calls):
        out = main.call_openrouter([{"role": "user", "content": "derive"}], 0.2, 64, "medium", model=primary)
        check("a long cutoff is continued once", out is not None and long in out and "boxed result is 4" in out)
        check("continuation does not call Gemma", [p["model"] for p in posts] == [primary, primary])
        check("continuation uses the full 1.2 budget at low effort", posts[1]["max_tokens"] == main.OPENROUTER_12_MAX_TOKENS and posts[1]["reasoning"]["effort"] == "low")
        check("continuation did not call groq", groq_calls["n"] == 0 and _provider_is_free(posts[1]))

    _run_openrouter([_or_ok(long, "length"), _or_ok(" The boxed result is 4.", "stop")], continued)

    def short_low(posts, pauses, groq_calls):
        out = main._strict_call("1.2", [{"role": "user", "content": "ping"}], 0.2, 64, "low")
        check("a short low-effort cutoff falls through to Gemma", out == "gemma finished" and [p["model"] for p in posts] == [primary, gemma])
        check("short cutoff did not call groq", groq_calls["n"] == 0)

    _run_openrouter([_or_ok("cut", "length"), _or_ok("gemma finished")], short_low)

    def regen_then_gemma(posts, pauses, groq_calls):
        out = main._strict_call("1.2", [{"role": "user", "content": "ping"}], 0.2, 64, "high")
        check("a short medium cutoff retries once at low effort then uses Gemma", out == "gemma finished" and [p["model"] for p in posts] == [primary, primary, gemma])
        check("the low-effort retry spends the full budget", posts[1]["max_tokens"] == main.OPENROUTER_12_MAX_TOKENS and posts[1]["reasoning"]["effort"] == "low")
        check("regen path did not call groq", groq_calls["n"] == 0 and all(_provider_is_free(p) for p in posts))

    _run_openrouter([_or_ok("cut", "length"), _or_ok("still cut", "length"), _or_ok("gemma finished")], regen_then_gemma)

    def refused(posts, pauses, groq_calls):
        out = main.call_openrouter([{"role": "user", "content": "ping"}], 0.2, 64, "low", model="poolside/laguna-s-2.1:free")
        check("Laguna is refused before a post", out is None and posts == [])
        main.STRICT_TIER.set("1.2")
        try:
            main.call_llm_with_failover(main.MODEL_PAID, [{"role": "user", "content": "ping"}], 0.2, 80, False, "low")
            raise SystemExit("FAIL 1.2 failover should be busy")
        except main.DaedalusBusy as exc:
            check("120b failover on 1.2 is the busy message", str(exc) == main.BUSY_MESSAGE)
        check("120b failover on 1.2 never called groq", groq_calls["n"] == 0 and [p["model"] for p in posts] == [primary, gemma])
        check("failover bodies omit data_collection deny", all(_provider_is_free(p) for p in posts))

    _run_openrouter([_or_err(429, "rate-limited"), _or_err(429, "rate-limited")], refused)


def test_hemisphere_and_news():
    check("west longitude uses W", main.format_lat_lon(25.76, -81.84) == "25.76° N, 81.84° W")
    check("south latitude uses S", main.format_lat_lon(-33.87, 151.21) == "33.87° S, 151.21° E")
    check("zero is north and east", main.format_lat_lon(0, 0) == "0.00° N, 0.00° E")
    signed = main.normalize_coordinate_hemispheres("Miami is near -81.84° E and Sydney is near -33.87° N.")
    check("a negative longitude is rewritten west", "81.84° W" in signed and "-81.84° E" not in signed)
    check("a negative latitude is rewritten south", "33.87° S" in signed and "-33.87° N" not in signed)
    check("an unsigned hemisphere letter stays", main.normalize_coordinate_hemispheres("81.84° W and 40.71° N") == "81.84° W and 40.71° N")
    fenced = "outside -81.84° E\n```\nkeep -81.84° E\n```\n"
    fixed_fence = main.normalize_coordinate_hemispheres(fenced)
    check("code fences keep signed coordinates", "outside 81.84° W" in fixed_fence and "```\nkeep -81.84° E\n```" in fixed_fence)

    q = "Cite sources for the latest SpaceX news today"
    check("a real SpaceX headline stays relevant", main.source_is_relevant({"title": "SpaceX to attempt Starship catch", "snippet": ""}, q))
    check("a starship headline counts for spacex news", main.source_is_relevant({"title": "Starship update", "snippet": "Flight 11"}, q))
    check("a headline without the topic is dropped", not main.source_is_relevant({"title": "NASA announces a budget hearing", "snippet": "committee"}, q))
    check("news focus keeps the proper noun", main.news_focus_query(q) == "SpaceX")

    gdelt_ts = main.parse_gdelt_seendate("20261022T120000Z")
    now = gdelt_ts + 3600
    check("gdelt seendate is a clock time", gdelt_ts > 1_000_000_000)
    gdelt = main.articles_from_gdelt({
        "articles": [
            {"url": "https://www.theguardian.com/science/spacex-today", "title": "SpaceX rolls Starship", "domain": "theguardian.com", "seendate": "20261022T120000Z"},
            {"url": "https://news.google.com/rss/articles/abc", "title": "SpaceX via Google", "domain": "news.google.com", "seendate": "20261022T120000Z"},
            {"url": "https://www.nytimes.com/stale-gdelt-spacex", "title": "SpaceX years ago", "domain": "nytimes.com", "seendate": "20240101T000000Z"},
        ]
    })
    check("gdelt parser keeps the article and drops the google redirect", [a["url"] for a in gdelt] == ["https://www.theguardian.com/science/spacex-today", "https://www.nytimes.com/stale-gdelt-spacex"])
    hn = main.articles_from_hn({
        "hits": [{"title": "SpaceX catch attempt", "url": "https://example.com/hn-spacex", "created_at": "2026-10-22T12:05:00Z", "objectID": "1"}]
    })
    check("hn parser keeps a clock time", hn and hn[0]["ts"] > 1_000_000_000 and "Hacker News" in hn[0]["title"])
    reuters = [
        {"title": "SpaceX flight window", "url": f"https://www.reuters.com/spacex-{i}", "snippet": "SpaceX", "site": "reuters.com", "ts": now - 1000 * (i + 1)}
        for i in range(3)
    ]
    others = [
        {"title": "SpaceX pad", "url": "https://www.bbc.com/news/spacex-pad", "snippet": "SpaceX", "site": "bbc.com", "ts": now - 1500},
        {"title": "SpaceX engine", "url": "https://apnews.com/article/spacex-engine", "snippet": "SpaceX", "site": "apnews.com", "ts": now - 2500},
        {"title": "SpaceX wire", "url": "https://news.google.com/rss/articles/wire", "snippet": "SpaceX", "site": "CNN", "ts": now - 400},
        {"title": "SpaceX (Wikipedia)", "url": "https://en.wikipedia.org/wiki/SpaceX", "snippet": "SpaceX", "site": "en.wikipedia.org", "ts": 150.0},
    ]
    ranked = main.assemble_news_sources([gdelt, hn, reuters, others], q, limit=8, now=now)
    urls = [s["url"] for s in ranked]
    hosts = [(urllib.parse.urlparse(u).hostname or "") for u in urls]
    check("fresh news keeps several sources", len(ranked) >= 4, str(len(ranked)))
    check("fresh news keeps several domains", len({h[4:] if h.startswith("www.") else h for h in hosts}) >= 3, str(hosts))
    check("one domain is capped at two", sum("reuters.com" in h for h in hosts) <= 2)
    check("stale dated news is dropped", not any("stale" in u or "years" in (s.get("title") or "") for s, u in zip(ranked, urls)))
    check("undated wiki waits behind dated articles", "en.wikipedia.org" not in hosts)
    check("dated direct articles lead", hosts and "news.google.com" not in hosts[0] and main._direct_article(ranked[0]) == 1)

    fresh = datetime.now(timezone.utc) - timedelta(hours=5)
    stale = datetime.now(timezone.utc) - timedelta(days=40)
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

    def rfc(dt):
        return f"{dt.day} {months[dt.month - 1]} {dt.year} {dt.strftime('%H:%M:%S')} GMT"

    bing_xml = f"""<?xml version="1.0"?><rss><channel>
<item><title>SpaceX to attempt Starship catch</title><link>https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fwww.reuters.com%2Fworld%2Fspacex-starship-catch</link><description>SpaceX Starship</description><pubDate>{rfc(fresh)}</pubDate></item>
<item><title>SpaceX pads the next flight</title><link>https://www.bbc.com/news/spacex-pad-live</link><description>SpaceX</description><pubDate>{rfc(fresh)}</pubDate></item>
<item><title>SpaceX engine test</title><link>https://apnews.com/article/spacex-engine-live</link><description>SpaceX</description><pubDate>{rfc(fresh)}</pubDate></item>
<item><title>SpaceX old clipping</title><link>https://www.nytimes.com/old-spacex-clip</link><description>SpaceX</description><pubDate>{rfc(stale)}</pubDate></item>
</channel></rss>"""
    google_xml = f"""<?xml version="1.0"?><rss><channel><item>
<title>SpaceX headline wire</title><link>https://news.google.com/rss/articles/xyz</link><description>SpaceX</description><pubDate>{rfc(fresh)}</pubDate><source url="https://www.reuters.com">Reuters</source>
</item></channel></rss>"""
    iso = fresh.strftime("%Y-%m-%dT%H:%M:%SZ")
    gdelt_iso = fresh.strftime("%Y%m%dT%H%M%SZ")
    payloads = {
        "spaceflight": {"results": [{"title": "SpaceX Starship update", "url": "https://spaceflightnow.com/spacex-update", "summary": "SpaceX Starship", "news_site": "Spaceflight Now", "published_at": iso}]},
        "gdelt": {"articles": [{"url": "https://www.theguardian.com/science/spacex-live", "title": "SpaceX live roll", "domain": "theguardian.com", "seendate": gdelt_iso}]},
        "hn": {"hits": [{"title": "SpaceX catch attempt", "url": "https://example.com/hn-spacex-live", "created_at": iso, "objectID": "9"}]},
    }

    class _Net:
        def __init__(self):
            self.urls = []

        async def get(self, url, **_kwargs):
            self.urls.append(url)
            if "spaceflightnewsapi.net" in url:
                return _Resp(200, payloads["spaceflight"])
            if "bing.com/news" in url:
                return _Resp(200, bing_xml)
            if "news.google.com" in url:
                return _Resp(200, google_xml)
            if "gdeltproject.org" in url:
                return _Resp(200, payloads["gdelt"])
            if "hn.algolia.com" in url and "search_by_date" in url:
                return _Resp(200, payloads["hn"])
            return _Resp(404, {"ok": False})

        async def post(self, url, **_kwargs):
            self.urls.append(url)
            return _Resp(404, "")

    saved_http = main.get_shared_http
    main.TELEMETRY_CACHE.clear()
    client = _Net()
    main.get_shared_http = lambda: client
    try:
        found = asyncio.run(main.execute_python_rag(q, max_sources=4, deep_niche=True, crawl_count=1))
    finally:
        main.get_shared_http = saved_http
        main.TELEMETRY_CACHE.clear()
    found_urls = [s.get("url") or "" for s in found]
    found_hosts = {(urllib.parse.urlparse(u).hostname or "").removeprefix("www.") for u in found_urls}
    check("news fetch returns several real sources", len(found) >= 4, str(found_urls))
    check("news fetch spans several domains", len(found_hosts - {"news.google.com"}) >= 3, str(found_hosts))
    check("bing redirect is unwrapped to the article", "https://www.reuters.com/world/spacex-starship-catch" in found_urls)
    check("stale clipping is not cited", not any("old-spacex" in u for u in found_urls))
    check("news fetch asked GDELT and Hacker News", any("gdeltproject.org" in u for u in client.urls) and any("search_by_date" in u for u in client.urls))


def test_quality_repairs():
    fixed, issues = main.apply_math_quantity_checks("2 * sin(0.5) = 0.50", None, "calculate")
    check("a wrong numeric result is corrected", "0.958" in fixed and "0.50" not in fixed and issues == [], fixed)
    kept, kept_issues = main.apply_math_quantity_checks("2 * sin(0.5) = 0.9589", None, "calculate")
    check("a close numeric result stays", kept == "2 * sin(0.5) = 0.9589" and kept_issues == [], kept)
    check("degree sine is accepted", not main.expression_result_mismatches("sin(30°) = 0.5"))
    deg_fixed, deg_issues = main.apply_math_quantity_checks("sin(30°) = 0.2", None, "calculate")
    check("a wrong degree result is corrected", "0.5" in deg_fixed and "0.2" not in deg_fixed and deg_issues == [], deg_fixed)
    fenced_math = main.correct_numeric_expressions("keep 2 * sin(0.5) = 0.50\n```\n2 * sin(0.5) = 0.50\n```")
    check("numeric repair leaves code fences", "```\n2 * sin(0.5) = 0.50\n```" in fenced_math and "0.958" in fenced_math.split("```")[0])
    local = main.local_math_sandbox("Calculate sin(30°) * 2.")
    named = {n: v for n, v, _ in main.sandbox_named_values(local)}
    check("a pure expression is sandboxed locally", abs(named.get("expression_value", 0) - 1) < 1e-9, local or "")
    check("the local sandbox covers that expression", main.local_covers_prompt("Calculate sin(30°) * 2.", local))

    prompt = "You must box each final result, show the derivation, and cite sources. Provide at least 3 sources."
    items = main.derive_checklist_heuristic(prompt)
    blob = " | ".join(items).lower()
    check("checklist keeps the count", "at least 3" in blob, blob)
    check("checklist keeps the box", "box each final result" in blob, blob)
    check("checklist keeps the derivation", "derivation" in blob, blob)
    check("checklist keeps the cite", "cite only fetched sources" in blob, blob)
    covered = "a = 1\nb = 2\n\\boxed{3}"
    gaps = main.checklist_gaps(["box each final result", "show the derivation steps before the result"], covered)
    check("boxed work is not a checklist gap", gaps == [], str(gaps))
    missing = main.checklist_gaps(["box each final result", "show the derivation steps before the result"], "The answer is ready.")
    check("missing box and derivation are gaps", len(missing) == 2, str(missing))

    html = "<canvas id='c'></canvas><script>const ctx=document.getElementById('c').getContext('2d'); ctx.fillText('NaN s', 10, 20);</script>"
    check("a hardcoded NaN readout is flagged", bool(main.static_nonfinite_readout_issues(html)))
    static_issues = main.sim_static_issues("bead readout", html)
    check("NaN readout leads the static issues", bool(static_issues) and "NaN" in static_issues[0], str(static_issues))
    pol = dict(main.review_policy("premium"))
    pol["repairs"] = 0
    _reply, info = main.render_and_repair("show a readout", "```html\n" + html + "\n```", pol)
    check("NaN readout fails the render check without a repair", info.get("checked") and info.get("repairs") == 0 and any("NaN" in s for s in info.get("issues_before") or []), str(info.get("issues_before"))[:300])


def test_node_nan_race():
    """Run a brachistochrone page that integrates to NaN through the node harness."""
    if not main.shutil.which("node"):
        print("SKIP node nan race (node not installed)")
        return
    finite = """<canvas id="c" width="800" height="600"></canvas><script>
const c = document.getElementById("c"); const ctx = c.getContext("2d");
let x = 40;
function frame(){
  x += 4;
  ctx.beginPath(); ctx.arc(x, 180, 8, 0, 6.28); ctx.fill();
  ctx.fillText("bead 0.81 s", 24, 40);
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
</script>"""
    nan_page = """<canvas id="c" width="800" height="600"></canvas><script>
const c = document.getElementById("c"); const ctx = c.getContext("2d");
let x = 40;
function frame(){
  x = Math.sqrt(-1);
  ctx.beginPath(); ctx.arc(x, 220, 8, 0, 6.28); ctx.fill();
  ctx.fillText(String(x) + " s", 24, 40);
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
</script>"""
    ok = main._node_runtime_check(finite, "brachistochrone bead race")
    bad = main._node_runtime_check(nan_page, "brachistochrone bead race")
    check("node ran the finite race", ok is not None and ok.get("engine") == "node", str(ok)[:240])
    check("node ran the nan race", bad is not None and bad.get("engine") == "node", str(bad)[:240])
    finite_issues = main.sim_trace_issues("brachistochrone bead race", (ok or {}).get("trace") or [])
    nan_issues = main.sim_trace_issues("brachistochrone bead race", (bad or {}).get("trace") or [])
    check("finite node trace is not a NaN failure", not any("non-finite" in s or "NaN" in s for s in finite_issues), str(finite_issues)[:300])
    check("nan node trace fails", any("non-finite" in s or "NaN" in s for s in nan_issues), str(nan_issues)[:300])
    rendered = main.render_check_html(nan_page, user_text="brachistochrone bead race")
    check("nan race fails the render check on node", rendered.get("engine") == "node" and not rendered.get("ok"), str(rendered.get("issues"))[:300])


def test_curve_race_page():
    """The brachistochrone page descends, the beads move, and the leaderboard gets finite times."""
    user = "Build an interactive canvas brachistochrone bead race. End point 2 m right and 1 m lower, g = 9.81. Press Race."
    for width, drop in ((2, 1), (1, 2), (5, 0.2), (0.3, 4)):
        tracks = main.curve_race_tracks(width, drop, 9.81)
        ref = main.curve_race_reference(width, drop, 9.81)
        check(f"tracks {width}x{drop} are the four curves", [t["key"] for t in tracks] == ["cycloid", "circle", "parabola", "straight"])
        start = (tracks[0]["pts"][0][0], tracks[0]["pts"][0][1])
        end = (tracks[0]["pts"][-1][0], tracks[0]["pts"][-1][1])
        check(f"tracks {width}x{drop} finish lower than the start", end[1] > start[1] + 24, str((start, end)))
        for track in tracks:
            pts = track["pts"]
            check(f"{track['key']} {width}x{drop} shares the start and finish", (pts[0][0], pts[0][1]) == start and (pts[-1][0], pts[-1][1]) == end)
            check(f"{track['key']} {width}x{drop} stays on the canvas", all(8 <= p[0] <= 792 and 8 <= p[1] <= 592 for p in pts), str(pts[0]) + " " + str(pts[-1]))
            jump = max(math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]) for i in range(1, len(pts)))
            check(f"{track['key']} {width}x{drop} is one continuous stroke", jump < 80, str(jump))
            check(f"{track['key']} {width}x{drop} time matches the reference", abs(track["time"] - ref[track["key"]]) < 1e-4)
        check(f"cycloid screen time is fastest for {width}x{drop}", tracks[0]["time"] < min(t["time"] for t in tracks[1:]))
    page = main.curve_race_html(2, 1, 9.81)
    check("race page marks itself", "daedalus-curve-race" in page and 'id="leaderboard"' in page and 'id="race"' in page)
    prose = "The cycloid is fastest, about 0.81 s.\n```html\n<canvas id='c'></canvas><script>ctx.scale(1, -1);</script>\n```"
    swapped = main.apply_curve_race_page(prose, user)
    check("a broken race artifact is replaced", "daedalus-curve-race" in swapped and "ctx.scale" not in swapped and swapped.startswith("The cycloid is fastest"))
    check("installing the race page is idempotent", main.apply_curve_race_page(swapped, user) == swapped)
    plain = "The cycloid time is 0.81 s."
    check("a cycloid number with no preview is left alone", main.apply_curve_race_page(plain, "What is the cycloid time for 2 m right and 1 m lower?") == plain)
    check("a three.js race is left to the WebGL path", main.apply_curve_race_page(plain, "Build a three.js brachistochrone") == plain)
    west = main._geo_pair(28.39, -81.84)
    check("west longitudes use W", west.endswith("W") and "E" not in west and "81.84" in west, west)
    check("south latitudes use S", main._geo_pair(-33.87, 151.21).startswith("33.87° S") and main._geo_pair(-33.87, 151.21).endswith("E"))
    if not main.shutil.which("node"):
        print("SKIP curve race node harness (node not installed)")
        return
    blank = """<canvas id="c" width="800" height="600"></canvas><button id="race">Race</button><div id="leaderboard"></div><script>
document.getElementById("race").addEventListener("click", function () {
  const ctx = document.getElementById("c").getContext("2d");
  ctx.beginPath(); ctx.arc(120, 80, 8, 0, 6.28); ctx.fill();
});
</script>"""
    blank_render = main.render_check_html(blank, user_text=user)
    check("a canvas that waits for Race is flagged", any("blank until Race" in s for s in blank_render.get("issues") or []), str(blank_render.get("issues"))[:400])
    rendered = main.render_check_html(page, user_text=user)
    check("canonical race page passes the node render check", rendered.get("engine") == "node" and rendered.get("ok"), str(rendered.get("issues"))[:800])
    calls = []
    saved = main.run_patch_heal_pass
    main.run_patch_heal_pass = lambda *a, **k: calls.append("repair")
    try:
        trace = []
        reply, info = main.render_and_repair(user, prose, {"enabled": True, "repairs": 2, "runtime": True, "repair_budget_s": 12}, trace=trace)
    finally:
        main.run_patch_heal_pass = saved
    check("repair installs the curve race page", "daedalus-curve-race" in reply and "Curve Race Page" in trace, reply[:180])
    check("the installed page has no render issues", info.get("issues_after") == [], str(info.get("issues_after"))[:800])
    check("a passing race page does not call the repair model", calls == [] and info.get("repairs") == 0, str(calls))


def test_plan_badge():
    """Free, Plus, and Premium keep Sol and Astra hidden even when the server list is the commander set."""
    chrome = main.shutil.which("google-chrome") or main.shutil.which("google-chrome-stable") or main.shutil.which("chromium")
    if not chrome:
        print("SKIP plan badge DOM (chrome not installed)")
        return
    import subprocess
    import tempfile
    script = r"""
<script>
try {
  document.getElementById("landing").classList.remove("open");
  document.getElementById("auth-screen").style.display = "none";
  document.getElementById("chat-screen").style.display = "flex";
  const out = [];
  const check = (name, ok) => out.push((ok ? "PASS " : "FAIL ") + name);
  const commanderModels = ["daedalus-1.0", "daedalus-1.1", "daedalus-1.2", "daedalus-sol", "daedalus-astra"];
  const hidden = (id) => getComputedStyle(document.getElementById(id)).display === "none";
  const badge = () => document.getElementById("plan-badge").textContent;
  window.__daedalusSetPlan("premium", commanderModels);
  check("premium badge is premium", badge() === "premium");
  check("premium hides sol", hidden("tab-sol"));
  check("premium hides astra", hidden("tab-astra"));
  check("premium keeps 1.2", !document.getElementById("tab-1-1").classList.contains("locked") && !hidden("tab-1-1"));
  window.__daedalusSetPlan("premium", ["daedalus-1.0"]);
  check("stale server list still shows 1.2", !document.getElementById("tab-1-1").classList.contains("locked"));
  check("stale server list still hides sol", hidden("tab-sol") && hidden("tab-astra"));
  window.__daedalusSetPlan("plus", commanderModels);
  check("plus badge is plus", badge() === "plus");
  check("plus hides sol and astra", hidden("tab-sol") && hidden("tab-astra"));
  window.__daedalusSetPlan("free", commanderModels);
  check("free badge is free", badge() === "free");
  check("free hides sol and astra", hidden("tab-sol") && hidden("tab-astra"));
  window.__daedalusSetPlan("pilot", commanderModels);
  check("pilot badge is pilot", badge() === "pilot");
  check("pilot hides sol until sold", hidden("tab-sol") && hidden("tab-astra"));
  window.__daedalusSetPlan("commander", commanderModels);
  check("commander badge is commander", badge() === "commander");
  check("commander hides sol and astra until sold", hidden("tab-sol") && hidden("tab-astra"));
  document.body.insertAdjacentHTML("beforeend", "<pre id='badge-results'>" + out.join("\n") + "</pre>");
} catch (err) {
  document.body.insertAdjacentHTML("beforeend", "<pre id='badge-results'>FAIL exception " + err.message + "</pre>");
}
</script>
"""
    html = main.templates.get_template("index.html").render(
        build_id="test", daedalus_version="test", free_daily_limit=25, plus_weekly_limit=400, plus_heavy_cost=2,
        pilot_price=0, commander_price=0, pilot_model="", commander_model="",
        pilot_prompt_cap="0", pilot_completion_cap="0", commander_prompt_cap="0", commander_completion_cap="0",
    )
    html = html.replace("<head>", "<head><script>window.requestAnimationFrame=function(){return 0;};window.setInterval=function(){return 0;};</script>", 1)
    html = html.replace("</body>", script + "</body>")
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "badge.html")
        with open(path, "w") as fh:
            fh.write(html)
        proc = subprocess.Popen(
            [chrome, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", "--disable-dev-shm-usage",
             "--user-data-dir=" + os.path.join(td, "profile"), "--dump-dom", "file://" + path],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )
        try:
            blob, _err = proc.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            blob, _err = proc.communicate()
    blob = blob or ""
    start = blob.find("id=\"badge-results\"")
    chunk = blob[start:start + 1200] if start >= 0 else (proc.stderr or "")[-500:]
    check("plan badge DOM ran", "PASS premium badge is premium" in blob and "FAIL" not in chunk, chunk.replace("\n", " | ")[:500])


if __name__ == "__main__":
    test_ladder()
    test_openrouter_retry_length_and_blocks()
    test_live()
    test_hemisphere_and_news()
    test_apps()
    test_engine()
    test_quality_repairs()
    test_curve_race_page()
    test_plan_badge()
    print("quality ship checks passed")
