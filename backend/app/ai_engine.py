"""AI 研判引擎。

两级策略：
1. 优先调用外部大模型（OpenAI 兼容接口；优先使用管理端当前启用的 LLM 提供方，
   未配置时兼容环境变量 AI_API_KEY、AI_BASE_URL 和 AI_MODEL，ai_mode = "llm"）；
2. 未配置或调用失败时，使用本地规则引擎兜底（ai_mode = "fallback"），保证离线可用。

规则引擎只做「分类 / 定级 / 生成事件卡」，派单部门与时限仍由 rules.py 的确定性规则给出。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import config
from .services import llm_provider


@dataclass
class AnalysisResult:
    category: str
    severity: str
    title: str
    severity_reason: str
    summary: str
    hazards: List[str] = field(default_factory=list)
    actions: List[str] = field(default_factory=list)
    guideline_refs: List[str] = field(default_factory=list)
    ai_mode: str = "fallback"
    matched_keywords: List[str] = field(default_factory=list)
    risk: Optional[Dict[str, object]] = None
    plan: Optional[Dict[str, object]] = None
    advice: Optional[Dict[str, object]] = None
    recommendation: Optional[Dict[str, object]] = None
    temp_guide: Optional[Dict[str, object]] = None


# ---------------------------------------------------------------------------
# 预案知识库（guideline_refs 的来源）
# ---------------------------------------------------------------------------
GUIDELINES: Dict[str, dict] = {
    "fire": {
        "ref": "YJ-01",
        "name": "《校园消防通道与疏散设施管理办法》",
        "risks": ["杂物占用疏散通道", "可燃物堆积遇明火易蔓延", "影响紧急疏散与救援"],
        "actions": ["立即清理现场杂物，恢复通道畅通", "设置禁止堆放警示标识", "当日复查并拍照留档"],
    },
    "electric": {
        "ref": "YJ-02",
        "name": "《校园用电安全管理规定》",
        "risks": ["存在触电风险", "线路过载易引发电气火灾", "裸露带电部位可能造成短路"],
        "actions": ["立即断电并设置警示围挡", "安排持证电工检修或更换线缆", "检修完成后通电测试并拍照留档"],
    },
    "facility": {
        "ref": "YJ-05",
        "name": "《校舍设施设备维修管理办法》",
        "risks": ["设施损坏可能造成人员磕碰划伤", "部件松动存在脱落风险", "影响正常教学与通行"],
        "actions": ["设置警示标识并临时隔离危险区域", "通知维修人员到场加固或更换", "修复后复查并拍照留档"],
    },
    "environment": {
        "ref": "YJ-06",
        "name": "《校园环境卫生管理办法》",
        "risks": ["环境卫生问题影响师生健康", "地面湿滑易致人员跌倒", "易滋生蚊虫异味"],
        "actions": ["安排保洁人员到场清理", "设置“小心地滑”等警示标识", "清理完成后复查并拍照留档"],
    },
    "lab": {
        "ref": "YJ-03",
        "name": "《实验室安全管理办法》",
        "risks": ["存在化学品泄漏或灼伤风险", "气瓶/危险品存放不当易引发事故", "实验设备带病运行风险高"],
        "actions": ["立即停止相关实验并疏散无关人员", "按实验室应急处置规程处置泄漏物", "联系实验室管理中心专业排查并留档"],
    },
    "traffic": {
        "ref": "YJ-04",
        "name": "《校园道路交通安全管理办法》",
        "risks": ["道路设施缺陷易引发交通意外", "夜间照明不足影响通行安全", "占道行为阻碍消防与应急车辆通行"],
        "actions": ["设置警示锥桶并临时管控现场", "安排维修人员到场修复", "恢复通行后复查并拍照留档"],
    },
    "other": {
        "ref": "YJ-07",
        "name": "《校园安全隐患排查治理通则》",
        "risks": ["隐患类别不明确，需人工复核", "可能影响师生正常学习生活", "存在进一步扩大的可能"],
        "actions": ["安排专人到场核实情况", "根据现场情况确定责任部门", "处理完成后复查并拍照留档"],
    },
}

# ---------------------------------------------------------------------------
# 关键词词表：category -> [(关键词, 权重)]
# ---------------------------------------------------------------------------
CATEGORY_KEYWORDS: Dict[str, List[Tuple[str, float]]] = {
    "fire": [
        ("消防通道", 5), ("疏散通道", 5), ("安全出口", 5), ("灭火器", 5), ("消防栓", 5),
        ("消火栓", 5), ("防火门", 4), ("烟感", 4), ("喷淋", 4), ("疏散指示", 4),
        ("应急照明", 3), ("应急灯", 3), ("易燃", 4), ("纸箱", 3), ("杂物", 2),
        ("堵塞", 2), ("堆放", 2), ("明火", 4), ("烟头", 3), ("香烛", 3), ("安全通道", 5),
    ],
    "electric": [
        ("电线", 5), ("插座", 5), ("插排", 5), ("配电箱", 5), ("漏电", 6), ("触电", 6),
        ("裸露", 4), ("私拉", 5), ("飞线", 5), ("充电", 3), ("电闸", 4), ("灯管", 3),
        ("灯具", 2), ("指示灯", 3), ("灯不亮", 4), ("短路", 5), ("电瓶", 4), ("电池", 2),
        ("变压器", 4), ("电缆", 3), ("跳闸", 4), ("电气", 3), ("电源", 2), ("电表", 3),
    ],
    "facility": [
        ("桌椅", 4), ("门窗", 4), ("玻璃", 3), ("护栏", 5), ("扶手", 4), ("电梯", 5),
        ("水管", 4), ("水龙头", 3), ("漏水", 2), ("瓷砖", 3), ("墙体", 3), ("墙面", 3),
        ("天花板", 4), ("吊顶", 4), ("门锁", 3), ("合页", 3), ("松动", 2), ("楼梯", 2),
        ("台阶", 3), ("脱落", 4), ("倒塌", 5), ("雨棚", 3), ("座椅", 2), ("篮球架", 4),
        ("健身器材", 4), ("空调", 2), ("风扇", 3), ("饮水机", 3), ("洗手池", 3),
        ("水压", 2), ("下水道", 2), ("地砖", 3), ("木门", 3), ("铁门", 3),
    ],
    "environment": [
        ("垃圾", 5), ("垃圾桶", 4), ("异味", 4), ("臭味", 4), ("积水", 4), ("污水", 4),
        ("卫生", 3), ("落叶", 3), ("油烟", 4), ("油污", 4), ("发霉", 3), ("蟑螂", 4),
        ("蚊虫", 3), ("乱扔", 3), ("餐厨", 4), ("脏乱", 4), ("污渍", 3), ("灰尘", 2),
        ("潮湿", 2), ("霉味", 3),
    ],
    "lab": [
        ("化学品", 6), ("试剂", 5), ("危化品", 6), ("气瓶", 6), ("通风橱", 5),
        ("实验台", 4), ("离心机", 4), ("仪器", 2), ("实验室", 3), ("废液", 5),
        ("灼伤", 5), ("强酸", 5), ("强碱", 5), ("酒精灯", 4), ("样本", 2), ("烘箱", 4),
        ("灭菌锅", 4), ("生物安全", 5), ("气体泄漏", 6),
    ],
    "traffic": [
        ("井盖", 5), ("路面", 4), ("道路", 3), ("减速带", 4), ("违停", 4), ("车辆", 2),
        ("占道", 4), ("路灯", 5), ("信号灯", 4), ("反光镜", 4), ("斑马线", 4),
        ("机动车", 2), ("电动车停放", 4), ("停车", 2), ("坡道", 3), ("路障", 3),
        ("通行", 2), ("车道", 3),
    ],
    "other": [("其他", 1)],
}

# 严重度关键词
HIGH_WORDS = [
    "起火", "着火", "明火", "冒烟", "浓烟", "漏电", "触电", "爆炸", "坍塌", "倒塌",
    "坠落", "脱落", "危化品", "泄漏", "强酸", "强碱", "气瓶", "无法通行", "完全堵死",
    "燃气", "煤气", "漏气", "燃烧", "冒火花", "打火", "断裂", "悬空", "即将掉落",
    "灼伤", "严重", "高压", "汽油", "昏迷", "晕倒", "漏电保护",
]
MEDIUM_WORDS = [
    "松动", "破损", "损坏", "老化", "裸露", "积水", "湿滑", "堵塞", "占用", "堆放",
    "开裂", "裂缝", "倾斜", "失灵", "不亮", "渗水", "漏水", "异味", "油污", "遮挡",
    "锈蚀", "缺失", "不足", "违停", "占道", "失效", "过期", "异常", "发热", "摇晃",
    "脱落", "短路", "跳闸", "堵塞", "无盖", "塌陷", "凹陷", "私拉", "飞线", "违规充电",
    "充电", "裸露", "失效", "摇晃", "晃动", "刺痛", "刺鼻",
]

# 标题模板：(必须包含的任一词, 可选辅助词, 标题)
_TITLE_RULES: List[Tuple[Tuple[str, ...], Tuple[str, ...], str]] = [
    (("消防通道", "疏散通道", "安全出口", "楼梯口", "通道"), ("杂物", "纸箱", "堆放", "堵塞", "占用", "堆"), "消防通道被杂物堵塞"),
    (("灭火器",), ("过期", "失效", "缺失", "损坏", "无"), "灭火器失效或缺失"),
    (("消防栓", "消火栓"), (), "消防栓异常"),
    (("防火门",), (), "防火门损坏或被阻挡"),
    (("电线", "插排", "插座", "电缆"), ("裸露", "私拉", "老化", "发热", "破损", "飞线", "烧"), "电线裸露/私拉乱接"),
    (("配电箱",), (), "配电箱存在安全隐患"),
    (("插座", "插排"), ("松动", "损坏", "冒火花", "烧"), "插座损坏或松动"),
    (("电动车", "电瓶", "电池"), ("充电", "楼道", "室内"), "电动车违规充电"),
    (("路灯",), ("不亮", "坏", "闪烁", "损坏"), "校园路灯不亮"),
    (("灯管", "灯具", "指示灯", "应急灯", "应急照明"), ("不亮", "坏", "闪", "缺失"), "照明灯具损坏不亮"),
    (("护栏", "扶手"), ("松动", "破损", "断裂", "缺失"), "护栏松动存在坠落风险"),
    (("玻璃", "门窗"), ("碎裂", "破损", "晃动", "脱落", "松动"), "门窗玻璃破损"),
    (("天花板", "吊顶"), ("脱落", "开裂", "漏水", "下垂"), "天花板吊顶松脱"),
    (("井盖",), ("破损", "缺失", "松动", "塌陷", "下沉"), "井盖破损或缺失"),
    (("路面", "道路", "地砖", "地砖"), ("破损", "塌陷", "坑", "积水", "开裂"), "路面破损/塌陷"),
    (("减速带", "路障", "护栏"), ("损坏", "缺失", "松动"), "道路设施损坏"),
    (("违停", "占道", "车辆"), ("消防通道", "通道", "路口"), "车辆违停占用通道"),
    (("垃圾", "垃圾桶"), ("满", "溢", "未清", "堆放", "随意"), "垃圾未及时清运"),
    (("积水", "湿滑"), ("地面", "滑", "摔倒", "滑倒"), "地面积水湿滑"),
    (("积水", "污水"), (), "地面积水/污水外溢"),
    (("异味", "臭味", "油烟", "油污"), (), "区域异味/油污问题"),
    (("化学品", "试剂", "危化品", "废液"), ("泄漏", "倾倒", "洒", "未分类", "乱放"), "实验室化学品泄漏/存放不当"),
    (("气瓶",), ("未固定", "倾倒", "泄漏", "过期", "混放"), "实验室气瓶存放不规范"),
    (("通风橱",), ("故障", "不排风", "损坏", "失灵"), "通风橱运行异常"),
    (("漏水", "水管", "水龙头", "渗水"), (), "水管漏水/渗水"),
    (("电梯",), ("故障", "困人", "异响", "停运"), "电梯故障"),
    (("桌椅", "课桌", "座椅", "椅子"), ("损坏", "松动", "破损", "摇晃"), "桌椅损坏松动"),
    (("门锁", "合页", "门"), ("坏", "损坏", "松动", "无法"), "门锁/合页损坏"),
    (("空调", "风扇"), ("坏", "不转", "漏水", "故障", "异响"), "空调/风扇故障"),
]


def _count_hits(text: str, words: List[str]) -> List[str]:
    return [w for w in words if w in text]


def _score_categories(text: str) -> Dict[str, float]:
    scores: Dict[str, float] = {}
    for cat, pairs in CATEGORY_KEYWORDS.items():
        score = 0.0
        for kw, weight in pairs:
            if kw in text:
                score += weight
        if score > 0:
            scores[cat] = score
    return scores


def _pick_title(text: str, category: str, top_keywords: List[str]) -> str:
    for must, aux, title in _TITLE_RULES:
        if any(k in text for k in must):
            if not aux or any(a in text for a in aux):
                return title
    for must, _aux, title in _TITLE_RULES:
        if any(k in text for k in must):
            return title
    label = {"fire": "消防", "electric": "用电", "facility": "设施", "environment": "环境卫生",
             "lab": "实验室", "traffic": "道路通行", "other": "校园"}[category]
    kw = top_keywords[0] if top_keywords else ""
    return f"{label}隐患：{kw}" if kw else f"{label}安全隐患"


def _severity_reason(category: str, severity: str, high_hits: List[str], medium_hits: List[str],
                     top_kw: str) -> str:
    tail = {
        "fire": "若遇明火或应急疏散时极易造成严重后果",
        "electric": "存在触电或引发电气火灾的风险",
        "facility": "位于师生活动区域，易造成磕碰或坠落伤害",
        "environment": "影响校园环境卫生，可能造成人员滑倒或滋生蚊虫",
        "lab": "涉及实验室危化品/设备，处置不当可能造成人身伤害",
        "traffic": "位于校园道路，易引发交通事故或阻碍应急通行",
        "other": "情况需进一步核实，暂按兜底规则定级",
    }[category]
    if severity == "high":
        kw = "、".join(high_hits[:2]) if high_hits else (top_kw or "高风险特征")
        return f"存在“{kw}”等高风险特征，{tail}"
    if severity == "medium":
        kw = "、".join(medium_hits[:2]) if medium_hits else (top_kw or "一定风险特征")
        return f"存在“{kw}”等情况，{tail}"
    return f"暂未发现明显高风险特征，{tail}，建议尽快处理"


def analyze_rule_based(description: str, building_name: str = "", location_detail: str = "") -> AnalysisResult:
    """本地规则引擎（兜底）。"""
    text = f"{description} {location_detail}".strip()
    scores = _score_categories(text)
    if scores:
        category = max(scores.items(), key=lambda kv: kv[1])[0]
    else:
        category = "other"

    high_hits = _count_hits(text, HIGH_WORDS)
    medium_hits = _count_hits(text, MEDIUM_WORDS)
    if high_hits:
        severity = "high"
    elif medium_hits:
        severity = "medium"
    else:
        severity = "low"

    # 特定语义修正
    if category == "lab" and any(k in text for k in ("泄漏", "洒", "倾倒", "灼伤")):
        severity = "high"
    if category == "fire" and any(k in text for k in ("通道", "出口", "楼梯")) and \
            any(k in text for k in ("堵", "占", "堆", "塞")):
        severity = "high"
    if category == "other":
        severity = "low"

    top_pairs = sorted(CATEGORY_KEYWORDS.get(category, []), key=lambda kv: -kv[1])
    top_keywords = [kw for kw, _w in top_pairs if kw in text][:3]
    title = _pick_title(text, category, top_keywords)
    reason = _severity_reason(category, severity, high_hits, medium_hits,
                              top_keywords[0] if top_keywords else description[:8])

    g = GUIDELINES[category]
    risks: List[str] = [g["risks"][0]]
    if "纸箱" in text or "杂物" in text:
        risks.append("纸箱等属可燃物，遇明火易迅速蔓延")
    if "积水" in text or "湿滑" in text or "地面" in text:
        risks.append("地面湿滑，过往人员易跌倒")
    if "电" in text and category == "electric":
        risks.append("带电部位裸露，存在触电风险")
    if category == "lab":
        risks.append("实验室人员密集、仪器贵重，事故影响面大")
    if category == "traffic":
        risks.append("上下课高峰期人流车流交织，易发生碰撞")
    for r in g["risks"][1:]:
        if len(risks) >= 3:
            break
        if r not in risks:
            risks.append(r)

    loc = f"{building_name}{location_detail}".strip()
    summary = f"{loc}：{description.strip().rstrip('。')}。" if loc else f"{description.strip().rstrip('。')}。"
    if not summary.endswith("。"):
        summary += "。"

    return AnalysisResult(
        category=category,
        severity=severity,
        title=title,
        severity_reason=reason,
        summary=summary,
        hazards=risks[:4],
        actions=list(g["actions"]),
        guideline_refs=[g["ref"]],
        ai_mode="fallback",
        matched_keywords=high_hits[:3] + [k for k in medium_hits if k not in high_hits][:3] + top_keywords[:2],
    )


# ---------------------------------------------------------------------------
# 可选：外部大模型
# ---------------------------------------------------------------------------
_LLM_SYSTEM = """你是校园安全隐患研判专家。根据用户提供的隐患描述，输出严格 JSON：
{"category":"fire|electric|facility|environment|lab|traffic|other",
 "severity":"high|medium|low",
 "title":"不超过20字的隐患标题",
 "severity_reason":"一句话定级理由",
 "summary":"一句话事件摘要",
 "hazards":["风险点1","风险点2"],
 "actions":["处置建议1","处置建议2","处置建议3"],
 "guideline_refs":["YJ-01"]}
预案编号对照：YJ-01消防 YJ-02用电 YJ-03实验室 YJ-04道路交通 YJ-05设施 YJ-06环境卫生 YJ-07其他。只输出 JSON。"""


_VALID_GUIDELINE_REFS = {g["ref"] for g in GUIDELINES.values()}


def _clean_text(value: object, fallback: str, max_len: int) -> str:
    """只接受标量文本；空值/非文本回退 fallback，并限制最大长度。"""
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        text = str(value).strip()
    else:
        text = ""
    if not text:
        text = fallback
    return text[:max_len]


def _clean_str_list(value: object, fallback: List[str], max_items: int,
                    allowed: Optional[set] = None) -> List[str]:
    """归一化 LLM 返回的字符串列表：必须是 list，过滤空值/非法类型/非白名单项，去重并限量。"""
    candidates = value if isinstance(value, list) else fallback
    out: List[str] = []
    for item in candidates:
        if not isinstance(item, (str, int, float)) or isinstance(item, bool):
            continue
        text = str(item).strip()
        if not text:
            continue
        if allowed is not None and text not in allowed:
            continue
        if text not in out:
            out.append(text)
        if len(out) >= max_items:
            break
    if out:
        return out
    # 兜底列表同样走一遍清洗，确保返回值始终为非空合法字符串列表
    fallback_out: List[str] = []
    for item in fallback:
        text = str(item).strip()
        if text and text not in fallback_out:
            fallback_out.append(text)
        if len(fallback_out) >= max_items:
            break
    return fallback_out


def _analyze_llm(description: str, building_name: str, location_detail: str,
                 conn=None) -> Optional[AnalysisResult]:
    try:
        import httpx

        provider = llm_provider.resolve_active_provider(conn)
        if provider is None:
            return None
        user_text = f"楼栋：{building_name}\n位置：{location_detail}\n描述：{description}"
        resp = httpx.post(
            llm_provider.chat_completions_url(provider),
            headers=llm_provider.chat_headers(provider),
            json={
                "model": provider["model"],
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": _LLM_SYSTEM},
                    {"role": "user", "content": user_text},
                ],
            },
            timeout=config.AI_TIMEOUT,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        content = re.sub(r"^```(?:json)?|```$", "", content.strip(), flags=re.MULTILINE).strip()
        data = json.loads(content)
        if not isinstance(data, dict):
            return None
        raw_category = data.get("category")
        category = raw_category if isinstance(raw_category, str) and raw_category in GUIDELINES else "other"
        severity = data.get("severity") if data.get("severity") in ("high", "medium", "low") else "medium"
        g = GUIDELINES[category]
        label = {"fire": "消防", "electric": "用电", "facility": "设施", "environment": "环境卫生",
                 "lab": "实验室", "traffic": "道路通行", "other": "校园"}[category]
        return AnalysisResult(
            category=category,
            severity=severity,
            title=_clean_text(data.get("title"), f"{label}安全隐患", 30),
            severity_reason=_clean_text(data.get("severity_reason"), "模型未给出详细定级理由", 200),
            summary=_clean_text(data.get("summary"), description.strip() or "校园安全隐患", 300),
            hazards=_clean_str_list(data.get("hazards"), list(g["risks"]), 4),
            actions=_clean_str_list(data.get("actions"), list(g["actions"]), 5),
            guideline_refs=_clean_str_list(data.get("guideline_refs"), [g["ref"]], 3,
                                           allowed=_VALID_GUIDELINE_REFS),
            ai_mode="llm",
        )
    except Exception:  # noqa: BLE001 - 任何 LLM 异常都退回规则引擎
        return None


def analyze(description: str, building_name: str = "", location_detail: str = "",
            conn=None) -> AnalysisResult:
    """对外统一入口：LLM 优先，失败/未配置则规则兜底。"""
    llm = _analyze_llm(description, building_name, location_detail, conn=conn)
    if llm is not None:
        return llm
    return analyze_rule_based(description, building_name, location_detail)
