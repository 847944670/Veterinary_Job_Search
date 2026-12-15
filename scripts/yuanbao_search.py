#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""腾讯云「元宝搜索」(wsa / SearchPro) 最小客户端 + 接入探针

文档: https://cloud.tencent.com/document/product/1806/121811

示例:
    python scripts/yuanbao_search.py --minimal
    python scripts/yuanbao_search.py --query "兽医博士 就业" --cnt 20 --need-content
    python scripts/yuanbao_search.py --query "兽医博士" --extra '{"Site":"mp.weixin.qq.com"}'
    python scripts/yuanbao_search.py --probe
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
PROBE_DIR = ROOT / "data" / "probe"

HOST = "wsa.tencentcloudapi.com"
SERVICE = "wsa"
ACTION = "SearchPro"
VERSION = "2025-05-08"
ALGORITHM = "TC3-HMAC-SHA256"


# ---------------------------------------------------------------- 基础设施

def load_env() -> None:
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def sign_headers(payload_str: str) -> dict:
    secret_id = os.environ.get("TENCENT_SECRET_ID", "").strip()
    secret_key = os.environ.get("TENCENT_SECRET_KEY", "").strip()
    if not secret_id or not secret_key:
        sys.exit("缺少 TENCENT_SECRET_ID / TENCENT_SECRET_KEY，请写入项目根目录 .env")

    ts = int(time.time())
    date = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    ct = "application/json; charset=utf-8"

    canonical_headers = "content-type:%s\nhost:%s\nx-tc-action:%s\n" % (ct, HOST, ACTION.lower())
    signed_headers = "content-type;host;x-tc-action"
    hashed_payload = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()
    canonical_request = (
        "POST\n/\n\n" + canonical_headers + "\n" + signed_headers + "\n" + hashed_payload
    )

    scope = "%s/%s/tc3_request" % (date, SERVICE)
    string_to_sign = "%s\n%d\n%s\n%s" % (
        ALGORITHM,
        ts,
        scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    )

    k_date = _hmac(("TC3" + secret_key).encode("utf-8"), date)
    k_service = _hmac(k_date, SERVICE)
    k_signing = _hmac(k_service, "tc3_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    return {
        "Authorization": "%s Credential=%s/%s, SignedHeaders=%s, Signature=%s"
        % (ALGORITHM, secret_id, scope, signed_headers, signature),
        "Content-Type": ct,
        "Host": HOST,
        "X-TC-Action": ACTION,
        "X-TC-Timestamp": str(ts),
        "X-TC-Version": VERSION,
    }


def call(payload: dict, timeout: int = 60) -> dict:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    req = urllib.request.Request(
        "https://%s" % HOST,
        data=body.encode("utf-8"),
        headers=sign_headers(body),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")
        raise SystemExit("HTTP %s: %s" % (e.code, text[:900]))
    except urllib.error.URLError as e:
        raise SystemExit("网络不可达: %s" % e)


def parse(response: dict):
    r = response.get("Response", {}) or {}
    if "Error" in r:
        err = r["Error"] or {}
        raise SystemExit("接口报错 %s: %s" % (err.get("Code"), err.get("Message")))
    pages = []
    for item in r.get("Pages") or []:
        if isinstance(item, str):
            try:
                pages.append(json.loads(item))
            except json.JSONDecodeError:
                pages.append({"title": "(JSON 解析失败)", "raw": item})
        else:
            pages.append(item)
    return r, pages


def norm_url(u: str) -> str:
    return re.sub(r"[?#].*$", "", (u or "").strip()).rstrip("/").lower()


def summarize(label: str, payload: dict, r: dict, pages: list) -> dict:
    urls = [p.get("url", "") for p in pages]
    wx = [u for u in urls if "mp.weixin.qq.com" in u]
    contents = [p.get("content") or "" for p in pages]
    passages = [p.get("passage") or "" for p in pages]
    clens = [len(c) for c in contents]
    plens = [len(p) for p in passages]
    dates = sorted(d for d in (p.get("date") for p in pages) if d)
    uniq = {norm_url(u) for u in urls if u}
    return {
        "label": label,
        "ok": True,
        "params": payload,
        "query": r.get("Query") or payload.get("Query"),
        "version": r.get("Version"),
        "n": len(pages),
        "wx_count": len(wx),
        "wx_urls": wx[:5],
        "dup": max(0, len(pages) - len(uniq)),
        "content_avg": int(sum(clens) / len(clens)) if clens else 0,
        "content_max": max(clens) if clens else 0,
        "passage_avg": int(sum(plens) / len(plens)) if plens else 0,
        "date_min": dates[0] if dates else "",
        "date_max": dates[-1] if dates else "",
        "msg": r.get("Msg") or "",
        "titles": [p.get("title", "")[:60] for p in pages[:5]],
    }


def save_raw(label: str, payload: dict, resp: dict) -> Path:
    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "_", label)[:40] or "call"
    path = PROBE_DIR / ("%s_%s.json" % (datetime.now().strftime("%m%d_%H%M%S"), slug))
    path.write_text(
        json.dumps({"payload": payload, "response": resp}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path


def run_one(label: str, payload: dict, show: bool = True):
    t0 = time.time()
    try:
        resp = call(payload)
        r, pages = parse(resp)
    except SystemExit as e:
        print("[FAIL] %s  ->  %s" % (label, e))
        return {"label": label, "ok": False, "error": str(e), "params": payload}, []
    s = summarize(label, payload, r, pages)
    s["elapsed"] = round(time.time() - t0, 2)
    path = save_raw(label, payload, resp)
    if show:
        print("\n[OK] %s  (%.2fs, 版本 %s, 共 %d 条, 公众号 %d 条, 正文均值 %d 字, 重复 %d)" % (
            label, s["elapsed"], s["version"], s["n"], s["wx_count"], s["content_avg"], s["dup"]))
        if s["date_min"] or s["date_max"]:
            print("     时间范围 %s ~ %s" % (s["date_min"], s["date_max"]))
        for p in pages[:5]:
            print("     - [%s] %s | %s | 正文 %d 字" % (
                (p.get("site") or "?")[:12], (p.get("title") or "")[:40],
                (p.get("date") or "")[:10], len(p.get("content") or "")))
        print("     原始响应: %s" % path.relative_to(ROOT))
    return s, pages


# ---------------------------------------------------------------- 探针
QUERY_SET = [
    "兽医博士 就业",
    "兽医博士 薪资 待遇",
    "兽医 博士 人才引进 安家费",
    "执业兽医 博士 招聘",
    "兽医学 博士 秋招",
]

SITE_TESTS = [
    ("site_mp_weixin", {"Query": "兽医博士 就业", "Site": "mp.weixin.qq.com", "Cnt": 10}),
    ("site_weixin", {"Query": "兽医博士", "Site": "weixin.qq.com", "Cnt": 10}),
]

PARAM_TESTS = [
    ("p_needcontent", {"Query": "兽医博士 就业", "Cnt": 10, "NeedContent": True}),
    ("p_switch_fresh", {"Query": "兽医博士 就业", "Cnt": 10, "Switch": "open_summary", "Freshness": "y2"}),
    ("p_mode2", {"Query": "兽医博士 就业", "Cnt": 10, "Mode": 2}),
    ("p_cnt50", {"Query": "兽医博士 就业", "Cnt": 50}),
    ("p_industry_acad", {"Query": "兽医博士", "Cnt": 10, "Industry": "acad"}),
]


def do_probe() -> None:
    report = []
    print("=" * 74)
    print("元宝搜索 SearchPro 接入探针")
    print("=" * 74)

    print("\n--- 0. 连通性 / 鉴权 ---")
    s, _ = run_one("minimal", {"Query": "兽医博士 就业", "Cnt": 10})
    report.append(s)
    if not s.get("ok"):
        print("\n连不通，后面的测试没有意义，先解决鉴权或网络。")
        return

    print("\n--- 1. 关键词覆盖 ---")
    for q in QUERY_SET:
        s, _ = run_one("q_%s" % q[:12], {"Query": q, "Cnt": 10})
        report.append(s)
        time.sleep(1)

    print("\n--- 2. 公众号定向（关键）---")
    for label, payload in SITE_TESTS:
        s, _ = run_one(label, payload)
        report.append(s)
        time.sleep(1)

    print("\n--- 3. 参数可用性 ---")
    for label, payload in PARAM_TESTS:
        s, _ = run_one(label, payload)
        report.append(s)
        time.sleep(1)

    PROBE_DIR.mkdir(parents=True, exist_ok=True)
    out = PROBE_DIR / "probe_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    ok = [x for x in report if x.get("ok")]
    wx_total = sum(x.get("wx_count", 0) for x in ok)
    print("\n" + "=" * 74)
    print("汇总: %d/%d 次调用成功，命中公众号链接 %d 条，报告: %s"
          % (len(ok), len(report), wx_total, out.relative_to(ROOT)))
    fails = [x for x in report if not x.get("ok")]
    if fails:
        print("失败项:")
        for f in fails:
            print("  - %s: %s" % (f["label"], f.get("error", "")[:120]))


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_env()

    ap = argparse.ArgumentParser()
    ap.add_argument("--query")
    ap.add_argument("--cnt", type=int, default=10)
    ap.add_argument("--freshness")
    ap.add_argument("--need-content", action="store_true")
    ap.add_argument("--extra", help="额外参数 JSON，如 {\"Site\":\"mp.weixin.qq.com\"}")
    ap.add_argument("--minimal", action="store_true")
    ap.add_argument("--probe", action="store_true")
    args = ap.parse_args()

    if args.probe:
        do_probe()
        return

    payload = {"Query": args.query or "兽医博士 就业", "Cnt": args.cnt}
    if args.freshness:
        payload["Freshness"] = args.freshness
    if args.need_content:
        payload["NeedContent"] = True
    if args.extra:
        payload.update(json.loads(args.extra))
    run_one("manual", payload)


if __name__ == "__main__":
    main()
