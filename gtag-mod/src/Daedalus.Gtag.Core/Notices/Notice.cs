using System;

namespace Daedalus.Gtag.Notices
{
    public enum NoticeKind
    {
        Info,
        Listen,
        Think,
        Warn
    }

    public sealed class Notice
    {
        public string Title { get; set; } = "Daedalus";
        public string Body { get; set; } = "";
        public NoticeKind Kind { get; set; } = NoticeKind.Info;
        public DateTime CreatedUtc { get; set; } = DateTime.UtcNow;
        public float Life { get; set; } = 4.5f;
    }
}
