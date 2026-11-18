using System;
using UnityEngine;

namespace Daedalus.Gtag.Game
{
    /// <summary>Desktop keys via Unity Input System (Gorilla Tag disables legacy Input).</summary>
    internal static class Keys
    {
        static Type? _keyboardType;
        static bool _looked;

        public static bool Down(KeyCode code)
        {
            try { return Read(code, "wasPressedThisFrame"); }
            catch { return false; }
        }

        public static bool Held(KeyCode code)
        {
            try { return Read(code, "isPressed"); }
            catch { return false; }
        }

        public static bool Up(KeyCode code)
        {
            try { return Read(code, "wasReleasedThisFrame"); }
            catch { return false; }
        }

        static bool Read(KeyCode code, string prop)
        {
            var kb = Current();
            if (kb == null) return false;
            var name = KeyName(code);
            if (name == null) return false;
            var key = kb.GetType().GetProperty(name)?.GetValue(kb);
            if (key == null) return false;
            var v = key.GetType().GetProperty(prop)?.GetValue(key);
            return v is bool b && b;
        }

        static object? Current()
        {
            if (!_looked)
            {
                _looked = true;
                _keyboardType = Type.GetType("UnityEngine.InputSystem.Keyboard, Unity.InputSystem")
                                ?? Type.GetType("UnityEngine.InputSystem.Keyboard, UnityEngine.InputModule");
            }
            return _keyboardType?.GetProperty("current")?.GetValue(null);
        }

        static string? KeyName(KeyCode code) => code switch
        {
            KeyCode.F1 => "f1Key",
            KeyCode.Tab => "tabKey",
            KeyCode.LeftControl => "leftCtrlKey",
            KeyCode.RightControl => "rightCtrlKey",
            KeyCode.LeftShift => "leftShiftKey",
            KeyCode.V => "vKey",
            _ => null
        };
    }
}
