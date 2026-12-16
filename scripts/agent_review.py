#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agent 内容识别筛选层。

目标：在采集之后、上站之前，自动判断每条内容「是否真的与兽医求职相关」，
只把有效内容展示到默认视图；不确定的标「待复核」，明显无关的默认隐藏，
并把判断理由写进每条数据，便于逐条复核。

判定信号（可解释、可复现）：
1. 兽医/动物领域词：标题命中权重高，正文命中权重次之
2. 招聘意图词：标题出现招聘/引进/博士后/岗位等
3. 单位属性上下文：单位名属于涉农高校/农牧企业/兽医院所
4. 负向词：面试技巧、娱乐八卦等与求职内容无关的模板文
5. 非涉农机构负面信号：交通/财经/师范等院校且无兽医词

说明：当前 .env 的 LLM_API_KEY 仍为占位符，因此这里用可解释的规则代理；
后续填入真实 LLM Key 后，可在 review() 的返回结果上叠加 LLM 复核（字段结构不变）。
"""
from __future__ import annotations

VET_CORE = [
    "兽医", "动物医学", "兽药", "动物疫病", "畜牧兽医", "预防兽医", "临床兽医", "基础兽医",
    "兽医博士", "兽医学院", "动物医学院", "动物科技学院", "动物科学", "动物营养", "动物药学",
    "动物医学与生物安全", "兽医研究所", "动物卫生", "动物检疫", "动物疫控", "人兽共患",
    "獸醫", "動物醫學",
]
VET_BROAD = [
    "畜牧", "畜禽", "生猪", "奶牛", "家禽", "水产", "养殖", "饲料", "宠物", "实验动物",
    "试验动物", "生物安全", "动医", "动科", "农牧", "牧业", "疫苗", "动物医院", "动物生物",
    "动物遗传", "动物繁殖", "反刍", "小动物", "兽用", "兽药", "家畜", "动物",
    "生物医学", "生物医药", "生物技术", "生物工程", "生命科学", "生物制品", "免疫学",
    "微生物学", "分子生物学", "细胞生物学", "基因编辑", "细胞治疗", "抗体", "诊断试剂",
    "ivd", "动物实验", "临床监查", "生物统计", "药品注册", "cro", "glp", "公共卫生",
    "食品安全", "检验检疫", "药理", "毒理", "疫苗研发", "比较医学", "模式动物",
    "veterinary", "animal health", "animal science", "livestock", "poultry", "swine",
]
AGRI_ORG = [
    "农业", "农林", "农科", "农学", "农业大学", "农学院", "农村", "乡村振兴", "种植", "作物",
    "果树", "园艺", "畜牧", "兽医", "动物", "牧业", "农牧", "兽药", "生物科技", "生物医药",
    "生物医学", "生物技术", "生命科学", "免疫学", "微生物", "动物实验", "实验动物", "诊断试剂",
    "疫苗", "饲料", "食品", "海大", "温氏", "牧原", "新希望", "正大", "大北农",
    "双胞胎", "德康", "瑞鹏", "硕腾", "勃林格", "中牧", "普莱柯", "金宇", "礼蓝", "铁骑力士",
]
RECRUIT = [
    "招聘", "引进", "诚聘", "诚招", "招募", "招录", "选聘", "聘用", "岗位", "博士后",
    "专任教师", "科研助理", "拟聘", "录用", "高层次人才", "校园招聘", "校招", "人才引进",
    "公开招聘", "人才", "事业编", "编制",
]
NEGATIVE = [
    "面试技巧", "面试全攻略", "通关指南", "面试攻略", "离职送外卖", "娱乐", "明星", "带货",
    "八卦", "情感", "小说", "游戏", "彩票", "股票", "理财", "旅游攻略", "美食",
]
NON_VET_ORG = [
    "交通职业", "食品药品职业", "石油化工", "中医药大学", "医学高等专科", "师范", "财经",
    "工商职业", "理工职业", "科技职业", "技师学院", "职业技术学院", "小学", "中学", "幼儿园",
]


def _hit(words: list[str], text: str) -> list[str]:
    low = text.lower()
    return [w for w in words if (w.lower() in low if w.isascii() else w in text)]


def review(title: str, content: str, unit: str = "", site: str = "",
           channel: str = "", origin: str = "", category: str = "", kind: str = "") -> dict:
    """返回 {verdict, category, score, reasons}。"""
    title = title or ""
    content = content or ""
    unit = unit or ""
    site = site or ""
    text = title + "\n" + content[:6000]
    reasons: list[str] = []
    score = 0

    core_title = _hit(VET_CORE, title)
    core_text = _hit(VET_CORE, text)
    broad_title = _hit(VET_BROAD, title)
    broad_text = _hit(VET_BROAD, text)
    recruit_title = _hit(RECRUIT, title)
    recruit_text = _hit(RECRUIT, text[:500])
    org_title = _hit(AGRI_ORG, title + " " + unit)
    neg_hit = _hit(NEGATIVE, title)

    if core_title:
        score += 70
        reasons.append("标题命中兽医核心词：%s" % "、".join(core_title[:3]))
    elif core_text:
        score += 55
        reasons.append("正文命中兽医核心词：%s" % "、".join(core_text[:3]))
    elif broad_title:
        score += 55
        reasons.append("标题命中动物/畜牧词：%s" % "、".join(broad_title[:3]))
    elif broad_text:
        score += 35
        reasons.append("正文命中动物/畜牧词：%s" % "、".join(broad_text[:3]))

    if recruit_title:
        score += 15
        reasons.append("标题有招聘意图：%s" % "、".join(recruit_title[:3]))
    elif recruit_text or kind == "岗位" or category in ("job", "academic", "soe", "lab"):
        score += 5
        reasons.append("正文/类别含招聘语义")

    if org_title and not (core_title or core_text or broad_title or broad_text):
        score += 25
        reasons.append("单位/标题属涉农机构：%s" % "、".join(org_title[:3]))
        if recruit_title:
            score += 15
            reasons.append("涉农单位明确招聘，纳入有效线索")

    if channel == "微信公众号" or origin == "wechat":
        reasons.append("来源为微信公众号原文（已做账号核验）")

    non_vet = _hit(NON_VET_ORG, title + " " + unit)
    if non_vet and not (core_title or core_text):
        score -= 25
        reasons.append("非涉农机构且无兽医词：%s" % "、".join(non_vet[:2]))

    if neg_hit:
        score -= 50
        reasons.append("命中无关内容模板词：%s" % "、".join(neg_hit[:2]))

    if not core_text and not broad_text and not org_title:
        reasons.append("全文未发现兽医/动物/涉农线索")
    if not recruit_text and kind != "岗位":
        reasons.append("未见明确招聘/岗位意图")

    score = max(0, min(100, score))
    has_intent = bool(recruit_title or recruit_text or kind == "岗位"
                      or category in ("job", "academic", "soe", "lab"))
    if score >= 55:
        verdict = "有效"
        if not has_intent:
            cat = "兽医资讯"
        else:
            cat = "兽医招聘" if core_title or core_text or broad_title else "涉农招聘"
    elif score >= 35:
        verdict = "待复核"
        cat = "弱相关/需人工确认"
        reasons.insert(0, "判为待复核：相关性线索不足，需人工确认")
    else:
        verdict = "无关"
        cat = "非兽医求职内容"
        if neg_hit:
            cause = "命中无关内容模板词：%s" % "、".join(neg_hit[:2])
        elif non_vet:
            cause = "非涉农机构且无兽医词：%s" % "、".join(non_vet[:2])
        else:
            cause = "未命中兽医/动物/涉农相关性线索"
        reasons.insert(0, "判为无关：" + cause)

    return {"verdict": verdict, "category": cat, "score": score, "reasons": reasons}
