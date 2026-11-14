using System.Text.RegularExpressions;

namespace Daedalus.Gtag.Speech
{
    public static class SpeakText
    {
        static readonly Regex Fence = new Regex(@"```[\s\S]*?```", RegexOptions.Compiled);
        static readonly Regex Link = new Regex(@"\[([^\]]+)\]\((https?://[^)]+)\)", RegexOptions.Compiled);
        static readonly Regex Bold = new Regex(@"(\*\*|__)(.*?)(\1)", RegexOptions.Compiled);
        static readonly Regex Italic = new Regex(@"(?<![\w*])(\*|_)([^*\n]+?)\1(?![\w*])", RegexOptions.Compiled);
        static readonly Regex Actions = new Regex(@"(?is)(?:^|\s)ACTIONS:\s*\[.*?\]\s*", RegexOptions.Compiled);

        public static string Strip(string? text)
        {
            var s = text ?? "";
            s = Actions.Replace(s, " ");
            s = Fence.Replace(s, " ");
            s = Regex.Replace(s, "`([^`]+)`", "$1");
            s = Link.Replace(s, "$1");
            s = Bold.Replace(s, "$2");
            s = Italic.Replace(s, "$2");
            s = s.Replace("*", "");
            s = Regex.Replace(s, @"[#>`]+", " ");
            s = Regex.Replace(s, @"(?m)^\s*[-•]+\s+", "");
            s = Regex.Replace(s, @"\s+", " ").Trim();
            return s;
        }
    }
}
