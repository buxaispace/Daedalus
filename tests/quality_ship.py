"""Ladder, live-data routing, connector auth, and the engine guards shipped with this update."""
import math
import os
import sys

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
    check("1.1 directive is the plus pass", "checklist" not in main.get_tier_directive_for_plan("plus", "1.1").lower() or "do not" in main.get_tier_directive_for_plan("plus", "1.1").lower())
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


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = __import__("json").dumps(payload)

    def json(self):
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
    check("listed apps are the four that answered", listed == {"huggingface", "deepwiki", "context7", "microsoft-learn"})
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


if __name__ == "__main__":
    test_ladder()
    test_live()
    test_apps()
    test_engine()
    print("quality ship checks passed")
