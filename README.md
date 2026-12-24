# HardTech Atlas · 硬科技产业链交互图谱

> 面向早期硬科技研究与一级市场投资实战的**纯静态、数据驱动、可自动生长**产业链交互图谱。  
> **Author**: Astor | **Architecture**: Zero-Build Vanilla HTML/CSS/JS + JSON + Zero-LLM Python Ingestion

---

## 核心特性

1. **5 大硬科技核心赛道 × 50 个高密度细分节点**
   - **T01 AI 算力服务器与先进封装（10 节点）**：ABF 载板与玻璃基板、高频高速 PCB/CCL、服务器电源/VRM、高速铜缆与背板、内存接口与 CXL、HBM、CoWoS/2.5D-3D 先进封装、GPU/AI ASIC、高速交换芯片/网卡、整机与超节点集成。
   - **T02 数据中心液冷与高速光互联（10 节点）**：电子氟化液/冷却工质、UQD 快接头与歧管、无源光器件（FAU/MT 插芯）、高速光芯片（EML/CW）、冷板液冷、CDU、浸没式液冷、800G/1.6T 光模块、硅光集成与 CPO、智算中心液冷与光网络。
   - **T03 具身智能 / 人形机器人（10 节点）**：精密减速器、行星滚柱丝杠、无框力矩/空心杯电机、六维力传感器、视触觉与电子皮肤、PEEK/碳纤/镁合金轻量化材料、一体化关节、仿人灵巧手、VLA/RL 大小脑模型、人形/轮式整机本体。
   - **T04 固态电池与关键新材料（10 节点）**：硅碳与锂金属负极、高镍/富锂锰基正极、功能隔膜与复合集流体、第三代半导体 SiC/GaN、固态电解质、特种粘结剂与单壁碳管、干法电极与等静压装备、电子级 PI/PEEK/陶瓷管壳、高导热 TIM/金刚石散热、半固态/全固态电芯。
   - **T05 半导体关键设备与核心零部件（10 节点）**：EFEM/洁净机械手、干式真空泵与尾气处理、射频电源与匹配器、ESC 静电吸盘与 MFC、光刻机与光学光源、刻蚀设备、薄膜沉积与混合键合、前道量检测、CMP 与清洗设备、晶圆制造与先进封测导入。

2. **机构级交互与 7 维深度剖析抽屉**
   - **三层拓扑 + SVG 依赖连线**：按「上游 → 中游 → 下游」分列，悬停任意节点自动高亮完整上下游传递链路。
   - **多维筛选与热区高亮**：支持按「国产替代进度 × 技术壁垒 × 早期 VC 机会」组合筛选，一键切换「高亮热区（淡化非匹配项）」或「仅显示匹配」。
   - **全局实时搜索**：跨 5 大赛道检索节点名、细分工艺、代表公司与卡脖子痛点（支持 `/` 快捷键）。
   - **全库矩阵对比表**：支持当前赛道或全库 50 节点横向排序对比，支持一键导出当前筛选结果为 `.md` 或 `.json`。
   - **双模式零报错运行**：部署至 GitHub Pages / 本地 HTTP 服务时动态读取 `data/tracks/*.json`；直接双击 `index.html`（`file://`）时无缝回退至 `data/bundle.js`，100% 离线零 CORS、零外部 CDN。

3. **自生长与主动更新底座（零 LLM 依赖）**
   - 内置 `data/updates.json` 全站情报生长动态流与节点级「新动态」标记，点击动态直接跳转并打开对应产业链节点。
   - 提供纯 Python 标准库编写的 `scripts/ingest_update.py` 与自动生成的 `data/node_keywords.json`（全库关键词与代表公司扁平索引），支持外部定时情报脚本零代码、零模型消耗自动入库。详见 [SCHEMA_UPDATE.md](./SCHEMA_UPDATE.md)。

---

## 目录结构

```text
hardtech-atlas/
├── index.html                  # 主应用入口（支持 HTTP 与 file:// 双模式）
├── css/style.css               # 瑞士网格机构级浅/深双主题样式
├── js/app.js                   # 交互图谱、SVG 连线、搜索、筛选、导出、动态流逻辑
├── data/
│   ├── manifest.json           # 赛道注册清单
│   ├── updates.json            # 全站公开核验情报生长动态流
│   ├── node_keywords.json      # 自动生成的关键词与公司索引（供纯 Python 匹配器读取）
│   ├── bundle.js               # 自动同步的离线合并包（免 CORS 双击即开）
│   └── tracks/                 # 独立 JSON 赛道数据文件（5 大赛道）
├── inbox/                      # 外部情报脚本增量投递目录（已处理归档至 inbox/processed/）
├── scripts/
│   ├── sync_bundle.py          # 从 JSON 源文件同步生成 bundle.js 与 node_keywords.json
│   ├── ingest_update.py        # 增量情报校验、红线拦截、幂等去重与自动入库引擎
│   └── e2e_verify.mjs          # 基于 Chrome CDP 的零依赖端到端回归测试与截图脚本
├── screenshots/                # v3 验收高分辨率截图
├── SCHEMA_UPDATE.md            # 自动化增量更新协议文档
└── CHANGELOG_SELF_REVIEW.md    # v1 → v2 → v3 三轮自纠打磨记录
```

---

## 快速启动与新增赛道

```bash
# 方式一：本地 HTTP 服务启动
python3 -m http.server 8080
# 浏览器打开 http://127.0.0.1:8080

# 方式二：直接双击 index.html 离线打开（自动走 data/bundle.js）

# 修改或新增 data/tracks/*.json 后重新同步离线包与关键词索引
python3 scripts/sync_bundle.py

# 无人值守入库 inbox/*.json 中的增量情报包
python3 scripts/ingest_update.py --dry-run   # 校验预演
python3 scripts/ingest_update.py --quiet     # 静默入库并自动重建 bundle.js
```

> **免责声明**：本项目所有产业链技术描述、公司格局与动态链接均基于公开可查证资料整理，仅用于技术与行业研究交流，不构成任何投资建议。
