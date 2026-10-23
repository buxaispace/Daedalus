"""Routing, continuation, numeric checks, and simulation guards added for the live QA failures."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + ((" — " + detail) if detail else ""))
    print("PASS " + name)


def main_check():
    hohmann = "Compute the Hohmann transfer from a 400 km LEO to GEO and the live BTC price."
    portion = main.extract_math_portion(hohmann)
    check("mixed prompt keeps the orbit", "400" in portion and "hohmann" in portion.lower(), portion)
    check("mixed prompt drops btc", "btc" not in portion.lower() and "bitcoin" not in portion.lower(), portion)
    check("plus btc tail", "btc" not in main.extract_math_portion("Hohmann from 400 km plus BTC").lower())
    check("with bitcoin tail", "bitcoin" not in main.extract_math_portion("orbital velocity at 400 km with bitcoin").lower())
    check("paid plan routes mixed math", main.route_math_sandbox(hohmann, "plus"))
    check("commander routes mixed math", main.route_math_sandbox(hohmann, "commander"))
    check("free plan does not route", not main.route_math_sandbox(hohmann, "free"))
    check("plain build does not route", not main.route_math_sandbox("build a canvas game with sliders", "plus"))
    tunnel = "How long until it pops out in LA? Derive the max depth, then build an interactive canvas sim."
    check("tunnel plus sim still routes", main.route_math_sandbox(tunnel, "plus"))

    check("length cutoff is continued", main.should_continue_cut_off("length", 20, 0))
    check("continuation stops after the budget", not main.should_continue_cut_off("length", 41, 0))
    check("a normal stop is not continued", not main.should_continue_cut_off("stop", 1, 0))
    check("continuation stops after three rounds", not main.should_continue_cut_off("length", 1, 3))
    cut = "a = -(g0/R) r"
    ask = "Derive it from first principles and build an interactive canvas sim."
    check("cut-off derivation with no program is incomplete", main.reply_looks_incomplete(cut, None, ask))
    done = "The trip takes 42 minutes.\n```html\n<canvas></canvas><script>var x = 1;</script>\n```"
    check("a finished sim reply is complete", not main.reply_looks_incomplete(done, None, ask))
    check("derivation plus code raises the budget", main.reply_wants_derivation_and_code(ask))

    sandbox = "• `max_depth_km` = `301.2`\n• `max_speed_km_s` = `2.397`"
    wrong = "The max depth is 1,160 km and the max speed is 2.397 km/s."
    fixed = main.correct_stated_quantities(wrong, sandbox, "how deep is the tunnel")
    check("wrong depth is replaced", "301.2" in fixed and "1,160" not in fixed and "1160" not in fixed, fixed)
    check("matching speed is kept", "2.397" in fixed, fixed)
    already = main.correct_stated_quantities("The max depth is 301.2 km.", sandbox, "")
    check("matching depth is kept", already == "The max depth is 301.2 km.", already)
    check("bad numeric expression is flagged", bool(main.expression_result_mismatches("2 * sin(0.5) = 0.50")))
    check("matching numeric expression is kept", not main.expression_result_mismatches("2 * sin(0.5) = 0.9589"))

    wx, wy = main.world_pan_for_screen_pixels(40, -10, 1.0, 2.05)
    check("pan screen delta matches the mouse", abs(wx * 2.05 - 40) < 1e-9 and abs(wy * 2.05 - (-10)) < 1e-9)
    bad_pan = "<script>const s = baseScale * zoom; panX -= dx / baseScale; panY += dy / baseScale;</script>"
    good_pan = "<script>const s = baseScale * zoom; panX -= dx / (baseScale * zoom); panY += dy / (baseScale * zoom);</script>"
    times_pan = "<script>panX -= dx * zoom;</script>"
    check("pan without zoom is flagged", bool(main.pan_mapping_issues(bad_pan)))
    check("pan divided by zoom is accepted", not main.pan_mapping_issues(good_pan))
    check("pan multiplied by zoom is flagged", bool(main.pan_mapping_issues(times_pan)))

    slow = "<script>function frame(){ for (let i = 0; i < 4; i++) rk4(0.002); requestAnimationFrame(frame); } requestAnimationFrame(frame);</script>"
    realtime = ("<script>let _last = performance.now(), _acc = 0; function frame(){"
                "const dt = Math.min(0.05, (performance.now() - _last) / 1000); _last = performance.now(); _acc += dt;"
                "while (_acc >= 0.002) { rk4(0.002); _acc -= 0.002; } requestAnimationFrame(frame);} requestAnimationFrame(frame);</script>")
    check("fixed steps per frame are flagged", bool(main.sim_clock_issues(slow)))
    check("accumulator clock is accepted", not main.sim_clock_issues(realtime))
    tiny = "<script>let s = [0.001, 0, 0.001, 0]; ctx.arc(1, 2, 3, 0, 1);</script>"
    check("near-zero pendulum start is flagged", any("0 J" in s or "near 0" in s for s in main.sim_entity_issues("double pendulum offset", tiny)))
    race = "<script>function frame(){ t += 0.01; requestAnimationFrame(frame); } requestAnimationFrame(frame);</script>"
    check("a race without a finish is flagged", any("leaderboard" in s or "timer" in s for s in main.sim_entity_issues("brachistochrone bead race", race)))

    static_trace = [{"k": "arc", "t": t, "x": 10, "y": 100} for t in (16, 50, 100, 150, 700, 750, 800)]
    moving_trace = [{"k": "arc", "t": t, "x": 10 + t, "y": 100} for t in (16, 50, 100, 150, 700, 750, 800)]
    off_trace = [{"k": "lineTo", "t": t, "x": -40, "y": -20} for t in range(0, 900, 30)]
    check("static markers fail the trace", any("static" in s for s in main.sim_trace_issues("double pendulum", static_trace)))
    check("moving markers pass the trace", not main.sim_trace_issues("pendulum", moving_trace))
    check("off-canvas geometry fails the trace", any("off the canvas" in s for s in main.sim_trace_issues("bead race", off_trace)))

    p1 = ("A satellite is in a circular 400 km LEO around Earth. Compute its orbital speed and period, "
          "then the total delta-v for a Hohmann transfer to GEO (35,786 km altitude). Show the equations. "
          "Also give me the live BTC spot price right now with its timestamp.")
    p1_portion = main.extract_math_portion(p1)
    check("P1 keeps the orbit sentence", "400" in p1_portion and "hohmann" in p1_portion.lower() and "35" in p1_portion, p1_portion)
    check("P1 drops the btc clause", "btc" not in p1_portion.lower(), p1_portion)
    check("P1 routes on plus and commander", main.route_math_sandbox(p1, "plus") and main.route_math_sandbox(p1, "commander"))
    check("P1 does not route on free", not main.route_math_sandbox(p1, "free"))
    p6 = ("Build me an interactive HTML5 Canvas orbit simulator: a star with 3 planets on elliptical orbits "
          "(eccentricities 0.1, 0.2, 0.3) using real Newtonian gravity with a symplectic integrator. "
          "Include mouse-wheel zoom, drag to pan, a HUD showing zoom level and each planet's period, and sliders for star mass and time speed.")
    check("orbit pan prompt does not take the math sandbox", not main.route_math_sandbox(p6, "plus"))
    p1_local = main.local_math_sandbox(p1)
    p1_named = {n: v for n, v, _ in main.sandbox_named_values(p1_local)}
    check("P1 local covers speed, period and delta-v", main.local_covers_prompt(p1, p1_local), p1_local or "")
    check("P1 orbital speed", abs(p1_named.get("orbital_speed_m_s", 0) - 7669) < 30, str(p1_named.get("orbital_speed_m_s")))
    check("P1 orbital period", abs(p1_named.get("orbital_period_s", 0) - 5554) < 20, str(p1_named.get("orbital_period_s")))
    check("P1 hohmann delta-v", abs(p1_named.get("hohmann_delta_v_m_s", 0) - 3854) < 40, str(p1_named.get("hohmann_delta_v_m_s")))
    p1_wrapped = main._wrap_math_sandbox(p1_local)
    check("P1 sandbox pill", main.verified_math_pill(p1_wrapped))
    pills = (["Verified Math Sandbox"] if main.verified_math_pill(p1_wrapped) else []) + ["Live Crypto Spot (BTC)"]
    check("math pill sits with the crypto pill", "Verified Math Sandbox" in pills and "Live Crypto Spot (BTC)" in pills)

    p2 = ("Trick question: drill a straight frictionless tunnel from New York to Los Angeles (not through the center) and drop a ball in, no air. "
          "Assume uniform-density Earth. How long until it pops out in LA, and is it faster or slower than a tunnel straight through the center to the other side of the planet? "
          "Derive it, give the max speed and max depth for the NY–LA tunnel.")
    tun = {n: v for n, v, _ in main.sandbox_named_values(main.local_math_sandbox(p2))}
    check("tunnel depth stays near 301 km", 295 < tun.get("max_depth_km", 0) < 310, str(tun.get("max_depth_km")))
    check("tunnel one-way is about 42.2 min", abs(tun.get("one_way_time_min", 0) - 42.2) < 0.6, str(tun.get("one_way_time_min")))
    check("tunnel max speed is about 2400 m/s", abs(tun.get("max_speed_m_s", 0) - 2402) < 20, str(tun.get("max_speed_m_s")))
    period_sb = "• `omega_rad_s` = `0.00124067`\n• `full_period_s` = `5064.35`"
    swapped = main.correct_stated_quantities("The full period T is 0.00124 s.", period_sb, "how long is the tunnel")
    check("period is not left as omega", "5064" in swapped and "0.00124" not in swapped, swapped)
    omega_line = main.correct_stated_quantities("ω = 0.00124 rad/s.", period_sb, "how long is the tunnel")
    check("omega is not replaced by the period", "0.00124" in omega_line and "5064" not in omega_line, omega_line)
    kept_period = main.correct_stated_quantities("The full period T is 5064 s.", period_sb, "")
    check("a correct period is kept", "5064" in kept_period and "0.00124" not in kept_period, kept_period)
    misnamed = "• `period_s` = `0.00124067`\n• `omega_rad_s` = `0.00124067`"
    from_omega = main.correct_stated_quantities("The full period T is 0.00124 s.", misnamed, "")
    check("a period labelled with omega becomes 2 pi over omega", "5064" in from_omega and "0.00124" not in from_omega, from_omega)

    slipped = main.snap_to_sandbox("R = 0.6171 × 10⁶ m", "• `radius_m` = `6171000`")
    check("decade slip rewrites the exponent", "10⁷" in slipped or "10^7" in slipped, slipped)
    loose = main.snap_to_sandbox("R = 0.617 × 10⁶ m", "• `radius_m` = `6371000`")
    check("a 3 percent decade miss is left alone", "⁶" in loose and "⁷" not in loose, loose)

    ref = main.curve_race_reference(2, 1, 9.81)
    check("cycloid time", 0.78 < ref["cycloid"] < 0.83, str(ref))
    check("straight time", 0.98 < ref["straight"] < 1.04, str(ref))
    check("circle time", 0.78 < ref["circle"] < 0.90, str(ref))
    check("parabola time", 0.80 < ref["parabola"] < 0.95, str(ref))
    check("cycloid is the fastest", ref["cycloid"] < ref["circle"] < ref["straight"] and ref["cycloid"] < ref["parabola"])
    race_user = "Brachistochrone race, end point 2 m right and 1 m lower, g = 9.81, cycloid time"
    race_bad = [
        {"k": "text", "t": 2000, "x": 0, "y": 0, "text": "Cycloid 0.81 s"},
        {"k": "text", "t": 2100, "x": 0, "y": 0, "text": "Straight 1.01 s"},
        {"k": "text", "t": 2500, "x": 0, "y": 0, "text": "Circular 2.08 s"},
        {"k": "text", "t": 3900, "x": 0, "y": 0, "text": "Parabola 3.79 s"},
    ]
    race_issues = " ".join(main.sim_trace_issues(race_user, race_bad))
    check("wrong circle and parabola times fail", "circular" in race_issues and "parabola" in race_issues, race_issues)
    check("right cycloid and straight times stay", "cycloid finish" not in race_issues and "straight finish" not in race_issues, race_issues)

    def _stroke(x0, y0, x1, y1, n=24, t=0):
        out = []
        for i in range(1, n):
            u = i / (n - 1)
            out.append({"k": "lineTo", "t": t, "x": x0 + (x1 - x0) * u, "y": y0 + (y1 - y0) * u})
        return out

    upward = _stroke(80, 420, 720, 80) + _stroke(80, 420, 720, 120)
    upward_issues = " ".join(main.sim_trace_issues("brachistochrone bead race", upward))
    check("upward race curves fail", "upward" in upward_issues, upward_issues)
    linked = _stroke(64, 90, 736, 430) + _stroke(64, 100, 736, 430)
    linked_issues = " ".join(main.sim_trace_issues("brachistochrone bead race", linked))
    check("shared descending curves are not inverted or disconnected", "upward" not in linked_issues and "disconnected" not in linked_issues, linked_issues)
    loose = linked + _stroke(240, 280, 480, 520)
    loose_issues = " ".join(main.sim_trace_issues("brachistochrone bead race", loose))
    check("a disconnected circle fails", "disconnected" in loose_issues, loose_issues)
    frozen = _stroke(64, 90, 736, 430) + _stroke(64, 110, 736, 450)
    frozen += [{"k": "arc", "t": t, "x": 140, "y": 160, "r": 8} for t in (20, 80, 160, 700, 1100, 1800)]
    frozen_issues = " ".join(main.sim_trace_issues("brachistochrone bead race", frozen))
    check("beads that never move fail", "static" in frozen_issues, frozen_issues)
    check("an empty leaderboard fails", "empty" in frozen_issues and "leaderboard" in frozen_issues, frozen_issues)
    flipped = "<script>function frame(){ ctx.scale(1, -1); requestAnimationFrame(frame); } requestAnimationFrame(frame);</script>"
    check("a flipped canvas y axis fails", any("upward" in s or "scale" in s for s in main.sim_entity_issues("brachistochrone bead race", flipped)))

    def _arcs(points, t, r=8):
        return [{"k": "arc", "t": t, "x": x, "y": y, "r": r} for x, y in points]

    overlap = []
    separated = []
    for t in (16, 80, 200, 700, 800, 900):
        dx = t * 0.02
        overlap += _arcs([(400 + dx, 200), (401 + dx, 200), (400 + dx, 280), (401 + dx, 280)], t)
        separated += _arcs([(180, 150 + dx), (180, 300), (560, 150), (560, 310 + dx)], t)
    two = "two double pendulums side by side, offset 0.001 rad"
    check("overlapping pivots fail", any("one pendulum" in s or "overlap" in s for s in main.sim_trace_issues(two, overlap)))
    check("four separated bobs pass", not any("one pendulum" in s or "overlap" in s or "static" in s for s in main.sim_trace_issues(two, separated)))
    energy_bad = [{"k": "text", "t": 100, "x": 0, "y": 0, "text": "Energy 1: 1.00 J"},
                  {"k": "text", "t": 8000, "x": 0, "y": 0, "text": "Energy 1: 17.0 J"}]
    energy_ok = [{"k": "text", "t": 100, "x": 0, "y": 0, "text": "E: 12.25 J"},
                 {"k": "text", "t": 8000, "x": 0, "y": 0, "text": "E: 12.26 J"}]
    check("energy 1 to 17 fails", any("energy" in s.lower() for s in main.sim_trace_issues(two, energy_bad)))
    check("energy 12.25 to 12.26 passes", not any("energy" in s.lower() for s in main.sim_trace_issues(two, energy_ok)))
    d_bad = [{"k": "text", "t": 8000, "x": 0, "y": 0, "text": "Angle Δ: 0.0007 rad"}]
    d_ok = [{"k": "text", "t": 8000, "x": 0, "y": 0, "text": "Angle Δ: 1.2 rad"}]
    d_early = [{"k": "text", "t": 500, "x": 0, "y": 0, "text": "Angle Δ: 0.0006 rad"}]
    check("delta theta stuck at 8 s fails", any("angle difference" in s.lower() for s in main.sim_trace_issues(two, d_bad)))
    check("delta theta that grows passes", not any("angle difference" in s.lower() for s in main.sim_trace_issues(two, d_ok)))
    check("early delta theta is not a failure", not any("angle difference" in s.lower() for s in main.sim_trace_issues(two, d_early)))
    early_off = [{"k": "lineTo", "t": t, "x": -30, "y": -10} for t in (0, 30, 60, 90)]
    early_off += [{"k": "lineTo", "t": t, "x": 120, "y": 140} for t in range(400, 1000, 30)]
    check("off-canvas start fails even if the rest is inside", any("off the canvas" in s for s in main.sim_trace_issues("bead race", early_off)))
    shared = "<script>const W=800,H=600; const px=W/2, py=H/2; let a=[2,0,2,0], b=[2.001,0,2,0];</script>"
    split = "<script>const W=800; const pivots=[W*0.3, W*0.7]; let a=[2,0,2,0], b=[2.001,0,2,0];</script>"
    check("one shared pivot is flagged", any("side by side" in s or "pivot" in s for s in main.sim_entity_issues(two, shared)))
    check("side-by-side pivots are accepted", not any("side by side" in s or "share one pivot" in s for s in main.sim_entity_issues(two, split)))

    prose = main.ensure_sim_prose("```html\n<canvas></canvas>\n```", "How long is the cycloid, and build a canvas sim", sandbox)
    check("code-only sim gains a prose result", prose.startswith("Computed results:") and "301.2" in prose, prose[:180])

    node_html_move = """<canvas id="c" width="800" height="600"></canvas><script>
const c = document.getElementById("c"); const ctx = c.getContext("2d"); let x = 30;
function frame(){ ctx.fillRect(0,0,800,600); x += 4; ctx.beginPath(); ctx.arc(x, 140, 8, 0, 6.28); ctx.fill(); requestAnimationFrame(frame); }
requestAnimationFrame(frame);
</script>"""
    node_html_still = node_html_move.replace("x += 4;", "x = 30;")
    if main.shutil.which("node"):
        def _no_playwright(*_a, **_k):
            raise SystemExit("playwright ran for a 2D canvas")
        saved = main._playwright_runtime_check
        main._playwright_runtime_check = _no_playwright
        try:
            moved = main._node_runtime_check(node_html_move)
            still = main._node_runtime_check(node_html_still)
            check("node trace sees motion", moved is not None and not main.sim_trace_issues("pendulum", moved.get("trace")), str((moved or {}).get("errors")))
            check("node trace sees a frozen body", still is not None and any("static" in s for s in main.sim_trace_issues("pendulum", still.get("trace"))), str((still or {}).get("errors")))
            checked = main.render_check_html(node_html_move, user_text="pendulum")
            check("2D render check stays on node", checked.get("engine") == "node" and checked.get("ok"), str(checked.get("issues")))
            missing = """<canvas id="c" width="800" height="600"></canvas><script>
document.getElementById("board").textContent = "Cycloid 2.08 s";
</script>"""
            guarded = """<canvas id="c" width="800" height="600"></canvas><button id="race">Race</button><script>
document.getElementById("race").addEventListener("click", function () {
  const el = document.getElementById("board"); if (el) el.textContent = "Cycloid 0.81 s";
});
const c = document.getElementById("c"); const ctx = c.getContext("2d"); let x = 40;
function frame(){ x += 3; ctx.beginPath(); ctx.arc(x, 120, 8, 0, 6); ctx.fill(); requestAnimationFrame(frame); }
requestAnimationFrame(frame);
</script>"""
            threw = main._node_runtime_check(missing, "brachistochrone bead race")
            safe = main._node_runtime_check(guarded, "brachistochrone bead race")
            check("missing readout textContent throws", threw is not None and any("null" in e or "textContent" in e for e in threw.get("errors") or []), str(threw))
            check("null-safe textContent does not throw", safe is not None and not any("null" in e or "textContent" in e for e in safe.get("errors") or []), str(safe))
            bad_render = main.render_check_html(missing, user_text="brachistochrone bead race")
            check("missing readout fails the render check", not bad_render.get("ok"), str(bad_render.get("issues")))
        finally:
            main._playwright_runtime_check = saved
    else:
        print("SKIP node runtime (node not installed)")


if __name__ == "__main__":
    main_check()
    print("qa engine checks passed")
