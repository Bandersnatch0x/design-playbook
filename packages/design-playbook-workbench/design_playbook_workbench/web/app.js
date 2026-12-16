// Workbench project entry. Vanilla ES module: no framework, no storage,
// no remote request. The session token lives in this module's memory only.
// Routes come from /routes.js, generated from client_routes.py.

const ROUTES = window.DPBUI.workbenchRoutes;

const state = {
  token: null,
  // 会话一旦失效就是本页的终态：旧 token 不再复用，迟到的成功也不得
  // 重开认证界面。
  sessionFailed: false,
  panelTriggerStack: [],
  // 被当前子面板遮住的父面板仍是“挂起”，不是“关闭”：它的在途读取可以
  // 落地，返回时也不必重读。显式关闭或被新上下文替换的面板不在此列。
  suspendedPanels: new Set(),
  currentProjectId: null,
  serverCurrentProjectId: null,
  projects: [],
  candidate: null,
  proposalsProject: null,
  proposals: [],
  details: new Map(),
  assetsProject: null,
  assets: [],
  selectedAssetId: null,
  selectedAsset: null,
  tokensProject: null,
  tokensAsset: null,
  tokensBuffer: null,
  tokensThemes: [],
  documentProject: null,
  documentAsset: null,
  documentBuffer: null,
  canvasProject: null,
  canvases: [],
  canvas: null,
  canvasDocument: null,
  canvasCounter: 0,
  canvasBoardId: null,
  canvasSelection: [],
  canvasHistory: { canUndo: false, canRedo: false },
  canvasInstances: new Map(),
  canvasQueue: [],
  // 已确认丢弃、但尚未随导航落定的命令。它们留在队列里维持本地镜像与
  // 打开失败后的可重试性，但在集合里期间不参与任何保存批次。
  canvasDiscardHold: new Set(),
  canvasSaveState: "idle",
  canvasInFlight: null,
  // 显式丢弃推进这个代号：丢弃前发出的请求即使失败，也不能把命令回填成
  // 一份新的草稿。
  canvasDraftEpoch: 0,
  // 每次排入本地命令都推进这个序号，供“发出时的快照”判断其后是否又有
  // 编辑。它不参与读取时效，也不改变请求协议。
  canvasEditSerial: 0,
  // 会话失效后必须离场的草稿仍是本页内存里的内容：归属不依赖面板是否可见。
  retainedCanvasDraft: null,
  navigationBlocked: false,
  canvasView: { scale: 1, x: 0, y: 0 },
  canvasTimers: { debounce: null, deadline: null },
  canvasSnapshotUrl: null,
  snapshots: [],
  context: null,
  contextProjectId: null,
  workProject: null,
  workRequests: [],
  workSelectedId: null,
  ownerProject: null,
  ownerRuns: [],
  ownerRun: null,
  lifeProject: null,
  lifeData: null,
  lifeSelected: null,
  lifeRefReport: null,
  removedProjects: [],
};

const elements = {
  sessionState: document.getElementById("session-state"),
  sessionError: document.getElementById("session-error"),
  sessionErrorMessage: document.getElementById("session-error-message"),
  addPanel: document.getElementById("add-panel"),
  probeForm: document.getElementById("probe-form"),
  probeButton: document.getElementById("probe-button"),
  projectPath: document.getElementById("project-path"),
  candidate: document.getElementById("candidate"),
  candidatePath: document.getElementById("candidate-path"),
  candidateIdentity: document.getElementById("candidate-identity"),
  candidateScope: document.getElementById("candidate-scope"),
  registerForm: document.getElementById("register-form"),
  registerButton: document.getElementById("register-button"),
  projectName: document.getElementById("project-name"),
  cancelCandidate: document.getElementById("cancel-candidate"),
  refreshButton: document.getElementById("refresh-button"),
  listEmpty: document.getElementById("list-empty"),
  listHeading: document.getElementById("list-heading"),
  listError: document.getElementById("list-error"),
  projectPanel: document.getElementById("project-panel"),
  table: document.getElementById("project-table"),
  rows: document.getElementById("project-rows"),
  removedProjects: document.getElementById("removed-projects"),
  removedProjectList: document.getElementById("removed-project-list"),
  workspaceHeader: document.getElementById("workspace-header"),
  workspaceWelcome: document.getElementById("workspace-welcome"),
  workspaceWelcomeTitle: document.getElementById("workspace-welcome-title"),
  workspaceWelcomeBody: document.getElementById("workspace-welcome-body"),
  workspaceOverview: document.getElementById("workspace-overview"),
  workspaceTitle: document.getElementById("workspace-title"),
  ovAssets: document.getElementById("ov-assets"),
  ovCanvas: document.getElementById("ov-canvas"),
  ovWork: document.getElementById("ov-work"),
  ovOwner: document.getElementById("ov-owner"),
  ovLife: document.getElementById("ov-life"),
  ovProposals: document.getElementById("ov-proposals"),
  workspacePath: document.getElementById("workspace-path"),
  workspaceState: document.getElementById("workspace-state"),
  workspaceGrants: document.getElementById("workspace-grants"),
  wsAssets: document.getElementById("ws-assets"),
  wsCanvas: document.getElementById("ws-canvas"),
  wsWork: document.getElementById("ws-work"),
  wsOwner: document.getElementById("ws-owner"),
  wsLife: document.getElementById("ws-life"),
  wsProposals: document.getElementById("ws-proposals"),
  rowTemplate: document.getElementById("project-row-template"),
  live: document.getElementById("live"),
  proposalsPanel: document.getElementById("proposals-panel"),
  proposalsHeading: document.getElementById("proposals-heading"),
  proposalsScope: document.getElementById("proposals-scope"),
  proposalsError: document.getElementById("proposals-error"),
  proposalsUndo: document.getElementById("proposals-undo"),
  proposalsUndoText: document.getElementById("proposals-undo-text"),
  proposalsUndoButton: document.getElementById("proposals-undo-button"),
  proposalsEmpty: document.getElementById("proposals-empty"),
  proposalItems: document.getElementById("proposal-items"),
  proposalTemplate: document.getElementById("proposal-template"),
  proposalsClose: document.getElementById("proposals-close"),
  assetsPanel: document.getElementById("assets-panel"),
  assetsHeading: document.getElementById("assets-heading"),
  assetsScope: document.getElementById("assets-scope"),
  assetsFilter: document.getElementById("assets-filter"),
  assetsQuery: document.getElementById("assets-query"),
  assetsKind: document.getElementById("assets-kind"),
  assetsCapability: document.getElementById("assets-capability"),
  assetsError: document.getElementById("assets-error"),
  assetsEmpty: document.getElementById("assets-empty"),
  assetItems: document.getElementById("asset-items"),
  assetTemplate: document.getElementById("asset-template"),
  assetDetail: document.getElementById("asset-detail"),
  assetDetailHeading: document.getElementById("asset-detail-heading"),
  assetDetailKind: document.getElementById("asset-detail-kind"),
  assetDetailLifecycle: document.getElementById("asset-detail-lifecycle"),
  assetDetailCapabilities: document.getElementById("asset-detail-capabilities"),
  assetDetailRevision: document.getElementById("asset-detail-revision"),
  assetManifest: document.getElementById("asset-manifest"),
  assetLocators: document.getElementById("asset-locators"),
  assetWarnings: document.getElementById("asset-warnings"),
  assetPreviewFrame: document.getElementById("asset-preview-frame"),
  assetPreviewNote: document.getElementById("asset-preview-note"),
  assetPreviewExternal: document.getElementById("asset-preview-external"),
  assetPreviewStatic: document.getElementById("asset-preview-static"),
  assetPreviewDynamic: document.getElementById("asset-preview-dynamic"),
  assetPreviewEnable: document.getElementById("asset-preview-enable"),
  assetDesignSystemControls: document.getElementById("asset-design-system-controls"),
  assetDesignSystem: document.getElementById("asset-design-system"),
  assetDesignSystemHint: document.getElementById("asset-design-system-hint"),
  assetsClose: document.getElementById("assets-close"),
  tokensPanel: document.getElementById("tokens-panel"),
  tokensHeading: document.getElementById("tokens-heading"),
  tokensScope: document.getElementById("tokens-scope"),
  tokensError: document.getElementById("tokens-error"),
  tokensValidation: document.getElementById("tokens-validation"),
  tokensValidationErrors: document.getElementById("tokens-validation-errors"),
  tokensDocument: document.getElementById("tokens-document"),
  tokensSave: document.getElementById("tokens-save"),
  tokensPublish: document.getElementById("tokens-publish"),
  tokensReload: document.getElementById("tokens-reload"),
  tokensStatus: document.getElementById("tokens-status"),
  tokensTheme: document.getElementById("tokens-theme"),
  tokensPreviewRefresh: document.getElementById("tokens-preview-refresh"),
  tokensPreviewNote: document.getElementById("tokens-preview-note"),
  tokensPreviewFrame: document.getElementById("tokens-preview-frame"),
  tokensDiffButton: document.getElementById("tokens-diff-button"),
  tokensDiffCounts: document.getElementById("tokens-diff-counts"),
  tokensDiff: document.getElementById("tokens-diff"),
  tokensAffectedNote: document.getElementById("tokens-affected-note"),
  tokensAffected: document.getElementById("tokens-affected"),
  tokensBaselineForm: document.getElementById("tokens-baseline-form"),
  tokensBaselinePath: document.getElementById("tokens-baseline-path"),
  tokensBaselineButton: document.getElementById("tokens-baseline-button"),
  notesForm: document.getElementById("notes-form"),
  notesPath: document.getElementById("notes-path"),
  notesText: document.getElementById("notes-text"),
  notesResult: document.getElementById("notes-result"),
  tokensBaselineResult: document.getElementById("tokens-baseline-result"),
  tokensClose: document.getElementById("tokens-close"),
  assetDocumentControls: document.getElementById("asset-document-controls"),
  assetDocumentHint: document.getElementById("asset-document-hint"),
  assetOpenDocument: document.getElementById("asset-open-document"),
  createComponent: document.getElementById("create-component"),
  createPage: document.getElementById("create-page"),
  documentPanel: document.getElementById("document-panel"),
  documentHeading: document.getElementById("document-heading"),
  documentScope: document.getElementById("document-scope"),
  documentError: document.getElementById("document-error"),
  documentValidation: document.getElementById("document-validation"),
  documentValidationErrors: document.getElementById("document-validation-errors"),
  documentEditorTitle: document.getElementById("document-editor-title"),
  documentEditorHint: document.getElementById("document-editor-hint"),
  documentText: document.getElementById("document-text"),
  documentSave: document.getElementById("document-save"),
  documentPublish: document.getElementById("document-publish"),
  documentReload: document.getElementById("document-reload"),
  documentStatus: document.getElementById("document-status"),
  componentInstance: document.getElementById("component-instance"),
  instanceParams: document.getElementById("instance-params"),
  instanceRender: document.getElementById("instance-render"),
  instanceNote: document.getElementById("instance-note"),
  instanceVariants: document.getElementById("instance-variants"),
  instanceStates: document.getElementById("instance-states"),
  instanceSlots: document.getElementById("instance-slots"),
  instanceFrame: document.getElementById("instance-frame"),
  pageDistill: document.getElementById("page-distill"),
  distillForm: document.getElementById("distill-form"),
  distillNodes: document.getElementById("distill-nodes"),
  distillName: document.getElementById("distill-name"),
  distillResult: document.getElementById("distill-result"),
  documentClose: document.getElementById("document-close"),
  canvasPanel: document.getElementById("canvas-panel"),
  canvasHeading: document.getElementById("canvas-heading"),
  canvasScope: document.getElementById("canvas-scope"),
  canvasError: document.getElementById("canvas-error"),
  canvasCreateForm: document.getElementById("canvas-create-form"),
  canvasName: document.getElementById("canvas-name"),
  canvasSelect: document.getElementById("canvas-select"),
  canvasReload: document.getElementById("canvas-reload"),
  canvasFork: document.getElementById("canvas-fork"),
  canvasRetry: document.getElementById("canvas-retry"),
  canvasSaveState: document.getElementById("canvas-save-state"),
  canvasBoardSelect: document.getElementById("canvas-board"),
  canvasBoardAdd: document.getElementById("canvas-board-add"),
  canvasZoomIn: document.getElementById("canvas-zoom-in"),
  canvasZoomOut: document.getElementById("canvas-zoom-out"),
  canvasZoomLabel: document.getElementById("canvas-zoom-label"),
  canvasFit: document.getElementById("canvas-fit"),
  canvasUndo: document.getElementById("canvas-undo"),
  canvasRedo: document.getElementById("canvas-redo"),
  canvasGroup: document.getElementById("canvas-group"),
  canvasDuplicate: document.getElementById("canvas-duplicate"),
  canvasDelete: document.getElementById("canvas-delete"),
  canvasSnapshot: document.getElementById("canvas-snapshot"),
  canvasSnapshotNote: document.getElementById("canvas-snapshot-note"),
  canvasSnapshotFrame: document.getElementById("canvas-snapshot-frame"),
  canvasViewport: document.getElementById("canvas-viewport"),
  canvasStage: document.getElementById("canvas-stage"),
  canvasSelection: document.getElementById("canvas-selection"),
  canvasNodeProps: document.getElementById("canvas-node-props"),
  canvasBoardProps: document.getElementById("canvas-board-props"),
  canvasInstanceProps: document.getElementById("canvas-instance-props"),
  canvasInstanceInfo: document.getElementById("canvas-instance-info"),
  canvasInstanceParams: document.getElementById("canvas-instance-params"),
  canvasInstanceApply: document.getElementById("canvas-instance-apply"),
  canvasInstanceUpgrade: document.getElementById("canvas-instance-upgrade"),
  canvasDirtyNote: document.getElementById("canvas-dirty-note"),
  propX: document.getElementById("prop-x"),
  propY: document.getElementById("prop-y"),
  propWidth: document.getElementById("prop-width"),
  propHeight: document.getElementById("prop-height"),
  propContent: document.getElementById("prop-content"),
  propContentLabel: document.getElementById("prop-content-label"),
  propContentApply: document.getElementById("prop-content-apply"),
  propGap: document.getElementById("prop-gap"),
  propPadding: document.getElementById("prop-padding"),
  propDirection: document.getElementById("prop-direction"),
  propColumns: document.getElementById("prop-columns"),
  propAlign: document.getElementById("prop-align"),
  propSpacingApply: document.getElementById("prop-spacing-apply"),
  propToken: document.getElementById("prop-token"),
  propTokenApply: document.getElementById("prop-token-apply"),
  boardWidth: document.getElementById("board-width"),
  boardHeight: document.getElementById("board-height"),
  boardResize: document.getElementById("board-resize"),
  canvasClose: document.getElementById("canvas-close"),
  assetCanvasControls: document.getElementById("asset-canvas-controls"),
  assetIntoCanvas: document.getElementById("asset-into-canvas"),
  flowFrom: document.getElementById("flow-from"),
  flowTo: document.getElementById("flow-to"),
  flowKind: document.getElementById("flow-kind"),
  flowLabel: document.getElementById("flow-label"),
  flowAdd: document.getElementById("flow-add"),
  flowList: document.getElementById("flow-list"),
  flowError: document.getElementById("flow-error"),
  schemeWidth: document.getElementById("scheme-width"),
  schemeHeight: document.getElementById("scheme-height"),
  schemeDevice: document.getElementById("scheme-device"),
  schemeRules: document.getElementById("scheme-rules"),
  schemeRegions: document.getElementById("scheme-regions"),
  schemeAcceptance: document.getElementById("scheme-acceptance"),
  schemeSave: document.getElementById("scheme-save"),
  schemeDerive: document.getElementById("scheme-derive"),
  schemeNote: document.getElementById("scheme-note"),
  schemeError: document.getElementById("scheme-error"),
  snapshotCreate: document.getElementById("snapshot-create"),
  snapshotList: document.getElementById("snapshot-list"),
  compareLeft: document.getElementById("compare-left"),
  compareRight: document.getElementById("compare-right"),
  compareRun: document.getElementById("compare-run"),
  compareNote: document.getElementById("compare-note"),
  compareGrid: document.getElementById("compare-grid"),
  compareLeftFrame: document.getElementById("compare-left-frame"),
  compareRightFrame: document.getElementById("compare-right-frame"),
  compareLeftCaption: document.getElementById("compare-left-caption"),
  compareRightCaption: document.getElementById("compare-right-caption"),
  contextBuild: document.getElementById("context-build"),
  contextConfirm: document.getElementById("context-confirm"),
  contextFiles: document.getElementById("context-files"),
  contextState: document.getElementById("context-state"),
  contextStale: document.getElementById("context-stale"),
  contextContent: document.getElementById("context-content"),
  contextExclusions: document.getElementById("context-exclusions"),
  contextError: document.getElementById("context-error"),
  workPanel: document.getElementById("work-panel"),
  workHeading: document.getElementById("work-heading"),
  workScope: document.getElementById("work-scope"),
  workError: document.getElementById("work-error"),
  workList: document.getElementById("work-list"),
  workDetail: document.getElementById("work-detail"),
  workDetailHeading: document.getElementById("work-detail-heading"),
  workDetailState: document.getElementById("work-detail-state"),
  workDetailCapability: document.getElementById("work-detail-capability"),
  workDetailContext: document.getElementById("work-detail-context"),
  workDetailExpiry: document.getElementById("work-detail-expiry"),
  workDetailPlan: document.getElementById("work-detail-plan"),
  workHandoff: document.getElementById("work-handoff"),
  workHandoffNote: document.getElementById("work-handoff-note"),
  workAttempt: document.getElementById("work-attempt"),
  workAttempts: document.getElementById("work-attempts"),
  workResult: document.getElementById("work-result"),
  workResultList: document.getElementById("work-result-list"),
  workTitle: document.getElementById("work-title"),
  workGoal: document.getElementById("work-goal"),
  workStack: document.getElementById("work-stack"),
  workExpiry: document.getElementById("work-expiry"),
  workReuse: document.getElementById("work-reuse"),
  workAdapt: document.getElementById("work-adapt"),
  workNew: document.getElementById("work-new"),
  workRequired: document.getElementById("work-required"),
  workContextNote: document.getElementById("work-context-note"),
  workCreate: document.getElementById("work-create"),
  workReload: document.getElementById("work-reload"),
  workConsent: document.getElementById("work-consent"),
  workCancel: document.getElementById("work-cancel"),
  workConfirmCancel: document.getElementById("work-confirm-cancel"),
  workRetry: document.getElementById("work-retry"),
  workReject: document.getElementById("work-reject"),
  workCopyHandoff: document.getElementById("work-copy-handoff"),
  workClose: document.getElementById("work-close"),
  ownerPanel: document.getElementById("owner-panel"),
  ownerHeading: document.getElementById("owner-heading"),
  ownerScope: document.getElementById("owner-scope"),
  ownerError: document.getElementById("owner-error"),
  ownerRun: document.getElementById("owner-run"),
  ownerReload: document.getElementById("owner-reload"),
  ownerRunNote: document.getElementById("owner-run-note"),
  ownerCriteria: document.getElementById("owner-criteria"),
  ownerEvidence: document.getElementById("owner-evidence"),
  ownerFindings: document.getElementById("owner-findings"),
  ownerConfirmations: document.getElementById("owner-confirmations"),
  ownerClose: document.getElementById("owner-close"),
  lifePanel: document.getElementById("life-panel"),
  lifeHeading: document.getElementById("life-heading"),
  lifeScope: document.getElementById("life-scope"),
  lifeError: document.getElementById("life-error"),
  lifeFilter: document.getElementById("life-filter"),
  lifeReload: document.getElementById("life-reload"),
  lifeProjectArchive: document.getElementById("life-project-archive"),
  lifeProjectUnarchive: document.getElementById("life-project-unarchive"),
  lifeProjectNote: document.getElementById("life-project-note"),
  lifeOverviewLoad: document.getElementById("life-overview-load"),
  lifeOverviewNote: document.getElementById("life-overview-note"),
  lifeOverviewList: document.getElementById("life-overview-list"),
  lifeList: document.getElementById("life-list"),
  lifeDetail: document.getElementById("life-detail"),
  lifeDetailName: document.getElementById("life-detail-name"),
  lifeDetailState: document.getElementById("life-detail-state"),
  lifeArchive: document.getElementById("life-archive"),
  lifeUnarchive: document.getElementById("life-unarchive"),
  lifeTrash: document.getElementById("life-trash"),
  lifeRestore: document.getElementById("life-restore"),
  lifeReferences: document.getElementById("life-references"),
  lifeDelete: document.getElementById("life-delete"),
  lifeDeleteConfirm: document.getElementById("life-delete-confirm"),
  lifeDeleteConfirmBody: document.getElementById("life-delete-confirm-body"),
  lifeDeleteCancel: document.getElementById("life-delete-cancel"),
  lifeDeleteConfirmButton:
    document.getElementById("life-delete-confirm-button"),
  lifeRefsNote: document.getElementById("life-refs-note"),
  lifeRefs: document.getElementById("life-refs"),
  lifeClose: document.getElementById("life-close"),
  settingsOpen: document.getElementById("settings-open"),
  settingsPanel: document.getElementById("settings-panel"),
  settingsError: document.getElementById("settings-error"),
  settingsDiagnostics: document.getElementById("settings-diagnostics"),
  settingsClose: document.getElementById("settings-close"),
  backupDest: document.getElementById("backup-dest"),
  backupCreate: document.getElementById("backup-create"),
  backupNote: document.getElementById("backup-note"),
  backupVerifyPath: document.getElementById("backup-verify-path"),
  backupVerify: document.getElementById("backup-verify"),
  backupVerifyNote: document.getElementById("backup-verify-note"),
  restorePath: document.getElementById("restore-path"),
  restoreTarget: document.getElementById("restore-target"),
  restoreRun: document.getElementById("restore-run"),
  restoreNote: document.getElementById("restore-note"),
};

function announce(message) {
  elements.live.textContent = "";
  window.setTimeout(() => {
    elements.live.textContent = message;
  }, 10);
}

let dialogOpen = null;

function openDialog({ message, defaultValue, text }) {
  if (dialogOpen) dialogOpen.finish(text ? null : false);
  return new Promise((resolve) => {
    const opener = document.activeElement;
    const backdrop = document.createElement("div");
    backdrop.id = "dpb-dialog";
    backdrop.className = "dialog-backdrop";
    const box = document.createElement("div");
    box.className = "dialog-box";
    box.setAttribute("role", text ? "dialog" : "alertdialog");
    box.setAttribute("aria-modal", "true");
    box.setAttribute("aria-labelledby", "dpb-dialog-message");
    const body = document.createElement("p");
    body.id = "dpb-dialog-message";
    body.className = "dialog-message";
    body.textContent = message;
    box.append(body);
    let input = null;
    if (text) {
      input = document.createElement("input");
      input.type = "text";
      input.className = "dialog-input";
      input.value = defaultValue || "";
      input.setAttribute("aria-labelledby", "dpb-dialog-message");
      box.append(input);
    }
    const actions = document.createElement("div");
    actions.className = "dialog-actions";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "secondary dialog-cancel";
    cancel.textContent = "取消";
    const ok = document.createElement("button");
    ok.type = "button";
    ok.className = "dialog-ok";
    ok.textContent = "确定";
    actions.append(cancel, ok);
    box.append(actions);
    backdrop.append(box);
    const finish = (value) => {
      document.removeEventListener("keydown", onKey, true);
      backdrop.remove();
      dialogOpen = null;
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
      resolve(value);
    };
    const accept = () => finish(text ? input.value : true);
    const dismiss = () => finish(text ? null : false);
    const onKey = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        dismiss();
      } else if (event.key === "Enter" && input && event.target === input) {
        event.preventDefault();
        accept();
      } else if (event.key === "Tab") {
        const stops = [input, cancel, ok].filter(Boolean);
        const at = stops.indexOf(document.activeElement);
        const next = event.shiftKey
          ? stops[(at <= 0 ? stops.length : at) - 1]
          : stops[(at + 1) % stops.length];
        event.preventDefault();
        next.focus();
      }
    };
    cancel.addEventListener("click", dismiss);
    ok.addEventListener("click", accept);
    document.addEventListener("keydown", onKey, true);
    dialogOpen = { finish };
    document.body.append(backdrop);
    (input || cancel).focus();
    if (input) input.select();
  });
}

function askConfirm(message) {
  return openDialog({ message, text: false });
}

function askText(message, defaultValue) {
  return openDialog({ message, defaultValue, text: true });
}

function newOperationId() {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  const hex = Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
  return "op_" + hex;
}

function workspacePanels() {
  return [elements.assetsPanel, elements.tokensPanel, elements.documentPanel,
    elements.proposalsPanel, elements.canvasPanel, elements.workPanel,
    elements.ownerPanel, elements.lifePanel, elements.settingsPanel];
}

const SESSION_EXPIRED_MESSAGE =
  "会话已失效。请用启动时打印的 启动链接重新打开本页面。";

function sessionUsable() {
  return Boolean(state.token) && !state.sessionFailed;
}

// 项目权限不足也返回 401，不能只按状态码或浏览器时钟判定会话失效。
// api 通过现有只读状态入口确认项目级拒绝；会话级入口没有项目授权分支。
function handleSessionFailure(error, { global = false } = {}) {
  if (!error || error.status !== 401) return false;
  if (!global && !state.sessionFailed) return false;
  failSession(SESSION_EXPIRED_MESSAGE);
  return true;
}

function sessionGoneFailure() {
  const failure = new Error("会话已失效。");
  failure.code = "unauthorized";
  failure.status = 401;
  return failure;
}

// -- 读取有效性：每个读取族一个 token -----------------------------------
// 每个族有自己的序号：列表读取启动详情读取时不会作废列表，无关面板也不能
// 互相误杀。面板 epoch 覆盖隐藏、关闭、重开；scope 覆盖项目与本次读取所需的
// 选中对象（资产、画布、任务、运行、过滤条件）。
const PANEL_READ_SEQ = new Map();
const PANEL_EPOCH = new Map();

function panelEpoch(panel) {
  return PANEL_EPOCH.get(panel) || 0;
}

function invalidatePanel(panel) {
  if (!panel) return;
  PANEL_EPOCH.set(panel, panelEpoch(panel) + 1);
}

function beginPanelRead(family, panel, scope, currentScope = () => liveReadScope(family)) {
  const seq = (PANEL_READ_SEQ.get(family) || 0) + 1;
  PANEL_READ_SEQ.set(family, seq);
  return { family, seq, epoch: panelEpoch(panel), panel, scope, currentScope };
}

function readScope(project, detailId) {
  return {
    projectId: project ? project.projectId : null,
    detailId: detailId === undefined || detailId === null ? null : detailId,
  };
}

function sameReadScope(left, right) {
  if (!left || !right) return false;
  return (
    left.projectId === right.projectId &&
    left.detailId === right.detailId
  );
}

// 发起读取时的 scope 只是“这次请求要读什么”。是否仍然有效必须对照
// 页面现在指向的项目、对象和面板代次；把发起时 scope 再传回去比较等于
// 自己和自己比，挡不住在途期间的新选择。
function liveReadScope(family) {
  switch (family) {
    case "proposals":
      return readScope(state.proposalsProject);
    case "assets-list":
      return readScope(state.assetsProject);
    case "asset-detail":
    case "asset-preview":
      return readScope(state.assetsProject, state.selectedAssetId);
    case "document":
    case "document-instance":
      return readScope(
        state.documentProject,
        state.documentAsset && state.documentAsset.assetId
      );
    case "tokens-document":
    case "tokens-validation":
    case "tokens-affected":
    case "tokens-preview":
    case "tokens-diff":
      return readScope(
        state.tokensProject,
        state.tokensAsset && state.tokensAsset.assetId
      );
    case "canvas-list":
    case "project-instances":
      // 画布详情由本族序号区分同一项目的不同画布，不需要再比 detailId。
    case "canvas-detail":
      return readScope(state.canvasProject);
    case "canvas-context":
      // 上下文操作还属于发起时的画布；画板与选中对象由调用方另行比较。
      return readScope(
        state.canvasProject,
        state.canvas ? state.canvas.canvasId : null
      );
    case "canvas-preview":
      // 预览描述的是某张画布的某个画板。
      return readScope(
        state.canvasProject,
        state.canvas
          ? `${state.canvas.canvasId}::${state.canvasBoardId || ""}`
          : null
      );
    case "snapshots":
      return readScope(
        state.canvasProject,
        state.canvas && state.canvas.canvasId
      );
    case "work-list":
      return readScope(state.workProject);
    case "work-detail":
      return readScope(state.workProject, state.workSelectedId);
    case "owner-runs":
    case "owner-confirmations":
      return readScope(state.ownerProject);
    case "owner-run":
      return readScope(state.ownerProject, elements.ownerRun.value);
    case "lifecycle-list":
      return readScope(state.lifeProject, elements.lifeFilter.value);
    case "archive-overview":
      return readScope(state.lifeProject);
    case "life-references":
      return readScope(
        state.lifeProject,
        state.lifeSelected && state.lifeSelected.assetId
      );
    default:
      return null;
  }
}

function panelReadIsCurrent(token) {
  if (!token) return false;
  // 挂起的父面板仍属于当前上下文；显式关闭或替换会推进 epoch，仍会失败。
  if (token.panel.hidden && !state.suspendedPanels.has(token.panel)) {
    return false;
  }
  if ((PANEL_READ_SEQ.get(token.family) || 0) !== token.seq) return false;
  if (panelEpoch(token.panel) !== token.epoch) return false;
  const live = token.currentScope();
  return live !== null && sameReadScope(token.scope, live);
}

// 失败记录只活在本页：归属决定替换与清除，导航的既有 token 决定结果是否有效。
const failureNotes = (() => {
  const records = new Map();
  const surfaces = new Map([
    [elements.listError, () => null],
    [elements.assetsError, () => state.assetsProject],
    [elements.documentError, () => state.documentProject],
    [elements.tokensError, () => state.tokensProject],
    [elements.proposalsError, () => state.proposalsProject],
    [elements.canvasError, () => state.canvasProject],
    [elements.contextError, () => state.canvasProject],
    [elements.workError, () => state.workProject],
    [elements.ownerError, () => state.ownerProject],
    [elements.lifeError, () => state.lifeProject],
    [elements.settingsError, () => null],
  ]);
  let serial = 0;

  function render(element) {
    const projectId = readScope(surfaces.get(element)()).projectId;
    const panel = element.closest(".panel");
    const latest = [...records.values()].filter(record =>
      record.element.closest(".panel") === panel &&
      (element === elements.listError || record.projectId === projectId)
    ).sort((left, right) => right.serial - left.serial)[0];
    const visible = !state.sessionFailed && latest && latest.element === element;
    element.textContent = visible ? latest.text : "";
    element.hidden = !visible;
  }

  function refresh() {
    for (const element of surfaces.keys()) render(element);
  }

  function begin(element, operation, project = surfaces.get(element)()) {
    const scope = readScope(project);
    const token = beginPanelRead(
      `failure:${element.id}:${scope.projectId || ""}:${operation}`,
      element.closest(".panel"), scope,
      () => readScope(element === elements.listError ? project : surfaces.get(element)())
    );
    return { element, operation, projectId: scope.projectId, token,
      key: JSON.stringify([element.id, scope.projectId, operation]) };
  }

  function valid(note) {
    return !state.sessionFailed && panelReadIsCurrent(note.token);
  }

  function show(note, error, action, text) {
    if (!valid(note)) return;
    records.set(note.key, { ...note, text: text ?? describeFailure(error, action),
      serial: ++serial });
    refresh();
  }

  function clear(note) {
    if (!valid(note)) return;
    records.delete(note.key);
    refresh();
  }

  function dismiss(panel) {
    for (const [key, record] of records) {
      if (record.element.closest(".panel") !== panel) continue;
      if (record.projectId === readScope(surfaces.get(record.element)()).projectId) {
        records.delete(key);
      }
    }
    refresh();
  }

  function forgetProject(projectId) {
    for (const [key, record] of records) {
      if (record.projectId === projectId) records.delete(key);
    }
    for (const element of surfaces.keys()) {
      const prefix = `failure:${element.id}:${projectId}:`;
      for (const [family, seq] of PANEL_READ_SEQ) {
        if (family.startsWith(prefix)) PANEL_READ_SEQ.set(family, seq + 1);
      }
    }
    refresh();
  }

  function clearNavigation() {
    clear(begin(elements.listError, "navigation-blocked"));
    clear(begin(elements.listError, "draft-leave"));
  }

  function reset() {
    records.clear();
    refresh();
  }

  return { begin, show, clear, clearNavigation, refresh, dismiss, forgetProject, reset };
})();

function focusIntoPanel(target) {
  const trigger = document.activeElement;
  const panel = target.closest(".panel");
  const panels = workspacePanels();
  // A sibling opened from the project list starts a new navigation path.
  // Nested editors retain their parent and restore it when they close.
  const triggerPanel =
    trigger instanceof Element ? trigger.closest(".panel") : null;
  const parent =
    triggerPanel && triggerPanel !== panel && panels.includes(triggerPanel)
      ? triggerPanel
      : null;
  if (!parent) {
    state.panelTriggerStack = [];
    state.suspendedPanels.clear();
  }
  state.panelTriggerStack.push(trigger instanceof HTMLElement ? trigger : null);
  for (const sibling of panels) {
    if (sibling === panel) continue;
    if (sibling === parent) {
      // 子面板遮住父面板不等于关闭父面板。
      state.suspendedPanels.add(sibling);
    } else {
      state.suspendedPanels.delete(sibling);
      invalidatePanel(sibling);
    }
    sibling.hidden = true;
  }
  failureNotes.refresh();
  syncWorkspaceHome();
  target.setAttribute("tabindex", "-1");
  target.focus();
}

function restorePanelTrigger() {
  const trigger = state.panelTriggerStack.pop();
  if (!trigger || !document.contains(trigger)) {
    // The trigger can be detached (a project switch re-renders the rows);
    // the workspace still has to come back from the panel view.
    syncWorkspaceHome();
    return;
  }
  const parent = trigger.closest(".panel");
  if (workspacePanels().includes(parent)) {
    state.suspendedPanels.delete(parent);
    parent.hidden = false;
  }
  failureNotes.refresh();
  syncWorkspaceHome();
  if (!trigger.closest("[hidden]")) trigger.focus();
}

function formatLocalTime(value) {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleString();
}

function setSessionState(text, kind, audit) {
  elements.sessionState.textContent = text;
  elements.sessionState.dataset.state = kind;
  // The exact server stamp stays available for audit, never as the label.
  if (audit) elements.sessionState.title = audit;
  else elements.sessionState.removeAttribute("title");
}

function failSession(message) {
  // 终态：旧 token 作废，迟到的项目列表或写入结果不能重开认证界面。
  state.sessionFailed = true;
  state.token = null;
  failureNotes.reset();
  navigationEpoch += 1;
  // 已排程的拒绝属于死掉的会话；已发出的请求仍可真实完成，但这里不再
  // 制造新的写入。
  clearPendingReject();
  setSessionState("会话不可用", "failed");
  elements.sessionError.hidden = false;
  elements.sessionErrorMessage.textContent = message;
  // 没有会话就什么都刷新不了：打开的面板会继续描述隐藏标题已不再点名的
  // 项目，设置面板的备份调用也需要同一个会话。它们全部离场。未保存的画布
  // 草稿是页内存，不是面板：它留下并在离页时继续警告，本页不提供写入或恢复
  // 入口。
  closeWorkspacePanels({ keepCanvasDraft: true });
  // The project list cannot be refreshed and may be stale, so it leaves with
  // the rest of the authenticated surface. The error panel is then the first
  // thing in `main` at every width.
  elements.addPanel.hidden = true;
  elements.candidate.hidden = true;
  elements.projectPanel.hidden = true;
  elements.workspaceHeader.hidden = true;
  elements.workspaceOverview.hidden = true;
  elements.workspaceWelcome.hidden = true;
  // The panel that held focus is gone, so focus would fall to the document
  // body. Land on the explanation instead: it is the only thing that can be
  // done with this page now.
  // A dialog left open would keep the page behind its backdrop with the
  // session gone, so it closes first; otherwise focus would land under it.
  if (dialogOpen) dialogOpen.finish(null);
  elements.sessionError.focus();
}

let clickedButton = null;
document.addEventListener(
  "click",
  (event) => {
    const button = event.target instanceof Element ? event.target.closest("button") : null;
    if (!button) return;
    if (button.getAttribute("aria-busy") === "true") {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    clickedButton = button;
    setTimeout(() => {
      if (clickedButton === button) clickedButton = null;
    }, 0);
  },
  true
);

function markBusy(button) {
  const label = button.dataset.busyLabel || "处理中…";
  const previous = {
    text: button.textContent,
    disabled: button.disabled,
    focused: document.activeElement === button,
  };
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  button.textContent = label;
  return () => {
    button.removeAttribute("aria-busy");
    button.textContent = previous.text;
    button.disabled = previous.disabled;
    if (previous.focused && !button.disabled && document.activeElement === document.body) {
      button.focus();
    }
  };
}

const REQUEST_TIMEOUT_MS = 10000;

async function api(path, options = {}) {
  const method = options.method || "GET";
  const busyButton = method === "GET" ? null : clickedButton;
  clickedButton = null;
  const release = busyButton ? markBusy(busyButton) : null;
  try {
    return await sendRequest(path, options);
  } catch (error) {
    // 项目范围的权限拒绝也返回 401，不能只凭状态码判定会话失效。除启动交换
    // 与状态读取自身外，任何 401 都用一次只读状态请求确认会话事实；新增
    // 业务路由也因此不需要维护路径前缀清单。
    if (
      error.status === 401 &&
      sessionUsable() &&
      path !== ROUTES.SESSION &&
      path !== ROUTES.STATUS
    ) {
      try {
        await sendRequest(ROUTES.STATUS);
      } catch (statusError) {
        if (statusError.status === 401) failSession(SESSION_EXPIRED_MESSAGE);
        // 状态读取失败不能证明会话失效；调用方仍显示原操作的权限拒绝。
      }
    }
    // 只读取会话事实，不重发原操作或补偿已发写入。
    throw error;
  } finally {
    if (release) release();
  }
}

async function sendRequest(path, { method = "GET", body } = {}) {
  // 终态之后不再发出新请求，也不再用旧 token 试探。启动交换本身是例外：
  // 它正是取得 token 的那一次请求。
  if (!sessionUsable() && path !== ROUTES.SESSION) {
    throw sessionGoneFailure();
  }
  const headers = {};
  if (state.token) headers.Authorization = "Bearer " + state.token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  let response;
  try {
    response = await fetch(path, {
    signal: controller.signal,
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "omit",
    cache: "no-store",
    redirect: "error",
    referrerPolicy: "no-referrer",
    });
  } catch (error) {
    if (error && error.name === "AbortError") {
      const timeout = new Error("请求超过 10 秒没有应答");
      timeout.code = "timeout";
      timeout.retryable = true;
      throw timeout;
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
  let payload = null;
  try {
    payload = await response.json();
  } catch (error) {
    payload = null;
  }
  if (!response.ok) {
    const failure = new Error(
      payload && payload.error ? payload.error.message : "请求被拒绝"
    );
    failure.code = payload && payload.error ? payload.error.code : "unknown";
    failure.status = response.status;
    failure.retryable = Boolean(payload && payload.error && payload.error.retryable);
    throw failure;
  }
  return payload;
}

function mutation(operationId, payload, expectedCounter) {
  const envelope = { operationId, payload };
  if (typeof expectedCounter === "number") envelope.expectedCounter = expectedCounter;
  return envelope;
}

function describeFailure(error, action) {
  const code = error.code || "unknown";
  // The code stays in the sentence (existing contract, asserted by the
  // browser suite) so a report can be traced; the action is added.
  console.debug("workbench-failure", action, code, error.message);
  if (code === "timeout") {
    return `${action}失败：服务端 10 秒没有应答（timeout）。请点击同一按钮重试。`;
  }
  if (code === "conflict") {
    return (
      `${action}失败：项目状态已变化（conflict）。` +
      "列表已刷新，请基于新状态重试。"
    );
  }
  if (code === "disconnected") {
    return (
      `${action}失败：项目目录当前不可达（disconnected）。` +
      "请确认目录仍存在且当前进程有读取权限；修复后重试，或重新绑定该目录。"
    );
  }
  if (code === "invalid-target") {
    return (
      `${action}失败：该目录不能作为项目目标（invalid-target）。` +
      "请填写已存在的绝对目录，" +
      "不要选择当前用户主目录本身、文件系统根目录、文件、当前进程无读取权限的目录，" +
      "或与工作台数据目录重叠的位置。"
    );
  }
  if (code === "unauthorized") {
    return (
      `${action}失败：当前凭证无权执行（unauthorized）。` +
      "请用启动服务时打印的链接重新打开本页面后再试。"
    );
  }
  if (code === "recovery-required") {
    return (
      `${action}失败：该项目有待恢复写入（recovery-required）。` +
      "请先完成或回滚该次恢复。"
    );
  }
  // An unmapped code keeps its raw message and code (traced by support),
  // and gains the next action the raw message never carries.
  return (
    `${action}失败：${error.message}（${code}）。请重试；` +
    "若持续出现，请在「设置与备份」的诊断区确认服务状态。"
  );
}

function grantLabel(scopes) {
  const labels = {
    read: "只读",
    write: "写入",
    execute: "执行",
    "model-send": "发送给模型",
  };
  if (!scopes || scopes.length === 0) return "无";
  return scopes.map((scope) => labels[scope] || scope).join("、");
}

function currentProject() {
  return state.projects.find(
    (project) => project.projectId === state.currentProjectId
  ) || null;
}

function connectionText(value) {
  return value === "connected"
    ? "已连接"
    : value === "disconnected"
      ? "已断开"
      : value;
}

// Registration does not make a project current, so "no projects at all" and
// "projects but none chosen" are different states: the second one has nothing
// left to register and everything left to choose.
function syncWorkspaceWelcome(hasContent) {
  const registered = state.projects.length > 0;
  elements.workspaceWelcomeTitle.textContent = registered
    ? "选择一个项目"
    : "从一个本机项目开始";
  elements.workspaceWelcomeBody.textContent = registered
    ? "项目已登记，但还没有当前项目。在项目卡上选择「设为当前」，这里就会打开它的资产、画布、任务、验证、生命周期和提案。"
    : "先登记一个本机项目目录。登记后，项目卡会显示连接状态；当前项目会在这里打开资产、画布、任务、验证、生命周期和提案。";
  elements.workspaceWelcome.hidden = hasContent;
}

// A panel must never outlive the project it was opened for. Switching projects
// closes them in `setCurrentProject`; a list refresh that loses the current
// project (unregister, delete-data) has to do the same, or the panel keeps
// describing a project the header no longer shows.
// The boot guard keeps the first loadProjects() from discarding panels a fast
// user opened while the list was still loading: the session-ready signal fires
// before that first load completes, so early panels would otherwise look
// orphaned even though the boot is still in progress.
let projectsLoaded = false;
function discardOrphanedPanels() {
  if (!projectsLoaded) return;
  if (currentProject()) return;
  // 草稿属于它点名的项目，而不是那个已经从列表消失的项目。移除一行
  // 不等于同意丢弃，所以草稿面板保留到维护者重试或明确丢弃。
  if (state.canvasProject && canvasHasUnsavedEdits()) {
    syncWorkspaceHome();
    return;
  }
  closeProjectPanels();
}

function syncWorkspaceHome() {
  // 会话终态后没有任何工作区入口可以回来：迟到的面板清理链也不能恢复
  // 标题、总览或欢迎区。
  if (state.sessionFailed) return;
  const project = currentProject();
  const anyOpen = workspacePanels().some((panel) => !panel.hidden);
  elements.workspaceHeader.hidden = !project;
  syncWorkspaceWelcome(Boolean(project) || anyOpen);
  elements.workspaceOverview.hidden = !project || anyOpen;
  if (!project) return;
  elements.workspaceTitle.textContent = project.name;
  elements.workspacePath.textContent = project.canonicalPath;
  elements.workspaceState.dataset.state = project.connectionState;
  elements.workspaceState.textContent = connectionText(project.connectionState);
  elements.workspaceGrants.textContent = `授权 ${grantLabel(project.grantScopes)}`;
}

// Both card layouts (the wide operator column and the narrow single column)
// draw one card per project instead of a row of columns, so each is a list
// item named by the table caption. Where the columns are still drawn the real
// table stays: its headers are the only thing tying a cell to its label.
const cardWorkspace = window.matchMedia("(min-width: 1600px), (max-width: 760px)");

function syncProjectTableSemantics() {
  const card = cardWorkspace.matches;
  const head = elements.table.querySelector("thead");
  const caption = elements.table.querySelector("caption");
  if (card) {
    elements.table.setAttribute("role", "list");
    elements.table.setAttribute("aria-label", caption.textContent);
    elements.rows.setAttribute("role", "presentation");
    head.setAttribute("aria-hidden", "true");
  } else {
    elements.table.removeAttribute("role");
    elements.table.removeAttribute("aria-label");
    elements.rows.removeAttribute("role");
    head.removeAttribute("aria-hidden");
  }
  for (const row of elements.rows.querySelectorAll("tr")) {
    if (card) row.setAttribute("role", "listitem");
    else row.removeAttribute("role");
  }
}

cardWorkspace.addEventListener("change", syncProjectTableSemantics);

function applyProjectRow(row, project) {
  const isCurrent = project.projectId === state.currentProjectId;
  row.querySelector(".project-name").textContent = project.name;
  row.querySelector(".current-flag").hidden = !isCurrent;
  row.querySelector(".open-button").hidden = isCurrent;
  row.querySelector(".project-path").textContent = project.canonicalPath;
  const badge = row.querySelector(".state-badge");
  badge.dataset.state = project.connectionState;
  badge.textContent = connectionText(project.connectionState);
  row.querySelector(".grant-list").textContent = grantLabel(project.grantScopes);
  row.querySelector(".rebind-button").hidden =
    project.connectionState === "connected";
}

// The list is rebuilt from scratch, so a row control that started an action
// (remove, rename, rebind) is gone before the reply arrives. Focus falls to
// the body, which sends the next Tab back to the top of the page; the list
// heading keeps the maintainer where the work happened.
function renderProjects() {
  if (state.sessionFailed) return;
  const focusWasInList = document.activeElement instanceof HTMLElement
    && document.activeElement.closest("#project-panel") !== null;
  elements.rows.textContent = "";
  const projects = state.projects;
  elements.listEmpty.hidden = projects.length > 0;
  elements.table.hidden = projects.length === 0;
  for (const project of projects) {
    const fragment = elements.rowTemplate.content.cloneNode(true);
    const row = fragment.querySelector("tr");
    row.dataset.projectId = project.projectId;
    const headers = elements.table.querySelectorAll("th");
    row.querySelectorAll("td").forEach((cell, index) => {
      cell.dataset.label = headers[index].textContent;
    });
    applyProjectRow(row, project);
    row.querySelector(".open-button").addEventListener("click", () => openProject(project));
    wireRowMenu(row);
    row.querySelector(".rename-button").addEventListener("click", () => renameProject(project));
    row.querySelector(".grants-button").addEventListener("click", () => editGrants(project));
    row.querySelector(".proposals-button").addEventListener(
      "click", () => openForProject(project, openProposals));
    row.querySelector(".canvas-button").addEventListener(
      "click", () => openForProject(project, openCanvas));
    row.querySelector(".work-button").addEventListener(
      "click", () => openForProject(project, openWork));
    row.querySelector(".owner-button").addEventListener(
      "click", () => openForProject(project, openOwner));
    row.querySelector(".life-button").addEventListener(
      "click", () => openForProject(project, openLifecycle));
    row.querySelector(".assets-button").addEventListener(
      "click", () => openForProject(project, openAssets));
    row.querySelector(".rebind-button").addEventListener(
      "click", () => rebindProject(project));
    row.querySelector(".remove-button").addEventListener("click", () => removeProject(project));
    elements.rows.appendChild(fragment);
  }
  renderRemovedProjects();
  syncProjectTableSemantics();
  discardOrphanedPanels();
  syncWorkspaceHome();
  if (focusWasInList) {
    const active = document.activeElement;
    if (!(active instanceof HTMLElement) || !active.closest("#project-panel")) {
      elements.listHeading.focus();
    }
  }
}

function renderRemovedProjects() {
  const removed = state.removedProjects || [];
  elements.removedProjects.hidden = removed.length === 0;
  elements.removedProjectList.textContent = "";
  for (const project of removed) {
    const item = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = `${project.name}（已解除登记）`;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "danger";
    button.textContent = "删除工作台项目数据";
    button.addEventListener("click", () => deleteProjectData(project));
    item.append(label, button);
    elements.removedProjectList.appendChild(item);
  }
}

// Refresh what the open reply returned without rebuilding rows: a row the
// maintainer is acting on keeps focus and its open trigger stays attached.
function refreshProjectList() {
  if (state.sessionFailed) return;
  const focused = document.activeElement;
  const rows = Array.from(elements.rows.querySelectorAll("tr"));
  const sameOrder =
    rows.length === state.projects.length &&
    rows.every(
      (row, index) => row.dataset.projectId === state.projects[index].projectId
    );
  if (!sameOrder) {
    renderProjects();
    return;
  }
  rows.forEach((row, index) => applyProjectRow(row, state.projects[index]));
  renderRemovedProjects();
  syncProjectTableSemantics();
  discardOrphanedPanels();
  syncWorkspaceHome();
  // "设为当前" hides itself, so the control the maintainer just activated is
  // no longer focusable and focus falls to the document body. Hand it to the
  // header that now names that project instead of restarting at the top.
  // Only the control that just became current gets this handoff: it names a
  // project the header now shows. A hidden control from another row would
  // move focus to a project the maintainer did not act on.
  if (focused instanceof HTMLElement && focused.classList.contains("open-button")
      && focused.hidden && !elements.workspaceHeader.hidden) {
    elements.workspaceTitle.focus();
  }
}

async function deleteProjectData(project) {
  const failure = failureNotes.begin(elements.listError, "deleteProjectData", project);
  const confirmed = await askConfirm(
    `永久删除「${project.name}」的工作台数据？

` +
      "这会移除资产、修订、画布和任务记录。本地源目录与已导出的备份不受影响，此操作不可撤销。"
  );
  if (!confirmed) return;
  try {
    await api(
      ROUTES.projectAction(project.projectId, "delete-data"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "delete-data",
            projectId: project.projectId,
          }),
        },
      }
    );
    announce("工作台项目数据已删除，本地文件未改动。");
    failureNotes.forgetProject(project.projectId);
    await loadProjects();
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    failureNotes.show(failure, error, "删除项目数据");
  }
}

function closeRowMenu(menu) {
  menu.hidden = true;
  const more = menu.closest("tr")?.querySelector(".more-button");
  if (more) more.setAttribute("aria-expanded", "false");
}

function wireRowMenu(row) {
  const more = row.querySelector(".more-button");
  const menu = row.querySelector(".row-menu");
  const items = () => Array.from(menu.querySelectorAll("button")).filter((b) => !b.hidden);
  const close = (refocus) => {
    closeRowMenu(menu);
    if (refocus) more.focus();
  };
  const open = () => {
    menu.hidden = false;
    more.setAttribute("aria-expanded", "true");
    const first = items()[0];
    if (first) first.focus();
  };
  more.addEventListener("click", () => (menu.hidden ? open() : close(true)));
  more.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" && menu.hidden) {
      event.preventDefault();
      open();
    }
  });
  menu.addEventListener("click", () => close(true), true);
  menu.addEventListener("keydown", (event) => {
    const list = items();
    const at = list.indexOf(document.activeElement);
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      list[(at + 1) % list.length].focus();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      list[(at - 1 + list.length) % list.length].focus();
    } else if (event.key === "Tab") {
      close(false);
    }
  });
}

// One document listener for every row menu. Registering one per row (and per
// rebuild) kept each rebuilt row and its project object alive for the lifetime
// of the page.
document.addEventListener("click", (event) => {
  for (const menu of elements.rows.querySelectorAll(".row-menu")) {
    const row = menu.closest("tr");
    if (menu.hidden || !row || row.contains(event.target)) continue;
    closeRowMenu(menu);
  }
});

let projectsLoadSeq = 0;
// 列表序号只排列表自己的先后；导航代次记录“本页已落到哪个项目”。一次
// 读取启动后若发生了显式切换，它的旧快照不能再把当前项目回退。
let navigationEpoch = 0;
// 显式打开也有自己的序号：两个打开同时在途时，只有最后发起的那个能决定
// 本页落到哪里。更早的回包携带它被处理时刻的旧总览，必须让服务端事实
// 重新说话，而不是让旧快照把当前项目回退。
let projectOpenSeq = 0;

async function loadProjects({ isCurrent = null, saveDraft = true } = {}) {
  const failure = failureNotes.begin(elements.listError, "project-overview");
  const seq = (projectsLoadSeq += 1);
  const navigationAtStart = navigationEpoch;
  try {
    const payload = await api(ROUTES.PROJECTS);
    if (seq !== projectsLoadSeq) return false;
    if (navigationAtStart !== navigationEpoch) return false;
    if (state.sessionFailed) return false;
    if (isCurrent && !isCurrent()) return false;
    failureNotes.clear(failure);
    await applyProjectOverview(payload, { readToken: seq, saveDraft });
    projectsLoaded = true;
    // 读取被接纳不等于导航已收敛：未保存草稿仍可以阻塞导航。
    return seq === projectsLoadSeq && !state.sessionFailed;
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return false;
    if (state.sessionFailed) return false;
    if (seq !== projectsLoadSeq) return false;
    if (navigationAtStart !== navigationEpoch) return false;
    if (isCurrent && !isCurrent()) return false;
    failureNotes.show(failure, error, "读取项目列表");
    return false;
  }
}

function resetCandidate() {
  state.candidate = null;
  elements.candidate.hidden = true;
  elements.projectName.value = "";
}

async function probeFolder(path, excludeProjectId) {
  const body = { path };
  if (excludeProjectId) body.excludeProjectId = excludeProjectId;
  return api(ROUTES.PROBE, { method: "POST", body });
}

async function onProbe(event) {
  const failure = failureNotes.begin(elements.listError, "onProbe");
  event.preventDefault();
  elements.probeButton.disabled = true;
  try {
    const payload = await probeFolder(elements.projectPath.value);
    // 探活成功也可能晚于会话终态：终态页面没有登记入口，迟到的成功不得
    // 重开 candidate 或把焦点从会话说明上挪走。
    if (state.sessionFailed) return;
    failureNotes.clear(failure);
    state.candidate = payload.candidate;
    elements.candidatePath.textContent = payload.candidate.canonicalPath;
    elements.candidateIdentity.textContent = payload.candidate.directoryIdentity;
    elements.candidateScope.textContent = grantLabel(["read"]) + "（默认）";
    elements.projectName.placeholder = payload.candidate.suggestedName;
    elements.candidate.hidden = false;
    elements.registerButton.focus();
    announce("目录已检查，请核对规范化路径与目录身份后确认登记。");
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    resetCandidate();
    failureNotes.show(failure, error, "检查目录");
    announce(elements.listError.textContent);
  } finally {
    elements.probeButton.disabled = false;
  }
}

async function onRegister(event) {
  const failure = failureNotes.begin(elements.listError, "onRegister");
  event.preventDefault();
  if (!state.candidate) return;
  // Disabling the focused submit button and hiding the candidate both move
  // focus to the body, so remember where it was before either happens.
  const focusWasInForm = document.activeElement instanceof HTMLElement
    && document.activeElement.closest("#candidate") !== null;
  elements.registerButton.disabled = true;
  try {
    await api(ROUTES.PROJECTS, {
      method: "POST",
      body: {
        path: state.candidate.canonicalPath,
        candidateId: state.candidate.candidateId,
        name: elements.projectName.value,
        operation: mutation(newOperationId(), {
          action: "register-project",
          path: state.candidate.canonicalPath,
          candidateId: state.candidate.candidateId,
        }),
      },
    });
    failureNotes.clear(failure);
    resetCandidate();
    elements.projectPath.value = "";
    await loadProjects();
    if (focusWasInForm) elements.listHeading.focus();
    announce("项目已登记为只读发现。写入、执行与模型发送需要单独授权。");
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    failureNotes.show(failure, error, "登记项目");
    announce(elements.listError.textContent);
  } finally {
    elements.registerButton.disabled = false;
  }
}

// 面板不能活得比它所属的项目更久：工作区标题和所有打开的面板必须描述同一个
// 项目，正如总览所示。会话失效是例外：面板离场，但未保存的画布草稿是本页
// 内存，不能被清理顺带当成“已保存”。`keepCanvasDraft` 把归属移出面板。
function closeWorkspacePanels({ keepCanvasDraft = false } = {}) {
  // 面板离场后手势没有下一步指针事件可等；先结束它，等在采用前的保存才能
  // 重新校验归属而不是永远挂住。
  cancelCanvasGesture();
  state.suspendedPanels.clear();
  for (const panel of workspacePanels()) {
    invalidatePanel(panel);
    panel.hidden = true;
  }
  elements.assetPreviewFrame.hidden = true;
  elements.assetPreviewFrame.removeAttribute("src");
  elements.instanceFrame.hidden = true;
  elements.instanceFrame.removeAttribute("src");
  elements.tokensPreviewFrame.hidden = true;
  elements.tokensPreviewFrame.removeAttribute("src");
  elements.canvasSnapshotFrame.hidden = true;
  elements.canvasSnapshotFrame.removeAttribute("src");
  state.panelTriggerStack = [];
  state.assetsProject = null;
  state.documentProject = null;
  state.documentAsset = null;
  state.documentBuffer = null;
  state.tokensProject = null;
  state.tokensAsset = null;
  state.tokensBuffer = null;
  const hasDraft = state.canvasProject && canvasHasUnsavedEdits();
  if (keepCanvasDraft && hasDraft) {
    state.retainedCanvasDraft = {
      project: state.canvasProject,
      canvasId: state.canvas ? state.canvas.canvasId : null,
    };
    clearCanvasTimers();
  } else if (!keepCanvasDraft) {
    // 队列属于面板所在的项目。切换已获接受还留着它，会把旧命令配给下一个
    // 当前项目；`beforeunload` 也会继续警告维护者已经同意丢弃的草稿。
    // 画布本身保留：重新打开旧项目仍应落在它上次显示的那张画布上。
    state.retainedCanvasDraft = null;
    state.canvasQueue = [];
    clearCanvasTimers();
    setCanvasSaveState("idle");
  } else {
    clearCanvasTimers();
  }
  // 面板已经离场：挂起丢弃的集合不能跟着下一份草稿继续生效。
  state.canvasDiscardHold.clear();
  state.canvasProject = null;
  state.context = null;
  state.contextProjectId = null;
  state.workProject = null;
  state.workSelectedId = null;
  // 详情属于打开它的项目；面板离场后它不能在新的项目面板里重新出现。
  renderWorkDetail(null);
  state.ownerProject = null;
  state.lifeProject = null;
  state.proposalsProject = null;
  syncWorkspaceHome();
}

// The settings panel is not tied to a project, so a project-scope cleanup must
// not take it down: refreshing the list with no current project used to close
// the settings panel the maintainer was working in. Focus shows one panel at a
// time, so whenever a project panel is open the settings panel is already
// hidden and the full close is safe.
function closeProjectPanels() {
  const openProjectPanel = workspacePanels().some(
    (panel) => panel !== elements.settingsPanel && !panel.hidden
  );
  if (openProjectPanel) closeWorkspacePanels();
  clearProjectPayloads();
}

// 项目切换后，旧项目的列表、详情和操作对象都不能再以新项目的名义显示或
// 参与请求；设置面板不属于项目，保持原样。画布草稿只在没有未保存编辑时
// 随视图一起清；有草稿时保留完整归属，不能为了消残影丢编辑。
function clearProjectPayloads() {
  state.assetsProject = null;
  state.documentProject = null;
  state.documentAsset = null;
  state.documentBuffer = null;
  state.tokensProject = null;
  state.tokensAsset = null;
  state.tokensBuffer = null;
  state.workProject = null;
  state.workSelectedId = null;
  state.workRequests = [];
  state.context = null;
  state.contextProjectId = null;
  state.assets = [];
  state.selectedAssetId = null;
  state.selectedAsset = null;
  elements.assetItems.textContent = "";
  elements.assetDetail.hidden = true;
  // 新项目的读取尚未开始：空状态说明会在读取成功后才成立。
  elements.assetsEmpty.hidden = true;
  elements.assetPreviewFrame.hidden = true;
  elements.assetPreviewFrame.removeAttribute("src");
  elements.assetPreviewNote.textContent = "";
  elements.workList.textContent = "";
  renderWorkDetail(null);
  renderContext(null);
  renderWorkContextNote();
  if (canvasHasUnsavedEdits()) return;
  // 上下文输入和它的错误属于旧项目的画布，不能留给新项目的面板。
  elements.contextFiles.value = "";
  elements.canvasName.value = "";
  state.canvases = [];
  state.canvasProject = null;
  state.canvas = null;
  state.canvasDocument = null;
  state.canvasBoardId = null;
  state.canvasSelection = [];
  state.canvasHistory = { canUndo: false, canRedo: false };
  state.canvasInstances = new Map();
  state.canvasView = { scale: 1, x: 0, y: 0 };
  state.snapshots = [];
  clearCanvasView();
  setCanvasSaveState("idle");
}

// 画布编辑为它面板所在的项目排队，而切换会关闭面板并让下一次加载清空队列。
// 请求切换前先结算草稿：已在途的请求要等确认，项目可写时才提交队列，仍无法
// 提交才询问。结果带原因，调用方才能区分“再试一次”和“这个项目写不了”，
// 而不是在会话已经失效后再叠一个对话框。
function canvasProjectWritable(project = state.canvasProject) {
  if (!project) return false;
  const row = state.projects.find(
    (item) => item.projectId === project.projectId
  );
  return Boolean(
    row &&
      row.connectionState === "connected" &&
      (row.grantScopes || []).includes("write")
  );
}

// 只有明确丢弃才释放草稿；会话失效为 `beforeunload` 保留它，项目切换则
// 必须先等它结算。
function releaseCanvasDraft() {
  // 丢弃时手势已不属于任何草稿：结束它并解除等待，延后的采用会因代号变化
  // 被丢弃，而不是落到别的画布。
  cancelCanvasGesture();
  // 仍在途的请求会看到代号已变：它既不能回填命令，也不能用旧结果覆盖
  // 丢弃之后的页面状态。
  state.canvasDraftEpoch += 1;
  state.canvasQueue = [];
  state.canvasDiscardHold.clear();
  state.retainedCanvasDraft = null;
  state.canvasInFlight = null;
  clearCanvasTimers();
  setCanvasSaveState("idle");
}

async function settleCanvasDraft() {
  if (!state.canvas || !state.canvasProject) return { ok: true };
  // 已发出的保存还没返回：队列为空不等于“已保存”。
  if (state.canvasInFlight) await state.canvasInFlight;
  if (!canvasHasUnsavedEdits()) return { ok: true };
  if (!sessionUsable()) return { ok: false, reason: "session" };
  if (!canvasProjectWritable()) return { ok: false, reason: "unwritable" };
  await flushCanvasQueue();
  if (!canvasHasUnsavedEdits()) return { ok: true };
  if (!sessionUsable()) return { ok: false, reason: "session" };
  return { ok: false, reason: "unsaved" };
}

// 拒绝离开草稿时仍要把两边事实说清楚：本页被阻塞不代表可以拿一句通用
// 失败覆盖服务端当前项目已经变化的事实。会话失效时错误面板已说明原因，
// 这里不再写局部错误，也不播报。
function refuseDraftLeave(reason, label, surface) {
  if (!sessionUsable()) return;
  if (state.navigationBlocked) {
    showNavigationBlocked(state.serverCurrentProjectId);
    return;
  }
  const text =
    reason === "unwritable"
      ? `项目当前不可写，画布编辑仍在内存中，未${label}。`
      : `画布编辑未保存，未${label}。`;
  const target = surface === "canvas" ? elements.canvasError : elements.listError;
  failureNotes.show(failureNotes.begin(target, "draft-leave"), null, null, text);
  announce(text);
}

// 切换项目与画布自身的重载/选择共用同一结算和确认协议。返回
// `discarded`，调用方才能把“用户已同意丢弃”推迟到真正成功的那一刻。
async function confirmDraftLeave(label, surface = "list") {
  const settled = await settleCanvasDraft();
  if (settled.ok) return { proceed: true, discarded: false };
  if (settled.reason === "session") return { proceed: false, discarded: false };
  let discard;
  if (settled.reason === "unwritable") {
    const name = state.canvasProject ? state.canvasProject.name : "当前项目";
    discard = await askConfirm(
      `项目「${name}」当前不可写，画布编辑仍在内存中。` +
        `确定丢弃这些编辑并${label}？`
    );
    if (!discard) {
      refuseDraftLeave("unwritable", label, surface);
      return { proceed: false, discarded: false };
    }
  } else {
    discard = await askConfirm(
      label === "切换项目"
        ? "画布还有未确认的编辑，切换项目会丢弃。确定切换？"
        : `画布还有未确认的编辑，${label}会丢弃。确定${label}？`
    );
    if (!discard) {
      refuseDraftLeave("unsaved", label, surface);
      return { proceed: false, discarded: false };
    }
  }
  return { proceed: true, discarded: true };
}

// 画布 reload/select/rail 不能绕过草稿。明确丢弃后不再加载旧列表，而是
// 重新读取服务端当前事实，让导航 owner 决定本页收敛到哪里。
async function canvasEntryAllowed(label) {
  if (!state.canvasProject || !canvasHasUnsavedEdits()) return true;
  const wasBlocked = state.navigationBlocked;
  const project = state.canvasProject;
  const outcome = await confirmDraftLeave(label, "canvas");
  if (!outcome.proceed) return false;
  if (outcome.discarded) {
    releaseCanvasDraft();
    await loadProjects();
    return Boolean(
      state.canvasProject === project && !state.navigationBlocked
    );
  }
  if (wasBlocked) {
    await loadProjects();
    return false;
  }
  return true;
}

// 丢弃确认的落点。成功时把确认过的命令移出队列；失败时把它们放回队首，
// 让草稿继续可重试。两条路径都清掉“不可发送”标记，避免上一轮的确认被
// 下一次打开错误地继承。
function resolveCanvasDiscard({ restore }) {
  const held = state.canvasQueue.filter((command) =>
    state.canvasDiscardHold.has(command)
  );
  if (restore) {
    state.canvasQueue = [
      ...held,
      ...state.canvasQueue.filter(
        (command) => !state.canvasDiscardHold.has(command)
      ),
    ];
  } else {
    state.canvasQueue = state.canvasQueue.filter(
      (command) => !state.canvasDiscardHold.has(command)
    );
  }
  state.canvasDiscardHold.clear();
  if (!restore && state.canvasQueue.length === 0) releaseCanvasDraft();
}

async function setCurrentProject(project) {
  const changed = project.projectId !== state.currentProjectId;
  let discardConfirmed = false;
  // 请求切换前先结算画布草稿：这里拒绝，客户端和服务端都仍停在当前项目。
  // 用户同意丢弃也不能在 open 成功前清队列：open 失败时草稿仍须可重试。
  if (changed) {
    const outcome = await confirmDraftLeave("切换项目");
    if (!outcome.proceed) return false;
    discardConfirmed = outcome.discarded;
    if (discardConfirmed) {
      // 确认只覆盖此刻已经排队的命令。它们留在队列里维持本地镜像和
      // “打开失败后仍可重试”，但在本次导航落定前不进入任何保存批次。
      for (const command of state.canvasQueue) {
        state.canvasDiscardHold.add(command);
      }
    }
  }
  // 只有真正会改变当前项目的打开才参与“最后一次打开”的排序。拒绝确认的
  // 打开不推进序号，也不会留下无人结算的挂起命令。
  const openSeq = changed ? (projectOpenSeq += 1) : null;
  const navigationAtStart = navigationEpoch;
  const failure = failureNotes.begin(elements.listError, "project-open");
  try {
    const response = await api(ROUTES.projectAction(project.projectId, "open"), {
      method: "POST",
      body: {
        operation: mutation(
          newOperationId(),
          { action: "open-project", projectId: project.projectId },
          0, // a setting write: the guard counter is always 0 (kind="setting")
        ),
      },
    });
    if (state.sessionFailed) return false;
    if (
      (openSeq !== null && openSeq !== projectOpenSeq) ||
      (navigationAtStart !== navigationEpoch && project.projectId !== state.currentProjectId)
    ) {
      // 更晚的显式打开或已落定的不同项目导航已经接管本页。旧回包不能
      // 回退当前项目或打开旧面板，重新读取服务端现在的总览。
      await loadProjects();
      return false;
    }
    if (discardConfirmed) {
      // 已发出的保存（可能包含确认后的新命令）先落定；等待期间防抖仍可能
      // 再发一批，所以每一批都要等完。随后把确认时已经排队的那批命令移出
      // 队列；余下的新编辑交给总览的既有结算/阻塞路径，不能在这里静默释放。
      while (state.canvasInFlight) {
        await state.canvasInFlight;
        if (state.sessionFailed) return false;
      }
      resolveCanvasDiscard({ restore: false });
    }
    const payload = response.result || response;
    let converged;
    if (Array.isArray(payload.projects)) {
      // 服务端总览是权威：并发变化时它可能点名另一个当前项目。
      converged = await applyProjectOverview(payload, { refresh: true });
    } else {
      // 没有总览可结算时，确认之后的新编辑仍受保护：本页不冒充已收敛。
      if (canvasHasUnsavedEdits()) {
        state.serverCurrentProjectId = project.projectId;
        state.navigationBlocked = true;
        showNavigationBlocked(project.projectId);
        return false;
      }
      converged = commitProjectNavigation(project.projectId);
      refreshProjectList();
    }
    if (!converged) return false;
    // 收敛到的项目可能不是请求的项目：服务端清空了当前项目，或已经落到
    // 另一个项目。调用方只有在请求的项目真的成为当前项目时才能打开它的
    // 面板，否则就是一个没有归属的幽灵面板。这不是静默失败：页内播报
    // 收敛结果，否则点击项目行看起来像没有发生任何事。
    if (state.currentProjectId !== project.projectId) {
      const convergedProject = state.projects.find(
        (item) => item.projectId === state.currentProjectId
      );
      announce(
        convergedProject
          ? `服务端当前项目已变为 ${convergedProject.name}，未打开 ${project.name} 的面板。`
          : `服务端当前项目已被清除，未打开 ${project.name} 的面板。`
      );
      return false;
    }
    // 切换成功，先前的错误不能继续读成这次切换也失败了。
    // `applyProjectOverview` 已经隐藏它。播报点名收敛后的当前项目：并发变化
    // 时服务端总览可能已经落到另一个项目，不能沿用请求时的名字。
    const current = state.projects.find(
      (item) => item.projectId === state.currentProjectId
    );
    failureNotes.clear(failure);
    failureNotes.clear(failureNotes.begin(elements.listError, "project-overview"));
    announce(`当前项目已切换到 ${current ? current.name : project.name}。`);
    return true;
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return false;
    if (state.sessionFailed) return false;
    // 旧打开的失败属于旧导航：它不能把错误画到已经切走的本页，也不能
    // 抢走更晚打开所接管的挂起丢弃集合。
    if (openSeq !== null && openSeq !== projectOpenSeq) return false;
    if (discardConfirmed) resolveCanvasDiscard({ restore: true });
    if (error.code === "conflict") await loadProjects();
    failureNotes.show(failure, error, "切换项目");
    return false;
  }
}

// “本页现在属于这个项目”的唯一所有者。显式打开的回包与列表读取都落到这里，
// 面板清理与本地当前项目因此不可能互相矛盾。返回值表示本页是否已经与服务端
// 当前项目收敛；阻塞时不宣告切换成功，也不打开目标面板。
function commitProjectNavigation(projectId) {
  if (state.sessionFailed) return false;
  const changed = projectId !== state.currentProjectId;
  state.currentProjectId = projectId;
  state.serverCurrentProjectId = projectId;
  state.navigationBlocked = false;
  if (changed) {
    navigationEpoch += 1;
    closeProjectPanels();
  }
  failureNotes.clearNavigation();
  failureNotes.refresh();
  return true;
}

function showNavigationBlocked(serverProjectId) {
  const server = state.projects.find(
    (item) => item.projectId === serverProjectId
  );
  const draft = state.canvasProject;
  const draftName = draft ? draft.name : "原项目";
  const conflict = state.canvasSaveState === "conflict";
  const writable = canvasProjectWritable();
  // 已知不可写时重试与另存都会被服务端拒绝，说明不能继续引导这两条路。
  const nextStep = conflict && writable
    ? "请用画布面板的另存分支保留草稿，或明确丢弃编辑后重新读取当前项目。"
    : writable
      ? "请用画布面板的重试保存草稿，或明确丢弃编辑后重新读取当前项目。"
      : "请明确丢弃编辑后重新读取当前项目。";
  failureNotes.show(
    failureNotes.begin(elements.listError, "navigation-blocked"), null, null,
    `服务端当前项目${server ? `已变为「${server.name}」` : "已被清除"}，` +
    "本页与服务端尚未收敛。" +
    `「${draftName}」的画布草稿` +
    (writable ? "尚未保存" : "因该项目当前不可写而无法保存") +
    "；" + nextStep
  );
}

// R1/R2：列表读取与显式打开都经过这个过渡。有草稿时先尝试可写的原项目；
// 失败就把本地项目、面板和草稿留在原位，并说明两边尚未收敛。它从不把旧项目
// 写回服务端，也不会在重复读取时反复询问——重试和丢弃由既有入口决定。
async function applyProjectOverview(
  payload,
  { refresh = false, readToken = null, saveDraft = true } = {}
) {
  if (state.sessionFailed) return false;
  const navigationAtEntry = navigationEpoch;
  const serverCurrent = payload.currentProjectId || null;
  state.projects = payload.projects || [];
  state.removedProjects = payload.removedProjects || [];
  state.serverCurrentProjectId = serverCurrent;
  let converged = true;
  if (serverCurrent === state.currentProjectId) {
    state.navigationBlocked = false;
    failureNotes.clearNavigation();
  } else if (!(state.canvasProject && canvasHasUnsavedEdits())) {
    converged = commitProjectNavigation(serverCurrent);
  } else if (state.navigationBlocked || !saveDraft) {
    converged = false;
    state.navigationBlocked = true;
    showNavigationBlocked(serverCurrent);
  } else if (!canvasProjectWritable()) {
    converged = false;
    state.navigationBlocked = true;
    showNavigationBlocked(serverCurrent);
  } else {
    // 队列为空不等于已保存：在途请求与期间的新编辑都要先确认。
    await settleCanvasWrites();
    if (state.sessionFailed) return false;
    // 等待提交期间若发生了显式切换，这份旧总览不能再覆盖它。
    if (navigationAtEntry !== navigationEpoch) return false;
    // 更晚的列表读取一经发起，这份更早的列表快照就不能再提交或阻塞。
    // 列表序号只排列表自己的先后，不会误杀其他读取族。
    if (readToken !== null && readToken !== projectsLoadSeq) return false;
    if (!canvasHasUnsavedEdits()) {
      converged = commitProjectNavigation(serverCurrent);
    } else {
      converged = false;
      state.navigationBlocked = true;
      showNavigationBlocked(serverCurrent);
    }
  }
  if (refresh) refreshProjectList();
  else renderProjects();
  return converged;
}

async function openProject(project) {
  await setCurrentProject(project);
}

// Capabilities act on the current project, so opening one from another row
// first makes that project current instead of leaving the header behind.
async function openForProject(project, open) {
  if (project.projectId !== state.currentProjectId) {
    const switched = await setCurrentProject(project);
    if (!switched) return;
  }
  open(project);
}

async function renameProject(project) {
  const failure = failureNotes.begin(elements.listError, "renameProject", project);
  const name = await askText("新的项目名称", project.name);
  if (name === null) return;
  try {
    await api(ROUTES.projectAction(project.projectId, "rename"), {
      method: "POST",
      body: {
        name,
        operation: mutation(
          newOperationId(),
          { action: "rename-project", projectId: project.projectId, name },
          project.counter
        ),
      },
    });
    failureNotes.clear(failure);
    await loadProjects();
    announce("项目已重命名。");
  } catch (error) {
    if (error.code === "conflict") await loadProjects();
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    failureNotes.show(failure, error, "重命名");
  }
}

async function editGrants(project) {
  const failure = failureNotes.begin(elements.listError, "editGrants", project);
  const answer = await askText(
    "授权范围（逗号分隔，读取 read 始终保留）：\nread, write, execute, model-send",
    project.grantScopes.join(", ")
  );
  if (answer === null) return;
  const scopes = answer
    .split(",")
    .map((scope) => scope.trim())
    .filter(Boolean);
  try {
    await api(ROUTES.projectAction(project.projectId, "grants"), {
      method: "POST",
      body: {
        scopes,
        operation: mutation(
          newOperationId(),
          { action: "set-grants", projectId: project.projectId, scopes },
          project.counter
        ),
      },
    });
    failureNotes.clear(failure);
    await loadProjects();
    announce("授权范围已更新。");
  } catch (error) {
    if (error.code === "conflict") await loadProjects();
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    failureNotes.show(failure, error, "更新授权");
  }
}

async function rebindProject(project) {
  const failure = failureNotes.begin(elements.listError, "rebindProject", project);
  const path = await askText(
    "该项目当前不可达。请输入重新绑定的绝对目录（不会自动匹配同名目录）：",
    project.canonicalPath
  );
  if (path === null || path.trim() === "") return;
  try {
    const probed = await probeFolder(path.trim(), project.projectId);
    // 会话在探活期间失效时，终态已经关闭了对话框并接管焦点；迟到的成功
    // 不能再打开一个确认框。
    if (state.sessionFailed) return;
    const confirmed = await askConfirm(
      `将 ${project.name} 重新绑定到：\n${probed.candidate.canonicalPath}\n` +
        `目录身份：${probed.candidate.directoryIdentity}\n\n确认继续？`
    );
    if (state.sessionFailed) return;
    if (!confirmed) {
      announce("已取消重新绑定。");
      return;
    }
    await api(ROUTES.projectAction(project.projectId, "rebind"), {
      method: "POST",
      body: {
        path: probed.candidate.canonicalPath,
        candidateId: probed.candidate.candidateId,
        operation: mutation(
          newOperationId(),
          {
            action: "rebind-project",
            projectId: project.projectId,
            canonicalPath: probed.candidate.canonicalPath,
            candidateId: probed.candidate.candidateId,
          },
          project.counter
        ),
      },
    });
    failureNotes.clear(failure);
    await loadProjects();
    announce("项目已重新绑定。");
  } catch (error) {
    if (error.code === "conflict") await loadProjects();
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    failureNotes.show(failure, error, "重新绑定");
  }
}

async function removeProject(project) {
  const failure = failureNotes.begin(elements.listError, "removeProject", project);
  const confirmed = await askConfirm(
    `移除项目登记「${project.name}」？\n\n` +
      "只解除工作台登记与目录授权，不会删除本地源文件。"
  );
  if (!confirmed) return;
  try {
    await api(ROUTES.projectAction(project.projectId, "remove"), {
      method: "POST",
      body: {
        operation: mutation(
          newOperationId(),
          { action: "remove-project", projectId: project.projectId },
          project.counter
        ),
      },
    });
    failureNotes.clear(failure);
    await loadProjects();
    announce("项目登记已移除，本地文件未改动。");
  } catch (error) {
    if (error.code === "conflict") await loadProjects();
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    failureNotes.show(failure, error, "移除项目");
  }
}

// -- change proposals (WB-09) -------------------------------------------

const PROPOSAL_STATE_LABELS = {
  "awaiting-authorization": "等待授权",
  applied: "已应用",
  rejected: "已拒绝",
  expired: "已过期",
  "recovery-required": "需要恢复",
  "rolled-back": "已回滚",
};

function proposalStateLabel(value) {
  return PROPOSAL_STATE_LABELS[value] || value;
}

async function openProposals(project) {
  state.proposalsProject = project;
  elements.proposalsHeading.textContent = `变更提案 · ${project.name}`;
  elements.proposalsScope.textContent =
    `目录：${project.canonicalPath}（授权：${grantLabel(project.grantScopes)}）`;
  // 先清空上一份列表：面板在读取返回前已经可见，旧项目的提案不能在这段
  // 窗口里冒充新项目的内容。
  elements.proposalItems.textContent = "";
  elements.proposalsPanel.hidden = false;
  elements.proposalsEmpty.hidden = true;
  await loadProposals();
  if (state.proposalsProject !== project) return;
  focusIntoPanel(elements.proposalsHeading);
}

async function loadProposals() {
  const failure = failureNotes.begin(elements.proposalsError, "loadProposals");
  const project = state.proposalsProject;
  if (!project) return;
  const scope = readScope(project);
  const token = beginPanelRead("proposals", elements.proposalsPanel, scope);
  try {
    const listing = await api(ROUTES.proposals(project.projectId));
    if (!panelReadIsCurrent(token)) return;
    const proposals = listing.proposals || [];
    const details = new Map();
    for (const item of proposals) {
      const detail = await api(
        ROUTES.proposal(project.projectId, item.proposalId)
      );
      if (!panelReadIsCurrent(token)) return;
      details.set(item.proposalId, detail.proposal);
    }
    if (!panelReadIsCurrent(token)) return;
    state.proposals = proposals;
    state.details = details;
    failureNotes.clear(failure);
    renderProposals();
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取提案");
  }
}

function renderProposals() {
  elements.proposalItems.textContent = "";
  elements.proposalsEmpty.hidden = state.proposals.length > 0;
  for (const item of state.proposals) {
    const detail = state.details.get(item.proposalId) || item;
    const fragment = elements.proposalTemplate.content.cloneNode(true);
    const node = fragment.querySelector(".proposal-item");
    node.dataset.proposalId = item.proposalId;
    node.dataset.state = detail.state;
    node.querySelector(".proposal-summary").textContent =
      detail.summary || `${detail.changes.length} 个文件变更`;
    const badge = node.querySelector(".proposal-state");
    badge.dataset.state = detail.state;
    badge.textContent = proposalStateLabel(detail.state);
    const deps = Array.isArray(detail.dependencyChanges)
      ? detail.dependencyChanges
      : [];
    const depMeta = deps.length
      ? ` · 依赖变化 ${deps
          .map((dep) => (dep && dep.name ? dep.name : JSON.stringify(dep)))
          .join("、")}`
      : "";
    const sourceMeta = detail.sourceRequest
      ? ` · 来源任务 ${detail.sourceRequest}`
      : "";
    node.querySelector(".proposal-meta").textContent =
      `文件 ${detail.changes.map((change) => change.path).join("、")} · ` +
      `摘要 ${String(detail.digest).slice(0, 19)}… · 过期 ` +
      formatLocalTime(detail.expiresAt) +
      depMeta +
      sourceMeta;

    const awaiting = detail.state === "awaiting-authorization";
    const recovering = detail.state === "recovery-required";
    const applied = detail.state === "applied";
    const sync = detail.pendingSync;
    const syncNote = node.querySelector(".proposal-sync");
    syncNote.hidden = !(sync && sync.pending);
    if (sync && sync.pending) {
      syncNote.textContent =
        `待同步：${sync.changes.map((change) => change.path).join("、")} ` +
        "在工作台之外被改动；应用会因基线不符停止，工作台不会覆盖。";
    }
    node.querySelector(".proposal-recovery").hidden = !recovering;
    node.querySelector(".apply-button").hidden = !awaiting;
    node.querySelector(".reject-button").hidden = !awaiting;
    node.querySelector(".revert-button").hidden = !applied;
    node.querySelector(".recover-rollback-button").hidden = !recovering;
    node.querySelector(".recover-finish-button").hidden = !recovering;

    const diffWrap = node.querySelector(".proposal-diff-wrap");
    const diffButton = node.querySelector(".diff-button");
    diffButton.setAttribute("aria-expanded", "false");
    diffButton.addEventListener("click", () => {
      const showing = !diffWrap.hidden;
      if (!showing) {
        node.querySelector(".proposal-diff").textContent = detail.changes
          .map((change) => change.diff || `（无差异：${change.path}）`)
          .join("\n");
      }
      diffWrap.hidden = showing;
      diffButton.setAttribute("aria-expanded", String(!showing));
      diffButton.textContent = showing ? "查看差异" : "收起差异";
    });

    node
      .querySelector(".apply-button")
      .addEventListener("click", () => applyProposal(detail));
    node
      .querySelector(".reject-button")
      .addEventListener("click", () => rejectProposal(detail));
    node
      .querySelector(".revert-button")
      .addEventListener("click", () => revertProposal(detail));
    node
      .querySelector(".recover-rollback-button")
      .addEventListener("click", () => recoverProposal(detail, "rollback"));
    node
      .querySelector(".recover-finish-button")
      .addEventListener("click", () => recoverProposal(detail, "finish"));
    elements.proposalItems.appendChild(fragment);
  }
}

async function proposalVerb(proposal, verb, extra, project = state.proposalsProject) {
  if (!project) return null;
  const body = {
    operation: mutation(newOperationId(), {
      action: verb,
      proposalId: proposal.proposalId,
    }),
    ...(extra || {}),
  };
  return api(
    ROUTES.proposalAction(project.projectId, proposal.proposalId, verb),
    { method: "POST", body }
  );
}

async function applyProposal(proposal) {
  const failure = failureNotes.begin(elements.proposalsError, "applyProposal");
  const project = state.proposalsProject;
  if (!project) return;
  const confirmed = await askConfirm(
    `批准应用该提案？\n\n摘要：${String(proposal.digest).slice(0, 24)}…\n` +
      `文件：${proposal.changes.map((change) => change.path).join("、")}\n\n` +
      "应用前会重查目录、授权、路径与每个文件的基线 hash；任何冲突都不写入。"
  );
  if (!confirmed) {
    announce("已取消应用。");
    return;
  }
  try {
    const outcome = await proposalVerb(proposal, "apply", {
      digest: proposal.digest,
    }, project);
    failureNotes.clear(failure);
    announce(
      outcome.result.status === "applied"
        ? "提案已应用，结果 hash 已记录。"
        : `提案状态：${outcome.result.status}`
    );
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.proposalsProject !== project) return;
    if (error.code === "recovery-required") {
      announce(
        "写入途中失败：已标记为需要恢复，新的写入被阻止。请选择恢复回滚或恢复完成。"
      );
    } else {
      failureNotes.show(failure, error, "应用提案");
      announce(elements.proposalsError.textContent);
    }
  }
  if (state.proposalsProject === project) await loadProposals();
}

const REJECT_DELAY_MS = 5000;
let pendingReject = null;

async function sendReject(project, proposal) {
  const failure = failureNotes.begin(elements.proposalsError, "sendReject", project);
  // 终态之后即使计时器或旧引用触发，也不再发新的写入。
  if (!sessionUsable()) return;
  try {
    await proposalVerb(proposal, "reject", undefined, project);
    failureNotes.clear(failure);
    announce("提案已拒绝。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.proposalsProject !== project) return;
    failureNotes.show(failure, error, "拒绝提案");
  }
  if (state.proposalsProject === project) await loadProposals();
}

function clearPendingReject() {
  if (!pendingReject) return null;
  window.clearTimeout(pendingReject.timer);
  const done = pendingReject;
  pendingReject = null;
  elements.proposalsUndo.hidden = true;
  return done;
}

function rejectProposal(proposal) {
  const project = state.proposalsProject;
  if (!project) return;
  const earlier = clearPendingReject();
  if (earlier) sendReject(earlier.project, earlier.proposal);
  elements.proposalsUndoText.textContent =
    "将在 5 秒后拒绝该提案（不会改动任何源文件）。";
  elements.proposalsUndo.hidden = false;
  announce("5 秒后拒绝该提案，可撤销。");
  pendingReject = {
    project,
    proposal,
    timer: window.setTimeout(() => {
      const due = clearPendingReject();
      if (due) sendReject(due.project, due.proposal);
    }, REJECT_DELAY_MS),
  };
}

elements.proposalsUndoButton.addEventListener("click", () => {
  if (clearPendingReject()) announce("已撤销拒绝。");
});

async function revertProposal(proposal) {
  const failure = failureNotes.begin(elements.proposalsError, "revertProposal");
  const project = state.proposalsProject;
  if (!project) return;
  try {
    await proposalVerb(proposal, "revert", undefined, project);
    failureNotes.clear(failure);
    announce("已生成回退提案（新提案），仍需你批准后才会写回源码。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.proposalsProject !== project) return;
    failureNotes.show(failure, error, "生成回退提案");
  }
  if (state.proposalsProject === project) await loadProposals();
}

async function recoverProposal(proposal, mode) {
  const failure = failureNotes.begin(elements.proposalsError, `recover-${mode}`);
  const project = state.proposalsProject;
  if (!project) return;
  const confirmed = await askConfirm(
    mode === "rollback"
      ? "恢复回滚：把已写入的文件还原为应用前内容，并删除本次新建的文件？"
      : "恢复完成：继续执行尚未写入的文件变更？"
  );
  if (!confirmed) {
    announce("已取消恢复。");
    return;
  }
  try {
    const outcome = await proposalVerb(proposal, "recover", { mode }, project);
    failureNotes.clear(failure);
    announce(
      outcome.result.status === "rolled-back"
        ? "已回滚到应用前内容，项目写入已解除阻止。"
        : "恢复完成，本次变更已全部写入。"
    );
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.proposalsProject !== project) return;
    failureNotes.show(failure, null, null, error.code === "conflict"
        ? "恢复失败：文件在失败后被外部改动（conflict）。请人工核对，工作台不会覆盖你的修改。"
        : describeFailure(error, "恢复"));
    announce(elements.proposalsError.textContent);
  }
  if (state.proposalsProject === project) await loadProposals();
}

elements.proposalsClose.addEventListener("click", () => {
  failureNotes.dismiss(elements.proposalsPanel);
  invalidatePanel(elements.proposalsPanel);
  elements.proposalsPanel.hidden = true;
  restorePanelTrigger();
  state.proposalsProject = null;
  announce("已关闭提案面板。");
});

// -- assets: discovery and isolated preview (WB-03) ---------------------

const ASSET_KIND_LABELS = {
  markdown: "Markdown",
  tokens: "Tokens",
  component: "组件（工作台文档）",
  page: "页面（工作台文档）",
  "static-package": "静态页面包",
  "react-source": "React/TS 源码",
  image: "图片",
  "run-artifact": "Run 工件",
  binary: "二进制",
};

const CAPABILITY_LABELS = {
  reference: "参考",
  "static-preview": "静态预览",
  "source-unverified": "未验证源码",
  "runnable-verified": "已运行验证",
  "native-editable": "原生可编辑",
};

const LIFECYCLE_LABELS = {
  draft: "草稿",
  published: "已发布",
  archived: "已归档",
  trashed: "回收站",
};

function labelFor(table, value) {
  return table[value] || value;
}

function capabilityList(capabilities) {
  if (!capabilities || capabilities.length === 0) return "无";
  return capabilities.map((item) => labelFor(CAPABILITY_LABELS, item)).join("、");
}

async function openAssets(project) {
  state.assetsProject = project;
  state.selectedAssetId = null;
  elements.assetDetail.hidden = true;
  elements.assetPreviewFrame.hidden = true;
  elements.assetPreviewFrame.removeAttribute("src");
  elements.assetPreviewNote.textContent = "";
  elements.assetsHeading.textContent = `资产库 · ${project.name}`;
  elements.assetsScope.textContent = `目录：${project.canonicalPath}`;
  elements.assetsPanel.hidden = false;
  focusIntoPanel(elements.assetsHeading);
  await loadAssets();
}

function assetQueryString() {
  const params = new URLSearchParams();
  const query = elements.assetsQuery.value.trim();
  if (query) params.set("query", query);
  if (elements.assetsKind.value) params.set("kind", elements.assetsKind.value);
  if (elements.assetsCapability.value) {
    params.set("capability", elements.assetsCapability.value);
  }
  const text = params.toString();
  return text ? "?" + text : "";
}

async function loadAssets() {
  const failure = failureNotes.begin(elements.assetsError, "loadAssets");
  const project = state.assetsProject;
  if (!project) return;
  const scope = readScope(project);
  const token = beginPanelRead("assets-list", elements.assetsPanel, scope);
  try {
    const listing = await api(
      `${ROUTES.assets(project.projectId)}${assetQueryString()}`
    );
    if (!panelReadIsCurrent(token)) return;
    state.assets = listing.assets || [];
    failureNotes.clear(failure);
    renderAssets();
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取资产");
  }
}

// The row markup is #asset-template: parsing it once and repeating it per hit
// keeps the list a single DOM write instead of one insert per row. Read lazily
// so a missing template breaks the asset list, not the whole shell.
let assetRowHtml = null;

function assetRowMarkup() {
  if (assetRowHtml === null) {
    assetRowHtml = elements.assetTemplate.innerHTML.trim();
  }
  return assetRowHtml;
}

function assetMetaText(asset) {
  const matched = asset.matchedOn === "tag" ? "（按标签匹配）" : "";
  return (
    `${labelFor(ASSET_KIND_LABELS, asset.kind)} · ` +
    `${labelFor(LIFECYCLE_LABELS, asset.lifecycle)} · ` +
    `${capabilityList(asset.capabilities)}${matched}`
  );
}

function renderAssets() {
  // Only the template's own markup reaches the parser. Every per-row value is
  // written through textContent or dataset, so no asset data is ever parsed as
  // HTML.
  elements.assetItems.innerHTML = assetRowMarkup().repeat(state.assets.length);
  elements.assetsEmpty.hidden = state.assets.length > 0;
  // Positions follow the template: li > button.asset-select > name, meta.
  const rows = elements.assetItems.children;
  state.assets.forEach((asset, index) => {
    const node = rows[index];
    node.dataset.assetId = asset.assetId;
    node.dataset.selected = String(asset.assetId === state.selectedAssetId);
    const button = node.firstElementChild;
    button.children[0].textContent = asset.name;
    button.children[1].textContent = assetMetaText(asset);
  });
}

// Selection is one attribute on two rows. Rebuilding the list for it would redo
// the whole render on every row click.
function paintAssetSelection(previousId, assetId) {
  for (const node of elements.assetItems.children) {
    const id = node.dataset.assetId;
    if (id === previousId || id === assetId) {
      node.dataset.selected = String(id === assetId);
    }
  }
}

async function selectAsset(assetId) {
  const failure = failureNotes.begin(elements.assetsError, "selectAsset");
  const project = state.assetsProject;
  if (!project) return;
  const previousId = state.selectedAssetId;
  state.selectedAssetId = assetId;
  paintAssetSelection(previousId, assetId);
  const scope = readScope(project, assetId);
  const token = beginPanelRead("asset-detail", elements.assetsPanel, scope);
  try {
    const payload = await api(
      ROUTES.asset(project.projectId, assetId)
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    state.selectedAsset = payload.asset;
    renderAssetDetail(payload.asset);
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取资产详情");
  }
}

function applyAssetCounter(asset, counter) {
  // Every asset-payload response carries the row's post-write counter, so a
  // write can adopt it without a second request and without a window where
  // the next write would send the value from before this one.
  if (typeof counter !== "number" || !asset) return false;
  asset.counter = counter;
  if (state.selectedAsset && state.selectedAsset.assetId === asset.assetId) {
    state.selectedAsset.counter = counter;
  }
  return true;
}

async function refreshAssetCounter(asset) {
  const project = state.assetsProject;
  if (!project || !asset) return;
  try {
    const payload = await api(
      ROUTES.asset(project.projectId, asset.assetId)
    );
    applyAssetCounter(asset, payload.asset.counter);
  } catch (error) {
    // A failed refresh only means the next write may be refused as stale,
    // which the server reports honestly; it is not a silent success.
  }
}

function renderAssetDetail(asset) {
  elements.assetDetail.hidden = false;
  elements.assetDetailHeading.textContent = asset.name;
  elements.assetDetailKind.textContent = labelFor(ASSET_KIND_LABELS, asset.kind);
  elements.assetDetailLifecycle.textContent = labelFor(
    LIFECYCLE_LABELS,
    asset.lifecycle
  );
  elements.assetDetailCapabilities.textContent = capabilityList(asset.capabilities);
  elements.assetDetailRevision.textContent = asset.revisionNumber
    ? `第 ${asset.revisionNumber} 次发布`
    : "尚未发布（草稿）";
  elements.assetManifest.textContent = "";
  for (const entry of asset.manifest || []) {
    const item = document.createElement("li");
    item.textContent = `${entry.path} · ${entry.mediaType} · ${entry.size} B`;
    elements.assetManifest.appendChild(item);
  }
  elements.assetLocators.textContent = "";
  for (const locator of asset.sourceLocators || []) {
    const item = document.createElement("li");
    item.textContent = `${locator.kind} · ${locator.path} · ${String(
      locator.sourceHash
    ).slice(0, 19)}…`;
    elements.assetLocators.appendChild(item);
  }
  elements.assetWarnings.hidden = !(asset.warnings && asset.warnings.length);
  elements.assetWarnings.textContent = (asset.warnings || []).join(" ");
  elements.assetDesignSystemControls.hidden = asset.kind !== "tokens";
  elements.assetDesignSystemHint.hidden = asset.kind !== "tokens";
  const isDocument = asset.kind === "component" || asset.kind === "page";
  elements.assetDocumentControls.hidden = !isDocument;
  elements.assetDocumentHint.hidden = !isDocument;
  elements.assetOpenDocument.textContent =
    asset.kind === "page" ? "打开页面文档" : "打开组件文档";
  elements.assetPreviewFrame.hidden = true;
  elements.assetPreviewFrame.removeAttribute("src");
  elements.assetPreviewNote.textContent =
    "预览在独立回环来源运行：不带会话凭证、不能访问管理 API 或外网。";
  elements.assetPreviewExternal.hidden = true;
  elements.assetPreviewExternal.textContent = "";
}

// R03: the preview policy blocks off-machine resources, so an entry that asks
// for one renders with that resource missing. Naming each missing URL is the
// difference between "renders differently" and "a file vanished", and the
// policy is never relaxed to make them load.
function renderPreviewExternal(descriptor) {
  const external = Array.isArray(descriptor.externalResources)
    ? descriptor.externalResources
    : [];
  if (external.length === 0) {
    elements.assetPreviewExternal.hidden = true;
    elements.assetPreviewExternal.textContent = "";
    return;
  }
  elements.assetPreviewExternal.hidden = false;
  elements.assetPreviewExternal.textContent =
    `该预览请求 ${external.length} 个外部资源，预览策略一律拒绝加载，` +
    `缺失不会自动放宽策略：` +
    external.join("；");
}

async function showAssetPreview(mode) {
  const failure = failureNotes.begin(elements.assetsError, "showAssetPreview");
  const project = state.assetsProject;
  const asset = state.selectedAsset;
  if (!project || !asset) return;
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead("asset-preview", elements.assetsPanel, scope);
  try {
    const descriptor = await api(
      ROUTES.assetPreview(project.projectId, asset.assetId)
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    elements.assetPreviewEnable.hidden =
      descriptor.dynamicAvailable === false || descriptor.dynamicUrl !== null;
    renderPreviewExternal(descriptor);
    const url = mode === "dynamic" ? descriptor.dynamicUrl : descriptor.staticUrl;
    if (!url) {
      elements.assetPreviewNote.textContent =
        "该资产尚未启用动态预览；静态预览已可用。";
      elements.assetPreviewFrame.hidden = true;
      return;
    }
    elements.assetPreviewFrame.setAttribute(
      "sandbox",
      mode === "dynamic" ? "allow-scripts" : ""
    );
    elements.assetPreviewFrame.setAttribute(
      "src",
      `${url}?type=${encodeURIComponent(descriptor.mediaType)}`
    );
    elements.assetPreviewFrame.hidden = false;
    elements.assetPreviewNote.textContent =
      mode === "dynamic"
        ? "动态预览：脚本已启用，但来源隔离、无凭证、不能联网（限制来自预览来源自身策略）。"
        : "静态预览：脚本已被禁止，仅显示页面结构与样式。";
    announce(elements.assetPreviewNote.textContent);
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "打开预览");
    elements.assetPreviewExternal.hidden = true;
  }
}

async function enableDynamicPreview() {
  const failure = failureNotes.begin(elements.assetsError, "enableDynamicPreview");
  const project = state.assetsProject;
  const asset = state.selectedAsset;
  if (!project || !asset) return;
  const confirmed = await askConfirm(
    "启用动态预览？预览会执行该资产自身的脚本，但仍在独立来源中运行：" +
      "无会话凭证、不能访问管理 API、不能联网。"
  );
  if (!confirmed) return;
  try {
    await api(
      ROUTES.assetAction(project.projectId, asset.assetId, "preview-enable"),
      {
        method: "POST",
        body: {
          operation: mutation(
            newOperationId(),
            { action: "preview-enable", assetId: asset.assetId },
            asset.counter
          ),
        },
      }
    );
    if (
      state.assetsProject !== project ||
      !state.selectedAsset ||
      state.selectedAsset.assetId !== asset.assetId
    ) {
      return;
    }
    await selectAsset(asset.assetId);
    await loadAssets();
    // The descriptor is the authority on whether dynamic preview is now
    // available: re-read it instead of guessing in the UI.
    failureNotes.clear(failure);
    await showAssetPreview("dynamic");
    announce("已启用动态预览（仍保持隔离与无凭证）。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.assetsProject !== project) return;
    failureNotes.show(failure, error, "启用动态预览");
  }
}

elements.assetsFilter.addEventListener("submit", (event) => {
  event.preventDefault();
  loadAssets();
  announce("已应用资产检索条件。");
});
elements.assetsClose.addEventListener("click", () => {
  failureNotes.dismiss(elements.assetsPanel);
  invalidatePanel(elements.assetsPanel);
  elements.assetsPanel.hidden = true;
  restorePanelTrigger();
  elements.assetPreviewFrame.hidden = true;
  elements.assetPreviewFrame.removeAttribute("src");
  state.assetsProject = null;
  announce("已关闭资产库。");
});
elements.assetPreviewStatic.addEventListener("click", () => showAssetPreview("static"));
elements.assetPreviewDynamic.addEventListener("click", () =>
  showAssetPreview("dynamic")
);
elements.assetPreviewEnable.addEventListener("click", enableDynamicPreview);
elements.assetDesignSystem.addEventListener("click", () =>
  openDesignSystem(state.selectedAsset)
);
elements.assetOpenDocument.addEventListener("click", () =>
  openDocument(state.selectedAsset)
);

// -- components, layouts, and distill candidates (WB-06) ----------------

const DOCUMENT_VIEWS = { component: "component", page: "page" };
const DOCUMENT_LABELS = {
  component: { title: "组件定义", update: "component-update", publish: "component-publish", hint: "描述、公开属性 schema/default、变体、状态、slot、约束、token/组件依赖与文档。校验不通过不能发布。" },
  page: { title: "页面布局树", update: "page-update", publish: "page-publish", hint: "显式布局树：节点类型、容器关系与实例参数。实例节点必须指向本项目已发布的组件。" },
};

function documentKind(asset) {
  return asset && asset.kind === "page" ? "page" : "component";
}



function renderDocumentValidation(verdict, kind) {
  const errors = verdict.errors || [];
  const names =
    kind === "page" ? verdict.nodeIds || [] : verdict.propNames || [];
  elements.documentValidation.textContent = verdict.valid
    ? `校验通过 · ${names.length} 项`
    : `校验未通过 · ${errors.length} 个问题，发布会被拒绝`;
  elements.documentValidationErrors.textContent = "";
  for (const error of errors) {
    const item = document.createElement("li");
    const detail = error.detail ? ` · ${error.detail}` : "";
    item.textContent = `${error.path} · ${error.kind}${detail}`;
    elements.documentValidationErrors.appendChild(item);
  }
}

async function openDocument(asset, project = state.assetsProject) {
  if (!project || !asset) return;
  // 调用方可以绑定发起时的项目；本项目已不是当前资产目标时不打开，避免
  // 把 A 的资产拼到 B 的路径上。
  if (
    !state.assetsProject ||
    state.assetsProject.projectId !== project.projectId
  ) {
    return;
  }
  prepareDocumentBuffer(project, asset);
  state.documentProject = project;
  state.documentAsset = asset;
  const kind = documentKind(asset);
  elements.documentHeading.textContent =
    `${kind === "page" ? "页面" : "组件"} · ${asset.name}`;
  elements.documentScope.textContent =
    `项目：${project.name} · 目录：${project.canonicalPath}`;
  elements.documentEditorTitle.textContent = DOCUMENT_LABELS[kind].title;
  elements.documentEditorHint.textContent = DOCUMENT_LABELS[kind].hint;
  // 新目标读取完成前编辑器是禁用的；状态行说明它在等什么。
  elements.documentStatus.textContent = "正在载入该目标的文档…";
  elements.documentValidation.textContent = "";
  elements.documentValidationErrors.textContent = "";
  elements.distillResult.textContent = "";
  elements.instanceNote.textContent = "";
  elements.instanceFrame.hidden = true;
  elements.instanceFrame.removeAttribute("src");
  elements.componentInstance.hidden = kind !== "component";
  elements.pageDistill.hidden = kind !== "page";
  elements.documentPanel.hidden = false;
  await loadDocument();
  if (!documentTargetIsCurrent(project, asset)) return;
  if (kind === "component") {
    await renderInstance();
    if (!documentTargetIsCurrent(project, asset)) return;
  }
  focusIntoPanel(elements.documentHeading);
}

async function loadDocument() {
  const failure = failureNotes.begin(elements.documentError, "loadDocument");
  const project = state.documentProject;
  const asset = state.documentAsset;
  if (!project || !asset) return;
  const kind = documentKind(asset);
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead("document", elements.documentPanel, scope);
  try {
    const payload = await api(
      ROUTES.assetDocument(project.projectId, asset.assetId, DOCUMENT_VIEWS[kind])
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    const text = kind === "page" ? payload.layout : payload.definition;
    elements.documentText.value = JSON.stringify(text, null, 2);
    markDocumentBufferLoaded(project, asset);
    renderDocumentValidation(payload.validation, kind);
    const source = payload.source || {};
    elements.documentStatus.textContent =
      source.kind === "revision"
        ? `文档来自第 ${source.revisionNumber} 次发布的修订。`
        : "文档来自草稿（尚未发布）。";
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    // 读取没有完成，状态行不能继续停在“正在载入”。
    elements.documentStatus.textContent = "";
    failureNotes.show(failure, error, "读取文档");
  }
}

function parsedDocumentField(kind) {
  const raw = JSON.parse(elements.documentText.value);
  return kind === "page" ? { layout: raw } : { definition: raw };
}

function documentTargetIsCurrent(project, asset) {
  return Boolean(
    state.documentProject === project &&
      state.documentAsset &&
      state.documentAsset.assetId === asset.assetId
  );
}

// 编辑缓冲属于它载入时的目标。换目标立即清空并禁用，直到新目标读取成功；
// 读取失败不会退回成“用 A 的文本保存给 B”，同目标重载失败则保留已有编辑。
function documentBufferMatches(project, asset) {
  return Boolean(
    state.documentBuffer &&
      state.documentBuffer.projectId === project.projectId &&
      state.documentBuffer.assetId === asset.assetId
  );
}

function prepareDocumentBuffer(project, asset) {
  if (documentBufferMatches(project, asset)) return;
  state.documentBuffer = null;
  elements.documentText.value = "";
  elements.documentText.disabled = true;
  elements.documentSave.disabled = true;
  elements.documentPublish.disabled = true;
  // 旧目标的校验与状态不能留在新目标的空编辑器旁边。
  elements.documentValidation.textContent = "";
  elements.documentValidationErrors.textContent = "";
  elements.documentStatus.textContent = "";
}

function markDocumentBufferLoaded(project, asset) {
  state.documentBuffer = { projectId: project.projectId, assetId: asset.assetId };
  elements.documentText.disabled = false;
  elements.documentSave.disabled = false;
  elements.documentPublish.disabled = false;
}

async function saveDocument() {
  const failure = failureNotes.begin(elements.documentError, "saveDocument");
  const project = state.documentProject;
  const asset = state.documentAsset;
  if (!project || !asset) return;
  if (!documentBufferMatches(project, asset)) {
    failureNotes.show(failure, null, null, "该目标的文档尚未载入完成，未保存。");
    announce("文档尚未载入完成，未保存。");
    return;
  }
  const kind = documentKind(asset);
  let fields;
  try {
    fields = parsedDocumentField(kind);
  } catch (error) {
    // A local parse failure never becomes a request.
    elements.documentValidation.textContent = "本地 JSON 解析失败，未发送任何请求";
    elements.documentValidationErrors.textContent = "";
    const item = document.createElement("li");
    item.textContent = `JSON 解析错误：${error.message}`;
    elements.documentValidationErrors.appendChild(item);
    announce("文档不是合法 JSON，未保存。");
    return;
  }
  try {
    const payload = await api(
      ROUTES.assetAction(project.projectId, asset.assetId, DOCUMENT_LABELS[kind].update),
      {
        method: "POST",
        body: {
          operation: mutation(
            newOperationId(),
            { action: DOCUMENT_LABELS[kind].update, assetId: asset.assetId },
            asset.counter
          ),
          ...fields,
        },
      }
    );
    if (!documentTargetIsCurrent(project, asset)) {
      // 写入已在它自己的资产上完成；本页现在显示的是另一个资产。
      return;
    }
    failureNotes.clear(failure);
    renderDocumentValidation(payload.result.validation, kind);
    elements.documentStatus.textContent =
      "草稿已保存并通过校验；发布新版本后才会成为固定修订。";
    // The write advanced the asset's counter; the publish button below must
    // send the value it is actually based on (R04).
    applyAssetCounter(asset, payload.result.counter);
    announce("文档草稿已保存。");
    if (state.assetsProject && state.assetsProject.projectId === project.projectId) {
      await loadAssets();
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!documentTargetIsCurrent(project, asset)) return;
    failureNotes.show(failure, error, "保存文档草稿");
    await loadDocument();
  }
}

async function publishDocument() {
  const failure = failureNotes.begin(elements.documentError, "publishDocument");
  const project = state.documentProject;
  const asset = state.documentAsset;
  if (!project || !asset) return;
  if (!documentBufferMatches(project, asset)) {
    failureNotes.show(failure, null, null, "该目标的文档尚未载入完成，未发布。");
    announce("文档尚未载入完成，未发布。");
    return;
  }
  const kind = documentKind(asset);
  const verb = DOCUMENT_LABELS[kind].publish;
  try {
    const payload = await api(
      ROUTES.assetAction(project.projectId, asset.assetId, verb),
      {
        method: "POST",
        body: {
          operation: mutation(
            newOperationId(),
            { action: verb, assetId: asset.assetId },
            asset.counter
          ),
        },
      }
    );
    if (!documentTargetIsCurrent(project, asset)) return;
    failureNotes.clear(failure);
    renderDocumentValidation(payload.result.validation, kind);
    // A publish advances the counter too, so the next save or publish must
    // adopt it here or the service refuses it as stale (R04).
    applyAssetCounter(asset, payload.result.counter);
    elements.documentStatus.textContent =
      `已发布第 ${payload.result.revisionNumber} 次修订。`;
    announce(`已发布第 ${payload.result.revisionNumber} 次修订。`);
    if (state.assetsProject && state.assetsProject.projectId === project.projectId) {
      await loadAssets();
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!documentTargetIsCurrent(project, asset)) return;
    failureNotes.show(failure, error, "发布文档修订");
    await loadDocument();
  }
}

async function renderInstance() {
  const failure = failureNotes.begin(elements.documentError, "renderInstance");
  const project = state.documentProject;
  const asset = state.documentAsset;
  if (!project || !asset) return;
  let params;
  try {
    const raw = elements.instanceParams.value.trim();
    params = raw ? JSON.parse(raw) : {};
  } catch (error) {
    elements.instanceNote.textContent = `参数不是合法 JSON：${error.message}`;
    elements.instanceFrame.hidden = true;
    return;
  }
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead(
    "document-instance",
    elements.documentPanel,
    scope
  );
  try {
    const query = params && Object.keys(params).length
      ? `?params=${encodeURIComponent(JSON.stringify(params))}`
      : "";
    const payload = await api(
      ROUTES.assetDocument(project.projectId, asset.assetId, "instance") + query
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    elements.instanceVariants.textContent =
      (payload.declared.variants || []).join("、") || "未声明";
    elements.instanceStates.textContent =
      (payload.declared.states || []).join("、") || "未声明";
    elements.instanceSlots.textContent =
      (payload.declared.slots || []).join("、") || "未声明";
    const unresolved = payload.unsetParams || [];
    elements.instanceNote.textContent =
      `${payload.limitations} 未赋值且无默认值的属性：${unresolved.length ? unresolved.join("、") : "无"}。`;
    elements.instanceFrame.setAttribute("sandbox", "");
    elements.instanceFrame.setAttribute("src", payload.previewUrl);
    elements.instanceFrame.hidden = false;
    announce("已渲染组件样例。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    elements.instanceNote.textContent = "";
    failureNotes.show(failure, error, "渲染组件样例");
  }
}

async function createDocument(kind) {
  const failure = failureNotes.begin(elements.assetsError, `create-${kind}`);
  const project = state.assetsProject;
  if (!project) return;
  const label = kind === "page" ? "页面" : "组件";
  // 创建应答只接管发起时的项目、面板与文档视图；期间换项目、关面板或
  // 另开文档编辑，都只更新列表并播报，不能清掉新的目标。
  const panelAtStart = panelEpoch(elements.assetsPanel);
  const navigationAtStart = navigationEpoch;
  const documentAtStart = {
    projectId: state.documentProject ? state.documentProject.projectId : null,
    assetId: state.documentAsset ? state.documentAsset.assetId : null,
    epoch: panelEpoch(elements.documentPanel),
  };
  const count = (state.assets || []).filter(
    (asset) => asset.kind === kind
  ).length;
  const name = kind === "page" ? `新页面 ${count + 1}` : `新组件 ${count + 1}`;
  const template = kind === "page" ? PAGE_TEMPLATE(name) : COMPONENT_TEMPLATE(name);
  try {
    const payload = await api(
      ROUTES.projectAction(project.projectId, kind === "page" ? "pages" : "components"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), { action: kind === "page" ? "pages" : "components", name }),
          name,
          ...(kind === "page" ? { layout: template } : { definition: template }),
        },
      }
    );
    if (!state.assetsProject || state.assetsProject.projectId !== project.projectId) {
      return;
    }
    if (
      panelEpoch(elements.assetsPanel) !== panelAtStart ||
      navigationEpoch !== navigationAtStart
    ) {
      announce(`已创建${label}文档；当前视图已切换，未自动打开。`);
      return;
    }
    failureNotes.clear(failure);
    await loadAssets();
    if (
      !state.assetsProject ||
      state.assetsProject.projectId !== project.projectId ||
      panelEpoch(elements.assetsPanel) !== panelAtStart ||
      navigationEpoch !== navigationAtStart
    ) {
      announce(`已创建${label}文档；当前视图已切换，未自动打开。`);
      return;
    }
    const documentNow = {
      projectId: state.documentProject ? state.documentProject.projectId : null,
      assetId: state.documentAsset ? state.documentAsset.assetId : null,
      epoch: panelEpoch(elements.documentPanel),
    };
    if (
      documentNow.projectId !== documentAtStart.projectId ||
      documentNow.assetId !== documentAtStart.assetId ||
      documentNow.epoch !== documentAtStart.epoch
    ) {
      announce(`已创建${label}文档；当前文档未被替换。`);
      return;
    }
    await openDocument(payload.result, project);
    announce(`已创建${label}文档。`);
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!state.assetsProject || state.assetsProject.projectId !== project.projectId) {
      return;
    }
    failureNotes.show(failure, error, "新建文档");
  }
}

function COMPONENT_TEMPLATE(name) {
  return {
    name,
    description: "",
    props: [{ name: "label", type: "string", default: "确定" }],
    variants: [],
    states: [],
    slots: [],
    constraints: {},
    dependencies: { tokens: [], components: [] },
  };
}

function PAGE_TEMPLATE(name) {
  return {
    name,
    nodes: [
      { id: "root", type: "stack", children: ["title"], props: { direction: "vertical" } },
      { id: "title", type: "text", props: { text: "标题" } },
    ],
  };
}

async function distillCandidate(event) {
  const failure = failureNotes.begin(elements.documentError, "distillCandidate");
  event.preventDefault();
  const project = state.documentProject;
  const asset = state.documentAsset;
  if (!project || !asset) return;
  const nodeIds = elements.distillNodes.value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  const name = elements.distillName.value.trim();
  try {
    const payload = await api(
      ROUTES.assetAction(project.projectId, asset.assetId, "distill-candidate"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "distill-candidate",
            assetId: asset.assetId,
            nodeIds,
          }),
          sourcePageAssetId: asset.assetId,
          nodeIds,
          ...(name ? { name } : {}),
        },
      }
    );
    if (!documentTargetIsCurrent(project, asset)) return;
    const result = payload.result;
    failureNotes.clear(failure);
    elements.distillResult.textContent =
      `候选 ${result.assetId} 已创建（草稿，complete=${result.candidate.complete}）：` +
      `需补全公开参数与依赖后才能发布。`;
    announce("已生成提炼候选组件。");
    await loadAssets();
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!documentTargetIsCurrent(project, asset)) return;
    elements.distillResult.textContent = "";
    failureNotes.show(failure, error, "生成提炼候选");
  }
}

elements.createComponent.addEventListener("click", () => createDocument("component"));
elements.createPage.addEventListener("click", () => createDocument("page"));
elements.documentSave.addEventListener("click", saveDocument);
elements.documentPublish.addEventListener("click", publishDocument);
elements.documentReload.addEventListener("click", loadDocument);
elements.instanceRender.addEventListener("click", renderInstance);
elements.distillForm.addEventListener("submit", distillCandidate);
elements.documentClose.addEventListener("click", () => {
  failureNotes.dismiss(elements.documentPanel);
  invalidatePanel(elements.documentPanel);
  elements.documentPanel.hidden = true;
  restorePanelTrigger();
  elements.instanceFrame.hidden = true;
  elements.instanceFrame.removeAttribute("src");
  state.documentProject = null;
  state.documentAsset = null;
  state.documentBuffer = null;
  announce("已关闭组件与页面文档。");
});

// -- design system: typed tokens, themes, baseline proposal (WB-05) -----

const TOKEN_ERROR_LABELS = {
  "missing-reference": "缺失引用",
  "reference-cycle": "引用循环",
  "type-mismatch": "类型不符",
  "invalid-value": "取值非法",
  "invalid-reference": "引用写法无效",
};

function tokenErrorLabel(kind) {
  return TOKEN_ERROR_LABELS[kind] || kind;
}



async function openDesignSystem(asset) {
  const project = state.assetsProject;
  if (!project || !asset) return;
  prepareTokensBuffer(project, asset);
  state.tokensProject = project;
  state.tokensAsset = asset;
  elements.tokensHeading.textContent = `设计系统 · ${asset.name}`;
  elements.tokensScope.textContent =
    `项目：${project.name} · 目录：${project.canonicalPath}`;
  const manifest = asset.manifest || [];
  elements.tokensBaselinePath.value = manifest.length ? manifest[0].path : "";
  elements.tokensBaselineResult.textContent = "";
  // The notes live in the project, not in this asset: the default path is
  // the conventional one and the maintainer can point it elsewhere.
  elements.notesPath.value = "DESIGN.md";
  elements.notesText.value = "";
  elements.notesResult.textContent = "";
  // 新目标读取完成前编辑器是禁用的；状态行说明它在等什么。
  elements.tokensStatus.textContent = "正在载入该目标的令牌文件…";
  elements.tokensValidation.textContent = "";
  elements.tokensValidationErrors.textContent = "";
  elements.tokensDiffCounts.textContent = "";
  elements.tokensDiff.textContent = "";
  elements.tokensAffectedNote.textContent = "";
  elements.tokensAffected.textContent = "";
  elements.tokensPreviewNote.textContent = "";
  elements.tokensPreviewFrame.hidden = true;
  elements.tokensPreviewFrame.removeAttribute("src");
  elements.tokensPanel.hidden = false;
  await loadTokenDocument();
  await loadTokenValidation();
  await loadTokenAffected();
  if (!tokensTargetIsCurrent(project, asset)) return;
  focusIntoPanel(elements.tokensHeading);
}

async function loadTokenDocument() {
  const failure = failureNotes.begin(elements.tokensError, "loadTokenDocument");
  const project = state.tokensProject;
  const asset = state.tokensAsset;
  if (!project || !asset) return;
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead("tokens-document", elements.tokensPanel, scope);
  try {
    const payload = await api(
      ROUTES.assetTokens(project.projectId, asset.assetId, "document")
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    elements.tokensDocument.value = payload.text;
    markTokensBufferLoaded(project, asset);
    renderThemeOptions(payload.themes || []);
    const source = payload.source || {};
    elements.tokensStatus.textContent =
      source.kind === "revision"
        ? `编辑器内容来自第 ${source.revisionNumber} 次发布的修订；它不会随源文件改动而变。`
        : "编辑器内容来自草稿（尚未发布）。";
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    // 读取没有完成，状态行不能继续停在“正在载入”。
    elements.tokensStatus.textContent = "";
    failureNotes.show(failure, error, "读取 令牌文件");
  }
}

function renderThemeOptions(themes) {
  const previous = elements.tokensTheme.value;
  elements.tokensTheme.textContent = "";
  const fallback = document.createElement("option");
  fallback.value = "";
  fallback.textContent = "默认（不加主题）";
  elements.tokensTheme.appendChild(fallback);
  for (const theme of themes) {
    const option = document.createElement("option");
    option.value = theme;
    option.textContent = theme;
    elements.tokensTheme.appendChild(option);
  }
  if (previous && themes.includes(previous)) {
    elements.tokensTheme.value = previous;
  } else if (previous) {
    // The stored document no longer declares that theme: drop the sample
    // instead of leaving a picture that no longer matches the tokens.
    elements.tokensPreviewFrame.hidden = true;
    elements.tokensPreviewFrame.removeAttribute("src");
    elements.tokensPreviewNote.textContent = `当前文档已不再声明主题 ${previous}，样例已收起。`;
  }
}

function renderTokenValidation(verdict) {
  const errors = verdict.errors || [];
  renderThemeOptions(verdict.themes || []);
  elements.tokensValidation.textContent = verdict.valid
    ? `校验通过 · ${verdict.tokenCount} 个 token · 分类：${(verdict.categories || []).join("、")}`
    : `校验未通过 · ${errors.length} 个问题，发布会被拒绝`;
  elements.tokensValidationErrors.textContent = "";
  for (const error of errors) {
    const item = document.createElement("li");
    const target = error.target ? ` → ${error.target}` : "";
    item.textContent = `${error.path} · ${tokenErrorLabel(error.kind)}${target}`;
    elements.tokensValidationErrors.appendChild(item);
  }
}

async function loadTokenValidation() {
  const failure = failureNotes.begin(elements.tokensError, "loadTokenValidation");
  const project = state.tokensProject;
  const asset = state.tokensAsset;
  if (!project || !asset) return null;
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead("tokens-validation", elements.tokensPanel, scope);
  try {
    const verdict = await api(
      ROUTES.assetTokens(project.projectId, asset.assetId, "validation")
    );
    if (!panelReadIsCurrent(token)) return null;
    failureNotes.clear(failure);
    renderTokenValidation(verdict);
    return verdict;
  } catch (error) {
    if (handleSessionFailure(error)) return null;
    if (!panelReadIsCurrent(token)) return null;
    elements.tokensValidation.textContent = "";
    elements.tokensValidationErrors.textContent = "";
    failureNotes.show(failure, error, "读取 tokens 校验结果");
    return null;
  }
}

async function loadTokenAffected() {
  const failure = failureNotes.begin(elements.tokensError, "loadTokenAffected");
  const project = state.tokensProject;
  const asset = state.tokensAsset;
  if (!project || !asset) return;
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead("tokens-affected", elements.tokensPanel, scope);
  try {
    const payload = await api(
      ROUTES.assetTokens(project.projectId, asset.assetId, "affected")
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    elements.tokensAffectedNote.textContent = payload.note || "";
    elements.tokensAffected.textContent = "";
    for (const entry of payload.components || []) {
      const item = document.createElement("li");
      item.textContent =
        `组件 ${entry.name}（${entry.kind}）· 固定在第 ${entry.revisionNumber} 次修订`;
      elements.tokensAffected.appendChild(item);
    }
    for (const entry of payload.instances || []) {
      const item = document.createElement("li");
      item.textContent = `实例 ${entry.instanceId} · 资产 ${entry.assetId}`;
      elements.tokensAffected.appendChild(item);
    }
    if (elements.tokensAffected.children.length === 0) {
      const item = document.createElement("li");
      item.textContent = "当前没有已登记的引用。";
      elements.tokensAffected.appendChild(item);
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取受影响的引用");
  }
}

function tokensTargetIsCurrent(project, asset) {
  return Boolean(
    state.tokensProject === project &&
      state.tokensAsset &&
      state.tokensAsset.assetId === asset.assetId
  );
}

// 与文档编辑器同一条规则：旧目标的文本不能写给新目标。
function tokensBufferMatches(project, asset) {
  return Boolean(
    state.tokensBuffer &&
      state.tokensBuffer.projectId === project.projectId &&
      state.tokensBuffer.assetId === asset.assetId
  );
}

function prepareTokensBuffer(project, asset) {
  if (tokensBufferMatches(project, asset)) return;
  state.tokensBuffer = null;
  elements.tokensDocument.value = "";
  elements.tokensDocument.disabled = true;
  elements.tokensSave.disabled = true;
  elements.tokensPublish.disabled = true;
  // 旧目标的校验与状态不能留在新目标的空编辑器旁边。
  elements.tokensValidation.textContent = "";
  elements.tokensValidationErrors.textContent = "";
  elements.tokensStatus.textContent = "";
}

function markTokensBufferLoaded(project, asset) {
  state.tokensBuffer = { projectId: project.projectId, assetId: asset.assetId };
  elements.tokensDocument.disabled = false;
  elements.tokensSave.disabled = false;
  elements.tokensPublish.disabled = false;
}

async function saveTokenDraft() {
  const failure = failureNotes.begin(elements.tokensError, "saveTokenDraft");
  const project = state.tokensProject;
  const asset = state.tokensAsset;
  if (!project || !asset) return;
  if (!tokensBufferMatches(project, asset)) {
    failureNotes.show(failure, null, null, "该目标的令牌文件尚未载入完成，未保存。");
    announce("令牌文件尚未载入完成，未保存。");
    return;
  }
  let parsed;
  try {
    parsed = JSON.parse(elements.tokensDocument.value);
  } catch (error) {
    // A local parse failure never becomes a request: the maintainer sees
    // the real parser message next to the editor.
    elements.tokensValidation.textContent = "本地 JSON 解析失败，未发送任何请求";
    elements.tokensValidationErrors.textContent = "";
    const item = document.createElement("li");
    item.textContent = `JSON 解析错误：${error.message}`;
    elements.tokensValidationErrors.appendChild(item);
    announce("令牌文件不是合法 JSON，未保存。");
    return;
  }
  try {
    const payload = await api(
      ROUTES.assetAction(project.projectId, asset.assetId, "tokens-update"),
      {
        method: "POST",
        body: {
          operation: mutation(
            newOperationId(),
            { action: "tokens-update", assetId: asset.assetId, document: parsed },
            asset.counter
          ),
          document: parsed,
        },
      }
    );
    if (!tokensTargetIsCurrent(project, asset)) return;
    renderTokenValidation(payload.result.validation);
    failureNotes.clear(failure);
    // The write advanced the asset's counter. Adopt it before announcing the
    // save: the status text is what a caller waits on, and a publish issued
    // the moment it appears must already carry the new counter (R04).
    applyAssetCounter(asset, payload.result.counter);
    elements.tokensStatus.textContent =
      "草稿已保存并通过校验；发布新版本后才会成为固定修订。";
    announce("tokens 草稿已保存。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!tokensTargetIsCurrent(project, asset)) return;
    failureNotes.show(failure, error, "保存 tokens 草稿");
    await loadTokenValidation();
  }
}

async function publishTokens() {
  const failure = failureNotes.begin(elements.tokensError, "publishTokens");
  const project = state.tokensProject;
  const asset = state.tokensAsset;
  if (!project || !asset) return;
  if (!tokensBufferMatches(project, asset)) {
    failureNotes.show(failure, null, null, "该目标的令牌文件尚未载入完成，未发布。");
    announce("令牌文件尚未载入完成，未发布。");
    return;
  }
  try {
    const payload = await api(
      ROUTES.assetAction(project.projectId, asset.assetId, "tokens-publish"),
      {
        method: "POST",
        body: {
          operation: mutation(
            newOperationId(),
            { action: "tokens-publish", assetId: asset.assetId },
            asset.counter
          ),
        },
      }
    );
    if (!tokensTargetIsCurrent(project, asset)) return;
    const result = payload.result;
    failureNotes.clear(failure);
    renderTokenValidation(result.validation);
    // Adopt before the status line, for the same reason the save path does:
    // the next write must carry the counter this publish produced (R04).
    applyAssetCounter(asset, payload.result.counter);
    elements.tokensStatus.textContent =
      `已发布第 ${result.revisionNumber} 次修订；引用与项目基线都不会自动升级。`;
    announce(`已发布第 ${result.revisionNumber} 次 tokens 修订。`);
    await loadTokenAffected();
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!tokensTargetIsCurrent(project, asset)) return;
    failureNotes.show(failure, error, "发布 tokens 修订");
    await loadTokenValidation();
  }
}

async function renderTokenPreview() {
  const failure = failureNotes.begin(elements.tokensError, "renderTokenPreview");
  const project = state.tokensProject;
  const asset = state.tokensAsset;
  if (!project || !asset) return;
  const theme = elements.tokensTheme.value;
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead("tokens-preview", elements.tokensPanel, scope);
  try {
    const query = theme ? `?theme=${encodeURIComponent(theme)}` : "";
    const payload = await api(
      ROUTES.assetTokens(project.projectId, asset.assetId, "preview") + query
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    elements.tokensPreviewFrame.setAttribute("sandbox", "");
    elements.tokensPreviewFrame.setAttribute("src", payload.previewUrl);
    elements.tokensPreviewFrame.hidden = false;
    elements.tokensPreviewNote.textContent =
      `样例由同一份 token 解析结果渲染 · 主题：${payload.theme || "默认"} · ` +
      "独立回环来源，无凭证、无管理 API、无外网。";
    announce("已渲染设计系统样例。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "渲染样例预览");
  }
}

async function loadTokenDiff() {
  const failure = failureNotes.begin(elements.tokensError, "loadTokenDiff");
  const project = state.tokensProject;
  const asset = state.tokensAsset;
  if (!project || !asset) return;
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead("tokens-diff", elements.tokensPanel, scope);
  try {
    const payload = await api(
      ROUTES.assetTokens(project.projectId, asset.assetId, "diff")
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    elements.tokensDiffCounts.textContent =
      `第 ${payload.from.revisionNumber} 次 → 第 ${payload.to.revisionNumber} 次修订：` +
      `变更 ${payload.counts.changed} · 新增 ${payload.counts.added} · 删除 ${payload.counts.removed}`;
    elements.tokensDiff.textContent = "";
    for (const entry of payload.changed) {
      const item = document.createElement("li");
      item.textContent = `${entry.path}：${entry.from} → ${entry.to}`;
      elements.tokensDiff.appendChild(item);
    }
    for (const entry of payload.added) {
      const item = document.createElement("li");
      item.textContent = `${entry.path}：新增 ${entry.value}`;
      elements.tokensDiff.appendChild(item);
    }
    for (const entry of payload.removed) {
      const item = document.createElement("li");
      item.textContent = `${entry.path}：删除（原 ${entry.value}）`;
      elements.tokensDiff.appendChild(item);
    }
    if (elements.tokensDiff.children.length === 0) {
      const item = document.createElement("li");
      item.textContent = "两次修订之间没有差异。";
      elements.tokensDiff.appendChild(item);
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    elements.tokensDiff.textContent = "";
    if (error.status === 422) {
      // A missing comparison is not an error the maintainer must fix here.
      elements.tokensDiffCounts.textContent =
        "还没有两个可比较的修订；先发布两次修订再比较。";
      return;
    }
    failureNotes.show(failure, error, "比较版本差异");
  }
}

async function proposeBaseline(event) {
  const failure = failureNotes.begin(elements.tokensError, "proposeBaseline");
  event.preventDefault();
  const project = state.tokensProject;
  const asset = state.tokensAsset;
  if (!project || !asset) return;
  const path = elements.tokensBaselinePath.value.trim();
  try {
    const payload = await api(
      ROUTES.assetAction(project.projectId, asset.assetId, "propose-baseline"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "propose-baseline",
            assetId: asset.assetId,
            path,
          }),
          path,
        },
      }
    );
    if (!tokensTargetIsCurrent(project, asset)) return;
    const proposal = payload.result;
    failureNotes.clear(failure);
    elements.tokensBaselineResult.textContent =
      `提案 ${proposal.proposalId} 状态：${proposalStateLabel(proposal.state)} · ` +
      `目标 ${proposal.changes[0].path}。请到“变更提案”面板复核 diff 并授权；` +
      "本操作没有写入项目文件。";
    announce("已生成基线替换提案，等待维护者授权。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!tokensTargetIsCurrent(project, asset)) return;
    elements.tokensBaselineResult.textContent = "";
    failureNotes.show(failure, error, "生成基线替换提案");
  }
}

async function proposeNotes(event) {
  const failure = failureNotes.begin(elements.tokensError, "proposeNotes");
  event.preventDefault();
  const project = state.tokensProject;
  if (!project) return;
  const path = elements.notesPath.value.trim();
  const text = elements.notesText.value;
  if (!path || !text) {
    announce("说明提案需要文件路径与内容。");
    return;
  }
  try {
    const payload = await api(
      ROUTES.projectAction(project.projectId, "notes-propose"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "notes-propose",
            projectId: project.projectId,
            path,
          }),
          path,
          text,
        },
      }
    );
    if (state.tokensProject !== project) return;
    const proposal = payload.result.proposal;
    failureNotes.clear(failure);
    elements.notesResult.textContent =
      `提案 ${proposal.proposalId} 状态：${proposalStateLabel(proposal.state)} · ` +
      `目标 ${proposal.changes[0].path}。请到“变更提案”面板复核 diff 并授权；` +
      "本操作没有写入项目文件。";
    announce("已生成设计说明提案，等待维护者授权。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.tokensProject !== project) return;
    elements.notesResult.textContent = "";
    failureNotes.show(failure, error, "生成设计说明提案");
  }
}

elements.tokensSave.addEventListener("click", saveTokenDraft);
elements.tokensPublish.addEventListener("click", publishTokens);
elements.tokensReload.addEventListener("click", loadTokenDocument);
elements.tokensPreviewRefresh.addEventListener("click", renderTokenPreview);
elements.tokensDiffButton.addEventListener("click", loadTokenDiff);
elements.tokensBaselineForm.addEventListener("submit", proposeBaseline);
elements.notesForm.addEventListener("submit", proposeNotes);
elements.tokensClose.addEventListener("click", () => {
  failureNotes.dismiss(elements.tokensPanel);
  invalidatePanel(elements.tokensPanel);
  elements.tokensPanel.hidden = true;
  restorePanelTrigger();
  elements.tokensPreviewFrame.hidden = true;
  elements.tokensPreviewFrame.removeAttribute("src");
  state.tokensProject = null;
  state.tokensAsset = null;
  state.tokensBuffer = null;
  announce("已关闭设计系统。");
});

// -- canvas: boards, gestures, throttled save, undo (WB-07) -------------

const CANVAS_SAVE_DEBOUNCE_MS = 500;
const CANVAS_SAVE_DEADLINE_MS = 2000;

function activeBoard() {
  const doc = state.canvasDocument;
  if (!doc) return null;
  return (
    (doc.boards || []).find((board) => board.id === state.canvasBoardId) ||
    (doc.boards || [])[0] ||
    null
  );
}

function selectedNodes() {
  const board = activeBoard();
  if (!board) return [];
  return board.nodes.filter((node) => state.canvasSelection.includes(node.id));
}

function setCanvasSaveState(kind, message) {
  state.canvasSaveState = kind;
  const labels = {
    idle: "未载入画布",
    saved: "已保存（服务已确认）",
    dirty: "有未保存编辑…",
    saving: "保存中…",
    failed: "保存失败：编辑仍在内存中，可重试或另存分支",
    conflict: "保存冲突：另一处已写入，本页草稿未覆盖它",
  };
  elements.canvasSaveState.textContent = message || labels[kind] || kind;
  elements.canvasRetry.hidden = kind !== "failed";
  elements.canvasFork.hidden = kind !== "conflict";
  elements.canvasDirtyNote.hidden = !(kind === "failed" || kind === "conflict");
}



// -- local draft mirror (the server stays authoritative) ----------------

function applyLocalCommand(command) {
  const doc = state.canvasDocument;
  if (!doc) return;
  const board = (doc.boards || []).find((item) => item.id === command.boardId);
  const nodeOf = (id) => board && board.nodes.find((item) => item.id === id);
  if (command.kind === "board-add") {
    doc.boards.push({
      id: command.boardId,
      name: command.name,
      width: command.width || 1200,
      height: command.height || 800,
      background: "",
      nodes: [],
      flowEdges: [],
    });
  } else if (command.kind === "board-rename" && board) {
    board.name = command.name;
  } else if (command.kind === "board-resize" && board) {
    board.width = command.width;
    board.height = command.height;
  } else if (command.kind === "node-add" && board) {
    board.nodes.push(command.node);
  } else if (command.kind === "node-move" && board) {
    for (const id of command.nodeIds) {
      const node = nodeOf(id);
      if (!node) continue;
      node.layout.x = Math.round((node.layout.x + command.dx) * 1000) / 1000;
      node.layout.y = Math.round((node.layout.y + command.dy) * 1000) / 1000;
    }
  } else if (command.kind === "node-resize" && board) {
    const node = nodeOf(command.nodeId);
    if (node) Object.assign(node.layout, command.layout);
  } else if (command.kind === "node-delete" && board) {
    board.nodes = board.nodes.filter((node) => !command.nodeIds.includes(node.id));
    for (const node of board.nodes) {
      node.children = (node.children || []).filter(
        (child) => !command.nodeIds.includes(child)
      );
    }
  } else if (command.kind === "node-duplicate" && board) {
    command.newIds = command.nodeIds.map((id) => {
      const source = nodeOf(id);
      const clone = JSON.parse(JSON.stringify(source));
      clone.id = `n_${Math.random().toString(16).slice(2, 14)}`;
      clone.layout.x += 16;
      clone.layout.y += 16;
      clone.layout.z = board.nodes.length;
      board.nodes.push(clone);
      return clone.id;
    });
  } else if (command.kind === "node-props" && board) {
    const node = nodeOf(command.nodeId);
    if (node) node.props = { ...node.props, ...command.props };
  } else if (command.kind === "instance-params" && board) {
    const node = nodeOf(command.nodeId);
    if (node) node.props = { ...node.props, params: command.params };
  } else if (command.kind === "node-group" && board) {
    const selected = command.nodeIds;
    const nodes = selected.map(nodeOf).filter(Boolean);
    if (nodes.length) {
      const xs = nodes.map((node) => node.layout.x);
      const ys = nodes.map((node) => node.layout.y);
      const group = {
        id: `n_${Math.random().toString(16).slice(2, 14)}`,
        type: "container",
        children: [...selected],
        props: { label: "分组" },
        layout: {
          x: Math.min(...xs),
          y: Math.min(...ys),
          width: 320,
          height: 200,
          z: Math.max(...nodes.map((node) => node.layout.z || 0)),
        },
      };
      for (const node of board.nodes) {
        if (selected.includes(node.id)) continue;
        node.children = (node.children || []).filter(
          (child) => !selected.includes(child)
        );
      }
      command.groupId = group.id;
      board.nodes.push(group);
    }
  }
}

// -- command queue with 500 ms debounce / 2 s deadline -------------------

function queueCanvasCommand(command, options) {
  applyLocalCommand(command);
  state.canvasEditSerial += 1;
  state.canvasQueue.push(command);
  if (options && options.selectCreated) {
    const created = command.newIds || (command.groupId ? [command.groupId] : null);
    if (created) state.canvasSelection = [...created];
  }
  if (state.canvasSaveState === "saved") setCanvasSaveState("dirty");
  scheduleCanvasFlush();
  renderCanvas();
}

function scheduleCanvasFlush() {
  if (state.canvasTimers.debounce !== null) {
    window.clearTimeout(state.canvasTimers.debounce);
  }
  state.canvasTimers.debounce = window.setTimeout(
    () => flushCanvasQueue(),
    CANVAS_SAVE_DEBOUNCE_MS
  );
  if (state.canvasTimers.deadline === null) {
    // Continuous editing still commits at most every 2 s (R09).
    state.canvasTimers.deadline = window.setTimeout(
      () => flushCanvasQueue(),
      CANVAS_SAVE_DEADLINE_MS
    );
  }
}

function clearCanvasTimers() {
  if (state.canvasTimers.debounce !== null) {
    window.clearTimeout(state.canvasTimers.debounce);
    state.canvasTimers.debounce = null;
  }
  if (state.canvasTimers.deadline !== null) {
    window.clearTimeout(state.canvasTimers.deadline);
    state.canvasTimers.deadline = null;
  }
}

// 请求属于创建它时的项目/画布。切换可以在写入仍在收尾时关闭面板；它的结果
// 必须留在原项目，不能落到下一个当前项目。
function canvasTargetIsCurrent(project, canvas) {
  return Boolean(
    project &&
      canvas &&
      state.canvasProject &&
      state.canvas &&
      state.canvasProject.projectId === project.projectId &&
      state.canvas.canvasId === canvas.canvasId
  );
}

function sameNodeSelection(left, right) {
  if (left.length !== right.length) return false;
  // 请求体保留选中顺序，旧应答也必须按同一顺序描述当时的上下文。
  return left.every((id, index) => id === right[index]);
}

// 同一画布里的选中对象与画板也属于操作上下文：它们变了，旧应答就不再
// 描述维护者现在要操作的东西。
function canvasContextIsCurrent(token, project, canvas, boardId, nodeIds) {
  return Boolean(
    canvasTargetIsCurrent(project, canvas) &&
      panelReadIsCurrent(token) &&
      state.canvasBoardId === boardId &&
      sameNodeSelection(nodeIds, state.canvasSelection)
  );
}

// 确认绑定的是某一个选择及其 digest：期间建立了新选择，旧确认的成功或
// 失败都不能改写它。
function canvasConfirmIsCurrent(token, project, canvas, selectionId, digest) {
  return Boolean(
    canvasTargetIsCurrent(project, canvas) &&
      panelReadIsCurrent(token) &&
      state.context &&
      state.context.selectionId === selectionId &&
      state.context.digest === digest
  );
}

function canvasPreviewIsCurrent(token, project, canvas) {
  return Boolean(
    canvasTargetIsCurrent(project, canvas) && panelReadIsCurrent(token)
  );
}

// 返回值表示本次批次是否已被服务端确认：调用方靠它区分“已保存”和
// “已放弃/失败”，而不是靠命令对象身份或队列长度猜测。
async function flushCanvasQueue() {
  clearCanvasTimers();
  if (!state.canvas || !state.canvasProject) return false;
  // 已发出的保存还没返回时，队列为空只说明“都发出去了”，不等于“都保存
  // 了”：先等这次确认，再决定还有没有要提交的编辑。
  if (state.canvasInFlight) {
    await state.canvasInFlight;
    if (!state.canvas || !state.canvasProject) return false;
  }
  if (state.canvasQueue.length === 0) return false;
  // 失效的会话没有授权写入，不可写的项目没有可行写入。两者都不能靠“照发
  // 草稿”去试探。
  if (!sessionUsable()) return false;
  if (!canvasProjectWritable()) {
    setCanvasSaveState("failed", "项目当前不可写，编辑保留在内存中。");
    return false;
  }
  // 一次只发一个请求：队列为空只表示“已发出”，不表示“已保存”。
  if (state.canvasInFlight) {
    await state.canvasInFlight;
    if (!state.canvas || !state.canvasProject) return false;
    if (state.canvasQueue.length === 0) return false;
  }
  const project = state.canvasProject;
  const canvas = state.canvas;
  // 已确认丢弃的命令还留在队列里（本地镜像与失败恢复要用），但它们不能
  // 借由这次保存发出去。只把其余命令组成本次批次。
  const commands = [];
  state.canvasQueue = state.canvasQueue.filter((command) => {
    if (state.canvasDiscardHold.has(command)) return true;
    commands.push(command);
    return false;
  });
  if (commands.length === 0) return false;
  // Local mirror fields never leave the page: the server rejects unknown
  // command fields, which is what keeps the two sides honest.
  const wire = commands.map((command) => ({ ...command }));
  // 这份草稿一旦被显式丢弃，本请求的结果就与当前页面无关了。
  const draftEpoch = state.canvasDraftEpoch;
  const failure = failureNotes.begin(elements.canvasError, "flushCanvasQueue");
  setCanvasSaveState("saving");
  const request = (async () => {
    try {
      const payload = await api(
        ROUTES.canvasAction(project.projectId, canvas.canvasId, "commands"),
        {
          method: "POST",
          body: {
            operation: mutation(
              newOperationId(),
              { action: "commands", canvasId: canvas.canvasId, commands: wire },
              state.canvasCounter
            ),
            commands: wire,
          },
        }
      );
      if (draftEpoch !== state.canvasDraftEpoch) return false;
      if (!canvasTargetIsCurrent(project, canvas)) return false;
      // 保存应答可以落在一次拖动中间：手势直接改内存文档，本次拖动的命令
      // 要到 pointerup 才入队。此刻采用服务端文档会把进行中的布局改回已确认
      // 状态，pointerup 再按手势起点算位移，就会丢失或与后续操作叠加。
      // 等这次指针事务结束后再采用，让确认文档 + 队列（含刚入队的拖动命令）
      // 恰好重放出一次位移。等待期间归属可能变化，解除后必须重查。
      if (canvasGesture !== null) {
        await waitForCanvasGestureEnd();
        if (draftEpoch !== state.canvasDraftEpoch) return false;
        if (!canvasTargetIsCurrent(project, canvas)) return false;
      }
      failureNotes.clear(failure);
      adoptCanvasPayload(payload);
      setCanvasSaveState("saved");
      return true;
    } catch (error) {
      const discarded = draftEpoch !== state.canvasDraftEpoch;
      if (handleSessionFailure(error)) {
        // 把已发命令并入保留草稿；失效会话不提供重试入口，也不能宣称已保存。
        if (!discarded) state.canvasQueue = [...commands, ...state.canvasQueue];
        return false;
      }
      if (discarded) return false;
      if (!canvasTargetIsCurrent(project, canvas)) return false;
      // 请求在途时排入的编辑比被拒的命令更新；被拒命令必须排在前面重发，
      // 不能被丢掉。
      state.canvasQueue = [...commands, ...state.canvasQueue];
      if (error.status === 409) {
        setCanvasSaveState("conflict");
        failureNotes.show(failure, null, null, "保存冲突：另一窗口或智能体已写入该画布。本页草稿未被覆盖，可另存分支。");
        return false;
      }
      setCanvasSaveState("failed");
      failureNotes.show(failure, error, "保存画布编辑");
      return false;
    } finally {
      if (state.canvasInFlight === request) state.canvasInFlight = null;
    }
  })();
  state.canvasInFlight = request;
  return await request;
}

async function settleCanvasWrites() {
  for (;;) {
    if (state.canvasInFlight) {
      await state.canvasInFlight;
      if (!state.canvas || !state.canvasProject) return;
      continue;
    }
    if (state.canvasQueue.length === 0) return;
    // 服务端确认的批次继续结算期间新增的编辑；失败或放弃时停止，交给
    // 上层显示原因。判断只看确认结果，不依赖命令对象身份。
    if (!(await flushCanvasQueue())) return;
    if (!state.canvas || !state.canvasProject) return;
  }
}

function adoptCanvasPayload(envelope) {
  // Mutation responses carry the payload under `result` and the confirmed
  // counter at the envelope level: reading the wrong level would leave the
  // window on a stale counter and make every later save a conflict.
  const payload = envelope.result || envelope;
  if (payload.canvas) state.canvas = payload.canvas;
  if (typeof envelope.counter === "number") state.canvasCounter = envelope.counter;
  else if (payload.canvas) state.canvasCounter = payload.canvas.counter;
  if (payload.document) {
    state.canvasDocument = payload.document;
    // Commands queued while this request was in flight stay applied on top
    // of the confirmed document.
    for (const pending of state.canvasQueue) applyLocalCommand(pending);
  }
  if (payload.history) state.canvasHistory = payload.history;
  renderCanvas();
}

function canvasHasUnsavedEdits() {
  // 保留草稿活得比面板久：会话清理不能靠隐藏所属面板把它变成“已保存”。
  if (state.retainedCanvasDraft) return true;
  if (!state.canvasProject) return false;
  return (
    state.canvasQueue.length > 0 ||
    state.canvasSaveState === "failed" ||
    Boolean(state.canvasInFlight)
  );
}

window.addEventListener("beforeunload", (event) => {
  if (!canvasHasUnsavedEdits()) return;
  event.preventDefault();
  event.returnValue = "画布还有未确认的编辑。";
});

// -- rendering -----------------------------------------------------------

// 没有画布文档时，舞台和它周边的读数也必须真的空下来：早退只会停在同一
// 张旧舞台上，新项目读到的空列表就变成了“标题换了、内容没换”。
function clearCanvasView() {
  elements.canvasSelect.textContent = "";
  elements.canvasBoardSelect.textContent = "";
  elements.canvasStage.textContent = "";
  elements.canvasStage.style.width = "";
  elements.canvasStage.style.height = "";
  elements.canvasStage.style.background = "";
  elements.canvasStage.style.transform = "";
  elements.canvasSelection.textContent = "未选择任何节点";
  elements.canvasNodeProps.hidden = true;
  elements.canvasBoardProps.hidden = true;
  elements.canvasInstanceProps.hidden = true;
  elements.flowList.textContent = "";
  elements.flowFrom.textContent = "";
  elements.flowTo.textContent = "";
  elements.schemeWidth.value = "";
  elements.schemeHeight.value = "";
  elements.schemeDevice.value = "";
  elements.schemeRules.value = "";
  elements.schemeRegions.value = "";
  elements.schemeAcceptance.value = "";
  elements.schemeNote.textContent = "";
  elements.canvasUndo.disabled = true;
  elements.canvasRedo.disabled = true;
  elements.snapshotList.textContent = "";
  elements.compareLeft.textContent = "";
  elements.compareRight.textContent = "";
  elements.canvasSnapshotFrame.hidden = true;
  elements.canvasSnapshotFrame.removeAttribute("src");
  elements.canvasSnapshotNote.textContent = "";
  elements.compareGrid.hidden = true;
  elements.compareNote.textContent = "";
  elements.compareLeftFrame.removeAttribute("src");
  elements.compareRightFrame.removeAttribute("src");
}

function renderCanvas() {
  const doc = state.canvasDocument;
  if (!doc) {
    clearCanvasView();
    return;
  }
  const boards = doc.boards || [];
  elements.canvasBoardSelect.textContent = "";
  for (const board of boards) {
    const option = document.createElement("option");
    option.value = board.id;
    option.textContent = board.name;
    option.selected = board.id === state.canvasBoardId;
    elements.canvasBoardSelect.appendChild(option);
  }
  const board = activeBoard();
  if (!board) {
    elements.canvasStage.textContent = "";
    return;
  }
  elements.canvasStage.style.width = board.width + "px";
  elements.canvasStage.style.height = board.height + "px";
  elements.canvasStage.style.background = board.background || "var(--canvas-stage-bg)";
  elements.canvasStage.style.transform =
    `translate(${state.canvasView.x}px, ${state.canvasView.y}px) ` +
    `scale(${state.canvasView.scale})`;
  const ordered = [...board.nodes].sort(
    (left, right) => (left.layout.z || 0) - (right.layout.z || 0)
  );
  renderCanvasNodes(ordered);
  renderCanvasSelection();
  renderCanvasProps();
  renderFlows();
  renderScheme();
  elements.canvasUndo.disabled = !state.canvasHistory.canUndo;
  elements.canvasRedo.disabled = !state.canvasHistory.canRedo;
}

function renderCanvasNodes(ordered) {
  // A drag moves one node and a click flips one attribute, so the stage is
  // reconciled in place whenever the same nodes are already there in the same
  // z-order. Rebuilding all of them per pointermove is what made dragging a
  // large board slow. Any structural change rebuilds instead.
  const current = Array.from(
    elements.canvasStage.querySelectorAll(".canvas-node")
  );
  const reusable =
    current.length === ordered.length &&
    current.every(
      (element, index) => element.dataset.nodeId === ordered[index].id
    );
  if (!reusable) {
    elements.canvasStage.textContent = "";
    for (const node of ordered) {
      elements.canvasStage.appendChild(canvasNodeElement(node));
    }
    return;
  }
  ordered.forEach((node, index) => updateCanvasNodeElement(current[index], node));
}

function canvasNodeElement(node) {
  const box = document.createElement("div");
  box.dataset.nodeId = node.id;
  box.tabIndex = 0;
  const label = document.createElement("span");
  label.className = "canvas-node-label";
  box.appendChild(label);
  const handle = document.createElement("span");
  handle.className = "canvas-resize-handle";
  handle.title = "拖动缩放";
  box.appendChild(handle);
  updateCanvasNodeElement(box, node);
  return box;
}

function updateCanvasNodeElement(box, node) {
  const className = "canvas-node canvas-node-" + node.type;
  if (box.className !== className) box.className = className;
  const selected = String(state.canvasSelection.includes(node.id));
  if (box.dataset.selected !== selected) box.dataset.selected = selected;
  setCanvasNodeStyle(box, "left", node.layout.x + "px");
  setCanvasNodeStyle(box, "top", node.layout.y + "px");
  setCanvasNodeStyle(box, "width", node.layout.width + "px");
  setCanvasNodeStyle(box, "height", node.layout.height + "px");
  setCanvasNodeStyle(box, "zIndex", String(node.layout.z || 0));
  const label = canvasNodeLabel(node);
  // The label is the first child by construction: canvasNodeElement builds
  // label-then-handle. Insert anything before it and this writes the wrong
  // element, silently, only on the reconciled path.
  const labelElement = box.firstElementChild;
  if (labelElement.textContent !== label) labelElement.textContent = label;
}

// Writing the same value back still dirties the element's style, so the
// reconciled path only touches what actually changed.
function setCanvasNodeStyle(box, property, value) {
  if (box.style[property] !== value) box.style[property] = value;
}

function canvasNodeLabel(node) {
  const props = node.props || {};
  if (node.type === "text") return props.text || "文本";
  if (node.type === "link" || node.type === "button") return props.label || node.type;
  if (node.type === "image") return props.source || "图片";
  if (node.type === "slot") return "slot " + (props.name || "");
  if (node.type === "instance") {
    const instance = state.canvasInstances.get(props.instanceId);
    const revision = instance ? `第 ${instance.revisionNumber ?? "?"} 次修订` : "实例";
    return `实例 · ${revision} · 参数 ${Object.keys(props.params || {}).length} 项`;
  }
  return props.label || node.type;
}

function renderCanvasSelection() {
  const nodes = selectedNodes();
  if (nodes.length === 0) {
    elements.canvasSelection.textContent = "未选择任何节点";
  } else if (nodes.length === 1) {
    elements.canvasSelection.textContent = `已选择 ${nodes[0].type} 节点`;
  } else {
    elements.canvasSelection.textContent = `已选择 ${nodes.length} 个节点`;
  }
}

function renderCanvasProps() {
  const board = activeBoard();
  const nodes = selectedNodes();
  const node = nodes.length === 1 ? nodes[0] : null;
  elements.canvasNodeProps.hidden = node === null;
  elements.canvasBoardProps.hidden = board === null;
  if (node) {
    elements.propX.value = node.layout.x;
    elements.propY.value = node.layout.y;
    elements.propWidth.value = node.layout.width;
    elements.propHeight.value = node.layout.height;
    const content = canvasContentField(node);
    elements.propContentLabel.textContent = content.label;
    elements.propContent.value = content.value;
    elements.propToken.value = node.props.tokenRef || "";
    // Spacing reads back from the node so the panel shows what is set.
    const spacing = ["stack", "grid", "container"].includes(node.type);
    elements.propGap.value = spacing ? node.props.gap || "" : "";
    elements.propPadding.value = spacing ? node.props.padding || "" : "";
    elements.propDirection.value = spacing ? node.props.direction || "" : "";
    elements.propAlign.value = spacing ? node.props.align || "" : "";
    elements.propColumns.value =
      spacing && node.props.columns != null ? node.props.columns : "";
    for (const field of [
      elements.propGap,
      elements.propPadding,
      elements.propDirection,
      elements.propAlign,
      elements.propColumns,
      elements.propSpacingApply,
    ]) {
      field.disabled = !spacing;
    }
  }
  if (board) {
    elements.boardWidth.value = board.width;
    elements.boardHeight.value = board.height;
  }
  const instance = node && node.type === "instance" ? node : null;
  elements.canvasInstanceProps.hidden = instance === null;
  if (instance) {
    const row = state.canvasInstances.get(instance.props.instanceId);
    elements.canvasInstanceInfo.textContent = row
      ? `实例 ${instance.props.instanceId} · 资产 ${row.assetId} · 当前第 ${
          row.revisionNumber ?? "?"
        } 次修订`
      : `实例 ${instance.props.instanceId} 不在本项目实例清单中（发布或授权可能已变化）。`;
    elements.canvasInstanceParams.value = JSON.stringify(
      instance.props.params || {},
      null,
      2
    );
    elements.canvasInstanceUpgrade.disabled = !row;
  }
}

// -- view transforms -----------------------------------------------------

function setCanvasZoom(scale) {
  state.canvasView.scale = Math.min(3, Math.max(0.2, scale));
  elements.canvasZoomLabel.textContent = Math.round(state.canvasView.scale * 100) + "%";
  renderCanvas();
}

function fitCanvasView() {
  const board = activeBoard();
  if (!board) return;
  const box = elements.canvasViewport.getBoundingClientRect();
  if (box.width < 40 || box.height < 40) return;
  const scale = Math.min(
    2,
    Math.max(
      0.2,
      Math.min((box.width - 40) / board.width, (box.height - 40) / board.height)
    )
  );
  state.canvasView.scale = scale;
  state.canvasView.x = Math.max(16, (box.width - board.width * scale) / 2);
  state.canvasView.y = Math.max(16, (box.height - board.height * scale) / 2);
  elements.canvasZoomLabel.textContent = Math.round(scale * 100) + "%";
  renderCanvas();
}

// -- pointer gestures: one gesture is one transaction --------------------

let canvasGesture = null;
let canvasGestureSerial = 0;
// 手势直接改内存文档，命令要到 pointerup 才入队。保存确认若在拖动期间采用
// 服务端文档，就会把进行中的位移改写回已确认布局。等待方在采用前等这一次
// 指针事务结束；pointerup、pointercancel、指针丢失和面板离场都会解除等待。
let canvasGestureWait = null;
let canvasGestureWaitResolve = null;

function waitForCanvasGestureEnd() {
  if (!canvasGesture) return Promise.resolve();
  if (!canvasGestureWait) {
    canvasGestureWait = new Promise((resolve) => {
      canvasGestureWaitResolve = resolve;
    });
  }
  return canvasGestureWait;
}

function releaseCanvasGestureWait() {
  const resolve = canvasGestureWaitResolve;
  canvasGestureWait = null;
  canvasGestureWaitResolve = null;
  if (resolve) resolve();
}

// 面板或草稿离场后没有下一次指针事件可以结束手势：显式结束它并解除等待，
// 否则等在采用前的保存会一直挂住 canvasInFlight，挡住后续保存与切画布。
// 进行中的 move/resize 只改过内存文档、尚未在 pointerup 排队命令；这里有意
// 丢弃这半程位移，不入队：调用方要么紧接着清空队列/释放草稿（项目切换、
// 明确丢弃），要么保留的是一份会话已失效、没有写入或恢复入口的草稿；此刻
// 排队会立刻被同一轮清理抹掉，或留下一个永远发不出的命令让离页警告失真。
// 边界：只丢弃当前未提交的拖动位移；已排队的命令仍按既有保留/丢弃路径处理。
function cancelCanvasGesture() {
  if (!canvasGesture) {
    releaseCanvasGestureWait();
    return;
  }
  canvasGesture = null;
  elements.canvasViewport.dataset.panning = "false";
  const overlay = elements.canvasStage.querySelector(".canvas-box");
  if (overlay) overlay.remove();
  releaseCanvasGestureWait();
}

function canvasPoint(event) {
  const stage = elements.canvasStage.getBoundingClientRect();
  return {
    x: (event.clientX - stage.left) / state.canvasView.scale,
    y: (event.clientY - stage.top) / state.canvasView.scale,
  };
}

function beginCanvasGesture(event) {
  if (event.button !== 0) return;
  const board = activeBoard();
  if (!board) return;
  canvasGestureSerial += 1;
  const target = event.target.closest(".canvas-node");
  if (!target) {
    if (event.altKey) {
      canvasGesture = { kind: "pan", startX: event.clientX, startY: event.clientY };
      elements.canvasViewport.dataset.panning = "true";
    } else {
      canvasGesture = { kind: "box", start: canvasPoint(event) };
    }
    elements.canvasViewport.setPointerCapture(event.pointerId);
    return;
  }
  // Suppress native pointer focus on the node replaced by renderCanvas().
  event.preventDefault();
  elements.canvasViewport.focus({ preventScroll: true });
  const nodeId = target.dataset.nodeId;
  const additive = event.shiftKey || event.metaKey || event.ctrlKey;
  if (additive && !state.canvasSelection.includes(nodeId)) {
    state.canvasSelection = [...state.canvasSelection, nodeId];
  } else if (!state.canvasSelection.includes(nodeId)) {
    state.canvasSelection = [nodeId];
  }
  renderCanvas();
  if (event.target.classList.contains("canvas-resize-handle")) {
    const node = selectedNodes()[0];
    canvasGesture = node
      ? {
          kind: "resize",
          nodeId: node.id,
          start: canvasPoint(event),
          origin: { ...node.layout },
        }
      : null;
    // 没有可缩放的节点时不建立手势，也不会收到结束事件；先前手势留下的
    // 等待方必须在此解除，否则等在采用前的保存/撤销会永远挂住。
    if (canvasGesture === null) releaseCanvasGestureWait();
  } else {
    canvasGesture = {
      kind: "move",
      start: canvasPoint(event),
      origins: selectedNodes().map((node) => ({
        id: node.id,
        layout: { ...node.layout },
      })),
    };
  }
  if (canvasGesture) elements.canvasViewport.setPointerCapture(event.pointerId);
}

function updateCanvasGesture(event) {
  if (!canvasGesture) return;
  const board = activeBoard();
  if (!board) return;
  if (canvasGesture.kind === "pan") {
    state.canvasView.x += event.clientX - canvasGesture.startX;
    state.canvasView.y += event.clientY - canvasGesture.startY;
    canvasGesture.startX = event.clientX;
    canvasGesture.startY = event.clientY;
    renderCanvas();
    return;
  }
  if (canvasGesture.kind === "box") {
    const current = canvasPoint(event);
    const box = {
      x: Math.min(canvasGesture.start.x, current.x),
      y: Math.min(canvasGesture.start.y, current.y),
      width: Math.abs(current.x - canvasGesture.start.x),
      height: Math.abs(current.y - canvasGesture.start.y),
    };
    let overlay = elements.canvasStage.querySelector(".canvas-box");
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.className = "canvas-box";
      elements.canvasStage.appendChild(overlay);
    }
    overlay.style.left = box.x + "px";
    overlay.style.top = box.y + "px";
    overlay.style.width = box.width + "px";
    overlay.style.height = box.height + "px";
    return;
  }
  const point = canvasPoint(event);
  if (canvasGesture.kind === "move") {
    const dx = Math.round((point.x - canvasGesture.start.x) * 100) / 100;
    const dy = Math.round((point.y - canvasGesture.start.y) * 100) / 100;
    for (const origin of canvasGesture.origins) {
      const node = board.nodes.find((item) => item.id === origin.id);
      if (!node) continue;
      node.layout.x = Math.round((origin.layout.x + dx) * 1000) / 1000;
      node.layout.y = Math.round((origin.layout.y + dy) * 1000) / 1000;
    }
    renderCanvas();
    return;
  }
  if (canvasGesture.kind === "resize") {
    const node = board.nodes.find((item) => item.id === canvasGesture.nodeId);
    if (!node) return;
    node.layout.width = Math.max(
      8,
      Math.round(canvasGesture.origin.width + (point.x - canvasGesture.start.x))
    );
    node.layout.height = Math.max(
      8,
      Math.round(canvasGesture.origin.height + (point.y - canvasGesture.start.y))
    );
    renderCanvas();
  }
}

function endCanvasGesture(event) {
  if (!canvasGesture) return;
  const gesture = canvasGesture;
  canvasGesture = null;
  elements.canvasViewport.dataset.panning = "false";
  try {
    finishCanvasGesture(gesture, event);
  } finally {
    // 结束路径有多个早退：解放在采用前等待的保存，无论本次手势是否排队了命令。
    releaseCanvasGestureWait();
  }
}

function finishCanvasGesture(gesture, event) {
  const board = activeBoard();
  if (gesture.kind === "pan") return;
  if (gesture.kind === "box") {
    const overlay = elements.canvasStage.querySelector(".canvas-box");
    const box = overlay
      ? {
          x: parseFloat(overlay.style.left),
          y: parseFloat(overlay.style.top),
          width: parseFloat(overlay.style.width),
          height: parseFloat(overlay.style.height),
        }
      : null;
    if (overlay) overlay.remove();
    if (!box || !board) return;
    const hit =
      box.width > 3 || box.height > 3
        ? board.nodes
            .filter(
              (node) =>
                node.layout.x >= box.x - 1 &&
                node.layout.y >= box.y - 1 &&
                node.layout.x + node.layout.width <= box.x + box.width + 1 &&
                node.layout.y + node.layout.height <= box.y + box.height + 1
            )
            .map((node) => node.id)
        : [];
    state.canvasSelection = event.shiftKey
      ? [...new Set([...state.canvasSelection, ...hit])]
      : hit;
    renderCanvas();
    return;
  }
  if (!board) return;
  if (gesture.kind === "move") {
    const moved = gesture.origins
      .map((origin) => {
        const node = board.nodes.find((item) => item.id === origin.id);
        if (!node) return null;
        return {
          id: origin.id,
          dx: Math.round((node.layout.x - origin.layout.x) * 1000) / 1000,
          dy: Math.round((node.layout.y - origin.layout.y) * 1000) / 1000,
        };
      })
      .filter((entry) => entry && (entry.dx !== 0 || entry.dy !== 0));
    if (moved.length === 0) return;
    queueCanvasCommand({
      kind: "node-move",
      boardId: board.id,
      nodeIds: moved.map((entry) => entry.id),
      dx: moved[0].dx,
      dy: moved[0].dy,
    });
    return;
  }
  if (gesture.kind === "resize") {
    const node = board.nodes.find((item) => item.id === gesture.nodeId);
    if (!node) return;
    if (
      node.layout.width === gesture.origin.width &&
      node.layout.height === gesture.origin.height
    ) {
      return;
    }
    queueCanvasCommand({
      kind: "node-resize",
      boardId: board.id,
      nodeId: node.id,
      layout: {
        x: node.layout.x,
        y: node.layout.y,
        width: node.layout.width,
        height: node.layout.height,
      },
    });
  }
}

// -- keyboard alternatives ----------------------------------------------

function moveSelectionBy(dx, dy) {
  const board = activeBoard();
  if (!board || state.canvasSelection.length === 0) return;
  queueCanvasCommand({
    kind: "node-move",
    boardId: board.id,
    nodeIds: [...state.canvasSelection],
    dx,
    dy,
  });
}

async function canvasUndoRedo(verb) {
  const failure = failureNotes.begin(elements.canvasError, `canvas-${verb}`);
  if (!state.canvas || !state.canvasProject) return;
  const project = state.canvasProject;
  const canvas = state.canvas;
  // 这份回答属于发起时的草稿：期间草稿被显式丢弃，结果就不能落到当前页面。
  const draftEpoch = state.canvasDraftEpoch;
  if (state.canvasQueue.length > 0) await flushCanvasQueue();
  // 保存或另一次撤销/重做在途时先等它落定：队列为空只说明“已发出”，而且
  // 两次撤销同时发出会共用同一个服务端计数。等待期间状态可能变化，解除后
  // 重新检查队列、归属与草稿代号；若又有人接上新的在途事务则继续等。
  while (state.canvasInFlight) {
    await state.canvasInFlight;
    if (!state.canvas || !state.canvasProject) return;
    if (draftEpoch !== state.canvasDraftEpoch) return;
    if (!canvasTargetIsCurrent(project, canvas)) return;
  }
  if (state.canvasQueue.length > 0) {
    announce("先处理未保存的编辑，再撤销。");
    return;
  }
  if (!canvasTargetIsCurrent(project, canvas)) return;
  if (draftEpoch !== state.canvasDraftEpoch) return;
  // 整个请求 + 手势等待 + 采用事务持有 canvasInFlight：后续点击/按键会先在
  // 上面排到自己之后，撤销与重做因此有序，不会并发请求或同时采用。
  const request = (async () => {
    try {
      const payload = await api(
        ROUTES.canvasAction(project.projectId, canvas.canvasId, verb),
        {
          method: "POST",
          body: {
            operation: mutation(
              newOperationId(),
              { action: verb, canvasId: canvas.canvasId },
              state.canvasCounter
            ),
          },
        }
      );
      if (!canvasTargetIsCurrent(project, canvas)) return;
      if (draftEpoch !== state.canvasDraftEpoch) return;
      // 撤销/重做应答同样可以落在一次拖动中间：手势直接改内存文档，移动命令
      // 要到 pointerup 才入队。此刻采用服务端文档会把进行中的位移改回撤销后
      // 的布局，pointerup 再按手势起点算位移，拖动就会丢失或与撤销叠加。等
      // 指针事务结束后再采用，让撤销后的文档 + 队列（含刚入队的移动命令）各
      // 自生效一次；等待期间归属或草稿代号可能变化，解除后必须重查。
      if (canvasGesture !== null) {
        await waitForCanvasGestureEnd();
        if (draftEpoch !== state.canvasDraftEpoch) return;
        if (!canvasTargetIsCurrent(project, canvas)) return;
      }
      failureNotes.clear(failure);
      adoptCanvasPayload(payload);
      setCanvasSaveState("saved");
      announce(verb === "undo" ? "已撤销一步。" : "已重做一步。");
    } catch (error) {
      if (handleSessionFailure(error)) return;
      if (!canvasTargetIsCurrent(project, canvas)) return;
      if (error.status === 409) {
        setCanvasSaveState("conflict");
      } else {
        failureNotes.show(failure, error, verb === "undo" ? "撤销" : "重做");
      }
    } finally {
      if (state.canvasInFlight === request) state.canvasInFlight = null;
    }
  })();
  state.canvasInFlight = request;
  return await request;
}

function canvasKeydown(event) {
  if (!state.canvas) return;
  const target = event.target;
  if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
  const step = event.shiftKey ? 10 : 1;
  const key = event.key;
  if (key === "ArrowLeft") {
    moveSelectionBy(-step, 0);
  } else if (key === "ArrowRight") {
    moveSelectionBy(step, 0);
  } else if (key === "ArrowUp") {
    moveSelectionBy(0, -step);
  } else if (key === "ArrowDown") {
    moveSelectionBy(0, step);
  } else if (key === "Delete" || key === "Backspace") {
    deleteSelection();
  } else if ((event.ctrlKey || event.metaKey) && key.toLowerCase() === "d") {
    duplicateSelection();
  } else if ((event.ctrlKey || event.metaKey) && key.toLowerCase() === "g") {
    groupSelection();
  } else if ((event.ctrlKey || event.metaKey) && key.toLowerCase() === "a") {
    const board = activeBoard();
    state.canvasSelection = board ? board.nodes.map((node) => node.id) : [];
    renderCanvas();
  } else if ((event.ctrlKey || event.metaKey) && key.toLowerCase() === "z") {
    canvasUndoRedo(event.shiftKey ? "redo" : "undo");
  } else if (key === "Escape") {
    state.canvasSelection = [];
    renderCanvas();
    return;
  } else if (key === "+" || key === "=") {
    setCanvasZoom(state.canvasView.scale * 1.1);
  } else if (key === "-") {
    setCanvasZoom(state.canvasView.scale / 1.1);
  } else {
    return;
  }
  event.preventDefault();
}

// -- selection operations -----------------------------------------------

function deleteSelection() {
  const board = activeBoard();
  if (!board || state.canvasSelection.length === 0) return;
  const nodeIds = [...state.canvasSelection];
  queueCanvasCommand({ kind: "node-delete", boardId: board.id, nodeIds });
  state.canvasSelection = [];
  renderCanvas();
}

function duplicateSelection() {
  const board = activeBoard();
  if (!board || state.canvasSelection.length === 0) return;
  queueCanvasCommand(
    { kind: "node-duplicate", boardId: board.id, nodeIds: [...state.canvasSelection] },
    { selectCreated: true }
  );
}

function groupSelection() {
  const board = activeBoard();
  if (!board || state.canvasSelection.length < 2) {
    announce("成组需要至少两个节点。");
    return;
  }
  queueCanvasCommand(
    { kind: "node-group", boardId: board.id, nodeIds: [...state.canvasSelection] },
    { selectCreated: true }
  );
}

function alignSelection(mode) {
  const board = activeBoard();
  if (!board || state.canvasSelection.length < 2) {
    announce("对齐需要至少两个节点。");
    return;
  }
  queueCanvasCommand({
    kind: "node-align",
    boardId: board.id,
    nodeIds: [...state.canvasSelection],
    mode,
  });
}

function layerSelection(action) {
  const board = activeBoard();
  const nodes = selectedNodes();
  if (!board || nodes.length !== 1) {
    announce("图层操作一次作用于一个节点。");
    return;
  }
  queueCanvasCommand({
    kind: "node-reorder",
    boardId: board.id,
    nodeId: nodes[0].id,
    action,
  });
}

// -- board and canvas lifecycle ------------------------------------------

// 列表只描述它发起时的画布事实。详情的先后、本地编辑序号与丢弃代号任一
// 在应答到达前变化，旧列表就不能重新载入当前画布：它既可能覆盖更新的
// 详情，也可能用“同 id”绕过草稿结算，清掉在途期间产生的编辑。
function canvasReadSnapshot() {
  return {
    detailSeq: PANEL_READ_SEQ.get("canvas-detail") || 0,
    editSerial: state.canvasEditSerial,
    draftEpoch: state.canvasDraftEpoch,
  };
}

function canvasViewMovedOn(snapshot) {
  return (
    canvasGesture !== null ||
    snapshot.detailSeq !== (PANEL_READ_SEQ.get("canvas-detail") || 0) ||
    snapshot.editSerial !== state.canvasEditSerial ||
    snapshot.draftEpoch !== state.canvasDraftEpoch
  );
}

async function loadCanvases({ reloadSelected = true } = {}) {
  const failure = failureNotes.begin(elements.canvasError, "loadCanvases");
  const project = state.canvasProject;
  if (!project) {
    // A reload before the panel finished opening has nothing to load. Say so
    // instead of returning silently, or the list stays empty with no reason
    // and a caller cannot tell "not ready" from "nothing there".
    setCanvasSaveState("idle", "画布尚未就绪：正在打开项目。");
    return;
  }
  // 列表与它启动的详情属于不同读取族：详情的开始不能让列表仍需使用的应答
  // 变成过期。
  const scope = readScope(project);
  const token = beginPanelRead("canvas-list", elements.canvasPanel, scope);
  const viewAtStart = canvasReadSnapshot();
  try {
    const payload = await api(ROUTES.canvases(project.projectId));
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    state.canvases = payload.canvases || [];
    elements.canvasSelect.textContent = "";
    for (const row of state.canvases) {
      const option = document.createElement("option");
      option.value = row.canvasId;
      option.textContent = `${row.name}（${row.boardCount} 画板）`;
      elements.canvasSelect.appendChild(option);
    }
    // 应答落地前已经出现了更新的详情或编辑：只更新列表本身，当前视图与
    // 它的草稿由那次更新的读取/编辑拥有。
    if (canvasViewMovedOn(viewAtStart)) {
      elements.canvasSelect.value = state.canvas ? state.canvas.canvasId : "";
      return;
    }
    if (state.canvases.length === 0) {
      state.canvas = null;
      state.canvasDocument = null;
      setCanvasSaveState("idle", "还没有画布：先新建一个。");
      renderCanvas();
      return;
    }
    const wanted = state.canvas ? state.canvas.canvasId : state.canvases[0].canvasId;
    // 新建应答已给出完整画布，列表更新不能再清空较新的选择或草稿。
    if (!reloadSelected && state.canvases.some((row) => row.canvasId === wanted)) {
      elements.canvasSelect.value = wanted;
      renderCanvas();
      fitCanvasView();
      await loadSnapshots();
      return;
    }
    await loadCanvas(
      state.canvases.some((row) => row.canvasId === wanted)
        ? wanted
        : state.canvases[0].canvasId
    );
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取画布列表");
  }
}

async function loadCanvas(canvasId) {
  const failure = failureNotes.begin(elements.canvasError, "loadCanvas");
  const project = state.canvasProject;
  if (!project) return;
  // 同一项目的不同画布由本族序号区分；项目归属仍由 live scope 校验。
  const scope = readScope(project);
  const token = beginPanelRead("canvas-detail", elements.canvasPanel, scope);
  // 同一画布的重载也要看清草稿：请求在途期间排入的编辑或失败的保存，
  // 比这次详情读取更新。
  const editSerialAtStart = state.canvasEditSerial;
  const draftEpochAtStart = state.canvasDraftEpoch;
  const gestureSerialAtStart = canvasGestureSerial;
  try {
    const payload = await api(
      ROUTES.canvas(project.projectId, canvasId)
    );
    if (!panelReadIsCurrent(token)) return;
    // 目标载入期间旧画布仍可编辑；那些命令属于旧画布，不能被目标的采用
    // 顺手清掉。先结算旧画布：可写时自动保存，仍失败就留在原画布，由
    // 维护者决定重试或丢弃。结算会跨 await，采用前必须重查读取代次。
    if (state.canvas && state.canvas.canvasId !== canvasId) {
      const settled = await settleCanvasDraft();
      if (state.sessionFailed) return;
      if (!panelReadIsCurrent(token)) return;
      if (!settled.ok) {
        announce("切换画布时仍有未保存编辑，已保留在原画布。");
        if (state.canvas) {
          elements.canvasSelect.value = state.canvas.canvasId;
        }
        return;
      }
    }
    // 同一画布的旧详情不能覆盖在它之后发生的事实：无论是新排入的命令、
    // 一次明确的丢弃，还是仍未保存成功的草稿，采纳都会清空队列并宣称
    // “已保存”。这些都留给本页当前状态，由草稿自己的保存入口收敛。
    if (
      state.canvas &&
      state.canvas.canvasId === canvasId &&
      (state.canvasEditSerial !== editSerialAtStart ||
        state.canvasDraftEpoch !== draftEpochAtStart ||
        canvasGesture !== null ||
        canvasGestureSerial !== gestureSerialAtStart ||
        canvasHasUnsavedEdits())
    ) {
      return;
    }
    state.canvas = payload.canvas;
    state.canvasCounter = payload.canvas.counter;
    state.canvasDocument = payload.document;
    state.canvasHistory = payload.history;
    state.canvasBoardId = (payload.document.boards || [])[0]?.id || null;
    state.canvasSelection = [];
    state.canvasQueue = [];
    clearCanvasTimers();
    failureNotes.clear(failure);
    elements.canvasSelect.value = canvasId;
    setCanvasSaveState("saved", "已保存（已载入服务端状态）");
    renderCanvas();
    fitCanvasView();
    renderContext(null);
    await loadSnapshots();
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取画布");
  }
}

async function loadProjectInstances() {
  const failure = failureNotes.begin(elements.canvasError, "loadProjectInstances");
  const project = state.canvasProject;
  if (!project) return;
  const scope = readScope(project);
  const token = beginPanelRead("project-instances", elements.canvasPanel, scope);
  try {
    const payload = await api(ROUTES.instances(project.projectId));
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    state.canvasInstances = new Map(
      (payload.instances || []).map((row) => [row.instanceId, row])
    );
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    state.canvasInstances = new Map();
    failureNotes.show(failure, error, "读取固定资产实例");
  }
}

async function openCanvas(project) {
  // 从 rail/总览重开同一项目的画布也会重新载入并清空队列；先走统一结算。
  if (
    state.canvasProject &&
    state.canvasProject.projectId === project.projectId &&
    canvasHasUnsavedEdits() &&
    !(await canvasEntryAllowed("重新载入画布"))
  ) {
    return false;
  }
  state.canvasProject = project;
  elements.canvasHeading.textContent = `画布 · ${project.name}`;
  elements.canvasScope.textContent =
    `项目：${project.name} · 目录：${project.canonicalPath}`;
  elements.canvasPanel.hidden = false;
  focusIntoPanel(elements.canvasHeading);
  // 打开流程等待实例读取时，新建画布可能已完成更新；旧流程不能再清掉新草稿。
  const token = beginPanelRead("canvas-list", elements.canvasPanel, readScope(project));
  await loadProjectInstances();
  if (state.canvasProject !== project) return false;
  if (panelReadIsCurrent(token)) await loadCanvases();
  if (state.canvasProject !== project) return false;
  announce("已打开画布。");
  return true;
}

async function createCanvas(event) {
  const failure = failureNotes.begin(elements.canvasError, "createCanvas");
  event.preventDefault();
  // 新画布会接管视图并清空队列；与 reload/select 一样，先结算当前草稿。
  // 用户拒绝丢弃时不创建，原画布与草稿都留在原位。
  if (!(await canvasEntryAllowed("新建画布"))) return;
  const project = state.canvasProject;
  if (!project) return;
  // 创建应答只接管发起时的画布视图。期间换了画布或画板、改了选择或产生
  // 了草稿时，它只能更新列表，不能替换维护者现在的视图。
  const viewAtStart = state.canvas ? state.canvas.canvasId : null;
  const boardAtStart = state.canvasBoardId;
  const draftEpochAtStart = state.canvasDraftEpoch;
  const selectionAtStart = [...state.canvasSelection];
  const name = elements.canvasName.value.trim() || "新画布";
  const template = {
    name,
    boards: [
      {
        id: "b_" + Math.random().toString(16).slice(2, 14),
        name: "画板 1",
        width: 1200,
        height: 800,
        nodes: [
          {
            id: "n_" + Math.random().toString(16).slice(2, 14),
            type: "text",
            children: [],
            props: { text: "标题" },
            layout: { x: 48, y: 48, width: 240, height: 40, z: 0 },
          },
        ],
        flowEdges: [],
      },
    ],
  };
  try {
    const payload = await api(
      ROUTES.projectAction(project.projectId, "canvases"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), { action: "canvases", name }),
          name,
          document: template,
        },
      }
    );
    if (!state.canvasProject || state.canvasProject.projectId !== project.projectId) {
      return;
    }
    elements.canvasName.value = "";
    // 同一画布可能已由打开流程载入，迟到的创建应答不能覆盖之后的交互。
    const alreadyShown =
      Boolean(state.canvas) &&
      state.canvas.canvasId === payload.result.canvas.canvasId;
    const viewUnchanged =
      (viewAtStart === null
        ? !state.canvas
        : Boolean(state.canvas) && state.canvas.canvasId === viewAtStart) &&
      state.canvasBoardId === boardAtStart &&
      state.canvasDraftEpoch === draftEpochAtStart &&
      sameNodeSelection(selectionAtStart, state.canvasSelection) &&
      state.canvasQueue.length === 0 &&
      !canvasHasUnsavedEdits();
    if (!alreadyShown && !viewUnchanged) {
      // 期间用户已经换到别处，可能还留着未确认的草稿：只更新列表。
      await loadCanvases({ reloadSelected: false });
      announce("已新建画布。");
      return;
    }
    // 创建结果接管当前画布时，作废此前已启动的详情读取。
    beginPanelRead("canvas-detail", elements.canvasPanel, readScope(project));
    if (!alreadyShown) {
      state.canvas = payload.result.canvas;
      state.canvasCounter = payload.result.canvas.counter;
      state.canvasDocument = payload.result.document;
      state.canvasHistory = payload.result.history;
      state.canvasBoardId = payload.result.document.boards[0].id;
      state.canvasSelection = [];
      state.canvasQueue = [];
      failureNotes.clear(failure);
      setCanvasSaveState("saved");
      renderContext(null);
    }
    await loadCanvases({ reloadSelected: false });
    announce("已新建画布。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!state.canvasProject || state.canvasProject.projectId !== project.projectId) {
      return;
    }
    failureNotes.show(failure, error, "新建画布");
  }
}

async function addBoard() {
  if (!state.canvas || !state.canvasProject) return;
  const projectId = state.canvasProject.projectId;
  const existing = (state.canvasDocument.boards || []).length;
  queueCanvasCommand({
    kind: "board-add",
    boardId: "b_" + Math.random().toString(16).slice(2, 14),
    name: `画板 ${existing + 1}`,
    width: 1200,
    height: 800,
  });
  await flushCanvasQueue();
  if (!state.canvasProject || state.canvasProject.projectId !== projectId) return;
  if (!state.canvasDocument) return;
  const boards = state.canvasDocument.boards || [];
  state.canvasBoardId = boards.length ? boards[boards.length - 1].id : null;
  renderCanvas();
  fitCanvasView();
}

function resizeBoard() {
  const board = activeBoard();
  if (!board || !state.canvas) return;
  const width = Number(elements.boardWidth.value);
  const height = Number(elements.boardHeight.value);
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    announce("画板尺寸必须是正数。");
    return;
  }
  queueCanvasCommand({ kind: "board-resize", boardId: board.id, width, height });
}

function canvasContentField(node) {
  const props = node.props || {};
  if (node.type === "text") return { label: "文本", field: "text", value: props.text || "" };
  if (node.type === "button") {
    return { label: "按钮文本", field: "label", value: props.label || "" };
  }
  if (node.type === "link") return { label: "链接文本", field: "label", value: props.label || "" };
  if (node.type === "image") {
    return { label: "图片来源", field: "source", value: props.source || "" };
  }
  if (node.type === "slot") return { label: "slot 名", field: "name", value: props.name || "" };
  return { label: "标签", field: "label", value: props.label || "" };
}

function applyNodeContent() {
  const nodes = selectedNodes();
  if (nodes.length !== 1) return;
  const node = nodes[0];
  const board = activeBoard();
  const content = canvasContentField(node);
  const value = elements.propContent.value;
  queueCanvasCommand({
    kind: "node-props",
    boardId: board.id,
    nodeId: node.id,
    props: { [content.field]: value },
  });
}

function applyNodeSpacing() {
  const nodes = selectedNodes();
  if (nodes.length !== 1) return;
  const node = nodes[0];
  const board = activeBoard();
  // R09: spacing lives on the container nodes; a leaf node has no children
  // to space, and the panel says so rather than silently doing nothing.
  if (!["stack", "grid", "container"].includes(node.type)) {
    announce("间距只适用于 stack / grid / container 节点。");
    return;
  }
  const props = {};
  const gap = elements.propGap.value.trim();
  const padding = elements.propPadding.value.trim();
  const direction = elements.propDirection.value;
  const align = elements.propAlign.value;
  const columns = elements.propColumns.value.trim();
  if (gap) props.gap = gap;
  if (padding) props.padding = padding;
  if (direction) props.direction = direction;
  if (align) props.align = align;
  if (columns) props.columns = Number(columns);
  if (Object.keys(props).length === 0) return;
  queueCanvasCommand({
    kind: "node-props",
    boardId: board.id,
    nodeId: node.id,
    props,
  });
}

function applyNodeToken() {
  const nodes = selectedNodes();
  if (nodes.length !== 1) return;
  const board = activeBoard();
  queueCanvasCommand({
    kind: "node-props",
    boardId: board.id,
    nodeId: nodes[0].id,
    props: { tokenRef: elements.propToken.value.trim() },
  });
}

function applyNodeGeometry() {
  const nodes = selectedNodes();
  if (nodes.length !== 1) return;
  const node = nodes[0];
  const board = activeBoard();
  const x = Number(elements.propX.value);
  const y = Number(elements.propY.value);
  const width = Number(elements.propWidth.value);
  const height = Number(elements.propHeight.value);
  if (
    ![x, y, width, height].every((value) => Number.isFinite(value)) ||
    width <= 0 ||
    height <= 0
  ) {
    announce("节点几何必须是正数。");
    return;
  }
  if (x !== node.layout.x || y !== node.layout.y) {
    queueCanvasCommand({
      kind: "node-move",
      boardId: board.id,
      nodeIds: [node.id],
      dx: x - node.layout.x,
      dy: y - node.layout.y,
    });
  }
  if (width !== node.layout.width || height !== node.layout.height) {
    queueCanvasCommand({
      kind: "node-resize",
      boardId: board.id,
      nodeId: node.id,
      layout: { x, y, width, height },
    });
  }
}

function applyInstanceParams() {
  const failure = failureNotes.begin(elements.canvasError, "applyInstanceParams");
  const nodes = selectedNodes();
  if (nodes.length !== 1 || nodes[0].type !== "instance") return;
  const board = activeBoard();
  let params;
  try {
    params = JSON.parse(elements.canvasInstanceParams.value || "{}");
  } catch (error) {
    failureNotes.show(failure, { message: error.message, code: "invalid-input" }, "解析实例参数");
    return;
  }
  failureNotes.clear(failure);
  queueCanvasCommand({
    kind: "instance-params",
    boardId: board.id,
    nodeId: nodes[0].id,
    params,
  });
}

async function upgradeInstance() {
  const failure = failureNotes.begin(elements.canvasError, "upgradeInstance");
  const nodes = selectedNodes();
  if (nodes.length !== 1 || nodes[0].type !== "instance") return;
  const project = state.canvasProject;
  if (!project) return;
  const instanceId = nodes[0].props.instanceId;
  // The upgrade writes the asset row, so read its counter now instead of
  // trusting one cached when the canvas opened (R04).
  await loadProjectInstances();
  if (state.canvasProject !== project) return;
  const row = state.canvasInstances.get(instanceId);
  if (!row) return;
  try {
    // Upgrade stays a reuse-owner operation: the canvas only names the
    // instance whose fixed revision should move.
    const payload = await api(
      ROUTES.assetAction(project.projectId, row.assetId, "upgrade"),
      {
        method: "POST",
        body: {
          operation: mutation(
            newOperationId(),
            {
              action: "upgrade",
              assetId: row.assetId,
              instanceIds: [instanceId],
            },
            row.assetCounter
          ),
          instanceIds: [instanceId],
        },
      }
    );
    if (state.canvasProject !== project) return;
    await loadProjectInstances();
    if (state.canvasProject !== project) return;
    renderCanvas();
    failureNotes.clear(failure);
    announce(`实例已升级（${payload.result.updatedInstanceIds.length} 个）。`);
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.canvasProject !== project) return;
    failureNotes.show(failure, error, "升级实例版本");
  }
}

async function forkCanvas() {
  const failure = failureNotes.begin(elements.canvasError, "forkCanvas");
  if (!state.canvas || !state.canvasProject) return;
  // 已知不可写的项目无法另存；不能先让维护者输入名称再撞服务端拒绝。
  // 列表快照可能落后于服务端授权：拒绝前先重读一次，避免误拒已恢复的
  // 写权限。
  if (!canvasProjectWritable()) await loadProjects();
  if (!state.canvas || !state.canvasProject) return;
  if (!canvasProjectWritable()) {
    failureNotes.show(failure, null, null, "项目当前不可写，无法把草稿另存为服务端画布；草稿仍在内存中，" +
      "可明确丢弃编辑后重新读取当前项目。");
    announce(elements.canvasError.textContent);
    return;
  }
  const project = state.canvasProject;
  const canvas = state.canvas;
  const name = await askText(
    "冲突草稿另存为新画布的名称",
    `${canvas.name} 分支`
  );
  if (name === null) return;
  // 请求携带的是“发出时”的文档快照；之后的本地编辑不在里面。
  const editSerialAtSend = state.canvasEditSerial;
  try {
    const payload = await api(
      ROUTES.canvasAction(project.projectId, canvas.canvasId, "fork"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "fork",
            canvasId: canvas.canvasId,
          }),
          name,
          document: state.canvasDocument,
        },
      }
    );
    if (!canvasTargetIsCurrent(project, canvas)) return;
    if (state.canvasEditSerial !== editSerialAtSend) {
      // 旧分支已在原项目真实完成；它只是发出时快照的落点。期间的新编辑
      // 仍属于当前画布：只更新列表并说明，不用旧快照接管视图、清队列或
      // 解除离页保护，也不自动重发 fork。
      await loadCanvases({ reloadSelected: false });
      if (state.canvasProject !== project) return;
      announce("已将草稿另存为新画布；期间新增的编辑仍保留在当前画布。");
      return;
    }
    state.canvas = payload.result.canvas;
    state.canvasCounter = payload.result.canvas.counter;
    state.canvasDocument = payload.result.document;
    state.canvasHistory = payload.result.history;
    state.canvasBoardId = payload.result.document.boards[0].id;
    state.canvasQueue = [];
    failureNotes.clear(failure);
    failureNotes.clear(failureNotes.begin(elements.canvasError, "flushCanvasQueue", project));
    failureNotes.clear(failureNotes.begin(elements.canvasError, "draft-leave", project));
    failureNotes.clear(failureNotes.begin(elements.listError, "draft-leave"));
    setCanvasSaveState("saved");
    await loadCanvases();
    // 另存让草稿有了落点；此前被阻塞的服务端当前项目要重新读取才能收敛。
    if (state.navigationBlocked) await loadProjects();
    announce("已把本页草稿另存为新画布。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!canvasTargetIsCurrent(project, canvas)) return;
    failureNotes.show(failure, error, "另存分支");
  }
}

async function showCanvasSnapshot() {
  const failure = failureNotes.begin(elements.canvasError, "showCanvasSnapshot");
  if (!state.canvas || !state.canvasProject) return;
  const project = state.canvasProject;
  const canvas = state.canvas;
  const boardId = state.canvasBoardId;
  // 预览按项目、画布、画板、面板代次与最新请求判定时效；它是独立读取族，
  // 不与其他画布读取互相作废。
  const token = beginPanelRead(
    "canvas-preview",
    elements.canvasPanel,
    readScope(project, `${canvas.canvasId}::${boardId || ""}`)
  );
  try {
    const payload = await api(
      `${ROUTES.canvas(project.projectId, canvas.canvasId)}/snapshot` +
        `?boardId=${encodeURIComponent(boardId || "")}`
    );
    if (!canvasPreviewIsCurrent(token, project, canvas)) return;
    failureNotes.clear(failure);
    elements.canvasSnapshotFrame.setAttribute("sandbox", "");
    elements.canvasSnapshotFrame.setAttribute("src", payload.previewUrl);
    elements.canvasSnapshotFrame.hidden = false;
    elements.canvasSnapshotNote.textContent =
      `${payload.note} 画板：${payload.boardName} · hash ${String(
        payload.contentHash
      ).slice(0, 19)}…`;
    announce("已生成静态布局快照。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!canvasPreviewIsCurrent(token, project, canvas)) return;
    failureNotes.show(failure, error, "生成快照");
  }
}

async function placeAssetOnCanvas(asset, point) {
  const project = state.canvasProject || state.assetsProject;
  if (!project || !asset) return;
  if (elements.canvasPanel.hidden && !(await openCanvas(project))) return;
  if (state.canvasProject !== project) return;
  const canvas = state.canvas;
  const board = activeBoard();
  if (!canvas || !board) {
    announce("先新建或载入一个画板。");
    return;
  }
  const failure = failureNotes.begin(elements.canvasError, "placeAssetOnCanvas");
  try {
    const created = await api(
      ROUTES.projectAction(project.projectId, "instances"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "instances",
            assetId: asset.assetId,
          }),
          assetId: asset.assetId,
        },
      }
    );
    // 实例创建属于项目，已经真实完成；但节点命令属于发起时的画布和画板。
    // 同一项目换了画布后不能把 X 的 boardId 命令排进 Y，也不声称实例写
    // 被回滚。
    if (!canvasTargetIsCurrent(project, canvas)) {
      announce("资产实例已创建；画布已切换，节点未加入当前画布。");
      return;
    }
    failureNotes.clear(failure);
    const instance = created.result;
    state.canvasInstances.set(instance.instanceId, instance);
    const node = {
      id: "n_" + Math.random().toString(16).slice(2, 14),
      type: "instance",
      children: [],
      props: { instanceId: instance.instanceId, params: {} },
      layout: {
        x: Math.round(point && point.x !== undefined ? point.x : 40),
        y: Math.round(point && point.y !== undefined ? point.y : 40),
        width: 200,
        height: 80,
        z: board.nodes.length,
      },
    };
    queueCanvasCommand(
      { kind: "node-add", boardId: board.id, node },
      { selectCreated: true }
    );
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!canvasTargetIsCurrent(project, canvas)) return;
    failureNotes.show(failure, error, "放入画布");
  }
}

// -- wiring --------------------------------------------------------------

elements.canvasCreateForm.addEventListener("submit", createCanvas);
async function requestCanvasSelection(canvasId) {
  if (!(await canvasEntryAllowed("切换画布"))) {
    elements.canvasSelect.value = state.canvas ? state.canvas.canvasId : "";
    return;
  }
  await loadCanvas(canvasId);
}

async function requestCanvasReload() {
  if (!(await canvasEntryAllowed("重新载入画布"))) return;
  await loadCanvases();
}

elements.canvasSelect.addEventListener("change", () =>
  requestCanvasSelection(elements.canvasSelect.value)
);
elements.canvasReload.addEventListener("click", () => requestCanvasReload());
elements.canvasBoardSelect.addEventListener("change", () => {
  state.canvasBoardId = elements.canvasBoardSelect.value;
  state.canvasSelection = [];
  renderCanvas();
});
elements.canvasBoardAdd.addEventListener("click", addBoard);
elements.canvasZoomIn.addEventListener("click", () =>
  setCanvasZoom(state.canvasView.scale * 1.2)
);
elements.canvasZoomOut.addEventListener("click", () =>
  setCanvasZoom(state.canvasView.scale / 1.2)
);
elements.canvasFit.addEventListener("click", fitCanvasView);
elements.canvasUndo.addEventListener("click", () => canvasUndoRedo("undo"));
elements.canvasRedo.addEventListener("click", () => canvasUndoRedo("redo"));
elements.canvasGroup.addEventListener("click", groupSelection);
elements.canvasDuplicate.addEventListener("click", duplicateSelection);
elements.canvasDelete.addEventListener("click", deleteSelection);
elements.canvasSnapshot.addEventListener("click", showCanvasSnapshot);
elements.canvasRetry.addEventListener("click", async () => {
  if (!sessionUsable()) return;
  const project = state.canvasProject;
  const canvas = state.canvas;
  const draftEpoch = state.canvasDraftEpoch;
  const epoch = panelEpoch(elements.canvasPanel);
  const retryIsCurrent = () =>
    sessionUsable() &&
    canvasTargetIsCurrent(project, canvas) &&
    draftEpoch === state.canvasDraftEpoch &&
    epoch === panelEpoch(elements.canvasPanel);
  if (!(await loadProjects({ isCurrent: retryIsCurrent, saveDraft: false })) || !retryIsCurrent()) return;
  await flushCanvasQueue();
  // 重试是“保存草稿”的既有入口；它确认后，此前被迫阻塞的列表事实通过
  // 同一个 owner 重新收敛。
  if (retryIsCurrent() && state.navigationBlocked && !canvasHasUnsavedEdits()) {
    if (await loadProjects() && elements.canvasPanel.hidden
        && !elements.workspaceHeader.hidden && document.activeElement === document.body) {
      elements.workspaceTitle.focus();
    }
  }
});
elements.canvasFork.addEventListener("click", forkCanvas);
elements.boardResize.addEventListener("click", resizeBoard);
elements.canvasInstanceApply.addEventListener("click", applyInstanceParams);
elements.canvasInstanceUpgrade.addEventListener("click", upgradeInstance);
elements.propX.addEventListener("change", applyNodeGeometry);
elements.propY.addEventListener("change", applyNodeGeometry);
elements.propWidth.addEventListener("change", applyNodeGeometry);
elements.propHeight.addEventListener("change", applyNodeGeometry);
elements.propContentApply.addEventListener("click", applyNodeContent);
elements.propTokenApply.addEventListener("click", applyNodeToken);
elements.propSpacingApply.addEventListener("click", applyNodeSpacing);
for (const button of document.querySelectorAll(".canvas-align")) {
  button.addEventListener("click", () => alignSelection(button.dataset.align));
}
for (const button of document.querySelectorAll(".canvas-layer")) {
  button.addEventListener("click", () => layerSelection(button.dataset.action));
}
elements.canvasViewport.addEventListener("pointerdown", beginCanvasGesture);
elements.canvasViewport.addEventListener("pointermove", updateCanvasGesture);
elements.canvasViewport.addEventListener("pointerup", endCanvasGesture);
elements.canvasViewport.addEventListener("pointercancel", endCanvasGesture);
// 指针捕获被动丢失（元素离场、浏览器取消）不会再有 pointerup：同样结束手势，
// 让采用前的等待有解除路径。
elements.canvasViewport.addEventListener("lostpointercapture", endCanvasGesture);
elements.canvasPanel.addEventListener("keydown", canvasKeydown);
elements.canvasViewport.addEventListener("wheel", (event) => {
  if (!event.ctrlKey) return;
  event.preventDefault();
  setCanvasZoom(state.canvasView.scale * (event.deltaY < 0 ? 1.1 : 1 / 1.1));
});
elements.canvasClose.addEventListener("click", async () => {
  if (canvasHasUnsavedEdits()) {
    // 确认后先尝试保存；保存仍失败时草稿随面板一起丢弃，文案必须说清楚。
    const leave = await askConfirm(
      "画布还有未确认的编辑：关闭会先尝试保存，仍失败则丢弃。确定关闭？"
    );
    if (!leave) return;
  }
  await flushCanvasQueue();
  // 等待期间会话可能已经进入终态：失效会话的清理不是用户确认丢弃，
  // 关闭链不能替它释放草稿，也不能把隐藏的认证表面重新显示出来。
  if (state.sessionFailed) return;
  failureNotes.dismiss(elements.canvasPanel);
  invalidatePanel(elements.canvasPanel);
  elements.canvasPanel.hidden = true;
  restorePanelTrigger();
  elements.canvasSnapshotFrame.hidden = true;
  elements.canvasSnapshotFrame.removeAttribute("src");
  // 这次确认后的关闭就是明确丢弃；草稿不能留成没有归属的隐藏队列。
  releaseCanvasDraft();
  clearContextDisplay();
  state.canvasProject = null;
  // 明确丢弃后重新取得服务端当前项目事实，旧的未收敛说明不能继续挂着。
  if (state.navigationBlocked) await loadProjects();
  announce("已关闭画布。");
});
elements.assetIntoCanvas.addEventListener("click", () =>
  placeAssetOnCanvas(state.selectedAsset)
);

// Row clicks are delegated for the same reason the list is written in one
// pass: 5000 rows must not mean 5000 listeners.
elements.assetItems.addEventListener("click", (event) => {
  const item = event.target.closest(".asset-item");
  if (item) selectAsset(item.dataset.assetId);
});

// Dropping an asset on the board creates the fixed-revision instance and
// adds the node as one gesture.
let assetDrag = null;
elements.assetItems.addEventListener("pointerdown", (event) => {
  const item = event.target.closest(".asset-item");
  if (!item) return;
  assetDrag = { assetId: item.dataset.assetId };
});
window.addEventListener("pointerup", async (event) => {
  if (!assetDrag) return;
  const drag = assetDrag;
  assetDrag = null;
  const viewport = elements.canvasViewport;
  if (!viewport || elements.canvasPanel.hidden) return;
  const box = viewport.getBoundingClientRect();
  if (
    event.clientX < box.left ||
    event.clientX > box.right ||
    event.clientY < box.top ||
    event.clientY > box.bottom
  ) {
    return;
  }
  const stage = elements.canvasStage.getBoundingClientRect();
  const point = {
    x: (event.clientX - stage.left) / state.canvasView.scale - 100,
    y: (event.clientY - stage.top) / state.canvasView.scale - 40,
  };
  const asset =
    (state.assets || []).find((row) => row.assetId === drag.assetId) ||
    state.selectedAsset;
  await placeAssetOnCanvas(asset, point);
});

// -- orchestration: flows, schemes, snapshots, context (WB-08) ----------



function flowEndpointOptions(select, board) {
  // Rebuilding both dropdowns on every render means a drag recreates 200 options
  // per select per pointer event, and painting those visible form controls is
  // what delays the next input. The node set only changes on a structural edit,
  // so an unchanged list is left alone.
  const previous = select.value;
  const wanted = board.nodes.map((node) => ({
    value: node.id,
    label: `${canvasNodeLabel(node)} (${node.id})`,
  }));
  for (const other of state.canvasDocument.boards) {
    if (other.id === board.id) continue;
    wanted.push({ value: other.id, label: `画板：${other.name}` });
  }
  const current = Array.from(select.options);
  const unchanged =
    current.length === wanted.length &&
    current.every(
      (option, index) =>
        option.value === wanted[index].value &&
        option.textContent === wanted[index].label
    );
  if (!unchanged) {
    select.textContent = "";
    for (const row of wanted) {
      const option = document.createElement("option");
      option.value = row.value;
      option.textContent = row.label;
      select.appendChild(option);
    }
  }
  if (previous) select.value = previous;
}

function renderFlows() {
  const board = activeBoard();
  if (!board) return;
  flowEndpointOptions(elements.flowFrom, board);
  flowEndpointOptions(elements.flowTo, board);
  elements.flowList.textContent = "";
  if (board.flowEdges.length === 0) {
    const item = document.createElement("li");
    item.textContent = "当前画板还没有流程边。";
    elements.flowList.appendChild(item);
    return;
  }
  for (const edge of board.flowEdges) {
    const item = document.createElement("li");
    const text = document.createElement("span");
    text.textContent =
      `${edge.from} → ${edge.to} · ${edge.kind}` +
      (edge.label ? ` · ${edge.label}` : "");
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "secondary";
    remove.textContent = "删除";
    remove.dataset.edgeId = edge.id;
    remove.addEventListener("click", () => deleteFlowEdge(edge.id));
    item.appendChild(text);
    item.appendChild(remove);
    elements.flowList.appendChild(item);
  }
}

function addFlowEdge() {
  const board = activeBoard();
  if (!board || !state.canvas) return;
  if (!elements.flowFrom.value || !elements.flowTo.value) {
    announce("流程边需要起点与终点。");
    return;
  }
  queueCanvasCommand({
    kind: "flow-edge-add",
    boardId: board.id,
    edge: {
      id: `f_${Math.random().toString(16).slice(2, 14)}`,
      from: elements.flowFrom.value,
      to: elements.flowTo.value,
      kind: elements.flowKind.value,
      label: elements.flowLabel.value.trim(),
    },
  });
  elements.flowLabel.value = "";
}

function deleteFlowEdge(edgeId) {
  const board = activeBoard();
  if (!board || !state.canvas) return;
  queueCanvasCommand({ kind: "flow-edge-delete", boardId: board.id, edgeId });
}

function renderScheme() {
  const board = activeBoard();
  if (!board) return;
  const scheme = board.scheme;
  elements.schemeWidth.value = scheme ? scheme.viewport.width : board.width;
  elements.schemeHeight.value = scheme ? scheme.viewport.height : board.height;
  elements.schemeDevice.value = scheme ? scheme.viewport.device || "" : "";
  elements.schemeRules.value = scheme ? (scheme.rules || []).join("\n") : "";
  elements.schemeRegions.value = scheme
    ? (scheme.replaceableRegions || []).join(", ")
    : "";
  elements.schemeAcceptance.value = scheme ? scheme.acceptance || "" : "";
  elements.schemeNote.textContent = scheme
    ? scheme.derivedFrom && scheme.derivedFrom.boardId
      ? `派生自画板 ${scheme.derivedFrom.boardId}${
          scheme.derivedFrom.snapshotId ? `（基线快照 ${scheme.derivedFrom.snapshotId.slice(0, 8)}）` : ""
        }；约束只描述方案，不授予批准。`
      : "已声明方案约束。"
    : "当前画板还没有方案约束。";
}

function saveScheme() {
  const board = activeBoard();
  if (!board || !state.canvas) return;
  const rules = elements.schemeRules.value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  const regions = elements.schemeRegions.value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  queueCanvasCommand({
    kind: "board-scheme",
    boardId: board.id,
    scheme: {
      viewport: {
        width: Number(elements.schemeWidth.value),
        height: Number(elements.schemeHeight.value),
        device: elements.schemeDevice.value.trim(),
      },
      rules,
      replaceableRegions: regions,
      acceptance: elements.schemeAcceptance.value.trim(),
    },
  });
}

async function deriveScheme() {
  const board = activeBoard();
  if (!board || !state.canvas || !state.canvasProject) return;
  const project = state.canvasProject;
  const canvas = state.canvas;
  const name = await askText("派生方案名称", `${board.name} 方案 B`);
  if (name === null) return;
  if (!canvasTargetIsCurrent(project, canvas)) return;
  queueCanvasCommand({
    kind: "scheme-derive",
    boardId: board.id,
    newBoardId: `b_${Math.random().toString(16).slice(2, 14)}`,
    name,
  });
  await flushCanvasQueue();
  if (!canvasTargetIsCurrent(project, canvas) || !state.canvasDocument) return;
  const boards = state.canvasDocument.boards;
  state.canvasBoardId = boards[boards.length - 1].id;
  renderCanvas();
}

// -- fixed snapshots and comparison -------------------------------------

async function loadSnapshots() {
  const failure = failureNotes.begin(elements.canvasError, "loadSnapshots");
  if (!state.canvas || !state.canvasProject) return;
  const project = state.canvasProject;
  const canvas = state.canvas;
  const scope = readScope(project, canvas.canvasId);
  const token = beginPanelRead("snapshots", elements.canvasPanel, scope);
  try {
    const payload = await api(
      ROUTES.canvas(project.projectId, canvas.canvasId) + "/snapshots"
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    state.snapshots = payload.snapshots || [];
    elements.snapshotList.textContent = "";
    if (state.snapshots.length === 0) {
      const item = document.createElement("li");
      item.textContent = "还没有固定快照。";
      elements.snapshotList.appendChild(item);
    }
    for (const row of state.snapshots) {
      const item = document.createElement("li");
      item.textContent =
        `${row.boardName} · counter ${row.counter} · ${row.nodeCount} 节点 · ` +
        `${String(row.contentHash).slice(0, 19)}…` +
        (row.note ? ` · ${row.note}` : "");
      elements.snapshotList.appendChild(item);
    }
    for (const select of [elements.compareLeft, elements.compareRight]) {
      const previous = select.value;
      select.textContent = "";
      for (const row of state.snapshots) {
        const option = document.createElement("option");
        option.value = row.snapshotId;
        option.textContent = `${row.boardName} · ${String(row.contentHash).slice(0, 12)}…`;
        select.appendChild(option);
      }
      if (previous && state.snapshots.some((row) => row.snapshotId === previous)) {
        select.value = previous;
      }
    }
    if (state.snapshots.length >= 2 && elements.compareRight.value === elements.compareLeft.value) {
      elements.compareRight.value = state.snapshots[0].snapshotId;
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取固定快照");
  }
}

async function createSnapshot() {
  const failure = failureNotes.begin(elements.canvasError, "createSnapshot");
  if (!state.canvas || !state.canvasProject) return;
  // 快照取服务端已确认的画布。先让排队的编辑落地，才让快照覆盖维护者
  // 在屏幕上看到的画布；仍无法保存时不拍一张缺了编辑的快照。
  if (state.canvasInFlight) await state.canvasInFlight;
  if (state.canvasQueue.length > 0) await flushCanvasQueue();
  const project = state.canvasProject;
  const canvas = state.canvas;
  if (!project || !canvas) return;
  if (canvasHasUnsavedEdits()) {
    failureNotes.show(failure, null, null, "画布编辑尚未保存，固定快照会漏掉这些编辑；请先重试保存或另存分支。");
    announce(elements.canvasError.textContent);
    return;
  }
  try {
    const payload = await api(
      ROUTES.canvasAction(project.projectId, canvas.canvasId, "snapshots"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "snapshots",
            canvasId: canvas.canvasId,
          }),
          boardId: state.canvasBoardId,
        },
      }
    );
    if (!canvasTargetIsCurrent(project, canvas)) return;
    failureNotes.clear(failure);
    await loadSnapshots();
    announce(`已固定快照（counter ${payload.result.counter}）。`);
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!canvasTargetIsCurrent(project, canvas)) return;
    failureNotes.show(failure, error, "固定快照");
  }
}

async function runComparison() {
  const failure = failureNotes.begin(elements.canvasError, "runComparison");
  if (!state.canvas || !state.canvasProject) return;
  const project = state.canvasProject;
  const canvas = state.canvas;
  const left = elements.compareLeft.value;
  const right = elements.compareRight.value;
  if (!left || !right) {
    announce("先固定两份快照再比较。");
    return;
  }
  try {
    const payload = await api(
      ROUTES.canvasAction(project.projectId, canvas.canvasId, "compare"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "compare",
            canvasId: canvas.canvasId,
          }),
          left,
          right,
        },
      }
    );
    if (!canvasTargetIsCurrent(project, canvas)) return;
    failureNotes.clear(failure);
    const result = payload.result;
    elements.compareGrid.hidden = false;
    elements.compareLeftCaption.textContent =
      `左：${result.left.boardName} · counter ${result.left.counter} · ${result.left.nodeCount} 节点`;
    elements.compareRightCaption.textContent =
      `右：${result.right.boardName} · counter ${result.right.counter} · ${result.right.nodeCount} 节点`;
    elements.compareLeftFrame.setAttribute("src", result.left.previewUrl);
    elements.compareRightFrame.setAttribute("src", result.right.previewUrl);
    const counts = result.differences.nodeTypes
      .map((row) => `${row.type} ${row.left}→${row.right}`)
      .join("、");
    elements.compareNote.textContent =
      `${result.note}节点数 ${result.differences.nodeCount.left}→` +
      `${result.differences.nodeCount.right}；类型差异：${counts || "无"}；` +
      `${result.differences.sameContent ? "两份快照内容相同。" : "两份快照内容不同。"}`;
    announce("已并排比较两份固定快照。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!canvasTargetIsCurrent(project, canvas)) return;
    failureNotes.show(failure, error, "比较快照");
  }
}

// -- context selection ---------------------------------------------------

function clearContextDisplay() {
  elements.contextState.textContent = "还没有上下文选择。";
  elements.contextContent.textContent = "";
  elements.contextExclusions.textContent = "";
  elements.contextStale.hidden = true;
}

function renderContext(selection) {
  state.context = selection;
  // 选择属于建立它的画布。在这里打上项目标记，另一个项目的任务面板才
  // 不会显示或提交它。
  state.contextProjectId = selection && state.canvasProject
    ? state.canvasProject.projectId
    : null;
  if (!selection) {
    clearContextDisplay();
    return;
  }
  elements.contextState.textContent =
    `选择 ${selection.selectionId} · ${selection.state === "confirmed" ? "已确认" : "草稿"} · ` +
    `digest ${String(selection.digest).slice(0, 19)}…` +
    (selection.confirmed && selection.state === "confirmed"
      ? ` · 确认于 ${selection.confirmed.at}`
      : "");
  elements.contextStale.hidden = !selection.staleConfirmation;
  if (!elements.workPanel.hidden) renderWorkContextNote();
  elements.contextContent.textContent = "";
  const rows = [
    `节点 ${selection.totals.nodeCount} 个（${selection.totals.nodeBytes} 字节）`,
    `资产修订 ${selection.totals.revisionCount} 个（${selection.totals.revisionBytes} 字节）`,
    `文件 ${selection.totals.fileCount} 个（${selection.totals.fileBytes} 字节）`,
    `合计 ${selection.totals.bytes} 字节`,
    ...selection.nodes.map((node) => `节点：${node.type} ${node.nodeId}`),
    ...selection.revisions.map(
      (row) => `修订：${row.assetName} 第 ${row.revisionNumber} 次 · ${row.reason}`
    ),
    ...selection.files.map((row) => `文件：${row.path} · ${row.size} 字节`),
  ];
  for (const text of rows) {
    const item = document.createElement("li");
    item.textContent = text;
    elements.contextContent.appendChild(item);
  }
  elements.contextExclusions.textContent = "";
  for (const row of selection.exclusions) {
    const item = document.createElement("li");
    item.textContent = `排除：${row.kind}（${row.count}）· ${row.reason}`;
    elements.contextExclusions.appendChild(item);
  }
}

async function buildContext() {
  const failure = failureNotes.begin(elements.contextError, "buildContext");
  if (!state.canvas || !state.canvasProject) return;
  const project = state.canvasProject;
  const canvas = state.canvas;
  const board = activeBoard();
  if (!board) return;
  const boardId = board.id;
  const nodeIds = [...state.canvasSelection];
  const files = elements.contextFiles.value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  // 结果属于发出时的画布、画板、选中对象与面板代次；任何一项变了，这份
  // 旧应答都不再描述维护者现在要操作的东西。
  const token = beginPanelRead(
    "canvas-context",
    elements.canvasPanel,
    readScope(project, canvas.canvasId)
  );
  try {
    const payload = await api(
      ROUTES.canvasAction(project.projectId, canvas.canvasId, "contexts"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "contexts",
            canvasId: canvas.canvasId,
          }),
          selectionId: state.context ? state.context.selectionId : undefined,
          boardId,
          nodeIds,
          filePaths: files,
        },
      }
    );
    if (!canvasContextIsCurrent(token, project, canvas, boardId, nodeIds)) {
      return;
    }
    failureNotes.clear(failure);
    renderContext(payload.result);
    announce("已更新上下文选择。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!canvasContextIsCurrent(token, project, canvas, boardId, nodeIds)) {
      return;
    }
    failureNotes.show(failure, error, "建立上下文");
  }
}

async function confirmContext() {
  const failure = failureNotes.begin(elements.contextError, "confirmContext");
  if (!state.canvas || !state.canvasProject || !state.context) {
    announce("先建立一个上下文选择。");
    return;
  }
  const project = state.canvasProject;
  const canvas = state.canvas;
  const selectionId = state.context.selectionId;
  const digest = state.context.digest;
  const token = beginPanelRead(
    "canvas-context",
    elements.canvasPanel,
    readScope(project, canvas.canvasId)
  );
  try {
    const payload = await api(
      ROUTES.canvasAction(project.projectId, canvas.canvasId, "confirm"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "confirm",
            canvasId: canvas.canvasId,
          }),
          selectionId,
          digest,
        },
      }
    );
    if (!canvasConfirmIsCurrent(token, project, canvas, selectionId, digest)) {
      return;
    }
    failureNotes.clear(failure);
    renderContext(payload.result);
    announce("已确认发送范围。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!canvasConfirmIsCurrent(token, project, canvas, selectionId, digest)) {
      return;
    }
    failureNotes.show(failure, error, "确认发送范围");
  }
}

elements.flowAdd.addEventListener("click", addFlowEdge);
elements.schemeSave.addEventListener("click", saveScheme);
elements.schemeDerive.addEventListener("click", deriveScheme);
elements.snapshotCreate.addEventListener("click", createSnapshot);
elements.compareRun.addEventListener("click", runComparison);
elements.contextBuild.addEventListener("click", buildContext);
elements.contextConfirm.addEventListener("click", confirmContext);

// -- 智能体 work requests: consent, leases, results (WB-10) --------------

const WORK_STATE_LABELS = {
  "awaiting-consent": "等待确认发送范围",
  "waiting-for-agent": "等待智能体接手",
  running: "执行中（服务端租约）",
  "proposal-ready": "已收到结果提案",
  applied: "提案已应用（未验证）",
  failed: "智能体报告失败",
  interrupted: "中断（租约过期或服务重启）",
  "cancel-requested": "已请求取消（等待宿主确认）",
  cancelled: "已取消（宿主确认）",
  rejected: "已拒绝结果",
};

function workStateLabel(state) {
  return WORK_STATE_LABELS[state] || state;
}



function selectedWorkRequest() {
  return (state.workRequests || []).find(
    (row) => row.requestId === state.workSelectedId
  );
}

async function openWork(project) {
  state.workProject = project;
  elements.workHeading.textContent = `智能体任务 · ${project.name}`;
  elements.workScope.textContent =
    `项目：${project.name} · 目录：${project.canonicalPath}`;
  elements.workPanel.hidden = false;
  focusIntoPanel(elements.workHeading);
  renderWorkContextNote();
  await loadWorkRequests();
  if (state.workProject !== project) return;
  announce("已打开智能体任务。");
}

function renderWorkContextNote() {
  const context = state.context;
  const project = state.workProject;
  // 上下文选择点名了建立它的项目和画布。到了另一个项目，它就不是“当前
  // 上下文”，也永远不会被发送过去。
  if (!context || !project || state.contextProjectId !== project.projectId) {
    elements.workContextNote.textContent =
      "还没有上下文选择：先在画布面板用当前选择建立并确认上下文，任务才有发送范围。";
    return;
  }
  elements.workContextNote.textContent =
    `当前上下文 ${context.selectionId} · ${context.state === "confirmed" ? "已确认" : "未确认"}` +
    ` · 节点 ${context.totals.nodeCount} · 修订 ${context.totals.revisionCount}` +
    ` · 文件 ${context.totals.fileCount} · 合计 ${context.totals.bytes} 字节`;
}

async function loadWorkRequests() {
  const failure = failureNotes.begin(elements.workError, "loadWorkRequests");
  const project = state.workProject;
  if (!project) return;
  const scope = readScope(project);
  const token = beginPanelRead("work-list", elements.workPanel, scope);
  try {
    const payload = await api(ROUTES.requests(project.projectId));
    if (!panelReadIsCurrent(token)) return;
    state.workRequests = payload.requests || [];
    failureNotes.clear(failure);
    renderWorkList();
    if (state.workSelectedId) {
      const still = selectedWorkRequest();
      if (still) {
        await selectWorkRequest(still.requestId);
      } else {
        state.workSelectedId = null;
        renderWorkDetail(null);
      }
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取任务");
  }
}

function renderWorkList() {
  elements.workList.textContent = "";
  if ((state.workRequests || []).length === 0) {
    const item = document.createElement("li");
    item.textContent = "该项目还没有任务请求。";
    elements.workList.appendChild(item);
    return;
  }
  for (const row of state.workRequests) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    button.dataset.requestId = row.requestId;
    button.textContent = `${row.title} · ${workStateLabel(row.state)} · ${row.targetStack}`;
    button.addEventListener("click", () => selectWorkRequest(row.requestId));
    item.appendChild(button);
    elements.workList.appendChild(item);
  }
}

function renderWorkDetail(request) {
  elements.workDetail.hidden = request === null;
  if (!request) return;
  elements.workDetailHeading.textContent = request.title;
  elements.workDetailState.textContent =
    workStateLabel(request.state) + (request.applied ? " · 已应用" : "") +
    (request.verified ? " · 已验证" : " · 未验证");
  elements.workDetailCapability.textContent = request.capabilityId
    ? `${request.capabilityId}（凭证本体保存在本机受保护记录中，界面不显示）`
    : "尚未生成";
  elements.workDetailContext.textContent =
    `${request.contextSelectionId} · digest ${String(request.contextDigest).slice(0, 19)}…` +
    (request.contextStillConfirmed ? " · 仍为已确认" : " · 已失效，需重新确认");
  elements.workDetailExpiry.textContent = request.expiresAt
    ? formatLocalTime(request.expiresAt)
    : "不过期";
  elements.workDetailPlan.textContent =
    `复用 ${request.plan.reuse.length} · 适配 ${request.plan.adapt.length} · 新增 ${request.plan.new.length}` +
    ` · 允许动作：${request.allowedActions.join("、")}`;
  elements.workHandoff.textContent = request.handoffCommand || "（尚未确认发送范围）";
  elements.workHandoffNote.textContent = request.handoffCommand
    ? "接手命令只包含项目路径与请求 ID；凭证由 slash 入口从本机受保护记录读取，不经过命令行或网页。"
    : "确认发送范围后才会生成接手命令。";

  elements.workAttempt.textContent = request.attempt
    ? `最近一次 attempt #${request.attempt.sequence} · ${request.attempt.state} · ` +
      `租约到期 ${formatLocalTime(request.attempt.leaseExpiresAt)} · ` +
      `进度 ${JSON.stringify(request.attempt.progress || {})}`
    : "还没有智能体接手：状态保持 等待接手，界面不推测进度。";
  elements.workAttempts.textContent = "";
  for (const attempt of request.attempts || []) {
    const item = document.createElement("li");
    item.textContent =
      `attempt #${attempt.sequence} · ${attempt.state} · 结果 ${attempt.resultDigest ? String(attempt.resultDigest).slice(0, 19) + "…" : "无"}` +
      (attempt.proposalId ? ` · 提案 ${attempt.proposalId}` : "");
    elements.workAttempts.appendChild(item);
  }

  elements.workResult.textContent = request.attempt && request.attempt.result
    ? `${request.attempt.result.summary} · 目标栈 ${request.attempt.result.targetStack} · ` +
      `依赖变更 ${request.attempt.result.dependencies.length} · ` +
      `入口 ${JSON.stringify(request.attempt.result.entrypoints)}`
    : "还没有结果。";
  elements.workResultList.textContent = "";
  const result = request.attempt ? request.attempt.result : null;
  if (result) {
    const rows = [
      `源码变更 ${result.changes.length} 个文件（经变更提案写回，需维护者批准）`,
      ...result.changes.map((change) => `变更：${change.operation} ${change.path}`),
      ...result.dependencies.map(
        (dependency) => `依赖：${dependency.name || dependency.path || JSON.stringify(dependency)}`
      ),
      ...result.artifacts.map((artifact) => `产物：${artifact.path} · ${artifact.hash || "无 hash"}`),
      result.runReceipt
        ? `运行回执：${result.runReceipt.command || ""}（退出码 ${result.runReceipt.exitCode}）`
        : "运行回执：无",
    ];
    for (const text of rows) {
      const item = document.createElement("li");
      item.textContent = text;
      elements.workResultList.appendChild(item);
    }
  }
}

async function selectWorkRequest(requestId) {
  const failure = failureNotes.begin(elements.workError, "selectWorkRequest");
  const project = state.workProject;
  if (!project) return;
  state.workSelectedId = requestId;
  const scope = readScope(project, requestId);
  const token = beginPanelRead("work-detail", elements.workPanel, scope);
  try {
    const payload = await api(
      ROUTES.requestDetail(project.projectId, requestId)
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    renderWorkDetail(payload.request);
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取任务详情");
  }
}

function linesOf(element) {
  return element.value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

async function createWorkRequest() {
  const failure = failureNotes.begin(elements.workError, "createWorkRequest");
  const project = state.workProject;
  const context = state.context;
  if (!project) return;
  if (!context || state.contextProjectId !== project.projectId) {
    failureNotes.show(failure,
      { code: "missing-dependency", message: "还没有上下文选择。" },
      "建立任务"
    );
    return;
  }
  const title = elements.workTitle.value.trim();
  const goal = elements.workGoal.value.trim();
  if (!title || !goal) {
    announce("任务需要标题与目标。");
    return;
  }
  const actions = [...document.querySelectorAll(".work-action:checked")].map(
    (input) => input.value
  );
  const required = elements.workRequired.value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  try {
    const payload = await api(
      ROUTES.projectAction(project.projectId, "requests"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), { action: "requests", title }),
          title,
          goal,
          targetStack: elements.workStack.value,
          contextSelectionId: context.selectionId,
          expiresInSeconds: Number(elements.workExpiry.value) || 86400,
          plan: {
            reuse: linesOf(elements.workReuse),
            adapt: linesOf(elements.workAdapt),
            new: linesOf(elements.workNew),
          },
          allowedActions: actions,
          resultSchema: { required },
        },
      }
    );
    if (state.workProject !== project) return;
    failureNotes.clear(failure);
    state.workSelectedId = payload.result.requestId;
    await loadWorkRequests();
    announce("已建立任务请求，等待确认发送范围。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.workProject !== project) return;
    failureNotes.show(failure, error, "建立任务");
  }
}

async function workVerb(verb, body) {
  const failure = failureNotes.begin(elements.workError, `work-${verb}`);
  const project = state.workProject;
  const request = selectedWorkRequest();
  if (!project || !request) return;
  const requestId = request.requestId;
  try {
    // Every work write compares a counter (T-127). An agent may have written
    // since the list was rendered, so read the current row before acting
    // instead of sending a counter that is already stale.
    let current = request;
    try {
      const detail = await api(
        ROUTES.requestDetail(project.projectId, requestId)
      );
      if (state.workProject !== project || state.workSelectedId !== requestId) {
        return null;
      }
      if (detail && detail.request) current = detail.request;
    } catch (error) {
      if (handleSessionFailure(error)) return null;
      if (state.workProject !== project || state.workSelectedId !== requestId) {
        return null;
      }
      // Fall back to the rendered counter; the server still refuses a stale one.
    }
    const payload = await api(
      ROUTES.requestAction(project.projectId, requestId, verb),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: verb,
            requestId,
          }, current.counter),
          ...(body || {}),
        },
      }
    );
    if (state.workProject !== project || state.workSelectedId !== requestId) {
      return payload;
    }
    failureNotes.clear(failure);
    await loadWorkRequests();
    announce(`已提交 ${verb}。`);
    return payload;
  } catch (error) {
    if (handleSessionFailure(error)) return null;
    if (state.workProject !== project || state.workSelectedId !== requestId) {
      return null;
    }
    failureNotes.show(failure, error, `提交 ${verb}`);
    return null;
  }
}

function consentWork() {
  const request = selectedWorkRequest();
  if (!request) return;
  return workVerb("consent", { digest: request.contextDigest });
}

function cancelWork() {
  return workVerb("cancel");
}

function confirmCancelled() {
  return workVerb("confirm-cancelled");
}

function retryWork() {
  return workVerb("retry");
}

function rejectWork() {
  return workVerb("reject");
}

async function copyHandoff() {
  const request = selectedWorkRequest();
  if (!request || !request.handoffCommand) return;
  try {
    await navigator.clipboard.writeText(request.handoffCommand);
    announce("已复制接手命令。");
  } catch (error) {
    // Clipboard access can be denied; the command stays visible on screen.
    elements.workHandoff.focus();
    announce("无法访问剪贴板，请手动复制屏幕上的命令。");
  }
}

elements.workCreate.addEventListener("click", createWorkRequest);
elements.workReload.addEventListener("click", () => loadWorkRequests());
elements.workConsent.addEventListener("click", consentWork);
elements.workCancel.addEventListener("click", cancelWork);
elements.workConfirmCancel.addEventListener("click", confirmCancelled);
elements.workRetry.addEventListener("click", retryWork);
elements.workReject.addEventListener("click", rejectWork);
elements.workCopyHandoff.addEventListener("click", copyHandoff);
elements.workClose.addEventListener("click", () => {
  failureNotes.dismiss(elements.workPanel);
  invalidatePanel(elements.workPanel);
  elements.workPanel.hidden = true;
  restorePanelTrigger();
  state.workProject = null;
  state.workSelectedId = null;
  renderWorkDetail(null);
  announce("已关闭智能体任务面板。");
});

// -- original owner facts, confirmations, backflow (WB-11) --------------



async function openOwner(project) {
  state.ownerProject = project;
  elements.ownerHeading.textContent = `原负责方 验证 · ${project.name}`;
  elements.ownerScope.textContent =
    `项目：${project.name} · 目录：${project.canonicalPath}`;
  // 面板在读取返回前已经可见；旧项目的运行、判据和确认记录必须先离场。
  elements.ownerRun.textContent = "";
  elements.ownerRunNote.textContent = "";
  elements.ownerCriteria.textContent = "";
  elements.ownerEvidence.textContent = "";
  elements.ownerFindings.textContent = "";
  elements.ownerConfirmations.textContent = "";
  elements.ownerPanel.hidden = false;
  focusIntoPanel(elements.ownerHeading);
  await loadOwnerRuns();
  if (state.ownerProject !== project) return;
  await loadOwnerConfirmations();
  if (state.ownerProject !== project) return;
  announce("已打开原负责方 验证。");
}

async function loadOwnerRuns() {
  const failure = failureNotes.begin(elements.ownerError, "loadOwnerRuns");
  const project = state.ownerProject;
  if (!project) return;
  const scope = readScope(project);
  const token = beginPanelRead("owner-runs", elements.ownerPanel, scope);
  try {
    const payload = await api(`${ROUTES.project(project.projectId)}/runs`);
    if (!panelReadIsCurrent(token)) return;
    state.ownerRuns = payload.runs || [];
    elements.ownerRun.textContent = "";
    for (const row of state.ownerRuns) {
      const option = document.createElement("option");
      option.value = row.runId;
      option.textContent =
        `${row.runId}` +
        (row.state === "unknown"
          ? `（无法读取：${row.reason || ""}）`
          : ` · ${row.owner} · 判据 ${row.criteria}`);
      option.disabled = row.state === "unknown";
      elements.ownerRun.appendChild(option);
    }
    failureNotes.clear(failure);
    const readable = state.ownerRuns.find((row) => row.state !== "unknown");
    if (readable) {
      elements.ownerRun.value = readable.runId;
      await loadOwnerRun(readable.runId);
    } else {
      elements.ownerRunNote.textContent =
        state.ownerRuns.length === 0
          ? "项目内还没有 负责方投影。"
          : "投影不可读：请检查负责方是否发布了有效投影。";
      elements.ownerCriteria.textContent = "";
      elements.ownerEvidence.textContent = "";
      elements.ownerFindings.textContent = "";
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取 负责方运行");
  }
}

async function loadOwnerRun(runId) {
  const failure = failureNotes.begin(elements.ownerError, "loadOwnerRun");
  const project = state.ownerProject;
  if (!project) return;
  const scope = readScope(project, runId);
  const token = beginPanelRead("owner-run", elements.ownerPanel, scope);
  try {
    const payload = await api(
      `${ROUTES.project(project.projectId)}/runs/${encodeURIComponent(runId)}`
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    renderOwnerRun(payload);
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    elements.ownerCriteria.textContent = "";
    elements.ownerEvidence.textContent = "";
    elements.ownerFindings.textContent = "";
    failureNotes.show(failure, error, "读取 负责方投影");
  }
}

function ownerConfirmButton(runId, row, sourceHash) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "secondary";
  button.textContent = row.confirmation ? "已确认" : "确认（原负责方已验证）";
  button.disabled = Boolean(row.confirmation) || !sourceHash;
  button.addEventListener("click", () =>
    confirmOwnerObject(runId, row.objectType, row.objectId, sourceHash)
  );
  return button;
}

function renderOwnerRun(run) {
  state.ownerRun = run;
  elements.ownerRunNote.textContent =
    `${run.owner} · ${run.runner || ""} · 生成于 ${run.generatedAt || "?"} · ` +
    `判据 ${run.criteria.length} · 证据 ${run.evidence.length} · 问题 ${run.findings.length}` +
    `（判据来源：${run.verdictSource}，工作台不重新裁决）`;

  elements.ownerCriteria.textContent = "";
  for (const row of run.criteria) {
    const item = document.createElement("li");
    const text = document.createElement("span");
    text.textContent =
      `${row.objectId} · ${row.verdict}` +
      (row.role ? ` · 角色 ${row.role}` : "") +
      (row.confirmation ? ` · 已确认（${row.confirmation.role}）` : "");
    item.appendChild(text);
    item.appendChild(ownerConfirmButton(run.runId, row, row.sourceHash));
    elements.ownerCriteria.appendChild(item);
  }

  elements.ownerEvidence.textContent = "";
  for (const row of run.evidence) {
    const item = document.createElement("li");
    item.textContent =
      `${row.objectId} · ${row.kind}` +
      (row.hash ? ` · ${String(row.hash).slice(0, 19)}…` : "") +
      (row.criterionId ? ` · 判据 ${row.criterionId}` : "");
    elements.ownerEvidence.appendChild(item);
  }

  elements.ownerFindings.textContent = "";
  for (const row of run.findings) {
    const item = document.createElement("li");
    const text = document.createElement("span");
    text.textContent =
      `${row.objectId} · ${row.severity} · ${row.summary} · 指回 ${row.pointBack.kind}` +
      (row.pointBack.path ? ` ${row.pointBack.path}` : "") +
      (row.pointBack.repairOwner ? ` · 修复责任方 ${row.pointBack.repairOwner}` : "");
    item.appendChild(text);
    const backflow = document.createElement("button");
    backflow.type = "button";
    backflow.className = "secondary";
    backflow.textContent = "回流为候选";
    backflow.addEventListener(
      "click",
      () => backflowOwnerObject(run.runId, "finding", row.objectId)
    );
    item.appendChild(backflow);
    elements.ownerFindings.appendChild(item);
  }
}

async function confirmOwnerObject(runId, objectType, objectId, sourceHash) {
  const failure = failureNotes.begin(elements.ownerError, "confirmOwnerObject");
  const project = state.ownerProject;
  if (!project || !sourceHash) return;
  const note = await askText("确认说明（可选）", "");
  if (note === null) return;
  try {
    await api(ROUTES.projectAction(project.projectId, "confirmations"), {
      method: "POST",
      body: {
        operation: mutation(newOperationId(), {
          action: "confirmations",
          runId,
          objectId,
        }),
        runId,
        objectType,
        objectId,
        sourceHash,
        role: "owner-verified",
        note,
      },
    });
    if (state.ownerProject !== project) return;
    failureNotes.clear(failure);
    await loadOwnerRun(runId);
    await loadOwnerConfirmations();
    announce("已记录人工确认（绑定当前对象 hash）。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.ownerProject !== project) return;
    failureNotes.show(failure, error, "记录确认");
  }
}

async function backflowOwnerObject(runId, objectType, objectId) {
  const failure = failureNotes.begin(elements.ownerError, "backflowOwnerObject");
  const project = state.ownerProject;
  if (!project) return;
  const name = await askText("回流候选名称", `${objectId} 候选`);
  if (name === null) return;
  if (state.ownerProject !== project) return;
  try {
    const payload = await api(
      ROUTES.projectAction(project.projectId, "backflow"),
      {
        method: "POST",
        body: {
          operation: mutation(newOperationId(), {
            action: "backflow",
            runId,
            objectId,
          }),
          runId,
          objectType,
          objectId,
          name,
        },
      }
    );
    if (state.ownerProject !== project) return;
    failureNotes.clear(failure);
    announce(
      `已创建回流候选 ${payload.result.assetId}（草稿，需补全后发布；原 run 判据不变）。`
    );
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.ownerProject !== project) return;
    failureNotes.show(failure, error, "回流候选");
  }
}

async function loadOwnerConfirmations() {
  const failure = failureNotes.begin(elements.ownerError, "loadOwnerConfirmations");
  const project = state.ownerProject;
  if (!project) return;
  const scope = readScope(project);
  const token = beginPanelRead(
    "owner-confirmations", elements.ownerPanel, scope
  );
  try {
    const payload = await api(
      `${ROUTES.project(project.projectId)}/confirmations`
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    elements.ownerConfirmations.textContent = "";
    if ((payload.confirmations || []).length === 0) {
      const item = document.createElement("li");
      item.textContent = "还没有人工确认。";
      elements.ownerConfirmations.appendChild(item);
      return;
    }
    for (const row of payload.confirmations) {
      const item = document.createElement("li");
      item.textContent =
        `${row.runId} · ${row.objectType} ${row.objectId} · ${row.role} · ` +
        `${String(row.sourceHash).slice(0, 19)}… · ${row.createdAt}`;
      elements.ownerConfirmations.appendChild(item);
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取确认记录");
  }
}

elements.ownerRun.addEventListener("change", () => loadOwnerRun(elements.ownerRun.value));
elements.ownerReload.addEventListener("click", () => loadOwnerRuns());
elements.ownerClose.addEventListener("click", () => {
  failureNotes.dismiss(elements.ownerPanel);
  invalidatePanel(elements.ownerPanel);
  elements.ownerPanel.hidden = true;
  restorePanelTrigger();
  state.ownerProject = null;
  announce("已关闭原负责方 验证面板。");
});

// -- lifecycle: archive, recycle bin, reference-safe delete (WB-12) -----

const LIFE_STATE_LABELS = {
  draft: "草稿",
  published: "已发布",
  archived: "已归档",
  trashed: "回收站",
};



async function openLifecycle(project) {
  state.lifeProject = project;
  state.lifeSelected = null;
  elements.lifeHeading.textContent = `生命周期与回收站 · ${project.name}`;
  elements.lifeScope.textContent =
    `项目：${project.name} · 目录：${project.canonicalPath}`;
  elements.lifeDetail.hidden = true;
  // 面板在读取返回前已经可见；旧项目的资产行与计数不能留在这段窗口里。
  elements.lifeList.textContent = "";
  elements.lifeProjectNote.textContent = "";
  elements.lifeOverviewNote.textContent = "";
  elements.lifeOverviewList.textContent = "";
  elements.lifePanel.hidden = false;
  focusIntoPanel(elements.lifeHeading);
  await loadLifecycle();
  if (state.lifeProject !== project) return;
  announce("已打开生命周期与回收站。");
}

async function loadLifecycle() {
  const failure = failureNotes.begin(elements.lifeError, "loadLifecycle");
  const project = state.lifeProject;
  if (!project) return;
  // 过滤条件变化会在上一次请求仍在途时再次触发；只有这个过滤条件的最新
  // 应答可以渲染，慢的旧请求不能覆盖成过期列表。
  const filter = elements.lifeFilter.value;
  const scope = readScope(project, filter);
  const token = beginPanelRead("lifecycle-list", elements.lifePanel, scope);
  try {
    const suffix = filter && filter !== "all" ? `?lifecycle=${filter}` : "";
    const payload = await api(
      `${ROUTES.project(project.projectId)}/lifecycle${suffix}`
    );
    if (!panelReadIsCurrent(token)) return;
    state.lifeData = payload;
    failureNotes.clear(failure);
    elements.lifeProjectNote.textContent = payload.projectArchived
      ? "项目已归档：仍可查看与恢复其资产。"
      : `已发布 ${payload.counts.published} · 归档 ${payload.counts.archived} · ` +
        `回收站 ${payload.counts.trashed} · 草稿 ${payload.counts.draft}`;
    renderLifeList();
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取生命周期");
  }
}

function renderLifeList() {
  elements.lifeList.textContent = "";
  const data = state.lifeData;
  if (!data) return;
  const buckets = data.assets;
  const rows = [];
  for (const stateName of ["published", "archived", "trashed", "draft"]) {
    for (const asset of buckets[stateName] || []) rows.push(asset);
  }
  if (rows.length === 0) {
    const item = document.createElement("li");
    item.textContent =
      "该过滤条件下没有资产。切换到「全部」查看全部资产，或先在该项目里导入资产。";
    elements.lifeList.appendChild(item);
    return;
  }
  for (const asset of rows) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    button.textContent =
      `${asset.name} · ${LIFE_STATE_LABELS[asset.lifecycle] || asset.lifecycle} · ${asset.kind}`;
    button.addEventListener("click", () => selectLifeAsset(asset));
    item.appendChild(button);
    elements.lifeList.appendChild(item);
  }
}

// R13: one view across the four things a maintainer weighs when deciding
// what to keep -- the project, its pages, its schemes, and its runs. Each
// stays owned by its own service; this only names them together.
async function loadArchiveOverview() {
  const failure = failureNotes.begin(elements.lifeError, "loadArchiveOverview");
  const project = state.lifeProject;
  if (!project) return;
  const scope = readScope(project);
  const token = beginPanelRead("archive-overview", elements.lifePanel, scope);
  try {
    const payload = await api(
      `${ROUTES.project(project.projectId)}/archive-overview`
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    renderArchiveOverview(payload);
    elements.lifeOverviewNote.textContent =
      `项目：${payload.project.name}${payload.project.archived ? "（已归档）" : ""} · ` +
      `页面 ${payload.pages.length} · 方案 ${payload.schemes.length} · ` +
      `提案 ${payload.proposals.length} · 运行 ${payload.runs.length}`;
    announce("已载入归档总览。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "载入归档总览");
  }
}

function renderArchiveOverview(payload) {
  elements.lifeOverviewList.textContent = "";
  const groups = [
    ["页面", payload.pages, (row) => row.name],
    ["方案", payload.schemes, (row) => row.name],
    ["提案", payload.proposals, (row) => row.summary],
    ["运行", payload.runs, (row) => row.runId],
  ];
  for (const [label, rows, nameOf] of groups) {
    for (const row of rows || []) {
      const state = row.state || row.lifecycle || "";
      const item = document.createElement("li");
      item.textContent =
        `[${label}] ${nameOf(row) || "（未命名）"}${state ? ` · ${state}` : ""}`;
      elements.lifeOverviewList.appendChild(item);
    }
  }
  if (elements.lifeOverviewList.childElementCount === 0) {
    const item = document.createElement("li");
    item.textContent = "该项目还没有页面、方案、提案或运行记录。";
    elements.lifeOverviewList.appendChild(item);
  }
}

function selectLifeAsset(asset) {
  state.lifeSelected = asset;
  const transitions = [
    [elements.lifeArchive, ["draft", "published"]],
    [elements.lifeUnarchive, ["archived"]],
    [elements.lifeTrash, ["draft", "published", "archived"]],
    [elements.lifeRestore, ["trashed"]],
    [elements.lifeReferences, ["draft", "published", "archived", "trashed"]],
    [elements.lifeDelete, ["draft", "published", "archived", "trashed"]],
  ];
  for (const [button, states] of transitions) {
    button.hidden = !states.includes(asset.lifecycle);
    button.disabled = button.hidden;
  }
  elements.lifeDetail.hidden = false;
  elements.lifeDetailName.textContent = asset.name;
  elements.lifeDetailState.textContent =
    `当前：${LIFE_STATE_LABELS[asset.lifecycle] || asset.lifecycle} · ${asset.kind}`;
  elements.lifeRefsNote.textContent = "";
  elements.lifeRefs.textContent = "";
  elements.lifeDeleteConfirm.hidden = true;
}

// 返回值表示这次操作在完成时仍属于页面当前的生命周期上下文；调用方只有
// 在它为真时才能清理详情或选择。
async function lifeVerb(verb, body) {
  const failure = failureNotes.begin(elements.lifeError, `life-${verb}`);
  const project = state.lifeProject;
  const asset = state.lifeSelected;
  if (!project || !asset) return false;
  try {
    await api(
      ROUTES.assetAction(project.projectId, asset.assetId, verb),
      {
        method: "POST",
        body: {
          operation: mutation(
            newOperationId(),
            { action: verb, assetId: asset.assetId },
            asset.counter
          ),
          ...(body || {}),
        },
      }
    );
    if (
      state.lifeProject !== project ||
      !state.lifeSelected ||
      state.lifeSelected.assetId !== asset.assetId
    ) {
      return false;
    }
    failureNotes.clear(failure);
    // A transition advanced this asset's counter, so the cached selection is
    // stale. Re-select the same asset from the refreshed list before the next
    // verb, or that verb would be refused as a stale-counter conflict.
    await loadLifecycle();
    if (
      state.lifeProject !== project ||
      !state.lifeSelected ||
      state.lifeSelected.assetId !== asset.assetId
    ) {
      return false;
    }
    const refreshed = (state.lifeData.assets || {});
    for (const bucket of Object.values(refreshed)) {
      const match = (bucket || []).find((row) => row.assetId === asset.assetId);
      if (match) {
        selectLifeAsset(match);
        break;
      }
    }
    announce(`已执行 ${verb}。`);
    return true;
  } catch (error) {
    if (handleSessionFailure(error)) return false;
    if (state.lifeProject !== project) return false;
    failureNotes.show(failure, error, verb);
    return false;
  }
}

async function loadLifeReferences() {
  const failure = failureNotes.begin(elements.lifeError, "loadLifeReferences");
  const project = state.lifeProject;
  const asset = state.lifeSelected;
  if (!project || !asset) return;
  const scope = readScope(project, asset.assetId);
  const token = beginPanelRead("life-references", elements.lifePanel, scope);
  try {
    const report = await api(
      ROUTES.assetReferences(project.projectId, asset.assetId)
    );
    if (!panelReadIsCurrent(token)) return;
    failureNotes.clear(failure);
    state.lifeRefReport = report;
    elements.lifeRefsNote.textContent =
      `实例 ${report.instances.length} · 依赖方 ${report.dependents.length} · ` +
      `派生/复制 ${report.lineageChildren.length} · 画布引用 ${report.canvasReferences.length} · ` +
      `跨项目副本 ${report.crossProjectCopies.length} · ` +
      `索引完整：${report.indexComplete ? "是" : "否"} · ` +
      `可删除：${report.deletable ? "是" : "否"}`;
    elements.lifeRefs.textContent = "";
    for (const dep of report.dependents) {
      const item = document.createElement("li");
      item.textContent = `依赖方：${dep.name}（${dep.kind}）第 ${dep.revisionNumber} 次修订`;
      elements.lifeRefs.appendChild(item);
    }
    for (const child of report.lineageChildren) {
      const item = document.createElement("li");
      item.textContent = `${child.relation}：${child.name}（${child.kind}）`;
      elements.lifeRefs.appendChild(item);
    }
    for (const ref of report.canvasReferences) {
      const item = document.createElement("li");
      item.textContent = `画布 ${ref.canvasName} · 画板 ${ref.boardId} · 节点 ${ref.nodeId}`;
      elements.lifeRefs.appendChild(item);
    }
    for (const copy of report.crossProjectCopies) {
      const item = document.createElement("li");
      item.textContent = `跨项目副本：项目 ${copy.projectId} · ${copy.mode}（不受删除影响）`;
      elements.lifeRefs.appendChild(item);
    }
    for (const boundary of report.boundaries) {
      const item = document.createElement("li");
      item.textContent = `边界：${boundary}`;
      elements.lifeRefs.appendChild(item);
    }
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (!panelReadIsCurrent(token)) return;
    failureNotes.show(failure, error, "读取引用影响");
  }
}

async function hardDeleteLifeAsset() {
  const asset = state.lifeSelected;
  if (!asset) return;
  await loadLifeReferences();
  if (!state.lifeSelected || state.lifeSelected.assetId !== asset.assetId) return;
  const report = state.lifeRefReport;
  if (!report || !report.deletable) {
    announce("存在引用或索引不完整，无法永久删除；请先解除关联。");
    return;
  }
  elements.lifeDeleteConfirmBody.textContent =
    `「${asset.name}」将被永久删除：实例 ${report.instances.length} · ` +
    `依赖方 ${report.dependents.length} · ` +
    `派生/复制 ${report.lineageChildren.length} · ` +
    `画布引用 ${report.canvasReferences.length} · ` +
    `跨项目副本 ${report.crossProjectCopies.length}。` +
    "此操作不可逆：只清除工作台记录，不删除本地源文件，" +
    "也不影响已导出备份与跨项目副本。";
  elements.lifeDeleteConfirm.hidden = false;
  // Safe default: cancel holds focus until the maintainer chooses.
  elements.lifeDeleteCancel.focus();
}

async function confirmHardDeleteLifeAsset() {
  elements.lifeDeleteConfirm.hidden = true;
  // 删除真正完成且仍属于当前项目/选择时才清详情；期间用户已经切走，
  // 旧完成链不能动另一个项目的选择。
  const applied = await lifeVerb("hard-delete", { confirm: true });
  if (!applied) return;
  elements.lifeDetail.hidden = true;
  state.lifeSelected = null;
}

function cancelHardDeleteLifeAsset() {
  elements.lifeDeleteConfirm.hidden = true;
  announce("已取消永久删除。");
}

async function projectArchive(archived) {
  const failure = failureNotes.begin(elements.lifeError, `archive-${archived}`);
  const project = state.lifeProject;
  if (!project) return;
  const verb = archived ? "project-archive" : "project-unarchive";
  try {
    await api(ROUTES.projectAction(project.projectId, verb), {
      method: "POST",
      body: {
        operation: mutation(newOperationId(), { action: verb }),
      },
    });
    if (state.lifeProject !== project) return;
    failureNotes.clear(failure);
    await loadLifecycle();
    announce(archived ? "项目已归档。" : "项目已取消归档。");
  } catch (error) {
    if (handleSessionFailure(error)) return;
    if (state.lifeProject !== project) return;
    failureNotes.show(failure, error, verb);
  }
}

elements.lifeReload.addEventListener("click", () => loadLifecycle());
elements.lifeFilter.addEventListener("change", () => loadLifecycle());
elements.lifeArchive.addEventListener("click", () => lifeVerb("archive"));
elements.lifeUnarchive.addEventListener("click", () => lifeVerb("unarchive"));
elements.lifeTrash.addEventListener("click", () => lifeVerb("trash"));
elements.lifeRestore.addEventListener("click", () => {
  const asset = state.lifeSelected;
  if (!asset) return;
  // A name clash is resolved by prompting; the server enforces uniqueness.
  lifeVerb("restore").catch(() => {});
});
elements.lifeReferences.addEventListener("click", loadLifeReferences);
elements.lifeDelete.addEventListener("click", hardDeleteLifeAsset);
elements.lifeDeleteCancel.addEventListener("click", cancelHardDeleteLifeAsset);
elements.lifeDeleteConfirmButton.addEventListener(
  "click",
  confirmHardDeleteLifeAsset
);
elements.lifePanel.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  // The delete confirmation is the first thing Escape must dismiss; closing
  // the whole panel while a destructive step is pending would lose that step.
  if (!elements.lifeDeleteConfirm.hidden) {
    event.preventDefault();
    cancelHardDeleteLifeAsset();
    return;
  }
  if (event.defaultPrevented || document.querySelector("#dpb-dialog")) return;
  event.preventDefault();
  elements.lifeClose.click();
});
elements.lifeOverviewLoad.addEventListener("click", () => loadArchiveOverview());
elements.lifeProjectArchive.addEventListener("click", () => projectArchive(true));
elements.lifeProjectUnarchive.addEventListener("click", () => projectArchive(false));
elements.lifeClose.addEventListener("click", () => {
  failureNotes.dismiss(elements.lifePanel);
  invalidatePanel(elements.lifePanel);
  elements.lifePanel.hidden = true;
  restorePanelTrigger();
  state.lifeProject = null;
  announce("已关闭生命周期面板。");
});

// -- settings: consistency backup, verify, restore (WB-13) --------------



async function openSettings() {
  // 会话失效后设置里的备份/恢复也需要同一个会话；它不是本页可重开的
  // 认证入口。焦点留在现成的会话说明上。
  if (!sessionUsable()) {
    elements.sessionError.focus();
    return;
  }
  elements.settingsPanel.hidden = false;
  // This panel has no heading element reference; the panel itself is the
  // labelled focus target (aria-labelledby="settings-heading").
  focusIntoPanel(elements.settingsPanel);
  renderDiagnostics();
  await loadBlobIntegrity();
  announce("已打开设置与备份。");
}

function renderDiagnostics() {
  elements.settingsDiagnostics.textContent = "";
  const rows = [
    `已登记项目：${state.projects.length}`,
    `会话：${state.token ? "有效（内存中，不落盘）" : "无"}`,
    "备份不含 token/授权/源仓库；恢复到新目录后需重新授权。",
  ];
  for (const text of rows) {
    const item = document.createElement("li");
    item.textContent = text;
    elements.settingsDiagnostics.appendChild(item);
  }
}

async function loadBlobIntegrity() {
  const failure = failureNotes.begin(elements.settingsError, "loadBlobIntegrity");
  // R14: the startup check reports missing referenced content. The status
  // route is the only place it is published, so the panel reads it there
  // instead of leaving the fact to an API client.
  const item = document.createElement("li");
  elements.settingsDiagnostics.appendChild(item);
  try {
    const status = await api(ROUTES.STATUS);
    failureNotes.clear(failure);
    const integrity = status.blobIntegrity;
    if (!integrity) {
      item.textContent = "内容完整性：服务未报告（本次启动未检查）。";
      return;
    }
    item.textContent =
      integrity.missing === 0
        ? `内容完整性：引用 ${integrity.referenced} 项，缺失 0 项。`
        : `内容完整性：引用 ${integrity.referenced} 项，缺失 ${integrity.missing} 项` +
          `（${(integrity.missingHashes || []).join("、")}）。缺失内容需要重新导入或恢复备份。`;
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    item.remove();
    failureNotes.show(failure, error, "读取内容完整性");
  }
}

async function createBackup() {
  const failure = failureNotes.begin(elements.settingsError, "createBackup");
  const destination = elements.backupDest.value.trim();
  try {
    const payload = await api(ROUTES.BACKUP, {
      method: "POST",
      body: {
        operation: mutation(newOperationId(), { action: "create" }),
        action: "create",
        ...(destination ? { destination } : {}),
      },
    });
    failureNotes.clear(failure);
    const result = payload.result;
    elements.backupNote.textContent =
      `已创建备份：${result.path} · schema v${result.schemaVersion} · ` +
      `blob ${result.blobCount} · ${result.bytes} 字节 · ` +
      `含凭证：${result.containsCredentials ? "是" : "否"} · ` +
      `含源仓库：${result.containsSourceRepo ? "是" : "否"}`;
    elements.backupVerifyPath.value = result.path;
    elements.restorePath.value = result.path;
    announce("已创建备份。");
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    failureNotes.show(failure, error, "创建备份");
  }
}

async function verifyBackup() {
  const failure = failureNotes.begin(elements.settingsError, "verifyBackup");
  const path = elements.backupVerifyPath.value.trim();
  if (!path) return;
  try {
    const report = await api(ROUTES.backupPath(path));
    failureNotes.clear(failure);
    elements.backupVerifyNote.textContent =
      `校验通过 · schema v${report.schemaVersion} · blob ${report.blobCount} · ` +
      `含凭证：${report.containsCredentials ? "是" : "否"}`;
    announce("备份校验通过。");
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    elements.backupVerifyNote.textContent = "";
    failureNotes.show(failure, error, "校验备份");
  }
}

async function restoreBackup() {
  const failure = failureNotes.begin(elements.settingsError, "restoreBackup");
  const path = elements.restorePath.value.trim();
  const target = elements.restoreTarget.value.trim();
  if (!path || !target) {
    announce("恢复需要备份包路径与新的空目录。");
    return;
  }
  try {
    const payload = await api(ROUTES.BACKUP, {
      method: "POST",
      body: {
        operation: mutation(newOperationId(), { action: "restore" }),
        action: "restore",
        path,
        target,
      },
    });
    failureNotes.clear(failure);
    const result = payload.result;
    elements.restoreNote.textContent =
      `已恢复到 ${result.restoredDataDir} · schema v${result.schemaVersion} · ` +
      `blob ${result.blobCount} · 引用完整：${result.integrity.referencedBlobsPresent ? "是" : "否"} · ` +
      `已切换：${result.switched ? "是" : "否（原数据保留，切换为显式动作）"} · ` +
      `需重新授权：${result.reauthorizationRequired ? "是" : "否"}`;
    announce("已恢复到新目录（原数据保留）。");
  } catch (error) {
    if (handleSessionFailure(error, { global: true })) return;
    if (state.sessionFailed) return;
    elements.restoreNote.textContent = "";
    failureNotes.show(failure, error, "恢复备份");
  }
}

function wireWorkspaceActions() {
  const actions = [
    [elements.wsAssets, openAssets],
    [elements.wsCanvas, openCanvas],
    [elements.wsWork, openWork],
    [elements.wsOwner, openOwner],
    [elements.wsLife, openLifecycle],
    [elements.wsProposals, openProposals],
    [elements.ovAssets, openAssets],
    [elements.ovCanvas, openCanvas],
    [elements.ovWork, openWork],
    [elements.ovOwner, openOwner],
    [elements.ovLife, openLifecycle],
    [elements.ovProposals, openProposals],
  ];
  for (const [button, open] of actions) {
    if (!button) continue;
    button.addEventListener("click", () => {
      const project = currentProject();
      if (project) open(project);
    });
  }
}

wireWorkspaceActions();
elements.backupCreate.addEventListener("click", createBackup);
elements.backupVerify.addEventListener("click", verifyBackup);
elements.restoreRun.addEventListener("click", restoreBackup);
elements.settingsClose.addEventListener("click", () => {
  failureNotes.dismiss(elements.settingsPanel);
  invalidatePanel(elements.settingsPanel);
  elements.settingsPanel.hidden = true;
  restorePanelTrigger();
  announce("已关闭设置与备份。");
});
elements.settingsOpen.addEventListener("click", () => openSettings());

async function startSession() {
  const fragment = window.location.hash.startsWith("#")
    ? window.location.hash.slice(1)
    : "";
  const params = new URLSearchParams(fragment);
  const bootstrap = params.get("bootstrap") || "";
  if (!bootstrap) {
    failSession("地址中没有一次性启动凭据。请使用启动时打印的链接。");
    return;
  }
  // Clear the fragment before the exchange completes so the one-time
  // secret never stays in the address bar, history, or a bookmark.
  window.history.replaceState(
    null,
    "",
    window.location.pathname + window.location.search
  );
  try {
    const payload = await api(ROUTES.SESSION, {
      method: "POST",
      body: { bootstrap },
    });
    state.token = payload.token;
    state.sessionFailed = false;
    setSessionState(
      `会话有效 · 至 ${formatLocalTime(payload.expiresAt)}`,
      "ready",
      `服务端时间 ${payload.expiresAt}`
    );
    elements.sessionError.hidden = true;
    await loadProjects();
  } catch (error) {
    failSession(
      error.status === 401
        ? "启动凭据无效、已被使用或已过期。请重新启动服务并打开新链接。"
        : "无法建立会话：" + error.message
    );
  }
}

elements.probeForm.addEventListener("submit", onProbe);
elements.registerForm.addEventListener("submit", onRegister);
elements.cancelCandidate.addEventListener("click", () => {
  resetCandidate();
  announce("已取消登记。");
  elements.projectPath.focus();
});
elements.refreshButton.addEventListener("click", () => {
  loadProjects();
  announce("已重新探测项目连接状态。");
});
elements.sessionError.hidden = true;

// R15: every panel closes from the keyboard. The canvas and lifecycle panels
// handle Escape themselves (they have unsaved edits and a two-step delete to
// consider). The rest route Escape to their own close button, so each panel
// keeps its one close path instead of growing a second copy of the logic.
for (const [panel, close] of [
  [elements.proposalsPanel, elements.proposalsClose],
  [elements.assetsPanel, elements.assetsClose],
  [elements.tokensPanel, elements.tokensClose],
  [elements.documentPanel, elements.documentClose],
  [elements.workPanel, elements.workClose],
  [elements.ownerPanel, elements.ownerClose],
  [elements.settingsPanel, elements.settingsClose],
]) {
  if (!panel || !close) continue;
  panel.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    // An open dialog or row menu has already taken this Escape.
    if (document.querySelector("#dpb-dialog")) return;
    event.preventDefault();
    close.click();
  });
}

startSession();
