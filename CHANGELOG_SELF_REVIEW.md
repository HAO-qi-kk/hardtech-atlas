# HardTech Atlas 自纠打磨日志（v1 → v2 → v3）

本文档忠实记录 HardTech Atlas 从初版建模到三轮自纠定稿过程中发现的真实问题与改进动作。

---

## v1.0.0 — 初版数据建模与基础架构搭建
- 完成数据驱动 JSON Schema 设计（`manifest.json` + 独立赛道 `tracks/*.json` + `scripts/sync_bundle.py` 离线打包机制）。
- 搭建 5 大硬科技核心赛道初版共 **41 个节点**（T01: 9、T02: 8、T03: 8、T04: 8、T05: 8），确立上游/中游/下游三层拓扑与 6 维剖析结构。
- **v1 自检暴露的不足**：
  1. 多个高壁垒上游卡脖子细分零部件缺失（如 ABF 封装载板、液冷 UQD 快接头、干法电极/等静压装备、半导体射频电源与 ESC 静电吸盘/MFC）。
  2. 少数代表公司分类存在注释混写瑕疵（如 T03 六维力传感器海外列表中混入了中文注释）。
  3. 图谱仍为静态快照，缺乏持续接纳外部情报动态的「自生长」数据结构与自动入库工具链。

---

## v2.0.0 — 内容深度补强、数据校验与自生长底座升级
- **补全 9 个高壁垒核心节点，扩充至整库 50 节点（每赛道 10 节点）**：
  - T01 新增：`ABF 高端封装载板与玻璃基板`；
  - T02 新增：`UQD 液冷快接头与机柜分液歧管`、`无源光器件（FAU/MT 插芯/光隔离器）`；
  - T03 新增：`视触觉传感器与柔性电子皮肤`、`具身轻量化特种材料（PEEK/碳纤/镁合金）`，并清洗了六维力传感器海外公司列表中的冗余注释；
  - T04 新增：`干法电极与等静压关键装备`、`第三代半导体衬底与外延（SiC/GaN）`；
  - T05 新增：`射频电源与自动匹配器`、`静电吸盘（ESC）与超高纯质量流量计（MFC）`。
- **全库链路自动化审计**：校验全部 50 个节点的 `upstreamIds`、`downstreamIds` 与跨赛道 `crossLinks`，确保 **0 断链**。
- **落地「自生长与零 LLM 主动更新」体系**：
  - 联网核验并内置 `data/updates.json` 共 **12 条 2025–2026 公开硬科技情报动态**（全部附真实可访问公开出处链接），并同步关联至各节点 `recentSignals` 与 `lastUpdated`；
  - 升级 `scripts/sync_bundle.py`，同步输出离线 `data/bundle.js` 与扁平索引 `data/node_keywords.json`（供纯 Python 情报匹配器直接读取，无需硬编码）；
  - 新增纯标准库零依赖入库脚本 `scripts/ingest_update.py`（支持 `--dry-run` / `--quiet`、字段校验、敏感词红线拦截、按 `sourceUrl` 或 `title+date` 幂等去重、自动重建离线包及归档至 `inbox/processed/`），并编写完整协议文档 `SCHEMA_UPDATE.md`。

---

## v3.0.0 — Headless Chrome 端到端实测与视觉交互自纠
使用零依赖 Chrome DevTools Protocol 脚本（`scripts/e2e_verify.mjs`）在本地临时 HTTP 服务及 `file://` 离线双模式下执行端到端回归，并截取 5 张高分辨率截图逐张肉眼验收，**发现并修复了 3 项真实前端瑕疵**：
1. **修复 390px 移动端顶部操作栏 23px 水平溢出**：初测 `05_mobile_responsive.png` 发现 `scrollWidth = 413 > clientWidth = 390`，导致深色主题切换按钮轻微裁切；通过优化 `@media (max-width: 780px)` 下 `.topbar-actions` 弹性换行与按钮紧凑内边距，复测达到 `scrollWidth === 390`（**0px 溢出**）。
2. **修复 `[hidden]` 属性被 `.btn { display: inline-flex }` 覆盖的问题**：肉眼检查 `01_overview_topology.png` 发现未激活筛选条件时「重置筛选」按钮依然可见；在 `css/style.css` 顶部显式加入 `[hidden] { display: none !important; }`，问题彻底消除，桌面端筛选栏也由此收拢为更紧凑的单行排布。
3. **优化矩阵视图工具栏语义纯净度**：在切换至「矩阵对比」视图时自动隐藏仅适用于拓扑图的「高亮热区/仅显示匹配」与「展开全部细分」控件，提升机构研报表格视图的视觉克制度。
4. **全项回归结果**：5 大赛道切换、全局搜索（PEEK / CPO / 灵巧手 / 刻蚀）、多维筛选热区高亮、7 维节点抽屉与跨赛道跳转、12 条情报动态流定位、50 行全库矩阵排序、Markdown/JSON 导出、`file://` 离线直开以及 `ingest_update.py --dry-run` 与幂等去重测试全部通过，**控制台报错 0 条、未捕获异常 0 条**。
