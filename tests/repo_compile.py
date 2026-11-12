"""GitHub repo compile: policy gate, mocked clone, real javac/gcc when present."""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import repo_compile
import repo_policy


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
    owner, repo = repo_compile.parse_github_repo("please build github.com/ada/demo.git as a zip")
    check("parses github url", owner == "ada" and repo == "demo")
    check("requested jar", repo_compile.requested_format("export a .jar") == "jar")
    check("requested dll", repo_compile.requested_format("compile to a dll") == "dll")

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
    repo_compile.fetch_repo_meta = fake_meta
    repo_compile._git_clone = fake_clone
    try:
        refused_meta = dict(fake_meta("x", "hamburbur"))
        refused_meta["description"] = "Gorilla Tag hamburbur crash gun kick gun"
        refused_meta["readme"] = "tag aura anti-report"

        def bad_meta(owner, repo, token=""):
            return refused_meta if repo == "hamburbur" else fake_meta(owner, repo, token)

        repo_compile.fetch_repo_meta = bad_meta
        before = clones["n"]
        packed = repo_compile.compile_github_repo("x", "hamburbur", "compile github.com/x/hamburbur to a dll")
        check("harmful repo refused before clone", packed.get("policy", {}).get("refused") is True, str(packed)[:400])
        check("clone not run on refuse", clones["n"] == before)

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
    check("prompt append exists in source", "Repo compile:" in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read())
    print("all repo compile checks passed")


if __name__ == "__main__":
    main_check()
