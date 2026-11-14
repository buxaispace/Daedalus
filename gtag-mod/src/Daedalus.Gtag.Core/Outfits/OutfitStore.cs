using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace Daedalus.Gtag.Outfits
{
    public sealed class OutfitSlot
    {
        public int Slot { get; set; }
        public List<string> Cosmetics { get; set; } = new List<string>();
        public string Color { get; set; } = "";
        public long SavedUnix { get; set; }
    }

    public sealed class OutfitStore
    {
        readonly string _path;
        readonly Dictionary<int, OutfitSlot> _slots = new Dictionary<int, OutfitSlot>();

        public OutfitStore(string path)
        {
            _path = path;
            Load();
        }

        public IReadOnlyDictionary<int, OutfitSlot> Slots => _slots;

        public OutfitSlot Save(int slot, IEnumerable<string> cosmetics, string color)
        {
            if (slot < 1 || slot > 20) throw new ArgumentOutOfRangeException(nameof(slot));
            var rec = new OutfitSlot
            {
                Slot = slot,
                Color = color ?? "",
                SavedUnix = DateTimeOffset.UtcNow.ToUnixTimeSeconds()
            };
            foreach (var c in cosmetics ?? Array.Empty<string>())
            {
                var name = (c ?? "").Trim();
                if (name.Length > 0 && rec.Cosmetics.Count < 32) rec.Cosmetics.Add(name);
            }
            _slots[slot] = rec;
            Persist();
            return rec;
        }

        public bool TryGet(int slot, out OutfitSlot rec) => _slots.TryGetValue(slot, out rec);

        void Load()
        {
            _slots.Clear();
            if (!File.Exists(_path)) return;
            string text;
            try { text = File.ReadAllText(_path); }
            catch { return; }
            foreach (var line in text.Split('\n'))
            {
                var t = line.Trim();
                if (t.Length == 0 || t[0] == '#') continue;
                var parts = t.Split('|');
                if (parts.Length < 2) continue;
                if (!int.TryParse(parts[0], out var slot) || slot < 1 || slot > 20) continue;
                var rec = new OutfitSlot { Slot = slot, Color = parts.Length > 2 ? parts[2] : "" };
                if (long.TryParse(parts.Length > 3 ? parts[3] : "0", out var unix)) rec.SavedUnix = unix;
                foreach (var item in parts[1].Split(','))
                {
                    var name = item.Trim();
                    if (name.Length > 0) rec.Cosmetics.Add(name);
                }
                _slots[slot] = rec;
            }
        }

        void Persist()
        {
            var dir = Path.GetDirectoryName(_path);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            var sb = new StringBuilder();
            sb.AppendLine("# local cosmetics only");
            foreach (var rec in _slots.Values)
            {
                sb.Append(rec.Slot).Append('|');
                sb.Append(string.Join(",", rec.Cosmetics)).Append('|');
                sb.Append(rec.Color).Append('|').Append(rec.SavedUnix);
                sb.AppendLine();
            }
            File.WriteAllText(_path, sb.ToString());
        }
    }
}
