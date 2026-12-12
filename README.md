# PolicyAnalysisSystem

使用 FastAPI、Vue 3 和 SQLite 的政策采集与文本分析工具。适合集中整理公开政策正文、按标题与全文检索、按发布时间查看政策图谱、观察词频及比较不同文本的关键词特征。支持登录、页面权限、系统配置、任务日志，以及可选的 WebFetch 采集和 AI API / MCP 接入。

## 页面与用途

| 页面 | 输入与输出 |
| --- | --- |
| 政策图谱 | 「政策图谱」按具体发布时间把政策展示在分类别轨道上，不同类别使用不同颜色和图标，可复选类别；时间范围卡片支持近1月/近3月/近1年/近3年快捷筛选、可拖动范围和区间统计；「政策时间轴」按发生时间把多个类别的政策节点叠加到同一坐标轴，支持类别复选、缩放和点击查看详情 |
| 政策数据库 | 按标题、全文、部门、类别、来源和时间筛选；类别列可点击快速筛选同类政策；展示发生时间与发布时间，查看纯文本正文及原文链接；同一类别下的同一会议/文件自动合并为一条 |
| 政策分析 | 生成词频、TF-IDF、词云、关键词关系图及文本特征比较；查看「安全 ←→ 发展」趋势及按类别配置的词表，政治局会议只按经济议程计分，另给出同比/较上次的情绪差分、消失词，以及「发展↔安全」「需求↔供给」两条刻度与主体提及矩阵；对照政治局经济会议的同比和较上次词频、原句和通稿 |
| 会议解读 | 对已采集的政治局会议与中央经济工作会议通稿做逐字差分：脚本先产出加减改调序、首次/消失词、词频矩阵与干扰因素，再由大模型在受约束条件下解读；每条判断进入不可修改的台账，到期回看 |
| 任务中心 | 创建或查看采集任务、运行状态、逐篇处理结果和日志；页面底部合并展示推送管理规划 |
| 系统管理 | 二级菜单统一放置权限管理、系统配置和 AI 接入：管理用户与页面权限、查看生效配置与 WebFetch 状态、管理个人 API / MCP 凭据；见 [接入说明](docs/ai-integration.md) |

对外提供只读数据接口：[政策用词情绪数据接口](docs/integration-policy-sentiment.md) 返回政策元数据、发生时间与用词得分；[政策节点（离散标的）数据接口](docs/integration-policy-nodes.md) 按政策类别返回事件发生时间、政策标题和原文链接，并声明其事件驱动、非每日/每周连续观测的离散形态，供投资决策支持系统订阅。


同一类别下，同一场会议或同一份中央文件被多次发稿、转载或以不同标题发布时，系统按发生日期和事件签名合并为一条政策，保留正文最完整的版本；原始行和正文修订仍保留用于审计。事件签名会先剥掉「习近平出席」「习近平主持」这类只表示发稿形态的人名前缀，因此以会议名开头和以领导人开头的同一篇通稿会落到同一行。

会议类别只入库通稿：侧记（「与会同志谈…」）、评论、综述、图集、图解与图片说明稿在写库前就被拒绝，任务项记为 `filtered`、原因码 `NOT_COMMUNIQUE`，原因写进任务日志；中央经济工作会议另有 600 汉字的正文门槛。存量库里遗留的非通稿条目可用 [清理脚本](scripts/purge_non_communique_policies.py) 按同一判定删除（默认只预览，`--apply` 才写库）。

![离线样本检索页面](docs/images/policy-demo.png)

![文本特征比较报告](docs/images/comparison-demo.png)

![会议措辞对照](docs/images/meeting-wording.png)

![政策时间轴](docs/images/policy-node-timeline.png)

## 最短本地体验（离线样本）

需要 Python 3.12、Node.js `^20.19.0 || >=22.12.0` 和 npm。在仓库根目录执行；不需要 WebFetch 或大模型密钥。三份演示正文为原创 MIT 授权的虚构文本，不是真实政策。

Linux / macOS：

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
npm --prefix src/app/frontend ci
npm --prefix src/app/frontend run build
python -m policy_analysis.demo --data-dir ./demo-data
export POLICY_ANALYSIS_DATABASE__PATH="$PWD/demo-data/app.sqlite3"
export POLICY_ANALYSIS_AUTH__PASSWORD_FILE="$PWD/demo-data/password.txt"
uvicorn policy_analysis.main:app --host 127.0.0.1 --port 30080
```

Windows PowerShell：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
npm --prefix src/app/frontend ci
npm --prefix src/app/frontend run build
.\.venv\Scripts\python.exe -m policy_analysis.demo --data-dir .\demo-data
$env:POLICY_ANALYSIS_DATABASE__PATH = Join-Path $PWD 'demo-data/app.sqlite3'
$env:POLICY_ANALYSIS_AUTH__PASSWORD_FILE = Join-Path $PWD 'demo-data/password.txt'
.\.venv\Scripts\python.exe -m uvicorn policy_analysis.main:app --host 127.0.0.1 --port 30080
```

打开 [本地页面](http://127.0.0.1:30080/)，用 `admin` 及 `demo-data/password.txt` 中本地生成的口令登录。请在本地编辑器中查看该文件并妥善保管，不要提交或分享。演示初始化只操作指定目录，重复运行不会重复导入样本，也不会重置已有账号。选择样本后点击「分词分析」或选择至少两篇后点击「文本特征比较」，从任务完成后的报告进入正文与原文入口。

## 文本特征比较的边界

输入是所选政策的已入库正文；输出包括分词词频、关键词集合、共同与各自独有关键词，以及两两余弦相似度。相同且含有效词的正文相似度为 1；空正文没有有效词，余弦相似度为 0。默认保留至少两个字符的词。

这些结果辅助定位阅读重点，不判断法律效力、条款冲突或版本替代关系。关键词未出现不代表相关条款不存在。请从报告中的政策详情查看正文、来源和原文链接，核实上下文；虚构样本的链接仅用于演示。文号、效力状态和版本对齐属于后续研究需求，未知字段不得推断。

## 政策分析：刻度与主体

单条「安全 ←→ 发展」轴把复杂通稿压成一个数，容易把「扩大内需」这类需求侧措辞读成中性。政策分析页在情绪图之后给出「会议刻度与主体」：

- **两条刻度**：「发展 ↔ 安全」（沿用情绪模型词表）与「需求 ↔ 供给」。得分是 `(左极 − 右极) / (左极 + 右极) × 100`，只看用词倾向，与篇幅无关；某一极命中合计不足 3 次时显示「证据不足」而不给 0 分——一两个词算出来的刻度不值得看。
- **十类主体**：民营经济、外资外贸、中小微企业、平台经济、科技创新、房地产、资本市场、地方财政、中央财政、居民收支。按每千汉字归一（避免长篇通稿天然提及更多），给出同比（或较上一场）的变化；`0` 次照实显示，「这次没提」本身就是信号。
- **被否决的刻度仍然可见**：「防御 ↔ 博弈」「公平 ↔ 效率」「逆周期 ↔ 跨周期」在真实通稿里两极各只有 0–3 次命中，做不成刻度，接口把候选和否决原因一起返回，避免看起来像漏做。
- 刻度只统计有经济议程的会议，无经济议程的会议计入 `excluded`；词表固定随版本发布（不使用类别自定义词表），保证不同类别之间的刻度可比。

接口见 [情绪与主体接口](docs/integration-policy-sentiment.md)，页面说明见 [运维文档](docs/operations.md)。

## 会议解读：脚本与大模型怎么分工

「会议解读」把一份通稿拆成两层，先算后读，两层都可以单独核对。目前覆盖两个会议系列：**中共中央政治局会议**（4/7/12 月常规会议与临时会议）和**中央经济工作会议**（每年 12 月，定调次年经济工作）。页面上按系列筛选，筛选由后端执行（`GET /api/v1/analysis/politburo/meetings?series=cewc|politburo`），切换系列只取该系列的会议；两个系列各自只在同系列内选基线——12 月政治局会议和中央经济工作会议都在 12 月，混用会把议程差异读成政策转向。

**脚本层（不依赖大模型）** 负责所有可机械验证的部分：

- 会议定位：政治局会议按通稿日期判断是 4 月、7 月、12 月还是临时会议，中央经济工作会议单独标为「年度会议」；从标题与正文识别经济、纪检、全会、审议文件等议程；
- 四类基线：去年同期、同类型上次、上一场、以及全部历史通稿（用于历史坐标）。历史只取同系列：中央经济工作会议的基线是去年的中央经济工作会议，不会落到 12 月政治局会议上；
- 六类差异：加、删、改、调序、词频、虚词与标点，粒度到「条款」和「字符片段」，例如把「更加」被删单独列一条；
- 首次与消失：本次出现、历史通稿从未出现的词；上次有、本次没有的词；
- 干扰因素：由数据算出而非模型猜测——议程是否变了、段落类型是否增减、篇幅是否压缩。这些是「删词不等于政策转向」的依据。

**模型层** 只读这份差分，输出严格 JSON：分节解读、差异解读、制度翻译、可证伪判断。它拿不到原始通稿以外的信息，也不能自由发挥引文。

**三道护栏** 用来对付这类解读最常见的三种毛病，都是机械校验而不是提示词里的一句劝告：

| 毛病 | 表现 | 系统怎么拦 |
| --- | --- | --- |
| 过度解读 | 把每处措辞变化都当成政策转向 | 每条差异必须给出两条以上竞争解释，其中至少一条是非政策性解释（行文、议程、惯例）；只给一种解释的条目会被标成「过度解读风险」。引文必须逐字命中原文，对不上的直接退回并把「事实」降级为「推断」 |
| 事后归因 | 事后只记得判断对的 | 判断写入台账时锁定判断、指标、期限与证伪条件；回看只能记录命中/未中/待定，不能改判。逾期未回看的单独计数，按置信度统计命中率 |
| 确定性放大 | 「史无前例」「必将」式表达 | 绝对化用语会被扫描、替换为中性表述，并记录在哪一段被改过；若一半以上的条目都标「高置信度」，系统会强制下调 |

模型漏写判断时（年度会议、差分较薄的年份常见），系统会用同一份差分再要一次判断，去重后补进台账，最多 5 条；补充这一次失败只记日志，不影响已经生成的解读。

同时，未通过校验的引文、被降级的用语、被剔除的判断，都会显示在页面的「质量护栏」里——读出问题时，能看见是哪儿被拦下来的。

配置在 `app.json` 的 `llm` 段（或用环境变量 `POLICY_ANALYSIS_LLM__BASE_URL` 等覆盖），兼容 OpenAI 风格的 `/chat/completions` 接口：

```json
{ "llm": { "base_url": "https://api.example.com/v1", "api_key": "", "model": "", "timeout_seconds": 180 } }
```

`base_url` 或 `model` 为空时，解读任务照常运行，只产出脚本层的差分与首次/消失清单，页面会标注「未配置大模型」。推理型模型会把思考 token 算进 `max_tokens`，预算偏小时正文为空、`finish_reason=length`，这时把 `llm.max_output_tokens` 调到 8000 左右；模型服务报错时任务日志会带上游返回的原因（密钥自动替换成 `***`），便于区分「没配好」与「厂商额度/超时」。若模型服务在内网、而运行环境又设置了全局代理，把 `llm.trust_env` 设为 `false`（或环境变量 `POLICY_ANALYSIS_LLM__TRUST_ENV=false`），否则请求会被代理接走。

**自动触发**：采集任务成功结束时，系统会找出这次任务真正写入（`stored`/`updated`）的政治局会议或中央经济工作会议，逐篇排队解读；另有一个每日兜底扫描，把仍未被解读的会议补上。只认「这次任务写进去的」，是为了让每日重抓到的重复条目不再重复解读。两者都在 `interpretation` 段可关：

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

`max_per_run` 是单次触发的上限，避免首次补录 150 场历史会议时一次性把整批排队（每篇都是一次模型调用）。也可以手动调用 `POST /api/v1/analysis/politburo/scan` 立即扫一遍。

**没有大模型时也会跑。** 这时产出的是脚本层结果（差分、首次/消失、词频矩阵），会议被标记为「仅脚本差分」而不是「已解读」；页面顶部会显示还有多少场处于这个状态。等 `llm.base_url` 和 `llm.model` 配好并重启服务后，这些记录会变成可升级状态，每日扫描按 `daily_scan_limit` 逐批自动补做大模型解读，不需要逐篇点。模型调用失败（`failed`）的记录不会被自动重试，避免坏 key 每天重试一遍——这类记录在页面上会标注「不会自动重试」，需要手动点「重新解读这篇」。

**边界**：这里的输出是对公开通稿的文本分析。它不推断人事安排，不做投资建议，也不把「某个词没写」直接等同于政策转向——页面上的「干扰因素」和「质量护栏」就是用来提醒这一点的。

## 配置与真实采集

[`src/config/app.json`](src/config/app.json) 保存无密钥配置；优先级为 `POLICY_ANALYSIS_` 环境变量 > JSON > 代码默认值。嵌套字段以 `__` 分隔。数据库和密码文件默认为 `src/data/app.sqlite3`、`src/data/password.txt`；JSON 中的服务端口为 `30080`，直接运行 uvicorn 时以命令行端口为准。真实使用可先取消演示路径环境变量，再执行 `python scripts/initialize_admin.py`，按当前配置生成私有管理员密码文件；已有文件会保留。请在本地读取随机口令，不要复用公开口令。

初始化脚本会读取 `service.env`，同名进程环境变量优先。可通过 `POLICY_ANALYSIS_INITIAL_ADMIN_PASSWORD` 显式设置初始口令；不设置时随机生成。该变量只供初始化使用，不出现在系统配置展示中。既有账号不会被重置。

采集才需要独立部署的 WebFetch v1 服务。Linux 示例（仅占位符）：

```bash
export POLICY_ANALYSIS_WEBFETCH__BASE_URL='http://127.0.0.1:33333'
export POLICY_ANALYSIS_WEBFETCH__API_KEY='replace-with-your-service-key'
```

PowerShell 使用 `$env:POLICY_ANALYSIS_WEBFETCH__BASE_URL = 'http://127.0.0.1:33333'` 和 `$env:POLICY_ANALYSIS_WEBFETCH__API_KEY = 'replace-with-your-service-key'`。密钥从环境注入，不写入版本库。配置后重启应用，再到系统配置查看连接状态；健康探测访问 WebFetch 的 `health/ready`，业务请求使用 Bearer 认证。

系统默认初始化中央政治局会议、中央财经委员会会议、中央经济工作会议、国务院常务会议、中国证监会党委会会议、中央委员会公报等采集场景；其中中央政治局会议由新华网近五年 52 条与人民网存档 98 条两条规则共同采集，覆盖十八届（2012-11）以来通稿，采集窗口为 20 年（规则上限 30 年）；中央经济工作会议分三条规则：新华网规则按 12 月调度采集当年通稿，共产党员网（12371.cn）存档规则导入 2012–2024 年共 13 篇历年通稿，中国人大网（npc.gov.cn）存档规则导入 2005–2008、2010–2011 年共 6 篇更早的通稿，作为「去年同期」基线的来源（覆盖 2005–2026 年，仅 2009 年缺失）；三条规则都排除同题的非通稿稿件（`与会同志`、`侧记`、`评论`、`观察`、`综述`、`解读`、`学习贯彻`、`图集`、`组图`、`图解`、`速览`、`现场丨`、`图片`、`视频`），启动时自动补进已有规则；中央委员会公报导入十六大以来 33 次全会公报的已核验种子清单；证监会场景通过官网搜索页发现增量文章，使用 30 条近十年已核验种子的专用适配器，规则每日 10:30 调度。2008–2012 年通稿已通过 Internet Archive 保存的新华网原页快照补录 43 条，使用独立的「互联网档案馆」来源，详见运维文档。

可复制的只读健康检查（不发送密钥）：

```bash
curl --fail http://127.0.0.1:30080/health/ready
curl --fail http://127.0.0.1:33333/health/ready
```

如果采集失败，先检查 base URL、网络连通和服务就绪；健康成功仍可能因 API Key 无效导致业务认证失败。再查任务日志中的稳定原因码，区分认证、超时、限流、网页正文不足和服务返回格式不兼容。应用自身的 [存活检查](http://127.0.0.1:30080/health/live) 和 [就绪检查](http://127.0.0.1:30080/health/ready) 不等同于上游业务抓取成功。本文说明来自代码核对，未探测任何私人服务。

## 升级、部署与运维

1. 停止当前服务，备份实际数据库、密码文件、`src/config/app.json` 和部署环境文件；数据库应在停服后复制以保持一致。
2. 更新源码并重新安装 Python 依赖，执行 `npm --prefix src/app/frontend ci` 和 `npm --prefix src/app/frontend run build`。
3. 保留原配置与数据路径，启动应用；启动过程运行数据库迁移。查看日志并检查就绪接口、登录、查询和任务状态。
4. 回滚时停止服务，恢复与旧代码匹配的数据库备份和环境配置，再启动旧版本；不要只降级代码而保留已迁移的数据库。

当前仓库不提供 Docker Compose 启动承诺。Linux systemd、Jenkins 配置及详细采集/API 操作参见 [开发与运维参考](docs/operations.md)；接入前替换为自己的部署环境。部署更新应保留现有配置与数据。

## 验证与文档

```bash
python -m pytest src/tests/backend src/tests/smoke -q
npm --prefix src/app/frontend run type-check
npm --prefix src/app/frontend run lint
npm --prefix src/app/frontend run test -- --run
npm --prefix src/app/frontend run build
npm --prefix src/app/frontend run test:e2e
```

浏览器测试通过网络模拟验证主要页面，不证明外部采集服务可用。详细需求见 [分析规格](openspec/specs/policy-analysis/spec.md)，技术设计见 [系统设计](docs/superpowers/specs/2026-07-31-policy-analysis-system-mvp-design.md)，近期功能见 [CHANGELOG](CHANGELOG.md)。

发布前请阅读 [人工安全操作](docs/open-source-security.md) 与 [本轮验证记录](docs/open-source-validation.md)。

## 许可证与第三方内容

项目代码及原创演示样本采用 [MIT License](LICENSE)。第三方依赖继续遵循各自许可证；抓取的真实政策、网页和图片不会因本项目许可证而自动获得 MIT 授权，使用与再分发时请核实来源及相关权利。
