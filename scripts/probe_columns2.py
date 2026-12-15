# -*- coding: utf-8 -*-
"""第三批：定位研究所/高校的具体栏目页。"""
import gzip, re, ssl, urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

SITES = [
    ("哈兽研", "http://www.hvri.ac.cn/"),
    ("上兽研", "http://www.shvri.ac.cn/"),
    ("动卫中心", "http://www.cahec.cn/"),
    ("兽药监察所", "http://www.ivdc.org.cn/"),
    ("华南农大人事处", "https://hr.scau.edu.cn/"),
    ("吉大人事处", "https://rsgl.jlu.edu.cn/"),
]
KW = ("通知公告", "招聘", "人才", "公告", "公示", "引进", "博士后", "岗位")


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "text/html,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9", "Accept-Encoding": "gzip",
        "Referer": "https://www.baidu.com/"})
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        raw = r.read()
        if "gzip" in r.headers.get("Content-Encoding", ""):
            raw = gzip.decompress(raw)
        ctype = r.headers.get("Content-Type", "")
    m = re.search(r"charset=([\w-]+)", ctype, re.I)
    for enc in [(m.group(1).lower() if m else None), "utf-8", "gb18030"]:
        if not enc:
            continue
        try:
            return raw.decode(enc, errors="ignore")
        except Exception:
            pass
    return raw.decode("utf-8", errors="ignore")


def strip(s):
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s.replace("&nbsp;", " ")).strip()


for name, home in SITES:
    print("=" * 16, name, home)
    try:
        h = fetch(home)
    except Exception as e:
        print("  ERR", type(e).__name__, str(e)[:60])
        continue
    seen = set()
    for href, t in re.findall(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", h, re.S | re.I):
        t = strip(t)
        if not t or len(t) > 20:
            continue
        if not any(k in t for k in KW):
            continue
        if href in seen:
            continue
        seen.add(href)
        print(f"  {t:<22} -> {href[:80]}")
        if len(seen) >= 12:
            break