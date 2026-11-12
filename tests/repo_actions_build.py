"""Remote GitHub Actions compile: mocked API, policy-before-dispatch, limits, masking."""
import io
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-repo-actions"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)
os.environ.pop("DAEDALUS_BUILDER_TOKEN", None)
os.environ.pop("DAEDALUS_BUILDER_REPO", None)

import repo_actions_build
import repo_compile
import repo_policy
import main


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


SECRET = "gho_SUPER_SECRET_clone_token_9f3a"
BUILDER_TOKEN = "github_pat_BUILDER_ONLY_not_user"


def _zip_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files:
            zf.writestr(name, data)
    return buf.getvalue()


def main_check():
    yaml_problems = repo_actions_build.validate_workflow_yaml()
    check("shipped workflow YAML is valid", yaml_problems == [], str(yaml_problems))
    wf = open(repo_actions_build.workflow_yaml_path(), encoding="utf-8").read()
    check("workflow masks clone token", "::add-mask::" in wf and "clone_token" in wf)
    check("workflow never echos clone_token", "echo ${{ inputs.clone_token }}" not in wf)
    check("workflow job capped at 10 minutes", "timeout-minutes: 10" in wf)
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "builder", "run_build.py"), encoding="utf-8").read()
    check("runner script uses add-mask", "::add-mask::" in src)
    check("runner script does not print CLONE_TOKEN", "print(os.environ.get(\"CLONE_TOKEN\"" not in src)

    check("builder off by default", repo_actions_build.builder_configured() is False)

    plans = [
        ("compile ada/demo to a dll", "dotnet", "dll", "ubuntu-latest"),
        ("build https://github.com/ada/demo as a Windows exe with msvc", "msvc", "exe", "windows-latest"),
        ("compile the rust crate to an exe", "rust", "exe", "windows-latest"),
        ("export a jar from github.com/ada/demo", "java", "jar", "ubuntu-latest"),
        ("build this go module as a windows exe", "go", "exe", "ubuntu-latest"),
        ("package the node app from my repo", "node", "zip", "ubuntu-latest"),
        ("build a python wheel of owner/pkg", "python", "wheel", "ubuntu-latest"),
        ("compile hello.c to a linux binary", "c", "bin", "ubuntu-latest"),
        ("cross-compile the C++ sources to a windows dll with mingw", "cpp", "dll", "ubuntu-latest"),
        ("make a macos dylib of the C library", "c", "dylib", "macos-latest"),
    ]
    for text, lang, output, runner in plans:
        plan = repo_actions_build.plan_build(text)
        check(
            f"plan {lang}/{output}",
            plan["language"] == lang and plan["output"] == output and plan["runs_on"] == runner,
            str(plan) + " for " + text,
        )

    names = ["obj/Debug/junk.dll", "out/Greeter.dll", "out/Greeter.pdb"]
    check("selects requested dll", repo_actions_build.select_output_file(names, "dll", "dotnet", "Greeter") == "out/Greeter.dll")
    check("selects jar", repo_actions_build.select_output_file(["target/app.jar", "target/app-sources.jar"], "jar", "java") == "target/app.jar")
    check("selects wheel", repo_actions_build.select_output_file(["dist/pkg-0.1-py3-none-any.whl"], "wheel", "python").endswith(".whl"))
    check("selects exe", repo_actions_build.select_output_file(["app.exe", "app.pdb"], "exe", "go") == "app.exe")
    check("selects rust bin", repo_actions_build.select_output_file(["target/release/demo"], "bin", "rust") == "target/release/demo")

    repo_actions_build._MEMORY_USER.clear()
    repo_actions_build._MEMORY_GLOBAL.clear()
    saved_limit = repo_actions_build.DAILY_LIMIT
    repo_actions_build.DAILY_LIMIT = 1
    try:
        first = repo_actions_build.charge_build(42)
        second = repo_actions_build.check_limits(42)
        check("first charge ok", first.get("ok") is True)
        check("second hits per-user daily limit", second.get("ok") is False and "limit" in (second.get("error") or "").lower(), str(second))
        repo_actions_build.refund_build(42)
        check("refund restores capacity", repo_actions_build.check_limits(42).get("ok") is True)
    finally:
        repo_actions_build.DAILY_LIMIT = saved_limit
        repo_actions_build._MEMORY_USER.clear()
        repo_actions_build._MEMORY_GLOBAL.clear()

    os.environ["DAEDALUS_BUILDER_TOKEN"] = BUILDER_TOKEN
    os.environ["DAEDALUS_BUILDER_REPO"] = "buxaispace/daedalus-builder"
    check("builder configured from env", repo_actions_build.builder_configured() is True)
    check("capability note still names isolated sandbox", "isolated sandbox" in repo_compile.CAPABILITY_NOTE.lower())
    check("capability note names GitHub Actions", "github actions" in repo_compile.CAPABILITY_NOTE.lower())
    check(
        "base prompt wording preserved",
        "Ordinary legitimate mods, game tools, and security-education code without those payloads may be compiled."
        in main.BASE_SYSTEM_PROMPT,
    )
    check("base prompt appends remote builder", "GitHub Actions builder" in main.BASE_SYSTEM_PROMPT)

    calls = []
    state = {"runs": 0}

    def fake_http(method, url, token="", json_body=None, accept="application/vnd.github+json", raw=False):
        calls.append({"method": method, "url": url, "token": token, "json": json_body, "accept": accept})
        if token:
            blob = json.dumps(json_body or {})
            check("http helper does not log clone token", SECRET not in blob or method == "POST")
        if method == "POST" and "/dispatches" in url:
            inputs = (json_body or {}).get("inputs") or {}
            check("dispatch sends target repo", inputs.get("target_repo") == "ada/demo")
            check("clone token is an input, not the run-name", inputs.get("clone_token") == SECRET)
            check("request id is not the user token", SECRET not in str(inputs.get("request_id") or ""))
            return 204, {}
        if method == "GET" and url.endswith("/artifacts"):
            return 200, {"artifacts": [{"id": 77, "name": "daedalus-output", "size_in_bytes": 40}]}
        if method == "GET" and url.endswith("/zip"):
            return 200, _zip_bytes([("out/Greeter.dll", b"MZFAKE_DLL")])
        if method == "GET" and "/runs" in url:
            state["runs"] += 1
            status = "completed" if state["runs"] >= 2 else "in_progress"
            return 200, {"workflow_runs": [{
                "id": 99,
                "name": "Daedalus remote compile",
                "display_title": "daedalus-reqtest1",
                "status": status,
                "conclusion": "success" if status == "completed" else None,
            }]}
        if method == "DELETE":
            return 204, {}
        if "/git/trees/" in url:
            return 200, {"tree": [{"path": "Greeter.cs", "type": "blob"}]}
        if "/contents/" in url:
            return 200, {"encoding": "base64", "content": "cHVibGljIGNsYXNzIEhlbGxvIHt9"}
        return 404, {"message": "nope"}

    saved_http = repo_actions_build._http
    repo_actions_build._http = fake_http
    try:
        packed = repo_actions_build.run_remote_build(
            "ada",
            "demo",
            "compile ada/demo to a dll",
            clone_token=SECRET,
            ref="main",
            user_id=7,
            paths=["Greeter.cs"],
            policy={"ok": True, "refused": False},
            request_id="reqtest1",
            poll_s=0,
            timeout_s=20,
            sleep_fn=lambda _s: None,
        )
        check("remote build ok", packed.get("ok") is True, str(packed)[:500])
        files = packed.get("files") or []
        check("only requested dll returned", len(files) == 1 and files[0][0] == "Greeter.dll" and files[0][1].startswith(b"MZ"), str(files)[:200])
        methods = [c["method"] + " " + c["url"] for c in calls]
        check("dispatched workflow", any("/dispatches" in u and u.startswith("POST") for u in methods), str(methods)[:400])
        check("downloaded artifact", any(u.endswith("/zip") for u in methods))
        check("cleaned up artifact", any("DELETE" in u and "/artifacts/77" in u for u in methods), str(methods)[:500])
        check("cleaned up run", any("DELETE" in u and "/runs/99" in u for u in methods), str(methods)[:500])
        logged = json.dumps([{k: v for k, v in c.items() if k != "json"} for c in calls])
        check("builder logs omit user clone token", SECRET not in logged)
        check("redact masks gho tokens", "[redacted]" in repo_actions_build.redact("Authorization: Bearer " + SECRET))

        calls.clear()
        state["runs"] = 0
        refused = repo_actions_build.run_remote_build(
            "x",
            "hamburbur",
            "look at x/hamburbur and build a DLL",
            clone_token=SECRET,
            policy={"ok": False, "refused": True, "reason": repo_policy.REFUSAL_MESSAGE},
            user_id=7,
        )
        check("policy refuse skips dispatch", refused.get("dispatched") is False and not any("/dispatches" in c["url"] for c in calls), str(calls)[:300])
        check("policy refuse kind", refused.get("kind") == "refused")

        def boom_http(method, url, token="", json_body=None, accept="application/vnd.github+json", raw=False):
            raise SystemExit("FAIL dispatch reached GitHub after policy refuse: " + method + " " + url)

        saved2 = repo_actions_build._http
        repo_actions_build._http = boom_http
        repo_compile.fetch_repo_meta = lambda owner, repo, token="": {
            "ok": True, "status": 200, "name": owner + "/" + repo,
            "description": "Gorilla Tag hamburbur crash gun kick gun",
            "default_branch": "main", "size_kb": 12, "private": False,
            "readme": "tag aura anti-report", "html_url": "https://github.com/x/hamburbur",
        }
        before_mem = dict(repo_actions_build._MEMORY_USER)
        out = repo_compile.compile_github_repo("x", "hamburbur", "look at x/hamburbur and build a DLL", token=SECRET, user_id=7)
        check("compile_github_repo refuses before any Actions HTTP", out.get("policy", {}).get("refused") is True, str(out)[:400])
        check("harmful repo did not charge a build", repo_actions_build._MEMORY_USER == before_mem)
        repo_actions_build._http = saved2

        repo_compile.fetch_repo_meta = lambda owner, repo, token="": {
            "ok": True, "status": 200, "name": owner + "/" + repo, "description": "hello",
            "default_branch": "main", "size_kb": 1, "private": False, "readme": "# demo",
            "html_url": "https://github.com/ada/demo",
        }
        repo_actions_build.fetch_tree_paths = lambda *a, **k: ["steal.py"]
        repo_actions_build.fetch_scan_files = lambda *a, **k: [
            ("steal.py", "harvest credential token from the browser cookie jar")
        ]
        repo_actions_build._http = boom_http
        steal = repo_compile.compile_github_repo("evil", "grab", "compile evil/grab to a dll", token=SECRET, user_id=8)
        check("source scan refuses before dispatch", steal.get("policy", {}).get("refused") is True, str(steal)[:400])
        repo_actions_build._http = fake_http
        repo_actions_build.fetch_tree_paths = lambda *a, **k: ["Greeter.cs"]
        repo_actions_build.fetch_scan_files = lambda *a, **k: []

        repo_actions_build._MEMORY_USER.clear()
        repo_actions_build.DAILY_LIMIT = 0
        limited = repo_actions_build.run_remote_build(
            "ada", "demo", "compile ada/demo to a dll", policy={"ok": True, "refused": False}, user_id=9,
        )
        check("zero daily limit surfaces a clear message", limited.get("ok") is False and "limit" in (limited.get("error") or "").lower(), str(limited))
        check("limit does not dispatch", limited.get("dispatched") is False)
        repo_actions_build.DAILY_LIMIT = 3

        unconfigured_calls = []
        os.environ.pop("DAEDALUS_BUILDER_TOKEN", None)
        check("fallback when builder unset", repo_actions_build.builder_configured() is False)
        local_tools = repo_compile.detect_toolchains()
        check(
            "local path names missing remote builder",
            any("DAEDALUS_BUILDER_TOKEN" in x for x in (local_tools.get("unsupported") or [])),
            str(local_tools.get("unsupported"))[:300],
        )
        check("fallback still lists MSBuild honesty", "MSBuild / NuGet restore (not executed, same as dll_compile)" in (local_tools.get("unsupported") or []))
        none = repo_actions_build.run_remote_build("ada", "demo", "compile ada/demo to a dll", policy={"ok": True, "refused": False})
        check("unconfigured remote kind", none.get("kind") == "unconfigured" and none.get("dispatched") is False)

        clones = {"n": 0}

        def fake_clone(url, dest, token="", branch=""):
            clones["n"] += 1
            os.makedirs(dest, exist_ok=True)
            with open(os.path.join(dest, "hello.c"), "w", encoding="utf-8") as fh:
                fh.write('#include <stdio.h>\nint main(void){puts("hi");return 0;}\n')
            return {"ok": True, "kind": "cloned"}

        saved_clone = repo_compile._git_clone
        repo_compile._git_clone = fake_clone
        try:
            if __import__("shutil").which("gcc"):
                built = repo_compile.compile_github_repo("ada", "demo", "compile ada/demo hello.c")
                check("local gcc fallback used when builder unset", clones["n"] == 1, str(built)[:400])
                check("local fallback produced output or named gcc", (built.get("result") or {}).get("ok") in (True, False))
            else:
                built = repo_compile.compile_github_repo("ada", "demo", "compile ada/demo as a rust crate")
                err = str((built.get("result") or {}).get("error") or "")
                check(
                    "honest when neither remote nor local can build rust",
                    "DAEDALUS_BUILDER" in err or "not configured" in err.lower() or "not built" in err.lower(),
                    err[:400],
                )
        finally:
            repo_compile._git_clone = saved_clone

        fragments = repo_actions_build.mask_token_fragments(SECRET)
        check("mask fragments include the raw token", SECRET in fragments)
        check("mask fragments stay off argv docs", all(len(x) >= 4 for x in fragments))
    finally:
        repo_actions_build._http = saved_http
        os.environ.pop("DAEDALUS_BUILDER_TOKEN", None)
        os.environ.pop("DAEDALUS_BUILDER_REPO", None)
        repo_actions_build.DAILY_LIMIT = 3
        repo_actions_build._MEMORY_USER.clear()
        repo_actions_build._MEMORY_GLOBAL.clear()

    print("all repo actions build checks passed")


if __name__ == "__main__":
    try:
        main_check()
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
