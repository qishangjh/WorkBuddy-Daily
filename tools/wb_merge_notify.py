#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把国内版 + 国际版的结果合并成一条 Server酱 微信推送。

上游两个脚本各自推送（国内推 Server酱、国际推企业微信/PushPlus），分开推会把
免费额度用满还看不到全貌。工作流里把两个脚本自带的推送关掉（WORKBUDDY_NOTIFY=0），
统一由本脚本发一条：
  · 标题：国内积分 + 各国际账号积分
  · 正文：国内签到/成长/到期预警、国际逐账号积分与保活、7 天内到期提示

只读日志文件，不调用任何业务接口；没有 SERVERCHAN_SENDKEY 时静默跳过。
"""
import os
import re
import sys

import requests

TITLE_LIMIT = 30
CN_PAT = re.compile(r"💰 积分|⏰|🌱 成长|✅签到|⚠️|🎁领奖|🏁|❌|失败")
INTL_PAT = re.compile(r"💰 积分 [\d.]+ →|⚠️ 保活|✅ 保活|连登 \d+ 天")


def read(path):
    try:
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read().splitlines()
    except Exception:
        return []


def strip_ts(line):
    return re.sub(r"^\[\d\d:\d\d:\d\d\]\s*", "", line).strip()


def last_run(lines, marker):
    """日志可能含当天多次运行，只取最后一次（避免旧数字混进推送）。"""
    idx = None
    for i, ln in enumerate(lines):
        if marker in ln:
            idx = i
    return lines[idx:] if idx is not None else lines


def cn_report(lines):
    out = []
    for ln in last_run(lines, "║ ✅任务"):
        s = re.sub(r"\s{2,}", " ", strip_ts(ln))
        if s.startswith("║") or s.startswith("⏰"):
            continue
        if CN_PAT.search(s):
            out.append(s)
    return out


def intl_report(lines):
    """取最后一次运行末尾的「账号N <昵称>：…」汇总行，逐账号抽积分与保活。"""
    groups, cur = [], []
    for ln in lines:
        s = strip_ts(ln)
        m = re.match(r"^账号(\d+) (.+?)：(.*)$", s)
        if not m:
            continue
        idx = int(m.group(1))
        if idx == 1 and cur:          # 序号回到 1 = 新一轮运行
            groups.append(cur)
            cur = []
        cur.append((m.group(2), m.group(3)))
    if cur:
        groups.append(cur)
    last = groups[-1] if groups else []
    out = []
    for name, rest in last:
        money = re.search(r"积分 ([\d.]+) → ([\d.]+)（本轮 ?([^）]*)）", rest)
        keep = ""
        if "保活未成功" in rest:
            keep = "⚠️ 保活失败"
        elif "保活成功" in rest:
            keep = "✅ 保活"
        text = name + "："
        if money:
            text += "积分 %s → %s（%s）" % (money.group(1), money.group(2), money.group(3).strip())
        else:
            text += "积分未获取"
        if keep:
            text += "｜" + keep
        out.append(text)
    return out


def expiring(lines):
    for ln in lines:
        if "7 天内共" in ln or "⏰" in ln:
            return strip_ts(ln).replace("⏰ ", "")
    return ""


def main():
    key = (os.environ.get("SERVERCHAN_SENDKEY") or "").strip()
    if not key:
        print("[推送] 没配 SERVERCHAN_SENDKEY，跳过")
        return 0
    cn = cn_report(read("/tmp/cn.log"))
    intl = intl_report(read("/tmp/intl.log"))

    cn_points = next((l for l in cn if "💰 积分" in l), "")
    total = re.search(r"合计([\d.]+)", cn_points)
    title = "WorkBuddy 签到 %s" % (
        "积分 %s" % total.group(1) if total else "已完成")

    body = ["## 国内", ""]
    body += ["- " + l.replace("[账号1] ", "") for l in cn[:8]] or ["- （无输出）"]
    body += ["", "## 国际", ""]
    body += ["- " + l for l in intl] or ["- （无输出）"]
    soon = expiring(cn)
    if soon:
        body += ["", "## 到期提醒", "", "- " + soon]
    body += ["", "---", "详情：https://github.com/qishangjh/WorkBuddy-Daily/blob/main/status.md"]

    try:
        r = requests.post(
            "https://sctapi.ftqq.com/%s.send" % key,
            data={"title": title[:TITLE_LIMIT], "desp": "\n".join(body)},
            timeout=20,
        ).json()
        ok = r.get("code") == 0
        print("[推送] Server酱 %s（%s）" % ("成功" if ok else "失败", r.get("message") or r.get("errno")))
        return 0 if ok else 1
    except Exception as exc:
        print("[推送] Server酱 异常: %s" % str(exc)[:80])
        return 1


if __name__ == "__main__":
    sys.exit(main())
