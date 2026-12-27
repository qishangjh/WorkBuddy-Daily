# 公开仓库部署说明

本仓库是公开 Fork。公开仓库的 Actions 免费且不计分钟、不需要绑卡；代价是令牌不能明文入库，因此用加密快照解决。

## 结构

| 文件 | 作用 | 敏感性 |
| :--- | :--- | :--- |
| `.github/workflows/workbuddy.yml` | 定时/手动运行入口 | 否 |
| `tools/wb_cloud_state.py` | 令牌状态加解密 + 环境变量组装 | 否 |
| `.wb_state.enc` | 三账号令牌的密文快照，每轮自动更新 | 密文，无密钥不可解 |
| `wb_refresh_tokens.json` / `wb_intl_tokens.json` | 运行期令牌池 | **是**，被 `.gitignore` 屏蔽，永不入库 |

## 唯一需要的 Secret

`Settings → Secrets and variables → Actions → New repository secret`

| Name | Value |
| :--- | :--- |
| `WB_SEED` | 44 字符口令（部署时提供，同时是解密密钥） |

口令与 `.wb_state.enc` 配套，不能单独更换其中一个。

## 运行流程

1. Restore → 用 `WB_SEED` 解密 `.wb_state.enc`，还原三账号令牌池；
2. Build env → 拼出 `WORKBUDDY_INTL_TOKENS`；
3. 跑国内版（45 项任务）→ 跑国际版；
4. Persist → 新令牌重新加密写回 `.wb_state.enc` 并提交（`[skip ci]`）。

## 首次启用（Fork 特有）

1. Actions 页点 **I understand my workflows, go ahead and enable them**（Fork 默认禁用工作流）；
2. 左侧选 🌱 WorkBuddy Daily → **Run workflow** → 分支 `main`。

Fork 的 `schedule` 同样默认不生效，启用工作流后才会按 cron 跑。

## 踩坑

| 现象 | 原因 / 处理 |
| :--- | :--- |
| `解密校验失败：WB_SEED 与 .wb_state.enc 不匹配` | Secret 值不对（多了空格/换行）。重新粘原始口令。 |
| `缺少 WB_SEED` | 没建 Secret，或建到了别的仓库。 |
| 首轮就 `invalid_grant: refresh token revoked` | 该账号令牌被别处刷新过（例如同时在本机跑过）。停掉其它跑者，重新生成快照。 |
| 后续轮次 `invalid_grant` | 有第二个跑者在抢同一账号。只能保留一个。 |
| 定时不触发 | ① 默认分支必须是 `main`；② Settings → Actions → General 允许 Actions；③ Fork 必须手动启用工作流；④ 仓库 60 天无活动会被停用 schedule（本仓库每轮都提交快照，天然活跃）。 |

`schedule` 是 best-effort，可能延迟数分钟到数小时，甚至跳过。

## 安全边界

- `.wb_state.enc` 是公开的，安全性完全牵在 `WB_SEED` 上。不要让口令出现在 issue / PR / gist / 截图里。
- 公开仓库的 Secrets 对本仓库工作流可见。保持 `Settings → Actions → General → Fork pull request workflows` 为默认需审批，防止外部 PR 读 Secret。
- 换口令：删 `.wb_state.enc` → 换新的 `WB_SEED` → 用 `python3 tools/wb_cloud_state.py save` 重新生成快照（种子模式需 `WB_SEED` 内含令牌行，见脚本头部）。

## 与上游的差异

上游 `Persist runtime state` 仅在**私有**仓库提交明文令牌，公开仓库直接跳过（等于每次运行都靠 Secret 里的旧 RT，首轮后即失效）。本仓库改为**加密快照**，公开仓库也能持久化轮换结果。其余脚本与任务逻辑与上游 `L0NE-6/WorkBuddy-Daily` 一致，未改动。
