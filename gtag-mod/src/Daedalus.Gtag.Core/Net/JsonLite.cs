using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace Daedalus.Gtag.Net
{
    /// <summary>Small JSON writer/reader so Core stays netstandard2.1 without extra packages.</summary>
    public static class JsonLite
    {
        public static string Escape(string? s)
        {
            if (s == null) return "";
            var sb = new StringBuilder(s.Length + 8);
            foreach (var c in s)
            {
                switch (c)
                {
                    case '\\': sb.Append("\\\\"); break;
                    case '"': sb.Append("\\\""); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 32) sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            return sb.ToString();
        }

        public static string Snapshot(GameSnapshot game)
        {
            var sb = new StringBuilder();
            sb.Append('{');
            sb.Append("\"client\":\"").Append(Escape(game.Client)).Append("\",");
            sb.Append("\"in_room\":").Append(game.InRoom ? "true" : "false").Append(',');
            sb.Append("\"map\":\"").Append(Escape(game.Map)).Append("\",");
            sb.Append("\"lobby_code\":\"").Append(Escape(game.LobbyCode)).Append("\",");
            sb.Append("\"local_name\":\"").Append(Escape(game.LocalName)).Append("\",");
            sb.Append("\"player_count\":").Append(game.PlayerCount).Append(',');
            sb.Append("\"players\":[");
            for (var i = 0; i < game.Players.Count; i++)
            {
                if (i > 0) sb.Append(',');
                var p = game.Players[i];
                sb.Append("{\"name\":\"").Append(Escape(p.Name)).Append("\",\"mods\":[");
                for (var m = 0; m < p.Mods.Count; m++)
                {
                    if (m > 0) sb.Append(',');
                    sb.Append('"').Append(Escape(p.Mods[m])).Append('"');
                }
                sb.Append("]}");
            }
            sb.Append("],\"mods\":{");
            var first = true;
            foreach (var kv in game.Mods)
            {
                if (!first) sb.Append(',');
                first = false;
                sb.Append('"').Append(Escape(kv.Key)).Append("\":[");
                for (var m = 0; m < kv.Value.Count; m++)
                {
                    if (m > 0) sb.Append(',');
                    sb.Append('"').Append(Escape(kv.Value[m])).Append('"');
                }
                sb.Append(']');
            }
            sb.Append("},\"stats\":{");
            sb.Append("\"time_played_s\":").Append(game.Stats.TimePlayedS).Append(',');
            sb.Append("\"lobbies_joined\":").Append(game.Stats.LobbiesJoined).Append(',');
            sb.Append("\"times_tagged\":").Append(game.Stats.TimesTagged);
            sb.Append("}}");
            return sb.ToString();
        }

        public static string TurnBody(string message, string audioB64, string format, int? conversationId, GameSnapshot game, string? voice)
        {
            var sb = new StringBuilder();
            sb.Append('{');
            sb.Append("\"message\":\"").Append(Escape(message)).Append("\",");
            sb.Append("\"format\":\"").Append(Escape(format)).Append("\",");
            if (!string.IsNullOrEmpty(audioB64))
                sb.Append("\"audio\":\"").Append(audioB64).Append("\",");
            if (conversationId.HasValue)
                sb.Append("\"conversation_id\":").Append(conversationId.Value).Append(',');
            if (!string.IsNullOrEmpty(voice))
                sb.Append("\"voice\":\"").Append(Escape(voice)).Append("\",");
            sb.Append("\"game\":").Append(Snapshot(game));
            sb.Append('}');
            return sb.ToString();
        }

        public static TurnResult ParseTurn(string json, int status)
        {
            var result = new TurnResult { Status = status, Ok = status >= 200 && status < 300 };
            result.Reply = ReadString(json, "reply");
            result.Heard = ReadString(json, "heard");
            result.Model = ReadString(json, "model");
            result.Error = ReadString(json, "error");
            if (string.IsNullOrEmpty(result.Error)) result.Error = ReadString(json, "detail");
            var cid = ReadNumber(json, "conversation_id");
            if (cid.HasValue) result.ConversationId = (int)cid.Value;
            var audio = ReadString(json, "audio");
            if (audio.StartsWith("data:audio/", StringComparison.OrdinalIgnoreCase))
            {
                var comma = audio.IndexOf(',');
                var meta = audio.Substring(5, Math.Max(0, comma - 5));
                result.AudioMime = meta.Split(';')[0];
                if (comma > 0)
                {
                    try { result.Audio = Convert.FromBase64String(audio.Substring(comma + 1)); }
                    catch { result.Audio = Array.Empty<byte>(); }
                }
            }
            result.Actions = ReadActions(json);
            if (status >= 400 && string.IsNullOrEmpty(result.Error)) result.Error = "Request failed.";
            result.Ok = result.Ok && string.IsNullOrEmpty(result.Error);
            return result;
        }

        public static HealthResult ParseHealth(string json, int status)
        {
            var okToken = ReadRaw(json, "ok");
            var ok = status >= 200 && status < 300 && (okToken == "true" || okToken == "1");
            return new HealthResult
            {
                Status = status,
                Ok = ok,
                Model = ReadString(json, "model"),
                Error = ReadString(json, "error")
            };
        }

        static List<SpeakAction> ReadActions(string json)
        {
            var list = new List<SpeakAction>();
            var key = "\"actions\"";
            var at = json.IndexOf(key, StringComparison.OrdinalIgnoreCase);
            if (at < 0) return list;
            var start = json.IndexOf('[', at);
            if (start < 0) return list;
            var end = json.IndexOf(']', start);
            if (end < 0) return list;
            var blob = json.Substring(start, end - start + 1);
            var idx = 0;
            while (idx < blob.Length)
            {
                var objStart = blob.IndexOf('{', idx);
                if (objStart < 0) break;
                var objEnd = blob.IndexOf('}', objStart);
                if (objEnd < 0) break;
                var obj = blob.Substring(objStart, objEnd - objStart + 1);
                var type = ReadString(obj, "type");
                var value = ReadString(obj, "value");
                if (!string.IsNullOrEmpty(type))
                    list.Add(new SpeakAction { Type = type, Value = value });
                idx = objEnd + 1;
            }
            return list;
        }

        public static string ReadString(string json, string key)
        {
            var raw = ReadRaw(json, key);
            if (raw.Length >= 2 && raw[0] == '"')
                return Unescape(raw.Substring(1, raw.Length - 2));
            return raw == "null" ? "" : raw;
        }

        static double? ReadNumber(string json, string key)
        {
            var raw = ReadRaw(json, key);
            if (double.TryParse(raw, NumberStyles.Float, CultureInfo.InvariantCulture, out var n)) return n;
            return null;
        }

        static string ReadRaw(string json, string key)
        {
            if (string.IsNullOrEmpty(json)) return "";
            var needle = "\"" + key + "\"";
            var at = json.IndexOf(needle, StringComparison.OrdinalIgnoreCase);
            if (at < 0) return "";
            var colon = json.IndexOf(':', at + needle.Length);
            if (colon < 0) return "";
            var i = colon + 1;
            while (i < json.Length && char.IsWhiteSpace(json[i])) i++;
            if (i >= json.Length) return "";
            if (json[i] == '"')
            {
                var sb = new StringBuilder();
                sb.Append('"');
                i++;
                while (i < json.Length)
                {
                    var c = json[i++];
                    sb.Append(c);
                    if (c == '\\' && i < json.Length) { sb.Append(json[i++]); continue; }
                    if (c == '"') break;
                }
                return sb.ToString();
            }
            var j = i;
            while (j < json.Length && json[j] != ',' && json[j] != '}' && json[j] != ']') j++;
            return json.Substring(i, j - i).Trim();
        }

        static string Unescape(string s)
        {
            var sb = new StringBuilder(s.Length);
            for (var i = 0; i < s.Length; i++)
            {
                if (s[i] != '\\' || i + 1 >= s.Length) { sb.Append(s[i]); continue; }
                i++;
                switch (s[i])
                {
                    case 'n': sb.Append('\n'); break;
                    case 'r': sb.Append('\r'); break;
                    case 't': sb.Append('\t'); break;
                    case '"': sb.Append('"'); break;
                    case '\\': sb.Append('\\'); break;
                    default: sb.Append(s[i]); break;
                }
            }
            return sb.ToString();
        }
    }
}
