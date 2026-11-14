using System;
using System.Collections.Generic;

namespace Daedalus.Gtag.Report
{
    public sealed class ReportDecision
    {
        public bool CanReport { get; set; }
        public string Target { get; set; } = "";
        public string Reason { get; set; } = "cheating";
        public string Message { get; set; } = "";
    }

    public static class ReportGuard
    {
        public static ReportDecision Decide(string? requestedName, string? reason, string? localName, IReadOnlyList<string> lobbyNames)
        {
            var want = (requestedName ?? "").Trim();
            var local = (localName ?? "").Trim();
            var why = string.IsNullOrWhiteSpace(reason) ? "cheating" : reason.Trim().ToLowerInvariant();
            if (want.Length == 0)
                return new ReportDecision { Message = "Who should I report?" };

            if (!string.IsNullOrEmpty(local) && NamesMatch(want, local))
                return new ReportDecision { Message = "I won't report you." };

            var matches = new List<string>();
            foreach (var name in lobbyNames ?? Array.Empty<string>())
            {
                if (string.IsNullOrWhiteSpace(name)) continue;
                if (NamesMatch(want, name)) matches.Add(name.Trim());
            }

            if (matches.Count == 0)
                return new ReportDecision { Message = "I don't see anyone by that name." };
            if (matches.Count > 1)
                return new ReportDecision { Message = "Several players match that name. Be more specific." };

            var target = matches[0];
            if (!string.IsNullOrEmpty(local) && NamesMatch(target, local))
                return new ReportDecision { Message = "I won't report you." };

            return new ReportDecision { CanReport = true, Target = target, Reason = why };
        }

        public static bool NamesMatch(string a, string b)
        {
            var left = Normalize(a);
            var right = Normalize(b);
            if (left.Length == 0 || right.Length == 0) return false;
            if (left == right) return true;
            if (left.Length >= 3 && right.StartsWith(left, StringComparison.Ordinal)) return true;
            if (right.Length >= 3 && left.StartsWith(right, StringComparison.Ordinal)) return true;
            return false;
        }

        static string Normalize(string name)
        {
            var chars = (name ?? "").Trim().TrimEnd('*').ToLowerInvariant().ToCharArray();
            var buf = new char[chars.Length];
            var n = 0;
            foreach (var c in chars)
            {
                if (char.IsLetterOrDigit(c) || c == '_' || c == '.' || c == '-')
                    buf[n++] = c;
            }
            return new string(buf, 0, n);
        }
    }
}
