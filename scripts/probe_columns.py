# -*- coding: utf-8 -*-
"""从站点首页发现「招聘/人才/公告」栏目链接。stdlib only。"""
import gzip, re, ssl, sys, urllib.error, urllib.parse, urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

SITES = {
    "中国兽医协会": "http://www.cvma.org.cn/",
    "科学人才网": "https://www.sciencehr.cn/",
    "中国农大人事处": "http://rsc.cau.edu.cn/",
    "华中农大人事处": "http://rsc.hzau.edu.cn/",
    "西北农科大人事处": "https://rsc.nwafu.edu.cn/",
    "吉大动物医学学院": "https://dwyx.jlu.edu.cn/",
    "四川农大人事处": "https://rsc.sicau.edu.cn/",
    "山东农大人事处": "http://rsc.sdau.edu.cn/",
    "中国畜牧兽医学会": "http://www.cav.org.cn/",
    "农业农村部": "http://www.moa.gov.cn/govpublic/",
}

KW = ("招聘", "人才", "公告", "通知", "引进", "人事", "岗位", "师资", "博士后")


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "text/html,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9", "Accept-Encoding": "gzip",
    })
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


for name, home in SITES.items():
    print("=" * 20, name, home)
    try:
        html = fetch(home)
    except Exception as e:
        print("  ERR", type(e).__name__, str(e)[:70])
        continue
    seen = set()
    for href, text in re.findall(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", html, re.S | re.I):
        t = re.sub(r"<[^>]+>", "", text)
        t = re.sub(r"\s+", " ", t).strip()
        if not t or len(t) > 24:
            continue
        if not any(k in t for k in KW):
            continue
        u = urllib.parse.urljoin(home, href)
        if u in seen:
            continue
        seen.add(u)
        print(f"  {t}  ->  {u}")
        if len(seen) > 14:
            break