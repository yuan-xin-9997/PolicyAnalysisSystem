# policy-analysis Specification

### Requirement: 政策图谱双视图

系统 SHALL 在政策图谱页面提供「政策图谱」和「政策时间轴」两个标签。政策图谱 SHALL 沿用按发布时间分类别泳道的展示与区间筛选；政策时间轴 SHALL 按政策发生时间把多个政策类别的节点叠加到同一坐标轴，并 SHALL 支持类别复选、缩放、节点间隔提示和点击查看详情。

同一类别、同一发生日期关联多篇政策时，时间轴 SHALL 提供逐篇打开详情的入口，间隔统计 SHALL 保留同日两节点之间的零天间隔。

#### Scenario: 切换政策时间轴

- **WHEN** 用户打开政策图谱页面并选择「政策时间轴」标签
- **THEN** 系统按发生时间展示所选类别的政策节点，多个类别以不同颜色和泳道叠加在同一坐标轴上
- **AND** 取消类别复选后只保留剩余类别，点击节点进入政策详情

#### Scenario: 保留政策图谱

- **WHEN** 用户切回「政策图谱」标签
- **THEN** 系统保留原有发布时间泳道、类别筛选和区间筛选能力

### Requirement: 政策节点作为离散标的

系统 SHALL 把每个可见政策暴露为按发生时间排序的事件节点，并 SHALL 提供只读外部接口 `GET /api/v1/policies/nodes`。响应 SHALL 包含每个节点的发生时间、政策标题和原文链接，且 SHALL 用机器可读字段声明这是事件驱动的离散标的：不存在按日或按周的连续观测，节点之间不得补 0 或前值。

#### Scenario: 订阅中央全会节点

- **WHEN** 外部系统使用具有 `policies:read` 的凭据按 `category_code=central_committee_plenum` 查询
- **THEN** 系统按发生时间返回十六大以来历次中央全会公报节点，每个节点包含 `occurred_on`、`title` 和 `canonical_url`
- **AND** 响应声明 `series.kind=discrete_event`、`series.regular=false`、`series.frequency=irregular`，并给出节点间隔

#### Scenario: 游标分页期间补采历史节点

- **WHEN** 外部系统使用 `next_cursor` 分页，且同一轮翻页期间补采了历史事件
- **THEN** 同一轮各页 SHALL 使用相同的 `generated_at` 和稳定的节点排序键
- **AND** 本轮完成后以该水位请求下一轮增量时，SHALL 返回本轮开始后写入的历史节点

#### Scenario: 非事件日期

- **WHEN** 外部系统查看两个节点之间的日期
- **THEN** 系统不返回该日期的观测记录，也不生成零值或沿用前值的记录

#### Scenario: 节点接口权限

- **WHEN** 凭据缺少 `policies:read` scope 或所属用户没有政策数据库页面权限
- **THEN** 系统拒绝请求且不返回政策数据

### Requirement: 政策情绪词表和经济会议措辞

系统 SHALL 对默认情绪词表使用长词优先的非重叠匹配。同一类别的管理员自定义词表 SHALL 沿用原计数方式，外部情绪接口 SHALL 通过模型版本标识全局计分口径更新。

#### Scenario: 对照政治局经济议程

- **WHEN** 用户选择一场中央政治局经济会议和同比或较上次基准
- **THEN** 系统分别选取上年同月或按发生日期在先的上一场经济会议，标出一般观察时点之外的会议
- **AND** 系统用相同主题词表统计两期经济议程正文，展示匹配次数、每千汉字次数及差值，提供两期原文来源
- **AND** 同一议题可配对时显示两期原句并标出差异，基准或经济议程正文缺失时显示资料状态

#### Scenario: 政策分析权限

- **WHEN** 具有政策分析权限的用户通过页面、API 或 MCP 发起对照
- **THEN** 系统只读返回同一份对照结果和基准信息，不创建分析任务

## Purpose
为已入库政策提供可追溯的分词统计和文本特征比较，辅助阅读与检索。
## Requirements
### Requirement: 政策多选与分词分析任务创建
系统 SHALL 允许具有政策分析页面权限的用户在政策列表中勾选一篇或多篇政策，并 SHALL 提供「分词分析」操作创建分析任务；创建接口 SHALL 校验 CSRF 与政策分析页面权限，并 SHALL 限制单次任务政策数量不超过配置上限。

#### Scenario: 单篇政策分析
- **WHEN** 用户勾选一篇政策并点击「分词分析」
- **THEN** 系统创建一个 `word_frequency` 类型的分析任务，返回任务 ID，并在政策分析页面开始轮询任务状态

#### Scenario: 多篇政策批量分析
- **WHEN** 用户勾选多篇政策并点击「分词分析」
- **THEN** 系统创建一个包含全部所选政策的分析任务，跨页保留选中状态，任务异步执行不阻塞列表页

#### Scenario: 未选择政策
- **WHEN** 用户未勾选任何政策即点击「分词分析」
- **THEN** 系统拒绝创建任务并提示需选择至少一篇政策

#### Scenario: 超出单次任务政策上限
- **WHEN** 用户勾选的政策数量超过配置的 `max_policies_per_task`
- **THEN** 系统拒绝创建任务并提示超出上限

#### Scenario: 未授权创建分析任务
- **WHEN** 不具有政策分析页面权限的用户请求创建分析任务
- **THEN** 系统拒绝请求且不创建任务

#### Scenario: 缺少 CSRF 令牌
- **WHEN** 已授权用户的创建请求缺少有效的 X-CSRF-Token
- **THEN** 系统拒绝请求

### Requirement: 后台异步分词与词频统计
系统 SHALL 以异步任务执行 NLP 流程：中文分词（jieba）→ 停用词过滤 → 词频统计 → TF-IDF → 关键词共现；分词与统计算法 SHALL 为无 I/O 的纯函数；任务 SHALL 在独立线程池执行且不阻塞 HTTP 请求。

#### Scenario: 异步执行不阻塞请求
- **WHEN** 创建任务接口返回
- **THEN** 任务在后台线程池执行，创建接口立即返回任务 ID 与 pending 状态

#### Scenario: 服务中断后恢复
- **WHEN** 服务在分析任务 running 时中断并重启
- **THEN** 系统将中断的 running 任务标记为 failed，不影响新任务执行

#### Scenario: 分词与停用词过滤
- **WHEN** 系统对政策正文执行分词
- **THEN** 系统使用 jieba 分词并过滤停用词表中的词，仅保留有效词进入词频统计

### Requirement: TF-IDF 以选中政策集合为语料
系统 SHALL 以本次任务选中的政策集合作为 TF-IDF 语料（每篇政策为一个文档），为每个词计算其在该篇政策的 TF-IDF 值；当语料文档数不大于 1 时 SHALL 以 idf=1 兜底避免负值或除零。

#### Scenario: 多篇政策 TF-IDF
- **WHEN** 任务包含多篇政策
- **THEN** 系统基于选中集合计算每个词的 idf，并为每个 (任务, 政策, 词) 存储该篇 frequency 与 tfidf

#### Scenario: 单篇政策 TF-IDF 兜底
- **WHEN** 任务只包含一篇政策
- **THEN** 系统以 idf=1 计算 tfidf，不产生负值或除零错误

### Requirement: 关键词共现关系
系统 SHALL 对任务级 TOP-N 关键词两两统计「同时出现在同一篇政策」的篇数作为共现计数，并 SHALL 以 word1 < word2 规范化入库；关系图 SHALL 仅展示 TOP-N 范围内的关键词节点与共现边。

#### Scenario: 计算共现关系
- **WHEN** 任务完成词频统计
- **THEN** 系统对 TOP-N 关键词两两计算共同出现的政策篇数并存入关系表

#### Scenario: 关系图展示
- **WHEN** 用户查看任务的关系图
- **THEN** 系统返回 TOP-N 关键词节点及其共现边，前端以力导向图展示

### Requirement: 分析结果持久化与历史查询
系统 SHALL 持久化每个任务的词频结果、TF-IDF、共现关系与任务日志，并 SHALL 支持历史任务列表与历史结果查询；历史结果 SHALL 不因新任务创建而丢失。

#### Scenario: 持久化词频结果
- **WHEN** 任务执行完成
- **THEN** 系统将每篇每词的 frequency、tfidf 与共现关系持久化到数据库

#### Scenario: 查询历史任务
- **WHEN** 用户在政策分析页面查看历史任务列表
- **THEN** 系统返回历史分析任务分页列表，用户可点击查看任一历史任务的结果

#### Scenario: 查询词频排行
- **WHEN** 用户查看某任务的词频排行
- **THEN** 系统返回聚合后的关键词、总频次与 TF-IDF，支持按频次或 TF-IDF 排序与 TOP-N 限制

### Requirement: 前端分析视图
系统 SHALL 在政策分析页面提供词频排行、词云与关键词关系图三个视图；视图 SHALL 在任务完成后展示结果，任务进行中 SHALL 展示轮询状态；所有时间 SHALL 以北京时间显示。

#### Scenario: 词频排行视图
- **WHEN** 任务完成后用户查看词频排行 Tab
- **THEN** 系统展示 TOP 关键词、出现次数与 TF-IDF，支持按次数或 TF-IDF 排序

#### Scenario: 词云视图
- **WHEN** 用户查看词云 Tab
- **THEN** 系统以词云展示高频关键词，词的大小反映频次

#### Scenario: 关系图视图
- **WHEN** 用户查看关系图 Tab
- **THEN** 系统以力导向图展示关键词共现关系

#### Scenario: 任务进行中状态
- **WHEN** 任务处于 pending 或 running
- **THEN** 页面展示进行中状态并持续轮询，直到进入终态后展示结果或错误

### Requirement: 多政策差异比对
系统 SHALL 允许用户选择两篇或多篇不同政策创建 `policy_comparison` 任务，并 SHALL 基于政策正文生成结构化差异分析报告；报告 SHALL 持久化并可从历史任务再次查看。

#### Scenario: 创建政策比对任务
- **WHEN** 用户选择至少两篇不同政策并点击「政策比对」
- **THEN** 系统异步创建政策比对任务，并跳转到政策分析页面轮询任务状态

#### Scenario: 选择数量不足
- **WHEN** 用户只选择一篇政策或重复提交同一篇政策
- **THEN** 系统拒绝创建任务并提示至少需要两篇不同政策

#### Scenario: 生成差异分析报告
- **WHEN** 政策比对任务执行成功
- **THEN** 报告展示政策概览、全部政策共同关键词、每篇核心关键词以及每两篇政策的相似度、共同重点和各自独有重点

#### Scenario: 多篇政策两两比对
- **WHEN** 用户选择 N 篇政策且 N 大于 2
- **THEN** 系统生成 N×(N−1)/2 组两两差异，不遗漏任意政策组合



### Requirement: 文本特征比较能力边界与追溯
系统 SHALL 将至少两篇不同政策的已入库正文作为比较输入，输出共同及各自独有关键词与余弦相似度；页面 SHALL 明确称为「文本特征比较」，不得将关键词差异表述为法律效力、条款冲突或版本替代判断。

#### Scenario: 查看比较报告
- **WHEN** 用户查看已完成的比较任务
- **THEN** 页面说明输入、输出与能力边界，并为每篇政策提供政策详情链接，用户可继续查看正文与原文链接核验上下文

#### Scenario: 关键词解释
- **WHEN** 报告展示独有关键词
- **THEN** 文案称为独有关键词，不暗示另一篇政策没有相关条款

### Requirement: 会议解读的系列归属与服务端筛选

系统 SHALL 把可解读通稿区分为「中共中央政治局会议」与「中央经济工作会议」两个系列，并 SHALL 在会议清单接口上提供 `series` 过滤参数（取值 `politburo`、`cewc`）。过滤 SHALL 在数据库查询层完成：不传 `series` 时返回全部可解读会议，传了就只返回该系列，响应中每项 SHALL 带 `series` 与 `series_label`。前端切换系列 SHALL 重新请求后端，不得以拉取全量再本地筛选作为唯一手段。

基线选择 SHALL 只在同系列内进行（去年同期 → 同类型上次 → 上一场），中央政治局会议与中央经济工作会议不得互为基线。

#### Scenario: 按中央经济工作会议筛选

- **WHEN** 调用方请求 `GET /api/v1/analysis/politburo/meetings?series=cewc`
- **THEN** 系统只返回中央经济工作会议通稿，`series_label` 为「中央经济工作会议」
- **AND** 与不传参数时的总数相比，两个系列各自返回的条数之和等于全量条数，且集合互不重叠

#### Scenario: 非法系列取值

- **WHEN** 调用方传入 `series` 之外的取值（如 `series=unknown`）
- **THEN** 系统按参数校验失败拒绝请求，不返回未过滤的全量清单

#### Scenario: 前端切换系列

- **WHEN** 用户在会议解读页面把系列从「全部」切到「中央经济工作会议」
- **THEN** 页面重新请求带 `series=cewc` 的接口并只展示该系列会议，自动选中该系列最近一场

### Requirement: 大模型解读、降级与失败可诊断

系统 SHALL 在配置了 `llm.base_url` 与 `llm.model` 时调用 OpenAI 兼容的 `/chat/completions` 接口，仅以脚本层差分作为输入，输出严格 JSON（分节解读、差异解读、制度翻译、可证伪判断）。未配置模型时系统 SHALL 照常产出脚本层差分，并把记录标注为「仅脚本差分」（`llm_status=disabled`），不得伪装成已解读。

模型返回非 2xx 时，任务日志 SHALL 记录状态码与一段上游错误正文，且 SHALL 把密钥替换为掩码；模型返回空正文且 `finish_reason=length` 时，SHALL 明确提示输出被截断并建议提高输出上限。配置模型后，已有「仅脚本差分」记录 SHALL 变为可升级并由每日扫描按上限逐批补做；`llm_status=failed` 的记录 SHALL NOT 自动重试。

可证伪判断的验证时间点 SHALL 以会议日期为基准（会议日期 + 14 天 到 + 24 个月），不得以「今天」为基准：补录的历史会议必须同样产出可回看的判断，护栏报告 SHALL 用 `thresholds.prediction_anchor` 标出基准日期。模型返回的判断少于 3 条时，系统 SHALL 用同一份差分再请求一次判断，去重后合并（最多 5 条）；补充失败 SHALL NOT 影响已生成的解读。

#### Scenario: 补录历史会议仍产出判断

- **WHEN** 解读一场 2005 年的通稿且配置了模型
- **THEN** 判断的 `verify_by` 落在 2005-12 之后 14 天到 24 个月之间，状态为「已到期、待回看」，而不是被护栏判为「验证时间点过近」而全部剔除

#### Scenario: 启用模型后补做

- **WHEN** 运维在 `service.env` 配置 `POLICY_ANALYSIS_LLM__BASE_URL`、`__API_KEY`、`__MODEL` 后重启服务
- **THEN** `GET /api/v1/settings/effective` 的 `sources` 显示 `llm.*` 来自 `environment`
- **AND** 重新触发的解读任务写入 `llm_status=succeeded`、带质量护栏结果与可证伪判断

#### Scenario: 推理型模型吃满输出预算

- **WHEN** 模型把全部 `max_tokens` 用于思考、正文为空且 `finish_reason=length`
- **THEN** 任务日志记录「大模型输出被截断」并提示提高 `llm.max_output_tokens` 或更换非推理模型
- **AND** 脚本层差分结果仍被保存，记录状态为 `failed` 且不自动重试

#### Scenario: 上游超时或额度不足

- **WHEN** 网关或厂商返回 503/429 等错误
- **THEN** 任务日志包含状态码与上游原因摘要，密钥不出现在日志中
- **AND** 该篇记录保持 `failed`，其余会议照常继续

### Requirement: 独立离线演示
系统 SHALL 提供 `python -m policy_analysis.demo --data-dir <目录>`，将三份原创 MIT 授权虚构正文初始化到指定独立数据库，并准备独立密码文件；重复执行 SHALL 幂等且不重置现有账号，命令不得输出口令。

#### Scenario: 无外部服务体验
- **WHEN** 使用者按 README 指定演示数据库与密码文件路径启动
- **THEN** 可在无 WebFetch 或大模型密钥的情况下登录、检索样本、分词并比较文本特征
