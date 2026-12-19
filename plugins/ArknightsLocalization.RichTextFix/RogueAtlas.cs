using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.Reflection;
using HarmonyLib;
using Il2CppInterop.Runtime.InteropTypes;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using UnityEngine;

namespace ArknightsLocalization.RichTextFix;

// A UIAtlasImage doesn't go through Image.sprite. Resolve the atlas's own
// sprite ID and return an independent display record; never rewrite the page,
// other rects on that page, the button transform, or any interaction data.
internal static class RogueAtlas
{
    private static readonly HashSet<string> atlases = new();
    private static readonly HashSet<string> logged = new();
    private static readonly Dictionary<string, (Sprite Sprite, object Data)> cache = new();
    private static PageCatalog pages = null!;
    private static Action<string> log = null!;
    private static MethodInfo create = null!;
    private static int thread;

    internal static void Install(Harmony harmony, PageCatalog catalog, Action<string> write)
    {
        if (catalog.Atlas.Count == 0) return;
        pages = catalog;
        log = write;
        thread = Environment.CurrentManagedThreadId;
        foreach (var key in pages.Atlas.Keys) atlases.Add(key[..key.IndexOf('/')]);
        var owner = Type.GetType("Torappu.UI.UIAtlasObject, Assembly-CSharp", true)!;
        var data = Type.GetType("Torappu.UI.Atlas.SpriteRenderData, Assembly-CSharp", true)!;
        create = data.GetMethod("CreateFromSprite", new[] { typeof(Sprite) }) ?? throw new MissingMethodException();
        foreach (var name in new[] { "GUID2Sprite", "GetSpriteByName" })
        {
            try
            {
                var original = AccessTools.Method(owner, name, new[] { typeof(string) });
                if (original?.ReturnType != data) throw new MissingMethodException();
                var method = AccessTools.Method(typeof(RogueAtlas), name == "GUID2Sprite" ? nameof(ById) : nameof(ByName));
                harmony.Patch(original, postfix: new HarmonyMethod(method.MakeGenericMethod(data)));
            }
            catch (Exception ex) { log($"Rogue atlas binding unavailable: {name} {ex.Message}"); }
        }
        log($"Rogue atlas catalog: {pages.Atlas.Count} sprites in {atlases.Count} atlases");
    }

    private static void ById<T>(object __instance, string __0, ref T __result) =>
        Resolve(__instance, __0, false, ref __result);

    private static void ByName<T>(object __instance, string __0, ref T __result) =>
        Resolve(__instance, __0, true, ref __result);

    private static void Resolve<T>(object owner, string label, bool byName, ref T result)
    {
        if (Environment.CurrentManagedThreadId != thread || string.IsNullOrEmpty(label)) return;
        try
        {
            var atlas = (owner as Il2CppObjectBase)?.TryCast<ScriptableObject>();
            if (atlas == null) return;
            string name = atlas.name;
            if (!atlases.Contains(name)) return;
            if (byName)
            {
                var map = owner.GetType().GetProperty("m_nameToSprite")?.GetValue(owner);
                var entry = map?.GetType().GetProperty("Item")?.GetValue(map, new object[] { label });
                if (entry?.GetType().GetProperty("guid")?.GetValue(entry) is not string guid) return;
                label = guid;
            }
            if (Load(name, label) is T replacement) result = replacement;
        }
        catch (Exception e) { Report(e); }
    }

    private static object? Load(string name, string guid)
    {
        string key = name + "/" + guid;
        if (!pages.Atlas.TryGetValue(key, out var image)) return null;
        if (cache.TryGetValue(key, out var previous) && previous.Sprite != null && previous.Sprite.texture != null)
            return previous.Data;
        byte[] bytes = image.Png;
        if (BinaryPrimitives.ReadUInt64BigEndian(bytes) != 0x89504e470d0a1a0aUL ||
            BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(12)) != 0x49484452 ||
            BinaryPrimitives.ReadInt32BigEndian(bytes.AsSpan(16)) != image.Width ||
            BinaryPrimitives.ReadInt32BigEndian(bytes.AsSpan(20)) != image.Height) return null;
        Texture2D? texture = new(2, 2, TextureFormat.RGBA32, false);
        Sprite? sprite = null;
        try
        {
            if (!ImageConversion.LoadImage(texture, new Il2CppStructArray<byte>(bytes), true)) return null;
            texture.name = "ArkLocalizer/" + key;
            texture.wrapMode = TextureWrapMode.Clamp;
            texture.filterMode = FilterMode.Bilinear;
            sprite = Sprite.Create(texture, new Rect(0, 0, image.Width, image.Height),
                new Vector2(0.5f, 0.5f), 100f, 0, SpriteMeshType.FullRect);
            if (sprite == null) return null;
            sprite.name = image.Name;
            object? data = create.Invoke(null, new object[] { sprite });
            if (data == null) return null;
            cache[key] = (sprite, data);
            texture = null;
            sprite = null;
            if (logged.Add(name)) log($"Rogue atlas match: {name}/{image.Name}");
            return data;
        }
        finally
        {
            if (sprite != null) UnityEngine.Object.Destroy(sprite);
            if (texture != null) UnityEngine.Object.Destroy(texture);
        }
    }

    private static void Report(Exception e)
    {
        if (logged.Add("error")) log("Rogue atlas skipped: " + e.GetBaseException().Message);
    }
}
