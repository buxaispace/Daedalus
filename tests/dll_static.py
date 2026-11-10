"""Static DLL inspection. Real synthetic PE bytes. Provider calls mocked. No uploaded entrypoint is run."""
import io
import os
import sys
import tempfile
import threading
import time
import zipfile
import ctypes
import subprocess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-dll-static"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["SIGNUP_GLOBAL_PER_10MIN"] = "100"
os.environ["SIGNUP_GLOBAL_PER_HOUR"] = "100"
os.environ["SIGNUP_IP_PER_10MIN"] = "20"

import dll_inspect
import main
import run5
from tests.synthetic_pe import build_managed_dll, build_native_dll
from fastapi.testclient import TestClient

MAGIC = "SYNTHETIC_DLL_HELLO"
NATIVE_MAGIC = "SYNTHETIC_NATIVE_STRING"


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


def assert_no_load(fn):
    calls = []
    real_cdll = ctypes.CDLL
    real_popen = subprocess.Popen
    real_system = os.system

    def boom_cdll(*a, **k):
        calls.append(("CDLL", a[:1]))
        raise AssertionError("uploaded DLL must not be loaded")

    class BoomPopen(subprocess.Popen):
        def __init__(self, *a, **k):
            calls.append(("Popen", a[:1]))
            raise AssertionError("uploaded DLL must not be spawned")

    def boom_system(*a, **k):
        calls.append(("system", a[:1]))
        raise AssertionError("uploaded DLL must not be os.system")

    ctypes.CDLL = boom_cdll
    if hasattr(ctypes, "WinDLL"):
        ctypes.WinDLL = boom_cdll
    if hasattr(ctypes, "WinDLL"):
        pass
    subprocess.Popen = BoomPopen
    os.system = boom_system
    try:
        return fn(), calls
    finally:
        ctypes.CDLL = real_cdll
        subprocess.Popen = real_popen
        os.system = real_system


def unit_inspect():
    managed = build_managed_dll()
    native = build_native_dll()
    check("managed fixture is a PE", dll_inspect.looks_like_pe(managed) and managed[:2] == b"MZ")
    check("native fixture is a PE", dll_inspect.looks_like_pe(native))

    report, calls = assert_no_load(lambda: dll_inspect.inspect_uploaded_dll(managed, "plugins/Greeter.dll"))
    check("managed inspect did not load/spawn", calls == [], str(calls))
    text = report.get("text") or ""
    check("managed kind", str(report.get("kind") or "").startswith("managed"), str(report.get("kind")))
    check("managed reconstructs Hello body", "return " in text and MAGIC in text, text)
    check("managed is not a symbol-list-only report", "class Fixture.Greeter" in text and "string Hello()" in text, text)
    check("managed does not claim CLR load", "did not load" in text.lower() or "not executed" in text.lower(), text)
    check("managed lists unresolved refs without fetching", "mscorlib" in text and "not loaded" in text.lower(), text)

    nrep, ncalls = assert_no_load(lambda: dll_inspect.inspect_uploaded_dll(native, "bin/Native.dll"))
    check("native inspect did not load/spawn", ncalls == [], str(ncalls))
    ntext = nrep.get("text") or ""
    check("native kind", nrep.get("kind") == "native", str(nrep.get("kind")))
    check("native export name", "SyntheticExport" in ntext, ntext)
    check("native import name", "Sleep" in ntext and "KERNEL32" in ntext.upper(), ntext)
    check("native string", NATIVE_MAGIC in ntext, ntext)
    check("native is not claimed source", "not recovered original source" in ntext.lower() or "not a decompilation of function bodies" in ntext.lower(), ntext)

    bad = dll_inspect.inspect_uploaded_dll(b"MZ\x00\x00not-a-pe", "bad.dll")
    check("malformed PE is explicit", (bad.get("kind") == "malformed") and "PE signature" in (bad.get("text") or ""), str(bad)[:400])
    huge = b"MZ" + b"A" * (dll_inspect.DLL_INSPECT_MAX_BYTES + 10)
    over = dll_inspect.inspect_uploaded_dll(huge, "huge.dll")
    check("oversize is omitted with limit", over.get("kind") == "oversize" and "over the per-DLL inspect limit" in (over.get("text") or ""), str(over)[:300])
    nope = dll_inspect.inspect_uploaded_dll(b"plain text", "notes.dll")
    check("non-PE dll is unsupported not garbage text", nope.get("kind") == "unsupported" and "plain text" not in (nope.get("text") or ""), str(nope)[:300])

    saved = dll_inspect._inspect_inner

    def sleepy(*a, **k):
        time.sleep(2)
        return saved(*a, **k)

    dll_inspect._inspect_inner = sleepy
    saved_t = dll_inspect.DLL_INSPECT_TIMEOUT_S
    dll_inspect.DLL_INSPECT_TIMEOUT_S = 0.05
    try:
        timed = dll_inspect.inspect_uploaded_dll(managed, "slow.dll")
        check("timeout is explicit partial", timed.get("kind") == "timeout" and timed.get("partial") is True, str(timed)[:300])
    finally:
        dll_inspect._inspect_inner = saved
        dll_inspect.DLL_INSPECT_TIMEOUT_S = saved_t

    import builtins
    real_import = builtins.__import__
    held = {k: sys.modules.pop(k) for k in list(sys.modules) if k.split(".")[0] in ("pefile", "dnfile", "dncil")}

    def fake_import(name, *a, **k):
        if name.split(".")[0] in ("pefile", "dnfile", "dncil"):
            raise ImportError("forced absent")
        return real_import(name, *a, **k)

    builtins.__import__ = fake_import
    try:
        absent = dll_inspect.inspect_uploaded_dll(managed, "tool.dll")
        check("missing parser is tool-absent", absent.get("kind") == "tool-absent" and "not installed" in (absent.get("text") or ""), str(absent)[:400])
    finally:
        builtins.__import__ = real_import
        sys.modules.update(held)

    direct = main.extract_text_from_uploaded_file("Greeter.dll", managed, "Hello")
    check("direct upload extract uses inspect", direct and MAGIC in direct and "DLL inspect status" in direct, str(direct)[:300])

    images = [(f"assets/img_{i}.png", b"\x89PNG" + bytes([i]) * 8) for i in range(12)]
    z = make_zip(
        images
        + [
            ("plugins/Greeter.dll", managed),
            ("bin/Native.dll", native),
            ("pkg/a/util.dll", managed),
            ("pkg/b/util.dll", native),
            ("src/app.py", "print('ok')\n"),
        ]
    )
    packed = main.unpack_uploaded_zip(z, "mods.zip", "Greeter")
    check("zip unpacks", packed is not None)
    ptext = packed.get("text") or ""
    files = dict(packed.get("files") or [])
    check("zip inventories managed dll", "plugins/Greeter.dll" in ptext and "dll" in ptext.lower(), ptext[:500])
    check("zip stores decompiled later dll not just the name", MAGIC in files.get("plugins/Greeter.dll", ""), files.get("plugins/Greeter.dll", "")[:400])
    bins = dict(packed.get("binaries") or [])
    check("zip keeps original dll bytes for later refs", bins.get("plugins/Greeter.dll", b"")[:2] == b"MZ", str(list(bins)))
    check("zip stores native metadata", NATIVE_MAGIC in files.get("bin/Native.dll", ""), files.get("bin/Native.dll", "")[:300])
    check("zip keeps source after dlls", "print('ok')" in files.get("src/app.py", "") or "print('ok')" in ptext)
    check("duplicate util.dll paths both stored", "pkg/a/util.dll" in files and "pkg/b/util.dll" in files)

    run5._CONV_PROJECTS.clear()
    run5.remember_project_files(3, 9, "mods.zip", list(files.items()), packed.get("inventory") or "", binaries=list(bins.items()))
    reread = run5.reread_prompt(3, 9, "Re-read plugins/Greeter.dll")
    check("reread injects current decompiled Hello", MAGIC in reread and "return" in reread, reread[-500:])
    amb = run5.reread_prompt(3, 9, "Open util.dll")
    check("duplicate dll basename is not guessed", "pkg/a/util.dll" in amb and "pkg/b/util.dll" in amb and "Not guessing" in amb, amb[:400])
    other = run5.reread_prompt(4, 9, "Re-read plugins/Greeter.dll")
    check("dll store is user-scoped", MAGIC not in other)
    run5.remember_project_files(3, 9, "mods.zip", [("plugins/Greeter.dll", "REPLACED_DLL_BODY\n")], "replaced")
    after = run5.reread_prompt(3, 9, "Re-read plugins/Greeter.dll")
    check("dll replacement invalidates stale inspect", "REPLACED_DLL_BODY" in after and MAGIC not in after, after[-300:])
    run5._CONV_PROJECTS.clear()


def http_upload_reread():
    saved_paid = main.PAID_CODING_MODEL
    blobs = []

    def fake_llm(model, messages=None, *args, **kwargs):
        if messages is None:
            messages = args[0] if args else []
        blob = "\n".join(str(m.get("content") or "") for m in (messages or []) if isinstance(m, dict))
        blobs.append(blob)
        if MAGIC in blob:
            return "Static inspect saw " + MAGIC
        if NATIVE_MAGIC in blob:
            return "Native inspect saw " + NATIVE_MAGIC
        return "Fixture reply."

    main.call_llm_with_failover = fake_llm
    main.call_openrouter = lambda messages, *a, **k: fake_llm("or", messages)
    main.call_fast_llm = lambda *a, **k: "fast"
    main.summarize_title = lambda *a, **k: "Fixture title"
    main.run4.search_web = lambda *a, **k: []

    with TestClient(main.app) as client:
        created = client.post(
            "/register",
            data={"email": "dll.static@gmail.com", "password": "secret12", "display_name": "Dll", "agreed": "yes"},
            headers={"X-Forwarded-For": "203.0.113.81"},
        )
        check("signup", created.status_code == 200 and created.json().get("token"), str(created.json())[:200])
        db = main.SessionLocal()
        user = db.query(main.User).filter(main.User.email == "dll.static@gmail.com").one()
        user.plan = "premium"
        db.commit()
        uid = user.id
        db.close()
        headers = {"Authorization": "Bearer " + created.json()["token"]}
        conv_id = client.post("/conversations", headers=headers).json()["id"]
        blobs.clear()
        up = client.post(
            "/upload",
            data={"conversation_id": str(conv_id), "model": "daedalus-1.2", "caption": "Inspect Greeter.dll Hello"},
            files=[("file", ("Greeter.dll", build_managed_dll(), "application/octet-stream"))],
            headers=headers,
        )
        check("dll upload 200", up.status_code == 200, up.text[:240])
        first = blobs[0] if blobs else ""
        check("upload prompt contains decompiled Hello", MAGIC in first and "return" in first, first[-500:])
        stored = run5.lookup_project_files(uid, conv_id, ["Greeter.dll"])
        check("conversation store has inspect text", MAGIC in "".join(t for _p, t in (stored.get("exact") or [])), str(stored)[:200])
        blobs.clear()
        follow = client.post(
            "/chat",
            data={"message": "Re-read Greeter.dll and quote Hello", "conversation_id": str(conv_id), "model": "daedalus-1.2"},
            headers=headers,
        )
        check("dll reread follow-up 200", follow.status_code == 200, follow.text[:200])
        fblob = blobs[0] if blobs else ""
        check("follow-up reread uses stored decompile", MAGIC in fblob, fblob[-400:])
        check("follow-up reply saw Hello", MAGIC in (follow.json().get("reply") or ""), (follow.json().get("reply") or "")[:200])

        z = make_zip([("plugins/Greeter.dll", build_managed_dll()), ("bin/Native.dll", build_native_dll())])
        conv2 = client.post("/conversations", headers=headers).json()["id"]
        blobs.clear()
        up2 = client.post(
            "/upload",
            data={"conversation_id": str(conv2), "model": "daedalus-1.2", "caption": "Inspect both dlls"},
            files=[("file", ("mods.zip", z, "application/zip"))],
            headers=headers,
        )
        check("zip with dlls 200", up2.status_code == 200, up2.text[:200])
        zblob = blobs[0] if blobs else ""
        check("zip upload includes managed and native reports", MAGIC in zblob and NATIVE_MAGIC in zblob, zblob[-600:])
    main.PAID_CODING_MODEL = saved_paid
    run5._CONV_PROJECTS.clear()


if __name__ == "__main__":
    unit_inspect()
    http_upload_reread()
    print("all dll static checks passed")
