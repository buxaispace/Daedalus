namespace BepInEx.Unity.IL2CPP
{
    public abstract class BasePlugin
    {
        public ManualLogSource Log { get; } = new ManualLogSource();
        public Configuration.ConfigFile Config { get; } = new Configuration.ConfigFile();
        public abstract void Load();
        public T AddComponent<T>() where T : UnityEngine.MonoBehaviour, new() => new T();
    }
}
