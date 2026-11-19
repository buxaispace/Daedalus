"""How finished replies are shown: tables stay tables, sandbox results stay visible."""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-presentation"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)

import main
import run5


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    table = "\n".join([
        "| File | Project | Owner | Version |",
        "| --- | --- | --- | --- |",
        "| north.md | Northglass | Tess | 2.8.1 |",
        "| south.md | Southglass | Uma | 1.4.0 |",
    ])
    shown = main.visible_reply(table)
    check("a comparison table is not rewritten into bullets", "| north.md |" in shown and "Northglass" in shown and "·" not in shown and "•" not in shown, shown)
    check("table headers survive", "Owner" in shown and "Version" in shown, shown)

    formula = main.visible_reply(r"Every bloop is a razzie: \( B \subseteq R \).")
    check("a subset symbol is not spelled out", "⊆" in formula and "subseteq" not in formula, formula)
    stutter = "Let L =  Let L = (r1)."
    kept = main.visible_reply("The conclusion does not follow.\n\n" + stutter)
    check("a repeated phrase is not multiplied by cleanup", kept.count("Let L") == 2, kept)

    block = run5.format_ran_code_block("python", "print(68.85)", {"ok": True, "stdout": "Grand total: $68.85", "stderr": "", "images": []})
    check("a real run keeps the code and a separate result", "<!--RAN_OUTPUT-->" in block and "Grand total: $68.85" in block and "Ran **python** (ok)" in block and "```text" not in block, block)
    failed = run5.format_ran_code_block("python", "raise SystemExit(1)", {"ok": False, "stdout": "", "stderr": "error", "images": []})
    check("a failed run is marked as an error", "<!--RAN_STATUS:error-->" in failed and "Ran **python** (error)" in failed, failed)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    check("the page renders tables and lifts sandbox results", 'src="/static/present.js"' in page and "renderMarkdownTables" in page and "presentRanBlock" in page and "ran-result" in page)
    check("markdown lists and quotes are rendered", 'class="md-li"' in page and 'class="md-quote"' in page)
    check("ordered lists keep numbers", "counter(mdol)" in page and "counter-increment: mdol" in page)
    check("latex environments are stripped", r"\\begin\{[a-zA-Z*]+\}" in page)
    node = subprocess.run(["node", os.path.join(root, "tests", "present.cjs")], cwd=root, capture_output=True, text=True)
    check("presentation script cases", node.returncode == 0, (node.stdout + node.stderr)[-500:])


if __name__ == "__main__":
    main_check()
    print("all presentation checks passed")
