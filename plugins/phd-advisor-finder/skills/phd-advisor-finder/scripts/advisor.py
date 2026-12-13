"""PhD Advisor Finder · a local research and decision engine for Agent Skills."""
import sys
sys.dont_write_bytecode = True

import argparse
import http.client
import json
import os
import re
from contextlib import contextmanager

from atlas_io import (ASSETS, KINDS, VERSION, CaseError, day, instant, digest, encode, empty_case, fingerprint,
                      is_link, load, merge, now, read, require, save, workspace)
from atlas_schema import validate
from atlas_collect import captures, collect, crossref
from atlas_leads import leads
from atlas_agent import run_batch
from atlas_history import roster_hash, scan
from atlas_decide import decide
from atlas_plan import changes, evaluate, quality, snapshot, tasks_for, defer_tasks
from atlas_tables import tables, html_view, markdown
from atlas_xlsx import workbook


def cli():
    parser = argparse.ArgumentParser(description="博士择导助手 · 检索、逐项核验与本地报告")
    parser.add_argument("--version", action="version", version=VERSION)
    subs = parser.add_subparsers(dest="cmd", required=True)

    def cmd(name, text, work=True):
        sub = subs.add_parser(name, help=text, description=text)
        if work:
            sub.add_argument("--work", "-w", required=True, help="独立的数据工作目录")
        return sub

    cmd("doctor", "检查本地引擎与离线演练", False)
    init = cmd("init", "在新目录初始化研究项目")
    init.add_argument("--profile", help="偏好 JSON 对象，不含 profile 外壳")
    init.add_argument("--case", help="导入完整 case.json")
    cmd("demo", "用内置虚构案例离线生成一套报告")
    cmd("validate", "校验记录、来源与偏好")
    agent = cmd("agent", "批量采集指定名册，构建待审研究池、复核队列和报告")
    agent.add_argument("--seeds", required=True, help="公开入口或本地网页清单 JSON")
    agent.add_argument("--online", action="store_true", help="允许读取明确列出的公开入口")
    agent.add_argument("--budget", type=int, default=8, help="本次新增页面预算，1 至 30")
    agent.add_argument("--refresh", action="store_true", help="重新查阅已有缓存的页面")
    agent.add_argument("--profiles", type=int, default=0, help="另取至多 12 个同站公开教师主页，默认不扩展")
    patch = cmd("merge", "验证整批变更，另存修订历史")
    patch.add_argument("file", help="增量 JSON 文件")
    patch.add_argument("--replace", action="store_true", help="允许用完整记录替换同 ID 记录")
    patch.add_argument("--expect", help="可选的修改前 case_sha256，可防止覆盖并发更新")
    query = cmd("plan", "本地生成查询式和补证任务，不联网")
    query.add_argument("--all", action="store_true", help="包含完整计划及已完成项")
    nxt = cmd("next", "列出接下来可处理的检索或核验任务")
    nxt.add_argument("--limit", type=int, default=10)
    nxt.add_argument("--kind", help="只列指定类型")
    nxt.add_argument("--include-deferred", action="store_true", help="显示当前明确受阻的任务")
    defer = cmd("defer", "记录暂不能解决的复核事项，保留缺口并继续下一项")
    defer.add_argument("task", nargs="+", help="next 返回的任务 ID")
    opt = defer.add_mutually_exclusive_group(required=True)
    opt.add_argument("--reason", help="已查方式和受阻原因，不含个人资料")
    opt.add_argument("--resume", action="store_true", help="将已记录的事项恢复到队列")
    defer.add_argument("--through", help="暂停至 YYYY-MM-DD 当天结束，按本轮核验日比较")
    fetch = cmd("collect", "解析本地网页或读取明确指定的公开 HTTPS 页面")
    fetch.add_argument("--url", required=True)
    fetch.add_argument("--file", help="本地 HTML 原件")
    fetch.add_argument("--online", action="store_true")
    fetch.add_argument("--follow", type=int, default=0, help="可选同主机公开链接数，最多 6")
    cr = cmd("crossref", "仅联网模式，按 DOI 或公开作者名、研究词查论文元数据")
    cr.add_argument("--online", action="store_true")
    cr.add_argument("--doi")
    cr.add_argument("--author")
    cr.add_argument("--term")
    cr.add_argument("--count", type=int, default=5)
    lead = cmd("leads", "从已采集页面提取待审角色与 DOI")
    lead.add_argument("--capture", help="指定采集件 ID，省略则合并全部")
    inventory = cmd("inspect", "只读列出旧表、隐藏状态、姓名列建议与超链接总数")
    inventory.add_argument("inputs", nargs="+", help="给定 CSV、XLSX 或文件夹")
    old = cmd("scan", "只读扫描旧工作簿或 CSV，按姓名变体核对命中位置")
    old.add_argument("inputs", nargs="+", help="工作目录外的文件或目录，目录只读当前层")
    old.add_argument("--rules", help="JSON 列映射数组")
    freeze = cmd("freeze", "冻结原始发现集，验收前运行")
    freeze.add_argument("--label", default="first")
    score = cmd("evaluate", "对冻结记录计算分母、命中、漏项、误收")
    score.add_argument("truth", help="独立验收 JSON")
    score.add_argument("--label", default="first")
    run = cmd("run", "生成不可覆盖的本地报告快照，不联网")
    run.add_argument("--baseline", help="同工作区前次 run_id")
    run.add_argument("--audit", help="同工作区 scan 返回的 audit ID")
    run.add_argument("--strict", action="store_true", help="写完报告后，如质量项未通过，退出 3")
    verify = cmd("verify", "校验报告快照中每个文件的 SHA-256")
    verify.add_argument("--run", required=True, help="run_id")
    return parser


@contextmanager
def lock(base):
    lock_path = base / ".advisor.lock"
    try:
        f = lock_path.open("x", encoding="ascii")
    except FileExistsError as exc:
        raise CaseError("工作区正在写入。若上次意外终止，确认无任务运行后再清理 .advisor.lock") from exc
    try:
        with f:
            f.write(str(os.getpid()))
        yield
    finally:
        lock_path.unlink()


def inspect_run(base, run_id):
    require(re.fullmatch("run-[0-9a-f]{20}", run_id), "运行编号格式错误")
    folder = base / "out" / run_id
    require(not is_link(folder) and folder.is_dir(), "找不到运行目录")
    require(all(not is_link(i) and i.is_file() for i in folder.iterdir()), "报告快照含不允许的链接或目录")
    manifest = load(folder / "manifest.json")
    require(isinstance(manifest, dict) and set(manifest) ==
            {"result.json", "report.md", "report.xlsx", "report.html", "tasks.json"}, "报告清单缺失或多出文件")
    require(set(i.name for i in folder.iterdir()) == set(manifest) | {"manifest.json"}, "快照内容变化")
    require("run-" + fingerprint(manifest)[:20] == run_id, "清单与运行编号不一致")
    for file, sha in manifest.items():
        require(digest(read(folder / file, 384 << 20)) == sha, "报告校验失败 " + file)
    return folder


def project_result(case, base):
    result = decide(case)
    result["engine_version"] = VERSION
    result["case_sha256"] = fingerprint(case)
    result["captures"] = captures(base)
    result["plan"], result["tasks"] = tasks_for(result, result["captures"])
    pending = base / "captures" / "pending-pages.json"
    require(not is_link(pending), "不能读取链接队列")
    covered = {s.get("url") for s in result["sources"] if not s["issue"]}
    if pending.exists():
        for sig, info in load(pending).items():
            if info["url"] not in covered or info.get("error"):
                result["tasks"].append({"id": "t-" + sig[:14], "priority": 2, "kind": "capture",
                                        "subject": info["group"], "action": info.get("error", "续跑未采集入口"),
                                        "query": info["url"]})
        result["tasks"].sort(key=lambda row: row["priority"])
    notes = base / "deferrals.json"
    defer_tasks(result["tasks"], load(notes) if notes.exists() else {}, case["profile"]["as_of"])
    result["quality"] = quality(result)
    return result


def render(base, result, baseline=None, audit=None):
    if baseline:
        before = load(inspect_run(base, baseline) / "result.json")
        result["baseline"] = baseline
        result["changes"] = changes(result, before)
    if audit:
        require(re.fullmatch("audit-[0-9a-f]{18}", audit), "历史审计编号格式错误")
        f = base / "history" / (audit + ".json")
        require(not is_link(f), "审计记录不能为链接")
        history = load(f)
        require("audit-" + fingerprint(history)[:18] == audit, "历史记录已变更")
        require(history["people_sha256"] == roster_hash(result), "人员或别名已变更，请重新 scan")
        result["history"] = history
        for warning in history.get("warnings", []):
            result["tasks"].append({"id": "t-" + fingerprint(warning)[:14], "priority": 1,
                                    "kind": "history", "subject": warning["file"],
                                    "action": warning["issue"], "query": warning["sheet"] + " " +
                                    warning["column"] + " → " + ", ".join(warning["try_columns"])})
        if history.get("warnings"):
            result["tasks"].sort(key=lambda t: t["priority"])
            result["quality"] = quality(result)
            result["quality"]["checks"]["history_map"] = False
            result["quality"]["passed"] = False
    sheets = tables(result)
    files = {"result.json": encode(result), "tasks.json": encode(result["tasks"]),
             "report.html": html_view(result).encode("utf-8"), "report.xlsx": workbook(sheets),
             "report.md": markdown(result, sheets).encode("utf-8")}
    manifest = {file: digest(raw) for file, raw in files.items()}
    run_id = "run-" + fingerprint(manifest)[:20]
    folder = base / "out" / run_id
    require(not is_link(folder), "运行目录不可为链接")
    # The manifest is the commit marker. A interrupted run can be completed with the same inputs.
    for name, data in files.items():
        save(folder / name, data)
    save(folder / "manifest.json", manifest)
    inspect_run(base, run_id)
    return {"run_id": run_id, "output": "out/" + run_id, "stats": result["stats"],
            "quota": result["quota"], "quality": result["quality"],
            "changes": len(result.get("changes", [])), "case_sha256": result["case_sha256"]}


def initialize(args):
    demo = args.cmd == "demo"
    if demo:
        case = load(ASSETS / "example.json")
    else:
        require(not (args.profile and args.case), "只能选 --profile 或 --case 之一")
        if args.case:
            case = load(args.case)
        else:
            profile = load(args.profile or ASSETS / "profile.json")
            require(isinstance(profile, dict), "偏好必须是 JSON 对象")
            profile.setdefault("as_of", now())
            case = empty_case(profile)
    validate(case)
    base = workspace(args.work, new=True)
    with lock(base):
        save(base / "case.json", case)
        if demo:
            return render(base, project_result(case, base))
        return {"file": "case.json", "case_sha256": fingerprint(case), "next": "plan"}


def execute(a):
    cmd = a.cmd
    if cmd == "doctor":
        r = decide(load(ASSETS / "example.json"))
        sample = load(ASSETS / "profile.json")
        sample.setdefault("as_of", now())
        validate(empty_case(sample))
        require(r["stats"]["eligible"] == 2 and r["quota"]["selected"] == 2 and
                (ASSETS / "report.html").is_file(), "内置案例自检失败，请检查安装包")
        return {"engine": VERSION, "python": sys.version.split()[0], "offline_test": "ok",
                "network": "not requested", "demo": r["stats"]}
    if cmd in ("demo", "init"):
        return initialize(a)
    base = workspace(a.work)
    if cmd == "verify":
        inspect_run(base, a.run)
        return {"verified": a.run, "files": 5}
    if cmd == "merge":
        with lock(base):
            file = base / "case.json"
            before = validate(load(file))
            old_hash = fingerprint(before)
            require(not a.expect or old_hash == a.expect, "工作区版本不匹配，请重读 case.json")
            after = validate(merge(before, load(a.file), a.replace))
            changed = after != before
            if changed:
                save(base / "revisions" / (old_hash + ".json"), before)
                save(file, after, replace=True)
            return {"changed": changed, "case_sha256": fingerprint(after), "before": old_hash}
    if cmd in ("evaluate", "freeze"):
        require(re.fullmatch("[a-z0-9][a-z0-9_-]{0,49}", a.label), "冻结标签仅支持小写英文、数字、短横线和下划线")
        frozen = base / "frozen" / ("set-" + a.label + ".json")
        require(not is_link(frozen), "冻结记录不能为链接")
        if cmd == "evaluate":
            result = evaluate(load(frozen), load(a.truth))
            save(base / "evaluations" / ("eval-" + fingerprint(result)[:18] + ".json"), result)
            return result
    case = validate(load(base / "case.json"))
    if cmd == "validate":
        return {"case_sha256": fingerprint(case), "records": {k: len(case[k]) for k in KINDS}}
    if cmd == "agent":
        with lock(base):
            require(fingerprint(load(base / "case.json")) == fingerprint(case), "输入有更新，请重试")
            after, info = run_batch(base, case, a.seeds, a.online, a.budget, a.refresh, a.profiles)
            if after != case:
                save(base / "revisions" / (fingerprint(case) + ".json"), case)
                save(base / "case.json", after, replace=True)
            output = render(base, project_result(after, base))
            output["batch"] = info
            return output
    if cmd == "collect":
        return collect(base, a.url, a.file, a.online, a.follow)
    if cmd == "crossref":
        return crossref(base, a.doi, a.author, a.term, a.count, a.online)
    if cmd == "leads":
        return leads(base, a.capture)
    if cmd == "inspect":
        return scan(base, case, a.inputs, inventory=True)
    if cmd == "scan":
        rules = load(a.rules) if a.rules else []
        require(isinstance(rules, list), "列映射须为 JSON 数组")
        return scan(base, case, a.inputs, rules)
    r = project_result(case, base)
    if cmd == "freeze":
        frozen_data = snapshot(r)
        save(base / "revisions" / (fingerprint(case) + ".json"), case)
        save(frozen, frozen_data)
        return {"file": "frozen/" + frozen.name, "sha256": frozen_data["sha256"], "people": len(r["people"])}
    if cmd == "defer":
        with lock(base):
            require(fingerprint(load(base / "case.json")) == r["case_sha256"], "输入有更新，请重试")
            f = base / "deferrals.json"
            notes = load(f) if f.exists() else {}
            ids = {t["id"] for t in r["tasks"]}
            today = instant(case["profile"]["as_of"]).date()
            for key in a.task:
                if a.resume:
                    require(key in notes, "此任务没有暂停记录 " + key)
                    del notes[key]
                else:
                    require(key in ids, "待办不存在或已解决 " + key)
                    through = day(a.through) if a.through else today
                    require(through >= today and a.reason.strip() and len(a.reason) <= 400,
                            "请填写有效的暂停时间和不超过 400 字的原因")
                    notes[key] = {"through": through.isoformat(), "reason": a.reason.strip()}
            save(f, notes, replace=True)
            return {"updated": a.task, "resumed": a.resume}
    if cmd == "next":
        require(1 <= a.limit <= 500, "limit 需在 1 至 500 间")
        tasks = [t for t in r["tasks"] if (not a.kind or t["kind"] == a.kind)
                 and (a.include_deferred or not t.get("deferred"))]
        return {"total": len(tasks), "deferred": r["quality"]["deferred"], "tasks": tasks[:a.limit]}
    if cmd == "plan":
        return {"quality": r["quality"], "queries": r["plan"] if a.all else
                [q for q in r["plan"] if q["status"] in ("missing", "blocked", "skipped")]}
    if cmd == "run":
        with lock(base):
            require(fingerprint(load(base / "case.json")) == r["case_sha256"], "输入有更新，请重试")
            return render(base, r, a.baseline, a.audit)
    raise CaseError("不支持的子命令")


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = cli().parse_args(argv)
    try:
        result = execute(args)
    except (ValueError, OSError, http.client.HTTPException, RecursionError, OverflowError) as exc:
        print(json.dumps({"error": str(exc), "command": args.cmd}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.cmd == "agent" and (result["batch"]["remaining"] or result["batch"]["errors"]):
        return 3
    if (args.cmd == "run" and args.strict and not result["quality"]["passed"]) or (
            args.cmd == "evaluate" and not result["passed"]):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
