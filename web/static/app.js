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
};

/* ---------- 工具 ---------- */
const fmtSize = (bytes) => {
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(0) + " KB";
  return (bytes / 1024 / 1024).toFixed(1) + " MB";
};
const fmtTime = (sec) => {
  const s = Math.max(0, Math.floor(sec));
  return String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
};

/* ---------- 视频选择 ---------- */
function renderVideoList() {
  const list = $("video-list");
  list.innerHTML = "";
  state.videos.forEach((file, idx) => {
    const li = document.createElement("li");
    li.innerHTML = `<span class="name">${file.name}</span>
      <span class="size">${fmtSize(file.size)}</span>`;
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
  const ok = state.videos.length > 0;
  $("start-btn").disabled = !ok;
}

$("start-btn").addEventListener("click", async () => {
  if (!state.videos.length) return;

  const form = new FormData();
  state.videos.forEach((file) => form.append("videos", file));
  if (state.bgmMode === "audio" && state.audioFile) form.append("bgm_audio", state.audioFile);
  if (state.bgmMode === "video" && state.videoFile) form.append("bgm_video", state.videoFile);
  form.append("anchor", state.anchor);
  form.append("kill_pre", $("kill-pre").value || "3");
  form.append("kill_post", $("kill-post").value || "2");

  $("start-btn").disabled = true;
  setStatus("上传中…");
  try {
    const resp = await fetch("/api/jobs", { method: "POST", body: form });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || "提交失败");
    state.jobId = data.id;
    $("step-error").classList.add("hidden");
    $("step-result").classList.add("hidden");
    $("step-progress").classList.remove("hidden");
    setStatus("任务已提交");
    poll();
  } catch (err) {
    showError(err.message);
    $("start-btn").disabled = false;
    setStatus("");
  }
});

/* ---------- 轮询 ---------- */
function poll() {
  clearTimeout(state.timer);
  state.timer = setTimeout(async () => {
    try {
      const resp = await fetch(`/api/jobs/${state.jobId}`);
      const job = await resp.json();
      renderJob(job);
      if (job.status === "done") {
        finish(job);
      } else if (job.status === "failed") {
        showError(job.error || "任务失败");
        $("start-btn").disabled = false;
        setStatus("");
      } else {
        poll();
      }
    } catch (err) {
      setStatus("状态查询失败，重试中…");
      poll();
    }
  }, 700);
}

function renderJob(job) {
  $("progress-bar").style.width = `${job.progress}%`;
  $("stage-label").textContent = job.stage_label;
  $("progress-msg").textContent = job.message || "";

  const list = $("clip-list");
  list.innerHTML = "";
  job.clips.forEach((clip) => {
    const li = document.createElement("li");
    const conf = clip.confidence >= 1 ? "" : ` · 置信度 ${clip.confidence.toFixed(2)}`;
    li.innerHTML = `<span><span class="label">${clip.label}</span> · ${clip.video}</span>
      <span class="ts">${fmtTime(clip.timestamp)}${conf}</span>`;
    list.appendChild(li);
  });
}

function finish(job) {
  setStatus("完成");
  $("start-btn").disabled = false;
  $("step-result").classList.remove("hidden");
  const src = `/api/jobs/${job.id}/video`;
  $("result-video").src = src;
  $("open-link").href = src;
  $("download-link").href = `/api/jobs/${job.id}/download`;
  $("result-meta").textContent = `${job.clip_count} 个片段 · ${job.duration_sec.toFixed(1)} 秒 · ${job.anchor_label || ""}`;
  $("step-result").scrollIntoView({ behavior: "smooth", block: "start" });
}

function showError(message) {
  $("step-error").classList.remove("hidden");
  $("error-text").textContent = message;
  $("step-progress").classList.add("hidden");
}

/* 初始化 */
renderVideoList();

/* 支持 ?job=xxx 直接打开某次结果（可分享链接，也方便刷新后恢复） */
const presetJob = new URLSearchParams(location.search).get("job");
if (presetJob) {
  state.jobId = presetJob;
  (async () => {
    try {
      const resp = await fetch(`/api/jobs/${presetJob}`);
      if (!resp.ok) return;
      const job = await resp.json();
      $("step-progress").classList.remove("hidden");
      renderJob(job);
      if (job.status === "done") finish(job);
      else if (job.status === "failed") showError(job.error || "任务失败");
      else poll();
    } catch (_) { /* 打不开就退回普通上传流程 */ }
  })();
}
