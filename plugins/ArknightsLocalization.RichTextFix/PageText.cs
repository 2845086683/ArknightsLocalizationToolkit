using System;
using System.Text.RegularExpressions;

namespace ArknightsLocalization.RichTextFix;

internal static class PageText
{
    private static readonly Regex Space = new(@"\s+");
    private static readonly Regex Progress = new(
        @"\s*[（(]\s*[0-9０-９]+\s*[/／]\s*[0-9０-９]+\s*[）)]\s*\z");
    private static readonly Regex Attribute = new(
        @"(?m)^(?<space>[ \t]*)(?<label>[^<\r\n+−\-＋]{1,24}?)(?=\s*[+＋−-]\s*[0-9０-９])");
    private static readonly Regex Dashes = new(@"[‐‑‒–—−－]");
    private static readonly Regex Condition = new(@"^(Unlock Conditions|解放条件)\s*[-:：]\s*");
    private static readonly Regex Bonus = new(@"[+＋−-]\s*[0-9０-９]+(?:[.,][0-9０-９]+)?[%％]?");
    private static readonly Regex HasNumber = new(@"[0-9]");
    private static readonly Regex BundleLine = new(
        @"\A(?<lead>[ \t]*[·•・]?[ \t]*)(?<name>[^<>{}\r\n]{1,128}?)(?<qty>[ \t]*[xX×ｘ][ \t]*[0-9０-９][0-9０-９,，]{0,15}[ \t]*)\z");
    private static readonly string[] RogueScopes = {
        "ui.rogue", "rogue.items.name", "rogue.items.description", "rogue.items.shortUsage",
        "rogue.items.unlockCondDesc", "rogue.choices.title", "rogue.choices.description",
        "rogue.choices.lockedCoverDesc", "rogue.choiceScenes.title", "rogue.choiceScenes.description",
        "rogue.stages.name", "rogue.stages.description", "rogue.stages.eliteDesc",
        "rogue.recruitGrps.name", "rogue.recruitGrps.desc", "rogue.recruitGrps.unlockDesc",
        "rogue.endings.name", "rogue.endings.desc", "rogue.monthSquad.teamName", "rogue.monthSquad.teamDes"
    };
    private static string Canonical(string text) => Dashes.Replace(Space.Replace(text.Trim(), " "), "-");

    // Only whole UI labels participate. Do not normalize story lines, player
    // names or the actual string used for rendering and rich-text placement.
    internal static string DisplayKey(string text) => Canonical(text.Replace('\u2019', '\'').Replace('\u2018', '\'')
        .Replace("\u200b", "").Replace("\u00ad", "").Replace("\ufeff", ""));

    private static string? Bundle(PageCatalog pages, string text)
    {
        string[] lines = text.Split('\n');
        bool changed = false;
        for (int i = 0; i < lines.Length; i++)
        {
            Match m = BundleLine.Match(lines[i]);
            if (!m.Success) continue;
            string? item = pages.Lookup("ui.item", m.Groups["name"].Value);
            if (string.IsNullOrEmpty(item)) continue;
            lines[i] = m.Groups["lead"].Value + item + m.Groups["qty"].Value;
            changed = true;
        }
        return changed ? string.Join("\n", lines) : null;
    }

    private static string? Rogue(PageCatalog pages, string text)
    {
        string? result = pages.ItemText("rogue.items.usage", text);
        if (result != null && text.Length >= 35) return result;
        foreach (string scope in RogueScopes)
        {
            string? value = pages.ItemText(scope, text);
            if (value == null) continue;
            if (result != null && result != value) return "";
            result = value;
        }
        return result;
    }

    internal static string? Literal(PageCatalog pages, string text)
    {
        if (text.Length is < 12 or > 8192) return null;
        // Loading and skip panels may receive text before they are parented.
        // Only complete, distinctive sentences are eligible without an owner.
        if (text.Length >= 24)
        {
            string key = EventKey(text);
            string? value1 = pages.Lookup("loading.tip", key);
            string? value2 = pages.Lookup("brief.body", key);
            if (value1 != null && value2 != null && value1 != value2) return "";
            if (value1 != null || value2 != null) return value1 ?? value2;
        }
        string? value = pages.Lookup("ui.literal", Canonical(text));
        return string.IsNullOrEmpty(value) ? null : value;
    }

    private static string EventKey(string text) => DisplayKey(text.Replace("{@nbs}", " "));

    internal static string? UnboundMode(PageCatalog pages, string plain)
    {
        // Pooled cards can receive their text before being parented. Only a
        // complete, unique sentence is safe while the owner is unavailable.
        if (plain.Length is < 24 or > 8192) return null;
        var progress = Progress.Match(plain);
        string key = EventKey(progress.Success ? plain[..progress.Index] : plain);
        if (key.Length < 24) return null;
        string? rogue = pages.Lookup("play.rogue", key);
        string? sandbox = pages.Lookup("play.sandbox", key);
        if (rogue != null && sandbox != null && rogue != sandbox) return null;
        string? target = rogue ?? sandbox;
        return string.IsNullOrEmpty(target) ? null : target + progress.Value;
    }

    private static readonly Regex SummaryEn = new(
        @"\AYou,\s*Dr\.\s*(.+?) used the (.+?) and spent (\d+) hrs? (\d+) min (\d+) sec on (.+)\z");
    private static readonly Regex SummaryJp = new(
        @"\ADr\.\s*(.+?)、あなたは(.+?)\s*を駆使し\s*(\d+)時間(\d+)分(\d+)秒\s*の探索時間をかけて(.+)に\z");
    private static readonly Regex EndingEn = new(
        @"\A(Ended your journey at|Witnessed)(?: the)? (.+?)(?: on (.+))?\z");
    private static readonly Regex EndingJp = new(
        @"\A(?:難易度(.+?)の)?(.+?)(にて力尽きた|を見届けた)\z");
    private static readonly Regex Color = new(@"<color=#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?>");

    // Only called for the two final statistics labels. The name and timestamp
    // are verbatim user/session values, never keys in the translation index.
    internal static string? Summary(PageCatalog pages, string role, string? topic, string plain, string original)
    {
        if (plain.Length > 512) return null;
        bool jp = pages.Locale == "jp";
        var colors = Color.Matches(original);
        string Mark(int i, string text) => i >= colors.Count ? text : colors[i].Value + text + "</color>";
        string Label(string scope, string value)
        {
            string? label = pages.Lookup(scope, EventKey(value), topic);
            return string.IsNullOrEmpty(label) ? value : label;
        }
        if (role == "play.summary")
        {
            Match basic = (jp ? SummaryJp : SummaryEn).Match(plain);
            if (!basic.Success) return null;
            string Part(int n) => basic.Groups[n].Value;
            string time = Part(3) + "时" + Part(4) + "分" + Part(5) + "秒";
            return "您 " + Mark(0, "Dr." + Part(1)) + " 使用 " + Mark(1, Label("play.band", Part(2)))
                + " 历时 " + Mark(2, time) + " 于 " + Mark(3, Part(6));
        }
        Match result = (jp ? EndingJp : EndingEn).Match(plain);
        if (!result.Success) return null;
        bool failed = jp ? result.Groups[3].Value == "にて力尽きた" : result.Groups[1].Value.StartsWith("Ended", StringComparison.Ordinal);
        string difficulty = result.Groups[jp ? 1 : 3].Value;
        string where = Label(failed ? "play.zone" : "play.ending", result.Groups[2].Value);
        string prefix = failed ? "驻足在 " : "见证了 ";
        if (difficulty.Length == 0) return prefix + Mark(0, where);
        return prefix + Mark(jp ? 0 : 1, Label("play.difficulty", difficulty)) + "级难度的" + Mark(jp ? 1 : 0, where);
    }

    private static string? Mode(PageCatalog pages, string role, string? entity, string plain)
    {
        bool sandbox = role is "page:sandbox" or "play.sandbox" || role.StartsWith("sb1.", StringComparison.Ordinal)
            || role.StartsWith("sb2.", StringComparison.Ordinal);
        if (!sandbox && role != "page:rogue" && !role.StartsWith("rogue.", StringComparison.Ordinal)
            && !role.StartsWith("play.", StringComparison.Ordinal)) return null;
        string scope = sandbox ? "play.sandbox" : "play.rogue";
        if (!pages.ContainsScope(scope)) return null;
        string? topic = sandbox ? (role.StartsWith("sb1.", StringComparison.Ordinal) ? "sandbox_1"
            : role.StartsWith("sb2.", StringComparison.Ordinal) ? "sandbox_2" : entity ?? "sandbox_2") : entity;
        if (topic != null && topic.StartsWith("rogue_", StringComparison.Ordinal))
        {
            int sep = topic.IndexOf('_', 6);
            if (sep > 0) topic = topic[..sep];
        }
        string key = EventKey(plain);
        if (role is "play.init" or "play.shop")
        {
            string? heading = pages.Lookup(role, key, topic);
            if (heading != null) return heading;
        }
        if (sandbox && key == "Mission Information") return "任务信息";
        string? text = pages.Lookup(scope, key, topic);
        if (!string.IsNullOrEmpty(text)) return text;
        string? ui = pages.Lookup(sandbox ? "play.sandbox.ui" : "play.rogue.ui", key);
        if (!string.IsNullOrEmpty(ui)) return ui;
        var progress = Progress.Match(plain);
        if (progress.Success)
        {
            string? body = pages.Lookup(scope, EventKey(plain[..progress.Index]), topic);
            if (!string.IsNullOrEmpty(body)) return body + progress.Value;
        }
        return null;
    }

    private static string? BriefHeading(PageCatalog pages, string role, string text)
    {
        string key = EventKey(text);
        string scope = role == "brief-chapter" ? "brief.chapter" : "brief.title";
        string? direct = pages.Lookup(scope, key);
        if (direct != null) return direct;
        // The client may wrap just the event name in localized quotation marks.
        if (key.Length > 2 && (key[0], key[^1]) is ('\'', '\'') or ('"', '"') or ('「', '」')
            or ('『', '』') or ('“', '”') or ('《', '》'))
        {
            string? title = pages.Lookup("brief.chapter", key[1..^1].Trim());
            if (title != null) return title.Length == 0 ? "" : "「" + title + "」";
        }
        return pages.Lookup(role == "brief-chapter" ? "brief.title" : "brief.chapter", key);
    }

    private static string? Crisis(PageCatalog pages, string text)
    {
        if (text.Length > 2048) return null;
        string key = EventKey(text);
        string? exact = pages.Lookup("event.crisis", key);
        if (exact != null) return exact;
        string? result = pages.Lookup("crisis.live", key);
        if (result == null) return null;
        // Restore the actual minus glyph before reapplying the original color span.
        if (result.Contains('-') && Dashes.Match(text) is { Success: true } dash)
            result = result.Replace("-", dash.Value);
        return result;
    }

    // A line can contain multiple live bonuses. Translate only when every
    // segment belongs to the same token vocabulary. Preserve spacing/signs.
    private static string? Bonuses(PageCatalog pages, string text, string? topic)
    {
        int start = 0;
        var output = new System.Text.StringBuilder();
        foreach (Match value in Bonus.Matches(text))
        {
            string raw = text[start..value.Index];
            string? token = pages.Lookup("ui.buff", Canonical(raw), topic);
            if (string.IsNullOrEmpty(token)) return token;
            output.Append(raw.AsSpan(0, raw.Length - raw.TrimStart().Length)).Append(token)
                  .Append(raw.AsSpan(raw.TrimEnd().Length)).Append(value.Value);
            start = value.Index + value.Length;
        }
        return start == text.Length ? output.ToString() : null;
    }

    internal static string? Composed(PageCatalog pages, string? role, string? entity, string plain)
    {
        if (plain.Length > 2048) return null;
        if (plain.Contains('<') && plain.Contains('>'))
        {
            string? grade = pages.Lookup("ui.rogueGrade", Canonical(plain));
            if (grade != null) return grade;
        }
        if (plain.Length >= 35 && role is null or "page:rogue")
        {
            string? usage = pages.ItemText("rogue.items.usage", plain);
            if (usage != null) return usage;
        }
        if (plain.Contains('×') || plain.Contains('x') || plain.Contains('X') || plain.Contains('ｘ'))
        {
            string? bundle = Bundle(pages, plain);
            if (bundle != null) return bundle;
        }
        if (role is null or "page:shop" or "shop-contents")
        {
            string? count = pages.Lookup("id:SHOP_CURRENT_COUNT", plain)
                ?? pages.Lookup("id:SHOP_REMAIN_COUNT", plain) ?? pages.Lookup("id:SHOP_REMAIN_UNLIMIT", plain);
            if (count != null) return count;
        }
        var progress = Progress.Match(plain);
        if (progress.Success || role == "ui.condition" || role == "rogue.monthSquad.taskDes")
        {
            string body = Canonical(progress.Success ? plain[..progress.Index] : plain);
            string? text = role == "rogue.monthSquad.taskDes" ? pages.Lookup(role, body) : null;
            text ??= pages.Lookup("ui.condition", Condition.Replace(body, "$1 - "), entity);
            if (progress.Success)
                text ??= pages.Lookup("ui.progress", body);
            if (text != null) return text.Length == 0 ? "" : text + progress.Value;
        }
        if (role?.StartsWith("buff:", StringComparison.Ordinal) == true)
        {
            string topic = role[5..];
            string? value = pages.Lookup("ui.buff", Canonical(plain), topic) ?? Bonuses(pages, plain, topic);
            if (value != null) return value;
        }
        else if (plain.Contains('+') || plain.Contains('＋'))
        {
            string? value = Bonuses(pages, plain, null);
            if (value != null) return value;
        }
        return HasNumber.IsMatch(plain) ? pages.Numeric(Canonical(plain)) : null;
    }

    internal static string? Context(PageCatalog pages, string role, string? entity, string plain)
    {
        switch (role)
        {
            case "brief-chapter":
            case "brief-title":
                return BriefHeading(pages, role, plain);
            case "brief-tag":
                return pages.Lookup("brief.tag", EventKey(plain));
            case "brief-body":
                return pages.Lookup("brief.body", EventKey(plain), entity);
            case "loading-tip":
                return pages.Lookup("loading.tip", EventKey(plain));
            case "stage-name":
            case "stage-description":
                return pages.Lookup(role == "stage-name" ? "stage.name" : "stage.description", EventKey(plain), entity)
                    ?? pages.Lookup("event.activity", EventKey(plain));
            case "stage-label":
            case "page:stage":
                return pages.Lookup("stage.label", EventKey(plain));
            case "page:crisis":
                return Crisis(pages, plain);
        }
        if (role.StartsWith("base:", StringComparison.Ordinal))
            return pages.Lookup("base.room", plain, role[5..]);
        if (role == "page:base" && (plain.Equals("on", StringComparison.OrdinalIgnoreCase)
            || plain.Equals("off", StringComparison.OrdinalIgnoreCase))) return "";
        if (role == "building-unlock") return pages.Lookup("base.unlock", plain);
        if (role is "building-skill" or "building-description")
        {
            string scope = role == "building-skill" ? "base.skill" : "base.desc";
            return (entity == null ? null : pages.ItemText(scope + "#" + entity, plain))
                ?? pages.ItemText(scope, plain);
        }
        if (!string.IsNullOrEmpty(entity) && role.StartsWith("rogue.items.", StringComparison.Ordinal))
        {
            // Node effect IDs can be independent of the season (node_effect_*).
            int end = entity.StartsWith("rogue_", StringComparison.Ordinal) ? entity.IndexOf('_', 6) : -1;
            string topic = end < 0 ? entity : entity[..end];
            // A normalized topic variant or the full description must never
            // hide an exact match in the requested short/long field.
            string? Match(string key) => pages.Lookup(key + "#" + entity, plain)
                ?? (end < 0 ? null : pages.Lookup(key + "#" + topic, plain))
                ?? pages.Lookup(key, plain)
                ?? pages.ItemText(key + "#" + entity, plain)
                ?? (end < 0 ? null : pages.ItemText(key + "#" + topic, plain))
                ?? pages.ItemText(key, plain);
            string? item = Match(role) ?? (role is "rogue.items.description" or "rogue.items.shortUsage"
                ? Match("rogue.items.usage") : null);
            if (!string.IsNullOrEmpty(item)) return item;
            return Mode(pages, role, entity, plain) ?? item;
        }
        if (role.StartsWith("sb1.", StringComparison.Ordinal) || role.StartsWith("sb2.", StringComparison.Ordinal)
            || role.StartsWith("rogue.", StringComparison.Ordinal))
        {
            string? typed = pages.Lookup(role, plain, entity);
            if (!string.IsNullOrEmpty(typed)) return typed;
        }
        return Mode(pages, role, entity, plain);
    }

    internal static string? Lookup(PageCatalog pages, string role, string plain)
    {
        if (role.StartsWith("rogue.items.", StringComparison.Ordinal))
        {
            string? exact = pages.ItemText(role, plain);
            if (exact != null) return exact;
            if (role is "rogue.items.description" or "rogue.items.usage" or "rogue.items.shortUsage")
                return pages.ItemText("rogue.items.usage", plain) ?? pages.ItemText("rogue.items.description", plain);
        }
        switch (role)
        {
            case "shop-name":
                return pages.Lookup("ui.item", plain);
            case "shop-skin":
                return pages.Lookup("ui.skin", plain);
            case "shop-tokens":
                return pages.Lookup("ui.exchangeTokens", plain);
            case "shop-owned":
                return pages.Lookup("id:SHOP_CURRENT_COUNT", plain);
            case "shop-stock":
                return pages.Lookup("id:SHOP_AVAIL_COUNT", plain) ?? pages.Lookup("id:SHOP_AVAIL_UNLIMIT", plain)
                    ?? pages.Lookup("id:SHOP_FURN_AVAIL_COUNT", plain);
            case "shop-remain":
                return pages.Lookup("id:SHOP_REMAIN_COUNT", plain) ?? pages.Lookup("id:SHOP_REMAIN_UNLIMIT", plain);
            case "detail:profile":
            case "detail:profileTitle":
            case "detail:voiceLine":
            case "detail:moduleText":
                return pages.Lookup("ui." + role[7..], Canonical(plain));
            case "operator-character":
                return pages.Lookup("ui.op", plain);
            case "toast":
                return pages.Lookup("ui.toast", Space.Replace(plain, " ").Replace('–', '-').Replace('‑', '-'));
            case "skill-tag":
                return pages.Lookup("ui.skill", Space.Replace(plain, " "));
            case "drop-stage":
            case "recent-stage":
                string stage = Space.Replace(plain, " ").Replace('–', '-').Replace('‑', '-');
                return (role == "drop-stage" ? pages.Lookup("ui.drop", stage) : null)
                    ?? pages.Lookup("ui.stage", stage);
            case "module-confirm":
                return pages.Lookup("ui.confirm", Space.Replace(plain, " ")) ?? pages.Lookup("ui.module", plain);
            case "module-mission":
                Match progress = Progress.Match(plain);
                string body = progress.Success ? plain[..progress.Index] : plain;
                string? mission = pages.Lookup("ui.mission", body) ?? pages.Lookup("ui.mission", Space.Replace(body, " "));
                return string.IsNullOrEmpty(mission) ? mission : mission + progress.Value;
            case "module-info":
                string attributes = Attribute.Replace(plain, match =>
                {
                    string? label = pages.Lookup("ui.attribute", match.Groups["label"].Value);
                    return string.IsNullOrEmpty(label) ? match.Value : match.Groups["space"].Value + label;
                });
                return attributes == plain ? null : attributes;
            case "operator-tag":
                string? tags = pages.Lookup("ui.tags", Space.Replace(plain, " "));
                if (string.IsNullOrEmpty(tags)) return tags ?? pages.Lookup("ui.tag", plain);
                string[] translated = tags.Split(' ');
                string[] slots = Space.Split(plain);
                if (slots.Length != translated.Length) return tags;
                int index = 0;
                return Regex.Replace(plain, @"\S+", _ => translated[index++]);
            default:
                return null;
        }
    }

    // Page evidence ranks below direct field references and explicit text IDs.
    internal static string? Page(PageCatalog pages, string? role, string text) => role switch
    {
        "page:activity" when text.Length >= 3 => pages.Lookup("event.activity", EventKey(text)),
        "page:shop" or "shop-contents" => pages.Lookup("ui.shop", Canonical(text))
            ?? pages.Lookup("ui.item", text) ?? pages.Lookup("ui.skin", text),
        "page:rogue" => Rogue(pages, text),
        "page:base" => pages.Lookup("base.unlock", text) ?? pages.Lookup("base.ui", text)
            ?? pages.Lookup("base.skill", text) ?? pages.Lookup("base.desc", text),
        _ => null
    };
}
