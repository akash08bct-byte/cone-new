let bridge = null;

new QWebChannel(qt.webChannelTransport, function(channel) {
  bridge = channel.objects.bridge;

  const dashboardBtn = document.getElementById("btnDashboard");

  if (dashboardBtn) {
    dashboardBtn.addEventListener("click", () => {
      if (bridge && bridge.showHome) bridge.showHome();
    });
  }

  startStorageIndicator(bridge);

  window.requestAnimationFrame(() => {
    try { boot(); }
      catch (e) { console.error("boot() failed:", e); }
    });
});

const $ = (id) => document.getElementById(id);

const show = (id, on) => {
  const el = $(id);
  if (!el) return;
  el.style.display = on ? "" : "none";
};

let toastTimer;
const toast = (msg) => {
  const t = $("toast");
  if (!t) return;
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 2800);
};

function openHomePage() {
  if (bridge && bridge.showHome) bridge.showHome();
}

function openReportPage() {
  if (bridge && bridge.showReport) bridge.showReport();
}

function openControllerPage() {
  if (bridge && bridge.showController) bridge.showController();
}

function openSettingPage() {
  if (bridge && bridge.showSetting) bridge.showSetting();
}

function openTrainingPage() {
  if (bridge && bridge.showTraining) bridge.showTraining();
  else openControllerPage();
}

let selectedShiftId = null;

function setSelectedShift(id, labelText) {
  selectedShiftId = id;
  document.getElementById("shift_selected").textContent = labelText || "None";
  document.getElementById("shift_remove").disabled = !selectedShiftId;
}

function fmtTime(t) {
  // input is "HH:MM" -> keep
  return t || "";
}

async function refreshShiftList() {
  if (!bridge || !bridge.shift_list) return;

  try {
    const data = JSON.parse(await bridge.shift_list());
    if (!Array.isArray(data)) {
      toast(data.message || "Could not load shifts.");
      return;
    }

    const tbody = document.getElementById("shift_tbody");
    tbody.innerHTML = "";
    setSelectedShift(null, "None");

    if (!data.length) {
      tbody.innerHTML = '<tr><td colspan="5">No shifts added</td></tr>';
      return;
    }

    data.forEach(row => {
      const tr = document.createElement("tr");
      tr.insertCell().textContent = row.id;

      const select = document.createElement("button");
      select.type = "button";
      select.className = "shift-select";
      select.textContent = row.shift_name || "Unnamed shift";
      select.setAttribute("aria-pressed", "false");
      select.setAttribute("aria-label", `Select ${select.textContent}, shift ${row.id}`);
      tr.insertCell().appendChild(select);

      tr.insertCell().textContent = fmtTime(row.start_time);
      tr.insertCell().textContent = fmtTime(row.end_time);
      tr.insertCell().textContent = row.status == 1 ? "Active" : "Inactive";

      tr.onclick = () => {
        const previous = tbody.querySelector(".is-selected");
        if (previous) {
          previous.classList.remove("is-selected");
          previous.querySelector(".shift-select").setAttribute("aria-pressed", "false");
        }
        tr.classList.add("is-selected");
        select.setAttribute("aria-pressed", "true");
        setSelectedShift(row.id, `${select.textContent} (#${row.id})`);
      };

      tbody.appendChild(tr);
    });
  } catch (err) {
    console.error(err);
    toast("Could not load shifts.");
  }
}


// Add shift
document.getElementById("shift_add")?.addEventListener("click", async (event) => {
  if (!bridge?.shift_add) return toast("Bridge not ready");

  const name  = document.getElementById("shift_name").value.trim();
  const start = document.getElementById("shift_start").value;
  const end   = document.getElementById("shift_end").value;

  if (!name) return toast("Enter shift name");
  if (!start) return toast("Select start time");
  if (!end) return toast("Select end time");

  const button = event.currentTarget;
  button.disabled = true;
  try {
    const resp = await bridge.shift_add(name, start, end);   // ✅ correct
    if (resp === "OK") {
      toast("Shift added");
      document.getElementById("shift_name").value = "";
      document.getElementById("shift_start").value = "";
      document.getElementById("shift_end").value = "";
      await refreshShiftList();
    } else {
      toast(resp || "Failed");
    }
  } catch (e) {
    console.error(e);
    toast("Failed");
  } finally {
    button.disabled = false;
  }
});

// Remove shift
document.getElementById("shift_remove")?.addEventListener("click", async () => {
  if (!selectedShiftId) return;
  if (!bridge?.shift_delete) return toast("Bridge not ready");

  try {
    const resp = await bridge.shift_delete(String(selectedShiftId));  // ✅ correct
    if (resp === "OK") {
      toast("Shift removed");
      selectedShiftId = null;
      await refreshShiftList();
    } else {
      toast(resp || "Failed");
    }
  } catch (e) {
    console.error(e);
    toast("Failed");
  }
});

const lightExposureKeys = ["white_exposure", "uv_exposure"];

const quickSettings = {
  camera_name: "camera_name",
  white_exposure: "white_exposure",
  uv_exposure: "uv_exposure",
  min_exposure: "min_exposure",
  max_exposure: "max_exposure",
  jobid: "jobid",
  top_white_threshold: "top_white_threshold",
  top_uv_threshold: "top_uv_threshold",
  tip_threshold: "tip_threshold"
};

const jsonSettings = {
  camera_name: {
    load: () => bridge.get_setup_setting("camera_name"),
    save: (value) => bridge.set_setup_setting("camera_name", value)
  },
  white_exposure: {
    load: () => bridge.get_setup_setting("white_exposure"),
    save: (value) => bridge.set_setup_setting("white_exposure", value)
  },
  uv_exposure: {
    load: () => bridge.get_setup_setting("uv_exposure"),
    save: (value) => bridge.set_setup_setting("uv_exposure", value)
  },
  min_exposure: {
    load: () => bridge.get_setup_setting("min_exposure"),
    save: (value) => bridge.set_setup_setting("min_exposure", value)
  },
  max_exposure: {
    load: () => bridge.get_setup_setting("max_exposure"),
    save: (value) => bridge.set_setup_setting("max_exposure", value)
  },
  jobid: {
    load: loadJobSetting,
    save: (value) => bridge.set_setup_setting("jobid", value)
  },
  top_white_threshold: {
    load: () => bridge.get_top_white_threshold(),
    save: (value) => bridge.set_top_white_threshold(value)
  },
  top_uv_threshold: {
    load: () => bridge.get_top_uv_threshold(),
    save: (value) => bridge.set_top_uv_threshold(value)
  },
  tip_threshold: {
    load: () => bridge.get_tip_threshold(),
    save: (value) => bridge.set_tip_threshold(value)
  }
};

function bindQuickButtons() {
  for (const [key, suffix] of Object.entries(quickSettings)) {
    $(`s_${suffix}`).onclick = () => saveKey(key);
    $(`c_${suffix}`).onclick = () => unlockKey(key);
  }
}

function unlockKey(key) {
  const edit = $(`c_${quickSettings[key]}`);
  edit.disabled = true;
  try {
    applyLock(key, false);
    $(key).focus();
  } catch (err) {
    console.error(err);
    toast("Could not unlock this setting");
  } finally {
    edit.disabled = false;
  }
}

async function saveKey(key) {
  const save = $(`s_${quickSettings[key]}`);
  save.disabled = true;
  try {
    if (!$(key).reportValidity()) return;
    const result = JSON.parse(await jsonSettings[key].save($(key).value));
    if (result.message) {
      toast(result.message);
      return;
    }
    $(key).value = result.value;
    applyLock(key, true);
    if (key === "min_exposure" || key === "max_exposure") {
      await Promise.all(lightExposureKeys.map((exposureKey) => loadJsonSetting(exposureKey, false)));
    }
    const action = $(`c_${quickSettings[key]}`);
    (action.hidden ? save : action).focus();
    toast("Setting saved");
  } catch (err) {
    console.error(err);
    toast("Could not save this setting");
  } finally {
    save.disabled = false;
  }
}

async function loadJobSetting() {
  const saved = await bridge.get_setup_setting("jobid");
  const current = JSON.parse(saved).value;
  const select = $("jobid");
  const jobs = new Set();
  try {
    const data = JSON.parse(await bridge.training_job_options());
    for (const { job_id: id } of data) {
      if (id) jobs.add(id);
    }
  } catch (err) {
    console.error("Could not load saved jobs", err);
    select.options[0].textContent = "Could not load jobs";
  }

  if (current) jobs.add(current);
  if (jobs.size === 0 && select.options[0].textContent === "Select a Job ID") {
    select.options[0].textContent = "No saved jobs";
  }
  for (const id of jobs) {
    const option = document.createElement("option");
    option.value = id;
    option.textContent = id;
    select.appendChild(option);
  }
  return saved;
}

async function loadJsonSetting(key, loadValue = true) {
  try {
    const result = JSON.parse(await jsonSettings[key].load());
    if (result.message) {
      toast(result.message);
      return;
    }
    if (lightExposureKeys.includes(key)) {
      const input = $(key);
      const limits = result.limits;
      input.min = limits.min;
      input.max = limits.max;
      $(`${key}_limits`).textContent = `${limits.min}–${limits.max} µs`;
    }
    if (loadValue) {
      $(key).value = result.value;
      applyLock(key, $(key).value !== "");
    }
  } catch (err) {
    console.error(err);
    toast("Could not read this setting");
  }
}

function applyLock(key, isLocked) {
  const suffix = quickSettings[key];
  $(key).disabled = isLocked;
  $(`s_${suffix}`).hidden = isLocked;
  $(`c_${suffix}`).hidden = !isLocked;
  const state = $(`${key}_state`);
  state.textContent = isLocked ? "Locked" : "Editable";
  state.classList.toggle("is-locked", isLocked);
}

// ---------------- Tip Images State ----------------
let TIP_IMAGES = [];              // [{name, url}]
let TIP_SELECTED = new Set();     // Set of filenames

function updateTipCount() {
  const el = $("tip_count");
  if (el) el.textContent = String(TIP_SELECTED.size);
  const saveButton = $("tip_save");
  saveButton.disabled = TIP_SELECTED.size === 0;
  const selectAll = $("tip_select_all");
  if (selectAll) {
    selectAll.disabled = TIP_IMAGES.length === 0 || TIP_SELECTED.size === TIP_IMAGES.length;
  }
  $("tip_delete").disabled = TIP_SELECTED.size === 0;
}

function renderTipImages() {
  const gallery = $("defectImageContainer");
  if (!gallery) return;

  gallery.textContent = "";
  if (!TIP_IMAGES.length) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No tip images available.";
    gallery.appendChild(empty);
  }

  TIP_IMAGES.forEach(item => {
    const card = document.createElement("div");
    card.className = "tip-card";
    const label = document.createElement("label");
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "imageCheckBox";
    checkbox.checked = TIP_SELECTED.has(item.name);
    checkbox.setAttribute("aria-label", `Select ${item.name}`);

    const preview = document.createElement("div");
    preview.className = "cone-img-wrap";
    const image = document.createElement("img");
    image.className = "ConeImageStyle";
    image.src = item.url;
    image.alt = "";
    preview.appendChild(image);
    const name = document.createElement("span");
    name.className = "tip-filename";
    name.textContent = item.name;
    name.title = item.name;
    label.append(checkbox, preview, name);
    card.appendChild(label);
    gallery.appendChild(card);

    checkbox.addEventListener("change", () => {
      if (checkbox.checked) TIP_SELECTED.add(item.name);
      else TIP_SELECTED.delete(item.name);
      updateTipCount();
    });
  });
  updateTipCount();
}

// ---------------- BOOT ----------------
async function boot() {
  // tabs
  const tabs = document.querySelectorAll(".settings-tabs .tab");
  tabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      tabs.forEach((tab) => {
        const active = tab === btn;
        tab.classList.toggle("active", active);
        tab.setAttribute("aria-pressed", String(active));
        show(tab.getAttribute("aria-controls"), active);
      });
      if (btn.dataset.sub === "shift") {
        refreshShiftList();  
      }
    });
  });


  bindQuickButtons();

  await Promise.all(Object.keys(jsonSettings).map((key) => loadJsonSetting(key)));

  bindTipButtons();

  // Load from backend: images + selected list
  await loadTipImagesFromBackend();
  await refreshShiftList();
  attachClickableTimePicker("shift_start", 5); // 5 min step (change to 15 if needed)
  attachClickableTimePicker("shift_end", 5);


  //modified by Gokul
  // ---- Shift Report Receivers button ----
const mailBtn = document.getElementById("btnShiftMailReceivers");
if (mailBtn) {
  mailBtn.onclick = () => {
    if (!bridge || typeof bridge.open_mail_popup !== "function") {
      toast("Bridge not ready");
      return;
    }
    bridge.open_mail_popup();
  };
}

}

// ---------------- Tip Buttons ----------------
function bindTipButtons() {
  document.querySelector("#sub-entry .card-heading p").textContent =
    "Select one or more images to save or delete.";
  $("tip_save").textContent = "Save selection";

  const selectAll = document.createElement("button");
  selectAll.id = "tip_select_all";
  selectAll.type = "button";
  selectAll.className = "btn ghost";
  selectAll.textContent = "Select all";
  selectAll.disabled = true;
  selectAll.onclick = () => {
    for (const item of TIP_IMAGES) TIP_SELECTED.add(item.name);
    $("defectImageContainer").querySelectorAll(".imageCheckBox").forEach((checkbox) => {
      checkbox.checked = true;
    });
    updateTipCount();
  };
  $("tip_clear").before(selectAll);

  $("tip_save").onclick = () => {
    const names = [...TIP_SELECTED];
    if (names.length) {
      return saveTipSelection(names, names.length === 1 ? "Tip image saved." : `${names.length} tip images saved.`);
    }
  };
  $("tip_clear").onclick = () => saveTipSelection([], "Tip image selection cleared.");
  $("tip_refresh").onclick = loadTipImagesFromBackend;
  $("tip_delete").onclick = async () => {
    try {
      const result = JSON.parse(await bridge.delete_good_images(JSON.stringify([...TIP_SELECTED])));
      const refreshed = await loadTipImagesFromBackend();
      if (result.message) throw new Error(result.message);
      if (refreshed) toast(`Deleted ${result.deleted.length} image(s).`);
    } catch (err) {
      console.error(err);
      toast("Could not delete the selected tip images.");
    }
  };
}

async function saveTipSelection(names, message) {
  try {
    const result = JSON.parse(await bridge.save_tip_image_selection(JSON.stringify(names)));
    if (result.message) throw new Error(result.message);
    TIP_SELECTED = new Set(result.selected);
    renderTipImages();
    toast(message);
  } catch (err) {
    console.error(err);
    toast(err.message || "Could not save the tip image selection.");
  }
}

async function loadTipImagesFromBackend() {
  try {
    const result = JSON.parse(await bridge.get_tip_images());
    if (result.message) throw new Error(result.message);
    TIP_IMAGES = result.items;
    TIP_SELECTED = new Set(result.selected);
    renderTipImages();
    return true;
  } catch (err) {
    console.error(err);
    toast("Could not load tip images.");
    return false;
  }
}

let _timePopupEl = null;

function buildTimeList(stepMinutes = 5) {
  const out = [];
  for (let h = 0; h < 24; h++) {
    for (let m = 0; m < 60; m += stepMinutes) {
      const hh = String(h).padStart(2, "0");
      const mm = String(m).padStart(2, "0");
      out.push(`${hh}:${mm}`);
    }
  }
  return out;
}

function closeTimePopup() {
  if (_timePopupEl) {
    _timePopupEl.remove();
    _timePopupEl = null;
  }
}

function openTimePopupForInput(inputEl, stepMinutes = 5) {
  closeTimePopup();

  const rect = inputEl.getBoundingClientRect();
  const popup = document.createElement("div");
  popup.className = "time-popup";

  // position below input
  const left = rect.left;
  const top  = rect.bottom + 6;

  popup.style.left = `${Math.max(8, left)}px`;
  popup.style.top  = `${Math.max(8, top)}px`;

  const times = buildTimeList(stepMinutes);
  popup.innerHTML = times.map(t => `<div class="trow" data-t="${t}">${t}</div>`).join("");

  popup.addEventListener("click", (e) => {
    const row = e.target.closest(".trow");
    if (!row) return;
    inputEl.value = row.dataset.t;       // ✅ set HH:MM
    inputEl.dispatchEvent(new Event("change", { bubbles: true }));
    closeTimePopup();
  });

  document.body.appendChild(popup);
  _timePopupEl = popup;

  // close on outside click
  setTimeout(() => {
    const onDoc = (ev) => {
      if (!_timePopupEl) return document.removeEventListener("mousedown", onDoc, true);
      if (ev.target === inputEl) return;
      if (_timePopupEl.contains(ev.target)) return;
      closeTimePopup();
      document.removeEventListener("mousedown", onDoc, true);
    };
    document.addEventListener("mousedown", onDoc, true);
  }, 0);
}

function attachClickableTimePicker(inputId, stepMinutes = 5) {
  const el = document.getElementById(inputId);
  if (!el) return;

  el.addEventListener("click", (event) => {
    event.preventDefault();
    openTimePopupForInput(el, stepMinutes);
  });
  el.addEventListener("keydown", closeTimePopup);
}
