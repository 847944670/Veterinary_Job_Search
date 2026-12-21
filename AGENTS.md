# AGENTS.md — 兽医博士就业信息收集网站

> **维护规则（用户 2026-12-15 指定）**：之后每一次对话的进展，都必须沉淀到本文件的「进展日志」章节。
> 每次追加一个带日期的条目，写清楚「本次做了什么 / 关键结论 / 产出文件 / 待办」。
> 只追加，不覆盖历史条目。本文件是项目级 Agent 上下文入口，任何会话开始都应先读它。

---

## 一、项目目标

做一个兽医博士就业求职信息收集网站，多维度覆盖：高校、企业（国企/外企）、实验室、薪资待遇、任职要求、网上口碑。
核心价值不是聚合 JD（官网 JD 谁都能爬），而是「谁去了、拿了多少、待得怎么样」的经历/口碑数据。

## 二、数据源分层

| 层 | 来源 | 定位 |
|---|---|---|
| L1 官方一手 | 高校人事处、农科院、中科院、农业农村部、海关、动保企业官网、博后站 | 岗位库主源，可信度最高 |
| L2 聚合站 | 高校人才网、博士人才网、Boss/猎聘 | 补充，需去重 |
| L3 UGC | 元宝搜索捞到的今日头条/新浪/中国农网经历帖 | 口碑/经历主源 |
| L4 自采 | 用户投稿表单 + 人工复核 | 独有资产，质量最高 |

**合规结论**：不规模化抓取小红书（协议/名誉权风险），改走「用户投稿 + 人工复核」主线。
公众号路线已验证不通（元宝搜索通用版索引无 `mp.weixin.qq.com`）。

## 三、架构约定

- 三层数据：`raw`（原始快照，永不改）→ `normalized`（实体对齐后）→ `curated`（人工复核后对外）
- 薪资必须拆成 `base_monthly × months + 年终 + 签字费 + 安家费 + 房补 + 科研启动费`，算两个标准指标：**首年现金** / **三年总包**；科研启动费不计入现金；保留 raw_text + 置信度
- 口碑固定六轴：薪资兑现 / 工作强度 / 成长空间 / 管理氛围 / 稳定性 / 专业匹配
- 防编造三闸门：证据句必须在原文逐字出现 + 薪资置信度分级 + 单位消歧保守（模糊标 needs_review）
- 技术栈：Next.js + FastAPI + Postgres(pgvector) + Playwright + LLM 抽取 + Metabase（规划中，尚未搭建）

## 四、关键工具与配置

### 元宝搜索（腾讯云 wsa / SearchPro）
- 域名 `wsa.tencentcloudapi.com`，Action `SearchPro`，Version `2025-05-08`，TC3-HMAC-SHA256 签名
- 实测：general 通用版；正文 `content` 直接返回（400–2500 字）；`Freshness` 精确生效；`Cnt` 上限 50；`Industry=acad` 可用；`Site` 失效、`Mode`/`Deeplinks` 仅旗舰版
- 客户端：`scripts/yuanbao_search.py`（`--minimal` / `--probe` / 自定义 query）

### LLM 抽取后端
- 旧版 `hunyuan.tencentcloudapi.com` 模型已全线迁移 TokenHub，TC3 签名鉴权能过但模型下线
- 现用 OpenAI 兼容端点：`https://tokenhub.tencentmaas.com/v1` + 新 API Key + 模型 `hy3-preview`；备选 DeepSeek
- **待办**：用户需在 `.env` 填入真实 `LLM_API_KEY`（TokenHub 或 DeepSeek）才能跑真实抽取

## 五、模块清单

| 文件 | 作用 | 状态 |
|---|---|---|
| `scripts/yuanbao_search.py` | 元宝搜索客户端 + 探针 | ✅ 跑通 |
| `scripts/keywords.py` | 关键词矩阵 215 条（P0=48/P1=74/P2=93，11 维度，含硕士/硕博） | ✅ 跑通（P0 48 条 + 硕士 30 条全跑） |
| `scripts/collect.py` | 批量采集编排（断点续跑/去重/来源统计） | ✅ 27 条 P0 全跑通 |
| `scripts/merge_raw.py` | 从磁盘原始响应全量重建 collected/stats（防重跑覆盖丢数据） | ✅ 新增 |
| `scripts/extract.py` | LLM 结构化抽取 → normalized JSONL | ✅ 自测 7 项全绿 + mock 管道跑通 |
| `scripts/build_site_data.py` / `build_site.py` | 真实数据 → 前端 JSON → 自包含 HTML（含单位类型/来源渠道分类） | ✅ 跑通 |
| `scripts/build_db.py` | data.json 落本地 SQLite（`data/portal.sqlite3`，含 agent 判定字段） | ✅ 已接入建模流程 |
| `scripts/agent_review.py` | Agent 内容识别筛选：有效 / 待复核 / 无关 + 理由 | ✅ 已接入建模流程（规则代理，LLM key 待填） |
| `scripts/qualification.py` | 任职资格提取（学历/专业/年龄/报名截止/人数）、速读关键词、专业类型统计 | ✅ 已接入建模流程 |
| `site/index.html` | 网站（9 页面，桌面左侧导航 / 手机底部 Tab，数据内联） | ✅ 含单位类型页 + 数据来源说明页 |
| `scripts/deploy_site.py` | 一键重建 + 重新部署到云端同一站点（URL 不变） | ✅ 跑通（11 秒上线） |
| `scripts/pipeline.py` | 一条命令：采集 → 建模建站 → 云端部署 → 提交推送 GitHub | ✅ 跑通（全链路 4 步 OK） |
| 云端站点 | https://37pxoe42jt6g70ml0ax.traesite.cn（Site ID `37pxoe42jt6g70ml0ax`，所有人可见） | ✅ 已上线 |
| `docs/元宝搜索接入报告.md` | API 接入与实测结论 | ✅ |
| `docs/LLM抽取说明.md` | 抽取脚本使用说明 | ✅ |
| `docs/数据源评估报告.md` | 441 条真实数据的来源分级评估 | ✅ |
| `.env` | 密钥配置（已 gitignore） | ⚠️ LLM_API_KEY 待填 |
| 本地数据库 | `data/portal.sqlite3`（SQLite，随建模自动重建） | ✅ 已落地 |
| 后端 / Postgres 落地 | — | ❌ 未开始 |

---

## 六、进展日志

### 2026-12-15

**对话 1 — 网站整体方案设计**
- 做了：数据源分层、三层数据库设计（unit / job_posting / requirement / compensation / experience / reputation 等）、四个核心页面 + Offer 对比杀手功能、MVP 四周路线
- 关键结论：核心资产是经历/口碑数据而非 JD；小红书不直接抓取，改投稿+复核；薪资拆两个标准差；口碑六轴量化；负面口碑脱敏到不可指认个人
- 产出：对话内方案（未落文件）

**对话 2 — 元宝搜索 API 接入**
- 做了：读腾讯云文档，用用户提供的 SecretId/SecretKey 接入 SearchPro，写客户端 + 探针，跑 19 次调用全部成功
- 踩坑：Authorization 头必须写 `Credential=`（非 `CredentialId=`）且必带 `SignedHeaders`
- 关键结论：正文直接返回无需二次抓取；Freshness 精确生效；**公众号命中 0 条，Site 参数通用版失效**；泛化 query 能捞到真实经历帖（替代口碑主源）
- 产出：`scripts/yuanbao_search.py`、`docs/元宝搜索接入报告.md`、`data/probe/*.json`

**对话 3 — 关键词矩阵 + LLM 抽取脚本**
- 做了：94 条关键词矩阵（9 维度）；抽取脚本实现单位消歧（19 单位别名库）、薪资口径归一、口碑六轴抽取、防编造三闸门
- 踩坑修复：`load_pages` 相对路径 `relative_to(ROOT)` 报错（已加 `.resolve()`）；测试期望值算错（已修正 + 补一次性费用用例）；旧混元模型下线（改 TokenHub 端点）
- 关键结论：旧混元已迁移 TokenHub，需用户自建 API Key；mock 模式可无 Key 跑通管道
- 产出：`scripts/keywords.py`、`scripts/extract.py`、`docs/LLM抽取说明.md`、`data/queries/keywords.json`

**对话 4 — 建立进展沉淀机制**
- 做了：按用户要求创建本 `AGENTS.md`，把历次对话进展归纳归档，确立「每次对话追加进展日志」规则
- 产出：`AGENTS.md`、项目长期记忆约定

**对话 5 — 真实采集 + 数据源评估 + 网站原型**
- 做了：写批量采集编排（断点续跑/全局去重/来源统计），跑 P0 全部 27 条关键词，返回 550 条去重后 441 条；基于真实数据做来源四级评估；做单页网站原型（5 Tab：总览/数据源评估/岗位库/薪资洞察/口碑雷达）
- 关键结论：**公众号原文命中仍为 0**，宽泛匹配 5 条逐条核实均为牧通人才网微信招聘聚合页或新闻转载参数，公众号路线证伪；来源构成=官方83/聚合161/UGC36/待核验161；58 条含薪资数据点；requirement 维度偏少需靠抽取补
- 踩坑修复：`collect.py` import 后未调 `load_env()` 导致密钥读不到（已补）；本地 JSON fetch 不稳，改为内联生成自包含 HTML（template.html + build_site.py）
- 产出：`scripts/collect.py`、`scripts/build_site_data.py`、`scripts/build_site.py`、`docs/数据源评估报告.md`、`site/index.html`（自包含 550KB）、`site/template.html`、`data/raw/20261215/*`、`data/site/data.json`
- 待办：配 LLM_API_KEY 跑真实抽取；网站接后端（Next.js+FastAPI+Postgres）；数据库落地；前端上线

**对话 6 — 补充可信公众号清单 + 网站可点击详情**
- 做了：理解修正——用户要的是「有哪些可信公众号」的关注清单，不是「API 抓到的公众号原文」（后者已证伪）。通过网络搜索核查出 6 个真实公众号（畜禽星火/国家兽医卫生/中国兽医协会/德康头条/双胞胎集团招聘/高校人才网），每个带主体、可信度分级、对博士求职价值、原文核查链接；网站新增「公众号清单」Tab，卡片可点击展开详情
- 关键结论：畜禽星火（近百所农业院校学生公益平台，每日更新硕博人才引进公告）是兽医博士求职最直接的信息源；国家兽医卫生/中国兽医协会是官方权威号；德康头条 25-35K、双胞胎博士30-40w 是企业号真实薪资线索。清单是人工核实整理的「关注对象」，非 API 抓取内容
- 产出：`data/site/wechat_accounts.json`、`site/template.html` 与 `site/index.html` 新增公众号页、JS 语法与内联数据均验证通过
- 待办：如需自动获取公众号正文，需走旗舰版或众包投稿；可继续扩充公众号清单

**对话 7 — 岗位库数据清洗 + 卡片可展开详情**
- 做了：用户反馈岗位库条目是人名、简介是网页导航垃圾、卡片点不动看不到原文。重写 `build_site_data.py`：加正文清洗（去「首页>>就业工作>>正文」「作者:阅读量:」）、人话简介生成（岗位/单位/薪资/专业/地点）、噪音过滤（9 条教授个人主页标记 isNoise）；网站岗位卡片改为点击展开详情（显示原文标题/来源站点/发布日期/命中关键词/去导航正文摘要/原文链接），加「显示噪音条目」开关
- 关键结论：441 条中有效 432 条，过滤 9 条人物主页；简介从导航垃圾变成「管培生」「博士后 · 专业:动物营养与饲料科学 · 地点:北京市海淀区」这类可读内容
- 产出：`scripts/build_site_data.py` 重写、`site/template.html` 与 `site/index.html` 岗位页重构（774KB）
- 待办：LLM 接入后可进一步抽取更精准的岗位字段与口碑证据句

**对话 8 — 数据源补齐 + 整站布局重做（2026-12-15 晚）**
- 背景：用户要「更新网址 / 保证数据来源 / 布局不合理再改一次」
- 关键发现（数据侧）：原 `collected.json` 只有 19 条关键词的 441 条结果，`job_01/02/03/05/06/08`、`aca_01/02` 共 8 条**岗位主源关键词的响应文件虽在盘上，却因 collect.py 重跑覆盖而没被合并**。已修：`collect.py` 增加断点续跑的「先载入历史」逻辑；新增 `scripts/merge_raw.py`，以磁盘上每条查询响应为唯一事实来源全量重建合并层 → **27 条关键词全部入账，返回 830 条，去重 593 条**
- 数据加工升级（`build_site_data.py` 重写）：
  - 每条记录带完整溯源字段：`url / site / date / queryId / query / priority / gradeReason`
  - 新增 `unit` 单位抽取（按标题贪婪匹配，聚合站站点名不冒充单位）、`kind` 类型（岗位/资讯/招生/口碑）
  - 简介分两类并标注来源：`briefType=structured`（字段拼装）/`sentence`（正文摘句），不再把导航垃圾当简介
  - 薪资只从正文正则提取，**附原文证据句**；按「离数字最近的口径词 + 数字后紧跟的单位说明」区分 `salary / startup / housing`，科研启动费与安家费**不计入现金**
  - 噪音判定收紧（2-3 字人名 + 个人主页特征才算噪音，企业简称白名单），新增 `offTopic` 疑似无关过滤（30 条）
- 网站重建（`site/template.html` 全量重写）：左侧固定导航 + 顶栏 + 7 个页面（总览 / 岗位库 / 薪资洞察 / 口碑雷达 / 关键词台账 / 数据来源 / 公众号清单），支持 `#hash` 直达；岗位库改「筛选条 + 列表 + 右侧详情抽屉（含采集元数据）」，不再用内联展开；新增「关键词台账」页（27 条关键词的返回/留存/留存率/公众号命中）与「数据来源」页（采集链路、接口参数、分级规则、字段口径、可复现命令、合规声明）
- 当前数字：去重 593 条 → 有效 547 条（噪音 16 / 疑似无关 30）；官方 99 / 聚合 275 / UGC 46 / 待核验 127；单位 139 个；含现金薪资证据 103 条（中位 15 万）
- 已知不足：口碑仍是关键词计数不是打分；`brief` 有部分仍从正文摘句质量一般；未标注单位的条目占比较高（标题本身无主体）；薪资证据偶有夹带导航文字
- 产出：`scripts/merge_raw.py`（新增）、`scripts/build_site_data.py`、`site/template.html`、`site/index.html`（1342KB 自包含）、`data/raw/20261215/collected.json`+`stats.json`（重建）、`data/site/data.json`
- 待办：LLM 抽取上线后替换规则提取；口碑六轴接证据句；把「关键词台账」扩到 P1/P2 关键词

**对话 9 — 澄清来源顺位 + 公众号时间口径 + 在招窗口（2026-12-15 夜）**
- 背景：用户问「第一个来源是搜索来源还是微信公众号」，并要求公众号给出名称、采集时间点、信息展示，且时间必须是今年（2026）到明年 6 月（2027-06）之前的最新内容
- 结论（已确认事实）：**第一顺位是搜索接口**（元宝 SearchPro，547 条有效数据全部来自它）；**微信公众号是第二顺位，且只是人工核验清单**，接口对 mp.weixin.qq.com 命中 0 条，直接抓原文链接返回「环境异常」（本轮 web_fetch 实测），**取不到文章发布时间**
- 做了：
  - 「数据来源」页新增**信息采集来源顺位表**：① 搜索接口（已接入，547 条）② 微信公众号（仅清单/未接入抓取，0 条）③ 用户投稿（规划中），并附「为什么不把公众号当第一来源」的说明
  - `wechat_accounts.json` 增结构化时间字段：`checkedAt`（核验时间 2026-12-15）、`latestArticleTitle`、`latestArticleDate`、`datePrecision`（month/year/null）、`timeliness`（fresh/standing/unknown）、`freshRule`（时效判断规则）；**取不到日期的明确写 null + 待核实，不编造**
  - 公众号页改造：顶部 4 个 KPI（清单数 / A 级 / 时效可确认 / 待核实）+ 卡片显示名称、类型、主体、时效标签、核验时间、内容时间；展开看最近可确认内容、时效规则、核查链接
  - 全站新增**在招窗口** `2026-01-01 ~ 2027-06-30`：每条数据算 `dateNorm / windowState(in/expired/future/unknown)`；岗位库默认只看窗口内（430 条），可切「全部时间 / 只看已过期」；窗口外打「2026 年前 · 已过期」标签；总览「最新收录」只取窗口内
  - 每条详情抽屉新增「采集时间」（批次抓取时间），与「发布日期」分开显示——回答“信息采集的时间点”
- 当前数字：有效 547 条中窗口内 430 / 已过期 113（2025 及更早）/ 日期未知 4；公众号 6 个（A 级 3，时效可确认 3，待核实 2，站点持续更新 1）
- 产出：`data/site/wechat_accounts.json`（结构化时间字段）、`scripts/build_site_data.py`（时间窗口 + fetchedAt）、`site/template.html`、`site/index.html`（1411KB）
- 待办：公众号文章发布时间若要真实获取，需换路线（人工录入/众包投稿/购买有公众号索引的搜索服务）；在招窗口的起止日期后续应改成配置项而非硬编码

**对话 10 — 高质量源直采 + 每日 22:00 定时采集（2026-12-15 深夜）**
- 背景：用户要「找几个高质量数据源，每天采集一次，每天晚上采集一次」
- 结论：搜索接口负责「广」，新增一条「一手源直采」负责「快」——白名单站点的招聘栏目每天翻一遍，拿到的是**原站发布日期**，不必等搜索索引
- 新增源清单 `scripts/sources.py`（11 个白名单 + 8 个已验证不可达）：哈兽研 / 上兽研 / 中国动物卫生与流行病学中心 / 中国兽医药品监察所 / 华中农大 / 山东农大 / 西北农林 / 吉林大学 / 四川农大 / **广东省人社厅事业单位招聘池** / 中国兽医协会
- 不可达也已实测并如实记录（不假装覆盖）：农科院官网 403、高校人才网 403、科学人才网列表空壳、南京农大 DNS 失败、扬州大学 412、华南农大人事处列表 JS 渲染、浙大动科院空页、微信公众号反爬
- 新增 `scripts/fetch_sources.py`：stdlib only（本机无 requests/bs4，全部用 urllib + 正则）；泛型 `li/tr` 块解析 + 日期从文本或 URL 兜底 + 标题清洗；兽医关键词过滤（综合高校）/ 全收（兽医类院所）/ 排除采购招标等噪音；抓正文并掐掉页头；
  产出 `data/sources/<日期>/<源>.json`、`data/site/live.json`（按 URL 去重，记 firstSeen / lastSeen / timesSeen）、`data/site/source_health.json`
- 新增 `scripts/run_daily.py` + `run_daily.bat`：直采 → 搜索刷新 → 建模 → 建站，日志 `logs/daily_YYYYMMDD.log`；`collect.py` 新增 `--batch` / `--force`（日报固定写累计批次 20261215，结果按 URL 去重累加，不覆盖历史）
- 定时：Windows 计划任务「兽医求职-每日采集」每天 **22:00** 执行 `run_daily.bat`（StartWhenAvailable，电池下也跑，超时 1 小时）；Python 用 `C:\Users\84794\AppData\Local\Programs\Python\Python313\python.exe`
- 站点改动：「数据来源」页新增**一手源直采**面板（4 个 KPI + 11 源健康表 + 不可达清单）；来源顺位表改为 4 位（①搜索 ②直采 ③公众号 ④投稿）；岗位条目与抽屉加「直采」徽标，抽屉显示首次发现时间与连续命中次数
- 当前数字：直采 34 条并入后总有效 **581 条**（搜索 547 + 直采新增 34），窗口内 463；11/11 源首轮全部正常
- 已知不足：吉林大学/西北农林/四川农大/中国兽医协会四个源当前产量为 0（栏目内容确实与兽医岗无关，如实标 0，不为凑数放宽）；尚缺 南京农大/扬州大学/华南农大（技术原因见不可达清单）

**对话 11 — 招聘城市标签 + 省/市整合 + 城市筛选（2026-12-15 深夜）**
- 背景：用户要展示「入职地点/城市」，按省、市维度整合并方便筛选，重点是广州、深圳
- 新增 `scripts/geo.py`：省 → 地级市地名库（34 个省级行政区、300+ 地级市，广东 21 市全列）+ `CITY2PROV` 反查 + `FOCUS_CITIES` 重点城市
- `build_site_data.py` 新增 `extract_geo()`，五级优先级（依据写进 `geoSource` 供核验）：
  1) 正文明确「工作地点/工作城市/地址：」字段 → 2) 已知单位驻地映射（高校主校区/院所/企业，40+ 条）→ 3) 单位名含地名（温州大学、扬州大学）→ 4) 标题地名 → 5) 正文地名（要求出现≥2 次或落在地址句，单次擦边不算）→ 否则只到省 → 否则「未定位」，**不按省硬套省会**
- 每条新增字段：`city / province / geoSource / geoEvidence / cityList（文中最多 5 个城市）/ multiCity`
  多地点招聘（≥3 城市各出现≥2 次）标 `multiCity`，筛选按 `cityList` 任一命中，不只认主城市
- 站点改动：
  - 新增页面「**地域分布**」：4 个 KPI（已定位 / 广州 / 深圳 / 广东全省）+ 广东省内 21 市条形图 + 全国省份 TOP15 条形图 + 城市台账（条目 / 窗口内 / 一键筛选）
  - 岗位库：新增「全部省份」「全部城市」两个下拉 + 快捷 chips（全部地区 / 广州 / 深圳 / 广东全省 / 北京 / 上海，带条数），每行标题下第一项就是 📍 城市
  - 详情抽屉新增「入职城市」（含省份、多地点标签）与「城市依据」（识别来源 + 原文片段）
- 当前地域分布：已定位城市 **400** 条（69%），仅到省 84 条，完全无地名 97 条（如实标注）
  广州 21（另有 14 条把广州列为多地之一，chips 显示 35）、深圳 4（含多地 14）、广东全省 44
- 已知不足：多校区高校（如四川农大雅安/成都、西北农林杨凌）只取主校区；「浙江大学动物科学学院」这类招聘会通知曾被正文「嘉兴」误吸（已加频次/地址句门槛，仍可能个别偏差，靠抽屉里的原文片段人工复核）
- 产出：`scripts/geo.py`（新增）、`scripts/build_site_data.py`（extract_geo + geo 统计）、`site/template.html`（地域页 + 省市筛选 + chips）、`site/index.html`（1721KB）

**对话 12 — 手机端响应式适配（2026-12-15 深夜）**
- 背景：用户问「这个网站能适配一下手机的页面吗？最后有没有更新一下 index.md 呢文件呢？」
- 做了什么：`site/template.html` 新增三段媒体查询，其余结构不动
  - `@media(max-width:860px)`：`.shell` 单列 + **`align-content:start`**（不加这条时 grid 行会被 `min-height:100vh` 均分拉伸，顶部导航被撑到 175px 高，实测确认后修掉）；侧栏改**顶部横向导航**（brand 固定、`.nav` 自己横向滑动 `flex:1 1 auto;min-width:0;overflow-x:auto`）；`.toolbar` 取消 sticky、select 两列排布、chips 横向滑动；列表 `.row` 两列改单列、「原文/详情」移到底部一行；`.tb-wrap` 横向滚动 + `.tb` nowrap；链路图 `.flow` 竖排；`.drawer` 全屏；`.kpis`/`.gates` 2 列；`.pill` 允许换行
  - `@media(max-width:480px)`：KPI 数值缩小、表格字号 11px
  - `@media(max-width:360px)`：select 独占一行
- 踩坑：**Chrome headless 有约 500px 最小窗口宽**，`--window-size=390` 会渲染成 375–485 CSS px 再被裁，看起来像"内容被切"，其实是假象；真机宽度只能用 iframe 模拟 → 建 `data/_mobile_preview.html`（iframe 固定 390px 宽，`?p=jobs|salary|source|geo|wechat|overview` 切页）截图核验
- 核验结果：6 个页面在 390px 宽下 **`scrollWidth == clientWidth`（无横向溢出）**，超出右边界的只有 nav/chips/表格/抽屉这些本身可滚动的容器；桌面 1440 回归截图无变化
- 产出：`site/template.html`（移动端 CSS）、`site/index.html`（1765KB 重建）、`data/_mobile_preview.html`（手机预览壳）、`data/_preview/m_*.png`（手机截图）
- 关于 index.md：项目里**不存在** index.md，进展沉淀文件一直是本 `AGENTS.md`；已按规则在本文件追加本条。若之后想要一个站点/项目导读目录，需用户明确后再建，不擅自新增
- 待办：手机端表格目前靠横向滑动（来源顺位表第 4 列要滑一下才看到），如需更好可改成卡片式；在招窗口起止日期仍是硬编码

**对话 13 — 手机端导航改为「悬浮按钮 + 侧滑菜单」（2026-12-15 深夜，紧接对话 12）**
- 背景：用户反馈顶部横向导航条"不太合适"，要求改成侧边悬浮按钮唤出菜单、选完自动收起
- 做了什么：
  - `site/template.html` 手机端（≤860px）**删掉顶部横条**，`.side` 改为 `position:fixed` 左侧滑出抽屉（`width:min(78vw,272px)`，`translateX(-103%)` → `body.navopen` 时归位，`.24s` 过渡，z-index 95），抽屉内恢复桌面版竖排导航（图标 + 计数 + 底部批次信息）
  - 新增 `.navmask`（z-index 92，透明度过渡）点击即关；抽屉右上角 `.navclose`（✕）；右下角圆形悬浮按钮 `.navfab`（48px、☰、渐变蓝、z-index 80）
  - JS（`template.html` 末尾）：`openNav/closeNav`，FAB 点击切换、点遮罩关、点 ✕ 关、点任一导航项**自动收起**、Esc 关、窗口 >860px 自动关；`openNav()` 里先 `closeDrawer()` 避免两层抽屉打架
  - 防遮挡：滚动时给 `body` 加 `.hidenav`（700ms 无滚动后恢复），FAB 淡出；详情抽屉打开时加 `body.draweropen` 让 FAB 隐藏（否则 80 会盖住 41 的抽屉）；`.content` 底部 padding 56→96px 保证最后一条不被 FAB 压住
- 核验（iframe 390×844 自动化）：`init navopen=false` → 点 FAB `navopen=true` → 点第 3 项 → **`navopen=false` 且标题变「地域分布」** → 再开 `true` → 点 ✕ `false`，全链路通过；桌面 1440 截图与改动前一致，FAB/✕ 均 `display:none`
- 产出：`site/template.html`、`site/index.html`（重建，JS 经 `node --check` 通过）、`data/_mobile_preview.html` 增加 `nav=1`（自动点开菜单）与 `h=`（iframe 高度）参数、`data/_preview/m_fab.png`、`m_nav.png`
- 待办：无新增；对话 12 的待办继续有效（手机表格横向滑动、在招窗口硬编码）

**对话 14 — 手机端页面构造重做：底部 Tab + 筛选弹层 + 紧凑列表（2026-12-15 深夜）**
- 背景：用户反馈「手机端整个页面构造还是不太合理」，要求改造。先截图核对现状，定位三处硬伤：① 岗位库筛选条全展开占首屏约 340px，第一条数据要滑到 ~600px 才出现；② 顶栏「标题 + 副标题 + 两个胶囊」重复占高；③ 列表是桌面缩水版（标题+元信息+摘要+标签四段），扫读效率低
- 用户选定方向（AskUserQuestion）：底部 Tab 栏 / 筛选折叠成按钮 + 底部弹层 / 列表紧凑三行
- 做了什么（`site/template.html`）：
  - **底部 Tab 栏** `.tabbar`：总览 ▦ / 岗位 ☰ / 地域 ◎ / 更多 ⋯，fixed bottom + `env(safe-area-inset-bottom)`；「更多」打开原侧滑抽屉（8 页全量 + 批次信息）；`go()` 里同步高亮，非总览/岗位/地域的页面统一算「更多」；**删除右下角悬浮按钮 `.navfab` 及其滚动隐藏逻辑**
  - **筛选折叠**：`.toolbar` 内加 `.jobbar`（搜索框 + `筛选` 按钮，按钮带已选条件数徽标）+ `.fpanel`（原 6 个 select、来源 seg、3 个勾选、窗口提示、「重置 / 查看 N 条结果」）；桌面端 `.jobbar`/`.fpanel` 用 `display:contents` 摊平回原 flex 行（桌面布局零改动），手机端 `.fpanel` 变 `position:fixed` 底部弹层（`translateY(103%)` → `body.filtersopen` 归位，z 96），配 `.fmask` 遮罩
  - **列表紧凑三行**：标题 `-webkit-line-clamp:2`；元信息只留「📍城市 · 单位 · 日期」，站点/关键词/正文字数加 `.m-hide` 手机端隐藏；隐藏正文摘要（改到详情看）；右侧「原文 ↗ / 详情 ›」换成箭头 `›`（桌面仍显示原文与详情）
  - **顶栏压成一行**：标题省略号 + 单个「条数」胶囊，副标题 `display:none`；`.content` 底部留白 96px 避开 Tab 栏
  - **详情抽屉**：全屏 + 底部固定操作条 `.dfoot`（打开原文核验 / 返回列表），抽屉内原按钮手机端隐藏；标题 2 行截断
  - **来源顺位表**（`.tb-prio`）：手机端卡片标题改用「来源类型」，圈号 ①②③④ 缩成右上角小徽标，避免出现只有「①」的裸标题
- 踩坑：**`.tabbar` 初始 z-index 34 大于 `.toolbar`(sticky, z 20) 叠层上下文，导致筛选弹层底部的「重置 / 查看 N 条结果」被 Tab 栏压住**（弹层里所有 z-index 都在 toolbar 上下文内生效）；把 `.tabbar` 降到 z-index 10 后修复
- 踩坑：**Chrome headless 的 `--virtual-time-budget` 不推进 CSS transition**，诊断里 `body.filtersopen .fpanel` 的计算 transform 一直停在 translateY(103%)、看起来像"弹层没打开"；在 harness 里注入 `*{transition:none!important}` 后测量才拿到最终态
- 踩坑：**file:// 下 iframe 的 `contentDocument` 是 null**（跨源），诊断脚本直接读子页面会报错，Chrome 需加 `--allow-file-access-from-files`
- 核验（390×844 iframe + Chrome headless 自动化）：
  - 8 个页面 `docScrollWidth == clientWidth`（375/375），无横向溢出；`.tabbar` 恒为 56px 高、贴底；当前页高亮正确（台账/薪资/来源/公众号/口碑 → 「更多」）
  - 首条岗位从 ~600px 提升到 **224px**（首屏可见 4–5 条）；筛选弹层打开后 `fpanel=0,490 390x354`、按钮完整可见；`筛选` 徽标联动（选「广东省」+「折叠重复」→ `fCount=2`、`查看 30 条结果`、`resCount` 同为 30 条）
  - 详情抽屉 `draweropen=true`、底部固定两条按钮可见；侧滑菜单 `sheetTransform=none` 正常滑出
  - 桌面 1440 回归：工具栏仍是一整行（搜索 + 来源 + 5 个 select + 勾选 + 窗口提示），列表右侧「原文 ↗ / 详情 ›」均恢复，无 Tab 栏/筛选按钮
- 产出：`site/template.html`、`site/index.html`（1735KB 重建，内联 JS 经 `node --check` 通过）、`data/_mobile_preview.html`（改为 `p/h/act/diag` 参数 + 注入禁用 transition + 输出布局诊断）、`data/_preview/f_*.png`、`y_*.png`、`z_*.png`
- 已知不足：`preview` 诊断靠 iframe，真机 iOS Safari 的 `100dvh` 与安全区留白需真机再确认；口碑页六轴仍是关键词计数；在招窗口起止日期仍硬编码
- 待办：如需更省空间的列表，可把 tags 行也收进详情；公众号清单页可考虑加「按类型筛选」

**对话 15 — 云端部署上线 + 一键更新脚本（2026-12-16 凌晨）**
- 背景：用户要求先部署，并问「部署完还能不能同步改、改完自动更新」
- 结论：云端发布的是**部署那一刻的快照**，平台不会监听本地文件变化，**不会自动同步**；替代方案是「改完跑一条命令 → 自动重建 + 重新部署到同一站点」，URL 不变
- 部署（trae-deploy CLI，StaticWeb）：
  - 站点名「兽医博士求职信息站」，Site ID `37pxoe42jt6g70ml0ax`，**所有人可见（public）**
  - 访问地址：**https://37pxoe42jt6g70ml0ax.traesite.cn**
  - 首次部署 `dep_6b21654720280d37722eb2b2`（8 秒）、验证部署 `dep_6b21657f02dd25b29c91873f`（11 秒），均 status=9 成功、release_status=1 在线；线上 HTTP 200、1,777,228 字节、标题「兽医博士就业情报站」
  - 上传内容只有 `public/index.html`（自包含 1.7MB），**不含** `template.html` 源码、`.env` 密钥、`data/raw` 原始数据
- 新增 `scripts/deploy_site.py`：`python scripts/deploy_site.py` 一条命令完成「build_site.py 重建 → 临时目录 public/index.html → deployments create → wait 到上线 → 打印地址」，Site ID 与 URL 写死在脚本顶部常量
- 踩坑：**Python subprocess 用列表形式调 `cmd.exe /d /s /c` 会报「exe 不是内部或外部命令」**——cmd 的 /s /c 语法要求整个命令再包一层引号，改为 `shell=True` + `cmd.exe /d /s /c ""<exe>" <args>"` 字符串形式后正常
- 待办：`.env` 里的 LLM_API_KEY 仍未填；网站数据更新仍需跑每日采集后再 `deploy_site.py`；如要「采集完自动部署」，可把 `deploy_site.py` 追加到 `run_daily.py` 末尾（当前未启用，避免每天自动公开发布）

**对话 16 — 代码同步到 GitHub 仓库（2026-12-16）**
- 背景：用户要求把代码同步到 https://github.com/847944670/Veterinary_Job_Search
- 做了什么：
  - 项目此前**不是 git 仓库**，新建 `git init -b main`，remote `origin` 指向上述仓库
  - 重写 `.gitignore`：`.env`、`data/`（26MB 原始数据）、`logs/`、`__pycache__/`、`.workbuddy/`、`.screenshots/`、`.vscode/`、`*.log`
  - 首次提交 `c92560d`，**25 个文件 / 1.8MB**：`AGENTS.md`、`run_daily.bat`、`scripts/*`（14 个 py）、`docs/*`（3 份报告）、`site/index.html`、`site/template.html`、`.gitignore`
  - 远端已有 `6770d15 Initial commit`（仅 README.md），用 `git pull --no-rebase --allow-unrelated-histories` 合并出 `782d13f`，再 `push -u origin main`；远端与本地 HEAD 一致，工作区干净
- 踩坑 1：**直连 github.com 会被 reset**（`curl` 能拿到 200 但传输中断，`git push` 报 `Recv failure: Connection was reset`）；本机 7890 端口有代理，加 `-c http.proxy=http://127.0.0.1:7890` 后正常。已把代理写进**仓库级** `git config`（`http.proxy` / `https.proxy`），换代理时用 `git config --unset http.proxy` 清除
- 踩坑 2：`git rebase` 属改写本地历史的高风险操作被策略拦截，改用 `git pull --allow-unrelated-histories` 合并，历史为「Initial commit → 初始化提交 → Merge」，不重写任何已有提交
- 认证前提：本机无 `gh` CLI、无 SSH key、无 GIT_TOKEN，推送依赖用户已在客户端授权过的 GitHub 凭据
- 待办：`data/` 被忽略，仓库里没有原始采集数据；如需要可另建私有仓库或加 `data/site/*.json` 白名单；提交信息后续建议按「采集/建模/前端/部署」拆分

**对话 17 — 一条命令跑完「采集→建站→部署→推送」（2026-12-16）**
- 新增 `scripts/pipeline.py`：`python scripts/pipeline.py` 依次执行
  1. `run_daily.py`（直采 → 搜索 → 建模 → 建站）
  2. `deploy_site.deploy()`（上传 public/index.html → 等待上线）
  3. `git add -A` + `commit` + `push`
- 参数：`--no-collect`（跳过采集，只重建/部署/推送）、`--no-search`、`--no-fetch`、`--no-deploy`、`--no-push`、`--days`、`--batch`、`-m "提交信息"`
- 任一环节失败立即中止后续步骤（避免把坏版本发上线）；每步耗时打印并写入 `logs/pipeline_YYYYMMDD.log`，末尾输出 OK/FAIL 汇总表
- `deploy_site.py` 顺带重构：拆出 `deploy()` 供 pipeline 复用，`main()` 只保留「build + deploy」两步；`pipeline` 里用 `sys.path.insert` 直接 import，避免重复打包逻辑
- 实测（`--no-collect`）：建模 0.8s → 建站 0.4s → 部署 `dep_6b2168db976cdd35da157f80` 16.6s → 推送 6.8s，四步全 OK，退出码 0
- 注意：`run_daily.py` 末尾已含建模与建站，所以走全流程时不会重复构建；只有 `--no-collect` 分支才单独跑 `build_site_data.py` + `build_site.py`
- 踩坑：`deploy_site.cli()` 失败时调用 `sys.exit()`，`Runner.step` 的 `except Exception` 抓不到 `SystemExit`（它是 `BaseException` 子类），改为 `except (Exception, SystemExit)` 才能正确记为 FAIL 并中止

**对话 18 — 数据入库 SQLite + 单位类型/来源渠道分类 + 数据来源说明页重构（2026-12-16）**
- 背景：用户反馈「数据来源缺少数据库存储、来源展示不够清楚、缺少高校/企业/实验室/政府单位区分、布局不合理」
- 做了什么：
  - **新增 SQLite 存储层** `scripts/build_db.py`：把 `data/site/data.json` 落到 `data/portal.sqlite3`（items 627 / wechat_accounts 6 / source_health 11 / keywords 27 / meta 7，5 张表 + 7 个索引）；`build_site_data.py` 末尾自动调用 `build_db.build_from_data()`，并把 db 统计写进 `data.json.db` 供「数据来源说明」页展示（路径/大小/各表行数/构建时间）
  - **单位类型分类**：`classify_unit_type()` 按主体名称归为 高校 / 企业 / 科研院所与实验室 / 政府·事业单位 / 医院 / 未标注（381 条有效归类：高校 145、科研 87、企业 19、政府 11、医院 6；313 条主体未抽取标「未标注」，不硬猜）；顺带修正「科学院」被误判高校（科研先于高校判断）
  - **来源渠道标注**：`classify_channel()` 每条打标「元宝搜索 / 官网直采 / 搜索 + 直采 / 微信公众号」；岗位行、详情抽屉、标签均显示渠道与单位类型；搜索=547 / 直采=34
  - **新页面「单位类型」**：4 个 KPI（高校/企业/科研/政府）+ 类型分布条形图 + 5 类代表单位 Top 8，点击直接跳岗位库并筛类型
  - **数据来源说明页重构**：顶部 4 个 KPI + 来源渠道构成图 + SQLite 数据库存储面板（三表行数与三层存储说明）+ 来源站点台账（60 个站点的渠道构成/分级/一键筛选）+ 原有顺位表/直采健康/采集链路（新增 STEP 6 入库 SQLite）/接口参数/分级规则/字段口径/合规
  - **布局调整**：侧栏导航分「数据浏览」（总览/岗位库/单位类型/地域/薪资/口碑）与「数据透明」（数据来源说明/关键词台账/公众号清单）两组；总览新增「来源渠道构成 + 单位类型构成」两栏面板；岗位库工具栏新增「单位类型」「来源渠道」两个下拉筛选（含移动端筛选弹层、重置、计数徽标）
- 验证：`build_site_data.py` 与 `build_site.py` 运行通过；`site/index.html` 1810 KB；内联 JS 经 `node --check` 通过；JS 引用的 DOM id 全部存在；SQLite 查询核对 `items=627`
- 已通过 `python scripts/pipeline.py --no-collect` 部署上线（云端站点已更新）并推送 GitHub；推送时 7890 代理已不可用，执行了 `git config --unset http.proxy` / `--unset https.proxy` 后直连成功
- 已知不足：313 条未能从标题抽取到单位主体（`unit` 为「未标注单位」）；医院类目里仍有几条标题片段误入（如「最近总是刷到宠物医院」），待后续收紧 extract_unit；数据来源未新增真实抓取源（避免假装覆盖）

**对话 19 — 接入公众号「农研职通车」每日直采（2026-12-16）**
- 背景：用户提供文章链接 `https://mp.weixin.qq.com/s/X69V4i2AtOqNE__OY28I0w`，要求把「农研直通车」（文章页实际昵称 **农研职通车**，微信号 `gh_7980b7fdf51e`，biz `MzI3ODk2MjcwNA==`）纳入搜索源，每天更新入库展示
- 实测结论：
  - 单篇 mp.weixin.qq.com 文章页用普通浏览器 UA **可以直接抓取**（3.9MB HTML），能解析 `var nickname`、`og:title`、`var ct` 发布时间（该文 2026-12-13 20:30）、`id="js_content"` 正文（2341 字）
  - 元宝搜索对「农研职通车」/文章标题均返回公众号 0 条；`mp/profile_ext` 历史列表返回「请在微信客户端打开链接」；搜狗微信返回空 → **无法自动发现新文章**，只能按配置的文章链接抓取
- 实现：
  - `scripts/sources.py` 新增 `WECHAT_SOURCES`（id `wechat_nongyan`，tier 微信公众号，urls 配文章链接）
  - `scripts/fetch_sources.py` 新增公众号分支 + `parse_wechat_article()`：抓配置链接 → 解析标题/时间/正文 → 按 URL 去重写 `data/site/live.json`、写健康记录（source_health 现 12 源）；`run_daily.py` 原来就会每天 22:00 跑 fetch_sources，因此自动纳入每日任务
  - `scripts/build_site_data.py`：live 合并识别 `tier=微信公众号` → `origin=wechat`、`channel=微信公众号`、`grade=aggregator`、`categoryLabel=岗位（公众号）`、`query=公众号原文 · 每日抓取`；`stats.origin` 新增 `wechat`
  - `data/site/wechat_accounts.json` 新增 `wx07 农研职通车`（B 级，2026-12-13 最新文章，timeliness=fresh）
  - `site/template.html`：数据来源说明页更新公众号顺位/说明/流程（STEP 2c）、`srcWechat` 计数、文章日期精确到日展示
- 当前数字：有效 582 条（元宝搜索 547 / 官网直采 34 / 微信公众号 1）；单位类型 高校 146；SQLite items 628 行；`sourcesHealth` 12 源
- 验证：`fetch_sources.py --source wechat_nongyan` 抓取成功 → 建模建站通过；`node --check` 通过；JS id 引用齐全
- 局限/待办：**新文章需把链接补进 `scripts/sources.py` 的 `WECHAT_SOURCES`（或后续做投稿/人工录入入口）**；每日任务只重建本地站点与数据库，云端需另跑 `pipeline.py --no-collect`（本次已手动部署）

**对话 20 — 公众号真实性核验 + Agent 内容识别筛选（2026-12-16）**
- 背景：用户要求「保证微信公众号来源真实可信、搜索内容需要 agent 识别筛选有效内容」
- **公众号真实性核验**（`scripts/fetch_sources.py`）：
  - `parse_wechat_article` 增加解析 `var user_name`（微信号）、`var biz`
  - 抓取时逐项比对配置的昵称 / 微信号 / biz，任一不符即记错误并丢弃；通过后 live 条目标 `accountVerified=true / accountId / biz`
  - 「农研职通车」配置改为 `mode="vet"`（只收标题命中兽医/动物词的招聘文）；`wechat_accounts.json` wx07 新增 `verifyStatus`（昵称/微信号/biz 核验一致，标注为第三方招聘聚合号，非官方认证主体）
- **Agent 识别筛选**（新增 `scripts/agent_review.py`）：
  - 对每条内容按「兽医/动物/涉农关键词（标题权重高）+ 招聘意图 + 单位属性上下文 + 负向模板词」打分，输出 `agentVerdict`（有效 / 待复核 / 无关）、`agentCategory`、`agentScore`、`agentReasons`
  - 接入 `build_site_data.py`：默认视图隐藏「无关」，保留「待复核」并标注；`stats.agent`、`filters.agentRejected` 写入 data.json，SQLite items 表新增 5 列（`agent_verdict/agent_category/agent_score/agent_reasons/account_verified`，共 40 列）
  - 说明：`.env` 的 `LLM_API_KEY` 仍是占位符（"填你的…"），当前用可解释规则代理；后续填真实 Key 可在同结构上叠加 LLM 复核
  - 站点改动：总览新增「Agent 内容识别筛选」面板（有效/待复核/判无关/识别总量）；岗位库新增「只看 Agent 有效」勾选、待复核/判无关标签；详情抽屉新增 Agent 判定区与公众号账号核验行；数据来源说明页补充 Agent 筛选说明与流程 STEP 5b
- 当前数字：有效 557 条（原 582 − 25 条 Agent 判无关）；Agent 筛选：有效 543 / 待复核 14 / 无关 25；公众号条目 1 条（牡丹江医科大学 · 有效 · 账号已核验）；`portal.sqlite3` items 628 行 / 40 列
- 验证：`build_site_data.py`、`build_site.py` 通过；`node --check` 通过；DOM id 引用齐全；SQLite 查询核对 agent 分组与公众号核验字段
- 待办：填写真实 `LLM_API_KEY` 后可加 LLM 复核（重点看 14 条待复核）；14 条待复核中多为 Zoetis 英文岗位/面试文，可进一步加英文负向词收紧

**对话 21 — 任职资格提取 + 专业要求统计 + 原文附件抓取 + 简介关键词化（2026-12-16）**
- 背景：用户截图反馈详情抽屉需要显示关键信息（如任职资格）、"不限专业"能作为统计条件、网站底部相关文档链接一并统计、简介提炼关键词便于快速识别
- 新增 `scripts/qualification.py`：
  - `extract(title, content, attachments)` 提取招聘人数 / 学历 / 专业要求及 `majorType`（兽医相关 519 / 不限专业 13 / 其他专业 1 / 未标明 24）/ 年龄 / 报名时间与截止日 / 任职资格要点 bullets / 附件列表
  - `brief_keywords()` 生成速读关键词，如华南农大该条：`专业技术岗 · 招48人 · 专业见附件 · 事业编制 · 截止2026-12-31 · 广东省`
- `scripts/fetch_sources.py` 新增 `extract_attachments()`：从原文页抽取 `.doc/.docx/.xls/.xlsx/.pdf/.zip/.rar` 等附件和「附件/岗位表/报名表/专业目录」链接；`todo` 条件改为「无正文或 attachments 字段缺失」都会补抓；公众号文章页也抽附件；本次全量刷新 12 源，抓到 **19 条公告 / 45 个附件链接**（其中华南农大公告底部抓到岗位表 + 招聘邮箱 2 个 XLS）
- `scripts/build_site_data.py`：每条新增 `majorType / qual / attachments / briefKeywords`；`stats.majorType`、`stats.majorOrder`、`stats.attachments`（items/links）
- `scripts/build_db.py`：items 表再增 3 列 `major_type / qual_json / attachments_json`（共 43 列）并加 `major_type` 索引
- `site/template.html`：
  - 岗位库新增「全部专业要求」下拉筛选（兽医相关 / 不限专业 / 其他专业 / 未标明），手机筛选弹层同步
  - 总览新增「专业要求与附件统计」面板（专业口径条形图 + 附件统计，点击可筛「不限专业」）
  - 详情抽屉：关键标签 chips 替代原「一句话」；新增「任职资格（从正文提取，未改写）」块；新增「相关文档（N）· 原文底部附件」可点链接；列表简介行改为关键词 chips
- 当前数字：有效 557 条；`portal.sqlite3` items 628 行 / 43 列，其中 23 条带附件
- 验证：`build_site_data.py`、`build_site.py` 通过；`node --check` 通过；DOM id 引用齐全；截图条目（华南农业大学2026年公开招聘专业技术人员第三批）已核对：招48人、事业单位编制、截止2026-12-31、专业见附件岗位表、附件 2 个
- 待办：附件岗位表（XLS）里的具体专业尚未解析入库，若需要可解析附件表格抽取精确专业目录；`其他专业` 目前仅 1 条，口径可继续调

**对话 22 — 每日更新归档 + 默认按时间倒序 + 最后失效时间标注（2026-12-16）**
- 背景：用户要求「每日更新的都要保存；按时间点从高到低排序；标注最后失效时间，以最后截止报名时间为主」
- 每日归档：
  - `build_site_data.py` 新增 `archive_daily()`：每次建模把完整快照写入 `data/daily/YYYYMMDD/data.json` 与 `live.json`，**历史日期永不覆盖**（同一天多次运行取最新一次）；维护 `data/daily/index.json`（按日期倒序，记日期/构建时间/总条目/有效/当日新增/渠道构成/快照路径/大小）
  - `build_db.py` 新增 `daily_snapshots` 表持久化归档索引（现在 6 张表）；items 表新增 `expire_date / expire_state` 两列（共 45 列，新增 `expire_date` 索引）
  - 数据来源说明页新增「每日更新归档（全部保留）」面板，表格列出每天归档与快照路径；`run_daily.py` 每日 22:00 自动触发归档，无需额外步骤
- 失效时间：
  - `qualification._extract_window()` 的截止日改为**只取「报名/截止/有效期/招满/申请时间」语境里的最大日期**，避免误抓公告中其他活动日期
  - 每条新增 `expireDate`（取自报名截止时间）与 `expireState`（active / expired / unknown，按构建当天比较）；有效条目中 active 40 / expired 150 / unknown 367（未在正文写截止时间的如实标 unknown，不推测）
  - 列表标签显示「失效 2026-12-31」/「已失效 2026-12-31」；详情抽屉基本信息新增「最后失效时间」行；华南农业大学公告已核对为 2026-12-31 active
- 排序：
  - 岗位库 `sortSel` 默认改为「按发布时间（最新在前）」；新增「按失效时间（先到期在前）」排序选项；重置/筛选计数同步改为 date 默认
- 验证：建模/建站通过，`node --check` 通过，DOM id 引用齐全；SQLite 核对 45 列、6 表、daily_snapshots 1 行、expire_state 分组正常；`data/daily/20261216/data.json` 与 `live.json` 已生成
- 待办：`unknown` 367 条未在正文写截止时间，后续可从附件岗位表/报名表补截止日期；`expired` 150 条按截止日判断已失效，列表默认仍在窗口内（按发布日期），如需默认隐藏已失效可再加开关

**对话 23 — 展示注明真实招聘单位（2026-12-16）**
- 背景：用户反馈「展示需要注明单位」。核对发现「广东省人社厅·事业单位招聘」池的条目单位被来源配置的泛化值「广东省属事业单位（含省内高校/科研院所）」覆盖，抽屉与列表显示的都不是真实招聘单位（如华南农业大学公告显示成广东省属事业单位）
- 修复 `build_site_data.py` live 合并逻辑：优先用标题抽出的真实单位（`extract_unit`），仅当标题抽不到或抽到的只是来源站名时，才退回来源配置的 `unit`
- 修正结果：gdhrss 池 5 条单位分别还原为 广东食品药品职业学院 / 广东交通职业技术学院 / 广州中医药大学第三附属医院 / 华南农业大学 / 广东石油化工学院；华南农业大学 `unitType` 由「政府/事业单位」变为「高校」；单位种类 143→147；高校 146 / 科研 85 / 企业 18 / 政府 9 / 医院 6 / 未标注 293
- 展示：岗位库列表元信息行给单位加 🏢 标识（`title="招聘单位"`），详情抽屉「招聘单位」行同步显示真实单位
- 验证：建模/建站通过；已重新部署并推送 GitHub

**对话 24 — 页面精简：突出招聘信息、减少无关信息（2026-12-16）**
- 背景：用户反馈「整体页面设计有点乱，希望简洁点，重点体现招聘信息，减少无关信息干扰」
- 改动（`site/template.html`）：
  - **默认落地页改为「岗位库」**（原来默认总览）：`go()` 兜底页与初始化都指向 jobs，侧栏/页面/底部 Tab 初始高亮同步
  - **总览瘦身**：把「数据来源承诺」说明、来源渠道/单位类型构成、数据质量闸门、Agent 筛选、专业要求与附件统计、来源分级/信息维度、招聘主体 Top10、来源站点 Top10 整段包进 `.slim-hide`（默认不显示）；总览只留 4 个 KPI + 快速入口胶囊（单位类型/地域/薪资/口碑/来源说明/台账）+ 最新收录（6→12 条）
  - **页面说明默认隐藏**：新增 CSS `.note{display:none}` + `body.shownotes .note{display:block}`，顶栏加「ⓘ 说明」开关，点一下才显示各页的规则说明
  - **列表行精简**：元信息只留「📍城市 · 🏢单位 · 日期」（去掉来源站点、命中关键词）；标签只留 单位类型 / 待复核 / 失效时间 / 薪资 / 过期提示（去掉来源渠道、类型、分级、同题、正文字数）；这些信息在详情抽屉仍完整保留
  - **筛选项收起**：维度 / 类型 / 来源渠道 三个低频下拉默认隐藏（`#catSel,#kindSel,#channelSel{display:none}`），保留 专业要求 / 单位类型 / 省份 / 城市 / 排序 / 时间窗口
  - 顶栏去掉「原文链接率」胶囊（JS 改为存在性判断，不再依赖该元素）
- 验证：`build_site.py` 通过（2563KB），`node --check` 通过，初始 `page on = p-jobs`、`nav on = jobs`，`slim-hide`/`noteToggle`/`quick` 均已生成；已部署并推送 GitHub
- 备注：被隐藏的统计面板数据仍照常计算入库，只是不在总览默认展示；如需恢复展示，删掉 `.slim-hide` 包层或 `.note{display:none}` 即可

**对话 25 — 无明确招聘信息的不纳入统计（2026-12-16）**
- 背景：用户要求「无明确招聘信息的不作为统计在内」
- 新增 `qualification.has_explicit_recruit(title, content, kind, qual, attachments)`，按「是否有明确招聘信息」做判定：
  - 直接排除：招生简章（kind=招生）、口碑/经历内容（kind=口碑）、标题为课题申报/行业资讯/就业分析/面试攻略/公司简介/会议新闻/合作机会等非招聘主题、招聘结果公示（拟聘/录用名单）
  - 纳入：标题明确招聘且带岗位/学历/专业/年龄/报名/截止/人数/附件等具体信息；或职位详情页（BOSS/高校人才网等：含岗位职责/任职要求/薪资/学历/地点/投递/招N人等 ≥2~3 组信号）；外企英文 JD 页（英文岗位名 + job description/responsibilities/we're hiring 等）
  - 每条新增 `hasRecruit` / `recruitReason` 字段；SQLite items 表新增 `has_recruit` / `recruit_reason` 两列（共 47 列，加索引）
- 统计口径：`build_site_data.py` 的 `valid` 改为「非噪音 + 非疑似无关 + Agent 非无关 + hasRecruit」，所有统计（有效数 / 薪资 / 地域 / 单位类型 / 专业 / 来源站点 / 陷阱面板等）与前端 `VALID` 同步剔除无明确招聘信息条目；`DATA.filters.nonRecruit` 记录被剔除数量
- 结果：有效条目 557 → **461**（剔除 96 条：口碑 65、非招聘主题 23、缺招聘要素 5、结果公示 2、招生 1）；SQLite `has_recruit=1` 498 行（含被 Agent 判无关等其它未纳入的）
- 界面：岗位列表隐藏数量提示补上「无明确招聘信息」条数；勾选项文案改为「显示未纳入条目」（勾选后仍能查看被剔除内容）；详情抽屉新增「是否纳入统计：明确招聘信息」判定与理由
- 验证：建站通过（2622KB），JS 语法通过，`valid in JS calc == DATA.effective == 461`，SQLite 47 列；已部署并推送 GitHub
- 待办：少数纯英文职位页/非标职位页可能仍被误剔，可继续按样本微调 `has_explicit_recruit`；被剔除条目仍保留在 `items` 与归档里，随时可复核

**对话 26 — 搜索词扩充：兽医 / 动物医学 / 生物医学（2026-12-16）**
- 背景：用户反馈「兽医，生物医学，动物医学等。可以扩充下搜索词，现在搜索词范围有点窄」
- 关键词矩阵从 94 条 → **185 条**（`scripts/keywords.py` 追加 91 条）：
  - `syn_01`–`syn_20` 同义学科词（P0: syn_01–syn_05）：动物医学博士招聘、兽医学博士招聘2026、畜牧兽医、兽医公共卫生、实验动物、动物科学、动物药学、兽医生物制品、预防/临床/基础兽医、畜牧兽医研究所、动物疫控中心、海关动物检疫、实验动物中心、比较医学、模式动物、动物医学院教师、兽医学院高层次人才、动物医学博后
  - `bio_01`–`bio_30` 生物医药/生物医学交叉词（新分类 `biomed`，P0: bio_01 生物医学博士招聘2026、bio_02 生物医药博士招聘2026、bio_03 疫苗研发博士招聘、bio_04 抗体研发博士招聘、bio_05 兽药研发博士招聘2026、bio_06 免疫学博士招聘）：诊断试剂、微生物、分子生物、生物技术、动保研发、宠物医疗/医生、CRO、临床监查、药品注册、生物统计、细胞治疗、基因编辑、mRNA、动物实验、GLP、饲料研发、养殖/农牧管培生、食品安全、人兽共患、公共卫生、生物医药博后广州/深圳等
  - `cmp_09`–`cmp_11`、`rep_15`–`rep_18` 补充同义薪资/口碑词；城市交叉模板扩为 3 类（兽医博士 / 动物医学博士 / 生物医药博士），62→54 条（18 城市×3）
  - 统计：P0=38 / P1=60 / P2=87；分类 city 54、biomed 30、job 25、reputation 18、academic 17、compensation 11、soe 10、foreign 8、lab 6、requirement 6
  - `python scripts/keywords.py --export` → `data/queries/keywords.json`（185 条）
- `scripts/collect.py` 新增 `--ids`（逗号分隔，只跑指定关键词），避免重跑旧词；`run_daily.py` 仍跑 `--priority P0 --force`，因此每日 22:00 自动覆盖刷新 38 条 P0（含新增 11 条），P1/P2 仅入矩阵不自动跑
- 实际跑批（新增 11 条 P0：`--batch 20261215 --ids syn_01..05,bio_01..06 --delay 1.0`）：续跑载入历史 593 条 → 11 条查询返回 1203 条、去重后 863 条（**新增 270 条**），公众号命中 0
- `scripts/agent_review.py`：`VET_BROAD` 与 `AGRI_ORG` 扩展生物医学相关词（生物医学/生物医药/生物技术/生命工程/生命科学/生物制品/免疫学/微生物学/分子生物学/细胞生物学/基因编辑/细胞治疗/抗体/诊断试剂/ivd/动物实验/临床监查/生物统计/药品注册/cro/glp/公共卫生/食品安全/检验检疫/药理/毒理/疫苗研发/比较医学/模式动物）
- `scripts/build_site_data.py`：`CAT_LABEL` 新增 `biomed: 生物医药/交叉`、`city: 城市长尾`，`order_cat` 更新
- 最新数据：总条目 **898** → 有效 **700**（原 461）；渠道 搜索 671 / 直采 28 / 公众号 1；Agent 筛选（clean 823）有效 731 / 待复核 68 / 无关 24；filters `{offTopic:58, noise:17, agentRejected:24, nonRecruit:99}`；关键词 185 条（已跑 38 条）
- 模板 `site/template.html`：关键词台账/数据来源顺位表/页面描述等 6 处硬编码 27 条 → 185 条（P0 38 条已跑）；清理已移除元素 `topLinkRate` 的残留 JS 引用
- 验证：`build_site.py` 通过（3722 KB / 3633 KiB），内联 JS 经 `node --check` 通过，`getElementById` 引用 89 个全部存在；`data/queries/keywords.json`、`data/site/data.json`、`data/portal.sqlite3`、`data/daily/20261216/` 均已更新
- 待办：P1（60 条）/ P2（87 条）尚未实际跑批，可按需 `--priority P1` 分批跑（注意控制配额与耗时）；生物医学交叉词带来较多待复核（68 条），后续可填 LLM Key 做复核；`biomed` 类条目占位较多，如需收紧可调 `has_explicit_recruit`

**对话 27 — 搜索词补硕士/硕博 + 学历层次筛选（2026-12-16）**
- 背景：用户反馈「主要看博士和硕士的」。原矩阵 185 条全部只含「博士」，未主动检索硕士岗位
- 关键词矩阵 185 → **215 条**（P0=48 / P1=74 / P2=93，11 维度）：新增 `master`（硕士/硕博）分类 30 条（`ms_01`–`ms_30`），P0 10 条：兽医硕士招聘2026、动物医学硕士招聘、畜牧兽医硕士招聘、硕博兽医招聘、生物医药硕士招聘2026、生物医学硕士招聘、兽医硕士高校人才引进、兽药研发硕士、疫苗研发硕士、宠物医生硕士；P1/P2 覆盖动物科学/兽医公共卫生/实验动物/动物营养/免疫学/诊断试剂/微生物/生物技术/动保企业/温氏牧原/动保外企/事业单位/编制/辅导员/薪资/现状/执业兽医/农牧管培生等
- 实跑 `collect.py --ids ms_01..ms_30 --batch 20261215`：续跑载入 863 条 → 30 条查询返回 1982 条、去重后 **1430 条**（新增 567 条），公众号命中 0；关键词已跑 68 条（原 38 + 硕士 30），`data/queries/keywords.json` 已导出 215 条
- 学历层次字段：`build_site_data.py` 新增 `degree_level(qual)` → 5 档 `博士 / 硕士 / 博士/硕士 / 本科及以下 / 未标明`；每条新增 `degreeLevel`，`stats.degreeLevel`、`stats.degreeOrder` 写入；`CAT_LABEL` 加 `master: 硕士/硕博` 并加入台账分类排序
- `build_db.py`：items 表新增 `degree_level` 列与索引（共 **48 列** / 6 表 + 11 索引）
- 站点（`site/template.html`）：
  - 站点标题/品牌改为「兽医硕博就业情报站 / 兽医硕博就业情报」
  - 岗位库筛选新增「全部学历层次」下拉 `#degreeSel`（博士 / 硕士 / 博士/硕士 / 本科及以下 / 未标明，带条数），接入 applyFilter、事件监听、手机筛选弹层计数与重置
  - 详情抽屉「基本信息」新增「学历层次」行（degreeLevel + 原文 education）
  - 关键词台账/数据来源顺位表/页面描述等文案更新为 215 条（P0 48 条已跑，含硕士/硕博）
- 最新数据：总条目 **1465** → 有效 **1165**（原 700）；学历层次：博士 432 / 硕士 297 / 博士·硕士 373 / 本科及以下 34 / 未标明 29（博士+硕士相关 1102 条，占 94.6%）；Agent 有效 1175 / 待复核 106 / 无关 25；filters `{offTopic:133, noise:26, agentRejected:25, nonRecruit:116}`；来源渠道 搜索/公众号/直采同步更新；SQLite items 1465 行 48 列
- 验证：`build_site_data.py`、`build_site.py` 通过（5982 KB / 5839 KiB）；内联 JS `node --check` 通过；`getElementById` 89-90 个引用全部存在；`degreeLevel` 字段无缺失，`stats.degreeLevel` 合计 == `effective` 1165
- 待办：`run_daily.py` 仍只跑 P0，扩充后每日会跑 48 条（含 10 条硕士 P0）；P1/P2 硕士长尾词（20 条已跑，其余 P1/P2 未跑）可按需补；站点自包含 HTML 已增至 ~6MB，后续可考虑摘要瘦身或拆数据文件

**对话 28 — 列表外显学历层次 / 具体地点 / 投递截止日期（2026-12-16）**
- 背景：用户截图「储备兽医师」条目，要求把「学历层次，具体地点展示，投递截止日期展示到外面」（此前学历只在手机端被隐藏的 briefKeywords 里、地点只有城市、截止只在缺数据时看不见）
- 新增 `extract_workplace(title, content, geo)`（`scripts/build_site_data.py`）：五级抽取「具体地点」
  1) 职位页「城市·区」标签（BOSS/智联/猎聘格式，如「海口·龙华区」，校验城市名合法）
  2) 正文/标题明文字段（工作地点/工作地址/地址/所在地），带 `_looks_like_place` 过滤串行垃圾（排除含硕士/博士/招聘/职位/操作/专业/经验等词、必须含地名或区县路号）
  3) 已知城市 + 区县（如「海口龙华区」）
  4) 退回城市（城市（无更细地点））/ 仅省份
  样例「储备兽医师」已还原为 **海口·龙华区**（来源：职位页地点标签，学历：硕士）
- 每条新增 `workplace` / `workplaceSource` 字段（搜索条目、直采条目、搜索+直采合并分支均补齐）；SQLite items 表新增 `workplace` / `workplace_source` 两列（共 **50 列**）
- 当前分布（全量 1465）：workplace 非空 1303；来源：城市（无更细）630 / 正文明确地点字段 356 / 空白 162 / 正文城市+区县 159 / 仅到省份 141 / 职位页地点标签 17；含区县 `·` 176 条；已清洗「工作地点 操作 xxx 硕士」类坏值（bad=0）；有效 1165 条中已知投递截止日期 329 条，其余如实显示「截止未标注」
- 列表行（`site/template.html` `rowHTML`）元信息改为固定外显 5 项：`📍 具体地点（workplace 优先，含来源 title）` · `🎓 学历层次` · `⏰ 截止 YYYY-MM-DD / 已截止 / 截止未标注` · `🏢 单位` · 发布日期；新增 `.deg/.due-ok/.due-end/.due-na` 样式；移除标签行里重复的失效标签；手机端同样可见（在 .meta 内，不受 .brief 隐藏影响）
- 详情抽屉：基本信息新增「具体地点（含来源）」行（已有「学历层次」行）；搜索 hay 加入 workplace / degreeLevel 支持关键词搜地点与学历
- 验证：`build_site_data.py`、`build_site.py` 通过（6111 KB / 5965 KiB）；内联 JS `node --check` 通过、90 个 DOM 引用齐全；Chrome headless `--dump-dom` 实测首行渲染 `📍 海口·龙华区`、`🎓 硕士`、`⏰ 截止未标注`，其他行 `⏰ 截止 2027-02-28`（due-ok）
- 待办：部分地址仍较长（如「上海市浦东新区世纪大道1777号东方希望大厦」）或带「广东-广州市」格式，可在列表做截断省略（title 显示全文）；投递截止日期仅 329/1165 条可在正文抽到，后续可从附件岗位表补

**对话 29 — 来源站点（高校人才网）与实验室岗位筛选（2026-12-21）**
- 背景：用户要求把「高校人才网」与「实验室招聘」做成网站可用的筛选选项（此前来源站点台账的「筛选」只是把站点名塞进搜索框做模糊匹配，不是真正筛选）
- 岗位库筛选（`site/template.html`）：
  - 新增「全部来源站点」下拉 `#siteSel`：按有效条目数排序取前 25，**高校人才网固定置顶**，选项带条数
  - 新增快捷筹码「高校人才网」`data-k="gx"`：一键在「全部站点 / 仅高校人才网」间切换；点其他地区筹码会清空站点条件
  - 新增复选框「只看实验室/科研平台岗位」`#onlyLab`；判定 `isLabItem()`：`unitType==='科研院所/实验室'` 或标题/单位/简介命中 `实验室|实验员|实验技术|技术平台|公共平台|科研平台|大型仪器|仪器平台|科研助理|平台主管|实验师`
  - 排序新增「实验室/平台岗位置顶」`sortSel=lab`：实验平台类在前，组内仍按发布时间倒序
  - 来源站点台账「筛选 ›」改为真正把 `#siteSel` 设为该站点（不在下拉时动态补 option）并跳岗位库，不再污染搜索框
  - 事件绑定、手机筛选弹层筛选计数、重置逻辑全部纳入 `siteSel` / `onlyLab`
  - 列表行标签区新增 `🔗 来源站点` 小标签，站点外显
  - 台账页提示补充：高校人才网属聚合站，条目均保留原文链接可逐条回原文核验
- 当前口径（有效 1165 条）：高校人才网 **188 条**（其中实验室/科研平台 **60 条**）；全站实验室/科研平台岗位 **232 条**（岗位类 183 条）
- 验证：`build_site.py` 通过（6114 KB）；内联 JS `node --check` 通过、92 个 DOM 引用全部存在；Chrome headless `--dump-dom` 实测 `#siteSel` 26 个选项（首个为「高校人才网（188）」）、高校人才网筹码存在、`#onlyLab` 与「实验室/平台岗位置顶」均已渲染
- 部署：`pipeline.py --no-collect` 建模 / 建站 / 云端 / GitHub 全通；顺带修复 `deploy_site.py` 部署 CLI 版本路径写死问题（插件 0.0.43 已不存在），改为按版本自动发现 `trae-deploy.exe`

**对话 30 — 新增「聚合站栏目监控」数据源（高校人才网直翻）（2026-12-21）**
- 背景：用户指出「数据源光靠元宝搜索有局限」，要求新增从网上直接搜的数据源，明确举例「高校人才网的搜索监控」
- 探测结论：高校人才网首页与 `/{column,announcement}/` 服务端渲染可抓（旧 `BLOCKED` 里「403 反爬」已不成立）；`/search`、`/job` 是 Vue SPA（7KB 空壳、无结果），但**学科栏目页 `/column/N.html` 可直接解析**，公告详情页 `/announcement/detail/N.html` 含发布日期、报名截止、正文、附件
- 新增 `scripts/site_watch.py`（站点定向监控）：翻栏目页 → 按标题/学科口径过滤 → 新条目抓详情页取「发布日期 / 报名截止 / 正文 / 附件」→ 合并进 `data/site/live.json` 与 `data/site/source_health.json`（与直采共用一套库）；`--source / --days / --max-detail / --no-detail / --delay`
- `scripts/sources.py` 新增 `SITE_WATCH` 8 个栏目（`sourceName` 统一为「高校人才网」，栏目名放 `name/column`，保证网站「来源站点」仍是一条）：
  - gx_vet 兽医学(196)、gx_animal 畜牧学(195)、gx_aqua 水产(198)（mode=vet，因栏目含推荐位）
  - gx_lab 实验教辅/助理(241)、gx_inst 自然与应用科研机构(249)、gx_bio 生物学(146)、gx_bme 生物医学工程(181)、gx_sydw 事业单位频道（mode=vet）
  - `BLOCKED` 移除「高校人才网」条目
- `scripts/build_site_data.py`：`tier=="聚合招聘"` 的直采条目 → 渠道 `站点监控`、分级 `aggregator`、`categoryLabel=岗位（站点监控）`、`priority=watch`、`gradeReason=站点监控：高校人才网「栏目」原文`；详情页抓到的 `deadline` 在正文抽不到时兜底写入 `qual.deadline`
- `scripts/run_daily.py`：每日顺序改为 直采 → **站点监控** → 搜索 → 建模 → 建站（`--no-fetch` 时两者一起跳过）
- 网站（`site/template.html`）：来源顺位表新增 ②「聚合站栏目监控」（带 `#srcWatch` 条数）、原②③④顺延；数据来源页新增 5 个 KPI（有效条目 / 元宝搜索 / 站点监控 / 官网直采 / 数据库行数，`#srcTopKpis` 5 列，≤1180px 回 2 列）；渠道配色与详情/列表渠道说明新增「站点监控」；STEP 2c 说明、总览标题描述同步
- 首轮实测（8 栏目）：列表 13/12/18/14/16/20/17/78 → 收录 36 条，全部抓到详情正文，其中 33 条发布于 2026-12、20 条有报名截止、学历全部为博士或博士/硕士；`live.json` 35 → 71 条
- 数据变化：总条目 1465 → **1501**（有效 1165 → **1196**）；渠道 `元宝搜索 1430 / 站点监控 36 / 官网直采 34 / 微信公众号 1`；高校人才网 188 → **219** 条
- 验证：`build_site.py` 通过（6314 KB）；内联 JS `node --check` 通过、93 个 DOM 引用齐全；Chrome headless 实测 `#siteSel` 首项「高校人才网（219）」、页面出现「站点监控」130 处
- 待办：`/search` 与 `/job` 是 SPA，若要按关键词搜全站需走其前端 API（未逆出）；后续可把 91boshi（博士人才网，地区列表 `/zhaopin/<省>/` 可抓）与科学人才网一并纳入 `SITE_WATCH`

**对话 31 — 岗位库精简 + 薪资/入职要求/截止为核心筛选 + 地区多选（2026-12-21）**
- 背景：用户要求删掉无关信息（明确点名「薪资排序」不重要），把**薪资待遇、入职要求（学历/专业）、报名截止日期**作为核心筛选项，地区支持「广东 + 广东下辖市 + 其他城市」多选
- 排序精简（`site/template.html` `#sortSel`）：只保留「按发布时间（默认）/ 按截止日期（先到期在前）/ 实验室·平台岗位置顶」，删除「按可信度 / 按正文长度 / 按薪资从高到低」及对应排序分支（薪资单位月/年混排，按数值排序本就不严谨）
- 新增核心筛选：`#salSel` 薪资待遇（不限 / 只看有薪资待遇 / 只看未标薪资）；`#dueSel` 截止日期（不限 / 7 天内截止 / 30 天内截止 / 已截止 / 未标注截止，按 `expireDate` 与当天差值计算）
- 入职要求：学历 `#degreeSel` + 专业 `#majorSel` 前置到筛选面板最上方并加分组标题
- 地区多选：删除 `#provSel` / `#citySel` 单选下拉，改为 `#regionList` 复选框列表（62 个：广东全省 + 59 城，广东城市置顶）+ 页面顶部 `#cityChips` 多选快捷筹码（广东全省 / 广州 / 深圳 / 佛山 / 东莞 / 珠海 / 中山 / 北京 / 上海 / 杭州 / 南京 / 武汉 / 成都 / 西安 + 高校人才网），支持同时选多个城市，选「广东全省」自动清空其他并覆盖全省；`selCities` Set 为唯一状态源，`syncRegionList()` 双向同步
- 面板分组：入职要求 / 薪资待遇·投递截止 / 地区（可多选，广东优先）/ 来源与类型 / 其他；删除「只看有薪资」`#onlySal`（并入 `#salSel`）
- 联动修改：筛选计数 `activeFilterCount`、重置逻辑、`gotoCity()`（地域页点城市/省份改为写入 `selCities`）、事件绑定数组全部同步；新增 `.fgroup / .regionlist` 样式
- 验证：`build_site.py` 通过（6316 KB）；内联 JS `node --check` 通过、93 个 DOM 引用齐全；Chrome headless 实测：地区复选框 62 个、城市筹码 15 个、`salSel/dueSel` 存在、`onlySal/provSel` 已不存在、首屏 30 行正常渲染

**对话 32 — 高校人才网监控补齐「生物/医学/实验平台」口径（2026-12-21）**
- 背景：用户要求「把高校人才网的监控也加上」。核查发现 8 个栏目脚本早已在跑，但 `keep_item()` 只认兽医/动物关键词，导致**科研机构 16→0、教辅/实验 14→1、事业单位 78→0**，三类高价值栏目等于没覆盖（广州国家实验室、深圳湾实验室、深圳医学科学院等全被丢）
- `scripts/fetch_sources.py`：新增 `BIO_KW`（兽医/动物/畜牧/水产/生物/医学/医科/生命科学/实验/农业/药学/免疫/细胞/基因/病原/疾病）、`BIO_JUNK`（财务/出纳/行政/人事/辅导员/编辑/总监/图书馆/附属中小学/军官/士官/文职等）、`BIO_CORE`（去掉泛词「实验」）；`keep_item()` 新增 `bio` 与 `biolab` 两种口径，排在兽医口径之后、全校性公告之前
- `scripts/sources.py`：`gx_inst`(249 科研机构)、`gx_bio`(146)、`gx_bme`(181)、`gx_sydw`(事业单位) 改 `mode="bio"`；`gx_lab`(241 教辅/实验) 用 `mode="biolab"`（剔掉中科大同步辐射、西湖工学院电子实验室等物理/工程实验室）；`gx_vet`/`gx_animal` 仍 `all`、`gx_aqua` 仍 `vet`
- 数据变化：8 栏目本轮列表 13/12/18/14/16/20/17/78 → 收录 13/12/10/**0**/11/8/6/3，监控新增 21 条（全部抓到详情正文）；清理上一轮口径放进的 17 条噪音（军队医学中心招录、物理实验室、附属医院心理科等）；`live.json` 71 → **77**，`data.json` 1501 → **1507**（有效 1196 → **1204**），渠道 `站点监控 36 → 42`，高校人才网 **236 → 242**
- 监控条目质量：学历 100% 博士/硕士（博士/硕士 30、博士 12），24 条有报名截止；典型新增：广州国家实验室刘军课题组、深圳医学科学院（Shawn Xu Lab、先天免疫与应激反应课题组）、深圳湾实验室（王彦庄、曾健智课题组）、中国医学科学院病原生物学研究所、中国科学技术大学生物医学工程学院
- 验证：`site_watch.py` 三跑均 8/8 源 HTTP 200；`build_site_data.py` + `build_site.py` 通过（6339 KB）；`data.json` 解析正常，`site` 字段高校人才网 242 条、`channel=站点监控` 42 条
- 待办：`site_watch.py` 目前**不做 prune**，口径调整后老条目会留在 `live.json`（本次已手动按新口径清理 17 条），后续可在脚本内加「按当前口径复核已有监控条目」；`gx_lab` 当前 0 条属正常（该栏目当期无生物医学岗）；改动尚未提交/部署

**对话 33 — 高校人才网改为常驻实时监控（2026-12-21）**
- 背景：用户要求「做成监控而不是定时监控：网站那边有最新的话，这边就能看到」
- 探测结论：栏目页背后有轻量列表接口 `GET https://www.gaoxiaojob.com/home/change-latest-announcement?columnId=<id>&page=1`，返回 JSON（`data.list` 为小段 HTML，约 7KB，含最新 12 条：日期 MM.DD / 标题 / 链接 / 地点 / 截止日期 / 是否已下线），8 个栏目 columnId = 196/195/198/241/249/146/181/**4**（事业单位 `/zhaopin/sydw/` 301 重定向到 `/column/4.html`），比整页 400KB 轻得多
- 新增 `scripts/watch_live.py`（常驻守护进程）：
  - 每 `--interval`（默认 120s）轮询 8 个栏目的轻量接口；只对**未见过的链接**回详情页抓正文；`data/site/watch_state.json` 记录每个栏目的已见 URL（首次运行静默建立基线，不误报）
  - 合并写回 `live.json` / `source_health.json`（字段与 `site_watch.py` 完全一致，含 `new/detailOk/detailFail` 等），有新条目时重建 `data.json` + `site/index.html`（约 4s）
  - 新岗位写入 `data/site/inbox.json`（收件箱，保留最近 200 条）；Windows 桌面气泡提醒（PowerShell NotifyIcon，base64 传中文，后台线程不阻塞）
  - 内置本地 HTTP 服务（`ThreadingHTTPServer`，默认 `127.0.0.1:8765`）：`/` 返回 `site/index.html`，`/api/status` 返回状态，`/api/live` 为 SSE 实时推送；`QuietServer` 屏蔽断线 traceback
  - 参数：`--once / --source / --days / --no-detail / --no-notify / --no-serve / --port / --deploy / --open`；单实例锁 `data/site/watch_live.lock`（msvcrt）
- `scripts/sources.py`：`SITE_WATCH` 8 个栏目新增 `column_id`（196/195/198/241/249/146/181/4）
- `site/template.html`：顶栏新增 `#livePill`「● 实时监控 · 检查于 MM-DD HH:MM」；页尾新增 `#liveToast` 横幅 + 脚本——仅在 `127.0.0.1 / localhost` 下启用，订阅 `/api/live`，收到 `type=new` 时弹出「🔔 监控发现 N 条新岗位（高校人才网）」+「刷新查看 / ✕」；线上域名与 file:// 打开不启用
- 新增 `run_monitor.bat`（双击启动监控 + 打开本地页面）；已在「启动」文件夹创建 `兽医求职-实时监控.lnk`（pythonw 隐藏窗口，登录自启）；本次已用 WMI `Win32_Process.Create` 启动常驻进程（pythonw，`--interval 120`）
- 端到端验证：`--once` 首轮静默基线入库 1 条（陆军军医大学基础医学院微生物学教研室，此前 site_watch 漏掉）→ data.json 1507→1508、站点监控 42→43；模拟移除一条后，监控在下一轮 11 秒内检测到 → 抓详情 → 重建站点 → SSE 推送 `type=new` → `inbox.json` 写入，全链路通过；`desktop_notify` 同步验证 PowerShell 返回 NOTIFY_OK；页面内联 JS `node --check` 通过（2 段），新 DOM id 齐全
- 待办：默认只更新本地站点；如需线上同步可加 `--deploy`（每次新岗位部署约 30–60s）；`--interval` 默认 120s 可按需调小；本日改动的提交/推送仍未做

**对话 34 — 修掉「2009 年截止」误抓 + 默认隐藏已截止（2026-12-21）**
- 背景：用户在线上看到「已截止 2009-09-14」的岗位，要求「不要老的数据，展示最新的」
- 根因：`qualification._extract_window()` 在找不到「报名/截止」语境句时退回 `max(all_dates)`，把正文里夹带的往年日期（页脚版权、历史公告、附件说明）当成截止日；59 条条目的截止日落在 2002–2023
- `scripts/qualification.py`：新增 `sane_deadline()`（只接受 `YYYY-MM-DD` 且在「今年−1 ~ 今年+4」区间内），`extract()` 出参前过滤；`site_watch.py` / `watch_live.py` 解析详情页与列表的截止日时同样过这一层
- `scripts/build_site_data.py`：搜索链路与直采/监控链路都加二次校验——`sane_deadline` + 「截止日不得早于发布日期」（`expire_date < nd` 判为误抓，置空），`qual.deadline` 同步清空
- `site/template.html`：筛选面板新增 `#hideExpired`「隐藏已截止（只看还能投的）」，**默认勾选**；`applyFilter()` 中 `expireState==='expired'` 默认剔除（选「截止日期 → 已截止」时自动让路），重置时恢复勾选；事件绑定与 DOM 引用同步
- 数据变化：异常截止（<2024）**59 → 0**；`expireState` unknown 1095 → **1237**、expired 322 → **180**、active 92；截止年份分布 `无 1237 / 2026 212 / 2027 33 / 2025 26 / 2028 1`（2025 的均为 2025 年发布、当年截止，合理）
- 验证：截图里「技术服务经理(动物营养博士)」「研发工程师(兽医分子生物博士)」两条已从「已截止 2009-09-14」变为「未标注截止」，发布日期仍为 2026/12；`build_site_data.py` + `build_site.py` 通过（6345 KB）；内联 JS `node --check` 两段均通过
- 待办：`live.json` 里历史条目的 `deadline` 字段仍是旧值（前端已按 `sane_deadline` 重算，不影响展示）；后续如需彻底清洗可写一次性 prune

**对话 35 — 为云端 24 小时运行做改造（2026-12-21）**
- 背景：用户问「能不能在 TRAE 宝上 24 小时跑」。结论：TRAE 宝是助理，真正的常驻能力是「自动化任务」（支持间隔触发；云端任务可锁屏/睡眠运行，本地任务需电脑唤醒）；TRAE 宝的云端电脑默认休眠，不是常驻守护进程
- 发现两个障碍：① `data/` 整目录被 gitignore，云端克隆缺 `collected.json`（11.6MB / 1430 条），`build_site_data.py` 直接读文件会崩；② 部署依赖本机 `~/.trae-cn/plugins/.../trae-deploy.exe`，云端是否可用未验证
- `.gitignore` 改为「默认忽略 data/，白名单放行云端重建所需快照」：`data/raw/20261215/collected.json`、`stats.json`、`data/site/live.json`、`source_health.json`（仓库因此增约 13MB）
- 新增 `scripts/cloud_refresh.py`：云端一次刷新入口 = 官网直采 → 站点监控 → 建模 → 建站 →（`--deploy`）部署；跳过元宝搜索（云端无 `.env` 密钥）；缺快照时直接报错退出；任一步失败即中止
- 修复监控自动部署崩溃：`deploy_site.py` 失败时 `sys.exit()` 抛 `SystemExit`，原 `except Exception` 兜不住导致进程静默退出 → 改为子进程 `deploy_cloud()` + `except BaseException`；子进程统一注入 `PYTHONUTF8/PYTHONIOENCODING`，解决日志乱码
- 验证：`cloud_refresh.py --no-fetch` 通过（建模 1509 条 / 有效 1206，建站 6345 KB）；`deploy_cloud()` 单独调用返回线上地址；提交 `9bb537a` 已推送
- 待办：云端自动化任务需在「云端运行环境」里创建（本地会话建的任务只能本地跑，且创建后不能改运行环境）；云端能否调用 trae-deploy 未验证，首轮建议先 `--no-fetch` 或看执行历史确认
