"""Clone a GitHub repo in isolation and compile requested outputs.

Reuses dll_compile sandbox (unshare/rlimits) and run5 download tokens.
Never logs tokens. Never executes cloned code except through allowlisted
compiler argv (csc / javac / gcc / g++) inside the sandbox wrap.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple

import dll_compile
import repo_actions_build
import repo_policy
import run5

CLONE_TIMEOUT_S = max(10, int(os.getenv("DAEDALUS_REPO_CLONE_TIMEOUT_S", "45") or "45"))
BUILD_TIMEOUT_S = max(8, int(os.getenv("DAEDALUS_REPO_BUILD_TIMEOUT_S", "40") or "40"))
REPO_MAX_BYTES = max(1_000_000, int(os.getenv("DAEDALUS_REPO_MAX_BYTES", str(40 * 1024 * 1024)) or str(40 * 1024 * 1024)))
REPO_MAX_FILES = 400
OUTPUT_MAX_BYTES = 4_000_000

# Word-order independent: a compile/build/export verb (or build+artifact) plus a
# GitHub signal (the words github/repo, a github.com URL, or owner/name). A slug
# is NOT required — missing-repo turns ask which repository to compile.
_COMPILE_VERB = re.compile(r"\b(?:compile|build|export|produce)\b", re.I)
_ARTIFACT = re.compile(r"\b(?:dll|exe|jar|\.zip|zip\b|class[\s-]*librar)", re.I)
_REPO_WORD = re.compile(r"\b(?:github|repos?|repositor(?:y|ies))\b|github\.com/", re.I)
_SLUG_STOP = {
    "http", "https", "www", "and", "or", "a", "an", "the", "to", "of", "in", "on",
    "at", "for", "my", "your", "our", "this", "that", "with", "from", "into",
}

_FORMAT = re.compile(r"\.(dll|exe|jar|zip|so|a)\b", re.I)

_WRAP_PY = dll_compile._WRAP_PY

CAPABILITY_NOTE = (
    "The server compiles GitHub repositories in an isolated sandbox on this turn. "
    "It can clone a named owner/name or github.com URL and attempt a build. "
    "When the owner has configured a private GitHub Actions builder, the compile runs on "
    "GitHub-hosted runners (Linux, Windows, or macOS as required by the requested file) and "
    "only the requested output file is returned as a download. "
    "Otherwise the server uses compilers actually installed on this host (Render often has git "
    "and gcc only). Never say you cannot access GitHub, cannot access external websites, cannot look at "
    "the user's repositories, or cannot execute compilation commands. Do not refuse GitHub "
    "or compile access. If no repository was named, ask which owner/name or github.com URL "
    "to compile, or use a connected GitHub repo list when it is supplied. "
    "Report honestly when a toolchain or the remote builder is missing; do not invent a successful binary."
)

_CACHED_TOOLCHAINS: Optional[Dict[str, Any]] = None


def parse_github_repo(text: str) -> Tuple[str, str]:
    owner, repo, _ref = parse_github_target(text)
    return owner, repo


def parse_github_target(text: str) -> Tuple[str, str, str]:
    raw = text or ""
    m = re.search(
        r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)(?:/(?:tree|commit|blob|releases/tag)/([A-Za-z0-9._/\-]+))?",
        raw,
        re.I,
    )
    ref = ""
    if m:
        ref = (m.group(3) or "").split("/", 1)[0]
    if not m:
        m = re.search(r"\b([A-Za-z0-9][A-Za-z0-9_.-]{0,38})/([A-Za-z0-9_.-]+)\b", raw)
        if m and "." in m.group(1):
            m = None
    if not m:
        return "", "", ""
    owner = m.group(1)
    repo = m.group(2).removesuffix(".git")
    if owner.lower() in _SLUG_STOP or repo.lower() in _SLUG_STOP:
        return "", "", ""
    extra = re.search(r"@(main|master|develop|trunk|[A-Za-z0-9._\-]+)", raw)
    if extra and not ref:
        ref = extra.group(1)
    return owner, repo, ref


def wants_repo_compile(text: str) -> bool:
    """True when the user asked to compile/build/export a GitHub repo, even without a slug."""
    t = text or ""
    if not _COMPILE_VERB.search(t):
        return False
    owner, repo = parse_github_repo(t)
    has_github = bool(owner and repo) or bool(_REPO_WORD.search(t))
    if not has_github:
        return False
    # "build the login page in my repo" is a coding task, not a compile.
    # Require compile/export, a github.com URL, or build+artifact (dll/jar/…).
    if re.search(r"github\.com/", t, re.I):
        return True
    if re.search(r"\b(?:compile|export|produce)\b", t, re.I):
        return True
    return bool(_ARTIFACT.search(t))


def requested_format(text: str) -> str:
    found = _FORMAT.findall(text or "")
    if found:
        return found[-1].lower()
    if re.search(r"\bjar\b", text or "", re.I):
        return "jar"
    if re.search(r"\bdll\b", text or "", re.I):
        return "dll"
    if re.search(r"\bexe\b", text or "", re.I):
        return "exe"
    return "zip"


def detect_toolchains() -> Dict[str, Any]:
    """Honest probe of this process. Render may differ; callers must print this dict."""
    def which(name: str) -> str:
        return shutil.which(name) or ""

    csharp = dll_compile.detect_compiler()
    tools = {
        "git": which("git"),
        "javac": which("javac"),
        "jar": which("jar"),
        "gcc": which("gcc"),
        "g++": which("g++"),
        "dotnet": bool(csharp.get("ok")),
        "csharp": csharp,
        "unshare": which("unshare"),
        "zip": which("zip") or which("python3"),
        "python3": which("python3"),
        "rustc": "",  # not claimed: Cargo network restore is not run
        "go": "",
        "node": "",
        "mvn": "",
    }
    available: List[str] = []
    missing: List[str] = []
    if tools["git"]:
        available.append("git clone (depth 1, hooks disabled)")
    else:
        missing.append("git")
    if csharp.get("ok"):
        available.append("managed C# class library via allowlisted csc (no MSBuild/NuGet)")
    else:
        missing.append(".NET SDK / Roslyn csc (needed for .dll from C#)")
    if tools["javac"]:
        available.append("javac standalone .java (no Maven/Gradle)")
    else:
        missing.append("javac")
    if tools["gcc"]:
        available.append("gcc standalone C (Linux ELF, not a Windows .exe)")
    else:
        missing.append("gcc")
    if tools["g++"]:
        available.append("g++ standalone C++ (Linux ELF, not a Windows .exe)")
    else:
        missing.append("g++")
    remote = repo_actions_build.builder_configured()
    tools["remote_builder"] = remote
    if remote:
        available.append(
            "GitHub Actions remote builder (dotnet, cargo, gcc/MinGW, MSVC, javac/Maven/Gradle, go, node, python wheels)"
        )
    else:
        missing.extend([
            "MSBuild / NuGet restore (not executed, same as dll_compile)",
            "Maven/Gradle",
            "npm install / webpack",
            "cargo/go module fetch",
            "Windows cross-compilation to .exe/.dll native",
            "GitHub Actions remote builder (unset DAEDALUS_BUILDER_TOKEN / DAEDALUS_BUILDER_REPO)",
        ])
    tools["available"] = available
    tools["unsupported"] = missing
    tools["note"] = (
        "Toolchain list is from this process. Render production only has what the service image "
        "installs; missing compilers return an honest failure, not a fake binary."
    )
    tools["core_present"] = [name for name, ok in (
        ("git", bool(tools["git"])),
        ("javac", bool(tools["javac"])),
        ("gcc", bool(tools["gcc"])),
        ("dotnet/csc", bool(csharp.get("ok"))),
    ) if ok]
    tools["core_missing"] = [name for name, ok in (
        ("git", bool(tools["git"])),
        ("javac", bool(tools["javac"])),
        ("gcc", bool(tools["gcc"])),
        ("dotnet/csc", bool(csharp.get("ok"))),
    ) if not ok]
    global _CACHED_TOOLCHAINS
    _CACHED_TOOLCHAINS = tools
    return tools


def probe_toolchains_at_startup() -> Dict[str, Any]:
    """Harmless diagnostic probe. Prints installed vs missing compilers; never logs tokens."""
    tools = detect_toolchains()
    present = ",".join(tools.get("core_present") or []) or "none"
    absent = ",".join(tools.get("core_missing") or []) or "none"
    remote = "on" if tools.get("remote_builder") else "off"
    print(f"[repo-compile] core toolchains present={present} missing={absent} remote-builder={remote}", flush=True)
    return tools


def toolchain_status_lines(tools: Optional[Dict[str, Any]] = None) -> List[str]:
    tools = tools or _CACHED_TOOLCHAINS or detect_toolchains()
    present = tools.get("core_present") or []
    absent = tools.get("core_missing") or []
    lines: List[str] = []
    if present:
        lines.append("Installed on this server: " + ", ".join(present) + ".")
    if absent:
        lines.append(
            "Missing on this server: " + ", ".join(absent)
            + ". A compile that needs them will fail honestly rather than invent a binary."
        )
    if tools.get("remote_builder"):
        lines.append(
            "A private GitHub Actions builder is configured; requested binaries that this host cannot "
            "produce are built there and only the requested file is returned."
        )
    else:
        lines.append(
            "No GitHub Actions builder is configured (DAEDALUS_BUILDER_TOKEN / DAEDALUS_BUILDER_REPO). "
            "This host currently compiles with the Python sandbox and gcc when those are installed. "
            "DLL, Java, and Windows .zip/.exe builds are not available until that builder is set."
        )
    return lines


def list_user_repos(token: str) -> List[str]:
    if not token:
        return []
    st, body = _http_json("https://api.github.com/user/repos?per_page=20&sort=updated", token)
    if st != 200 or not isinstance(body, list):
        return []
    names = [str(row.get("full_name")) for row in body if isinstance(row, dict) and row.get("full_name")]
    return names[:20]


def _http_json(url: str, token: str = "", accept: str = "application/vnd.github+json") -> Tuple[int, Any]:
    req = urllib.request.Request(url, headers={
        "Accept": accept,
        "User-Agent": "Daedalus-compile",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read()[:500_000]
            if accept.endswith("raw"):
                return resp.status, raw.decode("utf-8", "replace")
            return resp.status, json.loads(raw.decode("utf-8", "replace") or "null")
    except urllib.error.HTTPError as e:
        body = e.read()[:4000] if e.fp else b""
        try:
            parsed = json.loads(body.decode("utf-8", "replace"))
        except Exception:
            parsed = {"message": e.reason}
        return e.code, parsed
    except Exception as e:
        return 0, {"message": type(e).__name__}


def fetch_repo_meta(owner: str, repo: str, token: str = "") -> Dict[str, Any]:
    st, body = _http_json(f"https://api.github.com/repos/{owner}/{repo}", token)
    meta = body if isinstance(body, dict) else {}
    readme = ""
    rst, rbody = _http_json(
        f"https://api.github.com/repos/{owner}/{repo}/readme",
        token,
        accept="application/vnd.github.raw",
    )
    if rst == 200 and isinstance(rbody, str):
        readme = rbody[:80_000]
    return {
        "ok": st == 200,
        "status": st,
        "name": str(meta.get("full_name") or f"{owner}/{repo}"),
        "description": str(meta.get("description") or ""),
        "default_branch": str(meta.get("default_branch") or "main"),
        "size_kb": int(meta.get("size") or 0),
        "private": bool(meta.get("private")),
        "readme": readme,
        "html_url": str(meta.get("html_url") or f"https://github.com/{owner}/{repo}"),
    }


def _dir_size(path: str) -> int:
    total = 0
    nfiles = 0
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "target", "bin", "obj"}]
        for name in files:
            nfiles += 1
            if nfiles > REPO_MAX_FILES:
                return total + REPO_MAX_BYTES
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
            if total > REPO_MAX_BYTES:
                return total
    return total


def _collect_sources(root: str, exts: Sequence[str]) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    total = 0
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "target"}]
        for name in files:
            low = name.lower()
            if not any(low.endswith(ext) for ext in exts):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root)
            if ".." in rel.split(os.sep):
                continue
            try:
                if os.path.getsize(path) > dll_compile.COMPILE_MAX_SOURCE_BYTES:
                    continue
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            total += len(text)
            if total > dll_compile.COMPILE_MAX_TOTAL_SOURCE_BYTES:
                break
            out.append((rel.replace("\\", "/"), text))
            if len(out) >= dll_compile.COMPILE_MAX_SOURCES:
                break
        if len(out) >= dll_compile.COMPILE_MAX_SOURCES:
            break
    return out


def _scan_files(root: str) -> List[Tuple[str, str]]:
    items: List[Tuple[str, str]] = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git"}]
        for name in files:
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).replace("\\", "/")
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            if size > repo_policy.MAX_SCAN_BYTES:
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext not in repo_policy._SCAN_EXTS and name.lower() not in repo_policy._SCAN_NAMES:
                continue
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    text = fh.read(repo_policy.MAX_SCAN_BYTES)
            except OSError:
                continue
            items.append((rel, text))
            if len(items) >= repo_policy.MAX_SCAN_FILES:
                return items
    return items


def _git_clone(url: str, dest: str, token: str = "", branch: str = "") -> Dict[str, Any]:
    git = shutil.which("git")
    if not git:
        return {"ok": False, "kind": "tool-absent", "error": "git is not installed on this server."}
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": dest,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "/bin/true",
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
    }
    argv = [
        git, "-c", "core.hooksPath=/dev/null", "-c", "advice.detachedHead=false",
        "clone", "--depth", "1", "--single-branch",
    ]
    if branch:
        argv.extend(["--branch", branch])
    argv.extend(["--", url, dest])
    if token:
        # Header via git config env, never argv, never logged.
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = "Authorization: Bearer " + token
    try:
        proc = subprocess.run(
            argv,
            cwd="/tmp",
            env=env,
            capture_output=True,
            timeout=CLONE_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "kind": "timeout", "error": f"Clone timed out after {CLONE_TIMEOUT_S}s."}
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace")
        err = re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]+", "Bearer [redacted]", err)
        err = re.sub(r"(?i)ghp_[A-Za-z0-9]+", "[redacted]", err)
        err = re.sub(r"(?i)gho_[A-Za-z0-9]+", "[redacted]", err)
        return {"ok": False, "kind": "clone-failed", "error": (err or "git clone failed")[:500]}
    return {"ok": True, "kind": "cloned"}


def _run_sandboxed(argv: List[str], cwd: str, timeout: int, fsize: int) -> Dict[str, Any]:
    prefix, ns_tags = dll_compile._unshare_prefix()
    isolation = list(ns_tags) + ["rlimit-cpu", "rlimit-fsize", "rlimit-data", "stripped-env"]
    wrap_path = os.path.join(cwd, "wrap.py")
    job_cfg = {
        "argv": argv,
        "cpu": max(1, timeout),
        "fsize": fsize,
        "nproc": dll_compile.COMPILE_NPROC if "unshare-user" in ns_tags else 0,
        "nofile": 128,
        "data": max(256, dll_compile.COMPILE_MEMORY_MB) * 1024 * 1024,
    }
    with open(os.path.join(cwd, "job.json"), "w", encoding="utf-8") as fh:
        json.dump(job_cfg, fh)
    with open(wrap_path, "w", encoding="utf-8") as fh:
        fh.write(_WRAP_PY)
    os.chmod(wrap_path, 0o700)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": cwd,
        "LC_ALL": "C",
        "TMPDIR": cwd,
        "TEMP": cwd,
        "TMP": cwd,
    }
    cmd = prefix + [sys.executable, "-I", "-S", wrap_path]
    try:
        proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout + 2)
    except subprocess.TimeoutExpired:
        return {"ok": False, "kind": "timeout", "log": f"Timed out after {timeout}s.", "isolation": isolation}
    log = ((proc.stdout or b"") + b"\n" + (proc.stderr or b"")).decode("utf-8", "replace")[:8000]
    return {
        "ok": proc.returncode == 0,
        "kind": "ok" if proc.returncode == 0 else "error",
        "log": log,
        "isolation": isolation,
        "code": proc.returncode,
    }


def _zip_bytes(files: Sequence[Tuple[str, bytes]]) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, data in files:
            info = zipfile.ZipInfo(name.replace("\\", "/"))
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    return buf.getvalue()


def _build_java(root: str, out_name: str) -> Dict[str, Any]:
    javac = shutil.which("javac")
    jar = shutil.which("jar")
    if not javac:
        return {"ok": False, "kind": "tool-absent", "error": "javac is not installed on this server.", "files": []}
    sources = _collect_sources(root, (".java",))
    if not sources:
        return {"ok": False, "kind": "no-source", "error": "No standalone .java sources found.", "files": []}
    job = tempfile.mkdtemp(prefix="daed-jar-")
    try:
        src_dir = os.path.join(job, "src")
        classes = os.path.join(job, "classes")
        os.makedirs(src_dir)
        os.makedirs(classes)
        paths = []
        for rel, text in sources:
            dest = os.path.join(src_dir, os.path.basename(rel))
            with open(dest, "w", encoding="utf-8") as fh:
                fh.write(text)
            paths.append(dest)
        argv = [javac, "-d", classes] + paths
        ran = _run_sandboxed(argv, job, BUILD_TIMEOUT_S, OUTPUT_MAX_BYTES + 2_000_000)
        if not ran.get("ok"):
            return {"ok": False, "kind": ran.get("kind") or "error", "error": "javac failed.", "log": ran.get("log") or "", "files": [], "isolation": ran.get("isolation")}
        jar_path = os.path.join(job, out_name if out_name.endswith(".jar") else "out.jar")
        if jar:
            jran = _run_sandboxed([jar, "cf", jar_path, "-C", classes, "."], job, BUILD_TIMEOUT_S, OUTPUT_MAX_BYTES)
            if jran.get("ok") and os.path.isfile(jar_path):
                with open(jar_path, "rb") as fh:
                    data = fh.read()[:OUTPUT_MAX_BYTES]
                return {"ok": True, "kind": "ok", "files": [(os.path.basename(jar_path), data, "application/java-archive")], "log": ran.get("log") or "", "isolation": ran.get("isolation")}
        packed = []
        for dirpath, _, files in os.walk(classes):
            for name in files:
                p = os.path.join(dirpath, name)
                with open(p, "rb") as fh:
                    packed.append((os.path.relpath(p, classes).replace("\\", "/"), fh.read()))
        z = _zip_bytes(packed)
        return {"ok": True, "kind": "ok", "files": [("classes.zip", z, "application/zip")], "log": ran.get("log") or "", "isolation": ran.get("isolation")}
    finally:
        shutil.rmtree(job, ignore_errors=True)


def _build_c(root: str, cxx: bool, out_name: str) -> Dict[str, Any]:
    cc = shutil.which("g++" if cxx else "gcc")
    if not cc:
        return {"ok": False, "kind": "tool-absent", "error": ("g++" if cxx else "gcc") + " is not installed on this server.", "files": []}
    sources = _collect_sources(root, (".cpp", ".cc", ".cxx") if cxx else (".c",))
    if not sources:
        return {"ok": False, "kind": "no-source", "error": "No standalone C/C++ sources found.", "files": []}
    job = tempfile.mkdtemp(prefix="daed-cc-")
    try:
        srcs = []
        for rel, text in sources:
            dest = os.path.join(job, os.path.basename(rel))
            with open(dest, "w", encoding="utf-8") as fh:
                fh.write(text)
            srcs.append(dest)
        out_path = os.path.join(job, out_name if out_name not in {"", ".", ".."} else "a.out")
        argv = [cc, "-O0", "-o", out_path] + srcs
        ran = _run_sandboxed(argv, job, BUILD_TIMEOUT_S, OUTPUT_MAX_BYTES + 2_000_000)
        if not ran.get("ok") or not os.path.isfile(out_path):
            return {"ok": False, "kind": ran.get("kind") or "error", "error": "C/C++ compile failed.", "log": ran.get("log") or "", "files": [], "isolation": ran.get("isolation")}
        with open(out_path, "rb") as fh:
            data = fh.read()[:OUTPUT_MAX_BYTES]
        mime = "application/octet-stream"
        return {"ok": True, "kind": "ok", "files": [(os.path.basename(out_path), data, mime)], "log": ran.get("log") or "", "isolation": ran.get("isolation"), "linux_elf": True}
    finally:
        shutil.rmtree(job, ignore_errors=True)


def compile_cloned_repo(root: str, want: str, user_text: str) -> Dict[str, Any]:
    tools = detect_toolchains()
    notes = list(tools.get("available") or [])
    java_src = _collect_sources(root, (".java",))
    cs_src = _collect_sources(root, (".cs",))
    c_src = _collect_sources(root, (".c",))
    cpp_src = _collect_sources(root, (".cpp", ".cc", ".cxx"))

    if cs_src and (want == "dll" or (want == "zip" and not java_src)):
        result = dll_compile.compile_csharp_library(cs_src, output_name=dll_compile._requested_dll_name(user_text))
        files: List[Tuple[str, bytes, str]] = []
        if result.get("ok") and result.get("dll"):
            files.append((result.get("name") or "Library.dll", result["dll"], dll_compile.DLL_DOWNLOAD_MIME))
            if want == "zip":
                files = [("build.zip", _zip_bytes([(files[0][0], files[0][1])]), "application/zip")]
        return {
            "ok": bool(result.get("ok") and files),
            "kind": result.get("kind"),
            "error": result.get("error") or "",
            "log": result.get("log") or "",
            "files": files,
            "tools": tools,
            "isolation": result.get("isolation") or [],
            "notes": notes,
        }

    if want == "jar" or (want == "zip" and java_src and not cs_src):
        built = _build_java(root, "out.jar")
        built["tools"] = tools
        built["notes"] = notes
        return built

    if want in {"exe", "so"} or ((c_src or cpp_src) and want == "zip" and not cs_src and not java_src):
        built = _build_c(root, bool(cpp_src), "program")
        if want == "exe":
            built["error"] = (
                (built.get("error") or "")
                + " This host is Linux; a Windows .exe is not produced. "
                + ("A Linux ELF binary is attached instead." if built.get("ok") else "Native Windows cross-compilation is not supported.")
            ).strip()
        built["tools"] = tools
        built["notes"] = notes
        return built

    if java_src:
        return compile_cloned_repo(root, "jar", user_text)
    if cs_src:
        return compile_cloned_repo(root, "dll", user_text)
    if c_src or cpp_src:
        return compile_cloned_repo(root, "zip", user_text)
    return {
        "ok": False,
        "kind": "unsupported",
        "error": (
            "No supported standalone sources (.cs, .java, .c/.cpp) were found. "
            "MSBuild/NuGet, Maven/Gradle, npm, Cargo, and Go modules are not built."
        ),
        "files": [],
        "tools": tools,
        "notes": notes,
    }


def format_repo_markdown(owner: str, repo: str, policy: Dict[str, Any], result: Dict[str, Any], meta: Optional[Dict[str, Any]] = None) -> str:
    if policy.get("refused"):
        return policy.get("reason") or repo_policy.REFUSAL_MESSAGE
    lines = [f"### Compile `{owner}/{repo}`"]
    tools = result.get("tools") or detect_toolchains()
    lines.extend(toolchain_status_lines(tools))
    if tools.get("available"):
        lines.append("Available on this server: " + "; ".join(tools["available"]) + ".")
    if tools.get("unsupported"):
        lines.append("Not run here: " + "; ".join(tools["unsupported"][:6]) + ".")
    if result.get("remote"):
        plan = result.get("plan") or {}
        runner = plan.get("runs_on") or "GitHub Actions"
        lines.append(f"Built on GitHub Actions (`{runner}`). Only the requested output file is attached.")
    if result.get("ok"):
        names = ", ".join(f"`{n}`" for n, _, _ in result.get("files") or [])
        lines.append(f"Build succeeded. Download: {names}." if names else "Build succeeded.")
    else:
        lines.append(f"Build did not produce the requested file ({result.get('kind') or 'error'}). {result.get('error') or ''}".strip())
        log = (result.get("log") or "").strip()
        if log:
            lines.append("```text")
            lines.append(log[:4000])
            lines.append("```")
    iso = result.get("isolation") or []
    if iso:
        lines.append("Isolation: `" + "+".join(iso) + "`.")
    return "\n".join(lines)


def compile_github_repo(
    owner: str,
    repo: str,
    user_text: str,
    token: str = "",
    clone_url: Optional[str] = None,
    precloned: Optional[str] = None,
    user_id: int = 0,
    ref: str = "",
    progress: Optional[Any] = None,
) -> Dict[str, Any]:
    meta = fetch_repo_meta(owner, repo, token)
    policy = repo_policy.evaluate_repo_policy(
        owner=owner,
        repo=repo,
        description=str(meta.get("description") or ""),
        readme=str(meta.get("readme") or ""),
    )
    if policy.get("refused"):
        return {"ok": False, "policy": policy, "result": {"ok": False, "kind": "refused", "files": []}, "meta": meta}

    branch = ref or str(meta.get("default_branch") or "main")
    remote_files: List[Tuple[str, str]] = []
    paths: List[str] = []
    try:
        paths = repo_actions_build.fetch_tree_paths(owner, repo, branch, token=token)
        remote_files = repo_actions_build.fetch_scan_files(owner, repo, branch, token=token)
    except Exception:
        remote_files = []
        paths = []
    if remote_files:
        tree_pre = repo_policy.evaluate_repo_policy(
            owner=owner,
            repo=repo,
            description=str(meta.get("description") or ""),
            readme=str(meta.get("readme") or ""),
            files=remote_files,
        )
        if tree_pre.get("refused"):
            return {"ok": False, "policy": tree_pre, "result": {"ok": False, "kind": "refused", "files": []}, "meta": meta}
        policy = tree_pre

    if meta.get("size_kb") and int(meta["size_kb"]) * 1024 > REPO_MAX_BYTES * 2:
        return {
            "ok": False,
            "policy": {"ok": True, "refused": False},
            "result": {"ok": False, "kind": "too-large", "error": "Repository is larger than the compile size limit.", "files": []},
            "meta": meta,
        }

    if repo_actions_build.builder_configured() and not precloned:
        remote = repo_actions_build.run_remote_build(
            owner=owner,
            repo=repo,
            user_text=user_text,
            clone_token=token,
            ref=branch,
            user_id=user_id,
            paths=paths,
            policy=policy,
            progress=progress,
        )
        remote = dict(remote)
        remote["tools"] = detect_toolchains()
        return {
            "ok": bool(remote.get("ok")),
            "policy": policy,
            "result": remote,
            "meta": meta,
            "token_used": bool(token),
        }

    dest = precloned
    tmp = None
    token_used = bool(token)
    try:
        if not dest:
            tmp = tempfile.mkdtemp(prefix="daed-clone-")
            dest = os.path.join(tmp, "src")
            url = clone_url or f"https://github.com/{owner}/{repo}.git"
            cloned = _git_clone(url, dest, token=token, branch=branch)
            if not cloned.get("ok"):
                cloned = dict(cloned)
                cloned["tools"] = detect_toolchains()
                if not cloned.get("error"):
                    cloned["error"] = "git clone failed."
                cloned["error"] = (
                    str(cloned.get("error") or "")
                    + " GitHub Actions remote builder is not configured, so this host tried a local compile."
                ).strip()
                return {"ok": False, "policy": policy, "result": cloned, "meta": meta, "token_used": token_used}
        size = _dir_size(dest)
        if size > REPO_MAX_BYTES:
            return {
                "ok": False,
                "policy": policy,
                "result": {"ok": False, "kind": "too-large", "error": "Cloned tree exceeds the compile size limit.", "files": []},
                "meta": meta,
            }
        tree_policy = repo_policy.evaluate_repo_policy(
            owner=owner,
            repo=repo,
            description=str(meta.get("description") or ""),
            readme=str(meta.get("readme") or ""),
            files=_scan_files(dest),
        )
        if tree_policy.get("refused"):
            return {"ok": False, "policy": tree_policy, "result": {"ok": False, "kind": "refused", "files": []}, "meta": meta}
        want = requested_format(user_text)
        built = compile_cloned_repo(dest, want, user_text)
        if not built.get("ok") and built.get("kind") in {"unsupported", "tool-absent"}:
            extra = (
                " GitHub Actions remote builder is not configured "
                "(DAEDALUS_BUILDER_TOKEN / DAEDALUS_BUILDER_REPO), and this host cannot produce the requested file."
            )
            built = dict(built)
            built["error"] = (str(built.get("error") or "") + extra).strip()
        return {"ok": bool(built.get("ok")), "policy": tree_policy, "result": built, "meta": meta, "token_used": token_used}
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


def github_token_from_user(user: Any, db: Any) -> str:
    try:
        import asyncio
        import main as app_main
        loop = asyncio.get_event_loop()
        if loop.is_running():
            return ""
        return loop.run_until_complete(app_main.connect_bearer(db, user.id, "github")) or ""
    except Exception:
        return ""


def _ask_which_repo(token: str = "") -> str:
    tools_md = "\n".join(toolchain_status_lines())
    names: List[str] = []
    if token:
        try:
            names = list_user_repos(token)
        except Exception:
            names = []
    if names:
        listed = "\n".join(f"- `{n}`" for n in names)
        return (
            "Which repository should I compile? Your connected GitHub account has:\n"
            + listed
            + "\nReply with `owner/name` or a github.com URL.\n"
            + (tools_md + "\n" if tools_md else "")
        )
    return (
        "Pass a GitHub repository as `owner/name` or a github.com URL.\n"
        + (tools_md + "\n" if tools_md else "")
    )


def attach_compiled_repo(user_id: int, conv_id: int, user_text: str, reply: str, token: str = "") -> str:
    if not wants_repo_compile(user_text):
        return reply or ""
    owner, repo, ref = parse_github_target(user_text)
    if not owner:
        return (reply or "").rstrip() + "\n\n" + _ask_which_repo(token)
    packed = compile_github_repo(owner, repo, user_text, token=token, user_id=user_id, ref=ref)
    md = format_repo_markdown(owner, repo, packed.get("policy") or {}, packed.get("result") or {}, packed.get("meta"))
    text = (reply or "").rstrip() + "\n\n" + md + "\n"
    files = (packed.get("result") or {}).get("files") or []
    if files:
        stored = run5.register_binary_files(user_id, files)
        text = run5.attach_download_links(text, stored)
    return text
