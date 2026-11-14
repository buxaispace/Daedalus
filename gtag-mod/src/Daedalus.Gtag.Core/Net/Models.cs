using System;
using System.Collections.Generic;

namespace Daedalus.Gtag.Net
{
    public sealed class GamePlayer
    {
        public string Name { get; set; } = "";
        public List<string> Mods { get; set; } = new List<string>();
        public bool LikelyModded { get; set; }
    }

    public sealed class GameSnapshot
    {
        public string Client { get; set; } = "daedalus-gtag";
        public bool InRoom { get; set; }
        public string Map { get; set; } = "";
        public string LobbyCode { get; set; } = "";
        public string LocalName { get; set; } = "";
        public int PlayerCount { get; set; }
        public List<GamePlayer> Players { get; set; } = new List<GamePlayer>();
        public Dictionary<string, List<string>> Mods { get; set; } = new Dictionary<string, List<string>>(StringComparer.OrdinalIgnoreCase);
        public SessionNumbers Stats { get; set; } = new SessionNumbers();
    }

    public sealed class SessionNumbers
    {
        public int TimePlayedS { get; set; }
        public int LobbiesJoined { get; set; }
        public int TimesTagged { get; set; }
    }

    public sealed class SpeakAction
    {
        public string Type { get; set; } = "";
        public string Value { get; set; } = "";
    }

    public sealed class TurnResult
    {
        public bool Ok { get; set; }
        public string Reply { get; set; } = "";
        public string Heard { get; set; } = "";
        public string Model { get; set; } = "";
        public int? ConversationId { get; set; }
        public List<SpeakAction> Actions { get; set; } = new List<SpeakAction>();
        public byte[] Audio { get; set; } = Array.Empty<byte>();
        public string AudioMime { get; set; } = "";
        public string Error { get; set; } = "";
        public int Status { get; set; }
    }

    public sealed class HealthResult
    {
        public bool Ok { get; set; }
        public string Model { get; set; } = "";
        public string Error { get; set; } = "";
        public int Status { get; set; }
    }
}
