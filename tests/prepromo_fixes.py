"""Checks for the pre-promo bug-fix pass. Deterministic pieces only."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + ((" — " + detail) if detail else ""))
    print("PASS " + name)


def test_hohmann_alignment():
    prompt = (
        "Mission planning: a Hohmann transfer from a 400 km circular LEO to geostationary orbit (r = 42,164 km). "
        "Use GM = 3.986e14 m³/s² and R = 6371 km. Give both burns, total delta-v, and the transfer time."
    )
    body = main.local_math_sandbox(prompt)
    names = {n: v for n, v, _ in main.sandbox_named_values(body)}
    check("sandbox first burn", abs(names.get("hohmann_dv1_m_s", 0) - 2399.47) < 0.05, str(names.get("hohmann_dv1_m_s")))
    check("sandbox second burn", abs(names.get("hohmann_dv2_m_s", 0) - 1457.22) < 0.05)
    check("sandbox total", abs(names.get("hohmann_delta_v_m_s", 0) - 3856.69) < 0.05)
    check("sandbox transfer seconds", abs(names.get("hohmann_transfer_time_s", 0) - 19044.327) < 0.05)
    bad = (
        "Working\n"
        "dv1=dv2=38088.653 m/s\n"
        "**dv_total = 19044.327 m/s**\n"
        "The period is 19044.327 s.\n"
        "Half the period is 19044.327 s.\n\n"
        "Results\n"
        "• Δv₁ = 2399.47 m/s\n"
        "• Δv₂ = 1457.22 m/s\n"
        "• Δv_total = 3856.69 m/s\n"
        "• transfer time = 5.29 h\n"
    )
    fixed = main.apply_math_quantity_checks(bad, body, prompt)[0]
    check("burns are no longer equal", "dv1=dv2" not in fixed and "2399.466" in fixed and "1457.220" in fixed, fixed)
    check("summary total is the delta-v", "dv_total = 3856.687 m/s" in fixed and "dv_total = 19044" not in fixed, fixed)
    check("period is the full ellipse", "The period is 38088.653 s." in fixed, fixed)
    check("half period is the transfer time", "Half the period is 19044.327 s." in fixed, fixed)
    check("results stay on the same burns", "2399.47 m/s" in fixed and "1457.22 m/s" in fixed and "3856.69 m/s" in fixed and "5.29 h" in fixed, fixed)
    sample = "```python\nprint(1)\n```\nOutput:\n```text\n1\n```"
    hidden = main.strip_model_claimed_outputs(sample, main.verified_math_pill(body))
    shown = main.strip_model_claimed_outputs(sample, False)
    check("compute-first hides the did-not-execute note", "did not execute" not in hidden, hidden)
    check("an unrun block still says it did not execute", "did not execute" in shown, shown)


def test_orbit_sim_guard():
    bare = "<script>const R = 6371; function frame(){ requestAnimationFrame(frame); }</script>"
    issues = main.earth_orbit_sim_issues("Simulate a satellite in LEO around Earth", bare)
    blob = " ".join(issues).lower()
    check("leo sim flags a missing trail", "trail" in blob, blob)
    check("leo sim flags true-scale earth", "kilometre" in blob or "limb" in blob, blob)
    check("leo sim flags real-time motion", "warp" in blob or "real time" in blob, blob)
    check("a solar-system sim is left alone", main.earth_orbit_sim_issues("simulate the solar system", bare) == [])
    note = main.earth_orbit_sim_note("build an html canvas satellite orbit simulator")
    check("earth-satellite note sets scale, warp, and a trail", "0.16" in note and "WARP" in note and "trail" in note, note)


def test_live_data_helpers():
    check("weather in city is parsed", main.weather_place_name("What's the weather in Paris today?") == "Paris")
    check("city weather is parsed", main.weather_place_name("Cape Canaveral weather") == "Cape Canaveral")
    check("weather without a place is empty", main.weather_place_name("What's the weather?") is None)
    check("utc observation is labeled utc", main.weather_observation_label("2026-10-29T12:00", "UTC", "UTC").endswith("UTC"))
    check("local abbreviation is shown", main.weather_observation_label("2026-10-29T05:00", "America/Los_Angeles", "PDT").endswith("PDT"))
    check("a named zone is not called station local", "station local" not in main.weather_observation_label("2026-10-29T05:00", "America/Los_Angeles", ""))
    mir = {"name": "Soyuz-U | Mir EO-19", "mission": {"name": "Mir"}, "rocket": {"configuration": {"name": "Mir", "full_name": "Mir"}}}
    check("mir is not used as the rocket", main.rocket_display_name(mir) == "Soyuz-U", main.rocket_display_name(mir))
    falcon = {"name": "Falcon 9 Block 5 | Starlink Group 6", "mission": {"name": "Starlink Group 6"}, "rocket": {"configuration": {"name": "Falcon 9 Block 5", "full_name": "Falcon 9 Block 5"}}}
    check("a real vehicle name is kept", main.rocket_display_name(falcon) == "Falcon 9 Block 5")
    check("generic space news is not a NASA-only search", main.space_news_terms("latest space news") == ["", "spaceflight"])
    check("spacex news stays a spacex search", main.space_news_terms("latest spacex news") == ["SpaceX"])
    old = [{"title": "Older spaceflight item", "url": "https://www.space.com/older", "site": "space.com", "ts": 1_700_000_000}]
    got = main.filter_stale_news(old, "latest space news today")
    check("a wiped freshness filter falls back to the newest item", got and got[0]["url"].endswith("/older"), str(got))
    check("a spaceflight headline counts for a generic space query", main.source_is_relevant({"title": "Artemis stack rolls out", "snippet": "NASA", "site": "Spaceflight Now", "url": "https://www.spaceflightnow.com/artemis"}, "latest space news"))


def test_transparency_and_pages():
    img = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    img.putpixel((16, 16), (255, 255, 255, 255))
    out = main.composite_transparency(img)
    corner, logo = out.getpixel((0, 0)), out.getpixel((16, 16))
    check("a clear pixel is composited onto a dark checker", corner[0] < 80 and corner[1] < 80 and corner[2] < 90, str(corner))
    check("the white logo pixel stays light", logo[0] > 200 and logo[1] > 200, str(logo))
    opaque = main.composite_transparency(Image.new("RGB", (4, 4), (10, 20, 30)))
    check("an opaque image is left as rgb", opaque.mode == "RGB" and opaque.getpixel((0, 0)) == (10, 20, 30))
    terms = main._render_legal("/terms", "Terms", main._legal_terms()).body.decode()
    privacy = main._render_legal("/privacy", "Privacy", main._legal_privacy()).body.decode()
    check("terms footer links contact", 'href="/contact"' in terms and ">Contact<" in terms)
    check("privacy footer links contact", 'href="/contact"' in privacy and ">Contact<" in privacy)
    page = open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()
    check("in-chat computer use has no desktop download link", "/desktop/download" not in page and "/desktop/download" not in main.computer_use_website_reply())
    check("an open mobile drawer hides the menu button", "#sidebar.open ~ .main-col #menu-btn" in page)
    check("nebula 1 file left static", os.path.isfile(os.path.join(ROOT, "archive", "nebula1_main.py")) and not os.path.exists(os.path.join(ROOT, "static", "main.py")))
    from fastapi.testclient import TestClient
    with TestClient(main.app) as client:
        res = client.get("/desktop/download")
    is_zip = res.content.startswith(b"PK") or "zip" in (res.headers.get("content-type") or "")
    check("desktop download does not serve a zip", res.status_code == 404 and not is_zip, str(res.status_code))


if __name__ == "__main__":
    test_hohmann_alignment()
    test_orbit_sim_guard()
    test_live_data_helpers()
    test_transparency_and_pages()
    print("prepromo_fixes: ok")
