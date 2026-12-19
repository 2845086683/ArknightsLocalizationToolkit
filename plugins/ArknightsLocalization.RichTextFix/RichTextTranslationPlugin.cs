using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using BepInEx;
using BepInEx.Unity.IL2CPP;
using HarmonyLib;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

namespace ArknightsLocalization.RichTextFix;

[BepInPlugin(PluginGuid, PluginName, PluginVersion)]
public sealed partial class RichTextTranslationPlugin : BasePlugin
{
    public const string PluginGuid = "arklocalizer.richtextfix";
    public const string PluginName = "Arknights Localization";
    public const string PluginVersion = "3.7.0";
    private const uint GetWindowOwner = 4;
    private const int ShowWindowHide = 0;
    private const int ConsoleHidePollMilliseconds = 100;
    private const int ConsoleHideTimeoutMilliseconds = 120_000;

    private static readonly Regex RuntimeNumber = new(
        @"\A[0-9]+(?:\.[0-9]+)?\z", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex WhitespaceAroundLineBreak = new(
        @"[ \t]*\n[ \t]*", RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static RichTextTranslationPlugin instance = null!;
    private readonly OfflineDictionary words = new();
    private PageCatalog pages = new();
    private readonly HashSet<string> logged = new();
    private readonly Dictionary<int, (Component Owner, string Source, string Target)> rendered = new();
    private int mainThread;
    [ThreadStatic] private static bool applying;

    public override void Load()
    {
        instance = this;
        mainThread = Environment.CurrentManagedThreadId;
        string root = Paths.BepInExRootPath;
        foreach (string name in new[] { "10_i18n.txt", "15_format_regex.txt", "20_tables.txt", "30_story.txt" })
        {
            try { words.Read(Path.Combine(root, "Translation", "zh", "Text", name)); }
            catch (Exception e) { Log.LogWarning($"Skipping {name}: {e.Message}"); }
        }
        try
        {
            string locale = File.ReadAllText(Path.Combine(root, "ArkLocalizer", "locale")).Trim();
            pages = PageCatalog.Read(Path.Combine(root, "ArkLocalizer", "pages.json.gz"), locale);
        }
        catch (Exception e) { Log.LogWarning($"Page catalog unavailable: {e.Message}"); }
        Log.LogInfo($"Offline dictionaries ready: {words.Count} exact, {words.FormatCount} formats, {pages.Count} scopes, {words.Display.Count} UI keys.");
        try { ContextTranslations.Load(); }
        catch (Exception e) { Log.LogWarning($"Context catalog unavailable: {e.Message}"); }
        try { OfficialRichStyles.Load(); }
        catch (Exception e) { Log.LogWarning($"Style catalog unavailable: {e.Message}"); }
        StartConsoleAutoHide();
        var harmony = new Harmony(PluginGuid);
        DisplayEntities.Install(harmony, message => Log.LogWarning(message));
        try { RogueAtlas.Install(harmony, pages, message => Log.LogInfo(message)); }
        catch (Exception e) { Log.LogWarning($"Rogue atlas binding unavailable: {e.Message}"); }
        try { HomeThemeButtons.Install(harmony, pages, message => Log.LogInfo(message)); }
        catch (Exception e) { Log.LogWarning($"Home button binding unavailable: {e.GetType().Name}"); }
        StoryContext.Install(harmony, pages, TranslateMessage, message => Log.LogWarning(message));
        void Bind(Type type, string method, string callback, bool after = false)
        {
            try
            {
                var patch = new HarmonyMethod(typeof(RichTextTranslationPlugin), callback);
                harmony.Patch(AccessTools.Method(type, method), prefix: after ? null : patch, postfix: after ? patch : null);
            }
            catch (Exception e) { Log.LogWarning($"Binding {type.Name}.{method} unavailable: {e.Message}"); }
        }
        Bind(typeof(Text), "set_text", nameof(Ugui));
        Bind(typeof(TMP_Text), "set_text", nameof(Tmp));
        Bind(typeof(Text), "OnEnable", nameof(ShowUgui), true);
        Bind(typeof(TextMeshProUGUI), "OnEnable", nameof(ShowTmp), true);
        Bind(typeof(TextMeshPro), "OnEnable", nameof(ShowTmp), true);
        Bind(typeof(CanvasUpdateRegistry), "PerformUpdate", nameof(ScanFrame), true);
        Log.LogInfo("Direct UI translation initialized.");
        try
        {
            CnFontOverride.Enable(Log);
            CnFontOverride.EnableComponentCoverage();
        }
        catch (Exception e) { Log.LogWarning($"Adaptive font coverage unavailable: {e}"); }
    }

    private string? TranslateMessage(string original)
    {
        if (Environment.CurrentManagedThreadId != mainThread) return null;
        string plain = DynamicTranslations.Normalize(RichTextStyleRestorer.PlainText(original));
        string? target = StoryContext.Lookup("story", plain, words);
        if (string.IsNullOrEmpty(target))
        {
            if (StoryContext.Miss(target == "") is string message) Log.LogInfo(message);
            return null;
        }
        if (target == plain) return null;
        if (logged.Add("avg-typewriter")) Log.LogInfo("First UI match: avg-typewriter");
        return OfficialRichStyles.Restore(original, OfficialRichStyles.ResolveMacros(target), words.Exact);
    }

    private static void Ugui(Text __instance, ref string __0) => Apply(__instance, ref __0);
    private static void Tmp(TMP_Text __instance, ref string __0) => Apply(__instance, ref __0);
    private static void ShowUgui(Text __instance)
    {
        if (applying || __instance == null) return;
        string value = __instance.text;
        if (Apply(__instance, ref value, true))
        {
            applying = true;
            try { __instance.text = value; }
            finally { applying = false; }
        }
    }
    private static void ShowTmp(TMP_Text __instance)
    {
        if (applying || __instance == null) return;
        string value = __instance.text;
        if (Apply(__instance, ref value, true))
        {
            applying = true;
            try { __instance.text = value; }
            finally { applying = false; }
        }
    }

    private static bool Apply(Component component, ref string value, bool enabled = false, bool scan = false)
    {
        if (applying || Environment.CurrentManagedThreadId != instance.mainThread ||
            string.IsNullOrWhiteSpace(value) || value.Length > 32768 || value.Length <= 16 && RuntimeNumber.IsMatch(value))
            return false;
        applying = true;
        try
        {
            // A pooled label may receive its text before its owner has assigned
            // the field. Recheck the source after binding, never a global hit.
            int id = component.GetInstanceID();
            var cache = instance.rendered;
            string source = value;
            if (enabled && cache.TryGetValue(id, out var last) && last.Owner == component && last.Target == value)
                source = last.Source;
            string? role = ComponentFields.Role(component, out string? entity);
            if (scan && (role is "story" or "identity" || role?.StartsWith("avg-", StringComparison.Ordinal) == true))
                return false;
            string? target = instance.Resolve(component, source, role, entity);
            if (string.IsNullOrEmpty(target))
            {
                if (scan) instance.CountUnresolved(role, source);
                cache.Remove(id);
                if (value == source) return false;
                value = source;
                return true;
            }
            if (cache.Count >= 4096)
            {
                foreach (var item in cache)
                    if (item.Value.Owner == null) cache.Remove(item.Key);
                if (cache.Count >= 4096) cache.Clear();
            }
            cache[id] = (component, source, target);
            if (target == value) return false;
            value = target;
            return true;
        }
        catch (Exception e)
        {
            if (instance.logged.Add("error:" + e.GetType().Name)) instance.Log.LogWarning($"UI lookup failed: {e}");
            return false;
        }
        finally { applying = false; }
    }

    private string? Resolve(object component, string original, string? role, string? entity)
    {
        string plain = DynamicTranslations.Normalize(RichTextStyleRestorer.PlainText(original));
        if (plain.Length == 0 || plain is "EXP" or "LV" or "MAX") return null;
        if (role == "identity") return null;
        if (role is "play.summary" or "play.result")
            return PageText.Summary(pages, role, entity, plain, original);
        string? Hit(string kind, string target)
        {
            if (logged.Add(kind)) Log.LogInfo("First UI match: " + kind);
            if (target.Length == 0 || target == plain) return null;
            return OfficialRichStyles.Restore(original, OfficialRichStyles.ResolveMacros(DynamicTranslations.Display(target)),
                part => words.TryTranslate(part, out string fragment) ? fragment : null);
        }
        if (role != null)
        {
            bool story = role == "story" || role.StartsWith("avg-", StringComparison.Ordinal);
            string? scoped = story && pages.ContainsScope("avg.alias")
                ? StoryContext.Lookup(role, plain, words)
                : PageText.Context(pages, role, entity, plain) ?? PageText.Lookup(pages, role, plain);
            if (scoped != null) return Hit(role, scoped);
            if (role is "avg-replay" or "avg-choice" or "avg-replay-choice") role = "story";
        }
        string? textId = (component as Text)?.textId;
        if (!string.IsNullOrEmpty(textId))
        {
            string scope = "id:" + textId;
            string? keyed = pages.Lookup(scope, plain) ?? ContextTranslations.Lookup(scope, original);
            if (keyed != null) return Hit("textId", keyed);
        }
        if (role != "story" && role?.StartsWith("avg-", StringComparison.Ordinal) != true)
        {
            string? formatted = pages.Formats.Lookup(plain, textId);
            if (formatted != null) return Hit("entity-format", formatted);
            string? page = PageText.Page(pages, role, plain);
            if (page != null) return Hit(role!, page);
            if (role == null && PageText.UnboundMode(pages, plain) is string mode)
                return Hit("mode-phrase", mode);
            string? composed = PageText.Composed(pages, role, entity, plain);
            if (composed != null) return Hit("composed", composed);
        }
        if (role != null)
        {
            string? mapped = pages.Lookup(role, plain, entity);
            if (mapped != null) return Hit(role, mapped);
            if (pages.ContainsScope(role)) return null;
            string? typed = DynamicTranslations.Lookup(role, original) ?? ContextTranslations.Lookup(role, original);
            if (typed != null) return Hit(role, typed);
            if (ContextTranslations.IsAmbiguous(role, original)) return null;
            if (role == "operator-autochess")
            {
                if (ContextTranslations.IsAmbiguous("operator", original)) return null;
                string? name = ContextTranslations.Lookup("operator", original);
                if (name != null) return Hit(role, name);
            }
        }
        string? contextual = ComponentContext.Lookup(component, original, true)
            ?? ComponentContext.Lookup(component, original, false);
        if (contextual != null) return Hit("context", contextual);
        if (role == null || role.StartsWith("page:", StringComparison.Ordinal))
        {
            string? phrase = PageText.Literal(pages, plain);
            if (phrase != null) return Hit("ui-phrase", phrase);
        }
        if (plain.Contains('\n')) plain = WhitespaceAroundLineBreak.Replace(plain, "\n");
        if (words.TryTranslate(plain, out string whole)) return Hit("dictionary", whole);
        if (role != "story" && role?.StartsWith("avg-", StringComparison.Ordinal) != true &&
            words.Display.Find(plain) is { Length: > 0 } display) return Hit("display", display);
        if (TryTranslateSargonAgreement(plain, out string special)) return Hit("agreement", special);
        if (plain.Contains('\n') && TryTranslateLines(words, plain, out string lines)) return Hit("lines", lines);
        return null;
    }

    private void StartConsoleAutoHide()
    {
        if (!OperatingSystem.IsWindows() || GetConsoleWindow() == IntPtr.Zero)
        {
            return;
        }

        Thread worker = new(HideConsoleAfterGameWindowAppears)
        {
            IsBackground = true,
            Name = "ArknightsLocalization.ConsoleAutoHide",
        };
        worker.Start();
    }

    private void HideConsoleAfterGameWindowAppears()
    {
        try
        {
            IntPtr consoleWindow = GetConsoleWindow();
            if (consoleWindow == IntPtr.Zero)
            {
                return;
            }

            uint processId = unchecked((uint)Process.GetCurrentProcess().Id);
            int attempts = ConsoleHideTimeoutMilliseconds / ConsoleHidePollMilliseconds;
            for (int attempt = 0; attempt < attempts; attempt++)
            {
                if (HasVisibleGameWindow(processId, consoleWindow))
                {
                    ShowWindowAsync(consoleWindow, ShowWindowHide);
                    Log.LogInfo("Game window detected; BepInEx console moved to the background.");
                    return;
                }
                Thread.Sleep(ConsoleHidePollMilliseconds);
            }
            Log.LogWarning("Timed out waiting for the game window; leaving the BepInEx console visible.");
        }
        catch (Exception exception)
        {
            // Console presentation is cosmetic. Never let it affect the
            // translation callback or game startup when Windows APIs fail.
            Log.LogWarning($"Could not auto-hide the BepInEx console: {exception.Message}");
        }
    }

    private static bool HasVisibleGameWindow(uint processId, IntPtr consoleWindow)
    {
        bool found = false;
        EnumWindows(
            (window, _) =>
            {
                if (window == consoleWindow
                    || !IsWindowVisible(window)
                    || GetWindow(window, GetWindowOwner) != IntPtr.Zero)
                {
                    return true;
                }

                GetWindowThreadProcessId(window, out uint windowProcessId);
                if (windowProcessId != processId)
                {
                    return true;
                }

                found = true;
                return false;
            },
            IntPtr.Zero);
        return found;
    }

    private delegate bool EnumWindowsCallback(IntPtr window, IntPtr parameter);

    [DllImport("kernel32.dll")]
    private static extern IntPtr GetConsoleWindow();

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool EnumWindows(EnumWindowsCallback callback, IntPtr parameter);

    [DllImport("user32.dll")]
    private static extern IntPtr GetWindow(IntPtr window, uint command);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool IsWindowVisible(IntPtr window);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr window, out uint processId);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool ShowWindowAsync(IntPtr window, int command);

    private static bool TryTranslateSargonAgreement(string text, out string translation)
    {
        const string japanesePrefix = "【サルゴン】所属者のスキル発動時、";
        const string japaneseDurationSuffix = "秒間全ての【サルゴン】所属者の攻撃速度+12";
        const string japaneseEffectMarker =
            "<戦場に異なる【サルゴン】所属者を6名配置>上述の効果持続中、" +
            "全ての【サルゴン】所属者の攻撃力+12%（最大+300%）";

        const string englishPrefix =
            "When any [Sargon] Operator activates a skill, all [Sargon] Operators " +
            "+12 ASPD (up to +300), lasting for ";
        const string englishDurationSuffix = " seconds (affected by no. of stacks)";
        const string englishEffectMarker =
            "Skill activations will also cause all [Sargon] Operators to gain " +
            "+12% ATK (up to +300%)";

        string duration;
        bool includesStrategy;
        if (text.StartsWith(japanesePrefix, StringComparison.Ordinal)
            && text.Contains(japaneseEffectMarker, StringComparison.Ordinal)
            && TryExtractDuration(
                text,
                japanesePrefix.Length,
                japaneseDurationSuffix,
                out duration))
        {
            includesStrategy = text.Contains("戦術【ナラントゥヤ】", StringComparison.Ordinal);
        }
        else if (text.StartsWith(englishPrefix, StringComparison.Ordinal)
            && text.Contains("<With 6 different [Sargon] Operators on ", StringComparison.Ordinal)
            && text.Contains(englishEffectMarker, StringComparison.Ordinal)
            && TryExtractDuration(
                text,
                englishPrefix.Length,
                englishDurationSuffix,
                out duration))
        {
            includesStrategy = text.Contains(
                "When using Narantuya's Strategy",
                StringComparison.Ordinal);
        }
        else
        {
            translation = string.Empty;
            return false;
        }

        translation =
            "【萨尔贡】干员开启技能时，所有【萨尔贡】干员攻击速度+12（至多+300），持续" +
            duration +
            "秒（受层数影响）\n" +
            "<在场6名不同【萨尔贡】干员>开启技能还会使所有【萨尔贡】干员攻击力+12%（至多+300%）";
        if (includesStrategy)
        {
            translation +=
                "\n选择策略【娜仁图亚】时，<在场6名不同【萨尔贡】干员>的效果会有所改变";
        }
        return true;
    }

    private static bool TryExtractDuration(
        string text,
        int startIndex,
        string suffix,
        out string duration)
    {
        int endIndex = text.IndexOf(suffix, startIndex, StringComparison.Ordinal);
        if (endIndex <= startIndex)
        {
            duration = string.Empty;
            return false;
        }

        duration = text.Substring(startIndex, endIndex - startIndex).Trim();
        if (!RuntimeNumber.IsMatch(duration))
        {
            duration = string.Empty;
            return false;
        }
        return true;
    }

    private static bool TryTranslateLines(OfflineDictionary current, string text, out string translation)
    {
        string[] lines = text.Split('\n');
        if (lines.Length < 2)
        {
            translation = string.Empty;
            return false;
        }

        bool translatedAny = false;
        StringBuilder builder = new(text.Length);
        for (int index = 0; index < lines.Length; index++)
        {
            if (index > 0)
            {
                builder.Append('\n');
            }

            string line = lines[index].Trim();
            if (line.Length == 0)
            {
                continue;
            }
            if (line is "EXP" or "LV" or "MAX")
            {
                builder.Append(line);
                continue;
            }
            if (!current.TryTranslate(line, out string translatedLine)
                || string.IsNullOrWhiteSpace(translatedLine))
            {
                translation = string.Empty;
                return false;
            }
            builder.Append(translatedLine);
            translatedAny = true;
        }
        translation = builder.ToString();
        return translatedAny;
    }
}
