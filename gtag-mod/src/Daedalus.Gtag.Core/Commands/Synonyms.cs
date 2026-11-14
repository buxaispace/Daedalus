using System;
using System.Collections.Generic;

namespace Daedalus.Gtag.Commands
{
    /// <summary>Large spoken synonym banks. Server-side 1.2 also infers from free speech.</summary>
    public static class Synonyms
    {
        public static readonly string[] OutfitSave = {
            "save outfit", "store outfit", "remember outfit", "pin outfit", "save this look",
            "save this fit", "save loadout", "save my outfit", "store this look", "remember this fit",
            "save slot", "store slot", "pin slot", "keep this outfit", "bookmark outfit"
        };

        public static readonly string[] OutfitWear = {
            "wear outfit", "equip outfit", "put on outfit", "load outfit", "switch to outfit",
            "use outfit", "apply outfit", "change to outfit", "wear slot", "equip slot",
            "load slot", "put on my outfit", "wear my look", "wear saved outfit", "swap to outfit"
        };

        public static readonly string[] TimeDay = {
            "make it day", "set day", "daytime", "day time", "morning", "noon", "sunrise",
            "make it morning", "turn it day", "go day", "switch to day"
        };

        public static readonly string[] TimeNight = {
            "make it night", "set night", "nighttime", "night time", "midnight", "go dark",
            "turn it night", "flip night on", "switch to night"
        };

        public static readonly string[] TimeEvening = {
            "make it evening", "set evening", "sunset", "dusk", "golden hour"
        };

        public static readonly string[] TimeDawn = {
            "make it dawn", "set dawn", "sunrise", "first light"
        };

        public static readonly string[] TimeNormal = {
            "reset time", "normal time", "default time", "real time"
        };

        public static readonly string[] WeatherRain = {
            "make it rain", "start raining", "set rain", "rain please", "turn on rain"
        };

        public static readonly string[] WeatherClear = {
            "stop the rain", "stop raining", "clear weather", "make it sunny", "sunny", "clear skies"
        };

        public static readonly string[] WeatherNormal = {
            "normal weather", "reset weather", "default weather"
        };

        public static readonly string[] LobbyHop = {
            "new lobby", "another lobby", "next lobby", "different lobby", "hop lobby",
            "lobby hop", "hop to a new lobby", "find a new lobby", "switch lobby",
            "change lobby", "public lobby", "new room", "another room", "next room",
            "fresh lobby", "reroll lobby", "same map different lobby"
        };

        public static readonly string[] Report = {
            "report", "flag", "report player", "report them", "file a report", "send a report"
        };

        public static readonly string[] RoomSummary = {
            "who's here", "who is here", "who is in the lobby", "who's in the room",
            "room summary", "lobby summary", "read the lobby", "who is in this room",
            "player list", "list players", "lobby code", "what is the code", "mods in here",
            "who looks modded", "anyone modded", "who is likely modded"
        };

        public static readonly string[] SessionStats = {
            "session stats", "my stats", "how long have i played", "time played",
            "how many lobbies", "how many times tagged", "times tagged", "session time"
        };

        public static IReadOnlyDictionary<string, string> ReportReasons { get; } = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["cheating"] = "cheating",
            ["cheat"] = "cheating",
            ["hacker"] = "cheating",
            ["hacking"] = "cheating",
            ["mods"] = "cheating",
            ["toxicity"] = "toxicity",
            ["toxic"] = "toxicity",
            ["rude"] = "toxicity",
            ["hate speech"] = "hatespeech",
            ["hatespeech"] = "hatespeech",
            ["hate"] = "hatespeech",
            ["slur"] = "hatespeech",
            ["harassment"] = "harassment",
            ["harass"] = "harassment",
            ["threatening"] = "threatening",
            ["threat"] = "threatening",
            ["inappropriate name"] = "inappropriatename",
            ["bad name"] = "inappropriatename",
            ["verbal"] = "verbal",
        };
    }
}
