# 明日方舟 PC 日服／美服离线中文工具 · 启动器 v3.0.1

> 项目作者B站主页：[繁花掠影](https://space.bilibili.com/13552115)
>
> 相关视频教程[点击此处查看](https://www.bilibili.com/video/BV1sXb96BEnB/)

[下载 v3.0.1 完整包](https://github.com/2845086683/ArknightsLocalizationToolkit/releases/download/3.0.1/ArknightsLocalizationToolkit-v3.0.1.zip) · [查看更新说明](https://github.com/2845086683/ArknightsLocalizationToolkit/releases/tag/3.0.1)

## 功能概述

本工具用于将《明日方舟》Windows PC 日服（JP）或美服（EN）的游戏内文本映射为简体中文。

运行游戏时不调用翻译 API，不需要翻译 API Key，也不包含在线翻译器 DLL。发布包内置日服、美服运行时和完整词库，安装与卸载过程不需要联网、Conda 或外部 Python。

本次词库使用上游提交 `fe3f9e89b5d2`。美服有 31,226 个页面匹配范围，日服有 29,858 个。下表单独统计四份通用词典。

| 区域    | UI/i18n |  数据表 |    剧情 | 格式匹配 |    合计 | 碰撞源（已排除） | 严格格式错误 |
| ------- | ------: | ------: | ------: | -------: | ------: | ---------------: | -----------: |
| EN → zh |   2,327 | 121,833 | 359,354 |       36 | 483,550 |            7,075 |            0 |
| JP → zh |   2,255 | 119,835 | 373,283 |       36 | 495,409 |            5,737 |            0 |

## 系统要求

普通用户只安装内置词库时：

- Windows 10/11 64 位。
- 已安装并已下载完整游戏资源的最新明日方舟 Windows PC 美服或日服客户端。
- 安装、修复或卸载前必须彻底退出 `Arknights.exe`。
- 解压完整发布包；不要只复制启动器 EXE。官方与自建词库统一存放在 `runtime` 文件夹中。

维护者更新并生成词库时还需要：

- **Git、Anaconda 或 Miniconda**，以及可访问所列公开仓库的网络。
- 数 GB 临时磁盘空间；构建环境默认保存在项目内的 `.conda-env`，缓存和检出保存在 `cache`、`vendor`。
- 完整发布包或源码目录。

## 快速使用

### 1. 启动工具

将 Release 附件 `ArknightsLocalizationToolkit-v3.0.1.zip` 完整解压到独立目录，双击 `明日方舟汉化启动器.exe`。GitHub 自动生成的 Source code 压缩包缺少完整运行时。

从旧版或预览版升级后，请退出游戏，确认区服和客户端路径，再点一次 **安装 / 修复并启动**。启动器和游戏目录分别更新。若发现旧版 BepInEx，点击「仅启动游戏」也会先提示修复。启动器会安装新版插件，并为 Unity 2021.3.39 提供本地基础库。首次生成程序集需要几分钟，完成后会复用缓存。

首页显示当前客户端的汉化状态、所选词库和更新提示。左侧栏目可在同一窗口切换，也可按 `Ctrl+1` 到 `Ctrl+6`。需要确认的操作显示在窗口底部，按 `Esc` 或切换栏目即可取消待确认的操作。

直接在线更新词库和软件无需 Conda 或 Git 环境。只有“维护工具”中的“重建词库”需要构建环境。

### 2. 选择客户端

在“游戏启动”中点击“浏览文件”，选择对应客户端目录中的 `Arknights.exe`。常见路径如下

```text
C:\YostarGames\Arknights_EN\Arknights.exe
C:\YostarGames\Arknights_JP\Arknights.exe
```

启动器通常会根据路径自动识别美服或日服；识别失败时可手动选择 `EN` 或 `JP`。

“当前词库”只列出所选区服的词库，双服分别记住选择。可在“词库管理”中点击“导入词库”导入包含 `ARKLOCALIZER_MANIFEST.json` 的完整词库目录，或将它放到 `runtime` 下再刷新。每份词库的 `WORDLIBRARY.json` 保存持久 UUID、名称、区服和可选 Git 来源；改文件夹名称不会改变 ID，重复 ID 会明确报错。支持导入本地重建词库并保留选择。

### 3. 扫描并安装

1. 确认游戏已经完全退出。
2. 点击“扫描客户端”，确认状态为“原版客户端 / 待安装”。
3. 若直接使用随包词表，点击“安装 / 修复并启动”。
4. 阅读确认信息后继续；工具会校验运行时、备份冲突文件、安装汉化并启动游戏。

本工具采用关闭游戏后部署 UnityDoorstop/BepInEx/XUnity 文件的持久加载方式。首次成功安装后，直接运行原来的 `Arknights.exe` 也会加载汉化；仍建议从本启动器进入，以便及时发现文件缺失或被游戏更新覆盖。

## 按钮说明

| 按钮 | 作用 |
| --- | --- |
| 维护工具 → 初始化环境 | 创建项目内 Python 3.12 环境，安装依赖，下载并校验固定版本组件，克隆/更新公开数据和 Schema。 |
| 扫描客户端 | 读取资源数量、游戏进程和汉化状态，不修改游戏文件。 |
| 维护工具 → 重建词库 | 根据公开游戏数据重建、校验词库，并封装新的离线运行时。 |
| 更新中心 | 查看检查结果、单独更新词库或更新软件并重启。 |
| 更新设置 | 分别设置启动时的词库和软件检查，配置下载来源、镜像前缀和代理。 |
| 执行记录 | 查看本次启动的任务进度、错误详情和备份路径。 |
| 词库管理 → 打开目录 | 打开统一的 `runtime` 文件夹。 |
| 安装 / 修复并启动 | 校验并持久安装当前区域运行时，然后启动游戏。 |
| 仅启动游戏 | 不修改文件，只启动已经选定的客户端。 |
| 维护工具 → 卸载汉化 | 按安装清单恢复备份，并移除仍与本工具哈希一致的新增文件。 |

## 在线更新与词库重建

### 图形界面（推荐）

默认启动后在后台检查词库和软件，检查失败时仍可离线安装和启动。可在“更新设置”中分别关闭这两项检查。

- **更新当前词库**　首页点击“检查更新”。有匹配更新时，按钮会变成“更新词库”。更新完成后退出游戏，再点“安装 / 修复并启动”应用到客户端。
- **更新其他词库**　进入“更新中心”，选择对应区服和“更新目标”，点击“更新此词库”。更新目标独立于首页的词库选择。线上缺少本地词库已有的活动或玩法数据时，更新中心会显示原因并跳过该版本。
- **更新软件**　在“更新中心”点击“更新软件并重启”，在底部确认下载。

普通解压目录即可更新，不需要 `.git`、本地 Origin、Git 程序或源码。更新仓库地址内置于启动器；从桌面快捷方式或其他工作目录启动也使用同一来源。

当 `raw.githubusercontent.com` 无法连接或解析时，词库会改用 GitHub 文件接口读取同一提交的清单和文件，下载校验规则不变。

“更新连接”支持三种模式：默认“自动”优先使用填写的代理，留空时读取系统代理；代理连接失败后不使用代理重试当前来源。“不使用代理”忽略填写值及系统/环境代理。“仅使用填写的代理”严格使用该地址，失败时提示修正，不切换直连。软件不会修改 Windows 的代理设置。出现 `WinError 10061` 时通常是连接目标拒绝请求，例如本机代理未启动，与目录是否关联 Git 无关。

如需生成连接诊断报告，可运行 `明日方舟汉化启动器.exe --check-updates 更新检查.json`；它使用相同更新流程，仅检查并写入报告，不下载更新或修改游戏。

- **词库更新**　v3 页面词库从默认分支的 `wordlibraries/v3/en` 或 `wordlibraries/v3/jp` 读取清单，锁定同一提交，只下载四份通用词典及 `pages.json.gz` 中有变化的文件。[GitHub Actions](https://github.com/2845086683/ArknightsLocalizationToolkit/actions/workflows/update-wordlibraries.yml) 计划在北京时间每天零点检查游戏数据，按区服独立构建并校验。旧版官方词库已从主分支移除，旧版用户请通过软件更新升级。自建词库保留独立来源。
- **软件更新**　启动器检查正式 Release。使用 `preview` 词库的预览包也可升级到同版本号的正式包。更新时下载唯一的 `ArknightsLocalizationToolkit*.zip`，核对 GitHub 返回的 SHA-256。退出后替换完整 Release 中的启动器、代码和构建工具，以及双服官方词库（包含翻译文本）；官方库按固定 ID 识别，改名后仍能更新。自建词库全部文件保持不变，用户配置、构建环境及缓存保留。代码目录整体替换，移除已废弃的旧模块。已有游戏文件需要再点“安装 / 修复并启动”才会更新。
- **来源可切换**：支持 GitHub 直连或 GitHub 镜像。预填 `https://gh-proxy.com/`；镜像地址可随时改成其他 HTTPS 前缀。HTTP(S) 代理也在“更新连接”栏目设置。
- **失败恢复**：下载到临时目录并逐文件校验后才替换；词库旧版保存在 `runtime/.backups`。软件更新保留 EXE 的 `.previous` 备份，代码与官方词库备份、安装计划和日志位于 `work/updates`；安装失败会恢复已经替换的文件及目录。

### 从公开游戏数据重建（维护功能）

1. 完全退出 `Arknights.exe`，在启动器中选择要更新的美服或日服客户端，并确认区域为 `EN` 或 `JP`。
2. 如果访问 GitHub 需要代理，在“更新设置”的代理栏填写例如 `http://127.0.0.1:7890`；不需要时留空。镜像选项只用于在线更新，不改写维护工具的 Git 远端。
3. 第一次维护时通过“维护工具”点击“初始化环境”。工具会在项目内创建 `.conda-env`、安装 `requirements.txt`、下载并校验固定版本组件，并初始化公开数据、Schema 和解析参考仓库。
4. 勾选“重建前更新数据仓库”，点击“重建词库”。工具会对齐公开的多服数据，过滤冲突，校验词表并封装运行时。
5. 中间结果位于 `work\builds\区域-时间\`，其中包含 `pack` 和 `pack-validation.json`。完整运行时位于 `runtime\区域-时间\`，启动器会分配 ID、加入列表并选中它。
6. 关闭游戏后点击“安装 / 修复并启动”，实机检查新增干员信息、剧情内容、活动界面等。另一服务器需要切换区域和客户端后分别重建。

若只想使用随包正式词库，不需要执行以上初始化和重建步骤。

### 命令行完整流程

以下命令在项目根目录的 PowerShell 中执行。示例为美服；日服将 `$Locale` 改为 `jp`，并修改 `$GameDir` 为你的实际游戏目录。

首次初始化：

```powershell
conda create --yes --prefix .conda-env python=3.12
.\.conda-env\python.exe -m pip install --requirement requirements.txt
.\.conda-env\python.exe -m arklocalizer.cli prepare-components
.\.conda-env\python.exe -m arklocalizer.cli update-data
.\.conda-env\python.exe -m arklocalizer.cli doctor
```

需要代理时，在 `prepare-components` 和 `update-data` 后追加 `--proxy http://127.0.0.1:7890`。后续每次客户端或公开数据更新后执行：

```powershell
$Project = (Get-Location).Path
$Python = Join-Path $Project ".conda-env\python.exe"
$Locale = "en"
$GameDir = "C:\YostarGames\Arknights_EN"
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$BuildRoot = Join-Path $Project ("work\builds\{0}-{1}" -f $Locale, $Stamp)
$Runtime = Join-Path $Project ("runtime\{0}-{1}" -f $Locale, $Stamp)

& $Python -m arklocalizer.cli update-data
& $Python -m arklocalizer.cli extract-client --game-dir $GameDir --scope tables --output (Join-Path $BuildRoot "client-tables")
& $Python -m arklocalizer.cli extract-client --game-dir $GameDir --scope story --output (Join-Path $BuildRoot "client-story")
& $Python -m arklocalizer.cli build-pack --locale $Locale --local-source-root (Join-Path $BuildRoot "client-tables\decoded\dyn") --local-story-root (Join-Path $BuildRoot "client-story\decoded\dyn") --output (Join-Path $BuildRoot "pack")
& $Python -m arklocalizer.cli validate-pack --pack (Join-Path $BuildRoot "pack") --report (Join-Path $BuildRoot "pack-validation.json")
& $Python -m arklocalizer.cli stage-runtime --locale $Locale --pack (Join-Path $BuildRoot "pack") --output $Runtime
```

确认 `pack-validation.json` 中 `ok` 为 `true` 后，可直接安装本次结果：

```powershell
& $Python -m arklocalizer.cli install --stage $Runtime --game-dir $GameDir --apply --summary
```

如果只需要根据最新公开仓库重建词库，可省略两条 `extract-client` 命令，并从 `build-pack` 中移除 `--local-source-root`、`--local-story-root`；不过游戏刚更新时，保留客户端提取结果能覆盖尚未进入公开仓库的新文本。

## 从旧版升级后仍无法启动

如果本次启动的 `BepInEx/LogOutput.log` 首行显示 `be.697`，请退出游戏，核对启动器选择的 `Arknights.exe`。选中对应区服的「页面汉化 3.0.0」，点击「安装 / 修复并启动」。修复成功后新日志首行应为 `be.793`。本次启动器补丁版本为 3.0.1，词库版本仍为 3.0.0。

如果只看到旧词库，请把 Release 完整 ZIP 解压到新目录后再操作。更新词库只替换数据，无法替换游戏目录中的旧加载器。

## 游戏更新后的处理

小型更新后，可以先关闭游戏，点击“扫描客户端”。

- 状态仍为“离线汉化已安装”：可以正常启动。
- 状态为“汉化需要修复”：点击“安装 / 修复并启动”。
- 客户端文本或活动内容已明显更新：获取与新版客户端匹配的新发布包，再执行修复。
- 状态为“检测到外部注入”：不要混装两套加载器。建议先通过客户端校验/重装恢复原版，再使用本工具。

## 卸载与恢复

1. 完全退出游戏。
2. 在启动器中选择原来的 `Arknights.exe`。
3. 进入“维护工具”，点击“卸载汉化”并在底部确认。

安装时被替换的文件备份在游戏目录：

```text
.arklocalizer-backup\安装时间戳
```

安装记录为：

```text
ArknightsLocalizationToolkit.install.json
```

卸载器只会删除哈希仍与本工具安装版本一致的文件。如果文件在安装后被其他程序修改，会标记为 `skip_modified` 并保留，避免误删。

## 配置文件和环境变量

图形启动器配置和安装/卸载报告默认保存在：

```text
%LOCALAPPDATA%\ArknightsLocalizationToolkit\launcher.json
%LOCALAPPDATA%\ArknightsLocalizationToolkit\reports\
```

支持以下环境变量：

| 环境变量 | 用途 |
| --- | --- |
| `ARKLOCALIZER_HOME` | 工具根目录。 |
| `ARKLOCALIZER_CONFIG` | 自定义启动器配置文件路径。 |
| `ARKLOCALIZER_GAME_EXE` | `Arknights.exe` 完整路径。 |
| `ARKLOCALIZER_LOCALE` | 区域，值为 `en` 或 `jp`。 |
| `ARKLOCALIZER_PROXY` | 构建时使用的 HTTP(S) 代理，例如 `http://127.0.0.1:7890`。 |

## 使用的第三方项目

感谢以下开源项目和公开数据仓库。本工具只在对应功能范围内使用或参考它们；各项目的版权和许可仍归原作者及贡献者所有。

| 项目 | 本工具中的用途 |
| --- | --- |
| [Ark-Unpacker](https://github.com/isHarryh/Ark-Unpacker) | LZ4AK、PC 客户端路径和动态数据解析参考。 |
| [ArknightsFlatbuffers](https://github.com/ArknightsAssets/ArknightsFlatbuffers) | Yostar/CN/TW 动态表 FlatBuffers Schema。 |
| [ArknightsGamedata](https://github.com/ArknightsAssets/ArknightsGamedata) | EN/JP/CN 公开数据，用于稳定键和中文目标文本对齐。 |
| [BepInEx](https://github.com/BepInEx/BepInEx) | Unity IL2CPP 插件加载运行时。 |
| [XUnity.AutoTranslator](https://github.com/bbepis/XUnity.AutoTranslator) | Unity UGUI/TextMeshPro 文本挂接和离线静态词表加载。 |
| [FlatBuffers](https://github.com/google/flatbuffers) | 使用 `flatc.exe` 把二进制表转换为 JSON。 |
