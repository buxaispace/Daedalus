using System;
using System.Collections.Generic;

namespace Daedalus.Gtag.Mods
{
    public sealed class ModFlag
    {
        public string Player { get; set; } = "";
        public List<string> Tags { get; set; } = new List<string>();
        public string Summary => Player + " looks likely modded (" + string.Join(", ", Tags) + ")";
    }

    /// <summary>
    /// Report-only. Reads broadcast custom properties / mod tags the other client already shares.
    /// Never writes properties, never affects other players, never says "cheating".
    /// </summary>
    public static class ModChecker
    {
        static readonly string[] TagKeys = {
            "mods", "allmods", "mod", "modoffset", "modlist", "cosmetx", "cosmetxversion",
            "iiidkmenu", "stupidmenu", "gtagmenu", "menu", "cheatmenu", "plugin", "plugins",
            "bepinex", "hasmods", "modded"
        };

        public static bool IsBroadcastKey(string? key)
        {
            var k = (key ?? "").Trim().ToLowerInvariant().Replace("_", "").Replace("-", "");
            foreach (var tag in TagKeys)
            {
                if (k == tag || k.EndsWith(tag, StringComparison.Ordinal)) return true;
            }
            return k.Contains("mod") && k.Length <= 24;
        }

        public static List<string> TagsFromProperties(IDictionary<string, string>? properties)
        {
            var tags = new List<string>();
            if (properties == null) return tags;
            foreach (var kv in properties)
            {
                if (!IsBroadcastKey(kv.Key)) continue;
                var label = Clean(kv.Value);
                if (string.IsNullOrEmpty(label)) label = Clean(kv.Key);
                if (string.IsNullOrEmpty(label)) continue;
                if (!tags.Exists(t => string.Equals(t, label, StringComparison.OrdinalIgnoreCase)))
                    tags.Add(label);
            }
            return tags;
        }

        public static bool IsLikelyModded(IList<string> tags) => tags != null && tags.Count > 0;

        public static List<ModFlag> Scan(IEnumerable<(string Player, IDictionary<string, string> Properties)> players, string? localName)
        {
            var flags = new List<ModFlag>();
            if (players == null) return flags;
            foreach (var row in players)
            {
                if (string.IsNullOrWhiteSpace(row.Player)) continue;
                if (!string.IsNullOrEmpty(localName) && string.Equals(row.Player.TrimEnd('*'), localName.TrimEnd('*'), StringComparison.OrdinalIgnoreCase))
                    continue;
                var tags = TagsFromProperties(row.Properties);
                if (tags.Count == 0) continue;
                flags.Add(new ModFlag { Player = row.Player, Tags = tags });
            }
            return flags;
        }

        static string Clean(string? raw)
        {
            var s = (raw ?? "").Trim();
            if (s.Length == 0 || s == "0" || s.Equals("false", StringComparison.OrdinalIgnoreCase) || s.Equals("none", StringComparison.OrdinalIgnoreCase))
                return "";
            var buf = new char[Math.Min(s.Length, 24)];
            var n = 0;
            foreach (var c in s)
            {
                if (n >= buf.Length) break;
                if (char.IsLetterOrDigit(c) || c == ' ' || c == '-' || c == '_')
                    buf[n++] = c;
            }
            return new string(buf, 0, n).Trim();
        }
    }
}
