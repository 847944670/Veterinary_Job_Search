#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""站点定向监控：直接翻聚合招聘站（高校人才网）的学科栏目，抓当天新公告。

与其它两条采集链路的分工：
- collect.py        按关键词全网搜，广，但有索引延迟、受接口额度约束
- fetch_sources.py  翻 11 个一手官网栏目，快且权威，但只覆盖我们配了白名单的单位
- 本脚本             定向翻「高校人才网」兽医学 / 畜牧学 / 水产 / 实验教辅 / 科研机构等栏目，
                    补上搜索索引滞后、官网白名单又覆盖不到的高校院所公告

产出（与 fetch_sources 共用同一套库，网站「数据来源」页会自动显示）：
- data/sources/<YYYYMMDD>/<sourceId>.json
- data/site/live.json
- data/site/source_health.json

用法：
    python scripts/site_watch.py                    # 抓全部监控栏目
    python scripts/site_watch.py --source gx_vet    # 只抓兽医学栏目
    python scripts/site_watch.py --no-detail        # 只更新列表，不抓正文
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from sources import SITE_WATCH  # noqa: E402
from qualification import sane_deadline  # noqa: E402
from fetch_sources import (  # noqa: E402
    HEALTH, LIVE, SRC_DIR, clean_title, extract_attachments, http_get,
    keep_item, norm_url, strip_tags,
)

DATE_RE = re.compile(r"(20\d{2})\s*[-/年\.]\s*(\d{1,2})\s*[-/月\.]\s*(\d{1,2})")
PUB_RE = re.compile(r"(?:发布|更新|公布|信息发布|发布时间|发布日期)[^0-9]{0,8}(20\d{2}[-/\.]\d{1,2}[-/\.]\d{1,2})")
DEADLINE_RE = re.compile(r"(?:报名|投递|申请|应聘)?\s*截止(?:时间|日期)[：: ]{0,3}"
                         r"(20\d{2}[-/\.]\d{1,2}[-/\.]\d{1,2})")
UNTIL_RE = re.compile(r"(?:报名|投递|申请)(?:时间|日期)?[：: ]?[^\n]{0,40}?至\s*"
                      r"(20\d{2}[-/\.]\d{1,2}[-/\.]\d{1,2})")


def log(msg: str) -> None:
    print(msg, flush=True)


def norm_date(s: str) -> str:
    m = DATE_RE.search(s or "")
    if not m:
        return ""
    return "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))


def parse_column(html: str, page_url: str) -> list[dict]:
    """从栏目页抠出公告条目：标题 + 链接。列表页不带日期，日期回详情页取。"""
    out, seen = [], set()
    for m in re.finditer(r"<a\b([^>]*)>(.*?)</a>", html, re.S | re.I):
        attrs, inner = m.group(1), m.group(2)
        hm = re.search(r'href=["\']([^"\']*?/announcement/detail/\d+\.html)["\']', attrs)
        if not hm:
            continue
        href = urljoin(page_url, hm.group(1))
        tm = re.search(r'title=["\']([^"\']*)["\']', attrs)
        inner_txt = clean_title(strip_tags(inner))
        attr_txt = clean_title(strip_tags(tm.group(1))) if tm else ""
        # 有的条目 title 属性被截断（如「烟台黄金职业学院2026」），取更长的一侧
        title = attr_txt if len(attr_txt) >= len(inner_txt) else inner_txt
        if not (6 <= len(title) <= 90):
            continue
        key = norm_url(href)
        if key in seen:
            continue
        seen.add(key)
        out.append({"title": title, "url": href})
    return out


def parse_article(html: str, url: str, fallback_title: str = "") -> dict:
    """解析公告详情页：标题、发布日期、报名截止、正文、附件。"""
    def m1(pat: str) -> str:
        m = re.search(pat, html, re.S | re.I)
        return (m.group(1) if m else "").strip()

    title = m1(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"')
    if not title:
        title = m1(r"<title>(.*?)</title>")
        title = re.sub(r"[-_].{0,30}$", "", title)
    title = clean_title(title) or fallback_title

    body = strip_tags(html)
    pos = body.find(title[:14]) if title else -1
    if pos > 0:
        body = body[pos:]

    pub = ""
    for pat in (r'"(?:publishTime|publish_time|createTime|releaseTime)"\s*:\s*"([^"]+)"',
                r"发布时间[：: ]{0,3}(20\d{2}[-/\.]\d{1,2}[-/\.]\d{1,2})",
                r"发布日期[：: ]{0,3}(20\d{2}[-/\.]\d{1,2}[-/\.]\d{1,2})"):
        v = m1(pat)
        if v and DATE_RE.search(v):
            pub = norm_date(v)
            break

    deadline = ""
    for pat in (DEADLINE_RE, UNTIL_RE):
        m = pat.search(body)
        if m:
            deadline = sane_deadline(norm_date(m.group(1)))
            if deadline:
                break

    return {
        "title": title,
        "url": url,
        "date": pub,
        "deadline": deadline,
        "content": body[:6000],
        "attachments": extract_attachments(html, url),
    }


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="", help="只抓指定 sourceId")
    ap.add_argument("--days", type=int, default=400, help="只收最近 N 天的条目")
    ap.add_argument("--max-detail", type=int, default=12, help="每个栏目每轮最多抓多少条正文")
    ap.add_argument("--no-detail", action="store_true", help="不抓正文，只更新列表")
    ap.add_argument("--delay", type=float, default=0.8)
    args = ap.parse_args()

    today = datetime.now()
    day_tag = today.strftime("%Y%m%d")
    since = (today - timedelta(days=args.days)).strftime("%Y-%m-%d")
    now_iso = today.isoformat(timespec="seconds")
    out_dir = SRC_DIR / day_tag
    out_dir.mkdir(parents=True, exist_ok=True)

    live = load_json(LIVE, {"updatedAt": "", "items": []})
    live_items = {norm_url(x["url"]): x for x in live.get("items", [])}
    health = load_json(HEALTH, {"updatedAt": "", "sources": []})
    health_map = {h["id"]: h for h in health.get("sources", [])}

    targets = [s for s in SITE_WATCH if not args.source or s["id"] == args.source]
    log("=" * 78)
    log("站点定向监控：%d 个栏目（%s 起）" % (len(targets), since))
    log("=" * 78)

    for s in targets:
        t0 = time.time()
        rows, errors, codes = [], [], []
        for page in s["urls"]:
            try:
                code, html = http_get(page)
                codes.append(code)
                rows.extend(parse_column(html, page))
            except Exception as e:  # noqa: BLE001
                errors.append("%s: %s" % (page, str(e)[:60]))

        uniq, seen = [], set()
        for r in rows:
            k = norm_url(r["url"])
            if k in seen:
                continue
            seen.add(k)
            uniq.append(r)

        kept, dropped_irr = [], 0
        for r in uniq:
            ok, why = keep_item(r["title"], s.get("mode", "vet"))
            if not ok:
                dropped_irr += 1
                continue
            r["keepWhy"] = why
            kept.append(r)

        new_count, dropped_old, detail_ok, detail_fail = 0, 0, 0, 0
        for r in kept:
            k = norm_url(r["url"])
            cur = live_items.get(k)
            if cur is None:
                art = {"title": r["title"], "url": r["url"], "date": "", "deadline": "",
                       "content": "", "attachments": []}
                if not args.no_detail:
                    try:
                        _, dhtml = http_get(r["url"])
                        art = parse_article(dhtml, r["url"], r["title"])
                        art["title"] = art["title"] or r["title"]
                        detail_ok += 1
                        time.sleep(args.delay * 0.5)
                    except Exception as e:  # noqa: BLE001
                        detail_fail += 1
                        errors.append("%s: 正文 %s" % (r["url"], str(e)[:50]))
                if not art["date"]:
                    art["date"] = ""
                if art["date"] and art["date"] < since:
                    dropped_old += 1
                    continue
                live_items[k] = {
                    "url": art["url"], "title": art["title"] or r["title"],
                    "date": art["date"], "dateSource": "原文" if art["date"] else "未知",
                    "deadline": art.get("deadline", ""),
                    "sourceId": s["id"], "sourceName": s.get("source_name") or s["name"],
                    "watchColumn": s.get("column", ""),
                    "tier": s["tier"], "unit": "", "keepWhy": r["keepWhy"],
                    "content": art.get("content", ""), "contentLen": len(art.get("content", "")),
                    "attachments": art.get("attachments", []),
                    "firstSeen": now_iso, "lastSeen": now_iso, "timesSeen": 1,
                }
                new_count += 1
            else:
                cur["lastSeen"] = now_iso
                cur["timesSeen"] = int(cur.get("timesSeen", 1)) + 1

        ok = not errors
        health_map[s["id"]] = {
            "id": s["id"], "name": s["name"], "tier": s["tier"], "unit": "",
            "mode": s.get("mode", "vet"), "urls": s["urls"], "note": s["note"],
            "status": "ok" if ok else "fail", "httpCodes": codes, "errors": errors[:5],
            "listTotal": len(uniq), "kept": len(kept), "new": new_count,
            "droppedIrrelevant": dropped_irr, "droppedOld": dropped_old,
            "detailOk": detail_ok, "detailFail": detail_fail,
            "lastRun": now_iso, "elapsedMs": int((time.time() - t0) * 1000),
        }
        (out_dir / ("%s.json" % s["id"])).write_text(
            json.dumps({"source": s, "kept": kept, "errors": errors}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        log("  %-10s %-4s 列表 %3d → 收录 %2d（新增 %2d，正文 %2d） %5dms %s"
            % (s["id"], "OK" if ok else "ERR", len(uniq), len(kept), new_count,
               detail_ok, int((time.time() - t0) * 1000),
               ("错误: " + errors[0][:46]) if errors else ""))

    items = sorted(live_items.values(),
                   key=lambda x: (x.get("date") or "", x.get("firstSeen") or ""), reverse=True)
    LIVE.write_text(json.dumps({"updatedAt": now_iso, "count": len(items), "items": items},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    hs = sorted(health_map.values(), key=lambda h: (h.get("status") != "ok", h.get("id", "")))
    HEALTH.write_text(json.dumps({"updatedAt": now_iso, "sources": hs},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    log("-" * 78)
    log("完成：累积 %d 条（含搜索/直采/监控），健康表 %d 个源" % (len(items), len(hs)))


if __name__ == "__main__":
    main()
