<div align="center">

<img src="packages/design-playbook/showcase/screenshots/hero.png" alt="design-playbook — 给 coding agent 的 Design I/O" width="100%" />

# design-playbook

### *为 coding agent 提供带证据的 UI 交付闭环。*

[![Version](https://img.shields.io/badge/Version-0.25.10-2DD4BF?style=flat-square&logo=semver&logoColor=black)](https://www.npmjs.com/package/design-playbook)
[![License](https://img.shields.io/badge/License-MIT-2DD4BF?style=flat-square&logo=opensourceinitiative&logoColor=black)](./packages/design-playbook/LICENSE)
[![Plugin](https://img.shields.io/badge/Claude%20Code-Plugin-2DD4BF?style=flat-square&logo=claude&logoColor=black)](#-试一把)
[![Skills](https://img.shields.io/badge/Skills-9-2DD4BF?style=flat-square)](#-skills-与命令)
[![Commands](https://img.shields.io/badge/Commands-8-2DD4BF?style=flat-square)](#-skills-与命令)
[![Codex](https://img.shields.io/badge/Codex-ready-2DD4BF?style=flat-square)](./packages/design-playbook/codex/AGENTS.md)

</div>

---

## ✅ 对照声明的判据和证据评审 UI

> **Agent 不能给自己的 UI 打分。** design-playbook 让它们逐判据拿出证明：必需证据缺失时判据保持 `blocked`；跳过评审器仍会产出 `audited: false` 骨架——绝不是已审计的 Pass。

面向使用 coding agent 修改既有 Web UI 的前端或产品工程师，design-playbook 把需求、验收判据、证据与修复责任人串起来。发现指回所属声明，阻塞性发现回流修复，评审器永远不替代具名人工角色的语义批准。

| 面 | 由谁承载 |
| :--- | :--- |
| **带证据的验收** | `ui-evaluator` + point-back 台账：评审器在全新只读子上下文中、按显式工件允许集评审——这是会话隔离，不是文件系统沙箱；发现必须引用绑定判据的证据，闭环轨迹是 run 产物，不是聊天摘要 |
| **存量产品的 UI 改动** | `design-baseline` 在改动既有产品之前先发现、校验或生成项目 `DESIGN.md` |

| | |
| :---: | :---: |
| ![Point-back 发现](packages/design-playbook/showcase/screenshots/03-point-back.png) | ![六层 spec](packages/design-playbook/showcase/screenshots/01-spec.png) |
| **每条发现都指回它的声明** | **spec 写在任何 UI 之前** |

### 当前阶段

> [!NOTE]
> 截至 2026-09-26，项目处于**维护者自用与维护阶段（含有界例外）**，catalog 提交和参与者招募均已暂停。现有安装路径继续保留；内部 dogfood、历史案例和自动回放不构成外部采用或自愿复用证据。新增能力 spec 只是提案，不代表实施或发布承诺。恢复活动须经维护者明确决定，不因日期到达或内部测试通过而自动恢复。
>
> 登记在 [ADR-0045](docs/adr/0045-external-evidence-spend-gate.md) 的有日期例外：[前端改动只读摘要](docs/subsystems/run-console.zh.md)（2026-09-25）与 [Preview 视觉编辑能力](docs/adr/0047-preview-visual-editing-capability.md)（2026-10-09，仅本地验证）。这不恢复招募、catalog 提交或发布，也不宣称已测得提效。

## ⚡ 一条命令，三份产物

证据背后的机制是一条链路：

```text
/design-playbook:design-io <你的 UI 需求>
```

一次 Design I/O run 使用随包内置的 MCP 配置，在宿主支持且运行前提满足时，将三类核心产物记录在 `.scratch/<run>/`：

| 产物 | 拥有什么 |
| :--- | :--- |
| **1 · `spec.md`** | 六层的"什么是好"声明（意图 → 验收），写在任何 UI 之前 |
| **2 · 决策报告** | 骨架 + 组件语义，写在任何代码之前 |
| **3 · Point-back 台账** | 每条验收发现都写明它违反的是哪条声明，外加闭环轨迹 |

## 🎬 试一把

**Claude Code**

```text
/plugin marketplace add https://github.com/Bandersnatch0x/design-playbook.git
/plugin install design-playbook@design-playbook
```

**Codex**

```bash
codex plugin marketplace add Bandersnatch0x/design-playbook
codex plugin add design-playbook@design-playbook
```

然后带命名空间调用（裸 `/design-io` 仅是 `--plugin-dir` 开发态别名）：

```text
/design-playbook:design-io <你的 UI 需求>
```

用 Cursor、Windsurf、Gemini CLI 等 30 个受支持的 agent？见 [🌐 跨平台安装](#-跨平台安装)。诚实降级：30 个里有 22 个走的是生成的 `AGENTS.md` 地板（编排契约 + MCP 安装指南，命令退化为提示文档）——每一档实际拿到什么，分层表写得明明白白。

<details>
<summary>Codex 安装细节、MCP fallback 与运行前提</summary>

Codex 安装细节、marketplace 不可用时的 `[mcp_servers.*]` 直配 fallback、preview 前置条件：见 [`packages/design-playbook/codex/AGENTS.md`](./packages/design-playbook/codex/AGENTS.md)。

**运行前提**：受支持的宿主已注册相应 MCP 工具，内置运行时需要 Python 3，Preview 需要本地浏览器。
运行取证还需要 Playwright 与 Chromium，以及可访问的应用、相应测试数据和登录态。见
[取证安装说明](./packages/design-playbook-evidence/README.md#install--mcp-config)。
可选适配器不可用时会披露限制，但跳过取证不等于必需证据已通过。

</details>

<details>
<summary>本地开发 / 自测</summary>

marketplace catalog 在**仓库根目录**（不在 package 内）：

```text
claude --plugin-dir <绝对路径>/packages/design-playbook      # 开发加载，免安装
/plugin marketplace add <仓库根绝对路径>                     # 本地 marketplace
/plugin install design-playbook@design-playbook

codex plugin marketplace add <仓库根绝对路径>
codex plugin add design-playbook@design-playbook
```

版本权威：`packages/design-playbook/package.json` 与
`packages/design-playbook/.claude-plugin/plugin.json` 保持版本一致；
桥接包、根 catalog、README 徽章、生成的便携 `plugin.json` / `mcp.json` 清单和 Codex 快照均由它们重新生成。

</details>

## 📸 证据，不是承诺

验收记录必须保留证据边界：

| 规则 | 含义 |
| :--- | :--- |
| **Point-back** | 每个验收发现都点名拥有它的 spec、领域规则或工艺声明。不存在无主的"看起来不错" |
| **回流（recirculate）** | blocking 发现回流到 owning 阶段直到闭环；闭环轨迹本身就是 run 产物的一部分 |
| **不能静默跳过** | 跳过审计仍会产出 point-back 骨架，但标记 `audited: false`——strict 校验不把它当已审计结果放行 |
| **缺失不等于不适用** | 必需证据缺失为 `blocked`；`not-applicable` 必须有未触发的适用条件与理由，不能因为取证工具不可用就判不适用 |
| **修复证明** | 声称完成可见状态修复的闭包必须点名判据，并绑定 `before` / `after` 两次采集且 SHA-256 不同；字节变化本身不能单独证明判据通过 |

[历史案例与用户旅程](./packages/design-playbook/showcase/README.md#user-journey)：三次独立任务，外加一个[完整的当前实跑](./packages/design-playbook/showcase/case-reader/index.html)（案例阅读器）——规格、真实预览确认、Fill、工艺审计、运行取证、评审、静态交付全程打包，并附[跨 run 回顾报告](./packages/design-playbook/showcase/run-review-2026-09-08.md)。SwarSight 队列案例保留了规格、设计决策与评审修复记录，早于当前计划交接和运行取证要求。

下列图片是该历史案例的内容说明图，不是工作流执行的原始截屏：

| | |
| :---: | :---: |
| **1 · ux-spec**——写 UI 之前的六层 spec | **2 · ui-picker**——写代码之前的决策报告 |
| ![六层 spec](packages/design-playbook/showcase/screenshots/01-spec.png) | ![决策报告](packages/design-playbook/showcase/screenshots/02-decision-report.png) |
| **3 · ui-evaluator**——point-back + 回流闭环 | **历史结果**——六项案例检查，不是当前门禁矩阵 |
| ![Point-back 发现](packages/design-playbook/showcase/screenshots/03-point-back.png) | ![历史案例检查摘要](packages/design-playbook/showcase/screenshots/04-gates.png) |

**预览评审工作台**——检查设计、定位反馈，再确认或要求修改。控制壳还带一项有界的[视觉编辑能力](docs/adr/0047-preview-visual-editing-capability.md)（缩放、拖拽移动、经检查器改文字与颜色；仅本地验证，无源码写入器）。[已收录的人工确认记录](./packages/design-playbook/showcase/README.md#case-b) 来自独立的入驻表单任务，不是队列案例的确认，也不代表产品实现已通过验收：

Preview MCP 还接受可选的 `scene_set` 声明。集合评审管理一个不可变、按 revision 固定的集合：显式方向、步骤/状态、document 或 bridge 激活，以及可观察的 bridge checks——每个 bridge 场景必须证明声明的状态，而不是仅凭加载成功。所选方向的全部场景与公共场景构成必需覆盖；其他方向记录为未选，改变方向会清空原选择下的检查信用。DD 绑定的条目通过 `ddBinding.candidateByDirection` 冻结 directionId 到 candidate id 的一对一映射，confirm 记录真实选择。`confirm` 写入带集合范围的常规 `confirm-round-*.json`；`skip`/`revise`/`abort` 不写 confirm 文件，其规范结果从 `preview/log.md` 中唯一的 `scene_set_result` 块读取。源或集合变化、失效的激活 epoch 或新轮次都不会复用旧确认；必须开新轮/新 revision 重新评审。场景视觉编辑按 activation 段结算：编辑后立即确认会等待真实编辑回执并要求最新检查信用，换景前先排空当前段，回访在干净 frame 重放已封存段且不改写原 wrapper、不追加信用。值冲突或重放失败会阻断该场景。该能力只产生评审证据：`writesSource` 为 `false`，不修改业务源码。详见 [preview-ops](./packages/design-playbook/skills/design-playbook/references/preview-ops.md)。

<a href="packages/design-playbook/showcase/screenshots/05-preview-confirm.png"><img src="packages/design-playbook/showcase/screenshots/05-preview-confirm.png" alt="Preview 确认工作台——批注后确认或打回" width="640" /></a>

查看[三类案例及各自的证据边界](./packages/design-playbook/showcase/README.md)，或打开[完整的当前实跑](./packages/design-playbook/showcase/case-reader/index.html)——其中包含接续暂停点与生成的静态交付包。重试界面来自另一任务，使用本地模拟数据，不执行插件。

## 🔁 一条链路跑到底

先声明什么是好，再对着声明生成，最后对着同一份声明验收。每个 run 执行同一条可预测的 **Design I/O** 链路：

```text
design-baseline? → reference-intake? → ux-spec? → plan? → (native-craft?)
  → ui-picker → (preview*) → fill → craft-guard† → (observe*†) → ui-evaluator†
                              ▲                                       │
                              └────────────── recirculate ───────────┘
```

六个**声明**拥有"什么是好"（`spec` · `domain` · `craft` · `design` · `components` · `template`）；两个**契约**管工作怎么进链路（`skill` 管时机，`evaluator` 管验收 + 回流）。

<details>
<summary>标记图例（<code>?</code> / <code>*</code> / <code>†</code>）</summary>

| 标记 | 含义 |
| :--- | :--- |
| `?` | 条件入场——已有产品的 UI 修改先跑 `design-baseline?`；需求里带截图 / URL / 类比时再跑 `reference-intake?` |
| `*` | 适配器阶段——仅在其打包的 MCP 工具注册时运行；否则跳过，绝不硬报错 |
| `†` | 用户可选审计阶段（设计决策记录 [ADR-0033](./docs/adr/0033-audit-acceptance-user-preferences.md)）——首次运行问一次，选择记入 `.design-playbook/preferences.yaml`（版本化；本机覆盖写在 gitignore 的 `preferences.local.yaml`） |

</details>

## 🧩 Skills 与命令

包内九个 skill（`/design-playbook:<名>`）：

| Skill | 职责 |
| :--- | :--- |
| `design-playbook` | 🎯 编排（全链路；run-profile 档位定档 P1/P2/P3） |
| `design-baseline` | 🧭 初始化发现、校验或从已有 UI 生成项目 `DESIGN.md` 草稿 |
| `reference-intake` | 📎 参考契约（截图/URL/类比 → Keep/Change/Do not copy） |
| `ux-spec` | 📋 六层 spec 声明（S0-S6 成形会话：问题/假设/确认批次 + 会话工件） |
| `ui-picker` | 🧱 骨架 + 组件语义 + 设计决策条目（记录/对比/探索三档），附只记录的决策预检 |
| `craft-guard` | 🛡️ 按项目基线检查层级、反馈、动效与默认模板信号 |
| `native-craft` | 🖥️ 桌面原生手感声明 |
| `ui-evaluator` | ✅ 验收包含规则家族的域覆盖与显式未审域。每个发现都指回所属声明，blocking 发现回流重修；以会话隔离的只读 fork 运行（不是文件系统沙箱），产出者对话不是输入 |
| `component-distill` | 已有跨 run 组件/token 晋升提案，只出报告；持久晋升需用户裁决，不属于单 run 管线 |

**八个命令**：`design-io`（全链路）· `ux-spec`（只出 spec）· `ui-review`（只验收）· `run-review`（跨 run 复盘）· `run-status`（阶段与恢复叙述）· `run-handoff`（为已评审 run 出静态交付包）· `doctor`（安装面健康）· `component-distill`（跨 run 提案，不自动晋升）

### 设计检查

- [决策预检](packages/design-playbook/skills/ui-picker/SKILL.md#precheck-record-only) 记录 brief 贴合、信息顺序、交互完成度、产品特异性和视觉克制。风险必须可见，不强制改变决策档位。
- [检查强度](packages/design-playbook/skills/craft-guard/SKILL.md#check-intensity) 复用现有 S3 / fact 硬项、绑定证据的 S2 豁免，以及 S1 观察和 S0 正向或信息记录。规则 status 仍决定豁免权限。
- [CRAFT-12 默认模板信号](packages/design-playbook/skills/design-playbook/references/rules/craft.md#craft-12--template-default-signals) 将渲染结果与 brief、基线和方向决策对照，保持 advisory protocol-check，不是自动风格检测器或阻塞性审美规则。
- [craft 值检查](packages/design-playbook/skills/craft-guard/references/craft.md#craft-value-checks) 检查圆角、边界、图标字重协调、hover 能力和动效时序，以项目 token 为准，不套用通用数值表。
- [域覆盖](packages/design-playbook/skills/ui-evaluator/references/rubric.md#domain-coverage) 为每个规则家族记录 `reviewed / not reviewed / blocked`。Coverage 和 Limitations 显式保留未审域；六块报告与 verdict 规则不变。

## 🎚️ Run 档位（P1/P2/P3）

每个 run 在 `plan.md` **run-profile** 块声明档位——流程重量与变更后果成正比。**升档自动**（纠偏信号一出现即升档并补走新增环节），降档需用户。

<details>
<summary>档位矩阵</summary>

| 档 | 范围 | 门禁面 |
| :--- | :--- | :--- |
| **P1** 点修 | 单一 owning 层 point-back 修复，不触碰 decided 字段 | 注册表子集求值；R4/R5（+R2 行级）路由 |
| **P2** 标准 | 基线内功能变更（新判据、R/C 决策） | 适用谓词全求值；成形会话 + G9/G10 |
| **P3** 全量 | decided 字段修订（supersedes）、结构性重构、E 档决策 | G1-G13 全谱（G13 仅在存在参考契约时触发）+ 采样矩阵完整执行 |

</details>

档位与重入决策见 [ADR-0029](./docs/adr/0029-vnext-closed-loop-final-state.md)。维护者说明见[中文文档入口](./docs/README.md)。

## 🔌 适配器（随主插件打包）

Preview / Evidence MCP 运行时已放进主插件（`packages/design-playbook/mcp/` +
带 `${CLAUDE_PLUGIN_ROOT}` 的 `.mcp.json`）。marketplace 安装即注册两个工具，
无需第二包；orchestrator 仍会**探测**，宿主无 MCP 工具时跳过对应步骤。

| 适配器 | MCP 工具 | 启用 | 说明 |
| :--- | :--- | :--- | :--- |
| `design-playbook-preview` | `preview_prototype` | `preview*` 人工确认门（G5） | 已打包；需系统 Edge/Chrome 弹窗（缺失回退默认浏览器） |
| `design-playbook-evidence` | `execute_capture_plan` | `observe*` 运行时取证（G6），含渲染态设计 token 探针——需 Playwright + Chromium | 已打包；取证在运行时仍可选 |

文档：[preview](./packages/design-playbook-preview/#install--mcp-config) · [evidence](./packages/design-playbook-evidence/#install--mcp-config)

## 🌐 跨平台安装

```bash
npx design-playbook init <agent>
# 或: python packages/design-playbook/scripts/generate_adapter.py <agent>
```

| 层级 | 平台 | 获得内容 |
| :--- | :--- | :--- |
| **Tier 1**（原生） | Claude Code、Codex | 完整保真——skills、commands、MCP、漂移检查快照 |
| **Tier 2**（生成） | Cursor、Gemini CLI、OpenCode、Windsurf、GitHub Copilot、Zed | skills 以各平台 rules 格式输出 + 项目级 MCP 配置；commands 降级为提示文档 |
| **Tier 3**（兜底） | Kiro、Amp、Jules、Qwen Code 等共 22 个——`npx design-playbook --list` | 含 orchestrator 合约 + MCP 安装指南的 `AGENTS.md` |

Claude Code 为原生平台。Tier 2/3 为生成适配器，已诚实说明降级内容。Tier 1–2 宿主还会把整套 skills 落到项目级 `.agents/skills/`（含 references）；Claude 保持自身布局——插件直接读包内 `skills/`，不生成落点副本；Tier 3 兜底层只发 `AGENTS.md`，任何一层拿到的安装面都不超过该行声明的能力类。当前库存见[适配器矩阵](./packages/design-playbook/scripts/adapter_matrix.py)，分层语义见 [ADR-0042](./docs/adr/0042-multi-platform-adapter-generator.md)。

## 🔗 与生态组合

不是又一套风格/色板库——本插件管**交付链路、证据语义与验收闭环**，与其余各就其位：

| 包 | 用来做 |
| :--- | :--- |
| **design-playbook** | 参考? → 规格? → plan? → 骨架 → 可选 preview* → 填充 → 工艺检查 → 可选 observe* → point-back |
| [ui-ux-pro-max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) | 风格 / 色板 / 字体检索 |
| `frontend-design` | 反模板视觉方向 |
| [native-feel-skill](https://github.com/yetone/native-feel-skill) | 原生手感深度（WebView、IPC、内存） |

## 🪞 边界与实话

- **多模态**——截图内容理解依赖**宿主模型的视觉能力**。插件本身只做图片登记（locator + SHA-256 + metadata）；无视觉宿主改骑你给的文字说明。
- **Run Console**——已交付、状态 **experimental（实验性）**：本地单 run 控制台，把已有 run 产物投影成运营者可直接读的意图、来源判定、阻塞来源与下一 owner（含派生 Repair Packet，以及 `run-status` 发出的显式 `open-console` 延续动作）。保持**本地、受试用门禁约束**（尚未获得外部授权）、不是云端 Workspace、永远不会成为第二运行态权威。
- **MCP 打包配置**：marketplace 路径包含包内 MCP 运行时配置；registry 发布包可能未包含根 MCP 配置，需要宿主显式注册。
- **Windows 上的 Console loopback**：本地 Console 使用 loopback 传输；历史 dogfood 曾遇到传输中断，不能把本地 loopback 当作固定平台保证。
- **证明 vs 形态**——`scripts/validate_run.py` 默认执行**完整验收**：preview、证据、Coverage、合法 run-profile、存在 baseline 时的 baseline 校验与修复证明缺一即失败，不因缺失而跳过；`--legacy` 才是显式的纯结构检查，显式 `--require-*` 选择也只保留它点名的范围。两者都不宣称每个未来 run 自动就是高质量 UI。历史结论仅适用于各自记录的案例，不代表当前完整链路通过，也不是统计保证。

## 📄 许可

MIT（原创内容）。见 [`LICENSE`](./packages/design-playbook/LICENSE) + [`NOTICE`](./packages/design-playbook/NOTICE)。不主张任何第三方 playbook 内容的权利。

仓库同时承载 [design-playbook-workbench](./packages/design-playbook-workbench/README.md)——ADR-0045 授权的独立单维护者、仅回环本地设计资产工作台；它不属于可安装插件，也尚未在任何渠道分发。

仓库结构、维护脚本与工程壳在门面之后：[package README](./packages/design-playbook/README.md) · [docs/agents](./docs/agents) · [贡献指南](./.github/CONTRIBUTING.zh-CN.md)。

GitHub Issues 只供使用者报告问题和反馈。内部 spec、plan、research 和工作票只留本地、不提交，
边界见[票据政策](./docs/agents/issue-tracker.md)。

维护者：[自动化验收](./docs/agents/automated-acceptance.md) 说明完整矩阵与独立项目操作流程回放。模拟审查输入只是回归夹具，不是外部试用证据。

---

<div align="center">

[English](README.md) · [实测展示](./packages/design-playbook/showcase) · [Releases](./docs/releases) · [Workflow](./docs/agents/product-workflow.md)

</div>
