"""Authenticated chunked upload spool.

Per-file transport ceiling is 1_000_000_000 bytes (decimal 1 GB). That is not
an archive, decompiler, compiler, or model-context budget. Chunks are streamed
to disk; the whole file is never held as one Python bytes object, data URL, or
reread-cache entry.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import threading
import time
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

# Decimal 1 GB as specified. Exact boundary is allowed; 1 byte more is not.
MAX_FILE_BYTES = 1_000_000_000
CHUNK_MAX_BYTES = 4 * 1024 * 1024
MAX_UPLOAD_FILES = 10
MAX_BATCH_BYTES = MAX_FILE_BYTES
MAX_SESSIONS_GLOBAL = 8
MAX_SESSIONS_PER_USER = 2
MAX_SPOOL_GLOBAL_BYTES = 4 * MAX_FILE_BYTES
MAX_SPOOL_USER_BYTES = MAX_FILE_BYTES
MIN_FREE_DISK_BYTES = 512 * 1024 * 1024
SESSION_TTL_S = 15 * 60
STREAM_READ = 64 * 1024
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

_LOCK = threading.Lock()
_SESSIONS: Dict[str, Dict[str, Any]] = {}


def spool_root() -> str:
    raw = (os.getenv("DAEDALUS_UPLOAD_SPOOL") or "").strip()
    if raw:
        root = os.path.abspath(raw)
    else:
        root = os.path.join(tempfile.gettempdir(), "daedalus-upload-spool")
    os.makedirs(root, mode=0o700, exist_ok=True)
    return root


def _now() -> float:
    return time.time()


def _safe_filename(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)[:180]
    return base or "upload.bin"


def _session_path(token: str) -> str:
    if not TOKEN_RE.match(token or ""):
        raise ValueError("invalid session token")
    return os.path.join(spool_root(), token, "payload")


def _disk_free(path: str) -> int:
    try:
        return int(shutil.disk_usage(path).free)
    except OSError:
        return 0


def _expire_locked(now: Optional[float] = None) -> None:
    now = _now() if now is None else now
    stale = [tok for tok, row in _SESSIONS.items() if now - float(row.get("updated") or 0) > SESSION_TTL_S]
    for tok in stale:
        _drop_locked(tok)


def _drop_locked(token: str) -> None:
    row = _SESSIONS.pop(token, None)
    folder = os.path.join(spool_root(), token)
    shutil.rmtree(folder, ignore_errors=True)
    return None if row is None else None


def _user_bytes_locked(user_id: int, skip: str = "") -> int:
    total = 0
    for tok, row in _SESSIONS.items():
        if tok == skip:
            continue
        if int(row.get("user_id") or 0) == int(user_id):
            total += int(row.get("declared") or 0)
    return total


def _global_bytes_locked(skip: str = "") -> int:
    return sum(int(row.get("declared") or 0) for tok, row in _SESSIONS.items() if tok != skip)


def _user_session_count_locked(user_id: int) -> int:
    return sum(1 for row in _SESSIONS.values() if int(row.get("user_id") or 0) == int(user_id))


def limits_public() -> Dict[str, int]:
    return {
        "max_file_bytes": MAX_FILE_BYTES,
        "max_files": MAX_UPLOAD_FILES,
        "max_batch_bytes": MAX_BATCH_BYTES,
        "chunk_max_bytes": CHUNK_MAX_BYTES,
        "session_ttl_s": SESSION_TTL_S,
    }


def too_large_message(size: Optional[int] = None) -> str:
    extra = f" This file is {int(size):,} bytes." if size is not None and size > MAX_FILE_BYTES else ""
    return (
        "Each file must be 1 GB (1,000,000,000 bytes) or smaller."
        + extra
        + " Larger inputs are rejected before they are stored or sent to the model."
    )


def capacity_error(user_id: int, extra: int) -> Optional[str]:
    with _LOCK:
        _expire_locked()
        if _user_session_count_locked(user_id) >= MAX_SESSIONS_PER_USER:
            return "You already have the maximum number of unfinished uploads. Finish or cancel one first."
        if len(_SESSIONS) >= MAX_SESSIONS_GLOBAL:
            return "The server is at its unfinished-upload capacity. Try again in a few minutes."
        if _user_bytes_locked(user_id) + extra > MAX_SPOOL_USER_BYTES:
            return "Unfinished uploads for your account can total at most 1 GB (1,000,000,000 bytes). Finish or cancel the current upload."
        if _global_bytes_locked() + extra > MAX_SPOOL_GLOBAL_BYTES:
            return "The server does not have spare upload quota for a file that large right now. Other users' uploads were not removed."
        free = _disk_free(spool_root())
        if free < extra + MIN_FREE_DISK_BYTES:
            return "The server does not have enough free disk for that upload. Other users' uploads were not removed."
    return None


def create_session(user_id: int, conv_id: int, filename: str, size: int, content_type: str = "", sha256: str = "") -> Dict[str, Any]:
    size = int(size)
    if size < 0:
        return {"ok": False, "status": 400, "error": "Declared size is invalid."}
    if size > MAX_FILE_BYTES:
        return {"ok": False, "status": 413, "error": too_large_message(size)}
    if size == 0:
        return {"ok": False, "status": 400, "error": "Empty files are not stored as a 1 GB upload session."}
    if int(user_id or 0) <= 0 or int(conv_id or 0) <= 0:
        return {"ok": False, "status": 400, "error": "Upload sessions are scoped to a signed-in user and conversation."}
    cap_err = capacity_error(int(user_id), size)
    if cap_err:
        return {"ok": False, "status": 507, "error": cap_err}
    import secrets
    token = secrets.token_urlsafe(18)
    folder = os.path.join(spool_root(), token)
    try:
        os.makedirs(folder, mode=0o700, exist_ok=False)
        payload = os.path.join(folder, "payload")
        fd = os.open(payload, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except FileExistsError:
        return {"ok": False, "status": 500, "error": "Could not allocate an upload session."}
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        return {"ok": False, "status": 507, "error": "The server could not create spool storage for that upload."}
    row = {
        "token": token,
        "user_id": int(user_id),
        "conv_id": int(conv_id),
        "filename": _safe_filename(filename),
        "content_type": (content_type or "")[:120],
        "declared": size,
        "received": 0,
        "next_index": 0,
        "sha256_expect": (sha256 or "").strip().lower(),
        "hasher": hashlib.sha256(),
        "created": _now(),
        "updated": _now(),
        "finalized": False,
        "path": payload,
        "last_chunk_digest": "",
        "last_index": -1,
    }
    with _LOCK:
        _expire_locked()
        if _user_session_count_locked(int(user_id)) >= MAX_SESSIONS_PER_USER or len(_SESSIONS) >= MAX_SESSIONS_GLOBAL:
            shutil.rmtree(folder, ignore_errors=True)
            return {"ok": False, "status": 507, "error": "The server is at its unfinished-upload capacity. Other users' uploads were not removed."}
        _SESSIONS[token] = row
    return {"ok": True, "status": 200, "token": token, "filename": row["filename"], "max_file_bytes": MAX_FILE_BYTES, "chunk_max_bytes": CHUNK_MAX_BYTES}


def get_session(token: str, user_id: int) -> Optional[Dict[str, Any]]:
    with _LOCK:
        _expire_locked()
        row = _SESSIONS.get(token or "")
        if not row or int(row.get("user_id") or 0) != int(user_id):
            return None
        return row


def cancel_session(token: str, user_id: int) -> bool:
    with _LOCK:
        _expire_locked()
        row = _SESSIONS.get(token or "")
        if not row or int(row.get("user_id") or 0) != int(user_id):
            return False
        _drop_locked(token)
        return True


def _write_chunk_bytes(row: Dict[str, Any], data: bytes, index: int) -> Dict[str, Any]:
    if row.get("finalized"):
        return {"ok": False, "status": 409, "error": "That upload session is already finished."}
    if index == row["last_index"] and index >= 0:
        digest = hashlib.sha256(data).hexdigest()
        if digest == row.get("last_chunk_digest"):
            return {"ok": True, "status": 200, "received": int(row["received"]), "next_index": int(row["next_index"]), "replayed": True}
        return {"ok": False, "status": 409, "error": "Repeated chunk index did not match the bytes already stored."}
    if index != int(row["next_index"]):
        return {"ok": False, "status": 409, "error": f"Chunks must be sent in order. Expected index {row['next_index']}."}
    incoming = len(data)
    if incoming > CHUNK_MAX_BYTES:
        return {"ok": False, "status": 413, "error": f"Each chunk must be {CHUNK_MAX_BYTES} bytes or smaller."}
    if incoming <= 0:
        return {"ok": False, "status": 400, "error": "Empty chunks are not accepted."}
    new_total = int(row["received"]) + incoming
    if new_total > int(row["declared"]):
        return {"ok": False, "status": 413, "error": "Chunk would exceed the declared file size."}
    if new_total > MAX_FILE_BYTES:
        return {"ok": False, "status": 413, "error": too_large_message(new_total)}
    path = row["path"]
    try:
        with open(path, "ab") as fh:
            fh.write(data)
    except OSError:
        return {"ok": False, "status": 507, "error": "The server could not write that chunk to spool storage."}
    row["hasher"].update(data)
    row["received"] = new_total
    row["last_index"] = index
    row["last_chunk_digest"] = hashlib.sha256(data).hexdigest()
    row["next_index"] = index + 1
    row["updated"] = _now()
    return {"ok": True, "status": 200, "received": new_total, "next_index": row["next_index"]}


def accept_chunk_bytes(token: str, user_id: int, index: int, data: bytes, content_length: Optional[int] = None) -> Dict[str, Any]:
    if content_length is not None:
        if content_length < 0 or content_length > CHUNK_MAX_BYTES:
            return {"ok": False, "status": 413, "error": f"Each chunk must be {CHUNK_MAX_BYTES} bytes or smaller."}
        if len(data) != content_length:
            return {"ok": False, "status": 400, "error": "Content-Length did not match the chunk body."}
    if len(data) > CHUNK_MAX_BYTES:
        return {"ok": False, "status": 413, "error": f"Each chunk must be {CHUNK_MAX_BYTES} bytes or smaller."}
    with _LOCK:
        _expire_locked()
        row = _SESSIONS.get(token or "")
        if not row or int(row.get("user_id") or 0) != int(user_id):
            return {"ok": False, "status": 404, "error": "Upload session not found."}
        return _write_chunk_bytes(row, data, int(index))


async def accept_chunk_stream(
    token: str,
    user_id: int,
    index: int,
    stream: AsyncIterator[bytes],
    content_length: Optional[int] = None,
) -> Dict[str, Any]:
    if content_length is not None:
        if content_length < 0 or content_length > CHUNK_MAX_BYTES:
            # Drain is skipped: caller should not have started a huge body.
            return {"ok": False, "status": 413, "error": f"Each chunk must be {CHUNK_MAX_BYTES} bytes or smaller."}
    buf = bytearray()
    async for part in stream:
        if not part:
            continue
        if content_length is not None and len(buf) + len(part) > content_length:
            return {"ok": False, "status": 400, "error": "Chunk body exceeded the declared Content-Length."}
        if len(buf) + len(part) > CHUNK_MAX_BYTES:
            return {"ok": False, "status": 413, "error": f"Each chunk must be {CHUNK_MAX_BYTES} bytes or smaller."}
        buf.extend(part)
    if content_length is not None and len(buf) != content_length:
        return {"ok": False, "status": 400, "error": "Content-Length did not match the chunk body."}
    return accept_chunk_bytes(token, user_id, index, bytes(buf), content_length=None)


def write_stream_to_path(readable, dest: str, cap: int) -> Tuple[int, str]:
    """Copy a file-like object to dest, stopping at cap+1. Returns (size, sha256). Raises ValueError if over cap."""
    hasher = hashlib.sha256()
    size = 0
    os.makedirs(os.path.dirname(dest), mode=0o700, exist_ok=True)
    with open(dest, "wb") as fh:
        while True:
            chunk = readable.read(STREAM_READ)
            if not chunk:
                break
            size += len(chunk)
            if size > cap:
                fh.write(chunk[: max(0, cap + 1 - (size - len(chunk)))])
                raise ValueError("too_large")
            hasher.update(chunk)
            fh.write(chunk)
    return size, hasher.hexdigest()


def simulate_received_sparse(token: str, user_id: int, already: int) -> Dict[str, Any]:
    """Test helper: pretends `already` zero bytes were received via a sparse file. Does not hash those zeros."""
    with _LOCK:
        row = _SESSIONS.get(token or "")
        if not row or int(row.get("user_id") or 0) != int(user_id):
            return {"ok": False, "status": 404, "error": "Upload session not found."}
        already = int(already)
        if already < 0 or already > int(row["declared"]) or already > MAX_FILE_BYTES:
            return {"ok": False, "status": 413, "error": too_large_message(already)}
        path = row["path"]
        fd = os.open(path, os.O_RDWR)
        try:
            os.ftruncate(fd, already)
        finally:
            os.close(fd)
        row["received"] = already
        row["next_index"] = 1 if already else 0
        row["last_index"] = 0 if already else -1
        row["updated"] = _now()
        return {"ok": True, "status": 200, "received": already}


def finalize_session(token: str, user_id: int, conv_id: int) -> Dict[str, Any]:
    with _LOCK:
        _expire_locked()
        row = _SESSIONS.get(token or "")
        if not row or int(row.get("user_id") or 0) != int(user_id):
            return {"ok": False, "status": 404, "error": "Upload session not found."}
        if int(row.get("conv_id") or 0) != int(conv_id):
            return {"ok": False, "status": 403, "error": "That upload session belongs to a different conversation."}
        if row.get("finalized"):
            return {
                "ok": True,
                "status": 200,
                "path": row["path"],
                "filename": row["filename"],
                "size": int(row["received"]),
                "sha256": row.get("sha256") or "",
                "content_type": row.get("content_type") or "",
                "replayed": True,
            }
        received = int(row["received"])
        declared = int(row["declared"])
        if received != declared:
            return {
                "ok": False,
                "status": 400,
                "error": f"Upload incomplete: received {received:,} of {declared:,} declared bytes.",
            }
        if received > MAX_FILE_BYTES:
            _drop_locked(token)
            return {"ok": False, "status": 413, "error": too_large_message(received)}
        digest = row["hasher"].hexdigest()
        expect = row.get("sha256_expect") or ""
        if expect and expect != digest:
            _drop_locked(token)
            return {"ok": False, "status": 400, "error": "Upload integrity check failed (sha256 mismatch). The spool was discarded."}
        try:
            st = os.stat(row["path"])
        except OSError:
            _drop_locked(token)
            return {"ok": False, "status": 500, "error": "Upload spool is missing after transfer."}
        if st.st_size != received and not _sparse_ok(st.st_size, received):
            _drop_locked(token)
            return {"ok": False, "status": 500, "error": "Upload spool size did not match the received byte count."}
        row["finalized"] = True
        row["sha256"] = digest
        row["updated"] = _now()
        return {
            "ok": True,
            "status": 200,
            "path": row["path"],
            "filename": row["filename"],
            "size": received,
            "sha256": digest,
            "content_type": row.get("content_type") or "",
            "replayed": False,
        }


def _sparse_ok(st_size: int, received: int) -> bool:
    return st_size == received


def release_session(token: str, user_id: int) -> None:
    with _LOCK:
        row = _SESSIONS.get(token or "")
        if not row or int(row.get("user_id") or 0) != int(user_id):
            return
        _drop_locked(token)


def read_prefix(path: str, cap: int) -> Tuple[bytes, bool, int]:
    """Read at most `cap` bytes. Returns (head, truncated, total_size)."""
    try:
        total = int(os.path.getsize(path))
    except OSError:
        return b"", False, 0
    with open(path, "rb") as fh:
        head = fh.read(max(0, int(cap)))
    return head, total > cap, total


async def spool_starlette_upload(upload_file, cap: int = MAX_FILE_BYTES) -> Dict[str, Any]:
    """Stream a Starlette UploadFile to a one-shot spool without holding the whole body in RAM."""
    import secrets
    token = secrets.token_urlsafe(18)
    folder = os.path.join(spool_root(), "direct-" + token)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    dest = os.path.join(folder, "payload")
    hasher = hashlib.sha256()
    size = 0
    try:
        with open(dest, "wb") as fh:
            while True:
                chunk = await upload_file.read(STREAM_READ)
                if not chunk:
                    break
                size += len(chunk)
                if size > cap:
                    shutil.rmtree(folder, ignore_errors=True)
                    return {"ok": False, "error": too_large_message(size), "status": 413}
                hasher.update(chunk)
                fh.write(chunk)
        return {
            "ok": True,
            "path": dest,
            "size": size,
            "sha256": hasher.hexdigest(),
            "filename": _safe_filename(getattr(upload_file, "filename", "") or "upload.bin"),
            "content_type": (getattr(upload_file, "content_type", "") or "")[:120],
            "folder": folder,
        }
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def drop_folder(folder: str) -> None:
    if not folder:
        return
    root = os.path.abspath(spool_root())
    target = os.path.abspath(folder)
    if target == root or not target.startswith(root + os.sep):
        return
    shutil.rmtree(target, ignore_errors=True)
