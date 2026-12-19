using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json;
using Il2CppInterop.Runtime.InteropTypes;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using UnityEngine;

namespace ArknightsLocalization.RichTextFix;

// Fields are explicitly reviewed against both clients' native metadata. A
// field must point to this exact text object; proximity to a page is not enough.
internal static class ComponentFields
{
    private static readonly Dictionary<string, Dictionary<string, string>> roles = Load();
    private static readonly Dictionary<string, List<(Il2CppSystem.Reflection.FieldInfo Field, string Role)>> bindings = new();
    private static Dictionary<string, Dictionary<string, string>> Load()
    {
        using Stream stream = typeof(ComponentFields).Assembly.GetManifestResourceStream("ArknightsLocalization.ComponentFields")!;
        return JsonSerializer.Deserialize<Dictionary<string, Dictionary<string, string>>>(stream)!;
    }

    private static string? Entity(MonoBehaviour owner, string role)
    {
        if (role.StartsWith("brief-", StringComparison.Ordinal)) return StoryContext.Chapter;
        if (role is "stage-name" or "stage-description") return DisplayEntities.Current(owner);
        if (role is "building-skill" or "building-description" || role.StartsWith("rogue.", StringComparison.Ordinal)
            || role.StartsWith("play.", StringComparison.Ordinal))
            return DisplayEntities.Current(owner);
        string? field = role switch
        {
            "ui.condition" => owner.GetIl2CppType().Name == "HomeBackgroundChangeView" ? "m_cachedBgId" : "m_cachedTmId",
            "home.tmName" or "home.tmDes" => owner.GetIl2CppType().Name == "HomeThemeItemView" ? "m_cachedId" : "m_cachedTmId",
            "sb2.taskData.taskDesc" or "sb2.taskData.taskTypeDesc" => "m_cachedTaskId",
            "sb2.questData.questTitle" or "sb2.questData.questDesc" or "sb2.questData.questTargetDesc" => "m_cachedQuestId",
            "sb2.items.itemName" or "sb2.items.itemDesc" => "m_cachedItemId",
            _ => null
        };
        if (field == null) return null;
        var info = owner.GetIl2CppType().GetField(field, (Il2CppSystem.Reflection.BindingFlags)54);
        return info?.FieldType.FullName == "System.String" ? info.GetValue(owner)?.ToString() : null;
    }

    internal static string? Role(object component, out string? entity)
    {
        entity = null;
        if (component is not Il2CppObjectBase obj) return null;
        Component? text = obj.TryCast<Component>();
        if (text == null) return null;
        string? page = null;
        for (Transform? parent = text.transform; parent != null; parent = parent.parent)
        foreach (MonoBehaviour owner in parent.GetComponents<MonoBehaviour>())
        {
            if (owner == null) continue;
            var ownerType = owner.GetIl2CppType();
            if (ownerType.FullName is "UnityEngine.UI.InputField" or "TMPro.TMP_InputField" ||
                ownerType.Name.EndsWith("InputField", StringComparison.Ordinal)) return "identity";
            if (page == null && ownerType.FullName.StartsWith("Torappu.UI.Shop.", StringComparison.Ordinal))
                page = "page:shop";
            if (page == null && ownerType.FullName.StartsWith("Torappu.Building.", StringComparison.Ordinal))
                page = "page:base";
            if (page == null && ownerType.FullName.StartsWith("Torappu.UI.CrisisV2.", StringComparison.Ordinal))
                page = "page:crisis";
            if (page == null && ownerType.Name == "StagePreviewInfoBasicPanel")
                page = "page:stage";
            if (page == null && (ownerType.FullName.StartsWith("Torappu.Activity.", StringComparison.Ordinal)
                || ownerType.FullName.StartsWith("Torappu.UI.Activity.", StringComparison.Ordinal)))
                page = "page:activity";
            if (page == null && (ownerType.FullName.StartsWith("Torappu.UI.Roguelike.", StringComparison.Ordinal) ||
                ownerType.FullName.StartsWith("Torappu.UI.ActArchive.ArchiveRelic", StringComparison.Ordinal) ||
                ownerType.FullName.StartsWith("Torappu.UI.ActArchive.ArchiveCopper", StringComparison.Ordinal) ||
                ownerType.FullName.StartsWith("Torappu.UI.RoguelikeTopic.", StringComparison.Ordinal)))
            {
                page = "page:rogue";
                entity = DisplayEntities.Current(owner);
            }
            if (page == null && (ownerType.FullName.StartsWith("Torappu.UI.SandboxPerm.", StringComparison.Ordinal)
                || ownerType.FullName.StartsWith("Torappu.UI.Sandbox.", StringComparison.Ordinal)))
            {
                page = "page:sandbox";
                entity = ownerType.FullName.Contains(".SandboxV3.") ? "sandbox_2" : "sandbox_1";
            }
            if (!bindings.TryGetValue(ownerType.FullName, out var resolved))
            {
                resolved = new();
                for (Il2CppSystem.Type? type = ownerType; type != null; type = type.BaseType)
                {
                    string name = (type.IsGenericType ? type.GetGenericTypeDefinition() : type).FullName;
                    if (!roles.TryGetValue(name, out var fields)) continue;
                    foreach (var entry in fields)
                    {
                        var field = type.GetField(entry.Key, (Il2CppSystem.Reflection.BindingFlags)54); // DeclaredOnly, Instance, Public, NonPublic
                        if (field != null) resolved.Add((field, entry.Value));
                    }
                }
                bindings[ownerType.FullName] = resolved;
            }
            // Cache metadata only. References can change when game objects are pooled.
            foreach (var entry in resolved)
            {
                var reference = entry.Field.GetValue(owner);
                var value = reference?.TryCast<Component>();
                if (value != null && value == text)
                {
                    entity = Entity(owner, entry.Role);
                    return entry.Role;
                }
                // Only explicitly catalogued Text[] fields are eligible. Read
                // current elements each time: pooled panels replace these arrays.
                if (reference != null && entry.Field.FieldType.IsArray &&
                    entry.Field.FieldType.GetElementType().FullName == "UnityEngine.UI.Text")
                    foreach (var element in new Il2CppReferenceArray<UnityEngine.UI.Text>(reference.Pointer))
                        if (element != null && element == text) return entry.Role;
            }
        }
        // This illustration label has no exposed owner field. Require the
        // complete known detail-page hierarchy, including during stabilization.
        if (text.name == "label_realname" && text.transform.parent?.name == "panel_illustration_name")
            for (Transform? ancestor = text.transform.parent; ancestor != null; ancestor = ancestor.parent)
                if (ancestor.name is "character_info_home_state" or "so_char_mission_simple_list")
                    return "operator-character";
        return page;
    }
}
