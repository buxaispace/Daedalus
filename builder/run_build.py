#!/usr/bin/env python3
"""Clone and build the target repo on a GitHub-hosted runner.

Invoked by builder/compile.yml. Never prints clone tokens. Masks CLONE_TOKEN
via ::add-mask:: before any git use.
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

SRC = Path("src")
OUT = Path("out")
MAX_BYTES = max(50_000, int(os.environ.get("DAEDALUS_OUTPUT_MAX_BYTES", "4000000") or "4000000"))


def mask_env_token() -> None:
    token = os.environ.get("CLONE_TOKEN") or ""
    if len(token) >= 4:
        sys.stdout.write(f"::add-mask::{token}\n")
        sys.stdout.flush()


def run(argv: Sequence[str], cwd: Optional[Path] = None, env: Optional[dict] = None, timeout: int = 540) -> subprocess.CompletedProcess:
    merged = os.environ.copy()
    if env:
        merged.update(env)
    merged.pop("CLONE_TOKEN", None)
    return subprocess.run(list(argv), cwd=str(cwd) if cwd else None, env=merged, timeout=timeout)


def clone() -> int:
    mask_env_token()
    repo = (os.environ.get("TARGET_REPO") or "").strip()
    ref = (os.environ.get("TARGET_REF") or "HEAD").strip() or "HEAD"
    if "/" not in repo or ".." in repo:
        sys.stderr.write("invalid target_repo\n")
        return 2
    url = "https://github.com/" + repo.strip("/") + ".git"
    dest = SRC
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    env = {
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "true",
        "GIT_CONFIG_NOSYSTEM": "1",
        "LC_ALL": "C",
    }
    token = os.environ.get("CLONE_TOKEN") or ""
    if token:
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraHeader"
        env["GIT_CONFIG_VALUE_0"] = "Authorization: Bearer " + token
    argv = [
        "git", "-c", "core.hooksPath=/dev/null", "-c", "advice.detachedHead=false",
        "clone", "--depth", "1", "--single-branch",
    ]
    if ref and ref not in {"HEAD", "head"}:
        argv.extend(["--branch", ref])
    argv.extend(["--", url, str(dest)])
    try:
        proc = run(argv, env=env, timeout=120)
    except subprocess.TimeoutExpired:
        sys.stderr.write("clone timed out\n")
        return 1
    if proc.returncode != 0:
        sys.stderr.write("git clone failed\n")
        return proc.returncode
    return 0


def _collect(root: Path, patterns: Sequence[str]) -> List[Path]:
    found: List[Path] = []
    for pat in patterns:
        found.extend(root.rglob(pat) if "**" in pat or "*" in pat else [root / pat] if (root / pat).exists() else [])
    extra: List[Path] = []
    for pat in patterns:
        extra.extend(Path(p) for p in glob.glob(str(root / pat), recursive=True))
    for item in found + extra:
        if item.is_file() and item not in found:
            found.append(item)
    uniq = []
    seen = set()
    for item in found:
        key = str(item.resolve()) if item.exists() else str(item)
        if key in seen:
            continue
        seen.add(key)
        if item.is_file():
            uniq.append(item)
    return uniq


def _copy_out(files: Iterable[Path], rename: str = "") -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    copied = 0
    for src in files:
        if not src.is_file():
            continue
        size = src.stat().st_size
        if size > MAX_BYTES:
            sys.stderr.write(f"skip oversize {src.name} ({size} bytes)\n")
            continue
        dest_name = rename or src.name
        dest = OUT / dest_name
        shutil.copy2(src, dest)
        copied += 1
        if rename:
            break
    return copied


def _has(root: Path, name: str) -> bool:
    return (root / name).is_file()


def _first_sources(root: Path, exts: Sequence[str]) -> List[Path]:
    out: List[Path] = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "target", "bin", "obj", "out"}]
        for name in files:
            if any(name.lower().endswith(ext) for ext in exts):
                out.append(Path(dirpath) / name)
        if len(out) >= 40:
            break
    return out


def _detect(root: Path, language: str) -> str:
    if language and language != "auto":
        return language
    if _has(root, "Cargo.toml"):
        return "rust"
    if list(root.glob("*.sln")) or list(root.rglob("*.csproj")):
        return "dotnet"
    if _has(root, "go.mod"):
        return "go"
    if _has(root, "pom.xml") or _has(root, "build.gradle") or _has(root, "build.gradle.kts"):
        return "java"
    if _has(root, "package.json"):
        return "node"
    if _has(root, "pyproject.toml") or _has(root, "setup.py"):
        return "python"
    if _first_sources(root, (".cpp", ".cc", ".cxx")):
        return "cpp"
    if _first_sources(root, (".c",)):
        return "c"
    if _first_sources(root, (".cs",)):
        return "dotnet"
    if _first_sources(root, (".java",)):
        return "java"
    return language or "auto"


def build_dotnet(root: Path, output: str) -> int:
    cmd = ["dotnet", "publish", "-c", "Release", "-o", str(root / "_pub")]
    if output == "exe" and os.environ.get("RUNS_ON", "").startswith("ubuntu"):
        cmd.extend(["-r", "win-x64", "--self-contained", "false"])
    proc = run(cmd, cwd=root)
    if proc.returncode != 0:
        proc = run(["dotnet", "build", "-c", "Release"], cwd=root)
        if proc.returncode != 0:
            return proc.returncode
    pub = root / "_pub"
    if output == "exe":
        files = list(pub.glob("*.exe")) or list(root.rglob("*.exe"))
        return 0 if _copy_out(files) else 1
    dlls = [p for p in pub.glob("*.dll") if not p.name.lower().endswith("resources.dll")] or [
        p for p in root.rglob("*.dll") if "resources.dll" not in p.name.lower()
    ]
    return 0 if _copy_out(dlls) else 1


def build_rust(root: Path, output: str) -> int:
    proc = run(["cargo", "build", "--release"], cwd=root)
    if proc.returncode != 0:
        return proc.returncode
    rel = root / "target" / "release"
    if output == "exe":
        return 0 if _copy_out(rel.glob("*.exe")) else 1
    if output == "dll":
        files = list(rel.glob("*.dll")) + list(rel.glob("*.so")) + list(rel.glob("*.dylib"))
        return 0 if _copy_out(files) else 1
    bins = [p for p in rel.iterdir() if p.is_file() and os.access(p, os.X_OK) and not p.suffix]
    return 0 if _copy_out(bins or list(rel.glob("*"))) else 1


def build_c(root: Path, output: str, cxx: bool) -> int:
    sources = _first_sources(root, (".cpp", ".cc", ".cxx") if cxx else (".c",))
    if _has(root, "Makefile") or _has(root, "makefile"):
        proc = run(["make"], cwd=root)
        if proc.returncode != 0:
            return proc.returncode
        return 0 if _copy_out(list(root.glob("*.exe")) + [p for p in root.glob("*") if p.is_file() and os.access(p, os.X_OK)]) else 1
    if not sources:
        sys.stderr.write("no C/C++ sources\n")
        return 1
    mingw = shutil.which("x86_64-w64-mingw32-g++" if cxx else "x86_64-w64-mingw32-gcc")
    cl = shutil.which("cl") or shutil.which("cl.exe")
    out_name = "program.exe" if output == "exe" else ("library.dll" if output == "dll" else "program")
    dest = root / out_name
    if output in {"exe", "dll"} and mingw and not cl:
        cc = mingw
        argv = [cc, "-O2", "-o", str(dest)] + [str(s) for s in sources]
        if output == "dll":
            argv.insert(1, "-shared")
    elif cl:
        obj_kind = "/LD" if output == "dll" else ""
        argv = [cl, "/nologo", "/O2", "/Fe:" + str(dest)] + ([obj_kind] if obj_kind else []) + [str(s) for s in sources]
    else:
        cc = shutil.which("g++" if cxx else "gcc") or ("g++" if cxx else "gcc")
        argv = [cc, "-O2", "-o", str(dest)] + [str(s) for s in sources]
        if output == "dll" or output == "so":
            argv[1:1] = ["-shared", "-fPIC"]
            dest = root / ("library.so" if output != "dll" else "library.dll")
            argv[argv.index("-o") + 1] = str(dest)
    proc = run(argv, cwd=root)
    if proc.returncode != 0:
        return proc.returncode
    return 0 if _copy_out([dest] if dest.is_file() else []) else 1


def build_java(root: Path) -> int:
    if _has(root, "pom.xml") and shutil.which("mvn"):
        proc = run(["mvn", "-q", "-DskipTests", "package"], cwd=root)
        if proc.returncode != 0:
            return proc.returncode
        jars = [p for p in (root / "target").glob("*.jar") if "sources" not in p.name and "javadoc" not in p.name]
        return 0 if _copy_out(jars) else 1
    if (_has(root, "build.gradle") or _has(root, "build.gradle.kts")) and (shutil.which("gradle") or (root / "gradlew").exists()):
        gradle = str(root / "gradlew") if (root / "gradlew").exists() else "gradle"
        proc = run([gradle, "-q", "build", "-x", "test"], cwd=root)
        if proc.returncode != 0:
            return proc.returncode
        jars = list((root / "build" / "libs").glob("*.jar"))
        return 0 if _copy_out(jars) else 1
    javac = shutil.which("javac")
    if not javac:
        sys.stderr.write("javac missing\n")
        return 1
    sources = _first_sources(root, (".java",))
    classes = root / "_classes"
    classes.mkdir(exist_ok=True)
    proc = run([javac, "-d", str(classes)] + [str(s) for s in sources], cwd=root)
    if proc.returncode != 0:
        return proc.returncode
    jar = shutil.which("jar")
    jar_path = root / "out.jar"
    if jar:
        proc = run([jar, "cf", str(jar_path), "-C", str(classes), "."], cwd=root)
        if proc.returncode == 0 and jar_path.is_file():
            return 0 if _copy_out([jar_path]) else 1
    return 1


def build_go(root: Path, output: str) -> int:
    env = {}
    dest = root / ("app.exe" if output == "exe" else "app")
    if output == "exe" and os.name != "nt":
        env["GOOS"] = "windows"
        env["GOARCH"] = "amd64"
        dest = root / "app.exe"
    proc = run(["go", "build", "-o", str(dest)], cwd=root, env=env)
    if proc.returncode != 0:
        return proc.returncode
    return 0 if _copy_out([dest]) else 1


def build_node(root: Path) -> int:
    if (root / "package-lock.json").is_file():
        proc = run(["npm", "ci"], cwd=root, timeout=240)
    else:
        proc = run(["npm", "install"], cwd=root, timeout=240)
    if proc.returncode != 0:
        return proc.returncode
    pkg = root / "package.json"
    try:
        text = pkg.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if '"build"' in text:
        run(["npm", "run", "build"], cwd=root, timeout=240)
    proc = run(["npm", "pack", "--pack-destination", str(root / "_pack")], cwd=root)
    packed = list((root / "_pack").glob("*.tgz")) if proc.returncode == 0 else []
    dist = root / "dist"
    if packed:
        return 0 if _copy_out(packed) else 1
    if dist.is_dir():
        shutil.make_archive(str(OUT / "dist"), "zip", dist)
        OUT.mkdir(exist_ok=True)
        return 0 if (OUT / "dist.zip").is_file() or list(OUT.glob("dist.zip")) else 1
    return 1


def build_python(root: Path) -> int:
    proc = run([sys.executable, "-m", "pip", "install", "--upgrade", "build"], cwd=root, timeout=180)
    if proc.returncode != 0:
        return proc.returncode
    proc = run([sys.executable, "-m", "build", "--wheel", "--outdir", str(root / "_dist")], cwd=root, timeout=240)
    if proc.returncode != 0:
        return proc.returncode
    wheels = list((root / "_dist").glob("*.whl"))
    return 0 if _copy_out(wheels) else 1


def build() -> int:
    mask_env_token()
    root = SRC if SRC.is_dir() else Path(".")
    language = _detect(root, (os.environ.get("LANGUAGE") or "auto").strip().lower())
    output = (os.environ.get("OUTPUT") or "zip").strip().lower()
    OUT.mkdir(parents=True, exist_ok=True)
    table = {
        "dotnet": lambda: build_dotnet(root, output),
        "rust": lambda: build_rust(root, output),
        "c": lambda: build_c(root, output, False),
        "cpp": lambda: build_c(root, output, True),
        "msvc": lambda: build_c(root, output, True),
        "java": lambda: build_java(root),
        "go": lambda: build_go(root, output),
        "node": lambda: build_node(root),
        "python": lambda: build_python(root),
    }
    fn = table.get(language)
    if not fn:
        sys.stderr.write(f"unsupported language {language}\n")
        return 2
    code = fn()
    if code != 0:
        return code
    kept = [p for p in OUT.rglob("*") if p.is_file()]
    if not kept:
        sys.stderr.write("no output files\n")
        return 1
    return 0


def main(argv: Sequence[str]) -> int:
    cmd = (argv[1] if len(argv) > 1 else "build").strip().lower()
    if cmd == "clone":
        return clone()
    if cmd == "build":
        return build()
    sys.stderr.write("usage: run_build.py clone|build\n")
    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except subprocess.TimeoutExpired:
        sys.stderr.write("build timed out\n")
        raise SystemExit(1)
