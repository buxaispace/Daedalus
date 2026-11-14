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

        public static Texture2D Logo()
        {
            if (_logo != null) return _logo;
            _logo = new Texture2D(2, 2);
            var bytes = Resource("Daedalus.Gtag.logo.png");
            if (bytes.Length > 0) _logo.LoadImage(bytes);
            return _logo;
        }

        public static Font Font(bool title)
        {
            if (title)
            {
                if (_title != null) return _title;
                _title = OsFont("Orbitron") ?? OsFont("Arial") ?? new Font();
                return _title;
            }
            if (_body != null) return _body;
            _body = OsFont("IBM Plex Sans") ?? OsFont("Segoe UI") ?? OsFont("Arial") ?? new Font();
            return _body;
        }

        static Font? OsFont(string name) => UnityEngine.Font.CreateDynamicFontFromOSFont(name, 16);

        public static void WriteBundledFonts(string folder)
        {
            Directory.CreateDirectory(folder);
            Write(folder, "Orbitron-Bold.ttf", "Daedalus.Gtag.Orbitron-Bold.ttf");
            Write(folder, "IBMPlexSans-Regular.ttf", "Daedalus.Gtag.IBMPlexSans-Regular.ttf");
            Write(folder, "OFL-Orbitron.txt", null);
        }

        static void Write(string folder, string file, string? resource)
        {
            var dest = Path.Combine(folder, file);
            if (File.Exists(dest) || resource == null) return;
            var bytes = Resource(resource);
            if (bytes.Length > 0) File.WriteAllBytes(dest, bytes);
        }

        static byte[] Resource(string name)
        {
            var asm = Assembly.GetExecutingAssembly();
            using var stream = asm.GetManifestResourceStream(name);
            if (stream == null) return System.Array.Empty<byte>();
            using var ms = new MemoryStream();
            stream.CopyTo(ms);
            return ms.ToArray();
        }
    }
}
