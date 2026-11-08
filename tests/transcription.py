"""Isolated route behavior: no database, provider credential, or network required."""
import ast
import asyncio
import base64
import io
import json
import math
import os
from pathlib import Path
import types
import wave

SOURCE = (Path(__file__).resolve().parents[1] / "main.py").read_text()
TREE = ast.parse(SOURCE)
NAMES = {"transcription_user", "validate_transcription_audio", "api_v1_transcribe", "transcription_has_speech", "pcm_has_speech", "pcm_mono_samples"}

class HTTPException(Exception):
    def __init__(self, status_code, detail):
        self.status_code, self.detail = status_code, detail

class Response:
    def __init__(self, body, status_code=200):
        self.body, self.status_code = body, status_code

class App:
    def post(self, path):
        assert path == "/api/v1/transcribe"
        return lambda fn: fn

class Client:
    payload = None
    fail = False
    def __init__(self, timeout):
        assert timeout == 60.0
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    async def post(self, url, **kwargs):
        assert url.endswith("/audio/transcriptions")
        Client.payload = kwargs
        if self.fail: raise RuntimeError("untrusted provider details")
        return types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"text": " hello lobby "})

USER = types.SimpleNamespace(id=42, plan="plus")
AUTH = []
def jwt_user(credentials, db):
    AUTH.append("session")
    if not credentials: raise HTTPException(401, "Not logged in")
    if credentials.credentials != "test-session": raise HTTPException(401, "Invalid token")
    return USER

def api_user(credentials, db):
    AUTH.append("personal")
    if credentials.credentials != "dk_test-personal": raise HTTPException(401, "Invalid API key")
    return USER, object()

ENV = dict(asyncio=asyncio, base64=base64, io=io, json=json, math=math, os=os,
    TRANSCRIBE_MAX_BYTES=25*1024*1024, TRANSCRIBE_MAX_SECONDS=60,
    TRANSCRIBE_FORMATS={"wav", "webm", "mp3", "ogg", "m4a"}, API_KEY_PREFIX="dk_",
    authenticate_personal_api_key=api_user, get_current_user=jwt_user,
    require_verified=lambda user: None, allowed_models_for_plan=lambda plan: ("daedalus-speech",) if plan != "free" else (),
    access_plan=lambda user: user.plan, HTTPException=HTTPException,
    app=App(), Depends=lambda arg: None, security=None, get_db=lambda: None,
    JSONResponse=Response, is_owner=lambda user: False, burst_allowed=lambda *args: True,
    API_KEY_PER_MINUTE=30, burst_response=lambda: Response({}, 429),
    httpx=types.SimpleNamespace(AsyncClient=Client))
# Postpone annotations so only the actual functions under test are imported.
module = ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)] +
    [n for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in NAMES], type_ignores=[])
exec(compile(ast.fix_missing_locations(module), "main.py", "exec"), ENV)

def wav(seconds=1, speech=False):
    data=io.BytesIO()
    frames=bytearray()
    count=int(seconds*16000)
    if speech:
        for i in range(count):
            sample=int(0.2*32767*math.sin(2*math.pi*440*i/16000))
            frames += int(sample).to_bytes(2, "little", signed=True)
    else:
        frames = b"\0\0" * count
    with wave.open(data,"wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(16000); f.writeframes(frames)
    return data.getvalue()

class Request:
    headers={"content-type":"application/json"}
    def __init__(self, payload): self.payload=payload
    async def stream(self): yield json.dumps(self.payload).encode()
    async def json(self): return self.payload

class MultipartRequest(Request):
    headers={"content-type":"multipart/form-data; boundary=test"}
    async def stream(self): yield b"bounded test multipart"
    def form(self, **kwargs):
        assert kwargs == {"max_files":1,"max_fields":4}
        class Form:
            async def __aenter__(self):
                class Audio:
                    filename="speech.wav"
                    async def read(self, limit):
                        assert limit==25*1024*1024+1
                        return wav(speech=True)
                return {"file":Audio()}
            async def __aexit__(self,*args): pass
        return Form()

async def check():
    route=ENV["api_v1_transcribe"]
    payload={"input_audio":{"data":base64.b64encode(wav(speech=True)).decode(),"format":"wav"}}
    for token in ("test-session","dk_test-personal"):
        result=await route(Request(payload),types.SimpleNamespace(credentials=token),None)
        assert result == {"text":"hello lobby"}
    assert AUTH == ["session","personal"]
    assert await route(MultipartRequest({}),types.SimpleNamespace(credentials="test-session"),None) == {"text":"hello lobby"}
    for raw in ("not-base64!", "data:audio/wav;base64," + payload["input_audio"]["data"]):
        try: await route(Request({"data":raw,"format":"wav"}),types.SimpleNamespace(credentials="test-session"),None)
        except HTTPException as error: assert error.status_code==400
        else: raise AssertionError("invalid base64 accepted")
    assert not Client.payload["json"]["input_audio"]["data"].startswith("data:")
    assert Client.payload["json"]["model"] == "meta/muse-voice-transcribe-1.0"
    saved=Client.payload
    silent={"input_audio":{"data":base64.b64encode(wav()).decode(),"format":"wav"}}
    assert await route(Request(silent),types.SimpleNamespace(credentials="test-session"),None) == {"text":""}
    assert Client.payload is saved
    for token, status in ((None,401),("invalid",401),("dk_revoked",401)):
        try: await route(Request(payload),None if token is None else types.SimpleNamespace(credentials=token),None)
        except HTTPException as error: assert error.status_code == status
        else: raise AssertionError("unauthenticated request accepted")
    USER.plan="free"
    try: await route(Request(payload),types.SimpleNamespace(credentials="test-session"),None)
    except HTTPException as error: assert error.status_code==403
    else: raise AssertionError("plan gate missing")
    USER.plan="plus"
    for data, fmt, status in ((wav(61),"wav",413),(b"broken","wav",400),(wav(),"exe",400),(b"", "wav",413)):
        try: ENV["validate_transcription_audio"](data,fmt)
        except HTTPException as error: assert error.status_code==status
        else: raise AssertionError("invalid audio accepted")
    Client.fail=True
    result=await route(Request(payload),types.SimpleNamespace(credentials="test-session"),None)
    assert result.status_code==502 and "untrusted" not in str(result.body)
    assert "model" not in str(result.body)

if __name__ == "__main__":
    # Isolated mock environment, never reads a real key.
    old=os.environ.pop("OPENROUTER_API_KEY",None)
    os.environ["OPENROUTER_API_KEY"]="unit-test-placeholder"
    try: asyncio.run(check())
    finally:
        os.environ.pop("OPENROUTER_API_KEY",None)
        if old is not None: os.environ["OPENROUTER_API_KEY"]=old
    page=(Path(__file__).resolve().parents[1]/"templates/index.html").read_text()
    assert 'fetch("/api/v1/transcribe"' in page and 'headers: authHeaders()' in page
    assert "queueHeardFinal(samples, heardSampleRate, voskText)" in page
    assert "startBrowserAudioCapture(liveListenGeneration)" in page
    assert "liveFinalPending" in page and "liveListenGeneration" in page
    assert "whisper-base.en" not in page
    assert "function hasSpokenAudio" in page and "recentSpokenAudio" in page
    assert 'if (typeof data.text === "string") return data.text.replace' in page
    print("PASS transcription authentication, plan, validation, forwarding, safe errors, and Talk integration")
