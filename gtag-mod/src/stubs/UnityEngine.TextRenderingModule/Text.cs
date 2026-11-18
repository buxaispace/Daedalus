namespace UnityEngine
{
    public class Font : Object
    {
        public static Font CreateDynamicFontFromOSFont(string fontname, int size) => new Font { name = fontname };
        public static Font CreateDynamicFontFromOSFont(string[] names, int size) => new Font();
        public static string[] GetOSInstalledFontNames() => new[] { "Arial" };
    }

    public class TextMesh : Component
    {
        public string text = "";
        public Font font;
        public int fontSize = 24;
        public float characterSize = 0.1f;
        public float lineSpacing = 1f;
        public TextAnchor anchor;
        public TextAlignment alignment;
        public Color color = Color.white;
        public FontStyle fontStyle;
        public bool richText;
    }

    public enum TextAlignment { Left = 0, Center = 1, Right = 2 }
}
