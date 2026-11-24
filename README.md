# SGU ACW Contest — 校赛竞赛环境管理系统

独立仓库、独立部署的校赛竞赛环境与监考辅助系统。仅通过工作坊（`sgu-acw-rank`）提供的标准 OAuth 2.0 + PKCE 完成身份认证，业务数据库、心跳、截图和审计日志完全独立，互不耦合。

## 仓库结构

- [docs/DESIGN-v0.2.0.md](docs/DESIGN-v0.2.0.md) — 架构与协议设计文档（v0.2.0）
- `packages/protocol/` — 共享协议库（确定性 JSON、Ed25519 策略签验、SHA-256 哈希链审计、离线报告生成与验真、应急 PIN 校验）
- `server/` — FastAPI + SQLModel + SQLite 监考服务端（OAuth 换取身份、单队单机队长校验、同 `session_id` 重登、双轨在场计算、静默截图存储、离线报告验真）
- `dashboard/` — Vue 3 + Tailwind 监考管理看板（赛事策略签发、实时双轨在场监控、告警与截图回看、离线报告验真器）
- `client/` — Electron + Vue 3 + TypeScript 参赛客户端（仅可见窗口检测、单调时钟在场追踪、赛前同意静默截图、SHA-256 哈希链审计、全断网 Standalone 兜底模式）

## 快速启动

### 1. 协议包测试与构建

```bash
pnpm install
pnpm protocol:build
pnpm protocol:test
```

### 2. 监考服务端（FastAPI）

```bash
cd server
uv sync
uv run pytest -q
uv run uvicorn app.main:app --host 127.0.0.1 --port 8095 --reload
```

### 3. 监考看板（Vue 3）

```bash
pnpm dashboard:dev
# 生产构建
pnpm dashboard:build
```

### 4. 参赛客户端（Electron）

```bash
pnpm client:build
pnpm client:dev
```
