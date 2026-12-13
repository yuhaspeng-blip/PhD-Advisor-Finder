from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "plugins/phd-advisor-finder/skills/phd-advisor-finder"
sys.path.insert(0, str(SKILL / "scripts"))

from atlas_io import CaseError, ASSETS, empty_case, fingerprint, index, instant, load, merge
from atlas_decide import allocate, decide
from atlas_plan import changes, evaluate, quality, query_plan, snapshot, tasks_for
from atlas_schema import validate


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.c = load(ASSETS / "example.json")
        self.p = self.c["profile"]
        self.a = index(self.c["people"])
        self.s = index(self.c["sources"])
        self.r = index(self.c["routes"])
        self.w = index(self.c["works"])

    def get(self, key="P01"):
        return index(decide(self.c)["people"])[key]

    def path(self, key="R01"):
        return index(decide(self.c)["routes"])[key]

    def test_demo_distribution(self):
        out = decide(self.c)
        self.assertEqual(out["stats"], dict(people=8, works=9, counted=6, routes=9, sources=18,
                                            eligible=2, closed=1, pending=3, excluded=1, future=1))
        self.assertEqual(out["quota"]["shortfall"], 1)
        self.assertEqual({x["id"] for x in out["people"] if x["selected"]}, {"P01", "P02"})
        self.assertEqual(self.get()["paths"], ["R01", "R01b"])

    def test_deterministic_no_input_mutation(self):
        before = fingerprint(self.c)
        x = decide(self.c)
        self.assertEqual(x, decide(self.c))
        self.assertEqual(before, fingerprint(self.c))

    def test_unknown_is_not_zero(self):
        self.c["works"].clear()
        self.assertEqual(self.get()["state"], "pending")
        self.assertEqual(self.get()["paper_count"], 0)
        self.assertTrue(self.get()["academic_gaps"])

    def test_explicitly_exhaustive_negative(self):
        self.a["P04"]["works_complete_source"] = "J4"
        self.s["J4"].update(subjects=["P04"], note="封闭演练列齐所需时间窗全部作品")
        self.assertEqual(self.get("P04")["state"], "excluded")
        self.s["J4"]["checked"] = "2042-04-02"
        self.assertEqual(self.get("P04")["state"], "pending")

    def test_exhaustive_but_missing_record(self):
        self.a["P04"]["works_complete_source"] = "J4"
        self.s["J4"].update(subjects=["P04"], note="封闭材料")
        del self.w["W04"]["type"]
        self.assertEqual(self.get("P04")["state"], "pending")

    def test_target_year_required_and_stale_directory(self):
        del self.p["cycle"]
        self.assertEqual(self.path()["eligibility"], "unknown")
        self.assertEqual(self.get()["state"], "pending")
        self.assertEqual(self.path("R08")["eligibility"], "unknown")
        self.p["cycle"] = "2041 秋"
        self.assertEqual(self.get()["state"], "excluded")

    def test_cross_scope(self):
        for k in ("cycle", "institution", "channel", "program"):
            with self.subTest(k=k):
                d = dict(self.s["A2"])
                self.s["A2"][k] = "其他"
                self.assertEqual(self.path()["eligibility"], "unknown")
                self.s["A2"].clear()
                self.s["A2"].update(d)

    def test_subject_binding(self):
        self.s["A2"]["subjects"] = ["P03"]
        self.assertEqual(self.path()["eligibility"], "unknown")
        self.s["A2"]["subjects"] = ["P01"]
        self.s["J1"]["work_ids"] = ["W03"]
        self.assertEqual(self.get()["paper_count"], 0)
        self.s["J1"]["work_ids"] = ["W01"]
        self.assertEqual(self.get()["state"], "eligible")

    def test_wrong_evidence_kind(self):
        self.r["R01"]["directory"] = "A3"
        self.assertEqual(self.path()["eligibility"], "unknown")
        self.s["A1"]["kind"] = "secondary"
        self.assertFalse(self.get()["identity_ok"])
        self.s["A1"]["kind"] = "directory"
        self.assertFalse(self.get()["identity_ok"])

    def test_disputed_or_future_source(self):
        self.s["A2"]["disputed"] = True
        self.assertEqual(self.path()["eligibility"], "unknown")
        self.s["A2"].update(disputed=False, checked="2042-04-04")
        self.assertEqual(self.path()["eligibility"], "unknown")

    def test_explicit_correction(self):
        self.c["sources"].append(dict(self.s["A2"], id="new", supersedes="A2", note="补充公告更正"))
        self.assertEqual(self.path()["eligibility"], "unknown")
        self.r["R01"]["directory"] = "new"
        self.assertEqual(self.path()["state"], "eligible")
        self.s["A2"].update(supersedes="new", note="错链接")
        with self.assertRaises(CaseError):
            decide(self.c)

    def test_staleness(self):
        self.p["max_age_days"] = 3
        self.s["A3"]["checked"] = "2042-03-30"
        self.assertEqual(self.path()["window"], "unknown")
        self.assertNotEqual(self.path()["state"], "eligible")

    def test_group_requires_no_unrequested_personal_capacity(self):
        x = self.path("R02")
        self.assertEqual(x["mode"], "group")
        self.assertEqual(x["state"], "eligible")
        self.assertEqual(x["facts"]["capacity"], "unknown")
        self.p["require_capacity"] = True
        self.assertEqual(self.path("R02")["state"], "pending")
        self.r["R02"].update(capacity="no", capacity_source="B3")
        self.assertEqual(self.path("R02")["state"], "pending")
        self.s["B3"]["subjects"] = ["P02"]
        self.assertEqual(self.path("R02")["state"], "excluded")

    def test_consent_needs_statement(self):
        self.p["require_consent"] = True
        self.r["R01"].update(consent="yes", consent_source="A3")
        self.assertEqual(self.path()["state"], "pending")
        self.c["sources"].append(dict(self.s["A3"], id="ok", kind="statement", subjects=["P01"]))
        self.r["R01"]["consent_source"] = "ok"
        self.assertEqual(self.path()["state"], "eligible")

    def test_department_plan_cannot_fill_personal_capacity(self):
        self.p["require_capacity"] = True
        self.r["R01"].update(capacity="yes", capacity_source="A3")
        self.assertEqual(self.path()["facts"]["capacity"], "unknown")
        self.assertEqual(self.path()["state"], "pending")
        self.s["A3"]["subjects"] = ["P01"]
        self.assertEqual(self.path()["state"], "eligible")

    def test_changed_page_invalidates_the_old_claim_until_reviewed(self):
        url = "https://demo.example/call"
        self.s["A3"]["url"] = url
        self.c["sources"].append(dict(self.s["A3"], id="later", verified=False, review_of="A3"))
        self.assertEqual(self.path()["window"], "unknown")
        self.assertEqual(self.path()["state"], "pending")
        self.c["sources"][-1].update(verified=True, supersedes="A3", note="已核更正")
        self.r["R01"]["notice"] = "later"
        self.assertEqual(self.path()["state"], "eligible")

    def test_roster_is_not_an_application(self):
        p = {"as_of": self.p["as_of"], "purpose": "roster", "search_mode": "provided",
             "institutions": self.p["institutions"]}
        self.c.update(profile=p, routes=[])
        r = decide(self.c)
        r["plan"], r["tasks"] = tasks_for(r)
        self.assertEqual(len(r["plan"]), 0)
        self.assertEqual(r["stats"]["eligible"], 0)
        self.assertEqual(r["stats"]["listed"], 8)
        self.assertTrue(quality(r)["passed"])
        self.c["coverage"][0]["complete"] = False
        r = decide(self.c)
        self.assertEqual(r["stats"]["listed"], 4)
        self.assertEqual(r["stats"]["pending"], 4)

    def test_explicit_school_branch_needs_own_coverage(self):
        self.c.update(profile=dict(as_of=self.p["as_of"], purpose="roster", search_mode="provided",
                                   institutions=self.p["institutions"],
                                   unit_targets={"云纺大学": ["染织研究中心"]}), routes=[])
        def run():
            r = decide(self.c)
            r["plan"], r["tasks"] = tasks_for(r)
            return r, quality(r)
        r, q = run()
        self.assertEqual(q["checks"]["coverage_accounted"], False)
        self.assertTrue(any(t["kind"] == "coverage" and "染织研究中心" in t["query"] for t in r["tasks"]))
        self.c["coverage"][0]["unit"] = "染织研究中心"
        self.assertTrue(run()[1]["passed"])
        self.c["profile"]["departments"] = ["染织研究中心"]
        self.assertEqual(run()[0]["stats"]["listed"], 4)
        self.assertFalse(run()[1]["passed"])

    def test_target_plans_only_for_requested_school(self):
        self.p["unit_targets"] = {"云纺大学": ["修复中心"]}
        q = [x for x in query_plan(self.p) if "修复中心" in x["query"]]
        self.assertTrue(q)
        self.assertTrue(all(x["institution"] == "云纺大学" for x in q))
        for bad in ({"未列大学": ["其他"]}, {"云纺大学": []}, {"云纺大学": "一系"}):
            self.p["unit_targets"] = bad
            with self.assertRaises(CaseError):
                validate(self.c)

    def test_board_quota_and_duplicate_paths(self):
        self.r["R01b"]["deadlines"] = self.r["R01"]["deadlines"]
        self.assertEqual(decide(self.c)["quota"]["eligible"], 2)
        self.assertEqual(len([r for r in decide(self.c)["routes"] if r["state"] == "eligible"]), 3)

    def test_multi_region_assignment_reassigns_a_flexible_candidate(self):
        self.r["R02"]["region"] = "云岸"
        self.c["routes"].append(dict(self.r["R02"], id="R02b", region="屿北"))
        out = decide(self.c)
        self.assertEqual(out["quota"]["regions"], {"云岸": 0, "屿北": 0})
        self.assertEqual(index(out["people"])["P02"]["selected_route"], "R02b")

    def test_duplicate_route_cannot_override_opposite_claim(self):
        self.c["routes"].append(dict(self.r["R01"], id="new", listing="no"))
        with self.assertRaisesRegex(CaseError, "路径重复"):
            decide(self.c)
        self.c["routes"][-1]["direction"] = "单列方向"
        self.assertEqual(self.path("new")["state"], "excluded")

    def test_large_quota_no_recursion_or_expanded_slots(self):
        people = [dict(id=str(i), name=str(i), score=[i], state="eligible") for i in range(1200)]
        routes = {x["id"]: [dict(region="A", id=x["id"], state="eligible")] for x in people}
        out = allocate(people, routes, {"quotas": {"A": 100000, "B": 100000}})
        self.assertEqual((out["selected"], out["shortfall"]), (1200, 198800))
        self.assertEqual(out["regions"], {"A": 98800, "B": 100000})

    def test_region_reassignment_through_multiple_people(self):
        people = [dict(id=str(i), name=str(i), score=[5-i], state="eligible") for i in range(4)]
        routes = {str(i): [dict(region=r, id=str(i)+r, state="eligible") for r in options]
                  for i, options in enumerate(["AB", "BC", "A", "C"])}
        out = allocate(people, routes, {"quotas": {"A": 1, "B": 1, "C": 1}})
        self.assertEqual(out["shortfall"], 0)
        self.assertEqual([x.get("selected_route") for x in people], ["0B", "1C", "2A", None])

    def test_unmet_region_visible(self):
        self.p["targets_note"] = "bad field"
        with self.assertRaises(CaseError):
            decide(self.c)
        del self.p["targets_note"]
        self.r["R02"]["region"] = "云岸"
        self.assertEqual(decide(self.c)["quota"]["regions"]["屿北"], 1)

    def test_competitive_and_partial_funding(self):
        self.assertEqual(self.path("R03")["state"], "pending")
        self.assertEqual(self.path("R07")["state"], "excluded")
        self.p["require_full_funding"] = False
        self.assertEqual(self.path("R03")["state"], "eligible")
        self.assertEqual(self.path("R07")["state"], "eligible")

    def test_extra_requirements(self):
        self.p["requirements"] = ["专项资格"]
        self.assertEqual(self.path()["state"], "pending")
        req = {"value": "no", "source": "A3"}
        self.r["R01"]["requirements"] = {"专项资格": req}
        self.assertEqual(self.path()["state"], "excluded")
        req["value"] = "yes"
        self.assertEqual(self.path()["state"], "eligible")

    def test_unverified_applicant(self):
        del self.r["R01"]["criteria"]
        self.assertEqual(self.path()["state"], "pending")
        self.r["R01"]["criteria"] = "no"
        self.assertEqual(self.path()["state"], "excluded")

    def test_method_is_not_object(self):
        x = self.a["P01"]
        x["objects"] = ["反射光谱"]
        x["methods"] = []
        self.assertEqual(self.get()["fit"], "unknown")
        self.p["match"] = "topic"
        self.assertEqual(self.get()["fit"], "yes")
        self.p["exclude_topics"] = ["反射光谱"]
        self.assertEqual(self.get()["state"], "excluded")

    def test_language_aliases(self):
        self.a["P01"]["methods"] = ["Reflectance Spectroscopy"]
        self.p["aliases"] = {"反射光谱": ["reflectance spectroscopy"]}
        self.assertEqual(self.get()["fit"], "yes")
        self.assertTrue(any("reflectance spectroscopy" in q["query"] for q in query_plan(self.p)))

    def test_programming_language_symbols_remain_distinct(self):
        self.p["methods"] = ["C++"]
        self.a["P01"]["methods"] = ["C#"]
        self.assertEqual(self.get()["fit"], "unknown")
        self.a["P01"]["methods"] = ["Ｃ＋＋"]
        self.assertEqual(self.get()["fit"], "yes")
        self.w["W01"]["title"] = "Archive with C++"
        self.w["W01b"]["title"] = "Archive with C#"
        self.assertEqual(self.get()["paper_count"], 2)

    def test_method_without_evidence(self):
        self.a["P01"]["research_sources"] = []
        self.assertEqual(self.get()["fit"], "unknown")
        self.assertEqual(self.get()["state"], "pending")

    def test_name_collision_and_duplicate_ids(self):
        self.assertEqual(self.a["P01"]["name"], self.a["P04"]["name"])
        self.assertTrue(self.get()["warnings"])
        self.a["P01"]["identifiers"] = ["person_code"]
        self.a["P04"]["identifiers"] = ["person_code"]
        self.assertEqual(self.get()["state"], "pending")
        self.assertFalse(self.get()["identity_ok"])

    def test_date_and_type_exclusions(self):
        for date, expected in [("2039-04-03", 1), ("2039-04-02", 0), ("2042-04-04", 0)]:
            self.w["W02"]["date"] = date
            self.assertEqual(self.get("P02")["paper_count"], expected)
        self.assertEqual(self.get("P04")["paper_count"], 0)
        self.assertEqual(self.get("P04")["state"], "pending")

    def test_same_doi_or_title_not_double_counted(self):
        self.assertEqual(self.get()["paper_count"], 1)
        self.w["W01"]["doi"] = "10.1234/Case"
        self.w["W01b"].update(doi="10.1234/case", title="另一版题目")
        self.assertEqual(self.get()["paper_count"], 1)
        self.w["W01b"]["doi"] = "10.1234/another"
        self.assertEqual(self.get()["paper_count"], 2)

    def test_missing_author_and_position(self):
        self.w["W02"]["author_confirmed"] = False
        self.assertEqual(self.get("P02")["paper_count"], 0)
        self.p["author_roles"] = ["corresponding"]
        self.assertEqual(self.get()["paper_count"], 0)

    def test_cross_timezone_and_done_receipt(self):
        r = self.r["R02"]
        self.p["as_of"] = "2042-04-03T13:00:00+08:00"
        self.assertEqual(self.path("R02")["window"], "closed")
        self.assertEqual(self.path("R02")["next_at"], "")
        r["deadlines"][0]["done_at"] = "2042-04-03T04:55Z"
        self.assertEqual(self.path("R02")["window"], "open")
        self.assertEqual(self.path("R02")["next_step"], "网报")

    def test_expired_prerequisite_has_no_pending_action(self):
        r = self.path("R05")
        self.assertEqual((r["window"], r["next_step"], r["next_at"]), ("closed", "", ""))
        self.assertEqual(self.path("R07")["next_at"], "")

    def test_clock_or_unknown_date(self):
        self.assertIsNone(instant("2042-03-01"))
        self.assertIsNone(instant("2042-04-01T15:00"))
        self.assertIsNone(instant("2042-04-01T15:00+14:30"))
        self.r["R01"]["deadlines"][0]["at"] = "2042-04-18"
        self.assertEqual(self.path()["window"], "unknown")
        self.r["R01"]["opens"] = "2042-04-02T13:00"
        self.assertEqual(self.path()["state"], "pending")

    def test_unverified_step_and_future(self):
        self.r["R01"]["schedule_complete"] = False
        self.assertEqual(self.path()["state"], "pending")
        self.assertEqual(self.path("R06")["state"], "future")
        self.r["R05"]["deadlines"][0]["source"] = "B3"
        self.assertEqual(self.path("R05")["state"], "pending")

    def test_receipts_and_completed_application(self):
        for d in self.r["R01"]["deadlines"]:
            d["done_at"] = "2042-04-02T12:00+08:00"
        self.assertEqual(self.path()["state"], "pending")
        self.assertEqual(self.path()["window"], "done")

    def test_malformed_input(self):
        for change in [{"min_papers": -1}, {"require_advisor": "false"}, {"target": 1},
                       {"as_of": "2024-02-30T16:00Z"}, {"as_of": "2042-04-03T12:00+19:00"},
                       {"topics": "a"}, {"match": "surprise"}, {"priority": ["not_a_rule"]}]:
            with self.subTest(change=change), self.assertRaises(CaseError):
                validate(merge(self.c, {"profile": change}))

    def test_foreign_key_and_correction_integrity(self):
        self.r["R01"]["directory"] = "MISSING"
        with self.assertRaises(CaseError):
            validate(self.c)
        self.r["R01"]["directory"] = "A2"
        self.s["B2"]["supersedes"] = "A2"
        with self.assertRaises(CaseError):
            validate(self.c)

    def test_duplicate_row_within_update(self):
        row = self.s["A2"]
        with self.assertRaises(CaseError):
            merge(self.c, {"sources": [row, row]})

    def test_coverage_counts_and_conflicts(self):
        self.c["coverage"][0]["expected"] = 9
        self.assertFalse(decide(self.c)["coverage"][0]["reconciled"])
        self.c["coverage"][0]["expected"] = 5
        self.c["coverage"][0]["excluded"][0]["name"] = self.a["P01"]["name"]
        self.assertFalse(decide(self.c)["coverage"][0]["reconciled"])

    def test_members_must_match_scoped_roster(self):
        self.s["A1"]["subjects"] = ["P01"]
        record = decide(self.c)["coverage"][0]
        self.assertFalse(record["reconciled"])
        self.assertIn("关联", record["issues"][0])

    def test_quality_deferred_by_open_queries(self):
        r = decide(self.c)
        r["plan"], r["tasks"] = tasks_for(r)
        self.assertFalse(quality(r)["passed"])
        self.assertTrue(any(t["kind"] == "directory" and t["query"] for t in r["tasks"]) or
                        any(t["kind"] == "labs" for t in r["tasks"]))
        self.assertFalse(any(t["subject"] == "QA" and t["kind"] == "roster" for t in r["tasks"]))

    def test_blank_case_never_certified(self):
        r = decide(empty_case({"as_of": self.p["as_of"]}))
        r["plan"], r["tasks"] = tasks_for(r)
        self.assertFalse(quality(r)["passed"])
        self.assertEqual(r["people"], [])

    def test_snapshot_score_and_tampering(self):
        r = decide(self.c)
        r["case_sha256"] = fingerprint(self.c)
        r["plan"], _ = tasks_for(r)
        frozen = snapshot(r)
        test = {"positive": ["P01", "P07"], "negative": ["P02", "P04"], "pool": "eligible"}
        score = evaluate(frozen, test)
        self.assertEqual([score[k] for k in ("hits", "missed", "false_positives")],
                         [["P01"], ["P07"], ["P02"]])
        self.assertEqual(score["denominator"], 4)
        with self.assertRaises(CaseError):
            evaluate(frozen, {"field": "name", "positive": ["苏染"]})
        frozen["payload"]["rows"].pop()
        with self.assertRaises(CaseError):
            evaluate(frozen, test)

    def test_case_diff_tracks_new_deadline_state(self):
        first = decide(self.c)
        self.p["as_of"] = "2042-04-03T13:30:00+08:00"
        second = decide(self.c)
        change = next(c for c in changes(second, first) if c["id"] == "P02")
        self.assertEqual(change["after"]["state"], "closed")
        self.assertEqual(change["before"]["state"], "eligible")


if __name__ == "__main__":
    unittest.main()
