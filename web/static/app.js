/* KingClip Demo 前端：无构建链，改完刷新即可 */

const $ = (id) => document.getElementById(id);

const state = {
  videos: [],
  bgmMode: "none",
  audioFile: null,
  videoFile: null,
  bgmVideoPreviewUrl: "",
  jobId: null,
  timer: null,
  anchor: "kills",
  inFlight: false,
  pollDelay: 700,
  pollErrors: 0,
  lastJobSignature: "",
  submissionKey: "",
  submissionFingerprint: "",
  completedJob: null,
  editorClips: [],
  editorSources: [],
  selectedEditorSourceId: "",
  editorPendingSeek: null,
  selectedEditorClipId: null,
  editorTool: "trim",
};

/* ---------- 工具 ---------- */
const fmtSize = (bytes) => {
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(0) + " KB";
  return (bytes / 1024 / 1024).toFixed(1) + " MB";
};
const fmtBytes = (bytes) => {
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
};
const fmtTime = (sec) => {
  const s = Math.max(0, Math.floor(sec));
  return String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
};

/* ---------- 视频选择 ---------- */
function renderVideoList() {
  const list = $("video-list");
  list.textContent = "";
  state.videos.forEach((file, idx) => {
    const li = document.createElement("li");
    const name = document.createElement("span");
    name.className = "name";
    name.textContent = file.name;
    const size = document.createElement("span");
    size.className = "size";
    size.textContent = fmtSize(file.size);
    li.append(name, size);
    li.title = "点击移除";
    li.style.cursor = "pointer";
    li.onclick = () => {
      state.videos.splice(idx, 1);
      renderVideoList();
    };
    list.appendChild(li);
  });
  updateStartButton();
}

function addVideos(files) {
  const incoming = Array.from(files).filter((f) => f.type.startsWith("video/") || /\.(mp4|mov|mkv|avi|flv|m4v)$/i.test(f.name));
  const seen = new Set(state.videos.map((f) => f.name + f.size));
  for (const file of incoming) {
    const key = file.name + file.size;
    if (!seen.has(key)) {
      state.videos.push(file);
      seen.add(key);
    }
  }
  if (state.videos.length > 8) {
    state.videos = state.videos.slice(0, 8);
    setStatus("一次最多 8 段，已截断");
  }
  renderVideoList();
}

$("video-input").addEventListener("change", (e) => {
  addVideos(e.target.files);
  e.target.value = "";
});

const dz = $("dropzone");
["dragenter", "dragover"].forEach((ev) =>
  dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); })
);
["dragleave", "drop"].forEach((ev) =>
  dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); })
);
dz.addEventListener("drop", (e) => { if (e.dataTransfer?.files) addVideos(e.dataTransfer.files); });

/* ---------- 识别方式 ---------- */
document.querySelectorAll('input[name="anchor-mode"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    state.anchor = radio.value;
    // 播报文字是按事件类型算前后摇的，左右时长对它无意义
    $("span-row").classList.toggle("hidden", state.anchor === "broadcast");
  });
});

/* ---------- BGM ---------- */
document.querySelectorAll('input[name="bgm-mode"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    state.bgmMode = radio.value;
    $("bgm-audio-box").classList.toggle("active", state.bgmMode === "audio");
    $("bgm-video-box").classList.toggle("active", state.bgmMode === "video");
  });
});

document.querySelectorAll("[data-target]").forEach((btn) => {
  btn.addEventListener("click", () => $(btn.dataset.target).click());
});

$("bgm-audio").addEventListener("change", (e) => {
  state.audioFile = e.target.files[0] || null;
  $("bgm-audio-name").textContent = state.audioFile ? state.audioFile.name : "未选择";
});
$("bgm-video").addEventListener("change", (e) => {
  if (state.bgmVideoPreviewUrl) URL.revokeObjectURL(state.bgmVideoPreviewUrl);
  state.videoFile = e.target.files[0] || null;
  const card = $("bgm-video-card");
  card.classList.toggle("hidden", !state.videoFile);
  if (!state.videoFile) {
    $("bgm-video-preview").removeAttribute("src");
    $("bgm-video-preview").load();
    $("bgm-video-name").textContent = "未选择";
    state.bgmVideoPreviewUrl = "";
    return;
  }
  $("bgm-video-name").textContent = `${state.videoFile.name} · ${fmtSize(state.videoFile.size)}`;
  state.bgmVideoPreviewUrl = URL.createObjectURL(state.videoFile);
  $("bgm-video-preview").src = state.bgmVideoPreviewUrl;
  $("bgm-video-preview").load();
});
$("bgm-video-remove").addEventListener("click", () => {
  $("bgm-video").value = "";
  $("bgm-video").dispatchEvent(new Event("change"));
});

/* ---------- 提交 ---------- */
function setStatus(text) { $("status-text").textContent = text; }

function updateStartButton() {
  const ok = state.videos.length > 0 && !state.inFlight;
  $("start-btn").disabled = !ok;
}

$("start-btn").addEventListener("click", async () => {
  if (!state.videos.length || state.inFlight) return;

  const form = new FormData();
  state.videos.forEach((file) => form.append("videos", file));
  if (state.bgmMode === "audio" && state.audioFile) form.append("bgm_audio", state.audioFile);
  if (state.bgmMode === "video" && state.videoFile) form.append("bgm_video", state.videoFile);
  form.append("anchor", state.anchor);
  form.append("kill_pre", $("kill-pre").value || "3");
  form.append("kill_post", $("kill-post").value || "2");

  const fingerprint = JSON.stringify({
    videos: state.videos.map((file) => [file.name, file.size, file.lastModified]),
    bgm: state.bgmMode === "audio" && state.audioFile
      ? [state.audioFile.name, state.audioFile.size, state.audioFile.lastModified]
      : state.bgmMode === "video" && state.videoFile
        ? [state.videoFile.name, state.videoFile.size, state.videoFile.lastModified]
        : [],
    anchor: state.anchor,
    pre: $("kill-pre").value,
    post: $("kill-post").value,
  });
  if (!state.submissionKey || fingerprint !== state.submissionFingerprint) {
    state.submissionFingerprint = fingerprint;
    state.submissionKey = window.crypto?.randomUUID
      ? window.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  state.inFlight = true;
  updateStartButton();
  state.completedJob = null;
  state.editorClips = [];
  $("result-fine-edit").classList.add("hidden");
  $("step-error").classList.add("hidden");
  $("step-result").classList.add("hidden");
  $("upload-progress-wrap").classList.remove("hidden");
  $("upload-progress").value = 0;
  $("upload-progress-label").textContent = "";
  setStatus("准备上传…");
  try {
    const data = await uploadJob(form, state.submissionKey);
    state.jobId = data.id;
    $("upload-progress-wrap").classList.add("hidden");
    $("step-progress").classList.remove("hidden");
    setStatus("任务已提交");
    state.pollErrors = 0;
    state.pollDelay = 700;
    state.lastJobSignature = "";
    poll(0);
  } catch (err) {
    state.inFlight = false;
    updateStartButton();
    $("upload-progress-wrap").classList.add("hidden");
    showError(err.message || "提交失败");
    setStatus("");
  }
});

function uploadJob(form, submissionKey) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/jobs");
    xhr.setRequestHeader("Idempotency-Key", submissionKey);
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) {
        const percent = Math.floor((event.loaded / event.total) * 100);
        $("upload-progress").value = percent;
        $("upload-progress-label").textContent =
          `${fmtBytes(event.loaded)} / ${fmtBytes(event.total)} · ${percent}%`;
        setStatus("正在上传…");
      } else {
        $("upload-progress").removeAttribute("value");
        $("upload-progress-label").textContent = `已发送 ${fmtBytes(event.loaded)}`;
        setStatus("正在上传…");
      }
    });
    xhr.addEventListener("load", () => {
      let data;
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        reject(new Error("服务器返回了无法识别的响应"));
        return;
      }
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(new Error(data.detail || `提交失败（HTTP ${xhr.status}）`));
        return;
      }
      resolve(data);
    });
    xhr.addEventListener("error", () => reject(new Error(
      "上传连接中断；若服务端已收到请求，重试会复用提交标识以避免重复任务",
    )));
    xhr.addEventListener("abort", () => reject(new Error("上传已取消")));
    xhr.send(form);
  });
}

/* ---------- 轮询 ---------- */
const MAX_POLL_ERRORS = 5;
const MAX_POLL_DELAY = 5000;

function stopPolling() {
  clearTimeout(state.timer);
  state.timer = null;
}

function completeJob() {
  stopPolling();
  state.inFlight = false;
  state.submissionKey = "";
  state.submissionFingerprint = "";
  state.pollErrors = 0;
  $("poll-retry").classList.add("hidden");
  updateStartButton();
}

function poll(delay = state.pollDelay) {
  stopPolling();
  state.timer = setTimeout(async () => {
    try {
      const resp = await fetch(`/api/jobs/${state.jobId}`);
      if (resp.status === 404) {
        completeJob();
        showError("找不到这次任务记录。服务可能已重启，请重新选择素材提交。");
        return;
      }
      if (!resp.ok) throw new Error(`状态查询失败（HTTP ${resp.status}）`);
      const job = await resp.json();
      state.pollErrors = 0;
      $("poll-retry").classList.add("hidden");
      renderJob(job);
      if (job.status === "done") {
        finish(job);
      } else if (job.status === "failed") {
        completeJob();
        showError(job.error || "任务失败");
        setStatus("");
      } else {
        const signature = `${job.status}:${job.stage}:${job.progress}:${job.message}`;
        state.pollDelay = signature === state.lastJobSignature
          ? Math.min(Math.ceil(state.pollDelay * 1.5), MAX_POLL_DELAY)
          : 700;
        state.lastJobSignature = signature;
        poll(state.pollDelay);
      }
    } catch (err) {
      state.pollErrors += 1;
      if (state.pollErrors >= MAX_POLL_ERRORS) {
        setStatus("暂时无法连接任务状态；任务仍在服务器运行，可手动重试");
        $("poll-retry").classList.remove("hidden");
        return;
      }
      state.pollDelay = Math.min(state.pollDelay * 2, MAX_POLL_DELAY);
      setStatus(`状态查询失败，${(state.pollDelay / 1000).toFixed(1)} 秒后重试…`);
      poll(state.pollDelay);
    }
  }, delay);
}

$("poll-retry").addEventListener("click", () => {
  state.pollErrors = 0;
  state.pollDelay = 700;
  $("poll-retry").classList.add("hidden");
  setStatus("正在重新连接任务…");
  poll(0);
});

function renderJob(job) {
  $("progress-bar").style.width = `${job.progress}%`;
  $("stage-label").textContent = job.stage_label;
  $("progress-msg").textContent = job.message || "";

  const list = $("clip-list");
  list.textContent = "";
  (job.clips || []).forEach((clip) => {
    const li = document.createElement("li");
    const conf = clip.confidence >= 1 ? "" : ` · 置信度 ${clip.confidence.toFixed(2)}`;
    const info = document.createElement("span");
    const label = document.createElement("span");
    label.className = "label";
    label.textContent = clip.label;
    info.append(label, document.createTextNode(` · ${clip.video}`));
    const timestamp = document.createElement("span");
    timestamp.className = "ts";
    timestamp.textContent = `${fmtTime(clip.timestamp)}${conf}`;
    li.append(info, timestamp);
    list.appendChild(li);
  });
}

function hasEditableClips(job) {
  return job.status === "done" && job.has_output &&
    Array.isArray(job.sources) && job.sources.length > 0 &&
    Array.isArray(job.clips) &&
    job.clips.some((clip) =>
      Number(clip.output_end) > Number(clip.output_start) &&
      job.sources.some((source) => source.filename === clip.video) &&
      Number(clip.end) > Number(clip.start)
    );
}

function finish(job) {
  completeJob();
  state.completedJob = job;
  setStatus("完成");
  $("step-result").classList.remove("hidden");
  $("result-fine-edit").classList.toggle("hidden", !hasEditableClips(job));
  const src = `/api/jobs/${job.id}/video`;
  $("playback-status").textContent = "正在载入成片预览…";
  $("result-video").removeAttribute("src");
  $("result-video").src = src;
  $("result-video").load();
  $("open-link").href = src;
  $("download-link").href = `/api/jobs/${job.id}/download`;
  $("result-meta").textContent = `${job.clip_count} 个片段 · ${job.duration_sec.toFixed(1)} 秒 · ${job.anchor_label || ""}`;
  $("step-result").scrollIntoView({ behavior: "smooth", block: "start" });
}

const resultVideo = $("result-video");
resultVideo.addEventListener("loadedmetadata", () => {
  $("playback-status").textContent = `视频信息已读取 · ${fmtTime(resultVideo.duration)}`;
});
resultVideo.addEventListener("canplay", () => {
  $("playback-status").textContent = "预览已就绪";
});
resultVideo.addEventListener("error", () => {
  const error = resultVideo.error;
  const reason = error?.code === 4
    ? "浏览器不支持此视频编码"
    : error?.code === 3 ? "视频解码失败" : "视频载入失败";
  $("playback-status").textContent = `${reason}；可尝试下载成片后用本机播放器打开`;
});

function showError(message) {
  $("step-error").classList.remove("hidden");
  $("error-text").textContent = message;
  $("error-hint").textContent = state.anchor === "kills"
    ? "个人击杀计数模式只读取右上角小剑旁的个人数值变化，不读取顶部双方比分；上方错误详情会说明 OCR 是否读到数字。"
    : "击杀播报模式读取画面中的播报文字；上方错误详情显示本次任务的实际失败原因。";
  $("step-progress").classList.add("hidden");
}

/* ---------- Prototype entry and interactions ---------- */
let toastTimer = null;

function showDemoToast(message) {
  const toast = $("demo-toast");
  toast.textContent = message;
  toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.add("hidden"), 3200);
}

function selectWorkspaceView(viewId) {
  const validViews = new Set(["auto-view", "library-view"]);
  const nextView = validViews.has(viewId) ? viewId : "auto-view";
  document.querySelectorAll(".workspace-view").forEach((view) => {
    view.classList.toggle("hidden", view.id !== nextView);
  });
  document.querySelectorAll(".workspace-tab").forEach((tab) => {
    const active = tab.dataset.view === nextView;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-current", active ? "page" : "false");
  });
  document.body.classList.toggle("prototype-mode", nextView !== "auto-view");
  document.body.classList.remove("editing-mode");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

document.querySelectorAll("[data-view]").forEach((button) => {
  button.addEventListener("click", () => selectWorkspaceView(button.dataset.view));
});

const loginDialog = $("login-dialog");
$("login-open").addEventListener("click", () => loginDialog.showModal());
document.querySelectorAll("[data-oauth-provider]").forEach((button) => {
  button.addEventListener("click", () => {
    $("login-status").textContent =
      `${button.dataset.oauthProvider} OAuth 尚未接入；当前仍为未登录演示。`;
  });
});

document.querySelectorAll("[data-demo-toast]").forEach((button) => {
  button.addEventListener("click", () => showDemoToast(button.dataset.demoToast));
});

$("library-search").addEventListener("input", (event) => {
  const query = event.target.value.trim().toLocaleLowerCase();
  let visibleCount = 0;
  document.querySelectorAll(".project-card").forEach((card) => {
    const matches = card.dataset.search.toLocaleLowerCase().includes(query);
    card.classList.toggle("hidden", !matches);
    if (matches) visibleCount += 1;
  });
  $("library-empty").classList.toggle("hidden", visibleCount > 0);
});
$("library-refresh").addEventListener("click", () => {
  $("library-search").value = "";
  $("library-search").dispatchEvent(new Event("input"));
  showDemoToast("已重置本页示例列表；未请求或保存任何服务端数据。");
});
const editorVideo = $("editor-video");
const roughcutVideo = $("roughcut-video");
function sourceForEditorClip(clip) {
  return state.editorSources.find((source) => source.id === clip?.sourceId) || null;
}

function seekEditorVideo(seconds) {
  state.editorPendingSeek = seconds;
  if (editorVideo.readyState < 1 || !Number.isFinite(editorVideo.duration)) return;
  editorVideo.currentTime = Math.max(0, Math.min(seconds, editorVideo.duration));
  state.editorPendingSeek = null;
}

function setEditorVideoSource(url, time) {
  if (editorVideo.dataset.mediaUrl !== url) {
    editorVideo.dataset.mediaUrl = url;
    editorVideo.src = url;
    editorVideo.load();
  }
  seekEditorVideo(time);
}

function loadSelectedSourcePreview() {
  const clip = activeEditorClip();
  const source = sourceForEditorClip(clip) ||
    state.editorSources.find((item) => item.id === state.selectedEditorSourceId);
  if (!source) return;
  const time = clip ? clip.inPoint + Number($("editor-playhead").value || 0) : 0;
  showEditorTime(time);
  setEditorVideoSource(source.videoUrl, time);
}

function renderRoughcutOutput(job) {
  const url = `/api/jobs/${job.id}/video`;
  if (roughcutVideo.dataset.mediaUrl !== url) {
    roughcutVideo.dataset.mediaUrl = url;
    roughcutVideo.src = url;
    roughcutVideo.load();
  }
  $("roughcut-output-meta").textContent =
    `${fmtTime(job.duration_sec)} · ${job.clip_count} 个片段 · 自动粗剪原始结果`;
  const list = $("roughcut-clip-list");
  list.textContent = "";
  job.clips.forEach((clip, index) => {
    const source = job.sources.find((item) => item.filename === clip.video);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "roughcut-clip-button";
    const title = document.createElement("strong");
    title.textContent = `${index + 1}. ${clip.label || "高光片段"}`;
    const detail = document.createElement("span");
    detail.textContent =
      `${source?.filename || clip.video} · 原片 ${fmtTime(clip.start)}–${fmtTime(clip.end)} · 成片 ${fmtTime(clip.output_start)}–${fmtTime(clip.output_end)}`;
    button.append(title, detail);
    button.addEventListener("click", () => {
      const seek = () => {
        roughcutVideo.currentTime = Math.min(
          Number(clip.output_start),
          Number.isFinite(roughcutVideo.duration) ? roughcutVideo.duration : Number(clip.output_start),
        );
      };
      if (roughcutVideo.readyState >= 1) seek();
      else roughcutVideo.addEventListener("loadedmetadata", seek, { once: true });
    });
    list.appendChild(button);
  });
}

function showEditorWorkspace(workspace) {
  const original = workspace === "original";
  if (original) roughcutVideo.pause();
  else editorVideo.pause();
  $("editor-title").textContent = original ? "原片编辑" : "本次粗剪成片";
  $("editor-source").textContent = original
    ? `基于原始素材 · ${state.editorClips.length} 个草稿片段`
    : "自动粗剪输出 · 只读对照，不含本页编辑";
  $("original-editor-view").classList.toggle("hidden", !original);
  $("roughcut-output-view").classList.toggle("hidden", original);
  $("editor-tab-original").classList.toggle("selected", original);
  $("editor-tab-original").setAttribute("aria-pressed", String(original));
  $("editor-tab-roughcut").classList.toggle("selected", !original);
  $("editor-tab-roughcut").setAttribute("aria-pressed", String(!original));
  if (original) {
    $("editor-preview-error").classList.add("hidden");
    loadSelectedSourcePreview();
  } else {
    $("roughcut-preview-error").classList.add("hidden");
  }
}

const editorToolTitles = {
  trim: "裁切", split: "分割", order: "片段顺序", speed: "速度",
  filter: "滤镜", transition: "转场",
};

function activeEditorClip() {
  return state.editorClips.find((clip) => clip.id === state.selectedEditorClipId) || null;
}

function clipLength(clip) {
  return Math.max(0, clip.outPoint - clip.inPoint);
}

function showEditorTime(seconds) {
  $("editor-time-label").textContent =
    `${fmtTime(seconds)}.${Math.floor(seconds % 1 * 10)}`;
}

function enterFineEditor() {
  const job = state.completedJob;
  if (!job || !hasEditableClips(job)) return;

  state.editorSources = job.sources.map((source) => ({
    id: String(source.id),
    filename: source.filename,
    duration: Number(source.duration_sec),
    videoUrl: `/api/jobs/${job.id}/sources/${encodeURIComponent(source.id)}/video`,
  }));
  const sourceForFilename = new Map(
    state.editorSources.map((source) => [source.filename, source]),
  );
  state.editorClips = job.clips
    .map((clip, index) => {
      const source = sourceForFilename.get(clip.video);
      const sourceStart = Number(clip.start);
      const sourceEnd = Number(clip.end);
      if (!source || !Number.isFinite(source.duration) || source.duration <= 0 ||
          !Number.isFinite(sourceStart) || !Number.isFinite(sourceEnd)) return null;
      const inPoint = Math.max(0, Math.min(sourceStart, source.duration));
      const outPoint = Math.max(inPoint, Math.min(sourceEnd, source.duration));
      if (outPoint <= inPoint) return null;
      return {
        id: clip.clip_id || `clip-${index + 1}`,
        label: clip.label || `高光片段 ${index + 1}`,
        video: source.filename,
        sourceId: source.id,
        sourceUrl: source.videoUrl,
        sourceDuration: source.duration,
        inPoint,
        outPoint,
        speed: 1,
        filter: "原片",
        transition: "无",
      };
    })
    .filter(Boolean);
  if (state.editorClips.length === 0) {
    showDemoToast("此任务没有可映射的原素材时间段，暂时无法进入精剪。");
    return;
  }

  state.selectedEditorClipId = state.editorClips[0].id;
  state.selectedEditorSourceId = state.editorClips[0].sourceId;
  const sourceSelect = $("editor-source-select");
  sourceSelect.textContent = "";
  state.editorSources.forEach((source) => {
    const option = document.createElement("option");
    option.value = source.id;
    option.textContent = `${source.filename} · ${fmtTime(source.duration)}`;
    sourceSelect.appendChild(option);
  });
  sourceSelect.value = state.selectedEditorSourceId;
  $("editor-preview-error").classList.add("hidden");
  $("editor-source").textContent =
    `原始素材 · 已映射 ${state.editorClips.length} 个粗剪片段 · 编辑改动未保存`;
  document.querySelectorAll(".workspace-view").forEach((view) => {
    view.classList.toggle("hidden", view.id !== "editor-view");
  });
  document.body.classList.add("editing-mode");
  renderFineEditor();
  renderRoughcutOutput(job);
  showEditorWorkspace("original");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function leaveFineEditor() {
  document.body.classList.remove("editing-mode");
  $("auto-view").classList.remove("hidden");
  $("library-view").classList.add("hidden");
  $("editor-view").classList.add("hidden");
  window.scrollTo({ top: $("step-result").offsetTop, behavior: "smooth" });
}

function renderFineEditor() {
  const track = $("fine-track");
  track.textContent = "";
  const total = state.editorClips.reduce((sum, clip) => sum + clipLength(clip), 0);
  state.editorClips.forEach((clip, index) => {
    const segment = document.createElement("button");
    segment.type = "button";
    segment.className = `fine-segment${clip.id === state.selectedEditorClipId ? " selected" : ""}`;
    segment.style.flexGrow = String(Math.max(0.7, clipLength(clip)));
    segment.setAttribute("aria-pressed", String(clip.id === state.selectedEditorClipId));
    const title = document.createElement("strong");
    title.textContent = `${index + 1}. ${clip.label}`;
    const detail = document.createElement("span");
    detail.textContent =
      `${clipLength(clip).toFixed(1)} 秒 · 原片 ${fmtTime(clip.inPoint)}–${fmtTime(clip.outPoint)}`;
    segment.append(title, detail);
    segment.addEventListener("click", () => {
      state.selectedEditorClipId = clip.id;
      state.selectedEditorSourceId = clip.sourceId;
      $("editor-source-select").value = clip.sourceId;
      $("editor-playhead").value = "0";
      updateFineControls();
      renderFineTimeline();
      loadSelectedSourcePreview();
    });
    track.appendChild(segment);
  });
  $("fine-empty").classList.toggle("hidden", state.editorClips.length > 0);
  $("fine-clip-count").textContent = `${state.editorClips.length} 个片段`;
  $("fine-total-time").textContent = fmtTime(total);
  $("fine-track").classList.toggle("hidden", state.editorClips.length === 0);
  renderFineTimeline();
  updateFineControls();
}

function renderFineTimeline() {
  const total = state.editorClips.reduce((sum, clip) => sum + clipLength(clip), 0);
  $("fine-clip-count").textContent = `${state.editorClips.length} 个片段`;
  $("fine-total-time").textContent = fmtTime(total);
  [...$("fine-track").children].forEach((element, index) => {
    const clip = state.editorClips[index];
    if (!clip) return;
    element.classList.toggle("selected", clip.id === state.selectedEditorClipId);
    element.setAttribute("aria-pressed", String(clip.id === state.selectedEditorClipId));
    element.style.flexGrow = String(Math.max(0.7, clipLength(clip)));
    const title = element.querySelector("strong");
    if (title) title.textContent = `${index + 1}. ${clip.label}`;
    const detail = element.querySelector("span");
    if (detail) {
      detail.textContent =
        `${clipLength(clip).toFixed(1)} 秒 · 原片 ${fmtTime(clip.inPoint)}–${fmtTime(clip.outPoint)}`;
    }
  });
  const index = state.editorClips.findIndex((clip) => clip.id === state.selectedEditorClipId);
  $("clip-left").disabled = index <= 0;
  $("clip-right").disabled = index < 0 || index >= state.editorClips.length - 1;
  $("clip-delete").disabled = index < 0;
  updateTrimVisual();
}

function updateTrimVisual() {
  const clip = activeEditorClip();
  const trimControl = $("fine-trim-control");
  const inHandle = $("trim-in-handle");
  const outHandle = $("trim-out-handle");
  if (!clip) {
    trimControl.classList.add("hidden");
    $("trim-clip-name").textContent = "选择一个片段";
    inHandle.disabled = true;
    outHandle.disabled = true;
    $("trim-in").disabled = true;
    $("trim-out").disabled = true;
    return;
  }
  trimControl.classList.remove("hidden");
  trimControl.classList.remove("disabled");
  inHandle.disabled = false;
  outHandle.disabled = false;
  $("trim-clip-name").textContent = clip.label;
  const duration = Math.max(0.1, clip.sourceDuration);
  const startPercent = Math.min(100, clip.inPoint / duration * 100);
  const endPercent = Math.min(100, clip.outPoint / duration * 100);
  const playhead = Math.min(clip.outPoint, clip.inPoint + Number($("editor-playhead").value || 0));
  $("trim-selection").style.left = `${startPercent}%`;
  $("trim-selection").style.width = `${Math.max(0, endPercent - startPercent)}%`;
  inHandle.style.left = `${startPercent}%`;
  outHandle.style.left = `${endPercent}%`;
  $("trim-playhead-marker").style.left = `${Math.min(100, playhead / duration * 100)}%`;
  $("trim-in-time").textContent = `入点 ${fmtTime(clip.inPoint)}.${Math.floor(clip.inPoint % 1 * 10)}`;
  $("trim-out-time").textContent = `出点 ${fmtTime(clip.outPoint)}.${Math.floor(clip.outPoint % 1 * 10)}`;
  $("trim-source-duration").textContent =
    `${fmtTime(duration)}.${Math.floor(duration % 1 * 10)}`;
  $("trim-in").disabled = false;
  $("trim-out").disabled = false;
  $("trim-in").max = Math.max(0, clip.outPoint - 0.1);
  $("trim-out").min = clip.inPoint + 0.1;
  $("trim-out").max = duration;
  $("trim-in-handle").setAttribute("aria-valuemax", String(clip.outPoint - 0.1));
  $("trim-in-handle").setAttribute("aria-valuenow", String(clip.inPoint));
  $("trim-out-handle").setAttribute("aria-valuemin", String(clip.inPoint + 0.1));
  $("trim-out-handle").setAttribute("aria-valuemax", String(duration));
  $("trim-out-handle").setAttribute("aria-valuenow", String(clip.outPoint));
}

function setTrimBoundary(handle, requestedValue) {
  const clip = activeEditorClip();
  if (!clip) return;
  const step = 0.1;
  const roundedValue = Math.round(Number(requestedValue) / step) * step;
  if (!Number.isFinite(roundedValue)) return;
  if (handle === "in") {
    clip.inPoint = Math.max(0, Math.min(roundedValue, clip.outPoint - step));
  } else {
    clip.outPoint = Math.min(
      clip.sourceDuration,
      Math.max(roundedValue, clip.inPoint + step),
    );
  }
  $("trim-in").value = clip.inPoint;
  $("trim-out").value = clip.outPoint;
  $("trim-in-label").textContent = `${clip.inPoint.toFixed(1)} 秒`;
  $("trim-out-label").textContent = `${clip.outPoint.toFixed(1)} 秒`;
  $("editor-playhead").max = clipLength(clip);
  $("editor-playhead").value = Math.min(
    Number($("editor-playhead").value || 0),
    clipLength(clip),
  );
  setEditorStatus("裁切范围已更新到本页草稿；尚未保存或重新渲染。");
  renderFineTimeline();
  updateFineControls();
  loadSelectedSourcePreview();
}

function updateFineControls() {
  const clip = activeEditorClip();
  document.querySelectorAll(".fine-tool-pane").forEach((pane) => {
    pane.classList.toggle("hidden", pane.dataset.pane !== state.editorTool);
  });
  $("fine-tool-title").textContent = editorToolTitles[state.editorTool];
  if (!clip) {
    ["trim-in", "trim-out", "editor-playhead", "split-current"].forEach((id) => {
      $(id).disabled = true;
    });
    updateTrimVisual();
    return;
  }
  $("split-current").disabled = false;
  $("trim-in").min = 0;
  $("trim-in").max = Math.max(0, clip.outPoint - 0.1);
  $("trim-in").value = clip.inPoint;
  $("trim-out").min = clip.inPoint + 0.1;
  $("trim-out").max = clip.sourceDuration;
  $("trim-out").value = clip.outPoint;
  $("trim-in-label").textContent = `${clip.inPoint.toFixed(1)} 秒`;
  $("trim-out-label").textContent = `${clip.outPoint.toFixed(1)} 秒`;
  $("editor-playhead").disabled = false;
  $("editor-playhead").max = clipLength(clip);
  $("editor-playhead").value = Math.min(
    Number($("editor-playhead").value || 0),
    clipLength(clip),
  );
  $("split-current").disabled =
    Number($("editor-playhead").value) <= 0.1 ||
    Number($("editor-playhead").value) >= clipLength(clip) - 0.1;
  document.querySelectorAll("[data-fine-speed]").forEach((button) => {
    button.classList.toggle("selected", Number(button.dataset.fineSpeed) === clip.speed);
  });
  document.querySelectorAll("[data-fine-filter]").forEach((button) => {
    button.classList.toggle("selected", button.dataset.fineFilter === clip.filter);
  });
  document.querySelectorAll("[data-fine-transition]").forEach((button) => {
    button.classList.toggle("selected", button.dataset.fineTransition === clip.transition);
  });
  updateTrimVisual();
}

function setEditorStatus(message) {
  $("editor-status").textContent = message;
}

$("open-fine-editor").addEventListener("click", enterFineEditor);
$("editor-back").addEventListener("click", leaveFineEditor);
$("editor-done").addEventListener("click", leaveFineEditor);
$("editor-tab-original").addEventListener("click", () => showEditorWorkspace("original"));
$("editor-tab-roughcut").addEventListener("click", () => showEditorWorkspace("roughcut"));
$("editor-source-select").addEventListener("change", (event) => {
  state.selectedEditorSourceId = event.target.value;
});
$("add-source-clip").addEventListener("click", () => {
  const source = state.editorSources.find(
    (item) => item.id === state.selectedEditorSourceId,
  );
  if (!source || !Number.isFinite(source.duration) || source.duration <= 0) {
    showDemoToast("无法读取所选原片时长，暂时不能加入编辑草稿。");
    return;
  }
  const clip = {
    id: `source-${source.id}-${Date.now()}`,
    label: `${source.filename} · 原片`,
    video: source.filename,
    sourceId: source.id,
    sourceUrl: source.videoUrl,
    sourceDuration: source.duration,
    inPoint: 0,
    outPoint: source.duration,
    speed: 1,
    filter: "原片",
    transition: "无",
  };
  state.editorClips.push(clip);
  state.selectedEditorClipId = clip.id;
  $("editor-playhead").value = "0";
  setEditorStatus("已把原始素材加入成片草稿；请用裁切把手选取需要的时段。改动尚未保存或渲染。");
  renderFineEditor();
  showEditorWorkspace("original");
});
$("editor-play-toggle").addEventListener("click", () => {
  if (editorVideo.paused) editorVideo.play().catch(() => {
    $("editor-preview-error").textContent = "预览暂时无法播放，请检查视频解码支持。";
    $("editor-preview-error").classList.remove("hidden");
  });
  else editorVideo.pause();
});
editorVideo.addEventListener("error", () => {
  $("editor-preview-error").textContent =
    "原始素材暂时无法在浏览器预览；请确认本机任务上传文件仍可用。";
  $("editor-preview-error").classList.remove("hidden");
});
roughcutVideo.addEventListener("error", () => {
  $("roughcut-preview-error").textContent =
    "本次粗剪成片暂时无法在浏览器预览；可返回结果页下载后用本机播放器打开。";
  $("roughcut-preview-error").classList.remove("hidden");
});
editorVideo.addEventListener("loadedmetadata", () => {
  if (state.editorPendingSeek === null) return;
  const seconds = state.editorPendingSeek;
  if (Number.isFinite(editorVideo.duration)) {
    editorVideo.currentTime = Math.max(0, Math.min(seconds, editorVideo.duration));
    state.editorPendingSeek = null;
  }
});
editorVideo.addEventListener("timeupdate", () => {
  const clip = activeEditorClip();
  if (!clip) return;
  const localTime = editorVideo.currentTime - clip.inPoint;
  if (localTime >= 0 && localTime <= clipLength(clip)) {
    $("editor-playhead").value = localTime;
    showEditorTime(editorVideo.currentTime);
    updateTrimVisual();
  } else if (editorVideo.currentTime > clip.outPoint) {
    editorVideo.pause();
    editorVideo.currentTime = clip.outPoint;
  }
});
$("editor-playhead").addEventListener("input", (event) => {
  const clip = activeEditorClip();
  if (!clip) return;
  const localTime = Number(event.target.value);
  editorVideo.currentTime = clip.inPoint + localTime;
  showEditorTime(editorVideo.currentTime);
  $("split-current").disabled =
    localTime <= 0.1 || localTime >= clipLength(clip) - 0.1;
  updateTrimVisual();
});
$("trim-in").addEventListener("input", (event) => setTrimBoundary("in", event.target.value));
$("trim-out").addEventListener("input", (event) => setTrimBoundary("out", event.target.value));

let activeTrimHandle = null;
let activeTrimPointerId = null;
const trimTrack = $("trim-track");
function setPlayheadAtTrimPosition(clientX) {
  const clip = activeEditorClip();
  if (!clip) return;
  const rect = trimTrack.getBoundingClientRect();
  if (!rect.width) return;
  const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
  const clipTime = ratio * clip.sourceDuration;
  const playhead = Math.max(
    0,
    Math.min(clipLength(clip), clipTime - clip.inPoint),
  );
  $("editor-playhead").value = playhead;
  $("editor-playhead").dispatchEvent(new Event("input", { bubbles: true }));
}

window.addEventListener("pointermove", (event) => {
  if (!activeTrimHandle || event.pointerId !== activeTrimPointerId) return;
  const clip = activeEditorClip();
  const rect = trimTrack.getBoundingClientRect();
  if (!clip || !rect.width) return;
  const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
  setTrimBoundary(activeTrimHandle, ratio * clip.sourceDuration);
});
function endTrimDrag(event) {
  if (event.pointerId !== activeTrimPointerId) return;
  activeTrimHandle = null;
  activeTrimPointerId = null;
}
window.addEventListener("pointerup", endTrimDrag);
window.addEventListener("pointercancel", endTrimDrag);

for (const [handle, element] of [
  ["in", $("trim-in-handle")],
  ["out", $("trim-out-handle")],
]) {
  element.addEventListener("pointerdown", (event) => {
    if (element.disabled) return;
    event.preventDefault();
    activeTrimHandle = handle;
    activeTrimPointerId = event.pointerId;
  });
  element.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const clip = activeEditorClip();
    if (!clip) return;
    const current = handle === "in" ? clip.inPoint : clip.outPoint;
    const step = event.shiftKey ? 1 : 0.1;
    const direction = event.key === "ArrowRight" ? 1 : -1;
    setTrimBoundary(handle, current + direction * step);
  });
}
trimTrack.addEventListener("click", (event) => {
  if (event.target.closest(".fine-trim-handle")) return;
  setPlayheadAtTrimPosition(event.clientX);
});
$("split-current").addEventListener("click", () => {
  const clip = activeEditorClip();
  if (!clip) return;
  const splitAt = clip.inPoint + Number($("editor-playhead").value);
  if (splitAt <= clip.inPoint + 0.1 || splitAt >= clip.outPoint - 0.1) {
    showDemoToast("请把播放头移到当前片段内部后再分割。");
    return;
  }
  const index = state.editorClips.indexOf(clip);
  const right = {
    ...clip,
    id: `${clip.id}-split-${Date.now()}`,
    label: `${clip.label} · 后段`,
    inPoint: splitAt,
  };
  clip.outPoint = splitAt;
  state.editorClips.splice(index + 1, 0, right);
  state.selectedEditorClipId = right.id;
  $("editor-playhead").value = "0";
  setEditorStatus("已在播放头处分割本次粗剪片段；改动仅暂存于页面。");
  renderFineEditor();
  loadSelectedSourcePreview();
});
function moveEditorClip(offset) {
  const index = state.editorClips.findIndex((clip) => clip.id === state.selectedEditorClipId);
  const target = index + offset;
  if (index < 0 || target < 0 || target >= state.editorClips.length) return;
  [state.editorClips[index], state.editorClips[target]] =
    [state.editorClips[target], state.editorClips[index]];
  setEditorStatus("片段顺序已更新；改动仅暂存于页面。");
  renderFineTimeline();
}
$("clip-left").addEventListener("click", () => moveEditorClip(-1));
$("clip-right").addEventListener("click", () => moveEditorClip(1));
$("clip-delete").addEventListener("click", () => {
  const index = state.editorClips.findIndex((clip) => clip.id === state.selectedEditorClipId);
  if (index < 0) return;
  state.editorClips.splice(index, 1);
  const next = state.editorClips[Math.min(index, state.editorClips.length - 1)];
  state.selectedEditorClipId = next?.id || null;
  if (next) {
    state.selectedEditorSourceId = next.sourceId;
    $("editor-source-select").value = next.sourceId;
  }
  setEditorStatus("片段已从本页编辑草稿移除；本次粗剪原结果保持不变。");
  renderFineEditor();
  showEditorWorkspace("original");
});
document.querySelectorAll("[data-fine-tool]").forEach((button) => {
  button.addEventListener("click", () => {
    state.editorTool = button.dataset.fineTool;
    document.querySelectorAll("[data-fine-tool]").forEach((item) => {
      item.classList.toggle("active", item === button);
    });
    updateFineControls();
  });
});
document.querySelectorAll("[data-fine-speed]").forEach((button) => {
  button.addEventListener("click", () => {
    const clip = activeEditorClip();
    if (!clip) return;
    clip.speed = Number(button.dataset.fineSpeed);
    setEditorStatus(`速度已设为 ${clip.speed}×；仅暂存于页面，预览未改变。`);
    renderFineTimeline();
    updateFineControls();
  });
});
document.querySelectorAll("[data-fine-filter]").forEach((button) => {
  button.addEventListener("click", () => {
    const clip = activeEditorClip();
    if (!clip) return;
    clip.filter = button.dataset.fineFilter;
    setEditorStatus(`已选择${clip.filter}滤镜；仅暂存于页面，尚未应用到预览或导出。`);
    updateFineControls();
  });
});
document.querySelectorAll("[data-fine-transition]").forEach((button) => {
  button.addEventListener("click", () => {
    const clip = activeEditorClip();
    if (!clip) return;
    clip.transition = button.dataset.fineTransition;
    setEditorStatus(`转场已设为${clip.transition}；仅暂存于页面，尚未应用到预览或导出。`);
    updateFineControls();
  });
});

/* 初始化 */
renderVideoList();

/* 支持 ?job=xxx 直接打开某次结果（可分享链接，也方便刷新后恢复） */
const presetJob = new URLSearchParams(location.search).get("job");
if (presetJob) {
  state.jobId = presetJob;
  state.inFlight = true;
  updateStartButton();
  $("step-progress").classList.remove("hidden");
  poll(0);
}
