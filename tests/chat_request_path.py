"""Execution coverage for the ordinary 1.2 reply path and empty retrieval.

These tests call POST /chat. They do not score a live model. The language model,
search, and page fetches are fixtures. A 200 here means the request finished,
not that a production answer was accurate.
"""
import io
import os
import sys
import tempfile
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-chat-path"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["SIGNUP_GLOBAL_PER_10MIN"] = "100"
os.environ["SIGNUP_GLOBAL_PER_HOUR"] = "100"
os.environ["SIGNUP_IP_PER_10MIN"] = "20"

import main
import run5
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


class OfflineHTTP:
    async def get(self, *args, **kwargs):
        raise main.httpx.ConnectError("offline fixture")

    async def post(self, *args, **kwargs):
        raise main.httpx.ConnectError("offline fixture")


SEEN = {"messages": [], "verify": 0}


def _capture_messages(messages):
    if isinstance(messages, list):
        SEEN["messages"].append(messages)


def fake_llm(*args, **kwargs):
    messages = kwargs.get("messages")
    if messages is None:
        for arg in args:
            if isinstance(arg, list):
                messages = arg
                break
    _capture_messages(messages)
    return "Fixture reply. This text does not claim a live version, distance, or statute."


def fake_openrouter(*args, **kwargs):
    messages = kwargs.get("messages")
    if messages is None and len(args) > 0 and isinstance(args[0], list):
        messages = args[0]
    _capture_messages(messages)
    return fake_llm()


async def fake_search(query, limit=8):
    SEEN.setdefault("queries", []).append(query or "")
    q = (query or "").lower()
    if "widgetcalc" in q:
        return [{
            "title": "WidgetCalc notes",
            "url": "https://example.com/widgetcalc",
            "snippet": "WidgetCalc is a fixture page. It lists no distances or statutes.",
            "content": "WidgetCalc is a fixture page. It lists no distances or statutes.",
            "site": "example.com",
        }]
    return []


async def fake_verify(raw, user_text):
    SEEN["verify"] += 1
    if SEEN.get("verify_boom"):
        raise RuntimeError("optional verify failed")
    return raw, [], []


def joined_system(messages):
    parts = []
    for msg in messages or []:
        if isinstance(msg, dict) and msg.get("role") == "system":
            parts.append(str(msg.get("content") or ""))
    return "\n".join(parts)


def ordinary(prompt):
    stem = main.is_stem_or_coding_query(prompt) or bool(main.RUN_REQUEST.search(prompt))
    complexity = main.classify_task_complexity(prompt, stem, None)
    return main.is_ordinary_12_turn("1.2", complexity, stem, False, prompt, "premium")


def main_check():
    check("precision rule is shared", "statute names" in run5.unsourced_precision_rule() and "do not invent" in run5.unsourced_precision_rule().lower())
    web = run5.honest_failure("web")
    news = run5.honest_failure("news")
    check("empty web note does not name a provider", "duckduckgo ran" not in web.lower() and "you can search the web" in web.lower() and "cannot search" not in web.lower() and "do not invent" in web.lower())
    check("empty news note does not name a provider", "duckduckgo ran" not in news.lower() and "you can search the web" in news.lower())
    check("base prompt keeps the neutrality line and limits unsourced specifics", "well-established facts" in main.BASE_SYSTEM_PROMPT.lower() and "statute names" in main.BASE_SYSTEM_PROMPT.lower())
    index, _cited = main.live_web_index_payload(
        [{"title": "Fixture", "url": "https://example.com/a", "snippet": "No distances here.", "site": "example.com"}],
        "Cite a source for the latest WidgetCalc documentation.",
    )
    check("source index does not invite unsourced historical filler", "without saying the sources omit" not in index.lower() and "statute names" in index.lower())
    subset = main.latex_to_unicode(r"B \subseteq R")
    check("subseteq becomes a symbol", "⊆" in subset and "subseteq" not in subset, subset)
    sets = main.latex_to_unicode(r"Let L = \{r_1, r_2\}.")
    check("set braces survive an equals sign", "{" in sets and "}" in sets and sets.count("Let L") == 1, sets)
    stutter = "Let L =  Let L = (r1)."
    check("plain stutter is not introduced by the converter", main.latex_to_unicode(stutter) == stutter)
    tax = "A $120 item gets 25% off, then 8% sales tax. What is the final price? Show the calculation."
    clock = "It is 18:05. What time is it after 2 hours and 47 minutes?"
    dice = "A fair six-sided die is rolled twice. Given that at least one roll is a 6, what is the probability both are 6?"
    cited_tax = "Cite a source for the current sales tax in Ohio, then apply 8% to a $120 item."
    check("discount arithmetic is closed", main.is_closed_quantitative_problem(tax) and not main.needs_web_lookup(tax))
    check("clock arithmetic is closed", main.is_closed_quantitative_problem(clock) and not main.needs_web_lookup(clock))
    check("stated dice probability is closed", main.is_closed_quantitative_problem(dice) and not main.needs_web_lookup(dice))
    check("an explicit source request still looks up", main.needs_web_lookup(cited_tax) and not main.is_closed_quantitative_problem(cited_tax))

    main.get_shared_http = lambda: OfflineHTTP()
    main.run4.search_web = fake_search
    main.call_llm_with_failover = fake_llm
    main.call_openrouter = fake_openrouter
    main.summarize_title = lambda *a, **k: "Fixture title"
    main.verify_named_resources = fake_verify

    prompts = {
        "firefox": "What is the latest stable Firefox version right now? Link Mozilla's release notes and give the release date.",
        "arithmetic": "What is 17 times 19?",
        "ocean": "Explain why the Pacific Ocean is the smallest ocean.",
        "code": "Write a Python function that adds two integers and a unittest that checks 2 + 2.",
        "resource": "Which Hugging Face model should I use for English to German translation?",
        "sourced": "Cite a source for the latest WidgetCalc documentation.",
    }
    check("firefox question is an ordinary 1.2 turn", ordinary(prompts["firefox"]) is True)
    check("code question is not an ordinary 1.2 turn", ordinary(prompts["code"]) is False)

    with TestClient(main.app) as client:
        created = client.post(
            "/register",
            data={"email": "path.ui@gmail.com", "password": "secret12", "display_name": "Path", "agreed": "yes"},
            headers={"X-Forwarded-For": "203.0.113.51"},
        )
        body = created.json()
        check("signup", created.status_code == 200 and body.get("token"), str(body)[:240])
        db = main.SessionLocal()
        user = db.query(main.User).filter(main.User.email == "path.ui@gmail.com").one()
        user.plan = "premium"
        db.commit()
        db.close()
        headers = {"Authorization": "Bearer " + body["token"]}

        def ask(prompt):
            SEEN["messages"] = []
            conv = client.post("/conversations", headers=headers)
            check("new chat for " + prompt[:24], conv.status_code == 200 and conv.json().get("id"), conv.text[:200])
            conv_id = conv.json()["id"]
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                response = client.post(
                    "/chat",
                    data={"message": prompt, "conversation_id": str(conv_id), "model": "daedalus-1.2"},
                    headers=headers,
                )
            return response, buf.getvalue(), conv_id

        firefox, firefox_log, _fid = ask(prompts["firefox"])
        check("no-hit ordinary question does not 500", firefox.status_code == 200, firefox.text[:400])
        check("no-hit path is not the unbound local", "UnboundLocalError" not in firefox_log and "resource_q" not in firefox_log, firefox_log[-500:])
        firefox_body = firefox.json()
        check("no-hit reply is the fixture, not a guessed version", "Fixture reply" in (firefox_body.get("reply") or "") and "Firefox" not in (firefox_body.get("reply") or ""))
        check("no-hit trace records an empty web search", "Web Search Empty" in " ".join(firefox_body.get("trace") or []))
        step_text = " ".join(str(step.get("text") or "") for step in (firefox_body.get("steps") or []))
        check("empty search step does not claim a news fallback", "trying built-in news" not in step_text.lower() and "No search results" in step_text, step_text[:400])
        systems = "\n".join(joined_system(batch) for batch in SEEN["messages"])
        check("no-hit model context says the lookup returned nothing", "this lookup returned no pages" in systems.lower() and "duckduckgo ran" not in systems.lower())

        arithmetic, arithmetic_log, _aid = ask(prompts["arithmetic"])
        check("non-resource question finishes", arithmetic.status_code == 200 and "UnboundLocalError" not in arithmetic_log, arithmetic.text[:300])

        ocean, ocean_log, _oid = ask(prompts["ocean"])
        check("false-premise explanation finishes without retrieval", ocean.status_code == 200 and "UnboundLocalError" not in ocean_log, ocean.text[:300])
        ocean_systems = "\n".join(joined_system(batch) for batch in SEEN["messages"])
        check("explanation context limits unsourced statutes and distances", "statute names" in ocean_systems.lower())

        code, code_log, _cid = ask(prompts["code"])
        check("non-ordinary code question finishes", code.status_code == 200 and "UnboundLocalError" not in code_log, code.text[:300])

        before_verify = SEEN["verify"]
        resource, resource_log, _rid = ask(prompts["resource"])
        check("resource question finishes", resource.status_code == 200 and "UnboundLocalError" not in resource_log, resource.text[:300])
        check("resource question reaches the resource check", SEEN["verify"] > before_verify, "verify calls " + str(SEEN["verify"]))

        sourced, sourced_log, _sid = ask(prompts["sourced"])
        check("question with a fixture source finishes", sourced.status_code == 200 and "UnboundLocalError" not in sourced_log, sourced.text[:300])
        sourced_systems = "\n".join(joined_system(batch) for batch in SEEN["messages"])
        check("fixture source is passed through and gaps stay closed", "https://example.com/widgetcalc" in sourced_systems and "without saying the sources omit" not in sourced_systems.lower() and "statute names" in sourced_systems.lower())

        def searched(prompt):
            SEEN["queries"] = []
            response, log, conv_id = ask(prompt)
            return response, log, list(SEEN["queries"]), conv_id

        tax_r, tax_log, tax_q, _ = searched(tax)
        check("discount arithmetic does not search", tax_r.status_code == 200 and not tax_q and "UnboundLocalError" not in tax_log, str(tax_q)[:200])
        clock_r, clock_log, clock_q, _ = searched(clock)
        check("clock arithmetic does not search", clock_r.status_code == 200 and not clock_q and "UnboundLocalError" not in clock_log, str(clock_q)[:200])
        dice_r, dice_log, dice_q, _ = searched(dice)
        check("stated probability does not search", dice_r.status_code == 200 and not dice_q and "UnboundLocalError" not in dice_log, str(dice_q)[:200])
        cite_r, cite_log, cite_q, _ = searched(cited_tax)
        check("explicit source request still searches", cite_r.status_code == 200 and cite_q and "UnboundLocalError" not in cite_log, str(cite_q)[:200])

        SEEN["verify_boom"] = True
        late, late_log, late_conv = ask(prompts["resource"])
        SEEN["verify_boom"] = False
        check("optional late verification failure still returns the reply", late.status_code == 200 and "Fixture reply" in (late.json().get("reply") or "") and "temporary issue" not in late.text.lower(), late.text[:300])
        late_hist = client.get("/history", params={"conversation_id": late_conv}, headers=headers).json()
        late_roles = [m.get("role") for m in late_hist.get("messages") or []]
        check("optional late failure still persists the assistant reply", "assistant" in late_roles and any("Fixture reply" in (m.get("content") or "") for m in late_hist.get("messages") or []))

        def boom(*a, **k):
            raise ValueError("failed before the reply was saved")

        main.call_llm_with_failover = boom
        main.call_openrouter = boom
        broken, broken_log, broken_conv = ask("Explain why the Pacific Ocean is the smallest ocean.")
        main.call_llm_with_failover = fake_llm
        main.call_openrouter = fake_openrouter
        check("a failure before persistence stays an error", broken.status_code == 500 and "temporary issue" in broken.text.lower(), broken.text[:300])
        check("the pre-persist failure is logged", "ValueError" in broken_log or "failed before the reply" in broken_log, broken_log[-400:])
        broken_hist = client.get("/history", params={"conversation_id": broken_conv}, headers=headers).json()
        check("an unsaved reply is not marked successful", not any(m.get("role") == "assistant" for m in broken_hist.get("messages") or []), str(broken_hist)[:300])


if __name__ == "__main__":
    main_check()
    print("all chat request path checks passed")
