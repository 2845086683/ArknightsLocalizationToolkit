using System.Reflection;
using System.Text.Json;

// Runs against online data and the compiled plugin, without a game process.
internal static class DisplayReplay
{
    internal static int CheckTables(Assembly plugin, object pages, string file)
    {
        const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Static | BindingFlags.Public;
        MethodInfo Method(string type, string method) => plugin.GetType("ArknightsLocalization.RichTextFix." + type, true)
            .GetMethod(method, flags);
        var context = Method("PageText", "Context");
        var lookup = Method("PageText", "Lookup");
        var plain = Method("RichTextStyleRestorer", "PlainText");
        var normalize = Method("DynamicTranslations", "Normalize");
        var macros = Method("OfficialRichStyles", "ResolveMacros");
        Method("OfficialRichStyles", "Load").Invoke(null, null);
        int count = 0, failed = 0;
        foreach (string line in File.ReadLines(file))
        {
            var row = JsonSerializer.Deserialize<string[]>(line);
            var text = plain.Invoke(null, new object[] { row[2] });
            var key = normalize.Invoke(null, new[] { text });
            var actual = (string)(context.Invoke(null, new[] { pages, row[0], row[1], key })
                ?? lookup.Invoke(null, new[] { pages, row[0], key }));
            count++;
            var display = actual == null ? null : (string)macros.Invoke(null, new object[] { actual });
            if (actual == row[3] && !display.Contains("\\n") && !display.Contains("\\\"") &&
                !display.Contains("<@") && !display.Contains("<$") && !display.Contains("</>")) continue;
            if (++failed <= 10) Console.WriteLine($"UI table mismatch: {row[0]} {row[1]}");
        }
        Console.WriteLine($"ui_table_fields={count} mismatches={failed}");
        return count == 0 ? 1 : failed;
    }

    internal static int Check(Assembly plugin, object pages, object words, string locale)
    {
        const BindingFlags flags = BindingFlags.NonPublic | BindingFlags.Static | BindingFlags.Instance;
        var ui = plugin.GetType("ArknightsLocalization.RichTextFix.PageText", true);
        var formats = pages.GetType().GetProperty("Formats", flags).GetValue(pages);
        string Format(string source) => (string)formats.GetType().GetMethod("Lookup", flags)
            .Invoke(formats, new object[] { source, null });
        string Compose(string source, string role = null) => (string)ui.GetMethod("Composed", flags)
            .Invoke(null, new object[] { pages, role, null, source });
        string Label(string role, string source) => (string)ui.GetMethod("Lookup", flags)
            .Invoke(null, new object[] { pages, role, source });
        int tested = 0, failures = 0;
        void Expect(string test, string actual, string expected)
        {
            tested++;
            if (actual == expected) return;
            failures++;
            Console.WriteLine($"UI mismatch: {locale} {test}");
        }

        bool jp = locale == "jp";
        string Scoped(string role, string source, string id = null) => (string)ui.GetMethod("Context", flags)
            .Invoke(null, new object[] { pages, role, id, source });
        string Summary(string role, string source) => (string)ui.GetMethod("Summary", flags)
            .Invoke(null, new object[] { pages, role, "rogue_5", source, source });
        Expect("tactic", Scoped("play.sandbox", jp ? "精密農法" : "Agriculture and Cultivation"), "精耕细作");
        Expect("progress", Scoped("play.sandbox", (jp ? "任意のステージのリザルトにて、粗悪な地金の所持数が500以上" :
            "Have at least 500 Crude Gold at the end of any stage") + " (4/10)"), "任意关卡结算时，拥有的粗制赤金数量大于等于500 (4/10)");
        Expect("support", Scoped("play.init", jp ? "支援選択" : "Select Support"), "选择支援");
        Expect("hot water", Scoped("rogue.choices.description", jp ? "秘宝電気ケトルを獲得（最大耐久値+1、希望+1）"
            : "Obtain a Hot Water Kettle (Immediately gain +1 Max Life Point and +1 Hope)", "rogue_5"),
            "获得收藏品<@ro5.get>热水壶</>（立即获得目标生命值上限+1，希望+1）");
        Expect("coin", Scoped("rogue.items.name", jp ? "衡銭" : "Balance Coin", "rogue_5"), "衡钱");
        Expect("locked coin", Scoped("rogue.items.usage", jp ? "通宝未入手" : "Tongbao has not been obtained", "rogue_5"), "尚未获得此通宝");
        Expect("locked relic", Scoped("rogue.items.description", jp ? "未知はまだ影の中に潜んでいる。" :
            "The unknown still lurks within the shadows.", "rogue_5"), "未知还潜伏在阴影之中。");
        Expect("ingots", Scoped("play.shop", jp ? "源石錐不足" : "Insufficient Originium Ingot"), "源石锭数量不足");
        Expect("stats", Summary("play.summary", jp ? "Dr.A君、あなたは指揮分隊 を駆使し 00時間09分32秒 の探索時間をかけて2026/12/18 09:11:16に" :
            "You, Dr. A君 used the Leader Squad and spent 00 hrs 09 min 32 sec on 2026/12/18 09:11:16"),
            "您 Dr.A君 使用 指挥分队 历时 00时09分32秒 于 2026/12/18 09:11:16");
        Expect("floor", Summary("play.result", jp ? "洪陸楼にて力尽きた" : "Ended your journey at Honglu Tower"), "驻足在 洪陆楼");
        Expect("scope guard", Scoped("shop-name", "Balance Coin"), null);
        string Unbound(string value) => (string)ui.GetMethod("UnboundMode", flags)
            .Invoke(null, new object[] { pages, value });
        Expect("unbound short", Unbound(jp ? "衡銭" : "Balance Coin"), null);
        Expect("unbound effect", Unbound(jp ? "此の類の様式の通宝、効果較べて均衡を為す" :
            "This type of Tongbao grant balanced effects"), jp ? null : "此类币制的通宝，效果较为均衡");
        if (!jp)
            Expect("coin effect", Scoped("rogue.items.usage", "On toss, all enemies –30% Max HP (Turns into Dayan Tongbao after)", "rogue_5"),
                "投出时，所有敌人最大生命值-30%（下次投钱前变化为-大炎通宝）");
        string tip = jp ? "公開求人の時間が長いほど、募集条件に合致したオペレーターが選ばれやすくなります。" :
            "The longer the Recruitment timer, the more likely it is to match the desired tags";
        Expect("loading", Scoped("loading-tip", tip), "公开招募的时间越充足，越有可能找到符合要求的候选人");
        Expect("unbound loading", (string)ui.GetMethod("Literal", flags).Invoke(null, new object[] { pages, tip }),
            "公开招募的时间越充足，越有可能找到符合要求的候选人");
        Expect("brief heading", Scoped("brief-chapter", jp ? "「密林の腫瘍」" : "‘Bolívar Diagnosed’"), "「丛林症结」");
        Expect("brief name", Scoped("brief-title", jp ? "風土病" : "Soil Sickness"), "土壤病");
        Expect("brief tag", Scoped("brief-tag", jp ? "幕間" : "Interlude"), "幕间");
        Expect("stage title", Scoped("stage-name", jp ? "扉の向こう" : "Consumable"), jp ? "门后世界" : "消耗品");
        Expect("other context", Scoped("shop-name", "Consumable"), null);
        Expect("mission group", Scoped("page:crisis", jp ? "指標グループ：凶敵" : "Objective Set: Powerful Enemy"), "指标集：恶敌");
        Expect("mission group 2", Scoped("page:crisis", jp ? "指標グループ：衰退" : "Objective Set: Weakness"), "指标集：衰退");
        foreach (string gain in new[] { "+60%", "+40%", "+72.5%" })
            Expect("increase " + gain, Scoped("page:crisis", jp ?
                $"全ての敵の攻撃力{gain}\n（同類効果は重複可能）" : $"All enemies gain {gain} ATK (stacks with similar effects)"),
                $"所有敌人的攻击力{gain}（同类效果叠加）");
        foreach (string delta in new[] { "–35%", "-25%", "−42%" })
        foreach (bool physical in new[] { true, false })
            Expect("reduction " + delta, Scoped("page:crisis", jp ?
                $"全ての敵の受ける{(physical ? "物理" : "術")}ダメージ{delta}（同類効果は重複可能）" :
                $"All enemies take {delta} {(physical ? "Physical" : "Arts")} damage (stacks with similar effects)"),
                $"所有敌人受到的{(physical ? "物理" : "法术")}伤害{delta}（同类效果叠加）");
        Expect("partial phrase veto", Scoped("page:crisis", tip + " All enemies gain +50% ATK"), null);
        Expect("base switch on", Scoped("page:base", "ON"), "");
        Expect("base switch off", Scoped("page:base", "Off"), "");
        Expect("office", Scoped("base:HIRE", jp ? "連絡完成" : "Done"), "联络完成");
        Expect("training", Scoped("base:TRAINING", jp ? "訓練完了" : "Done"), "训练完成");
        Expect("dorm", Scoped("base:DORM", jp ? "停止中" : "Idle"), "空闲中");
        Expect("dorm use", Scoped("base:DORM", jp ? "休憩中" : "In Use"), "休息中");
        Expect("private use", Scoped("base:PRIVATE", jp ? "利用中" : "In Use"), "使用中");
        Expect("unlock", Scoped("building-unlock", jp ? "昇進段階1開放" : "Elite 1 to unlock"), "精英阶段1后解锁");
        Expect("double gate", Scoped("building-unlock", jp ? "昇進段階2 Lv.60開放" : "Elite 2 Lv.60 to unlock"),
            "精英阶段2 等级60后解锁");
        Expect("workshop", Scoped("building-skill", jp ? "「無用の用」" : "Waste Not, Want Not",
            "workshop_formula_dorm[000]"), "“物尽其用”");
        Expect("other workshop", Scoped("building-skill", jp ? "端材活用" : "Waste Not, Want Not",
            "workshop_formula_device[021]"), "余料利用");
        string puppet = jp ? "スタン/凍結/バインド状態中の敵が1秒ごとに700の術ダメージを受ける" :
            "Enemies receive 700 Arts damage per second when stunned, frozen, or bound";
        Expect("puppet", Scoped("rogue.items.usage", puppet, "rogue_5_relic_legacy_82"),
            "敌人被晕眩、冻结、束缚时，每秒受到700点法术伤害");
        Expect("wrapped puppet", Scoped("rogue.items.usage", puppet.Replace("700", "\u200b700"), "rogue_3"),
            "敌人被晕眩、冰冻、束缚时，每秒受到700点法术伤害");
        Expect("base dialog", Label("id:BUILDING_CONFIRM_EXIT", "unrelated"), null);
        Expect("base popup", (string)pages.GetType().GetMethod("Lookup", flags).Invoke(pages, new object[] {
            "id:BUILDING_CONFIRM_EXIT", jp ? "戻りますか？\n(「オプション」で確認の有無を変更できます)" :
            "Leave the Base?\n(You can enable/disable this notice in 'Settings')", null }),
            "是否确认离开罗德岛基建？\n(可在\"设置\"中开启/关闭本提示)");
        const string mission = "累计开启10次左乐的“佑序有炎”";
        string body = jp ? "ズオ・ラウのスキル「右序有炎」を累計10回発動" : "Use Zuo Le's 'Blessings Unto Yan' 10 times";
        Expect("exchange", Format(jp ? "純正源石1個を合成玉180個に変換しますか？" :
            "Spend 1 Originite Prime to exchange for 180 Orundum?"), "是否花费1至纯源石兑换180合成玉");
        Expect("quantity", Format(jp ? "純正源石23個を合成玉4,140個に変換しますか？" :
            "Spend 23 Originite Prime to exchange for 4,140 Orundum?"), "是否花费23至纯源石兑换4,140合成玉");
        Expect("unknown item", Format(jp ? "Unknown1個を合成玉180個に変換しますか？" :
            "Spend 1 Unknown to exchange for 180 Orundum?"), null);
        Expect("mission", Compose(body + " (0/10)", "rogue.monthSquad.taskDes"), mission + " (0/10)");
        Expect("unbound mission", Compose(body + "（４／１０）"), mission + "（４／１０）");
        Expect("unknown mission", Compose("Some unknown words (1/100)"), null);
        Expect("operator", Label("operator-character", jp ? "レイディアン" : "Raidian"), "电弧");
        Expect("voice", Label("detail:voiceLine", jp ? "次の任務はドクターの身辺警護か。" :
            "My next mission is to protect you,\nDoctor."), "我接下来的任务是保护博士你的安全。");
        string bonus = jp ? "キャンドル変換量+4% 初期耐久値+2" : "Score–to–Candle Efficiency+4% Starting Life Point(s)+2";
        Expect("bonus", Compose(bonus, "buff:rogue_1"), "分数转换蜡烛效率+4% 初始目标生命+2");
        Expect("unknown bonus", Compose(bonus + " extra", "buff:rogue_1"), null);
        Expect("unlock", Compose(jp ? "解放条件－[統合戦略]サルカズの炉辺奇談報酬(0/1)" :
            "Unlock Conditions  – [Integrated Strategies] Sarkaz's Furnaceside Fables Reward(0/1)"),
            "解锁条件 - [集成战略]萨卡兹的无终奇语奖励(0/1)");
        Expect("numeric", Compose(jp ? "1日に最大7回まで調査可能" : "Cheered 7 times"),
            jp ? "每日<color=#AFC094>7</color>次机会" : "助威7次");
        Expect("ownership", Label("shop-owned", jp ? "28個所持" : "28 owned"), "已有 28");
        Expect("card remaining", Label("shop-remain", jp ? "残り2" : "2 remaining"), "剩余2");
        Expect("stock instead of remaining", Label("shop-stock", jp ? "残り 2" : "2 remaining"), "库存 2");
        Expect("item name", Label("shop-name", jp ? "家具パーツ" : "Furniture Part"), "家具零件");
        Expect("bundle", Compose(jp ? "·初級アケトン x 2\n・家具パーツ × 100" :
            "·Polyketon x 2\n・Furniture Part × 100"), "·酮凝集 x 2\n・家具零件 × 100");
        Expect("unknown bundle", Compose("Unused test item x 123"), null);
        Expect("skin", Format(jp ? "メテオリーテ 専用コーデ" : "Operator Meteorite Outfit"),
            "干员 <color=#0075a9>陨星</color> 时装");
        Expect("exclusive skin", Format(jp ? "メテオリーテ専用コーデ" : "Meteorite's Exclusive Outfit"), "陨星专属时装");
        Expect("skin unknown", Format(jp ? "Unknown 専用コーデ" : "Operator Unknown Outfit"), null);
        Expect("tokens", Label("shop-tokens", jp ? "交換しますか？" : "Exchange excess Tokens for certificates?"),
            "是否兑换满潜能干员多余的信物？");
        Expect("grade", Compose(jp ? "現代の：<迎客入園·0–2>有効化" : "Modern: <Guided Tour 0–2> in effect"),
            "现代的：<请君入园·0-2>生效");
        string copper = jp ? "銭匣内にある場合、【先ゆく者】から帰還するオペレーターが持ち帰ってくる遊覧券が増加。【界園】で振り出されると、スポットを更新でき、その際に必ず【先ゆく者】が出現する。1回のみ使用可能" :
            "When in Coffer, Operators return from Scout nodes with more Coupons; On toss in Garden of Grotesqueries, can refresh nodes to Scout nodes, once only";
        const string explanation = "位于钱盒内时，从先行一步返回的干员带回更多票券；在界园投出时可以刷新节点且必定出现先行一步，可使用1次";
        Expect("copper detail", Label("rogue.items.usage", copper), explanation);
        Expect("copper unbound", Compose(copper), explanation);
        Expect("wrapped copper", Compose(jp ? copper.Replace("銭匣", "銭\u200b匣") :
            copper.Replace("Operators return", "Operators\nreturn")), explanation);
        var display = words.GetType().GetProperty("Display", flags).GetValue(words);
        string Find(string source) => (string)display.GetType().GetMethod("Find", flags)
            .Invoke(display, new object[] { source });
        Expect("UI whitespace", Find(jp ? "※OFFにすると、ログイン時に秘書の入場\u200bアニメーションが再生されません" :
            "10\u00a0times per\nday at most"), jp ? "*关闭后登录将不会播放助理的入场动画" : "每日最多10次");
        var add = display.GetType().GetMethod("Add", flags);
        add.Invoke(display, new object[] { "One test label – 7", "标签一" });
        add.Invoke(display, new object[] { "One test label - 7", "标签二" });
        Expect("normalized conflict", Find("One test label — 7"), "");

        var routes = plugin.GetType("ArknightsLocalization.RichTextFix.RogueImageRoutes", true);
        var resolver = Activator.CreateInstance(routes, flags, null, new object[] { pages }, null);
        string Select(string name, string path, string types = "") => (string)routes.GetMethod("Select", flags)
            .Invoke(resolver, new object[] { name, path, types, 142, 159 });
        const string gallery = "bg/btn_archieve/RL05_topic_normal_mode_view/";
        Expect("gallery", Select("btn_archieve", gallery), "mode/rl5");
        Expect("gallery different topic", Select("btn_archieve", gallery, "Torappu.UI.RoguelikeTopic.RL04.View"), null);
        Expect("other start button", Select("btn_start", "other/RL05_topic_normal_mode_view/"), null);
        Expect("unbound banner", Select("img_entry_rogue", "home/"), null);
        Expect("named banner", Select("img_entry_rogue", "home/", "home_entry_rogue_5_entry_display_2/"), "mode/rl5_2");
        Expect("ambiguous banner", Select("img_entry_rogue", "rogue_5_entry_display_3/",
            "home_entry_rogue_5_entry_display_2/"), null);
        Console.WriteLine($"ui={tested} mismatches={failures}");
        return failures;
    }
}
