"""Busy 1.2 retry, PDF upload errors, reply leaks, and the owner-facing error log."""
import io
import os
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + ((" — " + detail) if detail else ""))
    print("PASS " + name)


def mini_pdf(text, compress=False):
    stream = ("BT (" + text + ") Tj ET").encode("latin-1")
    if compress:
        stream = zlib.compress(stream)
    return b"%PDF-1.4\n1 0 obj<<>>stream\n" + stream + b"\nendstream\nendobj\n%%EOF\n"


def main_check():
    check("busy status is the retry line", main.BUSY_STATUS == "busy, retrying…")
    check("busy failure stays readable", "try again" in main.BUSY_MESSAGE)
    check("an empty reply is not blank", main.EMPTY_REPLY_MESSAGE.strip() != "" and "try again" in main.EMPTY_REPLY_MESSAGE)

    kind, msg = main.describe_pdf_upload("note.pdf", "application/pdf", b"%PDF" + b"x" * 40, limit=8)
    check("oversized pdf says too large", kind == "too_large" and "too large" in msg.lower() and "20 MB" in msg, msg)
    kind, msg = main.describe_pdf_upload("note.pdf", "application/pdf", b"not a pdf")
    check("a damaged pdf says unreadable", kind == "unreadable" and "couldn't be read" in msg, msg)
    kind, msg = main.describe_pdf_upload("note.pdf", "application/pdf", b"%PDF-1.4\n/Encrypt 2 0 R\n")
    check("an encrypted pdf says unsupported", kind == "unsupported" and "isn't supported" in msg, msg)
    kind, msg = main.describe_pdf_upload("scan.pdf", "application/pdf", b"%PDF-1.4\n/Subtype /Image\n")
    check("an image-only pdf says unsupported", kind == "unsupported" and "isn't supported" in msg, msg)
    ok, text = main.describe_pdf_upload("note.pdf", "application/pdf", mini_pdf("Hello from the PDF."))
    check("a text pdf is readable", ok == "ok" and "Hello from the PDF." in text, text)
    ok, text = main.describe_pdf_upload("note.pdf", "application/pdf", mini_pdf("Hello from the compressed PDF.", compress=True))
    check("a compressed text pdf is readable", ok == "ok" and "Hello from the compressed PDF." in text, text[:200])
    secret = "user secret prompt"
    saved = main._pdf_plain_text
    def boom(_content):
        raise RuntimeError(secret)
    main._pdf_plain_text = boom
    try:
        kind, msg = main.describe_pdf_upload("note.pdf", "application/pdf", b"%PDF-1.4\n")
    finally:
        main._pdf_plain_text = saved
    check("a pdf server error is readable", kind == "server" and "server" in msg.lower() and secret not in msg, msg)

    tool_only = main.sanitize_response('<tool_call>{"name":"search"}</tool_call>')
    check("a tool-only reply is removed", tool_only == "", tool_only)
    unclosed = main.sanitize_response("<tool_call>\nsearch\n\nThe period is 90 minutes.")
    check("an unclosed tool call does not hide the answer", "tool_call" not in unclosed and "90 minutes" in unclosed, unclosed)
    planned = main.sanitize_response("The user wants a summary.\nI'll call the tool.\nThe period is 90 minutes.")
    check("planning lines leave the reply", "The user wants" not in planned and "I'll call" not in planned and "90 minutes" in planned, planned)
    marked = main.sanitize_response("Answer here. <!--DAEDALUS_CTX_START-->secret note<!--DAEDALUS_CTX_END--> Done.")
    check("internal markers leave the reply", "DAEDALUS_CTX" not in marked and "secret note" not in marked and "Answer here" in marked and "Done" in marked, marked)
    fenced = main.sanitize_response("See this.\n```\n<tool_call>keep</tool_call>\n```\nDone.")
    check("a tool tag inside a code fence stays", "<tool_call>keep</tool_call>" in fenced and "Done." in fenced, fenced)
    tutorial = main.sanitize_response("We need to integrate both sides to find the period.")
    check("tutorial prose stays", "integrate both sides" in tutorial, tutorial)
    shown = main.visible_reply("<tool_call>only</tool_call>")
    check("a stripped reply becomes a readable line", shown == main.EMPTY_REPLY_MESSAGE, shown)

    calls = []
    saved_or = main.call_openrouter

    def fake(msgs, temp, mt, eff, model=None, ignore_cooldown=False, timeout_s=None):
        calls.append((model, ignore_cooldown, timeout_s))
        if model == main.OPENROUTER_MODEL_12_FALLBACK:
            return "from the fallback"
        return None

    main.call_openrouter = fake
    try:
        out = main.retry_free_12_once([{"role": "user", "content": "ping"}], 0.2, 64, "low")
        check("a short retry uses the fallback answer", out == "from the fallback", out)
        check("the retry ignores cooldown and stays short", calls and calls[0][1] is True and calls[0][2] == 8.0, str(calls))
        calls.clear()
        main.call_openrouter = lambda *a, **k: None
        try:
            main.retry_free_12_once([{"role": "user", "content": "ping"}], 0.2, 64, "low")
            raise SystemExit("FAIL both-still-busy should raise")
        except main.DaedalusBusy as exc:
            check("a failed retry uses the busy message", str(exc) == main.BUSY_MESSAGE)
    finally:
        main.call_openrouter = saved_or

    buf = io.StringIO()
    saved_out = sys.stdout
    sys.stdout = buf
    try:
        main.log_user_facing_error("/chat", "busy", "daedalus-1.2")
    finally:
        sys.stdout = saved_out
    line = buf.getvalue().strip()
    check("the error log names the route", '"route":"/chat"' in line, line)
    check("the error log names the error", '"error":"busy"' in line, line)
    check("the error log names the model", '"model":"daedalus-1.2"' in line, line)
    check("the error log has a timestamp", '"ts":"' in line and line.startswith("[user-error] "), line)
    check("the error log has no prompt", secret not in line and "ping" not in line, line)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    page = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    check("the client asks for the busy status", "/chat/status?conversation_id=" in page)
    check("a phone still shows the status line", "#status { display: block; flex: 1 0 100%;" in page)
    check("pdf uploads can be chosen", 'accept="image/*,.pdf,application/pdf,' in page)
    check("a preview shows that it is loading", "artifact-modal.loading" in page and "loading…" in page)


if __name__ == "__main__":
    main_check()
    print("ALL PASS")
