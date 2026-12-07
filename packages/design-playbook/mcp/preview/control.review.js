  // ---- control.review.js: drawer/review UI half of control.js ----
  // Concatenated at the review insertion marker in control.js by
  // control.py (_load_resources); both fragments share one IIFE scope.

  // ---- keycaps ----
  // The shell's chords are fixed, but how a key is drawn depends on the
  // keyboard in front of the reviewer, so the template carries only the chord
  // name and this fills the glyphs once.
  var KEYCAPS_COMMAND = { approve: "\u2318\u21b5", skip: "\u21e7Esc", abort: "\u21e7\u232b", undo: "\u2318Z", enter: "\u21b5", escape: "Esc" };
  var KEYCAPS_CTRL = { approve: "Ctrl+\u21b5", skip: "\u21e7Esc", abort: "\u21e7Del", undo: "Ctrl+Z", enter: "\u21b5", escape: "Esc" };
  function keycapSet() {
    var platform = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "";
    return /mac|iphone|ipad/i.test(platform) ? KEYCAPS_COMMAND : KEYCAPS_CTRL;
  }
  (function fillKeycaps() {
    var caps = keycapSet();
    Array.prototype.forEach.call(document.querySelectorAll("kbd[data-kbd]"), function (el) {
      var cap = caps[el.getAttribute("data-kbd")];
      if (cap) el.textContent = cap;
    });
  })();

  // ---- annotation list rendering (v9 cards) ----
  function kindChip(anchor) {
    if (["draw", "box", "pin", "copy", "layout", "visual"].indexOf(anchor.tag) >= 0) {
      return tt("tag_" + anchor.tag);
    }
    return tt(String(anchor.selector).charAt(0) === "@" ? "tag_note" : "tag_element");
  }
  function visibleAnchors() {
    return anchors.map(function (a, i) { return { a: a, i: i }; }).filter(function (x) {
      if (filter === "pending") return !resolvedSet[x.a.selector];
      if (filter === "resolved") return !!resolvedSet[x.a.selector];
      return true;
    });
  }
  function render(persistDraft) {
    listEl.innerHTML = "";
    var liveSelectors = {};
    anchors.forEach(function (a) { liveSelectors[a.selector] = true; });
    Object.keys(floatMap).forEach(function (sel) {
      if (!liveSelectors[sel]) removeBubble(sel);
    });
    listEl.classList.toggle("has-items", anchors.length > 0);
    if (!visibleAnchors().length) {
      listEl.innerHTML = '<div class="dpb-anchor-empty">'
        + '<svg viewBox="0 0 16 16" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2.5v11M2.5 8h11"/><circle cx="8" cy="8" r="5.5"/></svg>'
        + '<div class="dpb-anchor-empty-title">' + esc(tt(anchors.length ? "filtered_empty_title" : "drawer_empty_title")) + '</div>'
        + '<p class="dpb-anchor-empty-desc">' + esc(tt(anchors.length ? "filtered_empty_desc" : "drawer_empty_desc")) + '</p>'
        + '</div>';
      syncHidden();
      updateCounts();
      renderDrawStrokes();
      renderFreePins();
      syncAnchorsToFrame();
      if (persistDraft !== false) scheduleDraft();
      return;
    }
    var entered = [];
    anchors.forEach(function (a, idx) {
      var isFresh = !!a.__fresh;
      var row = document.createElement("div");
      row.className = "dpb-anchor"
        + (idx === activeIdx ? " dpb-active" : "")
        + (resolvedSet[a.selector] ? " dpb-resolved" : "")
        + (isFresh ? " dpb-anchor-enter" : "");
      if (isFresh) entered.push(row);
      if (filter === "resolved" && !resolvedSet[a.selector]) row.style.display = "none";
      if (filter === "pending" && resolvedSet[a.selector]) row.style.display = "none";
      row.innerHTML =
        '<div class="dpb-anchor-meta">'
        + '<span class="dpb-anchor-n">' + (idx + 1) + "</span>"
        + '<span class="dpb-anchor-kind">' + esc(kindChip(a)) + "</span>"
        + '<span class="dpb-anchor-sel" title="' + esc(a.selector) + '">' + esc(a.selector) + "</span>"
        + "</div>"
        + '<div class="dpb-anchor-row">'
        + '<input type="text" data-i="' + idx + '" aria-label="' + esc(tt("anchor_num_pre") + (idx + 1) + tt("anchor_num_post")) + '" placeholder="' + esc(tt("anchor_placeholder")) + '" value="' + esc(a.comment) + '" />'
        + '<button type="button" class="dpb-anchor-rm" data-rm="' + idx + '" aria-label="' + esc(tt("remove_num_pre") + (idx + 1)) + '">' + esc(tt("remove")) + "</button>"
        + "</div>"
        + '<div class="dpb-anchor-foot">'
        + '<button type="button" class="dpb-anchor-resolve" data-rs="' + idx + '">'
        + (resolvedSet[a.selector] ? esc(tt("reopen")) : esc(tt("mark_resolved")))
        + "</button>"
        + '<span class="dpb-anchor-id">#' + (idx + 1) + "</span>"
        + "</div>";
      row.addEventListener("click", function (ev) {
        if (ev.target.closest("input, button")) return;
        focusAnchor(idx);
      });
      listEl.appendChild(row);
      ensureBubble(a, idx);
    });
    syncHidden();
    updateCounts();
    renderDrawStrokes();
    renderFreePins();
    syncAnchorsToFrame();
    entered.forEach(function (el) { clearEntranceClass(el, "dpb-anchor-enter"); });
    anchors.forEach(function (a) { delete a.__fresh; });
    if (persistDraft !== false) scheduleDraft();
  }
  // ---- readiness publication (single owner) ----
  // The visual editor panel shows the next step rather than a submit button, so
  // it must not re-derive readiness: the floor mirror lives here once and is
  // published. The panel reads only the ready flag.
  var publishedGate = null;
  function publishReviewGate(ready) {
    if (publishedGate === ready) return;
    publishedGate = ready;
    document.dispatchEvent(new CustomEvent("dpbReviewReady", {
      detail: { ready: ready },
    }));
  }
  function updateCounts() {
    var n = anchors.length;
    var pending = anchors.filter(function (a) { return !resolvedSet[a.selector]; }).length;
    if (countBadge) countBadge.textContent = String(pending);
    if (reopenBadge) reopenBadge.textContent = String(pending);
    var fa = document.getElementById("dpb-filter-n-all");
    var fp = document.getElementById("dpb-filter-n-pending");
    var fr = document.getElementById("dpb-filter-n-resolved");
    if (fa) fa.textContent = String(n);
    if (fp) fp.textContent = String(pending);
    if (fr) fr.textContent = String(n - pending);
    updateStatus();
  }
  function updateStatus() {
    // Decision authority lives in the header bar and nowhere else. The rail
    // reports whether the round is ready and names the action to take, which is
    // what removes the wrong-submit trap a second identically-valued submit
    // created: its label promised a change request while its value approved.
    var ready = isSubstantive();
    var noteLabel = ttN(anchors.length === 1 ? "approve_ready_one" : "approve_ready", anchors.length);
    var headerLabel = ready ? (anchors.length ? noteLabel : tt("approve_ready_plain")) : tt("approve_not_ready");
    var btn = document.getElementById("dpb-btn-approve");
    var label = document.getElementById("dpb-approve-label");
    if (btn) {
      btn.classList.toggle("dpb-approve-ready", ready);
      btn.classList.toggle("dpb-approve-muted", !ready);
    }
    if (label) label.textContent = headerLabel;
    var status = document.getElementById("dpb-rail-status");
    if (status) {
      status.setAttribute("data-ready", ready ? "true" : "false");
      status.textContent = ready ? tt("rail_status_ready") : tt("rail_status_waiting");
    }
    publishReviewGate(ready);
  }

  // list interactions (delegated)
  listEl.addEventListener("input", function (e) {
    var input = e.target.closest("input[data-i]");
    if (!input) return;
    var idx = parseInt(input.getAttribute("data-i"), 10);
    anchors[idx].comment = input.value;
    var bubble = floatMap[anchors[idx].selector];
    if (bubble) {
      var noteEl = bubble.querySelector(".dpb-float-note");
      if (noteEl) noteEl.textContent = input.value;
    }
    postToFrame({ dpbPinNote: { selector: anchors[idx].selector, comment: input.value } });
    syncHidden();
    updateStatus();
    scheduleDraft();
    // An annotation change is review content: a scene collection's earlier
    // "checked" credit stops counting until the scene is re-checked.
    if (typeof window.DPB_SCENE_NOTIFY === "function") {
      window.DPB_SCENE_NOTIFY("content");
    }
  });
  // Return in an anchor note keeps the note and leaves the field. It never
  // reaches the form: the blur commits the edit through the change listener.
  listEl.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" || e.isComposing || e.keyCode === 229) return;
    if (e.ctrlKey || e.metaKey) return;
    var input = e.target.closest("input[data-i]");
    if (!input) return;
    e.preventDefault();
    input.blur();
  });
  // C4: comment-edit before-snapshots keyed by anchor index (NOT hung on the
  // input DOM node - render() rebuilds rows and would drop node-bound state,
  // making that edit un-undoable).
  var beforeEdits = {};
  listEl.addEventListener("focusin", function (e) {
    var t = e.target.closest("input[data-i]");
    if (!t) return;
    beforeEdits[t.getAttribute("data-i")] = anchorSnapshot();
  });
  // comment edits enter the undo stack at their commit point
  // (change = blur/Enter), not on every keystroke.
  listEl.addEventListener("change", function (e) {
    var t = e.target.closest("input[data-i]");
    if (!t) return;
    var key = t.getAttribute("data-i");
    var before = beforeEdits[key];
    if (before != null && before !== anchorSnapshot()) {
      pushHistorySnapshot(before);
    }
    delete beforeEdits[key];
  });
  listEl.addEventListener("click", function (e) {
    var rm = e.target.closest("[data-rm]");
    if (rm) {
      var idx = parseInt(rm.getAttribute("data-rm"), 10);
      pushHistory();
      var removed = anchors.splice(idx, 1)[0];
      if (removed) delete resolvedSet[removed.selector];
      if (activeIdx >= anchors.length) activeIdx = anchors.length - 1;
      render();
      if (typeof window.DPB_SCENE_NOTIFY === "function") {
        window.DPB_SCENE_NOTIFY("content");
      }
      return;
    }
    var rs = e.target.closest("[data-rs]");
    if (rs) {
      var i2 = parseInt(rs.getAttribute("data-rs"), 10);
      var sel = anchors[i2].selector;
      if (resolvedSet[sel]) {
        delete resolvedSet[sel];
      } else {
        resolvedSet[sel] = true;
      }
      render();
      if (typeof window.DPB_SCENE_NOTIFY === "function") {
        window.DPB_SCENE_NOTIFY("content");
      }
      return;
    }
  });

  // ---- focus / roam (J/K) ----
  function focusAnchor(idx) {
    if (idx < 0 || idx >= anchors.length) return;
    // Roaming or locating an anchor must surface its card — jump
    // back to the annotations view when the criteria tab holds the rail.
    if (specViewActive()) setSpecPanel(false);
    activeIdx = idx;
    var rows = listEl.querySelectorAll(".dpb-anchor");
    for (var i = 0; i < rows.length; i++) rows[i].classList.remove("dpb-active");
    var row = listEl.querySelector('.dpb-anchor input[data-i="' + idx + '"]');
    if (row && row.closest(".dpb-anchor")) {
      row.closest(".dpb-anchor").classList.add("dpb-active");
      try { row.closest(".dpb-anchor").scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (e) {}
    }
    var a = anchors[idx];
    if (a.el) {
      try { a.el.scrollIntoView({ behavior: "smooth", block: "center" }); } catch (e) {}
    }
    postToFrame({ dpbPinLocate: { selector: a.selector } });
    anchors.forEach(ensureBubble);
    repositionAll();
    renderFreePins();
    syncAnchorsToFrame();
  }
  function roam(dir) {
    if (!anchors.length) return;
    activeIdx = (activeIdx + dir + anchors.length) % anchors.length;
    focusAnchor(activeIdx);
  }
  document.getElementById("dpb-roam-prev").addEventListener("click", function () { roam(-1); });
  document.getElementById("dpb-roam-next").addEventListener("click", function () { roam(1); });

  // ---- filters ----
  function setFilter(f) {
    filter = f;
    ["all", "pending", "resolved"].forEach(function (k) {
      var b = document.getElementById("dpb-filter-" + k);
      if (b) b.setAttribute("aria-pressed", k === f ? "true" : "false");
    });
    render();
  }
  ["all", "pending", "resolved"].forEach(function (k) {
    var b = document.getElementById("dpb-filter-" + k);
    if (b) b.addEventListener("click", function () { setFilter(k); });
  });

  // The free-note drawer input is gone — element comments are typed
  // in the in-context popover (control.js) and this drawer keeps only the
  // optional overall feedback field. No detached @note anchors can be created.

  // ---- readiness (I4 floor mirror) ----
  function feedbackValue() { return field ? field.value : ""; }
  function hasUnflushedVisualEdits() {
    // Offline-agnostic on purpose: this is what decides whether a drain is
    // needed, and a drain while the bridge is down must fail closed rather than
    // be skipped, which would silently drop the edit.
    return typeof window.dpbHasPendingVisualEdits === "function" &&
      !!window.dpbHasPendingVisualEdits();
  }
  function editorCanFlush() {
    // The readiness mirror must not promise a submission the editor cannot
    // perform. An offline bridge or a stale route makes the flush impossible,
    // so the round is not ready however many drafts are sitting there.
    var state = typeof window.dpbVisualEditorState === "function"
      ? window.dpbVisualEditorState() : null;
    return !!(state && state.ready && !state.stale);
  }
  function hasEffectiveVisualEdits() {
    // Mirror of the adapter floor (integrity.evaluate_feedback_floor): the batch
    // the editor published is substantive only when it is still pending (a stale
    // batch is refused by the transaction, so readiness must not claim
    // otherwise), the reviewer composed the edit rather than the prototype or an
    // agent tool, and its NET effect changes a value - a no-op edit or a chain
    // undone back to its baseline cannot stand in for notes. The net-effect key
    // omits viewport and kind on purpose: the editor has one shared DOM, so a
    // change and its reversal under different labels, or under a different kind
    // field, touch the same element and net to nothing. A CSS value that differs
    // only in case renders identically and is not a review; text stays exact.
    // Readiness stays owned here; the editor only publishes state.
    var batch = window.DPB_VISUAL_EDIT_BATCH;
    var contract = DPBUI.visualContract;
    if (!batch || batch.status !== contract.STATUS_PENDING) return false;
    if (!batch.edits || !batch.edits.length) return false;
    var net = {};
    batch.edits.forEach(function (e) {
      if (e.source !== contract.SHELL_SOURCE) return;
      var key = [e.locator, e.property].join("\u0000");
      var original = Object.prototype.hasOwnProperty.call(net, key) ? net[key][0] : e.oldValue;
      net[key] = [original, e.newValue, e.kind];
    });
    return Object.keys(net).some(function (k) {
      var pair = net[k];
      var cssKind = contract.CSS_KINDS.indexOf(pair[2]) >= 0;
      var original = String(pair[0] == null ? "" : pair[0]);
      var final = String(pair[1] == null ? "" : pair[1]);
      if (!cssKind) return original !== final;
      return original.trim().toLowerCase() !== final.trim().toLowerCase();
    });
  }
  // Mirror of the adapter floor (integrity.evaluate_feedback_floor): when ANY
  // anchor exists, every anchor must carry a non-empty trimmed selector and
  // comment (feedback alone cannot compensate, and an incomplete anchor cannot
  // be rescued by visual edits); with no anchors, non-empty feedback OR an
  // effective visual edit is substantive. No minimum length (ADR-0008, amended
  // 2026-10-08). The rule text has two owners by necessity (this live mirror
  // and the authoritative Python floor), so they are kept in sync by an
  // executable check instead of by comment:
  // tests/preview/test_floor_mirror.py runs THIS function in node against the
  // Python floor over a shared case table.
  function dpbFloorVerdict(state) {
    var list = state.anchors || [];
    if (list.length) {
      return list.every(function (a) {
        return Boolean(a && typeof a === "object") &&
          String(a.selector || "").trim() !== "" &&
          String(a.comment || "").trim() !== "";
      });
    }
    return String(state.feedback || "").trim() !== "" || Boolean(state.effectiveEdit) ||
      Boolean(state.flushableEdit);
  }
  window.dpbFloorVerdict = dpbFloorVerdict;
  function isSubstantive() {
    var floorAnchors = typeof window.DPB_SCENE_FLOOR_ANCHORS === "function"
      ? window.DPB_SCENE_FLOOR_ANCHORS() : anchors;
    return dpbFloorVerdict({
      anchors: floorAnchors,
      feedback: feedbackValue(),
      effectiveEdit: hasEffectiveVisualEdits(),
      flushableEdit: editorCanFlush() && hasUnflushedVisualEdits(),
    });
  }
  function setReadiness() { updateStatus(); }
  if (field) field.addEventListener("input", function () { setReadiness(); scheduleDraft(); });
  // The editor publishes the pending batch; readiness still re-evaluates here,
  // in the single owner, because an effective visual edit can satisfy the floor
  // on its own (ADR-0008 amendment 2026-10-08).
  document.addEventListener("dpbVisualEditsChanged", function () { updateStatus(); });

  // ---- rail collapse (unified rail) ----
  function setDrawer(open, quiet) {
    inspector.classList.toggle("dpb-collapsed", !open);
    inspector.inert = !open;
    document.getElementById("dpb-drawer-toggle").setAttribute("aria-expanded", open ? "true" : "false");
    reopenTab.hidden = open;
  }
  setDrawer(true, true);
  document.getElementById("dpb-drawer-toggle").addEventListener("click", function () { setDrawer(inspector.classList.contains("dpb-collapsed")); });
  document.getElementById("dpb-inspector-close").addEventListener("click", function () { setDrawer(false); });
  reopenTab.addEventListener("click", function () { setDrawer(true); });

  // ---- abort popover (Scheme A′) ----
  var abortBtn = document.getElementById("dpb-abort");
  var abortStatus = document.getElementById("dpb-abort-status");
  var abortPopover = document.getElementById("dpb-abort-popover");
  var abortCancel = document.getElementById("dpb-abort-cancel");
  var abortConfirm = document.getElementById("dpb-abort-confirm");
  function abortPopoverOpen() { return !!(abortPopover && !abortPopover.hidden); }
  function clearAbortPopoverPosition() {
    if (abortPopover) { abortPopover.style.left = ""; abortPopover.style.top = ""; }
  }
  function positionAbortPopover() {
    if (!abortPopover || !abortBtn) return;
    var r = abortBtn.getBoundingClientRect();
    var pw = abortPopover.offsetWidth || 240;
    var left = Math.max(8, Math.min(r.left + r.width / 2 - pw / 2, window.innerWidth - pw - 8));
    abortPopover.style.setProperty("--dpb-pop-left", left + "px");
    abortPopover.style.setProperty("--dpb-pop-top", (r.bottom + 8 + window.scrollY) + "px");
  }
  function showAbortPopover() {
    if (!abortPopover) return;
    abortPopover.hidden = false;
    positionAbortPopover();
    if (abortBtn) {
      abortBtn.setAttribute("aria-expanded", "true");
      abortBtn.classList.add("is-armed");
    }
    if (abortCancel) abortCancel.focus();
  }
  function hideAbortPopover(announceCancel) {
    var wasOpen = abortPopoverOpen();
    abortPopover.hidden = true;
    clearAbortPopoverPosition();
    if (abortBtn) {
      abortBtn.setAttribute("aria-expanded", "false");
      abortBtn.classList.remove("is-armed");
    }
    if (abortStatus) {
      abortStatus.textContent = (announceCancel && wasOpen) ? tt("abort_cancelled") : "";
    }
    if (wasOpen && abortBtn) abortBtn.focus();
  }
  if (abortBtn) abortBtn.addEventListener("click", function (e) {
    e.preventDefault();
    e.stopPropagation();
    if (abortPopoverOpen()) hideAbortPopover();
    else showAbortPopover();
  });
  if (abortCancel) abortCancel.addEventListener("click", function () { hideAbortPopover(true); });
  // Click elsewhere in the shell dismisses the abort popover.
  root.addEventListener("click", function (e) {
    if (!abortPopoverOpen()) return;
    if (e.target.closest && e.target.closest(".dpb-abort-wrap")) return;
    hideAbortPopover(true);
  });
  window.addEventListener("resize", function () { if (abortPopoverOpen()) positionAbortPopover(); });

  // ---- skip confirmation ----
  // The keyboard path to Skip asks first, the same way Shift+Delete asks
  // before an abort. The popover's own submit carries the skip choice, so the
  // submit listener still owns the drain and the decision.
  var skipBtn = document.getElementById("dpb-btn-skip");
  var skipPopover = document.getElementById("dpb-skip-popover");
  var skipCancel = document.getElementById("dpb-skip-cancel");
  var skipStatus = document.getElementById("dpb-skip-status");
  function skipPopoverOpen() { return !!(skipPopover && !skipPopover.hidden); }
  function positionSkipPopover() {
    if (!skipPopover || !skipBtn) return;
    var r = skipBtn.getBoundingClientRect();
    var pw = skipPopover.offsetWidth || 240;
    var left = Math.max(8, Math.min(r.left + r.width / 2 - pw / 2, window.innerWidth - pw - 8));
    skipPopover.style.setProperty("--dpb-pop-left", left + "px");
    skipPopover.style.setProperty("--dpb-pop-top", (r.bottom + 8 + window.scrollY) + "px");
  }
  function showSkipPopover() {
    if (!skipPopover) return;
    skipPopover.hidden = false;
    positionSkipPopover();
    if (skipBtn) skipBtn.setAttribute("aria-expanded", "true");
    if (skipCancel) skipCancel.focus();
  }
  function hideSkipPopover(announceCancel) {
    if (!skipPopover) return;
    var wasOpen = skipPopoverOpen();
    skipPopover.hidden = true;
    if (skipBtn) skipBtn.setAttribute("aria-expanded", "false");
    if (skipStatus) skipStatus.textContent = (announceCancel && wasOpen) ? tt("skip_cancelled") : "";
    if (wasOpen && skipBtn) skipBtn.focus();
  }
  if (skipCancel) skipCancel.addEventListener("click", function () { hideSkipPopover(true); });
  root.addEventListener("click", function (e) {
    if (!skipPopoverOpen()) return;
    if (e.target.closest && e.target.closest(".dpb-skip-wrap")) return;
    hideSkipPopover(true);
  });
  window.addEventListener("resize", function () { if (skipPopoverOpen()) positionSkipPopover(); });

  // All modal review UI shares focus ownership and background isolation.
  var activeReviewDialog = null;
  var dialogReturnFocus = null;
  function setReviewDialog(dialog, show, initialFocus) {
    if (!dialog) return;
    if (show) {
      if (activeReviewDialog === dialog) return;
      if (activeReviewDialog) setReviewDialog(activeReviewDialog, false);
      hideAbortPopover(false);
      dialogReturnFocus = document.activeElement;
      activeReviewDialog = dialog;
      dialog.hidden = false;
      dialog.setAttribute("aria-hidden", "false");
      form.inert = true;
      if (initialFocus) initialFocus.focus();
      return;
    }
    dialog.hidden = true;
    dialog.setAttribute("aria-hidden", "true");
    if (activeReviewDialog !== dialog) return;
    activeReviewDialog = null;
    form.inert = false;
    var target = dialogReturnFocus;
    dialogReturnFocus = null;
    if (!target || target === document.body || !target.isConnected) {
      target = document.getElementById("dpb-shortcuts-btn");
    }
    if (target) target.focus();
  }

  function trapDialogTab(e, dialog) {
    var items = Array.from(dialog.querySelectorAll(
      'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
    )).filter(function (el) { return el.getClientRects().length && !el.closest("[hidden], [inert]"); });
    var first = items[0];
    var last = items[items.length - 1];
    if (!first) { e.preventDefault(); return; }
    var outside = !dialog.contains(document.activeElement);
    if (outside || (e.shiftKey && document.activeElement === first) || (!e.shiftKey && document.activeElement === last)) {
      e.preventDefault();
      (e.shiftKey ? last : first).focus();
    }
  }

  // ---- shortcut modal ----
  // One store, one write point for the single-key switch. The key string and
  // the stored values are unchanged, so a preference set before this move
  // still resolves. Kept here rather than in the shared core because only the
  // review shell reads this preference.
  DPBUI.singleKeys = (function () {
    var STORAGE_KEY = "dpb.singlekeys.v1";

    function on() {
      try { return localStorage.getItem(STORAGE_KEY) !== "off"; }
      catch (err) { return true; }
    }

    function set(next) {
      try { localStorage.setItem(STORAGE_KEY, next ? "on" : "off"); }
      catch (err) { /* private mode: the switch lasts for this page only */ }
    }

    return {
      STORAGE_KEY: STORAGE_KEY,
      on: on,
      set: set,
    };
  })();
  var singleKeysToggle = document.getElementById("dpb-singlekeys-toggle");
  if (singleKeysToggle) {
    singleKeysToggle.checked = DPBUI.singleKeys.on();
    singleKeysToggle.addEventListener("change", function () {
      DPBUI.singleKeys.set(singleKeysToggle.checked);
    });
  }
  function toggleModal(show) {
    setReviewDialog(modal, show, document.getElementById("dpb-shortcut-close"));
  }
  document.getElementById("dpb-shortcuts-btn").addEventListener("click", function () { toggleModal(true); });
  document.getElementById("dpb-shortcut-close").addEventListener("click", function () { toggleModal(false); });
  document.getElementById("dpb-shortcut-ok").addEventListener("click", function () { toggleModal(false); });
  modal.addEventListener("click", function (e) { if (e.target === modal) toggleModal(false); });

  // ---- language toggle (L) ----
  function toggleLanguage() {
    DPBUI.i18n.setLang(DPBUI.i18n.getLang() === "zh" ? "en" : "zh");
    applyLanguage();
    render();
  }
  document.getElementById("dpb-language-toggle").addEventListener("click", toggleLanguage);

  // ---- submit: ADR-0008 advisory floor + skip pass-through ----
  function isSkipChoice(choice) {
    // ADR-0008: i18n.py SKIP_LABELS is the single label source, injected here
    // as the full cross-locale set. Hardcoding the words would silently break
    // the Skip button in any locale added later, while transaction.py kept up.
    var c = String(choice || "").trim().toLowerCase();
    var labels = window.DPB_SKIP_LABELS || [];
    for (var i = 0; i < labels.length; i++) {
      if (c === String(labels[i]).toLowerCase()) return true;
    }
    return false;
  }
  function setHintGate(on) {
    if (!hint) return;
    hint.classList.toggle("is-on", !!on);
  }
  var isFlushingVisualEdits = false;
  function executeApprovedSubmit(triggerBtn, opts) {
    // Skip is an explicit non-confirm disposition, so it drains the pending
    // batch but must not be held to the confirm floor.
    var requireSubstantive = !opts || opts.requireSubstantive !== false;
    var submitter = triggerBtn || approveBtn;
    if (requireSubstantive) {
      if (draftPopoverOpen() && annoInput && annoInput.value.trim()) saveDraftAnchor();
      if (!isSubstantive()) {
        if (field) {
          field.setAttribute("aria-invalid", "true");
          field.classList.remove("is-shaking");
          void field.offsetWidth;
          field.classList.add("is-shaking");
          setTimeout(function () { field.focus(); }, 0);
        }
        setHintGate(true);
        announce(tt("field_hint"));
        setDrawer(true, true);
        setSpecPanel(false);
        if (submitter) {
          submitter.classList.remove("is-shaking");
          void submitter.offsetWidth;
          submitter.classList.add("is-shaking");
        }
        return;
      }
    }

    var hasPending = hasUnflushedVisualEdits();
    if (!hasPending) {
      if (submitter) form.requestSubmit(submitter); else form.requestSubmit();
      return;
    }

    if (isFlushingVisualEdits) return;
    isFlushingVisualEdits = true;

    if (approveBtn) approveBtn.classList.add("dpb-btn-loading");
    if (submitter && submitter !== approveBtn) {
      submitter.classList.add("dpb-btn-loading");
    }
    var artInner = document.getElementById("dpb-artboard-inner");
    if (artInner) artInner.setAttribute("aria-busy", "true");
    announce(tt("visual_draining"));

    function finishLoading() {
      isFlushingVisualEdits = false;
      if (approveBtn) approveBtn.classList.remove("dpb-btn-loading");
      if (submitter && submitter !== approveBtn) {
        submitter.classList.remove("dpb-btn-loading");
      }
      if (artInner) artInner.setAttribute("aria-busy", "false");
      announce("");
    }

    var drainPromise = typeof window.dpbDrainVisualEdits === "function"
      ? window.dpbDrainVisualEdits()
      : Promise.resolve({ ok: true });

    drainPromise.then(function (res) {
      finishLoading();
      if (!res || res.ok === false) {
        toast(tt("visual_drain_failed"), { error: true });
        return;
      }
      // Re-evaluate after the drain: an edit that turned out to be a no-op must
      // not become a doomed submit. The mirror now sees the published batch.
      if (requireSubstantive && !isSubstantive()) {
        setHintGate(true);
        announce(tt("field_hint"));
        setDrawer(true, true);
        setSpecPanel(false);
        return;
      }
      // Defer past the in-flight submit event: submitting from inside the
      // promise that the same event is awaiting lets the browser drop it, which
      // made a collapsed-rail header click need a second press.
      setTimeout(function () {
        if (submitter) form.requestSubmit(submitter); else form.requestSubmit();
      }, 0);
    }).catch(function () {
      finishLoading();
      toast(tt("visual_drain_failed"), { error: true });
    });
  }

  // Several requesters reach the form (Ctrl/Cmd+Enter via submitPrimary, the
  // Skip confirmation, and native button activation), but the submit
  // listener below owns every decision (floor gate, drain, allow), so no
  // requester can pick a different path than another.
  function submitPrimary() {
    var targetBtn = document.getElementById("dpb-btn-approve");
    if (draftPopoverOpen() && annoInput && annoInput.value.trim()) saveDraftAnchor();
    if (targetBtn) form.requestSubmit(targetBtn); else form.requestSubmit();
  }

  form.addEventListener("submit", function (e) {
    // Scene collections own their submit preflight and drain in control.js;
    // this legacy listener must not run a second visual-batch gate after an
    // activation's segment has been sealed.
    if (window.DPB_SCENE_SET) return;
    // A mouse click on any submit trigger must not silently drop an
    // uncommitted draft — fold it first (same defense as the Ctrl+Enter path).
    if (draftPopoverOpen() && annoInput && annoInput.value.trim()) saveDraftAnchor();
    syncCriteriaHidden();
    var submitter = e.submitter;
    var choice = submitter && submitter.name === "choice" ? submitter.value : "";
    if (!choice || choice === "__abort__") { clearDraft(); return; }
    if (isSkipChoice(choice)) {
      if (skipPopoverOpen()) hideSkipPopover(false);
      if (field) field.removeAttribute("aria-invalid");
      setHintGate(false);
      clearDraft();
      // Skip must still drain. Returning here dropped an in-flight visual edit
      // silently, because the hidden batch only holds what was already published.
      if (hasUnflushedVisualEdits()) {
        e.preventDefault();
        e.stopImmediatePropagation();
        executeApprovedSubmit(submitter, { requireSubstantive: false });
      }
      return;
    }
    if (isSubstantive()) {
      var hasPending = typeof window.dpbHasPendingVisualEdits === "function" && window.dpbHasPendingVisualEdits();
      if (hasPending) {
        e.preventDefault();
        // Downstream submit listeners must see only the drained, admitted event.
        e.stopImmediatePropagation();
        executeApprovedSubmit(submitter);
        return;
      }
      if (field) field.removeAttribute("aria-invalid");
      setHintGate(false);
      // Anchor comments are folded into the feedback block by the Python
      // adapter (_format_feedback) at collect time (ADR-0013).
      clearDraft();
      return;
    }
    e.preventDefault();
    if (field) {
      field.setAttribute("aria-invalid", "true");
      field.classList.remove("is-shaking");
      void field.offsetWidth;
      field.classList.add("is-shaking");
      setTimeout(function () { field.focus(); }, 0);
    }
    setHintGate(true);
    announce(tt("field_hint"));
    setDrawer(true, true);
    setSpecPanel(false);
    // The muted trigger shakes too — the blocked click explains why.
    if (approveBtn) {
      approveBtn.classList.remove("is-shaking");
      void approveBtn.offsetWidth;
      approveBtn.classList.add("is-shaking");
    }
  });
  // The standalone "keep notes, decide later" action is gone —
  // annotation drafts keep autosaving (scheduleDraft) and the rail now carries a
  // single fixed submission action instead of two competing ones.

  // ---- keyboard map (v10) ----
  function isTextEditingTarget(el) {
    if (!el) return false;
    return el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable;
  }
  function handleKeyDown(e) {
    // An IME's Enter commits composition, never a comment or review decision.
    if (e.isComposing || e.keyCode === 229) return;
    var dialog = activeReviewDialog || (abortPopoverOpen() ? abortPopover : null) ||
      (skipPopoverOpen() ? skipPopover : null);
    if (dialog) {
      if (e.key === "Escape") {
        e.preventDefault();
        if (dialog === modal) toggleModal(false);
        else if (dialog === skipPopover) hideSkipPopover(true);
        else hideAbortPopover(true);
      } else if (e.key === "Tab") {
        trapDialogTab(e, dialog);
      } else if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
        e.preventDefault();
      }
      // Native button activation stays available, but background shortcuts do not.
      return;
    }
    var activeEl = document.activeElement;
    // Skip is a global channel and must survive a focused property field. A
    // property edit has no use for Shift+Escape, so this runs before the
    // editor-field isolation below, which otherwise swallowed it. The key only
    // opens the confirmation; it never submits on its own.
    if (e.shiftKey && e.key === "Escape") {
      e.preventDefault();
      showSkipPopover();
      return;
    }
    // Property edits own Enter (including modifier variants), never a review decision.
    if (isTextEditingTarget(activeEl) && activeEl.closest("#dpb-react-editor-root")) return;
    // Ctrl/Cmd+Enter is the global approve channel - it must fire even while
    // a textarea/input has focus (v9 keymap). An open draft with text is
    // committed first so Ctrl+Enter never silently discards a written note.
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      if (draftPopoverOpen() && annoInput && annoInput.value.trim()) saveDraftAnchor();
      submitPrimary();
      return;
    }
    // Skip shares approve's global channel, including focused feedback fields.
    if (isTextEditingTarget(activeEl)) {
      return;
    }
    if (e.code === "Space" && !isSpaceDown) {
      if (activeEl && activeEl.closest('button, a[href], summary, [role="button"]')) return;
      e.preventDefault();
      isSpaceDown = true;
      if (!isPanning) canvas.style.cursor = "grab";
      return;
    }
    var k = e.key.toLowerCase();
    if (e.key === "?" || (e.shiftKey && e.key === "/")) {
      e.preventDefault(); toggleModal(true); return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      if (draftPopoverOpen()) {
        cancelDraft(true);
      } else if (!coachmark.hidden) {
        hideCoachmark(true);
      } else if (mode === "preview") {
        setMode("annotate");
        if (tool !== "select") setTool("select");
      } else if (tool !== "select") {
        setTool("select");
      }
      return;
    }
    if ((e.ctrlKey || e.metaKey) && (k === "z" || k === "y")) {
      // The visual editor owns its own history. Annotation history answers
      // otherwise, and also when the click destroyed the focused control so
      // focus fell back to the body. A review control in the header owns
      // neither, so Ctrl+Z there must not reach the annotation stack.
      if (activeEl && activeEl.closest("#dpb-react-editor-root, #dpb-visual-view")) return;
      if (activeEl && activeEl.closest("#dpb-canvas") && document.getElementById("dpb-tab-visual").getAttribute("aria-selected") === "true") return;
      var neutralFocus = !activeEl || activeEl === document.body ||
        activeEl === document.documentElement;
      if (!neutralFocus && !activeEl.closest(
        "#dpb-annotations-view, #dpb-anno-popover, #dpb-toolbar, #dpb-canvas, #dpb-tab-annotations"
      )) return;
      e.preventDefault();
      if (e.shiftKey || k === "y") redo(); else undo();
      return;
    }
    if (e.shiftKey && (e.key === "Delete" || e.key === "Backspace")) {
      e.preventDefault();
      if (abortPopoverOpen()) hideAbortPopover();
      else showAbortPopover();
      return;
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (!DPBUI.singleKeys.on()) return;
    if (k === "l") { e.preventDefault(); toggleLanguage(); return; }
    if (k === "h") { e.preventDefault(); setTool(tool === "hand" ? "select" : "hand"); return; }
    if (k === "j") { e.preventDefault(); roam(1); return; }
    if (k === "k") { e.preventDefault(); roam(-1); return; }
    if (k === "v") { e.preventDefault(); setMode("preview"); setTool("select", true); return; }
    if (k === "s") { e.preventDefault(); setDrawer(true, true); setSpecPanel(true); return; }
    if (k === "d") { e.preventDefault(); setTool(tool === "draw" ? "select" : "draw"); return; }
    if (k === "b") { e.preventDefault(); setTool(tool === "box" ? "select" : "box"); return; }
    if (k === "r") { e.preventDefault(); setTool(tool === "ruler" ? "select" : "ruler"); return; }
    if (k === "p") { e.preventDefault(); setTool("select"); setMode("annotate"); return; }
    if (k === "a") { e.preventDefault(); setTool("select"); return; }
    if (e.key === "=" || e.key === "+") { e.preventDefault(); handleZoom(0.1); return; }
    if (e.key === "-" || e.key === "_") { e.preventDefault(); handleZoom(-0.1); return; }
    if (e.key === "0") { e.preventDefault(); fitCanvas(); return; }
    // Direct viewport switching (1 desktop / 2 tablet / 3 mobile).
    if (e.key === "1") { e.preventDefault(); setViewport("desktop"); return; }
    if (e.key === "2") { e.preventDefault(); setViewport("tablet"); return; }
    if (e.key === "3") { e.preventDefault(); setViewport("mobile"); return; }
    if (e.key === "[" || e.key === "]") {
      e.preventDefault();
      setDrawer(inspector.classList.contains("dpb-collapsed"));
      return;
    }
  }
  document.addEventListener("keydown", handleKeyDown);
  window.addEventListener("message", function (e) {
    var frame = protoFrame();
    if (!frame || e.source !== frame.contentWindow) return;
    var data = e.data || {}, shortcut = data.dpbReviewShortcut;
    if (!shortcut) shortcut = { key: data.dpbToolShortcut };
    var key = shortcut.key;
    if (typeof key !== "string" || ["Escape", "Enter", "a", "b", "d", "h", "p", "r", "v", "z", "y", "l", "[", "]", "?", "j", "k", "s", "Delete", "Backspace", "=", "+", "-", "_", "0", "1", "2", "3"].indexOf(key) < 0) return;
    // The prototype shares the frame window, so a decision never arrives from
    // there: only a key pressed in this shell may approve or skip.
    if (key === "Enter" || (key === "Escape" && shortcut.shiftKey === true)) return;
    // Dispatch on the frame so review and visual history share the normal keymap.
    frame.dispatchEvent(new KeyboardEvent("keydown", { key: key, bubbles: true, cancelable: true,
      ctrlKey: shortcut.ctrlKey === true, metaKey: shortcut.metaKey === true, shiftKey: shortcut.shiftKey === true }));
  });
  document.addEventListener("keyup", function (e) {
    if (e.code === "Space") {
      isSpaceDown = false;
      if (!isPanning) canvas.style.cursor = tool === "hand" ? "grab" : ((tool === "draw" || tool === "box" || tool === "ruler") ? "crosshair" : "default");
    }
  });

  // ---- coachmark (non-blocking, persistent until the first
  // anchor is created — never timed out, never modal) ----
  // One store, one write point for the first-use card. Same key, same stored
  // value, same best-effort swallow as before the move.
  DPBUI.coachmark = (function () {
    var STORAGE_KEY = "dpb.onboarding.v1";

    function seen() {
      try { return localStorage.getItem(STORAGE_KEY) === "1"; }
      catch (e) { return false; }
    }

    function remember() {
      try { localStorage.setItem(STORAGE_KEY, "1"); }
      catch (e) { /* private mode/quota: coachmark remains best-effort */ }
    }

    return {
      STORAGE_KEY: STORAGE_KEY,
      seen: seen,
      remember: remember,
    };
  })();
  var coachmark = document.getElementById("dpb-coachmark");
  var coachmarkClose = document.getElementById("dpb-coachmark-close");
  function hideCoachmark(persist) {
    if (!coachmark) return;
    coachmark.hidden = true;
    if (persist) DPBUI.coachmark.remember();
  }
  function showCoachmark() {
    if (!coachmark || DPBUI.coachmark.seen()) return;
    coachmark.hidden = false;
  }
  if (coachmarkClose) coachmarkClose.addEventListener("click", function () { hideCoachmark(true); });
  // R9: the first created anchor is the dismissal signal (both the draft
  // popover save and a restored draft list count), so the card stays up for
  // as long as the user has not annotated.

  // ---- init ----
  setViewport("desktop", true);
  setMode("annotate", true);
  setTool("select", true);
  syncCriteriaHidden();
  loadDraft();
  render(false);
  setReadiness();
  fitCanvas();
  syncPinToFrame();
  syncDrawToFrame();
  syncRulerToFrame();
  syncAnchorsToFrame();
  if (anchors.length) DPBUI.coachmark.remember();  // restored draft: they've annotated
  if (!DPBUI.coachmark.seen()) showCoachmark();
  // Position is pure CSS (fixed bottom-left of the canvas, clear of the
  // dock); no JS measurement — a late-layout measure raced the first paint.
