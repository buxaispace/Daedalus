using System;
using System.Collections.Generic;
using Daedalus.Gtag;
using UnityEngine.XR;

namespace Daedalus.Gtag.Game
{
    /// <summary>Left-controller Y: ControllerInputPoller, then XR secondaryButton.</summary>
    internal static class GameInput
    {
        static bool _held;
        static readonly List<InputDevice> Devices = new List<InputDevice>();

        public static bool YPressedThisFrame()
        {
            var now = false;
            try { now = ReadY(); }
            catch (Exception e) { Safe.Warn("Y button", e); }
            var down = now && !_held;
            _held = now;
            return down;
        }

        static bool ReadY()
        {
            var poll = Reflect.GetStatic(Reflect.Find("ControllerInputPoller"), "instance")
                       ?? Reflect.GetStatic(Reflect.Find("ControllerInputPoller"), "Instance");
            var v = Reflect.Get(poll, "leftControllerSecondaryButton");
            if (v is bool b) return b;
            Devices.Clear();
            InputDevices.GetDevicesWithCharacteristics(
                InputDeviceCharacteristics.Left | InputDeviceCharacteristics.Controller, Devices);
            if (Devices.Count == 0)
                InputDevices.GetDevicesWithCharacteristics(InputDeviceCharacteristics.Controller, Devices);
            foreach (var d in Devices)
            {
                if (d.TryGetFeatureValue(CommonUsages.secondaryButton, out var y) && y) return true;
            }
            return false;
        }
    }
}
