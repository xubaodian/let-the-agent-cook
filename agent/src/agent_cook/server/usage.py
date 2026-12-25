"""Single-owner usage reports derived from journal counters, never model content."""
import json
from datetime import UTC, datetime

from fastapi import HTTPException


def totals(store, session="", since=""):
    if since:
        try:
            instant = datetime.fromisoformat(since)
            if not instant.tzinfo:
                raise ValueError
            since = instant.astimezone(UTC).isoformat()
        except (ValueError, OverflowError):
            raise HTTPException(422, "请检查起始时间。") from None
    groups = {}
    def record(model, data):
        usage = data.get("usage") or {}
        provider = usage.get("provider", "unknown")
        api = usage.get("api", "unknown")
        transport = usage.get("transport", "http")
        row = groups.setdefault((model, provider, api, transport), dict(
            model=model, provider=provider, api=api, transport=transport, calls=0, continued=0,
            input=None, output=None, total=None, cached=None, reasoning=None,
            cacheInput=0, cacheCalls=0, totalCalls=0, partial=None))
        row["calls"] += 1
        row["continued"] += int(usage.get("continued") is True)
        for field in ("input", "output", "total", "cached", "reasoning"):
            n = usage.get(field, data.get("prompt_tokens") if field == "input" else None)
            if type(n) is int and n >= 0:
                row[field] = (row[field] or 0) + n
                if field in ("input", "output") and usage.get("total") is None:
                    row["partial"] = (row["partial"] or 0) + n
                if field == "total":
                    row["totalCalls"] += 1
                if field == "cached" and type(usage.get("input")) is int:
                    row["cacheCalls"] += 1
                    row["cacheInput"] += usage["input"]

    with store.connection() as db:
        for model, raw in db.execute("""
            SELECT coalesce(json_extract(event,'$.data.model'), json_extract(request,'$.model')),
                   json_extract(event,'$.data')
            FROM events JOIN runs ON runs.id = events.run_id
            WHERE json_extract(event,'$.type') IN ('model.finished','context.usage','image.usage')
              AND (? = '' OR json_extract(request,'$.session_id') = ?)
              AND json_extract(event,'$.timestamp') >= ?
        """, (session, session, since)):
            record(model, json.loads(raw))
        if not session:
            for model, raw in db.execute("SELECT model,usage FROM background_usage WHERE recorded >= ?", (since,)):
                record(model, {"usage":json.loads(raw)})
    return sorted(groups.values(), key=lambda row: row["total"] or 0, reverse=True)
