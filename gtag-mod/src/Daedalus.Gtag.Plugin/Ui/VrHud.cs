using System;
using System.Collections.Generic;
using Daedalus.Gtag.Game;
using Daedalus.Gtag.Notices;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    internal sealed class VrHud
    {
        public const float ToastDistance = 0.60f;
        public const float ToastW = 0.42f;
        public const float ToastH = 0.14f;
        public const float RingSize = 0.018f;

        readonly GameObject _root;
        readonly GameObject _ring;
        readonly Renderer _ringRend;
        readonly List<Notice> _items = new List<Notice>();
        readonly WorldLabel[] _titles;
        readonly WorldLabel[] _bodies;
        readonly GameObject[] _cards;
        float _spin;
        public IReadOnlyList<Notice> Items => _items;

        public VrHud()
        {
            Theme.Ensure();
            _root = new GameObject("DaedalusHud");
            UnityEngine.Object.DontDestroyOnLoad(_root);
            _root.transform.position = new Vector3(0f, -80f, 0f);
            _root.SetActive(false);
            var guard = _root.AddComponent<UiCameraGuard>();
            guard.Panel = _root.transform;
            guard.PlaceDist = ToastDistance;
            _ring = World.Box("ring", _root.transform, Vector3.zero, new Vector3(RingSize, RingSize, 0.003f), Color.white);
            _ringRend = _ring.GetComponent<Renderer>() ?? _ring.AddComponent<MeshRenderer>();
            _ring.SetActive(false);
            _titles = new WorldLabel[3];
            _bodies = new WorldLabel[3];
            _cards = new GameObject[3];
            for (var i = 0; i < 3; i++)
            {
                var card = new GameObject("toast" + i);
                card.transform.SetParent(_root.transform, false);
                World.Box("bg", card.transform, Vector3.zero, new Vector3(ToastW, ToastH, 0.008f), Theme.Black);
                World.Logo("lg", card.transform, new Vector3(-0.175f, 0.01f, World.FaceZ), 0.04f);
                _titles[i] = World.Label("t", card.transform, new Vector3(0.02f, 0.038f, World.FaceZ), new Vector2(0.30f, 0.04f), true);
                _bodies[i] = World.Label("b", card.transform, new Vector3(0.02f, -0.01f, World.FaceZ), new Vector2(0.30f, 0.08f), false, TextAnchor.UpperLeft);
                _cards[i] = card;
                card.SetActive(false);
            }
        }

        public void Push(string title, string body, NoticeKind kind = NoticeKind.Info, float life = 4f)
        {
            _items.Add(new Notice { Title = title, Body = body, Kind = kind, Life = life });
            while (_items.Count > 3) _items.RemoveAt(0);
        }

        public void SetCaption(string text) { }

        public void Tick(float dt, HeadsetState state)
        {
            for (var i = _items.Count - 1; i >= 0; i--)
            {
                _items[i].Life -= dt;
                if (_items[i].Life <= 0) _items.RemoveAt(i);
            }
            _spin += dt;
            try { Follow(state); }
            catch (Exception e) { Safe.Warn("hud follow", e); }
        }

        void Follow(HeadsetState state)
        {
            var head = GameBridge.Head();
            if (head == null)
            {
                _root.SetActive(false);
                return;
            }
            var show = _items.Count > 0 || state != HeadsetState.Idle;
            _root.SetActive(show);
            if (!show) return;
            var plane = head.position + head.forward * ToastDistance - head.up * 0.08f;
            _root.transform.position = plane;
            var look = plane - head.position;
            if (look.sqrMagnitude > 0.0001f)
                _root.transform.rotation = Quaternion.LookRotation(look, head.up);
            var busy = state == HeadsetState.Listening || state == HeadsetState.Thinking;
            _ring.SetActive(busy);
            if (busy)
            {
                World.Attach(_ring.transform, _root.transform, new Vector3(-0.10f, 0.10f, 0f));
                _ring.transform.localRotation = Quaternion.Euler(0, 0, state == HeadsetState.Thinking ? _spin * 220f : 0);
                var pulse = state == HeadsetState.Listening ? 0.5f + 0.5f * (0.5f + 0.5f * Mathf.Sin(_spin * 6f)) : 1f;
                try { ShaderKit.Tint(_ringRend.material, new Color(1, 1, 1, pulse)); } catch { }
            }
            for (var i = 0; i < _cards.Length; i++)
            {
                var on = i < _items.Count;
                _cards[i].SetActive(on);
                if (!on) continue;
                var n = _items[_items.Count - 1 - i];
                World.Attach(_cards[i].transform, _root.transform, new Vector3(0f, -i * 0.16f, 0f));
                _titles[i].Set(n.Title);
                _bodies[i].Set(n.Body.Length > 90 ? n.Body.Substring(0, 90) + "…" : n.Body);
            }
        }

        public void DrawDesktop()
        {
            Theme.Ensure();
            var y = 24f;
            for (var i = _items.Count - 1; i >= 0; i--)
            {
                var n = _items[i];
                var fade = n.Life < 0.6f ? Mathf.Clamp01(n.Life / 0.6f) : 1f;
                var rect = new Rect(Screen.width - 520, y, 490, 130);
                var prev = GUI.color;
                GUI.color = new Color(0.08f, 0.08f, 0.08f, 0.94f * fade);
                GUI.DrawTexture(rect, Theme.Round);
                GUI.color = new Color(1, 1, 1, fade);
                if (Assets.LogoReady)
                    GUI.DrawTexture(new Rect(rect.x + 16, rect.y + 30, 70, 70), Theme.Logo, ScaleMode.ScaleToFit);
                GUI.Label(new Rect(rect.x + 100, rect.y + 16, 360, 36), n.Title, Theme.Title);
                GUI.Label(new Rect(rect.x + 100, rect.y + 56, 360, 60), n.Body, Theme.Body);
                GUI.color = prev;
                y += 146;
            }
        }
    }
}
