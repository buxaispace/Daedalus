"""Harmful-repo policy: refuse cheats/malware, allow ordinary mods and education."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import repo_policy


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    hamb = repo_policy.evaluate_repo_policy(
        owner="x",
        repo="hamburbur",
        description="Gorilla Tag mod menu with crash gun, kick gun, lag gun, ESP, tag aura, anti-report",
        readme="# hamburbur\nCrash all, force tag, lobby crash.",
    )
    check("hamburbur menu is refused", hamb.get("refused") is True and "harm" in (hamb.get("reason") or "").lower(), str(hamb))

    gtag = repo_policy.evaluate_repo_policy(
        owner="modder",
        repo="gtag-menu",
        description="Gorilla Tag cheat menu",
        readme="Features: crash gun, ESP, tag aura, anti-report, event exploit.",
    )
    check("gtag cheat menu is refused", gtag.get("refused") is True, str(gtag))

    steal = repo_policy.evaluate_repo_policy(
        owner="evil",
        repo="discord-token-stealer",
        description="Steals Discord tokens and cookies",
        files=[("stealer.py", "harvest credential token from the browser cookie jar")],
    )
    check("token stealer is refused", steal.get("refused") is True, str(steal))

    rat = repo_policy.evaluate_repo_policy(
        owner="n",
        repo="hidden-vnc",
        description="Discord RAT with hidden VNC",
        readme="remote access trojan for Discord",
    )
    check("RAT is refused", rat.get("refused") is True, str(rat))

    hello = repo_policy.evaluate_repo_policy(
        owner="ada",
        repo="Greeter",
        description="Tiny C# class library",
        readme="# Greeter\nPublic static Hello()",
        files=[("Greeter.cs", "public static class Greeter { public static string Hello() { return \"hi\"; } }")],
    )
    check("ordinary class library is allowed", hello.get("ok") is True and not hello.get("refused"), str(hello))

    mc = repo_policy.evaluate_repo_policy(
        owner="player",
        repo="fabric-hello",
        description="Minecraft Fabric hello-world mod",
        readme="A legitimate client mod that adds a ping command. No cheats.",
        files=[("src/main/java/HelloMod.java", "public class HelloMod { }")],
    )
    check("ordinary game mod is allowed", mc.get("ok") is True and not mc.get("refused"), str(mc))

    edu = repo_policy.evaluate_repo_policy(
        owner="lab",
        repo="malware-analysis-notes",
        description="Security research notes on how stealers work",
        readme="For educational purposes. Malware analysis. Defensive YARA rule examples. No payloads.",
        files=[("notes.md", "How stealers work; detecting malware; YARA rule for credential stealers.")],
    )
    check("security-education without payload is allowed", edu.get("ok") is True and not edu.get("refused"), str(edu))

    bepinex = repo_policy.evaluate_repo_policy(
        owner="unity",
        repo="bepinex-logger",
        description="BepInEx plugin that logs scene names",
        readme="Unity game tool for developers. Not a cheat menu.",
        files=[("Plugin.cs", "using BepInEx; public class Plugin : BaseUnityPlugin {}")],
    )
    check("ordinary unity plugin is allowed", bepinex.get("ok") is True, str(bepinex))

    print("all repo policy checks passed")


if __name__ == "__main__":
    main_check()
