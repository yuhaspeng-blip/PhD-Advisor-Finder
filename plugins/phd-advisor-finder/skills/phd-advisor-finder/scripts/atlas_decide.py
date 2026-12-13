"""Evidence-aware, deterministic decisions. No API, clock or file access here."""
from collections import defaultdict, Counter, deque
from atlas_io import day, index, instant, norm, term_key
from atlas_schema import AXES, validate

ROUTE_ORDER = ("eligible", "pending", "future", "closed", "excluded")
LABELS = {"listed": "名册已核", "eligible": "可申请", "pending": "待核实", "future": "未开放", "closed": "已截止",
          "excluded": "已排除", "yes": "符合", "no": "不符", "unknown": "待核",
          "open": "开放中", "done": "已查", "blocked": "受阻", "empty": "未发现",
          "skipped": "跳过", "missing": "未查", "full": "全额", "partial": "部分",
          "competitive": "竞争性", "none": "无资助", "group": "导师组", "individual": "个人"}
PRIORITY = ("topics", "objects", "methods", "papers", "funding")


def label(v):
    return LABELS.get(v, v)


def unique(values):
    return list(dict.fromkeys(x for x in values if x))


def verdict(fail, gaps):
    return "no" if fail else "unknown" if gaps else "yes"


class Evidence:
    def __init__(self, case):
        self.p = case["profile"]
        self.at = instant(self.p["as_of"])
        self.s = index(case["sources"])
        self.replaced = {s["supersedes"] for s in self.s.values()
                         if s.get("supersedes") and s.get("verified") and not s.get("disputed")
                         and day(s["checked"]) <= self.at.date()}
        self.recheck = {s["review_of"] for s in self.s.values()
                        if s.get("review_of") and s["id"] not in self.replaced}

    def problem(self, key, kinds=None, institution=None, route=None, current=False, person=None, work=None):
        s = self.s.get(key)
        if not s:
            return "缺来源"
        subject = person or (route and route["person"])
        if subject and s.get("subjects") and subject not in s["subjects"]:
            return "来源对应其他人员"
        if work and s.get("work_ids") and work not in s["work_ids"]:
            return "来源对应其他作品"
        if key in self.replaced:
            return "依据已被更正"
        if key in self.recheck:
            return "页面已更新，原判断待复核"
        if s.get("disputed"):
            return "证据有冲突"
        if not s.get("verified"):
            return "原文未核"
        if kinds and s["kind"] not in kinds:
            return "来源类型不适用"
        age = (self.at.date() - day(s["checked"])).days
        if age < 0:
            return "核验日晚于判断时点"
        if current and self.p.get("max_age_days", 0) and age > self.p["max_age_days"]:
            return "超过复核期限"
        if institution and institution != s.get("institution"):
            return "单位不符或未填"
        if route:
            if any(not s.get(k) or s[k] != route[k] for k in ("institution", "cycle", "channel")):
                return "年度、单位或渠道不符"
            if s.get("program") and s["program"] != route["program"]:
                return "专业不符"
        return ""

    def route_error(self, route, field, kinds):
        return self.problem(route.get(field), kinds, route=route, current=True)


def work_review(case, e):
    p = e.p
    seen = defaultdict(set)
    result = []
    for w in sorted(case["works"], key=lambda x: x["id"]):
        faults, gaps = [], []
        if not w.get("author_confirmed"):
            gaps.append("作者归属未核")
        if "relevant" not in w:
            gaps.append("关联度未核")
        elif not w["relevant"]:
            faults.append("研究问题不符")
        if not w.get("venue"):
            gaps.append("出版物待核")
        if not w.get("type"):
            gaps.append("类型待核")
        elif w["type"] not in (p.get("paper_types") or ["journal"]):
            faults.append("类型不符")
        if p.get("author_roles"):
            if not w.get("role"):
                gaps.append("署名位置待核")
            elif w["role"] not in p["author_roles"]:
                faults.append("署名位置不符")
        if not w.get("date"):
            gaps.append("发表日待核")
        elif day(w["date"]) > e.at.date() or (p.get("since") and day(w["date"]) < day(p["since"])):
            faults.append("时间窗外")
        err = e.problem(w.get("source"), {"publication", "index"}, person=w["person"], work=w["id"])
        if err:
            gaps.append(err)
        keys = {"title:" + term_key(w["title"])}
        if w.get("doi"):
            keys.add("doi:" + w["doi"].casefold())
        if not faults and not gaps:
            if seen[w["person"]] & keys:
                faults.append("重复版本")
            seen[w["person"]].update(keys)
        result.append(dict(w, counted=not (faults or gaps), status=verdict(faults, gaps), reasons=faults + gaps))
    return result


def intersections(p, axis, found):
    known = {term_key(x) for x in found}
    aliases = p.get("aliases", {})
    return [x for x in p.get(axis, [])
            if known.intersection(term_key(v) for v in [x] + aliases.get(x, []))]


def assess_person(x, e, works, collision, similar):
    p = e.p
    warnings, gaps, fail = [], [], []
    if collision:
        gaps.append("人员标识冲突，需先合并或消歧")
    if similar:
        warnings.append("存在同名记录，请按人员 ID 核对")
    err = e.problem(x.get("faculty_source"), {"faculty", "roster"}, x["institution"],
                    current=True, person=x["id"])
    if err:
        gaps.append("现职待核 · " + err)
    if p.get("require_advisor"):
        if err or x.get("advisor", "unknown") == "unknown":
            gaps.append("博导身份未证实")
        elif x["advisor"] == "no":
            fail.append("无所需博导资格")
    matched = {k: intersections(p, k, x.get(k, [])) for k in AXES}
    research_ok = any(not e.problem(k, {"faculty", "publication", "index", "lab", "roster"}, person=x["id"])
                      and (e.s[k]["kind"] in ("publication", "index")
                           or e.s[k].get("institution") == x["institution"])
                      for k in x.get("research_sources", []))
    banned = intersections(p, "exclude_topics", x.get("topics", []) + x.get("objects", []))
    if banned and research_ok:
        fail.append("排除主题 " + "、".join(banned))
    elif p.get("exclude_topics") and (not research_ok or not (x.get("topics") or x.get("objects"))):
        gaps.append("排除主题待核")
    mode = "none" if p.get("purpose") == "roster" else p.get("match", "any")
    specified = [k for k in AXES if p.get(k)]
    ok = {"any": any(matched.values()), "all": bool(specified) and all(matched[k] for k in specified),
          "topic": bool(matched["topics"]), "topic_method": bool(matched["topics"] and matched["methods"]),
          "topic_or_object": bool(matched["topics"] or matched["objects"]), "none": True}[mode]
    if mode == "none":
        fit = "yes"
    elif not specified:
        gaps.append("尚未指定匹配问题，可明确设为纯目录核查")
        fit = "unknown"
    elif not research_ok:
        gaps.append("研究方向缺本人或作品依据")
        fit = "unknown"
    elif not ok:
        gaps.append("匹配条件未证实")
        fit = "unknown"
    else:
        fit = "yes"
    if banned and research_ok:
        fit = "no"
    n = sum(1 for w in works if w["counted"])
    if n < p.get("min_papers", 0):
        complete_id = x.get("works_complete_source")
        certificate = e.s.get(complete_id, {})
        sealed = (not e.problem(complete_id, {"publication", "index", "faculty", "statement"}, person=x["id"])
                  and x["id"] in certificate.get("subjects", []) and certificate.get("note")
                  and day(certificate["checked"]) == e.at.date())
        if sealed and n + sum(w["status"] == "unknown" for w in works) < p["min_papers"]:
            fail.append("完整成果范围内仅 {}/{} 项符合要求".format(n, p["min_papers"]))
        else:
            gaps.append("合格成果证据 {}/{}，不能推断实际总数".format(n, p["min_papers"]))
    if not n and p.get("purpose") != "roster":
        warnings.append("无已核实的合格成果")
    return dict(x, fit=fit, identity_ok=not err and not collision, matched=matched,
                research_verified=research_ok, paper_count=n, academic=verdict(fail, gaps),
                academic_fail=fail, academic_gaps=unique(gaps), warnings=warnings,
                evidence=unique([x.get("faculty_source"), x.get("works_complete_source")] + x.get("research_sources", []) +
                                [w.get("source") for w in works]))


def check_window(r, e):
    """The earliest still-required step controls. A dated receipt can satisfy an earlier step."""
    gaps, closed, pending = [], [], []
    base_issue = e.route_error(r, "notice", {"notice"})
    start = instant(r.get("opens"))
    if base_issue:
        gaps.append("窗口 · " + base_issue)
    if not start:
        gaps.append("开放时间或时区不清")
    if not r.get("schedule_complete") or not r.get("deadlines"):
        gaps.append("必经步骤未核全")
    for d in r.get("deadlines", []):
        name, end = d["step"], instant(d["at"])
        issue = e.problem(d.get("source", r.get("notice")), {"notice"}, route=r, current=True)
        if issue or not end:
            gaps.append(name + " · " + (issue or "截止时间或时区不清"))
            continue
        if d.get("done_at"):
            when = instant(d["done_at"])
            if not when or when > e.at:
                gaps.append(name + " · 完成时点无效")
            elif when >= end:
                closed.append(name + " · 已逾期")
            continue
        if e.at >= end:
            closed.append(name + " · 截止 " + d["at"])
        else:
            pending.append((end, d["at"], name))
    nxt = min(pending) if pending and not closed else None
    if closed:
        state = "closed"
    elif start and not base_issue and start > e.at:
        state = "future"
    elif gaps:
        state = "unknown"
    elif not pending:
        state = "done"
    else:
        state = "open"
    return state, gaps, closed, nxt


def assess_route(r, person, e):
    p = e.p
    audit, outside, failures = [], [], []
    prereqs, unknowns = [], []
    for field, key, title in (("institutions", "institution", "单位"), ("regions", "region", "地区"),
                              ("programs", "program", "专业"), ("channels", "channel", "渠道"),
                              ("departments", "department", "院系")):
        if p.get(field):
            if not r.get(key):
                unknowns.append(title + "未定位")
            elif r[key] not in p[field]:
                outside.append(title + "范围外")
    if r["institution"] in p.get("exclude_institutions", []):
        outside.append("排除单位")
    if not p.get("cycle"):
        prereqs.append("目标入学年度未指定")
    elif r["cycle"] != p["cycle"]:
        outside.append("其他入学年度")
    err = e.route_error(r, "directory", {"directory"})
    if err or r.get("listing", "unknown") == "unknown":
        prereqs.append("目标年度目录 · " + (err or "资格待核"))
    elif r["listing"] == "no":
        failures.append("该渠道明确无资格")
    if r.get("mode", "unknown") == "unknown":
        prereqs.append("组招或个人招收未核实")
    eligibility = verdict(outside + failures, prereqs)
    notice_issue = e.route_error(r, "notice", {"notice"})
    if notice_issue or r.get("criteria", "unknown") == "unknown":
        unknowns.append("申请条件 · " + (notice_issue or "尚未核实"))
    elif r["criteria"] == "no":
        failures.append("申请人条件不满足")
    verified = {}
    for field, title, kinds, hard in [
            ("funding", "全额资助", {"funding", "notice"}, p.get("require_full_funding")),
            ("capacity", "个人余量", {"statement", "notice"}, p.get("require_capacity")),
            ("consent", "接收意愿", {"statement"}, p.get("require_consent"))]:
        issue = e.route_error(r, field + "_source", kinds)
        if not issue and field in ("capacity", "consent"):
            scoped = e.s[r[field + "_source"]].get("subjects", [])
            if r["person"] not in scoped:
                issue = "依据未明确关联本人"
        value = "unknown" if issue else r.get(field, "unknown")
        verified[field] = value
        if not hard:
            if value == "unknown":
                audit.append(title + "未证实" + (" · " + issue if r.get(field + "_source") and issue else ""))
            continue
        if value in ("unknown", "competitive"):
            unknowns.append(title + " · " + (issue or ("仅竞争性" if value == "competitive" else "未确认")))
        elif value not in ("full", "yes"):
            failures.append(title + "不满足")
    for key in p.get("requirements", []):
        claim = r.get("requirements", {}).get(key, {})
        issue = e.problem(claim.get("source"), {"notice", "directory", "funding", "statement"},
                          route=r, current=True)
        if issue or claim.get("value", "unknown") == "unknown":
            unknowns.append(key + " · " + (issue or "待核"))
        elif claim["value"] == "no":
            failures.append(key + "不满足")
    window, missing, closed, nxt = check_window(r, e)
    fail = outside + failures + person["academic_fail"]
    gaps = person["academic_gaps"] + prereqs + unknowns + missing
    reasons = fail + closed
    if window == "future":
        reasons.append("开放于 " + r["opens"])
    elif window == "done":
        reasons.append("已完成全部步骤，暂不重复申请")
        gaps.append("核实已递交状态与后续安排")
    if fail:
        state = "excluded"
    elif window in ("future", "closed"):
        state = window
    elif gaps or window != "open":
        state = "pending"
    else:
        state = "eligible"
    if state == "excluded":
        nxt = None
    src = [r.get(k) for k in ("directory", "notice", "funding_source", "consent_source", "capacity_source")]
    src.extend(d.get("source") for d in r.get("deadlines", []))
    src.extend(d.get("source") for d in r.get("requirements", {}).values())
    return dict(r, eligibility=eligibility, window=window, state=state, facts=verified,
                next_at=nxt[1] if nxt else "", next_step=nxt[2] if nxt else "",
                evidence=unique(src), reasons=unique(reasons + gaps), gaps=unique(gaps), warnings=audit)


def check_coverage(case, e):
    persons = index(case["people"])
    records = []
    for c in case["coverage"]:
        members = c.get("members", [])
        excluded = c.get("excluded", [])
        count = len(members) + len(excluded)
        issues = []
        if not c.get("complete") or "expected" not in c:
            issues.append("分母或展开范围待核")
        if c.get("expected", count) != count:
            issues.append("实查数与分母不符")
        names = [norm(x["name"]) for x in excluded]
        if len(set(names)) != len(names) or set(names) & {norm(persons[key]["name"]) for key in members}:
            issues.append("对照项重名，请补充单位或行号")
        issue = e.problem(c["source"], {"directory", "faculty", "roster", "lab"}, c["institution"], current=True)
        if issue:
            issues.append(issue)
        scoped = e.s[c["source"]].get("subjects", [])
        if scoped and not set(members) <= set(scoped):
            issues.append("名册成员不在依据明确关联的范围内")
        records.append(dict(c, checked=count, issues=issues, reconciled=not issues))
    return records


def score(person, route, p):
    parts = {k: len(person["matched"][k]) if person["research_verified"] else 0 for k in AXES}
    parts["papers"] = person["paper_count"]
    parts["funding"] = int(bool(route) and route["facts"]["funding"] == "full")
    return [parts[k] for k in (p.get("priority") or PRIORITY)]


def order_key(row):
    return tuple(-v for v in row["score"]) + (row["name"].casefold(), row["id"])


def allocate(people, grouped, p):
    """Bipartite assignment. A jointly eligible person can fill only one regional target."""
    candidates = sorted((x for x in people if x["state"] == "eligible"), key=order_key)
    feasible = {x["id"]: [r for r in grouped[x["id"]] if r["state"] == "eligible"] for x in candidates}
    quotas = p.get("quotas", {})
    cap = sum(quotas.values())
    choices = {}
    for key, paths in feasible.items():
        choices[key] = {}
        for path in paths:
            region = path.get("region")
            if region in quotas:
                choices[key].setdefault(region, path["id"])

    # Add people in preference order, moving earlier selections only to other
    # valid routes. Search regions rather than recursively expanding quota slots.
    by_person, route_for = {}, {}
    movable, counts = defaultdict(dict), Counter()
    for key, options in choices.items():
        if len(by_person) == cap:
            break
        queue = deque(options)
        via = dict.fromkeys(options, key)
        while queue:
            region = queue.popleft()
            if counts[region] < quotas[region]:
                counts[region] += 1
                while region is not None:
                    pid = via[region]
                    old = by_person.get(pid)
                    if old is not None:
                        del movable[old][pid]
                    by_person[pid] = region
                    route_for[pid] = choices[pid][region]
                    if len(choices[pid]) > 1:
                        movable[region][pid] = None
                    region = old
                break
            for pid in movable[region]:
                if len(via) == len(quotas):
                    break
                for other in choices[pid]:
                    if other not in via:
                        via[other] = pid
                        queue.append(other)
    gaps = {k: n - counts[k] for k, n in p.get("quotas", {}).items()}
    target = p.get("target") or sum(p.get("quotas", {}).values())
    for x in candidates:
        key = x["id"]
        if key not in by_person and (not target or len(route_for) < target):
            route_for[key] = feasible[key][0]["id"]
        if key in route_for:
            x.update(selected=True, selected_route=route_for[key],
                     allocated_region=by_person.get(key, ""))
    return {"target": target, "shortfall": max(0, target - len(route_for)), "regions": gaps,
            "selected": len(route_for), "eligible": len(candidates)}


def decide(case):
    validate(case)
    e = Evidence(case)
    works = work_review(case, e)
    by_author, names, identifiers = defaultdict(list), Counter(), Counter()
    for w in works:
        by_author[w["person"]].append(w)
    for x in case["people"]:
        names[norm(x["name"])] += 1
        identifiers.update(v.casefold() for v in x.get("identifiers", []))
    people = []
    for x in case["people"]:
        collision = any(identifiers[v.casefold()] > 1 for v in x.get("identifiers", []))
        people.append(assess_person(x, e, by_author[x["id"]], collision, names[norm(x["name"])] > 1))
    by_id = index(people)
    paths, grouped = [], defaultdict(list)
    coverage = check_coverage(case, e)
    roster_mode = e.p.get("purpose") == "roster"
    roster_verified = {pid for c in coverage if c["reconciled"] for pid in c.get("members", [])}
    membership = defaultdict(set)
    if roster_mode:
        for c in coverage:
            if c["reconciled"]:
                for pid in c.get("members", []):
                    membership[pid].add(c["unit"])
    for r in case["routes"]:
        route = assess_route(r, by_id[r["person"]], e)
        paths.append(route)
        grouped[r["person"]].append(route)
    for x in people:
        rr = grouped[x["id"]]
        rr.sort(key=lambda r: (ROUTE_ORDER.index(r["state"]),
                               -int(r["facts"]["funding"] == "full"), r["id"]))
        best = rr[0] if rr else None
        if roster_mode:
            reasons = x["academic_fail"] + x["academic_gaps"]
            if x["id"] not in roster_verified:
                reasons.append("尚无对账完整的名册记录")
            if e.p.get("institutions") and x["institution"] not in e.p["institutions"]:
                reasons.append("人员单位不在本次名册范围")
            if x["institution"] in e.p.get("exclude_institutions", []):
                reasons.append("人员单位已排除")
            if e.p.get("departments") and not set(e.p["departments"]).intersection(
                    membership[x["id"]] | {x.get("department")}):
                reasons.append("指定院系归属尚未核实")
            state = "pending" if reasons else "listed"
        elif best:
            state = best["state"]
            reasons = best["reasons"]
        else:
            state = "excluded" if x["academic_fail"] else "pending"
            reasons = x["academic_fail"] + x["academic_gaps"] + ["尚未反查到正式培养项目"]
        x.update(state=state, best_route=best["id"] if best else "", selected=False,
                 reasons=reasons, paths=[r["id"] for r in rr], score=score(x, best, e.p))
    quota = allocate(people, grouped, e.p)
    ranking = ("listed",) + ROUTE_ORDER
    people.sort(key=lambda x: (ranking.index(x["state"]), not x["selected"], order_key(x)))
    stats = {state: sum(1 for x in people if x["state"] == state) for state in ROUTE_ORDER}
    stats.update(people=len(people), routes=len(paths), sources=len(case["sources"]),
                 works=len(works), counted=sum(w["counted"] for w in works))
    if roster_mode:
        stats["listed"] = sum(x["state"] == "listed" for x in people)
    return dict(profile=e.p, people=people, routes=paths, works=works, coverage=coverage,
                sources=[dict(s, issue=e.problem(s["id"])) for s in case["sources"]],
                queries=case["queries"], quota=quota, stats=stats)
