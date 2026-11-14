using System.Collections.Generic;
using Daedalus.Gtag.Notices;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    /// <summary>Rounded stacking popups. Written here; hamburbur/notifilib is not used.</summary>
    internal sealed class NoticeHud
    {
        readonly List<Notice> _items = new List<Notice>();

        public void Push(string title, string body, NoticeKind kind = NoticeKind.Info, float life = 4.5f)
        {
            _items.Add(new Notice { Title = title, Body = body, Kind = kind, Life = life });
            if (_items.Count > 6) _items.RemoveAt(0);
        }

        public void Tick(float dt)
        {
            for (var i = _items.Count - 1; i >= 0; i--)
            {
                _items[i].Life -= dt;
                if (_items[i].Life <= 0) _items.RemoveAt(i);
            }
        }

        public void Draw()
        {
            Theme.Ensure();
            var y = 18f;
            for (var i = _items.Count - 1; i >= 0; i--)
            {
                var n = _items[i];
                var fade = n.Life < 0.6f ? Mathf.Clamp01(n.Life / 0.6f) : 1f;
                var slide = n.Life > 4.1f ? 1f - (n.Life - 4.1f) / 0.4f : 1f;
                var x = Screen.width - 328 + (1f - Mathf.Clamp01(slide)) * 40f;
                var rect = new Rect(x, y, 310, 78);
                var prev = GUI.color;
                GUI.color = new Color(1, 1, 1, fade);
                GUI.DrawTexture(rect, Theme.Round);
                GUI.color = new Color(0.08f, 0.08f, 0.08f, 0.94f * fade);
                GUI.DrawTexture(rect, Theme.Round);
                GUI.color = new Color(1, 1, 1, fade);
                GUI.DrawTexture(new Rect(rect.x + 12, rect.y + 14, 50, 50), Theme.Logo, ScaleMode.ScaleToFit);
                GUI.Label(new Rect(rect.x + 72, rect.y + 10, 220, 22), n.Title, Theme.Title);
                GUI.Label(new Rect(rect.x + 72, rect.y + 34, 220, 36), n.Body, Theme.Body);
                GUI.color = prev;
                y += 86;
            }
        }
    }
}
