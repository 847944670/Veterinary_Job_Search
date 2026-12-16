#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量采集编排：关键词矩阵 → SearchPro → raw 层 + 来源统计

特性：
- 断点续跑：已成功落地的查询自动跳过
- 全局 URL 去重：跨查询按归一化 URL 去重
- 限速：每次调用间隔可配，避免 RequestLimitExceeded
- 来源统计：按 site 字段聚合，供「数据源可信度评估」使用
- 公众号验证：统计 mp.weixin.qq.com 命中数

用法：
    python scripts/collect.py --priority P0              # 跑 MVP 批次
    python scripts/collect.py --priority P0 --limit 8    # 只跑前 8 条（调试）
    python scripts/collect.py --priority P0 --delay 1.5  # 自定义间隔
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from yuanbao_search import call, parse, norm_url, load_env  # noqa: E402
from keywords import by_priority, all_queries  # noqa: E402

load_env()  # 加载 .env 中的腾讯云密钥

RAW_DIR = ROOT / "data" / "raw"


def site_of(url: str, site: str = "") -> str:
    """归一化来源平台名。"""
    if site:
        return site.strip()
    m = re.search(r"https?://([^/]+)", url or "")
    return m.group(1) if m else "未知"


def load_done(done_file: Path) -> set[str]:
    if not done_file.exists():
        return set()
    return set(json.loads(done_file.read_text(encoding="utf-8")))


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser()
    ap.add_argument("--priority", choices=["P0", "P1", "P2"])
    ap.add_argument("--ids", default="", help="只跑指定 id，逗号分隔（如 syn_01,bio_01）")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--delay", type=float, default=1.2)
    ap.add_argument("--batch", default="", help="批次目录名，默认今天（YYYYMMDD）；日报固定用累计批次")
    ap.add_argument("--force", action="store_true", help="忽略 _done.json 标记，强制重跑全部查询（日报用，结果仍按 URL 去重累加）")
    args = ap.parse_args()

    specs = by_priority(args.priority) if args.priority else all_queries()
    if args.ids:
        want = [x.strip() for x in args.ids.split(",") if x.strip()]
        specs = [s for s in all_queries() if s.id in want]
    if args.limit:
        specs = specs[: args.limit]

    date_tag = args.batch or datetime.now().strftime("%Y%m%d")
    batch_dir = RAW_DIR / date_tag
    batch_dir.mkdir(parents=True, exist_ok=True)
    done_file = batch_dir / "_done.json"
    done = set() if args.force else load_done(done_file)

    all_pages: dict[str, dict] = {}          # norm_url -> page（全局去重）
    page_meta: dict[str, dict] = {}          # norm_url -> 首次命中的查询信息
    site_counter: Counter = Counter()
    wx_hits: list[str] = []
    query_stats = []

    # ---- 断点续跑：把本批次已落地的数据先载入，避免重跑时被新结果覆盖 ----
    existing_collected = batch_dir / "collected.json"
    if existing_collected.exists():
        for rec in json.loads(existing_collected.read_text(encoding="utf-8")):
            key = norm_url(rec.get("url", ""))
            if not key:
                continue
            all_pages[key] = {k: v for k, v in rec.items() if k != "_source"}
            page_meta[key] = rec.get("_source") or {}
            site_counter[site_of(rec.get("url", ""), rec.get("site", ""))] += 1
        print("续跑：已载入历史 %d 条" % len(all_pages))
    existing_stats = batch_dir / "stats.json"
    if existing_stats.exists():
        prev = json.loads(existing_stats.read_text(encoding="utf-8"))
        query_stats = list(prev.get("queries") or [])
        wx_hits = list(prev.get("wechat_sample") or [])
        for qid in prev.get("done") or []:
            done.add(qid)

    print("=" * 74)
    print("批量采集：%s 批次，共 %d 条查询，间隔 %.1fs" %
          (args.priority or "全部", len(specs), args.delay))
    print("=" * 74)

    for idx, spec in enumerate(specs, 1):
        if spec.id in done:
            print("[%2d/%d] %s — 已完成，跳过" % (idx, len(specs), spec.id))
            continue
        try:
            resp = call(spec.to_payload())
            r, pages = parse(resp)
        except SystemExit as e:
            print("[%2d/%d] %s — 失败：%s" % (idx, len(specs), spec.id, str(e)[:80]))
            continue

        out = batch_dir / ("%s.json" % spec.id)
        out.write_text(json.dumps({"payload": spec.to_payload(), "response": resp},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
        done.add(spec.id)
        done_file.write_text(json.dumps(sorted(done), ensure_ascii=False), encoding="utf-8")

        new = 0
        for p in pages:
            u = p.get("url", "")
            key = norm_url(u)
            if not key:
                continue
            if "mp.weixin.qq.com" in u:
                wx_hits.append(u)
            if key in all_pages:
                continue
            all_pages[key] = p
            page_meta[key] = {"query_id": spec.id, "query": spec.query,
                              "category": spec.category, "priority": spec.priority}
            site_counter[site_of(u, p.get("site", ""))] += 1
            new += 1
        query_stats.append({"id": spec.id, "query": spec.query,
                            "returned": len(pages), "new": new,
                            "wx": sum(1 for p in pages if "mp.weixin.qq.com" in p.get("url", ""))})
        print("[%2d/%d] %s — 返回 %d，新增 %d，公众号 %d" %
              (idx, len(specs), spec.query[:26], len(pages), new, query_stats[-1]["wx"]))
        time.sleep(args.delay)

    # 落地合并结果
    merged = []
    for key, p in all_pages.items():
        rec = dict(p)
        rec["_source"] = page_meta.get(key) or {}
        merged.append(rec)

    # 来源统计以合并后的全量为准
    site_counter = Counter(site_of(r.get("url", ""), r.get("site", "")) for r in merged)

    # 查询台账按关键词顺序去重合并
    order_map = {s.id: i for i, s in enumerate(specs)}
    dedup_q: dict[str, dict] = {}
    for q in query_stats:
        dedup_q[q["id"]] = q
    query_stats = sorted(dedup_q.values(), key=lambda q: order_map.get(q["id"], 999))

    (batch_dir / "collected.json").write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    stats = {
        "collected_at": datetime.now().isoformat(timespec="seconds"),
        "priority": args.priority or "ALL",
        "queries_run": len(query_stats),
        "done": sorted(done),
        "total_returned": sum(q["returned"] for q in query_stats),
        "unique_urls": len(merged),
        "dedup_rate": round(1 - len(merged) / max(1, sum(q["returned"] for q in query_stats)), 3),
        "wechat_hits": len(wx_hits),
        "wechat_sample": wx_hits[:10],
        "site_distribution": [{"site": s, "count": c} for s, c in site_counter.most_common()],
        "queries": query_stats,
    }
    (batch_dir / "stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 74)
    print("采集完成：返回 %d 条，去重后 %d 条，去重率 %.1f%%，公众号命中 %d 条" %
          (stats["total_returned"], stats["unique_urls"],
           stats["dedup_rate"] * 100, stats["wechat_hits"]))
    print("\n来源分布 TOP 20：")
    for item in stats["site_distribution"][:20]:
        print("  %-30s %d" % (item["site"][:30], item["count"]))
    print("\n产出：%s" % batch_dir.relative_to(ROOT))


if __name__ == "__main__":
    main()
