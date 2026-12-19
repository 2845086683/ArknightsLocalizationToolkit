using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Text.RegularExpressions;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
using Object = UnityEngine.Object;

namespace ArknightsLocalization.RichTextFix;

public sealed partial class RichTextTranslationPlugin
{
    // PerformUpdate runs on Unity's UI thread. Enumerate only live components,
    // one kind per frame. Keep setters as the immediate translation path.
    private readonly Queue<Behaviour> pending = new();
    private static readonly Regex Candidate = new(@"[A-Za-z\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]");
    private static readonly Regex UnresolvedPhrase = new(@"[a-zA-Z]{2,}\s+[a-zA-Z]{2,}|[\u3040-\u30ff]{2,}");
    private readonly Dictionary<string, int> unresolved = new();
    private int scanFrame = -1, scanPhase, rounds, scanned, repaired;
    private long nextScan;

    private static void ScanFrame()
    {
        if (applying || Environment.CurrentManagedThreadId != instance.mainThread) return;
        try { instance.AdvanceScan(); }
        catch (Exception e)
        {
            instance.pending.Clear();
            instance.nextScan = Environment.TickCount64 + 5000;
            if (instance.logged.Add("scan-error")) instance.Log.LogWarning("UI scan paused: " + e.GetType().Name);
        }
    }

    private void AdvanceScan()
    {
        if (Environment.TickCount64 < nextScan || Time.frameCount == scanFrame) return;
        scanFrame = Time.frameCount;
        if (pending.Count == 0)
        {
            if (scanPhase == 0)
            {
                scanPhase++;
                foreach (var text in Object.FindObjectsOfType<Text>()) pending.Enqueue(text);
            }
            else if (scanPhase == 1)
            {
                scanPhase++;
                foreach (var text in Object.FindObjectsOfType<TMP_Text>()) pending.Enqueue(text);
            }
            else if (scanPhase == 2 && pages.Buttons.Count != 0)
            {
                // Prefab sprites may be populated before their topic controller
                // exists. Retry after binding and when cached pages are reused.
                scanPhase++;
                foreach (var image in Object.FindObjectsOfType<Image>()) pending.Enqueue(image);
            }
            else
            {
                scanPhase = 0;
                if (++rounds == 1 || rounds % 30 == 0)
                {
                    Log.LogInfo($"Global UI scan: rounds={rounds}, checked={scanned}, repaired={repaired}, candidates by role={string.Join(", ", unresolved)}");
                    unresolved.Clear();
                    scanned = repaired = 0;
                }
                nextScan = Environment.TickCount64 + 1800;
            }
            return;
        }
        long deadline = Stopwatch.GetTimestamp() + Stopwatch.Frequency / 1000;
        for (int n = 0; n < 18 && pending.TryDequeue(out var item); n++)
        {
            try
            {
                if (item == null || !item.isActiveAndEnabled) continue;
                if (item is Image image) HomeThemeButtons.Recheck(image);
                else ScanLabel(item);
            }
            catch (Exception e)
            {
                if (logged.Add("scan-label")) Log.LogWarning("UI scan skipped a label: " + e.GetType().Name);
            }
            if (Stopwatch.GetTimestamp() >= deadline) break;
        }
    }

    private void CountUnresolved(string? role, string value)
    {
        // Only aggregate static roles. Do not log names, object paths or UI
        // strings. A repeated observation is not a distinct untranslated row.
        if (!UnresolvedPhrase.IsMatch(RichTextStyleRestorer.PlainText(value))) return;
        string bucket = role ?? "unbound";
        unresolved[bucket] = unresolved.GetValueOrDefault(bucket) + 1;
    }

    private void ScanLabel(Behaviour item)
    {
        string value = item is Text text ? text.text : ((TMP_Text)item).text;
        if (string.IsNullOrWhiteSpace(value) || value.Length > 32768 || !Candidate.IsMatch(value)) return;
        // Recheck stabilized controls after their owner binds and periodically
        // thereafter. A recycled control can keep its ID but change its role.
        if (rendered.TryGetValue(item.GetInstanceID(), out var last) && last.Owner == item &&
            value == last.Target && rounds > 1 && rounds % 5 != 0) return;
        scanned++;
        if (!Apply(item, ref value, enabled: true, scan: true)) return;
        applying = true;
        try
        {
            if (item is Text label) label.text = value;
            else ((TMP_Text)item).text = value;
            repaired++;
        }
        finally { applying = false; }
    }
}
