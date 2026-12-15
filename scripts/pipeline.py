#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一条命令跑完：采集 → 建模建站 → 云端部署 → 提交推送 GitHub。

用法：
    python scripts/pipeline.py                  # 全流程（会消耗搜索接口额度）
    python scripts/pipeline.py --no-collect     # 不采集，直接重建 + 部署 + 推送
    python scripts/pipeline.py --no-search      # 只跑白名单直采，不调搜索接口
    python scripts/pipeline.py --no-deploy      # 只到建站，不发布
    python scripts/pipeline.py --no-push        # 不发 GitHub
    python scripts/pipeline.py -m "改了什么"     # 自定义提交信息

任一步失败即中止，后续步骤不会执行（避免把坏版本发上线）。
日志：logs/pipeline_YYYYMMDD.log
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
PY = sys.executable

sys.path.insert(0, str(SCRIPTS))
import deploy_site  # noqa: E402  复用其 cli()/deploy()


class Runner:
    def __init__(self, log_path: Path):
        self.log_path = log_path
        self.steps: list[tuple[str, bool, float]] = []

    def step(self, name: str, fn) -> bool:
        t0 = time.time()
        print("\n>>> %s" % name)
        try:
            fn()
            ok = True
            note = ""
        except (Exception, SystemExit) as exc:  # 单步失败不抛出，交给上层中止
            ok = False
            note = str(exc) or "子脚本非零退出"
        cost = time.time() - t0
        self.steps.append((name, ok, cost))
        print("<<< %s %s %.1fs %s" % ("OK" if ok else "FAIL", name, cost, note[:160]))
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write("[%s] %-18s %-4s %6.1fs %s\n" % (
                datetime.now().strftime("%H:%M:%S"), name, "OK" if ok else "FAIL", cost, note))
        return ok

    def summary(self) -> bool:
        print("\n" + "=" * 74)
        for name, ok, cost in self.steps:
            print("%-6s %-18s %6.1fs" % ("OK" if ok else "FAIL", name, cost))
        print("=" * 74)
        return all(ok for _, ok, _ in self.steps)


def run_python(script: str, args: list[str]) -> None:
    """跑子脚本；失败时抛异常。"""
    cmd = [PY, str(SCRIPTS / script)] + args
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=3000)
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    tail = "\n".join([ln for ln in out.splitlines() if ln.strip()][-3:])
    if p.returncode != 0:
        raise RuntimeError("%s 失败（退出码 %s）：%s" % (script, p.returncode, tail))
    print(tail)


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git"] + list(args), cwd=str(ROOT), capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def ensure_git_ready() -> None:
    if not (ROOT / ".git").exists():
        raise RuntimeError("当前目录不是 git 仓库，先执行 git init / 配置 origin")


def commit_and_push(message: str) -> None:
    ensure_git_ready()
    status = git("status", "--porcelain").stdout.strip()
    if not status:
        print("工作区无改动，跳过提交")
    else:
        changed = len([ln for ln in status.splitlines() if ln.strip()])
        git("add", "-A")
        done = git("commit", "-q", "-m", message)
        if done.returncode != 0:
            raise RuntimeError("提交失败：%s" % (done.stderr or "").strip()[:200])
        print("已提交 %d 个文件：%s" % (changed, message))

    pushed = git("push")
    if pushed.returncode != 0:
        raise RuntimeError("推送失败：%s" % (pushed.stderr or "").strip()[:200])
    print("已推送 origin/main")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="采集 → 建站 → 部署 → 推送")
    ap.add_argument("--no-collect", action="store_true", help="跳过采集，只重建/部署/推送")
    ap.add_argument("--no-search", action="store_true", help="采集时跳过搜索接口，只跑直采")
    ap.add_argument("--no-fetch", action="store_true", help="采集时跳过直采，只跑搜索")
    ap.add_argument("--no-deploy", action="store_true", help="不部署云端")
    ap.add_argument("--no-push", action="store_true", help="不推送 GitHub")
    ap.add_argument("--days", type=int, default=400, help="直采回看天数")
    ap.add_argument("--batch", default="20261215", help="搜索累计批次目录")
    ap.add_argument("-m", "--message", default=None, help="提交信息，默认带日期")
    args = ap.parse_args()

    stamp = datetime.now()
    log_path = LOGS / ("pipeline_%s.log" % stamp.strftime("%Y%m%d"))
    runner = Runner(log_path)
    print("流水线启动 %s    日志 %s" % (stamp.strftime("%Y-%m-%d %H:%M:%S"),
                                        log_path.relative_to(ROOT)))

    # 1) 采集 + 建模 + 建站
    if args.no_collect:
        if not runner.step("建模 build_site_data", lambda: run_python("build_site_data.py", [])):
            sys.exit(1)
        if not runner.step("建站 build_site", lambda: run_python("build_site.py", [])):
            sys.exit(1)
    else:
        daily = ["--days", str(args.days), "--batch", args.batch]
        if args.no_search:
            daily.append("--no-search")
        if args.no_fetch:
            daily.append("--no-fetch")
        if not runner.step("采集+建模+建站 run_daily",
                           lambda: run_python("run_daily.py", daily)):
            sys.exit(1)

    # 2) 部署
    if args.no_deploy:
        print("\n>>> 跳过部署（--no-deploy）")
    else:
        def do_deploy() -> None:
            url = deploy_site.deploy()
            print("线上地址：", url)
        if not runner.step("云端部署", do_deploy):
            sys.exit(1)

    # 3) 提交推送
    if args.no_push:
        print("\n>>> 跳过推送（--no-push）")
    else:
        msg = args.message or "更新：%s 采集数据与站点" % stamp.strftime("%Y-%m-%d")
        if not runner.step("提交推送 GitHub", lambda: commit_and_push(msg)):
            sys.exit(1)

    sys.exit(0 if runner.summary() else 1)


if __name__ == "__main__":
    main()
