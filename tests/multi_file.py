"""Multi-file uploads and named coding downloads. No FastAPI or network needed."""
import ast
import os
import re
import sys
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MAIN = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
HTML = open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()

tree = ast.parse(MAIN)
ns: Dict[str, Any] = {"Optional": Optional, "Dict": Dict, "List": List, "Any": Any}
for node in tree.body:
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id in {
                "MAX_COMBINED_UPLOAD_CTX",
                "UPLOAD_LATEST_TURN_CHARS",
                "UPLOAD_FILE_TURN_CHARS",
                "UPLOAD_FILE_TURN_MIN_CHARS",
                "ZIP_EXTRACT_MAX_FILES",
                "ZIP_EXTRACT_MAX_CHARS",
                "ZIP_EXTRACT_PER_FILE_CHARS",
                "SUPPORTED_CODE_EXTENSIONS",
            }:
                exec(compile(ast.Module([node], []), "main.py", "exec"), ns)
    if isinstance(node, ast.FunctionDef) and node.name in (
        "_normalize_upload_files",
        "_upload_visible_bubble",
        "_join_upload_ctxs",
        "assemble_upload_context",
    ):
        exec(compile(ast.Module([node], []), "main.py", "exec"), ns)

assemble = ns["assemble_upload_context"]
visible = ns["_upload_visible_bubble"]
normalize = ns["_normalize_upload_files"]


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def pdf_item(name="doc.pdf", payload="PDF text here", caption=None):
    return {
        "fname": name,
        "content": b"%PDF",
        "visible_label": f"[File] {name}",
        "ctx_body": f"### Uploaded PDF: `{name}`\n{payload}",
        "default_request": "Read this PDF and answer from it.",
        "code_payload": None,
        "search_vectors": [payload],
        "upload_empty": False,
        "live_share": False,
        "thumb_line": "",
        "trace": [f"Ingested PDF ({name})"],
    }


def code_item(name="app.py", payload="print('hi')"):
    return {
        "fname": name,
        "content": payload.encode(),
        "visible_label": f"[File] {name}",
        "ctx_body": payload,
        "default_request": "Analyze, debug, and optimize this code.",
        "code_payload": payload,
        "search_vectors": [],
        "upload_empty": False,
        "live_share": False,
        "thumb_line": "",
        "trace": [f"Ingested Code ({name})"],
    }


def text_item(name="notes.txt", payload="", empty=False):
    body = payload
    return {
        "fname": name,
        "content": body.encode(),
        "visible_label": f"[File] {name}",
        "ctx_body": f"### Uploaded File: `{name}`\n```\n{body}\n```",
        "default_request": "Analyze this file.",
        "code_payload": None,
        "search_vectors": [],
        "upload_empty": empty or not body.strip(),
        "live_share": False,
        "thumb_line": "",
        "trace": [f"Ingested Text ({name})"],
    }


# Single-file stored message matches the previous /upload shape.
item = pdf_item()
stored, code_payload, search_vectors, upload_empty, fname, content, trace = assemble([item], None)
check("single pdf name", fname == "doc.pdf")
check("single pdf no code", code_payload is None)
check("single pdf request default", "Request: Read this PDF and answer from it." in stored)
check("single pdf visible", stored.startswith("[File] doc.pdf\n<!--DAEDALUS_CTX_START-->"))
check("single pdf ctx", "### Uploaded PDF: `doc.pdf`\nPDF text here" in stored)
check("single pdf search", search_vectors == ["PDF text here"])
check("single pdf not empty", upload_empty is False)

stored_c, _, _, _, _, _, _ = assemble([item], "Summarize this")
check("single pdf caption visible", stored_c.startswith("[File] doc.pdf\nSummarize this\n<!--DAEDALUS_CTX_START-->"))
check("single pdf caption request", "Request: Summarize this" in stored_c)

code = code_item()
stored_code, code_payload, _, _, fname, _, _ = assemble([code], None)
check("single code payload", code_payload == "print('hi')")
check("single code ctx raw", "<!--DAEDALUS_CTX_START-->\nprint('hi')\nRequest: Analyze, debug, and optimize this code." in stored_code)

# Multi-file combine
a = code_item("src/app.py", "print(1)")
b = code_item("src/util.py", "print(2)")
stored_m, code_m, _, empty_m, fname_m, _, trace_m = assemble([a, b], "Review both")
check("multi names joined", fname_m == "src/app.py, src/util.py")
check("multi visible lists both", "[File] src/app.py" in stored_m and "[File] src/util.py" in stored_m)
check("multi caption once", stored_m.count("Review both") == 2)  # visible + Request
check("multi request", "Request: Review both" in stored_m)
check("multi code joined", code_m == "print(1)\n\nprint(2)")
check("multi not empty", empty_m is False)
check("multi trace notes count", "Attached 2 files" in trace_m)
check("multi default without caption", "Request: Analyze these files." in assemble([a, b], None)[0])

empty_a = text_item("a.txt", "", empty=True)
empty_b = text_item("b.txt", "", empty=True)
_, _, _, empty_both, _, _, _ = assemble([empty_a, empty_b], None)
check("all empty text is empty", empty_both is True)
_, _, _, empty_mixed, _, _, _ = assemble([empty_a, code], None)
check("mixed empty not empty", empty_mixed is False)

check("normalize list", normalize([1, None, 2]) == [1, 2])
check("normalize single", normalize("x") == ["x"])
check("normalize none", normalize(None) == [])

# Live share visible label
live = {"live_share": True, "visible_label": "Shared screen", "fname": "screen.jpg"}
check("live no caption", visible(live, None) == "Shared screen")
check("live caption", visible(live, "What is this?") == "What is this?")

# Source guards
check("upload accepts a list", "file: List[UploadFile] = File(...)" in MAIN)
check("upload cap", "MAX_UPLOAD_FILES = 10" in MAIN)
check("helpers present", "def assemble_upload_context(" in MAIN and "async def ingest_uploaded_attachment(" in MAIN)
check("transcribe still one file", "max_files=1" in MAIN)
check("stem allows multi file", "more than one file" in MAIN and "```python src/app.py" in MAIN)
upload = MAIN[MAIN.index("async def finish_ingested_upload_turn"):MAIN.index("# Audio stays on the authenticated server path")]
check("speech early return only for one file", "if len(ingested) == 1 and ingested[0].get(\"speech\")" in upload)
check("no leftover single file.read", "await file.read" not in upload)

check("picker is multiple", 'id="file-input" multiple accept="' in HTML)
check("composer uses selectedFiles", "selectedFiles = []" in HTML and "function attachSelectedFiles" in HTML)
check("named fence parser", "function parseFenceHeader" in HTML)
check("zip download", "downloadCodeProject" in HTML and "Download all (.zip)" in HTML)
check("no selectedFile leftover", "selectedFile" not in HTML.replace("selectedFiles", ""))
print("all multi-file checks passed")

# --- upload contents: zip scan + shared ctx + history caps ---
import io
import zipfile

need_assigns = {
    "SUPPORTED_CODE_EXTENSIONS",
    "UPLOAD_LATEST_TURN_CHARS",
    "UPLOAD_FILE_TURN_CHARS",
    "UPLOAD_FILE_TURN_MIN_CHARS",
    "MAX_COMBINED_UPLOAD_CTX",
    "ZIP_EXTRACT_MAX_FILES",
    "ZIP_EXTRACT_MAX_CHARS",
    "ZIP_EXTRACT_PER_FILE_CHARS",
    "ZIP_SCAN_MAX_ENTRIES",
    "ZIP_SCAN_MAX_UNCOMPRESSED",
    "ZIP_FILE_MAX_BYTES",
    "IMAGE_EXTENSIONS",
    "VIDEO_EXTENSIONS",
}
ns.update({"os": os, "io": io, "zipfile": zipfile, "re": re})
ns["_office_plain_text"] = lambda filename, content: None
sys.path.insert(0, ROOT)
import dll_inspect as _dll_inspect
ns["dll_inspect"] = _dll_inspect
for node in tree.body:
    if isinstance(node, ast.Assign):
        for t in node.targets:
            if isinstance(t, ast.Name) and t.id in need_assigns:
                exec(compile(ast.Module([node], []), "main.py", "exec"), ns)
    if isinstance(node, ast.FunctionDef) and node.name in (
        "_join_upload_ctxs",
        "_safe_zip_path",
        "unpack_uploaded_zip",
        "extract_text_from_uploaded_file",
        "_user_turn_has_file_ctx",
    ):
        exec(compile(ast.Module([node], []), "main.py", "exec"), ns)

extract = ns["extract_text_from_uploaded_file"]
join_ctxs = ns["_join_upload_ctxs"]
has_file_ctx = ns["_user_turn_has_file_ctx"]

def make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries:
            zf.writestr(name, data)
    return buf.getvalue()

leading = [(f"Assets/tex_{i:02d}.png", b"\x89PNG\r\n" + bytes([i]) * 40) for i in range(30)]
leading += [("bin/Native.dll", b"MZ\x00\x00this is a fake dll" + b"\x00" * 20)]
leading += [
    ("DaedalusTerminal/UI/Panel.uxml", "<ui:UXML><ui:Button text=\"Talk\" /></ui:UXML>"),
    ("DaedalusTerminal/Plugin.cs", "public class Plugin { void Start() {} }"),
    ("__MACOSX/._notes.md", "resource-fork junk"),
]
text = extract("Daedalus-Terminal-2.8.1-Source.zip", make_zip(leading))
check("zip finds later source after binaries", text is not None and "public class Plugin" in text)
check("zip finds uxml ui", "<ui:Button text=\"Talk\" />" in text)
check("zip names the archive", "### Uploaded Archive: `Daedalus-Terminal-2.8.1-Source.zip`" in text)
check("zip skips macosx junk", "resource-fork junk" not in text)
check("zip does not dump png bytes", "\x89PNG" not in text)

empty = extract("only-binaries.zip", make_zip([(f"img_{i}.png", b"\x89PNG" + b"\x00" * 10) for i in range(8)]))
check("binary-only zip inventories skipped images", empty is not None and "img_0.png" in empty and "skipped" in empty.lower())
check("binary-only zip does not dump png bytes", empty is not None and "\x89PNG" not in empty)

md = extract("Daedalus-Terminal-handoff.md", b"# Handoff\nRestyle the tablet UI to match Daedalus.\n")
check("markdown extracts", md is not None and "Restyle the tablet UI to match Daedalus." in md)

zip_body = text
md_body = md
stored_pair, _, _, _, names, _, _ = assemble(
    [
        {"fname": "Daedalus-Terminal-2.8.1-Source.zip", "content": b"zip", "visible_label": "[File] Daedalus-Terminal-2.8.1-Source.zip", "ctx_body": zip_body, "default_request": "Analyze, debug, and optimize this code.", "code_payload": zip_body, "search_vectors": [], "upload_empty": False, "live_share": False, "thumb_line": "", "trace": []},
        {"fname": "Daedalus-Terminal-handoff.md", "content": b"md", "visible_label": "[File] Daedalus-Terminal-handoff.md", "ctx_body": md_body, "default_request": "Analyze this file.", "code_payload": md_body, "search_vectors": [], "upload_empty": False, "live_share": False, "thumb_line": "", "trace": []},
    ],
    "Redesign the UI from the handoff",
)
check("pair lists both names", "Daedalus-Terminal-2.8.1-Source.zip" in names and "Daedalus-Terminal-handoff.md" in names)
check("pair keeps zip source", "public class Plugin" in stored_pair)
check("pair keeps handoff", "Restyle the tablet UI to match Daedalus." in stored_pair)
check("pair stored shorter than latest cap", len(stored_pair) < ns["UPLOAD_LATEST_TURN_CHARS"])

big_a = "AAA-UNIQUE-TOKEN " + ("A" * 80000)
big_b = "BBB-UNIQUE-TOKEN " + ("B" * 80000)
joined = join_ctxs([{"ctx_body": big_a}, {"ctx_body": big_b}])
check("fair share keeps first file token", "AAA-UNIQUE-TOKEN" in joined)
check("fair share keeps second file token", "BBB-UNIQUE-TOKEN" in joined)
check("fair share stays in combined cap", len(joined) <= ns["MAX_COMBINED_UPLOAD_CTX"] + 200)

check("file ctx helper sees archive", has_file_ctx("### Uploaded Archive: `x.zip`\nExtracted 1"))
check("file ctx helper sees file heading", has_file_ctx("### File: `src/app.py`\n```py"))
check("file ctx helper ignores chat", has_file_ctx("hello there") is False)

check("latest turn cap covers a zip plus notes", ns["UPLOAD_LATEST_TURN_CHARS"] >= 100000)
check("no first-25 zip scan", "infolist()[:25]" not in MAIN)
check("failed zip note", "No readable text or source files could be extracted from this zip" in MAIN)
check("history keeps current upload", "if rev_idx == 0:" in MAIN and "UPLOAD_LATEST_TURN_CHARS" in MAIN)
print("all upload-contents checks passed")

# Live progress + upload should survive a dropped DB connection
check("progress helpers", "def chat_progress_set(" in MAIN and "def chat_work_set(" in MAIN and "def _safe_request_capabilities(" in MAIN)
check("status api returns progress", '"progress": chat_progress_get(conversation_id)' in MAIN)
check("upload starts live steps", "chat_work_set(conv.id, \"files\"" in MAIN and "Analyzing your files" in MAIN)
check("upload does not die on caps", "_safe_request_capabilities(db, user, conv)" in MAIN)
check("upload clears live status", "clear_chat_live(conversation_id)" in MAIN)
check("use attached file contents", "Never say you do not have access to an attached file" in MAIN)
check("composer polls upload status", "startStatusPoll();" in HTML.split("async function sendUploadedFile")[1].split("async function sendChatForm")[0])
check("progress bar markup", "function renderTypingProgress" in HTML and "work-progress-fill" in HTML)
print("all progress/resilience checks passed")
