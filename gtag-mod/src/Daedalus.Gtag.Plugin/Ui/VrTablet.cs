using System;
using System.Text;
using Daedalus.Gtag.Chat;
using Daedalus.Gtag.Game;
using Daedalus.Gtag.Net;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    public enum TabletPage { Assistant, Commands, Room, Stats, Settings }

    internal sealed class VrTablet
    {
        public const float Width = 0.35f;
        public const float Height = 0.25f;
        public const float Depth = 0.01f;
        public const float HoldDistance = 0.45f;

        readonly GameObject _root;
        readonly TextMesh _title;
        readonly TextMesh _body;
        readonly VrButton[] _tabs;
        readonly VrButton[] _actions;
        bool _snapped;
        public TabletPage Page = TabletPage.Assistant;
        public int Scroll;
        public bool Open { get; private set; }
        public Action? OnMic;
        public Action? OnMute;
        public Action? OnStop;
        public Action<string>? OnCommand;
        public Action<string, string>? OnReport;
        public Action<string, bool>? OnToggle;
        public Func<TabletModel>? Model;

        public VrTablet()
        {
            Theme.Ensure();
            _root = new GameObject("DaedalusTablet");
            UnityEngine.Object.DontDestroyOnLoad(_root);
            _root.transform.position = new Vector3(0f, -80f, 0f);
            World.Box("panel", _root.transform, Vector3.zero, new Vector3(Width, Height, Depth), Theme.Black);
            var guard = _root.AddComponent<UiCameraGuard>();
            guard.Panel = _root.transform;
            guard.PlaceDist = HoldDistance;
            World.Logo("logo", _root.transform, new Vector3(-0.145f, 0.098f, World.FaceZ), 0.036f);
            _title = World.Label("title", _root.transform, new Vector3(-0.118f, 0.098f, World.FaceZ), true);
            _title.text = "Daedalus";
            _body = World.Label("body", _root.transform, new Vector3(-0.155f, 0.042f, World.FaceZ), false, TextAnchor.UpperLeft);
            var names = new[] { "Assistant", "Commands", "Room", "Stats", "Settings" };
            _tabs = new VrButton[names.Length];
            for (var i = 0; i < names.Length; i++)
            {
                var page = (TabletPage)i;
                _tabs[i] = World.Button("tab" + i, _root.transform,
                    new Vector3(-0.136f + i * 0.066f, 0.072f, World.FaceZ),
                    new Vector3(0.062f, 0.024f, 0.006f), names[i],
                    () => { Page = page; Scroll = 0; Refresh(); });
            }
            _actions = new VrButton[8];
            for (var i = 0; i < _actions.Length; i++)
            {
                var idx = i;
                _actions[i] = World.Button("act" + i, _root.transform, Vector3.zero,
                    new Vector3(0.078f, 0.026f, 0.006f), "", () => ClickAction(idx));
            }
            World.Button("up", _root.transform, new Vector3(0.152f, 0.02f, World.FaceZ),
                new Vector3(0.028f, 0.024f, 0.006f), "▲", () => { Scroll = Math.Max(0, Scroll - 1); Refresh(); });
            World.Button("dn", _root.transform, new Vector3(0.152f, -0.01f, World.FaceZ),
                new Vector3(0.028f, 0.024f, 0.006f), "▼", () => { Scroll++; Refresh(); });
            SetOpen(false);
        }

        public void SetOpen(bool open)
        {
            Open = open;
            _root.SetActive(open);
            _snapped = false;
            if (open) { Place(true); Refresh(); }
        }

        public void Toggle() => SetOpen(!Open);

        public void Follow()
        {
            if (!Open) return;
            Place(false);
        }

        void Place(bool instant)
        {
            var head = GameBridge.Head();
            if (head == null)
            {
                _root.SetActive(false);
                return;
            }
            _root.SetActive(Open);
            var hand = GameBridge.LeftHand();
            Vector3 want;
            if (hand != null)
                want = hand.position + head.forward * 0.18f + head.up * 0.12f + head.right * 0.04f;
            else
                want = head.position + head.forward * HoldDistance - head.up * 0.04f;
            want = AwayFromHead(head, want, HoldDistance);
            if (instant || !_snapped)
            {
                _root.transform.position = want;
                _snapped = true;
            }
            else
                _root.transform.position = Vector3.Lerp(_root.transform.position, want, 0.22f);
            _root.transform.position = AwayFromHead(head, _root.transform.position, HoldDistance);
            var look = _root.transform.position - head.position;
            if (look.sqrMagnitude > 0.0001f)
                _root.transform.rotation = Quaternion.LookRotation(look, head.up);
        }

        readonly string[] _labels = new string[8];
        readonly string[] _payloads = new string[8];

        void ClickAction(int i)
        {
            var p = _payloads[i];
            if (string.IsNullOrEmpty(p)) return;
            if (p == "mic") OnMic?.Invoke();
            else if (p == "mute") OnMute?.Invoke();
            else if (p == "stop") OnStop?.Invoke();
            else if (p.StartsWith("rep|"))
            {
                var bits = p.Split('|');
                if (bits.Length >= 3) OnReport?.Invoke(bits[1], bits[2]);
            }
            else if (p.StartsWith("tog|"))
            {
                var bits = p.Split('|');
                if (bits.Length >= 3) OnToggle?.Invoke(bits[1], bits[2] == "1");
            }
            else OnCommand?.Invoke(p);
        }

        public void Refresh()
        {
            if (_body == null) return;
            TabletModel m;
            try { m = Model != null ? Model() : new TabletModel(); }
            catch (Exception e) { Safe.Warn("tablet model", e); return; }
            for (var i = 0; i < _labels.Length; i++) { _labels[i] = ""; _payloads[i] = ""; }
            var sb = new StringBuilder();
            switch (Page)
            {
                case TabletPage.Assistant:
                    sb.Append(string.IsNullOrEmpty(m.Chat) ? "Say Daedalus, or tap Mic." : m.Chat);
                    Set(0, m.Listening ? "Stop" : "Mic", m.Listening ? "stop" : "mic");
                    Set(1, m.Muted ? "Unmute" : "Mute", "mute");
                    Set(2, "Stop TTS", "stop");
                    break;
                case TabletPage.Commands:
                    sb.Append("Outfits, time, weather, same-map lobby hop.");
                    Set(0, "Save 1", "save:1");
                    Set(1, "Wear 1", "wear:1");
                    Set(2, "Save 2", "save:2");
                    Set(3, "Wear 2", "wear:2");
                    Set(4, "Night", "time:night");
                    Set(5, "Day", "time:day");
                    Set(6, "Rain", "weather:rain");
                    Set(7, "Hop lobby", "room:public");
                    foreach (var kv in m.Outfits)
                        sb.Append("\nSlot ").Append(kv.Key).Append("  ").Append(kv.Value).Append(" items");
                    break;
                case TabletPage.Room:
                    sb.Append("Room ").Append(string.IsNullOrEmpty(m.Lobby) ? "—" : m.Lobby);
                    sb.Append("\nMap ").Append(string.IsNullOrEmpty(m.Map) ? "—" : m.Map);
                    var skip = Scroll;
                    var n = 0;
                    foreach (var p in m.Players)
                    {
                        if (skip-- > 0) continue;
                        sb.Append('\n').Append(p.Name);
                        if (p.LikelyModded) sb.Append("  likely modded");
                        if (n < 6)
                        {
                            Set(n, "Report " + Trim(p.Name, 8), "rep|" + p.Name + "|cheating");
                            n++;
                        }
                    }
                    break;
                case TabletPage.Stats:
                    sb.Append(m.Stats);
                    break;
                case TabletPage.Settings:
                    sb.Append("Y opens this tablet. Wake word is primary.");
                    Set(0, m.Wake ? "Wake on" : "Wake off", "tog|wake|" + (m.Wake ? "0" : "1"));
                    Set(1, m.FollowUp ? "Follow-up on" : "Follow-up off", "tog|follow|" + (m.FollowUp ? "0" : "1"));
                    Set(2, m.Ptt ? "PTT on" : "PTT off", "tog|ptt|" + (m.Ptt ? "0" : "1"));
                    Set(3, m.Share ? "Lobby hear on" : "Lobby hear off", "tog|share|" + (m.Share ? "0" : "1"));
                    Set(4, m.Mirror ? "Desktop mirror on" : "Desktop mirror off", "tog|mirror|" + (m.Mirror ? "0" : "1"));
                    Set(5, m.Muted ? "TTS muted" : "TTS on", "mute");
                    break;
            }
            _body.text = Clip(sb.ToString(), Scroll);
            for (var i = 0; i < _actions.Length; i++)
            {
                var show = !string.IsNullOrEmpty(_labels[i]);
                _actions[i].gameObject.SetActive(show);
                if (!show) continue;
                var col = i % 4;
                var row = i / 4;
                var at = new Vector3(-0.12f + col * 0.082f, -0.078f - row * 0.032f, World.FaceZ);
                World.Attach(_actions[i].transform, _root.transform, at);
                if (_actions[i].Caption != null)
                    _actions[i].Caption!.text = _labels[i];
            }
        }

        void Set(int i, string label, string payload)
        {
            if (i < 0 || i >= _labels.Length) return;
            _labels[i] = label;
            _payloads[i] = payload;
        }

        static Vector3 AwayFromHead(Transform head, Vector3 want, float min)
        {
            var d = want - head.position;
            if (d.sqrMagnitude >= min * min) return want;
            var dir = d.sqrMagnitude < 1e-8f ? head.forward : d.normalized;
            return head.position + dir * min;
        }

        static string Trim(string s, int n) => s.Length <= n ? s : s.Substring(0, n);
        static string Clip(string text, int scroll)
        {
            var lines = text.Split('\n');
            var start = Math.Min(scroll, Math.Max(0, lines.Length - 1));
            var end = Math.Min(lines.Length, start + 8);
            return string.Join("\n", lines, start, end - start);
        }
    }

    internal sealed class TabletModel
    {
        public string Chat = "";
        public string Lobby = "";
        public string Map = "";
        public string Stats = "";
        public bool Listening;
        public bool Muted;
        public bool Wake = true;
        public bool FollowUp = true;
        public bool Ptt;
        public bool Share;
        public bool Mirror = true;
        public GamePlayer[] Players = Array.Empty<GamePlayer>();
        public System.Collections.Generic.List<System.Collections.Generic.KeyValuePair<int, int>> Outfits =
            new System.Collections.Generic.List<System.Collections.Generic.KeyValuePair<int, int>>();
    }
}
