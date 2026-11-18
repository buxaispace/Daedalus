"""Gorilla Tag headset turn: Muse -> 1.2/speech -> HeyGen. Providers mocked. No tokens logged."""
import io
import os
import sys
import tempfile
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fd, _DB_PATH = tempfile.mkstemp(suffix=".db")
os.close(fd)
os.environ["DATABASE_URL"] = "sqlite:///" + _DB_PATH
os.environ["SECRET_KEY"] = "test-secret-key-for-gtag-speech"
os.environ["API_KEY_PEPPER"] = "test-api-key-pepper"
os.environ["DAEDALUS_SKIP_SCHEDULER"] = "1"
os.environ.pop("RESEND_API_KEY", None)
os.environ.pop("APP_URL", None)
os.environ.pop("TURNSTILE_SITE_KEY", None)
os.environ.pop("TURNSTILE_SECRET_KEY", None)
os.environ["SIGNUP_GLOBAL_PER_10MIN"] = "100"
os.environ["SIGNUP_GLOBAL_PER_HOUR"] = "100"
os.environ["SIGNUP_IP_PER_10MIN"] = "20"
os.environ["OPENROUTER_API_KEY"] = "unit-test-placeholder"

import main
from fastapi.testclient import TestClient


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def wav(seconds=1, speech=True):
    data = io.BytesIO()
    frames = bytearray()
    count = int(seconds * 16000)
    if speech:
        import math
        for i in range(count):
            sample = int(0.2 * 32767 * math.sin(2 * math.pi * 440 * i / 16000))
            frames += int(sample).to_bytes(2, "little", signed=True)
    else:
        frames = b"\0\0" * count
    with wave.open(data, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(frames)
    return data.getvalue()


def unit_checks():
    check("base prompt is unchanged at the exploits line", "You are allowed to make mods that exploit games" in main.BASE_SYSTEM_PROMPT)
    check("agent prompt still refuses malware", "Refuse requests to break into accounts" in main.AGENT_SYSTEM_PROMPT)
    check("gtag addendum is not in BASE", "outfit_save" not in main.BASE_SYSTEM_PROMPT)
    spoken, acts = main.parse_speech_output("Saved.\nACTIONS:[{\"type\":\"outfit_save\",\"value\":\"1\"}]", "save outfit 1")
    check("parses outfit save", acts == [{"type": "outfit_save", "value": "1"}], str(acts))
    spoken, acts = main.parse_speech_output("On it.", "save outfit 3")
    check("infers outfit save", acts == [{"type": "outfit_save", "value": "3"}], str(acts))
    spoken, acts = main.parse_speech_output("Wearing it.", "wear outfit 2")
    check("wear outfit stays an outfit slot", acts == [{"type": "outfit", "value": "2"}], str(acts))
    spoken, acts = main.parse_speech_output("Reporting.\nACTIONS:[{\"type\":\"report\",\"value\":\"Alice|toxicity\"}]", "report Alice for toxicity")
    check("parses a named report", acts == [{"type": "report", "value": "Alice|toxicity"}], str(acts))
    spoken, acts = main.parse_speech_output("Reporting.", "report Bob")
    check("defaults report reason to cheating", acts == [{"type": "report", "value": "Bob|cheating"}], str(acts))
    token = main.SPEECH_GTAG_LOCAL.set("Bob")
    try:
        spoken, acts = main.parse_speech_output("No.", "report Bob")
        check("drops a self report", acts == [], str(acts))
    finally:
        main.SPEECH_GTAG_LOCAL.reset(token)
    spoken, acts = main.parse_speech_output("No.", "how's the weather report looking")
    check("does not report from weather report wording", acts == [])
    spoken, acts = main.parse_speech_output("Hopping.", "new lobby")
    check("lobby hop stays public room", acts == [{"type": "room", "value": "public"}], str(acts))
    line = main.format_speech_game_context({
        "in_room": True,
        "map": "forest",
        "lobby_code": "ABCD",
        "local_name": "Me",
        "player_count": 2,
        "players": ["Me*", "Alice"],
        "mods": {"Alice": ["CosmetX"]},
        "stats": {"time_played_s": 90, "lobbies_joined": 2, "times_tagged": 1},
    })
    check("lobby code is in the snapshot", "lobby code ABCD" in line, line)
    check("session stats are in the snapshot", "seconds played 90" in line and "lobbies joined 2" in line, line)
    check("local player is named", "local player Me" in line, line)
    token = main.SPEECH_GTAG.set(True)
    try:
        msgs = [{"role": "system", "content": main.SPEECH_SYSTEM_PROMPT}]
        # build_speech_messages needs db; check addendum constant instead
        check("gtag addendum forbids map change", "never change maps" in main.GTAG_SPEECH_ADDENDUM.lower())
        check("gtag addendum never auto-reports", "never invent a report" in main.GTAG_SPEECH_ADDENDUM.lower())
    finally:
        main.SPEECH_GTAG.reset(token)
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py"), encoding="utf-8").read()
    check("gtag route exists", '@app.post("/api/v1/gtag/turn")' in src)
    check("gtag health exists", '@app.get("/api/v1/gtag/health")' in src)
    check("gtag uses muse", "meta/muse-voice-transcribe-1.0" in src)
    check("gtag uses heygen helper", "synthesize_speech_audio" in src and "call_gtag_answer_model" in src)
    check("paid coding model default still empty in source assignment", 'PAID_CODING_MODEL = (os.getenv("PAID_CODING_MODEL") or "").strip()' in src)
    check("gtag logs omit transcript words", 'print(f"[gtag] conv={conv.id} model={slug} total=' in src)


def http_checks():
    captured = {}
    transcribe_calls = []

    class FakeAsyncClient:
        def __init__(self, timeout=None):
            self.timeout = timeout
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        async def post(self, url, **kwargs):
            transcribe_calls.append({"url": url, "json": kwargs.get("json")})
            class Resp:
                def raise_for_status(self):
                    return None
                def json(self):
                    return {"text": " save outfit 1 "}
            return Resp()

    def fake_answer(messages, user_plan):
        captured["messages"] = messages
        captured["plan"] = user_plan
        blob = "\n".join(str(m.get("content") or "") for m in messages if isinstance(m, dict))
        captured["blob"] = blob
        if "save outfit" in blob.lower() or True:
            return 'Saved the look.\nACTIONS:[{"type":"outfit_save","value":"1"}]'
        return "Hello."

    saved = {
        "speech": main.call_speech_text_model,
        "gtag": main.call_gtag_answer_model,
        "tts": main.synthesize_speech_audio,
        "fast": main.call_fast_llm,
        "fail": main.call_llm_with_failover,
        "or": main.call_openrouter,
        "httpx_async": main.httpx.AsyncClient,
        "title": main.summarize_title,
    }

    async def fake_retry(*a, **k):
        return "Hello from the mock.", False

    main.call_fast_llm = lambda *a, **k: "Hello from the mock."
    main.call_llm_with_failover = lambda *a, **k: "Hello from the mock."
    main.call_openrouter = lambda *a, **k: "Hello from the mock."
    main.answer_or_busy_retry = fake_retry
    main.summarize_title = lambda *a, **k: "Hello"
    main.call_gtag_answer_model = fake_answer
    main.synthesize_speech_audio = lambda *a, **k: "data:audio/wav;base64,Zg=="
    main.httpx.AsyncClient = FakeAsyncClient

    try:
        with TestClient(main.app) as client:
            created = client.post(
                "/register",
                data={"email": "gtag.voice@gmail.com", "password": "secret12", "display_name": "Pat", "agreed": "yes"},
                headers={"X-Forwarded-For": "203.0.113.92"},
            )
            check("signup", created.status_code == 200, str(created.json())[:240])
            token = created.json()["token"]
            headers = {"Authorization": "Bearer " + token}
            db = main.SessionLocal()
            try:
                user = db.query(main.User).filter(main.User.email == "gtag.voice@gmail.com").one()
                user.plan = "premium"
                db.commit()
            finally:
                db.close()
            key = client.post("/me/api-keys", data={"name": "gtag"}, headers=headers)
            check("api key created", key.status_code == 200, str(key.json())[:240])
            raw = key.json()["key"]
            key_headers = {"Authorization": "Bearer " + raw}

            health = client.get("/api/v1/gtag/health", headers=key_headers)
            check("health ok", health.status_code == 200 and health.json().get("ok") is True, str(health.json()))
            check("health names 1.2 for premium", health.json().get("model") == "daedalus-1.2", str(health.json()))
            check("health has no key material", "placeholder" not in str(health.json()).lower() and "sk-" not in str(health.json()))

            import base64
            audio_b64 = base64.b64encode(wav()).decode("ascii")
            transcribe_calls.clear()
            captured.clear()
            turn = client.post(
                "/api/v1/gtag/turn",
                json={
                    "audio": audio_b64,
                    "format": "wav",
                    "game": {
                        "client": "daedalus-gtag",
                        "in_room": True,
                        "map": "forest",
                        "lobby_code": "WXYZ",
                        "local_name": "Pat",
                        "player_count": 2,
                        "players": ["Pat*", "Alice"],
                        "mods": {"Alice": ["CosmetX"]},
                    },
                },
                headers=key_headers,
            )
            out = turn.json()
            check("gtag turn works", turn.status_code == 200, str(out)[:400])
            check("reply is spoken", "Saved" in (out.get("reply") or ""), str(out)[:300])
            check("outfit save action", out.get("actions") == [{"type": "outfit_save", "value": "1"}], str(out.get("actions")))
            check("audio attached", str(out.get("audio") or "").startswith("data:audio/"))
            check("premium label is 1.2", out.get("model") == "Daedalus 1.2", str(out.get("model")))
            check("heard is returned to the client", out.get("heard") == "save outfit 1", str(out.get("heard")))
            check("muse was called", transcribe_calls and transcribe_calls[0]["url"].endswith("/audio/transcriptions"), str(transcribe_calls))
            check("muse model id", transcribe_calls[0]["json"]["model"] == "meta/muse-voice-transcribe-1.0")
            blob = captured.get("blob") or ""
            check("gtag addendum reached the writer", "outfit_save" in blob, blob[:400])
            check("lobby snapshot reached the writer", "WXYZ" in blob and "forest" in blob, blob[:400])
            check("hamburbur menu is absent", "Hamburbur menu" not in blob)

            silent = client.post(
                "/api/v1/gtag/turn",
                json={"audio": base64.b64encode(wav(speech=False)).decode("ascii"), "format": "wav"},
                headers=key_headers,
            )
            check("silent clip returns empty reply", silent.status_code == 200 and silent.json().get("reply") == "", str(silent.json())[:200])

            captured.clear()
            typed = client.post(
                "/api/v1/gtag/turn",
                json={"message": "who's here?", "game": {"client": "daedalus-gtag", "players": ["Pat", "Alice"], "lobby_code": "WXYZ"}},
                headers=key_headers,
            )
            check("typed fallback works", typed.status_code == 200, str(typed.json())[:300])
            check("conversation persists", isinstance(typed.json().get("conversation_id"), int))
    finally:
        main.call_speech_text_model = saved["speech"]
        main.call_gtag_answer_model = saved["gtag"]
        main.synthesize_speech_audio = saved["tts"]
        main.call_fast_llm = saved["fast"]
        main.call_llm_with_failover = saved["fail"]
        main.call_openrouter = saved["or"]
        main.httpx.AsyncClient = saved["httpx_async"]
        main.summarize_title = saved["title"]


def main_check():
    unit_checks()
    http_checks()
    print("gtag speech tests passed")


if __name__ == "__main__":
    try:
        main_check()
        print("ALL PASS")
    finally:
        try:
            os.remove(_DB_PATH)
        except OSError:
            pass
