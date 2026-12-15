# -*- coding: utf-8 -*-
"""探测候选高质量源是否可直采（stdlib only）。"""
import ssl, sys, time, urllib.request, urllib.error, gzip, io

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CANDIDATES = [
    ("中国农业科学院-人才招聘", "https://www.caas.cn/rc/rczp/index.html"),
    ("中国农科院人事局", "https://rsc.caas.cn/"),
    ("兰州兽医研究所", "http://www.lvri.cas.cn/"),
    ("中国兽医协会", "http://www.cvma.org.cn/"),
    ("农业农村部-公告", "http://www.moa.gov.cn/govpublic/"),
    ("中国动物疫病预防控制中心", "http://www.cadc.net.cn/"),
    ("高校人才网", "https://www.gaoxiaojob.com/"),
    ("科学人才网", "https://www.sciencehr.cn/"),
    ("中国农业大学人事处", "http://rsc.cau.edu.cn/"),
    ("南京农业大学人事处", "https://rsc.njau.edu.cn/"),
    ("华中农业大学人事处", "http://rsc.hzau.edu.cn/"),
    ("华南农业大学人事处", "https://rsc.scau.edu.cn/"),
    ("西北农林科技大学人事处", "https://rsc.nwafu.edu.cn/"),
    ("扬州大学人事处", "https://rsc.yzu.edu.cn/"),
    ("吉林大学动物医学学院", "https://dwyx.jlu.edu.cn/"),
    ("浙江大学动物科学学院", "http://www.cas.zju.edu.cn/"),
    ("四川农业大学人事处", "https://rsc.sicau.edu.cn/"),
    ("山东农业大学人事处", "http://rsc.sdau.edu.cn/"),
    ("河南农业大学人事处", "https://rsc.henau.edu.cn/"),
    ("中国畜牧兽医学会", "http://www.cav.org.cn/"),
    ("勃林格殷格翰中国", "https://www.boehringer-ingelheim.cn/"),
    ("中牧股份", "http://www.cahic.com/"),
    ("普莱柯", "http://www.pulike.com.cn/"),
    ("温氏股份招聘", "https://job.wens.com.cn/"),
    ("牧原招聘", "https://job.muyuanfoods.com/"),
]

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "gzip, deflate",
    })
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        raw = r.read()
        enc = r.headers.get("Content-Encoding", "")
        if "gzip" in enc:
            raw = gzip.decompress(raw)
        return r.status, r.headers.get("Content-Type", ""), raw


def decode(raw, ctype):
    m = None
    import re
    m = re.search(r"charset=([\w-]+)", ctype or "", re.I)
    enc = m.group(1).lower() if m else None
    for e in [enc, "utf-8", "gb18030"]:
        if not e:
            continue
        try:
            return raw.decode(e, errors="ignore")
        except Exception:
            continue
    return raw.decode("utf-8", errors="ignore")


for name, url in CANDIDATES:
    t0 = time.time()
    try:
        st, ctype, raw = fetch(url)
        html = decode(raw, ctype)
        import re
        links = re.findall(r"<a[^>]+href=\"([^\"]+)\"[^>]*>(.*?)</a>", html, re.S | re.I)
        dates = len(re.findall(r"20\d{2}[-/年\.]\s?\d{1,2}[-/月\.]\s?\d{1,2}", html))
        print(f"OK   {st} {len(raw)//1024:>5}KB links={len(links):>4} dates={dates:>4} {int((time.time()-t0)*1000):>5}ms  {name}  {url}")
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}  {name}  {url}")
    except Exception as e:
        print(f"ERR  {type(e).__name__}:{str(e)[:60]}  {name}  {url}")