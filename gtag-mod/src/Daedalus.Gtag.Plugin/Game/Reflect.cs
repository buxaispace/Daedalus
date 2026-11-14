using System;
using System.Collections.Generic;
using System.Reflection;

namespace Daedalus.Gtag.Game
{
    internal static class Reflect
    {
        static readonly Dictionary<string, Type> Cache = new Dictionary<string, Type>(StringComparer.Ordinal);

        public static Type? Find(string typeName)
        {
            if (Cache.TryGetValue(typeName, out var hit)) return hit;
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                Type? t = null;
                try { t = asm.GetType(typeName, false, false); }
                catch { }
                if (t == null)
                {
                    try
                    {
                        foreach (var candidate in asm.GetTypes())
                        {
                            if (candidate.Name == typeName || candidate.FullName == typeName)
                            {
                                t = candidate;
                                break;
                            }
                        }
                    }
                    catch { }
                }
                if (t != null)
                {
                    Cache[typeName] = t;
                    return t;
                }
            }
            return null;
        }

        public static object? Get(object? obj, string name)
        {
            if (obj == null) return null;
            var t = obj.GetType();
            var flags = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.IgnoreCase;
            var p = t.GetProperty(name, flags);
            if (p != null) return p.GetValue(obj, null);
            var f = t.GetField(name, flags);
            return f?.GetValue(obj);
        }

        public static object? GetStatic(Type? t, string name)
        {
            if (t == null) return null;
            var flags = BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.IgnoreCase;
            var p = t.GetProperty(name, flags);
            if (p != null) return p.GetValue(null, null);
            var f = t.GetField(name, flags);
            return f?.GetValue(null);
        }

        public static void Set(object? obj, string name, object? value)
        {
            if (obj == null) return;
            var t = obj.GetType();
            var flags = BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.IgnoreCase;
            var p = t.GetProperty(name, flags);
            if (p != null && p.CanWrite) { p.SetValue(obj, value, null); return; }
            var f = t.GetField(name, flags);
            f?.SetValue(obj, value);
        }

        public static object? Call(object? obj, string name, params object?[] args)
        {
            if (obj == null) return null;
            return Invoke(obj.GetType(), obj, name, args);
        }

        public static object? CallStatic(Type? t, string name, params object?[] args)
        {
            if (t == null) return null;
            return Invoke(t, null, name, args);
        }

        static object? Invoke(Type t, object? obj, string name, object?[] args)
        {
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.Static | BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.IgnoreCase;
            MethodInfo? match = null;
            foreach (var m in t.GetMethods(flags))
            {
                if (!string.Equals(m.Name, name, StringComparison.OrdinalIgnoreCase)) continue;
                var ps = m.GetParameters();
                if (ps.Length != args.Length) continue;
                match = m;
                break;
            }
            try { return match?.Invoke(obj, args); }
            catch { return null; }
        }

        public static IEnumerable<object> Enumerate(object? list)
        {
            if (list is System.Collections.IEnumerable e)
            {
                foreach (var item in e)
                    if (item != null) yield return item;
            }
        }

        public static string Str(object? v) => v?.ToString() ?? "";
    }
}
