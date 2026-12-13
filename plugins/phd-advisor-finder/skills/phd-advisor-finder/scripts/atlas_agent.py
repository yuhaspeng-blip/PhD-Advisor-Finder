"""Bounded, resumable research agent. Public captures feed a review queue, never a verified claim."""
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit
import http.client
import re
import time

from atlas_collect import canonical, collect
from atlas_io import (KINDS, digest, fingerprint, index, inside, is_link, load,
                      merge, norm, term_key, read, require, save)
from atlas_schema import AXES, shape, string, validate
from atlas_leads import person_label

SEED_KINDS = {"roster", "directory", "lab", "notice", "funding", "publication", "faculty"}
DATE_HINT = re.compile(r"截止|延期|材料|寄达|deadline|applications?|closing date", re.I)
DOI_HINT = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)


def seeds(file, online):
    config = load(file)
    shape(config, "seeds", "", "种子文件")
    rows = config["seeds"]
    require(isinstance(rows, list) and 1 <= len(rows) <= 300, "需提供 1 到 300 个明确的公开入口")
    seen = set()
    work = Path(file).resolve().parent
    items = []
    for row in rows:
        shape(row, "url institution unit kind", "file cycle channel program", "入口")
        for field, v in row.items():
            string(v, field)
        require(row["kind"] in SEED_KINDS, "入口 kind 不支持")
        url = canonical(row["url"])
        local = None
        if "file" in row:
            filename = row["file"]
            require(not Path(filename).is_absolute() and ".." not in Path(filename).parts and
                    not re.match(r"^[A-Za-z]:", filename) and "\\" not in filename and ":" not in filename,
                    "离线网页用相对于种子文件的路径")
            local = work / filename
            require(local.suffix.lower() in (".htm", ".html") and inside(local, work) and not is_link(local)
                    and local.is_file(), "离线种子须为同目录或子目录内的 HTML 常规文件")
        else:
            require(online, "远程入口需要授权后加 --online。离线入口须指定 file")
        scope = {k: v for k, v in row.items() if k != "file"}
        scope["url"] = url
        sig = fingerprint([scope, digest(read(local, 3 << 20)) if local else "online"])
        require(sig not in seen, "种子重复")
        seen.add(sig)
        items.append((sig, scope, local))
    return items


def evidence_hints(doc, p):
    body = doc.get("text", "")
    folded = term_key(body)
    terms = {}
    for axis in AXES:
        terms[axis] = [term for term in p.get(axis, [])
                       if any(term_key(x) and term_key(x) in folded
                              for x in [term] + p.get("aliases", {}).get(term, []))]
    return dict(tags=terms, deadline_excerpt=[x[:240] for x in body.splitlines() if DATE_HINT.search(x)][:12],
                doi=sorted({s.rstrip(".,") for s in DOI_HINT.findall(body)})[:50],
                truncated=doc.get("truncated", False), visible_characters=len(body),
                charset_warnings=doc.get("charset_warnings", 0))


def listing(doc):
    raw = []
    for link in doc.get("links", []) + doc.get("table_rows", []):
        hint = person_label(link)
        if hint:
            raw.append(hint)
    return raw


def proposed(case, observations):
    """Build a patch with stable IDs. An existing reviewed record always wins."""
    existing = {kind: index(case[kind]) for kind in KINDS}
    rows = {k: {} for k in ("sources", "people", "coverage")}
    by_home = defaultdict(dict)
    for person in case["people"]:
        for url in person.get("identifiers", []):
            by_home[url][person["id"]] = {norm(n) for n in [person["name"]] + person.get("aliases", [])}
    review = []
    def scope_key(s):
        return tuple(s.get(k) for k in ("url", "kind", "institution", "program", "cycle", "channel"))
    tracked = {scope_key(s): s["id"] for s in case["sources"] if s.get("url") and s.get("verified")}
    for scope, doc in observations:
        org, unit = scope["institution"], scope["unit"]
        src = "src-" + fingerprint([scope, doc["id"]])[:14]
        entry = dict(id=src, title=doc["title"][:600], url=doc["url"], kind=scope["kind"],
                     institution=org, verified=False, checked=doc["captured_at"][:10],
                     locator="待审采集件 " + doc["id"], note="采集日仅供追溯，核对原文后更新核验日。")
        for k in ("channel", "cycle", "program"):
            if scope.get(k):
                entry[k] = scope[k]
        previous = tracked.get(scope_key(entry))
        if previous and previous != src:
            entry["review_of"] = previous
        if src not in existing["sources"]:
            rows["sources"][src] = entry
        hints = evidence_hints(doc, case["profile"])
        page = {"source": src, "capture": doc["id"], "url": doc["url"], "unit": unit,
                "hints": hints, "leads": [], "unlinked": doc.get("unlinked", []),
                "ambiguous_links": [link for link in doc.get("links", []) if link.get("ambiguous")]}
        if scope["kind"] == "faculty" and len(by_home.get(scope["url"], {})) == 1:
            pid = next(iter(by_home[scope["url"]]))
            page["profile_subject"] = pid
            entry["subjects"] = [pid]
            if pid in rows["people"]:
                rows["people"][pid]["research_sources"] = [src]
        if scope["kind"] not in ("roster", "directory", "lab"):
            review.append(page)
            continue
        roster, other = [], []
        occurrences = defaultdict(int)
        for hit in listing(doc):
            if hit["group"] == "adjacent":
                page["leads"].append(dict(hit, action="check_adjacent"))
                other.append(dict(name=hit["name"], reason="角色线索待复查 · " + hit["role"]))
                continue
            # A URL shared by different names across pages is not a stable identity.
            # Keep distinct rows; decide() blocks both until the conflict is resolved.
            plain_row = hit.get("table_position") and hit["url"] == doc["url"]
            owners = {} if plain_row else by_home[hit["url"]]
            name = norm(hit["name"])
            prior = [pid for pid, labels in owners.items() if name in labels]
            if plain_row:
                occurrences[name] += 1
                person_id = "p-" + fingerprint([scope, name, occurrences[name]])[:14]
            elif prior:
                person_id = prior[0]
            else:
                token = [org, hit["url"]] + ([name] if owners else [])
                person_id = "p-" + fingerprint(token)[:14]
                if person_id in existing["people"] or person_id in rows["people"]:
                    person_id = "p-" + fingerprint(token + [name, unit, src])[:14]
                owners[person_id] = {name}
            page["leads"].append(dict(hit, action="check_identity", person=person_id))
            if person_id not in roster:
                roster.append(person_id)
            if person_id not in existing["people"] and person_id not in rows["people"]:
                rows["people"][person_id] = dict(id=person_id, name=hit["name"], institution=org,
                    department=unit, faculty_source=src, identifiers=[] if plain_row else [hit["url"]], advisor="unknown",
                    discovery=scope["kind"] + " · " + doc["id"] +
                    (" · " + hit["table_position"] if hit.get("table_position") else ""),
                    note="网页角色线索 " + (hit["role"] or "未标明") + "。请核实个人主页与现职。" +
                    ("姓名和卡片链接存在冲突，请逐项查验。" if hit.get("alternatives") else ""))
        cid = "cov-" + fingerprint([scope, doc["id"]])[:14]
        if cid not in existing["coverage"]:
            rows["coverage"][cid] = dict(id=cid, institution=org, unit=unit, source=src, members=roster,
                                          excluded=other, complete=False,
                                          note="还有 {} 条无独立链接线索、{} 条链接冲突。核实角色、折叠区、翻页及附件后再填分母。"
                                          .format(len(page["unlinked"]), len(page["ambiguous_links"])))
        review.append(page)
    patch = {k: list(v.values()) for k, v in rows.items() if v}
    after = validate(merge(case, patch)) if patch else case
    return after, review, patch


def profile_entries(observations, already):
    """Single-level expansion to likely public profiles, strictly on the seed host."""
    candidates = []
    for scope, doc in observations:
        if scope["kind"] not in ("roster", "lab", "directory") or doc.get("origin") != "public":
            continue
        for lead in listing(doc):
            if lead["group"] in ("adjacent", "exception") or lead.get("alternatives") or lead["url"] == doc["url"]:
                continue
            u = urlsplit(lead["url"])
            if (u.scheme != "https" or u.query or u.hostname != urlsplit(doc["url"]).hostname
                    or not re.search(r"/(faculty|teacher|(?:our-)?people|profile|staff|researcher|member|user)s?/"
                                     r"[^/]+|/info/\d+/\d+\.html?$", u.path, re.I)
                    or re.search(r"logout|login|apply|sign|edit|admin|action|register|subscribe|delete|remove|"
                                 r"download|/api/|%|[;=]|\.(pdf|zip|docx?|xlsx?|exe)$", u.path, re.I)):
                continue
            try:
                url = canonical(lead["url"])
            except (ValueError, UnicodeError):
                continue
            if url in already:
                continue
            already.add(url)
            entry = {"kind": "faculty", "institution": scope["institution"], "unit": scope["unit"], "url": url}
            candidates.append((fingerprint([entry, "online"]), entry, None))
    return candidates


def run_batch(base, case, file, online=False, budget=8, refresh=False, profiles=0):
    require(1 <= budget <= 30, "每批采集预算为 1 到 30 页")
    require(0 <= profiles <= 12 and (not profiles or online), "扩展个人主页需 --online，单批上限 12 页")
    items = seeds(file, online)
    observations, errors, parked = [], [], []
    blocked = set()
    used = {"reused": 0, "requests": 0}
    pending = base / "captures" / "pending-pages.json"
    require(not is_link(pending), "不能使用链接队列")
    ledger = load(pending) if pending.exists() else {}

    def visit(entries, allowance, expanded):
        # Retry failures after untouched pages so a budget of one still makes progress.
        spent = 0
        for sig, scope, local in sorted(entries, key=lambda v: bool(ledger.get(v[0], {}).get("error"))):
            where = base / "captures" / ("seed-" + sig[:22] + ".json")
            require(not is_link(where), "不能使用链接缓存")
            host = urlsplit(scope["url"]).hostname
            if not refresh and where.exists() and not ledger.get(sig, {}).get("error"):
                receipt = load(where)
                require(receipt.get("sig") == sig, "采集记录与入口不符")
                cid = receipt["capture"]
                used["reused"] += 1
            elif spent >= allowance or (not local and host in blocked):
                parked.append(scope["url"])
                ledger.setdefault(sig, {"url": scope["url"], "group": "profile" if expanded else "seed"})
                continue
            else:
                if not local:
                    if used["requests"]:
                        time.sleep(1.1)
                    used["requests"] += 1
                spent += 1
                try:
                    output = collect(base, scope["url"], local=local, online=not local)
                except (ValueError, OSError, http.client.HTTPException) as exc:
                    errors.append({"url": scope["url"], "issue": str(exc)})
                    ledger[sig] = {"url": scope["url"], "error": str(exc),
                                   "group": "profile" if expanded else "seed"}
                    if re.search(r"HTTP (403|429)", str(exc)):
                        blocked.add(host)
                    continue
                cid = output["captures"][0]["id"]
                save(where, {"sig": sig, "capture": cid}, replace=True)
            require(isinstance(cid, str) and re.fullmatch(r"c-[0-9a-f]{18}", cid), "采集件 ID 无效")
            src = base / "captures" / (cid + ".json")
            require(not is_link(src), "不能使用链接采集件")
            doc = load(src)
            require(doc["id"] == cid, "采集编号不一致")
            observations.append((scope, doc))
            ledger.pop(sig, None)

    visit(items, budget, False)
    n_seed = len(observations)
    if profiles:
        expanded = profile_entries(observations, {i[1]["url"] for i in items})
        visit(expanded, profiles, True)
    save(pending, ledger, replace=True)
    new_case, pages, patch = proposed(case, observations)
    report = {"pages": pages, "errors": errors, "pending": parked,
              "instructions": "核对公开原文与身份，再替换整条来源或人员记录。页面关键词不代表每位成员的研究方法。"}
    key = "review-" + fingerprint(report)[:18] + ".json"
    save(base / "captures" / key, report)
    return new_case, {"review": "captures/" + key, "processed": len(pages), "reused": used["reused"],
                      "profiles": len(pages) - n_seed, "requests": used["requests"],
                      "remaining": len(parked), "errors": errors, "outstanding": len(ledger),
                      "added": {k: len(v) for k, v in patch.items()}}
