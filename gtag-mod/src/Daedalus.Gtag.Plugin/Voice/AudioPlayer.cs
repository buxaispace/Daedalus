using UnityEngine;

namespace Daedalus.Gtag.VoiceRuntime
{
    internal sealed class AudioPlayer
    {
        readonly AudioSource _source;

        public AudioPlayer(GameObject host)
        {
            _source = host.AddComponent<AudioSource>();
            _source.playOnAwake = false;
            _source.loop = false;
            _source.spatialBlend = 0f;
        }

        public void PlayWav(byte[] wav)
        {
            if (wav == null || wav.Length < 44) return;
            var rate = System.BitConverter.ToInt32(wav, 24);
            var channels = System.BitConverter.ToInt16(wav, 22);
            var dataSize = System.BitConverter.ToInt32(wav, 40);
            var count = dataSize / 2;
            if (count <= 0) return;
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
            _source.Play();
        }

        public void PlayPcmAsWav(byte[] audio, string mime)
        {
            if (audio == null || audio.Length == 0) return;
            if (audio.Length >= 4 && audio[0] == (byte)'R' && audio[1] == (byte)'I')
            {
                PlayWav(audio);
                return;
            }
            PlayWav(Daedalus.Gtag.Voice.WavPcm.Wrap(ToShorts(audio), 24000));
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
