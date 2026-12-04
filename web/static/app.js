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
