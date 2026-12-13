"""Versioned contract. Reject misspelled constraints instead of silently weakening them."""
import re
from atlas_io import ID, KINDS, day, index, instant, norm, public_url, require

LIST_OPTIONS = ("institutions regions programs channels departments exclude_institutions "
                "exclude_topics topics objects methods paper_types author_roles requirements "
                "priority").split()
FLAG_OPTIONS = "require_full_funding require_capacity require_consent require_advisor".split()
INT_OPTIONS = "min_papers target max_age_days".split()
BASIC = "title as_of cycle since match language purpose search_mode".split()
AXES = ("topics", "objects", "methods")
SOURCE_KINDS = "faculty directory notice publication index funding statement lab roster secondary".split()
OPTIONS = set(LIST_OPTIONS + FLAG_OPTIONS + INT_OPTIONS + BASIC + ["quotas", "aliases", "unit_targets"])
YESNO = ("yes", "no", "unknown")
SCHEMAS = {
    "sources": (
        "id kind title checked",
        "url locator verified institution cycle channel program note supersedes disputed subjects work_ids review_of"),
    "people": (
        "id name institution",
        "department faculty_source advisor research_sources topics objects methods aliases works_complete_source "
        "identifiers discovery note"),
    "works": (
        "id person title",
        "type date venue doi role source relevant author_confirmed note"),
    "routes": (
        "id person institution program cycle channel",
        "department region direction code mode listing directory criteria notice schedule_complete "
        "opens deadlines funding funding_source capacity capacity_source consent consent_source "
        "requirements note"),
    "coverage": (
        "id institution unit source",
        "expected members excluded note complete"),
    "queries": ("id query status", "sources note")
}
NESTED = {
    "people": ("research_sources", "aliases", "identifiers") + AXES,
    "queries": ("sources",), "coverage": ("members",), "sources": ("subjects", "work_ids")
}
SPECIAL = {"verified", "disputed", "author_confirmed", "relevant", "schedule_complete",
           "complete", "expected", "requirements", "deadlines", "excluded"}


def string(v, field):
    require(isinstance(v, str) and v.strip() and v == v.strip() and len(v) <= 12000 and
            not re.search(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", v),
            field + " 需为非空、首尾无空白的文本，最长 12000 字符")


def strings(seq, field):
    require(isinstance(seq, list), field + " 必须是数组")
    for item in seq:
        string(item, field)
    require(len(set(seq)) == len(seq), field + " 列表有重复值")


def shape(row, mandatory, optional, field):
    require(isinstance(row, dict), field + " 需要对象")
    need = set(mandatory.split())
    extra = set(row) - need - set(optional.split())
    require(not extra, field + " 出现未知字段 " + ", ".join(sorted(extra)))
    require(not (need - set(row)), field + " 缺字段 " + ", ".join(sorted(need - set(row))))


def validate_profile(p):
    shape(p, "as_of", " ".join(OPTIONS), "profile")
    for k, v in p.items():
        if k in LIST_OPTIONS:
            strings(v, k)
        elif k in FLAG_OPTIONS:
            require(type(v) is bool, k + " 需要 true 或 false")
        elif k in INT_OPTIONS:
            require(type(v) is int and 0 <= v <= 1000000, k + " 应为非负整数")
        elif k in BASIC:
            string(v, k)
    require(instant(p["as_of"]), "as_of 需要带时区的 ISO 时间，例如 2042-03-02T09:00:00+08:00")
    if "since" in p:
        require(day(p["since"]) <= instant(p["as_of"]).date(), "since 不能晚于核验日")
    require(p.get("match", "any") in ("any", "topic", "topic_method", "all", "topic_or_object", "none"),
            "match 取值错误")
    require(p.get("language", "both") in ("zh", "en", "both"), "language 取 zh、en 或 both")
    require(p.get("purpose", "application") in ("application", "roster"), "purpose 取 application 或 roster")
    require(p.get("search_mode", "discover") in ("discover", "provided"), "search_mode 取 discover 或 provided")
    if p.get("purpose") == "roster":
        require(p.get("match", "none") == "none" and not any(
            p.get(k) for k in FLAG_OPTIONS + ["min_papers", "requirements", "quotas", "target"]),
            "纯名册模式不使用申请或论文门槛，请单独建轮或改用 application")
    for k in ("aliases", "quotas", "unit_targets"):
        require(isinstance(p.get(k, {}), dict), k + " 应为对象")
    for school, targets in p.get("unit_targets", {}).items():
        string(school, "覆盖单位")
        require(school in p.get("institutions", []), "覆盖单位未列入目标院校 " + school)
        strings(targets, "需查分支")
        require(targets, "每个覆盖单位至少列出一个需查分支")
    for k, n in p.get("quotas", {}).items():
        string(k, "地区")
        require(type(n) is int and 0 < n <= 100000, "地区目标需为正整数")
        require(not p.get("regions") or k in p["regions"], "配额地区不在允许地区中 " + k)
    if p.get("target"):
        require(sum(p.get("quotas", {}).values()) <= p["target"], "总人数目标小于地区目标之和")
    require(not (set(p.get("institutions", [])) & set(p.get("exclude_institutions", []))),
            "同一单位不能同时列入和排除")
    require(set(p.get("priority", [])) <= {"topics", "objects", "methods", "papers", "funding"},
            "priority 只接受 topics、objects、methods、papers、funding")
    for k, alt in p.get("aliases", {}).items():
        string(k, "同义词")
        strings(alt, k)
    for k in (*AXES, "exclude_topics"):
        for word in p.get(k, []):
            require(norm(word), "研究标签应包含文字或数字")


def validate(case):
    shape(case, "schema profile " + " ".join(KINDS), "", "case")
    require(type(case["schema"]) is int and case["schema"] == 1, "暂只接受 schema 1")
    validate_profile(case["profile"])
    for kind in KINDS:
        rows = case[kind]
        require(isinstance(rows, list) and len(rows) < 100000, kind + " 需要记录数组")
        seen = set()
        for i, row in enumerate(rows):
            where = "{}[{}]".format(kind, i)
            shape(row, *SCHEMAS[kind], where)
            for k, v in row.items():
                if k in NESTED.get(kind, ()):
                    strings(v, where + "." + k)
                elif k not in SPECIAL:
                    string(v, where + "." + k)
                elif k not in ("expected", "deadlines", "requirements", "excluded"):
                    require(type(v) is bool, where + "." + k + " 需要 true 或 false")
            key = row["id"]
            require(ID.fullmatch(key) and key not in seen, "重复或非法 id " + key)
            seen.add(key)
    require(not case["routes"] or case["profile"].get("purpose") != "roster",
            "纯名册模式不判断招生路径，请为申请评估单独建轮")
    people = index(case["people"])
    sources = index(case["sources"])

    def ref(s, field):
        require(isinstance(s, str) and s in sources, field + " 引用的来源不存在 " + str(s))

    def refs(row, *keys):
        for k in keys:
            if k in row:
                ref(row[k], row["id"] + "." + k)

    works = index(case["works"])
    for s in case["sources"]:
        require(s["kind"] in SOURCE_KINDS, s["id"] + " 来源类型不支持")
        day(s["checked"])
        require(s.get("url") or s.get("locator"), s["id"] + " 需要公开网址或材料定位")
        if "url" in s:
            require(public_url(s["url"]), s["id"] + " 需要无凭据的公开 HTTP(S) 链接")
        for k, db in (("subjects", people), ("work_ids", works)):
            if k in s:
                require(s[k] and all(key in db for key in s[k]), s["id"] + " 来源关联项为空或不存在 " + k)
        refs(s, "supersedes", "review_of")
        if s.get("review_of"):
            old = sources[s["review_of"]]
            require(s["id"] != old["id"] and s.get("url") and
                    all(s.get(k) == old.get(k) for k in ("url", "kind", "institution", "cycle", "channel", "program")),
                    "review_of 必须关联相同页面和适用范围")
        if s.get("supersedes"):
            old = sources[s["supersedes"]]
            require(s["id"] != old["id"] and day(s["checked"]) >= day(old["checked"]) and
                    all(s.get(k) == old.get(k) for k in ("kind", "cycle", "institution", "channel", "program")),
                    "supersedes 只能更正同范围、同类别且不晚于本次的依据")
            require(s.get("note"), "更正须说明新旧值及依据")
    resolved = set()
    for s in sources.values():
        chain = set()
        while s.get("supersedes") and s["id"] not in resolved:
            require(s["id"] not in chain, "来源更正存在循环")
            chain.add(s["id"])
            s = sources[s["supersedes"]]
        resolved.update(chain)
    for p in people.values():
        refs(p, "faculty_source", "works_complete_source")
        require(p.get("advisor", "unknown") in YESNO, p["id"] + " 中 advisor 无效")
        require(len(set(k.casefold() for k in p.get("identifiers", []))) == len(p.get("identifiers", [])),
                p["id"] + " 重复标识")
        for s in p.get("research_sources", []):
            ref(s, p["id"])
    for r in case["works"] + case["routes"]:
        require(r["person"] in people, r["id"] + " 引用的 person 不存在")
    for w in case["works"]:
        refs(w, "source")
        if w.get("date"):
            day(w["date"])
        if w.get("doi"):
            require(re.fullmatch(r"10\.\d{4,9}/[^\s<>]+", w["doi"], re.I),
                    w["id"] + " 需要不带网址前缀的 DOI")
    signatures = {}
    for r in case["routes"]:
        key = r["id"]
        signature = tuple(r.get(k, "") for k in ("person", "institution", "department", "region", "cycle",
                                                 "channel", "program", "code", "direction"))
        require(signature not in signatures,
                key + " 与 " + signatures.get(signature, "") + " 路径重复。请区分批次、方向或代码，或更正原记录")
        signatures[signature] = key
        refs(r, "notice", "directory", "capacity_source", "funding_source", "consent_source")
        for k in ("listing", "criteria", "capacity", "consent"):
            require(r.get(k, "unknown") in YESNO, key + " 中 " + k + " 无效")
        require(r.get("mode", "unknown") in ("individual", "group", "unknown"), key + " 中 mode 无效")
        require(r.get("funding", "unknown") in ("full", "partial", "none", "competitive", "unknown"),
                key + " 中 funding 无效")
        reqs = r.get("requirements", {})
        require(isinstance(reqs, dict), key + " 中 requirements 应为对象")
        for rule, claim in reqs.items():
            string(rule, key)
            shape(claim, "value", "source note", rule)
            require(claim["value"] in YESNO, key + " 的要求需要 yes/no/unknown")
            refs(dict(claim, id=key), "source")
            if "note" in claim:
                string(claim["note"], key)
        require(isinstance(r.get("deadlines", []), list), key + " 需提供截止步骤数组")
        for d in r.get("deadlines", []):
            shape(d, "step at", "done_at source", key)
            for k, v in d.items():
                string(v, key + "." + k)
            refs(dict(d, id=key), "source")
    for c in case["coverage"]:
        refs(c, "source")
        if "expected" in c:
            require(type(c["expected"]) is int and c["expected"] >= 0, c["id"] + " 需填非负分母")
        require(all(i in people for i in c.get("members", [])), c["id"] + " 名册出现未知人员")
        require(isinstance(c.get("excluded", []), list), "excluded 需要数组")
        for item in c.get("excluded", []):
            shape(item, "name reason", "", c["id"])
            string(item["name"], c["id"])
            string(item["reason"], c["id"])
    for q in case["queries"]:
        require(q["status"] in ("done", "blocked", "empty", "skipped"), q["id"] + " 查询状态无效")
        for s in q.get("sources", []):
            ref(s, q["id"])
        require(q.get("sources") if q["status"] == "done" else q.get("note"),
                q["id"] + " 已查到的查询要有关联来源，其余情况请写明原因")
    return case
