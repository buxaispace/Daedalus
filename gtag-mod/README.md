# Daedalus for Gorilla Tag (Steam PC)

A BepInEx **5 Mono** plugin (`BaseUnityPlugin`). It is a local headset for [Daedalus](https://astrovect.online): wake word, in-VR tablet, lobby helper, and spoken replies. It is **not** a cheat menu.

Steam Gorilla Tag still ships **Mono** (`MonoBleedingEdge`). Community mods such as JustAnotherModChecker and MangoCosmeticX load with BepInEx 5.4.x. This plugin matches that loader. It is **not** BepInEx 6 IL2CPP.

Nothing here affects other players except:

- an **explicit** report that opens Gorilla Tag’s own scoreboard report flow
- an **opt-in** Settings toggle that tries to play *your* Daedalus replies through Photon Voice (off by default)

Time of day and weather are local visuals. Outfit save/wear uses **your** cosmetics only. Lobby hop stays on the **same map**.

## Install

1. Install [BepInEx 5.4.x](https://docs.bepinex.dev/) (Mono / x64) for Gorilla Tag (Steam). The game folder should contain `MonoBleedingEdge` and `BepInEx/core/BepInEx.dll`.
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
PushToTalkEnabled = false
PushToTalk = LeftControl
MenuKey = F1
FollowUpListen = true
FollowUpSeconds = 4.5
ShareRepliesInLobby = false
DesktopMirror = true
```

Create the key in astrovect.online Settings. **Plus or above** is required (Talk / `daedalus-speech`). Premium and higher answer with Daedalus 1.2. Never put OpenRouter, Muse, or HeyGen keys in this config. Those stay on the server.

## Controls (VR first)

| Input | Action |
| --- | --- |
| **Left controller Y** | Toggle the world-space tablet (primary) |
| **MenuKey** (default F1) | Keyboard fallback (Unity Input System, not legacy Input) |
| Say **Daedalus** / **Hey Daedalus** | Hands-free listen (local Vosk). No PTT required. |
| After a reply | Mic stays open ~4.5s for a follow-up **without** the wake word |
| Tablet **Mic** | Start/stop listen from the Chat page |
| Tablet **Mute** / **Stop TTS** | Local playback only |
| Optional PTT | Only if `PushToTalkEnabled = true` (Left Control / V) |

The tablet is **hidden until Y**. It is a 0.35m × 0.25m panel at the left hand or 0.45m in front of the head. Finger poke the buttons. Pages: **Assistant**, **Commands**, **Room**, **Stats**, **Settings**. Toasts are 0.42m × 0.14m at 0.60m. The listen ring is 1.8cm and only shows while listening/thinking.

Chat shows a scrolling history of what you said and Daedalus’s replies. Room lists players, **likely modded** flags, and report buttons (default reason cheating; never self; ambiguous names ask instead of acting).

Look: black / gray / white, rounded panels, logo, Orbitron titles + IBM Plex Sans body.

## In-headset UI

Notifications, the listening/thinking ring, and reply captions are **world-space** (visible in the headset). OnGUI is only an optional **desktop mirror** (`DesktopMirror`).

Mocks (not in-game captures):

- [`docs/mocks/vr-tablet-chat.png`](docs/mocks/vr-tablet-chat.png)
- [`docs/mocks/vr-tablet-room.png`](docs/mocks/vr-tablet-room.png)
- [`docs/mocks/vr-hud.png`](docs/mocks/vr-hud.png)

## Voice

1. **Local Vosk** keyword spotting (grammar `daedalus` / `[unk]`) on the Unity microphone at 16 kHz. The small English model and `libvosk` download **once** into `BepInEx/config/Daedalus/vosk/` (not in the GitHub artifact). Audio is not sent to the server until after the wake word. If Vosk cannot start, a headset toast says to use the tablet **Mic** button.
2. After wake, the plugin records until silence and sends one WAV to `POST /api/v1/gtag/turn` (Muse transcribes).
3. After Daedalus replies, follow-up listen starts when local TTS finishes (so the reply is less likely to be captured as the next utterance).
4. Server pipeline, **one request** (`POST /api/v1/gtag/turn`): Muse transcribe → Daedalus 1.2 (Plus falls back) → HeyGen TTS.
5. The plugin plays the returned audio on a positional `AudioSource` on the local player. Markdown is stripped before playback.

Startup: health check + microphone, then **Online** in the headset, or a clear error.

### Lobby hear (optional)

`ShareRepliesInLobby` is **off** by default. When on, the plugin tries to set the local Photon Voice `Recorder` to the just-played Daedalus `AudioClip` and transmit. Only Daedalus replies you triggered are used. If the local player is muted, it skips. Other sounds are never sent.

**Limitation:** this is best-effort. Photon Voice may ignore clip input, the game may mix it poorly, or other clients may not hear it. If the recorder is missing, playback stays local. This was **not** verified in a live lobby.

## Commands

Free conversation always works. 1.2 also infers intent. Tablet Commands page mirrors the same local actions:

| Action | Examples |
| --- | --- |
| Save outfit *n* | save outfit 1, store this look in slot 2 |
| Wear outfit *n* | wear outfit 1, equip slot 2 |
| Time (local) | make it night, daytime, evening, dawn |
| Weather (local) | make it rain, sunny, clear weather |
| New lobby (same map) | new lobby, hop lobby, next room |
| Report (explicit only) | report Alice, report Bob for toxicity |
| Who’s here | who’s here, room summary |
| Session stats | session stats, time played |

Report reasons: **cheating** (default), **toxicity**, **hate speech**. Never reports you. Ambiguous names ask. Never automatic.

Mod checker: on join and about every 8s, read **broadcast** Photon custom properties. Flags are **likely modded**, never “cheating”. Report-only.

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

Routes (personal `dk_` key, Plus+):

- `GET /api/v1/gtag/health`
- `POST /api/v1/gtag/turn`

The turn JSON may include `heard` (what Muse transcribed) so the tablet can show chat history. Tokens, transcripts, and audio are not written to logs.

## Build

```bash
./gtag-mod/build.sh          # Linux, .NET 8
gtag-mod/build.ps1           # Windows
```

CI: `.github/workflows/gtag-mod.yml` produces the plugin DLLs as artifacts. The plugin compiles against **BepInEx.BaseLib / BepInEx.Core 5.4.21** and **UnityEngine.Modules 6000.2.9** from `nuget.bepinex.dev` (compile-only; those DLLs are not shipped). In-game, BepInEx 5.4.x supplies `BepInEx.dll` (`BaseUnityPlugin`) and the game supplies Unity. Game types are resolved with reflection so this repo never ships Gorilla Tag assemblies or event codes. CI checks that `Daedalus.dll` references BepInEx **5.4.x**, not stub `1.0.0.0`.

## What this will not do

- No fly, speed, tag aura, crash, kick, ESP, or any grief tool
- No reporting without the player asking
- No map change on lobby hop
- No provider keys or transcripts in logs
- No forcing other players to hear Daedalus unless you turn on ShareRepliesInLobby

## Untested in a live VR lobby

This change was compiled and unit-tested in CI. It was **not** run inside Gorilla Tag, a Quest Link / SteamVR headset, or a public lobby. Untested in live play:

- Y-button mapping on every controller (`leftControllerSecondaryButton`)
- Finger collider hits on the tablet (`GorillaTriggerColliderHandIndicator`)
- World-space TextMesh readability / follow distance
- SAPI wake word while the game has exclusive audio
- Follow-up window vs TTS bleed into the mic
- Photon Voice clip transmit (`ShareRepliesInLobby`)
- Official scoreboard report buttons on the current build
- Time/weather/cosmetics/hop reflection targets on the current patch
