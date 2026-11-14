# Daedalus for Gorilla Tag (Steam PC)

A clean-slate BepInEx IL2CPP plugin. It is a local headset for [Daedalus](https://astrovect.online): wake word, push-to-talk, lobby helper, and spoken replies. It is **not** the old Terminal tablet, and it is **not** a cheat menu.

Nothing here affects other players except an **explicit** report that opens Gorilla Tag’s own scoreboard report flow. Time of day and weather are local visuals. Outfit save/wear uses **your** cosmetics only. Lobby hop stays on the **same map**.

## Install

1. Install [BepInEx 6 IL2CPP](https://docs.bepinex.dev/) for Gorilla Tag (Steam).
2. Copy `Daedalus.dll` and `Daedalus.Gtag.Core.dll` into `BepInEx/plugins/Daedalus/`.
   GitHub Actions uploads those DLLs as the **Daedalus-Gtag** artifact. Build locally with `./gtag-mod/build.sh` or `gtag-mod/build.ps1`.
3. Optional: copy `assets/fonts` next to the DLLs (Orbitron + IBM Plex Sans, SIL OFL).
4. Launch the game once so `BepInEx/config/online.astrovect.daedalus.gtag.cfg` is created.
5. Set:

```
[Daedalus]
ServerUrl = https://astrovect.online
ApiKey = dk_your_personal_key
Voice = nadine
WakeWord = true
PushToTalk = LeftControl
MenuKey = Tab
```

Create the key in astrovect.online Settings. **Plus or above** is required (Talk / `daedalus-speech`). Premium and higher answer with Daedalus 1.2. Never put OpenRouter, Muse, or HeyGen keys in this config. Those stay on the server.

## Voice

1. A **tiny local** Windows Speech (SAPI) keyword grammar listens only for **Daedalus** / **Hey Daedalus**. That is a CFG matcher already on Steam PC — not Whisper, not Vosk, not an ONNX encoder. CPU stays low until the keyword fires.
2. After wake, the plugin records until silence and sends one WAV to the server.
3. Hold **Left Control** (or the on-screen **Push to talk** pill) if SAPI is missing.
4. Server pipeline, **one request** (`POST /api/v1/gtag/turn`):
   - Muse Voice Transcribe 1.0 on OpenRouter
   - Daedalus 1.2 writes the spoken reply and any actions (Plus falls back to the existing speech writer)
   - HeyGen TTS (`heygen/heygen-voice-1-turbo:free` by default) via the existing OpenRouter speech helper
5. The plugin plays the returned audio. Streaming the TTS bytes while they are still being generated is not used: HeyGen finishes, then the JSON includes a `data:audio/...;base64,...` payload (same shape as Daedalus Speech). Markdown is stripped before playback.

Startup: the plugin checks the server health route and the microphone, then says **Online** and shows a notification, or a clear error.

## Commands

Free conversation always works. 1.2 also infers intent from the player’s own words. Local synonym banks (partial):

| Action | Examples |
| --- | --- |
| Save outfit *n* | save outfit 1, store this look in slot 2, remember outfit 3, pin loadout 1 |
| Wear outfit *n* | wear outfit 1, equip slot 2, load outfit 3, put on my saved outfit |
| Time (local) | make it night, daytime, evening, dawn, reset time, flip night on |
| Weather (local) | make it rain, stop the rain, sunny, clear weather, normal weather |
| New lobby (same map) | new lobby, hop lobby, another lobby, next room, fresh lobby, lobby hop |
| Report (explicit only) | report Alice, report Bob for toxicity, flag Sam for hate speech |
| Who’s here | who’s here, room summary, lobby code, who looks likely modded |
| Session stats | session stats, time played, how many lobbies, times tagged |

Report reasons the game documents on the scoreboard: **cheating** (default), **toxicity**, **hate speech**. The plugin also tries every reason button the live scoreboard actually exposes. It never reports you. If the name matches nobody or several people, it asks instead of acting. Reports are never automatic.

Mod checker: on join and about every 8s, read **broadcast** Photon custom properties / mod tags. If tags are present, a notification says the player is **likely modded** (never “cheating”). Daedalus can explain those flags from the lobby snapshot. Report-only; other players are not touched.

## UI

Black / gray / white, rounded cards and pill buttons. Logo in the header, startup popup, and notices. White ring: pulses while listening, spins while thinking. **Tab** opens the room / stats / outfits panel.

Notifications are a small stack written for this plugin (slide in, auto-fade). **notifilib / hamburbur is not included.** Hamburbur is a cheat/grief menu; we did not vendor or port it.

Fonts: Orbitron Bold (titles) and IBM Plex Sans (body), both SIL Open Font License. License files are in `assets/fonts/`.

## Server env (Render)

Reuse the existing speech umbrella. Typical variables (already used by Talk):

| Variable | Purpose |
| --- | --- |
| `OPENROUTER_API_KEY` | Muse transcription + 1.2 + HeyGen TTS through OpenRouter. **Required** for voice. |
| `SPEECH_TTS_MODEL` | Default `heygen/heygen-voice-1-turbo:free` |
| `SPEECH_TTS_FALLBACK` | Default `fish-audio/s2.1-pro-free:free` |
| `SPEECH_TTS_VOICE` | Default `nadine` |
| `OPENROUTER_MODEL_12` | Daedalus 1.2 writer (existing 1.2 route; not `PAID_CODING_MODEL`) |
| `APP_URL` | OpenRouter referer, already used |

There is no separate HeyGen secret. If OpenRouter’s HeyGen id is unset or fails, TTS falls back to Fish Audio. The turn still returns spoken text if TTS misses.

New routes (personal `dk_` key, Plus+):

- `GET /api/v1/gtag/health`
- `POST /api/v1/gtag/turn` — JSON `{ "audio": "<base64 wav>", "format": "wav", "game": { ... } }` or `{ "message": "who's here?", "game": { ... } }`

The `game` object is the existing lobby snapshot (`map`, `players`, `mods`, plus `lobby_code`, `local_name`, `stats`). Do not send positions.

## Build

```bash
./gtag-mod/build.sh          # Linux, .NET 8
gtag-mod/build.ps1           # Windows
```

CI: `.github/workflows/gtag-mod.yml` produces the plugin DLLs as artifacts. Compile-time Unity/BepInEx references are **stubs** so the solution builds without game files. In-game, BepInEx supplies the real Unity and BepInEx assemblies with the same names (`UnityEngine.CoreModule`, `BepInEx.Unity.IL2CPP`, …). Game types (Photon, cosmetics, scoreboard) are resolved with reflection so this repo never ships Gorilla Tag assemblies or event codes.

## What this will not do

- No fly, speed, tag aura, crash, kick, ESP, or any grief tool
- No reporting without the player asking
- No map change on lobby hop
- No provider keys or transcripts in logs
