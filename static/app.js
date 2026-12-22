const state = {
  showtimes: [],
  selectedIds: new Set(),
  lastSearchResponse: null,
  lastSeatsResponse: null,
};

const els = {
  form: document.getElementById("search-form"),
  movie: document.getElementById("movie-input"),
  city: document.getElementById("city-input"),
  cityOptions: document.getElementById("city-options"),
  date: document.getElementById("date-input"),
  platform: document.getElementById("platform-select"),
  searchBtn: document.getElementById("search-btn"),
  feedback: document.getElementById("search-feedback"),
  apiStatus: document.getElementById("api-status"),

  stage1: document.getElementById("stage1-section"),
  stage1Summary: document.getElementById("stage1-summary"),
  filterVenue: document.getElementById("filter-venue"),
  filterPlatform: document.getElementById("filter-platform"),
  filterFormat: document.getElementById("filter-format"),
  filterTime: document.getElementById("filter-time"),
  selectFilteredBtn: document.getElementById("select-filtered-btn"),
  clearSelectionBtn: document.getElementById("clear-selection-btn"),
  selectionCount: document.getElementById("selection-count"),
  includeSeatIds: document.getElementById("include-seat-ids"),
  fetchSeatsBtn: document.getElementById("fetch-seats-btn"),
  headerCheck: document.getElementById("header-check"),
  showtimesTbody: document.getElementById("showtimes-tbody"),

  stage2: document.getElementById("stage2-section"),
  stage2Summary: document.getElementById("stage2-summary"),
  tabTableBtn: document.getElementById("tab-table-btn"),
  tabJsonBtn: document.getElementById("tab-json-btn"),
  availabilityView: document.getElementById("availability-view"),
  availabilityTbody: document.getElementById("availability-tbody"),
  jsonView: document.getElementById("json-view"),
  jsonOutput: document.getElementById("json-output"),
  copyJsonBtn: document.getElementById("copy-json-btn"),
  downloadJsonBtn: document.getElementById("download-json-btn"),
};

function setStatus(label, kind = "idle") {
  els.apiStatus.textContent = label;
  els.apiStatus.className = `status-pill status-${kind}`;
}

function showFeedback(message, kind = "info") {
  if (!message) {
    els.feedback.classList.add("hidden");
    els.feedback.textContent = "";
    return;
  }
  els.feedback.textContent = message;
  els.feedback.className = `feedback ${kind}`;
}

function formatStatusLabel(status) {
  if (status === "filling_fast") return "Filling Fast";
  if (status === "almost_full") return "Almost Full";
  return "Available";
}

function matchesTimeWindow(minutes, windowKey) {
  if (windowKey === "all" || minutes == null) return true;
  if (windowKey === "morning") return minutes < 12 * 60;
  if (windowKey === "afternoon") return minutes >= 12 * 60 && minutes < 17 * 60;
  if (windowKey === "evening") return minutes >= 17 * 60 && minutes < 21 * 60;
  if (windowKey === "night") return minutes >= 21 * 60;
  return true;
}

function getFilteredShowtimes() {
  const venueQ = els.filterVenue.value.trim().toLowerCase();
  const plat = els.filterPlatform.value;
  const fmt = els.filterFormat.value;
  const timeWin = els.filterTime.value;

  return state.showtimes.filter((s) => {
    if (venueQ && !s.venue_name.toLowerCase().includes(venueQ)) return false;
    if (plat !== "all" && s.platform !== plat) return false;
    if (fmt !== "all") {
      const label = [s.language, s.format, s.screen_info].filter(Boolean).join(" | ");
      if (!label.includes(fmt)) return false;
    }
    if (!matchesTimeWindow(s.minutes_from_midnight, timeWin)) return false;
    return true;
  });
}

function updateSelectionBadge() {
  const count = state.selectedIds.size;
  els.selectionCount.textContent = `${count} selected`;
  els.fetchSeatsBtn.disabled = state.showtimes.length === 0;
}

function populateFormatFilter(showtimes) {
  const opts = new Set();
  for (const s of showtimes) {
    if (s.language) opts.add(s.language);
    if (s.format) opts.add(s.format);
  }
  els.filterFormat.innerHTML = '<option value="all">All Formats &amp; Languages</option>';
  for (const val of Array.from(opts).sort()) {
    const opt = document.createElement("option");
    opt.value = val;
    opt.textContent = val;
    els.filterFormat.appendChild(opt);
  }
}

function renderShowtimesTable() {
  const filtered = getFilteredShowtimes();
  els.showtimesTbody.innerHTML = "";

  if (filtered.length === 0) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td colspan="6" class="muted">No showtimes match the active filters.</td>`;
    els.showtimesTbody.appendChild(tr);
    els.headerCheck.checked = false;
    updateSelectionBadge();
    return;
  }

  let allVisibleSelected = true;
  for (const s of filtered) {
    const checked = state.selectedIds.has(s.id);
    if (!checked) allVisibleSelected = false;

    const tr = document.createElement("tr");
    const fmtParts = [s.language, s.format, s.screen_info].filter(Boolean).join(" · ") || "Standard";
    tr.innerHTML = `
      <td class="col-check">
        <input type="checkbox" data-id="${s.id}" ${checked ? "checked" : ""} />
      </td>
      <td><span class="badge platform-${s.platform}">${s.platform}</span></td>
      <td><strong>${escapeHtml(s.venue_name)}</strong></td>
      <td><strong>${escapeHtml(s.showtime)}</strong></td>
      <td>${escapeHtml(fmtParts)}</td>
      <td><span class="status-pill status-${s.status}">${formatStatusLabel(s.status)}</span></td>
    `;
    const cb = tr.querySelector('input[type="checkbox"]');
    cb.addEventListener("change", () => {
      if (cb.checked) state.selectedIds.add(s.id);
      else state.selectedIds.delete(s.id);
      updateSelectionBadge();
    });
    els.showtimesTbody.appendChild(tr);
  }

  els.headerCheck.checked = allVisibleSelected;
  updateSelectionBadge();
}

function renderAvailability(seatsResp) {
  state.lastSeatsResponse = seatsResp;
  els.stage2.classList.remove("hidden");
  els.stage2Summary.textContent = `Checked ${seatsResp.count} showtime(s) at ${new Date(
    seatsResp.fetched_at
  ).toLocaleTimeString()}${seatsResp.errors.length ? ` · ${seatsResp.errors.length} error(s)` : ""}`;

  els.availabilityTbody.innerHTML = "";

  for (const item of seatsResp.results) {
    const tr = document.createElement("tr");
    const fmtLabel = [item.language, item.format].filter(Boolean).join(" · ");

    if (item.error) {
      tr.innerHTML = `
        <td><span class="badge platform-${item.platform}">${item.platform}</span></td>
        <td>
          <strong>${escapeHtml(item.venue_name)}</strong>
          <div class="muted">${escapeHtml(item.showtime)} ${fmtLabel ? "· " + escapeHtml(fmtLabel) : ""}</div>
        </td>
        <td colspan="3"><span class="status-pill status-error">Error: ${escapeHtml(item.error)}</span></td>
      `;
      els.availabilityTbody.appendChild(tr);
      continue;
    }

    const priceRange =
      item.min_price != null
        ? item.min_price === item.max_price
          ? `₹${item.min_price}`
          : `₹${item.min_price} – ₹${item.max_price}`
        : "—";

    const tiersHtml = item.tiers
      .map((t) => {
        const bestNote = t.best_seats ? ` (${t.best_seats} best)` : "";
        const seatIdsHtml =
          t.available_seats && t.available_seats.length
            ? `<div class="seat-ids-preview">${escapeHtml(t.available_seats.join(", "))}</div>`
            : "";
        return `
          <div class="tier-pill">
            <span>${escapeHtml(t.tier_name)} · ₹${t.price}</span>
            <strong>${t.available}/${t.total} avail${bestNote}</strong>
            ${seatIdsHtml}
          </div>
        `;
      })
      .join("");

    tr.innerHTML = `
      <td><span class="badge platform-${item.platform}">${item.platform}</span></td>
      <td>
        <strong>${escapeHtml(item.venue_name)}</strong>
        <div class="muted">${escapeHtml(item.showtime)} ${fmtLabel ? "· " + escapeHtml(fmtLabel) : ""}</div>
      </td>
      <td><strong>${priceRange}</strong></td>
      <td>
        <strong>${item.total_available}</strong> / ${item.total_seats}
      </td>
      <td>
        <div class="tier-list">${tiersHtml || '<span class="muted">No tier data</span>'}</div>
      </td>
    `;
    els.availabilityTbody.appendChild(tr);
  }

  els.jsonOutput.textContent = JSON.stringify(seatsResp, null, 2);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function init() {
  const today = new Date();
  const yyyy = today.getFullYear();
  const mm = String(today.getMonth() + 1).padStart(2, "0");
  const dd = String(today.getDate()).padStart(2, "0");
  els.date.value = `${yyyy}-${mm}-${dd}`;

  try {
    const res = await fetch("/api/cities");
    if (res.ok) {
      const cities = await res.json();
      for (const c of cities) {
        const opt = document.createElement("option");
        opt.value = c.name;
        els.cityOptions.appendChild(opt);
      }
    }
  } catch (_) {}
}

els.form.addEventListener("submit", async (e) => {
  e.preventDefault();
  showFeedback("");
  els.searchBtn.disabled = true;
  els.searchBtn.textContent = "Searching...";
  setStatus("Fetching showtimes...", "busy");

  try {
    const payload = {
      movie: els.movie.value.trim(),
      city: els.city.value.trim(),
      date: els.date.value,
      platform: els.platform.value,
    };

    const res = await fetch("/api/showtimes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      const errText = await res.text();
      throw new Error(errText || `HTTP ${res.status}`);
    }

    const data = await res.json();
    state.lastSearchResponse = data;
    state.showtimes = data.showtimes || [];
    state.selectedIds.clear();

    populateFormatFilter(state.showtimes);
    els.stage1.classList.remove("hidden");

    const matchedList = Object.entries(data.matched_movies || {})
      .filter(([, title]) => Boolean(title))
      .map(([plat, title]) => `${plat}: ${title}`)
      .join(" | ");

    els.stage1Summary.textContent = `${state.showtimes.length} showtime(s) found${
      matchedList ? ` (${matchedList})` : ""
    }`;

    const errorEntries = Object.entries(data.errors || {});
    if (errorEntries.length > 0) {
      const msg = errorEntries.map(([p, err]) => `${p}: ${err}`).join(" | ");
      showFeedback(msg, state.showtimes.length > 0 ? "warn" : "error");
    }

    renderShowtimesTable();
    els.jsonOutput.textContent = JSON.stringify(data, null, 2);
    setStatus("Showtimes loaded", "ready");
  } catch (err) {
    showFeedback(`Search failed: ${err.message}`, "error");
    setStatus("Error", "error");
  } finally {
    els.searchBtn.disabled = false;
    els.searchBtn.textContent = "Find Showtimes";
  }
});

[els.filterVenue, els.filterPlatform, els.filterFormat, els.filterTime].forEach((el) => {
  el.addEventListener("input", renderShowtimesTable);
  el.addEventListener("change", renderShowtimesTable);
});

els.headerCheck.addEventListener("change", () => {
  const filtered = getFilteredShowtimes();
  for (const s of filtered) {
    if (els.headerCheck.checked) state.selectedIds.add(s.id);
    else state.selectedIds.delete(s.id);
  }
  renderShowtimesTable();
});

els.selectFilteredBtn.addEventListener("click", () => {
  for (const s of getFilteredShowtimes()) {
    state.selectedIds.add(s.id);
  }
  renderShowtimesTable();
});

els.clearSelectionBtn.addEventListener("click", () => {
  state.selectedIds.clear();
  renderShowtimesTable();
});

els.fetchSeatsBtn.addEventListener("click", async () => {
  const filtered = getFilteredShowtimes();
  let targets = state.showtimes.filter((s) => state.selectedIds.has(s.id));
  if (targets.length === 0) {
    targets = filtered;
  }
  if (targets.length === 0) {
    showFeedback("No showtimes selected or matched by filters.", "warn");
    return;
  }
  if (targets.length > 25) {
    showFeedback(
      `Selected ${targets.length} showtimes; checking the first 25 to avoid long timeouts.`,
      "warn"
    );
    targets = targets.slice(0, 25);
  } else {
    showFeedback("");
  }

  els.fetchSeatsBtn.disabled = true;
  els.fetchSeatsBtn.textContent = `Fetching ${targets.length} showtime(s)...`;
  setStatus(`Checking ${targets.length} seat map(s)...`, "busy");

  try {
    const res = await fetch("/api/seats", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        showtimes: targets,
        include_seat_ids: els.includeSeatIds.checked,
      }),
    });
    if (!res.ok) {
      const errText = await res.text();
      throw new Error(errText || `HTTP ${res.status}`);
    }
    const data = await res.json();
    renderAvailability(data);
    setStatus("Seat data updated", "ready");
  } catch (err) {
    showFeedback(`Seat fetch failed: ${err.message}`, "error");
    setStatus("Error", "error");
  } finally {
    els.fetchSeatsBtn.disabled = false;
    els.fetchSeatsBtn.textContent = "Fetch Real-Time Seats & Prices";
  }
});

els.tabTableBtn.addEventListener("click", () => {
  els.tabTableBtn.classList.add("active");
  els.tabJsonBtn.classList.remove("active");
  els.availabilityView.classList.remove("hidden");
  els.jsonView.classList.add("hidden");
});

els.tabJsonBtn.addEventListener("click", () => {
  els.tabJsonBtn.classList.add("active");
  els.tabTableBtn.classList.remove("active");
  els.jsonView.classList.remove("hidden");
  els.availabilityView.classList.add("hidden");
});

els.copyJsonBtn.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(els.jsonOutput.textContent);
    els.copyJsonBtn.textContent = "Copied!";
    setTimeout(() => (els.copyJsonBtn.textContent = "Copy JSON"), 1500);
  } catch (_) {}
});

els.downloadJsonBtn.addEventListener("click", () => {
  const blob = new Blob([els.jsonOutput.textContent], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `seat-availability-${els.date.value || "export"}.json`;
  a.click();
  URL.revokeObjectURL(url);
});

init();
