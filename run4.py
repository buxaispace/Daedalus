"""Run 4 features: pluggable search, agent steps, Dev coding providers, routines, pricing.

Imported by main.py. Models are registered onto main.Base from register_models().
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint


SEARXNG_URL = (os.getenv("SEARXNG_URL") or "").strip().rstrip("/")
BRAVE_SEARCH_API_KEY = (os.getenv("BRAVE_SEARCH_API_KEY") or "").strip()
CURSOR_API_BASE = (os.getenv("CURSOR_API_BASE") or "https://api.cursor.com").strip().rstrip("/")
DAEDALUS_GITHUB_REPO = (os.getenv("DAEDALUS_GITHUB_REPO") or "https://github.com/buxaispace/Daedalus").strip()
CURSOR_OWNER_API_KEY = (os.getenv("CURSOR_OWNER_API_KEY") or os.getenv("CURSOR_API_KEY") or "").strip()
AGENT_MAX_STEPS = max(1, int(os.getenv("AGENT_MAX_STEPS", "6") or "6"))
AGENT_MAX_SEARCHES = max(1, int(os.getenv("AGENT_MAX_SEARCHES", "3") or "3"))
AGENT_MAX_READS = max(1, int(os.getenv("AGENT_MAX_READS", "3") or "3"))
ROUTINE_TICK_SECONDS = max(15, int(os.getenv("ROUTINE_TICK_SECONDS", "60") or "60"))
HEALTH_CHECK_HOURS = max(1, int(os.getenv("HEALTH_CHECK_HOURS", "24") or "24"))

PLUS_PRICE = 4.0
PREMIUM_PRICE = 8.0
PREMIUM_INTRO_PRICE = 4.5
DEV_PRICE = 15.0
DEV_INTRO_PRICE = 7.5
PLUS_PREMIUM_UPGRADE = 4.0

ROUTINE_CAPS = {"free": 1, "plus": 3, "premium": 8, "dev": 15, "pilot": 8, "commander": 8}

JULES_API_BASE = (os.getenv("JULES_API_BASE") or "https://jules.googleapis.com/v1alpha").strip().rstrip("/")
DEVIN_API_BASE = (os.getenv("DEVIN_API_BASE") or "https://api.devin.ai").strip().rstrip("/")
# Cursor first, then the other connected public APIs. Codex stays out: no API-key REST API.
CODING_PROVIDER_ORDER = ("cursor", "copilot", "jules", "devin")
CODING_PROVIDERS = (
    {"slug": "cursor", "name": "Cursor Cloud Agents", "enabled": True,
     "needs": "api_key", "hint": "Cursor API key from cursor.com/settings. Launches a cloud agent that opens a pull request on a repo you own."},
    {"slug": "copilot", "name": "GitHub Copilot coding agent", "enabled": True,
     "needs": "github_token", "hint": "A GitHub token that can create issues on your repos. Copilot coding agent is assigned the issue and opens a PR. Never merges."},
    {"slug": "jules", "name": "Google Jules", "enabled": True,
     "needs": "api_key", "hint": "Jules API key from jules.google.com. Sessions use the public v1alpha API (x-goog-api-key) and AUTO_CREATE_PR. Never merges."},
    {"slug": "codex", "name": "OpenAI Codex", "enabled": False,
     "needs": "api_key",
     "hint": "Codex Cloud Tasks is not a public API-key REST API (ChatGPT session / chatgpt.com/backend-api/wham). Disabled until OpenAI ships a documented API-key endpoint."},
    {"slug": "devin", "name": "Devin", "enabled": True,
     "needs": "api_key", "hint": "Devin API key. Enterprise keys use api.devin.ai/v3; personal keys use POST /v1/sessions. Opens a pull request; never merges."},
)

_LAUNCH_PENDING: Dict[str, Dict[str, Any]] = {}
_LAUNCH_TTL = 600.0
_CHAT_STEPS: Dict[int, List[Dict[str, Any]]] = {}
_CHAT_STEPS_LOCK = threading.Lock()
_LAST_CASHAPP_HANDLE = ""
_SCHEDULER_STARTED = False

# Filled by register_models / bind_app
CodingCredential = None  # type: ignore
CodingLaunch = None  # type: ignore
CodingContext = None  # type: ignore
UserRoutine = None  # type: ignore
IntroDeal = None  # type: ignore
HealthCheckRun = None  # type: ignore
_APP = None
_MAIN = None


def bind_app(app, main_mod) -> None:
    global _APP, _MAIN
    _APP = app
    _MAIN = main_mod


def register_models(Base):
    """SQLAlchemy tables for Dev keys, launches, routines, intro deals, and health checks."""
    global CodingCredential, CodingLaunch, CodingContext, UserRoutine, IntroDeal, HealthCheckRun

    class _CodingCredential(Base):
        __tablename__ = "coding_credentials"
        __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_coding_user_provider"),)
        id = Column(Integer, primary_key=True)
        user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
        provider = Column(String(32), nullable=False)
        secret_enc = Column(Text, nullable=False)
        label = Column(String(80), nullable=True)
        created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
        updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    class _CodingLaunch(Base):
        __tablename__ = "coding_launches"
        id = Column(Integer, primary_key=True)
        user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
        provider = Column(String(32), nullable=False)
        repo = Column(String(240), nullable=False)
        prompt = Column(Text, nullable=False)
        status = Column(String(32), nullable=False, default="pending")
        remote_id = Column(String(120), nullable=True)
        pr_url = Column(String(500), nullable=True)
        detail = Column(Text, nullable=True)
        created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    class _CodingContext(Base):
        __tablename__ = "coding_contexts"
        __table_args__ = (UniqueConstraint("user_id", "repo", name="uq_coding_context_user_repo"),)
        id = Column(Integer, primary_key=True)
        user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
        repo = Column(String(240), nullable=False)
        goal = Column(Text, nullable=True)
        last_provider = Column(String(32), nullable=True)
        last_prompt = Column(Text, nullable=True)
        updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    class _UserRoutine(Base):
        __tablename__ = "user_routines"
        id = Column(Integer, primary_key=True)
        user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
        title = Column(String(120), nullable=False)
        prompt = Column(Text, nullable=False)
        interval_hours = Column(Integer, nullable=False, default=24)
        paused = Column(Boolean, default=False)
        next_run_at = Column(DateTime, nullable=False)
        last_run_at = Column(DateTime, nullable=True)
        last_status = Column(String(40), nullable=True)
        created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    class _IntroDeal(Base):
        __tablename__ = "intro_deals"
        __table_args__ = (UniqueConstraint("handle_hash", name="uq_intro_handle"),)
        id = Column(Integer, primary_key=True)
        user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
        handle_hash = Column(String(64), nullable=False)
        plan = Column(String(32), nullable=False)
        created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    class _HealthCheckRun(Base):
        __tablename__ = "health_check_runs"
        id = Column(Integer, primary_key=True)
        started_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
        finished_at = Column(DateTime, nullable=True)
        ok = Column(Boolean, default=False)
        passed = Column(Integer, default=0)
        failed = Column(Integer, default=0)
        summary = Column(Text, nullable=True)

    CodingCredential = _CodingCredential
    CodingLaunch = _CodingLaunch
    CodingContext = _CodingContext
    UserRoutine = _UserRoutine
    IntroDeal = _IntroDeal
    HealthCheckRun = _HealthCheckRun
    return {
        "CodingCredential": CodingCredential,
        "CodingLaunch": CodingLaunch,
        "CodingContext": CodingContext,
        "UserRoutine": UserRoutine,
        "IntroDeal": IntroDeal,
        "HealthCheckRun": HealthCheckRun,
    }


def extra_user_columns() -> List[Tuple[str, str, str]]:
    return [
        ("users", "intro_deal_used", "BOOLEAN"),
        ("users", "cashapp_handle", "VARCHAR(80)"),
    ]


# ---------------------------------------------------------------------------
# Live agent steps (polled with /chat/status)
# ---------------------------------------------------------------------------
def chat_steps_clear(conv_id: int) -> None:
    with _CHAT_STEPS_LOCK:
        _CHAT_STEPS.pop(int(conv_id), None)


def chat_steps_add(conv_id: int, kind: str, text: str) -> None:
    row = {"kind": (kind or "step")[:32], "text": (text or "")[:240], "ts": time.time()}
    with _CHAT_STEPS_LOCK:
        bucket = _CHAT_STEPS.setdefault(int(conv_id), [])
        bucket.append(row)
        if len(bucket) > 24:
            del bucket[:-24]


def chat_steps_get(conv_id: int) -> List[Dict[str, Any]]:
    with _CHAT_STEPS_LOCK:
        return list(_CHAT_STEPS.get(int(conv_id), []))


# ---------------------------------------------------------------------------
# Pricing / first-month deals
# ---------------------------------------------------------------------------
def _plan_key(plan: str) -> str:
    return (plan or "free").strip().lower()


def plan_is_unlimited(plan: str) -> bool:
    return _plan_key(plan) in ("premium", "dev", "pilot", "commander")


def plan_is_dev(plan: str) -> bool:
    return _plan_key(plan) == "dev"


def coding_allowed(user) -> bool:
    """Dev-tier gate. Uses the shared plan resolver so owner testing plans are respected."""
    if _MAIN and hasattr(_MAIN, "resolve_plan"):
        plan = _MAIN.resolve_plan(user)
    else:
        plan = _plan_key(getattr(user, "plan", "free"))
    return plan == "dev"


def format_money(amount: float) -> str:
    n = float(amount)
    if abs(n - round(n)) < 1e-9:
        return str(int(round(n)))
    return f"{n:.2f}"


def handle_hash(handle: str) -> str:
    raw = re.sub(r"[^a-z0-9]", "", (handle or "").strip().lower().lstrip("$"))
    if not raw:
        return ""
    return hashlib.sha256(("intro|" + raw).encode()).hexdigest()


def cashapp_sender_handle(text: str) -> str:
    """$Cashtag or sender name from a Cash App receipt body."""
    blob = text or ""
    tag = re.search(r"\$([A-Za-z][A-Za-z0-9_]{1,24})", blob)
    if tag and tag.group(1).lower() not in ("cashtag",):
        return "$" + tag.group(1)
    m = re.search(r"([A-Za-z][A-Za-z0-9 .'_-]{1,40})\s+sent you", blob, re.I)
    if m:
        return m.group(1).strip()
    return ""


def set_last_cashapp_handle(handle: str) -> None:
    global _LAST_CASHAPP_HANDLE
    _LAST_CASHAPP_HANDLE = (handle or "").strip()


def last_cashapp_handle() -> str:
    return _LAST_CASHAPP_HANDLE


def intro_available(db, user, handle: str = "") -> bool:
    if getattr(user, "intro_deal_used", False):
        return False
    digest = handle_hash(handle)
    if digest and IntroDeal is not None:
        taken = db.query(IntroDeal).filter(IntroDeal.handle_hash == digest).first()
        if taken:
            return False
    return True


def record_intro_deal(db, user, handle: str, plan: str) -> None:
    user.intro_deal_used = True
    if handle:
        user.cashapp_handle = handle[:80]
    digest = handle_hash(handle) or hashlib.sha256(("acct|" + str(user.id)).encode()).hexdigest()
    if IntroDeal is not None:
        existing = db.query(IntroDeal).filter(IntroDeal.handle_hash == digest).first()
        if existing is None:
            db.add(IntroDeal(user_id=user.id, handle_hash=digest, plan=_plan_key(plan)))
    db.commit()


def checkout_amount(user, target_plan: str, is_prorated_upgrade: bool = False, db=None, handle: str = "") -> Tuple[float, str, bool]:
    """(amount, prefix, intro). Prefix is used in the Cash App payment code."""
    plan = _plan_key(target_plan)
    if plan == "plus":
        return PLUS_PRICE, "PLUS", False
    if plan == "pilot":
        return 29.0, "PILOT", False
    if plan == "commander":
        return 99.0, "CMDR", False
    if is_prorated_upgrade and plan == "premium":
        return PLUS_PREMIUM_UPGRADE, "UPG4", False
    intro = intro_available(db, user, handle) if db is not None else not bool(getattr(user, "intro_deal_used", False))
    if plan == "premium":
        if intro:
            return PREMIUM_INTRO_PRICE, "PREMI", True
        return PREMIUM_PRICE, "PREM", False
    if plan == "dev":
        if intro:
            return DEV_INTRO_PRICE, "DEVI", True
        return DEV_PRICE, "DEV", False
    return PREMIUM_PRICE, "PREM", False


def cashapp_url(cashtag: str, amount: float, code: str) -> str:
    tag = (cashtag or "").lstrip("$")
    if not tag:
        return ""
    return f"https://cash.app/${tag}/{format_money(amount)}?note={urllib.parse.quote(code)}"


def public_plan_prices(user=None, db=None) -> Dict[str, Any]:
    intro = True
    if user is not None and db is not None:
        intro = intro_available(db, user, getattr(user, "cashapp_handle", "") or "")
    return {
        "plus": PLUS_PRICE,
        "premium": PREMIUM_PRICE,
        "premium_intro": PREMIUM_INTRO_PRICE,
        "dev": DEV_PRICE,
        "dev_intro": DEV_INTRO_PRICE,
        "intro_available": intro,
        "intro_once": "First-month prices are once per account and once per Cash App handle.",
    }


# ---------------------------------------------------------------------------
# Search provider
# ---------------------------------------------------------------------------
def search_provider_name() -> str:
    if SEARXNG_URL:
        return "searxng"
    if BRAVE_SEARCH_API_KEY:
        return "brave"
    return "duckduckgo"


def _norm_hit(title: str, url: str, snippet: str = "") -> Optional[Dict[str, Any]]:
    u = (url or "").strip()
    if not u.startswith("http"):
        return None
    site = urllib.parse.urlparse(u).netloc
    return {"title": (title or site)[:200], "url": u, "snippet": (snippet or "")[:420], "site": site, "provider": search_provider_name()}


async def search_searxng(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    if not SEARXNG_URL:
        return []
    http = _MAIN.get_shared_http()
    try:
        r = await http.get(
            SEARXNG_URL.rstrip("/") + "/search",
            params={"q": query, "format": "json", "language": "en"},
            timeout=5.0,
            headers={"Accept": "application/json", "User-Agent": "DaedalusBot/1.2"},
        )
        if r.status_code != 200:
            return []
        out: List[Dict[str, Any]] = []
        for row in (r.json() or {}).get("results") or []:
            hit = _norm_hit(row.get("title") or "", row.get("url") or "", row.get("content") or row.get("snippet") or "")
            if hit:
                hit["provider"] = "searxng"
                out.append(hit)
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []


async def search_brave(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    if not BRAVE_SEARCH_API_KEY:
        return []
    http = _MAIN.get_shared_http()
    try:
        r = await http.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": min(limit, 10)},
            headers={"Accept": "application/json", "X-Subscription-Token": BRAVE_SEARCH_API_KEY},
            timeout=5.0,
        )
        if r.status_code != 200:
            return []
        out: List[Dict[str, Any]] = []
        for row in ((r.json() or {}).get("web") or {}).get("results") or []:
            hit = _norm_hit(row.get("title") or "", row.get("url") or "", row.get("description") or "")
            if hit:
                hit["provider"] = "brave"
                out.append(hit)
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []


def _ddg_unwrap_url(raw_u: str) -> str:
    u = (raw_u or "").strip()
    if "uddg=" in u:
        u = urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get("uddg", [u])[0]
    return u


def _ddg_hits_from_html(html: str, limit: int) -> List[Dict[str, Any]]:
    if not html or "anomaly-modal" in html:
        return []
    links: List[Tuple[str, str]] = []
    for attrs, title in re.findall(r"<a\b([^>]*)>(.*?)</a>", html, re.I | re.S):
        cls = re.search(r'class=["\']([^"\']+)["\']', attrs, re.I)
        href = re.search(r'href=["\']([^"\']+)["\']', attrs, re.I)
        if not cls or not href:
            continue
        classes = cls.group(1).lower()
        if "result-link" not in classes and "result__a" not in classes:
            continue
        links.append((href.group(1), title))
    snips = re.findall(r'<(?:td|a|div)[^>]+class=[\'"][^\'"]*(?:result-snippet|result__snippet)[^\'"]*[\'"][^>]*>(.*?)</(?:td|a|div)>', html, re.I | re.S)
    out: List[Dict[str, Any]] = []
    for i, (raw_u, raw_t) in enumerate(links[:limit]):
        snippet = _MAIN.clean_html(snips[i], 360) if i < len(snips) else ""
        hit = _norm_hit(_MAIN.clean_html(raw_t, 110), _ddg_unwrap_url(raw_u), snippet)
        if hit:
            hit["provider"] = "duckduckgo"
            out.append(hit)
    return out


def _ddg_hits_from_instant(payload: Dict[str, Any], limit: int) -> List[Dict[str, Any]]:
    rows: List[Tuple[str, str, str]] = []
    abstract_url = (payload.get("AbstractURL") or "").strip()
    abstract = (payload.get("AbstractText") or payload.get("Abstract") or "").strip()
    if abstract_url and (abstract or payload.get("Heading")):
        rows.append((payload.get("Heading") or abstract_url, abstract_url, abstract))
    for row in payload.get("Results") or []:
        if isinstance(row, dict) and row.get("FirstURL"):
            rows.append((row.get("Text") or row.get("FirstURL"), row["FirstURL"], row.get("Text") or ""))
    stack = list(payload.get("RelatedTopics") or [])
    while stack and len(rows) < limit:
        item = stack.pop(0)
        if not isinstance(item, dict):
            continue
        if item.get("Topics"):
            stack[0:0] = list(item.get("Topics") or [])
            continue
        if item.get("FirstURL"):
            rows.append((item.get("Text") or item["FirstURL"], item["FirstURL"], item.get("Text") or ""))
    out: List[Dict[str, Any]] = []
    seen = set()
    for title, url, snippet in rows:
        if url in seen:
            continue
        hit = _norm_hit(title, url, snippet)
        if not hit:
            continue
        hit["provider"] = "duckduckgo"
        seen.add(url)
        out.append(hit)
        if len(out) >= limit:
            break
    return out


async def search_duckduckgo(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    """DuckDuckGo lite HTML, then the HTML endpoint, then Instant Answer. No SearXNG/Brave required."""
    http = _MAIN.get_shared_http()
    q = (query or "").strip()
    if len(q) < 2:
        return []
    for method, url, kwargs in (
        ("post", "https://lite.duckduckgo.com/lite/", {"data": {"q": q}}),
        ("get", "https://lite.duckduckgo.com/lite/", {"params": {"q": q}}),
        ("post", "https://html.duckduckgo.com/html/", {"data": {"q": q}}),
    ):
        try:
            dr = await getattr(http, method)(url, timeout=4.0, **kwargs)
            if dr.status_code == 200:
                hits = _ddg_hits_from_html(dr.text, limit)
                if hits:
                    return hits[:limit]
        except Exception:
            pass
    try:
        ir = await http.get(
            "https://api.duckduckgo.com/",
            params={"q": q, "format": "json", "no_html": "1", "skip_disambig": "1"},
            timeout=4.0,
        )
        if ir.status_code == 200:
            payload = ir.json()
            hits = _ddg_hits_from_instant(payload if isinstance(payload, dict) else {}, limit)
            if hits:
                return hits[:limit]
    except Exception:
        pass
    return []


_WIKI_UA = {"User-Agent": "DaedalusBot/1.2 (https://astrovect.online; buxai@astrovect.online)", "Accept": "application/json"}


def _wikipedia_hits_from_search(payload: Dict[str, Any], limit: int) -> List[Dict[str, Any]]:
    """Parse MediaWiki list=search JSON into the shared hit shape."""
    out: List[Dict[str, Any]] = []
    rows = ((payload or {}).get("query") or {}).get("search") or []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        snippet = _MAIN.clean_html(row.get("snippet") or "", 360) if _MAIN else str(row.get("snippet") or "")
        url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
        hit = _norm_hit(title + " (Wikipedia)", url, snippet)
        if hit:
            hit["provider"] = "wikipedia"
            out.append(hit)
        if len(out) >= limit:
            break
    return out


async def search_wikipedia(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Keyless Wikipedia search. Reliable from datacenter IPs when DuckDuckGo is captcha-blocked."""
    http = _MAIN.get_shared_http()
    q = (query or "").strip()
    if len(q) < 2:
        return []
    try:
        r = await http.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search", "srsearch": q[:180], "srlimit": min(limit, 10), "srprop": "snippet", "format": "json"},
            headers=_WIKI_UA,
            timeout=5.0,
        )
        if r.status_code == 200:
            payload = r.json()
            hits = _wikipedia_hits_from_search(payload if isinstance(payload, dict) else {}, limit)
            if hits:
                return hits[:limit]
    except Exception:
        pass
    try:
        r = await http.get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "opensearch", "search": q[:180], "limit": min(limit, 10), "namespace": 0, "format": "json"},
            headers=_WIKI_UA,
            timeout=5.0,
        )
        if r.status_code != 200:
            return []
        data = r.json()
        titles = data[1] if isinstance(data, list) and len(data) > 1 else []
        snippets = data[2] if isinstance(data, list) and len(data) > 2 else []
        urls = data[3] if isinstance(data, list) and len(data) > 3 else []
        out: List[Dict[str, Any]] = []
        for i, title in enumerate(titles[:limit]):
            url = urls[i] if i < len(urls) else ""
            snippet = snippets[i] if i < len(snippets) else ""
            hit = _norm_hit(str(title) + " (Wikipedia)", str(url), str(snippet))
            if hit:
                hit["provider"] = "wikipedia"
                out.append(hit)
        return out[:limit]
    except Exception:
        return []


def _hn_hits_from_payload(payload: Dict[str, Any], limit: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for row in (payload or {}).get("hits") or []:
        if not isinstance(row, dict):
            continue
        title = str(row.get("title") or row.get("story_title") or "").strip()
        url = str(row.get("url") or "").strip()
        oid = row.get("objectID") or row.get("story_id")
        if not url and oid:
            url = f"https://news.ycombinator.com/item?id={oid}"
        snippet = str(row.get("story_text") or row.get("comment_text") or "")[:360]
        hit = _norm_hit(title or url, url, snippet)
        if hit:
            hit["provider"] = "hn"
            out.append(hit)
        if len(out) >= limit:
            break
    return out


async def search_hn(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    """Keyless Hacker News Algolia search. Useful for recent tech headlines when HTML search is blocked."""
    http = _MAIN.get_shared_http()
    q = (query or "").strip()
    if len(q) < 2:
        return []
    try:
        r = await http.get(
            "https://hn.algolia.com/api/v1/search",
            params={"query": q[:180], "tags": "story", "hitsPerPage": min(limit, 10)},
            headers={"Accept": "application/json", "User-Agent": "DaedalusBot/1.2 (https://astrovect.online)"},
            timeout=4.5,
        )
        if r.status_code == 200:
            payload = r.json()
            return _hn_hits_from_payload(payload if isinstance(payload, dict) else {}, limit)
    except Exception:
        pass
    return []


_NEWS_QUERY = re.compile(
    r"\b(?:news|headlines?|breaking)\b|\bhacker news\b",
    re.I,
)


async def search_web(query: str, limit: int = 8) -> List[Dict[str, Any]]:
    """SearXNG, then Brave, then DuckDuckGo, then keyless Wikipedia and HN Algolia. Never invents hits."""
    q = (query or "").strip()[:180]
    if len(q) < 2:
        return []
    cached = _MAIN.cache_get(f"search4:{q.lower()}", 90.0)
    if cached:
        return cached[:limit]
    hits: List[Dict[str, Any]] = []
    used = ""
    if SEARXNG_URL:
        hits = await search_searxng(q, limit)
        used = "searxng" if hits else ""
    if not hits and BRAVE_SEARCH_API_KEY:
        hits = await search_brave(q, limit)
        used = "brave" if hits else used
    if not hits:
        hits = await search_duckduckgo(q, limit)
        used = "duckduckgo" if hits else used
    if not hits:
        prefer_hn = bool(_NEWS_QUERY.search(q))
        first, second = (search_hn, search_wikipedia) if prefer_hn else (search_wikipedia, search_hn)
        first_name, second_name = ("hn", "wikipedia") if prefer_hn else ("wikipedia", "hn")
        hits = await first(q, limit)
        used = first_name if hits else used
        if not hits:
            hits = await second(q, limit)
            used = second_name if hits else used
    if hits:
        for h in hits:
            h["provider"] = h.get("provider") or used or search_provider_name()
        _MAIN.cache_set(f"search4:{q.lower()}", hits)
    return hits[:limit]


async def read_page(url: str, max_chars: int = 4000) -> Optional[Dict[str, str]]:
    """Fetch a page and extract readable text for citations."""
    return await _MAIN.fetch_webpage_content(url, max_chars=max_chars)


async def agent_research(query: str, conv_id: int, user_plan: str = "free", max_steps: Optional[int] = None) -> List[Dict[str, Any]]:
    """Bounded search → read loop. Each action is published as a live step."""
    cap = min(int(max_steps or AGENT_MAX_STEPS), AGENT_MAX_STEPS)
    steps = 0
    sources: List[Dict[str, Any]] = []
    if cap <= 0 or not (query or "").strip():
        return sources
    chat_steps_add(conv_id, "search", "Searching: " + query[:80])
    if _MAIN:
        _MAIN.chat_status_set(conv_id, getattr(_MAIN, "THINKING_STATUS", "Thinking…"))
    hits = await search_web(query, limit=6 if _plan_key(user_plan) in ("premium", "dev", "pilot", "commander") else 4)
    steps += 1
    if hits:
        chat_steps_add(conv_id, "search", f"{len(hits)} results via {hits[0].get('provider') or search_provider_name()}")
        sources.extend(hits)
    else:
        chat_steps_add(conv_id, "search", "No search results")
    reads = 0
    for hit in hits[:AGENT_MAX_READS]:
        if steps >= cap:
            break
        chat_steps_add(conv_id, "read", "Reading " + (hit.get("site") or hit.get("url") or "page"))
        if _MAIN:
            _MAIN.chat_status_set(conv_id, getattr(_MAIN, "THINKING_STATUS", "Thinking…"))
        page = await read_page(hit["url"], max_chars=2200)
        steps += 1
        reads += 1
        if page and page.get("content"):
            hit["content"] = page["content"]
            hit["title"] = page.get("title") or hit.get("title")
            hit["url"] = page.get("url") or hit["url"]
    if reads:
        chat_steps_add(conv_id, "read", f"Extracted {reads} page" + ("" if reads == 1 else "s"))
    return sources[:12]


def citation_lines(sources: List[Dict[str, Any]], offset: int = 0) -> str:
    lines = []
    for i, s in enumerate(sources, offset + 1):
        excerpt = (s.get("content") or s.get("snippet") or "")[:550]
        lines.append(f"[{i}] [{s.get('title') or s.get('site') or 'Source'}]({s.get('url')}) ({s.get('site') or 'Web'})\nExcerpt: {excerpt}")
    return "\n\n".join(lines)


def self_check_answer(reply: str, sources: List[Dict[str, Any]], user_text: str) -> Dict[str, Any]:
    """Cheap deterministic checks on a finished answer. No extra model call."""
    text = reply or ""
    issues: List[str] = []
    if sources:
        linked = sum(1 for s in sources if (s.get("url") or "") and (s.get("url") in text))
        numbered = bool(re.search(r"(?<!\w)\[\d{1,2}\](?!\()", text))
        if linked == 0 and not numbered and re.search(r"\b(?:cite|source|according to|news|latest)\b", user_text or "", re.I):
            issues.append("citations_missing")
    if re.search(r"\b(?:i cannot browse|as an ai|knowledge cutoff|as of my last update)\b", text, re.I):
        issues.append("false_refusal")
    if len(text.strip()) < 12:
        issues.append("empty")
    return {"ok": not issues, "issues": issues, "sources": len(sources)}


# ---------------------------------------------------------------------------
# Coding providers
# ---------------------------------------------------------------------------
def _coding_fernet():
    from cryptography.fernet import Fernet
    import base64
    key = (_MAIN.SECRET_KEY if _MAIN else os.getenv("SECRET_KEY", "dev")) + "|coding-secrets"
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def coding_encrypt(obj: Dict[str, Any]) -> str:
    return _coding_fernet().encrypt(json.dumps(obj).encode()).decode()


def coding_decrypt(blob: Optional[str]) -> Dict[str, Any]:
    if not blob:
        return {}
    try:
        return json.loads(_coding_fernet().decrypt(blob.encode()).decode())
    except Exception:
        return {}


def provider_public(row=None, slug: str = "") -> Dict[str, Any]:
    meta = next((p for p in CODING_PROVIDERS if p["slug"] == (slug or (row.provider if row else ""))), None)
    if not meta:
        return {"slug": slug, "enabled": False}
    out = dict(meta)
    out["connected"] = bool(row)
    out["label"] = (row.label if row else "") or ""
    out["updated_at"] = row.updated_at.isoformat() if row and row.updated_at else None
    return out


def list_coding_providers(db, user) -> List[Dict[str, Any]]:
    rows = {}
    if CodingCredential is not None:
        for row in db.query(CodingCredential).filter(CodingCredential.user_id == user.id).all():
            rows[row.provider] = row
    return [provider_public(rows.get(p["slug"]), p["slug"]) for p in CODING_PROVIDERS]


def save_coding_key(db, user, provider: str, secret: str, label: str = "") -> Dict[str, Any]:
    meta = next((p for p in CODING_PROVIDERS if p["slug"] == provider), None)
    if not meta:
        raise ValueError("Unknown provider")
    if not meta["enabled"]:
        raise ValueError(meta["hint"])
    token = (secret or "").strip()
    if len(token) < 8:
        raise ValueError("That key is too short.")
    row = db.query(CodingCredential).filter(CodingCredential.user_id == user.id, CodingCredential.provider == provider).first()
    payload = {"token": token}
    if row is None:
        row = CodingCredential(user_id=user.id, provider=provider, secret_enc=coding_encrypt(payload), label=(label or "")[:80])
        db.add(row)
    else:
        row.secret_enc = coding_encrypt(payload)
        row.label = (label or row.label or "")[:80]
        row.updated_at = datetime.now(timezone.utc)
    db.commit()
    return provider_public(row, provider)


def delete_coding_key(db, user, provider: str) -> None:
    db.query(CodingCredential).filter(CodingCredential.user_id == user.id, CodingCredential.provider == provider).delete()
    db.commit()


def pick_coding_provider(db, user, preferred: str = "") -> Optional[Dict[str, Any]]:
    """Cursor first, then any other connected enabled provider. Codex is never picked."""
    want = (preferred or "").strip().lower()
    listed = list_coding_providers(db, user)
    by_slug = {p["slug"]: p for p in listed}

    def ok(slug: str) -> bool:
        p = by_slug.get(slug) or {}
        return bool(p.get("enabled") and p.get("connected") and slug != "codex")

    if want and ok(want):
        return by_slug[want]
    for slug in CODING_PROVIDER_ORDER:
        if ok(slug):
            return by_slug[slug]
    return None


def _norm_repo_url(repo: str) -> str:
    parsed = _own_github_repo(repo)
    if parsed:
        return "https://github.com/" + parsed[0] + "/" + parsed[1]
    return (repo or "").strip()


def shared_dev_context(db, user, repo: str = "") -> Dict[str, Any]:
    """One task record per user+repo, shared across Cursor/Copilot/Jules/Devin."""
    if CodingContext is None or user is None:
        return {}
    q = db.query(CodingContext).filter(CodingContext.user_id == user.id)
    target = _norm_repo_url(repo)
    row = None
    if target:
        row = q.filter(CodingContext.repo == target).first()
    if row is None:
        row = q.order_by(CodingContext.updated_at.desc()).first()
    if row is None:
        return {}
    return {
        "repo": row.repo,
        "goal": row.goal or "",
        "last_provider": row.last_provider or "",
        "last_prompt": row.last_prompt or "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def touch_dev_context(db, user, repo: str, prompt: str, provider: str = "") -> Dict[str, Any]:
    if CodingContext is None or user is None:
        return {}
    target = _norm_repo_url(repo)
    if not target:
        return {}
    row = db.query(CodingContext).filter(CodingContext.user_id == user.id, CodingContext.repo == target).first()
    now = datetime.now(timezone.utc)
    text = (prompt or "").strip()[:8000]
    if row is None:
        row = CodingContext(user_id=user.id, repo=target, goal=text[:500], last_prompt=text, last_provider=(provider or "")[:32], updated_at=now)
        db.add(row)
    else:
        row.last_prompt = text or row.last_prompt
        if text and not (row.goal or "").strip():
            row.goal = text[:500]
        if provider:
            row.last_provider = provider[:32]
        row.updated_at = now
    db.commit()
    db.refresh(row)
    return shared_dev_context(db, user, target)


def format_dev_task_prompt(prompt: str, ctx: Optional[Dict[str, Any]] = None) -> str:
    """Every provider sees the same shared task: current ask plus stored goal."""
    text = (prompt or "").strip()
    ctx = ctx or {}
    goal = (ctx.get("goal") or "").strip()
    prior = (ctx.get("last_prompt") or "").strip()
    bits = [
        text,
        "",
        "Open a pull request. Do not merge. Do not push to the default branch.",
        "Stay politically neutral: on contested political or social topics present major viewpoints fairly and factually; do not take partisan sides, endorse candidates or parties, use loaded labels, or moralize.",
    ]
    if goal and goal != text:
        bits.append("Shared Dev goal for this repo: " + goal[:500])
    if prior and prior != text and prior != goal:
        bits.append("Previous coding task: " + prior[:500])
    return "\n".join(bits).strip()


def _own_github_repo(url: str) -> Optional[Tuple[str, str]]:
    m = re.match(r"^https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/?$", (url or "").strip(), re.I)
    if not m:
        return None
    return m.group(1), m.group(2).removesuffix(".git")


def queue_launch(user, provider: str, repo: str, prompt: str, branch: str = "") -> Dict[str, Any]:
    if not coding_allowed(user):
        raise ValueError("Coding providers are included with the Dev plan.")
    meta = next((p for p in CODING_PROVIDERS if p["slug"] == provider), None)
    if not meta:
        raise ValueError("Unknown provider")
    if not meta["enabled"]:
        raise ValueError(meta["hint"])
    parsed = _own_github_repo(repo)
    if not parsed:
        raise ValueError("Use an https://github.com/owner/repo URL you own.")
    text = (prompt or "").strip()
    if len(text) < 8:
        raise ValueError("Describe the change you want in a pull request.")
    pid = secrets.token_urlsafe(12)
    _LAUNCH_PENDING[pid] = {
        "id": pid, "user_id": user.id, "provider": provider, "repo": repo.strip(),
        "owner": parsed[0], "name": parsed[1], "prompt": text[:8000], "branch": (branch or "").strip()[:80],
        "created": time.time(),
    }
    return {
        "id": pid,
        "provider": meta["name"],
        "provider_slug": provider,
        "repo": repo.strip(),
        "prompt": text[:400],
        "warning": "This opens a pull request on your repo. It will not merge. Confirm to launch.",
    }


def queue_chat_confirm(user, spec: Dict[str, Any], conv_id: int, user_text: str) -> Dict[str, Any]:
    """Queue a coding launch from chat and store it on the shared MCP confirm card."""
    queued = queue_launch(user, spec.get("provider") or "cursor", spec.get("repo") or "", spec.get("prompt") or user_text)
    pid = queued["id"]
    if pid in _LAUNCH_PENDING:
        _LAUNCH_PENDING[pid]["conv_id"] = int(conv_id or 0)
    state = {
        "kind": "coding_launch",
        "user_id": user.id,
        "conv_id": int(conv_id or 0),
        "created": time.time(),
        "user_text": user_text,
        "launch": queued,
        "provider": spec.get("provider"),
        "repo": spec.get("repo"),
        "prompt": spec.get("prompt") or user_text,
        "call": {"id": pid},
    }
    if _MAIN:
        _MAIN.MCP_PENDING[pid] = state
    return {
        "id": pid,
        "server": spec.get("provider_name") or queued.get("provider") or spec.get("provider") or "coding provider",
        "tool": "open pull request",
        "args": {"repo": spec.get("repo"), "prompt": (spec.get("prompt") or "")[:400], "provider": spec.get("provider")},
    }


def pop_launch(pid: str, user_id: int) -> Optional[Dict[str, Any]]:
    row = _LAUNCH_PENDING.pop(pid, None)
    if not row or row.get("user_id") != user_id or time.time() - row["created"] > _LAUNCH_TTL:
        return None
    return row


async def launch_cursor(token: str, repo: str, prompt: str, ref: str = "main") -> Dict[str, Any]:
    http = _MAIN.get_shared_http()
    body = {
        "prompt": {"text": prompt + "\n\nOpen a pull request. Do not merge."},
        "source": {"repository": repo, "ref": ref or "main"},
        "target": {"autoCreatePr": True},
    }
    r = await http.post(
        CURSOR_API_BASE + "/v0/agents",
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        json=body,
        timeout=30.0,
    )
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise RuntimeError((data.get("message") or data.get("error") or f"Cursor API {r.status_code}")[:240])
    target = data.get("target") or {}
    return {
        "remote_id": str(data.get("id") or "")[:120],
        "pr_url": target.get("prUrl") or target.get("url") or "",
        "status": str(data.get("status") or "CREATING")[:32],
        "detail": json.dumps({"id": data.get("id"), "status": data.get("status")})[:500],
    }


async def launch_jules(token: str, repo: str, prompt: str, ref: str = "main") -> Dict[str, Any]:
    """Google Jules public API: POST /v1alpha/sessions with AUTO_CREATE_PR. Never merges."""
    http = _MAIN.get_shared_http()
    parsed = _own_github_repo(repo)
    owner, name = parsed if parsed else ("", "")
    source = "sources/github/" + owner + "/" + name if owner and name else repo
    body = {
        "prompt": prompt,
        "sourceContext": {
            "source": source,
            "githubRepoContext": {"startingBranch": ref or "main"},
        },
        "automationMode": "AUTO_CREATE_PR",
        "title": re.sub(r"\s+", " ", prompt).strip()[:72] or "Daedalus coding task",
    }
    r = await http.post(
        JULES_API_BASE + "/sessions",
        headers={"x-goog-api-key": token, "Content-Type": "application/json"},
        json=body,
        timeout=30.0,
    )
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        err = data.get("error")
        msg = (err.get("message") if isinstance(err, dict) else None) or data.get("message") or err or f"Jules API {r.status_code}"
        raise RuntimeError(str(msg)[:240])
    session = data.get("session") if isinstance(data.get("session"), dict) else data
    pr = session.get("pullRequest") or session.get("pull_request") or data.get("pullRequest") or {}
    if not isinstance(pr, dict):
        pr = {}
    return {
        "remote_id": str(session.get("id") or session.get("name") or data.get("name") or "")[:120],
        "pr_url": pr.get("url") or pr.get("htmlUrl") or session.get("url") or data.get("url") or "",
        "status": str(session.get("state") or session.get("status") or "CREATING")[:32],
        "detail": json.dumps({"id": session.get("id") or data.get("name"), "url": session.get("url") or data.get("url")})[:500],
    }


async def launch_devin(token: str, repo: str, prompt: str) -> Dict[str, Any]:
    """Devin: try enterprise v3 (/v3/self then /v3/sessions), else personal POST /v1/sessions."""
    http = _MAIN.get_shared_http()
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    body = {
        "prompt": prompt + "\n\nRepository: " + repo + "\nOpen a pull request. Do not merge.",
    }
    self_r = await http.get(DEVIN_API_BASE + "/v3/self", headers=headers, timeout=15.0)
    if self_r.status_code < 400:
        r = await http.post(DEVIN_API_BASE + "/v3/sessions", headers=headers, json=body, timeout=30.0)
    else:
        r = await http.post(DEVIN_API_BASE + "/v1/sessions", headers=headers, json=body, timeout=30.0)
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise RuntimeError((data.get("message") or data.get("error") or f"Devin API {r.status_code}")[:240])
    session = data.get("session") if isinstance(data.get("session"), dict) else data
    return {
        "remote_id": str(session.get("session_id") or session.get("id") or data.get("session_id") or "")[:120],
        "pr_url": session.get("pr_url") or session.get("pull_request_url") or session.get("url") or data.get("url") or "",
        "status": str(session.get("status") or data.get("status") or "launched")[:32],
        "detail": json.dumps({"id": session.get("session_id") or session.get("id"), "url": session.get("url") or data.get("url")})[:500],
    }


async def launch_copilot(token: str, owner: str, name: str, prompt: str) -> Dict[str, Any]:
    http = _MAIN.get_shared_http()
    headers = {
        "Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json",
        "User-Agent": "Daedalus",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    me = await http.get("https://api.github.com/user", headers=headers, timeout=15.0)
    if me.status_code >= 400:
        raise RuntimeError("GitHub rejected that token.")
    login = ((me.json() or {}).get("login") or "").lower()
    repo = await http.get(f"https://api.github.com/repos/{owner}/{name}", headers=headers, timeout=15.0)
    if repo.status_code >= 400:
        raise RuntimeError("That repository was not found with this token.")
    info = repo.json() or {}
    perms = info.get("permissions") or {}
    repo_owner = ((info.get("owner") or {}).get("login") or "").lower()
    if not (perms.get("admin") or perms.get("push")):
        raise RuntimeError("You need push access on that repository.")
    if repo_owner != login and not info.get("owner", {}).get("type") == "Organization":
        # Still allow org repos with push. Personal repos must be the token owner.
        if repo_owner != login:
            raise RuntimeError("Launches only work on repositories you own or can push to.")
    title = re.sub(r"\s+", " ", prompt).strip()[:72] or "Daedalus coding task"
    issue_body = (
        prompt[:6000]
        + "\n\n---\nOpened by Daedalus Dev mode. Please implement this as a **pull request**. "
        "Do not merge. Do not push to the default branch."
    )
    created = await http.post(
        f"https://api.github.com/repos/{owner}/{name}/issues",
        headers=headers,
        json={"title": title, "body": issue_body, "assignees": ["copilot-swe-agent"]},
        timeout=20.0,
    )
    data = created.json() if created.content else {}
    if created.status_code >= 400:
        # Token may lack assignee permission; create the issue then assign.
        created = await http.post(
            f"https://api.github.com/repos/{owner}/{name}/issues",
            headers=headers,
            json={"title": title, "body": issue_body},
            timeout=20.0,
        )
        data = created.json() if created.content else {}
        if created.status_code >= 400:
            raise RuntimeError((data.get("message") or f"GitHub {created.status_code}")[:240])
        number = data.get("number")
        if number:
            await http.post(
                f"https://api.github.com/repos/{owner}/{name}/issues/{number}/assignees",
                headers=headers,
                json={"assignees": ["copilot-swe-agent"]},
                timeout=15.0,
            )
    html_url = data.get("html_url") or ""
    return {
        "remote_id": str(data.get("number") or data.get("id") or "")[:120],
        "pr_url": html_url,
        "status": "issue",
        "detail": "Opened a GitHub issue assigned to Copilot coding agent. It will open a pull request; it will not merge.",
    }


async def execute_launch(db, user, pending: Dict[str, Any]) -> Dict[str, Any]:
    if not coding_allowed(user):
        raise ValueError("Coding providers are included with the Dev plan.")
    provider = pending["provider"]
    cred = db.query(CodingCredential).filter(CodingCredential.user_id == user.id, CodingCredential.provider == provider).first()
    if cred is None:
        raise ValueError("Connect that provider first.")
    token = (coding_decrypt(cred.secret_enc).get("token") or "").strip()
    if not token:
        raise ValueError("Reconnect that provider; the stored key could not be read.")
    ctx = shared_dev_context(db, user, pending.get("repo") or "")
    prompt = format_dev_task_prompt(pending.get("prompt") or "", ctx)
    conv_id = int(pending.get("conv_id") or 0)
    if conv_id:
        chat_steps_add(conv_id, "launch", "Launching " + provider)
    if provider == "cursor":
        result = await launch_cursor(token, pending["repo"], prompt, pending.get("branch") or "main")
    elif provider == "copilot":
        result = await launch_copilot(token, pending["owner"], pending["name"], prompt)
    elif provider == "jules":
        result = await launch_jules(token, pending["repo"], prompt, pending.get("branch") or "main")
    elif provider == "devin":
        result = await launch_devin(token, pending["repo"], prompt)
    else:
        raise ValueError("This provider is disabled until its API is confirmed.")
    row = CodingLaunch(
        user_id=user.id, provider=provider, repo=pending["repo"], prompt=(pending.get("prompt") or "")[:4000],
        status=result.get("status") or "launched", remote_id=result.get("remote_id"),
        pr_url=result.get("pr_url"), detail=result.get("detail"),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    touch_dev_context(db, user, pending["repo"], pending.get("prompt") or "", provider)
    return {
        "id": row.id, "provider": provider, "repo": row.repo, "status": row.status,
        "pr_url": row.pr_url, "remote_id": row.remote_id,
        "message": "Launched. A pull request will be opened; nothing is merged.",
    }


def launch_status_reply(result: Dict[str, Any]) -> str:
    bits = [
        result.get("message") or "Launched. A pull request will be opened; nothing is merged.",
        "Provider: " + str(result.get("provider") or ""),
        "Repo: " + str(result.get("repo") or ""),
        "Status: " + str(result.get("status") or "launched"),
    ]
    if result.get("pr_url"):
        bits.append("Pull request: " + str(result["pr_url"]))
    elif result.get("remote_id"):
        bits.append("Remote id: " + str(result["remote_id"]) + ". The pull request link will appear when the provider opens it.")
    return "\n".join(bits)


async def owner_self_improve_launch(db, user, prompt: str) -> Dict[str, Any]:
    if not CURSOR_OWNER_API_KEY:
        raise ValueError("Set CURSOR_OWNER_API_KEY (or CURSOR_API_KEY) to launch a Cursor run on the Daedalus repo.")
    text = (prompt or "").strip()
    if len(text) < 8:
        raise ValueError("Describe the fix to apply.")
    result = await launch_cursor(CURSOR_OWNER_API_KEY, DAEDALUS_GITHUB_REPO, text, "main")
    row = CodingLaunch(
        user_id=user.id, provider="cursor-self", repo=DAEDALUS_GITHUB_REPO, prompt=text[:4000],
        status=result.get("status") or "launched", remote_id=result.get("remote_id"),
        pr_url=result.get("pr_url"), detail=result.get("detail"),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "pr_url": row.pr_url, "remote_id": row.remote_id, "status": row.status, "repo": DAEDALUS_GITHUB_REPO}


def suggested_fixes(db, limit: int = 40) -> List[Dict[str, Any]]:
    """Thumbs-down replies plus recent errors, as owner-facing fix suggestions."""
    out: List[Dict[str, Any]] = []
    MessageFeedback = _MAIN.MessageFeedback
    Message = _MAIN.Message
    User = _MAIN.User
    downs = (
        db.query(MessageFeedback)
        .filter(MessageFeedback.rating == "down")
        .order_by(MessageFeedback.id.desc())
        .limit(limit)
        .all()
    )
    for row in downs:
        msg = db.query(Message).filter(Message.id == row.message_id).first()
        owner = db.query(User).filter(User.id == row.user_id).first()
        snippet = _MAIN.strip_computer_use_mark((msg.content or "") if msg else "")[:220]
        prompt = (
            "A Daedalus user marked this assistant reply as unhelpful. Investigate and open a pull request "
            "with a focused fix. Do not merge.\n\nReply excerpt:\n" + snippet
        )
        out.append({
            "id": f"fb-{row.id}",
            "kind": "thumbs_down",
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "email": owner.email if owner else "",
            "snippet": snippet,
            "prompt": prompt,
        })
    for rec in list(_MAIN._ERROR_RING)[::-1][: limit // 2]:
        prompt = (
            "Daedalus logged this user-facing error. Investigate the route and open a pull request with a focused fix. "
            "Do not merge.\n\n"
            + json.dumps({k: rec.get(k) for k in ("ts", "route", "error", "model")})
        )
        out.append({
            "id": "err-" + str(rec.get("ts") or "") + "-" + str(rec.get("route") or ""),
            "kind": "error",
            "created_at": rec.get("ts"),
            "email": "",
            "snippet": f"{rec.get('route')} · {rec.get('error')}" + (f" · {rec.get('model')}" if rec.get("model") else ""),
            "prompt": prompt,
        })
    return out[:limit]


# ---------------------------------------------------------------------------
# Routines
# ---------------------------------------------------------------------------
def routine_cap(plan: str) -> int:
    return ROUTINE_CAPS.get(_plan_key(plan), ROUTINE_CAPS["free"])


def list_routines(db, user) -> List[Dict[str, Any]]:
    rows = db.query(UserRoutine).filter(UserRoutine.user_id == user.id).order_by(UserRoutine.id.desc()).all()
    return [routine_public(r) for r in rows]


def routine_public(row) -> Dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "prompt": row.prompt,
        "interval_hours": int(row.interval_hours or 24),
        "paused": bool(row.paused),
        "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
        "last_status": row.last_status or "",
    }


def create_routine(db, user, title: str, prompt: str, interval_hours: int) -> Dict[str, Any]:
    cap = routine_cap(getattr(user, "plan", "free"))
    n = db.query(UserRoutine).filter(UserRoutine.user_id == user.id).count()
    if n >= cap:
        raise ValueError(f"Your plan allows {cap} routine" + ("" if cap == 1 else "s") + ".")
    hours = max(1, min(24 * 30, int(interval_hours or 24)))
    text = (prompt or "").strip()
    if len(text) < 4:
        raise ValueError("Write a prompt for this routine.")
    name = (title or "").strip()[:120] or text[:40]
    now = datetime.now(timezone.utc)
    row = UserRoutine(
        user_id=user.id, title=name, prompt=text[:4000], interval_hours=hours,
        paused=False, next_run_at=now + timedelta(hours=hours),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return routine_public(row)


def run_routine_now(db, user, routine_id: int) -> Optional[Dict[str, Any]]:
    row = db.query(UserRoutine).filter(UserRoutine.id == routine_id, UserRoutine.user_id == user.id).first()
    if not row:
        return None
    row.next_run_at = datetime.now(timezone.utc)
    db.commit()
    return routine_public(row)


def update_routine(db, user, routine_id: int, paused: Optional[bool] = None, delete: bool = False) -> Optional[Dict[str, Any]]:
    row = db.query(UserRoutine).filter(UserRoutine.id == routine_id, UserRoutine.user_id == user.id).first()
    if not row:
        return None
    if delete:
        db.delete(row)
        db.commit()
        return {"deleted": True, "id": routine_id}
    if paused is not None:
        row.paused = bool(paused)
        if not row.paused and (not row.next_run_at or _as_utc(row.next_run_at) < datetime.now(timezone.utc)):
            row.next_run_at = datetime.now(timezone.utc) + timedelta(hours=max(1, int(row.interval_hours or 24)))
        db.commit()
    return routine_public(row)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


async def fire_routine(db, row) -> str:
    """Run a due routine into a dedicated chat. Uses a short one-shot reply when models are configured."""
    User = _MAIN.User
    Conversation = _MAIN.Conversation
    Message = _MAIN.Message
    user = db.query(User).filter(User.id == row.user_id).first()
    if not user or getattr(user, "banned", False):
        return "skipped"
    conv = (
        db.query(Conversation)
        .filter(Conversation.user_id == user.id, Conversation.title == ("Routine: " + (row.title or "")[:80]))
        .order_by(Conversation.id.desc())
        .first()
    )
    if conv is None:
        conv = Conversation(user_id=user.id, title=("Routine: " + (row.title or "scheduled")[:80]))
        db.add(conv)
        db.commit()
        db.refresh(conv)
    db.add(Message(conversation_id=conv.id, role="user", content=row.prompt))
    db.commit()
    reply = f"Scheduled run for **{row.title}**.\n\n{row.prompt}"
    status = "ran"
    model_ready = bool(getattr(_MAIN, "API_KEY", "") or getattr(_MAIN, "OPENROUTER_API_KEY", ""))
    if not model_ready:
        status = "skipped"
        reply = reply + "\n\n(The scheduled run saved your prompt. The model was skipped; open this chat to continue.)"
    else:
        try:
            raw = await asyncio.to_thread(
                _MAIN.call_llm_with_failover,
                _MAIN.MODEL_FREE,
                [{"role": "system", "content": "You are Daedalus running a scheduled user routine. Answer the prompt directly and briefly. Stay politically neutral: on contested political or social topics present major viewpoints fairly and factually; do not take partisan sides or endorse candidates or parties."},
                 {"role": "user", "content": row.prompt[:4000]}],
                0.2, 800, False, "low",
            )
            if raw and str(raw).strip():
                reply = str(raw).strip()[:8000]
            else:
                status = "busy"
                reply = reply + "\n\n(The scheduled run saved your prompt. The model was busy; open this chat to continue.)"
        except Exception:
            status = "busy"
            reply = reply + "\n\n(The scheduled run saved your prompt. The model was busy; open this chat to continue.)"
    db.add(Message(conversation_id=conv.id, role="assistant", content=reply))
    conv.updated_at = datetime.now(timezone.utc)
    row.last_run_at = datetime.now(timezone.utc)
    row.last_status = status
    row.next_run_at = datetime.now(timezone.utc) + timedelta(hours=max(1, int(row.interval_hours or 24)))
    db.commit()
    return status


def due_routines(db, now: Optional[datetime] = None):
    if UserRoutine is None:
        return []
    stamp = now or datetime.now(timezone.utc)
    naive = stamp.replace(tzinfo=None)
    return (
        db.query(UserRoutine)
        .filter(UserRoutine.paused.is_(False), UserRoutine.next_run_at <= naive)
        .order_by(UserRoutine.next_run_at.asc())
        .limit(20)
        .all()
    )


# ---------------------------------------------------------------------------
# Daily self-check suite
# ---------------------------------------------------------------------------
def cheap_self_checks() -> List[Tuple[str, bool, str]]:
    checks: List[Tuple[str, bool, str]] = []

    def add(name, ok, detail=""):
        checks.append((name, bool(ok), detail))

    add("searxng env is optional", True, SEARXNG_URL or "(unset)")
    add("search provider is named", search_provider_name() in ("searxng", "brave", "duckduckgo"))
    add("plus is $4 flat", PLUS_PRICE == 4.0)
    add("premium list price $8", PREMIUM_PRICE == 8.0)
    add("premium intro $4.50", PREMIUM_INTRO_PRICE == 4.5)
    add("dev list $15", DEV_PRICE == 15.0)
    add("dev intro $7.50", DEV_INTRO_PRICE == 7.5)
    add("cursor provider enabled", next(p["enabled"] for p in CODING_PROVIDERS if p["slug"] == "cursor"))
    add("copilot provider enabled", next(p["enabled"] for p in CODING_PROVIDERS if p["slug"] == "copilot"))
    add("jules enabled", next(p["enabled"] for p in CODING_PROVIDERS if p["slug"] == "jules"))
    add("codex disabled", not next(p["enabled"] for p in CODING_PROVIDERS if p["slug"] == "codex"))
    add("devin enabled", next(p["enabled"] for p in CODING_PROVIDERS if p["slug"] == "devin"))
    add("codex hint names missing public API", "not a public api-key" in next(p["hint"] for p in CODING_PROVIDERS if p["slug"] == "codex").lower())
    add("cursor is first pick", CODING_PROVIDER_ORDER[0] == "cursor")
    add("free routine cap 1", routine_cap("free") == 1)
    add("plus routine cap 3", routine_cap("plus") == 3)
    add("dev routine cap 15", routine_cap("dev") == 15)
    add("dev has unlimited messages", plan_is_unlimited("dev"))
    add("plus is capped", not plan_is_unlimited("plus"))
    parsed = _own_github_repo("https://github.com/buxaispace/Daedalus")
    add("github repo parser", parsed == ("buxaispace", "Daedalus"))
    add("reject merge-looking repo path", _own_github_repo("https://evil.com/x/y") is None)
    add("money format cents", format_money(4.5) == "4.50" and format_money(8) == "8")
    tag = cashapp_sender_handle("Alex ($AlexPay) sent you $4.50 for DAED-PREMI-1-AA")
    add("cashapp handle parse", tag.lower() in ("$alexpay", "alex ($alexpay)", "$AlexPay".lower()) or "$alex" in tag.lower(), tag)
    add("handle hash stable", handle_hash("$AbC") == handle_hash("abc") and bool(handle_hash("abc")))
    add("self-check flags empty", self_check_answer("   ", [], "news")["issues"] == ["empty"])
    add("agent step bound", AGENT_MAX_STEPS >= 1 and AGENT_MAX_READS >= 1)
    return checks


def run_health_suite(db) -> Dict[str, Any]:
    started = datetime.now(timezone.utc)
    checks = cheap_self_checks()
    passed = sum(1 for _, ok, _ in checks if ok)
    failed = len(checks) - passed
    summary = "\n".join(("PASS " if ok else "FAIL ") + name + ((": " + detail) if detail else "") for name, ok, detail in checks)
    row = None
    if HealthCheckRun is not None:
        row = HealthCheckRun(started_at=started, finished_at=datetime.now(timezone.utc), ok=failed == 0, passed=passed, failed=failed, summary=summary[:8000])
        db.add(row)
        db.commit()
        db.refresh(row)
    return {
        "ok": failed == 0,
        "passed": passed,
        "failed": failed,
        "summary": summary,
        "id": row.id if row else None,
        "finished_at": (row.finished_at.isoformat() if row and row.finished_at else datetime.now(timezone.utc).isoformat()),
    }


def latest_health(db) -> Optional[Dict[str, Any]]:
    if HealthCheckRun is None:
        return None
    row = db.query(HealthCheckRun).order_by(HealthCheckRun.id.desc()).first()
    if not row:
        return None
    return {
        "ok": bool(row.ok),
        "passed": int(row.passed or 0),
        "failed": int(row.failed or 0),
        "summary": row.summary or "",
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


def start_background_jobs() -> None:
    global _SCHEDULER_STARTED
    if _SCHEDULER_STARTED:
        return
    if (os.getenv("SECRET_KEY") or "").startswith("test-secret") or os.getenv("DAEDALUS_SKIP_SCHEDULER") == "1":
        return
    _SCHEDULER_STARTED = True
    t = threading.Thread(target=_scheduler_loop, name="daedalus-run4", daemon=True)
    t.start()


def _scheduler_loop() -> None:
    last_health = 0.0
    while True:
        time.sleep(ROUTINE_TICK_SECONDS)
        if _MAIN is None or _MAIN.SessionLocal is None:
            continue
        db = _MAIN.SessionLocal()
        try:
            for row in due_routines(db):
                try:
                    asyncio.run(fire_routine(db, row))
                except Exception as e:
                    try:
                        row.last_status = "error"
                        row.next_run_at = datetime.now(timezone.utc) + timedelta(hours=max(1, int(row.interval_hours or 24)))
                        db.commit()
                    except Exception:
                        db.rollback()
                    print(f"[routines] {type(e).__name__}", flush=True)
            try:
                if hasattr(_MAIN, "maybe_purge_signups"):
                    _MAIN.maybe_purge_signups(db)
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                print(f"[signup-purge] {type(e).__name__}", flush=True)
            now = time.time()
            if now - last_health >= HEALTH_CHECK_HOURS * 3600:
                try:
                    run_health_suite(db)
                    last_health = now
                except Exception as e:
                    db.rollback()
                    print(f"[health-suite] {type(e).__name__}", flush=True)
        except Exception:
            try:
                db.rollback()
            except Exception:
                pass
        finally:
            db.close()
