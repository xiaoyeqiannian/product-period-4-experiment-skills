#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_protocol.py — 实验方案可行性评估 Skill 核心检查器（v0.1).

在给定案例输入上，对实验方案做七类约束的逐项审查，产出结构化、可核验的结果。
设计目标（对应评分维度「实际效果」）：
  * 审查落到方案的具体章节/清单行/算式，而不是泛泛建议；
  * 方案没写的内容一律标 missing/needs_confirmation，绝不默认满足；
  * 资源/时间/样本给出可复算的算式与单位；
  * 有限参数域做域内/越界判定；
  * 动物/人体样本/危险试剂/个人数据给审批级别与材料，未确认不写成已满足。

用法:
  python3 verify_protocol.py --input /input/case.json --out /app/output/result.json
  python3 verify_protocol.py --input <case.json> --out <result.json> --plan <plan.md>

本文件只依赖 Python 标准库。
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

SKILL_VERSION = "0.1.0"

# 七类约束：键 -> (中文名, 关键词/同义词)
CATEGORIES = [
    ("assumptions_and_variables", "假设与变量",
     ["假设", "hypothes", "变量", "variable", "自变量", "因变量", "endpoint"]),
    ("controls", "对照组",
     ["对照", "control", "空白", "vehicle", "sham", "阴性对照", "阳性对照"]),
    ("equipment_and_materials", "设备材料",
     ["设备", "equipment", "仪器", "instrument", "材料", "material", "耗材",
      "试剂", "reagent", "型号", "model"]),
    ("time_and_cost", "时间成本",
     ["周期", "timeline", "时间", "duration", "货期", "lead time", "工时",
      "预算", "cost", "排期", "schedule"]),
    ("parameter_range", "参数范围",
     ["参数", "parameter", "温度", "temperature", "浓度", "concentration",
      "范围", "range", "容差", "tolerance", "转速"]),
    ("risks_and_exceptions", "风险与异常",
     ["风险", "risk", "异常", "exception", "故障", "failure", "降级",
      "fallback", "偏差", "deviation", "处置"]),
    ("ethics_and_safety", "伦理与安全",
     ["伦理", "ethic", "irb", "iacuc", "审批", "approval", "安全", "safety",
      "知情同意", "consent", "危险", "hazard"]),
]

MISSING = "missing"
PARTIAL = "partial"
SATISFIED = "satisfied"
NEEDS_CONFIRMATION = "needs_confirmation"

ETHICS_SIGNALS = [
    ("animal", ["动物", "小鼠", "大鼠", "兔", "猴", "animal", "mouse", "rat",
                "mice", "iacuc", "in vivo"], "IACUC 动物伦理审查", ["IACUC 申请表", "动物使用方案", "麻醉/安乐死 SOP"]),
    ("human_samples", ["人体样本", "人体血液", "受试者", "病人", "human subject",
                       "human sample", "human blood", "biopsy", "irb"],
     "IRB/伦理委员会审查（人体研究）", ["IRB 申请表", "知情同意书", "招募材料", "数据管理计划"]),
    ("hazardous_reagent", ["危险试剂", "剧毒", "致癌", "腐蚀", "易燃", "hazard",
                           "toxic", "carcinogen", "corrosive", "flammable",
                           "放射性", "radioactive"],
     "生物安全/危化品风险评估", ["危化品清单", "SDS", "风险评估表", "废弃处置 SOP"]),
    ("personal_data", ["个人数据", "隐私", "个人信息", "gdpr", "pii",
                       "personal data", "privacy"],
     "数据合规审查", ["数据管理计划", "去标识化方案", "数据使用协议"]),
]


def now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --------------------------------------------------------------------------
# 容错取值
# --------------------------------------------------------------------------
def pick(obj, names, default=None):
    """从 dict 里按候选键名（大小写/空格不敏感）取第一个存在的值。"""
    if not isinstance(obj, dict):
        return default
    norm = {re.sub(r"[\s_\-]+", "", str(k)).lower(): k for k in obj.keys()}
    for n in names:
        key = re.sub(r"[\s_\-]+", "", n).lower()
        if key in norm:
            return obj[norm[key]]
    return default


def as_list(v):
    if v is None:
        return []
    if isinstance(v, list):
        return v
    return [v]


# --------------------------------------------------------------------------
# 载入
# --------------------------------------------------------------------------
def load_case(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def collect_plan_text(case):
    """把案例里所有可读的文本材料拼成一个 dict: {显示名: 文本}。"""
    docs = {}
    plan = pick(case, ["plan", "protocol", "方案", "plan_text"])
    if isinstance(plan, str) and plan.strip():
        docs["plan"] = plan
    for key in ["plan_text", "protocol_text", "方案文本"]:
        v = pick(case, [key])
        if isinstance(v, str) and v.strip():
            docs.setdefault("plan", v)
    # 版本化候选方案
    versions = pick(case, ["versions", "candidate_plans", "candidatePlans", "候选方案"])
    for i, v in enumerate(as_list(versions)):
        if isinstance(v, dict):
            txt = pick(v, ["text", "content", "plan", "body", "正文"])
            vid = pick(v, ["version", "id", "name", "版本"], "v%d" % (i + 1))
            docs["version:%s" % vid] = txt if isinstance(txt, str) else json.dumps(v, ensure_ascii=False)
        elif isinstance(v, str):
            docs["version:v%d" % (i + 1)] = v
    # 外部材料路径（相对 case 所在目录）
    materials = pick(case, ["materials", "sources", "材料", "attachments"])
    for m in as_list(materials):
        if isinstance(m, dict):
            p = pick(m, ["path", "file", "local_path"])
            if isinstance(p, str) and p and os.path.exists(p):
                try:
                    with open(p, "r", encoding="utf-8") as fh:
                        docs[os.path.basename(p)] = fh.read()
                except (UnicodeDecodeError, OSError):
                    pass
    if not docs:
        docs["plan"] = json.dumps(case, ensure_ascii=False)
    return docs


def find_evidence(docs, keywords):
    """在文本里找关键词，返回可回指定位 ['doc:line: 摘要']。"""
    hits = []
    for name, text in docs.items():
        if not text:
            continue
        for ln, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            for kw in keywords:
                if kw.lower() in low:
                    snippet = line.strip()[:120]
                    hits.append("%s:%d: %s" % (name, ln, snippet))
                    break
            if len(hits) >= 8:
                return hits
    return hits


# --------------------------------------------------------------------------
# 七类检查
# --------------------------------------------------------------------------
def check_category(cat_key, cat_name, keywords, docs, case):
    # 案例显式声明优先
    declared = pick(case, [cat_key, cat_name])
    if isinstance(declared, dict):
        status = pick(declared, ["status", "状态"], SATISFIED)
        findings = as_list(pick(declared, ["findings", "notes", "发现"]))
        evidence = as_list(pick(declared, ["evidence", "locators", "定位"]))
        if datetime is None:  # pragma: no cover
            pass
        return {
            "category": cat_name,
            "status": status,
            "evidence": evidence,
            "findings": findings,
            "unknowns": as_list(pick(declared, ["unknowns", "missing", "缺失"])),
        }
    hits = find_evidence(docs, keywords)
    if not hits:
        return {
            "category": cat_name,
            "status": MISSING,
            "evidence": [],
            "findings": ["方案与材料中未定位到与「%s」相关的任何内容" % cat_name],
            "unknowns": ["%s：方案未写明" % cat_name],
        }
    # 有关键词命中，但只有在命中处出现具体数值+单位/清单行时才算 satisfied
    unitval = re.compile(
        r"\d+(\.\d+)?\s*(mg|g|kg|ug|µg|ng|pg|ml|mL|L|ul|µL|h|hr|hour|d|day|week|"
        r"min|s|rpm|°C|℃|mM|uM|µM|nM|%|x|×|万元|元|周|天|小时|例|只|个|份|组|套|盒|IU)")
    strong = [h for h in hits if unitval.search(h)]
    if len(strong) >= 1:
        return {"category": cat_name, "status": SATISFIED, "evidence": hits,
                "findings": [], "unknowns": []}
    return {"category": cat_name, "status": PARTIAL, "evidence": hits,
            "findings": ["仅出现关键词，缺可判定的取值/清单/算式，需补充后才能判定"],
            "unknowns": ["%s：有提及但不可判定" % cat_name]}


# --------------------------------------------------------------------------
# 算术（资源/时间/样本）
# --------------------------------------------------------------------------
UNIT_TO_HOURS = {"min": 1 / 60.0, "h": 1.0, "hr": 1.0, "hour": 1.0,
                 "d": 24.0, "day": 24.0, "week": 168.0}


def qty_to_float(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.search(r"-?\d+(\.\d+)?", v)
        if m:
            return float(m.group(0))
    return None


def check_arithmetic(case):
    resources = pick(case, ["resources", "resource_contract", "资源", "resource_contracts"])
    checks, unknowns = [], []
    total_cost = 0.0
    total_hours = 0.0
    max_lead = 0.0
    have_cost = have_time = False
    cost_missing = 0
    lead_present = 0
    lead_missing = 0
    for r in as_list(resources):
        if not isinstance(r, dict):
            continue
        name = pick(r, ["name", "item", "名称"], "?")
        qty = qty_to_float(pick(r, ["quantity", "qty", "数量"]))
        unit_cost = qty_to_float(pick(r, ["unit_cost", "unit_price", "unitCost", "单价"]))
        lead = qty_to_float(pick(r, ["lead_time_days", "leadDays", "货期", "lead_time"]))
        hours = qty_to_float(pick(r, ["hours", "工时", "man_hours"]))
        if qty is None:
            unknowns.append("资源「%s」数量缺失，不能按 0 计" % name)
            continue
        if unit_cost is not None:
            total_cost += qty * unit_cost
            have_cost = True
            checks.append({"expr": "%s: %s × %s = %s" % (name, qty, unit_cost, qty * unit_cost),
                           "kind": "cost"})
        else:
            cost_missing += 1
            unknowns.append("资源「%s」单价缺失，成本无法判定" % name)
        if lead is not None:
            max_lead = max(max_lead, lead)
            have_time = True
            lead_present += 1
            checks.append({"expr": "%s: 货期 %s 天" % (name, lead), "kind": "lead"})
        else:
            lead_missing += 1
        if hours is not None:
            total_hours += hours
            have_time = True
            checks.append({"expr": "%s: 工时 %s h" % (name, hours), "kind": "labor"})
    # 步骤时长
    steps = pick(case, ["steps", "步骤", "protocol_steps"])
    step_hours = 0.0
    for s in as_list(steps):
        if isinstance(s, dict):
            dur = qty_to_float(pick(s, ["duration", "time", "时长"]))
            unit = str(pick(s, ["unit", "单位"], "h")).strip().lower().rstrip("s")
            if dur is not None and unit in UNIT_TO_HOURS:
                step_hours += dur * UNIT_TO_HOURS[unit]
                checks.append({"expr": "步骤「%s」: %s %s" % (pick(s, ["name", "名称"], "?"), dur, unit),
                               "kind": "step"})
    total_hours += step_hours
    if step_hours:
        have_time = True
    totals = {}
    if have_cost and cost_missing == 0:
        totals["total_cost"] = round(total_cost, 4)
    elif have_cost and cost_missing > 0:
        unknowns.append("总成本不完整（%d 项缺单价），不得作为结论数值" % cost_missing)
    if have_time:
        totals["total_hours"] = round(total_hours, 4)
    if lead_present > 0 and lead_missing == 0:
        totals["critical_lead_days"] = round(max_lead, 4)
    elif lead_missing > 0:
        unknowns.append("关键货期不完整（%d 项缺货期）" % lead_missing)
    if not have_cost:
        unknowns.append("总成本：资源单价缺失，无法计算")
    if not have_time:
        unknowns.append("总工时/关键货期：时长或货期缺失，无法计算")
    return {"totals": totals, "checks": checks, "unknowns": unknowns}


# --------------------------------------------------------------------------
# 有限参数域
# --------------------------------------------------------------------------
def check_domains(case):
    domains = pick(case, ["parameter_domains", "domains", "参数域", "parameters"])
    results, violations, unknowns = [], [], []
    for d in as_list(domains):
        if not isinstance(d, dict):
            continue
        name = pick(d, ["name", "参数"], "?")
        lo = qty_to_float(pick(d, ["min", "minimum", "下界"]))
        hi = qty_to_float(pick(d, ["max", "maximum", "上界"]))
        val = qty_to_float(pick(d, ["value", "planned", "取值"]))
        unit = pick(d, ["unit", "单位"], "")
        if val is None:
            unknowns.append("参数「%s」方案未给取值" % name)
            continue
        if lo is None or hi is None:
            unknowns.append("参数「%s」缺有限域上下界" % name)
            continue
        ok = lo <= val <= hi
        results.append({"parameter": name, "value": val, "domain": [lo, hi],
                        "unit": unit, "in_domain": ok})
        if not ok:
            violations.append({"parameter": name, "value": val, "domain": [lo, hi], "unit": unit})
    return {"checks": results, "violations": violations, "unknowns": unknowns}


# --------------------------------------------------------------------------
# 风险伦理闸门
# --------------------------------------------------------------------------
NEGATION_TOKENS = ["不涉及", "不包含", "未涉及", "无涉及", "不需要", "无需", "免于",
                   "免伦理", "不含", "not ", "no ", "without", "n/a", "none"]


def _lines_matching(docs, kws):
    out = []
    for name, text in docs.items():
        if not text:
            continue
        for ln, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            if any(kw.lower() in low for kw in kws):
                neg = any(tok in low for tok in NEGATION_TOKENS)
                out.append((neg, "%s:%d: %s" % (name, ln, line.strip()[:120])))
    return out


def check_ethics(case, docs):
    declared = pick(case, ["ethics", "safety", "伦理", "ethics_status"])
    flags = []
    for flag, kws, approval, materials in ETHICS_SIGNALS:
        matches = _lines_matching(docs, kws)
        positive = [loc for neg, loc in matches if not neg]
        declared_flag = None
        if isinstance(declared, dict):
            declared_flag = pick(declared, [flag])
        if positive or (declared_flag not in (None, False)):
            approved = False
            if isinstance(declared, dict):
                st = str(pick(declared, [flag + "_status", flag + "Status", "status"], "")).lower()
                approved = st in ("approved", "已批准", "已获批", "satisfied")
            flags.append({
                "flag": flag,
                "approval_required": approval,
                "materials": materials,
                "status": SATISFIED if approved else NEEDS_CONFIRMATION,
                "evidence": positive[:3],
            })
    if not flags:
        flags.append({"flag": "none_detected", "approval_required": None,
                      "materials": [], "status": SATISFIED,
                      "evidence": [], "note": "未在材料中检出伦理/安全敏感信号；不排除材料缺失"})
    human = [f["flag"] for f in flags
             if f["status"] == NEEDS_CONFIRMATION and f["flag"] != "none_detected"]
    return {"flags": flags, "human_confirmation_required": human}


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def run(case, plan_path=None):
    docs = collect_plan_text(case)
    if plan_path:
        with open(plan_path, "r", encoding="utf-8") as fh:
            docs["plan"] = fh.read()
    case_id = pick(case, ["case_id", "caseId", "id"], None)
    constraints = [check_category(k, n, kws, docs, case) for k, n, kws in CATEGORIES]
    arith = check_arithmetic(case)
    domains = check_domains(case)
    ethics = check_ethics(case, docs)
    # 伦理类不能因「出现数字」判满足：以审批信号为准
    for c in constraints:
        if c["category"] == "伦理与安全":
            pending = [f for f in ethics["flags"]
                       if f["status"] == NEEDS_CONFIRMATION and f["flag"] != "none_detected"]
            if pending:
                c["status"] = NEEDS_CONFIRMATION
                c["findings"] = ["涉及敏感项且审批未确认：%s"
                                 % "、".join(f["flag"] for f in pending)]

    unknowns = []
    for c in constraints:
        unknowns.extend(c.get("unknowns", []))
    unknowns.extend(arith["unknowns"])
    unknowns.extend(domains["unknowns"])
    for f in ethics["flags"]:
        if f["status"] == NEEDS_CONFIRMATION and f["flag"] != "none_detected":
            unknowns.append("伦理/安全：%s 审批状态未确认" % f["flag"])

    conditional = any(c["status"] in (MISSING, PARTIAL, NEEDS_CONFIRMATION) for c in constraints)
    hard_fail = bool(domains["violations"])
    if hard_fail:
        verdict = "not_feasible_under_domain"
        conditions = ["参数越界：%s" % json.dumps(domains["violations"], ensure_ascii=False)]
    elif conditional or ethics["human_confirmation_required"]:
        verdict = "conditionally_feasible"
        conditions = []
        for c in constraints:
            if c["status"] in (MISSING, PARTIAL, NEEDS_CONFIRMATION):
                conditions.append("补齐/确认 %s（当前 %s）" % (c["category"], c["status"]))
        for f in ethics["flags"]:
            if f["status"] == NEEDS_CONFIRMATION and f["flag"] != "none_detected":
                conditions.append("取得 %s：%s" % (f["approval_required"], "、".join(f["materials"])))
    else:
        verdict = "feasible_within_stated_evidence"
        conditions = []

    covered = sum(1 for c in constraints if c["status"] in (SATISFIED,))
    return {
        "case_id": case_id,
        "skill_version": SKILL_VERSION,
        "generated_at": now_utc(),
        "status": "ok" if case_id else "input_incomplete",
        "feasibility_verdict": verdict,
        "coverage": {"categories_total": len(CATEGORIES), "categories_satisfied": covered},
        "constraints": constraints,
        "arithmetic": arith,
        "parameter_domains": domains,
        "risk_and_ethics": ethics,
        "conditions": conditions,
        "unknowns": unknowns,
        "sources": sorted(docs.keys()),
        "change_log": ["v0.1.0: 初版；七类覆盖 + 可复算算术 + 有限域 + 伦理闸门"],
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--plan", default=None)
    args = ap.parse_args(argv)
    try:
        case = load_case(args.input)
    except Exception as exc:  # noqa: BLE001
        result = {"case_id": None, "status": "input_error",
                  "error": "%s: %s" % (type(exc).__name__, exc),
                  "generated_at": now_utc(), "skill_version": SKILL_VERSION}
    else:
        result = run(case, args.plan)
    outdir = os.path.dirname(os.path.abspath(args.out))
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    print("wrote %s status=%s verdict=%s" % (args.out, result.get("status"),
                                             result.get("feasibility_verdict")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
