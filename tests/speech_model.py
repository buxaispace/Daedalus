"""Speech model slug, spoken formatting, and plan defaults."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main


def check(name, ok):
    if not ok:
        raise SystemExit("FAIL " + name)
    print("PASS " + name)


def main_check():
    check("speech alias", main.normalize_model_slug("speech") == "daedalus-speech")
    check("voice alias", main.normalize_model_slug("voice") == "daedalus-speech")
    check("full slug", main.normalize_model_slug("daedalus-speech") == "daedalus-speech")
    check("speech stays off the website picker", "daedalus-speech" not in main.PUBLIC_MODEL_SLUGS)
    check("plus allows speech", "daedalus-speech" in main.allowed_models_for_plan("plus"))
    check("premium allows speech", "daedalus-speech" in main.allowed_models_for_plan("premium"))
    got, err = main.enforce_model_access("free", "daedalus-speech")
    check("free blocks speech", err is not None and got == "daedalus-1.0")
    check("plus default stays 1.1", main.default_model_for_plan("plus") == "daedalus-1.1")
    check("premium default stays 1.2", main.default_model_for_plan("premium") == "daedalus-1.2")
    check("dev default stays 1.2", main.default_model_for_plan("dev") == "daedalus-1.2")
    check("pilot default stays sol", main.default_model_for_plan("pilot") == "daedalus-sol")
    check("commander default stays astra", main.default_model_for_plan("commander") == "daedalus-astra")
    check("plus speech version", main.served_version("plus", "speech") == "speech")
    check("premium speech version", main.served_version("premium", "daedalus-speech") == "speech")
    check("speech is not legacy 1.1", main.is_legacy_11("plus", "daedalus-speech") is False)
    check("speech is not legacy 1.1 on premium", main.is_legacy_11("premium", "daedalus-speech") is False)
    check("speech brand", main.served_brand("speech") == "Daedalus Speech")
    check("required plan is plus", main.MODEL_REQUIRED_PLAN["daedalus-speech"] == "plus")
    stars = main.format_speech_reply("Go **left** past the *red* tree.")
    check("strips markdown asterisks", "*" not in stars and "left" in stars and "red" in stars)
    leftover = main.format_speech_reply("Turn * around ** now.")
    check("strips leftover asterisks", "*" not in leftover)
    check("drops repeated sentences", main.format_speech_reply("Hello there. Hello there.") == "Hello there.")
    doubled = main.format_speech_reply("Go left now. Go left now.")
    check("drops a repeated spoken line", doubled == "Go left now.")
    check("strips reply labels", not main.format_speech_reply("Answer: keep moving forward.").lower().startswith("answer"))
    check("speech prompt forbids asterisks", "asterisk" in main.SPEECH_SYSTEM_PROMPT.lower())
    check("speech vision has no forensic write-up", "Forensic" not in main.SPEECH_VISION_PROMPT and "SEARCH_" not in main.SPEECH_VISION_PROMPT)
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read()
    check("chat hooks the speech path", "served_version(user_plan, model) == \"speech\"" in src)
    check("upload image hooks the speech path", "finish_speech_turn" in src and "What you can see right now:" in src)
    poem = main.format_speech_reply("Here's a few quick lines of poetry. Roses are red.")
    check("strips poetry announcer", poem == "Roses are red.")
    joke = main.format_speech_reply("Sure, I'll tell you a joke. Why did the chicken cross the road?")
    check("strips a joke announcer", joke == "Why did the chicken cross the road?")
    story = main.format_speech_reply("Let me tell you a short story. Once there was a quiet river.")
    check("strips a story announcer", story == "Once there was a quiet river.")
    kept = main.format_speech_reply("Here's the red tree on your left.")
    check("keeps a real here's answer", kept == "Here's the red tree on your left.")
    check("speech prompt says just do the task", "just do the requested task" in main.SPEECH_SYSTEM_PROMPT.lower())
    check("speech prompt forbids announcer intros", "never introduce" in main.SPEECH_SYSTEM_PROMPT.lower())
    check("speech max tokens allows longer spoken tasks", main.SPEECH_MAX_TOKENS == 640)
    print("speech model tests passed")


if __name__ == "__main__":
    main_check()
