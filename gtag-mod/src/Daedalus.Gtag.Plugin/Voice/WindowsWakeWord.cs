using System;
using System.Reflection;
using Daedalus.Gtag.Voice;

namespace Daedalus.Gtag.VoiceRuntime
{
    /// <summary>
    /// Tiny local keyword spotter: Windows SAPI KeywordRecognizer / SpeechRecognitionEngine
    /// with an in-memory grammar of only "Daedalus" and "Hey Daedalus". Idle cost is the OS
    /// speech engine's CFG matcher, not a local ASR model.
    /// </summary>
    internal sealed class WindowsWakeWord : IDisposable
    {
        object? _engine;
        public event Action? Woke;
        public bool Available { get; private set; }

        public void Start()
        {
            try
            {
                var asm = Assembly.Load("System.Speech, Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35");
                var engineType = asm.GetType("System.Speech.Recognition.SpeechRecognitionEngine");
                var grammarType = asm.GetType("System.Speech.Recognition.Grammar");
                var builderType = asm.GetType("System.Speech.Recognition.GrammarBuilder");
                var choicesType = asm.GetType("System.Speech.Recognition.Choices");
                if (engineType == null || grammarType == null || builderType == null || choicesType == null) return;
                var choices = Activator.CreateInstance(choicesType, new object[] { new[] { WakeWord.Phrase, "Hey Daedalus", "Hey " + WakeWord.Phrase } });
                var builder = Activator.CreateInstance(builderType, new[] { choices });
                var grammar = Activator.CreateInstance(grammarType, new[] { builder });
                _engine = Activator.CreateInstance(engineType);
                engineType.GetMethod("LoadGrammar")?.Invoke(_engine, new[] { grammar });
                engineType.GetMethod("SetInputToDefaultAudioDevice")?.Invoke(_engine, null);
                var evt = engineType.GetEvent("SpeechRecognized");
                if (evt != null)
                {
                    var handlerType = evt.EventHandlerType;
                    var method = GetType().GetMethod(nameof(OnRecognized), BindingFlags.Instance | BindingFlags.NonPublic);
                    var del = Delegate.CreateDelegate(handlerType, this, method);
                    evt.AddEventHandler(_engine, del);
                }
                engineType.GetMethod("RecognizeAsync", new[] { asm.GetType("System.Speech.Recognition.RecognizeMode") })
                    ?.Invoke(_engine, new object[] { Enum.Parse(asm.GetType("System.Speech.Recognition.RecognizeMode"), "Multiple") });
                Available = true;
            }
            catch
            {
                Available = false;
            }
        }

        void OnRecognized(object sender, EventArgs e) => Woke?.Invoke();

        public void Dispose()
        {
            try { _engine?.GetType().GetMethod("Dispose")?.Invoke(_engine, null); }
            catch { }
            _engine = null;
        }
    }
}
