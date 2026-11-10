"""Isolated managed C# class-library compile.

Trusted allowlisted Roslyn `csc` invocation on extracted `.cs` only. Uploaded
`.csproj` / MSBuild / NuGet / analyzers / generators are never executed.
Native C/C++ cross-compilation is not supported.

Requires a .NET SDK (dotnet host + Roslyn csc.dll + reference packs) via
DAEDALUS_DOTNET_ROOT or DOTNET_ROOT. Missing tooling is an honest failure,
not a fake .dll.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import dll_inspect
import run5

COMPILE_TIMEOUT_S = max(5, int(os.getenv("DAEDALUS_COMPILE_TIMEOUT_S", "25") or "25"))
COMPILE_MEMORY_MB = max(256, int(os.getenv("DAEDALUS_COMPILE_MEMORY_MB", "2048") or "2048"))
COMPILE_NPROC = max(32, int(os.getenv("DAEDALUS_COMPILE_NPROC", "64") or "64"))
COMPILE_NOFILE = 256
COMPILE_GC_HEAP_BYTES = 512 * 1024 * 1024
COMPILE_MAX_SOURCES = 16
COMPILE_MAX_SOURCE_BYTES = 400_000
COMPILE_MAX_TOTAL_SOURCE_BYTES = 1_200_000
COMPILE_MAX_OUTPUT_BYTES = 2 * 1024 * 1024
COMPILE_MAX_USER_REFS = 8
COMPILE_MAX_REF_BYTES = dll_inspect.DLL_INSPECT_MAX_BYTES
DEFAULT_TFM = "netstandard2.1"
DEFAULT_OUTPUT_NAME = "Library.dll"
DLL_DOWNLOAD_MIME = "application/vnd.microsoft.portable-executable"

_COMPILE_ASK = re.compile(
    r"(?:"
    r"\b(?:compile|build|export|produce|make|create|generate)\b.{0,80}\b(?:dll|class[\s-]*librar(?:y|ies)|assembl(?:y|ies)|bepinex|unity\s+(?:plugin|mod|dll))\b"
    r"|"
    r"\b(?:dll|class[\s-]*librar(?:y|ies)|assembl(?:y|ies))\b.{0,48}\b(?:compile|build|export|download)\b"
    r"|"
    r"\b(?:export|download)\s+(?:as\s+|to\s+)?(?:a\s+)?dll\b"
    r"|"
    r"\bcompile\s+(?:this|these|it|them)\s+to\s+(?:a\s+)?dll\b"
    r")",
    re.I | re.S,
)
_INSPECT_ONLY = re.compile(
    r"\b(?:re-?read|inspect|decompile|disassemble|what(?:'s| is) in)\b.{0,40}\bdll\b"
    r"|\bdll\b.{0,40}\b(?:inspect|decompile|disassemble)\b",
    re.I | re.S,
)
_NATIVE_ASK = re.compile(
    r"(?:c\+\+|cpp|native\s+c(?:\+\+)?|win32|unmanaged).{0,80}\bdll\b"
    r"|\bdll\b.{0,80}(?:c\+\+|native|unmanaged)",
    re.I | re.S,
)
_HASH_R = re.compile(r'^\s*#r\s+', re.I | re.M)
_BANNED_EXT = {
    ".csproj", ".fsproj", ".vbproj", ".sln", ".proj", ".targets", ".props",
    ".nuspec", ".build", ".shfbproj",
}
_BANNED_BASE = {
    "nuget.config", "packages.config", "directory.build.props",
    "directory.build.targets", "directory.packages.props", "global.json",
    "packages.lock.json",
}
_ALLOW_REF_NAMES = {
    "netstandard.dll",
    "mscorlib.dll",
    "system.dll",
    "system.runtime.dll",
    "system.runtime.extensions.dll",
    "system.runtime.interopservices.dll",
    "system.collections.dll",
    "system.collections.concurrent.dll",
    "system.linq.dll",
    "system.linq.expressions.dll",
    "system.console.dll",
    "system.threading.dll",
    "system.threading.tasks.dll",
    "system.text.regularexpressions.dll",
    "system.memory.dll",
    "system.buffers.dll",
    "system.numerics.dll",
    "system.io.dll",
    "system.io.filesystem.dll",
    "system.net.http.dll",
    "system.xml.dll",
    "system.core.dll",
    "system.objectmodel.dll",
    "system.appcontext.dll",
    "system.globalization.dll",
    "system.reflection.dll",
    "system.reflection.extensions.dll",
    "microsoft.csharp.dll",
    "system.valuetuple.dll",
    "system.drawing.primitives.dll",
    "system.runtime.compilerservices.unsafe.dll",
}

_UNSHARE_CACHE: Optional[Tuple[List[str], List[str]]] = None
_UNSHARE_LOCK = threading.Lock()

_WRAP_PY = r'''
import json, os, resource, sys

here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "job.json"), "r", encoding="utf-8") as fh:
    cfg = json.load(fh)
argv = cfg.get("argv") or []
if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
    sys.stderr.write("invalid compile argv\n")
    sys.exit(2)
joined = " ".join(argv).lower()
if "/analyzer:" in joined or "/generator:" in joined or "/addmodule:" in joined:
    sys.stderr.write("refusing analyzer/generator argv\n")
    sys.exit(3)
cpu = max(1, int(cfg.get("cpu") or 25))
fsize = max(65536, int(cfg.get("fsize") or 8388608))
nproc = int(cfg.get("nproc") or 0)
nofile = max(64, int(cfg.get("nofile") or 256))
data = max(64 * 1024 * 1024, int(cfg.get("data") or 2147483648))
resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 2))
resource.setrlimit(resource.RLIMIT_FSIZE, (fsize, fsize))
try:
    resource.setrlimit(resource.RLIMIT_NOFILE, (nofile, nofile))
except Exception:
    pass
try:
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except Exception:
    pass
try:
    resource.setrlimit(resource.RLIMIT_DATA, (data, data))
except Exception:
    pass
# RLIMIT_AS is not set: CoreCLR reserves a huge virtual address space and dies
# with HRESULT 0x80070008 / exit 137 under AS caps that still allow the process
# to run. Heap is bounded via DOTNET_GCHeapHardLimit plus RLIMIT_DATA.
# RLIMIT_NPROC is only applied inside a user namespace (nproc>0). On the host
# UID it counts every thread of the web process and kills CoreCLR without
# isolating the job.
if nproc > 0:
    try:
        resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))
    except Exception:
        pass
os.execv(argv[0], argv)
'''


def wants_dll_build(text: str) -> bool:
    t = text or ""
    if not _COMPILE_ASK.search(t):
        return False
    if _INSPECT_ONLY.search(t) and not re.search(r"\b(?:compile|build|export)\b", t, re.I):
        return False
    return True


def wants_native_dll(text: str) -> bool:
    return bool(_NATIVE_ASK.search(text or ""))


def _dotnet_roots() -> List[str]:
    out: List[str] = []
    for key in ("DAEDALUS_DOTNET_ROOT", "DOTNET_ROOT"):
        raw = (os.getenv(key) or "").strip()
        if raw:
            out.append(raw)
    which = shutil.which("dotnet")
    if which:
        out.append(os.path.dirname(os.path.abspath(which)))
    home = os.path.expanduser("~/.dotnet")
    if home:
        out.append(home)
    seen = set()
    uniq = []
    for p in out:
        ap = os.path.abspath(p)
        if ap not in seen and os.path.isdir(ap):
            seen.add(ap)
            uniq.append(ap)
    return uniq


def _find_csc(root: str) -> Optional[str]:
    sdk = os.path.join(root, "sdk")
    if not os.path.isdir(sdk):
        return None
    versions = sorted((d for d in os.listdir(sdk) if os.path.isdir(os.path.join(sdk, d))), reverse=True)
    for ver in versions:
        csc = os.path.join(sdk, ver, "Roslyn", "bincore", "csc.dll")
        if os.path.isfile(csc):
            return csc
    return None


def _ref_pack_dir(root: str, tfm: str) -> Optional[str]:
    packs = os.path.join(root, "packs")
    if tfm.startswith("netstandard"):
        base = os.path.join(packs, "NETStandard.Library.Ref")
        leaf = tfm
    else:
        base = os.path.join(packs, "Microsoft.NETCore.App.Ref")
        leaf = tfm
    if not os.path.isdir(base):
        return None
    versions = sorted((d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d))), reverse=True)
    for ver in versions:
        ref = os.path.join(base, ver, "ref", leaf)
        if os.path.isdir(ref):
            return ref
    return None


def detect_compiler() -> Dict[str, Any]:
    """Probe for a trusted SDK. Never treats a missing compiler as success."""
    info: Dict[str, Any] = {
        "ok": False,
        "kind": "tool-absent",
        "dotnet": "",
        "csc": "",
        "root": "",
        "tfm": DEFAULT_TFM,
        "ref_dir": "",
        "isolation": [],
        "text": "",
    }
    for root in _dotnet_roots():
        host = os.path.join(root, "dotnet")
        if not os.path.isfile(host) or not os.access(host, os.X_OK):
            continue
        csc = _find_csc(root)
        if not csc:
            continue
        ref_dir = _ref_pack_dir(root, DEFAULT_TFM) or _ref_pack_dir(root, "net8.0")
        tfm = DEFAULT_TFM if _ref_pack_dir(root, DEFAULT_TFM) else ("net8.0" if _ref_pack_dir(root, "net8.0") else "")
        if not ref_dir or not tfm:
            continue
        info.update({
            "ok": True,
            "kind": "ready",
            "dotnet": host,
            "csc": csc,
            "root": root,
            "tfm": tfm,
            "ref_dir": ref_dir,
            "isolation": ["allowlisted-csc", "stripped-env", "rlimits", "tempdir"],
        })
        _prefix, tags = _unshare_prefix()
        for tag in tags:
            if tag not in info["isolation"]:
                info["isolation"].append(tag)
        if "unshare-user" in tags:
            info["isolation"].append("nproc-in-userns")
        info["isolation"].extend(["rlimit-cpu", "rlimit-fsize", "rlimit-data", "gc-heap-limit"])
        info["text"] = (
            f"Managed C# class-library compile is available (tfm={tfm}, "
            f"isolation={'+'.join(info['isolation'])}). Native C/C++ is not."
        )
        return info
    info["text"] = (
        "Managed C# class-library compile requires a Microsoft .NET SDK 8+ on the server "
        "(dotnet host, Roslyn csc.dll, and NETStandard.Library.Ref or Microsoft.NETCore.App.Ref). "
        "Set DAEDALUS_DOTNET_ROOT or DOTNET_ROOT to that SDK. This is not a successful DLL export. "
        "Native C/C++ cross-compilation is not supported. Uploaded MSBuild/NuGet projects are not built."
    )
    return info


def _unshare_prefix() -> Tuple[List[str], List[str]]:
    """Return (argv prefix, isolation tags). Empty prefix if unshare cannot isolate."""
    global _UNSHARE_CACHE
    with _UNSHARE_LOCK:
        if _UNSHARE_CACHE is not None:
            return _UNSHARE_CACHE
        exe = shutil.which("unshare")
        if not exe:
            _UNSHARE_CACHE = ([], [])
            return _UNSHARE_CACHE
        candidates = [
            ([exe, "--net", "--map-root-user", "--pid", "--fork", "--"], ["unshare-net", "unshare-pid", "unshare-user"]),
            ([exe, "--net", "--map-root-user", "--"], ["unshare-net", "unshare-user"]),
        ]
        for flags, tags in candidates:
            try:
                proc = subprocess.run(flags + ["/bin/true"], capture_output=True, timeout=3)
                if proc.returncode == 0:
                    _UNSHARE_CACHE = (flags, tags)
                    return _UNSHARE_CACHE
            except Exception:
                continue
        _UNSHARE_CACHE = ([], [])
        return _UNSHARE_CACHE


def _job_env(job: str, root: str) -> Dict[str, str]:
    return {
        "HOME": job,
        "DOTNET_ROOT": root,
        "DOTNET_CLI_HOME": job,
        "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
        "DOTNET_NOLOGO": "1",
        "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        "DOTNET_MULTILEVEL_LOOKUP": "0",
        "NUGET_PACKAGES": os.path.join(job, ".nuget-blocked"),
        "NUGET_HTTP_CACHE_PATH": os.path.join(job, ".nuget-http-blocked"),
        "DOTNET_EnableDiagnostics": "0",
        "COMPlus_EnableDiagnostics": "0",
        "DOTNET_GCHeapHardLimit": str(COMPILE_GC_HEAP_BYTES),
        "COMPlus_GCHeapHardLimit": str(COMPILE_GC_HEAP_BYTES),
        "PATH": root + os.pathsep + "/usr/bin" + os.pathsep + "/bin",
        "LC_ALL": "C",
        "TMPDIR": job,
        "TEMP": job,
        "TMP": job,
    }


def _safe_cs_name(name: str, idx: int) -> str:
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[^A-Za-z0-9_.-]", "_", base)[:80]
    if not base.lower().endswith(".cs"):
        base = f"file{idx}.cs"
    if not base or base.startswith("."):
        base = f"file{idx}.cs"
    return base


def _safe_dll_name(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[^A-Za-z0-9_.-]", "_", base)[:80]
    if not base.lower().endswith(".dll"):
        stem = os.path.splitext(base)[0] or "Library"
        base = stem + ".dll"
    if not base or base.lower() in {"dll", ".dll"}:
        base = DEFAULT_OUTPUT_NAME
    return base


def _requested_dll_name(text: str) -> str:
    names = re.findall(r"\b([A-Za-z0-9_.-]+\.dll)\b", text or "", re.I)
    for n in names:
        low = n.lower()
        if low in {"the.dll", "a.dll", "this.dll"}:
            continue
        return _safe_dll_name(n)
    return DEFAULT_OUTPUT_NAME


def _is_banned_project(path: str) -> bool:
    base = os.path.basename((path or "").replace("\\", "/")).lower()
    ext = os.path.splitext(base)[1]
    return ext in _BANNED_EXT or base in _BANNED_BASE


def collect_csharp_sources(user_id: int, conv_id: int, user_text: str, reply_text: str = "") -> Tuple[List[Tuple[str, str]], List[str]]:
    """Return (sources, notes). Prefers stored/uploaded .cs over model fences."""
    notes: List[str] = []
    sources: List[Tuple[str, str]] = []
    seen = set()
    key = (int(user_id or 0), int(conv_id or 0))
    files: Dict[str, Any] = {}
    with run5._CONV_PROJECTS_LOCK:
        run5._expire_conv_projects()
        store = run5._CONV_PROJECTS.get(key) or {}
        files = dict(store.get("files") or {})
    banned_seen = []
    for path, row in files.items():
        if _is_banned_project(path):
            banned_seen.append(path)
            continue
        if not str(path).lower().endswith(".cs"):
            continue
        text = (row.get("text") if isinstance(row, dict) else "") or ""
        if not text.strip():
            continue
        low = path.lower()
        if low in seen:
            continue
        seen.add(low)
        sources.append((path, text))
    if banned_seen:
        notes.append(
            "Ignored uploaded MSBuild/NuGet files (not executed): "
            + ", ".join(f"`{p}`" for p in banned_seen[:12])
            + ". Only extracted `.cs` sources are compiled with an allowlisted compiler."
        )
    extra_blobs = [user_text or "", reply_text or ""] if not sources else [user_text or ""]
    if not sources:
        for name, body in run5.extract_named_code_files(reply_text or "", user_text or ""):
            if not str(name).lower().endswith(".cs"):
                continue
            low = name.lower()
            if low in seen or _is_banned_project(name):
                continue
            seen.add(low)
            sources.append((name, body))
    for blob in extra_blobs:
        for header, body in re.findall(r"```([^\n`]*)\n([\s\S]*?)```", blob or ""):
            name = run5.parse_fence_filename(header, body)
            lang = (header or "").strip().split()[0].lower() if (header or "").strip() else ""
            if not name and lang in {"csharp", "cs", "c#"}:
                name = f"Snippet{len(sources) + 1}.cs"
            if not name or not name.lower().endswith(".cs"):
                continue
            low = name.lower()
            if low in seen:
                continue
            seen.add(low)
            sources.append((name, body))
    trimmed: List[Tuple[str, str]] = []
    total = 0
    for path, text in sources[:COMPILE_MAX_SOURCES]:
        data = (text or "").replace("\r\n", "\n")
        if _HASH_R.search(data):
            notes.append(f"`{path}` contains a `#r` directive; those script references are not executed and the file was skipped.")
            continue
        encoded = data.encode("utf-8")
        if len(encoded) > COMPILE_MAX_SOURCE_BYTES:
            notes.append(f"`{path}` exceeds the {COMPILE_MAX_SOURCE_BYTES} byte compile source cap and was skipped.")
            continue
        if total + len(encoded) > COMPILE_MAX_TOTAL_SOURCE_BYTES:
            notes.append("Further C# sources were skipped at the compile input cap.")
            break
        total += len(encoded)
        trimmed.append((path, data))
    return trimmed, notes


def collect_user_refs(user_id: int, conv_id: int) -> Tuple[List[Tuple[str, bytes]], List[str]]:
    notes: List[str] = []
    refs: List[Tuple[str, bytes]] = []
    key = (int(user_id or 0), int(conv_id or 0))
    binaries: Dict[str, Any] = {}
    with run5._CONV_PROJECTS_LOCK:
        run5._expire_conv_projects()
        store = run5._CONV_PROJECTS.get(key) or {}
        binaries = dict(store.get("binaries") or {})
    for path, row in binaries.items():
        blob = row.get("bytes") if isinstance(row, dict) else None
        if not blob or not dll_inspect.dll_filename(path):
            continue
        if len(blob) > COMPILE_MAX_REF_BYTES:
            notes.append(f"`{path}` is over the {COMPILE_MAX_REF_BYTES} byte reference cap and was not passed to the compiler.")
            continue
        if not dll_inspect.looks_like_pe(blob):
            notes.append(f"`{path}` is not a PE image and was not used as a reference.")
            continue
        refs.append((os.path.basename(path), blob))
        if len(refs) >= COMPILE_MAX_USER_REFS:
            notes.append(f"Only the first {COMPILE_MAX_USER_REFS} uploaded PE references are used.")
            break
    return refs, notes


def _copy_framework_refs(ref_dir: str, dest: str) -> List[str]:
    copied = []
    try:
        names = os.listdir(ref_dir)
    except OSError:
        return copied
    for name in names:
        if not name.lower().endswith(".dll"):
            continue
        if name.lower() not in _ALLOW_REF_NAMES:
            continue
        src = os.path.join(ref_dir, name)
        if not os.path.isfile(src):
            continue
        shutil.copy2(src, os.path.join(dest, name))
        copied.append(os.path.join(dest, name))
    return copied


def compile_csharp_library(
    sources: Sequence[Tuple[str, str]],
    user_refs: Optional[Sequence[Tuple[str, bytes]]] = None,
    output_name: str = DEFAULT_OUTPUT_NAME,
    timeout_s: Optional[int] = None,
) -> Dict[str, Any]:
    """Compile allowlisted C# into a managed class-library DLL. Never runs the output."""
    timeout = int(timeout_s if timeout_s is not None else COMPILE_TIMEOUT_S)
    out_name = _safe_dll_name(output_name)
    tools = detect_compiler()
    if not tools.get("ok"):
        return {
            "ok": False,
            "kind": "tool-absent",
            "error": tools.get("text") or "C# compiler is not available.",
            "log": tools.get("text") or "",
            "dll": None,
            "tfm": "",
            "isolation": [],
            "name": out_name,
        }
    if not sources:
        return {
            "ok": False,
            "kind": "no-source",
            "error": "No C# (.cs) sources were available to compile. Uploaded project files are not built.",
            "log": "",
            "dll": None,
            "tfm": tools.get("tfm") or "",
            "isolation": tools.get("isolation") or [],
            "name": out_name,
        }
    job = tempfile.mkdtemp(prefix="daed-csc-")
    isolation = list(tools.get("isolation") or [])
    try:
        src_dir = os.path.join(job, "src")
        ref_dir = os.path.join(job, "refs")
        out_dir = os.path.join(job, "out")
        os.makedirs(src_dir)
        os.makedirs(ref_dir)
        os.makedirs(out_dir)
        src_paths = []
        used_names = set()
        for i, (name, text) in enumerate(sources):
            safe = _safe_cs_name(name, i + 1)
            if safe.lower() in used_names:
                safe = f"{i}_{safe}"
            used_names.add(safe.lower())
            path = os.path.join(src_dir, safe)
            with open(path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text or "")
            src_paths.append(path)
        fw_refs = _copy_framework_refs(str(tools["ref_dir"]), ref_dir)
        if not fw_refs:
            return {
                "ok": False,
                "kind": "tool-absent",
                "error": f"No allowlisted {tools.get('tfm')} reference assemblies were found in the SDK pack.",
                "log": "",
                "dll": None,
                "tfm": tools.get("tfm") or "",
                "isolation": isolation,
                "name": out_name,
            }
        extra_ref_names = []
        for raw_name, blob in (user_refs or []):
            safe = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(raw_name or "ref.dll"))[:80]
            if not safe.lower().endswith(".dll"):
                safe += ".dll"
            dest = os.path.join(ref_dir, "user_" + safe)
            with open(dest, "wb") as fh:
                fh.write(blob)
            extra_ref_names.append(safe)
            fw_refs.append(dest)
        out_path = os.path.join(out_dir, out_name)
        argv = [
            str(tools["dotnet"]),
            "exec",
            str(tools["csc"]),
            "/nologo",
            "/noconfig",
            "/nostdlib",
            "/t:library",
            "/deterministic",
            "/optimize-",
            "/unsafe-",
            "/langversion:latest",
            "/out:" + out_path,
        ]
        for ref in fw_refs:
            argv.append("/r:" + ref)
        argv.extend(src_paths)
        if "/analyzer:" in " ".join(argv).lower() or "/generator:" in " ".join(argv).lower():
            return {
                "ok": False,
                "kind": "rejected",
                "error": "Internal compiler argv included an analyzer/generator flag and was aborted.",
                "log": "",
                "dll": None,
                "tfm": tools.get("tfm") or "",
                "isolation": isolation,
                "name": out_name,
            }
        env = _job_env(job, str(tools["root"]))
        prefix, ns_tags = _unshare_prefix()
        for tag in ns_tags:
            if tag not in isolation:
                isolation.append(tag)
        nproc_in_ns = COMPILE_NPROC if "unshare-user" in ns_tags else 0
        if nproc_in_ns and "nproc-in-userns" not in isolation:
            isolation.append("nproc-in-userns")
        wrap_path = os.path.join(job, "wrap.py")
        job_cfg = {
            "argv": argv,
            "cpu": max(1, timeout),
            "fsize": COMPILE_MAX_OUTPUT_BYTES + 6 * 1024 * 1024,
            "nproc": nproc_in_ns,
            "nofile": COMPILE_NOFILE,
            "data": max(256, COMPILE_MEMORY_MB) * 1024 * 1024,
        }
        with open(os.path.join(job, "job.json"), "w", encoding="utf-8") as fh:
            json.dump(job_cfg, fh)
        with open(wrap_path, "w", encoding="utf-8") as fh:
            fh.write(_WRAP_PY)
        os.chmod(wrap_path, 0o700)
        cmd = prefix + [sys.executable, "-I", "-S", wrap_path]
        try:
            proc = subprocess.run(
                cmd,
                cwd=job,
                env=env,
                capture_output=True,
                timeout=timeout + 2,
            )
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "kind": "timeout",
                "error": f"Compile timed out after {timeout}s. No DLL was produced.",
                "log": f"Timed out after {timeout}s.",
                "dll": None,
                "tfm": tools.get("tfm") or "",
                "isolation": isolation,
                "name": out_name,
            }
        except Exception as exc:
            return {
                "ok": False,
                "kind": "error",
                "error": f"Compile failed to start ({type(exc).__name__}). No DLL was produced.",
                "log": type(exc).__name__,
                "dll": None,
                "tfm": tools.get("tfm") or "",
                "isolation": isolation,
                "name": out_name,
            }
        log = ((proc.stdout or b"") + (proc.stderr or b"")).decode("utf-8", "replace")[-8000:]
        if proc.returncode != 0:
            kind = "error"
            low = log.lower()
            if "are you missing an assembly reference" in low or "type or namespace" in low:
                kind = "missing-reference"
            elif "error cs" in low:
                kind = "syntax"
            return {
                "ok": False,
                "kind": kind,
                "error": "C# compile failed. No DLL artifact was published.",
                "log": log or f"compiler exit {proc.returncode}",
                "dll": None,
                "tfm": tools.get("tfm") or "",
                "isolation": isolation,
                "name": out_name,
                "returncode": proc.returncode,
            }
        try:
            with open(out_path, "rb") as fh:
                data = fh.read(COMPILE_MAX_OUTPUT_BYTES + 1)
        except OSError:
            data = b""
        if not data:
            return {
                "ok": False,
                "kind": "error",
                "error": "Compiler exited 0 but wrote no output. No DLL was published.",
                "log": log,
                "dll": None,
                "tfm": tools.get("tfm") or "",
                "isolation": isolation,
                "name": out_name,
            }
        if len(data) > COMPILE_MAX_OUTPUT_BYTES:
            return {
                "ok": False,
                "kind": "error",
                "error": f"Compiler output exceeded {COMPILE_MAX_OUTPUT_BYTES} bytes and was discarded.",
                "log": log,
                "dll": None,
                "tfm": tools.get("tfm") or "",
                "isolation": isolation,
                "name": out_name,
            }
        if not dll_inspect.looks_like_pe(data) or not dll_inspect.is_managed_assembly(data):
            return {
                "ok": False,
                "kind": "error",
                "error": "Compiler output was not a nonempty managed PE assembly. Nothing was published as a DLL.",
                "log": log,
                "dll": None,
                "tfm": tools.get("tfm") or "",
                "isolation": isolation,
                "name": out_name,
            }
        game_note = ""
        extra_l = {n.lower() for n in extra_ref_names}
        if not any("unityengine" in n or "bepinex" in n or "0harmony" in n for n in extra_l):
            game_note = (
                f"Target framework is {tools.get('tfm')} with allowlisted framework references only. "
                "Unity/BepInEx/game APIs were not supplied, were not fabricated, and compatibility with those runtimes is not claimed."
            )
        return {
            "ok": True,
            "kind": "ok",
            "error": "",
            "log": log or "Compile succeeded.",
            "dll": data,
            "tfm": tools.get("tfm") or "",
            "isolation": isolation,
            "name": out_name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "game_note": game_note,
            "user_refs": extra_ref_names,
            "size": len(data),
        }
    finally:
        shutil.rmtree(job, ignore_errors=True)


def format_compile_markdown(result: Dict[str, Any], notes: Optional[Iterable[str]] = None) -> str:
    lines = ["### Managed C# class-library compile"]
    tfm = result.get("tfm") or DEFAULT_TFM
    iso = "+".join(result.get("isolation") or []) or "allowlisted-csc"
    lines.append(f"Target: `{tfm}` class library. Isolation: `{iso}`. The produced assembly is not executed.")
    for note in notes or []:
        if note:
            lines.append(note)
    if result.get("game_note"):
        lines.append(str(result["game_note"]))
    if result.get("ok"):
        lines.append(
            f"Compile succeeded: `{result.get('name') or DEFAULT_OUTPUT_NAME}` "
            f"({int(result.get('size') or 0)} bytes, sha256 `{result.get('sha256') or ''}`). "
            "This is a real managed PE, not a renamed text file."
        )
    else:
        lines.append(f"Compile did not produce a DLL ({result.get('kind') or 'error'}). {result.get('error') or ''}".strip())
        log = (result.get("log") or "").strip()
        if log:
            lines.append("```text")
            lines.append(log[:6000])
            lines.append("```")
    return "\n".join(lines)


def _source_zip(sources: Sequence[Tuple[str, str]], log: str, name: str) -> bytes:
    import zipfile
    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for path, text in sources:
            info = zipfile.ZipInfo("src/" + _safe_cs_name(path, 1))
            info.external_attr = 0o644 << 16
            zf.writestr(info, (text or "").encode("utf-8"))
        info = zipfile.ZipInfo("build.log")
        info.external_attr = 0o644 << 16
        zf.writestr(info, (log or "").encode("utf-8"))
        info = zipfile.ZipInfo("README.txt")
        info.external_attr = 0o644 << 16
        zf.writestr(info, f"Allowlisted managed class-library compile of {name}. The DLL was not executed.\n")
    return buf.getvalue()


def attach_compiled_dll(user_id: int, conv_id: int, user_text: str, reply: str, packed: Optional[List[Tuple[str, str]]] = None) -> str:
    """Compile once when the user asked for a DLL. Attaches sandbox downloads on success."""
    if not wants_dll_build(user_text):
        return reply or ""
    notes: List[str] = []
    if wants_native_dll(user_text):
        msg = format_compile_markdown({
            "ok": False,
            "kind": "unsupported",
            "error": "Native C/C++ DLL cross-compilation is not supported. Only managed C# class libraries (netstandard2.1 / .NET SDK refs) can be built.",
            "log": "",
            "tfm": DEFAULT_TFM,
            "isolation": [],
            "name": DEFAULT_OUTPUT_NAME,
        }, notes)
        return (reply or "").rstrip() + "\n\n" + msg + "\n"
    sources, extra = collect_csharp_sources(user_id, conv_id, user_text, reply)
    notes.extend(extra)
    if packed:
        for name, body in packed:
            if str(name).lower().endswith(".cs") and (body or "").strip():
                if not any(n.lower() == name.lower() for n, _ in sources):
                    sources.append((name, body))
    refs, ref_notes = collect_user_refs(user_id, conv_id)
    notes.extend(ref_notes)
    out_name = _requested_dll_name(user_text)
    result = compile_csharp_library(sources, refs, out_name)
    md = format_compile_markdown(result, notes)
    text = (reply or "").rstrip() + "\n\n" + md + "\n"
    files: List[Tuple[str, bytes, str]] = []
    if result.get("ok") and result.get("dll"):
        files.append((result.get("name") or out_name, result["dll"], DLL_DOWNLOAD_MIME))
        zbytes = _source_zip(sources, str(result.get("log") or ""), result.get("name") or out_name)
        files.append(("compile_inputs.zip", zbytes, "application/zip"))
    else:
        log = (result.get("log") or result.get("error") or "").encode("utf-8")
        if log:
            files.append(("compile.log", log, "text/plain; charset=utf-8"))
    if files:
        stored = run5.register_binary_files(user_id, files)
        text = run5.attach_download_links(text, stored)
    return text
