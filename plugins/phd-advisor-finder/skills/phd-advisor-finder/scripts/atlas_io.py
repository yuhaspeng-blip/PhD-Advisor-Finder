"""Small, auditable storage primitives shared by the local assistant."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from datetime import date, datetime, timezone
from urllib.parse import parse_qsl, urlsplit

VERSION = "1.0.0"
SKILL = Path(__file__).resolve().parent.parent
ASSETS = SKILL / "assets"
KINDS = ("sources", "people", "works", "routes", "coverage", "queries")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")


class CaseError(ValueError):
    """A correction the operator can make without inspecting a traceback."""


def require(test, message):
    if not test:
        raise CaseError(message)


def norm(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", str(value)).casefold())


def term_key(value):
    """Keep meaningful symbols in C++, C# and similar academic terms."""
    return re.sub(r"[^\w+#]+|_", "", unicodedata.normalize("NFKC", str(value)).casefold())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def fingerprint(value):
    return digest(encode(value))


def unique_object(pairs):
    out = {}
    for key, val in pairs:
        require(key not in out, "JSON 中有重复键 " + key)
        out[key] = val
    return out


def read(path, limit=64 << 20):
    path = Path(path)
    require(path.is_file(), "找不到文件 " + path.name)
    require(path.stat().st_size <= limit, "文件过大，请拆分后再处理")
    return path.read_bytes()


def load(path):
    try:
        return json.loads(read(path).decode("utf-8-sig"), object_pairs_hook=unique_object,
                          parse_constant=lambda x: require(False, "不支持非有限数值"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CaseError("请检查 UTF-8 JSON 文件 {}，{}".format(Path(path).name, exc)) from exc


def inside(path, root):
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def is_link(path):
    # Also detect Windows junctions when the Python build predates Path.is_junction.
    return path.is_symlink() or (path.exists() and bool(getattr(path.lstat(), "st_file_attributes", 0) & 1024))


def workspace(value, new=False):
    base = Path(value).expanduser()
    require(not is_link(base), "工作目录不能是链接")
    base = base.resolve()
    require(not inside(base, SKILL), "请把数据工作目录放在 Skill 目录之外")
    if new:
        require(not base.exists() or (base.is_dir() and not any(base.iterdir())),
                "初始化需要新目录或空目录，已有项目可直接运行 run")
        base.mkdir(parents=True, exist_ok=True)
    else:
        require(base.is_dir() and (base / "case.json").is_file(), "请先用 init 初始化工作目录")
    for name in ("case.json", "revisions", "captures", "out", "history", "frozen", "evaluations", "deferrals.json"):
        dest = base / name
        require(not is_link(dest) and inside(dest, base), "工作目录中存在不允许的链接 " + name)
    return base


def save(path, value, replace=False):
    path = Path(path)
    raw = value if isinstance(value, bytes) else (
        value.encode("utf-8") if isinstance(value, str) else encode(value))
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not is_link(path), "拒绝写入链接")
    if not replace:
        if path.exists():
            require(path.is_file() and path.read_bytes() == raw,
                    "目标已存在且内容不同，请另选名称 " + path.name)
            return
        with path.open("xb") as f:
            f.write(raw)
        return
    fd, temp = tempfile.mkstemp(dir=str(path.parent), prefix=".draft-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, str(path))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def day(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value),
            "日期需写作 YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise CaseError("无效日期 " + value) from exc


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:Z|[+-](?:0\d|1[0-4]):[0-5]\d)", value):
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return t if abs(t.utcoffset().total_seconds()) <= 50400 else None
    except ValueError:
        return None


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def public_url(value):
    """Reject active schemes, credentials, misleading authorities and signed/private links."""
    if not isinstance(value, str) or len(value) > 2048 or re.search(r'[\s\\<>"\x00-\x1f\x7f]', value):
        return False
    try:
        u = urlsplit(value)
        if u.scheme not in ("https", "http") or not u.hostname or u.username is not None:
            return False
        if u.port and u.port not in (80, 443):
            return False
        if not re.fullmatch(r"[\w.-]+", u.hostname) or "." not in u.hostname:
            return False
        if u.hostname.lower().rstrip(".").endswith((".internal", ".localhost", ".local", ".lan")):
            return False
        if re.fullmatch(r"[\d.]+", u.hostname):
            return False
        for k, _ in parse_qsl(u.query + "&" + u.fragment, keep_blank_values=True):
            if re.search("password|passwd|secret|token|session|signature|credential|api[_-]?key|^sig$|^auth$",
                         k, re.I):
                return False
        return True
    except (ValueError, UnicodeError):
        return False


def index(rows):
    return {r["id"]: r for r in rows}


def empty_case(profile):
    return dict(schema=1, profile=profile, **{k: [] for k in KINDS})


def merge(case, patch, replace=False):
    """Construct the complete next state before touching any disk file."""
    require(isinstance(patch, dict) and patch and set(patch).issubset(set(KINDS) | {"profile"}),
            "补丁只接受 profile 或六类记录数组")
    out = dict(case)
    for kind, updates in patch.items():
        if kind == "profile":
            require(isinstance(updates, dict), "profile 必须是对象")
            out[kind] = dict(case[kind], **updates)
            continue
        require(isinstance(updates, list), kind + " 需要数组")
        items = index(case[kind])
        seen = set()
        for row in updates:
            require(isinstance(row, dict) and isinstance(row.get("id"), str),
                    kind + " 中缺少字符串 id")
            key = row["id"]
            require(key not in seen, "补丁内 id 重复 " + key)
            seen.add(key)
            require(key not in items or items[key] == row or replace,
                    "会改动已有记录 {}，核对后用 --replace 明确替换整条记录".format(key))
            if set(row) == {"id", "remove"} and row["remove"] is True and replace:
                require(key in items, "找不到要移除的 id " + key)
                del items[key]
            else:
                items[key] = row
        out[kind] = list(items.values())
    return out
