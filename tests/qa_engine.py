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
        finally:
            main._playwright_runtime_check = saved
    else:
        print("SKIP node runtime (node not installed)")


if __name__ == "__main__":
    main_check()
    print("qa engine checks passed")
