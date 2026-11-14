using System;
using System.IO;
using System.Reflection;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    internal static class Assets
    {
        static Texture2D? _logo;
        static Font? _title;
        static Font? _body;
        static bool _fontLogged;

        public static Texture2D Logo()
        {
            if (_logo != null) return _logo;
            _logo = new Texture2D(2, 2);
            try
            {
                var bytes = Resource("Daedalus.Gtag.logo.png");
                if (bytes.Length > 0) _logo.LoadImage(bytes);
            }
            catch (Exception e) { Safe.Warn("logo", e); }
            return _logo;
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
            Font? font = null;
            var pick = title
                ? new[] { "Orbitron", "Orbitron-Bold", "Arial", "Segoe UI", "Liberation Sans" }
                : new[] { "IBM Plex Sans", "IBMPlexSans", "Segoe UI", "Arial", "Liberation Sans" };
            foreach (var name in pick)
            {
                font = OsFont(name);
                if (font != null) { LogFont(name); return font; }
            }
            try
            {
                var installed = UnityEngine.Font.GetOSInstalledFontNames();
                if (installed != null)
                {
                    var needle = title ? "orbitron" : "plex";
                    foreach (var n in installed)
                    {
                        if (n != null && n.IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0)
                        {
                            font = OsFont(n);
                            if (font != null) { LogFont(n); return font; }
                        }
                    }
                    foreach (var n in installed)
                    {
                        if (n != null && n.IndexOf("Arial", StringComparison.OrdinalIgnoreCase) >= 0)
                        {
                            font = OsFont(n);
                            if (font != null) { LogFont(n); return font; }
                        }
                    }
                }
            }
            catch (Exception e) { Safe.Warn("os fonts", e); }
            foreach (var builtin in new[] { "LegacyRuntime.ttf", "Arial.ttf", "LegacyRuntime.otf" })
            {
                try
                {
                    font = Resources.GetBuiltinResource<Font>(builtin);
                    if (font != null) { LogFont(builtin); return font; }
                }
                catch { }
            }
            LogFont("(none)");
            return null;
        }

        static Font? OsFont(string name)
        {
            try { return UnityEngine.Font.CreateDynamicFontFromOSFont(name, 16); }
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
            }
            catch (Exception e) { Safe.Warn("write fonts", e); }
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
