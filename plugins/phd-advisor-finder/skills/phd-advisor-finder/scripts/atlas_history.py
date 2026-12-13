"""Read-only CSV and OOXML inventory. Never executes macros, formulas or linked resources."""
import csv
import io
import posixpath
import re
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile
from atlas_io import CaseError, digest, fingerprint, index, is_link, norm, read, require, save, inside

MAX = 48 * 1024 * 1024
HEADINGS = {norm(t) for t in (
    "姓名", "导师", "姓名（中文）", "中文名", "英文名", "导师姓名", "教授", "教授姓名", "老师姓名", "教师姓名",
    "博士生导师", "博导", "招生导师", "导师名", "导师中文名", "导师英文名", "导师中英文", "导师姓名中英文",
    "name", "advisor", "adviser", "supervisor", "faculty", "faculty name", "professor", "advisor name",
    "supervisor name", "potential advisor", "potential supervisor", "phd supervisor", "faculty member")}


def local(tag):
    return tag.rsplit("}", 1)[-1]


def col(i):
    name = ""
    while i:
        i, n = divmod(i-1, 26)
        name = chr(65+n) + name
    return name


def parts(z):
    entries = z.infolist()
    require(len(entries) < 12000 and len(set(z.namelist())) == len(entries) and
            sum(i.file_size for i in entries) <= MAX * 4 and
            all(i.file_size <= MAX and not (i.flag_bits & 1) for i in entries),
            "工作簿含重复条目、加密或展开后超过限额")
    return set(z.namelist())


def xml(z, path):
    raw = z.read(path)
    require(b"\x00" not in raw and not re.search(br"<!\s*(?:DOCTYPE|ENTITY)", raw, re.I),
            "只接受无 DTD 的 UTF-8 表格")
    return ET.fromstring(raw)


def rels(z, archive, parent):
    folder, leaf = posixpath.split(parent)
    path = posixpath.join(folder, "_rels", leaf + ".rels")
    if path not in archive:
        return {}
    out = {}
    for node in xml(z, path):
        if local(node.tag) != "Relationship":
            continue
        target = node.attrib.get("Target", "")
        if node.attrib.get("TargetMode") != "External":
            target = posixpath.normpath(posixpath.join(folder, target)).lstrip("/")
            require(not target.startswith("../"), "包内关系路径无效")
        out[node.attrib["Id"]] = (target, node.attrib.get("Type", "").rsplit("/", 1)[-1])
    return out


def rid(node):
    return next((v for k, v in node.attrib.items() if local(k) == "id"), "")


def flatten(node):
    return "".join(x.text or "" for x in node.iter() if local(x.tag) == "t")


def from_book(data):
    with ZipFile(io.BytesIO(data)) as z:
        listed = parts(z)
        shared = []
        if "xl/sharedStrings.xml" in listed:
            shared = [flatten(x) for x in xml(z, "xl/sharedStrings.xml") if local(x.tag) == "si"]
        workbook = "xl/workbook.xml"
        links = rels(z, listed, workbook)
        for node in xml(z, workbook).iter():
            if local(node.tag) != "sheet":
                continue
            part, kind = links.get(rid(node), ("", ""))
            meta = {"sheet": node.attrib["name"], "state": node.attrib.get("state", "visible"),
                    "type": kind or "unknown"}
            require(part in listed, "工作表关系指向的条目不存在")
            if kind != "worksheet":
                yield meta, []
                continue
            root, mapping = xml(z, part), rels(z, listed, part)
            rows = []
            meta["hyperlink_count"] = 0
            for c in root.iter():
                tag = local(c.tag)
                if tag == "c":
                    address = c.get("r", "")
                    require(re.fullmatch("[A-Z]{1,3}[1-9][0-9]*", address), "单元格缺标准坐标")
                    for piece in c:
                        key = local(piece.tag)
                        if key not in ("f", "v", "is"):
                            continue
                        v = flatten(piece) if key == "is" else piece.text
                        if key == "v" and c.get("t") == "s":
                            require(v and v.isdigit() and int(v) < len(shared), "共享字符串索引错误")
                            v = shared[int(v)]
                        if v:
                            rows.append((address, "formula" if key == "f" else "cell", v))
                elif tag == "hyperlink":
                    meta["hyperlink_count"] += 1
                    pos = c.get("ref", "")
                    url = mapping.get(rid(c), ("", ""))[0]
                    for text in (url, c.get("location"), c.get("display"), c.get("tooltip")):
                        if text:
                            rows.append((pos, "link", text))
            for target, typ in mapping.values():
                if typ.lower() in ("comments", "threadedcomment", "threadedcomments") and target in listed:
                    for item in xml(z, target).iter():
                        if local(item.tag) in ("comment", "ThreadedComment", "threadedComment"):
                            rows.append((item.get("ref", ""), "comment", "".join(item.itertext())))
            yield meta, rows


def from_csv(data):
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = data.decode("gb18030")
    lines = csv.reader(io.StringIO(content, newline=""))
    yield {"sheet": "CSV", "state": "visible", "type": "worksheet"}, (
        (col(i) + str(n), "cell", value)
        for n, row in enumerate(lines, 1) for i, value in enumerate(row, 1) if value)


def scan(base, case, inputs, rules=None, inventory=False):
    people = index(case["people"])
    require(people or inventory, "审计前先建立研究池。只查工作表与表头可使用 inspect")
    mapping = {}
    for rule in rules or []:
        require(isinstance(rule, dict) and set(rule) <= {"file", "sheet", "column", "role", "from_row", "to_row"}
                and all(isinstance(rule.get(k), str) for k in ("file", "sheet", "column", "role"))
                and re.fullmatch("[A-Z]{1,3}", rule["column"])
                and rule["role"] in ("candidate", "pool"), "列映射须填 file、sheet、column、role")
        key = (rule["file"], rule["sheet"], rule["column"])
        require(key not in mapping, "列映射重复")
        lo, hi = rule.get("from_row", 1), rule.get("to_row", 1048576)
        require(type(lo) is int and type(hi) is int and 0 < lo <= hi, "列映射的行区间有误")
        mapping[key] = (rule["role"], lo, hi)
    paths = []
    for value in inputs:
        raw = Path(value)
        require(not is_link(raw), "不读取输入链接")
        root = raw.resolve()
        require(root.exists() and not inside(root, base), "请指定工作目录之外的历史文件或文件夹")
        items = sorted(root.glob("*")) if root.is_dir() else [root]
        for path in items:
            if is_link(path) or not path.is_file() or path.name.startswith("~$"):
                continue
            if path.suffix.casefold() in (".xlsx", ".csv"):
                paths.append(path)
    require(paths and len(set(p.name.casefold() for p in paths)) == len(paths),
            "需指定不重名的 .xlsx 或 .csv 文件。目录只取当前层，可传多个路径")
    tokens = defaultdict(set)
    for x in people.values():
        for s in [x["name"]] + x.get("aliases", []) + x.get("identifiers", []):
            if norm(s):
                tokens[norm(s)].add(x["id"])
    require(tokens or inventory, "没有可检索姓名")
    # Bucket keys by the first two normalized characters to avoid a people × cells scan.
    prefixes = defaultdict(list)
    for token in tokens:
        if len(token) > 1:
            prefixes[token[:2]].append(token)
    sheets, hits, files = [], [], []
    seen_columns = set()
    hints, warnings = [], []
    for path in paths:
        data = read(path, MAX)
        checksum = digest(data)
        try:
            source = from_csv(data) if path.suffix.casefold() == ".csv" else from_book(data)
            for meta, cells in source:
                counts = defaultdict(int)
                suggested, confirmed, partial = {}, defaultdict(int), defaultdict(int)
                for addr, kind, val in cells:
                    counts[kind] += 1
                    where = re.match(r"([A-Z]+)([0-9]+)", addr)
                    key = (path.name, meta["sheet"], where.group(1) if where else "")
                    seen_columns.add(key)
                    role, lo, hi = mapping.get(key, ("reference", 1, 1048576))
                    s = norm(val)
                    if kind == "cell" and where and int(where.group(2)) <= 30 and s in HEADINGS:
                        suggested.setdefault(key[2], {"column": key[2], "header_row": int(where.group(2)),
                                                       "heading": val.strip()[:80]})
                    if inventory and not tokens:
                        continue
                    matches = set()
                    if s in tokens:
                        matches.add(s)
                    for i in range(len(s)-1):
                        for token in prefixes.get(s[i:i+2], ()):
                            if s.startswith(token, i):
                                matches.add(token)
                    if where and kind == "cell" and matches:
                        if s in tokens:
                            confirmed[key[2]] += 1
                        else:
                            partial[key[2]] += 1
                    if inventory:
                        continue
                    for match in sorted(matches):
                        for pid in sorted(tokens[match]):
                            exact = s == match and kind == "cell" and where and lo <= int(where.group(2)) <= hi
                            status = "ambiguous" if len(tokens[match]) > 1 else (role if exact else "reference")
                            hits.append({"person": pid, "file": path.name, "sheet": meta["sheet"], "cell": addr,
                                         "part": kind, "role": status, "exact": bool(exact)})
                            require(len(hits) <= 150000, "命中过多，请去掉过短别名或缩小范围")
                sheets.append(dict(meta, file=path.name, counts=dict(counts)))
                for column in sorted(set(suggested) | set(confirmed), key=lambda x: (-confirmed[x], x)):
                    hint = dict(suggested.get(column, {"column": column}), file=path.name, sheet=meta["sheet"],
                                exact_cells=confirmed[column], embedded_cells=partial[column])
                    hints.append(hint)
                for mapkey, rule in mapping.items():
                    if mapkey[:2] == (path.name, meta["sheet"]):
                        column = mapkey[2]
                        if not confirmed[column] and partial[column]:
                            warnings.append({"file": path.name, "sheet": meta["sheet"], "column": column,
                                             "issue": "映射列只有内嵌姓名，不能作为正式名单。请核对姓名列及表头。",
                                             "try_columns": sorted(k for k in suggested if confirmed[k])})
        except (BadZipFile, ET.ParseError, csv.Error, KeyError, RuntimeError, UnicodeError) as exc:
            raise CaseError("无法安全读取工作簿 " + path.name) from exc
        require(digest(read(path, MAX)) == checksum, "输入在扫描期间变化，请重试")
        files.append({"file": path.name, "sha256": checksum})
    totals = {"files": len(files), "sheets": len(sheets),
              "hidden": sum(1 for s in sheets if s["state"] != "visible"),
              "hyperlinks": sum(s.get("hyperlink_count", 0) for s in sheets)}
    if inventory:
        return dict(totals, columns=hints, inventory=sheets, note="列名仅供定位，正式候选与师资池须按材料用途明确映射。")
    missing = sorted(set(mapping) - seen_columns)
    require(not missing, "以下映射列未读到任何内容 " + str(missing))
    grouped = defaultdict(set)
    for h in hits:
        grouped[h["person"]].add(h["role"])
    summary = {pid: next((role for role in ("candidate", "pool", "ambiguous", "reference")
                          if role in grouped[pid]), "not_found") for pid in people}
    report = {"files": files, "sheets": sheets, "hits": hits, "summary": summary, "rules": rules or [],
              "columns": hints, "warnings": warnings,
              "people_sha256": roster_hash(case),
              "limit": "仅核文本、缓存值、公式字符串、链接和批注。未 OCR，未执行外部引用。精确命中仍须人工核实身份。"}
    key = "audit-" + fingerprint(report)[:18]
    save(base / "history" / (key + ".json"), report)
    return dict(totals, audit=key, hits=len(hits), summary=summary, warnings=warnings)


def roster_hash(case):
    return fingerprint(sorted((x["id"], x["name"], x.get("aliases", []), x.get("identifiers", []))
                              for x in case["people"]))
