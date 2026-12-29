#!/usr/bin/env python3
"""
HardTech Atlas ← 通事资讯站（Tongshi Tube）零消耗自动同步脚本（供 GitHub Actions 每日调用）。

通事资讯站 → 硬科技产业链图谱（HardTech Atlas）零消耗纯 Python 情报映射脚本。

- 100% Python 3 标准库，零第三方依赖，零 AI/LLM 调用。
- 读取图谱 data/node_keywords.json 动态获得赛道 / 节点 / 关键词 / 代表公司（不硬编码节点）。
- 高精度关键词匹配（英文/缩写按词边界，短缩写区分大小写）+ 置信度阈值 + 每节点/每轮上限。
- 生成符合 SCHEMA_UPDATE.md 的 append_signal 批量包写入 <atlas>/inbox/，并自动调用
  <atlas>/scripts/ingest_update.py --quiet 完成校验、去重入库与 bundle 重建。

用法：
  python3 scripts/sync_from_tongshi.py --dry-run          # 只打印匹配结果，不写盘
  python3 scripts/sync_from_tongshi.py                    # 拉取线上 feeds.json → 匹配 → 写 inbox → 入库
  python3 scripts/sync_from_tongshi.py --max-items 10 --min-score 4.3
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import difflib
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlparse, urlunparse
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import signal_rules as sr  # noqa: E402

SHANGHAI = ZoneInfo("Asia/Shanghai")
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ATLAS = ROOT
DEFAULT_FEED_URL = "https://hao-qi-kk.github.io/tongshi-tube/data/feeds.json"
DEFAULT_SEC_URL = "https://hao-qi-kk.github.io/tongshi-tube/data/sec_cache.json"
USER_AGENT = "tongshi-hardtech-sync/1.0 (personal research aggregator; stdlib urllib)"
CONTRIBUTOR = "通事情报源（零消耗自动映射）"

# ---------------------------------------------------------------------------
# 通用噪声词：这些词在 node_keywords.json 中出现，但单独出现时几乎不代表硬科技事件。
# 它们只作为「弱词」参与打分（需与其它证据叠加），不会单独触发匹配。
# ---------------------------------------------------------------------------
WEAK_TERMS = {
    # 英文/缩写：过短或跨领域歧义大（单独出现不代表硬科技事件）
    "ai", "os", "sap", "msap", "te", "db", "emc", "rl", "cw", "pi", "mg", "pp", "pet", "ae", "tel",
    "ase", "sri", "m7", "m8", "dsa", "mps", "vpd", "ubb", "mxc", "rcd", "tmp", "loop", "switch",
    "nic", "sorter", "matcher", "isolators", "polymer", "oxide", "sulfide", "overlay", "substrate",
    "bonding", "integration", "compute", "architecture", "oem", "odm", "delta", "parker", "schneider",
    "dow", "canon", "nikon", "quantum", "spectrum", "planetary", "harmonic", "info", "soc",
    "mems", "tim", "pcm", "cpc", "3m", "agc", "thk", "gsa", "pti", "lpe", "lrm", "paa",
    "dac", "ccl", "tgv", "mla", "esc", "pti", "gr00t", "jetson", "isaac", "siltectra",
    "cowos-s", "cowos-l", "cowos-r", "world model", "hbm3", "hbm3e", "clos",
    # 中文：含义过宽或常见于非硬科技语境
    "架构", "介质", "耗材", "配套耗材", "旋转", "行星", "谐波", "光学", "电容", "压阻", "磁电",
    "单相", "两相", "聚合物", "氧化物", "硫化物", "外延", "衬底", "键合", "射频", "工业", "车载",
    "端侧", "大模型", "世界模型", "清洗", "防倒塌", "上肢", "巡检", "商业主力", "凝胶", "导电剂",
    "负极", "互联", "电芯片", "晶体", "光引擎", "锆系", "端侧算力", "磨床", "镀膜设备", "清洗设备",
    "封装材料", "玻璃基", "前驱体", "抛光垫", "抛光液", "直驱", "柔性传感", "视触觉", "肌腱",
    "腱绳", "碳纤", "镁合金", "场景落地", "人形", "强化学习", "合成数据闭环", "绝缘介质",
    "特种先发落地", "低空装车", "车规", "早期企业首选", "先进封测切入路径", "12 寸铜",
    "主流人形方案", "灵巧手用", "新一代主流", "全固态终极方向", "固态界面包覆", "全固态主力",
    "半固态先发", "过渡主流", "8 英寸升级", "致密化", "开放网络", "专有封闭高性能网络",
    "标准 8 卡风冷", "国产算力全栈整机与一体机", "集群运维与故障自愈软件", "微型相机",
    "光学弹性体", "驱动方案", "连杆驱动", "晶圆制造", "特色工艺", "网卡", "背板", "高速互连芯片",
    "覆铜板", "尾气处理", "冷轧", "以车代磨", "一步法", "生物质", "树脂基", "预锂化路线",
    "升降底盘", "实用主义先行", "工业产线与商业零售场景集成", "轮式双臂", "大模型供应链",
}

# 明显与硬科技无关的类别：除非标题中出现高置信硬科技词，否则直接跳过
# 同一实体的中英文/常见写法（用于桥接，不绑定节点；节点归属完全来自 node_keywords.json）
ALIAS_GROUPS = [
    ["NVIDIA", "Nvidia", "英伟达"],
    ["Samsung", "三星电子", "三星"],
    ["SK Hynix", "SK海力士", "海力士", "SK hynix"],
    ["Micron", "美光"],
    ["TSMC", "台积电"],
    ["Intel", "英特尔"],
    ["ASML", "阿斯麦"],
    ["AMD", "超威半导体"],
    ["Broadcom", "博通"],
    ["宇树科技", "Unitree"],
    ["优必选", "UBTECH"],
    ["寒武纪", "Cambricon"],
    ["中芯国际", "SMIC"],
    ["宁德时代", "CATL"],
    ["比亚迪", "BYD"],
    ["人形机器人", "人形機器人", "humanoid robot", "humanoid robots", "humanoids", "Humanoid"],
    ["固态电池", "solid-state battery", "solid-state batteries", "solid state battery", "solid-state batteries"],
    ["液冷", "liquid cooling", "liquid-cooled", "liquid cooled"],
    ["光模块", "optical transceiver", "optical transceivers", "optical module", "optical modules"],
    ["光刻机", "lithography machine", "lithography system", "lithography systems"],
    ["减速器", "reducer", "reducers"],
    ["灵巧手", "dexterous hand", "dexterous hands"],
    # 液冷 / 光互联 / 固态电池与新材料：英文垂直源常用说法（锚点为节点索引中的中文关键词片段）
    ["液冷", "liquid cooling", "liquid-cooled", "liquid cooled", "direct-to-chip cooling", "direct liquid cooling",
     "coolant distribution unit", "cold plate", "cold plates", "immersion cooling"],
    ["光模块", "optical transceiver", "optical transceivers", "optical module", "optical modules", "optical interconnect",
     "optical interconnects", "optical backbone", "optical networking"],
    ["硅光", "silicon photonics", "co-packaged optics", "co-packaged optical", "CPO"],
    ["固态电池", "solid-state battery", "solid-state batteries", "solid state battery", "solid state batteries",
     "all-solid-state"],
    ["电解质", "solid electrolyte", "solid electrolytes", "sulfide electrolyte"],
    ["正极", "cathode material", "cathode materials"],
    ["负极", "anode material", "anode materials", "silicon anode", "lithium metal anode"],
    ["激光器", "InP laser", "InP lasers", "indium phosphide laser", "DFB laser", "EML laser"],
    ["散热", "data center cooling", "data centre cooling", "datacenter cooling", "microfluidic cooling",
     "microfluidics cooling", "chip cooling"],
    ["电芯", "sodium-ion cell", "sodium-ion cells", "sodium ion cells", "sodium-ion batter", "sodium-ion batteries",
     "battery cell", "battery cells"],
]

# 锚点优先落位的赛道（同名片段也出现在其他赛道节点时使用）
# 锚点桥接时节点自身须含的限定片段（如「光模块」只挂到名称/关键词含「光」的节点，排除仅提到光模块的液冷节点）
SUBSTRING_ALIAS_REQUIRE = {"光模块": "光模块"}


def index_blob(n: dict) -> str:
    return " ".join([str(n.get("name") or "")] + [str(x) for x in (n.get("keywords") or [])])


SUBSTRING_ALIAS_TRACK = {"散热": "liquid-cooling-optics", "激光器": "liquid-cooling-optics"}

# 子串锚点桥接：锚点中文词不是独立关键词、但出现在若干节点关键词中时（如「液冷」⊂「冷板式液冷模组」），
# 把同组别名挂到这些节点；若跨赛道，只保留命中节点最多的赛道，避免误挂到其他赛道。
SUBSTRING_ALIAS_ANCHORS = {"液冷", "光模块", "固态电池", "电解质", "正极", "负极", "激光器", "散热", "电芯"}

SOFT_CATEGORIES = {"geopolitics"}
SOFT_VIDEO_TRACKS = {"culture", "geopolitics"}

# 标题噪声（导购、评测、娱乐、股价日内波动等）
NOISE_TITLE_PATTERNS = [
    r"\bdeals?\b", r"\bdiscount", r"\bsale\b", r"\bcoupon", r"\bgiveaway", r"\bbest\b.*\b(buy|under)\b",
    r"\breview\b", r"\bhands[- ]on\b", r"\bunboxing\b", r"\btrailer\b", r"\bbox office\b",
    r"优惠", r"促销", r"折扣", r"开箱", r"评测", r"上手", r"预售", r"降价", r"好价", r"补贴价",
    r"电视剧", r"电影", r"综艺", r"票房", r"游戏",
    # 消费级显卡/驱动/游戏、股价行情评论、丑闻八卦、播客闲谈
    r"\brtx\b", r"\bgeforce\b", r"\bradeon\b", r"\bsteamos\b", r"\bdrivers?\b", r"frame generation",
    r"\bgaming\b", r"game physics", r"\bmods?\b", r"screenshot",
    r"\bstocks?\b", r"\bshares\b", r"profit margins?", r"too cheap", r"stock futures", r"equities",
    r"\bbonus(?:es)?\b", r"\bsalar(?:y|ies)\b", r"\bscandal\b", r"trainwreck", r"circus", r"gravedig",
    r"^sharp tech", r"^i stand with", r"^peak \w+\??$", r"^amd custom asics\?$",
]
NOISE_TITLE_RE = re.compile("|".join(NOISE_TITLE_PATTERNS), re.I)

PLACEHOLDER_SUMMARY_RE = re.compile(r"^\s*(点击查看原文|查看原文|阅读全文|read more|click here)\s*[>＞]?\s*$", re.I)

SEC_ALLOWED_FORMS = {"8-K", "10-Q", "10-K", "20-F", "6-K", "8-K/A"}
SEC_FORM_ZH = {
    "8-K": "重大事项临时报告 8-K",
    "8-K/A": "重大事项临时报告修订 8-K/A",
    "10-Q": "季度报告 10-Q",
    "10-K": "年度报告 10-K",
    "20-F": "外国发行人年报 20-F",
    "6-K": "外国发行人临时报告 6-K",
}
SEC_ITEM_ZH = {
    "1.01": "签订重大协议", "1.02": "终止重大协议", "2.01": "完成资产收购或处置",
    "2.02": "经营业绩与财务状况", "2.03": "新增直接财务义务", "2.05": "退出或处置成本",
    "3.02": "未注册股权出售", "5.02": "董事或高管变动", "5.03": "章程修订",
    "5.07": "股东投票结果", "7.01": "FD 公平披露", "8.01": "其他重大事项", "9.01": "财务报表与附件",
}
# 低信息量 8-K：仅涉及董事/高管变动、股东投票、章程修订（可附带附件 9.01）
SEC_LOW_SIGNAL_ITEMS = {"5.02", "5.03", "5.07"}


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def log(msg: str, quiet: bool = False) -> None:
    if not quiet:
        print(msg)


def shanghai_now() -> dt.datetime:
    return dt.datetime.now(SHANGHAI)


TRACKING_PARAMS = re.compile(r"^(utm_|fbclid$|gclid$|mc_|ref$|spm$|from$|source$)", re.I)


def normalize_url(url: str) -> str:
    """规范化 URL 用于去重：忽略协议、www.、结尾斜杠、fragment 与追踪参数。"""
    if not url:
        return ""
    u = url.strip()
    try:
        from urllib.parse import parse_qsl, urlencode
        p = urlparse(u)
        host = p.netloc.lower()
        youtu_be = host in ("youtu.be", "www.youtu.be")
        if host.startswith("www."):
            host = host[4:]
        q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k)]
        path = p.path.rstrip("/")
        if youtu_be:
            host, q, path = "youtube.com", [("v", p.path.strip("/"))], "/watch"
        elif host == "youtube.com":
            q = [(k, v) for k, v in q if k == "v"]
        return urlunparse(("", host, path, "", urlencode(sorted(q)), ""))
    except Exception:
        return u.lower().rstrip("/")


def norm_title(t: str) -> str:
    return re.sub(r"[\W_]+", "", clean_text(t).lower())


def title_similar(a: str, b: str, threshold: float = 0.88) -> bool:
    """标题相似度去重：完全相同、相似度 ≥ 阈值，或同一长标题的转载（包含关系）。"""
    if not a or not b:
        return False
    if a == b:
        return True
    if min(len(a), len(b)) < 8:
        return False
    if difflib.SequenceMatcher(None, a, b).ratio() >= threshold:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= 14 and short in long_ and len(short) / len(long_) >= 0.75


def clean_text(s) -> str:
    if not s:
        return ""
    s = html.unescape(str(s))
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def is_cjk(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def load_json_file(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def fetch_json(url: str, timeout: float = 45.0, retries: int = 3):
    import time
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"failed to fetch {url}: {type(last).__name__}: {last}")


def load_sensitive_terms(atlas_dir: Path) -> list[str]:
    """从图谱入库脚本中读取同一套敏感词红线（base64 编码存放），保证投递前先行拦截。"""
    script = Path(atlas_dir) / "scripts" / "ingest_update.py"
    terms: list[str] = []
    try:
        src = script.read_text(encoding="utf-8")
        m = re.search(r"_SENSITIVE_B64\s*=\s*\[(.*?)\]", src, re.S)
        if m:
            for b in re.findall(r'"([A-Za-z0-9+/=]+)"', m.group(1)):
                try:
                    terms.append(base64.b64decode(b).decode("utf-8"))
                except Exception:
                    pass
    except OSError:
        pass
    return terms


def contains_sensitive(obj, terms: list[str]) -> bool:
    if not terms:
        return False
    blob = json.dumps(obj, ensure_ascii=False).lower()
    return any(t.lower() in blob for t in terms)


# ---------------------------------------------------------------------------
# 词条编译：英文按词边界匹配；短缩写（≤4 字符且原文全大写/含数字）区分大小写
# ---------------------------------------------------------------------------
class Term:
    __slots__ = ("text", "kind", "weight", "regex", "weak", "nodes")

    def __init__(self, text: str, kind: str, weight: float, weak: bool):
        self.text = text
        self.kind = kind  # "company" | "keyword"
        self.weight = weight
        self.weak = weak
        self.nodes: set[str] = set()
        self.regex = compile_term(text)

    def find(self, text: str) -> bool:
        return bool(text) and self.regex.search(text) is not None


def compile_term(term: str) -> re.Pattern:
    t = term.strip()
    has_ascii = bool(re.search(r"[A-Za-z0-9]", t))
    if not has_ascii:
        # 纯中文：直接子串匹配（中文无词边界概念）
        return re.compile(re.escape(t))
    # 含 ASCII：词边界。允许词条内部空格/连字符的轻微差异
    parts = [re.escape(p) for p in re.split(r"\s+", t) if p]
    body = r"[\s\-]+".join(parts) if parts else re.escape(t)
    plural = r"(?:e?s)?" if re.search(r"[A-Za-z]$", t) and len(re.sub(r"[^A-Za-z0-9]", "", t)) >= 3 else ""
    pattern = r"(?<![A-Za-z0-9])" + body + plural + r"(?![A-Za-z0-9])"
    core = re.sub(r"[^A-Za-z0-9]", "", t)
    letters = re.sub(r"[^A-Za-z]", "", t)
    # 短缩写（如 ARM、SiC、TI、AE）：区分大小写，避免 alarm/music 之类误伤之外的普通英文单词误匹配
    case_sensitive = len(core) <= 4 and (letters.isupper() or any(c.isdigit() for c in core) or _mixed_caps(letters))
    return re.compile(pattern, 0 if case_sensitive else re.I)


def _mixed_caps(letters: str) -> bool:
    return len(letters) >= 2 and not letters.islower() and not letters.isupper()


DESCRIPTOR_HINTS = (
    "膜", "材料", "设备", "科技体系", "主导", "先驱", "领军", "动向", "光源", "物镜", "整合",
    "刚需", "方案", "路线", "工艺", "封装料", "硅微粉", "腱绳", "金刚石", "散热", "泵", "尾气",
    "流体", "密封", "导轨", "量测", "检测", "复检", "首选", "路径", "认证", "等",
)


def _looks_like_descriptor(seg: str) -> bool:
    low = seg.lower().strip()
    if low in WEAK_TERMS:
        return True
    if not re.search(r"[A-Za-z0-9]", seg):
        if len(seg) <= 2:
            return True
        return any(seg.endswith(h) for h in DESCRIPTOR_HINTS)
    return False


def split_company(raw: str) -> list[str]:
    """公司字段可能带注释，如 'Ajinomoto，ABF 膜'、'杜邦 / 科慕'、'Broadcom，Tomahawk/Jericho'。

    规则：按中文/英文逗号切段；首段视为公司名；后续段只有在看起来像公司名时才保留。
    含空格的 ' / ' 视为并列公司（如 'Isaac / GR00T / Jetson'、'Maxwell / Tesla'）；
    不带空格的 '/' 视为产品线注释（如 'Tomahawk/Jericho'、'Quantum/Spectrum'），不拆分。
    """
    out: list[str] = []
    segs = [x.strip() for x in re.split(r"[，,]", raw) if x.strip()]
    for i, seg in enumerate(segs):
        pieces = [seg]
        if " / " in seg:
            pieces = [x.strip() for x in seg.split(" / ") if x.strip()]
        for j, piece in enumerate(pieces):
            if i > 0 and _looks_like_descriptor(piece):
                continue
            if "/" in piece and " / " not in piece:
                # 产品线注释：仅当整段本身就是公司名样式时保留（一般不是），跳过
                if i > 0 or not re.search(r"[\u4e00-\u9fff]", piece):
                    continue
            out.append(piece)
    return out


def split_keyword(raw: str) -> list[str]:
    """关键词可能是复合短语，拆出括号内缩写、斜杠片段，以及中英混排中的独立英文术语/中文短语。"""
    raw = raw.strip()
    out = [raw]
    for inner in re.findall(r"[（(]([^（）()]+)[）)]", raw):
        for seg in re.split(r"[/、，,＋+]", inner):
            seg = seg.strip()
            if seg:
                out.append(seg)
    base = re.sub(r"[（(][^（）()]*[）)]", " ", raw).strip()
    if base and base != raw:
        out.append(base)
    for seg in re.split(r"[/、]|\s+vs\s+|\s*&\s*", base):
        seg = seg.strip()
        if seg and seg != base:
            out.append(seg)
    # 中英混排：抽取独立的英文术语（如 'HBM 高带宽内存' → 'HBM'）与中文片段（≥3 字）
    for piece in list(out):
        if re.search(r"[A-Za-z]", piece) and re.search(r"[一-鿿]", piece):
            for m in re.finditer(r"[A-Za-z][A-Za-z0-9\-\.]*[A-Za-z0-9]|[A-Za-z]", piece):
                before = piece[:m.start()].rstrip()
                after = piece[m.end():].lstrip()
                # 只抽取紧邻中文的英文术语（如 'HBM 高带宽内存'）；'GPU + Switch + 光模块…' 这类列举中的修饰词不抽取
                if (before and is_cjk(before[-1])) or (after and is_cjk(after[0])):
                    out.append(m.group(0))
            for tok in re.findall(r"[一-鿿]{3,}", piece):
                out.append(tok)
    cleaned = []
    for t in out:
        t = t.strip(" -–—:：")
        if t and t not in cleaned:
            cleaned.append(t)
    return cleaned


# 从复合短语中拆出的普通英文单词/泛词：单独出现不代表硬科技
GENERIC_ENGLISH_WORDS = {
    "local", "cpo", "cold", "plate", "port", "load", "tank", "metal", "epi",
    "power", "hand", "hands", "vs", "supply", "shelf", "scale", "scale-up", "core", "glass",
    "light", "optical", "silicon", "advanced", "high", "speed", "data", "system", "systems",
    "equipment", "materials", "material", "module", "modules", "chip", "chips", "server",
    "servers", "network", "thermal", "cooling", "liquid", "battery", "batteries", "robot",
    "robots", "robotics", "sensor", "sensors", "motor", "motors", "film", "films",
    "substrate", "substrates", "packaging", "memory", "logic", "metal", "polymer",
    "wafer", "clean", "cleaning", "inspection", "metrology", "etch", "deposition",
    "lithography", "vacuum", "pump", "pumps", "generator", "matcher", "bond", "bonding",
    "hybrid", "dry", "wet", "solid", "state", "solid-state", "anode", "cathode",
    "electrolyte", "separator", "current", "collector", "diamond", "carbon", "ceramic",
    "quartz", "glass core", "integrated", "integration", "linear", "rotary", "precision",
    "reducer", "reducers", "planetary", "harmonic", "humanoid", "humanoids", "embodied",
    "actuator", "actuators", "torque", "frameless", "coreless", "force", "tactile",
    "skin", "lightweight", "model", "models", "world", "compute", "computing",
    "ai gpu", "custom", "asic", "asics", "switch", "ethernet", "rack", "rack-scale",
    "interconnect", "backplane", "copper", "cable", "connector", "connectors",
}
# 说明：上面集合中真正具有区分度的行业词（如 humanoid、lithography、electrolyte）会在下方豁免
DISTINCTIVE_ENGLISH = {
    "humanoid", "humanoids", "lithography", "electrolyte", "metrology", "solid-state", "photonic",
}

GENERIC_COMPANY_DESCRIPTORS = {
    "金属", "冷板",
    "互联", "光源", "光芯片", "光引擎", "晶体", "硅光", "射频", "外延", "清洗", "键合", "金刚石",
    "电子束", "电芯片", "直驱", "磁悬浮", "玻璃基", "cmp", "pi", "tpu", "optimus", "cd-sem",
    "前驱体", "抛光垫", "抛光液", "磨床", "镀膜设备", "超高纯管阀", "asic 设计服务", "被并购/产业整合中",
    "新三板/北交所动向", "培育/功能金刚石", "后道/量测", "温控/尾气", "干法去胶/刻蚀", "金刚石散热",
    "22-dof 灵巧手", "ficontec 耦合设备", "gmc 封装料", "abf 膜", "coupe 平台", "分子泵领军",
}


def term_is_weak(text: str) -> bool:
    low = text.lower().strip()
    if low in WEAK_TERMS or low in GENERIC_COMPANY_DESCRIPTORS:
        return True
    if low in GENERIC_ENGLISH_WORDS and low not in DISTINCTIVE_ENGLISH:
        return True
    if not re.search(r"[A-Za-z0-9]", text):
        return len(text) <= 1
    core = re.sub(r"[^A-Za-z0-9]", "", text)
    if len(core) <= 2:
        return True
    if not re.search(r"[一-鿿]", text) and " " not in text and "-" not in text and core.isalpha() and core.islower():
        return True
    return False


def term_weight(text: str, kind: str, weak: bool) -> float:
    if weak:
        return 1.5 if kind == "company" else 1.0
    if not re.search(r"[A-Za-z0-9]", text):
        base = 4.0 + min(len(text), 8) * 0.25
    else:
        words = len(text.split())
        base = 4.0 + min(len(text), 16) * 0.12 + (1.0 if words >= 2 else 0)
    if kind == "company":
        base += 1.5
    return round(base, 2)


class NodeIndex:
    def __init__(self, kw_data: dict):
        self.tracks = {t["trackId"]: t for t in kw_data.get("tracks", [])}
        self.nodes = {}
        self.terms: dict[tuple[str, str], Term] = {}
        for n in kw_data.get("nodes", []):
            nid = n["nodeId"]
            self.nodes[nid] = n
            for raw in n.get("keywords", []) or []:
                for t in split_keyword(str(raw)):
                    self._add(t, "keyword", nid)
            for raw in n.get("companies", []) or []:
                for t in split_company(str(raw)):
                    self._add(t, "company", nid)
        # 节点名本身也作为关键词
        for nid, n in self.nodes.items():
            for raw in (n.get("name"), n.get("enName")):
                if raw:
                    for t in split_keyword(str(raw)):
                        self._add(t, "keyword", nid)
        # 中英别名桥接：仅当索引中已存在对应公司/关键词时，别名才继承其节点（不硬编码节点）
        for group in ALIAS_GROUPS:
            hit_nodes: set[str] = set()
            hit_kind = None
            for name in group:
                for kind in ("company", "keyword"):
                    t = self.terms.get((name.lower(), kind))
                    if t:
                        hit_nodes |= t.nodes
                        hit_kind = hit_kind or kind
            if hit_nodes:
                for name in group:
                    before = set(self.terms.get((name.lower(), hit_kind)).nodes) if (name.lower(), hit_kind) in self.terms else set()
                    for nid in hit_nodes - before:
                        self._add(name, hit_kind, nid)
        for group in ALIAS_GROUPS:
            anchor = group[0]
            if anchor not in SUBSTRING_ALIAS_ANCHORS:
                continue
            if any((anchor.lower(), kind) in self.terms for kind in ("company", "keyword")):
                continue
            hit: set[str] = set()
            for n in kw_data.get("nodes", []):
                blob = " ".join([str(n.get("name") or "")] + [str(x) for x in (n.get("keywords") or [])])
                if anchor in blob:
                    hit.add(n["nodeId"])
            if anchor in SUBSTRING_ALIAS_REQUIRE:
                need = SUBSTRING_ALIAS_REQUIRE[anchor]
                hit = {nid for nid in hit if need in str(self.nodes[nid].get("name") or "")}
            if not hit:
                continue
            by_track: dict[str, set[str]] = {}
            for nid in hit:
                by_track.setdefault(self.nodes[nid].get("trackId", ""), set()).add(nid)
            pref = SUBSTRING_ALIAS_TRACK.get(anchor)
            best_track = pref if pref in by_track else max(by_track, key=lambda k: (len(by_track[k]), k))
            for name in group[1:]:
                for nid in sorted(by_track[best_track]):
                    self._add(name, "keyword", nid)

    def _add(self, text: str, kind: str, nid: str) -> None:
        text = text.strip()
        if not text or len(text) < 2:
            return
        key = (text.lower(), kind)
        weak = term_is_weak(text)
        if key not in self.terms:
            self.terms[key] = Term(text, kind, term_weight(text, kind, weak), weak)
        self.terms[key].nodes.add(nid)

    def company_nodes(self, names: list[str]) -> list[str]:
        found = []
        for (low, kind), term in self.terms.items():
            if kind != "company":
                continue
            if any(low == n.lower() for n in names):
                for nid in term.nodes:
                    if nid not in found:
                        found.append(nid)
        return found


# ---------------------------------------------------------------------------
# 候选条目收集
# ---------------------------------------------------------------------------
def item_date_shanghai(it: dict) -> str:
    ps = it.get("published_shanghai") or ""
    m = re.match(r"(\d{4}-\d{2}-\d{2})", str(ps))
    if m:
        return m.group(1)
    pu = it.get("published_utc") or ""
    try:
        d = dt.datetime.fromisoformat(str(pu).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(SHANGHAI).strftime("%Y-%m-%d")
    except Exception:
        return shanghai_now().strftime("%Y-%m-%d")


def readable_sec_filings(feeds: dict) -> list | None:
    mc = feeds.get("macro_calendar") if isinstance(feeds, dict) else None
    if isinstance(mc, dict) and isinstance(mc.get("sec_filings"), list):
        return mc["sec_filings"]
    return None


# 对产业链没有信息量的例行财务动作：债券/票据发行、诉讼相关股利暂停等
SEC_READABLE_NOISE_TYPES = {"债券融资"}
SEC_READABLE_NOISE_RE = re.compile(r"票据发行|债券发行|notes offering|senior notes|股东诉讼|股利", re.I)
SEC_MONTHEND_6K_RE = re.compile(r"monthend6k", re.I)


def sec_readable_is_noise(fl: dict) -> bool:
    if SEC_MONTHEND_6K_RE.search(fl.get("url", "")):
        return True
    if (fl.get("event_type") or "") in SEC_READABLE_NOISE_TYPES:
        return True
    title = fl.get("title") or ""
    if SEC_READABLE_NOISE_RE.search(title):
        return True
    if "外国发行人临时报告" in title or re.search(r"Items?:\s*\d", title):
        return True
    return False


def sec_readable_title(fl: dict) -> str:
    title = clean_text(fl.get("title") or fl.get("description") or "")
    if " · " in title:
        left = title.split(" · ", 1)[0].strip()
        if re.search(r"[\u4e00-\u9fff]", left):
            tail = re.search(r"(（[^（）]*[\u4e00-\u9fff][^（）]*）)\s*$", title)
            title = left + (tail.group(1) if tail and tail.group(1) not in left else "")
    return title


def collect_candidates(feeds: dict, sec: dict | None, sec_days: int, max_age_days: int) -> list[dict]:
    today = shanghai_now().date()
    cands: list[dict] = []
    seen: set[str] = set()

    def add(it: dict, kind: str):
        url = (it.get("canonical_url") or it.get("url") or "").strip()
        title = clean_text(it.get("title"))
        if not url or not title or not url.startswith(("http://", "https://")):
            return
        key = normalize_url(url)
        if key in seen:
            return
        date = item_date_shanghai(it)
        try:
            age = (today - dt.date.fromisoformat(date)).days
        except ValueError:
            age = 0
        if max_age_days > 0 and age > max_age_days:
            return
        seen.add(key)
        summary = clean_text(it.get("summary"))
        if PLACEHOLDER_SUMMARY_RE.match(summary):
            summary = ""
        cands.append({
            "kind": kind,
            "title": title,
            "summary": summary,
            "url": url,
            "source_name": clean_text(it.get("source_name")) or "通事资讯站",
            "category": it.get("category") or "",
            "track": it.get("track") or "",
            "topics": it.get("topics") or [],
            "date": date,
        })

    for it in feeds.get("items", []) or []:
        k = it.get("kind") or "article"
        add(it, "video" if k == "video" else ("paper" if k == "paper" else ("repo" if k == "repo" else "news")))
    for it in feeds.get("videos", []) or []:
        add(it, "video")
    papers = feeds.get("papers") or {}
    for it in papers.get("items", []) or []:
        add(it, "paper")

    readable = readable_sec_filings(feeds)
    if readable is not None:
        # 新版通事 feeds.json：macro_calendar.sec_filings 已带真实事由中文标题，并已剔除例行琐事公告
        for fl in readable:
            if not isinstance(fl, dict):
                continue
            form = (fl.get("form") or "").upper()
            if form not in SEC_ALLOWED_FORMS:
                continue
            url = (fl.get("url") or "").strip()
            fdate = fl.get("filing_date") or ""
            if not url or not re.match(r"^\d{4}-\d{2}-\d{2}$", fdate):
                continue
            if sec_days > 0 and (today - dt.date.fromisoformat(fdate)).days > sec_days:
                continue
            if sec_readable_is_noise(fl):
                continue
            key = normalize_url(url)
            if key in seen:
                continue
            seen.add(key)
            cands.append({
                "kind": "sec",
                "title": "",
                "summary": "",
                "url": url,
                "source_name": "SEC EDGAR",
                "category": "sec",
                "track": "",
                "topics": [],
                "date": fdate,
                "filing": fl,
                "readable_sec": True,
            })
    elif sec:
        for _cik, comp in sec.items():
            if not isinstance(comp, dict):
                continue
            for fl in comp.get("filings", []) or []:
                form = (fl.get("form") or "").upper()
                if form not in SEC_ALLOWED_FORMS:
                    continue
                url = (fl.get("url") or "").strip()
                fdate = fl.get("filing_date") or ""
                if not url or not re.match(r"^\d{4}-\d{2}-\d{2}$", fdate):
                    continue
                if sec_days > 0 and (today - dt.date.fromisoformat(fdate)).days > sec_days:
                    continue
                key = normalize_url(url)
                if key in seen:
                    continue
                seen.add(key)
                cands.append({
                    "kind": "sec",
                    "title": "",
                    "summary": "",
                    "url": url,
                    "source_name": "SEC EDGAR",
                    "category": "sec",
                    "track": "",
                    "topics": [],
                    "date": fdate,
                    "filing": fl,
                })
    return cands


# 弱信号：未证实传闻、纯消费级/家用陪伴产品、观点评论式标题（无产业/供应链事实）
WEAK_RUMOR_RE = re.compile(
    r"考虑变卖|传闻|据传|有消息称|消息称|网传|\brumou?rs?\b|\brumou?red\b|reportedly (?:considering|mulling|weighing|planning to sell)",
    re.I,
)
WEAK_CONSUMER_RE = re.compile(
    r"家用陪伴|陪伴型|companion robot|home companion|consumer robot|玩具机器人|robot toy",
    re.I,
)
WEAK_COMMENTARY_RE = re.compile(
    r"^\s*is this the end\b|\bthe end for\b.*\?|出口管制评论|意味着什么[？?]$|会怎样[？?]$|何去何从[？?]?$",
    re.I,
)
INDUSTRIAL_CONTEXT_RE = re.compile(
    r"factory|production line|industrial|supply chain|mass production|order|量产|产线|工厂|订单|供应链|工业",
    re.I,
)


def is_weak_signal(title: str, summary: str = "") -> bool:
    title = title or ""
    if WEAK_RUMOR_RE.search(title):
        return True
    if WEAK_COMMENTARY_RE.search(title):
        return True
    if WEAK_CONSUMER_RE.search(title) and not INDUSTRIAL_CONTEXT_RE.search(f"{title} {summary}"):
        return True
    return False


# ---------------------------------------------------------------------------
# 打分与节点选择
# ---------------------------------------------------------------------------
def classify_type(title: str, summary: str) -> str:
    text = f"{title} {summary}"
    if re.search(r"国产替代|国产化|自主可控|进口替代|打破.{0,6}垄断", text):
        return "国产替代"
    if re.search(r"量产|投产|批量交付|批量出货|产能|爬坡|下线|装车|mass production|volume production|ramp", text, re.I):
        return "量产进展"
    if re.search(r"突破|首次|刷新|创.{0,3}纪录|新纪录|breakthrough|world record|first[- ]ever", text, re.I):
        return "技术突破"
    return "代表公司动态"


AMBIGUOUS_ACRONYM_CONTEXT = {
    "CPO": r"co-?packaged|optical|optics|photonic|silicon photonics|光电共封|硅光|光模块",
    "NPO": r"near-?packaged|optical|optics|photonic|光",
}
GPU_CONSUMER_CONTEXT = re.compile(
    r"\b\d+\s?GB GPU\b|laptop|desktop|gaming|exploit|chrome|firefox|browser|biology|lm studio|consumer|游戏|笔记本|显卡驱动",
    re.I,
)

TRACK_CONTEXT = {
    # 赛道级语境词：用于判断「只命中公司名」的条目是否真的在谈该赛道（公司名本身 ≠ 产业链事件）
    "ai-server-packaging": r"\bGPUs?\b|artificial intelligence|accelerat|data ?cent|servers?\b|\bchips?\b|semiconductor|\bHBM\w*|memory|packag|substrate|\bASICs?\b|compute|超级计算|算力|芯片|半导体|服务器|封装|存储|内存|数据中心|智算|显卡架构|hyperscal|cloud",
    "liquid-cooling-optics": r"cooling|coolant|thermal|\boptics?\b|optical|photonic|transceiver|data ?cent|液冷|散热|光模块|光通信|光互连|硅光|数据中心|fiber|fibre",
    "embodied-ai-robotics": r"robot|humanoid|actuator|embodied|dexterous|机器人|人形|具身|灵巧手|关节|减速器|伺服|机器狗",
    "solid-state-materials": r"batter|solid[- ]state|electrolyte|anode|cathode|\bSiC\b|\bGaN\b|silicon carbide|电池|固态|电解质|负极|正极|碳化硅|氮化镓|材料",
    "semi-equipment-parts": r"semiconductor|\bchips?\b|\bfabs?\b|foundr|wafer|lithograph|etch|equipment|chipmak|半导体|芯片|晶圆|光刻|刻蚀|设备|晶圆厂|代工",
    "aerospace-commercial": r"aerospace|aviation|aircraft|satellite|rocket|launch|orbit|drone|eVTOL|low[- ]altitude|航天|航空|卫星|火箭|无人机|低空|发动机|commercial space",
    "medtech-biotech": r"medic|health|clinical|pharma|biotech|drug|hospital|surg|diagnos|FDA|NMPA|医疗|医药|医学|药|临床|医院|手术|诊断|器械|生物",
    "industrial-software-eda": r"software|\bEDA\b|chip design|operating system|database|CAD|CAE|industrial|cyber|security|AI model|\bLLM|软件|操作系统|数据库|工业|网络安全|大模型|信创",
}
TRACK_CONTEXT_RE = {k: re.compile(v, re.I) for k, v in TRACK_CONTEXT.items()}
THEME_RE = {
    "ai-server-packaging": re.compile(r"\bGPUs?\b|\bAI chips?\b|accelerat|\bHBM\w*|packag|substrate|\bASICs?\b|算力|芯片|封装|存储", re.I),
    "liquid-cooling-optics": re.compile(r"cooling|coolant|thermal|\boptics?\b|optical|photonic|transceiver|液冷|散热|光模块|光通信|硅光", re.I),
    "embodied-ai-robotics": re.compile(r"robot|humanoid|actuator|embodied|dexterous|机器人|人形|具身|灵巧手|减速器", re.I),
    "solid-state-materials": re.compile(r"batter|solid[- ]state|electrolyte|\bSiC\b|\bGaN\b|电池|固态|电解质|碳化硅", re.I),
    "semi-equipment-parts": re.compile(r"lithograph|\bfabs?\b|foundr|wafer|etch|equipment|chipmak|光刻|刻蚀|晶圆|半导体设备", re.I),
    "aerospace-commercial": re.compile(r"aerospace|aviation|aircraft|satellite|rocket|launch|drone|eVTOL|航天|航空|卫星|火箭|无人机|低空", re.I),
    "medtech-biotech": re.compile(r"medic|clinical|pharma|biotech|drug|hospital|surg|diagnos|医疗|医药|医学|临床|医院|手术|诊断|器械", re.I),
    "industrial-software-eda": re.compile(r"software|\bEDA\b|operating system|database|\bCAD\b|\bCAE\b|cybersecurity|软件|操作系统|数据库|网络安全|大模型", re.I),
}
# 散热主题与「高导热界面材料」节点兼容（该节点在固态材料赛道下）
THEME_COMPATIBLE_NODES = {"liquid-cooling-optics": {"ssm-thermal-interface"}}

PODCAST_OPINION_RE = re.compile(r"arms race|\bpodcast\b|nuclear arms|\binterview\b|深度对话|播客", re.I)

OFFTOPIC_CONTEXT = re.compile(
    r"cybercab|robotaxi|\brobo-?taxi\b|self[- ]driving|full self|autopilot|电动车|electric vehicle|\bEVs?\b|"
    r"planetary mission|spacecraft|\bMars\b|Jupiter|Mercury|quantum computing|quantum cryptography|post-quantum|"
    r"bitcoin|crypto|玩具|toy\b|陪伴机器人|companion|收藏级|迪士尼|disney|接班|succession|八卦|恋情|"
    r"galaxy|smartphone|\bphones?\b|exynos|modem|\btvs?\b|appliances|google finance|google cloud|coding agents|"
    r"gemini|search",
    re.I,
)

# 消费电子 / 终端产品语境：若标题是手机、电视、耳机等消费产品且没有节点技术关键词，则拒绝
CONSUMER_TITLE = re.compile(
    r"galaxy|\biphone\b|smartphone|\bpixel\b|xiaomi|redmi|honor|\btvs?\b|earbuds|headphone|watch\b|手机|耳机|电视|平板",
    re.I,
)


def node_affinity(node: dict, text: str) -> int:
    """节点亲和度：节点自身关键词（含拆分片段）与名称在全文中的命中数，用于同公司多节点时挑选最贴切的环节。"""
    seen = set()
    score = 0
    raws = list(node.get("keywords", []) or []) + [node.get("name") or "", node.get("enName") or ""]
    for raw in raws:
        for t in split_keyword(str(raw)):
            low = t.lower()
            if low in seen or len(t) < 2 or term_is_weak(t):
                continue
            seen.add(low)
            try:
                if compile_term(t).search(text):
                    score += 1
            except re.error:
                pass
    return score


def score_candidate(cand: dict, index: NodeIndex) -> dict | None:
    title = cand["title"]
    summary = cand["summary"]
    if NOISE_TITLE_RE.search(title):
        return None
    if cand["kind"] == "repo":
        return None
    per_node: dict[str, dict] = {}
    for term in index.terms.values():
        in_title = term.find(title)
        in_summary = (not in_title) and term.find(summary)
        if not in_title and not in_summary:
            continue
        loc_mult = 1.0 if in_title else 0.45
        for nid in term.nodes:
            d = per_node.setdefault(nid, {"hits": []})
            d["hits"].append((term, in_title, loc_mult))
    if not per_node:
        return None

    text_all = f"{title} {summary}"
    results = []
    for nid, d in per_node.items():
        hits = d["hits"]
        # 去除被更长命中词条包含的短词条（如 "HBM" 被 "HBM4" 包含），避免重复加分
        kept = []
        for term, in_title, mult in sorted(hits, key=lambda x: -len(x[0].text)):
            if any(
                in_title == k[1]
                and term.text.lower() in k[0].text.lower()
                and term.text.lower() != k[0].text.lower()
                for k in kept
            ):
                continue
            kept.append((term, in_title, mult))
        score = 0.0
        strong_title = strong_any = 0
        kw_strong = 0          # 强「技术/工艺关键词」命中数（非公司名）
        kw_strong_title = 0
        company_strong_title = False
        company_strong_any = False
        labels = []
        strong_labels_acc = []
        first_pos = 10**6
        anchor_kw = False
        comp_rank = 99
        for term, in_title, mult in kept:
            score += term.weight * mult
            if not term.weak:
                strong_any += 1
                if in_title:
                    strong_title += 1
                if term.kind == "company":
                    company_strong_any = True
                    if in_title:
                        company_strong_title = True
                else:
                    kw_strong += 1
                    if in_title:
                        kw_strong_title += 1
            labels.append(term.text + ("" if in_title else "(摘要)"))
            if not term.weak:
                strong_labels_acc.append(term.text + ("" if in_title else "(摘要)"))
            if in_title and not term.weak:
                pos = title.lower().find(term.text.lower())
                if pos >= 0:
                    first_pos = min(first_pos, pos)
            if not term.weak and term.kind == "keyword":
                anchor_kw = True
            if not term.weak and term.kind == "company":
                comps = [split_company(str(c)) for c in index.nodes[nid].get("companies", [])]
                for i, parts in enumerate(comps):
                    if any(pp.lower() == term.text.lower() for pp in parts):
                        comp_rank = min(comp_rank, i)
                        break
        track = index.nodes[nid]["trackId"]
        ctx_re = TRACK_CONTEXT_RE.get(track)
        context = bool(ctx_re.search(text_all)) if ctx_re else True
        results.append({
            "nodeId": nid, "trackId": track, "score": round(score, 2),
            "strong_title": strong_title, "strong_any": strong_any,
            "kw_strong": kw_strong, "kw_strong_title": kw_strong_title,
            "company_strong_title": company_strong_title, "company_strong_any": company_strong_any,
            "context": context, "labels": labels, "strong_labels": strong_labels_acc,
            "first_pos": first_pos, "anchor_kw": anchor_kw, "comp_rank": comp_rank,
            "affinity": node_affinity(index.nodes[nid], text_all),
        })

    # 优先选择「有技术关键词命中」的节点，其次按分数；避免只因公司名把文章塞进错误环节
    # 先看是否有技术关键词命中；同等情况下优先标题中最早出现的强命中（标题主语），再比分数
    results.sort(key=lambda r: (
        -(r["kw_strong"] > 0),
        -(r["anchor_kw"]),          # 节点自身技术关键词直接命中优先于「从复合短语里拆出的通用词」
        r["first_pos"],             # 标题中更早出现的强命中（主语）优先
        -r["context"],             # 全文符合该节点所属赛道语境者优先
        -r["affinity"],            # 节点自身关键词/名称与全文的重合度
        r["comp_rank"],             # 公司在该节点代表公司列表中越靠前，越是该节点的核心公司
        -r["score"], r["nodeId"]))
    best = dict(results[0])
    # 若首选节点只靠 GPU 等通用词命中，而液冷/光互联或固态材料赛道节点有更具体的技术关键词命中，则改落后者
    if best["trackId"] not in ("liquid-cooling-optics", "solid-state-materials") and \
            all(l.replace("(摘要)", "").upper() in {"GPU", "GPUS", "AI"} for l in best["strong_labels"]):
        alt = [r for r in results if r["trackId"] in ("liquid-cooling-optics", "solid-state-materials")
               and r["kw_strong_title"] >= 1]
        if alt:
            alt.sort(key=lambda r: (-r["kw_strong_title"], -r["score"], r["nodeId"]))
            best = dict(alt[0])
    best["offtopic"] = bool(OFFTOPIC_CONTEXT.search(title)) and best["kw_strong"] == 0
    # 多义词缩写：只有在对应语境下才算强证据
    strong_labels = [l.replace("(摘要)", "") for l in best["strong_labels"]]
    if strong_labels and all(l.upper() in AMBIGUOUS_ACRONYM_CONTEXT for l in strong_labels):
        need = AMBIGUOUS_ACRONYM_CONTEXT[strong_labels[0].upper()]
        if not re.search(need, text_all, re.I):
            best["offtopic"] = True
    # 仅凭 GPU 一词：消费级显卡/软件/安全话题居多，要求数据中心/AI 加速器语境且非消费/安全语境
    if best["kw_strong"] == 1 and not best["company_strong_any"] and strong_labels and all(
            l.replace("(摘要)", "").upper() in {"GPU", "GPUS"} for l in strong_labels):
        if not re.search(r"data ?cent|accelerat|hyperscal|\bAI (chips?|servers?)\b|数据中心|算力|智算|cloud gpu", text_all, re.I) or \
           GPU_CONSUMER_CONTEXT.search(title):
            best["offtopic"] = True
    if GPU_CONSUMER_CONTEXT.search(title) and best["kw_strong_title"] == 0 and not best["company_strong_title"]:
        best["offtopic"] = True
    if CONSUMER_TITLE.search(title) and best["kw_strong"] == 0:
        best["offtopic"] = True
    if PODCAST_OPINION_RE.search(title):
        best["offtopic"] = True
    if best["kw_strong"] == 0 and re.search(r"thermal management|cooling", title, re.I) and best["trackId"] == "liquid-cooling-optics":
        best["offtopic"] = True
    # 仅凭公司名命中、且标题主题词指向另一赛道（如 thermal/cooling），视为落点不可靠
    if best["kw_strong"] == 0 and best["company_strong_any"]:
        for tid in ("liquid-cooling-optics", "embodied-ai-robotics", "solid-state-materials"):
            if tid != best["trackId"] and THEME_RE[tid].search(title) and not THEME_RE[best["trackId"]].search(title) \
                    and best["nodeId"] not in THEME_COMPATIBLE_NODES.get(tid, set()):
                best["offtopic"] = True
                break
    return best


def passes_threshold(cand: dict, res: dict, min_score: float) -> bool:
    if res.get("offtopic"):
        return False
    if res["score"] < min_score:
        return False
    if res["strong_any"] == 0:
        return False
    kind = cand["kind"]
    kw = res["kw_strong"]
    # 只有公司名命中、没有任何技术关键词：要求公司出现在标题，且全文有该赛道语境
    if kw == 0:
        if not res["company_strong_title"] or not res["context"]:
            return False
    if kind == "paper":
        # 论文：要求标题命中强技术词，且与机器人/硬件相关（世界模型等泛词需机器人语境）
        if res["kw_strong_title"] == 0:
            return False
        if res["trackId"] == "embodied-ai-robotics" and not re.search(
                r"robot|humanoid|embodied|manipulat|机器人|具身|人形", f"{cand['title']} {cand['summary']}", re.I):
            return False
        return True
    if kind == "video":
        if cand.get("track") in SOFT_VIDEO_TRACKS and res["strong_title"] == 0:
            return False
        return res["strong_title"] >= 1
    # 新闻
    if cand.get("category") in SOFT_CATEGORIES:
        return res["strong_title"] >= 1 and (kw >= 1 or res["score"] >= min_score + 1)
    if cand.get("category") == "gadgets_mobile":
        return res["strong_title"] >= 1
    if res["strong_title"] >= 1:
        return True
    return res["score"] >= min_score + 2 and res["strong_any"] >= 2 and kw >= 1


# ---------------------------------------------------------------------------
# SEC 公告映射
# ---------------------------------------------------------------------------
TICKER_ALIASES = {
    "NVDA": ["NVIDIA", "英伟达"],
    "AMD": ["AMD", "超威"],
    "AVGO": ["Broadcom", "博通"],
    "TSM": ["TSMC", "台积电"],
    "ASML": ["ASML", "阿斯麦"],
    "INTC": ["Intel", "英特尔"],
    "GOOGL": ["Google", "Alphabet"],
    "GOOG": ["Google", "Alphabet"],
    "MU": ["Micron", "美光"],
    "QCOM": ["Qualcomm", "高通"],
    "AMAT": ["Applied Materials", "应用材料", "AMAT"],
    "LRCX": ["Lam Research", "泛林"],
    "ARM": ["Arm"],
    "AAPL": ["Apple"],
    "MSFT": ["Microsoft"],
    "META": ["Meta"],
}


def parse_sec_items(desc: str) -> list[str]:
    m = re.search(r"Items?:\s*([0-9.,\s]+)", desc or "")
    if not m:
        return []
    return [x.strip() for x in m.group(1).split(",") if x.strip()]


def sec_is_low_signal(fl: dict) -> bool:
    form = (fl.get("form") or "").upper()
    if form.startswith("8-K"):
        items = set(parse_sec_items(fl.get("description", "")))
        core = items - {"9.01"}
        if core and core <= SEC_LOW_SIGNAL_ITEMS:
            return True
    return False


SEC_ROUTINE_URL = re.compile(r"dividend|agm|shareholder[-_]?meeting|proxy", re.I)


def sec_is_routine(fl: dict) -> bool:
    """过滤股息调整、股东大会等例行公告；8-K 仅保留含经营业绩/重大协议/收购/其他重大事项等实质事项的文件。"""
    if SEC_ROUTINE_URL.search(fl.get("url", "")):
        return True
    form = (fl.get("form") or "").upper()
    if form.startswith("8-K"):
        items = set(parse_sec_items(fl.get("description", ""))) - {"9.01"}
        if items and not (items & {"1.01", "1.02", "2.01", "2.02", "2.03", "2.05", "2.06", "7.01", "8.01"}):
            return True
        if items == {"8.01"} and (fl.get("ticker") or "").upper() in {"GOOGL", "GOOG", "META", "MSFT", "AAPL"}:
            # 平台型公司 8.01 内容未知且多与云/广告业务相关，缺乏硬科技指向
            return True
    return False


def map_sec(cand: dict, index: NodeIndex, include_low_signal: bool) -> dict | None:
    fl = cand["filing"]
    ticker = (fl.get("ticker") or "").upper()
    company = fl.get("company") or ticker
    names = TICKER_ALIASES.get(ticker, [company])
    node_ids = index.company_nodes(names + [company])
    if not node_ids:
        return None
    if not include_low_signal and sec_is_low_signal(fl):
        return None
    if not include_low_signal and sec_is_routine(fl):
        return None
    # 多节点公司：选择该公司在代表公司列表中排序最靠前、且列表更聚焦的节点（不硬编码节点 ID）
    def rank(nid: str):
        comps = [c.lower() for c in index.nodes[nid].get("companies", [])]
        pos = min((i for i, c in enumerate(comps) if any(n.lower() in c for n in names + [company])), default=99)
        aff = node_affinity(index.nodes[nid], f"{company} {ticker} {fl.get('description', '')}")
        return (-aff, pos, len(comps), nid)
    node_ids.sort(key=rank)
    nid = node_ids[0]
    form = (fl.get("form") or "").upper()
    if cand.get("readable_sec"):
        title = sec_readable_title(fl)
        raw = clean_text(fl.get("title") or fl.get("description") or "")
        headline = raw.split(" · ", 1)[1].strip() if " · " in raw else ""
        parts = [f"{company} 于 {fl.get('filing_date')} 向美国 SEC 提交 {form} 文件"]
        if fl.get("report_date") and fl.get("report_date") != fl.get("filing_date"):
            parts.append(f"报告期/事件日 {fl.get('report_date')}")
        if headline:
            parts.append(f"原文标题：{headline}")
        return {
            "nodeId": nid,
            "title": title,
            "summary": "，".join(parts) + "。",
            "type": "代表公司动态",
            "score": 9.0,
            "labels": [ticker],
        }
    items = parse_sec_items(fl.get("description", ""))
    form_zh = SEC_FORM_ZH.get(form, form)
    title = f"{company}（{ticker}）向 SEC 提交{form_zh}"
    parts = [f"{company} 于 {fl.get('filing_date')} 向美国 SEC 提交 {form} 文件"]
    if fl.get("report_date") and fl.get("report_date") != fl.get("filing_date"):
        parts.append(f"报告期/事件日 {fl.get('report_date')}")
    item_txt = "、".join(f"{i} {SEC_ITEM_ZH.get(i, i)}" for i in items) if items else ""
    if item_txt:
        parts.append(f"涉及事项：{item_txt}")
    summary = "，".join(parts) + "。"
    return {
        "nodeId": nid,
        "title": title,
        "summary": summary,
        "type": "代表公司动态",
        "score": 9.0,
        "labels": [ticker],
    }


# ---------------------------------------------------------------------------
# 生成更新包
# ---------------------------------------------------------------------------
def truncate(s: str, n: int) -> str:
    s = s.strip()
    if len(s) <= n:
        return s
    cut = s[:n]
    m = max(cut.rfind("。"), cut.rfind(". "), cut.rfind("；"))
    if m > n * 0.5:
        return cut[: m + 1]
    return cut.rstrip() + "…"


def build_operation(cand: dict, node: dict, title: str, summary: str, sig_type: str) -> dict:
    node_name = node.get("name", "")
    return {
        "op": "append_signal",
        "date": cand["date"],
        "trackId": node["trackId"],
        "nodeId": node["nodeId"],
        "type": sr.SIGNAL_TYPE_TO_LEGACY_TYPE.get(sig_type, "代表公司动态"),
        "signal_type": sig_type if sig_type in sr.SIGNAL_TYPES else "",
        "title": truncate(title, 120),
        "summary": truncate(summary or title, 220),
        "sourceName": cand["source_name"],
        "sourceUrl": cand["url"],
        "impact": f"自动关联至「{node_name}」节点，供产业链跟踪参考；事实以原文为准。",
        "contributor": CONTRIBUTOR,
    }


def existing_node_counts(atlas_dir: Path) -> dict[str, int]:
    """统计本脚本此前已写入各节点的信号数，使每节点上限跨轮次生效（保证重复运行不再追加）。"""
    counts: dict[str, int] = {}
    try:
        data = load_json_file(Path(atlas_dir) / "data" / "updates.json")
        for sig in data.get("signals", []) or []:
            if str(sig.get("contributor", "")).startswith(CONTRIBUTOR):
                counts[sig.get("nodeId", "")] = counts.get(sig.get("nodeId", ""), 0) + 1
    except Exception:
        pass
    return counts


STOP_TOKENS = {
    "the", "and", "for", "says", "said", "will", "with", "that", "this", "from", "are", "has", "have", "its",
    "how", "why", "what", "new", "into", "after", "over", "about", "more", "than", "their", "they", "was",
    "but", "not", "can", "could", "would", "been", "were", "who", "all", "out", "now", "may", "amid",
    "半导体", "产业", "产品", "公司", "市场", "发布", "消息", "表示", "机构", "预测", "有望", "行业", "技术",
}


def content_tokens(text: str) -> set[str]:
    t = clean_text(text).lower()
    out = set(re.findall(r"[a-z][a-z0-9\-]{2,}|\d+(?:\.\d+)?%?", t))
    for seg in re.findall(r"[\u4e00-\u9fff]+", t):
        out |= {seg[k:k + 2] for k in range(len(seg) - 1)}
    return {x for x in out if x not in STOP_TOKENS}


def days_apart(a: str, b: str) -> int:
    try:
        return abs((dt.date.fromisoformat(a) - dt.date.fromisoformat(b)).days)
    except Exception:
        return 999


def same_event(a: dict, b: dict) -> bool:
    """同一事件的不同媒体转载：同一节点、日期相近、标题+摘要特征词重合度高且共享具体数字。"""
    if a.get("nodeId") and b.get("nodeId") and a["nodeId"] != b["nodeId"]:
        return False
    if days_apart(a.get("date", ""), b.get("date", "")) > 3:
        return False
    A, B = a["tokens"], b["tokens"]
    if not A or not B:
        return False
    shared = A & B
    if len(shared) / min(len(A), len(B)) < 0.27:
        return False
    return any(re.search(r"\d", x) for x in shared)


def make_record(title: str, summary: str, url: str, date: str, node_id: str) -> dict:
    return {
        "url": normalize_url(url or ""),
        "title": norm_title(title or ""),
        "date": date or "",
        "nodeId": node_id or "",
        "tokens": content_tokens(f"{title or ''} {summary or ''}"),
    }


def existing_atlas_records(atlas_dir: Path, feed_summaries: dict[str, str] | None = None) -> list[dict]:
    """图谱已有信号：data/updates.json + inbox/*.json + inbox/processed/*.json。"""
    atlas = Path(atlas_dir)
    recs: list[dict] = []

    def take(op):
        if not isinstance(op, dict) or op.get("op", "append_signal") != "append_signal":
            return
        url = op.get("sourceUrl", "")
        # 入库时摘要会被截断到 220 字；若原文仍在通事 feed 中，用完整摘要做事件级去重更准确
        summary = (feed_summaries or {}).get(normalize_url(url)) or op.get("summary", "")
        recs.append(make_record(op.get("title", ""), summary, url, op.get("date", ""), op.get("nodeId", "")))

    try:
        for sig in load_json_file(atlas / "data" / "updates.json").get("signals", []) or []:
            take(sig)
    except Exception:
        pass
    for fp in sorted((atlas / "inbox").glob("*.json")) + sorted((atlas / "inbox" / "processed").glob("*.json")):
        try:
            d = load_json_file(fp)
        except Exception:
            continue
        ops = d.get("operations") if isinstance(d, dict) and "operations" in d else (d if isinstance(d, list) else [d])
        for op in ops or []:
            take(op)
    return recs


def is_duplicate_record(rec: dict, existing: list[dict]) -> bool:
    for ex in existing:
        if rec["url"] and ex["url"] and rec["url"] == ex["url"]:
            return True
        if title_similar(rec["title"], ex["title"]) and days_apart(rec["date"], ex["date"]) <= 7:
            return True
        if same_event(rec, ex):
            return True
    return False


def select_matches(cands: list[dict], index: NodeIndex, min_score: float, max_items: int,
                   max_per_node: int, include_low_signal_sec: bool, atlas_dir: Path,
                   sensitive: list[str], count_existing_per_node: bool = True) -> tuple[list[dict], dict]:
    stats = {"scanned": len(cands), "matched": 0, "already_in_atlas": 0, "sensitive_skipped": 0}
    feed_summaries = {normalize_url(c["url"]): c["summary"] for c in cands if c.get("summary")}
    existing = existing_atlas_records(atlas_dir, feed_summaries)
    picked = []
    for cand in cands:
        if cand["kind"] != "sec" and is_weak_signal(cand.get("title", ""), cand.get("summary", "")):
            stats["weak_skipped"] = stats.get("weak_skipped", 0) + 1
            continue
        if cand["kind"] == "sec":
            m = map_sec(cand, index, include_low_signal_sec)
            if not m:
                continue
            node = index.nodes[m["nodeId"]]
            classified, _why = sr.classify_signal_type(m["title"], m["summary"], (cand.get("filing") or {}).get("event_type"))
            if not classified:
                stats["hard_rejected"] = stats.get("hard_rejected", 0) + 1
                continue
            op = build_operation(cand, node, m["title"], m["summary"], classified)
            admit = sr.admit_new_signal(op, sr.load_keyword_index({"nodes": list(index.nodes.values())}))
            if not admit["ok"]:
                stats["hard_rejected"] = stats.get("hard_rejected", 0) + 1
                continue
            picked.append({"op": op, "score": m["score"], "labels": m["labels"], "kind": "sec", "date": cand["date"],
                           "full_summary": m["summary"]})
            continue
        res = score_candidate(cand, index)
        if not res or not passes_threshold(cand, res, min_score):
            continue
        node = index.nodes[res["nodeId"]]
        summary = cand["summary"]
        if cand["kind"] == "video" and summary:
            summary = re.sub(r"\(\d{1,2}:\d{2}(?::\d{2})?\)", " ", summary)
            summary = re.sub(r"\s+", " ", summary).strip()
        if cand["kind"] == "paper" and summary:
            summary = "论文摘要：" + summary
        classified, _why = sr.classify_signal_type(cand["title"], cand["summary"])
        if not classified:
            stats["hard_rejected"] = stats.get("hard_rejected", 0) + 1
            continue
        op = build_operation(cand, node, cand["title"], summary, classified)
        admit = sr.admit_new_signal(
            op,
            sr.load_keyword_index({"nodes": list(index.nodes.values())}),
            source_title=cand["title"],
            source_summary=cand["summary"],
        )
        if not admit["ok"]:
            stats["hard_rejected"] = stats.get("hard_rejected", 0) + 1
            continue
        picked.append({"op": op, "score": res["score"], "labels": res["labels"], "kind": cand["kind"], "date": cand["date"],
                       "full_summary": summary})

    stats["matched"] = len(picked)
    # 过滤已入库 & 敏感词
    fresh = []
    for p in picked:
        op = p["op"]
        rec = make_record(op["title"], p.get("full_summary") or op.get("summary", ""), op["sourceUrl"], op["date"], op["nodeId"])
        if is_duplicate_record(rec, existing):
            stats["already_in_atlas"] += 1
            continue
        if contains_sensitive(op, sensitive):
            stats["sensitive_skipped"] += 1
            continue
        p["rec"] = rec
        fresh.append(p)

    # 同一标题不同 URL 的转载去重
    seen_recs: list[dict] = []
    dedup = []
    for p in sorted(fresh, key=lambda x: (-x["score"], x["date"]), reverse=False):
        if is_duplicate_record(p["rec"], seen_recs):
            continue
        seen_recs.append(p["rec"])
        dedup.append(p)

    # 每节点上限 + 每轮上限（按分数优先，其次日期新）
    dedup.sort(key=lambda x: (x["score"], x["date"]), reverse=True)
    per_node: dict[str, int] = existing_node_counts(atlas_dir) if count_existing_per_node else {}
    final = []
    for p in dedup:
        nid = p["op"]["nodeId"]
        if per_node.get(nid, 0) >= max_per_node:
            continue
        if len(final) >= max_items:
            break
        per_node[nid] = per_node.get(nid, 0) + 1
        final.append(p)
    final.sort(key=lambda x: x["date"], reverse=True)
    stats["selected"] = len(final)
    return final, stats


def write_package(atlas_dir: Path, selected: list[dict], mode: str) -> Path:
    inbox = Path(atlas_dir) / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    ops = [p["op"] for p in selected]
    digest = hashlib.sha1(json.dumps([o["sourceUrl"] for o in ops], ensure_ascii=False).encode()).hexdigest()[:8]
    stamp = shanghai_now().strftime("%Y%m%d_%H%M%S_%f")
    path = inbox / f"tongshi_{stamp}_{digest}.json"
    pkg = {
        "generatedBy": "hardtech-atlas/scripts/sync_from_tongshi.py",
        "generatedAt": shanghai_now().strftime("%Y-%m-%d %H:%M") + " (Asia/Shanghai)",
        "mode": mode,
        "operations": ops,
    }
    path.write_text(json.dumps(pkg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def run_ingest(atlas_dir: Path, pkg: Path, quiet: bool) -> int:
    script = Path(atlas_dir) / "scripts" / "ingest_update.py"
    cmd = [sys.executable, str(script), str(pkg)]
    if quiet:
        cmd.append("--quiet")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.stdout.strip() and not quiet:
        print(res.stdout.strip())
    if res.returncode != 0:
        print(res.stderr.strip() or res.stdout.strip(), file=sys.stderr)
    return res.returncode


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="HardTech Atlas ← 通事资讯站 零消耗自动同步（纯标准库）")
    ap.add_argument("--feed-url", default=DEFAULT_FEED_URL, help="通事 feeds.json 地址")
    ap.add_argument("--feed-file", default=None, help="改用本地 feeds.json（调试用）")
    ap.add_argument("--sec-url", default=DEFAULT_SEC_URL, help="通事 sec_cache.json 地址（可选）")
    ap.add_argument("--sec-file", default=None,
                    help="旧版回退：本地 sec_cache.json（仅当 feeds.json 不含 macro_calendar.sec_filings 时使用）")
    ap.add_argument("--no-sec", action="store_true", help="不处理 SEC 公告")
    ap.add_argument("--max-items", type=int, default=10, help="每轮最多入库条数")
    ap.add_argument("--max-per-node", type=int, default=3, help="每轮每个节点最多入库条数")
    ap.add_argument("--min-score", type=float, default=4.3, help="最低匹配置信度分数")
    ap.add_argument("--max-age-days", type=int, default=10, help="只看最近 N 天的资讯（0 为不限）")
    ap.add_argument("--sec-days", type=int, default=7, help="SEC 公告最大回溯天数")
    ap.add_argument("--dry-run", action="store_true", help="只打印匹配结果，不写 inbox、不入库")
    ap.add_argument("--show-matched", action="store_true", help="dry-run 时列出全部命中（含已入库）")
    ap.add_argument("--quiet", action="store_true", help="静默模式")
    ap.add_argument("--china-file", default=None, help="本地 china_hardtech.json（默认优先本地通事目录，否则从云端拉取）")
    ap.add_argument("--no-growth", action="store_true", help="跳过自主生长引擎（生态标的映射与巨潮/SEC 公告入库）")
    return ap


def verify_outputs(atlas: Path) -> list[str]:
    errs = []
    data = atlas / "data"
    for p in [data / "updates.json", data / "manifest.json", data / "node_keywords.json"] + sorted((data / "tracks").glob("*.json")):
        try:
            json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{p.relative_to(atlas)}: invalid JSON ({exc})")
    try:
        txt = (data / "bundle.js").read_text(encoding="utf-8")
        bundle = json.loads(txt.split("=", 1)[1].strip().rstrip(";").strip())
        if "manifest" not in bundle or "updates" not in bundle:
            errs.append("data/bundle.js: missing manifest/updates")
    except Exception as exc:  # noqa: BLE001
        errs.append(f"data/bundle.js: invalid ({exc})")
    leftover = list((atlas / "inbox").glob("*.json"))
    if leftover:
        errs.append(f"{len(leftover)} unprocessed file(s) left in inbox/")
    terms = load_sensitive_terms(atlas)
    for p in [data / "updates.json", data / "bundle.js", data / "manifest.json"]:
        if contains_sensitive(p.read_text(encoding="utf-8"), terms):
            errs.append(f"{p.name}: sensitive term detected")
    return errs


LOCAL_TONGSHI_DATA = Path("/workspace/projects/tongshi-tube/data")
RAW_TONGSHI = "https://raw.githubusercontent.com/HAO-qi-kk/tongshi-tube/main/data/"


def load_china_hardtech(args):
    """本地调试优先读本地通事目录；云端（GITHUB_ACTIONS）从 raw.githubusercontent 拉取，失败回退 Pages 与本地。"""
    if args.china_file:
        return load_json_file(Path(args.china_file))
    if args.feed_file:
        sibling = Path(args.feed_file).resolve().parent / "china_hardtech.json"
        if sibling.exists():
            return load_json_file(sibling)
    local = LOCAL_TONGSHI_DATA / "china_hardtech.json"
    if local.exists() and not os.environ.get("GITHUB_ACTIONS"):
        try:
            return load_json_file(local)
        except Exception:  # noqa: BLE001
            pass
    for u in (RAW_TONGSHI + "china_hardtech.json", "https://hao-qi-kk.github.io/tongshi-tube/data/china_hardtech.json"):
        try:
            return fetch_json(u, retries=2)
        except Exception:  # noqa: BLE001
            continue
    if local.exists():
        return load_json_file(local)
    return None


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    atlas = DEFAULT_ATLAS
    kw_path = atlas / "data" / "node_keywords.json"
    if not kw_path.exists():
        print(f"ERROR: missing {kw_path}", file=sys.stderr)
        return 2
    say = (lambda *a: None) if args.quiet else print
    try:
        index = NodeIndex(load_json_file(kw_path))
        if args.feed_file:
            feeds = load_json_file(Path(args.feed_file))
        else:
            try:
                feeds = fetch_json(RAW_TONGSHI + "feeds.json") if args.feed_url == DEFAULT_FEED_URL else fetch_json(args.feed_url)
            except Exception:  # noqa: BLE001
                feeds = fetch_json(args.feed_url)
        sec = None
        if not args.no_sec and readable_sec_filings(feeds) is None:
            try:
                if args.sec_file:
                    sec = load_json_file(Path(args.sec_file))
                elif args.feed_file:
                    local_sec = Path(args.feed_file).resolve().parent / "sec_cache.json"
                    sec = load_json_file(local_sec) if local_sec.exists() else fetch_json(args.sec_url, retries=2)
                else:
                    sec = fetch_json(args.sec_url, retries=2)
            except Exception as exc:  # noqa: BLE001
                say(f"WARN: SEC cache unavailable, skipping SEC ({type(exc).__name__})")
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: failed to load inputs: {exc}", file=sys.stderr)
        return 2
    if not isinstance(feeds, dict) or not isinstance(feeds.get("items"), list):
        print("ERROR: unexpected feed format (missing items[])", file=sys.stderr)
        return 2

    sensitive = load_sensitive_terms(atlas)
    cands = collect_candidates(feeds, sec, args.sec_days, args.max_age_days)
    selected, stats = select_matches(cands, index, args.min_score, args.max_items, args.max_per_node,
                                     False, atlas, sensitive, count_existing_per_node=False)
    tag = "[DRY-RUN] " if args.dry_run else ""
    say(f"{tag}feed updated {feeds.get('updated_at_shanghai', '?')} (UTC+8) · scanned {stats['scanned']} · "
        f"matched {stats['matched']} · already in atlas {stats['already_in_atlas']} · weak skipped {stats.get('weak_skipped', 0)} · "
        f"sensitive skipped {stats['sensitive_skipped']} · hard rejected {stats.get('hard_rejected', 0)} · selected {stats['selected']}")
    for p in selected:
        op = p["op"]
        say(f"  + [{p['kind']}] {p['score']:.1f} {op['date']} {op['trackId']}/{op['nodeId']} <{op['type']}> "
            f"{op['title'][:80]} | 命中: {', '.join(p['labels'][:5])}")

    if args.dry_run:
        if args.show_matched:
            existing = existing_atlas_records(atlas, {normalize_url(c["url"]): c["summary"] for c in cands if c.get("summary")})
            say(f"{tag}all matched candidates (incl. already ingested):")
            for cand in cands:
                if cand["kind"] == "sec":
                    m = map_sec(cand, index, False)
                    if m:
                        say(f"    · sec   {m['nodeId']:<24} {m['title'][:80]}")
                    continue
                res = score_candidate(cand, index)
                if res and passes_threshold(cand, res, args.min_score):
                    dup = is_duplicate_record(make_record(cand["title"], cand["summary"], cand["url"], cand["date"], res["nodeId"]), existing)
                    say(f"    · {cand['kind']:<5} {cand['category']:<14} {res['nodeId']:<24} score={res['score']:<5} "
                        f"{'[in atlas] ' if dup else '[NEW] '}{cand['title'][:80]} <= {', '.join(res['labels'][:4])}")
        return 0

    if selected:
        pkg = write_package(atlas, selected, "github-actions")
        say(f"wrote package: {pkg.relative_to(atlas)}")
        rc = run_ingest(atlas, pkg, args.quiet)
        if rc != 0:
            return 1

    if not args.no_growth:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import growth_engine
            china = load_china_hardtech(args)
            if china is None:
                say("WARN: china_hardtech.json unavailable; growth engine skipped.")
            else:
                growth_engine.run_growth(atlas, china, feeds, dry_run=False, quiet=args.quiet)
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR: growth engine failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        res = subprocess.run([sys.executable, str(atlas / "scripts" / "sync_bundle.py")], capture_output=True, text=True)
        if res.returncode != 0:
            print(f"ERROR: sync_bundle.py failed: {res.stderr}", file=sys.stderr)
            return 1
        say(res.stdout.strip())

    errs = verify_outputs(atlas)
    if errs:
        for e in errs:
            print("ERROR:", e, file=sys.stderr)
        return 1
    say(f"done: +{len(selected)} signal(s); data files valid.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
