(() => {
  const EXT_CATEGORY = {
    ".pdf": "pdf",
    ".docx": "word",
    ".doc": "word",
    ".xlsx": "excel",
    ".xls": "excel",
    ".pptx": "ppt",
    ".ppt": "ppt",
  };

  const BADGE_LABEL = {
    pdf: "PDF",
    word: "WORD",
    excel: "XLS",
    ppt: "PPT",
  };

  const state = {
    items: [],
    filter: "all",
    mode: "preset",
    preset: "standard",
    targetValue: 1,
    targetUnit: "MB",
    quality: 68,
    dpi: 144,
    stripMetadata: true,
    grayscale: false,
    allowPdfRasterize: false,
    isRunningBatch: false,
  };

  const el = {
    dropzone: document.getElementById("dropzone"),
    fileInput: document.getElementById("fileInput"),
    summaryPanel: document.getElementById("summaryPanel"),
    actionBar: document.getElementById("actionBar"),
    fileList: document.getElementById("fileList"),
    statTotalFiles: document.getElementById("statTotalFiles"),
    statOrigSize: document.getElementById("statOrigSize"),
    statCompSize: document.getElementById("statCompSize"),
    statSaved: document.getElementById("statSaved"),
    compressAllBtn: document.getElementById("compressAllBtn"),
    compressAllLabel: document.getElementById("compressAllLabel"),
    downloadZipBtn: document.getElementById("downloadZipBtn"),
    addMoreBtn: document.getElementById("addMoreBtn"),
    clearAllBtn: document.getElementById("clearAllBtn"),
    panelPreset: document.getElementById("panelPreset"),
    panelTarget: document.getElementById("panelTarget"),
    panelManual: document.getElementById("panelManual"),
    targetValueInput: document.getElementById("targetValueInput"),
    targetUnitSelect: document.getElementById("targetUnitSelect"),
    qualitySlider: document.getElementById("qualitySlider"),
    qualityValueBadge: document.getElementById("qualityValueBadge"),
    dpiSlider: document.getElementById("dpiSlider"),
    dpiValueBadge: document.getElementById("dpiValueBadge"),
    stripMetaToggle: document.getElementById("stripMetaToggle"),
    grayscaleToggle: document.getElementById("grayscaleToggle"),
    rasterizePdfToggle: document.getElementById("rasterizePdfToggle"),
    themeToggleBtn: document.getElementById("themeToggleBtn"),
    iconSun: document.getElementById("iconSun"),
    iconMoon: document.getElementById("iconMoon"),
    toastContainer: document.getElementById("toastContainer"),
  };

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    const idx = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    const val = bytes / Math.pow(1024, idx);
    return `${val >= 100 || idx === 0 ? val.toFixed(0) : val.toFixed(2)} ${units[idx]}`;
  }

  function showToast(message, type = "info") {
    const node = document.createElement("div");
    node.className = `toast ${type === "error" ? "toast-error" : type === "success" ? "toast-success" : ""}`;
    node.textContent = message;
    el.toastContainer.appendChild(node);
    setTimeout(() => {
      node.remove();
    }, 3800);
  }

  function getExtension(name) {
    const idx = name.lastIndexOf(".");
    return idx >= 0 ? name.slice(idx).toLowerCase() : "";
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("docupress_theme", theme);
    if (theme === "dark") {
      el.iconSun.classList.remove("hidden");
      el.iconMoon.classList.add("hidden");
    } else {
      el.iconSun.classList.add("hidden");
      el.iconMoon.classList.remove("hidden");
    }
  }

  function initTheme() {
    const saved = localStorage.getItem("docupress_theme");
    if (saved === "dark" || saved === "light") {
      applyTheme(saved);
    }
  }

  function addFiles(fileListObj) {
    const incoming = Array.from(fileListObj || []);
    if (!incoming.length) return;

    let added = 0;
    let rejected = 0;

    for (const file of incoming) {
      const ext = getExtension(file.name);
      const category = EXT_CATEGORY[ext];
      if (!category) {
        rejected += 1;
        continue;
      }
      state.items.push({
        localId: `${Date.now()}_${Math.random().toString(36).slice(2, 9)}`,
        file,
        name: file.name,
        category,
        originalSize: file.size,
        status: "ready",
        uploadProgress: 0,
        result: null,
        error: null,
      });
      added += 1;
    }

    if (rejected > 0) {
      showToast(`${rejected} file dilewati karena format tidak didukung.`, "error");
    }
    if (added > 0) {
      renderAll();
    }
  }

  function syncSettingsFromInputs() {
    state.targetValue = parseFloat(el.targetValueInput.value) || 0;
    state.targetUnit = el.targetUnitSelect.value;
    state.quality = parseInt(el.qualitySlider.value, 10) || 68;
    state.dpi = parseInt(el.dpiSlider.value, 10) || 144;
    state.stripMetadata = el.stripMetaToggle.checked;
    state.grayscale = el.grayscaleToggle.checked;
    state.allowPdfRasterize = el.rasterizePdfToggle.checked;
  }

  function compressSingleItem(item) {
    syncSettingsFromInputs();

    if (state.mode === "target" && state.targetValue <= 0) {
      showToast("Masukkan angka target ukuran lebih dari 0.", "error");
      return Promise.resolve();
    }

    item.status = "uploading";
    item.uploadProgress = 0;
    item.error = null;
    renderAll();

    return new Promise((resolve) => {
      const formData = new FormData();
      formData.append("file", item.file);
      formData.append("mode", state.mode);
      formData.append("preset", state.preset);
      if (state.mode === "target") {
        formData.append("target_value", String(state.targetValue));
        formData.append("target_unit", state.targetUnit);
      }
      formData.append("image_quality", String(state.quality));
      formData.append("max_dpi", String(state.dpi));
      formData.append("grayscale", String(state.grayscale));
      formData.append("strip_metadata", String(state.stripMetadata));
      formData.append("allow_pdf_rasterize", String(state.allowPdfRasterize));

      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/compress", true);

      xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable) {
          const pct = Math.round((evt.loaded / evt.total) * 100);
          item.uploadProgress = pct;
          if (pct >= 100) {
            item.status = "processing";
          }
          renderFileList();
        }
      };

      xhr.onload = () => {
        let payload = null;
        try {
          payload = JSON.parse(xhr.responseText);
        } catch {
          payload = null;
        }

        if (xhr.status >= 200 && xhr.status < 300 && payload) {
          if (item.result && item.result.id) {
            fetch(`/api/files/${encodeURIComponent(item.result.id)}`, { method: "DELETE" }).catch(() => {});
          }
          item.status = "done";
          item.result = payload;
          item.error = null;
        } else {
          item.status = "error";
          item.error = (payload && payload.detail) || "Gagal mengompres file.";
        }
        renderAll();
        resolve();
      };

      xhr.onerror = () => {
        item.status = "error";
        item.error = "Koneksi ke server terputus saat memproses file.";
        renderAll();
        resolve();
      };

      xhr.send(formData);
    });
  }

  async function compressAll() {
    if (state.isRunningBatch || !state.items.length) return;
    syncSettingsFromInputs();

    if (state.mode === "target" && state.targetValue <= 0) {
      showToast("Masukkan nilai target ukuran lebih besar dari 0.", "error");
      return;
    }

    const pending = state.items.filter((it) => it.status === "ready" || it.status === "error");
    const targets = pending.length > 0 ? pending : state.items.slice();

    state.isRunningBatch = true;
    renderAll();

    const concurrency = 2;
    let index = 0;

    async function worker() {
      while (index < targets.length) {
        const current = targets[index];
        index += 1;
        await compressSingleItem(current);
      }
    }

    const workers = Array.from({ length: Math.min(concurrency, targets.length) }, () => worker());
    await Promise.all(workers);

    state.isRunningBatch = false;
    renderAll();

    const doneCount = targets.filter((t) => t.status === "done").length;
    if (doneCount > 0) {
      showToast(`${doneCount} file berhasil dikompres.`, "success");
    }
  }

  async function downloadBatchZip() {
    const readyIds = state.items
      .filter((it) => it.status === "done" && it.result && it.result.id)
      .map((it) => it.result.id);

    if (!readyIds.length) return;

    el.downloadZipBtn.disabled = true;
    try {
      const resp = await fetch("/api/download-zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file_ids: readyIds }),
      });

      if (!resp.ok) {
        let msg = "Gagal membuat arsip ZIP.";
        try {
          const errJson = await resp.json();
          if (errJson.detail) msg = errJson.detail;
        } catch {}
        showToast(msg, "error");
        return;
      }

      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "Hasil_Kompresi_Dokumen.zip";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch {
      showToast("Gagal mengunduh file ZIP.", "error");
    } finally {
      renderSummaryAndActions();
    }
  }

  function removeItem(localId) {
    const idx = state.items.findIndex((it) => it.localId === localId);
    if (idx === -1) return;
    const [removed] = state.items.splice(idx, 1);
    if (removed.result && removed.result.id) {
      fetch(`/api/files/${encodeURIComponent(removed.result.id)}`, { method: "DELETE" }).catch(() => {});
    }
    renderAll();
  }

  function clearAll() {
    if (state.isRunningBatch) return;
    state.items = [];
    fetch("/api/clear", { method: "DELETE" }).catch(() => {});
    renderAll();
  }

  function renderSummaryAndActions() {
    const hasItems = state.items.length > 0;
    el.summaryPanel.classList.toggle("hidden", !hasItems);
    el.actionBar.classList.toggle("hidden", !hasItems);

    if (!hasItems) return;

    const totalFiles = state.items.length;
    const totalOrig = state.items.reduce((acc, it) => acc + it.originalSize, 0);
    const doneItems = state.items.filter((it) => it.status === "done" && it.result);
    const totalOrigDone = doneItems.reduce((acc, it) => acc + it.result.original_size, 0);
    const totalCompDone = doneItems.reduce((acc, it) => acc + it.result.compressed_size, 0);
    const savedBytes = Math.max(0, totalOrigDone - totalCompDone);
    const savedPct = totalOrigDone > 0 ? ((savedBytes / totalOrigDone) * 100).toFixed(1) : "0";

    el.statTotalFiles.textContent = `${totalFiles} File`;
    el.statOrigSize.textContent = formatBytes(totalOrig);
    el.statCompSize.textContent = doneItems.length > 0 ? formatBytes(totalCompDone) : "—";
    el.statSaved.textContent = doneItems.length > 0 ? `${formatBytes(savedBytes)} (${savedPct}%)` : "0 B (0%)";

    const hasUnprocessed = state.items.some((it) => it.status === "ready" || it.status === "error");
    if (state.isRunningBatch) {
      el.compressAllLabel.textContent = "Sedang Mengompres...";
      el.compressAllBtn.disabled = true;
    } else {
      el.compressAllBtn.disabled = false;
      el.compressAllLabel.textContent = hasUnprocessed
        ? `Kompres File (${state.items.filter((i) => i.status === "ready" || i.status === "error").length})`
        : "Kompres Ulang Semua";
    }

    el.downloadZipBtn.disabled = state.isRunningBatch || doneItems.length === 0;
    el.clearAllBtn.disabled = state.isRunningBatch;
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }

  function renderFileList() {
    const filtered = state.items.filter((it) => state.filter === "all" || it.category === state.filter);
    if (!filtered.length) {
      el.fileList.innerHTML = state.items.length
        ? `<div class="file-card"><div class="file-info"><p class="file-meta-row">Tidak ada dokumen pada kategori filter ini.</p></div></div>`
        : "";
      return;
    }

    el.fileList.innerHTML = filtered
      .map((item) => {
        const badgeText = BADGE_LABEL[item.category] || "DOC";
        let metaHtml = `<span>${formatBytes(item.originalSize)}</span>`;
        let progressHtml = "";
        let noteHtml = "";

        if (item.status === "ready") {
          metaHtml += `<span class="status-pill status-ready">Siap dikompres</span>`;
        } else if (item.status === "uploading") {
          metaHtml += `<span class="status-pill status-working">Mengunggah ${item.uploadProgress}%</span>`;
          progressHtml = `<div class="progress-track"><div class="progress-fill" style="width:${item.uploadProgress}%"></div></div>`;
        } else if (item.status === "processing") {
          metaHtml += `<span class="status-pill status-working">Mengoptimalkan dokumen...</span>`;
          progressHtml = `<div class="progress-track"><div class="progress-fill indeterminate"></div></div>`;
        } else if (item.status === "done" && item.result) {
          const r = item.result;
          metaHtml = `
            <span>${formatBytes(r.original_size)}</span>
            <span class="size-arrow">&rarr; ${formatBytes(r.compressed_size)}</span>
            <span class="saving-pill">-${r.reduction_percent}%</span>
            <span>Kualitas ${r.applied_quality}% • ${r.applied_dpi} DPI</span>
          `;
          if (r.target_reached === true) {
            metaHtml += `<span class="saving-pill">Target Tercapai</span>`;
          } else if (r.target_reached === false) {
            metaHtml += `<span class="status-pill status-warn">Ukuran Minimum</span>`;
          }
          if (Array.isArray(r.notes) && r.notes.length > 0) {
            noteHtml = `<p class="file-note">${escapeHtml(r.notes.join(" "))}</p>`;
          }
        } else if (item.status === "error") {
          metaHtml += `<span class="status-pill status-error">Gagal</span>`;
          if (item.error) {
            noteHtml = `<p class="file-note error-text">${escapeHtml(item.error)}</p>`;
          }
        }

        const busy = item.status === "uploading" || item.status === "processing" || state.isRunningBatch;
        const downloadBtn =
          item.status === "done" && item.result
            ? `<a class="btn btn-success sm-btn" href="${escapeHtml(item.result.download_url)}" download="${escapeHtml(item.result.compressed_filename)}">Unduh</a>`
            : "";

        const actionLabel = item.status === "done" ? "Kompres Ulang" : "Kompres";
        const singleCompressBtn = `
          <button type="button" class="btn btn-ghost sm-btn js-compress-one" data-id="${item.localId}" ${busy ? "disabled" : ""}>
            ${actionLabel}
          </button>
        `;

        return `
          <div class="file-card">
            <div class="file-badge cat-${item.category}">${badgeText}</div>
            <div class="file-info">
              <div class="file-name-row">
                <span class="file-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</span>
              </div>
              <div class="file-meta-row">${metaHtml}</div>
              ${progressHtml}
              ${noteHtml}
            </div>
            <div class="file-actions">
              ${singleCompressBtn}
              ${downloadBtn}
              <button type="button" class="icon-sm-btn delete-btn js-remove-one" data-id="${item.localId}" title="Hapus dari daftar" ${busy ? "disabled" : ""}>
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                  <polyline points="3 6 5 6 21 6"></polyline>
                  <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"></path>
                  <path d="M10 11v6"></path>
                  <path d="M14 11v6"></path>
                </svg>
              </button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderAll() {
    renderSummaryAndActions();
    renderFileList();
  }

  function bindEvents() {
    el.dropzone.addEventListener("click", () => el.fileInput.click());
    el.dropzone.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        el.fileInput.click();
      }
    });

    el.addMoreBtn.addEventListener("click", () => el.fileInput.click());

    el.fileInput.addEventListener("change", (e) => {
      addFiles(e.target.files);
      el.fileInput.value = "";
    });

    ["dragenter", "dragover"].forEach((evName) => {
      el.dropzone.addEventListener(evName, (e) => {
        e.preventDefault();
        e.stopPropagation();
        el.dropzone.classList.add("drag-over");
      });
    });

    ["dragleave", "drop"].forEach((evName) => {
      el.dropzone.addEventListener(evName, (e) => {
        e.preventDefault();
        e.stopPropagation();
        el.dropzone.classList.remove("drag-over");
      });
    });

    el.dropzone.addEventListener("drop", (e) => {
      if (e.dataTransfer && e.dataTransfer.files) {
        addFiles(e.dataTransfer.files);
      }
    });

    document.querySelectorAll(".mode-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.mode = btn.dataset.mode;
        document.querySelectorAll(".mode-btn").forEach((b) => b.classList.toggle("active", b === btn));
        el.panelPreset.classList.toggle("hidden", state.mode !== "preset");
        el.panelTarget.classList.toggle("hidden", state.mode !== "target");
        el.panelManual.classList.toggle("hidden", state.mode !== "manual");
      });
    });

    document.querySelectorAll(".preset-option").forEach((card) => {
      card.addEventListener("click", () => {
        state.preset = card.dataset.preset;
        const radio = card.querySelector('input[type="radio"]');
        if (radio) radio.checked = true;
        document.querySelectorAll(".preset-option").forEach((c) => c.classList.toggle("active-card", c === card));
      });
    });

    document.querySelectorAll(".chip-btn").forEach((chip) => {
      chip.addEventListener("click", () => {
        el.targetValueInput.value = chip.dataset.val;
        el.targetUnitSelect.value = chip.dataset.unit;
        document.querySelectorAll(".chip-btn").forEach((c) => c.classList.toggle("active", c === chip));
      });
    });

    const clearTargetChipActive = () => {
      document.querySelectorAll(".chip-btn").forEach((c) => {
        const match = c.dataset.val === el.targetValueInput.value && c.dataset.unit === el.targetUnitSelect.value;
        c.classList.toggle("active", match);
      });
    };
    el.targetValueInput.addEventListener("input", clearTargetChipActive);
    el.targetUnitSelect.addEventListener("change", clearTargetChipActive);

    el.qualitySlider.addEventListener("input", () => {
      el.qualityValueBadge.textContent = `${el.qualitySlider.value}%`;
    });

    el.dpiSlider.addEventListener("input", () => {
      const val = el.dpiSlider.value;
      el.dpiValueBadge.textContent = `${val} DPI`;
      document.querySelectorAll(".dpi-chip").forEach((c) => c.classList.toggle("active", c.dataset.dpi === val));
    });

    document.querySelectorAll(".dpi-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        el.dpiSlider.value = chip.dataset.dpi;
        el.dpiValueBadge.textContent = `${chip.dataset.dpi} DPI`;
        document.querySelectorAll(".dpi-chip").forEach((c) => c.classList.toggle("active", c === chip));
      });
    });

    document.querySelectorAll(".filter-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.filter = tab.dataset.filter;
        document.querySelectorAll(".filter-tab").forEach((t) => t.classList.toggle("active", t === tab));
        renderFileList();
      });
    });

    el.fileList.addEventListener("click", (e) => {
      const compBtn = e.target.closest(".js-compress-one");
      if (compBtn) {
        const item = state.items.find((it) => it.localId === compBtn.dataset.id);
        if (item) compressSingleItem(item);
        return;
      }
      const rmBtn = e.target.closest(".js-remove-one");
      if (rmBtn) {
        removeItem(rmBtn.dataset.id);
      }
    });

    el.compressAllBtn.addEventListener("click", compressAll);
    el.downloadZipBtn.addEventListener("click", downloadBatchZip);
    el.clearAllBtn.addEventListener("click", clearAll);

    el.themeToggleBtn.addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") || "light";
      applyTheme(current === "dark" ? "light" : "dark");
    });
  }

  initTheme();
  bindEvents();
  renderAll();
})();
