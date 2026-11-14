namespace UnityEngine
{
    public class AudioClip : Object
    {
        public int frequency = 16000;
        public int channels = 1;
        public int samples;
        public float length;
        public static AudioClip Create(string name, int lengthSamples, int channels, int frequency, bool stream) =>
            new AudioClip { name = name, samples = lengthSamples, channels = channels, frequency = frequency };
        public void SetData(float[] data, int offsetSamples) { }
        public void GetData(float[] data, int offsetSamples) { }
    }

    public class AudioSource : Behaviour
    {
        public AudioClip clip;
        public bool loop;
        public bool playOnAwake;
        public float volume = 1f;
        public float spatialBlend;
        public float minDistance = 0.2f;
        public float maxDistance = 20f;
        public bool spatialize;
        public bool isPlaying;
        public AudioRolloffMode rolloffMode;
        public void Play() { isPlaying = true; }
        public void Stop() { isPlaying = false; }
        public void PlayOneShot(AudioClip clip) { }
    }

    public enum AudioRolloffMode { Logarithmic = 0, Linear = 1, Custom = 2 }

    public static class Microphone
    {
        public static string[] devices => new[] { "Default" };
        public static AudioClip Start(string deviceName, bool loop, int lengthSec, int frequency) =>
            AudioClip.Create("mic", lengthSec * frequency, 1, frequency, false);
        public static void End(string deviceName) { }
        public static int GetPosition(string deviceName) => 0;
        public static bool IsRecording(string deviceName) => false;
        public static void GetDeviceCaps(string deviceName, out int minFreq, out int maxFreq) { minFreq = 16000; maxFreq = 48000; }
    }
}
