# 校赛竞赛环境管理系统设计文档（v0.2.0）

## 1. 设计目标与隔离原则

- **独立仓库、独立服务**：与工作坊主站（`sgu-acw-rank` / `sgu-acw-rank-backend`）完全分离，避免比赛高并发心跳或截图上传影响主站。
- **最小耦合认证**：仅通过工作坊标准 OAuth 2.0 + PKCE（`profile campus nowcoder`）换取已核验的校内身份，监考服务端签发自有短期会话令牌。
- **软限制与可验证威慑**：不劫持内核、不强杀用户进程、不锁死桌面；通过“仅可见窗口检测 + 双轨在场统计 + 赛前知情同意的静默截图 + 本地 SHA-256 哈希链审计”实现低误报、可复核的赛风保障。
- **全故障兜底**：当网络或服务端完全宕机时，支持 `standalone` 零网络独立运行模式与应急 PIN 解锁，赛后通过离线签名报告 `contest-report-<student_id>.json` 统一补交与验真。

## 2. 参赛机与会话策略

- **单队单机（限队长）**：
  - 赛事配置导入队伍名单与队长学号（`captain_student_id`）。
  - 仅队长账号允许发起参赛会话绑定；同一队伍同一时间仅允许绑定一台设备（`machine_id`）。
  - 非队长登录或同队第二台设备登录将被服务端明确拒绝（403 / 409）。
- **退出提示与同 `session_id` 重登**：
  - 参赛者点击关闭窗口或退出客户端时，客户端弹出二次确认，说明退出会被写入审计链并在看板标出离线；确认退出后记录 `CLIENT_EXITED`。
  - 意外闪退或误关重开后，客户端可携带持久化的 `session_id`（或由服务端按同一队长与 `machine_id` 识别）自动恢复原会话，不产生重复会话冲突。

## 3. 双轨在场统计（Dual Presence Tracking）

为了同时防范“修改系统时间”和“进程假死/断网伪造”，系统采用两套独立指标并行记录：

1. **客户端单调时钟区间（Client Monotonic Intervals）**：
   - 使用 `process.hrtime.bigint()` 驱动单调计时，系统校时或手动改表均不影响时长。
   - 记录连续在场区间 `{ interval_id, started_at, ended_at, mono_duration_ms, reason }`；进入前台/恢复运行时开段，休眠、切出告警或退出时封段，并实时写入哈希链。
2. **服务端心跳覆盖（Server Heartbeat Presence）**：
   - 客户端在 `assisted` 模式下按策略周期（如每 15s）发送心跳，携带 `seq`、`active_mono_ms`、`detector_status`、`visible_violations`、`chain_head_hash`。
   - 服务端仅依据**服务端接收时间戳**按宽限窗口（默认 `2.5 * heartbeat_interval_sec`）累计服务端观测在场时长与在线率。
   - 看板并排显示「客户端单调在场时长」与「服务端心跳在场时长」及差值，一目了然发现断网挂起或客户端暂停行为。

## 4. 仅可见窗口检测（Visible-Window-Only Detection）

传统按全进程列表扫描极易因微信后台驻留、浏览器更新器、系统托盘服务造成大面积误报。本系统严格只检测**当前屏幕上真实可见的顶层窗口**：

| 平台 | 检测机制 | 说明 |
| --- | --- | --- |
| Windows | Win32 `EnumWindows` + `IsWindowVisible` + `DwmGetWindowAttribute(DWMWA_CLOAKED)` | 过滤不可见、被 UWP 挂起/虚拟桌面隐藏（cloaked）及零尺寸窗口，返回进程名、PID、窗口标题 |
| macOS | `CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly \| kCGWindowListExcludeDesktopElements)` | 仅取 `layer == 0`、`alpha > 0` 且宽高 > 0 的可见窗口，附带 `ownerName`/`ownerPID`/`windowTitle` |
| Linux (X11) | `xprop -root _NET_CLIENT_LIST` + `_NET_WM_PID` + `_NET_WM_NAME` + `_NET_WM_STATE`（过滤 `_NET_WM_STATE_HIDDEN`） | 结合 `/proc/<pid>/comm` 解析进程名 |
| Linux (Wayland) | 检测 `$XDG_SESSION_TYPE == "wayland"` 或 `$WAYLAND_DISPLAY` | 显式上报 `detector_status = "UNSUPPORTED"`，绝不伪造“无违规”绿灯 |

规则匹配支持按进程名与窗口标题关键词区分 `warn`（提醒）与 `violation`（违规），仅状态变化（进入/退出可见违规窗口）及周期汇总写入审计链，防止日志刷屏。

## 5. 赛前知情同意与静默截图

- 启动监考会话前，参赛者必须阅读并明确勾选知情同意书（涵盖仅可见窗口检测范围、静默定时截图频率、审计日志保存与赛后用途），客户端记录 `CONSENT_ACCEPTED` 事件（附带 `consent_version`）。
- 同意后按策略 `screenshot.interval_sec ± jitter_sec` 静默截取主屏并压缩为 JPEG/PNG，计算 SHA-256 摘要，写入审计链并异步上传服务端；断网或 `standalone` 模式下保留本地文件并将摘要记录进报告清单。

## 6. Ed25519 签名策略包与 Standalone 全故障兜底

策略包（`PolicyBundle`）经规范化 JSON（键按字典序递归排序、无多余空白）序列化后，使用组织方 Ed25519 私钥签名，形成 `SignedPolicyEnvelope`：

```json
{
  "schema_version": "0.2.0",
  "policy": {
    "contest_id": "2026-spring-campus",
    "title": "2026 韶关学院春季程序设计校赛",
    "start_at": "2026-05-10T01:00:00Z",
    "end_at": "2026-05-10T06:00:00Z",
    "heartbeat_interval_sec": 15,
    "window_scan_interval_sec": 5,
    "screenshot": {
      "enabled": true,
      "interval_sec": 180,
      "jitter_sec": 30,
      "max_width": 1280,
      "quality": 60
    },
    "server_policy": {
      "mode": "assisted",
      "fallback": "pin",
      "api_base_url": "https://contest.example.edu.cn",
      "standalone_unlock_hash": "scrypt$..."
    },
    "forbidden_apps": [
      { "id": "ai-chat", "label": "AI 对话工具", "process_patterns": ["chatgpt", "claude", "cursor"], "title_patterns": ["chatgpt", "deepseek", "kimi", "doubao"], "severity": "violation" }
    ],
    "allowed_apps": ["code", "clion", "devcpp", "firefox", "chrome", "msedge"]
  },
  "public_key_pem": "-----BEGIN PUBLIC KEY-----...",
  "signature_b64": "..."
}
```

- **正常模式（`mode = "assisted"`）**：登录工作坊 OAuth → 绑定队长机 → 实时心跳、事件与截图回传；若中途服务端失联，客户端无缝切入本地缓存队列继续监测，恢复后自动补传。
- **全站宕机兜底（`mode = "standalone"` 或 `fallback = "pin"`）**：
  - 赛前已下发的签名策略文件可离线导入，客户端用内嵌/随包公钥校验 Ed25519 签名。
  - 若 `mode == "standalone"`，直接走零网络模式（填写队号、学号、姓名并同意知情书即可开赛）。
  - 若 `mode == "assisted"` 且服务端不可达：当 `fallback == "pin"` 时，现场监考输入应急 PIN 校验 `standalone_unlock_hash` 即可解锁进入独立模式或安全结束导出报告；当 `fallback == "open"` 时允许直接降级为本地独立模式。

## 7. SHA-256 哈希链本地审计与报告导出

每条审计事件严格按顺序链接：

```
prev_hash[1] = "0000...0000" (64 个 0)
entry_hash[n] = SHA256(prev_hash[n] || "|" || str(seq[n]) || "|" || canonical_json(payload[n]))
```

- 赛中随时或赛后可导出标准报告文件：`contest-report-<student_id>.json`。
- 报告包含：`signed_policy`、`session` 元信息、`presence_intervals`、`screenshots`（含每张截图的 SHA-256 与时间戳）、完整 `entries` 哈希链以及 `head_hash`。
- 监考看板内置「离线报告验真器」，服务端也提供 `POST /api/client/reports/upload` 与 `POST /api/monitor/reports/verify`：逐条重算哈希链、校验策略 Ed25519 签名、核对 `seq` 连续性与时间单调性，任何删行或篡改立刻暴露。
