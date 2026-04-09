const API = "";

const state = {
  config: null,
  jobs: []
};

function qs(sel) {
  return document.querySelector(sel);
}

function qsa(sel) {
  return Array.from(document.querySelectorAll(sel));
}

function formatStatus(status) {
  if (status === "queued") return "в очереди";
  if (status === "running") return "в работе";
  if (status === "success") return "готово";
  if (status === "failed") return "ошибка";
  return status || "—";
}

function switchPage(page) {
  qsa(".page").forEach((el) => el.classList.remove("active"));
  qsa(".nav-btn").forEach((btn) => btn.classList.remove("active"));
  const pageEl = qs(`#page-${page}`);
  if (pageEl) pageEl.classList.add("active");
  const navBtn = qs(`.nav-btn[data-page='${page}']`);
  if (navBtn) navBtn.classList.add("active");
}

function setCounts() {
  const queueCount = state.jobs.filter((j) => j.status === "queued").length;
  const runningCount = state.jobs.filter((j) => j.status === "running").length;
  const doneCount = state.jobs.filter((j) => j.status === "success").length;
  qs("#queueCount").textContent = queueCount;
  qs("#runningCount").textContent = runningCount;
  qs("#doneCount").textContent = doneCount;
}

function currentJob() {
  const running = state.jobs.find((j) => j.status === "running");
  if (running) return running;
  const queued = state.jobs.find((j) => j.status === "queued");
  if (queued) return queued;
  return state.jobs[0];
}

function renderCurrentJob() {
  const job = currentJob();
  if (!job) {
    qs("#currentJobId").textContent = "—";
    qs("#progressBar").style.width = "0%";
    qs("#progressStage").textContent = "Стадия: —";
    qs("#progressValue").textContent = "0%";
    qs("#logBox").textContent = "Нет активных задач";
    return;
  }
  qs("#currentJobId").textContent = job.id;
  qs("#progressBar").style.width = `${job.progress || 0}%`;
  qs("#progressStage").textContent = `Стадия: ${job.stage || "—"}`;
  qs("#progressValue").textContent = `${job.progress || 0}%`;
  const logs = (job.logs || []).slice(-80);
  qs("#logBox").textContent = logs.join("\n") || "Логи появятся после старта";
}

function renderJobsTable() {
  const container = qs("#jobsTable");
  if (!container) return;
  const header = `<div class="table-row header">
    <div>URL</div>
    <div>Статус</div>
    <div>Прогресс</div>
    <div>Создана</div>
    <div>Файл</div>
  </div>`;

  const rows = state.jobs.map((job) => {
    const file = job.download_url ? `<a href="${job.download_url}" target="_blank">архив</a>` : "—";
    return `<div class="table-row">
      <div class="muted">${job.url}</div>
      <div>${formatStatus(job.status)}</div>
      <div>${job.progress || 0}%</div>
      <div>${job.created_at || ""}</div>
      <div>${file}</div>
    </div>`;
  }).join("");

  const html = header + rows;
  if (container.innerHTML !== html) container.innerHTML = html;
}

function renderVideos() {
  const container = qs("#videosGrid");
  if (!container) return;
  const doneJobs = state.jobs.filter((j) => j.status === "success");
  if (!doneJobs.length) {
    container.innerHTML = "<div class='muted'>Пока нет готовых видео</div>";
    return;
  }

  // Строим данные и сравниваем с предыдущими чтобы не перерисовывать
  const key = JSON.stringify(doneJobs.map(j => j.id + (j.metrics?.reels_count || 0)));
  if (container.dataset.key === key) return;
  container.dataset.key = key;

  container.innerHTML = doneJobs.map((job) => {
    const title = job.metrics?.title || job.url;
    const reelsCount = job.metrics?.reels_count ?? job.reels_count ?? 0;
    const archive = job.download_url ? `<a href="${job.download_url}" target="_blank" class="primary btn-sm">Скачать архив (${reelsCount} рилсов)</a>` : "";
    const previewFiles = job.metrics?.reels_preview || [];

    let videos = "";
    if (job.engine_job_id && previewFiles.length) {
      videos = previewFiles.map((f) => {
        const src = `/media/${job.engine_job_id}/${encodeURIComponent(f)}`;
        return `<div class="reel-thumb" onclick="openPlayer('${src}')">
          <video preload="metadata" muted src="${src}"></video>
          <div class="play-icon">&#9654;</div>
        </div>`;
      }).join("");
    } else {
      videos = `<div class="muted">Превью нет (reels удалены)</div>`;
    }

    return `<div class="video-card">
      <strong>${title}</strong>
      <div class="reels-grid">${videos}</div>
      ${archive}
    </div>`;
  }).join("");
}

function openPlayer(src) {
  let overlay = qs("#videoOverlay");
  if (!overlay) {
    overlay = document.createElement("div");
    overlay.id = "videoOverlay";
    overlay.innerHTML = `<div class="overlay-bg"></div><div class="overlay-content"><video id="overlayVideo" controls autoplay></video><button class="overlay-close">&times;</button></div>`;
    document.body.appendChild(overlay);
    overlay.querySelector(".overlay-bg").addEventListener("click", closePlayer);
    overlay.querySelector(".overlay-close").addEventListener("click", closePlayer);
  }
  const vid = qs("#overlayVideo");
  vid.src = src;
  vid.play();
  overlay.classList.add("active");
}

function closePlayer() {
  const overlay = qs("#videoOverlay");
  if (!overlay) return;
  const vid = qs("#overlayVideo");
  vid.pause();
  vid.src = "";
  overlay.classList.remove("active");
}

function renderCosts() {
  const container = qs("#costsTable");
  if (!container) return;
  const doneJobs = state.jobs.filter((j) => j.status === "success");
  if (!doneJobs.length) {
    container.innerHTML = "<div class='muted'>Нет данных</div>";
    return;
  }
  const header = `<div class="table-row header">
    <div>Видео</div>
    <div>Whisper</div>
    <div>LLM in/out</div>
    <div>Total</div>
    <div>Длина</div>
  </div>`;
  const rows = doneJobs.map((job) => {
    const metrics = job.metrics || {};
    const costs = job.costs || {};
    const title = metrics.title || job.url;
    const duration = metrics.duration_min ? `${metrics.duration_min} мин` : "—";
    const llm = `${costs.llm_input_cost || 0}/${costs.llm_output_cost || 0}`;
    return `<div class="table-row">
      <div class="muted">${title}</div>
      <div>${costs.whisper_cost ?? "—"}</div>
      <div>${llm}</div>
      <div>${costs.total_cost ?? "—"}</div>
      <div>${duration}</div>
    </div>`;
  }).join("");

  container.innerHTML = header + rows;
}

async function fetchConfig() {
  const res = await fetch(`${API}/api/config`);
  state.config = await res.json();
  fillForms();
}

async function fetchJobs() {
  const res = await fetch(`${API}/api/jobs`);
  state.jobs = await res.json();
  setCounts();
  renderCurrentJob();
  renderJobsTable();
  renderVideos();
  renderCosts();
}

function fillForms() {
  if (!state.config) return;
  const pipeline = state.config.pipeline || {};
  const providers = state.config.providers || {};
  const pricing = state.config.pricing || {};

  const settingsForm = qs("#settingsForm");
  settingsForm.cut_min.value = pipeline.cut_min ?? 10;
  settingsForm.analysis_min.value = pipeline.analysis_min ?? 30;
  settingsForm.vertical_mode.value = pipeline.vertical_mode ?? "smart";
  settingsForm.static_zoom.value = pipeline.static_zoom ?? 0.75;
  settingsForm.target_face.value = pipeline.target_face ?? 0.25;
  settingsForm.safety_gain.value = pipeline.safety_gain ?? 1.4;
  settingsForm.keep_source.checked = !!pipeline.keep_source;
  settingsForm.keep_reels.checked = !!pipeline.keep_reels;

  const providersForm = qs("#providersForm");
  providersForm.deepinfra_key.value = providers.deepinfra_key || "";
  providersForm.cometa_key.value = providers.cometa_key || "";
  providersForm.claude_model.value = providers.claude_model || "";

  const costsForm = qs("#costsForm");
  costsForm.whisper_usd_per_min.value = pricing.whisper_usd_per_min ?? 0.006;
  costsForm.chars_per_token.value = pricing.chars_per_token ?? 4.0;
  costsForm.llm_input_usd_per_1m.value = pricing.llm_input_usd_per_1m ?? 3.0;
  costsForm.llm_output_usd_per_1m.value = pricing.llm_output_usd_per_1m ?? 15.0;
}

async function updateConfig(partial) {
  const res = await fetch(`${API}/api/config`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ config: partial })
  });
  state.config = await res.json();
}

async function startJob() {
  const url = qs("#urlInput").value.trim();
  if (!url) return;
  const res = await fetch(`${API}/api/jobs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url })
  });
  if (!res.ok) {
    const data = await res.json();
    qs("#startStatus").textContent = data.detail || "Ошибка запуска";
    return;
  }
  const job = await res.json();
  qs("#startStatus").textContent = `Добавлено в очередь: ${job.id}`;
  qs("#urlInput").value = "";
  await fetchJobs();
}

function bindEvents() {
  qsa(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchPage(btn.dataset.page));
  });

  qs("#startBtn").addEventListener("click", startJob);

  qs("#settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const payload = {
      pipeline: {
        cut_min: Number(form.cut_min.value),
        analysis_min: Number(form.analysis_min.value),
        vertical_mode: form.vertical_mode.value,
        static_zoom: Number(form.static_zoom.value),
        target_face: Number(form.target_face.value),
        safety_gain: Number(form.safety_gain.value),
        keep_source: form.keep_source.checked,
        keep_reels: form.keep_reels.checked
      }
    };
    await updateConfig(payload);
    qs("#settingsStatus").textContent = "Сохранено";
  });

  qs("#providersForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const payload = {
      providers: {
        deepinfra_key: form.deepinfra_key.value,
        cometa_key: form.cometa_key.value,
        claude_model: form.claude_model.value
      }
    };
    await updateConfig(payload);
    qs("#providersStatus").textContent = "Сохранено";
  });

  qs("#costsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target;
    const payload = {
      pricing: {
        whisper_usd_per_min: Number(form.whisper_usd_per_min.value),
        chars_per_token: Number(form.chars_per_token.value),
        llm_input_usd_per_1m: Number(form.llm_input_usd_per_1m.value),
        llm_output_usd_per_1m: Number(form.llm_output_usd_per_1m.value)
      }
    };
    await updateConfig(payload);
    qs("#costsStatus").textContent = "Сохранено";
  });
}

async function boot() {
  bindEvents();
  await fetchConfig();
  await fetchJobs();
  setInterval(fetchJobs, 3000);
}

boot();
