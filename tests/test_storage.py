import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins/phd-advisor-finder/skills/phd-advisor-finder"
sys.path.insert(0, str(SKILL / "scripts"))

from advisor import cli, execute, inspect_run, project_result
from atlas_io import ASSETS, CaseError, load, merge, public_url, save, workspace
from atlas_agent import listing
from atlas_leads import leads
from atlas_history import scan, from_book, col
from atlas_collect import parse_page, collect, remote_address, canonical, crossref
from atlas_schema import validate
from atlas_tables import tables, html_view
from atlas_xlsx import workbook


def run(base, cmd, *rest):
    args = cli().parse_args([cmd, "-w", str(base)] + [str(x) for x in rest])
    return execute(args)


class LocalFiles(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.base = self.dir / "测试 空格"
        self.c = load(ASSETS / "example.json")

    def tearDown(self):
        self.temp.cleanup()

    def init(self):
        run(self.base, "init", "--case", ASSETS / "example.json")

    def test_doctor(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")):
            self.assertEqual(execute(cli().parse_args(["doctor"]))["offline_test"], "ok")

    def test_demo_hash_and_immutability(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")):
            r = run(self.base, "demo")
            with self.assertRaises(CaseError):
                run(self.base, "demo")
            same = run(self.base, "run")
            self.assertEqual(same["run_id"], r["run_id"])
            folder = inspect_run(self.base, r["run_id"])
            self.assertEqual(len(list(folder.iterdir())), 6)
            (folder / "report.md").write_text("modified", encoding="utf-8")
            with self.assertRaises(CaseError):
                inspect_run(self.base, r["run_id"])
            with self.assertRaises(CaseError):
                run(self.base, "run")

    def test_output_paths_outside_skill(self):
        with self.assertRaises(CaseError):
            workspace(SKILL / "sample-write", True)
        with self.assertRaises(CaseError):
            inspect_run(self.base, "../other")
        self.init()
        with self.assertRaises(CaseError):
            run(self.base, "freeze", "--label", "../bad")

    def test_atomic_bad_update(self):
        self.init()
        original = (self.base / "case.json").read_bytes()
        f = self.dir / "patch.json"
        save(f, {"routes": [{"id": "new", "person": "none"}]})
        with self.assertRaises(CaseError):
            run(self.base, "merge", f)
        self.assertEqual((self.base / "case.json").read_bytes(), original)
        self.assertFalse((self.base / ".advisor.lock").exists())

    def test_revisions_and_baseline(self):
        r = run(self.base, "demo")
        f = self.dir / "patch.json"
        save(f, {"profile": {"as_of": "2042-04-03T16:00+08:00"}})
        with self.assertRaises(CaseError):
            run(self.base, "merge", f, "--expect", "not-current")
        revision = run(self.base, "merge", f, "--expect", r["case_sha256"])
        self.assertTrue(revision["changed"])
        self.assertEqual(load(self.base / "revisions" / (r["case_sha256"] + ".json")), self.c)
        out = run(self.base, "run", "--baseline", r["run_id"])
        self.assertGreater(out["changes"], 1)
        self.assertEqual(out["stats"]["eligible"], 1)
        self.assertEqual(run(self.base, "verify", "--run", r["run_id"])["files"], 5)

    def test_no_unapproved_replacement_or_removal(self):
        before = self.c["people"][0]
        with self.assertRaises(CaseError):
            merge(self.c, {"people": [dict(before, name="新值")]})
        with self.assertRaises(CaseError):
            validate(merge(self.c, {"people": [{"id": before["id"], "remove": True}]}, True))
        self.assertEqual(merge(self.c, {"people": [before]}), self.c)

    def test_utf8_bom_and_duplicate_keys(self):
        f = self.dir / "profile.json"
        save(f, b'\xef\xbb\xbf{"target":3}')
        self.assertEqual(load(f), {"target": 3})
        save(f, '{"target":1,"target":2}', replace=True)
        with self.assertRaises(CaseError):
            load(f)

    def test_held_out_freeze_and_edit(self):
        self.init()
        sha = run(self.base, "freeze")["sha256"]
        f = self.dir / "truth.json"
        save(f, {"pool": "selected", "positive": ["P01", "P02"], "negative": ["P03"]})
        outcome = run(self.base, "evaluate", f)
        self.assertEqual((outcome["passed"], outcome["snapshot"]), (True, sha))
        self.assertEqual(outcome["outside_holdout"], [])
        upd = self.dir / "later.json"
        save(upd, {"profile": {"as_of": "2042-04-03T16:00+08:00"}})
        run(self.base, "merge", upd)
        with self.assertRaises(CaseError):
            run(self.base, "freeze")
        self.assertTrue(run(self.base, "evaluate", f)["passed"])
        self.assertNotEqual(run(self.base, "freeze", "--label", "second")["sha256"], sha)

    def test_formula_injection_and_html_content(self):
        hostile = '</script><script>window.fault=1</script><img onerror="window.fault=1">'
        self.c["people"][0].update(name="=1+1", note=hostile)
        r = project_result(self.c, self.dir)
        html = html_view(r)
        self.assertNotIn(hostile, html)
        self.assertNotIn("innerHTML", html)
        self.assertIn("connect-src 'none'", html)
        self.assertEqual(html.count("</script>"), 2)
        with ZipFile(io.BytesIO(workbook(tables(r)))) as z:
            self.assertEqual(z.testzip(), None)
            for n in z.namelist():
                xml = ET.fromstring(z.read(n))
                self.assertFalse(any(i.tag.endswith("}f") for i in xml.iter()))
            self.assertIn(b"=1+1", z.read("xl/worksheets/sheet3.xml"))

    def test_all_exports_without_records(self):
        run(self.base, "init")
        r = run(self.base, "run")
        self.assertEqual(r["stats"]["people"], 0)
        self.assertFalse(r["quality"]["passed"])
        b = (self.base / r["output"] / "report.xlsx").read_bytes()
        self.assertEqual(len(list(from_book(b))), 13)

    def test_link_targets_and_workbook_text(self):
        url = "https://papers.example/sub//id?volume=5&chapter=2#citation"
        self.c["sources"][0]["url"] = url
        matrix = tables(project_result(self.c, self.dir))
        body = workbook(matrix)
        items = list(from_book(body))
        self.assertEqual(len(items), 13)
        self.assertEqual(len(matrix), len(items))
        for (name, headers, expected), (meta, cells) in zip(matrix, items):
            self.assertEqual(meta["sheet"], name)
            values = {adr: value for adr, k, value in cells if k == "cell"}
            for i, row in enumerate([headers] + expected, 1):
                for j, val in enumerate(row, 1):
                    self.assertEqual(values.get(col(j)+str(i), ""), str(val))
        self.assertTrue(any(k == "link" and url == value for _, k, value in items[-1][1]))

    def test_baseline_csv_and_xlsx(self):
        self.init()
        inputs = self.dir / "旧资料"
        inputs.mkdir()
        old = inputs / "old.csv"
        save(old, "备选,说明\n叶澄,参考闻锦\n苏染,见网页\n")
        pool = inputs / "records.xlsx"
        save(pool, workbook([("全量", ["姓名"], [["江棉"], ["陆青纱"]])]))
        original = [f.read_bytes() for f in [old, pool]]
        mapping = self.dir / "rules.json"
        save(mapping, [{"file": old.name, "sheet": "CSV", "column": "A", "from_row": 2, "role": "candidate"},
                       {"file": pool.name, "sheet": "全量", "column": "A", "from_row": 2, "role": "pool"}])
        r = run(self.base, "scan", inputs, "--rules", mapping)
        self.assertEqual(r["summary"]["P02"], "candidate")
        self.assertEqual(r["summary"]["P01"], "ambiguous")
        self.assertEqual(r["summary"]["P04"], "ambiguous")
        self.assertEqual(r["summary"]["P03"], "reference")
        self.assertEqual(r["summary"]["P05"], "pool")
        self.assertEqual(r["summary"]["P06"], "not_found")
        self.assertEqual(original, [f.read_bytes() for f in [old, pool]])
        r2 = run(self.base, "run", "--audit", r["audit"])
        self.assertEqual(load(self.base / r2["output"] / "result.json")["history"]["summary"], r["summary"])
        data = load(self.base / "case.json")
        data["people"][1]["aliases"] = ["Another Name"]
        save(self.base / "case.json", data, replace=True)
        with self.assertRaises(CaseError):
            run(self.base, "run", "--audit", r["audit"])

    def test_inventory_and_mapped_column_mismatch(self):
        self.init()
        old, mapfile = self.dir / "read.csv", self.dir / "rules.json"
        save(old, "专业,导师\n古籍 · 叶澄,叶澄\n")
        inventory = run(self.base, "inspect", old)
        self.assertEqual(inventory["sheets"], 1)
        guide = inventory["columns"][0]
        self.assertEqual((guide["column"], guide["exact_cells"], guide["header_row"]), ("B", 1, 1))
        rule = {"file": old.name, "sheet": "CSV", "column": "A", "from_row": 2, "role": "candidate"}
        save(mapfile, [rule])
        audit = run(self.base, "scan", old, "--rules", mapfile)
        self.assertEqual(audit["summary"]["P02"], "reference")
        self.assertEqual(audit["warnings"][0]["try_columns"], ["B"])
        result = run(self.base, "run", "--audit", audit["audit"])
        self.assertFalse(result["quality"]["checks"]["history_map"])
        save(mapfile, [dict(rule, column="B")], replace=True)
        fixed = run(self.base, "scan", old, "--rules", mapfile)
        self.assertEqual((fixed["warnings"], fixed["summary"]["P02"]), ([], "candidate"))

    def test_hidden_sheet_formula_link_and_comment(self):
        raw = workbook([("Hidden", ["A"], [["abc"]])])
        new = io.BytesIO()
        with ZipFile(io.BytesIO(raw)) as src, ZipFile(new, "w") as z:
            for key in src.namelist():
                buf = src.read(key)
                if key == "xl/workbook.xml":
                    buf = buf.replace(b'sheetId="1"', b'state="hidden" sheetId="1"')
                if key == "xl/worksheets/sheet1.xml":
                    buf = buf.replace(b"</sheetData>", b'<row r="3"><c r="A3"><f>HYPERLINK("Su Ran")</f></c></row></sheetData>')
                    buf = buf.replace(b"</worksheet>", b'<hyperlinks><hyperlink ref="B3" r:id="r1"/></hyperlinks></worksheet>')
                z.writestr(key, buf)
            z.writestr("xl/worksheets/_rels/sheet1.xml.rels",
                       '<Relationships><Relationship Id="r1" Type="uri/hyperlink" TargetMode="External" '
                       'Target="https://research.example/person/su-ran"/>'
                       '<Relationship Id="r2" Type="uri/comments" Target="../comments1.xml"/></Relationships>')
            z.writestr("xl/comments1.xml", '<comments><commentList><comment ref="B2"><text><t>Su Ran</t></text></comment></commentList></comments>')
        f = self.dir / "earlier.xlsx"
        save(f, new.getvalue())
        self.init()
        r = scan(self.base, self.c, [f])
        old = load(self.base / "history" / (r["audit"]+".json"))
        self.assertEqual(old["sheets"][0]["state"], "hidden")
        self.assertEqual({h["part"] for h in old["hits"]}, {"formula", "comment", "link"})
        self.assertEqual(old["summary"]["P01"], "reference")

    def test_reject_xml_declarations(self):
        b = io.BytesIO()
        with ZipFile(b, "w") as z:
            z.writestr("xl/workbook.xml", "<!DOCTYPE x><x/>")
        with self.assertRaises(CaseError):
            list(from_book(b.getvalue()))

    def test_suspicious_url(self):
        for url in ["javascript:alert(1)", "file:///etc/x", "https://localhost", "https://user" + "@" + "domain.example",
                    "https://127.0.0.1/test", "https://demo.example/?token=x", "https://paper.example/\\bad"]:
            self.assertFalse(public_url(url), url)
        with self.assertRaises(CaseError):
            canonical("http://example.org")
        with self.assertRaises(CaseError):
            canonical("https://demo.example:8443")

    def test_private_resolution_rejected(self):
        with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]):
            with self.assertRaises(CaseError):
                remote_address("university.example")

    def test_no_network_without_opt_in(self):
        self.init()
        with patch("socket.getaddrinfo", side_effect=AssertionError("DNS")):
            with self.assertRaises(CaseError):
                collect(self.base, "https://university.example/faculty")
            with self.assertRaises(CaseError):
                crossref(self.base, doi="10.1234/PAPER")

    def test_metadata_capture_not_verified(self):
        self.init()
        payload = {"status": "ok", "message": {"title": ["Test"], "author": [{"family": "Scholar"}],
                   "DOI": "10.1234/pc", "published-print": {"date-parts": [[2041, 5]]}}}
        expected = json.dumps(payload).encode()
        with patch("atlas_collect.fetch", return_value=(expected, "https://records.example/works/book", "utf8")):
            response = crossref(self.base, doi="10.1234/pc", online=True)
        self.assertEqual(response["works"][0]["dates"]["published-print"], "2041-05")
        self.assertEqual(load(self.base / "case.json"), self.c)
        f = self.base / "captures" / (response["capture"]["id"] + ".json")
        self.assertFalse(load(f)["verified"])

    def test_local_html_skips_code(self):
        html = ('<title>People</title><script>irrelevant()</script><a href="/people/sky">沈青</a>'
                '<a href="javascript:fake()">fake</a><p>博士招生</p>')
        parsed = parse_page(html.encode(), "https://faculty.example/people")
        self.assertEqual(len(parsed["links"]), 1)
        self.assertNotIn("irrelevant", parsed["text"])
        self.assertEqual(listing(parsed)[0]["name"], "沈青")
        self.assertEqual(parsed["excerpts"], ["博士招生"])

    def test_roles_from_separate_nodes(self):
        titles = [("Asta Reed", "Visiting Scholar", "exception"), ("Eli Leaf", "Visitor - Long Term", "exception"),
                  ("Cam Pine", "Emeritus Professor of Music", "exception"),
                  ("Ella Woods", "Visiting Research Fellow", "exception"), ("秦澄", "副教授", "faculty_hint"),
                  ("Aria Hart", "Associate Professor", "faculty_hint"),
                  ("Livia Mae", "DPhil Student", "adjacent"), ("Xeno Elm", "Doctoral Fellow", "unresolved"),
                  ("Blair North", "Postgraduate", "adjacent")]
        html = "".join('<a href="/our-people/{}"><div>{}</div><div>{}</div></a>'.format(i, n, t)
                       for i, (n, t, _) in enumerate(titles))
        result = listing(parse_page(html.encode("utf8"), "https://teams.example/roster"))
        self.assertEqual([(x["name"], x["group"]) for x in result], [(x[0], x[2]) for x in titles])

    def test_navigation_and_mixed_image_cards(self):
        source = ('<nav><a href="/people/team">Other Faculty</a></nav>'
                  '<a class="main-menu-link" href="/people/about">Arts Studies</a>'
                  '<div><a href="/people/nia-frost"><img></a><h6>Nia Frost</h6>'
                  '<h6>Associate Professorship / Professorship</h6></div>'
                  '<div><a href="/people/stone-reed"><img></a><h6><a href="/shared">Stone Reed</a></h6>'
                  '<h6>Assistant Professor<br>Programme Director</h6></div>'
                  '<div><a href="/people/sky-oak"><img></a><h6><a href="/shared">Sky Oak</a></h6>'
                  '<h6>Lecturer</h6></div><div><h4>綠林</h4><p>講師</p></div>')
        doc = parse_page(source.encode(), "https://demo.example/members")
        result = listing(doc)
        self.assertEqual([x["name"] for x in result], ["Nia Frost", "Stone Reed", "Sky Oak"])
        self.assertTrue(all(x["group"] == "faculty_hint" for x in result))
        self.assertEqual([x["name"] for x in doc["unlinked"]], ["綠林"])
        self.assertEqual(result[1]["role"], "Assistant Professor Programme Director")
        self.assertEqual(result[-1]["alternatives"], ["https://demo.example/shared"])
        self.assertEqual(result[-1]["url"], "https://demo.example/people/sky-oak")
        self.assertTrue(any(x.get("ambiguous") for x in doc["links"]))

    def test_ambiguous_shared_link_and_cutoff(self):
        source = ('<a href="/people/bio">Asta Reed Professor</a>'
                  '<a href="/people/bio">June Night Professor</a><p>' + 'a' * 3100 + '</p>')
        doc = parse_page(source.encode(), "https://demo.example/members")
        self.assertEqual(listing(doc), [])
        self.assertTrue(doc["links"][0]["ambiguous"])
        self.assertTrue(doc["truncated"])

    def test_numbered_faculty_table_distinguishes_subject_from_name(self):
        html = ('<div class="asidenav"><ul><li class="navli"><a href="/unit">修复系</a></li></ul></div>'
                '<a href="/main">学校主页</a><table>'
                '<tr><td>1</td><td>云 纱</td><td>织物</td><td>副教授，系主任</td></tr>'
                '<tr><td>2</td><td>Grey Sea</td><td>织物</td><td>讲师</td></tr></table>')
        doc = parse_page(html.encode(), "https://faculty.example/lab")
        self.assertEqual([x["name"] for x in listing(doc)], ["云纱", "Grey Sea"])
        self.assertEqual(doc["unlinked"], [])
        self.assertEqual(listing(doc)[1]["table_position"], "表 1 第 2 行")

    def test_table_headers_and_same_name_keep_separate_ids(self):
        run(self.base, "init")
        page = self.dir / "table.html"
        save(page, '<table><tr><th>岗位</th><th>姓名</th><th>研究对象</th></tr>'
                   '<tr><td>讲师</td><td>宋染</td><td>木材</td></tr>'
                   '<tr><td>副教授</td><td>宋染</td><td>青铜</td></tr></table>')
        seed = self.dir / "seed.json"
        save(seed, {"seeds": [dict(url="https://school.example/table", unit="A", file=page.name,
                                   institution="School", kind="roster")]})
        first = run(self.base, "agent", "--seeds", seed)
        result = load(self.base / first["output"] / "result.json")
        self.assertEqual([r["name"] for r in result["people"]], ["宋染", "宋染"])
        self.assertTrue(all(not r["identifiers"] and r["state"] == "pending" for r in result["people"]))
        self.assertEqual(run(self.base, "agent", "--seeds", seed)["run_id"], first["run_id"])

    def test_directory_table_does_not_guess_with_unclear_columns(self):
        html = ('<table><tr><td>材料研究</td><td>织物</td><td>教授</td></tr></table>')
        data = parse_page(html.encode(), "https://faculty.example/units")
        self.assertFalse(listing(data))
        self.assertFalse(data["unlinked"])

    def test_batch_offline_partial_resume_and_merge(self):
        run(self.base, "init")
        seed = self.dir / "seeds.json"
        save(self.dir / "a.html", '<title>People</title><a href="/people/one">梅青 教授</a>'
                                  '<a href="/people/two">沈蓝 博士后</a>')
        save(self.dir / "b.html", '<title>Faculty</title><a href="/people/three">梅青 副教授</a>')
        data = [{"url": "https://school.example/" + v, "file": v + ".html",
                 "institution": "示意学院", "kind": "roster", "unit": v} for v in ["a", "b"]]
        save(seed, {"seeds": data})
        with patch("socket.getaddrinfo", side_effect=AssertionError("DNS")):
            one = run(self.base, "agent", "--seeds", seed, "--budget", 1)
            self.assertEqual(one["batch"]["remaining"], 1)
            self.assertEqual(one["stats"]["people"], 1)
            two = run(self.base, "agent", "--seeds", seed, "--budget", 1)
            self.assertEqual(two["batch"]["reused"], 1)
            self.assertEqual(two["stats"]["people"], 2)
            self.assertEqual(two["stats"]["eligible"], 0)
            three = run(self.base, "agent", "--seeds", seed)
            self.assertEqual(three["batch"]["added"], {})
            self.assertEqual(two["run_id"], three["run_id"])
            self.assertEqual(leads(self.base)["people"], 3)
            saved = load(self.base / "case.json")
            self.assertTrue(all(not s["verified"] for s in saved["sources"]))

    def test_deferral_never_approves(self):
        self.init()
        first = run(self.base, "next")
        key = first["tasks"][0]["id"]
        run(self.base, "defer", key, "--reason", "公开目录未发布")
        later = run(self.base, "next")
        self.assertEqual(later["total"], first["total"] - 1)
        self.assertEqual(later["deferred"], 1)
        report = run(self.base, "run")
        self.assertEqual(report["stats"]["eligible"], 2)
        self.assertFalse(report["quality"]["passed"])
        self.assertEqual(run(self.base, "next", "--include-deferred")["total"], first["total"])
        run(self.base, "defer", key, "--resume")
        self.assertEqual(run(self.base, "next"), first)

    def test_deferral_expires_on_new_as_of(self):
        self.init()
        key = run(self.base, "next")["tasks"][0]["id"]
        run(self.base, "defer", key, "--reason", "待查")
        f = self.dir / "patch.json"
        save(f, {"profile": {"as_of": "2042-04-04T06:00Z"}})
        run(self.base, "merge", f)
        self.assertEqual(run(self.base, "next")["deferred"], 0)

    def test_live_like_expansion_never_follows_external_or_action_links(self):
        self.init()
        seed = self.dir / "seeds.json"
        save(seed, {"seeds": [{"url": "https://school.example/roster", "institution": "School",
                               "kind": "roster", "unit": "unit"}]})
        first = ('<a href="/people/sky">Sky Abe Professor</a>'
                 '<a href="https://other.example/people/sea">Sea Flo Professor</a>'
                 '<a href="/people/edit">Leaf Tin Professor</a>'
                 '<a href="/people/stone">Stone Roe Graduate Student</a>'
                 '<a href="/people/me?a=1">Mea Liv Professor</a>').encode()
        web = [(first, "https://school.example/roster", "utf-8"),
               (b"<title>Faculty</title>Journal papers", "https://school.example/people/sky", "utf-8")]
        with patch("atlas_collect.fetch", side_effect=web) as get, patch("atlas_agent.time.sleep"):
            result = run(self.base, "agent", "--seeds", seed, "--online", "--profiles", 10)
        self.assertEqual([x.args[0] for x in get.call_args_list], [w[1] for w in web])
        self.assertEqual(result["batch"]["profiles"], 1)
        report = load(self.base / result["batch"]["review"])
        self.assertIn("profile_subject", report["pages"][1])
        self.assertEqual(result["stats"]["eligible"], 2)

    def test_two_names_sharing_a_profile_across_pages_need_review(self):
        run(self.base, "init")
        entries = []
        for i, name in enumerate(("舟宁", "云桐")):
            page = self.dir / ("roster-" + str(i) + ".html")
            save(page, '<a href="/faculty/common">' + name + ' 教授</a>')
            entries.append({"url": "https://faculty.example/" + str(i), "file": page.name,
                            "kind": "roster", "unit": "Dept " + str(i), "institution": "School"})
        seed = self.dir / "seeds.json"
        save(seed, {"seeds": entries})
        res = run(self.base, "agent", "--seeds", seed)
        rows = load(self.base / res["output"] / "result.json")["people"]
        self.assertEqual({x["name"] for x in rows}, {"舟宁", "云桐"})
        self.assertTrue(all("人员标识冲突" in " ".join(x["academic_gaps"]) for x in rows))
        self.assertEqual(run(self.base, "agent", "--seeds", seed)["run_id"], res["run_id"])

    def test_roster_hints_are_actionable_until_reconciled(self):
        run(self.base, "init", "--profile", ASSETS / "practice/scope.json")
        r = run(self.base, "agent", "--seeds", ASSETS / "practice/seeds.json")
        pending = load(self.base / r["output"] / "tasks.json")
        self.assertTrue(any(t["kind"] == "capture" and "无独立链接" in t["action"] for t in pending))
        self.assertTrue(any(t["kind"] == "capture" and "特殊岗位" in t["action"] for t in pending))
        data = load(self.base / "case.json")
        for c in data["coverage"]:
            c.update(expected=len(c["members"]) + len(c["excluded"]), complete=True)
        for s in data["sources"]:
            s.update(verified=True, checked="2043-03-12")
        r = project_result(data, self.base)
        self.assertFalse(any(t["kind"] == "capture" for t in r["tasks"]))

    def test_incomplete_page_retry_progress(self):
        self.init()
        seed = self.dir / "urls.json"
        save(seed, {"seeds": [{"url": "https://college.example/" + x, "kind": "roster", "unit": "unit",
                              "institution": "College"} for x in ("bad", "good")]})
        with patch("atlas_collect.fetch", side_effect=OSError("unavailable")):
            one = run(self.base, "agent", "--seeds", seed, "--online", "--budget", 1)
        self.assertEqual(one["batch"]["outstanding"], 2)
        target = "https://college.example/good"
        with patch("atlas_collect.fetch", return_value=(b"<title>Test</title>", target, "utf-8")) as get:
            two = run(self.base, "agent", "--seeds", seed, "--online", "--budget", 1)
        self.assertEqual(get.call_args.args[0], target)
        self.assertEqual(two["batch"]["outstanding"], 1)

    def test_seed_path_escape(self):
        self.init()
        seed = self.dir / "seeds.json"
        save(seed, {"seeds": [{"url": "https://school.example/roster", "file": "../private.html",
                               "institution": "Example", "kind": "roster", "unit": "unit"}]})
        with self.assertRaises(CaseError):
            run(self.base, "agent", "--seeds", seed)


if __name__ == "__main__":
    unittest.main()
