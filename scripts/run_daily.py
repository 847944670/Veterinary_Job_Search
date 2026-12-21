#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日采集总调度：一条命令跑完「直采 → 搜索 → 建站」。

顺序不能乱：
    1) fetch_sources.py   11 个白名单源直采（拿原站发布日期）
    2) site_watch.py      聚合站栏目监控（高校人才网兽医学/畜牧学等 8 个栏目）
    3) collect.py         P0 关键词刷新（结果按 URL 去重累加，不覆盖历史）
    4) build_site_data.py 合并成前端 JSON（直采与搜索按 URL 对齐）
    5) build_site.py      内联数据生成 site/index.html

用法：
    python scripts/run_daily.py                # 全流程
    python scripts/run_daily.py --no-search    # 只跑直采（不消耗搜索接口额度）
    python scripts/run_daily.py --no-fetch     # 只跑搜索

日志：logs/daily_YYYYMMDD.log
由 Windows 计划任务「兽医求职-每日采集」每天 22:00 调用 run_daily.bat。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
PY = sys.executable


def run(step: str, args: list[str], log, timeout: int = 2400) -> tuple[bool, float]:
    t0 = time.time()
    log.write("\n$ python %s\n" % " ".join(args))
    log.flush()
    try:
        p = subprocess.run([PY] + args, cwd=str(ROOT), capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
        out = (p.stdout or "") + (p.stderr or "")
        log.write(out)
        log.flush()
        tail = [ln for ln in out.strip().splitlines() if ln.strip()][-1:] or [""]
        ok = p.returncode == 0
        print("[%s] %-14s %5.1fs  %s" % ("OK " if ok else "FAIL", step,
                                         time.time() - t0, tail[0][:90]))
        return ok, time.time() - t0
    except subprocess.TimeoutExpired:
        log.write("TIMEOUT after %ss\n" % timeout)
        print("[FAIL] %-14s 超时 %ss" % (step, timeout))
        return False, time.time() - t0


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-search", action="store_true", help="跳过元宝搜索，只跑直采")
    ap.add_argument("--no-fetch", action="store_true", help="跳过直采，只跑搜索")
    ap.add_argument("--days", type=int, default=400, help="直采回看天数")
    ap.add_argument("--batch", default="20261215", help="搜索累计批次目录")
    args = ap.parse_args()

    stamp = datetime.now()
    log_path = LOGS / ("daily_%s.log" % stamp.strftime("%Y%m%d"))
    t_all = time.time()
    print("=" * 74)
    print("每日采集 %s" % stamp.strftime("%Y-%m-%d %H:%M:%S"))
    print("=" * 74)

    results = []
    with log_path.open("a", encoding="utf-8") as log:
        log.write("\n\n===== RUN %s =====\n" % stamp.isoformat(timespec="seconds"))
        if not args.no_fetch:
            results.append(("直采", *run("直采", ["scripts/fetch_sources.py", "--days", str(args.days)], log)))
            results.append(("站点监控", *run("站点监控", ["scripts/site_watch.py", "--days", str(args.days)], log)))
        if not args.no_search:
            results.append(("搜索", *run("搜索", ["scripts/collect.py", "--priority", "P0",
                                                "--batch", args.batch, "--force"], log)))
        results.append(("建模", *run("建模", ["scripts/build_site_data.py"], log)))
        results.append(("建站", *run("建站", ["scripts/build_site.py"], log)))
        log.write("\n耗时 %.1fs，结果 %s\n" % (time.time() - t_all, results))

    ok_n = sum(1 for _, ok, _ in results if ok)
    print("-" * 74)
    print("完成 %d/%d 步，总耗时 %.1fs，日志 %s" %
          (ok_n, len(results), time.time() - t_all, log_path.relative_to(ROOT)))
    print("打开网站：http://127.0.0.1:8765/site/index.html 或直接双击 site\\index.html")
    if ok_n != len(results):
        sys.exit(1)


if __name__ == "__main__":
    main()