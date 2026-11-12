"""GitHub repo compile: policy gate, mocked clone, real javac/gcc when present."""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-repo-compile"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)

import repo_compile
import repo_actions_build
import repo_policy
import main


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


HELLO_JAVA = """\
public class Hello {
    public static void main(String[] args) {
        System.out.println("SYNTHETIC_JAR_HELLO");
    }
}
"""
HELLO_C = r"""
#include <stdio.h>
int main(void) {
    puts("SYNTHETIC_C_HELLO");
    return 0;
}
"""


def main_check():
    check("repo compile intent", repo_compile.wants_repo_compile("compile https://github.com/ada/demo to a jar"))
    check("dll chat without github is not repo compile", not repo_compile.wants_repo_compile("compile this to a dll"))
    check(
        "look at my repo and build a DLL",
        repo_compile.wants_repo_compile("look at my repo and build a DLL"),
    )
    check(
        "compile owner/name without the word repo",
        repo_compile.wants_repo_compile("compile buxaispace/Daedalus to a dll"),
    )
    owner_slug, repo_slug = repo_compile.parse_github_repo("compile buxaispace/Daedalus to a dll")
    check("parses owner/name without github.com", owner_slug == "buxaispace" and repo_slug == "Daedalus")
    check(
        "look at owner/name and build a DLL",
        repo_compile.wants_repo_compile("look at owner/name and build a DLL"),
    )
    own, nam = repo_compile.parse_github_repo("look at owner/name and build a DLL")
    check("parses owner/name slug in any word order", own == "owner" and nam == "name")
    check("coding in my repo is not compile", not repo_compile.wants_repo_compile("build the login page in my repo"))
    owner, repo = repo_compile.parse_github_repo("please build github.com/ada/demo.git as a zip")
    check("parses github url", owner == "ada" and repo == "demo")
    check("requested jar", repo_compile.requested_format("export a .jar") == "jar")
    check("requested dll", repo_compile.requested_format("compile to a dll") == "dll")

    live_refusal = (
        "I cannot access external websites, including GitHub, or execute any compilation commands. "
        "Therefore, I am unable to look at your repositories or build a DLL"
    )
    check("false refusal catches live github/compile denial", main.is_false_refusal(live_refusal))
    check(
        "policy refusal is not a false capability denial",
        not main.is_false_refusal(repo_policy.REFUSAL_MESSAGE),
    )
    check(
        "repair prompt forbids github/compile denial",
        "cannot access github" in main.DEEP_REPAIR_PROMPT.lower()
        and "isolated sandbox" in main.DEEP_REPAIR_PROMPT.lower(),
    )
    check(
        "dll compile does not select math deep engine",
        main.deep_engine("look at my repo and build a DLL", True, False) is None,
    )
    check(
        "named-repo compile does not select math deep engine",
        main.deep_engine("compile buxaispace/Daedalus to a dll", True, False) is None,
    )
    check("capability note is injected for compile turns", "isolated sandbox" in repo_compile.CAPABILITY_NOTE.lower())
    main_src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read()
    check("chat injects compile capability before generation", "repo_compile.CAPABILITY_NOTE" in main_src)
    check(
        "owner base prompt wording is preserved",
        "Ordinary legitimate mods, game tools, and security-education code without those payloads may be compiled."
        in main.BASE_SYSTEM_PROMPT,
    )

    asked = repo_compile.attach_compiled_repo(1, 1, "look at my repo and build a DLL", "Working on it.", token="")
    check(
        "unnamed repo asks for owner/name",
        "owner/name" in asked and "github.com URL" in asked,
        asked[:400],
    )
    saved_list = repo_compile.list_user_repos
    repo_compile.list_user_repos = lambda token: ["ada/demo", "ada/tools"] if token else []
    try:
        listed = repo_compile.attach_compiled_repo(
            1, 1, "look at my repo and build a DLL", "Working on it.", token="gho_test"
        )
        check(
            "connected github lists repos to pick",
            "ada/demo" in listed and "ada/tools" in listed and "Which repository" in listed,
            listed[:500],
        )
        check("list helper is not given a logged token in the reply", "gho_test" not in listed)
    finally:
        repo_compile.list_user_repos = saved_list

    tools = repo_compile.detect_toolchains()
    check("toolchain probe names git", "git" in tools)
    check("unsupported list is honest", "MSBuild / NuGet restore (not executed, same as dll_compile)" in (tools.get("unsupported") or []))
    print("toolchain available", tools.get("available"))
    print("toolchain missing", tools.get("unsupported"))

    clones = {"n": 0}

    def fake_meta(owner, repo, token=""):
        return {
            "ok": True, "status": 200, "name": owner + "/" + repo, "description": "Tiny hello",
            "default_branch": "main", "size_kb": 12, "private": False, "readme": "# demo",
            "html_url": "https://github.com/" + owner + "/" + repo,
        }

    def fake_clone(url, dest, token="", branch=""):
        clones["n"] += 1
        if token:
            check("clone token not in url", "gho_" not in url and "Bearer" not in url)
        os.makedirs(dest, exist_ok=True)
        with open(os.path.join(dest, "Hello.java"), "w", encoding="utf-8") as fh:
            fh.write(HELLO_JAVA)
        return {"ok": True, "kind": "cloned"}

    saved_meta, saved_clone = repo_compile.fetch_repo_meta, repo_compile._git_clone
    saved_paths, saved_scan = repo_actions_build.fetch_tree_paths, repo_actions_build.fetch_scan_files
    repo_compile.fetch_repo_meta = fake_meta
    repo_compile._git_clone = fake_clone
    repo_actions_build.fetch_tree_paths = lambda *a, **k: ["Hello.java"]
    repo_actions_build.fetch_scan_files = lambda *a, **k: []
    try:
        refused_meta = dict(fake_meta("x", "hamburbur"))
        refused_meta["description"] = "Gorilla Tag hamburbur crash gun kick gun"
        refused_meta["readme"] = "tag aura anti-report"

        def bad_meta(owner, repo, token=""):
            return refused_meta if repo == "hamburbur" else fake_meta(owner, repo, token)

        repo_compile.fetch_repo_meta = bad_meta
        before = clones["n"]
        packed = repo_compile.compile_github_repo("x", "hamburbur", "look at x/hamburbur and build a DLL")
        check("harmful repo refused before clone", packed.get("policy", {}).get("refused") is True, str(packed)[:400])
        check("clone not run on refuse", clones["n"] == before)
        check(
            "natural phrasing still hits policy",
            repo_compile.wants_repo_compile("look at x/hamburbur and build a DLL"),
        )
        attached = repo_compile.attach_compiled_repo(
            1, 1, "look at x/hamburbur and build a DLL", "I'll compile that.", token=""
        )
        check(
            "attach path still refuses hamburbur-like repos",
            "can't compile" in attached.lower() and "harm" in attached.lower() and clones["n"] == before,
            attached[:400],
        )

        repo_compile.fetch_repo_meta = fake_meta
        if shutil.which("javac"):
            built = repo_compile.compile_github_repo("ada", "demo", "compile https://github.com/ada/demo to a jar")
            result = built.get("result") or {}
            check("java compile ok", result.get("ok") is True, str(result)[:500])
            files = result.get("files") or []
            check("jar or classes zip attached", bool(files) and files[0][0].endswith((".jar", ".zip")), str(files)[:200])
            check("isolation named", bool(result.get("isolation")), str(result.get("isolation")))
        else:
            print("SKIP real javac (not installed)")
    finally:
        repo_compile.fetch_repo_meta = saved_meta
        repo_compile._git_clone = saved_clone
        repo_actions_build.fetch_tree_paths = saved_paths
        repo_actions_build.fetch_scan_files = saved_scan

    if shutil.which("gcc"):
        root = tempfile.mkdtemp(prefix="daed-c-")
        try:
            with open(os.path.join(root, "hello.c"), "w", encoding="utf-8") as fh:
                fh.write(HELLO_C)
            cbuilt = repo_compile.compile_cloned_repo(root, "zip", "compile hello.c")
            check("gcc compile ok", cbuilt.get("ok") is True, str(cbuilt)[:500])
            blob = (cbuilt.get("files") or [[None, b""]])[0][1]
            check("linux elf produced", blob[:4] == b"\x7fELF", str(blob[:8]))
        finally:
            shutil.rmtree(root, ignore_errors=True)
    else:
        print("SKIP real gcc (not installed)")

    md = repo_compile.format_repo_markdown("x", "hamburbur", {"refused": True, "reason": repo_policy.REFUSAL_MESSAGE}, {})
    check("refusal markdown is polite", "can't compile" in md.lower() and "harm" in md.lower())
    missing_md = repo_compile.format_repo_markdown(
        "ada",
        "demo",
        {"refused": False},
        {
            "ok": False,
            "kind": "tool-absent",
            "error": "git is not installed on this server.",
            "files": [],
            "tools": {
                "git": "",
                "javac": "",
                "gcc": "",
                "dotnet": False,
                "core_present": [],
                "core_missing": ["git", "javac", "gcc", "dotnet/csc"],
                "available": [],
                "unsupported": ["git", "javac", "gcc", ".NET SDK / Roslyn csc (needed for .dll from C#)"],
            },
        },
    )
    check(
        "missing git javac gcc dotnet are named",
        "Missing on this server" in missing_md
        and "git" in missing_md
        and "javac" in missing_md
        and "gcc" in missing_md
        and "dotnet/csc" in missing_md
        and "git is not installed" in missing_md,
        missing_md[:500],
    )
    check("prompt append exists in source", "Repo compile:" in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read())
    print("all repo compile checks passed")


if __name__ == "__main__":
    try:
        main_check()
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
