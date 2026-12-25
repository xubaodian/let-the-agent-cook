import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx

from agent_cook.settings import settings_directory
from agent_cook.sandbox.limits import MAX_SITE_ARCHIVE
from .bundle import Bundle
from .merges import follow
from .service import Publisher, Target


def main(argv):
    parser = argparse.ArgumentParser(prog="agent-cook publish", description="Review and publish a .publish.zip delivery.")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="Only inspect the local manifest")
    parser.add_argument("--original", action="store_true", help="Also publish the included PPTX")
    parser.add_argument("--restore", metavar="REVISION", help="Restore a previously deployed version of this work")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--gallery", action="store_true", help="Submit a showcase PR and wait for CI to merge it")
    action.add_argument("--unlist", action="store_true", help="Propose removing the listing only")
    args = parser.parse_args(argv)
    try:
        if args.bundle.stat().st_size > MAX_SITE_ARCHIVE:
            raise ValueError("发布包超过 128 MiB。")
        work = Bundle.decode(args.bundle.read_bytes())
        service = Publisher(settings_directory() / "publish")
        target = Target.load()
        original = args.original
        if args.restore:
            work, original = service.restore(target.account, work.slug, args.restore)
        history = service.history(target.account, work.slug)
        print(json.dumps({**work.metadata, **history, "account": target.account,
                          "repository": target.repo if args.gallery or args.unlist else None,
                          "revision": work.revision(original), "remove": args.unlist,
                          "files": list(work.assets(original))}, ensure_ascii=False, indent=2))
        if args.dry_run:
            return 0
        target.validate(args.gallery or args.unlist)
        if not sys.stdin.isatty() or input("确认公开操作？输入作品短名以继续 > ").strip() != work.slug:
            print("已取消，未上传。", file=sys.stderr)
            return 1
        result = asyncio.run(service.publish(target, work, expected=history["current"], original=original,
                                             listing=args.gallery, remove=args.unlist))
        if result.get("automatic"):
            print("等待收录 PR 的 CI 检查，通过后自动合并。", result["pr"], file=sys.stderr)
            asyncio.run(follow(service, target, result))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result["status"] in {"unverified", "listing_failed", "ci_failed", "expired", "blocked", "changed"})
    except (ValueError, OSError, KeyError, TypeError, httpx.HTTPError, EOFError, KeyboardInterrupt) as exc:
        print(str(exc) if type(exc) is ValueError else "未能确认发布，请检查配置和网络。", file=sys.stderr)
        return 1
