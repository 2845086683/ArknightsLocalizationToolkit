using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;

namespace ArknightsLocalization.RichTextFix;

// Accept only arguments that exist in the corresponding regional name table.
// Literal text is escaped and a repeated slot must have the same value.
internal sealed class EntityFormats
{
    private static readonly Regex Slot = new(@"\{([0-9])\}");
    private static readonly Regex Space = new(@"\s+");
    private readonly List<(string Id, string Anchor, Regex Regex, string[] Types, string Target)> formats = new();
    private readonly Dictionary<string, Dictionary<string, string>> entities = new();

    internal void Load(Dictionary<string, Dictionary<string, string>> groups)
    {
        if (!groups.TryGetValue("ui.formats", out var rows)) return;
        foreach (var (id, data) in rows)
        {
            string[] parts = data.Split('\u001f');
            if (parts.Length != 3 || data.Length > 1200) continue;
            string[] types = parts[0].Split(',');
            if (types.Length is < 1 or > 4 || types.Any(t =>
                t is not ("op" or "num" or "item" or "skin" or "talent" or "skillname" or "story" or "module" or "voice"))) continue;
            foreach (string t in types)
            {
                if (t == "num" || entities.ContainsKey(t) || !groups.TryGetValue("ui." + t, out var table)) continue;
                var map = new Dictionary<string, string>(table, StringComparer.Ordinal);
                foreach (string target in table.Values)
                    if (target.Length > 0) map.TryAdd(target, target);
                entities.Add(t, map);
            }
            string pattern = @"\A", anchor = "";
            int start = 0;
            HashSet<int> seen = new();
            foreach (Match slot in Slot.Matches(parts[1]))
            {
                string literal = parts[1][start..slot.Index];
                if (literal.Length > anchor.Length) anchor = literal;
                pattern += Regex.Escape(literal);
                int index = slot.Groups[1].Value[0] - '0';
                if (index >= types.Length) { seen.Clear(); break; }
                pattern += seen.Add(index)
                    ? "(?<a" + index + ">" + (types[index] == "num" ? @"(?:[0-9]{1,3}(?:,[0-9]{3}){1,3}|[0-9]{1,12})" : @"[^<>{}\r\n]{1,128}?") + ")"
                    : @"\k<a" + index + ">";
                start = slot.Index + slot.Length;
            }
            if (seen.Count != types.Length || Slot.Matches(parts[2]).Any(m => m.Groups[1].Value[0] - '0' >= types.Length))
                continue;
            string end = parts[1][start..];
            if (end.Length > anchor.Length) anchor = end;
            if (anchor.Trim().Length < 2) continue;
            formats.Add((id, anchor, new Regex(pattern + Regex.Escape(end) + @"\z",
                RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(8)), types, parts[2]));
        }
    }

    internal string? Lookup(string text, string? textId)
    {
        if (formats.Count == 0 || text.Length is < 4 or > 600) return null;
        string plain = Space.Replace(text, " ");
        string? found = null;
        int bestPadding = int.MaxValue;
        bool conflict = false;
        foreach (var format in formats)
        {
            if (!plain.Contains(format.Anchor, StringComparison.Ordinal)) continue;
            Match match;
            try { match = format.Regex.Match(plain); }
            catch (RegexMatchTimeoutException) { continue; }
            if (!match.Success) continue;
            var values = new string[format.Types.Length];
            bool ok = true;
            int padding = 0;
            for (int i = 0; i < values.Length; ++i)
            {
                string captured = match.Groups["a" + i].Value;
                string value = captured.Trim();
                padding += captured.Length - value.Length;
                string type = format.Types[i];
                if (type == "num") values[i] = value;
                else if (entities.TryGetValue(type, out var table) && table.TryGetValue(value, out var name)
                         && name.Length != 0) values[i] = name;
                else { ok = false; break; }
            }
            if (!ok) continue;
            string target = Slot.Replace(format.Target, m => values[m.Groups[1].Value[0] - '0']);
            if (format.Id == textId) return target;
            // JP uses both "{0}専用コーデ" and "{0} 専用コーデ". A space
            // authored by the template outranks one absorbed into the name.
            if (padding > bestPadding) continue;
            if (padding < bestPadding)
            {
                bestPadding = padding;
                conflict = false;
                found = null;
            }
            if (found != null && target != found) conflict = true;
            found = target;
        }
        return conflict ? "" : found;
    }
}
