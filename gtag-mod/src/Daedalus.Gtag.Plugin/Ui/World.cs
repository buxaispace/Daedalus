using System;
using Daedalus.Gtag.Game;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    internal static class World
    {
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

        public static GameObject Quad(string name, Transform parent, Vector3 localPos, Vector3 scale, Texture tex)
        {
            var go = Box(name, parent, localPos, scale, Color.white);
            var rend = go.GetComponent<Renderer>() ?? go.AddComponent<MeshRenderer>();
            ShaderKit.Apply(rend, Color.white, tex);
            return go;
        }

        public static TextMesh Label(string name, Transform parent, Vector3 localPos, float charSize, int fontSize, TextAnchor anchor, bool title)
        {
            var go = new GameObject(name);
            go.transform.SetParent(parent, false);
            go.transform.localPosition = localPos;
            go.transform.localRotation = Quaternion.identity;
            go.transform.localScale = Vector3.one;
            var tm = go.AddComponent<TextMesh>();
            tm.characterSize = charSize;
            tm.fontSize = fontSize;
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
                catch (Exception e) { Safe.Warn("text material", e); }
            }
            else if (go.GetComponent<MeshRenderer>() == null) go.AddComponent<MeshRenderer>();
            return tm;
        }

        public static void Paint(GameObject go, Color color)
        {
            var rend = go.GetComponent<Renderer>() ?? go.AddComponent<MeshRenderer>();
            ShaderKit.Remember(rend.sharedMaterial);
            ShaderKit.Apply(rend, color);
        }

        public static VrButton Button(string name, Transform parent, Vector3 localPos, Vector3 scale, string text, Action click)
        {
            var go = Box(name, parent, localPos, scale, Theme.Gray);
            var label = Label(name + "_t", go.transform, new Vector3(0, 0, -0.52f), 0.035f, 48, TextAnchor.MiddleCenter, false);
            label.text = text;
            var btn = go.AddComponent<VrButton>();
            btn.OnPress = click;
            btn.Face = go;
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
