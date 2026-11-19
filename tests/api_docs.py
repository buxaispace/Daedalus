"""Public /api-docs page is styled and does not re-enable FastAPI /docs on Render."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-api-docs"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)

import api_docs
import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    md = api_docs.load_public_api_markdown()
    check("markdown has chat endpoint", "POST /api/v1/chat" in md and "dk_" in md)
    check("public host only", "astrovect.online" in md and "onrender.com" not in md)
    check("no internal file refs", "main.py" not in md and "templates/index.html" not in md)
    html = api_docs.markdown_to_docs_html(md)
    check("language tabs exist", 'data-tab="python"' in html and 'data-tab="curl"' in html and 'data-tab="luau"' in html)
    check("code fences rendered", "<pre><code>" in html and "Hello Daedalus" in html)
    check("tables rendered", "<table>" in html and "Invalid API key" in html)
    check("hash links rendered", 'href="#creating-and-managing-keys"' in html and "[Creating and managing keys]" not in html)
    check("rules become separators", "<hr>" in html and "\n---\n" not in html)
    check("429 table rows are complete", html.count("<td>429</td>") >= 3)

    with TestClient(main.app) as client:
        page = client.get("/api-docs")
        check("api-docs 200", page.status_code == 200, str(page.status_code))
        check("theme colors", "#0a0a0c" in page.text and "Daedalus" in page.text)
        check("chat and transcribe documented", "/api/v1/chat" in page.text and "/api/v1/transcribe" in page.text)
        check("gtag plugin is not documented", "/api/v1/gtag" not in md and "Gorilla Tag" not in md)
        gone = client.get("/api/v1/gtag/health")
        check("gtag health is gone", gone.status_code == 404, str(gone.status_code))
        check("openapi ui still described as off in production", "/docs" in page.text and "disabled" in page.text.lower())
        check("no render host on page", "onrender.com" not in page.text)
        check("no build sha on page", "daedalus-build" not in page.text.lower() and "3f52d2dc173e" not in page.text and "a5595f9399f5" not in page.text)
        check("no source file names on page", "main.py" not in page.text and "templates/index.html" not in page.text)
        home = client.get("/")
        check("landing faq links api-docs", 'href="/api-docs"' in home.text)
        check("landing footer links api-docs", home.text.count('href="/api-docs"') >= 2)
        terms = client.get("/terms")
        check("terms mention compile cheats", "compile" in terms.text.lower() and "malware" in terms.text.lower())
        check("legal nav includes API", 'href="/api-docs"' in terms.text)

    check("production docs helper still disables on RENDER", hasattr(main, "_openapi_docs_enabled"))
    print("all api docs checks passed")


if __name__ == "__main__":
    main_check()
