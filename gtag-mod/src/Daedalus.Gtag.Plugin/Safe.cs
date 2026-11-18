using System;
using System.Collections.Generic;
using UnityEngine;

namespace Daedalus.Gtag
{
    internal static class Safe
    {
        static readonly HashSet<string> Seen = new HashSet<string>(StringComparer.Ordinal);

        public static void Run(string what, Action act)
        {
            try { act(); }
            catch (Exception e) { Warn(what, e); }
        }

        public static T? Get<T>(string what, Func<T> act)
        {
            try { return act(); }
            catch (Exception e) { Warn(what, e); return default; }
        }

        public static void Warn(string what, Exception? e = null)
        {
            var key = what ?? "";
            var msg = e == null ? what : what + ": " + e.GetType().Name + " " + e.Message;
            lock (Seen)
            {
                if (!Seen.Add(key)) return;
            }
            try { Plugin.LogWarn(msg); }
            catch { Debug.LogWarning("[Daedalus] " + msg); }
        }

        public static void Info(string what)
        {
            try { Plugin.LogInfo(what); }
            catch { Debug.Log("[Daedalus] " + what); }
        }
    }
}
