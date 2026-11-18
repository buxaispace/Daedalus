using System;
using System.Text.RegularExpressions;

namespace Daedalus.Gtag.Voice
{
    /// <summary>
    /// Local wake-word policy. The in-game plugin spots "Daedalus" with Vosk on the
    /// Unity microphone; this helper matches the same phrase in text. No provider keys.
    /// </summary>
    public static class WakeWord
    {
        public const string Phrase = "Daedalus";
        static readonly Regex Token = new Regex(@"\b(?:hey\s+)?daedalus\b", RegexOptions.IgnoreCase | RegexOptions.Compiled);

        public static bool Matches(string? text)
        {
            if (string.IsNullOrWhiteSpace(text)) return false;
            return Token.IsMatch(text);
        }

        public static string StripWake(string? text)
        {
            if (string.IsNullOrWhiteSpace(text)) return "";
            var cut = Token.Replace(text, " ");
            return Regex.Replace(cut, @"\s+", " ").Trim().Trim(',', '.', '!', '?');
        }
    }
}
