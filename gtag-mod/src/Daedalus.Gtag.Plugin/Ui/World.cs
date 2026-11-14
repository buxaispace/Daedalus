using System;
using Daedalus.Gtag.Game;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    internal static class World
    {
        public const float FaceZ = -0.006f;
        public const float TitleChar = 0.0032f;
        public const float BodyChar = 0.0024f;
        public const int TitlePx = 56;
        public const int BodyPx = 48;

        public static GameObject Box(string name, Transform parent, Vector3 localPos, Vector3 scale, Color color)
        {
            var go = GameObject.CreatePrimitive(PrimitiveType.Cube);
            go.name = name;
            go.transform.SetParent(parent, false);
            go.transform.localPosition = localPos;
            go.transform.localRotation = Quaternion.identity;
            go.transform.localScale = scale;
            Paint(go, color);
            try
            {
                var col = go.GetComponent<BoxCollider>() ?? go.AddComponent<BoxCollider>();
                col.isTrigger = true;
                col.size = Vector3.one;
                var rb = go.GetComponent<Rigidbody>() ?? go.AddComponent<Rigidbody>();
                rb.isKinematic = true;
                rb.useGravity = false;
            }
            catch (Exception e) { Safe.Warn("box collider", e); }
            return go;
        }

        public static GameObject? Logo(string name, Transform parent, Vector3 localPos, float size)
        {
            Theme.Ensure();
            if (!Assets.LogoReady) return null;
            var go = Box(name, parent, localPos, new Vector3(size, size, 0.002f), Color.white);
            var rend = go.GetComponent<Renderer>() ?? go.AddComponent<MeshRenderer>();
            ShaderKit.Apply(rend, Color.white, Assets.Logo());
            return go;
        }

        public static TextMesh Label(string name, Transform parent, Vector3 localPos, bool title, TextAnchor anchor = TextAnchor.MiddleLeft)
        {
            var go = new GameObject(name);
            go.transform.SetParent(parent, false);
            go.transform.localPosition = localPos;
            go.transform.localRotation = Quaternion.identity;
            go.transform.localScale = Vector3.one;
            var tm = go.AddComponent<TextMesh>();
            tm.characterSize = title ? TitleChar : BodyChar;
            tm.fontSize = title ? TitlePx : BodyPx;
            tm.anchor = anchor;
            tm.alignment = TextAlignment.Left;
            tm.color = Color.white;
            tm.richText = false;
            tm.lineSpacing = 1.05f;
            var font = Assets.Font(title);
            if (font != null)
            {
                tm.font = font;
                try
                {
                    var rend = go.GetComponent<MeshRenderer>() ?? go.AddComponent<MeshRenderer>();
                    if (font.material != null) rend.sharedMaterial = font.material;
                }
                catch { }
            }
            return tm;
        }

        public static void Paint(GameObject go, Color color)
        {
            var rend = go.GetComponent<Renderer>() ?? go.AddComponent<MeshRenderer>();
            ShaderKit.Remember(rend.sharedMaterial);
            ShaderKit.Apply(rend, color);
        }

        public static VrButton Button(string name, Transform parent, Vector3 localPos, Vector3 size, string text, Action click)
        {
            var root = new GameObject(name);
            root.transform.SetParent(parent, false);
            root.transform.localPosition = localPos;
            root.transform.localRotation = Quaternion.identity;
            root.transform.localScale = Vector3.one;
            var face = Box(name + "_f", root.transform, new Vector3(0, 0, 0), size, Theme.Gray);
            var label = Label(name + "_t", root.transform, new Vector3(0, 0, FaceZ), false, TextAnchor.MiddleCenter);
            label.text = text;
            var col = root.AddComponent<BoxCollider>();
            col.isTrigger = true;
            col.size = size;
            var rb = root.AddComponent<Rigidbody>();
            rb.isKinematic = true;
            rb.useGravity = false;
            var btn = root.AddComponent<VrButton>();
            btn.OnPress = click;
            btn.Face = face;
            btn.Caption = label;
            return btn;
        }
    }

    internal static class Hand
    {
        public static bool Is(Collider other)
        {
            if (other == null) return false;
            try
            {
                var t = Reflect.Find("GorillaTriggerColliderHandIndicator");
                if (t != null)
                {
                    var go = other.gameObject;
                    var m = go.GetType().GetMethod("GetComponent", new[] { typeof(Type) });
                    if (m?.Invoke(go, new object[] { t }) != null) return true;
                }
            }
            catch { }
            var n = (other.name ?? "") + " " + (other.gameObject != null ? other.gameObject.name : "");
            return n.IndexOf("Hand", StringComparison.OrdinalIgnoreCase) >= 0
                   || n.IndexOf("finger", StringComparison.OrdinalIgnoreCase) >= 0
                   || n.IndexOf("index", StringComparison.OrdinalIgnoreCase) >= 0;
        }
    }

    internal sealed class VrButton : MonoBehaviour
    {
        public Action? OnPress;
        public GameObject? Face;
        public TextMesh? Caption;
        float _cool;

        void Update()
        {
            if (_cool > 0) _cool -= Time.unscaledDeltaTime;
        }

        void OnTriggerEnter(Collider other)
        {
            if (_cool > 0 || OnPress == null) return;
            if (!Hand.Is(other)) return;
            _cool = 0.35f;
            try { OnPress(); }
            catch (Exception e) { Safe.Warn("button", e); }
        }
    }
}
