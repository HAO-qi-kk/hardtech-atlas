# HardTech Atlas · 硬科技产业链交互图谱

> 面向早期硬科技研究与一级市场投资实战的**纯静态、数据驱动、可自动生长**产业链交互图谱。  
> **Author**: Astor | **Architecture**: Zero-Build Vanilla HTML/CSS/JS + JSON + Zero-LLM Python Ingestion

---

## 核心特性

1. **8 大硬科技核心赛道 × 81 个细分节点**
   - **T01 AI 算力服务器与先进封装（10 节点）**：GPU/AI ASIC、HBM、先进封装、ABF 载板、高频高速 PCB/CCL、服务器电源、高速互联等。
   - **T02 数据中心液冷与高速光互联（10 节点）**：冷板/浸没式液冷、CDU、UQD 快接头、光芯片、800G/1.6T 光模块、硅光与 CPO 等。
   - **T03 具身智能 / 人形机器人（10 节点）**：减速器、行星滚柱丝杠、电机、灵巧手、力/触觉传感、VLA 模型与整机本体等。
   - **T04 固态电池与关键新材料（10 节点）**：电解质、正负极、隔膜与集流体、SiC/GaN、干法电极装备、电芯等。
   - **T05 半导体关键设备与核心零部件（10 节点）**：光刻、刻蚀、薄膜沉积、量检测、CMP/清洗，以及真空泵、射频电源、ESC/MFC 等。
   - **T06 商业航天与航空装备（11 节点）**：高温合金、复材、航电、发动机、火箭、卫星、无人机、机体、星载通信导航、遥感与低空运营。
   - **T07 高端医疗器械与生物制造（11 节点）**：生物材料、试剂、CXO、AI 制药、影像、手术机器人、IVD、植入器械、创新药、测序与医院临床系统。
   - **T08 工业软件与 EDA / 基础软件（9 节点）**：EDA/IP、操作系统、数据库、CAD/CAE、工控、智能工厂、AI 基础模型、网络安全与企业应用。

   当前公开数据规模（按仓库 `data/` 文件统计）：
   - 赛道 **8**，节点 **81**
   - 节点内精选代表公司 **929** 家（含海外、国内上市、国内一级市场条目）
   - 生态扩展上市标的 **516** 家
   - 公开信号 **379** 条，其中融资 17、量产/定点 6、技术突破 2、政策 3，历史条目 351

2. **机构级交互与深度剖析抽屉**
   - **三层拓扑 + SVG 依赖连线**：按「上游 → 中游 → 下游」分列，悬停任意节点自动高亮完整上下游传递链路。
   - **多维筛选与热区高亮**：支持按「国产替代进度 × 技术壁垒 × 早期 VC 机会」组合筛选。
   - **全局实时搜索**：跨 8 大赛道检索节点名、细分工艺、代表公司与卡脖子痛点（支持 `/` 快捷键）。
   - **全库矩阵对比表**：支持当前赛道或全库 81 节点横向排序对比，支持导出 `.md` 或 `.json`。
   - **双模式零报错运行**：GitHub Pages / 本地 HTTP 读取 JSON；直接打开 `index.html`（`file://`）时回退 `data/bundle.js`。

3. **自生长与主动更新底座（零 LLM 依赖）**
   - `data/updates.json` 保存公开情报动态流。新信号必须通过四类硬信号规则才会入库。
   - 纯 Python 标准库脚本完成采集、校验、去重、入库与静态 API 生成。详见 [SCHEMA_UPDATE.md](./SCHEMA_UPDATE.md)。

---

## 四类硬信号规则

新信号必须同时满足：

1. 关键词或公告类型规则将其归入恰好一类：`funding`（融资）、`mass_production_or_design_win`（量产/定点）、`tech_breakthrough`（技术突破）、`policy`（政策）。无法归类或多类并列则拒绝。
2. 能通过 `data/node_keywords.json` 映射到具体节点或代表公司。
3. 具备原始出处链接和可解析发布日期。
4. 金额、数量等数字只从标题或摘要原文照录，不推算。
5. 48 小时内多家独立来源报道同一事件时，合并为一条，并记录 `sources` 与 `source_count`。

历史条目全部保留。能明确分类的回填 `signal_type`；其余标记 `legacy: true`。页面「生长动态」可按四类硬信号和历史条目筛选。

---

## 静态 JSON API

每次数据更新后由 `python3 scripts/build_api.py` 生成到 `api/`，GitHub Pages 可直接访问：

- `api/index.json`：schema 版本、生成时间、计数、接口列表
- `api/tracks.json`：赛道索引
- `api/tracks/<track_id>.json`：赛道及节点
- `api/nodes/<node_id>.json`：节点详情及其信号
- `api/companies.json`：公司扁平索引（名称、代码/ticker、板块、节点）
- `api/signals/latest.json`：最近 50 条信号
- `api/signals/by-month/<YYYY-MM>.json`：按月信号
- `api/signals/by-type/<signal_type>.json`：按硬信号类型（含 `legacy`）

线上根路径：`https://hao-qi-kk.github.io/hardtech-atlas/api/`

---

## MCP 服务

只读查询服务在 `mcp/`，使用官方 MCP Python SDK（FastMCP）和 stdio。每日自动更新流水线不安装这些依赖，也不调用大模型。

macOS / Linux 一条命令：

```bash
python3 -m pip install -r mcp/requirements.txt
python3 mcp/server.py
```

不克隆仓库、改读线上 API：

```bash
python3 mcp/server.py --remote
```

工具：`list_tracks`、`get_track`、`get_node`、`search_companies`、`get_signals`、`search`。  
Claude Desktop / Cursor 配置见 [mcp/README.md](./mcp/README.md)。

---

## 目录结构

```text
hardtech-atlas/
├── index.html
├── css/style.css
├── js/app.js
├── data/                       # 赛道、信号、关键词、生态标的、离线包
├── api/                        # 静态 JSON API（Pages 可直接访问）
├── inbox/                      # 增量投递目录
├── scripts/
│   ├── sync_bundle.py
│   ├── ingest_update.py
│   ├── sync_from_tongshi.py
│   ├── growth_engine.py
│   ├── signal_rules.py         # 四类硬信号规则
│   ├── backfill_signal_types.py
│   ├── build_api.py
│   └── e2e_verify.mjs
├── mcp/                        # MCP 查询服务
├── SCHEMA_UPDATE.md
└── README.md
```

---

## 快速启动

```bash
python3 -m http.server 8080
# 浏览器打开 http://127.0.0.1:8080

python3 scripts/sync_bundle.py
python3 scripts/ingest_update.py --dry-run
python3 scripts/backfill_signal_types.py
python3 scripts/build_api.py
python3 -m unittest discover -s tests
```

> **免责声明**：本项目所有产业链技术描述、公司格局与动态链接均基于公开可查证资料整理，仅用于技术与行业研究交流，不构成任何投资建议。
