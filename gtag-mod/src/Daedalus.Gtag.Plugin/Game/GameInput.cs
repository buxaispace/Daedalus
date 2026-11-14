using Daedalus.Gtag.Game;

namespace Daedalus.Gtag.Game
{
    /// <summary>Left-controller Y (Quest secondary) via Gorilla Tag's ControllerInputPoller.</summary>
    internal static class GameInput
    {
        static bool _held;

        public static bool YPressedThisFrame()
        {
            var now = ReadY();
            var down = now && !_held;
            _held = now;
            return down;
        }

        static bool ReadY()
        {
            var poll = Reflect.GetStatic(Reflect.Find("ControllerInputPoller"), "instance")
                       ?? Reflect.GetStatic(Reflect.Find("ControllerInputPoller"), "Instance");
            var v = Reflect.Get(poll, "leftControllerSecondaryButton");
            return v is bool b && b;
        }
    }
}
