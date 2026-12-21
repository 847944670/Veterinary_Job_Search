#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把采集到的原始响应加工成网站前端可用的 data.json。

设计原则：**每个数字都能回到原文**。
- 每条记录保留 url / site / date / query_id / query / priority，可直接核验
- 薪资只从正文原文中正则提取，并附「证据句」（原文逐字），不做换算推算
- 简介优先用结构化字段拼装，拼不出来才退回正文首句，并用 briefType 标注来源
- 单位名单独抽取，便于按单位聚合而不只是按站点聚合
- 输出「关键词台账」「数据质量闸门」，让覆盖面和缺口都可见

产出：data/site/data.json
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from sources import BLOCKED  # noqa: E402
from geo import PROV_CITIES, CITY2PROV, PROV_ALIAS, FOCUS_CITIES  # noqa: E402
import agent_review  # noqa: E402
import qualification  # noqa: E402

BATCH = "20261215"
SRC = ROOT / "data" / "raw" / BATCH / "collected.json"
STATS = ROOT / "data" / "raw" / BATCH / "stats.json"
OUT = ROOT / "data" / "site"
OUT.mkdir(parents=True, exist_ok=True)
LIVE = OUT / "live.json"
HEALTH = OUT / "source_health.json"
DAILY_DIR = ROOT / "data" / "daily"

# 在招时间窗口：今年（2026）起，到明年 6 月（2027-06-30）止
WINDOW_FROM = "2026-01-01"
WINDOW_TO = "2027-06-30"
TODAY = "2026-12-15"


def norm_date(d: str) -> str:
    """把 2026/03/27、2026-3-7、2026年3月 之类统一成 YYYY-MM-DD，解析不了返回空串。"""
    m = re.match(r"(\d{4})\s*[-/年.]\s*(\d{1,2})(?:\s*[-/月.]\s*(\d{1,2}))?", (d or "").strip())
    if not m:
        return ""
    return "%s-%s-%s" % (m.group(1), m.group(2).zfill(2), (m.group(3) or "01").zfill(2))


def window_state(nd: str) -> str:
    if not nd:
        return "unknown"
    if nd < WINDOW_FROM:
        return "expired"
    if nd > WINDOW_TO:
        return "future"
    return "in"


def _u(u: str) -> str:
    """URL 归一，用于「搜索条目」和「直采条目」对齐去重。"""
    u = (u or "").strip().split("#")[0]
    return u.rstrip("/").lower()


# ---------------- 地域识别（省 / 市） ----------------
# 已知单位 → 城市：高校、院所、企业主体，比在正文里瞎扫准得多
UNIT_CITY = {
    # 北京
    "中国农业大学": "北京", "中国农业科学院": "北京", "中国兽医药品监察所": "北京",
    "中国兽医协会": "北京", "中国畜牧兽医学会": "北京", "中牧": "北京", "中国动物疫病预防控制中心": "北京",
    "北京大学": "北京", "清华大学": "北京", "中国科学院": "北京", "北京农学院": "北京",
    # 上海
    "上海兽医研究所": "上海", "勃林格殷格翰": "上海", "硕腾": "上海", "复旦大学": "上海",
    "上海交通大学": "上海", "中国科学院上海": "上海",
    # 广东
    "华南农业大学": "广州", "中山大学": "广州", "广东工业大学": "广州", "仲恺农业工程学院": "广州",
    "广东省农业科学院": "广州", "华南理工大学": "广州", "广州医科大学": "广州", "暨南大学": "广州",
    "广东海洋大学": "湛江", "佛山科学技术学院": "佛山", "深圳大学": "深圳", "南方科技大学": "深圳",
    "深圳市": "深圳", "温氏": "云浮", "海大集团": "广州",
    # 黑龙江 / 吉林 / 辽宁
    "哈尔滨兽医研究所": "哈尔滨", "东北农业大学": "哈尔滨", "黑龙江八一农垦大学": "大庆",
    "吉林大学": "长春", "吉林农业大学": "长春", "延边大学": "延边",
    "沈阳农业大学": "沈阳", "大连海洋大学": "大连",
    # 华中
    "华中农业大学": "武汉", "武汉大学": "武汉", "湖北省农业科学院": "武汉",
    "河南农业大学": "郑州", "河南科技大学": "洛阳", "河南省农业科学院": "郑州",
    "湖南农业大学": "长沙", "中南大学": "长沙",
    "江西农业大学": "南昌", "双胞胎": "南昌",
    # 华东
    "南京农业大学": "南京", "扬州大学": "扬州", "江苏大学": "镇江", "江苏省农业科学院": "南京",
    "浙江大学": "杭州", "浙江农林大学": "杭州", "浙江海洋大学": "舟山", "普莱柯": "洛阳",
    "山东农业大学": "泰安", "山东大学": "济南", "青岛农业大学": "青岛", "中国动物卫生与流行病学中心": "青岛",
    "安徽农业大学": "合肥", "福建农林大学": "福州", "厦门大学": "厦门",
    # 西南 / 西北
    "西北农林科技大学": "咸阳", "四川农业大学": "雅安", "四川大学": "成都", "西南民族大学": "成都",
    "德康": "成都", "新希望": "成都", "牧原": "南阳", "云南农业大学": "昆明", "贵州大学": "贵阳",
    "甘肃农业大学": "兰州", "兰州兽医研究所": "兰州", "兰州大学": "兰州",
    "青海大学": "西宁", "宁夏大学": "银川", "新疆农业大学": "乌鲁木齐", "石河子大学": "石河子",
    "内蒙古农业大学": "呼和浩特", "山西农业大学": "晋中", "河北农业大学": "保定", "天津农学院": "天津",
}

# 地名误判护栏：这些词里含城市名但不是地名
GEO_FALSE = ["大理石", "大同小异", "长治久安", "三明治", "中山装", "通化街", "白城子"]
GEO_FIELD_RE = re.compile(
    r"(?:工作地点|工作城市|工作地|入职地点|工作地址|单位地址|通讯地址|所在地|岗位所在地|"
    r"工作单位所在地|地址)\s*[:：]?\s*([\u4e00-\u9fa5、，,/／\s]{2,40})")
GEO_CTX_KW = ["位于", "地处", "坐落", "校区", "地址", "所在", "工作地点", "工作地"]


def _city_in_text(text: str, limit: int = 0) -> tuple[str, str]:
    """在一段文字里找出现次数最多的城市，返回 (城市, 证据片段)。"""
    if not text:
        return "", ""
    for bad in GEO_FALSE:
        text = text.replace(bad, "□" * len(bad))
    seq = text[:limit] if limit else text
    hits = {}
    for city in CITY2PROV:
        n = seq.count(city)
        if n:
            hits[city] = (n, seq.find(city))
    if not hits:
        return "", ""
    city, (n, pos) = max(hits.items(), key=lambda kv: (kv[1][0], -kv[1][1]))
    ev = seq[max(0, pos - 14): pos + 18].replace("\n", " ")
    return city, ev.strip()


def _city_counts(text: str, limit: int = 0) -> list[tuple[str, int, int]]:
    """返回 [(城市, 出现次数, 首次位置)]，按次数降序。"""
    if not text:
        return []
    for bad in GEO_FALSE:
        text = text.replace(bad, "□" * len(bad))
    seq = text[:limit] if limit else text
    rows = []
    for city in CITY2PROV:
        n = seq.count(city)
        if n:
            rows.append((city, n, seq.find(city)))
    rows.sort(key=lambda r: (-r[1], r[2]))
    return rows


def extract_geo(title: str, content: str, unit: str) -> dict:
    """给一条招聘定位到城市。

    优先级（谁更可信用谁，并把依据写进 geoSource 供核验）：
      1) 正文/标题里明确写了「工作地点：XX」这类字段
      2) 已知单位 → 城市映射（高校主校区 / 院所驻地 / 企业总部）
      3) 单位名里直接带地名（温州大学、扬州大学）
      4) 标题里的地名（「咸宁市2026年招聘」）
      5) 正文前 2000 字出现频次最高的地名
      6) 只认得出省份 → 省有、市空
      7) 都没有 → 未定位，不猜

    cityList 记录文中出现的所有城市（最多 5 个）；multiCity 表示这条招聘看着是多地
    （至少 3 个城市各出现 ≥2 次），此时 city 只当「主城市」，筛选时按 cityList 任一命中。
    """
    text = (title or "") + "\n" + (content or "")
    body = _city_counts(content or "", 1500)
    listed = [c for c, _, _ in body][:5]
    multi = len([1 for _, n, _ in body if n >= 2]) >= 3

    def pack(city: str, src: str, ev: str) -> dict:
        cl = [city] + [c for c in listed if c != city]
        return {"city": city, "province": CITY2PROV.get(city, ""), "geoSource": src,
                "geoEvidence": ev[:90], "cityList": cl[:5], "multiCity": multi}

    # 1) 明文字段
    m = GEO_FIELD_RE.search(text[:3000])
    if m:
        city, ev = _city_in_text(m.group(1), 60)
        if city:
            return pack(city, "正文明确工作地点", (m.group(0)[:40] + " → " + ev))
    # 2) 单位映射（长名优先，避免「中国农业科学院」吃掉「哈尔滨兽医研究所」）
    u = unit or ""
    for key in sorted(UNIT_CITY, key=len, reverse=True):
        if key and key in u:
            return pack(UNIT_CITY[key], "单位驻地（%s）" % key, u[:60])
    # 2b) 单位名里直接带地名（温州大学、扬州大学、青岛农业大学…）
    city_in_unit, ev_u = _city_in_text(u, 40)
    if city_in_unit:
        return pack(city_in_unit, "单位名含地名", ev_u)
    # 3) 标题
    city, ev = _city_in_text(title)
    if city:
        return pack(city, "标题地名", ev)
    # 4) 正文频次：只认「出现≥2 次」或「出现在地址/位于句里」的城市，单次擦边不算
    for c, n, pos in body[:6]:
        snippet = (content or "")[max(0, pos - 20): pos + 24].replace("\n", " ")
        if n >= 2 or any(k in snippet for k in GEO_CTX_KW):
            return pack(c, "正文地名（%s）" % ("地址句" if any(k in snippet for k in GEO_CTX_KW) else "出现 %d 次" % n),
                        snippet)
    # 5) 只认到省
    for alias, prov in PROV_ALIAS.items():
        if alias and alias in text[:1500]:
            return {"city": "", "province": prov, "geoSource": "仅识别到省份（%s）" % alias,
                    "geoEvidence": text[:60].replace("\n", " "), "cityList": listed[:5],
                    "multiCity": multi}
    return {"city": "", "province": "", "geoSource": "未定位", "geoEvidence": "",
            "cityList": listed[:5], "multiCity": multi}

DETAIL_PAIR_RE = re.compile(
    r"([\u4e00-\u9fa5]{2,6}(?:市)?)\s*[·•・]\s*([\u4e00-\u9fa5]{1,8}(?:新区|开发区|区|县|镇|街道|市))")
ADDR_FIELD_RE = re.compile(
    r"(?:工作地点|工作地址|上班地址|工作城市|入职地点|单位地址|通讯地址|岗位所在地|所在地|地址)"
    r"\s*[:：]?\s*([^\n。；;|｜]{2,40})")


WORK_BAD_KW = ("硕士", "博士", "本科", "大专", "招聘", "职位", "岗位", "操作", "经验",
               "薪资", "待遇", "人数", "专业", "浏览", "发布", "报名")
PLACE_HINT_RE = re.compile(r"(?:省|市|区|县|旗|镇|街道|路|街|大道|巷|弄|号|园区|新区|开发区|广场|大厦|楼|全国|多地|远程|线上)")


def _looks_like_place(v: str) -> bool:
    """判断抽到的片段像不像地点，过滤表格里「工作地点 操作 xxx 硕士」这类串行。"""
    if not v or not (2 <= len(v) <= 30) or not re.search(r"[\u4e00-\u9fa5]", v):
        return False
    if "@" in v or "http" in v or any(k in v for k in WORK_BAD_KW):
        return False
    if not PLACE_HINT_RE.search(v):
        return False
    if any(c in v for c in CITY2PROV) or any(a and a in v for a in PROV_ALIAS):
        return True
    return bool(re.search(r"(?:[\u4e00-\u9fa5]{2,6}(?:区|县|旗|镇|新区|开发区)|路|街|大道|号|园区)", v))


def extract_workplace(title: str, content: str, geo: dict) -> tuple[str, str]:
    """抽取「具体工作地点」（到区/县/街道或门牌），抽不到退回城市。

    优先级：职位页「城市·区」标签 → 正文/标题明文字段（工作地点/地址）→ 城市+区县 → 城市 → 省份。
    返回 (workplace, source)，source 写明依据供核验。
    """
    text = (content or "").strip()
    head = text[:1500]
    city = geo.get("city") or ""
    # 1) 职位页地点标签：BOSS / 智联 / 猎聘常见格式「海口·龙华区」
    for m in DETAIL_PAIR_RE.finditer(head):
        cp = m.group(1).replace("市", "")
        if cp in CITY2PROV or (city and cp == city):
            return "%s·%s" % (cp, m.group(2)), "职位页地点标签"
    # 2) 明文字段：工作地点/地址：xx
    m = ADDR_FIELD_RE.search(head)
    if m:
        raw_val = re.split(r"\s{2,}|[，,]", m.group(1))[0].strip(" ：:·•・-—")
        raw_val = re.sub(r"^[*＊\s]*(?:地址|工作地点|工作地址|上班地址)\s*[:：]?\s*", "", raw_val).strip("*＊)）(（ ")
        for v in [raw_val] + re.split(r"\s+", raw_val):
            if _looks_like_place(v):
                return v, "正文明确地点字段"
    # 3) 已知城市 + 区县（如「海口龙华区」）
    if city:
        m = re.search(r"%s(?:市)?\s*[·•・\s]?\s*([\u4e00-\u9fa5]{2,5}(?:新区|开发区|区|县|镇))"
                      % re.escape(city), head)
        if m:
            return "%s·%s" % (city, m.group(1)), "正文城市+区县"
        return city, "城市（无更细地点）"
    if geo.get("province"):
        return geo["province"], "仅到省份"
    return "", ""

# ---------------- 来源分级 ----------------
OFFICIAL_KW = ["中国农业科学院", "大学", "研究所", "农业农村部", "人事处", "人才办",
               "就业信息", "就业创业", "博士后", "24365", "政府", "学院", "就业网",
               "毕业生就业", "研究所", "兽医研究所", "caas.cn", ".edu.cn", "lab"]
AGG_KW = ["高校人才网", "科学人才网", "博士引进网", "招聘网", "智联", "猎聘", "前程无忧",
          "BOSS", "应届生", "求职", "秋招", "全职招聘", "鼠鼠", "锦鲤", "CourseToJob",
          "offcn", "高考100", "百度百科", "简单网", "学信网", "理聘", "博士人才",
          "高层次人才网", "师资网", "研究生招聘", "万友", "中公", "上岸", "牛企", "云校招"]
UGC_KW = ["今日头条", "新浪", "腾讯新闻", "知乎", "搜狐", "网易", "中国农网",
          "湖北日报", "潮新闻", "迅美", "百家号", "哔哩哔哩", "简书", "梅斯", "动脉网",
          "人民网", "新华", "央视", "中工网", "每日经济", "财经", "虎扑", "ZAKER"]

AXIS_KW = {
    "薪资兑现": ["薪资", "待遇", "年薪", "月薪", "奖金", "安家费", "收入", "工资"],
    "工作强度": ["加班", "强度", "累", "熬夜", "工作量", "996", "压力"],
    "成长空间": ["成长", "发展", "晋升", "培训", "空间", "前途"],
    "管理氛围": ["氛围", "管理", "领导", "同事", "文化", "关系"],
    "稳定性": ["稳定", "编制", "裁员", "铁饭碗", "非升即走", "合同"],
    "专业匹配": ["专业", "对口", "匹配", "方向", "兽医", "动物医学"],
}
POS_KW = ["高", "好", "稳定", "完善", "优秀", "强", "不错", "福利", "保障"]
NEG_KW = ["低", "累", "压力", "卷", "差", "后悔", "加班", "不稳", "裁员", "落差"]

CAT_LABEL = {"job": "岗位总览", "academic": "高校院所", "soe": "国企民企", "foreign": "外企",
             "lab": "实验室", "compensation": "薪资待遇", "requirement": "任职要求",
             "reputation": "口碑经历", "biomed": "生物医药/交叉", "master": "硕士/硕博",
             "city": "城市长尾"}

DEGREE_ORDER = ["博士", "硕士", "博士/硕士", "本科及以下", "未标明"]


def degree_level(qual: dict) -> str:
    """把任职资格里的学历要求归成 5 档，供岗位库「学历层次」筛选与统计。"""
    e = (qual or {}).get("education") or ""
    if "博士" in e and "硕士" in e:
        return "博士/硕士"
    if "博士" in e:
        return "博士"
    if "硕士" in e:
        return "硕士"
    if "本科" in e or "大专" in e:
        return "本科及以下"
    return "未标明"

NAV_PATTERNS = [
    r"^首页\s*[>|》]+.*?正文\s*",
    r"^首页\s*[>|》]+.*?\s+正文\s*",
    r"作者[:：]\s*\S+\s*阅读量[:：]?\s*\d+",
    r"发布时间[:：]?\s*\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?",
    r"^\s*[>`>]\s*",
]
NOISE_PATTERNS = ["基本信息", "教育经历", "工作经历", "研究方向", "主要成果", "学术论文",
                  "博士生导师", "通讯作者", "个人简历", "团队成员", "研究员,硕士研究生导师",
                  "个人简介", "主要研究方向"]

ROLE_KW = ["博士后", "专任教师", "科研助理", "技术岗", "管培生", "兽医师", "研究员",
           "教授", "高层次人才", "实验员", "临床兽医", "疫苗研发", "储备干部", "研发工程师"]

TABLE_JUNK = ("职位名称", "招聘人数", "学历要求", "薪资待遇", "任职要求", "工作地点")

VET_KW = ["兽医", "动物医学", "兽药", "畜牧", "动物科学", "动物营养", "动物疫病", "生猪",
          "养猪", "家禽", "禽", "宠物", "动物", "饲料", "农牧", "动保", "养殖",
          "硕腾", "勃林格", "礼蓝", "中牧", "温氏", "牧原", "双胞胎", "德康", "新希望",
          "正大", "瑞鹏", "普莱柯", "金宇", "生物股份",
          "veterinary", "Veterinary", "animal", "Animal", "Zoetis", "zoetis",
          "Boehringer", "Elanco"]


def off_topic(title: str, content: str) -> bool:
    """与「兽医博士就业」主题无关的条目（高考资讯站、纯面试技巧文等）。

    判定保守：标题或正文出现任何兽医/畜牧关键词、或标题本身就是招聘/引进类，
    一律视为相关；只有完全不沾边且不像招聘的条目才标为无关。
    """
    head = (title or "") + " " + (content or "")[:1200]
    if any(k in head for k in VET_KW):
        return False
    if any(k in (title or "") for k in ["招聘", "引进", "诚聘", "校招", "宣讲", "招录",
                                        "岗位", "博士后", "博士", "人才"]):
        return False
    return True


def clean_content(text: str) -> str:
    s = text or ""
    for pat in NAV_PATTERNS:
        s = re.sub(pat, "", s, count=2)
    s = re.sub(r"^[\s\u3000>》|]+", "", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def clean_title(title: str) -> str:
    t = (title or "").strip()
    t = re.sub(r"\s*[-_|—]\s*(高校人才网|科学人才网|博士人才网|.*?招聘网)\s*$", "", t)
    # 折叠「福建福建农林大学」这类重复前缀（搜索摘要拼接造成）
    m = re.match(r"^(.{2,10}?)\1", t)
    if m:
        t = t[len(m.group(1)):]
    t = re.sub(r"\s{2,}", " ", t)
    return t.strip()


AGG_SITES = ("智联", "猎聘", "BOSS", "前程无忧", "应届生", "招聘网", "人才网", "师资网",
             "今日头条", "新浪", "腾讯", "搜狐", "网易", "百度", "知乎", "哔哩哔哩",
             "中公", "offcn", "高考100", "简单网", "百科", "鼠鼠", "上岸", "云校招")


def extract_unit(title: str, content: str, site: str) -> str:
    """抽取招聘单位/主体，用于按单位聚合。只从标题取，避免正文串味。"""
    t = re.sub(r"^[\s【\[]*", "", title or "")
    t = re.sub(r"^(20\d{2}\s*年度?|关于|举办|详见|年更名为|附件[:：]?)", "", t)
    cands = re.findall(
        r"[\u4e00-\u9fa5（）()]{2,26}(?:研究所|研究院|大学|学院|中心|实验室|股份有限公司|有限公司|集团|医院)",
        t)
    for c in cands:
        c = re.sub(r"^(关于|举办|详见|以及|和|在|的|年更名为|等)+", "", c).strip()
        if len(c) >= 5 and not re.match(r"^[（(【\d]", c):
            return c[:30]
    s = (site or "").strip()
    if s and not any(k in s for k in AGG_SITES) and re.search(r"大学|研究所|研究院|学院|实验室|中心|集团|公司", s):
        return s[:30]
    return "未标注单位"


def classify_kind(title: str, category: str) -> str:
    if "招生" in title and "招聘" not in title:
        return "招生"
    if any(k in title for k in ["招聘", "引进", "诚聘", "招募", "岗位", "选聘", "招录"]):
        return "岗位"
    if category == "reputation":
        return "口碑"
    return "资讯"


UNIT_TYPE_ORDER = ["高校", "企业", "科研院所/实验室", "政府/事业单位", "医院", "其他", "未标注"]


def classify_unit_type(unit: str, title: str) -> str:
    """把招聘主体归到 高校 / 企业 / 科研院所与实验室 / 政府事业单位 / 医院。"""
    if not unit or unit == "未标注单位":
        return "未标注"
    name = unit
    if re.search(r"医院|动物诊疗|宠物医疗", name):
        return "医院"
    if re.search(r"有限公司|有限责任|股份公司|股份有限公司|集团|公司", name):
        return "企业"
    if re.search(r"事业单位", name):
        return "政府/事业单位"
    if re.search(r"研究所|研究院|科学院|实验室|研究中心|农科院|科研院", name):
        return "科研院所/实验室"
    if re.search(r"大学|学院|学校", name):
        return "高校"
    if re.search(r"农业农村部|农业部|海关|厅|局|委员会|办公室|人民政府|人社局|监察所|"
                 r"监督所|技术推广|总站|管理站|中心|服务站", name):
        return "政府/事业单位"
    return "其他"


def classify_channel(url: str, site: str, origin: str) -> str:
    """这条记录是通过哪条渠道拿到的：元宝搜索 / 官网直采 / 搜索+直采 / 微信公众号。"""
    u = (url or "").lower()
    if "mp.weixin.qq.com" in u or "微信公众号" in (site or ""):
        return "微信公众号"
    if origin == "both":
        return "搜索 + 直采"
    if origin == "direct":
        return "官网直采"
    return "元宝搜索"


def grade_of(site: str, url: str) -> tuple[str, str, str]:
    """返回 (level, label, 判定依据)。官方优先，其次 UGC，最后聚合。"""
    s = (site or "") + " " + (url or "")
    for k in OFFICIAL_KW:
        if k in s:
            return "official", "官方一手", "站点/域名命中官方词「%s」" % k
    for k in UGC_KW:
        if k in s:
            return "ugc", "UGC/媒体", "站点命中媒体词「%s」" % k
    for k in AGG_KW:
        if k in s:
            return "aggregator", "聚合招聘", "站点命中招聘聚合词「%s」" % k
    return "other", "待核验", "未命中分级词典，需人工确认"


BRANDS = ["牧原", "温氏", "双胞胎", "德康", "新希望", "正大", "瑞鹏", "硕腾", "勃林格",
          "中牧", "生物股份", "普莱柯", "金宇", "礼蓝", "海大", "大北农", "铁骑力士"]


def is_noise(title: str, content: str) -> bool:
    c = content[:1200]
    # 标题就是一个人名（2-3 字），且正文有个人主页特征 —— 基本是教师主页/人物词条
    if re.fullmatch(r"[\u4e00-\u9fa5]{2,3}", title.replace(" ", "")) \
            and not any(b in title for b in BRANDS):
        profile = any(k in content[:1500] for k in ["研究方向", "个人简介", "教育经历", "工作经历",
                                                    "论文", "导师", "简历", "团队成员"])
        if profile:
            return True
    hits = sum(1 for k in NOISE_PATTERNS if k in c)
    person_like = bool(re.fullmatch(r"[\u4e00-\u9fa5]{2,4}(教授)?", title.replace(" ", "")))
    role_kw = any(k in (title + c[:300]) for k in ["招聘", "岗位", "职位", "博士后", "科研助理", "博士研究生"])
    strong_person = any(k in c for k in ["团队成员", "个人简历", "个人简介"])
    if person_like and (hits >= 2 or strong_person) and not role_kw:
        return True
    if person_like and strong_person:
        return True
    return hits >= 4 and not role_kw


def salary_kind(text: str, idx: int, needle: str) -> str:
    """按「离数字最近的口径关键词」判断，避免同句里的科研启动费/房补污染现金薪资。"""
    groups = {
        "startup": ["科研启动", "启动经费", "科研经费", "配套经费", "资助强度", "资助期限",
                    "项目经费", "科研配套", "团队建设经费", "经费"],
        "housing": ["安家费", "购房补贴", "住房补贴", "人才公寓", "房补", "安家补贴", "租房补贴"],
        "salary": ["年薪", "月薪", "税前", "薪酬", "工资", "待遇"],
    }
    best, best_d = "salary", 10 ** 9
    lo = max(0, idx - 60)
    for cat, kws in groups.items():
        for k in kws:
            p = text.rfind(k, lo, idx + len(needle))
            if p < 0:
                continue
            d = max(0, idx - p)
            if d < best_d or (d == best_d and cat == "salary"):
                best, best_d = cat, d
    # 数字后面紧跟的单位/项目说明更能定性（如「50-220万元安家费及科研启动费」）
    tail = text[idx + len(needle): idx + len(needle) + 32]
    if any(k in tail for k in ["安家费", "购房", "住房", "房补", "租房"]):
        return "housing"
    if any(k in tail for k in ["科研启动", "启动经费", "科研经费", "配套经费", "经费"]):
        return "startup"
    return best


def salary_points(text: str) -> list[dict]:
    """从正文抽取薪资区间，并附原文证据句。"""
    pts, seen = [], set()
    patterns = [
        r"(\d+(?:\.\d+)?)\s*[-~至]\s*(\d+(?:\.\d+)?)\s*([万千kKwW])",
        r"(\d+(?:\.\d+)?)\s*万\s*[-~至]\s*(\d+(?:\.\d+)?)\s*万",
        r"年薪\s*(\d+(?:\.\d+)?)\s*[-~至]\s*(\d+(?:\.\d+)?)\s*万",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text):
            lo, hi = float(m.group(1)), float(m.group(2))
            unit = m.group(3) if m.lastindex and m.lastindex >= 3 else "万"
            mult = 10000 if unit in "万万wW" else 1000
            low, high = lo * mult, hi * mult
            if high < 1000 or high > 5_000_000:
                continue
            key = (int(low), int(high))
            if key in seen:
                continue
            seen.add(key)
            ev = evidence_sentence(text, m.group(0))
            pts.append({"low": low, "high": high, "raw": m.group(0).strip(),
                        "evidence": ev, "type": salary_kind(text, m.start(), m.group(0))})
    # 单值：月薪 20K / 年薪 30 万
    for m in re.finditer(r"(?:月薪|年薪|税前|综合年薪)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(万|[kK])", text):
        val = float(m.group(1)) * (10000 if m.group(2) == "万" else 1000)
        if val < 1000 or val > 5_000_000:
            continue
        key = (int(val), int(val))
        if key in seen:
            continue
        seen.add(key)
        ev = evidence_sentence(text, m.group(0))
        pts.append({"low": val, "high": val, "raw": m.group(0).strip(),
                    "evidence": ev, "type": salary_kind(text, m.start(), m.group(0))})
    # 现金口径优先展示
    pts.sort(key=lambda p: {"salary": 0, "housing": 1, "startup": 2}[p["type"]])
    return pts[:2]


def evidence_sentence(text: str, needle: str) -> str:
    """返回包含 needle 的原文整句（逐字，不改写）；过长时只截取命中处附近的原文片段。"""
    idx = text.find(needle)
    if idx < 0:
        return ""
    start = max(text.rfind("。", 0, idx), text.rfind("\n", 0, idx), text.rfind("；", 0, idx)) + 1
    ends = [p for p in (text.find("。", idx), text.find("\n", idx), text.find("；", idx)) if p > 0]
    end = min(ends) + 1 if ends else min(len(text), idx + 120)
    if end - start <= 140:
        return text[start:end].strip()
    rel = idx - start
    return text[start + max(0, rel - 55): idx + len(needle) + 65].strip()


def axis_scores(text: str) -> list[dict]:
    out = []
    for axis, kws in AXIS_KW.items():
        hits = sum(1 for k in kws if k in text)
        if not hits:
            continue
        pos = sum(1 for k in POS_KW if k in text)
        neg = sum(1 for k in NEG_KW if k in text)
        polarity = 1 if pos > neg else (-1 if neg > pos else 0)
        out.append({"axis": axis, "hits": hits, "polarity": polarity})
    return out[:4]


def first_sentence(text: str) -> str:
    for seg in re.split(r"[。；\n]", text):
        seg = seg.strip()
        if len(seg) < 14 or len(seg) > 90:
            continue
        if sum(1 for t in TABLE_JUNK if t in seg) >= 2:
            continue
        if re.match(r"^[（(【\d一二三四五六七八九十]", seg):
            continue
        if re.match(r"^(首页|来源|作者|发布时间|浏览)", seg):
            continue
        if any(k in seg for k in ["国籍", "务必", "附件", "下载", "点击", "报名系统"]):
            continue
        return seg
    return text[:70]


def make_brief(title: str, content: str, sal: list[dict]) -> tuple[str, str]:
    """返回 (简介, 简介来源类型)。类型：structured=结构化字段拼装，sentence=正文首句。"""
    parts = []
    for kw in ROLE_KW:
        if kw in title or kw in content[:600]:
            parts.append(kw)
            break
    for edu in ["博士研究生", "博士及以上", "博士学历", "博士学位", "博士"]:
        if edu in content[:1200] or edu in title:
            parts.append("要求" + edu)
            break
    cash = [s for s in sal if s["type"] == "salary"]
    if cash:
        parts.append("薪资 " + cash[0]["raw"])
    m = re.search(r"(?:需求专业|专业要求|招聘专业|所学专业)[:：]?\s*([^\s，。；;]{2,40})", content[:1500])
    if m:
        prof = m.group(1)[:24]
        if prof not in TABLE_JUNK and not prof.startswith("为"):
            parts.append("专业 " + prof)
    m = re.search(r"工作(?:地点|城市|地)[:：]?\s*([^\s，。；;]{2,16})", content[:1500])
    if m and m.group(1) not in TABLE_JUNK:
        parts.append("地点 " + m.group(1))
    if len(parts) >= 2:
        return " · ".join(parts[:4])[:150], "structured"
    return first_sentence(clean_content(content))[:150], "sentence"


def archive_daily(out: dict, built_at: str, new_items: int) -> dict:
    """每日更新归档：data/daily/YYYYMMDD/ 下保存当天 data.json 与 live.json，永不覆盖历史日期。

    同时在 data/daily/index.json 维护按日期倒序的归档索引（同一日期多次运行取最新一次）。
    """
    today = date.today()
    day = today.strftime("%Y%m%d")
    ddir = DAILY_DIR / day
    ddir.mkdir(parents=True, exist_ok=True)
    # 快照（去掉体积大的 db/daily 之外都保留；保证可回放当日完整站点数据）
    snap_out = {k: v for k, v in out.items() if k not in ("db", "daily")}
    (ddir / "data.json").write_text(json.dumps(snap_out, ensure_ascii=False), encoding="utf-8")
    if LIVE.exists():
        shutil.copy2(LIVE, ddir / "live.json")
    try:
        rel_snap = (ddir / "data.json").resolve().relative_to(ROOT).as_posix()
    except ValueError:
        rel_snap = str(ddir / "data.json")

    entry = {
        "date": today.isoformat(),
        "day": day,
        "builtAt": built_at,
        "total": len(out.get("items") or []),
        "effective": out.get("effective") or 0,
        "newItems": new_items,
        "channels": out.get("stats", {}).get("channel", {}),
        "snapshot": rel_snap,
        "sizeKB": round((ddir / "data.json").stat().st_size / 1024, 1),
    }
    idx_path = DAILY_DIR / "index.json"
    idx = []
    if idx_path.exists():
        try:
            idx = json.loads(idx_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            idx = []
    if not isinstance(idx, list):
        idx = []
    idx = [x for x in idx if x.get("date") != entry["date"]]
    idx.append(entry)
    idx.sort(key=lambda x: x.get("date") or "", reverse=True)
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"dir": "data/daily", "indexPath": "data/daily/index.json",
            "latest": entry, "snapshots": idx[:60]}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    today_str = date.today().isoformat()
    data = json.loads(SRC.read_text(encoding="utf-8"))
    stats_raw = json.loads(STATS.read_text(encoding="utf-8")) if STATS.exists() else {}
    items = []
    noise_count = 0

    for i, p in enumerate(data):
        src = p.get("_source") or {}
        site = (p.get("site") or "").strip()
        url = (p.get("url") or "").strip()
        raw = p.get("content") or ""
        content = clean_content(raw)
        title = clean_title((p.get("title") or "")[:90])
        category = src.get("category", "")
        g, glabel, greason = grade_of(site, url)
        sal = salary_points(content)
        brief, btype = make_brief(title, raw, sal)
        noisy = is_noise(title, raw)
        noise_count += noisy
        off = off_topic(title, raw)
        nd = norm_date(p.get("date") or "")
        unit = extract_unit(title, raw, site)
        geo = extract_geo(title, content, unit)
        kind_val = classify_kind(title, category)
        agent = agent_review.review(title, content, unit, site or "未知来源",
                                    "元宝搜索", "search", category, kind_val)
        qual = qualification.extract(title, content, [])
        bkw = qualification.brief_keywords(title, content, qual,
                                           geo["city"] or geo["province"], "元宝搜索")
        expire_date = qualification.sane_deadline(qual.get("deadline") or "")
        # 截止日不可能早于公告发布日期：正文里夹带的往年日期一律视为误抓
        if expire_date and nd and expire_date < nd:
            expire_date = ""
        qual["deadline"] = expire_date
        expire_state = ("expired" if expire_date < today_str else "active") if expire_date else "unknown"
        rec_ok, rec_reason = qualification.has_explicit_recruit(title, content, kind_val, qual, [])
        wp, wp_src = extract_workplace(title, content, geo)
        items.append({
            "id": "it%04d" % i,
            "title": title,
            "unit": unit,
            "city": geo["city"],
            "province": geo["province"],
            "geoSource": geo["geoSource"],
            "geoEvidence": geo["geoEvidence"],
            "cityList": geo.get("cityList", []),
            "multiCity": geo.get("multiCity", False),
            "workplace": wp,
            "workplaceSource": wp_src,
            "kind": kind_val,
            "agentVerdict": agent["verdict"],
            "agentCategory": agent["category"],
            "agentScore": agent["score"],
            "agentReasons": agent["reasons"],
            "site": site or "未知来源",
            "url": url,
            "date": (p.get("date") or "")[:10],
            "dateNorm": nd,
            "windowState": window_state(nd),
            "fetchedAt": (stats_raw.get("collected_at") or "").replace("T", " "),
            "category": category,
            "categoryLabel": CAT_LABEL.get(category, "其他"),
            "queryId": src.get("query_id", ""),
            "query": src.get("query", ""),
            "priority": src.get("priority", ""),
            "grade": g,
            "gradeLabel": glabel,
            "gradeReason": greason,
            "brief": brief,
            "briefType": btype,
            "briefKeywords": bkw,
            "qual": qual,
            "majorType": qual["majorType"],
            "degreeLevel": degree_level(qual),
            "expireDate": expire_date,
            "expireState": expire_state,
            "attachments": [],
            "summary": content[:320],
            "contentLen": len(content),
            "salary": sal,
            "axes": axis_scores(content),
            "isNoise": noisy,
            "offTopic": off,
            "hasRecruit": rec_ok,
            "recruitReason": rec_reason,
        })

    # ---------- 合并「一手源直采」（fetch_sources.py 产出） ----------
    direct_added = 0
    health_data = json.loads(HEALTH.read_text(encoding="utf-8")) if HEALTH.exists() else {"sources": []}
    if LIVE.exists():
        live = json.loads(LIVE.read_text(encoding="utf-8"))
        by_url = {}
        for it in items:
            by_url[_u(it["url"])] = it
        for j, x in enumerate(live.get("items") or []):
            u = x.get("url") or ""
            k = _u(u)
            if not k:
                continue
            ldate = x.get("date") or ""
            content = clean_content(x.get("content") or "")
            hit = by_url.get(k)
            if hit is not None:  # 搜索也捞到了同一条：优先用直采的日期与正文
                hit["origin"] = "both"
                hit["sourceId"] = x.get("sourceId", "")
                hit["sourceName"] = x.get("sourceName", "")
                hit["firstSeen"] = x.get("firstSeen", "")
                hit["timesSeen"] = x.get("timesSeen", 1)
                if ldate:
                    hit["date"] = ldate
                    hit["dateNorm"] = norm_date(ldate)
                    hit["windowState"] = window_state(hit["dateNorm"])
                if len(content) > hit["contentLen"]:
                    sal2 = salary_points(content)
                    b2, bt2 = make_brief(x.get("title") or hit["title"], content, sal2)
                    hit.update({"brief": b2, "briefType": bt2, "summary": content[:320],
                                "contentLen": len(content), "salary": sal2})
                if not hit.get("city"):
                    g2 = extract_geo(hit["title"], content, hit["unit"])
                    hit.update({"city": g2["city"], "province": g2["province"],
                                "geoSource": g2["geoSource"], "geoEvidence": g2["geoEvidence"],
                                "cityList": g2.get("cityList", []),
                                "multiCity": g2.get("multiCity", False)})
                if not hit.get("workplace"):
                    wp2, wps2 = extract_workplace(hit["title"], content,
                                                  {"city": hit.get("city", ""),
                                                   "province": hit.get("province", "")})
                    hit["workplace"] = wp2
                    hit["workplaceSource"] = wps2
                continue
            is_wx = x.get("tier") == "微信公众号" or "mp.weixin.qq.com" in u
            is_watch = x.get("tier") == "聚合招聘"
            title = clean_title((x.get("title") or "")[:90])
            sal = salary_points(content)
            brief, btype = make_brief(title, content, sal)
            nd = norm_date(ldate)
            # 优先用标题里能抽到的真实招聘单位（如「华南农业大学」），
            # 避免被来源配置里的泛化单位（如「广东省属事业单位…」）覆盖；标题抽不到再退回来源配置
            tunit = extract_unit(title, content, x.get("sourceName", ""))
            sunit = x.get("unit") or ""
            sname = x.get("sourceName") or ""
            if tunit and tunit != "未标注单位" and tunit != sname:
                lunit = tunit
            else:
                lunit = sunit or tunit
            lgeo = extract_geo(title, content, lunit)
            lkind = classify_kind(title, "job")
            agent = agent_review.review(
                title, content, lunit, x.get("sourceName", ""),
                "微信公众号" if is_wx else "官网直采",
                "wechat" if is_wx else "direct", "job", lkind)
            latts = x.get("attachments") or []
            qual = qualification.extract(title, content, latts)
            if not qual.get("deadline") and x.get("deadline"):
                qual["deadline"] = qualification.sane_deadline(x["deadline"])
            bkw = qualification.brief_keywords(title, content, qual,
                                               lgeo["city"] or lgeo["province"],
                                               "微信公众号" if is_wx else "官网直采")
            lexpire = qualification.sane_deadline(qual.get("deadline") or "")
            # 截止日不可能早于公告发布日期：正文里夹带的往年日期一律视为误抓
            if lexpire and nd and lexpire < nd:
                lexpire = ""
            qual["deadline"] = lexpire
            lexpire_state = ("expired" if lexpire < today_str else "active") if lexpire else "unknown"
            lrec_ok, lrec_reason = qualification.has_explicit_recruit(title, content, lkind, qual, latts)
            lwp, lwp_src = extract_workplace(title, content, lgeo)
            it = {
                "id": "lv%04d" % j,
                "title": title,
                "unit": lunit,
                "city": lgeo["city"],
                "province": lgeo["province"],
                "geoSource": lgeo["geoSource"],
                "geoEvidence": lgeo["geoEvidence"],
                "cityList": lgeo.get("cityList", []),
                "multiCity": lgeo.get("multiCity", False),
                "workplace": lwp,
                "workplaceSource": lwp_src,
                "kind": lkind,
                "agentVerdict": agent["verdict"],
                "agentCategory": agent["category"],
                "agentScore": agent["score"],
                "agentReasons": agent["reasons"],
                "accountVerified": bool(x.get("accountVerified")),
                "accountId": x.get("accountId", ""),
                "site": x.get("sourceName") or "官方栏目",
                "url": u,
                "date": ldate[:10],
                "dateNorm": nd,
                "windowState": window_state(nd),
                "fetchedAt": (x.get("lastSeen") or "").replace("T", " "),
                "category": "job",
                "categoryLabel": ("岗位（公众号）" if is_wx else
                                  ("岗位（站点监控）" if is_watch else "岗位（直采）")),
                "queryId": "",
                "query": ("公众号原文 · 每日抓取" if is_wx else
                          ("站内监控 · 高校人才网栏目" if is_watch else "站内直采 · 非搜索")),
                "priority": "wechat" if is_wx else ("watch" if is_watch else "direct"),
                "grade": "aggregator" if (is_wx or is_watch) else "official",
                "gradeLabel": "聚合招聘" if (is_wx or is_watch) else "官方一手",
                "gradeReason": (("微信公众号「%s」文章原文" % (x.get("sourceName") or "")) if is_wx
                                else (("站点监控：高校人才网「%s」栏目原文" % (x.get("watchColumn") or ""))
                                      if is_watch
                                      else ("直采：%s 官方栏目原文" % (x.get("sourceName") or "")))),
                "brief": brief,
                "briefType": btype,
                "briefKeywords": bkw,
                "qual": qual,
                "majorType": qual["majorType"],
                "degreeLevel": degree_level(qual),
                "expireDate": lexpire,
                "expireState": lexpire_state,
                "attachments": latts,
                "summary": content[:320],
                "contentLen": len(content),
                "salary": sal,
                "axes": axis_scores(content),
                "isNoise": is_noise(title, content),
                "offTopic": off_topic(title, content),
                "hasRecruit": lrec_ok,
                "recruitReason": lrec_reason,
                "origin": "wechat" if is_wx else "direct",
                "sourceId": x.get("sourceId", ""),
                "sourceName": x.get("sourceName", ""),
                "tier": x.get("tier", ""),
                "keepWhy": x.get("keepWhy", ""),
                "firstSeen": x.get("firstSeen", ""),
                "timesSeen": x.get("timesSeen", 1),
            }
            items.append(it)
            by_url[k] = it
            direct_added += 1
    for it in items:
        it.setdefault("origin", "search")
        it["unitType"] = classify_unit_type(it.get("unit", ""), it.get("title", ""))
        it["channel"] = ("站点监控" if it.get("tier") == "聚合招聘"
                         else classify_channel(it.get("url", ""), it.get("site", ""), it["origin"]))

    # 同题重复（同一单位 + 同一标题，来自不同站点）
    key_map = {}
    for it in items:
        k = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", it["unit"] + it["title"])[:40]
        key_map.setdefault(k, []).append(it)
    for k, group in key_map.items():
        if len(group) > 1:
            for it in group:
                it["dupGroup"] = k
                it["dupCount"] = len(group)

    order = {"official": 0, "aggregator": 1, "ugc": 2, "other": 3}
    items.sort(key=lambda x: (x["isNoise"], order.get(x["grade"], 9), -x["contentLen"]))

    wx_path = OUT / "wechat_accounts.json"
    wechat = json.loads(wx_path.read_text(encoding="utf-8")) if wx_path.exists() else []

    clean_items = [i for i in items if not i["isNoise"] and not i["offTopic"]]
    agent_ok = [i for i in clean_items if i.get("agentVerdict") != "无关"]
    # 无明确招聘信息的（招生简章 / 口碑经历 / 课题申报 / 行业泛资讯）不计入统计
    valid = [i for i in agent_ok if i.get("hasRecruit")]
    non_recruit_count = len(agent_ok) - len(valid)
    off_count = sum(1 for i in items if i["offTopic"])
    agent_rejected = len(clean_items) - len(agent_ok)
    agent_stats = {
        "checked": len(clean_items),
        "valid": sum(1 for i in clean_items if i.get("agentVerdict") == "有效"),
        "review": sum(1 for i in clean_items if i.get("agentVerdict") == "待复核"),
        "reject": sum(1 for i in clean_items if i.get("agentVerdict") == "无关"),
        "rejectReasons": [
            {"reason": r, "count": c}
            for r, c in Counter(
                (i.get("agentReasons") or ["未命中兽医/招聘线索"])[0]
                for i in clean_items if i.get("agentVerdict") == "无关"
            ).most_common(8)
        ],
    }
    site_dist = Counter(i["site"] for i in valid)
    grade_dist = Counter(i["grade"] for i in valid)
    cat_dist = Counter(i["category"] for i in valid)
    unit_dist = Counter(i["unit"] for i in valid)
    year_dist = Counter((i["date"][:4] or "未知") for i in valid)
    type_dist = Counter(i["unitType"] for i in valid)
    channel_dist = Counter(i["channel"] for i in valid)
    major_dist = Counter(i.get("majorType") or "未标明" for i in valid)
    degree_dist = Counter(i.get("degreeLevel") or "未标明" for i in valid)
    attach_items = sum(1 for i in valid if i.get("attachments"))
    attach_links = sum(len(i.get("attachments") or []) for i in valid)
    expire_dist = Counter(i.get("expireState") or "unknown" for i in valid)

    # 来源站点台账：每条站点带渠道构成与分级，供「数据来源说明」页展开
    site_rows = []
    for s, c in site_dist.most_common(60):
        grp = [i for i in valid if i["site"] == s]
        site_rows.append({
            "site": s,
            "count": c,
            "channels": dict(Counter(i["channel"] for i in grp)),
            "grades": dict(Counter(i["grade"] for i in grp)),
            "direct": sum(1 for i in grp if i.get("origin") in ("direct", "both")),
        })

    # 各类单位的 Top 榜单（只列有明确单位的，未标注不参与）
    units_by_type = {}
    for t in UNIT_TYPE_ORDER:
        sub = [i for i in valid if i["unitType"] == t and i["unit"] != "未标注单位"]
        cc = Counter(i["unit"] for i in sub)
        units_by_type[t] = [{"unit": u, "count": c} for u, c in cc.most_common(20)]

    # ---------- 地域聚合：省 / 市 ----------
    def _geo_roll(itemset):
        prov = Counter(i["province"] or "未定位" for i in itemset)
        city = Counter(i["city"] or "未定位" for i in itemset)
        return prov, city

    prov_in, city_in = _geo_roll([i for i in valid if i["windowState"] == "in"])
    prov_all, city_all = _geo_roll(valid)
    gd_cities = []
    for c in PROV_CITIES["广东省"]:
        gd_cities.append({
            "city": c,
            "count": city_all.get(c, 0),
            "inWindow": city_in.get(c, 0),
        })
    gd_cities.sort(key=lambda x: (-x["count"], x["city"]))
    city_rows = [{"city": c, "province": (CITY2PROV.get(c) or ""), "count": n,
                  "inWindow": city_in.get(c, 0)}
                 for c, n in city_all.most_common(60) if c != "未定位"]
    prov_rows = [{"province": p, "count": n, "inWindow": prov_in.get(p, 0)}
                 for p, n in prov_all.most_common() if p != "未定位"]
    geo_stats = {
        "located": sum(1 for i in valid if i["city"]),
        "locatedInWindow": sum(1 for i in valid if i["city"] and i["windowState"] == "in"),
        "cityOnly": sum(1 for i in valid if i["city"]),
        "provinceOnly": sum(1 for i in valid if not i["city"] and i["province"]),
        "unknown": sum(1 for i in valid if not i["city"] and not i["province"]),
        "guangzhou": sum(1 for i in valid if i["city"] == "广州"),
        "shenzhen": sum(1 for i in valid if i["city"] == "深圳"),
        "guangdong": sum(1 for i in valid if i["province"] == "广东省"),
        "guangzhouAny": sum(1 for i in valid if "广州" in ([i["city"]] + (i.get("cityList") or []))),
        "shenzhenAny": sum(1 for i in valid if "深圳" in ([i["city"]] + (i.get("cityList") or []))),
        "multiCityCount": sum(1 for i in valid if i.get("multiCity")),
        "guangzhouInWindow": sum(1 for i in valid if i["city"] == "广州" and i["windowState"] == "in"),
        "shenzhenInWindow": sum(1 for i in valid if i["city"] == "深圳" and i["windowState"] == "in"),
        "guangdongInWindow": sum(1 for i in valid if i["province"] == "广东省" and i["windowState"] == "in"),
        "focus": FOCUS_CITIES,
    }

    # 关键词台账：把 keywords.json 的 27 条与本次实际跑批结果对齐
    kw_meta = {}
    kw_path = ROOT / "data" / "queries" / "keywords.json"
    if kw_path.exists():
        for k in json.loads(kw_path.read_text(encoding="utf-8")):
            kw_meta[k["id"]] = k
    run_stats = {q["id"]: q for q in (stats_raw.get("queries") or [])}
    ledger = []
    for qid, meta in kw_meta.items():
        r = run_stats.get(qid)
        ledger.append({
            "id": qid, "query": meta["query"], "category": meta["category"],
            "categoryLabel": CAT_LABEL.get(meta["category"], meta["category"]),
            "priority": meta["priority"], "cnt": meta.get("cnt"),
            "ran": bool(r), "returned": (r or {}).get("returned", 0),
            "kept": (r or {}).get("new", 0), "wx": (r or {}).get("wx", 0),
        })
    order_cat = ["job", "academic", "soe", "foreign", "lab", "biomed", "master", "compensation",
                 "requirement", "reputation", "city"]
    ledger.sort(key=lambda x: (order_cat.index(x["category"]) if x["category"] in order_cat else 99,
                               x["id"]))

    with_url = sum(1 for i in valid if i["url"].startswith("http"))
    with_date = sum(1 for i in valid if re.match(r"\d{4}[-/]\d{1,2}", i["date"]))
    long_content = sum(1 for i in valid if i["contentLen"] >= 300)
    sal_items = [i for i in valid if any(s["type"] == "salary" for s in i["salary"])]
    mids = [s["high"] for i in sal_items for s in i["salary"] if s["type"] == "salary"]
    mids.sort()
    startup_items = sum(1 for i in valid if any(s["type"] == "startup" for s in i["salary"]))

    out = {
        "meta": {
            "generatedAt": "2026-12-15",
            "batch": BATCH,
            "api": "腾讯云 · 元宝搜索 SearchPro（wsa.tencentcloudapi.com）",
            "collectedAt": stats_raw.get("collected_at", ""),
            "queriesRun": stats_raw.get("queries_run", 0),
            "totalReturned": stats_raw.get("total_returned", 0),
            "uniqueUrls": stats_raw.get("unique_urls", len(items)),
            "dedupRate": stats_raw.get("dedup_rate", 0),
            "wechatHits": stats_raw.get("wechat_hits", 0),
            "snapshot": "data/raw/%s/collected.json" % BATCH,
            "ledgerPath": "data/raw/%s/stats.json" % BATCH,
        },
        "total": len(items),
        "effective": len(valid),
        "noiseCount": noise_count,
        "items": items,
        "wechat": wechat,
        "keywords": ledger,
        "gates": [
            {"label": "原文链接", "ok": with_url, "total": len(valid),
             "desc": "每条数据都带可点击的原始网址"},
            {"label": "发布日期", "ok": with_date, "total": len(valid),
             "desc": "能确定发布日期的条目（其余标未知，不臆测）"},
            {"label": "正文≥300字", "ok": long_content, "total": len(valid),
             "desc": "摘要与薪资提取的可信长度门槛"},
            {"label": "含薪资证据", "ok": len(sal_items), "total": len(valid),
             "desc": "正文出现可逐字核对的薪资表述"},
        ],
        "filters": {"offTopic": off_count, "noise": noise_count, "agentRejected": agent_rejected,
                    "nonRecruit": non_recruit_count},
        "sourcesHealth": health_data.get("sources", []),
        "liveUpdatedAt": health_data.get("updatedAt", ""),
        "blockedSources": BLOCKED,
        "geo": dict(geo_stats, provinces=prov_rows, cities=city_rows, gdCities=gd_cities),
        "stats": {
            "agent": agent_stats,
            "majorType": {t: major_dist.get(t, 0) for t in qualification.MAJOR_TYPE_ORDER},
            "majorOrder": qualification.MAJOR_TYPE_ORDER,
            "degreeLevel": {t: degree_dist.get(t, 0) for t in DEGREE_ORDER},
            "degreeOrder": DEGREE_ORDER,
            "attachments": {"items": attach_items, "links": attach_links},
            "expire": {"active": expire_dist.get("active", 0),
                       "expired": expire_dist.get("expired", 0),
                       "unknown": expire_dist.get("unknown", 0)},
            "unitType": {t: type_dist.get(t, 0) for t in UNIT_TYPE_ORDER},
            "unitsByType": units_by_type,
            "channel": dict(channel_dist),
            "siteLedger": site_rows,
            "unitTypeOrder": UNIT_TYPE_ORDER,
            "origin": {
                "search": sum(1 for i in valid if i.get("origin") == "search"),
                "direct": sum(1 for i in valid if i.get("origin") == "direct"),
                "both": sum(1 for i in valid if i.get("origin") == "both"),
                "wechat": sum(1 for i in valid if i.get("origin") == "wechat"),
            },
            "todayNew": sum(1 for i in items if (i.get("firstSeen") or "")[:10] == TODAY),
            "grade": dict(grade_dist),
            "window": {
                "from": WINDOW_FROM, "to": WINDOW_TO,
                "in": sum(1 for i in valid if i["windowState"] == "in"),
                "expired": sum(1 for i in valid if i["windowState"] == "expired"),
                "future": sum(1 for i in valid if i["windowState"] == "future"),
                "unknown": sum(1 for i in valid if i["windowState"] == "unknown"),
            },
            "category": dict(cat_dist),
            "topSites": [{"site": s, "count": c} for s, c in site_dist.most_common(15)],
            "topUnits": [{"unit": u, "count": c} for u, c in unit_dist.most_common(15)],
            "years": [{"year": y, "count": c} for y, c in sorted(year_dist.items(), reverse=True)],
            "salaryCount": len(sal_items),
            "startupCount": startup_items,
            "salaryMax": max(mids) if mids else 0,
            "salaryMedian": (mids[len(mids) // 2] if mids else 0),
            "unitCount": len(unit_dist),
            "kind": dict(Counter(i["kind"] for i in valid)),
            "wechatCount": sum(1 for i in items if "mp.weixin.qq.com" in i["url"]),
        },
    }
    # 每日归档：data/daily/YYYYMMDD/ 保存当天完整快照（历史日期永不覆盖）
    built_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_items = sum(1 for i in items if (i.get("firstSeen") or "").startswith(today_str))
    out["daily"] = archive_daily(out, built_at, new_items)

    # 落到本地 SQLite（data/portal.sqlite3），并把表行数写进 data.json 供前端「数据来源」页展示
    import build_db
    out["db"] = build_db.build_from_data(out)

    path = OUT / "data.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("每日归档：%s（%d 条，今日新增 %d）" % (out["daily"]["latest"]["snapshot"],
                                              out["daily"]["latest"]["total"], new_items))
    print("已生成 %s：%d 条（有效 %d，噪音 %d）| 官方 %d / 聚合 %d / UGC %d / 待核验 %d"
          % (path.relative_to(ROOT), out["total"], out["effective"], noise_count,
             grade_dist["official"], grade_dist["aggregator"], grade_dist["ugc"], grade_dist["other"]))
    print("单位 %d 个，含薪资 %d 条，关键词 %d 条（已跑 %d）"
          % (len(unit_dist), len(sal_items), len(ledger), sum(1 for x in ledger if x["ran"])))
    print("Agent 筛选：有效 %d / 待复核 %d / 无关 %d（已从默认展示隐藏无关 %d 条）"
          % (agent_stats["valid"], agent_stats["review"], agent_stats["reject"], agent_rejected))


if __name__ == "__main__":
    main()