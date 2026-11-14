using System;
using System.IO;
using System.Text;

namespace Daedalus.Gtag.Voice
{
    public static class WavPcm
    {
        public static byte[] Wrap(short[] samples, int sampleRate = 16000)
        {
            if (samples == null) samples = Array.Empty<short>();
            var dataSize = samples.Length * 2;
            using var ms = new MemoryStream(44 + dataSize);
            using var w = new BinaryWriter(ms, Encoding.ASCII, true);
            w.Write(Encoding.ASCII.GetBytes("RIFF"));
            w.Write(36 + dataSize);
            w.Write(Encoding.ASCII.GetBytes("WAVE"));
            w.Write(Encoding.ASCII.GetBytes("fmt "));
            w.Write(16);
            w.Write((short)1);
            w.Write((short)1);
            w.Write(sampleRate);
            w.Write(sampleRate * 2);
            w.Write((short)2);
            w.Write((short)16);
            w.Write(Encoding.ASCII.GetBytes("data"));
            w.Write(dataSize);
            foreach (var s in samples) w.Write(s);
            return ms.ToArray();
        }

        public static float Rms(short[] samples, int start, int count)
        {
            if (samples == null || count <= 0) return 0f;
            double acc = 0;
            var end = Math.Min(samples.Length, start + count);
            var n = 0;
            for (var i = Math.Max(0, start); i < end; i++)
            {
                var v = samples[i] / 32768.0;
                acc += v * v;
                n++;
            }
            if (n == 0) return 0f;
            return (float)Math.Sqrt(acc / n);
        }
    }
}
