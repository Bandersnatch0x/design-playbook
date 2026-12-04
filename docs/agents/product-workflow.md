# Product workflow — design-playbook

本文说明安装包的运行管线与工件边界，不规定维护者个人开发步骤。
当前投入与冻结范围见 [roadmap](../roadmap.md)，文档和交付要求见[贡献指南](../../.github/CONTRIBUTING.zh-CN.md)。

## 产品运行管线

本节说明运行机制，不将内部演练或自动夹具计作外部采用证据。

一次 `/design-io`（编排序列 SSOT 见 `packages/design-playbook/skills/design-playbook/SKILL.md`）：

`design-baseline? → reference-intake? → ux-spec? → plan? → (native-craft?) → ui-picker → (preview*) → fill → craft-guard† → (observe*†) → ui-evaluator†`

（`†` = 用户可选审计阶段，ADR-0033：首次运行问一次，记入 `.design-playbook/preferences.yaml`）

1. 已有产品做 UI build/fix 时先 `design-baseline?`：`prepare` → 确认/waiver → `verify`；门禁工件仅为 `design-baseline/state.json`；缺失或过期则从第一方 UI 生成草稿，确认或显式 waiver 后才能 Fill（ADR-0012）
2. 有截图/URL/设计稿/产品类比时跑 `reference-intake?`（`.scratch/<run>/reference/`；非 gate，ADR-0011）
3. L5/L6 `spec.md`（缺则先 ux-spec，并消费 reference 功能约束；有则 plan 轻量交接）
4. 写码前 decision report（`ui-picker` 止于 report；引用 project `DESIGN.md` 路径 + hash，并消费 reference 视觉线索；记录 brief 贴合、信息顺序、交互完成度、产品特异性和视觉克制五项预检）
5. 可选 `preview*`（MCP `preview_prototype` 存在才跑；确认后才进 Fill；G5 条件 gate）
6. point-back 验收；可选 `observe*` 在 craft 后、验收前从宿主运行态采集 criterion-addressable 证据（manifest bind，ledger observed 引用 `evidence/` 工件；G6 条件 gate）
7. blocking 回流声明层
8. 陌生人可复制安装（package README）

## 命令

安装包命令（库存权威为 `packages/design-playbook/commands/`）：

| 命令 | 职责 | vNext 面 |
| --- | --- | --- |
| `design-io` | 全链路编排入口 | run-profile 档位定档（P1/P2/P3）与回流循环 |
| `ux-spec` | 只出 spec | 成形会话（问题/假设/确认批次）与会话工件；止于 spec.md |
| `ui-review` | 只验收 | 双轨评审 + 六块 point-back 报告 |
| `run-review` | 跨 run 复盘 | 规则候选队列（派生视图，只呈报不写回） |
| `run-status` | run 状态读模型 | 识别 run-profile/成形会话/invalidated 重入叙述；显式 `open-console` 延续动作（不静默起服务；本地 Run Console 现行口径为 local · experimental · trial-gated，单独授权的只读试用门禁通过前不宣称 stable、不宣称已授权外部试用或公开发布，ADR-0043） |
| `run-handoff` | 静态交付包入口 | 薄封装既有 handoff builder：唯一 `fill:` 声明自动选用，缺失即失败并给修复指引；`Pending` 保持诚实 |
| `doctor` | 安装/运行时健康诊断（`ok`/`degraded`/`broken` 仅述安装与运行健康，非公开成熟度口径，也不新增健康/能力态权威） | 零改动（rules.md 属包内工件由 validate.py 校验） |
| `component-distill` | 已有跨 run 组件/token 提案 | 只出报告，不自动晋升；新增投入仍受能力冻结约束 |

根目录 `.claude/` 中的维护者命令与配置仅保留在本地，不随仓库或安装包分发，也不是贡献前提。

## 运行工件

现行决策见 [ADR-0029](../adr/0029-vnext-closed-loop-final-state.md)，产品契约以包内 references 为准；旧研发原型仅留本地。落码要点：

- **档位**：每个 run 的 `plan.md` 头部必写 `run-profile` 结构化块（tier P1|P2|P3 + 判据核对 + 跳过清单 + 升档事件）；升档自动、降档需用户；G12 机器复盘。
- **成形**：`ux-spec` S0-S6 会话工件 `.scratch/<run>/shaping/`（shaping-log.jsonl + 派生 queue.json），G9 校验出口。
- **规则**：注册表 `skills/design-playbook/references/rules.md`（索引，条目分片在同目录 `rules/`；G8 产品级 + run 级共享解析器）；项目级治理日志 `rules-governance.jsonl`（仅用户决定性事件）。
- **设计决策**：decision-report 顶块后记录五项决策预检，再追加 DD 条目块（R/C/E 三档，G10）；E 档确认搭乘 preview 事务。预检只记录，不新增门禁或强制升档。
- **craft 检查**：复用现有检查强度和 status 权限。S3 / fact 硬项不能逐 run 豁免，适用的 S2 豁免必须绑定规则版本、理由与证据，S1 观察和 S0 正向/信息记录不阻塞。`CRAFT-12` 默认模板信号为 advisory protocol-check，与 `DECIDE-01` 的方向选择检查分工。圆角、边界、图标、hover 和动效的值检查以项目 token 为准，详见 [craft 参考](../../packages/design-playbook/skills/craft-guard/references/craft.md#craft-value-checks)。
- **评审**：point-back 六块报告（+Positive/Coverage/Limitations）+ `invalidated:` 失效集 + finding 附加字段；G11 消费 Coverage statement（P3 档强制五态×页面采样矩阵块）。[域覆盖](../../packages/design-playbook/skills/ui-evaluator/references/rubric.md#domain-coverage) 按注册表家族顺序逐项记录 `reviewed / not reviewed / blocked` 与理由；Coverage 的未审域行和 Limitations 保留所有缺口，不改变现有 verdict。
- **示例**：`packages/design-playbook/examples/`（export-entry P2 / export-upgrade P3 / dogfood S6 自举全链 / rules-governance 治理走查）。

## Release gate

见[发布清单](release-checklist.md)：静态部分由 CI 自动运行，会话级步骤仍手动。本文和维护者辅助命令均不授权发布或恢复招募。

## Bundled MCP adapters（G5 preview / G6 evidence）

Preview 与 Evidence 的 MCP 运行时随主插件打包（`packages/design-playbook/mcp/` + 带 `${CLAUDE_PLUGIN_ROOT}` 的 `.mcp.json`）；marketplace 安装即注册 `preview_prototype` 与 `execute_capture_plan` 两个工具，无需第二个包。`packages/design-playbook-preview/`、`packages/design-playbook-evidence/` 仅是兼容 launcher + 文档。orchestrator 仍按存在性探测：`preview*` 确认后才进 Fill（G5）；`observe*` 依 spec L6 派生 capture plan，产物绑定进 `.scratch/<run>/evidence/manifest.jsonl`（G6）——binding 与 verdict 归 design-playbook，runtime 永远归 provider。

适配器缺席不降级协议：缺席 = 显式 `blocked` / `not-applicable` 记录或既有通道回落，永不静默跳过、永不臆断 pass（预览缺席记 run-profile 跳过清单一行，取证缺席记 ledger `result: blocked` 回流 R5）。

## 跨平台适配器（ADR-0042）

`npx design-playbook init <agent>` 从包内声明生成各平台适配器。分层语义见 [ADR-0042](../adr/0042-multi-platform-adapter-generator.md)，当前库存见 [adapter_matrix.py](../../packages/design-playbook/scripts/adapter_matrix.py)，不再以个人 spec 作共享权威。生成产物禁止手改；版本升级后重跑 `python packages/design-playbook/scripts/generate_adapter.py codex`，由 validate/doctor 检查漂移。
