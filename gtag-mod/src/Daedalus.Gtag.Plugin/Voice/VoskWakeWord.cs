using System;
using System.Collections;
using System.IO;
using System.IO.Compression;
using System.Net.Http;
using System.Runtime.InteropServices;
using BepInEx;
using Daedalus.Gtag.Voice;
using UnityEngine;

namespace Daedalus.Gtag.VoiceRuntime
{
    internal static class VoskPaths
    {
        public static string Root => Path.Combine(Paths.ConfigPath, "Daedalus", "vosk");
        public static string Model => Path.Combine(Root, "vosk-model-small-en-us-0.15");
        public static string Native => Path.Combine(Root, "native");
        public const string ModelUrl = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip";
        public const string NativeUrl = "https://github.com/alphacep/vosk-api/releases/download/v0.3.45/vosk-win64-0.3.45.zip";
    }

    internal static class VoskNative
    {
        [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern IntPtr LoadLibrary(string path);

        [DllImport("kernel32", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern bool SetDllDirectory(string path);

        [DllImport("libvosk", CallingConvention = CallingConvention.Cdecl)]
        public static extern void vosk_set_log_level(int level);

        [DllImport("libvosk", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Ansi)]
        public static extern IntPtr vosk_model_new(string path);

        [DllImport("libvosk", CallingConvention = CallingConvention.Cdecl)]
        public static extern void vosk_model_free(IntPtr model);

        [DllImport("libvosk", CallingConvention = CallingConvention.Cdecl, CharSet = CharSet.Ansi)]
        public static extern IntPtr vosk_recognizer_new_grm(IntPtr model, float sampleRate, string grammar);

        [DllImport("libvosk", CallingConvention = CallingConvention.Cdecl)]
        public static extern void vosk_recognizer_free(IntPtr rec);

        [DllImport("libvosk", CallingConvention = CallingConvention.Cdecl)]
        public static extern int vosk_recognizer_accept_waveform_s(IntPtr rec, short[] data, int length);

        [DllImport("libvosk", CallingConvention = CallingConvention.Cdecl)]
        public static extern IntPtr vosk_recognizer_result(IntPtr rec);

        [DllImport("libvosk", CallingConvention = CallingConvention.Cdecl)]
        public static extern IntPtr vosk_recognizer_partial_result(IntPtr rec);

        public static bool LoadNatives(string folder)
        {
            if (!Directory.Exists(folder)) return false;
            try { SetDllDirectory(folder); } catch { }
            try
            {
                var pluginDir = Paths.PluginPath;
                if (!string.IsNullOrEmpty(pluginDir))
                {
                    Directory.CreateDirectory(pluginDir);
                    foreach (var dll in Directory.GetFiles(folder, "*.dll"))
                    {
                        var dest = Path.Combine(pluginDir, Path.GetFileName(dll));
                        if (!File.Exists(dest)) File.Copy(dll, dest, false);
                    }
                }
            }
            catch { }
            foreach (var dll in Directory.GetFiles(folder, "*.dll"))
            {
                try { LoadLibrary(dll); } catch { }
            }
            var vosk = Path.Combine(folder, "libvosk.dll");
            if (!File.Exists(vosk)) return false;
            return LoadLibrary(vosk) != IntPtr.Zero;
        }
    }

    internal static class VoskInstaller
    {
        public static bool Ready { get; private set; }
        public static string Error { get; private set; } = "";

        public static IEnumerator Ensure()
        {
            if (Ready) yield break;
            string? err = null;
            var task = System.Threading.Tasks.Task.Run(() =>
            {
                try { Download(); Ready = Directory.Exists(VoskPaths.Model) && File.Exists(Path.Combine(VoskPaths.Native, "libvosk.dll")); }
                catch (Exception e) { err = e.GetType().Name + " " + e.Message; }
            });
            while (!task.IsCompleted) yield return null;
            if (!Ready)
            {
                Error = err ?? "Vosk files missing.";
                Safe.Warn("wake word", new Exception(Error));
            }
        }

        static void Download()
        {
            Directory.CreateDirectory(VoskPaths.Root);
            Directory.CreateDirectory(VoskPaths.Native);
            if (!Directory.Exists(VoskPaths.Model))
                UnzipUrl(VoskPaths.ModelUrl, VoskPaths.Root, false);
            if (!File.Exists(Path.Combine(VoskPaths.Native, "libvosk.dll")))
                UnzipUrl(VoskPaths.NativeUrl, VoskPaths.Native, true);
        }

        static void UnzipUrl(string url, string dest, bool flattenDlls)
        {
            using var http = new HttpClient { Timeout = TimeSpan.FromMinutes(8) };
            var zipBytes = http.GetByteArrayAsync(url).GetAwaiter().GetResult();
            using var ms = new MemoryStream(zipBytes);
            using var zip = new ZipArchive(ms, ZipArchiveMode.Read);
            foreach (var entry in zip.Entries)
            {
                if (string.IsNullOrEmpty(entry.Name) || entry.Length == 0) continue;
                string outPath;
                if (flattenDlls)
                {
                    if (!entry.Name.EndsWith(".dll", StringComparison.OrdinalIgnoreCase)) continue;
                    outPath = Path.Combine(dest, entry.Name);
                }
                else
                    outPath = Path.Combine(dest, entry.FullName.Replace('/', Path.DirectorySeparatorChar));
                var dir = Path.GetDirectoryName(outPath);
                if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                entry.ExtractToFile(outPath, true);
            }
        }
    }

    internal sealed class VoskWakeWord : IDisposable
    {
        const int Rate = 16000;
        const string Grammar = "[\"daedalus\",\"hey daedalus\",\"[unk]\"]";
        IntPtr _model;
        IntPtr _rec;
        AudioClip? _clip;
        string? _device;
        int _last;
        float _cool;
        public event Action? Woke;
        public bool Available { get; private set; }
        public bool Paused { get; private set; }

        public void Start()
        {
            if (!VoskInstaller.Ready) return;
            if (!VoskNative.LoadNatives(VoskPaths.Native))
            {
                Safe.Warn("wake word", new Exception("libvosk.dll failed to load"));
                return;
            }
            try
            {
                VoskNative.vosk_set_log_level(-1);
                _model = VoskNative.vosk_model_new(VoskPaths.Model);
                if (_model == IntPtr.Zero) throw new Exception("vosk model failed");
                _rec = VoskNative.vosk_recognizer_new_grm(_model, Rate, Grammar);
                if (_rec == IntPtr.Zero) throw new Exception("vosk grammar failed");
                OpenMic();
                Available = true;
                Safe.Info("wake word vosk");
            }
            catch (Exception e)
            {
                Available = false;
                Safe.Warn("wake word", e);
            }
        }

        void OpenMic()
        {
            _device = Microphone.devices != null && Microphone.devices.Length > 0 ? Microphone.devices[0] : null;
            _clip = Microphone.Start(_device, true, 4, Rate);
            _last = 0;
        }

        public void Pause()
        {
            Paused = true;
            try { Microphone.End(_device); } catch { }
            _clip = null;
        }

        public void Resume()
        {
            if (!Available) return;
            Paused = false;
            try { OpenMic(); } catch (Exception e) { Safe.Warn("wake mic", e); }
        }

        public void Pump(float dt)
        {
            if (!Available || Paused || _clip == null || _rec == IntPtr.Zero) return;
            _cool -= dt;
            try
            {
                var pos = Microphone.GetPosition(_device);
                if (pos < 0) return;
                var samples = _clip.samples;
                var got = pos >= _last ? pos - _last : samples - _last + pos;
                if (got < 1600) return;
                var data = new float[got];
                _clip.GetData(data, _last);
                _last = pos;
                var block = new short[data.Length];
                for (var i = 0; i < data.Length; i++)
                    block[i] = (short)(Mathf.Clamp(data[i], -1f, 1f) * 32767f);
                var end = VoskNative.vosk_recognizer_accept_waveform_s(_rec, block, block.Length) != 0;
                var json = Ptr(end ? VoskNative.vosk_recognizer_result(_rec) : VoskNative.vosk_recognizer_partial_result(_rec));
                if (_cool > 0) return;
                if (WakeWord.Matches(json) || (json ?? "").IndexOf("daedalus", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    _cool = 1.2f;
                    Woke?.Invoke();
                }
            }
            catch (Exception e) { Safe.Warn("wake pump", e); }
        }

        static string Ptr(IntPtr p) => p == IntPtr.Zero ? "" : Marshal.PtrToStringAnsi(p) ?? "";

        public void Dispose()
        {
            Pause();
            try { if (_rec != IntPtr.Zero) VoskNative.vosk_recognizer_free(_rec); } catch { }
            try { if (_model != IntPtr.Zero) VoskNative.vosk_model_free(_model); } catch { }
            _rec = IntPtr.Zero;
            _model = IntPtr.Zero;
            Available = false;
        }
    }
}
