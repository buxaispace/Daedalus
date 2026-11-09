"""Multi-file uploads and named coding downloads. No FastAPI or network needed."""
import ast
import os
import re
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MAIN = open(os.path.join(ROOT, "main.py"), encoding="utf-8").read()
HTML = open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()

tree = ast.parse(MAIN)
ns: Dict[str, Any] = {"Optional": Optional, "Dict": Dict, "List": List, "Any": Any}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in (
        "_normalize_upload_files",
        "_upload_visible_bubble",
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
upload = MAIN[MAIN.index('@app.post("/upload")'):MAIN.index("# Audio stays on the authenticated server path")]
check("speech early return only for one file", "if len(ingested) == 1 and ingested[0].get(\"speech\")" in upload)
check("no leftover single file.read", "await file.read" not in upload)

check("picker is multiple", 'id="file-input" multiple accept="' in HTML)
check("composer uses selectedFiles", "selectedFiles = []" in HTML and "function attachSelectedFiles" in HTML)
check("named fence parser", "function parseFenceHeader" in HTML)
check("zip download", "downloadCodeProject" in HTML and "Download all (.zip)" in HTML)
check("no selectedFile leftover", "selectedFile" not in HTML.replace("selectedFiles", ""))
print("all multi-file checks passed")
