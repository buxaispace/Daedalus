"""Managed C# class-library compile + sandbox download. Real csc when SDK is present."""
import io
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if os.path.isdir("/tmp/dotnet-sdk"):
    os.environ.setdefault("DAEDALUS_DOTNET_ROOT", "/tmp/dotnet-sdk")

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-dll-compile"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)

import dll_compile
import dll_inspect
import main
import run5
from fastapi.testclient import TestClient

HELLO_CS = """\
using System;
public static class Greeter {
    public static string Hello() {
        return "SYNTHETIC_DLL_HELLO";
    }
}
"""
MISSING_REF_CS = """\
public class Plugin {
    public void Awake() {
        UnityEngine.Debug.Log("no");
    }
}
"""
SYNTAX_CS = "public class Broken { this is not csharp }\n"


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def unit_intent():
    check("compile dll is detected", dll_compile.wants_dll_build("please compile this to a dll"))
    check("export dll is detected", dll_compile.wants_dll_build("export a class library dll for me"))
    check("inspect is not compile", not dll_compile.wants_dll_build("Re-read Greeter.dll and quote Hello"))
    check("native ask is flagged", dll_compile.wants_native_dll("compile this C++ dll"))
    tools = dll_compile.detect_compiler()
    print("compiler probe", tools.get("kind"), tools.get("tfm"), tools.get("root"))
    return bool(tools.get("ok"))


def unit_compile(have_compiler):
    if not have_compiler:
        result = dll_compile.compile_csharp_library([("Greeter.cs", HELLO_CS)])
        check("missing sdk is tool-absent", result.get("kind") == "tool-absent" and not result.get("ok"), str(result)[:400])
        check("no fake dll bytes", not result.get("dll"))
        return
    result = dll_compile.compile_csharp_library([("Greeter.cs", HELLO_CS)], output_name="Greeter.dll")
    check("compile ok", result.get("ok") is True, str(result)[:500])
    data = result.get("dll") or b""
    check("output is managed PE", dll_inspect.looks_like_pe(data) and dll_inspect.is_managed_assembly(data), str(len(data)))
    report = dll_inspect.inspect_uploaded_dll(data, "Greeter.dll")
    text = report.get("text") or ""
    check("round-trip Hello", "SYNTHETIC_DLL_HELLO" in text and "Hello" in text, text[:500])
    check("tfm is explicit", (result.get("tfm") or "").startswith("net"), str(result.get("tfm")))
    check("isolation named", "allowlisted-csc" in (result.get("isolation") or []), str(result.get("isolation")))

    bad = dll_compile.compile_csharp_library([("Broken.cs", SYNTAX_CS)])
    check("syntax failure has no dll", not bad.get("ok") and not bad.get("dll") and bad.get("kind") in {"syntax", "error"}, str(bad)[:400])
    check("syntax diagnostics present", "error CS" in (bad.get("log") or "").lower() or "error" in (bad.get("log") or "").lower(), (bad.get("log") or "")[:300])

    missing = dll_compile.compile_csharp_library([("Plugin.cs", MISSING_REF_CS)])
    check("missing unity ref does not invent success", not missing.get("ok") and not missing.get("dll"), str(missing)[:400])
    check("missing ref is explicit", missing.get("kind") in {"missing-reference", "syntax", "error"}, str(missing.get("kind")))

    hook = dll_compile.compile_csharp_library([])
    check("no source is not a dll", not hook.get("ok") and hook.get("kind") == "no-source")

    timed = dll_compile.compile_csharp_library([("Greeter.cs", HELLO_CS)], timeout_s=0)
    check("timeout path does not crash", timed.get("kind") in {"timeout", "error", "tool-absent", "ok"}, str(timed)[:300])
    if timed.get("kind") != "ok":
        check("timeout produces no dll", not timed.get("dll"))


def http_round_trip(have_compiler):
    def fake_llm(model, messages=None, *args, **kwargs):
        if messages is None:
            messages = args[0] if args else []
        blob = "\n".join(str(m.get("content") or "") for m in (messages or []) if isinstance(m, dict))
        if "Greeter" in blob or "compile" in blob.lower():
            return "Here is a class library.\n```csharp Greeter.cs\n" + HELLO_CS + "\n```\n"
        return "Fixture reply."

    main.call_llm_with_failover = fake_llm
    main.call_openrouter = lambda messages, *a, **k: fake_llm("or", messages)
    main.call_fast_llm = lambda *a, **k: "fast"
    main.summarize_title = lambda *a, **k: "Fixture title"
    main.run4.search_web = lambda *a, **k: []

    with TestClient(main.app) as client:
        created = client.post(
            "/register",
            data={"email": "dll.compile@gmail.com", "password": "secret12", "display_name": "Dllc", "agreed": "yes"},
            headers={"X-Forwarded-For": "203.0.113.91"},
        )
        check("signup", created.status_code == 200 and created.json().get("token"), str(created.json())[:200])
        db = main.SessionLocal()
        user = db.query(main.User).filter(main.User.email == "dll.compile@gmail.com").one()
        user.plan = "premium"
        db.commit()
        uid = user.id
        db.close()
        headers = {"Authorization": "Bearer " + created.json()["token"]}
        conv_id = client.post("/conversations", headers=headers).json()["id"]
        up = client.post(
            "/upload",
            data={"conversation_id": str(conv_id), "model": "daedalus-1.2", "caption": "compile this to a dll named Greeter.dll"},
            files=[("file", ("Greeter.cs", HELLO_CS.encode(), "text/plain"))],
            headers=headers,
        )
        check("compile upload 200", up.status_code == 200, up.text[:300])
        reply = up.json().get("reply") or ""
        if have_compiler:
            check("reply claims real compile", "Compile succeeded" in reply and "Greeter.dll" in reply, reply[:600])
            check("download link present", "/sandbox/file/" in reply, reply[-400:])
            import re
            urls = re.findall(r"\(/sandbox/file/([^)]+)\)", reply)
            check("dll token extracted", bool(urls), reply[-300:])
            token = None
            for u in urls:
                got = client.get("/sandbox/file/" + u, headers=headers)
                if got.status_code == 200 and got.content[:2] == b"MZ":
                    token = u
                    body = got.content
                    break
            check("fetched real PE bytes", token is not None and body[:2] == b"MZ", str(urls))
            check("content-disposition dll", "Greeter.dll" in (got.headers.get("content-disposition") or ""), str(got.headers))
            inspect = dll_inspect.inspect_uploaded_dll(body, "Greeter.dll")
            check("downloaded bytes decompile Hello", "SYNTHETIC_DLL_HELLO" in (inspect.get("text") or ""), (inspect.get("text") or "")[:400])
            other = client.post(
                "/register",
                data={"email": "dll.compile.other@gmail.com", "password": "secret12", "display_name": "Other", "agreed": "yes"},
                headers={"X-Forwarded-For": "203.0.113.92"},
            )
            other_h = {"Authorization": "Bearer " + other.json()["token"]}
            denied = client.get("/sandbox/file/" + token, headers=other_h)
            check("dll download is user-scoped", denied.status_code == 404, str(denied.status_code))
        else:
            check("honest missing compiler", "requires a Microsoft .NET SDK" in reply or "tool-absent" in reply.lower() or "not available" in reply.lower(), reply[:700])
            check("no bogus dll success", "Compile succeeded" not in reply, reply[:400])

        native = client.post(
            "/chat",
            data={"message": "compile this C++ dll from native.cpp", "conversation_id": str(conv_id), "model": "daedalus-1.2"},
            headers=headers,
        )
        nreply = native.json().get("reply") or native.text
        check("native c++ is unsupported", "Native C/C++" in nreply or "not supported" in nreply.lower(), nreply[:400])

        run5._CONV_PROJECTS.clear()
        run5.remember_project_files(uid, conv_id, "hooks.zip", [
            ("Directory.Build.targets", "<Project><Target Name='Exec' /></Project>"),
            ("Plugin.csproj", "<Project Sdk='Microsoft.NET.Sdk'><ItemGroup><Analyzer Include='evil.dll'/></ItemGroup></Project>"),
            ("Plugin.cs", HELLO_CS),
        ])
        src, notes = dll_compile.collect_csharp_sources(uid, conv_id, "compile this to a dll", "")
        check("csproj is not compiled", not any(p.lower().endswith(".csproj") for p, _ in src), str(src))
        check("targets ignored", any("MSBuild" in n or "Ignored" in n for n in notes), str(notes))
        check("cs source kept", any(p.endswith("Plugin.cs") for p, _ in src), str(src))


def zip_source_input():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("src/Greeter.cs", HELLO_CS)
        zf.writestr("Plugin.csproj", "<Project Sdk='Microsoft.NET.Sdk'></Project>")
        zf.writestr("nuget.config", "<configuration></configuration>")
    packed = main.unpack_uploaded_zip(buf.getvalue(), "mod.zip", "compile")
    files = dict(packed.get("files") or [])
    check("zip keeps cs source", "using System" in files.get("src/Greeter.cs", ""), str(files.keys()))
    check("zip stores csproj as text not executed", "Sdk" in files.get("Plugin.csproj", ""))


if __name__ == "__main__":
    have = unit_intent()
    unit_compile(have)
    zip_source_input()
    http_round_trip(have)
    print("all dll compile checks passed")
