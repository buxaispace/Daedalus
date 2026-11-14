using System.Collections.Generic;

namespace Daedalus.Gtag.Chat
{
    public sealed class ChatLine
    {
        public string Role { get; set; } = "";
        public string Text { get; set; } = "";
    }

    public sealed class ChatLog
    {
        readonly List<ChatLine> _lines = new List<ChatLine>();
        public int Cap { get; }
        public ChatLog(int cap = 24) { Cap = cap; }
        public IReadOnlyList<ChatLine> Lines => _lines;

        public void ReplaceLastUser(string text)
        {
            var t = (text ?? "").Trim();
            if (t.Length == 0) return;
            for (var i = _lines.Count - 1; i >= 0; i--)
            {
                if (_lines[i].Role == "user")
                {
                    _lines[i].Text = t;
                    return;
                }
            }
            Add("user", t);
        }

        public void Add(string role, string text)
        {
            var t = (text ?? "").Trim();
            if (t.Length == 0) return;
            _lines.Add(new ChatLine { Role = role ?? "", Text = t });
            while (_lines.Count > Cap) _lines.RemoveAt(0);
        }

        public string Render(int maxChars = 700)
        {
            var parts = new List<string>();
            var used = 0;
            for (var i = _lines.Count - 1; i >= 0; i--)
            {
                var label = _lines[i].Role == "assistant" ? "Daedalus" : "You";
                var row = label + ": " + _lines[i].Text;
                if (used + row.Length + 1 > maxChars) break;
                parts.Add(row);
                used += row.Length + 1;
            }
            parts.Reverse();
            return string.Join("\n", parts);
        }
    }
}
