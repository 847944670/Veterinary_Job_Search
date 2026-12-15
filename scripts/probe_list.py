# -*- coding: utf-8 -*-
"""探测具体栏目页的列表解析效果。stdlib only。"""
import gzip, re, ssl, urllib.error, urllib.parse, urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE

COLS = [
    ("中国兽医协会-通知公告", "http://www.cvma.org.cn/6770/index.html"),
    ("科学人才网-高校招聘", "https://www.sciencehr.net/zpgg/list/1-0-0-0-0-0-0-0-1.html"),
    ("科学人才网-博士后", "https://www.sciencehr.net/zpgg/list/2-0-0-0-0-0-0-0-1.html"),
    ("科学人才网-科研院所", "https://www.sciencehr.net/zpgg/list/3-0-0-0-0-0-0-0-1.html"),
    ("华中农大-招聘信息", "https://rsc.hzau.edu.cn/xwzx/zpxx.htm"),
    ("西北农科大-招聘信息", "https://rsc.nwafu.edu.cn/rcgl/index.htm"),
    ("四川农大-人才招聘", "https://rsc.sicau.edu.cn/rczp.htm"),
    ("四川农大-博士后招聘", "https://rsc.sicau.edu.cn/bshgz/zpxx.htm"),
    ("山东农大-人才招聘", "http://rsc.sdau.edu.cn/394/list.htm"),
    ("山东农大-博士后招聘", "http://rsc.sdau.edu.cn/2024/list.htm"),
    ("农业农村部-人事司", "http://www.moa.gov.cn/govpublic/1/2/4/index.htm?id=4"),
]

DATE_RE = re.compile(r"(20\d{2})[-/年\.]?\s?(\d{1,2})[-/月\.]?\s?(\d{1,2})")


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


def strip(s):
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return re.sub(r"\s+", " ", s).strip()


for name, url in COLS:
    print("=" * 18, name, url)
    try:
        html = fetch(url)
    except Exception as e:
        print("  ERR", type(e).__name__, str(e)[:80])
        continue
    print("  len", len(html))
    # 用 <li> 或 <tr> 切块
    blocks = re.findall(r"<li[^>]*>(.*?)</li>", html, re.S | re.I)
    if len(blocks) < 5:
        blocks = re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I)
    n = 0
    for b in blocks:
        a = re.search(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", b, re.S | re.I)
        if not a:
            continue
        title = strip(a.group(2))
        if len(title) < 6:
            continue
        txt = strip(b)
        d = DATE_RE.search(txt)
        date = f"{d.group(1)}-{int(d.group(2)):02d}-{int(d.group(3)):02d}" if d else "-"
        u = urllib.parse.urljoin(url, a.group(1))
        print(f"  [{date}] {title[:46]:<48} {u[:90]}")
        n += 1
        if n >= 8:
            break
    if n == 0:
        print("  (no li/tr blocks parsed)")