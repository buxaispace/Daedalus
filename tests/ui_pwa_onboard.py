"""Landing copy, PWA shell, 3-step onboarding, and streamed chat status."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-ui-pwa"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["SIGNUP_GLOBAL_PER_10MIN"] = "100"
os.environ["SIGNUP_GLOBAL_PER_HOUR"] = "100"
os.environ["SIGNUP_IP_PER_10MIN"] = "20"

import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    src = open(os.path.join(root, "main.py"), encoding="utf-8").read()

    check("landing has no gradient-blob overlay", "rgba(124,108,255,0.16)" not in page and "ldShine" not in page)
    check("landing has no floating-logo animation", "ldFloat" not in page and "ldDrift" not in page)
    check("hero copy is specific", "locked Python sandbox" in page and "Ask for an orbit" in page)
    check("feature cards have no icon boxes in markup", 'class="ld-ico"' not in page)
    check("welcome is three steps", 'data-step="0"' in page and 'data-step="1"' in page and 'data-step="2"' in page and 'id="ob-next-1"' in page)
    check("welcome modal id stays", 'id="welcome-modal"' in page and 'id="welcome-start"' in page)
    check("PWA manifest is linked", 'rel="manifest" href="/manifest.webmanifest"' in page)
    check("service worker is registered", 'navigator.serviceWorker.register("/sw.js"' in page)
    check("viewport-fit for notches", "viewport-fit=cover" in page)
    check("client reads streamed partials", "d.partial" in page and "applyStreamPartial" in page)
    check("status poll still hits /chat/status", "/chat/status?conversation_id=" in page)
    check("phone status rule stays", "#status { display: block; flex: 1 0 100%;" in page)
    poll = page[page.find("function startStatusPoll"):page.find("function friendlyError")]
    check("empty live status does not keep thinking", "sawBusyStatus" not in poll and 'setStatus("Thinking…"' not in poll)
    check("stale status polls are ignored", "statusPollGen" in poll and "gen !== statusPollGen" in poll)
    check("thinking status is grey not yellow", "var(--amber)" not in poll)
    hist = page[page.find("async function loadHistory"):page.find("function attachSelectedFile")]
    check("switching chats clears thinking", "generatingConvId !== currentConvId" in hist and 'setStatus("Ready")' in hist)
    gen = page[page.find("function setGeneratingState"):page.find("let computerRun")]
    check("finished turns stop the status poll", "stopStatusPoll()" in gen and 'setStatus("Ready")' in gen)
    st_css = page[page.find("    #status {"):page.find("    #status {") + 90]
    check("header status color is muted grey", "#8a8a93" in st_css and "var(--green)" not in st_css and "var(--amber)" not in st_css)
    check("chat finally clears live status", 'chat_status_set(conversation_id, "")' in src)
    check("groq helper streams tokens", "def _groq_complete" in src and "chat_partial_set" in src)
    check("chat publishes thinking", 'chat_status_set(conversation_id, "Thinking…")' in src)
    check("chat does not publish searching or running tests", 'chat_status_set(conv.id, "Searching…")' not in src and "Running tests" not in src)
    check("client keeps Thinking as the live label", "visibleLiveStatus" in page)
    check("early access is still gone", "early access" not in page.lower())
    check("cash app and report a problem stay", "Cash App" in page and "Report a problem" in page)
    check("plus plans copy stays", "Daedalus 1.0 and Daedalus 1.1 reasoning" in page)
    check("apple pwa meta is present", 'apple-mobile-web-app-capable' in page and "black-translucent" in page and 'rel="apple-touch-icon"' in page)
    check("ios install tip is present", 'id="ios-install-tip"' in page and "Add to Home Screen" in page)
    check("safe area and dvh are used", "env(safe-area-inset-top" in page and "100dvh" in page and "visualViewport" in page)
    check("header uses sticky safe-area padding", ".main-col > header" in page and "position: sticky" in page)
    check("chat shell is viewport fixed", 'html.in-chat #chat-screen' in page and "overscroll-behavior: none" in page and "100dvh" in page)
    check("code mode toggle is in the composer", 'id="code-mode-btn"' in page and "code_mode" in page)
    check("iphone account menu stays below the button", "top: calc(100% + 8px)" in page and "width: min(280px, calc(100vw - 24px))" in page)
    check("composer disclaimer is short", "Daedalus is AI and can make mistakes. Check important info." in page)
    check("upload caps are not under the composer", "Uploads travel up to 1 GB each" not in page)
    sidebar_foot = page[page.find('class="sidebar-foot"'):page.find("</aside>")]
    check("sidebar keeps legal links", all(x in sidebar_foot for x in ('href="/terms"', 'href="/privacy"', 'href="/refund"', 'href="/contact"')))
    check("30-day pass wording", "$4/mo" in page and "$8/mo" in page and "Doesn't auto-renew" in page and "$4/mo+" not in page)
    check("upgrade copy reads landing prices", "function pricingPassCopy" in page and 'querySelector("#ld-pricing .ld-sub")' in page)
    check("auth routes stay on the card", "function requestedAuthMode" in page and "if (pendingAuth) return;" in page)
    check("pwa bar is docked after the hero", "pwa-docked" in page and "watchHeroForPwa" in page)
    check("hero stats are a 3-column grid", "grid-template-columns: repeat(3, minmax(0, 1fr))" in page)
    css_head = page.split("</head>", 1)[0]
    check("one token :root in the head sheet", css_head.count(":root {") == 1)
    check("loaded font weights only", "font-weight: 800" not in css_head and "font-weight: 650" not in css_head and "font-weight: 550" not in css_head and "font-weight: 750" not in css_head)

    with TestClient(main.app) as client:
        home = client.get("/")
        check("home still renders", home.status_code == 200 and "Daedalus" in home.text and 'id="welcome-modal"' in home.text)
        check("CSP is enforced", "Content-Security-Policy" in home.headers and "Content-Security-Policy-Report-Only" not in home.headers and "challenges.cloudflare.com" in home.headers.get("Content-Security-Policy", "") and "'unsafe-inline'" in home.headers.get("Content-Security-Policy", ""))
        robots = client.get("/robots.txt")
        check("robots.txt points at sitemap", robots.status_code == 200 and "Sitemap:" in robots.text and "Allow: /" in robots.text)
        sm = client.get("/sitemap.xml")
        check("sitemap lists legal and api-docs", sm.status_code == 200 and "/terms" in sm.text and "/api-docs" in sm.text and "/about" in sm.text)
        about = client.get("/about")
        check("about page is branded", about.status_code == 200 and "About Daedalus" in about.text and "AstroVectAI" in about.text)
        check("home has about links", "/about" in home.text and 'id="ld-about"' in home.text)
        check("auth fields have autocomplete", 'autocomplete="email"' in home.text and "current-password" in home.text)
        check("mobile landing menu is present", 'id="ld-nav-menu"' in home.text and "Open menu" in home.text)
        menu_html = home.text[home.text.find('id="ld-nav-menu"'):home.text.find('id="ld-nav-menu"') + 900]
        check("mobile menu can sign in", 'data-auth="login"' in menu_html and "Sign in" in menu_html)
        missing = client.get("/no-such-daedalus-page", headers={"Accept": "text/html"})
        check("html 404 is branded", missing.status_code == 404 and "This page is not here" in missing.text)
        man = client.get("/manifest.webmanifest")
        check("manifest is served", man.status_code == 200 and man.json().get("short_name") == "Daedalus" and man.json().get("display") == "standalone" and man.json().get("orientation") == "any")
        icons = man.json().get("icons") or []
        check("manifest has 192 and 512 icons", any("192" in (i.get("sizes") or "") for i in icons) and any("512" in (i.get("sizes") or "") for i in icons))
        sw = client.get("/sw.js")
        check("service worker is served", sw.status_code == 200 and "daedalus-shell-v11" in sw.text and 'PRECACHE' in sw.text and '"/"' in sw.text and "Service-Worker-Allowed" in sw.headers)
        icon192 = client.get("/static/pwa-192.png")
        icon512 = client.get("/static/pwa-512.png")
        check("pwa icons exist", icon192.status_code == 200 and icon192.content[:8] == b"\x89PNG\r\n\x1a\n" and icon512.status_code == 200)

        created = client.post("/register", data={"email": "pwa@gmail.com", "password": "secret12", "display_name": "Pwa", "agreed": "yes"}, headers={"X-Forwarded-For": "203.0.113.88"})
        body = created.json()
        check("signup still starts unseen", created.status_code == 200 and body.get("welcome_seen") is False, str(body)[:240])
        token = body["token"]
        headers = {"Authorization": "Bearer " + token}
        conv = client.post("/conversations", headers=headers)
        check("conversation is created", conv.status_code == 200 and conv.json().get("id"), str(conv.status_code) + " " + conv.text[:200])
        conv_id = int(conv.json()["id"])
        st = client.get("/chat/status", params={"conversation_id": conv_id}, headers=headers)
        check("status payload includes partial", st.status_code == 200 and "status" in st.json() and "partial" in st.json(), str(st.json())[:240])
        main.chat_status_set(conv_id, "Searching…")
        main.chat_partial_set(conv_id, "The orbital period is")
        live = client.get("/chat/status", params={"conversation_id": conv_id}, headers=headers).json()
        check("status steps and partials are readable", live.get("status") == "Thinking…" and live.get("partial") == "The orbital period is", str(live)[:240])
        main.chat_status_set(conv_id, "")
        main.chat_partial_set(conv_id, "")
        idle = client.get("/chat/status", params={"conversation_id": conv_id}, headers=headers).json()
        check("cleared thinking is empty so the client can idle", idle.get("status") == "" and idle.get("partial") == "", str(idle)[:240])

        class _Msg:
            content = "hello"
        class _Choice:
            message = _Msg()
            finish_reason = "stop"
        class _Comp:
            choices = [_Choice()]
        class _Completions:
            @staticmethod
            def create(**_k):
                return _Comp()
        class _Chat:
            completions = _Completions()
        class _Client:
            chat = _Chat()
        out, finish = main._groq_complete(_Client())
        check("non-stream groq helper returns text", out == "hello" and finish == "stop")

    print("ui_pwa_onboard tests passed")


if __name__ == "__main__":
    main_check()
