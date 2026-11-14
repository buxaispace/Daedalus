using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Http;
using System.Threading.Tasks;
using BepInEx.Configuration;
using Daedalus.Gtag.Commands;
using Daedalus.Gtag.Game;
using Daedalus.Gtag.Mods;
using Daedalus.Gtag.Net;
using Daedalus.Gtag.Notices;
using Daedalus.Gtag.Outfits;
using Daedalus.Gtag.Speech;
using Daedalus.Gtag.Stats;
using Daedalus.Gtag.Ui;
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
        ConfigEntry<KeyCode> _ptt = null!;
        ConfigEntry<KeyCode> _menuKey = null!;

        readonly SessionStats _stats = new SessionStats();
        readonly NoticeHud _hud = new NoticeHud();
        readonly MicRecorder _mic = new MicRecorder();
        OutfitStore _outfits = null!;
        DaedalusClient? _client;
        AudioPlayer? _player;
        WindowsWakeWord? _wakeWord;
        int? _conversation;
        HeadsetState _state = HeadsetState.Idle;
        bool _menu;
        bool _pttHeld;
        float _ring;
        float _modCheckAt;
        string _lastRoom = "";
        readonly HashSet<string> _flagged = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        bool _wasInfected;

        void Awake()
        {
            DontDestroyOnLoad(gameObject);
            var cfg = Plugin.Instance.Config;
            _server = cfg.Bind("Daedalus", "ServerUrl", "https://astrovect.online", "Daedalus HTTPS origin. No provider keys.");
            _key = cfg.Bind("Daedalus", "ApiKey", "", "Personal API key (dk_...). Plus or above.");
            _voice = cfg.Bind("Daedalus", "Voice", "nadine", "HeyGen voice name on the server.");
            _wake = cfg.Bind("Daedalus", "WakeWord", true, "Local SAPI listener for Daedalus.");
            _ptt = cfg.Bind("Daedalus", "PushToTalk", KeyCode.LeftControl, "Hold to talk.");
            _menuKey = cfg.Bind("Daedalus", "MenuKey", KeyCode.Tab, "Toggle the panel.");
            var dir = Path.Combine(Application.persistentDataPath, "Daedalus");
            Directory.CreateDirectory(dir);
            _outfits = new OutfitStore(Path.Combine(dir, "outfits.txt"));
            Ui.Assets.WriteBundledFonts(Path.Combine(dir, "fonts"));
            _player = new AudioPlayer(gameObject);
            RebuildClient();
            if (_wake.Value)
            {
                _wakeWord = new WindowsWakeWord();
                _wakeWord.Woke += OnWake;
                _wakeWord.Start();
            }
            StartCoroutine(StartupCheck());
        }

        void RebuildClient()
        {
            var http = new HttpClient { Timeout = TimeSpan.FromSeconds(90) };
            _client = new DaedalusClient(http, _server.Value, _key.Value);
        }

        System.Collections.IEnumerator StartupCheck()
        {
            yield return new WaitForSeconds(1.2f);
            var micOk = Microphone.devices != null && Microphone.devices.Length > 0;
            if (_client == null || string.IsNullOrWhiteSpace(_key.Value))
            {
                _hud.Push("Daedalus", "Add your dk_ API key in the config.", NoticeKind.Warn, 8f);
                yield break;
            }
            HealthResult? health = null;
            var task = _client.HealthAsync();
            while (!task.IsCompleted) yield return null;
            try { health = task.Result; }
            catch { health = new HealthResult { Error = "Could not reach the server." }; }
            if (health != null && health.Ok && micOk)
            {
                _hud.Push("Daedalus", "Online.", NoticeKind.Info, 5f);
                SpeakLocal("Online.");
            }
            else
            {
                var err = health?.Error;
                if (string.IsNullOrEmpty(err)) err = micOk ? "Server check failed." : "No microphone.";
                _hud.Push("Daedalus", err, NoticeKind.Warn, 8f);
            }
        }

        void OnWake()
        {
            if (_state == HeadsetState.Thinking) return;
            BeginListen();
        }

        void Update()
        {
            _hud.Tick(Time.unscaledDeltaTime);
            _ring += Time.unscaledDeltaTime;
            if (Input.GetKeyDown(_menuKey.Value)) _menu = !_menu;
            if (Input.GetKeyDown(_ptt.Value) || (Input.GetKeyDown(KeyCode.V) && _state == HeadsetState.Idle))
            {
                _pttHeld = true;
                BeginListen();
            }
            if (_pttHeld && Input.GetKeyUp(_ptt.Value))
            {
                _pttHeld = false;
                if (_state == HeadsetState.Listening) FinishListen();
            }
            if (_state == HeadsetState.Listening && _mic.Pump() && !_pttHeld)
                FinishListen();

            TrackLobbyAndTag();
            if (Time.unscaledTime >= _modCheckAt)
            {
                _modCheckAt = Time.unscaledTime + 8f;
                ScanMods();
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
                    _hud.Push("Likely modded", flag.Summary, NoticeKind.Info, 5f);
            }
        }

        void BeginListen()
        {
            if (_state == HeadsetState.Thinking) return;
            _state = HeadsetState.Listening;
            _mic.Start();
            _hud.Push("Daedalus", "Listening.", NoticeKind.Listen, 2.2f);
        }

        void FinishListen()
        {
            var wav = _mic.StopToWav();
            _state = HeadsetState.Thinking;
            _hud.Push("Daedalus", "Thinking.", NoticeKind.Think, 2.5f);
            SendTurn(wav, "");
        }

        public void PushToTalkClick()
        {
            if (_state == HeadsetState.Listening) FinishListen();
            else BeginListen();
        }

        void SendTurn(byte[] wav, string typed)
        {
            if (_client == null)
            {
                _state = HeadsetState.Idle;
                _hud.Push("Daedalus", "Missing API key.", NoticeKind.Warn);
                return;
            }
            var snap = GameBridge.Snapshot(StatsNow());
            Task.Run(async () =>
            {
                TurnResult result;
                try { result = await _client.TurnAsync(wav.Length > 44 ? wav : null, typed, snap, _conversation, _voice.Value); }
                catch { result = new TurnResult { Error = "Network error.", Status = 0 }; }
                _conversation = result.ConversationId ?? _conversation;
                UnityMain(result);
            });
        }

        void UnityMain(TurnResult result)
        {
            // BepInEx IL2CPP: apply on next Update via queue.
            _pending = result;
        }

        TurnResult? _pending;

        void LateUpdate()
        {
            if (_pending == null) return;
            var result = _pending;
            _pending = null;
            _state = HeadsetState.Idle;
            if (!result.Ok)
            {
                _hud.Push("Daedalus", string.IsNullOrEmpty(result.Error) ? "That did not go through." : result.Error, NoticeKind.Warn);
                return;
            }
            var spoken = SpeakText.Strip(result.Reply);
            if (!string.IsNullOrEmpty(spoken))
            {
                _hud.Push("Daedalus", spoken.Length > 90 ? spoken.Substring(0, 90) + "…" : spoken);
                if (result.Audio.Length > 0) _player?.PlayPcmAsWav(result.Audio, result.AudioMime);
                else SpeakLocal(spoken);
            }
            ApplyActions(result.Actions, spoken);
        }

        void ApplyActions(List<SpeakAction> actions, string spoken)
        {
            var snap = GameBridge.Snapshot(StatsNow());
            var names = new List<string>();
            foreach (var p in snap.Players) names.Add(p.Name);
            foreach (var act in actions)
            {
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
                        _hud.Push("Daedalus", "I won't change maps.");
                        break;
                    case "outfit_save":
                        if (int.TryParse(act.Value, out var saveSlot))
                        {
                            _outfits.Save(saveSlot, GameBridge.LocalCosmetics(), GameBridge.LocalColor());
                            _hud.Push("Outfit", "Saved slot " + saveSlot + ".");
                        }
                        break;
                    case "outfit":
                        if (int.TryParse(act.Value, out var wearSlot) && _outfits.TryGet(wearSlot, out var rec))
                        {
                            GameBridge.WearOutfit(rec);
                            _hud.Push("Outfit", "Wearing slot " + wearSlot + ".");
                        }
                        else _hud.Push("Outfit", "No outfit in that slot.");
                        break;
                    case "report":
                    {
                        var parts = (act.Value ?? "").Split('|');
                        var name = parts.Length > 0 ? parts[0] : "";
                        var reason = parts.Length > 1 ? parts[1] : "cheating";
                        var decision = Report.ReportGuard.Decide(name, reason, snap.LocalName, names);
                        if (!decision.CanReport)
                        {
                            _hud.Push("Report", decision.Message, NoticeKind.Warn);
                            break;
                        }
                        if (!GameBridge.ReportOfficial(decision.Target, decision.Reason))
                            _hud.Push("Report", "Could not open the in-game report for " + decision.Target + ".", NoticeKind.Warn);
                        else
                            _hud.Push("Report", "Reported " + decision.Target + " for " + decision.Reason + ".");
                        break;
                    }
                }
            }
        }

        SessionNumbers StatsNow() => new SessionNumbers
        {
            TimePlayedS = _stats.SecondsPlayed,
            LobbiesJoined = _stats.LobbiesJoined,
            TimesTagged = _stats.TimesTagged
        };

        void SpeakLocal(string text)
        {
            // Server TTS is preferred. Local fallback is a HUD-only cue.
        }

        void OnGUI()
        {
            Theme.Ensure();
            DrawRing();
            _hud.Draw();
            DrawPtt();
            if (_menu) DrawMenu();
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

        void DrawPtt()
        {
            var r = new Rect(18, Screen.height - 58, 132, 36);
            if (GUI.Button(r, _state == HeadsetState.Listening ? "Release" : "Push to talk", Theme.Button))
                PushToTalkClick();
        }

        void DrawMenu()
        {
            var rect = new Rect(18, 56, 360, 420);
            GUI.color = new Color(0.08f, 0.08f, 0.08f, 0.96f);
            GUI.DrawTexture(rect, Theme.Round);
            GUI.color = Color.white;
            GUI.DrawTexture(new Rect(rect.x + 16, rect.y + 16, 48, 48), Theme.Logo, ScaleMode.ScaleToFit);
            GUI.Label(new Rect(rect.x + 74, rect.y + 22, 250, 28), "Daedalus", Theme.Title);
            var snap = GameBridge.Snapshot(StatsNow());
            var body = "Room " + (string.IsNullOrEmpty(snap.LobbyCode) ? "—" : snap.LobbyCode) + "\n"
                       + "Map " + (string.IsNullOrEmpty(snap.Map) ? "—" : snap.Map) + "\n"
                       + _stats.Spoken() + "\n\nPlayers\n";
            foreach (var p in snap.Players)
            {
                body += "• " + p.Name;
                if (p.LikelyModded) body += "  likely modded";
                body += "\n";
            }
            body += "\nOutfits\n";
            foreach (var kv in _outfits.Slots)
                body += "Slot " + kv.Key + "  " + kv.Value.Cosmetics.Count + " items\n";
            GUI.Label(new Rect(rect.x + 18, rect.y + 78, rect.width - 36, rect.height - 96), body, Theme.Body);
        }

        void OnDestroy()
        {
            _wakeWord?.Dispose();
            _mic.Stop();
        }
    }
}
