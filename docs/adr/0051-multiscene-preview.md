# ADR-0051：版本绑定的多场景 Preview

## 状态

2026-12-04 记录，2026-12-05 修订为 v3。维护者已明确批准启动多场景 Preview，并委托按推荐路径完成实施决策。本记录是 [ADR-0045](0045-external-evidence-spend-gate.md) 的具名有界例外，不是实现或验收证据。v1 与 v2 独立前置复评均未通过；v3 记录 N01、N02 裁决并待独立复评，功能验收尚未完成。2026-12-06：多场景激活与评审覆盖切片已在本机完成实现与证据（A03–A08、A10、A18、A19、A21–A23）；编辑结算与修改重审已在本机完成实现与证据（A07、A09、A11–A16）；最终集成与独立验收尚未完成。2026-12-08：对实现提交 `93577b5` 的固定字节完成第四次独立复验（4b），结论为 PASS，范围限于本机可执行项：preview 浏览器矩阵 285/285 执行、F1–F53 全部关闭、非浏览器与独立项目旅程通过。以下项未勾选为完成并保持未验证：macOS 浏览器腿 BLOCKED(platform)、真实屏幕阅读器 NOT-RUN、真实断网与真人键盘旅程未执行、WSL/Linux 未重跑。因此本记录的状态是「本机可执行范围内已复验通过，平台与人工项未闭合」，不是最终验收通过。

本记录仅覆盖下述能力，不恢复 catalog 提交、招募、外部试验或发布。独立代理评审和测试通过都不成为新的授权来源。

## 决策

### 单一入口与确认归属

既有 `preview_prototype` 工具在每轮评审管理一个不可变、版本固定的场景集合。一次性 HTML 仍是原型输入，显式选择的本机 loopback live route 仍受支持。可直接打开的内部 HTML、静态交付、iframe、Console 和 Workbench 都不是另一个正式评审或确认入口。

场景明确表示设计方向、步骤和交互态的组合，不自动展开所有组合。修改标题不算激活。frame 必须激活声明状态并返回绑定匹配的回执及可观察状态检查。激活只对当前 state epoch 有效。宿主自发状态变化必须先通知 bridge；bridge 在批注、编辑、检查、离开和确认前后复核 checks。失效会永久清除该 epoch 的检查信用，需新 activation 才能恢复。访问、显式检查和最终确认分别建模。回执只证明声明的观察，不证明主观质量或人类身份。

`transaction.py` 继续按 [ADR-0013](0013-preview-decision-transaction.md) 独占决定与持久化。durable decision entry 是 transaction 的审计和恢复依据，不是 reader 的第二语义权威。只有 `user_confirmed` 结果生成有效当前 `confirm-round-*.json` 并支持确认。不引入逐场景 confirm 文件或第二个决定 token。skip、revise、abort 等非确认处置不写 confirm 文件；其规范结果只写入 log 的 canonical 结果块，离线 reader 直接从 log 读取并校验。事务返回的 `confirm_record_path` 为空。此规则沿用 ADR-0008 与 ADR-0013 的既有工件语义。

### 绑定与隔离

场景集合具有显式 ID、revision 和 canonical 内容摘要。场景事件、批注、定位、几何快照和可视编辑都绑定集合摘要、round、sceneId、sourceHash、精确 route 和 activationId。selector 不能单独标识跨场景对象。每次激活都使用新的 activationId，回到已访问场景也不例外。其他 frame 或旧 activation 的消息不得修改当前状态。

激活从干净 frame 状态开始，只恢复该场景已经收件且仍有效的预览编辑。旧编辑段的原 activation 与摘要保留，新重放回执引用原段，新编辑绑定新 activation，重放不增加信用。切换前 shell 结算在途编辑，或者明确阻塞切换。取消导航不宣称撤销或回滚已经发出的编辑。源或集合漂移使整轮失效。新轮保留历史证据，但不继承检查信用、旧编辑的证据信用或确认。依赖未知时整集合失效，本增量不做局部失效优化。

集合 submission、result 与 handoff 使用同一 Python owner 定义的版本化契约。MCP 返回与 log 均保留场景身份、原绑定、所选范围、错误及历史/未选标记。确认结果的 confirm 绑定对应 log 结果摘要；非确认结果只保存在 log canonical 块中，由 reader 直接读取和校验。集合 reader 不把 decision entry 当第二语义输入。集合调用不向旧顶层 anchors/visual_edits/visual_handoff 压平多个场景，legacy 非集合调用不变。编码链只消费当前有效范围的意图，历史和未选仅作上下文；交接不授予源码写入权。

### 明示 G5 增量语义

仅对新的场景集合协议，G5 增加当前场景绑定有效和检查覆盖完整两个条件。所选方向的全部场景以及公共场景必须被检查。其他方向明确记录为未选，不暗示通过。改变所选方向会清空原选择下的检查信用。集合字段缺失或损坏的新记录不能降级套用旧记录规则。

[ADR-0008](0008-preview-feedback-floor.md) 的 skip 不写 confirm 规则在新集合协议下继续有效。skip 不构成成功确认，也不满足 G5 floor；既有 skip 的 `floor_pass=true` 只是免评标记，不是反馈通过的裁决。本增量仅让集合协议沿用同一工件规则，撤销 v2 文档中的非确认 false confirm 要求。

覆盖是独立的结构判定，不替代或重定义 ADR-0008 feedback floor。transaction 对所选评审范围内的反馈、批注和编辑应用既有 floor。所有提交的 anchor 仍须完整且绑定正确，包括保留的未选方向批注。只有范围内有效的操作者 shell 编辑能提供纯编辑 floor 信用。空白轮、skip、abort 和 timeout 都不能因覆盖完成变成确认。

同一场景内的有效编辑继续以 locator/property 识别对象，viewport 和 change kind 只作来源信息。不同场景的编辑不能相互抵消。当前绑定、覆盖、既有 floor 和显式最终提交全部满足后，才能得到 `confirmed=true`。form/POST 信任边界与 first-decision-wins token 不变。

只有 confirm 要求完整 coverage、floor、当前有效 frame/source 和 drain。revise 可以在方向未选、场景未检查、bridge 失败或有限 drain 超时后保存合法已收集反馈及错误并非确认结束。skip/abort 不变确认，结构校验、token 信任边界与 first-decision-wins 仍生效。

方向选择不使用最终处置 options。DD 场景显式冻结 directionId 到 candidate id 的一对一映射，ui-picker 依据实际方向结果写 selection，既有 G10 linkage 校验核对 mapping、DD selection 与 confirm 一致。非 DD 集合不自动获得 DD 确认用途，不新增 gate。

旧单场景输入和 durable records 保留原规则。不重写旧记录，不把旧记录升级为集合覆盖证明，不给新源、集合或轮次复用旧确认。这是新协议对 G5 的明示扩展，不追溯提高旧 floor，不新增独立 gate。

### versions 冻结边界

[ADR-0027](0027-preview-versions-lifecycle.md) 的冻结边界保持不变。`versions` 与 `compatibility` 仅维护既有版本工件、state_at/timeline 和日志投影兼容，不新增 scene-set 字段或集合确认范围、not-selected、stale/unknown 展示。新集合轮在 versions 面不受支持。供冻结 DecisionAccess 使用的 `transaction.load_entry`/`valid_entries` 保持 v1-only 校验，内部集合读取与生产 log 投影另由 transaction 承担。`state_at` 读旧轮返回原值，读新集合 v2 轮沿既有未知 schema 的 `TransactionConflict` 拒绝；包含集合轮的 `timeline` 同样拒绝整次读取，不静默过滤或返回部分历史。错误保持 `details.error=preview_transaction`、`retryable=false` 及该轮 artifact，不新增错误 API。`VERSION_SCHEMA_VERSION`、既有 public function 表面与 authoring caller 不扩张。没有新增 MCP tool 不能证明 versions 没有新增行为。

新集合语义由 scene_set、integrity、transaction 派生 reader 与 Console 承担。compatibility 的日志拼接继续维护原契约，不解析集合语义；transaction 提供的完整集合 canonical 块保持原样，只追加旧 versions 段。没有旧 version 工件时返回原 decision_log。不删除或迁移 versions 子系统，也不改变其旧事件回放语义。验收必须混合旧 version 工件与新集合轮，固定上述 state_at/timeline 的值与拒绝结果，并证明旧工件、旧版本段和集合日志块均保持完整。

### 实施边界

范围包括 `packages/design-playbook/mcp/preview/`、相关测试、需要适配新 schema 的既有 G5 和只读确认消费者、G10 的集合方向 linkage、必要的契约生成器，以及说明变化的既有 README、skill 和操作文档。ui-picker 的 SKILL.md 与 decisions.md 同步最终处置和方向映射，并删除 options=candidate labels 的指导；A23 以“用户选 B、映射候选 B、DD 错写 A 复用同 decision_id 触发既有 G10 linkage 失败、修正后通过”为行为边界，不新增 gate。消费者读取共享 Preview integrity 事实，不自行推导确认或覆盖。

Console 的窄适配限于 snapshot_builder、snapshot_v1.schema、source_registry、contract.py 的场景源漂移原因枚举、app.js 中 execution.preview 的只读摘要及文案，以及对应回归和现有 snapshot 契约生成物。它展示记录版本、所选/未选范围、缺口与 current/stale/unknown，不增加写入或确认入口。关闭 live host 后不能把历史记录有效显示成当前 live 已确认。

保留现有摘要固定的组件 runtime 和无构建分发。原型允许原生 HTML 或宿主框架。排除 runtime 升级、新增依赖、全项目构建链、完整 Console 或 Workbench 迁移。前端契约由 Python owner 生成或提供，不维护第二份手写 schema。

本能力是对 [ADR-0047](0047-preview-visual-editing-capability.md) 既有编辑范围及 [ADR-0048](0048-staged-ui-runtime-migration.md) 仅等价替换的 Stage P 范围的具名扩展。它不开放 Stage R，不扩大 Stage W。独立资产列表试点的原字节、验收缺口及禁止 push、PR、merge、tag、发布的限制不变。

插件不写宿主业务源码。保持 `writesSource=false`、iframe 隔离、既有 CSP 和 loopback 防护、源观察、vendor digest pins 及离线分发。不新增 skill、command、MCP server、collector、adapter row、多人协作或证据权威。

## 验收与交付

按可演示行为闭环实施。先让单场景集合贯穿持久化重读，再实现多方向、步骤、状态和隔离批注，然后完成编辑结算与修改重审，最后集成并独立验收。首个切片不代表本能力完成。文档随每个行为切片同步。

最终验收将固定提交及实际文件字节绑定到完整适用的 [CI 矩阵](../../.github/workflows/ci.yml)。还须完成独立完整浏览器与独立项目复跑、新增测试逐项独立审查、分离的 Standards/Spec 评审和 spec-to-code 核查。失败、跳过、缺平台和未运行项保持可见。自动键盘或可访问性树检查不是实际读屏验收。旧读屏和 Workbench 未完成项不因此关闭。

本记录不授权 commit、push、PR、merge、tag、部署、发布或删除证据。后续交付仍遵守现有流程和各动作的独立授权。
