"""One projection for the interactive view, report and workbook."""
import base64
import hashlib
import json
import re
from atlas_io import ASSETS, index
from atlas_decide import label, PRIORITY


def join(xs, sep=" · "):
    return sep.join(str(x) for x in xs if x is not None and str(x) != "")


def phrase(record, names):
    return join([record.get(x) for x in names])


def compact(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def tables(r):
    p, stats, quota, quality = r["profile"], r["stats"], r["quota"], r["quality"]
    people, routes = index(r["people"]), index(r["routes"])
    rows = []
    roster = p.get("purpose") == "roster"
    role = {"candidate": "候选列命中", "pool": "师资列命中", "ambiguous": "同名待辨",
            "reference": "仅作参考", "not_found": "给定范围未见"}
    history = r.get("history", {})
    rows.append(("使用说明", ["核对项", "数值或口径", "如何使用"], [
        ["项目", p.get("title", "博士择导"), "核验时点 " + p["as_of"] + "，所有结论基于本次记录。"],
        ["范围", join(p.get("institutions", [])) or "未限定单位", "入学年度 " + p.get("cycle", "未指定") +
         "，渠道 " + (join(p.get("channels", [])) or "未限")],
        ["研究池", stats["people"], "按人员 ID 去重。先看研究匹配，再核对同一人的各条招生路径。"],
        ["可申请", stats["eligible"], "有至少一条开放且硬条件证据完整的渠道。组招不表示个人承诺。"],
        ["入选与缺口", "{0} 人入选，缺 {1} 人".format(quota["selected"], quota["shortfall"]),
         "按人去重。各地区尚缺 " + (compact(quota["regions"]) if quota["regions"] else "未设置地区目标")],
        ["排序依据", join(p.get("priority") or PRIORITY, " → "), "依次比较有依据的匹配标签数、去重成果数及全额资助状态。分数向量非录取概率。"],
        ["论文口径", p.get("since", "未限起日") + " 至 " + p["as_of"][:10],
         "每人去重，类型 " + join(p.get("paper_types") or ["journal"]) + "。合著论文按人展开，缺证不计。"],
        ["检索分支", "{}/{}".format(quality["finished_queries"], quality["planned_queries"]),
         "计入有结果或注明查无结果的计划检索。逐条见检索与待办。"],
        ["复核事项", quality["remaining"], quality["disclaimer"]],
        ["来源", stats["sources"], "编号对应来源表。核验日表示录入者查阅原文之日，线索和更正分列。"],
        ["旧表对照", len(history.get("files", [])), history.get("limit", "本次未关联历史扫描。")],
        ["运行指纹", r["case_sha256"], "仅在本地保留个人数据，分享前按用途复核。"]
    ]))
    if roster:
        info = rows[0][2]
        info[1][2] = "仅核对指定名册。未核博士资格、招生窗口、经费或意愿。"
        info[2][2] = "按人员 ID 去重，正式成员与相邻岗位分开。"
        info[3:7] = [["已核成员", stats["listed"], "按名册、任职和已对账的人员编号核对。"]]
    shortlist, all_people, gaps = [], [], []
    for x in r["people"]:
        pid = x["id"]
        match = x["matched"]
        all_people.append([pid, x["name"], x["institution"], x.get("department", ""),
                           label(x["state"]), "范围外" if roster else label(x["fit"]), "已核" if x["identity_ok"] else "待核",
                           label(x.get("advisor", "unknown")), join(match["topics"]), join(match["objects"]),
                           join(match["methods"]), "未评估" if roster else x["paper_count"], "—" if roster else join(x["score"], " / "), join(x["paths"]),
                           join(x["reasons"]), join(x["warnings"]), x.get("discovery", ""),
                           join(x["evidence"]), x.get("note", "")])
        if x["selected"]:
            b = routes[x["selected_route"]]
            shortlist.append([pid, x["name"], b["id"], b["institution"], b["program"], b["channel"],
                              label(b["mode"]), b["next_step"], b["next_at"], label(b["facts"]["funding"]),
                              label(b["facts"]["capacity"]), label(b["facts"]["consent"]),
                              join(b["warnings"]), join(x["evidence"] + b["evidence"])])
        if not x["paths"] and x["state"] != "listed":
            gaps.append([pid, x["name"], "", label(x["state"]), join(x["reasons"]), join(x["warnings"])])
    rows.append(("申请清单", ["人员 ID", "姓名", "路径", "培养单位", "项目", "渠道", "方式", "最早待办",
                          "截止与时区", "资助", "个人余量", "接收意愿", "注意事项", "来源"], shortlist))
    rows.append(("研究池", ["人员 ID", "姓名", "任职单位", "院系", "当前判断", "研究匹配", "身份", "博导标记",
                        "问题交集", "对象交集", "方法交集", "合格成果", "排序向量", "全部路径", "判断依据与缺口",
                        "提示", "发现渠道", "来源", "研究说明"], all_people))
    paths, steps = [], []
    for x in r["routes"]:
        person = people[x["person"]]
        if x["state"] != "eligible":
            gaps.append([x["person"], person["name"], x["id"], label(x["state"]),
                         join(x["reasons"]), join(x["warnings"])])
        paths.append([x["id"], x["person"], person["name"], x["institution"], x.get("department", ""),
                      x.get("region", ""), x["program"], x.get("code", ""), x.get("direction", ""),
                      x["cycle"], x["channel"], label(x.get("mode", "unknown")), label(x["eligibility"]),
                      label(x["state"]), "步骤已完成" if x["window"] == "done" else label(x["window"]),
                      x.get("opens", ""), x["next_at"], x["next_step"], label(x["facts"]["funding"]),
                      label(x["facts"]["capacity"]), label(x["facts"]["consent"]),
                      join(x["reasons"]), join(x["evidence"]), x.get("note", "")])
        for d in x.get("deadlines", []):
            steps.append([x["id"], person["name"], d["step"], d["at"], d.get("done_at", ""),
                          d.get("source", x.get("notice", ""))])
    rows.append(("招生路径", ["路径 ID", "人员", "姓名", "培养单位", "院系", "地区", "专业", "代码", "方向", "年度",
                         "批次渠道", "招生方式", "年度资格", "可申判断", "窗口", "开放时间", "最早截止", "待办步骤",
                         "资金", "个人余量", "接收意愿", "依据与缺口", "来源", "备注"], paths))
    rows.append(("申请步骤", ["路径 ID", "姓名", "步骤", "截止与时区", "已完成于", "来源"], steps))
    rows.append(("排除与待核", ["人员 ID", "姓名", "路径", "判断", "原因与未核项", "注意事项"], gaps))
    rows.append(("论文证据", ["作品 ID", "人员", "姓名", "作品", "出版物", "类型", "发表日", "作者位置", "DOI",
                          "计入", "未计原因", "来源", "说明"],
                 [[w["id"], w["person"], people[w["person"]]["name"], w["title"], w.get("venue", ""),
                   w.get("type", ""), w.get("date", ""), w.get("role", ""), w.get("doi", ""),
                   "是" if w["counted"] else "否", join(w["reasons"]), w.get("source", ""), w.get("note", "")]
                  for w in r["works"]]))
    rows.append(("机构专业覆盖", ["核对 ID", "机构", "单位与范围", "分母", "实查", "人员 ID", "其余核对项及理由",
                           "核对结果", "依据", "未查边界"],
                 [[c["id"], c["institution"], c["unit"], c.get("expected", "未知"), c["checked"],
                   join(c.get("members", [])), join([d["name"] + " · " + d["reason"] for d in c.get("excluded", [])]),
                   join(c["issues"]) or "已对账", c["source"], c.get("note", "")] for c in r["coverage"]]))
    rows.append(("检索记录", ["查询 ID", "实际检索词", "状态", "来源", "边界与原因"],
                 [[q["id"], q["query"], label(q["status"]), join(q.get("sources", [])), q.get("note", "")]
                  for q in r["queries"]]))
    rows.append(("复核待办", ["任务 ID", "优先级", "类型", "关联 ID", "任务", "建议查找内容", "受阻原因", "暂缓至"],
                 [[t["id"], t["priority"], t["kind"], t["subject"], t["action"], t["query"],
                   t.get("deferred", {}).get("reason", ""), t.get("deferred", {}).get("through", "")]
                  for t in r["tasks"]]))
    rows.append(("旧表追溯", ["人员 ID", "姓名", "文件", "表", "位置", "命中类型", "分类"],
                 [[h["person"], people[h["person"]]["name"], h["file"], h["sheet"], h["cell"], h["part"], role[h["role"]]]
                  for h in history.get("hits", [])] +
                 [[i, people[i]["name"], "", "", "", "", role[v]]
                  for i, v in history.get("summary", {}).items() if v == "not_found"]))
    rows.append(("变化记录", ["记录 ID", "类别", "变化", "字段", "旧值", "新值"],
                 [[c["id"], c["kind"], c["change"], join(c["fields"]), compact(c["before"]),
                   compact(c["after"])] for c in r.get("changes", [])]))
    rows.append(("来源索引", ["来源 ID", "标题", "直接链接", "定位", "类型", "核验日", "当前判断", "机构", "项目",
                          "年度", "渠道", "更正前编号", "说明"],
                 [[s["id"], s["title"], s.get("url", ""), s.get("locator", ""), s["kind"], s["checked"],
                   s["issue"] or "已核原文", s.get("institution", ""), s.get("program", ""), s.get("cycle", ""),
                   s.get("channel", ""), s.get("supersedes", ""), s.get("note", "")] for s in r["sources"]]))
    return rows


def esc(value):
    return re.sub(r"([\\\x60*_[\]()|#!~])", r"\\\1", str(value)).replace("&", "&amp;").replace(
        "<", "&lt;").replace(">", "&gt;").replace("\r", " ").replace("\n", " ")


def markdown(result, sheets):
    p = result["profile"]
    lines = ["# " + esc(p.get("title", "博士择导核查")), "", "核验时点为 " + esc(p["as_of"]) +
             "。结论限于本次资料。", "", "[交互检索](report.html) · [工作簿](report.xlsx) · [结构化记录](result.json)", ""]
    if p.get("purpose") == "roster":
        lines += ["**本次仅核实指定名册和人员角色，未评估研究匹配或招生资格。**", ""]
    elif p.get("search_mode") == "provided":
        lines += ["**本轮仅处理已提供的材料，未开展开放检索。**", ""]
    if not result["quality"]["passed"]:
        lines += ["**本轮还有未完成的复核或数量缺口。** 详见复核待办、覆盖范围与使用说明。", ""]
    for title, headers, rows in sheets:
        lines += ["## " + title, ""]
        if not rows:
            lines += ["本轮无对应记录。", ""]
            continue
        lines += ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
        for row in rows:
            cells = [esc(a) for a in row]
            if title == "来源索引" and row[2]:
                cells[2] = "[原文](<" + row[2].replace("|", "%7C").replace("]", "%5D").replace("[", "%5B") + ">)"
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
    return "\n".join(lines)


def html_view(result):
    # JSON lives in an inert script. Only DOM.textContent renders case values.
    data = compact(result).replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    data = data.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    template = (ASSETS / "report.html").read_text(encoding="utf-8")
    program = template.split('<script id="app">', 1)[1].split("</script>", 1)[0]
    token = base64.b64encode(hashlib.sha256(program.encode("utf-8")).digest()).decode("ascii")
    return template.replace("APP_HASH", token).replace("/*CASE_DATA*/", data)
