using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using BepInEx;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    internal static class Assets
    {
        const int FrPrivate = 0x10;
        static Texture2D? _logo;
        static bool _logoOk;
        static Font? _title;
        static Font? _body;
        static bool _fontLogged;

        [DllImport("gdi32", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern int AddFontResourceExW(string lpszFilename, uint fl, IntPtr pdv);

        public static bool LogoReady => _logoOk && _logo != null && _logo.width > 8;
        public static Texture2D Logo()
        {
            if (_logo != null) return _logo;
            _logo = new Texture2D(2, 2, TextureFormat.RGBA32, false);
            try
            {
                byte[] bytes = Array.Empty<byte>();
                foreach (var path in LogoPaths())
                {
                    if (File.Exists(path))
                    {
                        bytes = File.ReadAllBytes(path);
                        if (bytes.Length > 0) break;
                    }
                }
                if (bytes.Length == 0) bytes = Resource("Daedalus.Gtag.logo.png");
                if (bytes.Length > 0 && _logo.LoadImage(bytes) && _logo.width > 8)
                {
                    _logo.wrapMode = TextureWrapMode.Clamp;
                    _logo.filterMode = FilterMode.Bilinear;
                    KeyBlackToAlpha(_logo);
                    _logoOk = true;
                }
            }
            catch (Exception e) { Safe.Warn("logo", e); }
            return _logo;
        }

        static void KeyBlackToAlpha(Texture2D tex)
        {
            try
            {
                var p = tex.GetPixels();
                var hasAlpha = false;
                for (var i = 0; i < p.Length; i++)
                {
                    if (p[i].a < 0.97f) { hasAlpha = true; break; }
                }
                if (hasAlpha) return;
                for (var i = 0; i < p.Length; i++)
                {
                    var m = Mathf.Max(p[i].r, Mathf.Max(p[i].g, p[i].b));
                    p[i] = new Color(p[i].r, p[i].g, p[i].b, m);
                }
                tex.SetPixels(p);
                tex.Apply(false, false);
            }
            catch { }
        }

        static string[] LogoPaths()
        {
            var dir = PluginDir();
            return new[]
            {
                Path.Combine(dir, "logo.png"),
                Path.Combine(Paths.PluginPath ?? dir, "Daedalus", "logo.png"),
                Path.Combine(Paths.PluginPath ?? dir, "logo.png")
            };
        }

        public static string PluginDir()
        {
            try
            {
                var loc = Assembly.GetExecutingAssembly().Location;
                if (!string.IsNullOrEmpty(loc)) return Path.GetDirectoryName(loc) ?? ".";
            }
            catch { }
            return Paths.PluginPath ?? ".";
        }

        public static Font? Font(bool title)
        {
            if (title)
            {
                if (_title != null) return _title;
                _title = LoadFont(true);
                return _title;
            }
            if (_body != null) return _body;
            _body = LoadFont(false);
            return _body;
        }

        static Font? LoadFont(bool title)
        {
            var file = title ? "Orbitron-Bold.ttf" : "IBMPlexSans-Regular.ttf";
            var family = title ? "Orbitron" : "IBM Plex Sans";
            foreach (var folder in FontFolders())
            {
                var path = Path.Combine(folder, file);
                if (!File.Exists(path)) continue;
                TryRegister(path);
                var fromFile = TryPathFont(path) ?? OsFont(family);
                if (fromFile != null) { LogFont(file); return fromFile; }
            }
            var os = OsFont(family) ?? OsFont(title ? "Orbitron-Bold" : "IBMPlexSans");
            if (os != null) { LogFont(family + " (OS)"); return os; }
            foreach (var builtin in new[] { "LegacyRuntime.ttf", "Arial.ttf" })
            {
                try
                {
                    var f = Resources.GetBuiltinResource<Font>(builtin);
                    if (f != null) { LogFont(builtin); return f; }
                }
                catch { }
            }
            LogFont("none");
            return null;
        }

        static string[] FontFolders()
        {
            var plugin = Path.Combine(PluginDir(), "fonts");
            var cfg = Path.Combine(Application.persistentDataPath ?? ".", "Daedalus", "fonts");
            return new[] { plugin, cfg };
        }

        static void TryRegister(string path)
        {
            try { AddFontResourceExW(path, FrPrivate, IntPtr.Zero); }
            catch { }
        }

        static Font? TryPathFont(string path)
        {
            try
            {
                var ctor = typeof(Font).GetConstructor(new[] { typeof(string) });
                if (ctor != null)
                {
                    var font = ctor.Invoke(new object[] { path }) as Font;
                    if (font != null) return font;
                }
            }
            catch { }
            return null;
        }

        static Font? OsFont(string name)
        {
            try { return UnityEngine.Font.CreateDynamicFontFromOSFont(name, 48); }
            catch { return null; }
        }

        static void LogFont(string name)
        {
            if (_fontLogged) return;
            _fontLogged = true;
            Safe.Info("font " + name);
        }

        public static void WriteBundledFonts(string folder)
        {
            try
            {
                Directory.CreateDirectory(folder);
                Write(folder, "Orbitron-Bold.ttf", "Daedalus.Gtag.Orbitron-Bold.ttf");
                Write(folder, "IBMPlexSans-Regular.ttf", "Daedalus.Gtag.IBMPlexSans-Regular.ttf");
                var pluginFonts = Path.Combine(PluginDir(), "fonts");
                Directory.CreateDirectory(pluginFonts);
                Write(pluginFonts, "Orbitron-Bold.ttf", "Daedalus.Gtag.Orbitron-Bold.ttf");
                Write(pluginFonts, "IBMPlexSans-Regular.ttf", "Daedalus.Gtag.IBMPlexSans-Regular.ttf");
            }
            catch { }
        }

        static void Write(string folder, string file, string resource)
        {
            var dest = Path.Combine(folder, file);
            if (File.Exists(dest)) return;
            var bytes = Resource(resource);
            if (bytes.Length > 0) File.WriteAllBytes(dest, bytes);
        }

        static byte[] Resource(string name)
        {
            var asm = Assembly.GetExecutingAssembly();
            using var stream = asm.GetManifestResourceStream(name);
            if (stream == null) return Array.Empty<byte>();
            using var ms = new MemoryStream();
            stream.CopyTo(ms);
            return ms.ToArray();
        }
    }
}
