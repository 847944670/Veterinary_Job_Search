#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""高校人才网实时监控（常驻进程）：栏目有新公告时，本地网站几秒内就能看到。

和 site_watch.py 的分工：
- site_watch.py 是「定时 / 手动全量」：每天翻整页栏目 HTML（每页约 400KB），适合补历史；
- 本脚本常驻运行，轮询栏目页背后的轻量列表接口
  /home/change-latest-announcement（每栏目约 7KB，只含最新 12 条），
  只有发现新链接才回详情页取正文，然后：
    1) 合并进 data/site/live.json 与 data/site/source_health.json
    2) 重建 data/site/data.json 与 site/index.html
    3) 写入新岗位收件箱 data/site/inbox.json
    4) Windows 桌面气泡提醒
    5) 通过内置本地 HTTP 服务（默认 http://127.0.0.1:8765/）把新岗位实时推给
       已打开的网页（SSE），页面顶部弹出「发现 N 条新岗位 · 刷新查看」

用法：
    python scripts/watch_live.py                 # 常驻，默认每 120 秒检查一次
    python scripts/watch_live.py --interval 60   # 60 秒一次
    python scripts/watch_live.py --once          # 只检查一轮（调试）
    python scripts/watch_live.py --no-serve      # 不起本地 HTTP 服务
    python scripts/watch_live.py --no-notify     # 不弹桌面气泡
    python scripts/watch_live.py --deploy        # 有新岗位时顺带重新部署云端

日志：logs/watch_YYYYMMDD.log
"""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from sources import SITE_WATCH  # noqa: E402
from qualification import sane_deadline  # noqa: E402
from fetch_sources import (  # noqa: E402
    CTX, HEALTH, LIVE, clean_title, http_get, keep_item, norm_url, strip_tags,
)
from site_watch import parse_article  # noqa: E402

OUT = ROOT / "data" / "site"
STATE = OUT / "watch_state.json"
INBOX = OUT / "inbox.json"
LOCK = OUT / "watch_live.lock"
LOGS = ROOT / "logs"
FEED = "https://www.gaoxiaojob.com/home/change-latest-announcement?columnId=%s&page=%d"
SITE_BASE = "https://www.gaoxiaojob.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

BLOCK_RE = re.compile(r'<div class="recruit-information[^"]*">(.*?)</div>', re.S)
LINK_RE = re.compile(r'<a\b[^>]*href="(/announcement/detail/\d+\.html)"[^>]*>(.*?)</a>', re.S)
DATE_MMDD_RE = re.compile(r'<span class="date">\s*(\d{1,2})\.(\d{1,2})\s*</span>')
PLACE_RE = re.compile(r'<span class="place">([^<]*)</span>')
CLOSING_RE = re.compile(r'<span class="closing-date[^"]*">([^<]*)</span>')
CLOSE_YMD_RE = re.compile(r'(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})')

_LOG_FH = None
_LOCK_FH = None


def log(msg: str) -> None:
    global _LOG_FH
    line = "[%s] %s" % (datetime.now().strftime("%H:%M:%S"), msg)
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        if _LOG_FH is None:
            LOGS.mkdir(exist_ok=True)
            _LOG_FH = (LOGS / ("watch_%s.log" % datetime.now().strftime("%Y%m%d"))).open(
                "a", encoding="utf-8")
        _LOG_FH.write(line + "\n")
        _LOG_FH.flush()
    except Exception:
        pass


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


# ---------------- 轻量列表接口 ----------------
def column_id_of(src: dict):
    if src.get("column_id"):
        return int(src["column_id"])
    m = re.search(r"/column/(\d+)\.html", " ".join(src.get("urls") or []))
    return int(m.group(1)) if m else None


def fetch_feed(column_id: int, page: int = 1, timeout: int = 20) -> tuple[int, str, int]:
    """取栏目的最新公告列表（JSON 里的 list 是一段小 HTML）。"""
    req = urllib.request.Request(FEED % (column_id, page), headers={
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "gzip, deflate",
        "X-Requested-With": "XMLHttpRequest",
        "Referer": "https://www.gaoxiaojob.com/column/%s.html" % column_id,
    })
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        raw = r.read()
        if "gzip" in r.headers.get("Content-Encoding", ""):
            raw = gzip.decompress(raw)
        code = r.status
    payload = json.loads(raw.decode("utf-8", "replace"))
    data = payload.get("data") or {}
    return code, (data.get("list") or ""), int(data.get("total") or 0)


def _resolve_mmdd(mon: int, day: int, today: datetime) -> str:
    """列表日期只有 MM.DD，按当前年份补全；跨年（如 1 月看到 12.30）回退一年。"""
    try:
        cand = date(today.year, mon, day)
    except ValueError:
        return ""
    if cand > today.date() + timedelta(days=2):
        try:
            cand = date(today.year - 1, mon, day)
        except ValueError:
            return ""
    return cand.isoformat()


def parse_feed_list(html: str, today: datetime) -> list[dict]:
    out, seen = [], set()
    for m in BLOCK_RE.finditer(html or ""):
        blk = m.group(1)
        lm = LINK_RE.search(blk)
        if not lm:
            continue
        href = SITE_BASE + lm.group(1)
        tm = re.search(r'title="([^"]*)"', lm.group(0))
        inner = clean_title(strip_tags(lm.group(2)))
        attr = clean_title(strip_tags(tm.group(1))) if tm else ""
        title = attr if len(attr) >= len(inner) else inner
        if not (6 <= len(title) <= 90):
            continue
        key = norm_url(href)
        if key in seen:
            continue
        seen.add(key)
        dm = DATE_MMDD_RE.search(blk)
        pub = _resolve_mmdd(int(dm.group(1)), int(dm.group(2)), today) if dm else ""
        cm = CLOSING_RE.search(blk)
        closing = ""
        if cm:
            ym = CLOSE_YMD_RE.search(cm.group(1))
            if ym:
                closing = "%s-%02d-%02d" % (ym.group(1), int(ym.group(2)), int(ym.group(3)))
        pm = PLACE_RE.search(blk)
        out.append({
            "title": title, "url": href, "date": pub, "closing": closing,
            "place": clean_title(strip_tags(pm.group(1))) if pm else "",
            "offline": "offline-tag" in blk,
        })
    return out


# ---------------- 本地推送中心（SSE） ----------------
class Hub:
    def __init__(self):
        self.lock = threading.Lock()
        self.clients = []
        self.last_check = ""
        self.interval = 120
        self.sources = 0
        self.recent = []

    def subscribe(self):
        q = queue.Queue(maxsize=50)
        with self.lock:
            self.clients.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def publish(self, event: dict):
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait(event)
            except Exception:
                pass

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "ok": True, "lastCheck": self.last_check, "interval": self.interval,
                "sources": self.sources, "clients": len(self.clients),
                "recent": list(self.recent)[-20:],
            }


HUB = Hub()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        return

    def _send(self, code: int, body, ctype: str = "application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/live":
            self._sse()
        elif path == "/api/status":
            self._send(200, json.dumps(HUB.snapshot(), ensure_ascii=False))
        elif path in ("/", "/index.html", "/site/", "/site/index.html"):
            self._file(ROOT / "site" / "index.html")
        elif path.startswith("/site/"):
            target = (ROOT / path.lstrip("/")).resolve()
            if ROOT in target.parents and target.is_file():
                self._file(target)
            else:
                self._send(404, "not found", "text/plain; charset=utf-8")
        else:
            self._send(404, "not found", "text/plain; charset=utf-8")

    def _file(self, target: Path):
        if not target.exists() or not target.is_file():
            self._send(404, "not found", "text/plain; charset=utf-8")
            return
        ctype = ("text/html; charset=utf-8" if target.suffix.lower() in (".html", ".htm")
                 else "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)

    def _sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        q = HUB.subscribe()
        try:
            hello = {"type": "hello", "lastCheck": HUB.last_check, "interval": HUB.interval}
            self.wfile.write(("data: " + json.dumps(hello, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    ev = q.get(timeout=12)
                    chunk = "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
                except queue.Empty:
                    chunk = ": ping\n\n"
                self.wfile.write(chunk.encode("utf-8"))
                self.wfile.flush()
        except Exception:
            pass
        finally:
            HUB.unsubscribe(q)
            self.close_connection = True


class QuietServer(ThreadingHTTPServer):
    """浏览器关页 / 断线属正常现象，不往控制台打 traceback。"""
    daemon_threads = True

    def handle_error(self, request, client_address):
        return


# ---------------- 桌面提醒 / 重建 ----------------
def desktop_notify(title: str, body: str) -> None:
    def _q(s: str) -> str:
        return "'" + (s or "").replace("'", "''") + "'"

    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "Add-Type -AssemblyName System.Drawing;"
        "$n = New-Object System.Windows.Forms.NotifyIcon;"
        "$n.Icon = [System.Drawing.SystemIcons]::Information;"
        "$n.Visible = $true;"
        "$n.BalloonTipTitle = %s;"
        "$n.BalloonTipText = %s;"
        "$n.ShowBalloonTip(10000);"
        "Start-Sleep -Seconds 11;"
        "$n.Dispose()"
    ) % (_q(title), _q(body))
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")

    def _run():
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden",
                              "-EncodedCommand", enc], creationflags=flags)
        except Exception as e:  # noqa: BLE001
            log("桌面通知失败：%s" % str(e)[:80])

    threading.Thread(target=_run, daemon=True).start()


def child_env() -> dict:
    """子进程统一用 UTF-8，避免 pythonw 下继承 GBK 导致日志乱码。"""
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def rebuild_site() -> str:
    last = ""
    for script in ("build_site_data.py", "build_site.py"):
        p = subprocess.run([sys.executable, str(ROOT / "scripts" / script)], cwd=str(ROOT),
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=300, env=child_env())
        out = ((p.stdout or "") + (p.stderr or "")).strip()
        if p.returncode != 0:
            raise RuntimeError("%s 失败：%s" % (script, out[-200:]))
        lines = [ln for ln in out.splitlines() if ln.strip()]
        if lines:
            last = lines[-1]
    return last


def deploy_cloud() -> str:
    """用子进程跑 deploy_site.py：它失败时会 sys.exit，绝不能让监控进程跟着退出。"""
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "deploy_site.py")],
                       cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=900, env=child_env())
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    if p.returncode != 0:
        tail = [ln for ln in out.splitlines() if ln.strip()][-2:]
        raise RuntimeError("部署失败（退出码 %s）：%s" % (p.returncode, " / ".join(tail)[:200]))
    lines = [ln for ln in out.splitlines() if "访问地址" in ln or "上线成功" in ln]
    return lines[-1] if lines else out.splitlines()[-1]


# ---------------- 单实例锁 ----------------
def acquire_lock() -> None:
    global _LOCK_FH
    OUT.mkdir(parents=True, exist_ok=True)
    if not LOCK.exists() or LOCK.stat().st_size == 0:
        LOCK.write_text(" ", encoding="utf-8")
    fh = open(LOCK, "r+", encoding="utf-8")
    try:
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
    except Exception:
        fh.close()
        log("已有监控进程在运行（%s 被锁定），本进程退出" % LOCK.name)
        sys.exit(1)
    _LOCK_FH = fh


# ---------------- 一轮检查 ----------------
def run_cycle(args) -> tuple[list, list, int]:
    today = datetime.now()
    now_iso = today.isoformat(timespec="seconds")
    since = (today - timedelta(days=args.days)).strftime("%Y-%m-%d")

    live_doc = load_json(LIVE, {"updatedAt": "", "items": []})
    health_doc = load_json(HEALTH, {"updatedAt": "", "sources": []})
    state = load_json(STATE, {"updatedAt": "", "sources": {}})
    if "sources" not in state or not isinstance(state.get("sources"), dict):
        state["sources"] = {}

    live_items = {}
    for x in live_doc.get("items", []):
        k = norm_url(x.get("url", ""))
        if k:
            live_items[k] = x
    health_map = {h.get("id"): h for h in health_doc.get("sources", []) if h.get("id")}

    targets = [s for s in SITE_WATCH if not args.source or s["id"] == args.source]
    fresh, bootstrap, failures, touched = [], [], 0, False

    for s in targets:
        sid = s["id"]
        cid = column_id_of(s)
        if not cid:
            log("%-10s 跳过：没有 column_id" % sid)
            continue
        t0 = time.time()
        st = state["sources"].setdefault(sid, {"seen": {}, "fails": 0})
        if "seen" not in st:
            st["seen"] = {}
        first = not st.get("initialized")

        errors, codes = [], []
        entries_all = []
        try:
            page = 1
            while page <= 3:
                code, html, _total = fetch_feed(cid, page)
                codes.append(code)
                entries = parse_feed_list(html, today)
                if not entries:
                    break
                entries_all.extend(entries)
                unseen = sum(1 for e in entries if norm_url(e["url"]) not in st["seen"])
                if unseen < 8:
                    break
                page += 1
        except Exception as e:  # noqa: BLE001
            st["fails"] = int(st.get("fails", 0)) + 1
            failures += 1
            errors.append(str(e)[:80])
            health_map[sid] = {
                "id": sid, "name": s["name"], "tier": s["tier"], "unit": "",
                "mode": s.get("mode", "vet"), "urls": s["urls"], "note": s["note"],
                "status": "fail", "httpCodes": codes, "errors": errors[:5],
                "listTotal": 0, "kept": 0, "new": 0, "droppedIrrelevant": 0,
                "droppedOld": 0, "detailOk": 0, "detailFail": 0,
                "lastRun": now_iso, "elapsedMs": int((time.time() - t0) * 1000),
            }
            log("%-10s ERR  %s" % (sid, errors[0]))
            continue

        list_total = kept_total = dropped_irr = dropped_old = detail_ok = detail_fail = 0
        added_here = 0
        seen_keys = set()
        for e in entries_all:
            key = norm_url(e["url"])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            list_total += 1
            ok, why = keep_item(e["title"], s.get("mode", "vet"))
            if not ok:
                dropped_irr += 1
                if key not in st["seen"]:
                    st["seen"][key] = {"title": e["title"], "date": e.get("date", ""),
                                       "kept": False, "seenAt": now_iso}
                continue
            kept_total += 1
            if key in st["seen"] or key in live_items:
                # 已监控过，或已由 site_watch / 其他栏目入库：只刷新活跃时间，不重复抓取
                rec_seen = st["seen"].get(key) or {
                    "title": e["title"], "date": e.get("date", ""),
                    "kept": True, "seenAt": now_iso,
                }
                rec_seen["lastSeen"] = now_iso
                st["seen"][key] = rec_seen
                cur = live_items.get(key)
                if cur is not None:
                    cur["lastSeen"] = now_iso
                    cur["timesSeen"] = int(cur.get("timesSeen", 1)) + 1
                continue
            if args.no_detail:
                continue
            try:
                _, dhtml = http_get(e["url"])
                art = parse_article(dhtml, e["url"], e["title"])
                detail_ok += 1
                time.sleep(max(0.0, args.delay * 0.5))
            except Exception as ex:  # noqa: BLE001
                detail_fail += 1
                errors.append("%s: 正文 %s" % (e["url"], str(ex)[:50]))
                continue
            pub = art.get("date") or e.get("date") or ""
            if pub and pub < since:
                st["seen"][key] = {"title": art.get("title") or e["title"], "date": pub,
                                   "kept": False, "old": True, "seenAt": now_iso}
                dropped_old += 1
                continue
            title = art.get("title") or e["title"]
            deadline = sane_deadline(art.get("deadline") or e.get("closing") or "")
            live_items[key] = {
                "url": art.get("url") or e["url"], "title": title,
                "date": pub, "dateSource": "原文" if pub else "未知",
                "deadline": deadline,
                "sourceId": sid, "sourceName": s.get("source_name") or s["name"],
                "watchColumn": s.get("column", ""), "tier": s["tier"], "unit": "",
                "keepWhy": why, "content": art.get("content", ""),
                "contentLen": len(art.get("content", "")),
                "attachments": art.get("attachments", []),
                "firstSeen": now_iso, "lastSeen": now_iso, "timesSeen": 1,
            }
            st["seen"][key] = {"title": title, "date": pub, "kept": True, "seenAt": now_iso}
            added_here += 1
            touched = True
            rec = {"title": title, "url": live_items[key]["url"], "date": pub,
                   "deadline": deadline, "column": s.get("column", ""), "sourceId": sid,
                   "sourceName": s.get("source_name") or s["name"]}
            (bootstrap if first else fresh).append(rec)

        st["fails"] = 0
        st["lastCheck"] = now_iso
        st["initialized"] = True
        ok = not errors
        health_map[sid] = {
            "id": sid, "name": s["name"], "tier": s["tier"], "unit": "",
            "mode": s.get("mode", "vet"), "urls": s["urls"], "note": s["note"],
            "status": "ok" if ok else "fail", "httpCodes": codes, "errors": errors[:5],
            "listTotal": list_total, "kept": kept_total, "new": added_here,
            "droppedIrrelevant": dropped_irr, "droppedOld": dropped_old,
            "detailOk": detail_ok, "detailFail": detail_fail,
            "lastRun": now_iso, "elapsedMs": int((time.time() - t0) * 1000),
        }
        log("  %-10s %-4s 列表 %2d → 收录 %2d（新增 %2d%s） %5dms %s"
            % (sid, "OK" if ok else "ERR", list_total, kept_total, added_here,
               "，基线" if first and added_here else "", int((time.time() - t0) * 1000),
               ("错误: " + errors[0][:46]) if errors else ""))

    items = sorted(live_items.values(),
                   key=lambda x: (x.get("date") or "", x.get("firstSeen") or ""), reverse=True)
    LIVE.write_text(json.dumps({"updatedAt": now_iso, "count": len(items), "items": items},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    hs = sorted(health_map.values(), key=lambda h: (h.get("status") != "ok", h.get("id", "")))
    HEALTH.write_text(json.dumps({"updatedAt": now_iso, "sources": hs},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    state["updatedAt"] = now_iso
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    HUB.last_check = now_iso
    HUB.sources = len(targets)

    if touched:
        try:
            tail = rebuild_site()
            log("已重建站点：%s" % tail)
        except Exception as e:  # noqa: BLE001
            log("重建站点失败：%s" % str(e)[:160])

    if bootstrap:
        log("初始基线：静默入库 %d 条" % len(bootstrap))
        for x in bootstrap[:5]:
            log("    · [%s] %s" % (x["column"], x["title"][:54]))

    if fresh:
        inbox = load_json(INBOX, {"updatedAt": "", "items": []})
        rows = [dict(x, detectedAt=now_iso) for x in fresh] + list(inbox.get("items", []))
        INBOX.write_text(json.dumps({"updatedAt": now_iso, "count": len(rows[:200]),
                                     "items": rows[:200]}, ensure_ascii=False, indent=1),
                         encoding="utf-8")
        for x in fresh:
            log("新岗位：[%s] %s %s" % (x["column"], x["date"] or "日期未知", x["title"][:54]))
        if not args.no_notify:
            ttl = "高校人才网新岗位 %d 条" % len(fresh)
            body = "；".join(("[%s] " % x["column"] if x.get("column") else "") + x["title"][:28]
                            for x in fresh[:3])
            desktop_notify(ttl, body[:220])
        HUB.recent = fresh[:20]
        HUB.publish({"type": "new", "items": fresh, "at": now_iso})
        if args.deploy:
            try:
                log("开始重新部署云端 ...")
                info = deploy_cloud()
                log("已重新部署云端：%s" % info)
            except BaseException as e:  # noqa: BLE001  含 SystemExit/TimeoutExpired
                log("云端部署失败：%s" % str(e)[:160])

    return fresh, bootstrap, failures


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="高校人才网实时监控（常驻）")
    ap.add_argument("--interval", type=int, default=120, help="检查间隔秒数，默认 120")
    ap.add_argument("--once", action="store_true", help="只检查一轮后退出")
    ap.add_argument("--source", default="", help="只监控指定 sourceId")
    ap.add_argument("--days", type=int, default=400, help="只收最近 N 天的条目")
    ap.add_argument("--delay", type=float, default=0.8, help="抓详情间隔基数")
    ap.add_argument("--no-detail", action="store_true", help="不抓详情正文（仅调试）")
    ap.add_argument("--no-notify", action="store_true", help="不弹桌面气泡")
    ap.add_argument("--no-serve", action="store_true", help="不启动本地 HTTP 推送服务")
    ap.add_argument("--port", type=int, default=8765, help="本地推送服务端口，默认 8765")
    ap.add_argument("--deploy", action="store_true", help="有新岗位时同时重新部署云端")
    ap.add_argument("--open", action="store_true", help="启动后打开本地网站")
    args = ap.parse_args()

    if not args.once:
        acquire_lock()

    server = None
    if not args.no_serve:
        try:
            server = QuietServer(("127.0.0.1", args.port), Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            log("本地实时推送已启动：http://127.0.0.1:%d/" % args.port)
            if args.open:
                import webbrowser
                webbrowser.open("http://127.0.0.1:%d/" % args.port)
        except OSError as e:
            log("端口 %d 被占用：%s" % (args.port, e))
            if not args.once:
                sys.exit(1)

    HUB.interval = args.interval
    log("=" * 70)
    log("高校人才网实时监控：%d 个栏目，每 %d 秒检查一次%s"
        % (len([s for s in SITE_WATCH if not args.source or s["id"] == args.source]),
           args.interval, "（单轮）" if args.once else "（Ctrl+C 退出）"))
    log("=" * 70)

    try:
        while True:
            t0 = time.time()
            try:
                fresh, bootstrap, failures = run_cycle(args)
                log("检查完成：新增 %d 条%s，失败源 %d（%.1fs）"
                    % (len(fresh), ("，基线 %d 条" % len(bootstrap)) if bootstrap else "",
                       failures, time.time() - t0))
            except Exception as e:  # noqa: BLE001
                log("本轮异常：%s" % str(e)[:160])
            if args.once:
                break
            time.sleep(max(5, args.interval))
    except KeyboardInterrupt:
        log("收到退出信号，监控停止")
    finally:
        if server:
            server.shutdown()


if __name__ == "__main__":
    main()
