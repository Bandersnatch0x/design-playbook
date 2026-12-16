(function () {
  "use strict";

  var root = document.getElementById("dpb-root");
  var floatRoot = document.getElementById("dpb-float-root");
  var toastsRoot = document.getElementById("dpb-toasts");

  // The theme and locale preference stores live in mcp/_shared/dpbui-core.js,
  // which the server inlines ahead of this bundle; this shell only reads
  // through them.
  var DPBUI = (window.DPBUI = window.DPBUI || {});

  DPBUI.theme.syncTheme();
  DPBUI.i18n.initialLang(root);
  function tt(key) { return DPBUI.i18n.tt(key); }
  function ttN(key, n) { return DPBUI.i18n.ttN(key, n); }

  function chromeLabels(surface, selector) {
    var labels = [];
    var walker = document.createTreeWalker(surface, NodeFilter.SHOW_ELEMENT, {
      acceptNode: function (element) {
        if (element.id === "dpb-artboard-inner") return NodeFilter.FILTER_REJECT;
        return element.matches(selector) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP;
      }
    });
    while (walker.nextNode()) labels.push(walker.currentNode);
    return labels;
  }

  function applyLanguage() {
    var locale = DPBUI.i18n.getLang() === "zh" ? "zh-CN" : "en";
    if (document.documentElement.hasAttribute("data-dpb-shell")) {
      document.documentElement.lang = locale;
      document.title = tt("app_title");
      var shellFrame = document.querySelector("iframe.dpb-proto-frame");
      if (shellFrame) shellFrame.title = tt("prototype_label");
    }
    [root, floatRoot, toastsRoot].forEach(function (surface) {
      if (!surface) return;
      surface.setAttribute("lang", locale);
      chromeLabels(surface, "[data-i18n]").forEach(function (el) {
        var key = el.getAttribute("data-i18n");
        el.textContent = key === "round_n" ? ttN(key, root.dataset.round) : tt(key);
      });
      ["title", "aria-label", "aria-description", "placeholder"].forEach(function (attribute) {
        chromeLabels(surface, "[data-i18n-" + attribute + "]").forEach(function (el) {
          var key = el.getAttribute("data-i18n-" + attribute);
          var suffix = el.getAttribute("data-i18n-" + attribute + "-suffix") || "";
          el.setAttribute(attribute, tt(key) + suffix);
        });
      });
    });
    syncCriteriaHidden();
    syncRulerToFrame();
    updateStatus();
  }

  // ---- element refs ----
  var bar = root;  // #dpb-root owns the shell
  var form = document.getElementById("dpb-decide-form");
  var hidden = document.getElementById("dpb-anchors-json");
  var listEl = document.getElementById("dpb-anchors");
  var field = document.getElementById("dpb-feedback");
  var hint = document.getElementById("dpb-feedback-hint");
  var approveBtn = document.getElementById("dpb-btn-approve");
  // U-20: a decision posts once; the pressed button reports busy and a second press is ignored.
  form.addEventListener("submit", function (e) {
    if (form.getAttribute("data-busy") === "true") { e.preventDefault(); return; }
    form.setAttribute("data-busy", "true");
    var sub = e.submitter;
    var label = sub && (sub.querySelector("[data-i18n]") || sub);
    var idle = label ? label.textContent : "";
    if (sub) {
      sub.setAttribute("aria-busy", "true");
      label.textContent = tt("deciding");
    }
    setTimeout(function () {
      if (!e.defaultPrevented) return;
      // another handler cancelled this submit (a guard or a confirm step): undo the busy state
      form.removeAttribute("data-busy");
      if (sub) { sub.removeAttribute("aria-busy"); label.textContent = idle; }
    }, 0);
  });
  var approveLabel = document.getElementById("dpb-approve-label");
  var countBadge = document.getElementById("dpb-count-badge");
  var reopenBadge = document.getElementById("dpb-reopen-badge");
  var canvas = document.getElementById("dpb-canvas");
  canvas.setAttribute("tabindex", "-1");  // R4: Enter-save refocuses the canvas
  var wrap = document.getElementById("dpb-artboard-wrap");
  var artboard = document.getElementById("dpb-artboard");
  var artboardInner = document.getElementById("dpb-artboard-inner");
  var drawLayer = document.getElementById("dpb-draw-layer");
  var pinsLayer = document.getElementById("dpb-pins-layer");
  var inspector = document.getElementById("dpb-inspector");
  var compactWorkspace = window.matchMedia("(max-width: 1100px)");
  var reopenTab = document.getElementById("dpb-reopen-tab");
  var zoomIndicator = document.getElementById("dpb-zoom-indicator");
  var announceEl = document.getElementById("dpb-announce");
  var modal = document.getElementById("dpb-shortcut-modal");
  var pinBtn = document.getElementById("dpb-pin-toggle");
  var drawBtn = document.getElementById("dpb-draw-toggle");
  var boxBtn = document.getElementById("dpb-box-toggle");
  var rulerBtn = document.getElementById("dpb-ruler-toggle");
  var handBtn = document.getElementById("dpb-hand-toggle");
  var modePreviewBtn = document.getElementById("dpb-mode-preview");
  var modeAnnotateBtn = document.getElementById("dpb-mode-annotate");
  var criteriaHidden = document.getElementById("dpb-criteria-json");
  var criteriaPanel = document.getElementById("dpb-spec-view");
  var criteriaToggle = document.getElementById("dpb-tab-spec");
  var criteriaCount = document.getElementById("dpb-criteria-count");
  var criteriaChecks = document.querySelectorAll(".dpb-criterion-check");
  var tabAnnotations = document.getElementById("dpb-tab-annotations");
  var annotationsView = document.getElementById("dpb-annotations-view");
  var visualPanel = document.getElementById("dpb-visual-view");
  var tabVisual = document.getElementById("dpb-tab-visual");
  var themeToggle = document.getElementById("dpb-theme-toggle");

  // T-173: scene collections own a per-scene review revision; content edits
// (annotate / delete / undo / redo) notify the scene controller so an old
// inspection stops counting. No-op when no collection is active.
  function sceneNotifyContentChanged() {
    if (typeof window.DPB_SCENE_NOTIFY === "function") {
      window.DPB_SCENE_NOTIFY("content");
    }
  }

  // ---- state ----
  var anchors = [];
  var historyStack = [];
  var redoStack = [];
  var DRAFT_KEY = window.DPB_DRAFT_KEY || "";
  var drawSeq = 0, boxSeq = 0, freePinSeq = 0;
  var activeIdx = -1;
  var resolvedSet = {};          // selector -> true (local resolve state)
  var filter = "all";
  var activeTag = "copy";
  var tool = "select";           // 'select' | 'draw' | 'box' | 'ruler' | 'hand'
  var mode = "annotate";         // 'preview' | 'annotate'
  var viewport = "desktop";
  var zoom = 1, panX = 0, panY = 0;
  var isPanning = false, isSpaceDown = false, panStartX = 0, panStartY = 0;
  var livePts = null, livePathEl = null;
  var liveBoxStart = null, liveBoxEl = null;
  var rulerPinnedPoint = null;

  // ---- criteria review state (human record only) ----
  function criteriaCountLabel(checked, total) {
    return String(tt("criteria_count"))
      .replace("{checked}", String(checked))
      .replace("{total}", String(total));
  }
  function criteriaSnapshot() {
    var items = [];
    for (var i = 0; i < criteriaChecks.length; i++) {
      var check = criteriaChecks[i];
      var id = (check.getAttribute("data-criterion-id") || "").trim();
      if (!id) continue;
      items.push({
        id: id,
        title: check.getAttribute("data-criterion-title") || "",
        checked: check.checked === true,
      });
    }
    return items;
  }
  function syncCriteriaCards() {
    for (var i = 0; i < criteriaChecks.length; i++) {
      var check = criteriaChecks[i];
      var card = check.closest ? check.closest(".dpb-spec-card") : null;
      if (card) card.classList.toggle("dpb-checked", check.checked === true);
    }
  }
  function syncCriteriaHidden() {
    var items = criteriaSnapshot();
    if (criteriaHidden) criteriaHidden.value = JSON.stringify(items);
    if (criteriaCount) {
      var checked = items.filter(function (item) { return item.checked; }).length;
      criteriaCount.textContent = criteriaCountLabel(checked, items.length);
    }
    if (criteriaToggle) criteriaToggle.hidden = items.length === 0;
    syncCriteriaCards();
  }
  // T-106: the unified rail hosts three mutually exclusive views —
  // annotations, spec criteria, and the React visual editor. Exactly one is
  // visible, so no view can overlap (or steal pointer events from) another.
  function railViewActive() {
    if (visualPanel && !visualPanel.hidden) return "visual";
    return criteriaPanel.hidden ? "annotations" : "spec";
  }
  function specViewActive() {
    return railViewActive() === "spec";
  }
  function setRailView(view) {
    if (criteriaPanel) criteriaPanel.hidden = view !== "spec";
    if (annotationsView) annotationsView.hidden = view !== "annotations";
    if (visualPanel) visualPanel.hidden = view !== "visual";
    [
      [tabAnnotations, "annotations"],
      [tabVisual, "visual"],
      [criteriaToggle, "spec"],
    ].forEach(function (pair) {
      var el = pair[0];
      if (!el) return;
      var on = pair[1] === view;
      el.classList.toggle("is-on", on);
      el.setAttribute("aria-selected", on ? "true" : "false");
      el.setAttribute("tabindex", on ? "0" : "-1");
    });
  }
  var railTabsList = document.querySelector(".dpb-rail-tabs");
  if (railTabsList) {
    railTabsList.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      var tabs = Array.from(railTabsList.querySelectorAll('.dpb-rail-tab:not([hidden])'));
      var idx = tabs.indexOf(document.activeElement);
      if (idx < 0) return;
      e.preventDefault();
      var nextIdx = e.key === "ArrowRight" ? (idx + 1) % tabs.length : (idx - 1 + tabs.length) % tabs.length;
      var targetTab = tabs[nextIdx];
      targetTab.focus();
      targetTab.click();
    });
  }
  var toolbarEl = document.getElementById("dpb-toolbar");
  if (toolbarEl) {
    var toolbarItems = function () {
      return Array.from(toolbarEl.querySelectorAll("button")).filter(function (b) { return !b.disabled && !b.hidden && b.offsetParent !== null; });
    };
    var toolbarRove = function (active) {
      Array.from(toolbarEl.querySelectorAll("button")).forEach(function (b) { b.setAttribute("tabindex", b === active ? "0" : "-1"); });
    };
    var toolbarStart = toolbarItems();
    if (toolbarStart.length) toolbarRove(toolbarStart[0]);
    toolbarEl.addEventListener("focusin", function (e) {
      if (e.target.tagName === "BUTTON") toolbarRove(e.target);
    });
    toolbarEl.addEventListener("keydown", function (e) {
      var keys = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };
      var items = toolbarItems();
      var at = items.indexOf(document.activeElement);
      if (at < 0 || (!(e.key in keys) && e.key !== "Home" && e.key !== "End")) return;
      e.preventDefault();
      var next = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1 : (at + keys[e.key] + items.length) % items.length;
      items[next].focus();
    });
  }
  function setSpecPanel(open) {
    setRailView(open ? "spec" : "annotations");
  }
  for (var ci = 0; ci < criteriaChecks.length; ci++) {
    criteriaChecks[ci].addEventListener("change", syncCriteriaHidden);
  }
  if (criteriaToggle) {
    criteriaToggle.addEventListener("click", function () { setSpecPanel(true); });
  }
  if (tabAnnotations) {
    tabAnnotations.addEventListener("click", function () { setSpecPanel(false); });
  }
  if (tabVisual) {
    tabVisual.addEventListener("click", function () { setRailView("visual"); });
  }
  if (themeToggle) {
    themeToggle.addEventListener("click", function () {
      var current = DPBUI.theme.current();
      DPBUI.theme.applyTheme(current === "dark" ? "light" : "dark", true);
    });
  }

  // ---- utils ----
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function announce(msg) {
    if (announceEl) announceEl.textContent = String(msg || "");
  }
  var TOAST_MS = 5000;
  var TOAST_ACTION_MS = 10000;
  function toast(msg, opts) {
    if (!toastsRoot) return;
    opts = opts || {};
    while (toastsRoot.firstChild) toastsRoot.removeChild(toastsRoot.firstChild);
    var el = document.createElement("div");
    el.className = "dpb-toast";
    el.setAttribute("role", opts.error ? "alert" : "status");
    el.textContent = String(msg || "");
    toastsRoot.appendChild(el);
    var left = opts.error || opts.action ? TOAST_ACTION_MS : TOAST_MS;
    var timer = null;
    var started = 0;
    function arm() {
      started = Date.now();
      timer = setTimeout(function () {
        el.classList.add("dpb-out");
        setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 220);
      }, left);
    }
    function hold() { if (timer) { clearTimeout(timer); timer = null; left -= Date.now() - started; if (left < 1000) left = 1000; } }
    el.addEventListener("mouseenter", hold);
    el.addEventListener("focusin", hold);
    el.addEventListener("mouseleave", function () { if (!timer) arm(); });
    el.addEventListener("focusout", function () { if (!timer) arm(); });
    arm();
  }

  // ---- artboard population: relocate the served iframe / same-doc content ----
  // Deferred to DOMContentLoaded: on served pages the control script runs
  // BEFORE the prototype iframe tag is parsed, and on same-doc pages the
  // prototype markup may also trail the injected control html.
  function populateArtboard() {
    var frame = document.querySelector("iframe.dpb-proto-frame");
    if (frame) {
      // served page: the sandboxed prototype iframe moves into the artboard
      frame.style.position = "";
      frame.style.inset = "";
      frame.style.top = ""; frame.style.left = "";
      frame.style.right = ""; frame.style.bottom = "";
      frame.style.width = ""; frame.style.height = "";
      frame.style.display = "block";  // served-page css hides it until moved
      artboardInner.appendChild(frame);
      return;
    }
    // same-doc page: every body child that is not control chrome moves in
    var keep = { "dpb-root": 1, "dpb-float-root": 1, "dpb-toasts": 1 };
    var body = document.body;
    var moved = [];
    for (var i = 0; i < body.children.length; i++) {
      var el = body.children[i];
      if (keep[el.id] || el.tagName === "SCRIPT" || el.tagName === "STYLE") continue;
      moved.push(el);
    }
    for (var j = 0; j < moved.length; j++) artboardInner.appendChild(moved[j]);
  }
  document.body.classList.add("dpb-shell");
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () {
      populateArtboard();
      sizeDrawLayer();
      fitCanvas();
      syncPinToFrame();
      syncDrawToFrame();
      syncRulerToFrame();
      syncAnchorsToFrame();
    });
  } else {
    populateArtboard();
  }

  // ---- viewport modes (v9: desktop / tablet / mobile) ----
  // The viewport family is the wire contract's; the pixel widths are shell
  // presentation and stay here.
  var VP_WIDTHS = { desktop: 1024, tablet: 768, mobile: 375 };
  var VIEWPORT_MODES = DPBUI.visualContract.VIEWPORTS.filter(function (v) { return v !== "any"; });
  function setViewport(vp, quiet) {
    viewport = vp;
    // T-107: visual edits are captured per viewport so a responsive change can
    // be replayed against the width it was authored at.
    window.DPB_ACTIVE_VIEWPORT = vp;
    artboard.style.width = VP_WIDTHS[vp] + "px";
    var ids = { desktop: "dpb-vp-desktop", tablet: "dpb-vp-tablet", mobile: "dpb-vp-mobile" };
    Object.keys(ids).forEach(function (k) {
      var b = document.getElementById(ids[k]);
      if (b) b.setAttribute("aria-pressed", k === vp ? "true" : "false");
    });
    sizeDrawLayer();
  }
  VIEWPORT_MODES.forEach(function (vp) {
    var b = document.getElementById("dpb-vp-" + vp);
    if (b) b.addEventListener("click", function () { setViewport(vp); });
  });

  // ---- zoom / pan engine (v9) ----
  function applyTransform(smooth) {
    wrap.classList.toggle("dpb-no-anim", !smooth);
    wrap.style.transform = "translate(" + panX + "px," + panY + "px) scale(" + zoom + ")";
    if (zoomIndicator) zoomIndicator.textContent = Math.round(zoom * 100) + "%";
  }
  function handleZoom(delta) {
    zoom = Math.min(2.5, Math.max(0.3, Math.round((zoom + delta) * 100) / 100));
    applyTransform(true);
  }
  function fitCanvas() {
    var availW = canvas.clientWidth - 96;
    var availH = canvas.clientHeight - 96;
    var w = artboard.offsetWidth || VP_WIDTHS[viewport];
    var h = artboard.offsetHeight || 720;
    zoom = Math.min(1, Math.min(availW / w, availH / h));
    zoom = Math.max(0.3, Math.round(zoom * 100) / 100);
    panX = 0; panY = 0;
    applyTransform(true);
  }
  document.getElementById("dpb-zoom-in").addEventListener("click", function () { handleZoom(0.1); });
  document.getElementById("dpb-zoom-out").addEventListener("click", function () { handleZoom(-0.1); });
  document.getElementById("dpb-zoom-fit").addEventListener("click", fitCanvas);

  canvas.addEventListener("mousedown", function (e) {
    if (tool === "hand" || isSpaceDown || e.button === 1) {
      e.preventDefault();
      isPanning = true;
      panStartX = e.clientX - panX;
      panStartY = e.clientY - panY;
      canvas.style.cursor = "grabbing";
    }
  });
  window.addEventListener("mousemove", function (e) {
    if (isPanning) {
      e.preventDefault();
      panX = e.clientX - panStartX;
      panY = e.clientY - panStartY;
      applyTransform(false);
    }
  });
  window.addEventListener("mouseup", function () {
    if (isPanning) {
      isPanning = false;
      canvas.style.cursor = tool === "hand" ? "grab" : ((tool === "draw" || tool === "box" || tool === "ruler") ? "crosshair" : "default");
    }
  });
  canvas.addEventListener("wheel", function (e) {
    e.preventDefault();
    if (e.ctrlKey || e.metaKey) {
      var d = -e.deltaY * 0.0015;
      zoom = Math.min(2.5, Math.max(0.3, Math.round((zoom + d) * 100) / 100));
      applyTransform(false);
    } else {
      panX -= e.deltaX * 0.85;
      panY -= e.deltaY * 0.85;
      applyTransform(false);
    }
  }, { passive: false });

  // pointer → artboard-local coordinates (undo zoom/pan)
  function toArtboardPoint(e) {
    var r = artboard.getBoundingClientRect();
    return [
      (e.clientX - r.left) / zoom,
      (e.clientY - r.top) / zoom,
    ];
  }
  function normalRect(a, b) {
    var x1 = Math.min(a[0], b[0]);
    var y1 = Math.min(a[1], b[1]);
    var x2 = Math.max(a[0], b[0]);
    var y2 = Math.max(a[1], b[1]);
    return {
      x: Math.round(x1 * 10) / 10,
      y: Math.round(y1 * 10) / 10,
      width: Math.round((x2 - x1) * 10) / 10,
      height: Math.round((y2 - y1) * 10) / 10,
    };
  }
  function rulerLabel(key, values) {
    var text = String(tt(key));
    Object.keys(values).forEach(function (k) {
      text = text.replace("{" + k + "}", String(values[k]));
    });
    return text;
  }

  // ---- mode: preview (clean) vs annotate (v9) ----
  function setMode(m, quiet) {
    // Preview is prototype-only: an annotation draft popover left open from
    // annotate would float above the canvas and intercept prototype clicks.
    // Cancel the draft when entering preview (Escape does the same); the pick
    // anchor itself arrives asynchronously, so a late one is ignored while the
    // pin channel is already off.
    if (m === "preview" && draftState) cancelDraft(false);
    mode = m;
    modePreviewBtn.setAttribute("aria-pressed", m === "preview" ? "true" : "false");
    modeAnnotateBtn.setAttribute("aria-pressed", m === "annotate" ? "true" : "false");
    var show = m === "annotate";
    if (drawLayer) drawLayer.style.opacity = show ? "" : "0";
    if (pinsLayer) pinsLayer.style.opacity = show ? "" : "0";
    root.classList.toggle("dpb-preview-mode", !show);
    var exitPill = document.getElementById("dpb-preview-exit-pill");
    if (exitPill) exitPill.hidden = show;
    // mode gates the pick channel (pinOn = select tool + annotate mode) —
    // the bridge must learn the new state immediately.
    syncPinToFrame();
    syncDrawToFrame();
  }
  modePreviewBtn.addEventListener("click", function () { setMode("preview"); setTool("select", true); });
  modeAnnotateBtn.addEventListener("click", function () { setMode("annotate"); });
  var exitPreviewBtn = document.getElementById("dpb-exit-preview-btn");
  if (exitPreviewBtn) exitPreviewBtn.addEventListener("click", function () { setMode("annotate"); });

  // ---- tools ----
  function setTool(t, quiet) {
    var prev = tool;
    tool = t;
    if ((t === "draw" || t === "box" || t === "ruler") && mode === "preview") setMode("annotate", true);
    if (t !== "box") cancelLiveBox();
    if (t !== "ruler" && prev === "ruler") clearRuler();
    pinBtn.setAttribute("aria-pressed", t === "select" ? "true" : "false");
    drawBtn.setAttribute("aria-pressed", t === "draw" ? "true" : "false");
    if (boxBtn) boxBtn.setAttribute("aria-pressed", t === "box" ? "true" : "false");
    if (rulerBtn) rulerBtn.setAttribute("aria-pressed", t === "ruler" ? "true" : "false");
    handBtn.setAttribute("aria-pressed", t === "hand" ? "true" : "false");
    document.body.classList.toggle("dpb-tool-draw", t === "draw");
    document.body.classList.toggle("dpb-tool-box", t === "box");
    document.body.classList.toggle("dpb-tool-ruler", t === "ruler");
    document.body.classList.toggle("dpb-tool-select", t === "select");
    canvas.style.cursor = t === "hand" ? "grab" : ((t === "draw" || t === "box" || t === "ruler") ? "crosshair" : "default");
    if (drawLayer) drawLayer.style.pointerEvents = (t === "ruler" && protoFrame()) ? "none" : "";
    if (!quiet) {
    }
    syncPinToFrame();
    syncDrawToFrame();
    syncRulerToFrame();
  }
  pinBtn.addEventListener("click", function () { setTool("select"); });
  drawBtn.addEventListener("click", function () { setTool(tool === "draw" ? "select" : "draw"); });
  if (boxBtn) boxBtn.addEventListener("click", function () { setTool(tool === "box" ? "select" : "box"); });
  if (rulerBtn) rulerBtn.addEventListener("click", function () { setTool(tool === "ruler" ? "select" : "ruler"); });
  handBtn.addEventListener("click", function () { setTool(tool === "hand" ? "select" : "hand"); });

  // ---- sandbox iframe bridge channel (#56/#57 + draw) ----
  function protoFrame() {
    return artboardInner.querySelector("iframe.dpb-proto-frame");
  }
  function postToFrame(msg) {
    var f = protoFrame();
    if (f && f.contentWindow) {
      try { f.contentWindow.postMessage(msg, "*"); } catch (e) {}
    }
  }
  var pinOn = false;  // tool === 'select' && mode === 'annotate' (+ scene active)
  function syncPinToFrame() {
    var sceneAllows = typeof window.DPB_SCENE_GATE !== "function" ||
      window.DPB_SCENE_GATE();
    pinOn = tool === "select" && mode === "annotate" && !!sceneAllows;
    postToFrame({ dpbPinState: { on: pinOn } });
  }
  function syncDrawToFrame() {
    postToFrame({ dpbDrawState: { on: tool === "draw" && mode === "annotate" } });
  }
  function syncRulerToFrame() {
    postToFrame({ dpbRulerState: {
      on: tool === "ruler" && mode === "annotate",
      sizeLabel: tt("ruler_size"),
      distanceLabel: tt("ruler_distance"),
    } });
  }
  function syncAnchorsToFrame() {
    // #57 scheme A: mirror the anchor list into the iframe as numbered
    // badges; draw anchors carry stroke points for in-frame rendering.
    postToFrame({ dpbPinAnchors: anchors.map(function (a, i) {
      var o = { selector: a.selector, n: i + 1, comment: a.comment || "", resolved: !!resolvedSet[a.selector] };
      if (a.tag) o.tag = a.tag;
      if (a.points) o.points = a.points;
      if (a.rect) o.rect = a.rect;
      if (i === activeIdx) o.active = true;
      if (a.__fresh) o.fresh = true;
      return o;
    }) });
  }

  // ---- same-doc element pin capture (v9 keeps the classic pick flow) ----
  // Inside the sandboxed iframe the bridge owns capture; on same-doc pages
  // the parent captures directly: pin active + click on a prototype element
  // -> cssPath anchor + outline highlight. The selector math is the shared
  // pure helper; only the stop-node ids are this surface's own.
  var CAPTURE_STOP_IDS = ["dpb-root", "dpb-float-root", "dpb-toasts"];
  function cssPath(el) {
    return DPBUI.pure.cssPath(el, CAPTURE_STOP_IDS);
  }
  var hoverEl = null;
  function clearHover() {
    if (hoverEl) { hoverEl.classList.remove("dpb-pin-hover"); hoverEl = null; }
  }
  document.addEventListener("mousemove", function (e) {
    if (!pinOn) { clearHover(); return; }
    var el = e.target;
    if (!el || !el.closest || !el.closest("#dpb-artboard-inner")) { clearHover(); return; }
    if (hoverEl !== el) { clearHover(); hoverEl = el; hoverEl.classList.add("dpb-pin-hover"); }
  }, true);
  document.addEventListener("click", function (e) {
    if (!pinOn) return;
    var el = e.target;
    if (!el || !el.closest || !el.closest("#dpb-artboard-inner")) return;
    if (protoFrame()) return;  // iframe pages capture inside the bridge
    e.preventDefault();
    e.stopPropagation();
    var selector = cssPath(el);
    if (!selector) return;
    for (var i = 0; i < anchors.length; i++) {
      if (anchors[i].selector === selector) {
        el.classList.remove("dpb-pin-flash"); void el.offsetWidth;
        el.classList.add("dpb-pin-flash");
        announce(ttN("duplicate_anchor", i + 1));
        return;
      }
    }
    // Two-phase commit — the click only opens the in-context draft
    // popover; the anchor enters the list on Enter with a non-empty comment.
    var r = el.getBoundingClientRect();
    openDraft({
      kind: "element",
      selector: selector,
      label: labelFor(el),
      domTag: el.tagName.toLowerCase(),
      el: el,
      rect: { x: r.left, y: r.top, w: r.width, h: r.height },
    });
  }, true);

  function markFresh(a) {
    a.__fresh = true;
    return a;
  }
  function clearEntranceClass(el, className) {
    if (!el) return;
    el.addEventListener("animationend", function () { el.classList.remove(className); }, { once: true });
  }

  // ---- anchor pipeline (kept from the pre-v9 control, points-aware) ----
  function anchorSnapshot() {
    return JSON.stringify(anchors.map(function (a) {
      var o = { selector: a.selector, label: a.label, comment: a.comment, tag: a.tag };
      if (a.dom_tag) o.dom_tag = a.dom_tag;
      if (a.points) o.points = a.points;
      if (a.rect) o.rect = a.rect;
      if (a.kind) o.kind = a.kind;
      if (a.binding) o.binding = a.binding;
      if (a.stateReceiptId) o.stateReceiptId = a.stateReceiptId;
      if (a.geometry) o.geometry = a.geometry;
      if (a.anchorId) o.anchorId = a.anchorId;
      if (resolvedSet[a.selector]) o.resolved = true;
      return o;
    }));
  }
  function pushHistorySnapshot(snapshot) {
    historyStack.push(snapshot);
    if (historyStack.length > 50) historyStack.shift();
    redoStack.length = 0;
  }
  function pushHistory() { pushHistorySnapshot(anchorSnapshot()); }
  function restoreAnchorsFromData(list) {
    anchors.forEach(function (a) {
      if (a.el) a.el.classList.remove("dpb-pin-target");
    });
    resolvedSet = {};
    anchors = (list || []).map(function (p) {
      var el = null;
      try {
        if (p.selector && String(p.selector).charAt(0) !== "@") el = document.querySelector(p.selector);
      } catch (e) {}
      var a = { selector: p.selector, label: p.label, comment: p.comment, tag: p.tag, el: el };
      if (p.dom_tag) a.dom_tag = p.dom_tag;
      if (p.points) a.points = p.points;
      if (p.rect) a.rect = p.rect;
      if (p.binding) a.binding = p.binding;
      if (p.stateReceiptId) a.stateReceiptId = p.stateReceiptId;
      if (p.geometry) a.geometry = p.geometry;
      if (p.anchorId) a.anchorId = p.anchorId;
      if (p.resolved) resolvedSet[p.selector] = true;
      return a;
    }).filter(function (a) { return a && a.selector && String(a.selector).trim() !== ""; });
    anchors.forEach(function (a) { if (a.el) a.el.classList.add("dpb-pin-target"); });
  }
  function undo() {
    if (!historyStack.length) return;
    var prev = null;
    try { prev = JSON.parse(historyStack.pop()); } catch (e) { return; }
    redoStack.push(anchorSnapshot());
    restoreAnchorsFromData(prev);
    render();
    sceneNotifyContentChanged();
  }
  function redo() {
    if (!redoStack.length) return;
    var next = null;
    try { next = JSON.parse(redoStack.pop()); } catch (e) { return; }
    historyStack.push(anchorSnapshot());
    restoreAnchorsFromData(next);
    render();
    sceneNotifyContentChanged();
  }
  document.getElementById("dpb-undo-btn").addEventListener("click", function () { undo(); });

  // ---- draft persistence (wayfinder 07) ----
  function saveDraft() {
    if (!DRAFT_KEY) return;
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify({
        feedback: field ? field.value : "",
        anchors: JSON.parse(anchorSnapshot()),
      }));
    } catch (e) { /* quota / private-mode: draft is best-effort */ }
  }
  function loadDraft() {
    if (!DRAFT_KEY) return;
    var raw = null;
    try { raw = localStorage.getItem(DRAFT_KEY); } catch (e) { return; }
    if (!raw) return;
    var data = null;
    try { data = JSON.parse(raw); } catch (e) { return; }
    if (!data || typeof data !== "object") return;
    if (typeof data.feedback === "string" && field) field.value = data.feedback;
    if (Array.isArray(data.anchors)) {
      restoreAnchorsFromData(data.anchors);
      render();
    }
  }
  function clearDraft() {
    if (!DRAFT_KEY) return;
    try { localStorage.removeItem(DRAFT_KEY); } catch (e) {}
  }
  function syncHidden() {
    // Must carry the same fields anchorSnapshot() keeps: this is the channel
    // the decision is submitted through, and a field present in the undo
    // snapshot but absent here is silently lost at submit time.
    hidden.value = JSON.stringify(anchors.map(function (a) {
      var o = { selector: a.selector, label: a.label, comment: a.comment, tag: a.tag };
      if (a.dom_tag) o.dom_tag = a.dom_tag;
      if (a.points) o.points = a.points;
      if (a.rect) o.rect = a.rect;
      if (resolvedSet[a.selector]) o.resolved = true;
      return o;
    }));
  }
  // Draft writes are synchronous (wayfinder 07 semantics): a debounced save
  // races quick fill-then-reload, and an unload flush would re-persist state
  // the caller just cleared.
  function scheduleDraft() { saveDraft(); }
  if (field) field.addEventListener("input", scheduleDraft);

  // ---- labels ----
  function labelFor(el) {
    var txt = (el.innerText || el.getAttribute("aria-label") || "").trim();
    if (txt) txt = txt.replace(/\s+/g, " ").slice(0, 18);
    var name = el.tagName.toLowerCase();
    return txt ? name + " " + txt : name;
  }
  function labelForTag(tag, selector) {
    var parts = String(selector || "").split(/\s*>\s*/);
    var leaf = parts.length ? parts[parts.length - 1] : String(selector || "");
    if (leaf.charAt(0) === "#") return leaf;
    return (tag || "element") + " " + leaf;
  }

  // ---- float bubbles (same-doc element pins) ----
  var floatMap = {};
  function ensureFloatRoot() { return floatRoot; }
  function removeBubble(sel) {
    var b = floatMap[sel];
    if (b && b.parentNode) b.parentNode.removeChild(b);
    delete floatMap[sel];
  }
  function ensureBubble(a, idx) {
    if (!a.el) return;
    var rootEl = ensureFloatRoot();
    if (!rootEl) return;
    var bubble = floatMap[a.selector];
    if (!bubble) {
      bubble = document.createElement("div");
      bubble.className = "dpb-float";
      bubble.innerHTML = '<span class="dpb-float-n"></span><span class="dpb-float-note"></span>';
      rootEl.appendChild(bubble);
      floatMap[a.selector] = bubble;
    }
    var nEl = bubble.querySelector(".dpb-float-n");
    if (nEl) nEl.textContent = String(idx + 1);
    bubble.classList.toggle("dpb-active", idx === activeIdx);
    var noteEl = bubble.querySelector(".dpb-float-note");
    if (noteEl) noteEl.textContent = a.comment || "";
  }
  function positionFloat(a, idx) {
    if (!a.el || !a.el.isConnected) { removeBubble(a.selector); return; }
    var bubble = floatMap[a.selector];
    if (!bubble) return;
    var rect = a.el.getBoundingClientRect();
    var bw = bubble.offsetWidth || 220;
    var top = window.scrollY + rect.top;
    var maxTop = window.scrollY + window.innerHeight - 60;
    bubble.style.top = Math.min(top, maxTop) + "px";
    if (rect.right + 8 + bw <= window.innerWidth) {
      bubble.style.left = (window.scrollX + rect.right + 8) + "px";
    } else if (rect.left - 8 - bw >= 0) {
      bubble.style.left = (window.scrollX + rect.left - bw - 8) + "px";
    } else {
      bubble.style.left = (window.scrollX + Math.max(12, Math.min(rect.left, window.innerWidth - bw - 12))) + "px";
    }
  }
  var repositionTick = false;
  function repositionAll() {
    if (repositionTick) return;
    repositionTick = true;
    window.requestAnimationFrame(function () {
      repositionTick = false;
      anchors.forEach(positionFloat);
    });
  }
  window.addEventListener("scroll", repositionAll, true);
  window.addEventListener("resize", function () { repositionAll(); sizeDrawLayer(); renderDrawStrokes(); });

  // ---- draw layer (artboard-local strokes + free pins) ----
  function sizeDrawLayer() {
    if (!drawLayer) return;
    var w = artboard.offsetWidth || VP_WIDTHS[viewport];
    var h = artboard.offsetHeight || 720;
    drawLayer.setAttribute("width", String(w));
    drawLayer.setAttribute("height", String(h));
    drawLayer.setAttribute("viewBox", "0 0 " + w + " " + h);
  }
  function drawPathD(points) {
    return DPBUI.pure.drawPathD(points);
  }
  function renderDrawStrokes() {
    var items = anchors.filter(function (a) { return (a.tag === "draw" && a.points) || (a.tag === "box" && a.rect); });
    var stale = drawLayer.querySelectorAll(".dpb-draw-path, .dpb-draw-badge, .dpb-draw-live, .dpb-box-rect, .dpb-box-badge, .dpb-box-live");
    if (!items.length && !stale.length) return;
    sizeDrawLayer();
    for (var i = 0; i < stale.length; i++) stale[i].remove();
    anchors.forEach(function (a, idx) {
      if (a.tag === "box" && a.rect) {
        var rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        rect.setAttribute("x", String(a.rect.x));
        rect.setAttribute("y", String(a.rect.y));
        rect.setAttribute("width", String(a.rect.width));
        rect.setAttribute("height", String(a.rect.height));
        rect.setAttribute("rx", "4");
        rect.setAttribute("class", "dpb-box-rect");
        drawLayer.appendChild(rect);
        var bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        bg.setAttribute("x", String(Math.max(0, Number(a.rect.x) - 1)));
        bg.setAttribute("y", String(Math.max(0, Number(a.rect.y) - 22)));
        bg.setAttribute("width", "28");
        bg.setAttribute("height", "18");
        bg.setAttribute("rx", "9");
        var text = document.createElementNS("http://www.w3.org/2000/svg", "text");
        text.setAttribute("x", String(Math.max(0, Number(a.rect.x) + 13)));
        text.setAttribute("y", String(Math.max(14, Number(a.rect.y) - 9)));
        text.setAttribute("text-anchor", "middle");
        text.setAttribute("dy", "3.2");
        text.textContent = String(idx + 1);
        var badge = document.createElementNS("http://www.w3.org/2000/svg", "g");
        badge.setAttribute("class", "dpb-box-badge");
        badge.appendChild(bg); badge.appendChild(text);
        drawLayer.appendChild(badge);
        return;
      }
      if (a.tag !== "draw" || !a.points) return;
      var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", DPBUI.pure.drawPathD(a.points));
      path.setAttribute("class", "dpb-draw-path");
      drawLayer.appendChild(path);
      var p0 = a.points[0];
      DPBUI.pure.buildDrawBadge(drawLayer, "dpb-draw-badge", p0[0], p0[1], idx + 1);
    });
  }
  function renderFreePins() {
    if (!pinsLayer) return;
    pinsLayer.innerHTML = "";
    anchors.forEach(function (a, idx) {
      if (!a.points || a.tag === "draw") return;
      var p0 = a.points[0];
      var pin = document.createElement("div");
      pin.className = "dpb-free-pin"
        + (resolvedSet[a.selector] ? " dpb-resolved" : "")
        + (idx === activeIdx ? " dpb-active" : "")
        + (a.__fresh ? " dpb-pin-drop" : "");
      pin.textContent = String(idx + 1);
      pin.style.left = p0[0] + "px";
      pin.style.top = p0[1] + "px";
      if (a.__fresh) clearEntranceClass(pin, "dpb-pin-drop");
      pin.addEventListener("click", function (e) {
        e.stopPropagation();
        focusAnchor(idx);
      });
      pinsLayer.appendChild(pin);
    });
  }

  function cancelLiveStroke() {
    livePts = null;
    if (livePathEl && livePathEl.parentNode) livePathEl.parentNode.removeChild(livePathEl);
    livePathEl = null;
  }
  function cancelLiveBox() {
    liveBoxStart = null;
    if (liveBoxEl && liveBoxEl.parentNode) liveBoxEl.parentNode.removeChild(liveBoxEl);
    liveBoxEl = null;
  }
  function clearRuler() {
    rulerPinnedPoint = null;
    if (!drawLayer) return;
    var stale = drawLayer.querySelectorAll(".dpb-ruler-hover, .dpb-ruler-badge, .dpb-ruler-line, .dpb-ruler-point");
    for (var i = 0; i < stale.length; i++) stale[i].remove();
  }
  function artboardElementAt(e) {
    if (!drawLayer) return null;
    var prior = drawLayer.style.pointerEvents;
    drawLayer.style.pointerEvents = "none";
    var el = document.elementFromPoint(e.clientX, e.clientY);
    drawLayer.style.pointerEvents = prior;
    if (!el || !el.closest || !el.closest("#dpb-artboard-inner")) return null;
    return el;
  }
  function rectForElement(el) {
    var r = el.getBoundingClientRect();
    var ar = artboard.getBoundingClientRect();
    return {
      x: Math.round(((r.left - ar.left) / zoom) * 10) / 10,
      y: Math.round(((r.top - ar.top) / zoom) * 10) / 10,
      width: Math.round((r.width / zoom) * 10) / 10,
      height: Math.round((r.height / zoom) * 10) / 10,
    };
  }
  function drawBadge(x, y, text, className) {
    var g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    g.setAttribute("class", className || "dpb-ruler-badge");
    var label = String(text || "");
    var w = Math.max(34, label.length * 7 + 12);
    var bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    bg.setAttribute("x", String(Math.max(0, x)));
    bg.setAttribute("y", String(Math.max(0, y)));
    bg.setAttribute("width", String(w));
    bg.setAttribute("height", "18");
    bg.setAttribute("rx", "9");
    var t = document.createElementNS("http://www.w3.org/2000/svg", "text");
    t.setAttribute("x", String(Math.max(0, x) + w / 2));
    t.setAttribute("y", String(Math.max(14, y + 11)));
    t.setAttribute("text-anchor", "middle");
    t.setAttribute("dy", "3.2");
    t.textContent = label;
    g.appendChild(bg); g.appendChild(t);
    drawLayer.appendChild(g);
    return g;
  }
  function renderRulerHover(e) {
    var stale = drawLayer.querySelectorAll(".dpb-ruler-hover, .dpb-ruler-badge.is-hover");
    for (var i = 0; i < stale.length; i++) stale[i].remove();
    var el = artboardElementAt(e);
    if (!el) return;
    var rect = rectForElement(el);
    if (rect.width <= 0 || rect.height <= 0) return;
    var r = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    r.setAttribute("x", String(rect.x));
    r.setAttribute("y", String(rect.y));
    r.setAttribute("width", String(rect.width));
    r.setAttribute("height", String(rect.height));
    r.setAttribute("rx", "4");
    r.setAttribute("class", "dpb-ruler-hover");
    drawLayer.appendChild(r);
    drawBadge(rect.x + 6, Math.max(0, rect.y - 24), rulerLabel("ruler_size", {
      w: Math.round(rect.width), h: Math.round(rect.height),
    }), "dpb-ruler-badge is-hover");
  }
  function renderRulerLine(a, b) {
    var stale = drawLayer.querySelectorAll(".dpb-ruler-line, .dpb-ruler-point, .dpb-ruler-badge.is-line");
    for (var i = 0; i < stale.length; i++) stale[i].remove();
    var line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    line.setAttribute("x1", String(a[0])); line.setAttribute("y1", String(a[1]));
    line.setAttribute("x2", String(b[0])); line.setAttribute("y2", String(b[1]));
    line.setAttribute("class", "dpb-ruler-line");
    drawLayer.appendChild(line);
    [a, b].forEach(function (p) {
      var c = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      c.setAttribute("cx", String(p[0])); c.setAttribute("cy", String(p[1]));
      c.setAttribute("r", "4"); c.setAttribute("class", "dpb-ruler-point");
      drawLayer.appendChild(c);
    });
    var dx = b[0] - a[0], dy = b[1] - a[1];
    var d = Math.round(Math.sqrt(dx * dx + dy * dy));
    drawBadge((a[0] + b[0]) / 2 + 6, (a[1] + b[1]) / 2 - 24, rulerLabel("ruler_distance", { d: d }), "dpb-ruler-badge is-line");
  }

  drawLayer.addEventListener("pointerdown", function (e) {
    if (tool !== "box" || mode !== "annotate") return;
    e.preventDefault();
    liveBoxStart = toArtboardPoint(e);
    liveBoxEl = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    liveBoxEl.setAttribute("class", "dpb-box-rect dpb-box-live");
    liveBoxEl.setAttribute("rx", "4");
    drawLayer.appendChild(liveBoxEl);
    try { drawLayer.setPointerCapture(e.pointerId); } catch (err) {}
  });
  drawLayer.addEventListener("pointermove", function (e) {
    if (tool === "ruler" && mode === "annotate") renderRulerHover(e);
    if (tool !== "box" || !liveBoxStart || !liveBoxEl) return;
    e.preventDefault();
    var rect = normalRect(liveBoxStart, toArtboardPoint(e));
    liveBoxEl.setAttribute("x", String(rect.x));
    liveBoxEl.setAttribute("y", String(rect.y));
    liveBoxEl.setAttribute("width", String(rect.width));
    liveBoxEl.setAttribute("height", String(rect.height));
  });
  drawLayer.addEventListener("pointerup", function (e) {
    if (tool !== "box" || !liveBoxStart) return;
    e.preventDefault();
    var rect = normalRect(liveBoxStart, toArtboardPoint(e));
    cancelLiveBox();
    addBoxAnchor(rect);
  });
  drawLayer.addEventListener("pointerleave", function () {
    if (tool === "ruler") {
      var stale = drawLayer.querySelectorAll(".dpb-ruler-hover, .dpb-ruler-badge.is-hover");
      for (var i = 0; i < stale.length; i++) stale[i].remove();
    }
  });
  function rulerEventInArtboard(e) {
    var r = artboard.getBoundingClientRect();
    return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
  }
  document.addEventListener("mousemove", function (e) {
    if (tool !== "ruler" || mode !== "annotate" || protoFrame()) return;
    if (!rulerEventInArtboard(e)) return;
    renderRulerHover(e);
  }, true);
  document.addEventListener("pointerup", function (e) {
    if (tool !== "ruler" || mode !== "annotate" || protoFrame()) return;
    if (!rulerEventInArtboard(e)) return;
    e.preventDefault();
    e.stopPropagation();
    var pt = toArtboardPoint(e);
    if (!rulerPinnedPoint) {
      rulerPinnedPoint = pt;
      renderRulerLine(pt, pt);
    } else {
      renderRulerLine(rulerPinnedPoint, pt);
      rulerPinnedPoint = null;
    }
  }, true);
  drawLayer.addEventListener("pointerdown", function (e) {
    if (tool !== "draw" || mode !== "annotate") return;
    e.preventDefault();
    livePts = [toArtboardPoint(e)];
    livePathEl = document.createElementNS("http://www.w3.org/2000/svg", "path");
    livePathEl.setAttribute("class", "dpb-draw-path dpb-draw-live");
    drawLayer.appendChild(livePathEl);
    try { drawLayer.setPointerCapture(e.pointerId); } catch (err) {}
  });
  drawLayer.addEventListener("pointermove", function (e) {
    if (tool !== "draw" || !livePts) return;
    e.preventDefault();
    livePts.push(toArtboardPoint(e));
    if (livePathEl) livePathEl.setAttribute("d", drawPathD(livePts));
  });
  drawLayer.addEventListener("pointerup", function (e) {
    if (tool !== "draw" || !livePts) return;
    e.preventDefault();
    var pts = livePts;
    cancelLiveStroke();
    addDrawAnchor(pts);
  });
  drawLayer.addEventListener("pointercancel", function () { cancelLiveStroke(); cancelLiveBox(); });

  // free pin: click on the canvas/viewport chrome while select tool is on
  canvas.addEventListener("click", function (e) {
    if (tool !== "select" || mode !== "annotate") return;
    if (e.target.closest && e.target.closest(
      "#dpb-header, #dpb-toolbar, #dpb-inspector, #dpb-reopen-tab, .dpb-modal-scrim, .dpb-toasts, .dpb-coachmark, .dpb-anno-popover"
    )) return;
    if (e.target !== canvas && e.target !== wrap && !wrap.contains(e.target)) return;
    var pt = toArtboardPoint(e);
    addFreePinAnchor(pt);
  });

  // Geometry tools (draw/box/free pin) stage their shape into a draft and
  // open the same in-context popover; the anchor lands on Enter.
  function stageDraft(kind, geometry, anchorRect) {
    openDraft({ kind: kind, geometry: geometry, rect: anchorRect });
  }

  function stageDraft(kind, geometry, anchorRect, meta) {
    var draft = { kind: kind, geometry: geometry, rect: anchorRect };
    if (meta) {
      if (meta.viewport) draft.viewport = meta.viewport;
      if (meta.scroll) draft.scroll = meta.scroll;
    }
    openDraft(draft);
  }

  function addDrawAnchor(points, meta) {
    if (!points || points.length < 4) return;
    var r = artboard.getBoundingClientRect();
    var p0 = points[0];
    stageDraft("draw", points, {
      x: r.left + p0[0] * zoom,
      y: r.top + p0[1] * zoom,
      w: 24, h: 24,
    }, meta);
  }
  function addBoxAnchor(rect) {
    if (!rect || rect.width < 4 || rect.height < 4) return;
    var r = artboard.getBoundingClientRect();
    stageDraft("box", rect, {
      x: r.left + rect.x * zoom,
      y: r.top + rect.y * zoom,
      w: rect.width * zoom, h: rect.height * zoom,
    });
  }
  function addFreePinAnchor(pt) {
    var r = artboard.getBoundingClientRect();
    stageDraft("pin", pt, {
      x: r.left + pt[0] * zoom,
      y: r.top + pt[1] * zoom,
      w: 28, h: 28,
    });
  }

  // ---- in-context draft popover (two-phase anchor commit) ----
  // The popover exists only while a draft is unsaved; anchors enter the list
  // exclusively via saveDraftAnchor() with a non-empty comment, so an empty
  // anchor can never reach the ADR-0008 floor (frontend mirror or server).
  var annoPopover = document.getElementById("dpb-anno-popover");
  var annoInput = document.getElementById("dpb-anno-input");
  var annoSel = document.getElementById("dpb-anno-sel");
  var annoN = document.getElementById("dpb-anno-n");
  var annoFloorHint = document.getElementById("dpb-anno-floor-hint");
  var draftState = null;  // {kind, selector, label, el?, geometry?, rect}

  function draftPopoverOpen() { return !!draftState; }

  function positionDraftPopover() {
    if (!draftState || !annoPopover) return;
    var rect = draftState.rect;
    if (!annoPopover.offsetWidth) return;  // hidden
    var pw = annoPopover.offsetWidth || 280;
    var ph = annoPopover.offsetHeight || 140;
    var margin = 8;
    var x, y;
    if (!rect) {
      var cr = canvas.getBoundingClientRect();
      x = cr.left + cr.width / 2 - pw / 2;
      y = cr.top + cr.height / 2 - ph / 2;
    } else {
      // R3: 4-quadrant flip — prefer right of the element, else left, else
      // clamp horizontally; below the element, else above, else clamp.
      if (rect.x + rect.w + margin + pw <= window.innerWidth - margin) {
        x = rect.x + rect.w + margin;
      } else if (rect.x - margin - pw >= margin) {
        x = rect.x - margin - pw;
      } else {
        x = Math.max(margin, Math.min(rect.x, window.innerWidth - pw - margin));
      }
      if (rect.y + rect.h + margin + ph <= window.innerHeight - margin) {
        y = rect.y + rect.h + margin;
      } else if (rect.y - margin - ph >= 0) {
        y = rect.y - margin - ph;
      } else {
        y = Math.max(margin, Math.min(rect.y, window.innerHeight - ph - margin));
      }
    }
    annoPopover.style.left = Math.round(x) + "px";
    annoPopover.style.top = Math.round(y) + "px";
  }

  function openDraft(draft) {
    // A pending draft is replaced (never committed) by the next pick —
    // empty drafts self-destruct instead of piling up ghost anchors.
    cancelDraft(false);
    draftState = draft;
    annoPopover.hidden = false;
    annoPopover.setAttribute("data-theme", DPBUI.theme.current());
    annoSel.textContent = draft.selector || "";
    annoSel.title = draft.selector || "";
    annoN.textContent = String(anchors.length + 1);
    annoFloorHint.textContent = "";
    Array.prototype.forEach.call(document.querySelectorAll("#dpb-anno-tags .dpb-tag"), function (b) {
      b.classList.toggle("is-on", (b.getAttribute("data-tag") || "copy") === activeTag);
    });
    annoInput.value = "";
    positionDraftPopover();
    annoInput.focus();
    announce(tt("popover_aria"));
  }

  function sceneGeometryForDraft(d) {
    var vp = (d.viewport && d.viewport.width && d.viewport.height)
      ? { width: Number(d.viewport.width), height: Number(d.viewport.height),
          dpr: Number(d.viewport.dpr) || 1 }
      : { width: artboard.clientWidth || 1024,
          height: artboard.clientHeight || 720,
          dpr: window.devicePixelRatio || 1 };
    var scroll = (d.scroll && typeof d.scroll.x === "number")
      ? { x: Number(d.scroll.x), y: Number(d.scroll.y) } : { x: 0, y: 0 };
    var rect;
    var points = null;
    if (d.kind === "element" && d.framePoints) {
      rect = {
        x: Number(d.framePoints.x) || 0,
        y: Number(d.framePoints.y) || 0,
        width: Number(d.framePoints.w) || 0,
        height: Number(d.framePoints.h) || 0,
      };
    } else if (d.kind === "box") {
      rect = {
        x: Number(d.geometry.x) || 0,
        y: Number(d.geometry.y) || 0,
        width: Number(d.geometry.width) || 0,
        height: Number(d.geometry.height) || 0,
      };
    } else if (d.kind === "draw") {
      points = (d.geometry || []).map(function (p) {
        return [Number(p[0]) || 0, Number(p[1]) || 0];
      });
      var xs = points.map(function (p) { return p[0]; });
      var ys = points.map(function (p) { return p[1]; });
      var minX = Math.min.apply(null, xs), maxX = Math.max.apply(null, xs);
      var minY = Math.min.apply(null, ys), maxY = Math.max.apply(null, ys);
      rect = { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
    } else {
      var pt = d.geometry || [0, 0];
      points = [[Number(pt[0]) || 0, Number(pt[1]) || 0]];
      rect = { x: (Number(pt[0]) || 0) - 12, y: (Number(pt[1]) || 0) - 12,
               width: 24, height: 24 };
    }
    rect.width = Math.max(1, rect.width);
    rect.height = Math.max(1, rect.height);
    var geometry = {
      rect: rect,
      coordinateSpace: "frame-viewport-css-px",
      viewport: vp,
      scroll: scroll,
      shellScale: zoom || 1,
    };
    if (points && points.length) geometry.points = points;
    return geometry;
  }

  function saveDraftAnchor() {
    if (!draftState) return true;
    var text = annoInput.value.trim();
    if (!text) {
      // Empty save attempt: nudge, don't commit (no ghost anchor).
      annoFloorHint.textContent = tt("anchor_placeholder");
      annoInput.classList.remove("is-shaking");
      void annoInput.offsetWidth;
      annoInput.classList.add("is-shaking");
      return false;
    }
    var d = draftState;
    var seq = anchors.length + 1;
    var anchor;
    if (d.kind === "element") {
      anchor = {
        selector: d.selector,
        label: d.label,
        comment: text,
        tag: activeTag,
      };
      // The chip category goes to `tag` for the rail chip; the DOM tag rides
      // along as `dom_tag` so the server's v2 reconnect hint (features.tag)
      // keeps pointing at the real element kind.
      if (d.domTag) anchor.dom_tag = d.domTag;
      if (d.el && d.el.isConnected) {
        anchor.el = d.el;
        d.el.classList.add("dpb-pin-target");
      }
    } else if (d.kind === "draw") {
      drawSeq += 1;
      anchor = {
        selector: "@draw-" + drawSeq,
        label: ttN("draw_label", seq),
        comment: text,
        tag: "draw",
        points: d.geometry,
      };
    } else if (d.kind === "box") {
      boxSeq += 1;
      anchor = {
        selector: "@box-" + boxSeq,
        label: ttN("box_label", seq),
        comment: text,
        tag: "box",
        rect: d.geometry,
      };
    } else {
      freePinSeq += 1;
      anchor = {
        selector: "@pin-" + freePinSeq,
        label: ttN("toast_pin_added", seq),
        comment: text,
        tag: "pin",
        points: [d.geometry],
      };
    }
    if (typeof window.DPB_SCENE_CAPTURE === "function") {
      // Scene collection: the anchor is only recorded after the bridge proves
      // the declared state is still live. A blocked/invalid epoch drops the
      // draft instead of filing it under stale credit.
      anchor.geometry = sceneGeometryForDraft(d);
      hideDraftPopover();
      draftState = null;
      window.DPB_SCENE_CAPTURE(anchor, function (ok, errorText) {
        if (!ok) {
          var message = errorText || tt("scene_receipt_failed");
          announce(message);
          toast(message, { error: true });
          try { canvas.focus({ preventScroll: true }); } catch (e) { canvas.focus(); }
          return;
        }
        pushHistory();
        anchors.push(markFresh(anchor));
        hideCoachmark(true);
        render();
        // A new anchor changes the review content: bump the scene revision
        // and revoke an older inspection (P-18).
        sceneNotifyContentChanged();
        try { canvas.focus({ preventScroll: true }); } catch (e) { canvas.focus(); }
      });
      return true;
    }
    pushHistory();  // one snapshot per create+type+Enter (R4 undo granularity)
    anchors.push(markFresh(anchor));
    hideCoachmark(true);  // R9: the first created anchor dismisses the coachmark
    hideDraftPopover();
    draftState = null;
    render();
    // R4: focus returns to the canvas; the pick channel stays on so the next
    // click opens a fresh bubble immediately.
    try { canvas.focus({ preventScroll: true }); } catch (e) { canvas.focus(); }
    sceneNotifyContentChanged();
    return true;
  }

  function cancelDraft(refocus) {
    if (!draftState) return;
    draftState = null;
    hideDraftPopover();
    // Re-echo the anchor list: the bridge highlights the clicked iframe
    // element at click time; a cancelled draft must clear that highlight.
    syncAnchorsToFrame();
    if (refocus) { try { canvas.focus({ preventScroll: true }); } catch (e) { canvas.focus(); } }
  }

  function hideDraftPopover() {
    if (!annoPopover) return;
    annoPopover.hidden = true;
    if (annoInput) {
      annoInput.value = "";
      annoInput.classList.remove("is-shaking");
    }
  }

  if (annoInput) {
    annoInput.addEventListener("keydown", function (e) {
      // R2: an IME's Enter commits composition, never the draft.
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        e.stopPropagation();
        saveDraftAnchor();
      } else if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        cancelDraft(true);
      }
      // Ctrl/Cmd+Enter falls through to the global approve channel.
    });
  }
  // The popover is a role=dialog — Tab cycles its own controls
  // (textarea ↔ tag buttons) instead of escaping to background chrome.
  // Esc is handled per-target (input) or by the global keymap (tag buttons),
  // and both paths return focus to the canvas via cancelDraft(true).
  if (annoPopover) {
    annoPopover.addEventListener("keydown", function (e) {
      if (e.key !== "Tab" || !draftPopoverOpen()) return;
      var items = [annoInput].concat(
        Array.prototype.slice.call(document.querySelectorAll("#dpb-anno-tags .dpb-tag"))
      ).filter(function (el) { return el && !el.disabled; });
      if (!items.length) { e.preventDefault(); return; }
      var idx = items.indexOf(document.activeElement);
      var dir = e.shiftKey ? -1 : 1;
      e.preventDefault();
      items[(idx + dir + items.length) % items.length].focus();
    });
  }
  Array.prototype.forEach.call(document.querySelectorAll("#dpb-anno-tags .dpb-tag"), function (b) {
    b.addEventListener("click", function () {
      activeTag = b.getAttribute("data-tag") || "copy";
      Array.prototype.forEach.call(document.querySelectorAll("#dpb-anno-tags .dpb-tag"), function (x) {
        x.classList.toggle("is-on", x === b);
      });
      annoInput.focus();
    });
  });
  // Panning/zooming invalidates the draft's screen position — drop the draft
  // rather than pinning text to a stale anchor point.
  canvas.addEventListener("wheel", function () { if (draftState) cancelDraft(false); }, { passive: true });
  if (annoPopover) {
    window.addEventListener("resize", function () { if (draftState) positionDraftPopover(); });
  }

  // ---- bridge messages ----
  window.addEventListener("message", function (e) {
    var srcFrame = protoFrame();
    if (!srcFrame || e.source !== srcFrame.contentWindow) return;
    var data = e.data;
    if (!data) return;
    if (data.dpbPinHello) {
      syncPinToFrame();
      syncDrawToFrame();
      syncRulerToFrame();
      syncAnchorsToFrame();
      return;
    }
    if (data.dpbDrawStroke) {
      if (tool !== "draw") return;
      var pts = data.dpbDrawStroke.points;
      if (!Array.isArray(pts) || pts.length < 4) return;
      addDrawAnchor(pts.map(function (p) {
        return [Number(p && p[0]) || 0, Number(p && p[1]) || 0];
      }), {
        viewport: data.dpbDrawStroke.viewport,
        scroll: data.dpbDrawStroke.scroll,
        points: pts,
      });
      return;
    }
    if (!pinOn) return;
    if (!data.dpbPinAnchor) return;
    // While the scene visual editor is open, a click selects the element for
    // style editing; it must not also open an annotation draft that would
    // block the collection's confirm preflight. Legacy visual editing keeps
    // its annotation flow.
    if (window.DPB_SCENE_SET && visualPanel && !visualPanel.hidden) {
      const visualTabEl = document.getElementById("dpb-tab-visual");
      if (visualTabEl && visualTabEl.getAttribute("aria-selected") === "true") {
        return;
      }
    }
    var a = data.dpbPinAnchor;
    var selector = String(a.selector || "");
    var tag = String(a.tag || "").toLowerCase();
    if (!selector) return;
    for (var i = 0; i < anchors.length; i++) {
      if (anchors[i].selector === selector) {
        postToFrame({ dpbPinFlash: { selector: selector } });
        announce(ttN("duplicate_anchor", i + 1));
        return;
      }
    }
    // Cross-origin draft: the bridge reports the element rect in iframe
    // viewport coords; the iframe fills the artboard 1:1, so screen coords
    // are artboardRect.left + x * zoom (artboard rect already carries the
    // wrap's translate+scale transform).
    var r = artboard.getBoundingClientRect();
    var rect = (a.rect && typeof a.rect.x === "number")
      ? {
          x: r.left + Number(a.rect.x) * zoom,
          y: r.top + Number(a.rect.y) * zoom,
          w: Number(a.rect.w || 0) * zoom,
          h: Number(a.rect.h || 0) * zoom,
        }
      : null;
    openDraft({
      kind: "element",
      selector: selector,
      label: labelForTag(tag, selector),
      domTag: tag || "",
      rect: rect,
      viewport: a.viewport,
      scroll: a.scroll,
      framePoints: a.rect,
    });
  });

  /* DPB_REVIEW_INSERT */

  // ---- scene collection controller (T-173) ----
  // Owns scene navigation, activation receipts, the state epoch and the
  // explicit inspection credit. The server remains the only owner of
  // coverage/floor decisions and durable writes; this shell never asserts
  // "passed", it only reports what the bridge observed and what the user
  // explicitly marked. A blocked or invalidated epoch stops capture and check
  // credit until a fresh activation succeeds.
  (function () {
    var cfg = window.DPB_SCENE_SET;
    if (!cfg) return;
    var reviewField = document.getElementById("dpb-scene-review-json");
    var checkBtn = document.getElementById("dpb-scene-check");
    var feedbackInput = document.getElementById("dpb-scene-feedback");
    var reactivateBtn = document.getElementById("dpb-scene-reactivate");
    var cancelNavBtn = document.getElementById("dpb-scene-cancel-nav");
    var statusEl = document.getElementById("dpb-scene-status");
    var coverageEl = document.getElementById("dpb-scene-coverage");
    var dirButtons = Array.prototype.slice.call(
      document.querySelectorAll(".dpb-scene-dir")
    );
    var sceneButtons = Array.prototype.slice.call(
      document.querySelectorAll(".dpb-scene-btn")
    );
    var directions = cfg.directions || [];
    var defs = {};
    var records = {};
    var selectedDirectionId = null;
    var currentSceneId = cfg.initialSceneId;
    var phase = "inactive";
    var currentFrame = null;
    var pendingActivation = null;
    var pendingStates = {};
    var pendingReplays = {};
    var navigationIntent = null;
    var stateSeq = 0;
    var replaySeq = 0;
    var anchorSeq = 0;
    var submitInFlight = false;
    var feedbackDirty = false;
    var restoreInspectorTimer = null;

    function fill(key, values) {
      var text = String(tt(key));
      Object.keys(values || {}).forEach(function (name) {
        text = text.split("{" + name + "}").join(String(values[name]));
      });
      return text;
    }
    function sceneMessage(key, values) { return fill(key, values); }
    function announceScene(key, values) {
      var text = fill(key, values);
      announce(text);
      return text;
    }
    function blockScene(rec, key, values, code) {
      rec.phase = "blocked";
      rec.inspection = null;
      rec.error = fill(key, values);
      rec.errors.push({
        code: code || "scene-error",
        sceneId: rec.def.id,
        requestId: "",
        reason: rec.error,
        retryable: true,
      });
      if (rec.def.id === currentSceneId) phase = "blocked";
      updateSceneUI();
      syncPinToFrame();
      announce(rec.error);
      toast(rec.error, { error: true });
    }
    function newActivationId() {
      var parts = new Uint8Array(16);
      try { crypto.getRandomValues(parts); } catch (e) {
        for (var i = 0; i < parts.length; i++) parts[i] = Math.floor(Math.random() * 256);
      }
      var out = "";
      for (var j = 0; j < parts.length; j++) {
        out += ("0" + parts[j].toString(16)).slice(-2);
      }
      return out;
    }
    function sourceFor(def) {
      var list = cfg.sources || [];
      for (var i = 0; i < list.length; i++) {
        if (list[i].sourceId === def.sourceId) return list[i];
      }
      return null;
    }
    function makeBinding(def, activationId) {
      return {
        setId: cfg.setId,
        revision: cfg.revision,
        setDigest: cfg.setDigest,
        round: cfg.round,
        sceneId: def.id,
        sourceId: def.sourceId,
        sourceHash: def.sourceHash || "",
        routeUrl: def.routeUrl || "",
        activationId: activationId
      };
    }
    function sameBinding(a, b) {
      if (!a || !b) return false;
      var keys = ["setId", "revision", "setDigest", "round", "sceneId",
        "sourceId", "sourceHash", "routeUrl", "activationId"];
      for (var i = 0; i < keys.length; i++) {
        if (String(a[keys[i]] == null ? "" : a[keys[i]]) !==
            String(b[keys[i]] == null ? "" : b[keys[i]])) return false;
      }
      return true;
    }
    function postScene(message, frame) {
      frame = frame || currentFrame;
      if (!frame || !frame.contentWindow) return;
      try {
        frame.contentWindow.postMessage({ dpbScene: message }, "*");
      } catch (e) {}
    }
    // Who performed the mark-check. A page driven by an automated harness declares
// itself through ``DPB_SCENE_ACTOR``; everything else is a real user action.
// The actor never changes authority, only whether the record claims human
// acceptance (spec 182/F47).
    function inspectionActor() {
      return window.DPB_SCENE_ACTOR === "test" ? "test" : "user";
    }
    function createRecord(def) {
      return {
        def: def,
        phase: "inactive",
        binding: null,
        epoch: 0,
        receipts: [],
        stateReceipts: [],
        invalidations: [],
        leaveReceipts: [],
        inspection: null,
        reviewRevision: 0,
        feedback: [],
        feedbackText: "",
        anchors: [],
        resolvedSet: {},
        visited: false,
        error: "",
        errors: [],
        inspectPending: false,
        visualBatches: [],
        replayReceipts: [],
        wrapperLive: {},
        segmentSeq: 0,
        lastVisualCount: 0,
        lastVisualSignature: ""
      };
    }
    function busyPhase() {
      return phase === "activating" || phase === "settling";
    }

    // ---- scene edit settlement (T-174) ----
    function requestStateAsync(rec, purpose) {
      return new Promise(function (resolve) {
        requestState(rec, purpose, function (res) { resolve(res); });
      });
    }
    function wrapperIsLive(rec, wrapper) {
      return rec.wrapperLive[wrapper.wrapperHash] !== false;
    }
    function liveWrappers(rec) {
      return (rec.visualBatches || []).filter(function (wrapper) {
        return wrapperIsLive(rec, wrapper);
      });
    }
    function setEditorContext(rec) {
      var source = sourceFor(rec.def);
      var frameRoute = rec.def.routeUrl || "";
      if (!frameRoute && source && source.frameUrl) {
        try { frameRoute = new URL(source.frameUrl, window.location.href).href; }
        catch (e) { frameRoute = source.frameUrl; }
      }
      window.DPB_VISUAL_BINDING = {
        sourceHash: rec.def.sourceHash || "",
        routeUrl: rec.def.routeUrl || ""
      };
      window.DPB_VISUAL_FRAME_ROUTE = frameRoute;
      window.dispatchEvent(new CustomEvent("dpbSceneEditorContext", {
        detail: { sceneId: rec.def.id, binding: rec.binding }
      }));
    }
    function currentEditorBatch() {
      var batch = window.DPB_VISUAL_EDIT_BATCH;
      if (!batch || !Array.isArray(batch.edits)) return null;
      return batch.edits.length ? batch : null;
    }
    function editorPending() {
      try {
        return typeof window.dpbSceneEditorPending === "function" &&
          window.dpbSceneEditorPending();
      } catch (e) { return false; }
    }
    function editorRequestId() {
      try {
        return typeof window.dpbSceneEditorRequestId === "function"
          ? window.dpbSceneEditorRequestId() : null;
      } catch (e) { return null; }
    }
    function publishSceneBatch(rec, batch) {
      if (!batch || !batch.edits || !batch.edits.length) return null;
      if (!rec.binding || rec.phase !== "active") return null;
      rec.segmentSeq += 1;
      var wrapperHash = "wrap-" + rec.def.id + "-" +
        String(rec.binding.activationId).slice(0, 10) + "-" + rec.segmentSeq;
      return {
        binding: rec.binding,
        stateReceiptId: "",
        batch: {
          schemaVersion: 1,
          status: "pending",
          sourceHash: rec.binding.sourceHash,
          routeUrl: rec.binding.routeUrl || "",
          edits: batch.edits.slice()
        },
        wrapperHash: wrapperHash
      };
    }
    function sealSceneEdits(rec, timeoutMs) {
      var pending = editorPending();
      if (!pending && !currentEditorBatch()) {
        return Promise.resolve({ ok: true, batch: null, sealed: false });
      }
      var drain = typeof window.dpbDrainVisualEdits === "function"
        ? window.dpbDrainVisualEdits(timeoutMs)
        : Promise.resolve({ ok: false, error: "visual_unavailable" });
      return drain.then(function (res) {
        if (!res || res.ok === false) {
          return { ok: false, error: (res && res.error) || "drain_failed" };
        }
        var batch = res.batch || currentEditorBatch();
        if (!batch || !batch.edits || !batch.edits.length) {
          return { ok: true, batch: null, sealed: false };
        }
        return requestStateAsync(rec, "edit").then(function (state) {
          if (!state || state.status !== "valid") {
            return { ok: false, error: (state && state.reason) || "edit-state-invalid" };
          }
          var wrapper = publishSceneBatch(rec, batch);
          if (!wrapper) {
            return { ok: false, error: "edit-scene-not-active" };
          }
          wrapper.stateReceiptId = state.receipt.requestId;
          rec.visualBatches.push(wrapper);
          rec.wrapperLive[wrapper.wrapperHash] = true;
          if (typeof window.dpbSceneEditorSeal === "function") {
            window.dpbSceneEditorSeal();
          }
          return { ok: true, batch: batch, sealed: true, wrapper: wrapper };
        });
      });
    }
    function replaySceneEdits(rec, done) {
      var wrappers = liveWrappers(rec);
      var requestId = "replay-" + rec.def.id + "-" + (++replaySeq);
      var segments = wrappers.map(function (wrapper) {
        return {
          wrapperHash: wrapper.wrapperHash,
          edits: (wrapper.batch.edits || []).map(function (edit) {
            // The recorded oldValue is proof the sealed segment still
            // describes this frame; the bridge refuses a mismatch instead of
            // overwriting a value the record no longer explains (F16).
            return {
              locator: edit.locator,
              property: edit.property,
              oldValue: edit.oldValue,
              value: edit.newValue
            };
          })
        };
      });
      var timer = setTimeout(function () {
        finish("failed", [], "replay-timeout");
      }, 4000);
      function finish(status, results, reason) {
        var pending = pendingReplays[requestId];
        if (!pending) return;
        clearTimeout(timer);
        delete pendingReplays[requestId];
        requestStateAsync(rec, "replay").then(function (state) {
          var stateValid = !!(state && state.status === "valid" && state.receipt);
          var effectiveStatus = status === "restored" && stateValid
            ? "restored" : "failed";
          var effectiveReason = status !== "restored"
            ? reason
            : (stateValid ? "" : ((state && state.reason) || "replay-state-invalid"));
          var receipt = {
            binding: rec.binding,
            requestId: requestId,
            originalWrapperHashes: wrappers.map(function (wrapper) {
              return wrapper.wrapperHash;
            }),
            restoredReviewRevision: rec.reviewRevision,
            stateReceiptId: state && state.receipt
              ? state.receipt.requestId : "",
            status: effectiveStatus,
            reason: effectiveReason || ""
          };
          // A replay receipt must name a real replay state receipt. If even
          // that request failed, the scene is blocked and the error record
          // below carries the evidence; do not emit a shape the validator
          // would reject on the next submission.
          if (state && state.receipt) rec.replayReceipts.push(receipt);
          if (effectiveStatus !== "restored") {
            navigationIntent = null;
            rec.phase = "blocked";
            rec.error = fill("scene_replay_failed", {
              reason: effectiveReason || "replay-failed"
            });
            rec.inspection = null;
            rec.errors.push({
              code: "replay-failed",
              sceneId: rec.def.id,
              requestId: requestId,
              reason: rec.error,
              retryable: true
            });
            if (rec.def.id === currentSceneId) phase = "blocked";
            updateSceneUI();
            syncPinToFrame();
            announce(rec.error);
            toast(rec.error, { error: true });
            done(false);
            return;
          }
          done(true);
        });
      }
      pendingReplays[requestId] = {
        rec: rec, segments: segments, timer: timer, finish: finish
      };
      postScene({
        protocolVersion: 1,
        type: "replay",
        requestId: requestId,
        binding: rec.binding,
        segments: segments
      });
      return requestId;
    }
    function finishSceneActivation(rec, wasVisited) {
      // The scene owns its bridge epoch from the accepted activation onward;
      // the global phase may still read "activating" while replay runs, but
      // state requests must be accepted against this live record.
      rec.phase = "active";
      function activateEditorAndInspection() {
        navigationIntent = null;
        rec.visited = true;
        phase = "active";
        setEditorContext(rec);
        updateSceneUI();
        syncPinToFrame();
        maybeRestoreInspection(rec);
        var btn = sceneButtons.filter(function (b) {
          return b.getAttribute("data-scene-id") === rec.def.id;
        })[0];
        if (btn) { try { btn.focus(); } catch (e) {} }
        announce(tt("scene_active"));
      }
      if (!wasVisited) {
        activateEditorAndInspection();
        return;
      }
      replaySceneEdits(rec, function (ok) {
        if (ok) activateEditorAndInspection();
      });
    }

    // ---- navigation rendering ----
    function sceneInScope(def) {
      if (!directions.length) return true;
      if (!selectedDirectionId) return def.directionId == null;
      return def.directionId == null || def.directionId === selectedDirectionId;
    }
    function requiredSceneIds() {
      return cfg.scenes.filter(sceneInScope).map(function (def) { return def.id; });
    }
    function checkedSceneIds() {
      return requiredSceneIds().filter(function (id) {
        return !!records[id].inspection;
      });
    }
    function sceneLabel(id) {
      var rec = records[id];
      return rec ? rec.def.label : id;
    }
    function coverageText() {
      if (directions.length && !selectedDirectionId) {
        return tt("scene_selection_pending");
      }
      var required = requiredSceneIds();
      var checked = checkedSceneIds().length;
      var text = fill("scene_coverage", {
        checked: checked, required: required.length
      });
      if (selectedDirectionId && cfg.ddBinding &&
          cfg.ddBinding.candidateByDirection) {
        var candidate = cfg.ddBinding.candidateByDirection[selectedDirectionId];
        if (candidate) {
          text += " · " + fill("scene_dd_mapping", { candidate: candidate });
        }
      }
      return text;
    }
    function updateSceneUI() {
      var rec = records[currentSceneId];
      dirButtons.forEach(function (btn) {
        var on = btn.getAttribute("data-direction-id") === selectedDirectionId;
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        btn.disabled = busyPhase();
      });
      sceneButtons.forEach(function (btn) {
        var id = btn.getAttribute("data-scene-id");
        var def = defs[id];
        if (!def) return;
        btn.hidden = !sceneInScope(def);
        var current = id === currentSceneId;
        btn.setAttribute("aria-pressed", current ? "true" : "false");
        btn.setAttribute("aria-current", current ? "true" : "false");
        btn.disabled = busyPhase();
      });
      if (checkBtn) {
        var active = rec && rec.phase === "active";
        checkBtn.disabled = !active || busyPhase();
        checkBtn.setAttribute(
          "aria-pressed", rec && rec.inspection ? "true" : "false"
        );
      }
      if (feedbackInput) {
        // Never clobber typed-but-uncommitted text: only a clean field is
        // re-synced from the committed record.
        if (document.activeElement !== feedbackInput && !feedbackDirty) {
          feedbackInput.value = rec ? (rec.feedbackText || "") : "";
        }
        // A blocked or inactive scene may still carry a context-only note: spec
        // 169 allows the text with a null binding/stateReceiptId. Only a
        // missing record or a busy transition disables the field (F50).
        feedbackInput.disabled = !rec || busyPhase();
      }
      if (reactivateBtn) {
        reactivateBtn.hidden = !(rec && rec.phase === "blocked");
        reactivateBtn.disabled = busyPhase();
      }
      if (cancelNavBtn) {
        cancelNavBtn.hidden = !(navigationIntent && phase === "settling");
        cancelNavBtn.disabled = !(navigationIntent && phase === "settling");
      }
      if (statusEl) {
        statusEl.setAttribute("data-phase", phase);
        if (!rec) {
          statusEl.textContent = "";
        } else if (phase === "activating") {
          statusEl.textContent = tt("scene_activating");
        } else if (phase === "active") {
          statusEl.textContent = tt("scene_active");
        } else if (phase === "blocked") {
          statusEl.textContent = fill("scene_blocked", {
            reason: rec.error || tt("scene_inactive")
          });
        } else if (phase === "settling") {
          statusEl.textContent = rec.error || tt("scene_sealed");
        } else {
          statusEl.textContent = tt("scene_inactive");
        }
      }
      if (coverageEl) coverageEl.textContent = coverageText();
      var strip = document.getElementById("dpb-scene-strip");
      if (strip) strip.setAttribute("data-phase", phase);
    }

    // ---- frame + bridge ----
    function frameEl() { return protoFrame(); }
    function destroySceneFrame() {
      // Spec 187: once the submit receipt sealed the current frame, stop
      // accepting its messages and destroy it before the frozen submission is
      // posted; an active frame must never outlive the decision (F52).
      var frame = currentFrame || frameEl();
      if (frame && frame.parentNode) frame.parentNode.removeChild(frame);
      currentFrame = null;
    }
    function replaceFrame(url) {
      var old = frameEl();
      var next = document.createElement("iframe");
      next.className = "dpb-proto-frame";
      next.setAttribute("sandbox", "allow-scripts");
      next.setAttribute("title", tt("prototype_label"));
      next.setAttribute("src", url);
      if (old && old.parentNode) {
        old.parentNode.replaceChild(next, old);
      } else if (artboardInner) {
        artboardInner.appendChild(next);
      }
      currentFrame = next;
      syncPinToFrame();
      return next;
    }
    function waitForSceneHello(frame, timeoutMs, callback) {
      var settled = false;
      function onMessage(event) {
        if (event.source !== frame.contentWindow) return;
        var data = event.data;
        if (!data || !data.dpbSceneHello) return;
        if (String(data.dpbSceneHello.protocolVersion) !== "1") return;
        finish("");
      }
      function finish(error) {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        window.removeEventListener("message", onMessage);
        callback(error);
      }
      var timer = setTimeout(function () { finish("timeout"); }, timeoutMs);
      window.addEventListener("message", onMessage);
    }

    // ---- activation ----
    function cancelPendingForScene(rec) {
      Object.keys(pendingStates).forEach(function (requestId) {
        var pending = pendingStates[requestId];
        if (pending.rec !== rec) return;
        clearTimeout(pending.timer);
        delete pendingStates[requestId];
        pending.callback({ status: "invalid", reason: "superseded" });
      });
      Object.keys(pendingReplays).forEach(function (requestId) {
        var replay = pendingReplays[requestId];
        if (replay.rec !== rec) return;
        clearTimeout(replay.timer);
        delete pendingReplays[requestId];
      });
    }
    function activateScene(sceneId, opts) {
      var rec = records[sceneId];
      if (!rec) return;
      if (busyPhase()) {
        announce(tt("scene_activating"));
        return;
      }
      cancelPendingForScene(rec);
      var source = sourceFor(rec.def);
      if (!source || !source.frameUrl) {
        blockScene(rec, "scene_bridge_missing", {}, "bridge-missing");
        return;
      }
      phase = "activating";
      rec.phase = "activating";
      rec.error = "";
      currentSceneId = sceneId;
      var activationId = newActivationId();
      var binding = makeBinding(rec.def, activationId);
      var requestId = "activation-" + activationId;
      updateSceneUI();
      syncPinToFrame();
      var frame = replaceFrame(source.frameUrl);
      var timeout = setTimeout(function () {
        failActivation(requestId, "activation-timeout");
      }, 6000);
      pendingActivation = {
        requestId: requestId,
        rec: rec,
        binding: binding,
        frame: frame,
        timer: timeout
      };
      waitForSceneHello(frame, 2500, function (error) {
        var pending = pendingActivation;
        if (!pending || pending.requestId !== requestId) return;
        if (error) {
          failActivation(requestId, "bridge-missing");
          return;
        }
        postScene({
          protocolVersion: 1,
          type: "activate",
          requestId: requestId,
          binding: binding,
          scene: {
            id: rec.def.id,
            stepId: rec.def.stepId,
            stateId: rec.def.stateId
          },
          activation: rec.def.activation || { kind: "document" }
        }, frame);
      });
    }
    function failActivation(requestId, reason) {
      var pending = pendingActivation;
      if (!pending || pending.requestId !== requestId) return;
      clearTimeout(pending.timer);
      pendingActivation = null;
      navigationIntent = null;
      var rec = pending.rec;
      var code = reason;
      if (reason === "bridge-missing") {
        blockScene(rec, "scene_bridge_missing", {}, code);
      } else if (reason === "activation-timeout") {
        blockScene(rec, "scene_activation_timeout", {}, code);
      } else {
        blockScene(rec, "scene_activation_failed", { reason: reason }, code);
      }
      if (rec.def.id === currentSceneId && reactivateBtn) {
        try { reactivateBtn.focus(); } catch (e) {}
      }
    }
    function acceptActivation(message) {
      var pending = pendingActivation;
      if (!pending) return false;
      if (message.requestId !== pending.requestId) return false;
      if (!sameBinding(message.binding, pending.binding)) return false;
      clearTimeout(pending.timer);
      pendingActivation = null;
      var rec = pending.rec;
      var receipt = {
        binding: message.binding,
        requestId: message.requestId,
        status: message.status,
        stateEpoch: message.stateEpoch,
        observations: message.observations || [],
        reason: message.reason || ""
      };
      rec.receipts.push(receipt);
      // Even a failed activation names the binding the shell attempted; the
      // submission must be able to point at it when the scene was visited.
      rec.binding = message.binding;
      rec.epoch = Number(message.stateEpoch) || 0;
      if (message.status === "active") {
        var wasVisited = rec.visited;
        rec.phase = "activating";
        rec.epoch = Number(message.stateEpoch) || 1;
        rec.error = "";
        phase = "activating";
        updateSceneUI();
        syncPinToFrame();
        finishSceneActivation(rec, wasVisited);
      } else {
        navigationIntent = null;
        rec.phase = "blocked";
        blockActivationReason(rec, message.reason);
        phase = "blocked";
        updateSceneUI();
        syncPinToFrame();
        if (reactivateBtn) { try { reactivateBtn.focus(); } catch (e) {} }
      }
      return true;
    }
    function blockActivationReason(rec, reason) {
      if (reason === "check-failed") {
        blockScene(rec, "scene_state_invalidated", {}, "check-failed");
      } else if (reason === "handler-missing") {
        blockScene(rec, "scene_activation_failed",
                   { reason: "handler-missing" }, "handler-missing");
      } else if (reason === "route-mismatch") {
        blockScene(rec, "scene_activation_failed",
                   { reason: "route-mismatch" }, "route-mismatch");
      } else {
        blockScene(rec, "scene_activation_failed",
                   { reason: String(reason || "failed") }, "activation-failed");
      }
    }

    // ---- state requests ----
    function requestState(rec, purpose, callback) {
      if (!rec.binding || rec.phase !== "active") {
        callback({ status: "invalid", reason: "inactive" });
        return;
      }
      var requestId = "state-" + rec.def.id + "-" + (++stateSeq);
      var timer = setTimeout(function () {
        var pending = pendingStates[requestId];
        if (!pending) return;
        delete pendingStates[requestId];
        rec.errors.push({
          code: "state-timeout",
          sceneId: rec.def.id,
          requestId: requestId,
          reason: "state request timed out",
          retryable: true
        });
        rec.phase = "blocked";
        rec.error = tt("scene_activation_timeout");
        rec.inspection = null;
        if (rec.def.id === currentSceneId) phase = "blocked";
        updateSceneUI();
        syncPinToFrame();
        callback({
          status: "invalid",
          reason: "state-timeout",
          receipt: {
            binding: rec.binding,
            requestId: requestId,
            stateEpoch: rec.epoch,
            purpose: purpose,
            status: "invalid",
            observations: [],
            reason: "state-timeout"
          }
        });
      }, 4000);
      pendingStates[requestId] = {
        rec: rec,
        purpose: purpose,
        callback: callback,
        timer: timer
      };
      postScene({
        protocolVersion: 1,
        type: "state",
        requestId: requestId,
        binding: rec.binding,
        expectedEpoch: rec.epoch,
        purpose: purpose
      });
    }
    function acceptState(message) {
      var pending = pendingStates[message.requestId];
      if (!pending) return;
      if (!sameBinding(message.binding, pending.rec.binding)) return;
      clearTimeout(pending.timer);
      delete pendingStates[message.requestId];
      var rec = pending.rec;
      var receipt = {
        binding: message.binding,
        requestId: message.requestId,
        stateEpoch: message.stateEpoch,
        purpose: message.purpose,
        status: message.status,
        observations: message.observations || [],
        reason: message.reason || ""
      };
      if (receipt.purpose === "leave") {
        rec.leaveReceipts.push(receipt);
      } else {
        rec.stateReceipts.push(receipt);
      }
      if (message.status !== "valid") {
        rec.phase = "blocked";
        rec.error = fill("scene_receipt_failed", {
          reason: message.reason || "invalid"
        });
        rec.inspection = null;
        rec.errors.push({
          code: "state-" + String(message.reason || "invalid"),
          sceneId: rec.def.id,
          requestId: message.requestId,
          reason: rec.error,
          retryable: true
        });
        if (rec.def.id === currentSceneId) phase = "blocked";
        updateSceneUI();
        syncPinToFrame();
      }
      pending.callback({
        status: message.status,
        reason: message.reason || "",
        receipt: receipt
      });
    }
    function acceptInvalidation(message) {
      var rec = null;
      for (var id in records) {
        if (!Object.prototype.hasOwnProperty.call(records, id)) continue;
        if (records[id].binding &&
            sameBinding(message.binding, records[id].binding)) {
          rec = records[id];
          break;
        }
      }
      if (!rec) return;
      rec.invalidations.push({
        binding: message.binding,
        stateEpoch: message.stateEpoch,
        reason: message.reason || "invalidated"
      });
      for (var w = 0; w < (rec.visualBatches || []).length; w++) {
        var wrapper = rec.visualBatches[w];
        if (wrapper.binding &&
            wrapper.binding.activationId === message.binding.activationId) {
          rec.wrapperLive[wrapper.wrapperHash] = false;
        }
      }
      rec.phase = "blocked";
      rec.error = fill("scene_blocked", {
        reason: message.reason || "invalidated"
      });
      rec.inspection = null;
      rec.errors.push({
        code: "state-invalidated",
        sceneId: rec.def.id,
        requestId: "",
        reason: rec.error,
        retryable: true
      });
      for (var requestId in pendingStates) {
        if (!Object.prototype.hasOwnProperty.call(pendingStates, requestId)) continue;
        var pending = pendingStates[requestId];
        if (pending.rec !== rec) continue;
        clearTimeout(pending.timer);
        delete pendingStates[requestId];
        pending.callback({ status: "invalid", reason: "invalidated" });
      }
      if (rec.def.id === currentSceneId) {
        phase = "blocked";
        updateSceneUI();
        syncPinToFrame();
        announce(tt("scene_state_invalidated"));
      }
    }

    // ---- inspection ----
    function maybeRestoreInspection(rec) {
      var inspection = rec.inspection;
      if (!inspection) return;
      if (inspection.reviewRevision !== rec.reviewRevision) {
        rec.inspection = null;
        updateSceneUI();
        return;
      }
      requestState(rec, "inspect", function (res) {
        if (res.status !== "valid") {
          rec.inspection = null;
          updateSceneUI();
          return;
        }
        rec.inspection = {
          activationId: rec.binding.activationId,
          stateReceiptId: res.receipt.requestId,
          reviewRevision: rec.reviewRevision,
          // Restoring a prior mark-check must not relabel its actor: this
          // path did not observe a new human action (F47).
          actor: inspection.actor || inspectionActor(),
          inspectedAt: inspection.inspectedAt
        };
        updateSceneUI();
      });
    }
    function toggleInspection() {
      var rec = records[currentSceneId];
      if (!rec || rec.phase !== "active") {
        announce(tt("scene_check_not_active"));
        if (reactivateBtn && !reactivateBtn.hidden) {
          try { reactivateBtn.focus(); } catch (e) {}
        }
        return;
      }
      if (rec.inspection) {
        rec.inspection = null;
        updateSceneUI();
        announce(tt("scene_unchecked_scene"));
        return;
      }
      if (rec.inspectPending) return;
      rec.inspectPending = true;
      requestState(rec, "inspect", function (res) {
        rec.inspectPending = false;
        if (res.status !== "valid") {
          updateSceneUI();
          return;
        }
        rec.inspection = {
          activationId: rec.binding.activationId,
          stateReceiptId: res.receipt.requestId,
          reviewRevision: rec.reviewRevision,
          actor: inspectionActor(),
          inspectedAt: new Date().toISOString()
        };
        updateSceneUI();
        announce(tt("scene_checked_scene"));
      });
    }

    // ---- scene anchors ----
    function captureAnchor(anchor, done) {
      var rec = records[currentSceneId];
      if (!rec || rec.phase !== "active") {
        done(false, tt("scene_check_not_active"));
        return;
      }
      var capturedScene = currentSceneId;
      var capturedRec = rec;
      anchor.anchorId = "anchor-" + capturedScene + "-" + (++anchorSeq);
      anchor.binding = rec.binding;
      requestState(rec, "capture", function (res) {
        if (res.status !== "valid") {
          done(false, fill("scene_receipt_failed", {
            reason: res.reason || "invalid"
          }));
          return;
        }
        if (capturedScene !== currentSceneId || capturedRec.phase !== "active") {
          done(false, tt("scene_state_invalidated"));
          return;
        }
        anchor.stateReceiptId = res.receipt.requestId;
        done(true);
      });
    }
    // ---- per-scene feedback (T-175/F21) ----
    // A scene's written feedback is real review evidence: it must carry a
    // live capture receipt of the scene's own activation, exactly like an
    // anchor, and a new text supersedes the previous record. The server owns
    // the floor; the shell only reports what the user wrote.
    function commitSceneFeedback(rec, done) {
      if (!feedbackInput || !rec) {
        done(false);
        return;
      }
      var text = String(feedbackInput.value || "").trim();
      if (text === String(rec.feedbackText || "")) {
        feedbackDirty = false;
        done(true);
        return;
      }
      if (rec.phase !== "active" || !rec.binding) {
        // An unactivated or blocked scene keeps the note as context only:
        // null binding and receipt, never current-scene floor credit (F50).
        var prior = rec.feedback.length
          ? rec.feedback[rec.feedback.length - 1].feedbackId : null;
        rec.feedback.push({
          feedbackId: "feedback-" + rec.def.id + "-" + rec.feedback.length,
          binding: null,
          stateReceiptId: null,
          text: text,
          supersedesFeedbackId: prior
        });
        rec.feedbackText = text;
        rec.reviewRevision += 1;
        rec.inspection = null;
        feedbackDirty = false;
        updateSceneUI();
        done(true);
        return;
      }
      requestState(rec, "capture", function (res) {
        if (res.status !== "valid") {
          done(false);
          return;
        }
        var previous = rec.feedback.length
          ? rec.feedback[rec.feedback.length - 1].feedbackId : null;
        rec.feedback.push({
          feedbackId: "feedback-" + rec.def.id + "-" + rec.feedback.length,
          binding: rec.binding,
          stateReceiptId: res.receipt.requestId,
          text: text,
          supersedesFeedbackId: previous
        });
        rec.feedbackText = text;
        // Feedback is review content: an older inspection no longer matches
        // the revision and must be re-marked.
        rec.reviewRevision += 1;
        rec.inspection = null;
        feedbackDirty = false;
        updateSceneUI();
        done(true);
      });
    }
    function flushFeedback(done) {
      var rec = records[currentSceneId];
      if (!feedbackDirty || !rec) {
        done(true);
        return;
      }
      commitSceneFeedback(rec, done);
    }

    function saveCurrentAnchors() {
      var rec = records[currentSceneId];
      if (!rec) return;
      rec.anchors = anchors.slice();
      rec.resolvedSet = Object.assign({}, resolvedSet);
    }
    function restoreSceneAnchors(sceneId) {
      var rec = records[sceneId];
      anchors = (rec.anchors || []).slice();
      resolvedSet = Object.assign({}, rec.resolvedSet || {});
      historyStack.length = 0;
      redoStack.length = 0;
      activeIdx = -1;
      render();
      syncAnchorsToFrame();
    }
    function sceneContentChanged() {
      var rec = records[currentSceneId];
      if (!rec) return;
      rec.reviewRevision += 1;
      if (rec.inspection) {
        rec.inspection = null;
      }
      updateSceneUI();
    }
    function floorAnchors() {
      var list = [];
      requiredSceneIds().forEach(function (id) {
        var rec = records[id];
        if (!rec) return;
        if (id === currentSceneId) {
          list = list.concat(anchors.slice());
        } else {
          list = list.concat(rec.anchors || []);
        }
      });
      return list;
    }

    // ---- switching ----
    function hasUnsettledEdits() {
      return editorPending() || !!currentEditorBatch();
    }
    function failNavigation(rec, reason) {
      navigationIntent = null;
      rec.phase = "blocked";
      rec.inspection = null;
      rec.error = reason;
      rec.errors.push({
        code: "drain-failed",
        sceneId: rec.def.id,
        requestId: editorRequestId() || "",
        reason: reason,
        retryable: true
      });
      phase = "blocked";
      updateSceneUI();
      syncPinToFrame();
      announce(reason);
      toast(reason, { error: true });
    }
    function switchScene(sceneId) {
      if (!records[sceneId] || sceneId === currentSceneId) {
        if (records[sceneId] && records[sceneId].phase === "blocked") {
          activateScene(sceneId);
        }
        return;
      }
      // Pending feedback belongs to the scene being left; record it before
      // the frame is replaced so it cannot be lost with the old activation.
      // A blocked scene cannot mint a capture receipt, so its uncommitted
      // text cannot be recorded; the switch proceeds without it.
      if (feedbackDirty && records[currentSceneId]) {
        var leaving = records[currentSceneId];
        if (leaving.phase !== "active") {
          feedbackDirty = false;
        } else {
          commitSceneFeedback(leaving, function (ok) {
            if (!ok) {
              announce(tt("scene_feedback_failed"));
              return;
            }
            switchScene(sceneId);
          });
          return;
        }
      }
      if (busyPhase() || navigationIntent) {
        announce(tt("scene_navigation_busy"));
        return;
      }
      var from = records[currentSceneId];
      var previousPhase = from.phase;
      var intent = {
        sceneId: sceneId,
        status: "settling",
        fromSceneId: currentSceneId,
        fromPhase: previousPhase
      };
      navigationIntent = intent;
      phase = "settling";
      from.error = "";
      updateSceneUI();
      sealSceneEdits(from, 2000).then(function (res) {
        if (navigationIntent !== intent || intent.cancelled) {
          // Navigation was cancelled (or superseded) while the edits settled.
          // The sealed edits stay with the original scene; nothing is rolled
          // back. A fresh activation of that scene follows in cancelNavigation.
          return;
        }
        if (!res.ok) {
          failNavigation(from, tt("scene_edit_sync_failed"));
          return;
        }
        if (!navigationIntent || navigationIntent.sceneId !== sceneId ||
            navigationIntent.cancelled) {
          // Navigation was cancelled after the edits settled. The sealed
          // edits stay with the original scene; nothing is rolled back.
          if (!navigationIntent || !navigationIntent.cancelled) {
            from.phase = previousPhase === "active" ? "active" : previousPhase;
            phase = from.phase === "active" ? "active" : "inactive";
            updateSceneUI();
          }
          return;
        }
        saveCurrentAnchors();
        if (from.phase === "active") {
          requestState(from, "leave", function (leave) {
            if (leave.status !== "valid") {
              from.phase = "blocked";
              from.inspection = null;
              from.error = tt("scene_leave_failed");
              navigationIntent = null;
              phase = "blocked";
              updateSceneUI();
              syncPinToFrame();
              announce(tt("scene_leave_failed"));
              return;
            }
            from.phase = "inactive";
            finishSwitch();
          });
        } else {
          from.phase = "inactive";
          finishSwitch();
        }
        function finishSwitch() {
          if (!navigationIntent || navigationIntent.sceneId !== sceneId ||
              navigationIntent.cancelled) {
            if (!navigationIntent || !navigationIntent.cancelled) {
              from.phase = previousPhase === "active" ? "active" : previousPhase;
              phase = from.phase === "active" ? "active" : "inactive";
              updateSceneUI();
            }
            return;
          }
          navigationIntent.status = "activating";
          currentSceneId = sceneId;
          restoreSceneAnchors(sceneId);
          phase = "inactive";
          updateSceneUI();
          activateScene(sceneId);
        }
      });
    }
    function cancelNavigation() {
      if (!navigationIntent || phase !== "settling") return false;
      var fromSceneId = navigationIntent.fromSceneId;
      var from = records[fromSceneId];
      // Keep the intent object as the cancellation token until the fresh
      // activation lands, so the in-flight settlement cannot finish the old
      // navigation behind our back.
      navigationIntent.cancelled = true;
      if (pendingActivation) {
        clearTimeout(pendingActivation.timer);
        pendingActivation = null;
      }
      currentSceneId = fromSceneId;
      restoreSceneAnchors(fromSceneId);
      from.phase = "inactive";
      phase = "inactive";
      updateSceneUI();
      syncPinToFrame();
      announce(tt("scene_navigation_cancelled"));
      // A leave receipt may already have sealed the old bridge. Re-enter the
      // same scene with a fresh activation and replay its sealed edits; that is
      // not a rollback of anything already sent.
      activateScene(fromSceneId);
      return true;
    }
    function applyDirection(directionId) {
      selectedDirectionId = directionId;
      for (var id in records) {
        if (!Object.prototype.hasOwnProperty.call(records, id)) continue;
        records[id].inspection = null;
      }
      updateSceneUI();
      if (requiredSceneIds().indexOf(currentSceneId) < 0) {
        var target = requiredSceneIds()[0];
        if (target) switchScene(target);
      }
      var visibleBtn = sceneButtons.filter(function (btn) {
        return !btn.hidden && !btn.disabled;
      })[0];
      if (visibleBtn) { try { visibleBtn.focus(); } catch (e) {} }
      announce(tt("scene_direction_is_not_confirm"));
    }
    function selectDirection(directionId) {
      if (!directionId || selectedDirectionId === directionId) return;
      if (busyPhase() || navigationIntent) {
        announce(tt("scene_navigation_busy"));
        return;
      }
      if (hasUnsettledEdits()) {
        var rec = records[currentSceneId];
        phase = "settling";
        updateSceneUI();
        sealSceneEdits(rec, 2000).then(function (res) {
          if (!res.ok) {
            failNavigation(rec, tt("scene_edit_sync_failed"));
            return;
          }
          rec.phase = "active";
          phase = "active";
          updateSceneUI();
          applyDirection(directionId);
        });
        return;
      }
      applyDirection(directionId);
    }

    // ---- submission ----
    function isSealed(rec) {
      if (!rec.binding) return false;
      var activationId = rec.binding.activationId;
      var receipts = rec.leaveReceipts.concat(rec.stateReceipts);
      for (var i = 0; i < receipts.length; i++) {
        var receipt = receipts[i];
        if (receipt.status !== "valid") continue;
        if (!receipt.binding || receipt.binding.activationId !== activationId) {
          continue;
        }
        if (receipt.purpose === "leave" || receipt.purpose === "submit") {
          return true;
        }
      }
      return false;
    }
    function unresolvedPending() {
      var ids = Object.keys(pendingStates).filter(function (id) {
        return pendingStates[id].rec;
      });
      return ids;
    }
    function sceneHasSubstantive() {
      var feedback = document.getElementById("dpb-feedback");
      if (feedback && String(feedback.value || "").trim()) return true;
      // Per-scene feedback is review evidence too (F21); a confirm backed
      // only by scene feedback must reach the server, not stop in the shell.
      var sceneIds = requiredSceneIds();
      if (sceneIds.indexOf(currentSceneId) < 0) sceneIds.push(currentSceneId);
      for (var f = 0; f < sceneIds.length; f++) {
        var sceneRec = records[sceneIds[f]];
        if (sceneRec && String(sceneRec.feedbackText || "").trim()) {
          return true;
        }
      }
      var list = floorAnchors();
      if (list.length && list.every(function (anchor) {
        return anchor && String(anchor.selector || "").trim() &&
          String(anchor.comment || "").trim();
      })) return true;
      var batch = window.DPB_VISUAL_EDIT_BATCH;
      var edits = (batch && batch.edits) || [];
      if (edits.some(function (edit) {
        return edit && edit.source === "shell" && edit.oldValue !== edit.newValue;
      })) return true;
      // A drained/sealed segment has left the live batch but is still part of
      // this round's review. Count it so a confirm after drainage is not
      // mistaken for an empty round.
      var sceneIds = requiredSceneIds().slice();
      if (sceneIds.indexOf(currentSceneId) < 0) sceneIds.push(currentSceneId);
      for (var i = 0; i < sceneIds.length; i++) {
        var rec = records[sceneIds[i]];
        if (!rec) continue;
        for (var j = 0; j < (rec.visualBatches || []).length; j++) {
          var wrapper = rec.visualBatches[j];
          if (!wrapperIsLive(rec, wrapper)) continue;
          var wrappedEdits = (wrapper.batch && wrapper.batch.edits) || [];
          if (wrappedEdits.some(function (edit) {
            return edit && edit.source === "shell" &&
              edit.oldValue !== edit.newValue;
          })) return true;
        }
      }
      return hasUnsettledEdits();
    }
    function confirmBlocker() {
      if (draftState) {
        return {
          message: tt("anchor_placeholder"),
          focus: annoInput || checkBtn
        };
      }
      if (directions.length && !selectedDirectionId) {
        return {
          message: tt("scene_selection_pending"),
          focus: dirButtons[0] || document.getElementById("dpb-scene-directions")
        };
      }
      var rec = records[currentSceneId];
      if (!rec || rec.phase !== "active") {
        return {
          message: tt("scene_check_not_active"),
          focus: reactivateBtn || checkBtn
        };
      }
      var required = requiredSceneIds();
      var missing = required.filter(function (id) {
        var rec = records[id];
        var inspection = rec && rec.inspection;
        // Defensive freshness: an inspection bound to an older revision is
        // not a current check even if a state transition missed the clear.
        return !inspection ||
          inspection.reviewRevision !== rec.reviewRevision;
      });
      if (missing.length) {
        return {
          message: fill("scene_check_hint") + " " + missing.map(sceneLabel).join(", "),
          focus: checkBtn
        };
      }
      var unsealed = required.filter(function (id) {
        return id !== currentSceneId && !isSealed(records[id]);
      });
      if (unsealed.length) {
        return {
          message: fill("scene_receipt_failed", {
            reason: unsealed.map(sceneLabel).join(", ")
          }),
          focus: sceneButtons.filter(function (btn) {
            return btn.getAttribute("data-scene-id") === currentSceneId;
          })[0] || checkBtn
        };
      }
      if (unresolvedPending().length) {
        return {
          message: tt("scene_activation_timeout"),
          focus: checkBtn
        };
      }
      if (!sceneHasSubstantive()) {
        return {
          message: tt("field_hint"),
          focus: field || checkBtn
        };
      }
      return null;
    }
    function blockSubmit(blocker) {
      announce(blocker.message);
      toast(blocker.message, { error: true });
      var target = blocker.focus;
      if (target && target.focus) {
        try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); }
      }
    }
    function classifyChoice(value) {
      var raw = String(value == null ? "" : value);
      if (raw === "__abort__") return "abort";
      var folded = raw.toLocaleLowerCase();
      var skip = window.DPB_SKIP_LABELS || [];
      if (skip.indexOf(folded) >= 0) return "skip";
      var approveBtn = document.getElementById("dpb-btn-approve");
      var skipBtn = document.getElementById("dpb-btn-skip");
      if (approveBtn && raw === approveBtn.value) return "confirm";
      if (skipBtn && raw === skipBtn.value) return "skip";
      var dual = window.DPB_I18N_DUAL || {};
      var confirm = dual.confirm || {};
      if (folded === String(confirm.zh || "").toLocaleLowerCase() ||
          folded === String(confirm.en || "").toLocaleLowerCase()) {
        return "confirm";
      }
      var revise = dual.revise || {};
      if (folded === String(revise.zh || "").toLocaleLowerCase() ||
          folded === String(revise.en || "").toLocaleLowerCase()) {
        return "revise";
      }
      return "revise";
    }
    function anchorSubmission(a) {
      return {
        anchorId: a.anchorId,
        binding: a.binding,
        stateReceiptId: a.stateReceiptId,
        selector: a.selector,
        comment: a.comment || "",
        label: a.label || "",
        tag: a.tag || "",
        geometry: a.geometry
      };
    }
    function writeReviewPayload(intent) {
      saveCurrentAnchors();
      var unresolved = unresolvedPending();
      if (editorPending()) {
        var editRequest = editorRequestId();
        if (editRequest) unresolved.push(editRequest);
      }
      var payload = {
        schemaVersion: 1,
        binding: {
          setId: cfg.setId,
          revision: cfg.revision,
          setDigest: cfg.setDigest,
          round: cfg.round
        },
        intent: intent,
        selectedDirectionId: selectedDirectionId,
        globalFeedback: "",
        scenes: [],
        activationReceipts: [],
        stateReceipts: [],
        invalidations: [],
        leaveReceipts: [],
        pending: {
          settledRequestIds: [],
          unresolvedRequestIds: unresolved
        },
        errors: []
      };
      cfg.scenes.forEach(function (def) {
        var rec = records[def.id];
        payload.scenes.push({
          sceneId: def.id,
          lastBinding: rec.binding,
          reviewRevision: rec.reviewRevision,
          anchors: (rec.anchors || []).map(anchorSubmission),
          feedback: (rec.feedback || []).slice(),
          visualBatches: (rec.visualBatches || []).map(function (wrapper) {
            return {
              binding: wrapper.binding,
              stateReceiptId: wrapper.stateReceiptId,
              batch: wrapper.batch,
              wrapperHash: wrapper.wrapperHash
            };
          }),
          replayReceipts: (rec.replayReceipts || []).slice(),
          inspection: rec.inspection
        });
        payload.activationReceipts = payload.activationReceipts.concat(rec.receipts);
        payload.stateReceipts = payload.stateReceipts.concat(rec.stateReceipts);
        payload.invalidations = payload.invalidations.concat(rec.invalidations);
        payload.leaveReceipts = payload.leaveReceipts.concat(rec.leaveReceipts);
        payload.errors = payload.errors.concat(rec.errors);
      });
      if (reviewField) reviewField.value = JSON.stringify(payload);
    }
    function requestFormSubmit(submitter) {
      if (form.requestSubmit) {
        form.requestSubmit(submitter || undefined);
      } else {
        var hiddenChoice = document.getElementById("dpb-scene-choice");
        if (!hiddenChoice) {
          hiddenChoice = document.createElement("input");
          hiddenChoice.type = "hidden";
          hiddenChoice.name = "choice";
          hiddenChoice.id = "dpb-scene-choice";
          form.appendChild(hiddenChoice);
        }
        hiddenChoice.value = submitter ? submitter.value : "";
        form.submit();
      }
    }
    function interceptSceneSubmit(event) {
      if (submitInFlight) return;
      var submitter = event.submitter ||
        document.getElementById("dpb-btn-approve");
      var intent = classifyChoice(submitter ? submitter.value : "");
      if (draftState && annoInput && annoInput.value.trim()) {
        event.preventDefault();
        event.stopImmediatePropagation();
        blockSubmit({
          message: tt("anchor_placeholder"),
          focus: annoInput
        });
        return;
      }
      event.preventDefault();
      event.stopImmediatePropagation();
      var proceed = function () {
        if (intent === "confirm") {
          submitConfirm(submitter);
          return;
        }
        submitNonConfirm(intent, submitter);
      };
      if (feedbackDirty && intent !== "abort") {
        flushFeedback(function (ok) {
          if (!ok) {
            blockSubmit({
              message: tt("scene_feedback_failed"),
              focus: feedbackInput || checkBtn
            });
            return;
          }
          proceed();
        });
        return;
      }
      proceed();
    }
    function submitConfirm(submitter) {
      var rec = records[currentSceneId];
      var blocker = confirmBlocker();
      if (blocker) {
        blockSubmit(blocker);
        return;
      }
      if (!rec || rec.phase !== "active") {
        blockSubmit({
          message: tt("scene_check_not_active"),
          focus: reactivateBtn || checkBtn
        });
        return;
      }
      function finishConfirm() {
        var latestBlocker = confirmBlocker();
        if (latestBlocker) {
          blockSubmit(latestBlocker);
          return;
        }
        var latest = records[currentSceneId];
        requestState(latest, "submit", function (res) {
          if (res.status !== "valid") {
            blockSubmit({
              message: fill("scene_receipt_failed", {
                reason: res.reason || "invalid"
              }),
              focus: reactivateBtn || checkBtn
            });
            return;
          }
          latest.phase = "settling";
          phase = "settling";
          updateSceneUI();
          // The submit receipt is in hand: destroy the frame before the
          // frozen payload leaves the page (spec 187/F52).
          destroySceneFrame();
          writeReviewPayload("confirm");
          submitInFlight = true;
          requestFormSubmit(submitter);
        });
      }
      if (!hasUnsettledEdits()) {
        finishConfirm();
        return;
      }
      // First edit then immediate confirm: drain the real edit acknowledgement,
      // seal the latest batch against the current epoch, then re-evaluate the
      // inspection credit. The old/empty batch is never what gets submitted.
      announce(tt("scene_edit_pending_confirm"));
      phase = "settling";
      updateSceneUI();
      sealSceneEdits(rec, 2000).then(function (res) {
        if (!res.ok) {
          rec.phase = "blocked";
          rec.inspection = null;
          rec.error = tt("scene_edit_sync_failed");
          rec.errors.push({
            code: "drain-failed",
            sceneId: rec.def.id,
            requestId: editorRequestId() || "",
            reason: rec.error,
            retryable: true
          });
          phase = "blocked";
          updateSceneUI();
          syncPinToFrame();
          blockSubmit({
            message: rec.error,
            focus: reactivateBtn || checkBtn
          });
          return;
        }
        rec.phase = "active";
        phase = "active";
        updateSceneUI();
        finishConfirm();
      });
    }
    function submitNonConfirm(intent, submitter) {
      var rec = records[currentSceneId];
      function finish() {
        writeReviewPayload(intent);
        submitInFlight = true;
        // Defer past the in-flight submit event: the shell's first bubble
        // listener marks the form busy synchronously and only clears it in the
        // next task, so a same-task resubmit would be dropped.
        setTimeout(function () { requestFormSubmit(submitter); }, 0);
      }
      if (intent === "abort" || !rec || !hasUnsettledEdits()) {
        finish();
        return;
      }
      // revise/skip attempt a limited settlement. A timeout is recorded as an
      // unresolved request with its real id; no acknowledgement or batch is
      // fabricated for it.
      phase = "settling";
      updateSceneUI();
      sealSceneEdits(rec, 1200).then(function (res) {
        if (!res.ok) {
          rec.error = tt("scene_edit_sync_failed");
          rec.errors.push({
            code: res.error === "timeout" ? "drain-timeout" : "drain-failed",
            sceneId: rec.def.id,
            requestId: editorRequestId() || "",
            reason: rec.error,
            retryable: true
          });
        }
        phase = rec.phase === "active" ? "active" : "inactive";
        updateSceneUI();
        finish();
      });
    }

    // ---- message routing ----
    window.addEventListener("message", function (event) {
      var frame = currentFrame;
      if (!frame || event.source !== frame.contentWindow) return;
      var data = event.data;
      if (!data) return;
      if (data.dpbSceneActivation) {
        var activation = data.dpbSceneActivation;
        if (String(activation.protocolVersion) !== "1") return;
        acceptActivation(activation);
        return;
      }
      if (data.dpbSceneState) {
        var state = data.dpbSceneState;
        if (String(state.protocolVersion) !== "1") return;
        acceptState(state);
        return;
      }
      if (data.dpbSceneInvalidation) {
        var invalidation = data.dpbSceneInvalidation;
        if (String(invalidation.protocolVersion) !== "1") return;
        acceptInvalidation(invalidation);
        return;
      }
      if (data.dpbSceneReplayResult) {
        var replayResult = data.dpbSceneReplayResult;
        if (String(replayResult.protocolVersion) !== "1") return;
        var pendingReplay = pendingReplays[replayResult.requestId];
        if (!pendingReplay) return;
        if (!sameBinding(replayResult.binding, pendingReplay.rec.binding)) return;
        pendingReplay.finish(
          replayResult.status === "restored" ? "restored" : "failed",
          replayResult.segments || [],
          replayResult.reason || ""
        );
      }
    });

    // ---- wiring ----
    dirButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        selectDirection(btn.getAttribute("data-direction-id"));
      });
    });
    sceneButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        switchScene(btn.getAttribute("data-scene-id"));
      });
    });
    if (checkBtn) {
      checkBtn.addEventListener("click", toggleInspection);
    }
    if (feedbackInput) {
      feedbackInput.addEventListener("input", function () {
        var rec = records[currentSceneId];
        feedbackDirty = String(feedbackInput.value || "").trim() !==
          String((rec && rec.feedbackText) || "");
      });
      feedbackInput.addEventListener("change", function () {
        var rec = records[currentSceneId];
        if (!rec) return;
        commitSceneFeedback(rec, function (ok) {
          if (!ok) announce(tt("scene_feedback_failed"));
        });
      });
    }
    if (reactivateBtn) {
      reactivateBtn.addEventListener("click", function () {
        activateScene(currentSceneId);
      });
    }
    if (cancelNavBtn) {
      cancelNavBtn.addEventListener("click", function () {
        cancelNavigation();
      });
    }
    form.addEventListener("submit", interceptSceneSubmit, true);
    window.addEventListener("dpbSceneVisualEdited", function (event) {
      var detail = (event && event.detail) || {};
      var rec = records[currentSceneId];
      if (!rec) return;
      if (detail.sealed) {
        rec.lastVisualCount = 0;
        rec.lastVisualSignature = "";
        return;
      }
      var count = Number(detail.count) || 0;
      var signature = typeof detail.signature === "string"
        ? detail.signature : "";
      // A coalesced value change keeps the count; the signature is what
      // proves the published content moved, so the old inspection cannot ride
      // a changed value into confirm (F41).
      if (count === rec.lastVisualCount &&
          signature === rec.lastVisualSignature) return;
      rec.lastVisualCount = count;
      rec.lastVisualSignature = signature;
      if (rec.phase !== "active" && rec.phase !== "settling") return;
      rec.reviewRevision += 1;
      if (rec.inspection) rec.inspection = null;
      updateSceneUI();
    });

    function roveGroup(buttons) {
      if (!buttons.length) return;
      buttons.forEach(function (btn) {
        btn.addEventListener("keydown", function (event) {
          if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
          var list = buttons.filter(function (b) { return !b.hidden && !b.disabled; });
          var at = list.indexOf(document.activeElement);
          if (at < 0) return;
          event.preventDefault();
          var next = event.key === "ArrowRight"
            ? (at + 1) % list.length
            : (at - 1 + list.length) % list.length;
          list[next].focus();
        });
      });
    }
    roveGroup(dirButtons);
    roveGroup(sceneButtons);

    // T-174 opens the visual editor for scene collections. Each activation
    // rebases the editor through dpbSceneEditorContext; sealed wrappers are
    // replayed by the bridge, never by the editor ledger.
    var visualTabEl = document.getElementById("dpb-tab-visual");
    if (visualTabEl) {
      visualTabEl.disabled = false;
      visualTabEl.removeAttribute("aria-disabled");
      visualTabEl.removeAttribute("title");
    }
    if (visualPanel && !visualPanel.hidden) setRailView("annotations");

    var languageToggle = document.getElementById("dpb-language-toggle");
    if (languageToggle) {
      languageToggle.addEventListener("click", function () {
        clearTimeout(restoreInspectorTimer);
        restoreInspectorTimer = setTimeout(updateSceneUI, 0);
      });
    }

    window.DPB_SCENE_GATE = function () {
      return phase === "active";
    };
    window.DPB_SCENE_CAPTURE = captureAnchor;
    window.DPB_SCENE_NOTIFY = function (kind) {
      if (kind === "content") sceneContentChanged();
    };
    window.DPB_SCENE_FLOOR_ANCHORS = floorAnchors;
    // Test-only state hook: opt-in via the page's init script, never a
    // product API on the shipped page.
    if (window.DPB_SCENE_DEBUG_ENABLED === true) {
    window.DPB_SCENE_DEBUG = function () {
      return {
        currentSceneId: currentSceneId,
        phase: phase,
        selectedDirectionId: selectedDirectionId,
        requiredSceneIds: requiredSceneIds(),
        checkedSceneIds: checkedSceneIds(),
        navigationIntent: navigationIntent ? {
          sceneId: navigationIntent.sceneId,
          status: navigationIntent.status
        } : null,
        editorPending: editorPending(),
        editorRequestId: editorRequestId(),
        pendingStateIds: Object.keys(pendingStates),
        scenes: Object.keys(records).map(function (id) {
          return {
            sceneId: id,
            phase: records[id].phase,
            binding: records[id].binding,
            inspected: !!records[id].inspection,
            reviewRevision: records[id].reviewRevision,
            feedbackText: records[id].feedbackText,
            feedbackCount: records[id].feedback.length,
            feedbackDirty: feedbackDirty && id === currentSceneId,
            invalidations: records[id].invalidations.length,
            activationIds: records[id].receipts.map(function (receipt) {
              return receipt.binding && receipt.binding.activationId;
            }).filter(Boolean),
            visualBatches: (records[id].visualBatches || []).map(function (wrapper) {
              return {
                wrapperHash: wrapper.wrapperHash,
                activationId: wrapper.binding && wrapper.binding.activationId,
                edits: wrapper.batch.edits.length,
                live: wrapperIsLive(records[id], wrapper)
              };
            }),
            replayReceipts: records[id].replayReceipts.map(function (receipt) {
              return {
                requestId: receipt.requestId,
                status: receipt.status,
                activationId: receipt.binding && receipt.binding.activationId,
                hashes: receipt.originalWrapperHashes
              };
            })
          };
        })
      };
    };
    }
    window.DPB_SCENE_CANCEL_NAVIGATION = cancelNavigation;
    window.DPB_SCENE_CONFIRM_BLOCKER = function () {
      var blocker = confirmBlocker();
      return blocker ? blocker.message : "";
    };

    function initSceneCollection() {
      cfg.scenes.forEach(function (def) {
        defs[def.id] = def;
        records[def.id] = createRecord(def);
      });
      // Draft anchors from a previous page life carry no valid activation.
      anchors.length = 0;
      historyStack.length = 0;
      redoStack.length = 0;
      render();
      updateSceneUI();
      activateScene(currentSceneId);
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", initSceneCollection, {
        once: true
      });
    } else {
      initSceneCollection();
    }
  })();
  })();
