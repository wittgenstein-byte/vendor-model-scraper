import gzip
import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
AGENT = "VendorModelScraper"
SECRET = re.compile(
    rb"AIza[\w-]{35}|(?:sk-|xai-|pplx-)[\w-]{20,}|gh[pousr]_[\w]{30,}|Bearer\s+[\w.-]{18,}"
)
BLOCK = re.compile(
    r"(?i)<title[^>]*>\s*(?:just a moment|access denied|captcha|attention required|verify you are human)|cf-chl-|g-recaptcha-response"
)


def now():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def vendors(folder=ROOT / "vendors", *, include_disabled=False):
    result = {}
    for path in folder.glob("*.yaml"):
        config = yaml.safe_load(path.read_text("utf-8"))
        if config["enabled"] or include_disabled:
            slug = config["vendor"]
            if not re.fullmatch(r"[a-z][a-z0-9_-]*", slug) or slug != path.stem:
                raise ValueError("Invalid adapter name")
            result[slug] = config
    return result


def trusted(url, config):
    try:
        u = urlsplit(url)
        return (
            u.scheme == "https"
            and u.hostname in config["official_domains"]
            and u.username is None
            and u.password is None
            and u.port in (443, None)
            and not re.search(r"[\s\\\x00-\x1f]", url)
        )
    except ValueError:
        return False


def match_url(url, template):
    pattern = re.escape(template).replace(
        re.escape("{slug}"), r"[a-zA-Z0-9][a-zA-Z0-9._-]*"
    )
    return re.fullmatch(pattern, url) is not None


def allowed(url, config):
    return trusted(url, config) and any(
        match_url(url, s["url"]) for s in config["sources"]
    )


def robots_allow(text, path):
    groups, agents, rules = [], [], []
    for raw in text.splitlines():
        k, _, v = raw.split("#", 1)[0].partition(":")
        k, v = k.lower().strip(), v.strip()
        if k == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(v.lower())
        elif k in ("allow", "disallow"):
            rules.append((k, v))
    groups.append((agents, rules))
    target = AGENT.lower() if any(AGENT.lower() in a for a, _ in groups) else "*"
    matches = []
    for a, rules in groups:
        if target not in a:
            continue
        for k, v in rules:
            if not v:
                continue
            pattern = re.escape(v.removesuffix("$")).replace(r"\*", ".*")
            if re.match(pattern + ("$" if v.endswith("$") else ""), path):
                matches.append((len(v.replace("*", "").rstrip("$")), k == "allow"))
    return max(matches, default=(0, True))[1]


@dataclass
class Document:
    url: str
    method: str
    text: str
    at: str
    sha: str
    model_ids: tuple = ()

    def evidence(self, excerpt, locator, anchor=None):
        evidence = {
            "source_url": self.url,
            "method": self.method,
            "fetched_at": self.at,
            "locator": locator,
            "excerpt": excerpt.strip()[:300],
            "raw_sha256": self.sha,
        }
        if anchor and re.fullmatch(r"[\w.-]+", anchor):
            evidence["anchor"] = anchor
        return evidence


def archive(root, body):
    clean = SECRET.sub(b"[REDACTED]", body)
    sha = hashlib.sha256(clean).hexdigest()
    path = root / "raw" / (sha + ".gz")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(gzip.compress(clean))
    return sha, clean.decode("utf-8", errors="replace"), clean != body


def read_raw(root, sha):
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise ValueError("Invalid digest")
    raw = gzip.decompress((root / "raw" / (sha + ".gz")).read_bytes())
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("Checksum mismatch")
    return raw.decode("utf-8", errors="replace")


class Unavailable(Exception):
    pass


class Fetcher:
    def __init__(self, config, root, record, client=None, sleep=time.sleep):
        self.config, self.root, self.record = config, root, record
        self.client = client or httpx.Client(
            timeout=30, follow_redirects=False, trust_env=False
        )
        self.sleep = sleep
        self.robots, self.last = {}, {}

    def request(self, url, sid, ids=()):
        host = urlsplit(url).hostname
        for attempt in range(4):
            if host in self.last:
                self.sleep(max(0, 1.05 - (time.monotonic() - self.last[host])))
            at = now()
            start = time.monotonic()
            info = {
                "source": sid,
                "model_ids": list(ids),
                "url": url,
                "fetched_at": at,
                "status": None,
                "sha": None,
                "redacted": False,
            }
            try:
                self.client.cookies.clear()
                res = self.client.get(
                    url, headers={"User-Agent": AGENT}, follow_redirects=False
                )
                sha, text, redacted = archive(self.root, res.content)
                if res.is_redirect and res.headers.get("location"):
                    try:
                        target = urlsplit(urljoin(url, res.headers["location"]))
                        safe = f"{target.scheme}://{target.hostname}/…"
                        if allowed(
                            target._replace(query="", fragment="").geturl(), self.config
                        ):
                            safe = f"{target.scheme}://{target.hostname}{target.path}"
                        info["redirect_to"] = SECRET.sub(
                            b"[REDACTED]", safe.encode()
                        ).decode()
                    except ValueError:
                        info["redirect_to"] = "…"
                info.update(
                    status=res.status_code,
                    sha=sha,
                    redacted=redacted,
                    content_type=res.headers.get("content-type", ""),
                )
            except httpx.HTTPError as exc:
                info["error"] = type(exc).__name__
                raise Unavailable(info["error"]) from exc
            finally:
                self.last[host] = time.monotonic()
                info["seconds"] = round(self.last[host] - start, 3)
                self.record(info)
            if res.status_code == 403 or BLOCK.search(text):
                raise Unavailable("blocked")
            if attempt < 3 and (
                res.status_code == 429 or 500 <= res.status_code <= 599
            ):
                self.sleep(2**attempt)
                continue
            return res, text, at, sha

    def check(self, url):
        if not allowed(url, self.config):
            raise Unavailable("URL outside source list")
        u = urlsplit(url)
        if u.hostname not in self.robots:
            self.robots[u.hostname] = None
            res, text, _, _ = self.request(f"https://{u.hostname}/robots.txt", "robots")
            mime = res.headers.get("content-type", "").lower()
            if res.status_code in (404, 410) or (
                res.status_code == 200 and "text/html" in mime
            ):
                self.robots[u.hostname] = ""
            elif res.status_code == 200 and "text/plain" in mime:
                self.robots[u.hostname] = text
        rules = self.robots[u.hostname]
        if rules is None or not robots_allow(rules, u.path):
            raise Unavailable("robots denied or unavailable")

    def get(self, source, url, ids=()):
        visited = set()
        for _ in range(6):
            if url in visited:
                raise Unavailable("redirect loop")
            visited.add(url)
            self.check(url)
            res, text, at, sha = self.request(url, source["id"], ids)
            if res.is_redirect and res.headers.get("location"):
                try:
                    target = urljoin(url, res.headers["location"])
                except ValueError:
                    target = ""
                if not match_url(target, source["url"]):
                    raise Unavailable(
                        f"HTTP {res.status_code} redirect ไปยัง URL นอกขอบเขตที่อนุญาต"
                    )
                url = target
                continue
            if res.status_code != 200:
                raise Unavailable(f"HTTP {res.status_code}")
            if source["method"] == "http_markdown" and "text/html" in res.headers.get(
                "content-type", ""
            ):
                raise Unavailable("unexpected HTML")
            return Document(url, source["method"], text, at, sha, ids)
        raise Unavailable("redirect limit")


class Replay:
    """Replays a captured vendor without creating any network client."""

    def __init__(self, folder, root, record):
        self.folder, self.root, self.record = folder, root, record
        self.files = {
            r["url"]: r
            for r in json.loads((folder / "manifest.json").read_text("utf-8-sig"))
        }

    def get(self, source, url, ids=()):
        if url not in self.files:
            raise Unavailable("no fixture")
        meta = self.files[url]
        if meta["status"] not in (200, "200"):
            raise Unavailable(f"HTTP {meta['status']} in fixture")
        body = (self.folder / meta["file"]).read_bytes()
        sha, text, cleaned = archive(
            self.root, gzip.decompress(body) if meta["file"].endswith(".gz") else body
        )
        if sha != meta["sha256"]:
            raise ValueError("Fixture checksum mismatch")
        self.record(
            {
                "source": source["id"],
                "model_ids": list(ids),
                "url": url,
                "fetched_at": meta["utc"],
                "status": 200,
                "sha": sha,
                "redacted": cleaned or meta.get("redacted", False),
                "seconds": 0,
            }
        )
        return Document(url, source["method"], text, meta["utc"], sha, ids)
