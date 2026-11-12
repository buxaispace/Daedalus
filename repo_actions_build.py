"""GitHub Actions remote compile client.

Dispatches a parameterized workflow in the owner's private builder repo,
polls until completion, downloads the artifact, returns only the requested
file, then deletes the artifact (and the run when permitted).

Never logs or echoes clone tokens. Policy must already have passed before
dispatch — this module also refuses to dispatch if policy.refused is set.
"""
from __future__ import annotations

import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

BUILDER_TOKEN_ENV = "DAEDALUS_BUILDER_TOKEN"
BUILDER_REPO_ENV = "DAEDALUS_BUILDER_REPO"
BUILDER_WORKFLOW_ENV = "DAEDALUS_BUILDER_WORKFLOW"
BUILDER_REF_ENV = "DAEDALUS_BUILDER_REF"

WORKFLOW_FILE = "compile.yml"
DEFAULT_JOB_TIMEOUT_S = 10 * 60
POLL_INTERVAL_S = 4.0
OUTPUT_MAX_BYTES = max(100_000, int(os.getenv("DAEDALUS_BUILDER_OUTPUT_MAX_BYTES", str(4_000_000)) or "4000000"))
DAILY_LIMIT = max(0, int(os.getenv("DAEDALUS_BUILDER_DAILY_LIMIT", "3") or "3"))
GLOBAL_DAILY_LIMIT = max(0, int(os.getenv("DAEDALUS_BUILDER_GLOBAL_DAILY_LIMIT", "20") or "20"))
USAGE_TZ = ZoneInfo("America/New_York")
PERIOD_PREFIX = "ghb:"
GLOBAL_PERIOD_PREFIX = "ghb-all:"

LIMIT_USER_MESSAGE = (
    "This account has reached today's remote GitHub Actions build limit "
    "({limit} per day). That cap protects the owner's private Actions minutes. "
    "Try again after midnight America/New_York."
)
LIMIT_GLOBAL_MESSAGE = (
    "Daedalus has reached today's shared GitHub Actions build limit "
    "({limit} per day) that protects private Actions minutes. Try again after "
    "midnight America/New_York."
)

_TOKEN_RE = re.compile(
    r"(?i)(?:bearer\s+)?(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,}"
)

_MEMORY_USER: Dict[str, int] = {}
_MEMORY_GLOBAL: Dict[str, int] = {}

ProgressFn = Callable[[str, int], None]


class NoAuthOnExternalRedirect(urllib.request.HTTPRedirectHandler):
    """Do not send the GitHub Authorization header to Azure artifact storage."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = urllib.request.HTTPRedirectHandler.redirect_request(self, req, fp, code, msg, headers, newurl)
        if new is None:
            return None
        host = urllib.parse.urlparse(newurl).hostname or ""
        if "github.com" not in host.lower():
            for key in list(new.headers):
                if key.lower() == "authorization":
                    del new.headers[key]
        return new


def workflow_yaml_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "builder", "compile.yml")


def validate_workflow_yaml(text: Optional[str] = None) -> List[str]:
    """Return a list of problem strings. Empty means the shipped workflow looks valid."""
    raw = text
    if raw is None:
        try:
            with open(workflow_yaml_path(), "r", encoding="utf-8") as fh:
                raw = fh.read()
        except OSError as e:
            return [f"missing workflow file: {e}"]
    errors: List[str] = []
    if "workflow_dispatch:" not in raw:
        errors.append("missing workflow_dispatch")
    for key in ("request_id", "target_repo", "target_ref", "language", "output", "runs_on", "clone_token", "output_glob"):
        if f"{key}:" not in raw:
            errors.append(f"missing input {key}")
    if "timeout-minutes: 10" not in raw:
        errors.append("job timeout must be 10 minutes")
    if "::add-mask::" not in raw:
        errors.append("clone token is not masked")
    if re.search(r"echo\s+[\"']?\$\{\{\s*inputs\.clone_token", raw):
        errors.append("clone_token is echoed")
    if "daedalus-${{ inputs.request_id }}" not in raw:
        errors.append("run-name must include request_id only (never the token)")
    try:
        import yaml  # type: ignore
        doc = yaml.safe_load(raw)
        # PyYAML 1.1 treats the key `on` as boolean True.
        if not isinstance(doc, dict) or "jobs" not in doc:
            errors.append("YAML missing jobs")
        else:
            jobs = doc.get("jobs") or {}
            compile_job = jobs.get("compile") or {}
            if int(compile_job.get("timeout-minutes") or 0) != 10:
                errors.append("parsed timeout-minutes is not 10")
            on_block = doc.get("on") or doc.get(True) or {}
            dispatch = on_block.get("workflow_dispatch") if isinstance(on_block, dict) else {}
            inputs = (dispatch or {}).get("inputs") or {}
            if "clone_token" not in inputs:
                errors.append("parsed inputs lack clone_token")
    except ImportError:
        pass
    except Exception as e:
        errors.append(f"YAML parse error: {type(e).__name__}")
    return errors


def redact(text: str) -> str:
    return _TOKEN_RE.sub("[redacted]", text or "")


def builder_configured() -> bool:
    token = (os.getenv(BUILDER_TOKEN_ENV) or "").strip()
    repo = (os.getenv(BUILDER_REPO_ENV) or "").strip()
    return bool(token and repo)


def builder_repo_slug() -> Tuple[str, str]:
    raw = (os.getenv(BUILDER_REPO_ENV) or "").strip().rstrip("/")
    raw = re.sub(r"^https?://github\.com/", "", raw, flags=re.I)
    raw = raw.removesuffix(".git")
    if "/" not in raw:
        return "", ""
    owner, name = raw.split("/", 1)
    owner, name = owner.strip(), name.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner or "") or not re.fullmatch(r"[A-Za-z0-9_.-]+", name or ""):
        return "", ""
    return owner, name


def builder_workflow_id() -> str:
    return (os.getenv(BUILDER_WORKFLOW_ENV) or WORKFLOW_FILE).strip() or WORKFLOW_FILE


def builder_ref() -> str:
    return (os.getenv(BUILDER_REF_ENV) or "main").strip() or "main"


def _day_key(now: Optional[datetime] = None) -> str:
    local = (now or datetime.now(timezone.utc)).astimezone(USAGE_TZ)
    return local.date().isoformat()


def _http(
    method: str,
    url: str,
    token: str = "",
    json_body: Optional[dict] = None,
    accept: str = "application/vnd.github+json",
    raw: bool = False,
) -> Tuple[int, Any]:
    data = None
    headers = {
        "Accept": accept,
        "User-Agent": "Daedalus-builder",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if json_body is not None:
        payload = json.dumps(json_body).encode("utf-8")
        data = payload
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=headers)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    opener = urllib.request.build_opener(NoAuthOnExternalRedirect)
    try:
        with opener.open(req, timeout=30) as resp:
            blob = resp.read()
            if raw:
                return resp.status, blob
            if not blob:
                return resp.status, {}
            if accept.endswith("raw"):
                return resp.status, blob.decode("utf-8", "replace")
            try:
                return resp.status, json.loads(blob.decode("utf-8", "replace") or "null")
            except Exception:
                return resp.status, {}
    except urllib.error.HTTPError as e:
        body = e.read() if e.fp else b""
        if raw:
            return e.code, body
        try:
            parsed = json.loads(body.decode("utf-8", "replace") or "null")
        except Exception:
            parsed = {"message": redact(str(e.reason or "error"))}
        if isinstance(parsed, dict) and parsed.get("message"):
            parsed = dict(parsed)
            parsed["message"] = redact(str(parsed.get("message") or ""))
        return e.code, parsed
    except Exception as e:
        return 0, {"message": type(e).__name__}


def mask_token_fragments(token: str) -> List[str]:
    """Values the workflow should pass to ::add-mask::. Never log them."""
    t = (token or "").strip()
    if len(t) < 4:
        return []
    out = [t]
    enc = urllib.parse.quote(t, safe="")
    if enc != t and len(enc) >= 4:
        out.append(enc)
    return out


def detect_language(user_text: str, paths: Optional[Sequence[str]] = None) -> str:
    t = (user_text or "").lower()
    paths = [p.replace("\\", "/").lower() for p in (paths or [])]
    names = {p.rsplit("/", 1)[-1] for p in paths}

    if re.search(r"\b(?:msvc|cl\.exe|visual studio)\b", t):
        return "msvc"
    if re.search(r"\b(?:rust|cargo|crate)\b", t) or "cargo.toml" in names:
        return "rust"
    native_dll = bool(re.search(r"\b(?:native|unmanaged|c\+\+|win32|mingw)\b", t) and re.search(r"\bdll\b", t))
    if (re.search(r"\b(?:c#|csharp|\.net|dotnet|bepinex)\b", t) or re.search(r"\bdll\b", t) or any(
        n.endswith((".csproj", ".sln", ".fsproj")) for n in names
    ) or any(p.endswith(".cs") for p in paths)) and not native_dll:
        return "dotnet"
    if re.search(r"\b(?:java|maven|gradle|jar)\b", t) or any(
        n in names for n in ("pom.xml", "build.gradle", "build.gradle.kts")
    ) or any(p.endswith(".java") for p in paths):
        return "java"
    if re.search(r"\b(?:golang|go\s+mod|\bgo\b)\b", t) or "go.mod" in names:
        return "go"
    if re.search(r"\b(?:node|npm|yarn|pnpm|webpack)\b", t) or "package.json" in names:
        return "node"
    if re.search(r"\b(?:python|wheel|pypi|pyproject)\b", t) or any(
        n in names for n in ("pyproject.toml", "setup.py", "setup.cfg")
    ):
        return "python"
    if re.search(r"c\+\+|\bcpp\b|\bcxx\b", t) or re.search(r"\.(?:cpp|cc|cxx|hpp)\b", t) or any(p.endswith((".cpp", ".cc", ".cxx", ".hpp")) for p in paths):
        return "cpp"
    if re.search(r"\b(?:\bc\b|gcc|mingw)\b", t) or re.search(r"\.c\b", t) or any(p.endswith(".c") for p in paths):
        return "c"
    return "auto"


def detect_output(user_text: str, language: str) -> str:
    t = user_text or ""
    found = re.findall(r"\.(dll|exe|jar|zip|so|a|whl|dylib|tgz|nupkg)\b", t, re.I)
    if found:
        ext = found[-1].lower()
        return "wheel" if ext == "whl" else ext
    if re.search(r"\bjar\b", t, re.I):
        return "jar"
    if re.search(r"\bwheel\b|\bwhl\b", t, re.I):
        return "wheel"
    if re.search(r"\bdll\b", t, re.I):
        return "dll"
    if re.search(r"\bexe\b", t, re.I):
        return "exe"
    if re.search(r"\bdylib\b", t, re.I):
        return "dylib"
    if language == "java":
        return "jar"
    if language == "dotnet":
        return "dll"
    if language == "python":
        return "wheel"
    if language == "node":
        return "zip"
    if language in {"c", "cpp", "rust", "go", "msvc"}:
        if re.search(r"\bwindows\b|\bwin32\b|\bmingw\b", t, re.I):
            return "exe"
        return "bin"
    return "zip"


def choose_runner(user_text: str, language: str, output: str) -> str:
    t = (user_text or "").lower()
    if re.search(r"\b(?:macos|darwin|osx|dylib)\b", t) or output == "dylib":
        return "macos-latest"
    if language == "msvc" or re.search(r"\bmsvc\b", t):
        return "windows-latest"
    # Cross-compile Windows artifacts from Ubuntu when the toolchain supports it.
    # Rust+exe is more reliable on windows-latest (MSVC/cargo) than mingw-gnu.
    if language == "rust" and output == "exe":
        return "windows-latest"
    if language in {"c", "cpp"} and output in {"exe", "dll"} and re.search(r"\bmsvc\b", t):
        return "windows-latest"
    return "ubuntu-latest"


def output_globs(language: str, output: str) -> str:
    mapping = {
        ("dotnet", "dll"): "**/*.dll",
        ("dotnet", "exe"): "**/*.exe",
        ("dotnet", "nupkg"): "**/*.nupkg",
        ("rust", "exe"): "**/*.exe",
        ("rust", "bin"): "target/release/*",
        ("rust", "dll"): "**/*.{dll,so,dylib}",
        ("c", "exe"): "**/*.exe",
        ("c", "dll"): "**/*.{dll,so}",
        ("c", "bin"): "program",
        ("cpp", "exe"): "**/*.exe",
        ("cpp", "dll"): "**/*.{dll,so}",
        ("cpp", "bin"): "program",
        ("msvc", "exe"): "**/*.exe",
        ("msvc", "dll"): "**/*.dll",
        ("java", "jar"): "**/*.jar",
        ("go", "exe"): "**/*.exe",
        ("go", "bin"): "out/app",
        ("node", "zip"): "**/*.{tgz,zip}",
        ("python", "wheel"): "**/*.whl",
    }
    return mapping.get((language, output), "out/**")


def plan_build(user_text: str, paths: Optional[Sequence[str]] = None) -> Dict[str, str]:
    language = detect_language(user_text, paths)
    output = detect_output(user_text, language)
    runner = choose_runner(user_text, language, output)
    return {
        "language": language,
        "output": output,
        "runs_on": runner,
        "output_glob": output_globs(language, output),
    }


def select_output_file(
    names: Sequence[str],
    output: str,
    language: str = "",
    preferred: str = "",
) -> str:
    """Pick a single artifact path from an uploaded zip listing."""
    files = [n.replace("\\", "/") for n in names if n and not str(n).endswith("/")]
    files = [n for n in files if not n.split("/")[-1].startswith(".")]
    if not files:
        return ""
    ext_map = {
        "dll": (".dll",),
        "exe": (".exe",),
        "jar": (".jar",),
        "wheel": (".whl",),
        "so": (".so",),
        "dylib": (".dylib",),
        "zip": (".zip", ".tgz", ".tar.gz"),
        "nupkg": (".nupkg",),
        "a": (".a",),
        "bin": (),
    }
    exts = ext_map.get(output, ())
    scored: List[Tuple[int, str]] = []
    pref = (preferred or "").replace("\\", "/").lower()
    for name in files:
        base = name.rsplit("/", 1)[-1].lower()
        score = 0
        if pref and (pref in name.lower() or base == pref):
            score += 50
        if exts and base.endswith(exts):
            score += 20
        if output == "bin" and "." not in base:
            score += 15
        if language == "dotnet" and base.endswith(".dll") and not base.endswith((".resources.dll", ".xml")):
            score += 5
        if base in {"app", "program", "a.out", "main"}:
            score += 8
        if "/out/" in "/" + name.lower():
            score += 4
        if any(part in name.lower() for part in ("/debug/", "/obj/", "/node_modules/", "/.git/")):
            score -= 10
        scored.append((score, name))
    scored.sort(key=lambda row: (-row[0], len(row[1]), row[1]))
    if output != "zip" and exts:
        matched = [n for s, n in scored if n.lower().rsplit("/", 1)[-1].endswith(exts) or (output == "bin" and "." not in n.rsplit("/", 1)[-1])]
        if matched:
            return matched[0]
    return scored[0][1]


def _limit_message(kind: str, limit: int) -> str:
    if kind == "global":
        return LIMIT_GLOBAL_MESSAGE.format(limit=limit)
    return LIMIT_USER_MESSAGE.format(limit=limit)


def usage_snapshot(user_id: int) -> Dict[str, int]:
    day = _day_key()
    used_user = _db_get(user_id, PERIOD_PREFIX + day)
    if used_user is None:
        used_user = int(_MEMORY_USER.get(f"{user_id}:{day}", 0))
    used_global = _db_get_global(GLOBAL_PERIOD_PREFIX + day)
    if used_global is None:
        used_global = int(_MEMORY_GLOBAL.get(day, 0))
    return {
        "user": used_user,
        "global": used_global,
        "user_limit": DAILY_LIMIT,
        "global_limit": GLOBAL_DAILY_LIMIT,
    }


def check_limits(user_id: int) -> Dict[str, Any]:
    snap = usage_snapshot(int(user_id or 0))
    if snap["user"] >= snap["user_limit"]:
        return {"ok": False, "kind": "user-limit", "error": _limit_message("user", snap["user_limit"]), **snap}
    if snap["global"] >= snap["global_limit"]:
        return {"ok": False, "kind": "global-limit", "error": _limit_message("global", snap["global_limit"]), **snap}
    return {"ok": True, "kind": "ok", **snap}


def charge_build(user_id: int) -> Dict[str, Any]:
    gate = check_limits(user_id)
    if not gate.get("ok"):
        return gate
    day = _day_key()
    uid = int(user_id or 0)
    if not _db_add(uid, PERIOD_PREFIX + day):
        _MEMORY_USER[f"{uid}:{day}"] = int(_MEMORY_USER.get(f"{uid}:{day}", 0)) + 1
    if not _db_add_global(GLOBAL_PERIOD_PREFIX + day):
        _MEMORY_GLOBAL[day] = int(_MEMORY_GLOBAL.get(day, 0)) + 1
    return {"ok": True, "kind": "charged"}


def refund_build(user_id: int) -> None:
    day = _day_key()
    uid = int(user_id or 0)
    if not _db_add(uid, PERIOD_PREFIX + day, delta=-1):
        key = f"{uid}:{day}"
        _MEMORY_USER[key] = max(0, int(_MEMORY_USER.get(key, 0)) - 1)
    if not _db_add_global(GLOBAL_PERIOD_PREFIX + day, delta=-1):
        _MEMORY_GLOBAL[day] = max(0, int(_MEMORY_GLOBAL.get(day, 0)) - 1)


def _db_session():
    try:
        import main as app_main
        if not getattr(app_main, "SessionLocal", None):
            return None
        return app_main.SessionLocal()
    except Exception:
        return None


def _db_get(user_id: int, period_key: str) -> Optional[int]:
    db = _db_session()
    if db is None or not user_id:
        return None
    try:
        import main as app_main
        row = db.query(app_main.UsageCounter).filter(
            app_main.UsageCounter.user_id == user_id,
            app_main.UsageCounter.period_key == period_key,
        ).first()
        return int(row.units or 0) if row else 0
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return None
    finally:
        try:
            db.close()
        except Exception:
            pass


def _db_get_global(period_key: str) -> Optional[int]:
    """Global cap uses in-memory plus optional env-only store; no fake user row."""
    return None


def _db_add(user_id: int, period_key: str, delta: int = 1) -> bool:
    db = _db_session()
    if db is None or not user_id:
        return False
    try:
        import main as app_main
        row = db.query(app_main.UsageCounter).filter(
            app_main.UsageCounter.user_id == user_id,
            app_main.UsageCounter.period_key == period_key,
        ).first()
        if row is None:
            if delta <= 0:
                db.commit()
                return True
            row = app_main.UsageCounter(user_id=user_id, period_key=period_key, units=max(0, delta))
            db.add(row)
        else:
            row.units = max(0, int(row.units or 0) + int(delta))
            row.updated_at = datetime.now(timezone.utc)
        db.commit()
        return True
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        return False
    finally:
        try:
            db.close()
        except Exception:
            pass


def _db_add_global(period_key: str, delta: int = 1) -> bool:
    return False


def fetch_tree_paths(owner: str, repo: str, ref: str, token: str = "") -> List[str]:
    st, body = _http("GET", f"https://api.github.com/repos/{owner}/{repo}/git/trees/{urllib.parse.quote(ref or 'HEAD')}?recursive=1", token=token)
    if st != 200 or not isinstance(body, dict):
        return []
    out: List[str] = []
    for item in body.get("tree") or []:
        if not isinstance(item, dict) or item.get("type") != "blob":
            continue
        path = str(item.get("path") or "")
        if path:
            out.append(path)
        if len(out) >= 400:
            break
    return out


def fetch_scan_files(owner: str, repo: str, ref: str, token: str = "") -> List[Tuple[str, str]]:
    """Read a small set of source/readme blobs via the API for policy (no clone)."""
    import repo_policy

    paths = fetch_tree_paths(owner, repo, ref or "HEAD", token=token)
    chosen: List[str] = []
    for path in paths:
        base = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
        ext = ""
        if "." in base:
            ext = "." + base.rsplit(".", 1)[-1]
        if base in repo_policy._SCAN_NAMES or ext in repo_policy._SCAN_EXTS:
            chosen.append(path)
        if len(chosen) >= repo_policy.MAX_SCAN_FILES:
            break
    files: List[Tuple[str, str]] = []
    for path in chosen[:20]:
        encoded = "/".join(urllib.parse.quote(part, safe="") for part in path.split("/"))
        url = f"https://api.github.com/repos/{owner}/{repo}/contents/{encoded}"
        if ref:
            url += "?ref=" + urllib.parse.quote(ref)
        st, body = _http("GET", url, token=token)
        if st != 200 or not isinstance(body, dict):
            continue
        raw = body.get("content") or ""
        if body.get("encoding") == "base64" and isinstance(raw, str):
            import base64
            try:
                text = base64.b64decode(raw.encode("ascii"), validate=False).decode("utf-8", "replace")
            except Exception:
                continue
        else:
            continue
        files.append((path, text[: repo_policy.MAX_SCAN_BYTES]))
    return files


def dispatch_workflow(
    target_repo: str,
    target_ref: str,
    language: str,
    output: str,
    runs_on: str,
    request_id: str,
    clone_token: str = "",
    output_glob: str = "",
) -> Dict[str, Any]:
    if not builder_configured():
        return {"ok": False, "kind": "unconfigured", "error": "Remote builder is not configured."}
    owner, name = builder_repo_slug()
    if not owner:
        return {"ok": False, "kind": "unconfigured", "error": "DAEDALUS_BUILDER_REPO must be owner/name."}
    token = (os.getenv(BUILDER_TOKEN_ENV) or "").strip()
    inputs = {
        "request_id": request_id[:64],
        "target_repo": target_repo[:200],
        "target_ref": (target_ref or "HEAD")[:200],
        "language": (language or "auto")[:40],
        "output": (output or "zip")[:40],
        "runs_on": (runs_on or "ubuntu-latest")[:40],
        "output_glob": (output_glob or "out/**")[:200],
        "clone_token": clone_token or "",
    }
    url = f"https://api.github.com/repos/{owner}/{name}/actions/workflows/{urllib.parse.quote(builder_workflow_id())}/dispatches"
    st, body = _http(
        "POST",
        url,
        token=token,
        json_body={"ref": builder_ref(), "inputs": inputs},
    )
    if st in (204, 200):
        return {"ok": True, "kind": "dispatched", "request_id": request_id}
    msg = ""
    if isinstance(body, dict):
        msg = str(body.get("message") or "")
    return {"ok": False, "kind": "dispatch-failed", "error": redact(msg or f"GitHub dispatch HTTP {st}"), "status": st}


def find_run(request_id: str) -> Dict[str, Any]:
    owner, name = builder_repo_slug()
    token = (os.getenv(BUILDER_TOKEN_ENV) or "").strip()
    url = (
        f"https://api.github.com/repos/{owner}/{name}/actions/workflows/"
        f"{urllib.parse.quote(builder_workflow_id())}/runs?event=workflow_dispatch&per_page=25"
    )
    st, body = _http("GET", url, token=token)
    if st != 200 or not isinstance(body, dict):
        return {}
    needle = f"daedalus-{request_id}"
    for run in body.get("workflow_runs") or []:
        if not isinstance(run, dict):
            continue
        title = str(run.get("display_title") or run.get("name") or "")
        if request_id and (needle in title or request_id in title):
            return run
    return {}


def wait_for_run(
    request_id: str,
    timeout_s: float = DEFAULT_JOB_TIMEOUT_S + 60,
    poll_s: float = POLL_INTERVAL_S,
    progress: Optional[ProgressFn] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Dict[str, Any]:
    deadline = time.time() + max(8.0, float(timeout_s))
    run: Dict[str, Any] = {}
    while time.time() < deadline:
        run = find_run(request_id)
        status = str((run or {}).get("status") or "")
        conclusion = str((run or {}).get("conclusion") or "")
        if progress:
            pct = 92 if status == "completed" else 90
            progress(f"GitHub Actions: {status or 'queued'}…", pct)
        if run and status == "completed":
            return {"ok": conclusion == "success", "run": run, "conclusion": conclusion, "kind": "completed"}
        sleep_fn(poll_s)
    return {"ok": False, "kind": "timeout", "error": f"Timed out waiting for GitHub Actions after {int(timeout_s)}s.", "run": run}


def list_artifacts(run_id: int) -> List[Dict[str, Any]]:
    owner, name = builder_repo_slug()
    token = (os.getenv(BUILDER_TOKEN_ENV) or "").strip()
    st, body = _http("GET", f"https://api.github.com/repos/{owner}/{name}/actions/runs/{int(run_id)}/artifacts", token=token)
    if st != 200 or not isinstance(body, dict):
        return []
    rows = body.get("artifacts") or []
    return [row for row in rows if isinstance(row, dict)]


def download_artifact_zip(artifact_id: int) -> bytes:
    owner, name = builder_repo_slug()
    token = (os.getenv(BUILDER_TOKEN_ENV) or "").strip()
    url = f"https://api.github.com/repos/{owner}/{name}/actions/artifacts/{int(artifact_id)}/zip"
    st, body = _http("GET", url, token=token, accept="application/octet-stream", raw=True)
    if st != 200 or not isinstance(body, (bytes, bytearray)):
        return b""
    return bytes(body)


def cleanup_run(run_id: int, artifact_ids: Sequence[int]) -> None:
    owner, name = builder_repo_slug()
    token = (os.getenv(BUILDER_TOKEN_ENV) or "").strip()
    for aid in artifact_ids:
        try:
            _http("DELETE", f"https://api.github.com/repos/{owner}/{name}/actions/artifacts/{int(aid)}", token=token)
        except Exception:
            continue
    try:
        _http("DELETE", f"https://api.github.com/repos/{owner}/{name}/actions/runs/{int(run_id)}", token=token)
    except Exception:
        pass


def unzip_named(blob: bytes) -> List[Tuple[str, bytes]]:
    files: List[Tuple[str, bytes]] = []
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                name = info.filename.replace("\\", "/")
                if ".." in name.split("/"):
                    continue
                data = zf.read(info)[: OUTPUT_MAX_BYTES + 1]
                files.append((name, data))
    except zipfile.BadZipFile:
        return []
    return files


def mime_for_name(name: str) -> str:
    low = (name or "").lower()
    if low.endswith(".dll"):
        return "application/vnd.microsoft.portable-executable"
    if low.endswith(".exe"):
        return "application/vnd.microsoft.portable-executable"
    if low.endswith(".jar"):
        return "application/java-archive"
    if low.endswith(".whl"):
        return "application/zip"
    if low.endswith(".zip"):
        return "application/zip"
    return "application/octet-stream"


def run_remote_build(
    owner: str,
    repo: str,
    user_text: str,
    clone_token: str = "",
    ref: str = "",
    user_id: int = 0,
    paths: Optional[Sequence[str]] = None,
    policy: Optional[Dict[str, Any]] = None,
    request_id: str = "",
    progress: Optional[ProgressFn] = None,
    poll_s: float = POLL_INTERVAL_S,
    timeout_s: float = DEFAULT_JOB_TIMEOUT_S + 60,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Dict[str, Any]:
    if policy and policy.get("refused"):
        return {"ok": False, "kind": "refused", "error": policy.get("reason") or "Refused by policy.", "files": [], "dispatched": False}
    if not builder_configured():
        return {"ok": False, "kind": "unconfigured", "error": "Remote builder is not configured.", "files": [], "dispatched": False}

    gate = check_limits(user_id)
    if not gate.get("ok"):
        return {"ok": False, "kind": gate.get("kind") or "limit", "error": gate.get("error") or LIMIT_USER_MESSAGE.format(limit=DAILY_LIMIT), "files": [], "dispatched": False}

    plan = plan_build(user_text, paths)
    rid = (request_id or ("b" + os.urandom(8).hex())).replace("/", "")[:32]
    charged = charge_build(user_id)
    if not charged.get("ok"):
        return {"ok": False, "kind": charged.get("kind") or "limit", "error": charged.get("error") or "", "files": [], "dispatched": False}

    dispatched = dispatch_workflow(
        target_repo=f"{owner}/{repo}",
        target_ref=ref or "HEAD",
        language=plan["language"],
        output=plan["output"],
        runs_on=plan["runs_on"],
        request_id=rid,
        clone_token=clone_token or "",
        output_glob=plan["output_glob"],
    )
    if not dispatched.get("ok"):
        refund_build(user_id)
        return {"ok": False, "kind": dispatched.get("kind") or "dispatch-failed", "error": dispatched.get("error") or "Dispatch failed.", "files": [], "dispatched": False, "plan": plan}

    waited = wait_for_run(rid, timeout_s=timeout_s, poll_s=poll_s, progress=progress, sleep_fn=sleep_fn)
    run = waited.get("run") or {}
    run_id = int(run.get("id") or 0)
    artifact_ids: List[int] = []
    try:
        if not waited.get("ok"):
            if run_id:
                artifact_ids = [int(a["id"]) for a in list_artifacts(run_id) if a.get("id")]
            return {
                "ok": False,
                "kind": waited.get("kind") or "error",
                "error": waited.get("error") or f"GitHub Actions finished with {waited.get('conclusion') or 'failure'}.",
                "files": [],
                "dispatched": True,
                "plan": plan,
                "run_id": run_id,
                "conclusion": waited.get("conclusion") or "",
            }
        artifacts = list_artifacts(run_id) if run_id else []
        artifact_ids = [int(a["id"]) for a in artifacts if a.get("id")]
        blob = b""
        for art in artifacts:
            if int(art.get("size_in_bytes") or 0) > OUTPUT_MAX_BYTES * 4:
                return {
                    "ok": False,
                    "kind": "too-large",
                    "error": f"Build output exceeded the {OUTPUT_MAX_BYTES:,} byte download cap.",
                    "files": [],
                    "dispatched": True,
                    "plan": plan,
                }
            blob = download_artifact_zip(int(art["id"]))
            if blob:
                break
        unpacked = unzip_named(blob)
        chosen = select_output_file([n for n, _ in unpacked], plan["output"], plan["language"], preferred=repo)
        picked: List[Tuple[str, bytes, str]] = []
        for name, data in unpacked:
            if name == chosen or (not chosen and len(unpacked) == 1):
                if len(data) > OUTPUT_MAX_BYTES:
                    return {
                        "ok": False,
                        "kind": "too-large",
                        "error": f"The requested file is larger than the {OUTPUT_MAX_BYTES:,} byte cap.",
                        "files": [],
                        "dispatched": True,
                        "plan": plan,
                    }
                fname = name.rsplit("/", 1)[-1]
                picked.append((fname, data, mime_for_name(fname)))
                break
        if not picked:
            return {
                "ok": False,
                "kind": "no-output",
                "error": "The workflow finished but did not contain the requested output file.",
                "files": [],
                "dispatched": True,
                "plan": plan,
            }
        return {
            "ok": True,
            "kind": "ok",
            "files": picked,
            "dispatched": True,
            "plan": plan,
            "run_id": run_id,
            "remote": True,
            "isolation": ["github-actions", plan["runs_on"], f"timeout-{DEFAULT_JOB_TIMEOUT_S // 60}min"],
        }
    finally:
        if run_id:
            cleanup_run(run_id, artifact_ids)
