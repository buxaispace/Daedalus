"""Owner-only admin pages, announcements, bans, and verify-email refresh."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-admin-owner"
os.environ["OWNER_EMAILS"] = "owner@gmail.com"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)

import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    if main.engine is None or main.engine.dialect.name != "sqlite":
        raise SystemExit("Refusing to run the admin test against a non-sqlite database.")
    page = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "index.html"), encoding="utf-8").read()
    check("early access is gone from the site copy", "early access" not in page.lower())
    check("verify-email refresh keeps the done page", "verify-email?done=1" in open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read())
    check("forgot password is on the auth card", 'id="forgot-link"' in page)
    with TestClient(main.app) as client:
        stranger = client.post("/register", data={"email": "sam@gmail.com", "password": "secret12", "display_name": "Sam", "agreed": "yes"})
        owner = client.post("/register", data={"email": "owner@gmail.com", "password": "secret12", "display_name": "Owner", "agreed": "yes"})
        check("accounts exist", stranger.status_code == 200 and owner.status_code == 200)
        sam_headers = {"Authorization": "Bearer " + stranger.json()["token"]}
        owner_headers = {"Authorization": "Bearer " + owner.json()["token"]}
        me0 = client.get("/me", headers=owner_headers).json()
        check("owner flag is on /me", me0.get("owner") is True)
        check("owner defaults to Dev", me0.get("plan") == "dev", str(me0)[:240])
        listed_owner = client.get("/admin/users/data?q=owner", headers=owner_headers)
        owner_rows = listed_owner.json().get("users") or []
        owner_id = next(u["id"] for u in owner_rows if u["email"] == "owner@gmail.com")
        switched = client.post("/admin/users/%d/plan" % owner_id, data={"plan": "plus"}, headers=owner_headers)
        check("owner can switch their own plan", switched.status_code == 200 and switched.json().get("plan") == "plus", str(switched.json())[:240])
        me1 = client.get("/me", headers=owner_headers).json()
        check("owner plus is not reset to premium", me1.get("plan") == "plus", str(me1)[:240])
        me2 = client.get("/me", headers=owner_headers).json()
        check("owner plan survives the next request", me2.get("plan") == "plus")
        back = client.post("/admin/users/%d/plan" % owner_id, data={"plan": "dev"}, headers=owner_headers)
        check("owner can switch back to Dev", back.status_code == 200 and back.json().get("plan") == "dev")
        commander = client.post("/admin/users/%d/plan" % owner_id, data={"plan": "commander"}, headers=owner_headers)
        check("owner can switch to commander", commander.status_code == 200 and commander.json().get("plan") == "commander")
        relog = client.post("/login", data={"email": "owner@gmail.com", "password": "secret12"})
        check("login does not rewrite the owner plan", relog.status_code == 200 and relog.json().get("plan") == "commander", str(relog.json())[:240])
        client.post("/admin/users/%d/plan" % owner_id, data={"plan": "dev"}, headers=owner_headers)
        hidden = client.get("/admin/users/data", headers=sam_headers)
        check("non-owners cannot read admin data", hidden.status_code == 404)
        owner_cookie = {"daedalus_session": owner.json()["token"]}
        client.cookies.clear()
        admin_index = client.get("/admin", follow_redirects=False)
        check("GET /admin without session redirects to login", admin_index.status_code in (302, 303) and "auth=login" in (admin_index.headers.get("location") or ""), str(admin_index.status_code) + " " + str(admin_index.headers.get("location")))
        owner_index = client.get("/admin", cookies=owner_cookie, follow_redirects=False)
        check("GET /admin with owner cookie goes to users", owner_index.status_code in (302, 303) and "/admin/users" in (owner_index.headers.get("location") or ""))
        stranger_index = client.get("/admin", cookies={"daedalus_session": stranger.json()["token"]}, follow_redirects=False)
        check("GET /admin for non-owner is 404", stranger_index.status_code == 404)
        for path in ("/admin/users", "/admin/payments", "/admin/errors", "/admin/usage", "/admin/announcements", "/admin/abuse"):
            html_page = client.get(path, cookies=owner_cookie)
            check(path + " renders", html_page.status_code == 200 and "Users" in html_page.text and "Abuse watch" in html_page.text)
            check(path + " sets session cookie from token", "setSessionCookie(getToken())" in html_page.text and "function init()" in html_page.text)
        blocked_html = client.get("/admin/users", cookies={"daedalus_session": stranger.json()["token"]})
        check("non-owner admin html is 404", blocked_html.status_code == 404 and "This page is not here" in blocked_html.text)

        listed = client.get("/admin/users/data?q=sam", headers=owner_headers)
        rows = listed.json().get("users") or []
        check("owner can search users", listed.status_code == 200 and any(u["email"] == "sam@gmail.com" for u in rows))
        sam_id = next(u["id"] for u in rows if u["email"] == "sam@gmail.com")
        planned = client.post("/admin/users/%d/plan" % sam_id, data={"plan": "premium"}, headers=owner_headers)
        check("owner can change plan", planned.status_code == 200 and planned.json().get("plan") == "premium")
        db = main.SessionLocal()
        try:
            sam = db.query(main.User).filter(main.User.id == sam_id).one()
            sam.email_verified = False
            sam.verify_token = "vtok"
            sam.payment_code = "DAED-PREM-%d-AB" % sam_id
            sam.pending_plan = "plus"
            db.commit()
        finally:
            db.close()
        verified = client.post("/admin/users/%d/verify" % sam_id, headers=owner_headers)
        check("owner can verify", verified.status_code == 200 and verified.json().get("email_verified") is True)
        payments = client.get("/admin/payments/data", headers=owner_headers)
        check("pending cash app codes are listed", payments.status_code == 200 and payments.json().get("pending_count", 0) >= 1)
        approved = client.post("/admin/payments/%d/approve" % sam_id, headers=owner_headers)
        check("owner can approve a payment", approved.status_code == 200 and approved.json().get("plan") == "plus" and not approved.json().get("payment_code"))
        banned = client.post("/admin/users/%d/ban" % sam_id, data={"banned": "1"}, headers=owner_headers)
        check("owner can ban", banned.status_code == 200 and banned.json().get("banned") is True)
        closed = client.get("/me", headers=sam_headers)
        check("a ban closes the session", closed.status_code in (401, 403))
        login_banned = client.post("/login", data={"email": "sam@gmail.com", "password": "secret12"})
        check("a banned account cannot sign in", login_banned.status_code == 403)

        banner = client.post("/admin/announcements", data={"message": "Maintenance tonight", "enabled": "1"}, headers=owner_headers)
        check("owner can set a banner", banner.status_code == 200 and banner.json().get("enabled") is True)
        home = client.get("/")
        check("the banner is on the public page", home.status_code == 200 and "Maintenance tonight" in home.text)
        errors = client.get("/admin/errors/data", headers=owner_headers)
        usage = client.get("/admin/usage/data", headers=owner_headers)
        abuse = client.get("/admin/abuse/data", headers=owner_headers)
        check("errors health usage and abuse answer", errors.status_code == 200 and usage.status_code == 200 and abuse.status_code == 200 and abuse.json().get("banned_count", 0) >= 1)

        db = main.SessionLocal()
        try:
            leftover = main.User(email="verify@gmail.com", password_hash=main.hash_password("secret12"), display_name="V", plan="free", email_verified=False, verify_token="keep-me")
            db.add(leftover)
            db.commit()
        finally:
            db.close()
        first = client.get("/verify-email", params={"token": "keep-me"}, follow_redirects=False)
        check("a fresh verify link redirects", first.status_code == 303 and "done=1" in first.headers.get("location", ""))
        refresh = client.get("/verify-email", params={"done": "1"})
        check("refreshing the verify page still succeeds", refresh.status_code == 200 and "verified" in refresh.text.lower())


if __name__ == "__main__":
    try:
        main_check()
        print("ALL PASS")
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
