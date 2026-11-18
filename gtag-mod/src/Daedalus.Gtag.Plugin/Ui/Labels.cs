using System;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;
using UnityEngine.Rendering;

namespace Daedalus.Gtag.Ui
{
    internal sealed class WorldLabel
    {
        public readonly GameObject Go;
        public readonly Component? Tmp;
        public readonly TextMesh? Mesh;
        Font? _font;

        public WorldLabel(GameObject go, Component? tmp, TextMesh? mesh)
        {
            Go = go;
            Tmp = tmp;
            Mesh = mesh;
            _font = mesh != null ? mesh.font : null;
            if (mesh != null) MeshFonts.Watch(mesh);
        }

        public string text
        {
            get
            {
                if (Tmp != null) return TmpBorrow.GetString(Tmp, "text");
                return Mesh != null ? Mesh.text : "";
            }
            set => Set(value);
        }

        public void Set(string value)
        {
            var s = value ?? "";
            if (Tmp != null)
            {
                TmpBorrow.Set(Tmp, "text", s);
                return;
            }
            if (Mesh == null) return;
            if (_font != null)
            {
                try { _font.RequestCharactersInTexture(s.Length == 0 ? "Daedalus" : s, Mesh.fontSize, Mesh.fontStyle); }
                catch { }
            }
            Mesh.text = s;
            World.BindWorldFont(Mesh);
        }
    }

    internal static class MeshFonts
    {
        static readonly List<TextMesh> Live = new List<TextMesh>();
        static bool _hooked;

        public static void Watch(TextMesh tm)
        {
            if (tm == null) return;
            if (!_hooked)
            {
                _hooked = true;
                try { Font.textureRebuilt += OnRebuild; }
                catch (Exception e) { Safe.Warn("font rebuilt", e); }
            }
            Live.Add(tm);
        }

        static void OnRebuild(Font font)
        {
            for (var i = Live.Count - 1; i >= 0; i--)
            {
                var tm = Live[i];
                if (tm == null) { Live.RemoveAt(i); continue; }
                if (tm.font != font) continue;
                World.BindWorldFont(tm);
            }
        }
    }

    internal static class TmpBorrow
    {
        static bool _logged;
        static Type? _tmpPro;
        static Type? _tmpText;
        static object? _font;
        static Material? _mat;
        static string _fontName = "";

        public static bool Ready
        {
            get
            {
                Ensure();
                return _tmpPro != null && _font != null;
            }
        }

        public static string FontName => _fontName;

        static void Ensure()
        {
            if (_tmpPro == null)
            {
                _tmpPro = Find("TMPro.TextMeshPro");
                _tmpText = Find("TMPro.TMP_Text") ?? _tmpPro;
            }
            if (_font == null) Borrow();
        }

        static Type? Find(string name)
        {
            var t = Type.GetType(name + ", Unity.TextMeshPro", false)
                    ?? Type.GetType(name + ", Unity.TextMeshPro, Version=0.0.0.0, Culture=neutral, PublicKeyToken=null", false);
            if (t != null) return t;
            foreach (var a in AppDomain.CurrentDomain.GetAssemblies())
            {
                try
                {
                    t = a.GetType(name, false);
                    if (t != null) return t;
                }
                catch { }
            }
            return null;
        }

        static void Borrow()
        {
            if (_tmpText == null) return;
            try
            {
                foreach (var o in FindTmp())
                {
                    if (o == null) continue;
                    var font = Get(o, "font");
                    if (font == null) continue;
                    _font = font;
                    _mat = Get(o, "fontSharedMaterial") as Material ?? Get(o, "fontMaterial") as Material;
                    _fontName = FontLabel(font);
                    return;
                }
            }
            catch (Exception e) { Safe.Warn("tmp borrow", e); }
            try
            {
                var settings = Find("TMPro.TMP_Settings");
                var def = settings?.GetProperty("defaultFontAsset", BindingFlags.Public | BindingFlags.Static)?.GetValue(null);
                if (def != null)
                {
                    _font = def;
                    _fontName = FontLabel(def);
                }
            }
            catch { }
        }

        static UnityEngine.Object[] FindTmp()
        {
            try
            {
                var byType = typeof(UnityEngine.Object).GetMethod("FindObjectsOfType", new[] { typeof(Type) });
                if (byType != null && byType.Invoke(null, new object[] { _tmpText }) is UnityEngine.Object[] a && a.Length > 0)
                    return a;
            }
            catch { }
            try { return Resources.FindObjectsOfTypeAll(_tmpText); }
            catch { return Array.Empty<UnityEngine.Object>(); }
        }

        static string FontLabel(object font)
        {
            try
            {
                if (font is UnityEngine.Object u && !string.IsNullOrEmpty(u.name)) return u.name;
            }
            catch { }
            return font.GetType().Name;
        }

        public static Component? Add(GameObject go, Vector2 rect, bool title, TextAnchor anchor)
        {
            Ensure();
            if (_tmpPro == null || _font == null) return null;
            Component c;
            try { c = go.AddComponent(_tmpPro); }
            catch (Exception e) { Safe.Warn("tmp add", e); return null; }
            Set(c, "font", _font);
            if (_mat != null)
            {
                try
                {
                    var copy = new Material(_mat);
                    copy.renderQueue = 3100;
                    Set(c, "fontSharedMaterial", copy);
                }
                catch { }
            }
            Set(c, "color", Color.white);
            Set(c, "enableWordWrapping", !title || anchor == TextAnchor.UpperLeft);
            Set(c, "richText", false);
            Set(c, "fontSize", title ? 0.028f : 0.016f);
            Set(c, "enableAutoSizing", true);
            Set(c, "fontSizeMin", 0.004f);
            Set(c, "minFontSize", 0.004f);
            Set(c, "fontSizeMax", title ? 0.04f : 0.022f);
            Set(c, "maxFontSize", title ? 0.04f : 0.022f);
            SetAlign(c, anchor);
            try
            {
                var rt = go.GetComponent<RectTransform>() ?? go.AddComponent<RectTransform>();
                rt.sizeDelta = rect;
                rt.pivot = new Vector2(0.5f, 0.5f);
                rt.localScale = Vector3.one;
            }
            catch { }
            try
            {
                var rend = go.GetComponent<MeshRenderer>() ?? go.GetComponent<Renderer>();
                if (rend != null)
                {
                    rend.shadowCastingMode = ShadowCastingMode.Off;
                    rend.receiveShadows = false;
                    if (rend.sharedMaterial != null) rend.sharedMaterial.renderQueue = 3100;
                }
            }
            catch { }
            return c;
        }

        static void SetAlign(Component c, TextAnchor anchor)
        {
            var t = Find("TMPro.TextAlignmentOptions");
            if (t == null) return;
            string name = anchor switch
            {
                TextAnchor.MiddleCenter => "Center",
                TextAnchor.UpperLeft => "TopLeft",
                TextAnchor.MiddleLeft => "Left",
                TextAnchor.UpperCenter => "Top",
                _ => "Left"
            };
            try { Set(c, "alignment", Enum.Parse(t, name)); }
            catch
            {
                try { Set(c, "alignment", Enum.Parse(t, "Center")); } catch { }
            }
        }

        public static void Set(object target, string prop, object value)
        {
            try
            {
                var p = target.GetType().GetProperty(prop);
                if (p != null && p.CanWrite) p.SetValue(target, value, null);
            }
            catch { }
        }

        public static object? Get(object target, string prop)
        {
            try { return target.GetType().GetProperty(prop)?.GetValue(target, null); }
            catch { return null; }
        }

        public static string GetString(object target, string prop)
        {
            var v = Get(target, prop);
            return v as string ?? "";
        }

        public static void LogOnce(bool tmp)
        {
            if (_logged) return;
            _logged = true;
            if (tmp) Safe.Info("text tmp " + (_fontName.Length == 0 ? "borrowed" : _fontName));
            else
            {
                var f = Assets.Font(true);
                Safe.Info("text textmesh " + (f != null && !string.IsNullOrEmpty(f.name) ? f.name : "Orbitron"));
            }
        }
    }
}
