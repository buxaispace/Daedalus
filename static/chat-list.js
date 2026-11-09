/* Group existing chats by updated_at. No new storage, ids, or labels beyond the date. */
(function (root) {
  function parseServerTime(iso) {
    var s = String(iso || "").trim();
    if (!s) return NaN;
    var hasZone = /(?:[zZ]|[+-]\d{2}:?\d{2})$/.test(s);
    return Date.parse(hasZone ? s : s + "Z");
  }

  function startOfLocalDay(d) {
    return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  }

  function conversationGroupLabel(iso, now) {
    var t = parseServerTime(iso);
    if (!isFinite(t)) return "Earlier";
    var when = new Date(t);
    var today = startOfLocalDay(now || new Date());
    var then = startOfLocalDay(when);
    var diff = Math.round((today - then) / 86400000);
    if (diff <= 0) return "Today";
    if (diff === 1) return "Yesterday";
    if (diff < 7) return "Previous 7 days";
    if (diff < 30) return "Previous 30 days";
    try {
      return when.toLocaleDateString("en-US", { month: "long", year: "numeric" });
    } catch (e) {
      return "Earlier";
    }
  }

  function groupConversations(list, now) {
    var groups = [];
    var index = Object.create(null);
    (list || []).forEach(function (item) {
      var label = conversationGroupLabel(item && item.updated_at, now);
      if (!Object.prototype.hasOwnProperty.call(index, label)) {
        index[label] = groups.length;
        groups.push({ label: label, items: [] });
      }
      groups[index[label]].items.push(item);
    });
    return groups;
  }

  var api = {
    parseServerTime: parseServerTime,
    conversationGroupLabel: conversationGroupLabel,
    groupConversations: groupConversations
  };
  root.DaedalusChatList = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);
