#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 data/site/data.json 内联进 site/template.html，生成自包含的 site/index.html。

内联而不是 fetch，是为了让本地双击打开 / 任意预览环境都能稳定加载数据。
流程：build_site_data.py 生成 data.json → 本脚本内联 → index.html
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "site" / "data.json"
TPL = ROOT / "site" / "template.html"
OUT = ROOT / "site" / "index.html"

PLACEHOLDER = '<script src="../data/site/data.json" id="dataScript" type="application/json"></script>'


def main() -> None:
    raw = DATA.read_text(encoding="utf-8")
    # 防止 JSON 中出现 </script> 破坏 HTML
    safe = raw.replace("</", "<\\/")
    tpl = TPL.read_text(encoding="utf-8")
    if PLACEHOLDER not in tpl:
        raise SystemExit("模板中未找到数据占位符，请检查 site/template.html")
    inline = '<script id="dataScript" type="application/json">%s</script>' % safe
    OUT.write_text(tpl.replace(PLACEHOLDER, inline), encoding="utf-8")
    print("已生成自包含页面：%s（%d KB）" % (
        OUT.relative_to(ROOT), OUT.stat().st_size // 1024))


if __name__ == "__main__":
    main()
