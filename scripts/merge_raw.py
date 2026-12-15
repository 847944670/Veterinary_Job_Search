#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把某一批次目录下所有「单条查询响应文件」重新解析并合并成 collected.json + stats.json。

用途：collect.py 早期版本重跑时会用当批结果覆盖 collected.json，导致早先采集的
查询（如 job_*）虽然响应文件还在盘上、却没进合并结果。本脚本以磁盘上的原始响应
为唯一事实来源，全量重建合并层，保证每条数据都能追溯到「哪个关键词、哪次调用」。

用法：
    python scripts/merge_raw.py 20261215
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from yuanbao_search import parse, norm_url  # noqa: E402
from keywords import all_queries  # noqa: E402

SKIP = {"collected.json", "stats.json", "_done.json"}


def site_of(url: str, site: str = "") -> str:
    if site:
        return site.strip()
    m = re.search(r"https?://([^/]+)", url or "")
    return m.group(1) if m else "未知"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    tag = sys.argv[1] if len(sys.argv) > 1 else datetime.now().strftime("%Y%m%d")
    batch = ROOT / "data" / "raw" / tag
    if not batch.exists():
        raise SystemExit("批次目录不存在：%s" % batch)

    specs = {s.id: s for s in all_queries()}
    pages_by_url: dict[str, dict] = {}
    meta_by_url: dict[str, dict] = {}
    query_stats = []
    wx_hits: list[str] = []

    files = sorted(p for p in batch.glob("*.json") if p.name not in SKIP
                   and not p.name.startswith("_backup"))
    for f in files:
        try:
            blob = json.loads(f.read_text(encoding="utf-8"))
            _, pages = parse(blob.get("response") or {})
        except SystemExit as e:
            print("跳过 %s：%s" % (f.name, str(e)[:60]))
            continue
        qid = f.stem
        spec = specs.get(qid)
        if not spec:
            print("跳过未知查询 %s" % qid)
            continue
        new = 0
        for p in pages:
            url = p.get("url", "")
            key = norm_url(url)
            if not key:
                continue
            if "mp.weixin.qq.com" in url and url not in wx_hits:
                wx_hits.append(url)
            if key in pages_by_url:
                continue
            pages_by_url[key] = p
            meta_by_url[key] = {"query_id": spec.id, "query": spec.query,
                                "category": spec.category, "priority": spec.priority}
            new += 1
        query_stats.append({"id": spec.id, "query": spec.query, "category": spec.category,
                            "priority": spec.priority, "returned": len(pages), "new": new,
                            "wx": sum(1 for p in pages if "mp.weixin.qq.com" in p.get("url", ""))})
        print("%-10s 返回 %3d，新增 %3d" % (qid, len(pages), new))

    merged = []
    for key, p in pages_by_url.items():
        rec = dict(p)
        rec["_source"] = meta_by_url.get(key) or {}
        merged.append(rec)

    site_counter = Counter(site_of(r.get("url", ""), r.get("site", "")) for r in merged)
    total_returned = sum(q["returned"] for q in query_stats)
    stats = {
        "collected_at": datetime.now().isoformat(timespec="seconds"),
        "batch": tag,
        "queries_run": len(query_stats),
        "total_returned": total_returned,
        "unique_urls": len(merged),
        "dedup_rate": round(1 - len(merged) / max(1, total_returned), 3),
        "wechat_hits": len(wx_hits),
        "wechat_sample": wx_hits[:10],
        "site_distribution": [{"site": s, "count": c} for s, c in site_counter.most_common()],
        "queries": query_stats,
    }
    (batch / "collected.json").write_text(json.dumps(merged, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    (batch / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    print("\n合计：%d 条查询，返回 %d 条，去重后 %d 条（去重率 %.1f%%），公众号 %d 条"
          % (stats["queries_run"], total_returned, len(merged), stats["dedup_rate"] * 100,
             stats["wechat_hits"]))


if __name__ == "__main__":
    main()