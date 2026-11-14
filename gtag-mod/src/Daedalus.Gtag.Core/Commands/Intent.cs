using System;
using System.Text.RegularExpressions;

namespace Daedalus.Gtag.Commands
{
    public enum IntentKind
    {
        None,
        Chat,
        OutfitSave,
        OutfitWear,
        Time,
        Weather,
        LobbyHop,
        Report,
        RoomSummary,
        SessionStats
    }

    public sealed class Intent
    {
        public IntentKind Kind { get; set; }
        public string Value { get; set; } = "";
        public string Reason { get; set; } = "";
    }

    public static class IntentParser
    {
        static readonly Regex Slot = new Regex(@"\b(?:slot|outfit|look|fit|loadout)?\s*(?:slot\s+|number\s+|num\s+|#\s*)?(\d{1,2})\b", RegexOptions.IgnoreCase | RegexOptions.Compiled);
        static readonly Regex Report = new Regex(
            @"\b(?:report|flag)\s+(?:player\s+|user\s+|gorilla\s+|named\s+)?((?:(?!for\b)[A-Za-z0-9_.\-]+)(?:\s+(?!for\b)[A-Za-z0-9_.\-]+){0,2})(?:\s+for\s+([A-Za-z ]{3,24}))?",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        public static Intent Parse(string? spoken)
        {
            var text = (spoken ?? "").Trim();
            if (text.Length == 0) return new Intent { Kind = IntentKind.None };
            var lower = text.ToLowerInvariant();

            if (ContainsAny(lower, Synonyms.RoomSummary) || lower.Contains("who's here") || lower.Contains("who is here"))
                return new Intent { Kind = IntentKind.RoomSummary };
            if (ContainsAny(lower, Synonyms.SessionStats))
                return new Intent { Kind = IntentKind.SessionStats };

            if (ContainsAny(lower, Synonyms.OutfitSave) || Regex.IsMatch(lower, @"\bsave\b.*\b(outfit|look|fit|slot)\b"))
            {
                var slot = ReadSlot(text, "1");
                return new Intent { Kind = IntentKind.OutfitSave, Value = slot };
            }
            if (ContainsAny(lower, Synonyms.OutfitWear) || Regex.IsMatch(lower, @"\b(wear|equip|load|put on)\b.*\b(outfit|look|fit|slot)\b"))
            {
                var slot = ReadSlot(text, "");
                return new Intent { Kind = IntentKind.OutfitWear, Value = slot };
            }

            if (ContainsAny(lower, Synonyms.LobbyHop))
                return new Intent { Kind = IntentKind.LobbyHop, Value = "public" };

            if (ContainsAny(lower, Synonyms.TimeNight)) return new Intent { Kind = IntentKind.Time, Value = "night" };
            if (ContainsAny(lower, Synonyms.TimeEvening)) return new Intent { Kind = IntentKind.Time, Value = "evening" };
            if (ContainsAny(lower, Synonyms.TimeDawn)) return new Intent { Kind = IntentKind.Time, Value = "dawn" };
            if (ContainsAny(lower, Synonyms.TimeDay)) return new Intent { Kind = IntentKind.Time, Value = "day" };
            if (ContainsAny(lower, Synonyms.TimeNormal)) return new Intent { Kind = IntentKind.Time, Value = "normal" };

            if (ContainsAny(lower, Synonyms.WeatherRain)) return new Intent { Kind = IntentKind.Weather, Value = "rain" };
            if (ContainsAny(lower, Synonyms.WeatherClear)) return new Intent { Kind = IntentKind.Weather, Value = "clear" };
            if (ContainsAny(lower, Synonyms.WeatherNormal)) return new Intent { Kind = IntentKind.Weather, Value = "normal" };

            if (LooksLikeReport(lower))
            {
                var m = Report.Match(text);
                if (!m.Success) return new Intent { Kind = IntentKind.Report, Value = "" };
                var name = m.Groups[1].Value.Trim();
                var reason = NormalizeReason(m.Groups[2].Success ? m.Groups[2].Value : "cheating");
                return new Intent { Kind = IntentKind.Report, Value = name, Reason = reason };
            }

            return new Intent { Kind = IntentKind.Chat, Value = text };
        }

        static bool LooksLikeReport(string lower)
        {
            if (lower.Contains("weather report")) return false;
            foreach (var phrase in Synonyms.Report)
            {
                if (lower.StartsWith(phrase + " ", StringComparison.Ordinal) || lower == phrase)
                    return true;
            }
            return false;
        }

        public static string NormalizeReason(string? raw)
        {
            var key = (raw ?? "").Trim().ToLowerInvariant();
            if (Synonyms.ReportReasons.TryGetValue(key, out var mapped)) return mapped;
            key = Regex.Replace(key, @"[^a-z]+", "");
            if (Synonyms.ReportReasons.TryGetValue(key, out mapped)) return mapped;
            return "cheating";
        }

        static string ReadSlot(string text, string fallback)
        {
            var m = Slot.Match(text);
            if (!m.Success) return fallback;
            if (!int.TryParse(m.Groups[1].Value, out var n) || n < 1 || n > 20) return fallback;
            return n.ToString();
        }

        static bool ContainsAny(string lower, string[] phrases)
        {
            foreach (var p in phrases)
            {
                if (lower.IndexOf(p, StringComparison.Ordinal) >= 0) return true;
            }
            return false;
        }
    }
}
