using System.Collections.Generic;
using System.IO;
using Daedalus.Gtag.Chat;
using Daedalus.Gtag.Commands;
using Daedalus.Gtag.Mods;
using Daedalus.Gtag.Net;
using Daedalus.Gtag.Outfits;
using Daedalus.Gtag.Report;
using Daedalus.Gtag.Speech;
using Daedalus.Gtag.Voice;
using Xunit;

namespace Daedalus.Gtag.Core.Tests
{
    public class CoreTests
    {
        [Fact]
        public void WakeWord_matches_daedalus()
        {
            Assert.True(WakeWord.Matches("Hey Daedalus make it night"));
            Assert.Equal("make it night", WakeWord.StripWake("Hey Daedalus make it night"));
        }

        [Fact]
        public void Intent_save_and_wear_outfit()
        {
            Assert.Equal(IntentKind.OutfitSave, IntentParser.Parse("save outfit 2").Kind);
            Assert.Equal("2", IntentParser.Parse("save outfit 2").Value);
            Assert.Equal(IntentKind.OutfitWear, IntentParser.Parse("wear outfit 1").Kind);
            Assert.Equal("1", IntentParser.Parse("wear outfit 1").Value);
        }

        [Fact]
        public void Intent_lobby_hop_and_time()
        {
            Assert.Equal(IntentKind.LobbyHop, IntentParser.Parse("hop to a new lobby").Kind);
            Assert.Equal("night", IntentParser.Parse("make it night").Value);
            Assert.Equal("rain", IntentParser.Parse("make it rain").Value);
        }

        [Fact]
        public void Report_defaults_cheating_and_blocks_self()
        {
            var intent = IntentParser.Parse("report Alice");
            Assert.Equal(IntentKind.Report, intent.Kind);
            Assert.Equal("Alice", intent.Value);
            Assert.Equal("cheating", intent.Reason);
            var toxic = IntentParser.Parse("report Bob for toxicity");
            Assert.Equal("toxicity", toxic.Reason);
            var names = new List<string> { "Pat*", "Alice", "Bob" };
            var self = ReportGuard.Decide("Pat", "cheating", "Pat", names);
            Assert.False(self.CanReport);
            var none = ReportGuard.Decide("Zed", "cheating", "Pat", names);
            Assert.False(none.CanReport);
            var dup = ReportGuard.Decide("Max", "cheating", "Pat", new List<string> { "MaxOne", "MaxTwo" });
            Assert.False(dup.CanReport);
            var ok = ReportGuard.Decide("Alice", "toxicity", "Pat", names);
            Assert.True(ok.CanReport);
            Assert.Equal("Alice", ok.Target);
        }

        [Fact]
        public void Mod_checker_is_report_only_wording()
        {
            var props = new Dictionary<string, string> { ["mods"] = "CosmetX" };
            var flags = ModChecker.Scan(new[] { ("Alice", (IDictionary<string, string>)props), ("Me", props) }, "Me");
            Assert.Single(flags);
            Assert.Contains("likely modded", flags[0].Summary);
            Assert.DoesNotContain("cheat", flags[0].Summary.ToLowerInvariant());
        }

        [Fact]
        public void Outfit_store_round_trip()
        {
            var path = Path.Combine(Path.GetTempPath(), "daedalus-outfit-test.txt");
            File.Delete(path);
            var store = new OutfitStore(path);
            store.Save(1, new[] { "Hat A", "Shirt B" }, "red");
            var again = new OutfitStore(path);
            Assert.True(again.TryGet(1, out var rec));
            Assert.Equal(2, rec.Cosmetics.Count);
        }

        [Fact]
        public void Speak_strips_markdown()
        {
            Assert.Equal("Go left past the red tree.", SpeakText.Strip("Go **left** past the *red* tree."));
            Assert.DoesNotContain("ACTIONS", SpeakText.Strip("Hi.\nACTIONS:[{\"type\":\"time\",\"value\":\"night\"}]"));
        }

        [Fact]
        public void Json_round_trip_actions()
        {
            var json = "{\"reply\":\"Saved the look.\",\"model\":\"Daedalus 1.2\",\"conversation_id\":9,\"actions\":[{\"type\":\"outfit_save\",\"value\":\"1\"}],\"audio\":\"data:audio/wav;base64,Zg==\"}";
            var turn = JsonLite.ParseTurn(json, 200);
            Assert.True(turn.Ok);
            Assert.Equal("outfit_save", turn.Actions[0].Type);
            Assert.Equal("1", turn.Actions[0].Value);
            Assert.True(turn.Audio.Length > 0);
        }

        [Fact]
        public void Chat_log_scrolls_and_replaces_user()
        {
            var log = new ChatLog(3);
            log.Add("user", "one");
            log.Add("assistant", "ok");
            log.Add("user", "…");
            log.ReplaceLastUser("save outfit 1");
            log.Add("assistant", "Saved.");
            log.Add("user", "extra");
            Assert.Equal(3, log.Lines.Count);
            Assert.Contains("You: extra", log.Render());
            Assert.DoesNotContain("one", log.Render());
        }

        [Fact]
        public void Follow_up_listen_window()
        {
            var f = new FollowUpListen { Seconds = 4.5f };
            f.Arm(10f);
            Assert.True(f.Armed);
            Assert.False(f.Expired(12f));
            Assert.True(f.Expired(14.6f));
            f.Clear();
            Assert.False(f.Armed);
        }

        [Fact]
        public void Json_reads_heard()
        {
            var json = "{\"reply\":\"Saved.\",\"heard\":\"save outfit 1\",\"model\":\"Daedalus 1.2\"}";
            var turn = JsonLite.ParseTurn(json, 200);
            Assert.Equal("save outfit 1", turn.Heard);
        }

        [Fact]
        public void Wav_header_is_valid()
        {
            var wav = WavPcm.Wrap(new short[] { 0, 1, -1 }, 16000);
            Assert.Equal((byte)'R', wav[0]);
            Assert.True(wav.Length > 44);
        }
    }
}
