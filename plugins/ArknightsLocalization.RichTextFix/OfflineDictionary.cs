using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;

namespace ArknightsLocalization.RichTextFix;

// A collision in a normalized label never invalidates an exact match.
internal sealed class DisplayIndex
{
    private readonly Dictionary<string, string> targets = new(StringComparer.Ordinal);
    internal int Count => targets.Count;

    internal void Add(string source, string target)
    {
        if (source.Length is < 12 or > 2048 || source.Contains('{') || target.Contains('{')) return;
        string key = PageText.DisplayKey(source);
        if (key.Length >= 12 && !targets.TryAdd(key, target) && targets[key] != target)
            targets[key] = "";
    }

    internal string? Find(string text)
    {
        if (text.Length is < 12 or > 2048) return null;
        return targets.GetValueOrDefault(PageText.DisplayKey(text));
    }
}

internal sealed class OfflineDictionary
{
    internal DisplayIndex Display { get; } = new();
    private readonly Dictionary<string, string> words = new(StringComparer.Ordinal);
    private readonly List<(Regex Pattern, string Replacement)> formats = new();
    internal int Count => words.Count;
    internal int FormatCount => formats.Count;

    internal void Read(string path)
    {
        bool ui = Path.GetFileName(path) is "10_i18n.txt" or "20_tables.txt";
        var buffer = new StringBuilder();
        foreach (string line in File.ReadLines(path, new UTF8Encoding(false, true)))
        {
            if (line.Length == 0 || line.StartsWith("//", StringComparison.Ordinal)) continue;
            string? source = null;
            buffer.Clear();
            for (int i = 0; i < line.Length; i++)
            {
                char c = line[i];
                if (c == '\\' && i + 1 < line.Length)
                {
                    buffer.Append(line[++i] switch { 'n' => '\n', 'r' => '\r', var escaped => escaped });
                }
                else if (c == '/' && i + 1 < line.Length && line[i+1] == '/') break;
                else if (c == '=')
                {
                    if (source != null) { source = null; break; }
                    source = buffer.ToString();
                    buffer.Clear();
                }
                else buffer.Append(c);
            }
            if (string.IsNullOrEmpty(source) || buffer.Length == 0) continue;
            string target = buffer.ToString();
            if (source.StartsWith("r:\"\\A", StringComparison.Ordinal) && source.EndsWith("\\z\"", StringComparison.Ordinal)
                && target.Length >= 2 && target[0] == '"' && target[^1] == '"')
            {
                try
                {
                    formats.Add((new Regex(source[3..^1], RegexOptions.CultureInvariant,
                        TimeSpan.FromMilliseconds(10)), target[1..^1]));
                }
                catch (ArgumentException) { continue; }
            }
            else
            {
                words.TryAdd(source, target);
                if (ui) Display.Add(source, target);
            }
        }
    }

    internal string? Exact(string text) => words.TryGetValue(text, out string? value) ? value : null;

    internal bool TryTranslate(string text, out string target)
    {
        if (words.TryGetValue(text, out target!)) return true;
        if (text.Length is > 2 and <= 2048)
        foreach (var format in formats)
        {
            try
            {
                var match = format.Pattern.Match(text);
                if (!match.Success) continue;
                target = match.Result(format.Replacement);
                return true;
            }
            catch (RegexMatchTimeoutException) { continue; }
        }
        target = "";
        return false;
    }
}
