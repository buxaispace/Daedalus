"""Computer-use intent, owner access, and the desktop versus website replies."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main


class Account:
    def __init__(self, email, plan="premium", verified=True):
        self.email = email
        self.plan = plan
        self.email_verified = verified
        self.display_name = "Ada"
        self.birthday = None
        self.plan_expires_at = None


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS " + name)


def called(value):
    def choose(text, note):
        choose.hit = True
        return value
    choose.hit = False
    return choose


def main_check():
    owner = Account("buxsoftware@gmail.com")
    stranger = Account("person@example.com", "premium")
    check("owner is recognized", main.is_owner(owner) and not main.is_owner(stranger))
    check("owner tests commander", main.access_plan(owner) == "commander")
    check("owner gets sol and astra", set(("daedalus-sol", "daedalus-astra")).issubset(main.allowed_models_for_plan(main.access_plan(owner))))
    check("owner can use the computer", main.computer_use_allowed(owner))
    check("premium account stays premium", main.access_plan(stranger) == "premium" and not main.computer_use_allowed(stranger))
    owner_pub = main.user_public(owner)
    check("owner badge stays on the stored premium plan", owner_pub["plan"] == "premium")
    check("owner public models omit sol and astra", "daedalus-sol" not in owner_pub["allowed_models"] and "daedalus-astra" not in owner_pub["allowed_models"])
    check("owner computer use still uses the commander gate", main.access_plan(owner) == "commander" and main.computer_use_allowed(owner))
    pilot = Account("pilot@example.com", "pilot")
    pilot_pub = main.user_public(pilot)
    check("pilot badge and models include sol only", pilot_pub["plan"] == "pilot" and "daedalus-sol" in pilot_pub["allowed_models"] and "daedalus-astra" not in pilot_pub["allowed_models"])
    commander = Account("cmdr@example.com", "commander")
    commander_pub = main.user_public(commander)
    check("commander badge and models include sol and astra", commander_pub["plan"] == "commander" and "daedalus-sol" in commander_pub["allowed_models"] and "daedalus-astra" in commander_pub["allowed_models"])
    check("pilot agent is sol", main.agent_slug_for_turn(Account("pilot@example.com", "pilot")) == "daedalus-sol")
    check("commander agent is astra", main.agent_slug_for_turn(Account("cmdr@example.com", "commander")) == "daedalus-astra")

    check("orbit question is chat", main.computer_use_heuristic("What is the orbital period at 600 km?", False) == "no")
    check("latest search stays chat", main.computer_use_heuristic("search the web for the latest SpaceX launch", False) == "no")
    check("open the browser is computer use", main.computer_use_heuristic("open the browser and go to the news", False) == "yes")
    check("follow-up search stays computer use", main.computer_use_heuristic("now search for starlink launches", True) == "yes")
    check("thanks after computer use is uncertain", main.computer_use_heuristic("thanks", True) == "maybe")

    no_model = called(None)
    check("strong intent runs when the model call is unavailable", main.decide_computer_use("open the calculator on this computer", False, no_model) is True)
    check("uncertain intent does not invent a yes", main.decide_computer_use("scroll the page", False, called(None)) is False)
    veto = called(False)
    check("model tool choice can decline", main.decide_computer_use("open the calculator on this computer", False, veto) is False and veto.hit)
    accept = called(True)
    check("model tool choice can accept a follow-up", main.decide_computer_use("thanks", True, accept) is True and accept.hit)

    def explode(text, note):
        raise SystemExit("model called for a chat question")

    check("chat questions skip the model", main.decide_computer_use("Explain the difference between 1.1 and 1.2", False, explode) is False)

    upgrade = main.computer_use_upgrade_reply()
    website = main.computer_use_website_reply()
    check("upgrade reply does not sell hidden tiers", "Pilot" not in upgrade and "Commander" not in upgrade and "$29" not in upgrade and "$99" not in upgrade and "impossible" not in upgrade.lower() and "not available" in upgrade.lower())
    check("website reply names the desktop app", "desktop app" in website and "/desktop/download" not in website)
    note = main.DESKTOP_CAPABILITY_NOTE
    check("desktop prompt can control the computer", "can control" in note and "cannot control" in note)
    saved = main.format_computer_transcript("Opened the browser.", [{"kind": "action", "ms": 12, "text": "click e1"}])
    check("saved turn keeps context and hides the mark", saved.startswith(main.COMPUTER_USE_MARK) and main.strip_computer_use_mark(saved).startswith("Opened the browser."))
    check("desktop flag parser", main._form_flag("1") and main._form_flag("true") and not main._form_flag(""))
    print("computer intent tests passed")


if __name__ == "__main__":
    main_check()
