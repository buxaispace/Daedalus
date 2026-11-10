"""Routing, downloadable files, stream/final preservation, and selected 1.2 vs speech.

These tests use fixtures. They do not score live model accuracy.
"""
import io
import os
import re
import subprocess
import sys
import tempfile
import zipfile
import contextlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-ordinary-outputs"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["SIGNUP_GLOBAL_PER_10MIN"] = "100"
os.environ["SIGNUP_GLOBAL_PER_HOUR"] = "100"
os.environ["SIGNUP_IP_PER_10MIN"] = "20"
os.environ["MCP_ENABLED"] = "1"
os.environ["MCP_TIERS"] = "premium,dev"

import main
import run5
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


JS_FIX = (
    "This JS function incorrectly returns 0 for [2,3]: "
    "function sum(xs){let n=0; xs.forEach(x=>{return n+x}); return n;} "
    "Fix it without changing the signature and include a runnable test."
)
FILES_PROMPT = (
    "Create two downloadable files: main.py importing greet from helpers.py, "
    "and helpers.py returning 'Hello, Northglass!'. Also provide a zip containing both."
)
JS_REPLY = """```javascript
function sum(xs){let n=0; xs.forEach(x=>{n+=x}); return n;}
```
```javascript
function testSum(){
  if (sum([2,3]) !== 5) throw new Error('sum([2,3])');
  return 'ok';
}
testSum();
```
"""
FILES_REPLY = """```python main.py
from helpers import greet
print(greet())
```
```python helpers.py
def greet():
    return 'Hello, Northglass!'
```
"""
DOCS_DRAFT = """Python's official documentation distinguishes list.sort() from sorted().

| Feature | list.sort() | sorted() |
| --- | --- | --- |
| Docs | [list.sort](https://docs.python.org/3/library/stdtypes.html#list.sort) | [sorted](https://docs.python.org/3/library/functions.html#sorted) |

```python
numbers = [3, 1, 2]
result = numbers.sort()
```

## Independent Re-solution
The draft answer correctly covers all requirements.

## Verification via Python Tests
Writing and checking the code…
"""


def fake_llm(*args, **kwargs):
    messages = kwargs.get("messages")
    if messages is None:
        for arg in args:
            if isinstance(arg, list):
                messages = arg
                break
    blob = "\n".join(str(m.get("content") or "") for m in (messages or []) if isinstance(m, dict))
    if "downloadable files" in blob.lower() or "named fence" in blob.lower():
        return FILES_REPLY
    if "function sum" in blob.lower() or "runnable test" in blob.lower():
        return JS_REPLY
    return "Fixture 1.2 reply about ordinary chat."


def fake_openrouter(*args, **kwargs):
    return fake_llm(*args, **kwargs)


def fake_speech_text(messages):
    return "Spoken fixture line."


class OfflineHTTP:
    async def get(self, *args, **kwargs):
        raise main.httpx.ConnectError("offline fixture")

    async def post(self, *args, **kwargs):
        raise main.httpx.ConnectError("offline fixture")


def main_check():
    check("js fix is not a coding-provider launch", not run5.coding_launch_intent(JS_FIX))
    check("repo login fix is still a launch", run5.coding_launch_intent("fix the login bug in my repo"))
    check("downloadable files skip github writes", run5.wants_downloadable_files(FILES_PROMPT) and not run5.github_write_intent(FILES_PROMPT))
    check("explicit repo create is still a write", run5.github_write_intent("create a github repository named northglass-greeting"))
    check("1.2 is not the speech pipeline", main.served_version("premium", "daedalus-1.2") == "1.2" and not main.is_speech_slug("daedalus-1.2"))
    check("explicit speech stays speech", main.served_version("premium", "daedalus-speech") == "speech" and main.is_speech_slug("daedalus-speech"))
    check("speak does not select the speech slug", not main.is_speech_slug("daedalus-1.2") and main.normalize_model_slug("daedalus-1.2") == "daedalus-1.2")
    main.chat_route_set(91, "daedalus-1.2", "Daedalus 1.2")
    main.chat_partial_set(91, DOCS_DRAFT)
    streamed_status = main.chat_route_get(91)
    streamed_partial = main.chat_partial_get(91)
    check("stream status keeps selected 1.2", streamed_status.get("model") == "Daedalus 1.2" and streamed_status.get("model_requested") == "daedalus-1.2", str(streamed_status))
    check("streamed 1.2 partials are not the speech writer", "Independent Re-solution" not in streamed_partial and "Daedalus Speech" not in streamed_partial, streamed_partial[:240])
    main.chat_route_set(92, "daedalus-speech", "Daedalus Speech")
    check("explicit speech status stays speech", main.chat_route_get(92).get("model") == "Daedalus Speech" and main.chat_route_get(92).get("model_requested") == "daedalus-speech")
    main.chat_partial_set(91, "")
    main.clear_chat_live(91)
    main.clear_chat_live(92)

    shown = main.visible_reply(DOCS_DRAFT)
    linked = main.strip_unverified_links(DOCS_DRAFT, [])
    check("official python docs survive link stripping", "https://docs.python.org/3/library/stdtypes.html#list.sort" in linked, linked[:400])
    check("verifier headings are stripped", "Independent Re-solution" not in shown and "Verification via Python Tests" not in shown and "The draft answer correctly covers" not in shown, shown)
    check("docs table and links survive cleanup", "| list.sort() |" in shown and "https://docs.python.org/3/library/stdtypes.html#list.sort" in shown, shown)
    check("illustrative code is not labeled executed", "did not execute" not in shown.lower() and "Ran **python**" not in shown, shown)
    streamed = main.sanitize_response(DOCS_DRAFT, streaming=True)
    check("streamed partials drop verifier copy", "Independent Re-solution" not in streamed and "The draft answer correctly covers" not in streamed, streamed)

    packed = run5.extract_named_code_files(FILES_REPLY, FILES_PROMPT)
    check("named fences become main.py and helpers.py", [n for n, _ in packed] == ["main.py", "helpers.py"], str(packed))
    rows = run5.register_download_files(1, packed)
    names = [r["name"] for r in rows]
    check("zip is registered with both files", "main.py" in names and "helpers.py" in names and "daedalus_files.zip" in names, str(names))
    linked = run5.attach_download_links("here", rows)
    check("download hrefs are real sandbox urls", "/sandbox/file/" in linked and linked.count("/sandbox/file/") >= 3, linked)

    main.get_shared_http = lambda: OfflineHTTP()
    main.run4.search_web = lambda *a, **k: []
    main.call_llm_with_failover = fake_llm
    main.call_openrouter = fake_openrouter
    main.summarize_title = lambda *a, **k: "Fixture title"
    main.call_speech_text_model = fake_speech_text
    main.synthesize_speech_audio = lambda *a, **k: "data:audio/wav;base64,Zg=="
    main.inspect_media_for_speech = lambda *a, **k: "A fixture live desktop view."
    main.describe_image_for_speech = lambda *a, **k: "A fixture screenshot."

    with TestClient(main.app) as client:
        created = client.post(
            "/register",
            data={"email": "outputs.ui@gmail.com", "password": "secret12", "display_name": "Out", "agreed": "yes"},
            headers={"X-Forwarded-For": "203.0.113.61"},
        )
        body = created.json()
        check("signup", created.status_code == 200 and body.get("token"), str(body)[:240])
        db = main.SessionLocal()
        user = db.query(main.User).filter(main.User.email == "outputs.ui@gmail.com").one()
        user.plan = "dev"
        db.commit()
        user_id = user.id
        conn = main.McpConnection(
            user_id=user_id, slug="github", name="GitHub", url="https://example.invalid",
            auth_type="oauth", transport="http",
            tools_cache=__import__("json").dumps(main.CONNECT_TOOLS["github"]),
        )
        db.add(conn)
        db.commit()
        db.close()
        headers = {"Authorization": "Bearer " + body["token"]}
        me = client.get("/me", headers=headers).json()
        check("website /me omits speech from the picker list", "daedalus-1.2" in (me.get("allowed_models") or []) and "daedalus-speech" not in (me.get("allowed_models") or []), str(me.get("allowed_models")))

        def ask(prompt, model="daedalus-1.2", extra=None):
            conv = client.post("/conversations", headers=headers)
            check("new chat", conv.status_code == 200 and conv.json().get("id"), conv.text[:200])
            data = {"message": prompt, "conversation_id": str(conv.json()["id"]), "model": model}
            if extra:
                data.update(extra)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                response = client.post("/chat", data=data, headers=headers)
            return response, buf.getvalue(), conv.json()["id"]

        js, js_log, _jid = ask(JS_FIX)
        js_body = js.json()
        check("ordinary js coding does not demand a provider", js.status_code == 200 and "Connect a coding provider" not in (js_body.get("reply") or ""), (js_body.get("reply") or "")[:300])
        check("ordinary js coding returns a function and a test", "function sum" in (js_body.get("reply") or "") and "testSum" in (js_body.get("reply") or ""), (js_body.get("reply") or "")[:400])
        check("js coding is not a github mutation", not js_body.get("mcp_confirm"), str(js_body.get("mcp_confirm")))

        files, files_log, _fid = ask(FILES_PROMPT)
        files_body = files.json()
        reply = files_body.get("reply") or ""
        check("file request does not open github_create_repo", files.status_code == 200 and not files_body.get("mcp_confirm") and "github_create_repo" not in reply, str(files_body.get("mcp_confirm")) + reply[:240])
        urls = re.findall(r"\(/sandbox/file/([A-Za-z0-9_-]+)\)", reply)
        check("file request yields sandbox download urls", len(urls) >= 3, reply[-500:])
        got = {}
        zip_token = None
        for token in urls:
            res = client.get("/sandbox/file/" + token, headers=headers)
            check("download url serves", res.status_code == 200 and res.content, str(res.status_code))
            disp = res.headers.get("content-disposition") or ""
            check("download has a filename", "filename=" in disp, disp)
            name = re.search(r'filename="([^"]+)"', disp)
            name = name.group(1) if name else ""
            if name == "daedalus_files.zip" or (res.headers.get("content-type") or "").startswith("application/zip"):
                zip_token = token
                zf = zipfile.ZipFile(io.BytesIO(res.content))
                check("zip entries are the two files", set(zf.namelist()) == {"main.py", "helpers.py"}, str(zf.namelist()))
                for n in zf.namelist():
                    check("zip path is not traversal", ".." not in n and not n.startswith("/"), n)
                    got[n] = zf.read(n).decode("utf-8")
            elif name:
                got[name] = res.content.decode("utf-8")
        check("downloaded files match the fences", "Hello, Northglass!" in got.get("helpers.py", "") and "from helpers import greet" in got.get("main.py", ""), str(got.keys()))
        td = tempfile.mkdtemp()
        open(os.path.join(td, "helpers.py"), "w", encoding="utf-8").write(got["helpers.py"])
        open(os.path.join(td, "main.py"), "w", encoding="utf-8").write(got["main.py"])
        ran = subprocess.run([sys.executable, "main.py"], cwd=td, capture_output=True, text=True, timeout=8)
        check("downloaded two-file program runs", ran.returncode == 0 and "Hello, Northglass!" in (ran.stdout or ""), (ran.stdout or "") + (ran.stderr or ""))

        spoken, spoken_log, _sid = ask("What is 2+2?", extra={"speak": "1"})
        spoken_body = spoken.json()
        check("talk on 1.2 keeps 1.2", spoken.status_code == 200 and spoken_body.get("model") == "Daedalus 1.2" and spoken_body.get("model_requested") == "daedalus-1.2", str({k: spoken_body.get(k) for k in ("model", "model_requested", "reply")}))
        check("talk on 1.2 is not the speech writer", "Daedalus Speech" not in (spoken_body.get("model") or "") and "Spoken fixture line" not in (spoken_body.get("reply") or ""), (spoken_body.get("reply") or "")[:200])
        check("talk on 1.2 may attach audio without changing the model", spoken_body.get("model") == "Daedalus 1.2" and spoken_body.get("model_requested") == "daedalus-1.2")

        speech, speech_log, _sp = ask("hello there", model="daedalus-speech")
        speech_body = speech.json()
        check("explicit speech still uses the speech path", speech.status_code == 200 and speech_body.get("model") == "Daedalus Speech" and speech_body.get("model_requested") == "daedalus-speech", str({k: speech_body.get(k) for k in ("model", "model_requested", "reply")}))
        check("explicit speech uses the speech writer", "Spoken fixture line" in (speech_body.get("reply") or ""), (speech_body.get("reply") or "")[:200])

        from PIL import Image as _Image
        jpeg_buf = io.BytesIO()
        _Image.new("RGB", (8, 8), (18, 18, 18)).save(jpeg_buf, format="JPEG")
        jpeg = jpeg_buf.getvalue()

        def upload_screen(model, extra=None):
            conv = client.post("/conversations", headers=headers)
            check("screen chat", conv.status_code == 200 and conv.json().get("id"), conv.text[:200])
            data = {"conversation_id": str(conv.json()["id"]), "model": model, "caption": "What do you see?"}
            if extra:
                data.update(extra)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                response = client.post(
                    "/upload",
                    data=data,
                    files={"file": ("screen.jpg", jpeg, "image/jpeg")},
                    headers=headers,
                )
            return response, buf.getvalue()

        share, share_log = upload_screen("daedalus-1.2", {"speak": "1"})
        share_body = share.json()
        check(
            "1.2 plus screen-share stays 1.2",
            share.status_code == 200 and share_body.get("model") == "Daedalus 1.2" and share_body.get("model_requested") == "daedalus-1.2",
            str({k: share_body.get(k) for k in ("model", "model_requested", "reply")}) + share.text[:240],
        )
        check("1.2 plus screen-share is not the speech writer", "Spoken fixture line" not in (share_body.get("reply") or "") and "Daedalus Speech" not in (share_body.get("model") or ""), (share_body.get("reply") or "")[:240])

        speech_share, _ssl = upload_screen("daedalus-speech")
        speech_share_body = speech_share.json()
        check(
            "explicit speech plus screen-share stays speech",
            speech_share.status_code == 200 and speech_share_body.get("model") == "Daedalus Speech" and speech_share_body.get("model_requested") == "daedalus-speech",
            str({k: speech_share_body.get(k) for k in ("model", "model_requested", "reply")}) + speech_share.text[:240],
        )


if __name__ == "__main__":
    main_check()
    print("all ordinary output checks passed")
