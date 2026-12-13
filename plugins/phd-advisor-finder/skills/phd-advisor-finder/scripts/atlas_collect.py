"""Optional, bounded collection of explicitly requested public pages and scholarly metadata.

A capture is an untrusted lead. It cannot modify a case, approve a person or initiate a new command.
"""
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from urllib.parse import quote, urljoin, urlsplit, urlunsplit, urlencode, urldefrag
from atlas_io import CaseError, digest, fingerprint, now, public_url, require, save, read, load, is_link, norm
from atlas_leads import card_pair, person_label, role_match, table_entry

MAX_BYTES = 3 * 1024 * 1024
UA = "PhDAdvisorFinder/1.0 (public academic research)"
HINT = re.compile(r"people|team|faculty|professor|scholar|member|advisor|academic|staff|profile|"
                  r"教师|导师|师资|成员|团队|研究员|个人主页|教授|研究人员|教职工", re.I)
PROG = re.compile(r"博士|招生|项目|目录|简章|program|graduate|Ph\.?D|admission|funding|deadline", re.I)
PUB = re.compile(r"论文|出版|成果|publication|papers|journal|research output", re.I)
IGNORE = {"script", "style", "noscript", "template", "svg", "iframe", "object", "video", "audio"}
HEADS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCK = HEADS | {"p", "td", "th", "br", "dd", "dt"}


def clean(text):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\u202a-\u202e\u2066-\u2069]", " ", text)).strip()


def canonical(url):
    require(public_url(url) and urlsplit(url).scheme == "https", "只支持无凭据的公开 HTTPS 地址")
    u = urlsplit(url)
    host = u.hostname.encode("idna").decode("ascii").lower()
    require(u.port in (None, 443) and not host.endswith(".") and
            all(re.fullmatch("[a-z0-9-]+", k) for k in host.split(".")), "仅支持标准 HTTPS 主机")
    return urlunsplit(("https", host, quote(u.path or "/", safe="/-._~%()!$&'*,;=:@+"),
                       quote(u.query, safe="%&-._~=:@+,;/?"), ""))


def remote_address(host):
    records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    valid = []
    for _, _, _, _, addr in records:
        ip = ipaddress.ip_address(addr[0])
        require(ip.is_global and not (ip.is_loopback or ip.is_reserved or ip.is_link_local or
                ip.is_multicast or ip.is_unspecified or ip.is_private or getattr(ip, "ipv4_mapped", None)),
                "解析结果不是纯公网地址，改用宿主查阅或离线材料")
        valid.append(str(ip))
    require(valid, "没有可访问的公网地址")
    return sorted(valid, key=lambda ip: ":" in ip)[0]


class PinnedHTTPS(http.client.HTTPSConnection):
    def connect(self):
        address = remote_address(self.host)
        sock = socket.create_connection((address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def fetch(url, kind="html"):
    url = canonical(url)
    original = urlsplit(url).hostname
    for hop in range(4):
        u = urlsplit(url)
        require(u.hostname == original, "遇到跨站跳转，请独立确认公开目标网址")
        conn = PinnedHTTPS(u.hostname, 443, timeout=12, context=ssl.create_default_context())
        try:
            conn.request("GET", u.path + ("?" + u.query if u.query else ""),
                         headers={"User-Agent": UA, "Accept": "application/json" if kind == "json" else
                                  "text/html,application/xhtml+xml", "Accept-Encoding": "identity",
                                  "Connection": "close"})
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                url = canonical(urljoin(url, response.getheader("Location") or ""))
                continue
            require(response.status == 200, "公开请求返回 HTTP {}，请尊重站点限制或改用公开替代来源".format(response.status))
            mime = response.headers.get_content_type()
            types = ("application/json", "application/vnd.crossref-api-message+json") if kind == "json" else (
                "text/html", "application/xhtml+xml", "text/plain")
            require(mime in types, "不支持的文档类型，请由宿主查阅 " + mime)
            require(response.getheader("Content-Encoding", "identity") == "identity", "不接受压缩响应")
            data = response.read(MAX_BYTES + 1)
            require(len(data) <= MAX_BYTES, "公开页面超过 3 MiB")
            return data, url, response.headers.get_content_charset()
        finally:
            conn.close()
    raise CaseError("跳转过多，已停止")


CONTAINERS = {"div", "table", "section", "li", "article", "figure", "tr", "ul", "aside", "footer", "nav", "header", "menu"}
MENU = re.compile(r"(?:^|[-_ ])(?:menu|asidenav|navli|sidenav|nav|navigation|breadcrumb|pagination|social|footer)(?:$|[-_ ])", re.I)


class Visible(HTMLParser):
    """Read visible text and bounded cards. Do not associate adjacent cards by proximity alone."""
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.skip, self.title = base, [], []
        self.anch, self.buf, self.links, self.lines = None, [], {}, []
        self.frames, self.events, self.unlinked, self.cards = [], [], {}, set()
        self.in_title = self.truncated = False
        self.heading = None
        self.tables, self.table_rows, self.n_tables = [], [], 0
        self.last_row = -1

    def flush(self):
        line = clean(" ".join(self.buf))
        if line:
            self.lines.append(line)
        self.buf.clear()

    def handle_starttag(self, tag, attrs):
        if tag in IGNORE:
            self.skip.append(tag)
        if self.skip:
            return
        if tag == "title":
            self.in_title = True
        if tag in BLOCK or tag in CONTAINERS:
            self.flush()
        if tag == "table":
            self.n_tables += 1
            self.tables.append({"table": self.n_tables, "row": 0, "cells": []})
        elif tag == "tr" and self.tables:
            self.tables[-1]["row"] += 1
            self.tables[-1]["cells"] = []
        elif tag in ("td", "th") and self.tables:
            self.tables[-1]["cell"] = len(self.lines)
        if tag in HEADS:
            self.heading = len(self.lines)
        if tag in CONTAINERS or tag == "a":
            meta = dict(attrs)
            style = " ".join(meta.get(k) or "" for k in ("id", "class", "role"))
            nav = bool(tag in ("nav", "footer", "menu") or MENU.search(style)
                       or self.frames and self.frames[-1][3])
            if tag in CONTAINERS:
                require(len(self.frames) < 512, "网页层级过深或结构损坏，请由宿主查阅")
                self.frames.append((tag, len(self.lines), len(self.events), nav))
            else:
                self.anch = [(meta.get("href") or "").strip(), [], nav, False]
        if tag == "img":
            if self.anch:
                self.anch[3] = True
            self.handle_data(dict(attrs).get("alt") or "")

    def handle_data(self, data):
        if not self.skip:
            if self.in_title:
                self.title.append(data)
            else:
                self.buf.append(data)
            if self.anch:
                self.anch[1].append(data)

    def anchor(self):
        href, texts, nav, image = self.anch
        self.anch = None
        text = clean(" ".join(texts))
        if not href or href.startswith("#") or not (text or image):
            return
        if len(self.events) >= 4000 or len(self.links) >= 1500:
            self.truncated = True
            return
        try:
            url = urldefrag(urljoin(self.base, href))[0]
            if not public_url(url) or url == self.base:
                return
        except ValueError:
            return
        self.events.append((url, text[:200], image, nav))
        if not text:
            return
        lane = "roster" if HINT.search(text) else "program" if PROG.search(text) else (
            "paper" if PUB.search(text) else "other")
        if lane == "other" and (re.search(r"/(staff|people|faculty|profiles?|members?)/", url, re.I)
                                or re.fullmatch(r"[\u4e00-\u9fff]{2,4}|(?:[A-Z][\w'.-]+ ){1,3}[A-Z][\w'.-]+", text)):
            lane = "possible_person"
        pieces = [clean(t)[:160] for t in texts if clean(t)]
        entry = {"label": text[:200], "url": url, "lane": lane, "parts": pieces[:8], "navigation": nav}
        prior = self.links.get(url)
        if not prior or (prior.get("navigation") and not nav):
            self.links[url] = entry
        elif not nav and not prior.get("card"):
            one, two = person_label(prior), person_label(entry)
            if one and two and norm(one["name"]) != norm(two["name"]):
                prior["ambiguous"] = True
                prior.setdefault("other_labels", []).append(entry["label"])
            elif two and not one and not prior.get("ambiguous"):
                self.links[url] = entry

    def card(self, start, offset, row=None):
        if self.anch or len(self.events) - offset > 6 or (
                not row and (start < self.last_row or not 2 <= len(self.lines) - start <= 10)):
            return
        match = (0, row) if row else card_pair(self.lines[start:], self.base)
        if not match:
            return
        i, entry = match
        pos = start + i + 1
        if pos in self.cards:
            return
        name, role = entry["parts"]
        events = [e for e in self.events[offset:] if not e[3]]
        images = {url for url, label, image, nav in events if image}
        named = {url for url, label, image, nav in events
                 if norm(name) in norm(label) and not image}
        options = images | named
        if row and not options:
            if len(self.table_rows) < 1500:
                self.table_rows.append(row)
            else:
                self.truncated = True
            return
        if not options or len(images) > 1 or len(named) > 1:
            if len(self.unlinked) < 1500:
                self.unlinked[pos] = {"name": name, "role": role, "line": pos}
            return
        matching = sorted(u for u in options if norm(name) in norm(urlsplit(u).path))
        url = (matching or sorted(named) or sorted(images))[0]
        if len(self.links) >= 1500 and url not in self.links:
            self.truncated = True
            return
        self.cards.add(pos)
        self.unlinked.pop(pos, None)
        entry.update(url=url, card=True, line=pos)
        if len(options) > 1:
            entry["alternatives"] = sorted(options - {url})
            for other in entry["alternatives"]:
                if other in self.links and not self.links[other].get("card"):
                    self.links[other]["ambiguous"] = True
        prior = self.links.get(url, {})
        old = person_label(prior) if prior else None
        if prior.get("ambiguous") or (old and norm(old["name"]) != norm(name) and prior.get("card")):
            prior["ambiguous"] = True
            prior.setdefault("other_labels", []).append(entry["label"])
        else:
            self.links[url] = entry

    def handle_endtag(self, tag):
        if self.skip:
            if self.skip[-1] == tag:
                self.skip.pop()
            return
        if tag == "title":
            self.in_title = False
        if tag == "a" and self.anch:
            self.anchor()
        if tag in BLOCK or tag in CONTAINERS:
            self.flush()
        if tag in ("td", "th") and self.tables and "cell" in self.tables[-1]:
            t = self.tables[-1]
            begin = t.pop("cell")
            if len(t["cells"]) < 19:
                t["cells"].append(" ".join(self.lines[begin:])[:300])
        if tag in HEADS and self.heading is not None:
            start, self.heading = self.heading, None
            if 2 <= len(self.lines) - start <= 6 and role_match(self.lines[start]):
                self.lines[start:] = [" ".join(self.lines[start:])]
        if tag in CONTAINERS:
            for i in range(len(self.frames)-1, -1, -1):
                element, start, offset, nav = self.frames[i]
                if element == tag:
                    del self.frames[i:]
                    if not nav:
                        if tag == "tr" and self.tables:
                            state = self.tables[-1]
                            row = table_entry(state["cells"], state, self.base)
                            if row:
                                self.card(start, offset, row)
                            self.last_row = len(self.lines)
                        elif tag != "table":
                            self.card(start, offset)
                    if tag == "table" and self.tables:
                        self.tables.pop()
                    break


def parse_page(data, url, encoding=None):
    require(len(data) <= MAX_BYTES and b"\x00" not in data, "页面过大或不是普通 HTML")
    m = re.search(br"charset\s*=\s*['\x22]?([\w.-]+)", data[:8192], re.I)
    charset = (encoding or (m.group(1).decode("ascii") if m else "utf-8")).lower()
    choices = {"utf-8": "utf-8-sig", "utf8": "utf-8-sig", "gbk": "gb18030", "gb2312": "gb18030",
               "gb18030": "gb18030", "big5": "big5", "iso-8859-1": "cp1252", "windows-1252": "cp1252"}
    decoded = data.decode(choices.get(charset, "utf-8-sig"), errors="replace")
    parser = Visible(url)
    parser.feed(decoded)
    parser.close()
    parser.flush()
    lines = [v[:3000] for v in parser.lines[:12000]]
    relevant = [v for v in lines if HINT.search(v) or PROG.search(v) or PUB.search(v)]
    return dict(title=clean(" ".join(parser.title))[:400] or urlsplit(url).hostname,
                url=url, kind="html", raw_sha256=digest(data), links=list(parser.links.values()),
                excerpts=[s[:450] for s in relevant[:120]], text="\n".join(lines)[:90000],
                unlinked=list(parser.unlinked.values()), table_rows=parser.table_rows,
                truncated=parser.truncated or any(len(s) > 3000 for s in parser.lines)
                or len(parser.lines) > 12000 or sum(len(s)+1 for s in lines) > 90000
                or len(parser.links) >= 1500, charset_warnings=decoded.count("\ufffd"))


def record(base, item, origin):
    item["origin"] = origin
    item["id"] = "c-" + fingerprint([item["url"], item["raw_sha256"], origin])[:18]
    path = base / "captures" / (item["id"] + ".json")
    if not path.exists():
        save(path, dict(item, captured_at=now(), verified=False))
    return {k: item[k] for k in ("id", "url", "title", "origin", "raw_sha256")}


def collect(base, url, local=None, online=False, follow=0):
    url = canonical(url)
    require(0 <= follow <= 6, "--follow 只接受 0 到 6")
    require((bool(local) != online) and (not local or not follow), "选择 --file 本地网页或 --online 联网模式")
    if local:
        page = parse_page(read(local, MAX_BYTES), url)
        source = "offline"
    else:
        body, final_url, charset = fetch(url)
        page = parse_page(body, final_url, charset)
        source = "public"
    result = [record(base, page, source)]
    errors = []
    if follow:
        links = [l for l in page["links"] if l["lane"] != "other" and
                 not (l.get("alternatives") or l.get("ambiguous")) and
                 urlsplit(l["url"]).hostname == urlsplit(page["url"]).hostname and
                 not urlsplit(l["url"]).query and urlsplit(l["url"]).scheme == "https" and
                 not re.search(r"logout|login|remove|delete|action|subscribe|signup|\.pdf$|/apply/", l["url"], re.I)]
        for link in links[:follow]:
            time.sleep(1.25)
            try:
                raw, target, enc = fetch(link["url"])
                result.append(record(base, parse_page(raw, target, enc), source))
            except (ValueError, OSError, http.client.HTTPException) as exc:
                errors.append(dict(url=link["url"], error=str(exc)))
                if "HTTP 429" in str(exc) or "HTTP 403" in str(exc):
                    break
    return {"captures": result, "errors": errors, "links": len(page["links"]),
            "note": "仅采集线索，核对来源、身份及年度后用 merge 录入。没有可见正文时查动态页面或附件。"}


def summarize_work(item):
    def first(key):
        arr = item.get(key) or []
        return clean(str(arr[0]))[:650] if isinstance(arr, list) and arr else ""
    dates = {}
    for k in ("published-online", "published-print", "published", "issued"):
        parts = (item.get(k) or {}).get("date-parts", [[]])[0]
        if parts:
            dates[k] = "-".join(str(n).zfill(2) for n in parts[:3])
    authors = [clean(" ".join(x.get(k, "") for k in ("given", "family", "name")))[:120]
               for x in (item.get("author") or [])[:80]]
    return dict(title=first("title"), venue=first("container-title"), type=item.get("type", ""),
                doi=item.get("DOI", ""), authors=authors, dates=dates)


def crossref(base, doi=None, author=None, term=None, count=5, online=False):
    require(online, "仅在授权联网查询公开论文元数据时使用 --online")
    require(1 <= count <= 15, "每次返回 1 至 15 条")
    require(bool(doi) != bool(author or term), "请选择 DOI 或公开作者名和检索词")
    if doi:
        require(re.fullmatch(r"10\.\d{4,9}/[^\s<>]{1,220}", doi), "DOI 格式错误")
        path = "/" + quote(doi, safe="/")
    else:
        args = {"rows": count, "select": "title,DOI,container-title,author,type,issued,published-online,published-print"}
        for key, value in (("query.author", author), ("query.title", term)):
            if value:
                require(1 <= len(value) <= 140 and "@" not in value and not re.search(r"[/\\\r\n]", value),
                        "仅允许简短的公开学术词或作者名")
                args[key] = value
        path = "?" + urlencode(args)
    data, url, _ = fetch("https://api.crossref.org/works" + path, "json")
    response = json.loads(data)
    require(isinstance(response, dict) and response.get("status") == "ok", "Crossref 未返回有效结果")
    body = response["message"]
    rows = [summarize_work(w) for w in ([body] if doi else body["items"])]
    record_id = record(base, dict(url=url, title="Crossref " + (doi or author or term), kind="metadata",
                                  raw_sha256=digest(data), works=rows), "public")
    return dict(capture=record_id, works=rows, note="仅作线索，核对同名作者、卷期和相关性后计入。")


def captures(base):
    result = []
    for path in sorted((base / "captures").glob("c-*.json")):
        require(not is_link(path), "采集件不能为链接")
        row = load(path)
        item = {k: row.get(k, "") for k in ("id", "kind", "title", "url", "origin", "captured_at")}
        alerts = []
        if row.get("truncated") or row.get("charset_warnings"):
            alerts.append("采集文本有截断或解码异常，核对页面全文")
        for hint in row.get("unlinked", []):
            alerts.append("无独立链接 · 第 {} 行 · {} · {}".format(hint["line"], hint["name"], hint["role"]))
        for link in row.get("links", []):
            if link.get("ambiguous"):
                alerts.append("共享链接 · 核对 " + " / ".join([link["label"]] + link.get("other_labels", [])[:4]))
            elif link.get("alternatives"):
                alerts.append("姓名与卡片链接不一 · " + link["label"])
            else:
                person = person_label(link)
                if person and person["group"] == "exception":
                    alerts.append("特殊岗位 · 核对现职与资格 · " + person["label"])
        if alerts:
            item["review_hints"] = list(dict.fromkeys(alerts))
        result.append(item)
    return result
