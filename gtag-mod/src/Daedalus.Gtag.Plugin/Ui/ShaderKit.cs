using System;
using UnityEngine;

namespace Daedalus.Gtag.Ui
{
    internal static class ShaderKit
    {
        static readonly string[] SolidNames =
        {
            "Universal Render Pipeline/Unlit",
            "Universal Render Pipeline/Lit",
            "GorillaTag/UberShader",
            "Unlit/Color",
            "UI/Default",
            "Sprites/Default",
            "Hidden/Internal-Colored",
            "Standard"
        };

        static readonly string[] TexNames =
        {
            "Sprites/Default",
            "UI/Default",
            "Universal Render Pipeline/Unlit",
            "Unlit/Texture",
            "Unlit/Transparent",
            "Particles/Standard Unlit"
        };

        static Shader? _shader;
        static Shader? _texShader;
        static Material? _template;
        static bool _logged;

        public static Material? Make(Color color, Texture? tex = null)
        {
            var mat = tex != null ? MakeTextured() : MakeBlank();
            if (mat == null) return null;
            Tint(mat, color);
            if (tex != null)
            {
                mat.mainTexture = tex;
                SetTex(mat, "_BaseMap", tex);
                SetTex(mat, "_MainTex", tex);
                try { mat.renderQueue = 3000; } catch { }
            }
            return mat;
        }

        public static Material? MakeTextured()
        {
            ResolveTex();
            if (_texShader != null)
            {
                try { return new Material(_texShader); }
                catch (Exception e) { Safe.Warn("tex material", e); }
            }
            return MakeBlank();
        }

        public static Material? MakeBlank()
        {
            Resolve();
            if (_template != null)
            {
                try { return new Material(_template); }
                catch (Exception e) { Safe.Warn("material clone", e); }
            }
            if (_shader != null)
            {
                try { return new Material(_shader); }
                catch (Exception e) { Safe.Warn("material ctor", e); }
            }
            return null;
        }

        public static void Tint(Material mat, Color color)
        {
            if (mat == null) return;
            try { mat.color = color; } catch { }
            SetColor(mat, "_Color", color);
            SetColor(mat, "_BaseColor", color);
            SetColor(mat, "_EmissionColor", color);
        }

        public static void Apply(Renderer rend, Color color, Texture? tex = null)
        {
            if (rend == null) return;
            Remember(rend.sharedMaterial);
            var mat = Make(color, tex);
            if (mat == null)
            {
                try
                {
                    if (rend.material != null) Tint(rend.material, color);
                }
                catch { }
                return;
            }
            rend.material = mat;
        }

        public static void Resolve()
        {
            if (_shader != null || _template != null) return;
            foreach (var name in SolidNames)
            {
                try
                {
                    var sh = Shader.Find(name);
                    if (sh == null) continue;
                    _shader = sh;
                    LogOnce(name);
                    return;
                }
                catch { }
            }
            try
            {
                foreach (var rend in UnityEngine.Object.FindObjectsOfType<Renderer>())
                {
                    if (rend == null) continue;
                    var src = rend.sharedMaterial ?? rend.material;
                    if (src == null || src.shader == null) continue;
                    _template = src;
                    _shader = src.shader;
                    LogOnce(src.shader.name + " (borrowed)");
                    return;
                }
            }
            catch (Exception e) { Safe.Warn("borrow shader", e); }
            LogOnce("(none; skip paint)");
        }

        static void ResolveTex()
        {
            if (_texShader != null) return;
            foreach (var name in TexNames)
            {
                try
                {
                    var sh = Shader.Find(name);
                    if (sh == null) continue;
                    _texShader = sh;
                    return;
                }
                catch { }
            }
            Resolve();
            _texShader = _shader;
        }

        public static void Remember(Material? src)
        {
            if (_shader != null || _template != null || src == null || src.shader == null) return;
            _template = src;
            _shader = src.shader;
            LogOnce(src.shader.name + " (primitive)");
        }

        static void SetColor(Material mat, string prop, Color color)
        {
            try
            {
                if (mat.HasProperty(prop)) mat.SetColor(prop, color);
            }
            catch { }
        }

        static void SetTex(Material mat, string prop, Texture tex)
        {
            try
            {
                if (mat.HasProperty(prop)) mat.SetTexture(prop, tex);
            }
            catch { }
        }

        static void LogOnce(string name)
        {
            if (_logged) return;
            _logged = true;
            Safe.Info("shader " + name);
        }
    }
}
