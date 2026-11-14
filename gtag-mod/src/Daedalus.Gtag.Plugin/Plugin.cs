using BepInEx;
using BepInEx.Unity.IL2CPP;

namespace Daedalus.Gtag
{
    [BepInPlugin(PluginInfo.Guid, PluginInfo.Name, PluginInfo.Version)]
    public sealed class Plugin : BasePlugin
    {
        public static Plugin Instance { get; private set; } = null!;
        public static DaedalusHost Host { get; private set; } = null!;

        public override void Load()
        {
            Instance = this;
            Host = AddComponent<DaedalusHost>();
            Log.LogInfo("Daedalus headset loaded.");
        }
    }

    public static class PluginInfo
    {
        public const string Guid = "online.astrovect.daedalus.gtag";
        public const string Name = "Daedalus";
        public const string Version = "1.0.0";
    }
}
