using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace ArknightsLocalization.RichTextFix;

// Empty targets explicitly suppress a wrong global match. A missing key is
// different: it can fall through to the next applicable dictionary.
internal sealed class PageCatalog
{
    private static readonly Regex Slot = new(@"\{([0-9])\}");
    private readonly Dictionary<string, Dictionary<string, string>> groups = new();
    private readonly Dictionary<string, DisplayIndex> itemText = new();
    private readonly Dictionary<string, List<(Regex Pattern, string Target)>> templates = new();
    private readonly Dictionary<int, List<(string Anchor, Regex Pattern, string Target)>> numeric = new();
    internal Dictionary<string, float[]> ProgressLayout { get; } = new();
    private const string Nick = "{@nickname}";
    private readonly Dictionary<string, List<(string[] Parts, string Target)>> names = new();
    internal int Count => groups.Count;
    internal string Locale { get; private set; } = "";
    internal EntityFormats Formats { get; } = new();
    internal Dictionary<string, (int Width, int Height, byte[] Png)> Buttons { get; } = new();
    internal Dictionary<string, (string Name, int Width, int Height, byte[] Png)> Atlas { get; } = new();
    internal HashSet<string> ArchiveButtons { get; } = new();
    internal Dictionary<string, List<string>> ImageRoutes { get; } = new();
    internal bool ContainsScope(string scope) => groups.ContainsKey(scope);

    internal static PageCatalog Read(string file, string locale)
    {
        using var input = new GZipStream(File.OpenRead(file), CompressionMode.Decompress);
        using var buffer = new MemoryStream();
        byte[] chunk = new byte[32768];
        int read;
        while ((read = input.Read(chunk, 0, chunk.Length)) > 0)
        {
            if (buffer.Length + read > 96 * 1024 * 1024) throw new InvalidDataException("Oversized page catalog");
            buffer.Write(chunk, 0, read);
        }
        using var doc = JsonDocument.Parse(buffer.GetBuffer().AsMemory(0, (int)buffer.Length));
        var root = doc.RootElement;
        if (root.GetProperty("schema").GetInt32() != 1 || root.GetProperty("locale").GetString() != locale)
            throw new InvalidDataException("Page schema or locale mismatch");
        var result = new PageCatalog { Locale = locale };
        foreach (var section in root.GetProperty("rules").EnumerateObject())
        {
            var rows = new Dictionary<string, string>(StringComparer.Ordinal);
            result.groups.Add(section.Name, rows);
            foreach (var pair in section.Value.EnumerateObject())
            {
                string target = pair.Value.GetString() ?? throw new InvalidDataException();
                if (pair.Name.Length is 0 or > 8192 || target.Length > 16384) throw new InvalidDataException();
                if (section.Name.StartsWith("avg.", StringComparison.Ordinal))
                {
                    rows.Add(pair.Name, target);
                    if (pair.Name.Contains(Nick))
                    {
                        string[] parts = pair.Name.Split(Nick);
                        if (parts.Length > 7 || pair.Name.Length <= Nick.Length * (parts.Length - 1) + 2) continue;
                        if (!result.names.TryGetValue(section.Name, out var named))
                            result.names.Add(section.Name, named = new());
                        named.Add((parts, target));
                    }
                    continue;
                }
                // Rendered mode keys have no template slots. Keep them in
                // the existing O(1) dictionary without a second regex index.
                if (section.Name.StartsWith("play.", StringComparison.Ordinal) || !Slot.IsMatch(pair.Name))
                {
                    rows.Add(pair.Name, target);
                    continue;
                }
                if (!result.templates.TryGetValue(section.Name, out var formats))
                    result.templates.Add(section.Name, formats = new());
                string pattern = @"\A";
                int pos = 0, count = 0;
                HashSet<string> seen = new();
                foreach (Match slot in Slot.Matches(pair.Name))
                {
                    if (++count > 6) throw new InvalidDataException();
                    string key = "p" + slot.Groups[1].Value;
                    pattern += Regex.Escape(pair.Name[pos..slot.Index]);
                    pattern += seen.Add(key) ? "(?<" + key + @">[+-]?[0-9]{1,12}(?:[.,][0-9]{1,6})?%?)"
                        : @"\k<" + key + ">";
                    pos = slot.Index + slot.Length;
                }
                foreach (Match slot in Slot.Matches(target))
                    if (!seen.Contains("p" + slot.Groups[1].Value)) throw new InvalidDataException();
                var regex = new Regex(pattern + Regex.Escape(pair.Name[pos..]) + @"\z",
                    RegexOptions.CultureInvariant, TimeSpan.FromMilliseconds(10));
                if (section.Name != "ui.numeric") formats.Add((regex, target));
                else
                {
                    string anchor = "";
                    foreach (Match literal in Regex.Matches(pair.Name, @"\p{L}{2,}"))
                        if (literal.Length > anchor.Length) anchor = literal.Value;
                    if (anchor.Length < 2) continue;
                    int key = (anchor[0] << 16) | anchor[1];
                    if (!result.numeric.TryGetValue(key, out var bucket)) result.numeric[key] = bucket = new();
                    bucket.Add((anchor, regex, target));
                }
            }
        }
        foreach (string scope in result.groups.Keys)
        {
            if (!scope.StartsWith("rogue.items.", StringComparison.Ordinal) &&
                !scope.StartsWith("base.desc", StringComparison.Ordinal) &&
                !scope.StartsWith("base.skill", StringComparison.Ordinal)) continue;
            var index = new DisplayIndex();
            foreach (var row in result.groups[scope]) index.Add(row.Key, row.Value);
            if (index.Count > 0) result.itemText.Add(scope, index);
        }
        result.Formats.Load(result.groups);
        if (root.TryGetProperty("homeArt", out var art) && art.ValueKind == JsonValueKind.Object
            && art.TryGetProperty("progress", out var layouts) && layouts.ValueKind == JsonValueKind.Object)
        foreach (var entry in layouts.EnumerateObject())
        {
            if (entry.Value.ValueKind != JsonValueKind.Array || entry.Value.GetArrayLength() != 4) continue;
            var spec = new float[4];
            int i = 0;
            foreach (var n in entry.Value.EnumerateArray())
            {
                if (n.ValueKind != JsonValueKind.Number || !n.TryGetSingle(out float value) ||
                    !float.IsFinite(value) || Math.Abs(value) > 512) break;
                spec[i++] = value;
            }
            if (i == 4 && spec[2] > 0 && spec[3] > 0) result.ProgressLayout[entry.Name] = spec;
        }
        foreach (string group in new[] { "buttons", "atlas" })
        if (art.ValueKind == JsonValueKind.Object
            && art.TryGetProperty(group, out var buttons) && buttons.ValueKind == JsonValueKind.Object)
        foreach (var entry in buttons.EnumerateObject())
        {
            var row = entry.Value;
            if (row.ValueKind != JsonValueKind.Object ||
                !row.TryGetProperty("w", out var width) || width.ValueKind != JsonValueKind.Number ||
                !row.TryGetProperty("h", out var height) || height.ValueKind != JsonValueKind.Number ||
                !width.TryGetInt32(out int w) || !height.TryGetInt32(out int h) || w is < 1 or > 2048 || h is < 1 or > 1024 ||
                !row.TryGetProperty("png", out var data) || data.ValueKind != JsonValueKind.String ||
                !data.TryGetBytesFromBase64(out byte[]? png) || png.Length is < 32 or > 524288) continue;
            if (group == "atlas")
            {
                if (Regex.IsMatch(entry.Name, @"\A\w{1,110}/[a-f0-9]{32}\z") &&
                    row.TryGetProperty("name", out var label) && label.ValueKind == JsonValueKind.String &&
                    label.GetString() is { Length: > 0 and <= 256 } name)
                    result.Atlas[entry.Name] = (name, w, h, png);
            }
            else
            {
                result.Buttons[entry.Name] = (w, h, png);
                if (row.TryGetProperty("archive", out var archive) && archive.ValueKind == JsonValueKind.True)
                    result.ArchiveButtons.Add(entry.Name);
            }
        }
        if (art.ValueKind == JsonValueKind.Object && art.TryGetProperty("routes", out var routes)
            && routes.ValueKind == JsonValueKind.Object)
        foreach (var entry in routes.EnumerateObject())
        {
            if (!result.Buttons.ContainsKey(entry.Name) || entry.Value.ValueKind != JsonValueKind.Array) continue;
            var paths = new List<string>();
            foreach (var path in entry.Value.EnumerateArray())
                if (paths.Count < 16 && path.ValueKind == JsonValueKind.String &&
                    path.GetString() is { Length: > 0 and <= 512 } s) paths.Add(s + "/");
            if (paths.Count > 0) result.ImageRoutes[entry.Name] = paths;
        }
        return result;
    }

    internal string? ItemText(string scope, string text) =>
        Lookup(scope, text) ?? (itemText.TryGetValue(scope, out var index) ? index.Find(text) : null);

    internal string? Numeric(string text)
    {
        if (text.Length is < 6 or > 640 || numeric.Count == 0) return null;
        string? result = null;
        for (int i = 1; i < text.Length; i++)
        {
            if (!numeric.TryGetValue((text[i - 1] << 16) | text[i], out var bucket)) continue;
            foreach (var (anchor, regex, target) in bucket)
            {
                if (text.IndexOf(anchor, StringComparison.Ordinal) != i - 1) continue;
                Match match;
                try { match = regex.Match(text); }
                catch (RegexMatchTimeoutException) { return ""; }
                if (!match.Success) continue;
                string value = Slot.Replace(target, slot => match.Groups["p" + slot.Groups[1].Value].Value);
                if (result != null && result != value) return "";
                result = value;
            }
        }
        return result;
    }

    // Match only the official placeholder. All literal fragments and any
    // repeated names must agree. Never cache or log a resolved player name.
    internal string? Named(string scope, string plain)
    {
        if (!names.TryGetValue(scope, out var entries)) return null;
        string? result = null;
        foreach (var (parts, target) in entries)
        {
            if (!plain.StartsWith(parts[0], StringComparison.Ordinal) ||
                !plain.EndsWith(parts[^1], StringComparison.Ordinal)) continue;
            int rest = plain.Length;
            foreach (string part in parts) rest -= part.Length;
            int size = rest / (parts.Length - 1);
            if (size is < 1 or > 32 || size * (parts.Length - 1) != rest) continue;
            string name = plain.Substring(parts[0].Length, size);
            if (name.IndexOfAny(new[] { '<', '>', '{', '}', '\x1f', '\r', '\n' }) >= 0 ||
                (parts.Length > 2 && string.Join(name, parts) != plain)) continue;
            string value = target.Replace(Nick, name);
            if (result != null && result != value) return "";
            result = value;
        }
        return result;
    }

    internal string? Lookup(string scope, string plain, string? id = null)
    {
        if (!string.IsNullOrEmpty(id))
        {
            string? exact = Lookup(scope + "#" + id, plain);
            if (exact != null) return exact;
        }
        if (!groups.TryGetValue(scope, out var group)) return null;
        if (group.TryGetValue(plain, out var text)) return text;
        if (!templates.TryGetValue(scope, out var formats)) return null;
        string? result = null;
        foreach (var format in formats)
        {
            Match match;
            try { match = format.Pattern.Match(plain); }
            catch (RegexMatchTimeoutException) { return ""; }
            if (!match.Success) continue;
            string value = Slot.Replace(format.Target, slot => match.Groups["p" + slot.Groups[1].Value].Value);
            if (result != null && result != value) return "";
            result = value;
        }
        return result;
    }
}
