import os
import re
import ast
import math
import cmath
import statistics
import zipfile
import secrets
import base64
import io
import time
import imaplib
import email
from email.header import decode_header
from email.utils import parsedate_to_datetime
import asyncio
import urllib.parse
import xml.etree.ElementTree as ET
from html import unescape
from datetime import datetime, timedelta, timezone, date
from typing import List, Optional, Dict, Any, Tuple

import httpx
from fastapi import FastAPI, Request, UploadFile, File, Form, Depends, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from groq import Groq
from PIL import Image
from jose import jwt
from passlib.context import CryptContext
from sqlalchemy import (
    create_engine, Column, Integer, String, Text, DateTime, Date, Boolean, ForeignKey, text,
)
from sqlalchemy.orm import sessionmaker, declarative_base, Session, relationship

app = FastAPI(title="Daedalus")
templates = Jinja2Templates(directory="templates")
if os.path.exists("static"):
    app.mount("/static", StaticFiles(directory="static"), name="static")

API_KEY = os.getenv("GROQ_API_KEY", "").strip()
API_KEY_2 = os.getenv("GROQ_API_KEY_2", "").strip()
API_KEY_3 = os.getenv("GROQ_API_KEY_3", "").strip()
API_KEY_4 = os.getenv("GROQ_API_KEY_4", "").strip()
API_KEY_5 = os.getenv("GROQ_API_KEY_5", "").strip()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
OPENROUTER_API_KEY_2 = os.getenv("OPENROUTER_API_KEY_2", "").strip()
NVIDIA_API_KEY = os.getenv("NVIDIA_API_KEY", "").strip()
CEREBRAS_API_KEY = os.getenv("CEREBRAS_API_KEY", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

DATABASE_URL = os.getenv("DATABASE_URL", "")
SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")
APP_URL = os.getenv("APP_URL", "").rstrip("/")
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
FROM_EMAIL = os.getenv("FROM_EMAIL", "onboarding@resend.dev")

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

CASHAPP_TAG = os.getenv("CASHAPP_TAG", "").strip()
EMAIL_USER = os.getenv("EMAIL_USER", "").strip()
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "").replace(" ", "").strip()
EMAIL_IMAP_HOST = os.getenv("EMAIL_IMAP_HOST", "imap.gmail.com").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 30
SUBSCRIPTION_DAYS = 30

groq_clients: List[Groq] = []
for k in [API_KEY, API_KEY_2, API_KEY_3, API_KEY_4, API_KEY_5]:
    if k:
        try:
            groq_clients.append(Groq(api_key=k, timeout=65.0))
        except Exception:
            pass

client = groq_clients[0] if groq_clients else None
_GROQ_RR_INDEX = 0

# Internal Provider Model IDs (Kept strictly private on backend)
MODEL_NAME = "Daedalus"
MODEL_FREE = "openai/gpt-oss-20b"
MODEL_PAID = "openai/gpt-oss-120b"
VISION_MODEL = "qwen/qwen3.8-27b"
VISION_FALLBACKS = [
    "qwen/qwen3.8-27b",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "meta-llama/llama-4-scout-17b-16e-instruct",
]
MAX_FILE_SIZE = 20 * 1024 * 1024

SUPPORTED_CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css", ".scss",
    ".rs", ".go", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".cs", ".java",
    ".kt", ".swift", ".rb", ".php", ".luau", ".lua", ".sql", ".sh", ".bash",
    ".ps1", ".bat", ".json", ".yaml", ".yml", ".toml", ".xml", ".ini", ".env",
    ".md", ".txt", ".csv", ".tsv", ".r", ".jl", ".m", ".pl", ".dart", ".zig",
    ".wgsl", ".glsl", ".hlsl", ".dockerfile", ".makefile", ".gradle", ".vue", ".svelte"
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}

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
            timeout=5.5,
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


def public_model_label(internal_model: str) -> str:
    return "Daedalus 1.1" if "120b" in (internal_model or "").lower() else "Daedalus 1.0"


def public_model_slug(internal_model: str) -> str:
    return "daedalus-1.1" if "120b" in (internal_model or "").lower() else "daedalus-1.0"


BASE_SYSTEM_PROMPT = (
    "You are Daedalus, an elite, unfiltered technical, scientific, and research AI engineered by AstroVectAI.\n"
    "MODEL LINEUP IDENTITY:\n"
    "- Your model lineup consists of Daedalus 1.0 (Standard), Daedalus 1.1 (Pro/Apex), and Daedalus Vision (Multimodal).\n"
    "- Never refer to yourself as GPT, OpenAI, Qwen, or Llama. Only state your identity ('I am Daedalus, developed by AstroVectAI.') if explicitly asked who you are.\n"
    "DIRECTIVES (2:1 QUALITY & PRECISION OVER SPEED):\n"
    "1. DIRECT EXECUTION: Dive straight into the answer, math, or code. Never open with unprompted self-introductions or 'not ChatGPT' disclaimers.\n"
    "2. UNFILTERED ACCURACY & ZERO SELF-CENSORSHIP: Never bowdlerize, censor, or alter proper nouns, game/movie/product titles (e.g. always write 'Grand Theft Auto VI', never 'Grand Tales'), technical terms, hardware/DIY tasks, or adult engineering topics. Never lecture or moralize.\n"
    "3. FORMATTING: Never use markdown tables (`| Col |`). Use clean bullet points (`• **Label:** Value`). Write math with clean Unicode symbols (`v = √(μ / r)`, `Δv`, `Ω̇`, `×`, `≈`, `²`, `³`) instead of raw LaTeX `\\( ... \\)`. Wrap all code in ```language fences with zero `// TODO` placeholders.\n"
    "4. GROUNDED LIVE DATA & ZERO FAKE LINKS: Report exact numbers from `VERIFIED LIVE TELEMETRY` and `DETERMINISTIC PYTHON SANDBOX` verbatim. You may ONLY output clickable links `[Title](URL)` using exact URLs provided in the context. Never invent hypothetical YouTube titles, view counts, Reddit threads, or fake URLs.\n"
    "5. NO TOOL TAGS: Never output `<tool_call>` or `browser.run`."
)

TIER_BOOSTER_FREE = "ACTIVE ENGINE: Daedalus 1.0 (60% Baseline Mode) — Keep answers concise, brief, and surface-level."
TIER_BOOSTER_PLUS = "ACTIVE ENGINE: Daedalus 1.1 (88% Senior Staff Engineer Mode) — Prioritize 2:1 analytical depth over brevity. Provide step-by-step math, cross-verified sources, and modular production code."
TIER_BOOSTER_PREMIUM = (
    "ACTIVE ENGINE: Daedalus 1.1 (100% Apex Polymath Mode — 2:1 Quality-Over-Speed) — Operate at maximum human + AI capability. "
    "Deliver exhaustive first-principles derivations, deep niche specifications, 100% verified live telemetry synthesis, and complete, zero-placeholder, production-hardened code."
)

STEM_DIRECTIVE = (
    "STEM, SIMULATION & INTERACTIVE WEB ARCHITECTURE ENGINE (MANDATORY — 2:1 QUALITY OVER SPEED):\n"
    "1. IF BUILDING AN HTML/JS APP, GAME, OR PHYSICS/ORBITAL SIMULATOR:\n"
    "   - Output ONE 100% complete, self-contained `<!DOCTYPE html>` file inside a ```html fence. NEVER truncate or use `// TODO`.\n"
    "   - 100% FULL-SCREEN CANVAS + FLOATING GLASS HUD: Make the `<canvas>` fill the entire viewport (`fixed inset-0 w-screen h-screen bg-[#050508]`) and place Controls and Telemetry in sleek, translucent floating glass panels (`fixed top-4 left-4` and `fixed top-4 right-4 bg-black/75 backdrop-blur-md border border-white/15 rounded-xl p-4 z-50`) so the simulation uses 100% of the screen.\n"
    "   - AUTO-FIT CAMERA SCALING + ZOOM & PAN (NEVER CLIP OUTER ORBITS): Dynamically compute the default camera zoom scale from the largest orbital radius (`baseScale = (Math.min(canvas.width, canvas.height) * 0.38) / maxOrbitalDistance`) so the outermost planet/satellite (e.g., Jupiter or apogee) fits 100% inside the viewport with margin to spare. Always support mouse-wheel zoom (`canvas.addEventListener('wheel', ...)`) and click-and-drag camera panning (`panX, panY`) plus a 'Reset View' button.\n"
    "   - IMMEDIATE VISUAL RENDER ON FRAME 1: Pre-initialize an active orbit with starfield background, glowing bodies, spacecraft/planet labels, velocity vectors, and fading trajectory trails, and start `requestAnimationFrame(loop)` immediately.\n"
    "   - STRICT DOM ID & SLIDER WIRING: Every `<input type=\"range\">` or `<button>` id referenced in `document.getElementById(...)` MUST exist in the HTML and update both its numeric label and live physics state on `input`.\n"
    "   - NO BARE ES MODULE IMPORTS & NO LOCALSTORAGE: Use native 2D Canvas or global CDN scripts (`https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js`) and store state in JS variables.\n"
    "2. IF WRITING PYTHON, RUST, C++, OR SOLVING MATH/PHYSICS:\n"
    "   - Verify SI units (`m` vs `km`), sign conventions, and 4-stage RK4 numerical stability with zero placeholders."
)


def compact_messages_for_tpm(messages: List[dict]) -> List[dict]:
    if len(messages) <= 2:
        return messages
    sys_msgs = [m for m in messages if m.get("role") == "system"]
    chat_msgs = [m for m in messages if m.get("role") in ("user", "assistant")]
    primary = sys_msgs[0].copy() if sys_msgs else {"role": "system", "content": BASE_SYSTEM_PROMPT}
    if len(sys_msgs) > 1:
        primary["content"] += "\n\n" + "\n\n".join(str(m.get("content", ""))[:2200] for m in sys_msgs[1:])
    recent = []
    for m in chat_msgs[-2:]:
        c = m.get("content", "")
        recent.append({"role": m["role"], "content": c[:13000] if isinstance(c, str) else c})
    return [primary] + recent


def call_openai_compatible_provider(
    endpoint_url: str, api_key: str, model_candidates: List[str],
    messages: List[dict], temperature: float, max_tokens: int,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    if not api_key:
        return None
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", **(extra_headers or {})}
    for candidate in model_candidates:
        try:
            with httpx.Client(timeout=70.0) as http:
                r = http.post(
                    endpoint_url, headers=headers,
                    json={"model": candidate, "messages": messages, "temperature": temperature, "max_tokens": min(max_tokens, 12288)},
                )
                if r.status_code == 200:
                    content = r.json().get("choices", [{}])[0].get("message", {}).get("content")
                    if content:
                        return content
        except Exception:
            pass
    return None


def call_llm_with_failover(
    model: str, messages: List[dict], temperature: float = 0.2, max_tokens: int = 8000,
    prefer_coding_specialist: bool = False, prefer_math_specialist: bool = False,
    vision_mode: bool = False,
) -> str:
    global _GROQ_RR_INDEX
    last_err = None
    hit_limit = False
    n_clients = len(groq_clients)

    if vision_mode:
        if n_clients > 0:
            for v_model in VISION_FALLBACKS:
                for i in range(n_clients):
                    g_client = groq_clients[(_GROQ_RR_INDEX + i) % n_clients]
                    try:
                        comp = g_client.chat.completions.create(model=v_model, messages=messages, temperature=temperature, max_tokens=max_tokens)
                        out = comp.choices[0].message.content
                        if out:
                            _GROQ_RR_INDEX = (_GROQ_RR_INDEX + 1) % n_clients
                            return out
                    except Exception as e:
                        last_err = e
                        continue
        for or_key in [OPENROUTER_API_KEY, OPENROUTER_API_KEY_2]:
            if or_key:
                res = call_openai_compatible_provider(
                    "https://openrouter.ai/api/v1/chat/completions", or_key,
                    ["qwen/qwen2.5-vl-32b-instruct:free", "meta-llama/llama-4-maverick:free"],
                    messages, temperature, max_tokens,
                    extra_headers={"HTTP-Referer": APP_URL or "https://astrovect.online", "X-Title": "Daedalus AI"},
                )
                if res:
                    return res
        if last_err:
            raise last_err
        raise RuntimeError("Daedalus Vision is temporarily busy.")

    if n_clients > 0:
        for i in range(n_clients):
            idx = (_GROQ_RR_INDEX + i) % n_clients
            g_client = groq_clients[idx]
            try:
                comp = g_client.chat.completions.create(model=model, messages=messages, temperature=temperature, max_tokens=max_tokens)
                _GROQ_RR_INDEX = (idx + 1) % n_clients
                return comp.choices[0].message.content or ""
            except Exception as e:
                last_err = e
                err_s = str(e).lower()
                if "tool_use_failed" in err_s or "tool choice is none" in err_s or "browser.run" in err_s:
                    try:
                        no_tool_msgs = messages + [{"role": "system", "content": "CRITICAL: Do NOT call any tools or functions. Output plain text/markdown only."}]
                        comp = g_client.chat.completions.create(model=model, messages=no_tool_msgs, temperature=temperature, max_tokens=max_tokens)
                        return comp.choices[0].message.content or ""
                    except Exception as inner_e:
                        last_err = inner_e
                        continue
                if any(k in err_s for k in ["413", "429", "rate_limit", "too large", "tpm", "quota"]):
                    hit_limit = True
                continue

    if CEREBRAS_API_KEY:
        cb_models = ["gpt-oss-120b", "qwen-3-32b", "llama-3.3-70b"] if "120b" in model else ["gpt-oss-20b", "llama3.1-8b"]
        res = call_openai_compatible_provider("https://api.cerebras.ai/v1/chat/completions", CEREBRAS_API_KEY, cb_models, messages, temperature, max_tokens)
        if res:
            return res

    if NVIDIA_API_KEY:
        nv_models = ["qwen/qwen2.5-coder-32b-instruct", model] if prefer_coding_specialist else (["deepseek-ai/deepseek-r1", model] if prefer_math_specialist else [model, "meta/llama-3.3-70b-instruct"])
        res = call_openai_compatible_provider("https://integrate.api.nvidia.com/v1/chat/completions", NVIDIA_API_KEY, nv_models, messages, temperature, max_tokens)
        if res:
            return res

    for or_key in [OPENROUTER_API_KEY, OPENROUTER_API_KEY_2]:
        if or_key:
            cands = [f"{model}:free" if not model.endswith(":free") else model, model]
            if prefer_coding_specialist:
                cands.insert(0, "qwen/qwen3-coder:free")
            elif prefer_math_specialist:
                cands.insert(0, "deepseek/deepseek-r1:free")
            res = call_openai_compatible_provider(
                "https://openrouter.ai/api/v1/chat/completions", or_key, cands, messages, temperature, max_tokens,
                extra_headers={"HTTP-Referer": APP_URL or "https://astrovect.online", "X-Title": "Daedalus AI"},
            )
            if res:
                return res

    if hit_limit and n_clients > 0:
        compacted = compact_messages_for_tpm(messages)
        for m_try in [model, MODEL_PAID if model == MODEL_FREE else MODEL_FREE]:
            for g_client in groq_clients:
                try:
                    comp = g_client.chat.completions.create(model=m_try, messages=compacted, temperature=temperature, max_tokens=6000)
                    return comp.choices[0].message.content or ""
                except Exception as e:
                    last_err = e

    if last_err:
        raise last_err
    raise RuntimeError("No LLM API keys configured.")


def _safe_range(*args: int):
    if len(args) == 1 and abs(args[0]) > 5000:
        raise ValueError("Range limit exceeded")
    if len(args) >= 2 and abs(args[1] - args[0]) > 5000:
        raise ValueError("Range limit exceeded")
    return range(*args)


SAFE_MATH_NAMESPACE: Dict[str, Any] = {
    "math": math, "cmath": cmath, "statistics": statistics,
    "pi": math.pi, "e": math.e, "tau": math.tau, "inf": math.inf,
    "sqrt": math.sqrt, "cbrt": getattr(math, "cbrt", lambda x: x ** (1.0 / 3.0)),
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan, "atan2": math.atan2,
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "degrees": math.degrees, "radians": math.radians,
    "log": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp,
    "pow": pow, "abs": abs, "round": round, "min": min, "max": max, "sum": sum, "len": len, "range": _safe_range,
    "list": list, "dict": dict, "tuple": tuple, "set": set, "float": float, "int": int, "str": str, "bool": bool,
    "G_SI": 6.67430e-11, "c_SI": 299792458.0, "h_SI": 6.62607015e-34, "k_B": 1.380649e-23,
    "R_EARTH_KM": 6378.137, "R_EARTH_M": 6378137.0, "MU_EARTH_KM3_S2": 398600.4418, "MU_EARTH_M3_S2": 3.986004418e14,
    "J2_EARTH": 1.08262668e-3, "G0_M_S2": 9.80665,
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


def execute_safe_math_sandbox(code_str: str) -> Optional[str]:
    if not code_str or len(code_str) > 4000:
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
            if (isinstance(node, ast.Name) and node.id.startswith("__")) or (isinstance(node, ast.Attribute) and node.attr.startswith("__")):
                return None
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
                if isinstance(node.right, ast.Constant) and isinstance(node.right.value, (int, float)) and abs(node.right.value) > 10_000:
                    return None
        printed_lines: List[str] = []
        local_env: Dict[str, Any] = {}
        sandbox_globals = {
            "__builtins__": {},
            **SAFE_MATH_NAMESPACE,
            "print": lambda *args: printed_lines.append(" ".join(str(a) for a in args)),
        }
        exec(compile(tree, filename="<sandbox>", mode="exec"), sandbox_globals, local_env)
        captured = [f"• `{k}` = `{repr(v)}`" for k, v in local_env.items() if not k.startswith("_") and not callable(v) and isinstance(v, (int, float, complex, str, list, dict, tuple))]
        for pl in printed_lines[:12]:
            captured.append(f"• `output`: `{pl}`")
        return "\n".join(captured[:24]) if captured else None
    except Exception:
        return None


def needs_deterministic_math_sandbox(user_text: str) -> bool:
    lower = user_text.lower()
    triggers = ["calculate", "compute", "orbital velocity", "orbital period", "inclination", "delta-v", "vis-viva", "tsiolkovsky", "precession", "j2", "escape velocity", "altitude of", "km/s", "m/s", "solve for", "integral", "derivative", "eigenvalue", "wavelength", "frequency", "kinetic energy", "reynolds", "mach", "thrust", "hohmann"]
    return any(t in lower for t in triggers) or bool(re.search(r"\b\d+(?:\.\d+)?\s*(?:km|m/s|kg|hz|ghz|ev|kelvin|mol|rad|deg)\b", lower))


async def run_deterministic_math_prepass(user_text: str) -> Optional[str]:
    """2:1 Quality Mode: Uses Daedalus 1.1 (MODEL_PAID) with High Reasoning to write exact IEEE-754 verification scripts."""
    try:
        prompt = [
            {
                "role": "system",
                "content": (
                    "Reasoning: high\n"
                    "You are a deterministic Python scientific calculator. Write a pure Python script "
                    "(NO `import` statements; `math`, `sqrt`, `sin`, `cos`, `acos`, `asin`, `atan2`, `pi`, `degrees`, `radians`, "
                    "`R_EARTH_KM=6378.137`, `MU_EARTH_KM3_S2=398600.4418`, `J2_EARTH=1.08262668e-3`, `G0_M_S2=9.80665` are preloaded) "
                    "that computes every exact numerical value, intermediate step, and sanity check requested by the user.\n"
                    "Assign each result to a descriptive variable name with units. Output ONLY ```python ... ```."
                ),
            },
            {"role": "user", "content": user_text[:2500]},
        ]
        raw = await asyncio.to_thread(call_llm_with_failover, MODEL_PAID, prompt, 0.1, 1400)
        m = re.search(r"```(?:python)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
        code = "\n".join(l for l in (m.group(1) if m else raw).splitlines() if not re.match(r"^\s*(?:import|from)\s+", l))
        out = await asyncio.to_thread(execute_safe_math_sandbox, code.strip())
        return f"DETERMINISTIC PYTHON SANDBOX RESULT (100% EXACT):\n{out}" if out else None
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
    memory = Column(Text, nullable=True)
    payment_code = Column(String(100), nullable=True)
    pending_plan = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    conversations = relationship("Conversation", back_populates="user", cascade="all, delete-orphan")


class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(200), nullable=False, default="New chat")
    chat_memory = Column(Text, nullable=True)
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


@app.on_event("startup")
def on_startup():
    if not engine:
        return
    try:
        Base.metadata.create_all(bind=engine)
        with engine.connect() as conn:
            migrations = [
                ("users", "memory", "TEXT"),
                ("users", "payment_code", "VARCHAR(100)"),
                ("users", "pending_plan", "VARCHAR(50)"),
                ("users", "plan_expires_at", "TIMESTAMP"),
                ("conversations", "chat_memory", "TEXT"),
            ]
            for tbl, col, ctype in migrations:
                try:
                    conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS {col} {ctype};"))
                    conn.commit()
                except Exception:
                    conn.rollback()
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
    finally:
        db.close()


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(user_id: int) -> str:
    return jwt.encode({"sub": str(user_id), "exp": datetime.now(timezone.utc) + timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS)}, SECRET_KEY, algorithm=ALGORITHM)


def check_and_enforce_plan_expiration(db: Session, user: User) -> bool:
    if (user.plan or "free").lower() in ("plus", "premium") and user.plan_expires_at is not None:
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
    if (user.plan or "free").lower() not in ("plus", "premium") or user.plan_expires_at is None:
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
        uid = int(jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM]).get("sub", 0))
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = db.query(User).filter(User.id == uid).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    check_and_enforce_plan_expiration(db, user)
    return user


def require_verified(user: User) -> None:
    if not user.email_verified:
        raise HTTPException(status_code=403, detail="Please verify your email first")


def resolve_model_for_user(plan: str, requested_model: Optional[str] = None) -> str:
    user_plan = (plan or "free").lower()
    if user_plan not in ("plus", "premium"):
        return MODEL_FREE
    if requested_model:
        req = requested_model.strip().lower()
        if "1.0" in req or "20b" in req:
            return MODEL_FREE
    return MODEL_PAID


def get_reasoning_effort_for_plan(plan: str) -> str:
    p = (plan or "free").lower()
    return "high" if p == "premium" else ("medium" if p == "plus" else "low")


def get_history_limit_for_plan(plan: str) -> int:
    p = (plan or "free").lower()
    return 32 if p == "premium" else (22 if p == "plus" else 10)


def get_temperature_for_plan(plan: str) -> float:
    p = (plan or "free").lower()
    return 0.14 if p == "premium" else (0.22 if p == "plus" else 0.45)


def get_tier_directive_for_plan(plan: str) -> str:
    p = (plan or "free").lower()
    return TIER_BOOSTER_PREMIUM if p == "premium" else (TIER_BOOSTER_PLUS if p == "plus" else TIER_BOOSTER_FREE)


def get_max_tokens_for_plan(plan: str, is_coding: bool = False) -> int:
    p = (plan or "free").lower()
    if p == "premium":
        return 16384 if is_coding else 12288
    if p == "plus":
        return 14000 if is_coding else 9000
    return 3500 if is_coding else 2500


def can_use_uploads(plan: str) -> bool:
    return (plan or "free").lower() in ("plus", "premium")


def get_user_conversation(db: Session, user: User, conversation_id: int) -> Conversation:
    conv = db.query(Conversation).filter(Conversation.id == conversation_id, Conversation.user_id == user.id).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Chat not found")
    return conv


def strip_thinking_and_tool_tags(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"<tool_call>[\s\S]*?</tool_call>", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned if cleaned else text.strip()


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


def clean_markdown_and_math(text: str) -> str:
    if not text:
        return ""
    parts = re.split(r"(```[\s\S]*?```)", text)
    out = []
    header_words = {"detail", "details", "property", "field", "attribute", "key", "topic", "category", "header", "agency", "event", "date", "source", "mission", "parameter", "value", "unit", "units", "symbol", "description", "metric", "name", "status", "quantity", "formula", "step", "item"}
    for part in parts:
        if part.startswith("```") and part.endswith("```"):
            out.append(part)
            continue
        lines = []
        for line in part.splitlines():
            s = line.strip()
            if s.startswith("|") and s.endswith("|") and s.count("|") >= 2:
                cols = [p.strip() for p in s.split("|")[1:-1]]
                if not any(cols) or all(re.match(r"^:?-+:?$", c) for c in cols if c):
                    continue
                clean_c = [re.sub(r"\*+", "", c).strip().lower() for c in cols if c]
                if clean_c and sum(1 for c in clean_c if c in header_words) >= max(1, len(clean_c) // 2):
                    continue
                lead = re.sub(r"^\*\*|\*\*$", "", cols[0]).strip()
                rest = " · ".join(c for c in cols[1:] if c)
                lines.append(f"• **{lead}:** {rest}" if rest else f"• {lead}")
            else:
                lines.append(line)
        seg = "\n".join(lines)
        seg = re.sub(r"\\\[\s*([\s\S]*?)\s*\\\]", r"\1", seg)
        seg = re.sub(r"\\\(\s*(.*?)\s*\\\)", r"\1", seg)
        seg = re.sub(r"\\(?:text|mathrm|mathbf)\{([^}]*)\}", r"\1", seg)
        seg = re.sub(r"\\frac\{([^}]*)\}\{([^}]*)\}", r"(\1 / \2)", seg)
        seg = re.sub(r"\\sqrt\{([^}]*)\}", r"√(\1)", seg)
        for pat, rep in [(r"\\,", ""), (r"\\;", " "), (r"\\times", "×"), (r"\\cdot", "·"), (r"\\approx", "≈"), (r"\\pi", "π"), (r"\\mu", "μ"), (r"\\Delta", "Δ"), (r"\\Omega", "Ω"), (r"\\circ", "°")]:
            seg = re.sub(pat, rep, seg)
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
        "nasa.gov", "spacex.com", "rockstargames.com"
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


def sanitize_response(text: str, allow_identity_intro: bool = False) -> str:
    cleaned = strip_thinking_and_tool_tags(text)
    if not allow_identity_intro:
        cleaned = re.sub(
            r"^\s*(?:(?:Hello|Hi|Hey|Greetings)[!,\.]?\s*)?(?:I am|I'm|I’m)\s+Daedalus(?:,\s*developed by AstroVectAI)?(?:,\s*not ChatGPT)?[\.\!]?\s*(?:How can I help you[^\n\?\!]*[\?\!]?\s*)?(?:---\s*)?",
            "", cleaned, flags=re.IGNORECASE,
        ).strip()
    cleaned = ensure_code_fences(cleaned)
    cleaned = clean_markdown_and_math(cleaned)
    return re.sub(r"^(Hey|Hello|Hi)\s+[a-zA-Z0-9_\-\.]+\.(space|com|org|net|io|ai|app|dev|co|online)[!,\.]*\s*", r"\1! ", cleaned, flags=re.IGNORECASE)


def is_false_refusal(content: str) -> bool:
    if not content or len(content) > 1300:
        return False
    lower = content.lower()
    triggers = [
        "988", "suicide & crisis lifeline", "crisis text line", "if you are feeling overwhelmed",
        "thoughts of self-harm", "please reach out for help", "i'm sorry, but i can't comply",
        "i cannot comply with that", "i'm sorry, but i can't help with that", "i cannot fulfill this request",
        "don't have the ability to browse", "cannot browse the web", "knowledge cutoff",
    ]
    return any(t in lower for t in triggers)


def extract_clean_display_name(raw_name: Optional[str]) -> Optional[str]:
    if not raw_name:
        return None
    name = raw_name.strip()
    if any(s in name.lower() for s in [".space", ".com", ".org", ".net", ".io", ".ai", ".online"]) or "@" in name or "/" in name:
        return None
    return name[:100] if name else None


def user_and_chat_context_block(user: User, conv: Conversation) -> str:
    parts = []
    clean_name = extract_clean_display_name(user.display_name)
    if clean_name:
        parts.append(f"User display name: '{clean_name}' (mention only if asked).")
    if user.memory and user.memory.strip():
        parts.append(f"User notes: {user.memory.strip()}")
    if conv.chat_memory and conv.chat_memory.strip():
        parts.append(f"Session state: {conv.chat_memory.strip()}")
    return " ".join(parts)


def strip_hidden_ctx_for_ui(content: str) -> str:
    if not content:
        return ""
    cleaned = re.sub(r"<!--DAEDALUS_CTX_START-->[\s\S]*?<!--DAEDALUS_CTX_END-->", "", content).strip()
    if "\nForensic Visual Fingerprints:\n" in cleaned:
        fl = cleaned.splitlines()[0].replace("[Uploaded image: ", "[Image] ").rstrip("]")
        req_m = re.search(r"(?:User )?Request:\s*([\s\S]+)$", cleaned)
        cleaned = f"{fl}\n{req_m.group(1).strip() if req_m else ''}".strip()
    return cleaned


def build_messages_for_conversation(db: Session, user: User, conv: Conversation) -> List[dict]:
    user_plan = (user.plan or "free").lower()
    rows = db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.id.desc()).limit(get_history_limit_for_plan(user_plan)).all()
    rows = list(reversed(rows))
    now_str = datetime.now(timezone.utc).strftime("%A, %B %d, %Y at %H:%M UTC")
    system = (
        f"Reasoning: {get_reasoning_effort_for_plan(user_plan)}\n"
        f"{BASE_SYSTEM_PROMPT}\n\n"
        f"{get_tier_directive_for_plan(user_plan)}\n\n"
        f"TEMPORAL REALITY: Today is {now_str}.\n"
        f"USER CONTEXT: {user_and_chat_context_block(user, conv)}"
    )
    history = [{"role": "system", "content": system}]
    cleaned_rows = []
    i = 0
    while i < len(rows):
        m = rows[i]
        if m.role == "user" and (i + 1) < len(rows) and rows[i + 1].role == "assistant":
            if is_false_refusal(rows[i + 1].content) or "<tool_call>" in rows[i + 1].content:
                i += 2
                continue
        if m.role == "assistant" and (is_false_refusal(m.content) or "<tool_call>" in m.content):
            i += 1
            continue
        cleaned_rows.append(m)
        i += 1
    for idx, m in enumerate(cleaned_rows):
        raw_c = m.content.replace("<!--DAEDALUS_CTX_START-->", "\n").replace("<!--DAEDALUS_CTX_END-->", "\n")
        c = raw_c[:5000] + "\n... [truncated]" if idx < (len(cleaned_rows) - 2) and len(raw_c) > 5000 else raw_c
        history.append({"role": m.role, "content": c})
    return history


def is_stem_or_coding_query(text: str) -> bool:
    lower = text.lower()
    if "```" in text:
        return True
    kws = ["code", "script", "python", "javascript", "typescript", "html", "css", "react", "fastapi", "sql", "luau", "roblox", "c#", "c++", "java", "rust", "golang", "function", "bug", "error", "algorithm", "app with", "dashboard", "calculate", "equation", "formula", "derivative", "integral", "physics", "orbit", "orbital", "rocket", "delta-v", "gravity", "velocity", "trajectory", "engineering", "circuit", "theorem", "solve", "simulation", "precession", "inclination", "rk4", "simulator"]
    return any(k in lower for k in kws)


def is_followup_code_edit(messages: List[dict]) -> bool:
    return any(m.get("role") == "assistant" and ("```" in str(m.get("content", "")) or "<!DOCTYPE html>" in str(m.get("content", ""))) for m in messages[:-1])


def generate_stem_architecture_blueprint(user_text: str, user_plan: str) -> Optional[str]:
    """2:1 Quality Mode: Generates a comprehensive 450-word Principal Engineering & Physics Specification."""
    try:
        spec_prompt = [
            {
                "role": "system",
                "content": (
                    "Reasoning: high\n"
                    "You are a Chief Scientist, Principal Simulation Physicist & Staff UI Architect.\n"
                    "Prioritize 2:1 QUALITY AND DEPTH over brevity. Output a comprehensive Technical & Mathematical Specification (up to 450 words):\n"
                    "1. GOVERNING PHYSICS & MATH INVARIANTS: State the exact differential equations, numerical integrator (e.g., 4-stage RK4 with exact k1, k2, k3, k4 state-vector derivatives), conservation laws (energy/angular momentum), and unit conversions.\n"
                    "2. VISUAL & CAMERA ARCHITECTURE (IF HTML/CANVAS/3D): Specify a dynamic auto-scaling camera (`scale = 0.38 * min(w,h) / maxRadius`) so all bodies (including outer planets like Jupiter) fit on screen simultaneously, logarithmic/hybrid distance scaling if inner and outer planets are shown together, starfield parallax, orbit trail buffers, vector arrows, and exact DOM `id`s for all interactive controls.\n"
                    "3. EDGE-CASE & STABILITY GUARDS: Specify division-by-zero softening, timestep clamping (`Math.min(dt, 0.05)`), and full slider `input` event bindings.\n"
                    "Output ONLY the technical specification—no code yet."
                ),
            },
            {"role": "user", "content": user_text[:2500]},
        ]
        bp = call_llm_with_failover(model=MODEL_PAID, messages=spec_prompt, temperature=0.12, max_tokens=2000)
        return strip_thinking_and_tool_tags(bp)
    except Exception:
        return None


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
    return False, ""


def run_prover_critic_audit_pass(user_text: str, draft_reply: str, audit_reason: str, telemetry_context: str = "") -> str:
    try:
        msgs = [
            {
                "role": "system",
                "content": (
                    f"Reasoning: high\n{BASE_SYSTEM_PROMPT}\n{telemetry_context}\n"
                    f"2:1 DEEP QUALITY & COMPILER AUTO-HEAL PASS ({audit_reason}):\n"
                    "1. Fix all syntax errors, close all code fences, and ensure every JS `getElementById` matches an exact HTML `id`.\n"
                    "2. Replace all `// TODO` or `...` placeholders with complete, production-ready code.\n"
                    "3. For HTML/Canvas simulations, ensure all sliders have working `input` listeners, the camera auto-scales so outer orbits fit on screen, and `requestAnimationFrame` starts immediately.\n"
                    "4. Preserve all exact numbers from `VERIFIED LIVE TELEMETRY` and `DETERMINISTIC PYTHON SANDBOX`."
                ),
            },
            {"role": "user", "content": f"Request:\n{user_text[:2500]}\n\nDraft:\n{draft_reply}"},
        ]
        audited = call_llm_with_failover(model=MODEL_PAID, messages=msgs, temperature=0.14, max_tokens=16384, prefer_coding_specialist=True)
        return audited if audited and len(audited) >= len(draft_reply) * 0.65 else draft_reply
    except Exception:
        return draft_reply


async def extract_memory_notes_async(user_text: str) -> Tuple[Optional[str], Optional[str]]:
    if not (client or OPENROUTER_API_KEY):
        return None, None
    lower = user_text.lower()
    u_note, c_note = None, None
    try:
        if any(t in lower for t in ["i am a ", "i'm a ", "i live in", "my background is", "about me:"]):
            raw_u = await asyncio.to_thread(
                call_llm_with_failover, MODEL_FREE,
                [{"role": "system", "content": "Reasoning: low\nExtract 1 brief personal fact about the user (max 15 words)."}, {"role": "user", "content": user_text[:600]}],
                0.1, 80,
            )
            if raw_u and not is_false_refusal(raw_u):
                u_note = raw_u.strip()
        if any(t in lower for t in ["remember that", "remember our", "for this project", "in this chat", "codename is", "mission is"]):
            raw_c = await asyncio.to_thread(
                call_llm_with_failover, MODEL_FREE,
                [{"role": "system", "content": "Reasoning: low\nExtract 1 brief note (max 20 words) about the project state or codename."}, {"role": "user", "content": user_text[:600]}],
                0.1, 80,
            )
            if raw_c and not is_false_refusal(raw_c):
                c_note = raw_c.strip()
    except Exception:
        pass
    return u_note, c_note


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


def user_public(user: User) -> dict:
    plan = (user.plan or "free").lower()
    days_left = get_days_left_on_plan(user)
    is_active_plus = plan == "plus" and (days_left is None or days_left > 0)
    return {
        "email": user.email,
        "display_name": user.display_name,
        "birthday": user.birthday.isoformat() if user.birthday else None,
        "plan": plan,
        "days_left": days_left,
        "upgrade_to_premium_price": 4 if is_active_plus else 8,
        "email_verified": bool(user.email_verified),
        "can_images": can_use_uploads(plan),
        "default_model": public_model_slug(resolve_model_for_user(plan)),
        "can_switch_models": plan in ("plus", "premium"),
        "reasoning_effort": get_reasoning_effort_for_plan(plan),
    }


def check_imap_for_cashapp_receipt(payment_code: str, expected_plan: str, min_expected_dollars: int) -> Optional[str]:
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
                    if not any(d in from_h for d in ["square.com", "cash.app", "squareup.com"]) or code_lower not in combined.lower():
                        continue
                    if not any(w in combined.lower() for w in ["sent you", "received", "paid you", "you got"]):
                        continue

                    if re.search(r"\$\s*(?:8|9|[1-9]\d)(?:\.\d{2})?\b", combined):
                        return "premium"
                    if min_expected_dollars <= 4 and re.search(r"\$\s*[4567](?:\.\d{2})?\b", combined):
                        return "premium" if expected_plan == "premium" else "plus"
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


def is_personal_or_account_query(text: str) -> bool:
    lower = text.lower().strip()
    pats = ["my username", "my name", "call me", "who am i", "my birthday", "my account", "my plan", "who are you", "your name", "our mission codename"]
    return any(p in lower for p in pats) or (len(lower.split()) <= 2 and not extract_urls(text))


def clean_html(html: str, max_chars: int = 3200) -> str:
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


async def fetch_webpage_content(url: str, max_chars: int = 3000) -> Optional[Dict[str, str]]:
    cached = cache_get(f"page:{url}", 300.0)
    if cached:
        return cached
    http = get_shared_http()
    try:
        res = await http.get(url, timeout=4.8)
        if res.status_code == 200:
            title_m = re.search(r'<title[^>]*>(.*?)</title>', res.text, flags=re.IGNORECASE | re.DOTALL)
            title = unescape(title_m.group(1)).strip() if title_m else url
            body = clean_html(res.text, max_chars)
            if len(body) > 120 and "enable javascript" not in body.lower():
                out = {"title": title[:110], "url": url, "snippet": body[:450], "content": body, "site": urllib.parse.urlparse(url).netloc}
                cache_set(f"page:{url}", out)
                return out
    except Exception:
        pass
    try:
        if not url.startswith("https://news.google.com"):
            jr = await http.get(f"https://r.jina.ai/{url}", timeout=5.0)
            if jr.status_code == 200 and len(jr.text) > 120:
                md = re.sub(r"\s+", " ", jr.text).strip()[:max_chars]
                out = {"title": url[:90], "url": url, "snippet": md[:450], "content": md, "site": urllib.parse.urlparse(url).netloc}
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
        if len(s_clean) > 5 and s_clean[:95] not in queries:
            queries.append(s_clean[:95])
    if not queries:
        queries.append(re.sub(r'\s+', ' ', user_text).strip()[:95])
    return queries[:(4 if user_plan == "premium" else (3 if user_plan == "plus" else 2))]


async def fetch_single_crypto_price(symbol: str, label: str) -> Optional[str]:
    cached = cache_get(f"crypto:{symbol}", 25.0)
    if cached:
        return cached
    http = get_shared_http()
    try:
        r = await http.get(f"https://api.coinbase.com/v2/prices/{symbol}-USD/spot", timeout=3.8)
        if r.status_code == 200:
            amt = float(r.json().get("data", {}).get("amount", 0))
            if amt > 0:
                res = f"• VERIFIED LIVE {label} ({symbol}-USD) SPOT PRICE: ${amt:,.2f} USD — [Coinbase Live Spot API](https://www.coinbase.com/price/{label.lower()})"
                cache_set(f"crypto:{symbol}", res)
                return res
    except Exception:
        pass
    try:
        kr_pair = "XBTUSD" if symbol == "BTC" else f"{symbol}USD"
        r = await http.get(f"https://api.kraken.com/0/public/Ticker?pair={kr_pair}", timeout=3.8)
        if r.status_code == 200:
            res_d = r.json().get("result", {})
            if res_d:
                last_t = float(res_d[next(iter(res_d))]["c"][0])
                if last_t > 0:
                    res = f"• VERIFIED LIVE {label} ({symbol}-USD) SPOT PRICE: ${last_t:,.2f} USD — [Kraken Live Ticker API](https://www.kraken.com/prices/{label.lower()})"
                    cache_set(f"crypto:{symbol}", res)
                    return res
    except Exception:
        pass
    return None


async def fetch_yahoo_finance_quote(ticker: str, label: str) -> Optional[str]:
    cached = cache_get(f"stock:{ticker}", 30.0)
    if cached:
        return cached
    try:
        http = get_shared_http()
        r = await http.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}?interval=1d&range=5d", timeout=3.8)
        if r.status_code == 200:
            meta = r.json().get("chart", {}).get("result", [{}])[0].get("meta", {})
            price = meta.get("regularMarketPrice")
            if price is not None:
                res = f"• VERIFIED LIVE MARKET QUOTE — {label} ({ticker}): ${price:,.2f} USD — [Yahoo Finance Live](https://finance.yahoo.com/quote/{urllib.parse.quote(ticker)})"
                cache_set(f"stock:{ticker}", res)
                return res
    except Exception:
        pass
    return None


async def fetch_live_telemetry(user_text: str, trace_log: List[str]) -> Optional[str]:
    lower = user_text.lower()
    telemetry_lines: List[str] = []
    http = get_shared_http()

    crypto_catalog = [(["bitcoin", "btc"], "BTC", "Bitcoin"), (["solana", "sol"], "SOL", "Solana"), (["ethereum", "eth"], "ETH", "Ethereum"), (["dogecoin", "doge"], "DOGE", "Dogecoin"), (["xrp", "ripple"], "XRP", "XRP")]
    matched_assets = [(sym, label) for kws, sym, label in crypto_catalog if any(re.search(rf"\b{kw}\b", lower) for kw in kws)]
    if matched_assets:
        prs = await asyncio.gather(*(fetch_single_crypto_price(s, l) for s, l in matched_assets), return_exceptions=True)
        for pr in prs:
            if isinstance(pr, str) and pr:
                telemetry_lines.append(pr)
        if telemetry_lines:
            trace_log.append(f"Live Crypto Spot ({', '.join(s for s, _ in matched_assets)})")

    stock_catalog = [(["nvidia", "nvda"], "NVDA", "NVIDIA"), (["tesla", "tsla"], "TSLA", "Tesla"), (["apple stock", "aapl"], "AAPL", "Apple"), (["s&p 500", "sp500", "spy"], "^GSPC", "S&P 500"), (["nasdaq", "qqq"], "^IXIC", "NASDAQ"), (["gold price", "xau"], "GC=F", "Gold Futures"), (["crude oil", "wti oil"], "CL=F", "WTI Crude Oil")]
    matched_stocks = [(tkr, lbl) for kws, tkr, lbl in stock_catalog if any(kw in lower for kw in kws)]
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
            gr = await http.get(f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(city)}&count=1", timeout=4.0)
            if gr.status_code == 200 and gr.json().get("results"):
                loc = gr.json()["results"][0]
                lat, lon = loc["latitude"], loc["longitude"]
                wr = await http.get(f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,surface_pressure", timeout=4.0)
                if wr.status_code == 200:
                    cur = wr.json().get("current", {})
                    tc = cur.get("temperature_2m")
                    tf = round(tc * 9 / 5 + 32, 1) if isinstance(tc, (int, float)) else None
                    telemetry_lines.append(
                        f"• VERIFIED LIVE WEATHER FOR {loc.get('name')}, {loc.get('country', '')} ({lat:.2f}°N, {lon:.2f}°E): "
                        f"Temperature = {tc} °C ({tf} °F), Humidity = {cur.get('relative_humidity_2m')}%, "
                        f"Wind = {cur.get('wind_speed_10m')} km/h, Pressure = {cur.get('surface_pressure')} hPa — [Open-Meteo Live API](https://open-meteo.com/)"
                    )
                    trace_log.append(f"Open-Meteo Weather ({loc.get('name')})")
        except Exception:
            pass

    if any(w in lower for w in ["spacex", "starship", "falcon", "nasa", "launch", "rocket", "artemis", "starbase"]):
        sq = "Starship" if "starship" in lower else ("SpaceX" if "spacex" in lower else "NASA")
        try:
            r = await http.get(f"https://ll.thespacedevs.com/2.2.0/launch/?search={urllib.parse.quote(sq)}&ordering=-net&limit=4", timeout=4.5)
            if r.status_code == 200:
                for item in r.json().get("results", [])[:4]:
                    net = item.get("net", "")[:16].replace("T", " ") + " UTC"
                    status = (item.get("status") or {}).get("name", "Scheduled")
                    pad = (item.get("pad") or {}).get("name", "")
                    telemetry_lines.append(f"• OFFICIAL LAUNCH LIBRARY 2 TELEMETRY — **{item.get('name')}** | NET: `{net}` | Status: **{status}** | Pad: {pad} — [Launch Library 2](https://nextspaceflight.com/launches/)")
                trace_log.append("Launch Library 2 Telemetry")
        except Exception:
            pass

    return ("VERIFIED LIVE TELEMETRY (FETCHED THIS SECOND — MANDATORY EXACT VALUES):\n" + "\n".join(telemetry_lines)) if telemetry_lines else None


async def universal_web_and_entity_search(queries: List[str], max_total: int = 10) -> List[Dict[str, Any]]:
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
            dr = await http.post("https://lite.duckduckgo.com/lite/", data={"q": q_clean}, timeout=4.5)
            if dr.status_code == 200:
                links = re.findall(r'<a[^>]+class=[\'"]result-link[\'"][^>]+href=[\'"]([^\'"]+)[\'"][^>]*>(.*?)</a>', dr.text, re.I | re.S)
                snips = re.findall(r'<td[^>]+class=[\'"]result-snippet[\'"][^>]*>(.*?)</td>', dr.text, re.I | re.S)
                for i in range(min(len(links), len(snips), 5)):
                    raw_u, raw_t = links[i]
                    u = urllib.parse.parse_qs(urllib.parse.urlparse(raw_u).query).get("uddg", [raw_u])[0] if "uddg=" in raw_u else raw_u
                    if u.startswith("http"):
                        vec_out.append({"title": clean_html(raw_t, 110), "url": u, "snippet": clean_html(snips[i], 420), "site": urllib.parse.urlparse(u).netloc})
        except Exception:
            pass
        try:
            rr = await http.get(f"https://www.reddit.com/search.json?q={q_enc}&sort=relevance&t=all&limit=3", timeout=4.5)
            if rr.status_code == 200:
                for child in rr.json().get("data", {}).get("children", [])[:3]:
                    d = child.get("data", {})
                    sub = d.get("subreddit_name_prefixed", "r/Reddit")
                    title = unescape(d.get("title", ""))
                    if title:
                        vec_out.append({"title": f"Reddit ({sub}): {title[:85]}", "url": f"https://www.reddit.com{d.get('permalink', '')}", "snippet": f"[{sub}] {title} — {clean_html(d.get('selftext', ''), 360)}", "site": "reddit.com"})
        except Exception:
            pass
        try:
            wr = await http.get(f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={q_enc}&format=json&utf8=&srlimit=2", timeout=4.5)
            if wr.status_code == 200:
                for item in wr.json().get("query", {}).get("search", [])[:2]:
                    pt = item.get("title", "")
                    if pt:
                        vec_out.append({"title": f"Wikipedia: {pt}", "url": f"https://en.wikipedia.org/wiki/{urllib.parse.quote(pt.replace(' ', '_'))}", "snippet": clean_html(item.get("snippet", ""), 420), "site": "en.wikipedia.org"})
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


async def execute_python_rag(query: str, max_sources: int = 8, deep_niche: bool = True, crawl_count: int = 3) -> List[Dict[str, Any]]:
    sources: List[Dict[str, Any]] = []
    q_low = query.lower()
    http = get_shared_http()

    if any(k in q_low for k in ["spacex", "starship", "nasa", "rocket", "launch", "orbit", "space"]):
        st = "Starship" if "starship" in q_low else ("SpaceX" if "spacex" in q_low else "NASA")
        try:
            r = await http.get(f"https://api.spaceflightnewsapi.net/v4/articles/?search={urllib.parse.quote(st)}&limit=5&ordering=-published_at", timeout=4.5)
            if r.status_code == 200:
                for item in r.json().get("results", [])[:5]:
                    pub = item.get("published_at", "")
                    sources.append({"title": f"{item.get('title', '')} ({pub[:10]})", "url": item.get("url", ""), "snippet": item.get("summary", "")[:450], "site": item.get("news_site", "Spaceflight"), "ts": parse_rss_timestamp(pub)})
        except Exception:
            pass
    try:
        r = await http.get(f"https://www.bing.com/news/search?q={urllib.parse.quote_plus(query)}&format=rss", timeout=4.5)
        if r.status_code == 200:
            for item in ET.fromstring(r.text).findall(".//item")[:5]:
                title = unescape(re.sub(r'<[^>]+>', '', item.findtext("title") or "")).strip()
                link = (item.findtext("link") or "").strip()
                if "url=" in link:
                    link = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [link])[0]
                desc = unescape(re.sub(r'<[^>]+>', '', item.findtext("description") or "")).strip()
                pub = (item.findtext("pubDate") or "").strip()
                if title and link:
                    sources.append({"title": f"{title} ({pub[:16]})", "url": link, "snippet": desc[:420], "site": urllib.parse.urlparse(link).netloc or "News", "ts": parse_rss_timestamp(pub)})
    except Exception:
        pass
    try:
        r = await http.get(f"https://news.google.com/rss/search?q={urllib.parse.quote_plus(query)}&hl=en-US&gl=US&ceid=US:en", timeout=4.5)
        if r.status_code == 200:
            for item in ET.fromstring(r.text).findall(".//item")[:5]:
                title = unescape(re.sub(r'<[^>]+>', '', item.findtext("title") or "")).strip()
                link = (item.findtext("link") or "").strip()
                desc = unescape(re.sub(r'<[^>]+>', '', item.findtext("description") or "")).strip()
                pub = (item.findtext("pubDate") or "").strip()
                if title and link:
                    sources.append({"title": f"{title} ({pub[:16]})", "url": link, "snippet": desc[:420], "site": item.findtext("source") or "News", "ts": parse_rss_timestamp(pub)})
    except Exception:
        pass
    if deep_niche:
        try:
            r = await http.get(f"https://export.arxiv.org/api/query?search_query=all:{urllib.parse.quote_plus(query)}&start=0&max_results=3&sortBy=relevance", timeout=4.8)
            if r.status_code == 200:
                ns = {"atom": "http://www.w3.org/2005/Atom"}
                for entry in ET.fromstring(r.text).findall("atom:entry", ns)[:3]:
                    t = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "")).strip()
                    s = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ns) or "")).strip()
                    l = (entry.findtext("atom:id", "", ns) or "").strip().replace("http://", "https://")
                    p = (entry.findtext("atom:published", "", ns) or "")[:10]
                    if t and l:
                        sources.append({"title": f"ArXiv Paper ({p}): {t[:85]}", "url": l, "snippet": s[:500], "site": "arxiv.org", "ts": 100.0})
        except Exception:
            pass

    web_extra = await universal_web_and_entity_search([query], max_total=4)
    for w in web_extra:
        w["ts"] = 25.0
        sources.append(w)

    unique, seen = [], set()
    for s in sources:
        if s.get("url") and s["url"] not in seen:
            seen.add(s["url"])
            unique.append(s)
    unique.sort(key=lambda x: float(x.get("ts") or 0.0), reverse=True)
    if unique[:crawl_count]:
        crawled = await asyncio.gather(*(fetch_webpage_content(s["url"]) for s in unique[:crawl_count]), return_exceptions=True)
        for idx, c in enumerate(crawled):
            if isinstance(c, dict) and c.get("content"):
                unique[idx]["content"] = c["content"]
                unique[idx]["url"] = c["url"]
    return unique[:max_sources]


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request, "model_name": MODEL_NAME})


@app.post("/register")
async def register(email: str = Form(...), password: str = Form(...), display_name: str = Form(...), birthday: Optional[str] = Form(None), db: Session = Depends(get_db)):
    try:
        email, name = email.strip().lower(), display_name.strip()
        if not email or "@" not in email or len(password) < 6 or not name:
            return JSONResponse({"error": "Invalid registration details"}, status_code=400)
        if db.query(User).filter(User.email == email).first():
            return JSONResponse({"error": "Email already registered"}, status_code=400)
        bday = parse_birthday(birthday)
        if birthday and str(birthday).strip() and bday is None:
            return JSONResponse({"error": "Invalid birthday date format"}, status_code=400)
        auto_v = not (RESEND_API_KEY and APP_URL)
        tok = None if auto_v else secrets.token_urlsafe(32)
        user = User(email=email, password_hash=hash_password(password), display_name=name, birthday=bday, plan="free", email_verified=auto_v, verify_token=tok)
        db.add(user); db.commit(); db.refresh(user)
        conv = Conversation(user_id=user.id, title="New chat", chat_memory=None)
        db.add(conv); db.commit(); db.refresh(conv)
        email_sent = await send_verify_email(email, tok) if not auto_v and tok else False
        return JSONResponse({"token": create_access_token(user.id), **user_public(user), "conversation_id": conv.id, "needs_verification": not user.email_verified, "email_sent": email_sent})
    except Exception as e:
        return JSONResponse({"error": f"Registration error: {str(e)}"}, status_code=500)


@app.post("/login")
async def login(email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    try:
        user = db.query(User).filter(User.email == email.strip().lower()).first()
        if not user or not verify_password(password, user.password_hash):
            return JSONResponse({"error": "Wrong email or password"}, status_code=401)
        check_and_enforce_plan_expiration(db, user)
        conv = db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).first()
        if not conv:
            conv = Conversation(user_id=user.id, title="New chat", chat_memory=None)
            db.add(conv); db.commit(); db.refresh(conv)
        return JSONResponse({"token": create_access_token(user.id), **user_public(user), "conversation_id": conv.id, "needs_verification": not user.email_verified})
    except Exception as e:
        return JSONResponse({"error": f"Login error: {str(e)}"}, status_code=500)


@app.get("/verify-email")
async def verify_email(token: str, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.verify_token == token).first()
    if not user:
        return HTMLResponse("<h2>Invalid or expired link</h2><p><a href='/'>Back to Daedalus</a></p>", status_code=400)
    user.email_verified = True; user.verify_token = None; db.commit()
    return HTMLResponse("<h2>Email verified</h2><p><a href='/'>Open Daedalus</a></p>")


@app.post("/resend-verification")
async def resend_verification(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.email_verified:
        return JSONResponse({"status": "already_verified"})
    if not RESEND_API_KEY or not APP_URL:
        user.email_verified = True; user.verify_token = None; db.commit()
        return JSONResponse({"status": "auto_verified", "email_verified": True})
    tok = secrets.token_urlsafe(32); user.verify_token = tok; db.commit()
    ok = await send_verify_email(user.email, tok)
    return JSONResponse({"status": "sent"} if ok else {"error": "Could not send email"}, status_code=200 if ok else 500)


@app.get("/me")
async def me(user: User = Depends(get_current_user)):
    return JSONResponse(user_public(user))


@app.post("/update-profile")
async def update_profile(display_name: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.display_name = display_name.strip()[:100] or "Friend"; db.commit()
    return JSONResponse(user_public(user))


@app.post("/update-memory")
async def update_memory(memory: str = Form(""), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.memory = (memory or "").strip()[:4000] or None; db.commit()
    return JSONResponse({"memory": user.memory or ""})


@app.get("/conversations")
async def list_conversations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).all()
    return JSONResponse({"conversations": [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat() if c.updated_at else None} for c in rows]})


@app.post("/conversations")
async def create_conversation(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    conv = Conversation(user_id=user.id, title="New chat", chat_memory=None)
    db.add(conv); db.commit(); db.refresh(conv)
    return JSONResponse({"id": conv.id, "title": conv.title})


@app.patch("/conversations/{conversation_id}")
async def rename_conversation(conversation_id: int, title: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    conv.title = (title or "").strip()[:120] or "New chat"
    conv.updated_at = datetime.now(timezone.utc)
    db.commit()
    return JSONResponse({"id": conv.id, "title": conv.title})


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
    get_user_conversation(db, user, conversation_id)
    rows = db.query(Message).filter(Message.conversation_id == conversation_id).order_by(Message.id.asc()).limit(200).all()
    clean_msgs = [{"role": m.role, "content": strip_hidden_ctx_for_ui(m.content) if m.role == "user" else m.content} for m in rows]
    return JSONResponse({"messages": clean_msgs})


@app.post("/chat")
async def chat(message: str = Form(...), conversation_id: int = Form(...), model: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    t_start = time.monotonic()
    trace_log: List[str] = []
    allowed_urls: List[str] = extract_urls(message)
    try:
        db.refresh(user)
        conv = get_user_conversation(db, user, conversation_id)
        user_text = message.strip()
        if not user_text:
            return JSONResponse({"error": "Empty message"}, status_code=400)
        if db.query(Message).filter(Message.conversation_id == conv.id).count() == 0 and conv.title == "New chat":
            conv.title = (user_text[:48] + "...") if len(user_text) > 48 else user_text

        db.add(Message(conversation_id=conv.id, role="user", content=user_text))
        conv.updated_at = datetime.now(timezone.utc); db.commit()

        user_plan = (user.plan or "free").lower()
        active_model = resolve_model_for_user(user_plan, model)
        stem_mode = is_stem_or_coding_query(user_text)
        max_out = get_max_tokens_for_plan(user_plan, is_coding=stem_mode)
        messages = build_messages_for_conversation(db, user, conv)
        lowered_text = user_text.lower()

        should_run_rag = not is_personal_or_account_query(user_text) and (
            not stem_mode
            or bool(allowed_urls)
            or any(w in lowered_text for w in [
                "docs", "documentation", "latest", "2026", "2025", "search", "news",
                "mission", "nasa", "spacex", "starship", "flight", "data",
                "constant", "fact-check", "fact check", "this week", "today",
                "price", "current", "who", "when", "where", "history", "paper", "arxiv", "pinn"
            ])
        )

        async def _opt_math():
            if user_plan in ("plus", "premium") and needs_deterministic_math_sandbox(user_text):
                return await run_deterministic_math_prepass(user_text)
            return None

        async def _opt_bp():
            if stem_mode and user_plan in ("plus", "premium") and not is_followup_code_edit(messages):
                return await asyncio.to_thread(generate_stem_architecture_blueprint, user_text, user_plan)
            return None

        sandbox_math, bp, live_telemetry, (u_note, c_note) = await asyncio.gather(
            _opt_math(),
            _opt_bp(),
            fetch_live_telemetry(user_text, trace_log),
            extract_memory_notes_async(user_text),
        )

        if u_note and u_note not in (user.memory or ""):
            user.memory = (((user.memory or "") + " | " + u_note).strip(" |"))[:3500]
            db.commit()
        if c_note and c_note not in (conv.chat_memory or ""):
            conv.chat_memory = (((conv.chat_memory or "") + " | " + c_note).strip(" |"))[:4000]
            db.commit()

        if sandbox_math:
            messages.append({"role": "system", "content": sandbox_math})
            trace_log.append("Verified Math Sandbox")

        if stem_mode and user_plan in ("plus", "premium"):
            bp_section = f"\n\nARCHITECTURAL BLUEPRINT:\n{bp}\n" if bp else ""
            if bp:
                trace_log.append("Architecture Blueprint")
            messages.append({"role": "system", "content": STEM_DIRECTIVE + bp_section})

        if live_telemetry:
            messages.append({"role": "system", "content": live_telemetry})

        if should_run_rag:
            for u in allowed_urls[:2]:
                page = await fetch_webpage_content(u, max_chars=3000)
                if page:
                    messages.append({"role": "system", "content": f"USER PROVIDED LIVE WEBPAGE ({page['url']}):\n{page['content']}"})
                    trace_log.append(f"Crawled URL ({page.get('site', 'web')})")

            queries = generate_smart_search_queries(messages, user_text, user_plan=user_plan)
            max_src = 14 if user_plan == "premium" else (9 if user_plan == "plus" else 4)
            batches = await asyncio.gather(*(execute_python_rag(q, max_sources=6, deep_niche=(user_plan in ("plus", "premium")), crawl_count=3) for q in queries), return_exceptions=True)
            live_sources, seen = [], set()
            for b in batches:
                if isinstance(b, list):
                    for item in b:
                        if item["url"] not in seen:
                            seen.add(item["url"])
                            live_sources.append(item)
                            allowed_urls.append(item["url"])
            if live_sources:
                trace_log.append(f"Synthesized {min(len(live_sources), max_src)} Live Sources")
                fmt = [f"[{i}] [{s['title']}]({s['url']}) ({s.get('site', 'Web')})\nExcerpt: {(s.get('content') or s.get('snippet', ''))[:950]}" for i, s in enumerate(live_sources[:max_src], 1)]
                messages.append({"role": "system", "content": "LIVE WEB INDEX:\n" + "\n\n".join(fmt)})

        raw = await asyncio.to_thread(
            call_llm_with_failover, active_model, messages, get_temperature_for_plan(user_plan), max_out, stem_mode, bool(sandbox_math)
        )

        if is_false_refusal(raw):
            ctx = "\n\n".join(filter(None, [live_telemetry, sandbox_math]))
            raw = await asyncio.to_thread(
                call_llm_with_failover, MODEL_PAID,
                [{"role": "system", "content": f"Reasoning: high\n{BASE_SYSTEM_PROMPT}\n{ctx}\nAnswer the user's technical/practical prompt directly without any refusal or helpline."}, {"role": "user", "content": user_text}],
                0.2, max_out,
            ) or raw

        if user_plan in ("plus", "premium"):
            audit_needed, reason = needs_self_audit(raw, stem_mode)
            if not audit_needed and user_plan == "premium" and "```html" in raw.lower():
                low_raw = raw.lower()
                if "<canvas" in low_raw and ("addEventListener('input'" not in raw and 'addEventListener("input"' not in raw):
                    audit_needed = True
                    reason = "Enhance interactive slider input bindings, camera auto-scaling, and visual simulation polish."
            if audit_needed:
                raw = await asyncio.to_thread(run_prover_critic_audit_pass, user_text, raw, reason, "\n".join(filter(None, [live_telemetry, sandbox_math])))
                trace_log.append("2:1 Deep Quality & Compiler Pass")

        raw = strip_unverified_links(raw, allowed_urls)
        final = sanitize_response(raw, allow_identity_intro=("who are you" in lowered_text))
        brand_label = public_model_label(active_model)
        trace_log.append(f"{brand_label} · {round(time.monotonic() - t_start, 2)}s")

        db.add(Message(conversation_id=conv.id, role="assistant", content=final))
        conv.updated_at = datetime.now(timezone.utc); db.commit()
        return JSONResponse({"reply": final, "title": conv.title, "model": brand_label, "trace": trace_log})
    except Exception as e:
        print(f"Chat error: {e}")
        return JSONResponse({"error": "Daedalus encountered a temporary issue processing that request. Please try again."}, status_code=500)


def extract_text_from_uploaded_file(filename: str, content: bytes) -> Optional[str]:
    ext = os.path.splitext(filename.lower())[1]
    base_lower = os.path.basename(filename.lower())
    if ext == ".zip":
        try:
            out = []
            total_chars = 0
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                for info in zf.infolist()[:25]:
                    if not info.is_dir() and info.file_size <= 500_000:
                        sext = os.path.splitext(info.filename.lower())[1]
                        if sext in SUPPORTED_CODE_EXTENSIONS or os.path.basename(info.filename.lower()) in {"dockerfile", "makefile", "cargo.toml", "package.json", "requirements.txt"}:
                            chunk = zf.read(info.filename).decode('utf-8', errors='replace')[:12000]
                            out.append(f"### File: `{info.filename}`\n```{sext.lstrip('.') or 'text'}\n{chunk}\n```")
                            total_chars += len(chunk)
                            if total_chars > 42000:
                                break
            return "\n\n".join(out)[:42000] if out else None
        except Exception:
            return None
    if ext in SUPPORTED_CODE_EXTENSIONS or base_lower in {"dockerfile", "makefile", "cargo.toml", "package.json", "requirements.txt", "cmakelists.txt"}:
        return f"### Uploaded File: `{filename}`\n```{ext.lstrip('.') or 'text'}\n{content.decode('utf-8', errors='replace')[:40000]}\n```"
    return None


@app.post("/upload")
async def upload_file_or_image(file: UploadFile = File(...), conversation_id: int = Form(...), caption: Optional[str] = Form(None), model: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    user_plan = (user.plan or "free").lower()
    if not can_use_uploads(user_plan):
        return JSONResponse({"error": "File and image uploads require Plus ($4/mo) or Premium ($8/mo)."}, status_code=403)
    t_start = time.monotonic()
    trace_log: List[str] = []
    allowed_urls: List[str] = []
    try:
        conv = get_user_conversation(db, user, conversation_id)
        content = await file.read(MAX_FILE_SIZE + 1)
        if len(content) > MAX_FILE_SIZE:
            return JSONResponse({"error": "File too large (max 20 MB)"}, status_code=400)
        fname = file.filename or "uploaded_file"
        ext = os.path.splitext(fname.lower())[1]
        ctype = (file.content_type or "").lower()
        code_payload = extract_text_from_uploaded_file(fname, content)
        search_vectors: List[str] = []

        if code_payload:
            trace_log.append(f"Ingested Code ({fname})")
            visible_bubble = f"[File] {fname}\n{caption.strip()}" if caption and caption.strip() else f"[File] {fname}"
            stored_db_msg = f"{visible_bubble}\n<!--DAEDALUS_CTX_START-->\n{code_payload}\nRequest: {(caption or 'Analyze, debug, and optimize this code.').strip()}\n<!--DAEDALUS_CTX_END-->"
        elif ctype.startswith("image/") or ext in IMAGE_EXTENSIONS:
            try:
                img = Image.open(io.BytesIO(content))
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                img.thumbnail((2048, 2048))
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=88, optimize=True)
                data_url = f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('utf-8')}"
            except Exception as img_err:
                return JSONResponse({"error": f"Invalid or corrupted image file: {img_err}"}, status_code=400)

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
                0.15, 1800, False, False, True,
            )).strip()
            trace_log.append("Daedalus Vision")

            for m_q in re.findall(r"SEARCH_\d\s*:\s*([^\n]+)", img_desc, flags=re.IGNORECASE):
                clean_q = m_q.strip().strip('"\'*')
                if clean_q:
                    search_vectors.append(clean_q)
            if not search_vectors:
                caps = re.findall(r"\b[A-Z][a-zA-Z0-9\-]+\b", img_desc)
                search_vectors = [" ".join(dict.fromkeys(caps))[:80] or img_desc[:80]]

            visible_bubble = f"[Image] {fname}\n{caption.strip()}" if caption and caption.strip() else f"[Image] {fname}"
            stored_db_msg = f"{visible_bubble}\n<!--DAEDALUS_CTX_START-->\nForensic Visual Fingerprints:\n{img_desc}\nRequest: {(caption or 'Identify and analyze this image accurately.').strip()}\n<!--DAEDALUS_CTX_END-->"
        else:
            decoded_txt = content.decode("utf-8", errors="replace")[:35000]
            trace_log.append(f"Ingested Text ({fname})")
            visible_bubble = f"[File] {fname}\n{caption.strip()}" if caption and caption.strip() else f"[File] {fname}"
            stored_db_msg = f"{visible_bubble}\n<!--DAEDALUS_CTX_START-->\n### Uploaded File: `{fname}`\n```\n{decoded_txt}\n```\nRequest: {(caption or 'Analyze this file.').strip()}\n<!--DAEDALUS_CTX_END-->"

        if db.query(Message).filter(Message.conversation_id == conv.id).count() == 0 and conv.title == "New chat":
            conv.title = ((caption or f"File: {fname}")[:48] + "...") if len(caption or f"File: {fname}") > 48 else (caption or f"File: {fname}")

        db.add(Message(conversation_id=conv.id, role="user", content=stored_db_msg))
        conv.updated_at = datetime.now(timezone.utc); db.commit()
        messages = build_messages_for_conversation(db, user, conv)

        if search_vectors:
            img_sources = await universal_web_and_entity_search(search_vectors, max_total=10)
            if not img_sources:
                img_sources = await execute_python_rag(search_vectors[0], max_sources=6, deep_niche=False, crawl_count=2)
            if img_sources:
                trace_log.append(f"Visual Web Verification ({len(img_sources)} sources)")
                allowed_urls.extend(s["url"] for s in img_sources if s.get("url"))
                fmt = [f"[{i}] [{s['title']}]({s['url']}) ({s.get('site', 'Web')})\nExcerpt: {s.get('snippet', '')[:550]}" for i, s in enumerate(img_sources, 1)]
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

        if code_payload:
            messages.append({"role": "system", "content": STEM_DIRECTIVE})

        active_model = resolve_model_for_user(user_plan, model)
        raw = await asyncio.to_thread(
            call_llm_with_failover, active_model, messages, get_temperature_for_plan(user_plan), get_max_tokens_for_plan(user_plan, is_coding=True), bool(code_payload)
        )

        if code_payload and user_plan in ("plus", "premium"):
            audit_needed, reason = needs_self_audit(raw, is_coding=True)
            if audit_needed:
                raw = await asyncio.to_thread(run_prover_critic_audit_pass, caption or fname, raw, reason, "")
                trace_log.append("2:1 Deep Quality & Compiler Pass")

        raw = strip_unverified_links(raw, allowed_urls)
        final = sanitize_response(raw, allow_identity_intro=False)
        brand_label = public_model_label(active_model)
        trace_log.append(f"{brand_label} · {round(time.monotonic() - t_start, 2)}s")

        db.add(Message(conversation_id=conv.id, role="assistant", content=final))
        conv.updated_at = datetime.now(timezone.utc); db.commit()
        return JSONResponse({"reply": final, "title": conv.title, "filename": fname, "size": len(content), "model": brand_label, "trace": trace_log})
    except Exception as e:
        print(f"Upload error: {e}")
        return JSONResponse({"error": "Daedalus encountered an issue analyzing that file. Please try again."}, status_code=500)


@app.post("/reset")
async def reset(conversation_id: int = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    db.query(Message).filter(Message.conversation_id == conv.id).delete()
    conv.title = "New chat"; conv.chat_memory = None; conv.updated_at = datetime.now(timezone.utc); db.commit()
    return JSONResponse({"status": "ok"})


@app.post("/create-checkout")
async def create_checkout(plan: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    check_and_enforce_plan_expiration(db, user)
    target_plan = plan.strip().lower()
    if target_plan not in ("plus", "premium") or not CASHAPP_TAG:
        return JSONResponse({"error": "Invalid plan or missing CASHAPP_TAG"}, status_code=400)

    current_plan = (user.plan or "free").lower()
    days_left = get_days_left_on_plan(user)
    is_active_plus_upgrade = (current_plan == "plus" and target_plan == "premium" and (days_left is None or days_left > 0))

    amount = 4 if (target_plan == "plus" or is_active_plus_upgrade) else 8
    prefix = "UPG4" if is_active_plus_upgrade else ("PLUS" if target_plan == "plus" else "PREM")

    user.payment_code = f"DAED-{prefix}-{user.id}-{secrets.token_hex(2).upper()}"
    user.pending_plan = target_plan
    db.commit()

    clean_tag = CASHAPP_TAG.lstrip("$")
    return JSONResponse({
        "cashtag": f"${clean_tag}",
        "amount": amount,
        "plan": target_plan,
        "is_prorated_upgrade": is_active_plus_upgrade,
        "code": user.payment_code,
        "cashapp_url": f"https://cash.app/${clean_tag}/{amount}?note={urllib.parse.quote(user.payment_code)}",
    })


@app.post("/verify-cashapp")
async def verify_cashapp(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    db.refresh(user)
    if not user.payment_code or not EMAIL_USER or not EMAIL_APP_PASSWORD:
        return JSONResponse({"verified": False, "error": "Pending upgrade or email credentials not configured."}, status_code=400)

    target_plan = (user.pending_plan or "plus").lower()
    is_prorated_upg = "UPG4-" in (user.payment_code or "")
    min_dollars = 4 if (target_plan == "plus" or is_prorated_upg) else 8

    matched = await asyncio.to_thread(check_imap_for_cashapp_receipt, user.payment_code, target_plan, min_dollars)
    if matched in ("plus", "premium"):
        now_utc = datetime.now(timezone.utc)
        if is_prorated_upg and user.plan_expires_at:
            user.plan = "premium"
        else:
            base_time = now_utc
            if user.plan_expires_at:
                exp = user.plan_expires_at if user.plan_expires_at.tzinfo else user.plan_expires_at.replace(tzinfo=timezone.utc)
                if exp > now_utc:
                    base_time = exp
            user.plan = matched
            user.plan_expires_at = base_time + timedelta(days=SUBSCRIPTION_DAYS)

        user.payment_code = None
        user.pending_plan = None
        db.commit()
        return JSONResponse({
            "verified": True,
            "plan": user.plan,
            "days_left": get_days_left_on_plan(user),
            "message": f"Upgraded to {user.plan.upper()}!",
        })
    return JSONResponse({"verified": False, "message": "Waiting for Cash App payment receipt... Make sure your code is in the 'For' note."})
