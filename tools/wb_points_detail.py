#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读查询国内账号的积分余额与逐包到期明细，输出 markdown 表格。

数据源（均只读，不消耗积分、不改动令牌）：
  POST /billing/meter/get-user-resource-summary   → 各套餐本月已用/剩余，用于对齐 App 顶部数字
  POST /v2/billing/meter/get-user-resource        → 逐包 CycleCapacityRemain + CycleEndTime

用法：
  python3 tools/wb_points_detail.py            # 打印 markdown 到 stdout
  python3 tools/wb_points_detail.py out.md     # 同时写入文件
依赖：wb_refresh_tokens.json 里国内账号的 access_token（令牌池由主脚本维护）。
"""
import datetime as dt
import json
import sys

import requests

BASE = "https://www.workbuddy.cn"
CN_FILE = "wb_refresh_tokens.json"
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


def session(token):
    s = requests.Session()
    s.trust_env = False
    s.headers.update({
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Origin": BASE,
        "Referer": BASE + "/profile/growth-center",
        "User-Agent": "Mozilla/5.0",
        "X-User-Id": uid_of(token),
    })
    return s


def num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return ("%.2f" % f).rstrip("0").rstrip(".")


def summary(s):
    # 汇总接口在 /billing/... 下（无 v2），明细接口在 /v2/billing/... 下，两者路径不同
    r = s.post(BASE + "/billing/meter/get-user-resource-summary", json={}, timeout=TIMEOUT)
    pkgs = ((r.json().get("data") or {}).get("Packages") or [])
    total = 0.0
    detail = []
    for i, p in enumerate(pkgs):
        remain = float(p.get("CycleRemainCapacity", 0) or 0)
        total += remain
        name = "主套餐" if i == 0 else "加量包%d" % i
        detail.append("%s 剩 %s（共 %s，已用 %s）" % (
            name, num(remain), num(p.get("CycleTotalCapacity")),
            num(p.get("CycleUsedCapacity"))))
    return total, detail


def packages(s, now):
    body = {
        "PageNumber": 1,
        "PageSize": 100,
        "ProductCode": PRODUCT_CODE,
        "Status": PACKAGE_STATUS,
        "PackageEndTimeRangeBegin": now.strftime("%Y-%m-%d %H:%M:%S"),
        "PackageEndTimeRangeEnd": (now + dt.timedelta(days=365 * 101)).strftime("%Y-%m-%d %H:%M:%S"),
    }
    r = s.post(BASE + "/v2/billing/meter/get-user-resource", json=body, timeout=TIMEOUT).json()
    accts = (((r.get("data") or {}).get("Response") or {}).get("Data") or {}).get("Accounts") or []
    rows = []
    for a in accts:
        end = str(a.get("CycleEndTime") or "")[:19]
        remain = a.get("CycleCapacityRemain", 0) or 0
        rows.append((end, a.get("PackageName") or "?", float(remain), float(a.get("CycleCapacitySize") or 0)))
    rows.sort(key=lambda x: x[0])
    return rows


def render(accounts, now):
    out = []
    for phone, ent in accounts.items():
        at = (ent.get("access_token") or "").strip()
        if not at:
            continue
        s = session(at)
        try:
            total, detail = summary(s)
            rows = packages(s, now)
        except Exception as exc:
            out.append("**%s**：查询失败（%s）" % (phone, str(exc)[:60]))
            continue
        out.append("**%s** 合计剩余 **%s** 分" % (phone, num(total)))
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
            out.append("> 最近到期：%s 的 %s 分（%s）" % (soon[1], num(soon[2]), soon[0]))
        out.append("")
    return "\n".join(out)


def main(argv):
    now = dt.datetime.now()
    try:
        with open(CN_FILE, encoding="utf-8") as fh:
            accounts = json.load(fh)
    except Exception:
        print("[明细] 没有 %s，跳过" % CN_FILE)
        return 0
    if not isinstance(accounts, dict) or not accounts:
        print("[明细] %s 为空，跳过" % CN_FILE)
        return 0
    text = "## 积分过期明细（国内）\n\n" + render(accounts, now)
    print(text)
    if len(argv) > 1:
        with open(argv[1], "w", encoding="utf-8") as fh:
            fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
