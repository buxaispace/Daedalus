using System;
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
            try
            {
                Host = gameObject.AddComponent<DaedalusHost>();
                Logger.LogInfo("Daedalus headset loaded (BepInEx 5 Mono).");
            }
            catch (Exception e)
            {
                Logger.LogError("Daedalus plugin Awake: " + e.Message);
            }
        }

        public static void LogWarn(string msg)
        {
            if (Instance != null) Instance.Logger.LogWarning(msg);
            else Debug.LogWarning("[Daedalus] " + msg);
        }

        public static void LogInfo(string msg)
        {
            if (Instance != null) Instance.Logger.LogInfo(msg);
            else Debug.Log("[Daedalus] " + msg);
        }
    }

    public static class PluginInfo
    {
        public const string Guid = "online.astrovect.daedalus.gtag";
        public const string Name = "Daedalus";
        public const string Version = "1.1.0";
    }
}
