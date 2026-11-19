"""Public /api-docs page. Does not enable FastAPI /docs, /redoc, or /openapi.json."""
from __future__ import annotations

import html
import os
import re
from typing import List, Tuple

from fastapi.responses import HTMLResponse

_DOCS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs", "public-api.md")

_LANG_LABELS = {
    "bash": "curl",
    "http": "HTTP",
    "json": "JSON",
    "python": "Python",
    "javascript": "JavaScript",
    "go": "Go",
    "php": "PHP",
    "ruby": "Ruby",
    "csharp": "C#",
    "java": "Java",
    "rust": "Rust",
    "toml": "TOML",
    "c": "C",
    "cpp": "C++",
    "lua": "Lua",
    "swift": "Swift",
}

_GUIDE_HEADS = {
    "curl": "curl",
    "python (`requests`)": "Python",
    "javascript (`fetch`)": "JavaScript",
    "go": "Go",
    "php": "PHP",
    "ruby": "Ruby",
    "c# (.net)": "C#",
    "java": "Java",
    "rust (`reqwest` + `serde_json`)": "Rust",
    "c (`libcurl` + cjson)": "C",
    "c++ (`cpr` + nlohmann/json)": "C++",
    "lua (luasocket + luasec)": "Lua",
    "luau (roblox `httpservice`)": "Luau",
    "swift (`urlsession` + codable)": "Swift",
}


def load_public_api_markdown() -> str:
    with open(_DOCS_PATH, encoding="utf-8") as fh:
        return fh.read()


def _inline(text: str) -> str:
    text = html.escape(text or "")

    def _code(m):
        return f"<code>{m.group(1)}</code>"

    text = re.sub(r"`([^`]+)`", _code, text)

    def _link(m):
        label, url = m.group(1), m.group(2)
        return f'<a href="{html.escape(url, quote=True)}">{label}</a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link, text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    return text


def _fence_html(lang: str, body: str) -> str:
    label = _LANG_LABELS.get((lang or "").lower(), lang or "text")
    return (
        '<div class="ad-code">'
        f'<div class="ad-code-head"><span>{html.escape(label)}</span></div>'
        f"<pre><code>{html.escape(body.rstrip())}\n</code></pre></div>"
    )


def _table_html(block: List[str]) -> str:
    rows = []
    for line in block:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)
    if len(rows) >= 2 and all(re.match(r"^:?-+:?$", c or "") for c in rows[1]):
        head, body = rows[0], rows[2:]
    else:
        head, body = rows[0], rows[1:]
    html_rows = "<thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr></thead><tbody>"
    html_rows += "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>" for row in body)
    return f'<div class="ad-table"><table>{html_rows}</tbody></table></div>'


def _split_fences(md: str) -> List[Tuple[str, str, str]]:
    """Return list of ('text'|'fence', lang, body)."""
    parts: List[Tuple[str, str, str]] = []
    pos = 0
    for m in re.finditer(r"```([^\n`]*)\n([\s\S]*?)```", md):
        if m.start() > pos:
            parts.append(("text", "", md[pos:m.start()]))
        lang_bits = (m.group(1) or "").strip().split()
        parts.append(("fence", (lang_bits[0].lower() if lang_bits else ""), m.group(2)))
        pos = m.end()
    if pos < len(md):
        parts.append(("text", "", md[pos:]))
    return parts


def _render_text_block(text: str) -> str:
    lines = text.replace("\r\n", "\n").split("\n")
    out: List[str] = []
    para: List[str] = []
    items: List[str] = []
    nums: List[str] = []
    table: List[str] = []
    i = 0

    def flush_para():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    def flush_items():
        if items:
            out.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + "</ul>")
            items.clear()
        if nums:
            out.append("<ol>" + "".join(f"<li>{_inline(x)}</li>" for x in nums) + "</ol>")
            nums.clear()

    def flush_table():
        if table:
            out.append(_table_html(table))
            table.clear()

    while i < len(lines):
        line = lines[i]
        if not line.strip():
            flush_para()
            flush_items()
            flush_table()
            i += 1
            continue
        if re.match(r"^---+$", line.strip()):
            flush_para()
            flush_items()
            flush_table()
            out.append("<hr>")
            i += 1
            continue
        if line.startswith("# "):
            flush_para()
            flush_items()
            flush_table()
            # Shell already prints the page title.
            i += 1
            continue
        if line.startswith("## "):
            flush_para()
            flush_items()
            flush_table()
            title = line[3:].strip()
            hid = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            out.append(f'<h2 id="{html.escape(hid)}">' + _inline(title) + "</h2>")
            i += 1
            continue
        if line.startswith("### "):
            flush_para()
            flush_items()
            flush_table()
            title = line[4:].strip()
            hid = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            out.append(f'<h3 id="{html.escape(hid)}">' + _inline(title) + "</h3>")
            i += 1
            continue
        if line.lstrip().startswith("|"):
            flush_para()
            flush_items()
            table.append(line)
            i += 1
            continue
        if re.match(r"^\s*-\s+", line):
            flush_para()
            flush_table()
            items.append(re.sub(r"^\s*-\s+", "", line))
            i += 1
            continue
        if re.match(r"^\s*\d+\.\s+", line):
            flush_para()
            flush_table()
            nums.append(re.sub(r"^\s*\d+\.\s+", "", line))
            i += 1
            continue
        flush_items()
        flush_table()
        para.append(line.strip())
        i += 1
    flush_para()
    flush_items()
    flush_table()
    return "\n".join(out)


def markdown_to_docs_html(md: str) -> str:
    chunks = _split_fences(md)
    html_parts: List[str] = []
    i = 0
    in_guides = False
    while i < len(chunks):
        kind, lang, body = chunks[i]
        if kind == "fence":
            html_parts.append(_fence_html(lang, body))
            i += 1
            continue
        if "## Implementation guides" in body:
            before, _, after = body.partition("## Implementation guides")
            html_parts.append(_render_text_block(before))
            html_parts.append('<h2 id="implementation-guides">Implementation guides</h2>')
            in_guides = True
            body = after
        if in_guides:
            guide_html, consumed_rest = _render_guides(body, chunks[i + 1 :])
            html_parts.append(guide_html)
            # consumed_rest is remaining chunks after guides (starting at OpenAPI)
            return "".join(html_parts) + consumed_rest
        html_parts.append(_render_text_block(body))
        i += 1
    return "".join(html_parts)


def _render_guides(first_text: str, rest: List[Tuple[str, str, str]]) -> Tuple[str, str]:
    """Turn ### language sections into tabs. Returns (guides_html, leftover_html)."""
    buf = first_text
    leftover_chunks: List[Tuple[str, str, str]] = []
    hit_end = False
    collected: List[Tuple[str, str, str]] = []
    for kind, lang, body in rest:
        if hit_end:
            leftover_chunks.append((kind, lang, body))
            continue
        if kind == "text" and re.search(r"^## ", body, re.M):
            pre, sep, post = re.split(r"(^## )", body, maxsplit=1, flags=re.M)
            buf += pre
            leftover_chunks.append(("text", "", sep + post))
            hit_end = True
            continue
        collected.append((kind, lang, body))
        if kind == "text":
            buf += body
        else:
            buf += f"\n```{lang}\n{body}```\n"

    sections: List[Tuple[str, str]] = []
    current_title = ""
    current_body: List[str] = []

    def flush():
        if current_title:
            sections.append((current_title, "".join(current_body)))

    # Re-parse collected as heading + fences from first_text + collected
    stream: List[Tuple[str, str, str]] = [("text", "", first_text)] + [
        c for c in rest if c not in leftover_chunks
    ]
    # Simpler: walk original rest until leftover
    stream = [("text", "", first_text)]
    for kind, lang, body in rest:
        if leftover_chunks and (kind, lang, body) == leftover_chunks[0]:
            break
        stream.append((kind, lang, body))

    for kind, lang, body in stream:
        if kind == "fence":
            current_body.append(_fence_html(lang, body))
            continue
        pieces = re.split(r"(?=^### )", body, flags=re.M)
        for piece in pieces:
            if not piece.strip():
                continue
            if piece.startswith("### "):
                flush()
                line, _, rest_txt = piece.partition("\n")
                current_title = line[4:].strip()
                current_body = [_render_text_block(rest_txt)] if rest_txt.strip() else []
            else:
                current_body.append(_render_text_block(piece))
    flush()

    tabs = []
    panels = []
    for idx, (title, content) in enumerate(sections):
        key = _GUIDE_HEADS.get(title.lower(), title)
        slug = re.sub(r"[^a-z0-9]+", "-", key.lower()).strip("-")
        on = " is-on" if idx == 0 else ""
        aria = "true" if idx == 0 else "false"
        tabs.append(
            f'<button type="button" class="ad-tab{on}" data-tab="{html.escape(slug)}" aria-selected="{aria}">{html.escape(key)}</button>'
        )
        panels.append(f'<div class="ad-panel{on}" data-panel="{html.escape(slug)}">{content}</div>')
    guides = (
        '<p class="ad-lead-mini">Call the API from a server-side or local client. Browser JavaScript on another origin is blocked (see CORS).</p>'
        '<div class="ad-tabs" role="tablist">' + "".join(tabs) + "</div>"
        + "".join(panels)
    )
    leftover_html = markdown_to_docs_html_simple(leftover_chunks) if leftover_chunks else ""
    return guides, leftover_html


def markdown_to_docs_html_simple(chunks: List[Tuple[str, str, str]]) -> str:
    html_parts: List[str] = []
    for kind, lang, body in chunks:
        if kind == "fence":
            html_parts.append(_fence_html(lang, body))
        else:
            html_parts.append(_render_text_block(body))
    return "".join(html_parts)


_DOCS_EXTRA_CSS = """
@font-face { font-family: "IBM Plex Mono"; font-style: normal; font-weight: 400; font-display: swap; src: url("/static/fonts/ibm-plex-mono-400.woff2") format("woff2"); }
.ad-wrap { max-width: 920px; }
.ad-toc { display:flex; flex-wrap:wrap; gap:8px; margin: 8px 0 28px; }
.ad-toc a { color:#9a9aa6; font-size:0.82rem; border:1px solid rgba(255,255,255,0.12); border-radius:999px; padding:6px 12px; }
.ad-toc a:hover { color:#f4f4f6; border-color:rgba(255,255,255,0.28); text-decoration:none; }
.ad-code { background:#0c0c10; border:1px solid rgba(255,255,255,0.1); border-radius:16px; margin:12px 0 16px; overflow:hidden; }
.ad-code-head { display:flex; justify-content:space-between; padding:8px 14px; color:#8e8e98; font-size:0.75rem; border-bottom:1px solid rgba(255,255,255,0.08); letter-spacing:0.08em; text-transform:uppercase; }
.ad-code pre { margin:0; padding:14px 16px; overflow-x:auto; font-family:"IBM Plex Mono",ui-monospace,Menlo,monospace; font-size:0.8rem; line-height:1.55; color:#e4e4ea; scrollbar-width:thin; }
.ad-code code { font-family:inherit; }
.ad-tabs { display:flex; flex-wrap:wrap; gap:6px; margin: 8px 0 14px; }
.ad-tab { background:#111116; color:#c9c9d3; border:1px solid rgba(255,255,255,0.1); border-radius:999px; padding:7px 12px; font:inherit; font-size:0.82rem; cursor:pointer; }
.ad-tab:hover { border-color:rgba(255,255,255,0.28); }
.ad-tab.is-on { background:#ececf1; color:#0a0a0c; border-color:#ececf1; }
.ad-tab:focus-visible { outline:2px solid #fff; outline-offset:2px; }
.ad-panel { display:none; }
.ad-panel.is-on { display:block; }
.ad-lead-mini { color:#9a9aa6; font-size:0.92rem; margin-bottom:10px; }
.ad-table { overflow-x:auto; margin:12px 0 16px; border-radius:12px; border:1px solid rgba(255,255,255,0.1); }
.ad-table table { margin:0; border-radius:12px; }
hr { border:0; border-top:1px solid rgba(255,255,255,0.12); margin:28px 0; }
h2 { margin-top:2.1rem; }
h3 { margin-top:1.4rem; color:#ececf1; }
code { background:#16161c; padding:1px 6px; border-radius:8px; font-size:0.86em; }
"""

_DOCS_SCRIPT = """<script>
(function(){
  var tabs = document.querySelectorAll('.ad-tab');
  tabs.forEach(function(btn){
    btn.addEventListener('click', function(){
      var id = btn.getAttribute('data-tab');
      document.querySelectorAll('.ad-tab').forEach(function(b){ b.classList.toggle('is-on', b===btn); b.setAttribute('aria-selected', b===btn ? 'true':'false'); });
      document.querySelectorAll('.ad-panel').forEach(function(p){ p.classList.toggle('is-on', p.getAttribute('data-panel')===id); });
    });
  });
})();
</script>"""


def render_api_docs_page(legal_shell: str, contact_email: str, updated: str, nav_html: str) -> HTMLResponse:
    md = load_public_api_markdown()
    body = markdown_to_docs_html(md)
    toc = (
        '<nav class="ad-toc" aria-label="On this page">'
        '<a href="#authentication">Auth</a>'
        '<a href="#endpoints">Endpoints</a>'
        '<a href="#creating-and-managing-keys">API keys</a>'
        '<a href="#implementation-guides">Code examples</a>'
        '<a href="#openapi-ui">OpenAPI</a>'
        "</nav>"
    )
    inner = toc + body
    page = legal_shell.format(
        title="API",
        path="/api-docs",
        updated=updated,
        body=inner,
        nav=nav_html,
        script=_DOCS_SCRIPT,
    )
    page = page.replace(".wrap { max-width:780px;", ".wrap { max-width:920px;")
    page = page.replace("</style>", _DOCS_EXTRA_CSS + "</style>")
    page = page.replace("<h1>API</h1>", "<h1>Daedalus API</h1>")
    return HTMLResponse(page)
