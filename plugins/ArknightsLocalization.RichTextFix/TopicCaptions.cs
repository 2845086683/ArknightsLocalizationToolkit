using System;
using System.Collections.Generic;
using HarmonyLib;
using Il2CppInterop.Runtime.InteropTypes;
using UnityEngine;
using UnityEngine.UI;

namespace ArknightsLocalization.RichTextFix;

// Geometry from the paired topic_entry prefabs. Alter only the generated
// caption quad. The selectable, hotspot, masks and raycast rect never move.
internal static class TopicCaptions
{
    private const string Continue = "mode/rl5/btn_continue";
    private const string Pass = "mode/rl5/btn_battlepass";
    private const string Ecology = "ArkLocalizer/rogue_2_atlas/1f27c346d16e94d43990f350cb4c6eec";
    private static readonly Dictionary<int, (Image Owner, Sprite Sprite, string Key)> targets = new();
    private static Action<string> warn = null!;
    private static bool reported;

    internal static bool Native(string key) => key is Continue or Pass or "mode/rl5/btn_start";

    internal static void Install(Harmony harmony, Action<string> log)
    {
        warn = log;
        foreach (string callback in new[] { nameof(ImageMesh), nameof(AtlasMesh) })
        {
            try
            {
                Type type = callback == nameof(ImageMesh) ? typeof(Image)
                    : Type.GetType("Torappu.UI.UIAtlasImage, Assembly-CSharp", true)!;
                var method = AccessTools.DeclaredMethod(type, "OnPopulateMesh", new[] { typeof(VertexHelper) })
                    ?? throw new MissingMethodException();
                harmony.Patch(method, postfix: new HarmonyMethod(typeof(TopicCaptions), callback));
            }
            catch (Exception e) { log($"Caption binding unavailable: {callback} {e.GetType().Name}"); }
        }
    }

    internal static void Track(Image image, Sprite sprite, string key)
    {
        if (key is not (Pass or Continue)) return;
        if (targets.Count > 32)
            foreach (var item in targets)
                if (item.Value.Owner == null) targets.Remove(item.Key);
        targets[image.GetInstanceID()] = (image, sprite, key);
        if (key == Pass) Level(image, true);
    }

    internal static void Forget(int id)
    {
        if (targets.Remove(id, out var old) && old.Key == Pass && old.Owner != null)
            Level(old.Owner, false);
    }

    private static void Level(Image image, bool localize)
    {
        Transform? panel = image.transform.parent;
        if (panel == null || panel.name != "panel_battlepass") return;
        void Shift(string name, Vector2 before, Vector2 after)
        {
            var label = panel.Find(name)?.TryCast<RectTransform>();
            if (label == null || !Near(label.anchoredPosition, localize ? before : after)) return;
            label.anchoredPosition = localize ? after : before;
        }
        Shift("text_const_level", new(-177.5f, 6.47f), new(-162.5f, 21.76f));
        Shift("text_level", new(-177.5f, -20.5f), new(-163.47f, 3.3f));
    }

    private static void ImageMesh(Image __instance, VertexHelper __0)
    {
        if (targets.Count == 0) return;
        try
        {
            if (!targets.TryGetValue(__instance.GetInstanceID(), out var target) || target.Owner != __instance
                || target.Sprite != __instance.overrideSprite) return;
            Fit(__instance.rectTransform, __0, target.Key);
        }
        catch (Exception e) { Report(e); }
    }

    private static void AtlasMesh(object __instance, VertexHelper __0)
    {
        try
        {
            var graphic = (__instance as Il2CppObjectBase)?.TryCast<Graphic>();
            if (graphic == null || graphic.name != "btn_battlepass" || graphic.mainTexture?.name != Ecology) return;
            Fit(graphic.rectTransform, __0, Ecology);
        }
        catch (Exception e) { Report(e); }
    }

    private static bool Near(Vector2 a, Vector2 b) => (a - b).sqrMagnitude < 0.25f;

    private static void Fit(RectTransform rt, VertexHelper mesh, string key)
    {
        if (mesh.currentVertCount != 4) return;
        var (position, size, pivot, parent) = key switch
        {
            Continue => (new Vector2(6.7f, -21.5f), new Vector2(167, 116), new Vector2(.5f, .5f), "btn_continue_game"),
            Pass => (new Vector2(-54, -13), new Vector2(142, 61), new Vector2(1, 1), "panel_battlepass"),
            _ => (new Vector2(-32, 9), new Vector2(237, 126), new Vector2(1, 1), "panel_battlepass")
        };
        if (rt.parent?.name != parent || !Near(rt.pivot, pivot) || !Near(rt.anchorMin, rt.anchorMax)) return;
        Vector2 delta = position - rt.anchoredPosition;
        if (delta.sqrMagnitude > 40 * 40) return;
        // Read the visible bounds: preserveAspect or trimmed atlas art can
        // already have reduced the quad. Normalize once per freshly built mesh.
        var v = default(UIVertex);
        float l = float.MaxValue, r = float.MinValue, b = float.MaxValue, t = float.MinValue;
        for (int i = 0; i < 4; i++)
        {
            mesh.PopulateUIVertex(ref v, i);
            l = Math.Min(l, v.position.x); r = Math.Max(r, v.position.x);
            b = Math.Min(b, v.position.y); t = Math.Max(t, v.position.y);
        }
        if (r - l < 1 || t - b < 1) return;
        for (int i = 0; i < 4; i++)
        {
            mesh.PopulateUIVertex(ref v, i);
            v.position = new Vector3(delta.x + ((v.position.x - l) / (r - l) - pivot.x) * size.x,
                delta.y + ((v.position.y - b) / (t - b) - pivot.y) * size.y, v.position.z);
            mesh.SetUIVertex(v, i);
        }
    }

    private static void Report(Exception e)
    {
        if (!reported) warn("Caption layout failed: " + e.GetType().Name);
        reported = true;
    }
}
