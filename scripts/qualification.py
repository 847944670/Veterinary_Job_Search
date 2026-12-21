#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从公告正文与附件里提取「任职资格」要点，并生成速读关键词。

输出字段（供 build_site_data 写入 data.json / SQLite，前端抽屉展示）：
- headcount：招聘人数（如 48人）
- education：学历要求（博士 / 硕士 / 本科 / 未标明）
- majors：专业要求简述
- majorType：兽医相关 / 不限专业 / 其他专业 / 未标明（用于统计与筛选）
- ageLimit：年龄要求（如 35周岁以下）
- applyWindow / deadline：报名时间描述与截止日 YYYY-MM-DD
- bullets：任职资格要点（短句列表，供抽屉直接展示）
- attachments：原文底部相关文档（岗位表 / 报名表等）链接
"""
from __future__ import annotations

import re
from datetime import date

MAJOR_TYPE_ORDER = ["兽医相关", "不限专业", "其他专业", "未标明"]

# 截止日合理区间：正文里常夹带页脚版权、历史公告等其他年份日期（如 2009-09-14），
# 落在区间外的直接丢弃，宁可不显示也不误导
DEADLINE_MIN_YEAR_OFFSET = 1     # 允许早于今年 1 年（跨年批次）
DEADLINE_MAX_YEAR_OFFSET = 4     # 允许晚于今年 4 年（长聘/长期有效）


def sane_deadline(d: str) -> str:
    """只保留年份在公司可解释范围内的截止日，其余返回空串。"""
    d = (d or "").strip()
    if not re.match(r"^20\d{2}-\d{2}-\d{2}$", d):
        return ""
    y, mo, dy = int(d[:4]), int(d[5:7]), int(d[8:10])
    if not (1 <= mo <= 12 and 1 <= dy <= 31):
        return ""
    now = date.today().year
    if not (now - DEADLINE_MIN_YEAR_OFFSET <= y <= now + DEADLINE_MAX_YEAR_OFFSET):
        return ""
    return d

# ---------- 是否属于「明确招聘信息」的分类规则 ----------
REC_TITLE_RE = re.compile(
    r"招聘|诚聘|诚招|招募|招录|选聘|聘用|招收|校招|校园招聘|人才引进|引进|岗位|职位|招贤|诚邀")
NEG_TITLE_RE = re.compile(
    r"招生|简章|报考|分数线|排名|后悔|天坑|专业好吗|分享|揭秘|故事|新闻|现状|体验|访谈|"
    r"课题|项目申报|申报通知|基金|评审|公示|名单|论坛|会议|培训班|大赛|政策|解读|指南|"
    r"报告|任命|专访|合作机会|盘点|值不值|怎么样|就业真实情况|毕业能做什么|能做什么|"
    r"专业介绍|公司简介|招收简章|招生简章")
STRONG_JD_RE = re.compile(
    r"招聘人数|招聘单位|招聘岗位|职位类别|学历要求|岗位职责|任职要求|岗位要求|职位描述|"
    r"任职资格|职位介绍|投递简历|报名方式|薪资待遇|招聘公告|招聘启事|招聘简章")
JD_G1_RE = re.compile(r"岗位职责|任职资格|任职要求|岗位要求|职位要求|职位描述|工作内容|任职条件|岗位条件")
JD_G2_RE = re.compile(r"薪资|月薪|年薪|税前|面议|五险一金|节日福利|带薪年假|包住|餐补|双休|"
                      r"\d+(?:\.\d+)?\s*[-~—至]\s*\d+(?:\.\d+)?\s*[kK万]|福利")
JD_G3_RE = re.compile(r"学历|博士|硕士|本科|大专|研究生|学位")
JD_G4_RE = re.compile(r"招聘人数|招\s*\d+\s*人|招聘\s*\d+\s*人|若干人|工作地点|职位类别|投递|简历|"
                      r"报名|截止|发布|招聘中")
JD_G5_RE = re.compile(r"专业|年龄|职称|工作经验|经验不限|应届|职位")
NEG_TITLE_EN_RE = re.compile(r"interview|case study|open roles|hiring trend|headcount|job interview|salary guide", re.I)
EN_ROLE_RE = re.compile(
    r"(?i)\b(scientist|specialist|manager|director|head of|engineer|technician|researcher|"
    r"associate|analyst|coordinator|veterinarian|postdoc|principal|lead|consultant|supervisor)\b")
EN_JD_RE = re.compile(
    r"(?i)(job description|position summary|responsibilities|qualifications|requirements|"
    r"we['’]re hiring|we are hiring|is hiring|recruiting|apply now|full[- ]time|salary|base pay|"
    r"job at|posted on|open position|join our team)")


def has_explicit_recruit(title: str, content: str, kind: str, qual: dict | None = None,
                         attachments: list[dict] | None = None) -> tuple[bool, str]:
    """判断条目是否包含「明确招聘信息」，用于统计与列表默认展示。

    返回 (bool, reason)。非招聘的招生简章、口碑经历、课题申报、行业资讯等不计入统计。
    """
    qual = qual or {}
    t = _norm(title)
    body = (content or "")[:3500]
    text = t + " " + body
    if kind == "招生":
        return False, "招生简章（非招聘）"
    if kind == "口碑":
        return False, "口碑/经历内容（非招聘）"
    neg = bool(NEG_TITLE_RE.search(t) or NEG_TITLE_EN_RE.search(t))
    title_rec = bool(REC_TITLE_RE.search(t))
    if neg:
        if not title_rec:
            return False, "标题为资讯/申报/招生等非招聘主题"
        if re.search(r"公示|名单|结果|拟聘|录用", t):
            return False, "公示/录用结果（非在招信息）"
    qual_ok = bool(
        qual.get("headcount")
        or (qual.get("education") and qual.get("education") != "未标明")
        or qual.get("ageLimit")
        or qual.get("deadline")
        or (qual.get("majorType") and qual.get("majorType") != "未标明")
        or attachments)
    if title_rec:
        if re.search(r"招聘.{0,8}(趋势|政策|年龄|歧视|骗局|陷阱|指南|攻略|技巧|会|活动|数据|报告)", t) and not qual_ok:
            return False, "泛招聘话题（非具体岗位）"
        if kind == "岗位" or qual_ok or STRONG_JD_RE.search(text) or JD_G1_RE.search(text):
            return True, "标题明确招聘 + 具体信息"
        # 标题有招聘但正文完全没有岗位细节
        groups = sum(1 for rx in (JD_G1_RE, JD_G2_RE, JD_G3_RE, JD_G4_RE, JD_G5_RE) if rx.search(text))
        if groups >= 2:
            return True, "标题明确招聘"
        return False, "标题含招聘字样但无明确招聘细节"
    # 英文职位页（如 Zoetis 等外企 JD 页）：英文岗位名 + JD 信号
    if EN_ROLE_RE.search(text) and EN_JD_RE.search(text):
        if not re.search(r"interview|面试|真题|案例分析|headcount|open roles|hiring trend", t, re.I):
            return True, "英文职位页（含岗位说明）"
    # 非招聘标题：职位详情页 / 企业岗位页（如 BOSS、高校人才网职位页）
    groups = sum(1 for rx in (JD_G1_RE, JD_G2_RE, JD_G3_RE, JD_G4_RE, JD_G5_RE) if rx.search(text))
    if STRONG_JD_RE.search(text) and groups >= 1:
        return True, "职位详情页（含岗位要求/报名信息）"
    if groups >= 3:
        return True, "职位详情页（含薪资/学历/地点等）"
    if qual_ok and groups >= 2:
        return True, "含岗位字段的招聘信息"
    return False, "无明确招聘信息（缺岗位/要求/报名等要素）"

VET_MAJOR_KW = [
    "兽医", "獸醫", "动物医学", "动物药学", "动物科学", "畜牧", "畜牧兽医", "预防兽医",
    "临床兽医", "基础兽医", "动物营养", "动物遗传", "动物繁殖", "动物检疫", "动物卫生",
    "兽药", "兽医学", "动物医学院", "兽医学院", "动物科技学院",
]

OTHER_MAJOR_KW = [
    "会计", "财务", "计算机", "软件", "网络工程", "法学", "法律", "中文", "汉语言", "英语",
    "数学", "物理", "化学", "机械", "土木", "建筑", "经济", "金融", "管理", "市场营销",
    "旅游", "护理", "临床医学", "基础医学", "药学", "医学影像", "教育学", "心理学", "体育",
    "音乐", "美术", "设计", "新闻", "传播", "历史", "哲学", "统计", "电子", "电气", "自动化",
]

EDU_ORDER = [("博士", ["博士研究生", "博士及以上", "博士学位", "博士学历", "博士"]),
             ("硕士", ["硕士研究生", "硕士及以上", "硕士学位", "硕士学历", "硕士"]),
             ("本科", ["本科及以上", "本科", "学士及以上", "学士"]),
             ("大专", ["大专及以上", "大专", "专科及以上"])]


def _norm(s: str) -> str:
    return re.sub(r"[ \t\r\u3000]+", " ", s or "").strip()


def _first_sentence(text: str) -> str:
    m = re.search(r"[^。！？\n]{4,90}[。！？]", text or "")
    return m.group(0).strip() if m else ""


def _extract_headcount(text: str) -> str:
    for pat in [r"招聘\s*(\d{1,5})\s*(?:名|人)",
                r"(?:引进|选聘|招录|招募)\s*(\d{1,5})\s*(?:名|人)",
                r"(\d{1,5})\s*名(?:工作人员|专业技术人员|博士|硕士|教师|科研人员|实验员|管理)"]:
        m = re.search(pat, text)
        if m:
            return "%s人" % m.group(1)
    return ""


def _extract_education(title: str, text: str) -> str:
    hay = title + " " + text[:4000]
    found = []
    for label, words in EDU_ORDER:
        if any(w in hay for w in words):
            found.append(label)
    if not found:
        return "未标明"
    return "/".join(found[:2])


def _extract_age(text: str) -> str:
    pats = [r"(\d{2})\s*周岁(?:及以下|以下|以内)",
            r"年龄[^。；\n]{0,14}?(?:不超过|不满|在)\s*(\d{2})\s*周岁",
            r"不超过\s*(\d{2})\s*周岁"]
    vals = []
    for p in pats:
        for m in re.finditer(p, text):
            v = "%s周岁以下" % m.group(1)
            if v not in vals:
                vals.append(v)
    return "、".join(vals[:2])


def _major_type_for(title: str, text: str, attachments: list[dict]) -> tuple[str, str]:
    hay = title + " " + text[:3000]
    att_txt = " ".join(a.get("title", "") for a in attachments or [])
    if re.search(r"专业不限|不限专业|不限制专业|无专业限制|不限所学专业|均可报名|均可报考", hay):
        return "不限专业", "不限专业"
    vet_hits = [w for w in VET_MAJOR_KW if w in hay or w in att_txt]
    snippet = ""
    m = re.search(r"(?:专业要求|需求专业|招聘专业|岗位专业|所学专业)[:：]?\s*([^\n。；;]{2,60})", text[:2500])
    if m:
        cand = m.group(1).strip()
        if not any(x in cand for x in ["目录", "参照", "代码", "为准", "设置", "见附件"]):
            snippet = cand
    if vet_hits:
        if snippet and any(w in snippet for w in VET_MAJOR_KW):
            return "兽医相关", snippet[:40]
        return "兽医相关", "兽医/动物相关（%s）" % "、".join(vet_hits[:3])
    other_hits = [w for w in OTHER_MAJOR_KW if w in (snippet or hay)]
    if snippet and other_hits:
        return "其他专业", snippet[:40]
    if other_hits and not vet_hits and att_txt and not snippet:
        pass
    tail = "（见附件岗位表）" if attachments else ""
    return "未标明", "正文未列明专业%s" % tail


def _extract_window(text: str) -> tuple[str, str]:
    # 报名时间/截止描述：优先取带日期且含“报名/截止/有效期/招满”的句子
    sents = re.split(r"[。\n；;]", text)
    win = ""
    for s in sents:
        s = s.strip()
        if not s or len(s) > 150:
            continue
        if re.search(r"\d{4}\s*年\s*\d{1,2}\s*月", s) and re.search(r"报名|截止|有效期|招聘|招满", s):
            for kw in ["本次", "报名时间", "报名有效期", "招聘长期", "自20", "于20"]:
                p = s.find(kw)
                if p > 0:
                    s = s[p:]
                    break
            win = s[:110]
            break
    def _dates_in(seg: str) -> list[str]:
        vals = []
        for m in re.finditer(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", seg):
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                vals.append("%04d-%02d-%02d" % (y, mo, d))
        return vals

    # 截止时间优先取「报名/截止/有效期」语境里的日期，避免误抓公告里其他活动日期
    ctx_dates, all_dates = [], []
    for s in sents:
        ds = _dates_in(s)
        if not ds:
            continue
        all_dates.extend(ds)
        if re.search(r"报名|截止|有效期|招满|申请时间", s):
            ctx_dates.extend(ds)
    deadline = max(ctx_dates) if ctx_dates else (max(all_dates) if all_dates else "")
    return win, deadline


def _bullets(title: str, text: str, headcount: str, education: str, majors: str,
             major_type: str, age: str, win: str, deadline: str) -> list[str]:
    out = []
    if headcount:
        out.append("招聘人数：%s" % headcount)
    if education and education != "未标明":
        out.append("学历要求：%s" % education)
    elif education == "未标明":
        out.append("学历要求：未在正文注明（详见附件岗位表）" if "附件" in text else "学历要求：未在正文注明")
    if major_type != "未标明":
        out.append("专业要求：%s" % majors)
    else:
        out.append("专业要求：%s" % majors)
    if age:
        out.append("年龄要求：%s" % age)
    m = re.search(r"招聘对象[：:\s]*([^。\n]{6,80})", text)
    if m:
        out.append("招聘对象：%s" % m.group(1).strip()[:70])
    if re.search(r"事业单位编制|事业编制|纳入编制|编制人员", text):
        out.append("岗位性质：事业单位编制")
    m = re.search(r"(\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日[^。\n]{0,40})", win or "")
    if win:
        out.append("报名时间：%s" % win[:100])
    elif deadline:
        out.append("报名截止：%s" % deadline)
    # 其他硬性条件短句（职称/工作经历/应届/证书等）
    picked = 0
    for s in re.split(r"[。\n；;]", text):
        s = s.strip()
        if not (8 <= len(s) <= 80):
            continue
        if re.search(r"不得报考|不能报考|刑事处罚|开除|回避|失信|国籍|遵守宪法|拥护|政治素质|"
                     r"道德品行|身体条件|材料清单|报名注意事项|诚信承诺|基本条件", s):
            continue
        if re.search(r"须|应具备|具有.{0,10}(?:职称|资格|证书|经历)|工作经历|应届|执业兽医|职业资格|科研项目|代表性论文", s):
            if s not in out:
                out.append(s[:78])
                picked += 1
                if picked >= 2:
                    break
    return out[:8]


def extract(title: str, content: str, attachments: list[dict] | None = None) -> dict:
    title = _norm(title)
    text = _norm(content)
    attachments = attachments or []
    headcount = _extract_headcount(text)
    education = _extract_education(title, text)
    age = _extract_age(text)
    major_type, majors = _major_type_for(title, text, attachments)
    win, deadline = _extract_window(text)
    deadline = sane_deadline(deadline)
    bullets = _bullets(title, text, headcount, education, majors, major_type, age, win, deadline)
    return {
        "headcount": headcount,
        "education": education,
        "majors": majors,
        "majorType": major_type,
        "ageLimit": age,
        "applyWindow": win,
        "deadline": deadline,
        "bullets": bullets,
        "attachments": attachments,
    }


def brief_keywords(title: str, content: str, qual: dict, geo_label: str = "", channel: str = "") -> list[str]:
    """给列表/抽屉生成速读关键词，例如：专业技术岗 · 招48人 · 事业编制 · 截止2026-12-31。"""
    kws: list[str] = []
    t = title or ""
    for role, pats in [
        ("博士后", ["博士后"]), ("专任教师", ["专任教师", "教师岗", "教师招聘"]),
        ("科研岗", ["科研岗", "科研人员", "研究人员", "科研助理"]),
        ("专业技术岗", ["专业技术"]), ("管理岗", ["管理岗", "管理人员"]),
        ("实验岗", ["实验员", "实验技术", "实验岗"]), ("辅导员", ["辅导员"]),
    ]:
        if any(p in t for p in pats):
            kws.append(role)
            break
    if qual.get("headcount"):
        kws.append("招" + qual["headcount"])
    if qual.get("education") and qual["education"] != "未标明":
        kws.append(qual["education"])
    mt = qual.get("majorType")
    if mt == "不限专业":
        kws.append("不限专业")
    elif mt == "兽医相关":
        kws.append("兽医相关")
    elif mt == "其他专业":
        kws.append("其他专业")
    elif qual.get("attachments"):
        kws.append("专业见附件")
    if re.search(r"事业单位编制|事业编制|纳入编制|编制人员", content or ""):
        kws.append("事业编制")
    if re.search(r"提供编制|事业编|入编", content or ""):
        if "事业编制" not in kws:
            kws.append("事业编")
    if qual.get("deadline"):
        kws.append("截止" + qual["deadline"])
    elif qual.get("applyWindow") and "招满" in qual["applyWindow"]:
        kws.append("招满为止")
    if geo_label:
        kws.append(geo_label)
    if channel == "微信公众号":
        kws.append("公众号直采")
    # 去重保序
    seen, out = set(), []
    for k in kws:
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out[:8]
