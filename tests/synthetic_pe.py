"""Licensing-safe synthetic PE bytes for DLL inspect tests. Not shipped as a product asset."""
from __future__ import annotations

import struct
from typing import List, Tuple


def _pad(data: bytes, align: int) -> bytes:
    if len(data) % align == 0:
        return data
    return data + b"\x00" * (align - (len(data) % align))


def _u8(n: int) -> bytes:
    return struct.pack("<B", n & 0xFF)


def _u16(n: int) -> bytes:
    return struct.pack("<H", n & 0xFFFF)


def _u32(n: int) -> bytes:
    return struct.pack("<I", n & 0xFFFFFFFF)


def _u64(n: int) -> bytes:
    return struct.pack("<Q", n & 0xFFFFFFFFFFFFFFFF)


def build_native_dll() -> bytes:
    """Minimal PE32 DLL with one export and a readable string. No entrypoint is invoked by tests."""
    align = 0x200
    dos = bytearray(64)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x80)
    stub = bytes(dos) + b"synthetic-native-pe" + b"\x00" * (0x80 - 64 - 19)
    stub = stub[:0x80]

    # .text section will hold export directory, names, and the string.
    export_rva = align
    dll_name = b"SyntheticNative.dll\x00"
    exp_name = b"SyntheticExport\x00"
    marker = b"SYNTHETIC_NATIVE_STRING\x00"
    k32 = b"KERNEL32.dll\x00"
    sleep = b"Sleep\x00"

    # Layout inside section:
    # 0x00 export dir (40)
    # 0x28 eat (4)
    # 0x2C name ptrs (4)
    # 0x30 ordinals (2)
    # 0x32 dll name
    # export name
    # marker
    # import descriptor + iat + names (best-effort; pefile can live without a perfect IAT)
    eat_rva = export_rva + 40
    names_rva = eat_rva + 4
    ords_rva = names_rva + 4
    dlln_rva = ords_rva + 2
    expn_rva = dlln_rva + len(dll_name)
    mark_rva = expn_rva + len(exp_name)
    after = mark_rva + len(marker)
    after = (after + 3) & ~3

    # import lookup: hint/name for Sleep
    imp_lookup_rva = after
    hint_name = b"\x00\x00" + sleep
    iat_rva = after + 16
    k32_rva = iat_rva + 8
    impdesc_rva = k32_rva + len(k32)
    # IMAGE_IMPORT_DESCRIPTOR (20) + null desc (20)

    raw_section = bytearray(align)
    # IMAGE_EXPORT_DIRECTORY
    raw_section[0:40] = (
        _u32(0) + _u32(0) + _u16(0) + _u16(0) + _u32(dlln_rva) + _u32(1)  # Base 1
        + _u32(1) + _u32(1) + _u32(eat_rva) + _u32(names_rva) + _u32(ords_rva)
    )
    raw_section[40:44] = _u32(mark_rva)  # export RVA points at the marker bytes (not executed)
    raw_section[44:48] = _u32(expn_rva)
    raw_section[48:50] = _u16(0)
    raw_section[dlln_rva - export_rva:dlln_rva - export_rva + len(dll_name)] = dll_name
    raw_section[expn_rva - export_rva:expn_rva - export_rva + len(exp_name)] = exp_name
    raw_section[mark_rva - export_rva:mark_rva - export_rva + len(marker)] = marker

    # import lookup table: RVA of hint/name, then 0
    hn_rva = imp_lookup_rva + 8
    off = imp_lookup_rva - export_rva
    raw_section[off:off + 4] = _u32(hn_rva)
    raw_section[off + 4:off + 8] = _u32(0)
    raw_section[hn_rva - export_rva:hn_rva - export_rva + len(hint_name)] = hint_name
    off = iat_rva - export_rva
    raw_section[off:off + 4] = _u32(hn_rva)
    raw_section[off + 4:off + 8] = _u32(0)
    off = k32_rva - export_rva
    raw_section[off:off + len(k32)] = k32
    # IMAGE_IMPORT_DESCRIPTOR
    desc = _u32(imp_lookup_rva) + _u32(0) + _u32(0) + _u32(k32_rva) + _u32(iat_rva)
    off = impdesc_rva - export_rva
    raw_section[off:off + 20] = desc
    raw_section[off + 20:off + 40] = b"\x00" * 20

    coff = (
        b"PE\x00\x00"
        + _u16(0x14C)
        + _u16(1)
        + _u32(0)
        + _u32(0)
        + _u32(0)
        + _u16(0xE0)
        + _u16(0x2102)  # executable | DLL
    )
    opt = bytearray(0xE0)
    struct.pack_into("<H", opt, 0, 0x10B)
    struct.pack_into("<I", opt, 16, 0)  # AddressOfEntryPoint unused
    struct.pack_into("<I", opt, 28, 0x400000)
    struct.pack_into("<I", opt, 32, align)
    struct.pack_into("<I", opt, 36, align)
    struct.pack_into("<H", opt, 40, 4)
    struct.pack_into("<H", opt, 42, 0)
    struct.pack_into("<H", opt, 44, 4)
    struct.pack_into("<H", opt, 48, 4)
    struct.pack_into("<I", opt, 56, align * 2)  # SizeOfImage
    struct.pack_into("<I", opt, 60, align)  # SizeOfHeaders
    struct.pack_into("<H", opt, 68, 3)  # console
    struct.pack_into("<H", opt, 70, 0x100)
    struct.pack_into("<I", opt, 72, 0x100000)
    struct.pack_into("<I", opt, 76, 0x1000)
    struct.pack_into("<I", opt, 80, 0x100000)
    struct.pack_into("<I", opt, 84, 0x1000)
    struct.pack_into("<I", opt, 92, 16)
    # export dir
    struct.pack_into("<I", opt, 96, export_rva)
    struct.pack_into("<I", opt, 100, 40)
    # import dir
    struct.pack_into("<I", opt, 104, impdesc_rva)
    struct.pack_into("<I", opt, 108, 40)
    # IAT
    struct.pack_into("<I", opt, 96 + 12 * 8, iat_rva)
    struct.pack_into("<I", opt, 96 + 12 * 8 + 4, 8)

    sec_name = b".text" + b"\x00" * 3
    section = (
        sec_name
        + _u32(align)
        + _u32(align)
        + _u32(align)
        + _u32(align)
        + _u32(0)
        + _u32(0)
        + _u16(0)
        + _u16(0)
        + _u32(0xC0000040)
    )
    headers = _pad(stub + coff + bytes(opt) + section, align)
    return bytes(headers + raw_section)


class _Heap:
    def __init__(self, empty_first: bool = True):
        self.buf = bytearray(b"\x00" if empty_first else b"")

    def add_str(self, s: str) -> int:
        off = len(self.buf)
        self.buf += s.encode("utf-8") + b"\x00"
        return off

    def add_blob(self, data: bytes) -> int:
        off = len(self.buf)
        self.buf += _compressed_int(len(data)) + data
        return off

    def add_us(self, s: str) -> int:
        off = len(self.buf)
        payload = s.encode("utf-16le") + b"\x00"
        self.buf += _compressed_int(len(payload)) + payload
        return off

    def add_guid(self, g: bytes) -> int:
        assert len(g) == 16
        if not self.buf:
            self.buf += g
            return 1
        self.buf += g
        return (len(self.buf) // 16)


def _compressed_int(n: int) -> bytes:
    if n <= 0x7F:
        return _u8(n)
    if n <= 0x3FFF:
        return struct.pack(">H", 0x8000 | n)
    return struct.pack(">I", 0xC0000000 | n)


def build_managed_dll() -> bytes:
    """Tiny .NET library: Fixture.Greeter.Hello() returns SYNTHETIC_DLL_HELLO. Static CIL only."""
    align = 0x200
    strings = _Heap()
    blobs = _Heap()
    us = _Heap()
    guids = bytearray()

    s_mod = strings.add_str("SyntheticManaged.dll")
    s_module = strings.add_str("<Module>")
    s_fixture = strings.add_str("Fixture")
    s_greeter = strings.add_str("Greeter")
    s_hello = strings.add_str("Hello")
    s_ctor = strings.add_str(".ctor")
    s_object = strings.add_str("Object")
    s_system = strings.add_str("System")
    s_asm = strings.add_str("SyntheticManaged")
    s_mscorlib = strings.add_str("mscorlib")

    # signatures
    blob_hello = blobs.add_blob(b"\x00\x00\x0e")  # default, 0 params, string
    blob_ctor = blobs.add_blob(b"\x20\x00\x01")  # hasthis, 0 params, void
    blob_ctor_ref = blob_ctor
    # mscorlib public key token
    blob_pkt = blobs.add_blob(bytes.fromhex("b77a5c561934e089"))

    us_hello = us.add_us("SYNTHETIC_DLL_HELLO")
    guid_mvid = bytes.fromhex("0123456789abcdef0123456789abcdef")
    guids += guid_mvid

    # tables
    # Module: gen0, name, mvid=1, enc=0, encbase=0
    module_row = _u16(0) + _u16(s_mod) + _u16(1) + _u16(0) + _u16(0)
    # TypeRef Object: ResolutionScope AssemblyRef#1 tag2 -> (1<<2)|2 = 6
    typeref_row = _u16(6) + _u16(s_object) + _u16(s_system)
    # TypeDef <Module>
    typedef0 = _u32(0) + _u16(s_module) + _u16(0) + _u16(0) + _u16(1) + _u16(1)
    # TypeDef Greeter public beforefieldinit, extends TypeRef#1 -> (1<<2)|1 = 5
    typedef1 = _u32(0x00100001) + _u16(s_greeter) + _u16(s_fixture) + _u16(5) + _u16(1) + _u16(1)
    # MethodDef Hello and .ctor — RVAs filled later
    method_hello_flags = 0x0096
    method_ctor_flags = 0x1886
    method_hello = _u32(0) + _u16(0) + _u16(method_hello_flags) + _u16(s_hello) + _u16(blob_hello) + _u16(1)
    method_ctor = _u32(0) + _u16(0) + _u16(method_ctor_flags) + _u16(s_ctor) + _u16(blob_ctor) + _u16(1)
    # MemberRef Object.ctor Class=TypeRef#1 MemberRefParent tag1 3 bits -> (1<<3)|1 = 9
    memberref = _u16(9) + _u16(s_ctor) + _u16(blob_ctor_ref)
    # Assembly
    assembly = (
        _u32(0x8004)
        + _u16(1) + _u16(0) + _u16(0) + _u16(0)
        + _u32(0)
        + _u16(0)  # public key blob 0
        + _u16(s_asm)
        + _u16(0)  # culture
    )
    # AssemblyRef mscorlib 4.0.0.0
    assemblyref = (
        _u16(4) + _u16(0) + _u16(0) + _u16(0)
        + _u32(0)
        + _u16(blob_pkt)
        + _u16(s_mscorlib)
        + _u16(0)
        + _u16(0)
    )

    valid = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 6) | (1 << 10) | (1 << 32) | (1 << 35)
    rowcounts = _u32(1) + _u32(1) + _u32(2) + _u32(2) + _u32(1) + _u32(1) + _u32(1)
    tilde_tables = module_row + typeref_row + typedef0 + typedef1 + method_hello + method_ctor + memberref + assembly + assemblyref
    tilde = (
        _u32(0)
        + _u8(2) + _u8(0)
        + _u8(0)  # heap sizes: 2-byte indexes
        + _u8(1)
        + _u64(valid)
        + _u64(0)
        + rowcounts
        + tilde_tables
    )
    tilde = _pad(tilde, 4)
    strings_buf = _pad(bytes(strings.buf), 4)
    us_buf = _pad(bytes(us.buf), 4)
    guid_buf = _pad(bytes(guids), 4)
    blob_buf = _pad(bytes(blobs.buf), 4)

    def stream_header(offset: int, size: int, name: str) -> bytes:
        raw = name.encode("ascii") + b"\x00"
        raw = raw + b"\x00" * ((4 - (len(raw) % 4)) % 4)
        return _u32(offset) + _u32(size) + raw

    # metadata root then stream contents. Offsets are from start of metadata root.
    version = b"v4.0.30319\x00"
    version = version + b"\x00" * ((4 - (len(version) % 4)) % 4)
    # stream headers size: we'll compute after knowing header length
    # root: sig 4 + maj 2 + min 2 + reserved 4 + verlen 4 + ver + flags 2 + streams 2 + headers
    stream_names = ["#~", "#Strings", "#US", "#GUID", "#Blob"]
    # placeholder; compute header length
    dummy_headers = b"".join(stream_header(0, 0, n) for n in stream_names)
    root_len = 16 + len(version) + 4 + len(dummy_headers)
    off = root_len
    sizes = [len(tilde), len(strings_buf), len(us_buf), len(guid_buf), len(blob_buf)]
    headers = b""
    offsets = []
    for name, size in zip(stream_names, sizes):
        offsets.append(off)
        headers += stream_header(off, size, name)
        off += size
    root_len = 16 + len(version) + 4 + len(headers)
    # If dummy length != real, rebuild offsets
    if root_len != 16 + len(version) + 4 + len(dummy_headers):
        off = 16 + len(version) + 4 + len(headers)
        headers = b""
        offsets = []
        for name, size in zip(stream_names, sizes):
            offsets.append(off)
            headers += stream_header(off, size, name)
            off += size
        root_len = 16 + len(version) + 4 + len(headers)
        # offsets were computed with off starting after headers; good.
    else:
        # offsets used dummy header length which equals real
        pass

    metadata = (
        _u32(0x424A5342)
        + _u16(1) + _u16(1)
        + _u32(0)
        + _u32(len(version))
        + version
        + _u16(0)
        + _u16(5)
        + headers
        + tilde
        + strings_buf
        + us_buf
        + guid_buf
        + blob_buf
    )

    # CLR header 72 bytes, then method bodies, then metadata
    # Place at section RVA = align
    section_rva = align
    clr_size = 72
    # method bodies immediately after CLR header
    hello_il = _u8((6 << 2) | 2) + b"\x72" + _u32(0x70000000 | us_hello) + b"\x2A"
    ctor_il = _u8((7 << 2) | 2) + b"\x02\x28" + _u32(0x0A000001) + b"\x2A"
    bodies = hello_il + ctor_il
    hello_rva = section_rva + clr_size
    ctor_rva = hello_rva + len(hello_il)
    meta_rva = ctor_rva + len(ctor_il)
    meta_rva = (meta_rva + 3) & ~3
    pad_before_meta = b"\x00" * (meta_rva - (hello_rva + len(bodies)))
    # rewrite method RVAs in #~ — find MethodDef rows
    # Easier: rebuild method rows with real RVAs
    method_hello = _u32(hello_rva) + _u16(0) + _u16(method_hello_flags) + _u16(s_hello) + _u16(blob_hello) + _u16(1)
    method_ctor = _u32(ctor_rva) + _u16(0) + _u16(method_ctor_flags) + _u16(s_ctor) + _u16(blob_ctor) + _u16(1)
    tilde_tables = module_row + typeref_row + typedef0 + typedef1 + method_hello + method_ctor + memberref + assembly + assemblyref
    tilde = (
        _u32(0)
        + _u8(2) + _u8(0)
        + _u8(0)
        + _u8(1)
        + _u64(valid)
        + _u64(0)
        + rowcounts
        + tilde_tables
    )
    tilde = _pad(tilde, 4)
    metadata = (
        _u32(0x424A5342)
        + _u16(1) + _u16(1)
        + _u32(0)
        + _u32(len(version))
        + version
        + _u16(0)
        + _u16(5)
        + headers
        + tilde
        + strings_buf
        + us_buf
        + guid_buf
        + blob_buf
    )

    clr = (
        _u32(72)
        + _u16(2) + _u16(5)
        + _u32(meta_rva)
        + _u32(len(metadata))
        + _u32(0) + _u32(0)  # resources
        + _u32(0)  # strong name
        + _u32(0) + _u32(0)
        + _u32(0) + _u32(0)
        + _u32(0)  # flags IL only
        + _u32(0x06000001)  # entrypoint token MethodDef#1 (unused for DLL)
        + _u32(0) * 8
    )
    clr = clr[:72]
    raw = bytearray(clr + bodies + pad_before_meta + metadata)
    raw = _pad(bytes(raw), align)

    dos = bytearray(0x80)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x80)
    coff = (
        b"PE\x00\x00"
        + _u16(0x14C)
        + _u16(1)
        + _u32(0)
        + _u32(0)
        + _u32(0)
        + _u16(0xE0)
        + _u16(0x2102)
    )
    opt = bytearray(0xE0)
    struct.pack_into("<H", opt, 0, 0x10B)
    struct.pack_into("<I", opt, 28, 0x400000)
    struct.pack_into("<I", opt, 32, align)
    struct.pack_into("<I", opt, 36, align)
    struct.pack_into("<H", opt, 40, 4)
    struct.pack_into("<H", opt, 48, 4)
    struct.pack_into("<I", opt, 56, align * 2)
    struct.pack_into("<I", opt, 60, align)
    struct.pack_into("<H", opt, 68, 3)
    struct.pack_into("<I", opt, 92, 16)
    # COM descriptor dir 14
    struct.pack_into("<I", opt, 96 + 14 * 8, section_rva)
    struct.pack_into("<I", opt, 96 + 14 * 8 + 4, 72)
    section = (
        b".text\x00\x00\x00"
        + _u32(len(raw))
        + _u32(align)
        + _u32(len(raw))
        + _u32(align)
        + _u32(0) + _u32(0) + _u16(0) + _u16(0)
        + _u32(0x60000020)
    )
    headers = _pad(bytes(dos) + coff + bytes(opt) + section, align)
    return bytes(headers + raw)
