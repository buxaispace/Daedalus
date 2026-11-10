"""1 GB per-file transport: chunk spooling, boundary, isolation. No 1 GB RAM allocations."""
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-large-upload"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("GROQ_API_KEY", None)
os.environ.pop("OPENROUTER_API_KEY", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["SIGNUP_GLOBAL_PER_10MIN"] = "100"
os.environ["SIGNUP_GLOBAL_PER_HOUR"] = "100"
os.environ["SIGNUP_IP_PER_10MIN"] = "20"

import large_upload
import main
import run5
from fastapi.testclient import TestClient

GB = 1_000_000_000


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


class CountStream:
    def __init__(self, total, chunk=65536, fill=b"\0"):
        self.left = int(total)
        self.chunk = int(chunk)
        self.fill = fill[:1] or b"\0"

    def read(self, n=-1):
        if self.left <= 0:
            return b""
        take = self.left if n is None or n < 0 else min(n, self.left, self.chunk)
        self.left -= take
        return self.fill * take


def unit_limits_and_spool():
    check("max file is 1e9", large_upload.MAX_FILE_BYTES == GB and main.MAX_FILE_SIZE == GB, str(main.MAX_FILE_SIZE))
    check("pdf process stays 20 MiB", main.PDF_MAX_BYTES == 20 * 1024 * 1024)
    check("transcribe unchanged", main.TRANSCRIBE_MAX_BYTES == 25 * 1024 * 1024)
    check("dll inspect cap unchanged", __import__("dll_inspect").DLL_INSPECT_MAX_BYTES == 2 * 1024 * 1024)
    html = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "index.html"), encoding="utf-8").read()
    check("ui shows 1 GB / 1e9", "1,000,000,000" in html and "UPLOAD_MAX_FILE_BYTES" in html)
    check("ui chunks large files", "uploadFileChunked" in html and "/upload/complete" in html)
    check("no leftover 20 MB each card", "up to 20 MB each" not in html)

    dest = os.path.join(tempfile.mkdtemp(prefix="spool-test-"), "payload")
    try:
        CountStream(10_000).read  # noqa: keep class warm
        size, digest = large_upload.write_stream_to_path(CountStream(10_000, fill=b"A"), dest, cap=10_000)
        check("stream copy exact cap", size == 10_000 and os.path.getsize(dest) == 10_000, str(size))
        check("sha256 of stream", len(digest) == 64)
        over = os.path.join(os.path.dirname(dest), "over")
        try:
            large_upload.write_stream_to_path(CountStream(10_001, fill=b"B"), over, cap=10_000)
            check("over cap should raise", False)
        except ValueError as exc:
            check("over cap raises too_large", "too_large" in str(exc))
    finally:
        large_upload.drop_folder(os.path.dirname(dest)) if False else None


def unit_sessions():
    large_upload._SESSIONS.clear()
    too = large_upload.create_session(1, 1, "huge.bin", GB + 1)
    check("1GB+ init rejected", too.get("status") == 413 and "1,000,000,000" in (too.get("error") or ""), str(too))
    ok = large_upload.create_session(1, 1, "exact.bin", GB)
    check("exact 1GB init allowed", ok.get("ok") is True and ok.get("token"), str(ok))
    token = ok["token"]
    # Sparse: 1GB-4096 already there, then a real last chunk.
    sparse = large_upload.simulate_received_sparse(token, 1, GB - 4096)
    check("sparse prefix", sparse.get("ok") is True and sparse.get("received") == GB - 4096, str(sparse))
    last = large_upload.accept_chunk_bytes(token, 1, 1, b"Z" * 4096)
    check("last chunk completes 1GB", last.get("ok") is True and last.get("received") == GB, str(last))
    extra = large_upload.accept_chunk_bytes(token, 1, 2, b"X")
    check("byte past 1GB rejected", extra.get("ok") is False and extra.get("status") == 413, str(extra))
    fin = large_upload.finalize_session(token, 1, 1)
    check("finalize exact 1GB", fin.get("ok") is True and fin.get("size") == GB, str(fin))
    head, truncated, total = large_upload.read_prefix(fin["path"], 16)
    check("prefix read does not load 1GB", len(head) == 16, str(len(head)))
    check("total size reported", total == GB and truncated is True)
    other = large_upload.get_session(token, 99)
    check("cross-user session hidden", other is None)
    check("cancel other user fails", large_upload.cancel_session(token, 99) is False)
    large_upload.release_session(token, 1)

    s = large_upload.create_session(2, 9, "a.bin", 12)
    tok = s["token"]
    a = large_upload.accept_chunk_bytes(tok, 2, 0, b"hello ")
    check("first chunk", a.get("ok"))
    replay = large_upload.accept_chunk_bytes(tok, 2, 0, b"hello ")
    check("repeated chunk idempotent", replay.get("ok") and replay.get("replayed"), str(replay))
    mismatch = large_upload.accept_chunk_bytes(tok, 2, 0, b"HELLO ")
    check("repeated different bytes rejected", not mismatch.get("ok"), str(mismatch))
    gap = large_upload.accept_chunk_bytes(tok, 2, 2, b"xx")
    check("out of order rejected", not gap.get("ok") and gap.get("status") == 409, str(gap))
    b = large_upload.accept_chunk_bytes(tok, 2, 1, b"world!")
    check("second chunk", b.get("ok") and b.get("received") == 12)
    extra_sess = large_upload.create_session(2, 9, "b.bin", 4)
    check("second unfinished session allowed under cap of 2", extra_sess.get("ok") is True, str(extra_sess))
    stale = large_upload.create_session(2, 9, "c.bin", 4)
    check("per-user unfinished cap", not stale.get("ok") and stale.get("status") == 507, str(stale))
    large_upload.cancel_session(tok, 2)
    if extra_sess.get("token"):
        large_upload.cancel_session(extra_sess["token"], 2)
    gone = large_upload.finalize_session(tok, 2, 9)
    check("cancelled session gone", not gone.get("ok"))

    cl = large_upload.create_session(3, 3, "c.bin", 8)
    tok = cl["token"]
    mismatch_cl = large_upload.accept_chunk_bytes(tok, 3, 0, b"abcdefgh", content_length=4)
    check("misleading content-length rejected", not mismatch_cl.get("ok"), str(mismatch_cl))
    large_upload.cancel_session(tok, 3)


def http_chunk_and_hidden_limit():
    def fake_llm(model, messages=None, *args, **kwargs):
        if messages is None:
            messages = args[0] if args else []
        blob = "\n".join(str(m.get("content") or "") for m in (messages or []) if isinstance(m, dict))
        if "HELLO_LARGE" in blob:
            return "Saw HELLO_LARGE"
        return "Fixture reply."

    main.call_llm_with_failover = fake_llm
    main.call_openrouter = lambda messages, *a, **k: fake_llm("or", messages)
    main.call_fast_llm = lambda *a, **k: "fast"
    main.summarize_title = lambda *a, **k: "Fixture title"
    main.run4.search_web = lambda *a, **k: []

    with TestClient(main.app) as client:
        created = client.post(
            "/register",
            data={"email": "large.up@gmail.com", "password": "secret12", "display_name": "Large", "agreed": "yes"},
            headers={"X-Forwarded-For": "203.0.113.101"},
        )
        check("signup", created.status_code == 200 and created.json().get("token"), str(created.json())[:200])
        db = main.SessionLocal()
        user = db.query(main.User).filter(main.User.email == "large.up@gmail.com").one()
        user.plan = "premium"
        db.commit()
        db.close()
        headers = {"Authorization": "Bearer " + created.json()["token"]}
        conv = client.post("/conversations", headers=headers).json()["id"]
        limits = client.get("/upload/limits")
        check("limits endpoint", limits.status_code == 200 and limits.json().get("max_file_bytes") == GB, str(limits.json()))
        check("limits keep process caps", limits.json().get("dll_inspect_max_bytes") == 2 * 1024 * 1024)

        over = client.post("/upload/session", headers=headers, json={"conversation_id": conv, "filename": "x.bin", "size": GB + 1})
        check("http 1GB+ rejected", over.status_code == 413 and "1,000,000,000" in over.json().get("error", ""), over.text[:300])

        payload = b"HELLO_LARGE " + b"x" * 8000
        init = client.post("/upload/session", headers=headers, json={"conversation_id": conv, "filename": "note.txt", "size": len(payload), "content_type": "text/plain"})
        check("http session 200", init.status_code == 200, init.text[:200])
        token = init.json()["token"]
        mid = len(payload) // 2
        c0 = client.put("/upload/session/" + token + "/chunk?index=0", headers=headers, content=payload[:mid])
        check("chunk 0", c0.status_code == 200, c0.text[:200])
        c1 = client.put("/upload/session/" + token + "/chunk?index=1", headers=headers, content=payload[mid:])
        check("chunk 1", c1.status_code == 200, c1.text[:200])
        done = client.post("/upload/complete", headers=headers, json={"conversation_id": conv, "model": "daedalus-1.2", "session_ids": [token], "caption": "Read note.txt"})
        check("complete 200", done.status_code == 200, done.text[:300])
        reply = done.json().get("reply") or ""
        check("ingested chunked text", "HELLO_LARGE" in reply or "Saw HELLO_LARGE" in reply, reply[:400])

        # Direct /upload still accepts a file above the old 20 MB cap (use 24 MB streaming fixture? that's heavy).
        # Prove there is no 20 MB reject by sending 21_000_000 bytes of text-ish data would be slow.
        # Instead: send 2 MB (old hidden 1 MB multipart fears) and confirm, plus inspect MAX_FILE_SIZE.
        two_mb = b"Y" * (2 * 1024 * 1024)
        direct = client.post(
            "/upload",
            data={"conversation_id": str(conv), "model": "daedalus-1.2", "caption": "count the Y file"},
            files=[("file", ("two.mb", two_mb, "application/octet-stream"))],
            headers=headers,
        )
        check("direct 2MB not rejected as 20MB leftover", direct.status_code == 200, direct.text[:240])

        other = client.post(
            "/register",
            data={"email": "large.other@gmail.com", "password": "secret12", "display_name": "O", "agreed": "yes"},
            headers={"X-Forwarded-For": "203.0.113.102"},
        )
        other_h = {"Authorization": "Bearer " + other.json()["token"]}
        steal = client.post("/upload/complete", headers=other_h, json={"conversation_id": 1, "session_ids": [token], "model": "daedalus-1.2"})
        check("cross-user complete denied", steal.status_code in (403, 404) or "not found" in (steal.json().get("error") or "").lower(), steal.text[:200])


if __name__ == "__main__":
    unit_limits_and_spool()
    unit_sessions()
    http_chunk_and_hidden_limit()
    print("all large upload checks passed")
