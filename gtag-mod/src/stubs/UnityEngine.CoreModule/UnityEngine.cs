using System;
using System.Collections;

namespace UnityEngine
{
    public class Object
    {
        public string name;
        public HideFlags hideFlags;
        public static void DontDestroyOnLoad(Object target) { }
        public static void Destroy(Object obj) { }
        public static Object[] FindObjectsOfType(Type type) => Array.Empty<Object>();
        public static Object[] FindObjectsOfType(Type type, bool includeInactive) => Array.Empty<Object>();
    }

    public enum HideFlags { None = 0, HideAndDontSave = 61 }

    public class Component : Object
    {
        public GameObject gameObject { get; set; } = new GameObject();
        public Transform transform { get; set; } = new Transform();
        public T GetComponent<T>() where T : class => default;
        public Component GetComponent(Type type) => null;
        public T AddComponent<T>() where T : Component, new() => new T();
    }

    public class Behaviour : Component
    {
        public bool enabled = true;
    }

    public class MonoBehaviour : Behaviour
    {
        public Coroutine StartCoroutine(IEnumerator routine) => new Coroutine();
        public void StopCoroutine(Coroutine routine) { }
        public static void print(object message) { }
    }

    public class GameObject : Object
    {
        public bool activeInHierarchy = true;
        public int layer;
        public Transform transform { get; set; } = new Transform();
        public GameObject() { }
        public GameObject(string name) { this.name = name; }
        public T AddComponent<T>() where T : Component, new() => new T();
        public T GetComponent<T>() where T : class => default;
        public Component GetComponent(Type type) => null;
        public static GameObject Find(string name) => null;
        public void SetActive(bool value) { activeInHierarchy = value; }
        public static GameObject CreatePrimitive(PrimitiveType type) => new GameObject(type.ToString());
    }

    public enum PrimitiveType { Sphere = 0, Capsule = 1, Cylinder = 2, Cube = 3, Plane = 4, Quad = 5 }

    public class Transform : Component
    {
        public Vector3 position;
        public Vector3 localPosition;
        public Vector3 localScale = Vector3.one;
        public Quaternion rotation = Quaternion.identity;
        public Quaternion localRotation = Quaternion.identity;
        public Transform parent;
        public Vector3 forward => rotation * Vector3.forward;
        public Vector3 right => rotation * Vector3.right;
        public Vector3 up => rotation * Vector3.up;
        public Vector3 eulerAngles;
        public int childCount => 0;
        public void SetParent(Transform p, bool worldPositionStays = true) { parent = p; }
        public void LookAt(Vector3 worldPosition) { rotation = Quaternion.LookRotation(worldPosition - position); }
        public void LookAt(Transform target)
        {
            if (target != null) LookAt(target.position);
        }
        public Transform Find(string n) => null;
        public void Rotate(float x, float y, float z) { }
    }

    public struct Vector2
    {
        public float x, y;
        public Vector2(float x, float y) { this.x = x; this.y = y; }
        public static Vector2 zero => new Vector2(0, 0);
        public static Vector2 one => new Vector2(1, 1);
        public static Vector2 operator +(Vector2 a, Vector2 b) => new Vector2(a.x + b.x, a.y + b.y);
        public static implicit operator Vector3(Vector2 v) => new Vector3(v.x, v.y, 0);
    }

    public struct Vector3
    {
        public float x, y, z;
        public Vector3(float x, float y, float z) { this.x = x; this.y = y; this.z = z; }
        public static Vector3 zero => new Vector3(0, 0, 0);
        public static Vector3 one => new Vector3(1, 1, 1);
        public static Vector3 forward => new Vector3(0, 0, 1);
        public static Vector3 back => new Vector3(0, 0, -1);
        public static Vector3 right => new Vector3(1, 0, 0);
        public static Vector3 up => new Vector3(0, 1, 0);
        public static Vector3 operator +(Vector3 a, Vector3 b) => new Vector3(a.x + b.x, a.y + b.y, a.z + b.z);
        public static Vector3 operator -(Vector3 a, Vector3 b) => new Vector3(a.x - b.x, a.y - b.y, a.z - b.z);
        public static Vector3 operator *(Vector3 a, float d) => new Vector3(a.x * d, a.y * d, a.z * d);
        public static Vector3 operator *(float d, Vector3 a) => a * d;
        public static Vector3 Lerp(Vector3 a, Vector3 b, float t) => a + (b - a) * Mathf.Clamp01(t);
        public static float Distance(Vector3 a, Vector3 b)
        {
            var d = a - b;
            return (float)Math.Sqrt(d.x * d.x + d.y * d.y + d.z * d.z);
        }
        public static Vector3 Normalize(Vector3 v)
        {
            var m = (float)Math.Sqrt(v.x * v.x + v.y * v.y + v.z * v.z);
            return m < 0.0001f ? zero : v * (1f / m);
        }
    }

    public struct Quaternion
    {
        public float x, y, z, w;
        public Vector3 eulerAngles;
        public static Quaternion identity => new Quaternion { w = 1f };
        public static Quaternion Euler(float x, float y, float z) => identity;
        public static Quaternion LookRotation(Vector3 forward) => identity;
        public static Quaternion LookRotation(Vector3 forward, Vector3 upwards) => identity;
        public static Quaternion Slerp(Quaternion a, Quaternion b, float t) => a;
        public static Quaternion operator *(Quaternion a, Quaternion b) => a;
        public static Vector3 operator *(Quaternion r, Vector3 point) => point;
    }

    public enum FontStyle { Normal, Bold, Italic, BoldAndItalic }
    public enum TextAnchor { UpperLeft, UpperCenter, UpperRight, MiddleLeft, MiddleCenter, MiddleRight, LowerLeft, LowerCenter, LowerRight }

    public struct Color
    {
        public float r, g, b, a;
        public Color(float r, float g, float b, float a = 1f) { this.r = r; this.g = g; this.b = b; this.a = a; }
        public static Color white => new Color(1, 1, 1, 1);
        public static Color black => new Color(0, 0, 0, 1);
        public static Color gray => new Color(0.35f, 0.35f, 0.35f, 1);
        public static Color clear => new Color(0, 0, 0, 0);
        public static Color operator *(Color c, float m) => new Color(c.r * m, c.g * m, c.b * m, c.a * m);
        public static Color Lerp(Color a, Color b, float t)
        {
            t = t < 0 ? 0 : t > 1 ? 1 : t;
            return new Color(a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t, a.a + (b.a - a.a) * t);
        }
    }

    public struct Rect
    {
        public float x, y, width, height;
        public Rect(float x, float y, float w, float h) { this.x = x; this.y = y; width = w; height = h; }
        public float xMax => x + width;
        public float yMax => y + height;
    }

    public class RectOffset
    {
        public int left, right, top, bottom;
        public RectOffset(int l, int r, int t, int b) { left = l; right = r; top = t; bottom = b; }
    }

    public class Texture : Object { public int width, height; }
    public class Texture2D : Texture
    {
        public Texture2D(int w, int h) { width = w; height = h; }
        public void SetPixel(int x, int y, Color color) { }
        public void Apply() { }
        public bool LoadImage(byte[] data) => data != null && data.Length > 0;
        public void SetPixels(Color[] colors) { }
        public static Texture2D whiteTexture { get; } = new Texture2D(1, 1);
    }

    public class Camera : Behaviour
    {
        public static Camera main { get; set; } = new Camera();
        public float fieldOfView = 70f;
        public int cullingMask = ~0;
    }

    public class Renderer : Component
    {
        public Material material = new Material();
        public Material sharedMaterial = new Material();
        public bool enabled = true;
    }

    public class MeshFilter : Component
    {
        public Mesh mesh = new Mesh();
        public Mesh sharedMesh = new Mesh();
    }

    public class MeshRenderer : Renderer { }

    public class Mesh : Object
    {
        public Vector3[] vertices;
        public int[] triangles;
        public Vector2[] uv;
        public void RecalculateNormals() { }
    }

    public class Material : Object
    {
        public Color color = Color.white;
        public Texture mainTexture;
        public Shader shader = new Shader();
        public Material() { }
        public Material(Shader shader) { this.shader = shader; }
        public Material(Material src) { }
        public void SetColor(string name, Color c) { color = c; }
        public void SetTexture(string name, Texture t) { mainTexture = t; }
        public void SetFloat(string name, float v) { }
        public bool SetPass(int pass) => true;
    }

    public class Shader : Object
    {
        public static Shader Find(string name) => new Shader { name = name };
    }

    public class Sprite : Object { }

    public static class Time
    {
        public static float deltaTime = 0.016f;
        public static float unscaledDeltaTime = 0.016f;
        public static float time;
        public static float unscaledTime;
    }

    public static class Screen
    {
        public static int width = 1920;
        public static int height = 1080;
    }

    public static class Application
    {
        public static string persistentDataPath = ".";
        public static string streamingAssetsPath = ".";
        public static bool isPlaying = true;
    }

    public static class Input
    {
        public static bool GetKeyDown(KeyCode key) => false;
        public static bool GetKey(KeyCode key) => false;
        public static bool GetKeyUp(KeyCode key) => false;
    }

    public enum KeyCode
    {
        None = 0, Tab = 9, F1 = 282, LeftControl = 306, RightControl = 305, LeftShift = 304, V = 118, Mouse0 = 323
    }

    public static class Mathf
    {
        public static float Clamp01(float v) => v < 0 ? 0 : v > 1 ? 1 : v;
        public static float Clamp(float v, float a, float b) => v < a ? a : v > b ? b : v;
        public static float Lerp(float a, float b, float t) => a + (b - a) * Clamp01(t);
        public static float Repeat(float t, float len) => t - (float)Math.Floor(t / len) * len;
        public static int RoundToInt(float f) => (int)Math.Round(f);
        public static float Sin(float f) => (float)Math.Sin(f);
        public static float Cos(float f) => (float)Math.Cos(f);
        public static float PI => 3.1415927f;
        public static float Abs(float f) => Math.Abs(f);
        public static float Min(float a, float b) => a < b ? a : b;
        public static float Max(float a, float b) => a > b ? a : b;
    }

    public static class Debug
    {
        public static void Log(object message) { }
        public static void LogWarning(object message) { }
        public static void LogError(object message) { }
    }

    public class Coroutine { }
    public class WaitForSeconds : IEnumerator
    {
        public WaitForSeconds(float s) { }
        public object Current => null;
        public bool MoveNext() => false;
        public void Reset() { }
    }

    public class WaitForSecondsRealtime : WaitForSeconds
    {
        public WaitForSecondsRealtime(float s) : base(s) { }
    }

    public static class Resources
    {
        public static Object Load(string path) => null;
    }
}
