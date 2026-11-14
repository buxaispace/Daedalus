namespace UnityEngine
{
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
