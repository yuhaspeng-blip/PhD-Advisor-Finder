"""Build reviewed text-only distribution packages from a closed list of tracked sources.

No Git commands, networking, installation, directory mirroring or publishing.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
NAME = "phd-advisor-finder"
PLUGIN = "plugins/" + NAME + "/"
SKILL = "skills/" + NAME + "/"
SCRIPTS = ("advisor atlas_agent atlas_collect atlas_decide atlas_history atlas_io atlas_leads atlas_plan "
           "atlas_schema atlas_tables atlas_xlsx").split()
SKILL_FILES = [
    "SKILL.md", "LICENSE.txt", "agents/openai.yaml",
    "assets/example.json", "assets/profile.json", "assets/report.html", "assets/start.html",
    "references/preferences.md", "references/records.md", "references/audit.md",
    "references/commands.md", "references/research.md", "references/practice.md",
    "assets/practice/hearing.html", "assets/practice/archive.html", "assets/practice/seeds.json",
    "assets/practice/scope.json", "assets/practice/dossier.md"
] + ["scripts/" + name + ".py" for name in SCRIPTS]
PLUGIN_FILES = ["plugin.json", "assets/advisor.svg"] + [SKILL + key for key in SKILL_FILES]
REPO_FILES = [
    ".agents/plugins/marketplace.json", ".github/workflows/ci.yml", ".gitignore", ".gitattributes",
    "README.md", "LICENSE", "SECURITY.md", "docs/distribution.md", "docs/review.md",
    "docs/engine.md", "docs/privacy.md", "tools/package.py", "tools/grade.py",
    "tests/test_engine.py", "tests/test_storage.py", "tests/test_release.py",
] + [PLUGIN + key for key in PLUGIN_FILES]
PROFILES = ("github", "codex", "workbuddy", "skillhub")
LIMIT = 10 * 1024 * 1024


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def safe_name(name):
    path = PurePosixPath(name)
    return (name == path.as_posix() and not path.is_absolute() and name.isascii() and
            all(re.fullmatch(r"[A-Za-z0-9._-]+", part) and part not in (".", "..") for part in path.parts))


def review_text(name, data):
    check(safe_name(name), "Non-portable path " + name)
    text = data.decode("utf-8")
    check(not (text.startswith("\ufeff") or "\x00" in text) and len(data) <= 2 * 1024 * 1024,
          "Expected a small UTF-8 text file " + name)
    # Detect likely workstation paths, private keys, credentials, email and common source-control tokens.
    patterns = [r"(?i)\b[a-z]:[/\\](?:users|documents and settings)[/\\]", r"/(?:home|Users)/[^/\s]+/",
                r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"\b(?:ghp_|gho_|github_pat_|sk-proj-)[A-Za-z0-9_-]{16,}",
                r"\b[A-Za-z0-9_.+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}\b",
                r"(?i)(?:password|secret|access_token|api_key)\s*[:=]\s*['\x22][^'\x22]{9,}",
                r"(?:^|[^0-9])1[3-9]\d{9}(?:[^0-9]|$)"]
    for pat in patterns:
        check(not re.search(pat, text), "Sensitive-looking content in " + name + " (inspect locally)")
    return text


def source_files(root=ROOT):
    result = {}
    for key in REPO_FILES:
        source = root / key
        check(source.is_file(), "Missing reviewed file " + key)
        current = source
        while current != root:
            st = current.lstat()
            check(not current.is_symlink() and not (getattr(st, "st_file_attributes", 0) & 1024),
                  "Do not package links " + key)
            current = current.parent
        check(source.resolve() == root.resolve() / key, "Unexpected source path " + key)
        check(source.stat().st_nlink == 1, "Do not package hard links " + key)
        data = source.read_bytes().replace(b"\r\n", b"\n")
        review_text(key, data)
        result[key] = data
    return result


def validate_repo(files):
    check(set(files) == set(REPO_FILES) and len(files) == len(REPO_FILES), "Release inventory mismatch")
    plugin = json.loads(files[PLUGIN + "plugin.json"])
    check(plugin["name"] == NAME and re.fullmatch(r"\d+\.\d+\.\d+", plugin["version"]), "Plugin identifier")
    check(plugin["$schema"] == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json", "Plugin schema")
    check(set(plugin) == {"$schema", "name", "version", "author", "description", "license", "keywords", "extensions"},
          "Review unexpected manifest fields before publishing")
    ext = plugin["extensions"]["com.openai"]
    check(set(ext) == {"interface"}, "Expected a skills-only package")
    ui = ext["interface"]
    for field, limit in (("shortDescription", 30), ("displayName", 30), ("developerName", 80),
                         ("longDescription", 4000)):
        check(0 < len(ui[field]) <= limit and "\n" not in ui[field], field)
    check(plugin["author"]["name"] == ui["developerName"] and ui["category"] == "Education & Research",
          "Listing identity or category")
    prompts = ui["defaultPrompt"]
    check(1 <= len(prompts) == len(set(prompts)) <= 3 and all(0 < len(x) <= 128 for x in prompts), "Prompts")
    for key in ("composerIcon", "logo"):
        img = ui[key]
        check(img.startswith("./assets/") and safe_name(img[2:]), "Branding path")
        svg = ET.fromstring(files[PLUGIN + img[2:]])
        check(svg.tag.endswith("}svg") and int(svg.attrib["width"]) == int(svg.attrib["height"]) >= 48, "Logo size")
        check(all(t.tag.split("}")[-1] in ("svg", "rect", "path", "circle", "g") for t in svg.iter()),
              "Unexpected SVG element")
    market = json.loads(files[".agents/plugins/marketplace.json"])
    check(market["plugins"][0]["name"] == NAME and
          market["plugins"][0]["source"] == {"source": "local", "path": "./" + PLUGIN[:-1]}, "Catalog path")
    check(files["LICENSE"] == files[PLUGIN + SKILL + "LICENSE.txt"], "License mismatch")
    entry = files[PLUGIN + SKILL + "SKILL.md"].decode("utf-8")
    check(entry.startswith("---\nname: " + NAME + "\n") and "\ndescription: " in entry and
          'version: "' + plugin["version"] + '"' in entry and "license: MIT" in entry, "Skill manifest")
    check('VERSION = "' + plugin["version"] + '"' in files[PLUGIN + SKILL + "scripts/atlas_io.py"].decode(),
          "Engine version")
    ui_text = files[PLUGIN + SKILL + "agents/openai.yaml"].decode()
    check("$" + NAME in ui_text, "Missing explicit invocation in skill default prompt")
    for key, data in files.items():
        if key.endswith(".json"):
            json.loads(data)
        if key.endswith(".py"):
            compile(data, key, "exec")
        if key.endswith(".md"):
            for link in re.findall(r"\[[^]\n]*\]\(([^)]+)\)", data.decode()):
                if not link.startswith(("https://", "#")):
                    target = (ROOT / key).parent / link.split("#")[0]
                    check(target.resolve().relative_to(ROOT).as_posix() in files, "Missing link " + key + " -> " + link)
    return plugin


def members(files, plugin, profile, slug=NAME):
    check(profile in PROFILES, "Unknown target")
    if profile == "github":
        return {NAME + "/" + k: v for k, v in files.items()}
    if profile == "codex":
        return {k: files[PLUGIN + k] for k in PLUGIN_FILES}
    flat = {k: files[PLUGIN + SKILL + k] for k in SKILL_FILES if k != "agents/openai.yaml"}
    if profile == "skillhub":
        check(re.fullmatch(r"(?!.*--)[a-z0-9][a-z0-9-]{1,126}[a-z0-9]", slug), "Invalid SkillHub slug")
        body = flat["SKILL.md"].decode()
        ui = plugin["extensions"]["com.openai"]["interface"]
        meta = ('slug: ' + slug + '\nversion: "' + plugin["version"] + '"\ndisplayName: "' +
                ui["displayName"] + '"\nsummary: "' + ui["shortDescription"] +
                '"\ntags: [education, research, phd, admissions]\n')
        body = body.replace('metadata:\n  version: "' + plugin["version"] + '"\n', meta, 1)
        check("\nslug: " + slug + "\n" in body, "SkillHub metadata")
        flat["SKILL.md"] = body.encode()
    return flat


def archive(entries):
    data = io.BytesIO()
    check(0 < len(entries) <= 300, "File count")
    check(len(set(n.casefold() for n in entries)) == len(entries), "Name collision")
    with ZipFile(data, "w") as z:
        for name, content in sorted(entries.items()):
            review_text(name, content)
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(info, content, compress_type=ZIP_DEFLATED, compresslevel=9)
    raw = data.getvalue()
    check(len(raw) <= LIMIT and sum(map(len, entries.values())) < LIMIT, "Package too large")
    with ZipFile(io.BytesIO(raw)) as z:
        check(z.testzip() is None and not z.comment and z.namelist() == sorted(entries), "Archive mismatch")
        for i in z.infolist():
            check(not (i.extra or i.comment or i.flag_bits & 1) and
                  stat.S_ISREG(i.external_attr >> 16) and i.date_time == (1980, 1, 1, 0, 0, 0), "Unexpected metadata")
            check(z.read(i) == entries[i.filename], "Content mismatch")
    return raw


def build(out, slug=NAME, verify_only=False):
    files = source_files()
    plugin = validate_repo(files)
    version = plugin["version"]
    out = Path(out)
    check(not out.is_symlink(), "Output path must be a real directory")
    if not verify_only:
        out.mkdir(parents=True, exist_ok=True)
    artifacts = {}
    for kind in PROFILES:
        target = NAME + "-" + version + "-" + kind + ".zip"
        artifacts[target] = archive(members(files, plugin, kind, slug))
    lines = [sha(raw) + "  " + name for name, raw in sorted(artifacts.items())]
    artifacts["SHA256SUMS.txt"] = ("\n".join(lines) + "\n").encode("ascii")
    for name, raw in artifacts.items():
        dest = out / name
        check(not dest.is_symlink() and (not dest.exists() or (dest.is_file() and dest.read_bytes() == raw)),
              "Existing artifact differs. Use a fresh build directory for " + name)
        if not verify_only and not dest.exists():
            with dest.open("xb") as fp:
                fp.write(raw)
        check(dest.is_file() and dest.read_bytes() == raw, "File verification failed " + name)
    return lines


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Build local PhD Advisor Finder distribution files")
    cli.add_argument("--out", default=str(ROOT / "dist"))
    cli.add_argument("--slug", default=NAME, help="Override SkillHub slug if the name is taken")
    cli.add_argument("--verify", action="store_true", help="Compare against local rebuilds without writing")
    args = cli.parse_args()
    try:
        print("\n".join(build(args.out, args.slug, args.verify)))
    except (OSError, ValueError, KeyError, SyntaxError) as error:
        sys.exit(str(error))
