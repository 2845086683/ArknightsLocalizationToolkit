using System;
using System.Collections.Generic;
using System.Text.RegularExpressions;

namespace ArknightsLocalization.RichTextFix;

// The same sprite names (including "sign" and "img_entry") occur in multiple
// themes. A display variant needs its own marker even if the theme is known.
internal sealed class RogueImageRoutes
{
    private static readonly Regex Topic = new(
        @"(?:^|[./_])(?:rl0|rogue_)([1-9])(?:_entry_display_(\d+))?(?=[./_]|$)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private readonly Dictionary<string, List<string>> candidates = new();
    private readonly PageCatalog pages;

    internal RogueImageRoutes(PageCatalog catalog)
    {
        pages = catalog;
        foreach (string key in pages.Buttons.Keys)
        {
            if (!key.StartsWith("mode/rl", StringComparison.Ordinal)) continue;
            string name = key[(key.LastIndexOf('/') + 1)..];
            if (!candidates.TryGetValue(name, out var list)) candidates[name] = list = new();
            list.Add(key);
        }
    }

    internal bool Contains(string name) => candidates.ContainsKey(name);

    internal string? Select(string name, string path, string types, int width, int height)
    {
        if (!candidates.TryGetValue(name, out var list)) return null;
        string? theme = null, variant = null;
        foreach (Match m in Topic.Matches(path + "/" + types))
        {
            string id = "mode/rl" + m.Groups[1].Value;
            if (theme != null && theme != id) return null;
            theme = id;
            if (!m.Groups[2].Success) continue;
            string display = id + "_" + m.Groups[2].Value;
            if (variant != null && variant != display) return null;
            variant = display;
        }
        bool rogue = types.Contains("Torappu.UI.Roguelike.", StringComparison.Ordinal)
            || types.Contains("Torappu.UI.RoguelikeTopic.", StringComparison.Ordinal);
        bool archive = types.Contains("Torappu.UI.ActArchive.Archive", StringComparison.Ordinal);
        string? best = null;
        int rank = 0;
        foreach (string key in list)
        {
            string scope = key[..key.LastIndexOf('/')];
            if (scope.Contains('_'))
            {
                if (scope == variant) return scope;
                continue;
            }
            if (theme != null && scope != theme && scope != "mode/rlcommon") continue;
            if (pages.ArchiveButtons.Contains(key))
            {
                if (theme == scope || (archive && list.Count == 1)) return scope;
                continue;
            }
            var record = pages.Buttons[key];
            bool size = width == record.Width && height == record.Height;
            bool routed = pages.ImageRoutes.TryGetValue(key, out var routes);
            bool exact = routed && routes!.Exists(route => path.StartsWith(route, StringComparison.OrdinalIgnoreCase));
            // Generic names with a reviewed route (e.g. btn_start) must not
            // replace a different button elsewhere in the same topic.
            if (routed && !exact && (name.StartsWith("btn_") || !size || theme == null)) continue;
            if (!exact && theme == null && (!rogue || !size)) continue;
            if (name == "sign" && theme == null) continue;
            int score = (exact ? 8 : 0) + (scope == theme ? 4 : 0) + (size ? 2 : 0);
            if (score > rank) { best = scope; rank = score; }
            else if (score == rank) best = null;
        }
        return best;
    }
}
