using System;

namespace BepInEx
{
    [AttributeUsage(AttributeTargets.Class)]
    public class BepInPlugin : Attribute
    {
        public string GUID { get; }
        public string Name { get; }
        public string Version { get; }
        public BepInPlugin(string guid, string name, string version) { GUID = guid; Name = name; Version = version; }
    }

    public class ManualLogSource
    {
        public void LogInfo(object data) { }
        public void LogWarning(object data) { }
        public void LogError(object data) { }
        public void LogDebug(object data) { }
    }

    namespace Configuration
    {
        public class ConfigFile
        {
            public ConfigEntry<T> Bind<T>(string section, string key, T defaultValue, string description) =>
                new ConfigEntry<T> { Value = defaultValue };
        }

        public class ConfigEntry<T>
        {
            public T Value { get; set; }
        }
    }

    namespace Logging
    {
        public static class Logger
        {
            public static ManualLogSource CreateLogSource(string name) => new ManualLogSource();
        }
    }

    public static class Paths
    {
        public static string ConfigPath = ".";
        public static string PluginPath = ".";
        public static string GameRootPath = ".";
        public static string BepInExRootPath = ".";
    }

    public class BaseUnityPlugin : UnityEngine.MonoBehaviour
    {
        public ManualLogSource Logger { get; } = new ManualLogSource();
        public Configuration.ConfigFile Config { get; } = new Configuration.ConfigFile();
    }
}
