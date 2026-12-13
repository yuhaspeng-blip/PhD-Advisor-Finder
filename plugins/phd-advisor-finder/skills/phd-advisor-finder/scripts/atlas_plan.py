"""Generate reproducible research lanes, revisit gaps, and score frozen discoveries."""
from collections import Counter
from atlas_io import fingerprint, index, require, day, instant
from atlas_schema import AXES, strings
from atlas_decide import unique


def query_plan(profile):
    """Local query suggestions only. Never transmit a profile to an external service."""
    seen, plan = set(), []
    if profile.get("search_mode") == "provided":
        return plan
    lang = profile.get("language", "both")
    vocab = profile.get("aliases", {})
    units = [u for u in profile.get("institutions", []) if u not in profile.get("exclude_institutions", [])]
    fields = profile.get("departments", []) + profile.get("programs", [])

    def add(unit, lane, *parts):
        query = " ".join(v for v in [unit] + list(parts) if v)
        if query and query not in seen:
            seen.add(query)
            plan.append({"id": "q-" + fingerprint(query)[:14], "lane": lane,
                         "institution": unit, "query": query})

    for school in units or [""]:
        branches = unique(fields + profile.get("unit_targets", {}).get(school, []))
        for u in [school] + vocab.get(school, []):
            for language in (["zh", "en"] if lang == "both" else [lang]):
                cn = language == "zh"
                people = "师资 研究人员" if cn else "faculty people"
                directory = "博士 招生专业目录" if cn else "PhD programs supervisors"
                cycle = profile.get("cycle", "")
                add(u, "roster", people)
                add(u, "labs", "研究中心 实验室 团队" if cn else "research centres labs members")
                if profile.get("purpose") == "roster":
                    for branch in branches:
                        add(u, "unit", branch, people)
                    continue
                for branch in [""] + branches:
                    if branch:
                        add(u, "unit", branch, people)
                    for channel in profile.get("channels") or [""]:
                        add(u, "directory", cycle, branch, channel, directory)
                add(u, "notice", cycle, "博士 生源条件 报名 截止 补充通知" if cn else
                    "doctoral admissions requirements deadline updates")
                if profile.get("require_full_funding") or "funding" in profile.get("priority", []):
                    add(u, "funding", cycle, "博士奖助 学费 资助" if cn else "PhD funding tuition stipend")
                for axis in AXES:
                    for word in profile.get(axis, []):
                        for phrase in [word] + vocab.get(word, []):
                            add(u, axis, phrase, "教师" if cn else "faculty")
                            add(u, "paper", phrase, "期刊 论文 作者" if cn else "journal article author")
    return plan


def tasks_for(result, captures=None):
    p = result["profile"]
    queries = {q["query"]: q for q in result["queries"]}
    qplan, tasks = [], []

    def task(level, kind, key, action, query=""):
        h = fingerprint([kind, key, action, query])[:14]
        tasks.append(dict(id="t-" + h, priority=level, kind=kind, subject=key, action=action, query=query))

    roster = p.get("purpose") == "roster"
    if not roster and not p.get("cycle"):
        task(1, "profile", "cycle", "确认目标入学年度和批次，仍可先建研究池")
    if not p.get("institutions"):
        task(1, "profile", "institutions", "先按地域或学科建立院校清单，展开各校同名专业")
    if not roster and p.get("match") != "none" and not any(p.get(k) for k in AXES):
        task(1, "profile", "topics", "明确研究问题、对象或方法。纯名册核查可显式选 none")
    for row in query_plan(p):
        q = queries.get(row["query"], {})
        status = q.get("status", "missing")
        item = dict(row, status=status, note=q.get("note", ""), sources=q.get("sources", []))
        qplan.append(item)
        if status in ("missing", "blocked", "skipped"):
            task(2 if row["lane"] in {"roster", "labs", "directory", "unit"} else 3, row["lane"],
                 row["id"], "检索并记录分支" if status == "missing" else "换入口复查 · " + item["note"],
                 row["query"])
    if captures:
        existing = {s.get("url") for s in result["sources"]}
        source_map = index(result["sources"])
        unresolved = {source_map[c["source"]].get("url") for c in result["coverage"] if not c["reconciled"]}
        for item in captures:
            key = item.get("id", "")
            if item.get("url") not in existing:
                task(2, "capture", key, "核对采集件并按原文标明事实和局限", item.get("title", ""))
            if item.get("url") in unresolved or item.get("url") not in existing:
                for hint in item.get("review_hints", []):
                    task(1, "capture", key, hint, item["url"])
    for s in result["sources"]:
        if s["issue"] and s["issue"] != "依据已被更正":
            task(2, "source", s["id"], s["issue"], s["title"])
    covered = {c["institution"] for c in result["coverage"]}
    units = {(c["institution"], c["unit"]) for c in result["coverage"]}
    for school in p.get("institutions", []):
        if school not in covered:
            task(2, "coverage", school, "逐系登记可见名册、实查数和未查分支")
        for branch in p.get("unit_targets", {}).get(school, []):
            if (school, branch) not in units:
                task(2, "coverage", school, "尚未对账 · " + branch, school + " " + branch)
    for c in result["coverage"]:
        if c["issues"]:
            task(2, "coverage", c["id"], "；".join(c["issues"]), c["unit"])
    for x in result["people"]:
        identity = " ".join([x["name"], x["institution"]])
        if roster:
            for reason in x["reasons"]:
                task(2, "person", x["id"], reason, identity)
            continue
        if not x["paths"]:
            task(2, "route", x["id"], "反查培养单位、项目、渠道和例外条款",
                 " ".join([identity, p.get("cycle", ""), "PhD 博士目录"]))
        for reason in x["academic_gaps"]:
            task(2, "person", x["id"], reason, identity)
        if not x["paper_count"] and not p.get("min_papers") and p.get("match") != "none":
            task(4, "publication", x["id"], "查近期作品的期刊页与作者归属", identity)
    by_id = index(result["people"])
    for r in result["routes"]:
        if r["state"] == "excluded":
            continue
        for reason in r["gaps"]:
            if reason in by_id[r["person"]]["academic_gaps"]:
                continue
            task(2 if r["window"] == "open" else 4, "route", r["id"], reason,
                 " ".join([r["institution"], r["cycle"], r["program"], r["channel"]]))
    if not result["people"]:
        task(2, "pool", "discovery", "尚无人员。先存完整发现池，标记相邻组和未展开页面")
    tasks = list(index(tasks).values())
    tasks.sort(key=lambda x: (x["priority"], x["kind"], x["id"]))
    return qplan, tasks


def defer_tasks(tasks, notes, as_of):
    require(isinstance(notes, dict), "暂停记录须为对象")
    today = instant(as_of).date()
    for item in tasks:
        note = notes.get(item["id"])
        if note is not None:
            require(isinstance(note, dict) and isinstance(note.get("reason"), str) and note["reason"].strip(),
                    "缺少暂停原因")
            if day(note.get("through")) >= today:
                item["deferred"] = {"reason": note["reason"], "through": note["through"]}
    tasks.sort(key=lambda t: ("deferred" in t, t["priority"], t["id"]))


def quality(result):
    tasks = result["tasks"]
    plans = result["plan"]
    bounded = result["profile"].get("search_mode") == "provided"
    checked_scope = (bool(result["coverage"]) and
                     all(c["reconciled"] for c in result["coverage"]) and
                     not any(t["kind"] == "coverage" for t in tasks))
    checks = {
        "pool_nonempty": bool(result["people"]),
        "queries_accounted": checked_scope if bounded else (
            bool(plans) and all(q["status"] in ("done", "empty") for q in plans)),
        "coverage_accounted": checked_scope,
        "evidence_resolved": not any(t["kind"] in ("source", "person", "profile", "capture", "route")
                                     for t in tasks),
        "quota_met": not (result["quota"]["shortfall"] or any(result["quota"]["regions"].values())),
    }
    return {"checks": checks, "passed": all(checks.values()), "remaining": len(tasks),
            "deferred": sum(1 for t in tasks if t.get("deferred")),
            "finished_queries": sum(q["status"] in ("done", "empty") for q in plans),
            "planned_queries": len(plans),
            "disclaimer": ("仅核对指定名册的成员和角色，不判断博士招生资格。" if result["profile"].get("purpose") == "roster"
                           else "只核对已列范围和结构，不证明开放网络已无遗漏或原文解读无误。")}


def changes(result, old):
    diffs = []
    for kind in ("people", "routes", "works", "sources", "coverage", "queries", "profile"):
        before = index(old[kind]) if kind != "profile" else {"profile": old[kind]}
        after = index(result[kind]) if kind != "profile" else {"profile": result[kind]}
        for key in sorted(before.keys() | after.keys()):
            a, b = before.get(key), after.get(key)
            if a == b:
                continue
            fields = sorted(k for k in set(a or {}) | set(b or {}) if (a or {}).get(k) != (b or {}).get(k))
            diffs.append({"kind": kind, "id": key, "change": "新增" if not a else "本次未见" if not b else "变化",
                          "fields": fields,
                          "before": {k: (a or {}).get(k) for k in fields},
                          "after": {k: (b or {}).get(k) for k in fields}})
    return diffs


def snapshot(case):
    rows = [{"id": x["id"], "name": x["name"], "institution": x["institution"],
             "state": x["state"], "selected": x["selected"]} for x in case["people"]]
    body = {"rows": rows, "as_of": case["profile"]["as_of"], "case_sha256": case["case_sha256"],
            "queries": case["queries"], "sources": case["sources"], "plan": case["plan"]}
    return {"payload": body, "sha256": fingerprint(body)}


def evaluate(frozen, truth):
    require(isinstance(frozen, dict) and frozen.get("sha256") == fingerprint(frozen.get("payload")),
            "冻结记录校验失败")
    require(isinstance(truth, dict) and set(truth) <= {"field", "pool", "positive", "negative", "unresolved"},
            "验收文件字段不正确")
    field, pool = truth.get("field", "id"), truth.get("pool", "people")
    require(field in ("name", "id") and pool in ("people", "eligible", "selected"), "验收范围无效")
    for k in ("positive", "negative", "unresolved"):
        strings(truth.get(k, []), k)
    pos, neg, unknown = (set(truth.get(k, [])) for k in ("positive", "negative", "unresolved"))
    require(bool(pos) and not pos & neg and unknown <= (pos | neg), "需有正样本、互斥的对照，未判项应在分母内")
    rows = frozen["payload"]["rows"]
    require(all(n == 1 for n in Counter(x[field] for x in rows).values()), "有重名，改用 id 验收")
    found = {x[field] for x in rows if pool == "people" or
             (pool == "eligible" and x["state"] == "eligible") or (pool == "selected" and x["selected"])}
    require(not found & unknown, "已命中项不能同时标未判定")
    hit, miss, extra = found & pos, pos - found - unknown, found & neg
    return {"snapshot": frozen["sha256"], "pool": pool, "field": field, "denominator": len(pos | neg),
            "positives": len(pos), "controls": len(neg), "hits": sorted(hit), "missed": sorted(miss),
            "false_positives": sorted(extra), "unresolved": sorted(unknown),
            "outside_holdout": sorted(found - pos - neg),
            "passed": not (miss or extra or unknown), "recall": round(len(hit) / len(pos), 4)}
