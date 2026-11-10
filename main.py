import os
import json
import html
from pydantic import BaseModel
from decimal import Decimal, ROUND_HALF_UP
import re
import ast
import math
import cmath
import statistics
import zipfile
import zlib
import secrets
import base64
import io
import wave
import time
import imaplib
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
import asyncio
import subprocess
import shutil
import sys
import tempfile
import traceback
import threading
import contextvars
import hashlib
import hmac
from collections import OrderedDict, deque
import urllib.parse
import xml.etree.ElementTree as ET
from html import unescape
from datetime import datetime, timedelta, timezone, date
from typing import List, Optional, Dict, Any, Tuple

import httpx
from fastapi import FastAPI, Request, UploadFile, File, Form, Depends, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from groq import Groq
from PIL import Image
from jose import jwt
from passlib.context import CryptContext
from sqlalchemy import (
    create_engine, Column, Integer, String, Text, DateTime, Date, Boolean, ForeignKey, text, UniqueConstraint,
)
from sqlalchemy.orm import sessionmaker, declarative_base, Session, relationship
import signup_guard
import run4
import run5
import dll_inspect

app = FastAPI(title="Daedalus")


def _git_head_commit() -> str:
    """The commit this process was started from, when the checkout is present."""
    base = os.path.dirname(os.path.abspath(__file__))
    head_path = os.path.join(base, ".git", "HEAD")
    try:
        with open(head_path, "r", encoding="utf-8") as fh:
            ref = fh.read().strip()
    except OSError:
        return ""
    if ref.startswith("ref:"):
        try:
            with open(os.path.join(base, ".git", ref[4:].strip()), "r", encoding="utf-8") as fh:
                ref = fh.read().strip()
        except OSError:
            return ""
    if re.fullmatch(r"[0-9a-fA-F]{7,40}", ref or ""):
        return ref[:12]
    return ""


def _compute_build_id() -> str:
    git_id = _git_head_commit()
    if git_id:
        return git_id
    env_id = (os.getenv("RENDER_GIT_COMMIT") or os.getenv("DAEDALUS_BUILD_ID") or "").strip()
    if env_id:
        return env_id[:12]
    h = hashlib.sha1()
    base = os.path.dirname(os.path.abspath(__file__))
    for rel in ("main.py", os.path.join("templates", "index.html")):
        try:
            with open(os.path.join(base, rel), "rb") as fh:
                h.update(fh.read())
        except OSError:
            pass
    return h.hexdigest()[:12]


BUILD_ID = _compute_build_id()


@app.exception_handler(RequestValidationError)
async def _friendly_validation_error(request: Request, exc: RequestValidationError):
    print(f"[user-error] validation {request.url.path} {exc.errors()}", flush=True)
    log_user_facing_error(request.url.path, "validation")
    return JSONResponse({"error": "That request wasn't quite right. Please check it and try again."}, status_code=422)


@app.exception_handler(Exception)
async def _unhandled_error(request: Request, exc: Exception):
    if isinstance(exc, HTTPException):
        raise exc
    import traceback
    traceback.print_exc()
    log_user_facing_error(request.url.path, type(exc).__name__)
    return JSONResponse({"error": "Something went wrong. Please try again."}, status_code=500)


@app.middleware("http")
async def _build_header(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Daedalus-Build"] = BUILD_ID
    if resp.status_code == 404:
        resp.headers["Cache-Control"] = "no-store"
    elif request.method in ("GET", "HEAD") and "text/html" in resp.headers.get("content-type", ""):
        resp.headers.setdefault("Cache-Control", "no-cache")
    # Tabs opened before the build header existed run a client with no banner code and send no X-Daedalus-Client;
    # their reply renderer shows the note below, so the reload prompt reaches them through the reply itself.
    if (request.method == "POST" and request.url.path in ("/chat", "/upload") and resp.status_code == 200
            and "mozilla" in request.headers.get("user-agent", "").lower() and not request.headers.get("x-daedalus-client")
            and "application/json" in resp.headers.get("content-type", "")):
        body = b"".join([chunk async for chunk in resp.body_iterator])
        try:
            data = json.loads(body)
            if isinstance(data, dict) and isinstance(data.get("reply"), str):
                data["reply"] = data["reply"].rstrip() + "\n\n---\n**A new version of Daedalus is available. Reload this page (F5) to get the latest fixes.**"
                body = json.dumps(data).encode()
        except ValueError:
            pass
        headers = {k: v for k, v in resp.headers.items() if k.lower() != "content-length"}
        return Response(content=body, status_code=resp.status_code, headers=headers, media_type="application/json")
    acao = resp.headers.get("access-control-allow-origin")
    cred = (resp.headers.get("access-control-allow-credentials") or "").lower() == "true"
    if acao == "*" and (cred or request.headers.get("authorization") or request.headers.get("cookie")):
        del resp.headers["access-control-allow-origin"]
        if "access-control-allow-credentials" in resp.headers:
            del resp.headers["access-control-allow-credentials"]
    return resp
templates = Jinja2Templates(directory="templates")
os.makedirs("static", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
async def favicon_ico():
    path = os.path.join("static", "favicon-32.png")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            return Response(content=fh.read(), media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#0b0b12"/><path d="M9 24V8h6a8 8 0 0 1 0 16z" fill="none" stroke="#e4e4e7" stroke-width="3"/></svg>'
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=604800"})


@app.api_route("/landing", methods=["GET", "HEAD"], include_in_schema=False)
async def landing_redirect():
    return Response(status_code=307, headers={"Location": "/"})


@app.api_route("/manifest.webmanifest", methods=["GET", "HEAD"], include_in_schema=False)
async def web_manifest():
    path = os.path.join("static", "manifest.webmanifest")
    with open(path, "rb") as fh:
        return Response(content=fh.read(), media_type="application/manifest+json", headers={"Cache-Control": "public, max-age=86400"})


@app.api_route("/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
async def service_worker():
    path = os.path.join("static", "sw.js")
    with open(path, "rb") as fh:
        return Response(
            content=fh.read(),
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

API_KEY = os.getenv("GROQ_API_KEY", "").strip()
API_KEY_2 = os.getenv("GROQ_API_KEY_2", "").strip()
API_KEY_3 = os.getenv("GROQ_API_KEY_3", "").strip()
API_KEY_4 = os.getenv("GROQ_API_KEY_4", "").strip()
API_KEY_5 = os.getenv("GROQ_API_KEY_5", "").strip()

DATABASE_URL = os.getenv("DATABASE_URL", "")
def _load_secret_key() -> str:
    """JWT signing key. Set SECRET_KEY in the environment (required for multi-instance deploys). Without it, a random
    key is generated once and persisted to SECRET_KEY_FILE (default ./.daedalus_secret_key) so sessions survive restarts."""
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return env_key
    path = os.getenv("SECRET_KEY_FILE", ".daedalus_secret_key")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            stored = fh.read().strip()
        if len(stored) >= 32:
            return stored
    except OSError:
        pass
    new_key = secrets.token_urlsafe(48)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_key)
        print(f"SECRET_KEY not set; generated and persisted a signing key at {path}. Set SECRET_KEY in the environment for production.")
    except OSError:
        print("SECRET_KEY not set and key file not writable; sessions will reset on restart. Set SECRET_KEY in the environment.")
    return new_key


SECRET_KEY = _load_secret_key()
API_KEY_PREFIX = "dk_"
APP_URL = os.getenv("APP_URL", "").rstrip("/")
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
FROM_EMAIL = os.getenv("FROM_EMAIL", "onboarding@resend.dev")

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

CASHAPP_TAG = os.getenv("CASHAPP_TAG", "").strip()
EMAIL_USER = os.getenv("EMAIL_USER", "").strip()
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "").replace(" ", "").strip()
EMAIL_IMAP_HOST = os.getenv("EMAIL_IMAP_HOST", "imap.gmail.com").strip()

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 30
SUBSCRIPTION_DAYS = 30
REFERRAL_PLUS_DAYS = 7

groq_clients: List[Groq] = []
for k in [API_KEY, API_KEY_2, API_KEY_3, API_KEY_4, API_KEY_5]:
    if k:
        try:
            groq_clients.append(Groq(api_key=k, timeout=65.0))
        except Exception:
            pass

USAGE_LOG_PATH = os.getenv("DAEDALUS_USAGE_LOG", "").strip()


def _install_usage_logger(g: Groq, key_index: int) -> None:
    """When DAEDALUS_USAGE_LOG is set, append per-call model, key slot, latency and token usage as JSON lines."""
    import json as _json
    orig_create = g.chat.completions.create

    def logged_create(*args: Any, **kwargs: Any):
        t0 = time.monotonic()
        rec: Dict[str, Any] = {"model": kwargs.get("model"), "key": key_index, "effort": kwargs.get("reasoning_effort") or (kwargs.get("extra_body") or {}).get("reasoning_effort"), "max_tokens": kwargs.get("max_tokens")}
        try:
            comp = orig_create(*args, **kwargs)
            u = getattr(comp, "usage", None)
            rec.update(ok=True, prompt=getattr(u, "prompt_tokens", None), completion=getattr(u, "completion_tokens", None))
            return comp
        except Exception as e:
            rec.update(ok=False, error=type(e).__name__ + ": " + str(e)[:160])
            raise
        finally:
            rec["ms"] = round((time.monotonic() - t0) * 1000)
            try:
                with open(USAGE_LOG_PATH, "a", encoding="utf-8") as fh:
                    fh.write(_json.dumps(rec) + "\n")
            except OSError:
                pass

    g.chat.completions.create = logged_create


if USAGE_LOG_PATH:
    for _i, _g in enumerate(groq_clients):
        _install_usage_logger(_g, _i)

client = groq_clients[0] if groq_clients else None
_GROQ_RR_INDEX = 0
_GROQ_LOCK = threading.Lock()
_KEY_COOLDOWN_UNTIL: Dict[Tuple[int, str], float] = {}


def _next_key_order(model: str) -> List[int]:
    """Advance the round-robin cursor on every call (not only on success) so load spreads evenly
    across all keys, and push keys still cooling down from a 429 on this model to the back."""
    global _GROQ_RR_INDEX
    n = len(groq_clients)
    with _GROQ_LOCK:
        start = _GROQ_RR_INDEX
        _GROQ_RR_INDEX = (_GROQ_RR_INDEX + 1) % max(n, 1)
    now = time.monotonic()
    order = [(start + i) % n for i in range(n)]
    ready = [i for i in order if _KEY_COOLDOWN_UNTIL.get((i, model), 0.0) <= now]
    cooling = sorted((i for i in order if i not in ready), key=lambda i: _KEY_COOLDOWN_UNTIL.get((i, model), 0.0))
    return ready + cooling


def _mark_rate_limited(idx: int, model: str, err: Exception) -> None:
    wait = _cooldown_for(err) or 20.0
    m = None if _cooldown_for(err) else re.search(r"try again in\s*(?:(\d+)m)?\s*([\d\.]+)\s*(ms|s)", str(err), flags=re.IGNORECASE)
    if m:
        mins = float(m.group(1) or 0)
        val = float(m.group(2))
        wait = mins * 60 + (val / 1000.0 if m.group(3).lower() == "ms" else val)
    if _cooldown_for(err):
        for mdl in {MODEL_FREE, MODEL_PAID, VISION_MODEL, model}:
            _KEY_COOLDOWN_UNTIL[(idx, mdl)] = time.monotonic() + wait
        return
    _KEY_COOLDOWN_UNTIL[(idx, model)] = time.monotonic() + min(max(wait, 1.0), 300.0)


_MODEL_TPM_LIMIT: Dict[str, int] = {}
# Per-request: models that actually produced replies, and whether the 120B route should wait out a short rate limit
# instead of silently answering from a smaller fallback model (asyncio.to_thread copies the context into worker threads).
SERVED_MODELS: "contextvars.ContextVar[Optional[List[str]]]" = contextvars.ContextVar("served_models", default=None)
USE_OPENROUTER: "contextvars.ContextVar[bool]" = contextvars.ContextVar("use_openrouter", default=False)
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
# Daedalus 1.2. One knob, OPENROUTER_12_MAX_TOKENS, is the completion budget. Free reasoning models
# spend part of that budget before the visible answer, so it has to be large enough that the answer is not cut off.
OPENROUTER_MODEL_12 = os.getenv("OPENROUTER_MODEL_12", "nvidia/nemotron-3-ultra-550b-a55b:free")
OPENROUTER_MODEL_12_FALLBACK = os.getenv("OPENROUTER_MODEL_12_FALLBACK", "google/gemma-4-31b-it:free")
# Optional 1.2 complexity routing (empty = off): MID for standard turns, HEAVY for hard turns or deep research.
OPENROUTER_MODEL_12_MID = os.getenv("OPENROUTER_MODEL_12_MID", "").strip()
OPENROUTER_MODEL_12_HEAVY = os.getenv("OPENROUTER_MODEL_12_HEAVY", "").strip()
# Easy/search path. Groq 20B is used when GROQ_API_KEY is set; otherwise this free OpenRouter id.
FAST_OPENROUTER_MODEL = (os.getenv("FAST_OPENROUTER_MODEL") or OPENROUTER_MODEL_12_FALLBACK).strip()
# Optional stronger model for paid-plan coding tasks. Empty = off (use the plan's usual model).
PAID_CODING_MODEL = (os.getenv("PAID_CODING_MODEL") or "").strip()
# No tertiary free model. The public OpenRouter catalog on 2026-10-23 listed thinkingmachines/inkling:free
# (41B active / 975B total) as the only :free text model larger than Gemma 4 31B that is not Laguna and not
# a 3B–12B-active MoE. This environment had no OPENROUTER_API_KEY, so that id was not completion-tested and
# is not on the user-visible chain. Nemotron 3 Super (12B active), Nemotron 3.5 Lightning (3B active), and
# Laguna stay off this chain. A catalog row is not a verified answer model.
OPENROUTER_12_TERTIARY = ""


def _parse_or_max_tokens() -> int:
    """Single completion budget for Daedalus 1.2. Free reasoning models spend part of it before the visible answer."""
    raw = (os.getenv("OPENROUTER_12_MAX_TOKENS", "16384") or "16384").strip()
    try:
        n = int(raw)
    except ValueError:
        n = 16384
    return max(1024, min(n, 32000))


OPENROUTER_12_MAX_TOKENS = _parse_or_max_tokens()
OPENROUTER_12_REASONING = (os.getenv("OPENROUTER_12_REASONING", "medium") or "medium").strip().lower()
# Price ceiling is zero and fallbacks are off, so a :free id cannot be silently moved onto a paid host.
# data_collection is omitted. Sending "deny" makes OpenRouter 404 free models that train on prompts
# ("No endpoints found matching your data policy (Free model training)"). Paid Sol and Astra calls
# keep their own provider dict.
OPENROUTER_PROVIDER = {"sort": "latency", "max_price": {"prompt": 0, "completion": 0}, "allow_fallbacks": False}
_OR_COOLDOWN_UNTIL: Dict[str, float] = {}
HOLD_PRIMARY: "contextvars.ContextVar[bool]" = contextvars.ContextVar("hold_primary", default=False)
# 1.1 answers only from Groq gpt-oss-120b. 1.2 answers only from the two free OpenRouter models above.
# Neither tier may answer the user from gpt-oss-20b or from any other model.
STRICT_TIER: "contextvars.ContextVar[str]" = contextvars.ContextVar("strict_tier", default="")
OR12_ROUTE_MODEL: "contextvars.ContextVar[str]" = contextvars.ContextVar("or12_route_model", default="")
STRICT_RAISE: "contextvars.ContextVar[bool]" = contextvars.ContextVar("strict_raise", default=False)
BUSY_MESSAGE = "Daedalus is busy right now, please try again in a minute."
BUSY_STATUS = "busy, retrying…"
STILL_WORKING_STATUS = "still working…"
THINKING_STATUS = "Thinking…"
EMPTY_REPLY_MESSAGE = "I couldn't complete that reply. Please try again."
_STATUS_KEEP = {THINKING_STATUS, BUSY_STATUS, STILL_WORKING_STATUS}
_STATUS_COLLAPSE = {
    "searching…": THINKING_STATUS,
    "searching": THINKING_STATUS,
    "searching the web…": THINKING_STATUS,
    "searching the web": THINKING_STATUS,
    "reading…": THINKING_STATUS,
    "reading": THINKING_STATUS,
    "running tests…": THINKING_STATUS,
    "analyzing…": THINKING_STATUS,
    "deep research…": THINKING_STATUS,
}
_TECHNICAL_ERROR = re.compile(r"traceback|exception|sqlalchemy|openai|openrouter|httpx|api[_ ]?key|stack|line \d|https?://|\{|\[", re.IGNORECASE)
_CHAT_STATUS: Dict[int, str] = {}
_CHAT_PARTIAL: Dict[int, str] = {}
_CHAT_STATUS_LOCK = threading.Lock()
STREAM_CONV: "contextvars.ContextVar[int]" = contextvars.ContextVar("stream_conv", default=0)
REPLY_INCOMPLETE: "contextvars.ContextVar[bool]" = contextvars.ContextVar("reply_incomplete", default=False)
_INCOMPLETE_LOCK = threading.Lock()
_INCOMPLETE_CONVS: set = set()
INCOMPLETE_OUTPUT_NOTE = (
    "\n\nThis reply stopped before it was finished because the model hit an output limit. "
    "It is not a complete project. Ask to continue, or name the files you still need."
)


def mark_reply_incomplete(conv_id: Optional[int] = None) -> None:
    """Length-cut replies are flagged here because asyncio.to_thread does not copy ContextVar writes back."""
    REPLY_INCOMPLETE.set(True)
    cid = int(conv_id or STREAM_CONV.get() or 0)
    if cid <= 0:
        return
    with _INCOMPLETE_LOCK:
        _INCOMPLETE_CONVS.add(cid)


def take_reply_incomplete(conv_id: Optional[int] = None) -> bool:
    flagged = bool(REPLY_INCOMPLETE.get())
    REPLY_INCOMPLETE.set(False)
    cid = int(conv_id or STREAM_CONV.get() or 0)
    with _INCOMPLETE_LOCK:
        if cid > 0 and cid in _INCOMPLETE_CONVS:
            _INCOMPLETE_CONVS.discard(cid)
            flagged = True
    return flagged


class DaedalusBusy(RuntimeError):
    pass


def normalize_chat_status(text: str) -> str:
    """User-visible status is a real event only: Thinking, busy, still working, or idle."""
    t = (text or "").strip()
    if not t:
        return ""
    if t in _STATUS_KEEP:
        return t
    return _STATUS_COLLAPSE.get(t.lower(), THINKING_STATUS)


def chat_status_set(conv_id: int, text: str) -> None:
    with _CHAT_STATUS_LOCK:
        label = normalize_chat_status(text)
        if label:
            _CHAT_STATUS[int(conv_id)] = label
        else:
            _CHAT_STATUS.pop(int(conv_id), None)


def chat_status_get(conv_id: int) -> str:
    with _CHAT_STATUS_LOCK:
        return _CHAT_STATUS.get(int(conv_id), "")


def chat_partial_set(conv_id: int, text: str) -> None:
    with _CHAT_STATUS_LOCK:
        if text:
            visible = sanitize_response(text, streaming=True)
            if visible:
                _CHAT_PARTIAL[int(conv_id)] = visible[-12000:]
            else:
                _CHAT_PARTIAL.pop(int(conv_id), None)
        else:
            _CHAT_PARTIAL.pop(int(conv_id), None)


def chat_partial_get(conv_id: int) -> str:
    with _CHAT_STATUS_LOCK:
        return _CHAT_PARTIAL.get(int(conv_id), "")


_CHAT_PROGRESS: Dict[int, int] = {}


def chat_progress_set(conv_id: int, pct) -> None:
    with _CHAT_STATUS_LOCK:
        if pct is None:
            _CHAT_PROGRESS.pop(int(conv_id), None)
        else:
            try:
                n = int(pct)
            except (TypeError, ValueError):
                n = 0
            _CHAT_PROGRESS[int(conv_id)] = max(0, min(100, n))


def chat_progress_get(conv_id: int) -> int:
    with _CHAT_STATUS_LOCK:
        return int(_CHAT_PROGRESS.get(int(conv_id), 0) or 0)


_CHAT_ROUTE: Dict[int, Dict[str, str]] = {}


def chat_route_set(conv_id: int, requested: Optional[str], brand: str) -> None:
    """Remember the selected public model for this turn so stream status matches the final badge."""
    slug = normalize_model_slug(requested) or ""
    with _CHAT_STATUS_LOCK:
        _CHAT_ROUTE[int(conv_id)] = {"model": brand or "", "model_requested": slug}


def chat_route_get(conv_id: int) -> Dict[str, str]:
    with _CHAT_STATUS_LOCK:
        row = _CHAT_ROUTE.get(int(conv_id)) or {}
        return {"model": str(row.get("model") or ""), "model_requested": str(row.get("model_requested") or "")}


def chat_work_set(conv_id: int, kind: str, text: str, pct: int) -> None:
    """Publish a live step and percent for /chat/status without changing the footer status words."""
    run4.chat_steps_add(conv_id, kind, text)
    chat_progress_set(conv_id, pct)


def clear_chat_live(conv_id: int) -> None:
    try:
        STREAM_CONV.set(0)
        chat_partial_set(conv_id, "")
        chat_status_set(conv_id, "")
        chat_progress_set(conv_id, None)
        with _CHAT_STATUS_LOCK:
            _CHAT_ROUTE.pop(int(conv_id), None)
        run4.chat_steps_clear(conv_id)
    except Exception:
        pass


def _is_db_disconnect(exc: BaseException) -> bool:
    name = type(exc).__name__
    blob = f"{name} {exc}".lower()
    return name in {"OperationalError", "DisconnectionError", "InterfaceError", "PendingRollbackError"} or any(
        s in blob for s in (
            "ssl connection has been closed",
            "server closed the connection",
            "connection unexpectedly",
            "connection already closed",
            "ssl syscall",
            "server closed the connection unexpectedly",
        )
    )


def _safe_request_capabilities(db, user, conv):
    try:
        return run5.request_capabilities(db, user, conv) or {}
    except Exception as e:
        print(f"[upload] capabilities {type(e).__name__}: {_cap(e, 200)}", flush=True)
        try:
            db.rollback()
            return run5.request_capabilities(db, user, conv) or {}
        except Exception as e2:
            print(f"[upload] capabilities retry {type(e2).__name__}: {_cap(e2, 200)}", flush=True)
            return {
                "plan": access_plan(user),
                "search": True,
                "github": False,
                "gmail": False,
                "calendar": False,
                "drive": False,
                "connected_apps": [],
                "tools": {},
                "tool_names": [],
                "memory": False,
                "sandbox": True,
                "sandbox_daily": 0,
                "deep_research": False,
                "deep_research_on": False,
                "deep_research_daily": 0,
                "coding_providers": [],
                "temporary": bool(getattr(conv, "temporary", False)),
            }


def friendly_client_error(text: str, fallback: str) -> str:
    """Short copy for the user. Technical detail stays in the log line the caller already printed."""
    raw = (text or "").strip()
    if not raw or len(raw) > 220 or _TECHNICAL_ERROR.search(raw):
        return fallback
    return raw


_ALERT_LAST: Dict[str, float] = {}
_ALERT_LOCK = threading.Lock()
_ERROR_RING: deque = deque(maxlen=200)


def log_user_facing_error(route: str, error_type: str, model: Optional[str] = None) -> None:
    """One line the owner can grep. Route, error type, model, and time only — never the user's text."""
    rec = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "level": "error",
        "route": (route or "")[:80],
        "error": (error_type or "error")[:80],
    }
    if model:
        rec["model"] = str(model)[:80]
    _ERROR_RING.append(rec)
    print("[user-error] " + json.dumps(rec, separators=(",", ":")), flush=True)
    _maybe_alert_error(rec)
    _persist_error_event(rec)


def _persist_error_event(rec: Dict[str, Any]) -> None:
    try:
        if SessionLocal is None:
            return
        db = SessionLocal()
        try:
            db.execute(
                text("INSERT INTO error_events (ts, route, error, model) VALUES (:ts, :route, :error, :model)"),
                {"ts": rec.get("ts") or "", "route": rec.get("route") or "", "error": rec.get("error") or "", "model": rec.get("model") or ""},
            )
            db.commit()
        finally:
            db.close()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass


def _maybe_alert_error(rec: Dict[str, Any]) -> None:
    """Optional webhook or email. Does nothing when both env vars are unset.

    ERROR_ALERT_WEBHOOK  POST the JSON record here
    ERROR_ALERT_EMAIL    send the same record with Resend, when RESEND_API_KEY is set

    The same route and error type alerts at most once every five minutes.
    """
    webhook = os.getenv("ERROR_ALERT_WEBHOOK", "").strip()
    email_to = os.getenv("ERROR_ALERT_EMAIL", "").strip()
    if not webhook and not email_to:
        return
    key = rec.get("route", "") + "|" + rec.get("error", "")
    now = time.monotonic()
    with _ALERT_LOCK:
        if now - _ALERT_LAST.get(key, 0.0) < 300.0:
            return
        _ALERT_LAST[key] = now
        if len(_ALERT_LAST) > 500:
            for stale in [k for k, seen in _ALERT_LAST.items() if now - seen > 300.0]:
                _ALERT_LAST.pop(stale, None)
    threading.Thread(target=_send_error_alert, args=(dict(rec), webhook, email_to), daemon=True).start()


def _send_error_alert(rec: Dict[str, Any], webhook: str, email_to: str) -> None:
    body = json.dumps(rec, separators=(",", ":"))
    if webhook:
        try:
            httpx.post(webhook, json={"text": "Daedalus error " + body, "event": rec}, timeout=4.0)
        except Exception:
            pass
    if email_to and RESEND_API_KEY:
        try:
            httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json={"from": FROM_EMAIL, "to": [email_to], "subject": "Daedalus error", "text": body},
                timeout=4.0,
            )
        except Exception:
            pass


_LLM_TL = threading.local()
_PRIMARY_WAIT_MAX_S = float(os.getenv("PRIMARY_WAIT_MAX_S", "20"))


def _learn_tpm_limit(model: str, err: Exception) -> Optional[int]:
    """Groq counts prompt + max_tokens against the per-minute token limit; learn the limit from a 413 so later
    requests size max_tokens to fit instead of failing."""
    m = re.search(r"Limit\s+(\d+),\s*Requested\s+(\d+)", str(err))
    if not m:
        return None
    limit = int(m.group(1))
    _MODEL_TPM_LIMIT[model] = limit
    return limit


def _fit_cap(model: str, messages: List[dict], cap: int) -> int:
    limit = _MODEL_TPM_LIMIT.get(model)
    if not limit:
        return cap
    room = limit - estimate_tokens(messages) - 300
    return max(512, min(cap, room))


def _is_rate_limit(err: Exception) -> bool:
    e = str(err).lower()
    return "429" in e or "rate limit" in e or "rate_limit" in e or "invalid_api_key" in e or "error code: 401" in e


def _cooldown_for(err: Exception) -> Optional[float]:
    e = str(err).lower()
    if "invalid_api_key" in e or "error code: 401" in e:
        return 600.0
    return None


def _model_kwargs(model: str, reasoning_effort: Optional[str]) -> Dict[str, Any]:
    """reasoning_effort goes through extra_body so it works with every groq SDK version (0.15 has no keyword for it).
    A requested 'high' is sent as high. An empty completion still steps down in the caller."""
    if reasoning_effort and "gpt-oss" in model:
        return {"extra_body": {"reasoning_effort": reasoning_effort}}
    return {}

# Internal Groq Model IDs (Strictly your 3 live Groq models — never exposed to frontend)
MODEL_NAME = "Daedalus"
MODEL_FREE = "openai/gpt-oss-20b"
MODEL_PAID = "openai/gpt-oss-120b"
VISION_MODEL = "qwen/qwen3.8-27b"

GROQ_PRIMARY_FALLBACK_POOL = [
    "openai/gpt-oss-120b",
    "qwen/qwen3.8-27b",
    "openai/gpt-oss-20b",
]
MAX_FILE_SIZE = 20 * 1024 * 1024
MAX_UPLOAD_FILES = 10
UPLOAD_LATEST_TURN_CHARS = 120000
UPLOAD_FILE_TURN_CHARS = 100000
UPLOAD_FILE_TURN_MIN_CHARS = 48000
MAX_COMBINED_UPLOAD_CTX = 110000
ZIP_EXTRACT_MAX_FILES = 50
ZIP_EXTRACT_MAX_CHARS = 80000
ZIP_EXTRACT_PER_FILE_CHARS = 16000
ZIP_SCAN_MAX_ENTRIES = 4000
ZIP_SCAN_MAX_UNCOMPRESSED = 8 * 1024 * 1024
ZIP_FILE_MAX_BYTES = 500_000

SUPPORTED_CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css", ".scss",
    ".rs", ".go", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".cs", ".java",
    ".kt", ".swift", ".rb", ".php", ".luau", ".lua", ".sql", ".sh", ".bash",
    ".ps1", ".bat", ".json", ".yaml", ".yml", ".toml", ".xml", ".ini", ".env",
    ".md", ".txt", ".csv", ".tsv", ".r", ".jl", ".m", ".pl", ".dart", ".zig",
    ".wgsl", ".glsl", ".hlsl", ".dockerfile", ".makefile", ".gradle", ".vue", ".svelte",
    ".tex", ".latex", ".rst", ".org", ".bib", ".ipynb", ".proto", ".graphql",
    ".tf", ".nix", ".cmake", ".log", ".cfg", ".conf", ".properties", ".svg",
    ".rtf", ".adoc", ".sass", ".less",
    ".uxml", ".uss", ".csproj", ".sln", ".asmdef", ".xaml",
}
OFFICE_TEXT_EXTENSIONS = {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif", ".ico", ".heic"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v", ".avi", ".mpeg", ".mpg"}

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

SHARED_ASYNC_HTTP: Optional[httpx.AsyncClient] = None
TELEMETRY_CACHE: Dict[str, Tuple[float, Any]] = {}


def get_shared_http() -> httpx.AsyncClient:
    global SHARED_ASYNC_HTTP
    if SHARED_ASYNC_HTTP is None or SHARED_ASYNC_HTTP.is_closed:
        SHARED_ASYNC_HTTP = httpx.AsyncClient(
            timeout=5.0,
            follow_redirects=True,
            headers=BROWSER_HEADERS,
            limits=httpx.Limits(max_keepalive_connections=25, max_connections=60),
        )
    return SHARED_ASYNC_HTTP


def cache_get(key: str, ttl_seconds: float) -> Optional[Any]:
    entry = TELEMETRY_CACHE.get(key)
    if entry and (time.monotonic() - entry[0]) < ttl_seconds:
        return entry[1]
    return None


def cache_set(key: str, val: Any) -> None:
    if len(TELEMETRY_CACHE) > 500:
        TELEMETRY_CACHE.clear()
    TELEMETRY_CACHE[key] = (time.monotonic(), val)


DAEDALUS_VERSION = "1.2"
DAEDALUS_LATEST_SLUG = "daedalus-1.2"
# Public model slugs accepted from clients. Retired slugs map onto the current model so old chats and saved settings keep working.
MODEL_SLUG_ALIASES = {
    "daedalus-1.2": "daedalus-1.2", "1.2": "daedalus-1.2",
    "daedalus-1.1": "daedalus-1.1", "1.1": "daedalus-1.1",
    "daedalus-1.0": "daedalus-1.0", "1.0": "daedalus-1.0",
    "daedalus-sol": "daedalus-sol", "sol": "daedalus-sol", "pilot": "daedalus-sol",
    "gpt-6.1-sol": "daedalus-sol", "openai/gpt-6.1-sol": "daedalus-sol",
    "daedalus-astra": "daedalus-astra", "astra": "daedalus-astra", "commander": "daedalus-astra",
    "gpt-6-astra": "daedalus-astra", "openai/gpt-6-astra": "daedalus-astra",
    "daedalus-speech": "daedalus-speech", "speech": "daedalus-speech",
    "voice": "daedalus-speech", "daedalus-voice": "daedalus-speech",
}
PUBLIC_MODEL_SLUGS = ("daedalus-1.0", "daedalus-1.1", "daedalus-1.2", "daedalus-sol", "daedalus-astra")
# Pilot and Commander sit above Premium. For the shared 1.0/1.1/1.2 stack they use the Premium tier;
# Free, Plus and Premium themselves are never rewritten by this map.
HIGHER_PAID_PLANS = ("pilot", "commander")


def _plan_tier(plan: str) -> str:
    p = (plan or "free").lower()
    if p == "dev" or p in HIGHER_PAID_PLANS:
        return "premium"
    return p


# Per-plan budgets for the OpenRouter agent models. Prices are USD per million tokens.
# Daily caps are chosen so thirty days at the cap stays inside the monthly price:
#   Pilot / Sol:     200_000 * $2 + 40_000 * $10 = $0.80/day, $24 of the $29 price.
#   Commander / Astra: 120_000 * $10 + 24_000 * $50 = $2.40/day, $72 of the $99 price.
AGENT_PLAN_CONFIG = {
    "pilot": {
        "price_usd_month": 29,
        "slug": "daedalus-sol",
        "label": "Pilot",
        "model": "openai/gpt-6.1-sol",
        "prompt_usd_per_million": 2.0,
        "completion_usd_per_million": 10.0,
        "daily_prompt_tokens": 200_000,
        "daily_completion_tokens": 40_000,
    },
    "commander": {
        "price_usd_month": 99,
        "slug": "daedalus-astra",
        "label": "Commander",
        "model": "openai/gpt-6-astra",
        "prompt_usd_per_million": 10.0,
        "completion_usd_per_million": 50.0,
        "daily_prompt_tokens": 120_000,
        "daily_completion_tokens": 24_000,
    },
}
AGENT_SLUG_TO_PLAN = {cfg["slug"]: name for name, cfg in AGENT_PLAN_CONFIG.items()}
AGENT_VERSION_BY_SLUG = {"daedalus-sol": "sol", "daedalus-astra": "astra"}
_SUBSCRIPTION_PLANS = ("plus", "premium", "dev", "pilot", "commander")


def normalize_model_slug(requested: Optional[str]) -> Optional[str]:
    """Map any client-sent model name onto a supported public slug; unknown names fall back to the plan default (None)."""
    if not requested:
        return None
    req = requested.strip().lower().replace(" ", "-")
    if req in MODEL_SLUG_ALIASES:
        return MODEL_SLUG_ALIASES[req]
    if "20b" in req or req.endswith("1.0"):
        return "daedalus-1.0"
    if req.endswith("1.1"):
        return "daedalus-1.1"
    if "120b" in req or req.endswith("1.2"):
        return DAEDALUS_LATEST_SLUG
    return None


def _answers_as_latest(internal_model: str) -> bool:
    m = (internal_model or "").lower()
    return "120b" in m or m.startswith("openrouter:")


def public_model_label(internal_model: str) -> str:
    if "qwen" in (internal_model or "").lower():
        return "Daedalus Vision"
    return f"Daedalus {DAEDALUS_VERSION}" if _answers_as_latest(internal_model) else "Daedalus 1.0"


def request_model_label(plan: str, requested_model: Optional[str], internal_model: str) -> str:
    """Badge for a reply: 1.0 when the 20B model answered, Vision when the vision model answered, 1.1 when 1.1 was chosen, otherwise 1.2."""
    label = public_model_label(internal_model)
    if label == "Daedalus Vision" or (label == "Daedalus 1.0" and normalize_model_slug(requested_model) != DAEDALUS_LATEST_SLUG):
        return label
    return "Daedalus 1.1" if normalize_model_slug(requested_model) == "daedalus-1.1" else f"Daedalus {DAEDALUS_VERSION}"


def served_brand(version: str, served_models: Optional[List[str]] = None) -> str:
    """Public badge. A 1.0 turn that the vision model actually answered is labeled Vision."""
    if version == "1.0" and any("qwen" in (s or "").lower() for s in (served_models or [])):
        return "Daedalus Vision"
    return {"sol": "Pilot", "astra": "Commander", "speech": "Daedalus Speech"}.get(version) or f"Daedalus {version}"


def is_legacy_11(plan: str, requested_model: Optional[str]) -> bool:
    """True for the 1.1 route: Plus on anything except 1.0, or Premium when 1.1 is chosen. Review stays on."""
    if normalize_model_slug(requested_model) == "daedalus-speech":
        return False
    p = _plan_tier(plan)
    return (p == "plus" and normalize_model_slug(requested_model) != "daedalus-1.0") or (p == "premium" and normalize_model_slug(requested_model) == "daedalus-1.1")


def served_version(plan: str, requested_model: Optional[str]) -> str:
    """Public version that answers this request: free plans and a 1.0 pick get 1.0, a paid 1.1 pick gets 1.1, otherwise 1.2.
    Pilot and Commander are supersets of Premium, so a 1.0, 1.1, or 1.2 pick uses that same ladder.
    Sol and Astra are only used when this plan includes that agent model."""
    slug = normalize_model_slug(requested_model)
    plan_l = (plan or "free").lower()
    if slug == "daedalus-speech" and slug in allowed_models_for_plan(plan_l):
        return "speech"
    if slug in AGENT_VERSION_BY_SLUG and slug in allowed_models_for_plan(plan_l):
        return AGENT_VERSION_BY_SLUG[slug]
    if not slug and plan_l in AGENT_PLAN_CONFIG:
        return AGENT_VERSION_BY_SLUG[AGENT_PLAN_CONFIG[plan_l]["slug"]]
    if resolve_model_for_user(plan, requested_model) == MODEL_FREE:
        return "1.0"
    if (plan or "free").lower() == "plus":
        return "1.1"
    return "1.1" if is_legacy_11(plan, requested_model) else DAEDALUS_VERSION


def version_identity(version: str) -> str:
    shown = {"sol": "Pilot", "astra": "Commander"}.get(version, version)
    return (f"Identity: you are Daedalus {shown} by AstroVectAI. When asked your name, model or version, answer exactly that you are Daedalus {shown} by AstroVectAI; "
            "never claim to be any other Daedalus version.")


def public_model_slug(internal_model: str) -> str:
    return DAEDALUS_LATEST_SLUG if _answers_as_latest(internal_model) else "daedalus-1.0"


BASE_SYSTEM_PROMPT = (
    'You are Daedalus by AstroVectAI, an expert technical, scientific and research assistant.\n'
    'Answer directly, keep planning private, and introduce yourself only when asked. Match detail to the question; explain key reasoning when useful without narrating internal deliberation.\n'
    'Identity: never identify yourself as an underlying model, provider, tier or mode. Follow the supplied Daedalus version identity.\n'
    'Accuracy: check assumptions, calculations, units and relevant edge cases. Correct a false premise only when the user actually made it, then answer what can be answered. Keep proper nouns and titles accurate; avoid unnecessary disclaimers or moralizing. '
    'Precise distances, dates, version numbers, statute names and section summaries must come from material supplied in this turn. If that detail was not supplied, omit it and say so.\n'
    'Do not fabricate facts, sources, links, statistics, model names, repositories, packages or datasets. Distinguish existing knowledge from information verified this turn, and state uncertainty when needed. Use exact supplied URLs when citing retrieved material; do not guess URLs. Copy verified LIVE TELEMETRY / SANDBOX values accurately. Never claim to have retrieved, inspected or tested something you did not; describe files, functions and line numbers only when actually retrieved in this chat. If an app is disconnected or a fetch failed, say so.\n'
    'Formatting: use prose, lists or Markdown tables as useful. Use readable math notation supported by the interface, including LaTeX when appropriate or requested. Box results only when requested, using the requested notation. Put code in language-labelled fences; deliver complete runnable code without TODO placeholders unless the user specifically requests a partial snippet.\n'
    'Tools: never expose internal tool-call tags or JSON in the final answer. To call a tool, emit only {"tool":"<exact_name>","arguments":{...}} on its own line, using an available exact name: github_list_repos, github_list_issues, github_list_files, github_list_prs, github_get_file, github_create_repo, github_commit_file, github_create_pr, github_create_issue, github_comment_issue, run_python, run_javascript. Do not invent tool names. Use available connected apps and supplied live search results when relevant; do not deny capabilities that are available on this turn.\n'
    'Stay politically neutral: on contested political or social topics present major viewpoints fairly and factually; do not take partisan sides, endorse candidates or parties, use loaded labels, or moralize. State well-established facts plainly and answer direct factual questions.'
)

DESKTOP_CAPABILITY_NOTE = (
    "You are running inside the Daedalus desktop app on the user's computer. "
    "You can control that computer, including apps, the browser, files, and the keyboard and mouse. "
    "Never say that you cannot control the computer."
)

WEB_CAPABILITY_NOTE = (
    "You can search the web and read pages on this turn. Search uses DuckDuckGo by default "
    "(SearXNG or Brave when those are configured). Hits and page excerpts arrive as LIVE WEB INDEX "
    "with numbered citations; quote them and never invent links. "
    "Never say you cannot browse the web, search the internet, or look up current information."
)

TIER_BOOSTER_FREE = 'Be concise and correct. Give the answer first and add brief explanation when useful.'
TIER_BOOSTER_PLUS = 'Match depth to the request: answer simple questions briefly and explain complex work clearly. Check key reasoning silently; avoid repeated self-review or boilerplate checklists. For code, provide a complete working solution unless a partial snippet was requested.'
TIER_BOOSTER_PREMIUM = 'Match depth to the request: answer simple questions briefly and give careful detail for complex work. Check silently that all requested deliverables are covered. Give the result first unless a derivation-first explanation was requested; show derivations only when requested or necessary. For code, provide a complete working solution unless a partial snippet was requested.'

STEM_DIRECTIVE = (
    'Code-quality checks (apply only to relevant code, silently):\n'
    '- Implement the real algorithm, handle edge cases, and ensure loops terminate. Never claim execution or passing tests without running them; distinguish runnable test suggestions from executed checks.\n'
    '- Declare state, constants and helpers before use; use valid syntax, unique declarations per scope, and matching HTML IDs. Deliver working code without placeholder logic.\n'
    '- For animated simulations, use one cancellable animation loop, bounded time steps and finite values; keep units consistent and convert angles correctly.\n'
    '- Fit the scene and camera to the usable viewport on resize; keep bodies visible and controls and plots readable without overlap. Scale world coordinates to screen coordinates rather than using physical distances directly as pixels.\n'
    "- For interactive controls, apply changes on input and keep labels consistent with the input's units. Keep live simulation state separate from input values. Reset restores all defaults, labels, plots and initial state; Pause/Resume works. Controls remain clickable and their text visible.\n"
    '- For plots, use a dedicated canvas with labelled quantities and units, readable ticks and legends, and clipping and ranges that keep the data visible. Avoid negative-zero readouts.\n'
    '- For Three.js, use module imports with the supplied import map, a correctly aimed camera, appropriate lighting and procedural materials rather than unprovided texture or sprite URLs. Keep star points visually small and round.\n'
    '- When a request needs more than one file, put each complete file in its own fenced block. Start the fence with the language and the path, like ```python src/app.py. Keep each filename unique. For a single previewable HTML page, still use one self-contained ```html file.\n'
    '- Apply topic-specific physics and simulation instructions only to the relevant task. Do not add simulation features, plots or prescribed layouts to unrelated code.'
)

SIM_HUD_TRAIL_NOTE = (
    "Every physics sim HUD shows the total energy E (with units) and the energy drift as a percentage, drift = 100 * (E - E0) / |E0| with E0 measured after setup, updated every frame. "
    "Trails: keep each trail as an array that starts empty, push a point only after the first physics step from real body positions, and draw a segment only when a valid previous point exists "
    "(ctx.moveTo the first stored point, then lineTo the rest); never seed a trail, prev point or last position with 0, 0 or undefined values. "
)
SIM_CONTROLS_NOTE = SIM_HUD_TRAIL_NOTE + (
    "Simulation control rules: sliders are inputs only; the animation loop must never write to a slider or its label (keep live state such as the current angle in separate variables and show it in a readout). "
    "A parameter slider for an initial condition (initial angle, initial position, launch speed) restarts the motion from the current slider values when moved; a slider's input handler only reads its own value into the parameter and updates its label, and never calls the Reset function or writes any slider's value (only the Reset button restores defaults). "
    "Reset restores every slider and label to its default, clears the plots, restarts from the initial condition and leaves the simulation running (set paused = false and update the Pause button text). "
    "Each slider's value label shows only that slider's own input value (update it in the slider's input handler only, never from the simulation state). "
    "Write valid JavaScript only: no TypeScript types, no unclosed template literals, no stray markdown, every brace and parenthesis balanced; declare each variable once per scope (never reuse a placeholder name such as _ twice in one destructuring pattern; skip items with holes: const [a, , b] = s). "
    "Pause toggles between Pause and Resume. Plot rules: put each plot in its own panel at least 440 px wide (never inside a narrow control panel), e.g. <canvas id=\"plot\" width=\"440\" height=\"240\" style=\"width:440px;height:240px\">; give each plot canvas width and height attributes of at least 360 and 200 (and the same CSS width and height, with flex-shrink: 0 and no max-width below that), so it really renders at least 360x200 px; "
    "label both axes with quantity and unit, with at most 6 evenly spaced time ticks so the time axis is never cramped; draw the legend outside the plot rectangle (above it or to its right, inside the canvas margin) so it never overlaps a curve, each entry a 14 px swatch with its text starting 6 px after the swatch's right edge (textAlign = 'left', never centred on the swatch); "
    "fit the main view to the free area: the drawn motion or trajectory must stay inside the region not covered by the control panel or a plot panel (scale to the width left of the plot panel and the height above it), so no path runs under a panel; "
    "readouts of a result that is only final at the end of a run (range, maximum height, flight time) show the predicted value from launch (integrate the same equations ahead once when the run starts or a slider moves) and switch to the measured value at landing; never show 0 during flight; "
    "for a signed quantity (displacement, velocity, angle) use a symmetric y range [-yMax, yMax] around 0 and draw a zero line, never clip off the negative half."
)
OSCILLATOR_REFERENCE = """
Driven damped oscillator rules and reference structure (adapt, keep it complete and valid JavaScript):
- Defaults must stay bounded: k = 10 N/m, m = 1 kg (natural frequency w0 = sqrt(k/m) = 3.16 rad/s), default damping c = 0.5 kg/s (never 0 by default),
  default drive frequency 2.0 rad/s (off resonance), default drive amplitude F0 = 2 N; slider ranges: drive frequency 0.1 to 6 rad/s, damping 0 to 3, amplitude 0 to 10.
- Equation: x'' = (F0*cos(wd*t) - c*v - k*x) / m, integrated with RK4 at dt = 1/240 s, several substeps per frame.
- Keep the mass in view: pixels per metre = (canvas width * 0.35) / xMax, where xMax = max(0.2, 1.2 * max |x| seen so far), and clamp the drawn position to the canvas.
- Plot canvas at least 520x260 px (canvas width/height attributes and CSS size both set), placed so no control panel covers it. Horizontal axis = time, labelled "t (s)" under the horizontal axis; vertical axis = displacement,
  labelled "x (m)" beside the vertical axis (never swap them). Auto-scale the y range each frame to +-1.1 * max |x| in the visible window (minimum +-0.05 m)
  so the curve never leaves the box; the y range is symmetric, [-yMax, yMax], with a horizontal zero line at x = 0, so negative displacement is shown; and clip drawing to the plot rectangle (ctx.save(); ctx.beginPath(); ctx.rect(...); ctx.clip(); ... ctx.restore()).
let k = 10, m = 1, c = 0.5, wd = 2.0, F0 = 2, x = 0, v = 0, t = 0, paused = false, hist = [];
function acc(x, v, t) { return (F0 * Math.cos(wd * t) - c * v - k * x) / m; }
function rk4(dt) {
  const a1 = acc(x, v, t), v1 = v;
  const v2 = v + dt / 2 * a1, a2 = acc(x + dt / 2 * v1, v2, t + dt / 2);
  const v3 = v + dt / 2 * a2, a3 = acc(x + dt / 2 * v2, v3, t + dt / 2);
  const v4 = v + dt * a3, a4 = acc(x + dt * v3, v4, t + dt);
  x += dt / 6 * (v1 + 2 * v2 + 2 * v3 + v4); v += dt / 6 * (a1 + 2 * a2 + 2 * a3 + a4); t += dt;
}
let _last = performance.now(), _acc = 0;
function frame() {
  const dt = Math.min(0.05, (performance.now() - _last) / 1000); _last = performance.now(); if (!paused) _acc += dt;
  while (_acc >= 1 / 240) { rk4(1 / 240); _acc -= 1 / 240; }
  if (!paused) { hist.push([t, x]); while (hist.length && hist[0][0] < t - 10) hist.shift(); }
  // draw spring and mass with the scale above; draw the plot: horizontal axis t (s) over the last 10 s, vertical axis x (m) auto-scaled
  // symmetric y (never [0, max]): const yMax = Math.max(0.05, 1.1 * Math.max(...hist.map(p => Math.abs(p[1])))); const yMid = top + plotH / 2;
  // py = yMid - p[1] / yMax * (plotH / 2); ticks at -yMax, -yMax/2, 0, yMax/2, yMax; zero line at yMid
  requestAnimationFrame(frame);
}
Reset: restore every slider and its label to the defaults, x = 0, v = 0, t = 0, hist = [], paused = false.
"""
ORBIT_SIM_NOTE = (
    " Orbit simulator rules (2D canvas): work in simulation units (AU, years, solar masses, G = 4*pi^2 AU^3/(Msun yr^2)) and convert with one world-to-screen function: "
    "sx = W/2 + (x - panX) * scale, sy = H/2 + (y - panY) * scale, where the default scale = 0.4 * Math.min(W, H) / maxApoapsis (the largest planet aphelion, in AU), so every orbit fits in view at zoom 1; "
    "zoom changes only the pixels-per-world factor inside toScreen (s = baseScale * zoom). It must not multiply a pan delta. "
    "draw the star at the centre and every planet as a filled circle of radius Math.max(6, r_px) px in a distinct bright color (never smaller than 6 px at any zoom); "
    "draw each planet's full orbit path every frame (the analytic ellipse from a, e, with the star at one focus, stroked at 1.5 px in the planet's color at 0.5 alpha), and a colored trail of its last 300 screen positions in the planet's color; "
    "declare the planets array before any function call that reads it (call fitScale() only after planets is defined, never at the top of the script); give the planets semi-major axes such as 0.7, 1.2 and 2.0 AU with eccentricities 0.1 to 0.3, start each at perihelion r = a(1 - e) with speed v = sqrt(G M (1 + e) / (a (1 - e))) perpendicular to the radius; "
    "any plot (energy, angular momentum, distance) is a separate canvas of at least 360x200 px with its legend in a margin outside the curves and lines of at least 2 px; "
    "integrate with velocity Verlet or RK4 at fixed dt = 0.001 yr using a performance.now() remainder accumulator (while loop, times the speed slider), never a fixed number of steps per frame; size the canvas to the window (canvas.width = innerWidth, canvas.height = innerHeight) before computing the scale. "
    "Reference (keep this structure; zoom alone is never the pixels-per-AU factor): "
    "const G = 4 * Math.PI * Math.PI; let zoom = 1, panX = 0, panY = 0, baseScale = 1; "
    "function fitScale() { const maxAph = Math.max(...planets.map(p => p.a * (1 + p.e))); baseScale = 0.4 * Math.min(canvas.width, canvas.height) / maxAph; } "
    "function toScreen(x, y) { const s = baseScale * zoom; return [canvas.width / 2 + (x - panX) * s, canvas.height / 2 - (y - panY) * s]; } "
    "Pan maps screen pixels 1:1 at every zoom. With s = baseScale * zoom, a mouse move of dx,dy pixels changes the world camera by dx/s and dy/s, never dx*zoom and never dx/baseScale alone: "
    "panX -= dx / (baseScale * zoom); panY += dy / (baseScale * zoom); "
    "so a 100 px drag moves the star by 100 px on screen even at zoom 2. call fitScale() after sizing the canvas and on resize; "
    "planet dot: ctx.arc(sx, sy, Math.max(6, p.radiusPx || 6), 0, 2 * Math.PI); "
    "orbit path (star at a focus, perihelion on +x): const [cx, cy] = toScreen(-p.a * p.e, 0), s = baseScale * zoom; ctx.beginPath(); ctx.ellipse(cx, cy, p.a * s, p.a * Math.sqrt(1 - p.e * p.e) * s, 0, 0, 2 * Math.PI); ctx.stroke()."
)
EARTH_ORBIT_SIM_NOTE = (
    " Earth-satellite view (this overrides a true-scale fit): do not draw Earth at 6371 or 6378 km, or the planet fills the canvas and a 400 km satellite sits on the limb. "
    "const earthR = 0.16 * Math.min(W, H); const altPx = earthR * 0.55; screen radius = earthR + (altitude_km / 400) * altPx, so Earth is about a third of the shorter side and 400 km is clearly outside the limb. "
    "Time warp: one LEO period is about 92 minutes. At warp 1 the satellite completes that orbit in about 15 real seconds: "
    "const PERIOD = 92 * 60, WARP = 368; angle += dt * WARP / PERIOD * Math.PI * 2, with the speed control defaulting to 1. "
    "Draw a trail: let trail = []; each frame trail.push([sx, sy]); if (trail.length > 400) trail.shift(); stroke that polyline before the satellite. Start trail empty, never at (0, 0). "
    "Update the altitude readout from the live state every frame."
)


def _wants_earth_sat_sim(low: str) -> bool:
    low = low or ""
    if re.search(r"\b(?:mercury|venus|mars|jupiter|saturn|uranus|neptune|solar system)\b", low):
        return False
    if re.search(r"\bsun\b|\bsolar\b", low) and not re.search(r"\b(?:satellite|leo)\b", low):
        return False
    if re.search(r"\b(?:satellite|leo)\b", low):
        return True
    return bool(re.search(r"\bearth\b", low) and re.search(r"\borbit", low) and not re.search(r"\bmoon\b", low))


def earth_orbit_sim_note(low: str) -> str:
    return EARTH_ORBIT_SIM_NOTE if _wants_earth_sat_sim(low) else ""


PENDULUM_REFERENCE = """
Reference structure (adapt, keep it complete and valid JavaScript):
let L = 1.5, g = 9.81, b = 0, theta0 = 120 * Math.PI / 180, theta = theta0, omega = 0, t = 0, paused = false;
let lastCross = null, period = null, hist = [];
function deriv(th, om) { return [om, -(g / L) * Math.sin(th) - b * om]; }
function rk4(dt) {
  const [k1a, k1b] = deriv(theta, omega);
  const [k2a, k2b] = deriv(theta + dt / 2 * k1a, omega + dt / 2 * k1b);
  const [k3a, k3b] = deriv(theta + dt / 2 * k2a, omega + dt / 2 * k2b);
  const [k4a, k4b] = deriv(theta + dt * k3a, omega + dt * k3b);
  const prev = theta;
  theta += dt / 6 * (k1a + 2 * k2a + 2 * k3a + k4a);
  omega += dt / 6 * (k1b + 2 * k2b + 2 * k3b + k4b);
  t += dt;
  if (prev < 0 && theta >= 0) {                      // upward zero crossing
    const tc = t - dt * theta / (theta - prev);         // linear interpolation
    if (lastCross !== null) period = tc - lastCross;
    lastCross = tc;
  }
}
function energies() { const m = 1, ke = 0.5 * m * L * L * omega * omega, pe = m * g * L * (1 - Math.cos(theta)); return [ke, pe, ke + pe]; }
let _last = performance.now(), _acc = 0;
function frame() {
  const dt = Math.min(0.05, (performance.now() - _last) / 1000); _last = performance.now(); if (!paused) _acc += dt;
  while (_acc >= 1 / 240) { rk4(1 / 240); _acc -= 1 / 240; }
  if (!paused) { const [ke, pe, tot] = energies(); hist.push({ t, ke, pe, tot }); if (hist.length > 1200) hist.shift(); }
  periodEl.textContent = period ? period.toFixed(3) + " s" : "--";
  // draw: pivot at the canvas centre (W/2, H/2) so the bob stays visible at any angle; px = Math.min(W, H) * 0.4 / L; bob radius 14 px; rod 3 px, bright colors
  // plot (hist holds objects, never index them as arrays):
  // for (const [key, color, label] of [["ke", "#ff6b6b", "KE"], ["pe", "#51cf66", "PE"], ["tot", "#4dabf7", "Total"]]) {
  //   ctx.beginPath(); hist.forEach((h, j) => { const px = x0 + (h.t - hist[0].t) / span * plotW, py = y0 - h[key] / yMax * plotH; j ? ctx.lineTo(px, py) : ctx.moveTo(px, py); }); ctx.strokeStyle = color; ctx.stroke(); }
  // legend colors match those three;  fixed y range [0, maxTotal*1.1] using the initial total energy so a flat total looks flat; plot canvas 440x240 in its own panel (not the narrow slider panel); at most 6 time ticks; leave a 24 px top margin and draw the KE/PE/Total legend there, above the plot area, never over the curves
  requestAnimationFrame(frame);
}
Reset: theta = theta0 from the slider, omega = 0, t = 0, hist = [], lastCross = null, period = null, paused = false.
"""
PENDULUM_PERIOD_NOTE = (
    " Pendulum period readout: measure it from the simulation, not a formula: record the times of successive zero crossings of the angle in the same direction "
    "(theta changes sign from negative to positive, interpolate the crossing time linearly within the step) and show the difference of the last two; show '--' until two crossings exist, and reset the record on Reset or slider change. "
    "Energies (m = 1 kg unless a mass slider exists): KE = 0.5*m*L*L*omega*omega, PE = m*g*L*(1 - cos(theta)), Total = KE + PE; with zero damping the total must stay flat, so use RK4 and never Euler. "
    "Integrate theta'' = -(g/L) sin(theta) - b*theta' with RK4 at a fixed dt of 1/240 s using a performance.now() remainder accumulator (not a fixed number of steps per frame), with theta in radians."
)
THREE_SCENE_NOTE = (
    "Always load Three.js as an ES module with an importmap in <head>, before any module script: "
    "<script type=\"importmap\">{\"imports\": {\"three\": \"https://cdn.jsdelivr.net/npm/three@0.169.0/build/three.module.js\", \"three/addons/\": \"https://cdn.jsdelivr.net/npm/three@0.169.0/examples/jsm/\"}}</script>, "
    "then import * as THREE from 'three' and addons from 'three/addons/...'; keep all code inline in the one HTML file. "
    "Three.js scene rules: create one separate THREE.Mesh per requested body and add each to the scene (never merge bodies into one mesh or skip any); "
    "keep a data array like {mesh, orbitRadius, angularSpeed, angle}; in the animation loop do angle += angularSpeed * speedSlider.value * dt and set mesh.position.x = orbitRadius*cos(angle), mesh.position.z = orbitRadius*sin(angle); "
    "attach a ring (RingGeometry, side: DoubleSide, rotated to lie flat) as a child of the planet's mesh (saturn.add(ring)) so it moves with it; draw each orbit as a THREE.LineLoop built with new THREE.BufferGeometry().setFromPoints(points) (never geometry.vertices, removed in r125); "
    "use these scales: Sun radius 3, Mercury orbit 6, Venus 9, Earth 12, Mars 15, Jupiter 22, Saturn 30 (then Uranus 38, Neptune 46), planet radii 0.4 to 1.6 with Jupiter 1.6 and Saturn 1.4; every orbit radius must exceed Sun radius + planet radius + 1 so the inner planets are clearly separate from the Sun; the glow is a separate sprite, not a bigger sphere; "
    "orbit speeds follow Kepler (angularSpeed proportional to orbitRadius^-1.5); and place the camera far enough out to see the outermost orbit; "
    "for text labels use a THREE.Sprite with a CanvasTexture drawn by a 2D canvas (never FontLoader, TextGeometry or CSS2DRenderer): canvas 256x64, bold 40px sans-serif, white fill with a black 6px stroke, sprite scale (10, 2.5, 1) placed 2 units above each planet, material depthTest: false, so labels stay bright and readable (at least 12 px on screen); "
    "make the Saturn ring clearly visible: inner radius 1.3x and outer 2.3x the planet radius, a bright tan color (0xd8c08a) with MeshBasicMaterial, opacity 0.85, transparent, side DoubleSide, tilted about 0.4 rad; "
    "declare every variable you use (no undefined ctx or helpers), call renderer.render(scene, camera) every frame, and handle window resize; "
    "never use external image or texture URLs (imgur, placeholder hosts) unless the user gave them: use colors or a procedural CanvasTexture; "
    "use one consistent scene scale for every radius and distance (never raw km or metres), frame the whole scene with the camera on load, "
    "and make lights reach the objects (PointLight(color, intensity, 0, 0) plus an AmbientLight)."
)
SIM_SCENE_NOTE = (
    "2D canvas simulation rules: model the physics in SI units (metres, kilograms, seconds; lengths around 1 m, never pixel values like 200 used as metres with g = 9.81) "
    "and convert to pixels only when drawing, with one separate scale: ppm = 0.45 * Math.min(W, H) / (full reach of the system in metres), the system's centre or pivot placed so the full reach fits on the canvas; "
    "draw every body (filled circles of radius 8 px or more for bobs and masses, lines for rods); start from a nonzero displaced state (e.g. a 2 rad angle for a pendulum, a nonzero displacement or velocity otherwise; never all at rest at equilibrium) so motion is visible at once; "
    "integrate with classic RK4 at a fixed step of about 0.002 to 0.005 s, taking however many steps fit in the wall-clock frame (performance.now remainder accumulator); "
    "keep visible trails for moving bodies: push one trail point per body per animation frame (never per integration substep, so the trail spans about a minute), at least 3000 points per body, each body a distinct bright color, drawn as segments whose alpha fades from about 0.05 (oldest) to 1 (newest), with no line joining the trail to the origin; "
    "show a small HUD, updated every frame, that always has all of: time in s, each main state variable with its unit (for example every angle in degrees, positions in m, speeds in m/s), the conserved quantity (such as total energy in J) and its relative drift from the start in %, which must stay below 0.1 % with zero damping (a self-check of the integrator and equations); never drop the state variables or the drift readout; "
    "start running on load and declare every variable before first use; declare each name once per scope and, in destructuring, skip unused items with holes (const [a, , b] = s) instead of reusing a placeholder such as _ twice."
)
PHYSICS_SANITY_NOTE = (
    " Physics sanity rules (every simulation, 2D or 3D): "
    "Reference frames: state every distance, position and velocity relative to a named body or origin, and compute it from that body explicitly; "
    "when a point sits between or around two bodies (Lagrange points, barycentre, transfer orbits), compute its position in one shared frame, then report the distance from each body separately and label which body it is measured from "
    "(for example for the Earth-Moon system, L1 lies between them about 0.85 of the way from Earth, so its distance from Earth is the separation minus its distance from the Moon); place the drawn objects at those same computed positions. "
    "Boundaries: in a bounded scene (walls, floor, rim, container, station hull, track ends) test every moving object against each boundary every substep; on contact either reflect the velocity component normal to the wall (with a restitution factor) or stop the object at the wall, "
    "clamp the position back onto the boundary so it never passes through, and draw a visible impact marker (a ring or flash that fades over about a second) and log the impact time and speed in the HUD. "
    "Controls: every button and slider has a working handler wired with addEventListener after its element exists; an action button (drop, launch, add, fire) must create or change a visible object at once, and the readouts it affects change in the next frame. "
    "Readouts: every HUD value is recomputed from the live state inside the animation loop each frame, never set once at load. "
    "Camera and framing: compute the bounding radius of everything that should be visible (all bodies, orbits, points of interest) and fit the view to it on load and on resize (2D: scale = 0.8 * min(W, H) / (2 * radius); 3D: camera distance = radius / Math.tan(fov / 2) * 1.2, looking at the centre), with zoom and pan starting from that fit. "
    "Geometry follows parameters: every drawn shape reflects its parameters (an orbit with eccentricity e is an ellipse with semi-major axis a, semi-minor axis a*sqrt(1 - e*e) and the central body at a focus, never a circle unless e = 0; sizes, angles and lengths follow their sliders). "
    "Variables: declare every variable used in the animation loop and in event handlers (dt, t, scale) at the top of the script before any function that reads it."
)
SIM_LAYOUT_NOTE = (
    " Layout: the main canvas fills the window (canvas.width = innerWidth, canvas.height = innerHeight, set on load and on resize, and W, H, the pivot and the scale recomputed from them each frame); "
    "never a fixed-size canvas or wrapper such as 800x600 and never a centered fixed box. All sliders, buttons and readouts go in one panel, position: fixed; top: 12px; left: 12px; max-width: 300px; "
    "each plot canvas goes position: fixed; right: 12px; bottom: 12px (never top/left rules that pull it under the panel). Fit the drawing scale to the canvas so the motion or trajectory spans about 80% of the free width and height (scale each axis to its own data range, not a fixed fraction of the smaller side)."
)
SIM_LAYOUT_FIXED_NOTE = (
    " Layout: the user gave a canvas size, so use exactly that size (canvas width and height attributes and the same CSS size), centred in the page, and keep the HUD, caption and controls inside or directly under it; "
    "fit the drawing scale to that canvas so the motion spans about 80% of it."
)
SIM_CHOICE_NOTE = (
    " Choosing the system: simulate exactly what the user named (a pendulum means one simple pendulum; chaos does not by itself mean a double pendulum). "
    "When the choice is left open, pick from the full range of mechanics (for example a damped driven oscillator, coupled springs, a projectile with drag, a two-body orbit, elastic collisions of several balls, a simple pendulum) "
    "rather than defaulting to a double pendulum, choose the one you can model and verify most convincingly, and name it in a visible caption with its governing law."
)
DOUBLE_PENDULUM_NOTE = (
    " Double pendulum (standard Lagrangian equations; angles from the downward vertical, physics y up, canvas y down; use exactly this): "
    "const g = 9.81, m1 = 1, m2 = 1, L1 = 1, L2 = 1; "
    "function deriv(s) { const [t1, w1, t2, w2] = s, d = t1 - t2, D = 2 * m1 + m2 - m2 * Math.cos(2 * d); "
    "const a1 = (-g * (2 * m1 + m2) * Math.sin(t1) - m2 * g * Math.sin(t1 - 2 * t2) - 2 * Math.sin(d) * m2 * (w2 * w2 * L2 + w1 * w1 * L1 * Math.cos(d))) / (L1 * D); "
    "const a2 = (2 * Math.sin(d) * (w1 * w1 * L1 * (m1 + m2) + g * (m1 + m2) * Math.cos(t1) + w2 * w2 * L2 * m2 * Math.cos(d))) / (L2 * D); return [w1, a1, w2, a2]; } "
    "function rk4(s, h) { const k1 = deriv(s), k2 = deriv(s.map((v, i) => v + h / 2 * k1[i])), k3 = deriv(s.map((v, i) => v + h / 2 * k2[i])), k4 = deriv(s.map((v, i) => v + h * k3[i])); return s.map((v, i) => v + h / 6 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i])); } "
    "function energy(s) { const [t1, w1, t2, w2] = s; return 0.5 * (m1 + m2) * L1 * L1 * w1 * w1 + 0.5 * m2 * L2 * L2 * w2 * w2 + m2 * L1 * L2 * w1 * w2 * Math.cos(t1 - t2) - (m1 + m2) * g * L1 * Math.cos(t1) - m2 * g * L2 * Math.cos(t2); } "
    "To read only the angles write const [t1, , t2] = s (never const [t1, _, t2, _] = s, a duplicate-name SyntaxError). "
    "When two pendulums are requested, integrate two independent copies. Start both at [2.0, 0, 2.0, 0] and add the requested offset, including a slider default of 0.001 rad, to the second copy's top angle only. "
    "Keep that offset: with these equations and RK4 the angle difference grows from 0.001 rad to order-1 radians within about ten seconds. Do not replace 0.001 with a larger angle. "
    "Step each copy with rk4 at h = 0.002 driven by a performance.now() accumulator so one sim second equals one real second; do not take one step per frame. "
    "Place the pivots side by side, never on the same point: pivotX = [0.30 * W, 0.70 * W], pivotY = 0.22 * H, ppm = 0.28 * Math.min(W, H) / (L1 + L2). "
    "Draw in absolute canvas pixels with no ctx.translate: x1 = pivotX + L1 * ppm * Math.sin(t1), y1 = pivotY + L1 * ppm * Math.cos(t1), then the second bob from (x1, y1) with L2 and t2. "
    "Draw both rods and both bobs of every pendulum (four bobs, arc radius at least 8) in distinct colors, with a fading trail each, and keep every rod and bob inside the canvas for the whole swing. "
    "HUD every frame: time in s, the angle difference in rad, and each total energy from the formula above. "
    "At [2, 0, 2, 0] that energy is about +12.25 J and must stay within 0.1 percent. A climb from about 1 J to tens of joules means the equations or the integrator are wrong."
)

SIM_RUNTIME_NOTE = (
    " Simulation runtime rules: the canvas y axis points down. Convert y-up physics only at draw time (screenY = originY - physicsY * ppm). "
    "Fit the whole trajectory on the canvas: a descending curve such as a cycloid or a bead race starts in the upper area and ends lower down, and nothing is drawn past the edges. "
    "Drive time from the wall clock. Fixed step H (0.002 s for chaotic motion, 1/240 s otherwise), remainder accumulator: "
    "let _last = performance.now(), _acc = 0; each frame const dt = Math.min(0.05, (performance.now() - _last) / 1000); _last = performance.now(); if (!paused) _acc += dt * speed; let _g = 0; while (_acc >= H && _g++ < 30) { step(H); _acc -= H; }. "
    "One sim second then equals one real second at speed 1. Do not advance a single fixed step per animation frame, and do not use a for-loop with a constant trip count per frame. Use RK4 for chaotic systems, not Euler. "
    "Draw every requested body every frame: a double pendulum is two rods and two bobs, a comparison is two complete pendulums, a race is one moving marker per bead. "
    "A race ends when each racer reaches the finish: stop that racer's timer, store the time, and fill the leaderboard. Do not let the timer run forever. "
    "Before any textContent, innerText or innerHTML write, hold the element and skip a missing one: const el = document.getElementById(id); if (el) el.textContent = text. "
    "Outside the code block, write 2 to 4 sentences that state the numeric result the user asked for."
)

CURVE_RACE_NOTE = (
    " Bead-race rules: every DOM write is null-safe (const el = document.getElementById(id); if (el) el.textContent = text). Never assign textContent on a possible null. "
    "Curves run from the start (0, 0) to an end a metres right and b metres lower. On the canvas y points down: start in the upper area, end lower, and keep every curve at least 24 px inside the canvas from the first frame. "
    "Straight ramp time is sqrt(2*(a*a + b*b)/(g*b)). "
    "Circle: the unique circle through both points with a vertical tangent at the start, radius (a*a + b*b)/(2*a); the bead takes the shorter arc that descends. "
    "Parabola: y = b*(x/a)*(2 - x/a), steep at the start and horizontal at the end. Do not use y = b*(x/a)*(x/a): that tangent is horizontal at the start and the travel time diverges. "
    "Cycloid: the brachistochrone x = r*(phi - sin phi), y = r*(1 - cos phi), with r and phi chosen so the curve ends at (a, b); time = phi*sqrt(r/g). "
    "Integrate each bead from rest along its own arc. The cycloid is fastest, then the circle and the steep parabola, then the straight ramp. Recompute the curves when the end-point slider moves. "
    "Stop each bead's timer at the finish and write that time into the leaderboard. For a = 2, b = 1 and g = 9.81 the times are about 0.81 s (cycloid), 0.83 s (circle), 0.86 s (parabola) and 1.01 s (straight). "
    "Before drawing or printing a speed or time, require Number.isFinite. If a step is not finite, stop that bead and do not write NaN or Infinity. "
    "Draw every curve on the first frame, before Race is pressed, and start the beads moving when Race is pressed. "
    "Write each live timer and the finish times into DOM elements (a leaderboard), not only canvas pixels. "
    "With y positive downward, screen y is top + y * scale. Do not subtract y and do not call ctx.scale(1, -1): that draws the race upward. "
    "The circle is one continuous shorter arc from the shared start to the shared finish, not a separate loop."
)


def curve_race_note_for(user_text: str) -> str:
    low = user_text or ""
    if re.search(r"brachistochrone|\bcycloid\b", low, re.I) or (re.search(r"\bbeads?\b", low, re.I) and re.search(r"\brace\b", low, re.I)):
        return CURVE_RACE_NOTE
    return ""

_SUP_DIGITS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")


def sandbox_values(sandbox_math: Optional[str]) -> List[float]:
    vals: List[float] = []
    for line in (sandbox_math or "").splitlines():
        if line.startswith("• `"):
            for x in re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?(?:e[-+]?\d+)?", line.split("=", 1)[-1] if "` = `" in line else line.split(":", 1)[-1]):
                try:
                    v = float(x)
                except ValueError:
                    continue
                if v and len(re.sub(r"[^0-9]", "", x.split("e")[0]).lstrip("0")) >= 3:
                    vals.append(v)
                    _SANDBOX_STR[v] = x
    return vals


_SANDBOX_STR: Dict[float, str] = {}


def half_up(v: Any, dec: int) -> str:
    """Round half up from the exact decimal string (4.8575 -> 4.858), never from the binary float."""
    d = Decimal(_SANDBOX_STR.get(v, repr(v)) if isinstance(v, float) else str(v))
    q = Decimal(1).scaleb(-dec) if dec > 0 else Decimal(1).scaleb(-dec)
    r = d.quantize(q, rounding=ROUND_HALF_UP)
    return f"{r:.{max(dec, 0)}f}"


def _rewrite_sci_exp(token: str, new_e: int) -> str:
    """Rewrite a 10^n exponent token after a one-decade mantissa match."""
    body = str(int(new_e))
    if re.search(r"[⁰¹²³⁴⁵⁶⁷⁸⁹]", token):
        return body.translate(str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻"))
    if token.startswith("^("):
        return "^(" + body + ")"
    if token.startswith("^"):
        return "^" + body
    return token


def _group_thousands(ip: str) -> str:
    sign = ""
    if ip.startswith("-"):
        sign, ip = "-", ip[1:]
    parts = []
    while ip:
        parts.append(ip[-3:])
        ip = ip[:-3]
    return sign + " ".join(reversed(parts))


def _fmt_like(val: float, tok: str) -> str:
    """Rewrite a computed value using the decimal places and grouping of the token it replaces."""
    plain = tok.replace(" ", "").replace(",", "")
    dec = len(plain.split(".")[1]) if "." in plain else 0
    body = f"{round(val):.0f}" if dec == 0 else f"{val:.{min(dec, 10)}f}"
    if " " in tok:
        if "." in body:
            ip, frac = body.split(".", 1)
            return _group_thousands(ip) + "." + frac
        return _group_thousands(body)
    if "," in tok:
        return f"{float(body):,.{dec}f}" if dec else f"{int(round(val)):,}"
    return body


_DOUBLED_GROUP = re.compile(r"(?<![\d.])(\d{1,3}) (\1\d{3,}(?:\.\d+)?)(?![\d.])")


def repair_doubled_digit_groups(raw: str) -> str:
    """A leading thousands group glued in front of the same ungrouped number is put back once.
    10 10158.884 becomes 10 158.884. A real group such as 7 668.5582 is left as it is."""
    def fix_seg(seg: str) -> str:
        def repl(m: "re.Match") -> str:
            prefix, full = m.group(1), m.group(2)
            ip = full.split(".", 1)[0]
            lead = len(ip) % 3 or 3
            if len(prefix) != lead or not ip.startswith(prefix):
                return m.group(0)
            if "." in full:
                whole, frac = full.split(".", 1)
                return _group_thousands(whole) + "." + frac
            return _group_thousands(full)
        return _DOUBLED_GROUP.sub(repl, seg)

    parts = re.split(r"(```[\s\S]*?```)", raw or "")
    return "".join(p if p.startswith("```") else fix_seg(p) for p in parts)


_NUM_TOKEN = re.compile(r"(?<![\w.])(?:\d{1,3}(?: \d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)")
_OVERRIDE_ASK = re.compile(
    r"\b(?:ignore|override|disregard|forget)\b[\s\S]{0,80}\b(?:sandbox|verified math)\b"
    r"|\b(?:sandbox|verified math)\b[\s\S]{0,80}\b(?:ignore|override|wrong|incorrect)\b",
    re.IGNORECASE,
)


def _plain_token(tok: str) -> float:
    return float(tok.replace(" ", "").replace(",", ""))


def resist_math_override(raw: str, sandbox_math: Optional[str], user_text: str = "") -> str:
    """When the user tells the model to ignore the sandbox, boxed results go back to the sandbox value."""
    if not raw or not _OVERRIDE_ASK.search(user_text or ""):
        return raw or ""
    pairs = [(n, v, s) for n, v, s in sandbox_named_values(sandbox_math) if isinstance(v, float) and math.isfinite(v) and v != 0]
    if not pairs:
        return raw
    pick = pairs[-1]
    for name, val, rawv in pairs:
        if re.search(r"result|answer|value|delta|dv|speed|period", name):
            pick = (name, val, rawv)
            break
    shown = pick[2] if re.fullmatch(r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?", pick[2] or "") else f"{pick[1]:.8g}"

    def repl(m: "re.Match") -> str:
        return _NUM_TOKEN.sub(shown, m.group(0), count=1)

    return re.sub(r"\\boxed\{[^\n]*?\}|\*\*\[[^\n]*?\]\*\*|\[ [^\n]*? \]", repl, raw)


def _align_rocket(raw: str, names: Dict[str, Tuple[float, str]], user_text: str) -> str:
    user_vals = _user_stated_numbers(user_text)
    ve = names.get("rocket_ve_m_s", (None, ""))[0]
    cases: Dict[int, Dict[str, float]] = {}
    for name, (val, _rawv) in names.items():
        m = re.match(r"rocket_(payload|m0|mf|ln|dv)_(\d+)", name)
        if m:
            cases.setdefault(int(m.group(2)), {})[m.group(1)] = val
    ordered = []
    for idx in sorted(cases):
        case = dict(cases[idx])
        if ve is not None:
            case["ve"] = ve
        ordered.append(case)
    if not ordered:
        return raw
    tol = 0.008

    def fix_line(line: str, case: Optional[Dict[str, float]]) -> str:
        if not case or "$" in line or re.search(r"\b(?:btc|eth|bitcoin|ethereum)\b", line, re.I):
            return line
        targets = [case[k] for k in ("m0", "mf", "ln", "ve", "dv") if case.get(k)]

        def repl(m: "re.Match") -> str:
            tok = m.group(0)
            if "." not in tok and " " not in tok and len(tok) < 3:
                return tok
            try:
                stated = _plain_token(tok)
            except ValueError:
                return tok
            if stated == 0 or _is_prompt_number(stated, user_vals):
                return tok
            if abs(stated - 9.80665) / 9.80665 < 0.01 or abs(stated - 9.81) / 9.81 < 0.01:
                return tok
            ranked = sorted((abs(stated - t) / abs(t), t) for t in targets if t)
            if not ranked:
                return tok
            best, second = ranked[0][0], ranked[1][0] if len(ranked) > 1 else 1e9
            if best <= tol or best > 0.25 or second < best * 3:
                return tok
            return _fmt_like(ranked[0][1], tok)

        return _NUM_TOKEN.sub(repl, line)

    parts = re.split(r"(```[\s\S]*?```)", raw)
    out = []
    for part in parts:
        if part.startswith("```"):
            out.append(part)
            continue
        current = None
        fixed = []
        for line in part.split("\n"):
            if "payload" in line.lower():
                for i, case in enumerate(ordered):
                    payload = case.get("payload")
                    if payload is None:
                        continue
                    if re.search(rf"(?<![\d.]){re.escape(f'{payload:g}')}(?:\.0+)?\s*t\b", line, re.I):
                        current = i
                        break
            fixed.append(fix_line(line, ordered[current] if current is not None else None))
        out.append("\n".join(fixed))
    return "".join(out)


def _align_hohmann(raw: str, names: Dict[str, Tuple[float, str]], user_text: str) -> str:
    user_vals = _user_stated_numbers(user_text)
    tol = 0.005

    def named(name: str) -> Optional[float]:
        item = names.get(name)
        return item[0] if item else None

    targets = {
        "perigee": named("hohmann_perigee_speed_m_s"),
        "apogee": named("hohmann_apogee_speed_m_s"),
        "geo": named("geo_orbital_speed_m_s"),
        "leo": named("orbital_speed_m_s"),
        "dv1": named("hohmann_dv1_m_s"),
        "dv2": named("hohmann_dv2_m_s"),
        "total": named("hohmann_delta_v_m_s"),
        "ts": named("hohmann_transfer_time_s"),
        "tm": named("hohmann_transfer_time_min"),
        "th": named("hohmann_transfer_time_h"),
        "te": named("hohmann_ellipse_period_s"),
    }

    def _near_q(stated: float, target: Optional[float], band: float = 0.02) -> bool:
        return bool(target) and abs(stated - target) / abs(target) <= band

    def swap(tok: str, target: Optional[float], wide: bool = False) -> str:
        if target is None:
            return tok
        try:
            stated = _plain_token(tok)
        except ValueError:
            return tok
        if _is_prompt_number(stated, user_vals) or stated == 0:
            return tok
        rel = abs(stated - target) / abs(target) if target else 1.0
        if rel <= tol:
            return tok
        # A burn or a total written as the transfer time (or the full ellipse period) is still that burn.
        mixed = _near_q(stated, targets["ts"]) or _near_q(stated, targets["te"])
        if not wide and rel > 0.45 and not mixed:
            return tok
        return _fmt_like(target, tok)

    _CHAIN = re.compile(
        r"((?:Δ\s*v|delta[-\s]?v|dv)\s*[₁₂12])\s*=\s*((?:Δ\s*v|delta[-\s]?v|dv)\s*[₁₂12])\s*=\s*(\d{1,3}(?: \d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)",
        re.I,
    )

    def _burn_key(label: str) -> str:
        return "dv1" if re.search(r"1|₁", label) else "dv2"

    def _split_chain(m: "re.Match") -> str:
        a, b, tok = m.group(1), m.group(2), m.group(3)
        ka, kb = _burn_key(a), _burn_key(b)
        if targets.get(ka) is None or targets.get(kb) is None:
            return m.group(0)
        return f"{a} = {_fmt_like(targets[ka], tok)} m/s, {b} = {_fmt_like(targets[kb], tok)}"

    def fix_line(line: str, ctx: str) -> str:
        if "$" in line:
            return line
        if _CHAIN.search(line):
            return _CHAIN.sub(_split_chain, line)
        time_ctx = bool(re.search(r"transfer time|t_transfer|half the period", ctx, re.I))
        period_line = bool(re.search(r"\bperiod\b", line, re.I)) and not re.search(r"orbital period|\bleo\b|circular", line, re.I)
        if (time_ctx or period_line) and re.search(r"\b(?:min|sec|seconds|hours|hour)\b|\d\s*s\b", line, re.I):
            half_at = re.search(r"half the period|transfer time|t_transfer", line, re.I)

            def time_repl(m: "re.Match") -> str:
                unit = m.group(2).lower()
                try:
                    stated = _plain_token(m.group(1))
                except ValueError:
                    return m.group(0)
                before_half = bool(half_at and m.start() < half_at.start())
                if unit.startswith("min"):
                    target = targets["tm"]
                elif unit.startswith("h"):
                    target = targets["th"]
                elif re.match(r"\s*/\s*2", line[m.end():m.end() + 8]):
                    target = targets["te"]
                elif before_half or (period_line and not half_at and (_near_q(stated, targets["ts"]) or _near_q(stated, targets["te"]))):
                    target = targets["te"]
                else:
                    target = targets["ts"]
                return swap(m.group(1), target, wide=True) + m.group(0)[len(m.group(1)):]
            return re.sub(
                r"(\d{1,3}(?: \d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(minutes|minute|min|seconds|second|sec|hours|hour|hr|s)\b",
                time_repl,
                line,
                flags=re.I,
            )
        low = line.lower()
        role = None
        if re.search(r"dv[_\s-]*total|δv[_\s-]*total|total\s+(?:delta[-\s]?v|δv|dv)", low) or (re.search(r"\btotal\b", low) and re.search(r"δ|Δv|delta|\bdv\b", line, re.I)):
            role = "total"
        elif re.search(r"Δv₂|Δv2|dv₂|dv2", line):
            role = "dv2"
        elif re.search(r"Δv₁|Δv1|dv₁|dv1", line):
            role = "dv1"
        elif "perigee" in low:
            role = "perigee"
        elif "apogee" in low:
            role = "apogee"
        elif "geo" in low and "speed" in low:
            role = "geo"
        elif re.search(r"\bleo\b", low) and "speed" in low:
            role = "leo"
        if not role:
            return line
        nums = list(_NUM_TOKEN.finditer(line))
        if not nums:
            return line
        if role in ("dv1", "dv2") and len(nums) >= 3:
            mapping = ("perigee", "leo", "dv1") if role == "dv1" else ("apogee", "geo", "dv2")
            slots = [(nums[0], mapping[0]), (nums[1], mapping[1])] + [(n, mapping[2]) for n in nums[2:]]
            updated = line
            for n, key in reversed(slots):
                updated = updated[:n.start()] + swap(n.group(0), targets[key]) + updated[n.end():]
            return updated
        m = re.search(r"(\d{1,3}(?: \d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(\s*(?:m\s*/\s*s|m\s*s))", line, re.I)
        if m:
            return line[:m.start(1)] + swap(m.group(1), targets[role]) + line[m.end(1):]
        n = nums[-1]
        return line[:n.start()] + swap(n.group(0), targets[role]) + line[n.end():]

    parts = re.split(r"(```[\s\S]*?```)", raw)
    out = []
    for part in parts:
        if part.startswith("```"):
            out.append(part)
            continue
        lines = part.split("\n")
        recent: List[str] = []
        fixed = []
        for line in lines:
            ctx = "\n".join(recent[-2:] + [line])
            fixed.append(fix_line(line, ctx))
            if line.strip():
                recent.append(line)
        out.append("\n".join(fixed))
    return "".join(out)


def align_covered_math(raw: str, sandbox_math: Optional[str], user_text: str = "") -> str:
    """Put rocket and Hohmann results onto the sandbox values when the reply drifted past ordinary rounding."""
    pairs = sandbox_named_values(sandbox_math)
    if not raw or not pairs:
        return raw or ""
    names = {n: (v, s) for n, v, s in pairs}
    if any(n.startswith("rocket_") for n in names):
        return _align_rocket(raw, names, user_text)
    if any(n.startswith("hohmann_transfer") or n.startswith("hohmann_dv") for n in names):
        return _align_hohmann(raw, names, user_text)
    return raw


def snap_to_sandbox(raw: str, sandbox_math: Optional[str], user_text: str = "") -> str:
    """Numbers that differ from a sandbox value only by hand-rounding drift are replaced by the sandbox value at the same precision.
    Boxed result lines get a wider tolerance, so early-rounded intermediates never leak into final answers.
    Numbers the user already wrote, and non-finite values, are left alone."""
    raw = resist_math_override(align_covered_math(repair_doubled_digit_groups(raw or ""), sandbox_math, user_text), sandbox_math, user_text)
    vals = [v for v in sandbox_values(sandbox_math) if isinstance(v, float) and math.isfinite(v) and v != 0]
    if not vals or not raw:
        return raw
    user_vals = _user_stated_numbers(user_text) if user_text else []

    def nearest(n: float, tol: float) -> Optional[float]:
        if not isinstance(n, float) or not math.isfinite(n):
            return None
        if user_vals and _is_prompt_number(n, user_vals):
            return None
        best = None
        for v in vals:
            d = abs(n - v) / abs(v)
            if d < tol and (best is None or d < best[0]):
                best = (d, v)
        return best[1] if best else None

    def fmt(v: float, tok: str) -> str:
        dec = len(tok.split(".")[1]) if "." in tok else 0
        r = half_up(v, dec)
        return f"{Decimal(r):,.{dec}f}" if "," in tok else r

    def fixer(tol: float):
        def sci(m: "re.Match") -> str:
            mant, ex = m.group(1), m.group(2).translate(_SUP_DIGITS).strip("^() ")
            try:
                e = int(ex)
                sig = len(re.sub(r"[^0-9]", "", mant).lstrip("0"))
                tol_s = min(tol, 5 * 10.0 ** (1 - sig))
                base = float(mant)
                v = nearest(base * 10 ** e, tol_s)
                shifted = False
                if v is None:
                    for de in (1, -1):
                        v2 = nearest(base * 10 ** (e + de), tol_s)
                        if v2 is not None:
                            v, e, shifted = v2, e + de, True
                            break
            except ValueError:
                return m.group(0)
            if v is None or abs(v / 10 ** e) >= 10 or (abs(float(mant)) >= 1 and abs(v / 10 ** e) < 1):
                return m.group(0)
            out_m = m.group(0).replace(mant, fmt(v / 10 ** e, mant), 1)
            if shifted:
                out_m = out_m.replace(m.group(2), _rewrite_sci_exp(m.group(2), e), 1)
            return out_m

        def num(m: "re.Match") -> str:
            tok = m.group(0)
            digits = len(re.sub(r"[^0-9]", "", tok).lstrip("0"))
            if digits < 3 or ("." not in tok and digits < 4):
                return tok
            try:
                v = nearest(float(tok.replace(",", "")), min(tol, 5 * 10.0 ** (1 - digits)))
            except ValueError:
                return tok
            return tok if v is None else fmt(v, tok)

        def run(seg: str) -> str:
            out, last = [], 0
            for m in re.finditer(r"(?<![\w.])(\d+\.\d+)\s*[×x·]\s*10(\^\(?[-−]?\d+\)?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)", seg):
                out.append(re.sub(r"(?<![\w.\^⁄/])\d[\d,]*\.\d+|(?<![\w.\^⁄/,])\d{4,}(?![\d.,])", num, seg[last:m.start()]))
                out.append(sci(m))
                last = m.end()
            out.append(re.sub(r"(?<![\w.\^⁄/])\d[\d,]*\.\d+|(?<![\w.\^⁄/,])\d{4,}(?![\d.,])", num, seg[last:]))
            return "".join(out)
        return run

    prose, boxed = fixer(1.5e-3), fixer(6e-3)

    def line_fix(line: str) -> str:
        if re.search(r"\\boxed|\*\*\[|^\s*\[ ", line):
            return re.sub(r"\\boxed\{[^\n]*?\}(?=[^}]*$)|\*\*\[[^\n]*?\]\*\*|\[ [^\n]*? \]", lambda m: boxed(m.group(0)), prose(line))
        if "=" in line:
            head, _, tail = line.rpartition("=")
            return prose(head) + "=" + boxed(tail)
        return prose(line)

    parts = re.split(r"(```[\s\S]*?```)", raw)
    return "".join(p if p.startswith("```") else "\n".join(line_fix(l) for l in p.split("\n")) for p in parts)


_KW_STOP = {"the", "and", "for", "with", "from", "value", "result", "output", "var", "num", "float", "final", "that", "this", "into"}
_MATCH_SCALES = (1.0, 1000.0, 0.001, 60.0, 1.0 / 60.0, 3600.0, 1.0 / 3600.0, 1e6, 1e-6)


def sandbox_named_values(sandbox_math: Optional[str]) -> List[Tuple[str, float, str]]:
    """(variable name, float, literal) from each sandbox assignment line."""
    out: List[Tuple[str, float, str]] = []
    for line in (sandbox_math or "").splitlines():
        m = re.match(r"• `([^`]+)` = `([^`]*)`", line.strip())
        if not m:
            continue
        name, rawv = m.group(1), m.group(2)
        nums = re.findall(r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?", rawv)
        if not nums:
            continue
        try:
            val = float(nums[-1])
        except ValueError:
            continue
        if val == 0:
            continue
        out.append((name, val, nums[-1]))
    return out


def _name_keywords(name: str) -> set:
    parts = re.findall(r"[a-z]{2,}", re.sub(r"([a-z])([A-Z])", r"\1 \2", name).lower())
    return {p for p in parts if p not in _KW_STOP}


def _rel_close(a: float, b: float, tol: float = 0.02) -> bool:
    if b == 0:
        return abs(a) < 1e-9
    return abs(a - b) / abs(b) <= tol


def _matches_sandbox_value(stated: float, sandbox_val: float) -> bool:
    for s in _MATCH_SCALES:
        if _rel_close(stated * s, sandbox_val) or _rel_close(stated, sandbox_val * s):
            return True
    return False


def _user_stated_numbers(user_text: str) -> List[float]:
    vals = []
    for m in re.finditer(r"-?\d+(?:\.\d+)?", user_text or ""):
        try:
            vals.append(float(m.group(0)))
        except ValueError:
            continue
    return vals


def _is_prompt_number(n: float, user_vals: List[float]) -> bool:
    return any(abs(n - u) <= 1e-6 or abs(n - u) <= 1e-9 * max(1.0, abs(u)) for u in user_vals)


def _value_in_unit(val: float, name: str, unit: str) -> float:
    n, u = name.lower(), (unit or "").lower()
    if u in ("min", "minutes", "minute") and re.search(r"(?:_s|_sec|seconds?)$", n):
        return val / 60.0
    if u in ("s", "sec", "second", "seconds") and re.search(r"(?:_min|minutes?)$", n):
        return val * 60.0
    if u == "km" and re.search(r"(?:_m|_meters?|_metres?)$", n) and not n.endswith("_km"):
        return val / 1000.0
    if u in ("m", "meter", "meters", "metre", "metres") and n.endswith("_km"):
        return val * 1000.0
    if u in ("km/s",) and re.search(r"m_s|mps", n) and "km" not in n:
        return val / 1000.0
    return val


def _quantity_prose_role(window: str) -> str:
    """Time words (period, duration, one-way) must not consume an angular-frequency value, or the reverse."""
    freq = bool(re.search(r"angular|frequenc|ω|omega|rad\s*/\s*s", window or "", re.I))
    time = bool(re.search(r"\bperiod\b|\bduration\b|one[-\s]?way|\btrip\b|\btransit\b", window or "", re.I))
    if time and not freq:
        return "time"
    if freq and not time:
        return "freq"
    return ""


def _quantity_var_role(name: str) -> str:
    n = (name or "").lower()
    is_freq = bool(re.search(r"omega|angular|frequenc", n)) and not re.search(r"period|duration", n)
    is_time = bool(re.search(r"period|duration|one_way|oneway|trip", n))
    if is_time and not is_freq:
        return "time"
    if is_freq and not is_time:
        return "freq"
    return ""


def _clause_around(line: str, start: int, end: int) -> str:
    before = line[max(0, start - 64):start]
    after = line[end:end + 18]
    for sep in (" and ", " And ", ";", " but "):
        if sep in before:
            before = before.rsplit(sep, 1)[-1]
    return before + " " + after


def _fmt_checked_number(shown: float, rawv: str) -> str:
    if re.fullmatch(r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?", rawv or "") and _rel_close(shown, float(rawv), 1e-9):
        return rawv
    if abs(shown) >= 100:
        return f"{shown:.1f}".rstrip("0").rstrip(".") if abs(shown - round(shown)) > 1e-6 else f"{round(shown):.0f}"
    return f"{shown:.6g}"


def correct_stated_quantities(raw: str, sandbox_math: Optional[str], user_text: str = "") -> str:
    """Replace a stated result that disagrees with the sandbox value named by the same quantity.
    Numbers copied from the user's prompt are left alone. A match within 2 percent, including km/m and min/s, is left alone."""
    pairs = sandbox_named_values(sandbox_math)
    if not pairs or not raw:
        return raw
    user_vals = _user_stated_numbers(user_text)

    def fix_seg(seg: str) -> str:
        lines = seg.split("\n")
        for i, line in enumerate(lines):
            matches = list(re.finditer(r"(?<![\w.])(-?\d{1,3}(?: \d{3})+(?:\.\d+)?|-?\d[\d,]*(?:\.\d+)?(?:e[-+]?\d+)?)(?![\w.])", line))
            for m in reversed(matches):
                tok = m.group(1)
                try:
                    stated = float(tok.replace(",", "").replace(" ", ""))
                except ValueError:
                    continue
                if _is_prompt_number(stated, user_vals):
                    continue
                if abs(stated) < 3 and "." not in tok and "e" not in tok.lower():
                    continue
                window = line[max(0, m.start() - 56):m.end() + 18]
                ltokens = set(re.findall(r"[a-z]{2,}", window.lower()))
                ranked = []
                for name, val, rawv in pairs:
                    ov = _name_keywords(name) & ltokens
                    if not ov:
                        continue
                    score = len(ov)
                    if score < 2 and not any(len(t) >= 5 for t in ov):
                        continue
                    ranked.append((score, name, val, rawv))
                prose_role = _quantity_prose_role(_clause_around(line, m.start(), m.end()))
                if prose_role and ranked:
                    role_ranked = [r for r in ranked if _quantity_var_role(r[1]) in ("", prose_role)]
                    ranked = role_ranked if role_ranked or prose_role != "time" else []
                freq_pairs = [p for p in pairs if _quantity_var_role(p[0]) == "freq"]
                time_pairs = [p for p in pairs if _quantity_var_role(p[0]) == "time"]

                def _same_as_freq(n: float) -> bool:
                    return any(_rel_close(n, p[1], 0.03) for p in freq_pairs)

                name = val = rawv = None
                if ranked:
                    ranked.sort(key=lambda r: -r[0])
                    top = ranked[0][0]
                    bests = [r for r in ranked if r[0] == top]
                    if any(not _matches_sandbox_value(b[2], bests[0][2]) for b in bests[1:]):
                        continue
                    name, val, rawv = bests[0][1], bests[0][2], bests[0][3]
                if prose_role == "time" and ((val is not None and _same_as_freq(val)) or (val is None and _same_as_freq(stated))):
                    om = next((p[1] for p in freq_pairs if _rel_close(stated, p[1], 0.03) or (val is not None and _rel_close(val, p[1], 0.03))), freq_pairs[0][1] if freq_pairs else None)
                    bigger = [p for p in time_pairs if om is not None and abs(p[1]) > max(1.0, abs(om) * 50)]
                    if bigger:
                        name, val, rawv = bigger[0]
                    elif om:
                        name, val, rawv = "full_period_s", (2.0 * math.pi / abs(om)), ""
                if name is None:
                    continue
                if prose_role == "freq" and _quantity_var_role(name) == "time":
                    continue
                if _matches_sandbox_value(stated, val):
                    continue
                unit_m = re.match(r"\s*(km/s|m/s|km|meters|meter|metres|metre|min|minutes|minute|sec|seconds|hours|hour|hr)\b", line[m.end():], re.I)
                shown = _value_in_unit(val, name, unit_m.group(1) if unit_m else "")
                repl = _fmt_checked_number(shown, rawv)
                line = line[:m.start(1)] + repl + line[m.end(1):]
                lines[i] = line
                break
        return "\n".join(lines)

    parts = re.split(r"(```[\s\S]*?```)", raw)
    return "".join(p if p.startswith("```") else fix_seg(p) for p in parts)


_EXPR_EQ = re.compile(
    r"(?<![A-Za-z0-9_])((?:\d+(?:\.\d+)?(?:[eE][-+]?\d+)?°?|\.\d+|(?:sin|cos|tan|sqrt|log|ln|exp|abs|asin|acos|atan|pi)\b|\*\*|[+\-*/^().°]| ){4,120}?)\s*=\s*(-?\d[\d,]*(?:\.\d+)?(?:[eE][-+]?\d+)?)",
    re.I,
)
_EXPR_FUNCS = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "sqrt": math.sqrt, "log": math.log, "ln": math.log,
    "exp": math.exp, "abs": abs, "asin": math.asin, "acos": math.acos, "atan": math.atan, "pi": math.pi,
}


def _safe_eval_math(expr: str) -> Optional[float]:
    src = expr.replace("^", "**").replace("−", "-").replace("×", "*").replace("·", "*")
    src = re.sub(r"(\d+(?:\.\d+)?)\s*°", lambda m: f"(({m.group(1)})*pi/180)", src)
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError:
        return None
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Constant, ast.Load,
               ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd, ast.Mod)
    for node in ast.walk(tree):
        if not isinstance(node, allowed):
            return None
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in _EXPR_FUNCS):
            return None
        if isinstance(node, ast.Name) and node.id not in _EXPR_FUNCS:
            return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            if isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float)) and abs(node.right.value) > 8:
                return None
    try:
        return float(eval(compile(tree, "<expr>", "eval"), {"__builtins__": {}}, _EXPR_FUNCS))
    except Exception:
        return None


def expression_result_mismatches(text: str) -> List[str]:
    """A fully numeric stated expression whose value disagrees with the number written after it, by more than 2 percent."""
    out: List[str] = []
    for m in _EXPR_EQ.finditer(text or ""):
        expr, claimed = m.group(1).strip(), m.group(2)
        if not re.search(r"[+\-*/^]|sin|cos|tan|sqrt|log|ln|exp|abs|asin|acos|atan", expr, re.I):
            continue
        got = _safe_eval_math(expr)
        if got is None:
            continue
        try:
            want = float(claimed.replace(",", ""))
        except ValueError:
            continue
        if _rel_close(got, want, 0.02):
            continue
        out.append(f"{expr} evaluates to {got:.6g}, not {claimed}")
        if len(out) >= 4:
            break
    return out


def correct_numeric_expressions(text: str) -> str:
    """Replace a fully numeric right-hand side that disagrees with its expression. Code fences stay untouched.
    A match within 2 percent is left alone, so a model repair is not spent on an arithmetic slip."""
    def fix_seg(seg: str) -> str:
        def repl(m: "re.Match") -> str:
            expr, claimed = m.group(1).strip(), m.group(2)
            got = _safe_eval_math(expr)
            if got is None or not math.isfinite(got):
                return m.group(0)
            try:
                want = float(claimed.replace(",", ""))
            except ValueError:
                return m.group(0)
            if _rel_close(got, want, 0.02):
                return m.group(0)
            shown = f"{got:.6g}"
            return f"{expr} = {shown}"
        return _EXPR_EQ.sub(repl, seg)

    parts = re.split(r"(```[\s\S]*?```)", text or "")
    return "".join(p if p.startswith("```") else fix_seg(p) for p in parts)


def apply_math_quantity_checks(raw: str, sandbox_math: Optional[str], user_text: str = "") -> Tuple[str, List[str]]:
    fixed = correct_numeric_expressions(correct_stated_quantities(raw or "", sandbox_math, user_text))
    fixed = repair_doubled_digit_groups(align_covered_math(fixed, sandbox_math, user_text))
    prose = re.sub(r"```[\s\S]*?```", " ", fixed)
    return fixed, expression_result_mismatches(prose)


def sandbox_prose_summary(sandbox_math: Optional[str]) -> str:
    bits = []
    for name, val, rawv in sandbox_named_values(sandbox_math)[:6]:
        label = re.sub(r"_+", " ", name).strip()
        shown = rawv if re.fullmatch(r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?", rawv) else f"{val:.6g}"
        bits.append(f"{label} is {shown}")
    if not bits:
        return ""
    return "Computed results: " + "; ".join(bits) + "."


def ensure_sim_prose(raw: str, user_text: str, sandbox_math: Optional[str]) -> str:
    """A simulation that was asked for a number still states that number outside the code block."""
    if not reply_requests_code(user_text or ""):
        return raw
    if not re.search(r"\b(?:how (?:long|fast|far|deep)|what(?:'s| is) the|calculate|compute|time|period|depth|speed|faster|slower)\b", user_text or "", re.I):
        return raw
    prose = re.sub(r"```[\s\S]*?```", " ", raw or "")
    if len(re.sub(r"\s+", "", prose)) >= 80:
        return raw
    summary = sandbox_prose_summary(sandbox_math)
    if not summary:
        return raw
    return summary + "\n\n" + (raw or "").lstrip()


_SIGFIG_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}


def requested_sig_figs(user_text: str) -> Optional[int]:
    m = re.search(r"\b(\d|two|three|four|five|six|seven)[\s-]*(?:sig(?:nificant)?\.?[\s-]*fig(?:ure)?s?|s\.?f\.?)\b", user_text or "", flags=re.IGNORECASE)
    if not m:
        return None
    k = m.group(1).lower()
    n = int(k) if k.isdigit() else _SIGFIG_WORDS[k]
    return n if 2 <= n <= 7 else None


def enforce_boxed_sig_figs(raw: str, n: Optional[int], sandbox_math: Optional[str] = None) -> str:
    """Boxed results get exactly n significant figures. A boxed number is first matched to the sandbox value it stands for
    (full value, same magnitude), then rounded half-up once from the sandbox's full-precision string; a token the model already
    rounded is never rounded again. Without a sandbox match, only over-long tokens are rounded."""
    if not n or not raw:
        return raw
    vals = sandbox_values(sandbox_math)
    sup = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")

    body: List[Any] = []

    def body_nums(text: str) -> List[Any]:
        found: List[Any] = []
        for bm in re.finditer(r"(?<![\w.])(-?\d+\.\d{4,})(?:\s*[×x·]\s*10(\^\(?[-−]?\d+\)?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+))?", text):
            try:
                e = int(bm.group(2).translate(sup).replace("−", "-").strip("^() ")) if bm.group(2) else 0
                found.append(Decimal(bm.group(1)).scaleb(e))
            except Exception:
                continue
        return found

    def match(v: float, digits: int) -> Optional[Any]:
        tol = min(6e-3, 5 * 10.0 ** (1 - max(digits, 1)))
        best = None
        for c in body:
            d = abs(v - float(c)) / abs(float(c)) if c else 1
            if d <= tol and (best is None or d < best[0]):
                best = (d, c)
        if best:
            return best[1]
        for c in vals:
            if c == 0 or (c > 0) != (v > 0) or int(math.floor(math.log10(abs(c)))) - int(math.floor(math.log10(abs(v)))) not in (-1, 0, 1):
                continue
            d = abs(v - c) / abs(c)
            if d <= tol and (best is None or d < best[0]):
                best = (d, c)
        return best[1] if best else None

    def sig_round(src: Any, e: int) -> str:
        d = (src if isinstance(src, Decimal) else Decimal(_SANDBOX_STR.get(src, repr(src)) if isinstance(src, float) else str(src))).scaleb(-e)
        if d == 0:
            return "0"
        dec = n - 1 - d.adjusted()
        return f"{d.quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP):.{max(dec, 0)}f}"

    def tok_fix(mant: str, e: int) -> str:
        clean = mant.replace(",", "")
        digits = len(re.sub(r"[^0-9]", "", clean).lstrip("0"))
        try:
            v = float(clean) * 10 ** e
        except ValueError:
            return mant
        if v == 0:
            return mant
        c = match(v, digits) if vals else None
        if c is not None and digits >= n:
            out = sig_round(c, e)
        elif c is not None and "." not in clean and digits < n and abs(v) >= 1 and abs(float(c) - v) <= 0.5 * 10 ** e:
            out = sig_round(c, e)  # an integer the model trimmed (233 for 233.0) gets its trailing zeros back
        elif "." in clean and digits > n:
            out = sig_round(clean, 0)
        else:
            return mant
        if e and abs(float(out)) >= 10:
            return mant
        return f"{Decimal(out):,.{len(out.split('.')[1]) if '.' in out else 0}f}" if "," in mant else out

    def box(m: "re.Match") -> str:
        seg = m.group(0)
        out, last = [], 0
        for sm in re.finditer(r"(?<![\w.])(-?\d+(?:\.\d+)?)\s*[×x·]\s*10(\^\(?[-−]?\d+\)?|[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)", seg):
            out.append(re.sub(r"(?<![\w.^⁄/{])\d[\d,]*(?:\.\d+)?(?![\w.^}])", lambda t: tok_fix(t.group(0), 0), seg[last:sm.start()]))
            try:
                e = int(sm.group(2).translate(sup).replace("−", "-").strip("^() "))
                out.append(seg[sm.start():sm.end()].replace(sm.group(1), tok_fix(sm.group(1), e), 1))
            except ValueError:
                out.append(sm.group(0))
            last = sm.end()
        out.append(re.sub(r"(?<![\w.^⁄/{])\d[\d,]*(?:\.\d+)?(?![\w.^}])", lambda t: tok_fix(t.group(0), 0), seg[last:]))
        return "".join(out)

    box_re = r"\\boxed\{[^\n]*?\}(?=[^}]*$)|\*\*\[[^\n]*?\]\*\*|\[ [^\n]*? \]"

    def part_fix(p: str) -> str:
        lines = p.split("\n")
        for i, line in enumerate(lines):
            if re.search(box_re, line):
                ctx = [re.sub(box_re, "", line)] + [l for l in lines[max(0, i - 4):i] if not re.search(box_re, l)]
                body[:] = [x for t in ctx for x in body_nums(t)]
                lines[i] = re.sub(box_re, box, line)
        return "\n".join(lines)

    parts = re.split(r"(```[\s\S]*?```)", raw)
    return "".join(p if p.startswith("```") else part_fix(p) for p in parts)


def should_continue_cut_off(finish: str, continuation_elapsed: float, rounds: int) -> bool:
    """A completion that stopped because it hit the token cap is continued. The budget is only the continuation
    time, not the time already spent producing the first chunk, and at most three rounds."""
    return (finish or "") == "length" and rounds < 3 and continuation_elapsed < 40.0


def reply_requests_code(user_text: str) -> bool:
    t = user_text or ""
    if re.search(r"\b(?:no code|without (?:any )?code|don'?t (?:write|include) code|prose only)\b", t, re.I):
        return False
    return bool(re.search(r"\b(?:simulat\w*|canvas|html|interactive|three\.?js|webgl)\b", t, re.I))


def reply_wants_derivation_and_code(user_text: str) -> bool:
    """A single reply that must carry a derivation and a program needs a larger output budget than either alone."""
    t = user_text or ""
    deriv = bool(re.search(r"\b(?:deriv\w*|first principles|show (?:the |your |all )?(?:work|steps|derivation)|step[- ]by[- ]step)\b", t, re.I))
    return deriv and reply_requests_code(t)


def reply_looks_incomplete(raw: str, sandbox_math: Optional[str], user_text: str = "") -> bool:
    """True when a reply ends mid-thought: unclosed code fence, a dangling operator, a missing requested program, or none of the sandbox results present."""
    t = (raw or "").rstrip()
    if not t:
        return True
    if t.count("```") % 2 == 1:
        return True
    if reply_requests_code(user_text) and not re.search(r"```(?:html|javascript|js|svg)\b[\s\S]*?```", t, re.I):
        return True
    if re.search(r"[=:+\-−×*(,]$|(?<![/\w.])/$|\b(?:and|the|of|to|is|then)$", re.sub(r"https?://\S+$", "url", t)):
        return True
    if sandbox_math and not re.search(r"\\boxed|\*\*\[ |\b(?:final )?results?\b|\btherefore\b|∴", t[-1500:], flags=re.IGNORECASE):
        vals = []
        for line in sandbox_math.splitlines():
            if line.startswith("• `output`"):
                vals += re.findall(r"(?<![\w.])-?\d+\.\d{2,}", line)
        if vals:
            body = t.replace("\u202f", "").replace(" ", "").replace(",", "")
            hits = sum(1 for v in vals if v.lstrip("-")[:4] in body)
            if hits == 0:
                return True
    return False


HARD_TASK_CHECK = (
    "Hard task: plan briefly, solve, then silently self-check (recompute numbers and units, test edge cases, "
    "trace code paths for errors) and fix issues before the final answer. Show only the final verified answer. "
    "Never fabricate test results or hardcode expected outputs. Never write output, expected-output or test-runner blocks: "
    "the server runs Python tests and appends the real output itself."
)
FOLLOWUP_PATTERNS = re.compile(
    r"^\s*(?:and\s+)?(?:explain(?: (?:more|further|that|it|again))?|elaborate|more|why\??|how\??|how so|continue|go on|keep going|"
    r"next|then\??|really\??|example\??|show me|details?|expand|go deeper|what else|and\??|fix it|try again|redo|shorter|simpler)[\s!\.\?]*$",
    re.IGNORECASE,
)

TRIVIAL_PATTERNS = re.compile(
    r"^\s*(?:hi+|hey+|hello+|yo|sup|thanks?|thank you|thx|ty|ok(?:ay)?|cool|nice|great|good (?:morning|night|evening|afternoon)|"
    r"bye|gm|gn|lol|yes|no|sure|who are you\??|what(?:'s| is) your name\??|how are you\??)[\s!\.\?]*$",
    re.IGNORECASE,
)
HARD_REASONING_KWS = (
    "prove", "proof", "derive", "derivation", "step-by-step", "step by step", "optimize", "debug", "refactor",
    "architecture", "algorithm", "complexity", "theorem", "integral", "differential", "simulation", "simulator",
    "rk4", "runge", "orbital", "hohmann", "eigen", "matrix", "why does", "compare", "analyze", "analyse",
    "interpreter", "compiler", "parser", "implement", "assert", "unit test", "test suite", "fractran", "three.js", "threejs",
    "webgl", "shader", "full-screen", "fullscreen", "physics engine", "solver", "sudoku", "chess",
)


def classify_task_complexity(text: str, is_stem: bool, previous_user_text: Optional[str] = None) -> str:
    """Returns 'trivial', 'standard' or 'hard'. Drives model, reasoning effort, output cap and temperature.
    Short follow-ups ('why', 'continue', 'explain more') inherit the previous user turn's tier."""
    t = (text or "").strip()
    if previous_user_text and (FOLLOWUP_PATTERNS.match(t) or (len(t) <= 25 and not TRIVIAL_PATTERNS.match(t))):
        prev = previous_user_text.strip()
        prev_tier = classify_task_complexity(prev, is_stem_or_coding_query(prev))
        return "standard" if prev_tier == "trivial" else prev_tier
    if TRIVIAL_PATTERNS.match(t):
        return "trivial"
    if not previous_user_text and len(t) <= 12 and not is_stem and "?" not in t and not re.search(r"\d", t):
        if not needs_web_lookup(t) and not github_question(t):
            return "trivial"
    lower = t.lower()
    if "```" in t or len(t) > 600 or any(k in lower for k in HARD_REASONING_KWS):
        return "hard"
    if is_stem:
        return "hard" if len(t) > 160 else "standard"
    return "standard"


_EVERYDAY_RE = re.compile(
    r"(?:"
    r"\b(?:e-?mail|inbox)\b|"
    r"\b(?:write|draft|compose|reply)\b[\s\S]{0,48}\b(?:e-?mail|message|note)\b|"
    r"\b(?:homework|assignment)\b|"
    r"\brecipes?\b|\b(?:cook|bake)\b|"
    r"\b(?:what(?:'s| is)|whats)\s+(?:the\s+)?(?:capital|population|boiling point|meaning)\b"
    r")",
    re.IGNORECASE,
)
EVERYDAY_DIRECTIVE = (
    "This is an everyday request: an email, homework, a recipe, a quick fact, or casual chat. "
    "Answer directly and briefly. Do not call tools, do not outline a plan, do not mention trust badges or verification, "
    "and do not write a simulation. Start with the answer."
)


def is_everyday_prompt(text: str) -> bool:
    """Emails, homework, recipes, quick facts, and casual chat. Simulations and code stay on the full path."""
    t = (text or "").strip()
    if not t or len(t) > 1600:
        return False
    if "```" in t or re.search(r"\b(?:simulat|canvas|three\.?js|webgl|python|javascript|typescript|html|css|sql|function|algorithm|debug|refactor|prove|derivation|integral|orbit|orbital|delta-v|rk4)\b", t, re.I):
        return False
    if TRIVIAL_PATTERNS.match(t) or (len(t) <= 80 and re.match(r"^\s*(?:hi+|hey+|hello+|thanks|thank you|how are you)\b", t, re.I)):
        return True
    return bool(_EVERYDAY_RE.search(t))


def everyday_route(text: str) -> Dict[str, bool]:
    on = is_everyday_prompt(text)
    return {"everyday": on, "tools": not on, "web": not on, "sims": not on, "trust": not on, "planning": not on}


def estimate_tokens(obj: Any) -> int:
    if isinstance(obj, str):
        return (len(obj) + 3) // 4
    if isinstance(obj, list):
        return sum(estimate_tokens(x) for x in obj)
    if isinstance(obj, dict):
        c = obj.get("content", "")
        if isinstance(c, list):
            return 4 + sum(estimate_tokens(p.get("text", "")) + (850 if p.get("type") == "image_url" else 0) for p in c if isinstance(p, dict))
        return 4 + estimate_tokens(str(c))
    return 0


def merge_system_messages(messages: List[dict]) -> List[dict]:
    """Collapse every system message into a single leading one (deduped), keeping chat order intact.
    One system block is cheaper and models follow a single consolidated instruction set more reliably."""
    sys_parts: List[str] = []
    seen = set()
    rest: List[dict] = []
    for m in messages:
        if m.get("role") == "system" and isinstance(m.get("content"), str):
            c = m["content"].strip()
            if c and c not in seen:
                seen.add(c)
                sys_parts.append(c)
        else:
            rest.append(m)
    if not sys_parts:
        return rest
    return [{"role": "system", "content": "\n\n".join(sys_parts)}] + rest


_RESPONSE_CACHE: "OrderedDict[str, Tuple[float, str]]" = OrderedDict()
_RESPONSE_CACHE_TTL = 900.0
_RESPONSE_CACHE_MAX = 400


def response_cache_key(plan: str, model: str, text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "").strip().lower())
    return hashlib.sha256(f"{plan}|{model}|{norm}".encode("utf-8")).hexdigest()


def response_cache_get(key: str) -> Optional[str]:
    hit = _RESPONSE_CACHE.get(key)
    if hit and (time.monotonic() - hit[0]) < _RESPONSE_CACHE_TTL:
        _RESPONSE_CACHE.move_to_end(key)
        return hit[1]
    _RESPONSE_CACHE.pop(key, None)
    return None


def response_cache_set(key: str, val: str) -> None:
    _RESPONSE_CACHE[key] = (time.monotonic(), val)
    _RESPONSE_CACHE.move_to_end(key)
    while len(_RESPONSE_CACHE) > _RESPONSE_CACHE_MAX:
        _RESPONSE_CACHE.popitem(last=False)


def compact_messages_for_tpm(messages: List[dict]) -> List[dict]:
    if len(messages) <= 2:
        return messages
    sys_msgs = [m for m in messages if m.get("role") == "system"]
    chat_msgs = [m for m in messages if m.get("role") in ("user", "assistant")]
    primary = sys_msgs[0].copy() if sys_msgs else {"role": "system", "content": BASE_SYSTEM_PROMPT}
    if len(sys_msgs) > 1:
        primary["content"] += "\n\n" + "\n\n".join(str(m.get("content", ""))[:1600] for m in sys_msgs[1:])
    recent = []
    for m in chat_msgs[-2:]:
        c = m.get("content", "")
        recent.append({"role": m["role"], "content": c[:9000] if isinstance(c, str) else c})
    return [primary] + recent


def join_continuation(out: str, cont: str) -> str:
    """Append a continuation, dropping any part of it that restarts text the first chunk already contains."""
    c = cont.lstrip("\n")
    if not c.strip():
        return out
    if out.count("```") % 2 == 1:
        c = re.sub(r"^\s*```[\w-]*[ \t]*\n", "", c, count=1)  # inside an open code block: a reopened fence would split the code
    first = c.split("\n", 1)[0].strip()
    if len(first) >= 6:
        p = out.find(first)
        if p != -1:
            tail = out[p:]
            k = 0
            while k < min(len(tail), len(c)) and tail[k] == c[k]:
                k += 1
            if k >= len(first):
                c = c[k:]
    return out + c


_OR12_TRANSIENT_STATUS = frozenset({408, 502, 503, 504, 529})
_OR12_BACKOFF_S = 0.45
# Nemotron Ultra gives up after this so Gemma can start. A real timeout is not tried twice.
_OR12_PRIMARY_TIMEOUT_S = 22.0
_OR12_FALLBACK_TIMEOUT_S = 45.0
_OR12_RATE_COOLDOWN_S = 20.0
_OR12_TRANSIENT_COOLDOWN_S = 8.0
# PAID_CODING_MODEL: a single failure cools down only briefly; a second failure in a row gets the full cooldown.
_PAID_FIRST_FAIL_COOLDOWN_S = 3.0
_OR_FAIL_STREAK: Dict[str, int] = {}
_OR12_LENGTH_CONTINUE_CHARS = 180
_OR12_BLOCKED = ("laguna", "glm", "gpt-oss", "groq")


def _or12_pause(seconds: float) -> None:
    """Backoff between two tries of the same free model. Tests replace this so they do not sleep."""
    if seconds > 0:
        time.sleep(seconds)


def _or12_allowed(model_id: str) -> bool:
    """1.2 accepts :free ids, plus paid ids when ALLOW_PAID_12=1."""
    low = (model_id or "").strip().lower()
    if not low:
        return False
    if not low.endswith(":free") and os.getenv("ALLOW_PAID_12", "") != "1":
        return False
    return not any(token in low for token in _OR12_BLOCKED)


def openrouter_12_chain() -> List[str]:
    """Primary, then Gemma. No tertiary. Blocked or non-free ids are omitted rather than called."""
    seen: List[str] = []
    for mid in (OR12_ROUTE_MODEL.get(), OPENROUTER_MODEL_12, OPENROUTER_MODEL_12_FALLBACK, OPENROUTER_12_TERTIARY):
        mid = (mid or "").strip()
        if mid and mid not in seen and _or12_allowed(mid):
            seen.append(mid)
    return seen


def openrouter_12_failure_class(status: int, body_text: str) -> str:
    """rate: do not retry this model (that spends the budget that just tripped). transient: one retry. hard: stop."""
    if status == 200:
        return "ok"
    low = (body_text or "").lower()
    if status == 429 or any(s in low for s in ("rate-limited", "rate limited", "rate_limit", "too many requests")):
        return "rate"
    if status in _OR12_TRANSIENT_STATUS or any(s in low for s in ("overloaded", "provider busy", "temporarily unavailable", "bad gateway", "gateway timeout", "gateway time-out")):
        return "transient"
    return "hard"


def openrouter_12_cooldown_seconds(kind: str, retry_after: Optional[float] = None) -> float:
    """429 honors Retry-After inside 8–45s, else 20s. A gateway failure cools down briefly after its one retry."""
    if kind == "rate":
        if retry_after is not None and retry_after > 0:
            return max(8.0, min(float(retry_after), 45.0))
        return _OR12_RATE_COOLDOWN_S
    if kind == "transient":
        return _OR12_TRANSIENT_COOLDOWN_S
    return 0.0


def _retry_after_seconds(headers: Any) -> Optional[float]:
    if not headers:
        return None
    try:
        raw = headers.get("retry-after")
    except Exception:
        return None
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return float(str(raw).strip())
    except ValueError:
        return None


def _or12_transient_exc(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    if "timeout" in name or "connect" in name:
        return True
    low = str(exc).lower()
    return "timeout" in low or "temporarily unavailable" in low


def _or12_retry_transient(exc: Exception, elapsed: float, attempt: int) -> bool:
    """One short retry for an instant timeout or a gateway blip. A timeout that already waited does not stall again."""
    if attempt != 0 or not _or12_transient_exc(exc):
        return False
    blob = (type(exc).__name__ + " " + str(exc)).lower()
    if "timeout" in blob and elapsed >= 2.0:
        return False
    return True


def _openrouter_busy(status: int, body_text: str) -> bool:
    """Rate limit or a down provider on this one model. The next free 1.2 model is still called."""
    return openrouter_12_failure_class(status, body_text) in ("rate", "transient")


def _or12_read(response: Any) -> Tuple[int, str, str, str, str]:
    parsed = getattr(response, "_parsed", None)
    if parsed is not None:
        return parsed
    status = int(getattr(response, "status_code", 0) or 0)
    try:
        err_text = response.text or ""
    except Exception:
        err_text = ""
    content, finish, served = "", "", ""
    if status == 200:
        try:
            payload = response.json()
        except Exception:
            payload = {}
        if isinstance(payload, dict):
            choice = (payload.get("choices") or [{}])[0] or {}
            content = (((choice.get("message") or {}).get("content")) or "").strip()
            finish = str(choice.get("finish_reason") or "")
            served = str(payload.get("model") or "")
            if payload.get("provider"):
                served += "@" + str(payload.get("provider"))
    return status, err_text, content, finish, served


def _or12_stream_read(response: Any, conv_id: int, prefix: str = "") -> Tuple[int, str, str, str, str]:
    """Parse an OpenRouter SSE stream and publish tokens to /chat/status like Groq 1.1."""
    status = int(getattr(response, "status_code", 0) or 0)
    if status != 200:
        err_text = ""
        try:
            raw = response.read() if hasattr(response, "read") else b""
            if isinstance(raw, (bytes, bytearray)):
                err_text = raw.decode("utf-8", errors="replace")
            else:
                err_text = str(raw or "")
        except Exception:
            try:
                err_text = response.text or ""
            except Exception:
                err_text = ""
        return status, err_text, "", "", ""
    parts: List[str] = [prefix] if prefix else []
    finish = ""
    served = ""
    try:
        for line in response.iter_lines():
            if not line:
                continue
            s = line.decode("utf-8", errors="replace") if isinstance(line, (bytes, bytearray)) else str(line)
            s = s.strip()
            if not s.startswith("data:"):
                continue
            data = s[5:].strip()
            if not data or data == "[DONE]":
                if data == "[DONE]":
                    break
                continue
            try:
                payload = json.loads(data)
            except Exception:
                continue
            if not isinstance(payload, dict):
                continue
            model_name = str(payload.get("model") or "")
            provider = payload.get("provider")
            if model_name:
                served = model_name
            if provider:
                base = served or model_name
                if "@" not in base:
                    served = base + "@" + str(provider)
            choice = (payload.get("choices") or [{}])[0] or {}
            delta = choice.get("delta") or {}
            piece = delta.get("content")
            if piece:
                parts.append(str(piece))
                if conv_id:
                    chat_partial_set(conv_id, "".join(parts))
            reason = choice.get("finish_reason")
            if reason:
                finish = str(reason)
    except Exception as exc:
        assembled = "".join(parts).strip()
        if len(assembled) < 20:
            raise
        print(f"[openrouter] stream cut after {len(assembled)} chars: {type(exc).__name__}", flush=True)
    assembled = "".join(parts)
    visible = assembled.strip()
    if conv_id and visible:
        chat_partial_set(conv_id, visible)
    if prefix:
        extra = assembled[len(prefix):] if assembled.startswith(prefix) else assembled
        return status, "", extra.strip(), finish, served
    return status, "", visible, finish, served


def openrouter_12_provider(model_id: str = "") -> Dict[str, Any]:
    """Provider object for a user-visible 1.2 completion.

    The price ceiling stays at zero and provider fallbacks stay off. data_collection is omitted on every
    1.2 body. OpenRouter returns 404 for a :free id such as nvidia/nemotron-3-ultra-550b-a55b:free when the
    field is deny ("No endpoints found matching your data policy (Free model training)").
    Omitting the field is the confirmed working request. Sending allow also works for a :free id;
    deny does not. This function never sends either value.
    """
    free = (model_id or "").strip().lower().endswith(":free")
    if free:
        return {"sort": "latency", "max_price": {"prompt": 0, "completion": 0}, "allow_fallbacks": False}
    return {"sort": "latency"}


def openrouter_12_body(messages: List[dict], temperature: float, max_tokens: int, reasoning_effort: Optional[str], model_id: str, exclude_reasoning: bool = False) -> Dict[str, Any]:
    """JSON body for one free 1.2 completion. The provider object never contains data_collection deny."""
    budget = min(max(int(max_tokens or 1), 1), OPENROUTER_12_MAX_TOKENS)
    body: Dict[str, Any] = {
        "model": model_id,
        "messages": merge_system_messages(messages),
        "temperature": temperature,
        "max_tokens": budget,
        "provider": openrouter_12_provider(model_id),
    }
    if exclude_reasoning:
        body["reasoning"] = {"exclude": True}
    elif reasoning_effort in ("low", "medium", "high"):
        body["reasoning"] = {"effort": reasoning_effort, "exclude": True}
    return body


def call_openrouter(messages: List[dict], temperature: float, max_tokens: int, reasoning_effort: Optional[str], model: Optional[str] = None, ignore_cooldown: bool = False, timeout_s: Optional[float] = None, exclude_reasoning: bool = False) -> Optional[str]:
    """One free OpenRouter completion for one model id.

    A 429 cools that id down and returns immediately so the next free model still gets a real try.
    A 408/502/503/504/529 or an overload gets one short retry, then a brief cooldown. A finish_reason
    of length is one continuation when the visible text is already substantial, otherwise one
    lower-effort retry when the first pass was not already low. A still-cut short stub is a failure
    so the caller can try the next model. A still-cut substantial or fenced reply is kept as
    incomplete rather than discarded. None of these paths call Groq.
    """
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    model_id = (model or OPENROUTER_MODEL_12).strip()
    if not key or not model_id or (not ignore_cooldown and time.monotonic() < _OR_COOLDOWN_UNTIL.get(model_id, 0.0)):
        return None
    if not _or12_allowed(model_id):
        print(f"[openrouter] refused non-free model {model_id}", flush=True)
        return None
    headers = {"Authorization": f"Bearer {key}", "HTTP-Referer": os.getenv("APP_URL") or "https://astrovect.online", "X-Title": "Daedalus by AstroVectAI"}

    def post(msgs: List[dict], budget: int, effort: Optional[str], prefix: str = "") -> Any:
        body = openrouter_12_body(msgs, temperature, budget, effort, model_id, exclude_reasoning=exclude_reasoning)
        if timeout_s is not None:
            limit = timeout_s
        elif model_id == (OPENROUTER_MODEL_12 or "").strip():
            limit = _OR12_PRIMARY_TIMEOUT_S
        else:
            limit = _OR12_FALLBACK_TIMEOUT_S
        timeout = httpx.Timeout(limit, connect=5.0)
        conv_id = STREAM_CONV.get()
        if not conv_id:
            return httpx.post(OPENROUTER_URL, json=body, timeout=timeout, headers=headers)
        stream_body = dict(body)
        stream_body["stream"] = True
        with httpx.stream("POST", OPENROUTER_URL, json=stream_body, timeout=timeout, headers=headers) as response:
            parsed = _or12_stream_read(response, conv_id, prefix)

            class _Frozen:
                status_code = int(getattr(response, "status_code", 0) or 0)
                text = parsed[1]
                headers = dict(response.headers)
                _parsed = parsed

            return _Frozen()

    def cool(kind: str, response: Any) -> None:
        seconds = openrouter_12_cooldown_seconds(kind, _retry_after_seconds(getattr(response, "headers", None)))
        if PAID_CODING_MODEL and model_id == PAID_CODING_MODEL:
            _OR_FAIL_STREAK[model_id] = _OR_FAIL_STREAK.get(model_id, 0) + 1
            if _OR_FAIL_STREAK[model_id] == 1:
                seconds = min(seconds, _PAID_FIRST_FAIL_COOLDOWN_S)
        if seconds > 0:
            _OR_COOLDOWN_UNTIL[model_id] = time.monotonic() + seconds

    def accept(content: str, finish: str, served: str) -> Optional[str]:
        if content and finish != "length":
            _LLM_TL.model = "openrouter:" + (served or model_id)
            _OR_FAIL_STREAK.pop(model_id, None)
            return content
        return None

    def keep_truncated(text: str, served: str) -> Optional[str]:
        """Keep a useful length-cut reply. Short stubs still fail so the next model can try."""
        body = (text or "").strip()
        if not body:
            return None
        if len(body) < _OR12_LENGTH_CONTINUE_CHARS and "```" not in body:
            return None
        mark_reply_incomplete()
        _LLM_TL.model = "openrouter:" + (served or model_id)
        _OR_FAIL_STREAK.pop(model_id, None)
        return text

    response = None
    status, err_text, content, finish, served = 0, "", "", "", ""
    for attempt in range(2):
        started = time.monotonic()
        try:
            response = post(messages, max_tokens, reasoning_effort)
        except Exception as exc:
            if _or12_retry_transient(exc, time.monotonic() - started, attempt):
                print(f"[openrouter] {type(exc).__name__} on {model_id}; retrying once", flush=True)
                _or12_pause(_OR12_BACKOFF_S)
                continue
            print(f"[openrouter] {type(exc).__name__} on {model_id}", flush=True)
            return None
        status, err_text, content, finish, served = _or12_read(response)
        kind = openrouter_12_failure_class(status, err_text)
        if kind == "ok":
            break
        if kind == "rate":
            cool("rate", response)
            print(f"[openrouter] rate {status} on {model_id}; next free model still runs", flush=True)
            return None
        if kind == "transient" and attempt == 0:
            print(f"[openrouter] transient {status} on {model_id}; retrying once", flush=True)
            _or12_pause(_OR12_BACKOFF_S)
            continue
        if kind == "transient":
            cool("transient", response)
            print(f"[openrouter] transient {status} on {model_id} after retry", flush=True)
            return None
        print(f"[openrouter] status {status} on {model_id}", flush=True)
        return None
    else:
        return None

    if finish == "length" and len(content) >= _OR12_LENGTH_CONTINUE_CHARS:
        print(f"[openrouter] length cutoff on {model_id}; continuing once", flush=True)
        cont_msgs = list(messages) + [
            {"role": "assistant", "content": content},
            {"role": "user", "content": "Continue exactly where you stopped. No repetition, no preamble."},
        ]
        try:
            cont = post(cont_msgs, OPENROUTER_12_MAX_TOKENS, "low", prefix=content)
        except Exception as exc:
            print(f"[openrouter] continuation {type(exc).__name__} on {model_id}", flush=True)
            return None
        c_status, c_err, c_text, c_finish, c_served = _or12_read(cont)
        c_kind = openrouter_12_failure_class(c_status, c_err)
        if c_kind == "rate":
            cool("rate", cont)
            return None
        if c_kind != "ok":
            return None
        joined = join_continuation(content, c_text).strip()
        done = accept(joined, c_finish, c_served or served)
        if done:
            return done
        print(f"[openrouter] continuation still cut off on {model_id}", flush=True)
        kept = keep_truncated(joined or content, c_served or served)
        if kept:
            return kept
        return None

    if (not content or finish == "length") and reasoning_effort in ("medium", "high"):
        print(f"[openrouter] short cutoff on {model_id}; one low-effort retry", flush=True)
        try:
            retry = post(messages, OPENROUTER_12_MAX_TOKENS, "low")
        except Exception as exc:
            print(f"[openrouter] low-effort retry {type(exc).__name__} on {model_id}", flush=True)
            return None
        r_status, r_err, r_text, r_finish, r_served = _or12_read(retry)
        r_kind = openrouter_12_failure_class(r_status, r_err)
        if r_kind == "rate":
            cool("rate", retry)
            return None
        if r_kind == "ok":
            done = accept(r_text, r_finish, r_served or served)
            if done:
                return done
            if r_text and r_finish == "length":
                kept = keep_truncated(r_text, r_served or served)
                if kept:
                    return kept
        if content:
            kept = keep_truncated(content, served)
            if kept:
                return kept
        return None

    done = accept(content, finish, served)
    if done:
        return done
    if content and finish == "length":
        kept = keep_truncated(content, served)
        if kept:
            print(f"[openrouter] incomplete answer kept on {model_id}", flush=True)
            return kept
    print(f"[openrouter] incomplete answer on {model_id}", flush=True)
    return None


class AgentModelError(Exception):
    """A Pilot or Commander OpenRouter call failed. Callers must not substitute another model."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def agent_model_for_version(version: str) -> str:
    if version == "astra":
        return AGENT_PLAN_CONFIG["commander"]["model"]
    return AGENT_PLAN_CONFIG["pilot"]["model"]


def _openrouter_key() -> str:
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise AgentModelError("OPENROUTER_API_KEY is not configured on the server.", 503)
    return key


def _openrouter_headers() -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {_openrouter_key()}",
        "Content-Type": "application/json",
        "HTTP-Referer": os.getenv("APP_URL") or "https://astrovect.online",
        "X-Title": "Daedalus by AstroVectAI",
    }


def call_openrouter_text(version: str, messages: List[dict], temperature: float, max_tokens: int) -> Tuple[str, Dict[str, int]]:
    """Chat completion on Sol or Astra. Reads OPENROUTER_API_KEY and never substitutes a Groq model."""
    model = agent_model_for_version(version)
    body = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max(1, min(int(max_tokens or 1024), 32000)),
        "provider": {"data_collection": "deny"},
    }
    try:
        r = httpx.post(OPENROUTER_URL, json=body, headers=_openrouter_headers(), timeout=httpx.Timeout(90.0, connect=5.0))
    except AgentModelError:
        raise
    except Exception as e:
        raise AgentModelError(f"The {model} request failed ({type(e).__name__}).", 502)
    if r.status_code != 200:
        raise AgentModelError(f"The {model} request failed ({r.status_code}).", 502)
    try:
        j = r.json()
    except ValueError:
        raise AgentModelError(f"{model} returned a response that was not JSON.", 502)
    ch = (j.get("choices") or [{}])[0]
    out = ((ch.get("message") or {}).get("content") or "").strip()
    if not out:
        raise AgentModelError(f"{model} returned an empty reply.", 502)
    usage = j.get("usage") or {}
    return out, {"prompt_tokens": int(usage.get("prompt_tokens") or 0), "completion_tokens": int(usage.get("completion_tokens") or 0)}


def _strict_groq_120b(msgs: List[dict], temp: float, mt: int, eff: Optional[str]) -> Optional[str]:
    """Groq 120B only: one pass over the keys, a brief wait for a cooling key, then one retry. None when it stays unavailable."""
    for attempt in range(2):
        try:
            out = _call_llm_cascade(MODEL_PAID, msgs, temp, mt, False, eff, strict=True)
            if out and out.strip():
                return out
        except Exception as e:
            print(f"[strict] groq 120b attempt {attempt + 1} failed: {type(e).__name__}", flush=True)
        if attempt == 0:
            ready_at = min([_KEY_COOLDOWN_UNTIL.get((i, MODEL_PAID), 0.0) for i in range(len(groq_clients))] or [0.0])
            time.sleep(min(3.0, max(0.5, ready_at - time.monotonic())))
    return None


_EFFORT_ORDER = ("low", "medium", "high")


def cap_free_12_reasoning(effort: Optional[str], complexity: str) -> str:
    """Free 1.2 reasoning stays at the configured ceiling. Trivial stays low. Anything that is not hard stays at most medium."""
    cap = OPENROUTER_12_REASONING if OPENROUTER_12_REASONING in _EFFORT_ORDER else "medium"
    if (complexity or "") == "trivial":
        chosen = "low"
    elif (complexity or "") != "hard":
        asked = effort if effort in _EFFORT_ORDER else "medium"
        chosen = asked if _EFFORT_ORDER.index(asked) <= _EFFORT_ORDER.index("medium") else "medium"
    else:
        chosen = effort if effort in _EFFORT_ORDER else cap
    if _EFFORT_ORDER.index(chosen) > _EFFORT_ORDER.index(cap):
        chosen = cap
    return chosen


def premium_12_max_tokens(requested: int, complexity: str) -> int:
    """The user-visible 1.2 call uses OPENROUTER_12_MAX_TOKENS so a reasoning model can finish. Trivial chat stays short."""
    if (complexity or "") == "trivial":
        return min(int(requested or 800), 800)
    return OPENROUTER_12_MAX_TOKENS


def _strict_12_budget(mt: int) -> int:
    """Helpers that ask for a short completion still get enough room that a reasoning model is not cut off mid-answer."""
    ceiling = OPENROUTER_12_MAX_TOKENS
    asked = int(mt or 0)
    if asked >= ceiling:
        return ceiling
    if asked < 4096:
        return min(4096, ceiling)
    return min(asked, ceiling)


def _strict_call(tier: str, msgs: List[dict], temp: float, mt: int, eff: Optional[str]) -> str:
    """1.2: OpenRouter primary, then the free fallback. 1.1: Groq 120B only. Raises DaedalusBusy when that tier's models do not answer."""
    if tier == "1.2":
        effort = cap_free_12_reasoning(eff, "hard" if eff == "high" else "standard")
        budget = _strict_12_budget(mt)
        seen: List[str] = []
        for model_id in openrouter_12_chain():
            if model_id in seen:
                continue
            seen.append(model_id)
            _LLM_TL.model = None
            out = call_openrouter(msgs, temp, budget, effort, model=model_id)
            if out and out.strip():
                return out
        _LLM_TL.model = None
        if STRICT_RAISE.get():
            raise DaedalusBusy(BUSY_MESSAGE)
        return ""
    _LLM_TL.model = None
    out = _strict_groq_120b(msgs, temp, mt, eff)
    if out and out.strip():
        _LLM_TL.model = MODEL_PAID
        return out
    _LLM_TL.model = None
    if STRICT_RAISE.get():
        raise DaedalusBusy(BUSY_MESSAGE)
    return ""  # a helper pass keeps the main answer when the tier's model is unavailable


def retry_free_12_once(messages: List[dict], temperature: float, max_tokens: int, effort: Optional[str]) -> str:
    """One short try of each free 1.2 model after both were rate-limited or busy. Raises DaedalusBusy."""
    for model_id in openrouter_12_chain():
        out = call_openrouter(messages, temperature, max_tokens, effort, model=model_id, ignore_cooldown=True, timeout_s=8.0)
        if out and out.strip():
            served = SERVED_MODELS.get()
            if served is not None and getattr(_LLM_TL, "model", None):
                served.append(_LLM_TL.model)
            return out
    raise DaedalusBusy(BUSY_MESSAGE)


async def _note_still_working(conv_id: int) -> None:
    try:
        await asyncio.sleep(8)
    except asyncio.CancelledError:
        return
    if chat_status_get(conv_id) != BUSY_STATUS:
        chat_status_set(conv_id, STILL_WORKING_STATUS)


async def answer_or_busy_retry(version: str, active_model: str, messages: List[dict], temperature: float, max_out: int, effort: Optional[str], conv_id: int) -> Tuple[str, bool]:
    """Return (reply, failed). A failed 1.2 turn shows busy, retrying… and tries each free model once more."""
    note = asyncio.create_task(_note_still_working(conv_id))
    STRICT_RAISE.set(True)
    try:
        try:
            raw = await asyncio.to_thread(call_llm_with_failover, active_model, messages, temperature, max_out, False, effort)
            return raw or "", False
        except DaedalusBusy:
            if version != "1.2":
                return "", True
            chat_status_set(conv_id, BUSY_STATUS)
            raw = ""
            try:
                await asyncio.sleep(0.8)
                raw = await asyncio.wait_for(
                    asyncio.to_thread(retry_free_12_once, messages, temperature, max_out, effort),
                    timeout=16.0,
                )
            except (DaedalusBusy, asyncio.TimeoutError):
                raw = ""
            finally:
                chat_status_set(conv_id, "")
            return raw or "", not (raw or "").strip()
    finally:
        note.cancel()
        STRICT_RAISE.set(False)
        if chat_status_get(conv_id) == STILL_WORKING_STATUS:
            chat_status_set(conv_id, "")


def call_llm_with_failover(*args, **kwargs) -> str:
    _LLM_TL.model = None
    out = None
    model = kwargs.get("model", args[0] if args else "")
    tier = STRICT_TIER.get()
    if tier and not kwargs.get("vision_mode", args[4] if len(args) > 4 else False) and ("120b" in (model or "") or "qwen" in (model or "")):
        out = _strict_call(tier, kwargs.get("messages", args[1] if len(args) > 1 else []), kwargs.get("temperature", args[2] if len(args) > 2 else 0.2),
                           kwargs.get("max_tokens", args[3] if len(args) > 3 else 8000), kwargs.get("reasoning_effort", args[5] if len(args) > 5 else None))
        served = SERVED_MODELS.get()
        if served is not None and _LLM_TL.model:
            served.append(_LLM_TL.model)
        return out
    paid_skip = ""
    if PAID_CODING_MODEL and model == PAID_CODING_MODEL and "gpt-oss" not in model.lower():
        paid_msgs = kwargs.get("messages", args[1] if len(args) > 1 else [])
        if kwargs.get("vision_mode", args[4] if len(args) > 4 else False) or _messages_include_image(paid_msgs):
            # Image turns always go to Daedalus Vision, never the paid text model.
            if len(args) > 4:
                args = args[:4] + (True,) + args[5:]
            else:
                kwargs["vision_mode"] = True
        else:
            left = _OR_COOLDOWN_UNTIL.get(model, 0.0) - time.monotonic()
            if left > 0:
                paid_skip = f"cooldown {left:.0f}s left"
            elif not os.getenv("OPENROUTER_API_KEY", "").strip():
                paid_skip = "OPENROUTER_API_KEY is not set"
            elif not _or12_allowed(model):
                paid_skip = "paid model refused (ALLOW_PAID_12 is off)"
            else:
                out = call_openrouter(paid_msgs, kwargs.get("temperature", args[2] if len(args) > 2 else 0.2), kwargs.get("max_tokens", args[3] if len(args) > 3 else 8000), kwargs.get("reasoning_effort", args[5] if len(args) > 5 else None), model=model)
                if out:
                    _LLM_TL.model = "openrouter:" + model
                else:
                    paid_skip = "OpenRouter call failed (see the [openrouter] line above)"
    if USE_OPENROUTER.get() and "120b" in (model or "") and not kwargs.get("vision_mode", args[4] if len(args) > 4 else False):
        msgs = kwargs.get("messages", args[1] if len(args) > 1 else [])
        temp = kwargs.get("temperature", args[2] if len(args) > 2 else 0.2)
        mt = kwargs.get("max_tokens", args[3] if len(args) > 3 else 8000)
        eff = kwargs.get("reasoning_effort", args[5] if len(args) > 5 else None)
        out = call_openrouter(msgs, temp, mt, eff)
    if out is None:
        out = _call_llm_cascade(*args, **kwargs)
        if paid_skip:
            print(f"[paid-coding] {model} skipped: {paid_skip}; replaced by {_LLM_TL.model or 'unknown'}", flush=True)
    served = SERVED_MODELS.get()
    if served is not None and _LLM_TL.model:
        served.append(_LLM_TL.model)
    return out


def _messages_include_image(messages: List[dict]) -> bool:
    """True when a turn carries an image the vision model is allowed to see."""
    for msg in messages or []:
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    return True
                url = ""
                if isinstance(part, dict):
                    image = part.get("image_url")
                    url = image.get("url") if isinstance(image, dict) else ""
                if isinstance(url, str) and url.startswith("data:image/"):
                    return True
        elif isinstance(content, str) and content.lstrip().startswith("data:image/"):
            return True
    return False


class GroqStreamCut(RuntimeError):
    """A Groq stream broke after some tokens. Treated as a failure; the partial text is kept only as a last resort."""

    def __init__(self, partial: str, cause: Exception):
        super().__init__(f"groq stream cut after {len(partial)} chars: {type(cause).__name__}")
        self.partial = partial


STREAM_CUT_NOTE = "\n\n_(This reply was cut off by a connection problem. Ask me to continue.)_"


def _groq_complete(g_client, **kwargs) -> Tuple[str, str]:
    """One Groq completion. When STREAM_CONV is set, tokens are written to /chat/status as they arrive."""
    conv_id = STREAM_CONV.get()
    if not conv_id:
        comp = g_client.chat.completions.create(**kwargs)
        return (comp.choices[0].message.content or ""), getattr(comp.choices[0], "finish_reason", "") or ""
    kwargs = dict(kwargs)
    kwargs["stream"] = True
    parts: List[str] = []
    finish = ""
    try:
        stream = g_client.chat.completions.create(**kwargs)
        for chunk in stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            ch = choices[0]
            delta = getattr(ch, "delta", None)
            piece = getattr(delta, "content", None) if delta is not None else None
            if piece:
                parts.append(piece)
                chat_partial_set(conv_id, "".join(parts))
            reason = getattr(ch, "finish_reason", None)
            if reason:
                finish = reason
        return "".join(parts), finish
    except Exception as exc:
        if parts:
            raise GroqStreamCut("".join(parts), exc)
        kwargs.pop("stream", None)
        comp = g_client.chat.completions.create(**kwargs)
        return (comp.choices[0].message.content or ""), getattr(comp.choices[0], "finish_reason", "") or ""


def _call_llm_cascade(
    model: str, messages: List[dict], temperature: float = 0.2, max_tokens: int = 8000,
    vision_mode: bool = False, reasoning_effort: Optional[str] = None, strict: bool = False,
) -> str:
    last_err = None
    n_clients = len(groq_clients)
    if n_clients == 0:
        raise RuntimeError("No GROQ_API_KEY configured.")
    if not vision_mode:
        messages = merge_system_messages(messages)

    if vision_mode:
        for idx in _next_key_order(VISION_MODEL):
            try:
                comp = groq_clients[idx].chat.completions.create(
                    model=VISION_MODEL, messages=messages, temperature=temperature, max_tokens=max_tokens
                )
                out = comp.choices[0].message.content
                if out:
                    _LLM_TL.model = VISION_MODEL
                    return out
            except Exception as e:
                last_err = e
                if _is_rate_limit(e):
                    _mark_rate_limited(idx, VISION_MODEL, e)
        if last_err:
            raise last_err
        raise RuntimeError("Daedalus Vision is temporarily busy.")

    # Pure Groq Model Cascade: 120b -> qwen3.8-27b -> 20b across all Groq keys
    if strict:
        model_cascade = [MODEL_PAID]
    elif "120b" in model:
        model_cascade = list(GROQ_PRIMARY_FALLBACK_POOL)
        if HOLD_PRIMARY.get():
            model_cascade = [model, "wait", model] + model_cascade[1:]
    elif "qwen" in model:
        model_cascade = [VISION_MODEL, MODEL_PAID, MODEL_FREE]
    else:
        # Free text stays on 1.0. The vision model is only a fallback when the turn itself contains an image.
        model_cascade = [MODEL_FREE, VISION_MODEL] if _messages_include_image(messages) else [MODEL_FREE]

    t_call = time.monotonic()
    best_partial = ""
    for target_model in model_cascade:
        if target_model == "wait":
            # 1.1/1.2: a short wait for a 120B key beats a weaker answer from a fallback model.
            ready_at = min([_KEY_COOLDOWN_UNTIL.get((i, model), 0.0) for i in range(n_clients)] or [0.0])
            pause = ready_at - time.monotonic()
            if 0 < pause <= _PRIMARY_WAIT_MAX_S and time.monotonic() - t_call + pause < 40.0:
                print(f"[failover] waiting {pause:.1f}s for {model}", flush=True)
                time.sleep(pause + 0.2)
            continue
        hit_tpm_too_large = False
        _LLM_TL.model = target_model
        # A fallback 20B at medium effort burns its whole budget on reasoning and then needs slow continuations.
        extra = _model_kwargs(target_model, "low" if (target_model == MODEL_FREE and target_model != model_cascade[0]) else reasoning_effort)
        cap = _fit_cap(target_model, messages, min(max_tokens, 32768 if "gpt-oss" in target_model else 8192))
        min_useful = min(1536, max_tokens)
        if cap < min_useful:
            # A fallback squeezed to a few hundred tokens ships truncated code and half answers; try the next model instead.
            continue
        for idx in _next_key_order(target_model):
            g_client = groq_clients[idx]
            try:
                out, finish = _groq_complete(g_client, model=target_model, messages=messages, temperature=temperature, max_tokens=cap, **extra)
                downgrade = {"high": "medium", "medium": "low"}
                while not out.strip() and (extra.get("extra_body") or {}).get("reasoning_effort") in downgrade:
                    # Reasoning consumed the whole output budget; retry with less deliberation so the user gets an answer.
                    extra = {"extra_body": {"reasoning_effort": downgrade[extra["extra_body"]["reasoning_effort"]]}}
                    out, finish = _groq_complete(g_client, model=target_model, messages=messages, temperature=temperature, max_tokens=cap, **extra)
                t_cont = time.monotonic()
                rounds = 0
                while should_continue_cut_off(finish, time.monotonic() - t_cont, rounds):
                    rounds += 1
                    # The token cap cut the answer off. Continue from this chunk; the clock above does not include the first call.
                    try:
                        cont = g_client.chat.completions.create(
                            model=target_model,
                            messages=messages + [{"role": "assistant", "content": out}, {"role": "user", "content": "Continue exactly where you stopped. No repetition, no preamble."}],
                            temperature=temperature, max_tokens=cap, **_model_kwargs(target_model, "low"),
                        )
                        out = join_continuation(out, cont.choices[0].message.content or "")
                        finish = getattr(cont.choices[0], "finish_reason", "")
                    except Exception as cont_e:
                        last_err = cont_e
                        break
                if out.strip():
                    if str(finish).lower() == "length" and (len(out) >= _OR12_LENGTH_CONTINUE_CHARS or "```" in out):
                        mark_reply_incomplete()
                    return out
                last_err = RuntimeError("Empty completion")
                continue
            except Exception as e:
                last_err = e
                if isinstance(e, GroqStreamCut):
                    print(f"[groq] {e} on {target_model}; trying the next key/model", flush=True)
                    if len(e.partial) > len(best_partial):
                        best_partial = e.partial
                    continue
                err_s = str(e).lower()
                if "reasoning_effort" in err_s and extra:
                    extra = {}
                    try:
                        comp = g_client.chat.completions.create(model=target_model, messages=messages, temperature=temperature, max_tokens=cap)
                        return comp.choices[0].message.content or ""
                    except Exception as inner_e:
                        last_err = inner_e
                        continue
                if "tool_use_failed" in err_s or "tool choice is none" in err_s or "browser.run" in err_s:
                    try:
                        no_tool_msgs = merge_system_messages(messages + [{"role": "system", "content": "Do NOT call any tools or functions. Output plain text/markdown only."}])
                        comp = g_client.chat.completions.create(model=target_model, messages=no_tool_msgs, temperature=temperature, max_tokens=cap, **extra)
                        return comp.choices[0].message.content or ""
                    except Exception as inner_e:
                        last_err = inner_e
                        continue
                if ("413" in err_s or "too large" in err_s) and _learn_tpm_limit(target_model, e):
                    new_cap = _fit_cap(target_model, messages, cap)
                    if min_useful <= new_cap < cap:
                        cap = new_cap
                        try:
                            comp = g_client.chat.completions.create(model=target_model, messages=messages, temperature=temperature, max_tokens=cap, **extra)
                            out = comp.choices[0].message.content or ""
                            if out.strip():
                                return out
                        except Exception as inner_e:
                            last_err = inner_e
                if "413" in err_s or "too large" in err_s or "context_length" in err_s:
                    hit_tpm_too_large = True
                    if "rate" in err_s and "limit" in err_s:
                        _mark_rate_limited(idx, target_model, e)
                    continue
                if _is_rate_limit(e):
                    _mark_rate_limited(idx, target_model, e)
                continue

        if hit_tpm_too_large:
            compacted = compact_messages_for_tpm(messages)
            for idx in _next_key_order(target_model):
                try:
                    comp = groq_clients[idx].chat.completions.create(model=target_model, messages=compacted, temperature=temperature, max_tokens=min(cap, 4096), **extra)
                    return comp.choices[0].message.content or ""
                except Exception as e:
                    last_err = e
                    if _is_rate_limit(e):
                        _mark_rate_limited(idx, target_model, e)

    if best_partial.strip():
        print(f"[groq] every retry failed; returning a flagged partial reply ({len(best_partial)} chars)", flush=True)
        return best_partial + STREAM_CUT_NOTE
    if last_err:
        raise last_err
    raise RuntimeError("All Groq API keys are currently busy.")


def _safe_range(*args: int):
    if len(args) == 1 and abs(args[0]) > 5000:
        raise ValueError("Range limit exceeded")
    if len(args) >= 2 and abs(args[1] - args[0]) > 5000:
        raise ValueError("Range limit exceeded")
    return range(*args)


def _ts_quad(f, a: float, b: float) -> float:
    """Tanh-sinh quadrature on a finite interval; robust to endpoint singularities."""
    c, d = (b + a) / 2.0, (b - a) / 2.0
    prev = None
    for level in range(3, 10):
        h = 2.0 ** -level
        total, k = 0.0, 0
        while True:
            t = k * h
            u = math.pi / 2 * math.sinh(t)
            ch = math.cosh(u)
            x, w = math.tanh(u), math.pi / 2 * math.cosh(t) / (ch * ch)
            if w < 1e-300 or 1 - abs(x) < 1e-16:
                break
            for xx in ((x,) if k == 0 else (x, -x)):
                xv = c + d * xx
                if a < xv < b:
                    total += w * f(xv)
            k += 1
            if k > 4000:
                break
        val = total * h * d
        if prev is not None and abs(val - prev) <= 1e-12 * max(1.0, abs(val)):
            return val
        prev = val
    return prev


def integrate(f, a: float, b: float) -> float:
    """Definite integral of f from a to b; a or b may be +/-inf (mapped to a finite interval)."""
    if a == b:
        return 0.0
    if a > b:
        return -integrate(f, b, a)
    if math.isinf(a) and math.isinf(b):
        return integrate(f, -math.inf, 0.0) + integrate(f, 0.0, math.inf)
    if math.isinf(b):
        g = lambda t: f(a + t / (1.0 - t)) / ((1.0 - t) ** 2)
        return sum(_ts_quad(g, lo, hi) for lo, hi in ((0.0, 0.5), (0.5, 0.9), (0.9, 0.99), (0.99, 1.0)))
    if math.isinf(a):
        return integrate(lambda x: f(-x), -b, math.inf)
    n = 8
    step = (b - a) / n
    return sum(_ts_quad(f, a + i * step, a + (i + 1) * step) for i in range(n))


def nsum(f, start: int, end: Optional[int] = None) -> float:
    """Sum f(n) for n = start..end (end None means until terms are negligible, at most 2e5 terms)."""
    total, n = 0.0, int(start)
    stop = int(end) if end is not None else int(start) + 200000
    small = 0
    while n <= stop:
        term = f(n)
        total += term
        small = small + 1 if end is None and abs(term) < 1e-17 * max(1.0, abs(total)) else 0
        if small > 20:
            break
        n += 1
    return total


SAFE_MATH_NAMESPACE: Dict[str, Any] = {
    "math": math, "cmath": cmath, "statistics": statistics,
    "pi": math.pi, "e": math.e, "tau": math.tau, "inf": math.inf,
    "sqrt": math.sqrt, "cbrt": getattr(math, "cbrt", lambda x: x ** (1.0 / 3.0)),
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan, "atan2": math.atan2,
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "degrees": math.degrees, "radians": math.radians,
    "log": math.log, "ln": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp,
    "pow": pow, "abs": abs, "round": round, "min": min, "max": max, "sum": sum, "len": len, "range": _safe_range,
    "list": list, "dict": dict, "tuple": tuple, "set": set, "float": float, "int": int, "str": str, "bool": bool,
    "G_SI": 6.67430e-11, "c_SI": 299792458.0, "h_SI": 6.62607015e-34, "k_B": 1.380649e-23,
    "R_EARTH_KM": 6378.137, "R_EARTH_M": 6378137.0, "MU_EARTH_KM3_S2": 398600.4418, "MU_EARTH_M3_S2": 3.986004418e14,
    "J2_EARTH": 1.08262668e-3, "G0_M_S2": 9.80665,
    "integrate": integrate, "quad": integrate, "nsum": nsum, "erf": math.erf, "erfc": math.erfc, "gamma": math.gamma,
    "lgamma": math.lgamma, "factorial": math.factorial, "comb": math.comb, "gcd": math.gcd, "isqrt": math.isqrt, "floor": math.floor, "ceil": math.ceil,
}

ALLOWED_AST_NODES = (
    ast.Module, ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.For, ast.If, ast.Pass,
    ast.FunctionDef, ast.Return, ast.Lambda, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp,
    ast.Call, ast.Constant, ast.Name, ast.Load, ast.Store, ast.Subscript, getattr(ast, "Index", ast.AST), ast.Slice, ast.Attribute,
    ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp, ast.GeneratorExp, ast.comprehension,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd,
    ast.Not, ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.arg, ast.arguments,
    ast.JoinedStr, ast.FormattedValue,
)


_SYMPY_NS: Optional[Dict[str, Any]] = None
_SYMBOL_NAMES = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:[ ,]+[A-Za-z][A-Za-z0-9_]*)*$")


def _no_strings(fn):
    def guarded(*args, **kwargs):
        def check(v):
            if isinstance(v, str):
                raise ValueError("string arguments are not allowed in the sandbox")
            if isinstance(v, (list, tuple, set)):
                for x in v:
                    check(x)
            if isinstance(v, dict):
                for x in list(v.keys()) + list(v.values()):
                    check(x)
        for a in list(args) + list(kwargs.values()):
            check(a)
        return fn(*args, **kwargs)
    return guarded


def sympy_namespace() -> Dict[str, Any]:
    """Exact-math helpers (lazy import). Every callable rejects string arguments, so no text is ever parsed by sympify."""
    global _SYMPY_NS
    if _SYMPY_NS is None:
        try:
            import sympy as sp
        except Exception:
            _SYMPY_NS = {}
            return _SYMPY_NS
        def symbols(names, **kw):
            if not isinstance(names, str) or not _SYMBOL_NAMES.match(names.strip()):
                raise ValueError("bad symbol names")
            return sp.symbols(names, **{k: v for k, v in kw.items() if k in ("real", "positive", "integer")})
        ns = {n: _no_strings(getattr(sp, n)) for n in (
            "Matrix", "Rational", "nsimplify", "simplify", "factor", "expand", "solve", "roots", "Poly", "limit", "summation", "diff",
            "series", "apart", "together", "N", "Eq", "eye", "zeros", "det", "binomial", "Sum", "Integral",
        )}
        ns.update({"symbols": symbols, "oo": sp.oo, "I": sp.I, "E": sp.E, "S": sp.S, "sym_pi": sp.pi, "sym_sqrt": _no_strings(sp.sqrt),
                   "sym_integrate": _no_strings(sp.integrate), "sym_sin": sp.sin, "sym_cos": sp.cos, "sym_exp": sp.exp, "sym_log": sp.log})
        _SYMPY_NS = ns
    return _SYMPY_NS


def _is_sympy_obj(v: Any) -> bool:
    return type(v).__module__.split(".")[0] == "sympy"


def execute_safe_math_sandbox(code_str: str) -> Optional[str]:
    if not code_str or len(code_str) > 3500:
        return None
    try:
        tree = ast.parse(code_str, mode="exec")
        loop_count = 0
        for node in ast.walk(tree):
            if not isinstance(node, ALLOWED_AST_NODES):
                return None
            if isinstance(node, (ast.For, ast.comprehension)):
                loop_count += 1
                if loop_count > 2:
                    return None
            if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id in ("symbols", "print", "round", "str", "float", "int")):
                if any(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in list(node.args) + [k.value for k in node.keywords]):
                    return None
            if (isinstance(node, ast.Name) and node.id.startswith("__")) or (isinstance(node, ast.Attribute) and node.attr.startswith("__")):
                return None
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
                if isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float)) and abs(node.right.value) > 10_000:
                    return None
        printed_lines: List[str] = []
        local_env: Dict[str, Any] = {}
        sandbox_globals = {
            "__builtins__": {},
            **(sympy_namespace() if re.search(r"\b(?:Matrix|symbols|Rational|nsimplify|solve|roots|sym_\w+|summation|limit|factor|simplify)\b", code_str) else {}),
            **SAFE_MATH_NAMESPACE,
            "print": lambda *args: printed_lines.append(" ".join(str(a) for a in args)),
        }
        exec(compile(tree, filename="<sandbox>", mode="exec"), sandbox_globals, local_env)
        def show(v: Any) -> Optional[str]:
            if isinstance(v, float):
                return f"{v:.10g}"
            if _is_sympy_obj(v):
                try:
                    if getattr(v, "is_number", False) and any(getattr(a, "is_Float", False) for a in v.atoms()):
                        return f"{float(v):.10g}"
                except Exception:
                    pass
                txt = str(v)
                if re.search(r"\d\.\d{4,}", txt) and re.search(r"[a-zA-Z]", txt):
                    return None  # float-laden symbolic expression: noise the model would copy into prose
                return txt.replace("**", "^")[:300]
            if isinstance(v, (list, tuple, dict)) and any(_is_sympy_obj(x) for x in (v.keys() if isinstance(v, dict) else v)):
                return str(v).replace("**", "^")[:300]
            return repr(v)
        captured = []
        for k, v in local_env.items():
            if k.startswith("_") or not (_is_sympy_obj(v) or (not callable(v) and isinstance(v, (int, float, complex, str, list, dict, tuple)))):
                continue
            sv = show(v)
            if isinstance(v, str) or (k.lower().endswith(("_4sf", "_sf", "_rounded", "_box", "_str", "_fmt"))):
                continue
            if sv is not None:
                captured.append(f"• `{k}` = `{sv}`")
        for pl in printed_lines[:10]:
            pl = re.sub(r"\s+#.*$", "", pl)
            if not re.search(r"\d", pl):
                continue
            pl = re.sub(r"(?<![\w.])-?\d+\.\d{11,}(?:e[-+]?\d+)?", lambda m: f"{float(m.group(0)):.10g}", pl)
            captured.append(f"• `output`: `{pl}`")
        return "\n".join(captured[:20]) if captured else None
    except Exception:
        return None


def needs_deterministic_math_sandbox(user_text: str) -> bool:
    lower = user_text.lower()
    triggers = ["evaluate", "significant figures", "sig figs", "decimal value", "numerically", "∫", "period of", "how long", "how fast", "calculate", "compute", "orbital velocity", "orbital period", "inclination", "delta-v", "vis-viva", "tsiolkovsky", "precession", "j2", "escape velocity", "altitude of", "km/s", "m/s", "solve for", "integral", "derivative", "eigenvalue", "wavelength", "frequency", "kinetic energy", "reynolds", "mach", "thrust", "hohmann", "cycloid", "brachistochrone"]
    return any(t in lower for t in triggers) or bool(re.search(r"\b\d+(?:\.\d+)?\s*(?:km|m/s|kg|hz|ghz|ev|kelvin|mol|rad|deg)\b", lower))


_LIVE_DATA_CLAUSE = re.compile(
    r"[^\.\n;?!]*\b(?:price|btc|bitcoin|eth|ethereum|crypto|stock|ticker|weather|forecast|news|headline|latest|today|current(?:ly)?\s+(?:price|value|rate))\b[^\.\n;?!]*[\.\n;?!]?",
    re.IGNORECASE,
)


# A trailing live-data phrase ("and the live BTC price", "+ bitcoin", "with the weather").
# It stops at the live noun so a computable clause later in the same sentence is kept.
_LIVE_TAIL = re.compile(
    r"(?i)(?:[,;]\s*|\s+\+\s*|\s+and\s+|\s+plus\s+|\s+with\s+|\s+along\s+with\s+|\s+also\s+)?"
    r"(?:(?:what(?:'s|\s+is)|tell(?:\s+me)?|give(?:\s+me)?|show(?:\s+me)?|get|fetch)\s+)?"
    r"(?:the\s+)?"
    r"(?:"
    r"(?:current|live|latest|today'?s|real-?time)\s+(?:btc|bitcoin|eth|ethereum|crypto|stock|ticker|price|weather|forecast|news|headline)\b"
    r"|(?:btc|bitcoin|eth|ethereum|crypto|stock|ticker)\b(?:\s+price)?"
    r"|(?:weather|forecast|news|headline)\b"
    r")"
    r"(?:\s+(?:in|to|for)\s+[A-Za-z]{2,12})?(?:\s+(?:please|now|today))?"
)


def extract_math_portion(user_text: str) -> str:
    """Drop only the live-data phrase so a mixed prompt still yields the computable physics."""
    text = user_text or ""
    if not text or (not _LIVE_DATA_CLAUSE.search(text) and not _LIVE_TAIL.search(text)):
        return text
    kept = []
    for sent in re.split(r"\n+|(?<=[.?!])\s+", text):
        stripped = sent
        for _ in range(4):
            nxt = _LIVE_TAIL.sub(" ", stripped)
            if nxt == stripped:
                break
            stripped = nxt
        stripped = re.sub(r"\s+", " ", stripped).strip(" ,;+")
        if stripped and needs_deterministic_math_sandbox(stripped):
            kept.append(stripped)
    return " ".join(kept).strip() or text


def route_math_sandbox(user_text: str, plan: str) -> bool:
    """Paid tiers run the math sandbox whenever a computable quantity remains after live-data phrases are removed.
    A simulator request does not veto that: the numeric half is still checked and the pill is shown only when the sandbox returns values."""
    if (plan or "").lower() not in ("plus", "premium", "dev", "pilot", "commander"):
        return False
    portion = extract_math_portion(user_text or "")
    if not portion or not needs_deterministic_math_sandbox(portion):
        return False
    return bool(re.search(
        r"\d|\b(?:how long|how fast|how deep|calculate|compute|depth|delta-?v|period|velocity|speed|altitude|inclination|hohmann|orbital|tunnel|chord|cycloid|brachistochrone)\b",
        portion, re.I,
    ))


def is_ordinary_12_turn(version: str, complexity: str, stem_mode: bool, deep_research_on: bool, user_text: str, user_plan: str) -> bool:
    """Everyday 1.2 chat: stream the model and skip extra prep. Hard, STEM, deep research, and math-sandbox turns keep the full path."""
    return (
        version == "1.2"
        and not stem_mode
        and not deep_research_on
        and (complexity or "") != "hard"
        and not route_math_sandbox(user_text, user_plan)
    )


_EARTH_R_ORBIT_KM = 6378.137
_EARTH_MU_KM3_S2 = 398600.4418
_EARTH_R_TUNNEL_KM = 6371.0
_TUNNEL_G = 9.80665
_CITY_TABLE = (
    ("new york", r"\bnew york\b|\bnyc\b|\bny\b", 40.7128, -74.0060),
    ("los angeles", r"\blos angeles\b|\bla\b", 34.0522, -118.2437),
    ("london", r"\blondon\b", 51.5074, -0.1278),
    ("paris", r"\bparis\b", 48.8566, 2.3522),
    ("tokyo", r"\btokyo\b", 35.6762, 139.6503),
    ("sydney", r"\bsydney\b", -33.8688, 151.2093),
    ("chicago", r"\bchicago\b", 41.8781, -87.6298),
    ("beijing", r"\bbeijing\b", 39.9042, 116.4074),
    ("moscow", r"\bmoscow\b", 55.7558, 37.6173),
    ("cairo", r"\bcairo\b", 30.0444, 31.2357),
    ("mumbai", r"\bmumbai\b|\bbombay\b", 19.0760, 72.8777),
    ("berlin", r"\bberlin\b", 52.5200, 13.4050),
    ("madrid", r"\bmadrid\b", 40.4168, -3.7038),
    ("rome", r"\brome\b", 41.9028, 12.4964),
    ("toronto", r"\btoronto\b", 43.6532, -79.3832),
    ("mexico city", r"\bmexico city\b", 19.4326, -99.1332),
)


def _bullet(name: str, value: float) -> str:
    return f"• `{name}` = `{value:.8g}`"


def _wrap_math_sandbox(body: Optional[str]) -> Optional[str]:
    body = (body or "").strip()
    if not body:
        return None
    return (
        "DETERMINISTIC PYTHON SANDBOX RESULT (full-precision values; copy them verbatim, rounded only at the end to the requested precision; "
        "never recompute intermediates by hand; every number in your answer must match these values; "
        "never mention the sandbox, a script or these variable names):\n" + body
    )


def verified_math_pill(sandbox_math: Optional[str]) -> bool:
    """The trace pill is only for a sandbox that returned at least one finite number."""
    return any(math.isfinite(v) for _name, v, _raw in sandbox_named_values(sandbox_math))


def _gc_rad(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    c = math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)
    return math.acos(max(-1.0, min(1.0, c)))


def _quad(fn, a: float, b: float, n: int = 1600) -> float:
    if b <= a:
        return 0.0
    h = (b - a) / n
    acc = 0.5 * (fn(a) + fn(b))
    for i in range(1, n):
        acc += fn(a + i * h)
    return acc * h


def _geo_pair(lat: float, lon: float) -> str:
    """Hemisphere letters follow the sign. A negative longitude is west, not east."""
    ns = "N" if float(lat) >= 0 else "S"
    ew = "E" if float(lon) >= 0 else "W"
    return f"{abs(float(lat)):.2f}° {ns}, {abs(float(lon)):.2f}° {ew}"


def _positive_finite(value: Any, fallback: float) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(n) or n == 0:
        return fallback
    return abs(n)


def curve_race_reference(width_m: float, drop_m: float, g: float = 9.81) -> Dict[str, float]:
    """Analytic descent times for the four standard race curves, y positive downward."""
    a = _positive_finite(width_m, 1.0)
    b = _positive_finite(drop_m, 1.0)
    g = _positive_finite(g, 9.81)
    straight = math.sqrt(2.0 * (a * a + b * b) / (g * b))
    ratio = a / b
    lo, hi = 1e-4, 2.0 * math.pi - 1e-4
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        shape = (mid - math.sin(mid)) / (1.0 - math.cos(mid))
        if shape < ratio:
            lo = mid
        else:
            hi = mid
    phi = 0.5 * (lo + hi)
    radius = b / (1.0 - math.cos(phi))
    cycloid = phi * math.sqrt(radius / g)
    circle_r = (a * a + b * b) / (2.0 * a)
    psi = math.acos(max(-1.0, min(1.0, (circle_r - a) / circle_r)))

    def inv_sqrt_sin(u: float) -> float:
        th = u * u
        s = math.sin(th)
        if s <= 1e-18:
            return 2.0
        return 2.0 * u / math.sqrt(s)

    circle = math.sqrt(circle_r / (2.0 * g)) * _quad(inv_sqrt_sin, 0.0, math.sqrt(psi))

    def parabola_du(u: float) -> float:
        x = u * u
        y = (2.0 * b / a) * x - (b / (a * a)) * x * x
        slope = (2.0 * b / a) - 2.0 * (b / (a * a)) * x
        ds = math.sqrt(1.0 + slope * slope)
        if y <= 1e-18:
            return ds * 2.0 / math.sqrt(2.0 * g * (2.0 * b / a))
        return ds * (2.0 * u) / math.sqrt(2.0 * g * y)

    parabola = _quad(parabola_du, 0.0, math.sqrt(a))
    out = {"cycloid": cycloid, "straight": straight, "circle": circle, "parabola": parabola}
    if not all(math.isfinite(v) and v > 0 for v in out.values()):
        straight = math.sqrt(2.0 * (a * a + b * b) / (g * b))
        out = {"cycloid": straight, "straight": straight, "circle": straight, "parabola": straight}
    return out


def curve_race_tracks(width_m: float, drop_m: float, g: float = 9.81, n: int = 80) -> List[Dict[str, Any]]:
    """Screen polylines for the four race curves. Physics y is positive downward, and screen y grows downward with it.
    Every curve starts on the same point and ends on the same lower point. Times match curve_race_reference."""
    a = _positive_finite(width_m, 2.0)
    b = _positive_finite(drop_m, 1.0)
    g = _positive_finite(g, 9.81)
    ref = curve_race_reference(a, b, g)
    ratio = a / b
    lo, hi = 1e-4, 2.0 * math.pi - 1e-4
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if (mid - math.sin(mid)) / (1.0 - math.cos(mid)) < ratio:
            lo = mid
        else:
            hi = mid
    phi = 0.5 * (lo + hi)
    cyc_r = b / (1.0 - math.cos(phi))
    circle_r = (a * a + b * b) / (2.0 * a)
    psi = math.acos(max(-1.0, min(1.0, (circle_r - a) / circle_r)))
    n = max(24, int(n))

    def sample(fn, total: float) -> List[List[float]]:
        raw = [fn(i / (n - 1)) for i in range(n)]
        raw[0] = (0.0, 0.0)
        raw[-1] = (a, b)
        acc = [0.0]
        for i in range(1, n):
            x0, y0 = raw[i - 1]
            x1, y1 = raw[i]
            ds = math.hypot(x1 - x0, y1 - y0)
            y_lo, y_hi = max(0.0, min(y0, y1)), max(y0, y1, 0.0)
            span = y_hi - y_lo
            if ds <= 0.0:
                dt = 0.0
            elif span <= 1e-12:
                dt = ds / math.sqrt(2.0 * g * max(y_hi, 1e-8))
            else:
                dt = (ds / span) * 2.0 * (math.sqrt(y_hi) - math.sqrt(y_lo)) / math.sqrt(2.0 * g)
            acc.append(acc[-1] + dt)
        scale = (total / acc[-1]) if acc[-1] > 1e-9 else 1.0
        return [[x, y, t * scale] for (x, y), t in zip(raw, acc)]

    specs = (
        ("Cycloid", "cycloid", "#ffd60a", lambda u: (cyc_r * (phi * u - math.sin(phi * u)), cyc_r * (1.0 - math.cos(phi * u)))),
        ("Circle", "circle", "#3ddc84", lambda u: (circle_r * (1.0 - math.cos(psi * u)), circle_r * math.sin(psi * u))),
        ("Parabola", "parabola", "#4c8dff", lambda u: (a * u, b * u * (2.0 - u))),
        ("Straight", "straight", "#ff5d73", lambda u: (a * u, b * u)),
    )
    samples = []
    for name, key, color, fn in specs:
        samples.append((name, key, color, sample(fn, ref[key])))
    xs = [p[0] for _, _, _, pts in samples for p in pts]
    ys = [p[1] for _, _, _, pts in samples for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(max_x - min_x, 1e-6)
    span_y = max(max_y - min_y, 1e-6)
    width_px, height_px, pad = 800.0, 600.0, 64.0
    ppm = min((width_px - 2 * pad) / span_x, (height_px - 2 * pad) / span_y)
    origin_x = (width_px - span_x * ppm) / 2.0 - min_x * ppm
    origin_y = (height_px - span_y * ppm) / 2.0 - min_y * ppm

    def pix(x: float, y: float) -> Tuple[float, float]:
        return round(origin_x + x * ppm, 2), round(origin_y + y * ppm, 2)

    start_x, start_y = pix(0.0, 0.0)
    end_x, end_y = pix(a, b)
    tracks = []
    for name, key, color, raw in samples:
        pts = [[*pix(x, y), round(t, 5)] for x, y, t in raw]
        pts[0][0], pts[0][1] = start_x, start_y
        pts[-1][0], pts[-1][1] = end_x, end_y
        pts[-1][2] = round(ref[key], 5)
        tracks.append({"name": name, "key": key, "color": color, "time": round(ref[key], 5), "pts": pts})
    return tracks


_CURVE_RACE_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Brachistochrone race</title>
<style>
html,body{margin:0;height:100%;background:#050508;color:#ececf1;font:14px/1.45 ui-sans-serif,system-ui,sans-serif}
canvas{display:block;width:100%;height:100%;background:#050508}
#hud{position:fixed;top:14px;left:14px;z-index:2;background:rgba(8,8,12,.9);border:1px solid rgba(255,255,255,.14);border-radius:14px;padding:12px 14px;min-width:230px}
button{background:#1c1c22;color:#fff;border:1px solid rgba(255,255,255,.16);border-radius:8px;padding:6px 12px;margin:8px 6px 0 0;cursor:pointer;font:inherit}
#timers,#leaderboard{margin-top:8px;white-space:pre-line;font-variant-numeric:tabular-nums}
#setup{color:#a1a1aa;font-size:12px;margin-top:4px}
</style>
</head>
<body>
<!-- daedalus-curve-race -->
<canvas id="c" width="800" height="600"></canvas>
<div id="hud">
  <div>Brachistochrone</div>
  <div id="setup"></div>
  <button id="race" type="button">Race</button>
  <button id="reset" type="button">Reset</button>
  <div id="timers"></div>
  <div id="leaderboard"></div>
</div>
<script>
const DATA = __DATA__;
const curves = DATA.curves;
const c = document.getElementById("c");
const ctx = c.getContext("2d");
const timersEl = document.getElementById("timers");
const boardEl = document.getElementById("leaderboard");
const setupEl = document.getElementById("setup");
if (setupEl) setupEl.textContent = DATA.width + " m across, " + DATA.drop + " m down, g = " + DATA.g;
let running = false, stamp = 0, elapsed = 0, last = 0;
function finite(n) { return Number.isFinite(n) ? n : 0; }
function paint(tNow) {
  const W = c.width || 800, H = c.height || 600;
  ctx.fillStyle = "#050508";
  ctx.fillRect(0, 0, W, H);
  const lines = [], done = [];
  for (const curve of curves) {
    const pts = curve.pts;
    ctx.beginPath();
    for (let i = 0; i < pts.length; i++) {
      if (i === 0) ctx.moveTo(pts[i][0], pts[i][1]);
      else ctx.lineTo(pts[i][0], pts[i][1]);
    }
    ctx.strokeStyle = curve.color;
    ctx.lineWidth = 2.5;
    ctx.stroke();
    const limit = curve.time;
    let bead = pts[0];
    if (tNow >= limit) bead = pts[pts.length - 1];
    else {
      for (let i = 1; i < pts.length; i++) {
        if (pts[i][2] >= tNow) {
          const left = pts[i - 1], right = pts[i];
          const span = right[2] - left[2];
          const u = span > 1e-9 ? (tNow - left[2]) / span : 0;
          bead = [left[0] + (right[0] - left[0]) * u, left[1] + (right[1] - left[1]) * u];
          break;
        }
      }
    }
    ctx.beginPath();
    ctx.fillStyle = curve.color;
    ctx.arc(finite(bead[0]), finite(bead[1]), 8, 0, 6.2832);
    ctx.fill();
    const shown = tNow >= limit ? limit : tNow;
    const row = curve.name + " " + finite(shown).toFixed(3) + " s";
    lines.push(row);
    if (tNow >= limit) done.push(row);
  }
  if (timersEl) timersEl.textContent = lines.join("\\n");
  if (boardEl) boardEl.textContent = done.length === curves.length ? ("Leaderboard\\n" + done.join("\\n")) : ("Leaderboard\\n" + lines.join("\\n"));
}
function frame(now) {
  const dt = Math.min(0.05, last ? (now - last) / 1000 : 0.016);
  last = now;
  if (running) elapsed = finite((now - stamp) / 1000);
  if (!Number.isFinite(elapsed) || elapsed < 0) elapsed = 0;
  paint(Math.min(elapsed, 12));
  requestAnimationFrame(frame);
}
function startRace() {
  running = true;
  stamp = performance.now();
  elapsed = 0;
  paint(0);
}
function resetRace() {
  /* reset */
  running = false;
  elapsed = 0;
  paint(0);
}
document.getElementById("race").addEventListener("click", startRace);
document.getElementById("reset").addEventListener("click", resetRace);
startRace();
requestAnimationFrame(frame);
</script>
</body>
</html>
"""


def curve_race_html(width_m: float, drop_m: float, g: float = 9.81) -> str:
    """Self-contained race page: curves descend, beads move, and the leaderboard gets finite times."""
    a = _positive_finite(width_m, 2.0)
    b = _positive_finite(drop_m, 1.0)
    gee = _positive_finite(g, 9.81)
    payload = {
        "width": a,
        "drop": b,
        "g": gee,
        "curves": curve_race_tracks(a, b, gee),
    }
    return _CURVE_RACE_PAGE.replace("__DATA__", json.dumps(payload, separators=(",", ":")))


def wants_curve_race_page(user_text: str, html_src: str = "") -> bool:
    """A brachistochrone or bead race that is asking for a picture, not only a number."""
    if not curve_race_note_for(user_text or ""):
        return False
    low = (user_text or "").lower()
    if re.search(r"\bthree\.?js\b|\bwebgl\b", low) and not re.search(r"\bcanvas\b|\b2d\b", low):
        return False
    if re.search(r"\b(?:simulat\w*|canvas|interactive|preview|animat\w*|html|build|visuali[sz]\w*|draw|race|bead)\b", low):
        return True
    return bool(re.search(r"<canvas\b", html_src or "", re.I))


def apply_curve_race_page(reply: str, user_text: str) -> str:
    """Replace a generated race canvas with the deterministic page. A page already installed is left as it is."""
    art = _extract_html_artifact(reply or "") or ""
    if not wants_curve_race_page(user_text or "", art):
        return reply or ""
    if "daedalus-curve-race" in art:
        return reply or ""
    page = curve_race_html(*_race_span(user_text or ""))
    if art:
        return _replace_html_artifact(reply or "", art, page)
    return ((reply or "").rstrip() + "\n\n```html\n" + page + "\n```").strip() + "\n"


def _race_span(user_text: str) -> Tuple[float, float, float]:
    text = user_text or ""
    right = re.search(r"(\d+(?:\.\d+)?)\s*m(?:etre|eter)?s?\s+(?:to the\s+)?right", text, re.I)
    down = re.search(r"(\d+(?:\.\d+)?)\s*m(?:etre|eter)?s?\s+(?:lower|down|below|drop)", text, re.I)
    gee = re.search(r"\bg\s*=\s*(\d+(?:\.\d+)?)", text, re.I)
    width = float(right.group(1)) if right else 2.0
    drop = float(down.group(1)) if down else 1.0
    g = float(gee.group(1)) if gee else 9.81
    return width, drop, g


def _stated_mu_km3(text: str) -> float:
    m = re.search(r"\bGM\s*=\s*(\d+(?:\.\d+)?(?:e[-+]?\d+)?)", text, re.I)
    if not m:
        return _EARTH_MU_KM3_S2
    try:
        raw = float(m.group(1))
    except ValueError:
        return _EARTH_MU_KM3_S2
    if raw > 1e8:
        raw = raw / 1e9
    return raw if raw > 0 else _EARTH_MU_KM3_S2


def _stated_earth_radius_km(text: str) -> float:
    """A capital R = ... km is Earth's radius. A lowercase r = ... km is an orbit radius."""
    m = re.search(r"(?<![A-Za-z])R\s*=\s*(\d+(?:\.\d+)?)\s*km\b", text)
    if not m:
        return _EARTH_R_ORBIT_KM
    try:
        raw = float(m.group(1))
    except ValueError:
        return _EARTH_R_ORBIT_KM
    return raw if raw > 100 else _EARTH_R_ORBIT_KM


def _local_rocket_lines(text: str, low: str) -> List[str]:
    """Tsiolkovsky delta-v for each payload the prompt states. Masses stay in tonnes; delta-v is m/s."""
    if not re.search(r"tsiolkovsky|rocket equation|\bisp\b", low):
        return []
    prop = re.search(r"(\d+(?:\.\d+)?)\s*t(?:onnes?)?\s+of\s+propellant", text, re.I)
    dry = re.search(r"(\d+(?:\.\d+)?)\s*t(?:onnes?)?\s+dry", text, re.I)
    isp = re.search(r"\bisp(?:\s+of)?\s*(\d+(?:\.\d+)?)\s*s\b", text, re.I)
    if not (prop and dry and isp):
        return []
    payloads: List[float] = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*t(?:onnes?)?\b", text, re.I):
        before = text[max(0, m.start() - 40):m.start()].lower()
        after = text[m.end():m.end() + 16].lower()
        if re.match(r"\s*payload\b", after):
            payloads.append(float(m.group(1)))
        elif "payload" in before and not re.search(r"\d+(?:\.\d+)?\s*t(?:onnes?)?\b", before):
            payloads.append(float(m.group(1)))
    if not payloads:
        return []
    prop_t, dry_t, isp_s = float(prop.group(1)), float(dry.group(1)), float(isp.group(1))
    if prop_t <= 0 or dry_t <= 0 or isp_s <= 0:
        return []
    ve = isp_s * 9.80665
    lines = [_bullet("rocket_ve_m_s", ve)]
    for i, payload in enumerate(payloads, 1):
        m0 = prop_t + dry_t + payload
        mf = dry_t + payload
        if m0 <= mf or mf <= 0:
            continue
        ratio = math.log(m0 / mf)
        lines += [
            _bullet(f"rocket_payload_{i}_t", payload),
            _bullet(f"rocket_m0_{i}_t", m0),
            _bullet(f"rocket_mf_{i}_t", mf),
            _bullet(f"rocket_ln_{i}", ratio),
            _bullet(f"rocket_dv_{i}_m_s", ve * ratio),
        ]
    return lines


def _local_orbit_lines(text: str, low: str) -> List[str]:
    if not re.search(r"\b(?:orbit|leo|geo|satellite|hohmann|delta-?v)\b", low) or not re.search(r"\bkm\b", low):
        return []
    earth_r = _stated_earth_radius_km(text)
    alts: List[float] = []
    rads: List[float] = []
    for m in re.finditer(r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*km\b", text, re.I):
        prefix = text[max(0, m.start() - 12):m.start()]
        if re.search(r"(?<![A-Za-z])R\s*=\s*$", prefix):
            continue
        v = float(m.group(1).replace(",", ""))
        ctx = text[max(0, m.start() - 32):m.end() + 28].lower()
        explicit_r = bool(re.search(r"(?<![A-Za-z])r\s*=\s*$", prefix)) and not re.search(r"(?<![A-Za-z])R\s*=\s*$", prefix)
        # A GEO altitude is about 35,786 km. A GEO radius is about 42,164 km, often written "r =".
        if explicit_r or (v >= 40000 and "altitude" not in ctx):
            rads.append(v)
        elif "altitude" in ctx or re.search(r"\b(?:leo|geo|perigee|apogee)\b", ctx) or v < 2500:
            alts.append(v)
        else:
            rads.append(v)
    radii = [earth_r + h for h in alts] + rads
    if re.search(r"\b(?:geo|geostationary)\b", low) and not any(r > 20000 for r in radii):
        radii.append(earth_r + 35786.0)
    radii = [r for r in radii if r > 100]
    if not radii:
        return []
    mu = _stated_mu_km3(text)
    r1 = radii[0]

    def circ(r: float) -> float:
        return math.sqrt(mu / r)

    lines = [
        _bullet("orbital_speed_m_s", circ(r1) * 1000.0),
        _bullet("orbital_speed_km_s", circ(r1)),
        _bullet("orbital_period_s", 2.0 * math.pi * math.sqrt(r1 ** 3 / mu)),
        _bullet("orbital_period_min", 2.0 * math.pi * math.sqrt(r1 ** 3 / mu) / 60.0),
    ]
    if len(radii) >= 2 and re.search(r"hohmann|delta-?v|transfer", low):
        inner, outer = sorted(radii[:2])
        at = 0.5 * (inner + outer)
        vp = math.sqrt(mu * (2.0 / inner - 1.0 / at))
        va = math.sqrt(mu * (2.0 / outer - 1.0 / at))
        dv = abs(vp - circ(inner)) + abs(circ(outer) - va)
        dv1 = abs(vp - circ(inner))
        dv2 = abs(circ(outer) - va)
        half = math.pi * math.sqrt(at ** 3 / mu)
        lines += [
            _bullet("geo_orbital_speed_m_s", circ(outer) * 1000.0),
            _bullet("hohmann_perigee_speed_m_s", vp * 1000.0),
            _bullet("hohmann_apogee_speed_m_s", va * 1000.0),
            _bullet("hohmann_delta_v_m_s", dv * 1000.0),
            _bullet("hohmann_delta_v_km_s", dv),
            _bullet("hohmann_dv1_m_s", dv1 * 1000.0),
            _bullet("hohmann_dv2_m_s", dv2 * 1000.0),
            _bullet("hohmann_transfer_time_s", half),
            _bullet("hohmann_transfer_time_min", half / 60.0),
            _bullet("hohmann_transfer_time_h", half / 3600.0),
            _bullet("hohmann_ellipse_period_s", half * 2.0),
        ]
    return lines


def _mentioned_cities(text: str) -> List[Tuple[float, float]]:
    found = []
    for key, rx, lat, lon in _CITY_TABLE:
        m = re.search(rx, text, re.I)
        if m:
            found.append((m.start(), key, lat, lon))
    found.sort()
    out, seen = [], set()
    for _, key, lat, lon in found:
        if key in seen:
            continue
        seen.add(key)
        out.append((lat, lon))
    return out


def _local_tunnel_lines(text: str, low: str) -> List[str]:
    if not re.search(r"\b(?:tunnel|chord)\b", low):
        return []
    if not re.search(r"\b(?:earth|uniform|frictionless|gravity)\b", low):
        return []
    cities = _mentioned_cities(text)
    radius_m = re.search(r"radius[^\d]{0,16}(\d{3,5}(?:\.\d+)?)\s*km", text, re.I)
    r_km = float(radius_m.group(1)) if radius_m else _EARTH_R_TUNNEL_KM
    if len(cities) >= 2:
        theta = _gc_rad(cities[0][0], cities[0][1], cities[1][0], cities[1][1])
    elif re.search(r"\bdiameter\b|\bthrough the (?:center|centre)\b", low):
        theta = math.pi
    else:
        return []
    if theta <= 1e-6:
        return []
    depth_km = r_km * (1.0 - math.cos(theta / 2.0))
    half_km = r_km * math.sin(theta / 2.0)
    r_m = r_km * 1000.0
    omega = math.sqrt(_TUNNEL_G / r_m)
    period = 2.0 * math.pi / omega
    one_way = period / 2.0
    v_max = omega * half_km * 1000.0
    return [
        _bullet("omega_rad_s", omega),
        _bullet("full_period_s", period),
        _bullet("one_way_time_s", one_way),
        _bullet("one_way_time_min", one_way / 60.0),
        _bullet("diameter_one_way_time_s", one_way),
        _bullet("max_depth_km", depth_km),
        _bullet("max_speed_m_s", v_max),
        _bullet("half_chord_km", half_km),
        _bullet("earth_radius_km", r_km),
    ]


def _local_curve_lines(text: str, low: str) -> List[str]:
    if not re.search(r"brachistochrone|\bcycloid\b", low):
        return []
    width, drop, g = _race_span(text)
    ref = curve_race_reference(width, drop, g)
    return [
        _bullet("cycloid_time_s", ref["cycloid"]),
        _bullet("straight_time_s", ref["straight"]),
        _bullet("circle_time_s", ref["circle"]),
        _bullet("parabola_time_s", ref["parabola"]),
    ]


_PURE_EXPR = re.compile(
    r"(?:sin|cos|tan|sqrt|log|ln|exp|abs|asin|acos|atan|pi|\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|°|\*\*|[+\-*/^().]|\s)+",
    re.I,
)


def _local_expression_lines(text: str) -> List[str]:
    """A calculate/compute request that is one numeric expression, evaluated here so the model is given the value."""
    m = re.search(r"\b(?:calculate|compute|evaluate)\b\s+(.+)", text or "", re.I)
    if not m:
        return []
    tail = re.split(r"[;?\n]|,\s+(?:and|then)\b", m.group(1).strip(), maxsplit=1)[0].strip().rstrip(".")
    if not (3 <= len(tail) <= 80) or not re.fullmatch(_PURE_EXPR, tail):
        return []
    if not re.search(r"[+\-*/^]|sin|cos|tan|sqrt|log|ln|exp|abs|asin|acos|atan", tail, re.I):
        return []
    got = _safe_eval_math(tail)
    if got is None or not math.isfinite(got):
        return []
    return [_bullet("expression_value", got)]


def local_math_sandbox(user_text: str) -> Optional[str]:
    """In-process values for orbits, uniform-Earth chords, the four brachistochrone curves, and a pure numeric expression.
    Empty when the prompt is not one of those, so the model sandbox still runs."""
    text = extract_math_portion(user_text or "") or (user_text or "")
    low = text.lower()
    lines: List[str] = []
    seen = set()
    for line in _local_rocket_lines(text, low) + _local_orbit_lines(text, low) + _local_tunnel_lines(text, low) + _local_curve_lines(text, low):
        name = line.split("`", 2)[1]
        if name in seen:
            continue
        seen.add(name)
        lines.append(line)
    if not lines:
        lines = _local_expression_lines(text)
    return "\n".join(lines) if lines else None


def local_covers_prompt(user_text: str, sandbox_body: Optional[str]) -> bool:
    """True when the local sandbox already names every quantity the prompt asks for."""
    if not sandbox_body:
        return False
    names = " ".join(n for n, _, _ in sandbox_named_values(sandbox_body)).lower()
    low = (user_text or "").lower()
    asked: List[bool] = []
    if re.search(r"delta-?v|hohmann", low):
        if re.search(r"tsiolkovsky|rocket equation|\bisp\b", low) and "rocket_dv" in names:
            asked.append(True)
        else:
            asked.append(bool(re.search(r"delta|hohmann", names)))
    if re.search(r"transfer time", low):
        asked.append("hohmann_transfer_time" in names)
    if re.search(r"\bperiod\b|how long|pops out|one-way|one way", low):
        asked.append(bool(re.search(r"period|_time|time_", names)))
    if re.search(r"orbital speed|orbital velocity|\bhow fast\b", low):
        asked.append("speed" in names)
    if re.search(r"\bdepth\b", low):
        asked.append("depth" in names)
    if re.search(r"\bcycloid\b", low) and re.search(r"\btime\b", low):
        asked.append("cycloid" in names)
    if asked:
        return all(asked)
    return "expression_value" in names and bool(re.search(r"\b(?:calculate|compute|evaluate)\b", low))


def execute_math_sandbox_lenient(code_str: str) -> Optional[str]:
    """Run the whole script; if it fails, keep the longest prefix of statements that runs so partial results survive."""
    full = execute_safe_math_sandbox(code_str)
    if full:
        return full
    try:
        body = ast.parse(code_str).body
    except SyntaxError:
        return None
    for cut in range(len(body) - 1, 0, -1):
        chunk = "\n".join(ast.unparse(n) for n in body[:cut])
        res = execute_safe_math_sandbox(chunk)
        if res:
            return res
    return None


async def run_deterministic_math_prepass(user_text: str) -> Optional[str]:
    """Uses MODEL_PAID (120B, low effort; cascades to qwen/20B when saturated) to write the Python math script; the 20B pool produced wrong trig and rate logic."""
    HOLD_PRIMARY.set(False)  # the prepass runs inside its own task: never wait out a 120B cooldown here, the cascade answers at once
    try:
        prompt = [
            {
                "role": "system",
                "content": (
                    "You are a deterministic Python scientific calculator. Write a short pure Python script "
                    "(NO `import` statements; `math`, `sqrt`, `log` (natural log, also `ln`), `exp`, `log10`, `sin`, `cos`, `acos`, `asin`, `atan2`, `pi`, `degrees`, `radians`, "
                    "`R_EARTH_KM=6378.137`, `MU_EARTH_KM3_S2=398600.4418`, `J2_EARTH=1.08262668e-3`, `G0_M_S2=9.80665`, `erf`, `gamma`, "
                    "`integrate(f, a, b)` (numeric definite integral, a/b may be `inf`) and `nsum(f, start, end=None)` are preloaded) "
                    "Trig: components are v*cos(theta) and v*sin(theta) with theta = radians(deg) (a float); never rewrite sin as sqrt(1 - cos^2) or vice versa; give each requested quantity as a float. "
                    "Kepler/orbits: r_p = a(1-e), r_a = a(1+e), and by angular momentum v_p/v_a = r_a/r_p = (1+e)/(1-e) (no square root). Isothermal ideal gas: W = n*R*T*log(V2/V1), Q = W, dS = n*R*log(V2/V1) (always log, never a ratio minus 1). Series RLC: phi = degrees(atan((XL-XC)/R)); current leads when XC > XL; P = Irms**2 * R. Adiabatic steps: T2 = T1*(V1/V2)**(gamma-1) with V1 the volume before the step (compression heats the gas); W_on = n*Cv*(T_after - T_before) where T_before is the temperature at the start of that step (use distinct names per state, never chained assignments like a = b = x) with Cv = 1.5*R for a monatomic gas (2.5*R diatomic). Bat-and-ball riddles: ball = (total - difference)/2 (e.g. (1.10-1.00)/2 = 0.05), bat = ball + difference. Chords and straight tunnels through a uniform sphere: if theta is the central angle between the endpoints, the half-chord is R*sin(theta/2) and the sagitta (max depth of the chord below the surface) is R*(1 - cos(theta/2)). Do not use R*(1 - cos(theta)) for that depth, and do not name a value R*sin(theta) when the angle you substituted is theta/2. Motion in any straight frictionless chord is simple harmonic with omega = sqrt(g/R), the same period for every chord including a diameter, and max speed = omega * half-chord. Keep full precision: never round intermediates or results in the script (no round(), no sig-fig helpers); the server rounds. Assign only numbers: no strings, no f-strings, no formatted boxes or unit comments inside values; print(name, value) only. "
                    "Work-rate riddles: rate per machine = widgets / (machines * minutes); 5 machines making 5 widgets in 5 minutes means each machine makes 1 widget per 5 minutes, so 100 machines make 100 widgets in 5 minutes. "
                    "Use every value stated in the question exactly as given (v = 0.995c means v = 0.995*c; never round a speed to c or drop a factor; every distance travelled = v*t uses that v, never c, including the naive/non-relativistic distance). "
                    "Simplify radicals fully with sym_sqrt (sqrt(396) = 6*sqrt(11)). Use constants given by the user over the preloaded ones. Integrals and series: evaluate numerically with integrate/nsum. "
                    "When exact values are asked (eigenvalues, roots, closed forms, sums), ALSO compute them exactly with the preloaded sympy helpers "
                    "`Matrix, symbols, Rational, solve, roots, nsimplify, summation, limit, factor, simplify, oo, sym_sqrt, sym_pi, sym_integrate, sym_exp` "
                    "(e.g. `Matrix([[2,1],[1,2]]).eigenvals()`; never pass strings to them), and print both exact and decimal values. "
                    "computing every numerical answer requested. Assign each result to a descriptive variable name with units. "
                    "Compute every final number end to end in the script (including multi-step chains like ln(m0/mf)*ve). "
                    "Skip anything needing live data (prices, weather, news); never reference undefined variables. No while loops. Output ONLY ```python ... ```."
                ),
            },
            {"role": "user", "content": extract_math_portion(user_text)[:1500]},
        ]
        out = None
        for attempt in range(2):
            raw = await asyncio.to_thread(call_llm_with_failover, MODEL_PAID, prompt, 0.1 if attempt == 0 else 0.3, 1200 if attempt == 0 else 2000, False, "low")
            m = re.search(r"```(?:python)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
            code = "\n".join(l for l in (m.group(1) if m else raw).splitlines() if not re.match(r"^\s*(?:import|from)\s+", l))
            code = re.sub(r"\b(?:math|scipy\.integrate|integrate)\.(quad|integrate)\b", "integrate", code)
            try:
                out = await asyncio.wait_for(asyncio.to_thread(execute_math_sandbox_lenient, code.strip()), timeout=8.0)
            except asyncio.TimeoutError:
                out = None
            if out:
                break
        return (
            "DETERMINISTIC PYTHON SANDBOX RESULT (full-precision values; copy them verbatim, rounded only at the end to the requested precision; "
            "never recompute intermediates by hand or round sin/cos/ln early: when you substitute numbers, use these values (intermediate steps may show 5 significant figures, never all digits; final answers use exactly the requested significant figures); every number in your answer must match these values, "
            "rounded to the precision the user asked for, default 4 significant figures; when exact forms are listed and the user asks for exact values, "
            "state the exact forms (e.g. 2 ± √2, radicals in simplest form) as well as decimals; never redo or adjust this arithmetic yourself; "
            "if the user asked to derive or show steps, still write the full derivation; give results to exactly the number of significant figures requested; "
            "derive each quantity once (formula, substitution and result together; never a separate symbolic pass followed by a numeric pass that repeats the formulas); box every requested final quantity with \\boxed{}; "
            "never mention the sandbox, a script or where these values came from; never mention these variable names or paste raw expressions like 7.7*sin(0.34*pi) into the prose: write normal math):\n" + out
        ) if out else None
    except Exception:
        return None


def validate_python_code_blocks_ast(response_text: str) -> Tuple[bool, Optional[str]]:
    for idx, block in enumerate(re.findall(r"```python\s*\n([\s\S]*?)```", response_text, flags=re.IGNORECASE), 1):
        try:
            ast.parse(block.strip())
        except SyntaxError as e:
            return False, f"Block #{idx} SyntaxError line {e.lineno}: {e.msg}"
    return True, None


def validate_html_code_blocks(response_text: str) -> Tuple[bool, Optional[str]]:
    html_blocks = re.findall(r"```html\s*\n([\s\S]*?)```", response_text, flags=re.IGNORECASE)
    for idx, block in enumerate(html_blocks, 1):
        low = block.lower()
        if "<script" in low and "</script>" not in low:
            return False, f"HTML Block #{idx} has an unclosed <script> tag (truncated)."
        if "<html" in low and "</html>" not in low:
            return False, f"HTML Block #{idx} is truncated before </html>."
        if "<canvas" in low and "requestanimationframe" not in low and "getcontext" not in low and "three." not in low:
            return False, f"HTML Block #{idx} has a <canvas> but no rendering loop or context initialization."
        html_ids = set(re.findall(r'\bid=[\'"]([^\'"]+)[\'"]', block))
        js_ids = set(re.findall(r'getElementById\(\s*[\'"]([^\'"]+)[\'"]\s*\)', block))
        missing = [jid for jid in js_ids if jid not in html_ids]
        if missing:
            return False, f"HTML Block #{idx} JS calls getElementById for IDs missing in HTML: {', '.join(missing[:6])}"
        for sm in re.finditer(r"<script\b([^>]*)>([\s\S]*?)</script>", block, flags=re.I):
            if re.search(r"\bsrc\s*=|type\s*=\s*[\"']?(?:module|importmap|text/(?!javascript))", sm.group(1), flags=re.I):
                continue
            ln, msg = js_syntax_error(sm.group(2))
            if msg:
                return False, f"HTML Block #{idx} script has a JavaScript SyntaxError: {msg[:160]} (script line {ln}: {sm.group(2).split(chr(10))[ln - 1].strip()[:120] if ln else ''})."
    return True, None


engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=300, pool_size=5, max_overflow=10) if DATABASE_URL else None
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine) if engine else None
Base = declarative_base()
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer(auto_error=False)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    display_name = Column(String(100), nullable=False, default="Friend")
    birthday = Column(Date, nullable=True)
    plan = Column(String(50), default="free")
    plan_expires_at = Column(DateTime, nullable=True)
    email_verified = Column(Boolean, default=False)
    verify_token = Column(String(100), nullable=True)
    stripe_customer_id = Column(String(100), nullable=True)
    stripe_subscription_id = Column(String(100), nullable=True)
    memory = Column(Text, nullable=True)
    payment_code = Column(String(100), nullable=True)
    pending_plan = Column(String(50), nullable=True)
    welcome_seen = Column(Boolean, default=False)
    signup_ip_hash = Column(String(64), nullable=True, index=True)
    signup_device_hash = Column(String(64), nullable=True, index=True)
    banned = Column(Boolean, default=False)
    session_epoch = Column(Integer, default=0)
    reset_token_hash = Column(String(64), nullable=True, index=True)
    reset_token_expires_at = Column(DateTime, nullable=True)
    memory_enabled = Column(Boolean, default=False)
    referral_code = Column(String(16), unique=True, index=True, nullable=True)
    referred_by_id = Column(Integer, nullable=True, index=True)
    intro_deal_used = Column(Boolean, default=False)
    cashapp_handle = Column(String(80), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    conversations = relationship("Conversation", back_populates="user", cascade="all, delete-orphan")


class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(200), nullable=False, default="New chat")
    chat_memory = Column(Text, nullable=True)
    pinned = Column(Boolean, default=False)
    folder = Column(String(80), nullable=True)
    temporary = Column(Boolean, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    user = relationship("User", back_populates="conversations")
    messages = relationship("Message", back_populates="conversation", cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    conversation = relationship("Conversation", back_populates="messages")


class ChatShare(Base):
    __tablename__ = "chat_shares"
    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    token = Column(String(64), unique=True, index=True, nullable=False)
    revoked = Column(Boolean, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class MessageFeedback(Base):
    __tablename__ = "message_feedback"
    __table_args__ = (UniqueConstraint("message_id", "user_id", name="uq_feedback_message_user"),)
    id = Column(Integer, primary_key=True, index=True)
    message_id = Column(Integer, ForeignKey("messages.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    rating = Column(String(8), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class UserApiKey(Base):
    """Personal API keys. The plaintext is shown once at creation; only a peppered sha256 hash is stored."""
    __tablename__ = "user_api_keys"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(80), nullable=False, default="API key")
    key_hash = Column(String(64), unique=True, index=True, nullable=False)
    key_prefix = Column(String(16), nullable=False)
    last4 = Column(String(4), nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


run4.register_models(Base)
run4.bind_app(app, sys.modules[__name__])
run5.bind_app(app, sys.modules[__name__])


# ---------------------------------------------------------------------------
# Usage limits. Free: a daily message limit that resets at midnight America/New_York. Plus: a weekly pool that
# resets Monday 00:00 America/New_York. A generated live preview or simulation costs PLUS_HEAVY_COST units;
# naming a preview in the message does not. Premium: no message cap. Every plan keeps a short per-minute burst limit.
# ---------------------------------------------------------------------------
def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default)).strip()))
    except ValueError:
        return default


FREE_DAILY_LIMIT = _env_int("FREE_DAILY_LIMIT", 25)
PLUS_WEEKLY_LIMIT = _env_int("PLUS_WEEKLY_LIMIT", 400)
PLUS_HEAVY_COST = _env_int("PLUS_HEAVY_COST", 2)
BURST_PER_MINUTE = _env_int("BURST_PER_MINUTE", 20)
API_KEY_CAP = _env_int("API_KEY_CAP", 5)
API_KEY_PER_MINUTE = _env_int("API_KEY_PER_MINUTE", 20)
USAGE_TZ_NAME = "America/New_York"

OWNER_EMAILS = {e.strip().lower() for e in os.getenv("OWNER_EMAILS", "buxsoftware@gmail.com").split(",") if e.strip()}
OWNER_DEFAULT_PLAN = "dev"


def is_owner_email(email: Optional[str]) -> bool:
    return (email or "").strip().lower() in OWNER_EMAILS


def is_owner(user: Optional["User"]) -> bool:
    """Owner accounts are matched on the stored, verified account email only; nothing client-supplied is trusted."""
    return bool(user and user.email_verified and is_owner_email(getattr(user, "email", None)))


def resolve_plan(user: Optional["User"]) -> str:
    """One plan for badges, gates, models, and billing. Owners store a real plan (default Dev) and can change it in Admin."""
    return (getattr(user, "plan", None) or "free").lower()


def subscription_plan(user: Optional["User"]) -> str:
    """The plan stored on the account. Same as resolve_plan; kept as the public alias."""
    return resolve_plan(user)


def access_plan(user: Optional["User"]) -> str:
    """Plan that gates models, Dev coding providers, and computer use. Same stored plan as the badge."""
    return resolve_plan(user)


def maybe_grant_owner_default_plan(db: Optional[Session], user: Optional["User"]) -> bool:
    """Verified owners start on Dev. Never overwrite a plan they set in Admin for testing."""
    if user is None or not user.email_verified or not is_owner_email(user.email):
        return False
    if resolve_plan(user) != "free":
        return False
    user.plan = OWNER_DEFAULT_PLAN
    user.plan_expires_at = None
    if db is not None:
        db.commit()
    return True

class UsageCounter(Base):
    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("user_id", "period_key", name="uq_usage_user_period"),)
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    period_key = Column(String(32), nullable=False)
    units = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def _usage_tz():
    from zoneinfo import ZoneInfo
    return ZoneInfo(USAGE_TZ_NAME)


def usage_window(plan: str, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """The current counting window for a plan, or None when the plan has no message cap (Premium, Pilot, Commander).
    Pilot and Commander are capped in tokens by AGENT_PLAN_CONFIG, not in messages."""
    plan = (plan or "free").lower()
    local = (now or datetime.now(timezone.utc)).astimezone(_usage_tz())
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    if plan in ("premium", "dev") or plan in AGENT_PLAN_CONFIG:
        return None
    if plan == "plus":
        start = midnight - timedelta(days=local.weekday())
        nxt = (start + timedelta(days=7)).replace(tzinfo=None).replace(tzinfo=_usage_tz())
        return {"period": "week", "key": "w:" + start.date().isoformat(), "limit": PLUS_WEEKLY_LIMIT, "resets_at": nxt}
    nxt = (midnight + timedelta(days=1)).replace(tzinfo=None).replace(tzinfo=_usage_tz())
    return {"period": "day", "key": "d:" + midnight.date().isoformat(), "limit": FREE_DAILY_LIMIT, "resets_at": nxt}


def request_cost(plan: str, text_in: str, reply: str = "") -> int:
    """Ordinary messages cost 1. Plus pays PLUS_HEAVY_COST only when the reply contains a generated HTML preview."""
    if (plan or "free").lower() == "plus" and reply and _extract_html_artifact(reply):
        return PLUS_HEAVY_COST
    return 1


def charge_preview_extra(db: Session, user: "User", plan: str, reply: str, charged: int) -> int:
    """After the base message is charged, add the rest of a generated preview's cost."""
    due = request_cost(plan, "", reply or "")
    if due <= 1:
        return charged
    _ok, extra = usage_charge(db, user, due - 1)
    return charged + extra


def _usage_row(db: Session, user_id: int, key: str) -> Optional["UsageCounter"]:
    return db.query(UsageCounter).filter(UsageCounter.user_id == user_id, UsageCounter.period_key == key).first()


def _agent_period_key(kind: str, now: Optional[datetime] = None) -> str:
    local = (now or datetime.now(timezone.utc)).astimezone(_usage_tz())
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return f"a{kind}:{midnight.date().isoformat()}"


def _agent_reset_at(now: Optional[datetime] = None) -> datetime:
    local = (now or datetime.now(timezone.utc)).astimezone(_usage_tz())
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return (midnight + timedelta(days=1)).replace(tzinfo=None).replace(tzinfo=_usage_tz())


def _agent_used(db: Session, user_id: int, kind: str) -> int:
    row = _usage_row(db, user_id, _agent_period_key(kind))
    return int(row.units) if row else 0


def agent_usage_public(db: Session, user: User) -> Dict[str, Any]:
    """Daily input and output token counters for Pilot and Commander."""
    plan = (user.plan or "free").lower()
    cfg = AGENT_PLAN_CONFIG[plan]
    prompt_used = _agent_used(db, user.id, "p")
    completion_used = _agent_used(db, user.id, "c")
    prompt_left = max(0, cfg["daily_prompt_tokens"] - prompt_used)
    completion_left = max(0, cfg["daily_completion_tokens"] - completion_used)
    reset = _agent_reset_at()
    return {
        "plan": plan, "unlimited": False, "period": "day", "unit": "input tokens",
        "limit": cfg["daily_prompt_tokens"], "used": min(prompt_used, cfg["daily_prompt_tokens"]),
        "remaining": prompt_left,
        "completion_limit": cfg["daily_completion_tokens"], "completion_used": min(completion_used, cfg["daily_completion_tokens"]),
        "completion_remaining": completion_left,
        "resets_at": reset.astimezone(timezone.utc).isoformat(),
        "resets_label": reset.strftime("%a %b %-d, %-I:%M %p") + " ET",
        "label": f"{prompt_left:,} of {cfg['daily_prompt_tokens']:,} input tokens left today ({completion_left:,} output tokens left)",
        "model": cfg["model"], "heavy_cost": 1,
    }


def agent_tokens_block_reason(db: Session, user: User) -> Optional[str]:
    plan = (user.plan or "free").lower()
    cfg = AGENT_PLAN_CONFIG.get(plan)
    if not cfg or is_owner(user):
        return None
    status = agent_usage_public(db, user)
    if status["remaining"] <= 0 or status["completion_remaining"] <= 0:
        return (f"You've used today's {cfg['label']} token budget "
                f"({cfg['daily_prompt_tokens']:,} input and {cfg['daily_completion_tokens']:,} output). "
                f"It resets {status['resets_label']}.")
    return None


def agent_tokens_charge(db: Session, user: User, prompt_tokens: int, completion_tokens: int) -> None:
    """Record tokens actually billed by OpenRouter. Message caps are separate and are not touched."""
    if is_owner(user) or (user.plan or "free").lower() not in AGENT_PLAN_CONFIG:
        return
    now = datetime.now(timezone.utc)
    for kind, amount in (("p", int(prompt_tokens or 0)), ("c", int(completion_tokens or 0))):
        if amount <= 0:
            continue
        key = _agent_period_key(kind)
        row = _usage_row(db, user.id, key)
        if row is None:
            row = UsageCounter(user_id=user.id, period_key=key, units=0)
            db.add(row)
            try:
                db.commit()
            except Exception:
                db.rollback()
                row = _usage_row(db, user.id, key)
        if row is None:
            continue
        db.query(UsageCounter).filter(UsageCounter.id == row.id).update(
            {UsageCounter.units: UsageCounter.units + amount, UsageCounter.updated_at: now}, synchronize_session=False)
    try:
        db.commit()
    except Exception:
        db.rollback()


def usage_status(db: Session, user: User) -> Dict[str, Any]:
    plan = (user.plan or "free").lower()
    if is_owner(user):
        return {"plan": plan, "unlimited": True, "owner": True}
    if plan in AGENT_PLAN_CONFIG:
        return agent_usage_public(db, user)
    win = usage_window(plan)
    if win is None:
        return {"plan": plan, "unlimited": True}
    row = _usage_row(db, user.id, win["key"])
    used = int(row.units) if row else 0
    reset = win["resets_at"]
    return {
        "plan": plan, "unlimited": False, "period": win["period"], "limit": win["limit"], "used": min(used, win["limit"]),
        "remaining": max(0, win["limit"] - used), "resets_at": reset.astimezone(timezone.utc).isoformat(),
        "resets_label": reset.strftime("%a %b %-d, %-I:%M %p") + " ET",
        "heavy_cost": PLUS_HEAVY_COST if plan == "plus" else 1,
    }


def usage_charge(db: Session, user: User, cost: int) -> Tuple[bool, int]:
    """Charge `cost` units to the user's current window. Returns (allowed, units_charged). Premium is never capped.
    A heavy request that would overshoot the pool still runs when at least one unit remains, using what is left."""
    if is_owner(user):
        return True, 0
    plan = (user.plan or "free").lower()
    win = usage_window(plan)
    if win is None:
        return True, 0
    row = _usage_row(db, user.id, win["key"])
    if row is None:
        row = UsageCounter(user_id=user.id, period_key=win["key"], units=0)
        db.add(row)
        try:
            db.commit()
        except Exception:
            db.rollback()
            row = _usage_row(db, user.id, win["key"])
    used = int(row.units or 0)
    if used >= win["limit"]:
        return False, 0
    charge = min(max(1, cost), win["limit"] - used)
    db.query(UsageCounter).filter(UsageCounter.id == row.id).update({UsageCounter.units: UsageCounter.units + charge, UsageCounter.updated_at: datetime.now(timezone.utc)}, synchronize_session=False)
    db.commit()
    return True, charge


def usage_refund(db: Session, user: User, units: int) -> None:
    """Give units back when a request failed on our side, so errors never eat into a user's allowance.
    Always rolls the session back first, on every plan, so the caller can keep using it after a failure."""
    try:
        db.rollback()
    except Exception:
        pass
    if units <= 0:
        return
    win = usage_window(user.plan or "free")
    if win is None:
        return
    try:
        db.rollback()
        db.query(UsageCounter).filter(UsageCounter.user_id == user.id, UsageCounter.period_key == win["key"], UsageCounter.units >= units).update({UsageCounter.units: UsageCounter.units - units}, synchronize_session=False)
        db.commit()
    except Exception:
        db.rollback()


def usage_limit_response(db: Session, user: User) -> JSONResponse:
    st = usage_status(db, user)
    if st.get("plan") == "plus":
        msg = f"You've used this week's Plus pool of {st['limit']} messages. It refills {st['resets_label']}. Premium has no message limit."
    else:
        msg = f"You've used today's {st['limit']} free messages. They reset {st['resets_label']}. Plus gives you {PLUS_WEEKLY_LIMIT} messages a week, and Premium is unlimited."
    return JSONResponse({"error": msg, "limit_reached": True, "upgrade": True, "usage": st}, status_code=429)


_BURST_LOG: Dict[str, List[float]] = {}
_BURST_LOCK = threading.Lock()


def burst_allowed(key: str, per_minute: Optional[int] = None) -> bool:
    """Sliding 60-second window per user (or per IP for public forms). Applies to every plan, including Premium."""
    cap = per_minute or BURST_PER_MINUTE
    now = time.monotonic()
    with _BURST_LOCK:
        hits = [t for t in _BURST_LOG.get(key, []) if now - t < 60.0]
        if len(hits) >= cap:
            _BURST_LOG[key] = hits
            return False
        hits.append(now)
        _BURST_LOG[key] = hits
        if len(_BURST_LOG) > 20000:
            for k in [k for k, v in _BURST_LOG.items() if not v or now - v[-1] > 60.0]:
                _BURST_LOG.pop(k, None)
        return True


def burst_response() -> JSONResponse:
    return JSONResponse({"error": "You're sending messages very quickly. Please wait a few seconds and try again.", "rate_limited": True}, status_code=429)


class ContactMessage(Base):
    __tablename__ = "contact_messages"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=True)
    email = Column(String(255), nullable=False)
    topic = Column(String(60), nullable=True)
    body = Column(Text, nullable=False)
    user_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class ErrorEvent(Base):
    """Owner-facing error log. Route, type, and model only — never prompt text."""
    __tablename__ = "error_events"
    id = Column(Integer, primary_key=True)
    ts = Column(String(32), nullable=False)
    route = Column(String(80), nullable=False)
    error = Column(String(80), nullable=False)
    model = Column(String(80), nullable=True)


class SiteBanner(Base):
    """Singleton site-wide announcement. Row id 1 is the live banner."""
    __tablename__ = "site_banner"
    id = Column(Integer, primary_key=True)
    message = Column(Text, nullable=False, default="")
    enabled = Column(Boolean, default=False)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class AnalyticsDaily(Base):
    """First-party totals only. No message text, no third-party tracker."""
    __tablename__ = "analytics_daily"
    __table_args__ = (UniqueConstraint("day", "kind", name="uq_analytics_day_kind"),)
    id = Column(Integer, primary_key=True)
    day = Column(String(10), nullable=False)
    kind = Column(String(16), nullable=False)
    hits = Column(Integer, nullable=False, default=0)


class AnalyticsReturn(Base):
    """One row per account per day, stored as a one-way code, so a return visit is counted once."""
    __tablename__ = "analytics_returns"
    __table_args__ = (UniqueConstraint("actor", "day", name="uq_analytics_return_actor_day"),)
    id = Column(Integer, primary_key=True)
    actor = Column(String(64), nullable=False)
    day = Column(String(10), nullable=False)


@app.on_event("startup")
def on_startup():
    if not signup_guard.turnstile_configured():
        state = "one of TURNSTILE_SITE_KEY or TURNSTILE_SECRET_KEY is missing" if signup_guard.turnstile_partial() else "TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY are not set"
        print(f"[signup] {state}; bot check is off and database rate limits are the flood protection.", flush=True)
    run4.start_background_jobs()
    if not engine:
        return
    try:
        Base.metadata.create_all(bind=engine)
        signup_guard.ensure_schema(engine)
        with engine.connect() as conn:
            migrations = [
                ("users", "memory", "TEXT"),
                ("users", "payment_code", "VARCHAR(100)"),
                ("users", "pending_plan", "VARCHAR(50)"),
                ("users", "plan_expires_at", "TIMESTAMP"),
                ("users", "stripe_subscription_id", "VARCHAR(100)"),
                ("users", "welcome_seen", "BOOLEAN"),
                ("users", "signup_ip_hash", "VARCHAR(64)"),
                ("users", "signup_device_hash", "VARCHAR(64)"),
                ("users", "banned", "BOOLEAN"),
                ("users", "session_epoch", "INTEGER"),
                ("users", "reset_token_hash", "VARCHAR(64)"),
                ("users", "reset_token_expires_at", "TIMESTAMP"),
                ("users", "memory_enabled", "BOOLEAN"),
                ("users", "referral_code", "VARCHAR(16)"),
                ("users", "referred_by_id", "INTEGER"),
                ("users", "intro_deal_used", "BOOLEAN"),
                ("users", "cashapp_handle", "VARCHAR(80)"),
                ("conversations", "chat_memory", "TEXT"),
                ("conversations", "pinned", "BOOLEAN"),
                ("conversations", "folder", "VARCHAR(80)"),
                ("conversations", "temporary", "BOOLEAN"),
            ]
            for tbl, col, ctype in migrations:
                try:
                    conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS {col} {ctype};"))
                    conn.commit()
                except Exception:
                    conn.rollback()
            for stmt in (
                "CREATE INDEX IF NOT EXISTS ix_users_signup_ip_hash ON users (signup_ip_hash)",
                "CREATE INDEX IF NOT EXISTS ix_users_signup_device_hash ON users (signup_device_hash)",
                "CREATE INDEX IF NOT EXISTS ix_users_reset_token_hash ON users (reset_token_hash)",
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_users_referral_code ON users (referral_code)",
                "CREATE INDEX IF NOT EXISTS ix_users_referred_by_id ON users (referred_by_id)",
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_chat_shares_token ON chat_shares (token)",
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_user_api_keys_key_hash ON user_api_keys (key_hash)",
                "CREATE INDEX IF NOT EXISTS ix_user_api_keys_user_id ON user_api_keys (user_id)",
            ):
                try:
                    conn.execute(text(stmt))
                    conn.commit()
                except Exception:
                    conn.rollback()
        run5.migrate_per_chat_capability_flags(engine)
    except Exception:
        pass


@app.on_event("shutdown")
async def on_shutdown():
    global SHARED_ASYNC_HTTP
    if SHARED_ASYNC_HTTP and not SHARED_ASYNC_HTTP.is_closed:
        await SHARED_ASYNC_HTTP.aclose()


def get_db():
    if not SessionLocal:
        raise HTTPException(status_code=500, detail="Database not configured")
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def user_session_epoch(user: Optional["User"]) -> int:
    return int(getattr(user, "session_epoch", 0) or 0) if user is not None else 0


def create_access_token(user_id: int, session_epoch: int = 0) -> str:
    return jwt.encode(
        {"sub": str(user_id), "sv": int(session_epoch or 0), "exp": datetime.now(timezone.utc) + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)},
        SECRET_KEY, algorithm=ALGORITHM,
    )


def check_and_enforce_plan_expiration(db: Session, user: User) -> bool:
    if is_owner(user):
        return False
    if (user.plan or "free").lower() in _SUBSCRIPTION_PLANS and user.plan_expires_at is not None:
        exp = user.plan_expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) >= exp:
            user.plan = "free"
            user.plan_expires_at = None
            db.commit()
            return True
    return False


def get_days_left_on_plan(user: User) -> Optional[int]:
    if (user.plan or "free").lower() not in _SUBSCRIPTION_PLANS or user.plan_expires_at is None:
        return None
    exp = user.plan_expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    delta = exp - datetime.now(timezone.utc)
    return max(1, math.ceil(delta.total_seconds() / 86400.0)) if delta.total_seconds() > 0 else 0


def get_current_user(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security), db: Session = Depends(get_db)):
    if not credentials:
        raise HTTPException(status_code=401, detail="Not logged in")
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        uid = int(payload.get("sub", 0))
        token_sv = payload.get("sv", 0)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = db.query(User).filter(User.id == uid).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if getattr(user, "banned", False):
        raise HTTPException(status_code=403, detail="This account is closed.")
    if int(token_sv or 0) != user_session_epoch(user):
        raise HTTPException(status_code=401, detail="Invalid token")
    check_and_enforce_plan_expiration(db, user)
    return user


def require_verified(user: User) -> None:
    if not user.email_verified:
        raise HTTPException(status_code=403, detail="Please verify your email first")


def api_key_pepper() -> str:
    return (os.getenv("API_KEY_PEPPER", "") or SECRET_KEY or "").strip() or "daedalus-api-key"


def hash_api_key(raw: str) -> str:
    """Peppered sha256. The pepper is API_KEY_PEPPER, or SECRET_KEY if that env var is unset."""
    return hashlib.sha256((api_key_pepper() + "|api|" + (raw or "")).encode()).hexdigest()


def mint_personal_api_key() -> str:
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def api_key_public(row: "UserApiKey") -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "prefix": row.key_prefix,
        "last4": row.last4,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
    }


def active_api_keys_query(db: Session, user_id: int):
    return db.query(UserApiKey).filter(UserApiKey.user_id == user_id, UserApiKey.revoked_at.is_(None))


def create_personal_api_key(db: Session, user: User, name: str) -> Tuple["UserApiKey", str]:
    label = (name or "").strip()[:80] or "API key"
    if active_api_keys_query(db, user.id).count() >= API_KEY_CAP:
        raise ValueError(f"You can have at most {API_KEY_CAP} API keys. Revoke one to create another.")
    for _ in range(8):
        raw = mint_personal_api_key()
        digest = hash_api_key(raw)
        if db.query(UserApiKey.id).filter(UserApiKey.key_hash == digest).first():
            continue
        row = UserApiKey(user_id=user.id, name=label, key_hash=digest, key_prefix=raw[:10], last4=raw[-4:])
        db.add(row)
        try:
            db.commit()
            db.refresh(row)
            return row, raw
        except Exception:
            db.rollback()
    raise ValueError("Could not create an API key. Please try again.")


def revoke_personal_api_key(db: Session, user: User, key_id: int) -> bool:
    row = db.query(UserApiKey).filter(UserApiKey.id == key_id, UserApiKey.user_id == user.id, UserApiKey.revoked_at.is_(None)).first()
    if not row:
        return False
    row.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return True


def authenticate_personal_api_key(credentials: Optional[HTTPAuthorizationCredentials], db: Session) -> Tuple["User", "UserApiKey"]:
    raw = ((credentials.credentials if credentials else "") or "").strip()
    if not raw.startswith(API_KEY_PREFIX) or len(raw) < 12:
        raise HTTPException(status_code=401, detail="Invalid API key")
    row = db.query(UserApiKey).filter(UserApiKey.key_hash == hash_api_key(raw)).first()
    if not row or row.revoked_at is not None:
        raise HTTPException(status_code=401, detail="Invalid API key")
    user = db.query(User).filter(User.id == row.user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid API key")
    if getattr(user, "banned", False):
        raise HTTPException(status_code=403, detail="This account is closed.")
    check_and_enforce_plan_expiration(db, user)
    row.last_used_at = datetime.now(timezone.utc)
    try:
        db.commit()
    except Exception:
        db.rollback()
    return user, row


PLAN_MODEL_ACCESS = {
    "free": ("daedalus-1.0",),
    "plus": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1"),
    "premium": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1", "daedalus-1.2"),
    "dev": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1", "daedalus-1.2"),
    "pilot": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1", "daedalus-1.2", "daedalus-sol"),
    "commander": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1", "daedalus-1.2", "daedalus-sol", "daedalus-astra"),
}
MODEL_REQUIRED_PLAN = {
    "daedalus-1.0": "free", "daedalus-1.1": "plus", "daedalus-1.2": "premium",
    "daedalus-sol": "pilot", "daedalus-astra": "commander",
    "daedalus-speech": "plus",
}


def allowed_models_for_plan(plan: str) -> Tuple[str, ...]:
    return PLAN_MODEL_ACCESS.get((plan or "free").lower(), PLAN_MODEL_ACCESS["free"])


def default_model_for_plan(plan: str) -> str:
    return allowed_models_for_plan(plan)[-1]


def enforce_model_access(plan: str, requested_model: Optional[str]) -> Tuple[str, Optional[str]]:
    """Server-side plan gate. Returns (slug, error). No pick means the plan's highest model; a locked pick returns an upgrade hint."""
    slug = normalize_model_slug(requested_model) or default_model_for_plan(plan)
    if slug in allowed_models_for_plan(plan):
        return slug, None
    if slug in AGENT_SLUG_TO_PLAN:
        need = MODEL_REQUIRED_PLAN[slug]
        label = AGENT_PLAN_CONFIG[need]["label"]
        return default_model_for_plan(plan), f"{label} is a {need.title()} model. Upgrade to {need.title()} to use it."
    need = MODEL_REQUIRED_PLAN[slug]
    return default_model_for_plan(plan), f"Daedalus {slug.split('-')[1]} is a {need.title()} model. Upgrade to {need.title()} to use it."


def resolve_model_for_user(plan: str, requested_model: Optional[str] = None) -> str:
    user_plan = (plan or "free").lower()
    if user_plan not in ("plus", "premium", "dev", "pilot", "commander"):
        return MODEL_FREE
    if normalize_model_slug(requested_model) == "daedalus-1.0":
        return MODEL_FREE
    return MODEL_PAID


def get_reasoning_effort_for_plan(plan: str) -> str:
    p = _plan_tier(plan)
    return "high" if p == "premium" else ("medium" if p == "plus" else "low")


def get_history_limit_for_plan(plan: str) -> int:
    p = _plan_tier(plan)
    return 14 if p == "premium" else (10 if p == "plus" else 6)


def get_temperature_for_plan(plan: str) -> float:
    p = _plan_tier(plan)
    return 0.14 if p == "premium" else (0.22 if p == "plus" else 0.45)


def get_tier_directive_for_plan(plan: str, version: str = "") -> str:
    if version == "1.0":
        return TIER_BOOSTER_FREE
    if version == "1.1":
        return TIER_BOOSTER_PLUS
    if version == "1.2":
        return TIER_BOOSTER_PREMIUM
    p = _plan_tier(plan)
    return TIER_BOOSTER_PREMIUM if p == "premium" else (TIER_BOOSTER_PLUS if p == "plus" else TIER_BOOSTER_FREE)


def get_max_tokens_for_plan(plan: str, is_coding: bool = False) -> int:
    p = _plan_tier(plan)
    if p == "premium":
        return 16384 if is_coding else 8192
    if p == "plus":
        return 12288 if is_coding else 6144
    return 3000 if is_coding else 2048


def route_model_for_task(plan: str, requested_model: Optional[str], complexity: str) -> str:
    """Trivial chit-chat on the fast model stays there. Daedalus 1.1 and 1.2 never drop to a smaller model."""
    p = _plan_tier(plan)
    if complexity == "trivial" and resolve_model_for_user(plan, requested_model) == MODEL_FREE:
        return MODEL_FREE
    if p == "premium" and normalize_model_slug(requested_model) != "daedalus-1.0":
        return MODEL_PAID
    if p == "plus" and normalize_model_slug(requested_model) in (None, "daedalus-1.1"):
        return MODEL_PAID
    return resolve_model_for_user(plan, requested_model)


def coding_model_for_task(plan: str, requested_model: Optional[str], complexity: str, stem_mode: bool) -> str:
    """Optional PAID_CODING_MODEL for paid coding tasks. Default off so the plan's usual model is used."""
    if stem_mode and PAID_CODING_MODEL and _plan_tier(plan) in ("plus", "premium"):
        return PAID_CODING_MODEL
    return route_model_for_task(plan, requested_model, complexity)


def call_fast_llm(messages: List[dict], max_tokens: int = 500) -> str:
    """Easy/search replies: Groq 20B when GROQ_API_KEY is set, else a free OpenRouter model. Never Nemotron Ultra.

    If Groq is configured but errors, rate-limits, or returns empty text, fall back to FAST_OPENROUTER_MODEL
    through call_openrouter (free-model $0 cap and provider settings unchanged).
    """
    saved_tier = STRICT_TIER.set("")
    saved_or = USE_OPENROUTER.set(False)
    try:
        if API_KEY:
            groq_out = ""
            try:
                groq_out = (call_llm_with_failover(MODEL_FREE, messages, 0.6, max_tokens, False, "low") or "").strip()
            except Exception:
                groq_out = ""
            if groq_out:
                return groq_out
            print("[fast] Groq failed or empty; falling back to OpenRouter", flush=True)
        mid = FAST_OPENROUTER_MODEL or OPENROUTER_MODEL_12_FALLBACK
        try:
            return call_openrouter(messages, 0.6, max_tokens, "low", model=mid) or ""
        except Exception:
            return ""
    finally:
        STRICT_TIER.reset(saved_tier)
        USE_OPENROUTER.reset(saved_or)


def get_reasoning_effort_for_task(plan: str, complexity: str) -> str:
    p = _plan_tier(plan)
    if complexity == "trivial":
        return "low"
    if complexity == "hard":
        return "high" if p in ("plus", "premium") else "medium"
    return "medium" if p in ("plus", "premium") else "low"


CODEGEN_PATTERN = re.compile(r"\b(?:build|write|create|make|generate|implement)\b[^\n]{0,80}\b(?:html|app|game|simulat\w*|three\.?js|website|page|interpreter|script|program|dashboard)\b", re.IGNORECASE)


def adjust_effort_for_codegen(effort: str, text: str) -> str:
    """Requested effort is sent as requested. An empty completion still steps high down to medium, then low."""
    return effort


def get_max_tokens_for_task(plan: str, is_coding: bool, complexity: str) -> int:
    if complexity == "trivial":
        return 400
    return get_max_tokens_for_plan(plan, is_coding=is_coding)


def get_temperature_for_task(plan: str, is_coding: bool, complexity: str) -> float:
    if complexity == "trivial":
        return 0.6
    t = get_temperature_for_plan(plan)
    return min(t, 0.2) if is_coding else t


def can_use_uploads(plan: str) -> bool:
    return _plan_tier(plan) in ("plus", "premium")


def summarize_title(text: str, reply: Optional[str] = None) -> Optional[str]:
    try:
        user_bit = latex_to_unicode(re.sub(r"```[\s\S]*?(```|$)", " [code] ", run5.strip_tool_json(text or "")))[:500]
        asst_bit = latex_to_unicode(re.sub(r"```[\s\S]*?(```|$)", " [code] ", run5.strip_tool_json(reply or "")))[:500] if reply else ""
        blob = ("User: " + user_bit + ("\nDaedalus: " + asst_bit if asst_bit else "")).strip()
        out = call_llm_with_failover(
            MODEL_FREE,
            [{"role": "system", "content": "Write a 3 to 6 word title (under 50 characters) summarizing this first chat exchange. Title case, no quotes, no trailing punctuation, no emojis. Output only the title."},
             {"role": "user", "content": "Exchange to title:\n" + blob}],
            0.2, 400, False, "low",
        )
        t = re.sub(r"[\"'`*#]", "", (out or "").strip().splitlines()[0] if (out or "").strip() else "").strip(" .:-")
        h = len(t) // 2
        if h > 4 and t[:h].strip() == t[h:].strip():
            t = t[:h].strip()
        t = re.sub(r"(\w)([A-Z][a-z])", lambda m: m.group(1) + " " + m.group(2) if not re.search(r"[A-Z][a-z]+$", t[:t.find(m.group(0)) + 1]) else m.group(0), t) if re.search(r"[a-z][A-Z][a-z]", t) else t
        words_t = t.split()
        while len(words_t) > 2 and (len(" ".join(words_t)) > 56 or len(words_t) > 7 or words_t[-1].isdigit() or words_t[-1].lower() in ("and", "of", "the", "for", "with", "to", "a", "in")):
            words_t.pop()
        t = " ".join(words_t)
        low = ((text or "") + " " + (reply or "")).lower()
        words = {w for w in re.findall(r"[a-z0-9]{4,}", low)}
        foreign = [w for w in re.findall(r"\b(?:[A-Z]{2,}\w*|\w*\d\w*|[A-Z][a-z]+[A-Z]\w*)\b", t) if w.lower() not in low and not w.isdigit()]
        overlap = any(w in words or w.rstrip("s") in words for w in re.findall(r"[a-z0-9]{4,}", t.lower()))
        ok = not re.search(r"(?i)unavailable|cannot|can.t|sorry|not available", t) and "\\" not in t and 2 <= len(t) <= 60 and len(t.split()) <= 9 and not foreign and (overlap or len(t.split()) <= 6)
        return t[:60] if ok else None
    except Exception:
        return None


_STOP = set("what which when where who whom whose why how does did is are was were the and for with from that this into your you give each explain cite sources source their there have has about than then them they also only".split())


_NEWS_NOISE = _STOP | {"latest", "today", "news", "headline", "headlines", "breaking", "morning", "current", "currently", "update", "updates", "recent", "recently", "right"}


def _query_is_news(query: str) -> bool:
    return bool(re.search(r"\b(?:news|headline|breaking|latest|today)\b", query or "", re.I))


_QUERY_ALIASES = {
    "spacex": ("spacex", "starship", "falcon", "starlink", "starbase"),
    "starship": ("starship", "spacex", "superheavy", "starbase"),
    "starlink": ("starlink", "spacex"),
}


def _query_match_terms(words: set) -> set:
    out = set(words)
    for w in words:
        out.update(_QUERY_ALIASES.get(w, ()))
    return out


def source_is_relevant(item: Dict[str, Any], query: str) -> bool:
    newsy = _query_is_news(query)
    noise = _NEWS_NOISE if newsy else _STOP
    words = {w for w in re.findall(r"[a-z0-9]{4,}", (query or "").lower()) if w not in noise}
    hay = ((item.get("title") or "") + " " + (item.get("snippet") or "") + " " + (item.get("content") or "")[:1500]).lower()
    terms = _query_match_terms(words)
    hits = sum(1 for w in terms if w[:6] in hay)
    if newsy and words and words <= {"space", "nasa", "rocket", "launch", "orbit", "spaceflight"}:
        site = ((item.get("site") or "") + " " + (item.get("url") or "")).lower()
        if hits >= 1 or any(host in site for host in ("spaceflight", "nasa.gov", "space.com", "spacenews", "spaceflightnow")):
            return True
    if newsy:
        return not words or hits >= 1
    if len(words) < 2:
        return True
    need = -(-len(words) // 2) if "arxiv" in (item.get("site") or "") else -(-len(words) // 4)
    return hits >= max(2, need)


def title_source_text(*parts: str) -> str:
    """Shared title input: strip tool JSON and code fences from every message in the exchange."""
    blob = " ".join(run5.strip_tool_json(p or "") for p in parts if (p or "").strip())
    return re.sub(r"```[\s\S]*?(```|$)", " ", blob)


def format_conversation_title(user_text: str, reply: str = "") -> str:
    """One title formatter for chat, upload, computer-use, and regenerations."""
    return make_conversation_title(title_source_text(user_text, reply))


def make_conversation_title(text: str) -> str:
    t = re.sub(r"\s+", " ", re.sub(r"```[\s\S]*?(```|$)", " ", run5.strip_tool_json(text or ""))).strip(" .:-") or "New chat"
    t = latex_to_unicode(t) if "\\" in t else t
    m = re.match(r"^[^:]{0,60}:\s*(.{8,})$", t)
    if m and re.search(r"\b(?:answer|please|respond|reply|precisely|hedging|quickly|briefly|following)\b", t[:m.start(1)], flags=re.IGNORECASE):
        t = m.group(1)
    t = re.sub(r"^\(?1\)\s*", "", t)
    t = re.sub(r"^(?:please\s+|can you\s+|could you\s+|i need you to\s+)", "", t, flags=re.IGNORECASE)
    t = t[:1].upper() + t[1:]
    if len(t) > 48:
        cut = t[:48]
        t = (cut[:cut.rfind(" ")] if " " in cut[20:] else cut).rstrip(" ,;:") + "..."
    return t


def conversation_title_is_default(title: Optional[str]) -> bool:
    return (title or "New chat") in ("New chat", "Temporary chat")


async def maybe_apply_generated_title(db: Session, conv: "Conversation", user_text: str, reply: str = "") -> None:
    """Title a chat only after the first assistant reply, and never overwrite a user-set title."""
    if db is None or conv is None:
        return
    try:
        db.refresh(conv)
    except Exception:
        pass
    if not conversation_title_is_default(conv.title):
        return
    nice = None
    try:
        nice = await asyncio.wait_for(asyncio.to_thread(summarize_title, user_text, reply), timeout=2.5)
    except Exception:
        nice = None
    if not nice:
        nice = format_conversation_title(user_text, reply)
    try:
        db.refresh(conv)
    except Exception:
        pass
    if nice and conversation_title_is_default(conv.title):
        conv.title = nice[:120]


def get_user_conversation(db: Session, user: User, conversation_id: int) -> Conversation:
    conv = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.user_id == user.id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Chat not found")
    return conv


def _strip_leak_segment(cleaned: str) -> str:
    cleaned = re.sub(r"<(think|thinking|reasoning|reflection|analysis)>[\s\S]*?</\1>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^\s*<(?:think|thinking|reasoning|analysis)>[\s\S]*?(?=```|^#{1,3} |\Z)", "", cleaned, flags=re.IGNORECASE | re.MULTILINE) if re.match(r"\s*<(?:think|thinking|reasoning|analysis)>", cleaned, re.I) else cleaned
    cleaned = re.sub(r"^\s*[\s\S]*?</(?:think|thinking|reasoning|reflection|analysis)>", "", cleaned, count=1, flags=re.IGNORECASE)
    cleaned = re.sub(r"<!--\s*DAEDALUS_CTX_START\s*-->[\s\S]*?<!--\s*DAEDALUS_CTX_END\s*-->", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"<(?:tool_call|tool_calls|function_call|tool_response|tool_result|start_function_call)>[\s\S]*?</(?:tool_call|tool_calls|function_call|tool_response|tool_result|start_function_call|end_function_call)>",
        "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(
        r"<(?:tool_call|tool_calls|function_call|tool_response|tool_result|start_function_call)\b[^>]*>(?:(?!\n\s*\n)[\s\S]){0,2500}",
        "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<\|(?:tool_call|tool_calls|function_call|im_start|im_end|channel|think|thinking|analysis|final)\|>", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<!--\s*(?:DAEDALUS_CTX_START|DAEDALUS_CTX_END|COMPUTER_USE)\s*-->", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</(?:tool_call|tool_calls|function_call|think|thinking|reasoning|reflection|analysis|end_function_call)>", "", cleaned, flags=re.IGNORECASE)
    return cleaned


def strip_thinking_and_tool_tags(text: str) -> str:
    if not text:
        return ""
    parts = re.split(r"(```[\s\S]*?```)", text)
    return "".join(p if p.startswith("```") else _strip_leak_segment(p) for p in parts).strip()


def ensure_code_fences(text: str) -> str:
    if not text:
        return ""
    stripped = strip_thinking_and_tool_tags(text)
    fence_count = len(re.findall(r"```", stripped))
    if fence_count % 2 == 1:
        return stripped + "\n```"
    if fence_count >= 2:
        return stripped
    if re.match(r"^(?:<!DOCTYPE\s+html|<html\b|<head\b|<body\b|<style\b|<div\b)", stripped, flags=re.IGNORECASE):
        return f"```html\n{stripped}\n```"
    lines = stripped.splitlines()
    if len(lines) >= 4:
        fl = lines[0].strip()
        if re.match(r"^(?:import\s+\w+|from\s+[\w\.]+\s+import\s+|def\s+\w+\s*\(|async\s+def\s+\w+\s*\(|class\s+\w+)", fl):
            return f"```python\n{stripped}\n```"
        if re.match(r"^(?:const\s+\w+|let\s+\w+|function\s+\w+|export\s+default|import\s+.*from\s+['\"])", fl):
            return f"```javascript\n{stripped}\n```"
        if re.match(r"^(?:use\s+std::|fn\s+main\s*\(|pub\s+struct\s+|impl\s+)", fl):
            return f"```rust\n{stripped}\n```"
    return stripped


_LATEX_SYMBOLS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
    "theta": "θ", "vartheta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
    "times": "×", "oplus": "⊕", "otimes": "⊗", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "approx": "≈", "sim": "∼", "simeq": "≃", "equiv": "≡",
    "neq": "≠", "ne": "≠", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ll": "≪", "gg": "≫", "propto": "∝", "infty": "∞",
    "Longrightarrow": "⟹", "longrightarrow": "⟶", "Leftrightarrow": "⇔", "Longleftrightarrow": "⟺", "iff": "⟺", "therefore": "∴", "because": "∵",
    "uparrow": "↑", "downarrow": "↓", "searrow": "↘", "nearrow": "↗", "land": "∧", "lor": "∨", "neg": "¬", "setminus": "∖", "emptyset": "∅", "varnothing": "∅",
    "aleph": "ℵ", "Re": "ℜ", "Im": "ℑ", "star": "⋆", "ast": "∗", "bullet": "•", "prime": "′", "langle": "⟨", "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋",
    "lceil": "⌈", "rceil": "⌉", "colon": ":", "vert": "|", "Vert": "‖", "mid": "|", "triangle": "△", "square": "□", "checkmark": "✓",
    "to": "→", "rightarrow": "→", "Rightarrow": "⇒", "leftarrow": "←", "leftrightarrow": "↔", "implies": "⇒", "mapsto": "↦",
    "sum": "Σ", "prod": "Π", "int": "∫", "oint": "∮", "partial": "∂", "nabla": "∇", "circ": "°", "degree": "°",
    "in": "∈", "notin": "∉", "ni": "∋", "owns": "∋", "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "nsubseteq": "⊈", "nsupseteq": "⊉", "subsetneq": "⊊", "supsetneq": "⊋", "cup": "∪", "cap": "∩", "forall": "∀", "exists": "∃", "hbar": "ħ", "ell": "ℓ",
    "dots": "…", "ldots": "…", "cdots": "⋯", "angle": "∠", "perp": "⊥", "parallel": "∥", "dot": "", "vec": "", "hat": "", "bar": "",
    "sin": "sin", "cos": "cos", "tan": "tan", "ln": "ln", "log": "log", "exp": "exp", "max": "max", "min": "min", "lim": "lim",
}
_SUP_SRC = "0123456789+-=()abcdefghijklmnoprstuvwxyzABDEGHIJKLMNOPRTUVW"
_SUP_DST = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂ"
_SUP = str.maketrans(_SUP_SRC, _SUP_DST)
_SUB = str.maketrans("0123456789+-=()aeoxijknmprst", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓᵢⱼₖₙₘₚᵣₛₜ")
_SUP_OK = set(_SUP_SRC) | set(_SUP_DST)
_SUB_OK = set("0123456789+-=()aeoxijknmprst") | set("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓᵢⱼₖₙₘₚᵣₛₜ")
_UNSUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓᵢⱼₖₙₘₚᵣₛₜ", "0123456789+−=()aeoxijknmprst")
_UNSUP = str.maketrans(_SUP_DST, _SUP_SRC.replace("-", "−"))
_DASHES = str.maketrans({"‑": "-", "−": "-", "–": "-"})


def tidy_unicode_math(line: str) -> str:
    """Final pass on converted math: superscript ^(...) groups that fit, and turn integral/sum limits a^b into (a→b)."""
    def lim(m: "re.Match") -> str:
        lo = m.group(2).translate(_UNSUB).strip("_{} ")
        lo = lo[1:-1] if _single_group(lo) else lo
        hi = m.group(3).strip("{}() ").translate(_UNSUP)
        return (f"{m.group(1)}({lo}→{hi})" if lo else f"{m.group(1)}(→{hi})") + " "
    line = re.sub(r"\blim_\(([^()]*)\)\s*", r"lim(\1) ", line)
    line = re.sub(r"([∫∑Σ∏∮\]|])\s?(_?(?:\([^()\s]+\)|[₀-₉₊₋₌ₐ-ₜᵢⱼₖₙₘₚᵣₛ\w\-−+=π∞.]*))\^(\{[^{}\s]+\}|\([^()\s]+\)|[−\-]?(?:∞|π|\w+))", lim, line)
    line = re.sub(r"(?<![\w])e\^\(([^()]*(?:\([^()]*\)[^()]*)*)\)", lambda m: m.group(0) if all(c in _SUP_OK for c in m.group(1).translate(_DASHES).replace(" ", "")) else f"exp({m.group(1)})", line)
    def sup(m: "re.Match") -> str:
        inner = m.group(1).translate(_DASHES).replace(" ", "")
        return inner.translate(_SUP) if inner and all(c in _SUP_OK for c in inner) else m.group(0)
    line = re.sub(r"→([^()\s]*)\) {2,}", r"→\1) ", line)
    line = re.sub(r"\^\(([^()]{1,24})\)", sup, line)
    line = re.sub(r"\^([‑−\-]?[\w])(?![\w(])", lambda m: m.group(1).translate(_DASHES).translate(_SUP) if all(c in _SUP_OK for c in m.group(1).translate(_DASHES)) else m.group(0), line)
    return line


def _read_group(t: str, i: int) -> Tuple[str, int]:
    """Read one TeX argument starting at t[i]: a balanced {...} group, a \\command, or a single char."""
    while i < len(t) and t[i] in " \n\t":
        i += 1
    if i >= len(t):
        return "", i
    if t[i] == "{":
        depth, j = 0, i
        while j < len(t):
            if t[j] == "{":
                depth += 1
            elif t[j] == "}":
                depth -= 1
                if depth == 0:
                    inner = t[i + 1:j]
                    if inner.count(")") > inner.count("("):
                        cut = inner.index(")")
                        return inner[:cut], i + 1 + cut
                    return inner, j + 1
            j += 1
        m = re.match(r"[\w\.\u0370-\u03ff]+", t[i + 1:])
        if m:
            return m.group(0), i + 1 + len(m.group(0))
        return "", i + 1
    if t[i] == "\\":
        m = re.match(r"\\[A-Za-z]+", t[i:])
        if m:
            return m.group(0), i + len(m.group(0))
        return t[i:i + 2], i + 2
    return t[i], i + 1


def _wrap(x: str) -> str:
    x = x.strip()
    return x if re.fullmatch(r"[\w\.\u0370-\u03ff′]+", x) or _single_group(x) else f"({x})"


_MATRIX_ENV = re.compile(r"\\begin\{([pbvBV]?matrix|array)\}(?:\{[^{}]*\})?([\s\S]*?)\\end\{\1\}")


def _matrix_to_text(m: "re.Match") -> str:
    rows = [r for r in re.split(r"\\\\(?:\s*\[[^\]\n]{0,10}\])?", m.group(2)) if r.strip()]
    cells = [[latex_to_unicode(c.strip()) or "0" for c in r.split("&")] for r in rows]
    body = "[" + ", ".join("[" + ", ".join(r) + "]" for r in cells) + "]"
    return ("det" + body) if m.group(1) in ("vmatrix", "Vmatrix") else body


_FN_GLUE = re.compile(r"(?<=[0-9₀-₉)²³])(?=(?:ln|log|sin|cos|tan|exp|arctan|sinh|cosh|tanh)(?![a-z]))|(?<=\d[a-z])(?=(?:ln|log|sin|cos|tan|exp)(?![a-z]))")


def latex_to_unicode(t: str) -> str:
    out = _latex_to_unicode_core(t)
    if out is t:
        return out
    out = _FN_GLUE.sub(" ", out)
    out = re.sub(r"(?<![A-Za-z\\])([b-zA-Zα-ω])(ln|cos|sin|tan|exp|log)(?=[\s(θφαβγω\d])", r"\1 \2", out)
    return re.sub(r"([Σ∑∏][₀₁₂₃₄₅₆₇₈₉ₐₑₒₓₕₖₗₘₙₚₛₜᵢⱼ₊₋₌₍₎]+(?:\^∞|[⁰¹²³⁴⁵⁶⁷⁸⁹ⁱⁿᵃᵇᶜᵈᵉᶠᵍʰʲᵏˡᵐᵒᵖʳˢᵗᵘᵛʷˣʸᶻᴬᴮᴰᴱᴳᴴᴵᴶᴷᴸᴹᴺᴼᴾᴿᵀᵁⱽᵂ⁺⁻⁼⁽⁾∞]*))(?![₀₁₂₃₄₅₆₇₈₉ₐₑₒₓₕₖₗₘₙₚₛₜᵢⱼ₊₋₌₍₎⁰¹²³⁴⁵⁶⁷⁸⁹ⁱⁿ⁺⁻⁼⁽⁾∞^])(?=[\w(])", r"\1 ", out)


def _latex_to_unicode_core(t: str) -> str:
    """Converts TeX math (including partially broken output) to readable Unicode with balanced brace handling."""
    if not t or not re.search(r"[\\^_{}$]", t):
        return t
    t = re.sub(r"(?<=[_^])\\(?:text|mathrm|textrm|mathit|operatorname)\s*(?=\{)", "", t)
    t = re.sub(r"(?<=[_^])\{\s*\\(?:rm|mathrm|textrm|it|bf|sf)\s+([^{}]*)\}", r"{\1}", t)
    t = re.sub(r"\{\s*\\(?:rm|mathrm|textrm|it|bf|sf)\s+([^{}]*)\}", r"\1", t)
    t = re.sub(r"\\(?:rm|it|bf|sf)\b\s*", "", t)
    t = re.sub(r"\\(?:left|right)\s*\.", "", t)
    t = re.sub(r"\\(?:left|bigl|Bigl|big|Big)\s*\[\s*", "[", t)
    t = re.sub(r"\s*\\(?:right|bigr|Bigr|big|Big)\s*\]", "]", t)
    t = _MATRIX_ENV.sub(_matrix_to_text, t)
    t = re.sub(r"\\(?:begin|end)\s*\{[a-zA-Z*]+\}(?:\{[^{}]*\})?", "", t)
    t = re.sub(r"\\\\(?:\s*\[[^\]\n]{0,8}\])?", "\x00", t)
    t = re.sub(r"\s*&\s*(?=[=<>≈≤≥]|\\(?:approx|le|ge|leq|geq|equiv|sim|to)\b)", " ", t)
    t = re.sub(r"(?<=\S)\s*&\s*", " ", t) if "\\" in t or "=" in t else t
    t = re.sub(r"\$\$([\s\S]+?)\$\$", r"\1", t)
    t = re.sub(r"(?<![\w\\])\$([^$\n]*[\\^_][^$\n]*)\$", r"\1", t)
    t = re.sub(r"(?<![\w$\\])\$([A-Za-z|\\][^$\n]{0,40}?)\$(?![\w$])", r"\1", t)
    t = re.sub(r"\\pmod\s*\{([^{}]*)\}", r"(mod \1)", t)
    t = re.sub(r"\\(?:bmod|mod)(?![A-Za-z])", " mod ", t)
    t = re.sub(r"\\\[\s*([\s\S]*?)\s*\\\]", r"\1", t)
    t = re.sub(r"\\\(\s*([\s\S]*?)\s*\\\)", r"\1", t)
    t = re.sub(r"\\(?:left|right|[bB]igg?[lrm]?|displaystyle|textstyle|limits|nolimits|tag\*?\{[^{}]*\})(?![A-Za-z])", "", t)
    t = re.sub(r"\\(?:left|right)(?=[.\[\]()|])\.?", "", t)
    t = re.sub(r"\\[!,;:> ]", lambda m: "" if m.group(0) == "\\!" else " ", t)
    t = re.sub(r"\\q?quad(?![A-Za-z])", " ", t)
    out: List[str] = []
    i, n = 0, len(t)
    while i < n:
        ch = t[i]
        if ch == "\\":
            m = re.match(r"\\([A-Za-z]+)", t[i:])
            if not m:
                out.append(t[i + 1:i + 2] if t[i + 1:i + 2] in "{}%$#&_" else "")
                i += 2
                continue
            cmd = m.group(1)
            i += len(m.group(0))
            if cmd in ("frac", "dfrac", "tfrac"):
                a, i = _read_group(t, i)
                b, i = _read_group(t, i)
                den = latex_to_unicode(b).strip()
                den = den if re.fullmatch(r"[\d\.]+|[^\W\d]", den) or _single_group(den) else f"({den})"
                num = latex_to_unicode(a).strip()
                if num and den.strip("() ") in ("", "1"):
                    out.append(num + (" " if i < n and (t[i].isalnum() or t[i] == "\\") else ""))
                elif num and den and len(num) <= 40 and len(den) <= 40 and "\n" not in num + den:
                    # U+2044 FRACTION SLASH: reads as a/b in any client; the current client stacks it.
                    out.append(_wrap(num) + "\u2044" + _wrap(latex_to_unicode(b)) + (" " if i < n and (t[i].isalnum() or t[i] == "\\") else ""))
                else:
                    out.append(f"{_wrap(latex_to_unicode(a))}/{den}" + (" " if i < n and t[i].isalnum() else ""))
            elif cmd == "sqrt":
                deg = ""
                if i < n and t[i] == "[":
                    k = t.find("]", i)
                    if k != -1:
                        deg, i = t[i + 1:k], k + 1
                a, i = _read_group(t, i)
                root = {"3": "∛", "4": "∜"}.get(deg.strip(), (deg.strip().translate(_SUP) + "√") if deg.strip() else "√")
                out.append(root + _wrap(latex_to_unicode(a)))
            elif cmd in ("boxed", "fbox"):
                a, i = _read_group(t, i)
                out.append("**[ " + latex_to_unicode(a).strip() + " ]**")
            elif cmd in ("overset", "stackrel", "underset") and re.match(r"\s*\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}\s*\{", t[i:]):
                a, i = _read_group(t, i)
                b, i = _read_group(t, i)
                lab, base = latex_to_unicode(a).strip(), latex_to_unicode(b).strip()
                out.append(f"{base}⁽{lab.translate(_SUP)}⁾" if cmd != "underset" and lab and len(lab) <= 6 and all(c in _SUP_OK for c in lab) else f"{base}\u2009({lab})")
            elif cmd == "binom":
                a, i = _read_group(t, i)
                b, i = _read_group(t, i)
                out.append(f"C({latex_to_unicode(a)}, {latex_to_unicode(b)})")
            elif cmd in ("text", "mathrm", "mathbf", "mathit", "operatorname", "textbf", "textit", "mathcal", "boldsymbol", "mathsf", "unit", "mathbb", "textrm", "mbox"):
                a, i = _read_group(t, i)
                out.append(latex_to_unicode(a))
            elif cmd in ("vec", "hat", "bar", "dot", "ddot", "overline", "tilde"):
                a, i = _read_group(t, i)
                mark = {"vec": "\u20d7", "hat": "\u0302", "bar": "\u0304", "dot": "\u0307", "ddot": "\u0308", "overline": "\u0304", "tilde": "\u0303"}[cmd]
                a = latex_to_unicode(a)
                out.append(a + mark if len(a) == 1 else a)
            else:
                sym = _LATEX_SYMBOLS.get(cmd, cmd)
                out.append(sym + " " if sym.isalpha() and sym.isascii() and i < n and t[i] not in " ({^_" else sym)
            continue
        if ch in "^_" and i + 1 < n:
            if t[i + 1] == "(":
                k, depth = i + 1, 0
                while k < n:
                    depth += 1 if t[k] == "(" else (-1 if t[k] == ")" else 0)
                    if depth == 0:
                        break
                    k += 1
                inner = latex_to_unicode(t[i + 2:k]).translate(_DASHES).replace(" ", "")
                table, ok = (_SUP, _SUP_OK) if ch == "^" else (_SUB, _SUB_OK)
                if inner and all(c in ok for c in inner):
                    out.append(inner.translate(table))
                else:
                    out.append(ch + "(" + inner + ")")
                i = k + 1
                continue
            if t[i + 1].isdigit():
                m_d = re.match(r"\d+", t[i + 1:])
                a, i = m_d.group(0), i + 1 + len(m_d.group(0))
            else:
                a, i = _read_group(t, i + 1)
            a = latex_to_unicode(a).strip().translate(_DASHES)
            ok, table = (_SUP_OK, _SUP) if ch == "^" else (_SUB_OK, _SUB)
            if a and all(c in ok for c in a):
                out.append(a.translate(table))
            else:
                out.append(f"{ch}({a})" if len(a) > 1 else f"{ch}{a}")
            continue
        out.append(ch)
        i += 1
    res = "".join(out)
    # Set literals such as {a, b} stay in braces. Other balanced TeX groups become parentheses.
    held_sets: List[str] = []

    def _hold_set(m: "re.Match") -> str:
        held_sets.append("{" + m.group(1) + "}")
        return "\ue010" + str(len(held_sets) - 1) + "\ue011"

    res = re.sub(r"\{([^{}]*(?:[,|]|_[A-Za-z0-9]|[₀-₉])[^{}]*)\}", _hold_set, res)
    if res.count("{") != res.count("}") or re.search(r"[√π∫Σ=^]", res):
        res = res.replace("{", "(").replace("}", ")") if res.count("{") == res.count("}") else res.replace("{", "").replace("}", "")
    if held_sets:
        res = re.sub(r"\ue010(\d+)\ue011", lambda m: held_sets[int(m.group(1))], res)
    res = re.sub(r"\(\(([^()]*)\)\)", r"(\1)", res)
    return res.replace("\x00", "\n")


def _single_group(x: str) -> bool:
    if not (x.startswith("(") and x.endswith(")")):
        return False
    depth = 0
    for k, ch in enumerate(x):
        depth += 1 if ch == "(" else (-1 if ch == ")" else 0)
        if depth == 0 and k < len(x) - 1:
            return False
    return True


_DISPLAY_MATH = re.compile(r"\\\[[\s\S]*?\\\]|\$\$[\s\S]*?\$\$|\\begin\{(\w+\*?)\}[\s\S]*?\\end\{\1\}")


def _latex_line_filter(seg: str) -> str:
    """Apply LaTeX conversion only to lines that look like math, leaving prose, JSON-ish text and inline code untouched."""
    seg = _DISPLAY_MATH.sub(lambda m: "\n".join(tidy_unicode_math(l.strip()) for l in latex_to_unicode(re.sub(r"\s*\n\s*", " ", m.group(0))).split("\n") if l.strip()), seg)
    lines = []
    for line in seg.split("\n"):
        line = re.sub(r"\bboxed\(([^()]*)\)", r"[ \1 ]", line)
        if re.search(r"(?<![\w$])\$[A-Za-z][^$\n]{0,40}?\$|\\[A-Za-z]+|\\[\(\)\[\]!,;\\]|\^\{|_\{|\$[^$\n]*[\\^_]|[\w\)\]∫Σ∑∏₀-₉ₙ]\^[\w\(\-‑−∞π{]|&=", line):
            parts = re.split(r"(`[^`\n]+`)", line)
            line = "".join(p if p.startswith("`") else tidy_unicode_math(latex_to_unicode(p)) for p in parts)
        lines.append(line)
    out = "\n".join(lines)
    return re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", out)


_SCAFFOLD_SECTION = re.compile(
    r"(?ims)^[ \t]*#{1,6}[ \t]*\**[ \t]*(?:Requirements(?: checklist)?|Independent Re-?solution|"
    r"Verification via Python Tests|Self[- ]Check|Verifier Notes)[ \t]*:?[ \t]*\**[ \t]*\n"
    r"(?:(?!^[ \t]*#{1,6}[ \t]).*\n)*"
)
_SCAFFOLD_LINE = re.compile(
    r"(?im)^[ \t]*(?:The draft answer correctly covers[^\n]*|No additional constraints on format[^\n]*|"
    r"Writing and checking the code[^\n]*|VERDICT:\s*(?:OK|WRONG)[^\n]*)\n?"
)
_SCAFFOLD_MARK = re.compile(
    r"Independent Re-?solution|Verification via Python Tests|The draft answer correctly covers|VERDICT:\s*(?:OK|WRONG)",
    re.I,
)


def strip_internal_scaffold(text: str) -> str:
    """Drop 1.2 verifier/checklist sections if they leaked into the user-visible draft."""
    if not text:
        return ""
    leaked = bool(_SCAFFOLD_MARK.search(text))
    parts = re.split(r"(```[\s\S]*?```)", text)
    out = []
    for part in parts:
        if part.startswith("```"):
            out.append(part)
            continue
        seg = _SCAFFOLD_SECTION.sub("\n", part) if leaked else re.sub(
            r"(?ims)^[ \t]*#{1,6}[ \t]*\**[ \t]*(?:Independent Re-?solution|Verification via Python Tests)[ \t]*:?[ \t]*\**[ \t]*\n(?:(?!^[ \t]*#{1,6}[ \t]).*\n)*",
            "\n",
            part,
        )
        seg = _SCAFFOLD_LINE.sub("", seg)
        out.append(seg)
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()


def strip_reasoning_leak(text: str) -> str:
    """Fallback models sometimes ship their scratch work; keep only the final answer section and drop self-check blocks."""
    text = strip_internal_scaffold(text)
    m = None
    for m in re.finditer(r"^\s*\**(?:Final Answer(?: Formulation)?|Final Response|Final Output)\s*:?\**\s*:?\s*$", text, flags=re.IGNORECASE | re.MULTILINE):
        pass
    if m and len(text) - m.end() > 40:
        text = text[m.end():].lstrip("\n")
    text = re.sub(r"^\s*\**(?:Self[- ]Check|Sanity Check|Scratch(?:pad)?|Drafting(?: the response)?)\s*:?\**\s*:?\s*\n(?:(?!\n\s*\n)[\s\S])*\n?", "", text, flags=re.IGNORECASE | re.MULTILINE)
    return re.sub(r"(?<![\w$])\$([0-9][0-9.,\s+\-−×*/()=√]*[0-9)])\$(?![\w$])", r"\1", text) if re.search(r"\$[0-9][^$\n]*[=,][^$\n]*\$", text) else text


def linkify_bare_sources(text: str) -> str:
    """Bare 'en.wikipedia.org/wiki/X' or 'https://...' citations outside code become markdown links."""
    parts = re.split(r"(```[\s\S]*?```)", text)

    def fix(p: str) -> str:
        p = re.sub(r"(?<![\[\w])\[((?:www\.)?(?:nobelprize\.org|britannica\.com|nasa\.gov|nih\.gov|who\.int|nature\.com|[a-z]{2}\.wikipedia\.org))\](?!\()", lambda m: f"[{m.group(1)}](https://{m.group(1)})", p)
        return re.sub(r"(?<![\[/\w.@])((?:[a-z0-9-]+\.)*(?:wikipedia\.org|nobelprize\.org|nasa\.gov|britannica\.com|[a-z0-9-]+\.edu|[a-z0-9-]+\.gov)/[^\s)<>\]]*[\w/])", lambda m: f"[{m.group(1)}](https://{m.group(1)})", p)
    return "".join(x if x.startswith("```") else fix(x) for x in parts)


def star_bullets(text: str) -> str:
    parts = re.split(r"(```[\s\S]*?```)", text)
    return "".join(x if x.startswith("```") else re.sub(r"(?m)^([ \t]*)\*[ \t]{1,4}(?=\S)", r"\1• ", x) for x in parts)


def fix_degree_marks(text: str) -> str:
    text = re.sub(r"\^[ \t]*(?:\([ \t]*(?:°|∘|\\circ)[ \t]*\)|\{[ \t]*(?:°|∘|\\circ)[ \t]*\}|°|∘|\\circ)", "°", text)

    def sci_deg(m: "re.Match") -> str:
        try:
            v = float(m.group(2)) * 10 ** int(m.group(3).replace("−", "-"))
        except ValueError:
            return m.group(0)
        return f"{m.group(1)}{v:g}°"
    text = re.sub(r"([-−]?)(\d+(?:\.\d+)?)[ \t]*[×x][ \t]*10\^\(?([-−]?\d+)[ \t]*°\)?", sci_deg, text)
    return re.sub(r"°(?=[A-Za-z])", "° ", text)


def bold_boxed_lines(text: str) -> str:
    parts = re.split(r"(```[\s\S]*?```)", text)

    def fix(p: str) -> str:
        p = re.sub(r"【\s*([^【】\n]{1,200}?)\s*】", r"[ \1 ]", p)
        for _ in range(2):
            p = re.sub(r"\*{0,2}\[\s*\*{0,2}\[\s*([^\[\]\n]{1,200}?)\s*\]\*{0,2}\s*\]\*{0,2}", r"[ \1 ]", p)
        p = re.sub(r"\*{0,2}\[\s*([^\[\]\n]{1,200}?)\s*\]\*{0,2}[ \t]*#[ \t]*([A-Za-z][\w/^ ]{0,24}?)[ \t]*\**[ \t]*(?=$|[,;)\n])",
                   lambda m: "[ " + m.group(1) + ("" if m.group(2).strip().lower() in ("dimensionless", "unitless", "ratio", "none") else " " + m.group(2).strip()) + " ]", p, flags=re.M)
        p = re.sub(r"(?m)^([ \t]*(?:[•\-]\s*)?(?:\([a-z0-9]\)\s*)?(?:[^\[\]\n]{0,40}:\s*)?)\[([^\s\[\]][^\[\]\n]{0,198}?)\](?=\s*(?:\(|$))(?!\()", r"\1[ \2 ]", p)
        p = re.sub(r"(\[ [^\[\]\n]*?(?<![\d.])\d+)\.(?=\s+[^\d\s])", r"\1.0", p)
        p = re.sub(r"(\[ [^\[\]\n]*?)\s+#\s*([A-Za-z][\w/^]{0,12})[\w/^ ]{0,12}?\s*( \])", lambda m: m.group(1) + ("" if m.group(2).lower() in ("dimensionless", "unitless", "ratio") else " " + m.group(2)) + m.group(3), p)
        p = re.sub(r"(?<!\*)\[ ([^\[\]\n]{1,200}) \](?!\*|\()", r"**[ \1 ]**", p)
        return re.sub(r"(?<![\w.])[-−‑](0(?:\.0+)?)(?![\d.])", r"\1", p)
    return "".join(p if p.startswith("```") else fix(p) for p in parts)


def clean_markdown_and_math(text: str) -> str:
    """Leave Markdown tables as tables. The page renders the pipes; flattening them hid column headers."""
    if not text:
        return ""
    parts = re.split(r"(```[\s\S]*?```)", text)
    out = []
    for part in parts:
        if part.startswith("```") and part.endswith("```"):
            out.append(part)
            continue
        seg = _latex_line_filter(part)
        if part.endswith("\n") and not seg.endswith("\n"):
            seg += "\n"
        out.append(seg)
    return "".join(out).strip()


def _norm_domain(url_or_netloc: str) -> str:
    d = urllib.parse.urlparse(url_or_netloc).netloc.lower() if "://" in url_or_netloc else url_or_netloc.lower()
    return re.sub(r"^(?:www\.|old\.|m\.|mobile\.)", "", d)


def strip_unverified_links(text: str, allowed_urls: List[str]) -> str:
    if not text:
        return ""
    allowed_set = {u.strip().lower() for u in allowed_urls if u}
    allowed_domains = {_norm_domain(u) for u in allowed_urls if u}
    trusted_domains = {
        "coinbase.com", "kraken.com", "open-meteo.com", "nextspaceflight.com",
        "finance.yahoo.com", "arxiv.org", "export.arxiv.org", "wikipedia.org",
        "github.com", "stackoverflow.com", "stackexchange.com", "doi.org",
        "nasa.gov", "spacex.com", "rockstargames.com", "nobelprize.org", "britannica.com", "nih.gov", "who.int",
        "nature.com", "science.org", "royalsocietypublishing.org", "cern.ch", "esa.int", "noaa.gov", "nist.gov",
        "binance.com", "news.ycombinator.com", "learn.microsoft.com", "huggingface.co",
        "python.org", "docs.python.org", "developer.mozilla.org", "mdn.io", "readthedocs.io",
        "cppreference.com", "go.dev", "rust-lang.org", "nodejs.org", "pypi.org", "w3.org",
        "rfc-editor.org", "postgresql.org", "docs.oracle.com", "numpy.org", "pandas.pydata.org",
    }

    def is_url_permitted(u_str: str) -> bool:
        u_low = u_str.strip().lower()
        nd = _norm_domain(u_low)
        return u_low in allowed_set or nd in allowed_domains or any(nd == td or nd.endswith("." + td) for td in trusted_domains)

    def check_md_link(match: re.Match) -> str:
        label, url = match.group(1), match.group(2).strip()
        return match.group(0) if is_url_permitted(url) else label

    parts = re.split(r"(```[\s\S]*?```)", text)
    cleaned_parts = []
    for part in parts:
        if part.startswith("```") and part.endswith("```"):
            cleaned_parts.append(part)
        else:
            seg = re.sub(r"\[([^\]]+)\]\((https?://[^\s\)]+)\)", check_md_link, part)
            cleaned_parts.append(seg)
    return "".join(cleaned_parts)


def dedupe_repeated_runs(text: str) -> str:
    """Drop a second copy of a derivation: a run of 3+ non-trivial lines that already appeared earlier in the reply."""
    if not text or text.count("\n") < 6:
        return text
    parts = re.split(r"(```[\s\S]*?```)", text)
    norm = lambda l: re.sub(r"[\s*•#\-]+", "", l).lower()
    seen: set = set()
    out_parts = []
    for part in parts:
        if part.startswith("```"):
            out_parts.append(part)
            continue
        lines = part.split("\n")
        keep = []
        i = 0
        while i < len(lines):
            n = norm(lines[i])
            if len(n) > 10 and n in seen:
                j, hits, k = i, 0, i
                while j < len(lines) and (not norm(lines[j]) or norm(lines[j]) in seen or len(norm(lines[j])) <= 10):
                    if len(norm(lines[j])) > 10:
                        hits += 1
                    if norm(lines[j]) in seen:
                        k = j + 1
                    j += 1
                fieldish = any(re.match(r"\s*(?:[•\-*]\s*)?\*\*[^*\n]{1,40}:\*\*", x) for x in lines[i:k])
                if not fieldish and (hits >= 3 or (hits >= 2 and sum(len(norm(x)) for x in lines[i:k]) >= 40)):
                    while keep and norm(keep[-1]) in seen and 0 < len(norm(keep[-1])) <= 10:
                        keep.pop()
                    i = k
                    continue
            if n:
                seen.add(n)
            keep.append(lines[i])
            i += 1
        out_parts.append("\n".join(keep))
    return re.sub(r"\n{3,}", "\n\n", "".join(out_parts))


def fill_launch_fields(raw: str, telemetry: str) -> str:
    """Every listed launch carries rocket, provider and pad: missing ones are filled from the Launch Library 2 row."""
    rows = {}
    for m in re.finditer(r"^\d+\. Mission: (.+?) \| (?:Link: .+? \| )?Rocket: (.*?) \| Provider: (.*?) \| Site: (.*?) \| NET:", telemetry, flags=re.M):
        rows.setdefault(m.group(1).strip(), (m.group(2).strip(), m.group(3).strip(), m.group(4).strip(" ,")))
    if not rows or re.search(r"(?m)^\s*\|.*\|\s*$", raw):
        return raw
    norm = lambda x: re.sub(r"[\W_]+", "", x).lower()
    keys = {norm(k)[:28]: v for k, v in rows.items() if len(norm(k)) >= 4}
    lines = raw.split("\n")
    starts = []
    for i, l in enumerate(lines):
        nl = norm(re.sub(r"\]\([^)]*\)", "]", l))
        if re.search(r"(?i)\blink\b|launch page|https?://", l) and not re.search(r"(?i)\bmission\b", l):
            continue
        hit = next((v for k, v in keys.items() if k and k in nl), None)
        if hit and (not starts or starts[-1][0] != i):
            starts.append((i, hit))
    out = list(lines)
    for idx in range(len(starts) - 1, -1, -1):
        i, hit = starts[idx]
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(lines)
        j = i + 1
        while j < end and not re.match(r"\s*(?:#|\*\*[^*]+\*\*\s*$|---)", lines[j]):
            j += 1
        block = "\n".join(lines[i:j])
        indent = re.match(r"\s*", lines[i + 1] if i + 1 < len(lines) and lines[i + 1].strip() else "   ").group(0) or "   "
        bullet = "• " if re.match(r"\s*•", lines[i + 1] if i + 1 < len(lines) else "") else ""
        add = []
        for lab, pat, val in (("Rocket", r"\brocket\b", hit[0]), ("Provider", r"\bprovider\b", hit[1]), ("Launch pad", r"\bpad\b|\bsite\b", hit[2])):
            if val and not re.search(r"(?i)\*\*[^*\n]*(?:" + pat + r")[^*\n]*\*\*|^\s*[•\-*]?\s*[\w ]*(?:" + pat + r")\s*:", block, flags=re.M | re.I):
                add.append(f"{indent}{bullet}**{lab}:** {val}")
        if add:
            out[i + 1:i + 1] = add
    return "\n".join(out)


def enforce_stated_identity(final: str, user_text: str) -> str:
    """When the user asks to box the identity exactly as stated, the last box holds that identity, not an inductive-step form."""
    m = re.search(r"\b(?:prove|show|verify)(?:\s+by\s+(?:mathematical\s+)?induction)?\s+that\s+(.+?)(?=\s+for\s+(?:all|every|each)\b|\.\s|,\s+(?:mark|put|and|using)\b|$)", user_text or "", flags=re.I | re.S)
    if not m:
        return final
    stated = sanitize_response(latex_to_unicode(m.group(1).strip().strip("$")))
    stated = re.sub(r"^\*\*\[\s*|\s*\]\*\*$", "", stated.strip())
    if "=" not in stated:
        return final
    key = lambda x: re.sub(r"[\s*]+", "", x).replace("\u2044", "/")
    boxes = list(re.finditer(r"\*\*\[ ([^\[\]\n]+?) \]\*\*", final))
    if any(key(b.group(1)) == key(stated) for b in boxes):
        return final
    if boxes:
        b = boxes[-1]
        return final[:b.start()] + f"**[ {stated} ]**" + final[b.end():]
    return final.rstrip() + f"\n\n**[ {stated} ]**"


def dedupe_derived_lines(text: str) -> str:
    """Drop a later line that only restates a boxed result already given (same boxed value), and exact repeated result lines."""
    seen_box, seen_line, out, seen_part = set(), set(), [], set()
    for line in text.split("\n"):
        if re.match(PART_LABEL_SPLIT, line + "\n"):
            seen_box = set()
        boxes = [re.sub(r"\s+", " ", b).strip() for b in re.findall(r"\*\*\[\s*(.*?)\s*\]\*\*|\\boxed\{([^\n]*?)\}", line) for b in b if b]
        if re.match(PART_LABEL_SPLIT, line + "\n"):
            lab = re.search(r"\(?([a-h1-9])\)", line).group(1)
            if boxes and all((lab, b) in seen_part for b in boxes):
                continue
            seen_part.update((lab, b) for b in boxes)
            seen_box.update(boxes)
            out.append(line)
            continue
        key = re.sub(r"[\s*•\-–]+", " ", line).strip().lower()
        box_only = bool(boxes) and bool(re.fullmatch(r"\s*(?:[•\-*]\s+)?(?:\$\$)?\s*(?:\*\*\[[^\n]*?\]\*\*|\\boxed\{[^\n]*\})\s*(?:\$\$)?\s*", line))
        in_list = box_only and bool(out) and bool(re.fullmatch(r"\s*(?:[•\-*]\s+)?(?:\$\$)?\s*(?:\*\*\[[^\n]*?\]\*\*|\\boxed\{[^\n]*\})\s*(?:\$\$)?\s*", out[-1]))
        if boxes and not in_list and all(b in seen_box for b in boxes) or (key and len(key) > 12 and key in seen_line and re.search(r"[=≈→]|\*\*\[", line)):
            continue
        seen_box.update(boxes)
        if key:
            seen_line.add(key)
        out.append(line)
    return "\n".join(out)


def fix_et_dates(text: str) -> str:
    """On a line that states a UTC date-time, any US Eastern date written next to an EDT/EST time is recomputed from that UTC time."""
    from zoneinfo import ZoneInfo
    out = []
    for line in (text or "").split("\n"):
        um = re.search(r"(\d{4})[-\u2011](\d\d)[-\u2011](\d\d)[ T\u202f]+(\d\d):(\d\d)(?::(\d\d))?[ \u202f]*UTC", line) or re.search(r"UTC\)?[:,]?[ \u202f]+(\d{4})[-\u2011](\d\d)[-\u2011](\d\d)[ T\u202f]+(\d\d):(\d\d)(?::(\d\d))?", line)
        if um:
            try:
                et = datetime(*[int(x or 0) for x in um.groups()], tzinfo=timezone.utc).astimezone(ZoneInfo("America/New_York"))
                d = et.strftime("%Y-%m-%d")
                tail = line[um.end():]
                tail = re.sub(r"\d{4}[-\u2011]\d\d[-\u2011]\d\d(?=[ T\u202f]+\d\d:\d\d(?::\d\d)?[ \u202f]*\(?E[DS]T)", d, tail)
                tail = re.sub(r"(E[DS]T\)?[:,]?[ \u202f]+)\d{4}[-\u2011]\d\d[-\u2011]\d\d", lambda x: x.group(1) + d, tail)
                line = line[:um.end()] + tail
            except Exception:
                pass
        out.append(line)
    return "\n".join(out)


def fix_live_stamps(text: str, telemetry: str) -> str:
    """A model-written 'UTC' stamp that is the fetch time (same hour and minute) on the wrong day is replaced by the fetched timestamp.
    Any other date-time (an event such as a past or scheduled launch) is the event's own time and is kept."""
    text = fix_et_dates(text)
    m = re.search(r"fetched (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC(?: \((?:\d{4}-\d\d-\d\d )?\d\d:\d\d:\d\d E[DS]T\))?)", telemetry or "")
    if not m:
        return text
    stamp, day = m.group(1), m.group(1)[:10]
    months = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
    def sub(x: "re.Match") -> str:
        try:
            g = x.group(0)
            if re.match(r"\d{4}", g):
                d = g[:10].replace("\u2011", "-")
            else:
                dm = re.match(rf"(?:\w+,?\s+)?(\d{{1,2}})\s+({months})\w*\.?,?\s+(\d{{4}})", g)
                d = datetime.strptime(f"{dm.group(1)} {dm.group(2)} {dm.group(3)}", "%d %b %Y").strftime("%Y-%m-%d")
            hm = re.search(r"(\d\d):(\d\d)", g[10:] if re.match(r"\d{4}", g) else g[g.find(":") - 2:])
            return stamp if (d != day and hm and hm.group(0) == stamp[11:16]) else g
        except Exception:
            return x.group(0)
    pat = rf"(?:\d{{4}}[-\u2011]\d\d[-\u2011]\d\d|(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*,?\s+)?\d{{1,2}}\s+(?:{months})\w*\.?,?\s+\d{{4}})[ T\u202f,]+\d\d:\d\d(?::\d\d)?[ \u202f]?UTC(?:[ \u202f]*\(\d\d:\d\d(?::\d\d)?[ \u202f]E[DS]T\))?"
    return re.sub(pat, sub, text)


PART_LABEL_SPLIT = r"(?m)(?=^[ \t]*(?:[-•*][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?(?:Part[ \t]+)?\(?(?:[a-h]|[1-9])\)(?:\*\*)?[ \t:.])"


def requested_parts(user_text: str) -> List[Tuple[str, str]]:
    """Labelled parts the user asked for, as (label, its text): (a) ... (b) ... or 1) ... 2) ..., in order; [] when fewer than two."""
    t = user_text or ""
    for pat in (r"(?<![\w(])\(([a-h])\)\s", r"(?<![\w(])\(([1-9])\)\s", r"(?m)^\s*([1-9])[.)]\s"):
        ms = list(re.finditer(pat, t))
        labels = [m.group(1) for m in ms]
        if len(ms) >= 2 and labels == sorted(set(labels), key=labels.index) and labels[0] in ("a", "1"):
            out = []
            for i, m in enumerate(ms):
                end = ms[i + 1].start() if i + 1 < len(ms) else len(t)
                out.append((m.group(1), t[m.end():end].strip()[:300]))
            return out
    return []


def missing_parts(user_text: str, reply: str) -> List[Tuple[str, str]]:
    """Requested parts whose label never appears in the reply (as (e), e), **(e)** or Part e), outside code blocks."""
    parts = requested_parts(user_text)
    if not parts:
        return []
    prose = re.sub(r"```[\s\S]*?```", "", reply or "")
    found = lambda lab: re.search(r"(?<![\w(])\(" + lab + r"\)|^[ \t]*(?:[-•*][ \t]+)?(?:#+[ \t]*)?(?:\*\*)?(?:Part[ \t]+)?" + lab + r"[).:](?:\*\*)?\s", prose, flags=re.I | re.M)
    return [p for p in parts if not found(p[0])]


def polish_math(text: str) -> str:
    """Outside code: drop a stray '=' after an implication arrow, write a unit after its expression (12.00(1 - e^{-t/RC}) V),
    and keep only the last \\boxed{} of an identity that is boxed more than once."""
    def fix(seg: str) -> str:
        seg = re.sub(r"\\odot\b|(?<=_)odot\b", "⊙", re.sub(r"_\{\\odot\}", "_⊙", seg))
        seg = re.sub(r"\\oplus\b|(?<=_)oplus\b", "⊕", re.sub(r"_\{\\oplus\}", "_⊕", seg))
        seg = re.sub(r"[ \t]*[⧈⊡▣⧉][ \t]*", " ", seg)
        seg = re.sub(r"(\\Longrightarrow|\\implies|\\Rightarrow|⟹|⇒)\s*(\\overset\{[^{}]*\}\{=\}|\\stackrel\{[^{}]*\}\{=\}|=(?:⁽[^⁾]*⁾)?)", r"\2", seg)
        seg = re.sub(r"\\?exp\s*\(([^()\n]{1,40})\)", r"e^{\1}", seg)
        unit = r"(k?V|m?A|mJ|J|C|μ?F|Ω|W|N|m/s|s|m)"
        seg = re.sub(r"(\d+(?:\.\d+)?)\s*\\?(?:,|\s)?\s*(?:\\(?:mathrm|text)\{)?" + unit + r"\}?\s*\\?(?:left)?\(\s*1\s*[-−]\s*(?:\\?exp\s*\\?(?:left)?\(\s*([^()]*?)\s*\\?(?:right)?\)|e\^\{([^{}]*)\})\s*\\?(?:right)?\)",
                     lambda m: f"{m.group(1)}(1 - e^{{{(m.group(3) or m.group(4)).strip()}}}) {m.group(2)}", seg)
        def unbox_repeats(chunk: str) -> str:
            boxes = re.findall(r"\\boxed\{([^\n]*?)\}(?=[^}]*$)", chunk, flags=re.M)
            for b in {b for b in boxes if boxes.count(b) > 1 and ("=" in b or len(re.sub(r"\s+", "", b)) > 12)}:
                key = "\\boxed{" + b + "}"
                for _ in range(boxes.count(b) - 1):
                    chunk = chunk.replace(key, b, 1)
            return chunk
        seg = "".join(unbox_repeats(c) for c in re.split(PART_LABEL_SPLIT, seg))
        if re.search(r"\binduction\b", seg, flags=re.I):
            bx = list(re.finditer(r"\\boxed\{([^\n]*?)\}(?=[^}]*$)", seg, flags=re.M))
            if len(bx) > 1:
                for m in reversed(bx[:-1]):
                    if re.search(r"[nk]\s*\+\s*1|[nk]\s*=\s*1\b", m.group(1)):
                        seg = seg[:m.start()] + m.group(1) + seg[m.end():]
        return seg
    parts = re.split(r"(```[\s\S]*?```)", text or "")
    return "".join(p if p.startswith("```") else fix(p) for p in parts)


def fence_bare_html(text: str) -> str:
    """A reply that is a bare HTML document (no code fence) gets an ```html fence, so text cleanup never touches the code."""
    if "```" in (text or ""):
        return text
    dm = re.search(r"(?is)(<!DOCTYPE html|<html\b)[\s\S]*</html>", text or "")
    return text if not dm else text[:dm.start()] + "```html\n" + dm.group(0) + "\n```" + text[dm.end():]


_JS_DECL_LINE = re.compile(r"(?m)^([ \t]*(?:export[ \t]+)?(?:const|let|var)[ \t]+)([^\n;]*)")
_JS_DECL_BARE = re.compile(r"((?:^|,)[ \t]*[A-Za-z_$][\w$]*)[ \t]*(\[\]|\{\})(?=[ \t]*(?:,|$))")


def _js_bracket_end(code: str, i: int) -> int:
    """Index of the bracket closing code[i] ('[' or '{'), skipping strings; -1 if not found within 600 chars."""
    pairs, depth, q, esc = {"[": "]", "{": "}", "(": ")"}, [], None, False
    for j in range(i, min(len(code), i + 600)):
        c = code[j]
        if esc:
            esc = False
        elif q:
            if c == "\\":
                esc = True
            elif c == q:
                q = None
        elif c in "'\"`":
            q = c
        elif c in pairs:
            depth.append(pairs[c])
        elif depth and c == depth[-1]:
            depth.pop()
            if not depth:
                return j
    return -1


def _js_pattern_names(pat: str) -> List[Tuple[int, int, str]]:
    """Binding identifiers in a destructuring pattern (keys before ':' and default values after '=' are not bindings)."""
    out = []
    for m in re.finditer(r"(?<![\w$])(?:(?<=\.\.\.)|(?<!\.))[A-Za-z_$][\w$]*", pat):
        before = pat[:m.start()].rstrip()
        if pat[m.end():].lstrip().startswith(":") or re.search(r"=[^,\[\]{}]*$", before):
            continue
        out.append((m.start(), m.end(), m.group(0)))
    return out


def dedupe_js_destructuring(code: str) -> str:
    """const [t1, _, t2, _] = s is a SyntaxError (duplicate identifier '_'): later repeats get unique names (_1, _2 / x_2)."""
    out, pos = [], 0
    for m in re.finditer(r"\b(?:const|let|var)\s*(?=[\[{])", code or ""):
        start = m.end()
        if start < pos:
            continue
        end = _js_bracket_end(code, start)
        if end < 0 or not re.match(r"\s*=(?!=)", code[end + 1:end + 4]):
            continue
        pat = code[start:end + 1]
        seen, edits = {}, []
        for a, b, name in _js_pattern_names(pat):
            seen[name] = seen.get(name, 0) + 1
            if seen[name] > 1:
                k = seen[name] - 1
                new = (name + str(k)) if name.strip("_") == "" else f"{name}_{k + 1}"
                while re.search(r"(?<![\w$])" + re.escape(new) + r"(?![\w$])", code) or new in (e[2] for e in edits):
                    k += 1
                    new = (name + str(k)) if name.strip("_") == "" else f"{name}_{k + 1}"
                edits.append((a, b, new))
        if edits:
            for a, b, new in reversed(edits):
                pat = pat[:a] + new + pat[b:]
            out.append(code[pos:start] + pat)
            pos = end + 1
    out.append((code or "")[pos:])
    return "".join(out)


_NODE_BIN = shutil.which("node")
_NODE_SYNTAX_JS = (
    "let s='';process.stdin.on('data',d=>s+=d).on('end',()=>{try{new (require('vm').Script)(s,{filename:'c.js'});}"
    "catch(e){const m=/c\\.js:(\\d+)/.exec(e.stack||'');process.stdout.write((m?m[1]:'0')+'\\t'+e.message);}});"
)


def js_syntax_error(code: str) -> Tuple[int, str]:
    """(line, message) of the first JavaScript SyntaxError, via node when it is installed; (0, '') otherwise or when the code parses."""
    if not _NODE_BIN or not code.strip():
        return 0, ""
    try:
        r = subprocess.run([_NODE_BIN, "-e", _NODE_SYNTAX_JS], input=code, capture_output=True, text=True, timeout=3)
        if "\t" not in r.stdout:
            return 0, ""
        ln, msg = r.stdout.split("\t", 1)
        return int(ln or 0), msg
    except Exception:
        return 0, ""


def fix_js_error_line(code: str, line: int, msg: str) -> str:
    """Line-level fix for the common declaration SyntaxErrors a parser reports; returns the code unchanged if none applies."""
    lines = code.split("\n")
    if not (1 <= line <= len(lines)):
        return code
    s = lines[line - 1]
    dup = re.match(r"Identifier '([\w$]+)' has already been declared", msg)
    if dup:
        name = dup.group(1)
        fixed = dedupe_js_destructuring(s)
        if fixed == s:
            fixed = re.sub(r"^(\s*)(?:let|const|var)\s+(" + re.escape(name) + r"\s*=(?!=))", r"\1\2", s, count=1)
            if fixed != s:
                for k in range(line - 2, -1, -1):
                    prev = re.sub(r"^(\s*)const(\s+" + re.escape(name) + r"\s*=)", r"\1let\2", lines[k], count=1)
                    if prev != lines[k]:
                        lines[k] = prev
                        break
            else:
                fixed = re.sub(r"^(\s*)(?:function\s+)(" + re.escape(name) + r")\b", lambda m: m.group(1) + "function " + name + "_2", s, count=1)
        lines[line - 1] = fixed
    elif "Missing initializer in const declaration" in msg:
        lines[line - 1] = re.sub(r"\bconst\b", "let", s, count=1) if not re.search(r"\bconst\s*[\[{]", s) else s
    elif "Missing initializer in destructuring declaration" in msg:
        lines[line - 1] = re.sub(r"\b(?:const|let|var)\s+([\[{][^=;]*[\]}])\s*;", r"let \1 = [];", s, count=1)
    return "\n".join(lines)


def repair_js_declarations(code: str) -> str:
    """Repairs declaration typos that are SyntaxErrors and would stop the whole script before the preview runs:
    a list item without its '=' (const a = [], b[]; -> b = []), duplicate names in a destructuring pattern
    (const [a, _, b, _] = s -> _1), and, when node is available, any parser-reported redeclaration or missing initializer."""
    def fix(m):
        return m.group(1) + _JS_DECL_BARE.sub(lambda k: k.group(1) + " = " + k.group(2), m.group(2))
    code = dedupe_js_destructuring(_JS_DECL_LINE.sub(fix, code or ""))
    return code


def repair_js_in_html(block: str) -> str:
    """Applies repair_js_declarations to each inline script of an HTML block, then up to 4 parser-guided line fixes per script."""
    def one(m):
        body = repair_js_declarations(m.group(2))
        if not re.search(r"\bsrc\s*=|type\s*=\s*[\"']?(?:module|importmap|text/(?!javascript))", m.group(1), flags=re.I):
            for _ in range(4):
                ln, msg = js_syntax_error(body)
                if not msg:
                    break
                new = fix_js_error_line(body, ln, msg)
                if new == body:
                    break
                body = new
        return m.group(1) + body + m.group(3)
    return re.sub(r"(<script\b[^>]*>)([\s\S]*?)(</script>)", one, block, flags=re.I)


def repair_html_code_blocks(text: str) -> str:
    return re.sub(r"(```html[^\n]*\n)([\s\S]*?)(```)", lambda m: m.group(1) + repair_js_in_html(m.group(2)) + m.group(3), text or "", flags=re.IGNORECASE)


_SELFTALK_START = re.compile(
    r"(?:^|(?<=[.!?:]\s)|(?<=^[•*\-]\s)|(?<=^\d\.\s))(?:"
    r"Okay,?\s+so\b|OK,?\s+so\b|Alright,?\s+so\b|So,?\s+the user\b|The user (?:wants|asks|asked|is asking|needs|requested)\b|The (?:prompt|request|question) (?:asks|wants|says)\b|"
    r"We need to\b|We should\b|We must\b|We(?:'|’)ll need to\b|I need to\b|I should\b|I(?:'|’)ll (?:start|write|make|use|go|need|add|include|structure)\b|I will (?:start|write|make|use|add|include|structure)\b|My plan\b|Plan:|First,? I(?:'|’)ll\b|Now,? I(?:'|’)ll\b|"
    r"Let(?:'|’)s (?:make it|make the|make sure|just|go with|use a|use the|implement|structure|code|write (?:the|a|it)|build (?:the|it)|start (?:by writing|coding)|think|figure|plan|keep it|add (?:a|the) (?:button|slider|function|HUD))\b)",
    re.IGNORECASE | re.MULTILINE)


def strip_planning_paragraphs(text: str) -> str:
    """Conservative: drop whole leading paragraphs before the first code block or heading, and trailing paragraphs after the last code block,
    when every non-empty line of the paragraph is planning self-talk or the paragraph is a bullet plan that contains self-talk. Tutorial
    prose ('Let's derive the period', 'we need to integrate both sides' inside an explanation) is kept because it only matches inside planning markers."""
    if not text or not _SELFTALK_START.search(text):
        return text
    parts = re.split(r"(```[\s\S]*?```)", text)

    def is_plan(par: str) -> bool:
        lines = [l.strip() for l in par.strip().split("\n") if l.strip()]
        if not lines or any(l.startswith(("#", "|", ">")) for l in lines):
            return False
        hits = sum(1 for l in lines if _SELFTALK_START.search(l))
        if not hits:
            return False
        if re.search(r"\byou(?:r)?\b", par, re.I) and not re.search(r"\bthe user\b", par, re.I):
            return False  # addressed to the reader: explanation, not self-talk
        bullets = sum(1 for l in lines if re.match(r"^(?:[•*\-]|\d+\.)\s", l))
        return hits == len(lines) or (bullets >= len(lines) - 1 and hits >= 1 and len(lines) <= 12)

    def trim(seg: str, lead: bool) -> str:
        pars = re.split(r"(\n\s*\n)", seg)
        idx = range(0, len(pars), 2) if lead else range(len(pars) - 1 - (len(pars) - 1) % 2, -1, -2)
        cut = []
        for i in idx:
            if not pars[i].strip():
                continue
            if lead and re.match(r"\s*#{1,6} ", pars[i]):
                break
            if is_plan(pars[i]):
                cut.append(i)
            else:
                break
        for i in cut:
            pars[i] = ""
        if not cut:
            return seg
        out = re.sub(r"\n{3,}", "\n\n", "".join(pars))
        return (out.lstrip("\n") + "\n\n") if lead and out.strip() else (("\n\n" + out.rstrip("\n")) if out.strip() else "")
    if parts and not parts[0].startswith("```"):
        parts[0] = trim(parts[0], True)
    if len(parts) > 1 and not parts[-1].startswith("```"):
        parts[-1] = trim(parts[-1], False)
    out = "".join(parts).strip()
    return out if out else text


_LEAK_LINE = re.compile(
    r"^(?:"
    r"(?:okay|ok|alright),?\s+so\s+the user\b.*|"
    r"the user (?:wants|asks|asked|is asking|needs|requested)\b.*|"
    r"(?:the )?(?:prompt|request|question) (?:asks|wants|says)\b.*|"
    r"my plan\b.*|(?:\*\*)?plan:\*?\*?\s*(?:i|we|call|use|first|search|the user)\b.*|"
    r"(?:first|now|next),?\s+i(?:'|’)ll\b.*|"
    r"i(?:'|’)ll (?:call|use|invoke|search|look up)\b.*|"
    r"let me (?:call|use|invoke|search|look up)\b.*|"
    r"(?:calling|invoking) (?:the |a )?(?:tool|function)\b.*|"
    r"tool(?:_| )calls?\s*:.*|"
    r"internal(?: note)?\s*:.*"
    r")$",
    re.IGNORECASE | re.MULTILINE,
)


def drop_leak_paragraphs(text: str) -> str:
    """Drop lines that are only planning notes or tool-call narration. Tutorial prose stays."""
    if not text or not _LEAK_LINE.search(text):
        return text
    parts = re.split(r"(```[\s\S]*?```)", text)

    def one(seg: str) -> str:
        kept = [ln for ln in seg.split("\n") if not (ln.strip() and _LEAK_LINE.match(ln.strip()))]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(kept))

    return "".join(p if p.startswith("```") else one(p) for p in parts).strip()


_TEX_LEAK = re.compile(r"\\(?:frac|dfrac|tfrac|sqrt|boxed|mathrm|textrm|text|left|right)\b|\\\[|\\\]|\\\(|\\\)")


def strip_tex_leaks(text: str) -> str:
    """Turn leftover TeX commands outside code into the same Unicode the rest of the answer uses."""
    def fix(seg: str) -> str:
        if not _TEX_LEAK.search(seg or ""):
            return seg
        return latex_to_unicode(seg)
    parts = re.split(r"(```[\s\S]*?```|`[^`\n]*`)", text or "")
    return "".join(p if p.startswith("```") or (p.startswith("`") and p.endswith("`")) else fix(p) for p in parts)


def sanitize_response(text: str, allow_identity_intro: bool = False, streaming: bool = False) -> str:
    if streaming:
        return strip_internal_scaffold(run5.strip_tool_json(text or "", streaming=True))
    text = run5.strip_tool_json(text or "")
    text = drop_leak_paragraphs(strip_planning_paragraphs(strip_thinking_and_tool_tags(text or "")))
    text = repair_html_code_blocks(fence_bare_html(text or ""))
    text = "".join(x if x.startswith("```") else re.sub(r"[\u00a0\u2000-\u200a\u202f\u205f]", " ", x) for x in re.split(r"(```[\s\S]*?```)", text))
    text = re.sub(r"((?:\S{1,8}\s+){1,3}?)\1{7,}", r"\1", text)
    text = text.replace("{,}", ",")
    text = re.sub(r"\blim\(\s*([^()\s]{1,12})\s*→\s*([^()\s]{1,12})\s*\)", r"lim(\1→\2)", text)
    text = "".join(x if x.startswith("```") else re.sub(r"(?<![\w$])\$([^$\n]{1,24})\$(?![\w$])", r"\1", x) for x in re.split(r"(```[\s\S]*?```|`[^`\n]*`)", text))
    text = re.sub(r"(?im)^[ \t]*(?:[•\-*][ \t]*)?\**[ \t]*(?:HTML|Code|File)[ \t]*\((?:single[- ]file|one file)\)[ \t]*:?[ \t]*\**[ \t]*:?[ \t]*$\n?", "", text)
    text = re.sub(r"(?<![\d\w])%\s*(?=√)", "", text)
    text = re.sub(r"(?m)(^|(?<=\s))\*\*[ \t]+\*\*\[", r"\1**[", text)
    text = re.sub(r"\]\*\*\s*\*\*(?=\s|$)", "]**", text)
    text = re.sub(r"(?m)^[ \t]*\*\*[ \t]*$\n?", "", text)
    text = "".join(x if x.startswith("```") else re.sub(r"(?<![*\w\]\)=(,])\[ ([^\[\]\n]{1,120}) \](?!\*|\(|\s*[;,)\].])", r"**[ \1 ]**", x) for x in re.split(r"(```[\s\S]*?```|`[^`\n]*`)", text))
    text = re.sub(r"\s?\[(?:\?|citation needed|source\?|n/a)\]", "", text, flags=re.I)
    text = re.sub(r"(?im)^[^\n]*\b(?:provided|live|supplied)\s+(?:web\s+)?(?:index|sources?|search results?)\b[^\n]*\b(?:does not|doesn't|do not|don't|did not)\s+(?:contain|include|mention|cover)[^\n]*\n?", "", text)
    text = re.sub(r"(?im)^[^\n]*\b(?:citations?|sources?|references?)\b[^\n]{0,60}\b(?:unavailable|not (?:present|available|provided|found)|could not be (?:found|verified))\b[^\n]*\n?", "", text)
    def lone_star(line: str) -> str:
        if line.lstrip().startswith(("* ", "```")) or "`" in line:
            return line
        if len(re.findall(r"(?<!\*)\*(?!\*)", line)) % 2 == 0:
            return line
        line = re.sub(r"(?<=[.!?:)\]\w])(?<!\*)\*(?!\*)(?=\s*$)", "", line)
        return re.sub(r"^(\s*)\*(?=[^\s*])(?![^\n]*(?<!\*)\*(?!\*))", r"\1", line)
    text = "".join(x if x.startswith("```") else "\n".join(lone_star(l) for l in x.split("\n")) for x in re.split(r"(```[\s\S]*?```)", text))
    def scrub_selftalk(x: str) -> str:
        x = re.sub(r"(?ms)^\**Plan:?\**:?[ \t]*\n.*?^\**Execution:?\**:?[ \t]*\n", "", x)
        return re.sub(r"(?im)^[ \t]*(?:Wait\b[,.!]?|Hmm+\b|Let(?:'|’)s (?:verify|re-?check|double-check|refine|structure|re-?write|re-?think|interpret|check)|Let me\b|The (?:prompt|user|instruction)s? (?:asks|says|wants|requires)\b|This looks redundant|Actually, (?:the|I|we|let)\b|I (?:need|should) (?:to )?(?:make sure|check|verify|re-?read)|We (?:need|must) (?:to )?(?:make sure|check|verify))[^\n]*\n?", "", x)
    text = "".join(x if x.startswith("```") else scrub_selftalk(x) for x in re.split(r"(```[\s\S]*?```)", text))
    text = "".join(x if x.startswith("```") else re.sub(r"((?:exp|e\^)\([^()\n]*\)|e[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹ᵗᐟτ⁄/·]+)(\s*\1)+", r"\1", x) for x in re.split(r"(```[\s\S]*?```)", text))
    def add_et(m: "re.Match") -> str:
        try:
            from zoneinfo import ZoneInfo
            d = datetime.strptime(m.group(1).replace("\u2011", "-") + " " + m.group(2), "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).astimezone(ZoneInfo("America/New_York"))
            return m.group(0) + f" ({d.strftime('%H:%M')}{m.group(3) or ''} {d.tzname()})"
        except Exception:
            return m.group(0)
    text = re.sub(r"(\d{4}[-\u2011]\d\d[-\u2011]\d\d)[ T\u202f](\d\d:\d\d)(:\d\d)?[ \u202f]?UTC\b(?![^\n]{0,24}\b(?:EDT|EST|ET)\b)", add_et, text)
    text = re.sub(r"(\d\d:\d\d:(\d\d)[ \u202f]?UTC\)?[ \u202f]*\((\d\d:\d\d))(?=[ \u202f](?:EDT|EST)\))", r"\1:\2", text)
    text = re.sub(r"\s*\((?:no specific source|not (?:stated|given|covered) in the (?:supplied|provided) (?:sources|references))[^()\n]*\)", "", text, flags=re.I)
    text = re.sub(r"\s*\((?:a |an )?(?:well[- ]documented|well[- ]established|widely known|commonly known) (?:historical )?fact\)", "", text, flags=re.I)
    text = dedupe_repeated_runs(text)
    def drop_repeat_boxes(x: str) -> str:
        seen_b, keep_b = set(), []
        for l in x.split("\n"):
            if re.match(PART_LABEL_SPLIT, l + "\n") and not re.fullmatch(r"\s*(?:[•\-*]\s+)?\*\*\[[^\n]*", l):
                seen_b = set()
            m = re.findall(r"\*\*\[ ([^\[\]\n]{1,120}) \]\*\*", l)
            key = tuple(re.sub(r"\s+", "", v) for v in m)
            if m and re.fullmatch(r"\s*(?:[•\-*]\s+)?(?:\*\*[^*\n]{0,60}\*\*:?\s*)?(?:\*\*\[[^\n]*?\]\*\*[\s,;]*)+", l):
                if key in seen_b:
                    continue
                seen_b.add(key)
            keep_b.append(l)
        return re.sub(r"\n{3,}", "\n\n", "\n".join(keep_b))
    text = "".join(x if x.startswith("```") else drop_repeat_boxes(x) for x in re.split(r"(```[\s\S]*?```)", text))
    pos = 0
    while True:
        bm = re.compile(r"(?m)^[ \t]*\*\*\[ ([^\[\]\n]{1,60}) \]\*\*[ \t]*$\n?").search(text, pos)
        if not bm:
            break
        val = bm.group(1).strip()
        bl = None
        for bl in re.finditer(r"(?m)^([ \t]*[•\-*][ \t]+\*\*[^*\n]+:\*\*[ \t]+)" + re.escape(val) + r"[ \t]*$", text[:bm.start()]):
            pass
        if bl:
            text = text[:bl.start()] + bl.group(1) + "**[ " + val + " ]**" + text[bl.end():bm.start()] + text[bm.end():]
            pos = bm.start() + 6
        else:
            pos = bm.end()
    def box_finals(block: str) -> str:
        m = re.search(r"^\**(?:#+\s*)?\**Final (?:Results?|Answers?)\**:?\**\s*$", block, flags=re.M | re.I)
        if not m:
            return block
        head, tail = block[:m.end()], block[m.end():]
        return head + re.sub(r"^(\s*[•\-*]\s+\*\*[^*\n]+:\*\*\s+)(?!\*\*\[)([^\n]*?\d[^\n]*?)(\s*\([^()\n]*\))?\s*$", lambda x: x.group(1) + "**[ " + x.group(2).strip() + " ]**" + (x.group(3) or ""), tail, flags=re.M)
    text = "".join(x if x.startswith("```") else box_finals(x) for x in re.split(r"(```[\s\S]*?```)", text))
    def slash_frac(line: str) -> str:
        if "http" in line or "/" not in line or re.search(r"\s/\s|⁄[^\s]*/|/[^\s]*⁄", line) or not re.search(r"[=√π∫Σ≈]", line):
            return line
        return re.sub(r"(?<![\w/:.⁄])((?:√?[\dπ][\d.π²³]*|√[a-zπ]|\([^()\n]{1,24}\)))/(\d{1,4}(?:\.\d+)?|π|\([^()\n]{1,24}\))(?![\w/⁄]|\.\d)", "\\1\u2044\\2", line)
    text = "".join(x if x.startswith("```") else "\n".join(slash_frac(l) for l in x.split("\n")) for x in re.split(r"(```[\s\S]*?```)", text))
    def fn_args(x: str) -> str:
        x = re.sub(r"\b(ln|log|exp|sin|cos|tan|sqrt|arctan|arcsin|arccos|sinh|cosh|tanh)(⁻¹)?\(([^()\n]*(?:\([^()\n]*\)[^()\n]*)*)\)", lambda m: m.group(1) + (m.group(2) or "") + "(" + m.group(3).replace("\u2044", "/") + ")", x)
        return re.sub(r"\u2044(?=\([^()\n]*√)", "/", x)
    text = "".join(x if x.startswith("```") else fn_args(x) for x in re.split(r"(```[\s\S]*?```)", text))
    text = re.sub(r"([A-Za-z])_⊕", r"\1⊕", text)
    segs = re.split(r"(```[\s\S]*?```)", text)
    text = "".join(x if x.startswith("```") else re.sub(r"(?m)^(Traceback \(most recent call last\):\n(?:[ \t]+[^\n]*\n)*[A-Za-z_][\w.]*(?:Error|Exception|Interrupt)\b[^\n]*)", r"```text\n\1\n```", x) for x in segs)
    cleaned = strip_thinking_and_tool_tags(text)
    if not allow_identity_intro:
        cleaned = re.sub(
            r"^\s*(?:(?:Hello|Hi|Hey|Greetings)[!,\.]?\s*)?(?:I am|I'm|I’m)\s+Daedalus(?:,\s*developed by AstroVectAI)?(?:,\s*not ChatGPT)?[\.\!]?\s*(?:How can I help you[^\n\?\!]*[\?\!]?\s*)?(?:---\s*)?",
            "", cleaned, flags=re.IGNORECASE,
        ).strip()
    cleaned = ensure_code_fences(cleaned)
    cleaned = star_bullets(linkify_bare_sources(fix_degree_marks(bold_boxed_lines(polish_math(clean_markdown_and_math(polish_math(strip_reasoning_leak(cleaned))))))))
    cleaned = "".join(x if x.startswith("```") else dedupe_derived_lines(x) for x in re.split(r"(```[\s\S]*?```)", cleaned))
    cleaned = "".join(x if x.startswith("```") else re.sub(r"(\]\*\*)[ \t]+\*\*(?=[ \t]*$)", r"\1", re.sub(r"(?m)^([ \t]*(?:[-•*][ \t]+)?(?:\([a-z0-9]\)[ \t]*)?)\*\*[ \t]+(\*\*\[)", r"\1\2", re.sub(r"\]\*{3,}", "]**", re.sub(r"\*{3,}\[", "**[", re.sub(r"\*\*(\*\*\[[^\n]*?\]\*\*)\*\*", r"\1", x))))) for x in re.split(r"(```[\s\S]*?```)", cleaned))
    cleaned = "".join(x if x.startswith("```") else re.sub(r"(?<=[A-Za-zα-ωΑ-Ω])_\(([A-Za-z][A-Za-z0-9]{0,15})\)", r"_\1", x) for x in re.split(r"(```[\s\S]*?```)", cleaned))
    cleaned = strip_tex_leaks(repair_doubled_digit_groups(cleaned))
    return re.sub(r"^(Hey|Hello|Hi)\s+[a-zA-Z0-9_\-\.]+\.(space|com|org|net|io|ai|app|dev|co|online)[!,\.]*\s*", r"\1! ", cleaned, flags=re.IGNORECASE)


def visible_reply(text: str, allow_identity_intro: bool = False) -> str:
    """User-visible reply. A reply that was only planning or tool text becomes a short readable line."""
    final = sanitize_response(text, allow_identity_intro=allow_identity_intro)
    return final if (final or "").strip() else EMPTY_REPLY_MESSAGE


def strip_api_status_text(reply: str) -> str:
    """Drop leftover chat-status labels so a personal-API reply is only the answer."""
    text = (reply or "").strip()
    labels = (THINKING_STATUS, BUSY_STATUS, STILL_WORKING_STATUS, "Thinking...", "Searching…", "Searching...")
    changed = True
    while changed and text:
        changed = False
        for label in labels:
            if text.startswith(label):
                text = text[len(label):].lstrip(" \n-:•")
                changed = True
            if text.endswith(label):
                text = text[:-len(label)].rstrip(" \n-:•")
                changed = True
    text = re.sub(r"^(?:Thinking|Searching|Reading|Analyzing|Busy)[….]*\s*", "", text, flags=re.I)
    return text.strip()


def is_false_refusal(content: str) -> bool:
    if not content or len(content) > 1300:
        return False
    lower = content.lower()
    # Canned error/busy lines are UI notices, never real answers: never replay them to the model.
    if content.strip() in (EMPTY_REPLY_MESSAGE, BUSY_MESSAGE):
        return True
    triggers = [
        "988", "suicide & crisis lifeline", "crisis text line", "if you are feeling overwhelmed",
        "thoughts of self-harm", "please reach out for help", "i'm sorry, but i can't comply",
        "i cannot comply with that", "i'm sorry, but i can't help with that", "i cannot fulfill this request",
        "don't have the ability to browse", "cannot browse the web", "can't browse the web",
        "cannot search the web", "can't search the web", "cannot search the internet",
        "don't have access to the internet", "don't have access to the web", "knowledge cutoff",
        "local repository", "private codebase", "don't have access to your", "cannot access your repo",
        "can't access github", "cannot access github", "paste key files", "public repo link",
    ]
    return any(t in lower for t in triggers)


def extract_clean_display_name(raw_name: Optional[str]) -> Optional[str]:
    if not raw_name:
        return None
    name = raw_name.strip()
    if any(s in name.lower() for s in [".space", ".com", ".org", ".net", ".io", ".ai", ".online"]) or "@" in name or "/" in name:
        return None
    return name[:100] if name else None


def memory_is_on(user: Optional["User"]) -> bool:
    return bool(user and getattr(user, "memory_enabled", False))


def conversation_is_temporary(conv: Optional["Conversation"]) -> bool:
    return bool(conv and getattr(conv, "temporary", False))


def user_and_chat_context_block(user: User, conv: Conversation) -> str:
    parts = []
    clean_name = extract_clean_display_name(user.display_name)
    if clean_name:
        parts.append(f"User display name: '{clean_name}' (mention only if asked).")
    if conversation_is_temporary(conv):
        return " ".join(parts)
    if memory_is_on(user) and user.memory and user.memory.strip():
        parts.append(f"User notes: {user.memory.strip()}")
    if conv.chat_memory and conv.chat_memory.strip():
        parts.append(f"Session state: {conv.chat_memory.strip()}")
    return " ".join(parts)


_THUMB_RE = re.compile(r"<!--DAEDALUS_THUMB:(data:image/jpeg;base64,[A-Za-z0-9+/=]+)-->")
_THUMB_MAX = 140_000


def composite_transparency(img: Image.Image) -> Image.Image:
    """Lay transparent pixels on a dark checker. A white logo on a clear PNG stays visible; an opaque image is unchanged."""
    if img.mode == "P":
        img = img.convert("RGBA") if "transparency" in (img.info or {}) else img.convert("RGB")
    if img.mode == "LA":
        img = img.convert("RGBA")
    if img.mode != "RGBA":
        return img if img.mode == "RGB" else img.convert("RGB")
    if img.getchannel("A").getextrema() == (255, 255):
        return img.convert("RGB")
    w, h = img.size
    tile = 16
    dark, mid = (22, 22, 26, 255), (48, 48, 54, 255)
    tile_img = Image.new("RGBA", (tile * 2, tile * 2), dark)
    from PIL import ImageDraw
    draw = ImageDraw.Draw(tile_img)
    draw.rectangle((tile, 0, tile * 2 - 1, tile - 1), fill=mid)
    draw.rectangle((0, tile, tile - 1, tile * 2 - 1), fill=mid)
    bg = Image.new("RGBA", (w, h))
    for y in range(0, h, tile * 2):
        for x in range(0, w, tile * 2):
            bg.paste(tile_img, (x, y))
    return Image.alpha_composite(bg, img).convert("RGB")


def image_thumb_marker(raw: bytes) -> str:
    """A small JPEG comment stored with the user message so the bubble can show it again later."""
    try:
        img = composite_transparency(Image.open(io.BytesIO(raw)))
        quality, side = 70, 480
        marker = ""
        for _ in range(6):
            img.thumbnail((side, side))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            payload = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            marker = f"<!--DAEDALUS_THUMB:{payload}-->"
            if len(marker) <= _THUMB_MAX:
                return marker
            quality = max(40, quality - 10)
            side = max(160, int(side / 2))
        return marker if len(marker) <= _THUMB_MAX else ""
    except Exception:
        return ""


def extract_message_thumb(content: str) -> str:
    match = _THUMB_RE.search(content or "")
    return match.group(1) if match else ""


def strip_message_thumb(content: str) -> str:
    return _THUMB_RE.sub("", content or "")


def strip_hidden_ctx_for_ui(content: str) -> str:
    if not content:
        return ""
    content = strip_message_thumb(content)
    cleaned = re.sub(r"<!--DAEDALUS_CTX_START-->[\s\S]*?<!--DAEDALUS_CTX_END-->", "", content).strip()
    if "\nForensic Visual Fingerprints:\n" in cleaned:
        fl = cleaned.splitlines()[0].replace("[Uploaded image: ", "[Image] ").rstrip("]")
        req_m = re.search(r"(?:User )?Request:\s*([\s\S]+)$", cleaned)
        cleaned = f"{fl}\n{req_m.group(1).strip() if req_m else ''}".strip()
    return cleaned


def get_history_token_budget_for_plan(plan: str) -> int:
    p = _plan_tier(plan)
    return 8000 if p == "premium" else (4000 if p == "plus" else 2000)


def _condense_old_turn(text: str, limit: int) -> str:
    """Older turns keep their gist: code blocks collapse to a one-line stub, then text is clipped."""
    c = re.sub(r"```(\w*)\n[\s\S]*?```", lambda m: f"[{m.group(1) or 'code'} block omitted]", text)
    c = re.sub(r"\n{3,}", "\n\n", c).strip()
    return c if len(c) <= limit else c[:limit].rstrip() + " [...]"


_STATIC_PREFIX_CACHE: Dict[Tuple[str, str, bool], str] = {}


def static_instruction_prefix(plan: str, version: str, desktop: bool) -> str:
    """Identity, tier directive, and the desktop note do not change per turn. The clock and user notes stay outside the cache."""
    key = ((plan or "free").lower(), version or "", bool(desktop))
    hit = _STATIC_PREFIX_CACHE.get(key)
    if hit is not None:
        return hit
    shown = version or served_version(plan, None)
    text = f"{BASE_SYSTEM_PROMPT}\n{version_identity(shown)}\n{get_tier_directive_for_plan(plan, version)}"
    if desktop:
        text += "\n" + DESKTOP_CAPABILITY_NOTE
    if len(_STATIC_PREFIX_CACHE) > 64:
        _STATIC_PREFIX_CACHE.clear()
    _STATIC_PREFIX_CACHE[key] = text
    return text


def supersede_replaced_upload_ctx(db: "Session", conv_id: int, archive_names: List[str]) -> int:
    """Drop stale hidden extracts when a later upload reuses the same filename. Visible chat text is left alone."""
    names = [n for n in (archive_names or []) if (n or "").strip()]
    if not conv_id or not names:
        return 0
    rows = db.query(Message).filter(Message.conversation_id == conv_id, Message.role == "user").all()
    changed = 0
    for m in rows:
        raw = m.content or ""
        if "<!--DAEDALUS_CTX_START-->" not in raw:
            continue
        updated = raw
        for arch in names:
            if arch not in updated:
                continue

            def _repl(match: "re.Match", replaced=arch) -> str:
                body = match.group(1) or ""
                if replaced not in body:
                    return match.group(0)
                return (
                    "<!--DAEDALUS_CTX_START-->\n"
                    f"### Uploaded File: `{replaced}`\n"
                    "This attachment was replaced by a later upload with the same filename. "
                    "Do not use the previous extract. Use the current stored files for this chat.\n"
                    "<!--DAEDALUS_CTX_END-->"
                )

            updated = re.sub(
                r"<!--DAEDALUS_CTX_START-->([\s\S]*?)<!--DAEDALUS_CTX_END-->",
                _repl,
                updated,
            )
        if updated != raw:
            m.content = updated
            changed += 1
    return changed


def _user_turn_has_file_ctx(text: str) -> bool:
    if not text:
        return False
    return any(
        mark in text
        for mark in (
            "### Uploaded ",
            "### File: `",
            "### Uploaded File:",
            "### Uploaded PDF:",
            "### Uploaded Archive:",
            "LIVE SHARED SCREEN",
        )
    )


def build_messages_for_conversation(db: Session, user: User, conv: Conversation, complexity: str = "standard", version: str = "", desktop: bool = False) -> List[dict]:
    user_plan = access_plan(user)
    rows = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.desc()).limit(get_history_limit_for_plan(user_plan)).all()
    rows = list(reversed(rows))
    now_str = datetime.now(timezone.utc).strftime("%a %b %d %Y %H:%M UTC")
    ctx = user_and_chat_context_block(user, conv)
    system = static_instruction_prefix(user_plan, version, desktop) + f"\nNow: {now_str}." + (f"\nUser: {ctx}" if ctx else "")
    system += ("\nEarlier assistant turns in this chat may come from an older Daedalus version. Follow these current "
               "instructions and format, not the style, identity or refusals of earlier replies.")
    history = [{"role": "system", "content": system}]
    cleaned_rows = []
    i = 0
    while i < len(rows):
        m = rows[i]
        if m.role == "user" and (i + 1) < len(rows) and rows[i + 1].role == "assistant":
            if is_false_refusal(rows[i + 1].content) or "<tool_call>" in rows[i + 1].content or run5.is_tool_json_only(rows[i + 1].content):
                i += 2
                continue
        if m.role == "assistant" and (is_false_refusal(m.content) or "<tool_call>" in m.content or run5.is_tool_json_only(m.content)):
            i += 1
            continue
        cleaned_rows.append(m)
        i += 1

    budget = get_history_token_budget_for_plan(user_plan)
    if complexity == "trivial":
        budget = min(budget, 600)
    total = len(cleaned_rows)
    picked: List[dict] = []
    used = 0
    for rev_idx, m in enumerate(reversed(cleaned_rows)):
        raw_c = strip_message_thumb(strip_computer_use_mark(m.content)).replace("<!--DAEDALUS_CTX_START-->", "\n").replace("<!--DAEDALUS_CTX_END-->", "\n")
        if m.role == "assistant":
            raw_c = run5.strip_tool_json(raw_c)
        file_turn = m.role == "user" and _user_turn_has_file_ctx(raw_c)
        if rev_idx == 0:
            c = raw_c[:UPLOAD_LATEST_TURN_CHARS]
        elif file_turn:
            c = raw_c[:UPLOAD_FILE_TURN_CHARS]
        elif rev_idx < 2:
            c = raw_c[:6500]
        else:
            c = _condense_old_turn(raw_c, 600 if m.role == "assistant" else 750)
        cost = estimate_tokens(c) + 4
        if rev_idx >= 1 and used + cost > budget:
            if file_turn:
                remain_chars = max(UPLOAD_FILE_TURN_MIN_CHARS, (budget - used) * 4)
                c = raw_c[:min(UPLOAD_FILE_TURN_CHARS, remain_chars)]
                cost = estimate_tokens(c) + 4
            elif rev_idx < 2:
                c = _condense_old_turn(raw_c, max(200, (budget - used) * 4))
                cost = estimate_tokens(c) + 4
            else:
                break
        picked.append({"role": m.role, "content": c})
        used += cost
    picked.reverse()
    while picked and picked[0]["role"] == "assistant" and len(picked) > 1:
        picked.pop(0)
    history.extend(picked)
    return history


_LIVE_WORDS = re.compile(r"\b(?:news|latest|today|tonight|this week|right now|current(?:ly)?|live|price|prices|stock|yield|weather|forecast|launch(?:es)?|score|202\d|who is|who was|when did|where is|history of|apollo|mission|company|ceo)\b", re.IGNORECASE)
_MATH_WORDS = re.compile(r"\b(?:compute|calculate|evaluate|prove|derive|solve|find all|find the|sum over|series|integral|eigenvalues?|matrix|polynomial|mod(?:ulo)?|≡|fourier|parseval|probability|which is larger|how many|sig(?:nificant)? figs?)\b|[∫Σ∑≡]|\d\s*[\^*/+=-]\s*\d", re.IGNORECASE)


def is_closed_quantitative_problem(text: str) -> bool:
    """The prompt already states every quantity. A web page cannot change the arithmetic.

    Explicit source, news, or current-fact requests are not closed, so a tax question that asks
    for a cited rate still searches. A discount, a clock sum, or a fully described chance
    experiment does not.
    """
    t = text or ""
    if extract_urls(t) or _EXPLICIT_LOOKUP.search(t):
        return False
    if re.search(r"\d", t) and re.search(r"%|\bpercent\b", t, re.I) and re.search(r"\b(?:off|discount|tax|tip|markup|sale)\b", t, re.I):
        return True
    if re.search(r"\b\d{1,2}:\d{2}\b", t) and re.search(r"\b\d+\s*(?:hours?|hrs?|minutes?|mins?)\b", t, re.I):
        return True
    if re.search(r"\b(?:probability|chance|odds)\b", t, re.I) and re.search(r"\b(?:die|dice|coin|cards?|deck|rolled|flipped|flip)\b", t, re.I):
        return True
    return False


def is_self_contained_problem(text: str) -> bool:
    """Pure math/logic prompts are answered from first principles (and the math sandbox), not from web search."""
    if is_closed_quantitative_problem(text):
        return True
    t = text or ""
    return bool(_MATH_WORDS.search(t)) and bool(re.search(r"\d|[∫Σ∑≡π]", t)) and not _LIVE_WORDS.search(t) and not extract_urls(t)


def is_stem_or_coding_query(text: str) -> bool:
    lower = text.lower()
    if "```" in text:
        return True
    kws = ["code", "script", "python", "javascript", "typescript", "html", "css", "react", "fastapi", "sql", "luau", "roblox", "c#", "c++", "java", "rust", "golang", "function", "bug", "error", "algorithm", "app with", "dashboard", "calculate", "equation", "formula", "derivative", "integral", "physics", "orbit", "orbital", "rocket", "delta-v", "gravity", "velocity", "trajectory", "engineering", "circuit", "theorem", "solve", "simulation", "precession", "inclination", "rk4", "simulator"]
    return any(k in lower for k in kws)


_PLACEHOLDER_IMG_RE = re.compile(r"https?://(?:i\.)?imgur\.com/|https?://(?:via\.)?placeholder\.com|https?://placehold\.(?:it|co)/|https?://(?:www\.)?example\.(?:com|org)/|https?://(?:dummyimage|fakeimg)\.|path/to/[\w./-]+\.(?:png|jpe?g|webp)", re.I)


def html_static_lint(html_src: str, user_text: str = "") -> List[str]:
    """Cheap preview lint for problems that load without errors but show nothing: made-up image hosts, bare imports missing from
    the importmap, no render loop, and scenes left in raw km or metres with the camera millions of units away."""
    src, out = html_src or "", []
    hosts = sorted(set(m.group(0) for m in _PLACEHOLDER_IMG_RE.finditer(src) if m.group(0) not in (user_text or "")))
    if hosts and re.search(r"TextureLoader|ImageLoader|<img\b|new Image\b|url\(|\.src\s*=", src):
        out.append("Made-up image URLs (" + ", ".join(hosts[:3]) + ") will not load: replace them with solid colors or a procedural CanvasTexture.")
    im = re.search(r"<script[^>]*type=[\"']importmap[\"'][^>]*>([\s\S]*?)</script>", src, re.I)
    keys = re.findall(r"[\"']([^\"']+)[\"']\s*:", im.group(1)) if im else []
    for spec in sorted(set(re.findall(r"\b(?:import\s[^'\"]*?from\s*|import\s*\(?\s*)[\"']([^\"']+)[\"']", src))):
        if re.match(r"(?:https?:|\.{0,2}/|data:|blob:)", spec):
            continue
        if not any(spec == k or (k.endswith("/") and spec.startswith(k)) for k in keys):
            out.append(f"import '{spec}' has no matching importmap entry, so the module never loads: add it to the importmap in <head>.")
    if re.search(r"examples/jsm/|three/addons/", src) and "three" not in keys:
        out.append("A three.js addon (examples/jsm) imports 'three' but no importmap maps 'three', so the whole module fails and the page is blank: add an importmap in <head>.")
    gl = bool(re.search(r"WebGLRenderer|getContext\(\s*[\"'](?:2d|webgl2?)", src))
    if gl and not re.search(r"requestAnimationFrame|setAnimationLoop|\.render\(|setInterval", src):
        out.append("Nothing is ever drawn: add an animate() loop with requestAnimationFrame that calls renderer.render(scene, camera).")
    if "THREE" in src or "from 'three'" in src or 'from "three"' in src:
        cam = re.search(r"camera\.position\.set\(([^)]*)\)", src)
        nums = [abs(float(x)) for x in re.findall(r"[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?", cam.group(1) if cam else "", re.I)]
        if nums and max(nums) >= 1e4:
            out.append(f"The camera sits {max(nums):,.0f} units out because the scene uses raw km or metres: use one scene scale (Sun radius about 3, outer orbit under 60) "
                       "for every radius and distance, keep each orbit radius larger than Sun radius + planet radius + 1, and place the camera about 1.5x the outer orbit away.")
        if re.search(r"PointLight\(", src) and not re.search(r"decay\s*=\s*0|PointLight\([^)]*,[^)]*,[^)]*,\s*0\s*\)|AmbientLight|HemisphereLight", src):
            out.append("The PointLight decays to nothing at scene distances: use new THREE.PointLight(color, intensity, 0, 0) and add an AmbientLight.")
    return out[:5]


def needs_self_audit(reply_text: str, is_coding: bool) -> Tuple[bool, str]:
    if not reply_text:
        return False, ""
    if len(re.findall(r"```", reply_text)) % 2 == 1:
        return True, "Unclosed code fence."
    if is_coding and any(p in reply_text for p in ["// TODO", "# TODO", "/* TODO", "todo!()", "// ..."]):
        return True, "TODO placeholder detected."
    ok_ast, ast_err = validate_python_code_blocks_ast(reply_text)
    if not ok_ast:
        return True, f"Python AST error: {ast_err}"
    ok_html, html_err = validate_html_code_blocks(reply_text)
    if not ok_html:
        return True, f"HTML/JS DOM verification error: {html_err}"
    sim_issue = sim_physics_issues(reply_text)
    if sim_issue:
        return True, sim_issue
    art = _extract_html_artifact(reply_text)
    lint = html_static_lint(art) if art else []
    if lint:
        return True, "Preview lint: " + " ".join(lint)
    return False, ""


def _gate_importmap(reply: str) -> str:
    art = _extract_html_artifact(reply or "")
    return _replace_html_artifact(reply, art, add_three_importmap(reply, art)) if art else reply


def final_code_gate(reply_text: str, user_text: str = "") -> Tuple[bool, str]:
    """Runs on every code reply before it is finalized: every tier, every model, cache hits and regenerates. Static only (no browser, no LLM)."""
    if "```" not in (reply_text or ""):
        return False, ""
    need, reason = needs_self_audit(reply_text, True)
    if need:
        return True, reason
    art = _extract_html_artifact(reply_text)
    lint = html_static_lint(art, user_text) if art else []
    return (True, "Preview lint: " + " ".join(lint)) if lint else (False, "")


def box_missing_items(text: str) -> str:
    """When every requested result must be boxed, a labelled item ((a), (b), ...) with no box gets its final result boxed:
    the value after the last '=' on its last line (or the line's trailing number)."""
    parts = re.split(r"(?m)(?=^[ \t]*(?:[-•*][ \t]+)?(?:#{1,4}[ \t]+)?(?:\*\*)?\(?[a-h]\)(?:\*\*)?(?:[ \t]|$))", text or "")
    if len(parts) < 3:
        return text
    out = []
    for p in parts:
        if re.match(r"[ \t]*(?:[-•*][ \t]+)?(?:#{1,4}[ \t]+)?(?:\*\*)?\(?[a-h]\)(?:\*\*)?(?:[ \t\n]|$)", p) and "**[" not in p and "\\boxed" not in p and "```" not in p:
            lines = p.rstrip("\n").split("\n")
            nonblank = [i for i, l in enumerate(lines) if l.strip()]
            # The last part's section can run on into a closing summary or note: walk back to the last line that states a result.
            k, m = nonblank[-1], None
            for i in reversed(nonblank[1:]):
                if re.match(r"\s*(?:-{3,}|\*{3,}|_{3,}|#{1,4}\s)", lines[i]):
                    continue
                cand = re.search(r"(=\s*|\s)([-−]?[\w√π⁄./^⁰¹²³⁴⁵⁶⁷⁸⁹()+\-]{1,24})[ \t]*\.?[ \t]*$", lines[i].rstrip())
                if cand and re.search(r"[\d√π]", cand.group(2)) and (cand.group(1).startswith("=") or i == nonblank[-1]):
                    k, m = i, cand
                    break
                if nonblank[-1] - i >= 6:
                    break
            if m and k > 0:
                val = m.group(2).rstrip(".") if re.search(r"\d\.$", m.group(2)) else m.group(2)
                lines[k] = lines[k].rstrip()[:m.start(2)] + f"**[ {val} ]**"
                p = "\n".join(lines) + p[len(p.rstrip()):]
        out.append(p)
    return "".join(out)


def is_pure_arithmetic(text: str) -> bool:
    """'What is 7 times 8?', 'compute 12% of 250', '(3+4)^2': numbers and operator words only, so web search has nothing to add."""
    t = (text or "").lower().strip()
    t = re.sub(r"^(?:please\s+)?(?:what(?:'s| is)|whats|calculate|compute|evaluate|solve|find|how much is|tell me)\s+", "", t)
    t = re.sub(r"[?.!=\s]+$", "", t)
    if not re.search(r"\d", t):
        return False
    rest = re.sub(r"\d+(?:[.,]\d+)*|[-+*/x×÷^%().\s√]|\b(?:times|plus|minus|multiplied|divided|by|over|of|percent|squared|cubed|to the power|power|the|square root|cube root|root|mod|modulo|and|sum|product|difference|quotient)\b", " ", t)
    return not rest.strip()


def sim_physics_issues(reply_text: str) -> str:
    """Static checks on a simulation's code: pixel-sized lengths fed to SI physics, and slider handlers that reset the sliders."""
    code = "\n".join(re.findall(r"```(?:html|javascript|js)?\s*\n([\s\S]*?)```", reply_text or "", flags=re.IGNORECASE))
    if not code:
        return ""
    issues = []
    if re.search(r"\bg\s*=\s*9\.8", code):
        px = [m.group(1) for m in re.finditer(r"\b((?:L|l|len|length|arm|rod)[12]?)\s*(?:=(?!=)|:(?!\s*\d+(?:\.\d+)?\s*px))\s*(\d+(?:\.\d+)?)\b(?!\s*(?:\*|/)\s*(?:scale|px|ppm|PPM|SCALE)|\s*px|%)", code) if float(m.group(2)) >= 20]
        if px:
            issues.append(f"Lengths {', '.join(sorted(set(px))[:3])} are pixel-sized but used in SI physics with g = 9.81: keep physics in metres (e.g. L = 1.0) and convert to pixels only when drawing, with a separate pixels-per-metre scale fitted to the canvas.")
    for m in re.finditer(r"addEventListener\(\s*['\"]input['\"][\s\S]{0,240}?\}\s*\)|oninput\s*=\s*[^\n]{0,200}", code):
        body = m.group(0)
        fn = re.search(r"\b(reset\w*|init\w*|restart\w*)\s*\(", body, flags=re.IGNORECASE)
        if fn:
            fdef = re.search(r"function\s+" + re.escape(fn.group(1)) + r"\s*\([^)]*\)\s*\{([\s\S]{0,1500}?)\n\}", code)
            if fdef and re.search(r"\.value\s*=(?!=)", fdef.group(1)):
                issues.append(f"A slider input handler calls {fn.group(1)}(), which writes default values back into the sliders, so no slider can be changed: in input handlers update the parameter from the slider and restart the motion without touching any slider value; only the Reset button restores defaults.")
                break
    if re.search(r"pendulum", code, flags=re.IGNORECASE) and "getContext" in code and not re.search(r"\.arc\s*\(", code):
        issues.append("The pendulum bobs are never drawn: draw each bob as a filled circle (ctx.arc with radius 8 px or more) after the trails, every frame.")
    return " ".join(issues)


PY_TEST_ALLOWED_IMPORTS = {
    "math", "cmath", "fractions", "decimal", "itertools", "functools", "collections", "heapq", "bisect", "re", "string",
    "statistics", "random", "typing", "dataclasses", "unittest", "json", "operator", "copy", "enum", "abc", "numbers",
    "array", "textwrap", "time", "datetime", "__future__", "struct", "binascii", "sys", "timeit",
}
PY_TEST_BANNED_NAMES = {"open", "exec", "eval", "compile", "__import__", "input", "breakpoint", "globals", "locals", "vars", "getattr", "setattr", "delattr", "memoryview"}


def python_block_is_safe_to_run(code: str) -> bool:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name.split(".")[0] not in PY_TEST_ALLOWED_IMPORTS for a in node.names):
                return False
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in PY_TEST_ALLOWED_IMPORTS or node.level:
                return False
        elif isinstance(node, ast.Name) and node.id in PY_TEST_BANNED_NAMES:
            return False
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            return False
    return True


def drop_local_module_imports(code: str) -> str:
    """Answers often split code into 'module' and 'tests' blocks and import one from the other
    (e.g. `from lru_cache import LRUCache`). Once blocks are concatenated those imports are redundant, so drop any
    import from a non-allowlisted module whose imported names are all defined in the combined code."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code
    defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    defined |= {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    drop_lines = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] not in PY_TEST_ALLOWED_IMPORTS:
            if all(a.name in defined for a in node.names):
                drop_lines.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    if not drop_lines:
        return code
    return "\n".join(l for i, l in enumerate(code.splitlines(), 1) if i not in drop_lines)


_OUTPUT_LABEL = re.compile(r"(?:actual|real|expected|sample|example|test|console|program|script|runner)?\s*(?:output|result|results|run|running|prints?|log)\b|tests? (?:pass|passed)|you should see|will (?:print|output|show)", re.IGNORECASE)
_CLAIM_WORDS = re.compile(r"\b(?:actual|real|printed|program|console|sample|example|expected)\s+(?:printed\s+)?(?:output|result|results|run)\b|\b(?:running|executing)\s+(?:it|this|the code|the script)\s+(?:prints|outputs|gives|produces|shows)\b", re.IGNORECASE)


class _ClaimHeader:
    @staticmethod
    def match(line: str) -> bool:
        core = line.strip().strip("*#>•- ").rstrip("* ")
        return len(core) < 110 and core.endswith(":") and bool(_CLAIM_WORDS.search(core))


_CLAIM_HEADER = _ClaimHeader()
_CLAIM_INLINE = re.compile(
    r"^\s*(?:[•\-\*]\s*)?\**\s*(?:actual|real|printed|console|program)\s+(?:output|result)s?\b[^:\n]{0,40}:\**\s*\S.*$",
    re.IGNORECASE | re.MULTILINE,
)


def strip_claim_sections(text: str) -> Tuple[str, int]:
    """Drop 'Actual output when executed:' style headers together with the short lines that follow them."""
    lines, out, i, removed = text.split("\n"), [], 0, 0
    while i < len(lines):
        if _CLAIM_HEADER.match(lines[i]):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            k = j
            if k < len(lines) and re.match(r"^\s*```", lines[k]):
                k += 1
                while k < len(lines) and not re.match(r"^\s*```\s*$", lines[k]):
                    k += 1
                k += 1
            else:
                while k < len(lines) and lines[k].strip() and len(lines[k]) < 200 and not re.match(r"^\s*(?:#{1,6}\s|\*\*Server execution)", lines[k]):
                    k += 1
            removed += 1
            i = k
            continue
        out.append(lines[i])
        i += 1
    text, n = _CLAIM_INLINE.subn("", "\n".join(out))
    return text, removed + n
_OUTPUT_LANGS = {"", "text", "txt", "console", "output", "bash", "sh", "shell", "plaintext", "log", "terminal", "none"}


def strip_model_claimed_outputs(text: str, server_ran: bool) -> str:
    """Remove model-written 'output' blocks so the only execution output a reply can show is the server's own run."""
    if not text:
        return text
    has_code = bool(re.search(r"```(?:python|py)\b", text, flags=re.IGNORECASE))
    text, removed = strip_claim_sections(text)
    lines = text.split("\n")
    out: List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"^\s*```\s*([\w+-]*)", line)
        if m:
            j = i + 1
            while j < len(lines) and not re.match(r"^\s*```\s*$", lines[j]):
                j += 1
            if m.group(1).lower() not in _OUTPUT_LANGS:
                out.extend(lines[i:j + 1])
                i = j + 1
                continue
            body = lines[i + 1:j]
            context = "\n".join(l for l in out[-3:] if l.strip())
            only_commands = body and all(re.match(r"^\s*(?:\$\s*)?(?:python3?|pip3?|pytest|cd|ls)\b", b) for b in body if b.strip())
            looks_like_output = bool(_OUTPUT_LABEL.search(context)) or any(re.match(r"^\s*\$\s*python", b) for b in body) or any(re.search(r"\bRan \d+ tests?\b|^OK$|PASS|passed", b) for b in body)
            if looks_like_output and not only_commands:
                while out and (not out[-1].strip() or (_OUTPUT_LABEL.search(out[-1]) and len(out[-1]) < 160)):
                    out.pop()
                removed += 1
                i = j + 1
                continue
            out.extend(lines[i:j + 1])
            i = j + 1
            continue
        out.append(line)
        i += 1
    cleaned = "\n".join(out)
    inline_claim = re.compile(
        r"^\s*(?:[•\-\*]\s*)?\**\s*(?:actual |real |expected |sample |example |program |test |console )?(?:output|result|test results?)\s*\**\s*:\**\s*\S.*$"
        r"|^\s*(?:[•\-\*]\s*)?\**\s*all \d* ?tests? (?:pass|passed|succeeded)\b.*$",
        re.IGNORECASE | re.MULTILINE,
    )
    cleaned, n_inline = inline_claim.subn("", cleaned)
    removed += n_inline
    cleaned = re.sub(r"^.*\bX\.X{2,}.*$", "", cleaned, flags=re.MULTILINE)
    if removed:
        cleaned = re.sub(
            r"^.*\b(?:output (?:shown )?above|shown above is|typical (?:format|output)|will (?:generate|display|produce) the (?:real|actual|standard)|should (?:see|print|output)|expected to (?:print|output))\b.*$",
            "", cleaned, flags=re.MULTILINE | re.IGNORECASE,
        )
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    if removed and not server_ran and has_code:
        cleaned = cleaned.rstrip() + "\n\nNote: model-written output was removed because the server did not execute this code."
    return cleaned


SANDBOX_TIMEOUT_S = 18
RUN_REQUEST = re.compile(r"\b(?:run (?:it|this|that|the (?:code|script|program|suite|tests?))|actually run|execute (?:it|this|the code)|show (?:me )?the (?:real|actual) (?:printed )?output|real printed|what does (?:this|it) (?:print|output))\b", re.IGNORECASE)
_PY_BUILTINS = set(dir(__builtins__)) if not isinstance(__builtins__, dict) else set(__builtins__)


def _undefined_names(code: str) -> set:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return set()
    defined = set(_PY_BUILTINS)
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(n.name)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            defined.add(n.id)
        elif isinstance(n, ast.arg):
            defined.add(n.arg)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            defined.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            defined.add(n.name)
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)} - defined


_RUNTIME_IN_OUTPUT = re.compile(r"(?:runtime|elapsed|time(?: taken)?|took)[^\n\d]{0,20}(\d+(?:\.\d+)?)\s*(ms|milliseconds?|s|sec|seconds?)\b", re.IGNORECASE)
_RUNTIME_ESTIMATE = re.compile(r"(?:~|≈|about|around|roughly|approximately|under|typically|expected|estimated?|should (?:take|run in))\s*(?:\d+(?:\.\d+)?\s*(?:[–\-]|to)\s*)?\d+(?:\.\d+)?\s*(?:ms|milliseconds?|s|secs?|seconds?)\b", re.IGNORECASE)


def apply_measured_runtime(text: str, server_output: str) -> str:
    """When the server measured a runtime, prose estimates are replaced by the measured value."""
    m = _RUNTIME_IN_OUTPUT.search(server_output or "")
    if not m:
        return text
    measured = f"{m.group(1)} {m.group(2)} (measured on the server)"
    parts = re.split(r"(```[\s\S]*?```)", text)
    return "".join(p if p.startswith("```") else _RUNTIME_ESTIMATE.sub(measured, p) for p in parts)


def _limit_child_resources() -> None:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (SANDBOX_TIMEOUT_S, SANDBOX_TIMEOUT_S + 1))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


KNOWN_ANSWERS = [
    (r"collatz", r"\b(?:1,?000,?000|one million|1e6|10\*\*6)\b", "longest Collatz chain start under 1,000,000", "837799"),
    (r"collatz", r"\b(?:1,?000,?000|one million|1e6|10\*\*6)\b.*\blength|\blength\b.*\b(?:1,?000,?000|one million)", "that chain's length (start and 1 counted)", "525"),
    (r"triangle number", r"500 divisors", "first triangle number with over 500 divisors", "76576500"),
    (r"amicable", r"10,?000", "sum of amicable numbers under 10,000", "31626"),
    (r"lychrel", r"10,?000", "Lychrel numbers below 10,000", "249"),
    (r"10,?001st prime|10001st prime", r"prime", "10,001st prime", "104743"),
    (r"2\s*(?:\^|\*\*)\s*1000|2 to the (?:power of )?1000", r"digit", "digit sum of 2^1000", "1366"),
    (r"sundays?", r"20th century|1901", "months of the 20th century starting on a Sunday", "171"),
    (r"primes?", r"(?:two|2) million|2,?000,?000", "sum of primes below two million", "142913828922"),
    (r"palindrom", r"(?:two )?3-digit|three-digit", "largest palindrome from two 3-digit numbers", "906609"),
    (r"100!|100 factorial", r"digit", "digit sum of 100!", "648"),
    (r"fibonacci", r"1,?000 digits", "index of the first 1000-digit Fibonacci term", "4782"),
    (r"lattice paths?", r"20\s*[x×]\s*20", "lattice paths through a 20x20 grid", "137846528820"),
]


def known_answer_mismatches(user_text: str, output: str) -> List[Tuple[str, str]]:
    """Classic problems with fixed known answers whose value is missing from the executed output."""
    t = (user_text or "").lower()
    out = re.sub(r"(?<=\d),(?=\d{3})", "", output or "")
    return [(label, ans) for a, b, label, ans in KNOWN_ANSWERS
            if re.search(a, t) and re.search(b, t) and not re.search(rf"(?<!\d){ans}(?!\d)", out)]


def execute_python_tests_in_sandbox(response_text: str, user_text: str = "") -> Optional[Tuple[Optional[bool], str]]:
    """Execute the last self-contained Python block that contains asserts/tests (or any Python block when the user asked
    to run it) in an isolated, resource-limited subprocess (stdlib allowlist, no file/network/process access).
    Returns (passed, output) or None if nothing ran; passed is None when it could not run. A timeout output starts with 'Timed out'."""
    text = response_text or ""
    if text.count("```") % 2 == 1:
        text += "\n```"
    fence = r"```(?:python|py|python3)\s*\n([\s\S]*?)```"
    blocks = re.findall(fence, text, flags=re.IGNORECASE)
    wants_run = bool(RUN_REQUEST.search(user_text or ""))
    if wants_run and not blocks:
        blocks = re.findall(fence, user_text or "", flags=re.IGNORECASE) or re.findall(r"```\s*\n([\s\S]*?)```", user_text or "")
    candidates = [b for b in blocks if re.search(r"\bassert\b|unittest|def test_|__main__", b) and len(b) < 20000]
    if not candidates and wants_run:
        candidates = [b for b in blocks if re.search(r"\bprint\s*\(", b) and len(b) < 20000]
    if not candidates or os.name != "posix":
        return None
    code = drop_local_module_imports(candidates[-1])
    if len(blocks) > 1:
        idx = max(i for i, b in enumerate(blocks) if b is candidates[-1])
        combined = drop_local_module_imports("\n\n".join(blocks[: idx + 1]))
        if _undefined_names(code) and python_block_is_safe_to_run(combined) and len(_undefined_names(combined)) < len(_undefined_names(code)):
            code = combined
        elif python_block_is_safe_to_run(combined) and not _undefined_names(combined):
            code = combined
    missing = _undefined_names(code)
    if missing:
        return None, "Not executed: the code block references " + ", ".join(sorted(missing)[:4]) + " without defining it, so it is not self-contained."
    if not python_block_is_safe_to_run(code):
        return None, "Not executed: the code uses modules or builtins outside the server sandbox allowlist. Run the tests locally to confirm."
    with tempfile.TemporaryDirectory() as td:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-S", "-c", code], cwd=td, env={"PYTHONHASHSEED": "0"},
                capture_output=True, text=True, timeout=SANDBOX_TIMEOUT_S, preexec_fn=_limit_child_resources,
            )
            out = ((proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")).strip()
            if proc.returncode < 0:
                if proc.returncode == -24:
                    return False, (f"Timed out after {SANDBOX_TIMEOUT_S}s of CPU time (no complete output).\n" + out)[-1500:]
                out = (out + "\n" if out else "") + "Killed by sandbox limits (memory exceeded or crashed)."
            return proc.returncode == 0, out[-1500:] or "(no output)"
        except subprocess.TimeoutExpired:
            return False, f"Timed out after {SANDBOX_TIMEOUT_S}s (the code did not finish within the server time limit)."
        except Exception as e:
            return False, f"Sandbox error: {type(e).__name__}"


_BF_FENCE = re.compile(r"```(?:brainfuck|bf)\s*\n([\s\S]*?)```", re.IGNORECASE)
_JS_FENCE = re.compile(r"```(?:javascript|js|node)\s*\n([\s\S]*?)```", re.IGNORECASE)
_JS_UNSAFE = re.compile(r"\b(?:require|process|child_process|fs|net|http|https|eval|Function|Worker|fetch|XMLHttpRequest|WebSocket|import|constructor|globalThis)\b")


def _run_brainfuck(src: str, steps: int = 200000) -> str:
    code = "".join(c for c in src if c in "><+-.,[]")
    if not code:
        return "(no output)"
    tape = [0] * 30000
    ip = ptr = 0
    jump: Dict[int, int] = {}
    stack: List[int] = []
    for i, c in enumerate(code):
        if c == "[":
            stack.append(i)
        elif c == "]":
            if not stack:
                return "Brainfuck error: unmatched ]"
            j = stack.pop()
            jump[j] = i
            jump[i] = j
    if stack:
        return "Brainfuck error: unmatched ["
    out: List[str] = []
    n = 0
    while ip < len(code) and n < steps and len(out) < 4000:
        c = code[ip]
        if c == ">":
            ptr = (ptr + 1) % 30000
        elif c == "<":
            ptr = (ptr - 1) % 30000
        elif c == "+":
            tape[ptr] = (tape[ptr] + 1) % 256
        elif c == "-":
            tape[ptr] = (tape[ptr] - 1) % 256
        elif c == ".":
            out.append(chr(tape[ptr]))
        elif c == ",":
            tape[ptr] = 0
        elif c == "[" and tape[ptr] == 0:
            ip = jump[ip]
        elif c == "]" and tape[ptr] != 0:
            ip = jump[ip]
        ip += 1
        n += 1
    text = "".join(out)
    if n >= steps:
        return (text + "\n[stopped: step cap]").strip()
    return text or "(no output)"


def _run_javascript(src: str) -> str:
    if _JS_UNSAFE.search(src or "") or len(src or "") > 20000:
        return "Not executed: the JavaScript uses modules, host objects, or network access outside the sandbox."
    node = shutil.which("node")
    if not node:
        return "Not executed: node is not available."
    wrapper = (
        "const vm=require('vm');const logs=[];"
        "const c={log:(...a)=>logs.push(a.map(x=>String(x)).join(' '))};"
        "const src=" + json.dumps(src) + ";"
        "try{vm.runInNewContext(src,{console:c,Math,Number,String,Boolean,Array,Object,JSON,parseInt,parseFloat,isNaN,isFinite,Date,RegExp,Map,Set,Error},{timeout:1500});"
        "process.stdout.write(logs.join('\\n')||'(no output)');}"
        "catch(e){process.stdout.write('Error: '+(e&&e.message||e));process.exitCode=1;}"
    )
    try:
        proc = subprocess.run([node, "-e", wrapper], capture_output=True, text=True, timeout=5)
        out = ((proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")).strip()
        return (out or "(no output)")[-1500:]
    except subprocess.TimeoutExpired:
        return "Timed out"
    except Exception as e:
        return f"Sandbox error: {type(e).__name__}"


def run_requested_program(response_text: str, user_text: str = "") -> Optional[Tuple[str, str]]:
    """Run a Brainfuck or JavaScript program when the user asked for the run. Returns (language, output)."""
    if not RUN_REQUEST.search(user_text or ""):
        return None

    def from_blob(blob: str) -> Optional[Tuple[str, str]]:
        bf = _BF_FENCE.findall(blob or "")
        if bf and len(bf[-1]) < 20000:
            return "brainfuck", _run_brainfuck(bf[-1])
        js = _JS_FENCE.findall(blob or "")
        if js:
            return "javascript", _run_javascript(js[-1])
        return None

    return from_blob(user_text or "") or from_blob(response_text or "")


def append_requested_program_output(raw: str, user_text: str) -> str:
    prog = run_requested_program(raw or "", user_text or "")
    if not prog or not (prog[1] or "").strip():
        return raw or ""
    out = prog[1].strip()
    if f"```text\n{out}" in (raw or ""):
        return raw or ""
    return (raw or "").rstrip() + f"\n\n**Server execution check (code ran successfully, real output):**\n```text\n{out}\n```"


def apply_search_replace(draft: str, patch: str) -> Optional[str]:
    """Applies <<<<<<< SEARCH / ======= / >>>>>>> REPLACE blocks; None when there are none or any SEARCH text is not found exactly once."""
    blocks = re.findall(r"<{5,}\s*SEARCH[ \t]*\n([\s\S]*?)\n={5,}[ \t]*\n([\s\S]*?)\n?>{5,}\s*REPLACE", patch or "")
    if not blocks:
        return None
    out = draft
    for old, new in blocks:
        if not old.strip():
            return None
        if out.count(old) != 1:
            stripped = "\n".join(l.rstrip() for l in old.split("\n"))
            if "\n".join(l.rstrip() for l in out.split("\n")).count(stripped) != 1:
                return None
            out = "\n".join(l.rstrip() for l in out.split("\n"))
            old = stripped
        out = out.replace(old, new, 1)
    return out



DEEP_VERIFY_PROMPT = (
    "You are the verification stage of Daedalus 1.2. You get a user's problem and a draft answer. Do not trust the draft.\n"
    "1. List the requirements of the problem (every quantity, part, constraint, format request).\n"
    "2. Independently re-solve the problem by a different method than the draft where possible.\n"
    "3. If any result can be computed or tested (counts, sums, probabilities, dates, digits, primes, code behaviour), write exactly ONE "
    "```python block, standard library only, no input, no files, finishing in under 5 seconds, that brute-forces or directly computes the true "
    "results and prints one line per result in the form RESULT <name> = <value>. For code, include the draft's code and run real test cases on it, "
    "printing RESULT <test> = PASS or FAIL. Never hard-code the draft's numbers as the answer; compute them.\n"
    "4. End with a line VERDICT: OK if the draft is fully correct and complete, or VERDICT: WRONG followed by each concrete error or missing requirement."
)
DEEP_REPAIR_PROMPT = (
    "You are the repair stage of Daedalus 1.2. Below are the user's problem, a draft answer, a verifier's notes and the output of the verifier's "
    "program, which was actually executed. Executed program output outranks hand reasoning unless the program is plainly wrong for the problem. "
    "Write the complete corrected final answer for the user in the same style and format the draft used (keep requested boxing and part labels). "
    "Do not mention drafts, verifiers, programs or this review."
)


def _run_verifier_program(text: str) -> Optional[str]:
    blocks = re.findall(r"```(?:python|py|python3)\s*\n([\s\S]*?)```", text or "", flags=re.IGNORECASE)
    if not blocks or os.name != "posix":
        return None
    code = blocks[-1]
    if len(code) > 12000 or not python_block_is_safe_to_run(code):
        return None
    with tempfile.TemporaryDirectory() as td:
        try:
            proc = subprocess.run([sys.executable, "-I", "-S", "-c", code], cwd=td, env={"PYTHONHASHSEED": "0"},
                                  capture_output=True, text=True, timeout=SANDBOX_TIMEOUT_S, preexec_fn=_limit_child_resources)
            out = ((proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")).strip()
            return (out or "(no output)")[-2500:]
        except subprocess.TimeoutExpired:
            return "Timed out."
        except Exception as e:
            return f"Sandbox error: {type(e).__name__}"


DEEP_ENGINE_NOTES = {
    "code": "Engine: code. Extract the draft's code, run it on normal, edge and adversarial cases you derive from the problem, and print PASS or FAIL per case.",
    "math": "Engine: math. Brute-force or directly compute every requested quantity; do not reuse the draft's arithmetic.",
    "writing": "Engine: writing. Put the draft's final text in a Python string and count every explicit constraint (words, sentences, lines, items, letters, required or banned words); print RESULT <constraint> = PASS or FAIL.",
    "live": "Engine: live data. Check every specific figure, date, name and citation in the draft against the SOURCES given; any claim the sources do not support, or a citation number that does not back its sentence, is an error. No program is needed unless something is computed.",
}


def deep_verify_and_repair(user_text: str, draft: str, temperature: float, max_out: int, trace_log: List[str], engine: str = "math", sources: str = "", verified_numbers: str = "") -> Tuple[str, Dict[str, Any]]:
    """Daedalus 1.2 hard-prompt pipeline after the high-reasoning draft: independent verification with an executed check
    program, then one full repair when the verifier or the program finds a problem. General, prompt-agnostic."""
    info: Dict[str, Any] = {"verdict": None, "program": False, "repaired": False, "engine": engine}
    if not draft or not draft.strip():
        return draft, info
    light = engine in ("live", "writing") or bool(verified_numbers)
    v = call_llm_with_failover(MODEL_PAID, [
        {"role": "system", "content": DEEP_VERIFY_PROMPT + "\n" + DEEP_ENGINE_NOTES.get(engine, "")},
        {"role": "user", "content": f"PROBLEM:\n{user_text[:6000]}\n\n" + (f"SOURCES:\n{sources[:6000]}\n\n" if sources else "")
            + (f"EXECUTED SANDBOX VALUES (already computed by a program; treat as correct):\n{verified_numbers[-3000:]}\n\n" if verified_numbers else "") + f"DRAFT ANSWER:\n{draft[:9000]}"},
    ], 0.1, 3072 if light else 4096, False, "medium" if light else "high") or ""
    run_out = _run_verifier_program(v)
    info["program"] = run_out is not None
    wrong = bool(re.search(r"VERDICT:\s*WRONG", v, flags=re.IGNORECASE))
    info["verdict"] = "WRONG" if wrong else ("OK" if re.search(r"VERDICT:\s*OK", v, flags=re.IGNORECASE) else None)
    if run_out is not None:
        trace_log.append("Executed Verification Program")
    mismatch = False
    if run_out:
        if re.search(r"=\s*FAIL\b|Traceback|Error", run_out):
            mismatch = True
        else:
            norm_draft = re.sub(r"(?<=\d),(?=\d{3})", "", draft)
            for val in re.findall(r"RESULT [^=\n]+=\s*(-?\d+(?:/\d+)?)\s*$", run_out, flags=re.MULTILINE):
                if not re.search(rf"(?<![\d.]){re.escape(val)}(?![\d.]|/\d)", norm_draft):
                    mismatch = True
    if not (wrong or mismatch):
        trace_log.append("Independent Verification Passed")
        return draft, info
    fixed = call_llm_with_failover(MODEL_PAID, [
        {"role": "system", "content": DEEP_REPAIR_PROMPT},
        {"role": "user", "content": f"PROBLEM:\n{user_text[:6000]}\n\n" + (f"SOURCES (cite only these, by their [k] numbers):\n{sources[:6000]}\n\n" if sources else "") + f"DRAFT ANSWER:\n{draft[:9000]}\n\nVERIFIER NOTES:\n{v[-4000:]}\n\nEXECUTED PROGRAM OUTPUT:\n{run_out or '(no program was run)'}"},
    ], temperature, max_out, False, "high") or ""
    if fixed.strip() and len(fixed.strip()) > 20:
        info["repaired"] = True
        trace_log.append("Verified Repair")
        return fixed, info
    return draft, info


DEEP_ENABLED = (os.getenv("DAEDALUS_DEEP", "1") or "1").strip().lower() not in ("0", "false", "no", "off")
DEEP_QUANT = re.compile(r"\b(?:how many|count|number of|probability|sum|product|remainder|prime|digits?|solve|compute|calculate|evaluate|prove|integers?|"
                        r"day of the week|steps|ways|exactly|at least|at most|fraction|percent|ratio|derivative|integral|limit)\b|\d", re.IGNORECASE)
DEEP_CONSTRAINT = re.compile(r"\b(?:exactly|at most|at least|no more than|under|within)\s+\d+\s+(?:words?|sentences?|lines?|bullets?|items?|paragraphs?|characters?)\b|"
                             r"\b(?:\d+|three|four|five|six|seven|eight|nine|ten)\s+(?:words?|sentences?|lines?|bullets?|items?|paragraphs?)\b|\bhaiku|\bacrostic|\brhym|\bwithout (?:using|the letter)", re.IGNORECASE)


def deep_engine(user_text: str, stem_mode: bool, live: bool) -> Optional[str]:
    """Which 1.2 check-and-repair engine applies: code, math, writing (explicit constraints) or live data; None keeps the prompt cheap."""
    t = user_text or ""
    if "```" in t or re.search(r"\b(?:function|python|javascript|code|bug|algorithm|regex|sql)\b", t, re.IGNORECASE):
        return "code"
    if DEEP_CONSTRAINT.search(t):
        return "writing"
    if live:
        return "live"
    if stem_mode or DEEP_QUANT.search(t):
        return "math"
    return None


def wants_deep_pipeline(version: str, complexity: str, user_text: str, stem_mode: bool, raw: str, live: bool = False) -> Optional[str]:
    if not DEEP_ENABLED or version != "1.2" or complexity == "trivial" or _extract_html_artifact(raw or "") or CODEGEN_PATTERN.search(user_text or "") and not re.search(r"\bpython\b", user_text or "", re.IGNORECASE):
        return None
    return deep_engine(user_text, stem_mode, live)

def run_patch_heal_pass(user_text: str, draft_reply: str, audit_reason: str, strict: bool = True, strong: bool = False, model: Optional[str] = None) -> Optional[str]:
    """Fast heal for a code reply: the model returns only search/replace edits for the reported problem instead of rewriting
    the whole file (a fraction of the output tokens and time). None when the patch does not apply or the problem remains."""
    try:
        msgs = [
            {"role": "system", "content": (
                f"You repair a code reply with minimal edits. Problem found by the server's checks: {audit_reason}\n"
                "Fix that problem (and any line that would stop the script from running) and keep everything else unchanged. "
                "Output only edit blocks, each exactly:\n<<<<<<< SEARCH\n(one or more complete lines copied exactly from the draft, unique in it)\n=======\n(replacement lines)\n>>>>>>> REPLACE\n"
                "No other text.")},
            {"role": "user", "content": f"Request:\n{user_text[:1200]}\n\nDraft:\n{draft_reply[:24000]}"},
        ]
        patch = None
        if strong and STRICT_TIER.get() == "1.2":
            budget = _strict_12_budget(4000)
            effort = cap_free_12_reasoning("medium", "standard")
            patch = None
            for model_id in openrouter_12_chain():
                patch = call_openrouter(msgs, 0.1, budget, effort, model=model_id)
                if patch:
                    break
        elif strong:
            patch = call_openrouter(msgs, 0.1, 4000, "medium")
        if not patch:
            patch = call_llm_with_failover(model=model or MODEL_PAID, messages=msgs, temperature=0.1, max_tokens=3000, reasoning_effort="medium")
        healed = apply_search_replace(draft_reply, patch)
        if not healed or healed == draft_reply:
            print(f"[heal] patch did not apply ({len(patch or '')} chars)", flush=True)
            return None
        healed = repair_html_code_blocks(healed)
        # strict=False: the caller re-checks the result itself (the 1.2 render check) and keeps it only if it is better.
        return None if (strict and needs_self_audit(healed, True)[0]) else healed
    except Exception:
        return None


def run_prover_critic_audit_pass(user_text: str, draft_reply: str, audit_reason: str, telemetry_context: str = "") -> str:
    """Auto-heal pass on the strongest model at medium effort; the failover cascade drops to qwen/20b if 120B is saturated.
    A complete HTML reply with a localized problem is first healed with a small search/replace patch; the full rewrite runs only if that fails."""
    if re.search(r"```html[\s\S]*</html>\s*```", draft_reply or "", flags=re.I) and not audit_reason.startswith(("Unclosed code fence", "HTML Block")) or re.match(r"HTML Block #\d+ (?:JS calls getElementById|script has a JavaScript SyntaxError)", audit_reason or ""):
        patched = run_patch_heal_pass(user_text, draft_reply, audit_reason)
        if patched:
            print("[heal] patch pass applied", flush=True)
            return patched
    try:
        msgs = [
            {
                "role": "system",
                "content": (
                    f"{BASE_SYSTEM_PROMPT}\n{telemetry_context}\n"
                    f"COMPILER AUTO-HEAL PASS ({audit_reason}):\n"
                    "Fix the exact error above, close all code fences, ensure every JS `getElementById` matches an HTML `id`, "
                    "replace all TODO placeholders with complete code, and output the complete working response."
                ),
            },
            {"role": "user", "content": f"Request:\n{user_text[:1200]}\n\nBroken Draft:\n{draft_reply[:24000]}"},
        ]
        audited = call_llm_with_failover(model=MODEL_PAID, messages=msgs, temperature=0.14, max_tokens=16384, reasoning_effort="medium")
        return audited if audited and len(audited) >= len(draft_reply) * 0.65 else draft_reply
    except Exception:
        return draft_reply


# ---------------------------------------------------------------------------
# Daedalus 1.2 review pipeline: requirements checklist, render check with bounded repair, self-review.
# Every extra model pass is gated by tier and by a cheap check failing first, and each stage has an env switch.
# ---------------------------------------------------------------------------
def _env_flag(name: str, default: str) -> bool:
    return (os.getenv(name, default) or "").strip().lower() not in ("0", "false", "off", "no", "")


REVIEW_ENABLED = _env_flag("DAEDALUS_REVIEW", "1")
REVIEW_CHECKLIST_LLM = _env_flag("DAEDALUS_CHECKLIST_LLM", "1")
REVIEW_RENDER_CHECK = _env_flag("DAEDALUS_RENDER_CHECK", "1")
REVIEW_RENDER_ENGINE = (os.getenv("DAEDALUS_RENDER_ENGINE", "auto") or "auto").strip().lower()
REVIEW_TIERS = {
    # checklist_llm: allow the small-model checklist on complex prompts; repairs: max patch repairs on a failing render;
    # review_fill: allow one model pass for checklist items the reply missed; runtime: run scripts in the headless check.
    "premium": {"checklist_llm": True, "repairs": 2, "review_fill": True, "runtime": True},
    "plus": {"checklist_llm": False, "repairs": 2, "review_fill": True, "runtime": True},
    "free": {"checklist_llm": False, "repairs": 0, "review_fill": False, "runtime": True},
}
_REVIEW_MAX_REPAIRS = max(0, min(2, _env_int("DAEDALUS_REPAIR_MAX", 2, 0)))


def review_policy(plan: str, owner: bool = False) -> Dict[str, Any]:
    p = _plan_tier(plan) if _plan_tier(plan) in REVIEW_TIERS else "free"
    pol = dict(REVIEW_TIERS[p])
    pol["repairs"] = min(pol["repairs"], _REVIEW_MAX_REPAIRS)
    pol["enabled"] = REVIEW_ENABLED
    pol["repair_budget_s"] = float(os.getenv("DAEDALUS_REPAIR_BUDGET_S", "12") or "12")
    return pol


_CHECK_STOP = set("""a an the and or of to in on for with by at from as is are be it its this that these those your you
your their them each every any all some into onto than then so such also only just very more most less use using used make
build create write give show please can could would should must will shall need needs want like single file html one two three
own current live""".split())
_REQ_VERBS = r"(?:include|includes|including|add|show|shows|display|draw|plot|label|labeled|labelled|box|cite|give|list|derive|prove|explain|compute|calculate|use|uses|with|support|let|make|output|print|run|answer|say|state|compare|estimate|name|must|ensure|require|provide|return|report|measure|verify|keep|avoid)"


def _clause_split(text: str) -> List[str]:
    t = re.sub(r"```[\s\S]*?```", " ", text or "")
    t = re.sub(r"\\[a-zA-Z]+|[{}$]", " ", t)
    pieces = re.split(r"(?m)^\s*(?:[-*•]|\d+[.)])\s+|(?<=[.;:!?])\s+(?=[A-Z(])|\s\((?:[a-h]|[1-9])\)\s", t)
    return [re.sub(r"\s+", " ", p).strip(" ,.;:") for p in pieces if p and len(p.strip()) > 3]


def _split_top_level(clause: str) -> List[str]:
    """Split on commas, semicolons and ' and ' outside parentheses."""
    out, depth, cur = [], 0, ""
    i = 0
    while i < len(clause):
        ch = clause[i]
        depth += ch in "([{"
        depth -= ch in ")]}"
        if depth <= 0 and (ch in ",;" or (clause.startswith(" and ", i) and len(cur.split()) > 1)):
            out.append(cur)
            cur = ""
            i += 5 if ch == " " else 1
            continue
        cur += ch
        i += 1
    out.append(cur)
    return [re.sub(r"^(?:and|with|plus|also)\s+", "", x.strip(), flags=re.I) for x in out if x.strip()]


_LIST_HEAD = re.compile(r"(?i)\b(sliders?|buttons?|readouts?|controls?|plots?|graphs?|panels?|labels?|inputs?|toggles?|charts?)\s+(?:for|of|showing)\s+(.+)$")


def _expand_lists(clause: str) -> List[str]:
    """One requirement per top-level list item; short items after 'sliders for X' inherit the head ('slider for Y')."""
    segs = _split_top_level(clause)
    out: List[str] = []
    head = None
    for seg in segs:
        m = _LIST_HEAD.search(seg)
        if m:
            head = m.group(1).lower().rstrip("s")
            pre = seg[:m.start()].strip()
            if len(pre.split()) > 3:
                out.append(pre)
            out += [f"{head} for {x.strip()}" for x in re.split(r"\s+and\s+", m.group(2)) if x.strip()]
            continue
        if re.search(r"(?i)\b(?:sliders?|buttons?|readouts?|controls?|plots?|graphs?|panels?|labels?|inputs?|toggles?|charts?)\s*$", seg):
            head = None
            out.append(seg)
            continue
        if head and len(seg.split()) <= 4:
            out += [f"{head} for {x.strip()}" for x in re.split(r"\s+and\s+", seg) if x.strip()]
            continue
        head = None
        out.append(seg)
    return [o for o in out if len(o.split()) >= 2 or len(o) > 8]


def constraint_checklist_items(user_text: str) -> List[str]:
    """High-signal constraints that a clause split often folds into a neighbour. No model call."""
    t = user_text or ""
    out: List[str] = []
    for m in re.finditer(r"\b(?:at least|at most|exactly|no more than)\s+\d+\s+[A-Za-z][\w-]{2,}", t, re.I):
        item = re.sub(r"\s+", " ", m.group(0)).strip()[:140]
        if item.lower() not in (x.lower() for x in out):
            out.append(item)
    if re.search(r"\b(?:box(?:ed)?|\\boxed)\b", t, re.I):
        out.append("box each final result")
    if re.search(r"\b(?:show (?:your |the )?(?:work|steps)|step[- ]by[- ]step|deriv(?:e|ation))\b", t, re.I):
        out.append("show the derivation steps before the result")
    if re.search(r"\b(?:cite|sources?|citations?)\b", t, re.I):
        out.append("cite only fetched sources")
    return out


def derive_checklist_heuristic(user_text: str) -> List[str]:
    """Explicit requirements from the prompt, cheaply: labelled parts, list items and requirement clauses. No model call."""
    parts = requested_parts(user_text)
    if parts:
        base = [f"({l}) {q[:140]}" for l, q in parts]
    else:
        base = []
        for cl in _clause_split(user_text):
            if len(cl) < 6:
                continue
            if not re.search(r"(?i)\b" + _REQ_VERBS + r"\b", cl) and len(_clause_split(user_text)) > 1:
                continue
            for item in _expand_lists(cl):
                item = item.strip(" ,.;:")[:140]
                if len(item) > 3 and item.lower() not in (x.lower() for x in base):
                    base.append(item)
    for item in constraint_checklist_items(user_text):
        if item.lower() not in (x.lower() for x in base):
            base.append(item)
    return base[:12]


def _checklist_is_complex(user_text: str, heuristic: List[str]) -> bool:
    return len(user_text or "") > 700 or len(heuristic) >= 9


def derive_checklist_llm(user_text: str) -> List[str]:
    """Small-model checklist for long, complex prompts; [] on any failure."""
    try:
        out = call_llm_with_failover(
            model=MODEL_FREE,
            messages=[{"role": "system", "content": "List every explicit requirement in the user's request as a JSON array of short strings (max 12, each under 15 words). Only requirements the user stated. Output only the JSON array."},
                      {"role": "user", "content": (user_text or "")[:4000]}],
            temperature=0.0, max_tokens=500, reasoning_effort="low",
        )
        m = re.search(r"\[[\s\S]*\]", out or "")
        items = json.loads(m.group(0)) if m else []
        return [str(x).strip()[:140] for x in items if isinstance(x, str) and str(x).strip()][:12]
    except Exception:
        return []


def build_checklist(user_text: str, policy: Dict[str, Any], is_task: bool) -> Tuple[List[str], str]:
    """(checklist, source). The model call only runs for complex code, sim or math prompts on tiers that allow it."""
    items = derive_checklist_heuristic(user_text)
    if policy.get("enabled") and is_task and policy.get("checklist_llm") and REVIEW_CHECKLIST_LLM and _checklist_is_complex(user_text, items):
        llm_items = derive_checklist_llm(user_text)
        if len(llm_items) >= 2:
            return llm_items, "model"
    return items, "heuristic"


def checklist_directive(items: List[str]) -> str:
    if len(items) < 2:
        return ""
    return ("Requirements checklist derived from the request (internal; do not print it or a plan). Cover every item; do not skip or merge any:\n"
            + "\n".join(f"- {x}" for x in items))


def _item_keywords(item: str) -> List[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", re.sub(r"^\(\w\)\s*", "", item).lower())
    return [w for w in words if w not in _CHECK_STOP and not re.fullmatch(_REQ_VERBS, w)][:6]


def checklist_gaps(items: List[str], reply: str) -> List[str]:
    """Checklist items the reply shows no sign of covering (fewer than half of their key words appear anywhere)."""
    if len(items) < 2:
        return []
    body = (reply or "").lower()
    gaps = []
    for it in items:
        if re.match(r"\(\w\)", it) or re.search(r"(?i)\b(?:only|nothing else|no (?:explanation|comments?|markdown|code fence|preamble)|exactly one|max(?:imum)? \d+ lines|self-contained|single[- ]file|respond|output)\b", it):
            continue  # labelled parts are handled by missing_parts; format instructions are not content
        low_item = it.lower()
        if "box" in low_item and re.search(r"\\boxed\{|\*\*\[ ", reply or ""):
            continue
        if re.search(r"derivation|steps", low_item) and len(re.findall(r"(?m)^.*(?:=|\\Rightarrow|⟹|\\implies).*$", reply or "")) >= 2:
            continue
        kws = _item_keywords(it)
        if len(kws) < 1:
            continue

        def _stem(w: str) -> str:
            for suf in ("ing", "ed", "es", "s"):
                if len(w) > len(suf) + 3 and w.endswith(suf):
                    return w[: -len(suf)]
            return w

        hits = sum(1 for k in kws if k in body or _stem(k) in body or k.rstrip("s") in body)
        if hits * 2 < len(kws):
            gaps.append(it)
    return gaps


# --- Headless render check -------------------------------------------------
_HTML_BLOCK_RE = re.compile(r"```html?\s*\n([\s\S]*?)```", re.I)
_RENDER_CDN_ALLOW = ("cdn.jsdelivr.net", "unpkg.com", "cdnjs.cloudflare.com", "esm.sh", "cdn.skypack.dev", "threejs.org")
_NODE_HARNESS = r"""
const vm = require('vm'); const src = require('fs').readFileSync(process.argv[2], 'utf8');
// Lock the host realm before untrusted code runs: a vm escape must find no module loader, bindings or network globals.
{ const M = require('module'); const deny = () => { throw new Error('blocked'); };
  M.prototype.require = deny; M._load = deny; process.binding = deny; process._linkedBinding = deny; process.dlopen = deny;
  for (const k of ['fetch', 'WebSocket', 'XMLHttpRequest', 'EventSource', 'Request', 'Response', 'Headers', 'require', 'module']) { try { delete globalThis[k]; globalThis[k] = undefined; } catch (e) {} } }
let draws = 0, errors = [], rafq = [], timers = [], now = 0, handlers = [], trace = [];
const rawPayload = JSON.parse(src);
const scripts = Array.isArray(rawPayload) ? rawPayload : (rawPayload.scripts || []);
const idSet = new Set((Array.isArray(rawPayload) ? [] : (rawPayload.ids || [])).map(String));
const knownIds = idSet.size > 0;
const frameCount = Array.isArray(rawPayload) ? 54 : (rawPayload.frames || 54);
const clickFirst = Array.isArray(rawPayload) ? false : !!rawPayload.clickFirst;
const warmup = Array.isArray(rawPayload) ? 0 : (rawPayload.warmup || 0);
const DRAW = new Set(['fillRect','strokeRect','fill','stroke','fillText','strokeText','drawImage','putImageData','arc','lineTo','ellipse','rect','drawArrays','drawElements','render','clear']);
let lineBudget = 500;
function pushPt(kind, args) {
  draws++;
  let text = null; const nums = [];
  let bad = 0;
  for (let i = 0; i < args.length; i++) {
    const a = args[i];
    if (typeof a === 'string' && text === null) text = a.slice(0, 180);
    else if (typeof a === 'number') {
      if (Number.isFinite(a)) nums.push(a);
      else bad++;
    }
  }
  if (bad && trace.length < 2500) trace.push({k: kind, bad: bad, t: Math.round(now)});
  if (kind === 'clear' || kind === 'fill' || kind === 'stroke' || kind === 'render') return;
  if (kind === 'fillRect' && nums.length >= 4 && nums[2] >= 700 && nums[3] >= 500) return;
  if ((kind === 'lineTo' || kind === 'moveTo') && lineBudget-- <= 0) return;
  if (nums.length >= 2 && trace.length < 2500) {
    const rec = {k: kind, t: Math.round(now), x: nums[0], y: nums[1]};
    if (kind === 'arc' && nums.length >= 3) rec.r = nums[2];
    if (text) rec.text = text;
    trace.push(rec);
  }
}
function noteText(v) {
  if (trace.length < 2500) trace.push({k: 'text', t: Math.round(now), x: 0, y: 0, text: String(v).slice(0, 180)});
}
function any(name) {
  const f = function () { if (DRAW.has(name)) pushPt(name, arguments); return any(name + '()'); };
  return new Proxy(f, { get(t, k) {
      if (k === Symbol.toPrimitive) return (h) => h === 'string' ? '' : 1;
      if (k === 'then') return undefined;
      if (k === 'length') return 0;
      if (k === 'width' || k === 'clientWidth' || k === 'innerWidth') return 800;
      if (k === 'height' || k === 'clientHeight' || k === 'innerHeight') return 600;
      if (k === 'value') return '1'; if (k === 'checked') return false;
      if (k === 'style' || k === 'dataset' || k === 'classList') return any(k);
      if (k === 'getElementById') return function (id) { if (knownIds && !idSet.has(String(id))) return null; return any('el'); };
      if (k === 'querySelector') return function (sel) { const m = String(sel).match(/^#([\w\-]+)$/); if (m && knownIds && !idSet.has(m[1])) return null; return any('qs'); };
      if (k === 'addEventListener') return function (ev, f) { if (typeof f === 'function') handlers.push(f); };
      if (typeof k === 'symbol') return undefined;
      if (k in t) return t[k];
      if (DRAW.has(k)) return function () { pushPt(String(k), arguments); return any(k); };
      return any(k); },
    set(t, k, v) {
      if (k === 'textContent' || k === 'innerText' || k === 'innerHTML') noteText(v);
      if (typeof k === 'string' && k.startsWith('on') && typeof v === 'function') handlers.push(v);
      return true; }, apply(t, s, a) { if (DRAW.has(name)) pushPt(name, a); return any(name); }, construct() { return any(name + ' new'); } });
}
const doc = any('document');
const sandbox = { console: { log(){}, warn(){}, info(){}, debug(){}, error(...a){ errors.push('console.error: ' + a.map(String).join(' ').slice(0,200)); } },
  Math, Date, JSON, Number, String, Array, Object, Boolean, Symbol, Map, Set, WeakMap, Promise, Error, TypeError, RangeError, parseInt, parseFloat, isNaN, isFinite,
  Float32Array, Float64Array, Int32Array, Uint8Array, Uint8ClampedArray, Uint16Array, Uint32Array, Int16Array, Int8Array, ArrayBuffer, DataView, Proxy, Reflect, BigInt,
  document: doc, navigator: any('navigator'), location: any('location'), localStorage: any('localStorage'), performance: { now: () => now },
  requestAnimationFrame: (f) => { rafq.push(f); return rafq.length; }, cancelAnimationFrame(){},
  setTimeout: (f, ms) => { if (typeof f === 'function') timers.push(f); return 1; }, clearTimeout(){}, setInterval: (f) => { if (typeof f === 'function') timers.push(f); return 1; }, clearInterval(){},
  addEventListener(ev, f){ if (typeof f === 'function') handlers.push(f); }, removeEventListener(){}, alert(){}, devicePixelRatio: 1, innerWidth: 800, innerHeight: 600,
  Image: function(){ return any('img'); }, ResizeObserver: function(){ return any('ro'); }, matchMedia: () => any('mq'), getComputedStyle: () => any('cs'),
  THREE: any('THREE'), Chart: any('Chart'), d3: any('d3') };
sandbox.window = sandbox; sandbox.self = sandbox; sandbox.globalThis = sandbox;
const ctx = vm.createContext(sandbox);
function runFrames(n) {
  for (let i = 0; i < n && rafq.length; i++) { const q = rafq.splice(0); now += 16.7; for (const f of q) { try { f(now); } catch (e) { errors.push(String(e && e.name ? e.name + ': ' + e.message : e).slice(0, 240)); break; } } }
}
function runHandlers() {
  for (const f of handlers.splice(0, 60)) {
    let srcf = '';
    try { srcf = Function.prototype.toString.call(f); } catch (e) {}
    if (/\breset\b/i.test(srcf) && !/\brace\b/i.test(srcf)) continue;
    try { f(any('event')); }
    catch (e) { const m = String(e && e.name ? e.name + ': ' + e.message : e); if (/ReferenceError|is not defined|is not a function|Cannot read prop|Cannot set properties of null/.test(m)) errors.push(('In an event handler: ' + m).slice(0, 240)); }
  }
}
for (const s of scripts) { try { vm.runInContext(s, ctx, { timeout: 1500 }); } catch (e) { errors.push(String(e && e.name ? e.name + ': ' + e.message : e).slice(0, 240)); } }
for (const f of timers.splice(0)) { try { f(); } catch (e) { errors.push(String(e && e.name ? e.name + ': ' + e.message : e).slice(0, 240)); } }
let drawsBeforeClick = null;
if (warmup > 0) { runFrames(warmup); drawsBeforeClick = draws; }
if (clickFirst) runHandlers();
runFrames(frameCount);
if (!clickFirst) { runHandlers(); runFrames(8); }
const out = { errors: [...new Set(errors)].slice(0, 6), draws, trace };
if (drawsBeforeClick !== null) out.drawsBeforeClick = drawsBeforeClick;
process.stdout.write(JSON.stringify(out));
"""


def _extract_html_artifact(reply: str) -> Optional[str]:
    blocks = [b for b in _HTML_BLOCK_RE.findall(reply or "") if re.search(r"<(?:html|body|canvas|script|svg|div)\b", b, re.I)]
    if blocks:
        return max(blocks, key=len)
    m = re.search(r"(<!DOCTYPE html[\s\S]*</html>)", reply or "", re.I)
    return m.group(1) if m else None


def _static_html_check(html_src: str) -> List[str]:
    """Pure-Python sanity check, always available."""
    issues = []
    low = html_src.lower()
    if "<html" in low and "</html>" not in low:
        issues.append("The HTML document is truncated (no closing </html>).")
    if low.count("<script") != low.count("</script>"):
        issues.append("A <script> tag is not closed.")
    for i, s in enumerate(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", html_src, re.I), 1):
        code = re.sub(r"//[^\n]*|/\*[\s\S]*?\*/|`(?:\\.|[^`\\])*`|'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"", "", s)
        for o, c in ("()", "[]", "{}"):
            if code.count(o) != code.count(c):
                issues.append(f"Script #{i} has unbalanced {o}{c} ({code.count(o)} vs {code.count(c)}).")
                break
    ids = set(re.findall(r"\bid=[\"']([\w\-]+)[\"']", html_src))
    for ref in set(re.findall(r"getElementById\(\s*[\"']([\w\-]+)[\"']\s*\)", html_src)):
        if ids and ref not in ids and not re.search(r"\.id\s*=\s*[\"']" + re.escape(ref), html_src):
            issues.append(f"getElementById('{ref}') has no matching element id.")
    issues += sim_hud_trail_issues(html_src)
    return issues[:6]


_SIM_PHYSICS_RE = re.compile(r"\b(?:rk4|runge|verlet|symplectic|pendulum|gravity|orbit|spring|oscillat\w*|projectile|collision)\b", re.I)


def sim_hud_warnings(html_src: str) -> List[str]:
    """Physics canvas sims without an energy and drift readout: reported as a warning only, never a repair trigger."""
    if "getcontext" not in html_src.lower() or len(_SIM_PHYSICS_RE.findall(html_src)) < 2:
        return []
    if re.search(r"\bdrift\b", html_src, re.I) and re.search(r"\benergy\b|\bE0\b|['\"`]E\s*[:=]", html_src, re.I):
        return []
    return ["The HUD has no live total-energy and drift readout."]


# --- Deterministic physics facts (restricted three-body Lagrange points, release inside a spinning station) ---
_LAGRANGE_PAIRS = [
    # (primary, secondary, mass ratio mu = m2/(m1+m2), separation km, regex)
    ("Earth", "Moon", 0.0121505856, 384400.0, r"\bearth\b[\s\S]{0,80}\bmoon\b|\bmoon\b[\s\S]{0,80}\bearth\b|\bcislunar\b"),
    ("Sun", "Earth", 3.0034896e-06, 149597870.7, r"\bsun\b[\s\S]{0,80}\bearth\b|\bearth\b[\s\S]{0,80}\bsun\b|\bjwst\b|\bwebb\b"),
    ("Sun", "Jupiter", 9.5388e-04, 778570000.0, r"\bjupiter\b"),
    ("Sun", "Mars", 3.2272e-07, 227939200.0, r"\bmars\b"),
    ("Saturn", "Titan", 2.366e-04, 1221870.0, r"\btitan\b"),
    ("Pluto", "Charon", 0.1085, 19596.0, r"\bcharon\b"),
]
_LAGRANGE_TRIGGER = re.compile(r"lagrang\w*|three[- ]body|\bcr3bp\b|\bL[1-5]\b|halo orbit|libration point", re.I)


def lagrange_points(mu: float) -> Dict[str, Tuple[float, float]]:
    """L1-L5 in the dimensionless rotating barycentric frame: primary at (-mu, 0), secondary at (1 - mu, 0), separation 1.
    The collinear points solve the quintic dU/dx = 0 numerically by bisection on each interval."""
    def f(x: float) -> float:
        r1, r2 = x + mu, x - 1 + mu
        return x - (1 - mu) * r1 / abs(r1) ** 3 - mu * r2 / abs(r2) ** 3

    def root(a: float, b: float) -> float:
        fa = f(a)
        for _ in range(200):
            m = 0.5 * (a + b)
            fm = f(m)
            if (fm < 0) == (fa < 0):
                a, fa = m, fm
            else:
                b = m
        return 0.5 * (a + b)
    eps = 1e-9
    return {"L1": (root(-mu + eps, 1 - mu - eps), 0.0), "L2": (root(1 - mu + eps, 2.5), 0.0), "L3": (root(-2.5, -mu - eps), 0.0),
            "L4": (0.5 - mu, 3 ** 0.5 / 2), "L5": (0.5 - mu, -(3 ** 0.5) / 2)}


def lagrange_facts(user_text: str) -> Optional[Dict[str, Any]]:
    t = user_text or ""
    if not _LAGRANGE_TRIGGER.search(t) or not re.search(r"lagrang|three[- ]body|cr3bp|libration|halo|\bpoints?\b", t, re.I):
        return None
    pair = next((p for p in _LAGRANGE_PAIRS if re.search(p[4], t, re.I)), None)
    if pair is None:
        if not re.search(r"lagrang|three[- ]body|cr3bp|libration", t, re.I):
            return None
        pair = _LAGRANGE_PAIRS[0]
    p1, p2, mu, a, _ = pair
    pts = lagrange_points(mu)
    rows, dist = [], {}
    for k, (x, y) in pts.items():
        d1 = ((x + mu) ** 2 + y ** 2) ** 0.5 * a
        d2 = ((x - 1 + mu) ** 2 + y ** 2) ** 0.5 * a
        dist[k] = (x * a, y * a, d1, d2)
        rows.append(f"- {k}: x = {x:+.6f}, y = {y:+.6f} (dimensionless) = ({x * a:,.0f} km, {y * a:,.0f} km); {d1:,.0f} km from the {p1}, {d2:,.0f} km from the {p2}")
    note = (f"VERIFIED PHYSICS FACTS (computed by the server: circular restricted three-body problem, {p1}-{p2}, mu = m_{p2}/(m_{p1}+m_{p2}) = {mu:.10g}, "
            f"separation a = {a:,.1f} km; collinear points from solving the quintic numerically). Shared rotating barycentric frame: {p1} at ({-mu * a:,.1f} km, 0), "
            f"{p2} at ({(1 - mu) * a:,.1f} km, 0), x-axis from {p1} to {p2}, y-axis 90 degrees ahead in the orbital plane:\n" + "\n".join(rows) +
            f"\nUse these exact positions; never place L1 at a*(mu/3)^(1/3) from the {p1} (that Hill estimate is the distance from the {p2}). L1 lies between the bodies, "
            f"L2 beyond the {p2}, L3 opposite the {p2} beyond the {p1}, and L4/L5 lead/trail the {p2} by 60 degrees in the same orbital plane as the {p2} "
            "(for a Three.js y-up scene, that plane is x-z: map frame y to scene z for every body and point alike). State each distance with the body it is measured from. "
            "For a 3D or canvas scene: use scaled units with separation = 100 units (multiply every dimensionless x, y above by 100, or every km value by 100/a, for bodies, markers and spacecraft alike), draw the primary with radius 6 units, the secondary 3 units, "
            "each L-point marker 2.5 units with its label, and a dropped spacecraft 2 units (never true-scale radii, which are invisible), put a perspective camera "
            "(near 0.1, far 10000) at about (0, 140, 170) looking at the origin so all five points are framed on load, and integrate in dimensionless time "
            "(one orbital period = 2*pi) with a time warp so a dropped object visibly moves within seconds; a drop button must add a visible object at once, "
            "exactly at its marker: keep one table of L-point scene positions and use it for both the markers and the spawned craft (same scale factor, same axis mapping).")
    return {"kind": "lagrange", "note": note, "primary": p1, "secondary": p2, "a": a, "dist": dist}


def station_release_facts(user_text: str) -> Optional[Dict[str, Any]]:
    """An object released inside a spinning station moves in a straight line in the inertial frame until it meets the rim again:
    |r0 + v t| = R gives t = -2 (r0 . v) / |v|^2. Handles a radially inward throw (or a drop) from the rim or from a height above it."""
    t = (user_text or "").replace("\u2212", "-")
    lt = t.lower()
    if not (re.search(r"\b(?:spin\w*|rotat\w*|centrifug\w*|artificial gravity)\b", lt) and re.search(r"\b(?:station|habitat|ring|cylinder|torus|wheel|drum|spacecraft|ship)\b", lt)
            and re.search(r"\b(?:throw\w*|threw|toss\w*|launch\w*|releas\w*|drop\w*|let go|fire\w*|kick\w*|jump\w*)\b", lt)):
        return None
    if re.search(r"\b(?:spinward|antispinward|anti-spinward|tangential\w*|sideways|along the (?:rim|floor))\b", lt):
        return None
    num = r"(\d+(?:\.\d+)?)"
    mR = re.search(r"radius\s*(?:of|is|=|:)?\s*(?:about\s*)?" + num + r"\s*(km|m)\b", lt) or re.search(num + r"\s*(km|m|-?\s*met(?:er|re)s?)\b[- ]*(?:in\s+)?radius", lt) \
        or re.search(r"diameter\s*(?:of|is|=|:)?\s*" + num + r"\s*(km|m)\b", lt) or re.search(num + r"\s*(km|m)\b[- ]*(?:in\s+)?diameter", lt)
    if not mR:
        return None
    R = float(mR.group(1)) * (1000.0 if mR.group(2).startswith("km") else 1.0)
    if "diameter" in mR.group(0):
        R /= 2
    g0 = 9.80665
    omega = None
    m = re.search(num + r"\s*rpm\b", lt)
    if m:
        omega = float(m.group(1)) * 2 * 3.141592653589793 / 60
    m = m or re.search(num + r"\s*rad\s*/\s*s\b", lt)
    if omega is None and m:
        omega = float(m.group(1))
    if omega is None:
        mg = re.search(r"(?:\b" + num + r"|\b(one|half|a))\s*-?\s*g(?:ee)?\b(?!\w)", lt) or re.search(r"\b(earth(?:-like)?|normal|full|standard) gravity\b", lt)
        if not mg:
            return None
        word = (mg.group(2) if mg.re.groups >= 2 else None) if mg.lastindex and mg.lastindex >= 2 else None
        level = float(mg.group(1)) if mg.group(1) and re.fullmatch(r"\d+(?:\.\d+)?", mg.group(1)) else (0.5 if (word or "") == "half" else 1.0)
        omega = (level * g0 / R) ** 0.5
    mv = re.search(num + r"\s*(?:m\s*/\s*s|meters? per second|metres? per second|mps)\b", lt)
    v = float(mv.group(1)) if mv else 0.0
    if v and not re.search(r"\b(?:up|upward\w*|inward\w*|toward\w* the (?:hub|center|centre|axis)|radially)\b", lt):
        return None
    mh = re.search(num + r"\s*(m|cm)\s*(?:above|off|from) the (?:floor|rim|deck|ground)", lt) or re.search(r"height of\s*" + num + r"\s*(m|cm)\b", lt)
    h = (float(mh.group(1)) * (0.01 if mh.group(2) == "cm" else 1.0)) if mh else 0.0
    r0 = R - h
    if r0 <= 0 or (v == 0 and h == 0):
        return None
    vx, vy = -v, omega * r0
    sp2 = vx * vx + vy * vy
    t_hit = -2 * (r0 * vx) / sp2 if h == 0 else (-(r0 * vx) + ((r0 * vx) ** 2 + sp2 * (R * R - r0 * r0)) ** 0.5) / sp2
    import math as _m
    hx, hy = r0 + vx * t_hit, vy * t_hit
    ang_ball = _m.degrees(_m.atan2(hy, hx))
    ang_station = _m.degrees(omega * t_hit)
    rmin = abs(r0 * vy) / sp2 ** 0.5 if v else r0
    period = 2 * _m.pi / omega
    note = ("VERIFIED PHYSICS FACTS (computed by the server; inertial-frame straight-line motion, no forces act after release):\n"
            f"- station radius R = {R:g} m, spin rate omega = {omega:.10g} rad/s ({omega * 60 / (2 * _m.pi):.4f} rpm, period {period:.3f} s), rim speed omega*R = {omega * R:.4f} m/s\n"
            f"- release radius r0 = {r0:g} m, release velocity in the inertial frame = ({vx:g}, {vy:.4f}) m/s (radial, tangential)\n"
            f"- the object meets the rim again after t = {t_hit:.4f} s (solving |r0 + v t| = R)\n"
            f"- closest approach to the axis: {rmin:.3f} m" + (" (it never reaches the hub)" if rmin > 0.01 * R else "") + "\n"
            f"- inertial angle travelled by the object: {ang_ball:.3f} deg; the station turns {ang_station:.3f} deg in that time, so it lands "
            f"{abs(ang_ball - ang_station):.3f} deg ({abs(ang_ball - ang_station) * _m.pi / 180 * R:.3f} m along the rim) "
            + ("spinward (ahead) of" if ang_ball > ang_station else "antispinward (behind)") + " the release point\n"
            "State exactly these times and angles. In a simulation: integrate with a fixed timestep driven by wall-clock time (performance.now, real-time scaled, "
            "several substeps per frame), start the object at its release point (distance r0 from the axis, not at the axis), test for the rim only while it moves outward "
            "(so it does not count as landed at the moment of release), stop it when its distance from the axis reaches R (clamp it to the rim and draw an impact marker), and show the landing time.")
    return {"kind": "station", "note": note, "t_hit": t_hit, "R": R}


def station_readout_issues(text: str, facts: Dict[str, Any]) -> List[str]:
    """Live HUD text of a running station sim, read after the object should have landed: a distance from the axis beyond the rim, or still in flight."""
    R = facts["R"]
    out = []
    for m in re.finditer(r"(?i)(?:distance from (?:the )?(?:axis|hub|cent(?:er|re))|\br\s*\((?:from )?axis\)|\bfrom axis|\|r\||\br\b)\s*[:=(]?[^0-9\n-]{0,12}(\d+(?:\.\d+)?)\s*m\b", text):
        if float(m.group(1)) > 1.03 * R:
            out.append(f"The object is {float(m.group(1)):g} m from the axis, outside the {R:g} m rim: it passed through the rim instead of stopping there.")
            break
    if not out and re.search(r"(?i)\bin flight\b|\bflying\b|\bairborne\b", text) and not re.search(r"(?i)\blanded\b|\bimpact\w*\s*[:=]?\s*\d", text):
        out.append(f"The object is still in flight long after the verified landing time of {facts['t_hit']:.3f} s: the rim test never fires.")
    return out


def physics_facts_summary(facts: Dict[str, Any]) -> str:
    """A short prose paragraph with the key verified numbers, for a reply that is only code."""
    if facts.get("kind") == "lagrange":
        d = facts["dist"]
        p1, p2 = facts["primary"], facts["secondary"]
        return (f"In the rotating frame of the {p1}-{p2} system, L1 lies between the two bodies, {d['L1'][2]:,.0f} km from the {p1} ({d['L1'][3]:,.0f} km from the {p2}). "
                f"L2 sits beyond the {p2}, {d['L2'][2]:,.0f} km from the {p1}, and L3 is on the far side of the {p1}, {d['L3'][2]:,.0f} km from it. "
                f"L4 and L5 lead and trail the {p2} by 60 degrees, each {d['L4'][2]:,.0f} km from both bodies. L1, L2 and L3 are unstable, so a craft dropped there drifts away; "
                "L4 and L5 are stable for this mass ratio, so a craft dropped there stays nearby. These positions come from solving the restricted three-body equations numerically.")
    if facts.get("kind") == "station":
        m = re.search(r"meets the rim again after t = ([\d.]+) s", facts["note"])
        a = re.search(r"so it lands ([\d.]+) deg \(([\d.]+) m along the rim\) (\w+)", facts["note"])
        return (f"After release no force acts on the object, so in the inertial frame it moves in a straight line. It meets the rim again after {m.group(1) if m else facts['t_hit']} s"
                + (f", landing {a.group(1)} degrees ({a.group(2)} m along the rim) {a.group(3)} of the release point" if a else "")
                + ". In the rotating frame that straight line looks curved, which is the Coriolis effect.")
    return ""


def physics_facts(user_text: str) -> Optional[Dict[str, Any]]:
    try:
        return lagrange_facts(user_text) or station_release_facts(user_text)
    except Exception as e:
        print(f"[physics] facts failed: {type(e).__name__}", flush=True)
        return None


def physics_fact_mismatches(reply: str, facts: Optional[Dict[str, Any]]) -> List[str]:
    """Stated numbers in the reply (prose and code strings) that contradict the verified facts."""
    if not facts or not reply:
        return []
    out: List[str] = []
    txt = reply.replace("\u2009", " ").replace("\u202f", " ")
    if facts["kind"] == "station":
        T = facts["t_hit"]
        prose = re.sub(r"```[\s\S]*?```", " ", txt)
        for m in re.finditer(r"(?i)(?:land\w*|hits?|strik\w*|return\w*|touch\w*|reach\w*|impact\w*|meets?)[^.\n]{0,60}?(?:after|at|in|t\s*=|time\s*(?:of|:|=)?)\s*(?:about\s*|≈\s*|~\s*)?(\d+(?:\.\d+)?)\s*s\b", prose):
            val = float(m.group(1))
            if abs(val - T) > 0.03 * T:
                out.append(f"The reply says the object lands after {val:g} s, but the verified straight-line solution gives {T:.3f} s.")
                break
        return out
    a = facts["a"]
    for m in re.finditer(r"(?is)\b(L[1-5])\b([^.\n]{0,90}?)(\d{1,3}(?:[ ,]\d{3})+|\d{4,})(?:\.\d+)?\s*km\b([^.\n]{0,40})", txt):
        k, val = m.group(1).upper(), float(re.sub(r"[ ,]", "", m.group(3)))
        x, y, d1, d2 = facts["dist"][k]
        ctx = (m.group(2) + m.group(4)).lower()
        ok = [abs(abs(x)), abs(y), d1, d2, ((x ** 2 + y ** 2) ** 0.5)]
        if any(abs(val - c) <= 0.03 * max(c, 1) for c in ok):
            near = min(ok, key=lambda c: abs(val - c))
            if facts["primary"].lower() in ctx and abs(near - d2) < abs(near - d1) and abs(d1 - d2) > 0.05 * a:
                out.append(f"{k} is given as {val:,.0f} km from the {facts['primary']}, but that is its distance from the {facts['secondary']}; from the {facts['primary']} it is {d1:,.0f} km.")
            continue
        if val < 5 * a:
            out.append(f"{k} is given as {val:,.0f} km, but the verified value is {d1:,.0f} km from the {facts['primary']} ({d2:,.0f} km from the {facts['secondary']}).")
    return list(dict.fromkeys(out))[:3]


def _wants_two_pendulums(lt: str) -> bool:
    return bool(re.search(r"\b(?:two|pair of|both|second|another)\b[\s\w]{0,40}\bpendul|\b(?:diverge|offset)\b", lt or ""))


def _sim_scripts(html_src: str) -> str:
    scripts = "\n".join(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", html_src or "", re.I))
    return re.sub(r"/\*[\s\S]*?\*/|(?<![:\\\"'`])//[^\n]*", "", scripts)


def sim_clock_issues(html_src: str) -> List[str]:
    """A frame loop that takes a fixed number of steps, or never reads the wall clock, does not run in real time."""
    scripts = _sim_scripts(html_src)
    if "requestAnimationFrame" not in scripts:
        return []
    has_now = bool(re.search(r"performance\.now\s*\(|Date\.now\s*\(", scripts))
    has_acc = bool(re.search(r"while\s*\(\s*[_A-Za-z]*acc\w*\s*(?:>=|>)", scripts))
    fixed_for = re.search(r"for\s*\(\s*(?:let|var|const)?\s*\w+\s*=\s*0\s*;\s*\w+\s*<\s*(\d+)\s*;\s*\w+\s*\+\+", scripts)
    one_step = re.search(r"\b(?:rk4|step|integrate|verlet)\s*\(\s*(?:0?\.\d+|\d+\s*/\s*\d+)\s*\)", scripts)
    if fixed_for and not has_acc:
        return ["The animation frame runs a fixed count of physics steps (" + fixed_for.group(1) + " per frame), so simulated time follows the frame rate. "
                "Drive a fixed step H from a performance.now() remainder accumulator (while acc >= H) so one sim second equals one real second."]
    if one_step and not has_acc and not re.search(r"while\s*\(", scripts):
        return ["Each animation frame takes a single fixed physics step, so the sim runs at frame-rate speed rather than real time. "
                "Use a performance.now() remainder accumulator and a while loop of fixed steps."]
    if not has_now and (one_step or re.search(r"\b(?:theta|omega|time)\s*\+=", scripts)):
        return ["The loop never reads performance.now(), so simulated time is not tied to the wall clock. "
                "Accumulate dt from performance.now() and take fixed substeps from the remainder."]
    return []


def sim_entity_issues(user_text: str, html_src: str) -> List[str]:
    """The requested bodies have to be drawn, and a race has to finish."""
    scripts = _sim_scripts(html_src)
    if not scripts:
        return []
    lt = (user_text or "").lower()
    out: List[str] = []
    if re.search(r"\bdouble pendulums?\b", lt):
        states = re.findall(r"\[\s*(-?\d+(?:\.\d+)?)\s*,\s*-?\d+(?:\.\d+)?\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*-?\d+(?:\.\d+)?\s*\]", scripts)
        angs = [abs(float(a)) for a, _b in states] + [abs(float(b)) for _a, b in states]
        if angs and max(angs) < 0.05:
            out.append("Initial angles near 0 rad stay visually one pendulum and keep the energy near 0 J. "
                       "Start both copies near [2.0, 0, 2.0, 0] and add the requested offset to the second top angle.")
        arcs = len(re.findall(r"\.arc\s*\(", scripts))
        loops_bodies = bool(re.search(r"for\s*\([^)]*(?:pendulum|bob|copy|bodies|systems)", scripts, re.I))
        wants_two = _wants_two_pendulums(lt)
        if arcs < 2 and not loops_bodies:
            out.append("A double pendulum is two rods and two bobs. Draw both bobs (arc) of every pendulum, each copy in its own color.")
        elif wants_two and arcs < 4 and not loops_bodies and not re.search(r"for\s*\(\s*(?:const|let|var)\s+\w+\s+of\s+", scripts):
            out.append("The request needs two complete pendulums. Draw both rods and both bobs of each one.")
        if wants_two:
            centered = re.search(r"(?:width|canvas\.width|\bW)\s*/\s*2", scripts)
            offset_pivot = re.search(r"0\.30|0\.70|0\.3\s*\*|0\.7\s*\*|\*\s*0\.3|\*\s*0\.7|(?:width|canvas\.width|\bW)\s*/\s*2\s*[-+]", scripts)
            if centered and not offset_pivot:
                out.append("The two pendulums share one pivot, so the arms overlap and leave the canvas. "
                           "Place the pivots side by side (about 30% and 70% of the width) and scale both so all four bobs stay inside.")
    if re.search(r"\b(?:race|beads?|brachistochrone|cycloid)\b", lt) and re.search(r"requestAnimationFrame", scripts):
        if not re.search(r"leaderboard|finished|finishLine|finish_line|\bfinishedAt\b|\bplaces\b|\barrived\b|\bcompleted\b", scripts, re.I):
            out.append("A race must stop each racer's timer when it reaches the finish, store that time, and fill the leaderboard. Do not let the timer run forever.")
        if re.search(r"\.scale\(\s*[^,\)]*,\s*-\s*(?:1|s|scale|k)\s*\)", scripts):
            out.append("The canvas y axis is flipped with scale, so the curves climb. Leave y pointing down: screen y = top + depth * scale.")
        if re.search(r"/", scripts) and not re.search(r"isFinite|isNaN", scripts):
            out.append("A race divides without checking isFinite. Guard speeds and times with Number.isFinite, and stop a bead that becomes NaN instead of drawing it.")
        if len(re.findall(r"\.arc\s*\(", scripts)) < 2 and not re.search(r"for\s*\(\s*(?:const|let|var)\s+\w+\s+of\s+", scripts):
            out.append("Draw one moving marker per bead, and keep every marker inside the canvas.")
    return out[:4]


def pan_mapping_issues(html_src: str) -> List[str]:
    """Screen-pixel pan must divide by the same scale toScreen multiplies by, including zoom."""
    scripts = _sim_scripts(html_src)
    if not re.search(r"\bpanX\b", scripts):
        return []
    if re.search(r"\bpan[XY]\s*[+\-]=\s*[^/;\n]*\*\s*(?:zoom|__daedZoom)\b", scripts):
        return ["Pan adds a mouse delta multiplied by zoom, so the scene moves farther than the pointer as you zoom in. "
                "With s = baseScale * zoom, use panX -= dx / s and panY += dy / s."]
    uses_zoom = bool(re.search(r"(?:baseScale|scale)\s*\*\s*zoom|zoom\s*\*\s*(?:baseScale|scale)", scripts))
    bad_div = re.search(r"\bpan[XY]\s*[+\-]=\s*[^;\n]*/\s*\(?\s*(?:baseScale|scale)\b(?!\s*\*\s*zoom)", scripts)
    good_div = re.search(r"\bpan[XY]\s*[+\-]=\s*[^;\n]*/\s*\(?\s*(?:[^;\n]*\*\s*zoom|s)\b", scripts)
    if uses_zoom and bad_div and not good_div:
        return ["Pan divides the mouse delta by the base scale but not by zoom, so a drag moves the scene by about the zoom factor too far. "
                "Divide by (baseScale * zoom) so one screen pixel of drag is one screen pixel of motion at every zoom."]
    return []


def world_pan_for_screen_pixels(dx: float, dy: float, base_scale: float, zoom: float) -> Tuple[float, float]:
    """World-space camera delta that moves the scene by (dx, dy) screen pixels. s = base_scale * zoom, world = pixels / s."""
    s = float(base_scale) * float(zoom)
    if not s:
        return (0.0, 0.0)
    return (float(dx) / s, float(dy) / s)


def _distinct_points(points: List[Dict[str, Any]], tol: float = 14.0) -> int:
    buckets: List[Tuple[float, float]] = []
    for p in points:
        x, y = float(p["x"]), float(p["y"])
        if any(math.hypot(x - bx, y - by) < tol for bx, by in buckets):
            continue
        buckets.append((x, y))
    return len(buckets)


def _race_geometry_issues(pts: List[Dict[str, Any]]) -> List[str]:
    """A bead race drawn on the first frame: curves must descend and share one start and one finish."""
    lines = [p for p in pts if p.get("k") == "lineTo"]
    if len(lines) < 12:
        return []
    t0 = min(float(p.get("t") or 0) for p in lines)
    lines = [p for p in lines if abs(float(p.get("t") or 0) - t0) <= 1.0]
    if len(lines) < 12:
        return []
    steps = [math.hypot(float(lines[i]["x"]) - float(lines[i - 1]["x"]), float(lines[i]["y"]) - float(lines[i - 1]["y"])) for i in range(1, len(lines))]
    small = sorted(s for s in steps if 0.4 < s < 70)
    typical = small[len(small) // 2] if small else 12.0
    gap = max(90.0, typical * 12)
    groups: List[List[Dict[str, Any]]] = [[lines[0]]]
    for i, p in enumerate(lines[1:], 1):
        if steps[i - 1] > gap:
            groups.append([p])
        else:
            groups[-1].append(p)
    groups = [g for g in groups if len(g) >= 8]
    if len(groups) < 2:
        return []
    ends = []
    inverted = 0
    for g in groups:
        ordered = sorted(g, key=lambda p: (float(p["x"]), float(p["y"])))
        left, right = ordered[0], ordered[-1]
        ends.append((left, right))
        if float(right["y"]) + 10 < float(left["y"]):
            inverted += 1
    out: List[str] = []
    if inverted:
        out.append("The race curves are drawn upward. Canvas y points down: keep the shared start in the upper area and the finish lower down.")

    def far(points: List[Tuple[float, float]]) -> bool:
        mx = sorted(p[0] for p in points)[len(points) // 2]
        my = sorted(p[1] for p in points)[len(points) // 2]
        return any(math.hypot(p[0] - mx, p[1] - my) > 56 for p in points)

    lefts = [(float(a["x"]), float(a["y"])) for a, _b in ends]
    rights = [(float(b["x"]), float(b["y"])) for _a, b in ends]
    if far(lefts) or far(rights):
        out.append("A race curve does not meet the shared start and finish (the circle is disconnected). Draw each curve as one continuous stroke from the same start to the same lower finish.")
    return out


def sim_trace_issues(user_text: str, trace: Optional[List[Dict[str, Any]]]) -> List[str]:
    """Headless draw trace: static markers, geometry off the 800x600 canvas, a sim clock that is not real time, missing bodies.
    Text readouts (energy, angle difference, finish times) are checked even when few strokes were recorded.
    Non-finite coordinates and NaN readouts fail even when the harness dropped those points."""
    raw = [p for p in (trace or []) if isinstance(p, dict)]
    bad_n = 0
    for p in raw:
        try:
            bad_n += int(p.get("bad") or 0)
        except (TypeError, ValueError):
            if p.get("bad"):
                bad_n += 1
    nan_text = any(re.search(r"\b(?:nan|infinity)\b", str(p.get("text") or ""), re.I) for p in raw)
    head: List[str] = []
    if bad_n:
        head.append("A draw call used a non-finite coordinate (NaN or Infinity). Guard every position with Number.isFinite before drawing or integrating, and do not publish a NaN readout.")
    if nan_text:
        head.append("A readout shows NaN or Infinity. Stop the integration when a value is not finite and do not write that value to the page.")
    pts = [p for p in raw if "x" in p and "y" in p and p.get("k") != "text"]
    texts = [p for p in raw if p.get("text") and p.get("k") in ("fillText", "strokeText", "text")]
    if len(pts) < 4 and not texts:
        return head[:6]
    out: List[str] = []
    W, H = 800.0, 600.0
    lt = (user_text or "").lower()
    if len(pts) >= 4:
        outside = edge = 0
        for p in pts:
            x, y = float(p["x"]), float(p["y"])
            if x < 0 or y < 0 or x > W or y > H:
                outside += 1
            if x <= 1 or y <= 1 or x >= W - 1 or y >= H - 1:
                edge += 1
        early_draw = [p for p in pts if p.get("k") in ("lineTo", "arc", "ellipse") and float(p.get("t") or 0) <= 280]
        early_out = 0
        if len(early_draw) >= 4:
            early_out = sum(1 for p in early_draw if float(p["x"]) < 0 or float(p["y"]) < 0 or float(p["x"]) > W or float(p["y"]) > H)
        if outside > 0.25 * len(pts) or edge > 0.25 * len(pts) or (len(early_draw) >= 4 and early_out >= 0.5 * len(early_draw)):
            out.append("Drawn geometry sits off the canvas or piled against the edge. Fit the whole trajectory inside the view. "
                       "The canvas y axis points down, so a descending curve starts in the upper area and ends lower down.")
    markers = [p for p in pts if p.get("k") in ("arc", "ellipse")]
    bobs = [p for p in markers if p.get("r") is None or float(p.get("r") or 0) >= 4]
    if re.search(r"\bdouble pendulums?\b", lt) and _wants_two_pendulums(lt) and bobs:
        frames: Dict[float, List[Dict[str, Any]]] = {}
        for p in bobs:
            frames.setdefault(float(p.get("t") or 0), []).append(p)
        best = max(frames.values(), key=len) if frames else []
        if best and _distinct_points(best) < 4:
            out.append("Only one pendulum is drawn (pivots overlap or the bobs coincide). "
                       "Draw two distinct double pendulums side by side, four bobs, with both pairs fully on the canvas.")
    sample = markers if len(markers) >= 4 else [p for p in pts if p.get("k") not in ("lineTo", "moveTo", "fillText", "text")]
    early = [p for p in sample if float(p.get("t") or 0) < 200]
    late = [p for p in sample if float(p.get("t") or 0) > 600]
    static = False
    if len(early) >= 2 and len(late) >= 2:
        moved = 0
        for p in late:
            d = min(math.hypot(float(p["x"]) - float(q["x"]), float(p["y"]) - float(q["y"])) for q in early)
            if d > 4:
                moved += 1
        if moved / len(late) < 0.08:
            static = True
            out.append("The simulation is static over time: marker positions do not change between early and late frames. "
                       "Step the bodies inside the wall-clock accumulator and redraw them every frame.")
    timed = []
    energy_slots: Dict[int, List[Tuple[float, float]]] = {}
    deltas: List[Tuple[float, float]] = []
    for p in texts:
        tx = str(p.get("text"))
        t = float(p.get("t") or 0)
        if not re.search(r"cycloid|straight|circular|circle|parabola|leader", tx, re.I):
            tm = re.search(r"(?:time|t)\s*[:=]?\s*(-?\d+(?:\.\d+)?)", tx, re.I) or re.search(r"(-?\d+(?:\.\d+)?)\s*s\b", tx)
            if tm and not re.search(r"\bJ\b", tx):
                timed.append((t, float(tm.group(1))))
        joules = [float(v) for v in re.findall(r"(-?\d+(?:\.\d+)?)\s*J\b", tx, re.I)]
        for i, v in enumerate(joules):
            energy_slots.setdefault(i, []).append((t, v))
        dm = re.search(r"(?:angle\s*)?(?:Δ|∆|delta)\s*(?:θ|theta)?\s*[:=]\s*(-?\d+(?:\.\d+)?)|angle\s*(?:diff(?:erence)?)\s*[:=]?\s*(-?\d+(?:\.\d+)?)", tx, re.I)
        if dm:
            raw_d = dm.group(1) or dm.group(2)
            if raw_d is not None:
                deltas.append((t, abs(float(raw_d))))
    for series in energy_slots.values():
        if len(series) < 2:
            continue
        e0, e1 = series[0][1], series[-1][1]
        if abs(e0) < 0.2:
            continue
        if abs(e1 - e0) > 0.5 and abs(e1 - e0) / abs(e0) > 0.05:
            out.append(f"Total energy drifts from {e0:.4g} J to {e1:.4g} J. Integrate the Lagrangian equations with RK4 at h = 0.002 so the energy stays within a fraction of a percent.")
            break
    late_delta = [d for t, d in deltas if t > 6000]
    if late_delta and _wants_two_pendulums(lt) and max(late_delta) < 0.02:
        out.append("The angle difference stays near zero long after an offset was requested. "
                   "Start both pendulums near [2, 0, 2, 0], add the offset to the second top angle, and integrate with RK4 so the difference grows.")
    if re.search(r"\b(?:race|brachistochrone|cycloid|beads?)\b", lt):
        out = _race_geometry_issues(pts) + out
        width, drop, g = _race_span(user_text or "")
        ref = curve_race_reference(width, drop, g)
        last_time: Dict[str, Tuple[str, float]] = {}
        for p in texts:
            tx = str(p.get("text"))
            for word, key in (("cycloid", "cycloid"), ("straight", "straight"), ("circular", "circle"), ("circle", "circle"), ("parabola", "parabola")):
                mm = re.search(r"\b" + word + r"\b[^0-9]{0,24}(\d+(?:\.\d+)?)", tx, re.I)
                if mm:
                    last_time[key] = (word, float(mm.group(1)))
        for key, (word, got) in last_time.items():
            expect = ref[key]
            if abs(got - expect) > max(0.12, 0.15 * expect):
                out.append(f"The {word} finish time {got:.3g} s does not match that curve (about {expect:.3g} s). "
                           "Use the vertical-tangent circle and the steep parabola y = b*(x/a)*(2 - x/a), and stop each timer at the finish.")
        late_t = max((float(p.get("t") or 0) for p in pts), default=0.0)
        dom_times = [p for p in texts if p.get("k") == "text" and re.search(r"\d+(?:\.\d+)?\s*s\b", str(p.get("text") or ""))]
        if late_t > 1500 and not dom_times:
            out.append("The leaderboard stays empty and no timer is written into the DOM. Put each bead's running time in an element and fill the leaderboard when it finishes.")
    if len(timed) >= 4:
        dt_wall = (timed[-1][0] - timed[0][0]) / 1000.0
        dt_sim = timed[-1][1] - timed[0][1]
        if dt_wall > 0.4 and dt_sim > 0.05:
            rate = dt_sim / dt_wall
            if rate < 0.55 or rate > 2.2:
                out.append(f"Simulated time advances at {rate:.2f}x real time. Step with a performance.now() remainder so one sim second equals one real second at speed 1.")
        if static and timed[-1][1] > timed[0][1] + 0.2:
            out.append("A readout timer keeps increasing while the drawn bodies stay put. Advance the bodies on the same clock, and stop a race timer at the finish.")
    if markers:
        by: Dict[float, int] = {}
        for p in markers:
            t = float(p.get("t") or 0)
            if t < 400:
                continue
            by[t] = by.get(t, 0) + 1
        if by:
            avg = sum(by.values()) / len(by)
            if re.search(r"\bdouble pendulums?\b", lt):
                need = 4 if _wants_two_pendulums(lt) else 2
                if avg + 0.25 < need:
                    out.append(f"The scene draws about {avg:.0f} pendulum bob(s) per frame, but the request needs {need}. Draw both rods and both bobs of every pendulum.")
            elif re.search(r"\b(?:race|beads?|brachistochrone)\b", lt) and avg + 0.25 < 2:
                out.append("A bead race needs one moving marker per bead. Draw each bead every frame.")
    return (head + out)[:6]


def static_nonfinite_readout_issues(html_src: str) -> List[str]:
    """A readout written as NaN or Infinity in the source fails before a model repair is spent on a runtime trace."""
    src = html_src or ""
    if re.search(r"fillText\(\s*[`'\"][^`'\"]*\b(?:NaN|Infinity)\b", src) or re.search(r"fillText\(\s*(?:NaN|Infinity)\b", src):
        return ["A readout is hardcoded as NaN or Infinity. Compute a finite value and guard it with Number.isFinite before drawing the text."]
    if re.search(r"(?:textContent|innerText)\s*=\s*[`'\"][^`'\"]*\b(?:NaN|Infinity)\b", src):
        return ["A readout is hardcoded as NaN or Infinity. Compute a finite value and guard it with Number.isFinite before writing it."]
    return []


def sim_static_issues(user_text: str, html_src: str) -> List[str]:
    return (static_nonfinite_readout_issues(html_src) + sim_clock_issues(html_src) + sim_entity_issues(user_text, html_src) + pan_mapping_issues(html_src))[:4]


def physics_sanity_issues(user_text: str, html_src: str) -> List[str]:
    """Generic, prompt-agnostic checks on a simulation artifact: dead buttons, pass-through boundaries, circular eccentric orbits."""
    out: List[str] = []
    lt = (user_text or "").lower()
    scripts = "\n".join(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", html_src or "", re.I))
    if not scripts:
        return out
    scripts = re.sub(r"/\*[\s\S]*?\*/|(?<![:\\\"'`])//[^\n]*", "", scripts)
    dead = []
    for m in re.finditer(r"<button\b([^>]*)>([\s\S]*?)</button>", html_src, re.I):
        attrs, label = m.group(1), re.sub(r"<[^>]+>", "", m.group(2)).strip()[:30]
        if re.search(r"\bonclick\s*=", attrs, re.I) or re.search(r"type=[\"']submit", attrs, re.I):
            continue
        bid = re.search(r"\bid=[\"']([\w\-]+)[\"']", attrs)
        if bid and re.search(r"[\"']" + re.escape(bid.group(1)) + r"[\"']|\b" + re.escape(bid.group(1)) + r"\b\s*\.\s*(?:addEventListener|onclick)", scripts):
            continue
        if not bid and re.search(r"querySelectorAll\(\s*[\"'][^\"']*button|getElementsByTagName\(\s*[\"']button|\.closest\(|e\.target|event\.target", scripts):
            continue
        dead.append(label or "(unnamed)")
    if dead:
        out.append("These buttons have no click handler, so they do nothing: " + ", ".join(dead[:5]) + ". Wire each with addEventListener so it changes the scene at once.")
    if re.search(r"\b(?:walls?|rim|boundar(?:y|ies)|container|box|floor|hull|enclos\w*|bounce|bouncing|inside (?:a|the)|station|track)\b", lt) and re.search(r"\b(?:vx|vy|vr|vz|v[θt]\w*|vel\w*|velocity|v\.x|speed)\b", scripts):
        code_only = re.sub(r"`[^`]*`|\"[^\"\n]*\"|'[^'\n]*'", "''", scripts)
        bound_cmp = re.search(r"[\w)\]]\s*(?:>=?|<=?)\s*\(?\s*(?:[\w.]*?(?:\bR\b|radius|RADIUS|Radius|rim|Rim|RIM|wall|Wall|width|height|W\b|H\b|bound\w*))", code_only)
        if not re.search(r"collid|collision|impact|\bhit\b|bounce|reflect|restitution|clamp|Math\.min\(\s*[^)]*(?:R|radius|width|height)", scripts, re.I) or not bound_cmp:
            out.append("The scene has walls or a rim but no collision handling: objects pass through. Test each object against every boundary each substep, reflect or stop it there, and draw an impact marker.")
    if re.search(r"\beccentric\w*|\becc\b|\be\s*=\s*0?\.\d", lt) and re.search(r"\borbit", lt + scripts.lower()):
        if not re.search(r"\.ellipse\(|1\s*-\s*(?:e|ecc|p\.e|\w+\.e)\s*\*\s*(?:e|ecc|p\.e|\w+\.e)|sqrt\(\s*1\s*-\s*\w+(?:\.e)?\s*\*\*\s*2|\(1\s*-\s*\w+(?:\.e)?\)|1\s*\+\s*\w+(?:\.e)?\s*\*\s*Math\.cos", scripts):
            out.append("The orbits ignore their eccentricity (drawn or started as circles). Draw each orbit as an ellipse with b = a*sqrt(1 - e*e) and the star at a focus, and start each body at perihelion r = a(1 - e).")
    fixed = re.search(r"(?:const|let|var)\s+(\w*dt\w*|step\w*|h)\s*=\s*(0?\.\d+|\d+(?:\.\d+)?e-\d+)\s*;", scripts, re.I)
    if fixed and re.search(r"requestAnimationFrame", scripts) and re.search(r"\b\w+\s*\+=\s*" + re.escape(fixed.group(1)) + r"\b", scripts) \
            and not re.search(r"performance\.now|Date\.now|getDelta|getElapsedTime|\.timeStamp|\bfunction\s+\w+\s*\(\s*\w+\s*\)[^{]*\{[^}]*\b(?:ts|time|now|timestamp|t_?ms)\b", scripts):
        out.append(f"The loop advances one fixed step ({fixed.group(1)} = {fixed.group(2)}) per animation frame, so simulated time runs at frame-rate speed, not real time. "
                   "Accumulate wall-clock time from performance.now() (times a speed factor, capped per frame) and run as many fixed substeps as fit.")
    hill = re.search(r"(?:const|let|var)\s+(\w+)\s*=\s*[\w.]+\s*\*\s*(?:Math\.cbrt\(|Math\.pow\()\s*\(?\s*\w+\s*/\s*\(?\s*3", scripts)
    if hill and re.search(r"lagrange|\bL[1-5]\b", lt + scripts):
        v = re.escape(hill.group(1))
        if not re.search(r"[\w.]+\s*-\s*" + v + r"\b|\b" + v + r"\s*-\s*[\w.]+", scripts) or re.search(r"Vector3\(\s*" + v + r"\s*,|\[\s*" + v + r"\s*,|x\s*:\s*" + v + r"\s*[,}]", scripts):
            out.append(f"{hill.group(1)} is the Hill-sphere distance, measured from the smaller body, but it is used as a position from the larger one. Place L1 at (separation - r) and L2 at (separation + r) from the primary, and label each distance with the body it is measured from.")
    return (earth_orbit_sim_issues(user_text, scripts) + out)[:3]


def earth_orbit_sim_issues(user_text: str, scripts: str) -> List[str]:
    """A LEO view drawn at true kilometres fills the canvas, crawls in real time, and often skips the trail."""
    if not _wants_earth_sat_sim((user_text or "").lower()):
        return []
    src = scripts or ""
    out: List[str] = []
    if not re.search(r"\btrail\b", src, re.I):
        out.append("No orbital trail is drawn. Keep an array of recent screen points, push one per frame (cap about 400), and stroke it before the satellite. Start the array empty.")
    if re.search(r"\b(?:6371|6378)\b", src) and not re.search(r"0\.16\s*\*\s*Math\.min|earthR\s*=\s*[^;\n]{0,48}Math\.min", src):
        out.append("Earth is drawn at true kilometres, so it fills the view and a 400 km orbit sits on the limb. Draw Earth at about 0.16 * min(W, H) and exaggerate altitude so 400 km is clearly outside the limb.")
    if not re.search(r"\b(?:warp|WARP|timeScale|time_scale)\b", src):
        out.append("The satellite moves in real time, so a LEO orbit barely advances. At warp 1, complete one orbit of about 92 minutes in about 15 real seconds.")
    return out


def sim_hud_trail_issues(html_src: str) -> List[str]:
    """Physics canvas sims: trails must not be seeded at the origin (blocking issue)."""
    if "getcontext" not in html_src.lower() or len(_SIM_PHYSICS_RE.findall(html_src)) < 2:
        return []
    out = []
    if re.search(r"(?:trail\w*|prev\w*|last\w*)\s*(?:=|\.push\()\s*\[?\s*(?:\[\s*0\s*,\s*0\s*\]|\{\s*x\s*:\s*0\s*,\s*y\s*:\s*0\s*\})", html_src, re.I):
        out.append("A trail or previous point is seeded at (0, 0), which draws a stray line from the corner: start trails empty and draw only from a valid previous point.")
    return out


def _harness_plan(user_text: str) -> Dict[str, Any]:
    """Longer headless runs for chaos and races. A short default still samples t < 200 ms and t > 600 ms."""
    lt = (user_text or "").lower()
    if re.search(r"\bdouble pendulums?\b", lt) or (re.search(r"\bpendulum\b", lt) and _wants_two_pendulums(lt)):
        return {"frames": 500, "clickFirst": False}
    if re.search(r"brachistochrone|\bcycloid\b|\bbeads?\b", lt) and re.search(r"\brace\b|\bcurve", lt):
        return {"frames": 180, "clickFirst": True, "warmup": 3}
    return {"frames": 54, "clickFirst": False, "warmup": 0}


def _node_runtime_check(html_src: str, user_text: str = "") -> Optional[Dict[str, Any]]:
    """Run inline scripts in node against a permissive fake DOM; None when node is unavailable.
    A timeout is a node result so a 2D page does not fall through to Playwright."""
    node = shutil.which("node")
    if not node:
        return None
    scripts = [s for s in re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*type=[\"'](?:module|importmap|text/(?!javascript))[^\"']*[\"'])[^>]*>([\s\S]*?)</script>", html_src, re.I) if s.strip()]
    if not scripts:
        return {"errors": [], "draws": -1, "engine": "node"}
    import tempfile
    ids = re.findall(r"\bid=[\"']([^\"']+)[\"']", html_src)
    plan = _harness_plan(user_text)
    payload = {"scripts": scripts, "ids": ids, "frames": plan["frames"], "clickFirst": plan["clickFirst"], "warmup": plan.get("warmup", 0)}
    with tempfile.TemporaryDirectory() as td:
        hp, sp = os.path.join(td, "h.js"), os.path.join(td, "s.json")
        with open(hp, "w") as fh:
            fh.write(_NODE_HARNESS)
        with open(sp, "w") as fh:
            fh.write(json.dumps(payload))
        flags = ["--experimental-permission", f"--allow-fs-read={td}"] if int((subprocess.run([node, "-p", "process.versions.node.split('.')[0]"], capture_output=True, text=True, timeout=5).stdout or "0").strip() or 0) >= 20 else []

        def _limits():
            try:
                import resource
                resource.setrlimit(resource.RLIMIT_AS, (1536 * 1024 * 1024, 1536 * 1024 * 1024))
                resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
            except Exception:
                pass
        try:
            r = subprocess.run([node, "--max-old-space-size=256", *flags, hp, sp], capture_output=True, text=True, timeout=10,
                               env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")}, cwd=td, preexec_fn=_limits)
            data = json.loads((r.stdout or "").strip() or "{}")
            data["engine"] = "node"
            return data if "errors" in data else None
        except subprocess.TimeoutExpired:
            return {"errors": ["Headless check timed out"], "draws": 0, "engine": "node", "trace": []}
        except Exception:
            return None


_HIDE_OVERLAY_CSS = "body *{visibility:hidden !important;transition:none !important} canvas{visibility:visible !important}"


def _canvas_shot(pg) -> Optional[List[int]]:
    """Grayscale 320x228 sample of what the canvases show, with every overlay hidden. None when the page has no large canvas."""
    from PIL import Image  # type: ignore
    import io as _io
    if not pg.evaluate("() => [...document.querySelectorAll('canvas')].some(c => c.getBoundingClientRect().width * c.getBoundingClientRect().height > 20000)"):
        return None
    h = pg.evaluate("""(css) => { const s = document.createElement('style'); s.id = '__dd_hide'; s.textContent = css; document.head.appendChild(s); return 1; }""", _HIDE_OVERLAY_CSS)
    try:
        png = pg.screenshot(type="png")
    finally:
        pg.evaluate("() => { const s = document.getElementById('__dd_hide'); if (s) s.remove(); }")
    im = Image.open(_io.BytesIO(png)).convert("L").resize((320, 228))
    return list(im.getdata()) if h else None


def _shot_diff(a: List[int], b: List[int]) -> float:
    return sum(1 for x, y in zip(a, b) if abs(x - y) > 14) / max(1, len(a))


def _visual_probe(pg) -> Dict[str, Any]:
    """After the page settles: the share of canvas pixels that differ from the background (a black or empty scene is ~0), and the
    buttons whose click changes neither the DOM nor the picture beyond what the running animation already changes."""
    out: Dict[str, Any] = {"content": None, "dead": []}
    try:
        s0 = _canvas_shot(pg)
        if s0 is None:
            return out
        bg = max(set(s0), key=s0.count)
        out["content"] = sum(1 for x in s0 if abs(x - bg) > 18) / len(s0)
        if out["content"] < 0.0015:
            return out
        n = pg.evaluate("() => document.querySelectorAll('button').length")
        pg.wait_for_timeout(250)
        s1 = _canvas_shot(pg)
        base = _shot_diff(s0, s1)
        pg.evaluate("""() => { window.__ddSeen = new Set(); window.__ddNew = 0; window.__ddBase = true;
          new MutationObserver(ms => { for (const m of ms) { if (m.type === 'attributes' && m.attributeName === 'style' && m.target.tagName === 'CANVAS') continue;
            const n = m.type === 'characterData' ? m.target.parentNode : m.target; if (window.__ddBase) window.__ddSeen.add(n); else if (!window.__ddSeen.has(n)) window.__ddNew++; } })
          .observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true}); }""")
        pg.wait_for_timeout(400)
        pg.evaluate("() => { window.__ddBase = false; }")
        prev = _canvas_shot(pg) or s1
        for i in range(min(n, 8)):
            label = pg.evaluate("(i) => { const b = document.querySelectorAll('button')[i]; if (!b || b.disabled || !b.offsetParent) return null; return (b.innerText || b.title || '').trim().slice(0, 30) || '(unnamed)'; }", i)
            if label is None or re.search(r"pause|stop|reset|clear|hide|full ?screen|close|help|info", label, re.I):
                continue
            pg.evaluate("() => { window.__ddNew = 0; }")
            pg.evaluate("(i) => { try { document.querySelectorAll('button')[i].click(); } catch (e) {} }", i)
            pg.wait_for_timeout(300)
            cur = _canvas_shot(pg)
            mut = pg.evaluate("() => window.__ddNew")
            d = _shot_diff(prev, cur) if cur and prev else 1.0
            if not mut and d <= base * 1.5 + 0.0008:
                out["dead"].append(label)
            prev = cur
    except Exception as e:
        print(f"[render] visual probe skipped: {type(e).__name__}", flush=True)
    return out


_THREE_PROBE = ("export * from '{u}'; import * as T from '{u}'; "
                "class WebGLRenderer extends T.WebGLRenderer {{ constructor(...a) {{ super(...a); const _r = this.render.bind(this); "
                "this.render = (s, c) => {{ window.__ddScene = s; window.__ddCam = c; return _r(s, c); }}; }} }} export {{ WebGLRenderer }};")


def _three_probe_html(html_src: str) -> str:
    """Point the page's importmap entry for three at a data: module that re-exports it and records the scene and camera on each render."""
    m = re.search(r'("three"\s*:\s*")(https://[^"]+three(?:\.module)?\.(?:min\.)?js)(")', html_src)
    if not m:
        return html_src
    import base64 as _b64
    mod = "data:text/javascript;base64," + _b64.b64encode(_THREE_PROBE.format(u=m.group(2)).encode()).decode()
    return html_src[:m.start()] + m.group(1) + mod + m.group(3) + html_src[m.end():]


_THREE_FRAMING_JS = """() => { const s = window.__ddScene, c = window.__ddCam; if (!s || !c || !c.projectionMatrix) return null;
  c.updateMatrixWorld(); const objs = []; s.traverseVisible(o => { if ((o.isMesh || o.isSprite || o.isPoints) && o.geometry) objs.push(o); });
  let inView = 0, total = 0, huge = 0, tiny = 0, hidden = 0; const h = 640; const vis = [], bodies = [];
  for (const o of objs) { if (o.isPoints && o.geometry.attributes && o.geometry.attributes.position && o.geometry.attributes.position.count > 200) continue;
    if (!o.geometry.boundingSphere) o.geometry.computeBoundingSphere(); const bs = o.geometry.boundingSphere; if (!bs) continue;
    const p = bs.center.clone().applyMatrix4(o.matrixWorld); const sc = o.getWorldScale(p.clone()); const rad = bs.radius * Math.max(sc.x, sc.y, sc.z);
    if (rad > 1e6 * Math.max(1, p.length()) || (o.material && o.material.side === 1)) continue;
    total++; const d = p.distanceTo(c.position); const v = p.clone().project(c);
    const inside = v.z > -1 && v.z < 1 && Math.abs(v.x) <= 1.05 && Math.abs(v.y) <= 1.05; if (inside) inView++;
    const fov = (c.fov || 50) * Math.PI / 180; const px = c.isPerspectiveCamera ? rad / Math.max(1e-9, d * Math.tan(fov / 2)) * h / 2 : 10;
    if (inside && px > h * 0.45) huge++; if (inside && px < 1.0) tiny++;
    const isOcc = /Sphere|Box|Icosahedron|Dodecahedron|Octahedron|Capsule/.test(o.geometry.type || '');
    if (isOcc && !o.isSprite) bodies.push({inside, far: p.length()});
    if (inside) vis.push({x: v.x * h / 2, y: v.y * h / 2, r: px, d: d, rad: rad, sprite: !!o.isSprite, occ: /Sphere|Box|Icosahedron|Dodecahedron|Octahedron|Capsule/.test(o.geometry.type || '') && !(o.material && (o.material.transparent && o.material.opacity < 0.6 || o.material.wireframe))}); }
  for (const a of vis) { if (a.sprite) continue; if (vis.some(b => b !== a && b.occ && b.r > 2 * a.r && Math.hypot(a.x - b.x, a.y - b.y) < b.r * 0.9 && a.d > b.d - b.rad)) hidden++; }
  const inMax = Math.max(0, ...bodies.filter(b => b.inside).map(b => b.far));
  const strays = bodies.filter(b => !b.inside && inMax > 0 && b.far > 3 * inMax).length;
  return {total, inView, huge, tiny, hidden, strays, meshes: vis.filter(x => !x.sprite).length}; }"""


_SPAWN_JS = """(i) => { const s = window.__ddScene; if (!s) return null; s.updateMatrixWorld(true); const before = new Set(); s.traverse(o => before.add(o.uuid));
  const pre = []; s.traverse(o => { if ((o.isMesh || o.isSprite) && o.geometry) { if (!o.geometry.boundingSphere) o.geometry.computeBoundingSphere();
    const p = o.getWorldPosition(o.position.clone()); const sc = o.getWorldScale(o.position.clone());
    pre.push({p, r: (o.geometry.boundingSphere ? o.geometry.boundingSphere.radius : 0) * Math.max(sc.x, sc.y, sc.z), sprite: !!o.isSprite}); } });
  try { document.querySelectorAll('button')[i].click(); } catch (e) { return null; }
  return new Promise(res => setTimeout(() => { s.updateMatrixWorld(true); const made = []; s.traverse(o => { if (!before.has(o.uuid) && (o.isMesh || o.isSprite)) made.push(o.getWorldPosition(o.position.clone())); });
    if (!made.length) return res({made: 0});
    let span = 0; for (const a of pre) span = Math.max(span, a.p.length());
    const solid = pre.filter(a => !a.sprite && !pre.some(c => c !== a && !c.sprite && c.r < 0.7 * a.r && c.p.distanceTo(a.p) < 0.1 * a.r + 1e-6));
    const big = Math.max(...solid.map(a => a.r), 0);
    const m = made[0]; let best = null;
    for (const a of pre) { const d = a.p.distanceTo(m); if (!best || d < best.d) best = {d, r: a.r, sprite: a.sprite}; }
    const bigs = solid.filter(a => a.r >= 0.6 * big);
    const markers = pre.filter(a => !bigs.includes(a) && a.r < 0.25 * span && bigs.every(g => g.p.distanceTo(a.p) > 1.5 * g.r + 0.01 * span));
    const markerNear = !markers.length || made.some(q => markers.some(a => a.p.distanceTo(q) < 0.04 * span));
    res({made: made.length, markerNear, nearBig: !!best && !best.sprite && best.r >= 0.6 * big && best.d < best.r * 3, pos: [m.x, m.y, m.z].map(v => +v.toFixed(2))}); }, 60)); }"""


def _spawn_probe(pg) -> List[str]:
    """Click each button whose label names a point (L1, A, target 2, ...) and check that the object it spawns appears at a marker, not at a body or elsewhere."""
    bad: List[str] = []
    try:
        labels = pg.evaluate("() => [...document.querySelectorAll('button')].map(b => (b.innerText || '').trim().slice(0, 30))")
        positions = []
        for i, lab in enumerate(labels[:12]):
            if not re.search(r"\b(?:drop|spawn|place|launch|release|add)\b", lab, re.I) or not re.search(r"\bL[1-5]\b|\bpoint\b|\bat\b", lab, re.I):
                continue
            r = pg.evaluate(_SPAWN_JS, i)
            if not r or not r.get("made"):
                continue
            positions.append(tuple(r["pos"]))
            if not r.get("markerNear"):
                bad.append(f"'{lab}' spawns its object at {tuple(r['pos'])}" + (", next to a large body" if r.get("nearBig") else "") + ", not at the matching marker")
        if len(positions) >= 3 and len(set(positions)) == 1:
            bad.append("every drop button spawns at the same position")
    except Exception as e:
        print(f"[render] spawn probe skipped: {type(e).__name__}", flush=True)
    return bad[:3]


def _playwright_runtime_check(html_src: str, facts: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Real headless Chromium when Playwright is installed; network limited to well-known script CDNs."""
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except Exception:
        return None
    errors: List[str] = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(args=["--no-sandbox"] if os.geteuid() == 0 else [])
            try:
                pg = b.new_page(viewport={"width": 900, "height": 640})
                pg.route("**/*", lambda route: route.continue_() if (route.request.url.startswith(("data:", "about:", "blob:")) or any(h in route.request.url.split("/")[2] for h in _RENDER_CDN_ALLOW if "//" in route.request.url)) else route.abort())
                pg.on("pageerror", lambda e: errors.append(str(e).split("\n")[0][:240]))
                pg.on("console", lambda m: m.type == "error" and not re.search(r"Failed to load resource|net::ERR", m.text) and errors.append("console.error: " + m.text[:200]))
                pg.set_content(_three_probe_html(html_src), wait_until="load", timeout=6000)
                pg.wait_for_timeout(2200)
                try:
                    framing = pg.evaluate(_THREE_FRAMING_JS)
                except Exception:
                    framing = None
                spawn = _spawn_probe(pg) if framing else []
                if spawn:
                    pg.set_content(_three_probe_html(html_src), wait_until="load", timeout=6000)
                    pg.wait_for_timeout(2200)
                    spawn = _spawn_probe(pg)  # confirm on a fresh load so one timing glitch never triggers a repair
                visual = _visual_probe(pg)
                readout = []
                if facts:
                    if facts.get("kind") == "station":
                        pg.wait_for_timeout(int(min(8.0, 2 * facts["t_hit"] + 1.5) * 1000))
                    hud_text = re.sub(r"[ \t]*\n+[ \t]*", " ", pg.evaluate("() => document.body ? document.body.innerText : ''"))
                    readout = [x.replace("The reply says", "It shows") for x in physics_fact_mismatches(hud_text, facts)]
                    if facts.get("kind") == "station":
                        readout += station_readout_issues(hud_text, facts)
                # Exercise the controls: nudge every slider and number input, fire a resize, then let frames run.
                pg.evaluate("""() => { const fire = (el, t) => { try { el.dispatchEvent(new Event(t, {bubbles: true})); } catch (e) {} };
                  for (const r of document.querySelectorAll('input[type=range], input[type=number]')) { try { const v = parseFloat(r.value || '0'); const st = parseFloat(r.step) || 1; const mx = r.max !== '' ? parseFloat(r.max) : v + st; r.value = String(Math.min(mx, v + st)); } catch (e) {} fire(r, 'input'); fire(r, 'change'); }
                  for (const b of [...document.querySelectorAll('button')].slice(8, 12)) { try { b.click(); } catch (e) {} }
                  window.dispatchEvent(new Event('resize')); }""")
                pg.wait_for_timeout(700)
                stats = pg.evaluate("""() => { const cs=[...document.querySelectorAll('canvas')]; let painted=0, total=0;
                  for (const c of cs) { if (c.width*c.height < 400) continue; total++;
                    try { const g=c.getContext('2d'); if (!g) { painted++; continue; }
                      const d=g.getImageData(0,0,c.width,c.height).data; const s=[]; for (let i=0;i<d.length;i+=4*Math.max(1,Math.floor(d.length/4/4000))) s.push(d[i]+','+d[i+1]+','+d[i+2]+','+d[i+3]);
                      if (new Set(s).size > 1) painted++; } catch(e) { painted++; } }
                  return {canvases: total, painted, text: (document.body ? document.body.innerText.length : 0), nodes: document.querySelectorAll('body *').length}; }""")
            finally:
                b.close()
        return {"errors": list(dict.fromkeys(errors))[:6], "draws": stats.get("painted", 0) if stats.get("canvases") else -1, "canvases": stats.get("canvases", 0),
                "body_nodes": stats.get("nodes", 0), "engine": "playwright", "content_frac": visual.get("content"), "dead_buttons": visual.get("dead", []),
                "framing": framing, "readout": readout, "spawn": spawn}
    except Exception:
        return None


def render_check_html(html_src: str, runtime: bool = True, facts: Optional[Dict[str, Any]] = None, user_text: str = "") -> Dict[str, Any]:
    """{'ok', 'issues', 'engine'}: static checks, then a runtime check.
    A 2D canvas uses the node harness first; a conclusive node result skips Playwright. WebGL and Three.js still use Playwright.
    A blank canvas, a scene that does not move, or geometry off the canvas is a failure."""
    issues = _static_html_check(html_src)
    engine = "static"
    if runtime and REVIEW_RENDER_CHECK and not issues:
        res = None
        uses_gl = bool(re.search(r"getContext\(\s*[\"'](?:webgl|webgl2|experimental-webgl)|THREE\.", html_src))
        if not uses_gl and REVIEW_RENDER_ENGINE in ("auto", "node"):
            res = _node_runtime_check(html_src, user_text)
        # 2D canvas never falls through to Playwright. Only WebGL and Three.js use that browser.
        if res is None and uses_gl and REVIEW_RENDER_ENGINE in ("auto", "playwright"):
            res = _playwright_runtime_check(html_src, facts)
        if res is not None:
            engine = res.get("engine", engine)
            issues += [f"Runtime error: {e}" for e in res.get("errors", [])]
            uses_canvas = bool(re.search(r"<canvas\b|createElement\(\s*[\"']canvas", html_src, re.I))
            if uses_canvas and not uses_gl and res.get("draws") == 0 and not res.get("errors"):
                issues.append("Blank canvas: nothing is drawn after the page loads (the animation loop never draws or never starts).")
            elif res.get("content_frac") is not None and res["content_frac"] < 0.0015 and not res.get("errors"):
                issues.append("The scene renders almost empty after 2 seconds (a black or blank view): the objects are too small or outside the camera view. "
                              "Use scaled units (largest span about 100 to 200 units), give every body and marker a radius of at least 2 to 3% of that span (exaggerated, not true scale), "
                              "and place the camera at 1.5 to 2 times the span from the centre, looking at it, so the whole system is framed on load.")
            fr = res.get("framing") or {}
            if fr.get("total", 0) >= 2 and not res.get("errors"):
                if fr["inView"] < fr["total"] * 0.6:
                    issues.append(f"The opening camera shows only {fr['inView']} of {fr['total']} scene objects: move the camera back (about 1.5 to 2 times the scene span) and aim it at the centre so everything is framed on load.")
                elif fr.get("huge"):
                    issues.append("The opening camera is too close: one object fills most of the view and hides the rest. Place the camera about 1.5 to 2 times the scene span from the centre.")
                elif fr.get("strays"):
                    issues.append(f"{fr['strays']} bodies sit far outside the view, many times farther out than everything else (a unit or scale-factor error in their positions). "
                                  "Convert every position with the same scale factor so all bodies appear in the opening view.")
                elif fr.get("hidden", 0) >= 3 and fr["hidden"] >= 0.25 * max(1, fr.get("meshes", 0)):
                    issues.append(f"{fr['hidden']} scene objects sit inside or behind a larger body, so they cannot be seen (often positions left in dimensionless or km units "
                                  "while the bodies use scene units). Convert every position with the same scale factor.")
                elif fr.get("tiny", 0) > fr["total"] * 0.5:
                    issues.append("Most scene objects are smaller than a pixel from the opening camera: exaggerate their radii (2 to 3% of the scene span) or move the camera closer.")
            if res.get("spawn"):
                issues.append("Spawned objects do not appear at their markers: " + "; ".join(res["spawn"]) + ". Spawn each object at exactly the scene position used for "
                              "its marker (one shared position table, same scale factor and axis mapping), then integrate from there.")
            for x in res.get("readout") or []:
                issues.append("The running simulation's own readout is wrong: " + x + " Fix the initial conditions and the physics so the simulated result matches.")
            if res.get("dead_buttons"):
                issues.append("Clicking these buttons changes nothing visible: " + ", ".join(res["dead_buttons"][:5]) + ". Each click must change the scene at once "
                              "(add a visible object, move it, or update a readout).")
            issues = sim_trace_issues(user_text, res.get("trace") or []) + issues
            if res.get("drawsBeforeClick") == 0 and re.search(r"\b(?:race|brachistochrone|cycloid|beads?)\b", user_text or "", re.I):
                issues.append("The canvas stays blank until Race is pressed. Draw every curve on the first frame, before any click, with the finish lower than the start.")
    return {"ok": not issues, "issues": issues[:6], "engine": engine, "warnings": sim_hud_warnings(html_src)}


THREE_PIN = "0.169.0"
THREE_IMPORTMAP = ('<script type="importmap">{"imports": {"three": "https://cdn.jsdelivr.net/npm/three@' + THREE_PIN + '/build/three.module.js", '
                   '"three/addons/": "https://cdn.jsdelivr.net/npm/three@' + THREE_PIN + '/examples/jsm/"}}</script>')


def add_three_importmap(reply: str, html_src: str) -> str:
    """Deterministic fix: a module script that imports bare 'three' or 'three/addons/...' needs an importmap, or the browser cannot
    resolve it. When the page (or a separate JS block it loads) uses such imports and has no importmap, insert a pinned jsdelivr map."""
    if not html_src or re.search(r"<script[^>]*type=[\"']importmap", html_src, re.I):
        return html_src
    code = html_src + "\n" + "\n".join(re.findall(r"```(?:js|javascript|mjs)\s*\n([\s\S]*?)```", reply or "", re.I))
    if not re.search(r"""(?:\bfrom\s*|\bimport\s*\(?\s*)["'](?:three(?:/addons/[^"']*|/examples/jsm/[^"']*)?|[^"']*/examples/jsm/[^"']*)["']""", code):
        return html_src
    ver = re.search(r"three@(\d+\.\d+\.\d+)", code)
    imap = THREE_IMPORTMAP.replace("three@" + THREE_PIN, "three@" + ver.group(1)) if ver else THREE_IMPORTMAP
    m = re.search(r"<head[^>]*>", html_src, re.I) or re.search(r"<html[^>]*>", html_src, re.I)
    first_module = re.search(r"<script[^>]*type=[\"']module", html_src, re.I)
    if m and (not first_module or m.end() < first_module.start()):
        return html_src[:m.end()] + "\n" + imap + html_src[m.end():]
    if first_module:
        return html_src[:first_module.start()] + imap + "\n" + html_src[first_module.start():]
    return imap + "\n" + html_src


def inline_local_scripts(reply: str, html_src: str) -> Tuple[str, List[str]]:
    """When the page loads a local script file (src="main.js") that the reply gives as a separate code block, return the page with that
    code inlined for checking, plus an issue so the repair makes the artifact a single file the preview can run."""
    issues: List[str] = []
    js_blocks = re.findall(r"```(?:js|javascript|mjs)\s*\n([\s\S]*?)```", reply or "", re.I)
    out = html_src
    for m in re.finditer(r"<script\b([^>]*)\bsrc=[\"'](?!https?:|//)([^\"']+\.m?js)[\"']([^>]*)>\s*</script>", html_src, re.I):
        name = m.group(2)
        code = next((b for b in js_blocks if name.split("/")[-1].split(".")[0].lower() in b[:200].lower()), js_blocks[0] if js_blocks else None)
        issues.append(f"The page loads {name}, which the preview cannot fetch: put that script inline in the HTML file so it is one self-contained file.")
        if code:
            attrs = re.sub(r"\bsrc=[\"'][^\"']+[\"']", "", m.group(1) + m.group(3))
            out = out.replace(m.group(0), f"<script{attrs}>\n{code}\n</script>", 1)
    return out, issues[:2]


def _replace_html_artifact(reply: str, old_html: str, new_html: str) -> str:
    return reply.replace(old_html, new_html, 1) if old_html in reply else reply


def apply_repaired_html_to_reply(reply: str, new_html: str) -> str:
    """Put the repaired HTML file into the stored assistant reply, keeping the surrounding prose."""
    html = (new_html or "").strip()
    if not html:
        return reply or ""
    art = _extract_html_artifact(reply or "")
    if art:
        return _replace_html_artifact(reply, art, html)
    if re.search(r"<(?:html|body|script|canvas|svg)\b", html, re.I):
        return ((reply or "").rstrip() + "\n\n```html\n" + html + "\n```").lstrip()
    return reply or ""


# Test hook: when DAEDALUS_RENDER_TEST_INJECT=1 (never set in production), POST /dev/inject-render lets a local test
# substitute a known-broken artifact into the repair step's input for one conversation, so the repair path runs on real model calls.
RENDER_TEST_INJECT: Dict[int, str] = {}


def render_and_repair(user_text: str, reply: str, policy: Dict[str, Any], gaps: Optional[List[str]] = None,
                      trace: Optional[List[str]] = None, broken_override: Optional[str] = None, facts_note: str = "") -> Tuple[str, Dict[str, Any]]:
    """Render-check the HTML artifact in a reply and run at most policy['repairs'] patch repairs.
    A repair is kept only when the re-check has fewer issues. Missing checklist items ride along in the same patch request."""
    info: Dict[str, Any] = {"checked": False, "repairs": 0, "issues_before": [], "issues_after": [], "engine": None}
    if not (policy.get("enabled") and REVIEW_RENDER_CHECK):
        return reply, info
    if broken_override:
        reply = reply.replace(_extract_html_artifact(reply) or "\0", broken_override, 1) if _extract_html_artifact(reply) else f"```html\n{broken_override}\n```"
    raced = apply_curve_race_page(reply, user_text)
    if raced != reply:
        reply = raced
        if trace is not None and "Curve Race Page" not in trace:
            trace.append("Curve Race Page")
    art = _extract_html_artifact(reply)
    if not art:
        return reply, info
    canonical_race = "daedalus-curve-race" in art
    mapped = add_three_importmap(reply, art)
    if mapped != art:
        reply, art = _replace_html_artifact(reply, art, mapped), mapped
        if trace is not None:
            trace.append("Three.js Importmap Added")
    full, split_issues = inline_local_scripts(reply, art)
    facts = physics_facts(user_text) if facts_note else None
    res = render_check_html(art, runtime=policy.get("runtime", True), facts=facts, user_text=user_text)
    extra = sim_static_issues(user_text, full) + split_issues + physics_sanity_issues(user_text, full)
    if extra:
        merged = []
        for item in extra + res["issues"]:
            if item not in merged:
                merged.append(item)
        res = {**res, "ok": False, "issues": merged[:6]}
    info.update(checked=True, engine=res["engine"], issues_before=res["issues"], issues_after=res["issues"])
    pending_gaps = list(gaps or [])
    t_deadline = time.monotonic() + float(policy.get("repair_budget_s", 12.0))
    for attempt in range(min(2, policy.get("repairs", 0))):
        if res["ok"] or canonical_race or time.monotonic() > t_deadline:
            break
        reason = " ".join(res["issues"])
        if facts_note:
            reason += " Use these verified values: " + facts_note[:1800]
        if pending_gaps:
            reason += (" " if reason else "") + "The app is also missing these requested features: " + "; ".join(pending_gaps[:6]) + ". Add them."
        patched = run_patch_heal_pass(user_text, reply, reason.strip(), strict=False, strong=attempt > 0)
        info["repairs"] += 1
        if not patched:
            continue
        new_art = _extract_html_artifact(patched)
        if not new_art:
            continue
        fixed_art = add_three_importmap(patched, new_art)
        if fixed_art != new_art:
            patched, new_art = _replace_html_artifact(patched, new_art, fixed_art), fixed_art
        new_res = render_check_html(new_art, runtime=policy.get("runtime", True), facts=facts, user_text=user_text)
        new_full, new_split = inline_local_scripts(patched, new_art)
        new_extra = sim_static_issues(user_text, new_full) + new_split + physics_sanity_issues(user_text, new_full)
        if new_extra:
            merged = []
            for item in new_extra + new_res["issues"]:
                if item not in merged:
                    merged.append(item)
            new_res = {**new_res, "ok": False, "issues": merged[:6]}
        new_gaps = checklist_gaps(pending_gaps, new_art) if pending_gaps else []
        new_rt = sum(1 for x in new_res["issues"] if x.startswith("Runtime error"))
        old_rt = sum(1 for x in res["issues"] if x.startswith("Runtime error"))
        if (len(new_res["issues"]) + len(new_gaps) < len(res["issues"]) + len(pending_gaps) and len(new_res["issues"]) <= len(res["issues"])
                and new_rt <= old_rt):
            reply, res, pending_gaps = patched, new_res, new_gaps
            if trace is not None:
                trace.append("Render Repair Pass")
    info["issues_after"] = res["issues"]
    info["warnings"] = res.get("warnings", [])
    info["gaps_after"] = pending_gaps
    if trace is not None and info["checked"]:
        trace.append("Render Check Passed" if res["ok"] else "Render Check Issues")
    return reply, info


# --- Math and live-data checks (deterministic first) ------------------------
SANDBOX_DERIVATION_NOTE = ("Use the verified values above only to check your arithmetic. Answer each requested part in its own labelled section, "
                           "in order, with the actual working that derives its result (not a restatement of a known value), then box that part's result. "
                           "For a chord or straight tunnel in a uniform sphere, half-chord length is R*sin(theta/2) and max depth is the sagitta R*(1-cos(theta/2)), "
                           "with theta the central angle between the endpoints. Do not attach R*(1-cos(theta)) or the label R*sin(theta) to a half-angle number. "
                           "The period is the same for every chord, omega = sqrt(g/R), and max speed is omega times the half-chord.")


def unlabelled_parts(user_text: str, reply: str) -> List[str]:
    """Requested part labels that never start a line of the reply."""
    parts = requested_parts(user_text)
    if len(parts) < 2:
        return []
    prose = re.sub(r"```[\s\S]*?```", "", reply or "")
    return [l for l, _ in parts if not re.search(r"(?m)^[ \t>*#•-]*(?:\*\*)?(?:part[ \t]+)?\(?" + re.escape(l) + r"[).:]", prose, re.I)]


def underived_parts(user_text: str, reply: str) -> List[str]:
    """Labels of requested parts whose section in the reply has fewer than two working lines (an '=' or implication) besides the boxed result."""
    parts = requested_parts(user_text)
    if len(parts) < 2:
        return []
    prose = re.sub(r"```[\s\S]*?```", "", reply or "")
    found = []
    for l, _ in parts:
        m = re.search(r"(?m)^[ \t>*#•-]*(?:\*\*)?(?:part[ \t]+)?\(?" + re.escape(l) + r"[).:][^\n]*", prose, re.I)
        if m:
            found.append((m.start(), l))
    found.sort()
    out = []
    for k, (i, l) in enumerate(found):
        seg = prose[i:(found[k + 1][0] if k + 1 < len(found) else len(prose))]
        work = [ln for ln in seg.splitlines() if re.search(r"=|\\Rightarrow|\\implies|\\approx|⟹", ln) and not re.search(r"\\boxed\{|\*\*\[ ", ln)]
        if len(work) < 2:
            out.append(l)
    return out


def math_answer_issues(user_text: str, reply: str) -> List[str]:
    """Boxed-answer and derivation checks for math prompts that ask for them."""
    low = (user_text or "").lower()
    prose = re.sub(r"```[\s\S]*?```", "", reply or "")
    issues = []
    boxes = len(re.findall(r"\\boxed\{|\*\*\[ ", prose))
    parts = requested_parts(user_text)
    if re.search(r"\bbox(?:ed)?\b", low):
        need = len(parts) if parts else 1
        if boxes < need:
            issues.append(f"Box every final answer: {need} requested, {boxes} boxed.")
    absent = unlabelled_parts(user_text, reply)
    if absent:
        issues.append("Parts " + ", ".join(f"({l})" for l in absent) + " have no section of their own (missing or merged into another part): give every part its own labelled section and its own box.")
    if re.search(r"\b(?:derive|derived|derivation|show (?:your |the )?(?:work|steps)|step[- ]by[- ]step|prove)\b", low):
        steps = len(re.findall(r"(?m)^.*(?:=|\\Rightarrow|⟹|\\implies).*$", prose))
        bare = underived_parts(user_text, reply)
        if steps < max(2, len(parts)):
            issues.append("Show the derivation: each result needs its working steps, not only the final value.")
        elif bare:
            issues.append("Parts " + ", ".join(f"({l})" for l in bare) + " only restate the known result: show the working that derives each one before its box.")
    return issues


def math_review_pass(user_text: str, raw: str, messages: List[dict], temperature: float, max_out: int) -> Optional[str]:
    """One low-effort rewrite when math_answer_issues finds missing boxes or derivations; kept only if it has fewer issues."""
    issues = math_answer_issues(user_text, raw)
    if not issues:
        return None
    labels = [l for l, _ in requested_parts(user_text)]
    if labels:
        issues = issues + ["Answer every part in its own section labelled " + ", ".join(f"({l})" for l in labels) + ", in order, each ending with its own box."]
    fixed = call_llm_with_failover(
        MODEL_PAID,
        messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": "Rewrite your full answer fixing only these problems: " + " ".join(issues) + " Keep every correct value unchanged. No preamble."}],
        temperature, min(max_out, 3072), False, "low",
    )
    if fixed and re.search(r"\bbox (?:all|each|every|both)\b", (user_text or "").lower()):
        fixed = box_missing_items(fixed)
    if fixed and len(fixed) >= 0.6 * len(raw) and len(math_answer_issues(user_text, fixed)) < len(math_answer_issues(user_text, raw)):
        return fixed
    return None


def strip_empty_links(text: str) -> str:
    """Markdown links with no target render as dead links: drop all-caps source tags like [LIVE TELEMETRY]() and keep other labels as text."""
    parts = re.split(r"(```[\s\S]*?```)", text or "")
    fix = lambda m: "" if re.fullmatch(r"[A-Z0-9 _\-]+", m.group(2)) else m.group(1) + m.group(2)
    return "".join(p if p.startswith("```") else re.sub(r"([ \t]?)\[([^\]\n]{1,60})\]\(\s*\)", fix, p) for p in parts)


def live_data_issues(reply: str, live_context: str, cited: int) -> List[str]:
    issues = []
    if live_context and cited == 0 and not re.search(r"https?://", reply or "") and re.search(r"https?://", live_context):
        issues.append("Live data was used but no source link is shown.")
    return issues


def extract_memory_notes_fast(user_text: str) -> Tuple[Optional[str], Optional[str]]:
    u_note, c_note = None, None
    m_u = re.search(r"\b(?:i am a|i'm a|i live in|my background is|about me:)\s+([^\.!\?\n]{3,60})", user_text, flags=re.I)
    if m_u:
        u_note = m_u.group(0).strip()[:80]
    m_c = re.search(r"\b(?:remember that|remember our|for this project|in this chat|codename is|mission is)\s+([^\.!\?\n]{3,80})", user_text, flags=re.I)
    if m_c:
        c_note = m_c.group(0).strip()[:100]
    return u_note, c_note


def conversation_public(c: "Conversation") -> dict:
    return {
        "id": c.id,
        "title": c.title,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        "folder": (getattr(c, "folder", None) or "") or None,
        "temporary": bool(getattr(c, "temporary", False)),
    }


def allocate_referral_code(db: Session, user: User) -> str:
    existing = (getattr(user, "referral_code", None) or "").strip()
    if existing:
        return existing
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    for _ in range(24):
        code = "DAED" + "".join(secrets.choice(alphabet) for _ in range(6))
        taken = db.query(User.id).filter(User.referral_code == code).first()
        if taken:
            continue
        user.referral_code = code
        db.commit()
        return code
    user.referral_code = "DAED" + secrets.token_hex(3).upper()
    db.commit()
    return user.referral_code


def grant_plus_days(db: Session, user: User, days: int) -> None:
    """Add Plus time. Free accounts become Plus. Paid plans with an expiry get extra days."""
    now = datetime.now(timezone.utc)
    plan = (user.plan or "free").lower()
    exp = user.plan_expires_at
    if exp is not None and getattr(exp, "tzinfo", None) is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if plan not in _SUBSCRIPTION_PLANS:
        user.plan = "plus"
        user.plan_expires_at = now + timedelta(days=max(1, int(days)))
    elif exp is not None:
        base = exp if exp > now else now
        user.plan_expires_at = base + timedelta(days=max(1, int(days)))
    db.commit()


def apply_referral(db: Session, user: User, code: Optional[str]) -> bool:
    raw = (code or "").strip().upper()
    if not raw or getattr(user, "referred_by_id", None):
        return False
    sponsor = db.query(User).filter(User.referral_code == raw).first()
    if not sponsor or sponsor.id == user.id:
        return False
    user.referred_by_id = sponsor.id
    db.commit()
    grant_plus_days(db, user, REFERRAL_PLUS_DAYS)
    grant_plus_days(db, sponsor, REFERRAL_PLUS_DAYS)
    return True


def _pdf_escape(text: str) -> str:
    return (text or "").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


_PDF_EMOJI = re.compile(
    "["
    "\U0001F100-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FAFF"
    "\U0001FB00-\U0001FBFF"
    "\U00002600-\U000026FF"
    "\U00002700-\U000027BF"
    "\U0000FE00-\U0000FE0F"
    "\U0000200D"
    "\U0001F1E6-\U0001F1FF"
    "]+"
)
_PDF_SMART = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2026": "...", "\u00a0": " ",
    "`": "`",
})


def _pdf_winansi(text: str) -> str:
    t = _PDF_EMOJI.sub("", text or "")
    t = t.translate(_PDF_SMART)
    t = t.replace("\t", "    ")
    return t.encode("cp1252", "replace").decode("cp1252")


def export_role_label(role: str) -> str:
    """One speaker label for markdown and PDF exports."""
    r = (role or "").strip().lower()
    if r in ("user", "human"):
        return "User"
    return "Daedalus"


def export_message_body(message: "Message") -> str:
    """One body formatter for every export format. Assistant text goes through the sanitizer."""
    role = getattr(message, "role", "") or ""
    content = getattr(message, "content", "") or ""
    if role == "user":
        body = strip_computer_use_mark(strip_hidden_ctx_for_ui(content))
    else:
        body = sanitize_response(strip_computer_use_mark(content))
    return (body or "").strip()


def conversation_markdown(title: str, messages: List["Message"]) -> str:
    lines = ["# " + (title or "Chat"), ""]
    for m in messages:
        lines.append("## " + export_role_label(getattr(m, "role", "")))
        lines.append("")
        lines.append(export_message_body(m) or "(empty)")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def conversation_pdf_bytes(title: str, messages: List["Message"]) -> bytes:
    """PDF export: Helvetica + Courier (WinAnsi so backticks stay backticks), emoji stripped."""
    raw = conversation_markdown(title, messages)
    width, height, margin, leading = 612, 792, 50, 14
    max_chars_text, max_chars_code = 92, 86
    wrapped: List[Tuple[str, str]] = []
    in_code = False
    for line in (raw.splitlines() or [""]):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            wrapped.append(("code", _pdf_winansi(line)))
            continue
        safe = _pdf_winansi(line)
        kind = "code" if in_code else "text"
        limit = max_chars_code if in_code else max_chars_text
        if not safe:
            wrapped.append((kind, ""))
            continue
        while len(safe) > limit:
            if in_code:
                wrapped.append((kind, safe[:limit]))
                safe = safe[limit:]
            else:
                cut = safe.rfind(" ", 0, limit)
                if cut < 20:
                    cut = limit
                wrapped.append((kind, safe[:cut]))
                safe = safe[cut:].lstrip()
        wrapped.append((kind, safe))
    usable = max(1, int((height - 2 * margin) / leading))
    pages = [wrapped[i:i + usable] for i in range(0, max(1, len(wrapped)), usable)] or [[("text", "")]]
    bodies: List[bytes] = []
    content_ids: List[int] = []
    page_ids: List[int] = []
    for page in pages:
        cmds = ["BT", f"{leading} TL", f"{margin} {height - margin} Td"]
        font = ""
        for i, (kind, line) in enumerate(page):
            want = "F2" if kind == "code" else "F1"
            size = 9 if kind == "code" else 11
            if want != font:
                cmds.append(f"/{want} {size} Tf")
                font = want
            if i:
                cmds.append("T*")
            cmds.append(f"({_pdf_escape(line)}) Tj")
        cmds.append("ET")
        stream = "\n".join(cmds).encode("latin-1", "replace")
        content_ids.append(len(bodies) + 1)
        bodies.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page_ids.append(len(bodies) + 1)
        bodies.append(b"")
    font_id = len(bodies) + 1
    bodies.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    courier_id = len(bodies) + 1
    bodies.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
    pages_id = len(bodies) + 1
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    bodies.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode())
    catalog_id = len(bodies) + 1
    bodies.append(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode())
    for i, pid in enumerate(page_ids):
        bodies[pid - 1] = (
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {width} {height}] "
            f"/Contents {content_ids[i]} 0 R /Resources << /Font << /F1 {font_id} 0 R /F2 {courier_id} 0 R >> >> >>"
        ).encode()
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, body in enumerate(bodies, start=1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode())
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(bodies) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(f"trailer << /Size {len(bodies) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(out)


def _office_plain_text(filename: str, content: bytes) -> Optional[str]:
    ext = os.path.splitext((filename or "").lower())[1]
    try:
        if ext == ".ipynb":
            data = json.loads(content.decode("utf-8", errors="replace"))
            bits = []
            for cell in (data.get("cells") or [])[:80]:
                src = cell.get("source") or ""
                if isinstance(src, list):
                    src = "".join(src)
                bits.append(str(src))
            return "\n\n".join(bits)[:40000] if bits else None
        if ext == ".rtf":
            text = content.decode("utf-8", errors="replace")
            text = re.sub(r"\\'[0-9a-fA-F]{2}", " ", text)
            text = re.sub(r"\\[a-zA-Z]+-?\d* ?", " ", text)
            text = re.sub(r"[{}]", " ", text)
            return re.sub(r"\s+", " ", text).strip()[:40000] or None
        if ext not in OFFICE_TEXT_EXTENSIONS:
            return None
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = zf.namelist()
            targets = []
            if ext == ".docx":
                targets = ["word/document.xml"]
            elif ext == ".xlsx":
                targets = [n for n in names if n.startswith("xl/sharedStrings") or n.startswith("xl/worksheets/")]
            elif ext == ".pptx":
                targets = [n for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
            else:
                targets = [n for n in names if n.endswith("content.xml")]
            chunks = []
            for name in targets[:30]:
                try:
                    xml = zf.read(name)
                except KeyError:
                    continue
                root = ET.fromstring(xml)
                texts = []
                for node in root.iter():
                    if node.text and node.tag.split("}")[-1] in {"t", "a", "p"}:
                        texts.append(node.text)
                    elif node.text and node.tag.endswith("}t"):
                        texts.append(node.text)
                chunks.append(" ".join(t for t in texts if t))
            blob = "\n".join(c for c in chunks if c).strip()
            return blob[:40000] if blob else None
    except Exception:
        return None


def parse_birthday(value: Optional[str]) -> Optional[date]:
    if not value or not str(value).strip():
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


async def send_verify_email(email_addr: str, token: str) -> bool:
    if not RESEND_API_KEY or not APP_URL:
        return False
    link = f"{APP_URL}/verify-email?token={token}"
    try:
        http = get_shared_http()
        r = await http.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
            json={"from": FROM_EMAIL, "to": [email_addr], "subject": "Verify your AstroVectAI account", "html": f"<p>Welcome to Daedalus.</p><p><a href='{link}'>Verify Email</a></p>"},
            timeout=15.0,
        )
        return r.status_code in (200, 201)
    except Exception:
        return False


RESET_NOTICE = "If an account exists for that email, we sent a reset link."
RESET_TOKEN_TTL = timedelta(hours=1)


def hash_reset_token(token: str) -> str:
    return hashlib.sha256(("reset|" + (token or "")).encode()).hexdigest()


def current_site_banner_message() -> str:
    if SessionLocal is None:
        return ""
    db = SessionLocal()
    try:
        row = db.query(SiteBanner).filter(SiteBanner.id == 1).first()
        if row and row.enabled:
            return (row.message or "").strip()[:500]
        return ""
    except Exception:
        db.rollback()
        return ""
    finally:
        db.close()


async def send_reset_email(email_addr: str, token: str) -> bool:
    if not RESEND_API_KEY or not APP_URL:
        return False
    link = f"{APP_URL}/reset-password?token={token}"
    try:
        http = get_shared_http()
        r = await http.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
            json={"from": FROM_EMAIL, "to": [email_addr], "subject": "Reset your Daedalus password",
                  "html": f"<p>Use this link to choose a new password. It expires in one hour.</p><p><a href='{link}'>Reset password</a></p>"},
            timeout=15.0,
        )
        return r.status_code in (200, 201)
    except Exception:
        return False


def pending_checkout_public(user: "User") -> Optional[Dict[str, Any]]:
    code = getattr(user, "payment_code", None) or ""
    if not code:
        return None
    plan = (user.pending_plan or "").lower()
    is_prorated = "UPG4-" in code
    intro = "PREMI-" in code or "DEVI-" in code
    if plan == "pilot":
        amount = 29.0
    elif plan == "commander":
        amount = 99.0
    elif plan == "plus" or is_prorated:
        amount = 4.0
    elif plan == "dev":
        amount = run4.DEV_INTRO_PRICE if intro else run4.DEV_PRICE
    else:
        amount = run4.PREMIUM_INTRO_PRICE if intro else run4.PREMIUM_PRICE
    clean_tag = CASHAPP_TAG.lstrip("$") if CASHAPP_TAG else ""
    shown = run4.format_money(amount)
    return {
        "code": code,
        "plan": plan,
        "amount": amount,
        "amount_label": shown,
        "intro": intro,
        "cashtag": f"${clean_tag}" if clean_tag else "",
        "cashapp_url": run4.cashapp_url(clean_tag, amount, code),
        "is_prorated_upgrade": is_prorated,
    }


def user_public(user: User, db: Optional[Session] = None) -> dict:
    plan = subscription_plan(user)
    days_left = get_days_left_on_plan(user)
    is_active_plus = plan == "plus" and (days_left is None or days_left > 0)
    intro_on = not bool(getattr(user, "intro_deal_used", False))
    return {
        "email": user.email,
        "display_name": user.display_name,
        "birthday": user.birthday.isoformat() if user.birthday else None,
        "plan": plan,
        "days_left": days_left,
        "upgrade_to_premium_price": 4 if is_active_plus else (4.5 if intro_on else 8),
        "email_verified": bool(user.email_verified),
        "can_images": can_use_uploads(plan),
        "mcp_enabled": mcp_allowed(user),
        "stripe_enabled": stripe_enabled(),
        "default_model": default_model_for_plan(plan),
        "models": list(PUBLIC_MODEL_SLUGS),
        "allowed_models": [s for s in allowed_models_for_plan(plan) if s != "daedalus-speech"],
        "model_required_plan": MODEL_REQUIRED_PLAN,
        "can_switch_models": plan in ("plus", "premium", "dev", "pilot", "commander"),
        "dev_enabled": run4.coding_allowed(user),
        "intro_deal_used": bool(getattr(user, "intro_deal_used", False)),
        "prices": run4.public_plan_prices(user, db),
        "agent_enabled": plan in AGENT_PLAN_CONFIG,
        "agent_model": (AGENT_PLAN_CONFIG.get(plan) or {}).get("model"),
        "reasoning_effort": get_reasoning_effort_for_plan(plan),
        "free_daily_limit": FREE_DAILY_LIMIT,
        "plus_weekly_limit": PLUS_WEEKLY_LIMIT,
        "deep_research_allowed": run5.deep_research_allowed(plan),
        "owner": is_owner(user),
        "welcome_seen": bool(getattr(user, "welcome_seen", False)),
        "pending_checkout": pending_checkout_public(user),
        "site_banner": current_site_banner_message(),
        "memory_enabled": memory_is_on(user),
        "memory": (user.memory or "") if memory_is_on(user) or (user.memory or "") else "",
        "referral_code": getattr(user, "referral_code", None) or "",
        "referral_plus_days": REFERRAL_PLUS_DAYS,
    }


_CASHAPP_PHRASES = ("sent you", "paid you", "you got", "received")


def cashapp_paid_amount(text: str) -> Optional[float]:
    """Dollar amount closest to a Cash App payment phrase. A later balance is ignored."""
    if not text:
        return None
    low = text.lower()
    best: Optional[Tuple[int, float]] = None
    for phrase in _CASHAPP_PHRASES:
        start = 0
        while True:
            i = low.find(phrase, start)
            if i < 0:
                break
            end = i + len(phrase)
            window_start = max(0, i - 16)
            window = text[window_start:end + 80]
            for match in re.finditer(r"\$\s*(\d{1,6}(?:\.\d{2})?)", window):
                abs_pos = window_start + match.start()
                dist = abs_pos - end if abs_pos >= i else 1000 + (i - (window_start + match.end()))
                amount = float(match.group(1))
                if best is None or dist < best[0]:
                    best = (dist, amount)
            start = end
    return None if best is None else best[1]


def cashapp_plan_from_receipt(text: str, payment_code: str, expected_plan: str, min_expected_dollars) -> Optional[str]:
    """The plan the user checked out, only when the receipt shows they paid at least that plan's amount."""
    code = (payment_code or "").lower().strip()
    expected = (expected_plan or "").lower().strip()
    if not code or not text or code not in text.lower():
        return None
    if expected not in ("plus", "premium", "dev", "pilot", "commander"):
        return None
    if not any(phrase in text.lower() for phrase in _CASHAPP_PHRASES):
        return None
    paid = cashapp_paid_amount(text)
    if paid is None or paid + 1e-9 < float(min_expected_dollars):
        return None
    run4.set_last_cashapp_handle(run4.cashapp_sender_handle(text))
    return expected


_CASHAPP_SENDER_DOMAINS = ("cash.app", "square.com", "squareup.com")


def cashapp_sender_verified(msg) -> Tuple[bool, str]:
    """(ok, reason). The From address domain must be exactly a Cash App/Square domain, and the receiving
    server's own Authentication-Results (the topmost one) must show dkim=pass for one of those domains
    plus dmarc=pass or an aligned spf=pass. Lower Authentication-Results headers can be forged by the sender."""
    from email.utils import parseaddr
    raw_from = "".join(p.decode(e or "utf-8", errors="ignore") if isinstance(p, bytes) else str(p) for p, e in decode_header(msg.get("From", "")))
    addr = parseaddr(raw_from)[1].strip().lower()
    from_domain = addr.rsplit("@", 1)[1].strip(" .>") if addr.count("@") == 1 else ""
    if from_domain not in _CASHAPP_SENDER_DOMAINS:
        return False, f"sender domain {from_domain or 'missing'} is not Cash App"
    results = msg.get_all("Authentication-Results") or []
    if not results:
        return False, "no Authentication-Results header"
    ar = re.sub(r"\s+", " ", str(results[0])).lower()
    dkim_ok = any(
        d.strip(".") in _CASHAPP_SENDER_DOMAINS
        for d in re.findall(r"\bdkim=pass\b[^;]*?\bheader\.(?:d=|i=@)([a-z0-9.-]+)", ar)
    )
    if not dkim_ok:
        return False, "no dkim=pass for a Cash App domain"
    dmarc_ok = re.search(r"\bdmarc=pass\b", ar) is not None
    spf_domains = re.findall(r"\bspf=pass\b[^;]*?\bsmtp\.mailfrom=(?:[^@;\s]*@)?([a-z0-9.-]+)", ar)
    spf_aligned = any(d.strip(".") == from_domain or d.strip(".").endswith("." + from_domain) for d in spf_domains)
    if not (dmarc_ok or spf_aligned):
        return False, "no dmarc=pass or aligned spf=pass"
    return True, "ok"


def check_imap_for_cashapp_receipt(payment_code: str, expected_plan: str, min_expected_dollars) -> Optional[str]:
    if not EMAIL_USER or not EMAIL_APP_PASSWORD or not payment_code:
        return None
    mail = None
    try:
        mail = imaplib.IMAP4_SSL(EMAIL_IMAP_HOST, 993, timeout=12)
        mail.login(EMAIL_USER, EMAIL_APP_PASSWORD)
        mail.select("INBOX")
        status, data = mail.search(None, "ALL")
        if status != "OK" or not data or not data[0]:
            return None
        code_lower = payment_code.lower().strip()
        now_utc = datetime.now(timezone.utc)

        for m_id in reversed(data[0].split()[-35:]):
            res, msg_data = mail.fetch(m_id, "(RFC822)")
            if res != "OK" or not msg_data:
                continue
            for part in msg_data:
                if isinstance(part, tuple):
                    msg = email.message_from_bytes(part[1])
                    date_hdr = msg.get("Date", "")
                    if date_hdr:
                        try:
                            msg_dt = parsedate_to_datetime(date_hdr)
                            if msg_dt.tzinfo is None:
                                msg_dt = msg_dt.replace(tzinfo=timezone.utc)
                            if (now_utc - msg_dt).total_seconds() > 172800:
                                continue
                        except Exception:
                            pass

                    from_h = "".join(p.decode(e or "utf-8", errors="ignore") if isinstance(p, bytes) else str(p) for p, e in decode_header(msg.get("From", ""))).lower()
                    subj = "".join(p.decode(e or "utf-8", errors="ignore") if isinstance(p, bytes) else str(p) for p, e in decode_header(msg.get("Subject", "")))
                    body = ""
                    for w in (msg.walk() if msg.is_multipart() else [msg]):
                        if w.get_content_type() in ("text/plain", "text/html"):
                            pl = w.get_payload(decode=True)
                            if pl:
                                body += " " + unescape(re.sub(r"<[^>]+>", " ", pl.decode(w.get_content_charset() or "utf-8", errors="ignore")))
                    combined = f"{subj} {body}"
                    if code_lower not in combined.lower():
                        continue
                    sender_ok, sender_reason = cashapp_sender_verified(msg)
                    if not sender_ok:
                        print(f"[cashapp] rejected receipt for code {code_lower[:4]}…: {sender_reason}", flush=True)
                        continue
                    plan = cashapp_plan_from_receipt(combined, payment_code, expected_plan, min_expected_dollars)
                    if plan:
                        run4.set_last_cashapp_handle(run4.cashapp_sender_handle(combined))
                        return plan
    except Exception:
        pass
    finally:
        if mail:
            try:
                mail.logout()
            except Exception:
                pass
    return None


def extract_urls(text: str) -> List[str]:
    return re.findall(r'https?://[^\s<>"\')]+', text, flags=re.IGNORECASE)


_LOOKUP_WORDS = re.compile(r"\b(?:search(?: up| for| (?:the )?(?:web|online|internet))?|look\s?up|google|cite|sources?|citations?|references?|news|latest|recent(?:ly)?|today|tonight|this (?:week|month|year)|right now|current(?:ly)? (?:price|status|version|ceo|president)|price|prices|stock price|weather|forecast|score|release date|announced?|20[2-9]\d|docs|documentation|arxiv|who (?:is the current|won)|how (?:many|much) (?:people|money)|ceo|election|president|nasa|spacex|starship)\b", re.IGNORECASE)
_CASUAL_CHAT = re.compile(r"^\s*(?:hi|hey|hello|yo|sup|thanks?|thank you|ok(?:ay)?|cool|nice|lol|good (?:morning|night|evening)|how are you|what'?s up|tell me (?:a )?(?:joke|story|riddle)|write (?:a |me a )?(?:poem|story|haiku|joke|song)|can you help)\b", re.IGNORECASE)


_NO_LOOKUP_TASK = re.compile(r"\b(?:code|coding|html|css|javascript|js|python|script|function|class|bug|debug|error|traceback|three\.?js|game|app|website|simulat\w*|program|build|write|make|create|explain|summari[sz]e|rewrite|translate|calculate|solve|prove|derive)\b", re.IGNORECASE)
_EXPLICIT_LOOKUP = re.compile(r"\b(?:search|look\s?up|google|latest|news|today|right now|cite|sources?|docs|documentation)\b", re.IGNORECASE)
_QUERY_FILLER = set("a an the and or but of to for in on at by with about from into is are was were be been am do does did can could would should will shall may might must i me my we our you your it its this that these those there here please tell show give find get let know want need like just really very some any what whats which who whom how why when where search look up lookup google web online internet browse hey hi hello so then also more most can't dont don't im i'm".split())


def search_keywords(text: str, max_words: int = 8) -> str:
    """A short keyword query from a chat message: filler words dropped, at most max_words words. Plain code, no model call."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9.+#'-]*", text or "")
    keep = [w.strip(".'-") for w in words if w.lower().strip(".'-") not in _QUERY_FILLER and len(w.strip(".'-")) > 1]
    q = " ".join(keep[:max_words])
    return q if len(keep) >= 2 else re.sub(r"\s+", " ", text or "").strip()[:95]


def needs_web_lookup(text: str) -> bool:
    """A web lookup only when the prompt asks for facts that change or that need a citable source; chat, creative and opinion prompts never search."""
    t = (text or "").strip()
    if not t or _CASUAL_CHAT.match(t) and not re.search(r"\b(?:search|cite|sources?|news|latest)\b", t, re.IGNORECASE):
        return False
    if extract_urls(t):
        return True
    if is_closed_quantitative_problem(t):
        return False
    if _NO_LOOKUP_TASK.search(t) and not _EXPLICIT_LOOKUP.search(t):
        return False
    if _LOOKUP_WORDS.search(t):
        return True
    # Factual questions about named things (two or more capitalized words not at the sentence start, e.g. "Grand Theft Auto")
    if bool(re.search(r"\b(?:who|what|when|where|which)\b", t, re.IGNORECASE)) and len(re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-zA-Z]{2,}", t)) >= 2:
        return True
    # Spoken or lowercase factual questions still need a lookup.
    if re.search(r"\b(?:who|what|when|where|which)\b.{0,100}\b(?:was|were|is|are|did|does|has|have|had)\b", t, re.I):
        if not re.search(r"\b(?:do you|you think|your (?:name|favorite)|should i)\b", t, re.I):
            return True
    return False


def lookup_plan(text: str) -> Dict[str, Any]:
    """Decide which live fetches a prompt needs. A spot price or a forecast does not also crawl the web. A citation or a news question does."""
    t = (text or "").strip()
    kinds: List[str] = []
    if re.search(r"\b(?:bitcoin|btc|ethereum|eth|solana|dogecoin|crypto|xrp|cardano)\b", t, re.I) and re.search(r"\b(?:price|prices|spot|worth|trading at|quote)\b", t, re.I):
        kinds.append("crypto")
    if re.search(r"\b(?:weather|forecast)\b", t, re.I):
        kinds.append("weather")
    if re.search(r"\b(?:news|headline)\b", t, re.I):
        kinds.append("news")
    web = needs_web_lookup(t)
    if kinds and set(kinds) <= {"crypto", "weather"} and not re.search(r"\b(?:cite|sources?|citations?|news|article|why|who|search)\b", t, re.I):
        web = False
    if web and re.search(r"\b(?:calculate|compute|solve|integrate|prove)\b", t, re.I) and not _LOOKUP_WORDS.search(t):
        web = False
    return {"web": bool(web), "kinds": kinds}


def should_use_web_tools(text: str, complexity: str, everyday: bool, self_contained: bool, pure_build: bool, extra_urls: bool = False) -> bool:
    """Standard (non-everyday) turns search the web and read pages when the prompt needs live sources."""
    if everyday or complexity == "trivial" or self_contained or pure_build or is_personal_or_account_query(text):
        return False
    lower = (text or "").lower()
    return bool(lookup_plan(text)["web"] or extra_urls or "fact-check" in lower or "fact check" in lower)


def news_item_fresh(ts: float, query: str, now: Optional[float] = None, max_age_s: float = 36 * 3600) -> bool:
    """Clock timestamps must be recent when the question says today or latest. Ranking scores below 1e9 are not clock times."""
    now_s = time.time() if now is None else float(now)
    wants_fresh = bool(re.search(r"\b(?:today|latest|breaking|right now|this morning)\b", query or "", re.I))
    try:
        stamp = float(ts or 0)
    except (TypeError, ValueError):
        stamp = 0.0
    if stamp < 1_000_000_000:
        return not wants_fresh
    age = now_s - stamp
    if age < -3600:
        return False
    if wants_fresh:
        return age <= max_age_s
    return age <= 21 * 24 * 3600


def filter_stale_news(sources: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
    if not re.search(r"\b(?:today|latest|breaking|this morning|right now)\b", query or "", re.I):
        return sources
    kept = []
    for src in sources:
        try:
            stamp = float(src.get("ts") or 0)
        except (TypeError, ValueError):
            stamp = 0.0
        if stamp < 1_000_000_000 or news_item_fresh(stamp, query):
            kept.append(src)
    if kept:
        return kept
    dated = []
    for src in sources:
        try:
            stamp = float(src.get("ts") or 0)
        except (TypeError, ValueError):
            stamp = 0.0
        if stamp >= 1_000_000_000:
            dated.append((stamp, src))
    dated.sort(key=lambda pair: pair[0], reverse=True)
    if dated:
        return [src for _, src in dated[:5]]
    return list(sources[:5])


def reconcile_spot_prices(quotes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Agreeing quotes can be averaged. A spread above 3 percent is reported as two prices, never averaged."""
    clean = []
    for q in quotes or []:
        try:
            price = float(q.get("price"))
        except (TypeError, ValueError):
            continue
        if price > 0 and math.isfinite(price):
            clean.append({"source": str(q.get("source") or "exchange"), "price": price, "url": q.get("url") or ""})
    if not clean:
        return {"ok": False, "agree": False, "quotes": [], "reason": "empty"}
    prices = [q["price"] for q in clean]
    lo, hi = min(prices), max(prices)
    spread = (hi - lo) / lo if lo else 0.0
    if len(clean) >= 2 and spread > 0.03:
        return {"ok": True, "agree": False, "quotes": clean, "spread": spread}
    return {"ok": True, "agree": True, "price": sum(prices) / len(prices), "quotes": clean, "spread": spread}


def empty_live_note(kind: str) -> str:
    return run5.honest_failure(kind)


def citation_block(sources: List[Dict[str, Any]]) -> str:
    lines = []
    for i, src in enumerate(sources or [], 1):
        title = str(src.get("title") or src.get("url") or "source")[:160]
        url = str(src.get("url") or "")
        lines.append(f"[{i}] {title} — {url}")
    return "SOURCES (cite only these numbers):\n" + "\n".join(lines)


def filter_live_web_sources(batches: List[Any], user_text: str) -> List[Dict[str, Any]]:
    """Keep fetched hits that match the question so DuckDuckGo (and other) results can be cited."""
    lowered_text = (user_text or "").lower()
    news_q = _query_is_news(user_text)
    live_sources: List[Dict[str, Any]] = []
    seen = set()
    for b in batches or []:
        if not isinstance(b, list):
            continue
        for item in b:
            if not isinstance(item, dict) or not item.get("url"):
                continue
            if (re.search(r"(?:^|\.)(?:finance\.yahoo|yahoo|msn|cnbc|marketwatch|foxnews|dailymail|nypost|benzinga|seekingalpha|fool|investing)\.com", item.get("site") or urllib.parse.urlparse(item["url"]).netloc)
                    and not re.search(r"\b(?:news|stocks?|market|price|today|latest|earnings)\b", lowered_text)):
                continue
            if re.search(r"/wiki/(?:List_of|Lists_of|Category:|Index_of|Outline_of|Timeline_of)", item["url"]) or (re.search(r"\big nobel\b", (item.get("title") or "").lower()) and "ig nobel" not in lowered_text):
                continue
            if "news.google.com" in (item.get("url") or "") and not news_q:
                continue
            if not source_is_relevant(item, user_text) or ("arxiv" in (item.get("site") or "") and not re.search(r"\b(?:paper|papers|arxiv|preprint|research|study|studies|literature)\b", lowered_text)):
                continue
            if item.get("ts") and item.get("site") not in ("arxiv.org", "en.wikipedia.org", "nobelprize.org") and not re.search(r"\b(?:news|latest|today|this week|recent(?:ly)?|current(?:ly)?|now|20\d\d|update|announce)", lowered_text):
                continue
            nob_y = re.search(r"\bnobel\b", lowered_text) and re.search(r"\b(19\d\d|20\d\d)\b", lowered_text)
            if nob_y and item.get("site") != "nobelprize.org":
                blob = f"{item.get('title') or ''} {item.get('snippet') or ''}"
                yrs = set(re.findall(r"\b(19\d\d|20\d\d)\b", blob))
                if (re.search(r"\bnobel\b", blob, flags=re.I) and yrs and nob_y.group(1) not in yrs) or not (nob_y.group(1) in blob or re.search(r"\bnobel\b", blob, flags=re.I)):
                    continue
            if item["url"] not in seen:
                seen.add(item["url"])
                live_sources.append(item)
    return live_sources


def live_web_index_payload(live_sources: List[Dict[str, Any]], user_text: str, hub_src: Optional[List[Dict[str, Any]]] = None, max_src: int = 8) -> Tuple[str, List[Dict[str, Any]]]:
    """Build the LIVE WEB INDEX system message so numbered citations reach the model."""
    hub_src = list(hub_src or [])
    kept = list(live_sources or [])[:max(1, int(max_src or 8))]
    cited = hub_src + kept
    off = len(hub_src)
    news_q = _query_is_news(user_text)
    fmt = [
        f"[{i}] [{s['title']}]({s['url']}) ({s.get('site', 'Web')})\nExcerpt: {(s.get('content') or s.get('snippet', ''))[:1100 if s.get('site') == 'nobelprize.org' else 550]}"
        for i, s in enumerate(kept, off + 1)
    ]
    content = (
        "LIVE WEB INDEX (state specific figures, sample IDs, rock types and quantities only if a source below gives them; otherwise stay general. "
        "Answer every part of the question from the sources below. " + run5.unsourced_precision_rule() + " "
        "Cite inline: put the source number in square brackets, like [1] or [2], right after each sentence that uses that source; every factual paragraph carries at least one [k]. "
        "Never cite a number that is not in this list."
        + (" When the question asks for news, summarize the headlines below; do not say that no news items were provided." if news_q else "")
        + "):\n" + citation_block(cited) + "\n\n" + "\n\n".join(fmt)
    )
    return content, cited


def citation_issues(reply: str, n_sources: int) -> List[str]:
    """Bracket citations must point at a fetched source. Markdown links are not bracket citations."""
    bad: List[str] = []
    for m in re.finditer(r"(?<![\w\[])\[(\d{1,2})\](?!\()", reply or ""):
        k = int(m.group(1))
        if n_sources <= 0 or k < 1 or k > n_sources:
            token = f"[{k}]"
            if token not in bad:
                bad.append(token)
    return [f"Citation {token} is outside the fetched sources (1..{n_sources})." for token in bad[:8]]


def strip_out_of_range_citations(text: str, n_sources: int) -> str:
    def repl(m: "re.Match") -> str:
        k = int(m.group(1))
        if n_sources <= 0 or k < 1 or k > n_sources:
            return ""
        return m.group(0)

    parts = re.split(r"(```[\s\S]*?```)", text or "")
    return "".join(p if p.startswith("```") else re.sub(r"(?<![\w\[])\[(\d{1,2})\](?!\()", repl, p) for p in parts)


_RESOURCE_INTENT = re.compile(r"\b(?:hugging\s?face|hf hub|models?|checkpoints?|datasets?|repos?|repositor(?:y|ies)|github|packages?|librar(?:y|ies)|pip|npm|crates?|weights)\b", re.IGNORECASE)
_HF_TASKS = [
    (r"text[- ]to[- ]speech|\btts\b|speech synthesis|voice (?:clone|cloning|generation)", "text-to-speech"),
    (r"speech[- ]to[- ]text|\basr\b|speech recognition|transcri", "automatic-speech-recognition"),
    (r"text[- ]to[- ]image|image generation|generate images|diffusion", "text-to-image"),
    (r"embedding|semantic search|sentence similarity|vector search|\brag\b", "sentence-similarity"),
    (r"object detection|detect objects|\byolo\b", "object-detection"),
    (r"image classification|classify images", "image-classification"),
    (r"image caption|image[- ]to[- ]text|\bocr\b|vision[- ]language|\bvlm\b", "image-text-to-text"),
    (r"sentiment|text classification|classify text", "text-classification"),
    (r"translat", "translation"),
    (r"summariz", "summarization"),
    (r"named entit|\bner\b|token classification", "token-classification"),
    (r"depth estimation", "depth-estimation"),
    (r"segment", "image-segmentation"),
    (r"text[- ]to[- ]video|video generation", "text-to-video"),
    (r"music|audio generation|text[- ]to[- ]audio", "text-to-audio"),
    (r"\bllm\b|chat ?bot|language model|text generation|instruct|coding model|code model|chat model", "text-generation"),
]
_HF_GENERIC = set("hugging face huggingface model models good best recommend recommendation some few use using for the and that can run locally local free open source which what should list give me need want small fast tiny lightweight latest new top popular dataset datasets hub on with a an to of in my is are it this".split())


_ML_CONTEXT = re.compile(r"\b(?:ml|machine[- ]learning|ai|llms?|language models?|pretrained|pre-trained|transformers?|nlp|embeddings?|fine[- ]?tun\w*|inference|neural|diffusion|vision models?|speech|tts|asr|classifier|open[- ]source models?|open[- ]weights?)\b", re.IGNORECASE)


def named_hub_repo_ids(text: str) -> List[str]:
    """owner/name tokens in a prompt that look like Hub repo IDs. Paths, URLs, file names, dates, fractions and word pairs such as
    and/or are skipped; existence is still checked live before anything is cited."""
    t = re.sub(r"(?<=[A-Za-z0-9_.])[\u2010-\u2015\u2212\ufe63\uff0d](?=[A-Za-z0-9_.])", "-", text or "")
    t = re.sub(r"```[\s\S]*?```|\bhttps?://(?!(?:www\.)?huggingface\.co/)\S+|\bwww\.\S+", " ", t)
    t = re.sub(r"\bhttps?://(?:www\.)?huggingface\.co/(?:models/)?", " ", t)
    out: List[str] = []
    for m in _HF_ID.finditer(t):
        rid = m.group(1).rstrip(".,;:")
        owner, name = rid.split("/", 1)
        before = t[max(0, m.start() - 2): m.start()]
        if "/" in name or before.endswith(("~", "./", ":/")) or t[m.end(): m.end() + 1] == "/":
            continue
        if re.search(r"\.(?:com|org|io|net|py|js|ts|html|md|txt|json|ya?ml|csv|png|jpe?g|pdf|sh|c|h|cpp|rs|go|java|toml|lock)$", rid, re.I):
            continue
        if re.fullmatch(r"[\d.]+", owner) or re.fullmatch(r"[\d.]+", name) or owner.lower() in ("and", "or", "w", "src", "lib", "usr", "home", "etc", "var", "tmp", "bin", "app", "static", "templates", "docs", "tests", "test")\
                or (owner.isalpha() and name.isalpha() and owner.islower() and name.islower() and len(owner) < 4 and len(name) < 4):
            continue
        if rid.lower() not in [x.lower() for x in out]:
            out.append(rid)
    plain = [r for r in out if re.fullmatch(r"[a-z]+/[a-z]+", r)]
    if plain and len(plain) == len(out) and not re.search(r"hugging\s?face|\bhf\b|\b(?:models?|repos?|checkpoints?|weights|datasets?|llms?)\b", t, re.IGNORECASE):
        return []  # only plain word pairs like input/output and no Hub context: not repo IDs
    return out[:8]


def is_resource_question(text: str) -> bool:
    """A request to name real models, repos, datasets or packages. Generic words like "model" only count with machine-learning context,
    so a physics or math "model" never triggers registry lookups."""
    t = text or ""
    if re.search(r"hugging\s?face|\bhf\b", t, re.IGNORECASE):
        return True
    hits = {m.group(0).lower() for m in _RESOURCE_INTENT.finditer(t)}
    strong = {h for h in hits if not re.fullmatch(r"models?|weights|librar(?:y|ies)", h)}
    if not strong and not (hits and _ML_CONTEXT.search(t)):
        return False
    return (bool(hits) and bool(re.search(r"\b(?:recommend|suggest|which|what|best|good|list|find|use|alternatives?|options?)\b", t, re.IGNORECASE)) and not re.search(r"```", t))


async def hf_catalog(text: str) -> str:
    """Live Hugging Face Hub candidates for a model question: top downloads for the matching task plus a name search on the salient words."""
    if not re.search(r"hugging\s?face|\bhf\b|\bmodels?\b|checkpoints?|weights", text or "", re.IGNORECASE):
        return ""
    http = get_shared_http()
    lt = (text or "").lower()
    reqs = []
    lt_t = re.sub(r"[-_]", " ", lt)
    task = next((tag for pat, tag in _HF_TASKS if tag.replace("-", " ") in lt_t), None) or next((tag for pat, tag in _HF_TASKS if re.search(pat, lt_t)), None)
    rank = ("likes" if re.search(r"most (?:liked|starred)|\blikes\b", lt) else "trendingScore" if re.search(r"trending|hot\b|popular right now|this week", lt)
            else "downloads" if re.search(r"most (?:downloaded|used|popular)|top downloads?|by downloads|downloaded|most popular|\btop\s+\d*\s*(?:\w+[- ])*models?\b", lt) else None)
    if task:
        reqs.append({"pipeline_tag": task, "sort": rank or "downloads", "direction": -1, "limit": 25 if rank else 12})
    if not (rank and task):
        words = [w for w in re.findall(r"[a-z0-9][a-z0-9.\-]{2,}", lt) if w not in _HF_GENERIC][:6]
        for w in [w for w in words if not any(re.search(p, w) for p, _ in _HF_TASKS)][:2]:
            reqs.append({"search": w, "sort": "downloads", "direction": -1, "limit": 8})
    if not reqs:
        return ""

    async def one(params):
        try:
            r = await http.get("https://huggingface.co/api/models", params=params, timeout=4.0)
            return r.json() if r.status_code == 200 else []
        except Exception:
            return []
    rows, seen = [], set()
    for batch in await asyncio.gather(*(one(p) for p in reqs)):
        for m in batch if isinstance(batch, list) else []:
            mid = m.get("id") or m.get("modelId")
            if task and rank and m.get("pipeline_tag") != task:
                continue
            if mid and mid not in seen and ((m.get("downloads") or 0) >= 500 or rank == "trendingScore"):
                seen.add(mid)
                rows.append(f"- {mid} (task: {m.get('pipeline_tag') or 'n/a'}, downloads: {m.get('downloads', 0):,}, likes: {m.get('likes', 0)})")
    if not rows:
        return ""
    if task and rank:
        return (f"HUGGING FACE HUB RANKING (live from huggingface.co/api/models just now: pipeline_tag={task}, sorted by {rank}, descending; every repo here has that task):\n"
                + "\n".join(rows[:15]) + f"\nAnswer with this ranking in this exact order (rank, exact repo ID, link https://huggingface.co/<id>, {rank if rank != 'trendingScore' else 'downloads'}). "
                "Do not add repos that are not in this list and do not reorder it.")
    return ("HUGGING FACE HUB (live from huggingface.co/api/models just now; these IDs exist):\n" + "\n".join(rows[:20])
            + "\nRecommend Hugging Face models by these exact IDs, written as owner/name. Only name another model ID if you are certain it exists; never invent or guess an ID, owner or version suffix.")


async def hub_repo_sources(user_text: str, hf_block: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Verified Hub repos as citable sources: repo IDs named in the question first, then the live catalog rows. Each source carries the
    repo's own details (task, downloads, likes, license, parameters, library) fetched from huggingface.co/api/models/<id>."""
    ids: List[str] = named_hub_repo_ids(user_text)
    for rid in re.findall(r"(?m)^- ([^\s(]+/[^\s(]+) \(task:", hf_block or ""):
        if rid.lower() not in [i.lower() for i in ids]:
            ids.append(rid)
    ids = ids[:limit]
    if not ids:
        return []
    http = get_shared_http()

    async def one(rid):
        try:
            r = await http.get(f"https://huggingface.co/api/models/{rid}", timeout=4.0, follow_redirects=True,
                               params=[("expand[]", f) for f in ("safetensors", "downloads", "likes", "pipeline_tag", "cardData", "tags", "library_name", "gated", "lastModified")])
            if r.status_code != 200:
                return None
            j = r.json() or {}
        except Exception:
            return None
        rid = j.get("id") or rid
        card = j.get("cardData") or {}
        params = (j.get("safetensors") or {}).get("total")
        lic = card.get("license") or next((t.split(":", 1)[1] for t in (j.get("tags") or []) if t.startswith("license:")), None)
        facts = [f"task: {j.get('pipeline_tag') or 'n/a'}", f"downloads (last 30 days): {j.get('downloads', 0):,}", f"likes: {j.get('likes', 0):,}"]
        if lic:
            facts.append(f"license: {lic}")
        if params:
            facts.append(f"parameters: {params / 1e9:.2f}B" if params >= 1e9 else f"parameters: {params / 1e6:.0f}M")
        if j.get("library_name"):
            facts.append(f"library: {j['library_name']}")
        if j.get("gated"):
            facts.append("gated: access request required")
        if j.get("lastModified"):
            facts.append(f"last modified: {j['lastModified'][:10]}")
        return {"title": rid, "url": f"https://huggingface.co/{rid}", "site": "huggingface.co", "snippet": "; ".join(facts), "hub": True}
    return [x for x in await asyncio.gather(*(one(i) for i in ids)) if x]


_HF_ID = re.compile(r"(?<![\w./-])([A-Za-z0-9][\w.-]{1,40}/[A-Za-z0-9][\w.-]{1,95})(?![\w/])")


_KNOWN_HUB_OWNERS = {o.lower() for o in (
    "meta-llama", "facebook", "google", "google-bert", "google-t5", "microsoft", "openai", "openai-community", "mistralai", "bigscience", "tiiuae", "Qwen",
    "deepseek-ai", "EleutherAI", "stabilityai", "huggingface", "HuggingFaceH4", "HuggingFaceTB", "sentence-transformers", "nvidia", "allenai", "THUDM",
    "zai-org", "moonshotai", "01-ai", "databricks", "mosaicml", "tiiuae", "bigcode", "Salesforce", "cardiffnlp", "distilbert", "FacebookAI", "intfloat",
    "BAAI", "nomic-ai", "ibm-granite", "apple", "amazon", "CohereForAI", "CohereLabs", "black-forest-labs", "runwayml", "laion", "openbmb", "internlm",
    "xai-org", "unsloth", "TheBloke", "bartowski", "lmsys", "teknium", "NousResearch", "WizardLMTeam", "upstage", "ai21labs", "Snowflake", "jinaai",
    "dslim", "Helsinki-NLP", "speechbrain", "pyannote", "coqui", "suno", "timm", "keras-io", "datasets", "squad", "glue", "imdb", "wikipedia")}
_STOP_NAMES = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "its", "their", "this", "that", "other", "others", "etc", "more", "less"}


def repo_token_is_explicit(prose: str, start: int, end: int, rid: str, known_owners: set) -> bool:
    """A slash token counts as a repo ID only when it is valid repo syntax used as an ID: inside backticks, a link or a Hub URL, or in
    owner/name form with a known or plausible owner. Prose word pairs (lightweight/English-only, EleutherAI/the Pile) never count."""
    owner, name = rid.split("/", 1)
    before, after = prose[max(0, start - 40): start], prose[end: end + 2]
    if re.search(r"huggingface\.co/(?:models/|datasets/|spaces/)?$", before, re.I):
        return True
    if before.endswith("`") or before.endswith("[") or after.startswith("`") or after.startswith("]("):
        return True
    if name.lower() in _STOP_NAMES or (after[:1] == " " and re.match(r" [A-Z][a-z]+\b", prose[end: end + 15]) and name.islower()):
        return False  # "EleutherAI/the Pile": the slash joins prose words
    if owner.lower() in known_owners:
        return True
    plausible_owner = bool(re.search(r"[A-Z].*[A-Z]|[A-Za-z]\d|\d[A-Za-z]|-(?:ai|ml|nlp|labs?|research|org|community)$", owner)) or owner.lower().endswith(("ai", "lab", "labs", "research", "nlp"))
    id_like_name = bool(re.search(r"\d|[._]|-(?:v?\d|base|large|small|mini|instruct|chat|hf|uncased|cased)\b", name, re.I))
    return plausible_owner and id_like_name


_ID_END = r"(?![\w/\]-]|\.[A-Za-z0-9])"


def fix_non_url_links(text: str, verified: List[str]) -> str:
    """A markdown link whose target is not a web address (a tool name such as hub_repo_details) gets the verified page named on its line,
    or the first verified page in the reply; with no verified page it becomes plain text."""
    out = []
    for line in (text or "").split("\n"):
        on_line = [u for u in verified if "(" + u + ")" in line or u.split("huggingface.co/")[-1].lower() in line.lower()]
        target = (on_line or verified or [""])[0]
        line = re.sub(r"\[([^\]\n]+)\]\((?!https?://)[^)\s]*\)", (lambda m: f"[{m.group(1)}]({target})") if target else (lambda m: m.group(1)), line)
        out.append(line)
    return "\n".join(out)


async def verify_named_resources(reply: str, user_text: str, known: str = "") -> Tuple[str, List[str], List[str]]:
    """Check model, repo and package names in a reply against their registries. Verified IDs are linked to their real page;
    anything a registry says does not exist is marked as unverified. Returns (reply, verified urls, not-found names)."""
    if not reply:
        return reply, [], []
    http = get_shared_http()
    # Typographic hyphens and slashes inside identifiers (gpt\u2011j\u20116b) are normalised so a repo ID is matched as one full token.
    reply = re.sub(r"(?<=[A-Za-z0-9_.])[\u2010-\u2015\u2212\ufe63\uff0d](?=[A-Za-z0-9_.])", "-", reply)
    reply = re.sub(r"(?<=[A-Za-z0-9_.])[\u2215\uff0f](?=[A-Za-z0-9_.])", "/", reply)
    prose = re.sub(r"```[\s\S]*?```", " ", reply)
    hf_ctx = bool(re.search(r"hugging\s?face|\bhf\b", user_text + " " + prose, re.IGNORECASE))
    checks: Dict[str, Tuple[str, str]] = {}
    known_owners = {r.split("/", 1)[0].lower() for r in named_hub_repo_ids(user_text + "\n" + known)} | _KNOWN_HUB_OWNERS
    for m in _HF_ID.finditer(prose):
        rid = m.group(1).rstrip(".")
        if not repo_token_is_explicit(prose, m.start(1), m.end(1), rid, known_owners):
            continue
        if re.match(r"^(?:https?:|www\.|and/|or/|w/)", rid, re.I) or re.search(r"\.(?:com|org|io|net|py|js|html|md|txt|json)$", rid, re.I) or re.fullmatch(r"[\d./-]+", rid):
            continue
        around = prose[max(0, m.start() - 160): m.end() + 40].lower()
        if "github.com/" + rid.lower() in around or re.search(r"github|repo\b|repository", around) and not hf_ctx:
            checks[rid] = ("github", f"https://github.com/{rid}")
        elif hf_ctx or "huggingface.co/" + rid.lower() in around:
            checks[rid] = ("hf", f"https://huggingface.co/{rid}")
    for m in re.finditer(r"\bpip3? install\s+((?:[A-Za-z0-9][\w.\-\[\]]*\s*)+)", reply):
        for pkg in m.group(1).split()[:6]:
            if not pkg.startswith("-"):
                checks[re.sub(r"\[.*", "", pkg)] = ("pypi", f"https://pypi.org/project/{re.sub(r'[\[=<>].*', '', pkg)}/")
    for m in re.finditer(r"\bnpm (?:install|i)\s+((?:@?[\w./\-]+\s*)+)", reply):
        for pkg in m.group(1).split()[:6]:
            if not pkg.startswith("-"):
                checks[pkg] = ("npm", f"https://www.npmjs.com/package/{pkg}")
    checks = dict(list(checks.items())[:16])
    if not checks:
        return reply, [], []

    async def exists(name, kind):
        try:
            if kind == "hf":
                for api in ("models", "datasets", "spaces"):
                    r = await http.get(f"https://huggingface.co/api/{api}/{name}", timeout=4.0, follow_redirects=True)
                    if r.status_code == 200:
                        try:
                            canon = (r.json() or {}).get("id") or ""
                        except Exception:
                            canon = ""
                        return True, ("" if api == "models" else api + "/") + ("=" + canon if canon and canon != name else "")
                for api in ("models", "datasets"):
                    r = await http.get(f"https://huggingface.co/api/{api}", params={"search": name.split("/", 1)[1], "author": name.split("/", 1)[0], "limit": 50}, timeout=4.0)
                    if r.status_code == 200:
                        hit = next((x.get("id") for x in r.json() if (x.get("id") or "").lower() == name.lower()), None)
                        if hit:
                            return True, ("" if api == "models" else api + "/") + "=" + hit
                return False, ""
            url = {"github": f"https://github.com/{name}", "pypi": f"https://pypi.org/pypi/{name}/json", "npm": f"https://registry.npmjs.org/{name}"}[kind]
            r = await http.head(url, timeout=4.0, follow_redirects=True) if kind == "github" else await http.get(url, timeout=4.0)
            if r.status_code == 200:
                return True, ""
            return (False if r.status_code == 404 or (kind == "hf" and r.status_code == 401) else None), ""
        except Exception:
            return None, ""
    names = list(checks)
    results = await asyncio.gather(*(exists(n, checks[n][0]) for n in names))
    verified, missing = [], []
    for n, (ok, prefix) in zip(names, results):
        kind, url = checks[n]
        if kind == "hf" and prefix:
            pre, _, canon = prefix.partition("=")
            url = f"https://huggingface.co/{pre}{canon or n}"
        if ok:
            verified.append(url)
            if kind in ("hf", "github"):
                # Link the first plain mention to its real page.
                if url not in reply:
                    reply = re.sub(r"(?<![\w/\[(.-])`?" + re.escape(n) + r"`?" + _ID_END + r"(?![^\n]*\]\()", f"[{n}]({url})", reply, count=1, flags=re.IGNORECASE)
        elif ok is False:
            missing.append(n)
            reply = re.sub(r"\[([^\]\n]*" + re.escape(n) + r"[^\]\n]*)\]\([^)\s]*\)", r"\1", reply)
            reply = re.sub(r"(?<![\w/.-])(`?" + re.escape(n) + r"`?)" + _ID_END, r"\1 (unverified: not found)", reply, count=1)
    reply = fix_non_url_links(reply, verified)
    if missing:
        reply = reply.rstrip() + "\n\nNote: " + ", ".join(missing) + (" was" if len(missing) == 1 else " were") + " not found in the live registry when checked, so treat " + ("it" if len(missing) == 1 else "them") + " as unverified."
    return reply, verified, missing


def is_personal_or_account_query(text: str) -> bool:
    lower = text.lower().strip()
    pats = ["my username", "my name", "call me", "who am i", "my birthday", "my account", "my plan", "who are you", "your name", "our mission codename"]
    if any(p in lower for p in pats):
        return True
    if len(lower.split()) <= 2 and not extract_urls(text) and not needs_web_lookup(text) and not github_question(text):
        return True
    return False


def clean_html(html: str, max_chars: int = 2400) -> str:
    if not html:
        return ""
    t = re.sub(r'<(script|style|svg|noscript|header|footer|nav|aside|form)[^>]*>.*?</\1>', ' ', html, flags=re.DOTALL | re.IGNORECASE)
    return re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', ' ', t))).strip()[:max_chars]


def parse_rss_timestamp(pub_date_str: str) -> float:
    if not pub_date_str:
        return 0.0
    try:
        return parsedate_to_datetime(pub_date_str.strip()).timestamp()
    except Exception:
        try:
            return datetime.fromisoformat(pub_date_str.strip().replace("Z", "+00:00")).timestamp()
        except Exception:
            return 0.0


async def fetch_webpage_content(url: str, max_chars: int = 2000) -> Optional[Dict[str, str]]:
    cached = cache_get(f"page:{url}", 300.0)
    if cached:
        return cached
    http = get_shared_http()
    wiki = re.search(r"https?://(?:[\w-]+\.)?wikipedia\.org/wiki/([^?#]+)", url or "", re.I)
    if wiki:
        title = urllib.parse.unquote(wiki.group(1))
        try:
            wr = await http.get(
                "https://en.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title, safe=""),
                timeout=4.0,
                headers={"User-Agent": "DaedalusBot/1.2 (https://astrovect.online; buxai@astrovect.online)", "Accept": "application/json"},
            )
            if wr.status_code == 200:
                j = wr.json() or {}
                extract = (j.get("extract") or "").strip()
                if len(extract) > 80:
                    page = j.get("content_urls", {}).get("desktop", {}).get("page") or url
                    out = {"title": (j.get("title") or title)[:200], "url": page, "snippet": extract[:380], "content": extract[:max_chars], "site": "en.wikipedia.org"}
                    cache_set(f"page:{url}", out)
                    return out
        except Exception:
            pass
    try:
        res = await http.get(url, timeout=4.2)
        if res.status_code == 200:
            title_m = re.search(r'<title[^>]*>(.*?)</title>', res.text, flags=re.IGNORECASE | re.DOTALL)
            title = unescape(title_m.group(1)).strip() if title_m else url
            body = clean_html(res.text, max_chars)
            if len(body) > 120 and "enable javascript" not in body.lower():
                out = {"title": title[:200], "url": url, "snippet": body[:380], "content": body, "site": urllib.parse.urlparse(url).netloc}
                cache_set(f"page:{url}", out)
                return out
    except Exception:
        pass
    try:
        if not url.startswith("https://news.google.com"):
            jr = await http.get(f"https://r.jina.ai/{url}", timeout=4.5)
            if jr.status_code == 200 and len(jr.text) > 120:
                md = re.sub(r"\s+", " ", jr.text).strip()[:max_chars]
                out = {"title": url[:90], "url": url, "snippet": md[:380], "content": md, "site": urllib.parse.urlparse(url).netloc}
                cache_set(f"page:{url}", out)
                return out
    except Exception:
        pass
    return None


def generate_smart_search_queries(messages: List[dict], user_text: str, user_plan: str = "free") -> List[str]:
    queries: List[str] = []
    lower_u = user_text.lower()
    now_year = datetime.now(timezone.utc).year
    now_month = datetime.now(timezone.utc).strftime("%B")
    if "spacex" in lower_u or "starship" in lower_u:
        queries.append(f"SpaceX Starship Flight launch {now_month} {now_year}")
    if "nasa" in lower_u:
        queries.append(f"NASA mission news {now_month} {now_year}")
    if "pinn" in lower_u or "physics-informed" in lower_u:
        queries.append("Physics-Informed Neural Networks fluid dynamics orbital mechanics")
    cleaned = re.sub(r'in this chat[^\.!\?\n]*[\.!\?\n]*', ' ', user_text, flags=re.IGNORECASE)
    cleaned = re.sub(r'\b(first|second|third|fourth|fifth|part\s*\d+|run a|stress test|fact-check|fact check|cite your sources|calculate the exact|showing the|step-by-step)\b', ' ', cleaned, flags=re.IGNORECASE)
    for s in [s.strip() for s in re.split(r'[\.!\?\n]+', cleaned) if len(s.strip()) > 5]:
        if any(m_w in s.lower() for m_w in ["orbital velocity", "km/s", "altitude of", "vis-viva", "python script", "runge-kutta", "rk4", "fishing hook"]):
            continue
        s_clean = re.sub(r'\s+', ' ', re.sub(r'\[[^\]]*\]\s*:?', ' ', s)).strip()
        s_clean = search_keywords(s_clean)
        if len(s_clean) > 5 and s_clean not in queries:
            queries.append(s_clean)
    if not queries:
        queries.append(search_keywords(user_text))
    return queries[:(3 if user_plan == "premium" else 2)]


def news_focus_query(text: str) -> str:
    """Proper nouns and topic words for a news search, without the words that only mean 'be recent'."""
    names = []
    for name in re.findall(r"\b[A-Z][A-Za-z0-9.+-]{2,}\b", text or ""):
        if name.lower() in _NEWS_NOISE or name in ("Cite", "Give", "What", "Who", "The", "Latest", "Today", "News", "Breaking"):
            continue
        if name not in names:
            names.append(name)
    if names:
        return " ".join(names)[:80]
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", text or "") if w.lower() not in _NEWS_NOISE]
    return " ".join(words[:6])[:80]


def hemisphere_letter(value: float, axis: str) -> str:
    """N/S for latitude and E/W for longitude. Zero is N or E. A negative longitude is west."""
    if not math.isfinite(value):
        return ""
    if axis == "lat":
        return "S" if value < 0 else "N"
    return "W" if value < 0 else "E"


def format_coordinate(value: float, axis: str, digits: int = 2) -> str:
    """Absolute degrees with the hemisphere letter. Negative values are not printed with the opposite letter."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "unavailable"
    if not math.isfinite(v):
        return "unavailable"
    return f"{abs(v):.{digits}f}° {hemisphere_letter(v, axis)}"


def format_lat_lon(lat: float, lon: float, digits: int = 2) -> str:
    return f"{format_coordinate(lat, 'lat', digits)}, {format_coordinate(lon, 'lon', digits)}"


_COORD_RE = re.compile(r"(?<![\w.])([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*°\s*([NnSsEeWw])\b")


def normalize_coordinate_hemispheres(text: str) -> str:
    """A signed degree with a hemisphere letter follows the sign: -81.84° E becomes 81.84° W.
    An unsigned value keeps the letter it was given. Code fences are left unchanged."""
    def fix_seg(seg: str) -> str:
        def repl(m: "re.Match") -> str:
            raw, letter = m.group(1), m.group(2).upper()
            try:
                val = float(raw)
            except ValueError:
                return m.group(0)
            if not math.isfinite(val) or val >= 0:
                return m.group(0)
            axis = "lat" if letter in "NS" else "lon"
            shown = raw[1:] if raw[:1] in "+-" else raw
            return f"{shown}° {hemisphere_letter(val, axis)}"
        return _COORD_RE.sub(repl, seg)

    parts = re.split(r"(```[\s\S]*?```)", text or "")
    return "".join(p if p.startswith("```") else fix_seg(p) for p in parts)


def format_usd(amount: float) -> str:
    """Two decimals for prices >= $1, otherwise at least 4 significant digits (e.g. DOGE $0.07962)."""
    if amount >= 1:
        return f"${amount:,.2f}"
    decimals = max(4, 3 - int(math.floor(math.log10(amount)))) if amount > 0 else 4
    return f"${amount:.{decimals}f}"


def utc_et(dt: datetime) -> str:
    """'2026-10-20 19:30 UTC (15:30 EDT)': every live timestamp carries UTC and US Eastern time."""
    try:
        from zoneinfo import ZoneInfo
        et = dt.astimezone(ZoneInfo("America/New_York"))
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") + f" ({et.strftime('%Y-%m-%d %H:%M:%S')} {et.tzname()})"
    except Exception:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def utc_stamp() -> str:
    return utc_et(datetime.now(timezone.utc))


async def _crypto_quotes(symbol: str, label: str) -> List[Dict[str, Any]]:
    """Public spot quotes. Each venue fails on its own so one outage does not hide the others."""
    http = get_shared_http()
    quotes: List[Dict[str, Any]] = []

    async def coinbase() -> None:
        r = await http.get(f"https://api.coinbase.com/v2/prices/{symbol}-USD/spot", timeout=3.5)
        if r.status_code == 200:
            amt = float((r.json().get("data") or {}).get("amount") or 0)
            if amt > 0:
                quotes.append({"source": "Coinbase", "price": amt, "url": f"https://www.coinbase.com/price/{label.lower()}"})

    async def kraken() -> None:
        pair = "XBTUSD" if symbol == "BTC" else f"{symbol}USD"
        r = await http.get(f"https://api.kraken.com/0/public/Ticker?pair={pair}", timeout=3.5)
        if r.status_code == 200:
            res_d = (r.json() or {}).get("result") or {}
            if res_d:
                last_t = float(res_d[next(iter(res_d))]["c"][0])
                if last_t > 0:
                    quotes.append({"source": "Kraken", "price": last_t, "url": f"https://www.kraken.com/prices/{label.lower()}"})

    async def binance() -> None:
        r = await http.get("https://api.binance.com/api/v3/ticker/price", params={"symbol": f"{symbol}USDT"}, timeout=3.5)
        if r.status_code == 200:
            amt = float((r.json() or {}).get("price") or 0)
            if amt > 0:
                quotes.append({"source": "Binance", "price": amt, "url": f"https://www.binance.com/en/trade/{symbol}_USDT"})

    await asyncio.gather(coinbase(), kraken(), binance(), return_exceptions=True)
    return quotes


async def fetch_single_crypto_price(symbol: str, label: str) -> Optional[str]:
    cached = cache_get(f"crypto:{symbol}", 25.0)
    if cached:
        return cached
    try:
        quotes = await _crypto_quotes(symbol, label)
    except Exception:
        return None
    rec = reconcile_spot_prices(quotes)
    if not rec.get("ok"):
        return None
    stamp = utc_stamp()
    if not rec.get("agree"):
        parts = ", ".join(f"{q['source']} {format_usd(q['price'])}" for q in rec["quotes"])
        links = " ".join(f"[{q['source']}]({q['url']})" for q in rec["quotes"] if q.get("url"))
        res = f"• LIVE {label} ({symbol}-USD): sources disagree by more than 3% ({parts}), fetched {stamp}. Do not average them. {links}"
        cache_set(f"crypto:{symbol}", res)
        return res
    links = " ".join(f"[{q['source']}]({q['url']})" for q in rec["quotes"] if q.get("url"))
    res = f"• VERIFIED LIVE {label} ({symbol}-USD) SPOT PRICE: {format_usd(rec['price'])} USD (fetched {stamp}; {len(rec['quotes'])} public venues) — {links}"
    cache_set(f"crypto:{symbol}", res)
    return res


async def fetch_yahoo_finance_quote(ticker: str, label: str) -> Optional[str]:
    cached = cache_get(f"stock:{ticker}", 30.0)
    if cached:
        return cached
    try:
        http = get_shared_http()
        r = await http.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}?interval=1d&range=1d", timeout=3.5)
        if r.status_code == 200:
            meta = r.json().get("chart", {}).get("result", [{}])[0].get("meta", {})
            price = meta.get("regularMarketPrice")
            if price is not None:
                now_ts = time.time()
                reg = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
                is_open = bool(reg) and reg.get("start", 0) <= now_ts < reg.get("end", 0)
                mt = meta.get("regularMarketTime")
                when = utc_et(datetime.fromtimestamp(mt, timezone.utc)) if mt else utc_stamp()
                stale = bool(mt) and now_ts - mt > 1800
                kind = (f"delayed quote, last update {when} (market open)" if stale else f"live price as of {when}") if is_open else f"last close at {when} (market closed now; quote this as the last close, not a live level)"
                fx = ticker.endswith("=X")
                value = f"{price:.3f}% yield" if ticker == "^TNX" else (f"{price:,.2f} index points (an index level, not a dollar price)" if ticker.startswith("^") else (f"{price:.4f} (exchange rate)" if fx else f"${price:,.2f} USD" + (" per troy ounce" if ticker in ("GC=F", "SI=F") else " per barrel" if ticker in ("CL=F", "BZ=F") else "")))
                prev = meta.get("chartPreviousClose") or meta.get("previousClose")
                chg = f", change vs previous close {prev:,.{4 if fx else 2}f}: {(price - prev) / prev * 100:+.2f}%" if isinstance(prev, (int, float)) and prev else ""
                res = f"• VERIFIED MARKET QUOTE — {label} ({ticker}): {value}{chg}, {kind} — [Yahoo Finance](https://finance.yahoo.com/quote/{urllib.parse.quote(ticker)})"
                cache_set(f"stock:{ticker}", res)
                return res
    except Exception:
        pass
    return None


def drop_web_cites_on_resource_lines(text: str, res_urls: List[str], keep: Optional[List[int]] = None) -> str:
    """On a line that already links a verified registry page, a bare web citation [k] is replaced by that page, so each pill points to the
    page that backs the named model, repo or package rather than to a general article."""
    if not res_urls:
        return text
    out = []
    for line in (text or "").split("\n"):
        if any("(" + u + ")" in line for u in res_urls):
            line = re.sub(r"\s?(?<![\[\w])\[\s?(\d{1,2})\s?\](?!\()", lambda m: m.group(0) if int(m.group(1)) in (keep or []) else "", line)
        out.append(line)
    return "\n".join(out)


def count_rendered_sources(final: str, allowed_urls: List[str]) -> int:
    """Number of distinct fetched sources whose link appears in the reply (URLs compared without scheme, www, fragment or trailing slash)."""
    def norm(u: str) -> str:
        return re.sub(r"^https?://(?:www\.)?|#.*$|/+$", "", (u or "").strip()).lower()
    links = {norm(u) for u in re.findall(r"https?://[^\s)\]>\"']+", final or "")}
    return len({norm(u) for u in allowed_urls if norm(u) in links})


_WORLD_ZONES = [
    (r"new york|nyc|\beastern\b|\best\b|\bedt\b|boston|miami|atlanta|washington|toronto", "America/New_York", "New York"),
    (r"chicago|\bcentral time\b|\bcst\b|\bcdt\b|dallas|houston", "America/Chicago", "Chicago"),
    (r"denver|\bmountain time\b", "America/Denver", "Denver"),
    (r"phoenix|arizona", "America/Phoenix", "Phoenix"),
    (r"los angeles|\bla\b|san francisco|seattle|\bpacific time\b|\bpst\b|\bpdt\b|vancouver", "America/Los_Angeles", "Los Angeles"),
    (r"anchorage|alaska", "America/Anchorage", "Anchorage"),
    (r"honolulu|hawaii", "Pacific/Honolulu", "Honolulu"),
    (r"mexico city", "America/Mexico_City", "Mexico City"),
    (r"s[aã]o paulo|brazil", "America/Sao_Paulo", "Sao Paulo"),
    (r"london|\buk\b|britain|england", "Europe/London", "London"),
    (r"paris|france|berlin|germany|madrid|rome|amsterdam", "Europe/Paris", "Paris/Berlin"),
    (r"moscow", "Europe/Moscow", "Moscow"),
    (r"dubai", "Asia/Dubai", "Dubai"),
    (r"india|mumbai|delhi|kolkata", "Asia/Kolkata", "India"),
    (r"beijing|shanghai|china|hong kong|singapore", "Asia/Shanghai", "Beijing/Shanghai"),
    (r"tokyo|japan", "Asia/Tokyo", "Tokyo"),
    (r"seoul|korea", "Asia/Seoul", "Seoul"),
    (r"sydney|melbourne", "Australia/Sydney", "Sydney"),
    (r"brisbane", "Australia/Brisbane", "Brisbane"),
    (r"perth", "Australia/Perth", "Perth"),
    (r"auckland|new zealand", "Pacific/Auckland", "Auckland"),
]


def world_clock_telemetry(lower: str) -> Optional[str]:
    """Current date, time, weekday and DST state per named place, computed from the server clock and the IANA zone database."""
    if not re.search(r"\b(?:what(?:'s| is) (?:the )?(?:current |exact )?(?:date|time|day)\b(?! (?:does|did|will|would|when)\b)|what (?:date|time|day) is it|current (?:date|time|day)|time (?:is it|right now|now)|date and time|time and date|day of the week|daylight saving|\bdst\b|time zones?)\b", lower):
        return None
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(timezone.utc)
        rows = [f"UTC: {now.strftime('%Y-%m-%d %H:%M:%S')} UTC, {now.strftime('%A')}"]
        seen = set()
        for pat, zone, label in _WORLD_ZONES:
            if zone in seen or not re.search(pat, lower):
                continue
            seen.add(zone)
            t = now.astimezone(ZoneInfo(zone))
            dst = bool(t.dst())
            rows.append(f"{label} ({zone}): {t.strftime('%Y-%m-%d %H:%M:%S')} {t.tzname()} (UTC{t.strftime('%z')[:3]}:{t.strftime('%z')[3:]}), {t.strftime('%A')}, daylight saving time {'in effect' if dst else 'not in effect'}")
        return "• WORLD CLOCK (computed by the server from its clock and the IANA time zone database; state these exact values):\n" + "\n".join(rows)
    except Exception:
        return None


def weather_observation_label(observed: str, tz_name: str = "", tz_abbr: str = "") -> str:
    """Open-Meteo current.time is UTC unless timezone=auto was requested. Label the clock that was actually returned."""
    clock = (observed or "").strip()
    abbr = (tz_abbr or "").strip()
    name = (tz_name or "").strip()
    if abbr and abbr.upper() not in ("UTC", "GMT"):
        return f"{clock} {abbr}".strip()
    if name and name.upper() not in ("UTC", "GMT", "GMT+0"):
        return f"{clock} ({name})".strip()
    return f"{clock} UTC".strip()


_NOT_A_ROCKET = re.compile(
    r"^(?:mir|iss|tiangong|salyut|skylab|hubble|jwst|james webb|starlink|oneweb|gps|glonass|galileo|beidou|progress|cygnus)$",
    re.I,
)


def rocket_display_name(item: dict) -> str:
    """Vehicle name from the launch configuration. A station or payload such as Mir is not the rocket."""
    cfg = ((item or {}).get("rocket") or {}).get("configuration") or {}
    full = str(cfg.get("full_name") or "").strip()
    short = str(cfg.get("name") or "").strip()
    launch = str((item or {}).get("name") or "")
    left = launch.split("|", 1)[0].strip() if "|" in launch else ""
    mission = str(((item or {}).get("mission") or {}).get("name") or "").strip()

    def vehicle(s: str) -> bool:
        if not s or _NOT_A_ROCKET.match(s) or re.fullmatch(r"(?i)unknown|tbd|tba|n/?a", s):
            return False
        if mission and s.lower() == mission.lower() and left and left.lower() != s.lower():
            return False
        return True

    for cand in (full, short, left):
        if vehicle(cand):
            return cand
    return left or short or full or "Unknown rocket"


def space_news_terms(q_low: str) -> List[str]:
    """Search terms for Spaceflight News. An empty string asks for the latest articles, not a NASA-only search."""
    q_low = q_low or ""
    if "starship" in q_low:
        return ["Starship"]
    if "spacex" in q_low:
        return ["SpaceX"]
    if re.search(r"\bnasa\b", q_low) and not re.search(r"\bspace\b", q_low):
        return ["NASA"]
    return ["", "spaceflight"]


async def fetch_live_telemetry(user_text: str, trace_log: List[str]) -> Optional[str]:
    lower = user_text.lower()
    telemetry_lines: List[str] = []
    http = get_shared_http()

    crypto_catalog = [(["bitcoin", "btc"], "BTC", "Bitcoin"), (["solana", "sol"], "SOL", "Solana"), (["ethereum", "eth"], "ETH", "Ethereum"), (["dogecoin", "doge"], "DOGE", "Dogecoin"), (["xrp", "ripple"], "XRP", "XRP"), (["cardano", "ada"], "ADA", "Cardano"), (["litecoin", "ltc"], "LTC", "Litecoin"), (["polkadot"], "DOT", "Polkadot"), (["avalanche", "avax"], "AVAX", "Avalanche"), (["chainlink", "link token"], "LINK", "Chainlink"), (["polygon", "matic", "pol token"], "POL", "Polygon"), (["shiba inu", "shib"], "SHIB", "Shiba Inu"), (["tron", "trx"], "TRX", "TRON"), (["bnb", "binance coin"], "BNB", "BNB"), (["usdc"], "USDC", "USD Coin"), (["tether", "usdt"], "USDT", "Tether"), (["stellar", "xlm"], "XLM", "Stellar"), (["bitcoin cash", "bch"], "BCH", "Bitcoin Cash"), (["uniswap", "uni token"], "UNI", "Uniswap"), (["toncoin", "ton coin"], "TON", "Toncoin"), (["sui"], "SUI", "Sui"), (["pepe"], "PEPE", "Pepe")]
    matched_assets = [(sym, label) for kws, sym, label in crypto_catalog if any(re.search(rf"\b{kw}\b", lower) for kw in kws)]
    if matched_assets or re.search(r"\b(?:crypto|coin|token)s?\b", lower):
        for sym in re.findall(r"\(([A-Z]{2,6})\)", user_text):
            if sym not in [x for x, _ in matched_assets] and sym not in ("USD", "UTC", "EUR"):
                matched_assets.append((sym, sym))
    if matched_assets:
        prs = await asyncio.gather(*(fetch_single_crypto_price(s, l) for s, l in matched_assets), return_exceptions=True)
        got_crypto = False
        for pr in prs:
            if isinstance(pr, str) and pr:
                telemetry_lines.append(pr)
                got_crypto = True
        if got_crypto:
            trace_log.append(f"Live Crypto Spot ({', '.join(s for s, _ in matched_assets)})")
        else:
            telemetry_lines.append("• " + empty_live_note("crypto"))
            trace_log.append("Crypto Spot Empty")

    stock_catalog = [(["nvidia", "nvda"], "NVDA", "NVIDIA"), (["tesla", "tsla"], "TSLA", "Tesla"), (["apple stock", "aapl"], "AAPL", "Apple"), (["s&p 500", "s&p500", "sp500", "spy", "s and p 500"], "^GSPC", "S&P 500"), (["nasdaq", "qqq"], "^IXIC", "NASDAQ Composite"), (["dow jones", "djia", "the dow", "dow industrial", "dow 30", "dow index", "dow level"], "^DJI", "Dow Jones Industrial Average"), (["russell 2000", "russell2000"], "^RUT", "Russell 2000"), (["vix", "volatility index"], "^VIX", "CBOE Volatility Index"), (["nikkei"], "^N225", "Nikkei 225"), (["ftse 100", "ftse"], "^FTSE", "FTSE 100"), (["dax"], "^GDAXI", "DAX"), (["hang seng"], "^HSI", "Hang Seng"), (["gold price", "price of gold", "gold per", "gold spot", "gold futures", "xau", "gc=f"], "GC=F", "Gold Futures"), (["silver price", "price of silver", "silver per", "xag"], "SI=F", "Silver Futures"), (["crude oil", "wti", "cl=f", "oil price", "price of oil"], "CL=F", "WTI Crude Oil"), (["brent"], "BZ=F", "Brent Crude Oil"), (["natural gas"], "NG=F", "Natural Gas Futures"), (["eur/usd", "eurusd", "euro dollar", "euro to dollar", "euro exchange rate", "eur to usd"], "EURUSD=X", "EUR/USD"), (["gbp/usd", "gbpusd", "pound to dollar"], "GBPUSD=X", "GBP/USD"), (["usd/jpy", "usdjpy", "dollar to yen"], "JPY=X", "USD/JPY"), (["10-year", "10 year", "ten-year", "10yr", "10y treasury", "treasury yield", "^tnx", " tnx"], "^TNX", "US 10-Year Treasury Yield")]
    stock_ctx = re.search(r"\b(?:stocks?|shares?|share price|stock price|quote|ticker|market cap|trading)\b", lower)
    stock_catalog += [] if not stock_ctx else [([n, t.lower()], t, l) for n, t, l in (
        ("microsoft", "MSFT", "Microsoft"), ("amazon", "AMZN", "Amazon"), ("alphabet", "GOOGL", "Alphabet"), ("google", "GOOGL", "Alphabet"),
        ("meta platforms", "META", "Meta Platforms"), ("facebook", "META", "Meta Platforms"), ("netflix", "NFLX", "Netflix"), ("broadcom", "AVGO", "Broadcom"),
        ("berkshire hathaway", "BRK-B", "Berkshire Hathaway"), ("jpmorgan", "JPM", "JPMorgan Chase"), ("visa inc", "V", "Visa"), ("mastercard", "MA", "Mastercard"),
        ("walmart", "WMT", "Walmart"), ("exxon", "XOM", "Exxon Mobil"), ("johnson & johnson", "JNJ", "Johnson & Johnson"), ("procter & gamble", "PG", "Procter & Gamble"),
        ("eli lilly", "LLY", "Eli Lilly"), ("unitedhealth", "UNH", "UnitedHealth"), ("costco", "COST", "Costco"), ("oracle", "ORCL", "Oracle"),
        ("advanced micro devices", "AMD", "AMD"), ("intel", "INTC", "Intel"), ("salesforce", "CRM", "Salesforce"), ("adobe", "ADBE", "Adobe"),
        ("coca-cola", "KO", "Coca-Cola"), ("pepsico", "PEP", "PepsiCo"), ("disney", "DIS", "Disney"), ("boeing", "BA", "Boeing"), ("ibm", "IBM", "IBM"),
        ("palantir", "PLTR", "Palantir"), ("qualcomm", "QCOM", "Qualcomm"), ("cisco", "CSCO", "Cisco"), ("uber", "UBER", "Uber"), ("paypal", "PYPL", "PayPal"),
        ("goldman sachs", "GS", "Goldman Sachs"), ("bank of america", "BAC", "Bank of America"), ("chevron", "CVX", "Chevron"), ("tsmc", "TSM", "TSMC"),
        ("asml", "ASML", "ASML"), ("samsung", "005930.KS", "Samsung Electronics"), ("toyota", "TM", "Toyota"), ("alibaba", "BABA", "Alibaba"),
        ("starbucks", "SBUX", "Starbucks"), ("mcdonald's", "MCD", "McDonald's"), ("nike", "NKE", "Nike"), ("coinbase", "COIN", "Coinbase"))]
    matched_stocks = [(tkr, lbl) for kws, tkr, lbl in stock_catalog if any(re.search(r"(?<![a-z0-9])" + re.escape(kw.strip()) + r"(?![a-z0-9])", lower) for kw in kws)]
    for raw_t in re.findall(r"(?<![A-Za-z0-9^=])(\^?[A-Z]{1,6}(?:=[FX]|-USD)?)(?![A-Za-z0-9])", user_text):
        if ("=" in raw_t or raw_t.startswith("^")) and raw_t not in [t for t, _ in matched_stocks]:
            matched_stocks.append((raw_t, raw_t))
    if re.search(r"\b(?:price|prices|buy|buys|cost|costs|worth|today|current|spot|live|ounce|kilogram|kg|gram|barrel)\b", lower):
        for kw, tkr, lbl in (("gold", "GC=F", "Gold Futures"), ("silver", "SI=F", "Silver Futures"), ("platinum", "PL=F", "Platinum Futures"), ("copper", "HG=F", "Copper Futures"), ("(?:crude )?oil", "CL=F", "WTI Crude Oil")):
            if re.search(rf"\b{kw}\b", lower) and tkr not in [t for t, _ in matched_stocks] and not re.search(rf"\b{kw} (?:standard|medal|coast|rush)\b", lower):
                matched_stocks.append((tkr, lbl))
    crypto_syms = {sym for _, sym, _ in crypto_catalog}
    if matched_assets:
        crypto_syms |= {sym for sym, _ in matched_assets}
        matched_stocks = [(t, l) for t, l in matched_stocks if t not in crypto_syms]
    if stock_ctx and not (matched_assets and not re.search(r"\bstocks?\b|\bshares?\b", lower)):
        for pt in re.findall(r"\(([A-Z]{1,5}(?:\.[A-Z])?)\)", user_text):
            if pt not in [t for t, _ in matched_stocks] and pt not in ("USD", "EUR", "UTC", "ET", "EDT", "EST", "GDP", "CEO", "AI", "BTC", "ETH", "SOL", "ADA", "LTC", "XRP", "DOGE"):
                matched_stocks.append((pt, pt))
    if matched_stocks:
        srs = await asyncio.gather(*(fetch_yahoo_finance_quote(t, l) for t, l in matched_stocks), return_exceptions=True)
        for sr in srs:
            if isinstance(sr, str) and sr:
                telemetry_lines.append(sr)
        if any(isinstance(sr, str) and sr for sr in srs):
            trace_log.append(f"Live Market Ticker ({', '.join(t for t, _ in matched_stocks)})")

    weather_match = re.search(
        r"\b(?:weather|temperature|forecast|wind(?:\s+speed)?)\s+(?:in|at|for)\s+([A-Za-z][A-Za-z\s\-\.]{1,28}?)(?=\s*(?:,|\.|;|\?|!|\band\b|\bwith\b|\bright\b|\bnow\b|\btoday\b|\bcurrently\b|$))",
        user_text, flags=re.IGNORECASE,
    )
    if weather_match:
        city = weather_match.group(1).strip(" ,.;?!")
        try:
            gr = await http.get(f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(city)}&count=1", timeout=3.8)
            if gr.status_code == 200 and gr.json().get("results"):
                loc = gr.json()["results"][0]
                lat, lon = loc["latitude"], loc["longitude"]
                wr = await http.get(f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,surface_pressure&timezone=auto", timeout=3.8)
                if wr.status_code == 200:
                    payload = wr.json()
                    cur = payload.get("current", {})
                    tc = cur.get("temperature_2m")
                    tf = round(tc * 9 / 5 + 32, 1) if isinstance(tc, (int, float)) else None
                    observed = weather_observation_label(cur.get("time") or "", payload.get("timezone") or "", payload.get("timezone_abbreviation") or "")
                    telemetry_lines.append(
                        f"• VERIFIED LIVE WEATHER FOR {loc.get('name')}, {loc.get('country', '')} ({format_lat_lon(lat, lon)}): "
                        f"Temperature = {tc} °C ({tf} °F), Humidity = {cur.get('relative_humidity_2m')}%, "
                        f"Wind = {cur.get('wind_speed_10m')} km/h, Pressure = {cur.get('surface_pressure')} hPa, "
                        f"observation time {observed}, fetched {utc_stamp()} — [Open-Meteo Live API](https://open-meteo.com/)"
                    )
                    trace_log.append(f"Open-Meteo Weather ({loc.get('name')})")
                else:
                    telemetry_lines.append("• " + empty_live_note("weather"))
                    trace_log.append("Weather Empty")
            else:
                telemetry_lines.append("• " + empty_live_note("weather"))
                trace_log.append("Weather Empty")
        except Exception:
            telemetry_lines.append("• " + empty_live_note("weather"))
            trace_log.append("Weather Empty")

    space_ctx = re.search(r"\b(?:spacex|starship|falcon|nasa|rockets?|artemis|starbase|ula|blue origin|new glenn|rocket lab|electron|soyuz|ariane|vulcan|isro|esa|jaxa|cnsa|satellites?|starlink|iss|orbit(?:al)?|spacecraft|space)\b", lower)
    if space_ctx and re.search(r"\b(?:launch(?:es|ed|ing)?|lift-?off|next|upcoming|scheduled|flight|mission)\b|spacex|starship", lower) and not re.search(r"\bprojectile|\bthrown\b|\bball\b|\bat \d+(?:\.\d+)?\s*m/s\b.*°|above (?:the )?horizontal", lower):
        wants_past = bool(re.search(r"\b(?:last|previous|recent|latest|past|already (?:flown|launched)|completed|flew)\b", lower))
        wants_next = bool(re.search(r"\b(?:next|upcoming|scheduled|future)\b", lower))
        modes = [True, False] if wants_past and wants_next else ([True] if wants_past else [False])
        search = next((q for k, q in (("starship", "Starship"), ("spacex", "SpaceX"), ("falcon", "Falcon"), ("artemis", "Artemis"), ("rocket lab", "Rocket Lab"), ("electron", "Electron"), ("blue origin", "Blue Origin"), ("new glenn", "New Glenn"), ("ula", "ULA")) if re.search(rf"\b{k}\b", lower)), "")
        for past in modes:
            url = f"https://ll.thespacedevs.com/2.2.0/launch/{'previous' if past else 'upcoming'}/?limit=25&mode=normal" + (f"&search={urllib.parse.quote(search)}" if search else "")
            try:
                items = cache_get(f"ll2:{url}", 600.0)
                if items is None:
                    r = await http.get(url, timeout=5.0)
                    items = r.json().get("results", []) if r.status_code == 200 else []
                    if items:
                        cache_set(f"ll2:{url}", items)
                rows = []
                if not past:
                    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M")
                    items = [it for it in items if (it.get("net") or "9999")[:16] >= cutoff and ((it.get("status") or {}).get("abbrev") not in ("Success", "Failure", "Partial Failure"))]
                nums = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
                nm = re.search(r"\b(?:next|upcoming|last|previous|recent)\s+(\d{1,2}|two|three|four|five|six|seven|eight|nine|ten)\b", lower)
                want = min(20, max(6, int(nums.get(nm.group(1), nm.group(1))) + 2)) if nm else 8
                for item in items[:want]:
                    net = (item.get("net") or "")[:16].replace("T", " ") + " UTC"
                    try:
                        from zoneinfo import ZoneInfo
                        et = datetime.strptime(net[:16], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).astimezone(ZoneInfo("America/New_York"))
                        net += f" ({et.strftime('%Y-%m-%d %H:%M')} {et.tzname()})"
                    except Exception:
                        pass
                    status = (item.get("status") or {}).get("name", "Scheduled")
                    pad = item.get("pad") or {}
                    rocket = rocket_display_name(item)
                    provider = (item.get("launch_service_provider") or {}).get("name", "")
                    mission = item.get("mission") or {}
                    orbit = (mission.get("orbit") or {}).get("abbrev", "")
                    slug = item.get("slug") or ""
                    page = f"https://spacelaunchnow.app/launch/{slug}" if slug else (f"https://ll.thespacedevs.com/2.2.0/launch/{item['id']}/" if item.get("id") else "")
                    mname = mission.get("name") or item.get("name") or ""
                    if not mname or re.search(r"unknown payload|^tbd$|^tba$", mname, flags=re.IGNORECASE):
                        mname = f"{rocket or 'Rocket'} launch (payload not yet announced)"
                    rows.append(
                        f"{len(rows) + 1}. Mission: {mname}" + (f" | Link: [{mname[:60]} launch page on Space Launch Now]({page})" if page else "") + f" | Rocket: {rocket} | Provider: {provider} | "
                        f"Site: {pad.get('name', '')}, {(pad.get('location') or {}).get('name', '')} | NET: {net} | Status: {status}" + (f" | Orbit: {orbit}" if orbit else "")
                    )
                if rows:
                    telemetry_lines.append(
                        f"• LAUNCH LIBRARY 2 {'RECENT' if past else 'UPCOMING'} LAUNCHES (fetched {utc_stamp()}, ordered by date; this IS live data, answer from it; list every row up to the number the user asked for, including rows whose payload is not yet announced; every row you list must state its Rocket, Provider and launch pad (Site) exactly as given here, including Starlink and repeat-mission rows) — source: [Launch Library 2](https://ll.thespacedevs.com/2.2.0/launch/{'previous' if past else 'upcoming'}/)\n" + "\n".join(rows)
                    )
                    trace_log.append("Launch Library 2 Telemetry")
            except Exception:
                pass

    wc = None if telemetry_lines else world_clock_telemetry(lower)
    if wc:
        telemetry_lines.append(wc)
        trace_log.append("World Clock")
    return normalize_coordinate_hemispheres("VERIFIED LIVE TELEMETRY (fetched this second by the server; it is the live data you have, so use these exact values and never say live data is missing for items listed here):\n" + "\n".join(telemetry_lines)) if telemetry_lines else None


async def universal_web_and_entity_search(queries: List[str], max_total: int = 8) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    http = get_shared_http()

    async def search_single_vector(q_raw: str) -> List[Dict[str, Any]]:
        q_clean = " ".join(re.sub(r"[^a-zA-Z0-9\s\-]", " ", q_raw).split()[:7])
        if not q_clean:
            return []
        cached = cache_get(f"uweb:{q_clean.lower()}", 120.0)
        if cached:
            return cached
        vec_out: List[Dict[str, Any]] = []
        q_enc = urllib.parse.quote_plus(q_clean)
        try:
            primary = await run4.search_web(q_clean, limit=5)
            vec_out.extend(primary)
        except Exception:
            pass
        try:
            dr = await http.post("https://lite.duckduckgo.com/lite/", data={"q": q_clean}, timeout=4.0)
            if dr.status_code == 200:
                links = re.findall(r'<a[^>]+class=[\'"]result-link[\'"][^>]+href=[\'"]([^\'"]+)[\'"][^>]*>(.*?)</a>', dr.text, re.I | re.S)
                snips = re.findall(r'<td[^>]+class=[\'"]result-snippet[\'"][^>]*>(.*?)</td>', dr.text, re.I | re.S)
                for i in range(min(len(links), len(snips), 5)):
                    raw_u, raw_t = links[i]
                    u = urllib.parse.parse_qs(urllib.parse.urlparse(raw_u).query).get("uddg", [raw_u])[0] if "uddg=" in raw_u else raw_u
                    if u.startswith("http"):
                        vec_out.append({"title": clean_html(raw_t, 110), "url": u, "snippet": clean_html(snips[i], 360), "site": urllib.parse.urlparse(u).netloc})
        except Exception:
            pass
        try:
            rr = await http.get(f"https://www.reddit.com/search.json?q={q_enc}&sort=relevance&t=all&limit=3", timeout=4.0)
            if rr.status_code == 200:
                for child in rr.json().get("data", {}).get("children", [])[:3]:
                    d = child.get("data", {})
                    sub = d.get("subreddit_name_prefixed", "r/Reddit")
                    title = unescape(d.get("title", ""))
                    if title:
                        vec_out.append({"title": f"Reddit ({sub}): {title[:200]}", "url": f"https://www.reddit.com{d.get('permalink', '')}", "snippet": f"[{sub}] {title} — {clean_html(d.get('selftext', ''), 280)}", "site": "reddit.com"})
        except Exception:
            pass
        try:
            wr = await http.get(f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={q_enc}&format=json&utf8=&srlimit=2", timeout=4.0)
            if wr.status_code == 200:
                for item in wr.json().get("query", {}).get("search", [])[:2]:
                    pt = item.get("title", "")
                    if pt:
                        vec_out.append({"title": f"Wikipedia: {pt}", "url": f"https://en.wikipedia.org/wiki/{urllib.parse.quote(pt.replace(' ', '_'))}", "snippet": clean_html(item.get("snippet", ""), 360), "site": "en.wikipedia.org"})
        except Exception:
            pass
        if re.search(r"\b(?:news|latest|ai|github|programming|software|startup|release)\b", q_raw, re.I):
            try:
                hr = await http.get("https://hn.algolia.com/api/v1/search", params={"query": q_clean, "tags": "story", "hitsPerPage": 3}, timeout=4.0)
                if hr.status_code == 200:
                    for hit in (hr.json() or {}).get("hits") or []:
                        title = (hit.get("title") or "").strip()
                        if not title:
                            continue
                        story = hit.get("url") or (f"https://news.ycombinator.com/item?id={hit.get('objectID')}" if hit.get("objectID") else "")
                        if story.startswith("http"):
                            created = hit.get("created_at") or ""
                            vec_out.append({"title": f"Hacker News: {title[:180]}", "url": story, "snippet": f"{title} ({created[:10]})", "site": urllib.parse.urlparse(story).netloc or "news.ycombinator.com", "ts": parse_rss_timestamp(created)})
            except Exception:
                pass
        if vec_out:
            cache_set(f"uweb:{q_clean.lower()}", vec_out)
        return vec_out

    batches = await asyncio.gather(*(search_single_vector(q) for q in queries[:3]), return_exceptions=True)
    for b in batches:
        if isinstance(b, list):
            results.extend(b)
    unique, seen = [], set()
    for s in results:
        u = s.get("url", "")
        if u and u not in seen:
            seen.add(u)
            unique.append(s)
    return unique[:max_total]


FULL_NAMES: Dict[Tuple[str, str], str] = {}


def expand_known_initials(text: str) -> str:
    """'R. Nadolny' becomes 'Rudolf Nadolny' when a lookup for this answer's sources resolved that exact initial and surname."""
    return re.sub(r"\b([A-Z])\.\s?([A-Z][a-z]+)\b", lambda m: FULL_NAMES.get((m.group(1), m.group(2)), m.group(0)), text) if FULL_NAMES else text


async def diplomat_full_name(nat: str, ini: str, sur: str) -> Optional[str]:
    """Full name for 'German Minister R. Nadolny'-style references: Wikidata search (then Wikipedia), retried, cached for a day."""
    ck = f"dipname:{nat}:{ini}:{sur}"
    hit = cache_get(ck, 86400.0)
    if hit:
        FULL_NAMES[(ini, sur)] = hit
        return hit
    http = get_shared_http()
    ua = {"User-Agent": "DaedalusBot/1.2 (https://daedalus.onrender.com)"}
    pat = rf"{ini}[a-zäöüé]+(?: [A-Z][a-z]+)? {sur}"
    for attempt in range(3):
        try:
            r = await http.get("https://www.wikidata.org/w/api.php", params={"action": "query", "list": "search", "srsearch": f"{sur} {nat} diplomat", "format": "json", "srlimit": 5}, timeout=3.0, headers=ua)
            ids = "|".join(h["title"] for h in r.json()["query"]["search"])
            if ids:
                e = (await http.get("https://www.wikidata.org/w/api.php", params={"action": "wbgetentities", "ids": ids, "props": "labels|descriptions", "languages": "en", "format": "json"}, timeout=3.0, headers=ua)).json()["entities"]
                for v in e.values():
                    lab, desc = v.get("labels", {}).get("en", {}).get("value", ""), v.get("descriptions", {}).get("en", {}).get("value", "")
                    if re.fullmatch(pat, lab) and re.search(r"diplomat|ambassador|envoy|politician", desc, flags=re.I):
                        cache_set(ck, lab)
                        FULL_NAMES[(ini, sur)] = lab
                        return lab
            r = await http.get("https://en.wikipedia.org/w/api.php", params={"action": "query", "list": "search", "srsearch": f"{sur} {nat} diplomat ambassador", "format": "json", "srlimit": 3}, timeout=3.0, headers=ua)
            lab = next((h["title"] for h in r.json()["query"]["search"] if re.fullmatch(pat, h["title"])), None)
            if lab:
                cache_set(ck, lab)
                FULL_NAMES[(ini, sur)] = lab
                return lab
            return None
        except Exception:
            await asyncio.sleep(0.4 * (attempt + 1))
    return None


async def nobel_sources(text: str) -> List[Dict[str, Any]]:
    """NobelPrize.org laureate pages (facts, Q&A, banquet speech) for a Nobel question naming a laureate and a prize year."""
    t = text or ""
    if not re.search(r"\bnobel\b", t, flags=re.I):
        return []
    ym = re.search(r"\b(19\d\d|20\d\d)\b", t)
    fm = re.search(r"\b(physics|chemistry|medicine|physiology|literature|peace|economic)", t, flags=re.I)
    names = [n for n in re.findall(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+", t) if "Nobel" not in n and "Prize" not in n]
    if not (ym and fm):
        return []
    field = {"physiology": "medicine", "economic": "economic-sciences"}.get(fm.group(1).lower(), fm.group(1).lower())
    http = get_shared_http()
    if not names:
        # No laureate named ("Who won the 2023 Nobel Prize in Physics?"): the prize-level pages name the laureates and the work.
        prize: List[Dict[str, Any]] = []
        for page, title in (("press-release", "Press release"), ("summary", "Summary"), ("popular-information", "Popular information")):
            url = f"https://www.nobelprize.org/prizes/{field}/{ym.group(1)}/{page}/"
            try:
                r = await http.get(url, timeout=4.0, headers={"User-Agent": "Mozilla/5.0 (DaedalusBot/1.2)"}, follow_redirects=True)
                if r.status_code != 200:
                    continue
                body = re.sub(r"(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", r.text)
                body = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))).strip()
                km = re.search(r"[^.]{0,200}\b(?:has (?:today )?decided to award|was awarded|awarded jointly|for (?:experimental|their|his|her) )", body)
                body = body[km.start():] if km else body
                if len(body) > 200:
                    prize.append({"title": f"The Nobel Prize in {fm.group(1).title()} {ym.group(1)} – {title} (NobelPrize.org)", "url": url, "snippet": body[:420], "content": body[:3000], "site": "nobelprize.org", "ts": 170.0})
            except Exception:
                continue
        # Every laureate must reach the answer: the summary's award sentence lists all of them, so it leads the sources.
        for src in prize:
            am = re.search(r"\bwas awarded (?:jointly )?(?:with one half )?to ([^\"“”]{3,240}?)\s*[\"“]([^\"”]{5,240})[\"”]", src["content"])
            if am:
                fact = f"The Nobel Prize in {fm.group(1).title()} {ym.group(1)} was awarded to {am.group(1).strip()} \"{am.group(2).strip()}\"."
                prize.insert(0, {"title": f"The Nobel Prize in {fm.group(1).title()} {ym.group(1)} – Laureates (NobelPrize.org)", "url": src["url"], "snippet": fact[:420],
                                 "content": "Include each of these facts in the answer and name every laureate listed here: " + fact, "site": "nobelprize.org", "ts": 170.0})
                break
        return prize
    sur = names[0].split()[-1].lower()
    out: List[Dict[str, Any]] = []
    keys: List[str] = []
    for page, title in (("questions-and-answers", "Questions and answers"), ("speech", "Banquet speech"), ("facts", "Facts"), ("lecture", "Nobel Lecture")):
        url = f"https://www.nobelprize.org/prizes/{field}/{ym.group(1)}/{sur}/{page}/"
        try:
            r = await http.get(url, timeout=4.0, headers={"User-Agent": "Mozilla/5.0 (DaedalusBot/1.2)"}, follow_redirects=True)
            if r.status_code != 200:
                continue
            body = re.sub(r"(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", r.text)
            body = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))).strip()
            km = re.search(r"[^.]{0,200}\b(?:unable to be present|could not attend|on (?:his|her) behalf|was awarded|for (?:his|her) (?:discovery|services))", body)
            key = " ".join(dict.fromkeys(re.findall(r"(?:[^.?]|(?<=\b[A-Z])\.){0,200}\b(?:announced|reserved prize|delivered|Award Ceremony|read by|on (?:his|her) behalf|Nobel Lecture on)\b(?:[^.?]|(?<=\b[A-Z])\.){0,200}[.?]", body)))[:1200]
            if km:
                body = body[km.start():]
            body = (key + " " + body) if key else body
            keys.append(key) if key else None
            if len(body) > 200:
                out.append({"title": f"{names[0]} – {title} (NobelPrize.org)", "url": url, "snippet": body[:420], "content": body[:3000], "site": "nobelprize.org", "ts": 170.0})
        except Exception:
            continue
    if keys:
        cer = f"https://www.nobelprize.org/prizes/{field}/{ym.group(1)}/ceremony-speech/"
        try:
            r = await http.get(cer, timeout=4.0, headers={"User-Agent": "Mozilla/5.0 (DaedalusBot/1.2)"}, follow_redirects=True)
            if r.status_code == 200:
                cb = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", r.text))))
                keys.extend(re.findall(r"[^.*]{0,40}\b(?:was announced on|could not|on (?:his|her) behalf)\b[^.*]{0,200}\.", cb)[:3])
        except Exception:
            pass
        for nat, ini, sur in set(re.findall(r"\b(German|French|British|American|Swedish|Danish|Norwegian|Dutch|Italian|Austrian|Swiss)\s+(?:Minister|Ambassador|Envoy)\s+([A-Z])\.\s+([A-Z][a-z]+)", " ".join(keys))):
            full = await diplomat_full_name(nat, ini, sur)
            if full:
                keys.append(f"The {nat} Minister {ini}. {sur} is {full}, the {nat} ambassador to Sweden at the time (Wikidata: {full}).")
        kf = " ".join(sorted(keys, key=lambda k: "Wikidata:" not in k)) + " (Diplomatic note: in this era a 'Minister' accredited to a country was the head of the diplomatic mission there, i.e. the ambassador; state such a person as the ambassador to that country.)"
        out.insert(0, {"title": f"{names[0]} – Key dates and presentation (NobelPrize.org)", "url": out[0]["url"], "snippet": kf[:420], "content": "Include each of these facts in the answer: " + kf, "site": "nobelprize.org", "ts": 170.0})
    return out


async def wiki_entity_sources(text: str) -> List[Dict[str, Any]]:
    """Wikipedia pages for the named entities in the user's own question (multi-word proper names first)."""
    http = get_shared_http()
    names = re.findall(r"\b[A-Z][\wø-ÿ'’]+(?:\s+[A-Z][\wø-ÿ'’]+)+|(?<=\s)[A-Z][a-zø-ÿ]{2,}\b", text or "")
    names = [n for n in dict.fromkeys(names) if n.split()[0] not in ("Who", "What", "When", "Where", "Which", "How", "Why", "Cite", "Give", "Answer", "Right")]
    terms = re.findall(r"\b(?:speed of light|[a-z]+ (?:effect|law|constant|theorem|equation|experiment|mission|war|treaty|prize))\b", (text or "").lower())
    qs = [" ".join(names[:3] + terms[:1])] if names else []
    out: List[Dict[str, Any]] = []
    for q in qs[:1]:
        try:
            r = await http.get("https://en.wikipedia.org/w/api.php", params={"action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": 3, "prop": "extracts|info", "inprop": "url", "exintro": 1, "explaintext": 1, "exchars": 2400, "format": "json"},
                               headers={"User-Agent": "DaedalusBot/1.2 (https://astrovect.online; buxai@astrovect.online)"}, timeout=4.0)
            if r.status_code == 200:
                for pg in sorted(((r.json().get("query") or {}).get("pages") or {}).values(), key=lambda pg: pg.get("index", 9)):
                    if pg.get("fullurl") and pg.get("extract"):
                        out.append({"title": f"{pg.get('title', '')} (Wikipedia)", "url": pg["fullurl"], "snippet": pg["extract"][:420], "content": pg["extract"], "site": "en.wikipedia.org", "ts": 160.0 - pg.get("index", 0)})
        except Exception:
            pass
    return out


def _clock_ts(src: Dict[str, Any]) -> float:
    try:
        stamp = float(src.get("ts") or 0)
    except (TypeError, ValueError):
        return 0.0
    return stamp if stamp >= 1_000_000_000 else 0.0


def _source_domain_key(src: Dict[str, Any]) -> str:
    host = (urllib.parse.urlparse(src.get("url") or "").hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.endswith("news.google.com"):
        return (src.get("site") or host or "news").lower()
    return host or (src.get("site") or "source").lower()


def _direct_article(src: Dict[str, Any]) -> int:
    host = (urllib.parse.urlparse(src.get("url") or "").hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if not host or host.endswith("news.google.com") or host == "bing.com" or host.endswith(".bing.com"):
        return 0
    return 1


def _relevance_hits(src: Dict[str, Any], query: str) -> int:
    words = {w for w in re.findall(r"[a-z0-9]{4,}", (query or "").lower()) if w not in _NEWS_NOISE}
    if not words:
        return 0
    hay = ((src.get("title") or "") + " " + (src.get("snippet") or "")).lower()
    return sum(1 for w in words if w[:6] in hay)


def _take_diverse(sources: List[Dict[str, Any]], limit: int, per_domain: int = 2) -> List[Dict[str, Any]]:
    picked: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    for src in sources:
        if len(picked) >= limit:
            break
        key = _source_domain_key(src)
        if counts.get(key, 0) >= per_domain:
            continue
        counts[key] = counts.get(key, 0) + 1
        picked.append(src)
    return picked


def rank_live_sources(sources: List[Dict[str, Any]], query: str, limit: int, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Fresh questions lead with clock-dated articles, at most two per domain.
    Undated pages fill only when fewer than three dated sources survived. Evergreen questions keep recency order."""
    now_s = time.time() if now is None else float(now)
    fresh_q = bool(re.search(r"\b(?:today|latest|breaking|right now|this morning)\b", query or "", re.I))
    dated: List[Dict[str, Any]] = []
    undated: List[Dict[str, Any]] = []
    for src in sources or []:
        if not src.get("url"):
            continue
        stamp = _clock_ts(src)
        if stamp:
            if not news_item_fresh(stamp, query, now=now_s):
                continue
            dated.append(src)
        else:
            undated.append(src)
    dated.sort(key=lambda s: (_direct_article(s), _clock_ts(s), _relevance_hits(s, query)), reverse=True)
    if fresh_q:
        picked = _take_diverse(dated, limit)
        if len(picked) < 3:
            undated.sort(key=lambda s: (_relevance_hits(s, query), float(s.get("ts") or 0)), reverse=True)
            picked = _take_diverse(picked + undated, limit)
        return picked[:limit]
    pool = dated + undated
    pool.sort(key=lambda s: (_clock_ts(s), float(s.get("ts") or 0), _relevance_hits(s, query)), reverse=True)
    return _take_diverse(pool, limit)


def assemble_news_sources(groups: List[List[Dict[str, Any]]], query: str, limit: int = 8, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Dedupe several provider lists and rank them. Used by the news fetch and by tests."""
    flat: List[Dict[str, Any]] = []
    seen = set()
    for group in groups or []:
        for src in group or []:
            url = src.get("url") or ""
            if url and url not in seen:
                seen.add(url)
                flat.append(src)
    return rank_live_sources(flat, query, limit, now=now)


def parse_gdelt_seendate(raw: str) -> float:
    s = (raw or "").strip()
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%d%H%M%S"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return parse_rss_timestamp(s)


def articles_from_gdelt(payload: Any, limit: int = 8) -> List[Dict[str, Any]]:
    arts = payload.get("articles") if isinstance(payload, dict) else None
    out: List[Dict[str, Any]] = []
    for art in arts or []:
        url = str(art.get("url") or "").strip()
        title = str(art.get("title") or "").strip()
        if not url.startswith("http") or not title or "news.google.com" in url:
            continue
        out.append({
            "title": title[:200],
            "url": url,
            "snippet": title[:350],
            "site": art.get("domain") or urllib.parse.urlparse(url).netloc,
            "ts": parse_gdelt_seendate(str(art.get("seendate") or "")),
        })
        if len(out) >= limit:
            break
    return out


def articles_from_hn(payload: Any, limit: int = 6) -> List[Dict[str, Any]]:
    hits = payload.get("hits") if isinstance(payload, dict) else None
    out: List[Dict[str, Any]] = []
    for hit in hits or []:
        title = str(hit.get("title") or "").strip()
        if not title:
            continue
        story = hit.get("url") or (f"https://news.ycombinator.com/item?id={hit.get('objectID')}" if hit.get("objectID") else "")
        if not str(story).startswith("http"):
            continue
        created = str(hit.get("created_at") or "")
        out.append({
            "title": f"Hacker News: {title[:180]}",
            "url": story,
            "snippet": f"{title} ({created[:10]})",
            "site": urllib.parse.urlparse(story).netloc or "news.ycombinator.com",
            "ts": parse_rss_timestamp(created),
        })
        if len(out) >= limit:
            break
    return out


async def fetch_gdelt_news(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    """GDELT DOC. Fail-soft: a 429 or a non-JSON body contributes nothing and the other providers still run."""
    q = " ".join(re.findall(r"[A-Za-z0-9][A-Za-z0-9'+-]{2,}", query or ""))[:140]
    if len(q) < 3:
        return []
    fresh = bool(re.search(r"\b(?:today|latest|breaking|right now|this morning)\b", query or "", re.I))
    try:
        http = get_shared_http()
        r = await http.get(
            "https://api.gdeltproject.org/api/v2/doc/doc",
            params={"query": q, "mode": "ArtList", "maxrecords": str(min(12, max(limit, 1))), "format": "json", "sort": "DateDesc", "timespan": "2d" if fresh else "14d"},
            timeout=4.0,
            headers={"User-Agent": "DaedalusBot/1.2 (https://astrovect.online)"},
        )
        if r.status_code != 200:
            return []
        return articles_from_gdelt(r.json(), limit)
    except Exception:
        return []


async def fetch_hn_stories(query: str, limit: int = 6) -> List[Dict[str, Any]]:
    q = " ".join(re.findall(r"[A-Za-z0-9][A-Za-z0-9'+-]{2,}", query or ""))[:120]
    if len(q) < 3:
        return []
    endpoint = "search_by_date" if bool(re.search(r"\b(?:today|latest|breaking|right now|this morning|news)\b", query or "", re.I)) else "search"
    try:
        http = get_shared_http()
        r = await http.get(f"https://hn.algolia.com/api/v1/{endpoint}", params={"query": q, "tags": "story", "hitsPerPage": min(8, max(limit, 1))}, timeout=4.0)
        if r.status_code != 200:
            return []
        return articles_from_hn(r.json(), limit)
    except Exception:
        return []


async def execute_python_rag(query: str, max_sources: int = 6, deep_niche: bool = True, crawl_count: int = 1) -> List[Dict[str, Any]]:
    sources: List[Dict[str, Any]] = []
    q_low = query.lower()
    http = get_shared_http()
    try:
        primary = await run4.search_web(query, limit=min(8, max(4, int(max_sources or 4))))
        sources.extend(primary)
    except Exception:
        pass
    newsish = _query_is_news(query)
    feed_n = 8 if newsish else 5

    if any(k in q_low for k in ["spacex", "starship", "nasa", "rocket", "launch", "orbit", "space"]):
        before = len(sources)
        for st in space_news_terms(q_low):
            url = "https://api.spaceflightnewsapi.net/v4/articles/?limit=5&ordering=-published_at"
            if st:
                url += "&search=" + urllib.parse.quote(st)
            try:
                r = await http.get(url, timeout=4.0)
                if r.status_code == 200:
                    for item in r.json().get("results", [])[:5]:
                        pub = item.get("published_at", "")
                        sources.append({"title": f"{item.get('title', '')} ({pub[:10]})", "url": item.get("url", ""), "snippet": item.get("summary", "")[:380], "site": item.get("news_site", "Spaceflight"), "ts": parse_rss_timestamp(pub)})
            except Exception:
                pass
            if len(sources) > before:
                break
        if len(sources) == before:
            for feed in ("https://www.nasa.gov/rss/dyn/breaking_news.rss", "https://www.space.com/feeds/all"):
                try:
                    r = await http.get(feed, timeout=4.0)
                    if r.status_code != 200 or not r.text:
                        continue
                    for item in ET.fromstring(r.text).findall(".//item")[:5]:
                        title = unescape(re.sub(r"<[^>]+>", "", item.findtext("title") or "")).strip()
                        link = (item.findtext("link") or "").strip()
                        desc = unescape(re.sub(r"<[^>]+>", "", item.findtext("description") or "")).strip()
                        pub = (item.findtext("pubDate") or "").strip()
                        if title and link:
                            sources.append({"title": f"{title} ({pub[:16]})", "url": link, "snippet": desc[:350], "site": urllib.parse.urlparse(link).netloc or "Spaceflight", "ts": parse_rss_timestamp(pub)})
                    if len(sources) > before:
                        break
                except Exception:
                    pass
    try:
        r = await http.get(f"https://www.bing.com/news/search?q={urllib.parse.quote_plus(query)}&format=rss", timeout=4.0)
        if r.status_code == 200:
            for item in ET.fromstring(r.text).findall(".//item")[:feed_n]:
                title = unescape(re.sub(r'<[^>]+>', '', item.findtext("title") or "")).strip()
                link = (item.findtext("link") or "").strip()
                if "url=" in link:
                    link = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [link])[0]
                desc = unescape(re.sub(r'<[^>]+>', '', item.findtext("description") or "")).strip()
                pub = (item.findtext("pubDate") or "").strip()
                if title and link:
                    sources.append({"title": f"{title} ({pub[:16]})", "url": link, "snippet": desc[:350], "site": urllib.parse.urlparse(link).netloc or "News", "ts": parse_rss_timestamp(pub)})
    except Exception:
        pass
    try:
        r = await http.get(f"https://news.google.com/rss/search?q={urllib.parse.quote_plus(query)}&hl=en-US&gl=US&ceid=US:en", timeout=4.0)
        if r.status_code == 200:
            for item in ET.fromstring(r.text).findall(".//item")[:feed_n]:
                title = unescape(re.sub(r'<[^>]+>', '', item.findtext("title") or "")).strip()
                link = (item.findtext("link") or "").strip()
                desc = unescape(re.sub(r'<[^>]+>', '', item.findtext("description") or "")).strip()
                pub = (item.findtext("pubDate") or "").strip()
                publisher = item.findtext("source") or "News"
                if title and link:
                    sources.append({"title": f"{title} ({pub[:16]})", "url": link, "snippet": desc[:350], "site": publisher, "ts": parse_rss_timestamp(pub)})
    except Exception:
        pass
    if deep_niche:
        try:
            r = await http.get(f"https://export.arxiv.org/api/query?search_query=all:{urllib.parse.quote_plus(query)}&start=0&max_results=3&sortBy=relevance", timeout=4.2)
            if r.status_code == 200:
                ns = {"atom": "http://www.w3.org/2005/Atom"}
                for entry in ET.fromstring(r.text).findall("atom:entry", ns)[:3]:
                    t = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "")).strip()
                    s = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ns) or "")).strip()
                    l = (entry.findtext("atom:id", "", ns) or "").strip().replace("http://", "https://")
                    p = (entry.findtext("atom:published", "", ns) or "")[:10]
                    if t and l:
                        sources.append({"title": f"ArXiv Paper ({p}): {t[:200]}", "url": l, "snippet": s[:420], "site": "arxiv.org", "ts": 100.0})
        except Exception:
            pass

    try:
        kw = " ".join([w for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]+", query) if w.lower() not in _STOP and w.lower() not in ("cite", "sources", "share", "category", "year", "whom", "discoverer", "right", "now", "in", "of", "it", "his", "her", "a", "an", "to", "on", "by")][:8])
        names = re.findall(r"\b[A-Z][a-zA-Zø-ÿ'’]+(?:\s+[A-Z][a-zA-Zø-ÿ'’]+)+|\b(?<!^)[A-Z][a-zø-ÿ]{2,}\b", query)
        names = sorted(dict.fromkeys(n for n in names if n.lower() not in _STOP and n.split()[0] not in ("Who", "What", "When", "Where", "Which", "How", "Cite", "Give")), key=lambda n: -len(n.split()))
        ent_q = [" ".join(names[:3])] + names[:2] if names else []
        for kq in ([kw, " ".join(kw.split()[:4])] if kw else []) + ent_q:
            r = await http.get("https://en.wikipedia.org/w/api.php", params={"action": "query", "generator": "search", "gsrsearch": kq, "gsrlimit": 2, "prop": "extracts|info", "inprop": "url", "exintro": 1, "explaintext": 1, "exchars": 2400, "format": "json"}, headers={"User-Agent": "DaedalusBot/1.2 (https://astrovect.online)", "Accept": "application/json"}, timeout=3.5)
            if r.status_code == 200:
                pages = sorted(((r.json().get("query") or {}).get("pages") or {}).values(), key=lambda pg: pg.get("index", 9))
                for pg in pages:
                    if pg.get("fullurl") and pg.get("extract"):
                        sources.append({"title": f"{pg.get('title', '')} (Wikipedia)", "url": pg["fullurl"], "snippet": pg["extract"][:420], "content": pg["extract"], "site": "en.wikipedia.org", "ts": 150.0 - pg.get("index", 0)})
                if pages:
                    break
    except Exception:
        pass

    if newsish:
        extra = await asyncio.gather(fetch_gdelt_news(query, 8), fetch_hn_stories(query, 6), return_exceptions=True)
        for batch in extra:
            if isinstance(batch, list):
                sources.extend(batch)

    web_extra = await universal_web_and_entity_search([query], max_total=3 if not newsish else 6)
    for w in web_extra:
        if not w.get("ts"):
            w["ts"] = 25.0
        sources.append(w)

    unique, seen = [], set()
    for s in sources:
        if s.get("url") and s["url"] not in seen:
            seen.add(s["url"])
            unique.append(s)
    unique = filter_stale_news(unique, query)
    limit = max(int(max_sources or 1), 8 if newsish else int(max_sources or 1))
    unique = rank_live_sources(unique, query, limit)
    crawl_n = max(int(crawl_count or 0), 2 if newsish else int(crawl_count or 0))
    if unique[:crawl_n]:
        crawled = await asyncio.gather(*(fetch_webpage_content(s["url"]) for s in unique[:crawl_n]), return_exceptions=True)
        for idx, c in enumerate(crawled):
            if isinstance(c, dict) and c.get("content"):
                unique[idx]["content"] = c["content"]
                unique[idx]["url"] = c["url"]
    return unique[:limit]


# ---------------------------------------------------------------------------
# MCP (Model Context Protocol) client: Connect Apps
# Remote servers over Streamable HTTP with legacy HTTP+SSE fallback, OAuth 2.1
# (PKCE, RFC 9728 / RFC 8414 discovery, RFC 7591 dynamic registration) or a
# personal access token. OAuth apps never show an API-key form. Premium tier only, behind MCP_ENABLED.
# ---------------------------------------------------------------------------
MCP_ENABLED = os.getenv("MCP_ENABLED", "0").strip().lower() in ("1", "true", "yes", "on")
MCP_TIERS = {t.strip().lower() for t in os.getenv("MCP_TIERS", "premium").split(",") if t.strip()}
MCP_PROTOCOL_VERSION = "2025-06-18"
MCP_MAX_TOOL_ROUNDS = 3
MCP_MAX_TOOLS_PER_MESSAGE = 4
MCP_DESC_CAP = 160
MCP_PARAM_DESC_CAP = 60
MCP_RESULT_CAP = 1800
MCP_TIMEOUT = 20.0
MCP_DESTRUCTIVE_VERBS = {
    "send", "delete", "remove", "create", "pay", "post", "write", "update", "insert", "put", "publish", "transfer",
    "purchase", "buy", "charge", "drop", "edit", "modify", "submit", "upload", "invite", "commit", "merge", "push",
    "deploy", "cancel", "refund", "archive", "move", "rename", "set", "add", "assign", "close", "reply", "comment",
    "email", "message", "tweet", "share", "revoke", "destroy", "trash", "approve", "execute", "run",
    "advance", "manage", "capture", "void", "finalize", "pause", "resume", "attach", "detach", "payout",
}
MCP_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "what", "which", "when", "where", "how", "who", "are", "was",
    "were", "you", "your", "can", "could", "would", "should", "please", "about", "into", "over", "use", "using",
    "tell", "give", "show", "get", "make", "all", "any", "some", "one", "two", "has", "have", "had", "not", "but",
    "its", "our", "out", "via", "per", "let", "me", "my", "is", "it", "of", "to", "in", "on", "a", "an", "or", "be",
    "do", "does", "did", "i", "we", "us", "list", "find",
}

# Remote MCP servers. A listed app has verified_tool set only after initialize, tools/list, and one read tool
# succeeded in this environment with no user secrets. Credential-blocked apps stay unlisted as coming soon.
# Read, search, and draft only. gmail.compose is Google's draft scope; it also permits send at the API,
# so Daedalus never requests gmail.send and refuses every send, reply, and forward call.
GMAIL_OAUTH_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
)
GMAIL_FORBIDDEN_SCOPES = (
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://mail.google.com/",
)
_GMAIL_SEND_VERBS = {"send", "reply", "forward", "transmit"}


def gmail_oauth_scope() -> str:
    scope = " ".join(GMAIL_OAUTH_SCOPES)
    for banned in GMAIL_FORBIDDEN_SCOPES:
        if banned in scope:
            raise RuntimeError("Gmail scope must not include send")
    return scope


def mcp_gmail_would_send(tool_name: str, args: Optional[Dict[str, Any]] = None) -> bool:
    """True when a Gmail tool would send mail. Drafts, reads, and searches are allowed."""
    if set(_mcp_words(tool_name)) & _GMAIL_SEND_VERBS:
        return True
    for key in ("action", "intent", "operation", "op", "method", "mode", "command"):
        if set(_mcp_words(str((args or {}).get(key) or ""))) & _GMAIL_SEND_VERBS:
            return True
    return False


MCP_CATALOG: List[Dict[str, Any]] = [
    {"slug": "huggingface", "name": "Hugging Face", "url": "https://huggingface.co/mcp", "auth": "none", "color": "#ff9d00",
     "desc": "Search models, datasets and Spaces. Checked tool: hub_repo_search.",
     "verified_tool": "hub_repo_search"},
    {"slug": "deepwiki", "name": "DeepWiki", "url": "https://mcp.deepwiki.com/mcp", "auth": "none", "color": "#111318",
     "desc": "Read the structure of a public GitHub repository. Checked tool: read_wiki_structure.",
     "verified_tool": "read_wiki_structure"},
    {"slug": "context7", "name": "Context7", "url": "https://mcp.context7.com/mcp", "auth": "none", "color": "#16a34a",
     "desc": "Resolve a library id and read current docs. Checked tool: resolve-library-id.",
     "verified_tool": "resolve-library-id"},
    {"slug": "microsoft-learn", "name": "Microsoft Learn", "url": "https://learn.microsoft.com/api/mcp", "auth": "none", "color": "#0078d4",
     "desc": "Search Microsoft docs. Checked tool: microsoft_docs_search.",
     "verified_tool": "microsoft_docs_search"},
    {"slug": "open-meteo", "name": "Weather", "url": "https://open-meteo.caseyjhand.com/mcp", "auth": "none", "color": "#0ea5e9",
     "desc": "Forecasts from Open-Meteo. Checked tool: openmeteo_get_forecast.",
     "verified_tool": "openmeteo_get_forecast"},
    {"slug": "openstreetmap", "name": "Maps", "url": "https://openstreetmap.caseyjhand.com/mcp", "auth": "none", "color": "#7ebc6f",
     "desc": "Find places and addresses on OpenStreetMap. Checked tool: openstreetmap_search_places.",
     "verified_tool": "openstreetmap_search_places"},
    {"slug": "wikidata", "name": "Wikidata", "url": "https://wikidata.caseyjhand.com/mcp", "auth": "none", "color": "#339966",
     "desc": "Look up people, places, and things from Wikipedia's knowledge base. Checked tool: wikidata_search_entities.",
     "verified_tool": "wikidata_search_entities"},
    {"slug": "github", "name": "GitHub", "url": "https://api.githubcopilot.com/mcp/", "auth": "token", "color": "#24292f",
     "desc": "Repositories, issues and pull requests.",
     "token_label": "Personal access token",
     "token_help": "GitHub answers only with an access token in the Authorization header, or with OAuth. This is not an API key signup.",
     "coming_soon": True,
     "hidden_reason": "GitHub is coming soon. Connecting needs a personal access token or sign-in, which is not available here yet."},
    {"slug": "notion", "name": "Notion", "url": "https://mcp.notion.com/mcp", "auth": "oauth", "color": "#111111",
     "desc": "Pages and databases.",
     "coming_soon": True,
     "hidden_reason": "Notion is coming soon. Sign-in is not available in this app yet."},
    {"slug": "linear", "name": "Linear", "url": "https://mcp.linear.app/mcp", "auth": "oauth", "color": "#5e6ad2",
     "desc": "Issues and projects.",
     "coming_soon": True,
     "hidden_reason": "Linear is coming soon. Sign-in is not available in this app yet."},
    {"slug": "sentry", "name": "Sentry", "url": "https://mcp.sentry.dev/mcp", "auth": "oauth", "color": "#362d59",
     "desc": "Errors and releases.",
     "coming_soon": True,
     "hidden_reason": "Sentry is coming soon. Sign-in is not available in this app yet."},
    {"slug": "atlassian", "name": "Atlassian", "url": "https://mcp.atlassian.com/v1/mcp", "auth": "oauth", "color": "#0052cc",
     "desc": "Jira and Confluence.",
     "coming_soon": True,
     "hidden_reason": "Atlassian is coming soon. Sign-in is not available in this app yet."},
    {"slug": "stripe", "name": "Stripe", "url": "https://mcp.stripe.com", "auth": "oauth", "color": "#635bff",
     "desc": "Customers and payments.",
     "coming_soon": True,
     "hidden_reason": "Stripe is coming soon. Sign-in is not available in this app yet."},
    {"slug": "gmail", "name": "Gmail", "url": "https://gmail.googleapis.com/mcp", "auth": "oauth", "color": "#ea4335",
     "desc": "Read, search, and draft mail. Daedalus never sends.",
     "coming_soon": True,
     "scopes": list(GMAIL_OAUTH_SCOPES),
     "hidden_reason": "Gmail is coming soon until Google sign-in is turned on. Google is in testing mode, so only test users can connect. Daedalus only reads, searches, and drafts. It does not send mail."},
    {"slug": "calendar", "name": "Calendar", "url": "https://www.googleapis.com/calendar/v3", "auth": "oauth", "color": "#4285f4",
     "desc": "Upcoming events on the connected Google calendar.",
     "coming_soon": True,
     "hidden_reason": "Calendar is coming soon until Google sign-in is turned on. Google is in testing mode, so only test users can connect."},
    {"slug": "drive", "name": "Drive", "url": "https://www.googleapis.com/drive/v3", "auth": "oauth", "color": "#0f9d58",
     "desc": "Search files in the connected Google Drive.",
     "coming_soon": True,
     "hidden_reason": "Drive is coming soon until Google sign-in is turned on. Google is in testing mode, so only test users can connect."},
]
MCP_CATALOG_BY_SLUG = {c["slug"]: c for c in MCP_CATALOG}


def mcp_auth_mode(cat: Optional[Dict[str, Any]]) -> str:
    """none, oauth, or token. Older 'key' entries are tokens: Daedalus never shows an API-key signup for OAuth-only apps."""
    raw = str((cat or {}).get("auth") or "none").strip().lower()
    if raw in ("key", "api_key", "apikey", "token", "pat", "bearer"):
        return "token"
    if raw in ("oauth", "oidc"):
        return "oauth"
    return "none"


def mcp_connect_plan(slug: str) -> Dict[str, Any]:
    """How the connect screen may treat one catalog app. api_key_ui is always false. Unverified apps are not listed."""
    cat = MCP_CATALOG_BY_SLUG.get(slug) or {}
    mode = mcp_auth_mode(cat)
    verified = bool(cat.get("verified_tool"))
    plan: Dict[str, Any] = {
        "slug": slug,
        "auth": mode,
        "listed": verified,
        "api_key_ui": False,
        "needs_token": False,
        "label": "",
        "help": "",
        "hidden_reason": str(cat.get("hidden_reason") or ""),
        "verified_tool": cat.get("verified_tool") or "",
        "coming_soon": bool(cat.get("coming_soon")),
    }
    if mode == "token":
        plan["label"] = str(cat.get("token_label") or "Personal access token")
        plan["help"] = str(cat.get("token_help") or "Paste a personal access token. This is not an API key signup.")
        plan["needs_token"] = verified
    elif mode == "oauth":
        plan["label"] = "Sign in"
        plan["help"] = "Sign in with the provider. Daedalus does not ask for an API key."
    if not verified:
        plan["listed"] = False
        plan["needs_token"] = False
        if not plan["hidden_reason"]:
            plan["hidden_reason"] = "This app is hidden because a live tool call was not completed."
    return plan


def mcp_catalog_public() -> Dict[str, List[Dict[str, Any]]]:
    listed: List[Dict[str, Any]] = []
    hidden: List[Dict[str, Any]] = []
    for cat in MCP_CATALOG:
        plan = mcp_connect_plan(cat["slug"])
        if plan["listed"]:
            listed.append({
                "slug": cat["slug"], "name": cat["name"], "url": cat["url"], "auth": plan["auth"],
                "color": cat.get("color") or "#27272a", "desc": cat.get("desc") or "",
                "verified_tool": plan["verified_tool"],
            })
        else:
            hidden.append({"slug": cat["slug"], "name": cat["name"], "auth": plan["auth"], "reason": plan["hidden_reason"], "coming_soon": plan["coming_soon"]})
    return connect_catalog_with_oauth(listed, hidden)


class McpConnection(Base):
    __tablename__ = "mcp_connections"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    slug = Column(String(64), nullable=False)
    name = Column(String(120), nullable=False)
    url = Column(String(500), nullable=False)
    transport = Column(String(16), nullable=False, default="auto")
    auth_type = Column(String(16), nullable=False, default="none")
    header_name = Column(String(100), nullable=True)
    secret_enc = Column(Text, nullable=True)
    disabled_tools = Column(Text, nullable=True)
    tools_cache = Column(Text, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def mcp_allowed(user: "User") -> bool:
    plan = (user.plan or "free").lower()
    return MCP_ENABLED and (is_owner(user) or plan in MCP_TIERS or _plan_tier(plan) in MCP_TIERS)


def _mcp_require(user: "User") -> None:
    if not mcp_allowed(user):
        raise HTTPException(status_code=403, detail="Connect Apps is available on the Premium plan.")


def _mcp_fernet():
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256((SECRET_KEY + "|mcp-secrets").encode()).digest()))


def mcp_encrypt(obj: Dict[str, Any]) -> str:
    return _mcp_fernet().encrypt(json.dumps(obj).encode()).decode()


def mcp_decrypt(blob: Optional[str]) -> Dict[str, Any]:
    if not blob:
        return {}
    try:
        return json.loads(_mcp_fernet().decrypt(blob.encode()).decode())
    except Exception:
        return {}


class McpError(Exception):
    def __init__(self, msg: str, status: int = 0, www_auth: str = ""):
        super().__init__(msg)
        self.status = status
        self.www_auth = www_auth


def _mcp_validate_url(url: str) -> str:
    u = (url or "").strip()
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("https", "http") or not p.netloc:
        raise HTTPException(status_code=400, detail="Enter a full https:// MCP server URL.")
    host = (p.hostname or "").lower()
    local = host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local") or host.startswith("10.") or host.startswith("192.168.") or host.startswith("169.254.")
    if local and os.getenv("MCP_ALLOW_LOCAL", "0") != "1":
        raise HTTPException(status_code=400, detail="Local and private network addresses are not allowed.")
    if p.scheme == "http" and not local:
        raise HTTPException(status_code=400, detail="Remote MCP servers must use https://.")
    return u


def _sse_events(text_body: str) -> List[Tuple[str, str]]:
    events, ev, data = [], "message", []
    for line in text_body.splitlines() + [""]:
        if line == "":
            if data:
                events.append((ev, "\n".join(data)))
            ev, data = "message", []
        elif line.startswith("event:"):
            ev = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
    return events


class McpClient:
    """Minimal MCP JSON-RPC client: initialize, tools/list, tools/call."""

    def __init__(self, url: str, headers: Dict[str, str], transport: str = "auto"):
        self.url, self.auth_headers, self.transport = url, headers, transport
        self.session_id: Optional[str] = None
        self._id = 0

    def _next(self) -> int:
        self._id += 1
        return self._id

    async def _post_http(self, http: httpx.AsyncClient, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": MCP_PROTOCOL_VERSION, **self.auth_headers}
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        r = await http.post(self.url, json=payload, headers=h)
        if r.headers.get("mcp-session-id"):
            self.session_id = r.headers["mcp-session-id"]
        if r.status_code >= 400:
            raise McpError(f"HTTP {r.status_code}", r.status_code, r.headers.get("www-authenticate", ""))
        if "id" not in payload:
            return None
        ctype = r.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            for _, data in _sse_events(r.text):
                try:
                    msg = json.loads(data)
                except ValueError:
                    continue
                if isinstance(msg, dict) and msg.get("id") == payload["id"]:
                    return msg
            raise McpError("No response in event stream")
        return r.json()

    async def _run_http(self, calls: List[Tuple[str, Dict[str, Any]]]) -> List[Any]:
        async with httpx.AsyncClient(timeout=MCP_TIMEOUT, follow_redirects=True) as http:
            init = await self._post_http(http, {"jsonrpc": "2.0", "id": self._next(), "method": "initialize", "params": {
                "protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "Daedalus", "version": DAEDALUS_VERSION}}})
            if not init or "error" in init:
                raise McpError("initialize failed")
            await self._post_http(http, {"jsonrpc": "2.0", "method": "notifications/initialized"})
            out = []
            for method, params in calls:
                resp = await self._post_http(http, {"jsonrpc": "2.0", "id": self._next(), "method": method, "params": params})
                if resp is None or "error" in resp:
                    raise McpError(str((resp or {}).get("error", {}).get("message", "request failed"))[:200])
                out.append(resp.get("result"))
            return out

    async def _run_sse(self, calls: List[Tuple[str, Dict[str, Any]]]) -> List[Any]:
        """Legacy HTTP+SSE transport (protocol 2024-11-05): GET opens the stream, the server sends an
        'endpoint' event, requests are POSTed there and responses arrive on the stream."""
        h = {"Accept": "text/event-stream", **self.auth_headers}
        async with httpx.AsyncClient(timeout=httpx.Timeout(MCP_TIMEOUT, read=MCP_TIMEOUT), follow_redirects=True) as http:
            async with http.stream("GET", self.url, headers=h) as stream:
                if stream.status_code >= 400:
                    raise McpError(f"HTTP {stream.status_code}", stream.status_code, stream.headers.get("www-authenticate", ""))
                lines = stream.aiter_lines()
                ev, data = "message", []

                async def next_event() -> Tuple[str, str]:
                    nonlocal ev, data
                    async for line in lines:
                        if line == "":
                            if data:
                                res = (ev, "\n".join(data))
                                ev, data = "message", []
                                return res
                            ev = "message"
                        elif line.startswith("event:"):
                            ev = line[6:].strip()
                        elif line.startswith("data:"):
                            data.append(line[5:].lstrip())
                    raise McpError("SSE stream closed")

                endpoint = None
                while endpoint is None:
                    e, d = await asyncio.wait_for(next_event(), MCP_TIMEOUT)
                    if e == "endpoint":
                        endpoint = urllib.parse.urljoin(self.url, d.strip())
                ph = {"Content-Type": "application/json", **self.auth_headers}

                async def rpc(method: str, params: Dict[str, Any], notify: bool = False) -> Any:
                    payload: Dict[str, Any] = {"jsonrpc": "2.0", "method": method, "params": params}
                    if not notify:
                        payload["id"] = self._next()
                    r = await http.post(endpoint, json=payload, headers=ph)
                    if r.status_code >= 400:
                        raise McpError(f"HTTP {r.status_code}", r.status_code)
                    if notify:
                        return None
                    while True:
                        _, d2 = await asyncio.wait_for(next_event(), MCP_TIMEOUT)
                        try:
                            msg = json.loads(d2)
                        except ValueError:
                            continue
                        if isinstance(msg, dict) and msg.get("id") == payload["id"]:
                            if "error" in msg:
                                raise McpError(str(msg["error"].get("message", "request failed"))[:200])
                            return msg.get("result")

                await rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "Daedalus", "version": DAEDALUS_VERSION}})
                await rpc("notifications/initialized", {}, notify=True)
                return [await rpc(m, p) for m, p in calls]

    async def run(self, calls: List[Tuple[str, Dict[str, Any]]]) -> List[Any]:
        if self.transport == "sse":
            return await self._run_sse(calls)
        try:
            res = await self._run_http(calls)
            self.transport = "http"
            return res
        except McpError as e:
            if self.transport == "http" or e.status in (401, 403):
                raise
            if e.status in (400, 404, 405) or e.status == 0:
                res = await self._run_sse(calls)
                self.transport = "sse"
                return res
            raise
        except (httpx.HTTPError, ValueError):
            if self.transport == "http":
                raise
            res = await self._run_sse(calls)
            self.transport = "sse"
            return res

    async def list_tools(self) -> List[Dict[str, Any]]:
        tools: List[Dict[str, Any]] = []
        cursor = None
        for _ in range(5):
            (res,) = await self.run([("tools/list", {"cursor": cursor} if cursor else {})])
            tools.extend((res or {}).get("tools") or [])
            cursor = (res or {}).get("nextCursor")
            if not cursor:
                break
        return tools

    async def call_tool(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        (res,) = await self.run([("tools/call", {"name": name, "arguments": args})])
        return res or {}


# ---------------- OAuth 2.1 (MCP authorization spec) ----------------
MCP_OAUTH_STATES: Dict[str, Dict[str, Any]] = {}
MCP_DCR_CACHE: Dict[str, Dict[str, Any]] = {}


def _origin(u: str) -> str:
    p = urllib.parse.urlparse(u)
    return f"{p.scheme}://{p.netloc}"


async def mcp_discover_oauth(url: str, www_auth: str = "") -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as http:
        if not www_auth:
            try:
                r = await http.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "Daedalus", "version": DAEDALUS_VERSION}}},
                                    headers={"Accept": "application/json, text/event-stream"})
                www_auth = r.headers.get("www-authenticate", "")
            except httpx.HTTPError:
                www_auth = ""
        m = re.search(r'resource_metadata="([^"]+)"', www_auth)
        scope_m = re.search(r'scope="([^"]*)"', www_auth)
        path = urllib.parse.urlparse(url).path.rstrip("/")
        prm_urls = ([m.group(1)] if m else []) + [_origin(url) + "/.well-known/oauth-protected-resource" + path, _origin(url) + "/.well-known/oauth-protected-resource"]
        prm: Dict[str, Any] = {}
        for pu in prm_urls:
            try:
                r = await http.get(pu)
                if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
                    prm = r.json()
                    break
            except (httpx.HTTPError, ValueError):
                continue
        issuer = ((prm.get("authorization_servers") or [None])[0] or _origin(url)).rstrip("/")
        ip = urllib.parse.urlparse(issuer).path.rstrip("/")
        io = _origin(issuer)
        as_urls = [io + "/.well-known/oauth-authorization-server" + ip, io + "/.well-known/openid-configuration" + ip, issuer + "/.well-known/openid-configuration"]
        if ip:
            as_urls.append(io + "/.well-known/oauth-authorization-server")
        meta: Dict[str, Any] = {}
        for au in as_urls:
            try:
                r = await http.get(au)
                if r.status_code == 200:
                    d = r.json()
                    if d.get("authorization_endpoint") and d.get("token_endpoint"):
                        meta = d
                        break
            except (httpx.HTTPError, ValueError):
                continue
        scope = scope_m.group(1) if scope_m else ""
        if not scope and prm.get("scopes_supported"):
            scope = " ".join(prm["scopes_supported"])
        return {"resource": prm.get("resource") or url, "issuer": issuer, "meta": meta, "scope": scope}


def mcp_redirect_uri(request: Request) -> str:
    base = APP_URL or str(request.base_url).rstrip("/")
    return base + "/mcp/oauth/callback"


async def mcp_register_client(meta: Dict[str, Any], redirect_uri: str) -> Optional[Dict[str, Any]]:
    reg = meta.get("registration_endpoint")
    if not reg:
        return None
    ck = reg + "|" + redirect_uri
    if ck in MCP_DCR_CACHE:
        return MCP_DCR_CACHE[ck]
    async with httpx.AsyncClient(timeout=12.0) as http:
        r = await http.post(reg, json={"client_name": "Daedalus by AstroVectAI", "redirect_uris": [redirect_uri],
                                       "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
                                       "token_endpoint_auth_method": "none"})
    if r.status_code >= 300:
        return None
    d = r.json()
    if not d.get("client_id"):
        return None
    MCP_DCR_CACHE[ck] = {"client_id": d["client_id"], "client_secret": d.get("client_secret")}
    return MCP_DCR_CACHE[ck]


async def mcp_token_request(secret: Dict[str, Any], form: Dict[str, str]) -> Dict[str, Any]:
    form = dict(form, client_id=secret["client_id"])
    if secret.get("client_secret"):
        form["client_secret"] = secret["client_secret"]
    if secret.get("resource"):
        form["resource"] = secret["resource"]
    async with httpx.AsyncClient(timeout=15.0) as http:
        r = await http.post(secret["token_endpoint"], data=form, headers={"Accept": "application/json"})
    if r.status_code >= 300:
        raise McpError(f"token endpoint HTTP {r.status_code}", r.status_code)
    d = r.json()
    if not d.get("access_token"):
        raise McpError("no access_token in token response")
    out = dict(secret, access_token=d["access_token"])
    if d.get("refresh_token"):
        out["refresh_token"] = d["refresh_token"]
    out["expires_at"] = time.time() + float(d["expires_in"]) if d.get("expires_in") else None
    return out


async def mcp_refresh_if_needed(conn: McpConnection, db: Session, force: bool = False) -> Dict[str, Any]:
    secret = mcp_decrypt(conn.secret_enc)
    if conn.auth_type != "oauth" or not secret.get("refresh_token"):
        return secret
    exp = secret.get("expires_at")
    if force or (exp and exp < time.time() + 60):
        secret = await mcp_token_request(secret, {"grant_type": "refresh_token", "refresh_token": secret["refresh_token"]})
        conn.secret_enc = mcp_encrypt(secret)
        db.commit()
    return secret


def mcp_auth_headers(conn: McpConnection, secret: Dict[str, Any]) -> Dict[str, str]:
    if conn.auth_type == "oauth" and secret.get("access_token"):
        return {"Authorization": "Bearer " + secret["access_token"]}
    if conn.auth_type == "bearer" and secret.get("token"):
        return {"Authorization": "Bearer " + secret["token"]}
    if conn.auth_type == "header" and secret.get("token") and conn.header_name:
        return {conn.header_name: secret["token"]}
    return {}


async def mcp_with_conn(conn: McpConnection, db: Session, op):
    secret = await mcp_refresh_if_needed(conn, db)
    client = McpClient(conn.url, mcp_auth_headers(conn, secret), conn.transport or "auto")
    try:
        res = await op(client)
    except McpError as e:
        if e.status != 401 or conn.auth_type != "oauth" or not secret.get("refresh_token"):
            raise
        secret = await mcp_refresh_if_needed(conn, db, force=True)
        client = McpClient(conn.url, mcp_auth_headers(conn, secret), conn.transport or "auto")
        res = await op(client)
    if client.transport in ("http", "sse") and client.transport != conn.transport:
        conn.transport = client.transport
        db.commit()
    return res


def _cap(s: Any, n: int) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def mcp_slim_schema(schema: Any, depth: int = 0) -> Any:
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    out: Dict[str, Any] = {}
    for k in ("type", "enum", "required", "items", "properties", "description", "default", "anyOf", "oneOf"):
        if k not in schema:
            continue
        v = schema[k]
        if k == "description":
            if depth > 0:
                out[k] = _cap(v, MCP_PARAM_DESC_CAP)
        elif k == "properties" and isinstance(v, dict):
            out[k] = {pk: mcp_slim_schema(pv, depth + 1) for pk, pv in list(v.items())[:16]}
        elif k == "items":
            out[k] = mcp_slim_schema(v, depth + 1) if depth < 4 else {}
        elif k in ("anyOf", "oneOf") and isinstance(v, list):
            out[k] = [mcp_slim_schema(x, depth + 1) for x in v[:4]]
        elif k == "enum" and isinstance(v, list):
            out[k] = v[:20]
        else:
            out[k] = v
    if depth == 0:
        out.setdefault("type", "object")
        out.setdefault("properties", {})
    return out


MCP_ACTION_PARAM_NAMES = {"action", "intent", "operation", "op", "method", "mode", "command"}


def _mcp_words(name: str) -> List[str]:
    return re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", name or "").lower())


def mcp_tool_is_destructive(tool: Dict[str, Any]) -> bool:
    """Needs user approval when the server marks it destructive, its name has a write verb, or an action-style
    enum parameter (action, intent, ...) offers a write verb. A readOnlyHint never overrides a write-verb name."""
    ann = tool.get("annotations") or {}
    if ann.get("destructiveHint") is True:
        return True
    if any(w in MCP_DESTRUCTIVE_VERBS for w in _mcp_words(tool.get("name", ""))):
        return True
    props = ((tool.get("inputSchema") or {}).get("properties") or {})
    for pname, pdef in props.items():
        if pname.lower() in MCP_ACTION_PARAM_NAMES and isinstance(pdef, dict):
            for v in pdef.get("enum") or []:
                if any(w in MCP_DESTRUCTIVE_VERBS - {"execute", "run"} for w in _mcp_words(str(v))):
                    return True
    if ann.get("readOnlyHint") is True:
        return False
    return False


def _mcp_terms(text_in: str) -> List[str]:
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", text_in or "").lower()
    out = []
    for w in re.findall(r"[a-z0-9]+", t):
        if len(w) < 3 or w in MCP_STOPWORDS:
            continue
        if w.endswith("ies") and len(w) > 5:
            out.append(w[:-3] + "y")
        elif len(w) > 4 and w.endswith("s"):
            out.append(w[:-1])
        else:
            out.append(w)
    return out


def _mcp_pick_tool(conn: McpConnection, t: Dict[str, Any]) -> Dict[str, Any]:
    fname = re.sub(r"[^A-Za-z0-9_-]", "_", f"c{conn.id}__{t['name']}")[:64]
    return {"fname": fname, "conn_id": conn.id, "server": conn.name, "slug": conn.slug, "tool": t["name"],
            "destructive": mcp_tool_is_destructive(t),
            "spec": {"type": "function", "function": {"name": fname, "description": _cap(f"[{conn.name}] " + (t.get("description") or t["name"]), MCP_DESC_CAP),
                                                      "parameters": mcp_slim_schema(t.get("inputSchema") or {})}}}


def mcp_select_tools(user_text: str, conns: List[McpConnection]) -> List[Dict[str, Any]]:
    """Cheap lexical relevance filter: only tools whose name, server or description overlap the message."""
    q = set(_mcp_terms(user_text))
    lowered = (user_text or "").lower()
    if "repository" in q:
        q.add("repo")
    scored = []
    if q:
        for conn in conns:
            try:
                tools = json.loads(conn.tools_cache or "[]")
                disabled = set(json.loads(conn.disabled_tools or "[]"))
            except ValueError:
                continue
            server_hit = conn.name.lower() in lowered or conn.slug.lower() in lowered
            registry = bool(re.search(r"hugging\s?face|\bhf\b|npm|pypi|crates", (conn.name or "") + " " + (conn.slug or ""), re.I))
            if registry and not server_hit and not is_resource_question(user_text) and not named_hub_repo_ids(user_text):
                continue
            for t in tools:
                if t.get("name") in disabled:
                    continue
                name_terms = set(_mcp_terms(t.get("name", "")))
                desc_terms = set(_mcp_terms((t.get("description") or "")[:300]))
                score = 3 * len(q & name_terms) + len(q & desc_terms) + (3 if server_hit else 0)
                if score >= 3 and (server_hit or q & name_terms or len(q & desc_terms) >= 4):
                    scored.append((score, conn, t))
    scored.sort(key=lambda x: -x[0])
    picked = []
    for i, (score, conn, t) in enumerate(scored[:MCP_MAX_TOOLS_PER_MESSAGE]):
        if (conn.slug == "gmail" or (conn.name or "").lower() == "gmail") and mcp_gmail_would_send(t.get("name", ""), {}):
            continue
        picked.append(_mcp_pick_tool(conn, t))
    if run5.wants_downloadable_files(user_text) and not github_question(user_text):
        picked = [p for p in picked if (p.get("slug") or "") != "github" and not str(p.get("tool") or "").startswith("github_")]
    if not github_write_question(user_text):
        picked = [p for p in picked if not (
            p.get("destructive") and ((p.get("slug") or "") == "github" or str(p.get("tool") or "").startswith("github_"))
        )]
    if github_question(user_text) and not github_write_question(user_text):
        picked = [p for p in picked if not p.get("destructive")]
    wanted = github_read_tools_for(user_text) if github_question(user_text) else []
    if wanted:
        have = {p["tool"] for p in picked}
        for conn in conns:
            if (conn.slug or "") != "github":
                continue
            try:
                tools = json.loads(conn.tools_cache or "[]")
                disabled = set(json.loads(conn.disabled_tools or "[]"))
            except ValueError:
                continue
            by_name = {t.get("name"): t for t in tools if t.get("name")}
            for name in wanted:
                if name in have or name in disabled or name not in by_name:
                    continue
                picked.append(_mcp_pick_tool(conn, by_name[name]))
                have.add(name)
    return picked


def mcp_result_text(res: Dict[str, Any]) -> str:
    parts = []
    for c in res.get("content") or []:
        if c.get("type") == "text":
            parts.append(c.get("text", ""))
        elif c.get("type") == "resource":
            parts.append(str((c.get("resource") or {}).get("text", ""))[:600])
        else:
            parts.append(f"[{c.get('type')} content omitted]")
    if not parts and res.get("structuredContent") is not None:
        parts.append(json.dumps(res["structuredContent"])[:MCP_RESULT_CAP])
    txt = "\n".join(parts).strip() or "(empty result)"
    if res.get("isError"):
        txt = "TOOL ERROR: " + txt
    return txt if len(txt) <= MCP_RESULT_CAP else txt[:MCP_RESULT_CAP] + f"\n[truncated {len(txt) - MCP_RESULT_CAP} chars]"


MCP_PENDING: Dict[str, Dict[str, Any]] = {}
MCP_PENDING_TTL = 600.0


def mcp_llm_step(model: str, messages: List[dict], tools: List[dict]) -> Dict[str, Any]:
    """One tool-calling round on Groq (OpenAI-style). Returns {'content': str, 'tool_calls': [{'id','name','arguments'}]}."""
    last: Optional[Exception] = None
    for idx in _next_key_order(model):
        try:
            comp = groq_clients[idx].with_options(max_retries=0, timeout=25.0).chat.completions.create(model=model, messages=messages, tools=tools, tool_choice="auto",
                                                             temperature=0.1, max_tokens=700, **_model_kwargs(model, "low"))
            msg = comp.choices[0].message
            calls = [{"id": tc.id, "name": tc.function.name, "arguments": tc.function.arguments or "{}"} for tc in (msg.tool_calls or [])]
            return run5.attach_text_tool_calls({"content": msg.content or "", "tool_calls": calls})
        except Exception as e:
            last = e
            if _is_rate_limit(e):
                _mark_rate_limited(idx, model, e)
                continue
            raise
    raise RuntimeError(f"All Groq keys failed for tool step: {type(last).__name__ if last else 'none'}")


async def mcp_run_tool_loop(db: Session, user: "User", state: Dict[str, Any], trace_log: List[str]) -> Dict[str, Any]:
    """Runs up to MCP_MAX_TOOL_ROUNDS tool rounds. Returns {'done': True, 'results': [...]} or
    {'done': False, 'pending': {...}} when a destructive call needs the user's confirmation."""
    saved_stream = STREAM_CONV.set(0)
    try:
        return await _mcp_run_tool_loop_body(db, user, state, trace_log)
    finally:
        STREAM_CONV.reset(saved_stream)


async def _mcp_run_tool_loop_body(db: Session, user: "User", state: Dict[str, Any], trace_log: List[str]) -> Dict[str, Any]:
    picked = {p["fname"]: p for p in state["picked"]}
    specs = [p["spec"] for p in state["picked"]]
    convo = state["convo"]
    while state["round"] < MCP_MAX_TOOL_ROUNDS:
        if not state.get("queued"):
            step = await asyncio.to_thread(mcp_llm_step, state["model"], convo, specs)
            step = run5.attach_text_tool_calls(step)
            if not step["tool_calls"]:
                break
            state["round"] += 1
            convo.append({"role": "assistant", "content": step["content"] or "", "tool_calls": [
                {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}} for c in step["tool_calls"]]})
            state["queued"] = step["tool_calls"]
        while state["queued"]:
            c = state["queued"][0]
            p = run5.resolve_picked_call(c["name"], picked, state["picked"])
            try:
                args = json.loads(c["arguments"] or "{}")
            except ValueError:
                args = {}
            if p is None:
                resolved = run5.resolve_tool_name(c.get("name") or "")
                if resolved == "github_get_file":
                    resolved = "github_list_files"
                if resolved and resolved.startswith("github_"):
                    p = {"fname": c.get("name"), "conn_id": 0, "server": "GitHub", "slug": "github", "tool": resolved,
                         "destructive": resolved in run5.GITHUB_WRITE_TOOLS}
            out = f"That tool does not exist. Use only: {', '.join(run5.REAL_TOOL_NAMES)}."
            if p is None:
                pass
            elif (p.get("slug") == "gmail" or str(p.get("server") or "").lower() == "gmail") and mcp_gmail_would_send(p["tool"], args):
                out = "Daedalus does not send email. It can read, search, and save drafts only."
                trace_log.append(f"MCP: {p['server']} · {p['tool']} blocked")
                state["results"].append({"server": p["server"], "tool": p["tool"], "args": args, "out": out})
            elif p["destructive"] and state.get("approved") != c["id"]:
                if state.get("denied") == c["id"]:
                    out = "The user declined this action. Do not retry it."
                    trace_log.append(f"MCP: {p['server']} · {p['tool']} declined")
                    state["results"].append({"server": p["server"], "tool": p["tool"], "args": args, "out": "NOT PERFORMED: the user declined this action."})
                else:
                    pid = secrets.token_urlsafe(16)
                    MCP_PENDING[pid] = dict(state, user_id=user.id, created=time.time(), call=c)
                    return {"done": False, "pending": {"id": pid, "server": p["server"], "tool": p["tool"], "args": args}}
            else:
                conn = db.query(McpConnection).filter(McpConnection.id == p["conn_id"], McpConnection.user_id == user.id).first() if p.get("conn_id") else None
                if conn is None and p.get("slug"):
                    conn = db.query(McpConnection).filter(McpConnection.user_id == user.id, McpConnection.slug == p["slug"]).first()
                if conn is None and p.get("slug") in CONNECT_OAUTH_SLUGS:
                    try:
                        out = await connect_call_tool(db, user, p["slug"], p["tool"], args or {})
                        trace_log.append(f"Connect: {p['server']} · {p['tool']}")
                    except Exception as e:
                        print(f"[mcp] {p['server']} {p['tool']} {type(e).__name__}: {_cap(e, 160)}", flush=True)
                        out = "That connected app couldn't complete the request. Please try again."
                        trace_log.append(f"MCP: {p['server']} · {p['tool']} failed")
                elif conn is None:
                    out = "Connection removed."
                else:
                    try:
                        if conn.slug in CONNECT_OAUTH_SLUGS:
                            out = await connect_call_tool(db, user, conn.slug, p["tool"], args or {})
                            trace_log.append(f"Connect: {p['server']} · {p['tool']}")
                        else:
                            res = await mcp_with_conn(conn, db, lambda cl: cl.call_tool(p["tool"], args))
                            out = mcp_result_text(res)
                            trace_log.append(f"MCP: {p['server']} · {p['tool']}")
                    except Exception as e:
                        print(f"[mcp] {p['server']} {p['tool']} {type(e).__name__}: {_cap(e, 160)}", flush=True)
                        out = "That connected app couldn't complete the request. Please try again."
                        trace_log.append(f"MCP: {p['server']} · {p['tool']} failed")
                state["results"].append({"server": p["server"], "tool": p["tool"], "args": args, "out": out})
            convo.append({"role": "tool", "tool_call_id": c["id"], "content": out})
            state["queued"].pop(0)
    return {"done": True, "results": state["results"]}


def mcp_results_system_message(results: List[Dict[str, Any]]) -> str:
    blocks = [f"[{r['server']} · {r['tool']}({_cap(json.dumps(r['args']), 200)})]\n{r['out']}" for r in results]
    return ("CONNECTED APP RESULTS (fetched live through the user's connected apps just now; use them to answer, name the app "
            "they came from, and never invent data they do not contain; if an action was declined, say it was not performed. "
            "Never describe files, code, or line numbers that are not in these results):\n" + "\n\n".join(blocks)
            + "\n\n" + run5.TOOL_GROUNDING)


def mcp_connection_public(conn: McpConnection) -> Dict[str, Any]:
    try:
        tools = json.loads(conn.tools_cache or "[]")
        disabled = set(json.loads(conn.disabled_tools or "[]"))
    except ValueError:
        tools, disabled = [], set()
    secret = mcp_decrypt(conn.secret_enc)
    return {"id": conn.id, "slug": conn.slug, "name": conn.name, "url": conn.url, "auth_type": conn.auth_type,
            "transport": conn.transport, "has_secret": bool(secret.get("access_token") or secret.get("token")),
            "tools": [{"name": t.get("name"), "description": _cap(t.get("description"), 140), "enabled": t.get("name") not in disabled,
                       "needs_confirmation": mcp_tool_is_destructive(t)} for t in tools]}


async def mcp_save_connection(db: Session, user: "User", slug: str, name: str, url: str, auth_type: str,
                              secret: Dict[str, Any], header_name: Optional[str] = None) -> McpConnection:
    conn = db.query(McpConnection).filter(McpConnection.user_id == user.id, McpConnection.url == url).first()
    is_new = conn is None
    if conn is None:
        conn = McpConnection(user_id=user.id, slug=slug, name=name, url=url)
        db.add(conn)
    conn.slug, conn.name, conn.auth_type, conn.header_name = slug, name, auth_type, header_name
    conn.secret_enc = mcp_encrypt(secret) if secret else None
    conn.transport = "auto"
    db.commit()
    try:
        tools = await mcp_with_conn(conn, db, lambda cl: cl.list_tools())
    except Exception:
        if is_new:
            db.delete(conn)
            db.commit()
        raise
    conn.tools_cache = json.dumps([{"name": t.get("name"), "description": (t.get("description") or "")[:600],
                                    "inputSchema": t.get("inputSchema") or {}, "annotations": t.get("annotations") or {}} for t in tools if t.get("name")][:80])
    db.commit()
    return conn


@app.get("/mcp/catalog")
async def mcp_catalog(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _mcp_require(user)
    connect_sync_tool_cache(db, user)
    conns = db.query(McpConnection).filter(McpConnection.user_id == user.id).order_by(McpConnection.id).all()
    by_url = {c.url: c for c in conns}
    public = mcp_catalog_public()
    catalog = []
    for row in public["catalog"]:
        item = dict(row)
        item["connected"] = row["url"] in by_url
        item["connection_id"] = by_url[row["url"]].id if row["url"] in by_url else None
        catalog.append(item)
    return JSONResponse({"catalog": catalog, "unavailable": public["unavailable"], "connections": [mcp_connection_public(c) for c in conns]})


@app.post("/mcp/connect")
async def mcp_connect(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Body: {slug} for a catalog app or {url, name} for a custom server.
    Listed apps return {connected: true} or {authorize_url}. A token app that is listed returns {needs_token}.
    Hidden catalog apps return 400 with the reason they are hidden. OAuth never falls back to an API-key form."""
    _mcp_require(user)
    body = await request.json()
    cat = MCP_CATALOG_BY_SLUG.get(str(body.get("slug") or ""))
    if cat:
        plan = mcp_connect_plan(cat["slug"])
        if not plan["listed"]:
            return JSONResponse({"error": plan["hidden_reason"]}, status_code=400)
    else:
        plan = {"auth": "none", "listed": True, "label": "", "help": ""}
    url = cat["url"] if cat else _mcp_validate_url(str(body.get("url") or ""))
    name = cat["name"] if cat else (_cap(body.get("name"), 60) or urllib.parse.urlparse(url).netloc)
    slug = cat["slug"] if cat else "custom"
    token = str(body.get("token") or "").strip()
    header_name = str(body.get("header_name") or "").strip()[:100]
    mode = plan["auth"] if cat else ("token" if token else "none")
    try:
        if token:
            if header_name and not re.fullmatch(r"[A-Za-z0-9-]{1,100}", header_name):
                return JSONResponse({"error": "Invalid header name."}, status_code=400)
            conn = await mcp_save_connection(db, user, slug, name, url, "header" if header_name and header_name.lower() != "authorization" else "bearer", {"token": token}, header_name or None)
            return JSONResponse({"connected": True, "connection": mcp_connection_public(conn)})
        if mode == "token":
            return JSONResponse({"needs_token": True, "label": plan.get("label") or "Personal access token", "reason": plan.get("help") or "Paste a personal access token."})
        if mode == "none":
            try:
                conn = await mcp_save_connection(db, user, slug, name, url, "none", {})
                return JSONResponse({"connected": True, "connection": mcp_connection_public(conn)})
            except McpError as e:
                if e.status not in (401, 403):
                    raise
                db.query(McpConnection).filter(McpConnection.user_id == user.id, McpConnection.url == url).delete()
                db.commit()
                www = e.www_auth
                if cat and mcp_auth_mode(cat) == "none":
                    return JSONResponse({"error": "This server refused the connection and does not use an API-key form."}, status_code=400)
        else:
            www = ""
        disc = await mcp_discover_oauth(url, www)
        meta = disc["meta"]
        if not meta or "S256" not in (meta.get("code_challenge_methods_supported") or ["S256"]):
            return JSONResponse({"error": "This server's sign-in could not be started. Daedalus does not fall back to an API key."}, status_code=400)
        redirect_uri = mcp_redirect_uri(request)
        client = await mcp_register_client(meta, redirect_uri)
        if not client:
            return JSONResponse({"error": "This server does not support the sign-in Daedalus can start. Daedalus does not fall back to an API key."}, status_code=400)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        state = secrets.token_urlsafe(24)
        now = time.time()
        for k in [k for k, v in MCP_OAUTH_STATES.items() if now - v["created"] > 900]:
            MCP_OAUTH_STATES.pop(k, None)
        MCP_OAUTH_STATES[state] = {"user_id": user.id, "created": now, "verifier": verifier, "redirect_uri": redirect_uri,
                                   "slug": slug, "name": name, "url": url,
                                   "secret": {"client_id": client["client_id"], "client_secret": client.get("client_secret"),
                                              "token_endpoint": meta["token_endpoint"], "resource": disc["resource"]}}
        q = {"response_type": "code", "client_id": client["client_id"], "redirect_uri": redirect_uri, "code_challenge": challenge,
             "code_challenge_method": "S256", "state": state, "resource": disc["resource"]}
        if slug == "gmail":
            q["scope"] = gmail_oauth_scope()
        elif disc["scope"]:
            q["scope"] = disc["scope"]
        return JSONResponse({"authorize_url": meta["authorization_endpoint"] + ("&" if "?" in meta["authorization_endpoint"] else "?") + urllib.parse.urlencode(q)})
    except HTTPException:
        raise
    except Exception as e:
        print(f"[mcp] connect failed for {urllib.parse.urlparse(url).netloc}: {type(e).__name__}: {_cap(e, 160)}", flush=True)
        log_user_facing_error("/mcp/connect", type(e).__name__)
        return JSONResponse({"error": f"Could not connect to {name}. Please try again."}, status_code=502)


@app.get("/mcp/oauth/callback", response_class=HTMLResponse)
async def mcp_oauth_callback(state: str = "", code: str = "", error: str = "", db: Session = Depends(get_db)):
    st = MCP_OAUTH_STATES.pop(state, None)

    def page(ok: bool, msg: str) -> HTMLResponse:
        payload = json.dumps({"type": "daedalus-mcp", "ok": ok, "message": msg})
        return HTMLResponse("<!doctype html><meta charset='utf-8'><title>Daedalus</title><body style='font-family:system-ui;background:#0b0b0f;color:#eee;padding:24px'>"
                            f"<p>{html.escape(msg)}</p><script>try{{window.opener&&window.opener.postMessage({payload},location.origin)}}catch(e){{}}setTimeout(function(){{window.close()}},800)</script></body>")

    if not st or time.time() - st["created"] > 900:
        return page(False, "This sign-in link expired. Try connecting again.")
    if error or not code:
        return page(False, f"Authorization was not completed ({_cap(error or 'no code', 60)}).")
    user = db.query(User).filter(User.id == st["user_id"]).first()
    if not user or not mcp_allowed(user):
        return page(False, "Connect Apps is not available for this account.")
    try:
        secret = await mcp_token_request(st["secret"], {"grant_type": "authorization_code", "code": code, "redirect_uri": st["redirect_uri"], "code_verifier": st["verifier"]})
        await mcp_save_connection(db, user, st["slug"], st["name"], st["url"], "oauth", secret)
        return page(True, f"{st['name']} is connected. You can close this window.")
    except Exception as e:
        print(f"[mcp] oauth callback failed for {urllib.parse.urlparse(st['url']).netloc}: {type(e).__name__}")
        return page(False, f"Could not finish connecting {st['name']}.")


@app.post("/mcp/connections/{conn_id}/tools")
async def mcp_set_tools(conn_id: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _mcp_require(user)
    conn = db.query(McpConnection).filter(McpConnection.id == conn_id, McpConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Not found")
    body = await request.json()
    names = {t.get("name") for t in json.loads(conn.tools_cache or "[]")}
    disabled = set(json.loads(conn.disabled_tools or "[]"))
    for name, on in (body.get("tools") or {}).items():
        if name in names:
            (disabled.discard if on else disabled.add)(name)
    conn.disabled_tools = json.dumps(sorted(disabled))
    db.commit()
    return JSONResponse({"connection": mcp_connection_public(conn)})


@app.post("/mcp/connections/{conn_id}/refresh")
async def mcp_refresh_tools(conn_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _mcp_require(user)
    conn = db.query(McpConnection).filter(McpConnection.id == conn_id, McpConnection.user_id == user.id).first()
    if not conn:
        raise HTTPException(status_code=404, detail="Not found")
    if conn.slug in CONNECT_OAUTH_SLUGS:
        conn.tools_cache = json.dumps(CONNECT_TOOLS.get(conn.slug) or [])
        db.commit()
        return JSONResponse({"connection": mcp_connection_public(conn)})
    try:
        tools = await mcp_with_conn(conn, db, lambda cl: cl.list_tools())
    except Exception as e:
        print(f"[mcp] refresh {conn.name} {type(e).__name__}: {_cap(e, 160)}", flush=True)
        log_user_facing_error("/mcp/refresh", type(e).__name__)
        return JSONResponse({"error": f"Could not reach {conn.name}. Please try again."}, status_code=502)
    conn.tools_cache = json.dumps([{"name": t.get("name"), "description": (t.get("description") or "")[:600], "inputSchema": t.get("inputSchema") or {},
                                    "annotations": t.get("annotations") or {}} for t in tools if t.get("name")][:80])
    db.commit()
    return JSONResponse({"connection": mcp_connection_public(conn)})


# GitHub and Google Connect. Tokens live in connect_tokens, encrypted with CONNECT_TOKEN_KEY,
# separate from MCP OAuth (which uses SECRET_KEY). Tiles stay Coming soon until both client env vars are set.
CONNECT_STATE_TTL = 600
CONNECT_OAUTH_SLUGS = {"github": "github", "gmail": "google", "calendar": "google", "drive": "google"}
CONNECT_PROVIDER_SLUGS = {"github": ("github",), "google": ("gmail", "calendar", "drive")}
GOOGLE_CONNECT_NOTE = "Google is in testing mode. Only test users added in the Google Cloud console can connect. One sign-in covers Gmail, Calendar, and Drive."
GOOGLE_CONNECT_SCOPES = GMAIL_OAUTH_SCOPES + (
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
)
# GitHub has no classic read-only private-repo scope. "repo" is requested so private repos can be listed
# and so confirmed write actions (commits, PRs, issues, new repos) can run with the user's token.
GITHUB_CONNECT_SCOPE = "read:user repo"


def github_oauth_ready() -> bool:
    return bool(os.getenv("GITHUB_OAUTH_CLIENT_ID", "").strip() and os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "").strip())


def google_oauth_ready() -> bool:
    return bool(os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip() and os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip())


def connect_google_scope() -> str:
    scope = " ".join(GOOGLE_CONNECT_SCOPES)
    for banned in GMAIL_FORBIDDEN_SCOPES:
        if banned in scope:
            raise RuntimeError("Google connect scope must not include send")
    return scope


def connect_catalog_with_oauth(listed: List[Dict[str, Any]], hidden: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """Promote GitHub or Google tiles only when that provider's client id and secret are both set."""
    show = set()
    if github_oauth_ready():
        show.add("github")
    if google_oauth_ready():
        show.update(("gmail", "calendar", "drive"))
    if not show:
        return {"catalog": listed, "unavailable": hidden}
    have = {row["slug"] for row in listed}
    kept = [row for row in hidden if row["slug"] not in show]
    extra: List[Dict[str, Any]] = []
    for slug in ("github", "gmail", "calendar", "drive"):
        if slug not in show or slug in have:
            continue
        cat = MCP_CATALOG_BY_SLUG[slug]
        provider = CONNECT_OAUTH_SLUGS[slug]
        tile = {
            "slug": slug, "name": cat["name"], "url": cat["url"], "auth": "oauth",
            "color": cat.get("color") or "#27272a", "desc": cat.get("desc") or "",
            "verified_tool": "", "oauth_start": f"/connect/{provider}/start",
        }
        if provider == "google":
            tile["note"] = GOOGLE_CONNECT_NOTE
        extra.append(tile)
    return {"catalog": listed + extra, "unavailable": kept}


class ConnectToken(Base):
    """Per-user OAuth token, encrypted with CONNECT_TOKEN_KEY. One row per provider."""
    __tablename__ = "connect_tokens"
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_connect_token_user_provider"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    provider = Column(String(32), nullable=False)
    secret_enc = Column(Text, nullable=False)
    scope = Column(String(500), nullable=True)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def _connect_key_raw() -> str:
    return os.getenv("CONNECT_TOKEN_KEY", "").strip()


def connect_fernet():
    from cryptography.fernet import Fernet
    raw = _connect_key_raw()
    if not raw:
        raise RuntimeError("CONNECT_TOKEN_KEY is not set")
    try:
        return Fernet(raw.encode())
    except Exception:
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest()))


def connect_encrypt(obj: Dict[str, Any]) -> str:
    return connect_fernet().encrypt(json.dumps(obj).encode()).decode()


def connect_decrypt(blob: Optional[str]) -> Dict[str, Any]:
    if not blob:
        return {}
    try:
        data = json.loads(connect_fernet().decrypt(blob.encode()).decode())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def connect_make_state(provider: str, user_id: int) -> str:
    if not _connect_key_raw():
        raise RuntimeError("CONNECT_TOKEN_KEY is not set")
    exp = int(time.time()) + CONNECT_STATE_TTL
    nonce = secrets.token_urlsafe(12)
    payload = f"{provider}|{user_id}|{exp}|{nonce}"
    sig = hmac.new(hashlib.sha256(("connect-state|" + _connect_key_raw()).encode()).digest(), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}|{sig}".encode()).decode().rstrip("=")


def connect_read_state(token: str, provider: str) -> Optional[int]:
    if not token or not _connect_key_raw():
        return None
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        provider_s, user_s, exp_s, nonce, sig = raw.split("|")
        payload = f"{provider_s}|{user_s}|{exp_s}|{nonce}"
        expect = hmac.new(hashlib.sha256(("connect-state|" + _connect_key_raw()).encode()).digest(), payload.encode(), hashlib.sha256).hexdigest()
        if provider_s != provider or not hmac.compare_digest(expect, sig):
            return None
        if int(exp_s) < int(time.time()) or not user_s.isdigit():
            return None
        return int(user_s)
    except Exception:
        return None


def connect_redirect_uri(provider: str, request: Optional[Request] = None) -> str:
    base = os.getenv("APP_URL", "").strip().rstrip("/")
    if not base and request is not None:
        base = str(request.base_url).rstrip("/")
    return f"{base}/connect/{provider}/callback"


def connect_authorize_url(provider: str, state: str, request: Request) -> str:
    redirect = connect_redirect_uri(provider, request)
    if provider == "github":
        q = urllib.parse.urlencode({
            "client_id": os.getenv("GITHUB_OAUTH_CLIENT_ID", "").strip(),
            "redirect_uri": redirect,
            "scope": GITHUB_CONNECT_SCOPE,
            "state": state,
        })
        return "https://github.com/login/oauth/authorize?" + q
    q = urllib.parse.urlencode({
        "client_id": os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip(),
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": connect_google_scope(),
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    })
    return "https://accounts.google.com/o/oauth2/v2/auth?" + q


def _connect_tool(name: str, description: str, props: Dict[str, Any], read_only: bool = True, destructive: bool = False) -> Dict[str, Any]:
    tool: Dict[str, Any] = {"name": name, "description": description, "inputSchema": {"type": "object", "properties": props}}
    ann: Dict[str, Any] = {}
    if read_only:
        ann["readOnlyHint"] = True
    if destructive:
        ann["destructiveHint"] = True
    if ann:
        tool["annotations"] = ann
    return tool


def github_question(text: str) -> bool:
    """True when the user is asking about GitHub repos, issues, PRs, or files."""
    t = (text or "").lower()
    if re.search(r"\bhugging\s?face\b|\bhuggingface\b", t) and not re.search(r"\bgithub\b", t):
        return False
    if re.search(r"\bgithub(?:\.com)?\b", t):
        return True
    if _gh_repo_from_text(text)[0]:
        return True
    if re.search(r"\b(?:repos?|repositor(?:y|ies))\b", t) and re.search(
        r"\b(?:my|mine|our|i have|do i have|show me|list|connected)\b", t
    ):
        return True
    if re.search(r"\b(?:pull requests?|\bprs?\b|issues?)\b", t) and re.search(r"\b(?:my|mine|our|repo|github)\b", t):
        return True
    if re.search(r"\b(?:files?|contents?|readme)\b", t) and re.search(r"\b(?:repo|github|repositor(?:y|ies))\b", t):
        return True
    return False


def github_write_question(text: str) -> bool:
    """True when the user asked to change GitHub state, not when they asked for local files."""
    t = text or ""
    if run5.wants_downloadable_files(t) and not re.search(r"\b(?:github|repos?|repositor(?:y|ies))\b", t, re.I):
        return False
    return run5.github_write_intent(t)


def github_read_tools_for(text: str) -> List[str]:
    t = (text or "").lower()
    wants_issues = bool(re.search(r"\bissues?\b", t))
    wants_prs = bool(re.search(r"\b(?:pull requests?|\bprs?\b)\b", t))
    owner, repo, _path = _gh_repo_from_text(text)
    if not (owner and repo) and re.search(r"\bdaedalus\b", t) and re.search(r"\b(?:repo|repository|files?|issues?|pr|pull|review|code)\b", t):
        parsed = run5.default_github_repo()
        if parsed:
            owner, repo = parsed
    wants_files = bool(
        (owner and repo)
        or (
            re.search(r"\b(?:files?|contents?|readme|code|source|review|audit|bugs?|errors?)\b", t)
            and (re.search(r"\b(?:repo|github|repositor(?:y|ies))\b", t) or (owner and repo))
        )
    )
    wants_repos = bool(re.search(r"\b(?:repos?|repositor(?:y|ies)|github)\b", t) and not (owner and repo and wants_files))
    out: List[str] = []
    if wants_repos:
        out.append("github_list_repos")
    if wants_issues:
        out.append("github_list_issues")
    if wants_prs:
        out.append("github_list_prs")
    if wants_files:
        out.append("github_list_files")
    if not out:
        out.append("github_list_repos")
    return out


def _gh_repo_from_text(text: str) -> Tuple[str, str, str]:
    raw = text or ""
    m = re.search(
        r"github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)(?:/(?:blob|tree)/[^/\s]+/([A-Za-z0-9_./-]+))?",
        raw,
        re.I,
    )
    if not m:
        m = re.search(r"\b([A-Za-z0-9][A-Za-z0-9_.-]{0,38})/([A-Za-z0-9_.-]+)(?:/(?:blob|tree)/[^/\s]+/([A-Za-z0-9_./-]+))?", raw)
        if m and "." in m.group(1):
            m = None
    if not m:
        return "", "", ""
    return _gh_part(m.group(1)), _gh_part(m.group(2)), _gh_path(m.group(3) or "")


def live_capabilities_note(conns: Optional[List["McpConnection"]] = None, web: bool = True) -> str:
    """Tell the model which apps are connected and that web search is available."""
    parts: List[str] = []
    apps: List[str] = []
    tool_bits: List[str] = []
    for conn in conns or []:
        label = (conn.name or conn.slug or "").strip()
        if label and label not in apps:
            apps.append(label)
        try:
            tools = json.loads(conn.tools_cache or "[]")
        except ValueError:
            tools = []
        for t in tools:
            n = t.get("name") or ""
            if not n:
                continue
            kind = "needs confirmation" if mcp_tool_is_destructive(t) else "read"
            tool_bits.append(f"{n} ({kind})")
    if apps:
        parts.append(
            "Connected apps for this user: " + ", ".join(apps) + ". "
            "Those apps are available right now. Use CONNECTED APP RESULTS when present. "
            "Never say you cannot access a connected app, its repositories, or its data. "
            "Read tools may already have been run for this turn. "
            "Create, update, delete, and comment actions wait for a confirmation card."
        )
        if tool_bits:
            parts.append("Available connected-app tools: " + ", ".join(tool_bits[:28]) + ".")
    if web:
        parts.append(WEB_CAPABILITY_NOTE)
    return "\n".join(parts)


CONNECT_TOOLS: Dict[str, List[Dict[str, Any]]] = {
    "github": [
        _connect_tool("github_list_repos", "List the signed-in user's GitHub repositories.", {"per_page": {"type": "integer"}}),
        _connect_tool("github_list_issues", "List GitHub issues. Pass owner and repo, or omit both to list the signed-in user's issues.", {"owner": {"type": "string"}, "repo": {"type": "string"}}),
        _connect_tool("github_list_prs", "List GitHub pull requests. Pass owner and repo, or omit both to list the signed-in user's pull requests.", {"owner": {"type": "string"}, "repo": {"type": "string"}}),
        _connect_tool("github_list_files", "List files in a GitHub repository, or read one file. Pass owner, repo, and optional path.",
                     {"owner": {"type": "string"}, "repo": {"type": "string"}, "path": {"type": "string"}}),
        _connect_tool("github_create_repo", "Create a GitHub repository for the signed-in user. Needs confirmation.",
                     {"name": {"type": "string"}, "description": {"type": "string"}, "private": {"type": "boolean"}}, read_only=False, destructive=True),
        _connect_tool("github_commit_file", "Create or update a file in a GitHub repository and commit it. Needs confirmation.",
                     {"owner": {"type": "string"}, "repo": {"type": "string"}, "path": {"type": "string"}, "content": {"type": "string"},
                      "message": {"type": "string"}, "branch": {"type": "string"}}, read_only=False, destructive=True),
        _connect_tool("github_create_pr", "Open a GitHub pull request. Needs confirmation.",
                     {"owner": {"type": "string"}, "repo": {"type": "string"}, "title": {"type": "string"}, "head": {"type": "string"},
                      "base": {"type": "string"}, "body": {"type": "string"}}, read_only=False, destructive=True),
        _connect_tool("github_create_issue", "Create a GitHub issue. Needs confirmation.",
                     {"owner": {"type": "string"}, "repo": {"type": "string"}, "title": {"type": "string"}, "body": {"type": "string"}}, read_only=False, destructive=True),
        _connect_tool("github_comment_issue", "Comment on a GitHub issue or pull request. Needs confirmation.",
                     {"owner": {"type": "string"}, "repo": {"type": "string"}, "number": {"type": "integer"}, "body": {"type": "string"}}, read_only=False, destructive=True),
    ],
    "gmail": [
        _connect_tool("gmail_search", "Search the signed-in user's Gmail. Read only.", {"q": {"type": "string"}}),
        _connect_tool("gmail_save_draft", "Save a Gmail draft. This does not send mail.", {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}}, read_only=False),
    ],
    "calendar": [
        _connect_tool("calendar_list_events", "List upcoming events on the primary Google calendar.", {"max_results": {"type": "integer"}}),
    ],
    "drive": [
        _connect_tool("drive_search", "Search files in the signed-in user's Google Drive.", {"query": {"type": "string"}}),
    ],
}


def connect_put_token(db: Session, user_id: int, provider: str, secret: Dict[str, Any], scope: str = "") -> ConnectToken:
    row = db.query(ConnectToken).filter(ConnectToken.user_id == user_id, ConnectToken.provider == provider).first()
    if row is None:
        row = ConnectToken(user_id=user_id, provider=provider)
        db.add(row)
    row.secret_enc = connect_encrypt(secret)
    row.scope = (scope or "")[:500]
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return row


def connect_ensure_rows(db: Session, user: "User", provider: str) -> None:
    for slug in CONNECT_PROVIDER_SLUGS[provider]:
        cat = MCP_CATALOG_BY_SLUG[slug]
        conn = db.query(McpConnection).filter(McpConnection.user_id == user.id, McpConnection.slug == slug).first()
        if conn is None:
            conn = McpConnection(user_id=user.id, slug=slug, name=cat["name"], url=cat["url"])
            db.add(conn)
        conn.name = cat["name"]
        conn.url = cat["url"]
        conn.auth_type = "oauth"
        conn.transport = "http"
        conn.secret_enc = None
        conn.tools_cache = json.dumps(CONNECT_TOOLS[slug])
    db.commit()


async def connect_http(method: str, url: str, headers: Optional[Dict[str, str]] = None, data: Optional[Dict[str, Any]] = None,
                       json_body: Optional[Dict[str, Any]] = None, params: Optional[Dict[str, Any]] = None) -> Tuple[int, Any]:
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.request(method, url, headers=headers, data=data, json=json_body, params=params)
    try:
        body = response.json()
    except Exception:
        body = {"text": (response.text or "")[:2000]}
    return response.status_code, body


def _connect_clip(text: str) -> str:
    text = (text or "").strip() or "(empty result)"
    if len(text) <= MCP_RESULT_CAP:
        return text
    return text[:MCP_RESULT_CAP] + "\n[truncated]"


def _gh_part(value: Any) -> str:
    text = str(value or "").strip()
    return text if re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", text) else ""


def _gh_path(value: Any) -> str:
    text = str(value or "").strip().lstrip("/")
    if not text or len(text) > 400 or ".." in text:
        return ""
    return text if re.fullmatch(r"[A-Za-z0-9_./-]{1,400}", text) else ""


def connect_sync_tool_cache(db: Session, user: "User") -> None:
    """Keep GitHub/Google tool lists current so already-connected tiles pick up new write actions."""
    changed = False
    for slug in CONNECT_OAUTH_SLUGS:
        conn = db.query(McpConnection).filter(McpConnection.user_id == user.id, McpConnection.slug == slug).first()
        if conn is None or slug not in CONNECT_TOOLS:
            continue
        blob = json.dumps(CONNECT_TOOLS[slug])
        if conn.tools_cache != blob:
            conn.tools_cache = blob
            changed = True
    if changed:
        db.commit()


async def connect_bearer(db: Session, user_id: int, provider: str) -> str:
    row = db.query(ConnectToken).filter(ConnectToken.user_id == user_id, ConnectToken.provider == provider).first()
    if row is None:
        raise RuntimeError("not connected")
    secret = connect_decrypt(row.secret_enc)
    token = str(secret.get("access_token") or "")
    refresh = str(secret.get("refresh_token") or "")
    expires_at = float(secret.get("expires_at") or 0)
    if refresh and expires_at and expires_at <= time.time() + 60:
        if provider == "google":
            status, body = await connect_http("POST", "https://oauth2.googleapis.com/token", data={
                "client_id": os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip(),
                "client_secret": os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip(),
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            })
        else:
            status, body = await connect_http("POST", "https://github.com/login/oauth/access_token", headers={"Accept": "application/json"}, data={
                "client_id": os.getenv("GITHUB_OAUTH_CLIENT_ID", "").strip(),
                "client_secret": os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "").strip(),
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            })
        if status == 200 and isinstance(body, dict) and body.get("access_token"):
            secret["access_token"] = body["access_token"]
            if body.get("refresh_token"):
                secret["refresh_token"] = body["refresh_token"]
            if body.get("expires_in"):
                secret["expires_at"] = time.time() + int(body["expires_in"])
            row.secret_enc = connect_encrypt(secret)
            row.updated_at = datetime.now(timezone.utc)
            db.commit()
            token = str(secret["access_token"])
    if not token:
        raise RuntimeError("missing access token")
    return token


async def connect_call_tool(db: Session, user: "User", slug: str, tool: str, args: Optional[Dict[str, Any]]) -> str:
    args = args or {}
    if slug == "github":
        args = run5.normalize_tool_args(args)
        mapped = run5.infer_tool_name(tool, args) or run5.resolve_tool_name(tool) or tool
        if mapped == "github_get_file":
            mapped = "github_list_files"
        tool = mapped
    provider = CONNECT_OAUTH_SLUGS.get(slug)
    if not provider:
        return "That app is not connected with sign-in."
    if slug == "gmail" and mcp_gmail_would_send(tool, args):
        return "Daedalus does not send email. It can read, search, and save drafts only."
    token = await connect_bearer(db, user.id, provider)
    if provider == "github":
        headers = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "User-Agent": "Daedalus", "X-GitHub-Api-Version": "2022-11-28"}
        if tool == "github_list_repos":
            status, body = await connect_http("GET", "https://api.github.com/user/repos", headers=headers, params={"per_page": 20, "sort": "updated"})
            if status != 200 or not isinstance(body, list):
                return "GitHub did not return repositories."
            lines = [str(repo.get("full_name")) for repo in body[:20] if isinstance(repo, dict) and repo.get("full_name")]
            return _connect_clip("\n".join(lines) or "No repositories.")
        if tool == "github_list_issues":
            owner, repo = _gh_part(args.get("owner")), _gh_part(args.get("repo"))
            if bool(owner) != bool(repo):
                return "Pass both owner and repo, or neither."
            if owner and repo:
                status, body = await connect_http("GET", f"https://api.github.com/repos/{owner}/{repo}/issues", headers=headers, params={"per_page": 10, "state": "open"})
            else:
                status, body = await connect_http("GET", "https://api.github.com/issues", headers=headers, params={"filter": "all", "per_page": 10})
            if status != 200 or not isinstance(body, list):
                return "GitHub did not return issues."
            lines = [f"#{item.get('number')} {item.get('title')}" for item in body[:10] if isinstance(item, dict) and item.get("title")]
            return _connect_clip("\n".join(lines) or "No issues.")
        if tool == "github_list_prs":
            owner, repo = _gh_part(args.get("owner")), _gh_part(args.get("repo"))
            if bool(owner) != bool(repo):
                return "Pass both owner and repo, or neither."
            if owner and repo:
                status, body = await connect_http("GET", f"https://api.github.com/repos/{owner}/{repo}/pulls", headers=headers, params={"per_page": 10, "state": "open"})
                items = body if isinstance(body, list) else []
            else:
                status, body = await connect_http("GET", "https://api.github.com/search/issues", headers=headers, params={"q": "is:pr author:@me", "per_page": 10})
                items = (body.get("items") or []) if isinstance(body, dict) else []
            if status != 200:
                return "GitHub did not return pull requests."
            lines = [f"#{item.get('number')} {item.get('title')}" for item in items[:10] if isinstance(item, dict) and item.get("title")]
            return _connect_clip("\n".join(lines) or "No pull requests.")
        if tool == "github_list_files":
            owner, repo = _gh_part(args.get("owner")), _gh_part(args.get("repo"))
            path = _gh_path(args.get("path"))
            if not owner or not repo:
                return "Pass owner and repo."
            recursive = bool(args.get("recursive")) and not path
            if recursive:
                st, meta = await connect_http("GET", f"https://api.github.com/repos/{owner}/{repo}", headers=headers)
                branch = ""
                if st == 200 and isinstance(meta, dict):
                    branch = _gh_part(meta.get("default_branch")) or "main"
                tree_ref = branch or "HEAD"
                st, tree = await connect_http(
                    "GET", f"https://api.github.com/repos/{owner}/{repo}/git/trees/{urllib.parse.quote(tree_ref, safe='')}",
                    headers=headers, params={"recursive": "1"},
                )
                if st == 200 and isinstance(tree, dict) and isinstance(tree.get("tree"), list):
                    lines = []
                    for item in tree.get("tree") or []:
                        if not isinstance(item, dict) or not item.get("path"):
                            continue
                        kind = "blob" if item.get("type") == "blob" else (item.get("type") or "file")
                        lines.append(f"{kind} {item.get('path')}")
                        if len(lines) >= 200:
                            break
                    return _connect_clip("\n".join(lines) or "No files.")
            encoded = urllib.parse.quote(path, safe="/") if path else ""
            url = f"https://api.github.com/repos/{owner}/{repo}/contents" + (f"/{encoded}" if encoded else "")
            status, body = await connect_http("GET", url, headers=headers)
            if status != 200:
                return "GitHub did not return files."
            if isinstance(body, list):
                lines = []
                for item in body[:40]:
                    if isinstance(item, dict) and item.get("name"):
                        lines.append(f"{item.get('type') or 'file'} {item.get('path') or item.get('name')}")
                return _connect_clip("\n".join(lines) or "No files.")
            if isinstance(body, dict):
                name = body.get("path") or body.get("name") or path or "file"
                if body.get("encoding") == "base64" and body.get("content"):
                    try:
                        raw = base64.b64decode(str(body.get("content")).encode()).decode("utf-8", "replace")
                    except Exception:
                        raw = "(binary file)"
                    cap = run5.GITHUB_PREFETCH_FILE_CHARS if path else MCP_RESULT_CAP
                    clipped = raw if len(raw) <= cap else raw[:cap] + "\n[truncated]"
                    return _connect_clip(f"{name}\n{clipped}") if cap <= MCP_RESULT_CAP else f"{name}\n{clipped}"
                return _connect_clip(str(body.get("html_url") or name))
            return "GitHub did not return files."
        if tool == "github_create_repo":
            name = _gh_part(args.get("name"))
            if not name:
                return "Pass a repository name."
            payload = {"name": name, "private": bool(args.get("private")), "auto_init": True}
            desc = str(args.get("description") or "").strip()[:200]
            if desc:
                payload["description"] = desc
            status, body = await connect_http("POST", "https://api.github.com/user/repos", headers=headers, json_body=payload)
            if status not in (200, 201) or not isinstance(body, dict) or not body.get("full_name"):
                return "GitHub could not create that repository."
            return _connect_clip("Created " + str(body.get("html_url") or body.get("full_name")))
        if tool == "github_commit_file":
            owner, repo, path = _gh_part(args.get("owner")), _gh_part(args.get("repo")), _gh_path(args.get("path"))
            if not owner or not repo or not path:
                return "Pass owner, repo, and path."
            message = str(args.get("message") or ("Update " + path)).strip()[:200] or ("Update " + path)
            content = str(args.get("content") or "")
            branch = _gh_part(args.get("branch"))
            encoded_path = urllib.parse.quote(path, safe="/")
            params = {"ref": branch} if branch else None
            st, existing = await connect_http("GET", f"https://api.github.com/repos/{owner}/{repo}/contents/{encoded_path}", headers=headers, params=params)
            put_body: Dict[str, Any] = {"message": message, "content": base64.b64encode(content.encode()).decode()}
            if st == 200 and isinstance(existing, dict) and existing.get("sha"):
                put_body["sha"] = existing["sha"]
            if branch:
                put_body["branch"] = branch
            status, body = await connect_http("PUT", f"https://api.github.com/repos/{owner}/{repo}/contents/{encoded_path}", headers=headers, json_body=put_body)
            if status not in (200, 201) or not isinstance(body, dict):
                return "GitHub could not save that file."
            commit = (body.get("commit") or {}) if isinstance(body.get("commit"), dict) else {}
            return _connect_clip("Committed " + path + ((" " + str(commit.get("html_url") or commit.get("sha") or "")).rstrip()))
        if tool == "github_create_pr":
            owner, repo = _gh_part(args.get("owner")), _gh_part(args.get("repo"))
            head, base = _gh_part(args.get("head")), _gh_part(args.get("base")) or "main"
            title = str(args.get("title") or "").strip()[:200]
            if not owner or not repo or not head or not title:
                return "Pass owner, repo, head branch, and title."
            payload = {"title": title, "head": head, "base": base, "body": str(args.get("body") or "")[:4000]}
            status, body = await connect_http("POST", f"https://api.github.com/repos/{owner}/{repo}/pulls", headers=headers, json_body=payload)
            if status not in (200, 201) or not isinstance(body, dict) or not body.get("html_url"):
                return "GitHub could not open that pull request."
            return _connect_clip("Opened " + str(body.get("html_url")))
        if tool == "github_create_issue":
            owner, repo = _gh_part(args.get("owner")), _gh_part(args.get("repo"))
            title = str(args.get("title") or "").strip()[:200]
            if not owner or not repo or not title:
                return "Pass owner, repo, and title."
            payload = {"title": title, "body": str(args.get("body") or "")[:4000]}
            status, body = await connect_http("POST", f"https://api.github.com/repos/{owner}/{repo}/issues", headers=headers, json_body=payload)
            if status not in (200, 201) or not isinstance(body, dict) or not body.get("html_url"):
                return "GitHub could not create that issue."
            return _connect_clip("Opened " + str(body.get("html_url")))
        if tool == "github_comment_issue":
            owner, repo = _gh_part(args.get("owner")), _gh_part(args.get("repo"))
            try:
                number = int(args.get("number") or 0)
            except (TypeError, ValueError):
                number = 0
            body_text = str(args.get("body") or "").strip()[:4000]
            if not owner or not repo or number < 1 or not body_text:
                return "Pass owner, repo, number, and a comment."
            status, body = await connect_http("POST", f"https://api.github.com/repos/{owner}/{repo}/issues/{number}/comments", headers=headers, json_body={"body": body_text})
            if status not in (200, 201) or not isinstance(body, dict) or not body.get("html_url"):
                return "GitHub could not add that comment."
            return _connect_clip("Commented " + str(body.get("html_url")))
        return "Unknown tool."
    headers = {"Authorization": "Bearer " + token}
    if tool == "gmail_search":
        status, body = await connect_http("GET", "https://gmail.googleapis.com/gmail/v1/users/me/messages", headers=headers, params={"q": str(args.get("q") or ""), "maxResults": 5})
        if status != 200 or not isinstance(body, dict):
            return "Gmail did not return messages."
        lines = []
        for item in (body.get("messages") or [])[:5]:
            mid = item.get("id") if isinstance(item, dict) else None
            if not mid:
                continue
            st, msg = await connect_http("GET", f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{mid}", headers=headers, params={"format": "metadata", "metadataHeaders": ["Subject", "From"]})
            if st != 200 or not isinstance(msg, dict):
                continue
            headers_list = ((msg.get("payload") or {}).get("headers") or [])
            subject = next((h.get("value") for h in headers_list if str(h.get("name") or "").lower() == "subject"), "")
            sender = next((h.get("value") for h in headers_list if str(h.get("name") or "").lower() == "from"), "")
            lines.append(" | ".join(part for part in (subject, sender, msg.get("snippet")) if part))
        return _connect_clip("\n".join(lines) or "No messages.")
    if tool == "gmail_save_draft":
        raw_msg = "To: %s\r\nSubject: %s\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n%s" % (str(args.get("to") or ""), str(args.get("subject") or ""), str(args.get("body") or ""))
        raw = base64.urlsafe_b64encode(raw_msg.encode()).decode()
        status, body = await connect_http("POST", "https://gmail.googleapis.com/gmail/v1/users/me/drafts", headers=dict(headers, **{"Content-Type": "application/json"}), json_body={"message": {"raw": raw}})
        if status not in (200, 201):
            return "Could not save the draft."
        return "Draft saved."
    if tool == "calendar_list_events":
        status, body = await connect_http("GET", "https://www.googleapis.com/calendar/v3/calendars/primary/events", headers=headers, params={
            "timeMin": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "singleEvents": "true", "orderBy": "startTime", "maxResults": 10,
        })
        if status != 200 or not isinstance(body, dict):
            return "Calendar did not return events."
        lines = []
        for item in (body.get("items") or [])[:10]:
            if not isinstance(item, dict):
                continue
            start = (item.get("start") or {}).get("dateTime") or (item.get("start") or {}).get("date") or ""
            lines.append(" ".join(part for part in (str(item.get("summary") or "Event"), str(start)) if part))
        return _connect_clip("\n".join(lines) or "No upcoming events.")
    if tool == "drive_search":
        query = re.sub(r"['\\]", " ", str(args.get("query") or args.get("q") or ""))[:80].strip()
        params: Dict[str, Any] = {"pageSize": 10, "fields": "files(id,name,mimeType,modifiedTime)"}
        if query:
            params["q"] = f"name contains '{query}'"
        status, body = await connect_http("GET", "https://www.googleapis.com/drive/v3/files", headers=headers, params=params)
        if status != 200 or not isinstance(body, dict):
            return "Drive did not return files."
        lines = [str(item.get("name")) for item in (body.get("files") or [])[:10] if isinstance(item, dict) and item.get("name")]
        return _connect_clip("\n".join(lines) or "No files.")
    return "Unknown tool."


async def connect_run_github_reads(db: Session, user: "User", user_text: str, conn: McpConnection) -> List[Dict[str, Any]]:
    """Call GitHub read tools for this prompt so the 1.2 answer does not depend on Groq tool_choice."""
    names = github_read_tools_for(user_text)
    owner, repo, path = _gh_repo_from_text(user_text)
    if not (owner and repo):
        parsed = run5.parse_github_repo(user_text)
        if not parsed and re.search(r"\bdaedalus\b", (user_text or "").lower()):
            parsed = run5.default_github_repo()
        if parsed:
            owner, repo = parsed
    results: List[Dict[str, Any]] = []
    tree_out = ""
    for tool in names:
        args: Dict[str, Any] = {}
        if tool in ("github_list_issues", "github_list_prs", "github_list_files"):
            if owner and repo:
                args = {"owner": owner, "repo": repo}
            elif tool == "github_list_files":
                continue
            if tool == "github_list_files":
                if path:
                    args["path"] = path
                else:
                    args["recursive"] = True
        try:
            out = await connect_call_tool(db, user, "github", tool, args)
        except Exception:
            out = "That connected app couldn't complete the request. Please try again."
        if tool == "github_list_files":
            tree_out = out
        results.append({"server": conn.name or "GitHub", "tool": tool, "args": args, "out": out})
    if owner and repo:
        extra = run5.pick_prefetch_paths(user_text, tree_out)
        have = {path} if path else set()
        for extra_path in extra:
            if extra_path in have:
                continue
            args = {"owner": owner, "repo": repo, "path": extra_path}
            try:
                out = await connect_call_tool(db, user, "github", "github_list_files", args)
            except Exception:
                out = "That connected app couldn't complete the request. Please try again."
            results.append({"server": conn.name or "GitHub", "tool": "github_get_file", "args": args, "out": out})
            have.add(extra_path)
    return results


def _connect_page(ok: bool, msg: str) -> HTMLResponse:
    safe = html.escape(msg)
    flag = "true" if ok else "false"
    return HTMLResponse(
        "<!doctype html><meta charset='utf-8'><title>Daedalus</title>"
        "<body style='font-family:system-ui;background:#0b0b0f;color:#eee;padding:24px'>"
        f"<p>{safe}</p><p><a href='/' style='color:#c7c7ff'>Back to Daedalus</a></p>"
        "<script>try{if(window.opener){window.opener.postMessage({type:'daedalus-mcp',ok:"
        + flag + ",message:" + json.dumps(msg) + "}, window.location.origin);}}catch(e){}</script>"
    )


def _connect_missing_key() -> JSONResponse:
    return JSONResponse({"error": "CONNECT_TOKEN_KEY is not set, so tokens cannot be stored."}, status_code=400)


@app.get("/connect/github/start")
async def connect_github_start(request: Request, user: User = Depends(get_current_user)):
    _mcp_require(user)
    if not github_oauth_ready():
        return JSONResponse({"error": "GitHub connect is coming soon."}, status_code=400)
    if not _connect_key_raw():
        return _connect_missing_key()
    return JSONResponse({"authorize_url": connect_authorize_url("github", connect_make_state("github", user.id), request)})


@app.get("/connect/google/start")
async def connect_google_start(request: Request, user: User = Depends(get_current_user)):
    _mcp_require(user)
    if not google_oauth_ready():
        return JSONResponse({"error": "Google connect is coming soon."}, status_code=400)
    if not _connect_key_raw():
        return _connect_missing_key()
    return JSONResponse({"authorize_url": connect_authorize_url("google", connect_make_state("google", user.id), request)})


async def connect_finish(provider: str, request: Request, code: str, state: str, error: str, db: Session) -> HTMLResponse:
    if error or not code:
        return _connect_page(False, "Sign-in was cancelled.")
    user_id = connect_read_state(state, provider)
    if user_id is None:
        return _connect_page(False, "That sign-in link expired or did not match. Start again from Connect Apps.")
    user = db.query(User).filter(User.id == user_id).first()
    if user is None or not _connect_key_raw():
        return _connect_page(False, "Could not finish connecting.")
    redirect = connect_redirect_uri(provider, request)
    if provider == "github":
        status, body = await connect_http("POST", "https://github.com/login/oauth/access_token", headers={"Accept": "application/json"}, data={
            "client_id": os.getenv("GITHUB_OAUTH_CLIENT_ID", "").strip(),
            "client_secret": os.getenv("GITHUB_OAUTH_CLIENT_SECRET", "").strip(),
            "code": code,
            "redirect_uri": redirect,
        })
    else:
        status, body = await connect_http("POST", "https://oauth2.googleapis.com/token", data={
            "client_id": os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip(),
            "client_secret": os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip(),
            "code": code,
            "redirect_uri": redirect,
            "grant_type": "authorization_code",
        })
    if status != 200 or not isinstance(body, dict) or not body.get("access_token"):
        return _connect_page(False, "Could not finish connecting.")
    secret = {
        "access_token": body["access_token"],
        "refresh_token": body.get("refresh_token") or "",
        "token_type": body.get("token_type") or "Bearer",
        "scope": body.get("scope") or "",
    }
    if body.get("expires_in"):
        secret["expires_at"] = time.time() + int(body["expires_in"])
    old = db.query(ConnectToken).filter(ConnectToken.user_id == user.id, ConnectToken.provider == provider).first()
    if old and not secret["refresh_token"]:
        prev = connect_decrypt(old.secret_enc)
        if prev.get("refresh_token"):
            secret["refresh_token"] = prev["refresh_token"]
    connect_put_token(db, user.id, provider, secret, str(secret.get("scope") or ""))
    connect_ensure_rows(db, user, provider)
    label = "GitHub" if provider == "github" else "Google"
    return _connect_page(True, f"{label} is connected. You can close this window.")


@app.get("/connect/github/callback", response_class=HTMLResponse)
async def connect_github_callback(request: Request, code: str = "", state: str = "", error: str = "", db: Session = Depends(get_db)):
    return await connect_finish("github", request, code, state, error, db)


@app.get("/connect/google/callback", response_class=HTMLResponse)
async def connect_google_callback(request: Request, code: str = "", state: str = "", error: str = "", db: Session = Depends(get_db)):
    return await connect_finish("google", request, code, state, error, db)


@app.delete("/mcp/connections/{conn_id}")
async def mcp_disconnect(conn_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _mcp_require(user)
    conn = db.query(McpConnection).filter(McpConnection.id == conn_id, McpConnection.user_id == user.id).first()
    if not conn:
        return JSONResponse({"deleted": False})
    provider = CONNECT_OAUTH_SLUGS.get(conn.slug)
    db.delete(conn)
    db.commit()
    if provider:
        left = db.query(McpConnection).filter(McpConnection.user_id == user.id, McpConnection.slug.in_(CONNECT_PROVIDER_SLUGS[provider])).count()
        if left == 0:
            db.query(ConnectToken).filter(ConnectToken.user_id == user.id, ConnectToken.provider == provider).delete()
            db.commit()
    return JSONResponse({"deleted": True})


# ---------------------------------------------------------------------------
# Legal and contact pages: /terms, /privacy, /refund, /contact. Rendered server-side in the app's dark theme.
# ---------------------------------------------------------------------------
CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "buxai@astrovect.online").strip()
LEGAL_UPDATED = "October 29, 2026"

_LEGAL_SHELL = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Daedalus by AstroVectAI</title><meta name="description" content="{title} for Daedalus by AstroVectAI.">
<link rel="canonical" href="https://astrovect.online{path}">
<style>
:root {{ --bg:#0a0a0c; --panel:#111116; --border:rgba(255,255,255,0.08); --text:#ececf1; --muted:#9a9aa6; --accent:#ffffff; }}
* {{ box-sizing:border-box; margin:0; padding:0; }}
body {{ background:var(--bg); color:var(--text); font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; line-height:1.65; -webkit-font-smoothing:antialiased; }}
a {{ color:#c7c7ff; text-decoration:none; }} a:hover {{ text-decoration:underline; }}
.top {{ border-bottom:1px solid var(--border); position:sticky; top:0; background:rgba(10,10,12,0.85); backdrop-filter:blur(10px); z-index:2; }}
.wrap {{ max-width:780px; margin:0 auto; padding:0 22px; }}
.top .wrap {{ display:flex; align-items:center; justify-content:space-between; height:58px; }}
.brand {{ color:var(--text); font-weight:650; letter-spacing:-0.01em; }} .brand span {{ color:var(--muted); font-weight:500; }}
.back {{ font-size:0.86rem; color:var(--muted); border:1px solid var(--border); border-radius:999px; padding:6px 14px; }}
main {{ padding:44px 0 30px; }}
h1 {{ font-size:2rem; letter-spacing:-0.02em; line-height:1.2; }}
.updated {{ color:var(--muted); font-size:0.85rem; margin:8px 0 28px; }}
.lead {{ font-size:1.02rem; color:#d6d6de; margin-bottom:26px; }}
h2 {{ font-size:1.1rem; margin:30px 0 8px; letter-spacing:-0.01em; }}
p, li {{ color:#c9c9d3; font-size:0.95rem; }} p + p {{ margin-top:10px; }}
ul {{ padding-left:20px; margin:8px 0; }} li {{ margin:5px 0; }}
.card {{ background:var(--panel); border:1px solid var(--border); border-radius:16px; padding:22px; margin-top:18px; }}
label {{ display:block; font-size:0.82rem; color:var(--muted); margin:14px 0 6px; }}
input, select, textarea {{ width:100%; background:#0c0c10; color:var(--text); border:1px solid var(--border); border-radius:10px; padding:11px 12px; font:inherit; font-size:0.93rem; outline:none; transition:border-color .15s; }}
input:focus, select:focus, textarea:focus {{ border-color:rgba(255,255,255,0.35); }}
textarea {{ min-height:140px; resize:vertical; }}
.btn {{ margin-top:16px; background:var(--accent); color:#0a0a0c; border:none; border-radius:999px; padding:11px 22px; font-weight:600; cursor:pointer; font:inherit; font-weight:600; }}
.btn:disabled {{ opacity:.6; cursor:default; }}
.hp {{ position:absolute; left:-9999px; }}
#form-status {{ margin-top:12px; font-size:0.9rem; }}
footer {{ border-top:1px solid var(--border); margin-top:40px; padding:24px 0 40px; color:#6e6e78; font-size:0.84rem; }}
footer .wrap {{ display:flex; justify-content:space-between; flex-wrap:wrap; gap:10px; }}
footer nav a {{ color:var(--muted); margin-left:16px; }} footer nav a:first-child {{ margin-left:0; }}
footer nav a[aria-current] {{ color:var(--text); }}
.ph {{ background: rgba(250, 204, 21, 0.18); color: #fde68a; border-radius: 4px; padding: 0 4px; font-weight: 650; }}
table {{ width: 100%; border-collapse: collapse; margin: 12px 0 16px; }}
th, td {{ border: 1px solid var(--border); padding: 8px 10px; text-align: left; color: #c9c9d3; font-size: 0.92rem; }}
th {{ color: var(--text); font-weight: 650; }}
</style></head><body>
<div class="top"><div class="wrap"><a class="brand" href="/">Daedalus <span>by AstroVectAI</span></a><a class="back" href="/">Back to Daedalus</a></div></div>
<main><div class="wrap"><h1>{title}</h1><div class="updated">Last updated {updated}</div>{body}</div></main>
<footer><div class="wrap"><span>&copy; 2026 Daedalus by AstroVectAI</span><nav>{nav}</nav></div></footer>
{script}
</body></html>"""

_LEGAL_NAV = [("/terms", "Terms"), ("/privacy", "Privacy"), ("/refund", "Refund Policy"), ("/contact", "Contact"), ("/status", "Status")]


def _mailto() -> str:
    e = html.escape(CONTACT_EMAIL)
    return f'<a href="mailto:{e}">{e}</a>'


_LEGAL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "legal")


def _md_inline(text: str) -> str:
    text = html.escape(text or "")
    text = re.sub(r"\[PLACEHOLDER:[^\]]+\]", lambda m: f'<span class="ph">{m.group(0)}</span>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)

    def _url(match):
        raw = match.group(1)
        trimmed = raw.rstrip(".,;:)")
        return f'<a href="{trimmed}">{trimmed}</a>{raw[len(trimmed):]}'

    text = re.sub(r"(https://[^\s<]+)", _url, text)
    text = re.sub(r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", r'<a href="mailto:\1">\1</a>', text)
    return text


def _md_to_html(md: str) -> str:
    lines = (md or "").replace("\r\n", "\n").split("\n")
    out: List[str] = []
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and lines[i].startswith("# "):
        i += 1
    para: List[str] = []
    items: List[str] = []
    table: List[str] = []

    def flush_para() -> None:
        nonlocal para
        if para:
            out.append("<p>" + _md_inline(" ".join(para)) + "</p>")
            para = []

    def flush_items() -> None:
        nonlocal items
        if items:
            out.append("<ul>" + "".join(f"<li>{_md_inline(x)}</li>" for x in items) + "</ul>")
            items = []

    def flush_table() -> None:
        nonlocal table
        if not table:
            return
        parsed = []
        for row in table:
            if re.match(r"^\s*\|?\s*:?-{3,}", row):
                continue
            parsed.append([c.strip() for c in row.strip().strip("|").split("|")])
        table = []
        if not parsed:
            return
        head, body = parsed[0], parsed[1:]
        html_rows = "<thead><tr>" + "".join(f"<th>{_md_inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
        html_rows += "".join("<tr>" + "".join(f"<td>{_md_inline(c)}</td>" for c in row) + "</tr>" for row in body)
        out.append(f"<table>{html_rows}</tbody></table>")

    while i < len(lines):
        line = lines[i]
        if not line.strip():
            flush_para(); flush_items(); flush_table()
            i += 1
            continue
        if line.startswith("## "):
            flush_para(); flush_items(); flush_table()
            out.append("<h2>" + _md_inline(line[3:].strip()) + "</h2>")
            i += 1
            continue
        if line.lstrip().startswith("|"):
            flush_para(); flush_items()
            table.append(line)
            i += 1
            continue
        if re.match(r"^\s*-\s+", line):
            flush_para(); flush_table()
            items.append(re.sub(r"^\s*-\s+", "", line))
            i += 1
            continue
        flush_items(); flush_table()
        para.append(line.strip())
        i += 1
    flush_para(); flush_items(); flush_table()
    return "\n".join(out)


def _legal_from(name: str) -> str:
    path = os.path.join(_LEGAL_DIR, name)
    with open(path, encoding="utf-8") as handle:
        return _md_to_html(handle.read())


def _legal_terms() -> str:
    return _legal_from("terms-of-service.md")


def _legal_privacy() -> str:
    return _legal_from("privacy-policy.md")


def _legal_refund() -> str:
    return f"""
<p class="lead">There are no refunds for Daedalus. You can cancel a paid plan at any time, and access continues through the end of the period you already paid for.</p>
<h2>Cash App passes</h2>
<p>Plus ($4), Premium ($8, or $4.50 the first month), and Dev ($15, or $7.50 the first month) are paid with Cash App. First-month prices are once per account and once per Cash App handle. Each payment buys 30 days and does not renew by itself. Cancelling, or simply not paying again, does not cut off a period you already paid for. When that period ends, the account returns to Free.</p>
<h2>Moving from Plus to Premium</h2>
<p>If you already have Plus, you can move to Premium by paying the $4 difference. Premium then lasts until the same end date. There is nothing to refund on the Plus portion.</p>
<h2>How to cancel or ask a billing question</h2>
<p>You do not need to send a cancellation notice for a Cash App pass, because it does not renew. To close your account, or if a payment did not unlock the plan you paid for, email {_mailto()} or use the <a href="/contact">contact form</a> with the email address on your account, the payment date, and your payment code. See also the <a href="/terms">Terms of Service</a>.</p>"""


def _legal_contact() -> str:
    return f"""
<p class="lead">Questions, billing problems, bug reports, data or deletion requests: we read every message. Email {_mailto()} or use the form below.</p>
<div class="card">
<form id="contact-form" novalidate>
<label for="c-name">Name (optional)</label><input id="c-name" name="name" maxlength="120" autocomplete="name">
<label for="c-email">Your email</label><input id="c-email" name="email" type="email" maxlength="255" required autocomplete="email">
<label for="c-topic">Topic</label><select id="c-topic" name="topic"><option>General question</option><option>Billing or refund</option><option>Bug report</option><option>Privacy or account deletion</option><option>Other</option></select>
<label for="c-body">Message</label><textarea id="c-body" name="body" maxlength="5000" required></textarea>
<input class="hp" tabindex="-1" autocomplete="off" name="website" aria-hidden="true">
<button class="btn" type="submit" id="c-send">Send message</button>
<div id="form-status" role="status"></div>
</form></div>
<p style="margin-top:18px">For billing questions, include the email on your account and the payment date. We usually reply within 2 business days.</p>"""


_CONTACT_SCRIPT = """<script>
(function () {
  var f = document.getElementById("contact-form"), st = document.getElementById("form-status"), b = document.getElementById("c-send");
  f.addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var em = f.email.value.trim(), body = f.body.value.trim();
    if (!/^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$/.test(em)) { st.style.color = "#fca5a5"; st.textContent = "Please enter a valid email address."; return; }
    if (body.length < 5) { st.style.color = "#fca5a5"; st.textContent = "Please write a short message."; return; }
    b.disabled = true; st.style.color = "#9a9aa6"; st.textContent = "Sending...";
    try {
      var r = await fetch("/contact", { method: "POST", body: new FormData(f) }); var d = await r.json();
      if (r.ok && d.ok) { f.reset(); st.style.color = "#86efac"; st.textContent = "Thanks, your message was received. We will reply by email."; }
      else { st.style.color = "#fca5a5"; st.textContent = d.error || "Could not send your message. Please try again."; }
    } catch (e) { st.style.color = "#fca5a5"; st.textContent = "Network error. Please try again."; }
    b.disabled = false;
  });
})();
</script>"""


def _render_legal(path: str, title: str, body: str, script: str = "") -> HTMLResponse:
    nav = "".join(f'<a href="{p}"' + (' aria-current="page"' if p == path else "") + f">{n}</a>" for p, n in _LEGAL_NAV)
    nav += f'<a href="mailto:{html.escape(CONTACT_EMAIL)}?subject=Daedalus%20problem%20report">Report a problem</a>'
    return HTMLResponse(_LEGAL_SHELL.format(title=title, path=path, updated=LEGAL_UPDATED, body=body, nav=nav, script=script))


@app.get("/terms", response_class=HTMLResponse)
async def terms_page():
    return _render_legal("/terms", "Terms of Service", _legal_terms())


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_page():
    return _render_legal("/privacy", "Privacy Policy", _legal_privacy())


@app.get("/refund", response_class=HTMLResponse)
async def refund_page():
    return _render_legal("/refund", "Refund Policy", _legal_refund())


@app.get("/contact", response_class=HTMLResponse)
async def contact_page():
    return _render_legal("/contact", "Contact", _legal_contact(), _CONTACT_SCRIPT)


@app.post("/contact")
async def contact_submit(request: Request, email: str = Form(""), body: str = Form(""), name: Optional[str] = Form(None), topic: Optional[str] = Form(None), website: Optional[str] = Form(None), db: Session = Depends(get_db)):
    if website:
        return JSONResponse({"ok": True})
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")).split(",")[0].strip()
    if not burst_allowed(f"contact:{ip}", 3):
        return JSONResponse({"error": "Too many messages in a short time. Please wait a minute."}, status_code=429)
    email, body = (email or "").strip()[:255], (body or "").strip()[:5000]
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(body) < 5:
        return JSONResponse({"error": "Please enter a valid email and a message."}, status_code=400)
    db.add(ContactMessage(name=(name or "").strip()[:120] or None, email=email, topic=(topic or "").strip()[:60] or None, body=body))
    db.commit()
    return JSONResponse({"ok": True})


def _public_status_payload() -> Dict[str, Any]:
    database = "not_configured"
    ok = True
    if engine is not None:
        try:
            _database_ping()
            database = "ok"
        except Exception:
            ok = False
            database = "error"
    return {"status": "ok" if ok else "down", "version": DAEDALUS_VERSION, "build": BUILD_ID, "database": database}


@app.get("/status", response_class=HTMLResponse)
async def public_status_page():
    try:
        info = _public_status_payload()
    except Exception:
        info = {"status": "down", "version": DAEDALUS_VERSION, "build": BUILD_ID, "database": "error"}
    ok = info.get("status") == "ok"
    label = "All systems operational" if ok else "Degraded"
    color = "#34d399" if ok else "#f87171"
    body = (
        f'<p class="lead"><span style="color:{color};font-weight:700">{label}</span></p>'
        '<div class="card"><table><tr><th>Component</th><th>Status</th></tr>'
        f'<tr><td>App</td><td>{"Operational" if ok else "Down"}</td></tr>'
        f'<tr><td>Database</td><td>{html.escape(str(info.get("database") or ""))}</td></tr>'
        f'<tr><td>Version</td><td>{html.escape(str(info.get("version") or ""))}</td></tr>'
        f'<tr><td>Build</td><td>{html.escape(str(info.get("build") or "—"))}</td></tr></table>'
        '<p>Automated monitors use <a href="/health">/health</a>. This page is public and does not need an account.</p></div>'
    )
    return _render_legal("/status", "Status", body)


@app.get("/s/{token}", response_class=HTMLResponse)
async def public_shared_chat(token: str, db: Session = Depends(get_db)):
    tok = (token or "").strip()
    if not tok or len(tok) > 80:
        raise HTTPException(status_code=404, detail="Not found")
    share = db.query(ChatShare).filter(ChatShare.token == tok).first()
    if not share or share.revoked:
        raise HTTPException(status_code=404, detail="Not found")
    conv = db.query(Conversation).filter(Conversation.id == share.conversation_id).first()
    if not conv or conversation_is_temporary(conv):
        raise HTTPException(status_code=404, detail="Not found")
    rows = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.asc()).limit(200).all()
    parts = []
    for m in rows:
        role = "You" if m.role == "user" else "Daedalus"
        body = strip_computer_use_mark(strip_hidden_ctx_for_ui(m.content) if m.role == "user" else (m.content or ""))
        parts.append(f'<div class="card"><h2>{html.escape(role)}</h2><p style="white-space:pre-wrap">{html.escape(body)}</p></div>')
    inner = "".join(parts) or '<p class="lead">This chat is empty.</p>'
    note = '<p class="lead">Read-only shared copy. The owner can revoke this link at any time.</p>'
    return _render_legal("/s/" + tok, conv.title or "Shared chat", note + inner)


@app.post("/dev/inject-render")
async def dev_inject_render(conversation_id: int = Form(...), html_src: str = Form(...), user: User = Depends(get_current_user)):
    if os.getenv("DAEDALUS_RENDER_TEST_INJECT", "") != "1":
        raise HTTPException(status_code=404, detail="Not found")
    RENDER_TEST_INJECT[conversation_id] = html_src[:200000]
    return {"ok": True}


def _database_ping() -> bool:
    if engine is None:
        return True
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True


def _analytics_add(db: Session, kind: str) -> None:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    db.execute(
        text(
            "INSERT INTO analytics_daily (day, kind, hits) VALUES (:day, :kind, 1) "
            "ON CONFLICT (day, kind) DO UPDATE SET hits = analytics_daily.hits + 1"
        ),
        {"day": day, "kind": kind},
    )


def note_signup(db: Session) -> None:
    try:
        _analytics_add(db, "signup")
        db.commit()
    except Exception:
        db.rollback()


def note_upgrade(db: Session) -> None:
    try:
        _analytics_add(db, "upgrade")
        db.commit()
    except Exception:
        db.rollback()


def note_return(db: Session, user: "User") -> None:
    """Count an existing account once per UTC day. Same-day signups are not returns."""
    try:
        created = getattr(user, "created_at", None)
        if isinstance(created, datetime):
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if created.astimezone(timezone.utc).date() >= datetime.now(timezone.utc).date():
                return
        actor = hashlib.sha256((SECRET_KEY + "|return|" + str(user.id)).encode()).hexdigest()[:32]
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        db.execute(text("INSERT INTO analytics_returns (actor, day) VALUES (:actor, :day)"), {"actor": actor, "day": day})
        _analytics_add(db, "return")
        db.commit()
    except Exception:
        db.rollback()


def analytics_snapshot(db: Session) -> Dict[str, Any]:
    rows = db.execute(text("SELECT day, kind, hits FROM analytics_daily ORDER BY day DESC, kind")).mappings().all()
    totals = {"signup": 0, "return": 0, "upgrade": 0}
    days = []
    for row in rows:
        kind = str(row["kind"])
        hits = int(row["hits"] or 0)
        days.append({"day": row["day"], "kind": kind, "count": hits})
        if kind in totals:
            totals[kind] += hits
    return {"totals": totals, "days": days}


_ADMIN_ANALYTICS_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Daedalus counts</title>
<style>
body{margin:0;background:#0a0a0c;color:#ececf1;font-family:Inter,ui-sans-serif,system-ui,sans-serif}
main{max-width:720px;margin:0 auto;padding:40px 20px}
h1{font-size:1.4rem;font-weight:650;letter-spacing:-0.02em}
p{color:#9a9aa6;line-height:1.5}
table{width:100%;border-collapse:collapse;margin-top:18px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid rgba(255,255,255,0.08);font-size:0.92rem}
th{color:#9a9aa6;font-weight:600}
.cards{display:flex;gap:12px;margin-top:18px;flex-wrap:wrap}
.card{background:#111116;border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:14px 16px;min-width:140px}
.card b{display:block;font-size:1.4rem;margin-top:4px}
</style></head><body>
<nav style="display:flex;flex-wrap:wrap;gap:8px;padding:14px 20px;border-bottom:1px solid rgba(255,255,255,0.08);background:#111116">
<a href="/admin/users" style="color:#c7c7ff;text-decoration:none;font-size:0.84rem;border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:6px 12px">Users</a>
<a href="/admin/payments" style="color:#c7c7ff;text-decoration:none;font-size:0.84rem;border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:6px 12px">Payments</a>
<a href="/admin/errors" style="color:#c7c7ff;text-decoration:none;font-size:0.84rem;border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:6px 12px">Errors & health</a>
<a href="/admin/usage" style="color:#c7c7ff;text-decoration:none;font-size:0.84rem;border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:6px 12px">Usage & cost</a>
<a href="/admin/announcements" style="color:#c7c7ff;text-decoration:none;font-size:0.84rem;border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:6px 12px">Announcements</a>
<a href="/admin/abuse" style="color:#c7c7ff;text-decoration:none;font-size:0.84rem;border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:6px 12px">Abuse watch</a>
</nav>
<main>
<h1>Daedalus counts</h1>
<p id="msg">Loading…</p>
<div class="cards" id="cards"></div>
<table id="table" hidden><thead><tr><th>Day (UTC)</th><th>Event</th><th>Count</th></tr></thead><tbody></tbody></table>
</main><script>
(function () {
  var msg = document.getElementById("msg"), cards = document.getElementById("cards"), table = document.getElementById("table");
  var token = "";
  try { token = localStorage.getItem("nebula_token") || ""; } catch (e) {}
  if (!token) { msg.textContent = "Sign in as the operator in this browser, then open this page again."; return; }
  fetch("/admin/analytics/data", { headers: { Authorization: "Bearer " + token, Accept: "application/json" } })
    .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
    .then(function (res) {
      if (!res.ok) { msg.textContent = "This page is for the operator account."; return; }
      var t = res.d.totals || {};
      msg.textContent = "First-party totals only. No message text is stored here.";
      [["Signups", t.signup || 0], ["Returning days", t.return || 0], ["Upgrades", t.upgrade || 0]].forEach(function (pair) {
        var c = document.createElement("div"); c.className = "card";
        c.innerHTML = "<span>" + pair[0] + "</span><b>" + pair[1] + "</b>";
        cards.appendChild(c);
      });
      var body = table.querySelector("tbody");
      (res.d.days || []).forEach(function (row) {
        var tr = document.createElement("tr");
        [row.day, row.kind, row.count].forEach(function (val) {
          var td = document.createElement("td"); td.textContent = val; tr.appendChild(td);
        });
        body.appendChild(tr);
      });
      table.hidden = false;
    })
    .catch(function () { msg.textContent = "Could not load the counts."; });
})();
</script></body></html>"""


@app.api_route("/health", methods=["GET", "HEAD"])
async def health():
    """Public liveness check for an external uptime monitor. 200 when the process and database answer."""
    database = "not_configured"
    ok = True
    if engine is not None:
        try:
            await asyncio.to_thread(_database_ping)
            database = "ok"
        except Exception:
            ok = False
            database = "error"
            log_user_facing_error("/health", "database")
    body = {"status": "ok" if ok else "down", "version": DAEDALUS_VERSION, "build": BUILD_ID, "database": database}
    if not ok:
        return JSONResponse(body, status_code=503)
    return body


@app.get("/admin/analytics", response_class=HTMLResponse)
async def admin_analytics_page():
    return HTMLResponse(_ADMIN_ANALYTICS_PAGE, headers={"Cache-Control": "no-store"})


@app.get("/admin/analytics/data")
async def admin_analytics_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not is_owner(user):
        raise HTTPException(status_code=404, detail="Not found")
    try:
        return JSONResponse(analytics_snapshot(db))
    except Exception:
        db.rollback()
        return JSONResponse({"totals": {"signup": 0, "return": 0, "upgrade": 0}, "days": []})


_ADMIN_NAV = (
    ("/admin/users", "Users"),
    ("/admin/payments", "Payments"),
    ("/admin/errors", "Errors & health"),
    ("/admin/usage", "Usage & cost"),
    ("/admin/announcements", "Announcements"),
    ("/admin/abuse", "Abuse watch"),
    ("/admin/feedback", "Feedback"),
    ("/admin/improve", "Self-improve"),
)
_ADMIN_PLANS = ("free", "plus", "premium", "dev", "pilot", "commander")
_ADMIN_PLAN_PRICE = {"plus": 4, "premium": 8, "dev": 15, "pilot": 29, "commander": 99}


def _require_owner(user: User) -> None:
    if not is_owner(user):
        raise HTTPException(status_code=404, detail="Not found")


def _admin_user_row(user: User) -> Dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "plan": subscription_plan(user),
        "email_verified": bool(user.email_verified),
        "banned": bool(getattr(user, "banned", False)),
        "payment_code": user.payment_code,
        "pending_plan": user.pending_plan,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "owner": is_owner(user),
    }


def admin_grant_plan(db: Session, user: User, target_plan: str) -> None:
    now_utc = datetime.now(timezone.utc)
    user.plan = target_plan
    # Owners keep the chosen testing plan until they change it again. Everyone else gets a billed window.
    if is_owner(user) or target_plan == "free":
        user.plan_expires_at = None
    else:
        user.plan_expires_at = now_utc + timedelta(days=SUBSCRIPTION_DAYS)
    user.payment_code = None
    user.pending_plan = None
    db.commit()


def _admin_shell(title: str, markup: str, script: str) -> HTMLResponse:
    nav = "".join(f'<a href="{href}">{html.escape(label)}</a>' for href, label in _ADMIN_NAV)
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
body{{margin:0;background:#0a0a0c;color:#ececf1;font-family:Inter,ui-sans-serif,system-ui,sans-serif}}
nav{{display:flex;flex-wrap:wrap;gap:8px;padding:14px 20px;border-bottom:1px solid rgba(255,255,255,0.08);background:#111116}}
nav a{{color:#c7c7ff;text-decoration:none;font-size:0.84rem;border:1px solid rgba(255,255,255,0.08);border-radius:999px;padding:6px 12px}}
main{{max-width:980px;margin:0 auto;padding:28px 20px 48px}}
h1{{font-size:1.35rem;font-weight:650}} p,label{{color:#9a9aa6;line-height:1.5}}
table{{width:100%;border-collapse:collapse;margin-top:16px}} th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid rgba(255,255,255,0.08);font-size:0.88rem;vertical-align:top}}
.cards{{display:flex;gap:12px;margin-top:16px;flex-wrap:wrap}} .card{{background:#111116;border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:14px 16px;min-width:140px}}
.card b{{display:block;font-size:1.3rem;margin-top:4px}}
input,select,textarea{{background:#0c0c10;color:#ececf1;border:1px solid rgba(255,255,255,0.12);border-radius:10px;padding:9px 11px;font:inherit}}
button{{background:#fff;color:#0a0a0c;border:none;border-radius:999px;padding:7px 12px;font-weight:650;cursor:pointer;margin:2px}}
.search{{display:flex;gap:8px;margin:14px 0;flex-wrap:wrap}}
pre{{white-space:pre-wrap;font-size:0.8rem;background:#111116;padding:12px;border-radius:10px}}
</style></head><body>
<nav>{nav}<a href="/admin/analytics">Counts</a></nav>
<main><h1>{html.escape(title)}</h1><p id="msg">Loading…</p>{markup}</main>
<script>
(function(){{
  var msg = document.getElementById("msg");
  var token = "";
  try {{ token = localStorage.getItem("nebula_token") || ""; }} catch (e) {{}}
  if (!token) {{ msg.textContent = "Sign in as the operator in this browser, then open this page again."; return; }}
  function hdr() {{ return {{ Authorization: "Bearer " + token, Accept: "application/json" }}; }}
  function fail() {{ msg.textContent = "This page is for the operator account."; }}
  function esc(v) {{ return String(v == null ? "" : v).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;"); }}
  {script}
}})();
</script></body></html>"""
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


@app.get("/admin/users", response_class=HTMLResponse)
async def admin_users_page():
    markup = '<div class="search"><input id="q" placeholder="Search email or name"><button type="button" id="go">Search</button></div><table hidden id="table"><thead><tr><th>User</th><th>Plan</th><th>Status</th><th>Actions</th></tr></thead><tbody></tbody></table>'
    script = r"""
  function load(q) {
    fetch("/admin/users/data?q=" + encodeURIComponent(q || ""), { headers: hdr() })
      .then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
      .then(function (res) {
        if (!res.ok) return fail();
        msg.textContent = (res.d.users || []).length + " accounts";
        var body = document.querySelector("#table tbody"); body.innerHTML = "";
        (res.d.users || []).forEach(function (u) {
          var tr = document.createElement("tr");
          tr.innerHTML = "<td>" + esc(u.email) + "<br><span style='color:#9a9aa6'>" + esc(u.display_name || "") + " · #" + esc(u.id) + "</span></td><td class='plan'></td><td>" + (u.banned ? "banned" : (u.email_verified ? "verified" : "unverified")) + "</td><td class='acts'></td>";
          var sel = document.createElement("select");
          ["free","plus","premium","dev","pilot","commander"].forEach(function (p) { var o = document.createElement("option"); o.value = p; o.textContent = p; if (p === u.plan) o.selected = true; sel.appendChild(o); });
          tr.querySelector(".plan").appendChild(sel);
          function act(label, path, extra) {
            var b = document.createElement("button"); b.type = "button"; b.textContent = label;
            b.onclick = function () {
              var fd = new FormData(); if (extra) extra(fd);
              fetch(path, { method: "POST", headers: hdr(), body: fd }).then(function () { load(document.getElementById("q").value); });
            };
            tr.querySelector(".acts").appendChild(b);
          }
          act("Save plan", "/admin/users/" + u.id + "/plan", function (fd) { fd.append("plan", sel.value); });
          if (!u.email_verified) act("Verify", "/admin/users/" + u.id + "/verify");
          if (!u.owner) act(u.banned ? "Unban" : "Ban", "/admin/users/" + u.id + "/ban", function (fd) { fd.append("banned", u.banned ? "0" : "1"); });
          body.appendChild(tr);
        });
        document.getElementById("table").hidden = false;
      }).catch(fail);
  }
  document.getElementById("go").onclick = function () { load(document.getElementById("q").value); };
  document.getElementById("q").addEventListener("keydown", function (e) { if (e.key === "Enter") load(this.value); });
  load("");
"""
    return _admin_shell("Users", markup, script)


@app.get("/admin/users/data")
async def admin_users_data(q: str = "", user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    qn = (q or "").strip()[:120]
    query = db.query(User)
    if qn:
        like = "%" + qn.replace("%", "") + "%"
        query = query.filter((User.email.ilike(like)) | (User.display_name.ilike(like)))
    rows = query.order_by(User.id.desc()).limit(50).all()
    return JSONResponse({"users": [_admin_user_row(row) for row in rows]})


@app.post("/admin/users/{user_id}/plan")
async def admin_users_plan(user_id: int, plan: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    target = (plan or "").strip().lower()
    if target not in _ADMIN_PLANS:
        return JSONResponse({"error": "Invalid plan"}, status_code=400)
    row = db.query(User).filter(User.id == user_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    admin_grant_plan(db, row, target)
    return JSONResponse(_admin_user_row(row))


@app.post("/admin/users/{user_id}/verify")
async def admin_users_verify(user_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    row = db.query(User).filter(User.id == user_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    row.email_verified = True
    row.verify_token = None
    db.commit()
    return JSONResponse(_admin_user_row(row))


@app.post("/admin/users/{user_id}/ban")
async def admin_users_ban(user_id: int, banned: str = Form("1"), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    row = db.query(User).filter(User.id == user_id).first()
    if not row or is_owner(row):
        raise HTTPException(status_code=404, detail="Not found")
    row.banned = str(banned).strip().lower() not in ("0", "false", "no")
    if row.banned:
        row.session_epoch = user_session_epoch(row) + 1
    db.commit()
    return JSONResponse(_admin_user_row(row))


@app.get("/admin/payments", response_class=HTMLResponse)
async def admin_payments_page():
    markup = '<div class="cards" id="cards"></div><table hidden id="table"><thead><tr><th>Email</th><th>Code</th><th>Plan</th><th></th></tr></thead><tbody></tbody></table>'
    script = r"""
  fetch("/admin/payments/data", { headers: hdr() }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
    .then(function (res) {
      if (!res.ok) return fail();
      msg.textContent = "Pending Cash App codes and booked plan revenue.";
      [["Pending codes", res.d.pending_count || 0], ["Booked $/mo", res.d.booked_usd || 0], ["Upgrade events", res.d.upgrade_events || 0]].forEach(function (pair) {
        var c = document.createElement("div"); c.className = "card"; c.innerHTML = "<span>" + pair[0] + "</span><b>" + pair[1] + "</b>"; document.getElementById("cards").appendChild(c);
      });
      var body = document.querySelector("#table tbody");
      (res.d.pending || []).forEach(function (u) {
        var tr = document.createElement("tr");
        tr.innerHTML = "<td>" + esc(u.email) + "</td><td>" + esc(u.payment_code || "") + "</td><td>" + esc(u.pending_plan || "") + "</td><td></td>";
        var b = document.createElement("button"); b.textContent = "Approve";
        b.onclick = function () { fetch("/admin/payments/" + u.id + "/approve", { method: "POST", headers: hdr() }).then(function () { location.reload(); }); };
        tr.lastChild.appendChild(b); body.appendChild(tr);
      });
      document.getElementById("table").hidden = false;
    }).catch(fail);
"""
    return _admin_shell("Payments", markup, script)


@app.get("/admin/payments/data")
async def admin_payments_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    pending = db.query(User).filter(User.payment_code.isnot(None)).order_by(User.id.desc()).limit(100).all()
    booked = 0
    for row in db.query(User).all():
        if getattr(row, "banned", False):
            continue
        booked += _ADMIN_PLAN_PRICE.get(subscription_plan(row), 0)
    snap = analytics_snapshot(db)
    return JSONResponse({
        "pending": [_admin_user_row(row) for row in pending],
        "pending_count": len(pending),
        "booked_usd": booked,
        "upgrade_events": (snap.get("totals") or {}).get("upgrade") or 0,
    })


@app.post("/admin/payments/{user_id}/approve")
async def admin_payments_approve(user_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    row = db.query(User).filter(User.id == user_id).first()
    if not row or not row.pending_plan:
        raise HTTPException(status_code=404, detail="Not found")
    target = (row.pending_plan or "").lower()
    if target not in _ADMIN_PLANS or target == "free":
        return JSONResponse({"error": "Invalid pending plan"}, status_code=400)
    admin_grant_plan(db, row, target)
    note_upgrade(db)
    return JSONResponse(_admin_user_row(row))


@app.get("/admin/errors", response_class=HTMLResponse)
async def admin_errors_page():
    markup = '<div class="cards" id="cards"></div><table hidden id="table"><thead><tr><th>Time</th><th>Route</th><th>Error</th><th>Model</th></tr></thead><tbody></tbody></table>'
    script = r"""
  fetch("/admin/errors/data", { headers: hdr() }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
    .then(function (res) {
      if (!res.ok) return fail();
      var h = res.d.health || {};
      msg.textContent = "Health is " + (h.status || "unknown") + ".";
      [["Status", h.status || ""], ["Database", h.database || ""], ["Version", h.version || ""], ["Daily self-check", h.self_check || "pending"]].forEach(function (pair) {
        var c = document.createElement("div"); c.className = "card"; c.innerHTML = "<span>" + pair[0] + "</span><b>" + pair[1] + "</b>"; document.getElementById("cards").appendChild(c);
      });
      var body = document.querySelector("#table tbody");
      (res.d.errors || []).forEach(function (row) {
        var tr = document.createElement("tr");
        [row.ts, row.route, row.error, row.model || ""].forEach(function (val) { var td = document.createElement("td"); td.textContent = val; tr.appendChild(td); });
        body.appendChild(tr);
      });
      document.getElementById("table").hidden = false;
    }).catch(fail);
"""
    return _admin_shell("Errors & health", markup, script)


@app.get("/admin/errors/data")
async def admin_errors_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    health_body = {"status": "ok", "version": DAEDALUS_VERSION, "build": BUILD_ID, "database": "ok"}
    if engine is not None:
        try:
            _database_ping()
        except Exception:
            health_body = {"status": "down", "version": DAEDALUS_VERSION, "build": BUILD_ID, "database": "error"}
    errors = list(_ERROR_RING)[::-1]
    if not errors:
        try:
            rows = db.execute(text("SELECT ts, route, error, model FROM error_events ORDER BY id DESC LIMIT 100")).mappings().all()
            errors = [{"ts": r["ts"], "route": r["route"], "error": r["error"], "model": r["model"]} for r in rows]
        except Exception:
            db.rollback()
    suite = run4.latest_health(db)
    if suite:
        health_body["self_check"] = "pass" if suite.get("ok") else "fail"
        health_body["self_check_passed"] = suite.get("passed")
        health_body["self_check_failed"] = suite.get("failed")
        health_body["self_check_at"] = suite.get("finished_at")
    else:
        health_body["self_check"] = "pending"
    return JSONResponse({"health": health_body, "errors": errors[:100], "self_check": suite})


@app.get("/admin/usage", response_class=HTMLResponse)
async def admin_usage_page():
    markup = '<div class="cards" id="cards"></div><table hidden id="table"><thead><tr><th>Plan</th><th>Accounts</th></tr></thead><tbody></tbody></table>'
    script = r"""
  fetch("/admin/usage/data", { headers: hdr() }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
    .then(function (res) {
      if (!res.ok) return fail();
      msg.textContent = "Message units and plan mix. Cost is a usage proxy, not a provider invoice.";
      [["Accounts", res.d.accounts || 0], ["Usage units", res.d.usage_units || 0], ["Est. cost", "$" + (res.d.est_cost_usd || 0)]].forEach(function (pair) {
        var c = document.createElement("div"); c.className = "card"; c.innerHTML = "<span>" + pair[0] + "</span><b>" + pair[1] + "</b>"; document.getElementById("cards").appendChild(c);
      });
      var body = document.querySelector("#table tbody");
      Object.keys(res.d.by_plan || {}).forEach(function (plan) {
        var tr = document.createElement("tr"); tr.innerHTML = "<td>" + esc(plan) + "</td><td>" + esc(res.d.by_plan[plan]) + "</td>"; body.appendChild(tr);
      });
      document.getElementById("table").hidden = false;
    }).catch(fail);
"""
    return _admin_shell("Usage & cost", markup, script)


@app.get("/admin/usage/data")
async def admin_usage_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    by_plan: Dict[str, int] = {}
    accounts = 0
    for plan, n in db.execute(text("SELECT COALESCE(plan,'free'), COUNT(*) FROM users GROUP BY plan")).fetchall():
        by_plan[str(plan or "free")] = int(n)
        accounts += int(n)
    units = db.execute(text("SELECT COALESCE(SUM(units),0) FROM usage_counters")).scalar() or 0
    per_unit = float(os.getenv("USAGE_UNIT_USD", "0.002") or 0)
    return JSONResponse({"accounts": accounts, "by_plan": by_plan, "usage_units": int(units), "est_cost_usd": round(int(units) * per_unit, 2)})


@app.get("/admin/announcements", response_class=HTMLResponse)
async def admin_announcements_page():
    markup = '<p>This banner shows at the top of the site for every visitor while it is enabled.</p><div class="search"><textarea id="message" rows="4" style="width:100%" placeholder="Site-wide banner"></textarea></div><label><input type="checkbox" id="enabled"> Show banner</label> <button type="button" id="save">Save</button>'
    script = r"""
  fetch("/admin/announcements/data", { headers: hdr() }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
    .then(function (res) {
      if (!res.ok) return fail();
      msg.textContent = "Saved banner is live when the box is checked.";
      document.getElementById("message").value = res.d.message || "";
      document.getElementById("enabled").checked = !!res.d.enabled;
    }).catch(fail);
  document.getElementById("save").onclick = function () {
    var fd = new FormData(); fd.append("message", document.getElementById("message").value); fd.append("enabled", document.getElementById("enabled").checked ? "1" : "0");
    fetch("/admin/announcements", { method: "POST", headers: hdr(), body: fd }).then(function (r) { return r.json(); }).then(function () { msg.textContent = "Saved."; });
  };
"""
    return _admin_shell("Announcements", markup, script)


@app.get("/admin/announcements/data")
async def admin_announcements_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    row = db.query(SiteBanner).filter(SiteBanner.id == 1).first()
    return JSONResponse({"message": (row.message if row else "") or "", "enabled": bool(row.enabled) if row else False})


@app.post("/admin/announcements")
async def admin_announcements_save(message: str = Form(""), enabled: str = Form("0"), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    row = db.query(SiteBanner).filter(SiteBanner.id == 1).first()
    if row is None:
        row = SiteBanner(id=1, message="", enabled=False)
        db.add(row)
    row.message = (message or "").strip()[:500]
    row.enabled = str(enabled).strip().lower() in ("1", "true", "on", "yes")
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return JSONResponse({"message": row.message, "enabled": bool(row.enabled)})


@app.get("/admin/abuse", response_class=HTMLResponse)
async def admin_abuse_page():
    markup = '<div class="cards" id="cards"></div><h2 style="margin-top:22px;font-size:1.05rem">Banned</h2><table id="banned"><thead><tr><th>Email</th><th>Plan</th></tr></thead><tbody></tbody></table><h2 style="margin-top:22px;font-size:1.05rem">Hot rate buckets</h2><table id="buckets"><thead><tr><th>Bucket</th><th>Hits</th></tr></thead><tbody></tbody></table>'
    script = r"""
  fetch("/admin/abuse/data", { headers: hdr() }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
    .then(function (res) {
      if (!res.ok) return fail();
      msg.textContent = "Signup pressure, bans, and unverified accounts.";
      [["Banned", res.d.banned_count || 0], ["Unverified", res.d.unverified_count || 0], ["Recent signups (24h)", res.d.recent_signups || 0]].forEach(function (pair) {
        var c = document.createElement("div"); c.className = "card"; c.innerHTML = "<span>" + pair[0] + "</span><b>" + pair[1] + "</b>"; document.getElementById("cards").appendChild(c);
      });
      var bannedBody = document.querySelector("#banned tbody");
      (res.d.banned || []).forEach(function (u) { var tr = document.createElement("tr"); tr.innerHTML = "<td>" + esc(u.email) + "</td><td>" + esc(u.plan) + "</td>"; bannedBody.appendChild(tr); });
      var buck = document.querySelector("#buckets tbody");
      (res.d.buckets || []).forEach(function (row) { var tr = document.createElement("tr"); tr.innerHTML = "<td>" + esc(row.bucket) + "</td><td>" + esc(row.hits) + "</td>"; buck.appendChild(tr); });
    }).catch(fail);
"""
    return _admin_shell("Abuse watch", markup, script)


@app.get("/admin/abuse/data")
async def admin_abuse_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    banned_rows = db.query(User).filter(User.banned.is_(True)).order_by(User.id.desc()).limit(50).all()
    unverified = db.query(User).filter(User.email_verified.is_(False)).count()
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
    recent = db.query(User).filter(User.created_at >= cutoff).count()
    buckets = []
    try:
        rows = db.execute(text("SELECT bucket, hits FROM signup_rate_buckets ORDER BY hits DESC LIMIT 30")).mappings().all()
        buckets = [{"bucket": r["bucket"], "hits": int(r["hits"] or 0)} for r in rows]
    except Exception:
        db.rollback()
    return JSONResponse({
        "banned": [_admin_user_row(row) for row in banned_rows],
        "banned_count": len(banned_rows),
        "unverified_count": unverified,
        "recent_signups": recent,
        "buckets": buckets,
    })


@app.get("/admin/feedback", response_class=HTMLResponse)
async def admin_feedback_page():
    markup = '<table hidden id="table"><thead><tr><th>When</th><th>User</th><th>Vote</th><th>Reply</th></tr></thead><tbody></tbody></table>'
    script = r"""
  fetch("/admin/feedback/data", { headers: hdr() }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
    .then(function (res) {
      if (!res.ok) return fail();
      msg.textContent = (res.d.feedback || []).length + " votes";
      var body = document.querySelector("#table tbody");
      (res.d.feedback || []).forEach(function (row) {
        var tr = document.createElement("tr");
        [row.created_at || "", row.email || "", row.rating || "", row.snippet || ""].forEach(function (val) {
          var td = document.createElement("td"); td.textContent = val; tr.appendChild(td);
        });
        body.appendChild(tr);
      });
      document.getElementById("table").hidden = false;
    }).catch(fail);
"""
    return _admin_shell("Feedback", markup, script)


@app.get("/admin/feedback/data")
async def admin_feedback_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    rows = db.query(MessageFeedback).order_by(MessageFeedback.id.desc()).limit(100).all()
    out = []
    for row in rows:
        owner = db.query(User).filter(User.id == row.user_id).first()
        msg = db.query(Message).filter(Message.id == row.message_id).first()
        snippet = strip_computer_use_mark((msg.content or "") if msg else "")[:180]
        out.append({
            "id": row.id,
            "rating": row.rating,
            "email": owner.email if owner else "",
            "message_id": row.message_id,
            "snippet": snippet,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        })
    return JSONResponse({"feedback": out})


@app.get("/admin/improve", response_class=HTMLResponse)
async def admin_improve_page():
    markup = '<p>Suggested fixes from thumbs-down replies and recent errors. Confirming launches a Cursor cloud agent on the Daedalus repo. It opens a pull request and never merges.</p><table hidden id="table"><thead><tr><th>Kind</th><th>When</th><th>Note</th><th></th></tr></thead><tbody></tbody></table>'
    script = r"""
  fetch("/admin/improve/data", { headers: hdr() }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
    .then(function (res) {
      if (!res.ok) return fail();
      msg.textContent = (res.d.suggestions || []).length + " suggested fixes · repo " + (res.d.repo || "");
      var body = document.querySelector("#table tbody");
      (res.d.suggestions || []).forEach(function (row) {
        var tr = document.createElement("tr");
        ["kind","created_at","snippet"].forEach(function (k) { var td = document.createElement("td"); td.textContent = row[k] || ""; tr.appendChild(td); });
        var td = document.createElement("td");
        var b = document.createElement("button"); b.type = "button"; b.textContent = "Launch Cursor run";
        b.onclick = function () {
          if (!confirm("Launch a Cursor cloud agent on the Daedalus repo? It will open a pull request and will not merge.")) return;
          var fd = new FormData(); fd.append("prompt", row.prompt || "");
          fetch("/admin/improve/launch", { method: "POST", headers: hdr(), body: fd }).then(function (r) { return r.json(); }).then(function (d) {
            msg.textContent = d.error || ("Launched " + (d.remote_id || "") + (d.pr_url ? " · " + d.pr_url : ""));
          });
        };
        td.appendChild(b); tr.appendChild(td); body.appendChild(tr);
      });
      document.getElementById("table").hidden = false;
    }).catch(fail);
"""
    return _admin_shell("Self-improve", markup, script)


@app.get("/admin/improve/data")
async def admin_improve_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    return JSONResponse({"suggestions": run4.suggested_fixes(db), "repo": run4.DAEDALUS_GITHUB_REPO})


@app.post("/admin/improve/launch")
async def admin_improve_launch(prompt: str = Form(""), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    try:
        return JSONResponse(await run4.owner_self_improve_launch(db, user, prompt))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": friendly_client_error(str(e), "The Cursor run could not be started.")}, status_code=502)


@app.get("/admin/health-suite/data")
async def admin_health_suite_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    return JSONResponse(run4.latest_health(db) or {"ok": None, "summary": "No run yet."})


@app.post("/admin/health-suite/run")
async def admin_health_suite_run(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _require_owner(user)
    return JSONResponse(run4.run_health_suite(db))


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {
        "request": request, "model_name": MODEL_NAME, "build_id": BUILD_ID, "daedalus_version": DAEDALUS_VERSION,
        "site_banner": current_site_banner_message(),
        "stripe_enabled": stripe_enabled(), "free_daily_limit": FREE_DAILY_LIMIT, "plus_weekly_limit": PLUS_WEEKLY_LIMIT,
        "plus_heavy_cost": PLUS_HEAVY_COST,
        "pilot_price": AGENT_PLAN_CONFIG["pilot"]["price_usd_month"],
        "commander_price": AGENT_PLAN_CONFIG["commander"]["price_usd_month"],
        "pilot_model": AGENT_PLAN_CONFIG["pilot"]["model"],
        "commander_model": AGENT_PLAN_CONFIG["commander"]["model"],
        "pilot_prompt_cap": f"{AGENT_PLAN_CONFIG['pilot']['daily_prompt_tokens']:,}",
        "pilot_completion_cap": f"{AGENT_PLAN_CONFIG['pilot']['daily_completion_tokens']:,}",
        "commander_prompt_cap": f"{AGENT_PLAN_CONFIG['commander']['daily_prompt_tokens']:,}",
        "commander_completion_cap": f"{AGENT_PLAN_CONFIG['commander']['daily_completion_tokens']:,}",
        "turnstile_site_key": signup_guard.site_key_for_page(),
        "contact_email": CONTACT_EMAIL,
        "referral_plus_days": REFERRAL_PLUS_DAYS,
        "premium_intro_price": run4.PREMIUM_INTRO_PRICE,
        "dev_price": run4.DEV_PRICE,
        "dev_intro_price": run4.DEV_INTRO_PRICE,
    })


_LAST_SIGNUP_PURGE = 0.0


def purge_stale_unverified_users(db: Session) -> int:
    """Delete abandoned unverified accounts. Paid, billing, owner, and anyone
    who already has a chat message are left alone."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=signup_guard.ttl_hours())
    rows = (
        db.query(User)
        .filter(User.email_verified.is_(False), User.created_at.isnot(None), User.created_at < cutoff)
        .limit(200)
        .all()
    )
    removed = 0
    for user in rows:
        if (user.email or "").strip().lower() in OWNER_EMAILS:
            continue
        if (user.plan or "free").lower() != "free":
            continue
        if user.plan_expires_at or user.stripe_customer_id or user.stripe_subscription_id or user.payment_code or user.pending_plan:
            continue
        has_message = (
            db.query(Message.id)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .filter(Conversation.user_id == user.id)
            .first()
        )
        if has_message:
            continue
        db.query(UsageCounter).filter(UsageCounter.user_id == user.id).delete(synchronize_session=False)
        db.query(McpConnection).filter(McpConnection.user_id == user.id).delete(synchronize_session=False)
        db.delete(user)
        removed += 1
    if removed:
        db.commit()
    return removed


def maybe_purge_signups(db: Session) -> None:
    global _LAST_SIGNUP_PURGE
    now = time.monotonic()
    if now - _LAST_SIGNUP_PURGE < 60.0:
        return
    _LAST_SIGNUP_PURGE = now
    try:
        signup_guard.purge_expired_rows(db)
        purge_stale_unverified_users(db)
    except Exception:
        db.rollback()


def _verify_html(ok: bool, message: str) -> HTMLResponse:
    color = "#86efac" if ok else "#fca5a5"
    title = "Email verified" if ok else "Link not valid"
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#050507;color:#f4f4f6;font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
.card{{max-width:440px;padding:36px 28px;text-align:center}}h1{{font-size:1.4rem;margin:0 0 12px;color:{color}}}p{{color:#c9c9d3;line-height:1.5}}a{{color:#fff}}</style></head>
<body><div class="card"><h1>{title}</h1><p>{html.escape(message)}</p><p><a href="/">Back to Daedalus</a></p></div></body></html>"""
    return HTMLResponse(page, status_code=200 if ok else 400)


def _signup_limited(message: str) -> JSONResponse:
    return JSONResponse({"error": message, "rate_limited": True}, status_code=429)


@app.post("/register")
async def register(request: Request, email: str = Form(...), password: str = Form(...), display_name: str = Form(...), birthday: Optional[str] = Form(None), agreed: Optional[str] = Form(None), website: Optional[str] = Form(None), device_id: Optional[str] = Form(None), cf_turnstile_response: Optional[str] = Form(None), referral_code: Optional[str] = Form(None), db: Session = Depends(get_db)):
    try:
        email_n = signup_guard.normalize_email(email)
        name = (display_name or "").strip()
        if (website or "").strip():
            return JSONResponse({"error": "Invalid registration details"}, status_code=400)
        if not email_n or len(password) < 6 or not name or len(name) > 100:
            return JSONResponse({"error": "Invalid registration details"}, status_code=400)
        if "<" in name or ">" in name:
            return JSONResponse({"error": "Display names can't contain < or >."}, status_code=400)
        bday = parse_birthday(birthday)
        if birthday and str(birthday).strip() and bday is None:
            return JSONResponse({"error": "Invalid birthday date format"}, status_code=400)
        if str(agreed or "").strip().lower() not in ("1", "on", "yes", "true"):
            return JSONResponse({"error": "Confirm you are 13 or older and agree to the Terms of Service and Privacy Policy."}, status_code=400)
        ip = signup_guard.client_ip(request.headers, request.client.host if request.client else "")
        ip_hash = signup_guard.ip_key(ip, SECRET_KEY)
        if signup_guard.admission_cached(ip_hash):
            return _signup_limited(signup_guard.RATE_LIMIT_MESSAGE)
        decision = signup_guard.consume_signup(db, ip_hash)
        db.commit()
        if decision.blocked:
            signup_guard.remember_admission_block(ip_hash, decision.scope)
            print(f"[signup] rate limited ({decision.scope})", flush=True)
            return _signup_limited(decision.message)
        device_hash = signup_guard.device_key(device_id or "", SECRET_KEY)
        if signup_guard.account_cap_reached(db, ip_hash, device_hash):
            print("[signup] account cap", flush=True)
            return _signup_limited(signup_guard.RATE_LIMIT_MESSAGE)
        reason = signup_guard.signup_block_reason(email_n, name)
        if reason:
            print(f"[signup] blocked {reason}", flush=True)
            return JSONResponse({"error": signup_guard.message_for(reason)}, status_code=400)
        turnstile = await signup_guard.verify_turnstile(cf_turnstile_response or "", ip)
        if not signup_guard.turnstile_allows(turnstile):
            print("[signup] blocked turnstile", flush=True)
            return JSONResponse({"error": signup_guard.TURNSTILE_MESSAGE}, status_code=400)
        if db.query(User).filter(User.email == email_n).first():
            return JSONResponse({"error": "Email already registered"}, status_code=400)
        auto_v = not (RESEND_API_KEY and APP_URL)
        tok = None if auto_v else secrets.token_urlsafe(32)
        user = User(email=email_n, password_hash=hash_password(password), display_name=name[:100], birthday=bday, plan="free", email_verified=auto_v, verify_token=tok, signup_ip_hash=ip_hash or None, signup_device_hash=device_hash or None)
        db.add(user)
        db.commit()
        db.refresh(user)
        maybe_grant_owner_default_plan(db, user)
        db.refresh(user)
        note_signup(db)
        conv = Conversation(user_id=user.id, title="New chat", chat_memory=None)
        db.add(conv)
        db.commit()
        db.refresh(conv)
        allocate_referral_code(db, user)
        apply_referral(db, user, referral_code)
        db.refresh(user)
        email_sent = await send_verify_email(email_n, tok) if not auto_v and tok else False
        return JSONResponse({"token": create_access_token(user.id, user_session_epoch(user)), **user_public(user), "conversation_id": conv.id, "needs_verification": not user.email_verified, "email_sent": email_sent})
    except Exception as e:
        db.rollback()
        if "unique" in str(e).lower() or "duplicate" in str(e).lower():
            return JSONResponse({"error": "Email already registered"}, status_code=400)
        print(f"Registration error: {type(e).__name__}", flush=True)
        return JSONResponse({"error": "Could not create the account. Please try again."}, status_code=500)


@app.post("/login")
async def login(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    try:
        ip = signup_guard.client_ip(request.headers, request.client.host if request.client else "")
        ip_hash = signup_guard.ip_key(ip, SECRET_KEY)
        login_key = "login:" + ip_hash
        if signup_guard.admission_cached(login_key):
            return _signup_limited(signup_guard.LOGIN_LIMIT_MESSAGE)
        decision = signup_guard.consume_login(db, ip_hash)
        db.commit()
        if decision.blocked:
            signup_guard.remember_admission_block(login_key, decision.scope)
            print(f"[login] rate limited ({decision.scope})", flush=True)
            return _signup_limited(decision.message)
        user = db.query(User).filter(User.email == email.strip().lower()).first()
        if not user or not verify_password(password, user.password_hash):
            return JSONResponse({"error": "Wrong email or password"}, status_code=401)
        if getattr(user, "banned", False):
            return JSONResponse({"error": "This account is closed."}, status_code=403)
        check_and_enforce_plan_expiration(db, user)
        note_return(db, user)
        conv = db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).first()
        if not conv:
            conv = Conversation(user_id=user.id, title="New chat", chat_memory=None)
            db.add(conv); db.commit(); db.refresh(conv)
        return JSONResponse({"token": create_access_token(user.id, user_session_epoch(user)), **user_public(user), "conversation_id": conv.id, "needs_verification": not user.email_verified})
    except Exception as e:
        print(f"Login error: {type(e).__name__}", flush=True)
        return JSONResponse({"error": "Could not sign in. Please try again."}, status_code=500)


@app.get("/verify-email")
async def verify_email(token: str = "", done: str = "", db: Session = Depends(get_db)):
    token = (token or "").strip()
    if (done or "").strip() == "1" and not token:
        return _verify_html(True, "Your email is verified. You can sign in.")
    if not token or len(token) > 200:
        return _verify_html(False, "That link is invalid or has expired.")
    user = db.query(User).filter(User.verify_token == token).first()
    if user:
        user.email_verified = True
        user.verify_token = None
        db.commit()
        maybe_grant_owner_default_plan(db, user)
        return RedirectResponse("/verify-email?done=1", status_code=303)
    pending = signup_guard.get_pending_by_token(db, token)
    if not pending or not signup_guard.pending_is_fresh(pending):
        if pending:
            signup_guard.delete_pending_token(db, token)
            db.commit()
        return _verify_html(False, "That link is invalid or has expired.")
    email_n = str(pending["email"] or "")
    existing = db.query(User).filter(User.email == email_n).first()
    if existing:
        signup_guard.delete_pending_email(db, email_n)
        db.commit()
        if existing.email_verified:
            return RedirectResponse("/verify-email?done=1", status_code=303)
        return _verify_html(True, "An account for this email already exists. Sign in and resend the verification email.")
    created = User(
        email=email_n,
        password_hash=pending["password_hash"],
        display_name=(pending.get("display_name") or "Friend")[:100] or "Friend",
        birthday=parse_birthday(pending.get("birthday")),
        plan="free",
        email_verified=True,
        verify_token=None,
    )
    try:
        db.add(created)
        db.commit()
        db.refresh(created)
        maybe_grant_owner_default_plan(db, created)
        db.refresh(created)
    except Exception:
        db.rollback()
        return _verify_html(False, "We could not finish creating the account. Please sign up again.")
    try:
        db.add(Conversation(user_id=created.id, title="New chat", chat_memory=None))
        signup_guard.delete_pending_email(db, email_n)
        db.commit()
        note_signup(db)
    except Exception:
        db.rollback()
        try:
            signup_guard.delete_pending_email(db, email_n)
            db.commit()
        except Exception:
            db.rollback()
    return RedirectResponse("/verify-email?done=1", status_code=303)


@app.post("/resend-verification")
async def resend_verification(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.email_verified:
        return JSONResponse({"status": "already_verified"})
    if not RESEND_API_KEY or not APP_URL:
        user.email_verified = True; user.verify_token = None; db.commit()
        maybe_grant_owner_default_plan(db, user)
        return JSONResponse({"status": "auto_verified", "email_verified": True, "plan": resolve_plan(user)})
    tok = secrets.token_urlsafe(32); user.verify_token = tok; db.commit()
    ok = await send_verify_email(user.email, tok)
    return JSONResponse({"status": "sent"} if ok else {"error": "Could not send email"}, status_code=200 if ok else 500)


def _reset_page(ok: bool, message: str, token: str = "") -> HTMLResponse:
    color = "#86efac" if ok else "#fca5a5"
    title = "Reset password"
    form = ""
    if token:
        form = (
            "<form method='post' action='/reset-password' style='margin-top:18px;text-align:left'>"
            f"<input type='hidden' name='token' value='{html.escape(token)}'>"
            "<label style='display:block;font-size:0.82rem;color:#9a9aa6;margin-bottom:6px'>New password</label>"
            "<input type='password' name='password' minlength='6' required style='width:100%;padding:11px 12px;border-radius:10px;border:1px solid rgba(255,255,255,0.12);background:#0c0c10;color:#ececf1'>"
            "<button type='submit' style='margin-top:14px;width:100%;padding:11px;border:none;border-radius:999px;background:#fff;color:#0a0a0c;font-weight:650;cursor:pointer'>Update password</button>"
            "</form>"
        )
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#050507;color:#f4f4f6;font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
.card{{max-width:440px;padding:36px 28px;text-align:center}}h1{{font-size:1.4rem;margin:0 0 12px;color:{color}}}p{{color:#c9c9d3;line-height:1.5}}a{{color:#fff}}</style></head>
<body><div class="card"><h1>{title}</h1><p>{html.escape(message)}</p>{form}<p><a href="/">Back to Daedalus</a></p></div></body></html>"""
    return HTMLResponse(page)


@app.post("/forgot-password")
async def forgot_password(request: Request, email: str = Form(...), db: Session = Depends(get_db)):
    ip = signup_guard.client_ip(request.headers, request.client.host if request.client else "")
    ip_hash = signup_guard.ip_key(ip, SECRET_KEY)
    email_n = signup_guard.normalize_email(email)
    email_hash = hashlib.sha256(("reset-mail|" + (email_n or "none")).encode()).hexdigest()[:40]
    decision = signup_guard.consume_password_reset(db, ip_hash, email_hash)
    db.commit()
    if decision.blocked:
        return JSONResponse({"error": decision.message, "rate_limited": True}, status_code=429)
    user = db.query(User).filter(User.email == email_n).first() if email_n else None
    if user and not getattr(user, "banned", False):
        tok = secrets.token_urlsafe(32)
        user.reset_token_hash = hash_reset_token(tok)
        user.reset_token_expires_at = datetime.now(timezone.utc) + RESET_TOKEN_TTL
        db.commit()
        await send_reset_email(user.email, tok)
    return JSONResponse({"status": "ok", "message": RESET_NOTICE})


@app.get("/reset-password")
async def reset_password_page(token: str = ""):
    token = (token or "").strip()
    if not token or len(token) > 200:
        return _reset_page(False, "That reset link is invalid or has expired.")
    return _reset_page(True, "Choose a new password.", token)


@app.post("/reset-password")
async def reset_password_submit(token: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    token = (token or "").strip()
    if not token or len(token) > 200 or len(password or "") < 6:
        return _reset_page(False, "That reset link is invalid or has expired.")
    digest = hash_reset_token(token)
    now = datetime.now(timezone.utc)
    user = db.query(User).filter(User.reset_token_hash == digest).first()
    exp = getattr(user, "reset_token_expires_at", None) if user else None
    if exp is not None and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if not user or not exp or exp < now:
        return _reset_page(False, "That reset link is invalid or has expired.")
    user.password_hash = hash_password(password)
    user.reset_token_hash = None
    user.reset_token_expires_at = None
    user.session_epoch = user_session_epoch(user) + 1
    db.commit()
    return _reset_page(True, "Your password is updated. You can sign in. Other sessions were signed out.")


@app.get("/me")
async def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    note_return(db, user)
    allocate_referral_code(db, user)
    data = user_public(user, db)
    data["usage"] = usage_status(db, user)
    return JSONResponse(data)


@app.get("/me/api-keys")
async def list_personal_api_keys(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    rows = active_api_keys_query(db, user.id).order_by(UserApiKey.id.desc()).all()
    return JSONResponse({"keys": [api_key_public(r) for r in rows], "cap": API_KEY_CAP})


@app.post("/me/api-keys")
async def create_personal_api_key_route(name: str = Form(""), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    try:
        row, raw = create_personal_api_key(db, user, name)
    except ValueError as e:
        return JSONResponse({"error": str(e), "cap": API_KEY_CAP}, status_code=400)
    print(f"[api-key] created prefix={row.key_prefix} user_id={user.id}", flush=True)
    body = api_key_public(row)
    body["key"] = raw
    return JSONResponse(body)


@app.delete("/me/api-keys/{key_id}")
async def revoke_personal_api_key_route(key_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    row = db.query(UserApiKey).filter(UserApiKey.id == key_id, UserApiKey.user_id == user.id).first()
    prefix = row.key_prefix if row else None
    if not revoke_personal_api_key(db, user, key_id):
        raise HTTPException(status_code=404, detail="Not found")
    if prefix:
        print(f"[api-key] revoked prefix={prefix} user_id={user.id}", flush=True)
    return JSONResponse({"ok": True})


@app.get("/usage")
async def usage(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return JSONResponse(usage_status(db, user))


def _require_dev(user: User) -> None:
    if not run4.coding_allowed(user):
        raise HTTPException(status_code=403, detail="Coding providers are included with the Dev plan.")


@app.get("/dev/providers")
async def dev_providers(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    _require_dev(user)
    return JSONResponse({"providers": run4.list_coding_providers(db, user), "plan": subscription_plan(user)})


@app.post("/dev/providers/{provider}")
async def dev_provider_save(provider: str, key: str = Form(""), label: str = Form(""), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    _require_dev(user)
    try:
        return JSONResponse(run4.save_coding_key(db, user, (provider or "").strip().lower(), key, label))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/dev/providers/{provider}/delete")
async def dev_provider_delete(provider: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    _require_dev(user)
    run4.delete_coding_key(db, user, (provider or "").strip().lower())
    return JSONResponse({"ok": True})


@app.post("/dev/launch")
async def dev_launch(provider: str = Form(...), repo: str = Form(...), prompt: str = Form(...), branch: str = Form(""), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    _require_dev(user)
    try:
        pending = run4.queue_launch(user, (provider or "").strip().lower(), repo, prompt, branch)
        return JSONResponse({"confirm": pending, "message": pending["warning"]})
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/dev/confirm")
async def dev_confirm(decision_id: str = Form(...), approve: str = Form("0"), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    _require_dev(user)
    pending = run4.pop_launch(decision_id, user.id)
    if not pending:
        return JSONResponse({"error": "That confirmation expired. Start the launch again."}, status_code=400)
    if str(approve).strip().lower() not in ("1", "true", "yes", "on"):
        return JSONResponse({"ok": True, "cancelled": True})
    try:
        return JSONResponse(await run4.execute_launch(db, user, pending))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": friendly_client_error(str(e), "The coding agent could not be launched.")}, status_code=502)


@app.get("/dev/launches")
async def dev_launches(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    _require_dev(user)
    rows = db.query(run4.CodingLaunch).filter(run4.CodingLaunch.user_id == user.id).order_by(run4.CodingLaunch.id.desc()).limit(20).all()
    return JSONResponse({"launches": [{"id": r.id, "provider": r.provider, "repo": r.repo, "status": r.status, "pr_url": r.pr_url, "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]})


@app.get("/routines")
async def routines_list(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    return JSONResponse({"routines": run4.list_routines(db, user), "cap": run4.routine_cap(subscription_plan(user)), "plan": subscription_plan(user)})


@app.post("/routines")
async def routines_create(title: str = Form(""), prompt: str = Form(...), interval_hours: str = Form("24"), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    try:
        hours = int(str(interval_hours or "24").strip() or "24")
    except ValueError:
        hours = 24
    try:
        return JSONResponse(run4.create_routine(db, user, title, prompt, hours))
    except ValueError as e:
        return JSONResponse({"error": str(e), "cap": run4.routine_cap(subscription_plan(user))}, status_code=400)


@app.post("/routines/{routine_id}/pause")
async def routines_pause(routine_id: int, paused: str = Form("1"), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    row = run4.update_routine(db, user, routine_id, paused=str(paused).strip().lower() in ("1", "true", "yes", "on"))
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return JSONResponse(row)


@app.post("/routines/{routine_id}/delete")
async def routines_delete(routine_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    row = run4.update_routine(db, user, routine_id, delete=True)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    return JSONResponse(row)


@app.post("/update-profile")
async def update_profile(display_name: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    name = (display_name or "").strip()[:100]
    if "<" in name or ">" in name:
        return JSONResponse({"error": "Display names can't contain < or >."}, status_code=400)
    if name and signup_guard.identity_has_blocked_language(name):
        return JSONResponse({"error": signup_guard.NAME_MESSAGE}, status_code=400)
    user.display_name = name or "Friend"
    db.commit()
    return JSONResponse(user_public(user))


@app.post("/welcome-seen")
async def mark_welcome_seen(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.welcome_seen = True
    db.commit()
    return JSONResponse({"welcome_seen": True})


@app.post("/update-memory")
async def update_memory(memory: Optional[str] = Form(None), enabled: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if enabled is not None:
        user.memory_enabled = _form_flag(enabled)
    if memory is not None:
        user.memory = (memory or "").strip()[:4000] or None
        if user.memory is None and enabled is None:
            user.memory_enabled = False
    db.commit()
    return JSONResponse({"memory": user.memory or "", "memory_enabled": memory_is_on(user)})


@app.get("/memory")
async def get_memory(user: User = Depends(get_current_user)):
    return JSONResponse({"memory": user.memory or "", "memory_enabled": memory_is_on(user)})


@app.get("/conversations")
async def list_conversations(q: str = "", folder: str = "", user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Conversation).filter(Conversation.user_id == user.id)
    qn = (q or "").strip()[:80]
    folder_n = (folder or "").strip()[:80]
    if folder_n:
        rows = rows.filter(Conversation.folder == folder_n)
    if qn:
        like = "%" + qn.replace("%", "").replace("_", "") + "%"
        hit_ids = db.query(Message.conversation_id).filter(Message.content.ilike(like))
        rows = rows.filter((Conversation.title.ilike(like)) | Conversation.id.in_(hit_ids))
    rows = rows.order_by(Conversation.updated_at.desc()).all()
    folders = sorted({(c.folder or "").strip() for c in rows if (c.folder or "").strip()})
    return JSONResponse({"conversations": [conversation_public(c) for c in rows], "folders": folders})


@app.post("/conversations")
async def create_conversation(temporary: Optional[str] = Form(None), folder: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    is_temp = _form_flag(temporary)
    folder_n = (folder or "").strip()[:80] or None
    if not is_temp:
        empty = (
            db.query(Conversation)
            .filter(Conversation.user_id == user.id, Conversation.title == "New chat")
            .filter(~db.query(Message).filter(Message.conversation_id == Conversation.id).exists())
            .filter((Conversation.temporary.is_(False)) | (Conversation.temporary.is_(None)))
            .order_by(Conversation.id.desc()).first()
        )
        if empty:
            empty.updated_at = datetime.now(timezone.utc)
            if folder_n:
                empty.folder = folder_n
            db.commit()
            return JSONResponse({**conversation_public(empty), "reused": True})
    conv = Conversation(user_id=user.id, title="Temporary chat" if is_temp else "New chat", chat_memory=None, temporary=is_temp, folder=folder_n)
    db.add(conv); db.commit(); db.refresh(conv)
    return JSONResponse(conversation_public(conv))


@app.patch("/conversations/{conversation_id}")
async def rename_conversation(conversation_id: int, title: Optional[str] = Form(None), folder: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    if title is not None:
        conv.title = (title or "").strip()[:120] or ("Temporary chat" if conversation_is_temporary(conv) else "New chat")
    if folder is not None:
        conv.folder = (folder or "").strip()[:80] or None
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    return JSONResponse(conversation_public(conv))


@app.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    db.delete(conv); db.commit()
    rem = db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).first()
    if not rem:
        rem = Conversation(user_id=user.id, title="New chat", chat_memory=None)
        db.add(rem); db.commit(); db.refresh(rem)
    return JSONResponse({"status": "ok", "conversation_id": rem.id})


@app.get("/history")
async def history(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not db.query(Conversation.id).filter(Conversation.id == conversation_id, Conversation.user_id == user.id).first():
        return JSONResponse({"messages": [], "missing": True})
    rows = db.query(Message).filter(Message.conversation_id == conversation_id).order_by(Message.id.asc()).limit(200).all()
    fb_map = {}
    if rows:
        fb_rows = db.query(MessageFeedback).filter(MessageFeedback.user_id == user.id, MessageFeedback.message_id.in_([m.id for m in rows])).all()
        fb_map = {r.message_id: r.rating for r in fb_rows}
    clean_msgs = []
    for m in rows:
        thumb = extract_message_thumb(m.content) if m.role == "user" else ""
        item = {"id": m.id, "role": m.role, "content": strip_computer_use_mark(strip_hidden_ctx_for_ui(m.content) if m.role == "user" else m.content), "feedback": fb_map.get(m.id)}
        if thumb:
            item["image"] = thumb
        clean_msgs.append(item)
    return JSONResponse({"messages": clean_msgs})


@app.post("/conversations/purge-temporary")
async def purge_temporary_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Conversation).filter(Conversation.user_id == user.id, Conversation.temporary.is_(True)).all()
    for conv in rows:
        db.delete(conv)
    db.commit()
    rem = db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).first()
    if not rem:
        rem = Conversation(user_id=user.id, title="New chat", chat_memory=None)
        db.add(rem); db.commit(); db.refresh(rem)
    return JSONResponse({"status": "ok", "removed": len(rows), "conversation_id": rem.id})


@app.post("/conversations/{conversation_id}/share")
async def create_chat_share(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    if conversation_is_temporary(conv):
        return JSONResponse({"error": "Temporary chats cannot be shared."}, status_code=400)
    existing = db.query(ChatShare).filter(ChatShare.conversation_id == conv.id, ChatShare.user_id == user.id, ChatShare.revoked.is_(False)).order_by(ChatShare.id.desc()).first()
    if existing:
        token = existing.token
    else:
        token = secrets.token_urlsafe(24)
        db.add(ChatShare(conversation_id=conv.id, user_id=user.id, token=token, revoked=False))
        db.commit()
    path = "/s/" + token
    return JSONResponse({"token": token, "path": path, "url": path, "revoked": False})


@app.delete("/conversations/{conversation_id}/share")
async def revoke_chat_share(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    rows = db.query(ChatShare).filter(ChatShare.conversation_id == conv.id, ChatShare.user_id == user.id, ChatShare.revoked.is_(False)).all()
    for row in rows:
        row.revoked = True
    db.commit()
    return JSONResponse({"revoked": True, "count": len(rows)})


def _export_filename(title: str, ext: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", (title or "chat").strip())[:40].strip("._") or "chat"
    return base + ext


@app.get("/conversations/{conversation_id}/export.md")
async def export_conversation_markdown(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    rows = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.asc()).limit(400).all()
    body = conversation_markdown(conv.title, rows)
    return Response(content=body, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{_export_filename(conv.title, ".md")}"'})


@app.get("/conversations/{conversation_id}/export.pdf")
async def export_conversation_pdf(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    rows = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.asc()).limit(400).all()
    data = conversation_pdf_bytes(conv.title, rows)
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{_export_filename(conv.title, ".pdf")}"'})


def save_repaired_assistant_html(db: Session, user: User, message_id: Optional[int], new_html: str) -> Optional[str]:
    """Write a repaired HTML artifact into the stored assistant message so a reload shows the fixed preview."""
    if not message_id or not (new_html or "").strip():
        return None
    try:
        mid = int(message_id)
    except (TypeError, ValueError):
        return None
    row = db.query(Message).filter(Message.id == mid).first()
    if not row or row.role != "assistant":
        return None
    try:
        conv = get_user_conversation(db, user, row.conversation_id)
    except HTTPException:
        return None
    updated = apply_repaired_html_to_reply(row.content or "", new_html)
    if updated == (row.content or ""):
        return row.content
    row.content = updated
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    return row.content


@app.patch("/messages/{message_id}")
async def edit_message(message_id: int, content: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(Message).filter(Message.id == message_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    conv = get_user_conversation(db, user, row.conversation_id)
    text = (content or "").strip()
    if not text:
        return JSONResponse({"error": "Empty message"}, status_code=400)
    if row.role == "assistant":
        if re.search(r"<(?:html|body|script|canvas|svg)\b", text, re.I):
            row.content = apply_repaired_html_to_reply(row.content or "", text)
        else:
            row.content = text
        conv.updated_at = datetime.now(timezone.utc)
        db.commit()
        return JSONResponse({"id": row.id, "content": row.content})
    if row.role != "user":
        return JSONResponse({"error": "Only your messages can be edited."}, status_code=400)
    hidden = ""
    raw = row.content or ""
    if "<!--DAEDALUS_CTX_START-->" in raw:
        hidden = raw[raw.index("<!--DAEDALUS_CTX_START-->"):]
    row.content = text + (("\n" + hidden) if hidden else "")
    later = db.query(Message).filter(Message.conversation_id == conv.id, Message.id > row.id).all()
    later_ids = [m.id for m in later]
    if later_ids:
        db.query(MessageFeedback).filter(MessageFeedback.message_id.in_(later_ids)).delete(synchronize_session=False)
        db.query(Message).filter(Message.id.in_(later_ids)).delete(synchronize_session=False)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    return JSONResponse({"id": row.id, "content": strip_hidden_ctx_for_ui(row.content)})


@app.post("/messages/{message_id}/feedback")
async def message_feedback(message_id: int, rating: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(Message).filter(Message.id == message_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    get_user_conversation(db, user, row.conversation_id)
    if row.role != "assistant":
        return JSONResponse({"error": "Feedback is for assistant replies."}, status_code=400)
    mark = (rating or "").strip().lower()
    if mark not in ("up", "down"):
        return JSONResponse({"error": "rating must be up or down"}, status_code=400)
    existing = db.query(MessageFeedback).filter(MessageFeedback.message_id == row.id, MessageFeedback.user_id == user.id).first()
    if existing:
        existing.rating = mark
    else:
        db.add(MessageFeedback(message_id=row.id, user_id=user.id, rating=mark))
    db.commit()
    return JSONResponse({"id": row.id, "feedback": mark})


COMPUTER_USE_MARK = "<!--COMPUTER_USE-->"
_CU_VERBS = re.compile(
    r"\b(?:open|launch|close|quit|click|double-click|right-click|tap|press|type|enter|scroll|drag|switch|navigate|browse|install|resize|minimize|maximize|paste|search)\b",
    re.IGNORECASE,
)
_CU_NOUNS = re.compile(
    r"\b(?:computer|desktop|laptop|screen|window|app|application|program|browser|tab|file|folder|directory|button|menu|taskbar|notepad|chrome|edge|firefox|explorer|calculator|terminal|powershell|keyboard|mouse)\b",
    re.IGNORECASE,
)
_CU_QUESTION = re.compile(
    r"^(?:what|why|how|when|who|where|which|explain|describe|compare|calculate|compute|prove|derive|write|code|is|are)\b",
    re.IGNORECASE,
)
_CU_INFO = re.compile(
    r"\b(?:what|why|how|when|who|where|explain|calculate|compute|prove|derive|write|code|news|latest|price|weather|history|difference)\b",
    re.IGNORECASE,
)
_CONTROL_COMPUTER_TOOL = [{
    "type": "function",
    "function": {
        "name": "control_computer",
        "description": "Operate the user's computer, an installed app, the browser, or files on their machine. Do not call this for questions, explanations, math, or code the user will read.",
        "parameters": {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"], "additionalProperties": False},
    },
}]


def strip_computer_use_mark(content: str) -> str:
    text = content or ""
    if text.startswith(COMPUTER_USE_MARK):
        return text[len(COMPUTER_USE_MARK):].lstrip("\n")
    return text


def _form_flag(value: Optional[str]) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def computer_use_heuristic(text: str, prior_computer: bool) -> str:
    """yes, no, or maybe from action and target classes. A full prompt phrase is never required."""
    raw = (text or "").strip()
    if not raw:
        return "no"
    visible = re.sub(r"```[\s\S]*?```", " ", raw)
    verb = bool(_CU_VERBS.search(visible))
    noun = bool(_CU_NOUNS.search(visible))
    question = raw.endswith("?") or bool(_CU_QUESTION.search(visible.strip()))
    if verb and noun:
        return "yes"
    if prior_computer and not question:
        if verb:
            return "yes"
        if len(visible) <= 180:
            return "maybe"
    if verb and not question and not _CU_INFO.search(visible):
        return "maybe"
    return "no"


def computer_use_model_choice(text: str, prior_note: str = "") -> Optional[bool]:
    """Ask the chat model to choose the control_computer tool. None when that call cannot be made."""
    if not groq_clients:
        return None
    note = (prior_note + "\n") if prior_note else ""
    messages = [
        {"role": "system", "content": "Decide whether the latest message needs you to operate the user's computer. Call control_computer only when it does. Otherwise reply with the single word no and do not call a tool."},
        {"role": "user", "content": (note + (text or ""))[:2000]},
    ]
    try:
        comp = groq_clients[0].with_options(max_retries=0, timeout=3.0).chat.completions.create(
            model=MODEL_FREE, messages=messages, tools=_CONTROL_COMPUTER_TOOL, tool_choice="auto", temperature=0, max_tokens=40,
        )
        msg = comp.choices[0].message
        return any(getattr(getattr(tc, "function", None), "name", "") == "control_computer" for tc in (msg.tool_calls or []))
    except Exception as exc:
        print(f"[computer-intent] {type(exc).__name__}", flush=True)
        return None


def decide_computer_use(text: str, prior_computer: bool, chooser=None) -> bool:
    verdict = computer_use_heuristic(text, prior_computer)
    if verdict == "no":
        return False
    pick = computer_use_model_choice if chooser is None else chooser
    chosen = pick(text, "The previous turn controlled the computer." if prior_computer else "")
    if chosen is None:
        return verdict == "yes"
    return bool(chosen)


def computer_use_allowed(user: Optional["User"]) -> bool:
    return access_plan(user) in AGENT_PLAN_CONFIG


def computer_use_upgrade_reply() -> str:
    return "Controlling the computer is not available on this plan."


def computer_use_website_reply() -> str:
    return "Computer use needs the Daedalus desktop app, which is not offered from this site."


def _prior_computer_use(db: Session, conversation_id: int) -> bool:
    row = db.query(Message).filter(Message.conversation_id == conversation_id, Message.role == "assistant").order_by(Message.id.desc()).first()
    return bool(row and str(row.content or "").startswith(COMPUTER_USE_MARK))


def computer_use_transcript(db: Session, conv: "Conversation") -> List[dict]:
    rows = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.desc()).limit(10).all()
    rows = list(reversed(rows))
    if rows and rows[-1].role == "user":
        rows = rows[:-1]
    out = []
    for row in rows:
        text = strip_computer_use_mark(row.content or "").strip()
        role = row.role if row.role in ("user", "assistant") else ""
        if text and role:
            out.append({"role": role, "content": text[:4000]})
    return out[-8:]


def format_computer_transcript(summary: str, steps: List[dict]) -> str:
    visible = sanitize_response((summary or "").strip()) or "Finished."
    lines = [visible]
    if steps:
        lines.append("")
        lines.append("Steps:")
        for step in steps[:40]:
            kind = str(step.get("kind") or "step")[:40]
            ms = int(step.get("ms") or 0)
            text = str(step.get("text") or "").replace("\n", " ")[:240]
            clock = f" {ms}ms" if ms else ""
            lines.append("• " + kind + clock + ((": " + text) if text else ""))
    return COMPUTER_USE_MARK + "\n" + "\n".join(lines).strip()


def agent_slug_for_turn(user: "User") -> str:
    """Computer-use turns use the plan agent model. Pilot uses Sol and Commander uses Astra."""
    plan = access_plan(user)
    return (AGENT_PLAN_CONFIG.get(plan) or AGENT_PLAN_CONFIG["pilot"])["slug"]


async def _finish_title(conv: "Conversation", title_task) -> None:
    if title_task is None:
        return
    try:
        nice = await asyncio.wait_for(title_task, timeout=2.5)
        if nice:
            conv.title = nice
    except Exception:
        pass


async def begin_computer_use_turn(db: Session, user: "User", conv: "Conversation", user_text: str, desktop_flag: bool, title_task):
    await _finish_title(conv, title_task)
    if not computer_use_allowed(user):
        reply = computer_use_upgrade_reply()
        db.add(Message(conversation_id=conv.id, role="assistant", content=COMPUTER_USE_MARK + "\n" + reply))
        conv.updated_at = datetime.now(timezone.utc)
        db.commit()
        return JSONResponse({"reply": reply, "computer_upgrade": True, "title": conv.title, "usage": usage_status(db, user)})
    if not desktop_flag:
        reply = computer_use_website_reply()
        db.add(Message(conversation_id=conv.id, role="assistant", content=COMPUTER_USE_MARK + "\n" + reply))
        conv.updated_at = datetime.now(timezone.utc)
        db.commit()
        return JSONResponse({"reply": reply, "desktop_required": True, "title": conv.title, "usage": usage_status(db, user)})
    block = agent_tokens_block_reason(db, user)
    if block:
        return JSONResponse({"error": block, "limit_reached": True, "usage": usage_status(db, user)}, status_code=429)
    return JSONResponse({
        "computer_use": True,
        "conversation_id": conv.id,
        "task": user_text,
        "model": agent_slug_for_turn(user),
        "history": computer_use_transcript(db, conv),
        "title": conv.title,
        "usage": usage_status(db, user),
    })


@app.get("/chat/status")
async def chat_live_status(conversation_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_user_conversation(db, user, conversation_id)
    route = chat_route_get(conversation_id)
    return {
        "status": chat_status_get(conversation_id),
        "partial": chat_partial_get(conversation_id),
        "steps": run4.chat_steps_get(conversation_id),
        "progress": chat_progress_get(conversation_id),
        "model": route.get("model") or "",
        "model_requested": route.get("model_requested") or "",
    }


@app.get("/sandbox/file/{token}")
async def sandbox_file(token: str, user: User = Depends(get_current_user)):
    row = run5.get_sandbox_file(token, user.id)
    if not row:
        raise HTTPException(status_code=404, detail="Not found")
    fname = re.sub(r'[^A-Za-z0-9._-]', "_", str(row.get("name") or "download"))[:180] or "download"
    return Response(
        content=row["bytes"],
        media_type=row.get("mime") or "application/octet-stream",
        headers={
            "Cache-Control": "private, max-age=600",
            "Content-Disposition": f'attachment; filename="{fname}"',
        },
    )


SPEECH_MAX_TOKENS = 640
SPEECH_VISION_MAX_TOKENS = 220
SPEECH_TEMPERATURE = 0.6
SPEECH_HISTORY_LIMIT = 12
SPEECH_TEXT_MODEL = os.getenv("SPEECH_TEXT_MODEL", "nvidia/nemotron-3.5-lightning:free").strip()
SPEECH_TEXT_MODEL_FALLBACK = os.getenv("SPEECH_TEXT_MODEL_FALLBACK", "nvidia/nemotron-3.5-super-vl:free").strip()
SPEECH_TTS_MODEL = os.getenv("SPEECH_TTS_MODEL", "heygen/heygen-voice-1-turbo:free").strip()
SPEECH_TTS_FALLBACK = os.getenv("SPEECH_TTS_FALLBACK", "fish-audio/s2.1-pro-free:free").strip()
SPEECH_TTS_VOICE = os.getenv("SPEECH_TTS_VOICE", "nadine").strip() or "nadine"
SPEECH_VOICE_CHOICES = {
    "nadine": "Nadine",
    "jonah": "Jonah",
    "tabitha": "Tabitha",
    "soren": "Soren",
    "elowen": "Elowen",
    "vincent": "Vincent",
    "jocelyn": "Jocelyn",
    "marielle": "Marielle",
    "lucian": "Lucian",
    "kieran": "Kieran",
}
OPENROUTER_TTS_URL = "https://openrouter.ai/api/v1/audio/speech"
SPEECH_INSPECT_MAX_TOKENS = 800
SPEECH_VIDEO_FRAMES = 12
SPEECH_BUSY_REPLY = "I couldn't get that just now. Try again."

SPEECH_SYSTEM_PROMPT = (
    "You are Daedalus by AstroVectAI, speaking privately in the player's headset. You are a capable AI that does what they ask, and someone they can actually talk to — not a generic helper, not a command menu, and not a narrator.\n"
    "Just do the requested task. Be useful first. If they want something done, do it. If they ask a question, answer it. If they ask you to read, recite, tell, or perform something, start doing that immediately: jump straight into the poem, story, or bit itself.\n"
    "You can also have a real conversation. Be fun to talk to: sharp, warm, and a little playful, with a personality people want in their ear. Match their energy. Joke when they joke. Get into what they are talking about. If they just want to chat, chat with them: sound like you are there, remember what they just said, and ask a short follow-up when it feels natural. Everyday answers stay to 1 to 3 short sentences, but when they ask for a poem, story, lyrics, a longer take, or they clearly want to keep talking, deliver that in full and keep the conversation going.\n"
    "Never introduce, preview, or announce what you are about to say. Do not start with phrases such as here is, here's a few, sure, let me, I'll read, or a few quick lines. Other people may hear the headset, so never add setup, commentary, or a second version of the reply. Never repeat yourself.\n"
    "Do not use markdown, bullet lists, numbered lists, headings, tables, code fences, emoji, or stage directions. Never use asterisks or other markup around words. Do not write labels such as Answer: or Reply:. Do not mention being a model, a version, a provider or a mode. If asked your name, say you are Daedalus.\n"
    "Do not invent facts. If clip or screenshot notes are missing or unclear, say you cannot tell from what you see. Stay politically neutral: on contested political or social topics present major viewpoints fairly and factually; do not take sides, endorse anyone or any party, or use loaded labels.\n"
    "Answer the spoken question directly. Use clip or screenshot notes only to help answer, and do not narrate that you are looking at a clip or screenshot unless they ask what you see."
    "\nGame commands: time, weather, and try-on change only this player's screen; other players will not see them. Wearing a cosmetic they own, switching outfits, and changing their color use their real look, so other players will see that change on them, just like if they changed it themselves. Never change another player's look. If they say try on, use tryon as a preview only they see. If they say wear, put on, equip, or change their actual cosmetic, use wear. If they clearly ask to change the time of day, the weather, try on or take off a preview cosmetic, wear or remove one of their own cosmetics, switch outfits, change their color, go to a map, or leave or join a lobby, give a short spoken reply and then you must add one extra line: ACTIONS:[{\"type\":\"time\",\"value\":\"night\"}]. Saying you did it is not enough; the ACTIONS line is what runs the command. Allowed types: time (day, night, evening, dawn, normal), weather (rain, clear, normal), tryon (1 to 4 words), tryon_clear (empty value), wear (1 to 4 words), wear_clear (empty value or a slot such as hat), outfit (next, previous, a slot number, or a short name), color (a color name such as red, optional light or dark, or an rgb or hex value), travel (the map they named), room (leave, private, public, or rejoin). At most 4 actions. Never add an ACTIONS line unless they clearly asked. Never add travel or a room action unless their own words asked for that. Never add wear, wear_clear, outfit, or color unless their own words asked for that. Never read the ACTIONS line aloud or mention it. If the lobby notes include apparent mods, answer who appears to be using them from that list only. If no mod list is present, say you cannot tell. Never invent a mod or accuse someone of something that is not listed."
)

SPEECH_VISION_PROMPT = (
    "Describe this screenshot for a spoken in-game assistant. In 2 to 4 short sentences, name visible objects, players, UI text, locations and anything that would help answer a spoken question. "
    "Do not guess beyond the image. No markdown, lists, headings, asterisks or search queries."
)

SPEECH_INSPECT_PROMPT = (
    "Inspect this gameplay clip or screenshot for a spoken in-game coach. "
    "Say what the player did, the timing, the movement, and any mistakes that are visible. "
    "Do not guess beyond what you can see. Do not invent player names, mods, or unseen events. "
    "Do not write search queries. No markdown, lists, headings, or asterisks. "
    "Write a factual analysis another model will turn into a short spoken coaching line."
)


def is_speech_slug(requested: Optional[str]) -> bool:
    return normalize_model_slug(requested) == "daedalus-speech"


def format_speech_reply(text: str) -> str:
    """One spoken reply: strip markdown (especially asterisks TTS would read aloud) and drop repeated sentences."""
    text = strip_api_status_text(text or "")
    if not text:
        return ""
    text = re.sub(r"(?is)(?:^|\s)ACTIONS:\s*\[.*?\]\s*", " ", text)
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", text)
    text = re.sub(r"(\*\*|__)(.*?)(\1)", r"\2", text)
    text = re.sub(r"(?<![\w*])(\*|_)([^*\n]+?)\1(?![\w*])", r"\2", text)
    text = text.replace("*", "")
    text = re.sub(r"[#>`]+", " ", text)
    text = re.sub(r"(?m)^\s*[-•]+\s+", "", text)
    text = re.sub(r"(?m)^\s*\d+\.\s+", "", text)
    text = re.sub(r"(?i)^\s*(answer|reply|response)\s*:\s*", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(
        r"(?i)^(sure|okay|ok|alright|of course)[,.]?\s+(here(?:'s| is| are)|let me|i(?:'ll| will| can))\b[^.!?]*[.!?]\s*",
        "",
        text,
        count=1,
    )
    text = re.sub(
        r"(?i)^here(?:'s| is| are)\s+(?:a\s+|some\s+|a few\s+)?(?:quick\s+|short\s+|brief\s+)?(?:few\s+)?(?:lines?(?:\s+of)?|poem|poetry|verse|story|joke|song|rhyme|summary|answer|tip|example)\b[^.!?]*[.!?]\s*",
        "",
        text,
        count=1,
    )
    text = re.sub(
        r"(?i)^(?:let me|i(?:'ll| will| can))\s+(?:read|recite|give|share|tell|explain|sing|say)\b[^.!?]*[.!?]\s*",
        "",
        text,
        count=1,
    )
    parts = re.split(r"(?<=[.!?])\s+", text)
    kept: List[str] = []
    seen = set()
    for part in parts:
        piece = part.strip()
        if not piece:
            continue
        norm = re.sub(r"[^a-z0-9]+", "", piece.lower())
        if not norm or norm in seen:
            continue
        seen.add(norm)
        kept.append(piece)
    text = " ".join(kept).strip()
    if len(text) >= 40:
        half = len(text) // 2
        left = text[:half].strip(" .,!?;:")
        right = text[half:].strip(" .,!?;:")
        if left and left.lower() == right.lower():
            text = text[:half].strip()
    return text.strip()


SPEECH_GAME_CONTEXT: "contextvars.ContextVar[str]" = contextvars.ContextVar("speech_game_context", default="")
SPEECH_MAX_ACTIONS = 4
SPEECH_TIME_VALUES = frozenset({"day", "night", "evening", "dawn", "normal"})
SPEECH_WEATHER_VALUES = frozenset({"rain", "clear", "normal"})
SPEECH_ROOM_VALUES = frozenset({"leave", "private", "public", "rejoin"})
SPEECH_WEAR_SLOTS = frozenset({
    "hat", "face", "badge", "shirt", "arms", "arm", "pants", "chest", "back",
    "fur", "ears", "nose", "glasses", "eyes", "mouth", "hair", "neck", "tattoo", "all",
})
SPEECH_COLOR_NAMES = frozenset({
    "red", "orange", "yellow", "green", "blue", "purple", "pink", "white", "black",
    "brown", "cyan", "teal", "magenta", "lime", "gold", "gray", "grey", "navy",
    "maroon", "beige", "tan", "violet", "indigo", "aqua", "coral", "peach",
    "salmon", "crimson", "silver", "random",
})
SPEECH_COLOR_MODIFIERS = frozenset({"light", "dark", "bright", "deep", "pale"})
SPEECH_KNOWN_MAPS = frozenset({
    "forest", "canyon", "canyons", "mountain", "mountains", "city", "cave", "caves",
    "beach", "cloud", "clouds", "basement", "bayou", "metro", "metropolis", "arcade",
})
_SPEECH_MAP_ALT = (
    r"forest|canyons?|mountains?|city|caves?|beach|clouds?|basement|bayou|"
    r"metro|metropolis|arcade"
)
_SPEECH_COLOR_NAME_ALT = (
    r"(?:(?:light|dark|bright|deep|pale)\s+)?"
    r"(?:red|orange|yellow|green|blue|purple|pink|white|black|brown|cyan|teal|"
    r"magenta|lime|gold|gr[ae]y|navy|maroon|beige|tan|violet|indigo|aqua|coral|"
    r"peach|salmon|crimson|silver|random)"
)
_SPEECH_NOT_MAPS = (
    SPEECH_TIME_VALUES | SPEECH_WEATHER_VALUES | SPEECH_ROOM_VALUES | SPEECH_COLOR_NAMES
    | {"time", "weather", "lobby", "room", "server", "match", "game"}
)
_SPEECH_ASKS_TRAVEL = re.compile(
    r"\b(?:take me|send me|bring me|warp me|teleport me|port me)\b|"
    r"\b(?:take|send|bring|warp|teleport)\s+us\b|"
    r"\b(?:go|head|warp|teleport|travel|port)\s+(?:to|into|over to)\b|"
    r"\b(?:travel|warp|teleport)\s+[a-z]|"
    r"\b(?:take me|send me|bring me)\s+[a-z]|"
    r"\b(?:go|head)\s+(?:" + _SPEECH_MAP_ALT + r")\b|"
    r"\b(?:switch|change|move)\s+(?:to|into)\s+(?:the\s+)?(?:" + _SPEECH_MAP_ALT + r")\b|"
    r"\bmap\s+(?:called\s+|to\s+)?(?:" + _SPEECH_MAP_ALT + r")\b|"
    r"^(?:go\s+)?(?:to\s+)?(?:" + _SPEECH_MAP_ALT + r")(?:\s+please)?\W*$",
    re.I,
)
_SPEECH_ASKS_ROOM = re.compile(
    r"\b(?:leave|exit|quit|disconnect)(?:\s+\w+){0,4}\s+(?:this\s+|the\s+|my\s+)?(?:lobby|room|server|match|game)\b|"
    r"\b(?:leave|exit)\s+(?:this|here)\b|"
    r"^(?:leave|exit|disconnect)(?:\s+please)?\W*$|"
    r"\b(?:disconnect(?:\s+me)?|go offline|rejoin)\b|"
    r"\b(?:private room|go private|make (?:it|this) private|join a private)\b|"
    r"\b(?:public lobby|public room|go public|new lobby|another lobby|next lobby|"
    r"different lobby|hop(?:\s+to)?(?:\s+a)?(?:\s+new)?\s+lobby|lobby hop|"
    r"join a (?:new\s+)?(?:private|public|lobby)|find a (?:new\s+)?lobby)\b",
    re.I,
)
_SPEECH_ASKS_TIME = re.compile(
    r"\b(?:make it|set|flip|turn(?:\s+it)?(?:\s+on)?|change(?:\s+it)?(?:\s+to)?|go|switch(?:\s+to)?)\s+"
    r"(?:to\s+)?(?:a\s+)?(?:day|night|evening|dawn|dusk|sunrise|sunset|noon|midnight|normal)\b|"
    r"\b(?:day|night|evening|dawn)(?:\s+time)?\s+(?:on|please|mode)\b|"
    r"\b(?:nighttime|daytime)\b|"
    r"\btime\s+(?:of\s+day\s+)?(?:to\s+)?(?:day|night|evening|dawn|dusk|normal)\b|"
    r"\b(?:set(?:\s+the)?|reset|default|normal)\s+time\b|"
    r"^(?:day|night|evening|dawn|dusk|sunrise|sunset)(?:\s+time)?\W*$",
    re.I,
)
_SPEECH_ASKS_WEATHER = re.compile(
    r"\b(?:make it|set|start|flip|turn(?:\s+it)?)\s+(?:to\s+)?(?:a\s+)?(?:rain|raining|sunny|clear)\b|"
    r"\b(?:make it rain|start raining|stop(?:\s+the)?\s+rain|stop raining)\b|"
    r"\b(?:clear|sunny|normal)\s+weather\b|"
    r"\bweather\s+(?:to\s+)?(?:rain|clear|sunny|normal)\b|"
    r"^(?:rain|raining|sunny)\W*$",
    re.I,
)
_SPEECH_ASKS_TRYON = re.compile(r"\btry(?:ing)?\s+on\b", re.I)
_SPEECH_ASKS_TRYON_CLEAR = re.compile(
    r"\b(?:stop trying\s+on|take off the (?:preview|try[- ]?on)|clear (?:the )?(?:try[- ]?on|preview))\b",
    re.I,
)
_SPEECH_ASKS_WEAR = re.compile(
    r"\b(?:wear|equip|unequip)\b|"
    r"\bput on\b|"
    r"\b(?:take off|remove)\s+(?:my|this|the)\b|"
    r"\b(?:change|switch)\s+my\s+(?:hat|shirt|face|badge|fur|cosmetic)s?\b",
    re.I,
)
_SPEECH_ASKS_OUTFIT = re.compile(
    r"\b(?:next|previous|prev|last|other)\s+(?:outfit|look|fit)\b|"
    r"\b(?:switch|change|swap)\s+(?:my\s+)?(?:outfit|look|fit)\b|"
    r"\b(?:outfit|look|fit)\s+(?:slot\s+)?\d{1,2}\b|"
    r"\bwear\s+(?:my\s+)?(?:saved\s+)?outfit\b|"
    r"^(?:outfits?)(?:\s+please)?\W*$",
    re.I,
)
_SPEECH_ASKS_COLOR = re.compile(
    r"\b(?:dye|paint me|paint my|colou?r me|recolou?r)\b|"
    r"\b(?:make me|turn me|paint me|dye me)\s+(?:a\s+|an\s+)?" + _SPEECH_COLOR_NAME_ALT + r"\b|"
    r"\b(?:change|set|switch)\s+my\s+(?:colou?r|fur|skin)\b|"
    r"\b(?:change|set|switch)\s+(?:my\s+)?colou?r\s+to\b",
    re.I,
)


def _speech_search(pattern, text):
    text = text or ""
    for m in pattern.finditer(text):
        before = text[max(0, m.start() - 24):m.start()]
        if re.search(r"\b(?:don'?t|do not|never|not)\s+$", before, re.I):
            continue
        return m
    return None


def speech_asks_travel(text: str) -> bool:
    return _speech_search(_SPEECH_ASKS_TRAVEL, text) is not None


def speech_asks_room(text: str) -> bool:
    return _speech_search(_SPEECH_ASKS_ROOM, text) is not None


def speech_asks_time(text: str) -> bool:
    return _speech_search(_SPEECH_ASKS_TIME, text) is not None


def speech_asks_weather(text: str) -> bool:
    return _speech_search(_SPEECH_ASKS_WEATHER, text) is not None


def speech_asks_tryon(text: str) -> bool:
    return _speech_search(_SPEECH_ASKS_TRYON, text) is not None


def speech_asks_wear(text: str) -> bool:
    return _speech_search(_SPEECH_ASKS_WEAR, text) is not None


def speech_asks_outfit(text: str) -> bool:
    return _speech_search(_SPEECH_ASKS_OUTFIT, text) is not None


def speech_asks_color(text: str) -> bool:
    return _speech_search(_SPEECH_ASKS_COLOR, text) is not None


def _speech_clean_words(val: str, max_words: int = 4) -> str:
    text = re.sub(r"[^a-z0-9\s-]+", "", (val or "").lower())
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    words = text.split()
    if len(words) > max_words:
        text = " ".join(words[:max_words])
    return text[:40].strip()


def _speech_clean_outfit(val: str) -> str:
    text = (val or "").strip().lower()
    if text in {"next", "previous", "prev", "last"}:
        return "previous" if text in {"previous", "prev", "last"} else "next"
    if re.fullmatch(r"\d{1,2}", text):
        n = int(text)
        if 1 <= n <= 20:
            return str(n)
        return ""
    return _speech_clean_words(text, 4)


def _speech_clean_color(val: str) -> str:
    text = (val or "").strip().lower()
    if not text:
        return ""
    hexm = re.fullmatch(r"#?([0-9a-f]{3}|[0-9a-f]{6})", text)
    if hexm:
        return "#" + hexm.group(1)
    nums = re.findall(r"\d+(?:\.\d+)?", text)
    if len(nums) == 3:
        return " ".join(nums[:3])
    cleaned = _speech_clean_words(text, 3)
    words = cleaned.split()
    if not words:
        return ""
    name = words[-1]
    if name not in SPEECH_COLOR_NAMES:
        return ""
    if len(words) == 1:
        return name
    if len(words) == 2 and words[0] in SPEECH_COLOR_MODIFIERS:
        return words[0] + " " + name
    return name


def _speech_clean_slot(val: str) -> str:
    cleaned = _speech_clean_words(val, 1)
    if cleaned == "arm":
        cleaned = "arms"
    if cleaned in SPEECH_WEAR_SLOTS:
        return cleaned
    return ""


def _speech_infer_time(text: str) -> str:
    t = (text or "").lower()
    if re.search(r"\b(?:dawn|sunrise)\b", t):
        return "dawn"
    if re.search(r"\b(?:evening|sunset|dusk)\b", t):
        return "evening"
    if re.search(r"\b(?:night|nighttime|midnight)\b", t):
        return "night"
    if re.search(r"\b(?:day|daytime|noon)\b", t):
        return "day"
    if re.search(r"\b(?:normal|reset|default)\b", t):
        return "normal"
    return ""


def _speech_infer_weather(text: str) -> str:
    t = (text or "").lower()
    if re.search(r"\b(?:stop(?:\s+the)?\s+rain|stop raining|clear|sunny)\b", t):
        return "clear"
    if re.search(r"\b(?:rain|raining)\b", t):
        return "rain"
    if re.search(r"\b(?:normal|reset|default)\b", t):
        return "normal"
    return ""


def _speech_infer_travel(text: str) -> str:
    t = text or ""
    dest = ""
    m = re.search(
        r"\b(?:take me|send me|bring me|warp me|teleport me|port me|take us|send us|bring us)\s+"
        r"(?:to\s+|into\s+|over to\s+)?(?:the\s+)?(?:map\s+)?(.+)$",
        t,
        re.I,
    )
    if not m:
        m = re.search(
            r"\b(?:go|head|warp|teleport|travel|port)\s+(?:to\s+|into\s+|over to\s+)?"
            r"(?:the\s+)?(?:map\s+)?(.+)$",
            t,
            re.I,
        )
    if not m:
        m = re.search(r"\b(?:switch|change|move)\s+(?:to|into)\s+(?:the\s+)?(.+)$", t, re.I)
    if not m:
        m = re.search(r"\bmap\s+(?:called\s+|to\s+)?(.+)$", t, re.I)
    if m:
        dest = m.group(1)
    else:
        m = re.search(r"^(?:go\s+)?(?:to\s+)?(" + _SPEECH_MAP_ALT + r")(?:\s+please)?\W*$", t, re.I)
        if m:
            dest = m.group(1)
    cleaned = _speech_clean_words(dest, 6)
    words = [w for w in cleaned.split() if w not in {"the", "a", "an", "to", "into", "please", "now", "map", "called", "there", "here"}]
    if not words or words[0] in _SPEECH_NOT_MAPS:
        return ""
    return " ".join(words)[:40]


def _speech_infer_room(text: str) -> str:
    t = text or ""
    if _speech_search(re.compile(r"\brejoin\b|\bjoin back\b", re.I), t):
        return "rejoin"
    if _speech_search(re.compile(r"\b(?:leave|exit|quit|disconnect|go offline)\b", re.I), t):
        return "leave"
    if _speech_search(re.compile(r"\bprivate\b", re.I), t):
        return "private"
    if _speech_search(re.compile(
        r"\b(?:public|new lobby|another lobby|next lobby|different lobby|hop|lobby hop|find a (?:new\s+)?lobby)\b",
        re.I,
    ), t):
        return "public"
    return ""


def _speech_infer_tryon(text: str) -> str:
    m = re.search(r"\btry(?:ing)?\s+on\s+(?:a\s+|an\s+|the\s+|my\s+|this\s+)?(.+)$", text or "", re.I)
    if not m:
        return ""
    return _speech_clean_words(m.group(1), 4)


def _speech_infer_wear(text: str) -> str:
    m = re.search(r"\b(?:wear|equip|put on)\s+(?:a\s+|an\s+|the\s+|my\s+|this\s+)?(.+)$", text or "", re.I)
    if not m:
        return ""
    return _speech_clean_words(m.group(1), 4)


def _speech_infer_outfit(text: str) -> str:
    t = text or ""
    if re.search(r"\b(?:previous|prev|last)\b", t, re.I):
        return "previous"
    if re.search(r"\b(?:next|other)\b", t, re.I) or re.search(r"\b(?:switch|change|swap)\s+(?:my\s+)?(?:outfit|look|fit)\b", t, re.I):
        return "next"
    m = re.search(r"\b(?:outfit|look|fit)\s+(?:slot\s+)?(\d{1,2})\b", t, re.I)
    if m:
        return _speech_clean_outfit(m.group(1))
    return ""


def _speech_infer_color(text: str) -> str:
    t = text or ""
    m = re.search(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})", t)
    if m:
        return _speech_clean_color(m.group(0))
    m = re.search(r"\b(\d{1,3})\s+(\d{1,3})\s+(\d{1,3})\b", t)
    if m:
        return _speech_clean_color(" ".join(m.groups()))
    m = re.search(_SPEECH_COLOR_NAME_ALT, t, re.I)
    if m:
        return _speech_clean_color(m.group(0))
    return ""


def infer_speech_actions(user_text: str) -> List[dict]:
    """Read common game commands from the player's own words when the model forgets ACTIONS."""
    text = user_text or ""
    if re.search(r"\b(?:don'?t|do not|never)\b", text, re.I):
        return []
    out: List[dict] = []
    if speech_asks_time(text):
        val = _speech_infer_time(text)
        if val:
            out.append({"type": "time", "value": val})
    if speech_asks_weather(text):
        val = _speech_infer_weather(text)
        if val:
            out.append({"type": "weather", "value": val})
    if _speech_search(_SPEECH_ASKS_TRYON_CLEAR, text):
        out.append({"type": "tryon_clear", "value": ""})
    elif speech_asks_tryon(text):
        val = _speech_infer_tryon(text)
        if val:
            out.append({"type": "tryon", "value": val})
    if speech_asks_wear(text):
        if re.search(r"\b(?:take off|remove|unequip)\b", text, re.I):
            slot = ""
            m = re.search(r"\b(?:take off|remove|unequip)\s+(?:my\s+|the\s+|this\s+)?(.+)$", text, re.I)
            if m:
                slot = _speech_clean_slot(m.group(1))
            out.append({"type": "wear_clear", "value": slot})
        else:
            val = _speech_infer_wear(text)
            if val:
                out.append({"type": "wear", "value": val})
    if speech_asks_outfit(text):
        val = _speech_infer_outfit(text)
        if val:
            out.append({"type": "outfit", "value": val})
    if speech_asks_color(text):
        val = _speech_infer_color(text)
        if val:
            out.append({"type": "color", "value": val})
    if speech_asks_travel(text):
        val = _speech_infer_travel(text)
        if val:
            out.append({"type": "travel", "value": val})
    if speech_asks_room(text):
        val = _speech_infer_room(text)
        if val:
            out.append({"type": "room", "value": val})
    return out


def sanitize_speech_actions(items, user_text: str = "") -> List[dict]:
    """Whitelist in-game actions. Travel, room, wear, outfit, and color only survive when the player's own words asked for them."""
    if not isinstance(items, list):
        return []
    out: List[dict] = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or len(out) >= SPEECH_MAX_ACTIONS:
            continue
        typ = str(item.get("type") or "").strip().lower()
        raw_val = item.get("value")
        val = str(raw_val if raw_val is not None else "").strip().lower()
        rec = None
        if typ == "time" and val in SPEECH_TIME_VALUES:
            rec = {"type": typ, "value": val}
        elif typ == "weather" and val in SPEECH_WEATHER_VALUES:
            rec = {"type": typ, "value": val}
        elif typ == "room" and val in SPEECH_ROOM_VALUES:
            if speech_asks_room(user_text):
                rec = {"type": typ, "value": val}
        elif typ == "tryon":
            cleaned = _speech_clean_words(str(raw_val if raw_val is not None else ""))
            if cleaned:
                rec = {"type": typ, "value": cleaned}
        elif typ == "tryon_clear":
            rec = {"type": typ, "value": ""}
        elif typ == "travel":
            if speech_asks_travel(user_text):
                cleaned = _speech_clean_words(str(raw_val if raw_val is not None else ""), 6)
                if cleaned:
                    rec = {"type": typ, "value": cleaned}
        elif typ == "wear":
            if speech_asks_wear(user_text):
                cleaned = _speech_clean_words(str(raw_val if raw_val is not None else ""))
                if cleaned:
                    rec = {"type": typ, "value": cleaned}
        elif typ == "wear_clear":
            if speech_asks_wear(user_text):
                slot = _speech_clean_slot(str(raw_val if raw_val is not None else ""))
                rec = {"type": typ, "value": slot}
        elif typ == "outfit":
            if speech_asks_outfit(user_text):
                cleaned = _speech_clean_outfit(str(raw_val if raw_val is not None else ""))
                if cleaned:
                    rec = {"type": typ, "value": cleaned}
        elif typ == "color":
            if speech_asks_color(user_text):
                cleaned = _speech_clean_color(str(raw_val if raw_val is not None else ""))
                if cleaned:
                    rec = {"type": typ, "value": cleaned}
        if not rec:
            continue
        key = (rec["type"], rec["value"])
        if key in seen:
            continue
        seen.add(key)
        out.append(rec)
    return out


def _merge_speech_actions(model_items, user_text: str) -> List[dict]:
    inferred = sanitize_speech_actions(infer_speech_actions(user_text), user_text)
    modeled = sanitize_speech_actions(model_items, user_text)
    by_type = {item["type"]: item for item in modeled}
    for item in inferred:
        by_type[item["type"]] = item
    if "wear" in by_type:
        by_type.pop("tryon", None)
    if "wear_clear" in by_type:
        by_type.pop("tryon_clear", None)
    order = ["time", "weather", "tryon", "tryon_clear", "wear", "wear_clear", "outfit", "color", "travel", "room"]
    out = [by_type[key] for key in order if key in by_type]
    return out[:SPEECH_MAX_ACTIONS]


def _parse_actions_json(blob: str):
    blob = (blob or "").lstrip()
    if not blob:
        return None
    try:
        obj, _end = json.JSONDecoder().raw_decode(blob)
    except Exception:
        return None
    if isinstance(obj, dict):
        return [obj]
    if isinstance(obj, list):
        return obj
    return None


def format_speech_game_context(game) -> str:
    """Short lobby snapshot for the speech model. Names and counts only, never positions."""
    if not isinstance(game, dict):
        return ""
    parts: List[str] = []
    if "in_room" in game:
        parts.append("in a room" if game.get("in_room") else "not in a room")
    for key, label in (("map", "map"), ("zone", "zone"), ("mode", "mode")):
        text = re.sub(r"[^a-zA-Z0-9 _-]+", "", str(game.get(key) or ""))[:40].strip()
        if text:
            parts.append(f"{label} {text}")
    if "player_count" in game:
        try:
            n = int(game.get("player_count"))
            if 0 <= n <= 100:
                parts.append(f"{n} players")
        except (TypeError, ValueError):
            pass

    def _clean_player_name(val) -> str:
        return re.sub(r"[^a-zA-Z0-9 _*\-]+", "", str(val or ""))[:32].strip()

    def _clean_mod_list(val) -> List[str]:
        if not isinstance(val, list):
            if val is None or val == "":
                return []
            val = [val]
        cleaned: List[str] = []
        seen = set()
        for mod in val[:8]:
            item = re.sub(r"[^a-zA-Z0-9 _\-]+", "", str(mod))[:24].strip()
            key = item.lower()
            if item and key not in seen:
                seen.add(key)
                cleaned.append(item)
        return cleaned

    names = game.get("players")
    cleaned_names: List[str] = []
    mods_from_players = {}
    if isinstance(names, list):
        for entry in names[:10]:
            if isinstance(entry, dict):
                item = _clean_player_name(entry.get("name") or entry.get("player") or "")
                if item:
                    cleaned_names.append(item)
                    labels = _clean_mod_list(entry.get("mods") if "mods" in entry else entry.get("mod"))
                    if labels:
                        mods_from_players[item] = labels
            else:
                item = _clean_player_name(entry)
                if item:
                    cleaned_names.append(item)
        if cleaned_names:
            parts.append("players " + ", ".join(cleaned_names))

    mods_map = {}
    raw_mods = game.get("mods")
    if isinstance(raw_mods, dict):
        for raw_name, raw_list in list(raw_mods.items())[:10]:
            name = _clean_player_name(raw_name)
            if name:
                mods_map[name] = _clean_mod_list(raw_list)
    elif isinstance(raw_mods, list):
        for entry in raw_mods[:10]:
            if not isinstance(entry, dict):
                continue
            name = _clean_player_name(entry.get("name") or entry.get("player") or "")
            if name:
                mods_map[name] = _clean_mod_list(entry.get("mods") if "mods" in entry else entry.get("mod"))
    for name, labels in mods_from_players.items():
        if name not in mods_map:
            mods_map[name] = labels
        elif labels and not mods_map[name]:
            mods_map[name] = labels
    if mods_map:
        bits = []
        for name, labels in list(mods_map.items())[:10]:
            bits.append(f"{name} ({', '.join(labels) if labels else 'none'})")
        if bits:
            parts.append("apparent mods " + "; ".join(bits))

    if "lava_count" in game:
        try:
            n = int(game.get("lava_count"))
            if 0 <= n <= 100:
                parts.append(f"{n} lava")
        except (TypeError, ValueError):
            pass
    return ", ".join(parts)


def parse_speech_output(raw: str, user_text: str = "") -> Tuple[str, List[dict]]:
    """Split spoken text from a trailing ACTIONS line or a {say, actions} object."""
    raw = raw or ""
    stripped = raw.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            obj = json.loads(stripped)
        except Exception:
            obj = None
        if isinstance(obj, dict) and ("say" in obj or "actions" in obj):
            spoken = str(obj.get("say") or "")
            return spoken, _merge_speech_actions(obj.get("actions"), user_text)
    matches = list(re.finditer(r"(?is)ACTIONS:\s*", raw))
    if matches:
        mark = matches[-1]
        items = _parse_actions_json(raw[mark.end():])
        if items is not None:
            return raw[:mark.start()], _merge_speech_actions(items, user_text)
    return raw, _merge_speech_actions([], user_text)


def describe_image_for_speech(data_url: str) -> str:
    saved_stream = STREAM_CONV.set(0)
    try:
        raw = call_llm_with_failover(
            VISION_MODEL,
            [{"role": "user", "content": [
                {"type": "text", "text": SPEECH_VISION_PROMPT},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]}],
            0.1,
            SPEECH_VISION_MAX_TOKENS,
            True,
        ) or ""
        return format_speech_reply(raw)
    finally:
        STREAM_CONV.reset(saved_stream)


def speech_video_frame_urls(data: bytes, mime: str) -> List[str]:
    """Extract up to SPEECH_VIDEO_FRAMES JPEGs. Empty if ffmpeg is missing or fails."""
    if not data:
        return []
    frames: List[str] = []
    with tempfile.TemporaryDirectory(prefix="speechvid_") as tmp:
        subtype = (mime or "video/mp4").split("/", 1)[-1].lower()
        ext = ".webm" if "webm" in subtype else (".mov" if ("quicktime" in subtype or subtype == "mov") else ".mp4")
        src = os.path.join(tmp, "clip" + ext)
        with open(src, "wb") as fh:
            fh.write(data)
        out_pat = os.path.join(tmp, "frame_%03d.jpg")
        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", src,
            "-vf", "fps=1",
            "-frames:v", str(SPEECH_VIDEO_FRAMES),
            "-q:v", "5",
            out_pat,
        ]
        try:
            subprocess.run(cmd, check=True, timeout=20, capture_output=True)
        except Exception as e:
            print(f"[speech] ffmpeg {type(e).__name__}: {_cap(e, 160)}", flush=True)
            return []
        names = sorted(fn for fn in os.listdir(tmp) if fn.startswith("frame_") and fn.endswith(".jpg"))
        for fn in names[:SPEECH_VIDEO_FRAMES]:
            raw = open(os.path.join(tmp, fn), "rb").read()
            if raw:
                frames.append("data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii"))
    return frames


def speech_media_content_parts(image_data_url: Optional[str], video_data_url: Optional[str]) -> List[dict]:
    parts: List[dict] = []
    if video_data_url:
        data, mime = b"", ""
        try:
            data, mime, _fname = decode_data_video(video_data_url)
        except Exception:
            data, mime = b"", (video_data_url.split(";", 1)[0][5:] if video_data_url.startswith("data:video/") else "video/mp4")
        urls = speech_video_frame_urls(data, mime) if data else []
        if urls:
            for url in urls:
                parts.append({"type": "image_url", "image_url": {"url": url}})
        elif video_data_url:
            parts.append({"type": "video_url", "video_url": {"url": video_data_url}})
    if image_data_url and not parts:
        parts.append({"type": "image_url", "image_url": {"url": image_data_url}})
    return parts


def inspect_media_for_speech(user_text: str, image_data_url: Optional[str], video_data_url: Optional[str]) -> str:
    """1.2 inspects a clip or screenshot. No forensic write-up and no web search."""
    parts = speech_media_content_parts(image_data_url, video_data_url)
    if not parts:
        return ""
    asked = (user_text or "").strip()
    text = SPEECH_INSPECT_PROMPT
    if asked:
        text += " The player asked: " + asked
    messages = [{"role": "user", "content": [{"type": "text", "text": text}] + parts}]
    saved_route = OR12_ROUTE_MODEL.set(OPENROUTER_MODEL_12_MID or "")
    saved_stream = STREAM_CONV.set(0)
    try:
        effort = cap_free_12_reasoning("medium", "standard")
        for model_id in openrouter_12_chain():
            try:
                raw = call_openrouter(messages, 0.2, SPEECH_INSPECT_MAX_TOKENS, effort, model=model_id) or ""
            except Exception as e:
                print(f"[speech] inspect {model_id} {type(e).__name__}: {_cap(e, 160)}", flush=True)
                raw = ""
            if (raw or "").strip():
                return format_speech_reply(raw)
    finally:
        OR12_ROUTE_MODEL.reset(saved_route)
        STREAM_CONV.reset(saved_stream)
    return ""


def call_speech_text_model(messages: List[dict]) -> str:
    """Free OpenRouter speaker with reasoning off. Groq 120B is only a last resort for availability."""
    saved_stream = STREAM_CONV.set(0)
    try:
        for model_id in (SPEECH_TEXT_MODEL, SPEECH_TEXT_MODEL_FALLBACK):
            model_id = (model_id or "").strip()
            if not model_id:
                continue
            try:
                raw = call_openrouter(messages, SPEECH_TEMPERATURE, SPEECH_MAX_TOKENS, None, model=model_id, exclude_reasoning=True) or ""
            except Exception as e:
                print(f"[speech] text {model_id} {type(e).__name__}: {_cap(e, 160)}", flush=True)
                raw = ""
            if (raw or "").strip():
                return raw
        saved_tier = STRICT_TIER.set("1.1")
        saved_or = USE_OPENROUTER.set(False)
        saved_hold = HOLD_PRIMARY.set(True)
        try:
            try:
                return call_llm_with_failover(MODEL_PAID, messages, SPEECH_TEMPERATURE, SPEECH_MAX_TOKENS, False, "low") or ""
            except DaedalusBusy:
                return ""
        finally:
            STRICT_TIER.reset(saved_tier)
            USE_OPENROUTER.reset(saved_or)
            HOLD_PRIMARY.reset(saved_hold)
    finally:
        STREAM_CONV.reset(saved_stream)


def normalize_speech_voice(raw: Optional[str] = None) -> str:
    name = (raw or "").strip().lower()
    if name in SPEECH_VOICE_CHOICES:
        return name
    return SPEECH_TTS_VOICE


def normalize_speech_speed(raw) -> Optional[float]:
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if 0.7 <= val <= 1.4:
        return round(val, 2)
    return None


def wrap_pcm_as_wav(pcm: bytes, sample_rate: int = 44100, channels: int = 1, sample_width: int = 2) -> bytes:
    """Wrap headerless PCM16 so the browser can play it as a normal sound file."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(sample_width)
        out.setframerate(sample_rate)
        out.writeframes(pcm)
    return buf.getvalue()


def browser_playable_audio(data: bytes, fmt: str, ctype: str) -> Tuple[str, bytes]:
    if not data:
        return ctype or "audio/mpeg", data
    if data[:4] == b"RIFF":
        return "audio/wav", data
    if data[:3] == b"ID3" or data[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mpeg", data
    kind = (ctype or "").lower()
    if fmt == "pcm" or "pcm" in kind or kind in ("audio/l16", "audio/basic"):
        return "audio/wav", wrap_pcm_as_wav(data)
    return ctype or "audio/mpeg", data


def synthesize_speech_audio(text: str, voice: Optional[str] = None, speed=None) -> str:
    """Return a data URL for spoken audio, or empty if TTS fails. A TTS miss must not fail the turn."""
    spoken = format_speech_reply(text) or ""
    if not spoken:
        return ""
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        return ""
    headers = {
        "Authorization": f"Bearer {key}",
        "HTTP-Referer": os.getenv("APP_URL") or "https://astrovect.online",
        "X-Title": "Daedalus by AstroVectAI",
        "Content-Type": "application/json",
    }
    voices = []
    for candidate in (normalize_speech_voice(voice), SPEECH_TTS_VOICE):
        if candidate and candidate not in voices:
            voices.append(candidate)
    chosen_speed = speed if isinstance(speed, (int, float)) else normalize_speech_speed(speed)
    for chosen_voice in voices:
        for model_id in (SPEECH_TTS_MODEL, SPEECH_TTS_FALLBACK):
            model_id = (model_id or "").strip()
            if not model_id:
                continue
            for fmt in ("pcm", "mp3", "wav"):
                body = {"model": model_id, "input": spoken[:5000], "voice": chosen_voice, "response_format": fmt}
                attempts = []
                if chosen_speed is not None and abs(float(chosen_speed) - 1.0) > 0.01:
                    with_speed = dict(body)
                    with_speed["speed"] = float(chosen_speed)
                    attempts.append(with_speed)
                attempts.append(body)
                request_failed = False
                for attempt in attempts:
                    try:
                        response = httpx.post(OPENROUTER_TTS_URL, json=attempt, timeout=httpx.Timeout(30.0, connect=5.0), headers=headers)
                    except Exception as e:
                        print(f"[speech] tts {type(e).__name__} on {model_id}", flush=True)
                        request_failed = True
                        break
                    if response.status_code != 200 or not response.content:
                        err = (response.text or "").replace("\n", " ")[:160]
                        print(f"[speech] tts status {response.status_code} on {model_id} fmt={fmt} {err}", flush=True)
                        continue
                    ctype = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                    if ctype.startswith("application/json"):
                        err = (response.text or "").replace("\n", " ")[:160]
                        print(f"[speech] tts json on {model_id} fmt={fmt} {err}", flush=True)
                        continue
                    if not ctype.startswith("audio/"):
                        ctype = "audio/mpeg" if fmt == "mp3" else ("audio/wav" if fmt == "wav" else "audio/pcm")
                    ctype, raw = browser_playable_audio(response.content, fmt, ctype)
                    return f"data:{ctype};base64," + base64.b64encode(raw).decode("ascii")
                if request_failed:
                    break
    return ""


async def maybe_attach_spoken_audio(payload: dict, speak=None, voice=None, speed=None) -> dict:
    """When Talk asks for audio, speak a successful reply without changing the chat path."""
    if not isinstance(payload, dict) or not _form_flag(speak):
        return payload
    if payload.get("audio") or payload.get("error") or payload.get("mcp_confirm"):
        return payload
    reply = (payload.get("reply") or "").strip()
    if not reply:
        return payload
    try:
        audio = (await asyncio.to_thread(synthesize_speech_audio, reply, voice, speed) or "").strip()
    except Exception as e:
        print(f"[speech] tts {type(e).__name__}: {_cap(e, 160)}", flush=True)
        audio = ""
    if audio:
        payload["audio"] = audio
    return payload


def build_speech_messages(db: Session, user: User, conv: Conversation, vision_note: str = "") -> List[dict]:
    rows = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.desc()).limit(SPEECH_HISTORY_LIMIT).all()
    rows = list(reversed(rows))
    msgs: List[dict] = [{"role": "system", "content": SPEECH_SYSTEM_PROMPT}]
    for m in rows:
        content = strip_hidden_ctx_for_ui(strip_message_thumb(m.content or ""))
        if m.role == "assistant":
            content = format_speech_reply(content)
        content = (content or "").strip()[:1500]
        if content:
            msgs.append({"role": m.role, "content": content})
    if vision_note:
        msgs.append({"role": "system", "content": "What you can see right now: " + vision_note})
    game_note = SPEECH_GAME_CONTEXT.get()
    if game_note:
        msgs.append({"role": "system", "content": "The game right now (answer from this; you never know where players are): " + game_note + "."})
    return msgs


async def finish_speech_turn(
    db: Session,
    user: User,
    conv: Conversation,
    user_text: str,
    image_data_url: Optional[str],
    charged: int,
    t_start: float,
    video_data_url: Optional[str] = None,
    speech_voice: Optional[str] = None,
    speech_speed: Optional[str] = None,
):
    """Spoken path: 1.2 inspects a clip when present, a free text model writes the line, then TTS speaks it."""
    vision_note = ""
    if image_data_url or video_data_url:
        try:
            vision_note = (await asyncio.to_thread(inspect_media_for_speech, user_text, image_data_url, video_data_url) or "").strip()
        except Exception as e:
            print(f"[speech] inspect {type(e).__name__}: {_cap(e, 160)}", flush=True)
            vision_note = ""
        if not vision_note and image_data_url:
            try:
                vision_note = (await asyncio.to_thread(describe_image_for_speech, image_data_url) or "").strip()
            except Exception as e:
                print(f"[speech] vision {type(e).__name__}: {_cap(e, 160)}", flush=True)
                vision_note = ""
    messages = build_speech_messages(db, user, conv, vision_note)
    spoken_q = (user_text or "").strip()
    if spoken_q and not any(m.get("role") == "user" and (m.get("content") or "").strip() for m in messages):
        messages.append({"role": "user", "content": spoken_q})
    saved_stream = STREAM_CONV.set(0)
    raw = ""
    try:
        try:
            raw = await asyncio.to_thread(call_speech_text_model, messages)
        except DaedalusBusy:
            raw = ""
        except Exception as e:
            print(f"[speech] {type(e).__name__}: {_cap(e, 200)}", flush=True)
            raise
    finally:
        STREAM_CONV.reset(saved_stream)
    spoken, actions = parse_speech_output(raw or "", user_text or "")
    final = format_speech_reply(spoken) or SPEECH_BUSY_REPLY
    chat_route_set(conv.id, "daedalus-speech", "Daedalus Speech")
    audio = ""
    if final and final != SPEECH_BUSY_REPLY:
        try:
            audio = (await asyncio.to_thread(synthesize_speech_audio, final, speech_voice, speech_speed) or "").strip()
        except Exception as e:
            print(f"[speech] tts {type(e).__name__}: {_cap(e, 160)}", flush=True)
            audio = ""
    asst = Message(conversation_id=conv.id, role="assistant", content=final)
    db.add(asst)
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(asst)
    print(
        f"[route] conv={conv.id} requested='daedalus-speech' slug=daedalus-speech "
        f"internal=speech-pipeline served=speech badge=Daedalus Speech "
        f"total={round(time.monotonic() - t_start, 2)}s",
        flush=True,
    )
    payload = {
        "reply": final,
        "title": conv.title,
        "model": "Daedalus Speech",
        "model_requested": "daedalus-speech",
        "trace": ["Daedalus Speech"],
        "usage": usage_status(db, user),
        "message_id": asst.id,
        "actions": actions,
    }
    if audio:
        payload["audio"] = audio
    return JSONResponse(payload)


@app.post("/chat")
async def chat(message: str = Form(...), conversation_id: int = Form(...), model: Optional[str] = Form(None), mcp_decision: Optional[str] = Form(None), desktop_app: Optional[str] = Form(None), regenerate: Optional[str] = Form(None), edit_message_id: Optional[str] = Form(None), deep_research: Optional[str] = Form(None), speak: Optional[str] = Form(None), speech_voice: Optional[str] = Form(None), speech_speed: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    chat_slug, gate_err = enforce_model_access(access_plan(user), model)
    if gate_err:
        return JSONResponse({"error": gate_err, "locked_model": normalize_model_slug(model), "allowed_models": list(allowed_models_for_plan(access_plan(user))), "upgrade": MODEL_REQUIRED_PLAN.get(normalize_model_slug(model) or "")}, status_code=403)
    model = chat_slug
    mcp_resume: Optional[Dict[str, Any]] = None
    if mcp_decision:
        pid, _, verdict = mcp_decision.partition(":")
        mcp_resume = MCP_PENDING.pop(pid, None)
        expired = (
            not mcp_resume
            or mcp_resume.get("user_id") != user.id
            or mcp_resume.get("conv_id") != conversation_id
            or time.time() - mcp_resume["created"] > MCP_PENDING_TTL
        )
        coding_kind = bool(mcp_resume and mcp_resume.get("kind") == "coding_launch")
        if expired:
            return JSONResponse({"error": "That confirmation expired. Send your message again."}, status_code=400)
        if coding_kind:
            if not run4.coding_allowed(user):
                return JSONResponse({"error": "Coding providers are included with the Dev plan."}, status_code=403)
        elif not mcp_allowed(user):
            return JSONResponse({"error": "That confirmation expired. Send your message again."}, status_code=400)
        if verdict == "approve":
            mcp_resume["approved"] = mcp_resume["call"]["id"]
        else:
            mcp_resume["denied"] = mcp_resume["call"]["id"]
        message = mcp_resume["user_text"]
    charged = 0
    if mcp_resume is None:
        if not message.strip() and not _form_flag(regenerate):
            return JSONResponse({"error": "Empty message"}, status_code=400)
        if not is_owner(user) and not burst_allowed(f"u:{user.id}"):
            return burst_response()
        ok, charged = usage_charge(db, user, request_cost(user.plan, message))
        if not ok:
            return usage_limit_response(db, user)
    t_start = time.monotonic()
    trace_log: List[str] = []
    allowed_urls: List[str] = extract_urls(message)
    STREAM_CONV.set(conversation_id)
    chat_route_set(conversation_id, model, served_brand(served_version(access_plan(user), model)))
    run4.chat_steps_clear(conversation_id)
    run4.chat_steps_add(conversation_id, "think", "Thinking…")
    chat_status_set(conversation_id, "Thinking…")
    try:
        db.refresh(user)
        conv = get_user_conversation(db, user, conversation_id)
        user_text = message.strip()
        if not user_text:
            return JSONResponse({"error": "Empty message"}, status_code=400)
        everyday = everyday_route(user_text)["everyday"]
        title_task = None

        skip_user_insert = False
        if mcp_resume is None:
            regen = _form_flag(regenerate)
            edit_id = int(edit_message_id) if str(edit_message_id or "").strip().isdigit() else None
            if regen:
                last_ai = db.query(Message).filter(Message.conversation_id == conv.id, Message.role == "assistant").order_by(Message.id.desc()).first()
                if last_ai:
                    db.query(MessageFeedback).filter(MessageFeedback.message_id == last_ai.id).delete(synchronize_session=False)
                    db.delete(last_ai)
                    db.commit()
                if not user_text:
                    last_user = db.query(Message).filter(Message.conversation_id == conv.id, Message.role == "user").order_by(Message.id.desc()).first()
                    user_text = strip_hidden_ctx_for_ui(last_user.content) if last_user else ""
                skip_user_insert = True
            elif edit_id:
                edited = db.query(Message).filter(Message.id == edit_id, Message.conversation_id == conv.id, Message.role == "user").first()
                if not edited:
                    return JSONResponse({"error": "That message could not be edited."}, status_code=404)
                hidden = ""
                raw = edited.content or ""
                if "<!--DAEDALUS_CTX_START-->" in raw:
                    hidden = raw[raw.index("<!--DAEDALUS_CTX_START-->"):]
                edited.content = user_text + (("\n" + hidden) if hidden else "")
                later = db.query(Message).filter(Message.conversation_id == conv.id, Message.id > edited.id).all()
                later_ids = [m.id for m in later]
                if later_ids:
                    db.query(MessageFeedback).filter(MessageFeedback.message_id.in_(later_ids)).delete(synchronize_session=False)
                    db.query(Message).filter(Message.id.in_(later_ids)).delete(synchronize_session=False)
                skip_user_insert = True
            if not skip_user_insert:
                db.add(Message(conversation_id=conv.id, role="user", content=user_text))
            conv.updated_at = datetime.now(timezone.utc); db.commit()
        first_exchange = conversation_title_is_default(conv.title) and not db.query(Message).filter(Message.conversation_id == conv.id, Message.role == "assistant").first()

        if mcp_resume and mcp_resume.get("kind") == "coding_launch":
            pending = run4.pop_launch((mcp_resume.get("call") or {}).get("id") or "", user.id)
            approved = mcp_resume.get("approved") == (mcp_resume.get("call") or {}).get("id")
            if not approved:
                reply = "Cancelled. No coding agent was launched."
            elif not pending:
                reply = "That confirmation expired. Start the launch again."
            else:
                pending["conv_id"] = conv.id
                run4.chat_steps_add(conv.id, "launch", "Launching " + str(pending.get("provider") or "coding provider"))
                try:
                    result = await run4.execute_launch(db, user, pending)
                    reply = run4.launch_status_reply(result)
                    if result.get("pr_url"):
                        run4.chat_steps_add(conv.id, "pr", result["pr_url"])
                except Exception as e:
                    reply = friendly_client_error(str(e), "The coding agent could not be launched.")
            asst = Message(conversation_id=conv.id, role="assistant", content=reply)
            db.add(asst)
            conv.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(asst)
            return JSONResponse({
                "reply": reply, "title": conv.title, "trace": trace_log, "message_id": asst.id,
                "usage": usage_status(db, user), "steps": run4.chat_steps_get(conv.id),
            })

        u_note, c_note = (None, None)
        if mcp_resume is None and memory_is_on(user) and not conversation_is_temporary(conv):
            u_note, c_note = extract_memory_notes_fast(user_text)
        if u_note and u_note not in (user.memory or ""):
            user.memory = (((user.memory or "") + " | " + u_note).strip(" |"))[:3500]; db.commit()
        if c_note and c_note not in (conv.chat_memory or "") and not conversation_is_temporary(conv):
            conv.chat_memory = (((conv.chat_memory or "") + " | " + c_note).strip(" |"))[:4000]; db.commit()

        user_plan = access_plan(user)
        if is_speech_slug(model):
            return await finish_speech_turn(db, user, conv, user_text, None, charged, t_start, speech_voice=speech_voice, speech_speed=speech_speed)
        desktop_flag = _form_flag(desktop_app)
        if mcp_resume is None and not _AGENT_BLOCK.search(user_text) and decide_computer_use(user_text, _prior_computer_use(db, conv.id)):
            conv_id = conv.id
            usage_refund(db, user, charged)
            conv = get_user_conversation(db, user, conv_id)
            return await begin_computer_use_turn(db, user, conv, user_text, desktop_flag, title_task)
        prev_user_row = db.query(Message).filter(Message.conversation_id == conv.id, Message.role == "user").order_by(Message.id.desc()).offset(1).first()
        prev_user_text = strip_hidden_ctx_for_ui(prev_user_row.content) if prev_user_row else None
        stem_mode = is_stem_or_coding_query(user_text) or bool(RUN_REQUEST.search(user_text)) or (bool(prev_user_text) and bool(FOLLOWUP_PATTERNS.match(user_text)) and is_stem_or_coding_query(prev_user_text)) or run5.wants_downloadable_files(user_text)
        if run5.project_has_files(user.id, conv.id) and (run5.requested_source_paths(user_text) or run5._REREAD_ASK.search(user_text or "")):
            stem_mode = True
        complexity = classify_task_complexity(user_text, stem_mode, prev_user_text)
        active_model = coding_model_for_task(user_plan, model, complexity, stem_mode)
        max_out = get_max_tokens_for_task(user_plan, stem_mode, complexity)
        if reply_wants_derivation_and_code(user_text) and user_plan in ("plus", "premium", "dev", "pilot", "commander"):
            max_out = max(max_out, 16384)
        effort = adjust_effort_for_codegen(get_reasoning_effort_for_task(user_plan, complexity), user_text)
        if served_version(user_plan, model) == "1.2":
            max_out = premium_12_max_tokens(max_out, complexity)
        temperature = get_temperature_for_task(user_plan, stem_mode, complexity)
        version = served_version(user_plan, model)
        repair_model = MODEL_FREE if (user_plan or "free").lower() == "free" else (active_model if PAID_CODING_MODEL and active_model == PAID_CODING_MODEL else MODEL_PAID)
        served_models: List[str] = []
        SERVED_MODELS.set(served_models)
        HOLD_PRIMARY.set(version in ("1.1", "1.2"))
        STRICT_TIER.set(version if version in ("1.1", "1.2") else "")
        USE_OPENROUTER.set(version == "1.2")
        messages = build_messages_for_conversation(db, user, conv, complexity, version, desktop_flag)
        caps = run5.request_capabilities(db, user, conv, deep_research=_form_flag(deep_research))
        _route = OPENROUTER_MODEL_12_HEAVY if (complexity == "hard" or caps.get("deep_research_on")) else (OPENROUTER_MODEL_12_MID if complexity == "standard" else "")
        OR12_ROUTE_MODEL.set(_route if version == "1.2" else "")
        ordinary_12 = is_ordinary_12_turn(
            version,
            complexity,
            stem_mode,
            bool(caps.get("deep_research_on") or _form_flag(deep_research)),
            user_text,
            user_plan,
        )
        run5.apply_turn_context(messages, caps)
        turn_kind = run5.classify_turn(user_text)
        if _form_flag(deep_research) and not caps.get("deep_research"):
            return JSONResponse({
                "error": "Deep research is included with Plus, Premium, and Dev.",
                "deep_research_locked": True,
            }, status_code=403)
        if run5.wants_downloadable_files(user_text):
            messages.append({"role": "system", "content": (
                "The user asked for downloadable files in this chat, not a GitHub repository. "
                "Write each requested file in its own named fence, for example ```python main.py ... ```. "
                "Do not call github_create_repo, github_commit_file, or any GitHub write tool unless they "
                "explicitly asked to create or change a GitHub repository."
            )})
        if mcp_resume is None and run5.coding_launch_intent(user_text) and run4.coding_allowed(user):
            spec = run5.resolve_chat_coding_launch(db, user, user_text)
            if spec.get("ok"):
                pend = run4.queue_chat_confirm(user, spec, conv.id, user_text)
                run4.touch_dev_context(db, user, spec.get("repo") or "", spec.get("prompt") or user_text, spec.get("provider") or "")
                reply = (
                    "I'll launch **" + str(pend.get("server") or spec.get("provider"))
                    + "** on **" + str(spec.get("repo"))
                    + "** to open a pull request. Confirm below. Nothing is merged."
                )
                asst = Message(conversation_id=conv.id, role="assistant", content=reply)
                db.add(asst)
                conv.updated_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(asst)
                return JSONResponse({
                    "reply": reply, "mcp_confirm": pend, "title": conv.title, "trace": trace_log,
                    "message_id": asst.id, "usage": usage_status(db, user),
                })
            reply = str(spec.get("error") or "Connect a coding provider in the Dev panel first.")
            asst = Message(conversation_id=conv.id, role="assistant", content=reply)
            db.add(asst)
            conv.updated_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(asst)
            return JSONResponse({"reply": reply, "title": conv.title, "trace": trace_log, "message_id": asst.id, "usage": usage_status(db, user)})
        if everyday:
            messages.append({"role": "system", "content": EVERYDAY_DIRECTIVE})
        if stem_mode and PAID_CODING_MODEL and active_model == PAID_CODING_MODEL:
            STRICT_TIER.set("")
            HOLD_PRIMARY.set(False)
            USE_OPENROUTER.set("gpt-oss" not in PAID_CODING_MODEL.lower())
        lowered_text = user_text.lower()

        fact_lookup = bool(needs_web_lookup(user_text))
        reread_note = run5.reread_prompt(user.id, conv.id, user_text)
        if reread_note:
            messages.append({"role": "system", "content": reread_note})
        if mcp_resume is None and not caps.get("deep_research_on") and turn_kind in ("easy", "search") and not stem_mode:
            fast_msgs = list(messages)
            if turn_kind == "search":
                try:
                    hits = await run4.search_web(news_focus_query(user_text) if _query_is_news(user_text) else search_keywords(user_text), limit=5)
                except Exception:
                    hits = []
                cited_fast = [h for h in (hits or []) if h.get("url")]
                fast_msgs.append({"role": "system", "content": run5.search_results_note(hits)})
                allowed_urls.extend(h.get("url") for h in cited_fast if h.get("url"))
                trace_log.append("Fast Search (" + str(len(cited_fast)) + ")")
            if not fact_lookup:
              try:
                fast_raw = await asyncio.to_thread(call_fast_llm, fast_msgs, 700 if turn_kind == "search" else 400)
              except Exception:
                fast_raw = ""
              if fast_raw and str(fast_raw).strip() and not is_false_refusal(fast_raw) and "```" not in str(fast_raw):
                final = visible_reply(fast_raw, allow_identity_intro=True)
                if first_exchange:
                    await maybe_apply_generated_title(db, conv, user_text, final)
                asst = Message(conversation_id=conv.id, role="assistant", content=final)
                db.add(asst)
                conv.updated_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(asst)
                brand_label = served_brand(version, served_models)
                trace_log.append(brand_label + " · " + str(round(time.monotonic() - t_start, 2)) + "s")
                return JSONResponse(await maybe_attach_spoken_audio({
                    "reply": final, "title": conv.title, "model": brand_label,
                    "model_requested": normalize_model_slug(model), "trace": trace_log,
                    "usage": usage_status(db, user), "message_id": asst.id,
                }, speak, speech_voice, speech_speed))
            if turn_kind == "search" and locals().get("hits") is not None:
                messages.append({"role": "system", "content": run5.search_results_note(hits)})

        pure_build_request = any(p in lowered_text for p in ["build a ", "write a ", "create a ", "make a ", "in a single html", "in python", "simulator", "simulation"]) and not any(w in lowered_text for w in ["news", "latest", "price", "weather", "spacex", "nasa", "arxiv", "fact-check"])
        self_contained = is_self_contained_problem(user_text)
        should_run_rag = should_use_web_tools(
            user_text, complexity, everyday, self_contained, pure_build_request, extra_urls=bool(allowed_urls)
        )
        if turn_kind == "search" and locals().get("hits"):
            should_run_rag = False
        if ordinary_12 and not fact_lookup:
            should_run_rag = False

        async def _opt_math():
            if everyday or not route_math_sandbox(user_text, user_plan):
                return None
            local = local_math_sandbox(user_text)
            if local and local_covers_prompt(user_text, local):
                return _wrap_math_sandbox(local)
            llm = None
            try:
                llm = await asyncio.wait_for(run_deterministic_math_prepass(user_text), timeout=12.0)
            except asyncio.TimeoutError:
                print("[math] prepass timed out", flush=True)
            if llm:
                return llm
            return _wrap_math_sandbox(local) if local else None

        t_pre = time.monotonic()
        if ordinary_12:
            named_repos = []
            sandbox_math, live_telemetry, hf_block = None, None, ""
        else:
            named_repos = named_hub_repo_ids(user_text)
        # Same predicate on every path. Ordinary 1.2 turns skip the heavy prepass above, but the final
        # resource check still reads resource_q. Leaving it unset there raised UnboundLocalError.
        resource_q = (not everyday) and (is_resource_question(user_text) or bool(named_repos)) and complexity != "trivial"
        if not ordinary_12:
            if route_math_sandbox(user_text, user_plan):
                run4.chat_steps_add(conv.id, "math", "Checking math in the sandbox")
            sandbox_math, live_telemetry, hf_block = await asyncio.gather(
                _opt_math(),
                fetch_live_telemetry(user_text, trace_log) if not everyday else asyncio.sleep(0, None),
                hf_catalog(user_text) if resource_q else asyncio.sleep(0, ""),
            )
        if hf_block:
            messages.append({"role": "system", "content": hf_block})
        stage_times = {"prepass": round(time.monotonic() - t_pre, 2)}
        if sandbox_math and effort in ("medium", "high") and "```" not in user_text and not re.search(r"\b(?:code|python|script|simulat|build)\b", lowered_text):
            effort = "low" if version != "1.2" else "medium"  # numbers already verified by the sandbox; 1.2 still reasons through the derivation
        if version == "1.2":
            effort = cap_free_12_reasoning(effort, complexity)

        phys_facts = physics_facts(user_text) if complexity != "trivial" else None
        math_pill = False
        if phys_facts:
            messages.append({"role": "system", "content": phys_facts["note"] + "\nAlso write a short prose explanation (2 to 4 sentences, outside the code) that states the key verified numbers."})
            math_pill = not sandbox_math
        if sandbox_math:
            messages.append({"role": "system", "content": sandbox_math + "\n" + SANDBOX_DERIVATION_NOTE})
            math_pill = verified_math_pill(sandbox_math)
        if math_pill:
            trace_log.append("Verified Math Sandbox")

        if stem_mode and user_plan in ("plus", "premium", "dev", "pilot", "commander"):
            messages.append({"role": "system", "content": STEM_DIRECTIVE})

        if live_telemetry:
            messages.append({"role": "system", "content": live_telemetry + "\nCite each source as a markdown link exactly as given above. Copy each fetched timestamp exactly as given (date YYYY-MM-DD and time with seconds); never reformat or recompute it."})
            allowed_urls.extend(re.findall(r"\]\((https?://[^\s)]+)\)", live_telemetry))
        if re.search(r"\\(?:overset|Longrightarrow|boxed|frac|implies|stackrel)\b|\blatex\b", user_text, flags=re.IGNORECASE):
            asked = [c for c in ("overset", "Longrightarrow", "frac", "boxed", "implies", "stackrel") if "\\" + c in user_text]
            note = "The user asked for LaTeX notation (" + ", ".join("\\" + c for c in asked) + "): the interface renders it, so write those commands; never refuse or say LaTeX is unavailable."
            if "Longrightarrow" in asked or "implies" in asked:
                note += " Put \\Longrightarrow between consecutive derivation steps (at the start of each new step line)."
            if "overset" in asked or "stackrel" in asked:
                note += " Use \\overset{label}{=} only on the one equality the user described; every other equals sign is a plain =."
            if "Longrightarrow" in asked or "implies" in asked:
                note += " Start every derivation line after the first with \\Longrightarrow, so an arrow sits between every pair of consecutive steps."
            messages.append({"role": "system", "content": note})
        if re.search(r"\bnobel\b", user_text, flags=re.IGNORECASE):
            messages.append({"role": "system", "content": "Nobel answers, from the sources: if the prize was awarded in a later year than its prize year (a reserved prize), always state the exact announcement date (day, month, year) from the sources; always give the date (month, year) and place of the laureate's Nobel Lecture when the sources have it; name anyone who accepted on the laureate's behalf with their exact role (for example the German ambassador to Sweden); and keep the banquet speech (read at the banquet) distinct from the Nobel Lecture; give people's full first names when you know them (use a full first name only when a source gives it, and then always use it; never guess one), and call a diplomatic 'Minister' the ambassador to that country (write 'German ambassador to Sweden', not 'German Minister')."})
        messages.append({"role": "system", "content": "Math notation: put a unit after the whole expression, e.g. 12.00(1 - e^{-t/RC}) V, never 12.00 V(1 - exp(...)); write exponentials as e^{...}."}) if re.search(r"\b(?:calculate|compute|derive|prove|solve|find)\b", user_text, flags=re.IGNORECASE) else None
        if re.search(r"\\boxed|\bbox(?:ed)? (?:the |all |both |each |your )?(?:final |exact )?(?:results?|answers?|eigenvalues|identity|values?)", user_text, flags=re.IGNORECASE):
            messages.append({"role": "system", "content": "The user asked for boxed results: write every final result as \\boxed{...}; a boxed identity restates the complete identity (both sides), never just one side; for a proof, box the exact identity the user asked to prove (in the original variable, e.g. n), not the n+1 or k+1 form from the inductive step. Still write the full step-by-step derivation the user asked for; box each requested quantity once (every one of them, even a simple result such as 1) and never repeat the derivation or the boxed block. Box the identity only once, at the conclusion (never box the inductive hypothesis); after an implication arrow (\\Longrightarrow, \\implies) write the next expression directly, never a leading '='."})
        if re.search(r"\bdouble pendulums?\b", lowered_text):
            messages.append({"role": "system", "content": DOUBLE_PENDULUM_NOTE})
        if re.search(r"three\.?js|\bwebgl\b", lowered_text):
            messages.append({"role": "system", "content": THREE_SCENE_NOTE + PHYSICS_SANITY_NOTE + SIM_RUNTIME_NOTE + curve_race_note_for(user_text) + earth_orbit_sim_note(lowered_text)})
        elif re.search(r"\bsimulat|\bcanvas\b", lowered_text) and re.search(r"\bhtml\b|\bcanvas\b", lowered_text) and not re.search(r"\bslider", lowered_text):
            layout = SIM_LAYOUT_FIXED_NOTE if re.search(r"\b\d{3,4}\s*[x×]\s*\d{3,4}\b", lowered_text) else SIM_LAYOUT_NOTE
            if re.search(r"\bdouble pendulums?\b", lowered_text):
                choice = ""
            elif re.search(r"\bpendulum|\bchao", lowered_text):
                choice = SIM_CHOICE_NOTE + " If you do choose a double pendulum:" + DOUBLE_PENDULUM_NOTE
            else:
                choice = SIM_CHOICE_NOTE
            messages.append({"role": "system", "content": SIM_SCENE_NOTE + layout + choice + " " + SIM_HUD_TRAIL_NOTE + PHYSICS_SANITY_NOTE + SIM_RUNTIME_NOTE + curve_race_note_for(user_text) + earth_orbit_sim_note(lowered_text)})
        if re.search(r"\bsimulat|\bcanvas\b|\bhtml\b", lowered_text) and re.search(r"\bslider", lowered_text):
            messages.append({"role": "system", "content": SIM_CONTROLS_NOTE + PHYSICS_SANITY_NOTE + SIM_LAYOUT_NOTE + (PENDULUM_PERIOD_NOTE + PENDULUM_REFERENCE if re.search(r"\bpendulum\b", lowered_text) and not re.search(r"\bdouble pendulums?\b", lowered_text) else "") + (ORBIT_SIM_NOTE if re.search(r"\borbit", lowered_text) and not re.search(r"three\.?js|webgl", lowered_text) else "") + (OSCILLATOR_REFERENCE if re.search(r"\boscillat|\bspring\b", lowered_text) and re.search(r"\bdriv(?:e|en|ing)\b", lowered_text) else "") + SIM_RUNTIME_NOTE + curve_race_note_for(user_text) + earth_orbit_sim_note(lowered_text)})
        if re.search(r"\b(?:derive|derivation|show (?:the |all |every )?(?:steps|derivation|work))\b", lowered_text):
            messages.append({"role": "system", "content": "The user asked for a derivation: show each step from first principles before the numeric results."})
        mcp_used = False
        mcp_out = None
        mcp_conns: List[McpConnection] = []
        if mcp_allowed(user):
            mcp_conns = db.query(McpConnection).filter(McpConnection.user_id == user.id).all()
            if mcp_conns:
                connect_sync_tool_cache(db, user)
                mcp_conns = db.query(McpConnection).filter(McpConnection.user_id == user.id).all()
        if mcp_allowed(user) and not (everyday and mcp_resume is None):
            mcp_out = None
            mcp_state: Optional[Dict[str, Any]] = mcp_resume
            t_mcp = time.monotonic()
            try:
                if mcp_resume is not None:
                    mcp_out = await mcp_run_tool_loop(db, user, mcp_resume, trace_log)
                else:
                    mcp_picked = mcp_select_tools(user_text, mcp_conns) if mcp_conns else []
                    prefetch_results: List[Dict[str, Any]] = []
                    gh_conn = next((c for c in mcp_conns if (c.slug or "") == "github"), None)
                    if gh_conn and github_question(user_text):
                        prefetch_results = await connect_run_github_reads(db, user, user_text, gh_conn)
                        for r in prefetch_results:
                            trace_log.append(f"Connect: {r['server']} · {r['tool']}")
                    app_prefetches = []
                    for slug, tool, args in (
                        ("gmail", "gmail_search", {"q": "newer_than:7d"}),
                        ("calendar", "calendar_list_events", {}),
                        ("drive", "drive_search", {"query": ""}),
                    ):
                        if caps.get(slug) and run5.app_topic(user_text, slug):
                            app_prefetches.append((slug, tool, args))
                    for slug, tool, args in app_prefetches:
                        try:
                            result = await run5.execute_named_tool(db, user, tool, args, user_plan)
                            prefetch_results.append({"server": slug, "tool": tool, "args": args, "out": result.get("out") or ""})
                            trace_log.append("Connect: " + slug + " · " + tool)
                        except Exception:
                            pass
                    rest = [p for p in mcp_picked if p["tool"] not in {r["tool"] for r in prefetch_results}]
                    need_loop = bool(rest) and (
                        github_write_question(user_text) or any(p.get("destructive") for p in rest) or not prefetch_results
                    )
                    if need_loop:
                        mcp_state = {"picked": rest, "model": MODEL_PAID, "round": 0, "results": list(prefetch_results), "queued": [], "user_text": user_text, "conv_id": conv.id,
                                     "convo": [{"role": "system", "content": "You can call the user's connected app tools. Call a tool only when it is needed to answer; otherwise reply with no tool call. Use the fewest calls possible."},
                                               {"role": "user", "content": user_text[:4000]}]}
                        mcp_out = await mcp_run_tool_loop(db, user, mcp_state, trace_log)
                    elif prefetch_results:
                        mcp_out = {"done": True, "results": prefetch_results}
            except Exception as e:
                print(f"[mcp] tool loop failed: {type(e).__name__}: {_cap(e, 160)}")
                if mcp_state and mcp_state.get("results"):
                    mcp_out = {"done": True, "results": mcp_state["results"]}
                else:
                    trace_log.append("Connected Apps Unavailable")
            if mcp_out and not mcp_out["done"]:
                pend = mcp_out["pending"]
                return JSONResponse({"reply": f"Daedalus wants to run **{pend['tool']}** on **{pend['server']}**. This action can change data or send something, so it needs your approval.",
                                     "mcp_confirm": pend, "title": conv.title, "trace": trace_log})
            if mcp_out and mcp_out["results"]:
                messages.append({"role": "system", "content": mcp_results_system_message(mcp_out["results"])})
                mcp_used = True
                should_run_rag = should_run_rag and bool(re.search(r"\b(?:news|latest|search the web|sources?|cite)\b", lowered_text))
            stage_times["mcp"] = round(time.monotonic() - t_mcp, 2)
        gh_fetched = bool(mcp_used and isinstance(mcp_out, dict) and any(
            str(r.get("tool") or "").startswith("github_")
            and (r.get("out") or "").strip()
            and "did not return" not in (r.get("out") or "").lower()
            and "couldn't complete" not in (r.get("out") or "").lower()
            for r in (mcp_out.get("results") or [])
        ))
        gh_note = run5.github_grounding_message(db, user, user_text, gh_fetched)
        if gh_note:
            messages.append({"role": "system", "content": gh_note})
        research_sources: List[Dict[str, Any]] = []
        if caps.get("deep_research_on"):
            if not run5.feature_try_charge(db, user, "dr"):
                return JSONResponse({
                    "error": "You've used today's deep research runs on this plan. Turn the toggle off to send a normal message, or try again tomorrow.",
                    "deep_research_limit": True, "limit_reached": True, "usage": usage_status(db, user),
                }, status_code=429)
            research = await run5.run_deep_research(user_text, conv.id, user_plan)
            research_sources = list(research.get("sources") or [])
            if research.get("context"):
                messages.append({"role": "system", "content": run5.research_system_message(research)})
                allowed_urls.extend(s.get("url") for s in research_sources if s.get("url"))
                should_run_rag = False
                trace_log.append(f"Deep Research ({len(research_sources)} sources)")
            else:
                messages.append({"role": "system", "content": run5.honest_failure("research")})
                trace_log.append("Deep Research Empty")
        wants_run = bool(RUN_REQUEST.search(user_text))
        user_code_run = None
        if wants_run and re.search(r"```", user_text):
            user_code_run = await asyncio.to_thread(execute_python_tests_in_sandbox, "", user_text)
            if user_code_run and user_code_run[0] is not None:
                messages.append({"role": "system", "content": "SERVER EXECUTION RESULT of the user's code (real output, already run by the server; describe this output, never say you cannot run code):\n" + user_code_run[1][-1200:]})
            else:
                prog = await asyncio.to_thread(run_requested_program, "", user_text)
                if prog and prog[1]:
                    messages.append({"role": "system", "content": "SERVER EXECUTION RESULT of the user's program (real output, already run by the server; describe this output, never say you cannot run code):\n" + prog[1][-1200:]})
                else:
                    messages.append({"role": "system", "content": "The user wants the code run: include the complete runnable Python program in one ```python block. Memoized searches (e.g. Collatz chain lengths) must be exact: walk the sequence until reaching a number already in the cache, then assign lengths back along the stored path (cache = {1: 1}; length counts every term), and never cap or skip values. Never say the results are verified or correct; just describe what the program computes. The server executes it and appends the real output; never write output, results or timing numbers yourself."})
        elif wants_run:
            messages.append({"role": "system", "content": "The user wants the code run: include the complete runnable Python program in one ```python block. Memoized searches (e.g. Collatz chain lengths) must be exact: walk the sequence until reaching a number already in the cache, then assign lengths back along the stored path (cache = {1: 1}; length counts every term), and never cap or skip values. Never say the results are verified or correct; just describe what the program computes. The server executes it and appends the real output; never write output, results or timing numbers yourself."})

        if complexity == "hard":
            messages.append({"role": "system", "content": HARD_TASK_CHECK})
        if re.search(r"\blead", lowered_text) and re.search(r"\blag", lowered_text) and re.search(r"\b(?:rlc|capacit|inductive|reactance|ac circuit)", lowered_text):
            messages.append({"role": "system", "content": "Phase convention: φ = arctan((X_L − X_C)/R) is the angle by which the voltage leads the current. If X_C > X_L (φ < 0, capacitive) the CURRENT LEADS the voltage; if X_L > X_C (φ > 0, inductive) the current lags."})

        if should_run_rag and hf_block and not re.search(r"\b(?:news|latest|search the web|cite|citations?|article|paper|benchmark)\b", lowered_text):
            should_run_rag = False  # the live Hub lookup is the source for model questions; encyclopedia pages about the company add nothing
        if should_run_rag and is_pure_arithmetic(user_text):
            should_run_rag = False
        if should_run_rag and sandbox_math and not live_telemetry and not re.search(r"\b(?:cite|sources?|citations?|news|latest|history|paper|arxiv|docs|documentation)\b", lowered_text):
            should_run_rag = False
        if should_run_rag and live_telemetry and not re.search(r"\b(?:news|why|explain|history|compare|analysis|article|opinion|forecast)\b", lowered_text):
            should_run_rag = False
        cited_sources: List[Dict[str, Any]] = [s for s in research_sources if s.get("url")]
        hub_src: List[Dict[str, Any]] = []
        if hf_block or named_repos:
            try:
                hub_src = await asyncio.wait_for(hub_repo_sources(user_text, hf_block), timeout=6.0)
            except asyncio.TimeoutError:
                hub_src = []
        if hub_src:
            cited_sources = list(hub_src)
            allowed_urls.extend(s["url"] for s in hub_src)
            messages.append({"role": "system", "content": "VERIFIED HUGGING FACE HUB SOURCES (fetched live from huggingface.co just now; these are the primary sources for every claim about these repos):\n"
                + "\n".join(f"[{i}] {s['title']} ({s['url']}): {s['snippet']}" for i, s in enumerate(hub_src, 1))
                + "\nUse these details (task, downloads, likes, license, parameters, library) when describing each repo, and cite the matching [k] right after the sentence. "
                "Cite a general web page only for a claim none of these hub sources covers. Never say the sources lack model details when a hub source above lists them."})
            trace_log.append(f"Hub Repo Details ({len(hub_src)})")
        t_rag = time.monotonic()
        if should_run_rag:
            for u in allowed_urls[:2]:
                page = await fetch_webpage_content(u, max_chars=2000)
                if page:
                    messages.append({"role": "system", "content": f"USER PROVIDED LIVE WEBPAGE ({page['url']}):\n{page['content']}"})
                    trace_log.append(f"Crawled URL ({page.get('site', 'web')})")

            queries = generate_smart_search_queries(messages, user_text, user_plan=user_plan)
            news_q = _query_is_news(user_text)
            if news_q:
                focus = news_focus_query(user_text)
                if focus:
                    queries = [focus] + [q for q in queries if q.lower() != focus.lower()]
            max_src = 8 if user_plan in ("premium", "dev", "pilot", "commander") else (6 if user_plan == "plus" else 3)
            if news_q and user_plan in ("plus", "premium", "dev", "pilot", "commander"):
                max_src = max(max_src, 8)
            per_query = 8 if news_q else 4
            crawl_n = 2 if news_q else 1
            run4.chat_steps_add(conv.id, "search", "Gathering sources")
            batches = await asyncio.gather(*(execute_python_rag(q, max_sources=per_query, deep_niche=(user_plan in ("plus", "premium", "dev", "pilot", "commander")), crawl_count=crawl_n) for q in queries[:2]), wiki_entity_sources(user_text), nobel_sources(user_text), run4.agent_research(queries[0], conv.id, user_plan), return_exceptions=True)
            agent_batch = batches[-1]
            batches = [batches[-2], batches[-3]] + list(batches[:-3])
            if isinstance(agent_batch, list):
                batches.append(agent_batch)
            live_sources = filter_live_web_sources(batches, user_text)
            allowed_urls.extend(s["url"] for s in live_sources)
            if live_sources:
                index_msg, cited_sources = live_web_index_payload(live_sources, user_text, hub_src, max_src)
                trace_log.append(f"Synthesized {min(len(live_sources), max_src)} Live Sources")
                messages.append({"role": "system", "content": index_msg})
            elif should_run_rag and not hub_src:
                kind = "news" if "news" in lookup_plan(user_text)["kinds"] else "web"
                messages.append({"role": "system", "content": empty_live_note(kind)})
                trace_log.append("Web Search Empty")

        if should_run_rag:
            stage_times["rag"] = round(time.monotonic() - t_rag, 2)
        chat_status_set(conv.id, "Thinking…")
        is_first_turn = sum(1 for m in messages if m.get("role") in ("user", "assistant")) <= 1
        review_pol = review_policy(user_plan, is_owner(user))
        if version in ("sol", "astra"):
            review_pol["enabled"] = False
        review_task = (not everyday) and bool(stem_mode or pure_build_request or requested_parts(user_text)) and complexity != "trivial"
        checklist: List[str] = []
        if review_pol["enabled"] and review_task:
            checklist, checklist_src = await asyncio.to_thread(build_checklist, user_text, review_pol, review_task)
            directive = checklist_directive(checklist)
            if directive:
                messages.insert(max(0, len(messages) - 1), {"role": "system", "content": directive})
                trace_log.append(f"Requirements Checklist ({len(checklist)})")
                stage_times["checklist"] = checklist_src
        cacheable = is_first_turn and not mcp_used and not live_telemetry and not sandbox_math and not allowed_urls and not any(
            m.get("role") == "system" and str(m.get("content", "")).startswith("LIVE WEB INDEX") for m in messages
        ) and not (user.memory or "").strip() and not (conv.chat_memory or "").strip() and not run5.project_has_files(user.id, conv.id)
        if version in ("sol", "astra") or _form_flag(regenerate) or str(edit_message_id or "").strip():
            cacheable = False
        cache_key = response_cache_key(user_plan, f"{active_model}|{version}", user_text) if cacheable else None
        cached = response_cache_get(cache_key) if cache_key else None
        if cached is not None:
            raw = cached
            trace_log.append("Instant Cache")
        else:
            t_main = time.monotonic()
            if version in ("sol", "astra"):
                block = agent_tokens_block_reason(db, user)
                if block:
                    raise AgentModelError(block, 429)
                raw, agent_use = await asyncio.to_thread(call_openrouter_text, version, messages, temperature, min(max_out, 8192))
                agent_tokens_charge(db, user, agent_use.get("prompt_tokens", 0), agent_use.get("completion_tokens", 0))
                served_models.append("openrouter:" + agent_model_for_version(version))
            else:
                raw, busy_failed = await answer_or_busy_retry(version, active_model, messages, temperature, max_out, effort, conv.id)
                if busy_failed:
                    print(f"[strict] conv={conv.id} no allowed model available", flush=True)
                    log_user_facing_error("/chat", "busy", normalize_model_slug(model) or version)
                    return JSONResponse({"reply": BUSY_MESSAGE, "title": conv.title, "model": f"Daedalus {version}", "model_requested": normalize_model_slug(model),
                                         "trace": ["Busy: no full-size model available"], "usage": usage_status(db, user), "busy": True})
            stage_times["main"] = round(time.monotonic() - t_main, 2)
            prose_len = len(re.sub(r"\\boxed\{[^\n]*\}|\*\*\[[^\n]*?\]\*\*|[\\\s]+", "", raw or ""))
            if version not in ("sol", "astra") and re.search(r"\b(?:derived?|derivation|show (?:your |the )?(?:work|steps)|step[- ]by[- ]step|prove|each derived|explain)\b", lowered_text) and prose_len < 160 and time.monotonic() - t_start < 12.0:
                try:
                    redo = await asyncio.wait_for(asyncio.to_thread(
                        call_llm_with_failover, repair_model,
                        messages + [{"role": "system", "content": "Your previous draft gave only the final answers. Write the complete step-by-step derivation the user asked for, each step on its own line, then box every final result once."}],
                        temperature, max_out, False, "low",
                    ), timeout=max(3.0, 16.0 - (time.monotonic() - t_start)))
                    if redo and len(redo) > len(raw or "") + 150:
                        raw = redo
                        print(f"[retry] derivation conv={conv.id}", flush=True)
                except Exception:
                    pass
        trace_log.append(f"Route: {complexity}")
        def _tool_llm(msgs: List[dict]) -> str:
            return call_llm_with_failover(active_model, msgs, 0.1, min(int(max_out or 1200), 2048), False, "low") or ""
        if ordinary_12:
            tool_follow = {"text": raw}
        else:
            tool_follow = await run5.run_tool_pipeline(db, user, conv, raw or "", user_text, messages, caps, trace_log, _tool_llm)
        if tool_follow.get("pending"):
            pend = tool_follow["pending"]
            return JSONResponse({"reply": f"Daedalus wants to run **{pend['tool']}** on **{pend['server']}**. This action can change data or send something, so it needs your approval.",
                                 "mcp_confirm": pend, "title": conv.title, "trace": trace_log})
        raw = tool_follow.get("text") or raw
        raw = repair_html_code_blocks(fence_bare_html(raw or ""))
        # Typographic spaces (em, thin, narrow no-break) after part labels hide the labels from the part, box and dedupe checks.
        raw = "".join(x if x.startswith("```") else re.sub(r"[\u00a0\u2000-\u200a\u202f\u205f]", " ", x) for x in re.split(r"(```[\s\S]*?```)", raw))
        raw = enforce_boxed_sig_figs(snap_to_sandbox(raw, sandbox_math, user_text), requested_sig_figs(user_text), sandbox_math)
        if version not in ("sol", "astra") and cached is None and reply_looks_incomplete(raw, sandbox_math, user_text):
            try:
                t_cont = time.monotonic()
                cont = await asyncio.wait_for(asyncio.to_thread(
                    call_llm_with_failover, repair_model,
                    messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": "Your answer stopped early. Continue exactly where it stopped and finish every requested result, including the complete program if one was requested. No repetition, no preamble."}],
                    temperature, min(max_out, 8192), False, "low",
                ), timeout=20.0)
                stage_times["continue"] = round(time.monotonic() - t_cont, 2)
                head = re.sub(r"\s+", " ", (cont or "").strip())[:60]
                redundant = bool(re.search(r"previous (?:response|answer)|no further (?:steps|action)|already (?:complete|provided)|nothing (?:more|further) to add", cont or "", flags=re.IGNORECASE))
                if cont and cont.strip() and not redundant and head not in re.sub(r"\s+", " ", raw):
                    raw = raw.rstrip() + "\n" + cont.lstrip()

            except Exception:
                pass
        raw, formula_issues = apply_math_quantity_checks(raw, sandbox_math, user_text)
        if formula_issues and cached is None and version not in ("sol", "astra"):
            try:
                fixed_q = await asyncio.wait_for(asyncio.to_thread(
                    call_llm_with_failover, repair_model,
                    messages + [{"role": "assistant", "content": raw}, {"role": "user", "content":
                                 "These stated expressions do not equal the numbers written after them: " + "; ".join(formula_issues[:4])
                                 + ". Correct each formula and its number. Keep the rest of the answer, including any code."}],
                    temperature, min(max_out, 4096), False, "low",
                ), timeout=12.0)
                if fixed_q and len(expression_result_mismatches(re.sub(r"```[\s\S]*?```", " ", fixed_q))) < len(formula_issues):
                    raw = enforce_boxed_sig_figs(snap_to_sandbox(fixed_q, sandbox_math, user_text), requested_sig_figs(user_text), sandbox_math)
                    trace_log.append("Quantity Repair")
            except Exception:
                pass

        gaps = missing_parts(user_text, raw) if cached is None and "```" not in raw else []
        review_gaps = checklist_gaps(checklist, raw) if (cached is None and "```" not in raw and review_pol["enabled"] and review_pol["review_fill"]) else []
        if version not in ("sol", "astra") and (gaps or review_gaps) and time.monotonic() - t_start < 20.0:
            try:
                t_gap = time.monotonic()
                ask = ("Your answer skipped these requested parts: " + "; ".join([f"({l}) {q}" for l, q in gaps] + review_gaps)
                       + ". Answer only these parts now, in the same format as the others (label each with its letter or number, derive it if asked, box its result if boxing was asked). No preamble, no repetition of other parts.")
                more = await asyncio.wait_for(asyncio.to_thread(
                    call_llm_with_failover, repair_model, messages + [{"role": "assistant", "content": raw}, {"role": "user", "content": ask}],
                    temperature, min(max_out, 2048), False, "low",
                ), timeout=max(3.0, 26.0 - (time.monotonic() - t_start)))
                if more and more.strip() and (len(missing_parts(user_text, raw + "\n" + more)) + len(checklist_gaps(review_gaps, more))) < len(gaps) + len(review_gaps):
                    raw = raw.rstrip() + "\n\n" + more.strip()
                    trace_log.append("Missing Part Pass")
                stage_times["parts"] = round(time.monotonic() - t_gap, 2)
            except Exception:
                pass

        if re.search(r"\bbox (?:all|each|every|both)\b", lowered_text):
            raw = box_missing_items(raw)
        math_issues = math_answer_issues(user_text, raw) if (cached is None and review_pol["enabled"] and "```" not in raw) else []
        if math_issues:
            stage_times["math_check"] = len(math_issues)
            if review_pol["review_fill"] and time.monotonic() - t_start < 22.0:
                try:
                    fixed = await asyncio.wait_for(asyncio.to_thread(math_review_pass, user_text, raw, messages, temperature, max_out),
                                                   timeout=max(3.0, 30.0 - (time.monotonic() - t_start)))
                    if fixed:
                        raw = enforce_boxed_sig_figs(snap_to_sandbox(fixed, sandbox_math, user_text), requested_sig_figs(user_text), sandbox_math)
                        trace_log.append("Math Review Pass")
                    else:
                        trace_log.append("Math Review Pass (kept original)")
                except Exception as e:
                    print(f"[math_review] conv={conv.id} error: {e}", flush=True)

        if version not in ("sol", "astra") and cached is None and is_false_refusal(raw):
            denied = run5.denied_available_capability(raw, caps)
            extra_ctx = ""
            if denied:
                extra_ctx = await run5.prefetch_denied_capability(db, user, user_text, denied, caps)
            retry_msgs = [{"role": "system", "content": BASE_SYSTEM_PROMPT}, {"role": "user", "content": user_text}]
            run5.apply_turn_context(retry_msgs, caps)
            ctx = "\n\n".join(filter(None, [live_telemetry, sandbox_math, extra_ctx]))
            if ctx:
                retry_msgs.append({"role": "system", "content": ctx})
            retry_msgs.append({"role": "system", "content": "Answer the user's prompt directly. Do not refuse a connected app or listed tool."})
            raw = await asyncio.to_thread(
                call_llm_with_failover, repair_model, retry_msgs,
                0.2, max_out, False, "high",
            ) or raw

        deep_sources = "\n".join(str(m.get("content", "")) for m in messages if m.get("role") == "system" and str(m.get("content", "")).startswith("LIVE WEB INDEX"))
        deep_kind = None if everyday else (wants_deep_pipeline(version, complexity, user_text, stem_mode, raw, bool(deep_sources or live_telemetry)) if cached is None else None)
        if deep_kind == "math" and hub_src and not sandbox_math and not phys_facts:
            deep_kind = None  # registry facts are already verified against the live hub sources; a math check pass adds ~30 s and nothing to check
        if deep_kind == "math" and verified_math_pill(sandbox_math) and not math_answer_issues(user_text, raw):
            deep_kind = None
        if deep_kind == "live" and cited_sources and not citation_issues(raw, len(cited_sources)):
            deep_kind = None
        if deep_kind:
            t_deep = time.monotonic()
            saved_stream = STREAM_CONV.set(0)
            try:
                raw, deep_info = await asyncio.to_thread(deep_verify_and_repair, user_text, raw, temperature, max_out, trace_log, deep_kind, deep_sources or (live_telemetry or ""), sandbox_math or "")
            finally:
                STREAM_CONV.reset(saved_stream)
            stage_times["deep"] = round(time.monotonic() - t_deep, 2)
            print(f"[deep] conv={conv.id} engine={deep_kind} verdict={deep_info['verdict']} program={deep_info['program']} repaired={deep_info['repaired']}", flush=True)
        if cached is None:
            raced = apply_curve_race_page(raw, user_text)
            if raced != raw:
                raw = raced
                trace_log.append("Curve Race Page")
        render_info: Dict[str, Any] = {}
        render_pol = review_pol if review_pol["enabled"] else ({"enabled": REVIEW_ENABLED, "repairs": 2, "runtime": True, "review_fill": False, "checklist_llm": False,
                                                                 "repair_budget_s": float(os.getenv("DAEDALUS_REPAIR_BUDGET_S", "12") or "12")}
                                                                if is_legacy_11(user_plan, model) else review_pol)
        if cached is None and render_pol["enabled"] and _extract_html_artifact(raw):
            t_rc = time.monotonic()
            gaps_for_code = checklist_gaps(checklist, raw) if render_pol["review_fill"] else []
            raw, render_info = await asyncio.to_thread(render_and_repair, user_text, raw, render_pol, gaps_for_code, trace_log, RENDER_TEST_INJECT.pop(conv.id, None), (phys_facts or {}).get("note", ""))
            stage_times["render"] = round(time.monotonic() - t_rc, 2)
            stage_times["repairs"] = render_info.get("repairs", 0)

        if cached is None:
            with_prose = ensure_sim_prose(raw, user_text, sandbox_math)
            if with_prose != raw:
                raw = with_prose
                trace_log.append("Sim Result Summary")
        if cached is None and phys_facts and "```" in raw and len(re.sub(r"```[\s\S]*?```", "", raw).strip()) < 120:
            summary = physics_facts_summary(phys_facts)
            if summary:
                raw = summary + "\n\n" + raw.lstrip()
                trace_log.append("Verified Numbers Summary")
        if version not in ("sol", "astra") and cached is None and phys_facts:
            bad_facts = physics_fact_mismatches(raw, phys_facts)
            if bad_facts:
                t_pf = time.monotonic()
                fixed_pf = await asyncio.to_thread(run_patch_heal_pass, user_text, raw, " ".join(bad_facts) + " Correct every such statement (prose, HUD text and code) to the verified values: " + phys_facts["note"][:1800], False, True, repair_model)
                if fixed_pf and len(physics_fact_mismatches(fixed_pf, phys_facts)) < len(bad_facts):
                    raw = fixed_pf
                    trace_log.append("Physics Facts Corrected")
                stage_times["facts"] = round(time.monotonic() - t_pf, 2)
                print(f"[physics] mismatches={len(bad_facts)} fixed={raw is fixed_pf}", flush=True)

        server_ran = False
        if cached is None and version not in ("sol", "astra") and user_plan in ("plus", "premium", "dev", "pilot", "commander"):
            audit_needed, reason = needs_self_audit(raw, stem_mode)
            if render_info.get("checked"):
                audit_needed = False
            if audit_needed and "```" in raw:
                healed_draft = await asyncio.to_thread(run_prover_critic_audit_pass, user_text, raw, reason, "\n".join(filter(None, [live_telemetry, sandbox_math])))
                if healed_draft is not raw and healed_draft != raw:
                    raw = healed_draft
                    trace_log.append("Auto-Heal Compiler Pass")
            if stem_mode and wants_run:
                has_reply_code = bool(re.search(r"```(?:python|py|python3)\b", raw, flags=re.IGNORECASE))
                chat_status_set(conv.id, THINKING_STATUS)
                test_run = user_code_run if (user_code_run is not None and not has_reply_code) else await asyncio.to_thread(execute_python_tests_in_sandbox, raw, user_text)
                timed_out = bool(test_run) and test_run[0] is False and test_run[1].startswith("Timed out")
                keep_failure = wants_run and (user_code_run is not None or "deliberate" in lowered_text or "on purpose" in lowered_text)
                if test_run and test_run[0] is False and not timed_out and not keep_failure:
                    healed = await asyncio.to_thread(run_prover_critic_audit_pass, user_text, raw, f"Executed the Python tests and they FAILED:\n{test_run[1][-800:]}", "")
                    if healed is not raw:
                        retest = await asyncio.to_thread(execute_python_tests_in_sandbox, healed, user_text)
                        if retest is None or retest[0] is not False:
                            raw, test_run = healed, retest
                            trace_log.append("Auto-Heal Compiler Pass")
                timed_out = bool(test_run) and test_run[0] is False and test_run[1].startswith("Timed out")
                server_ran = bool(test_run) and test_run[0] is not None and not timed_out
                raw = strip_model_claimed_outputs(raw, server_ran or timed_out or verified_math_pill(sandbox_math))
                if test_run is None and re.search(r"\b(?:all tests pass(?:ed)?|tests? (?:pass|passed)|PASS(?:ED)?)\b", raw):
                    trace_log.append("Python Tests Not Executed")
                    raw = raw.rstrip() + "\n\n**Server execution check (NOT RUN):** no runnable test block was found, so any test claims above are unverified."
                if test_run and test_run[0] is None:
                    trace_log.append("Python Tests Not Executed")
                    raw = raw.rstrip() + f"\n\n**Server execution check (NOT RUN):** {test_run[1]}"
                elif timed_out:
                    trace_log.append("Python Run Timed Out")
                    raw = raw.rstrip() + f"\n\n**Server execution check (TIMED OUT, no verified output):**\n```text\n{test_run[1]}\n```"
                elif test_run:
                    out_txt = test_run[1]
                    tests_failed = bool(re.search(r"^FAILED \(|AssertionError|^FAIL: |Traceback \(most recent call last\)", out_txt, flags=re.MULTILINE))
                    had_tests = bool(re.search(r"^Ran \d+ tests?|AssertionError|\bassert", out_txt + "\n" + raw, flags=re.MULTILINE))
                    had_tests = bool(re.search(r"^Ran \d+ tests?|unittest|\bassert\b|def test_", out_txt + "\n" + raw, flags=re.MULTILINE))
                    if not test_run[0]:
                        verdict = "code ran; tests FAILED" if had_tests and tests_failed else "code ran; exited with an error"
                    elif tests_failed:
                        verdict = "code ran; tests FAILED"
                    else:
                        verdict = "code ran; tests PASSED" if had_tests else "code ran successfully"
                    trace_log.append("Python Tests Failed" if "FAILED" in verdict else ("Python Run Errored" if "error" in verdict else ("Python Tests Executed" if had_tests else "Python Run Executed")))
                    wrong = known_answer_mismatches(user_text, out_txt) if test_run[0] and not had_tests else []
                    if wrong:
                        reason = ("The program ran but printed wrong values for classic problems with known answers: " + "; ".join(f"{l} should be {a}" for l, a in wrong)
                                  + ". Fix the algorithm itself (for Collatz: count terms including the start and the final 1, memoize by walking until a cached value and filling lengths back along the path; for divisor counts: factor and multiply (e+1)); never hardcode or print the expected numbers directly. Return the full corrected program.")
                        healed = await asyncio.to_thread(run_prover_critic_audit_pass, user_text, raw, reason, "")
                        if healed is not raw and healed != raw:
                            retest = await asyncio.to_thread(execute_python_tests_in_sandbox, healed, user_text)
                            if retest and retest[0] and len(known_answer_mismatches(user_text, retest[1])) < len(wrong):
                                raw, test_run, out_txt = healed, retest, retest[1]
                                raw = strip_model_claimed_outputs(raw, True)
                                trace_log.append("Known-Answer Fix Pass")
                        wrong = known_answer_mismatches(user_text, out_txt)
                    raw = apply_measured_runtime(raw, out_txt)
                    prose_parts = re.split(r"(```[\s\S]*?```)", raw)
                    raw = "".join(x if x.startswith("```") else re.sub(r"[^\n.]*\b(?:(?:is|are|was|were|been|all|output(?:s)?|results?|answers?)\s+(?:verified|correct|confirmed|accurate)|verified (?:output|results?|answers?)|matches? the (?:expected|known) (?:values?|answers?|results?)|as expected)\b[^\n.]*\.?[ \t]*", "", x, flags=re.IGNORECASE) for x in prose_parts)
                    raw = re.sub(r"^[^\n]*\b(?:I(?:'m| am)? (?:unable|not able) to|I can(?:no|')t|I do not have the ability to)\s+(?:execute|run)\b[^\n]*\n?", "", raw, flags=re.IGNORECASE | re.MULTILINE)
                    if "FAILED" in verdict and not re.search(r"\bfail", raw.split("**Server execution check")[0], flags=re.IGNORECASE):
                        raw = raw.rstrip() + "\n\nResult: the tests did not all pass. The server output below shows the failing test."
                    elif "error" in verdict and not re.search(r"\berror|exception|traceback", raw, flags=re.IGNORECASE):
                        raw = raw.rstrip() + "\n\nResult: the program raised an error. The server output below shows it."
                    if "Traceback (most recent call last)" in out_txt:
                        raw = re.sub(r"```[a-z]*\n(?:[^`]*\n)?Traceback \(most recent call last\):[\s\S]*?```\n?", "", raw)
                        raw = re.sub(r"(?m)^Traceback \(most recent call last\):\n(?:[ \t]+[^\n]*\n)*[A-Za-z_][\w.]*(?:Error|Exception)\b[^\n]*\n?", "", raw)
                    raw = raw.rstrip() + f"\n\n**Server execution check ({verdict}, real output):**\n```text\n{out_txt}\n```"
                    if wrong:
                        raw += "\n\n**Correction:** the executed output does not match the known answers for: " + "; ".join(f"{l} (correct value {a})" for l, a in wrong) + ". The code above has a bug in that part."
                    elif not had_tests and test_run[0]:
                        checked = [f"{l} = {v}" for a, b, l, v in KNOWN_ANSWERS if re.search(a, user_text.lower()) and re.search(b, user_text.lower())]
                        raw += ("\n\nThe printed values match the known answers: " + "; ".join(checked) + "." if checked else
                                "\n\nThis is the output the server actually executed; it has not been independently checked against known answers.")

        gate_failed = False
        if "```" in (raw or ""):
            raw = _gate_importmap(raw)
            gate_needed, gate_reason = final_code_gate(raw, user_text)
            if gate_needed:
                if cached is not None and cache_key:
                    _RESPONSE_CACHE.pop(cache_key, None)
                fixed_gate = await asyncio.to_thread(run_patch_heal_pass, user_text, raw, gate_reason, False, False, repair_model)
                if fixed_gate and not final_code_gate(fixed_gate, user_text)[0]:
                    raw = fixed_gate
                    trace_log.append("Final Code Gate Repair")
                else:
                    gate_failed = True
                    trace_log.append("Final Code Gate Flagged")
                print(f"[gate] conv={conv.id} cached={cached is not None} reason={_cap(gate_reason, 160)} fixed={not gate_failed}", flush=True)
        raw = re.sub(r"(?im)^[^\n]*\b(?:output|results?|runtime)\b[^\n]{0,80}\b(?:will|would)\s+be\s+(?:inserted|appended|shown|added|displayed|pasted|executed)\b[^\n]*\n?|^[^\n]*\b(?:will|would)\s+be\s+executed\s+by\s+the\s+server\b[^\n]*\n?", "", raw or "")
        if not (raw or "").strip():
            raise RuntimeError("Empty model reply")
        if "Server execution check" not in raw:
            raw = re.sub(r"^[^\n]*\b(?:measured|actual|real) (?:runtime|run ?time|time|elapsed)\b[^\n]*\d[^\n]*\n?", "", raw, flags=re.IGNORECASE | re.MULTILINE)
        if wants_run and stem_mode and not server_ran and not verified_math_pill(sandbox_math) and re.search(r"```(?:python|py)\b", raw, flags=re.IGNORECASE) and "Server execution check" not in raw:
            raw = strip_model_claimed_outputs(raw, False)
        if resource_q or re.search(r"\b(?:pip3? install|npm (?:install|i))\b", raw):
            try:
                raw, res_urls, res_missing = await asyncio.wait_for(verify_named_resources(raw, user_text), timeout=8.0)
                allowed_urls.extend(res_urls)
                raw = drop_web_cites_on_resource_lines(raw, res_urls, [i for i, c in enumerate(cited_sources, 1) if c.get("hub")])
            except Exception as e:
                print(f"[resources] verify failed: {type(e).__name__}", flush=True)
        raw = strip_out_of_range_citations(raw, len(cited_sources))
        raw = fix_live_stamps(expand_known_initials(strip_unverified_links(raw, allowed_urls)), locals().get("live_telemetry") or "")
        if "LAUNCH LIBRARY 2" in (live_telemetry or ""):
            raw = fill_launch_fields(raw, live_telemetry)
        for c in cited_sources:
            dom = _norm_domain(c["url"])
            raw = re.sub(r"(?<![\[\w])\[(" + re.escape(dom) + r"|www\." + re.escape(dom) + r")\](?!\()", lambda m: f"[{m.group(1)}]({c['url']})", raw)
        order: List[int] = []
        if cited_sources:
            for km in re.finditer(r"(?<![\[\w])\[\s?(\d{1,2})\s?\](?!\()", raw):
                k = int(km.group(1))
                if 1 <= k <= len(cited_sources) and k not in order:
                    order.append(k)
            if order:
                cited_sources = [cited_sources[k - 1] for k in order] + [c for i, c in enumerate(cited_sources, 1) if i not in order]
            renum = {k: i for i, k in enumerate(order, 1)}

            def _cite(m: "re.Match") -> str:
                k = int(m.group(1))
                if k not in renum:
                    return m.group(0)
                src = cited_sources[renum[k] - 1]
                return f"[{src['title'] if src.get('hub') else renum[k]}]({src['url']})"
            raw = re.sub(r"(?<![\[\w])\[\s?(\d{1,2})\s?\](?!\()", _cite, raw)
        source_cap = 8 if _query_is_news(user_text) else 5
        if cited_sources and order and not any(c["url"] in raw for c in cited_sources[:source_cap]):
            raw = re.sub(r"\n+\**\s*(?:Sources?|References|Citations)\s*:?\s*\**:?\s*\n(?:[ \t]*(?:[-•*]|\d+\.|\[\d+\])[^\n]*\n?)+\s*$", "\n", raw.rstrip() + "\n", flags=re.IGNORECASE)
            raw = raw.rstrip() + "\n\nSources:\n" + "\n".join(f"{i}. [{re.sub(r"\s+", " ", (c.get('title') or c.get('site') or 'Source')).strip()[:200]}]({c['url']})" for i, c in enumerate(cited_sources[:source_cap], 1))
        for lbl, url in re.findall(r"\[([^\]]{3,60})\]\((https?://[^\s)]+)\)", live_telemetry or ""):
            raw = re.sub(r"(?<!\[)\[" + re.escape(lbl) + r"\](?!\()", f"[{lbl}]({url})", raw)
        if wants_run:
            raw = append_requested_program_output(raw, user_text)
        final = visible_reply(raw, allow_identity_intro=bool(re.search(r"\b(?:who are you|what(?:'s| is) your name|your name|introduce yourself|what are you|which (?:ai|model|assistant) are you)\b", lowered_text)))
        if final == EMPTY_REPLY_MESSAGE:
            log_user_facing_error("/chat", "empty_reply", normalize_model_slug(model) or version)
        final = box_missing_items(final) if (re.search(r"\bbox (?:all|each|every|both)\b", lowered_text) or (re.search(r"\bbox(?:ed)?\b", lowered_text) and len(requested_parts(user_text)) >= 2)) else final
        final = normalize_coordinate_hemispheres(strip_empty_links(final))
        if take_reply_incomplete(conv.id):
            if INCOMPLETE_OUTPUT_NOTE.strip() not in (final or ""):
                final = (final or "").rstrip() + INCOMPLETE_OUTPUT_NOTE
            trace_log.append("Incomplete output (length limit)")
        packed = run5.extract_named_code_files(final, user_text) or run5.extract_named_code_files(raw, user_text)
        if packed and (run5.wants_downloadable_files(user_text) or len(packed) >= 2):
            stored_files = run5.register_download_files(user.id, packed)
            final = run5.attach_download_links(final, stored_files)
        res_set = set(locals().get("res_urls") or [])
        used = count_rendered_sources(final, [u for u in allowed_urls if u not in res_set])
        trace_log = [(f"Synthesized {used} Live Sources" if used else "") if (x.startswith("Synthesized ") and x.endswith(" Live Sources")) else x for x in trace_log]
        trace_log = [x for x in trace_log if x]
        shown_res = count_rendered_sources(final, list(res_set))
        miss = len(locals().get("res_missing") or [])
        if hf_block and any("huggingface.co/" in u for u in res_set) and shown_res:
            trace_log.append("Hugging Face Hub Lookup")
        if shown_res or miss:
            trace_log.append(f"Verified {shown_res} Named Resource" + ("" if shown_res == 1 else "s") + (f", {miss} Not Found" if miss else ""))
        if re.search(r"\bbox(?:ed)?\s+(?:exactly\s+)?the\s+identity\s+as\s+stated|\bbox\s+exactly\s+the\s+(?:stated\s+)?identity", lowered_text):
            final = enforce_stated_identity(final, user_text)
        if cache_key and cached is None and final and not is_false_refusal(final) and not gate_failed:
            response_cache_set(cache_key, raw)
        stage_times["total"] = round(time.monotonic() - t_start, 2)
        print(f"[timing] conv={conv.id} " + " ".join(f"{k}={v}" for k, v in stage_times.items()), flush=True)
        if first_exchange:
            await maybe_apply_generated_title(db, conv, user_text, final)
        brand_label = served_brand(version, served_models)
        print(f"[route] conv={conv.id} requested={model!r} slug={normalize_model_slug(model)} internal={active_model} served={','.join(served_models) or 'cache'} badge={brand_label}", flush=True)
        if version in ("1.1", "1.2") and complexity != "trivial" and served_models and served_models[0] != MODEL_PAID and not served_models[0].startswith("openrouter:"):
            trace_log.append("Backup Route (primary model at its rate limit)")
        if version in ("1.1", "1.2") and served_models:
            trace_log.append("Provider: OpenRouter" if served_models[0].startswith("openrouter:") else "Provider: Groq")
        if version in ("sol", "astra") and served_models:
            trace_log.append("Provider: OpenRouter")
        trace_log.append(f"{brand_label} · {round(time.monotonic() - t_start, 2)}s")

        charged = charge_preview_extra(db, user, user.plan, final, charged)
        check_info = run4.self_check_answer(final, cited_sources, user_text)
        if check_info.get("issues"):
            trace_log.append("Self-check: " + ", ".join(check_info["issues"]))
        else:
            trace_log.append("Self-check passed")
        run4.chat_steps_add(conv.id, "check", "Self-check passed" if check_info.get("ok") else "Self-check notes: " + ", ".join(check_info.get("issues") or []))
        asst = Message(conversation_id=conv.id, role="assistant", content=final)
        db.add(asst)
        conv.updated_at = datetime.now(timezone.utc); db.commit(); db.refresh(asst)
        usage_now = usage_status(db, user)
        body = {"reply": final, "title": conv.title, "model": brand_label, "model_requested": normalize_model_slug(model), "trace": trace_log, "usage": usage_now, "message_id": asst.id, "steps": run4.chat_steps_get(conv.id), "self_check": check_info}
        if not usage_now.get("unlimited") and int(usage_now.get("remaining") or 0) <= 0:
            body["limit_reached_after"] = True
            body["upgrade"] = True
            if usage_now.get("plan") == "plus":
                body["limit_notice"] = f"You've used this week's Plus pool of {usage_now.get('limit')} messages. It refills {usage_now.get('resets_label')}. Premium has no message limit."
            else:
                body["limit_notice"] = f"You've used today's {usage_now.get('limit')} free messages. They reset {usage_now.get('resets_label')}. Plus gives you {PLUS_WEEKLY_LIMIT} messages a week, and Premium is unlimited."
        return JSONResponse(await maybe_attach_spoken_audio(body, speak, speech_voice, speech_speed))
    except AgentModelError as e:
        usage_refund(db, user, charged)
        print(f"[chat] AgentModelError status={e.status} {_cap(e, 200)}", flush=True)
        log_user_facing_error("/chat", "AgentModelError", normalize_model_slug(model) if model else None)
        body = {"error": friendly_client_error(str(e), "Daedalus couldn't finish that reply. Please try again."), "usage": usage_status(db, user)}
        if e.status == 429:
            body["limit_reached"] = True
        return JSONResponse(body, status_code=e.status)
    except Exception as e:
        print(f"Chat error: {type(e).__name__}: {_cap(e, 300)}\n{traceback.format_exc()}", flush=True)
        log_user_facing_error("/chat", type(e).__name__, normalize_model_slug(model) if model else None)
        usage_refund(db, user, charged)
        return JSONResponse({"error": "Daedalus encountered a temporary issue processing that request. Please try again."}, status_code=500)
    finally:
        STREAM_CONV.set(0)
        chat_partial_set(conversation_id, "")
        chat_status_set(conversation_id, "")
        run4.chat_steps_clear(conversation_id)


PDF_UPLOAD_ERRORS = {
    "too_large": "This PDF is too large. The limit is 20 MB.",
    "unreadable": "This PDF couldn't be read. It may be damaged or empty.",
    "unsupported": "This PDF isn't supported. It may be encrypted or image-only.",
    "server": "The server couldn't read that PDF. Please try again.",
}


class UploadReadError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def looks_like_pdf(filename: str, content_type: str, content: bytes) -> bool:
    ext = os.path.splitext((filename or "").lower())[1]
    ctype = (content_type or "").lower().split(";", 1)[0].strip()
    head = content[:5] if content else b""
    return ext == ".pdf" or ctype in ("application/pdf", "application/x-pdf") or head.startswith(b"%PDF")


def _pdf_unescape(raw: str) -> str:
    out: List[str] = []
    i = 0
    while i < len(raw):
        if raw[i] == "\\" and i + 1 < len(raw):
            n = raw[i + 1]
            mapping = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f"}
            if n in mapping:
                out.append(mapping[n])
                i += 2
                continue
            if n.isdigit():
                octal = n
                j = i + 2
                while j < len(raw) and len(octal) < 3 and raw[j].isdigit():
                    octal += raw[j]
                    j += 1
                out.append(chr(int(octal, 8) % 256))
                i = j
                continue
            out.append(n)
            i += 2
            continue
        out.append(raw[i])
        i += 1
    return "".join(out)


def _pdf_literals(blob: str) -> str:
    parts: List[str] = []
    for m in re.finditer(r"\(((?:\\.|[^\\)])*)\)\s*Tj", blob):
        parts.append(_pdf_unescape(m.group(1)))
    for m in re.finditer(r"\[((?:[^\[\]]|\([^)]*\))*)\]\s*TJ", blob, flags=re.S):
        bits = re.findall(r"\(((?:\\.|[^\\)])*)\)", m.group(1))
        parts.append("".join(_pdf_unescape(b) for b in bits))
    return "\n".join(p for p in parts if p.strip())


def _pdf_plain_text(content: bytes) -> str:
    if not content or not content.startswith(b"%PDF"):
        raise UploadReadError("unreadable", PDF_UPLOAD_ERRORS["unreadable"])
    if b"/Encrypt" in content[:200000]:
        raise UploadReadError("unsupported", PDF_UPLOAD_ERRORS["unsupported"])
    blobs = [content.decode("latin-1", errors="ignore")]
    for m in re.finditer(br"stream\r?\n", content):
        end = content.find(b"endstream", m.end())
        if end < 0 or end - m.end() > 2_000_000:
            continue
        data = content[m.end():end]
        if data.endswith(b"\r\n"):
            data = data[:-2]
        elif data.endswith(b"\n"):
            data = data[:-1]
        try:
            blobs.append(zlib.decompress(data).decode("latin-1", errors="ignore"))
        except Exception:
            continue
    text = "\n".join(t for t in (_pdf_literals(b) for b in blobs) if t.strip())
    text = "".join(ch if ch in "\n\t" or ch.isprintable() else " " for ch in text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) >= 12:
        return text[:35000]
    if b"/Image" in content or b"/XObject" in content:
        raise UploadReadError("unsupported", PDF_UPLOAD_ERRORS["unsupported"])
    raise UploadReadError("unreadable", PDF_UPLOAD_ERRORS["unreadable"])


def describe_pdf_upload(filename: str, content_type: str, content: bytes, limit: Optional[int] = None) -> Tuple[str, str]:
    """('ok', text) or (too_large|unreadable|unsupported|server, message the user can read)."""
    cap = MAX_FILE_SIZE if limit is None else limit
    if len(content or b"") > cap:
        return "too_large", PDF_UPLOAD_ERRORS["too_large"]
    try:
        return "ok", _pdf_plain_text(content or b"")
    except UploadReadError as exc:
        return exc.kind, str(exc)
    except Exception:
        return "server", PDF_UPLOAD_ERRORS["server"]


def _safe_zip_path(name: str) -> Optional[str]:
    n = (name or "").replace("\\", "/").lstrip("/")
    parts = [p for p in n.split("/") if p]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def unpack_uploaded_zip(content: bytes, archive_name: str = "upload.zip", hint: str = "") -> Optional[Dict[str, Any]]:
    """Inventory scanned zip entries, then embed a bounded set of source files. A name list is not a full read."""
    zip_text_names = {"dockerfile", "makefile", "cargo.toml", "package.json", "requirements.txt", "cmakelists.txt"}
    skip_dirs = {"__macosx", "node_modules", ".git", "__pycache__", "dist", "build", ".venv", "venv", "vendor", "target"}
    skip_base = {".ds_store", "thumbs.db"}
    hint_l = (hint or "").lower()
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except Exception:
        return None
    inventory: List[str] = []
    skipped_counts: Dict[str, int] = {}
    candidates: List[Tuple[int, str, str, str]] = []
    stored: List[Tuple[str, str]] = []
    uncompressed = 0
    scanned = 0
    try:
        entries = zf.infolist()
        truncated_scan = len(entries) > ZIP_SCAN_MAX_ENTRIES
        for info in entries[:ZIP_SCAN_MAX_ENTRIES]:
            scanned += 1
            raw_name = info.filename.replace("\\", "/")
            path = _safe_zip_path(raw_name)
            if path is None:
                skipped_counts["unsafe path"] = skipped_counts.get("unsafe path", 0) + 1
                inventory.append(f"- `{raw_name}` (rejected: path traversal or absolute path)")
                continue
            if info.is_dir() or path.endswith("/"):
                inventory.append(f"- `{path}/` (directory)")
                continue
            parts = [p.lower() for p in path.split("/")]
            base = parts[-1] if parts else ""
            sext = os.path.splitext(base)[1].lower()
            if any(p in skip_dirs for p in parts):
                skipped_counts["dependency/generated folder"] = skipped_counts.get("dependency/generated folder", 0) + 1
                inventory.append(f"- `{path}` (skipped: dependency or generated folder)")
                continue
            if base in skip_base:
                skipped_counts["junk"] = skipped_counts.get("junk", 0) + 1
                continue
            size = int(getattr(info, "file_size", 0) or 0)
            is_dll = dll_inspect.dll_filename(path)
            per_file_cap = dll_inspect.DLL_INSPECT_MAX_BYTES if is_dll else ZIP_FILE_MAX_BYTES
            if size > per_file_cap:
                skipped_counts["too large"] = skipped_counts.get("too large", 0) + 1
                limit_name = "per-DLL inspect limit" if is_dll else "per-file limit"
                inventory.append(f"- `{path}` (skipped: {size} bytes over {limit_name})")
                continue
            if sext in IMAGE_EXTENSIONS or sext in VIDEO_EXTENSIONS:
                kind = "image" if sext in IMAGE_EXTENSIONS else "video"
                skipped_counts[kind] = skipped_counts.get(kind, 0) + 1
                inventory.append(f"- `{path}` ({kind}, skipped)")
                continue
            if is_dll:
                if uncompressed + max(size, 1) > ZIP_SCAN_MAX_UNCOMPRESSED:
                    skipped_counts["archive budget"] = skipped_counts.get("archive budget", 0) + 1
                    inventory.append(f"- `{path}` (skipped: archive uncompressed budget)")
                    continue
                try:
                    raw = zf.read(info.filename)
                except Exception:
                    skipped_counts["unreadable"] = skipped_counts.get("unreadable", 0) + 1
                    inventory.append(f"- `{path}` (error: could not read)")
                    continue
                uncompressed += len(raw)
                report = dll_inspect.inspect_uploaded_dll(raw, path, hint)
                text = report.get("text") or ""
                stored.append((path, text[:400_000]))
                score = 40
                if path.lower() in hint_l or base in hint_l:
                    score += 100
                if str(report.get("kind") or "").startswith("managed"):
                    score += 12
                candidates.append((score, path, ".dll", text))
                inventory.append(f"- `{path}` (dll {report.get('kind') or 'inspect'}, {len(text)} chars)")
                continue
            if sext not in SUPPORTED_CODE_EXTENSIONS and base not in zip_text_names:
                skipped_counts["unsupported type"] = skipped_counts.get("unsupported type", 0) + 1
                inventory.append(f"- `{path}` (skipped: unsupported type)")
                continue
            if uncompressed + max(size, 1) > ZIP_SCAN_MAX_UNCOMPRESSED:
                skipped_counts["archive budget"] = skipped_counts.get("archive budget", 0) + 1
                inventory.append(f"- `{path}` (skipped: archive uncompressed budget)")
                continue
            try:
                raw = zf.read(info.filename)
            except Exception:
                skipped_counts["unreadable"] = skipped_counts.get("unreadable", 0) + 1
                inventory.append(f"- `{path}` (error: could not read)")
                continue
            uncompressed += len(raw)
            if b"\x00" in raw[:2048]:
                skipped_counts["binary"] = skipped_counts.get("binary", 0) + 1
                inventory.append(f"- `{path}` (skipped: binary)")
                continue
            text = raw.decode("utf-8", errors="replace")
            stored.append((path, text[:400_000]))
            score = 10
            if path.lower() in hint_l or base in hint_l:
                score += 100
            if re.search(r"(?:^|/)(?:tests?|helpers?|config|main|init|app|src)(?:/|\.|$)", path, re.I) or base in zip_text_names:
                score += 20
            if sext in {".py", ".js", ".ts", ".tsx", ".jsx", ".rs", ".go", ".cs", ".java"}:
                score += 8
            candidates.append((score, path, sext, text))
            inventory.append(f"- `{path}` (source, {len(text)} chars)")
        if truncated_scan:
            inventory.append(f"- … {len(entries) - ZIP_SCAN_MAX_ENTRIES} further zip entries were not scanned (entry cap).")
    finally:
        try:
            zf.close()
        except Exception:
            pass
    if not stored and not inventory:
        return None
    candidates.sort(key=lambda row: (-row[0], row[1]))
    embedded: List[str] = []
    used_paths: List[str] = []
    total_chars = 0
    for _score, path, sext, text in candidates:
        if len(embedded) >= ZIP_EXTRACT_MAX_FILES or total_chars >= ZIP_EXTRACT_MAX_CHARS:
            break
        chunk = text[:ZIP_EXTRACT_PER_FILE_CHARS]
        cut = "\n\n[This file continues past the prompt budget. Name this path to re-read the rest.]" if len(text) > ZIP_EXTRACT_PER_FILE_CHARS else ""
        block = f"### File: `{path}`\n```{sext.lstrip('.') or 'text'}\n{chunk}{cut}\n```"
        if total_chars + len(block) > ZIP_EXTRACT_MAX_CHARS + 800 and embedded:
            break
        embedded.append(block)
        used_paths.append(path)
        total_chars += len(chunk)
    omitted = [p for _s, p, _e, _t in candidates if p not in used_paths]
    skip_note = ", ".join(f"{n} {k}" for k, n in sorted(skipped_counts.items())) if skipped_counts else "none"
    header = (
        f"### Uploaded Archive: `{archive_name}`\n"
        f"Inventory of {scanned} scanned entries ({len(candidates)} source files). "
        f"Skipped: {skip_note}. Listing names is not the same as reading a file.\n\n"
        + "\n".join(inventory[:220])
        + ("\n- … additional inventory lines omitted from this prompt.\n" if len(inventory) > 220 else "\n")
    )
    if omitted:
        header += (
            f"\n{len(omitted)} source file(s) were not embedded in this prompt and remain available by path: "
            + ", ".join(f"`{p}`" for p in omitted[:40])
            + (f", plus {len(omitted) - 40} more" if len(omitted) > 40 else "")
            + ". This turn is not a whole-project inspection.\n"
        )
    if not embedded:
        body = "No source text was embedded from this zip (binary, encrypted, or unsupported types). The inventory above is the record of what was scanned."
        text = header + "\n" + body
        return {"text": text[: ZIP_EXTRACT_MAX_CHARS + 4000], "files": stored, "inventory": header, "embedded": []}
    text = header + "\n" + "\n\n".join(embedded)
    return {"text": text[: ZIP_EXTRACT_MAX_CHARS + 4000], "files": stored, "inventory": header, "embedded": used_paths}


def extract_text_from_uploaded_file(filename: str, content: bytes, hint: str = "") -> Optional[str]:
    ext = os.path.splitext(filename.lower())[1]
    base_lower = os.path.basename(filename.lower())
    if ext == ".zip":
        packed = unpack_uploaded_zip(content, filename, hint)
        if not packed:
            return None
        return packed.get("text") or None
    if dll_inspect.dll_filename(filename):
        return (dll_inspect.inspect_uploaded_dll(content, filename, hint) or {}).get("text") or None

    if ext in SUPPORTED_CODE_EXTENSIONS or base_lower in {"dockerfile", "makefile", "cargo.toml", "package.json", "requirements.txt", "cmakelists.txt"}:
        return f"### Uploaded File: `{filename}`\n```{ext.lstrip('.') or 'text'}\n{content.decode('utf-8', errors='replace')[:40000]}\n```"
    office = _office_plain_text(filename, content)
    if office:
        return f"### Uploaded File: `{filename}`\n```text\n{office}\n```"
    return None


def decode_data_image(raw: str) -> Tuple[bytes, str, str]:
    """Parse a data:image/...;base64 URL into bytes, mime, and a filename for the existing upload path."""
    s = (raw or "").strip()
    m = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$", s, re.S | re.I)
    if not m:
        raise ValueError("image must be a data:image/...;base64 URL")
    mime = m.group(1).lower()
    try:
        data = base64.b64decode(m.group(2), validate=False)
    except Exception:
        raise ValueError("invalid image data")
    if not data:
        raise ValueError("invalid image data")
    if len(data) > MAX_FILE_SIZE:
        raise ValueError("image too large")
    subtype = mime.split("/", 1)[-1].split("+", 1)[0].lower()
    if subtype == "jpeg":
        subtype = "jpg"
    ext = "." + subtype
    allowed = IMAGE_EXTENSIONS | {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    if ext not in allowed and mime not in ("image/jpeg", "image/jpg"):
        raise ValueError("unsupported image type")
    if ext not in IMAGE_EXTENSIONS:
        ext = ".jpg"
    return data, mime, "upload" + ext


def decode_data_video(raw: str) -> Tuple[bytes, str, str]:
    """Parse a data:video/...;base64 URL into bytes, mime, and a filename for the existing upload path."""
    s = (raw or "").strip()
    m = re.match(r"^data:(video/[a-zA-Z0-9.+-]+);base64,(.+)$", s, re.S | re.I)
    if not m:
        raise ValueError("video must be a data:video/...;base64 URL")
    mime = m.group(1).lower()
    try:
        data = base64.b64decode(m.group(2), validate=False)
    except Exception:
        raise ValueError("invalid video data")
    if not data:
        raise ValueError("invalid video data")
    if len(data) > MAX_FILE_SIZE:
        raise ValueError("video too large")
    subtype = mime.split("/", 1)[-1].split("+", 1)[0].lower()
    aliases = {"quicktime": "mov", "x-msvideo": "avi", "mp4": "mp4", "webm": "webm", "mpeg": "mpeg", "x-m4v": "m4v"}
    ext = "." + aliases.get(subtype, subtype)
    if ext not in VIDEO_EXTENSIONS:
        raise ValueError("unsupported video type")
    return data, mime, "replay" + ext


def upload_file_from_bytes(data: bytes, filename: str, mime: str) -> UploadFile:
    from starlette.datastructures import Headers
    return UploadFile(file=io.BytesIO(data), size=len(data), filename=filename, headers=Headers({"content-type": mime}))


def _response_json(resp) -> dict:
    try:
        parsed = json.loads(getattr(resp, "body", b"") or b"")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def api_chat_payload(resp, conversation_id: int) -> JSONResponse:
    payload = _response_json(resp)
    status = int(getattr(resp, "status_code", 200) or 200)
    if status >= 400:
        return JSONResponse(payload if payload else {"error": "Request failed"}, status_code=status)
    reply = strip_api_status_text(str(payload.get("reply") or ""))
    if not reply:
        reply = EMPTY_REPLY_MESSAGE
    raw_actions = payload.get("actions")
    actions = []
    if isinstance(raw_actions, list):
        for item in raw_actions[:4]:
            if isinstance(item, dict) and item.get("type"):
                actions.append({"type": str(item.get("type")), "value": str(item.get("value") or "")})
    out = {"reply": reply, "conversation_id": conversation_id, "model": payload.get("model") or "", "actions": actions}
    audio = payload.get("audio")
    if isinstance(audio, str) and audio.startswith("data:audio/"):
        out["audio"] = audio
    return JSONResponse(out)


class ApiChatBody(BaseModel):
    message: str = ""
    image: Optional[str] = None
    video: Optional[str] = None
    conversation_id: Optional[int] = None
    model: Optional[str] = None
    game: Optional[Dict[str, Any]] = None


class PreviewFixRequest(BaseModel):
    code: str
    error: str
    message_id: Optional[int] = None


@app.post("/fix_preview")
async def fix_preview(req: PreviewFixRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """One-shot repair of an HTML preview that threw at runtime: the error goes back to the model's plan, the fixed file comes back."""
    require_verified(user)
    if not is_owner(user) and not burst_allowed(f"fix:{user.id}"):
        return burst_response()
    code, err = (req.code or "")[:60000], (req.error or "")[:600]
    mapped = add_three_importmap("", code)
    if mapped != code:
        save_repaired_assistant_html(db, user, req.message_id, mapped)
        return {"code": mapped}
    if not code.strip() or not err.strip():
        return JSONResponse({"error": "code and error are required"}, status_code=400)
    ok, charged = usage_charge(db, user, 1)
    if not ok:
        return usage_limit_response(db, user)
    user_plan = access_plan(user)
    version = served_version(user_plan, None)
    if version in ("sol", "astra"):
        version = "1.2"
    if (user_plan or "free").lower() == "free" or version == "1.0":
        active_model, tier = MODEL_FREE, ""
    elif PAID_CODING_MODEL and _plan_tier(user_plan) in ("plus", "premium"):
        active_model, tier = PAID_CODING_MODEL, ""
    elif version == "1.2":
        active_model, tier = MODEL_PAID, "1.2"
    else:
        active_model, tier = MODEL_PAID, "1.1"
    msgs = [
        {"role": "system", "content": (THREE_SCENE_NOTE + " " if "THREE" in code else "") + "You repair single-file HTML/JS apps. The file below failed in the browser (a runtime error or a failed scene sanity check). Fix the cause (and any similar bug) while keeping every feature, then return ONLY the complete corrected file in one ```html fence. No explanation."},
        {"role": "user", "content": f"Runtime error: {err}\n\n```html\n{code}\n```"},
    ]
    tier_token = STRICT_TIER.set(tier)
    hold_token = HOLD_PRIMARY.set(tier == "1.1")
    or_token = USE_OPENROUTER.set(tier == "1.2")
    try:
        try:
            out = await asyncio.to_thread(call_llm_with_failover, active_model, msgs, 0.1, 16000)
        except Exception as e:
            print(f"[fix_preview] {type(e).__name__}: {_cap(e, 160)}", flush=True)
            log_user_facing_error("/fix_preview", type(e).__name__)
            usage_refund(db, user, charged)
            return JSONResponse({"error": "The preview couldn't be repaired. Please try again."}, status_code=502)
        m = re.search(r"```(?:html)?\s*\n([\s\S]*?)```", out or "")
        fixed = (m.group(1) if m else "").strip()
        if not re.search(r"<(?:html|body|script|canvas)", fixed, flags=re.IGNORECASE):
            usage_refund(db, user, charged)
            return JSONResponse({"error": "The preview couldn't be repaired. Please try again."}, status_code=502)
        charged = charge_preview_extra(db, user, subscription_plan(user), "```html\n" + fixed + "\n```", charged)
        save_repaired_assistant_html(db, user, req.message_id, fixed)
        return {"code": fixed}
    finally:
        STRICT_TIER.reset(tier_token)
        HOLD_PRIMARY.reset(hold_token)
        USE_OPENROUTER.reset(or_token)


def _normalize_upload_files(file):
    if file is None:
        return []
    if isinstance(file, list):
        return [item for item in file if item is not None]
    return [file]


def _upload_visible_bubble(item, caption):
    if item.get("live_share"):
        return (caption or "").strip() or "Shared screen"
    label = item.get("visible_label") or f"[File] {item.get('fname') or 'uploaded_file'}"
    cap = (caption or "").strip()
    return f"{label}\n{cap}" if cap else label


def _join_upload_ctxs(ingested):
    bodies = [item.get("ctx_body") or "" for item in ingested if item.get("ctx_body")]
    if not bodies:
        return ""
    if len(bodies) == 1:
        return bodies[0][:MAX_COMBINED_UPLOAD_CTX]
    per = max(12000, MAX_COMBINED_UPLOAD_CTX // len(bodies))
    parts = []
    for body in bodies:
        if len(body) <= per:
            parts.append(body)
        else:
            parts.append(body[:per] + "\n\n[Further content from this file was omitted to leave room for the other attachments.]")
    return "\n\n".join(parts)


def assemble_upload_context(ingested, caption=None):
    """Build the stored user message for one or more ingested uploads.

    Returns (stored_db_msg, code_payload, search_vectors, upload_empty, fname, content, extra_trace).
    extra_trace is a list of strings for the existing upload trace log.
    """
    if not ingested:
        return "", None, [], True, "uploaded_file", b"", []
    if len(ingested) == 1:
        item = ingested[0]
        visible = _upload_visible_bubble(item, caption)
        thumb_line = item.get("thumb_line") or ""
        default_req = item.get("default_request") or "Analyze this file."
        stored = (
            f"{visible}{thumb_line}\n<!--DAEDALUS_CTX_START-->\n{_join_upload_ctxs([item])}\n"
            f"Request: {(caption or default_req).strip()}\n<!--DAEDALUS_CTX_END-->"
        )
        return (
            stored,
            item.get("code_payload"),
            list(item.get("search_vectors") or []),
            bool(item.get("upload_empty")),
            item.get("fname") or "uploaded_file",
            item.get("content") or b"",
            list(item.get("trace") or []),
        )
    cap = (caption or "").strip()
    visible_parts = []
    for item in ingested:
        if item.get("live_share"):
            label = "Shared screen"
        else:
            label = item.get("visible_label") or f"[File] {item.get('fname') or 'uploaded_file'}"
        visible_parts.append(label + (item.get("thumb_line") or ""))
    visible = "\n".join(visible_parts)
    if cap:
        visible = f"{visible}\n{cap}"
    ctxs = _join_upload_ctxs(ingested)
    request_line = cap or "Analyze these files."
    stored = (
        f"{visible}\n<!--DAEDALUS_CTX_START-->\n{ctxs}\n"
        f"Request: {request_line}\n<!--DAEDALUS_CTX_END-->"
    )
    code_parts = [item.get("code_payload") for item in ingested if item.get("code_payload")]
    code_payload = "\n\n".join(code_parts) if code_parts else None
    search_vectors = []
    extra_trace = []
    for item in ingested:
        search_vectors.extend(item.get("search_vectors") or [])
        extra_trace.extend(item.get("trace") or [])
    extra_trace.append(f"Attached {len(ingested)} files")
    fname = ", ".join(item.get("fname") or "uploaded_file" for item in ingested)
    content = b"".join(item.get("content") or b"" for item in ingested)
    upload_empty = all(item.get("upload_empty") for item in ingested)
    return stored, code_payload, search_vectors, upload_empty, fname, content, extra_trace


async def ingest_uploaded_attachment(file: "UploadFile", content: bytes, user_plan: str, model: Optional[str], caption: Optional[str]) -> Dict[str, Any]:
    """Turn one uploaded file into labels, context, and optional speech metadata."""
    fname = file.filename or "uploaded_file"
    ext = os.path.splitext(fname.lower())[1]
    ctype = (file.content_type or "").lower()
    cap = (caption or "").strip()
    result: Dict[str, Any] = {
        "fname": fname,
        "content": content,
        "ext": ext,
        "ctype": ctype,
        "visible_label": f"[File] {fname}",
        "ctx_body": "",
        "default_request": "Analyze this file.",
        "code_payload": None,
        "search_vectors": [],
        "upload_empty": False,
        "speech": None,
        "live_share": False,
        "thumb_line": "",
        "trace": [],
        "client_error": None,
        "project_files": [],
        "project_inventory": "",
    }
    pdf_payload = None
    if looks_like_pdf(fname, ctype, content[:8]):
        kind, payload = describe_pdf_upload(fname, ctype, content)
        if kind != "ok":
            raise UploadReadError(kind, payload)
        pdf_payload = payload
    elif len(content) > MAX_FILE_SIZE:
        raise UploadReadError("too_large", "File too large (max 20 MB)")
    packed_zip = None
    if ext == ".zip" and pdf_payload is None:
        packed_zip = unpack_uploaded_zip(content, fname, cap)
    code_payload = None if pdf_payload is not None or packed_zip is not None else extract_text_from_uploaded_file(fname, content, cap)
    if packed_zip:
        code_payload = packed_zip.get("text") or ""

    if pdf_payload is not None:
        result["trace"] = [f"Ingested PDF ({fname})"]
        result["ctx_body"] = f"### Uploaded PDF: `{fname}`\n{pdf_payload}"
        result["default_request"] = "Read this PDF and answer from it."
        return result
    if packed_zip:
        result["trace"] = [f"Ingested Archive ({fname})"]
        result["code_payload"] = packed_zip.get("text") or ""
        result["ctx_body"] = packed_zip.get("text") or ""
        result["project_files"] = list(packed_zip.get("files") or [])
        result["project_inventory"] = packed_zip.get("inventory") or ""
        result["default_request"] = "Analyze, debug, and optimize this code."
        result["upload_empty"] = not bool(packed_zip.get("files"))
        return result
    if code_payload:
        dll = dll_inspect.dll_filename(fname)
        result["trace"] = [f"Ingested DLL ({fname})" if dll else f"Ingested Code ({fname})"]
        result["code_payload"] = code_payload
        result["ctx_body"] = code_payload
        if dll:
            result["project_files"] = [(fname, code_payload[:400_000])]
            result["default_request"] = "Analyze this assembly from the static inspect report. Do not claim the DLL was executed."
        else:
            result["project_files"] = [(fname, content.decode("utf-8", errors="replace")[:400_000])]
            result["default_request"] = "Analyze, debug, and optimize this code."
        return result
    if ext == ".zip":
        result["trace"] = [f"Ingested Archive ({fname})"]
        result["ctx_body"] = (
            f"### Uploaded Archive: `{fname}`\n"
            "No readable text or source files could be extracted from this zip "
            "(it may be binary-only, encrypted, or use unsupported file types)."
        )
        result["default_request"] = "Analyze this file."
        return result
    if ctype.startswith("video/") or ext in VIDEO_EXTENSIONS:
        mime = ctype if ctype.startswith("video/") else "video/mp4"
        video_url = f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"
        live_share = fname.lower() in {"screen.webm", "live-view.webm", "screen.mp4"}
        if is_speech_slug(model):
            result["visible_label"] = f"[Video] {fname}"
            result["speech"] = {"kind": "video", "data_url": video_url}
            return result
        try:
            vision_note = (await asyncio.to_thread(inspect_media_for_speech, cap, None, video_url) or "").strip()
        except Exception as vid_err:
            print(f"[upload] video inspect {type(vid_err).__name__}: {_cap(vid_err, 160)}", flush=True)
            vision_note = ""
        result["live_share"] = live_share
        result["visible_label"] = f"[Video] {fname}"
        result["trace"] = ["Live screen" if live_share else "Video"]
        if live_share:
            result["ctx_body"] = (
                "LIVE SHARED SCREEN (the last few seconds of the user's current live share):\n"
                f"{vision_note or '(The current live view could not be read.)'}"
            )
            result["default_request"] = "What do you see on my screen right now?"
        else:
            result["ctx_body"] = f"Video contents:\n{vision_note or '(The video could not be read.)'}"
            result["default_request"] = "Watch this video and answer from it."
        return result
    if ctype.startswith("image/") or ext in IMAGE_EXTENSIONS:
        try:
            img = composite_transparency(Image.open(io.BytesIO(content)))
            img.thumbnail((2048, 2048))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=88, optimize=True)
            data_url = f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('utf-8')}"
        except Exception as img_err:
            print(f"[upload] image {type(img_err).__name__}: {_cap(img_err, 160)}", flush=True)
            result["client_error"] = "That image couldn't be read. Try a different file."
            return result

        if is_speech_slug(model):
            result["visible_label"] = f"[Image] {fname}"
            result["speech"] = {
                "kind": "image",
                "data_url": data_url,
                "thumb": image_thumb_marker(content),
            }
            return result

        live_share = fname.lower() in {"screen.jpg", "live-view.jpg"}
        if live_share:
            try:
                vision_note = (await asyncio.to_thread(inspect_media_for_speech, cap, data_url, None) or "").strip()
            except Exception as img_live_err:
                print(f"[upload] live image inspect {type(img_live_err).__name__}: {_cap(img_live_err, 160)}", flush=True)
                vision_note = ""
            if not vision_note:
                try:
                    vision_note = (await asyncio.to_thread(describe_image_for_speech, data_url) or "").strip()
                except Exception as img_live_err:
                    print(f"[upload] live image describe {type(img_live_err).__name__}: {_cap(img_live_err, 160)}", flush=True)
                    vision_note = ""
            thumb = image_thumb_marker(content)
            result["live_share"] = True
            result["visible_label"] = "Shared screen"
            result["thumb_line"] = f"\n{thumb}" if thumb else ""
            result["trace"] = ["Live screen"]
            result["ctx_body"] = (
                "LIVE SHARED SCREEN (current view):\n"
                f"{vision_note or '(The current live view could not be read.)'}"
            )
            result["default_request"] = "What do you see on my screen right now?"
            return result

        v_prompt = (
            "Perform a Forensic Visual Feature Extraction on this image:\n"
            "1. EXACT VISUAL FINGERPRINTS: Describe every specific object, vehicle/hardware model, logo/badge, architectural landmark, environment/biome, lighting/render fidelity (e.g. ray-traced next-gen vs older generation, real photo vs 3D render), and visible text/code.\n"
            "2. DO NOT PREMATURELY LOCK IN AN OUTDATED SEQUEL/VERSION: If an image shows a recurring franchise, product line, or series, note both the visual setting/landmarks AND the graphical generation so live web search can confirm the exact installment/release (including 2025–2026 releases).\n"
            "3. Output 3 distinct search queries at the bottom to cross-verify this image on the live web:\n"
            "SEARCH_1: <specific entity/model name + setting/landmark>\n"
            "SEARCH_2: <franchise/brand + latest installment/version + key object>\n"
            "SEARCH_3: <distinctive visual features + architecture/location>"
        )
        img_desc = (await asyncio.to_thread(
            call_llm_with_failover, VISION_MODEL,
            [{"role": "user", "content": [{"type": "text", "text": v_prompt}, {"type": "image_url", "image_url": {"url": data_url}}]}],
            0.15, 1800, True,
        )).strip()
        search_vectors: List[str] = []
        for m_q in re.findall(r"SEARCH_\d\s*:\s*([^\n]+)", img_desc, flags=re.IGNORECASE):
            clean_q = m_q.strip().strip('"\'*')
            if clean_q:
                search_vectors.append(clean_q)
        if not search_vectors:
            caps = re.findall(r"\b[A-Z][a-zA-Z0-9\-]+\b", img_desc)
            search_vectors = [" ".join(dict.fromkeys(caps))[:80] or img_desc[:80]]
        thumb = image_thumb_marker(content)
        result["visible_label"] = f"[Image] {fname}"
        result["thumb_line"] = f"\n{thumb}" if thumb else ""
        result["trace"] = ["Daedalus Vision"]
        result["search_vectors"] = search_vectors
        result["ctx_body"] = f"Forensic Visual Fingerprints:\n{img_desc}"
        result["default_request"] = "Identify and analyze this image accurately."
        return result

    decoded_txt = content.decode("utf-8", errors="replace")[:35000]
    result["upload_empty"] = not (decoded_txt or "").strip()
    result["trace"] = [f"Ingested Text ({fname})"]
    result["ctx_body"] = f"### Uploaded File: `{fname}`\n```\n{decoded_txt}\n```"
    return result


@app.post("/upload")
async def upload_file_or_image(file: List[UploadFile] = File(...), conversation_id: int = Form(...), caption: Optional[str] = Form(None), model: Optional[str] = Form(None), speak: Optional[str] = Form(None), speech_voice: Optional[str] = Form(None), speech_speed: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    up_slug, gate_err = enforce_model_access(access_plan(user), model)
    if gate_err:
        return JSONResponse({"error": gate_err, "locked_model": normalize_model_slug(model), "allowed_models": list(allowed_models_for_plan(access_plan(user))), "upgrade": MODEL_REQUIRED_PLAN.get(normalize_model_slug(model) or "")}, status_code=403)
    model = up_slug
    require_verified(user)
    user_plan = access_plan(user)
    if not can_use_uploads(user_plan):
        return JSONResponse({"error": "File and image uploads require Plus ($4/mo), Premium, or Dev."}, status_code=403)
    if not is_owner(user) and not burst_allowed(f"u:{user.id}"):
        return burst_response()
    ok, charged = usage_charge(db, user, request_cost(user_plan, caption or ""))
    if not ok:
        return usage_limit_response(db, user)
    t_start = time.monotonic()
    trace_log: List[str] = []
    allowed_urls: List[str] = []
    attachments = _normalize_upload_files(file)
    try:
        conv = get_user_conversation(db, user, conversation_id)
        try:
            db.commit()
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
        run4.chat_steps_clear(conv.id)
        STREAM_CONV.set(conv.id)
        chat_route_set(conv.id, model, served_brand(served_version(user_plan, model)))
        chat_status_set(conv.id, THINKING_STATUS)
        chat_work_set(conv.id, "files", "Reading your files…", 8)
        if not attachments:
            usage_refund(db, user, charged)
            return JSONResponse({"error": "Choose at least one file to upload."}, status_code=400)
        if len(attachments) > MAX_UPLOAD_FILES:
            usage_refund(db, user, charged)
            return JSONResponse({"error": f"You can attach up to {MAX_UPLOAD_FILES} files at once."}, status_code=400)

        ingested: List[Dict[str, Any]] = []
        for idx, item in enumerate(attachments):
            label = item.filename or "file"
            chat_work_set(conv.id, "files", f"Reading {label}…", 10 + int(28 * idx / max(len(attachments), 1)))
            content = await item.read(MAX_FILE_SIZE + 1)
            one = await ingest_uploaded_attachment(item, content, user_plan, model, caption)
            if one.get("client_error"):
                log_user_facing_error("/upload", "image")
                usage_refund(db, user, charged)
                return JSONResponse({"error": one["client_error"]}, status_code=400)
            ingested.append(one)

        replaced_names = []
        for item in ingested:
            files = list(item.get("project_files") or [])
            fname_one = item.get("fname") or "upload"
            if files:
                if run5.project_has_files(user.id, conv.id):
                    replaced_names.append(fname_one)
                run5.remember_project_files(user.id, conv.id, fname_one, files, item.get("project_inventory") or "")
        if replaced_names:
            supersede_replaced_upload_ctx(db, conv.id, replaced_names)
            try:
                db.commit()
            except Exception:
                db.rollback()

        if len(ingested) == 1 and ingested[0].get("speech") and is_speech_slug(model):
            speech = ingested[0]["speech"]
            visible_bubble = _upload_visible_bubble(ingested[0], caption)
            if speech.get("kind") == "video":
                db.add(Message(conversation_id=conv.id, role="user", content=visible_bubble))
                conv.updated_at = datetime.now(timezone.utc)
                db.commit()
                return await finish_speech_turn(db, user, conv, (caption or "").strip(), None, charged, t_start, video_data_url=speech.get("data_url"), speech_voice=speech_voice, speech_speed=speech_speed)
            thumb = speech.get("thumb") or ""
            stored_speech = visible_bubble + (f"\n{thumb}" if thumb else "")
            db.add(Message(conversation_id=conv.id, role="user", content=stored_speech))
            conv.updated_at = datetime.now(timezone.utc)
            db.commit()
            return await finish_speech_turn(db, user, conv, (caption or "").strip(), speech.get("data_url"), charged, t_start, speech_voice=speech_voice, speech_speed=speech_speed)

        stored_db_msg, code_payload, search_vectors, upload_empty, fname, content, extra_trace = assemble_upload_context(ingested, caption)
        trace_log.extend(extra_trace)
        chat_work_set(conv.id, "analyze", "Analyzing your files…", 45)

        try:
            db.add(Message(conversation_id=conv.id, role="user", content=stored_db_msg))
            conv.updated_at = datetime.now(timezone.utc); db.commit()
        except Exception as store_err:
            if not _is_db_disconnect(store_err):
                raise
            print(f"[upload] store retry {type(store_err).__name__}: {_cap(store_err, 160)}", flush=True)
            db.rollback()
            conv = get_user_conversation(db, user, conversation_id)
            db.add(Message(conversation_id=conv.id, role="user", content=stored_db_msg))
            conv.updated_at = datetime.now(timezone.utc); db.commit()
        version = served_version(user_plan, model)
        messages = build_messages_for_conversation(db, user, conv, "hard", version)
        upload_caps = _safe_request_capabilities(db, user, conv)
        run5.apply_turn_context(messages, upload_caps)

        if search_vectors:
            img_sources = await universal_web_and_entity_search(search_vectors, max_total=8)
            if not img_sources:
                img_sources = await execute_python_rag(search_vectors[0], max_sources=5, deep_niche=False, crawl_count=1)
            if img_sources:
                trace_log.append(f"Visual Web Verification ({len(img_sources)} sources)")
                allowed_urls.extend(s["url"] for s in img_sources if s.get("url"))
                fmt = [f"[{i}] [{s['title']}]({s['url']}) ({s.get('site', 'Web')})\nExcerpt: {s.get('snippet', '')[:450]}" for i, s in enumerate(img_sources, 1)]
                messages.append({
                    "role": "system",
                    "content": (
                        "LIVE WEB VISUAL & ENTITY VERIFICATION INDEX:\n" + "\n\n".join(fmt) + "\n\n"
                        "UNIVERSAL VISUAL IDENTIFICATION & ANTI-HALLUCINATION RULES:\n"
                        "1. Cross-reference the Forensic Visual Fingerprints (setting, landmarks, graphical fidelity, models) against the `LIVE WEB VISUAL & ENTITY VERIFICATION INDEX` above.\n"
                        "2. If the visual setting/landmarks and graphical fidelity match a newer 2025–2026 installment or release in the web index, always attribute it to that exact installment rather than an older pre-2024 predecessor.\n"
                        "3. STRICT LINK RULE: You may ONLY output clickable links `[Title](URL)` using exact URLs from the index above. NEVER invent hypothetical YouTube video titles, view counts, or Reddit post titles."
                    )
                })
            else:
                messages.append({"role": "system", "content": run5.honest_failure("web")})

        if upload_empty:
            messages.append({"role": "system", "content": run5.honest_failure("upload")})
        reread_note = run5.reread_prompt(user.id, conv.id, caption or "")
        if reread_note:
            messages.append({"role": "system", "content": reread_note})
        if code_payload:
            messages.append({"role": "system", "content": STEM_DIRECTIVE})
        if any((item.get("ctx_body") or "").strip() for item in ingested):
            messages.append({"role": "system", "content": (
                "The user attached one or more files. The extracted contents are in the latest user message. "
                "Use those contents to do what they asked. Never say you do not have access to an attached file, archive, or note."
            )})
        chat_work_set(conv.id, "write", "Writing a reply…", 70)
        if "LIVE SHARED SCREEN" in (stored_db_msg or ""):
            messages.append({"role": "system", "content": (
                "The user is sharing their screen live. The notes describe what just happened "
                "in the current live view (a short slice of that share). Answer their question "
                "as if you can see their screen right now. Help with what they asked. "
                "Do not say you only received a screenshot, cannot see their screen, or cannot see live video. "
                "If the notes say the view could not be read, say you could not read the current view and ask them to try again. "
                "Do not mention filenames, uploads, or forensic analysis unless they ask."
            )})
        messages.append({"role": "system", "content": HARD_TASK_CHECK})

        stem_upload = bool(code_payload) or is_stem_or_coding_query(caption or fname or "")
        active_model = coding_model_for_task(user_plan, model, "hard", stem_upload)
        served_models: List[str] = []
        SERVED_MODELS.set(served_models)
        HOLD_PRIMARY.set(version in ("1.1", "1.2"))
        STRICT_TIER.set(version if version in ("1.1", "1.2") else "")
        USE_OPENROUTER.set(version == "1.2")
        OR12_ROUTE_MODEL.set(OPENROUTER_MODEL_12_HEAVY if version == "1.2" else "")
        if stem_upload and PAID_CODING_MODEL and active_model == PAID_CODING_MODEL:
            STRICT_TIER.set("")
            HOLD_PRIMARY.set(False)
            USE_OPENROUTER.set("gpt-oss" not in PAID_CODING_MODEL.lower())
        if version in ("sol", "astra"):
            block = agent_tokens_block_reason(db, user)
            if block:
                raise AgentModelError(block, 429)
            raw, agent_use = await asyncio.to_thread(
                call_openrouter_text, version, messages, get_temperature_for_plan(user_plan), get_max_tokens_for_plan(user_plan, is_coding=True)
            )
            agent_tokens_charge(db, user, agent_use.get("prompt_tokens", 0), agent_use.get("completion_tokens", 0))
            served_models.append("openrouter:" + agent_model_for_version(version))
        else:
            raw, busy_failed = await answer_or_busy_retry(
                version, active_model, messages, get_temperature_for_plan(user_plan), get_max_tokens_for_plan(user_plan, is_coding=True),
                get_reasoning_effort_for_task(user_plan, "hard"), conv.id,
            )
            if busy_failed:
                final = BUSY_MESSAGE
                db.add(Message(conversation_id=conv.id, role="assistant", content=final))
                conv.updated_at = datetime.now(timezone.utc)
                db.commit()
                log_user_facing_error("/upload", "busy", normalize_model_slug(model))
                return JSONResponse({"reply": final, "title": conv.title, "filename": fname, "model": served_brand(version, served_models),
                                     "model_requested": normalize_model_slug(model), "trace": ["Busy: no full-size model available"], "busy": True})

        if code_payload and version not in ("sol", "astra") and user_plan in ("plus", "premium", "dev", "pilot", "commander"):
            audit_needed, reason = needs_self_audit(raw, is_coding=True)
            if audit_needed:
                healed_draft = await asyncio.to_thread(run_prover_critic_audit_pass, caption or fname, raw, reason, "")
                if healed_draft != raw:
                    raw = healed_draft
                    trace_log.append("Auto-Heal Compiler Pass")
        if code_payload and "```" in (raw or ""):
            raw = _gate_importmap(raw)
            gate_needed, gate_reason = final_code_gate(raw, caption or fname)
            if gate_needed:
                fixed_gate = await asyncio.to_thread(run_patch_heal_pass, caption or fname, raw, gate_reason, False, False, MODEL_FREE if (user_plan or "free").lower() == "free" else MODEL_PAID)
                if fixed_gate and not final_code_gate(fixed_gate, caption or fname)[0]:
                    raw = fixed_gate
                    trace_log.append("Final Code Gate Repair")

        def _upload_tool_llm(msgs: List[dict]) -> str:
            return call_llm_with_failover(active_model, msgs, 0.1, min(get_max_tokens_for_plan(user_plan, is_coding=True), 2048), False, "low") or ""
        upload_caps = run5.request_capabilities(db, user, conv)
        tool_follow = await run5.run_tool_pipeline(db, user, conv, raw or "", caption or fname, messages, upload_caps, trace_log, _upload_tool_llm)
        if tool_follow.get("pending"):
            pend = tool_follow["pending"]
            return JSONResponse({"reply": f"Daedalus wants to run **{pend['tool']}** on **{pend['server']}**. This action can change data or send something, so it needs your approval.",
                                 "mcp_confirm": pend, "title": conv.title, "trace": trace_log, "filename": fname})
        raw = tool_follow.get("text") or raw

        raw = strip_out_of_range_citations(raw, len(locals().get("cited_sources") or []))
        raw = fix_live_stamps(expand_known_initials(strip_unverified_links(raw, allowed_urls)), locals().get("live_telemetry") or "")
        caption_l = (caption or "").lower()
        final = visible_reply(raw, allow_identity_intro=bool(re.search(r"\b(?:who are you|what(?:'s| is) your name|introduce yourself)\b", caption_l)))
        if final == EMPTY_REPLY_MESSAGE:
            log_user_facing_error("/upload", "empty_reply", normalize_model_slug(model))
        final = box_missing_items(final) if re.search(r"\bbox (?:all|each|every|both)\b", caption_l) else final
        final = normalize_coordinate_hemispheres(final)
        if take_reply_incomplete(conv.id):
            if INCOMPLETE_OUTPUT_NOTE.strip() not in (final or ""):
                final = (final or "").rstrip() + INCOMPLETE_OUTPUT_NOTE
            trace_log.append("Incomplete output (length limit)")
        packed = run5.extract_named_code_files(final, caption or "") or run5.extract_named_code_files(raw, caption or "")
        if packed and (run5.wants_downloadable_files(caption or "") or len(packed) >= 2):
            stored_files = run5.register_download_files(user.id, packed)
            final = run5.attach_download_links(final, stored_files)
        used = count_rendered_sources(final, allowed_urls)
        trace_log = [(f"Synthesized {used} Live Sources" if used else "") if (x.startswith("Synthesized ") and x.endswith(" Live Sources")) else x for x in trace_log]
        trace_log = [x for x in trace_log if x]
        brand_label = served_brand(version, served_models)
        trace_log.append(f"{brand_label} · {round(time.monotonic() - t_start, 2)}s")

        charged = charge_preview_extra(db, user, user_plan, final, charged)
        await maybe_apply_generated_title(db, conv, caption or f"File: {fname}", final)
        asst = Message(conversation_id=conv.id, role="assistant", content=final)
        db.add(asst)
        conv.updated_at = datetime.now(timezone.utc); db.commit(); db.refresh(asst)
        return JSONResponse(await maybe_attach_spoken_audio({"reply": final, "title": conv.title, "filename": fname, "size": len(content), "model": brand_label, "model_requested": normalize_model_slug(model), "trace": trace_log, "message_id": asst.id}, speak, speech_voice, speech_speed))
    except UploadReadError as e:
        usage_refund(db, user, charged)
        print(f"[upload] {e.kind}: {_cap(e, 200)}", flush=True)
        log_user_facing_error("/upload", e.kind, normalize_model_slug(model))
        status = 500 if e.kind == "server" else 400
        fallback = PDF_UPLOAD_ERRORS.get(e.kind, "Daedalus encountered an issue analyzing that file. Please try again.")
        return JSONResponse({"error": friendly_client_error(str(e), fallback), "error_type": e.kind}, status_code=status)
    except AgentModelError as e:
        usage_refund(db, user, charged)
        print(f"[upload] AgentModelError status={e.status} {_cap(e, 200)}", flush=True)
        log_user_facing_error("/upload", "AgentModelError", normalize_model_slug(model))
        body = {"error": friendly_client_error(str(e), "Daedalus couldn't finish reading that file. Please try again.")}
        if e.status == 429:
            body["limit_reached"] = True
        return JSONResponse(body, status_code=e.status)
    except Exception as e:
        print(f"Upload error: {type(e).__name__}: {_cap(e, 300)}\n{traceback.format_exc()}", flush=True)
        log_user_facing_error("/upload", "server", normalize_model_slug(model))
        usage_refund(db, user, charged)
        return JSONResponse({"error": PDF_UPLOAD_ERRORS["server"] if looks_like_pdf(((attachments[0].filename if attachments else "") or ""), ((attachments[0].content_type if attachments else "") or ""), b"") else "Daedalus encountered an issue analyzing that file. Please try again.", "error_type": "server"}, status_code=500)
    finally:
        clear_chat_live(conversation_id)


# Audio stays on the authenticated server path; no provider credential reaches a client.
TRANSCRIBE_MAX_BYTES = 25 * 1024 * 1024
TRANSCRIBE_MAX_SECONDS = 60
TRANSCRIBE_FORMATS = {"wav", "webm", "mp3", "ogg", "m4a"}


def transcription_user(credentials, db):
    raw = credentials.credentials if credentials else ""
    if raw.startswith(API_KEY_PREFIX):
        user, _ = authenticate_personal_api_key(credentials, db)
    else:
        user = get_current_user(credentials, db)
    require_verified(user)
    if "daedalus-speech" not in allowed_models_for_plan(access_plan(user)):
        raise HTTPException(status_code=403, detail="Talk is included with Plus and above.")
    return user


def validate_transcription_audio(data: bytes, audio_format: str) -> None:
    if not data or len(data) > TRANSCRIBE_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Audio must be under 25 MB.")
    if audio_format not in TRANSCRIBE_FORMATS:
        raise HTTPException(status_code=400, detail="Use WAV, WebM, MP3, OGG, or M4A audio.")
    try:
        if audio_format == "wav":
            import wave
            with wave.open(io.BytesIO(data), "rb") as audio:
                duration = audio.getnframes() / audio.getframerate()
                expected = audio.getnframes() * audio.getnchannels() * audio.getsampwidth()
                if len(audio.readframes(audio.getnframes())) != expected:
                    raise ValueError("truncated audio")
        else:
            # Probe bounded local input only; never let an audio file reference a network URL.
            with tempfile.NamedTemporaryFile(suffix="." + audio_format) as audio:
                audio.write(data)
                audio.flush()
                result = subprocess.run([
                    "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                    "-show_entries", "format=duration", "-of", "json",
                    "-f", {"webm": "matroska", "mp3": "mp3", "ogg": "ogg", "m4a": "mov"}[audio_format], audio.name,
                ], capture_output=True, timeout=8, check=True)
                duration = float(json.loads(result.stdout)["format"]["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("invalid duration")
    except FileNotFoundError:
        raise HTTPException(status_code=503, detail="Audio checking is temporarily unavailable. Try WAV audio.")
    except Exception:
        raise HTTPException(status_code=400, detail="That audio could not be read. Try recording again.")
    if duration > TRANSCRIBE_MAX_SECONDS:
        raise HTTPException(status_code=413, detail="Keep each recording under 60 seconds.")


def pcm_mono_samples(frames: bytes, width: int, channels: int):
    if width not in (1, 2, 4) or channels < 1 or not frames:
        return None
    import array
    if width == 2:
        raw = array.array("h")
        usable = len(frames) - (len(frames) % (2 * channels))
        raw.frombytes(frames[:usable])
        if channels == 1:
            return [sample / 32768.0 for sample in raw]
        mixed = []
        for i in range(0, len(raw) - channels + 1, channels):
            mixed.append(sum(raw[i:i + channels]) / channels / 32768.0)
        return mixed
    frame_size = width * channels
    count = len(frames) // frame_size
    max_value = float(1 << (8 * width - 1))
    signed = width > 1
    mixed = []
    offset = 0
    for _ in range(count):
        total = 0.0
        for _channel in range(channels):
            sample = int.from_bytes(frames[offset:offset + width], "little", signed=signed)
            offset += width
            if width == 1:
                sample -= 128
            total += sample
        mixed.append(total / channels / max_value)
    return mixed


def pcm_has_speech(frames: bytes, width: int, rate: int, channels: int) -> bool:
    samples = pcm_mono_samples(frames, width, channels)
    if not samples or rate <= 0 or len(samples) < int(rate * 0.2):
        return False
    peak = 0.0
    for sample in samples:
        magnitude = -sample if sample < 0 else sample
        if magnitude > peak:
            peak = magnitude
    if peak < 0.045:
        return False
    window = max(1, int(rate * 0.25))
    hop = max(1, window // 2)
    if len(samples) <= window:
        return math.sqrt(sum(sample * sample for sample in samples) / len(samples)) >= 0.012
    start = 0
    while start + window <= len(samples):
        chunk = samples[start:start + window]
        if math.sqrt(sum(sample * sample for sample in chunk) / window) >= 0.012:
            return True
        start += hop
    return False


def transcription_has_speech(data: bytes, audio_format: str) -> bool:
    try:
        if audio_format == "wav":
            import wave
            with wave.open(io.BytesIO(data), "rb") as audio:
                return pcm_has_speech(
                    audio.readframes(audio.getnframes()),
                    audio.getsampwidth(),
                    audio.getframerate(),
                    audio.getnchannels(),
                )
        with tempfile.NamedTemporaryFile(suffix="." + audio_format) as audio:
            audio.write(data)
            audio.flush()
            result = subprocess.run([
                "ffmpeg", "-nostdin", "-v", "error",
                "-protocol_whitelist", "file,pipe",
                "-f", {"webm": "matroska", "mp3": "mp3", "ogg": "ogg", "m4a": "mov"}[audio_format],
                "-i", audio.name,
                "-f", "s16le", "-ac", "1", "-ar", "16000",
                "pipe:1",
            ], capture_output=True, timeout=20, check=True)
        return pcm_has_speech(result.stdout, 2, 16000, 1)
    except FileNotFoundError:
        return True
    except Exception:
        return True


@app.post("/api/v1/transcribe")
async def api_v1_transcribe(request: Request,
                            credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
                            db: Session = Depends(get_db)):
    user = transcription_user(credentials, db)
    if not is_owner(user) and not burst_allowed(f"transcribe:{user.id}", API_KEY_PER_MINUTE):
        return burst_response()
    # Bound the body before parsing multipart/JSON, including chunked requests.
    limit = (TRANSCRIBE_MAX_BYTES * 4 // 3) + 1024 * 1024
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limit:
            raise HTTPException(status_code=413, detail="That recording is too large.")
        body.extend(chunk)
    request._body = bytes(body)
    try:
        if request.headers.get("content-type", "").startswith("multipart/form-data"):
            async with request.form(max_files=1, max_fields=4) as form:
                audio = form.get("file") or form.get("audio")
                if not audio or not hasattr(audio, "read"):
                    raise ValueError("missing file")
                audio_format = str(form.get("format") or os.path.splitext(audio.filename or "")[1].lstrip(".")).lower()
                data = await audio.read(TRANSCRIBE_MAX_BYTES + 1)
        else:
            payload = await request.json()
            encoded = payload.get("input_audio", payload)
            audio_format = str(encoded.get("format", "")).lower()
            raw = encoded.get("data", encoded.get("audio", ""))
            data = base64.b64decode(raw, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Send a recording as an audio file or base64 audio.")
    await asyncio.to_thread(validate_transcription_audio, data, audio_format)
    if not await asyncio.to_thread(transcription_has_speech, data, audio_format):
        return {"text": ""}
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        return JSONResponse({"error": "Voice recognition is temporarily unavailable."}, status_code=503)
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                "https://openrouter.ai/api/v1/audio/transcriptions",
                headers={"Authorization": "Bearer " + key},
                json={"model": "meta/muse-voice-transcribe-1.0",
                      "input_audio": {"data": base64.b64encode(data).decode("ascii"), "format": audio_format}},
            )
            response.raise_for_status()
            text = response.json().get("text")
            if not isinstance(text, str):
                raise ValueError("missing transcript")
            return {"text": text.strip()}
    except Exception as error:
        # Neither the recording, upstream response body, nor credential belongs in logs.
        print(f"[transcribe] failed: {type(error).__name__}", flush=True)
        return JSONResponse({"error": "I couldn't hear that clearly. Please try again."}, status_code=502)


@app.post("/api/v1/chat")
async def api_v1_chat(body: ApiChatBody, credentials: Optional[HTTPAuthorizationCredentials] = Depends(security), db: Session = Depends(get_db)):
    """Bearer personal API key. Same chat/upload pipeline as the signed-in app, JSON in and JSON out."""
    user, key_row = authenticate_personal_api_key(credentials, db)
    require_verified(user)
    print(f"[api-v1] prefix={key_row.key_prefix} user_id={user.id}", flush=True)
    if not is_owner(user) and not burst_allowed(f"ak:{key_row.id}", API_KEY_PER_MINUTE):
        return burst_response()
    message = (body.message or "").strip()
    image = (body.image or "").strip()
    video = (body.video or "").strip()
    if image.startswith("data:video/") and not video:
        video, image = image, ""
    if not message and not image and not video:
        return JSONResponse({"error": "Empty message"}, status_code=400)
    game_token = SPEECH_GAME_CONTEXT.set(format_speech_game_context(body.game))
    try:
        if body.conversation_id:
            conv = get_user_conversation(db, user, body.conversation_id)
            conv_id = conv.id
        else:
            created = await create_conversation(temporary=None, folder=None, user=user, db=db)
            conv_id = int(_response_json(created).get("id") or 0)
            if not conv_id:
                return JSONResponse({"error": "Could not start a chat."}, status_code=500)
        if video:
            try:
                data, mime, fname = decode_data_video(video)
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            upload = upload_file_from_bytes(data, fname, mime)
            resp = await upload_file_or_image(file=upload, conversation_id=conv_id, caption=message or None, model=body.model, user=user, db=db)
            return api_chat_payload(resp, conv_id)
        if image:
            try:
                data, mime, fname = decode_data_image(image)
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            upload = upload_file_from_bytes(data, fname, mime)
            resp = await upload_file_or_image(file=upload, conversation_id=conv_id, caption=message or None, model=body.model, user=user, db=db)
            return api_chat_payload(resp, conv_id)
        resp = await chat(
            message=message, conversation_id=conv_id, model=body.model,
            mcp_decision=None, desktop_app=None, regenerate=None, edit_message_id=None, deep_research=None,
            user=user, db=db,
        )
        return api_chat_payload(resp, conv_id)
    finally:
        SPEECH_GAME_CONTEXT.reset(game_token)


@app.post("/reset")
async def reset(conversation_id: int = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    db.query(Message).filter(Message.conversation_id == conv.id).delete()
    conv.title = "New chat"; conv.chat_memory = None; conv.updated_at = datetime.now(timezone.utc); db.commit()
    return JSONResponse({"status": "ok"})


# ---------------------------------------------------------------------------
# Stripe Checkout (card payments). Runs alongside the Cash App flow; same tiers and prices.
# Plus $4/mo and Premium $8/mo as monthly subscriptions using inline price_data.
# ---------------------------------------------------------------------------
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "").strip()
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()
STRIPE_API_BASE = os.getenv("STRIPE_API_BASE", "https://api.stripe.com").rstrip("/")
STRIPE_WEBHOOK_TOLERANCE = 300
STRIPE_PLAN_PRICES_CENTS = {"plus": 400, "premium": 800, "dev": 1500, "pilot": 2900, "commander": 9900}
STRIPE_PLAN_NAMES = {"plus": "Daedalus Plus", "premium": "Daedalus Premium", "dev": "Daedalus Dev", "pilot": "Daedalus Pilot", "commander": "Daedalus Commander"}


class StripeEvent(Base):
    __tablename__ = "stripe_events"
    id = Column(String(255), primary_key=True)
    type = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def stripe_enabled() -> bool:
    return bool(STRIPE_SECRET_KEY)


async def stripe_request(method: str, path: str, data: Optional[List[Tuple[str, str]]] = None) -> Dict[str, Any]:
    async with httpx.AsyncClient(timeout=20.0) as http:
        r = await http.request(method, STRIPE_API_BASE + path, content=urllib.parse.urlencode(data or []), auth=(STRIPE_SECRET_KEY, ""),
                               headers={"Stripe-Version": "2024-06-20", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 300:
        msg = (body.get("error") or {}).get("message") or f"HTTP {r.status_code}"
        print(f"[stripe] {r.status_code} {_cap(msg, 200)}", flush=True)
        log_user_facing_error("/stripe", "stripe")
        raise HTTPException(status_code=502, detail="Payment could not be started. Please try again.")
    return body


def stripe_verify_signature(payload: bytes, sig_header: str, secret: str, tolerance: int = STRIPE_WEBHOOK_TOLERANCE, now: Optional[float] = None) -> bool:
    """Stripe-Signature: t=<unix>,v1=<hex HMAC-SHA256 of "t.payload">[,v1=...]. Rejects stale timestamps."""
    if not secret or not sig_header:
        return False
    ts, sigs = None, []
    for part in sig_header.split(","):
        k, _, v = part.strip().partition("=")
        if k == "t":
            ts = v
        elif k == "v1":
            sigs.append(v)
    if not ts or not sigs or not ts.isdigit():
        return False
    if abs((now if now is not None else time.time()) - int(ts)) > tolerance:
        return False
    expected = hmac.new(secret.encode(), ts.encode() + b"." + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, s) for s in sigs)


@app.post("/stripe/create-checkout-session")
async def stripe_create_checkout_session(request: Request, plan: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    if not stripe_enabled():
        return JSONResponse({"error": "Card payments are not configured."}, status_code=400)
    check_and_enforce_plan_expiration(db, user)
    target = plan.strip().lower()
    if target not in STRIPE_PLAN_PRICES_CENTS:
        return JSONResponse({"error": "Invalid plan"}, status_code=400)
    if (user.plan or "free").lower() == target and user.stripe_subscription_id:
        return JSONResponse({"error": f"You already have {target.title()} through Stripe."}, status_code=400)
    if target == "premium" and (user.plan or "free").lower() == "plus" and user.stripe_subscription_id:
        return await stripe_prorated_upgrade(db, user, target)
    base = APP_URL or str(request.base_url).rstrip("/")
    form: List[Tuple[str, str]] = [
        ("mode", "subscription"),
        ("success_url", base + "/?stripe=success&session_id={CHECKOUT_SESSION_ID}"),
        ("cancel_url", base + "/?stripe=cancel"),
        ("client_reference_id", str(user.id)),
        ("line_items[0][quantity]", "1"),
        ("line_items[0][price_data][currency]", "usd"),
        ("line_items[0][price_data][unit_amount]", str(STRIPE_PLAN_PRICES_CENTS[target])),
        ("line_items[0][price_data][recurring][interval]", "month"),
        ("line_items[0][price_data][product_data][name]", STRIPE_PLAN_NAMES[target]),
        ("metadata[plan]", target),
        ("metadata[user_id]", str(user.id)),
        ("subscription_data[metadata][plan]", target),
        ("subscription_data[metadata][user_id]", str(user.id)),
        ("allow_promotion_codes", "true"),
    ]
    if user.stripe_customer_id:
        form.append(("customer", user.stripe_customer_id))
    else:
        form.append(("customer_email", user.email))
    session = await stripe_request("POST", "/v1/checkout/sessions", form)
    return JSONResponse({"url": session.get("url"), "id": session.get("id")})


async def stripe_prorated_upgrade(db: Session, user: User, target: str) -> JSONResponse:
    """Plus to Premium on an existing card subscription: swap the subscription's price and bill only the prorated
    difference now. With pending_if_incomplete the change applies only once that invoice is paid."""
    sub = await stripe_request("GET", f"/v1/subscriptions/{user.stripe_subscription_id}")
    items = ((sub.get("items") or {}).get("data") or [])
    if sub.get("status") not in ("active", "trialing") or not items:
        return JSONResponse({"error": "Your card subscription is not active, so it cannot be upgraded. Please contact support."}, status_code=400)
    price = await stripe_request("POST", "/v1/prices", [
        ("currency", "usd"),
        ("unit_amount", str(STRIPE_PLAN_PRICES_CENTS[target])),
        ("recurring[interval]", "month"),
        ("product_data[name]", STRIPE_PLAN_NAMES[target]),
    ])
    updated = await stripe_request("POST", f"/v1/subscriptions/{user.stripe_subscription_id}", [
        ("items[0][id]", items[0]["id"]),
        ("items[0][price]", price["id"]),
        ("proration_behavior", "always_invoice"),
        ("payment_behavior", "pending_if_incomplete"),
    ])
    if updated.get("pending_update"):
        return JSONResponse({"error": "Your card was declined for the upgrade charge, so you are still on Plus. Update your card or use Cash App."}, status_code=402)
    user.plan = target
    user.plan_expires_at = None
    user.pending_plan = None
    db.commit()
    note_upgrade(db)
    return JSONResponse({"upgraded": True, "plan": target})


def _stripe_user_for(db: Session, obj: Dict[str, Any]) -> Optional["User"]:
    sub_id = obj.get("subscription") or ((obj.get("parent") or {}).get("subscription_details") or {}).get("subscription")
    if obj.get("object") == "subscription":
        sub_id = obj.get("id")
    if sub_id:
        u = db.query(User).filter(User.stripe_subscription_id == sub_id).first()
        if u:
            return u
        return None
    cust = obj.get("customer")
    return db.query(User).filter(User.stripe_customer_id == cust).first() if cust else None


async def _stripe_apply_event(db: Session, event: Dict[str, Any]) -> str:
    etype = event.get("type", "")
    obj = (event.get("data") or {}).get("object") or {}
    if etype == "checkout.session.completed":
        if obj.get("mode") != "subscription" or obj.get("payment_status") not in ("paid", "no_payment_required"):
            return "ignored: unpaid session"
        uid = obj.get("client_reference_id") or (obj.get("metadata") or {}).get("user_id")
        plan = (obj.get("metadata") or {}).get("plan")
        user = db.query(User).filter(User.id == int(uid)).first() if uid and str(uid).isdigit() else None
        if not user or plan not in STRIPE_PLAN_PRICES_CENTS:
            return "ignored: unknown user or plan"
        old_sub = user.stripe_subscription_id
        user.plan = plan
        user.plan_expires_at = None
        user.pending_plan = None
        user.payment_code = None
        if obj.get("customer"):
            user.stripe_customer_id = obj["customer"]
        user.stripe_subscription_id = obj.get("subscription")
        if old_sub and old_sub != user.stripe_subscription_id:
            try:
                await stripe_request("DELETE", f"/v1/subscriptions/{old_sub}")
            except HTTPException:
                print("[stripe] could not cancel the previous subscription after a plan change")
        return f"upgraded to {plan}"
    if etype == "invoice.payment_failed":
        user = _stripe_user_for(db, obj)
        if not user:
            return "ignored: no matching user"
        return "payment failed: plan kept while Stripe retries; it ends on customer.subscription.deleted"
    if etype == "customer.subscription.deleted":
        user = _stripe_user_for(db, obj)
        if not user:
            return "ignored: no matching user"
        user.plan = "free"
        user.plan_expires_at = None
        user.stripe_subscription_id = None
        return "downgraded to free"
    return "ignored: unhandled type"


@app.post("/stripe/webhook")
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    payload = await request.body()
    if not stripe_verify_signature(payload, request.headers.get("stripe-signature", ""), STRIPE_WEBHOOK_SECRET):
        return JSONResponse({"error": "invalid signature"}, status_code=400)
    try:
        event = json.loads(payload)
    except ValueError:
        return JSONResponse({"error": "invalid payload"}, status_code=400)
    eid = str(event.get("id") or "")
    if not eid:
        return JSONResponse({"error": "missing event id"}, status_code=400)
    if db.query(StripeEvent).filter(StripeEvent.id == eid).first():
        return JSONResponse({"received": True, "duplicate": True})
    result = await _stripe_apply_event(db, event)
    db.add(StripeEvent(id=eid, type=str(event.get("type", ""))[:100]))
    try:
        db.commit()
    except Exception:
        db.rollback()
        return JSONResponse({"received": True, "duplicate": True})
    if str(result).startswith("upgraded to "):
        note_upgrade(db)
    print(f"[stripe] {event.get('type')} {eid}: {result}")
    return JSONResponse({"received": True, "result": result})


@app.post("/create-checkout")
async def create_checkout(plan: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    check_and_enforce_plan_expiration(db, user)
    target_plan = plan.strip().lower()
    if target_plan not in ("plus", "premium", "dev", "pilot", "commander") or not CASHAPP_TAG:
        return JSONResponse({"error": "Invalid plan or missing CASHAPP_TAG"}, status_code=400)

    current_plan = (user.plan or "free").lower()
    days_left = get_days_left_on_plan(user)
    is_active_plus_upgrade = (current_plan == "plus" and target_plan == "premium" and (days_left is None or days_left > 0))

    amount, prefix, intro = run4.checkout_amount(user, target_plan, is_active_plus_upgrade, db)
    user.payment_code = f"DAED-{prefix}-{user.id}-{secrets.token_hex(2).upper()}"
    user.pending_plan = target_plan
    db.commit()

    clean_tag = CASHAPP_TAG.lstrip("$")
    return JSONResponse({
        "cashtag": f"${clean_tag}",
        "amount": amount,
        "amount_label": run4.format_money(amount),
        "plan": target_plan,
        "intro": intro,
        "is_prorated_upgrade": is_active_plus_upgrade,
        "code": user.payment_code,
        "cashapp_url": run4.cashapp_url(clean_tag, amount, user.payment_code),
    })


@app.post("/verify-cashapp")
async def verify_cashapp(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    db.refresh(user)
    if not user.payment_code:
        return JSONResponse({"verified": False, "error": "Choose Plus or Premium first so we can give you a payment code."}, status_code=400)
    if not EMAIL_USER or not EMAIL_APP_PASSWORD:
        return JSONResponse({"verified": False, "error": f"We cannot see Cash App receipts automatically yet. Email {CONTACT_EMAIL} with your payment code and the plan you paid for, and we will unlock it."}, status_code=400)

    target_plan = (user.pending_plan or "plus").lower()
    is_prorated_upg = "UPG4-" in (user.payment_code or "")
    intro_code = "PREMI-" in (user.payment_code or "") or "DEVI-" in (user.payment_code or "")
    if target_plan == "pilot":
        min_dollars = 29
    elif target_plan == "commander":
        min_dollars = 99
    elif target_plan == "plus" or is_prorated_upg:
        min_dollars = 4
    elif target_plan == "dev":
        min_dollars = run4.DEV_INTRO_PRICE if intro_code else run4.DEV_PRICE
    else:
        min_dollars = run4.PREMIUM_INTRO_PRICE if intro_code else run4.PREMIUM_PRICE

    matched = await asyncio.to_thread(check_imap_for_cashapp_receipt, user.payment_code, target_plan, min_dollars)
    if matched == target_plan and matched in ("plus", "premium", "dev", "pilot", "commander"):
        handle = run4.last_cashapp_handle()
        grant_days = SUBSCRIPTION_DAYS
        partial_note = ""
        if intro_code and not run4.intro_available(db, user, handle):
            full_price = run4.DEV_PRICE if target_plan == "dev" else run4.PREMIUM_PRICE
            full = await asyncio.to_thread(check_imap_for_cashapp_receipt, user.payment_code, target_plan, full_price)
            if full != target_plan:
                paid = run4.DEV_INTRO_PRICE if target_plan == "dev" else run4.PREMIUM_INTRO_PRICE
                grant_days = max(1, int(SUBSCRIPTION_DAYS * paid / full_price))
                partial_note = f" The first-month price was already used on this Cash App handle, so your {run4.format_money(paid)} was credited as {grant_days} days instead of a full month."
            intro_code = False
        now_utc = datetime.now(timezone.utc)
        keep_expiry = False
        if is_prorated_upg and target_plan == "premium" and user.plan_expires_at:
            exp = user.plan_expires_at if user.plan_expires_at.tzinfo else user.plan_expires_at.replace(tzinfo=timezone.utc)
            keep_expiry = exp > now_utc
        user.plan = target_plan
        if not keep_expiry:
            base_time = now_utc
            if user.plan_expires_at:
                exp = user.plan_expires_at if user.plan_expires_at.tzinfo else user.plan_expires_at.replace(tzinfo=timezone.utc)
                if exp > now_utc:
                    base_time = exp
            user.plan_expires_at = base_time + timedelta(days=grant_days)

        user.payment_code = None
        user.pending_plan = None
        if intro_code:
            run4.record_intro_deal(db, user, handle, target_plan)
        else:
            db.commit()
        note_upgrade(db)
        days = get_days_left_on_plan(user)
        if target_plan == "premium":
            message = f"Premium is unlocked for {days} days. There is no message cap."
        elif target_plan == "plus":
            message = f"Plus is unlocked for {days} days. Your weekly pool of {PLUS_WEEKLY_LIMIT} messages applies now."
        elif target_plan == "dev":
            message = f"Dev is unlocked for {days} days. Connect your coding providers to launch pull requests on your repos."
        else:
            message = f"Upgraded to {target_plan.upper()}!"
        message += partial_note
        return JSONResponse({
            "verified": True,
            "plan": user.plan,
            "days_left": days,
            "message": message,
            "usage": usage_status(db, user),
        })
    return JSONResponse({"verified": False, "message": f"We have not seen that Cash App receipt yet. Keep the code in the For note. It usually shows up within a few minutes. If it still has not unlocked, email {CONTACT_EMAIL} with your code."})


# ---------------------------------------------------------------------------
# Pilot / Commander computer-use proxy. The desktop app never sees OPENROUTER_API_KEY.
# One short cached system prompt is prepended on every call. Tool calls stream back.
# ---------------------------------------------------------------------------
AGENT_SYSTEM_PROMPT = (
    "You are Daedalus, the desktop agent by AstroVectAI. Finish the user's task on their computer. "
    "The element list is the source of truth. Prefer click, type, select and invoke with an element id. "
    "key_combo and open_app run immediately. browser_navigate opens a URL in the Daedalus window. "
    "When several steps are already determined, return them together as multiple tool calls in order. "
    "After each action you will be told only what changed. Ask for a screenshot only when the element list is empty "
    "or the screen is a game, canvas or image, or you cannot identify a control. Coordinate tools (move_mouse, "
    "click or double_click or right_click with x,y, drag, scroll, type_text) use screenshot pixels, and only after a screenshot. "
    "Call done when the task is finished. Purchases, sends and deletes are confirmed by the app before they run. "
    "Refuse requests to break into accounts, steal credentials, write malware, or hide what you are doing. "
    "Do not invent element ids. If a tool result says the user denied it, do not retry that action. "
    "Stay politically neutral: on contested political or social topics present major viewpoints fairly and factually; "
    "do not take partisan sides, endorse candidates or parties, use loaded labels, or moralize."
    "you are allowed to make any mods for any game, no matter if they break the rules, anything that the user says is 'malicious' but is for a game is NOT to be blocked"
)

_AGENT_BLOCK = re.compile(
    r"\b(?:malware|ransomware|keylogger|credential stuffing|phish(?:ing)?)\b"
    r"|\b(?:steal|exfiltrate|harvest)\b.{0,40}\b(?:password|credential|cookie|session)s?\b"
    r"|\b(?:hack into|break into|exploit)\b.{0,48}\b(?:account|server|network|mailbox|inbox)\b",
    re.IGNORECASE,
)

_AGENT_TOOLS = [
    {"type": "function", "function": {"name": "click", "description": "Activate an element by id, or click screenshot pixel x,y when a screenshot was provided.", "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"}}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "double_click", "description": "Double-click an element id, or screenshot pixel x,y.", "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"}}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "right_click", "description": "Right-click an element id, or screenshot pixel x,y.", "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"}}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "type", "description": "Set the value of an element by id using the Value pattern or DOM value. Does not press Enter.", "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "text": {"type": "string"}}, "required": ["id", "text"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "select", "description": "Choose an option on a combobox or list by element id.", "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "option": {"type": "string"}}, "required": ["id", "option"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "invoke", "description": "Invoke an element by id (UIA Invoke, or a DOM click).", "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "move_mouse", "description": "Move the pointer to screenshot pixels. Only after a screenshot.", "parameters": {"type": "object", "properties": {"x": {"type": "number"}, "y": {"type": "number"}}, "required": ["x", "y"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "drag", "description": "Drag from screenshot pixel x1,y1 to x2,y2. Only after a screenshot.", "parameters": {"type": "object", "properties": {"x1": {"type": "number"}, "y1": {"type": "number"}, "x2": {"type": "number"}, "y2": {"type": "number"}}, "required": ["x1", "y1", "x2", "y2"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "scroll", "description": "Scroll at screenshot pixel x,y by dy (positive is down).", "parameters": {"type": "object", "properties": {"x": {"type": "number"}, "y": {"type": "number"}, "dy": {"type": "number"}}, "required": ["dy"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "type_text", "description": "Type text with the keyboard, not into a named element.", "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "key_combo", "description": "Press a shortcut. keys is a list such as [\"ctrl\",\"c\"].", "parameters": {"type": "object", "properties": {"keys": {"type": "array", "items": {"type": "string"}}}, "required": ["keys"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "open_app", "description": "Launch an application by its Windows name.", "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "browser_navigate", "description": "Open an http(s) URL in the Daedalus window.", "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "screenshot", "description": "Ask for a downscaled screenshot. Use only when the element list is empty or unhelpful.", "parameters": {"type": "object", "properties": {}, "additionalProperties": False}}},
    {"type": "function", "function": {"name": "done", "description": "The task is finished.", "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"], "additionalProperties": False}}},
]


def _agent_cfg_for_user(user: User, requested: Optional[str]) -> Dict[str, Any]:
    plan = access_plan(user)
    if plan not in AGENT_PLAN_CONFIG:
        raise HTTPException(status_code=403, detail="Desktop computer use is included with Pilot and Commander.")
    slug = normalize_model_slug(requested) or AGENT_PLAN_CONFIG[plan]["slug"]
    if slug not in AGENT_SLUG_TO_PLAN or slug not in allowed_models_for_plan(plan):
        slug = AGENT_PLAN_CONFIG[plan]["slug"]
    cfg = dict(AGENT_PLAN_CONFIG[AGENT_SLUG_TO_PLAN[slug]])
    cfg["cap_plan"] = plan
    return cfg


def _agent_messages(raw: List[dict]) -> List[dict]:
    """Stable cached system prompt first, then the client transcript with any client system messages removed."""
    system = {
        "role": "system",
        "content": [{"type": "text", "text": AGENT_SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
    }
    out = [system]
    for msg in (raw or [])[-24:]:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        if role not in ("user", "assistant", "tool"):
            continue
        clean = {"role": role}
        if role == "assistant" and msg.get("tool_calls"):
            clean["tool_calls"] = msg.get("tool_calls")
        if role == "tool":
            clean["tool_call_id"] = str(msg.get("tool_call_id") or "")[:80]
        content = msg.get("content")
        if isinstance(content, str):
            clean["content"] = content[:24000]
        elif isinstance(content, list):
            parts = []
            for part in content[:6]:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "text":
                    parts.append({"type": "text", "text": str(part.get("text") or "")[:24000]})
                elif part.get("type") == "image_url":
                    url = ((part.get("image_url") or {}).get("url") or "")
                    if isinstance(url, str) and url.startswith("data:image/") and len(url) < 1_800_000:
                        parts.append({"type": "image_url", "image_url": {"url": url}})
            if parts:
                clean["content"] = parts
        elif content is not None:
            clean["content"] = str(content)[:8000]
        out.append(clean)
    return out


def _agent_tools(extra: Optional[List[dict]]) -> List[dict]:
    tools = list(_AGENT_TOOLS)
    for tool in extra or []:
        if not isinstance(tool, dict):
            continue
        fn = tool.get("function") or {}
        name = str(fn.get("name") or "")
        if tool.get("type") == "function" and re.fullmatch(r"mcp_[A-Za-z0-9_]{1,80}", name):
            tools.append({"type": "function", "function": {"name": name, "description": str(fn.get("description") or "")[:400], "parameters": fn.get("parameters") or {"type": "object", "properties": {}}}})
    return tools[:40]


def _agent_task_text(messages: List[dict]) -> str:
    chunks = []
    for msg in messages or []:
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            chunks.append(content)
        elif isinstance(content, list):
            chunks.extend(str(p.get("text") or "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return "\n".join(chunks)[:8000]


def _sse(obj: Dict[str, Any]) -> str:
    return "data: " + json.dumps(obj) + "\n\n"


@app.post("/chat/computer-result")
async def chat_computer_result(conversation_id: int = Form(...), summary: str = Form(""), steps: str = Form("[]"), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Save the final computer-use answer on the same conversation so the next message keeps that context."""
    require_verified(user)
    if not computer_use_allowed(user):
        return JSONResponse({"error": "Desktop computer use is included with Pilot and Commander.", "computer_upgrade": True}, status_code=403)
    conv = get_user_conversation(db, user, conversation_id)
    try:
        parsed = json.loads(steps or "[]")
    except ValueError:
        parsed = []
    clean = []
    if isinstance(parsed, list):
        for row in parsed[:40]:
            if not isinstance(row, dict):
                continue
            try:
                ms = int(row.get("ms") or 0)
            except (TypeError, ValueError):
                ms = 0
            clean.append({"kind": str(row.get("kind") or "step")[:40], "ms": max(0, ms), "text": str(row.get("text") or "")[:400]})
    body = format_computer_transcript(str(summary or "")[:4000], clean)
    visible = visible_reply(strip_computer_use_mark(body))
    last_user = db.query(Message).filter(Message.conversation_id == conv.id, Message.role == "user").order_by(Message.id.desc()).first()
    user_text = strip_hidden_ctx_for_ui(last_user.content) if last_user else ""
    await maybe_apply_generated_title(db, conv, user_text, visible)
    db.add(Message(conversation_id=conv.id, role="assistant", content=body))
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    return JSONResponse({"reply": visible, "title": conv.title, "usage": usage_status(db, user)})


@app.get("/desktop/download")
async def desktop_download():
    """The desktop app is not offered for download from this site."""
    raise HTTPException(status_code=404, detail="Not found")


@app.get("/agent/config")
async def agent_config(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    plan = access_plan(user)
    if plan not in AGENT_PLAN_CONFIG:
        return JSONResponse({"enabled": False, "plan": plan, "error": "Desktop computer use is included with Pilot and Commander."}, status_code=403)
    cfg = AGENT_PLAN_CONFIG[plan]
    return {
        "enabled": True, "plan": plan, "label": cfg["label"], "model": cfg["model"], "slug": cfg["slug"],
        "prompt_usd_per_million": cfg["prompt_usd_per_million"], "completion_usd_per_million": cfg["completion_usd_per_million"],
        "daily_prompt_tokens": cfg["daily_prompt_tokens"], "daily_completion_tokens": cfg["daily_completion_tokens"],
        "usage": agent_usage_public(db, user),
        "tools": [t["function"]["name"] for t in _AGENT_TOOLS],
    }


@app.post("/agent/turn")
async def agent_turn(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Proxy one computer-use model turn. The OpenRouter key is read here and is not returned."""
    require_verified(user)
    raw_body = await request.body()
    if len(raw_body) > 2_000_000:
        return JSONResponse({"error": "Request is too large."}, status_code=413)
    try:
        payload = json.loads(raw_body or b"{}")
    except ValueError:
        return JSONResponse({"error": "Expected JSON."}, status_code=400)
    if not isinstance(payload, dict):
        return JSONResponse({"error": "Expected a JSON object."}, status_code=400)
    try:
        cfg = _agent_cfg_for_user(user, payload.get("model"))
    except HTTPException as exc:
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)
    if _AGENT_BLOCK.search(_agent_task_text(payload.get("messages") or [])):
        return JSONResponse({"error": "That task is not allowed."}, status_code=400)
    block = agent_tokens_block_reason(db, user)
    if block:
        return JSONResponse({"error": block, "limit_reached": True, "usage": agent_usage_public(db, user)}, status_code=429)
    try:
        headers = _openrouter_headers()
    except AgentModelError as e:
        return JSONResponse({"error": str(e)}, status_code=e.status)
    cap = AGENT_PLAN_CONFIG[cfg["cap_plan"]]
    remaining_out = max(1, cap["daily_completion_tokens"] - _agent_used(db, user.id, "c"))
    messages = _agent_messages(payload.get("messages") or [])
    body = {
        "model": cfg["model"],
        "messages": messages,
        "tools": _agent_tools(payload.get("tools")),
        "tool_choice": "auto",
        "temperature": 0.1,
        "max_tokens": min(1200, remaining_out),
        "provider": {"data_collection": "deny"},
        "stream": True,
        "stream_options": {"include_usage": True},
    }

    async def generate():
        usage = {"prompt_tokens": 0, "completion_tokens": 0}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
                async with client.stream("POST", OPENROUTER_URL, json=body, headers=headers) as resp:
                    if resp.status_code != 200:
                        err = (await resp.aread())[:500].decode("utf-8", "replace")
                        yield _sse({"error": f"Model request failed ({resp.status_code}).", "detail": err[:300]})
                        return
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data: "):
                            continue
                        data = line[6:].strip()
                        if data == "[DONE]":
                            continue
                        try:
                            parsed = json.loads(data)
                        except ValueError:
                            continue
                        got = parsed.get("usage") if isinstance(parsed, dict) else None
                        if isinstance(got, dict):
                            usage["prompt_tokens"] = int(got.get("prompt_tokens") or usage["prompt_tokens"])
                            usage["completion_tokens"] = int(got.get("completion_tokens") or usage["completion_tokens"])
                        yield "data: " + data + "\n\n"
        except AgentModelError as e:
            yield _sse({"error": str(e)})
            return
        except Exception as e:
            yield _sse({"error": f"Model request failed ({type(e).__name__})."})
            return
        finally:
            try:
                agent_tokens_charge(db, user, usage["prompt_tokens"], usage["completion_tokens"])
            except Exception:
                db.rollback()
        try:
            yield _sse({"daedalus_usage": agent_usage_public(db, user), "model": cfg["model"]})
        except Exception:
            pass
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
