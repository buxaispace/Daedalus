using System;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    internal static class Theme
    {
        public static readonly Color Black = new Color(0.06f, 0.06f, 0.06f, 0.94f);
        public static readonly Color Panel = new Color(0.10f, 0.10f, 0.10f, 0.96f);
        public static readonly Color Gray = new Color(0.28f, 0.28f, 0.28f, 0.95f);
        public static readonly Color White = Color.white;
        public static readonly Color Mute = new Color(0.82f, 0.82f, 0.82f, 1f);

        public static Texture2D Round { get; private set; } = Texture2D.whiteTexture;
        public static Texture2D Pill { get; private set; } = Texture2D.whiteTexture;
        public static Texture2D Ring { get; private set; } = Texture2D.whiteTexture;
        public static Texture2D Logo { get; private set; } = Texture2D.whiteTexture;
        public static GUIStyle Title = new GUIStyle();
        public static GUIStyle Body = new GUIStyle();
        public static GUIStyle Button = new GUIStyle();
        public static GUIStyle PanelBox = new GUIStyle();

        public static void Ensure()
        {
            if (Round != null && Round != Texture2D.whiteTexture && Title.fontSize > 0) return;
            try
            {
                Round = Rounded(64, 18);
                Pill = Rounded(128, 32);
                Ring = MakeRing(64, 6);
                Logo = Assets.Logo();
                Title = Label(28, true, TextAnchor.MiddleLeft);
                Body = Label(18, false, TextAnchor.UpperLeft);
                Body.wordWrap = true;
                Button = new GUIStyle(Title)
                {
                    fontSize = 14,
                    alignment = TextAnchor.MiddleCenter,
                    padding = new RectOffset(18, 18, 8, 8)
                };
                Button.normal.background = Pill;
                Button.hover.background = Pill;
                Button.normal.textColor = White;
                PanelBox = new GUIStyle();
                PanelBox.normal.background = Round;
                PanelBox.padding = new RectOffset(16, 16, 14, 14);
            }
            catch (Exception e) { Safe.Warn("theme", e); }
        }

        static GUIStyle Label(int size, bool title, TextAnchor align)
        {
            var s = new GUIStyle();
            s.fontSize = size;
            s.fontStyle = title ? FontStyle.Bold : FontStyle.Normal;
            s.alignment = align;
            s.normal.textColor = White;
            s.wordWrap = true;
            var font = Assets.Font(title);
            if (font != null) s.font = font;
            return s;
        }

        public static Texture2D Rounded(int size, int radius)
        {
            var tex = new Texture2D(size, size);
            var r = radius;
            for (var y = 0; y < size; y++)
            for (var x = 0; x < size; x++)
            {
                var dx = Math.Min(x, size - 1 - x);
                var dy = Math.Min(y, size - 1 - y);
                var inside = dx >= r || dy >= r || (dx - r) * (dx - r) + (dy - r) * (dy - r) <= r * r;
                tex.SetPixel(x, y, inside ? Color.white : Color.clear);
            }
            tex.Apply();
            return tex;
        }

        static Texture2D MakeRing(int size, int thickness)
        {
            var tex = new Texture2D(size, size);
            var c = (size - 1) * 0.5f;
            var outer = c - 1;
            var inner = outer - thickness;
            for (var y = 0; y < size; y++)
            for (var x = 0; x < size; x++)
            {
                var dx = x - c;
                var dy = y - c;
                var d = (float)Math.Sqrt(dx * dx + dy * dy);
                var on = d <= outer && d >= inner;
                tex.SetPixel(x, y, on ? Color.white : Color.clear);
            }
            tex.Apply();
            return tex;
        }
    }
}
