# 开发与运维参考

从原 README 保留的实现与操作细节；快速体验请先阅读根目录 README。

## AI API 与 MCP

登录后从侧栏 **系统管理 > AI 接入** 进入 `/settings/ai-access`。所有已登录用户可创建和分页管理自己的凭据，选择本人拥有的权限和有效期；完整密钥仅创建后显示一次，支持复制及确认撤销。普通用户不能创建管理员范围的凭据，也不能管理他人凭据。页面展示当前部署环境地址、真实工具清单和客户端兼容说明，不需要手工提取 Cookie 或 CSRF Token。

系统提供独立 Bearer 凭据访问现有 `/api/v1` 核心业务 API，并提供官方 Python MCP SDK 的 `/mcp/` Streamable HTTP 服务，共 23 个政策、采集及分析工具。MCP 使用 OAuth client_credentials 机器扩展及短期、绑定 resource 的令牌；网页登录和现有权限继续有效。

完整地址、凭据创建/撤销、scope、OpenAPI、客户端示例、工具清单、限流/幂等/审计、部署备份与迁移回滚见 [AI 接入文档](ai-integration.md)。实际开发、测试与部署状态见 [交付状态](ai-delivery-status.md)。不声明支持尚未实现的交互式 OAuth 客户端。

## 本地开发

### 前置条件

- Python 3.12
- Node.js `^20.19.0 || >=22.12.0`
- npm（随 Node.js 安装）

在仓库根目录创建后端虚拟环境并安装开发依赖：

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

安装前端锁定依赖：

```bash
npm --prefix src/app/frontend ci
```

### 配置

[`src/config/app.json`](../src/config/app.json) 只保存无密钥配置。配置优先级从高到低为：

1. `POLICY_ANALYSIS_` 前缀的环境变量；
2. `src/config/app.json`；
3. 代码中的非环境默认值。

嵌套配置使用双下划线分隔。例如，以下命令只展示虚构占位符，运行时应替换为本机密钥，并且不得把真实值提交到版本库：

```bash
export POLICY_ANALYSIS_AUTH__SESSION_SECRET='replace-with-a-long-random-session-secret'
export POLICY_ANALYSIS_WEBFETCH__BASE_URL='http://127.0.0.1:33333'
export POLICY_ANALYSIS_WEBFETCH__API_KEY='replace-with-your-webfetch-api-key'
```

数据库文件和密码文件默认使用项目内相对路径。服务器端口在 `src/config/app.json` 中配置为 `30080`。

### 首次准备登录账号

首次本地运行前创建 `src/data/password.txt`，每行格式为：

```text
username:password:role
```

`role` 只能是 `admin` 或 `user`。首次部署请显式设置独有的管理员口令（不要使用公开默认值）：

```text
# 将占位符替换为密码管理器生成的随机口令
admin:REPLACE_WITH_RANDOM_PASSWORD:admin
```

先创建 `src/data` 目录，并确保 `password.txt` 只允许当前用户读写。在 Linux 或 macOS 上可以执行：

```bash
mkdir -p src/data
touch src/data/password.txt
chmod 600 src/data/password.txt
```

将自行设置的账号写入新文件后即可首次登录。不要把生产账号、生产密码或任何服务密钥写入 README、配置文件或提交记录。

### 启动与访问

先构建前端，再从仓库根目录启动后端；FastAPI 会提供已构建的单页应用：

```bash
npm --prefix src/app/frontend run build
.venv/bin/uvicorn policy_analysis.main:app --app-dir src/app/backend --host 127.0.0.1 --port 30080
```

本地访问地址：

- 系统页面：<http://127.0.0.1:30080/>
- 存活检查：<http://127.0.0.1:30080/health/live>
- 就绪检查：<http://127.0.0.1:30080/health/ready>

系统页面支持宽度 320px 及以上的现代 Chrome、Edge、Safari 和 Firefox 浏览器。手机和平板端通过页面顶部的菜单按钮打开导航抽屉；政策、任务、规则和分析结果等宽表格可在表格区域内左右滑动，不会带动整个页面横向滚动。桌面端继续使用左侧导航栏。

线上由 `policy-analysis.service` 统一管理进程并读取部署目录的 `service.env`。Jenkins 每次部署会把 `POLICY_ANALYSIS_VERSION`（`v0.<提交数>`）与 `POLICY_ANALYSIS_COMMIT_SHA` 写进 `service.env`，其余键（WebFetch、AI 接入等）原样保留；页面左下角与 `/api/v1/system/info` 显示的版本号即来自这两个变量。Jenkins 在验证通过后通过 systemctl 停服、更新、启动，并检查服务状态与就绪接口；不再单独启动 uvicorn。Jenkins 用户需获准免密执行该服务的 start/stop 命令。部署保留线上 `src/config/app.json`、`service.env` 和数据库。运维使用 `systemctl status policy-analysis` 查看状态、`journalctl -u policy-analysis` 查看日志。

## 平台阶段验证

从仓库根目录运行后端测试、静态检查和格式检查：

```bash
.venv/bin/pytest src/tests/backend/test_platform_smoke.py -v
.venv/bin/ruff check src/app/backend src/tests/backend
.venv/bin/ruff format --check src/app/backend src/tests/backend
.venv/bin/pytest --cov=policy_analysis --cov-report=term-missing --cov-fail-under=80 src/tests/backend -q
```

运行前端类型检查、静态检查、单元测试和生产构建：

```bash
npm --prefix src/app/frontend run type-check
npm --prefix src/app/frontend run lint
npm --prefix src/app/frontend run test -- --run
npm --prefix src/app/frontend run build
npm --prefix src/app/frontend run test:e2e
```

`test:e2e` 使用 Playwright 启动 Vite 开发服务器，并通过浏览器网络拦截模拟安全的后端测试数据，覆盖管理员登录、主导航、政策检索、政策详情纯文本展示、手工触发采集任务、任务详情日志，以及 320px、390px、768px 视口的移动导航和页面溢出检查等主路径。

主菜单页面会缓存已加载数据，重复进入时先展示缓存内容并后台刷新；首次加载显示骨架屏，路由切换会回到页面顶部，避免短暂空白或停留在旧的滚动位置。

## 政策图谱页面

政策图谱与政策数据库共用 `policies` 页面权限。页面包含两个标签：

- 「政策图谱」：按具体发布时间展示库内政策，支持类别分泳道、区间筛选和统计；
- 「政策时间轴」：按发生时间把多个政策类别的离散节点叠加到同一坐标轴，可复选类别、拖动底部滑块缩放时间范围，悬停查看发生时间/标题/类别/距上一节点天数，点击节点进入政策详情；单类别时显示同类事件间隔统计。窄屏下横轴自动改为稀疏年份刻度并避让重叠，图表随容器宽度重排，类别标签允许换行，页面不产生横向滚动。

「政策图谱」标签的行为：

- 横轴按政策的具体发布时间（北京时间）定位，纵轴按政策类别分泳道；
- 每个类别分配固定的颜色和标记形状（圆形、方形、菱形、三角形、六边形），同一类别的政策使用相同视觉编码，悬停或键盘聚焦显示标题、时间、类别和发布部门；
- 类别复选框支持多选，可一键全选或清空；时间轴范围保持稳定，便于对比不同类别；
- 图表上方的时间范围卡片提供「近1月 / 近3月 / 近1年 / 近3年 / 全部」快捷筛选，快捷范围以最新政策时间为终点向前计算；
- 时间范围卡片同时提供可拖动范围、区间日期/政策数/类别数统计和「清除选择」；
- 点击时间点进入对应政策详情；移动端和窄屏通过时间轴区域横向滚动查看；
- 数据来自轻量只读接口 `GET /api/v1/policies/timeline`，不返回正文；单次最多返回 10,000 条，超出时页面明确提示仅展示最早部分。

「政策时间轴」标签读取 `GET /api/v1/policies/nodes`，按 `occurred_on` 排序并以类别为泳道；接口返回离散标的声明、类别目录、节点间隔与增量同步字段。页面以固定水位游标最多读取 20 页（每页 500 条）。同类同日的政策共用一个标记，打开后可逐篇选择，间隔按政策条目统计。

## 政策数据库页面

政策数据库为有 `policies` 页面权限的用户提供以下查询与阅读能力：

- “标题关键词”仅在政策标题中执行包含匹配；
- “正文全文检索”使用 SQLite FTS5 trigram 索引查询政策正文，一至二字短词使用安全的字面包含匹配；
- 发布部门、政策类别和政策来源使用数据库中已有政策派生的下拉选项，不需要手工输入 ID；
- 表格中的类别名称可点击，立即按该类别重新筛选并回到第一页；其他筛选条件保持不变；
- 发生时间表示会议召开或政策文件发布的日期，发布时间表示网页文章时间；两列同时展示；
- 发布时间与最近抓取时间支持升序、降序切换，并明确显示“最早优先”或“最新优先”；
- 所有筛选、分页和排序状态写入 URL，可通过刷新或分享链接恢复；
- 政策详情以纯文本显示正文，按换行/空行切分为段落分段渲染并对每段首行缩进两个汉字宽度，不解析或执行抓取内容中的 HTML；正文段落结构来自抓取 HTML 的 `<p>` 元素（见下节），存量无换行正文安全兜底为单段渲染。

相关只读 API：

- `GET /api/v1/policies/filters`：返回去重且稳定排序的 `publishers`、`categories`、`sources`；选项仅包含至少关联一条政策的数据；
- `GET /api/v1/policies`：支持 `keyword`、`full_text`、`publisher`、`category_id`、`source_id`、发布时间/抓取时间范围、分页及排序参数；多个条件使用 AND 组合；
- `GET /api/v1/policies/{policy_id}`：返回政策元数据和纯文本正文。

接口均要求登录并具有政策数据库页面权限。页面显示时间统一转换为北京时间。需求行为与技术决策分别维护在 OpenSpec 变更的 `specs/policy-database-experience/spec.md` 和 `design.md` 中。

## 政策分析页面

政策分析页面为有 `analysis` 页面权限的用户提供基于政策正文的词频分析能力：

- 在政策数据库页面勾选一篇或多篇政策，点击「分词分析」创建分析任务（支持跨页保留选中）；
- 后台异步执行中文分词（jieba）、停用词过滤、词频统计、TF-IDF（以选中政策集合为语料）与关键词共现计算；
- 任务完成后提供三个视图：词频排行（支持按频次/TF-IDF 排序）、词云（ECharts wordCloud）、关键词关系图（ECharts Graph 力导向）；
- 页面内展示任务状态与历史分析任务列表，所有时间以北京时间显示。
- 页面顶部提供「政策用词情绪」图：按所选政策类别提取可见政策的标题与正文，横轴为发生时间，纵轴为 -100（安全）到 +100（发展）的用词得分；发展词与安全词按出现次数计分，±15 以内为均衡；同类政策按发生时间连线，悬停点可查看词频依据；点击圆点选中政策并联动下方措辞对照，选中后可从图下「选中政策」栏点击「查看政策详情」，移动端双击圆点或桌面端双击也会直接打开；
- 管理员可在情绪图下方按政策类别编辑发展词和安全词；保存后该类别立即按新词表重算，其他类别继续使用系统默认词表；「恢复系统默认」删除该类别自定义配置；类别配置版本号随保存/恢复递增，外部增量同步可据此判断是否重拉；
- 系统默认词表采用长词优先的非重叠匹配。「稳定预期」「扩大内需」「挑大梁」计入发展，「系统性风险」「风险外溢」计入安全。类别自定义词表沿用逐词计数；
- 情绪图下方的「会议措辞对照」可选中央政治局经济会议，按上年同期或上一场同类会议对照。展示议题和核心词的次数、每千汉字次数、差值与通稿链接，成对原句标出措辞变化。临时经济会议单独标记，基准缺失或正文不足时显示对应状态；
- 情绪图下方新增「会议刻度与主体」：除发展↔安全外再给一条「需求↔供给」刻度，得分仍按 `(左极−右极)/(左极+右极)×100` 归一，与篇幅无关；两极命中合计不足 3 次时显示「证据不足」，不给 0 分。右侧按每千汉字列出民营经济、外资外贸、中小微企业、平台经济、科技创新、房地产、资本市场、地方财政、中央财政、居民收支十类主体的提及次数与同比/较上次变化，`0` 次也照实显示。被否决的候选刻度（防御↔博弈、公平↔效率、逆周期↔跨周期）连同原因随接口返回；
- 勾选至少两篇不同政策后，可点击「文本特征比较」异步生成文本特征比较报告；报告包含政策概览、共同关注点、核心关键词，以及全部两两组合的文本特征相似度、共同关键词和各自独有关键词；
- 文本特征比较报告与任务一同持久化，可从历史分析任务中再次查看。

相关 API：

- `POST /api/v1/analysis/tasks`：创建分析任务，body `{ policy_ids: [...] }`，返回 `{ task_id, status }`（需 CSRF 与 analysis 页面权限）；
- `POST /api/v1/analysis/comparison-tasks`：选择至少两篇不同政策创建差异比对任务；
- `GET /api/v1/analysis/tasks/{task_id}/comparison-report`：查询已完成任务的结构化文本特征比较报告；
- `GET /api/v1/analysis/sentiment?category_id=...`：按类别返回政策用词情绪点、词频依据和可选类别列表；
- `GET /api/v1/analysis/sentiment-axes?category_id=...&comparison=year_over_year|previous`：返回刻度定义、被否决候选、每场会议的刻度得分与主体提及（含基准值与每千字归一）；
- `GET /api/v1/analysis/meeting-wording?policy_id=...&comparison=year_over_year|previous`：只读会议措辞对照，省略政策 ID 时选择最新有经济议程正文的会议；
- `GET /api/v1/analysis/sentiment-keywords`：返回系统默认词表、每个类别的生效词表、是否自定义及类别版本；
- `PUT /api/v1/analysis/sentiment-keywords/{category_id}`：管理员保存类别自定义词表；
- `DELETE /api/v1/analysis/sentiment-keywords/{category_id}`：管理员恢复类别默认词表；
- `GET /api/v1/analysis/policy-sentiment`：面向外部系统的只读情绪数据接口，支持分页、类别/发生时间/更新时间过滤；认证与字段说明见 [政策用词情绪数据接口](integration-policy-sentiment.md)；
- `GET /api/v1/policies/nodes`：面向外部系统的只读政策节点接口，按类别返回离散事件的发生时间、标题和原文链接，并声明非每日/每周连续的离散形态；使用 `policies:read` scope，说明见 [政策节点（离散标的）数据接口](integration-policy-nodes.md)；
- `GET /api/v1/analysis/tasks`：历史任务分页列表；
- `GET /api/v1/analysis/tasks/{task_id}`：任务状态详情；
- `GET /api/v1/analysis/tasks/{task_id}/words?top=50&sort_by=frequency|tfidf`：聚合词频结果；
- `GET /api/v1/analysis/tasks/{task_id}/relations?top=50`：关键词共现关系与节点；
- `GET /api/v1/analysis/tasks/{task_id}/logs`：任务日志。

分析任务在独立线程池执行（`analysis.max_workers` 可配，默认 1），与采集任务解耦；单次任务政策数上限 `analysis.max_policies_per_task`（默认 100）。配置项见 `src/config/app.json` 的 `analysis` 节。

## 政策节点接口

`GET /api/v1/policies/nodes` 把每个可见政策视为一个事件节点，按 `occurred_on` 排序。响应中的 `series.kind=discrete_event`、`series.regular=false`、`series.frequency=irregular` 与 `series.statement` 共同声明：只有事件发生时才有观测，两个节点之间没有 0 值或前值；每个政策类别各自构成一条独立序列。`days_since_previous` 与 `series.gap_days` 给出事件间隔，方便外部系统检查密度。中央全会序列的类别代码为 `central_committee_plenum`。

默认采集场景中的「中国共产党中央委员会公报」导入十六大以来 33 次全会公报的种子清单。该规则使用 `seed_only`，不配置 RSS/栏目发现入口；采集时只处理种子清单中的已核验 URL。归档页面通过公报正文中的「（YYYY年M月D日……通过）」确定事件日期，因此页面转载时间不会影响节点日期。

同日原稿提供准确发布时间时，采集保留时、分、秒。十七届一中全会改用温州党建网的完整版公报。已有旧版专题摘要或二十届三中全会午夜时间的部署，可在备份数据库后运行 `.venv/bin/python -m scripts.repair_plenum_archive` 预览，确认后追加 `--apply` 定点修复。

## 会议解读的运行与配置

会议清单接口 `GET /api/v1/analysis/politburo/meetings` 支持 `series` 参数（`politburo` / `cewc`），过滤发生在 SQL 层：不传时返回全部可解读会议，传了就只返回该系列，`series_label` 随之给出中文标签。页面上的系列筛选直接把参数发给后端，不再拉全量再在前端筛。

解读分两层，脚本层永远可用，模型层按配置决定：

- 脚本层：会议定位、基线选择（去年同期 → 同类型上次 → 上一场，且只在同系列内选）、六类逐字差分、首次/消失词、词频矩阵与干扰因素。
- 模型层：把上面的差分交给 OpenAI 兼容的 `/chat/completions` 接口，要求严格 JSON（分节解读、差异解读、制度翻译、可证伪判断），返回后过三道护栏（引文逐字命中、竞争解释、绝对化用语降级）。

模型配置走 `llm` 段，生产上更推荐用环境变量覆盖（`service.env` 里的 `EnvironmentFile`，不要写进仓库）：

| 环境变量 | 说明 |
| --- | --- |
| `POLICY_ANALYSIS_LLM__BASE_URL` | OpenAI 兼容根地址，例如内网网关 `http://<gateway>/v1` 或 `https://api.deepseek.com/v1` |
| `POLICY_ANALYSIS_LLM__API_KEY` | 网关/厂商密钥；填写后系统配置页只显示掩码 |
| `POLICY_ANALYSIS_LLM__MODEL` | 模型 ID，需与网关 `/v1/models` 返回的 ID 一致 |
| `POLICY_ANALYSIS_LLM__MAX_OUTPUT_TOKENS` | 输出上限，默认 4096；≤ 8000 通常够一份解读 |
| `POLICY_ANALYSIS_LLM__TRUST_ENV` | 网关在内网时设为 `false`，避免被全局代理接走 |

### 取向迁移的离线核对

解读任务里的「三年取向迁移」由脚本算出（`interpretation/rotation.py`），可以脱离模型单独核对：

```bash
# 打印最近三年的领域表、候选转向、措辞档位与删除整句
sudo -n -u jenkins /opt/policy-analysis/.venv/bin/python \
  scripts/compare_meeting_rotation.py --series cewc

# 只看 JSON（便于接入别的检查），或指定窗口终点
python scripts/compare_meeting_rotation.py --series cewc --year 2025 --json
```

判断口径（都可从输出里直接核对）：

- **窗口**：同系列最近三个自然年、每年取最后一场；不足两年时 `coverage.sufficient=false` 且不产出候选。
- **翻转 / 强化**：今年新取向命中上升、旧取向下降记 `flip`；新取向集中出现记 `shift`；强度取两向差值。
- **措辞档位**：同一目标的不同强度表述按档位排序，降一档即 `downgrade`。命中必须在主语窗口内，`促进投资止跌回稳` 不算房地产档位。
- **删除整句**：去年有、今年没有、≥24 汉字、含领域词、且不是今年某句的改写。参会名单与电头不会出现。

大模型写的 `rotations` 只解释这些候选，且每条要有今年与去年各一条逐字引文；引文核验不过会被删除，只剩一年的条目降级为「证据不足」。页面在无模型时退回展示候选表。

选模型的经验：单篇解读的差分提示词约 3 万字符，输出是一份几百到两千字的 JSON。实测非推理的 flash 级模型（数秒到半分钟一篇）能把分节解读、差异解读、制度翻译与可证伪判断都写满；推理型模型要么吃光 `max_tokens` 只剩空正文，要么在网关侧 120 秒超时。换模型后不必重配别的东西，改 `POLICY_ANALYSIS_LLM__MODEL` 重启即可。

改完重启 `policy-analysis.service`，`GET /api/v1/settings/effective` 的 `sources` 会显示 `llm.* = environment`。

两类常见的「配了但不成功」：

- **推理型模型返回空内容**：思考 token 计入 `max_tokens`，推理一长就把预算吃光，`content` 为空、`finish_reason=length`。此时日志写「大模型输出被截断」，提高 `POLICY_ANALYSIS_LLM__MAX_OUTPUT_TOKENS`（如 8000）或换非推理模型。这条诊断在 `llm.py` 里，不再笼统报「空内容」。
- **历史会议没有判断**：判断的可证伪窗口以会议日期为基准（`thresholds.prediction_anchor`），1990 年代的会议也能产出「已到期可回看」的判断；若某场仍无判断，先看任务日志里的「补充可证伪判断失败」，再看护栏 `rejected_predictions` 的拒绝原因（缺证伪条件、时间点过近/过远）。
- **网关/厂商 120 秒超时**：单篇解读的差分提示词约 3 万字符，慢模型会在网关侧超时，返回 503 并在错误信息里带上游原因（如「所有提供商均不可用（主账号：超时）」）。这类记录状态是 `failed`，不会自动重试；换快模型后手动重跑该篇即可。错误信息里的密钥会被替换成 `***`。

启用模型后，已有「仅脚本差分」（`llm_status=disabled`）的记录会变为可升级：每日扫描按 `interpretation.daily_scan_limit` 逐批补做，也可以用 `POST /api/v1/analysis/politburo/scan`（带 `limit`）或逐篇 `POST /api/v1/analysis/politburo/interpretations` 立即补。补某一系列时可以先用 `?series=cewc` 取清单再逐篇触发。

## 政策采集后端

### 正文编码与存量盘点

网页正文出现集中替换字符时，采集会尝试读取 WebFetch 存档的原始字节，按网页声明恢复中文。段落版本仍损坏时使用可读的提取正文。两个版本均损坏时记录 `ARTICLE_TEXT_ENCODING_INVALID`，保留该政策已入库的数据。

在部署目录运行以下命令。先用只读模式盘点并预览恢复来源，再用有数据库写权限的部署账号应用。应用前使用 SQLite 一致性备份。命令读取现有配置和 `service.env`。

```bash
.venv/bin/python -m scripts.repair_policy_encoding
.venv/bin/python -m scripts.repair_policy_encoding --refetch
.venv/bin/python -m scripts.repair_policy_encoding --refetch --apply
```

也可用 `--policy-id` 限定单篇。修复正文时保留旧版本以供审计，更新正文哈希和增量同步时间，全文检索索引由 SQLite 触发器更新。输出中的 `analysis_task_ids` 可用于核对受影响的存量分析任务。

采集后端通过 WebFetch 服务获取 RSS、栏目页面和文章正文。运行前需要配置：

```bash
export POLICY_ANALYSIS_WEBFETCH__BASE_URL='http://your-webfetch-service'
export POLICY_ANALYSIS_WEBFETCH__API_KEY='replace-with-your-webfetch-api-key'
```

采集规则的 `discovery` 配置支持为栏目入口选择抓取策略：`channel_fetch_mode` 取值 `auto`/`http`/`browser`（默认 `auto`，保持原有行为）。对列表由 JS 动态加载的栏目页（如新华网时政要闻页），可将其设为 `browser`，采集器会通过 WebFetch 的浏览器渲染模式等待页面加载完成后再解析文章链接；渲染失败时自动回退 HTTP 抓取静态骨架。旧任务快照不含该字段时按默认值处理。

管理员登录后，可以在任务中心的采集规则页面维护规则。

采集规则页面的“类别”支持选择已有类别或选择“新建类别…”并填写名称，例如“中央委员会全会”。保存规则时会同时创建类别，同名类别自动复用，后续规则可直接选择。类别用于文章归档和筛选，包含词、排除词用于限定采集范围；仅填写类别名称不会自动添加采集关键词。新增和编辑均支持此操作，仅管理员可保存。API 请求使用 `category_code`（已有类别）或 `category_name`（新类别名称，去除首尾空白后 1–256 字符），二者必须且只能提供一个；PATCH 未提供类别字段时保留原类别。保存失败时新类别一并回滚。

每条采集规则自带触发方式（`trigger_mode`）：

- **手工触发（manual）**：仅在任务中心手工创建采集任务，系统不会自动运行；
- **定时运行（schedule）**：按北京时间 5 段 Cron 表达式（`cron_expression`）由调度器自动创建采集任务，同时也支持手工立即触发一次；
  - 保存定时配置后默认停用（`schedule_enabled=false`），确认手工回填结果正确后再勾选「启用定时运行」；
  - 启用定时的规则必须处于启用状态；把规则切回手工触发会自动清空 Cron 与下次执行时间；
  - 规则列表展示 Cron、启停状态、下次执行与上次执行时间，均以北京时间显示。

首次回填建议流程：

1. 创建或确认来源、政策类别和采集规则；
2. 先使用 `POST /api/v1/tasks` 手工触发一次回填；
3. 通过 `GET /api/v1/tasks/{task_id}` 查看终态和进度；
4. 通过 `GET /api/v1/tasks/{task_id}/items` 查看每篇候选文章的处理结果；
5. 通过 `GET /api/v1/tasks/{task_id}/logs` 查看采集日志和失败原因；
6. 确认政策库检索结果正确后，再在采集规则中启用定时运行。

常见失败会记录为稳定的 `reason_code`，例如标题未命中、正文过短、超出回填窗口、来源非官方、重复政策或 WebFetch 临时不可用。任务调度使用单进程 worker 和 APScheduler；`/health/ready` 会在 SQLite 可用且 worker 已启动时返回就绪。

采集器在入库前会对正文进行清洗并恢复段落结构：由于 WebFetch 的 `generic.article` 适配器会把正文压成单行空格拼接、丢失 `<p>` 段落，采集判定通过后额外调用 `fetch_text` 取回原始 HTML，优先解析 `<div id="detail">` 内的 `<p>` 块还原段落（`<p>` 缺失时回退到扁平正文），再剥离网页页面装饰信息——包括开头的面包屑（含「新华网 > > 正文」双 `>` 变体）、栏目、带空格时间戳（如「2022 12/ 14」）与「来源：」页眉行，以及结尾的编辑署名（「策划：」「监制：」「新华社音视频部制作」「新华通讯社出品」等）、「【纠错】」「【责任编辑:xxx】」标记、「阅读下一篇：N …」推荐区块和尾部纯数字跟踪 ID，并归一化段落空白；清洗在计算内容哈希与写入正文前完成，使去重与存储均基于段落化纯政策正文，且不改变采集判定阈值。段落抓取失败或解析为空时自动回退扁平正文并记录告警日志，绝不阻断采集。

已入库政策的历史正文可使用 `scripts/reclean_policy_content.py` 重洗，脚本对每条 `content_text` 重算 `content_hash`，仅更新确有变化的行（幂等，可重复执行），`policies_fts_au` 触发器会同步全文索引。两种模式：

- **扁平清洗（默认）**：对存量 `content_text` 应用新版清洗规则，剥离页脚/工具栏/编辑署名等装饰。但 WebFetch 适配器会把标题预置在正文最前，使页眉（`新华网 > 时政 > 正文 … 来源：新华网`）不在行首，行首锚定的清洗正则无法剥离它，且扁平正文无法分段。
- **重抓分段（`--refetch`）**：按每条政策的 `canonical_url` 重新抓取原始 HTML，从 `<p>` 元素还原段落结构（天然排除位于 `<p>` 之外的标题与页眉），彻底去页眉并恢复多段正文。抓取失败或解析为空时安全回退到扁平清洗，绝不因重抓失败阻塞清洗。需配置 WebFetch（`base_url`/`api_key`）。

用法（App 运行环境，venv 已激活，`service.env` 已注入 WebFetch 配置）：

```bash
python scripts/reclean_policy_content.py --dry-run              # 预览扁平清洗将变更的行
python scripts/reclean_policy_content.py                         # 扁平清洗写库
python scripts/reclean_policy_content.py --refetch --dry-run     # 预览重抓分段将变更的行
python scripts/reclean_policy_content.py --refetch               # 重抓 HTML 还原段落并写库
```

### 默认采集场景与种子清单

系统首次启动会按 `DEFAULT_SCENARIOS` 自动初始化下列采集场景（每个场景绑定一个政策类别、一条采集规则与一份已核验种子清单；新增场景只需新增 `ScenarioSpec` 与对应 JSON 资源）：

| 场景 | 政策类别 | 采集规则名 | 回填窗口 | 种子清单 |
| --- | --- | --- | --- | --- |
| `politburo` | 中央政治局会议 | 中央政治局会议 | 20 年 | `collectors/resources/xinhua_politburo_seed_urls.json` |
| `politburo_people` | 中央政治局会议 | 中央政治局会议（人民网存档） | 20 年 | `collectors/resources/people_politburo_seed_urls.json` |
| `finance_council` | 中央财经委员会会议 | 中央财经委员会会议 | 9 年 | `collectors/resources/xinhua_finance_council_seed_urls.json` |
| `state_council_executive` | 国务院常务会议 | 国务院常务会议 | 5 年 | `collectors/resources/xinhua_state_council_executive_seed_urls.json` |
| `csrc_party_committee` | 中国证监会党委会会议 | 中国证监会党委会会议 | 10 年 | `collectors/resources/csrc_party_committee_seed_urls.json` |
| `cewc` | 中央经济工作会议 | 中央经济工作会议 | 20 年 | `collectors/resources/xinhua_cewc_seed_urls.json` |
| `cewc_official_archive` | 中央经济工作会议 | 中央经济工作会议（历年通稿存档） | 20 年 | `collectors/resources/12371_cewc_archive_seed_urls.json` |
| `cewc_npc_archive` | 中央经济工作会议 | 中央经济工作会议（人大网历史存档） | 25 年 | `collectors/resources/npc_cewc_archive_seed_urls.json` |

中央政治局会议由两条规则共同采集：`politburo`（新华网）保留 52 条 2021-08 至 2026-08 的已核验通稿；`politburo_people`（人民网存档）收录 98 条 2012-11-17 至 2021-06-01 的通稿，来自中国共产党新闻网「中央政治局会议」资料页，覆盖十八届以来每届任期内的全部公开会议。两条规则写入同一政策类别，按发生日期与事件签名去重。由于人民网页面 `<h1>` 常省略会议主题，采集器对经核验的人民网种子改用页面 `<title>` 还原完整标题（剥离「--新闻报道-人民网」等后缀），正文仍按 `<p>` 段落还原。2008-2011 年的官方页面已从新华网旧域名、中国政府网和人民网旧 `/GB/` 路径下线（分别返回 404/403），清单暂无法补齐；采集窗口已放宽到 20 年（上限 30 年），后续取得可核验 URL 时可直接追加，无需再改规则。

中央经济工作会议由三条规则共同采集：`cewc`（新华网）按 12 月 11:00 与 21:00 调度，发现并采集当年通稿，种子清单固定 2025 与 2026 两篇以验收适配器；`cewc_official_archive`（共产党员网存档）收录 2012–2024 共 13 篇历年通稿，来源为共产党员网（12371.cn）的「历年中央经济工作会议」专题；`cewc_npc_archive`（中国人大网存档）收录 2005–2008、2010–2011 共 6 篇更早的通稿，来源为中国人大网（npc.gov.cn）的人大会议与新闻存档页。三条规则写入同一政策类别 `central_economic_work_conference`，按发生日期与事件签名去重，后两条均为手工触发、不参与定时调度。三条规则的排除关键词都带上 `与会同志`、`侧记`、`评论`、`观察`、`综述`、`解读`、`学习贯彻`、`图集`、`组图`、`图解`、`速览`、`现场丨`、`图片`、`视频`，让发现阶段就不去抓这些同题稿件；启动时 `bootstrap.py:_merge_exclude_keywords` 会把缺失的关键词补进已有规则（只增不减，不覆盖管理员手工添加的词）。历年存档的用途是「去年同期」基线：没有这些存档，每年的解读只能报 `no_baseline`。

覆盖范围为 2005–2026 年，只有 2009 年缺失：该年通稿在中国人大网、新华网旧域名、中国政府网旧路径、`ce.cn`（正文截断到 922 字）、中国新闻网（正文 2744 字且无分页）和 `sina`（1107 字）都无法取得可提取的完整正文，其余来源只有转载站（71.cn 等重印页面的发布时间是 2014-12-09，会把会议年份算错）。除 2009 年外，逐年都有上一年的同系列基线。

采集器对 `http://` 开头的候选显式使用 WebFetch 的 `mode=http`：`auto` 策略会先尝试 https，而这类站点没有 TLS 端口，握手即失败。中国人大网、共产党员网、中国政府网、求是网的存档页若没有电头，发布者按域名回退；「来源： 人民日报;2011-12-15 08:49:52」这类冒号后带空格、后面粘着时间串的来源工具栏也能识别出 人民日报，避免因发布者为空导致整篇写入失败。

中国人大网只有 http 端口：`https://www.npc.gov.cn` 的 TLS 握手直接失败（`sslv3 alert handshake failure`），只有 `http://` 能取到页面。仓库的种子清单默认只接受 https，因此该场景在 `ScenarioSpec` 上显式打开 `allow_http=True`（`bootstrap.py:_validate_url` 仅对该场景放开 http 方案），其余场景仍严格只接受 https。这类页面的正文用 `<br/>` 而不是 `<p>` 分段，标题带「_中国人大网」后缀，采集器会剥离后缀并按 `<br/>` 回退重建段落。

历史存档规则的回溯窗口需要覆盖 20 年以上（2005 年的通稿到 2026 年已是 21 年前），因此 `collection_rules.history_years` 的上限由 20 年放宽到 30 年（迁移 `0014`），默认值仍是 5 年。

共产党员网的文章页把整站导航、侧栏与「延伸阅读」推荐块都放进正文容器外的同一段提取文本里，直接入库会让每篇通稿多出 4000–5000 字站点装饰，按千字归一的主体提及率会被稀释一半以上。因此对经核验的 12371 种子，采集判定仍使用提取文本（电头、「来源：新华社」与发布时间都在其中），入库正文改用原始 HTML 中 `#font_area` 正文容器的 `<p>` 段落重建，并剥离开头的导航前缀与结尾的「延伸阅读：」/「相关阅读」/「下载说明」推荐块（含全角冒号变体）。

### 只收会议通稿：非通稿过滤与存量清理

会议规则按会议名匹配，同名的侧记、评论、图集与图片说明稿也会命中：2026 年中央经济工作会议一度存了 4 行——通稿（4120 字）、图片说明页（174 字）和两篇「与会同志谈贯彻落实中央经济工作会议精神」侧记。这些页面字数足够绕过长度的门禁，标题又带着会议名，靠关键词拦不住。

判定集中在 `policies/communique.py`，采集与解读共用一份定义：

| 规则 | 作用范围 | 判据 |
| --- | --- | --- |
| 附带报道标记 | 所有会议类别（类别名含「会议」或 code 含 `meeting`） | 标题含 `与会同志`/`侧记`/`述评`/`专访`/`反响`/`热议`/`图集`/`组图`/`图解`/`速览`/`现场丨` |
| 中央经济工作会议附加标记 | `central_economic_work_conference` | 追加 `评论`/`观察`/`综述`/`解读`/`学习贯彻`/`图片`/`视频`；这几个词在别的会议标题里合法（如「研究部署学习宣传贯彻…」），因此只在中央经济工作会议类别生效 |
| 正文长度 | 中央经济工作会议 | 汉字数 < 600（图片说明、短讯） |

采集任务在通过采集判定、写库之前调用该判定：命中则任务项记为 `filtered`、原因码 `NOT_COMMUNIQUE`，原因写进任务日志（例如「该篇是会议报道的附带稿件（标题含「与会同志」），不是会议通稿」）。已核验种子同样受这条门禁约束——种子只保证 URL 与标题可信，不保证它是通稿。解读层对存量行继续用同一份标记兜底，两道门禁不会互相矛盾。

存量清理（幂等，默认只预览）::

    python scripts/purge_non_communique_policies.py                              # 预览
    python scripts/purge_non_communique_policies.py --apply --backup /tmp/purged.json

脚本按同一判定扫全部会议类别（`--category` 可只处理一个类别），打印 `id / 日期 / 标题 / 原因`；`--apply` 时才删除，删除前把目标行正文写成 JSON 备份，`policy_revisions` 与 `meeting_interpretations` 随政策级联删除，`crawl_task_items`、`analysis_task_policies`、`analysis_word_results` 的政策外键置空，任务与分析记录本身保留；指向被删行的合并指针会被解开，避免列表里出现挂空的记录。

### 2008–2012 年政治局会议归档补录

新华网、人民网等官方站点的 2008–2012 年旧页面已下线（旧域名 404、旧路径 403），无法通过实时采集获得。仓库随附 `collectors/resources/politburo_web_archive_2008_2012.json`，保存 43 条从 Internet Archive 新华网原页快照恢复的通稿：会议日期、原标题、发布时间、新华网原始 URL、归档快照 URL 和纯文本正文，逐篇核对标题与正文。归档页只保留日期，`published_at` 的时间部分统一记为 08:00；个别较早稿件的后续分页未被存档，正文为归档页可见部分。导入后在政策库中表现为独立来源「互联网档案馆」，`canonical_url` 指向归档快照，详情页原文入口可打开快照页面。

在 App 运行环境执行（幂等，可重复运行）::

    python scripts/import_archived_politburo.py            # 预览
    python scripts/import_archived_politburo.py --apply    # 写库

归档数据不参与实时采集规则，也不会被采集任务覆盖；新增 2008–2012 条目时按同一 JSON 结构追加并重跑脚本即可。

中央财经委员会种子清单现收录 15 条已核验通稿 URL（2018-04-02 第一次至 2025-07-01 二十届第六次，覆盖新华网 `xinhuanet.com`、`news.cn` 与人民网 `people.com.cn` 域名形态）。其中十九届第七次会议补充收录人民网发布的《习近平：国家中长期经济社会发展战略若干重大问题》，该文末尾标明为 2020-04-10 在中央财经委员会第七次会议上的讲话。未收录的 2 次会议（二十届第三/五次）经多渠道核实暂未发现公开发布通稿，按"无法核实的不入清单"原则跳过，后续如公开发布可由 RSS 发现机制自动补采。

国务院常务会议种子清单现收录 135 条已核验通稿 URL（2021-12-01 至 2026-11-27，覆盖李克强任内最后阶段与李强任内公开发布的通稿）。2025-06-27 的页面发布日期为 2025-07-05，与 URL 日期不一致，按"无法核实的不入清单"原则未收录。该场景的发现入口配置为总理活动页 `https://www.news.cn/politics/leaders/liqiang/hyhd.htm` 与领导人栏目页 `https://www.news.cn/politics/leaders/index.htm`；新华网 RSS 已失效，因此不配置 RSS 入口，避免每次任务都记录必然失败的发现项。

中国证监会党委会会议种子清单现收录 30 条已核验通稿 URL（2017-05-03 至 2026-11-27），包括 2026-11-27 的《中国证监会传达学习贯彻国务院常务会议精神》。证监会官网 URL 形如 `/csrc/c100028/c7673674/content.shtml`，路径不含日期，因此该场景使用独立的 `csrc` 适配器，按页面可见的“日期：YYYY-MM-DD”行解析发布日期、种子标题取自页面 `ArticleTitle`，而不要求 URL 日期。增量发现使用证监会官网搜索页（`guestweb4/s`）的 HTTP 结果页，按“中国证监会党委”“中国证监会传达学习”“证监会党委”等关键词提取链接；规则每日 10:30 调度。

种子清单的离线校验：

```bash
python scripts/validate_seed_manifest.py
# 预期：所有场景的清单均有效时输出
#   seed manifest valid: 0 invalid, 0 duplicate
# 并以状态码 0 退出；任一场景无效则输出对应场景的错误并以状态码 1 退出。
```

### 来源白名单与同一会议去重

采集场景的 `Source.allowed_domains`（首次启动由 `bootstrap.py` 写入）默认接受以下域名集合：

| 域名 | 用途 |
| --- | --- |
| `news.cn`、`xinhuanet.com` | 新华网及子域（中央政治局会议、中央财经委员会会议与国务院常务会议的主源） |
| `cpc.people.com.cn` | 中国共产党新闻网（中央政治局会议 2012-11 以来的存档主源） |
| `people.com.cn` | 人民日报（politics.people.com.cn / finance.people.com.cn 等子域） |
| `cctv.com` | 央视新闻（news.cctv.com / jingji.cctv.com / tv.cctv.com 等子域） |
| `csrc.gov.cn` | 中国证监会官网（`www.csrc.gov.cn` 及其子域） |
| `12371.cn` | 共产党员网（中央经济工作会议 2012–2024 存档、中央委员会公报官方档案） |
| `npc.gov.cn` | 中国人大网（中央经济工作会议 2005–2011 存档，仅 http） |

种子清单 URL 校验（`bootstrap.py:_host_allowed`）对以上基域名做后缀匹配：主机名等于基域名或以 `.基域名` 结尾均接受（覆盖 `www.` / 频道子域），形如 `news.cn.evil.example`、`notpeople.com.cn` 的伪装域名会被拒绝。`m.people.cn`（注意是 `.cn` 而非 `.com.cn`）不在白名单内。

### 同一会议 / 同一文件的合并

`policies` 一行代表一个会议或一份文件，而不是一个网页。运行时按以下顺序判定：

1. 同一来源、同一 `canonical_url`：作为同一篇文章更新，正文变化写入 `PolicyRevision`；
2. 同一来源、同一 `content_hash` 但不同 URL：视为转载，返回 `duplicate`；
3. 同一类别、同一 `occurred_on`（发生日期）且事件签名相同：视为同一会议/文件，保留一份 canonical policy，其余返回 `duplicate` 或升级 canonical。

事件签名（`policies/occurrence.py`）：

- 会议类标题去掉 `新华社消息丨`、`受权发布丨`、`-新华网` 等装饰后，先去掉「人名 + 出席/主持/主持召开/发表重要讲话/听取/部署」这类只表示发稿形态的前缀，再取到第一个 `会议`/`全会` 为止；因此短消息与完整通稿、带副标题与不带副标题、以会议名开头与以领导人开头（`习近平出席中央经济工作会议并发表重要讲话` 与 `中央经济工作会议在北京举行 习近平发表重要讲话`）的同一会议都会匹配；
- 中央文件类标题优先取 `《…》` 中的文件主题，其次去掉发文机关和“印发/发布”等前缀，例如《关于发展新质生产力的意见》的全文与摘要会匹配；
- 其他标题使用规范化后的完整标题精确匹配。

发生日期优先从正文导语中“召开/主持/举行”前的日期解析；没有时使用导语日期电头，最后回退到北京时间发布日。这样即使通稿在会议次日发布，也能按会议实际日期合并。

canonical 选择按“来源优先级 → 正文长度 → 更早发布时间 → 更小 ID”排序。来源优先级（`policies/service.py:_source_priority`）从高到低：

| 来源 | 优先级 |
| --- | --- |
| `news.cn` / `xinhuanet.com` | 3 |
| `people.com.cn` | 2 |
| `cctv.com` | 1 |
| 其他 | 0 |

升级与合并语义：

- 新记录更优时，把 canonical policy 整体升级（`source_id` / `canonical_url` / `title` / `publisher` / `occurred_on` / `published_at` / 正文 / 指纹 / artifact 全部覆盖），旧正文写入 `PolicyRevision`，返回 `outcome="updated"`；
- 新记录不更优时只返回 `outcome="duplicate"`，canonical 不动；
- 历史上已存在的重复行通过 `merged_into_policy_id` 指向 canonical，列表、搜索、时间轴和筛选只读取未合并行；行、原始 URL、任务项和修订仍保留；
- 访问已合并行的详情时自动解析到 canonical。

存量数据可用以下脚本补齐发生时间并合并（默认 dry-run，`--apply` 写库，幂等）：

```bash
python scripts/backfill_policy_occurrence_and_merge.py
python scripts/backfill_policy_occurrence_and_merge.py --apply
```

迁移 `0009` 新增 `occurred_on`、`merged_into_policy_id` 及索引；`published_at` 仍以 `Asia/Shanghai` 对齐日期用于展示和原有发布时间筛选。`ix_policies_category_occurred_on` 服务事件候选查询；原 `ix_policies_category_title_published` 保留兼容。
