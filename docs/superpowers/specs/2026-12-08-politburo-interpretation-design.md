# 会议解读：政治局会议逐字差分与受约束解读

> 设计日期：2026-12-08
> 状态：已实现
> 相关：`policy_analysis/interpretation/`、`migrations/versions/0013_politburo_interpretation.py`

## 1. 目标

把「先定位会议、再做逐字差分、最后翻译成制度动作并给出可证伪判断」这套人工方法，变成系统里可重复执行、结果可核对的功能：每采集到一篇新的政治局会议通稿，都能产出一份结构化的差分与解读。

设计上的核心判断是**先算后读**：所有能机械验证的部分由脚本产出，大模型只负责解释已经算出来的差异，并且它的输出要被脚本反过来校验。

### 非目标

- 不推断人事安排、派系或未公开信息。
- 不做投资建议，不输出买卖标的。
- 不替代政府工作报告、预算报告等后续文件的落地分析；中央经济工作会议只做同一会议系列内的逐字差分，不与政治局会议互相比较。
- 不追求「每篇文章都大有深意」的叙事；相反，系统的主要工作量在于**证明某些差异可能没有政策含义**。

## 2. 数据流

```
policies(政治会议类别)
  └─ profiles: 会议定位 / 议程识别 / 四类基线
       └─ differ: 六类差异 + 词频矩阵 + 首次/消失 + 干扰因素
            └─ rotation: 三年窗口的取向迁移 / 措辞档位 / 删除整句
                 └─ llm: 严格 JSON 解读（仅读差分，含主线与迁移）
                 └─ guardrails: 引文核验 / 解释完备性 / 语气降级 / 判断可验证性
                      └─ meeting_interpretations + interpretation_predictions
```

脚本层在没有大模型时独立可用；大模型调用失败时任务仍然成功，结果降级为「仅脚本差分」并在页面上标明。

## 3. 会议定位（`profiles.py`）

### 3.1 会议系列

解读按「系列」组织，一个系列 = 一类制度上同源的会议通稿。目前两个系列：

| 系列 | 识别方式 | 类型标签 | 基线范围 |
| --- | --- | --- | --- |
| `politburo` 中共中央政治局会议 | 类别 code = `politburo_meeting` | 4 月 / 7 月 / 12 月 / 临时 | 同系列历史通稿 |
| `cewc` 中央经济工作会议 | 类别 code = `central_economic_work_conference` 或名称 = `中央经济工作会议` | 年度会议 | 同系列历史通稿 |

类别由用户在任务表单里创建时 code 是 `custom_<hash>`，因此 CEWC 以名称为准、code 为兼容别名。中央经济工作会议类别下会混入三类非通稿稿件：同日发布的图片说明与短讯（正文不足 600 汉字）、以及「与会同志谈…」「侧记」「述评」这类侧记/评论。它们在装载时即被排除：既不进会议列表，也不会成为别人的基线。

系列隔离是硬约束：政治局 12 月会议与中央经济工作会议同在 12 月，若共用「去年同期」口径，中央经济工作会议的基线会落到上一年的政治局会议上，议程差异会被读成政策转向。因此 `select_baselines` 先按 `series` 过滤，再做「去年同期 → 同类型上次 → 上一场 → 全部历史」的选择。

### 3.2 类型与议程

- **类型**：政治局会议按 `occurred_on` 落在 4/7/12 月记为常规会议，其余记为临时会议；中央经济工作会议固定记为 `annual`（年度会议）。临时会议本身是强信号，因此单独标注而不合并。
- **议程**：从标题与前 400 字识别经济、纪检、全会、审议文件、人事，多个议程以 `+` 连接。这一项直接喂给「干扰因素」。
- **段落角色**：导语（议程）、会议认为、会议强调、会议指出、会议同意、此前、会议还研究、其他。分类在剥离「新华社…电」电头之前完成，否则议程句会被当成电头丢掉。
- **四类基线**：在同一系列内，去年同期 → 同类型上次 → 上一场 → 全部历史（上限 60 场）。主基线按此优先级取第一个可用的。历史基线只用于「首次出现」与「连续出现后消失」的历史坐标。

## 4. 差分（`differ.py`）

中文通稿一个自然段常常就是一整句，直接按段配对会产出几百字的「改写」，无法引用也无法判断。因此先把段落切成**条款单元**（按句号、分号切分；超过 56 字的再按逗号合并成约 34 字的块），再做配对。

- **配对**：条款间做 `SequenceMatcher`，相似度 ≥ 0.42 才配对；角色不同时要求 ≥ 0.8，避免把纪检条款和经济条款配成一对。
- **片段化**：配对成功后，只有改动占比不超过 55% 才拆成字符级片段（如「更加」「研究→建设」），否则保留整条款改写。
- **六类差异**：`add` / `delete` / `rewrite` / `reorder` / `frequency` / `punctuation`。前四类直接来自配对结果，`frequency` 来自词表矩阵中变化 ≥ 2 的主题，`punctuation` 是跨度 ≤ 4 字的片段改动。
- **首次与消失**：以全部历史通稿为坐标。「消失」除了「基准有、本次无」，还包含「此前连续两场都有、本次没有」。
- **干扰因素（关键）**：由数据算出，不是模型猜的。
  - `agenda_change`：两次通稿议程不同 → 只出现在一侧的段落可能是议程变化；
  - `role_shift`：段落类型增减；
  - `length_change`：篇幅变化超过 10% → 篇幅压缩本身就足以造成删词；
  - `convention`：年度通稿的表述轮换是常态。

  这些条目会被写进提示词，要求模型先排除再谈政策含义。

## 4.2 取向迁移（`rotation.py`）

逐字差分解答「今年删了什么」，答不出「这条线往哪走」。取向迁移把人工解读里的跨年对照做成脚本：窗口取同系列最近三个自然年（每年最后一场，`WINDOW_YEARS=3`），对 11 个领域（就业与人工智能、分配与共同富裕、消费与产能、房地产、基建与投资、地方财政与化债、资本市场、创新与资本来源、区域布局、外贸外资、绿色转型）各配两套词表，按年统计命中。

- **转向判定**：比较「旧取向」与「新取向」的命中差。今年的新取向命中高于去年、且旧取向下降 → `flip`（翻转）；新取向集中出现且累计到阈值 → `shift`（强化）。强度取两向差值，低于 `MIN_FLIP_STRENGTH=2` / `MIN_SHIFT_STRENGTH=4` 不出候选，最多保留 12 条。
- **段落位置**：记录领域命中的段号与段落标题（截断 26 字），年份之间位置变化标 `moved`。资本市场从「体制改革」段搬进「安全底线」段这类迁移，在人工解读里就是「优先级变化」。
- **措辞档位（`QUALIFIERS`）**：同一目标的固定搭配按强度排序，例如房地产目标 `止跌回稳(3) > 着力稳定(2) > 努力稳住(1)`、财政 `保持必要 > 保持适当`、货币政策 `适度宽松` 一类。命中必须落在主语窗口（`QUALIFIER_WINDOW=24`）内并取最长匹配，否则 2026 年的「促进投资止跌回稳」会被误记成房地产目标——这是实测踩到的坑。
- **删除整句**：去年有、今年没有的句子，须 ≥24 汉字、含至少一个领域词、且与今年任一句相似度 < 0.62（否则是改写，属于 `differ` 的职责）。三条过滤把参会名单、电头与纯行文改写挡在外面。

输出结构 `rotation = {version, series, years[], domains[], candidates[], qualifiers[], cuts[], coverage}` 写入 `diff_json.rotation`，并整体喂给提示词。窗口不足时 `coverage.sufficient=false`、候选为空，提示词要求模型不要编造趋势。

命令行 `scripts/compare_meeting_rotation.py` 复用同一引擎，供运维在服务器上核对（默认 Markdown 表，`--json` 输出原结构，`--year` 指定窗口终点）。

## 5. 解读（`llm.py` + `prompts.py`）

### 5.1 主线与迁移条目

- 兼容 OpenAI 风格的 `POST {base_url}/v1/chat/completions`；`base_url` 可以是裸域名、`/v1` 或完整端点。
- 输出必须是单个 JSON 对象，包含 `mainline`、`rotations`、`headline`、`one_liner`、`sections`、`readings`、`institutional`、`predictions`、`caveats`。
- `mainline` 是一句话主线（「从 X 转向 Y」）加窗口内逐年一句；`rotations` 只能写脚本给出的候选领域，每条带机制、受益/受损、可观察信号、置信度与跨年引文。提示词把「措辞档位」「删除整句」列为必引证据。
- JSON 抽取使用括号配平扫描（能正确处理字符串内的花括号和代码围栏）；不合法或缺少必需字段时，用错误信息修复重试一次，仍失败则任务降级。
- 输入差分超过 `max_input_chars` 时按长度裁剪，优先保留差异最大的条目。
- 系统提示词与用户提示词中的会议名称取自差分里的 `meeting.series_label`（「中共中央政治局会议」或「中央经济工作会议」），模型不会被告知成另一个系列的会议。

## 6. 护栏（`guardrails.py`）

护栏是这套功能区别于「让模型写一篇文章」的地方。每条规则都对输出做机械修改，并把修改记录写进 `guard_json`，前端展示在「质量护栏」里。

| 规则 | 触发 | 处理 |
| --- | --- | --- |
| 引文核验 | 引文去空白后不是原文子串 | 删除引文；若该条目标为 `fact`，降级为 `inference`；记录退回 |
| 事实必须带引文 | `color=fact` 但无引文 | 降级为 `inference` |
| 解释完备性 | `translations` 少于 2 条，或全部 `basis=policy` | 标记 `risk=high`，进入过度解读列表 |
| 绝对化用语 | 命中词表（史无前例、必将、暴涨…） | 替换为中性表述，记录命中词与路径 |
| 判断可验证 | 缺 `claim`/`verify_indicator`/`falsified_if`；`verify_by` 非法、距今天数 < 14 或 > 730 | 剔除该条判断，记录原因 |
| 置信度校准 | 条目 ≥ 4 且 `high` 占比 > 50% | 把部分非事实条目的置信度下调 |
| 迁移跨年引文 | `rotations[].evidence[].quote` 不在窗口内任何一年原文，或有效引文少于两条 / 只覆盖一年 | 删除对不上的引文；不足两条的标 `risk=evidence_thin`，`high` 降 `medium`；缺 `domain` 的条目整条丢弃 |
| 引文对题 | 条目的全部引文都不含该领域取向词（脚本词表） | 标 `risk=quote_off_topic`，`high` 降 `medium`；引文逐字存在但与论点无关时不放行 |

判断台账的写入是**一次性**的：`claim`、`confidence`、`verify_indicator`、`verify_by`、`falsified_if` 写入后不再提供更新入口；回看只能写 `outcome`、`reviewed_at`、`reviewed_by`、`review_note`，且第二次回看会被拒绝（409）。逾期未回看的条目在统计里单列，命中率按置信度分组，用于检验「高置信度是否真的更准」。

## 7. 数据模型

- `meeting_interpretations`：一次解读对应一条记录，`task_id` 唯一，保存 `diff_json`、`narrative_json`、`guard_json`，以及 `llm_status`（disabled/succeeded/failed）和 `llm_model`。
- `interpretation_predictions`：判断台账，`interpretation_id` 外键级联；`confidence` 与 `outcome` 有 CHECK 约束，判断字段非空有 CHECK 约束。
- `analysis_tasks.task_type` 增加 `politburo_interpretation`，复用分析任务的状态机、日志与恢复逻辑；执行时由 `AnalysisRunner` 委派给 `InterpretationService.run`。

## 8. API

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/analysis/politburo/meetings` | analysis | 可解读的会议（含 `series`/`series_label`）与是否已解读 |
| POST | `/api/v1/analysis/politburo/interpretations` | analysis + CSRF | 为单篇会议创建解读任务 |
| POST | `/api/v1/analysis/politburo/scan` | 管理员 + CSRF | 立即扫描并排队未解读会议（上限 20） |
| GET | `/api/v1/analysis/politburo/interpretations/{task_id}` | analysis | 解读详情 |
| GET | `/api/v1/analysis/politburo/policies/{policy_id}/interpretation` | analysis | 按政策取详情 |
| GET | `/api/v1/analysis/politburo/predictions` | analysis | 判断台账 |
| GET | `/api/v1/analysis/politburo/predictions/stats` | analysis | 命中率与逾期统计 |
| POST | `/api/v1/analysis/politburo/predictions/{id}/review` | 管理员 + CSRF | 回看，一次性 |

## 8.1 自动触发

两条触发路径，共用同一个 `InterpretationService.enqueue`，因此去重口径一致。

**采集完成钩子**：`TaskWorker` 在 `runner(task_id)` 返回后调用 `on_finished(task_id)`；`main` 把它接到 `_auto_interpret_after_crawl`。钩子按 `crawl_task_items` 反查本次任务真正写入的会议：

```sql
SELECT DISTINCT i.policy_id
FROM crawl_task_items i
JOIN policies p ON p.id = i.policy_id
JOIN policy_categories c ON c.id = p.category_id
WHERE i.task_id = :task_id AND i.status IN ('stored','updated')
  AND c.code = 'politburo_meeting' AND p.merged_into_policy_id IS NULL
```

只认 `stored`/`updated` 是关键：每日重抓会把同样的文章记成 `duplicate`，用「所有未解读会议」做判断会让每天重抓都重新触发一次。钩子抛异常只会记日志，不影响采集任务本身的终态。

**每日兜底扫描**：`TaskScheduler.sync_jobs` 在 `daily_scan` 开启时注册一个 `interpretation-scan` 的 cron 任务，每天 `daily_scan_hour` 点触发 `scan_and_enqueue`，覆盖「钩子没跑成」「归档脚本直接写库」等情况。

两条路径都调用同一个入队方法。入队时的判定按最新一条解读记录的 `llm_status`：

| 最新记录 | 已配置模型 | 未配置模型 |
| --- | --- | --- |
| 无记录 | 入队 | 入队 |
| `disabled`（只有脚本差分） | **重新入队（升级）** | 跳过 |
| `succeeded` | 跳过 | 跳过 |
| `failed` | 跳过（需手动重跑） | 跳过 |

- 已有 `pending`/`running` 解读任务的政策一律跳过，避免钩子与扫描同时触发时重复入队；
- 单次入队不超过 `max_per_run` / `daily_scan_limit`；
- `failed` 不自动重试：坏 key 或上游故障会让每场会议每天都失败一次，交给人工判断更可控。

升级会新建一条解读记录而不是覆盖旧的（`get_detail` 取最新一条，列表按政策去重）。这样一来，「先无模型跑一遍、之后再补模型」是正常路径，而不是需要人工回填的例外。

页面上，会议下拉框把三种状态显式写出来——「已解读」/「仅脚本差分」/「模型调用失败」；只要有 `disabled` 记录，页面顶部会提示这些场次会在配置模型后自动补做。

## 9. 配置

```json
{
  "llm": {
    "base_url": "",
    "api_key": "",
    "model": "",
    "timeout_seconds": 180,
    "temperature": 0.2,
    "max_input_chars": 60000,
    "max_output_tokens": 4096,
    "trust_env": true
  }
}
```

`base_url` 或 `model` 为空即视为未配置，不影响脚本层。环境变量覆盖遵循既有约定，例如 `POLICY_ANALYSIS_LLM__API_KEY`。

自动触发与节流：

```json
{
  "interpretation": {
    "auto_on_collection": true,
    "max_per_run": 5,
    "daily_scan": true,
    "daily_scan_hour": 4,
    "daily_scan_limit": 10
  }
}
```

`trust_env` 决定是否沿用环境里的 `HTTP(S)_PROXY`。默认沿用，便于访问境外接口；当模型服务在内网时须设为 `false`，否则请求会被全局代理吞掉并返回 502。

## 10. 测试

- `test_differ.py`：类型判定、电头剥离、议程角色、基线选择、确定性、六类差异、首次/消失、干扰因素。
- `test_guardrails.py`：引文命中与退回、事实降级、解释完备性、绝对化降级、判断可验证性、置信度校准、迁移条目的跨年引文核验。
- `test_rotation.py`：三年窗口与系列隔离、翻转/强化判定、措辞档位降格、同词异主语不计入、删除整句过滤、窗口不足、确定性、提示词携带计数。
- `scripts/test_compare_meeting_rotation.py`：命令行输出（表格 / JSON / 缺年份报错）。
- `test_llm.py`：端点拼接、JSON 抽取边界、请求体与鉴权头、错误不泄露密钥、修复重试。
- `test_interpretation_service.py`：纯脚本运行、带模型运行、模型失败降级、幂等、回看不可改判、逾期统计。
- `test_interpretation_api.py`：列表、创建、详情、按政策查询、批量排队、非政治局会议拒绝、参数校验、权限。
- 前端 `interpretation.spec.ts`：未解读提示、差分与首次/消失渲染、竞争解释与依据、护栏展示、创建后刷新。
- `test_auto_trigger.py`：采集钩子只排队本次写入的会议、重抓重复条目不再触发、已解读与已排队去重、单次上限、worker 钩子调用与异常隔离、定时任务注册与回调。

## 11. 已知限制

- 词表是人工维护的（`resources/terms.json`，117 个词），新提法需要补充才会进入矩阵；不过「首次出现」判定依赖词表，漏词会漏判。
- 条款切分基于标点，遇到通篇不加标点的通稿会退化为一整段配对。
- 判断复盘依赖人工回看，系统不自动抓取验证指标对应的数据。
- 接口前缀仍是 `/api/v1/analysis/politburo`：系列是行为层的概念，路径为避免破坏已有调用方而未改名。
- 中央经济工作会议目前只有 2025、2026 两年的通稿入库，历史基线不足时「去年同期」会退化到「上一场」或「无基线」，页面会照实标注。
- 大模型输出质量取决于所用模型；护栏能挡住格式与语气问题，挡不住「解释得头头是道但方向错了」。
