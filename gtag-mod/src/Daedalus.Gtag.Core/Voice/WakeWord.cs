using System;
using System.Text.RegularExpressions;

namespace Daedalus.Gtag.Voice
{
    /// <summary>
    /// Local wake-word policy. The in-game plugin uses Windows SAPI KeywordRecognizer
    /// (a tiny CFG matcher already on Steam PC) with the grammar "Daedalus" / "Hey Daedalus".
    /// This type is the fallback text/score helper and never ships provider keys.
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
