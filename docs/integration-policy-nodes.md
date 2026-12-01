# 政策节点（离散标的）数据接口

供外部投资决策支持系统按政策类别订阅政策事件节点。接口只读，返回每个节点的发生时间、政策标题和原文链接，并在响应中声明数据形态。

## 1. 数据形态声明

**政策节点是离散标的，不是按日或按周的连续时间序列。**

- 只有政策事件发生时才会产生一个节点，例如中央全会闭幕并发布公报的当天；
- 两个节点之间没有观测值，不会返回 0、空对象或沿用前值的记录；
- 每个政策类别各自构成一条独立的离散事件序列，类别之间不共享时间轴；
- 同一场会议或同一份文件被多次发稿、转载时，系统按发生时间和事件签名合并为一条，只保留正文最完整的版本；
- 响应中的 `series` 对象用机器可读字段声明这一契约，`statement` 字段给出中文说明。外部系统不得把节点重采样为日频或周频序列，再当作连续指标使用。

适合的用法是事件研究：以 `occurred_on` 为事件日，与行情、持仓或其他时间序列按事件对齐，比较事件前后窗口；或用 `days_since_previous` 判断两次事件的时间间隔。

## 2. 认证

在政策分析系统的「系统管理 → AI 接入」中创建一个凭据，勾选：

- **查看政策**（OAuth scope：`policies:read`）

凭据所属用户必须拥有「政策数据库」页面权限；管理员默认拥有全部权限。

### 获取访问令牌

```bash
curl -sS -u "$CLIENT_ID:$CLIENT_SECRET" \
  -d 'grant_type=client_credentials' \
  -d 'resource=https://policy.yuan-xin.top/mcp/' \
  https://policy.yuan-xin.top/oauth/token
```

响应中的 `access_token` 用于 `Authorization: Bearer`，有效期最长 15 分钟。

### 简化认证（固定 Bearer）

服务端到服务端场景可直接把凭据密钥作为 Bearer；该密钥只读，只能访问凭据创建时勾选的 scope：

```http
GET /api/v1/policies/nodes
Authorization: Bearer <client_secret>
```

密钥放入对方的密钥管理服务，不要写入前端或公开仓库。生产优先使用短期 OAuth 令牌。

## 3. 接口

```http
GET /api/v1/policies/nodes
```

### 查询参数

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `category_code` | string | 全部 | 政策类别代码，如 `central_committee_plenum`；推荐用它订阅一条序列 |
| `category_id` | integer ≥ 1 | 全部 | 政策类别 ID；与 `category_code` 只能提供一个 |
| `occurred_from` | date `YYYY-MM-DD` | 不限 | 发生时间起（含） |
| `occurred_to` | date `YYYY-MM-DD` | 不限 | 发生时间止（含） |
| `updated_since` | ISO 8601 datetime | 不限 | 只返回在该时间之后更新过的节点，用于增量同步 |
| `page` | integer ≥ 1 | 1 | 兼容按页浏览。同步请使用游标 |
| `cursor` | string | 不限 | 使用上一页的 `next_cursor`，其余筛选条件和排序沿用第一页 |
| `page_size` | integer 1–500 | 100 | 每页条数 |
| `order` | `asc` / `desc` | `asc` | 按发生时间排序；同一天按政策 ID 稳定排序 |

发生时间优先取政策的发生日期（北京时间自然日）；缺失时回退为北京时间发布日。

### 响应示例（中央全会）

```bash
curl -sS -H "Authorization: Bearer $ACCESS_TOKEN" \
  'https://policy.yuan-xin.top/api/v1/policies/nodes?category_code=central_committee_plenum&order=asc'
```

```json
{
  "generated_at": "2026-11-30T13:00:00Z",
  "series": {
    "kind": "discrete_event",
    "regular": false,
    "frequency": "irregular",
    "observation_unit": "policy_event",
    "observation_schedule": "event_driven",
    "statement": "政策节点是离散标的：仅在政策事件发生时产生一个观测点，不存在按日或按周的连续观测值。……",
    "category": {
      "id": 3,
      "code": "central_committee_plenum",
      "name": "中国共产党中央委员会公报",
      "node_count": 33
    },
    "node_count": 33,
    "first_occurred_on": "2002-11-15",
    "last_occurred_on": "2026-10-29",
    "gap_days": { "min_days": 10, "max_days": 610, "mean_days": 273.41 }
  },
  "categories": [
    {
      "id": 3,
      "code": "central_committee_plenum",
      "name": "中国共产党中央委员会公报",
      "node_count": 33
    }
  ],
  "total": 33,
  "page": 1,
  "page_size": 100,
  "has_more": false,
  "next_cursor": null,
  "items": [
    {
      "policy_id": 71,
      "occurred_on": "2022-10-23",
      "title": "中国共产党第二十届中央委员会第一次全体会议公报",
      "canonical_url": "https://cpc.people.com.cn/20th/n1/2022/1023/c448334-32549949.html",
      "publisher": "新华社",
      "published_at": "2022-10-22T16:00:00Z",
      "updated_at": "2026-11-30T01:00:00Z",
      "days_since_previous": 11,
      "category": {
        "id": 3,
        "code": "central_committee_plenum",
        "name": "中国共产党中央委员会公报"
      },
      "source": { "id": 2, "code": "people", "name": "人民网" }
    }
  ]
}
```

示例为便于阅读只保留了一个 `categories` 条目和一条 `items`；实际响应会返回当前有节点的全部类别，以及按分页参数裁剪后的节点列表。

### 字段说明

- `series.kind`：固定为 `discrete_event`；`series.regular` 固定为 `false`，`frequency` 固定为 `irregular`；
- `series.category`：本次按类别订阅时返回该类别及筛选后的节点数；不传类别过滤时为 `null`；
- `series.node_count`、`first_occurred_on`、`last_occurred_on`：当前筛选条件下的节点数和首尾发生日；
- `series.gap_days`：相邻节点间隔天数的统计；少于两个节点时三个字段均为 `null`。不传类别过滤时，间隔按类别内部计算，不跨越不同序列；
- `items[].occurred_on`：政策事件发生日期，北京时间自然日，是离散标的的时间索引；
- `items[].days_since_previous`：同一类别内与上一个节点的间隔天数；该类别的首个节点为 `null`；
- `items[].title`：政策标题；
- `items[].canonical_url`：政策原文链接，指向官方发布或官方档案页面；
- `published_at`、`updated_at`：UTC 时间，展示时转换为北京时间（UTC+8）。档案页面的发布时刻可能晚于事件日期，比较事件时间请使用 `occurred_on`。

### 已内置的中央全会序列

系统默认导入中国共产党第十六届中央委员会以来（2002-11-15 起）历次全体会议公报，共 33 个节点，覆盖：

- 十六届一中全会至七中全会；
- 十七届一中全会至七中全会；
- 十八届一中全会至七中全会；
- 十九届一中全会至七中全会；
- 二十届一中全会至五中全会（截至 2026-10-29）。

类别代码为 `central_committee_plenum`。采集规则只消费已核验的种子清单，不按日或按周产生观测；新的全会公报需要维护者更新种子清单后重新采集。

## 4. 外部系统接入建议

1. 用 `category_code` 为每个政策类别建立一条独立的离散序列，不要合并类别后再求平均或求和；
2. 首次全量同步：请求 `page_size=500`，随后将上一页的 `next_cursor` 作为 `cursor`，直到返回 `null`。同一轮的 `generated_at` 固定；
3. 全部页面同步成功后保存本轮 `generated_at`。下一轮用它作为 `updated_since`，并重新从无游标的第一页开始；
4. 用本地 `policy_id` 去重；同一 `policy_id` 的 `updated_at` 变大表示正文或元数据被修正；
5. 用 `occurred_on` 与投资标的时间轴对齐；非事件日期保持缺失，不要补 0 或前值；
6. 用 `days_since_previous` 和 `gap_days` 检查事件密度。中央全会的间隔通常在数月到一年以上，若出现异常间隔应回查原文；
7. 跨度较大的事件研究应区分常规会议时点与临时会议，必要时结合 `title` 与正文判断议题变化。

## 5. 错误

统一错误格式：

```json
{
  "error": {
    "code": "INVALID_CATEGORY_FILTER",
    "message": "category_id 与 category_code 只能提供一个。",
    "request_id": "…",
    "details": {}
  }
}
```

常见状态码：

- `400`：`INVALID_DATE_RANGE`（起止日期倒置）、`INVALID_CATEGORY_FILTER`（同时传两个类别参数）；
- `401`：令牌/凭据无效或过期；
- `403`：缺少 `policies:read` 或用户没有政策数据库页面权限；
- `404`：`POLICY_CATEGORY_NOT_FOUND`（类别不存在或暂无节点）；
- `422`：未知查询参数或参数格式无效；
- `429`：请求频率超限；
- `5xx`：服务端异常，建议指数退避重试。

接口的 OpenAPI 文档可在系统 `/docs` 查看。

## 6. Python 接入示例

```python
import os
import httpx

BASE = "https://policy.yuan-xin.top"
TOKEN = os.environ["POLICY_API_TOKEN"]

with httpx.Client(
    base_url=BASE,
    headers={"Authorization": f"Bearer {TOKEN}"},
    timeout=30,
) as client:
    response = client.get(
        "/api/v1/policies/nodes",
        params={"category_code": "central_committee_plenum", "order": "asc"},
    )
    response.raise_for_status()
    feed = response.json()

assert feed["series"]["kind"] == "discrete_event"
assert feed["series"]["regular"] is False

# 事件日就是离散标的的时间索引；没有节点的日期不应补值。
events = [(item["occurred_on"], item["title"], item["canonical_url"]) for item in feed["items"]]
```
