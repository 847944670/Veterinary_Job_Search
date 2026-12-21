#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""高质量源清单（直采白名单）+ 已验证不可达源清单。

为什么要有这一层：
- 元宝搜索覆盖广，但索引有延迟、拿不到「今天刚发」的公告，且受接口额度约束；
- 高校人事处 / 国家级兽医院所 / 省级人社厅是**一手发布地**，直采拿到的是原始发布日期，
  比聚合站转载更早、更准。

字段说明：
- id      源标识（写进每条数据的 sourceId）
- name    展示名
- tier    层级：国家级院所 / 高校官方 / 行业协会 / 政府官方
- unit    对应用人单位（用于单位聚合，避免出现「某某人事处」这种假单位）
- mode    all = 该单位所有招聘类公告都收（兽医类院所，招聘必与兽医相关）
          vet = 标题必须命中兽医/动物/畜牧类关键词，或命中「全校性招聘」用语
- urls    列表页（翻第一页足够，日报靠每天增量）
- note    采集口径备注，展示在网站「数据源健康」表
"""

SOURCES = [
    # ---------- 国家级兽医科研机构：招的都是兽医相关，全收 ----------
    dict(
        id="hvri", name="哈尔滨兽医研究所", tier="国家级院所", mode="all",
        unit="中国农业科学院哈尔滨兽医研究所",
        urls=["http://www.hvri.ac.cn/rczp/index.htm"],
        note="中国农科院直属，非洲猪瘟/禽流感国家队；人才招聘栏目全收，产量最高的源",
    ),
    dict(
        id="shvri", name="上海兽医研究所", tier="国家级院所", mode="all",
        unit="中国农业科学院上海兽医研究所",
        urls=["http://www.shvri.ac.cn/zhxw/zhxwtzgg/index.htm"],
        note="中国农科院直属；通知公告栏目按招聘类关键词过滤",
    ),
    dict(
        id="cahec", name="中国动物卫生与流行病学中心", tier="国家级院所", mode="all",
        unit="中国动物卫生与流行病学中心",
        urls=["http://www.cahec.cn/news/32.html"],
        note="农业农村部直属；以博士后招收、公开招聘公告为主",
    ),
    dict(
        id="ivdc", name="中国兽医药品监察所", tier="国家级院所", mode="vet",
        unit="中国兽医药品监察所（农业农村部兽药评审中心）",
        urls=["http://www.ivdc.org.cn/xxgk/ggtz/gg/"],
        note="兽药评审与监察国家机构；公示通知含大量非招聘内容，只留兽医关键词命中项",
    ),
    # ---------- 高校人事处：只收兽医/动物类，或全校性招聘公告 ----------
    dict(
        id="hzau", name="华中农业大学人事处", tier="高校官方", mode="vet",
        unit="华中农业大学",
        urls=["https://rsc.hzau.edu.cn/xwzx/zpxx.htm"],
        note="动科动医学院为兽医博士主要去向；招聘信息栏目，更新勤",
    ),
    dict(
        id="sdau", name="山东农业大学人事处", tier="高校官方", mode="vet",
        unit="山东农业大学",
        urls=["http://rsc.sdau.edu.cn/394/list.htm",
              "http://rsc.sdau.edu.cn/2024/list.htm"],
        note="人才招聘 + 博士后招聘两个栏目，含大量课题组单招",
    ),
    dict(
        id="nwafu", name="西北农林科技大学人事处", tier="高校官方", mode="vet",
        unit="西北农林科技大学",
        urls=["https://rsc.nwafu.edu.cn/tzgg2/index.htm"],
        note="通知公告栏目；高层次人才引进公告为主（原「招聘信息」栏目已停更，改用通知公告）",
    ),
    dict(
        id="jlu", name="吉林大学人事处", tier="高校官方", mode="vet",
        unit="吉林大学",
        urls=["https://rsgl.jlu.edu.cn/zpxx.htm"],
        note="动物医学学院为老牌兽医院校；该栏目以辅导员/教师招聘为主，兽医岗需看正文",
    ),
    dict(
        id="sicau", name="四川农业大学人事处", tier="高校官方", mode="vet",
        unit="四川农业大学",
        urls=["https://rsc.sicau.edu.cn/rczp.htm",
              "https://rsc.sicau.edu.cn/bshgz/zpxx.htm"],
        note="动物医学院 + 博士后招聘两个栏目；更新频率低，产量小",
    ),
    # ---------- 政府官方：省级事业单位招聘公告池 ----------
    dict(
        id="gdhrss", name="广东省人社厅·事业单位招聘", tier="政府官方", mode="vet",
        unit="广东省属事业单位（含省内高校/科研院所）",
        urls=["https://hrss.gd.gov.cn/zwgk/sydwzp/zpgg/"],
        note="全省事业单位公开招聘公告池，每日更新；只留标题命中兽医/动物/农业的条目",
    ),
    # ---------- 行业协会：行业公告与人才政策 ----------
    dict(
        id="cvma", name="中国兽医协会", tier="行业协会", mode="vet",
        unit="中国兽医协会",
        urls=["http://www.cvma.org.cn/6770/index.html"],
        note="全国性兽医行业组织；通知公告以继续教育为主，招聘类条目少但权威",
    ),
]

BY_ID = {s["id"]: s for s in SOURCES}

# 站点定向监控：聚合招聘站（高校人才网等）的服务端渲染栏目页。
# 与元宝搜索的区别：这里是**直接翻该站的栏目/频道**，拿到的就是该站当天的条目，
# 不依赖搜索索引，因此更全、更快；缺点是只有列表页可见的标题，正文与日期要回详情页取。
# sourceName 统一写成「高校人才网」，让网站的「来源站点」筛选仍是一条；栏目名放 name/watchColumn。
SITE_WATCH = [
    dict(
        id="gx_vet", name="高校人才网·兽医学栏目", tier="聚合招聘", mode="all",
        source_name="高校人才网", column="兽医学", column_id=196,
        urls=["https://www.gaoxiaojob.com/column/196.html"],
        note="学科栏目 196：兽医学，栏目内条目均属兽医方向，全部收录",
    ),
    dict(
        id="gx_animal", name="高校人才网·畜牧学栏目", tier="聚合招聘", mode="all",
        source_name="高校人才网", column="畜牧学", column_id=195,
        urls=["https://www.gaoxiaojob.com/column/195.html"],
        note="学科栏目 195：畜牧学 / 动物科学，全部收录",
    ),
    dict(
        id="gx_aqua", name="高校人才网·水产栏目", tier="聚合招聘", mode="vet",
        source_name="高校人才网", column="水产", column_id=198,
        urls=["https://www.gaoxiaojob.com/column/198.html"],
        note="学科栏目 198：水产；栏目含推荐位，按兽医/动物/水产关键词过滤",
    ),
    dict(
        id="gx_lab", name="高校人才网·实验教辅人员招聘", tier="聚合招聘", mode="biolab",
        source_name="高校人才网", column="教辅/实验/助理", column_id=241,
        urls=["https://www.gaoxiaojob.com/column/241.html"],
        note="栏目 241：教辅、实验、助理岗；按生物/医学实体词收录，剔掉物理/工程类实验室与行政财务岗",
    ),
    dict(
        id="gx_inst", name="高校人才网·自然与应用科研机构", tier="聚合招聘", mode="bio",
        source_name="高校人才网", column="科研机构", column_id=249,
        urls=["https://www.gaoxiaojob.com/column/249.html"],
        note="栏目 249：科研院所/实验室岗位（广州国家实验室、深圳湾实验室等）；按生物/医学/实验平台口径收录",
    ),
    dict(
        id="gx_bio", name="高校人才网·生物学栏目", tier="聚合招聘", mode="bio",
        source_name="高校人才网", column="生物学", column_id=146,
        urls=["https://www.gaoxiaojob.com/column/146.html"],
        note="学科栏目 146：生物学；按生物/医学/实验平台口径收录",
    ),
    dict(
        id="gx_bme", name="高校人才网·生物医学工程栏目", tier="聚合招聘", mode="bio",
        source_name="高校人才网", column="生物医学工程", column_id=181,
        urls=["https://www.gaoxiaojob.com/column/181.html"],
        note="学科栏目 181：生物医学工程；按生物/医学/实验平台口径收录",
    ),
    dict(
        id="gx_sydw", name="高校人才网·事业单位招聘公告", tier="聚合招聘", mode="bio",
        source_name="高校人才网", column="事业单位", column_id=4,
        urls=["https://www.gaoxiaojob.com/zhaopin/sydw/"],
        note="事业单位公开招聘频道（重定向到 column/4）；只留标题命中农业/畜牧/生物医药类关键词的公告",
    ),
]

# 微信公众号源：文章正文页可直接抓取（带浏览器 UA 即可，不需要微信客户端），
# 但「公众号历史文章列表」需要微信客户端会话，公开网页拿不到列表接口；
# 因此这里配置文章链接清单，每天定时抓取清单里的文章并入库；有新文章时把链接追加到 urls。
WECHAT_SOURCES = [
    dict(
        id="wechat_nongyan", name="农研职通车", tier="微信公众号", mode="vet",
        unit="",
        urls=["https://mp.weixin.qq.com/s/X69V4i2AtOqNE__OY28I0w"],
        account="农研职通车", biz="MzI3ODk2MjcwNA==", user_name="gh_7980b7fdf51e",
        note="农业/兽医招聘公众号；仅收标题命中兽医/动物关键词的招聘文；抓取时校验昵称/微信号/biz",
    ),
]

# 实测确认抓不到 / 抓不稳的源：不放进白名单，但在网站「数据源健康」里如实列出，避免假装覆盖
BLOCKED = [
    dict(name="中国农业科学院官网", url="https://www.caas.cn/rc/rczp/index.html",
         reason="返回 403（WAF 拦截非浏览器请求）", workaround="只能人工看，或用元宝搜索兜"),
    dict(name="科学人才网", url="https://www.sciencehr.net/zpgg/list/1-0-0-0-0-0-0-0-1.html",
         reason="列表页返回 437 字节空壳（JS 渲染 + 反爬）", workaround="同上，靠搜索兜"),
    dict(name="南京农业大学人事处", url="https://rsc.njau.edu.cn/",
         reason="域名解析失败（getaddrinfo failed）", workaround="确认新域名后再加回白名单"),
    dict(name="扬州大学人事处", url="http://rsc.yzu.edu.cn/",
         reason="返回 412 Precondition Failed（要求特定 Cookie）", workaround="需带会话 Cookie，暂不纳入"),
    dict(name="华南农业大学人事处", url="https://hr.scau.edu.cn/19369/list.htm",
         reason="列表页由 JS 渲染，静态抓只有 2 个导航链接", workaround="华南农大公告会在广东省人社厅池子里出现"),
    dict(name="浙江大学动物科学学院", url="http://www.cas.zju.edu.cn/",
         reason="首页返回空内容（0 条链接）", workaround="待确认栏目地址"),
    dict(name="微信公众号（mp.weixin.qq.com）", url="https://mp.weixin.qq.com/",
         reason="原文链接返回「环境异常」验证页，搜索索引也不含公众号正文",
         workaround="只做人工核验清单 + 时效标注，不抓取"),
]