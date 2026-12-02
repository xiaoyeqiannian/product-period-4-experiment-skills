#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_local.py — 本地合成案例自测（对应 att-aaa2f05f0c 接受的验收标准）。

对每个 cases/<name>/case.json 跑 verify_protocol，与同目录 expected.json 的
ground truth 比对，全部通过才 exit 0。这是「可证伪」的执行体：任何一条断言被
打破都会 FAIL。

用法: python3 tests/run_local.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CAND = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(CAND, "scripts"))
import verify_protocol as vp  # noqa: E402

CASES = os.path.join(CAND, "cases")
TOL = 0.01  # 1% 相对容差


def close(a, b):
    if a is None or b is None:
        return a == b
    return abs(a - b) <= max(abs(b) * TOL, 1e-9)


def run_one(name):
    cdir = os.path.join(CASES, name)
    case = json.load(open(os.path.join(cdir, "case.json"), encoding="utf-8"))
    exp = json.load(open(os.path.join(cdir, "expected.json"), encoding="utf-8"))
    res = vp.run(case)
    fails = []

    if res["feasibility_verdict"] != exp["verdict"]:
        fails.append("verdict: got %s want %s" % (res["feasibility_verdict"], exp["verdict"]))
    got_cov = res["coverage"]["categories_satisfied"]
    if got_cov != exp["categories_satisfied"]:
        fails.append("categories_satisfied: got %d want %d" % (got_cov, exp["categories_satisfied"]))
    status = {c["category"]: c["status"] for c in res["constraints"]}
    for cat, want in exp.get("must_status", {}).items():
        if status.get(cat) != want:
            fails.append("status[%s]: got %s want %s" % (cat, status.get(cat), want))
    totals = res["arithmetic"]["totals"]
    for k, v in exp.get("totals", {}).items():
        if not close(totals.get(k), v):
            fails.append("total[%s]: got %s want %s" % (k, totals.get(k), v))
    for k in exp.get("absent_totals", []):
        if k in totals:
            fails.append("total[%s] should be absent when incomplete, got %s" % (k, totals[k]))
    got_viol = len(res["parameter_domains"]["violations"])
    if got_viol != exp["domain_violations"]:
        fails.append("domain_violations: got %d want %d" % (got_viol, exp["domain_violations"]))
    got_human = sorted(res["risk_and_ethics"]["human_confirmation_required"])
    if got_human != sorted(exp["human_confirmation"]):
        fails.append("human_confirmation: got %s want %s" % (got_human, exp["human_confirmation"]))
    blob = " ".join(res["unknowns"])
    for sub in exp.get("unknowns_contains", []):
        if sub not in blob:
            fails.append("unknowns missing substring %r" % sub)
    return fails


def main():
    names = sorted(n for n in os.listdir(CASES)
                   if os.path.isdir(os.path.join(CASES, n)))
    total_fail = 0
    for n in names:
        fails = run_one(n)
        if fails:
            total_fail += len(fails)
            print("FAIL %s" % n)
            for f in fails:
                print("      - %s" % f)
        else:
            print("PASS %s" % n)
    print("=" * 48)
    if total_fail:
        print("RESULT: FAIL (%d assertion(s) failed across %d cases)" % (total_fail, len(names)))
        return 1
    print("RESULT: PASS (%d/%d cases)" % (len(names), len(names)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
