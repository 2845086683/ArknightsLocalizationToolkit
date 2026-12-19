using System;
using System.Collections.Generic;
using HarmonyLib;
using Il2CppInterop.Runtime.InteropTypes;
using UnityEngine;

namespace ArknightsLocalization.RichTextFix;

// Record the actual data key before the view writes any labels. Store keys on
// the individual view so two previews and a recycled list can coexist.
internal static class DisplayEntities
{
    private static readonly Dictionary<int, (Component Owner, string Id)> views = new();
    private static Action<string> warn = null!;
    private static bool reported;
    private static string? initTopic;

    internal static void Install(Harmony harmony, Action<string> warning)
    {
        warn = warning;
        void Bind(string name, string method, string hook)
        {
            try
            {
                Type? type = Type.GetType("Torappu." + name + ", Assembly-CSharp", true);
                var original = AccessTools.Method(type, method) ?? throw new MissingMethodException();
                harmony.Patch(original, prefix: new HarmonyMethod(typeof(DisplayEntities), hook));
            }
            catch (Exception ex) { warn($"Entity binding unavailable: {name}.{method} {ex.GetType().Name}"); }
        }
        Bind("Building.UI.BuildingBuffDescView", "Render", nameof(Buff));
        Bind("UI.Stage.StagePreviewInfoBasicPanel", "RefreshView", nameof(Stage));
        Bind("UI.Stage.StageButtonOnMap", "RenderStage", nameof(Stage));
        const string relic = "UI.ActArchive.ArchiveRelicListDataBinder";
        Bind(relic, "_RenderDetail", nameof(Selection));
        Bind(relic, "_RenderNormalDetail", nameof(Relic));
        Bind(relic, "_RenderDifficultyDetail", nameof(Relic));
        Bind("UI.ActArchive.ArchiveCopperInfoView", "Render", nameof(Item));
        Bind("UI.ActArchive.ArchiveTrapListItemView", "Render", nameof(Trap));
        Bind("UI.ActArchive.ArchiveScrapInfoView", "_RenderUnlockedBody", nameof(Scrap));
        Bind("UI.Roguelike.RoguelikeShopDetailView", "_RenderItemInfo", nameof(Item));
        Bind("UI.Roguelike.RoguelikeRewardSelectItem", "RenderCard", nameof(Card));
        Bind("UI.Roguelike.RoguelikeRewardRelicSelectView", "Render", nameof(Topic));
        Bind("UI.Roguelike.RoguelikeRewardRelicView", "Render", nameof(Topic));
        Bind("UI.Roguelike.Init.RoguelikeInitModel", "Load", nameof(Init));
    }

    private static void Init(object? __0)
    {
        initTopic = null;
        try
        {
            if (__0?.GetType().GetProperty("topicId")?.GetValue(__0) is string id
                && id.StartsWith("rogue_", StringComparison.Ordinal) && id.Length <= 16) initTopic = id;
        }
        catch (Exception e)
        {
            if (!reported) warn("Init topic unavailable: " + e.GetType().Name);
            reported = true;
        }
    }

    private static void Buff(object __instance, object __0) => Remember(__instance, __0, "buffId");
    private static void Stage(object __instance, object __1) => Remember(__instance, __1, "id");
    private static void Relic(object __instance, object __0) => Remember(__instance, __0, "relicId");
    private static void Selection(object __instance, object __0) => Remember(__instance, __0, "selectedItemId");
    private static void Item(object __instance, object __0) => Remember(__instance, __0, "itemId");
    private static void Trap(object __instance, object __0) => Remember(__instance, __0, "trapId");
    private static void Scrap(object __instance, object __0) => Remember(__instance, __0, "scrapId");
    private static void Card(object __instance, object __0) => Remember(__instance, __0, "itemData.id");
    private static void Topic(object __instance, string __1) => Remember(__instance, __1, null);

    private static void Remember(object instance, object? record, string? property)
    {
        try
        {
            var view = (instance as Il2CppObjectBase)?.TryCast<Component>();
            if (view == null) return;
            int key = view.GetInstanceID();
            views.Remove(key);
            if (property != null)
                foreach (var part in property.Split('.'))
                    record = record?.GetType().GetProperty(part)?.GetValue(record);
            if (record is not string id || id.Length is 0 or > 160) return;
            if (views.Count >= 512)
            {
                foreach (var entry in views)
                    if (entry.Value.Owner == null) views.Remove(entry.Key);
                if (views.Count >= 512) views.Clear();
            }
            views[key] = (view, id);
        }
        catch (Exception ex)
        {
            if (!reported) warn("Entity lookup failed: " + ex.GetType().Name);
            reported = true;
        }
    }

    internal static string? Current(MonoBehaviour view)
    {
        if (views.TryGetValue(view.GetInstanceID(), out var current) && current.Owner == view)
            return current.Id;
        var type = view.GetIl2CppType();
        const Il2CppSystem.Reflection.BindingFlags flags = (Il2CppSystem.Reflection.BindingFlags)54;
        if (type.Name == "BuildingBuffDescView")
        {
            var value = type.GetField("m_buffCache", flags)?.GetValue(view);
            return value?.GetIl2CppType().GetField("buffId", flags)?.GetValue(value)?.ToString();
        }
        string? field = type.Name switch
        {
            "RoguelikeMenuTrapWindow" or "RoguelikeMenuRelicItemView" => "m_cachedItemId",
            "RoguelikeSacrificeSelectedView" => "m_cachedSelectedItemId",
            "RoguelikeChoiceItemView" or "RoguelikeChoiceView" => "m_topicId",
            "StagePreviewInfoBasicPanel" => "m_selectedStageIdCache",
            _ => null
        };
        if (field != null) return type.GetField(field, flags)?.GetValue(view)?.ToString();
        if (type.FullName.StartsWith("Torappu.UI.Roguelike.Init.", StringComparison.Ordinal)) return initTopic;
        if (type.Name == "ArchiveCopperInfoView") return "rogue_5";
        if (type.Name == "ArchiveFragmentInfoView") return "rogue_4";
        if (type.Name == "ArchiveCapsuleListDataBinder") return "rogue_1";
        int section = type.FullName.IndexOf(".RL0", StringComparison.Ordinal);
        if (section >= 0 && type.FullName.Length > section + 5 && type.FullName[section + 5] == '.'
            && char.IsDigit(type.FullName[section + 4])) return "rogue_" + type.FullName[section + 4];
        return null;
    }
}
