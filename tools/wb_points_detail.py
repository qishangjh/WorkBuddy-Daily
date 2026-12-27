#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读查询国内 + 国际账号的积分余额与逐包到期明细，输出 markdown 表格。

数据源（均只读，不消耗积分、不改动令牌）：
  国内 https://www.workbuddy.cn
    POST /billing/meter/get-user-resource-summary
    POST /v2/billing/meter/get-user-resource
  国际 https://www.workbuddy.ai（同族接口、路径一致，鉴权头不同）
    同上两个路径

国际站返回的 Accounts 里带 CycleEndTime / CycleCapacityRemain / PackageName，
与国内同构，所以两边能出同一张表。

用法：
  python3 tools/wb_points_detail.py            # 打印 markdown 到 stdout
  python3 tools/wb_points_detail.py out.md     # 同时写入文件
依赖：wb_refresh_tokens.json（国内）、wb_intl_tokens.json（国际）、
      wb_intl_notes.json（国际账号昵称，仅用于显示）。令牌池由主脚本维护。
"""
import datetime as dt
import json
import sys

import requests

CN_BASE = "https://www.workbuddy.cn"
INTL_BASE = "https://www.workbuddy.ai"
CN_FILE = "wb_refresh_tokens.json"
INTL_FILE = "wb_intl_tokens.json"
INTL_NOTES = "wb_intl_notes.json"
PRODUCT_CODE = "p_tcaca"
PACKAGE_STATUS = [0, 3]
TIMEOUT = 25


def uid_of(token):
    """从 JWT 里取 sub（= X-User-Id）。"""
    try:
        import base64
        p = token.split(".")[1]
        p += "=" * (-len(p) % 4)
        return json.loads(base64.urlsafe_b64decode(p)).get("sub") or ""
    except Exception:
        return ""


def session(token, base):
    s = requests.Session()
    s.trust_env = False
    h = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Origin": base,
        "Referer": base + "/profile/growth-center",
        "X-User-Id": uid_of(token),
    }
    if base == INTL_BASE:
        # 国际站要客户端指纹头，纯浏览器 UA 会被渠道校验拦掉
        h.update({
            "User-Agent": "WorkBuddy/5.5.2 WorkBuddy AI/5.5.2 CLI/2.161.0",
            "X-IDE-Type": "WorkBuddy",
            "X-IDE-Name": "WorkBuddy AI",
            "X-IDE-Version": "5.5.2",
            "X-Product": "WorkBuddy AI",
        })
    else:
        h["User-Agent"] = "Mozilla/5.0"
    s.headers.update(h)
    return s


def num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return ("%.2f" % f).rstrip("0").rstrip(".")


def summary(s, base):
    # 汇总接口在 /billing/... 下（无 v2），明细接口在 /v2/billing/... 下，路径不同
    r = s.post(base + "/billing/meter/get-user-resource-summary", json={}, timeout=TIMEOUT)
    pkgs = ((r.json().get("data") or {}).get("Packages") or [])
    total = 0.0
    for p in pkgs:
        total += float(p.get("CycleRemainCapacity", 0) or 0)
    return total


def packages(s, base, now):
    body = {
        "PageNumber": 1,
        "PageSize": 100,
        "ProductCode": PRODUCT_CODE,
        "Status": PACKAGE_STATUS,
        "PackageEndTimeRangeBegin": now.strftime("%Y-%m-%d %H:%M:%S"),
        "PackageEndTimeRangeEnd": (now + dt.timedelta(days=365 * 101)).strftime("%Y-%m-%d %H:%M:%S"),
    }
    r = s.post(base + "/v2/billing/meter/get-user-resource", json=body, timeout=TIMEOUT).json()
    accts = (((r.get("data") or {}).get("Response") or {}).get("Data") or {}).get("Accounts") or []
    rows = []
    for a in accts:
        end = str(a.get("CycleEndTime") or "")[:19]
        remain = a.get("CycleCapacityRemain", 0) or 0
        rows.append((end, a.get("PackageName") or "?", float(remain),
                     float(a.get("CycleCapacitySize") or 0)))
    rows.sort(key=lambda x: x[0])
    return rows


def one(label, token, base, now):
    at = (token or "").strip()
    if not at:
        return None
    s = session(at, base)
    out = []
    try:
        total = summary(s, base)
        rows = packages(s, base, now)
    except Exception as exc:
        return "**%s**：查询失败（%s）\n" % (label, str(exc)[:60])
    out.append("**%s** 合计剩余 **%s** 分" % (label, num(total)))
    out.append("")
    out.append("| 到期时间 | 资源包 | 剩余 | 总量 | 剩余天数 |")
    out.append("| :--- | :--- | ---: | ---: | ---: |")
    for end, name, remain, size in rows:
        try:
            left = (dt.datetime.strptime(end, "%Y-%m-%d %H:%M:%S") - now).days
            left_s = "%d 天" % left if left >= 0 else "已过期"
        except Exception:
            left_s = "?"
        out.append("| %s | %s | %s | %s | %s |" % (end, name, num(remain), num(size), left_s))
    out.append("")
    expiring = [(e, n, r) for e, n, r, _ in rows if r > 0]
    if expiring:
        soon = expiring[0]
        out.append("> 最近到期：%s 的 %s 分（%s）" % (soon[1], num(soon[2]), soon[0][:10]))
        out.append("")
    return "\n".join(out)


def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def main(argv):
    now = dt.datetime.now()
    blocks = []

    cn = load(CN_FILE)
    body = [b for b in (one(phone, ent.get("access_token"), CN_BASE, now)
                        for phone, ent in cn.items() if isinstance(ent, dict)) if b]
    blocks.append("## 积分过期明细（国内）\n\n" + ("\n".join(body) if body else "（无数据）\n"))

    intl = load(INTL_FILE)
    notes = load(INTL_NOTES)
    ibody = []
    for uid, ent in intl.items():
        if not isinstance(ent, dict):
            continue
        label = notes.get(uid) or ("…" + uid[-6:])
        b = one(label, ent.get("access_token"), INTL_BASE, now)
        if b:
            ibody.append(b)
    blocks.append("## 积分过期明细（国际）\n\n" + ("\n".join(ibody) if ibody else "（无数据）\n"))

    text = "\n".join(blocks)
    print(text)
    if len(argv) > 1:
        with open(argv[1], "w", encoding="utf-8") as fh:
            fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
