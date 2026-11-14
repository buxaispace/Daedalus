namespace UnityEngine
{
    public class GUIStyleState
    {
        public Texture2D background;
        public Color textColor = Color.white;
    }

    public class GUIStyle
    {
        public GUIStyle() { }
        public GUIStyle(GUIStyle other) { }
        public string name;
        public Font font;
        public int fontSize = 14;
        public FontStyle fontStyle;
        public TextAnchor alignment;
        public RectOffset padding = new RectOffset(8, 8, 8, 8);
        public RectOffset margin = new RectOffset(0, 0, 0, 0);
        public GUIStyleState normal = new GUIStyleState();
        public GUIStyleState hover = new GUIStyleState();
        public GUIStyleState active = new GUIStyleState();
        public bool wordWrap = true;
        public bool richText;
        public Vector2 CalcSize(GUIContent content) => new Vector2(120, 24);
        public float CalcHeight(GUIContent content, float width) => 24;
    }

    public class GUIContent
    {
        public string text;
        public Texture image;
        public GUIContent() { }
        public GUIContent(string text) { this.text = text; }
        public static GUIContent none => new GUIContent();
    }

    public enum FontStyle { Normal, Bold, Italic, BoldAndItalic }
    public enum TextAnchor { UpperLeft, UpperCenter, UpperRight, MiddleLeft, MiddleCenter, MiddleRight, LowerLeft, LowerCenter, LowerRight }
    public enum ScaleMode { StretchToFill, ScaleAndCrop, ScaleToFit }

    public class GUISkin : Object
    {
        public GUIStyle label = new GUIStyle();
        public GUIStyle button = new GUIStyle();
        public GUIStyle box = new GUIStyle();
        public Font font;
    }

    public static class GUI
    {
        public static Color color = Color.white;
        public static Matrix4x4 matrix;
        public static GUISkin skin = new GUISkin();
        public static void DrawTexture(Rect position, Texture image) { }
        public static void DrawTexture(Rect position, Texture image, ScaleMode scaleMode) { }
        public static void Label(Rect position, string text) { }
        public static void Label(Rect position, string text, GUIStyle style) { }
        public static void Label(Rect position, GUIContent content, GUIStyle style) { }
        public static bool Button(Rect position, string text) => false;
        public static bool Button(Rect position, string text, GUIStyle style) => false;
        public static bool Button(Rect position, GUIContent content, GUIStyle style) => false;
        public static void Box(Rect position, string text) { }
        public static void Box(Rect position, string text, GUIStyle style) { }
        public static void BeginGroup(Rect position) { }
        public static void EndGroup() { }
        public static float HorizontalSlider(Rect position, float value, float leftValue, float rightValue) => value;
    }

    public static class GUILayout
    {
        public static void Label(string text, params GUILayoutOption[] options) { }
        public static void Label(string text, GUIStyle style, params GUILayoutOption[] options) { }
        public static bool Button(string text, params GUILayoutOption[] options) => false;
        public static void BeginArea(Rect screenRect) { }
        public static void EndArea() { }
        public static void Space(float pixels) { }
        public static GUILayoutOption Width(float w) => new GUILayoutOption();
        public static GUILayoutOption Height(float h) => new GUILayoutOption();
    }

    public class GUILayoutOption { }

    public struct Matrix4x4
    {
        public static Matrix4x4 identity => new Matrix4x4();
        public static Matrix4x4 TRS(Vector3 pos, Quaternion q, Vector3 s) => new Matrix4x4();
        public static Matrix4x4 operator *(Matrix4x4 a, Matrix4x4 b) => a;
    }

    public struct Quaternion
    {
        public static Quaternion identity => new Quaternion();
        public static Quaternion Euler(float x, float y, float z) => new Quaternion();
    }

    public class Event
    {
        public EventType type;
        public KeyCode keyCode;
        public static Event current { get; set; } = new Event();
        public bool alt, shift, control;
        public Vector2 mousePosition;
    }

    public enum EventType { MouseDown = 0, MouseUp = 1, KeyDown = 4, KeyUp = 5, Repaint = 7 }
}
