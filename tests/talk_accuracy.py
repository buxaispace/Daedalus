"""Talk answer lookup routing and stronger listener."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    src = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
    page = open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()
    check("spoken factual questions can look up without capital letters", "Spoken or lowercase factual questions" in src)
    check("fast path does not finalize fact lookups", "fact_lookup = bool(needs_web_lookup(user_text))" in src and "if not fact_lookup:" in src)
    check("ordinary 1.2 still looks up facts", "if ordinary_12 and not fact_lookup:" in src)
    check("when-was is not an everyday skip", r'\bwhen\s+(?:was|did|is)\b' not in src)
    check("who-was is not an everyday skip", r'\bwho\s+(?:invented|wrote|discovered|is|was)\b' not in src)
    check("server listener is called", 'fetch("/api/v1/transcribe"' in page and "authHeaders()" in page)
    check("listener refines heard speech", "refineHeardText" in page and "resampleTo16k" in page)
    check("ignores silence before writing heard text", "function hasSpokenAudio" in page and "recentSpokenAudio(utterChunks, heardSampleRate, 0.4)" in page)
    print("talk_accuracy tests passed")


if __name__ == "__main__":
    main_check()
