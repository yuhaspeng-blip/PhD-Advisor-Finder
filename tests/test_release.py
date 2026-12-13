import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import package as pack
import grade


class Distribution(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = pack.source_files()
        cls.plugin = pack.validate_repo(cls.files)

    def test_marketplace_upstream(self):
        data = json.loads(self.files[".agents/plugins/marketplace.json"])
        self.assertEqual(len(data["plugins"]), 1)
        self.assertEqual(data["plugins"][0]["source"]["path"], "./plugins/" + pack.NAME)
        self.assertTrue((ROOT / data["plugins"][0]["source"]["path"] / "plugin.json").is_file())

    def test_public_identity(self):
        market = json.loads(self.files[".agents/plugins/marketplace.json"])
        self.assertEqual(pack.NAME, "phd-advisor-finder")
        self.assertEqual(market["interface"]["displayName"], "PhD Advisor Finder")
        self.assertEqual(self.plugin["extensions"]["com.openai"]["interface"]["displayName"], "博士择导助手")
        readme = self.files["README.md"].decode()
        self.assertIn("codex plugin add " + pack.NAME + "@" + market["name"], readme)
        for platform in pack.PROFILES:
            self.assertIn(pack.NAME + "-" + self.plugin["version"] + "-" + platform + ".zip", readme)

    def test_published_bundles_if_present(self):
        version = self.plugin["version"]
        directory = ROOT / "downloads" / ("v" + version)
        if not directory.exists():
            return  # A text-only source archive has no redundant copies of the ZIPs.
        import hashlib
        sums = (directory / "SHA256SUMS.txt").read_text("ascii").splitlines()
        expected = []
        for kind in pack.PROFILES:
            file = directory / (pack.NAME + "-" + version + "-" + kind + ".zip")
            expected.append(hashlib.sha256(file.read_bytes()).hexdigest() + "  " + file.name)
            members = pack.members(self.files, self.plugin, kind)
            with ZipFile(file) as z:
                self.assertEqual(z.namelist(), sorted(members))
                for name, data in members.items():
                    self.assertEqual(z.read(name), data)
        self.assertEqual(sums, sorted(expected, key=lambda s: s[66:]))

    def test_static_validation(self):
        with self.assertRaises(ValueError):
            pack.validate_repo(dict(self.files, unknown=b"unexpected"))
        with self.assertRaises(ValueError):
            pack.review_text("references/private.md", ("ghp_" + "q" * 30).encode())
        with self.assertRaises(ValueError):
            pack.review_text("data.md", b"abc\x00xyz")
        with self.assertRaises(ValueError):
            pack.archive({"../bad.txt": b"safe"})
        with self.assertRaises(ValueError):
            pack.archive({"A.txt": b"safe", "a.txt": b"duplicate"})

    def test_flat_compatibility(self):
        normal = pack.members(self.files, self.plugin, "workbuddy")
        hub = pack.members(self.files, self.plugin, "skillhub", slug="example-lab")
        self.assertEqual(set(normal), set(hub))
        self.assertIn("SKILL.md", normal)
        self.assertNotIn("agents/openai.yaml", hub)
        self.assertNotIn(b"\nslug:", normal["SKILL.md"])
        self.assertIn(b"\nslug: example-lab\n", hub["SKILL.md"])
        self.assertIn(b"\ndisplayName: ", hub["SKILL.md"])
        self.assertIn(b'\nversion: "1.0.0"', hub["SKILL.md"])
        self.assertEqual(normal["SKILL.md"].split(b"\n---\n")[1], hub["SKILL.md"].split(b"\n---\n")[1])
        self.assertTrue(all(normal[k] == hub[k] for k in normal if k != "SKILL.md"))
        with self.assertRaises(ValueError):
            pack.members(self.files, self.plugin, "skillhub", slug="bad slug")

    def test_measurement_separated_from_question(self):
        for profile in ("codex", "workbuddy", "skillhub"):
            names = pack.members(self.files, self.plugin, profile)
            self.assertTrue(any(k.endswith("assets/practice/seeds.json") for k in names))
            self.assertFalse(any(k.endswith(("grade.py", "test_release.py")) for k in names))

    def test_unanswered_practice_cannot_pass_or_replace_frozen_input(self):
        import advisor
        from atlas_io import CaseError, load, save
        exercise = grade.ASSETS / "practice"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            def run(action, *args):
                return advisor.execute(advisor.cli().parse_args([action, "-w", tmp, *map(str, args)]))
            run("init", "--profile", exercise / "scope.json")
            one = run("agent", "--seeds", exercise / "seeds.json", "--budget", 1)
            self.assertEqual(one["batch"]["remaining"], 1)
            two = run("agent", "--seeds", exercise / "seeds.json", "--budget", 1)
            self.assertEqual(two["batch"]["reused"], 1)
            self.assertTrue(load(base / two["batch"]["review"])["pages"][1]["unlinked"])
            with self.assertRaises(CaseError):
                grade.grade(base, two["run_id"])
            run("freeze", "--label", "pool")
            result = grade.grade(base, two["run_id"])
            self.assertEqual(result["checks_total"], 16)
            self.assertFalse(result["passed"])
            self.assertGreater(result["discovery"]["missed"], 0)
            frozen = base / "frozen/set-pool.json"
            item = load(frozen)
            item["payload"]["rows"] = []
            save(frozen, item, replace=True)
            with self.assertRaises(CaseError):
                grade.grade(base, two["run_id"])

    def test_no_dynamic_credentials_or_logs(self):
        for k in pack.PROFILES:
            members = pack.members(self.files, self.plugin, k)
            for name, raw in members.items():
                self.assertNotRegex(name, r"(^|/)(?:\.env|\.git/|captures/|history/|out/|__pycache__/|case\.json)")
                self.assertFalse(name.endswith((".log", ".xlsx", ".zip", ".pyc", ".sqlite")))
                self.assertNotIn("\x00", raw.decode("utf8"))

    def test_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            lines = pack.build(out)
            self.assertEqual(lines, pack.build(out, verify_only=True))
            self.assertEqual(len(list(out.glob("*.zip"))), 4)
            one = next(out.glob("*-workbuddy.zip"))
            one.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                pack.build(out)
            self.assertEqual(one.read_bytes(), b"changed")

    def test_clean_room_launch_every_package(self):
        layout = {"github": pack.NAME + "/" + pack.PLUGIN + pack.SKILL,
                  "codex": pack.SKILL, "workbuddy": "", "skillhub": ""}
        for kind, sub in layout.items():
            with self.subTest(profile=kind), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                members = pack.members(self.files, self.plugin, kind)
                raw = pack.archive(members)
                with ZipFile(io.BytesIO(raw)) as z:
                    self.assertEqual(sorted(members), z.namelist())
                    for member in z.infolist():
                        self.assertTrue(pack.safe_name(member.filename))
                        self.assertFalse(member.extra or member.comment)
                        self.assertEqual(member.external_attr >> 16, 0o100644)
                        self.assertEqual(member.date_time, (1980, 1, 1, 0, 0, 0))
                    z.extractall(base / "bundle")
                path = base / "bundle" / sub
                script = path / "scripts" / "advisor.py"
                self.assertTrue(script.is_file())
                work = base / "demo"
                def call(*args):
                    proc = subprocess.run([sys.executable, "-E", "-s", "-S", "-B", str(script), *args],
                                          cwd=base, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
                    self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf8", "replace"))
                    return json.loads(proc.stdout.decode("utf8"))
                self.assertEqual(call("doctor")["offline_test"], "ok")
                r = call("demo", "--work", str(work))
                self.assertEqual(r["stats"]["eligible"], 2)
                self.assertEqual(call("verify", "-w", str(work), "--run", r["run_id"])["files"], 5)
                out = work / r["output"]
                self.assertIn("report.xlsx", (out / "report.html").read_text(encoding="utf8"))
                self.assertFalse(list(path.rglob("__pycache__")))
