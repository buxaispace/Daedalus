"""Static PE / .NET DLL inspection.

Never LoadLibrary, never Assembly.Load, never ctypes, never subprocess of the
upload. pefile/dnfile/dncil read bytes only. Missing deps, timeouts, and
truncated output are explicit. Native reports are metadata, not recovered
source. Managed reports include C# only when a method body was reconstructed
from CIL; otherwise IL is shown and marked incomplete.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

DLL_EXTENSIONS = {".dll"}
DLL_INSPECT_MAX_BYTES = 2 * 1024 * 1024
DLL_INSPECT_MAX_CHARS = 80_000
DLL_INSPECT_MAX_METHODS = 80
DLL_INSPECT_MAX_METHOD_CHARS = 2_400
DLL_INSPECT_MAX_STRINGS = 48
DLL_INSPECT_MAX_IMPORTS = 48
DLL_INSPECT_MAX_EXPORTS = 48
DLL_INSPECT_MAX_ASREFS = 40
DLL_INSPECT_TIMEOUT_S = 5.0
DLL_STRING_MIN = 4

_PRINTABLE = re.compile(rb"[\x20-\x7e]{%d,}" % DLL_STRING_MIN)


def _s(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val
    if isinstance(val, bytes):
        return val.decode("utf-8", "replace")
    inner = getattr(val, "value", None)
    if isinstance(inner, str):
        return inner
    if isinstance(inner, bytes):
        return inner.decode("utf-8", "replace")
    return str(val)


def dll_filename(name: str) -> bool:
    ext = os.path.splitext((name or "").replace("\\", "/").split("/")[-1].lower())[1]
    return ext in DLL_EXTENSIONS


def looks_like_pe(data: bytes) -> bool:
    if not data or data[:2] != b"MZ" or len(data) < 64:
        return False
    le = int.from_bytes(data[0x3C:0x40], "little")
    return 0 < le < len(data) - 4 and data[le:le + 4] == b"PE\x00\x00"


def is_managed_assembly(data: bytes) -> bool:
    """True when the bytes are a PE with a CLR directory. Does not load or run the image."""
    return looks_like_pe(data) and bool(_clr_directory_rva(data))


def inspect_uploaded_dll(content: bytes, filename: str = "upload.dll", hint: str = "", deadline: Optional[float] = None) -> Dict[str, Any]:
    """Return a report dict: text, kind, partial, stored (path, text) list."""
    path = (filename or "upload.dll").replace("\\", "/")
    if deadline is None:
        deadline = time.monotonic() + DLL_INSPECT_TIMEOUT_S
    box: Dict[str, Any] = {}

    def run() -> None:
        try:
            box["r"] = _inspect_inner(content or b"", path, hint or "", deadline)
        except Exception as exc:
            box["e"] = exc

    worker = threading.Thread(target=run, name="dll-inspect", daemon=True)
    worker.start()
    worker.join(max(0.05, deadline - time.monotonic() + 0.2))
    if "r" in box:
        return box["r"]
    if worker.is_alive():
        text = _wrap(
            path,
            "partial",
            [
                "Static inspection hit the time bound before it finished.",
                "This is not a full read of the assembly. Name this path to retry a narrower inspect.",
                f"Error: timeout after {DLL_INSPECT_TIMEOUT_S:.0f}s.",
            ],
        )
        return {"text": text, "kind": "timeout", "partial": True, "files": [(path, text)]}
    if "e" in box:
        text = _wrap(path, "error", [f"Static parser failed: {type(box['e']).__name__}: {box['e']}", "The file was not executed."])
        return {"text": text, "kind": "error", "partial": True, "files": [(path, text)]}
    text = _wrap(path, "error", ["Static inspection returned no result.", "The file was not executed."])
    return {"text": text, "kind": "error", "partial": True, "files": [(path, text)]}


def _inspect_inner(content: bytes, path: str, hint: str, deadline: float) -> Dict[str, Any]:
    if not content:
        text = _wrap(path, "unsupported", ["Empty file. Not a PE image."])
        return {"text": text, "kind": "empty", "partial": False, "files": [(path, text)]}
    if len(content) > DLL_INSPECT_MAX_BYTES:
        text = _wrap(
            path,
            "omitted",
            [
                f"Skipped: {len(content)} bytes over the per-DLL inspect limit of {DLL_INSPECT_MAX_BYTES} bytes.",
                "The file was not decoded as text and was not executed.",
            ],
        )
        return {"text": text, "kind": "oversize", "partial": True, "files": [(path, text)]}
    if content[:2] != b"MZ":
        text = _wrap(path, "unsupported", ["Not a PE image (missing MZ header). Not decoded as text. Not executed."])
        return {"text": text, "kind": "unsupported", "partial": False, "files": [(path, text)]}
    if not looks_like_pe(content):
        text = _wrap(path, "malformed", ["MZ header present but PE signature is missing or truncated. Not executed."])
        return {"text": text, "kind": "malformed", "partial": True, "files": [(path, text)]}
    try:
        import pefile  # noqa: F401
    except Exception:
        text = _wrap(
            path,
            "tool-absent",
            [
                "PE parser (pefile) is not installed in this runtime, so this DLL cannot be inspected.",
                "Install the pinned pefile/dnfile/dncil packages from requirements.txt. The file was not executed.",
            ],
        )
        return {"text": text, "kind": "tool-absent", "partial": True, "files": [(path, text)]}
    if _clr_directory_rva(content):
        return _inspect_managed(content, path, hint, deadline)
    return _inspect_native(content, path, hint, deadline)


def _clr_directory_rva(data: bytes) -> int:
    le = int.from_bytes(data[0x3C:0x40], "little")
    magic = int.from_bytes(data[le + 24:le + 26], "little")
    if magic == 0x10B:
        num = int.from_bytes(data[le + 24 + 92:le + 24 + 96], "little")
        dd = le + 24 + 96
    elif magic == 0x20B:
        num = int.from_bytes(data[le + 24 + 108:le + 24 + 112], "little")
        dd = le + 24 + 112
    else:
        return 0
    if num < 15 or dd + 15 * 8 + 8 > len(data):
        return 0
    return int.from_bytes(data[dd + 14 * 8:dd + 14 * 8 + 4], "little")


def _inspect_native(content: bytes, path: str, hint: str, deadline: float) -> Dict[str, Any]:
    import pefile

    pe = pefile.PE(data=content, fast_load=True)
    try:
        pe.parse_data_directories()
    except Exception:
        pass
    lines = [
        "Native PE static metadata. This is not recovered original source and not a decompilation of function bodies.",
        "The image was parsed as bytes only; exports were not called and DllMain was not run.",
    ]
    try:
        machine = pe.FILE_HEADER.Machine
        chars = pe.FILE_HEADER.Characteristics
        subst = getattr(pe.OPTIONAL_HEADER, "Subsystem", 0)
        lines.append(
            f"Machine=0x{machine:04X} characteristics=0x{chars:04X} subsystem={subst} size={len(content)} bytes."
        )
    except Exception as exc:
        lines.append(f"COFF header incomplete: {type(exc).__name__}.")
    sections = []
    for sec in getattr(pe, "sections", []) or []:
        try:
            sections.append(sec.Name.rstrip(b"\x00").decode("ascii", "replace"))
        except Exception:
            continue
    if sections:
        lines.append("Sections: " + ", ".join(sections[:24]))
    exports = _native_exports(pe)
    if exports:
        lines.append("Exports (names only, not invoked):")
        for name in exports[:DLL_INSPECT_MAX_EXPORTS]:
            lines.append(f"  - {name}")
        if len(exports) > DLL_INSPECT_MAX_EXPORTS:
            lines.append(f"  - … {len(exports) - DLL_INSPECT_MAX_EXPORTS} more exports omitted.")
    else:
        lines.append("No export names were present or the export directory did not parse.")
    imports = _native_imports(pe, deadline)
    if imports:
        lines.append("Imports (static IAT names, not loaded):")
        for dll, fns in imports[:DLL_INSPECT_MAX_IMPORTS]:
            shown = ", ".join(fns[:8]) + ("…" if len(fns) > 8 else "")
            lines.append(f"  - {dll}: {shown or '(none)'}")
    strings = _bounded_strings(content, hint)
    if strings:
        lines.append("Printable strings (bounded sample, not a full string table):")
        for s in strings:
            lines.append(f"  - {s}")
    if time.monotonic() > deadline:
        lines.append("Stopped at the time bound. This native inspect is partial.")
        text = _wrap(path, "native-partial", lines)
        return {"text": text, "kind": "native", "partial": True, "files": [(path, text)]}
    text = _wrap(path, "native", lines)
    return {"text": text, "kind": "native", "partial": False, "files": [(path, text)]}


def _native_exports(pe: Any) -> List[str]:
    out: List[str] = []
    exp = getattr(pe, "DIRECTORY_ENTRY_EXPORT", None)
    if not exp:
        return out
    for entry in getattr(exp, "symbols", []) or []:
        name = getattr(entry, "name", None)
        if name:
            try:
                out.append(name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name))
            except Exception:
                continue
        elif getattr(entry, "ordinal", None) is not None:
            out.append(f"ordinal@{entry.ordinal}")
        if len(out) >= DLL_INSPECT_MAX_EXPORTS * 2:
            break
    return out


def _native_imports(pe: Any, deadline: float) -> List[Tuple[str, List[str]]]:
    out: List[Tuple[str, List[str]]] = []
    entries = getattr(pe, "DIRECTORY_ENTRY_IMPORT", None) or []
    for entry in entries:
        if time.monotonic() > deadline:
            break
        dll = getattr(entry, "dll", None)
        dll_s = dll.decode("utf-8", "replace") if isinstance(dll, bytes) else str(dll or "unknown")
        fns: List[str] = []
        for imp in getattr(entry, "imports", []) or []:
            n = getattr(imp, "name", None)
            if n:
                fns.append(n.decode("utf-8", "replace") if isinstance(n, bytes) else str(n))
            elif getattr(imp, "ordinal", None) is not None:
                fns.append(f"ord@{imp.ordinal}")
            if len(fns) >= 24:
                break
        out.append((dll_s, fns))
        if len(out) >= DLL_INSPECT_MAX_IMPORTS:
            break
    return out


def _bounded_strings(content: bytes, hint: str) -> List[str]:
    found: List[str] = []
    seen = set()
    hint_l = (hint or "").lower()
    ascii_hits = [m.group().decode("ascii", "replace") for m in _PRINTABLE.finditer(content[:DLL_INSPECT_MAX_BYTES])]
    utf16_hits: List[str] = []
    try:
        blob = content[:DLL_INSPECT_MAX_BYTES]
        i = 0
        while i < len(blob) - 8:
            if blob[i] == 0 or blob[i + 1] != 0:
                i += 2
                continue
            chars = []
            j = i
            while j + 1 < len(blob) and 32 <= blob[j] <= 126 and blob[j + 1] == 0:
                chars.append(chr(blob[j]))
                j += 2
            if len(chars) >= DLL_STRING_MIN:
                utf16_hits.append("".join(chars))
                i = j
            else:
                i += 2
    except Exception:
        pass
    ranked = sorted(set(ascii_hits + utf16_hits), key=lambda s: (-(10 if hint_l and hint_l in s.lower() else 0), -len(s), s))
    for s in ranked:
        if s.lower() in seen:
            continue
        if s.startswith("http://") or s.startswith("https://"):
            # Record the host-looking string but do not fetch it.
            s = s[:180] + " (URL listed only; not fetched)"
        seen.add(s.lower())
        found.append(s[:180])
        if len(found) >= DLL_INSPECT_MAX_STRINGS:
            break
    return found


def _inspect_managed(content: bytes, path: str, hint: str, deadline: float) -> Dict[str, Any]:
    try:
        import dnfile
        from dncil.cil.body import CilMethodBody
        from dncil.cil.body.reader import CilMethodBodyReaderBase
        from dncil.cil.error import MethodBodyFormatError
        from dncil.clr.token import Token
    except Exception:
        text = _wrap(
            path,
            "tool-absent",
            [
                "Managed parser (dnfile/dncil) is not installed in this runtime, so this assembly cannot be decompiled.",
                "Install the pinned pefile/dnfile/dncil packages from requirements.txt. The file was not executed.",
            ],
        )
        return {"text": text, "kind": "tool-absent", "partial": True, "files": [(path, text)]}

    try:
        pe = dnfile.dnPE(data=content)
    except Exception as exc:
        text = _wrap(path, "malformed", [f"Managed PE metadata did not parse: {type(exc).__name__}: {exc}", "The assembly was not loaded into a CLR."])
        return {"text": text, "kind": "malformed", "partial": True, "files": [(path, text)]}

    net = getattr(pe, "net", None)
    if net is None:
        return _inspect_native(content, path, hint, deadline)

    lines = [
        "Managed .NET assembly. Static CIL read only — the CLR did not load this file, static constructors did not run, and assembly references were not resolved or fetched.",
        "C# below is reconstructed from method IL when the body is simple. A symbol list is not a decompilation.",
    ]
    mdt = getattr(net, "mdtables", None)
    module_name = path
    try:
        if mdt and mdt.Module and mdt.Module.rows:
            module_name = _s(mdt.Module.rows[0].Name) or module_name
    except Exception:
        pass
    lines.append(f"Module: {module_name}")
    asrefs = _assembly_refs(mdt)
    if asrefs:
        lines.append("Assembly references (names only; not loaded, not downloaded):")
        for ref in asrefs[:DLL_INSPECT_MAX_ASREFS]:
            lines.append(f"  - {ref}")
        if len(asrefs) > DLL_INSPECT_MAX_ASREFS:
            lines.append(f"  - … {len(asrefs) - DLL_INSPECT_MAX_ASREFS} more references omitted.")
    else:
        lines.append("No AssemblyRef table (or it did not parse). Missing mscorlib/netstandard is not being fetched.")

    types = _typedefs(mdt)
    hint_l = (hint or "").lower()
    types.sort(key=lambda t: (0 if hint_l and hint_l in (t.get("full") or "").lower() else 1, t.get("full") or ""))
    method_rows = []
    if mdt and getattr(mdt, "MethodDef", None):
        method_rows = list(mdt.MethodDef.rows or [])

    shown_methods = 0
    omitted_methods = 0
    reconstructed = 0
    il_only = 0
    truncated = False
    class DnfileReader(CilMethodBodyReaderBase):
        def __init__(self, image: Any, rva: int):
            self.image = image
            self.rva = rva

        def read(self, n: int) -> bytes:
            try:
                chunk = self.image.get_data(self.rva, n) or b""
            except Exception:
                chunk = b""
            self.rva += len(chunk)
            return chunk

        def tell(self) -> int:
            return self.rva

        def seek(self, rva: int) -> int:
            self.rva = rva
            return self.rva

    for tinfo in types:
        if time.monotonic() > deadline or shown_methods >= DLL_INSPECT_MAX_METHODS:
            truncated = True
            break
        if tinfo.get("name") in ("<Module>",):
            continue
        full = tinfo.get("full") or tinfo.get("name") or "Type"
        methods = tinfo.get("methods") or []
        lines.append(f"class {full}")
        if tinfo.get("extends"):
            lines.append(f"  extends {tinfo['extends']}")
        for meth in methods:
            if time.monotonic() > deadline or shown_methods >= DLL_INSPECT_MAX_METHODS:
                truncated = True
                break
            shown_methods += 1
            sig = _method_sig(meth)
            rva = int(getattr(meth, "Rva", 0) or 0)
            body_cs = ""
            body_il = ""
            note = ""
            if rva:
                try:
                    reader = DnfileReader(pe, rva)
                    body = CilMethodBody(reader)
                    insns = list(body.instructions or [])
                    body_il = _format_il(insns, pe)
                    body_cs = _reconstruct_csharp(insns, pe) or ""
                    if body_cs:
                        reconstructed += 1
                    else:
                        il_only += 1
                        note = "C# body not fully recovered; IL follows. This is not original source."
                except MethodBodyFormatError as exc:
                    note = f"Method body IL did not parse ({exc}). Not executed."
                    il_only += 1
                except Exception as exc:
                    note = f"Method body read failed ({type(exc).__name__}). Not executed."
                    il_only += 1
            else:
                note = "No method RVA (abstract, runtime, or P/Invoke without IL)."
            block = [f"  {sig}"]
            if note:
                block.append(f"    // {note}")
            if body_cs:
                for ln in body_cs.splitlines() or [body_cs]:
                    block.append("    " + ln)
            elif body_il:
                for ln in body_il.splitlines()[:40]:
                    block.append("    " + ln)
            chunk = "\n".join(block)
            if len(chunk) > DLL_INSPECT_MAX_METHOD_CHARS:
                chunk = chunk[:DLL_INSPECT_MAX_METHOD_CHARS] + "\n    // … method truncated"
                truncated = True
            lines.append(chunk)
        leftover = max(0, len(methods) - len([m for m in methods if True]))
        if leftover:
            omitted_methods += leftover

    total_methods = len(method_rows)
    if shown_methods < total_methods:
        omitted_methods += total_methods - shown_methods
        truncated = True
    lines.append(
        f"Methods included: {shown_methods} of {total_methods}. "
        f"C# reconstructed: {reconstructed}. IL-only: {il_only}."
    )
    if omitted_methods or truncated:
        lines.append(
            f"This is not a whole-assembly read. {omitted_methods} method(s) were omitted by bounds. "
            "Name this DLL path to re-read the stored inspect text; name a class in the hint to prefer it."
        )
    us = _us_strings(pe)
    if us:
        lines.append("User strings from #US (bounded, not a decompilation):")
        for s in us[:DLL_INSPECT_MAX_STRINGS]:
            lines.append(f"  - {s}")
    kind = "managed-partial" if truncated else "managed"
    text = _wrap(path, kind, lines)
    if len(text) > DLL_INSPECT_MAX_CHARS:
        text = text[:DLL_INSPECT_MAX_CHARS] + "\n\n[Inspect report truncated. This is not a whole-assembly read.]"
        truncated = True
        kind = "managed-partial"
    return {"text": text, "kind": kind, "partial": truncated, "files": [(path, text)]}


def _assembly_refs(mdt: Any) -> List[str]:
    out: List[str] = []
    table = getattr(mdt, "AssemblyRef", None) if mdt is not None else None
    if not table:
        return out
    for row in table.rows or []:
        name = _s(getattr(row, "Name", None)) or "?"
        ver = getattr(row, "Version", None)
        if ver is not None:
            try:
                name = f"{name} {ver.Major}.{ver.Minor}.{ver.Build}.{ver.Revision}"
            except Exception:
                name = _s(name)
        out.append(name)
        if len(out) >= DLL_INSPECT_MAX_ASREFS * 2:
            break
    return out


def _typedefs(mdt: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if mdt is None or not getattr(mdt, "TypeDef", None):
        return out
    methods = list((getattr(mdt, "MethodDef", None) and mdt.MethodDef.rows) or [])
    rows = list(mdt.TypeDef.rows or [])
    for i, row in enumerate(rows):
        ns = _s(getattr(row, "TypeNamespace", None))
        name = _s(getattr(row, "TypeName", None))
        full = f"{ns}.{name}" if ns else name
        start = 0
        try:
            start = int(row.MethodList[0].row_index) - 1 if row.MethodList else 0
        except Exception:
            start = 0
        if start < 0:
            start = 0
        if i + 1 < len(rows):
            try:
                end = int(rows[i + 1].MethodList[0].row_index) - 1 if rows[i + 1].MethodList else len(methods)
            except Exception:
                end = len(methods)
        else:
            end = len(methods)
        end = max(start, min(end, len(methods)))
        extends = ""
        try:
            ext = row.Extends
            if ext is not None and getattr(ext, "row", None) is not None:
                r = ext.row
                en = _s(getattr(r, "TypeName", None) or getattr(r, "Name", None))
                ens = _s(getattr(r, "TypeNamespace", None))
                extends = f"{ens}.{en}" if ens else en
        except Exception:
            extends = ""
        out.append({"name": name, "ns": ns, "full": full, "extends": extends, "methods": methods[start:end]})
    return out


def _method_sig(row: Any) -> str:
    name = _s(getattr(row, "Name", None)) or "Method"
    flags = getattr(row, "Flags", None)
    mods = []
    try:
        val = int(getattr(flags, "value", flags) or 0)
    except Exception:
        val = 0
    if val & 0x0010:
        mods.append("static")
    if val & 0x0006 == 0x0006:
        mods.append("public")
    sig = getattr(row, "Signature", None) or b""
    if not isinstance(sig, (bytes, bytearray)):
        sig = getattr(sig, "value", None) or b""
    ret, params = _decode_sig(bytes(sig) if sig else b"")
    prefix = " ".join(mods + [ret, name]).strip()
    return f"{prefix}({', '.join(params)})"


def _decode_sig(blob: bytes) -> Tuple[str, List[str]]:
    if not blob:
        return "void", []
    i = 0
    conv = blob[0]
    i = 1
    if conv in (0x05, 0x10):  # native / calling conv extras
        pass
    if i >= len(blob):
        return "void", []
    nparams = blob[i]
    i += 1
    ret, i = _decode_type(blob, i)
    params = []
    for _ in range(nparams):
        t, i = _decode_type(blob, i)
        params.append(t)
        if i >= len(blob):
            break
    return ret, params


def _decode_type(blob: bytes, i: int) -> Tuple[str, int]:
    if i >= len(blob):
        return "?", i
    tag = blob[i]
    i += 1
    names = {
        0x01: "void",
        0x02: "bool",
        0x03: "char",
        0x04: "sbyte",
        0x05: "byte",
        0x06: "short",
        0x07: "ushort",
        0x08: "int",
        0x09: "uint",
        0x0A: "long",
        0x0B: "ulong",
        0x0C: "float",
        0x0D: "double",
        0x0E: "string",
        0x0F: "ptr",
        0x11: "valuetype",
        0x12: "class",
        0x13: "var",
        0x14: "array",
        0x18: "IntPtr",
        0x19: "UIntPtr",
        0x1C: "object",
        0x1D: "szarray",
    }
    if tag == 0x0F or tag == 0x1D or tag == 0x10:
        inner, i = _decode_type(blob, i)
        suffix = "*" if tag == 0x0F else "[]"
        if tag == 0x10:
            return inner, i
        return inner + suffix, i
    if tag in (0x11, 0x12):
        # compressed TypeDefOrRef token skipped
        if i < len(blob):
            n, i = _uncompress(blob, i)
            return names.get(tag, "type") + f"(token={n})", i
        return names.get(tag, "type"), i
    return names.get(tag, f"t{tag:02x}"), i


def _uncompress(data: bytes, i: int) -> Tuple[int, int]:
    if i >= len(data):
        return 0, i
    b = data[i]
    if (b & 0x80) == 0:
        return b, i + 1
    if (b & 0xC0) == 0x80 and i + 1 < len(data):
        return ((b & 0x3F) << 8) | data[i + 1], i + 2
    if i + 3 < len(data):
        return ((b & 0x1F) << 24) | (data[i + 1] << 16) | (data[i + 2] << 8) | data[i + 3], i + 4
    return b, i + 1


def _us_strings(pe: Any) -> List[str]:
    """Only the first well-formed #US entry. Walking every offset spews decode warnings and is not a decompilation."""
    out: List[str] = []
    us = getattr(getattr(pe, "net", None), "user_strings", None)
    if us is None:
        return out
    try:
        item = us.get(1)
    except Exception:
        return out
    val = getattr(item, "value", None) if item is not None else None
    if val:
        out.append(_s(val)[:180])
    return out


def _format_il(insns: List[Any], pe: Any) -> str:
    lines = []
    for ins in insns[:80]:
        op = getattr(ins, "mnemonic", None) or str(getattr(ins, "opcode", ""))
        operand = _resolve_operand(ins, pe)
        off = getattr(ins, "offset", 0)
        if operand:
            lines.append(f"IL_{off:04X}: {op} {operand}")
        else:
            lines.append(f"IL_{off:04X}: {op}")
    if len(insns) > 80:
        lines.append("IL_????: … more IL omitted")
    return "\n".join(lines)


def _resolve_operand(ins: Any, pe: Any) -> str:
    from dncil.cil.opcode import OperandType
    from dncil.clr.token import Token, StringToken

    opnd = getattr(ins, "operand", None)
    opcode = getattr(ins, "opcode", None)
    if opnd is None:
        return ""
    if opcode is not None and getattr(opcode, "operand_type", None) == OperandType.InlineString:
        s = _user_string_from_token(pe, opnd)
        if s is not None:
            return repr(s)
    if isinstance(opnd, Token):
        resolved = _token_name(pe, opnd)
        return resolved or str(opnd)
    if isinstance(opnd, (int, float)):
        return str(opnd)
    return str(opnd)


def _user_string_from_token(pe: Any, token: Any) -> Optional[str]:
    from dncil.clr.token import Token

    value = getattr(token, "value", None)
    if value is None and isinstance(token, int):
        value = token
    if value is None:
        return None
    table = (value >> 24) & 0xFF
    rid = value & 0x00FFFFFF
    if table != 0x70:
        return None
    us = getattr(getattr(pe, "net", None), "user_strings", None)
    if us is None:
        return None
    try:
        item = us.get(rid)
        if item is None:
            return None
        return str(item.value) if getattr(item, "value", None) is not None else None
    except Exception:
        return None


def _token_name(pe: Any, token: Any) -> str:
    table = getattr(token, "table", None)
    rid = getattr(token, "rid", None)
    if table is None:
        value = getattr(token, "value", 0)
        table = (value >> 24) & 0xFF
        rid = value & 0x00FFFFFF
    mdt = getattr(getattr(pe, "net", None), "mdtables", None)
    if mdt is None or not rid:
        return ""
    mapping = {
        0x01: ("TypeRef", "TypeName"),
        0x02: ("TypeDef", "TypeName"),
        0x04: ("Field", "Name"),
        0x06: ("MethodDef", "Name"),
        0x0A: ("MemberRef", "Name"),
        0x1B: ("TypeSpec", None),
    }
    spec = mapping.get(table)
    if not spec:
        return ""
    tname, attr = spec
    tbl = getattr(mdt, tname, None)
    if tbl is None or rid < 1 or rid > len(tbl.rows or []):
        return ""
    row = tbl.rows[rid - 1]
    if attr:
        parent = ""
        cls = getattr(row, "Class", None)
        if cls is not None and getattr(cls, "row", None) is not None:
            r = cls.row
            parent = _s(getattr(r, "TypeName", None) or getattr(r, "Name", None))
        name = _s(getattr(row, attr, None))
        return f"{parent}::{name}" if parent else name
    return tname


def _reconstruct_csharp(insns: List[Any], pe: Any) -> str:
    """Best-effort C# for straight-line bodies. Branches/obfuscation return empty (IL is shown instead)."""
    from dncil.cil.opcode import OpCodeValue

    if not insns:
        return ""
    branchy = {
        OpCodeValue.Br, OpCodeValue.Br_S, OpCodeValue.Brtrue, OpCodeValue.Brtrue_S,
        OpCodeValue.Brfalse, OpCodeValue.Brfalse_S, OpCodeValue.Switch, OpCodeValue.Leave,
        OpCodeValue.Leave_S, OpCodeValue.Beq, OpCodeValue.Beq_S, OpCodeValue.Bne_Un,
        OpCodeValue.Blt, OpCodeValue.Bgt, OpCodeValue.Ble, OpCodeValue.Bge,
    }
    for ins in insns:
        val = getattr(getattr(ins, "opcode", None), "value", None)
        if val in branchy:
            return ""
    stack: List[str] = []
    stmts: List[str] = []

    def push(x: str) -> None:
        stack.append(x)

    def pop() -> str:
        return stack.pop() if stack else "?"

    for ins in insns:
        val = getattr(getattr(ins, "opcode", None), "value", None)
        name = (getattr(ins, "mnemonic", None) or "").lower()
        if val == OpCodeValue.Ldstr:
            s = _user_string_from_token(pe, ins.operand)
            push(repr(s) if s is not None else "/* unresolved string */")
        elif val in (OpCodeValue.Ldarg_0,):
            push("this")
        elif val in (OpCodeValue.Ldarg_1,):
            push("arg1")
        elif val in (OpCodeValue.Ldarg_2,):
            push("arg2")
        elif val in (OpCodeValue.Ldarg_3,):
            push("arg3")
        elif name.startswith("ldarg"):
            push("arg")
        elif val in (OpCodeValue.Ldloc_0, OpCodeValue.Ldloc_1, OpCodeValue.Ldloc_2, OpCodeValue.Ldloc_3) or name.startswith("ldloc"):
            push("local")
        elif val in (OpCodeValue.Ldnull,):
            push("null")
        elif name.startswith("ldc.i4") or name.startswith("ldc.i8") or name.startswith("ldc.r"):
            opnd = getattr(ins, "operand", None)
            push("1" if opnd is None and name.endswith(".1") else ("0" if opnd is None and name.endswith(".0") else str(opnd if opnd is not None else 0)))
        elif val == OpCodeValue.Nop:
            continue
        elif val in (OpCodeValue.Call, OpCodeValue.Callvirt, OpCodeValue.Newobj):
            callee = _token_name(pe, ins.operand) or str(getattr(ins, "operand", "call"))
            argc = 1
            args = [pop() for _ in range(argc)]
            args.reverse()
            expr = f"{callee}({', '.join(args)})"
            if val == OpCodeValue.Newobj:
                expr = "new " + expr
            push(expr)
        elif val == OpCodeValue.Stloc_0 or val == OpCodeValue.Stloc_1 or name.startswith("stloc"):
            stmts.append(f"local = {pop()};")
        elif val == OpCodeValue.Pop:
            stmts.append(f"{pop()};")
        elif val == OpCodeValue.Ret:
            if stack:
                stmts.append(f"return {pop()};")
            else:
                stmts.append("return;")
        elif val == OpCodeValue.Add:
            b, a = pop(), pop()
            push(f"({a} + {b})")
        elif val == OpCodeValue.Sub:
            b, a = pop(), pop()
            push(f"({a} - {b})")
        elif val == OpCodeValue.Box or val == OpCodeValue.Unbox or name in ("box", "unbox.any", "castclass"):
            push(pop())
        else:
            return ""
    if not stmts and stack:
        stmts.append(f"return {pop()};")
    if not stmts:
        return ""
    return "\n".join(stmts)


def _wrap(path: str, status: str, lines: List[str]) -> str:
    body = "\n".join(lines)
    return (
        f"### File: `{path}`\n"
        f"DLL inspect status: {status}. Paths and limits apply; listing a name is not a full read.\n"
        f"```text\n{body}\n```"
    )
