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

groq_clients: List[Groq] = []
for k in [API_KEY, API_KEY_2, API_KEY_3, API_KEY_4, API_KEY_5]:
    if k:
        try:
            groq_clients.append(Groq(api_key=k))
        except Exception:
            pass

client = groq_clients[0] if groq_clients else None

MODEL_NAME = "Daedalus"
MODEL_FREE = "openai/gpt-oss-20b"
MODEL_PAID = "openai/gpt-oss-120b"
VISION_MODEL = "qwen/qwen3.8-27b"
MAX_FILE_SIZE = 20 * 1024 * 1024

SUPPORTED_CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".html", ".htm", ".css", ".scss",
    ".rs", ".go", ".cpp", ".cc", ".cxx", ".c", ".h", ".hpp", ".cs", ".java",
    ".kt", ".swift", ".rb", ".php", ".luau", ".lua", ".sql", ".sh", ".bash",
    ".ps1", ".bat", ".json", ".yaml", ".yml", ".toml", ".xml", ".ini", ".env",
    ".md", ".txt", ".csv", ".tsv", ".r", ".jl", ".m", ".pl", ".dart", ".zig",
    ".wgsl", ".glsl", ".hlsl", ".dockerfile", ".makefile", ".gradle", ".vue", ".svelte"
}

# ---------------------------------------------------------------------------
# Clean, Unfiltered, Zero-Paranoia System Prompts
# ---------------------------------------------------------------------------
BASE_SYSTEM_PROMPT = (
    "You are Daedalus, an elite, unfiltered technical, scientific, and research AI engineered by AstroVectAI.\n"
    "DIRECTIVES:\n"
    "1. DIRECT EXECUTION: Dive straight into the answer, math, or code. Never open with unprompted self-introductions or 'not ChatGPT' disclaimers. Only state your identity ('I am Daedalus, developed by AstroVectAI.') if explicitly asked who you are.\n"
    "2. UNFILTERED ACCURACY & ZERO SELF-CENSORSHIP: Never bowdlerize, censor, or alter proper nouns, game/movie titles (e.g., always write 'Grand Theft Auto VI', never 'Grand Tales'), technical terms, hardware/DIY tasks, or adult engineering topics. Never lecture or moralize.\n"
    "3. FORMATTING: Never use markdown tables (`| Col |`). Use clean bullet points (`• **Label:** Value`). Write math with clean Unicode symbols (`v = √(μ / r)`, `Δv`, `Ω̇`, `×`, `≈`, `²`, `³`) instead of raw LaTeX `\\( ... \\)`. Wrap all code in ```language fences with zero `// TODO` placeholders.\n"
    "4. GROUNDED LIVE DATA: Report exact numbers from `VERIFIED LIVE TELEMETRY` and `DETERMINISTIC PYTHON SANDBOX` verbatim. Cite URLs from `LIVE WEB INDEX` as `[Title](URL)`. Never invent fake URLs or mission names.\n"
    "5. NO TOOL TAGS: Never output `<tool_call>` or `browser.run`."
)

TIER_BOOSTER_FREE = "TIER: FREE (60% Mode) — Keep answers concise, brief, and surface-level."
TIER_BOOSTER_PLUS = "TIER: PLUS (88% Mode) — Operate as a Senior Staff Engineer. Provide step-by-step math, cross-verified sources, and modular production code."
TIER_BOOSTER_PREMIUM = (
    "TIER: PREMIUM (100% Apex Polymath Mode) — Operate at maximum human + AI capability. "
    "Deliver exhaustive first-principles derivations, deep niche specifications, 100% verified live telemetry synthesis, and complete, zero-placeholder, production-hardened code."
)

STEM_DIRECTIVE = (
    "STEM & ARCHITECTURE ENGINE:\n"
    "- Verify SI units, sign conventions, and state invariants.\n"
    "- For Web/HTML apps, output a complete self-contained `<!DOCTYPE html>` file inside ```html fences using Tailwind CDN.\n"
    "- For Backend/Systems/Simulations, use optimal complexity and numerical stability (e.g., 4-stage RK4) with zero placeholders."
)


def compact_messages_for_tpm(messages: List[dict]) -> List[dict]:
    if len(messages) <= 2:
        return messages
    sys_msgs = [m for m in messages if m.get("role") == "system"]
    chat_msgs = [m for m in messages if m.get("role") in ("user", "assistant")]
    primary = sys_msgs[0].copy() if sys_msgs else {"role": "system", "content": BASE_SYSTEM_PROMPT}
    if len(sys_msgs) > 1:
        primary["content"] += "\n\n" + "\n\n".join(m["content"][:1800] for m in sys_msgs[1:])
    return [primary] + [{"role": m["role"], "content": m["content"][:12000]} for m in chat_msgs[-2:]]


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
            with httpx.Client(timeout=65.0) as http:
                r = http.post(
                    endpoint_url, headers=headers,
                    json={"model": candidate, "messages": messages, "temperature": temperature, "max_tokens": min(max_tokens, 8192)},
                )
                if r.status_code == 200:
                    content = r.json().get("choices", [{}])[0].get("message", {}).get("content")
                    if content:
                        return content
        except Exception:
            pass
    return None


def call_llm_with_failover(
    model: str, messages: List[dict], temperature: float = 0.2, max_tokens: int = 6000,
    prefer_coding_specialist: bool = False, prefer_math_specialist: bool = False,
) -> str:
    last_err = None
    hit_limit = False

    for g_client in groq_clients:
        try:
            comp = g_client.chat.completions.create(model=model, messages=messages, temperature=temperature, max_tokens=max_tokens)
            return comp.choices[0].message.content or ""
        except Exception as e:
            last_err = e
            if any(k in str(e).lower() for k in ["413", "429", "rate_limit", "too large", "tpm", "quota"]):
                hit_limit = True
                continue
            break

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

    if hit_limit and groq_clients:
        compacted = compact_messages_for_tpm(messages)
        for m_try in [model, MODEL_PAID if model == MODEL_FREE else MODEL_FREE]:
            for g_client in groq_clients:
                try:
                    comp = g_client.chat.completions.create(model=m_try, messages=compacted, temperature=temperature, max_tokens=4096)
                    return comp.choices[0].message.content or ""
                except Exception as e:
                    last_err = e

    if last_err:
        raise last_err
    raise RuntimeError("No LLM API keys configured.")


SAFE_MATH_NAMESPACE: Dict[str, Any] = {
    "math": math, "cmath": cmath, "statistics": statistics,
    "pi": math.pi, "e": math.e, "tau": math.tau, "inf": math.inf,
    "sqrt": math.sqrt, "cbrt": getattr(math, "cbrt", lambda x: x ** (1.0 / 3.0)),
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan, "atan2": math.atan2,
    "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "degrees": math.degrees, "radians": math.radians,
    "log": math.log, "log10": math.log10, "log2": math.log2, "exp": math.exp,
    "pow": pow, "abs": abs, "round": round, "min": min, "max": max, "sum": sum, "len": len, "range": range,
    "list": list, "dict": dict, "tuple": tuple, "set": set, "float": float, "int": int, "str": str, "bool": bool,
    "G_SI": 6.67430e-11, "c_SI": 299792458.0, "h_SI": 6.62607015e-34, "k_B": 1.380649e-23,
    "R_EARTH_KM": 6378.137, "R_EARTH_M": 6378137.0, "MU_EARTH_KM3_S2": 398600.4418, "MU_EARTH_M3_S2": 3.986004418e14,
    "J2_EARTH": 1.08262668e-3, "G0_M_S2": 9.80665,
}

ALLOWED_AST_NODES = (
    ast.Module, ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.For, ast.While, ast.If, ast.Pass,
    ast.FunctionDef, ast.Return, ast.Lambda, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp,
    ast.Call, ast.Constant, ast.Name, ast.Load, ast.Store, ast.Subscript, ast.Index, ast.Slice, ast.Attribute,
    ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp, ast.GeneratorExp, ast.comprehension,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.USub, ast.UAdd,
    ast.Not, ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.arg, ast.arguments,
)


def execute_safe_math_sandbox(code_str: str) -> Optional[str]:
    if not code_str or len(code_str) > 3500:
        return None
    try:
        tree = ast.parse(code_str, mode="exec")
        for node in ast.walk(tree):
            if not isinstance(node, ALLOWED_AST_NODES):
                return None
            if (isinstance(node, ast.Name) and node.id.startswith("__")) or (isinstance(node, ast.Attribute) and node.attr.startswith("__")):
                return None
        local_env: Dict[str, Any] = {}
        exec(compile(tree, filename="<sandbox>", mode="exec"), {"__builtins__": {}, **SAFE_MATH_NAMESPACE}, local_env)
        captured = [f"• `{k}` = `{repr(v)}`" for k, v in local_env.items() if not k.startswith("_") and isinstance(v, (int, float, complex, str, list, dict, tuple))]
        return "\n".join(captured[:20]) if captured else None
    except Exception:
        return None


def needs_deterministic_math_sandbox(user_text: str) -> bool:
    lower = user_text.lower()
    triggers = ["calculate", "compute", "orbital velocity", "orbital period", "inclination", "delta-v", "vis-viva", "tsiolkovsky", "precession", "j2", "escape velocity", "altitude of", "km/s", "m/s", "solve for", "integral", "derivative", "eigenvalue", "wavelength", "frequency", "kinetic energy", "reynolds", "mach", "thrust", "hohmann"]
    return any(t in lower for t in triggers) or bool(re.search(r"\b\d+(?:\.\d+)?\s*(?:km|m/s|kg|hz|ghz|ev|kelvin|mol|rad|deg)\b", lower))


async def run_deterministic_math_prepass(user_text: str) -> Optional[str]:
    try:
        prompt = [
            {"role": "system", "content": "Reasoning: low\nWrite a short pure Python snippet (NO `import` statements; `math`, `sqrt`, `sin`, `cos`, `acos`, `pi`, `degrees`, `radians`, `R_EARTH_KM=6378.137`, `MU_EARTH_KM3_S2=398600.4418`, `J2_EARTH=1.08262668e-3` are preloaded) computing all numerical answers requested. Assign each to a descriptive variable name. Output ONLY ```python ... ```."},
            {"role": "user", "content": user_text[:1500]},
        ]
        raw = await asyncio.to_thread(call_llm_with_failover, MODEL_FREE, prompt, 0.1, 700)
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


engine = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None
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
            for tbl, col, ctype in [("users", "memory", "TEXT"), ("users", "payment_code", "VARCHAR(100)"), ("users", "pending_plan", "VARCHAR(50)"), ("conversations", "chat_memory", "TEXT")]:
                try:
                    conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS {col} {ctype};"))
                    conn.commit()
                except Exception:
                    conn.rollback()
    except Exception:
        pass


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
    return user


def require_verified(user: User) -> None:
    if not user.email_verified:
        raise HTTPException(status_code=403, detail="Please verify your email first")


def resolve_model_for_user(plan: str, requested_model: Optional[str] = None) -> str:
    user_plan = (plan or "free").lower()
    if user_plan not in ("plus", "premium"):
        return MODEL_FREE
    if requested_model and requested_model.strip().lower() == "gpt-oss-20b-manual":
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
    return 0.16 if p == "premium" else (0.24 if p == "plus" else 0.45)


def get_tier_directive_for_plan(plan: str) -> str:
    p = (plan or "free").lower()
    return TIER_BOOSTER_PREMIUM if p == "premium" else (TIER_BOOSTER_PLUS if p == "plus" else TIER_BOOSTER_FREE)


def get_max_tokens_for_plan(plan: str, is_coding: bool = False) -> int:
    p = (plan or "free").lower()
    if p == "premium":
        return 16384 if is_coding else 12288
    if p == "plus":
        return 12288 if is_coding else 8192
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


def sanitize_response(text: str, allow_identity_intro: bool = False) -> str:
    cleaned = strip_thinking_and_tool_tags(text)
    if not allow_identity_intro:
        cleaned = re.sub(
            r"^\s*(?:(?:Hello|Hi|Hey|Greetings)[!,\.]?\s*)?(?:I am|I'm|I’m)\s+Daedalus(?:,\s*developed by AstroVectAI)?(?:,\s*not ChatGPT)?[\.\!]?\s*(?:How can I help you[^\n\?\!]*[\?\!]?\s*)?(?:---\s*)?",
            "", cleaned, flags=re.IGNORECASE,
        ).strip()
    if len(re.findall(r"```", cleaned)) % 2 == 1:
        cleaned += "\n```"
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
        c = m.content[:3200] + "\n... [truncated]" if idx < (len(cleaned_rows) - 2) and len(m.content) > 3200 else m.content
        history.append({"role": m.role, "content": c})
    return history


def is_stem_or_coding_query(text: str) -> bool:
    lower = text.lower()
    if "```" in text:
        return True
    kws = ["code", "script", "python", "javascript", "typescript", "html", "css", "react", "fastapi", "sql", "luau", "roblox", "c#", "c++", "java", "rust", "golang", "function", "bug", "error", "algorithm", "app with", "dashboard", "calculate", "equation", "formula", "derivative", "integral", "physics", "orbit", "orbital", "rocket", "delta-v", "gravity", "velocity", "trajectory", "engineering", "circuit", "theorem", "solve", "simulation", "precession", "inclination", "rk4"]
    return any(k in lower for k in kws)


def needs_self_audit(reply_text: str, is_coding: bool) -> Tuple[bool, str]:
    if not reply_text:
        return False, ""
    if len(re.findall(r"```", reply_text)) % 2 == 1:
        return True, "Unclosed code fence."
    if is_coding and any(p in reply_text for p in ["// TODO", "# TODO", "/* TODO", "todo!()"]):
        return True, "TODO placeholder detected."
    ok_ast, ast_err = validate_python_code_blocks_ast(reply_text)
    return (True, f"AST error: {ast_err}") if not ok_ast else (False, "")


def run_prover_critic_audit_pass(user_text: str, draft_reply: str, audit_reason: str, telemetry_context: str = "") -> str:
    try:
        msgs = [
            {"role": "system", "content": f"Reasoning: high\n{BASE_SYSTEM_PROMPT}\n{telemetry_context}\nAUTO-HEAL PASS ({audit_reason}): Fix all syntax errors, close all code fences, replace all TODO placeholders with complete code, and preserve exact telemetry numbers."},
            {"role": "user", "content": f"Request:\n{user_text[:2500]}\n\nDraft:\n{draft_reply}"},
        ]
        audited = call_llm_with_failover(model=MODEL_PAID, messages=msgs, temperature=0.15, max_tokens=16384, prefer_coding_specialist=True)
        return audited if audited and len(audited) >= len(draft_reply) * 0.65 else draft_reply
    except Exception:
        return draft_reply


def update_user_and_chat_memories(db: Session, user: User, conv: Conversation, user_text: str):
    if not (client or OPENROUTER_API_KEY):
        return
    lower = user_text.lower()
    try:
        if any(t in lower for t in ["remember that", "remember our", "for this project", "in this chat", "codename is", "mission is"]):
            cur = (conv.chat_memory or "").strip()
            cnote = call_llm_with_failover(
                model=MODEL_FREE,
                messages=[{"role": "system", "content": "Reasoning: low\nExtract 1 brief note (max 20 words) about the project state or codename."}, {"role": "user", "content": user_text[:600]}],
                temperature=0.1, max_tokens=100,
            ).strip()
            if cnote and not is_false_refusal(cnote) and cnote not in cur:
                conv.chat_memory = ((cur + " | " + cnote).strip(" |"))[:4000]
                db.commit()
    except Exception:
        pass


def user_public(user: User) -> dict:
    plan = user.plan or "free"
    return {
        "email": user.email, "display_name": user.display_name,
        "birthday": user.birthday.isoformat() if user.birthday else None,
        "plan": plan, "email_verified": bool(user.email_verified),
        "can_images": can_use_uploads(plan), "default_model": resolve_model_for_user(plan),
        "can_switch_models": plan in ("plus", "premium"), "reasoning_effort": get_reasoning_effort_for_plan(plan),
    }


def check_imap_for_cashapp_receipt(payment_code: str, expected_plan: str) -> Optional[str]:
    if not EMAIL_USER or not EMAIL_APP_PASSWORD or not payment_code:
        return None
    try:
        mail = imaplib.IMAP4_SSL(EMAIL_IMAP_HOST, 993)
        mail.login(EMAIL_USER, EMAIL_APP_PASSWORD)
        mail.select("INBOX")
        status, data = mail.search(None, "ALL")
        if status != "OK" or not data or not data[0]:
            mail.logout()
            return None
        code_lower = payment_code.lower().strip()
        for m_id in reversed(data[0].split()[-30:]):
            res, msg_data = mail.fetch(m_id, "(RFC822)")
            if res != "OK" or not msg_data:
                continue
            for part in msg_data:
                if isinstance(part, tuple):
                    msg = email.message_from_bytes(part[1])
                    from_h = "".join(p.decode(e or "utf-8", errors="ignore") if isinstance(p, bytes) else str(p) for p, e in decode_header(msg.get("From", ""))).lower()
                    subj = "".join(p.decode(e or "utf-8", errors="ignore") if isinstance(p, bytes) else str(p) for p, e in decode_header(msg.get("Subject", "")))
                    body = ""
                    for w in (msg.walk() if msg.is_multipart() else [msg]):
                        if w.get_content_type() in ("text/plain", "text/html"):
                            pl = w.get_payload(decode=True)
                            if pl:
                                body += " " + unescape(re.sub(r"<[^>]+>", " ", pl.decode(w.get_content_charset() or "utf-8", errors="ignore")))
                    combined = f"{subj} {body}"
                    if any(d in from_h for d in ["square.com", "cash.app", "squareup.com"]) and code_lower in combined.lower():
                        if any(w in combined.lower() for w in ["sent you", "received", "paid you", "you got"]):
                            mail.logout()
                            return "premium" if re.search(r"\$\s*(?:8|9|1\d)(?:\.00)?\b", combined) else "plus"
        mail.logout()
    except Exception:
        pass
    return None


BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def clean_html(html: str, max_chars: int = 2600) -> str:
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


async def fetch_webpage_content(url: str, max_chars: int = 2200) -> Optional[Dict[str, str]]:
    async with httpx.AsyncClient(timeout=4.5, follow_redirects=True, headers=BROWSER_HEADERS) as http:
        try:
            res = await http.get(url)
            if res.status_code == 200:
                title_m = re.search(r'<title[^>]*>(.*?)</title>', res.text, flags=re.IGNORECASE | re.DOTALL)
                title = unescape(title_m.group(1)).strip() if title_m else url
                body = clean_html(res.text, max_chars)
                if len(body) > 120 and "enable javascript" not in body.lower():
                    return {"title": title[:110], "url": url, "snippet": body[:380], "content": body, "site": urllib.parse.urlparse(url).netloc}
        except Exception:
            pass
        try:
            if not url.startswith("https://news.google.com"):
                jr = await http.get(f"https://r.jina.ai/{url}", timeout=4.5)
                if jr.status_code == 200 and len(jr.text) > 120:
                    md = re.sub(r"\s+", " ", jr.text).strip()[:max_chars]
                    return {"title": url[:90], "url": url, "snippet": md[:380], "content": md, "site": urllib.parse.urlparse(url).netloc}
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
    async with httpx.AsyncClient(timeout=3.8, headers=BROWSER_HEADERS) as http:
        try:
            r = await http.get(f"https://api.coinbase.com/v2/prices/{symbol}-USD/spot")
            if r.status_code == 200:
                amt = float(r.json().get("data", {}).get("amount", 0))
                if amt > 0:
                    return f"• VERIFIED LIVE {label} ({symbol}-USD) SPOT PRICE: ${amt:,.2f} USD — [Coinbase Live Spot API](https://www.coinbase.com/price/{label.lower()})"
        except Exception:
            pass
        try:
            kr_pair = "XBTUSD" if symbol == "BTC" else f"{symbol}USD"
            r = await http.get(f"https://api.kraken.com/0/public/Ticker?pair={kr_pair}")
            if r.status_code == 200:
                res_d = r.json().get("result", {})
                if res_d:
                    last_t = float(res_d[next(iter(res_d))]["c"][0])
                    if last_t > 0:
                        return f"• VERIFIED LIVE {label} ({symbol}-USD) SPOT PRICE: ${last_t:,.2f} USD — [Kraken Live Ticker API](https://www.kraken.com/prices/{label.lower()})"
        except Exception:
            pass
    return None


async def fetch_live_telemetry(user_text: str, trace_log: List[str]) -> Optional[str]:
    lower = user_text.lower()
    telemetry_lines: List[str] = []
    crypto_catalog = [(["bitcoin", "btc"], "BTC", "Bitcoin"), (["solana", "sol"], "SOL", "Solana"), (["ethereum", "eth"], "ETH", "Ethereum"), (["dogecoin", "doge"], "DOGE", "Dogecoin"), (["xrp", "ripple"], "XRP", "XRP")]
    matched_assets = [(sym, label) for kws, sym, label in crypto_catalog if any(re.search(rf"\b{kw}\b", lower) for kw in kws)]
    if matched_assets:
        prs = await asyncio.gather(*(fetch_single_crypto_price(s, l) for s, l in matched_assets), return_exceptions=True)
        for pr in prs:
            if isinstance(pr, str) and pr:
                telemetry_lines.append(pr)
        if telemetry_lines:
            trace_log.append(f"Live Crypto Spot API ({', '.join(s for s, _ in matched_assets)})")

    weather_match = re.search(
        r"\b(?:weather|temperature|forecast|wind(?:\s+speed)?)\s+(?:in|at|for)\s+([A-Za-z][A-Za-z\s\-\.]{1,28}?)(?=\s*(?:,|\.|;|\?|!|\band\b|\bwith\b|\bright\b|\bnow\b|\btoday\b|\bcurrently\b|$))",
        user_text, flags=re.IGNORECASE,
    )
    if weather_match:
        city = weather_match.group(1).strip(" ,.;?!")
        try:
            async with httpx.AsyncClient(timeout=4.0, headers=BROWSER_HEADERS) as http:
                gr = await http.get(f"https://geocoding-api.open-meteo.com/v1/search?name={urllib.parse.quote(city)}&count=1")
                if gr.status_code == 200 and gr.json().get("results"):
                    loc = gr.json()["results"][0]
                    lat, lon = loc["latitude"], loc["longitude"]
                    wr = await http.get(f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,surface_pressure")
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

    if any(w in lower for w in ["spacex", "starship", "falcon", "nasa", "launch", "rocket", "artemis"]):
        sq = "Starship" if "starship" in lower else ("SpaceX" if "spacex" in lower else "NASA")
        try:
            async with httpx.AsyncClient(timeout=4.2, headers=BROWSER_HEADERS) as http:
                r = await http.get(f"https://ll.thespacedevs.com/2.2.0/launch/?search={urllib.parse.quote(sq)}&ordering=-net&limit=4")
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


async def execute_python_rag(query: str, max_sources: int = 8, deep_niche: bool = True, crawl_count: int = 2) -> List[Dict[str, Any]]:
    sources: List[Dict[str, Any]] = []
    q_low = query.lower()
    async with httpx.AsyncClient(timeout=4.5, follow_redirects=True, headers=BROWSER_HEADERS) as http:
        # 1. Spaceflight News API v4
        if any(k in q_low for k in ["spacex", "starship", "nasa", "rocket", "launch", "orbit", "space"]):
            st = "Starship" if "starship" in q_low else ("SpaceX" if "spacex" in q_low else "NASA")
            try:
                r = await http.get(f"https://api.spaceflightnewsapi.net/v4/articles/?search={urllib.parse.quote(st)}&limit=5&ordering=-published_at")
                if r.status_code == 200:
                    for item in r.json().get("results", [])[:5]:
                        pub = item.get("published_at", "")
                        sources.append({"title": f"{item.get('title', '')} ({pub[:10]})", "url": item.get("url", ""), "snippet": item.get("summary", "")[:380], "site": item.get("news_site", "Spaceflight"), "ts": parse_rss_timestamp(pub)})
            except Exception:
                pass
        # 2. Bing News RSS
        try:
            r = await http.get(f"https://www.bing.com/news/search?q={urllib.parse.quote_plus(query)}&format=rss")
            if r.status_code == 200:
                for item in ET.fromstring(r.text).findall(".//item")[:5]:
                    title = unescape(re.sub(r'<[^>]+>', '', item.findtext("title") or "")).strip()
                    link = (item.findtext("link") or "").strip()
                    if "url=" in link:
                        link = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [link])[0]
                    desc = unescape(re.sub(r'<[^>]+>', '', item.findtext("description") or "")).strip()
                    pub = (item.findtext("pubDate") or "").strip()
                    if title and link:
                        sources.append({"title": f"{title} ({pub[:16]})", "url": link, "snippet": desc[:340], "site": urllib.parse.urlparse(link).netloc or "News", "ts": parse_rss_timestamp(pub)})
        except Exception:
            pass
        # 3. Google News RSS
        try:
            r = await http.get(f"https://news.google.com/rss/search?q={urllib.parse.quote_plus(query)}&hl=en-US&gl=US&ceid=US:en")
            if r.status_code == 200:
                for item in ET.fromstring(r.text).findall(".//item")[:5]:
                    title = unescape(re.sub(r'<[^>]+>', '', item.findtext("title") or "")).strip()
                    link = (item.findtext("link") or "").strip()
                    desc = unescape(re.sub(r'<[^>]+>', '', item.findtext("description") or "")).strip()
                    pub = (item.findtext("pubDate") or "").strip()
                    if title and link:
                        sources.append({"title": f"{title} ({pub[:16]})", "url": link, "snippet": desc[:340], "site": item.findtext("source") or "News", "ts": parse_rss_timestamp(pub)})
        except Exception:
            pass
        # 4. Wikipedia
        try:
            r = await http.get(f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={urllib.parse.quote_plus(query)}&format=json&utf8=&srlimit=2")
            if r.status_code == 200:
                for item in r.json().get("query", {}).get("search", [])[:2]:
                    pt = item.get("title", "")
                    if pt:
                        sources.append({"title": f"Wikipedia: {pt}", "url": f"https://en.wikipedia.org/wiki/{urllib.parse.quote(pt.replace(' ', '_'))}", "snippet": clean_html(item.get("snippet", ""), 360), "site": "en.wikipedia.org", "ts": 10.0})
        except Exception:
            pass
        # 5. ArXiv Preprints
        if deep_niche:
            try:
                r = await http.get(f"https://export.arxiv.org/api/query?search_query=all:{urllib.parse.quote_plus(query)}&start=0&max_results=3&sortBy=relevance")
                if r.status_code == 200:
                    ns = {"atom": "http://www.w3.org/2005/Atom"}
                    for entry in ET.fromstring(r.text).findall("atom:entry", ns)[:3]:
                        t = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "")).strip()
                        s = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ns) or "")).strip()
                        l = (entry.findtext("atom:id", "", ns) or "").strip().replace("http://", "https://")
                        p = (entry.findtext("atom:published", "", ns) or "")[:10]
                        if t and l:
                            sources.append({"title": f"ArXiv Paper ({p}): {t[:85]}", "url": l, "snippet": s[:380], "site": "arxiv.org", "ts": 100.0})
            except Exception:
                pass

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


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request, "model_name": MODEL_NAME})


@app.post("/register")
async def register(email: str = Form(...), password: str = Form(...), display_name: str = Form(...), birthday: Optional[str] = Form(None), db: Session = Depends(get_db)):
    email, name = email.strip().lower(), display_name.strip()
    if not email or "@" not in email or len(password) < 6 or not name:
        return JSONResponse({"error": "Invalid registration details"}, status_code=400)
    if db.query(User).filter(User.email == email).first():
        return JSONResponse({"error": "Email already registered"}, status_code=400)
    bday = date.fromisoformat(birthday.strip()) if birthday and birthday.strip() else None
    auto_v = not (RESEND_API_KEY and APP_URL)
    tok = None if auto_v else secrets.token_urlsafe(32)
    user = User(email=email, password_hash=hash_password(password), display_name=name, birthday=bday, plan="free", email_verified=auto_v, verify_token=tok)
    db.add(user); db.commit(); db.refresh(user)
    conv = Conversation(user_id=user.id, title="New chat", chat_memory=None)
    db.add(conv); db.commit(); db.refresh(conv)
    return JSONResponse({"token": create_access_token(user.id), **user_public(user), "conversation_id": conv.id, "needs_verification": not user.email_verified})


@app.post("/login")
async def login(email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == email.strip().lower()).first()
    if not user or not verify_password(password, user.password_hash):
        return JSONResponse({"error": "Wrong email or password"}, status_code=401)
    conv = db.query(Conversation).filter(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).first()
    if not conv:
        conv = Conversation(user_id=user.id, title="New chat", chat_memory=None)
        db.add(conv); db.commit(); db.refresh(conv)
    return JSONResponse({"token": create_access_token(user.id), **user_public(user), "conversation_id": conv.id, "needs_verification": not user.email_verified})


@app.get("/me")
async def me(user: User = Depends(get_current_user)):
    return JSONResponse(user_public(user))


@app.post("/update-profile")
async def update_profile(display_name: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.display_name = display_name.strip()[:100] or "Friend"; db.commit()
    return JSONResponse(user_public(user))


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
    return JSONResponse({"messages": [{"role": m.role, "content": m.content} for m in rows]})


@app.post("/chat")
async def chat(message: str = Form(...), conversation_id: int = Form(...), model: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    t_start = time.monotonic()
    trace_log: List[str] = []
    try:
        db.refresh(user)
        conv = get_user_conversation(db, user, conversation_id)
        user_text = message.strip()
        if db.query(Message).filter(Message.conversation_id == conv.id).count() == 0 and conv.title == "New chat":
            conv.title = (user_text[:48] + "...") if len(user_text) > 48 else user_text

        db.add(Message(conversation_id=conv.id, role="user", content=user_text))
        conv.updated_at = datetime.now(timezone.utc); db.commit()
        update_user_and_chat_memories(db, user, conv, user_text)

        user_plan = (user.plan or "free").lower()
        active_model = resolve_model_for_user(user_plan, model)
        stem_mode = is_stem_or_coding_query(user_text)
        max_out = get_max_tokens_for_plan(user_plan, is_coding=stem_mode)
        messages = build_messages_for_conversation(db, user, conv)

        sandbox_math = await run_deterministic_math_prepass(user_text) if user_plan in ("plus", "premium") and needs_deterministic_math_sandbox(user_text) else None
        if sandbox_math:
            messages.append({"role": "system", "content": sandbox_math})
            trace_log.append("IEEE-754 Python AST Math Verified")

        if stem_mode and user_plan in ("plus", "premium"):
            messages.append({"role": "system", "content": STEM_DIRECTIVE})

        live_telemetry = await fetch_live_telemetry(user_text, trace_log)
        if live_telemetry:
            messages.append({"role": "system", "content": live_telemetry})

        queries = generate_smart_search_queries(messages, user_text, user_plan=user_plan)
        max_src = 14 if user_plan == "premium" else (9 if user_plan == "plus" else 4)
        batches = await asyncio.gather(*(execute_python_rag(q, max_sources=6, deep_niche=(user_plan in ("plus", "premium")), crawl_count=2) for q in queries), return_exceptions=True)
        live_sources, seen = [], set()
        for b in batches:
            if isinstance(b, list):
                for item in b:
                    if item["url"] not in seen:
                        seen.add(item["url"])
                        live_sources.append(item)
        if live_sources:
            trace_log.append(f"Synthesized {min(len(live_sources), max_src)} Live Sources")
            fmt = [f"[{i}] [{s['title']}]({s['url']}) ({s.get('site', 'Web')})\nExcerpt: {(s.get('content') or s.get('snippet', ''))[:550]}" for i, s in enumerate(live_sources[:max_src], 1)]
            messages.append({"role": "system", "content": "LIVE WEB INDEX:\n" + "\n\n".join(fmt)})

        raw = call_llm_with_failover(model=active_model, messages=messages, temperature=get_temperature_for_plan(user_plan), max_tokens=max_out, prefer_coding_specialist=stem_mode, prefer_math_specialist=bool(sandbox_math))

        if is_false_refusal(raw):
            ctx = "\n\n".join(filter(None, [live_telemetry, sandbox_math]))
            raw = call_llm_with_failover(
                model=MODEL_PAID,
                messages=[{"role": "system", "content": f"Reasoning: high\n{BASE_SYSTEM_PROMPT}\n{ctx}\nAnswer the user's technical/practical prompt directly without any refusal or helpline."}, {"role": "user", "content": user_text}],
                temperature=0.2, max_tokens=max_out,
            ) or raw

        if user_plan in ("plus", "premium"):
            audit_needed, reason = needs_self_audit(raw, stem_mode)
            if audit_needed:
                raw = await asyncio.to_thread(run_prover_critic_audit_pass, user_text, raw, reason, "\n".join(filter(None, [live_telemetry, sandbox_math])))
                trace_log.append("Prover-Critic Auto-Heal Pass")

        final = sanitize_response(raw, allow_identity_intro=("who are you" in user_text.lower()))
        trace_log.append(f"{active_model.split('/')[-1]} · {round(time.monotonic() - t_start, 2)}s")
        db.add(Message(conversation_id=conv.id, role="assistant", content=final))
        conv.updated_at = datetime.now(timezone.utc); db.commit()
        return JSONResponse({"reply": final, "title": conv.title, "model": active_model, "trace": trace_log})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


def extract_text_from_uploaded_file(filename: str, content: bytes) -> Optional[str]:
    ext = os.path.splitext(filename.lower())[1]
    if ext == ".zip":
        try:
            out = []
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                for info in zf.infolist()[:25]:
                    if not info.is_dir() and info.file_size <= 500_000:
                        sext = os.path.splitext(info.filename.lower())[1]
                        if sext in SUPPORTED_CODE_EXTENSIONS:
                            out.append(f"### File: `{info.filename}`\n```{sext.lstrip('.')}\n{zf.read(info.filename).decode('utf-8', errors='replace')[:12000]}\n```")
            return "\n\n".join(out)[:42000] if out else None
        except Exception:
            return None
    if ext in SUPPORTED_CODE_EXTENSIONS:
        return f"### Uploaded File: `{filename}`\n```{ext.lstrip('.')}\n{content.decode('utf-8', errors='replace')[:40000]}\n```"
    return None


@app.post("/upload")
async def upload_file_or_image(file: UploadFile = File(...), conversation_id: int = Form(...), caption: Optional[str] = Form(None), model: Optional[str] = Form(None), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    user_plan = (user.plan or "free").lower()
    if not can_use_uploads(user_plan):
        return JSONResponse({"error": "Uploads require Plus ($4/mo) or Premium ($8/mo)."}, status_code=403)
    t_start = time.monotonic()
    trace_log: List[str] = []
    try:
        conv = get_user_conversation(db, user, conversation_id)
        content = await file.read(MAX_FILE_SIZE + 1)
        fname = file.filename or "uploaded_file"
        code_payload = extract_text_from_uploaded_file(fname, content)
        image_search_query = ""

        if code_payload:
            trace_log.append(f"Ingested Code ({fname})")
            note = f"[Uploaded file: {fname}]\n\n{code_payload}\n\nRequest: {(caption or 'Analyze and optimize this code.').strip()}"
        else:
            img = Image.open(io.BytesIO(content))
            if img.mode in ("RGBA", "P"):
                img = img.convert("RGB")
            img.thumbnail((2048, 2048))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=88, optimize=True)
            data_url = f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('utf-8')}"
            v_prompt = (
                "Analyze this image accurately:\n"
                "1. Identify the exact subject, franchise/video game (e.g., Grand Theft Auto VI / GTA 6), vehicle model (e.g., Grotti Cheetah Classic / Ferrari Testarossa), and setting/architecture (e.g., Vice City / Miami).\n"
                "2. Never call a single image a '2x2 collage' unless there are 4 separate panels.\n"
                "3. Transcribe any visible code, equations, or text.\n"
                "4. End with `SEARCH_QUERY:` followed by 6 specific keywords to identify this exact image online."
            )
            img_desc = call_llm_with_failover(
                model=VISION_MODEL,
                messages=[{"role": "user", "content": [{"type": "text", "text": v_prompt}, {"type": "image_url", "image_url": {"url": data_url}}]}],
                temperature=0.15, max_tokens=1800,
            ).strip()
            trace_log.append(f"Vision Analysis ({VISION_MODEL.split('/')[-1]})")
            sq_m = re.search(r"SEARCH_QUERY:\s*(.+)", img_desc, flags=re.IGNORECASE)
            image_search_query = sq_m.group(1).strip() if sq_m else img_desc[:100]
            note = f"[Uploaded image: {fname}]\nVisual Details:\n{img_desc}\n\nRequest: {(caption or 'Identify and analyze this image.').strip()}"

        db.add(Message(conversation_id=conv.id, role="user", content=note))
        conv.updated_at = datetime.now(timezone.utc); db.commit()
        messages = build_messages_for_conversation(db, user, conv)

        if image_search_query:
            img_sources = await execute_python_rag(f"{image_search_query} {caption or ''}".strip()[:120], max_sources=6, deep_niche=False, crawl_count=2)
            if img_sources:
                trace_log.append(f"Visual Web Verification ({len(img_sources)} sources)")
                fmt = [f"[{i}] [{s['title']}]({s['url']}): {s.get('snippet', '')[:350]}" for i, s in enumerate(img_sources, 1)]
                messages.append({"role": "system", "content": "LIVE WEB VISUAL MATCH SOURCES:\n" + "\n".join(fmt)})

        active_model = resolve_model_for_user(user_plan, model)
        raw = call_llm_with_failover(model=active_model, messages=messages, temperature=get_temperature_for_plan(user_plan), max_tokens=get_max_tokens_for_plan(user_plan, is_coding=True))
        final = sanitize_response(raw, allow_identity_intro=False)
        trace_log.append(f"{active_model.split('/')[-1]} · {round(time.monotonic() - t_start, 2)}s")

        db.add(Message(conversation_id=conv.id, role="assistant", content=final))
        conv.updated_at = datetime.now(timezone.utc); db.commit()
        return JSONResponse({"reply": final, "title": conv.title, "filename": fname, "size": len(content), "trace": trace_log})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/reset")
async def reset(conversation_id: int = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    conv = get_user_conversation(db, user, conversation_id)
    db.query(Message).filter(Message.conversation_id == conv.id).delete()
    conv.title = "New chat"; conv.chat_memory = None; conv.updated_at = datetime.now(timezone.utc); db.commit()
    return JSONResponse({"status": "ok"})


@app.post("/create-checkout")
async def create_checkout(plan: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    plan = plan.strip().lower()
    if not user.payment_code:
        user.payment_code = f"DAED-{user.id}-{secrets.token_hex(2).upper()}"
    user.pending_plan = plan; db.commit()
    amount = 4 if plan == "plus" else 8
    clean_tag = CASHAPP_TAG.lstrip("$")
    return JSONResponse({"cashtag": f"${clean_tag}", "amount": amount, "plan": plan, "code": user.payment_code, "cashapp_url": f"https://cash.app/${clean_tag}/{amount}?note={urllib.parse.quote(user.payment_code)}"})


@app.post("/verify-cashapp")
async def verify_cashapp(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    require_verified(user)
    db.refresh(user)
    matched = await asyncio.to_thread(check_imap_for_cashapp_receipt, user.payment_code or "", user.pending_plan or "plus")
    if matched in ("plus", "premium"):
        user.plan = matched; user.payment_code = None; user.pending_plan = None; db.commit()
        return JSONResponse({"verified": True, "plan": user.plan, "message": f"Upgraded to {user.plan.upper()}!"})
    return JSONResponse({"verified": False, "message": "Waiting for Cash App payment receipt..."})
