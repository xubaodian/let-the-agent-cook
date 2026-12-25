"""Host-only publishing and release history, shared between CLI and desktop."""
import asyncio
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from secrets import token_hex

import httpx

from . import providers, merges
from .bundle import Bundle


@dataclass(frozen=True)
class Target:
    account: str
    token: str = field(repr=False)
    repo: str = ""
    github: str = field(default="", repr=False)

    @classmethod
    def load(cls, vault=None):
        return cls(*(os.environ.get("AGENT_COOK_PUBLISH_" + key.upper(), "")
                     or (vault or {}).get("publish_" + key, "") for key in ("account", "token", "repo", "github")))

    def validate(self, listing=False):
        if not re.fullmatch("[a-fA-F0-9]{32}", self.account) or not self.token:
            raise ValueError("请配置 Cloudflare Account ID 和 Workers 编辑令牌。")
        if listing and (not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_][A-Za-z0-9_.-]*", self.repo)
                        or not self.github):
            raise ValueError("收录需要 owner/repo 格式的仓库和独立 GitHub 发布令牌。")


class Publisher:
    def __init__(self, directory: Path, transport=None):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.database = directory / "publications.sqlite3"
        self.transport = transport
        with self.db() as db:
            merges.init(db)
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sites (
                    account TEXT, slug TEXT, worker TEXT, current TEXT, url TEXT, verified INTEGER,
                    PRIMARY KEY(account,slug)
                );
                CREATE TABLE IF NOT EXISTS releases (
                    account TEXT, slug TEXT, revision TEXT, title TEXT, payload BLOB, original INTEGER,
                    created TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(account,slug,revision)
                );
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def history(self, account, slug):
        with self.db() as db:
            site = db.execute("SELECT * FROM sites WHERE account=? AND slug=?", (account, slug)).fetchone()
            rows = db.execute("SELECT revision,title,created,original FROM releases WHERE account=? AND slug=? "
                              "ORDER BY rowid DESC", (account, slug))
            return {"current": site["current"] if site else None, "url": site["url"] if site else None,
                    "verified": bool(site and site["verified"]), "versions": [dict(row) for row in rows]}

    def restore(self, account, slug, revision):
        with self.db() as db:
            row = db.execute("SELECT payload,original FROM releases WHERE account=? AND slug=? AND revision=?",
                             (account, slug, revision)).fetchone()
            if not row:
                raise ValueError("未找到该作品的历史版本。")
            return Bundle.decode(row["payload"]), bool(row["original"])

    async def publish(self, target, work, *, original=False, listing=False, remove=False, expected=None):
        target.validate(listing or remove)
        key = (target.account, work.slug)
        revision = work.revision(original)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO sites(account,slug,worker) VALUES(?,?,?)",
                       (*key, f"cook-{work.slug}-{token_hex(5)}"))
            site = db.execute("SELECT * FROM sites WHERE account=? AND slug=?", key).fetchone()
            if site["current"] != expected:
                raise ValueError("当前版本已变化，请重新预览确认。")
        async with httpx.AsyncClient(transport=self.transport, follow_redirects=False, timeout=httpx.Timeout(120, connect=20),
                                     trust_env=False) as client:
            url = site["url"]
            if remove:
                if not url or site["current"] != revision:
                    raise ValueError("只能下架当前版本的展览条目。")
                with self.db() as db:
                    db.execute("UPDATE gallery_checks SET state='changed' WHERE repo=? AND account=? AND slug=? "
                               "AND state='pending'", (target.repo, *key))
                result = await providers.gallery(client, target.repo, target.github, work, url, revision, remove=True)
                return {"url": url, "revision": revision, "verified": bool(site["verified"]), **result}
            files = work.assets(original)
            if site["current"] != revision:
                payload = await asyncio.to_thread((work if original else replace(work, original=None)).encode)
                url = await providers.deploy(client, target.account, target.token, site["worker"], files)
                # Save before verification or PR creation so retries only finish the missing steps.
                with self.db() as db:
                    db.execute("INSERT OR IGNORE INTO releases(account,slug,revision,title,payload,original) "
                               "VALUES(?,?,?,?,?,?)", (*key, revision, work.title, payload, original))
                    db.execute("UPDATE sites SET current=?, url=?, verified=0 WHERE account=? AND slug=?",
                               (revision, url, *key))
            verified = await providers.verify(client, url, files["index.html"])
            with self.db() as db:
                db.execute("UPDATE sites SET verified=? WHERE account=? AND slug=? AND current=?",
                           (verified, *key, revision))
            result = {"url": url, "revision": revision, "verified": verified,
                      "status": "published" if verified else "unverified"}
            if verified and listing:
                try:
                    with self.db() as db:
                        prior = db.execute("SELECT pr FROM gallery_checks WHERE account=? AND slug=? AND repo=? "
                                           "AND revision=? AND state='pending'", (*key, target.repo, revision)).fetchone()
                    if prior:
                        result.update(status="pending", pr=prior["pr"], automatic=True)
                    else:
                        result.update(await providers.gallery(client, target.repo, target.github, work, url, revision))
                        with self.db() as db:
                            merges.track(db, target, work.slug, revision, result)
                except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
                    result.update(status="listing_failed",
                                  error=str(error) if type(error) is ValueError else "GitHub 未确认收录，请重试。")
            return result
