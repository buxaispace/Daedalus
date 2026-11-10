"""Main-chat screen share and talk controls."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check(name, ok, detail=""):
    if not ok:
        raise SystemExit("FAIL " + name + (": " + detail if detail else ""))
    print("PASS " + name)


def main_check():
    page = open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()
    check("share button exists", 'id="share-screen-btn"' in page)
    check("talk button exists", 'id="talk-btn"' in page)
    check("call bar exists", 'id="call-bar"' in page and 'id="call-preview"' in page)
    check("uses display capture", "getDisplayMedia" in page)
    check("uses browser speech recognition", "webkitSpeechRecognition" in page and "SpeechRecognition" in page)
    check("has a firefox listener fallback", "startFallbackListening" in page and "vosk-browser" in page)
    check("hooks the firefox listener library", "window.Vosk" in page and "KaldiRecognizer(audioContext.sampleRate" in page)
    check("live turns keep the selected model", 'if (liveCallOn) return "daedalus-speech"' not in page)
    check("talk does not rewrite the picker slug to speech", "m === \"daedalus-speech\"" in page and "chosenModel" in page)
    apply_fn = page[page.find("function applyStreamPartial"):page.find("function finishStream")]
    check("streamed replies keep code fences", "Writing and checking the code" not in apply_fn and "slice(0, fi)" not in apply_fn, apply_fn[:240])
    check("plays returned speech audio", "data:audio/" in page and "playReplyAudio" in page)
    check("captures the live screen view", "screen.jpg" in page and "drawImage(callPreview" in page)
    check("sends a rolling live view", "captureLiveClip" in page and "screen.webm" in page and "startLiveRecorder(stream)" in page)
    check("does not add a public speech tab", 'id="tab-speech"' not in page)
    check("keeps existing model tabs", 'id="tab-1-0"' in page and 'id="tab-1-1v"' in page and 'id="tab-1-1"' in page)
    check("talk can barge in during playback", "function bargeInIfNeeded" in page and "fromTalk" in page)
    check("talk keeps listening while speaking", "function pauseListeningForPlayback" in page and "liveRecognition.stop()" not in page[page.find("function pauseListeningForPlayback"):page.find("function resumeListeningAfterPlayback")])
    check("talk sends after a short pause", "sendText({ fromTalk: true })" in page and ", 650)" in page)
    check("voice settings are in settings", 'id="speech-voice"' in page and 'id="speech-speed"' in page)
    check("talk sends the chosen voice", "appendSpeechFields" in page and "speech_voice" in page and 'form.append("speak", "1")' in page)
    check("uses a authenticated final listener", 'fetch("/api/v1/transcribe"' in page and "queueHeardFinal" in page)
    check("refines heard speech before sending", "resampleTo16k" in page and "concatFloat32" in page)
    check("does not write invented silence into the box", "function hasSpokenAudio" in page and "recentSpokenAudio" in page)
    print("live_call tests passed")


if __name__ == "__main__":
    main_check()
