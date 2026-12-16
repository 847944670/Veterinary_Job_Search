#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 data/site/data.json 落到本地 SQLite 数据库（data/portal.sqlite3）。

为什么用 SQLite：Python 标准库自带、单文件、零部署成本，足以承接
「原始快照(raw) → 加工结果(data.json) → 可查询数据库(portal.sqlite3)」三层里的存储层。
后续如果要上 Postgres / 后端服务，表结构可以直接迁移。

用法：
    python scripts/build_db.py          # 独立重建数据库并回写 data.json 的 db 字段
build_site_data.py 末尾也会调用 build_from_data()，日常不用单独跑。
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "site" / "data.json"
DB = ROOT / "data" / "portal.sqlite3"

SCHEMA = """
CREATE TABLE items (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  unit TEXT,
  unit_type TEXT,
  channel TEXT,
  kind TEXT,
  city TEXT,
  province TEXT,
  city_list TEXT,
  workplace TEXT,
  workplace_source TEXT,
  site TEXT,
  url TEXT,
  date TEXT,
  date_norm TEXT,
  window_state TEXT,
  fetched_at TEXT,
  category TEXT,
  category_label TEXT,
  query_id TEXT,
  query TEXT,
  priority TEXT,
  grade TEXT,
  grade_label TEXT,
  brief TEXT,
  summary TEXT,
  content_len INTEGER,
  salary TEXT,
  axes TEXT,
  is_noise INTEGER,
  off_topic INTEGER,
  origin TEXT,
  source_name TEXT,
  first_seen TEXT,
  times_seen INTEGER,
  dup_group TEXT,
  dup_count INTEGER,
  agent_verdict TEXT,
  agent_category TEXT,
  agent_score INTEGER,
  agent_reasons TEXT,
  account_verified INTEGER,
  major_type TEXT,
  degree_level TEXT,
  qual_json TEXT,
  attachments_json TEXT,
  expire_date TEXT,
  expire_state TEXT,
  has_recruit INTEGER,
  recruit_reason TEXT
);
CREATE TABLE daily_snapshots (
  date TEXT PRIMARY KEY,
  day TEXT,
  built_at TEXT,
  total INTEGER,
  effective INTEGER,
  new_items INTEGER,
  snapshot TEXT,
  size_kb REAL,
  channels_json TEXT
);
CREATE TABLE wechat_accounts (
  id TEXT PRIMARY KEY,
  name TEXT,
  owner TEXT,
  type TEXT,
  grade TEXT,
  grade_label TEXT,
  timeliness TEXT,
  checked_at TEXT,
  latest_article_title TEXT,
  latest_article_date TEXT,
  date_precision TEXT,
  verify TEXT,
  value TEXT,
  for_phd TEXT,
  freq TEXT,
  tags TEXT
);
CREATE TABLE source_health (
  id TEXT PRIMARY KEY,
  name TEXT,
  tier TEXT,
  unit TEXT,
  status TEXT,
  list_total INTEGER,
  kept INTEGER,
  new_count INTEGER,
  elapsed_ms INTEGER,
  last_run TEXT,
  note TEXT,
  url TEXT
);
CREATE TABLE keywords (
  id TEXT PRIMARY KEY,
  query TEXT,
  category TEXT,
  category_label TEXT,
  priority TEXT,
  cnt INTEGER,
  ran INTEGER,
  returned INTEGER,
  kept INTEGER,
  wx INTEGER
);
CREATE TABLE meta (
  key TEXT PRIMARY KEY,
  value TEXT
);
CREATE INDEX idx_items_unit_type ON items(unit_type);
CREATE INDEX idx_items_channel ON items(channel);
CREATE INDEX idx_items_geo ON items(province, city);
CREATE INDEX idx_items_grade ON items(grade);
CREATE INDEX idx_items_window ON items(window_state);
CREATE INDEX idx_items_date ON items(date);
CREATE INDEX idx_items_query ON items(query_id);
CREATE INDEX idx_items_major ON items(major_type);
CREATE INDEX idx_items_degree ON items(degree_level);
CREATE INDEX idx_items_expire ON items(expire_date);
CREATE INDEX idx_items_recruit ON items(has_recruit);
"""

TABLES = [
    ("items", "岗位与资讯条目"),
    ("wechat_accounts", "公众号关注清单"),
    ("source_health", "直采源健康记录"),
    ("keywords", "关键词执行台账"),
    ("daily_snapshots", "每日更新归档"),
    ("meta", "采集元信息"),
]


def _dumps(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def build_from_data(data: dict, db_path: Path = DB) -> dict:
    """用内存里的 data.json 结构建库，返回给前端展示的数据库统计。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA)

        items = data.get("items") or []
        conn.executemany(
            "INSERT OR REPLACE INTO items VALUES (" + ",".join("?" * 50) + ")",
            [(
                it.get("id"), it.get("title") or "", it.get("unit") or "",
                it.get("unitType") or "", it.get("channel") or "", it.get("kind") or "",
                it.get("city") or "", it.get("province") or "",
                _dumps(it.get("cityList") or []),
                it.get("workplace") or "", it.get("workplaceSource") or "",
                it.get("site") or "", it.get("url") or "", it.get("date") or "",
                it.get("dateNorm") or "", it.get("windowState") or "",
                it.get("fetchedAt") or "", it.get("category") or "",
                it.get("categoryLabel") or "", it.get("queryId") or "",
                it.get("query") or "", it.get("priority") or "",
                it.get("grade") or "", it.get("gradeLabel") or "",
                it.get("brief") or "", it.get("summary") or "",
                it.get("contentLen") or 0,
                _dumps(it.get("salary") or []), _dumps(it.get("axes") or []),
                1 if it.get("isNoise") else 0, 1 if it.get("offTopic") else 0,
                it.get("origin") or "", it.get("sourceName") or "",
                it.get("firstSeen") or "", it.get("timesSeen") or 1,
                it.get("dupGroup") or "", it.get("dupCount") or 0,
                it.get("agentVerdict") or "", it.get("agentCategory") or "",
                it.get("agentScore") or 0, _dumps(it.get("agentReasons") or []),
                1 if it.get("accountVerified") else 0,
                it.get("majorType") or "未标明",
                it.get("degreeLevel") or "未标明",
                _dumps(it.get("qual") or {}),
                _dumps(it.get("attachments") or []),
                it.get("expireDate") or "",
                it.get("expireState") or "unknown",
                1 if it.get("hasRecruit") else 0,
                it.get("recruitReason") or "",
            ) for it in items],
        )

        wechat = data.get("wechat") or []
        conn.executemany(
            "INSERT OR REPLACE INTO wechat_accounts VALUES (" + ",".join("?" * 16) + ")",
            [(
                w.get("id"), w.get("name"), w.get("owner"), w.get("type"),
                w.get("grade"), w.get("gradeLabel"), w.get("timeliness"),
                w.get("checkedAt"), w.get("latestArticleTitle"),
                w.get("latestArticleDate"), w.get("datePrecision"),
                w.get("verify"), w.get("value"), w.get("forPhD"),
                w.get("freq"), _dumps(w.get("tags") or []),
            ) for w in wechat],
        )

        health = data.get("sourcesHealth") or []
        conn.executemany(
            "INSERT OR REPLACE INTO source_health VALUES (" + ",".join("?" * 12) + ")",
            [(
                s.get("id") or s.get("name"), s.get("name"), s.get("tier"), s.get("unit"),
                s.get("status"), s.get("listTotal") or 0, s.get("kept") or 0,
                s.get("new") or 0, s.get("elapsedMs") or 0, s.get("lastRun"),
                s.get("note"), (s.get("urls") or [""])[0] if s.get("urls") else "",
            ) for s in health],
        )

        kws = data.get("keywords") or []
        conn.executemany(
            "INSERT OR REPLACE INTO keywords VALUES (" + ",".join("?" * 10) + ")",
            [(
                k.get("id"), k.get("query"), k.get("category"), k.get("categoryLabel"),
                k.get("priority"), k.get("cnt") or 0, 1 if k.get("ran") else 0,
                k.get("returned") or 0, k.get("kept") or 0, k.get("wx") or 0,
            ) for k in kws],
        )

        snaps = (data.get("daily") or {}).get("snapshots") or []
        conn.executemany(
            "INSERT OR REPLACE INTO daily_snapshots VALUES (" + ",".join("?" * 9) + ")",
            [(
                d.get("date"), d.get("day"), d.get("builtAt"), d.get("total") or 0,
                d.get("effective") or 0, d.get("newItems") or 0, d.get("snapshot"),
                d.get("sizeKB") or 0, _dumps(d.get("channels") or {}),
            ) for d in snaps],
        )

        meta = data.get("meta") or {}
        meta_rows = [
            ("batch", meta.get("batch") or ""),
            ("api", meta.get("api") or ""),
            ("collected_at", meta.get("collectedAt") or ""),
            ("total_returned", meta.get("totalReturned") or 0),
            ("unique_urls", meta.get("uniqueUrls") or 0),
            ("snapshot", meta.get("snapshot") or ""),
            ("built_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ]
        conn.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)", meta_rows)
        conn.commit()

        counts = {}
        for name, _ in TABLES:
            counts[name] = conn.execute("SELECT COUNT(*) FROM %s" % name).fetchone()[0]
        conn.execute("VACUUM")
    finally:
        conn.close()

    try:
        rel = db_path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        rel = str(db_path)
    return {
        "engine": "SQLite",
        "path": rel,
        "sizeKB": round(db_path.stat().st_size / 1024, 1),
        "builtAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tables": [{"name": n, "label": lab, "rows": counts.get(n, 0)} for n, lab in TABLES],
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not DATA.exists():
        sys.exit("缺少 data/site/data.json，请先跑 build_site_data.py")
    data = json.loads(DATA.read_text(encoding="utf-8"))
    stats = build_from_data(data)
    data["db"] = stats
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print("已生成数据库：%s（%.1f KB）" % (stats["path"], stats["sizeKB"]))
    for t in stats["tables"]:
        print("  - %-16s %-12s %d 行" % (t["name"], t["label"], t["rows"]))


if __name__ == "__main__":
    main()
