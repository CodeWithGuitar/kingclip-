/* KingClip Demo 前端：无构建链，改完刷新即可 */

const $ = (id) => document.getElementById(id);

const state = {
  videos: [],
  bgmMode: "none",
  audioFile: null,
  videoFile: null,
  jobId: null,
  timer: null,
  anchor: "kills",
  inFlight: false,
  pollDelay: 700,
  pollErrors: 0,
  lastJobSignature: "",
  submissionKey: "",
  submissionFingerprint: "",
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
  state.videoFile = e.target.files[0] || null;
  $("bgm-video-name").textContent = state.videoFile ? state.videoFile.name : "未选择";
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

function finish(job) {
  completeJob();
  setStatus("完成");
  $("step-result").classList.remove("hidden");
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

/* ---------- SaaS frontend prototype (all state is local and temporary) ---------- */
const demoClips = [
  { id: "sample-1", name: "示例片段 A", source: "示例视频 01", sourceDuration: 12, inPoint: 0, outPoint: 12, speed: 1, filter: "原片", transition: "无" },
  { id: "sample-2", name: "示例片段 B", source: "示例视频 02", sourceDuration: 8.6, inPoint: 0, outPoint: 8.6, speed: 1, filter: "原片", transition: "无" },
  { id: "sample-3", name: "示例片段 C", source: "示例视频 03", sourceDuration: 6.4, inPoint: 0, outPoint: 6.4, speed: 1, filter: "原片", transition: "无" },
];
let selectedDemoClipId = demoClips[0].id;
let toastTimer = null;

function selectedDemoClip() {
  return demoClips.find((clip) => clip.id === selectedDemoClipId) || demoClips[0];
}

function showDemoToast(message) {
  const toast = $("demo-toast");
  toast.textContent = message;
  toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.add("hidden"), 3200);
}

function selectWorkspaceView(viewId) {
  const validViews = new Set(["auto-view", "library-view", "editor-view"]);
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
  if (nextView === "editor-view") renderDemoEditor();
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
document.querySelectorAll("[data-open-editor]").forEach((button) => {
  button.addEventListener("click", () => selectWorkspaceView("editor-view"));
});

function renderDemoEditor() {
  const track = $("timeline-track");
  track.textContent = "";
  demoClips.forEach((clip, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `timeline-clip${clip.id === selectedDemoClipId ? " selected" : ""}`;
    button.style.flexGrow = String(Math.max(0.7, clip.outPoint - clip.inPoint));
    button.setAttribute("aria-pressed", String(clip.id === selectedDemoClipId));
    const name = document.createElement("strong");
    name.textContent = clip.name;
    const detail = document.createElement("span");
    detail.textContent = `${(clip.outPoint - clip.inPoint).toFixed(1)} 秒 · ${clip.speed}×`;
    button.append(name, detail);
    button.addEventListener("click", () => {
      selectedDemoClipId = clip.id;
      $("playhead").value = "0";
      renderDemoEditor();
    });
    track.appendChild(button);
  });
  $("clip-count").textContent = `${demoClips.length} 个示例片段`;
  updateSelectedDemoClip();
}

function updateSelectedDemoClip() {
  const clip = selectedDemoClip();
  const duration = Math.max(0, clip.outPoint - clip.inPoint);
  $("selected-clip-name").textContent = `${clip.name} · ${clip.filter} · ${clip.transition}`;
  $("trim-start").value = clip.inPoint.toFixed(1);
  $("trim-start").max = clip.sourceDuration;
  $("trim-end").value = clip.outPoint.toFixed(1);
  $("trim-end").max = clip.sourceDuration;
  $("playhead").max = duration.toFixed(1);
  $("playhead").value = Math.min(Number($("playhead").value), duration).toFixed(1);
  $("playhead-label").textContent = `00:${Number($("playhead").value).toFixed(1).padStart(4, "0")}`;
  $("player-time").textContent =
    `${$("playhead-label").textContent} / 00:${duration.toFixed(1).padStart(4, "0")}`;
  $("player-screen").dataset.filter = clip.filter;
  document.querySelectorAll("[data-speed]").forEach((button) => {
    button.classList.toggle("selected", Number(button.dataset.speed) === clip.speed);
  });
  document.querySelectorAll("[data-filter]").forEach((button) => {
    button.classList.toggle("selected", button.dataset.filter === clip.filter);
  });
  document.querySelectorAll("[data-transition]").forEach((button) => {
    button.classList.toggle("selected", button.dataset.transition === clip.transition);
  });
  const index = demoClips.indexOf(clip);
  $("move-clip-up").disabled = index === 0;
  $("move-clip-down").disabled = index === demoClips.length - 1;
  renderDemoTimelineOnly();
}

function renderDemoTimelineOnly() {
  document.querySelectorAll(".timeline-clip").forEach((button, index) => {
    const clip = demoClips[index];
    if (!clip) return;
    button.classList.toggle("selected", clip.id === selectedDemoClipId);
    button.setAttribute("aria-pressed", String(clip.id === selectedDemoClipId));
    button.style.flexGrow = String(Math.max(0.7, clip.outPoint - clip.inPoint));
    const detail = button.querySelector("span");
    if (detail) detail.textContent = `${(clip.outPoint - clip.inPoint).toFixed(1)} 秒 · ${clip.speed}×`;
  });
  $("clip-count").textContent = `${demoClips.length} 个示例片段`;
}

$("playhead").addEventListener("input", (event) => {
  const seconds = Number(event.target.value);
  $("playhead-label").textContent = `00:${seconds.toFixed(1).padStart(4, "0")}`;
  $("player-time").textContent =
    `${$("playhead-label").textContent} / 00:${Number(event.target.max).toFixed(1).padStart(4, "0")}`;
});

$("play-toggle").addEventListener("click", () => {
  showDemoToast("这是静态示例画面，实际视频播放待素材与编辑服务接入。");
});

$("apply-trim").addEventListener("click", () => {
  const clip = selectedDemoClip();
  const start = Number($("trim-start").value);
  const end = Number($("trim-end").value);
  if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 ||
      end > clip.sourceDuration || end - start < 0.1) {
    showDemoToast(`请输入有效裁切范围：0–${clip.sourceDuration.toFixed(1)} 秒，且片段至少 0.1 秒。`);
    return;
  }
  clip.inPoint = start;
  clip.outPoint = end;
  $("playhead").value = "0";
  $("editor-status").textContent = "裁切范围已应用到本页示例状态；尚未保存。";
  updateSelectedDemoClip();
});

$("split-clip").addEventListener("click", () => {
  const index = demoClips.findIndex((clip) => clip.id === selectedDemoClipId);
  const clip = demoClips[index];
  const splitAt = clip.inPoint + Number($("playhead").value);
  if (splitAt <= clip.inPoint + 0.1 || splitAt >= clip.outPoint - 0.1) {
    showDemoToast("请先把播放头移到片段内部，再执行分割。");
    return;
  }
  const rightClip = {
    ...clip,
    id: `sample-${Date.now()}-${demoClips.length}`,
    name: `${clip.name}（后半）`,
    inPoint: splitAt,
  };
  clip.outPoint = splitAt;
  demoClips.splice(index + 1, 0, rightClip);
  selectedDemoClipId = rightClip.id;
  $("playhead").value = "0";
  $("editor-status").textContent = "已在播放头处分割示例片段；尚未保存。";
  renderDemoEditor();
});

function moveSelectedClip(offset) {
  const index = demoClips.findIndex((clip) => clip.id === selectedDemoClipId);
  const target = index + offset;
  if (target < 0 || target >= demoClips.length) return;
  [demoClips[index], demoClips[target]] = [demoClips[target], demoClips[index]];
  renderDemoEditor();
}
$("move-clip-up").addEventListener("click", () => moveSelectedClip(-1));
$("move-clip-down").addEventListener("click", () => moveSelectedClip(1));

document.querySelectorAll("[data-speed]").forEach((button) => {
  button.addEventListener("click", () => {
    selectedDemoClip().speed = Number(button.dataset.speed);
    $("editor-status").textContent = `速度已设为 ${button.dataset.speed}×（示例状态，未保存）。`;
    updateSelectedDemoClip();
  });
});
document.querySelectorAll("[data-filter]").forEach((button) => {
  button.addEventListener("click", () => {
    selectedDemoClip().filter = button.dataset.filter;
    $("editor-status").textContent = `已应用${button.dataset.filter}滤镜预览（示例状态，未保存）。`;
    updateSelectedDemoClip();
  });
});
document.querySelectorAll("[data-transition]").forEach((button) => {
  button.addEventListener("click", () => {
    selectedDemoClip().transition = button.dataset.transition;
    $("editor-status").textContent = `转场已设为${button.dataset.transition}（示例状态，未保存）。`;
    updateSelectedDemoClip();
  });
});

renderDemoEditor();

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
