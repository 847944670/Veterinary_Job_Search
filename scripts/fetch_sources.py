#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""高质量源直采：每天翻一遍白名单站点的招聘栏目，抓新公告。

与 collect.py（元宝搜索）的分工：
- collect.py  负责「广」：94 条关键词，全网捞，含经历/口碑
- 本脚本       负责「快」：11 个一手源，每天一次，发布时间是原站原文，不等搜索索引

产出：
- data/sources/<YYYYMMDD>/<sourceId>.json   当天原始解析结果（可回溯）
- data/site/live.json                       累积库（按 URL 去重，记 firstSeen / timesSeen）
- data/site/source_health.json              每个源的抓取健康度（失败也照实记录）

用法：
    python scripts/fetch_sources.py                 # 抓全部源，最近 400 天
    python scripts/fetch_sources.py --days 90       # 只要最近 90 天
    python scripts/fetch_sources.py --source hvri   # 只抓一个源
    python scripts/fetch_sources.py --no-detail     # 不抓正文（只列表，快）
"""
from __future__ import annotations

import argparse
import gzip
import html as htmllib
import json
import re
import ssl
import sys
import time
from urllib.parse import urljoin
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from sources import SOURCES, WECHAT_SOURCES  # noqa: E402

LIVE = ROOT / "data" / "site" / "live.json"
HEALTH = ROOT / "data" / "site" / "source_health.json"
SRC_DIR = ROOT / "data" / "sources"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

# 兽医相关：标题命中才收（综合高校 / 协会用）
VET_KW = ["兽医", "动物医学", "动物科学", "动物营养", "畜牧", "兽药", "预防兽医",
          "临床兽医", "基础兽医", "家禽", "宠物", "饲料", "水产", "动科", "动医",
          "动物疫病", "动物卫生", "畜禽", "生猪", "奶牛", "反刍", "生物安全",
          "动物遗传", "动物繁殖", "人兽共患", "小动物"]
# 招聘类：所有源都要求命中
RECRUIT_KW = ["招聘", "引进", "招收", "诚聘", "诚招", "人才", "博士后", "岗位",
              "聘用", "招录", "遴选", "聘期", "拟聘", "录用"]
# 全校性公告（可能含兽医岗），标题里没有具体学科时放行
SCHOOL_KW = ["公开招聘", "人才引进", "诚聘海内外", "高层次人才", "专任教师",
             "专业技术人员", "教学科研", "师资博士后", "博士后招聘"]
# 垃圾标题：采购/会议/获奖之类，一律丢
JUNK_KW = ["采购", "招标", "中标", "成交", "询价", "比选", "废标", "流标", "维修",
          "设备", "租赁", "废旧", "竞价", "拍卖", "培训班", "会议", "论坛", "研讨会",
          "征文", "征稿", "评审结果", "喜报", "获奖", "党日活动", "党课", "调研"]
# 生物医药口径：聚合站的「生物/医学/实验平台/科研机构」栏目里，标题多写成
# 「XX实验室 / XX医学科学院 / XX课题组」，不含兽医字样，但正是兽医博士的对口岗位
BIO_KW = ["兽医", "动物", "畜牧", "水产", "生物", "医学", "医科", "生命科学", "实验",
          "农业", "药学", "医药", "免疫", "细胞", "基因", "组学", "病原", "疾病"]
# bio 口径下要排除的行政/财务类岗位（栏目里混着学校行政招聘、军队招录）
BIO_JUNK = ["财务", "出纳", "会计", "审计", "行政", "人事", "辅导员", "编辑",
            "总监", "后勤", "基建", "保卫", "图书馆", "档案", "旅游", "附属中学",
            "附属小学", "幼儿园", "军官", "士官", "文职", "征兵"]
# 教辅/实验栏目里混着物理、工程类实验室，去掉泛词「实验」只认生物医学实体词
BIO_CORE = [k for k in BIO_KW if k != "实验"]

DATE_RE = re.compile(r"(20\d{2})\s*[-/年\.]\s*(\d{1,2})\s*[-/月\.]\s*(\d{1,2})")
URL_DATE_RE = re.compile(r"/(20\d{2})/(\d{2})(\d{2})/")


def log(msg: str) -> None:
    print(msg, flush=True)


def http_get(url: str, timeout: int = 25, retries: int = 2) -> tuple[int, str]:
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept-Encoding": "gzip, deflate",
                "Referer": "https://www.baidu.com/",
                "Connection": "keep-alive",
            })
            with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
                raw = r.read()
                enc = r.headers.get("Content-Encoding", "")
                if "gzip" in enc:
                    raw = gzip.decompress(raw)
                ctype = r.headers.get("Content-Type", "")
                code = r.status
            m = re.search(r"charset=([\w-]+)", ctype, re.I)
            text = ""
            for enc in [(m.group(1).lower() if m else None), "utf-8", "gb18030"]:
                if not enc:
                    continue
                try:
                    text = raw.decode(enc)
                    break
                except Exception:
                    continue
            if not text:
                text = raw.decode("utf-8", errors="ignore")
            return code, text
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise last  # type: ignore[misc]


def strip_tags(s: str) -> str:
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    for a, b in [("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"),
                 ("&quot;", '"'), ("&#39;", "'"), ("&ldquo;", "“"), ("&rdquo;", "”")]:
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def norm_url(u: str) -> str:
    u = (u or "").strip()
    if not u:
        return ""
    u = u.split("#")[0]
    u = re.sub(r"[?&](utm_[^=]+|spm|from|_t)=[^&]*", "", u)
    return u.rstrip("/")


def date_from(text: str, href: str) -> str:
    m = DATE_RE.search(text or "")
    if m:
        return "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
    m = URL_DATE_RE.search(href or "")
    if m:
        return "%s-%s-%s" % (m.group(1), m.group(2), m.group(3))
    return ""


def clean_title(t: str) -> str:
    """去掉标题尾部夹带的日期/括号，保留正文标题本身。"""
    t = re.sub(r"[\[\(【（]\s*20\d{2}[-/\.]\d{1,2}[-/\.]\d{1,2}\s*[\]\)】）]\s*$", "", t)
    t = re.sub(r"\s*20\d{2}[-/\.]\d{1,2}[-/\.]\d{1,2}\s*$", "", t)
    t = re.sub(r"\.{3,}$", "", t)
    return re.sub(r"\s+", " ", t).strip()


def extract_attachments(html: str, base_url: str) -> list[dict]:
    """抽取原文页底部的相关文档链接（岗位表 / 报名表 / 专业目录等）。"""
    out, seen = [], set()
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
        href, raw_txt = m.group(1), m.group(2)
        txt = strip_tags(raw_txt)
        low = href.lower()
        is_doc = bool(re.search(r'\.(?:docx?|xlsx?|pdf|zip|rar|7z|wps|et|ppt|pptx)(?:$|[?#])', low))
        is_lbl = any(k in txt for k in ["附件", "岗位表", "职位表", "报名表", "专业目录", "信息表", "登记表", "汇总表"])
        if not (is_doc or is_lbl):
            continue
        if href.startswith("javascript:") or href.startswith("#"):
            continue
        full = urljoin(base_url, href)
        if full in seen:
            continue
        seen.add(full)
        title = re.sub(r"\s+", " ", txt).strip()[:80] or "附件"
        ext = ""
        em = re.search(r'\.(docx?|xlsx?|pdf|zip|rar|7z|wps|et|ppt|pptx)(?:$|[?#])', low)
        if em:
            ext = em.group(1).upper()
        out.append({"title": title, "url": full, "ext": ext})
    return out[:20]


def parse_wechat_article(html: str, url: str) -> dict:
    """从 mp.weixin.qq.com 文章页解析标题、发布时间、正文与公众号昵称。"""

    def m1(pat: str, default: str = "") -> str:
        m = re.search(pat, html, re.S)
        return htmllib.unescape(m.group(1)).strip() if m else default

    nickname = m1(r'var nickname\s*=\s*htmlDecode\("(.*?)"\)')
    gh_id = m1(r'var user_name\s*=\s*"([^"]+)"')
    biz = m1(r'var biz\s*=\s*"([^"]+)"')
    title = m1(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"')
    if not title:
        title = m1(r"var msg_title = '(.*?)'")
    ct = m1(r'var ct\s*=\s*"(\d+)"')
    date = ""
    if ct:
        try:
            date = datetime.fromtimestamp(int(ct)).strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            date = ""
    body = ""
    i = html.find('id="js_content"')
    if i >= 0:
        gt = html.find(">", i)
        seg = html[gt + 1: gt + 200000]
        j = seg.find("<script")
        if j > 0:
            seg = seg[:j]
        body = strip_tags(seg)
    return {
        "title": clean_title(title),
        "url": url,
        "date": date,
        "content": body[:6000],
        "account": nickname,
        "user_name": gh_id,
        "biz": biz,
        "attachments": extract_attachments(html, url),
    }


def parse_list(html: str, page_url: str) -> list[dict]:
    """从列表页里抠出 (标题, 链接, 日期)。站点结构各异，用 li/tr 块 + 全文兜底。"""
    out, seen = [], set()
    blocks = re.findall(r"<li[^>]*>(.*?)</li>", html, re.S | re.I)
    if len(blocks) < 5:
        blocks = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I)
    for b in blocks:
        a = re.search(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", b, re.S | re.I)
        if not a:
            continue
        href = urllib.parse.urljoin(page_url, a.group(1))
        title = clean_title(strip_tags(a.group(2)))
        if len(title) < 6 or len(title) > 90:
            continue
        key = norm_url(href)
        if key in seen:
            continue
        seen.add(key)
        out.append({"title": title, "url": href, "date": date_from(strip_tags(b), href)})
    if not out:  # 兜底：全页 a 标签
        for href, t in re.findall(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", html, re.S | re.I):
            title = strip_tags(t)
            if len(title) < 8 or len(title) > 90:
                continue
            u = urllib.parse.urljoin(page_url, href)
            key = norm_url(u)
            if key in seen:
                continue
            seen.add(key)
            out.append({"title": title, "url": u, "date": date_from("", u)})
    return out


def keep_item(title: str, mode: str) -> tuple[bool, str]:
    """返回 (是否收录, 收录口径备注)。"""
    if any(k in title for k in JUNK_KW):
        return False, ""
    has_recruit = any(k in title for k in RECRUIT_KW)
    if not has_recruit:
        return False, ""
    if mode == "all":
        return True, "单位本体招聘"
    if any(k in title for k in VET_KW):
        return True, "命中兽医/动物关键词"
    if mode == "bio":
        if any(k in title for k in BIO_JUNK):
            return False, ""
        if any(k in title for k in BIO_KW):
            return True, "命中生物/医学/实验平台关键词"
        return False, ""
    if mode == "biolab":
        if any(k in title for k in BIO_JUNK):
            return False, ""
        if any(k in title for k in BIO_CORE):
            return True, "命中生物/医学关键词"
        return False, ""
    # 全校性公告：必须是高校/院所主体，排除中小学幼儿园（师范附中这类噪音）
    is_school = any(k in title for k in ("大学", "学院", "研究所", "研究院", "科学院"))
    is_mid = any(k in title for k in ("中学", "小学", "幼儿园", "附属中学", "附属小学"))
    if is_school and not is_mid and any(k in title for k in SCHOOL_KW):
        return True, "全校性公告（可能含兽医岗）"
    return False, ""


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=400, help="只收最近 N 天的条目（默认 400）")
    ap.add_argument("--source", default="", help="只抓指定 sourceId")
    ap.add_argument("--max-detail", type=int, default=12, help="每个源每轮最多抓多少条正文")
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
    all_sources = SOURCES + WECHAT_SOURCES
    valid_ids = {s["id"] for s in all_sources}
    health_map = {h["id"]: h for h in health.get("sources", []) if h.get("id") in valid_ids}

    targets = [s for s in all_sources if not args.source or s["id"] == args.source]
    log("=" * 78)
    log("直采白名单：%d 个源（含公众号 %d 个），窗口 最近 %d 天（%s 起）"
        % (len(targets), sum(1 for s in targets if s.get("tier") == "微信公众号"), args.days, since))
    log("=" * 78)

    # ---------- 微信公众号源：按配置的文章链接抓正文 ----------
    for s in [x for x in targets if x.get("tier") == "微信公众号"]:
        t0 = time.time()
        rows, errors, codes = [], [], []
        for page in s["urls"]:
            try:
                code, raw = http_get(page)
                codes.append(code)
                art = parse_wechat_article(raw, page)
                # 账号真实性核验：昵称 / 微信号 / biz 与配置逐项比对，不一致不采纳
                if s.get("account") and art["account"] != s["account"]:
                    errors.append("%s: 账号昵称不符（期望 %s，实际 %s）"
                                  % (page, s["account"], art["account"] or "空"))
                    continue
                if s.get("user_name") and art["user_name"] != s["user_name"]:
                    errors.append("%s: 微信号不符（期望 %s，实际 %s）"
                                  % (page, s["user_name"], art["user_name"] or "空"))
                    continue
                if s.get("biz") and art["biz"] != s["biz"]:
                    errors.append("%s: biz 不符（期望 %s，实际 %s）"
                                  % (page, s["biz"], art["biz"] or "空"))
                    continue
                if art["title"]:
                    art["accountVerified"] = True
                    rows.append(art)
                else:
                    errors.append("%s: 未解析到文章标题" % page)
                time.sleep(args.delay * 0.5)
            except Exception as e:  # noqa: BLE001
                errors.append("%s: %s" % (page, str(e)[:60]))
        kept, dropped_old, dropped_irr = [], 0, 0
        for r in rows:
            ok, why = keep_item(r["title"], s.get("mode", "all"))
            if not ok:
                dropped_irr += 1
                continue
            if r["date"] and r["date"] < since:
                dropped_old += 1
                continue
            r["keepWhy"] = why
            kept.append(r)
        new_count = 0
        for r in kept:
            k = norm_url(r["url"])
            cur = live_items.get(k)
            if cur is None:
                live_items[k] = {
                    "url": r["url"], "title": r["title"],
                    "date": r["date"], "dateSource": "原文" if r["date"] else "未知",
                    "sourceId": s["id"], "sourceName": s["name"], "tier": s["tier"],
                    "unit": s.get("unit") or "", "keepWhy": r["keepWhy"],
                    "accountVerified": bool(r.get("accountVerified")),
                    "accountId": r.get("user_name", ""), "biz": r.get("biz", ""),
                    "attachments": r.get("attachments", []),
                    "content": r["content"], "contentLen": len(r["content"]),
                    "firstSeen": now_iso, "lastSeen": now_iso, "timesSeen": 1,
                }
                new_count += 1
            else:
                cur["lastSeen"] = now_iso
                cur["timesSeen"] = int(cur.get("timesSeen", 1)) + 1
                if r["date"] and not cur.get("date"):
                    cur["date"] = r["date"]
                if r["content"] and r["content"] != cur.get("content"):
                    cur["content"] = r["content"]
                    cur["contentLen"] = len(r["content"])
                cur["accountVerified"] = bool(r.get("accountVerified"))
                cur["accountId"] = r.get("user_name", "")
                cur["biz"] = r.get("biz", "")
                if r.get("attachments") is not None:
                    cur["attachments"] = r.get("attachments")
        ok = not errors
        health_map[s["id"]] = {
            "id": s["id"], "name": s["name"], "tier": s["tier"], "unit": s.get("unit") or "",
            "mode": s.get("mode", "all"), "urls": s["urls"], "note": s["note"],
            "status": "ok" if ok else "fail", "httpCodes": codes, "errors": errors,
            "listTotal": len(rows), "kept": len(kept), "new": new_count,
            "droppedIrrelevant": dropped_irr, "droppedOld": dropped_old,
            "detailOk": len(kept), "detailFail": 0,
            "lastRun": now_iso, "elapsedMs": int((time.time() - t0) * 1000),
        }
        (out_dir / ("%s.json" % s["id"])).write_text(
            json.dumps({"source": s, "kept": kept, "errors": errors}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        log("  %-16s %-4s 文章 %2d → 收录 %2d（新增 %2d） %5dms %s"
            % (s["id"], "OK" if ok else "ERR", len(rows), len(kept), new_count,
               int((time.time() - t0) * 1000), ("错误: " + errors[0][:50]) if errors else ""))

    for s in [x for x in targets if x.get("tier") != "微信公众号"]:
        t0 = time.time()
        rows, errors, codes = [], [], []
        for page in s["urls"]:
            try:
                code, html = http_get(page)
                codes.append(code)
                parsed = parse_list(html, page)
                rows.extend(parsed)
            except Exception as e:  # noqa: BLE001
                errors.append("%s: %s" % (page, str(e)[:60]))
        # 同一 URL 去重
        uniq, seen = [], set()
        for r in rows:
            k = norm_url(r["url"])
            if k in seen:
                continue
            seen.add(k)
            uniq.append(r)

        kept, dropped_old, dropped_irr = [], 0, 0
        for r in uniq:
            ok, why = keep_item(r["title"], s["mode"])
            if not ok:
                dropped_irr += 1
                continue
            if r["date"] and r["date"] < since:
                dropped_old += 1
                continue
            r["keepWhy"] = why
            kept.append(r)

        # 追加进累积库
        new_count = 0
        for r in kept:
            k = norm_url(r["url"])
            cur = live_items.get(k)
            if cur is None:
                live_items[k] = {
                    "url": r["url"], "title": r["title"],
                    "date": r["date"], "dateSource": "原文" if r["date"] else "未知",
                    "sourceId": s["id"], "sourceName": s["name"], "tier": s["tier"],
                    "unit": s["unit"], "keepWhy": r["keepWhy"],
                    "content": "", "contentLen": 0,
                    "firstSeen": now_iso, "lastSeen": now_iso, "timesSeen": 1,
                }
                new_count += 1
            else:
                cur["lastSeen"] = now_iso
                cur["timesSeen"] = int(cur.get("timesSeen", 1)) + 1
                if r["date"] and not cur.get("date"):
                    cur["date"] = r["date"]

        # 抓正文（只抓还没正文的，每源上限）
        detail_ok, detail_fail = 0, 0
        if not args.no_detail:
            todo = [live_items[norm_url(r["url"])] for r in kept
                    if (not (live_items[norm_url(r["url"])].get("contentLen") or 0) >= 200)
                    or ("attachments" not in live_items[norm_url(r["url"])])]
            for it in todo[: args.max_detail]:
                try:
                    code, html = http_get(it["url"])
                    it["attachments"] = extract_attachments(html, it["url"])
                    body = strip_tags(html)
                    # 掐掉页头页尾噪音：从标题第一次出现处开始
                    pos = body.find(it["title"][:18]) if it["title"] else -1
                    if pos > 0:
                        body = body[pos:]
                    it["content"] = body[:6000]
                    it["contentLen"] = len(it["content"])
                    detail_ok += 1
                    time.sleep(args.delay * 0.5)
                except Exception as e:  # noqa: BLE001
                    detail_fail += 1
                    it["detailError"] = str(e)[:80]

        ok = not errors
        health_map[s["id"]] = {
            "id": s["id"], "name": s["name"], "tier": s["tier"], "unit": s["unit"],
            "mode": s["mode"], "urls": s["urls"], "note": s["note"],
            "status": "ok" if ok else "fail",
            "httpCodes": codes, "errors": errors,
            "listTotal": len(uniq), "kept": len(kept), "new": new_count,
            "droppedIrrelevant": dropped_irr, "droppedOld": dropped_old,
            "detailOk": detail_ok, "detailFail": detail_fail,
            "lastRun": now_iso, "elapsedMs": int((time.time() - t0) * 1000),
        }
        (out_dir / ("%s.json" % s["id"])).write_text(
            json.dumps({"source": s, "kept": kept, "errors": errors}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        log("  %-8s %-4s 列表 %3d → 收录 %2d（新增 %2d，正文 %2d） %5dms %s"
            % (s["id"], "OK" if ok else "ERR", len(uniq), len(kept), new_count,
               detail_ok, int((time.time() - t0) * 1000),
               ("错误: " + errors[0][:50]) if errors else ""))

    items = sorted(live_items.values(), key=lambda x: (x.get("date") or "", x.get("firstSeen") or ""),
                   reverse=True)
    LIVE.write_text(json.dumps({"updatedAt": now_iso, "count": len(items), "items": items},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    hs = sorted(health_map.values(), key=lambda h: (h["status"] != "ok", h["id"]))
    HEALTH.write_text(json.dumps({"updatedAt": now_iso, "sources": hs},
                                 ensure_ascii=False, indent=2), encoding="utf-8")

    ok_n = sum(1 for h in hs if h["status"] == "ok")
    new_today = sum(1 for x in items if (x.get("firstSeen") or "")[:10] == today.strftime("%Y-%m-%d"))
    log("-" * 78)
    log("完成：%d/%d 源正常，累积 %d 条，今日新增 %d 条" % (ok_n, len(hs), len(items), new_today))
    log("产出：%s / %s" % (LIVE.relative_to(ROOT), HEALTH.relative_to(ROOT)))


if __name__ == "__main__":
    main()