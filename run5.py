"""Run 5: text tool-call JSON, live capabilities, code sandbox, deep research.

Imported by main.py. No new tables: daily caps reuse usage_counters period keys.
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy import text as sql_text


_APP = None
_MAIN = None

TEXT_TOOL_MAX_STEPS = max(1, int(os.getenv("TEXT_TOOL_MAX_STEPS", "4") or "4"))
SANDBOX_TIMEOUT_S = max(2, int(os.getenv("SANDBOX_TIMEOUT_S", "12") or "12"))
SANDBOX_MEMORY_MB = max(64, int(os.getenv("SANDBOX_MEMORY_MB", "256") or "256"))
SANDBOX_REPAIR_TRIES = max(1, int(os.getenv("SANDBOX_REPAIR_TRIES", "2") or "2"))
DEEP_RESEARCH_MAX_SEARCHES = max(1, int(os.getenv("DEEP_RESEARCH_MAX_SEARCHES", "4") or "4"))
DEEP_RESEARCH_MAX_READS = max(1, int(os.getenv("DEEP_RESEARCH_MAX_READS", "4") or "4"))
DEEP_RESEARCH_MAX_CHARS = max(800, int(os.getenv("DEEP_RESEARCH_MAX_CHARS", "2800") or "2800"))
GITHUB_PREFETCH_FILE_CAP = max(1, int(os.getenv("GITHUB_PREFETCH_FILE_CAP", "8") or "8"))
GITHUB_PREFETCH_FILE_CHARS = max(800, int(os.getenv("GITHUB_PREFETCH_FILE_CHARS", "4000") or "4000"))

_SANDBOX_FILES: Dict[str, Dict[str, Any]] = {}
_SANDBOX_FILES_LOCK = threading.Lock()
_SANDBOX_FILE_TTL = 3600.0

_CODE_FENCE = re.compile(r"```(?:python|py|python3)\s*\n([\s\S]*?)```", re.I)
_JS_FENCE = re.compile(r"```(?:javascript|js|node)\s*\n([\s\S]*?)```", re.I)
_OWNER_REPO = re.compile(r"\b([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)\b")
_GH_URL = re.compile(r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", re.I)

GITHUB_READ_TOOLS = (
    "github_list_repos", "github_list_issues", "github_list_files", "github_list_prs", "github_get_file",
    "github_list_commits", "github_get_issue", "github_search_code",
)
GITHUB_WRITE_TOOLS = (
    "github_create_repo", "github_commit_file", "github_create_pr", "github_create_issue", "github_comment_issue",
)
GMAIL_TOOLS = ("gmail_search", "gmail_list_labels", "gmail_get_message", "gmail_save_draft")
CALENDAR_TOOLS = ("calendar_list_events", "calendar_list_calendars", "calendar_search_events")
DRIVE_TOOLS = ("drive_search", "drive_list_recent", "drive_get_file")
SANDBOX_TOOLS = ("run_python", "run_javascript")
APP_TOOLS = {
    "github": GITHUB_READ_TOOLS + GITHUB_WRITE_TOOLS,
    "gmail": GMAIL_TOOLS,
    "calendar": CALENDAR_TOOLS,
    "drive": DRIVE_TOOLS,
}
APP_READ_TOOLS = {
    "github": GITHUB_READ_TOOLS,
    "gmail": ("gmail_search", "gmail_list_labels", "gmail_get_message"),
    "calendar": CALENDAR_TOOLS,
    "drive": DRIVE_TOOLS,
}

TOOL_ALIASES = {
    "github_list_files": "github_list_files",
    "list_files": "github_list_files",
    "list_repo_files": "github_list_files",
    "github_list_repo_files": "github_list_files",
    "github_get_contents": "github_list_files",
    "github_ls": "github_list_files",
    "ls_repo": "github_list_files",
    "repo_tree": "github_list_files",
    "list_tree": "github_list_files",
    "github_list_repos": "github_list_repos",
    "list_repos": "github_list_repos",
    "list_repositories": "github_list_repos",
    "github_list_issues": "github_list_issues",
    "list_issues": "github_list_issues",
    "github_list_prs": "github_list_prs",
    "github_list_pulls": "github_list_prs",
    "github_list_pull_requests": "github_list_prs",
    "list_prs": "github_list_prs",
    "list_pull_requests": "github_list_prs",
    "github_get_file": "github_get_file",
    "github_read_file": "github_get_file",
    "github_get_content": "github_get_file",
    "github_cat": "github_get_file",
    "read_file": "github_get_file",
    "get_file": "github_get_file",
    "cat_file": "github_get_file",
    "hf_fs": "github_get_file",
    "hf_file": "github_get_file",
    "hf_hub_download": "github_get_file",
    "huggingface_hub": "github_get_file",
    "repo_read": "github_get_file",
    "fs_read": "github_get_file",
    "github_create_repo": "github_create_repo",
    "github_commit_file": "github_commit_file",
    "github_create_pr": "github_create_pr",
    "github_create_issue": "github_create_issue",
    "github_comment_issue": "github_comment_issue",
    "github_list_commits": "github_list_commits",
    "list_commits": "github_list_commits",
    "github_get_issue": "github_get_issue",
    "github_search_code": "github_search_code",
    "search_code": "github_search_code",
    "gmail_list_labels": "gmail_list_labels",
    "gmail_get_message": "gmail_get_message",
    "calendar_list_calendars": "calendar_list_calendars",
    "calendar_search_events": "calendar_search_events",
    "drive_list_recent": "drive_list_recent",
    "drive_get_file": "drive_get_file",
    "run_python": "run_python",
    "execute_python": "run_python",
    "python_sandbox": "run_python",
    "run_javascript": "run_javascript",
    "run_js": "run_javascript",
    "execute_javascript": "run_javascript",
    "launch_coding_agent": "launch_coding_agent",
    "launch_cursor": "launch_coding_agent",
    "launch_copilot": "launch_coding_agent",
    "launch_jules": "launch_coding_agent",
    "launch_devin": "launch_coding_agent",
}

REAL_TOOL_NAMES = GITHUB_READ_TOOLS + GITHUB_WRITE_TOOLS + GMAIL_TOOLS + CALENDAR_TOOLS + DRIVE_TOOLS + SANDBOX_TOOLS + ("launch_coding_agent",)
TOOL_FORMAT_NOTE = (
    "If you must call a tool, emit only a JSON object with no other text on that line: "
    '{"tool":"<name>","arguments":{...}}. '
    "Exact tool names: " + ", ".join(REAL_TOOL_NAMES) + ". "
    "Never invent names (no hf_fs, no huggingface tools). Never print tool JSON to the user. "
    "Never claim you cannot access a connected app or a listed tool."
)
TOOL_GROUNDING = (
    "Grounding: never claim a tool ran unless its results are in this chat. "
    "Never invent files, code, line numbers, search hits, sandbox output, citations, or uploaded contents. "
    "If a tool is disconnected, empty, or failed, say so plainly instead of guessing."
)
REPO_GROUNDING = TOOL_GROUNDING
GITHUB_MISSING_NOTE = (
    "GitHub is not connected, so repository contents were not fetched. Tell the user GitHub needs to be "
    "connected to review this repo. Do not invent files, code, bugs, or line numbers."
)
GITHUB_FETCH_FAILED_NOTE = (
    "GitHub is connected but fetching the repository failed or returned nothing. Tell the user the files "
    "could not be retrieved. Do not invent a codebase, files, bugs, or line numbers."
)


def unsourced_precision_rule() -> str:
    """Shared limit on precise claims that were not in this turn's retrieved material."""
    return (
        "Precise distances, dates, version numbers, statute names and section summaries must come from material supplied in this turn. "
        "If that detail was not supplied, omit it and say so. Do not invent it."
    )


def honest_failure(kind: str, detail: str = "") -> str:
    """One failure note for every tool: GitHub, web, sandbox, research, uploads."""
    gap = unsourced_precision_rule()
    notes = {
        "web": "WEB SEARCH: this lookup returned no pages. You can search the web; this lookup had no hits. Do not invent links, headlines, or figures. " + gap,
        "crypto": "CRYPTO: no live spot price was fetched. Say the price is unavailable right now and do not invent a number.",
        "stock": "STOCKS: no live quote was fetched. Say the quote is unavailable right now and do not invent a price, index level, or change.",
        "weather": "WEATHER: no live observation was fetched. Say the weather is unavailable right now and do not invent a temperature.",
        "news": "NEWS: this lookup returned no fresh headlines. You can search the web; this lookup had no hits. Do not invent stories. " + gap,
        "github_missing": GITHUB_MISSING_NOTE,
        "github_failed": GITHUB_FETCH_FAILED_NOTE,
        "github": GITHUB_FETCH_FAILED_NOTE,
        "sandbox": "SANDBOX: the code was not run. Do not invent stdout, plots, or results.",
        "research": "DEEP RESEARCH: no sources were retrieved. Do not invent citations, quotes, or links.",
        "upload": "FILE: the upload could not be read. Do not invent file contents.",
    }
    base = notes.get(kind, "TOOL: nothing was retrieved. Do not invent results.")
    extra = (detail or "").strip()
    return (base + (" " + extra if extra else "") + " " + TOOL_GROUNDING).strip()

SANDBOX_DAILY = {"free": 3, "plus": 12, "premium": 40, "dev": 40, "pilot": 40, "commander": 40}
RESEARCH_DAILY = {"free": 0, "plus": 3, "premium": 8, "dev": 8, "pilot": 8, "commander": 8}
SANDBOX_TIMEOUT_BY_PLAN = {"free": 6, "plus": 10, "premium": 18, "dev": 18, "pilot": 18, "commander": 18}
SANDBOX_MEMORY_BY_PLAN = {"free": 128, "plus": 256, "premium": 512, "dev": 512, "pilot": 512, "commander": 512}

_GITHUB_TOPIC = re.compile(
    r"\b(?:github|repos?|repositor(?:y|ies)|issues?|pull requests?|\bprs?\b|readme|source files?)\b",
    re.I,
)
_GITHUB_WRITE = re.compile(
    r"\b(?:create|open|make|new)\b.{0,40}\b(?:github\s+)?(?:repos?|repositor(?:y|ies)|issues?|pull requests?|\bprs?\b)\b"
    r"|\b(?:commit|push|merge)\b"
    r"|\b(?:comment on|leave a comment|file an? issue)\b"
    r"|\b(?:update|edit) (?:the )?file\b.{0,40}\b(?:github|repos?|repositor)",
    re.I,
)
_DOWNLOAD_FILES = re.compile(
    r"\b(?:downloadable files?|provide a zip|zip containing|files? (?:i can |to )?download|"
    r"download(?:able)? (?:the )?(?:files?|zip)|create (?:two |three |\d+ )?downloadable)\b",
    re.I,
)
_CODE_INTENT = re.compile(
    r"\b(?:run (?:this |the |it |that )?(?:code|script|program|suite|tests?)|actually run|"
    r"execute (?:it|this|the code)|show (?:me )?the (?:real|actual) (?:printed )?output|"
    r"plot|chart|matplotlib|numpy|sandbox)\b",
    re.I,
)
_REPO_ANALYSIS = re.compile(
    r"\b(?:review|audit|analy[sz]e|inspect|errors?|bugs?|vulnerab|security|lint|read the (?:code|repo|source)|what(?:'s| is) wrong|without changing)\b",
    re.I,
)
_KEY_FILE_NAMES = {
    "readme.md", "readme", "main.py", "app.py", "server.py", "index.py", "index.html", "index.js",
    "package.json", "requirements.txt", "pyproject.toml", "setup.py", "dockerfile",
    "run4.py", "run5.py", "signup_guard.py", "templates/index.html",
    "desktop/main.js", "desktop/preload.js", "desktop/package.json", "desktop/chat-preload.js",
}


def bind_app(app, main_mod) -> None:
    global _APP, _MAIN
    _APP = app
    _MAIN = main_mod


def _env_map(name: str, defaults: Dict[str, int]) -> Dict[str, int]:
    raw = (os.getenv(name) or "").strip()
    out = dict(defaults)
    if not raw:
        return out
    for part in raw.split(","):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        try:
            out[k.strip().lower()] = max(0, int(v.strip()))
        except ValueError:
            continue
    return out


def sandbox_daily_caps() -> Dict[str, int]:
    return _env_map("SANDBOX_DAILY_CAPS", SANDBOX_DAILY)


def research_daily_caps() -> Dict[str, int]:
    return _env_map("DEEP_RESEARCH_DAILY_CAPS", RESEARCH_DAILY)


def _plan_key(plan: str) -> str:
    return (plan or "free").lower()


def sandbox_limits(plan: str) -> Dict[str, int]:
    key = _plan_key(plan)
    timeouts = _env_map("SANDBOX_TIMEOUT_BY_PLAN", SANDBOX_TIMEOUT_BY_PLAN)
    memory = _env_map("SANDBOX_MEMORY_BY_PLAN", SANDBOX_MEMORY_BY_PLAN)
    return {
        "timeout": int(timeouts.get(key, SANDBOX_TIMEOUT_S)),
        "memory_mb": int(memory.get(key, SANDBOX_MEMORY_MB)),
        "daily": int(sandbox_daily_caps().get(key, sandbox_daily_caps().get("free", 3))),
    }


def resolve_tool_name(name: str) -> str:
    n = re.sub(r"[^a-z0-9_]+", "_", (name or "").strip().lower()).strip("_")
    n = re.sub(r"^c\d+__", "", n)
    return TOOL_ALIASES.get(n) or TOOL_ALIASES.get(n.replace("github_", "")) or ""


def _raw_tool_name(obj: Dict[str, Any]) -> str:
    name = obj.get("tool") or obj.get("name") or obj.get("function") or ""
    if isinstance(name, dict):
        name = name.get("name") or name.get("tool") or ""
    return str(name or "").strip()


def _raw_tool_args(obj: Dict[str, Any]) -> Dict[str, Any]:
    args = obj.get("arguments") or obj.get("parameters") or obj.get("args") or obj.get("input") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"code": args}
    return args if isinstance(args, dict) else {}


def normalize_tool_args(args: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """owner/repo from repo_id, path aliases, and similar HuggingFace-shaped fields."""
    out = dict(args or {})
    rid = str(out.get("repo_id") or out.get("repoId") or out.get("repository") or "").strip()
    repo = str(out.get("repo") or "").strip()
    owner = str(out.get("owner") or out.get("org") or out.get("user") or "").strip()
    if rid and "/" in rid:
        a, b = rid.split("/", 1)
        owner = owner or a
        repo = repo or b.split("@")[0].split(":")[0]
    elif repo and "/" in repo and not owner:
        a, b = repo.split("/", 1)
        owner, repo = a, b
    if owner:
        out["owner"] = owner
    if repo:
        out["repo"] = repo.split("@")[0].split(":")[0]
    path = out.get("path") or out.get("file") or out.get("filepath") or out.get("filename") or out.get("file_path")
    if path and not out.get("path"):
        out["path"] = str(path).lstrip("/")
    return out


def _path_looks_like_file(path: str) -> bool:
    p = (path or "").strip().lstrip("/")
    if not p or p in {".", "/"}:
        return False
    return bool(re.search(r"\.[A-Za-z0-9]{1,8}$", p) or re.search(r"[^/]+\.[^/]+$", p))


def infer_tool_name(raw_name: str, args: Optional[Dict[str, Any]]) -> str:
    """Map a model-invented tool name onto a real one using the name and arguments."""
    args = normalize_tool_args(args)
    mapped = resolve_tool_name(raw_name)
    path = str(args.get("path") or "")
    has_repo = bool((args.get("owner") and args.get("repo")) or args.get("repo_id") or args.get("repo"))
    if mapped == "github_list_files" and _path_looks_like_file(path):
        return "github_get_file"
    if mapped == "github_get_file" and not path:
        return "github_list_files" if has_repo else mapped
    if mapped:
        return mapped
    n = re.sub(r"[^a-z0-9_]+", "_", (raw_name or "").strip().lower()).strip("_")
    if has_repo and _path_looks_like_file(path):
        return "github_get_file"
    if has_repo and any(k in n for k in ("issue",)):
        return "github_create_issue" if any(k in n for k in ("create", "open", "file")) else "github_list_issues"
    if has_repo and any(k in n for k in ("pull", "pr")):
        return "github_create_pr" if any(k in n for k in ("create", "open")) else "github_list_prs"
    if has_repo:
        return "github_list_files"
    if args.get("code") or args.get("source") or args.get("script"):
        return "run_javascript" if any(k in n for k in ("js", "javascript", "node")) else "run_python"
    if args.get("q") or args.get("query"):
        if "issue" in n:
            return "github_list_issues"
        if "pr" in n or "pull" in n:
            return "github_list_prs"
    return ""


def _is_tool_shaped(obj: Any) -> bool:
    """True for tool-call JSON even when the name is unknown or invented."""
    if not isinstance(obj, dict):
        return False
    if isinstance(obj.get("tool_calls"), list):
        return True
    name = _raw_tool_name(obj)
    if not name:
        return False
    has_args = any(k in obj for k in ("arguments", "parameters", "args", "input"))
    if "tool" in obj:
        return True
    args = obj.get("arguments") if "arguments" in obj else obj.get("parameters", obj.get("args", obj.get("input")))
    return has_args and (isinstance(args, dict) or isinstance(args, str) or args is None)


def _looks_like_tool_obj(obj: Any) -> Optional[Dict[str, Any]]:
    if not _is_tool_shaped(obj):
        return None
    if isinstance(obj.get("tool_calls"), list) and not _raw_tool_name(obj):
        return None
    raw = _raw_tool_name(obj)
    args = normalize_tool_args(_raw_tool_args(obj))
    mapped = infer_tool_name(raw, args)
    return {"name": mapped or raw or "unknown", "arguments": args, "mapped": bool(mapped), "raw_name": raw}


def _extract_json_tool_calls(text: str) -> Tuple[List[Dict[str, Any]], str]:
    """Pull tool-call JSON (bare, fenced, or several in a row) out of model text. Remainder is user-visible."""
    src = text or ""
    if not src.strip():
        return [], src
    calls: List[Dict[str, Any]] = []
    spans: List[Tuple[int, int]] = []

    def consider(blob: str, start: int, end: int) -> None:
        blob = (blob or "").strip()
        if not blob:
            return
        try:
            parsed = json.loads(blob)
        except ValueError:
            parsed = None
            decoder = json.JSONDecoder()
            objs = []
            idx = 0
            while idx < len(blob):
                while idx < len(blob) and blob[idx] not in "{[":
                    idx += 1
                if idx >= len(blob):
                    break
                try:
                    obj, nxt = decoder.raw_decode(blob, idx)
                except ValueError:
                    idx += 1
                    continue
                objs.append(obj)
                idx = nxt
            parsed = objs
        items = parsed if isinstance(parsed, list) else [parsed]
        found = False
        for item in items:
            call = _looks_like_tool_obj(item)
            if call:
                calls.append(call)
                found = True
            elif isinstance(item, dict) and isinstance(item.get("tool_calls"), list):
                nested = False
                for row in item["tool_calls"]:
                    call = _looks_like_tool_obj(row) or _looks_like_tool_obj((row or {}).get("function") if isinstance(row, dict) else None)
                    if call:
                        calls.append(call)
                        found = True
                        nested = True
                if not nested and _is_tool_shaped(item):
                    found = True
            elif _is_tool_shaped(item):
                found = True
        if found:
            spans.append((start, end))

    for m in re.finditer(r"```(?:json|jsonc)?\s*\n([\s\S]*?)```", src, flags=re.I):
        inner = m.group(1)
        if re.search(r'"tool"\s*:|"name"\s*:|"function"\s*:', inner):
            consider(inner, m.start(), m.end())
    for m in re.finditer(
        r"<(?:tool_call|tool_calls|function_call)\b[^>]*>([\s\S]*?)</(?:tool_call|tool_calls|function_call|end_function_call)>",
        src, flags=re.I,
    ):
        consider(m.group(1), m.start(), m.end())

    decoder = json.JSONDecoder()
    i = 0
    covered = [False] * len(src)
    for a, b in spans:
        for k in range(a, min(b, len(src))):
            covered[k] = True
    while i < len(src):
        if covered[i] or src[i] != "{":
            i += 1
            continue
        try:
            obj, nxt = decoder.raw_decode(src, i)
        except ValueError:
            i += 1
            continue
        call = _looks_like_tool_obj(obj)
        shaped = bool(call) or _is_tool_shaped(obj)
        if call:
            calls.append(call)
        elif isinstance(obj, dict) and isinstance(obj.get("tool_calls"), list):
            for row in obj["tool_calls"]:
                nested = _looks_like_tool_obj(row) or _looks_like_tool_obj((row or {}).get("function") if isinstance(row, dict) else None)
                if nested:
                    calls.append(nested)
                    shaped = True
        if shaped:
            spans.append((i, nxt))
            for k in range(i, min(nxt, len(src))):
                covered[k] = True
            i = nxt
            continue
        i += 1

    if not spans:
        return [], src
    spans.sort()
    merged: List[Tuple[int, int]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + 2:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    out = []
    last = 0
    for a, b in merged:
        out.append(src[last:a])
        last = b
    out.append(src[last:])
    remainder = re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()
    remainder = re.sub(r"```(?:json|jsonc)?\s*\n\s*```", "", remainder, flags=re.I).strip()
    return calls, remainder


_FUNC_CALL = re.compile(
    r'(?m)^[ \t]*([A-Za-z_][\w.]{1,80})\s*\(\s*(\{[\s\S]*?\}|(?:[A-Za-z_]\w*\s*=\s*(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^,)]+)\s*,?\s*)*)\s*\)\s*$'
)


def _parse_func_args(blob: str) -> Dict[str, Any]:
    blob = (blob or "").strip()
    if blob.startswith("{"):
        try:
            obj = json.loads(blob)
            return obj if isinstance(obj, dict) else {}
        except ValueError:
            return {}
    args: Dict[str, Any] = {}
    for m in re.finditer(r'([A-Za-z_]\w*)\s*=\s*("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^,)]+)', blob):
        val = m.group(2).strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        args[m.group(1)] = val
    return args


def _func_name_looks_like_tool(name: str) -> bool:
    n = (name or "").replace(".", "_")
    if infer_tool_name(n, {}) or resolve_tool_name(n):
        return True
    return bool(re.search(r"(?:tool|github|hf_|run_|fs_|repo_|list_|get_|read_|cat_)", n, re.I))


def extract_text_tool_calls(text: str) -> Tuple[List[Dict[str, Any]], str]:
    """Pull tool-call JSON, XML tags, or function-call syntax out of model text."""
    calls, remainder = _extract_json_tool_calls(text)
    if not remainder.strip():
        return calls, remainder
    extra_spans: List[Tuple[int, int]] = []
    extra_calls: List[Dict[str, Any]] = []
    for m in _FUNC_CALL.finditer(remainder):
        raw = m.group(1)
        if not _func_name_looks_like_tool(raw):
            continue
        args = normalize_tool_args(_parse_func_args(m.group(2)))
        mapped = infer_tool_name(raw, args)
        extra_calls.append({"name": mapped or raw, "arguments": args, "mapped": bool(mapped), "raw_name": raw})
        extra_spans.append((m.start(), m.end()))
    if not extra_calls:
        return calls, remainder
    calls.extend(extra_calls)
    extra_spans.sort()
    out = []
    last = 0
    for a, b in extra_spans:
        out.append(remainder[last:a])
        last = b
    out.append(remainder[last:])
    remainder = re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()
    return calls, remainder


_PARTIAL_TOOL_JSON = re.compile(
    r'(?:```(?:json|jsonc)?\s*\n)?\s*\{[^{}]*"(?:tool|name|function)"\s*:\s*"(?:\\.|[^"\\])*"?\s*'
    r'(?:,\s*"(?:arguments|parameters|args)"\s*:\s*\{?[^`]*?)?\s*$',
    re.I | re.S,
)
_TOOL_JSON_LINE = re.compile(r'^\s*[\{\[]\s*"(?:tool|name|function)"\s*:', re.I)
_PARTIAL_FUNC_CALL = re.compile(
    r'(?m)^[ \t]*[A-Za-z_][\w.]{1,80}\s*\(\s*\{[^{}\n]*\}?\s*\)?\s*$'
)
_INTERNAL_LINE = re.compile(
    r"(?im)^[ \t]*(?:TOOL RESULTS|CONNECTED (?:GITHUB |APP )?RESULTS|DEEP RESEARCH SOURCES|"
    r"LIVE WEB INDEX|VERIFIED HUGGING FACE|SERVER EXECUTION RESULT|"
    r"That tool does not exist\.|Grounding: never claim a tool ran)\b.*$"
)


def strip_tool_json(text: str, streaming: bool = False) -> str:
    _calls, remainder = extract_text_tool_calls(text or "")
    if streaming:
        remainder = _PARTIAL_TOOL_JSON.sub("", remainder)
        remainder = _PARTIAL_FUNC_CALL.sub("", remainder)
        kept = []
        for ln in remainder.split("\n"):
            if _TOOL_JSON_LINE.match(ln) or _INTERNAL_LINE.match(ln):
                continue
            kept.append(ln)
        remainder = "\n".join(kept)
    else:
        remainder = _INTERNAL_LINE.sub("", remainder)
    remainder = re.sub(r"\n{3,}", "\n\n", remainder or "").strip()
    remainder = re.sub(r"```(?:json|jsonc)?[ \t]*\n[ \t]*```(?!\w)", "", remainder, flags=re.I).strip()
    return remainder


def is_tool_json_only(text: str) -> bool:
    calls, remainder = extract_text_tool_calls(text or "")
    return bool(calls) and not (remainder or "").strip()


def github_topic(text: str) -> bool:
    t = text or ""
    return bool(_GITHUB_TOPIC.search(t) or _GH_URL.search(t) or parse_github_repo(t))


def github_write_intent(text: str) -> bool:
    return bool(_GITHUB_WRITE.search(text or ""))


def wants_downloadable_files(text: str) -> bool:
    """Local named files / a zip in this chat, not a GitHub repository."""
    t = text or ""
    if not _DOWNLOAD_FILES.search(t) and not (
        re.search(r"\b(?:create|write|make)\b.{0,48}\bfiles?\b", t, re.I) and re.search(r"\b(?:zip|download)\b", t, re.I)
    ):
        return False
    if re.search(r"\b(?:create|open|new)\b.{0,40}\b(?:github\s+)?(?:repos?|repositor(?:y|ies))\b", t, re.I):
        return False
    return True


def sanitize_download_name(name: str) -> str:
    n = str(name or "").replace("\\", "/").lstrip("/")
    parts = [p for p in n.split("/") if p and p not in (".", "..")]
    n = "/".join(parts)
    n = re.sub(r'[<>:"|?*\x00-\x1f]', "_", n)
    return (n or "file.txt")[:180]


def parse_fence_filename(header: str, body: str = "") -> str:
    raw = (header or "").strip()
    colon = re.match(r"^([A-Za-z0-9+#]+)\s*:\s*(\S+\.\S+)$", raw)
    if colon:
        return sanitize_download_name(colon.group(2))
    titled = re.search(r"(?:title|file|filename|name)\s*=\s*[\"']?([^\s\"']+)", raw, re.I)
    if titled:
        return sanitize_download_name(titled.group(1))
    for tok in raw.split():
        t = tok.strip("\"'").lstrip(":=")
        if re.search(r"\.[A-Za-z0-9]+$", t) and not t.lower().startswith("http"):
            return sanitize_download_name(t)
    first = (body or "").lstrip().split("\n", 1)[0].strip()
    commented = re.match(r"^(?:#|//|--)\s*([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)\s*$", first)
    if commented:
        return sanitize_download_name(commented.group(1))
    return ""


def requested_download_names(text: str) -> List[str]:
    seen = set()
    out: List[str] = []
    for name in re.findall(r"\b([A-Za-z0-9_.-]+\.(?:py|js|ts|tsx|jsx|html|css|txt|json|md|rs|go|java))\b", text or ""):
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(sanitize_download_name(name))
    return out


def extract_named_code_files(text: str, user_text: str = "") -> List[Tuple[str, str]]:
    """Named fences become downloadable files. Unnamed fences map onto names the user asked for."""
    asked = requested_download_names(user_text)
    files: List[Tuple[str, str]] = []
    used = set()
    unnamed = 0
    for header, body in re.findall(r"```([^\n`]*)\n([\s\S]*?)```", text or ""):
        name = parse_fence_filename(header, body)
        if not name and unnamed < len(asked):
            name = asked[unnamed]
            unnamed += 1
        if not name:
            lang = (header or "").strip().split()[0].lower() if (header or "").strip() else ""
            ext = {"python": "py", "py": "py", "javascript": "js", "js": "js"}.get(lang, "txt")
            unnamed += 1
            name = f"file{unnamed}.{ext}"
        key = name.lower()
        if key in used:
            continue
        used.add(key)
        files.append((name, (body or "").replace("\r\n", "\n")))
    return files


def register_binary_files(user_id: int, files: List[Tuple[str, bytes, str]]) -> List[Dict[str, str]]:
    """Store raw bytes (DLL/zip/log) in the existing sandbox-file table. New tokens only; never overwrite another user."""
    rows: List[Dict[str, str]] = []
    for raw_name, blob, mime in files or []:
        name = sanitize_download_name(raw_name)
        if not name or name.endswith("/") or blob is None:
            continue
        data = blob if isinstance(blob, (bytes, bytearray)) else b""
        if not data:
            continue
        if len(data) > 4_000_000:
            data = bytes(data[:4_000_000])
        token = secrets.token_urlsafe(12)
        fname = name.split("/")[-1]
        with _SANDBOX_FILES_LOCK:
            _SANDBOX_FILES[token] = {
                "bytes": bytes(data),
                "mime": (mime or "application/octet-stream")[:120],
                "user_id": int(user_id or 0),
                "name": fname,
                "created": time.time(),
            }
        rows.append({"name": fname, "url": "/sandbox/file/" + token, "mime": (mime or "application/octet-stream")[:120]})
    return rows


def register_download_files(user_id: int, files: List[Tuple[str, str]]) -> List[Dict[str, str]]:
    """Store text files and a zip in the existing sandbox-file table. Paths cannot escape."""
    import zipfile as _zipfile

    rows: List[Dict[str, str]] = []
    packed: List[Tuple[str, bytes]] = []
    for raw_name, text in files or []:
        name = sanitize_download_name(raw_name)
        if not name or name.endswith("/"):
            continue
        data = (text or "").encode("utf-8")
        if len(data) > 400_000:
            data = data[:400_000]
        packed.append((name, data))
        token = secrets.token_urlsafe(12)
        with _SANDBOX_FILES_LOCK:
            _SANDBOX_FILES[token] = {
                "bytes": data,
                "mime": "text/plain; charset=utf-8",
                "user_id": int(user_id or 0),
                "name": name.split("/")[-1],
                "created": time.time(),
            }
        rows.append({"name": name, "url": "/sandbox/file/" + token, "mime": "text/plain"})
    if len(packed) >= 2:
        buf = io.BytesIO()
        with _zipfile.ZipFile(buf, "w", compression=_zipfile.ZIP_STORED) as zf:
            for name, data in packed:
                info = _zipfile.ZipInfo(name)
                info.external_attr = 0o644 << 16
                zf.writestr(info, data)
        zbytes = buf.getvalue()
        token = secrets.token_urlsafe(12)
        with _SANDBOX_FILES_LOCK:
            _SANDBOX_FILES[token] = {
                "bytes": zbytes,
                "mime": "application/zip",
                "user_id": int(user_id or 0),
                "name": "daedalus_files.zip",
                "created": time.time(),
            }
        rows.append({"name": "daedalus_files.zip", "url": "/sandbox/file/" + token, "mime": "application/zip"})
    return rows


def attach_download_links(text: str, files: List[Dict[str, str]]) -> str:
    if not files:
        return text or ""
    missing = [row for row in files if row.get("url") and str(row.get("url")) not in (text or "")]
    if not missing:
        return text or ""
    lines = ["Download:"]
    for row in missing:
        lines.append(f"- [{row['name']}]({row['url']})")
    return (text or "").rstrip() + "\n\n" + "\n".join(lines) + "\n"


def parse_github_repo(text: str) -> Optional[Tuple[str, str]]:
    t = text or ""
    m = _GH_URL.search(t)
    if m:
        return m.group(1), m.group(2).removesuffix(".git")
    m = _OWNER_REPO.search(t)
    if m and m.group(1).lower() not in {"http", "https", "www"}:
        return m.group(1), m.group(2).removesuffix(".git")
    return None


def default_github_repo() -> Optional[Tuple[str, str]]:
    url = ""
    if _MAIN:
        url = str(getattr(_MAIN, "DAEDALUS_GITHUB_REPO", "") or "")
    url = url or os.getenv("DAEDALUS_GITHUB_REPO") or "https://github.com/buxaispace/Daedalus"
    return parse_github_repo(url)


def mentioned_repo_paths(text: str) -> List[str]:
    found = []
    for m in re.finditer(r"\b([\w./-]+\.(?:md|py|js|ts|json|yml|yaml|toml|txt|html|css|rs|go|java))\b", text or "", re.I):
        path = m.group(1).lstrip("./")
        if path.lower() not in {p.lower() for p in found}:
            found.append(path)
    return found[:12]


def github_read_plan(text: str) -> List[Dict[str, Any]]:
    """Deterministic read tools for a GitHub-connected user. Never includes writes."""
    t = (text or "").lower()
    if not github_topic(text) and not parse_github_repo(text):
        return []
    owner_repo = parse_github_repo(text)
    if not owner_repo and re.search(r"\bdaedalus\b", t) and re.search(r"\b(?:repo|repository|files?|issues?|pr|pull|review|code)\b", t):
        owner_repo = default_github_repo()
    owner, repo = owner_repo or ("", "")
    plan: List[Dict[str, Any]] = []
    named_paths = mentioned_repo_paths(text)
    wants_tree = bool(owner and repo) and (
        bool(_REPO_ANALYSIS.search(t)) or bool(re.search(r"\b(?:files?|contents?|tree|directory|folder|readme|code|source)\b", t)) or not named_paths
    )
    if named_paths and owner and repo:
        for path in named_paths[:4]:
            plan.append({"name": "github_get_file", "arguments": {"owner": owner, "repo": repo, "path": path}})
    if wants_tree and owner and repo:
        plan.insert(0, {"name": "github_list_files", "arguments": {"owner": owner, "repo": repo, "recursive": True}})
    elif re.search(r"\b(?:readme|specific file|get file|show file|cat |open file)\b", t) and owner and repo and not named_paths:
        plan.append({"name": "github_get_file", "arguments": {"owner": owner, "repo": repo, "path": "README.md"}})
    if re.search(r"\bissues?\b", t):
        args: Dict[str, Any] = {}
        if owner and repo:
            args = {"owner": owner, "repo": repo}
        plan.append({"name": "github_list_issues", "arguments": args})
    if re.search(r"\b(?:pull requests?|\bprs?\b)\b", t):
        if owner and repo:
            plan.append({"name": "github_list_prs", "arguments": {"owner": owner, "repo": repo}})
    if re.search(r"\b(?:repos?|repositor(?:y|ies))\b", t) and not owner:
        plan.append({"name": "github_list_repos", "arguments": {}})
    if not plan and owner and repo:
        plan.append({"name": "github_list_files", "arguments": {"owner": owner, "repo": repo, "recursive": True}})
    if not plan and re.search(r"\bgithub\b", t):
        plan.append({"name": "github_list_repos", "arguments": {}})
    seen = set()
    unique = []
    for row in plan:
        key = (row["name"], json.dumps(row["arguments"], sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique[:6]


def github_connected(db, user) -> bool:
    if not _MAIN or not user:
        return False
    row = db.query(_MAIN.ConnectToken).filter(_MAIN.ConnectToken.user_id == user.id, _MAIN.ConnectToken.provider == "github").first()
    return bool(row)


def github_grounding_message(db, user, user_text: str, fetched_ok: bool) -> str:
    """Honest GitHub note when the user asked about a repo and results were not retrieved."""
    asked = bool(github_topic(user_text) or parse_github_repo(user_text))
    if not asked and _MAIN and hasattr(_MAIN, "github_question"):
        asked = bool(_MAIN.github_question(user_text))
    if not asked:
        return ""
    if not github_connected(db, user):
        return honest_failure("github_missing")
    if not fetched_ok:
        return honest_failure("github_failed")
    return ""


def deep_research_allowed(plan: str) -> bool:
    """Deep research is a paid-tier feature. Free is locked at the shared cap (0)."""
    return feature_limit(plan, "dr") > 0


def request_capabilities(db, user, conv=None, deep_research: bool = False) -> Dict[str, Any]:
    """Live capabilities for this request. Never stored on the conversation."""
    plan = _MAIN.access_plan(user) if _MAIN and user else "free"
    temp = bool(conv and getattr(conv, "temporary", False))
    mcp_on = bool(_MAIN and user and _MAIN.mcp_allowed(user))
    github_on = False
    try:
        github_on = bool(user) and github_connected(db, user)
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        github_on = False
    apps: List[str] = []
    tools: Dict[str, List[str]] = {}
    if user:
        if mcp_on:
            try:
                mcp_rows = db.query(_MAIN.McpConnection).filter(_MAIN.McpConnection.user_id == user.id).all()
            except Exception:
                try:
                    db.rollback()
                except Exception:
                    pass
                mcp_rows = []
            for row in mcp_rows:
                slug = row.slug
                if slug and slug not in apps:
                    apps.append(slug)
                names = list(APP_TOOLS.get(slug) or [])
                if not names:
                    try:
                        cached = json.loads(row.tools_cache or "[]")
                        names = [str(t.get("name")) for t in cached if t.get("name")]
                    except ValueError:
                        names = []
                if names:
                    tools[slug] = names
        if github_on and "github" not in apps:
            apps.insert(0, "github")
        if github_on:
            tools["github"] = list(APP_TOOLS["github"])
    dr_ok = deep_research_allowed(plan)
    coding: List[str] = []
    try:
        import run4
        if user and run4.coding_allowed(user):
            coding = [p["slug"] for p in run4.list_coding_providers(db, user) if p.get("enabled") and p.get("connected")]
    except Exception:
        coding = []
    tool_names = []
    for names in tools.values():
        for n in names:
            if n not in tool_names:
                tool_names.append(n)
    for n in SANDBOX_TOOLS:
        if n not in tool_names:
            tool_names.append(n)
    if coding and "launch_coding_agent" not in tool_names:
        tool_names.append("launch_coding_agent")
    return {
        "plan": plan,
        "search": True,
        "github": github_on,
        "gmail": "gmail" in apps,
        "calendar": "calendar" in apps,
        "drive": "drive" in apps,
        "connected_apps": apps,
        "tools": tools,
        "tool_names": tool_names,
        "memory": bool(_MAIN and user and _MAIN.memory_is_on(user) and not temp),
        "sandbox": True,
        "sandbox_daily": feature_limit(plan, "sb"),
        "deep_research": dr_ok,
        "deep_research_on": bool(deep_research) and dr_ok,
        "deep_research_daily": feature_limit(plan, "dr"),
        "coding_providers": coding,
        "temporary": temp,
    }


def tool_format_note(caps: Optional[Dict[str, Any]] = None) -> str:
    names = list((caps or {}).get("tool_names") or REAL_TOOL_NAMES)
    return (
        "If you must call a tool, emit only a JSON object with no other text on that line: "
        '{"tool":"<name>","arguments":{...}}. '
        "Exact tool names: " + ", ".join(names) + ". "
        "Never invent names (no hf_fs, no huggingface tools). Never print tool JSON to the user. "
        "Never claim you cannot access a connected app or a listed tool."
    )


def turn_capability_context(caps: Dict[str, Any]) -> str:
    """One per-turn capability block for every model and route. Says what is connected, which tools exist, and plan limits."""
    bits = ["Capabilities for this turn (live, not stored on the chat):"]
    bits.append("Web search is available (DuckDuckGo by default). Never say you cannot search the web or browse the internet.")
    bits.append(tool_format_note(caps))
    bits.append(REPO_GROUNDING)
    tools = caps.get("tools") or {}
    if caps.get("github"):
        names = ", ".join(tools.get("github") or APP_TOOLS["github"])
        bits.append(
            "GitHub is connected. The server runs GitHub tools with the user's token. "
            "Available GitHub tools: " + names + ". "
            "Never refuse GitHub access. Never invent files. Never tell the user to paste key files or a public repo link."
        )
    apps = [a for a in (caps.get("connected_apps") or []) if a != "github"]
    for slug in apps:
        names = ", ".join(tools.get(slug) or APP_TOOLS.get(slug) or [])
        label = slug.capitalize() if slug != "gmail" else "Gmail"
        bits.append(f"{label} is connected." + (f" Tools: {names}." if names else "") + f" Never say you cannot access {label}.")
    if caps.get("memory"):
        bits.append("Account memory is on.")
    bits.append(
        "A locked code sandbox can run Python and JavaScript (daily cap "
        + str(int(caps.get("sandbox_daily") or 0))
        + "). Real stdout is shown; do not invent output."
    )
    if caps.get("deep_research_on"):
        bits.append("Deep research is ON: write a longer cited report from the research sources below.")
    elif caps.get("deep_research"):
        bits.append("Deep research is off unless the user toggled it for this send.")
    else:
        bits.append("Deep research is locked on the free plan. Do not claim it ran.")
    coding = caps.get("coding_providers") or []
    if coding:
        bits.append(
            "Dev coding providers connected: " + ", ".join(coding)
            + ". Cursor is tried first. launch_coding_agent opens a pull request after a confirm card; it never merges."
        )
    bits.append("Plan: " + str(caps.get("plan") or "free") + ".")
    return " ".join(bits)


def capability_system_note(caps: Dict[str, Any]) -> str:
    return turn_capability_context(caps)


def apply_turn_context(messages: List[dict], caps: Dict[str, Any]) -> List[dict]:
    """Inject the capability block into the leading system message so every model, fallback, and fast path sees it."""
    note = turn_capability_context(caps)
    if not note:
        return messages
    for m in messages:
        if m.get("role") == "system" and isinstance(m.get("content"), str):
            if "Capabilities for this turn" in m["content"]:
                return messages
            m["content"] = (m["content"] or "") + "\n\n" + note
            return messages
    messages.insert(0, {"role": "system", "content": note})
    return messages


_EASY_GREET = re.compile(
    r"^\s*(?:hi+|hey+|hello+(?:\s+daedalus)?|yo|sup|thanks?|thank you|thx|ty|ok(?:ay)?|cool|nice|great|"
    r"good (?:morning|night|evening|afternoon)|bye|gm|gn|lol|yes|no|sure|"
    r"who are you\??|what(?:'s| is) your name\??|how are you\??|what(?:'s| is) up\??)\s*[!\.\?]*\s*$",
    re.I,
)
_COMPLEX_HINT = re.compile(
    r"\b(?:repos?|repositor(?:y|ies)|github|files?|codebase|pull requests?|\bprs?\b|issues?|"
    r"python|javascript|typescript|\bhtml\b|\bcss\b|\bsql\b|function|algorithm|debug|refactor|"
    r"research|arxiv|derive|proof|integral|simulat|canvas|three\.?js|webgl|"
    r"commit|coding agent|cursor|copilot|jules|devin)\b",
    re.I,
)
_SEARCH_HINT = re.compile(
    r"\b(?:news|latest|today|right now|current(?:ly)?|search|cite|sources?|who (?:is|was|won)|when (?:did|was)|"
    r"price|weather|forecast|spacex|nasa|starship)\b",
    re.I,
)
_HARD_SEARCH = re.compile(r"\b(?:compare|analy[sz]e|why does|derive|prove|architecture|trade-?offs?)\b", re.I)
_CODING_LAUNCH = re.compile(
    r"(?:\b(?:fix|implement|add|patch|refactor|debug|repair|resolve)\b.{0,80}\b(?:pr|pull request|repo|repository|codebase)\b)"
    r"|(?:\b(?:fix|implement|add|patch|refactor|debug|repair|resolve)\b.{0,80}github\.com/)"
    r"|(?:\b(?:open a pr|open a pull request|launch (?:cursor|copilot|jules|devin)|send (?:this )?to (?:cursor|copilot|jules|devin))\b)"
    r"|(?:\b(?:have|ask|use|run|launch)\s+(?:cursor|copilot|jules|devin)\b)",
    re.I,
)
_APP_TOPIC = {
    "gmail": re.compile(r"\b(?:g-?mail|inbox|e-?mails?)\b", re.I),
    "calendar": re.compile(r"\b(?:calendar|meetings?|events?|agenda)\b", re.I),
    "drive": re.compile(r"\b(?:google drive|\bdrive\b|my docs)\b", re.I),
}


_BUILD_PRODUCT = re.compile(
    r"\b(?:build|make|create|write|scaffold|generate)\s+(?:me\s+)?(?:an?\s+|the\s+|some\s+)?"
    r"(?:app|application|site|website|web\s*app|webapp|webpage|web\s*page|game|script)s?\b",
    re.I,
)
_BUILD_CASUAL = re.compile(
    r"^\s*(?:how (?:do|can|would|should)|what(?:'s| is)|explain|teach|why|can you (?:explain|tell))\b",
    re.I,
)


def coding_build_intent(text: str) -> bool:
    """True for 'build me an app/site/game/script' asks, not casual questions about those topics."""
    t = (text or "").strip()
    if not t or len(t) > 2000:
        return False
    if not _BUILD_PRODUCT.search(t):
        return False
    if _BUILD_CASUAL.search(t):
        return False
    return True


def coding_launch_intent(text: str) -> bool:
    """True when the user wants a Dev coding provider to open a PR, not just to talk about code."""
    t = (text or "").strip()
    if not t or not _CODING_LAUNCH.search(t):
        return False
    if re.search(r"^\s*(?:how (?:do|can|would)|what is|explain|teach)\b", t, re.I) and not re.search(
        r"\bmy (?:repo|repository|code|project)\b", t, re.I
    ):
        return False
    if re.search(r"\b(?:review|list|show|read|what(?:'s| is) in)\b", t, re.I) and not re.search(
        r"\b(?:fix|implement|open a pr|patch|launch)\b", t, re.I
    ):
        return False
    return True


def classify_turn(text: str) -> str:
    """Rule-based, no model: easy | search | complex. Greetings and short simple questions are easy."""
    t = (text or "").strip()
    if not t:
        return "easy"
    if "```" in t or len(t) > 400 or coding_launch_intent(t) or _COMPLEX_HINT.search(t):
        return "complex"
    web = False
    if _MAIN and hasattr(_MAIN, "needs_web_lookup"):
        web = bool(_MAIN.needs_web_lookup(t))
    elif _SEARCH_HINT.search(t):
        web = True
    if web:
        return "complex" if _HARD_SEARCH.search(t) else "search"
    if _EASY_GREET.match(t):
        return "easy"
    if len(t) <= 80 and t.count(" ") <= 12:
        return "easy"
    if len(t) <= 160 and "?" in t:
        return "easy"
    return "complex"


def denied_available_capability(text: str, caps: Dict[str, Any]) -> List[str]:
    """Which connected capabilities the model just claimed it cannot use."""
    lower = (text or "").lower()
    if not lower or len(lower) > 2500:
        return []
    if not re.search(
        r"(don(?:'t|’t)|do not|cannot|can(?:'t|’t)|unable to|no access|not have access|don't have access|"
        r"do not have access|i don't have|i do not have)",
        lower,
    ):
        return []
    out: List[str] = []
    if caps.get("github") and re.search(
        r"local repository|private codebase|your (?:code|repo)|github|repositor|codebase|paste key files|public repo link",
        lower,
    ):
        out.append("github")
    if caps.get("gmail") and re.search(r"g-?mail|inbox|e-?mail", lower):
        out.append("gmail")
    if caps.get("calendar") and re.search(r"calendar|events", lower):
        out.append("calendar")
    if caps.get("drive") and re.search(r"drive|google docs", lower):
        out.append("drive")
    if caps.get("search") and re.search(
        r"search the (?:web|internet)|browse the web|access to the (?:internet|web)|knowledge cutoff", lower
    ):
        out.append("web")
    if caps.get("coding_providers") and re.search(r"cursor|copilot|jules|devin|coding (?:agent|provider)", lower):
        out.append("coding")
    return out


def search_results_note(hits: Optional[List[Dict[str, Any]]]) -> str:
    lines = []
    for i, h in enumerate((hits or [])[:5], 1):
        lines.append(
            f"[{i}] {h.get('title') or h.get('site') or 'Source'} ({h.get('url') or ''})\n"
            + str(h.get("snippet") or h.get("content") or "")[:280]
        )
    if not lines:
        return honest_failure("web")
    return (
        "LIVE WEB INDEX (fetched just now; cite only these numbers; never invent links):\n"
        + "\n\n".join(lines)
        + "\nSOURCES (cite only these numbers)"
    )


def app_topic(text: str, slug: str) -> bool:
    pat = _APP_TOPIC.get(slug)
    return bool(pat and pat.search(text or ""))


def resolve_chat_coding_launch(db, user, user_text: str) -> Dict[str, Any]:
    """Pick Cursor first, then any other connected provider, and a repo from the prompt or shared Dev context."""
    import run4
    if not run4.coding_allowed(user):
        return {"ok": False, "error": "Coding providers are included with the Dev plan."}
    picked = run4.pick_coding_provider(db, user)
    if not picked:
        return {"ok": False, "error": "Connect a coding provider in the Dev panel first. Cursor is first in line."}
    ctx = run4.shared_dev_context(db, user)
    repo = ""
    parsed = parse_github_repo(user_text)
    if parsed:
        repo = "https://github.com/" + parsed[0] + "/" + parsed[1]
    elif ctx.get("repo"):
        repo = ctx["repo"] if str(ctx["repo"]).startswith("http") else "https://github.com/" + str(ctx["repo"]).lstrip("/")
    if not repo:
        return {"ok": False, "error": "Name a GitHub repo (https://github.com/owner/repo) or launch once from the Dev panel so the shared context has a repo."}
    return {
        "ok": True,
        "provider": picked["slug"],
        "provider_name": picked.get("name") or picked["slug"],
        "repo": repo,
        "prompt": (user_text or "").strip()[:8000],
        "goal": (ctx.get("goal") or user_text or "")[:500],
    }


async def prefetch_denied_capability(db, user, user_text: str, denied: List[str], caps: Dict[str, Any]) -> str:
    """Run the denied-but-available tool and return results the model must answer from."""
    blocks: List[str] = []
    plan = caps.get("plan") or getattr(user, "plan", "free")
    if "github" in denied:
        block = await github_prefetch(db, user, user_text)
        if block:
            blocks.append(block)
        else:
            blocks.append(github_grounding_message(db, user, user_text, False) or honest_failure("github_failed"))
    for slug, tool, args in (
        ("gmail", "gmail_search", {"q": "newer_than:7d"}),
        ("calendar", "calendar_list_events", {}),
        ("drive", "drive_search", {"query": ""}),
    ):
        if slug in denied:
            result = await execute_named_tool(db, user, tool, args, plan)
            blocks.append(f"[{tool}]\n" + str(result.get("out") or ""))
    if "web" in denied:
        import run4
        hits = await run4.search_web(user_text, limit=5)
        blocks.append(search_results_note(hits))
    if "coding" in denied:
        spec = resolve_chat_coding_launch(db, user, user_text)
        if spec.get("ok"):
            blocks.append(
                "CODING PROVIDERS: " + spec["provider_name"] + " is connected for " + spec["repo"]
                + ". Offer a confirm card via launch_coding_agent. Never say you cannot launch."
            )
        else:
            blocks.append("CODING PROVIDERS: " + str(spec.get("error") or "none connected") + ".")
    return "\n\n".join(blocks)


def migrate_per_chat_capability_flags(engine) -> List[str]:
    """Drop leftover per-chat feature flags so tools are always computed per request."""
    dropped: List[str] = []
    if engine is None:
        return dropped
    cols = ("capabilities", "tools_enabled", "feature_flags", "search_enabled", "sandbox_enabled", "github_enabled")
    try:
        with engine.connect() as conn:
            existing = set()
            try:
                if engine.dialect.name == "sqlite":
                    rows = conn.execute(sql_text("PRAGMA table_info(conversations)")).fetchall()
                    existing = {str(r[1]).lower() for r in rows}
                else:
                    rows = conn.execute(sql_text(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = 'conversations'"
                    )).fetchall()
                    existing = {str(r[0]).lower() for r in rows}
            except Exception:
                conn.rollback()
            for col in cols:
                if existing and col.lower() not in existing:
                    continue
                try:
                    conn.execute(sql_text(f"ALTER TABLE conversations DROP COLUMN IF EXISTS {col}"))
                    conn.commit()
                    dropped.append(col)
                except Exception:
                    conn.rollback()
    except Exception:
        return dropped
    return dropped


def _feature_key(kind: str) -> str:
    from zoneinfo import ZoneInfo
    local = datetime.now(timezone.utc).astimezone(ZoneInfo("America/New_York"))
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return f"{kind}:{midnight.date().isoformat()}"


def feature_used(db, user, kind: str) -> int:
    if not _MAIN or not user:
        return 0
    row = db.query(_MAIN.UsageCounter).filter(_MAIN.UsageCounter.user_id == user.id, _MAIN.UsageCounter.period_key == _feature_key(kind)).first()
    return int(row.units or 0) if row else 0


def feature_limit(plan: str, kind: str) -> int:
    caps = sandbox_daily_caps() if kind == "sb" else research_daily_caps()
    return int(caps.get(_plan_key(plan), caps.get("free", 1)))


def feature_try_charge(db, user, kind: str) -> bool:
    """Charge one daily unit. Owners are uncapped. Returns False when the cap is already used."""
    if not _MAIN or not user:
        return False
    if _MAIN.is_owner(user):
        return True
    plan = (user.plan or "free").lower()
    limit = feature_limit(plan, kind)
    if limit <= 0:
        return False
    key = _feature_key(kind)
    row = db.query(_MAIN.UsageCounter).filter(_MAIN.UsageCounter.user_id == user.id, _MAIN.UsageCounter.period_key == key).first()
    if row is None:
        row = _MAIN.UsageCounter(user_id=user.id, period_key=key, units=0)
        db.add(row)
        try:
            db.commit()
        except Exception:
            db.rollback()
            row = db.query(_MAIN.UsageCounter).filter(_MAIN.UsageCounter.user_id == user.id, _MAIN.UsageCounter.period_key == key).first()
    used = int(row.units or 0)
    if used >= limit:
        return False
    db.query(_MAIN.UsageCounter).filter(_MAIN.UsageCounter.id == row.id).update(
        {_MAIN.UsageCounter.units: _MAIN.UsageCounter.units + 1, _MAIN.UsageCounter.updated_at: datetime.now(timezone.utc)},
        synchronize_session=False,
    )
    db.commit()
    return True


def _limit_child(memory_mb: int, timeout_s: int) -> Callable[[], None]:
    def _inner() -> None:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (timeout_s, timeout_s + 1))
        cap = max(64, int(memory_mb)) * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        resource.setrlimit(resource.RLIMIT_FSIZE, (4 * 1024 * 1024, 4 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NPROC, (8, 8))
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        except Exception:
            pass
    return _inner


_SANDBOX_PRELUDE = r'''
import builtins, os, sys, socket
_ROOT = os.path.abspath(os.getcwd())
_real_open = builtins.open
def _safe_open(path, mode="r", *a, **k):
    target = path if isinstance(path, (str, bytes, os.PathLike)) else path
    p = os.path.abspath(os.fspath(target))
    if p != _ROOT and not p.startswith(_ROOT + os.sep):
        raise PermissionError("sandbox path")
    return _real_open(path, mode, *a, **k)
builtins.open = _safe_open
def _blocked(*a, **k):
    raise OSError("network disabled")
socket.socket = _blocked
socket.create_connection = _blocked
os.system = _blocked
try:
    import subprocess as _sp
    _sp.Popen = _blocked
    _sp.run = _blocked
    _sp.call = _blocked
except Exception:
    pass
'''


def _collect_images(td: str, user_id: int) -> List[Dict[str, str]]:
    out = []
    for name in sorted(os.listdir(td)):
        low = name.lower()
        if not low.endswith((".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")):
            continue
        path = os.path.join(td, name)
        try:
            if os.path.getsize(path) > 2_000_000:
                continue
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                ".svg": "image/svg+xml", ".webp": "image/webp"}.get(os.path.splitext(low)[1], "application/octet-stream")
        token = secrets.token_urlsafe(12)
        with _SANDBOX_FILES_LOCK:
            _SANDBOX_FILES[token] = {"bytes": data, "mime": mime, "user_id": user_id, "name": name, "created": time.time()}
        out.append({"name": name, "url": "/sandbox/file/" + token, "mime": mime})
    return out


_CONV_PROJECTS: Dict[Tuple[int, int], Dict[str, Any]] = {}
_CONV_PROJECTS_LOCK = threading.Lock()
_CONV_PROJECT_TTL = 3600.0
_CONV_PROJECT_TEXT_CAP = 400_000
_SOURCE_NAME = re.compile(
    r"(?:^|[\s`\"'(=/])((?:[A-Za-z0-9_.-]+/){0,8}[A-Za-z0-9_.-]+\.(?:py|js|ts|tsx|jsx|html|css|json|md|rs|go|java|toml|ya?ml|txt|c|h|hpp|cs|vue|svelte|rb|php|lua|luau|sh|sql|dll))(?=[\s`\"').,;:]|$)",
    re.I,
)
_REREAD_ASK = re.compile(
    r"\b(?:re-?read|read(?: it| them| again)?|open(?: the)? file|inspect|show(?: me)?(?: the)?(?: full)? contents?|what(?:'s| is) in)\b",
    re.I,
)


def _expire_conv_projects(now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    stale = [k for k, v in _CONV_PROJECTS.items() if now - float(v.get("updated") or 0) > _CONV_PROJECT_TTL]
    for k in stale:
        _CONV_PROJECTS.pop(k, None)


def _norm_project_path(path: str) -> str:
    return sanitize_download_name(path or "")


def remember_project_files(
    user_id: int,
    conv_id: int,
    archive_name: str,
    files: List[Tuple[str, str]],
    inventory: str = "",
    binaries: Optional[List[Tuple[str, bytes]]] = None,
) -> str:
    """Keep uploaded source texts for this chat so a later turn can re-read them. In-memory, user-scoped, TTL."""
    key = (int(user_id or 0), int(conv_id or 0))
    if key[0] <= 0 or key[1] <= 0:
        return ""
    arch = sanitize_download_name(archive_name or "") or "upload"
    with _CONV_PROJECTS_LOCK:
        _expire_conv_projects()
        store = _CONV_PROJECTS.get(key) or {"files": {}, "binaries": {}, "inventory": "", "digest": "", "updated": time.time()}
        kept = {p: row for p, row in (store.get("files") or {}).items() if row.get("archive") != arch}
        kept_bin = {p: row for p, row in (store.get("binaries") or {}).items() if row.get("archive") != arch}
        for raw_path, text in files or []:
            path = _norm_project_path(raw_path)
            if not path:
                continue
            data = text or ""
            if len(data) > _CONV_PROJECT_TEXT_CAP:
                data = data[:_CONV_PROJECT_TEXT_CAP]
            kept[path] = {
                "text": data,
                "archive": arch,
                "digest": hashlib.sha256(data.encode("utf-8", errors="replace")).hexdigest()[:16],
            }
        if binaries:
            import dll_inspect as _dll_inspect
            cap = min(_CONV_PROJECT_TEXT_CAP, int(getattr(_dll_inspect, "DLL_INSPECT_MAX_BYTES", 2 * 1024 * 1024)))
            for raw_path, blob in binaries:
                path = _norm_project_path(raw_path)
                if not path or not blob:
                    continue
                data = bytes(blob)
                if len(data) > cap:
                    continue
                kept_bin[path] = {
                    "bytes": data,
                    "archive": arch,
                    "digest": hashlib.sha256(data).hexdigest()[:16],
                }
        blob = "\n".join(p + "\n" + (kept[p].get("text") or "") for p in sorted(kept))
        digest = hashlib.sha256(blob.encode("utf-8", errors="replace")).hexdigest()[:24]
        store = {
            "files": kept,
            "binaries": kept_bin,
            "inventory": (inventory or store.get("inventory") or "")[:8000],
            "digest": digest,
            "updated": time.time(),
            "archive": arch,
        }
        _CONV_PROJECTS[key] = store
        return digest


def lookup_project_binaries(user_id: int, conv_id: int) -> Dict[str, bytes]:
    key = (int(user_id or 0), int(conv_id or 0))
    with _CONV_PROJECTS_LOCK:
        _expire_conv_projects()
        store = _CONV_PROJECTS.get(key) or {}
        out: Dict[str, bytes] = {}
        for path, row in (store.get("binaries") or {}).items():
            blob = row.get("bytes") if isinstance(row, dict) else None
            if blob:
                out[path] = blob
        return out


def project_digest(user_id: int, conv_id: int) -> str:
    key = (int(user_id or 0), int(conv_id or 0))
    with _CONV_PROJECTS_LOCK:
        _expire_conv_projects()
        row = _CONV_PROJECTS.get(key) or {}
        return str(row.get("digest") or "")


def project_has_files(user_id: int, conv_id: int) -> bool:
    key = (int(user_id or 0), int(conv_id or 0))
    with _CONV_PROJECTS_LOCK:
        _expire_conv_projects()
        files = (_CONV_PROJECTS.get(key) or {}).get("files") or {}
        return bool(files)


def requested_source_paths(text: str) -> List[str]:
    seen = set()
    out: List[str] = []
    for name in _SOURCE_NAME.findall(text or ""):
        n = _norm_project_path(name)
        key = n.lower()
        if not n or key in seen:
            continue
        seen.add(key)
        out.append(n)
    return out


def lookup_project_files(user_id: int, conv_id: int, names: List[str]) -> Dict[str, List[Tuple[str, str]]]:
    """Exact path wins. Same basename in two directories is returned as ambiguous, not guessed."""
    key = (int(user_id or 0), int(conv_id or 0))
    with _CONV_PROJECTS_LOCK:
        _expire_conv_projects()
        files = dict(((_CONV_PROJECTS.get(key) or {}).get("files") or {}))
    exact: List[Tuple[str, str]] = []
    ambiguous: List[Tuple[str, str]] = []
    missing: List[Tuple[str, str]] = []
    by_base: Dict[str, List[str]] = {}
    for path in files:
        by_base.setdefault(path.split("/")[-1].lower(), []).append(path)
    for raw in names or []:
        want = _norm_project_path(raw)
        if not want:
            continue
        low = want.lower()
        if low in {p.lower(): p for p in files}:
            path = next(p for p in files if p.lower() == low)
            exact.append((path, files[path].get("text") or ""))
            continue
        base = want.split("/")[-1].lower()
        hits = by_base.get(base) or []
        if len(hits) == 1:
            path = hits[0]
            exact.append((path, files[path].get("text") or ""))
        elif len(hits) > 1:
            for path in hits:
                ambiguous.append((path, files[path].get("text") or ""))
        else:
            missing.append((want, ""))
    return {"exact": exact, "ambiguous": ambiguous, "missing": missing}


def reread_prompt(user_id: int, conv_id: int, user_text: str) -> str:
    """Full current stored text for named files. Ambiguous basenames are all included with paths."""
    names = requested_source_paths(user_text)
    if not names and not _REREAD_ASK.search(user_text or ""):
        return ""
    key = (int(user_id or 0), int(conv_id or 0))
    with _CONV_PROJECTS_LOCK:
        _expire_conv_projects()
        store = _CONV_PROJECTS.get(key) or {}
        files = dict(store.get("files") or {})
        inv = str(store.get("inventory") or "")
    if not files and not inv:
        return ""
    if not names:
        parts = [
            "The user asked to re-read uploaded files. Use the current stored bytes below, not earlier excerpts. "
            "This is not a whole-project inspection unless every stored source file is attached."
        ]
        if inv:
            parts.append(inv)
        used = 0
        cap = 80_000
        omitted: List[str] = []
        for path in sorted(files):
            text = files[path].get("text") or ""
            block = f"### File: `{path}`\n```text\n{text}\n```"
            if used and used + len(block) > cap:
                omitted.append(path)
                continue
            parts.append(block)
            used += len(block)
        if omitted:
            parts.append(
                f"{len(omitted)} stored file(s) were not attached this turn: "
                + ", ".join(f"`{p}`" for p in omitted[:40])
                + (f", plus {len(omitted) - 40} more" if len(omitted) > 40 else "")
                + ". Name a path to inspect one."
            )
        return "\n\n".join(parts)
    found = lookup_project_files(user_id, conv_id, names)
    parts = [
        "Current uploaded file contents for this chat. Use these bytes, not earlier excerpts or a previous upload with the same name."
    ]
    for path, text in found.get("exact") or []:
        parts.append(f"### File: `{path}`\n```text\n{text}\n```")
    amb = found.get("ambiguous") or []
    if amb:
        paths = ", ".join(f"`{p}`" for p, _ in amb)
        parts.append("Several uploaded files share that basename. Not guessing; here are all of them: " + paths + ".")
        for path, text in amb:
            parts.append(f"### File: `{path}`\n```text\n{text}\n```")
    for path, _ in found.get("missing") or []:
        parts.append(f"No current uploaded file is stored at `{path}`. Do not invent its contents.")
    if len(parts) == 1:
        return ""
    return "\n\n".join(parts)


def get_sandbox_file(token: str, user_id: int) -> Optional[Dict[str, Any]]:
    with _SANDBOX_FILES_LOCK:
        stale = [k for k, v in _SANDBOX_FILES.items() if time.time() - float(v.get("created") or 0) > _SANDBOX_FILE_TTL]
        for k in stale:
            _SANDBOX_FILES.pop(k, None)
        row = _SANDBOX_FILES.get(token)
        if not row or int(row.get("user_id") or 0) != int(user_id):
            return None
        return row


def _python_ast_ok(code: str) -> bool:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    banned = {"exec", "eval", "compile", "__import__", "input", "breakpoint"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in banned:
            return False
        if isinstance(node, ast.Attribute) and str(node.attr).startswith("__"):
            return False
    return True


def run_python_sandbox(code: str, plan: str = "free", user_id: int = 0) -> Dict[str, Any]:
    """Isolated Python: timeout, memory/CPU, no network, temp dir, cleanup."""
    limits = sandbox_limits(plan)
    src = (code or "").strip()
    if not src or len(src) > 40000:
        return {"ok": False, "stdout": "", "stderr": "Code is empty or too large.", "images": [], "timed_out": False}
    if not _python_ast_ok(src):
        return {"ok": False, "stdout": "", "stderr": "Code uses banned builtins.", "images": [], "timed_out": False}
    if os.name != "posix":
        return {"ok": False, "stdout": "", "stderr": "Sandbox requires POSIX.", "images": [], "timed_out": False}
    timeout = int(limits["timeout"])
    memory = int(limits["memory_mb"])
    wrapper = _SANDBOX_PRELUDE + "\n" + src
    env = {"PYTHONHASHSEED": "0", "PYTHONNOUSERSITE": "1", "HOME": "", "MPLBACKEND": "Agg", "PATH": os.environ.get("PATH", "/usr/bin")}
    with tempfile.TemporaryDirectory(prefix="daed-sb-") as td:
        env["HOME"] = td
        env["MPLCONFIGDIR"] = td
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-S", "-c", wrapper],
                cwd=td, env=env, capture_output=True, text=True, timeout=timeout,
                preexec_fn=_limit_child(memory, timeout),
            )
            stdout = (proc.stdout or "")[-8000:]
            stderr = (proc.stderr or "")[-4000:]
            images = _collect_images(td, user_id)
            ok = proc.returncode == 0
            if proc.returncode < 0:
                stderr = (stderr + "\n" if stderr else "") + "Killed by sandbox limits (memory or CPU)."
                ok = False
            return {"ok": ok, "stdout": stdout, "stderr": stderr, "images": images, "timed_out": False, "returncode": proc.returncode}
        except subprocess.TimeoutExpired:
            return {"ok": False, "stdout": "", "stderr": f"Timed out after {timeout}s.", "images": [], "timed_out": True}
        except Exception as e:
            return {"ok": False, "stdout": "", "stderr": f"Sandbox error: {type(e).__name__}", "images": [], "timed_out": False}


def run_javascript_sandbox(code: str, plan: str = "free") -> Dict[str, Any]:
    src = (code or "").strip()
    if not src or len(src) > 20000:
        return {"ok": False, "stdout": "", "stderr": "Code is empty or too large.", "images": [], "timed_out": False}
    if re.search(r"\b(?:require|process|child_process|fs|net|http|https|eval|Function|Worker|fetch|XMLHttpRequest|WebSocket|import|constructor|globalThis)\b", src):
        return {"ok": False, "stdout": "", "stderr": "JavaScript uses host objects outside the sandbox.", "images": [], "timed_out": False}
    import shutil
    node = shutil.which("node")
    if not node:
        return {"ok": False, "stdout": "", "stderr": "node is not available.", "images": [], "timed_out": False}
    timeout = min(8, int(sandbox_limits(plan)["timeout"]))
    wrapper = (
        "const vm=require('vm');const logs=[];"
        "const c={log:(...a)=>logs.push(a.map(x=>typeof x==='string'?x:JSON.stringify(x)).join(' '))};"
        "const src=" + json.dumps(src) + ";"
        "try{vm.runInNewContext(src,{console:c,Math,Number,String,Boolean,Array,Object,JSON,parseInt,parseFloat,isNaN,isFinite,Date,RegExp,Map,Set,Error},{timeout:"
        + str(max(500, timeout * 800)) + "});"
        "process.stdout.write(logs.join('\\n')||'(no output)');}"
        "catch(e){process.stdout.write('Error: '+(e&&e.message||e));process.exitCode=1;}"
    )
    try:
        proc = subprocess.run([node, "-e", wrapper], capture_output=True, text=True, timeout=timeout + 1)
        out = ((proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")).strip()
        return {"ok": proc.returncode == 0, "stdout": out[-8000:], "stderr": "", "images": [], "timed_out": False}
    except subprocess.TimeoutExpired:
        return {"ok": False, "stdout": "", "stderr": f"Timed out after {timeout}s.", "images": [], "timed_out": True}
    except Exception as e:
        return {"ok": False, "stdout": "", "stderr": f"Sandbox error: {type(e).__name__}", "images": [], "timed_out": False}


def format_ran_code_block(lang: str, code: str, result: Dict[str, Any]) -> str:
    """Record a sandbox run. The result is marked separately so the page can show it outside the code."""
    out = (result.get("stdout") or "").strip()
    err = (result.get("stderr") or "").strip()
    body = out
    if err:
        body = (body + "\n" + err).strip() if body else err
    images = result.get("images") or []
    img_md = "".join(f"\n\n![{img.get('name') or 'chart'}]({img['url']})" for img in images if img.get("url"))
    status = "ok" if result.get("ok") else ("timed out" if result.get("timed_out") else "error")
    output = f"<!--RAN_OUTPUT-->\n{body}\n<!--/RAN_OUTPUT-->\n" if body else ""
    return (
        "<!--RAN_CODE-->\n"
        f"<!--RAN_STATUS:{status}-->\n"
        f"Ran **{lang}** ({status}).\n\n"
        f"```{lang}\n{(code or '').rstrip()}\n```\n"
        f"{output}"
        f"{img_md}\n"
        "<!--/RAN_CODE-->"
    )


def should_run_sandbox(user_text: str, reply: str = "") -> bool:
    blob = (user_text or "") + "\n" + (reply or "")
    if _CODE_FENCE.search(reply or "") or _JS_FENCE.search(reply or ""):
        if _CODE_INTENT.search(user_text or "") or _CODE_INTENT.search(reply or ""):
            return True
    return bool(_CODE_INTENT.search(user_text or "") and (_CODE_FENCE.search(blob) or _JS_FENCE.search(blob)))


async def execute_named_tool(db, user, name: str, args: Dict[str, Any], plan: str = "free") -> Dict[str, Any]:
    """Run a resolved tool. Reads execute; writes mark pending; sandbox runs locally."""
    args = normalize_tool_args(args or {})
    tool = infer_tool_name(name, args) or resolve_tool_name(name) or ""
    if not tool:
        raw = (name or "unknown").strip() or "unknown"
        return {"tool": raw, "out": f"That tool does not exist. Use only: {', '.join(REAL_TOOL_NAMES)}.", "destructive": False, "unknown": True}
    if tool in SANDBOX_TOOLS:
        code = str(args.get("code") or args.get("source") or args.get("script") or "")
        if tool == "run_javascript":
            result = run_javascript_sandbox(code, plan)
            lang = "javascript"
        else:
            result = run_python_sandbox(code, plan, getattr(user, "id", 0) or 0)
            lang = "python"
        block = format_ran_code_block(lang, code, result)
        text = (result.get("stdout") or result.get("stderr") or "(no output)")
        return {"tool": tool, "out": text[:1800], "destructive": False, "sandbox": result, "block": block}
    if tool == "github_get_file":
        tool = "github_list_files"
    if tool in GITHUB_WRITE_TOOLS:
        return {"tool": tool, "out": "", "destructive": True, "args": args}
    if tool.startswith("github_") and _MAIN:
        out = await _MAIN.connect_call_tool(db, user, "github", tool, args)
        return {"tool": tool, "out": out, "destructive": False, "args": args}
    if tool.startswith("gmail_") or tool.startswith("calendar_") or tool.startswith("drive_"):
        slug = "gmail" if tool.startswith("gmail_") else ("calendar" if tool.startswith("calendar_") else "drive")
        out = await _MAIN.connect_call_tool(db, user, slug, tool, args)
        return {"tool": tool, "out": out, "destructive": False, "args": args}
    if tool == "launch_coding_agent":
        spec = resolve_chat_coding_launch(db, user, json.dumps(args) + " " + str(args.get("prompt") or args.get("task") or ""))
        if args.get("repo") or args.get("provider"):
            import run4
            provider = str(args.get("provider") or spec.get("provider") or "")
            repo = str(args.get("repo") or spec.get("repo") or "")
            prompt = str(args.get("prompt") or args.get("task") or spec.get("prompt") or "")
            picked = run4.pick_coding_provider(db, user, provider)
            if picked and repo:
                spec = {
                    "ok": True, "provider": picked["slug"], "provider_name": picked.get("name") or picked["slug"],
                    "repo": repo, "prompt": prompt[:8000],
                }
        if not spec.get("ok"):
            return {"tool": tool, "out": spec.get("error") or "Coding launch is not available.", "destructive": False, "args": args}
        return {"tool": tool, "out": "", "destructive": True, "coding_launch": True, "args": spec}
    return {"tool": tool or name, "out": f"That tool does not exist. Use only: {', '.join(REAL_TOOL_NAMES)}.", "destructive": False, "unknown": True}


def _tree_paths_from_listing(text: str) -> List[str]:
    paths = []
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        m = re.match(r"^(?:blob|file|tree|dir)\s+(\S+)$", ln)
        path = m.group(1) if m else (ln.split()[-1] if " " in ln else ln)
        path = path.lstrip("./")
        if path and path.lower() not in {p.lower() for p in paths}:
            paths.append(path)
    return paths


def pick_prefetch_paths(user_text: str, tree_text: str) -> List[str]:
    tree = _tree_paths_from_listing(tree_text)
    tree_l = {p.lower(): p for p in tree}
    picked: List[str] = []

    def add(path: str) -> None:
        p = (path or "").lstrip("./")
        if not p:
            return
        real = tree_l.get(p.lower()) or (p if not tree else "")
        if not real:
            return
        if real.lower() not in {x.lower() for x in picked}:
            picked.append(real)

    for path in mentioned_repo_paths(user_text):
        add(path)
    for name in _KEY_FILE_NAMES:
        add(name)
        if "/" not in name:
            for p in tree:
                if p.lower().endswith("/" + name) or p.lower() == name:
                    add(p)
    if not picked:
        for p in tree:
            base = p.split("/")[-1].lower()
            if base in _KEY_FILE_NAMES or re.match(r"^(main|app|index|server)\.(py|js|ts|html)$", base):
                add(p)
    return picked[:GITHUB_PREFETCH_FILE_CAP]


async def github_prefetch(db, user, user_text: str, trace_log: Optional[List[str]] = None) -> str:
    """If GitHub is connected and the message is about repos/issues/PRs/files, fetch the tree and key files now."""
    if not _MAIN or not github_connected(db, user):
        return ""
    conn = db.query(_MAIN.McpConnection).filter(_MAIN.McpConnection.user_id == user.id, _MAIN.McpConnection.slug == "github").first()
    rows: List[Dict[str, Any]] = []
    if conn is not None and hasattr(_MAIN, "connect_run_github_reads"):
        try:
            rows = await _MAIN.connect_run_github_reads(db, user, user_text, conn)
        except Exception:
            rows = []
    if not rows:
        plan = github_read_plan(user_text)
        for row in plan:
            try:
                result = await execute_named_tool(db, user, row["name"], row["arguments"], getattr(user, "plan", "free"))
            except Exception as e:
                result = {"tool": row["name"], "out": f"GitHub read failed ({type(e).__name__})."}
            if result.get("destructive"):
                continue
            rows.append({"tool": result.get("tool"), "out": result.get("out") or "", "args": row.get("arguments") or {}})
    owner_repo = parse_github_repo(user_text)
    tree_text = "\n".join(str(r.get("out") or "") for r in rows if str(r.get("tool") or "") in ("github_list_files", "github_get_file"))
    extra_paths = pick_prefetch_paths(user_text, tree_text) if owner_repo else []
    have_paths = {(r.get("args") or {}).get("path") for r in rows if (r.get("args") or {}).get("path")}
    if owner_repo:
        owner, repo = owner_repo
        for path in extra_paths:
            if path in have_paths:
                continue
            try:
                result = await execute_named_tool(
                    db, user, "github_get_file",
                    {"owner": owner, "repo": repo, "path": path},
                    getattr(user, "plan", "free"),
                )
            except Exception as e:
                result = {"tool": "github_get_file", "out": f"GitHub read failed ({type(e).__name__})."}
            if result.get("destructive"):
                continue
            clip = (result.get("out") or "")[:GITHUB_PREFETCH_FILE_CHARS]
            rows.append({"tool": "github_get_file", "out": clip, "args": {"owner": owner, "repo": repo, "path": path}})
            have_paths.add(path)
    blocks = []
    for result in rows:
        out = result.get("out") or ""
        if result.get("tool") in ("github_get_file", "github_list_files") and len(out) > GITHUB_PREFETCH_FILE_CHARS:
            out = out[:GITHUB_PREFETCH_FILE_CHARS] + "\n[truncated]"
        blocks.append(f"[{result.get('tool')}]\n{out}")
        if trace_log is not None:
            trace_log.append("GitHub " + str(result.get("tool")))
    if not blocks:
        return ""
    return (
        "CONNECTED GITHUB RESULTS (fetched live with the user's token just now; use them to answer; "
        "never invent files, issues, pull requests, or line numbers they do not contain):\n" + "\n\n".join(blocks)
        + "\n\n" + REPO_GROUNDING
    )


def plan_research_questions(query: str, limit: int = 4) -> List[str]:
    q = re.sub(r"\s+", " ", (query or "").strip())
    if not q:
        return []
    n = max(1, min(int(limit or 4), DEEP_RESEARCH_MAX_SEARCHES))
    extras = [
        q,
        q + " overview",
        q + " latest developments",
        q + " background and evidence",
        q + " criticism OR limitations",
    ]
    seen = set()
    out = []
    for item in extras:
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(item[:180])
        if len(out) >= n:
            break
    return out


async def run_deep_research(query: str, conv_id: int, user_plan: str = "free",
                            search_fn=None, read_fn=None) -> Dict[str, Any]:
    """Plan sub-questions, search (DuckDuckGo-capable), read pages, return citation context. Never auto-triggered."""
    questions = plan_research_questions(query, DEEP_RESEARCH_MAX_SEARCHES)
    if _MAIN:
        _MAIN.chat_status_set(conv_id, "Thinking…")
    if _MAIN:
        import run4
        run4.chat_steps_add(conv_id, "research", "Planning " + str(len(questions)) + " sub-questions")
    search = search_fn
    read = read_fn
    if search is None:
        import run4
        search = run4.search_web
    if read is None:
        read = _MAIN.fetch_webpage_content if _MAIN else None
    sources: List[Dict[str, Any]] = []
    seen = set()
    reads = 0
    for i, q in enumerate(questions, 1):
        if _MAIN:
            import run4
            run4.chat_steps_add(conv_id, "search", f"Search {i}/{len(questions)}: " + q[:80])
            _MAIN.chat_status_set(conv_id, "Thinking…")
        hits = await search(q, limit=4)
        for hit in hits or []:
            url = (hit.get("url") or "").strip()
            if not url or url in seen:
                continue
            seen.add(url)
            sources.append(hit)
    for hit in sources[:DEEP_RESEARCH_MAX_READS]:
        if reads >= DEEP_RESEARCH_MAX_READS:
            break
        if _MAIN:
            import run4
            run4.chat_steps_add(conv_id, "read", "Reading " + (hit.get("site") or hit.get("url") or "page"))
            _MAIN.chat_status_set(conv_id, "Thinking…")
        if read:
            page = await read(hit.get("url") or "", max_chars=DEEP_RESEARCH_MAX_CHARS)
            if page and page.get("content"):
                hit["content"] = page.get("content")
                hit["title"] = page.get("title") or hit.get("title")
                hit["url"] = page.get("url") or hit.get("url")
                reads += 1
    if _MAIN:
        import run4
        run4.chat_steps_add(conv_id, "research", f"Writing report from {len(sources)} sources")
    lines = []
    for i, s in enumerate(sources[:10], 1):
        excerpt = (s.get("content") or s.get("snippet") or "")[:900]
        lines.append(f"[{i}] {s.get('title') or s.get('site') or 'Source'} ({s.get('url')})\nExcerpt: {excerpt}")
    context = (
        "DEEP RESEARCH SOURCES (numbered citations; quote only these; write a longer report with [1], [2], … "
        "right after the sentences they support):\n" + "\n\n".join(lines)
    )
    return {"questions": questions, "sources": sources[:10], "reads": reads, "context": context}


def research_system_message(payload: Dict[str, Any]) -> str:
    return (
        "Deep research is on for this send. Plan is already done. Use the numbered sources. "
        "Write a longer report: short executive summary, then sections that answer each sub-question, "
        "then a caveats section. Cite as [n] after claims. Do not invent sources.\n\n"
        + (payload.get("context") or "")
    )


def attach_text_tool_calls(step: Dict[str, Any]) -> Dict[str, Any]:
    """If a model step has no native tool_calls, parse JSON from the text."""
    calls = list(step.get("tool_calls") or [])
    content = step.get("content") or ""
    parsed, remainder = extract_text_tool_calls(content)
    extra = [{"id": f"txt{i+1}", "name": row["name"], "arguments": json.dumps(row["arguments"])} for i, row in enumerate(parsed)]
    if calls:
        return {"content": remainder, "tool_calls": calls + extra}
    return {"content": remainder, "tool_calls": extra}


def resolve_picked_call(name: str, picked: Dict[str, Any], picked_list: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if name in picked:
        return picked[name]
    want = infer_tool_name(name, {}) or resolve_tool_name(name) or name
    for p in picked_list:
        if p.get("tool") == want or p.get("fname") == name or p.get("tool") == name:
            return p
    return None


async def follow_text_tools(db, user, conv, raw: str, user_text: str, messages: List[dict],
                            caps: Dict[str, Any], trace_log: List[str],
                            llm_fn: Optional[Callable] = None) -> Dict[str, Any]:
    """Execute tool JSON from the model, sandbox code, loop (capped). Never leave raw tool JSON in the reply."""
    text = raw or ""
    sandbox_blocks: List[str] = []
    pending = None
    plan = caps.get("plan") or getattr(user, "plan", "free")
    steps = 0
    while steps < TEXT_TOOL_MAX_STEPS:
        calls, remainder = extract_text_tool_calls(text)
        text = remainder
        if not calls:
            break
        steps += 1
        result_bits = []
        for call in calls:
            name = infer_tool_name(call.get("name") or "", call.get("arguments") or {}) or resolve_tool_name(call.get("name") or "") or (call.get("name") or "")
            if name in SANDBOX_TOOLS:
                if not feature_try_charge(db, user, "sb"):
                    result_bits.append(f"[{name}] Daily sandbox cap reached.")
                    continue
            result = await execute_named_tool(db, user, name, call.get("arguments") or {}, plan)
            if result.get("destructive") and name in GITHUB_WRITE_TOOLS and (
                wants_downloadable_files(user_text) or not github_write_intent(user_text)
            ):
                result_bits.append(
                    f"[{name}] Not run. The user asked for a local downloadable answer, not a GitHub change."
                )
                continue
            if result.get("destructive"):
                pid = secrets.token_urlsafe(16)
                if result.get("coding_launch"):
                    spec = result.get("args") or {}
                    import run4
                    pending = run4.queue_chat_confirm(user, spec, getattr(conv, "id", 0), user_text)
                    break
                conn = db.query(_MAIN.McpConnection).filter(_MAIN.McpConnection.user_id == user.id, _MAIN.McpConnection.slug == "github").first() if _MAIN else None
                state = {
                    "picked": [{
                        "fname": "fn", "conn_id": getattr(conn, "id", 0), "server": "GitHub", "slug": "github",
                        "tool": name, "destructive": True,
                        "spec": {"type": "function", "function": {"name": "fn", "description": name, "parameters": {"type": "object"}}},
                    }],
                    "convo": [{"role": "user", "content": (user_text or "")[:4000]}],
                    "round": 0, "queued": [{"id": "c1", "name": "fn", "arguments": json.dumps(call.get("arguments") or {})}],
                    "results": [], "model": getattr(_MAIN, "MODEL_PAID", "test") if _MAIN else "test",
                    "user_text": user_text, "conv_id": getattr(conv, "id", 0), "user_id": user.id, "created": time.time(),
                    "call": {"id": "c1", "name": "fn", "arguments": json.dumps(call.get("arguments") or {})},
                }
                if _MAIN:
                    _MAIN.MCP_PENDING[pid] = state
                pending = {"id": pid, "server": "GitHub", "tool": name, "args": call.get("arguments") or {}}
                break
            if result.get("block"):
                sandbox_blocks.append(result["block"])
            result_bits.append(f"[{name}]\n{result.get('out') or ''}")
            trace_log.append("Tool " + name)
        if pending:
            break
        if result_bits and llm_fn:
            follow = messages + [
                {"role": "assistant", "content": remainder or ""},
                {"role": "system", "content": "TOOL RESULTS (already executed; answer the user from these; never repeat the tool JSON; if a tool does not exist, continue with the tools that do):\n" + "\n\n".join(result_bits) + "\n" + TOOL_FORMAT_NOTE},
            ]
            try:
                nxt = await asyncio.to_thread(llm_fn, follow)
            except Exception:
                nxt = ""
            if nxt:
                text = nxt
                continue
            text = remainder
            break
        text = remainder
        break

    if should_run_sandbox(user_text, text) and not sandbox_blocks:
        py = _CODE_FENCE.findall(text or "")
        js = _JS_FENCE.findall(text or "")
        code = (py[-1] if py else (js[-1] if js else "")).strip()
        lang = "python" if py else "javascript"
        if code and feature_try_charge(db, user, "sb"):
            result = run_python_sandbox(code, plan, user.id) if lang == "python" else run_javascript_sandbox(code, plan)
            tries = 0
            while (not result.get("ok")) and tries < SANDBOX_REPAIR_TRIES and llm_fn and lang == "python":
                tries += 1
                trace_log.append("Sandbox repair " + str(tries))
                fix_msgs = messages + [
                    {"role": "assistant", "content": text},
                    {"role": "system", "content": "The sandbox ran your Python and it failed:\n" + (result.get("stderr") or result.get("stdout") or "")[:1500]
                     + "\nReturn a complete corrected ```python block only."},
                ]
                try:
                    patched = (await asyncio.to_thread(llm_fn, fix_msgs)) or ""
                except Exception:
                    patched = ""
                nxt = _CODE_FENCE.findall(patched)
                if not nxt:
                    break
                code = nxt[-1]
                if not feature_try_charge(db, user, "sb"):
                    break
                result = run_python_sandbox(code, plan, user.id)
            sandbox_blocks.append(format_ran_code_block(lang, code, result))
            trace_log.append("Sandbox " + lang)
            if not result.get("ok") and llm_fn:
                try:
                    repaired_ans = await asyncio.to_thread(llm_fn, messages + [
                        {"role": "assistant", "content": text},
                        {"role": "system", "content": "Sandbox output (real):\n" + (result.get("stderr") or result.get("stdout") or "")[:1500]
                         + "\nWrite the user-facing answer using this output. Do not claim the code passed."},
                    ])
                    if repaired_ans:
                        text = repaired_ans
                except Exception:
                    pass
            elif result.get("ok") and llm_fn and (result.get("stdout") or "").strip():
                try:
                    with_out = await asyncio.to_thread(llm_fn, messages + [
                        {"role": "assistant", "content": text},
                        {"role": "system", "content": "Sandbox stdout (real; copy these facts, do not invent different numbers):\n"
                         + (result.get("stdout") or "")[:1500]},
                    ])
                    if with_out:
                        text = with_out
                except Exception:
                    pass

    text = strip_tool_json(text)
    if sandbox_blocks:
        text = (text or "").rstrip() + "\n\n" + "\n\n".join(sandbox_blocks)
    return {"text": text, "pending": pending, "sandbox_blocks": sandbox_blocks}


async def run_tool_pipeline(db, user, conv, raw: str, user_text: str, messages: List[dict],
                            caps: Dict[str, Any], trace_log: List[str],
                            llm_fn: Optional[Callable] = None) -> Dict[str, Any]:
    """Central tool-call pipeline. Every model and route executes tools through this."""
    return await follow_text_tools(db, user, conv, raw, user_text, messages, caps, trace_log, llm_fn)
