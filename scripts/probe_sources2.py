# -*- coding: utf-8 -*-
"""第二批候选源探测：研究所/高校人事处。stdlib only。"""
import gzip, re, ssl, urllib.error, urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

C = [
    ("哈兽研", "http://www.hvri.ac.cn/"),
    ("兰兽研", "http://www.lvri.ac.cn/"),
    ("上兽研", "http://www.shvri.ac.cn/"),
    ("中国兽医药品监察所", "http://www.ivdc.org.cn/"),
    ("中国动物卫生与流行病学中心", "http://www.cahec.cn/"),
    ("中国农科院-人才", "https://www.caas.cn/rc/rczp/index.html"),
    ("南京农大人事处", "https://renshi.njau.edu.cn/"),
    ("华南农大人事处", "https://hr.scau.edu.cn/"),
    ("吉林大学人事处", "https://rsgl.jlu.edu.cn/"),
    ("浙大动科院", "http://www.cas.zju.edu.cn/cas/index.html"),
    ("河南农大人事处", "https://rsc.henau.edu.cn/index.htm"),
    ("高校人才网-带Referer", "https://www.gaoxiaojob.com/"),
    ("扬州大学人事处", "http://rsc.yzu.edu.cn/"),
    ("东北农大", "https://www.neau.edu.cn/"),
    ("中国农大新闻-招聘", "https://news.cau.edu.cn/"),
]


def fetch(url, timeout=20, referer="https://www.baidu.com/"):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "gzip, deflate",
        "Referer": referer,
        "Upgrade-Insecure-Requests": "1",
        "Connection": "keep-alive",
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


for name, url in C:
    try:
        h = fetch(url)
        links = re.findall(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", h, re.S | re.I)
        hits = []
        for href, t in links:
            t = re.sub(r"<[^>]+>", " ", t)
            t = re.sub(r"\s+", " ", t).strip()
            if any(k in t for k in ("招聘", "人才招聘", "引进", "博士后")) and 6 <= len(t) <= 30:
                hits.append((t, href))
        print(f"OK  {len(h)//1024:>4}KB links={len(links):>4} kw={len(hits):>3}  {name}  {url}")
        for t, href in hits[:4]:
            print(f"      {t} -> {href[:80]}")
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}  {name}  {url}")
    except Exception as e:
        print(f"ERR {type(e).__name__}:{str(e)[:50]}  {name}  {url}")