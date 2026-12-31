#!/usr/bin/env python3
"""把国际版签到脚本的续期策略改成"只在 AT 临期时续期一次"。

默认逻辑：refresh_needed = preflight_401 or (有 RT 且非 hydrate)
            -> 只要账号带 RT、预检不是 401，每轮 cron 都续期一次。
            一天 3 次 cron 会反复轮换同一个 RT，手机端一旦也在用这个号，
            两边谁先刷新谁就作废对方，再撞上 reuse detection 会吊销整个
            令牌族，两边一起 401。

改后逻辑：refresh_needed = preflight_401 or (有 RT 且非 hydrate 且 AT 临期)
            -> 平时零 RT 触碰，只在 AT 剩余不足 LEAD 天时续期一次。

用法：
    python3 tools/apply_expiry_gate.py            # 就地打补丁（默认目标主脚本）
    python3 tools/apply_expiry_gate.py --target x.py
    WB_AT_REFRESH_LEAD_DAYS=3 python3 ...         # 自定义临期阈值

幂等：已打过补丁会直接跳过并以 0 退出。
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TARGET = os.path.normpath(os.path.join(HERE, "..", "workbuddy_intl_daily.py"))

MARKER = "def _at_expiring("
ANCHOR = "def _prepare_account_for_run(account, hydrated, log_fn=log):"

OLD = """    refresh_needed = preflight_401 or (
        bool(account.get("refresh_token")) and not hydrated
    )"""

NEW = """    refresh_needed = preflight_401 or (
        bool(account.get("refresh_token")) and not hydrated
        and _at_expiring(account.get("token") or "")
    )"""

HELPER = '''AT_REFRESH_LEAD_SECONDS = float(__import__("os").environ.get(
    "WB_AT_REFRESH_LEAD_DAYS", "5")) * 86400.0


def _at_expiring(token, lead_seconds=None):
    """AT 是否已临期；读 JWT 的 exp，解析不出来按"不临期"处理。"""
    lead = AT_REFRESH_LEAD_SECONDS if lead_seconds is None else lead_seconds
    try:
        payload = str(token or "").split(".")[1]
        payload += "=" * (-len(payload) % 4)
        exp = json.loads(base64.urlsafe_b64decode(payload)).get("exp")
        if not isinstance(exp, (int, float)):
            return False
        return (float(exp) - time.time()) < lead
    except Exception:
        return False


'''


def main(argv):
    target = DEFAULT_TARGET
    if "--target" in argv:
        target = os.path.abspath(argv[argv.index("--target") + 1])

    with open(target, "r", encoding="utf-8") as fh:
        src = fh.read()

    if MARKER in src:
        print("[gate] 已存在临期判断，跳过（幂等）")
        return 0

    occurrences = src.count(OLD)
    if occurrences != 1:
        print("[gate] ❌ 续期判断片段命中 %d 次（应为 1），拒绝修改" % occurrences)
        return 1
    if ANCHOR not in src:
        print("[gate] ❌ 找不到 _prepare_account_for_run 定义，拒绝修改")
        return 1

    patched = src.replace(OLD, NEW, 1)
    patched = patched.replace(ANCHOR, HELPER + ANCHOR, 1)

    try:
        compile(patched, target, "exec")
    except SyntaxError as exc:
        print("[gate] ❌ 打补丁后语法错误，已放弃：%s" % exc)
        return 1

    shutil.copyfile(target, target + ".orig")
    with open(target, "w", encoding="utf-8") as fh:
        fh.write(patched)
    print("[gate] ✅ 已启用临期续期：AT 剩余不足 %s 天才刷新"
          % (os.environ.get("WB_AT_REFRESH_LEAD_DAYS", "5")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
