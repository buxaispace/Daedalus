using UnityEngine;

namespace Daedalus.Gtag.VoiceRuntime
{
    internal sealed class AudioPlayer
    {
        readonly AudioSource _source;
        public AudioClip? LastClip { get; private set; }
        public bool Muted { get; set; }
        public bool IsPlaying => _source != null && _source.isPlaying;

        public AudioPlayer(GameObject host)
        {
            _source = host.AddComponent<AudioSource>();
            _source.playOnAwake = false;
            _source.loop = false;
            _source.spatialBlend = 1f;
            _source.minDistance = 0.2f;
            _source.maxDistance = 8f;
            _source.rolloffMode = AudioRolloffMode.Linear;
        }

        public void Stop()
        {
            try { _source?.Stop(); } catch { }
        }

        public AudioClip? PlayWav(byte[] wav)
        {
            if (wav == null || wav.Length < 44 || _source == null) return null;
            if (Muted) return null;
            try
            {
            var rate = System.BitConverter.ToInt32(wav, 24);
            var channels = System.BitConverter.ToInt16(wav, 22);
            var dataSize = System.BitConverter.ToInt32(wav, 40);
            var count = dataSize / 2;
            if (count <= 0) return null;
            var samples = new float[count];
            for (var i = 0; i < count; i++)
            {
                var s = (short)(wav[44 + i * 2] | (wav[45 + i * 2] << 8));
                samples[i] = s / 32768f;
            }
            var frames = channels <= 0 ? count : count / channels;
            var clip = AudioClip.Create("daedalus", frames, channels <= 0 ? 1 : channels, rate <= 0 ? 16000 : rate, false);
            clip.SetData(samples, 0);
            _source.clip = clip;
            LastClip = clip;
            _source.Play();
            return clip;
            }
            catch (System.Exception e)
            {
                Safe.Warn("tts play", e);
                return null;
            }
        }

        public AudioClip? PlayPcmAsWav(byte[] audio, string mime)
        {
            if (audio == null || audio.Length == 0) return null;
            if (audio.Length >= 4 && audio[0] == (byte)'R' && audio[1] == (byte)'I')
                return PlayWav(audio);
            return PlayWav(Daedalus.Gtag.Voice.WavPcm.Wrap(ToShorts(audio), 24000));
        }

        static short[] ToShorts(byte[] data)
        {
            var n = data.Length / 2;
            var s = new short[n];
            for (var i = 0; i < n; i++)
                s[i] = (short)(data[i * 2] | (data[i * 2 + 1] << 8));
            return s;
        }
    }
}
