using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using HarmonyLib;
using Il2CppInterop.Runtime.InteropTypes;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using UnityEngine;
using UnityEngine.UI;
using Object = UnityEngine.Object;

namespace ArknightsLocalization.RichTextFix;

// Override individual sprites, never a shared atlas. Only the progress
// caption (parent of the stage text) receives the native CN layout.
internal static class HomeThemeButtons
{
    private static PageCatalog pages = null!;
    private static Action<string> log = null!;
    private static readonly Dictionary<string, Sprite> sprites = new();
    private static readonly Dictionary<int, (Image Owner, Sprite? Previous, Sprite Ours)> applied = new();
    private static readonly HashSet<string> logged = new();
    private static readonly Dictionary<string, string> modeNames = new();
    private static RogueImageRoutes? rogue;
    private static readonly Dictionary<int, (Sprite Source, string Holder)> holders = new();
    private static readonly HashSet<int> modes = new();
    private static readonly Dictionary<int, (Vector2 Pos, Vector2 Size, Vector2 NewPos, Vector2 NewSize)> layouts = new();
    private static bool changing;

    internal static void Install(Harmony harmony, PageCatalog catalog, Action<string> write)
    {
        pages = catalog;
        log = write;
        if (catalog.Buttons.Count == 0) return;
        rogue = new RogueImageRoutes(catalog);
        TopicCaptions.Install(harmony, write);
        void Bind(string typeName, string method, string callback)
        {
            try
            {
                var type = Type.GetType("Torappu.UI.Home.Theme." + typeName + ", Assembly-CSharp", true);
                var original = AccessTools.Method(type, method) ?? throw new MissingMethodException();
                harmony.Patch(original, postfix: new HarmonyMethod(typeof(HomeThemeButtons), callback));
            }
            catch (Exception e) { log($"Home theme binding unavailable: {typeName} {e.GetType().Name}"); }
        }
        Bind("HomeThemeApplier", "OnApplyStyle", nameof(OnStyle));
        foreach (var element in new[] { "HomeThemeBigButton", "HomeThemeImage", "HomeThemePrefab" })
            Bind(element, "OnUIApply", nameof(OnElement));
        foreach (string key in pages.Buttons.Keys)
            if (key.StartsWith("mode/", StringComparison.Ordinal) && !key.StartsWith("mode/rl", StringComparison.Ordinal))
                modeNames[key[(key.LastIndexOf('/') + 1)..]] = key[..key.LastIndexOf('/')];
        foreach (string method in new[] { "OnEnable", "set_sprite", "set_overrideSprite" })
        {
            try
            {
                harmony.Patch(AccessTools.Method(typeof(Image), method),
                    postfix: new HarmonyMethod(typeof(HomeThemeButtons), nameof(OnImage)));
            }
            catch (Exception e) { log($"Mode image binding unavailable: {method} {e.GetType().Name}"); }
        }
        foreach (string method in new[] { "GetHomeEntry", "GetHomeEntryMultiMode", "GetZoneHomeDailySprite" })
        {
            try
            {
                var type = Type.GetType("Torappu.UI.Roguelike.Extern.RoguelikeTopicEntryResHolder, Assembly-CSharp", true);
                var getter = AccessTools.Method(type, method, Type.EmptyTypes);
                if (getter?.ReturnType != typeof(Sprite)) continue;
                harmony.Patch(getter, postfix: new HarmonyMethod(typeof(HomeThemeButtons), nameof(TrackEntry)));
            }
            catch (Exception e) { log($"Mode holder binding unavailable: {method} {e.GetType().Name}"); }
        }
        log($"Home button catalog ready: {pages.Buttons.Count}");
    }

    private static void OnStyle(object __instance, object __0) => Apply(__instance, __0, true);
    private static void OnElement(object __instance, object __1) => Apply(__instance, __1, false);

    private static void Apply(object owner, object? theme, bool root)
    {
        try
        {
            var component = (owner as Il2CppObjectBase)?.TryCast<Component>();
            if (component == null) return;
            string? id = theme?.GetType().GetProperty("themeId")?.GetValue(theme) as string;
            if (id != null && id.StartsWith("[uc]", StringComparison.Ordinal)) id = id[4..];
            if (root)
                foreach (var item in applied)
                    if (item.Value.Owner == null)
                    {
                        applied.Remove(item.Key);
                        TopicCaptions.Forget(item.Key);
                        layouts.Remove(item.Key);
                        modes.Remove(item.Key);
                    }
            int hits = 0;
            foreach (Image image in component.GetComponentsInChildren<Image>(true))
            {
                try { if (image != null && !modes.Contains(image.GetInstanceID()) && Replace(image, id)) hits++; }
                catch (Exception e) { Report(e); }
            }
            if (hits > 0 && logged.Add("hit:" + id)) log("Home button match: " + id);
            if (root && logged.Add("root:" + id)) log($"Home style applied: {hits} localized images");
            if (root) ReleaseUnused();
        }
        catch (Exception e) { Report(e); }
    }

    // Banners travel from a named resource prefab to generic Home/Terminal
    // controls. Observe the original sprite without modifying the shared asset.
    private static void TrackEntry(object __instance, Sprite __result)
    {
        try
        {
            if (__result == null || rogue?.Contains(__result.name) != true) return;
            var holder = (__instance as Il2CppObjectBase)?.TryCast<Component>();
            if (holder == null) return;
            string name = holder.name.Replace("(Clone)", "").Trim();
            if (!name.StartsWith("home_entry_rogue_", StringComparison.Ordinal) ||
                !name.Contains("_entry_display_", StringComparison.Ordinal)) return;
            if (holders.Count >= 96) holders.Clear();
            holders[__result.GetInstanceID()] = (__result, name);
        }
        catch (Exception e) { Report(e); }
    }

    private static string? Scope(Image image, Sprite sprite)
    {
        string name = sprite.name;
        if (modeNames.TryGetValue(name, out string? scope) && InMode(image, scope, sprite)) return scope;
        if (rogue?.Contains(name) != true) return null;
        var path = new System.Text.StringBuilder();
        var types = new System.Text.StringBuilder();
        if (holders.TryGetValue(sprite.GetInstanceID(), out var holder) && holder.Source == sprite)
            types.Append(holder.Holder).Append('/');
        for (Transform? node = image.transform; node != null && path.Length < 1024; node = node.parent)
        {
            path.Append(node.name.Replace("(Clone)", "").Trim()).Append('/');
            foreach (MonoBehaviour owner in node.GetComponents<MonoBehaviour>())
            {
                if (owner == null) continue;
                string type = owner.GetIl2CppType().FullName;
                if (type.StartsWith("Torappu.UI.ActArchive.", StringComparison.Ordinal) ||
                    type.StartsWith("Torappu.UI.Roguelike.", StringComparison.Ordinal) ||
                    type.StartsWith("Torappu.UI.RoguelikeTopic.", StringComparison.Ordinal))
                    types.Append(type).Append('/');
                if (type == "Torappu.UI.RoguelikeTopic.RoguelikeTopicEntry")
                {
                    var field = owner.GetIl2CppType().GetField("<topicId>k__BackingField", (Il2CppSystem.Reflection.BindingFlags)54);
                    if (field?.FieldType.FullName == "System.String") types.Append(field.GetValue(owner)?.ToString()).Append('/');
                }
            }
        }
        string? result = rogue.Select(name, path.ToString(), types.ToString(), (int)sprite.rect.width, (int)sprite.rect.height);
        if (result == null && types.Length != 0 && logged.Add("unresolved:" + name))
            log($"Mode image unresolved: {name} {sprite.rect.width}x{sprite.rect.height}");
        return result;
    }

    internal static void Recheck(Image image)
    {
        if (changing || rogue == null || image == null) return;
        Sprite source = image.overrideSprite ?? image.sprite;
        if (source == null || (!modeNames.ContainsKey(source.name) && !rogue.Contains(source.name)))
        {
            if (modes.Contains(image.GetInstanceID())) OnImage(image);
            return;
        }
        OnImage(image);
    }

    private static void OnImage(Image __instance)
    {
        if (changing || __instance == null) return;
        changing = true;
        try
        {
            int id = __instance.GetInstanceID();
            Sprite source = __instance.overrideSprite ?? __instance.sprite;
            // A transient game override (pressed/disabled) is a different
            // source. Restore it on unbind, never a prior localized sprite.
            if (applied.TryGetValue(id, out var active) && active.Owner == __instance && source == active.Ours)
            {
                if (!modes.Contains(id)) return;
                source = active.Previous != null ? active.Previous : __instance.sprite;
            }
            string? scope = source == null ? null : Scope(__instance, source);
            if (modes.Contains(id))
            {
                if (source != null && scope != null && applied.TryGetValue(id, out var old) &&
                    old.Owner == __instance && __instance.overrideSprite == old.Ours &&
                    sprites.TryGetValue($"{scope}/{source.name}/{source.rect.width}x{source.rect.height}", out var cached)
                    && cached != null && cached == old.Ours) return;
                modes.Remove(id);
                Replace(__instance, null);
            }
            if (source == null || scope == null) return;
            if (Replace(__instance, scope, true))
            {
                modes.Add(id);
                if (logged.Add(scope + "/" + source.name)) log($"Mode image match: {scope}/{source.name}");
            }
        }
        catch (Exception e) { Report(e); }
        finally { changing = false; }
    }

    private static bool InMode(Image image, string scope, Sprite source)
    {
        if (scope == "mode/stage")
            return source.name == "btn_dangerrate" && image.name == "back_damage"
                && image.transform.parent?.name == "panel_stage_info";
        bool zone = source.name.StartsWith("label_zone_", StringComparison.Ordinal);
        for (Transform? parent = image.transform; parent != null; parent = parent.parent)
        {
            string name = parent.name.Replace("(Clone)", "");
            if (scope == "mode/so" && name == "so_char_mission_simple_list") return true;
            if (scope == "mode/sb" && name is "build_score_detail_dialog" or "score_group_item" or "sandbox_v3_top_bar") return true;
            if (scope is "mode/rogue_4" or "mode/rogue_5" && !zone && name == "rogue_kv_default") return true;
            foreach (MonoBehaviour owner in parent.GetComponents<MonoBehaviour>())
            {
                if (owner == null) continue;
                string type = owner.GetIl2CppType().FullName;
                if (scope == "mode/so" && type == "Torappu.UI.Mission.SOCharMissionRouteView") return true;
                if (scope == "mode/sb" && (type.Contains(".SandboxV3BuildScoreDetail") || type.EndsWith(".SandboxV3TopBarView"))) return true;
                if (!type.StartsWith("Torappu.UI.Roguelike", StringComparison.Ordinal)) continue;
                if (zone && (type.Contains(".RL05.") || (source.rect.width == 58 && source.rect.height == 58))) return true;
                if (!zone && type.Contains("RoguelikeTopicKeyVisual")) return true;
            }
        }
        return false;
    }

    private static bool Replace(Image image, string? theme, bool mode = false)
    {
        int instance = image.GetInstanceID();
        Sprite? current = image.overrideSprite ?? image.sprite;
        bool ours = applied.Remove(instance, out var old) && old.Owner == image;
        if (ours) TopicCaptions.Forget(instance);
        if (layouts.Remove(instance, out var prior) && ours)
        {
            var rt = image.rectTransform;
            if (rt.anchoredPosition == prior.NewPos) rt.anchoredPosition = prior.Pos;
            if (rt.sizeDelta == prior.NewSize) rt.sizeDelta = prior.Size;
        }
        if (ours && old.Ours != null && current == old.Ours)
        {
            image.overrideSprite = old.Previous;
            current = image.overrideSprite ?? image.sprite;
        }
        if (string.IsNullOrEmpty(theme) || current == null) return false;
        string key = theme + "/" + current.name;
        if (!pages.Buttons.TryGetValue(key, out var button)) return false;
        Rect rect = current.rect;
        if (rect.width < 1 || rect.height < 1) return false;
        bool mismatch = rect.width != button.Width || rect.height != button.Height;
        if (!mode && mismatch && pages.Locale != "jp") return false;
        float[]? layout = null;
        if (!mode && current.name == "btn_battle_prg") pages.ProgressLayout.TryGetValue(theme, out layout);
        string originalKey = key;
        if (mode || mismatch) key += $"/{rect.width}x{rect.height}";
        if (!sprites.TryGetValue(key, out var sprite) || sprite == null)
        {
            sprite = Create(current, button.Png, mode || mismatch, layout != null || TopicCaptions.Native(originalKey));
            if (sprite == null) return false;
            sprites[key] = sprite;
        }
        Sprite? previous = current == image.sprite ? null : current;
        image.overrideSprite = sprite;
        applied[instance] = (image, previous, sprite);
        if (mode) TopicCaptions.Track(image, sprite, originalKey);
        if (layout != null)
        {
            var rt = image.rectTransform;
            Vector2 pos = new(layout[0], layout[1]), size = new(layout[2], layout[3]);
            layouts[instance] = (rt.anchoredPosition, rt.sizeDelta, pos, size);
            rt.sizeDelta = size;
            rt.anchoredPosition = pos;
            if (logged.Add("layout:" + theme)) log($"Home progress layout: {theme}");
        }
        return true;
    }

    private static Sprite? Create(Sprite source, byte[] data, bool fit, bool nativeSize)
    {
        if (data.Length < 32 || BinaryPrimitives.ReadUInt64BigEndian(data) != 0x89504e470d0a1a0aUL ||
            BinaryPrimitives.ReadUInt32BigEndian(data.AsSpan(12)) != 0x49484452 ||
            BinaryPrimitives.ReadInt32BigEndian(data.AsSpan(16)) is < 1 or > 2048 ||
            BinaryPrimitives.ReadInt32BigEndian(data.AsSpan(20)) is < 1 or > 1024) return null;
        Texture2D? texture = new(2, 2, TextureFormat.RGBA32, false);
        try
        {
            if (!ImageConversion.LoadImage(texture, new Il2CppStructArray<byte>(data), false)) return null;
            Rect rect = source.rect;
            int w = Math.Max((int)rect.width, texture.width), h = Math.Max((int)rect.height, texture.height);
            if (nativeSize) { w = texture.width; h = texture.height; }
            else if (fit)
            {
                double scale = Math.Max(texture.width / rect.width, texture.height / rect.height);
                w = Math.Max(texture.width, (int)Math.Round(rect.width * scale));
                h = Math.Max(texture.height, (int)Math.Round(rect.height * scale));
                if (w > 2048 || h > 1024) return null;
            }
            // Online sprites can be tightly cropped. Restore a transparent
            // margin rather than stretching a short caption across the button.
            if (w > texture.width || h > texture.height)
            {
                var cropped = texture;
                texture = new Texture2D(w, h, TextureFormat.RGBA32, false);
                try
                {
                    texture.SetPixels32(new Il2CppStructArray<Color32>(w * h));
                    texture.SetPixels32((w - cropped.width) / 2, (h - cropped.height) / 2,
                        cropped.width, cropped.height, cropped.GetPixels32());
                }
                finally { Object.Destroy(cropped); }
            }
            texture.wrapMode = TextureWrapMode.Clamp;
            texture.filterMode = FilterMode.Bilinear;
            texture.Apply(false, true);
            Vector2 pivot = new(source.pivot.x / rect.width, source.pivot.y / rect.height);
            Sprite sprite = Sprite.Create(texture, new Rect(0, 0, w, h), pivot, source.pixelsPerUnit,
                0, SpriteMeshType.FullRect, source.border);
            if (sprite == null) return null;
            sprite.name = source.name;
            texture.name = source.name;
            texture = null;
            return sprite;
        }
        finally { if (texture != null) Object.Destroy(texture); }
    }

    private static void ReleaseUnused()
    {
        HashSet<int> live = new();
        foreach (var binding in applied.Values)
            if (binding.Ours != null) live.Add(binding.Ours.GetInstanceID());
        foreach (var entry in sprites)
        {
            if (entry.Value != null && live.Contains(entry.Value.GetInstanceID())) continue;
            if (entry.Value != null)
            {
                Object.Destroy(entry.Value.texture);
                Object.Destroy(entry.Value);
            }
            sprites.Remove(entry.Key);
        }
    }

    private static void Report(Exception error)
    {
        if (logged.Add("error")) log("Home button skipped: " + error.GetType().Name);
    }
}
