using System;

namespace Daedalus.Gtag.Stats
{
    public sealed class SessionStats
    {
        readonly DateTime _started = DateTime.UtcNow;
        public int LobbiesJoined { get; private set; }
        public int TimesTagged { get; private set; }
        public int SecondsPlayed => (int)Math.Max(0, (DateTime.UtcNow - _started).TotalSeconds);

        public void MarkLobby() => LobbiesJoined++;
        public void MarkTagged() => TimesTagged++;

        public string Spoken()
        {
            var s = SecondsPlayed;
            var m = s / 60;
            var rem = s % 60;
            return "Session: " + m + " minutes " + rem + " seconds, " + LobbiesJoined + " lobbies joined, tagged " + TimesTagged + " times.";
        }
    }
}
