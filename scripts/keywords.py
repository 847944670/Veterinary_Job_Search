#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""元宝搜索关键词矩阵（兽医博士就业信息收集）

设计原则：
1. 按「岗位 / 高校院所 / 国企民企 / 外企 / 实验室 / 薪资 / 任职要求 / 口碑 / 城市」分层，
   每一层回答一个明确的分析问题，而不是堆砌同义词。
2. 每条 QuerySpec 自带调用参数：岗位类用短时效（信息新鲜度决定价值），
   口碑/薪资类用长时效（经历需要时间沉淀），学术类可加 Industry 垂直过滤。
3. 优先级 P0/P1/P2 控制采集批次：MVP 先跑 P0（约 30 条），全量跑 P0+P1+P2。
4. 参数取值全部来自 docs/元宝搜索接入报告.md 的实测结论：
   general 版 Site 失效、Mode/Deeplinks 不可用、Cnt∈{10,20,30,40,50}、Freshness 精确生效。

用法：
    python scripts/keywords.py --list                      # 查看全部查询
    python scripts/keywords.py --list --priority P0        # 只看 MVP 批次
    python scripts/keywords.py --export                    # 导出 JSON 供采集脚本消费
    python scripts/keywords.py --stats                     # 查看矩阵统计
    python scripts/keywords.py --payloads --priority P0    # 输出可直接传给 SearchPro 的 payload
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "queries"

# ---------------------------------------------------------------- 数据结构


@dataclass(frozen=True)
class QuerySpec:
    """一条搜索查询及其调用参数。"""

    id: str
    query: str
    category: str
    priority: str = "P1"                 # P0=必跑（MVP）/ P1=补充 / P2=扩展
    cnt: int = 20
    freshness: str | None = None         # 实测精确生效：d7/m3/y2/日期区间
    industry: str | None = None          # acad/news/gov/finance
    need_content: bool = True            # 实测：开启后正文从 ~900 字提升到 ~1400 字
    note: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)

    def to_payload(self) -> dict:
        """生成可直接传给 SearchPro 的 payload。"""
        p: dict = {"Query": self.query, "Cnt": self.cnt}
        if self.freshness:
            p["Freshness"] = self.freshness
        if self.industry:
            p["Industry"] = self.industry
        if self.need_content:
            p["NeedContent"] = True
        return p


def _q(qid: str, query: str, category: str, priority: str,
       cnt: int = 20, freshness: str | None = None,
       industry: str | None = None, note: str = "",
       tags: tuple[str, ...] = ()) -> QuerySpec:
    return QuerySpec(qid, query, category, priority, cnt, freshness, industry, True, note, tags)


# ---------------------------------------------------------------- 关键词矩阵

# P0 = MVP 必跑（覆盖全部维度，约 30 条）
# P1 = 补充细分（机构名、具体岗位族）
# P2 = 长尾扩展（城市交叉、细分口碑）

SEEDS: list[QuerySpec] = [
    # ---------- 1. 岗位核心（job）----------
    _q("job_01", "兽医博士 就业", "job", "P0", 50, "y1", note="基础大盘", tags=("通用",)),
    _q("job_02", "兽医博士 招聘", "job", "P0", 50, "m6", note="在招岗位主源", tags=("通用",)),
    _q("job_03", "兽医博士 秋招 校招", "job", "P0", 30, "m6", tags=("应届",)),
    _q("job_04", "兽医博士 社招 人才招聘", "job", "P1", 20, "m6", tags=("社招",)),
    _q("job_05", "临床兽医博士 招聘", "job", "P0", 20, "y1", tags=("临床",)),
    _q("job_06", "预防兽医博士 就业", "job", "P0", 20, "y1", tags=("预防",)),
    _q("job_07", "基础兽医博士 招聘", "job", "P1", 20, "y1", tags=("基础",)),
    _q("job_08", "兽医学博士 科研岗 招聘", "job", "P0", 30, "m6", tags=("科研",)),
    _q("job_09", "兽药 博士 研发岗 招聘", "job", "P1", 20, "m6", tags=("研发",)),
    _q("job_10", "宠物医院 博士 招聘", "job", "P1", 20, "y1", tags=("临床", "宠物")),
    _q("job_11", "执业兽医师 博士 岗位", "job", "P2", 20, "y1", tags=("执业",)),
    _q("job_12", "兽医 博士 人才招聘 2026", "job", "P2", 30, "y1", tags=("通用",)),

    # ---------- 2. 高校与院所（academic）----------
    _q("aca_01", "兽医 博士 人才引进 安家费", "academic", "P0", 50, "y2", note="高校政策主源"),
    _q("aca_02", "兽医 博士 高校 教师 招聘", "academic", "P0", 30, "y1"),
    _q("aca_03", "动物医学学院 博士 人才引进", "academic", "P0", 30, "y2"),
    _q("aca_04", "兽医学 博士后 招聘 待遇", "academic", "P0", 30, "y2", tags=("博后",)),
    _q("aca_05", "农科院 兽医 博士 招聘", "academic", "P0", 30, "y2", tags=("院所",)),
    _q("aca_06", "中国农业科学院 兰州兽医研究所 人才引进", "academic", "P1", 20, "y2", tags=("院所",)),
    _q("aca_07", "中国农业科学院 哈尔滨兽医研究所 博士", "academic", "P1", 20, "y2", tags=("院所",)),
    _q("aca_08", "兽医 博士 非升即走 考核", "academic", "P1", 20, "y2", tags=("口碑", "高校")),
    _q("aca_09", "兽医学科 带头人 博士 引进", "academic", "P2", 20, "y2", tags=("高层次",)),
    _q("aca_10", "兽医博士 高校 科研启动费", "academic", "P1", 20, "y2", tags=("薪资", "高校")),

    # ---------- 3. 国企 / 民企（soe）----------
    _q("soe_01", "温氏 博士 招聘 兽医", "soe", "P0", 20, "y1", tags=("头部企业",)),
    _q("soe_02", "牧原 兽医 博士 招聘", "soe", "P0", 20, "y1", tags=("头部企业",)),
    _q("soe_03", "新希望 兽医 博士 招聘", "soe", "P1", 20, "y1", tags=("头部企业",)),
    _q("soe_04", "中牧股份 博士 招聘", "soe", "P1", 20, "y2", tags=("国企",)),
    _q("soe_05", "生物股份 博士 研发 招聘", "soe", "P1", 20, "y1", tags=("动保",)),
    _q("soe_06", "普莱柯 博士 招聘", "soe", "P1", 20, "y2", tags=("动保",)),
    _q("soe_07", "金宇生物 博士 招聘", "soe", "P2", 20, "y2", tags=("动保",)),
    _q("soe_08", "瑞普生物 博士 招聘", "soe", "P2", 20, "y2", tags=("动保",)),
    _q("soe_09", "动保企业 博士 薪资待遇", "soe", "P0", 30, "y2", tags=("薪资",)),
    _q("soe_10", "国企 兽医 博士 招聘 编制", "soe", "P2", 20, "y2", tags=("国企", "编制")),

    # ---------- 4. 外企（foreign）----------
    _q("for_01", "勃林格殷格翰 兽医 博士 招聘", "foreign", "P0", 20, "y2", tags=("外企",)),
    _q("for_02", "硕腾 Zoetis 中国 博士 招聘", "foreign", "P0", 20, "y2", tags=("外企",)),
    _q("for_03", "默沙东动保 博士 招聘 中国", "foreign", "P1", 20, "y2", tags=("外企",)),
    _q("for_04", "礼蓝 Elanco 中国 博士 招聘", "foreign", "P1", 20, "y2", tags=("外企",)),
    _q("for_05", "IDEXX 中国 博士 招聘", "foreign", "P1", 20, "y2", tags=("外企", "诊断")),
    _q("for_06", "诗华 Ceva 中国 博士 招聘", "foreign", "P2", 20, "y2", tags=("外企",)),
    _q("for_07", "动保外企 博士 面试 经验", "foreign", "P0", 30, "y2", tags=("口碑", "外企")),
    _q("for_08", "外企 兽医 博士 薪资 福利", "foreign", "P1", 20, "y2", tags=("薪资", "外企")),

    # ---------- 5. 实验室 / 科研平台（lab）----------
    _q("lab_01", "兽医生物技术国家重点实验室 博士", "lab", "P1", 20, "y2", tags=("重点实验室",)),
    _q("lab_02", "OIE 参考实验室 博士 招聘", "lab", "P2", 20, "y2", tags=("国际组织",)),
    _q("lab_03", "动物疫病 实验室 博士 科研岗", "lab", "P0", 30, "y1", tags=("科研",)),
    _q("lab_04", "兽医 疫苗研发 博士 招聘", "lab", "P1", 20, "y1", tags=("研发",)),
    _q("lab_05", "兽药 研发 博士 岗位 待遇", "lab", "P1", 20, "y2", tags=("研发", "薪资")),
    _q("lab_06", "博士后 兽医 科研 待遇 出站", "lab", "P2", 20, "y2", tags=("博后",)),

    # ---------- 6. 薪资待遇（comp）----------
    _q("cmp_01", "兽医博士 薪资 待遇", "compensation", "P0", 50, "y2", note="薪资主源，实测正文均值 1032 字"),
    _q("cmp_02", "兽医博士 年薪 多少", "compensation", "P0", 30, "y2"),
    _q("cmp_03", "兽医博士 安家费 待遇", "compensation", "P0", 30, "y2", tags=("高校",)),
    _q("cmp_04", "兽医博士 科研启动费 多少", "compensation", "P1", 20, "y2", tags=("高校",)),
    _q("cmp_05", "兽医博士 编制 待遇", "compensation", "P0", 30, "y2", tags=("编制",)),
    _q("cmp_06", "兽医博士 总包 收入", "compensation", "P1", 20, "y2", tags=("口径",)),
    _q("cmp_07", "高校 兽医博士 待遇 年薪", "compensation", "P1", 20, "y2", tags=("高校",)),
    _q("cmp_08", "兽医博士 薪资 真实", "compensation", "P2", 20, "y2", tags=("口碑",)),

    # ---------- 7. 任职要求（requirement）----------
    _q("req_01", "兽医博士 任职要求", "requirement", "P0", 30, "y2"),
    _q("req_02", "兽医博士 论文要求 高校", "requirement", "P1", 20, "y2", tags=("高校",)),
    _q("req_03", "兽医 博士 执业兽医资格证 要求", "requirement", "P1", 20, "y2", tags=("证书",)),
    _q("req_04", "兽医博士 岗位 专业要求", "requirement", "P1", 20, "y1"),
    _q("req_05", "兽医研发 博士 经验要求", "requirement", "P2", 20, "y2", tags=("研发",)),
    _q("req_06", "兽医博士 年龄限制 招聘", "requirement", "P2", 20, "y2"),

    # ---------- 8. 口碑 / 经历（reputation）----------
    # 实测：泛化 query 能捞到今日头条/新浪/中国农网的真实经历帖，是 UGC 主源
    _q("rep_01", "兽医博士 就业 后悔", "reputation", "P0", 30, "y2", tags=("负面",)),
    _q("rep_02", "兽医博士 劝退", "reputation", "P0", 30, "y2", tags=("负面",)),
    _q("rep_03", "兽医博士 生存现状", "reputation", "P0", 30, "y2", tags=("真实",)),
    _q("rep_04", "兽医博士 转行 经历", "reputation", "P0", 30, "y2", tags=("转行",)),
    _q("rep_05", "兽医博士 工作体验 分享", "reputation", "P1", 30, "y2"),
    _q("rep_06", "兽医博士 真实待遇 经历", "reputation", "P1", 30, "y2", tags=("薪资",)),
    _q("rep_07", "动保企业 博士 工作体验", "reputation", "P1", 20, "y2", tags=("企业",)),
    _q("rep_08", "农科院 博士 工作体验 待遇", "reputation", "P1", 20, "y2", tags=("院所",)),
    _q("rep_09", "兽医博士 非升即走 压力", "reputation", "P1", 20, "y2", tags=("高校", "负面")),
    _q("rep_10", "兽医博士 职业发展 前景", "reputation", "P2", 20, "y2"),
    _q("rep_11", "学兽医 博士 值不值", "reputation", "P2", 20, "y2", tags=("决策",)),
    _q("rep_12", "兽医博士 毕业 去向 薪酬", "reputation", "P2", 30, "y2", tags=("去向",)),
    _q("rep_13", "兽医 读博 就业 经验贴", "reputation", "P2", 20, "y2", tags=("经验贴",)),
    _q("rep_14", "兽医博士 入职 一年 感受", "reputation", "P2", 20, "y2", tags=("经验贴",)),

    # ---------- 9. 同义学科词（syn：兽医 / 动物医学 / 畜牧兽医 / 实验动物等）----------
    _q("syn_01", "动物医学 博士 招聘", "job", "P0", 50, "m6", note="同义学科主词", tags=("动物医学",)),
    _q("syn_02", "兽医学博士 招聘 2026", "job", "P0", 40, "m6", tags=("兽医学",)),
    _q("syn_03", "畜牧兽医 博士 招聘", "job", "P0", 30, "m6", tags=("畜牧兽医",)),
    _q("syn_04", "兽医公共卫生 博士 招聘", "job", "P0", 30, "y1", tags=("兽医公共卫生",)),
    _q("syn_05", "实验动物 博士 招聘", "job", "P0", 30, "y1", tags=("实验动物",)),
    _q("syn_06", "动物科学 博士 招聘 高薪", "job", "P1", 30, "m6", tags=("动物科学",)),
    _q("syn_07", "动物药学 博士 招聘", "job", "P1", 20, "y1", tags=("动物药学",)),
    _q("syn_08", "兽医生物制品 博士 招聘", "job", "P1", 20, "y1", tags=("兽医生物制品",)),
    _q("syn_09", "预防兽医学 博士 招聘", "job", "P1", 30, "y1", tags=("预防兽医",)),
    _q("syn_10", "临床兽医学 博士 招聘", "job", "P1", 30, "y1", tags=("临床兽医",)),
    _q("syn_11", "基础兽医学 博士 招聘", "job", "P1", 20, "y1", tags=("基础兽医",)),
    _q("syn_12", "畜牧兽医研究所 博士 招聘", "academic", "P1", 20, "y1", tags=("院所",)),
    _q("syn_13", "动物疫病预防控制中心 博士 招聘", "academic", "P1", 20, "y1", tags=("疫控",)),
    _q("syn_14", "海关 动物检疫 博士 招聘", "academic", "P1", 20, "y1", tags=("检疫",)),
    _q("syn_15", "实验动物中心 博士 技术岗", "academic", "P1", 20, "y1", tags=("实验动物",)),
    _q("syn_16", "比较医学 博士 招聘", "job", "P2", 20, "y2", tags=("比较医学",)),
    _q("syn_17", "模式动物 博士 招聘", "job", "P2", 20, "y2", tags=("模式动物",)),
    _q("syn_18", "动物医学院 博士 教师 招聘", "academic", "P1", 30, "y1", tags=("高校",)),
    _q("syn_19", "兽医学院 高层次人才 招聘", "academic", "P2", 20, "y2", tags=("高层次",)),
    _q("syn_20", "动物医学 博士后 招聘 待遇", "academic", "P2", 30, "y2", tags=("博后",)),

    # ---------- 10. 生物医学 / 生物医药 / 生命科学交叉（biomed）----------
    _q("bio_01", "生物医学 博士 招聘 2026", "biomed", "P0", 40, "m6", note="生物医学交叉主词", tags=("生物医学",)),
    _q("bio_02", "生物医药 博士 招聘 2026", "biomed", "P0", 40, "m6", tags=("生物医药",)),
    _q("bio_03", "疫苗研发 博士 招聘", "biomed", "P0", 30, "m6", tags=("疫苗",)),
    _q("bio_04", "抗体研发 博士 招聘", "biomed", "P0", 30, "m6", tags=("抗体",)),
    _q("bio_05", "兽药研发 博士 招聘 2026", "biomed", "P0", 30, "m6", tags=("兽药",)),
    _q("bio_06", "免疫学 博士 招聘", "biomed", "P0", 30, "y1", tags=("免疫",)),
    _q("bio_07", "诊断试剂 博士 招聘", "biomed", "P1", 20, "m6", tags=("诊断",)),
    _q("bio_08", "微生物学 博士 招聘", "biomed", "P1", 20, "y1", tags=("微生物",)),
    _q("bio_09", "分子生物学 博士 招聘", "biomed", "P1", 20, "y1", tags=("分子生物",)),
    _q("bio_10", "生物技术 博士 招聘 研发", "biomed", "P1", 20, "y1", tags=("生物技术",)),
    _q("bio_11", "动物保健品 研发 博士 招聘", "biomed", "P1", 20, "m6", tags=("动保",)),
    _q("bio_12", "宠物医疗 博士 招聘", "biomed", "P1", 20, "y1", tags=("宠物",)),
    _q("bio_13", "宠物医生 博士 招聘", "biomed", "P1", 20, "y1", tags=("宠物",)),
    _q("bio_14", "CRO 博士 招聘 生物医药", "biomed", "P2", 20, "y2", tags=("CRO",)),
    _q("bio_15", "临床监查 博士 招聘", "biomed", "P2", 20, "y2", tags=("临床",)),
    _q("bio_16", "药品注册 博士 招聘 生物", "biomed", "P2", 20, "y2", tags=("注册",)),
    _q("bio_17", "生物统计 博士 招聘", "biomed", "P2", 20, "y2", tags=("生物统计",)),
    _q("bio_18", "细胞治疗 博士 招聘", "biomed", "P2", 20, "y2", tags=("细胞",)),
    _q("bio_19", "基因编辑 博士 招聘", "biomed", "P2", 20, "y2", tags=("基因",)),
    _q("bio_20", "mRNA 疫苗 博士 招聘", "biomed", "P2", 20, "y2", tags=("mRNA",)),
    _q("bio_21", "动物实验 博士 招聘", "biomed", "P1", 20, "y1", tags=("动物实验",)),
    _q("bio_22", "GLP 机构 博士 招聘", "biomed", "P2", 20, "y2", tags=("GLP",)),
    _q("bio_23", "饲料研发 博士 招聘", "biomed", "P1", 20, "y1", tags=("饲料",)),
    _q("bio_24", "养殖企业 博士 管培生 招聘", "biomed", "P1", 20, "y1", tags=("养殖",)),
    _q("bio_25", "农牧 博士 管培生 招聘", "biomed", "P1", 20, "y1", tags=("农牧",)),
    _q("bio_26", "食品安全 博士 招聘 检测", "biomed", "P2", 20, "y2", tags=("食品安全",)),
    _q("bio_27", "人兽共患病 博士 招聘", "biomed", "P1", 20, "y2", tags=("人兽共患",)),
    _q("bio_28", "公共卫生 博士 招聘 兽医", "biomed", "P2", 20, "y2", tags=("公共卫生",)),
    _q("bio_29", "生物医药 博士后 招聘 广州", "biomed", "P1", 20, "y1", tags=("广州", "博后")),
    _q("bio_30", "生物医药 博士后 招聘 深圳", "biomed", "P1", 20, "y1", tags=("深圳", "博后")),

    # ---------- 11. 硕士 / 硕博（master：主要看博士和硕士）----------
    _q("ms_01", "兽医 硕士 招聘 2026", "master", "P0", 40, "m6", note="硕士岗位主词", tags=("硕士",)),
    _q("ms_02", "动物医学 硕士 招聘", "master", "P0", 40, "m6", tags=("硕士", "动物医学")),
    _q("ms_03", "畜牧兽医 硕士 招聘", "master", "P0", 30, "m6", tags=("硕士", "畜牧兽医")),
    _q("ms_04", "硕博 兽医 招聘", "master", "P0", 30, "m6", tags=("硕博",)),
    _q("ms_05", "生物医药 硕士 招聘 2026", "master", "P0", 40, "m6", tags=("硕士", "生物医药")),
    _q("ms_06", "生物医学 硕士 招聘", "master", "P0", 30, "m6", tags=("硕士", "生物医学")),
    _q("ms_07", "兽医 硕士 人才引进 高校", "master", "P0", 30, "y2", tags=("硕士", "高校")),
    _q("ms_08", "兽药研发 硕士 招聘", "master", "P0", 30, "m6", tags=("硕士", "兽药")),
    _q("ms_09", "疫苗研发 硕士 招聘", "master", "P0", 30, "m6", tags=("硕士", "疫苗")),
    _q("ms_10", "宠物医生 硕士 招聘", "master", "P0", 20, "y1", tags=("硕士", "宠物")),
    _q("ms_11", "动物科学 硕士 招聘", "master", "P1", 20, "m6", tags=("硕士", "动物科学")),
    _q("ms_12", "兽医公共卫生 硕士 招聘", "master", "P1", 20, "y1", tags=("硕士", "公共卫生")),
    _q("ms_13", "实验动物 硕士 招聘", "master", "P1", 20, "y1", tags=("硕士", "实验动物")),
    _q("ms_14", "动物营养 硕士 招聘", "master", "P1", 20, "y1", tags=("硕士", "动物营养")),
    _q("ms_15", "免疫学 硕士 招聘", "master", "P1", 20, "y1", tags=("硕士", "免疫")),
    _q("ms_16", "诊断试剂 硕士 招聘", "master", "P1", 20, "m6", tags=("硕士", "诊断")),
    _q("ms_17", "微生物 硕士 招聘 研发", "master", "P1", 20, "y1", tags=("硕士", "微生物")),
    _q("ms_18", "生物技术 硕士 招聘 研发", "master", "P1", 20, "y1", tags=("硕士", "生物技术")),
    _q("ms_19", "动保企业 硕士 招聘", "master", "P1", 20, "y1", tags=("硕士", "动保")),
    _q("ms_20", "温氏 牧原 硕士 招聘", "master", "P1", 20, "y1", tags=("硕士", "企业")),
    _q("ms_21", "动保外企 硕士 招聘", "master", "P1", 20, "y2", tags=("硕士", "外企")),
    _q("ms_22", "兽医 硕士 事业单位 招聘", "master", "P1", 30, "y1", tags=("硕士", "事业单位")),
    _q("ms_23", "兽医 硕士 编制 招聘", "master", "P1", 30, "y2", tags=("硕士", "编制")),
    _q("ms_24", "动物医学 硕士 辅导员 招聘", "master", "P1", 20, "y1", tags=("硕士", "辅导员")),
    _q("ms_25", "兽医硕士 就业 薪资", "master", "P2", 30, "y2", tags=("硕士", "薪资")),
    _q("ms_26", "兽医硕士 就业 现状", "master", "P2", 30, "y2", tags=("硕士", "口碑")),
    _q("ms_27", "动物医学硕士 薪资 待遇", "master", "P2", 30, "y2", tags=("硕士", "薪资")),
    _q("ms_28", "生物医药 硕士 薪资 待遇", "master", "P2", 30, "y2", tags=("硕士", "薪资")),
    _q("ms_29", "硕士 兽医 执业兽医 招聘", "master", "P2", 20, "y1", tags=("硕士", "执业")),
    _q("ms_30", "硕士 农牧 管培生 招聘", "master", "P2", 20, "y1", tags=("硕士", "管培生")),

    # ---------- 12. 补充薪资 / 口碑同义词 ----------
    _q("cmp_09", "动物医学博士 薪资 待遇", "compensation", "P1", 30, "y2", tags=("同义词",)),
    _q("cmp_10", "生物医药博士 薪资 待遇", "compensation", "P1", 30, "y2", tags=("生物医药",)),
    _q("cmp_11", "疫苗研发 博士 薪资", "compensation", "P1", 20, "y2", tags=("疫苗",)),
    _q("rep_15", "动物医学博士 就业 后悔", "reputation", "P2", 30, "y2", tags=("负面",)),
    _q("rep_16", "生物医药 博士 就业 现状", "reputation", "P1", 30, "y2", tags=("生物医药",)),
    _q("rep_17", "兽医博士 广州 深圳 就业", "reputation", "P1", 30, "y1", tags=("广深",)),
    _q("rep_18", "动物医学博士 就业 前景", "reputation", "P2", 30, "y2", tags=("前景",)),
]

# 城市交叉：用 P0 主查询 × 重点城市，生成长尾查询（P2）
CITIES = [
    "北京", "上海", "广州", "深圳", "南京", "杭州", "武汉", "成都", "西安",
    "杨凌", "哈尔滨", "长春", "郑州", "济南", "长沙", "苏州", "天津", "重庆",
]
CITY_TEMPLATES = ["{city} 兽医博士 招聘", "{city} 动物医学 博士 招聘", "{city} 生物医药 博士 招聘"]
CITY_MAX = 60  # 18 城市 × 3 模板 = 54 条，全部保留


def build_city_queries() -> list[QuerySpec]:
    out = []
    i = 0
    for city in CITIES:
        for tpl in CITY_TEMPLATES:
            if i >= CITY_MAX:
                return out
            i += 1
            out.append(QuerySpec(
                id="city_%02d" % i,
                query=tpl.format(city=city),
                category="city",
                priority="P2",
                cnt=20,
                freshness="y1",
                need_content=True,
                note="城市长尾，按地域分布补缺",
                tags=("城市", city),
            ))
    return out


def all_queries() -> list[QuerySpec]:
    return SEEDS + build_city_queries()


def by_priority(priority: str) -> list[QuerySpec]:
    return [s for s in all_queries() if s.priority == priority]


# ---------------------------------------------------------------- CLI


def _print_table(rows: list[QuerySpec]) -> None:
    print("%-10s %-4s %-14s %-5s %-8s %s" % ("ID", "P", "分类", "条数", "时效", "查询"))
    print("-" * 96)
    for s in rows:
        print("%-10s %-4s %-14s %-5s %-8s %s" % (
            s.id, s.priority, s.category, s.cnt, s.freshness or "-", s.query))


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="列出查询")
    ap.add_argument("--priority", choices=["P0", "P1", "P2"], help="按优先级过滤")
    ap.add_argument("--stats", action="store_true", help="统计矩阵")
    ap.add_argument("--export", action="store_true", help="导出 JSON 到 data/queries/")
    ap.add_argument("--payloads", action="store_true", help="输出 SearchPro payload")
    args = ap.parse_args()

    rows = by_priority(args.priority) if args.priority else all_queries()

    if args.stats or not any([args.list, args.export, args.payloads]):
        cat = Counter(s.category for s in all_queries())
        pri = Counter(s.priority for s in all_queries())
        print("关键词矩阵统计：共 %d 条" % len(all_queries()))
        print("\n按优先级：", dict(pri))
        print("按分类：")
        for k, v in sorted(cat.items(), key=lambda x: -x[1]):
            print("  %-16s %d" % (k, v))
        est = sum(s.cnt for s in rows)
        print("\n当前筛选 %d 条，预计返回 %d 条结果（含重复，入库前需 URL 归一化）" % (len(rows), est))
        return

    if args.list:
        _print_table(rows)
        print("\n共 %d 条" % len(rows))

    if args.export:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        path = OUT_DIR / "keywords.json"
        path.write_text(
            json.dumps([asdict(s) for s in rows], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print("已导出：%s" % path.relative_to(ROOT))

    if args.payloads:
        print(json.dumps(
            [{"id": s.id, "payload": s.to_payload()} for s in rows],
            ensure_ascii=False, indent=2,
        ))


if __name__ == "__main__":
    main()
