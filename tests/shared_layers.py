"""Shared layers: tool pipeline, sanitizer, grounding, status, titles, export."""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-shared-layers"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)

import main
import run5


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


class _Msg:
    def __init__(self, role, content):
        self.role = role
        self.content = content


def main_check():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    src = open(os.path.join(root, "main.py"), encoding="utf-8").read()
    r5 = open(os.path.join(root, "run5.py"), encoding="utf-8").read()
    r4 = open(os.path.join(root, "run4.py"), encoding="utf-8").read()

    hf = '{"tool":"hf_fs","arguments":{"repo_id":"buxaispace/Daedalus","path":"main.py"}}'
    calls, rest = run5.extract_text_tool_calls("Looking now.\n" + hf + "\nDone.")
    check("unknown hf_fs maps to github_get_file", calls and calls[0]["name"] == "github_get_file" and calls[0].get("mapped") and calls[0]["arguments"].get("owner") == "buxaispace" and calls[0]["arguments"].get("path") == "main.py", str(calls))
    check("hf_fs JSON is stripped from remainder", "hf_fs" not in rest and "Looking now" in rest and "Done." in rest, rest)

    unknown = '{"tool":"no_such_gadget","arguments":{"foo":1}}'
    calls, rest = run5.extract_text_tool_calls("Hi.\n" + unknown + "\nBye.")
    check("unmapped tool is still extracted", calls and calls[0]["name"] == "no_such_gadget" and not calls[0].get("mapped"), str(calls))
    check("unmapped tool JSON is dropped from user text", "no_such_gadget" not in rest and "Hi." in rest and "Bye." in rest, rest)

    fn = 'github_list_files({"owner":"ada","repo":"demo"})'
    calls, rest = run5.extract_text_tool_calls("Files:\n" + fn + "\nThanks.")
    check("function-call syntax is parsed", calls and calls[0]["name"] == "github_list_files" and calls[0]["arguments"].get("owner") == "ada", str(calls))
    check("function-call syntax is stripped", "github_list_files" not in rest and "Thanks." in rest, rest)

    xml = '<tool_call>{"name":"run_python","arguments":{"code":"print(1)"}}</tool_call>'
    calls, rest = run5.extract_text_tool_calls(xml)
    check("xml-ish tool tags are parsed", calls and calls[0]["name"] == "run_python", str(calls))

    shown = main.sanitize_response("The repo has three files.\n" + hf)
    check("sanitizer strips invented tool JSON", "hf_fs" not in shown and "The repo has three files" in shown, shown)
    partial = main.sanitize_response('Hello\n{"tool": "hf_fs", "arguments": {"repo_id":', streaming=True)
    check("streaming sanitizer hides partial tool JSON", "hf_fs" not in partial and "Hello" in partial, partial)
    leaked = main.sanitize_response("TOOL RESULTS (already executed; never repeat)\nVisible answer.")
    check("sanitizer drops internal tool-result lines", "TOOL RESULTS" not in leaked and "Visible answer" in leaked, leaked)

    unknown_run = asyncio.run(run5.execute_named_tool(None, None, "no_such_gadget", {"foo": 1}, "free"))
    check("unmapped tool is not invented", unknown_run.get("unknown") and "does not exist" in (unknown_run.get("out") or ""), str(unknown_run))

    check("central pipeline is the follow loop", callable(run5.run_tool_pipeline) and run5.run_tool_pipeline.__name__ == "run_tool_pipeline")
    check("chat route uses the central pipeline", "run5.run_tool_pipeline" in src)
    check("upload route uses the central pipeline", src.count("run5.run_tool_pipeline") >= 2)

    note = run5.honest_failure("github_missing")
    check("github missing is honest", "not connected" in note.lower() and "do not invent" in note.lower(), note)
    fail = run5.honest_failure("github_failed")
    check("github failed is honest", "could not be retrieved" in fail.lower() or "failed" in fail.lower(), fail)
    check("web empty note is honest", "do not invent" in run5.honest_failure("web").lower() and "you can search the web" in run5.honest_failure("web").lower())
    check("sandbox empty note is honest", "was not run" in run5.honest_failure("sandbox").lower())
    check("research empty note is honest", "no sources" in run5.honest_failure("research").lower())
    check("upload empty note is honest", "could not be read" in run5.honest_failure("upload").lower())
    check("empty_live_note delegates to honest_failure", main.empty_live_note("crypto") == run5.honest_failure("crypto"))
    tools = main.github_read_tools_for("review buxaispace/Daedalus without changing anything")
    check("named-repo review fetches files not only repos", "github_list_files" in tools and "github_list_repos" not in tools, str(tools))

    check("status helper collapses guessed labels", main.normalize_chat_status("Searching…") == main.THINKING_STATUS and main.normalize_chat_status("Reading…") == main.THINKING_STATUS and main.normalize_chat_status("Running tests…") == main.THINKING_STATUS and main.normalize_chat_status("Analyzing…") == main.THINKING_STATUS)
    check("busy stays a real event", main.normalize_chat_status(main.BUSY_STATUS) == main.BUSY_STATUS)
    check("empty status is idle", main.normalize_chat_status("") == "")
    main.chat_status_set(4242, "Searching the web…")
    check("chat_status_set never stores Searching", main.chat_status_get(4242) == main.THINKING_STATUS, main.chat_status_get(4242))
    main.chat_status_set(4242, "")
    check("chat does not hardcode Searching", 'chat_status_set(conv.id, "Searching…")' not in src and 'chat_status_set(conv_id, "Searching…")' not in r4)
    check("run4 does not publish Reading as live status", 'chat_status_set(conv_id, "Reading…")' not in r4)
    check("chat does not publish Running tests", "Running tests" not in src)
    check("client maps guessed labels to Thinking", "visibleLiveStatus" in page and "LIVE_STATUS" in page)
    check("client does not guess a title from the first message", "activeItem.textContent = text.replace" not in page)
    check("client strips tool JSON from streamed partials", "stripToolJsonClient" in page)

    check("default title sentinel", main.conversation_title_is_default("New chat") and main.conversation_title_is_default("Temporary chat") and not main.conversation_title_is_default("Repo review"))
    titled = main.format_conversation_title("review the maze", "The maze generator in main.py is unused")
    check("title uses the whole first exchange", "maze" in titled.lower(), titled)
    tool_title = main.format_conversation_title('{"tool":"hf_fs","arguments":{"repo_id":"x"}} review files', "README is present")
    check("titles never keep tool JSON", "hf_fs" not in tool_title and "tool" not in tool_title.lower(), tool_title)

    md = main.conversation_markdown("Orbit chat", [_Msg("user", "hi"), _Msg("assistant", hf + "\nThe period is 90 minutes.")])
    check("export speakers are User and Daedalus", "## User" in md and "## Daedalus" in md and "## You" not in md, md)
    check("export strips tool JSON from assistant bodies", "hf_fs" not in md and "90 minutes" in md, md)
    check("export role helper is shared", main.export_role_label("user") == "User" and main.export_role_label("assistant") == "Daedalus")

    pdf = main.conversation_pdf_bytes("Title", [_Msg("assistant", "```python\n    indent = 1\nprint(indent)\n```")])
    check("pdf is valid", pdf.startswith(b"%PDF") and b"%%EOF" in pdf)
    check("pdf keeps code indent", b"    indent = 1" in pdf, pdf[pdf.find(b"stream"):pdf.find(b"endstream")][:400])
    check("pdf keeps backticks", b"```python" in pdf, pdf[pdf.find(b"stream"):pdf.find(b"endstream")][:200])
    win = main._pdf_winansi("Hello \U0001F600 world")
    check("pdf strips emoji instead of question marks", "Hello" in win and "world" in win and "?" not in win, win)

    main.chat_partial_set(7, "The orbital period is\n" + hf)
    check("streamed partials go through the sanitizer", main.chat_partial_get(7) == "The orbital period is" or "hf_fs" not in main.chat_partial_get(7), main.chat_partial_get(7))
    main.chat_partial_set(7, "")

    check("grounding is one shared string", "TOOL_GROUNDING" in r5 and "never invent files" in run5.TOOL_GROUNDING.lower())
    print("shared_layers tests passed")


if __name__ == "__main__":
    try:
        main_check()
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
