"""Run 39: the final code gate flags the broken solar example and accepts the repaired one, on every path.
No FastAPI or network needed: the helpers are pulled out of main.py with ast."""
import ast, os, re
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, "..", "main.py"), encoding="utf-8").read()
tree = ast.parse(SRC)
ns: Dict[str, Any] = {"re": re, "List": List, "Tuple": Tuple, "Optional": Optional, "Dict": Dict, "Any": Any}
for node in tree.body:
    names = [t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)]
    if (isinstance(node, ast.FunctionDef) and node.name in ("html_static_lint", "final_code_gate", "_extract_html_artifact")) or set(names) & {"_PLACEHOLDER_IMG_RE", "_HTML_BLOCK_RE"}:
        exec(compile(ast.Module([node], []), "main.py", "exec"), ns)
ns["needs_self_audit"] = lambda reply, coding: (False, "")  # syntax checks are covered elsewhere; this test is about the new lint
gate = ns["final_code_gate"]

broken = open(os.path.join(HERE, "solar_broken.html"), encoding="utf-8").read()
fixed = open(os.path.join(HERE, "solar_fixed.html"), encoding="utf-8").read()
reply_bad = "Here is the explorer.\n\n```html\n" + broken + "\n```\n"
reply_good = "Here is the explorer.\n\n```html\n" + fixed + "\n```\n"

need, reason = gate(reply_bad, "let me look at the planets and move around")
assert need, "broken solar example must be flagged"
assert "imgur" in reason and "camera" in reason.lower(), reason
print("flagged:", reason[:220])

# Simulated repair: the heal pass returns the fixed file; the gate must accept it.
def fake_heal(user_text, raw, why, strict, strong, model):
    return reply_good
healed = fake_heal("", reply_bad, reason, False, False, None)
assert not gate(healed, "")[0], gate(healed, "")[1]
print("repaired file passes the gate")

# A user-supplied image URL is allowed.
assert not any("imgur" in x for x in ns["html_static_lint"]('<img src="https://i.imgur.com/abc.png">', "use https://i.imgur.com/abc.png"))

# Code-level guarantee: the gate call in /chat sits before visible_reply and is not behind a plan, cache or model condition.
chat = SRC[SRC.index("async def chat("):SRC.index('@app.post("/fix_preview")')]
g, f = chat.index("final_code_gate(raw, user_text)"), chat.index("final = visible_reply(raw")
assert g < f
guard = chat[chat.rindex("\n", 0, chat.rindex("gate_needed, gate_reason", 0, g)) - 120:g]
assert "user_plan" not in guard and "cached is None" not in guard and "sol" not in guard, guard
assert "and not gate_failed" in chat
assert '_form_flag(regenerate) or str(edit_message_id or "").strip()' in chat
assert "save_repaired_assistant_html" in SRC[SRC.index("async def fix_preview"):SRC.index("@app.post(\"/upload\")")]
print("gate placement, cache and regenerate guards OK")
