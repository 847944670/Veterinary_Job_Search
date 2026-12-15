#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LLM 结构化抽取：搜索结果 → normalized 层 JSONL

管道位置：
    SearchPro 原始响应(data/probe/*.json)
        → [本脚本] → data/normalized/*.jsonl
        → 人工复核 → curated 层

抽取内容（对应数据库设计）：
    1. unit        单位识别 + 消歧（aliases / 官网域名 / 城市锚点）
    2. job_posting 岗位标题 + 岗位族
    3. requirement 任职要求（拆成结构化条目）
    4. compensation 薪资（分字段 + 口径归一：首年现金 / 三年总包 + 置信度）
    5. reputation  口碑六轴（polarity -2~+2 + 证据句，绝不编造）

LLM 后端（通过环境变量或 --provider 切换）：
    - openai   : OpenAI 兼容接口（DeepSeek / Qwen / 混元 OpenAI 兼容端点）
    - hunyuan  : 腾讯云 API 3.0 签名（复用 yuanbao_search.py 的 TC3 签名）
    - mock     : 内置规则抽取，无需 key，用于跑通管道 / 单元测试

配置（写进 .env）：
    LLM_PROVIDER=deepseek
    LLM_BASE_URL=https://api.deepseek.com
    LLM_API_KEY=sk-xxxx
    LLM_MODEL=deepseek-chat

用法：
    python scripts/extract.py --selftest                      # 自测核心函数，无需 key
    python scripts/extract.py --input data/probe/1215_205959_minimal.json --provider mock
    python scripts/extract.py --input data/probe/1215_205959_minimal.json --limit 3
    python scripts/extract.py --input-dir data/probe --output data/normalized/all.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
OUT_DIR = ROOT / "data" / "normalized"

# ---------------------------------------------------------------- 配置


def load_env() -> None:
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


# ---------------------------------------------------------------- 单位消歧

# 常见单位别名库：key 为标准名，value 为别名/关键词列表
# 消歧逻辑：长度优先匹配 + 城市锚点 + LLM 兜底
UNIT_ALIASES: dict[str, dict] = {
    "中国农业科学院哈尔滨兽医研究所": {
        "aliases": ["哈尔滨兽医研究所", "哈兽研", "中国农科院哈尔滨兽医研究所", "农业农村部动物疫病防控"],
        "city": "哈尔滨", "unit_type": "科研院所",
    },
    "中国农业科学院兰州兽医研究所": {
        "aliases": ["兰州兽医研究所", "兰兽研", "中国农科院兰州兽医研究所", "中国农业科学院兰州兽医研究所"],
        "city": "兰州", "unit_type": "科研院所",
    },
    "中国农业科学院北京畜牧兽医研究所": {
        "aliases": ["北京畜牧兽医研究所", "中国农科院北京牧医所", "畜牧兽医研究所"],
        "city": "北京", "unit_type": "科研院所",
    },
    "中国农业大学动物医学院": {
        "aliases": ["中国农业大学动物医学院", "中国农大动物医学院", "CAU动物医学院"],
        "city": "北京", "unit_type": "高校",
    },
    "南京农业大学动物医学院": {
        "aliases": ["南京农业大学动物医学院", "南农动物医学院"],
        "city": "南京", "unit_type": "高校",
    },
    "西北农林科技大学动物医学院": {
        "aliases": ["西北农林科技大学动物医学院", "西农动物医学院"],
        "city": "杨凌", "unit_type": "高校",
    },
    "华中农业大学动物医学院": {
        "aliases": ["华中农业大学动物医学院", "华农动物医学院"],
        "city": "武汉", "unit_type": "高校",
    },
    "华南农业大学兽医学院": {
        "aliases": ["华南农业大学兽医学院", "华农兽医学院"],
        "city": "广州", "unit_type": "高校",
    },
    "扬州大学兽医学院": {
        "aliases": ["扬州大学兽医学院", "扬大兽医学院"],
        "city": "扬州", "unit_type": "高校",
    },
    "勃林格殷格翰（中国）": {
        "aliases": ["勃林格殷格翰", "Boehringer Ingelheim", "BI中国", "勃林格"],
        "city": "上海", "unit_type": "外企",
    },
    "硕腾（中国）": {
        "aliases": ["硕腾", "Zoetis", "辉瑞动物保健", "硕腾中国"],
        "city": "上海", "unit_type": "外企",
    },
    "默沙东动物保健（中国）": {
        "aliases": ["默沙东动保", "MSD Animal Health", "默沙东动物保健"],
        "city": "上海", "unit_type": "外企",
    },
    "礼蓝（中国）": {
        "aliases": ["礼蓝", "Elanco", "礼蓝动保"],
        "city": "上海", "unit_type": "外企",
    },
    "IDEXX 中国": {
        "aliases": ["IDEXX", "爱德士", "IDEXX中国"],
        "city": "上海", "unit_type": "外企",
    },
    "温氏食品集团股份有限公司": {
        "aliases": ["温氏股份", "温氏集团", "广东温氏", "温氏食品"],
        "city": "云浮", "unit_type": "民企",
    },
    "牧原食品股份有限公司": {
        "aliases": ["牧原股份", "牧原集团", "牧原食品", "牧原"],
        "city": "南阳", "unit_type": "民企",
    },
    "新希望六和股份有限公司": {
        "aliases": ["新希望六和", "新希望集团", "新希望股份"],
        "city": "成都", "unit_type": "民企",
    },
    "中牧实业股份有限公司": {
        "aliases": ["中牧股份", "中牧实业", "中国牧工商"],
        "city": "北京", "unit_type": "国企",
    },
    "内蒙古生物药品厂有限责任公司": {
        "aliases": ["生物股份", "金宇生物", "内蒙古生物药品厂"],
        "city": "呼和浩特", "unit_type": "民企",
    },
    "普莱柯生物工程股份有限公司": {
        "aliases": ["普莱柯", "普莱柯生物", "洛阳普莱柯"],
        "city": "洛阳", "unit_type": "民企",
    },
    "天津瑞普生物技术股份有限公司": {
        "aliases": ["瑞普生物", "瑞普生物股份", "天津瑞普"],
        "city": "天津", "unit_type": "民企",
    },
}


def resolve_unit(name: str, text: str = "") -> dict:
    """单位消歧：别名匹配 → 城市锚点校验 → 返回标准化单位。

    注意：只做「高置信匹配」，模糊情况返回 needs_review=True 交给人工，
    绝不强行挂到错误 unit_id 上。
    """
    if not name:
        return {"canonical": "", "matched": False, "needs_review": True, "reason": "空单位名"}
    candidates = []
    n = name.strip()
    for canonical, meta in UNIT_ALIASES.items():
        score = 0
        if canonical == n:
            score = 100
        else:
            for a in meta["aliases"]:
                if a == n:
                    score = 90
                elif a in n or n in a:
                    score = max(score, 70)
        if score:
            candidates.append((score, canonical, meta))
    if not candidates:
        return {"canonical": n, "matched": False, "needs_review": True,
                "reason": "别名库未命中", "raw_name": n}
    candidates.sort(key=lambda x: -x[0])
    score, canonical, meta = candidates[0]
    # 城市锚点校验：正文里若出现该单位城市，增强置信；出现其他明确城市则降级
    city = meta.get("city", "")
    city_ok = bool(city and city in text)
    if score >= 90 and (city_ok or not city):
        return {"canonical": canonical, "matched": True, "needs_review": False,
                "unit_type": meta.get("unit_type"), "city": city, "score": score}
    return {"canonical": canonical, "matched": True, "needs_review": True,
            "unit_type": meta.get("unit_type"), "city": city, "score": score,
            "reason": "别名部分匹配或城市锚点缺失"}


# ---------------------------------------------------------------- 薪资归一化

MONEY_UNITS = {"万": 10000, "w": 10000, "千": 1000, "k": 1000, "元": 1}


def _num(s: str) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def parse_money(expr: str) -> float | None:
    """解析 '30万' / '25w' / '8k' / '12000元' 为元数。"""
    if not expr:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*([万w千k元]?)", expr.strip().lower())
    if not m:
        return None
    v = _num(m.group(1))
    if v is None:
        return None
    unit = m.group(2) or "元"
    return v * MONEY_UNITS.get(unit, 1)


def normalize_salary(raw_text: str, fields: dict | None = None) -> dict:
    """薪资口径归一：拆字段 → 计算首年现金 / 三年总包 → 标注置信度。

    核心原则（对应数据库设计）：
    - 原文的「总包 30 万」不可直接比较，必须拆成月度+年终+签字费+安家费+房补+科研启动费
    - 科研启动费不计入现金收入（单独列示）
    - 保留 raw_text 原文和 confidence，展示时永远标口径
    """
    fields = fields or {}
    t = (raw_text or "").lower()
    out: dict[str, Any] = {
        "base_monthly": None, "months_per_year": None, "annual_bonus": None,
        "signing_bonus": None, "housing_allowance": None, "research_startup": None,
        "other_cash": None, "has_bianzhi": None,
        "first_year_cash": None, "three_year_total": None,
        "raw_text": (raw_text or "")[:500], "confidence": "low", "warnings": [],
    }

    # 1) 优先采用 LLM 已结构化的字段
    for k in ("base_monthly", "months_per_year", "annual_bonus", "signing_bonus",
              "housing_allowance", "research_startup", "other_cash"):
        v = fields.get(k)
        if v is not None:
            out[k] = _num(str(v)) if not isinstance(v, (int, float)) else float(v)

    # 2) 规则补全：月薪 / 年薪 / 安家费 / 科研启动费 / 签字费
    if out["base_monthly"] is None:
        m = re.search(r"(?:月薪|月工资|base|每月)\s*[:：]?\s*(\d+(?:\.\d+)?\s*[万w千k]?)", t)
        if m:
            out["base_monthly"] = parse_money(m.group(1))
    if out["annual_bonus"] is None:
        m = re.search(r"(?:年终|年终奖|年度绩效)\s*[:：]?\s*(\d+(?:\.\d+)?\s*[万w千k]?)", t)
        if m:
            out["annual_bonus"] = parse_money(m.group(1))
    if out["signing_bonus"] is None:
        m = re.search(r"(?:签字费|签约费)\s*[:：]?\s*(\d+(?:\.\d+)?\s*[万w千k]?)", t)
        if m:
            out["signing_bonus"] = parse_money(m.group(1))
    if out["housing_allowance"] is None:
        m = re.search(r"(?:安家费|房补|住房补贴)\s*[:：]?\s*(\d+(?:\.\d+)?\s*[万w千k]?)", t)
        if m:
            out["housing_allowance"] = parse_money(m.group(1))
    if out["research_startup"] is None:
        m = re.search(r"(?:科研启动费|科研经费|启动资金)\s*[:：]?\s*(\d+(?:\.\d+)?\s*[万w千k]?)", t)
        if m:
            out["research_startup"] = parse_money(m.group(1))
    if out["months_per_year"] is None:
        m = re.search(r"(\d{1,2})\s*薪", t)
        if m:
            v = _num(m.group(1))
            if v and 10 <= v <= 18:
                out["months_per_year"] = v
    if out["has_bianzhi"] is None:
        if re.search(r"(有编制|入编|事业编|编制内)", t):
            out["has_bianzhi"] = True
        elif re.search(r"(无编制|非编|编外|劳务派遣|非升即走)", t):
            out["has_bianzhi"] = False

    # 3) 未拆分的「年薪/总包 X 万」→ 作为年度现金总额占位（confidence 降级）
    annual_total = None
    if out["base_monthly"] is None:
        m = re.search(r"(?:年薪|税前年薪|总包|年收入|待遇)\s*[:：]?\s*(\d+(?:\.\d+)?\s*[万w千k]?)", t)
        if m:
            annual_total = parse_money(m.group(1))

    # 4) 口径计算
    months = out["months_per_year"] or 12
    if out["base_monthly"] is not None:
        base_annual = out["base_monthly"] * months
    elif annual_total is not None:
        base_annual = annual_total
        out["warnings"].append("仅从年薪/总包原文推断，未拆出月薪，口径受限")
    else:
        base_annual = None

    if base_annual is not None:
        # 首年现金 = 年薪 + 年终 + 签字费 + 安家费 + 房补 + 其他现金
        fy = base_annual
        for k in ("annual_bonus", "signing_bonus", "housing_allowance", "other_cash"):
            if out[k] is not None:
                fy += out[k]
        out["first_year_cash"] = round(fy, 2)
        # 三年总包 = 首年现金 + 后两年常规现金（不含一次性签字费/安家费）
        recurring = base_annual + (out["annual_bonus"] or 0)
        out["three_year_total"] = round(fy + recurring * 2, 2)
        # 置信度：拆出月薪且有多个字段 = high；仅年薪 = medium；规则推断 = low
        detail = sum(1 for k in ("base_monthly", "annual_bonus", "signing_bonus",
                                 "housing_allowance") if out[k] is not None)
        if out["base_monthly"] is not None and detail >= 2:
            out["confidence"] = "high"
        elif out["base_monthly"] is not None or annual_total is not None:
            out["confidence"] = "medium"
    else:
        out["warnings"].append("未识别到可用薪资数字")

    # 科研启动费明确不计入现金
    if out["research_startup"] is not None:
        out["warnings"].append("科研启动费已单列，不计入首年现金/三年总包")
    return out


# ---------------------------------------------------------------- LLM Prompt

SYSTEM_PROMPT = """你是兽医博士就业信息抽取器。从给定文本中抽取结构化信息，只使用文本中明确出现的内容，绝不编造、绝不推测。

输出严格的 JSON（不要 markdown 代码块，不要解释文字），结构如下：
{
  "unit_name": "单位全称（按原文，不要自行补全）",
  "job_title": "岗位标题（按原文）",
  "job_family": "科研/教学/临床/研发/管理/博后/其他",
  "discipline": ["学科方向，如 预防兽医学、临床兽医学、基础兽医学、动物营养"],
  "city": "工作城市（原文明确出现才填）",
  "education_required": "博士/硕士/本科/未提及",
  "requirements": [
    {"category": "学历/专业/论文/经历/证书/年龄/其他", "content": "原文要求句", "is_hard": true}
  ],
  "salary": {
    "text": "薪资原文片段（保留原话）",
    "base_monthly": null, "months_per_year": null, "annual_bonus": null,
    "signing_bonus": null, "housing_allowance": null, "research_startup": null,
    "has_bianzhi": null
  },
  "experience": {
    "is_firsthand": true,
    "year": null,
    "summary": "经历概述（≤80字，只写原文明确内容）"
  },
  "reputation": [
    {"axis": "薪资兑现/工作强度/成长空间/管理氛围/稳定性/专业匹配",
     "polarity": 0, "evidence": "原文证据句，必须逐字摘自文本"}
  ],
  "is_job_posting": true
}

规则：
1. skill_type/axis 只能取给定枚举值；polarity 为 -2(强烈负面) 到 +2(强烈正面) 的整数。
2. reputation 每条必须有 evidence 原文证据句，找不到证据就不要输出该条。
3. 数字金额统一用「元」为单位填写（如 30万 → 300000），无法确定的填 null。
4. has_bianzhi：明确有编 true，明确无编 false，未提及 null。
5. is_firsthand：第一人称亲历 true，转述/招聘广告 false。
6. 如果文本不是招聘信息也不是经历分享（如纯学术介绍），返回 {"is_job_posting": false, "reputation": []}。
7. 只输出 JSON，不要任何额外文字。"""


def build_user_prompt(page: dict) -> str:
    parts = [
        "标题：%s" % (page.get("title") or ""),
        "来源：%s" % (page.get("site") or ""),
        "发布时间：%s" % (page.get("date") or ""),
        "URL：%s" % (page.get("url") or ""),
        "正文：\n%s" % ((page.get("content") or page.get("passage") or "")[:6000]),
    ]
    return "\n\n".join(parts)


# ---------------------------------------------------------------- LLM 客户端

class LLMError(Exception):
    pass


def _tc3_sign(payload_str: str, secret_id: str, secret_key: str) -> dict:
    """复用 TC3-HMAC-SHA256 签名（与 yuanbao_search.py 一致）。"""
    import hashlib
    import hmac
    host, service, action, version = "hunyuan.tencentcloudapi.com", "hunyuan", "ChatCompletions", "2023-09-01"
    ts = int(time.time())
    date = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    ct = "application/json; charset=utf-8"
    ch = "content-type:%s\nhost:%s\nx-tc-action:%s\n" % (ct, host, action.lower())
    sh = "content-type;host;x-tc-action"
    cr = "POST\n/\n\n" + ch + "\n" + sh + "\n" + hashlib.sha256(payload_str.encode()).hexdigest()
    scope = "%s/%s/tc3_request" % (date, service)
    sts = "TC3-HMAC-SHA256\n%d\n%s\n%s" % (ts, scope, hashlib.sha256(cr.encode()).hexdigest())
    def hm(k, m): return hmac.new(k, m.encode(), hashlib.sha256).digest()
    kd = hm(("TC3" + secret_key).encode(), date)
    ks = hm(kd, service)
    ksg = hm(ks, "tc3_request")
    sig = hmac.new(ksg, sts.encode(), hashlib.sha256).hexdigest()
    return {
        "Authorization": "TC3-HMAC-SHA256 Credential=%s/%s, SignedHeaders=%s, Signature=%s"
                         % (secret_id, scope, sh, sig),
        "Content-Type": ct, "Host": host, "X-TC-Action": action,
        "X-TC-Timestamp": str(ts), "X-TC-Version": version,
    }


def call_llm(prompt: str, provider: str | None = None) -> str:
    """调用 LLM，返回模型输出的原始文本。"""
    provider = (provider or os.getenv("LLM_PROVIDER", "mock")).lower()

    if provider == "mock":
        # mock 模式返回最小合法 JSON，用于跑通管道
        return json.dumps({"is_job_posting": False, "reputation": []}, ensure_ascii=False)

    if provider == "hunyuan":
        raise LLMError(
            "旧版 hunyuan.tencentcloudapi.com 模型已全线迁移到 TokenHub。"
            "请改用 LLM_PROVIDER=openai + LLM_BASE_URL=https://tokenhub.tencentmaas.com/v1 "
            "+ 新的 TokenHub API Key（详见 docs/LLM抽取说明.md）"
        )
        model = os.getenv("LLM_MODEL", "hunyuan-turbo")
        payload = {
            "Model": model,
            "Messages": [
                {"Role": "system", "Content": SYSTEM_PROMPT},
                {"Role": "user", "Content": prompt},
            ],
            "Temperature": 0.1,
        }
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        req = urllib.request.Request(
            "https://hunyuan.tencentcloudapi.com", data=body.encode(),
            headers=_tc3_sign(body, sid, skey), method="POST",
        )
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode())
        if "Error" in (data.get("Response") or {}):
            e = data["Response"]["Error"]
            raise LLMError("hunyuan %s: %s" % (e.get("Code"), e.get("Message")))
        return data["Response"]["Choices"][0]["Message"]["Content"]

    # OpenAI 兼容（deepseek / qwen / 混元 OpenAI 端点）
    base = os.getenv("LLM_BASE_URL", "https://api.deepseek.com").rstrip("/")
    key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "deepseek-chat")
    if not key or "填你的" in key or key.startswith("sk-你的"):
        raise LLMError(
            "LLM_API_KEY 未配置或仍是占位符。请到 "
            "console.cloud.tencent.com/tokenhub/apikey（TokenHub）"
            "或 platform.deepseek.com 申请 Key 并写入 .env；"
            "临时跑通管道可用 --provider mock"
        )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode())
    return data["choices"][0]["message"]["content"]


def parse_llm_json(text: str) -> dict:
    """容错解析 LLM 输出：剥 markdown 围栏、截取首尾花括号。"""
    s = (text or "").strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    if "{" in s and "}" in s:
        s = s[s.index("{"):s.rindex("}") + 1]
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else {}
    except json.JSONDecodeError:
        return {"_parse_error": True, "_raw": s[:300]}


# ---------------------------------------------------------------- 抽取主流程

AXES = {"薪资兑现", "工作强度", "成长空间", "管理氛围", "稳定性", "专业匹配"}
REQ_CATS = {"学历", "专业", "论文", "经历", "证书", "年龄", "其他"}


def load_pages(input_path: Path) -> list[tuple[dict, dict]]:
    """读取搜索结果文件，返回 (page, meta) 列表。兼容 probe 与裸响应两种格式。"""
    input_path = input_path.resolve()  # 相对路径 → 绝对路径，避免 relative_to 报错
    data = json.loads(input_path.read_text(encoding="utf-8"))
    resp = data.get("response", data)
    payload = data.get("payload", {})
    body = resp.get("Response", resp)
    pages = []
    for item in body.get("Pages") or []:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except json.JSONDecodeError:
                continue
        pages.append((item, {"query": payload.get("Query", ""), "freshness": payload.get("Freshness", ""),
                             "source_file": str(input_path.relative_to(ROOT))}))
    return pages


def extract_page(page: dict, meta: dict, provider: str) -> dict:
    raw = call_llm(build_user_prompt(page), provider)
    obj = parse_llm_json(raw)

    # 单位消歧
    unit = resolve_unit(obj.get("unit_name") or "", (page.get("content") or "")[:4000])
    # 薪资归一
    sal = obj.get("salary") or {}
    comp = normalize_salary(sal.get("text") or (page.get("content") or "")[:2000],
                            {k: v for k, v in sal.items() if k != "text"})
    # 清洗 requirement / reputation
    reqs = [r for r in (obj.get("requirements") or [])
            if isinstance(r, dict) and r.get("content")]
    reqs = [{"category": r.get("category") if r.get("category") in REQ_CATS else "其他",
             "content": str(r.get("content"))[:300], "is_hard": bool(r.get("is_hard"))}
            for r in reqs]
    reps = []
    for r in (obj.get("reputation") or []):
        if not isinstance(r, dict):
            continue
        axis = r.get("axis")
        ev = str(r.get("evidence") or "")
        if axis in AXES and ev and ev in (page.get("content") or ""):
            try:
                pol = int(r.get("polarity", 0))
            except (TypeError, ValueError):
                pol = 0
            reps.append({"axis": axis, "polarity": max(-2, min(2, pol)), "evidence": ev[:400]})

    exp = obj.get("experience") or {}
    rec = {
        "id": hashlib.sha256((page.get("url") or page.get("title") or "").encode()).hexdigest()[:16],
        "source": {
            "url": page.get("url", ""), "site": page.get("site", ""),
            "title": page.get("title", ""), "date": page.get("date", ""),
            "query": meta.get("query", ""), "source_file": meta.get("source_file", ""),
        },
        "extracted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": provider,
        "unit": unit,
        "job": {
            "title": obj.get("job_title") or "", "job_family": obj.get("job_family") or "其他",
            "discipline": obj.get("discipline") or [], "city": obj.get("city") or "",
            "education_required": obj.get("education_required") or "未提及",
        },
        "is_job_posting": bool(obj.get("is_job_posting")),
        "requirements": reqs,
        "compensation": comp,
        "experience": {
            "is_firsthand": bool(exp.get("is_firsthand")),
            "year": exp.get("year"), "summary": str(exp.get("summary") or "")[:200],
        },
        "reputation": reps,
        "_parse_error": bool(obj.get("_parse_error")),
        "needs_review": unit.get("needs_review", False) or comp["confidence"] == "low"
                        or bool(obj.get("_parse_error")),
    }
    return rec


# ---------------------------------------------------------------- 自测


def selftest() -> bool:
    """核心函数自测，无需 LLM key。"""
    ok = True
    # 三年总包口径 = 首年现金 + 后两年常规现金（不含一次性签字费/安家费/科研启动费）
    cases = [
        # 年薪30万 + 安家费10万(一次性) + 科研启动费20万(不计入现金)
        # → 首年 40万；后两年各 30万 → 三年 100万
        ("年薪30万，安家费10万，科研启动费20万", None, 400000, 1000000),
        # 月薪2万×13薪=26万 + 年终5万 + 签字费3万(一次性)
        # → 首年 34万；后两年各 31万 → 三年 96万
        ("月薪2万，13薪，年终5万，签字费3万", None, 340000, 960000),
        # 待遇20万（仅年薪，无一次性） → 首年 20万，三年 60万
        ("待遇：20w，有编制", None, 200000, 600000),
        # 验证「一次性费用只算首年」：年薪20万+签字费10万+安家费10万
        # → 首年 40万；后两年各 20万 → 三年 80万（一次性费用不重复计入）
        ("年薪20万，签字费10万，安家费10万", None, 400000, 800000),
    ]
    for text, fields, fy, three in cases:
        r = normalize_salary(text, fields)
        good = r["first_year_cash"] == fy and r["three_year_total"] == three
        print("  [%s] %s → 首年 %s / 三年 %s (期望 %s / %s)" %
              ("OK" if good else "FAIL", text, r["first_year_cash"],
               r["three_year_total"], fy, three))
        ok &= good

    u = resolve_unit("哈兽研", "中国农业科学院哈尔滨兽医研究所 2026 招聘")
    good = u["matched"] and not u["needs_review"] and u["city"] == "哈尔滨"
    print("  [%s] 单位消歧 哈兽研 → %s" % ("OK" if good else "FAIL", u["canonical"]))
    ok &= good

    u2 = resolve_unit("某某未知公司", "招聘博士")
    good = u2["needs_review"]
    print("  [%s] 未知单位标记复核 → %s" % ("OK" if good else "FAIL", u2["reason"]))
    ok &= good

    p = parse_llm_json('```json\n{"a": 1}\n```')
    good = p.get("a") == 1
    print("  [%s] LLM JSON 容错解析" % ("OK" if good else "FAIL"))
    ok &= good
    return bool(ok)


# ---------------------------------------------------------------- CLI


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_env()

    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true", help="自测核心函数，无需 key")
    ap.add_argument("--input", help="单个搜索结果 JSON 文件")
    ap.add_argument("--input-dir", help="批量处理目录下的所有 JSON")
    ap.add_argument("--output", default=str(OUT_DIR / "extracted.jsonl"), help="输出 JSONL 路径")
    ap.add_argument("--provider", help="覆盖 LLM_PROVIDER: mock/openai/hunyuan/deepseek/qwen")
    ap.add_argument("--limit", type=int, default=0, help="最多处理 N 条 page（0=不限）")
    args = ap.parse_args()

    if args.selftest:
        print("=" * 60)
        print("抽取脚本自测")
        print("=" * 60)
        sys.exit(0 if selftest() else 1)

    if not args.input and not args.input_dir:
        ap.error("需要 --input 或 --input-dir（或用 --selftest）")

    paths = []
    if args.input:
        paths.append(Path(args.input))
    if args.input_dir:
        paths.extend(sorted(Path(args.input_dir).glob("*.json")))
    paths = [p for p in paths if "probe_report" not in p.name and "keywords" not in p.name]

    provider = args.provider or os.getenv("LLM_PROVIDER", "mock")
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    total, processed, failed = 0, 0, 0
    seen = set()
    with out_path.open("w", encoding="utf-8") as f:
        for path in paths:
            try:
                pages = load_pages(path)
            except Exception as e:
                print("[SKIP] %s: %s" % (path.name, e))
                continue
            for page, meta in pages:
                if args.limit and total >= args.limit:
                    break
                url_key = re.sub(r"[?#].*$", "", (page.get("url") or "")).rstrip("/").lower()
                if url_key and url_key in seen:
                    continue
                if url_key:
                    seen.add(url_key)
                total += 1
                try:
                    rec = extract_page(page, meta, provider)
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    processed += 1
                except Exception as e:
                    failed += 1
                    print("[FAIL] %s: %s" % ((page.get("title") or "")[:30], e))

    print("处理完成：读取 %d 条，成功 %d，失败 %d，去重后输出 → %s"
          % (total, processed, failed, out_path.relative_to(ROOT)))
    if provider == "mock":
        print("提示：当前是 mock 模式，抽取结果为空壳。配置 .env 的 LLM_* 后重跑即可获得真实抽取。")


if __name__ == "__main__":
    main()
