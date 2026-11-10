"""Archive coverage, follow-up re-read, replacement invalidation, mocked Kimi routing.

Synthetic fixtures. Provider HTTP is mocked. No live paid API calls.
"""
import io
import json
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
os.environ["SECRET_KEY"] = "test-secret-key-for-archive-reread"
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

KIMI = "moonshotai/kimi-k3.1-pro"
MAGIC_LATER = "MAGIC_LATER_TOKEN_9f3c"
MAGIC_OLD = "MAGIC_OLD_BYTES_aaaa"
MAGIC_NEW = "MAGIC_NEW_BYTES_bbbb"
MARKER_DEEP = "IMPORTANT_LINE_AFTER_THE_CUT " + ("Z" * 200)


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()


def synthetic_project(later_body, extra=None):
    """Deterministic zip: images first, nested dirs, duplicate basenames, deep source, helpers/config/tests."""
    entries = [(f"assets/img_{i:02d}.png", b"\x89PNG\r\n" + bytes([i]) * 12) for i in range(40)]
    entries += [(f"filler/note_{i:02d}.txt", f"filler {i}\n") for i in range(55)]
    entries += [
        ("node_modules/left-pad/index.js", "module.exports = function () {};\n"),
        ("pkg/a/util.py", "UTIL_A = 'alpha-branch'\n"),
        ("pkg/b/util.py", "UTIL_B = 'beta-branch'\n"),
        ("pkg/deep/later.py", later_body),
        ("helpers.py", "def greet():\n    return 'Hello, Northglass!'\n"),
        ("config.toml", "name = 'synthetic-fixture'\n"),
        ("tests/test_app.py", "def test_ok():\n    assert True\n"),
        ("src/app.py", "from helpers import greet\nprint(greet())\n"),
        ("../escape.py", "should-not-extract\n"),
        ("__MACOSX/._junk.md", "resource-fork\n"),
    ]
    if extra:
        entries.extend(extra)
    return make_zip(entries)


class OfflineHTTP:
    async def get(self, *args, **kwargs):
        raise main.httpx.ConnectError("offline fixture")

    async def post(self, *args, **kwargs):
        raise main.httpx.ConnectError("offline fixture")


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self.headers = {}
        self.text = json.dumps(payload)
        self._payload = payload

    def json(self):
        return self._payload


def unit_archive_and_reread():
    packed = main.unpack_uploaded_zip(synthetic_project(f"{MAGIC_LATER}\n{MARKER_DEEP}\n"), "project.zip", "")
    check("synthetic zip unpacks", packed is not None)
    text = packed.get("text") or ""
    files = dict(packed.get("files") or [])
    check("inventory lists nested later.py", "pkg/deep/later.py" in text and "pkg/deep/later.py" in files)
    check("inventory lists both util.py paths", "pkg/a/util.py" in text and "pkg/b/util.py" in text)
    check("helpers/config/tests are source", "helpers.py" in files and "config.toml" in files and "tests/test_app.py" in files)
    check("listing is not treated as a full read", "Listing names is not the same as reading a file" in text)
    check("images are skipped not dumped", "assets/img_00.png" in text and "\x89PNG" not in text)
    check("node_modules skipped", "dependency or generated folder" in text and "left-pad" not in (files.get("node_modules/left-pad/index.js") or ""))
    check("path traversal rejected", "escape.py" not in files and "rejected" in text.lower())
    check("macosx junk not stored", all("MACOSX" not in p and ".__" not in p for p in files))
    check("deep marker is stored even if prompt-budgeted", MAGIC_LATER in files["pkg/deep/later.py"] and MARKER_DEEP in files["pkg/deep/later.py"])
    if MAGIC_LATER not in text:
        check("omitted later.py is addressable", "pkg/deep/later.py" in text and "not a whole-project inspection" in text.lower())
    else:
        check("later.py made the bounded embed", MAGIC_LATER in text)

    huge = make_zip([("big.py", "x" * (main.ZIP_FILE_MAX_BYTES + 80))])
    packed_huge = main.unpack_uploaded_zip(huge, "huge.zip")
    check("oversize source is skipped with a limit note", packed_huge is not None and "over per-file limit" in (packed_huge.get("text") or ""))
    check("oversize source is not stored as text", not dict(packed_huge.get("files") or []))

    run5._CONV_PROJECTS.clear()
    digest1 = run5.remember_project_files(7, 11, "project.zip", list(files.items()), packed.get("inventory") or "")
    prompt = run5.reread_prompt(7, 11, "Re-read pkg/deep/later.py and quote the important line")
    check("named re-read uses stored later.py bytes", MAGIC_LATER in prompt and MARKER_DEEP in prompt)
    check("re-read is not a prior summary", "Current uploaded file contents" in prompt)
    amb = run5.reread_prompt(7, 11, "Open util.py")
    check("same basename is not guessed", "pkg/a/util.py" in amb and "pkg/b/util.py" in amb and "Not guessing" in amb)
    check("ambiguous re-read includes both bodies", "UTIL_A" in amb and "UTIL_B" in amb)
    other = run5.reread_prompt(8, 11, "Re-read pkg/deep/later.py")
    check("store is user-scoped", MAGIC_LATER not in other)
    digest2 = run5.remember_project_files(7, 11, "project.zip", [("pkg/deep/later.py", MAGIC_NEW + "\n")], "replaced")
    check("replacement changes digest", digest1 != digest2)
    after = run5.reread_prompt(7, 11, "Re-read pkg/deep/later.py")
    check("replacement invalidates stale bytes", MAGIC_NEW in after and MAGIC_OLD not in after and MAGIC_LATER not in after)
    run5._CONV_PROJECTS.clear()

    saved_paid = main.PAID_CODING_MODEL
    main.PAID_CODING_MODEL = KIMI
    try:
        check(
            "premium coding uses configured Kimi",
            main.coding_model_for_task("premium", "daedalus-1.2", "hard", True) == KIMI,
        )
        check(
            "dev coding uses configured Kimi",
            main.coding_model_for_task("dev", "daedalus-1.2", "hard", True) == KIMI,
        )
        check(
            "plus coding uses configured Kimi",
            main.coding_model_for_task("plus", "daedalus-1.1", "hard", True) == KIMI,
        )
        non_stem = main.coding_model_for_task("premium", "daedalus-1.2", "hard", False)
        check("non-coding 1.2 is not silently switched to Kimi", non_stem != KIMI)
        check("free coding does not take the paid coding model", main.coding_model_for_task("free", "daedalus-1.0", "hard", True) != KIMI)
        check("model id default is unchanged", (os.getenv("PAID_CODING_MODEL") or "") == "")
    finally:
        main.PAID_CODING_MODEL = saved_paid

    fence = "```python helpers.py\ndef greet():\n    return 'Hello, Northglass!'\n```\n" + ("keep going " * 20)
    posts = []

    def fake_post(url, json=None, timeout=None, headers=None):
        posts.append(json)
        return _Resp(200, {"model": "openrouter/kimi-fixture", "choices": [{"message": {"content": fence}, "finish_reason": "length"}]})

    old_key = os.environ.get("OPENROUTER_API_KEY")
    os.environ["OPENROUTER_API_KEY"] = "test-not-a-real-key"
    saved_post = main.httpx.post
    main.httpx.post = fake_post
    main._OR_COOLDOWN_UNTIL.clear()
    main.REPLY_INCOMPLETE.set(False)
    try:
        out = main.call_openrouter([{"role": "user", "content": "write helpers.py"}], 0.2, 64, "low", model=main.OPENROUTER_MODEL_12)
        check("substantial length-cut reply is kept", out is not None and "helpers.py" in out and "Hello, Northglass!" in out)
        check("length-cut sets incomplete flag", main.REPLY_INCOMPLETE.get() is True)
        main.REPLY_INCOMPLETE.set(False)
        posts.clear()

        def fake_short(url, json=None, timeout=None, headers=None):
            return _Resp(200, {"model": "x", "choices": [{"message": {"content": "cut"}, "finish_reason": "length"}]})

        main.httpx.post = fake_short
        short = main.call_openrouter([{"role": "user", "content": "ping"}], 0.2, 64, "low", model=main.OPENROUTER_MODEL_12)
        check("short length stub is still a failure", short is None)
        check("short stub does not mark incomplete", main.REPLY_INCOMPLETE.get() is False)
    finally:
        main.httpx.post = saved_post
        main._OR_COOLDOWN_UNTIL.clear()
        main.REPLY_INCOMPLETE.set(False)
        if old_key is None:
            os.environ.pop("OPENROUTER_API_KEY", None)
        else:
            os.environ["OPENROUTER_API_KEY"] = old_key


def http_flow():
    saved_paid = main.PAID_CODING_MODEL
    main.PAID_CODING_MODEL = KIMI
    os.environ["OPENROUTER_API_KEY"] = "test-not-a-real-key"
    os.environ["ALLOW_PAID_12"] = "1"
    models = []
    blobs = []
    fast_hits = []

    files_reply = (
        "```python main.py\nfrom helpers import greet\nprint(greet())\n```\n"
        "```python helpers.py\ndef greet():\n    return 'Hello, Northglass!'\n```\n"
    )

    def fake_llm(model, messages=None, *args, **kwargs):
        models.append(model)
        if messages is None:
            messages = args[0] if args else []
        blob = "\n".join(str(m.get("content") or "") for m in (messages or []) if isinstance(m, dict))
        blobs.append(blob)
        if "truncate-me" in blob.lower():
            main.mark_reply_incomplete()
            return "```python main.py\nprint('partial-but-kept')\n```\n```python helpers.py\ndef greet():\n    return 'Hello, Northglass!'\n```"
        if MAGIC_NEW in blob:
            return "Replacement seen: " + MAGIC_NEW + "\n" + files_reply
        if MAGIC_LATER in blob or MARKER_DEEP in blob:
            return "Inspected later.py: " + MAGIC_LATER + "\n" + files_reply
        if "util.py" in blob and "Not guessing" in blob:
            return "Both util.py files: UTIL_A and UTIL_B\n" + files_reply
        if "downloadable files" in blob.lower() or "named fence" in blob.lower() or "```python main.py" in blob:
            return files_reply
        if "function sum" in blob.lower():
            return "```javascript\nfunction sum(xs){let n=0; xs.forEach(x=>{n+=x}); return n;}\n```"
        return "Fixture coding reply."

    def fake_openrouter(messages, *args, **kwargs):
        model = kwargs.get("model") or "openrouter-default"
        return fake_llm(model, messages)

    def fake_fast(*args, **kwargs):
        fast_hits.append("fast")
        return "fast-20b-fixture"

    main.get_shared_http = lambda: OfflineHTTP()
    main.run4.search_web = lambda *a, **k: []
    main.call_llm_with_failover = fake_llm
    main.call_openrouter = fake_openrouter
    main.call_fast_llm = fake_fast
    main.summarize_title = lambda *a, **k: "Fixture title"
    main.call_speech_text_model = lambda messages: "Spoken fixture line."
    main.synthesize_speech_audio = lambda *a, **k: "data:audio/wav;base64,Zg=="

    with TestClient(main.app) as client:
        created = client.post(
            "/register",
            data={"email": "archive.reread@gmail.com", "password": "secret12", "display_name": "Arc", "agreed": "yes"},
            headers={"X-Forwarded-For": "203.0.113.71"},
        )
        body = created.json()
        check("signup", created.status_code == 200 and body.get("token"), str(body)[:240])
        db = main.SessionLocal()
        user = db.query(main.User).filter(main.User.email == "archive.reread@gmail.com").one()
        user.plan = "premium"
        db.commit()
        db.close()
        headers = {"Authorization": "Bearer " + body["token"]}

        conv = client.post("/conversations", headers=headers)
        check("new chat", conv.status_code == 200 and conv.json().get("id"), conv.text[:200])
        conv_id = conv.json()["id"]

        zip_bytes = synthetic_project(f"{MAGIC_LATER}\n{MARKER_DEEP}\n")
        notes = (
            "User notes for this synthetic fixture: inspect pkg/deep/later.py and keep both util.py paths.\n"
            f"Look for {MAGIC_LATER}.\n"
        )
        models.clear()
        blobs.clear()
        fast_hits.clear()
        up = client.post(
            "/upload",
            data={
                "conversation_id": str(conv_id),
                "model": "daedalus-1.2",
                "caption": "Analyze this project and return updated main.py and helpers.py as downloadable files and a zip.",
            },
            files=[
                ("file", ("project.zip", zip_bytes, "application/zip")),
                ("file", ("notes.txt", notes.encode("utf-8"), "text/plain")),
            ],
            headers=headers,
        )
        up_body = up.json()
        up_reply = up_body.get("reply") or ""
        check("upload 200", up.status_code == 200, up.text[:300])
        check("upload coding used configured Kimi", models and models[0] == KIMI, str(models[:4]))
        check("upload did not take the fast 20B path", fast_hits == [], str(fast_hits))
        first_blob = blobs[0] if blobs else ""
        check("upload prompt inventories nested paths", "pkg/deep/later.py" in first_blob and "pkg/a/util.py" in first_blob and "pkg/b/util.py" in first_blob, first_blob[:500])
        check("upload keeps user notes", "User notes for this synthetic fixture" in first_blob, first_blob[:400])
        check("upload prompt includes later.py contents or an honest omit", MAGIC_LATER in first_blob or "pkg/deep/later.py" in first_blob, first_blob[:500])
        db = main.SessionLocal()
        row = db.query(main.User).filter(main.User.email == "archive.reread@gmail.com").one()
        uid = row.id
        db.close()
        stored_later = run5.lookup_project_files(uid, conv_id, ["pkg/deep/later.py"])
        later_text = "".join(t for _p, t in (stored_later.get("exact") or []))
        check("conversation store has full later.py", MAGIC_LATER in later_text and MARKER_DEEP in later_text, later_text[:200])
        check("notes file is stored", bool(run5.lookup_project_files(uid, conv_id, ["notes.txt"]).get("exact")))

        urls = re.findall(r"\(/sandbox/file/([A-Za-z0-9_-]+)\)", up_reply)
        check("upload reply has sandbox download urls", len(urls) >= 3, up_reply[-400:])
        got = {}
        for token in urls:
            res = client.get("/sandbox/file/" + token, headers=headers)
            check("upload download serves", res.status_code == 200 and res.content, str(res.status_code))
            disp = res.headers.get("content-disposition") or ""
            name = re.search(r'filename="([^"]+)"', disp)
            name = name.group(1) if name else ""
            if name == "daedalus_files.zip" or (res.headers.get("content-type") or "").startswith("application/zip"):
                zf = zipfile.ZipFile(io.BytesIO(res.content))
                check("upload zip has named files", set(zf.namelist()) == {"main.py", "helpers.py"}, str(zf.namelist()))
                for n in zf.namelist():
                    got[n] = zf.read(n).decode("utf-8")
            elif name:
                got[name] = res.content.decode("utf-8")
        check("upload downloads match fences", "Hello, Northglass!" in got.get("helpers.py", "") and "from helpers import greet" in got.get("main.py", ""), str(got.keys()))
        td = tempfile.mkdtemp()
        open(os.path.join(td, "helpers.py"), "w", encoding="utf-8").write(got["helpers.py"])
        open(os.path.join(td, "main.py"), "w", encoding="utf-8").write(got["main.py"])
        ran = subprocess.run([sys.executable, "main.py"], cwd=td, capture_output=True, text=True, timeout=8)
        check("downloaded program from upload zip runs", ran.returncode == 0 and "Hello, Northglass!" in (ran.stdout or ""), (ran.stdout or "") + (ran.stderr or ""))

        models.clear()
        blobs.clear()
        fast_hits.clear()
        follow = client.post(
            "/chat",
            data={
                "message": "Re-read pkg/deep/later.py and quote the important line. Also open util.py.",
                "conversation_id": str(conv_id),
                "model": "daedalus-1.2",
            },
            headers=headers,
        )
        follow_body = follow.json()
        check("follow-up 200", follow.status_code == 200, follow.text[:240])
        check("follow-up coding used configured Kimi", models and models[0] == KIMI, str(models[:4]))
        check("follow-up did not take the fast 20B path", fast_hits == [], str(fast_hits))
        fblob = blobs[0] if blobs else ""
        check("follow-up re-read injects later.py current bytes", MAGIC_LATER in fblob and MARKER_DEEP in fblob, fblob[-400:])
        check("follow-up does not guess util.py", "pkg/a/util.py" in fblob and "pkg/b/util.py" in fblob and "Not guessing" in fblob)
        check("follow-up keeps user notes in history or store", "User notes for this synthetic fixture" in fblob or bool(run5.lookup_project_files(uid, conv_id, ["notes.txt"]).get("exact")))
        check("follow-up reply used inspected later.py", MAGIC_LATER in (follow_body.get("reply") or ""), (follow_body.get("reply") or "")[:300])

        models.clear()
        blobs.clear()
        zip2 = synthetic_project(MAGIC_NEW + "\nreplaced-body\n")
        up2 = client.post(
            "/upload",
            data={
                "conversation_id": str(conv_id),
                "model": "daedalus-1.2",
                "caption": "Replacement zip. Re-read pkg/deep/later.py.",
            },
            files=[("file", ("project.zip", zip2, "application/zip"))],
            headers=headers,
        )
        check("replacement upload 200", up2.status_code == 200, up2.text[:200])
        models.clear()
        blobs.clear()
        fast_hits.clear()
        after = client.post(
            "/chat",
            data={
                "message": "Re-read pkg/deep/later.py now.",
                "conversation_id": str(conv_id),
                "model": "daedalus-1.2",
            },
            headers=headers,
        )
        ablob = blobs[0] if blobs else ""
        stored_now = run5.lookup_project_files(uid, conv_id, ["pkg/deep/later.py"])
        now_text = "".join(t for _p, t in (stored_now.get("exact") or []))
        check("store after replacement is new bytes", MAGIC_NEW in now_text and MAGIC_LATER not in now_text, now_text[:200])
        check("re-read after replacement injects new bytes", MAGIC_NEW in ablob, ablob[-500:])
        check("stale zip extract does not remain as current source", "replaced by a later upload" in ablob or MAGIC_LATER not in ablob.split("Current uploaded file contents")[-1], ablob[-500:])
        check("replacement follow-up used Kimi", models and models[0] == KIMI, str(models[:4]))
        check("replacement reply mentions new bytes", MAGIC_NEW in (after.json().get("reply") or ""), (after.json().get("reply") or "")[:240])

        models.clear()
        blobs.clear()
        fast_hits.clear()
        main.REPLY_INCOMPLETE.set(False)
        conv2 = client.post("/conversations", headers=headers).json()["id"]
        trunc, log = None, ""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            trunc = client.post(
                "/chat",
                data={
                    "message": "Create two downloadable files: main.py and helpers.py, and a zip. truncate-me",
                    "conversation_id": str(conv2),
                    "model": "daedalus-1.2",
                },
                headers=headers,
            )
        tbody = trunc.json()
        treply = tbody.get("reply") or ""
        check("truncated coding used Kimi", models and models[0] == KIMI, str(models[:4]))
        check("truncated reply stays honest", "stopped before it was finished" in treply.lower() or "not a complete project" in treply.lower(), treply[-300:])
        turls = re.findall(r"\(/sandbox/file/([A-Za-z0-9_-]+)\)", treply)
        check("truncated reply does not erase files", len(turls) >= 3, treply[-400:])
        for token in turls:
            res = client.get("/sandbox/file/" + token, headers=headers)
            check("truncated download still serves", res.status_code == 200 and res.content, str(res.status_code))

        models.clear()
        conv3 = client.post("/conversations", headers=headers).json()["id"]
        plain = client.post(
            "/chat",
            data={
                "message": "Fix this Python function and include helpers.py: def greet():\n    return 'Hello, Northglass!'",
                "conversation_id": str(conv3),
                "model": "daedalus-1.2",
            },
            headers=headers,
        )
        check("plain coding used configured Kimi", models and models[0] == KIMI, str(models[:4]))
        check("plain coding is not a github launch", not plain.json().get("mcp_confirm"), str(plain.json().get("mcp_confirm")))

        spoken = client.post(
            "/chat",
            data={"message": "What is 2+2?", "conversation_id": str(client.post("/conversations", headers=headers).json()["id"]), "model": "daedalus-1.2", "speak": "1"},
            headers=headers,
        )
        check("1.2 plus talk still 1.2", spoken.status_code == 200 and spoken.json().get("model") == "Daedalus 1.2" and spoken.json().get("model_requested") == "daedalus-1.2", str({k: spoken.json().get(k) for k in ("model", "model_requested")}))

        speech = client.post(
            "/chat",
            data={"message": "hello there", "conversation_id": str(client.post("/conversations", headers=headers).json()["id"]), "model": "daedalus-speech"},
            headers=headers,
        )
        check("explicit speech stays speech", speech.status_code == 200 and speech.json().get("model") == "Daedalus Speech", str(speech.json().get("model")))

    main.PAID_CODING_MODEL = saved_paid
    os.environ.pop("OPENROUTER_API_KEY", None)
    os.environ.pop("ALLOW_PAID_12", None)
    run5._CONV_PROJECTS.clear()


if __name__ == "__main__":
    unit_archive_and_reread()
    http_flow()
    print("all archive reread checks passed")
