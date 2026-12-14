/* TransacOCR Carbon Data Table Client */

const SVG_ARROWS_NEUTRAL = `<svg width="16" height="16" viewBox="0 0 16 16"><path fill="currentColor" d="M11 11.6L11 2 10 2 10 11.6 7.7 9.3 7 10 10.5 13.5 14 10 13.3 9.3zM5 4.4L5 14 6 14 6 4.4 8.3 6.7 9 6 5.5 2.5 2 6 2.7 6.7z"/></svg>`;
const SVG_ARROW_UP = `<svg width="16" height="16" viewBox="0 0 16 16"><path fill="currentColor" d="M8 2.5L3 7.5 3.7 8.2 7.5 4.4 7.5 14 8.5 14 8.5 4.4 12.3 8.2 13 7.5z"/></svg>`;
const SVG_ARROW_DOWN = `<svg width="16" height="16" viewBox="0 0 16 16"><path fill="currentColor" d="M8 13.5L13 8.5 12.3 7.8 8.5 11.6 8.5 2 7.5 2 7.5 11.6 3.7 7.8 3 8.5z"/></svg>`;

const REVIEW_LABELS = {
  needs_review: "Needs review",
  clean: "Clean",
  duplicate: "Duplicate",
  pending: "Unprocessed",
};

const state = {
  date: "",
  provider: "",
  review: "",
  search: "",
  // Ordered array of { field: 'time' | 'price', dir: 'asc' | 'desc' }
  // Both can be active simultaneously, one at a time, or empty.
  sorts: [],
  page: 1,
  pageSize: 25,
  total: 0,
  providers: [],
  items: [],
  compact: false,
  lastFocusedBeforeModal: null,
};

const els = {
  headerStats: document.getElementById("header-stats"),
  kpiTotal: document.getElementById("kpi-total"),
  kpiClean: document.getElementById("kpi-clean"),
  kpiReview: document.getElementById("kpi-review"),
  kpiOther: document.getElementById("kpi-other"),

  searchInput: document.getElementById("search-input"),
  searchClear: document.getElementById("search-clear"),
  toggleFiltersBtn: document.getElementById("toggle-filters-btn"),
  filterCountBadge: document.getElementById("filter-count-badge"),
  filterBar: document.getElementById("filter-bar"),
  filterDate: document.getElementById("filter-date"),
  filterProvider: document.getElementById("filter-provider"),
  filterReview: document.getElementById("filter-review"),

  sortBtnTime: document.getElementById("sort-btn-time"),
  sortBtnPrice: document.getElementById("sort-btn-price"),
  clearSortBtn: document.getElementById("clear-sort-btn"),
  thTime: document.getElementById("th-time"),
  thPrice: document.getElementById("th-price"),
  iconTime: document.getElementById("icon-time"),
  iconPrice: document.getElementById("icon-price"),
  priorityTime: document.getElementById("priority-time"),
  priorityPrice: document.getElementById("priority-price"),

  activeFilters: document.getElementById("active-filters"),
  activeFilterTags: document.getElementById("active-filter-tags"),
  clearAllFiltersBtn: document.getElementById("clear-all-filters-btn"),

  densityBtn: document.getElementById("density-btn"),
  densityLabel: document.getElementById("density-label"),
  tableError: document.getElementById("table-error"),
  tableErrorMsg: document.getElementById("table-error-msg"),
  retryBtn: document.getElementById("retry-btn"),
  tbody: document.getElementById("transactions-tbody"),

  pageSizeSelect: document.getElementById("page-size-select"),
  paginationRange: document.getElementById("pagination-range"),
  paginationPages: document.getElementById("pagination-pages"),
  prevPageBtn: document.getElementById("prev-page-btn"),
  nextPageBtn: document.getElementById("next-page-btn"),

  // Edit modal
  editModal: document.getElementById("edit-modal"),
  editModalMeta: document.getElementById("edit-modal-meta"),
  editModalClose: document.getElementById("edit-modal-close"),
  editCancelBtn: document.getElementById("edit-cancel-btn"),
  editSaveBtn: document.getElementById("edit-save-btn"),
  editForm: document.getElementById("edit-form"),
  editError: document.getElementById("edit-error"),
  editErrorMsg: document.getElementById("edit-error-msg"),
  editId: document.getElementById("edit-id"),
  editDate: document.getElementById("edit-date"),
  editTime: document.getElementById("edit-time"),
  editAmount: document.getElementById("edit-amount"),
  editCurrency: document.getElementById("edit-currency"),
  editProvider: document.getElementById("edit-provider"),
  editReference: document.getElementById("edit-reference"),
  editSender: document.getElementById("edit-sender"),
  editRecipient: document.getElementById("edit-recipient"),
  editRecipientAccount: document.getElementById("edit-recipient-account"),
  editTxnStatus: document.getElementById("edit-txn-status"),
  editOutcome: document.getElementById("edit-outcome"),
  editReasonsHint: document.getElementById("edit-reasons-hint"),
  editImageImg: document.getElementById("edit-image-img"),
  editImageEmpty: document.getElementById("edit-image-empty"),
  editImageLink: document.getElementById("edit-image-link"),
  editSubmitterMeta: document.getElementById("edit-submitter-meta"),

  // Report modal
  openReportBtn: document.getElementById("open-report-btn"),
  reportModal: document.getElementById("report-modal"),
  reportModalClose: document.getElementById("report-modal-close"),
  reportCloseBtn: document.getElementById("report-close-btn"),
  reportDateInput: document.getElementById("report-date-input"),
  reportRefreshBtn: document.getElementById("report-refresh-btn"),
  reportError: document.getElementById("report-error"),
  reportErrorMsg: document.getElementById("report-error-msg"),
  reportTotal: document.getElementById("report-total"),
  reportCount: document.getElementById("report-count"),
  reportReviewCount: document.getElementById("report-review-count"),
  reportMessagePre: document.getElementById("report-message-pre"),
  reportCopyBtn: document.getElementById("report-copy-btn"),
  reportDownloadLink: document.getElementById("report-download-link"),

  toastContainer: document.getElementById("toast-container"),
};

function escapeHtml(value) {
  if (value === null || value === undefined) return "";
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatAmount(amount, currency) {
  if (amount === null || amount === undefined || amount === "") return "—";
  const num = Number(amount);
  if (Number.isNaN(num)) return escapeHtml(amount);
  const symbol = !currency || currency === "PHP" ? "₱" : `${currency} `;
  return `${symbol}${num.toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function showToast(message, isError = false) {
  const el = document.createElement("div");
  el.className = `cds--toast${isError ? " cds--toast--error" : ""}`;
  el.textContent = message;
  els.toastContainer.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

/* ---- Multi-Column Independent Sorting ---- */
function getSortEntry(field) {
  const idx = state.sorts.findIndex((s) => s.field === field);
  return idx === -1 ? null : { ...state.sorts[idx], priority: idx + 1 };
}

function toggleSort(field) {
  const idx = state.sorts.findIndex((s) => s.field === field);
  if (idx === -1) {
    state.sorts.push({ field, dir: "asc" });
  } else if (state.sorts[idx].dir === "asc") {
    state.sorts[idx].dir = "desc";
  } else {
    state.sorts.splice(idx, 1);
  }
  state.page = 1;
  updateSortUI();
  fetchTransactions();
}

function updateSortUI() {
  const multi = state.sorts.length > 1;
  const configs = [
    {
      field: "time",
      th: els.thTime,
      icon: els.iconTime,
      priority: els.priorityTime,
      btn: els.sortBtnTime,
      ascLabel: "Time: Earliest → Latest",
      descLabel: "Time: Latest → Earliest",
      offLabel: "Time: Off",
    },
    {
      field: "price",
      th: els.thPrice,
      icon: els.iconPrice,
      priority: els.priorityPrice,
      btn: els.sortBtnPrice,
      ascLabel: "Price: Low → High",
      descLabel: "Price: High → Low",
      offLabel: "Price: Off",
    },
  ];

  for (const cfg of configs) {
    const entry = getSortEntry(cfg.field);
    if (!entry) {
      cfg.th.classList.remove("is-sorted");
      cfg.th.setAttribute("aria-sort", "none");
      cfg.icon.innerHTML = SVG_ARROWS_NEUTRAL;
      cfg.priority.hidden = true;
      cfg.btn.setAttribute("aria-pressed", "false");
      cfg.btn.querySelector(".cds--sort-pill__label").textContent = cfg.offLabel;
    } else {
      const isAsc = entry.dir === "asc";
      cfg.th.classList.add("is-sorted");
      cfg.th.setAttribute("aria-sort", isAsc ? "ascending" : "descending");
      cfg.icon.innerHTML = isAsc ? SVG_ARROW_UP : SVG_ARROW_DOWN;
      cfg.priority.hidden = !multi;
      cfg.priority.textContent = String(entry.priority);
      cfg.btn.setAttribute("aria-pressed", "true");
      const base = isAsc ? cfg.ascLabel : cfg.descLabel;
      cfg.btn.querySelector(".cds--sort-pill__label").textContent = multi
        ? `${entry.priority}. ${base}`
        : base;
    }
  }

  els.clearSortBtn.hidden = state.sorts.length === 0;
}

/* ---- Filters & Active Filter Tags ---- */
function updateActiveFilterTags() {
  const chips = [];
  if (state.date) chips.push({ key: "date", label: `Date: ${state.date}` });
  if (state.provider) chips.push({ key: "provider", label: `Provider: ${state.provider}` });
  if (state.review) chips.push({ key: "review", label: `Status: ${REVIEW_LABELS[state.review] || state.review}` });
  if (state.search) chips.push({ key: "search", label: `Search: "${state.search}"` });

  if (chips.length === 0) {
    els.activeFilters.hidden = true;
    els.filterCountBadge.hidden = true;
    els.activeFilterTags.innerHTML = "";
    return;
  }

  els.filterCountBadge.hidden = false;
  els.filterCountBadge.textContent = String(chips.length);
  els.activeFilters.hidden = false;
  els.activeFilterTags.innerHTML = chips
    .map(
      (c) => `
      <span class="cds--tag cds--tag--filter">
        <span>${escapeHtml(c.label)}</span>
        <button type="button" class="cds--tag__close" data-clear-filter="${c.key}" aria-label="Remove ${escapeHtml(c.label)} filter">
          ×
        </button>
      </span>`
    )
    .join("");
}

function populateProviderSelects(providers) {
  const previousFilter = els.filterProvider.value;
  els.filterProvider.innerHTML =
    `<option value="">All providers</option>` +
    providers.map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("");
  els.filterProvider.value = previousFilter;

  els.editProvider.innerHTML = providers
    .map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`)
    .join("");
}

/* ---- Table Rendering ---- */
function renderSkeleton() {
  els.tbody.innerHTML = Array.from({ length: 6 })
    .map(
      () => `
      <tr>
        <td><span class="cds--skeleton-bar"></span></td>
        <td class="cds--col-numeric"><span class="cds--skeleton-bar"></span></td>
        <td><span class="cds--skeleton-bar"></span></td>
        <td><span class="cds--skeleton-bar"></span></td>
        <td><span class="cds--skeleton-bar"></span></td>
        <td><span class="cds--skeleton-bar"></span></td>
        <td><span class="cds--skeleton-bar"></span></td>
        <td class="cds--col-actions"><span class="cds--skeleton-bar"></span></td>
      </tr>`
    )
    .join("");
}

function renderStatusTag(item) {
  if (item.outcome === "clean") {
    return `<span class="cds--tag cds--tag--green">✓ Clean</span>`;
  }
  if (item.outcome === "needs_review") {
    const title = item.review_reasons ? ` title="${escapeHtml(item.review_reasons)}"` : "";
    return `<span class="cds--tag cds--tag--warm"${title}>▲ Needs review</span>`;
  }
  if (item.outcome === "duplicate") {
    return `<span class="cds--tag cds--tag--red">⊘ Duplicate</span>`;
  }
  return `<span class="cds--tag cds--tag--gray">○ Pending</span>`;
}

function renderRows(items) {
  if (!items.length) {
    const hasFilter = Boolean(state.date || state.provider || state.review || state.search);
    els.tbody.innerHTML = `
      <tr>
        <td colspan="8" class="cds--empty-cell">
          <div class="cds--empty-state" role="status">
            <h3>No matching transactions</h3>
            <p>${hasFilter ? "Try adjusting or clearing your active filters." : "No transactions have been logged in this database yet."}</p>
            ${hasFilter ? `<button type="button" class="cds--btn cds--btn--tertiary cds--btn--sm" id="empty-clear-btn">Clear filters</button>` : ""}
          </div>
        </td>
      </tr>`;
    const btn = document.getElementById("empty-clear-btn");
    if (btn) btn.addEventListener("click", clearAllFilters);
    return;
  }

  const timeSorted = Boolean(getSortEntry("time"));
  const priceSorted = Boolean(getSortEntry("price"));

  els.tbody.innerHTML = items
    .map((item) => {
      const dateText = item.printed_date || "—";
      const timeText = item.printed_time || "";
      const toMain = item.recipient_name || item.recipient_account || "—";
      const toSub =
        item.recipient_name && item.recipient_account ? item.recipient_account : "";

      return `
        <tr data-id="${item.id}">
          <td class="${timeSorted ? "is-sorted-col" : ""}">
            <span class="cds--cell-primary cds--mono">${escapeHtml(dateText)}</span>
            ${timeText ? `<span class="cds--cell-sub cds--mono">${escapeHtml(timeText)}</span>` : ""}
          </td>
          <td class="cds--col-numeric cds--mono ${priceSorted ? "is-sorted-col" : ""}">
            <span class="cds--cell-primary">${formatAmount(item.amount, item.currency)}</span>
          </td>
          <td>${escapeHtml(item.provider || "—")}</td>
          <td class="cds--mono">${escapeHtml(item.reference_number || "—")}</td>
          <td>${escapeHtml(item.sender_name || "—")}</td>
          <td>
            <span>${escapeHtml(toMain)}</span>
            ${toSub ? `<span class="cds--cell-sub cds--mono">${escapeHtml(toSub)}</span>` : ""}
          </td>
          <td>${renderStatusTag(item)}</td>
          <td class="cds--col-actions">
            <button type="button" class="cds--btn cds--btn--ghost cds--btn--sm" data-edit-id="${item.id}">
              Edit
            </button>
          </td>
        </tr>`;
    })
    .join("");
}

function renderPagination() {
  const totalPages = Math.max(1, Math.ceil(state.total / state.pageSize));
  const start = state.total === 0 ? 0 : (state.page - 1) * state.pageSize + 1;
  const end = Math.min(state.total, state.page * state.pageSize);
  els.paginationRange.textContent = `${start}–${end} of ${state.total} items`;
  els.paginationPages.textContent = `Page ${state.page} of ${totalPages}`;
  els.prevPageBtn.disabled = state.page <= 1;
  els.nextPageBtn.disabled = state.page >= totalPages;
}

/* ---- API Fetching ---- */
async function fetchTransactions() {
  els.tableError.hidden = true;
  renderSkeleton();

  const params = new URLSearchParams();
  if (state.date) params.set("date", state.date);
  if (state.provider) params.set("provider", state.provider);
  if (state.review) params.set("review", state.review);
  if (state.search) params.set("search", state.search);
  if (state.sorts.length) {
    params.set("sort", state.sorts.map((s) => `${s.field}:${s.dir}`).join(","));
  }
  params.set("page", String(state.page));
  params.set("page_size", String(state.pageSize));

  try {
    const res = await fetch(`/api/transactions?${params.toString()}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);

    state.items = data.items;
    state.total = data.total;
    if (data.providers && data.providers.length) {
      state.providers = data.providers;
      populateProviderSelects(data.providers);
    }

    if (data.counts) {
      els.kpiTotal.textContent = String(data.counts.total);
      els.kpiClean.textContent = String(data.counts.clean);
      els.kpiReview.textContent = String(data.counts.needs_review);
      els.kpiOther.textContent = `${data.counts.duplicate} / ${data.counts.pending}`;
      els.headerStats.textContent = `${data.counts.clean} clean · ${data.counts.needs_review} review`;
    }

    renderRows(state.items);
    renderPagination();
  } catch (err) {
    els.tableErrorMsg.textContent = err.message;
    els.tableError.hidden = false;
    els.tbody.innerHTML = "";
  }
}

/* ---- Edit Modal ---- */
async function openEditModal(receiptId) {
  state.lastFocusedBeforeModal = document.activeElement;
  els.editError.hidden = true;

  let item = state.items.find((r) => r.id === receiptId);
  try {
    const res = await fetch(`/api/transactions/${receiptId}`);
    if (res.ok) item = await res.json();
  } catch {
    // fallback to row already loaded in memory
  }
  if (!item) return;

  els.editId.value = String(item.id);
  els.editModalMeta.textContent = `Receipt #${item.id} · Chat ${item.chat_id}`;
  els.editDate.value = item.printed_date || "";
  els.editTime.value = item.printed_time || "";
  els.editAmount.value = item.amount || "";
  els.editCurrency.value = item.currency || "PHP";

  if (item.provider && !state.providers.includes(item.provider)) {
    populateProviderSelects([...state.providers, item.provider]);
  }
  els.editProvider.value = item.provider || "other";
  els.editReference.value = item.reference_number || "";
  els.editSender.value = item.sender_name || "";
  els.editRecipient.value = item.recipient_name || "";
  els.editRecipientAccount.value = item.recipient_account || "";
  els.editTxnStatus.value = item.txn_status || "successful";
  els.editOutcome.value = "auto";

  const reasons = item.review_reasons_list || [];
  els.editReasonsHint.textContent = reasons.length
    ? `Current review reasons: ${reasons.join(", ")}. Saving with "Auto-recompute" clears these once required fields are filled.`
    : `Current status: ${item.outcome || "pending"}. Choose "Auto-recompute" or override manually.`;

  if (item.has_image) {
    const url = `/api/transactions/${item.id}/image?t=${Date.now()}`;
    els.editImageImg.src = url;
    els.editImageImg.hidden = false;
    els.editImageEmpty.hidden = true;
    els.editImageLink.href = `/api/transactions/${item.id}/image`;
    els.editImageLink.hidden = false;
  } else {
    els.editImageImg.hidden = true;
    els.editImageImg.removeAttribute("src");
    els.editImageEmpty.hidden = false;
    els.editImageLink.hidden = true;
  }

  els.editSubmitterMeta.textContent = item.submitter_name
    ? `Submitted by ${item.submitter_name} · ${item.received_at || ""}`
    : `Received ${item.received_at || ""}`;

  els.editModal.hidden = false;
  els.editDate.focus();
}

function closeEditModal() {
  els.editModal.hidden = true;
  if (state.lastFocusedBeforeModal) {
    state.lastFocusedBeforeModal.focus();
  }
}

async function saveEditForm(event) {
  event.preventDefault();
  els.editError.hidden = true;
  els.editSaveBtn.disabled = true;

  const id = Number(els.editId.value);
  const payload = {
    printed_date: els.editDate.value || null,
    printed_time: els.editTime.value.trim() || null,
    amount: els.editAmount.value.trim() || null,
    currency: els.editCurrency.value.trim() || "PHP",
    provider: els.editProvider.value,
    reference_number: els.editReference.value.trim() || null,
    sender_name: els.editSender.value.trim() || null,
    recipient_name: els.editRecipient.value.trim() || null,
    recipient_account: els.editRecipientAccount.value.trim() || null,
    txn_status: els.editTxnStatus.value,
    outcome: els.editOutcome.value,
  };

  try {
    const res = await fetch(`/api/transactions/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `Save failed (${res.status})`);

    closeEditModal();
    showToast(`Saved receipt #${id} (${data.outcome}).`);
    await fetchTransactions();
  } catch (err) {
    els.editErrorMsg.textContent = err.message;
    els.editError.hidden = false;
  } finally {
    els.editSaveBtn.disabled = false;
  }
}

/* ---- Daily Report Modal ---- */
async function loadReportPreview(day) {
  els.reportError.hidden = true;
  els.reportMessagePre.textContent = "Generating report…";
  els.reportDownloadLink.href = `/api/report/csv?date=${encodeURIComponent(day)}`;
  els.reportDownloadLink.setAttribute("download", `transactions-${day}.csv`);

  try {
    const res = await fetch(`/api/report?date=${encodeURIComponent(day)}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `Report failed (${res.status})`);

    els.reportTotal.textContent = formatAmount(data.total, "PHP");
    els.reportCount.textContent = String(data.count);
    els.reportReviewCount.textContent = String(data.review_count);
    els.reportMessagePre.textContent = data.message;
  } catch (err) {
    els.reportErrorMsg.textContent = err.message;
    els.reportError.hidden = false;
    els.reportMessagePre.textContent = "";
  }
}

function openReportModal() {
  state.lastFocusedBeforeModal = document.activeElement;
  const defaultDay = state.date || document.body.dataset.today;
  els.reportDateInput.value = defaultDay;
  els.reportModal.hidden = false;
  els.reportDateInput.focus();
  loadReportPreview(defaultDay);
}

function closeReportModal() {
  els.reportModal.hidden = true;
  if (state.lastFocusedBeforeModal) {
    state.lastFocusedBeforeModal.focus();
  }
}

/* ---- Filter Clear Helper ---- */
function clearAllFilters() {
  state.date = "";
  state.provider = "";
  state.review = "";
  state.search = "";
  state.page = 1;
  els.filterDate.value = "";
  els.filterProvider.value = "";
  els.filterReview.value = "";
  els.searchInput.value = "";
  els.searchClear.hidden = true;
  updateActiveFilterTags();
  fetchTransactions();
}

/* ---- Event Wiring ---- */
let searchDebounce = null;
els.searchInput.addEventListener("input", () => {
  const val = els.searchInput.value.trim();
  els.searchClear.hidden = !val;
  clearTimeout(searchDebounce);
  searchDebounce = setTimeout(() => {
    state.search = val;
    state.page = 1;
    updateActiveFilterTags();
    fetchTransactions();
  }, 220);
});

els.searchClear.addEventListener("click", () => {
  els.searchInput.value = "";
  els.searchClear.hidden = true;
  state.search = "";
  state.page = 1;
  updateActiveFilterTags();
  fetchTransactions();
  els.searchInput.focus();
});

els.toggleFiltersBtn.addEventListener("click", () => {
  const expanded = els.toggleFiltersBtn.getAttribute("aria-expanded") === "true";
  els.toggleFiltersBtn.setAttribute("aria-expanded", String(!expanded));
  els.filterBar.hidden = expanded;
});

els.filterDate.addEventListener("change", () => {
  state.date = els.filterDate.value;
  state.page = 1;
  updateActiveFilterTags();
  fetchTransactions();
});

els.filterProvider.addEventListener("change", () => {
  state.provider = els.filterProvider.value;
  state.page = 1;
  updateActiveFilterTags();
  fetchTransactions();
});

els.filterReview.addEventListener("change", () => {
  state.review = els.filterReview.value;
  state.page = 1;
  updateActiveFilterTags();
  fetchTransactions();
});

els.activeFilterTags.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-clear-filter]");
  if (!btn) return;
  const key = btn.dataset.clearFilter;
  if (key === "date") {
    state.date = "";
    els.filterDate.value = "";
  } else if (key === "provider") {
    state.provider = "";
    els.filterProvider.value = "";
  } else if (key === "review") {
    state.review = "";
    els.filterReview.value = "";
  } else if (key === "search") {
    state.search = "";
    els.searchInput.value = "";
    els.searchClear.hidden = true;
  }
  state.page = 1;
  updateActiveFilterTags();
  fetchTransactions();
});

els.clearAllFiltersBtn.addEventListener("click", clearAllFilters);

// Sort column headers AND toolbar sort toggles
document.querySelectorAll("[data-sort-field]").forEach((btn) => {
  btn.addEventListener("click", () => toggleSort(btn.dataset.sortField));
});

els.clearSortBtn.addEventListener("click", () => {
  state.sorts = [];
  state.page = 1;
  updateSortUI();
  fetchTransactions();
});

els.densityBtn.addEventListener("click", () => {
  state.compact = !state.compact;
  document.documentElement.style.setProperty("--cds-row-height", state.compact ? "2rem" : "3rem");
  els.densityBtn.setAttribute("aria-pressed", String(state.compact));
  els.densityLabel.textContent = state.compact ? "Compact" : "Default";
});

els.retryBtn.addEventListener("click", fetchTransactions);

els.pageSizeSelect.addEventListener("change", () => {
  state.pageSize = Number(els.pageSizeSelect.value);
  state.page = 1;
  fetchTransactions();
});

els.prevPageBtn.addEventListener("click", () => {
  if (state.page > 1) {
    state.page -= 1;
    fetchTransactions();
  }
});

els.nextPageBtn.addEventListener("click", () => {
  const totalPages = Math.max(1, Math.ceil(state.total / state.pageSize));
  if (state.page < totalPages) {
    state.page += 1;
    fetchTransactions();
  }
});

els.tbody.addEventListener("click", (e) => {
  const editBtn = e.target.closest("[data-edit-id]");
  if (editBtn) {
    openEditModal(Number(editBtn.dataset.editId));
  }
});

// Edit modal listeners
els.editModalClose.addEventListener("click", closeEditModal);
els.editCancelBtn.addEventListener("click", closeEditModal);
els.editForm.addEventListener("submit", saveEditForm);
els.editModal.addEventListener("click", (e) => {
  if (e.target === els.editModal) closeEditModal();
});

// Report modal listeners
els.openReportBtn.addEventListener("click", openReportModal);
els.reportModalClose.addEventListener("click", closeReportModal);
els.reportCloseBtn.addEventListener("click", closeReportModal);
els.reportRefreshBtn.addEventListener("click", () => {
  if (els.reportDateInput.value) loadReportPreview(els.reportDateInput.value);
});
els.reportDateInput.addEventListener("change", () => {
  if (els.reportDateInput.value) loadReportPreview(els.reportDateInput.value);
});
els.reportCopyBtn.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(els.reportMessagePre.textContent);
    showToast("Report text copied to clipboard.");
  } catch {
    showToast("Could not copy to clipboard.", true);
  }
});
els.reportModal.addEventListener("click", (e) => {
  if (e.target === els.reportModal) closeReportModal();
});

// Escape key closes open modal
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (!els.editModal.hidden) closeEditModal();
    else if (!els.reportModal.hidden) closeReportModal();
  }
});

// Initial boot
updateSortUI();
updateActiveFilterTags();
fetchTransactions();
