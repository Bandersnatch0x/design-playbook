# Craft audit (队列监控升级 — P3 全量档 dogfood)

Registry: `skills/design-playbook/references/rules.md`, full catalog (P3 run: 适用谓词全求值). Seven-column rows; applicability predicates evaluated per entry. 横切五条目同步求值（a11y/resp/perf applicable；i18n/sec not-applicable 附理由）。

| ID@ver | Applicability | Predicate reason / missing proof | Result | Rendered evidence | Source evidence | Exception check | Positive fix |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CRAFT-01@1 | applicable | - | clear | 主列表与控制台不并置第二主行动；全局暂停为控制台治理动作而非页面主行动 | 仅批量重试在操作条使用 primary 变体 | 单主行动符合场景 | - |
| CRAFT-02@1 | applicable | - | clear | 运行列表与 feed 均为可比较行式条目，未卡片化 | Table 承载行记录；feed 条目固定高度行式 | 可比较运维行不适用卡片例外 | - |
| CRAFT-03@1 | applicable | - | clear | 页面分区无框；仅对话框与抽屉有界 | 控制台/列表/侧区靠间距与字重分区 | 有界对话框是真实框工具 | - |
| CRAFT-04@1 | applicable | - | clear | 中性面主导；语义色仅状态命名（running/paused/failed） | 状态徽标使用独立语义令牌 | 无单色系例外诉求 | - |
| CRAFT-05@1 | applicable | - | clear | 控件几何各自特定；无泛化胶囊 | 按钮与徽标使用各自控件半径 | 无品牌几何例外诉求 | - |
| CRAFT-06@1 | applicable | - | clear | 紧凑控制台层级用结构与字重 | 控制台与主列表共用层级令牌，无 display 字号 | 无 hero 场景主张 | - |
| CRAFT-07@1 | applicable | - | clear | 全局暂停/恢复图标按钮带可访问名（R4 修复后） | evidence/L6.2-pause-trace.json a11y 复走查 | 破坏性动作（中止）保留显式文字 | - |
| CRAFT-08@2 | not-applicable | 本 run 表面无装饰动效（进度反馈用条目级进度文字与 busy 态，未引入动画） | - | - | - | 无动效面可查 | - |
| A11Y-01@1 | applicable | - | clear | 控制台 feed 条目与全局控制均有可访问名称与 role；暂停失败 toast role=alert | evidence/L6.2-pause-trace.json a11y 复走查（首轮缺口见 R4 finding，已闭合） | 无已声明豁免 | - |
| RESP-01@1 | applicable | - | clear | 声明视口 1280x800 下主路径与控制台跨页路径可用 | 响应式行为符合声明视口组 | 契约仅声明桌面视口 | - |
| I18N-01@2 | not-applicable | 单语控制台（zh-CN），无 i18n 声明（无 i18n.* 契约字段，L1 未声明多语言用户群） | - | - | - | 单语声明成立 | - |
| PERF-01@2 | applicable | - | clear | 长运行有持续进度感（feed 条目级进度逐 tick 更新；全局暂停 busy 即时反馈） | evidence/L6.2-pause-trace.json 反馈序列 | 反馈相称性未承诺耗时阈值（契约无阈值声明） | - |
| SEC-01@3 | not-applicable | 声明范围无敏感操作新增（敏感模拟参数默认脱敏沿用；全局暂停非敏感操作） | - | - | - | 无敏感面可查 | - |
| COPY-01@1 | blocked | 条目 2026-08-28 注册，晚于本 run 存档（2026-08-14）；主动语态与动作命名一致性审查所需的全流程文案清单未采集 | - | - | - | - | - |
| COPY-02@1 | blocked | 条目 2026-08-28 注册，晚于本 run 存档；用户侧命名审查所需的界面名词与实现命名对照未采集 | - | - | - | - | - |
| COPY-03@2 | blocked | 条目 2026-08-28 注册，晚于本 run 存档；错误信息语气审查所需的错误态文案样本未采集 | - | - | - | - | - |
| A11Y-02@2 | blocked | 条目 2026-08-28 注册，晚于本 run 存档；可见键盘焦点判定所需的聚焦态截图与键盘走查未采集（a11y 树无法证明视觉属性） | - | - | - | - | - |
| CRAFT-09@2 | blocked | 条目 2026-08-28 注册，晚于本 run 存档；归档缺审计面样式源——filled-ui.md 为声明性产物索引不含样式源，candidates/preview 为一次性原型资产而非填充面源码 | - | - | - | - | - |
| CRAFT-10@1 | blocked | 条目 2026-08-28 注册，晚于本 run 存档；归档缺审计面源标记与结构装置的视觉捕捉——evidence 仅交互轨迹与 a11y 树 JSON，无填充面标记源归档 | - | - | - | - | - |
| DECIDE-01@1 | applicable | - | clear | 选中方向为全局 run console 构成重组（candidates/console-region.html 草图 + preview round 1/2 用户确认），非未审视的默认外观收敛 | DD-0001 理由可回溯 l1.scenes（切页续读）与 PERF-01 比较轴及经用户确认的布局段突破；DD-0002 理由可回溯 l6.c4（跨视图状态闭环）与运行中心第一步方向——均引用 brief 具体事实 | 常规方向经比较矩阵沿 brief 轴证成，非未审视默认；无基线默认方向身份声明 | - |

注：2026-08-28 注册批（COPY-01/02/03、A11Y-02、CRAFT-09/10、DECIDE-01）晚于本 run 存档；按三态谓词补记——blocked 行在理由列点名缺失的证据面；DECIDE-01 依归档内可读的决策报告求值为 applicable。
| STATE-01@2 | applicable | - | clear | 运行 feed 条目级进度持续更新（进行中项逐条指名） | Fill 声明条目级进度 + evidence 进度语义 | - | - |
| STATE-02@2 | applicable | - | clear | 「无运行时 feed 不渲染」为 spec 声明边界：无 feed 时控制台不呈现空集合区 | Fill 声明边界条目（L 边界对齐） | 例外成立——空呈现即 spec 声明的产品行为 | - |
| STATE-03@2 | applicable | - | clear | 暂停失败 toast（role=alert）+ 失败项保留并支持圈选批量重试 | Fill 声明（失败 toast + 批量重试操作条） | - | - |
| A11Y-03@1 | blocked | 条目 2026-10-10 注册，晚于本 run 存档；各外观下的计算色对比度测量未采集 | - | - | - | - | - |
| A11Y-04@1 | blocked | 条目 2026-10-10 注册，晚于本 run 存档；各声明视口下的命中区探针行未采集 | - | - | - | - | - |
| A11Y-05@1 | blocked | 条目 2026-10-10 注册，晚于本 run 存档；计算字号与 200% 文本缩放截图未采集 | - | - | - | - | - |
| A11Y-06@1 | blocked | 条目 2026-10-10 注册，晚于本 run 存档；灰度截图与状态绑定走查未采集 | - | - | - | - | - |
| SEC-02@1 | blocked | 条目 2026-10-10 注册，晚于本 run 存档；临时视图的 Esc / Return / Tab 键盘走查未采集 | - | - | - | - | - |
| STATE-04@1 | blocked | 条目 2026-10-10 注册，晚于本 run 存档；通知出现与消失的时间戳及 live-region 语义未采集 | - | - | - | - | - |
| CRAFT-11@1 | blocked | 条目 2026-10-10 注册，晚于本 run 存档；样式源码与声明刻度的比对未采集 | - | - | - | - | - |
| CRAFT-12@1 | blocked | 条目 2026-12-03 注册，晚于本 run 存档；未采集首屏、重复区块与 brief、基线及方向决策的渲染和源码对照 | - | - | - | - | - |
| STATE-05@1 | blocked | 条目 2026-12-08 注册，晚于本 run 存档；运行步骤进度绑定与运行事件携带的步骤标识未采集 | - | - | - | - | - |
| STATE-06@1 | blocked | 条目 2026-12-08 注册，晚于本 run 存档；审批面的动作、对象、可逆性、代价与响应分支未采集 | - | - | - | - | - |
| STATE-07@1 | blocked | 条目 2026-12-08 注册，晚于本 run 存档；暂停原因、恢复后果与恢复后步骤连续性未采集 | - | - | - | - | - |
| STATE-08@1 | blocked | 条目 2026-12-08 注册，晚于本 run 存档；终态分类、已完成与未完成步骤及下一责任人未采集 | - | - | - | - | - |
| STATE-09@2 | blocked | 条目 2026-12-09 注册，晚于本 run 存档；生成期播报节奏与跟随滚动未采集 | - | - | - | - | - |
| ACT-01@4 | blocked | 条目 2026-12-14 注册，晚于本 run 存档；存档未采集控件命中与禁用状态证据 | - | - | - | - | - |
