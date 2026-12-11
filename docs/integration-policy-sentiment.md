# 政策用词情绪数据接口

供外部投资决策支持系统拉取政策元数据、发生时间和「安全 ↔ 发展」用词情绪。接口为只读 JSON API，不返回政策全文。

## 1. 认证

在政策分析系统的「系统管理 → AI 接入」中创建一个凭据，勾选：

- **查看分析结果**（OAuth scope：`analysis:read`）

创建后会显示一次 `client_id` 和 `client_secret`，请配置到外部系统。凭据所属用户必须拥有「政策分析」页面权限；管理员默认拥有全部权限。

### 获取访问令牌

```bash
curl -sS -u "$CLIENT_ID:$CLIENT_SECRET" \
  -d 'grant_type=client_credentials' \
  -d 'resource=https://policy.yuan-xin.top/mcp/' \
  https://policy.yuan-xin.top/oauth/token
```

响应示例：

```json
{
  "access_token": "…",
  "token_type": "Bearer",
  "expires_in": 900,
  "scope": "analysis:read"
}
```

注意：

- `resource` 必须使用 `https://policy.yuan-xin.top/mcp/`；即使调用的是 `/api/...` 接口，该资源标识仍用于本系统的 OAuth 校验。
- 访问令牌最长有效期 15 分钟；外部系统应缓存令牌并在过期后重新获取。
- 不要在浏览器前端或日志中暴露 `client_secret`。

## 2. 接口

### 简化认证（固定 Bearer，适合服务端到服务端）

如果对方系统不方便实现 OAuth 刷新，可以直接把凭据密钥作为 Bearer 调用；该密钥只读、只能访问 `analysis:read` 范围：

```http
GET /api/v1/analysis/policy-sentiment
Authorization: Bearer <client_secret>
```

这种方式不会自动过期，凭据有效期见创建时设置；请把密钥放入对方的密钥管理服务，不要写入前端或公开仓库。生产优先使用下面的短期 OAuth 令牌。


```http
GET /api/v1/analysis/policy-sentiment
Authorization: Bearer <access_token>
```

完整示例：

```bash
curl -sS \
  -H "Authorization: Bearer $ACCESS_TOKEN" \
  'https://policy.yuan-xin.top/api/v1/analysis/policy-sentiment?page=1&page_size=100&order=desc'
```

### 查询参数

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `category_id` | integer ≥ 1 | 全部 | 政策类别 ID；从响应 `categories` 获取 |
| `occurred_from` | date `YYYY-MM-DD` | 不限 | 发生时间起（含） |
| `occurred_to` | date `YYYY-MM-DD` | 不限 | 发生时间止（含） |
| `updated_since` | ISO 8601 datetime | 不限 | 只返回在该时间之后更新过的政策，用于增量同步 |
| `page` | integer ≥ 1 | 1 | 页码 |
| `page_size` | integer 1–500 | 100 | 每页条数 |
| `order` | `asc` / `desc` | `desc` | 按发生时间排序；同一天按政策 ID 稳定排序 |

发生时间优先取政策的发生日期；缺失时回退为北京时间发布日。

### 响应

```json
{
  "generated_at": "2026-11-28T15:00:00Z",
  "keyword_config_version": "a1b2c3d4e5f60789",
  "model": {
    "name": "development-security-word",
    "version": 3,
    "score_min": -100,
    "score_max": 100,
    "threshold": 15.0,
    "description": "按政策标题与正文统计发展类和安全类词频……"
  },
  "categories": [
    {
      "id": 1,
      "code": "politburo_meeting",
      "name": "中央政治局会议",
      "policy_count": 54,
      "keyword_config_version": 3
    }
  ],
  "total": 54,
  "page": 1,
  "page_size": 100,
  "has_more": false,
  "items": [
    {
      "policy_id": 26,
      "title": "中共中央政治局召开会议 研究部署防汛抗旱工作 中共中央总书记习近平主持会议",
      "publisher": "新华社",
      "canonical_url": "https://www.news.cn/…",
      "occurred_on": "2026-06-30",
      "published_at": "2026-06-30T06:00:00Z",
      "updated_at": "2026-07-01T01:00:00Z",
      "source": {
        "id": 1,
        "code": "xinhua",
        "name": "新华网"
      },
      "category": {
        "id": 1,
        "code": "politburo_meeting",
        "name": "中央政治局会议"
      },
      "keyword_config_version": 3,
      "sentiment": {
        "score": 0.0,
        "label": "非经济",
        "development_count": 0,
        "security_count": 0,
        "development_terms": [],
        "security_terms": [],
        "keyword_source": "default",
        "agenda_kind": "non_economic",
        "agenda_label": "非经济议程",
        "agenda_note": "未识别到经济议程（非经济会议，不计入发展↔安全轴）",
        "scored": false
      }
    }
  ]
}
```

### 情绪字段

- `score`：`-100` 至 `100`；
- `label`：`发展`（≥ 15）、`安全`（≤ -15）、`均衡`；新增 `非经济`，仅在 `scored=false` 时出现；
- `development_count` / `security_count`：发展词、安全词总出现次数；
- `development_terms` / `security_terms`：贡献最大的词及次数（最多 5 个）。
- `keyword_source`：`default` 表示使用系统默认词表，`category` 表示使用该政策类别的自定义词表。

### 议程口径（新增，会影响已有数据）

中央政治局会议的通稿可能同时包含经济、纪检、法治、防汛等多个议程。对整篇计分会让「多带一个纪检议程」显得像「政策转向安全」——实测中这类偏差可以到 15 分。

- `agenda_kind`：`economic` / `non_economic` / `unspecified`（非政治局类别不区分议程，恒为 `unspecified`）；
- `scored`：**是否进入「安全 ↔ 发展」轴**。`false` 时 `score` 恒为 `0`、`label` 为 `非经济`、词频计数全部为 0，不得当作「均衡」使用；
- `agenda_note`：判定说明，便于排查；
- 经济议程会议只统计经济段落，纪检/法治/应急等段落排除在外。

**下游系统请以 `scored` 为准过滤**：不要把 `scored=false` 的 `0` 分当作中性信号，也不要把它算进均值或趋势线。

计分公式：

```text
(发展词次数 - 安全词次数) / (发展词次数 + 安全词次数) × 100
```

模型 v3 在 v2 长词优先口径上补充「挑大梁」等发展表述，同一处正文只计一个默认词。类别自定义词表沿用逐词计数。得分用于观察政策文本的用词侧重。

### 关键词配置版本

响应包含两级版本：

- 顶层 `keyword_config_version`：所有类别版本 + 系统默认词表 + 情绪模型版本的 SHA-256 短指纹。任意类别词表或默认词表变化时都会变化，适合作为“是否需要重新同步”的总体判断。
- `categories[].keyword_config_version` 和每个 `items[].keyword_config_version`：该政策类别的单调递增版本，保存或恢复默认词表时递增，便于只重拉发生变化的类别。

外部系统应保存 `model.version`、顶层指纹和各类别版本。模型版本变化时全量重拉。模型版本相同且顶层指纹变化时，按类别版本重拉变化的类别。如果所有类别版本相同而顶层指纹仍有变化，执行全量重拉。

## 3. 外部系统接入建议

1. 启动时用 `client_credentials` 获取令牌，缓存到过期前；
2. 首次全量同步：`page=1&page_size=500`，按 `has_more` 翻页，直到 `has_more=false`；
3. 后续增量同步：记录上次同步成功的 `generated_at`，下次使用 `updated_since=<上次时间>`；
4. 使用 `category_id` 可按类别订阅；`categories` 提供类别 ID、数量与类别版本；
5. 按模型版本、顶层指纹及类别版本判断全量重拉或定向重拉；
6. `occurred_on` 是业务发生日期；`published_at`、`updated_at` 是 UTC 时间，展示时转换为北京时间（UTC+8）。

## 4. 错误

统一错误格式：

```json
{
  "error": {
    "code": "INSUFFICIENT_SCOPE",
    "message": "凭据无效、已过期或权限不足。",
    "request_id": "…",
    "details": {}
  }
}
```

常见状态码：

- `401`：令牌/凭据无效或过期；
- `403`：缺少 `analysis:read` scope 或用户没有政策分析页面权限；
- `400`：日期区间无效（`INVALID_DATE_RANGE`）；
- `429`：请求频率超限；
- `5xx`：服务端异常，建议指数退避重试。

接口的 OpenAPI 文档可在系统 `/docs` 查看。

需要按政策类别获取事件发生时间、标题和原文链接的离散序列时，见 [政策节点（离散标的）数据接口](integration-policy-nodes.md)。

需要多刻度与主体提及数据时，调用 `GET /api/v1/analysis/sentiment-axes?category_id=<id>&comparison=year_over_year|previous`。

- `axes` 为刻度定义，每条刻度有 `left_label` / `right_label` 两极，得分 `(左极 - 右极) / (左极 + 右极) × 100`，与篇幅无关；
- 只有两条刻度：`development_security`（发展 ↔ 安全，与情绪分同源）与 `demand_supply`（需求 ↔ 供给）。候选的「防御 ↔ 博弈」「公平 ↔ 效率」「逆周期 ↔ 跨周期」因两极命中太少被否决，原因写在 `rejected_axes` 里；
- `items[].axes[].score` 可能为 `null`：命中词不足 3 次时表示「证据不足」，不要当作 0；
- `items[].subjects[]` 为主体提及，`count` 是次数、`per_thousand` 是每千字次数；`count=0` 表示这场会议没提到该主体，这本身就是信息；
- `excluded` 表示因不含经济议程而未参与计算的会议数。

需要「同比 / 较上次」的情绪分变化与消失词时，调用 `GET /api/v1/analysis/sentiment-deltas?category_id=<id>&comparison=year_over_year|previous`。返回每个计分会议的当期得分、基准会议得分、差值、发展词/安全词增减，以及 `disappeared`（此前用过、本次消失的词表词汇，含连续出现场次）与 `first_use`。顶层 `excluded` 表示该类因无经济议程而未进入差分的会议数。

需要经济会议原句和词频差值时，可独立调用 `GET /api/v1/analysis/meeting-wording`。该接口沿用 `analysis:read`，可传 `policy_id` 和 `comparison=year_over_year|previous`，词频按两期经济议程正文使用同一主题词表计算。

## 5. Python 接入示例

以下示例使用 `httpx`，自动获取令牌、分页拉取全部政策，并按上一轮 `generated_at` 做增量同步。实际接入时把凭据放进环境变量或密钥管理服务，不要写入代码仓库。

```python
import os
from datetime import datetime, timezone

import httpx

BASE = "https://policy.yuan-xin.top"
TOKEN_URL = BASE + "/oauth/token"
RESOURCE = BASE + "/mcp/"
CLIENT_ID = os.environ["POLICY_SENTIMENT_CLIENT_ID"]
CLIENT_SECRET = os.environ["POLICY_SENTIMENT_CLIENT_SECRET"]


def fetch_token() -> str:
    response = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "client_credentials",
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "resource": RESOURCE,
            "scope": "analysis:read",
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def fetch_all(updated_since: str | None = None) -> list[dict]:
    token = fetch_token()
    items: list[dict] = []
    page = 1
    while True:
        params = {"page": page, "page_size": 500, "order": "asc"}
        if updated_since:
            params["updated_since"] = updated_since
        response = httpx.get(
            BASE + "/api/v1/analysis/policy-sentiment",
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            timeout=60,
        )
        response.raise_for_status()
        body = response.json()
        items.extend(body["items"])
        if not body["has_more"]:
            return items
        page += 1


if __name__ == "__main__":
    # 首次全量；后续把这里替换为上一次成功响应的 generated_at。
    rows = fetch_all()
    print(f"pulled {len(rows)} policies")
    print(rows[0] if rows else "no policies")
```
