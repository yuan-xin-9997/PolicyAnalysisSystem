# 政策分析：会议刻度与主体（设计说明书）

日期：2026-12-11
状态：已实现

## 1. 需求与问题

政策分析页此前只有一条「安全 ←→ 发展」情绪轴。单个数字有两个问题：

1. **信息被压扁**。「扩大内需」「提振消费」这类需求侧措辞在发展/安全轴上都是中性词，一条轴看不出「这一年的重心从供给侧转到了需求侧」。
2. **看不见「提到了谁」**。通稿里反复出现的主体（民营经济、房地产、地方财政、平台经济……）本身就是政策信号，但词频榜只给词，不给主体归类，也不做跨年对比。

因此需要：在情绪轴之外增加一条正交刻度，并把「谁被提到、提了多少、比去年多还是少」变成可核对的数据。

## 2. 设计原则

- **可机械验证**：刻度和主体都是词表 + 确定性计数，不经过大模型，任何一条结论都能回退到具体词和次数。
- **不造数**：证据不足时返回 `score = null`（前端显示「证据不足」），而不是给 0 或按一两个词算一个看起来精确的数。
- **否决可见**：被淘汰的候选刻度连同原因一起返回（`rejected_axes`），让「为什么没有这条轴」可查，而不是看起来像漏做。
- **与篇幅无关**：刻度用占比归一，主体用「每千汉字」归一，长通稿不会因为字多而显得更「重视」某个主体。

## 3. 数据结构

定义随包发布：`src/app/backend/policy_analysis/analysis/resources/axes.json`（打包声明在 `pyproject.toml` 的 `policy_analysis.analysis.resources`）。

```json
{
  "version": 1,
  "axes": [{ "key": "demand_supply", "name": "需求 ↔ 供给",
             "left_label": "需求侧", "right_label": "供给侧",
             "description": "...", "left_terms": ["..."], "right_terms": ["..."] }],
  "subjects": [{ "key": "private_economy", "name": "民营经济",
                 "description": "...", "terms": ["..."] }],
  "rejected_axes": [{ "key": "defense_offense", "name": "防御 ↔ 博弈", "reason": "..." }]
}
```

`analysis/axes.py` 把 JSON 解析成不可变的 `Axis` / `Subject` 定义（`lru_cache` 一次），并加载：

- `AXES_VERSION`：词表版本，改动词表时递增，供外部增量同步判断是否需要重拉。
- `MIN_AXIS_EVIDENCE = 3`：两极命中合计的下限。
- `TOP_TERMS = 5`：接口里每极返回的高频词条数。

「发展 ↔ 安全」这条轴不写进 JSON，直接复用 `analysis/sentiment.py` 的 `DEVELOPMENT_KEYWORDS` / `SECURITY_KEYWORDS`，保证与情绪分同源、同词表。

## 4. 刻度计分

```
left  = 左极词在正文中的命中次数合计
right = 右极词在正文中的命中次数合计
score = (left − right) / (left + right) × 100      # 仅当 left + right ≥ 3
```

- 取值 `-100..100`，正数偏左极，负数偏右极；保留一位小数。
- 词表按「长词优先 + 非重叠」匹配：`扩大内需` 命中后不再计 `内需`，`新质生产力` 不再计 `生产力`。否则长词会被拆开重复计数，刻度虚高。
- 命中合计不足 3 次时 `score = null`、`left_count` / `right_count` 照实返回，前端显示「证据不足」。

## 5. 主体提及

十类主体：民营经济、外资外贸、中小微企业、平台经济、科技创新、房地产、资本市场、地方财政、中央财政、居民收支。

- `count`：主体词命中次数（同样长词优先非重叠，`民营经济` 不会同时计入 `民营`）。
- `per_thousand = count / 汉字数 × 1000`，保留两位小数。
- `count = 0` 的主体照实返回并展示：「这次没提」和「提了很多」一样是信息，隐藏 0 会让读者误以为该类主体不在统计范围内。
- 前端把「本期与基准都为 0」的主体折叠为「未提及」，避免 10 行 0 占满屏幕。

## 6. 基线与差分

复用情绪模块的基线解析（`_baseline_for`）与会议选择（`_scored_meetings`）：

- `comparison=year_over_year`：取上一年、同一公历月份内最近一场计分会议（只比年月，不比日期）；
- `comparison=previous`：取上一场计分会议；
- 只统计有经济议程的会议，无经济议程的会议计入 `excluded`，不参与基线，也不会成为别人的基线。

每场会议输出 `baseline_policy_id` / `baseline_occurred_on`，以及每条刻度的 `baseline_score`、`delta`，每个主体的 `baseline_count`、`baseline_per_thousand`、`delta_per_thousand`。任一侧缺基线时，差分字段为 `null`，前端显示「无基线」，不填 0。

## 7. 接口

`GET /api/v1/analysis/sentiment-axes?category_id=<id>&comparison=year_over_year|previous`

- 权限沿用 `analysis:read`（`require_analysis_page`），与其他分析接口一致；
- `category_id` 省略时使用默认类别；
- 返回 `category`、`comparison`、`axes`（刻度定义）、`subjects`（主体定义）、`rejected_axes`、`excluded`、`items`；
- `items[]` 含 `policy_id`、`title`、`occurred_on`、`han_chars`、基线信息、`axes[]`（得分与两极高频词）、`subjects[]`（次数、每千字、差分与高频词）。

所有响应模型都是 `StrictModel`（`extra="forbid"`、`strict=True`），字段变更必须前后端同步。

## 8. 前端

`views/analysis/SentimentAxesPanel.vue`，挂在情绪图与情绪差分之间，随政策类别与基准切换：

- 顶部切换「同比 / 较上次」，与情绪差分保持同一口径文案；
- 每场会议一行：两条刻度用双向条显示，得分居中显示；`score = null` 显示「证据不足」并给出命中次数；
- 主体按差分绝对值排序，正负用颜色区分，`0` 次与「本期/基准均未提及」分开呈现；
- 被否决的候选刻度以说明行列出，附带原因；
- 加载态、空态（该类别还没有计分会议）与错误态都有独立文案，避免空白。

## 9. 被否决的候选刻度

| 候选 | 否决原因 |
| --- | --- |
| 防御 ↔ 博弈 | 「博弈」一极在四份通稿里只命中 0–2 次；且「竞争」在 2026-04/07 指内卷式竞争而非外部博弈，语义不纯 |
| 公平 ↔ 效率 | 「效率」一极只命中 1–3 次，几乎全部来自「活力」，无法构成稳定刻度 |
| 逆周期 ↔ 跨周期 | 与需求↔供给高度重复，逆周期一极 2–3 次且部分与需求侧词表重叠，单列会重复计分 |

这些候选保留在 `axes.json` 的 `rejected_axes` 中，接口原样返回。

## 10. 测试

- 后端 `src/tests/backend/analysis/test_axes.py`（14 例）：刻度定义顺序、被否决候选可见、得分符号与篇幅无关、证据不足返回 `null`、长词不重复计分、主体最长匹配、主体顺序稳定、每千字归一、服务层基线差分、首场会议无基线、`previous` 口径回溯一场、未知类别报错、接口返回结构、接口权限。
- 前端 `src/tests/frontend/analysis.spec.ts`：刻度区展示两极得分与主体提及、解释被否决的轴。

## 11. 已知局限

- 词表静态随版本发布，不使用类别自定义词表，因此不同类别之间可比，但无法按类别调整措辞；
- 主体只认同义表述中已列出的说法（如「民营企业」与「民营经济」都在词表内），新提法需要更新 `axes.json` 并递增 `AXES_VERSION`；
- 刻度是「用词倾向」，不是政策力度或立场判断；
- 会议必须在经济议程上有足够正文才计分，正文过短的会议不会出现在结果里。
