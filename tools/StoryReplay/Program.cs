using System.Reflection;
using System.Text.Json;

// Exercise the deployed lookup code without loading Unity or patching the game.
// Replaying both conventions also checks adjacent repeated lines and offsets.
var plugin = Assembly.LoadFrom(args[0]);
const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Public | BindingFlags.Static | BindingFlags.Instance;
Type Resolve(string name) => plugin.GetType("ArknightsLocalization.RichTextFix." + name, true);
var pages = Resolve("PageCatalog").GetMethod("Read", flags).Invoke(null,
    new object[] { Path.Combine(args[1], "ArkLocalizer/pages.json.gz"), args[2] });
var dictionary = Resolve("OfflineDictionary");
var words = Activator.CreateInstance(dictionary);
foreach (string name in new[] { "10_i18n", "15_format_regex", "20_tables", "30_story" })
    dictionary.GetMethod("Read", flags).Invoke(words,
        new object[] { Path.Combine(args[1], "Translation/zh/Text", name + ".txt") });
var story = Resolve("StoryContext");
story.GetField("pages", flags).SetValue(null, pages);
var start = story.GetMethod("Start", flags);
var command = story.GetMethod("SetLine", flags);
var lookup = story.GetMethod("Lookup", flags);
var plain = Resolve("RichTextStyleRestorer").GetMethod("PlainText", flags);
var exact = dictionary.GetMethod("Exact", flags);

bool failed = args.Contains("--ui") && DisplayReplay.Check(plugin, pages, words, args[2]) != 0;
if (args.Contains("--ui"))
{
    var fixture = Path.Combine(Path.GetDirectoryName(args[3])!, "ui.jsonl");
    if (File.Exists(fixture)) failed |= DisplayReplay.CheckTables(plugin, pages, fixture) != 0;
}
foreach (int offset in new[] { 0, 1 })
{
    string previous = null;
    int total = 0, flat = 0, mismatches = 0;
    foreach (var json in File.ReadLines(args[3]))
    {
        using var doc = JsonDocument.Parse(json);
        var row = doc.RootElement;
        string id = row[0].GetString();
        if (id != previous)
        {
            start.Invoke(null, new object[] { new { id } });
            previous = id;
        }
        int number = row[1].GetInt32();
        command.Invoke(null, new object[] { new { lineNumber = number - offset } });
        string source = (string)plain.Invoke(null, new object[] { row[2].GetString() });
        string expected = row[3].GetString();
        string actual = (string)lookup.Invoke(null, new object[] { "story", source, words });
        if ((string)exact.Invoke(words, new object[] { source }) == expected) flat++;
        total++;
        if (actual != expected && ++mismatches <= 12)
            Console.WriteLine($"{id} line {number} " + (actual switch { null => "missing", "" => "ambiguous", _ => "different" }));
    }
    Console.WriteLine($"firstLine={1-offset} checked={total} flatExact={flat} mismatches={mismatches}");
    failed |= total == 0 || mismatches != 0;
}
return failed ? 1 : 0;
