"""GitHub text tool calls, live capabilities on old chats, sandbox, deep research."""
import asyncio
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-run5"
os.environ["MCP_ENABLED"] = "1"
os.environ["MCP_TIERS"] = "free,premium"
os.environ["APP_URL"] = "https://astrovect.online"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ.pop("SEARXNG_URL", None)
os.environ.pop("BRAVE_SEARCH_API_KEY", None)
for _name in ("GITHUB_OAUTH_CLIENT_ID", "GITHUB_OAUTH_CLIENT_SECRET", "CONNECT_TOKEN_KEY"):
    os.environ.pop(_name, None)

import main
import run4
import run5
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


CALLS = []


async def fake_http(method, url, headers=None, data=None, json_body=None, params=None):
    CALLS.append({"method": method, "url": url, "headers": headers or {}, "data": data, "json": json_body, "params": params})
    if url.startswith("https://github.com/login/oauth/access_token"):
        return 200, {"access_token": "gho_test", "refresh_token": "ghr_test", "expires_in": 3600, "scope": "read:user,repo"}
    if url.rstrip("/") == "https://api.github.com/user/repos" and method == "GET":
        return 200, [{"full_name": "buxaispace/Daedalus", "private": False}]
    if url.rstrip("/") == "https://api.github.com/repos/buxaispace/Daedalus" and method == "GET":
        return 200, {"full_name": "buxaispace/Daedalus", "default_branch": "main"}
    if "/git/trees/" in url:
        return 200, {"tree": [
            {"path": "README.md", "type": "blob"},
            {"path": "main.py", "type": "blob"},
            {"path": "run5.py", "type": "blob"},
        ]}
    if url.endswith("/contents/README.md") and method == "GET":
        import base64
        return 200, {"encoding": "base64", "content": base64.b64encode(b"# Daedalus\nhello").decode(), "path": "README.md"}
    if "/contents" in url and method == "GET":
        return 200, [{"name": "README.md", "type": "file"}, {"name": "main.py", "type": "file"}]
    if url.rstrip("/").endswith("/pulls") and method == "GET":
        return 200, [{"number": 12, "title": "Fix tool JSON"}]
    if url.rstrip("/").endswith("/issues") and method == "GET":
        return 200, [{"number": 3, "title": "Wire GitHub files"}]
    if url.rstrip("/").endswith("/issues") and method == "POST":
        return 201, {"html_url": "https://github.com/buxaispace/Daedalus/issues/9", "number": 9}
    return 500, {"error": "unexpected " + method + " " + url}


def signup(client, email, name="Pat"):
    created = client.post("/register", data={"email": email, "password": "secret12", "display_name": name, "agreed": "yes"}, headers={"X-Forwarded-For": "203.0.113.91"})
    check("signup " + email, created.status_code == 200, str(created.json())[:240])
    return created.json()


def main_check():
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run against a non-sqlite database.")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    src = open(os.path.join(root, "main.py"), encoding="utf-8").read()

    bare = '{"tool": "github_list_files", "arguments": {"owner":"buxaispace","repo":"Daedalus"}}'
    calls, rest = run5.extract_text_tool_calls("Here you go.\n" + bare + "\nThanks.")
    check("bare tool JSON is parsed", calls and calls[0]["name"] == "github_list_files" and calls[0]["arguments"]["owner"] == "buxaispace", str(calls))
    check("bare tool JSON is stripped from remainder", "github_list_files" not in rest and "Here you go" in rest and "Thanks" in rest, rest)

    fenced = "Answer:\n```json\n" + bare + "\n```\nDone."
    calls, rest = run5.extract_text_tool_calls(fenced)
    check("fenced tool JSON is parsed", calls and calls[0]["name"] == "github_list_files", str(calls))
    check("fenced tool JSON is stripped", "github_list_files" not in rest and "Done." in rest, rest)

    row = (
        '{"tool":"github_list_files","arguments":{"owner":"buxaispace","repo":"Daedalus"}}\n'
        '{"tool":"github_list_issues","arguments":{"owner":"buxaispace","repo":"Daedalus"}}'
    )
    calls, rest = run5.extract_text_tool_calls(row)
    check("several tool JSON objects in a row", [c["name"] for c in calls] == ["github_list_files", "github_list_issues"], str(calls))

    tagged = '<tool_call>{"name":"github_list_prs","arguments":{"owner":"ada","repo":"demo"}}</tool_call>'
    calls, rest = run5.extract_text_tool_calls(tagged)
    check("tool_call tags with JSON are parsed", calls and calls[0]["name"] == "github_list_prs", str(calls))

    hf = '{"tool":"hf_fs","arguments":{"repo_id":"buxaispace/Daedalus","path":"run5.py"}}'
    calls, rest = run5.extract_text_tool_calls(hf)
    check("hf_fs maps onto github_get_file", calls and calls[0]["name"] == "github_get_file" and calls[0]["arguments"].get("path") == "run5.py", str(calls))
    fn = 'github_get_file({"owner":"buxaispace","repo":"Daedalus","path":"main.py"})'
    calls, rest = run5.extract_text_tool_calls(fn)
    check("function-call syntax maps onto github_get_file", calls and calls[0]["name"] == "github_get_file", str(calls))
    check("review of a named repo lists files", "github_list_files" in main.github_read_tools_for("review buxaispace/Daedalus without changing anything"))

    shown = main.sanitize_response("The repo has three files.\n" + bare)
    check("users never see raw tool JSON", "github_list_files" not in shown and "The repo has three files" in shown, shown)
    check("tool-json-only is detected", run5.is_tool_json_only(bare) and not run5.is_tool_json_only("hello " + bare))

    attached = run5.attach_text_tool_calls({"content": bare, "tool_calls": []})
    check("attach_text_tool_calls promotes JSON to tool_calls", attached["tool_calls"] and attached["tool_calls"][0]["name"] == "github_list_files" and "github_list_files" not in attached["content"])

    plan = run5.github_read_plan("list files in buxaispace/Daedalus")
    check("deterministic files fallback", plan and plan[0]["name"] == "github_list_files" and plan[0]["arguments"]["owner"] == "buxaispace", str(plan))
    check("write intent is not a read fallback", run5.github_write_intent("open a github issue on ada/demo") and not run5.github_write_intent("list files in ada/demo"))
    check("downloadable files are not a github write", not run5.github_write_intent(
        "Create two downloadable files: main.py importing greet from helpers.py, and helpers.py returning 'Hello, Northglass!'. Also provide a zip containing both."
    ))
    check("downloadable files are detected", run5.wants_downloadable_files(
        "Create two downloadable files: main.py and helpers.py. Also provide a zip containing both."
    ))
    two = "```python main.py\nprint(1)\n```\n```python helpers.py\nprint(2)\n```"
    check("adjacent named fences are not stripped as empty json", "helpers.py" in run5.strip_tool_json(two) and run5.strip_tool_json(two).count("```") == 4, run5.strip_tool_json(two))

    py = run5.run_python_sandbox("print(2+2)\nopen('out.txt','w').write('x')\nprint('wrote')")
    check("python sandbox prints", py.get("ok") is True and "4" in (py.get("stdout") or "") and "wrote" in (py.get("stdout") or ""), str(py))
    net = run5.run_python_sandbox("import socket\nsocket.socket()")
    check("python sandbox has no network", net.get("ok") is False and "network" in ((net.get("stderr") or "") + (net.get("stdout") or "")).lower(), str(net))
    png = run5.run_python_sandbox(
        "from pathlib import Path\nPath('chart.png').write_bytes(b'\\x89PNG\\r\\n\\x1a\\n' + b'\\x00'*12)\nprint('chart')",
        user_id=7,
    )
    check("sandbox captures an image file", png.get("ok") is True and png.get("images") and png["images"][0]["url"].startswith("/sandbox/file/"), str(png))
    block = run5.format_ran_code_block("python", "print(1)", {"ok": True, "stdout": "1", "stderr": "", "images": []})
    check("ran-code block is collapsible", "<!--RAN_CODE-->" in block and "Ran **python**" in block)

    questions = run5.plan_research_questions("What is Hohmann transfer?", 4)
    check("research plans sub-questions", len(questions) >= 3 and questions[0].startswith("What is Hohmann"), str(questions))
    check("search provider can be duckduckgo", run4.search_provider_name() == "duckduckgo")

    check("deep research toggle is in the composer", 'id="deep-research-btn"' in page and "aria-pressed=\"false\"" in page)
    check("deep research is not auto-stored per chat", "daedalus_deep_research" in page and "sessionStorage" in page)
    check("ran-code details exist", "details.ran-code" in page and "ran-result" in page and "presentRanBlock" in page)
    check("github_list_files is a connect tool", any(t["name"] == "github_list_files" for t in main.CONNECT_TOOLS["github"]))
    check("github_list_prs is a connect tool", any(t["name"] == "github_list_prs" for t in main.CONNECT_TOOLS["github"]))
    check("capabilities are not a conversation column", "capabilities = Column" not in src)
    check("chat form reads deep_research per request", "deep_research: Optional[str] = Form(None)" in src)

    os.environ["GITHUB_OAUTH_CLIENT_ID"] = "gh_client_test"
    os.environ["GITHUB_OAUTH_CLIENT_SECRET"] = "gh_secret_test"
    os.environ["CONNECT_TOKEN_KEY"] = Fernet.generate_key().decode()
    main.connect_http = fake_http

    with TestClient(main.app) as client:
        host = signup(client, "run5-host@gmail.com", "Ada")
        headers = {"Authorization": "Bearer " + host["token"]}
        db = main.SessionLocal()
        user = db.query(main.User).filter(main.User.email == "run5-host@gmail.com").one()
        conv = db.query(main.Conversation).filter(main.Conversation.user_id == user.id).first()
        db.add(main.Message(conversation_id=conv.id, role="user", content="Old question about orbits"))
        db.add(main.Message(conversation_id=conv.id, role="assistant", content="About 90 minutes."))
        db.commit()
        old_caps = run5.request_capabilities(db, user, conv, deep_research=False)
        check("old chat has search and sandbox before GitHub", old_caps["search"] is True and old_caps["sandbox"] is True and old_caps["github"] is False and old_caps["deep_research_on"] is False)

        started = client.get("/connect/github/start", headers=headers)
        authorize = started.json().get("authorize_url", "")
        import urllib.parse
        state = urllib.parse.parse_qs(urllib.parse.urlparse(authorize).query)["state"][0]
        client.get("/connect/github/callback", params={"code": "good", "state": state})
        db.rollback()
        live_caps = run5.request_capabilities(db, user, conv, deep_research=True)
        check("old chat picks up GitHub after connect", live_caps["github"] is True and "github" in live_caps["connected_apps"])
        check("free cannot turn deep research on", live_caps["deep_research_on"] is False)
        user.plan = "plus"
        db.commit()
        paid_caps = run5.request_capabilities(db, user, conv, deep_research=True)
        check("deep research flag is per request not per chat", paid_caps["deep_research_on"] is True)
        user.plan = "free"
        db.commit()
        note = run5.capability_system_note(live_caps)
        check("capability note mentions live GitHub", "GitHub is connected" in note and "not stored" in note)

        files = asyncio.run(main.connect_call_tool(db, user, "github", "github_list_files", {"owner": "buxaispace", "repo": "Daedalus", "recursive": True}))
        check("github_list_files uses the user token", "README.md" in files and CALLS[-1]["headers"].get("Authorization") == "Bearer gho_test", files)
        prs = asyncio.run(main.connect_call_tool(db, user, "github", "github_list_prs", {"owner": "buxaispace", "repo": "Daedalus"}))
        check("github_list_prs is a read", "Fix tool JSON" in prs, prs)
        got = asyncio.run(main.connect_call_tool(db, user, "github", "github_list_files", {"owner": "buxaispace", "repo": "Daedalus", "path": "README.md"}))
        check("github_list_files with a path decodes text", "hello" in got, got)

        prefetch = asyncio.run(run5.github_prefetch(db, user, "list the files in buxaispace/Daedalus"))
        check("deterministic prefetch injects file list", "README.md" in prefetch and "main.py" in prefetch, prefetch)

        conn = db.query(main.McpConnection).filter(main.McpConnection.user_id == user.id, main.McpConnection.slug == "github").one()
        steps = {"n": 0}

        def fake_step(_model, _messages, _tools):
            steps["n"] += 1
            if steps["n"] == 1:
                return {"content": '{"tool": "github_list_files", "arguments": {"owner":"buxaispace","repo":"Daedalus"}}', "tool_calls": []}
            return {"content": "The repo has README.md and main.py.", "tool_calls": []}

        saved_step = main.mcp_llm_step
        main.mcp_llm_step = fake_step
        state_loop = {
            "picked": [{"fname": "fn", "conn_id": conn.id, "server": "GitHub", "slug": "github", "tool": "github_list_repos", "destructive": False,
                        "spec": {"type": "function", "function": {"name": "fn", "description": "list", "parameters": {"type": "object", "properties": {}}}}}],
            "convo": [{"role": "user", "content": "list files in buxaispace/Daedalus"}],
            "round": 0, "queued": [], "results": [], "model": "test",
        }
        try:
            result = asyncio.run(main.mcp_run_tool_loop(db, user, state_loop, []))
        finally:
            main.mcp_llm_step = saved_step
        check("mocked model text tool call is executed", result["done"] and result["results"] and "README.md" in result["results"][0]["out"], str(result))
        visible = " ".join((r.get("out") or "") for r in result.get("results") or [])
        check("text tool JSON is not kept as the reply", '{"tool"' not in visible and "README.md" in visible, visible)

        def fake_llm(msgs):
            joined = json.dumps(msgs)
            if "TOOL RESULTS" in joined or "github_list_files" in joined:
                return "The Daedalus repo contains README.md and main.py."
            return '{"tool":"github_list_files","arguments":{"owner":"buxaispace","repo":"Daedalus"}}'

        followed = asyncio.run(run5.follow_text_tools(
            db, user, conv,
            '{"tool":"github_list_files","arguments":{"owner":"buxaispace","repo":"Daedalus"}}',
            "list files in buxaispace/Daedalus",
            [{"role": "user", "content": "list files in buxaispace/Daedalus"}],
            live_caps, [], fake_llm,
        ))
        check("follow loop hides JSON and answers from GitHub", followed["pending"] is None and "github_list_files" not in (followed["text"] or "") and "README.md" in (followed["text"] or ""), str(followed))

        write_follow = asyncio.run(run5.follow_text_tools(
            db, user, conv,
            '{"tool":"github_create_issue","arguments":{"owner":"buxaispace","repo":"Daedalus","title":"Bug"}}',
            "open a github issue",
            [{"role": "user", "content": "open a github issue"}],
            live_caps, [], lambda _m: "",
        ))
        check("writes from text JSON wait on a confirm card", write_follow.get("pending", {}).get("tool") == "github_create_issue", str(write_follow))

        ran = asyncio.run(run5.follow_text_tools(
            db, user, conv,
            "```python\nprint('sandbox-ok')\n```",
            "run this python",
            [{"role": "user", "content": "run this python"}],
            {"plan": "premium", "sandbox": True}, [], None,
        ))
        check("sandbox output is in a ran-code block", "<!--RAN_CODE-->" in (ran["text"] or "") and "sandbox-ok" in (ran["text"] or ""), str(ran))

        async def fake_search(q, limit=8):
            return [{"title": "Hohmann transfer", "url": "https://en.wikipedia.org/wiki/Hohmann_transfer_orbit", "snippet": "elliptical orbit", "site": "en.wikipedia.org"}]

        async def fake_read(url, max_chars=2000):
            return {"title": "Hohmann transfer orbit", "url": url, "content": "A Hohmann transfer is an elliptical orbit used to transfer between two circular orbits.", "site": "en.wikipedia.org"}

        research = asyncio.run(run5.run_deep_research("What is a Hohmann transfer?", conv.id, "premium", search_fn=fake_search, read_fn=fake_read))
        check("deep research cites numbered sources", "[1]" in research["context"] and "Hohmann" in research["context"] and research["sources"], str(research)[:400])
        check("deep research is locked on free", run5.feature_limit("free", "dr") == 0 and run5.deep_research_allowed("free") is False)
        check("deep research is on plus", run5.deep_research_allowed("plus") is True)

        db.query(main.UsageCounter).filter(main.UsageCounter.user_id == user.id).delete()
        db.commit()
        os.environ["DEEP_RESEARCH_DAILY_CAPS"] = "free:0,plus:0,premium:0,dev:0"
        blocked = run5.feature_try_charge(db, user, "dr")
        check("deep research cap can block", blocked is False)
        os.environ.pop("DEEP_RESEARCH_DAILY_CAPS", None)

        hist = main.build_messages_for_conversation(db, user, conv, "standard", "1.2", False)
        check("old conversation history still loads", any("Old question" in (m.get("content") or "") for m in hist))

        dummy = type("C", (), {"slug": "github", "name": "GitHub", "id": conn.id, "tools_cache": json.dumps(main.CONNECT_TOOLS["github"]), "disabled_tools": "[]"})()
        picked_names = [p["tool"] for p in main.mcp_select_tools("list files in buxaispace/Daedalus", [dummy])]
        check("github_list_files is selected even though list is a stopword", "github_list_files" in picked_names, str(picked_names))
        check("owner/repo without the word github still counts", main.github_question("list files in buxaispace/Daedalus"))
        write_picked = [p["tool"] for p in main.mcp_select_tools("list files in buxaispace/Daedalus", [dummy])]
        check("read-only file questions do not select github writes", not any(n in run5.GITHUB_WRITE_TOOLS for n in write_picked), str(write_picked))
        db.close()

    print("run5_features tests passed")


if __name__ == "__main__":
    try:
        main_check()
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
