using System;
using System.Text.RegularExpressions;
using HarmonyLib;
using Il2CppInterop.Runtime.InteropTypes.Arrays;

namespace ArknightsLocalization.RichTextFix;

// Inspect the story and command only. Translate arguments going to the
// presentation layer, leaving commands, choice values and save data intact.
internal static class StoryContext
{
    private const char Separator = '\u001f';
    private static readonly Regex Space = new(@"\s+");
    private static PageCatalog pages = null!;
    private static Func<string, string?> translate = null!;
    private static Action<string> warn = null!;
    private static string? chapter;
    internal static string? Chapter => chapter;
    private static int position = -1;
    private static int? offset;
    private static int? candidate;
    private static int lastAnchor;
    private static int lastMiss;
    private static int misses;
    private static bool reported;

    internal static void Install(Harmony harmony, PageCatalog catalog, Func<string, string?> render, Action<string> warning)
    {
        pages = catalog;
        translate = render;
        warn = warning;
        if (!pages.ContainsScope("avg.alias")) return;

        void Bind(string owner, string method, string callback)
        {
            try
            {
                var type = Type.GetType("Torappu.AVG." + owner + ", Assembly-CSharp", true);
                var original = AccessTools.Method(type, method) ?? throw new MissingMethodException();
                harmony.Patch(original, prefix: new HarmonyMethod(typeof(StoryContext), callback));
            }
            catch (Exception ex) { warn($"Story binding {owner}.{method} unavailable: {ex.GetType().Name}"); }
        }
        Bind("AVGController", "RunStory", nameof(Start));
        Bind("AVGController", "DoEndStory", nameof(End));
        foreach (var method in new[] { "_ExecuteDialog", "_ExecuteAside", "_ExecuteMultiline" })
            Bind("DialogPanel", method, nameof(SetLine));
        Bind("DecisionPanel", "_ExecuteDecision", nameof(SetLine));
        Bind("StickerPanel", "_ExecuteSticker", nameof(SetLine));
        Bind("DecisionPanel", "_SetupOptionText", nameof(Options));
        Bind("AVGTypeWriterText", "BeginText", nameof(Write));
        Bind("AVGTypeWriterText", "AppendText", nameof(Write));
    }

    private static void Fail(Exception ex)
    {
        if (reported) return;
        reported = true;
        warn("Story lookup failed: " + ex.GetType().Name);
    }

    private static void End()
    {
        chapter = null;
        position = lastAnchor = lastMiss = -1;
        misses = 0;
        offset = candidate = null;
    }

    internal static string? Miss(bool ambiguous)
    {
        // Log only a catalogued script identifier and native command index.
        // A miss before the Text setter may still be translated at display.
        if (misses >= 6 || (misses > 0 && position == lastMiss)) return null;
        lastMiss = position;
        misses++;
        return $"Story lookup: {chapter ?? "unknown"} command {position} " +
            (ambiguous ? "ambiguous" : "unmatched");
    }

    private static void Start(object __0)
    {
        End();
        try
        {
            foreach (var prop in new[] { "id", "OverrideId" })
            {
                if (__0.GetType().GetProperty(prop)?.GetValue(__0) is not string id) continue;
                string key = id.Replace('\\', '/').Trim().ToLowerInvariant();
                if (key.EndsWith(".txt", StringComparison.Ordinal)) key = key[..^4];
                string? match = pages.Lookup("avg.alias", key)
                    ?? pages.Lookup("avg.alias", key[(key.LastIndexOf('/') + 1)..]);
                if (!string.IsNullOrEmpty(match)) { chapter = match; return; }
            }
        }
        catch (Exception ex) { Fail(ex); }
    }

    private static void SetLine(object __0)
    {
        position = -1;
        try
        {
            if (__0.GetType().GetProperty("lineNumber")?.GetValue(__0) is int line && line >= 0)
                position = line;
        }
        catch (Exception ex) { Fail(ex); }
    }

    private static void Write(ref string __0)
    {
        if (string.IsNullOrWhiteSpace(__0) || __0.Length > 8192) return;
        try
        {
            string? target = translate(__0);
            if (!string.IsNullOrEmpty(target)) __0 = target;
        }
        catch (Exception ex) { Fail(ex); }
    }

    private static void Options(ref Il2CppStringArray __0)
    {
        try
        {
            if (__0 == null || __0.Length is < 2 or > 32) return;
            var parts = new string[__0.Length];
            for (int i = 0; i < parts.Length; i++)
            {
                string text = __0[i];
                if (string.IsNullOrWhiteSpace(text) || text.Contains(Separator)) return;
                parts[i] = Key(RichTextStyleRestorer.PlainText(text));
            }
            string group = string.Join(Separator, parts);
            string? value = pages.Lookup("avg.group", group) ?? pages.Named("avg.group", group);
            if (string.IsNullOrEmpty(value)) return;
            string[] targets = value.Split(Separator);
            if (targets.Length != parts.Length || Array.Exists(targets, string.IsNullOrWhiteSpace)) return;
            for (int i = 0; i < targets.Length; i++)
                targets[i] = OfficialRichStyles.Restore(__0[i], OfficialRichStyles.ResolveMacros(targets[i]), _ => null);
            __0 = new Il2CppStringArray(targets);
        }
        catch (Exception ex) { Fail(ex); }
    }

    private static string Key(string plain) => Space.Replace(plain.Replace("\\n", " ").Replace("\\r", " ")
        .Replace("\u200b", ""), " ").Trim();

    private static void Calibrate(string source)
    {
        if (position < 0 || position == lastAnchor ||
            !int.TryParse(pages.Lookup("avg.anchor:" + chapter, source), out int line)) return;
        lastAnchor = position;
        int difference = line - position;
        offset = difference == candidate ? candidate : null;
        candidate = difference is 0 or 1 ? difference : null;
    }

    internal static string? Lookup(string role, string plain, OfflineDictionary words)
    {
        string scope = role switch
        {
            "avg-speaker" or "avg-replay-speaker" => "avg.speaker",
            "avg-choice" or "avg-replay-choice" => "avg.choice",
            _ => "avg.line"
        };
        string source = Key(plain);
        if (source.Length == 0) return null;
        string? local = chapter == null ? null : scope + ":" + chapter;
        if (local != null)
        {
            if (role == "story") Calibrate(source);
            string? target = pages.Lookup(local, source);
            // A complete sentence always beats a nickname wildcard, even
            // when the exact translation is stored in the base text file.
            target ??= pages.Lookup(scope, source) ?? (scope == "avg.line" ? words.Exact(source) : null);
            if (!string.IsNullOrEmpty(target)) return target;
            if (position >= 0 && !role.StartsWith("avg-replay", StringComparison.Ordinal)
                && pages.ContainsScope(local + ":at"))
            {
                // A client can count from zero or one. Require matching text
                // and reject competing neighbours instead of guessing.
                string? At(int line)
                {
                    string key = line.ToString(System.Globalization.CultureInfo.InvariantCulture) + Separator + source;
                    return pages.Lookup(local + ":at", key) ?? pages.Named(local + ":at", key);
                }
                string? a = At(position + (offset ?? 0)), b = offset == null ? At(position + 1) : null;
                if (a != null && b != null && a != b) return "";
                if (a != null || b != null) return a ?? b;
            }
            return target ?? pages.Named(local, source);
        }
        return pages.Lookup(scope, source) ?? (scope == "avg.line" ? words.Exact(source) : null);
    }
}
