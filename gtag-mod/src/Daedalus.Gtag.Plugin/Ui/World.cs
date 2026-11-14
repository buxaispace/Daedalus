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

        public static GameObject? Logo(string name, Transform parent, Vector3 localPos, float height)
        {
            Theme.Ensure();
            if (!Assets.LogoReady) return null;
            var tex = Assets.Logo();
            if (tex == null || tex.width < 8) return null;
            var aspect = tex.height > 0 ? (float)tex.width / tex.height : 1f;
            var w = height * aspect;
            GameObject go;
            try { go = GameObject.CreatePrimitive(PrimitiveType.Quad); }
            catch { return null; }
            go.name = name;
            try
            {
                var col = go.GetComponent<Collider>();
                if (col != null) UnityEngine.Object.Destroy(col);
            }
            catch { }
            Attach(go.transform, parent, localPos, Quaternion.Euler(0f, 180f, 0f), new Vector3(w, height, 1f));
            var rend = go.GetComponent<Renderer>() ?? go.AddComponent<MeshRenderer>();
            ShaderKit.ApplyTransparent(rend, Color.white, tex);
            return go;
        }

        public static void Attach(Transform t, Transform parent, Vector3 localPos, Quaternion? localRot = null, Vector3? localScale = null)
        {
            t.SetParent(parent, false);
            t.localPosition = localPos;
            t.localRotation = localRot ?? Quaternion.identity;
            t.localScale = localScale ?? Vector3.one;
            var pin = t.GetComponent<UiPin>() ?? t.gameObject.AddComponent<UiPin>();
            pin.Anchor = parent;
            pin.Local = localPos;
            pin.LocalRot = localRot ?? Quaternion.identity;
            pin.LocalScale = localScale ?? Vector3.one;
        }

        public static void BindWorldFont(TextMesh tm)
        {
            if (tm == null) return;
            var rend = tm.GetComponent<MeshRenderer>() ?? tm.gameObject.AddComponent<MeshRenderer>();
            var font = tm.font;
            Texture? tex = null;
            Material? fontMat = null;
            try
            {
                fontMat = font != null ? font.material : null;
                if (fontMat != null) tex = fontMat.mainTexture;
            }
            catch { }
            try
            {
                if (font != null)
                    font.RequestCharactersInTexture(string.IsNullOrEmpty(tm.text) ? "Daedalus" : tm.text, tm.fontSize, tm.fontStyle);
            }
            catch { }
            var sn = fontMat != null && fontMat.shader != null ? fontMat.shader.name : "";
            var urpOk = sn.Length > 0
                        && sn.IndexOf("GUI", StringComparison.OrdinalIgnoreCase) < 0
                        && sn.IndexOf("Text Shader", StringComparison.OrdinalIgnoreCase) < 0;
            if (urpOk && fontMat != null)
            {
                var copy = new Material(fontMat);
                ShaderKit.MakeAlpha(copy);
                if (tex != null)
                {
                    copy.mainTexture = tex;
                    try { if (copy.HasProperty("_BaseMap")) copy.SetTexture("_BaseMap", tex); } catch { }
                }
                rend.sharedMaterial = copy;
            }
            else
                ShaderKit.ApplyTransparent(rend, tm.color, tex);
            try
            {
                rend.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
                rend.receiveShadows = false;
            }
            catch { }
        }

        static readonly Quaternion FaceViewer = Quaternion.Euler(0f, 180f, 0f);

        public static WorldLabel Label(string name, Transform parent, Vector3 localPos, Vector2 rect, bool title, TextAnchor anchor = TextAnchor.MiddleLeft)
        {
            var go = new GameObject(name);
            Attach(go.transform, parent, localPos, FaceViewer);
            if (TmpBorrow.Ready)
            {
                var tmp = TmpBorrow.Add(go, rect, title, anchor);
                if (tmp != null)
                {
                    TmpBorrow.LogOnce(true);
                    return new WorldLabel(go, tmp, null);
                }
            }
            var tm = go.AddComponent<TextMesh>();
            tm.characterSize = title ? TitleChar : BodyChar;
            tm.fontSize = title ? TitlePx : BodyPx;
            tm.anchor = anchor;
            tm.alignment = anchor == TextAnchor.MiddleCenter ? TextAlignment.Center : TextAlignment.Left;
            tm.color = Color.white;
            tm.richText = false;
            tm.offsetZ = 0f;
            tm.lineSpacing = 1.05f;
            var font = Assets.Font(title);
            if (font != null) tm.font = font;
            BindWorldFont(tm);
            TmpBorrow.LogOnce(false);
            return new WorldLabel(go, null, tm);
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
            Attach(root.transform, parent, localPos);
            var face = Box(name + "_f", root.transform, Vector3.zero, size, Theme.Gray);
            var front = new Vector3(0f, 0f, -Mathf.Abs(size.z) * 0.5f - 0.002f);
            var label = Label(name + "_t", root.transform, front, new Vector2(size.x * 0.92f, size.y * 0.78f), false, TextAnchor.MiddleCenter);
            label.Set(text);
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

    /// <summary>Keeps a UI piece parented to its panel in local space. Never leave it on the camera.</summary>
    internal sealed class UiPin : MonoBehaviour
    {
        public Transform? Anchor;
        public Vector3 Local;
        public Quaternion LocalRot = Quaternion.identity;
        public Vector3 LocalScale = Vector3.one;
        Material? _worldMat;

        public void Snap()
        {
            var parent = Anchor;
            if (parent == null) return;
            if (transform.parent != parent)
                transform.SetParent(parent, false);
            transform.localPosition = Local;
            transform.localRotation = LocalRot;
            transform.localScale = LocalScale;
        }

        void OnWillRenderObject() => LateUpdate();

        void LateUpdate()
        {
            Snap();
            var tm = GetComponent<TextMesh>();
            if (tm == null) return;
            var rend = GetComponent<MeshRenderer>();
            var sh = rend != null && rend.sharedMaterial != null ? rend.sharedMaterial.shader : null;
            var sn = sh != null ? sh.name : "";
            if (_worldMat == null || sn.IndexOf("GUI", StringComparison.OrdinalIgnoreCase) >= 0
                || sn.IndexOf("Text Shader", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                World.BindWorldFont(tm);
                if (rend != null) _worldMat = rend.sharedMaterial;
            }
        }
    }

    /// <summary>If any child sits inside the headset, put it back on the panel.</summary>
    internal sealed class UiCameraGuard : MonoBehaviour
    {
        public Transform? Panel;
        public float PlaceDist = 0.45f;
        const float TooClose = 0.15f;
        const float MinPanel = 0.40f;

        void LateUpdate()
        {
            var head = GameBridge.Head();
            var panel = Panel != null ? Panel : transform;
            if (head == null || panel == null) return;
            var toPanel = panel.position - head.position;
            if (toPanel.sqrMagnitude < MinPanel * MinPanel)
            {
                var dir = toPanel.sqrMagnitude < 1e-8f ? head.forward : toPanel.normalized;
                panel.position = head.position + dir * PlaceDist;
                panel.rotation = Quaternion.LookRotation(dir, head.up);
                Safe.Warn("ui at camera", new Exception(panel.name + " was within 0.4m of the headset"));
            }
            Transform[] kids;
            try { kids = panel.GetComponentsInChildren<Transform>(true); }
            catch { return; }
            for (var i = 0; i < kids.Length; i++)
            {
                var t = kids[i];
                if (t == null || t == panel) continue;
                if ((t.position - head.position).sqrMagnitude >= TooClose * TooClose) continue;
                var pin = t.GetComponent<UiPin>();
                if (pin != null)
                {
                    if (pin.Anchor == null) pin.Anchor = panel;
                    pin.Snap();
                }
                else if (!Under(t, panel))
                {
                    t.SetParent(panel, false);
                    t.localPosition = new Vector3(0f, 0f, World.FaceZ);
                    t.localRotation = Quaternion.identity;
                    t.localScale = Vector3.one;
                }
                if ((t.position - head.position).sqrMagnitude < TooClose * TooClose)
                {
                    t.SetParent(panel, false);
                    t.localPosition = pin != null ? pin.Local : new Vector3(0f, 0f, World.FaceZ);
                }
                Safe.Warn("ui at camera", new Exception(t.name + " was within 0.15m of the headset"));
            }
        }

        static bool Under(Transform t, Transform panel)
        {
            var p = t.parent;
            while (p != null)
            {
                if (p == panel) return true;
                p = p.parent;
            }
            return false;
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
        public WorldLabel? Caption;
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
