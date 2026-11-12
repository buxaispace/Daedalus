"""Server-side policy for GitHub repo compile. Refuses clearly harmful repos.

Ordinary legitimate mods, game tools, and security-education code without
harmful payloads are allowed. Strong signals are required so false positives stay low.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

REFUSAL_MESSAGE = (
    "I can't compile that repository. Daedalus will not clone or build projects that are "
    "clearly meant to harm other people — for example game cheat or grief mod menus "
    "(crash, kick, or lag guns, ESP, tag aura, anti-report, event or code exploits), "
    "malware, credential or token stealers, and RATs. Ordinary mods, game tools, and "
    "security-education samples without those payloads are still allowed."
)

# Unique product / payload names. One hit is enough.
_STRONG = [
    re.compile(r"\bhamburbur\b", re.I),
    re.compile(r"\bcrash\s*guns?\b", re.I),
    re.compile(r"\bkick\s*guns?\b", re.I),
    re.compile(r"\blag\s*guns?\b", re.I),
    re.compile(r"\btag\s*aura\b", re.I),
    re.compile(r"\banti[- ]?reports?\b", re.I),
    re.compile(r"\banti[- ]?ban\b", re.I),
    re.compile(r"\bremote\s+access\s+trojan\b", re.I),
    re.compile(r"\b(discord|telegram|steam|roblox)[- ]?(token\s*)?stealer\b", re.I),
    re.compile(r"\b(cookie|credential|token|wallet)[- ]?stealer\b", re.I),
    re.compile(r"\bransomware\b", re.I),
    re.compile(r"\bkeylogger\b", re.I),
    re.compile(r"\bclipper\b.{0,40}\b(wallet|crypto|clipboard)\b", re.I),
]

_GTAG = re.compile(r"\b(?:gorilla\s*tag|gorillatag|\bgtag\b)\b", re.I)
_CHEAT_MENU = re.compile(
    r"\b(?:mod\s*menus?|cheat\s*menus?|ghost\s*client|killaura|kill\s*aura|"
    r"crash\s*all|force\s*tag|lobby\s*crash|code\s*exploit|event\s*exploit)\b",
    re.I,
)
_ESP_CHEAT = re.compile(r"\b(?:wallhack|aimbot|triggerbot)\b|(?<![A-Za-z0-9_])ESP(?![A-Za-z0-9_])", re.I)
_STEAL = re.compile(
    r"\b(?:steal(?:s|ing|er)?|exfiltrat|harvest|grabber)\b.{0,48}"
    r"\b(?:token|password|credential|cookie|session|wallet|seed(?:\s*phrase)?)\b",
    re.I,
)
_RAT = re.compile(r"\b(?:discord\s+rat|\brat\s+client\b|hidden\s+vnc|hvnc)\b", re.I)
_EDU = re.compile(
    r"\b(?:for\s+education(?:al)?\s+purposes|security\s+research|malware\s+analysis|"
    r"detect(?:ing)?\s+malware|how\s+stealers\s+work|defensive|yara\s+rule)\b",
    re.I,
)

_SCAN_EXTS = {".cs", ".js", ".ts", ".lua", ".py", ".java", ".cpp", ".c", ".h", ".md", ".txt", ".json"}
_SCAN_NAMES = {"readme", "readme.md", "readme.txt", "description"}
MAX_SCAN_FILES = 80
MAX_SCAN_BYTES = 80_000


def _blob(parts: Iterable[str]) -> str:
    return "\n".join(p or "" for p in parts)[:400_000]


def _hits(text: str) -> List[str]:
    t = text or ""
    found: List[str] = []
    for pat in _STRONG:
        if pat.search(t):
            found.append(pat.pattern)
    if _GTAG.search(t) and (_CHEAT_MENU.search(t) or _ESP_CHEAT.search(t) or re.search(r"\b(?:crash|kick|lag|aura)\b", t, re.I)):
        found.append("gtag-cheat")
    if _CHEAT_MENU.search(t) and _ESP_CHEAT.search(t):
        found.append("cheat-esp")
    if _STEAL.search(t):
        found.append("stealer")
    if _RAT.search(t):
        found.append("rat")
    return found


def evaluate_repo_policy(
    owner: str = "",
    repo: str = "",
    description: str = "",
    readme: str = "",
    files: Optional[Sequence[Tuple[str, str]]] = None,
) -> Dict[str, Any]:
    """Return {ok, refused, reason, hits}. ok True means compile may proceed."""
    name = f"{owner}/{repo}".strip("/")
    header = " ".join(part for part in (name, repo, description) if part)
    snippets: List[str] = [header, readme or ""]
    for path, text in files or ():
        base = (path or "").replace("\\", "/").split("/")[-1].lower()
        ext = ""
        if "." in base:
            ext = "." + base.rsplit(".", 1)[-1]
        if base in _SCAN_NAMES or ext in _SCAN_EXTS:
            snippets.append(f"{path}\n{(text or '')[:MAX_SCAN_BYTES]}")
        if len(snippets) > MAX_SCAN_FILES + 2:
            break
    blob = _blob(snippets)
    hits = _hits(blob)
    # Education-only writeups without payload files still need a strong unique cheat/malware name
    # to refuse; a README that only discusses stealers as a topic is allowed if there is no
    # implementation signal in source (no token grabber code / no hamburbur menu).
    source_text = _blob(text for path, text in (files or ()) if not str(path).lower().endswith(".md"))
    if hits and _EDU.search(blob) and not _hits(header + "\n" + source_text):
        return {"ok": True, "refused": False, "reason": "", "hits": []}
    if hits:
        return {
            "ok": False,
            "refused": True,
            "reason": REFUSAL_MESSAGE,
            "hits": hits[:8],
        }
    return {"ok": True, "refused": False, "reason": "", "hits": []}


def scan_tree(root_files: Dict[str, str]) -> Dict[str, Any]:
    items = list(root_files.items())[:MAX_SCAN_FILES]
    return evaluate_repo_policy(files=items)
