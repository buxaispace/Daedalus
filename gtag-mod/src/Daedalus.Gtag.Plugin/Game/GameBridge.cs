using System;
using System.Collections.Generic;
using Daedalus.Gtag;
using Daedalus.Gtag.Mods;
using Daedalus.Gtag.Net;
using Daedalus.Gtag.Outfits;

namespace Daedalus.Gtag.Game
{
    /// <summary>
    /// Local-only helpers. Lobby hop stays on the current map. Report uses the game's own scoreboard flow.
    /// Cosmetics save/wear only the local player's owned items. Time/weather are visual on this client.
    /// </summary>
    internal static class GameBridge
    {
        public static GameSnapshot Snapshot(SessionNumbers stats)
        {
            var snap = new GameSnapshot { Client = "daedalus-gtag", Stats = stats };
            try
            {
                snap.LocalName = LocalName();
                var room = CurrentRoom();
                snap.InRoom = room != null;
                snap.Map = CurrentMap();
                snap.LobbyCode = RoomCode(room);
                foreach (var player in Players())
                {
                    var name = PlayerName(player);
                    if (string.IsNullOrEmpty(name)) continue;
                    var props = PlayerProperties(player);
                    var tags = ModChecker.TagsFromProperties(props);
                    var gp = new GamePlayer { Name = name, Mods = tags, LikelyModded = tags.Count > 0 };
                    snap.Players.Add(gp);
                    if (tags.Count > 0) snap.Mods[name] = tags;
                }
                snap.PlayerCount = snap.Players.Count;
            }
            catch (Exception e) { Safe.Warn("snapshot", e); }
            return snap;
        }

        public static UnityEngine.Transform? Head()
        {
            try
            {
                var tagger = Reflect.GetStatic(Reflect.Find("GorillaTagger"), "Instance");
                if (Reflect.Get(tagger, "headCollider") is UnityEngine.Component headCol)
                    return headCol.transform;
                var rig = Reflect.Get(tagger, "offlineVRRig");
                var head = Reflect.Get(rig, "head");
                if (Reflect.Get(head, "rigTarget") is UnityEngine.Component target)
                    return target.transform;
                var cam = UnityEngine.Camera.main;
                if (cam != null) return cam.transform;
            }
            catch (Exception e) { Safe.Warn("head", e); }
            return null;
        }

        public static UnityEngine.Transform? LeftHand()
        {
            try
            {
                var tagger = Reflect.GetStatic(Reflect.Find("GorillaTagger"), "Instance");
                if (Reflect.Get(tagger, "leftHandTransform") is UnityEngine.Component left)
                    return left.transform;
                var rig = Reflect.Get(tagger, "offlineVRRig");
                var hand = Reflect.Get(rig, "leftHand");
                if (Reflect.Get(hand, "rigTarget") is UnityEngine.Component target)
                    return target.transform;
            }
            catch { }
            return null;
        }

        public static string LocalName()
        {
            var p = Reflect.GetStatic(Reflect.Find("PhotonNetwork"), "LocalPlayer")
                    ?? Reflect.GetStatic(Reflect.Find("Photon.Pun.PhotonNetwork"), "LocalPlayer");
            var nick = Reflect.Get(p, "NickName") ?? Reflect.Get(p, "nickName");
            if (nick != null) return Reflect.Str(nick);
            var tagger = Reflect.GetStatic(Reflect.Find("GorillaTagger"), "Instance");
            var rig = Reflect.Get(tagger, "offlineVRRig");
            var n = Reflect.Get(rig, "playerName") ?? Reflect.Get(rig, "playerNameVisible");
            return Reflect.Str(n);
        }

        public static string CurrentMap()
        {
            var computer = Reflect.GetStatic(Reflect.Find("GorillaComputer"), "instance")
                           ?? Reflect.GetStatic(Reflect.Find("GorillaComputer"), "Instance");
            var map = Reflect.Get(computer, "currentMap") ?? Reflect.Get(computer, "allowedMapsToJoin");
            var room = CurrentRoom();
            var props = Reflect.Get(room, "CustomProperties") ?? Reflect.Get(room, "customProperties");
            var mode = Prop(props, "gameMode") ?? Prop(props, "map");
            var text = Reflect.Str(mode);
            if (string.IsNullOrEmpty(text)) text = Reflect.Str(map);
            return text;
        }

        public static bool SetLocalTime(string value)
        {
            var mgr = Reflect.GetStatic(Reflect.Find("BetterDayNightManager"), "instance")
                      ?? Reflect.GetStatic(Reflect.Find("BetterDayNightManager"), "Instance");
            if (mgr == null) return false;
            var idx = value switch
            {
                "day" => 1,
                "evening" => 2,
                "night" => 3,
                "dawn" => 0,
                _ => -1
            };
            if (idx < 0)
            {
                Reflect.Call(mgr, "SetTimeOfDay", 1);
                return true;
            }
            if (Reflect.Call(mgr, "SetTimeOfDay", idx) == null)
                Reflect.Set(mgr, "currentTimeOfDay", value);
            return true;
        }

        public static bool SetLocalWeather(string value)
        {
            var mgr = Reflect.GetStatic(Reflect.Find("BetterDayNightManager"), "instance")
                      ?? Reflect.GetStatic(Reflect.Find("BetterDayNightManager"), "Instance");
            if (mgr == null) return false;
            var rain = value == "rain";
            if (value == "normal" || value == "clear") rain = false;
            Reflect.Set(mgr, "currentWeather", rain ? "rain" : "none");
            foreach (var obj in FindAll(Reflect.Find("Rain")))
                Reflect.Call(obj, "SetActive", rain);
            return true;
        }

        public static bool HopSameMap()
        {
            var net = Reflect.Find("PhotonNetwork") ?? Reflect.Find("Photon.Pun.PhotonNetwork");
            var room = CurrentRoom();
            if (room == null || net == null) return false;
            var props = Reflect.Get(room, "CustomProperties") ?? Reflect.Get(room, "customProperties");
            Reflect.CallStatic(net, "LeaveRoom", false);
            try
            {
                var expected = CloneProps(props);
                DropKey(expected, "roomName");
                DropKey(expected, "code");
                Reflect.CallStatic(net, "JoinRandomRoom", expected);
            }
            catch
            {
                Reflect.CallStatic(net, "JoinRandomRoom");
            }
            return true;
        }

        public static List<string> LocalCosmetics()
        {
            var list = new List<string>();
            var ctrl = CosmeticsController();
            var worn = Reflect.Get(ctrl, "currentWornSet") ?? Reflect.Get(ctrl, "currentWornCosmeticItems");
            foreach (var item in Reflect.Enumerate(worn))
            {
                var id = Reflect.Get(item, "itemName") ?? Reflect.Get(item, "displayName") ?? item;
                var s = Reflect.Str(id);
                if (!string.IsNullOrEmpty(s)) list.Add(s);
            }
            return list;
        }

        public static string LocalColor()
        {
            var tagger = Reflect.GetStatic(Reflect.Find("GorillaTagger"), "Instance");
            var rig = Reflect.Get(tagger, "offlineVRRig");
            return Reflect.Str(Reflect.Get(rig, "playerColor"));
        }

        public static bool WearOutfit(OutfitSlot slot)
        {
            if (slot == null) return false;
            var ctrl = CosmeticsController();
            if (ctrl == null) return false;
            foreach (var name in slot.Cosmetics)
            {
                if (!Owns(ctrl, name)) continue;
                if (Reflect.Call(ctrl, "ApplyCosmeticItemToSet", name) == null)
                    Reflect.Call(ctrl, "PressButton", name);
            }
            return true;
        }

        public static bool ReportOfficial(string playerName, string reason)
        {
            var lineType = Reflect.Find("GorillaPlayerScoreboardLine") ?? Reflect.Find("GorillaScoreBoard");
            foreach (var line in FindAll(lineType))
            {
                var lineName = Reflect.Str(Reflect.Get(line, "playerName") ?? Reflect.Get(line, "playerNameText") ?? Reflect.Get(Reflect.Get(line, "linePlayer"), "NickName"));
                if (!Report.ReportGuard.NamesMatch(lineName, playerName)) continue;
                if (Reflect.Call(line, "PressButton", reason) != null) return true;
                if (Reflect.Call(line, "ReportPlayer", reason) != null) return true;
                var buttons = Reflect.Get(line, "reportButtons") ?? Reflect.Get(line, "buttons");
                foreach (var btn in Reflect.Enumerate(buttons))
                {
                    var label = Reflect.Str(Reflect.Get(btn, "reason") ?? Reflect.Get(btn, "offText") ?? Reflect.Get(btn, "name"));
                    if (label.IndexOf(reason, StringComparison.OrdinalIgnoreCase) >= 0 ||
                        (reason == "cheating" && label.IndexOf("cheat", StringComparison.OrdinalIgnoreCase) >= 0))
                    {
                        Reflect.Call(btn, "PressButton");
                        Reflect.Call(btn, "OnTriggerEnter", (object?)null);
                        return true;
                    }
                }
            }
            return false;
        }

        public static IEnumerable<string> OfficialReportReasons()
        {
            var found = new List<string>();
            var lineType = Reflect.Find("GorillaPlayerLineButton");
            foreach (var btn in FindAll(lineType))
            {
                var reason = Reflect.Str(Reflect.Get(btn, "reason") ?? Reflect.Get(btn, "offText"));
                if (!string.IsNullOrEmpty(reason) && !found.Exists(x => x.Equals(reason, StringComparison.OrdinalIgnoreCase)))
                    found.Add(reason);
            }
            if (found.Count == 0)
            {
                found.Add("cheating");
                found.Add("toxicity");
                found.Add("hatespeech");
            }
            return found;
        }

        static object? CosmeticsController() =>
            Reflect.GetStatic(Reflect.Find("CosmeticsController"), "instance")
            ?? Reflect.GetStatic(Reflect.Find("CosmeticsController"), "Instance");

        static bool Owns(object ctrl, string name)
        {
            var unlocked = Reflect.Call(ctrl, "UnlockCosmetic", name) != null;
            var has = Reflect.Get(ctrl, "unlockedCosmetics");
            foreach (var item in Reflect.Enumerate(has))
            {
                if (Reflect.Str(item).IndexOf(name, StringComparison.OrdinalIgnoreCase) >= 0) return true;
            }
            return unlocked || has == null;
        }

        static object? CurrentRoom()
        {
            var net = Reflect.Find("PhotonNetwork") ?? Reflect.Find("Photon.Pun.PhotonNetwork");
            return Reflect.GetStatic(net, "CurrentRoom") ?? Reflect.GetStatic(net, "currentRoom");
        }

        static string RoomCode(object? room)
        {
            var name = Reflect.Get(room, "Name") ?? Reflect.Get(room, "name");
            return Reflect.Str(name);
        }

        static IEnumerable<object> Players()
        {
            var net = Reflect.Find("PhotonNetwork") ?? Reflect.Find("Photon.Pun.PhotonNetwork");
            var list = Reflect.GetStatic(net, "PlayerList") ?? Reflect.GetStatic(net, "playerList");
            return Reflect.Enumerate(list);
        }

        static string PlayerName(object player) =>
            Reflect.Str(Reflect.Get(player, "NickName") ?? Reflect.Get(player, "nickName") ?? Reflect.Get(player, "UserId"));

        static Dictionary<string, string> PlayerProperties(object player)
        {
            var dict = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            var props = Reflect.Get(player, "CustomProperties") ?? Reflect.Get(player, "customProperties");
            if (props is System.Collections.IDictionary map)
            {
                foreach (var key in map.Keys)
                    dict[Reflect.Str(key)] = Reflect.Str(map[key]);
            }
            return dict;
        }

        static object? Prop(object? props, string key)
        {
            if (props is System.Collections.IDictionary map)
            {
                foreach (var k in map.Keys)
                    if (string.Equals(Reflect.Str(k), key, StringComparison.OrdinalIgnoreCase))
                        return map[k];
            }
            return null;
        }

        static object? CloneProps(object? props) => props;
        static IEnumerable<object> FindAll(Type? type)
        {
            if (type == null) yield break;
            object? arr = null;
            try { arr = UnityEngine.Object.FindObjectsOfType(type); }
            catch { }
            foreach (var item in Reflect.Enumerate(arr))
                yield return item;
        }

        static void DropKey(object? props, string key)
        {
            if (props is System.Collections.IDictionary map)
            {
                object? found = null;
                foreach (var k in map.Keys)
                    if (string.Equals(Reflect.Str(k), key, StringComparison.OrdinalIgnoreCase)) found = k;
                if (found != null) map.Remove(found);
            }
        }
    }
}
