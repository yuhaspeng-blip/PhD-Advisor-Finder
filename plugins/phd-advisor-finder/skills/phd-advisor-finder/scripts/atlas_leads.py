"""Extract reviewable roster leads. Heuristics never set application eligibility."""
from collections import Counter
import re
from urllib.parse import urlsplit
from atlas_io import fingerprint, load, is_link, require, save, norm

ROLE = re.compile(
    r"(?i)(?:^|\s|[,，|·])((?:emeritus |emerita |visiting |assistant |associate |full |research |"
    r"adjunct |honorary |distinguished |senior |principal |clinical |chair |guest |acting )*"
    r"(?:professor(?:ship)?|lecturer|research fellow|scientist|researcher|faculty|principal investigator|"
    r"graduate students?|ph\.?d\.?(?: candidate| student)?|dphil student|postdoctoral\S*|pdra|"
    r"postdoc\S*|postgraduate|undergraduate|staff|research assistant|research associate|assistant professor|students?|"
    r"visitor|visiting scholar|fellow|reader|graduate researcher|grad student|post[- ]doc\w*))\b")
CN_ROLE = re.compile(r"特聘教授|[荣榮]休教授|兼[职職]教授|客座教授|[访訪][问問][学學]者|助理教授|副教授|教授|博士[后後]|"
                     r"副研究[员員]|助理研究[员員]|研究[员員]|博士生[导導][师師]|博士生|[硕碩]士生|研究助理|[讲講][师師]|教研员")
NAV = re.compile(r"学校主页|學校主頁|返回顶部|联系我们|联系方式|招生|目录|下載|師資|學院|成員|下载|更多|公告|团队|概况|学科|研究生|人才|介绍|动态|中心|学院|成员|教师|教学|"
                 r"专业|组织|新闻|首页|服务|地图|公示|管理|政策|我们|师资|链接|研究所|"
                 r"^(?:our |all |faculty$|people|contact|read more|publications?|about|research$|staff|study|"
                 r"find |support|department|current |students?|professors\b|view |home|news|main |social|"
                 r"research group|work |search|graduate|undergraduate|skip |events?|account|login|log in)", re.I)


GROUP_TEXT = re.compile(r"\b(?:cent(?:re|er)s?|other|profiles?|faculties|professors|lecturers|"
                        r"assistants|administrative|emeritus|adjunct|professorships?|departments?|"
                        r"languages|research|faculty|staff|visitors|people|office|group|team|members?|"
                        r"scholarships?|vacancies|studies|programmes?|admissions?|alumni|directory)\b", re.I)


def role_match(text):
    return ROLE.search(text) or CN_ROLE.search(text)


def person_label(link):
    text = link["label"].strip()
    if link.get("navigation") or link.get("ambiguous") or not (1 < len(text) <= 300):
        return None
    path = urlsplit(link["url"]).path.lower()
    person_path = re.search(r"/(profiles?|staff|(?:our-)?people|teachers?|faculty|members?|person|users?)/[^/]+", path)
    hit = role_match(text)
    role = hit.group(1) if hit and hit.lastindex else hit.group() if hit else ""
    pieces = link.get("parts", [])
    # Many card layouts have separate name and title nodes. Prefer that boundary
    # over guessing how many words belong to a name or named fellowship.
    if len(pieces) >= 2 and not role_match(pieces[0]) and (
            role_match(pieces[1]) or
            (person_path and re.search(r"manager|colleague|engineer|administrator|URF|technician|chair", pieces[1], re.I))):
        name, role = pieces[0], " ".join(pieces[1:])[:200]
    elif hit:
        name = text[:hit.start()].strip() or text[hit.end():].strip()
        if text[:hit.start()].strip():
            role = text[hit.start():].strip(" ,，|·-()（）")
    else:
        name = text
    name = re.sub(r"^(prof\.?|dr\.?)\s+", "", name, flags=re.I).strip(" ,，|·-()（）")
    if re.fullmatch(r"[\u4e00-\u9fff·\s]+", name):
        name = re.sub(r"\s+", "", name)
    cn_name = bool(re.fullmatch(r"[\u4e00-\u9fff·]{2,6}", name))
    if NAV.search(name) or GROUP_TEXT.search(name) or re.search(r"^(of|in|and|for|at|from)\b", name, re.I):
        return None
    if not (cn_name or (hit or person_path) and len(name.split()) in range(2, 8)):
        return None
    if not norm(name) or re.search(r"\d|@|[/=<>:;!?]", name) or len(name) > 100:
        return None
    if re.search(r"post[- ]?doc|pdra|student|^(?:post|under)graduate\b|assistant$|博士[后後]|博士生$|"
                 r"[硕碩]士生|研究助理(?!教授)|candidate|manager|administrator", role, re.I):
        group = "adjacent"
    elif re.search(r"emerit|honorary|visit|guest|adjunct|[荣榮]休|客座|兼[职職]|[访訪][问問]", role, re.I):
        group = "exception"
    elif re.search(r"professor|lecturer|faculty|investigator|教授|[讲講][师師]|博士生[导導][师師]", role, re.I):
        group = "faculty_hint"
    else:
        group = "unresolved"
    result = dict(name=name, role=role.strip(), group=group, url=link["url"], label=text)
    if link.get("table_position"):
        result["table_position"] = link["table_position"]
    if link.get("alternatives"):
        result["alternatives"] = link["alternatives"]
    return result


def table_entry(cells, state, url):
    """Prefer an explicit table heading. Never infer a name from the cell before a role."""
    if not 2 <= len(cells) <= 18:
        return
    headings = [norm(s) for s in cells]
    names = {"姓名", "教师姓名", "导师姓名", "教師姓名", "導師姓名", "name", "fullname", "facultyname"}
    roles = {"职称", "職稱", "职务", "職務", "岗位", "職位", "title", "position", "rank", "jobtitle"}
    if any(x in names for x in headings):
        state["name"] = next(i for i, x in enumerate(headings) if x in names)
        state["role"] = next((i for i, x in enumerate(headings) if x in roles), None)
        return
    numbered = bool(re.fullmatch(r"\s*\d{1,5}[.、]?\s*", cells[0]))
    if "name" not in state and not numbered and len(cells) != 2:
        return
    col = state.get("name", int(numbered))
    if col >= len(cells):
        return
    name = cells[col].strip()
    idx = state.get("role")
    if idx is None:
        idx = next((i for i, v in enumerate(cells) if i != col and role_match(v)), None)
    if idx is None or idx >= len(cells) or not name:
        return
    role = cells[idx].strip()
    if len(role) > 180 or "@" in role or not role_match(role):
        return
    hit = dict(label=name + " " + role, parts=[name, role], url=url, lane="possible_person",
               table_position="表 {} 第 {} 行".format(state["table"], state["row"]))
    if person_label(hit):
        return hit


def card_pair(lines, url):
    """Accept a single plausible name and title pair in a bounded card."""
    pairs = []
    for i, (name, role) in enumerate(zip(lines, lines[1:])):
        if (not role_match(role) or role_match(name) or len(role) > 200 or len(name) > 100
                or "@" in role or "://" in role):
            continue
        link = dict(label=name + " " + role, url=url, parts=[name, role], lane="possible_person")
        if person_label(link):
            pairs.append((i, link))
    return pairs[0] if len(pairs) == 1 else None


def leads(base, capture=None):
    files = sorted((base / "captures").glob("c-*.json"))
    records, doi, sites, unlinked, ambiguous = {}, {}, [], [], []
    for path in files:
        if capture and path.stem != capture:
            continue
        require(not is_link(path), "采集件不能为链接")
        doc = load(path)
        sites.append(doc["id"])
        unlinked.extend(dict(row, capture=doc["id"]) for row in doc.get("unlinked", []))
        for link in doc.get("links", []) + doc.get("table_rows", []):
            if link.get("ambiguous"):
                ambiguous.append(dict(link, capture=doc["id"]))
            person = person_label(link)
            if person:
                lead_id = "lead-" + fingerprint([person["name"], person["url"], person.get("table_position")])[:14]
                item = records.setdefault(lead_id, dict(person, id=lead_id, appearances=[], verified=False))
                item["appearances"].append(doc["id"])
            if re.match(r"^https?://(?:dx\.)?doi\.org/10\.", link["url"], re.I):
                doi[link["url"].split("/", 3)[3]] = doc["id"]
        for w in doc.get("works", []):
            if w.get("doi"):
                doi[w["doi"]] = doc["id"]
    require(sites, "没有匹配的采集件")
    rows = list(records.values())
    report = {"captures": sites, "people_leads": rows, "doi_leads": doi,
              "counts": dict(Counter(x["group"] for x in rows)), "unlinked": unlinked, "ambiguous_links": ambiguous,
              "warning": "仅启发式提取可见链接，页面可能缺项。查原始名册、翻页与同名者后才可入库。"}
    key = "leads-" + fingerprint(report)[:18]
    save(base / "captures" / (key + ".json"), report)
    return {"file": "captures/" + key + ".json", "people": len(rows), "doi": len(doi),
            "counts": report["counts"], "unlinked": len(unlinked), "ambiguous_links": len(ambiguous),
            "preview": rows[:4]}
