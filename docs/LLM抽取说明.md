# LLM 抽取脚本使用说明

## 一、管道位置

```
元宝搜索(SearchPro) → data/probe/*.json  [原始响应，永不改]
        ↓  keywords.py 关键词矩阵驱动
        ↓  extract.py（本脚本）
data/normalized/*.jsonl  [结构化记录]
        ↓  人工复核
curated 层 → 前端展示
```

## 二、两个脚本

### 1. `scripts/keywords.py` — 关键词矩阵

共 **94 条**查询，按优先级分批：

| 优先级 | 条数 | 用途 |
|---|---|---|
| P0 | 27 | MVP 必跑，覆盖全部 9 个维度 |
| P1 | 30 | 补充细分（具体机构名、岗位族） |
| P2 | 37 | 长尾扩展（城市交叉、细分口碑） |

维度分布：岗位 12 / 高校院所 10 / 国企民企 10 / 外企 8 / 实验室 6 / 薪资 8 / 任职要求 6 / 口碑 14 / 城市 20。

```bash
python scripts/keywords.py --stats                    # 统计
python scripts/keywords.py --list --priority P0       # 查看 MVP 批次
python scripts/keywords.py --export --priority P0     # 导出 data/queries/keywords.json
python scripts/keywords.py --payloads --priority P0   # 输出可直接传给 SearchPro 的 payload
```

参数设计依据（来自 `元宝搜索接入报告.md` 实测）：
- 岗位类用短时效（`m6`/`y1`）——招聘信息新鲜度决定价值
- 口碑/薪资类用长时效（`y2`）——经历需要时间沉淀
- 全部 `NeedContent=true`——实测正文从 ~900 字提升到 ~1400 字
- 不用 `Site`（通用版失效）、不用 `Mode`（仅旗舰版）

### 2. `scripts/extract.py` — LLM 结构化抽取

抽取内容对应数据库设计：

- **unit**：单位识别 + 消歧（内置 19 个常见单位别名库，长度优先匹配 + 城市锚点校验，模糊时标 `needs_review` 交人工）
- **job**：岗位标题、岗位族、学科、城市、学历要求
- **requirement**：任职要求拆成结构化条目（学历/专业/论文/经历/证书/年龄/其他）
- **compensation**：薪资分字段 + 口径归一（首年现金 / 三年总包 + 置信度 + 原文保留）
- **reputation**：口碑六轴（薪资兑现/工作强度/成长空间/管理氛围/稳定性/专业匹配），`polarity` -2~+2，**每条必须带原文证据句，且证据句必须在正文中逐字出现，否则丢弃**——这是防止 LLM 编造的关键约束

## 三、薪资口径归一规则

这是站点可信度的核心，`normalize_salary()` 实现了：

| 指标 | 计算方式 |
|---|---|
| 首年现金 | 年薪 + 年终 + 签字费 + 安家费 + 房补 + 其他现金 |
| 三年总包 | 首年现金 + 后两年常规现金（年薪 + 年终）× 2 |
| 一次性费用 | 签字费/安家费**只算首年**，不重复计入后两年 |
| 科研启动费 | **单列，不计入现金收入** |
| 置信度 | high（拆出月薪且≥2字段）/ medium（仅年薪或月薪）/ low（规则推断） |

所有结果保留 `raw_text` 原文 + `warnings`（口径提示），展示时永远标口径，绝不只给一个数字。

## 四、配置 LLM 后端

### 重要：旧版混元已迁移

`hunyuan.tencentcloudapi.com` 的旧模型（`hunyuan-turbo` 等）已于 2026-06 全线迁移到 **TokenHub**，旧密钥 + TC3 签名方式不再可用。脚本已内置迁移提示。

### 方案 A：腾讯云 TokenHub（推荐，国内速度快）

1. 到 `console.cloud.tencent.com/tokenhub/apikey` 创建 API Key
2. 到 `console.cloud.tencent.com/tokenhub/inference` 开启模型免费体验/后付费
3. 填 `.env`：

```ini
LLM_PROVIDER=openai
LLM_BASE_URL=https://tokenhub.tencentmaas.com/v1
LLM_API_KEY=你的TokenHub_Key
LLM_MODEL=hy3-preview
```

### 方案 B：DeepSeek（性价比高，json_object 支持好）

```ini
LLM_PROVIDER=openai
LLM_BASE_URL=https://api.deepseek.com
LLM_API_KEY=sk-你的key
LLM_MODEL=deepseek-chat
```

### 方案 C：mock（无 Key，跑通管道用）

```bash
python scripts/extract.py --input <file> --provider mock
```

mock 模式只输出空壳结构，用于验证读取→去重→输出链路，不产生真实抽取。

## 五、运行

```bash
# 自测核心函数（无需 Key，必须全绿）
python scripts/extract.py --selftest

# 单文件抽取
python scripts/extract.py --input data/probe/1215_210002_q_兽医博士_薪资_待遇.json

# 批量抽取（先跑通 P0 关键词对应的搜索结果）
python scripts/extract.py --input-dir data/probe --output data/normalized/all.jsonl

# 限制条数（调试用）
python scripts/extract.py --input <file> --limit 3
```

输出为 JSONL，每行一条记录，含 `source`（URL/站点/标题/查询词）、`unit`、`job`、`requirements`、`compensation`、`experience`、`reputation`、`needs_review`。`needs_review=true` 的记录需人工复核后再进 curated 层。

## 六、防编造设计

这类站点一旦被发现有假数据就完了，脚本做了三层防护：

1. **证据句校验**：`reputation` 的 evidence 必须在原文中逐字出现，否则该条被丢弃
2. **置信度分级**：薪资拆不出月薪就降级，规则推断标 low
3. **消歧保守**：单位名模糊匹配或城市锚点缺失，标 `needs_review=true`，绝不强行挂 unit_id

调用 LLM 时 `temperature=0.1` + `response_format=json_object`，最大化稳定性。
