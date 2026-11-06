"""Every plan's model gate. Pilot and Commander include Premium's 1.0, 1.1, and 1.2."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main

EXPECTED = {
    "free": ("daedalus-1.0",),
    "plus": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1"),
    "premium": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1", "daedalus-1.2"),
    "pilot": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1", "daedalus-1.2", "daedalus-sol"),
    "commander": ("daedalus-1.0", "daedalus-speech", "daedalus-1.1", "daedalus-1.2", "daedalus-sol", "daedalus-astra"),
}
PREMIUM_VERSIONS = {
    "daedalus-1.0": "1.0",
    "daedalus-1.1": "1.1",
    "daedalus-1.2": "1.2",
}


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS " + name)


def main_check():
    for plan, models in EXPECTED.items():
        check(plan + " models", main.allowed_models_for_plan(plan) == models)
        for slug in models:
            got, err = main.enforce_model_access(plan, slug)
            check(plan + " can pick " + slug, err is None and got == slug)
        for slug in EXPECTED["commander"]:
            if slug in models:
                continue
            got, err = main.enforce_model_access(plan, slug)
            check(plan + " blocks " + slug, err is not None and got == models[-1])
            if slug == "daedalus-1.2":
                check(plan + " 1.2 copy has no early access", "early access" not in (err or "").lower())

    for plan in ("premium", "pilot", "commander"):
        for slug, version in PREMIUM_VERSIONS.items():
            check(plan + " " + slug + " serves " + version, main.served_version(plan, slug) == version)
            routed = main.route_model_for_task(plan, slug, "standard")
            expect = main.MODEL_FREE if version == "1.0" else main.MODEL_PAID
            check(plan + " " + version + " uses the premium route", routed == expect)
        check(plan + " message cap matches premium", main.usage_window(plan) is None and main.usage_window("premium") is None)

    check("pilot default is sol", main.served_version("pilot", None) == "sol")
    check("commander default is astra", main.served_version("commander", None) == "astra")
    check("pilot sol stays off the 1.2 route", main.served_version("pilot", "daedalus-sol") == "sol")
    check("commander astra stays off the 1.2 route", main.served_version("commander", "daedalus-astra") == "astra")
    check("commander can still pick sol", main.served_version("commander", "daedalus-sol") == "sol")
    check("plus 1.1 unchanged", main.served_version("plus", "daedalus-1.1") == "1.1")
    check("trivial 1.1 stays on 120B", main.route_model_for_task("plus", "daedalus-1.1", "trivial") == main.MODEL_PAID)
    check("trivial 1.2 stays on 120B", main.route_model_for_task("premium", "daedalus-1.2", "trivial") == main.MODEL_PAID)
    check("trivial pilot 1.2 stays on 120B", main.route_model_for_task("pilot", "daedalus-1.2", "trivial") == main.MODEL_PAID)
    check("trivial 1.0 stays on the fast model", main.route_model_for_task("premium", "daedalus-1.0", "trivial") == main.MODEL_FREE)
    check("1.2 tries the free OpenRouter pair", main._strict_call.__doc__.startswith("1.2: OpenRouter primary, then the free fallback."))
    check("1.2 docstring does not send the user to Groq", "Groq" not in main._strict_call.__doc__.split("1.1:")[0])
    check("busy message is the full-size fallback", "try again" in main.BUSY_MESSAGE)
    check("free stays on 1.0", main.served_version("free", None) == "1.0" and main.served_version("free", "daedalus-1.2") == "1.0")
    check("1.2 primary is the free nemotron id", main.OPENROUTER_MODEL_12 == "nvidia/nemotron-3-ultra-550b-a55b:free")
    check("1.2 fallback is the free gemma id", main.OPENROUTER_MODEL_12_FALLBACK == "google/gemma-4-31b-it:free")
    check("glm is not a 1.2 model", "glm" not in main.OPENROUTER_MODEL_12.lower() and "glm" not in main.OPENROUTER_MODEL_12_FALLBACK.lower())
    check("agent models", main.AGENT_PLAN_CONFIG["pilot"]["model"] == "openai/gpt-6.1-sol" and main.AGENT_PLAN_CONFIG["commander"]["model"] == "openai/gpt-6-astra")
    print("plan access tests passed")


if __name__ == "__main__":
    main_check()
