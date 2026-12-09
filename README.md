<p align="center">
  <img src="docs/screenshots/banner.png" alt="模组工坊" width="820">
</p>

<p align="center">
  <a href="https://github.com/198agk/AoE2DEModWorkshop/releases/latest"><img src="https://img.shields.io/github/v/release/198agk/AoE2DEModWorkshop?sort=semver&style=flat-square&color=2dd4bf&label=%E6%9C%80%E6%96%B0%E7%89%88" alt="最新版"></a>
  <img src="https://img.shields.io/badge/%E5%B9%B3%E5%8F%B0-Windows%2010%20%2F%2011-0078d4?style=flat-square&logo=windows" alt="平台">
  <img src="https://img.shields.io/badge/Python-3.12%20%E5%86%85%E7%BD%AE-3776ab?style=flat-square&logo=python" alt="Python">
  <img src="https://img.shields.io/badge/%E8%AE%B8%E5%8F%AF-PolyForm%20NC%201.0.0-green?style=flat-square" alt="许可">
</p>

<p align="center">
  <b>用一句中文，改一份数据，生成一个能装进游戏的模组。</b>
</p>

<p align="center">
  <a href="#一主页"><img src="docs/screenshots/column/02-home.png" alt="模组工坊首页" width="88%"></a>
</p>

<p align="center">
  <a href="https://www.bilibili.com/opus/1279875150144077829">B 站专栏</a>
</p>

---

## 序言

![标题](docs/screenshots/column/01-title.png)

这是一款用于制作《帝国时代2决定版》**模组**的**工具**。

本软件借 AI 协助开发，模型是 **Deepseek-V4.1-Flash-1017**。

目前大多数功能都处于**半成品阶段**。

需要更多测试数据和反馈报告，才能持续优化完善工具。

**欢迎试用！**

---

## 下载

[GitHub-Releases](https://github.com/198agk/AoE2DEModWorkshop/releases/latest)

| 文件 | 怎么用 |
| --- | --- |
| 安装包：`AoE2DEModWorkshop-x.x.x-setup.exe` | 双击，下一步。装到 `%LOCALAPPDATA%\Programs\AoE2ModWorkshop`，自带 Python 3.12，不需要管理员权限，卸载在「设置 → 应用」里 |
| 解压包：`AoE2DEModWorkshop-x.x.x.zip` | 解压，双击目录里的 `AoE2 DE Mod Workshop.exe` |

文件名里的号码跟着版本走，认准 Releases 页上最新的那个。

装好之后还要在游戏里自己选一次，否则改动不生效：进「**单人游戏 → 创建游戏**」，在设置画面里找到「数据模组：」那一项，从下拉框里挑本软件生成的那个。**它不是「模组」界面里的开关**，别在那里找，翻穿了也没有。

这个仓库装的是**源码**，不是给人拿去跑的东西：要用工坊请用上面两个文件。

---

## 一、主页

![主页](docs/screenshots/column/02-home.png)

首页可观看最新的公告和新闻，**右上角**有翻译和刷新功能按钮。

---

## 二、模组页

### 1、选择打开 dat 数据文件

![选择数据模组](docs/screenshots/column/03-select-dat.png)

![更改模组简介](docs/screenshots/column/04-edit-info.png)

工具是**自动读取** local/subscribed 文件夹内的 **dat** 的，也可以**自选 dat** 文件来打开，保存是自动存入 local 文件夹，可另存为换名字就不会直接替换原文件夹了，**建议**最好**单独备份**一下。

### 2、列表视图

![切换视图](docs/screenshots/column/05-switch-view.png)

![设置默认视图](docs/screenshots/column/06-default-view.png)

![可拖拽排序优先级](docs/screenshots/column/07-drag-order.gif)

可以切换成文字列表和图文列表，同时可以**拖拽**操作来更换**优先级**顺序，同步游戏内列表优先级。

### 3、一键自动更新模组

![自动更新模组](docs/screenshots/column/08-auto-update.png)

模组页往下拉，可以看到「**自检更新模组**」按钮，此功能自动查询本地 local/subscribed 文件夹内的数据模组，可**一键**自检模组内容，选择模组，即可**一键**将旧版本模组**更新**倒最新官方数据上。

（目前工具内整合了共 54 份官方数据，跨 11 代记录格式，2019-10-18 至 2026-10-27）——**（这玩意费了我好大劲！！！）**

（**原理**：通过与旧模组相同的数据进行对比，识别额外内容并迁移至新版本数据，要是旧模组在官方自己数据内容上修改的，工具是不会移植这些内容的，移植建立在官方原数据的地基上，请自行小做调整——**PS：**工具会自动增加 5000 格空白占位符以便后续整理）

---

## 三、线上创意工坊

![未登录状态](docs/screenshots/column/09-online-out.png)

![已登录状态](docs/screenshots/column/10-online-in.png)

此页可提供线上创意工坊的阅览功能，**右上角**有翻译和刷新功能按钮，因为官方的创意工坊不登陆不给看，所以需要登录账号，**仅本地保存**，不存 cookie，每次关闭都得重新登录，以免被扣上盗号的名义。

源于：<https://www.ageofempires.com/mods/>

---

## 四、编辑器

![编辑器各种介绍](docs/screenshots/column/11-editor.png)

![一键全览](docs/screenshots/column/12-overview.png)

![操作介绍](docs/screenshots/column/13-editor-ops.png)

这个，你怎么用 AGE3 的，这你就怎么用吧，总的说数据内容的编辑全是通过修改 id 来用的，具体 id 解析找资料吧。改动后请记得保存，可撤回或者直接重置全部改动，更多内容请自行摸索。

![多窗口拖拽操作](docs/screenshots/column/14-multiwindow.gif)

上图是一个额外的小功能，可以多开，并且在不同的 dat 之间进行**拖拽**复制粘贴，最好等加载完了再操作，不然会有延迟。

（此功能测试阶段，尚不能确保正常运作）

这张表跟 AGE3 一样按 id 走。编辑器共 13 个页签：

| 页签 | 记录数 | 字段 |
|---|---|---|
| 单位 | 挑选器 1,651 个；文件里 136,861 条（63 文明各一份） | 190 |
| 科技 | 1,510 条 | 34 |
| 图形 | 20,883 条 | 26 |
| 音效 | 930 条 | 5 |
| 效果 | 1,500 条 / 55,500 个数字 | 2 + 命令 5 槽 |
| 地形 | 200 条 | 19 |
| 通行 | 54 条 | 670 |
| 颜色 | 16 条 | 9 |
| 单位任务 | 2,329 条 | 32 |
| 文明 | 63 条 | 608 |
| 地图块 | 1 条 | 25 |
| 全局数值 | 7 条 | 1 |
| 科技树 | 550 条 | 44 到 66 |

改不动 id 也不要紧，一句话也能改 —— 15 个意图，一句话里可以有好几件事：

<details>
<summary>能做的事（15 个意图）</summary>

```
把不列颠村民的血量改成 1000
照织布机做一个新科技，叫铁匠学徒的手艺，研究时间 10，放在第 3 格
把锻造和步兵鳞甲做成只能研究其中一个
```

| 说人话 | 意图 | 写哪里 |
|---|---|---|
| 改血量 / 攻击 / 护甲 / 移速 / 视野 | `unit.stat` | `.dat` |
| 改某单位对某类目标的攻击或护甲 | `unit.attack_class` | `.dat` |
| 改单位造价 | `unit.cost` | `.dat` |
| 改科技研究时间 / 造价 | `tech.research_time`、`tech.cost` | `.dat` |
| 改科技效果里的一条命令 | `tech.effect` | `.dat` |
| 让某文明能 / 不能再造某单位 | `unit.availability` | 科技树 JSON + `.dat` |
| 让某文明能 / 不能再研究某科技 | `tech.availability` | 科技树 JSON + `.dat` |
| 换掉单位的造型 | `unit.sprite` | 松散 `.sld` |
| 给单位画一张新图 | `unit.art` | 松散 `.sld` |
| 照现成单位做一个新单位 | `unit.create` | `.dat` + 文本 mod |
| 几项科技只能研究其中一个 | `tech.toggle_group` | JSON + `.dat` |
| 做一项游戏里没有的科技 | `tech.create` | `.dat` + 文本 mod |
| 开局时把某单位换成另一个 | `unit.replace_on_map` | `objreplacement.json` + `.dat` |
| 把单位挪到命令卡另一格 | `unit.card_move` | `.dat` |

</details>

---

## 五、更换模型

![模型](docs/screenshots/column/15-model.png)

更好的查看和更换单位图片模型的功能。

（此功能测试阶段，尚不能确保正常运作）

---

## 六、命令面板

![命令面板](docs/screenshots/column/16-cards1.png)

![命令面板 2](docs/screenshots/column/17-cards2.png)

这个是模拟游戏内的左下角操作窗口的，同样是读取数据内的按钮编号等信息，可以更加直观的查看和修改，补充了个**伪翻页**功能，理论上可以实现**无限页数**。（伪翻译功能**参考**请看 **naga1v8** 的**文联车**）

（此功能测试阶段，尚不能确保正常运作）

---

## 七、AI 脚本、XS 脚本、游戏本体——百科全书 Wiki

![AI 脚本百科](docs/screenshots/column/18-wiki-ai.png)

![XS 脚本百科](docs/screenshots/column/19-wiki-xs.png)

![游戏本体百科](docs/screenshots/column/20-wiki-game.png)

全能百科全书 Wiki，内容**不能确保百分百正确**，好用程度也未知，暂时塞进去先再说。

（此功能测试阶段，尚不能确保正常运作）

---

## 八、科技树

![科技树](docs/screenshots/column/21-techtree.png)

这个就不多介绍了，和游戏里一样的，方便查阅信息用，**窗口**可随意**缩放**，按住 Ctrl+鼠标滚轮即可。

---

## 九、文明联盟参考攻略

![文明联盟参考攻略](docs/screenshots/column/22-lian.png)

此面板是供文联玩家**参考**使用**攻略**，有各种流派推荐点法。

---

## 十、设置&关于

![设置页 1](docs/screenshots/column/23-settings1.png)

![设置页 2](docs/screenshots/column/24-settings2.png)

![关于](docs/screenshots/column/25-about.png)

设置和关于页就不多介绍了，自己看，**多尝试**。

AI 那条口的地址、模型名和密钥在「设置」里填，也认三个环境变量。**密钥只存在本机的一个用户文件里**，不上传、不进仓库、不写进模组：

```powershell
$env:AOE2MOD_AI_BASE  = 'https://api.openai.com/v1'
$env:AOE2MOD_AI_KEY   = 'sk-...'
$env:AOE2MOD_AI_MODEL = 'gpt-4o-mini'
```

---

## 十一、升龙拳——秘籍&修改器（彩蛋）

![升龙拳-秘籍](docs/screenshots/column/26-shenglong-cheats.png)

![升龙拳-修改器 1](docs/screenshots/column/27-shenglong-trainer1.png)

![升龙拳-修改器 2](docs/screenshots/column/28-shenglong-trainer2.png)

此功能是额外的**彩蛋**，配备了快捷复制**秘籍**和**修改器**功能。修改器功能**仅限单人模式**。**使用即同意**以下准则：出现的任何情况都**与本工具、开发者和官方无关**。成就相关开关默认关着；自己打开的，成就取得与账号**后果自负**。

介绍和教程：先进入**单人**游戏对局，然后在大标题下面查看是否连上了游戏，一般是会自动连接的，如果没有请手动连接一下。

只着重介绍几个功能，别的普通功能就字面意思，看不懂自己去墙角流口水。

**成就结算**。此功能可以支持**开数据模组**的**单人对局**，以及**战役**，开了之后，游戏结算时就不会有弹窗【由于在此游戏中使用了作弊码，因此成就没有增长】。理论上不影响成就获取，因为我大多数成就都有了，所以没这么测这个。**战役徽章**也可以获取。**效果如下图：**

![试例 A](docs/screenshots/column/29-sample-a.png)

![试例 B](docs/screenshots/column/30-sample-b.png)

**PS：**不要一直开着功能，最好开一下就关，有时会出现崩溃或者各种情况，就是被逆天的单机反作弊检测到了。以前怎么用风灵月影的，现在就怎么用升龙拳。

你说你不知道怎么**找彩蛋**来打开升龙拳，**请看下面：**

**（彩蛋提示：看板娘会告诉你的）**

（或者可以通过**赞助**来**直接**获得**解锁办法**，赞助全属**自愿**，我从未打算以此功能作为特点宣传，起初我甚至连宣传和提示都不想写，毕竟是彩蛋，彩蛋就是得自己去找和发现的才有意思的对吧。而且做这种功能的**风险性**是**巨大的**，以及各种**未知的情况**发生，出什么问题总有可能会被被找茬甚至什么更严重的，所以请管好自己的言行举止，发生的一切**后果自负**）

---

## 最后声明

1. 工具还在测试阶段、快速迭代。
2. 有问题开 [issue](https://github.com/198agk/AoE2DEModWorkshop/issues)，或者私信联系到我，请带上截图或录屏，说明白具体起因经过结果。
3. 软件读写都在本地，不联网，不上传。
4. 完全免费、源码公开。
5. 如果你是花钱买到的，请立即退款并投诉举报。作者没有、也不会出售这款工具。
6. **禁止**：任何商业用途 —— 收费下载、付费网盘、会员专享、付费整合包、收费群、代购、二手转卖、加密压缩包、企业生产使用等等。以及任何盗版修改行为和未经授权的行为。
7. 二次发布分发须在 README 与产品「关于」页写明原作者与[作者主页链接](https://github.com/198agk)
8. 游戏素材不在许可范围内：本工具不分发游戏素材。

---

## 许可与使用条款

**代码许可**：PolyForm Noncommercial License 1.0.0，全文在 [LICENSE](LICENSE)。它不是开源许可，是「源码公开但不可商用」。

**署名**：二次发布（含改版、换皮、整合包）必须在本仓库 README 与产品「关于」页写明原作者 **RemonBo** 与 <https://github.com/198agk>，不得删改署名后再发。这一条是 LICENSE 之外作者另行要求的条件。

**第三方组件**：发布包里带的 CPython、bottle、pythonnet、pywebview、Tauri、WebView2、OpenSSL 等各自有自己的许可，逐条列在 [NOTICE](NOTICE)。MIT / BSD / Apache 类许可要求保留版权声明，**分发时必须连带 LICENSE 与 NOTICE 一起给出去**，删掉即为违约。

**游戏素材**：本工具不包含、不分发《帝国时代 2：决定版》的任何素材、文本、图标与数据。它只读你本机已有的文件，那些内容的版权属于 Microsoft / World's Edge / Forgotten Empires。

**商标**：本工具是非官方作品，与上述权利人无隶属、无授权、无背书关系。

**免责**：工具按现状提供，不附带任何担保。存档损坏、模组冲突、联机不同步、成就失效、账号处罚，风险与后果都由使用者承担。每次保存前工具会留一份原文件副本，但仍请自行备份 `resources/_common/dat`。

---

## 防倒卖与防改包

这工具免费、源码公开，所以挡不住有人把源码拿走。挡得住的是**卖掉它**这件事本身。

**唯一的官方发布渠道**是作者的 GitHub Releases（<https://github.com/198agk/AoE2DEModWorkshop/releases>）。爱发电与 B 站只在「关于」页作为赞助与联系入口出现，**从不作为下载渠道**。

如果你花钱买到了这份工具，请立即退款并向平台投诉：作者没有、也不会出售它，任何收费下载、付费网盘、会员专享、付费整合包、收费群、代购、二手转卖、加密压缩包，都不是作者本人。

**改包会当场报废**。发布包带有逐文件 SHA-256 清单与 Ed25519 签名（`app/runtime/manifest.json`），启动时校验；改动 `.pyp`、`engine.pak` 或 `index.html` 里任意一个字节，下次启动直接拒绝运行。「解包改个名字再发」这条路走不通。

**每份副本带可追溯编号**。发布副本在「关于」页、生成的模组 `info.json`、以及日志里都带同一个 10 位编号，由购买者标识派生。谁流出去的，编号能指回谁。编号被抹掉同样会让签名校验失败。

**窗口顶部与「关于」页常年写着作者名 RemonBo**。任何看不到这个名字、或写着别人的版本，都不是原版。

发现倒卖可直接开 [issue](https://github.com/198agk/AoE2DEModWorkshop/issues) 举报，或在 B 站私信。

<details>
<summary>已知做不到什么</summary>

- **「变灰」做不到**，禁科技的表现是按钮消失。
- **新科技不进科技树面板**，它出现在研究卡上。
- **改不动渲染器**，能换的是磁盘上的图片与布局文件。
- **同一文件夹里 `.dat` 与 `widgetui` 只有一个生效**，工具会拆成两个 mod，两个都要勾上。

每条的实测记录在 [RELEASE.md](RELEASE.md)。

</details>

---

---

## 隐私与联系

**不联网、不上传、不遥测。** 改动写在本机 `.dat` 的副本上，卸载 = 删一个文件夹。

会往外走的只有三处，都在你的操作下才会发生：

| 什么时候 | 发到哪里 | 发什么 |
| --- | --- | --- |
| 「检查更新」/ 启动时查新版 | GitHub Releases | 版本号与平台，不带任何本机数据 |
| 「线上工坊」登录后搜模组 | `ageofempires.com` | 你输入的搜索词与登录态 |
| 你配了大模型接口并用角落助手 | 你自己填的那个端点 | 你那一句话 |

**账号密码只存本机内存，不写盘、不存 cookie**，关掉工具即失效。AI 接口的密钥只存本机的一个用户文件里，不进仓库、不写进模组。

**联系方式**：开 [issue](https://github.com/198agk/AoE2DEModWorkshop/issues)（推荐，能贴图能追踪），或 B 站私信 <https://space.bilibili.com/6978282>。报问题请带截图或录屏，说清在哪个页签、哪一步。群里流传的版本不代表这里。

---

## ☕ 请我喝杯咖啡

如果【AoE2DEModWorkshop】帮你省下了不少时间，不妨请开发者喝杯咖啡吧！

你的支持是我持续更新的最大动力！💖

爱发电：<https://afdian.com/a/RemonBo>

<a href="https://afdian.com/a/RemonBo"><img src="https://img.shields.io/badge/%E5%9C%A8%E7%88%B1%E5%8F%91%E7%94%B5%E6%94%AF%E6%8C%81%E6%88%91-946ce6?style=for-the-badge&logoColor=white" alt="在爱发电支持我"></a>

---

## 致谢

[genieutils](https://github.com/SiegeEngineers/genie-rs) 与社区版 Advanced Genie Editor。

<details>
<summary>开发</summary>

本软件借 AI 开发：方向和验收由人来做，模型是 **Deepseek-V4.1-Flash**。

需要 Python 3.10+。改完这样验：

```powershell
python -X utf8 -u '_probe\run_suites.py'    # 252 条快套件，约 100 分钟
python -X utf8 -u '_probe\run_long.py'      # 17 条长套件，约 2.8 小时
```

发版：版本号写成三段 `大.中.小`（`1.7.0`、`1.8.0`），只有小号是 0 的才发，平时改代码只动小号不发布。
`python -X utf8 _probe\publish_release.py` 会拒绝其它号码，发布后只留最近三个发行，
剪掉的说明按顺序记在 [docs/CHANGELOG.md](docs/CHANGELOG.md)。

两条环境铁律：

1. `aoe2mod/dat/{parser,writer,locate}.py` 是 **vendored** —— 直接改无效，下次 `tools\sync_engine.py`
   会覆盖。要改就改 `_probe/datparse/` 与 `_probe/serializer/` 里的源，再跑一次同步。
2. 超过几句话的 Python 不要内联在 shell 里（here-string 会吞引号），写成 `.py` 再跑。

**它只会把你说的话换成这个工具认得的句子**，不产生任何改动：句子仍然要过「读一下」那一关、
仍然要看预览能不能构建。

</details>
