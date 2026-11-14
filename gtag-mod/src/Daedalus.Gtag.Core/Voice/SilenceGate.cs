namespace Daedalus.Gtag.Voice
{
    /// <summary>Energy VAD used after wake or PTT: keep recording until a stretch of quiet.</summary>
    public sealed class SilenceGate
    {
        readonly float _threshold;
        readonly int _hangFrames;
        int _quiet;

        public SilenceGate(float threshold = 0.012f, int hangFrames = 12)
        {
            _threshold = threshold;
            _hangFrames = hangFrames;
        }

        public void Reset() => _quiet = 0;

        public bool ShouldStop(float rms, bool hasSpeech)
        {
            if (!hasSpeech) return false;
            if (rms >= _threshold)
            {
                _quiet = 0;
                return false;
            }
            _quiet++;
            return _quiet >= _hangFrames;
        }

        public static bool IsSpeech(float rms, float threshold = 0.018f) => rms >= threshold;
    }
}
