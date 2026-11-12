"""OpenAPI UI is off on Render (production) unless ENABLE_OPENAPI_DOCS=1."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-openapi-docs"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RENDER", None)
os.environ.pop("RENDER_SERVICE_ID", None)
os.environ.pop("ENABLE_OPENAPI_DOCS", None)

import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def with_env(updates, fn):
    saved = {k: os.environ.get(k) for k in updates}
    try:
        for k, v in updates.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return fn()
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def main_check():
    check("local default enables docs", main._openapi_docs_enabled() is True)
    check("RENDER=true disables docs", with_env({"RENDER": "true"}, main._openapi_docs_enabled) is False)
    check("RENDER_SERVICE_ID disables docs", with_env({"RENDER_SERVICE_ID": "srv-test"}, main._openapi_docs_enabled) is False)
    check("ENABLE_OPENAPI_DOCS=0 disables docs locally", with_env({"ENABLE_OPENAPI_DOCS": "0"}, main._openapi_docs_enabled) is False)
    check(
        "ENABLE_OPENAPI_DOCS=1 re-enables on Render",
        with_env({"RENDER": "true", "ENABLE_OPENAPI_DOCS": "1"}, main._openapi_docs_enabled) is True,
    )

    with TestClient(main.app) as client:
        check("this process is not on Render so /docs stays up for local/dev", client.get("/docs").status_code == 200)
        check("/redoc local", client.get("/redoc").status_code == 200)
        check("/openapi.json local", client.get("/openapi.json").status_code == 200)

    print("all openapi docs checks passed")


if __name__ == "__main__":
    main_check()
