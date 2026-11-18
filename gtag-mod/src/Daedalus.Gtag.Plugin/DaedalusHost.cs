using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Http;
using System.Threading.Tasks;
using BepInEx.Configuration;
using Daedalus.Gtag.Chat;
using Daedalus.Gtag.Commands;
using Daedalus.Gtag.Game;
using Daedalus.Gtag.Mods;
using Daedalus.Gtag.Net;
using Daedalus.Gtag.Notices;
using Daedalus.Gtag.Outfits;
using Daedalus.Gtag.Speech;
using Daedalus.Gtag.Stats;
using Daedalus.Gtag.Ui;
using Daedalus.Gtag.Voice;
using Daedalus.Gtag.VoiceRuntime;
using UnityEngine;

namespace Daedalus.Gtag
{
    public enum HeadsetState { Idle, Listening, Thinking }

    public sealed class DaedalusHost : MonoBehaviour
    {
        ConfigEntry<string> _server = null!;
        ConfigEntry<string> _key = null!;
        ConfigEntry<string> _voice = null!;
        ConfigEntry<bool> _wake = null!;
        ConfigEntry<bool> _pttOn = null!;
        ConfigEntry<KeyCode> _ptt = null!;
        ConfigEntry<KeyCode> _menuKey = null!;
        ConfigEntry<bool> _followUpOn = null!;
        ConfigEntry<float> _followSec = null!;
        ConfigEntry<bool> _share = null!;
        ConfigEntry<bool> _mirror = null!;

        readonly SessionStats _stats = new SessionStats();
        readonly ChatLog _chat = new ChatLog();
        readonly FollowUpListen _follow = new FollowUpListen();
        readonly MicRecorder _mic = new MicRecorder();
        OutfitStore _outfits = null!;
        DaedalusClient? _client;
        AudioPlayer? _player;
        VoskWakeWord? _wakeWord;
        VrHud? _hud;
        VrTablet? _tablet;
        int? _conversation;
        HeadsetState _state = HeadsetState.Idle;
        bool _pttHeld;
        float _ring;
        float _modCheckAt;
        string _lastRoom = "";
        readonly HashSet<string> _flagged = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        bool _wasInfected;
        bool _followPending;
        string _shareNote = "";

        void Awake()
        {
            try { DontDestroyOnLoad(gameObject); } catch (Exception e) { Safe.Warn("dontdestroy", e); }
            try
            {
                var cfg = Plugin.Instance.Config;
                _server = cfg.Bind("Daedalus", "ServerUrl", "https://astrovect.online", "Daedalus HTTPS origin. No provider keys.");
                _key = cfg.Bind("Daedalus", "ApiKey", "", "Personal API key (dk_...). Plus or above.");
                _voice = cfg.Bind("Daedalus", "Voice", "nadine", "HeyGen voice name on the server.");
                _wake = cfg.Bind("Daedalus", "WakeWord", true, "Hands-free local SAPI listener for Daedalus.");
                _pttOn = cfg.Bind("Daedalus", "PushToTalkEnabled", false, "Optional keyboard PTT. Off by default; wake word is primary.");
                _ptt = cfg.Bind("Daedalus", "PushToTalk", KeyCode.LeftControl, "Hold to talk when PushToTalkEnabled is true.");
                _menuKey = cfg.Bind("Daedalus", "MenuKey", KeyCode.F1, "Keyboard fallback to toggle the VR tablet. In VR, left-controller Y toggles it.");
                _followUpOn = cfg.Bind("Daedalus", "FollowUpListen", true, "After a reply, keep listening a few seconds with no wake word.");
                _followSec = cfg.Bind("Daedalus", "FollowUpSeconds", 4.5f, "Follow-up listen window.");
                _share = cfg.Bind("Daedalus", "ShareRepliesInLobby", false, "If true, try to play Daedalus replies through Photon Voice so nearby players can hear them. Off by default.");
                _mirror = cfg.Bind("Daedalus", "DesktopMirror", true, "Optional OnGUI copy on the desktop window. Headset UI is world-space.");
            }
            catch (Exception e) { Safe.Warn("config", e); }
            Safe.Run("outfits", () =>
            {
                var dir = Path.Combine(Application.persistentDataPath, "Daedalus");
                Directory.CreateDirectory(dir);
                _outfits = new OutfitStore(Path.Combine(dir, "outfits.txt"));
                Assets.WriteBundledFonts(Path.Combine(dir, "fonts"));
            });
            Safe.Run("theme", Theme.Ensure);
            Safe.Run("audio", () => _player = new AudioPlayer(gameObject));
            Safe.Run("client", RebuildClient);
            try { StartCoroutine(BootWake()); }
            catch (Exception e) { Safe.Warn("wake start", e); }
            try { StartCoroutine(StartupCheck()); }
            catch (Exception e) { Safe.Warn("startup", e); }
        }

        void EnsureUi()
        {
            if (_hud != null && _tablet != null) return;
            if (GameBridge.Head() == null && Time.unscaledTime < 3f) return;
            ShaderKit.Resolve();
            Safe.Run("theme", Theme.Ensure);
            if (_hud == null)
                Safe.Run("vr hud", () => _hud = new VrHud());
            if (_tablet == null)
            {
                Safe.Run("vr tablet", () =>
                {
                    _tablet = new VrTablet
                    {
                        Model = BuildModel,
                        OnMic = PushToTalkClick,
                        OnMute = ToggleMute,
                        OnStop = StopVoice,
                        OnCommand = RunPanelCommand,
                        OnReport = (name, reason) => ApplyActions(new List<SpeakAction> { new SpeakAction { Type = "report", Value = name + "|" + reason } }, ""),
                        OnToggle = ApplyToggle
                    };
                });
            }
        }

        void RestartWake()
        {
            try { StartCoroutine(BootWake()); }
            catch (Exception e) { Safe.Warn("wake restart", e); }
        }

        System.Collections.IEnumerator BootWake()
        {
            _wakeWord?.Dispose();
            _wakeWord = null;
            if (_wake == null || !_wake.Value) yield break;
            EnsureUi();
            _hud?.Push("Daedalus", "Preparing wake word (one-time download)…", NoticeKind.Info, 6f);
            yield return VoskInstaller.Ensure();
            _wakeWord = new VoskWakeWord();
            _wakeWord.Woke += OnWake;
            _wakeWord.Start();
            if (!_wakeWord.Available)
                _hud?.Push("Daedalus", "Wake word unavailable. Use the Mic button on the tablet.", NoticeKind.Warn, 8f);
            else
                _hud?.Push("Daedalus", "Say Daedalus.", NoticeKind.Info, 4f);
        }

        void RebuildClient()
        {
            var http = new HttpClient { Timeout = TimeSpan.FromSeconds(90) };
            if (_server == null) return;
            _client = new DaedalusClient(http, _server.Value, _key?.Value ?? "");
        }

        System.Collections.IEnumerator StartupCheck()
        {
            yield return new WaitForSeconds(1.2f);
            var micOk = false;
            try { micOk = Microphone.devices != null && Microphone.devices.Length > 0; }
            catch (Exception e) { Safe.Warn("mic devices", e); }
            EnsureUi();
            if (_client == null || _key == null || string.IsNullOrWhiteSpace(_key.Value))
            {
                _hud?.Push("Daedalus", "Add your dk_ API key in the config.", NoticeKind.Warn, 8f);
                yield break;
            }
            HealthResult? health = null;
            var task = _client.HealthAsync();
            while (!task.IsCompleted) yield return null;
            try { health = task.Result; }
            catch { health = new HealthResult { Error = "Could not reach the server." }; }
            if (health != null && health.Ok && micOk)
            {
                _hud?.Push("Daedalus", "Online.", NoticeKind.Info, 5f);
            }
            else
            {
                var err = health?.Error;
                if (string.IsNullOrEmpty(err)) err = micOk ? "Server check failed." : "No microphone.";
                _hud?.Push("Daedalus", err, NoticeKind.Warn, 8f);
            }
        }

        void OnWake()
        {
            if (_state == HeadsetState.Thinking) return;
            _follow.Clear();
            BeginListen();
        }

        void Update()
        {
            Safe.Run("ensure ui", EnsureUi);
            Safe.Run("hud", () => _hud?.Tick(Time.unscaledDeltaTime, _state));
            Safe.Run("tablet follow", () => _tablet?.Follow());
            if (_state == HeadsetState.Idle) Safe.Run("wake pump", () => _wakeWord?.Pump(Time.unscaledDeltaTime));
            _ring += Time.unscaledDeltaTime;
            var y = false;
            try
            {
                y = GameInput.YPressedThisFrame()
                    || (_menuKey != null && Keys.Down(_menuKey.Value));
            }
            catch (Exception e) { Safe.Warn("input", e); }
            if (y) Safe.Run("tablet toggle", () => { EnsureUi(); _tablet?.Toggle(); });
            if (_pttOn != null && _pttOn.Value)
            {
                if (Keys.Down(_ptt.Value) || Keys.Down(KeyCode.V))
                {
                    _pttHeld = true;
                    BeginListen();
                }
                if (_pttHeld && Keys.Up(_ptt.Value))
                {
                    _pttHeld = false;
                    if (_state == HeadsetState.Listening) FinishListen();
                }
            }
            if (_followPending && !(_player?.IsPlaying ?? false))
            {
                _followPending = false;
                _follow.Seconds = _followSec?.Value ?? 4.5f;
                _follow.Arm(Time.unscaledTime);
                BeginListen();
            }
            if (_state == HeadsetState.Listening && _follow.Armed && _follow.Expired(Time.unscaledTime) && !_mic.Heard)
            {
                _mic.Stop();
                _follow.Clear();
                GoIdle();
                _tablet?.Refresh();
            }
            if (_state == HeadsetState.Listening && _mic.Pump() && !_pttHeld)
                FinishListen();

            Safe.Run("lobby", TrackLobbyAndTag);
            if (Time.unscaledTime >= _modCheckAt)
            {
                _modCheckAt = Time.unscaledTime + 8f;
                Safe.Run("mods", ScanMods);
            }
        }

        void TrackLobbyAndTag()
        {
            var snap = GameBridge.Snapshot(new SessionNumbers());
            if (snap.InRoom && snap.LobbyCode != _lastRoom)
            {
                if (!string.IsNullOrEmpty(snap.LobbyCode)) _stats.MarkLobby();
                _lastRoom = snap.LobbyCode;
                _flagged.Clear();
                ScanMods();
            }
            var infected = LocalInfected();
            if (infected && !_wasInfected) _stats.MarkTagged();
            _wasInfected = infected;
        }

        static bool LocalInfected()
        {
            var tagger = Reflect.GetStatic(Reflect.Find("GorillaTagger"), "Instance");
            var rig = Reflect.Get(tagger, "offlineVRRig");
            var v = Reflect.Get(rig, "infected") ?? Reflect.Get(rig, "isInfected");
            return v is bool b && b;
        }

        void ScanMods()
        {
            var snap = GameBridge.Snapshot(StatsNow());
            var rows = new List<(string, IDictionary<string, string>)>();
            foreach (var p in snap.Players)
            {
                var props = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                if (snap.Mods.TryGetValue(p.Name, out var tags))
                {
                    foreach (var t in tags) props["mods"] = t;
                }
                rows.Add((p.Name, props));
            }
            foreach (var flag in ModChecker.Scan(rows, snap.LocalName))
            {
                if (_flagged.Add(flag.Player))
                    _hud?.Push("Likely modded", flag.Summary, NoticeKind.Info, 5f);
            }
        }

        void BeginListen()
        {
            if (_state == HeadsetState.Thinking) return;
            _wakeWord?.Pause();
            _state = HeadsetState.Listening;
            _mic.Start();
            _hud?.Push("Daedalus", "Listening.", NoticeKind.Listen, 2.2f);
            _tablet?.Refresh();
        }

        void FinishListen()
        {
            if (_follow.Armed && !_mic.Heard)
            {
                _mic.Stop();
                GoIdle();
                _follow.Clear();
                _tablet?.Refresh();
                return;
            }
            _follow.Clear();
            var wav = _mic.StopToWav();
            _state = HeadsetState.Thinking;
            _hud?.Push("Daedalus", "Thinking.", NoticeKind.Think, 2.5f);
            _chat.Add("user", "…");
            _tablet?.Refresh();
            SendTurn(wav, "");
        }

        public void PushToTalkClick()
        {
            if (_state == HeadsetState.Listening) FinishListen();
            else BeginListen();
        }

        void ToggleMute()
        {
            if (_player == null) return;
            _player.Muted = !_player.Muted;
            if (_player.Muted) _player.Stop();
            _tablet?.Refresh();
        }

        void StopVoice()
        {
            _player?.Stop();
            if (_state == HeadsetState.Listening) FinishListen();
            else if (_state == HeadsetState.Thinking) { /* wait for result */ }
            _follow.Clear();
            _followPending = false;
        }

        void ApplyToggle(string name, bool on)
        {
            switch (name)
            {
                case "wake":
                    _wake.Value = on;
                    RestartWake();
                    break;
                case "follow":
                    _followUpOn.Value = on;
                    break;
                case "ptt":
                    _pttOn.Value = on;
                    break;
                case "share":
                    _share.Value = on;
                    break;
                case "mirror":
                    _mirror.Value = on;
                    break;
            }
            _tablet?.Refresh();
        }

        void RunPanelCommand(string payload)
        {
            if (payload.StartsWith("save:")) ApplyActions(new List<SpeakAction> { new SpeakAction { Type = "outfit_save", Value = payload.Substring(5) } }, "");
            else if (payload.StartsWith("wear:")) ApplyActions(new List<SpeakAction> { new SpeakAction { Type = "outfit", Value = payload.Substring(5) } }, "");
            else if (payload.StartsWith("time:")) ApplyActions(new List<SpeakAction> { new SpeakAction { Type = "time", Value = payload.Substring(5) } }, "");
            else if (payload.StartsWith("weather:")) ApplyActions(new List<SpeakAction> { new SpeakAction { Type = "weather", Value = payload.Substring(8) } }, "");
            else if (payload.StartsWith("room:")) ApplyActions(new List<SpeakAction> { new SpeakAction { Type = "room", Value = payload.Substring(5) } }, "");
        }

        void SendTurn(byte[] wav, string typed)
        {
            if (_client == null)
            {
                GoIdle();
                _hud?.Push("Daedalus", "Missing API key.", NoticeKind.Warn);
                return;
            }
            var snap = GameBridge.Snapshot(StatsNow());
            Task.Run(async () =>
            {
                TurnResult result;
                try { result = await _client.TurnAsync(wav.Length > 44 ? wav : null, typed, snap, _conversation, _voice?.Value ?? "nadine"); }
                catch { result = new TurnResult { Error = "Network error.", Status = 0 }; }
                _conversation = result.ConversationId ?? _conversation;
                _pending = result;
            });
        }

        TurnResult? _pending;

        void LateUpdate()
        {
            if (_pending == null) return;
            try
            {
            var result = _pending;
            _pending = null;
            GoIdle();
            if (!result.Ok)
            {
                _hud?.Push("Daedalus", string.IsNullOrEmpty(result.Error) ? "That did not go through." : result.Error, NoticeKind.Warn);
                _tablet?.Refresh();
                return;
            }
            if (!string.IsNullOrEmpty(result.Heard))
                _chat.ReplaceLastUser(result.Heard);
            var spoken = SpeakText.Strip(result.Reply);
            if (!string.IsNullOrEmpty(spoken))
            {
                _chat.Add("assistant", spoken);
                _hud?.Push("Daedalus", spoken.Length > 90 ? spoken.Substring(0, 90) + "…" : spoken);
                _hud?.SetCaption(spoken.Length > 140 ? spoken.Substring(0, 140) + "…" : spoken);
                AudioClip? clip = null;
                if (result.Audio.Length > 0) clip = _player?.PlayPcmAsWav(result.Audio, result.AudioMime);
                if ((_share?.Value ?? false) && clip != null && !(_player?.Muted ?? true))
                    _shareNote = LobbyVoice.TryShare(clip);
            }
            ApplyActions(result.Actions, spoken);
            if (_followUpOn?.Value ?? false) _followPending = true;
            _tablet?.Refresh();
            }
            catch (Exception e) { Safe.Warn("turn apply", e); GoIdle(); }
        }

        void ApplyActions(List<SpeakAction> actions, string spoken)
        {
            var snap = GameBridge.Snapshot(StatsNow());
            var names = new List<string>();
            foreach (var p in snap.Players) names.Add(p.Name);
            foreach (var act in actions)
            {
              try {
                switch ((act.Type ?? "").ToLowerInvariant())
                {
                    case "time":
                        GameBridge.SetLocalTime(act.Value ?? "");
                        break;
                    case "weather":
                        GameBridge.SetLocalWeather(act.Value ?? "");
                        break;
                    case "room":
                        if (act.Value == "public" || act.Value == "rejoin")
                            GameBridge.HopSameMap();
                        break;
                    case "travel":
                        _hud?.Push("Daedalus", "I won't change maps.");
                        break;
                    case "outfit_save":
                        if (int.TryParse(act.Value, out var saveSlot) && _outfits != null)
                        {
                            _outfits.Save(saveSlot, GameBridge.LocalCosmetics(), GameBridge.LocalColor());
                            _hud?.Push("Outfit", "Saved slot " + saveSlot + ".");
                        }
                        break;
                    case "outfit":
                        if (int.TryParse(act.Value, out var wearSlot) && _outfits != null && _outfits.TryGet(wearSlot, out var rec))
                        {
                            GameBridge.WearOutfit(rec);
                            _hud?.Push("Outfit", "Wearing slot " + wearSlot + ".");
                        }
                        else _hud?.Push("Outfit", "No outfit in that slot.");
                        break;
                    case "report":
                    {
                        var parts = (act.Value ?? "").Split('|');
                        var name = parts.Length > 0 ? parts[0] : "";
                        var reason = parts.Length > 1 ? parts[1] : "cheating";
                        var decision = Report.ReportGuard.Decide(name, reason, snap.LocalName, names);
                        if (!decision.CanReport)
                        {
                            _hud?.Push("Report", decision.Message, NoticeKind.Warn);
                            break;
                        }
                        if (!GameBridge.ReportOfficial(decision.Target, decision.Reason))
                            _hud?.Push("Report", "Could not open the in-game report for " + decision.Target + ".", NoticeKind.Warn);
                        else
                            _hud?.Push("Report", "Reported " + decision.Target + " for " + decision.Reason + ".");
                        break;
                    }
                }
              } catch (Exception e) { Safe.Warn("action " + (act.Type ?? ""), e); }
            }
        }

        void GoIdle()
        {
            _state = HeadsetState.Idle;
            if (!_followPending && !_follow.Armed)
                try { _wakeWord?.Resume(); } catch (Exception e) { Safe.Warn("wake resume", e); }
        }

        SessionNumbers StatsNow() => new SessionNumbers
        {
            TimePlayedS = _stats.SecondsPlayed,
            LobbiesJoined = _stats.LobbiesJoined,
            TimesTagged = _stats.TimesTagged
        };

        TabletModel BuildModel()
        {
            var snap = GameBridge.Snapshot(StatsNow());
            var outfits = new List<KeyValuePair<int, int>>();
            if (_outfits != null)
            foreach (var kv in _outfits.Slots)
                outfits.Add(new KeyValuePair<int, int>(kv.Key, kv.Value.Cosmetics.Count));
            return new TabletModel
            {
                Chat = _chat.Render(),
                Lobby = snap.LobbyCode,
                Map = snap.Map,
                Stats = _stats.Spoken() + (string.IsNullOrEmpty(_shareNote) ? "" : "\nLobby voice: " + _shareNote),
                Listening = _state == HeadsetState.Listening,
                Muted = _player?.Muted ?? false,
                Wake = _wake?.Value ?? true,
                FollowUp = _followUpOn?.Value ?? true,
                Ptt = _pttOn?.Value ?? false,
                Share = _share?.Value ?? false,
                Mirror = _mirror?.Value ?? true,
                Players = snap.Players.ToArray(),
                Outfits = outfits
            };
        }

        void OnGUI()
        {
            if (_mirror == null || !_mirror.Value) return;
            try
            {
                Theme.Ensure();
                _hud?.DrawDesktop();
                if (_state != HeadsetState.Idle) DrawRing();
            }
            catch (Exception e) { Safe.Warn("ongui", e); return; }
            if (_tablet != null && _tablet.Open)
            {
                var rect = new Rect(18, 56, 360, 460);
                GUI.color = new Color(0.08f, 0.08f, 0.08f, 0.96f);
                GUI.DrawTexture(rect, Theme.Round);
                GUI.color = Color.white;
                GUI.DrawTexture(new Rect(rect.x + 16, rect.y + 16, 48, 48), Theme.Logo, ScaleMode.ScaleToFit);
                GUI.Label(new Rect(rect.x + 74, rect.y + 22, 250, 28), "Daedalus (desktop mirror)", Theme.Title);
                GUI.Label(new Rect(rect.x + 18, rect.y + 78, rect.width - 36, rect.height - 96), BuildModel().Chat, Theme.Body);
            }
        }

        void DrawRing()
        {
            var size = 28f;
            var rect = new Rect(18, 18, size, size);
            var prev = GUI.color;
            if (_state == HeadsetState.Listening)
            {
                var pulse = 0.55f + 0.45f * (0.5f + 0.5f * Mathf.Sin(_ring * 6f));
                GUI.color = new Color(1, 1, 1, pulse);
            }
            else if (_state == HeadsetState.Thinking)
            {
                GUI.color = Color.white;
                var pivot = new Vector2(rect.x + size / 2f, rect.y + size / 2f);
                GUI.matrix = Matrix4x4.TRS(pivot, Quaternion.Euler(0, 0, _ring * 220f), Vector3.one) * GUI.matrix;
                GUI.DrawTexture(new Rect(-size / 2f, -size / 2f, size, size), Theme.Ring);
                GUI.matrix = Matrix4x4.identity;
                GUI.color = prev;
                return;
            }
            else GUI.color = new Color(1, 1, 1, 0.35f);
            GUI.DrawTexture(rect, Theme.Ring);
            GUI.color = prev;
        }

        void OnDestroy()
        {
            _wakeWord?.Dispose();
            _mic.Stop();
        }
    }
}
