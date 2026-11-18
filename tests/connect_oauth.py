"""GitHub and Google Connect: state check, encrypted tokens, refresh, and read-only tool calls. No live network."""
import asyncio
import os
import sys
import tempfile
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-connect-oauth-only"
os.environ["MCP_ENABLED"] = "1"
os.environ["MCP_TIERS"] = "free,premium"
os.environ["APP_URL"] = "https://astrovect.online"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
for _name in ("GITHUB_OAUTH_CLIENT_ID", "GITHUB_OAUTH_CLIENT_SECRET", "GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "CONNECT_TOKEN_KEY"):
    os.environ.pop(_name, None)

import main
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


CALLS = []


async def fake_http(method, url, headers=None, data=None, json_body=None, params=None):
    CALLS.append({"method": method, "url": url, "headers": headers or {}, "data": data, "json": json_body, "params": params})
    data = data or {}
    if url.startswith("https://github.com/login/oauth/access_token"):
        if data.get("code") == "nope":
            return 400, {"error": "bad_verification_code"}
        if data.get("grant_type") == "refresh_token":
            return 200, {"access_token": "gho_refreshed", "expires_in": 3600}
        return 200, {"access_token": "gho_test", "refresh_token": "ghr_test", "expires_in": 3600, "scope": "read:user,repo"}
    if "oauth2.googleapis.com/token" in url:
        if data.get("grant_type") == "refresh_token":
            return 200, {"access_token": "ya29_new", "expires_in": 3600}
        return 200, {"access_token": "ya29_test", "refresh_token": "1//refresh", "expires_in": 3600, "scope": "gmail.readonly"}
    if url.startswith("https://api.github.com/user/repos"):
        if method == "POST":
            return 201, {"full_name": "ada/new-repo", "html_url": "https://github.com/ada/new-repo"}
        return 200, [{"full_name": "ada/demo", "private": False}]
    if url.rstrip("/") == "https://api.github.com/repos/ada/demo" and method == "GET":
        return 200, {"full_name": "ada/demo", "default_branch": "main"}
    if "api.github.com" in url and "/git/trees/" in url:
        return 200, {"tree": [{"path": "README.md", "type": "blob"}, {"path": "LICENSE", "type": "blob"}, {"path": "src", "type": "tree"}]}
    if url.startswith("https://api.github.com/search/issues"):
        return 200, {"items": [{"number": 7, "title": "Mine PR", "pull_request": {}}]}
    if "api.github.com" in url and "/contents" in url:
        if method == "PUT":
            return 201, {"commit": {"html_url": "https://github.com/ada/demo/commit/abc", "sha": "abc"}}
        if url.rstrip("/").endswith("/contents"):
            return 200, [{"name": "README.md", "type": "file", "path": "README.md"}, {"name": "src", "type": "dir", "path": "src"}]
        if url.rstrip("/").endswith("/contents/LICENSE"):
            return 200, {"name": "LICENSE", "path": "LICENSE", "type": "file", "encoding": "base64", "content": "TUlU"}
        return 404, {"message": "Not Found"}
    if "api.github.com" in url and url.rstrip("/").endswith("/pulls"):
        if method == "POST":
            return 201, {"html_url": "https://github.com/ada/demo/pull/1"}
        return 200, [{"number": 2, "title": "Add login", "html_url": "https://github.com/ada/demo/pull/2"}]
    if "api.github.com" in url and "/issues/" in url and url.rstrip("/").endswith("/comments") and method == "POST":
        return 201, {"html_url": "https://github.com/ada/demo/issues/3#issuecomment-1"}
    if "api.github.com" in url and "/commits" in url:
        return 200, [{"sha": "abc1234def", "commit": {"message": "Fix the door\n\nmore"}}]
    if "api.github.com" in url and "/search/code" in url:
        return 200, {"items": [{"path": "src/app.py"}]}
    if "api.github.com" in url and "/issues/" in url and method == "GET" and not url.rstrip("/").endswith("/comments"):
        return 200, {"number": 3, "title": "Fix the door", "state": "open", "body": "The latch sticks."}
    if "api.github.com" in url and url.rstrip("/").endswith("/issues"):
        if method == "POST":
            return 201, {"html_url": "https://github.com/ada/demo/issues/4", "number": 4}
        return 200, [{"number": 3, "title": "Fix the door"}]
    if url.endswith("/users/me/messages"):
        return 200, {"messages": [{"id": "m1"}]}
    if "/users/me/labels" in url:
        return 200, {"labels": [{"name": "INBOX"}, {"name": "SENT"}]}
    if "/users/me/messages/" in url:
        return 200, {"snippet": "hello there", "payload": {"headers": [{"name": "Subject", "value": "Hi"}, {"name": "From", "value": "a@b.c"}]}}
    if url.endswith("/users/me/drafts"):
        return 200, {"id": "d1"}
    if "/calendar/v3/users/me/calendarList" in url:
        return 200, {"items": [{"summary": "Primary"}]}
    if "/calendar/v3/" in url and url.endswith("/events"):
        return 200, {"items": [{"summary": "Standup", "start": {"dateTime": "2026-10-30T15:00:00Z"}}]}
    if "/drive/v3/files/" in url:
        return 200, {"id": "f1", "name": "Notes.txt", "mimeType": "text/plain", "modifiedTime": "2026-11-01T00:00:00Z"}
    if url.startswith("https://www.googleapis.com/drive/v3/files"):
        return 200, {"files": [{"id": "f1", "name": "Notes.txt", "mimeType": "text/plain"}]}
    return 500, {"error": "unexpected"}


def _state_from(url):
    return urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["state"][0]


def main_check():
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run the connect OAuth test against a non-sqlite database.")
    public = main.mcp_catalog_public()
    listed = {row["slug"] for row in public["catalog"]}
    hidden = {row["slug"] for row in public["unavailable"]}
    check("oauth off keeps github and gmail coming soon", "github" not in listed and "gmail" not in listed and "github" in hidden and "gmail" in hidden and "calendar" in hidden and "drive" in hidden)
    check("google scope adds calendar and drive and still blocks send", "calendar.readonly" in main.connect_google_scope() and "drive.readonly" in main.connect_google_scope() and "gmail.readonly" in main.connect_google_scope() and "gmail.compose" in main.connect_google_scope() and all(banned not in main.connect_google_scope() for banned in main.GMAIL_FORBIDDEN_SCOPES))

    os.environ["GITHUB_OAUTH_CLIENT_ID"] = "gh_client_test"
    os.environ["GITHUB_OAUTH_CLIENT_SECRET"] = "gh_secret_test"
    os.environ["GOOGLE_OAUTH_CLIENT_ID"] = "goog_client_test"
    os.environ["GOOGLE_OAUTH_CLIENT_SECRET"] = "goog_secret_test"
    shown = main.mcp_catalog_public()
    by_slug = {row["slug"]: row for row in shown["catalog"]}
    hidden_on = {row["slug"] for row in shown["unavailable"]}
    check("tiles offer connect when env is set", by_slug["github"]["oauth_start"] == "/connect/github/start" and by_slug["gmail"]["oauth_start"] == "/connect/google/start" and by_slug["calendar"]["oauth_start"] == "/connect/google/start" and by_slug["drive"]["oauth_start"] == "/connect/google/start")
    check("google tiles note testing mode", "testing mode" in by_slug["gmail"]["note"] and "test users" in by_slug["gmail"]["note"])
    listed_on = {row["slug"] for row in shown["catalog"]}
    check("promoted tiles leave coming soon", "github" not in hidden_on and "gmail" not in hidden_on)
    check("apps with no connect path stay off the catalog", "notion" not in listed_on and "linear" not in listed_on and "sentry" not in listed_on and "stripe" not in listed_on)

    main.connect_http = fake_http
    with TestClient(main.app) as client:
        db = main.SessionLocal()
        user = main.User(email="oauth-connect@gmail.com", password_hash=main.hash_password("secret12"), display_name="OAuth", plan="free", email_verified=True)
        db.add(user)
        db.commit()
        db.refresh(user)
        headers = {"Authorization": "Bearer " + main.create_access_token(user.id)}
        missing = client.get("/connect/github/start", headers=headers)
        check("start refuses to store tokens without CONNECT_TOKEN_KEY", missing.status_code == 400 and "CONNECT_TOKEN_KEY" in missing.json().get("error", ""))
        os.environ["CONNECT_TOKEN_KEY"] = Fernet.generate_key().decode()

        started = client.get("/connect/github/start", headers=headers)
        authorize = started.json().get("authorize_url", "")
        decoded = urllib.parse.unquote(authorize)
        check("github start returns the authorize url", started.status_code == 200 and "github.com/login/oauth/authorize" in authorize and "gh_client_test" in decoded and "read:user" in decoded and "repo" in decoded and "state=" in authorize)
        state = _state_from(authorize)
        bad = client.get("/connect/github/callback", params={"code": "abc", "state": state[:-1] + ("A" if state[-1] != "A" else "B")})
        db.rollback()
        check("tampered state stores nothing", bad.status_code == 200 and "did not match" in bad.text and db.query(main.ConnectToken).count() == 0)
        crossed = client.get("/connect/google/callback", params={"code": "abc", "state": state})
        db.rollback()
        check("github state is rejected on the google callback", "did not match" in crossed.text and db.query(main.ConnectToken).count() == 0)
        before = len(CALLS)
        failed = client.get("/connect/github/callback", params={"code": "nope", "state": state})
        db.rollback()
        check("a failed token exchange stores nothing", "Could not finish" in failed.text and db.query(main.ConnectToken).count() == 0 and len(CALLS) == before + 1)

        done = client.get("/connect/github/callback", params={"code": "good", "state": state})
        db.rollback()
        row = db.query(main.ConnectToken).filter(main.ConnectToken.provider == "github").one()
        secret = main.connect_decrypt(row.secret_enc)
        check("github callback stores an encrypted token", "connected" in done.text and "gho_test" not in (row.secret_enc or "") and secret.get("access_token") == "gho_test" and secret.get("refresh_token") == "ghr_test")
        db.rollback()
        conn = db.query(main.McpConnection).filter(main.McpConnection.user_id == user.id, main.McpConnection.slug == "github").one()
        check("github connection lists read tools", "github_list_repos" in (conn.tools_cache or "") and "github_list_prs" in (conn.tools_cache or "") and "github_list_files" in (conn.tools_cache or "") and conn.secret_enc is None)
        write_names = ("github_create_repo", "github_commit_file", "github_create_pr", "github_create_issue", "github_comment_issue")
        check("github connection lists write tools", all(name in (conn.tools_cache or "") for name in write_names))
        write_tools = {t["name"]: t for t in main.CONNECT_TOOLS["github"]}
        check("github write tools need confirmation", all(main.mcp_tool_is_destructive(write_tools[name]) for name in write_names))
        read_tools = {t["name"]: t for t in main.CONNECT_TOOLS["github"]}
        check("github read tools are not destructive", not any(main.mcp_tool_is_destructive(read_tools[name]) for name in ("github_list_repos", "github_list_issues", "github_list_prs", "github_list_files", "github_get_file", "github_list_commits", "github_get_issue", "github_search_code")))
        check("github connection lists extra read tools", "github_list_commits" in (conn.tools_cache or "") and "github_search_code" in (conn.tools_cache or "") and "github_get_issue" in (conn.tools_cache or ""))

        async def boom(*_a, **_k):
            raise RuntimeError("mcp should not run")

        saved = main.mcp_with_conn
        main.mcp_with_conn = boom
        steps = {"n": 0}

        def fake_step(_model, _messages, _tools):
            steps["n"] += 1
            if steps["n"] == 1:
                return {"content": "", "tool_calls": [{"id": "c1", "name": "fn", "arguments": "{}"}]}
            return {"content": "", "tool_calls": []}

        main.mcp_llm_step = fake_step
        state_loop = {
            "picked": [{"fname": "fn", "conn_id": conn.id, "server": "GitHub", "slug": "github", "tool": "github_list_repos", "destructive": False,
                        "spec": {"type": "function", "function": {"name": "fn", "description": "list", "parameters": {"type": "object", "properties": {}}}}}],
            "convo": [{"role": "user", "content": "list my github repos"}],
            "round": 0, "queued": [], "results": [], "model": "test",
        }
        try:
            result = asyncio.run(main.mcp_run_tool_loop(db, user, state_loop, []))
        finally:
            main.mcp_with_conn = saved
        check("tool loop uses the github token", result["done"] and "ada/demo" in result["results"][0]["out"])
        repos = asyncio.run(main.connect_call_tool(db, user, "github", "github_list_issues", {"owner": "ada", "repo": "demo"}))
        check("issues call is read only and sends the bearer", "Fix the door" in repos and CALLS[-1]["headers"].get("Authorization") == "Bearer gho_test")
        created = asyncio.run(main.connect_call_tool(db, user, "github", "github_create_repo", {"name": "new-repo", "private": True}))
        committed = asyncio.run(main.connect_call_tool(db, user, "github", "github_commit_file", {"owner": "ada", "repo": "demo", "path": "README.md", "content": "hi", "message": "add readme"}))
        opened = asyncio.run(main.connect_call_tool(db, user, "github", "github_create_pr", {"owner": "ada", "repo": "demo", "title": "Fix", "head": "work", "base": "main"}))
        issue = asyncio.run(main.connect_call_tool(db, user, "github", "github_create_issue", {"owner": "ada", "repo": "demo", "title": "Bug"}))
        comment = asyncio.run(main.connect_call_tool(db, user, "github", "github_comment_issue", {"owner": "ada", "repo": "demo", "number": 3, "body": "ship it"}))
        check("github write calls use the user token", "Created " in created and "Committed " in committed and "Opened " in opened and "Opened " in issue and "Commented " in comment and CALLS[-1]["headers"].get("Authorization") == "Bearer gho_test")
        write_state = {
            "picked": [{"fname": "fn", "conn_id": conn.id, "server": "GitHub", "slug": "github", "tool": "github_create_issue", "destructive": True,
                        "spec": {"type": "function", "function": {"name": "fn", "description": "create", "parameters": {"type": "object", "properties": {}}}}}],
            "convo": [{"role": "user", "content": "open a github issue"}],
            "round": 0, "queued": [], "results": [], "model": "test",
        }
        steps["n"] = 0
        pending = asyncio.run(main.mcp_run_tool_loop(db, user, write_state, []))
        check("github write waits for a confirm card", pending.get("done") is False and pending.get("pending", {}).get("tool") == "github_create_issue")

        repo_q = "list my repos"
        picked_repos = main.mcp_select_tools(repo_q, [conn])
        check("repo question offers github_list_repos without saying github", any(p["tool"] == "github_list_repos" for p in picked_repos))
        check("repo question does not offer write tools", not any(p.get("destructive") for p in picked_repos))
        pr_q = "show my pull requests in ada/demo"
        picked_prs = main.mcp_select_tools(pr_q, [conn])
        check("pr question offers github_list_prs", any(p["tool"] == "github_list_prs" for p in picked_prs))
        file_q = "list files in the ada/demo repo"
        picked_files = main.mcp_select_tools(file_q, [conn])
        check("file question offers github_list_files", any(p["tool"] == "github_list_files" for p in picked_files))
        prefetched = asyncio.run(main.connect_run_github_reads(db, user, "list my github repositories", conn))
        check("github reads are actually called for a repo question", any(r["tool"] == "github_list_repos" and "ada/demo" in r["out"] for r in prefetched))
        prs = asyncio.run(main.connect_call_tool(db, user, "github", "github_list_prs", {"owner": "ada", "repo": "demo"}))
        files = asyncio.run(main.connect_call_tool(db, user, "github", "github_list_files", {"owner": "ada", "repo": "demo"}))
        license_txt = asyncio.run(main.connect_call_tool(db, user, "github", "github_list_files", {"owner": "ada", "repo": "demo", "path": "LICENSE"}))
        check("prs and files reads use the github token", "Add login" in prs and "README.md" in files and "MIT" in license_txt and CALLS[-1]["headers"].get("Authorization") == "Bearer gho_test")
        commits = asyncio.run(main.connect_call_tool(db, user, "github", "github_list_commits", {"owner": "ada", "repo": "demo"}))
        issue_one = asyncio.run(main.connect_call_tool(db, user, "github", "github_get_issue", {"owner": "ada", "repo": "demo", "number": 3}))
        code_hits = asyncio.run(main.connect_call_tool(db, user, "github", "github_search_code", {"owner": "ada", "repo": "demo", "q": "Hello"}))
        check("new github reads", "Fix the door" in commits and "latch" in issue_one and "src/app.py" in code_hits)
        cap = main.live_capabilities_note([conn], web=True)
        check("prompt names github and forbids claiming no access", "GitHub" in cap and "github_list_repos" in cap and "never say you cannot access a connected app" in cap.lower())
        check("prompt says web search is available", "search the web" in cap.lower() and "duckduckgo" in cap.lower() and "never say you cannot browse the web" in cap.lower())
        check("base prompt forbids claiming no access when connected", "do not deny capabilities that are available on this turn" in main.BASE_SYSTEM_PROMPT.lower())
        web_q = "What is the latest SpaceX news?"
        check("standard web question uses search and the page reader", main.should_use_web_tools(web_q, main.classify_task_complexity(web_q, False), main.everyday_route(web_q)["everyday"], False, False) is True)
        check("short news is not a personal query", main.is_personal_or_account_query("latest news") is False)
        check("repo question is not treated as personal chat", main.is_personal_or_account_query("list my repos") is False)

        removed = client.delete("/mcp/connections/" + str(conn.id), headers=headers)
        db.rollback()
        check("disconnect drops the github token", removed.status_code == 200 and removed.json().get("deleted") is True and db.query(main.ConnectToken).filter(main.ConnectToken.provider == "github").count() == 0)

        gstart = client.get("/connect/google/start", headers=headers)
        gurl = urllib.parse.unquote(gstart.json().get("authorize_url", ""))
        check("google start asks for read and draft scopes offline", gstart.status_code == 200 and "accounts.google.com" in gurl and "gmail.readonly" in gurl and "gmail.compose" in gurl and "calendar.readonly" in gurl and "drive.readonly" in gurl and "gmail.send" not in gurl and "access_type=offline" in gurl and "prompt=consent" in gurl)
        gstate = _state_from(gstart.json()["authorize_url"])
        gdone = client.get("/connect/google/callback", params={"code": "good", "state": gstate})
        db.rollback()
        grows = db.query(main.McpConnection).filter(main.McpConnection.user_id == user.id, main.McpConnection.slug.in_(("gmail", "calendar", "drive"))).all()
        check("one google sign-in connects three tiles", "connected" in gdone.text and {row.slug for row in grows} == {"gmail", "calendar", "drive"})

        main.connect_put_token(db, user.id, "google", {"access_token": "ya29_old", "refresh_token": "1//old", "expires_at": time.time() - 30}, "")
        before_refresh = len(CALLS)
        bearer = asyncio.run(main.connect_bearer(db, user.id, "google"))
        refreshed = main.connect_decrypt(db.query(main.ConnectToken).filter(main.ConnectToken.provider == "google").one().secret_enc)
        refresh_call = CALLS[before_refresh]
        check("expired google token is refreshed", bearer == "ya29_new" and refreshed.get("access_token") == "ya29_new" and refreshed.get("refresh_token") == "1//old" and refresh_call["data"].get("grant_type") == "refresh_token")

        mail = asyncio.run(main.connect_call_tool(db, user, "gmail", "gmail_search", {"q": "newer_than:7d"}))
        labels = asyncio.run(main.connect_call_tool(db, user, "gmail", "gmail_list_labels", {}))
        one_mail = asyncio.run(main.connect_call_tool(db, user, "gmail", "gmail_get_message", {"id": "m1"}))
        draft = asyncio.run(main.connect_call_tool(db, user, "gmail", "gmail_save_draft", {"to": "a@b.c", "subject": "Hi", "body": "Draft body"}))
        events = asyncio.run(main.connect_call_tool(db, user, "calendar", "calendar_list_events", {}))
        cals = asyncio.run(main.connect_call_tool(db, user, "calendar", "calendar_list_calendars", {}))
        files = asyncio.run(main.connect_call_tool(db, user, "drive", "drive_search", {"query": "Notes"}))
        recent = asyncio.run(main.connect_call_tool(db, user, "drive", "drive_list_recent", {}))
        meta = asyncio.run(main.connect_call_tool(db, user, "drive", "drive_get_file", {"id": "f1"}))
        check("gmail search calendar and drive use the refreshed token", "Hi" in mail and "hello there" in mail and draft == "Draft saved." and "Standup" in events and "Notes.txt" in files and CALLS[-1]["headers"].get("Authorization") == "Bearer ya29_new")
        check("new gmail calendar drive reads", "INBOX" in labels and "Hi" in one_mail and "Primary" in cals and "Notes.txt" in recent and "f1" in meta)
        sent_before = len(CALLS)
        blocked = asyncio.run(main.connect_call_tool(db, user, "gmail", "send_email", {"action": "send"}))
        check("gmail send stays blocked with no request", blocked.startswith("Daedalus does not send email") and len(CALLS) == sent_before)

        for row in grows:
            client.delete("/mcp/connections/" + str(row.id), headers=headers)
        db.rollback()
        check("last google tile removes the stored token", db.query(main.ConnectToken).filter(main.ConnectToken.provider == "google").count() == 0)
        db.close()


if __name__ == "__main__":
    try:
        main_check()
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
