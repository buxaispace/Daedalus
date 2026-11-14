using BepInEx;
using UnityEngine;

namespace Daedalus.Gtag
{
    [BepInPlugin(PluginInfo.Guid, PluginInfo.Name, PluginInfo.Version)]
    public sealed class Plugin : BaseUnityPlugin
    {
        public static Plugin Instance { get; private set; } = null!;
        public static DaedalusHost Host { get; private set; } = null!;

        void Awake()
        {
            Instance = this;
            Host = gameObject.AddComponent<DaedalusHost>();
            Logger.LogInfo("Daedalus headset loaded (BepInEx 5 Mono).");
        }
    }

    public static class PluginInfo
    {
        public const string Guid = "online.astrovect.daedalus.gtag";
        public const string Name = "Daedalus";
        public const string Version = "1.1.0";
    }
}
