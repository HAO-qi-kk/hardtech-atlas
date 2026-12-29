# HardTech Atlas 增量更新与自动生长协议（SCHEMA_UPDATE）

本协议用于支持外部情报源（如纯 Python 定时采集脚本）以 **零 LLM 消耗、零改代码** 的方式持续向 HardTech Atlas 投递结构化硬科技情报并自动完成校验、去重、入库与离线打包。

---

## 1. 目录与数据流

```
纯 Python 采集脚本
   │  读取 data/node_keywords.json（关键词 & 公司索引，无需硬编码）
   ▼
投递结构化 JSON 到 inbox/*.json
   ▼
运行 python3 scripts/ingest_update.py [--quiet] [--dry-run]
   ├─ 字段校验 & 敏感词红线拦截
   ├─ 幂等去重（按 sourceUrl 或 title+date 防重）
   ├─ 自动合并写入 data/tracks/*.json、data/updates.json、data/manifest.json
   ├─ 自动调用 scripts/sync_bundle.py 重建 data/bundle.js 与 data/node_keywords.json
   └─ 已处理文件归档至 inbox/processed/
```

---

## 2. `data/node_keywords.json` 索引格式（供纯 Python 匹配器读取）

每次运行 `scripts/sync_bundle.py` 时自动生成，包含全库赛道与节点的扁平索引：

```json
{
  "updatedAt": "2026-12-24",
  "trackCount": 5,
  "nodeCount": 50,
  "tracks": [
    { "trackId": "ai-server-packaging", "code": "T01", "name": "AI 算力服务器与先进封装", "nodeCount": 10 }
  ],
  "nodes": [
    {
      "trackId": "ai-server-packaging",
      "nodeId": "ai-hbm",
      "name": "HBM 高带宽内存",
      "enName": "High Bandwidth Memory (HBM3E / HBM4)",
      "layer": "midstream",
      "domesticStatus": "深度卡脖子",
      "vcOpportunity": "巨头红海",
      "keywords": ["HBM 高带宽内存", "HBM3", "HBM3E", "HBM4", "TSV 硅通孔", "MR-MUF", "混合键合"],
      "companies": ["SK 海力士", "美光", "三星电子", "雅克科技", "华海诚科", "联瑞新材"]
    }
  ]
}
```

---

## 3. `inbox/*.json` 增量更新包协议

每个 JSON 文件可为单个操作对象，或包含 `"operations": [...]` 的批量操作包，支持 4 种操作：

### ① `append_signal`：给已有节点追加最新情报（最常用）
```json
{
  "operations": [
    {
      "op": "append_signal",
      "date": "2026-12-25",
      "trackId": "liquid-cooling-optics",
      "nodeId": "lco-uqd-manifold",
      "type": "量产进展",
      "title": "头部液冷厂商盲插 UQDB 快接头通过新一代机柜认证",
      "summary": "简明扼要陈述公开可核验事实（1–2 句）。",
      "sourceName": "公开媒体或公告来源名",
      "sourceUrl": "https://example.com/news/123",
      "impact": "对产业链上游或早期 VC 投资判断的影响。",
      "contributor": "通事情报源 × 副官核验"
    }
  ]
}
```
- `type` 允许值：`技术突破` | `量产进展` | `国产替代` | `新赛道扩展` | `代表公司动态`
- 新信号还必须带 `signal_type`，取值见第 5 节。不满足四类硬信号准入规则的 `append_signal` 会被跳过，不会写入图谱。

### ② `patch_node`：更新已有节点字段
```json
{
  "op": "patch_node",
  "date": "2026-12-25",
  "trackId": "semi-equipment-parts",
  "nodeId": "semi-rf-power",
  "patch": {
    "domesticStatus": "加速替代中",
    "companies": {
      "domesticPrivate": ["新入局代表公司名"]
    }
  }
}
```
> 注：`companies` 字段采用**增量并集追加**而非覆盖，避免误删原有公司。

### ③ `add_node`：零改代码向已有赛道新增节点
传入 `trackId` 与完整 `node` 对象（必填：`id`, `name`, `layer`, `oneLiner`, `domesticStatus`, `techBarrier`, `vcOpportunity`）。

### ④ `add_track`：零改代码新增整条硬科技赛道
传入完整 `track` 对象（必填：`id`, `name`, `layers`, `nodes`），引擎自动注册至 `data/manifest.json` 并生成 `data/tracks/<id>.json`。

---

## 4. 无人值守 CLI 调用与退出码规范

```bash
# 校验预演（不写盘、不移动文件）
python3 scripts/ingest_update.py --dry-run

# 无人值守静默扫描 inbox/*.json 并自动重建 bundle.js & node_keywords.json
python3 scripts/ingest_update.py --quiet

# 定向入库单个文件
python3 scripts/ingest_update.py /path/to/update_20261225.json --quiet
```

| 退出码 | 含义 |
| --- | --- |
| `0` | 成功（已入库，或 `inbox/` 为空，或全部命中幂等去重跳过） |
| `1` | 字段校验失败或触发敏感词红线（已拦截，未写盘） |
| `2` | 文件不存在、参数错误或子脚本执行异常 |

---

## 5. 四类硬信号准入规则（新信号）

每日流水线仍为 **100% Python 标准库、零 AI/LLM**。分类只靠关键词和公告类型规则，不做模型推断。

新信号必须**同时**满足下面全部条件，否则拒绝入库：

1. **类型唯一**  
   按标题、摘要和公告类型，归入且仅明确归入下面一类：
   - `funding`：融资 / 定增 / 向特定对象发行 / IPO / Series / raises $ / 募集配套资金 等
   - `mass_production_or_design_win`：量产 / 定点 / 中标 / 订单 / 出货 / shipment / design win / mass production 等
   - `tech_breakthrough`：突破 / 首发 / 流片 / 良率 / tape-out / world record 等
   - `policy`：政策 / 工信部 / 发改委 / 国务院 / 通知 / 规划 / 出口管制 / CHIPS Act / export control 等  
   无法归类，或两类得分并列、没有明确胜出者，一律拒绝。  
   促销语境的 `deal`（打折、优惠）拒绝；并购语境的 `deal` / 收购 / 并购不按促销处理，但仍须能归入上述四类之一才会入库。

2. **节点或代表公司可映射**  
   必须能通过 `data/node_keywords.json` 落到具体图谱节点，或命中该索引中的代表公司。没有匹配则拒绝。

3. **出处与日期齐全**  
   必须有原始 `sourceUrl`（`http/https`）以及可解析的发布日期。缺任一则拒绝。

4. **数字只照录、不推算**  
   金额、数量、比例等数字只能从标题或摘要原文复制，禁止换算、补全或估算。

5. **48 小时多源合并**  
   同一事件在 48 小时内被多家独立来源报道时，合并为一条，写入 `sources` 列表和 `source_count`。

入库后的新条目包含：

- `signal_type`：上述四类之一
- `legacy`：`false`
- `sources` / `source_count`：来源列表与数量

历史条目全部保留，不删除。`scripts/backfill_signal_types.py` 会：

- 规则能明确分类的，回填 `signal_type`，并设 `legacy: false`
- 不满足新规则的，标记 `legacy: true`

前端动态流会显示硬信号类型小标签，并可按四类及历史条目筛选。

静态 API 由 `scripts/build_api.py` 生成到 `api/`，MCP 查询服务见 `mcp/README.md`。
