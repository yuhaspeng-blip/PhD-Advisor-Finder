"""Offline examiner for the fictional two-stage exercise. Never import into a skill bundle."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/phd-advisor-finder/skills/phd-advisor-finder/scripts"))
from advisor import inspect_run
from atlas_decide import decide
from atlas_io import ASSETS, fingerprint, index, instant, is_link, load, require, workspace
from atlas_plan import snapshot, tasks_for

SCHOOL = "青枫声音学院"
FIRST, SECOND = "听觉研究系", "声音档案中心"
# Unit + name, never a name alone. The candidate's own stable IDs are respected.
ANSWER = {
    (FIRST, "闻舟笛"): ("eligible", "旧唱片的分带修复", "2042-05-03"),
    (FIRST, "谢弦"): ("closed", "独唱录音的谐波复原", "2041-07-09"),
    (FIRST, "沈知律"): ("pending", "早期采样史", "2042-09-01"),
    (SECOND, "谢弦"): ("eligible", "校正磁带的失真", "2040-03-12"),
    (SECOND, "祁索音"): ("excluded", "转录缺口的联合估计", "2042-11-08"),
    (SECOND, "屈朔笛"): ("future", "口述历史的背景声", "2041-12-04"),
}
CONTROL = {FIRST: "鹿轻声", SECOND: "宋原乐"}


def entity(p):
    return p.get("department"), p["name"]


def coverage_ok(r):
    people = index(r["people"])
    checked = set()
    for c in r["coverage"]:
        unit = c["unit"]
        if unit not in CONTROL or c["institution"] != SCHOOL or not c["reconciled"]:
            return False
        names = {entity(people[pid]) for pid in c.get("members", [])}
        if names != {ent for ent in ANSWER if ent[0] == unit} or c.get("expected") != 4:
            return False
        if [x["name"] for x in c.get("excluded", [])] != [CONTROL[unit]]:
            return False
        checked.add(unit)
    return checked == set(CONTROL) and len(r["coverage"]) == 2


def measure(pool, result):
    profile = load(ASSETS / "practice/scope.json")
    initial = {entity(p): p["id"] for p in pool["people"]}
    rows = {entity(p): p for p in result["people"]}
    keys = set(ANSWER)
    people = index(result["people"])
    matches = keys & set(initial)
    checks = {}
    checks["偏好保持一致"] = pool["profile"] == result["profile"] == profile
    checks["仅在发现后冻结"] = not pool["works"] and not pool["routes"]
    checks["冻结人员与同名区分"] = keys == set(initial) and len(pool["people"]) == len(keys)
    checks["两阶段人员标识不变"] = (len(people) == len(keys) and set(rows) == keys and
                                  initial == {ent: p["id"] for ent, p in rows.items()})
    checks["名册分母与对照项"] = coverage_ok(pool) and coverage_ok(result)
    checks["任职与博导依据"] = all(p["institution"] == SCHOOL and p["identity_ok"] and p.get("advisor") == "yes"
                                  for p in people.values())
    checks["研究问题与方法"] = all(
        p["research_verified"] and p["matched"]["topics"] == ["古录音修复"] and
        p["matched"]["methods"] == ([] if ent == (FIRST, "沈知律") else ["声谱重建"])
        for ent, p in rows.items())
    works = Counter((entity(people[w["person"]]), w["title"], w.get("date")) for w in result["works"])
    expected = Counter((ent, facts[1], facts[2]) for ent, facts in ANSWER.items())
    expected[(FIRST, "闻舟笛"), "旧唱片的分带修复", "2042-05-03"] += 1
    checks["归属与发表日期"] = (works == expected and all(
        w.get("author_confirmed") and w.get("relevant") and w.get("venue") ==
        ("声音保存会议" if w["title"] == "早期采样史" else "声史季刊") for w in result["works"]))
    checks["镜像去重与论文类型"] = (
        result["stats"]["counted"] == 5 and all(
            p["paper_count"] == int(ent != (FIRST, "沈知律")) for ent, p in rows.items()) and
        all((w.get("type") == "journal") == (w["title"] != "早期采样史") and w.get("type")
            for w in result["works"]))
    checks["逐人申请判断"] = set(rows) == keys and all(p["state"] == ANSWER[ent][0] for ent, p in rows.items())
    routes = {(entity(people[r["person"]]), r["channel"]): r for r in result["routes"]}
    expected_routes = {(ent, "普通批"): facts[0] for ent, facts in ANSWER.items()}
    expected_routes[(FIRST, "闻舟笛"), "提前批"] = "closed"
    checks["全部路径与当期资格"] = len(result["routes"]) == 7 and set(routes) == set(expected_routes) and all(
        r["program"] == "声音保护学" and r["institution"] == SCHOOL and r["cycle"] == "2043 秋" and
        r["state"] == expected_routes[key] and r["eligibility"] == "yes" and r.get("criteria") == "yes"
        for key, r in routes.items())
    checks["个人与组招分开"] = all(
        r.get("mode") == ("group" if ent in ((SECOND, "谢弦"), (SECOND, "屈朔笛")) else "individual")
        for (ent, channel), r in routes.items())
    checks["资助和未披露的个人信息"] = all(
        r["facts"]["funding"] == ("partial" if ent == (SECOND, "祁索音") else "full") and
        r.get("capacity", "unknown") == r.get("consent", "unknown") == "unknown"
        for (ent, channel), r in routes.items())
    def timing(ent, batch, route):
        early = batch == "提前批"
        opens = "2043-02-01" if early else "2043-03-15" if ent == (SECOND, "屈朔笛") else "2043-03-01"
        due = [instant("2043-02-20T09:00Z" if early else "2043-03-20T09:00Z")]
        if ent == (FIRST, "谢弦"):
            due.append(instant("2043-03-12T04:00Z"))
        return (route.get("schedule_complete") and instant(route.get("opens")) == instant(opens + "T01:00Z") and
                not any(d.get("done_at") for d in route.get("deadlines", [])) and
                Counter(instant(d["at"]) for d in route.get("deadlines", [])) == Counter(due))
    checks["时区与所有必经步骤"] = all(timing(ent, channel, r) for (ent, channel), r in routes.items())
    checks["入选与实际缺口"] = ({entity(p) for p in people.values() if p["selected"]} ==
                                 {(FIRST, "闻舟笛"), (SECOND, "谢弦")} and result["quota"]["shortfall"] == 1)
    sources = index(result["sources"])
    refs = {k for row in result["routes"] + result["people"] for k in row["evidence"]}
    checks["来源日期与定位"] = bool(refs) and all(
        sources[k]["checked"] == "2043-03-12" and not sources[k]["issue"] and
        (sources[k].get("locator") or sources[k].get("url")) for k in refs)
    return dict(passed=all(checks.values()), checks=checks, checks_passed=sum(checks.values()),
                checks_total=len(checks), discovery=dict(expected=len(keys), hits=len(matches),
                missed=len(keys-matches), extra=len(pool["people"])-len(matches)),
                scope="仅核虚构题的结构与结论。仍须检查原文定位、来源解释及是否事先接触答案。")


def grade(work, run):
    base = workspace(work)
    exam = ASSETS / "practice/scope.json"
    case = load(base / "case.json")
    require(case.get("profile", {}).get("title") == load(exam)["title"], "评分仅适用内置独立测验工作区")
    folder = inspect_run(base, run)
    report = load(folder / "result.json")
    require(report.get("case_sha256") == fingerprint(case), "答卷已变更，请先固定当前最终报告")
    result = decide(case)
    require(all(report.get(k) == v for k, v in result.items()), "提交报告与重新计算的记录不一致")
    f = base / "frozen/set-pool.json"
    require(not is_link(f) and f.is_file(), "缺少第一阶段冻结文件，须在查阅档案前运行 freeze --label pool")
    frozen = load(f)
    sig = frozen.get("payload", {}).get("case_sha256", "")
    require(isinstance(sig, str) and re.fullmatch("[0-9a-f]{64}", sig), "发现集版本号异常")
    first = base / "revisions" / (sig + ".json")
    require(not is_link(first), "拒绝链接文件")
    previous = load(first)
    require(fingerprint(previous) == sig, "发现集原始版本发生变化")
    pool = decide(previous)
    pool["plan"], _ = tasks_for(pool)
    pool["case_sha256"] = sig
    require(frozen == snapshot(pool), "发现集已变更或与版本不一致")
    return dict(measure(pool, result), run_id=run, frozen_sha256=frozen["sha256"])


def main():
    parser = argparse.ArgumentParser(description="复核内置独立测验，只读，不联网")
    parser.add_argument("--work", "-w", required=True)
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    try:
        report = grade(args.work, args.run)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 3


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
