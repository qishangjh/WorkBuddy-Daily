#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WorkBuddy 公开仓库部署：令牌状态的加密存取与环境变量组装。

背景：公开仓库里令牌不能明文出现；而 Actions 每次运行都会轮换刷新令牌（RT），
不落库的话第二次运行就会 invalid_grant。折中做法：
  · 令牌状态用 WB_SEED 派生的密钥加密后提交为 .wb_state.enc（密文，公开无害）；
  · WB_SEED 放在 Secrets 里，只在首次粘贴一次。

用法：
  WB_SEED=... python3 tools/wb_cloud_state.py restore   # 解密状态；无密文则用种子初始化
  python3 tools/wb_cloud_state.py env                   # 组装 WORKBUDDY_INTL_TOKENS 到 $GITHUB_ENV
  WB_SEED=... python3 tools/wb_cloud_state.py save      # 把当前令牌池加密写入 .wb_state.enc

加密：HMAC-SHA256 计数器流 + HMAC 认证标签，纯标准库（无需第三方密码学包）。
"""
import base64
import gzip
import hashlib
import hmac
import json
import os
import sys

STATE_FILE = ".wb_state.enc"
CN_FILE = "wb_refresh_tokens.json"
INTL_FILE = "wb_intl_tokens.json"
NOTES_FILE = "wb_intl_notes.json"
_MAGIC = b"WB1"


# ---------- 加解密 ----------
def derive_key(seed):
    s = (seed or "").strip()
    if not s:
        raise SystemExit("[state] 缺少 WB_SEED（仓库 Settings → Secrets → Actions 中添加）")
    return hashlib.sha256(("wb-state-v1|" + s).encode("utf-8")).digest()


def _keystream(key, nonce, n):
    out = b""
    ctr = 0
    while len(out) < n:
        out += hmac.new(key, nonce + ctr.to_bytes(8, "big"), hashlib.sha256).digest()
        ctr += 1
    return out[:n]


def seal(key, plain):
    # 确定性 nonce：相同明文得到相同密文，令牌没变就不会产生无意义的提交
    nonce = hashlib.sha256(key + plain).digest()[:16]
    ct = bytes(a ^ b for a, b in zip(plain, _keystream(key, nonce, len(plain))))
    tag = hmac.new(key, nonce + ct, hashlib.sha256).digest()
    return base64.b64encode(_MAGIC + nonce + tag + ct)


def unseal(key, blob):
    raw = base64.b64decode(blob)
    if raw[:3] != _MAGIC:
        raise ValueError("未知状态文件格式")
    nonce, tag, ct = raw[3:19], raw[19:51], raw[51:]
    if not hmac.compare_digest(tag, hmac.new(key, nonce + ct, hashlib.sha256).digest()):
        raise ValueError("解密校验失败：WB_SEED 与 .wb_state.enc 不匹配")
    return bytes(a ^ b for a, b in zip(ct, _keystream(key, nonce, len(ct))))


# ---------- 种子解析 ----------
def parse_seed(text):
    """种子格式（每行一条）：
    CN|<手机号>|<AT>|<RT>
    INTL|<备注>|<AT>|<uid>|<RT>
    """
    cn, intl, notes = {}, {}, {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        p = line.split("|")
        if p[0] == "CN" and len(p) >= 4:
            cn[p[1]] = {"refresh_token": p[3].strip(), "access_token": p[2].strip()}
        elif p[0] == "INTL" and len(p) >= 5:
            uid = p[3].strip()
            intl[uid] = {"access_token": p[2].strip(), "refresh_token": p[4].strip()}
            notes[uid] = p[1].strip()
    return {"cn": cn, "intl": intl, "notes": notes}


# ---------- 状态文件 ----------
def write_state(state):
    with open(CN_FILE, "w", encoding="utf-8") as fh:
        json.dump(state.get("cn") or {}, fh, ensure_ascii=False, indent=2)
    with open(INTL_FILE, "w", encoding="utf-8") as fh:
        json.dump(state.get("intl") or {}, fh, ensure_ascii=False, indent=2)
    with open(NOTES_FILE, "w", encoding="utf-8") as fh:
        json.dump(state.get("notes") or {}, fh, ensure_ascii=False, indent=2)
    for p in (CN_FILE, INTL_FILE):
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass


def read_state():
    def load(p):
        try:
            with open(p, encoding="utf-8") as fh:
                d = json.load(fh)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    return {"cn": load(CN_FILE), "intl": load(INTL_FILE), "notes": load(NOTES_FILE)}


# ---------- 子命令 ----------
def cmd_restore():
    key = derive_key(os.environ.get("WB_SEED"))
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "rb") as fh:
            try:
                state = json.loads(gzip.decompress(unseal(key, fh.read())).decode("utf-8"))
            except ValueError as exc:
                raise SystemExit("[state] %s\n        处理：把 WB_SEED 改成与 .wb_state.enc 配套的那串；"
                                 "若确实换了密钥，删除 .wb_state.enc 后重新用种子初始化。" % exc)
        src = "密文状态 %s" % STATE_FILE
    else:
        state = parse_seed(os.environ.get("WB_SEED"))
        src = "WB_SEED 种子（首次运行）"
    write_state(state)
    print("[state] 来源: %s" % src)
    print("[state] 国内账号 %d 个 / 国际账号 %d 个" % (len(state.get("cn") or {}), len(state.get("intl") or {})))
    if not state.get("cn") and not state.get("intl"):
        print("::error::状态为空：WB_SEED 未配置或格式不对")
        return 1
    return 0


def cmd_save():
    key = derive_key(os.environ.get("WB_SEED"))
    state = read_state()
    plain = gzip.compress(json.dumps(state, ensure_ascii=False).encode("utf-8"), mtime=0)
    blob = seal(key, plain)
    with open(STATE_FILE, "wb") as fh:
        fh.write(blob)
    print("[state] 已加密写出 %s（%d 字节，国内 %d / 国际 %d）"
          % (STATE_FILE, len(blob), len(state.get("cn") or {}), len(state.get("intl") or {})))
    return 0


def cmd_env():
    """国际版脚本每轮都要从 WORKBUDDY_INTL_TOKENS 读账号清单，这里用令牌池拼行。"""
    state = read_state()
    intl = state.get("intl") or {}
    notes = state.get("notes") or {}
    lines = []
    for uid, ent in intl.items():
        at = (ent.get("access_token") or "").strip()
        rt = (ent.get("refresh_token") or "").strip()
        if at:
            lines.append("%s|%s|%s|%s" % (notes.get(uid, uid[:8]), at, uid, rt))
    path = os.environ.get("GITHUB_ENV")
    if lines and path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("WORKBUDDY_INTL_TOKENS<<WB_INTL_EOF\n%s\nWB_INTL_EOF\n" % "\n".join(lines))
    print("[env] 国际版账号 %d 个已注入%s" % (len(lines), "" if path else "（未设置 GITHUB_ENV，仅打印）"))
    # 国内版：令牌池非空时脚本自己读池，无需注入环境变量
    cn = state.get("cn") or {}
    print("[env] 国内版账号 %d 个（走令牌池 %s）" % (len(cn), CN_FILE))
    return 0


def main(argv):
    cmds = {"restore": cmd_restore, "save": cmd_save, "env": cmd_env}
    if len(argv) < 2 or argv[1] not in cmds:
        print(__doc__)
        return 2
    return cmds[argv[1]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
