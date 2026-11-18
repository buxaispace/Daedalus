using Daedalus.Gtag.Game;
using UnityEngine;

namespace Daedalus.Gtag.VoiceRuntime
{
    /// <summary>
    /// Optional lobby share: play this reply through Photon Voice as the local player's
    /// voice clip. Off by default. Never used for anything except Daedalus replies the
    /// user just triggered. If Photon Voice isn't present, callers keep local playback only.
    /// </summary>
    internal static class LobbyVoice
    {
        public static string TryShare(AudioClip clip)
        {
            try
            {
            if (clip == null) return "skipped";
            if (LocalMuted()) return "muted";
            var recType = Reflect.Find("Photon.Voice.Unity.Recorder") ?? Reflect.Find("Recorder");
            object? rec = null;
            foreach (var obj in UnityEngine.Object.FindObjectsOfType(recType ?? typeof(AudioSource)))
            {
                if (recType != null && recType.IsInstanceOfType(obj)) { rec = obj; break; }
            }
            if (rec == null) return "no-recorder";
            try
            {
                var srcType = rec.GetType().GetNestedType("InputSourceType") ?? Reflect.Find("Photon.Voice.Unity.Recorder+InputSourceType");
                object? clipEnum = null;
                if (srcType != null && srcType.IsEnum)
                {
                    foreach (var name in System.Enum.GetNames(srcType))
                        if (name.IndexOf("AudioClip", System.StringComparison.OrdinalIgnoreCase) >= 0)
                            clipEnum = System.Enum.Parse(srcType, name);
                }
                if (clipEnum != null) Reflect.Set(rec, "SourceType", clipEnum);
                Reflect.Set(rec, "AudioClip", clip);
                Reflect.Set(rec, "TransmitEnabled", true);
                Reflect.Call(rec, "RestartRecording");
                return "photon-voice";
            }
            catch
            {
                return "failed";
            }
            }
            catch (System.Exception e)
            {
                Safe.Warn("lobby voice", e);
                return "failed";
            }
        }

        static bool LocalMuted()
        {
            var tagger = Reflect.GetStatic(Reflect.Find("GorillaTagger"), "Instance");
            var rig = Reflect.Get(tagger, "offlineVRRig");
            foreach (var name in new[] { "muted", "isMuted", "voiceMuted" })
            {
                var v = Reflect.Get(rig, name) ?? Reflect.Get(tagger, name);
                if (v is bool b && b) return true;
            }
            return false;
        }
    }
}
