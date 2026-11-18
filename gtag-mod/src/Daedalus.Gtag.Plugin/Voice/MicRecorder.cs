using System.Collections.Generic;
using Daedalus.Gtag.Voice;
using UnityEngine;

namespace Daedalus.Gtag.VoiceRuntime
{
    internal sealed class MicRecorder
    {
        const int Rate = 16000;
        AudioClip? _clip;
        string? _device;
        int _last;
        readonly List<short> _buffer = new List<short>(Rate * 8);
        readonly SilenceGate _gate = new SilenceGate();
        bool _heard;

        public bool Recording { get; private set; }
        public bool Heard => _heard;

        public void Start()
        {
            try
            {
                Stop();
                _buffer.Clear();
                _gate.Reset();
                _heard = false;
                _device = Microphone.devices != null && Microphone.devices.Length > 0 ? Microphone.devices[0] : null;
                if (_device == null && (Microphone.devices == null || Microphone.devices.Length == 0))
                {
                    Safe.Warn("microphone missing");
                    Recording = false;
                    return;
                }
                _clip = Microphone.Start(_device, true, 8, Rate);
                _last = 0;
                Recording = _clip != null;
            }
            catch (System.Exception e)
            {
                Recording = false;
                Safe.Warn("microphone", e);
            }
        }

        public bool Pump()
        {
            if (!Recording || _clip == null) return false;
            try
            {
                var pos = Microphone.GetPosition(_device);
                if (pos < 0) return false;
                var samples = _clip.samples;
                var got = pos >= _last ? pos - _last : samples - _last + pos;
                if (got <= 0) return false;
                var data = new float[got];
                _clip.GetData(data, _last);
                _last = pos;
                var block = new short[data.Length];
                for (var i = 0; i < data.Length; i++)
                {
                    var v = Mathf.Clamp(data[i], -1f, 1f);
                    block[i] = (short)(v * 32767f);
                    _buffer.Add(block[i]);
                }
                var rms = WavPcm.Rms(block, 0, block.Length);
                if (SilenceGate.IsSpeech(rms)) _heard = true;
                if (_buffer.Count > Rate * 12) return true;
                return _gate.ShouldStop(rms, _heard);
            }
            catch (System.Exception e)
            {
                Safe.Warn("mic pump", e);
                return false;
            }
        }

        public byte[] StopToWav()
        {
            Stop();
            return WavPcm.Wrap(_buffer.ToArray(), Rate);
        }

        public void Stop()
        {
            Recording = false;
            try { Microphone.End(_device); } catch { }
            _clip = null;
        }
    }
}
