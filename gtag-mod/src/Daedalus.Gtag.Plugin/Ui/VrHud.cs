using System;
using System.Collections.Generic;
using Daedalus.Gtag.Game;
using Daedalus.Gtag.Notices;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    /// <summary>World-space notices, captions, and listen/think ring in front of the headset.</summary>
    internal sealed class VrHud
    {
        readonly GameObject _root;
        readonly Transform _ring;
        readonly Renderer _ringRend;
        readonly TextMesh _caption;
        readonly List<Notice> _items = new List<Notice>();
        readonly TextMesh[] _titles;
        readonly TextMesh[] _bodies;
        readonly GameObject[] _cards;
        float _spin;

        public VrHud()
        {
            Theme.Ensure();
            _root = new GameObject("DaedalusHud");
            UnityEngine.Object.DontDestroyOnLoad(_root);
            _ring = World.Box("ring", _root.transform, Vector3.zero, new Vector3(0.04f, 0.04f, 0.004f), Color.white).transform;
            _ringRend = _ring.GetComponent<Renderer>() ?? _ring.gameObject.AddComponent<MeshRenderer>();
            World.Quad("ringtex", _ring, new Vector3(0, 0, -0.6f), new Vector3(1.2f, 1.2f, 0.2f), Theme.Ring);
            _caption = World.Label("caption", _root.transform, Vector3.zero, 0.012f, 42, TextAnchor.UpperCenter, false);
            _titles = new TextMesh[4];
            _bodies = new TextMesh[4];
            _cards = new GameObject[4];
            for (var i = 0; i < 4; i++)
            {
                _cards[i] = World.Box("n" + i, _root.transform, Vector3.zero, new Vector3(0.28f, 0.07f, 0.008f), Theme.Black);
                _titles[i] = World.Label("nt" + i, _cards[i].transform, new Vector3(-0.08f, 0.012f, -0.6f), 0.01f, 36, TextAnchor.MiddleLeft, true);
                _bodies[i] = World.Label("nb" + i, _cards[i].transform, new Vector3(-0.08f, -0.012f, -0.6f), 0.008f, 32, TextAnchor.UpperLeft, false);
                World.Quad("nl" + i, _cards[i].transform, new Vector3(-0.12f, 0, -0.6f), new Vector3(0.12f, 0.55f, 0.2f), Theme.Logo);
            }
        }

        public void Push(string title, string body, NoticeKind kind = NoticeKind.Info, float life = 4.5f)
        {
            _items.Add(new Notice { Title = title, Body = body, Kind = kind, Life = life });
            if (_items.Count > 4) _items.RemoveAt(0);
        }

        public void SetCaption(string text)
        {
            if (_caption != null) _caption.text = text ?? "";
        }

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
            if (head == null) return;
            _root.transform.position = head.position;
            _root.transform.rotation = head.rotation;
            _ring.localPosition = new Vector3(-0.18f, 0.08f, 0.42f);
            _ring.localRotation = Quaternion.Euler(0, 0, state == HeadsetState.Thinking ? _spin * 220f : 0);
            var pulse = state == HeadsetState.Listening ? 0.45f + 0.55f * (0.5f + 0.5f * Mathf.Sin(_spin * 6f)) : state == HeadsetState.Idle ? 0.22f : 1f;
            if (_ringRend != null)
            {
                try { ShaderKit.Tint(_ringRend.material, new Color(1, 1, 1, pulse)); }
                catch { }
            }
            if (_caption != null) _caption.transform.localPosition = new Vector3(0, -0.12f, 0.55f);
            for (var i = 0; i < _cards.Length; i++)
            {
                var show = i < _items.Count;
                _cards[i].SetActive(show);
                if (!show) continue;
                var n = _items[_items.Count - 1 - i];
                _cards[i].transform.localPosition = new Vector3(0.22f, 0.12f - i * 0.08f, 0.5f);
                _titles[i].text = n.Title;
                _bodies[i].text = n.Body.Length > 80 ? n.Body.Substring(0, 80) + "…" : n.Body;
            }
        }
    }
}
