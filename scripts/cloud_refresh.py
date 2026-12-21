#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""云端一次刷新：直采 + 聚合站监控 → 重建站点 →（可选）部署上线。

为什么要单独一个入口：
- run_daily.py 会跑元宝搜索，云端没有 `.env` 里的搜索密钥，跑了也只会失败；
- 云端只需要「翻官网 + 翻高校人才网栏目 + 重建 + 上线」这一段，正好覆盖「有新公告就上线」。

依赖仓库里已入库的快照（见 .gitignore 白名单）：
- data/raw/20261215/collected.json  元宝搜索累计批次，缺了 build_site_data.py 会直接报错
- data/raw/20261215/stats.json      批次统计
- data/site/live.json               官网直采 + 聚合站监控累积库
- data/site/source_health.json      数据源健康表

用法（云端自动化任务里每次都跑这一条）：
    python scripts/cloud_refresh.py              # 采集 + 重建，不部署
    python scripts/cloud_refresh.py --deploy     # 采集 + 重建 + 部署上线
    python scripts/cloud_refresh.py --no-fetch   # 只重建 + 部署（跳过抓取）

任一步失败即中止并返回非 0，避免把不完整的站点发上线。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
ENV = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def run(step: str, script: str, args: list[str], timeout: int = 1800) -> None:
    t0 = time.time()
    print("\n$ python scripts/%s %s" % (script, " ".join(args)), flush=True)
    env = dict(**__import__("os").environ)
    env.update(ENV)
    p = subprocess.run([PY, str(ROOT / "scripts" / script)] + args, cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, env=env)
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    print(out, flush=True)
    if p.returncode != 0:
        raise SystemExit("[FAIL] %s 退出码 %s" % (step, p.returncode))
    tail = [ln for ln in out.splitlines() if ln.strip()][-1:] or [""]
    print("[OK ] %-10s %5.1fs  %s" % (step, time.time() - t0, tail[0][:90]), flush=True)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="云端一次刷新：采集 → 重建 → 部署")
    ap.add_argument("--days", type=int, default=400, help="直采/监控回看天数")
    ap.add_argument("--no-fetch", action="store_true", help="跳过抓取，只重建")
    ap.add_argument("--deploy", action="store_true", help="重建后部署上线")
    args = ap.parse_args()

    src = ROOT / "data" / "raw" / "20261215" / "collected.json"
    if not src.exists():
        raise SystemExit("缺少搜索快照 %s，无法重建完整站点（检查 .gitignore 白名单是否生效）"
                         % src.relative_to(ROOT))

    if not args.no_fetch:
        run("官网直采", "fetch_sources.py", ["--days", str(args.days)])
        run("站点监控", "site_watch.py", ["--days", str(args.days)])
    run("建模", "build_site_data.py", [])
    run("建站", "build_site.py", [])
    if args.deploy:
        run("云端部署", "deploy_site.py", [], timeout=900)
    print("\n云端刷新完成", flush=True)


if __name__ == "__main__":
    main()
