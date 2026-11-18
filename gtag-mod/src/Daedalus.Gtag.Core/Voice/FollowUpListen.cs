namespace Daedalus.Gtag.Voice
{
    /// <summary>After a reply, keep the mic open briefly with no wake word.</summary>
    public sealed class FollowUpListen
    {
        public float Seconds { get; set; } = 4.5f;
        public bool Armed { get; private set; }
        public float Until { get; private set; }

        public void Arm(float now)
        {
            Armed = true;
            Until = now + Seconds;
        }

        public void Clear()
        {
            Armed = false;
            Until = 0f;
        }

        public bool Expired(float now) => Armed && now >= Until;
    }
}
