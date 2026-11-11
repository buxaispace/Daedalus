"""Typography, monochrome chrome, and chat-list organization."""
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-chat-chrome"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)

import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def style_blocks(page):
    """Only the page stylesheets. Script strings also contain style tags."""
    opens = [m.end() for m in re.finditer(r"(?m)^[ \t]*<style>\s*$", page)]
    closes = [m.start() for m in re.finditer(r"(?m)^[ \t]*</style>", page)]
    parts = []
    for start in opens:
        end = next((c for c in closes if c > start), None)
        if end is not None:
            parts.append(page[start:end])
    return "\n".join(parts)


def channel(value):
    value = int(value)
    value = value / 255.0
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def is_grey_rgb(r, g, b):
    return max(r, g, b) - min(r, g, b) <= 18


def chromatic_colors(css):
    found = []
    for match in re.finditer(r"#[0-9a-fA-F]{3,8}\b", css):
        raw = match.group(0)[1:]
        if len(raw) in (4, 8):
            raw = raw[:-1]
        if len(raw) == 3:
            raw = "".join(ch * 2 for ch in raw)
        if len(raw) != 6:
            continue
        r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
        if not is_grey_rgb(r, g, b):
            found.append(match.group(0))
    for match in re.finditer(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", css):
        r, g, b = (int(match.group(i)) for i in (1, 2, 3))
        if not is_grey_rgb(r, g, b):
            found.append(match.group(0))
    return found


def main_check():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    css = style_blocks(page)
    src = open(os.path.join(root, "main.py"), encoding="utf-8").read()
    listing = open(os.path.join(root, "static", "chat-list.js"), encoding="utf-8").read()

    check("self-hosted sans and mono", "@font-face" in css and "Instrument Sans" in css and "IBM Plex Mono" in css)
    check("tagline uses self-hosted Nova Square", 'font-family: "Nova Square"' in css and "var(--tagline)" in css and "nova-square-400.woff2" in page)
    check("tagline is not the UI sans", css.count('font-family: var(--tagline)') >= 1 and ".site-tagline" in css)
    check("font-display swap", css.count("font-display: swap") >= 5)
    check("sans fallback includes system fonts", '"Segoe UI", system-ui' in css and "Helvetica Neue" in css)
    check("mono is separate from the UI sans", "var(--mono)" in css and "var(--sans)" in css)
    check("no remote font stylesheet", "fonts.googleapis.com" not in page and "fonts.gstatic.com" not in page)
    tagline = "Everyone has the freedom of thought, conscience, and knowledge of information"
    check("tagline is on landing and sign-in", page.count(tagline) >= 2 and 'class="site-tagline"' in page)
    check("space background is shared, not in chat", 'id="space-bg"' in page and 'id="ld-canvas"' in page and 'id="chat-screen"' in page and page.find('id="space-bg"') < page.find('id="chat-screen"') and "space-bg" not in page[page.find('id="chat-screen"'):page.find('id="chat-screen"') + 400])
    check("space animation pauses when hidden", "visibilitychange" in page and "document.hidden" in page and "prefers-reduced-motion" in page)
    check("preload does not block text", 'rel="preload" as="font"' in page and "crossorigin" in page)
    colors = chromatic_colors(css)
    check("stylesheet accents stay black white and grey", not colors, " ".join(colors[:12]))
    check("status rule stays muted grey", "#8a8a93" in css[css.find("#status {"):css.find("#status {") + 90])
    check("chat list groups by date", "DaedalusChatList.groupConversations" in page and "conv-group" in css)
    check("chat groups use today yesterday week older", '"Today"' in listing and '"Yesterday"' in listing and '"Previous 7 days"' in listing and '"Older"' in listing and "Previous 30 days" not in listing)
    check("search wrap is labeled", 'class="conv-search-wrap"' in page)
    check("temporary chats keep a text flag", "conv-flag" in page and "⏱" not in page)
    check("long titles truncate", ".title-text" in css and "text-overflow: ellipsis" in css)
    check("search and actions remain", 'id="conv-search"' in page and "Chat actions" in page and "Move to folder" in page)
    check("reduced motion is covered", "prefers-reduced-motion: reduce" in css)
    check("focus remains visible", ":focus-visible" in css)
    progress = page[page.find("function renderTypingProgress"):page.find("function hideTyping")]
    label_line = next((ln for ln in progress.splitlines() if "label.textContent" in ln), "")
    check("stage progress is not printed as a percent", label_line and "%" not in label_line and "aria-valuetext" in progress, label_line.strip())
    check("history still clears a live status", 'setStatus("Ready")' in page)
    check("conversation payload is unchanged", '"updated_at"' in src and '"temporary"' in src and '"folder"' in src and "def conversation_public" in src)
    check("firefox talk fallback stays", "startFallbackListening" in page and "vosk-browser" in page)

    font_dir = os.path.join(root, "static", "fonts")
    for name in (
        "instrument-sans-400.woff2",
        "instrument-sans-500.woff2",
        "instrument-sans-600.woff2",
        "instrument-sans-700.woff2",
        "ibm-plex-mono-400.woff2",
        "ibm-plex-mono-500.woff2",
        "nova-square-400.woff2",
        "OFL.txt",
        "nova-square-OFL.txt",
    ):
        path = os.path.join(font_dir, name)
        check("font file " + name, os.path.isfile(path) and os.path.getsize(path) > 80)
        if name.endswith(".woff2"):
            check(name + " is woff2", open(path, "rb").read(4) == b"wOF2")
    ofl = open(os.path.join(font_dir, "OFL.txt"), encoding="utf-8").read()
    nova_ofl = open(os.path.join(font_dir, "nova-square-OFL.txt"), encoding="utf-8").read()
    check("font license names Plex", "Plex" in ofl)
    check("font license names Nova Square", "Nova Square" in ofl and "Nova Square" in nova_ofl and "SIL Open Font License" in nova_ofl)

    node = subprocess.run(["node", os.path.join(root, "tests", "chat_list.cjs")], cwd=root, capture_output=True, text=True)
    check("chat list node cases", node.returncode == 0, (node.stdout + node.stderr)[-400:])

    with TestClient(main.app) as client:
        home = client.get("/")
        check("home still renders", home.status_code == 200 and "Daedalus" in home.text and "/static/chat-list.js" in home.text)
        font = client.get("/static/fonts/instrument-sans-400.woff2")
        check("sans font is served", font.status_code == 200 and font.content[:4] == b"wOF2" and "font/woff2" in font.headers.get("content-type", ""), font.headers.get("content-type", ""))
        mono = client.get("/static/fonts/ibm-plex-mono-400.woff2")
        check("mono font is served", mono.status_code == 200 and mono.content[:4] == b"wOF2")
        nova = client.get("/static/fonts/nova-square-400.woff2")
        check("nova square font is served", nova.status_code == 200 and nova.content[:4] == b"wOF2")
        script = client.get("/static/chat-list.js")
        check("chat list script is served", script.status_code == 200 and "groupConversations" in script.text)


if __name__ == "__main__":
    main_check()
    print("all chat chrome checks passed")
