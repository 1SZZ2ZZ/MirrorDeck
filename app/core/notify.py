"""手机通知：把 `dumpsys notification --noredact` 的输出读成一条条通知。

USB 通道没有推送口（scrcpy 只管画面），所以首页的通知卡靠定时问一次手机；
伴侣通道则由手机端 NotificationListenerService 主动推过来，不走这里。
"""
from __future__ import annotations

import re
import time

# 这些是系统自己的状态条，不是"手机来消息了"，摆到首页只会碍眼
SKIP_PKGS = {
    "android",
    "com.android.systemui",
    "com.android.settings",
    "com.android.providers.downloads",
    "com.yingchuang.cast",
}

# 常见应用：包里读不出人话，只好认表
APP_NAMES = {
    "com.tencent.mm": "微信",
    "com.tencent.mobileqq": "QQ",
    "com.tencent.wework": "企业微信",
    "com.tencent.qqmail": "QQ邮箱",
    "com.tencent.weread": "微信读书",
    "com.tencent.qqlive": "腾讯视频",
    "com.tencent.qqmusic": "QQ音乐",
    "com.eg.android.AlipayGphone": "支付宝",
    "com.taobao.taobao": "淘宝",
    "com.jingdong.app.mall": "京东",
    "com.xingin.xhs": "小红书",
    "com.ss.android.ugc.aweme": "抖音",
    "com.ss.android.lark": "飞书",
    "com.alibaba.android.rimet": "钉钉",
    "com.sina.weibo": "微博",
    "com.zhihu.android": "知乎",
    "com.netease.cloudmusic": "网易云音乐",
    "com.sankuai.meituan": "美团",
    "me.ele": "饿了么",
    "com.autonavi.minimap": "高德地图",
    "com.baidu.BaiduMap": "百度地图",
    "tv.danmaku.bili": "哔哩哔哩",
    "com.qiyi.video": "爱奇艺",
    "com.youku.phone": "优酷",
    "com.achievo.vipshop": "唯品会",
    "com.ximalaya.ting.android": "喜马拉雅",
    "com.android.mms": "信息",
    "com.huawei.android.mms": "信息",
    "com.google.android.gm": "Gmail",
    "com.instagram.android": "Instagram",
    "com.whatsapp": "WhatsApp",
    "com.UCMobile": "UC浏览器",
    "com.quark.browser": "夸克",
    "com.huawei.browser": "华为浏览器",
    "com.huawei.systemmanager": "手机管家",
    "com.huawei.phone.recorder": "录音机",
    "com.max.xiaoheihe": "小黑盒",
    "com.netease.mail": "网易邮箱",
    "com.tencent.androidqqmail": "QQ邮箱",
    "com.phoenix.read": "番茄小说",
    "com.xs.fm": "番茄畅听",
    "com.smile.gifmaker": "快手",
    "com.xt.retouch": "醒图",
    "com.ss.android.article.news": "今日头条",
    "com.tencent.mtt": "QQ浏览器",
    "com.baidu.searchbox": "百度",
    "com.zhihu.android.app": "知乎",
    "com.tencent.karaoke": "全民K歌",
    "com.kugou.android": "酷狗音乐",
    "com.tencent.weishi": "微视",
}

_REC = re.compile(r"NotificationRecord\(0x[0-9a-fA-F]+:\s*pkg=(\S+).*?tag=(\S+).*?\bkey=([^\s:]+)")
_TITLE = re.compile(r"^(?:android\.)?title=(.+)$")
_TEXT = re.compile(r"^(?:android\.)?(?:text|bigText)=(.*)$")
_FLAGS = re.compile(r"^flags=0x([0-9a-fA-F]+)$")
_STRIP = re.compile(r"^(?:String|SpannableString|SpannedString|CharSequence|Number|Integer|Boolean)\s*\((.*)\)\s*$")

# Notification.flags：这两个都不是"来消息了"
FLAG_ONGOING = 0x00000002
FLAG_GROUP_SUMMARY = 0x00000200


def _clean(raw: str) -> str:
    val = raw.strip()
    if val in ("null", "NULL", ""):
        return ""
    m = _STRIP.match(val)
    if m:
        val = m.group(1)
    else:
        # 长文本会在换行处被截断，收尾的 ")" 不在这一行
        val = re.sub(r"^(?:String|SpannableString|SpannedString|CharSequence)\s*\(", "", val)
        val = re.sub(r"\)$", "", val)
    val = val.replace("\\n", " ").replace("\n", " ")
    return " ".join(val.split())


def app_name(pkg: str) -> str:
    if pkg in APP_NAMES:
        return APP_NAMES[pkg]
    tail = (pkg or "").split(".")[-1]
    return tail[:1].upper() + tail[1:] if tail else "通知"


def parse(text: str) -> list[dict]:
    """返回按时间倒序的通知列表，最上面的是最新的。"""
    items: list[dict] = []
    cur: dict | None = None
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _REC.search(line)
        if m:
            if cur:
                items.append(cur)
            cur = {
                "pkg": m.group(1),
                "tag": m.group(2),
                "key": m.group(3),
                "title": "",
                "text": "",
                "ts": 0,
                "flags": 0,
            }
            continue
        if cur is None:
            continue
        if line.startswith("postTime="):
            try:
                cur["ts"] = int(line.split("=", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("when=") and not cur["ts"]:
            # 华为/部分 ROM 不打印 postTime，只留 when（发布时间，毫秒）
            try:
                cur["ts"] = int(line.split("=", 1)[1].strip())
            except ValueError:
                pass
        elif not cur["flags"]:
            m = _FLAGS.match(line)
            if m:
                try:
                    cur["flags"] = int(m.group(1), 16)
                except ValueError:
                    pass
                continue
        if not cur["title"]:
            m = _TITLE.match(line)
            if m:
                cur["title"] = _clean(m.group(1))
                continue
        if not cur["text"]:
            m = _TEXT.match(line)
            if m:
                cur["text"] = _clean(m.group(1))
    if cur:
        items.append(cur)

    now_ms = int(time.time() * 1000)
    out: list[dict] = []
    seen: set[str] = set()
    for it in items:
        pkg = it["pkg"]
        if pkg in SKIP_PKGS:
            continue
        flags = it.get("flags") or 0
        if flags & FLAG_ONGOING or flags & FLAG_GROUP_SUMMARY:
            continue
        if it.get("tag") == "ranker_group_information":
            continue
        title, body = it["title"], it["text"]
        if not title and not body:
            continue
        if not title:
            title = body
            body = ""
        key = it["key"] or f"{pkg}:{title}"
        if key in seen:
            continue
        seen.add(key)
        ts = it["ts"] or now_ms
        out.append(
            {
                "key": key,
                "pkg": pkg,
                "app": app_name(pkg),
                "title": title[:120],
                "text": body[:220],
                "ts": ts,
            }
        )
    out.sort(key=lambda n: n["ts"], reverse=True)
    return out
