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
  oneClickMusicMode: "none",
  oneClickMusicFile: null,
  oneClickSubmissionKey: "",
  oneClickSubmissionFingerprint: "",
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
      if (typeof syncOneClickButton === "function") syncOneClickButton();
    };
    list.appendChild(li);
  });
  updateStartButton();
}

function addVideos(files) {
  const incoming = Array.from(files).filter((f) => f.type.startsWith("video/") || /\.(mp4|mov|mkv|avi|flv|m4v|webm)$/i.test(f.name));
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
  const hint = $("upload-size-hint");
  if (hint) {
    hint.textContent = state.videos.length
      ? "已选 " + state.videos.length + " 段录屏，点击开始剪辑即可。"
      : "选择录屏后即可开始剪辑。";
    hint.classList.remove("dz-warn-active");
  }
  renderVideoList();
  if (typeof syncOneClickButton === "function") syncOneClickButton();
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

/* ---------- 选项选中反馈 ----------
   样式用 .option:has(input:checked)，但部分手机浏览器（较老的 iOS Safari、
   微信内置浏览器内核）不支持 :has()，选中时会完全没有反馈。
   这里额外给父 label 加 .checked 类，作为兜底：两条路都生效，
   支持 :has() 的浏览器看到的效果与原来一致。 */
function syncOptionCheckedStates() {
  document.querySelectorAll(".option input[type=radio]").forEach((radio) => {
    const label = radio.closest(".option");
    if (label) label.classList.toggle("checked", radio.checked);
  });
}
document.querySelectorAll(".option input[type=radio]").forEach((radio) => {
  radio.addEventListener("change", syncOptionCheckedStates);
});
syncOptionCheckedStates();

/* ---------- 识别方式 ---------- */
document.querySelectorAll('input[name="anchor-mode"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    state.anchor = radio.value;
    // 播报文字是按事件类型算前后摇的，左右时长对它无意义
    $("span-row").classList.toggle("hidden", state.anchor === "broadcast");
  });
});

const oneClickReferenceAudioToggle = $("oneclick-use-reference-audio");
const oneClickMusicInput = $("oneclick-music");

function updateOneClickMusicStatus() {
  const status = $("oneclick-music-status");
  if (state.oneClickMusicMode === "reference") {
    status.textContent = "已开启：会从参考视频中提取音乐并混入成片。";
  } else if (state.oneClickMusicMode === "custom") {
    status.textContent = "将使用你选择的自定义音乐；参考视频音乐不会混入。";
  } else {
    status.textContent = "默认保留游戏原声；未开启参考视频音乐。";
  }
  $("oneclick-music-remove").hidden = !state.oneClickMusicFile;
}

oneClickReferenceAudioToggle.addEventListener("change", () => {
  if (oneClickReferenceAudioToggle.checked) {
    state.oneClickMusicMode = "reference";
    state.oneClickMusicFile = null;
    oneClickMusicInput.value = "";
    $("oneclick-music-name").textContent = "未选择";
  } else {
    state.oneClickMusicMode = state.oneClickMusicFile ? "custom" : "none";
  }
  updateOneClickMusicStatus();
  syncOneClickButton();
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

async function uploadJob(form, submissionKey) {
  const isFile = (value) => value
    && typeof value.name === "string"
    && typeof value.size === "number"
    && typeof value.slice === "function";
  const videos = form.getAll("videos").filter(isFile);
  const bgmAudio = isFile(form.get("bgm_audio")) ? form.get("bgm_audio") : null;
  const bgmVideo = isFile(form.get("bgm_video")) ? form.get("bgm_video") : null;
  const files = [
    ...videos.map((file, index) => ({ kind: "video", file, label: "录屏 " + (index + 1) })),
    ...(bgmAudio ? [{ kind: "audio", file: bgmAudio, label: "背景音乐" }] : []),
    ...(bgmVideo ? [{ kind: "bgmVideo", file: bgmVideo, label: "音乐参考视频" }] : []),
  ];
  const totalBytes = files.reduce((sum, item) => sum + item.file.size, 0);
  const videoSessions = [];
  let bgmAudioSession = "";
  let bgmVideoSession = "";
  let completedBytes = 0;
  for (const item of files) {
    setStatus("正在上传：" + item.label);
    const sessionId = await chunkUploadFile(item.file, {
      onProgress: (uploadedBytes) => {
        const percent = totalBytes > 0
          ? Math.floor(((completedBytes + uploadedBytes) / totalBytes) * 100) : 0;
        $("upload-progress").value = Math.min(99, percent);
        $("upload-progress-label").textContent = item.label + " · " + percent + "%";
      },
    });
    if (item.kind === "video") videoSessions.push(sessionId);
    else if (item.kind === "audio") bgmAudioSession = sessionId;
    else if (item.kind === "bgmVideo") bgmVideoSession = sessionId;
    completedBytes += item.file.size;
  }
  const requestForm = new FormData();
  for (const [key, value] of form.entries()) {
    if (key === "videos" || key === "bgm_audio" || key === "bgm_video") continue;
    requestForm.append(key, value);
  }
  requestForm.append("video_sessions", videoSessions.join(","));
  if (bgmAudioSession) requestForm.append("bgm_audio_session", bgmAudioSession);
  if (bgmVideoSession) requestForm.append("bgm_video_session", bgmVideoSession);

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/jobs");
    xhr.setRequestHeader("Idempotency-Key", submissionKey);
    xhr.timeout = 120000;
    xhr.upload.addEventListener("progress", () => {
      $("upload-progress").value = 100;
      $("upload-progress-label").textContent = "素材已传送，正在创建任务…";
    });
    xhr.addEventListener("load", () => {
      let data;
      try { data = JSON.parse(xhr.responseText); }
      catch { reject(new Error("服务器暂时没有返回有效结果，请重试。")); return; }
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(new Error(data.detail || "提交失败，请检查登录状态后重试。")); return;
      }
      resolve(data);
    });
    xhr.addEventListener("error", () => reject(new Error(
      "连接服务器时中断。已传送的文件会保留，重新提交即可继续。",
    )));
    xhr.addEventListener("timeout", () => reject(new Error(
      "服务器响应超时。已传送的文件会保留，重新提交即可继续。",
    )));
    xhr.addEventListener("abort", () => reject(new Error("操作已取消")));
    xhr.send(requestForm);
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
  /* #editor 深链接：分享或自动化检查时可直接进精剪页。
     支持 #editor:filter / #editor:transition / #editor:split 直接切到对应工具。 */
  if (location.hash.startsWith("#editor") && hasEditableClips(job)) {
    enterFineEditor();
    const wanted = ["trim", "split", "order", "speed", "filter", "transition"];
    const editorHash = location.hash.slice("#editor".length).replace(":", "");
    if (wanted.includes(editorHash)) {
      const button = document.querySelector(`[data-fine-tool="${editorHash}"]`);
      if (button) button.click();
    }
  }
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

/* ---------- 账号：真实的注册 / 登录 / 登出 ---------- */
state.authMode = "login";
state.user = null;

const loginDialog = $("login-dialog");
const accountDialog = $("account-dialog");

function setAuthMode(mode) {
  state.authMode = mode === "register" ? "register" : "login";
  const isRegister = state.authMode === "register";
  $("auth-title").textContent = isRegister ? "注册 KingClip" : "登录 KingClip";
  $("auth-submit").textContent = isRegister ? "注册并登录" : "登录";
  $("auth-badge").textContent = isRegister ? "新账号" : "账号";
  $("auth-tab-login").classList.toggle("active", !isRegister);
  $("auth-tab-register").classList.toggle("active", isRegister);
  $("auth-tab-login").setAttribute("aria-selected", String(!isRegister));
  $("auth-tab-register").setAttribute("aria-selected", String(isRegister));
  $("auth-displayname-field").classList.toggle("hidden", !isRegister);
  $("auth-password").setAttribute("autocomplete", isRegister ? "new-password" : "current-password");
  $("auth-error").classList.add("hidden");
}

function showAuthError(message) {
  const box = $("auth-error");
  box.textContent = message;
  box.classList.remove("hidden");
}

/** 根据登录态刷新顶栏。 */
function renderAuthState() {
  const button = $("login-open");
  if (state.user) {
    button.textContent = state.user.display_name || state.user.username;
    button.classList.add("signed-in");
    button.title = "查看账号";
  } else {
    button.textContent = "登录 / 注册";
    button.classList.remove("signed-in");
    button.title = "登录或注册";
  }
}

async function refreshMe() {
  try {
    const resp = await fetch("/api/v1/me");
    if (resp.status === 401) {
      state.user = null;
      renderAuthState();
      return null;
    }
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    state.user = data.user;
    renderAuthState();
    return data.user;
  } catch (err) {
    // 认证服务不可用时按未登录处理，不阻塞剪辑主流程
    state.user = null;
    renderAuthState();
    return null;
  }
}

async function submitAuth(event) {
  event.preventDefault();
  const username = $("auth-username").value.trim();
  const password = $("auth-password").value;
  if (username.length < 3) {
    showAuthError("用户名至少 3 个字符");
    return;
  }
  if (password.length < 8) {
    showAuthError("密码至少 8 位");
    return;
  }
  const button = $("auth-submit");
  button.disabled = true;
  $("login-status").textContent = state.authMode === "register" ? "正在注册…" : "正在登录…";
  try {
    const endpoint = state.authMode === "register" ? "register" : "login";
    const body = { username, password };
    if (state.authMode === "register") {
      body.display_name = $("auth-displayname").value.trim();
    }
    const resp = await fetch(`/api/v1/auth/${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    state.user = data.user;
    renderAuthState();
    $("login-status").textContent = `已登录：${data.user.display_name || data.user.username}`;
    $("auth-password").value = "";
    loginDialog.close();
    showDemoToast(`欢迎，${data.user.display_name || data.user.username}`);
    showStudio();
    loadHistory();
  } catch (err) {
    showAuthError(err.message);
    $("login-status").textContent = "未登录";
  } finally {
    button.disabled = false;
  }
}

$("login-open").addEventListener("click", () => {
  if (state.user) {
    $("account-name").textContent = state.user.display_name || state.user.username;
    $("account-username").textContent = state.user.username;
    $("account-provider").textContent =
      { local: "用户名密码", wechat: "微信", qq: "QQ" }[state.user.provider] || state.user.provider;
    $("account-expiry").textContent = state.user.member_until
      ? new Date(state.user.member_until * 1000).toLocaleDateString()
      : "未开通";
    accountDialog.showModal();
    return;
  }
  setAuthMode("login");
  $("login-status").textContent = "未登录";
  $("auth-error").classList.add("hidden");
  loginDialog.showModal();
});

$("auth-tab-login").addEventListener("click", () => setAuthMode("login"));
$("auth-tab-register").addEventListener("click", () => setAuthMode("register"));
$("auth-form").addEventListener("submit", submitAuth);
$("auth-later").addEventListener("click", () => loginDialog.close());

$("account-logout").addEventListener("click", async () => {
  try {
    await fetch("/api/v1/auth/logout", { method: "POST" });
  } catch (err) {
    /* 即使请求失败也清本地状态，避免界面显示已登录但服务端已失效 */
  }
  state.user = null;
  renderAuthState();
  accountDialog.close();
  showDemoToast("已退出登录");
  showOnboarding();
  loadHistory();
});

/** OAuth 按钮：只有服务端配置了凭据才可用，否则如实提示未接入。 */
async function loadProviders() {
  try {
    const resp = await fetch("/api/v1/auth/providers");
    const data = await resp.json();
    (data.providers || []).forEach((provider) => {
      const note = $(`oauth-${provider.id}-note`);
      const button = document.querySelector(`[data-oauth-provider="${provider.id}"]`);
      if (!note || !button) return;
      if (provider.available) {
        note.textContent = "可用，点击授权";
        button.disabled = false;
      } else {
        note.textContent = "未配置凭据，暂不可用";
        button.disabled = true;
        button.classList.add("unavailable");
      }
    });
  } catch (err) {
    /* 静默：OAuth 不是主路径 */
  }
}

document.querySelectorAll("[data-oauth-provider]").forEach((button) => {
  button.addEventListener("click", async () => {
    const provider = button.dataset.oauthProvider;
    if (button.disabled) return;
    try {
      const resp = await fetch(`/api/v1/auth/${provider}/authorize`);
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      window.location.href = data.authorize_url;
    } catch (err) {
      $("login-status").textContent = `无法发起 ${provider} 登录：${err.message}`;
    }
  });
});

document.querySelectorAll("[data-demo-toast]").forEach((button) => {
  button.addEventListener("click", () => showDemoToast(button.dataset.demoToast));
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
  filter: "滤镜", transition: "转场", refstyle: "参考风格",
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
        look: "original",
        transition: "none",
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
    updateSplitSummary(null);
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
  syncLookSelection(clip);
  updateSplitSummary(clip);
  updateTrimVisual();
}

/** 把"切哪一段、切在哪一秒、切完会变成几段"直接写出来。
 *  分割按钮以前只靠禁用来表达状态，用户看不出目标片段和落点，所以补这块。
 */
function updateSplitSummary(clip) {
  const target = $("split-target");
  const position = $("split-position");
  const button = $("split-current");
  if (!target || !position || !button) return;
  if (!clip) {
    target.textContent = "未选择";
    position.textContent = "—";
    button.textContent = "在播放头分割";
    return;
  }
  const index = state.editorClips.indexOf(clip);
  const local = Number($("editor-playhead").value || 0);
  const length = clipLength(clip);
  const atStart = local <= 0.1;
  const atEnd = local >= length - 0.1;
  target.textContent = `第 ${index + 1} 段 · ${clip.label}`;
  if (atStart) {
    position.textContent = "在片段开头，请向右拖动播放头";
    button.textContent = "在播放头分割";
    button.disabled = true;
    return;
  }
  if (atEnd) {
    position.textContent = "在片段末尾，请向左拖动播放头";
    button.textContent = "在播放头分割";
    button.disabled = true;
    return;
  }
  position.textContent = `片段内 ${local.toFixed(1)} 秒（原片 ${fmtTime(clip.inPoint + local)}）`;
  button.textContent =
    `在 ${local.toFixed(1)} 秒处分割，变为 2 段（共 ${state.editorClips.length + 1} 段）`;
  button.disabled = false;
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
    look: "original",
    transition: "none",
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
  updateSplitSummary(clip);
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
  const local = Number($("editor-playhead").value || 0);
  const splitAt = clip.inPoint + local;
  if (splitAt <= clip.inPoint + 0.1 || splitAt >= clip.outPoint - 0.1) {
    showDemoToast("播放头要落在片段内部才能分割，太靠近两端会切出空片段。");
    return;
  }
  const index = state.editorClips.indexOf(clip);
  const rightLength = clip.outPoint - splitAt;
  // 右段继承左段的滤镜/转场/速度，转场属于"与下一段的衔接"，所以留给左段
  const right = {
    ...clip,
    id: `${clip.id}-split-${Date.now()}`,
    label: `${clip.label}（后段）`,
    inPoint: splitAt,
    transition: "none",
  };
  clip.outPoint = splitAt;
  clip.label = `${clip.label}（前段）`;
  state.editorClips.splice(index + 1, 0, right);
  state.selectedEditorClipId = right.id;
  // 播放头归零到右段起点，方便接着处理后半段
  $("editor-playhead").value = "0";
  setEditorStatus(
    `已把第 ${index + 1} 段在 ${local.toFixed(1)} 秒处分成两段：` +
      `前段 ${(clip.outPoint - clip.inPoint).toFixed(1)} 秒 / 后段 ${rightLength.toFixed(1)} 秒，` +
      `现在共 ${state.editorClips.length} 段。`
  );
  renderFineEditor();
  updateFineControls();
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
/* ---------- 滤镜与转场（预设目录来自后端，导出时真实生效） ---------- */
state.presets = { looks: [], transitions: [] };
state.lookGroup = "全部";

// 分组顺序由后端 /api/v1/presets 下发，避免前后端各写一份对不上
let LOOK_GROUP_ORDER = ["全部", "基础", "电影", "清新", "复古", "黑白", "氛围", "质感", "色彩"];
let TRANSITION_GROUP_ORDER = ["基础", "擦除", "滑动", "形状", "切片", "特效"];

/** 缩略图底图：手绘一个"峡谷场景"，让滤镜的色调差异肉眼可辨。
 *  用内联 SVG 而不是外部图片，避免版权问题，也不需要额外请求。
 */
const THUMB_SVG = (() => {
  const svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 100">',
    '<defs>',
    '<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">',
    '<stop offset="0%" stop-color="#1b2a4a"/>',
    '<stop offset="45%" stop-color="#4a5f8a"/>',
    '<stop offset="72%" stop-color="#c98a5a"/>',
    '<stop offset="100%" stop-color="#f0c07a"/>',
    '</linearGradient>',
    '<linearGradient id="ground" x1="0" y1="0" x2="0" y2="1">',
    '<stop offset="0%" stop-color="#2b3a2e"/>',
    '<stop offset="100%" stop-color="#141b18"/>',
    '</linearGradient>',
    '</defs>',
    '<rect width="160" height="100" fill="url(#sky)"/>',
    '<circle cx="118" cy="62" r="15" fill="#ffd88a" opacity="0.92"/>',
    '<circle cx="118" cy="62" r="24" fill="#ffd88a" opacity="0.18"/>',
    '<path d="M0 66 L26 44 L48 60 L70 40 L96 62 L120 50 L160 68 L160 100 L0 100 Z" fill="#28324a"/>',
    '<path d="M0 76 Q40 62 80 74 T160 72 L160 100 L0 100 Z" fill="url(#ground)"/>',
    '<rect x="70" y="66" width="12" height="20" rx="4" fill="#0e1411" opacity="0.85"/>',
    '<circle cx="76" cy="62" r="5" fill="#0e1411" opacity="0.85"/>',
    '<circle cx="40" cy="30" r="1.6" fill="#fff5d6" opacity="0.9"/>',
    '<circle cx="60" cy="20" r="1.2" fill="#fff5d6" opacity="0.7"/>',
    '<circle cx="96" cy="26" r="1.4" fill="#fff5d6" opacity="0.8"/>',
    '</svg>',
  ].join("");
  return `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}")`;
})();

/** 转场用的 B 画面底图：同一个场景换一套冷色调，便于看出"两段画面在切换"。 */
const THUMB_SVG_B = (() => {
  const svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 100">',
    '<defs>',
    '<linearGradient id="sky2" x1="0" y1="0" x2="0" y2="1">',
    '<stop offset="0%" stop-color="#12263a"/>',
    '<stop offset="50%" stop-color="#2f6f8f"/>',
    '<stop offset="100%" stop-color="#79c2c9"/>',
    '</linearGradient>',
    '</defs>',
    '<rect width="160" height="100" fill="url(#sky2)"/>',
    '<circle cx="44" cy="34" r="13" fill="#d8f2ff" opacity="0.85"/>',
    '<path d="M0 70 L30 52 L54 66 L82 48 L110 68 L136 56 L160 72 L160 100 L0 100 Z" fill="#16303a"/>',
    '<path d="M0 82 Q46 70 92 80 T160 78 L160 100 L0 100 Z" fill="#0d1c22"/>',
    '<rect x="96" y="70" width="11" height="18" rx="4" fill="#081114" opacity="0.85"/>',
    '<circle cx="101.5" cy="66" r="4.5" fill="#081114" opacity="0.85"/>',
    '</svg>',
  ].join("");
  return `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}")`;
})();

function lookById(id) {
  return state.presets.looks.find((item) => item.id === id) || null;
}

function transitionById(id) {
  return state.presets.transitions.find((item) => item.id === id) || null;
}

/** 把滤镜 CSS 近似应用到预览视频，让用户点导出前就看到大致效果。 */
function applyLookPreview(clip) {
  const look = lookById(clip?.look || "original");
  const css = look?.css && look.css !== "none" ? look.css : "";
  editorVideo.style.filter = css;
  roughcutVideo.style.filter = css;
  const overlay = $("look-overlay");
  if (overlay) {
    overlay.className = "look-overlay";
    if (look?.overlay) overlay.classList.add(`overlay-${look.overlay}`);
  }
}

async function loadPresets() {
  try {
    const resp = await fetch("/api/v1/presets");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    state.presets = await resp.json();
    if (state.presets.groups?.looks?.length) {
      LOOK_GROUP_ORDER = ["全部", ...state.presets.groups.looks];
    }
    if (state.presets.groups?.transitions?.length) {
      TRANSITION_GROUP_ORDER = [...state.presets.groups.transitions];
    }
  } catch (err) {
    // 目录加载失败时至少保证"原片"可用，不让精剪页整体崩掉
    state.presets = {
      looks: [{ id: "original", label: "原片", group: "基础", css: "none", overlay: "", description: "" }],
      transitions: [{ id: "none", label: "无", group: "基础", duration: 0, description: "" }],
    };
  }
  renderLookTabs();
  renderLookGrid();
  renderTransitionGrid();
}

function renderLookTabs() {
  const tabs = $("look-tabs");
  if (!tabs) return;
  tabs.textContent = "";
  const groups = LOOK_GROUP_ORDER.filter(
    (group) => group === "全部" || state.presets.looks.some((l) => l.group === group)
  );
  groups.forEach((group) => {
    const button = document.createElement("button");
    button.type = "button";
    button.setAttribute("role", "tab");
    button.textContent = group;
    button.className = group === state.lookGroup ? "active" : "";
    button.setAttribute("aria-selected", group === state.lookGroup ? "true" : "false");
    button.addEventListener("click", () => {
      state.lookGroup = group;
      renderLookTabs();
      renderLookGrid();
    });
    tabs.appendChild(button);
  });
}

function renderLookGrid() {
  const grid = $("look-grid");
  if (!grid) return;
  grid.textContent = "";
  const items = state.presets.looks.filter(
    (look) => state.lookGroup === "全部" || look.group === state.lookGroup
  );
  items.forEach((look) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "look-card";
    card.dataset.lookId = look.id;
    card.setAttribute("role", "option");
    card.title = look.description || look.label;

    const thumb = document.createElement("span");
    thumb.className = "look-thumb";
    // 真实场景底图 + 该预设的 CSS 近似，让每个滤镜的差异直接可见
    thumb.style.backgroundImage = THUMB_SVG;
    thumb.style.filter = look.css && look.css !== "none" ? look.css : "none";
    if (look.overlay === "grain") thumb.classList.add("thumb-grain");
    if (look.overlay === "vignette") thumb.classList.add("thumb-vignette");

    const name = document.createElement("span");
    name.className = "look-name";
    name.textContent = look.label;

    card.append(thumb, name);
    card.addEventListener("click", () => {
      const clip = activeEditorClip();
      if (!clip) return;
      clip.look = look.id;
      applyLookPreview(clip);
      setEditorStatus(
        look.id === "original"
          ? "已恢复原片色调。"
          : `已应用「${look.label}」滤镜；导出成片时会真实写入。`
      );
      updateFineControls();
    });
    grid.appendChild(card);
  });
  syncLookSelection(activeEditorClip());
}

function renderTransitionGrid() {
  const grid = $("transition-grid");
  if (!grid) return;
  grid.textContent = "";
  const groups = TRANSITION_GROUP_ORDER.filter((group) =>
    state.presets.transitions.some((t) => t.group === group)
  );
  groups.forEach((group) => {
    const heading = document.createElement("p");
    heading.className = "look-group-title";
    heading.textContent = group;
    grid.appendChild(heading);

    state.presets.transitions
      .filter((item) => item.group === group)
      .forEach((trans) => {
        const card = document.createElement("button");
        card.type = "button";
        card.className = "look-card look-card-transition";
        card.dataset.transitionId = trans.id;
        card.setAttribute("role", "option");
        card.title = trans.description || trans.label;

        const thumb = document.createElement("span");
        // 前后两幅画面叠在一起，用分组形状表达"怎么切过去"
        thumb.className = `trans-thumb trans-${trans.group}`;
        thumb.style.backgroundImage = THUMB_SVG_B;
        thumb.dataset.xfade = trans.xfade;
        if (trans.id !== "none" && trans.duration > 0) {
          thumb.style.animationDuration = `${Math.max(0.6, trans.duration * 2)}s`;
        }

        const name = document.createElement("span");
        name.className = "look-name";
        name.textContent = trans.label;

        card.append(thumb, name);
        card.addEventListener("click", () => {
          const clip = activeEditorClip();
          if (!clip) return;
          clip.transition = trans.id;
          setEditorStatus(
            trans.id === "none"
              ? "已设为硬切，无转场。"
              : `转场已设为「${trans.label}」；导出时与下一片段衔接生效。`
          );
          updateFineControls();
        });
        grid.appendChild(card);
      });
  });
  syncLookSelection(activeEditorClip());
}

/** 高亮当前片段选中的滤镜与转场。 */
function syncLookSelection(clip) {
  const lookId = clip?.look || "original";
  const transitionId = clip?.transition || "none";
  document.querySelectorAll("[data-look-id]").forEach((card) => {
    card.classList.toggle("selected", card.dataset.lookId === lookId);
    card.setAttribute("aria-selected", card.dataset.lookId === lookId ? "true" : "false");
  });
  document.querySelectorAll("[data-transition-id]").forEach((card) => {
    card.classList.toggle("selected", card.dataset.transitionId === transitionId);
    card.setAttribute(
      "aria-selected",
      card.dataset.transitionId === transitionId ? "true" : "false"
    );
  });
  const note = $("look-note");
  if (note) {
    const look = lookById(lookId);
    note.textContent = look && look.id !== "original"
      ? `${look.description || look.label} · 预览为近似效果，导出时真实写入`
      : "滤镜会真实写入导出的成片；预览为近似效果。";
  }
}

const lookStrength = $("look-strength");
if (lookStrength) {
  lookStrength.addEventListener("input", () => {
    $("look-strength-label").textContent = `${lookStrength.value}%`;
    // 强度通过 CSS 的不透明度叠加近似，导出侧暂按 100% 写入
    editorVideo.style.opacity = String(0.55 + Number(lookStrength.value) / 220);
  });
}

/* ---------- 草稿保存与真实渲染 ---------- */
const DRAFT_KEY = "kingclip.editorDrafts";

function draftStore() {
  try {
    return JSON.parse(localStorage.getItem(DRAFT_KEY) || "{}");
  } catch (err) {
    return {};
  }
}

/** 草稿只存页面级的剪辑意图（时间点/滤镜/转场），不存媒体本身。 */
function serializeDraft() {
  return {
    jobId: state.jobId,
    savedAt: Date.now(),
    clips: state.editorClips.map((clip) => ({
      clip_id: clip.id,
      source_id: String(clip.sourceId),
      start: Number(clip.inPoint),
      end: Number(clip.outPoint),
      speed: Number(clip.speed || 1),
      look: clip.look || "original",
      transition: clip.transition || "none",
    })),
  };
}

$("editor-save-draft").addEventListener("click", () => {
  if (!state.jobId) return;
  if (!state.editorClips.length) {
    setEditorStatus("草稿为空，没有可保存的片段。");
    return;
  }
  try {
    const store = draftStore();
    store[state.jobId] = serializeDraft();
    localStorage.setItem(DRAFT_KEY, JSON.stringify(store));
    setEditorStatus(`草稿已保存到本机浏览器（${state.editorClips.length} 个片段）。刷新后可恢复。`);
  } catch (err) {
    setEditorStatus("保存失败：浏览器存储不可用或空间不足。");
  }
});

$("editor-export").addEventListener("click", async () => {
  if (!state.jobId) return;
  if (!state.editorClips.length) {
    setEditorStatus("草稿为空，无法导出。");
    return;
  }
  const button = $("editor-export");
  button.disabled = true;
  setEditorStatus("正在渲染：滤镜与转场会写入成片，时长取决于片段数量…");
  try {
    const resp = await fetch(`/api/v1/jobs/${state.jobId}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(serializeDraft()),
    });
    const data = await resp.json();
    if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
    setEditorStatus(
      `渲染完成：${data.clip_count} 个片段 · ${data.duration_sec.toFixed(1)} 秒` +
        (data.used_transition ? "（含转场，已扣除转场时长）" : "") +
        "。可在下方预览并下载。"
    );
    const url = `/api/jobs/${state.jobId}/video?edit=1`;
    const container = $("editor-export-result");
    if (container) container.classList.remove("hidden");
    const preview = $("editor-export-preview");
    if (preview) {
      preview.classList.remove("hidden");
      preview.src = url;
      preview.load();
    }
    const link = $("editor-export-download");
    if (link) {
      link.classList.remove("hidden");
      link.href = `/api/jobs/${state.jobId}/download?edit=1`;
    }
  } catch (err) {
    setEditorStatus(`渲染失败：${err.message}`);
  } finally {
    button.disabled = false;
  }
});

/* ---------- 滤镜与转场（预设目录来自后端，导出时真实生效） ---------- */
state.presets = { looks: [], transitions: [] };
state.lookGroup = "全部";

/* ---------- 引导页：未登录展示，登录后进入工作台 ---------- */
state.onboardStep = 0;

function showOnboarding() {
  $("onboarding").classList.remove("hidden");
  $("auto-view").classList.add("hidden");
  $("editor-view").classList.add("hidden");
  document.body.classList.remove("studio-mode");
  renderOnboardingStep();
  window.scrollTo({ top: 0, behavior: "auto" });
}

function showStudio() {
  $("onboarding").classList.add("hidden");
  $("auto-view").classList.remove("hidden");
  document.body.classList.add("studio-mode");
  window.scrollTo({ top: 0, behavior: "auto" });
}

function renderOnboardingStep() {
  document.querySelectorAll("[data-card]").forEach((card) => {
    const active = Number(card.dataset.card) === state.onboardStep;
    card.classList.toggle("hidden", !active);
  });
  document.querySelectorAll(".onboard-dot").forEach((dot) => {
    const active = Number(dot.dataset.step) === state.onboardStep;
    dot.classList.toggle("active", active);
    dot.setAttribute("aria-selected", String(active));
  });
}

function goOnboardingStep(step) {
  const total = document.querySelectorAll("[data-card]").length;
  state.onboardStep = Math.max(0, Math.min(total - 1, Number(step)));
  renderOnboardingStep();
}

document.querySelectorAll(".onboard-next").forEach((button) => {
  button.addEventListener("click", () => goOnboardingStep(button.dataset.next));
});
document.querySelectorAll(".onboard-prev").forEach((button) => {
  button.addEventListener("click", () => goOnboardingStep(button.dataset.prev));
});
document.querySelectorAll(".onboard-dot").forEach((dot) => {
  dot.addEventListener("click", () => goOnboardingStep(dot.dataset.step));
});

$("onboard-login").addEventListener("click", () => {
  setAuthMode("login");
  $("login-status").textContent = "未登录";
  $("auth-error").classList.add("hidden");
  loginDialog.showModal();
});

/* ---------- Unified media transfer: automatic recovery and ordinary progress ---------- */
const CHUNK_SIZE = 2 * 1024 * 1024;
const UPLOAD_PARALLELISM = 2;
const UPLOAD_RETRIES = 4;

function uploadSessionStorageKey(file) {
  return "kingclip.upload.v3:" + encodeURIComponent(file.name) + ":" + file.size + ":" + file.lastModified;
}
function bytesForChunk(index, chunkSize, totalSize) {
  return Math.max(0, Math.min(chunkSize, totalSize - index * chunkSize));
}
async function sha256Hex(blob) {
  if (!window.crypto?.subtle) return "";
  const digest = await window.crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return [...new Uint8Array(digest)].map((value) => value.toString(16).padStart(2, "0")).join("");
}
function uploadChunkRequest(url, blob, digest, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.timeout = 180000;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    if (digest) xhr.setRequestHeader("X-Chunk-SHA256", digest);
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && onProgress) onProgress(Math.min(blob.size, event.loaded));
    });
    xhr.addEventListener("load", () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || "{}"); } catch { /* non-JSON response */ }
      if (xhr.status >= 200 && xhr.status < 300) { resolve(data); return; }
      const error = new Error(data.detail || data.message
      || ("上传暂时失败（" + xhr.status + "），正在重试。"));
      error.status = xhr.status;
      reject(error);
    });
    xhr.addEventListener("error", () => reject(new Error("网络连接中断，正在恢复…")));
    xhr.addEventListener("timeout", () => reject(new Error("网络响应超时，正在恢复…")));
    xhr.addEventListener("abort", () => reject(new Error("上传已取消")));
    xhr.send(blob);
  });
}
async function chunkUploadFile(file, { onProgress, signal } = {}) {
  if (!file || !file.size) throw new Error("请选择有效文件。");
  const storageKey = uploadSessionStorageKey(file);
  const legacyKey = "kingclip.upload.v2:" + (2 * 1024 * 1024) + ":"
    + encodeURIComponent(file.name) + ":" + file.size + ":" + file.lastModified;
  let sessionId = "";
  let statusData = null;
  const savedSessionId = localStorage.getItem(storageKey) || localStorage.getItem(legacyKey);
  if (savedSessionId) {
    const statusResp = await fetch("/api/upload/" + encodeURIComponent(savedSessionId), { signal });
    if (statusResp.ok) {
      const candidate = await statusResp.json();
      if (
        String(candidate.filename || "").toLowerCase() === String(file.name).toLowerCase()
        && candidate.total_size === file.size
      ) {
        sessionId = savedSessionId;
        statusData = candidate;
        localStorage.setItem(storageKey, sessionId);
      } else {
        localStorage.removeItem(storageKey);
        localStorage.removeItem(legacyKey);
      }
    } else if ([400, 404, 410].includes(statusResp.status)) {
      localStorage.removeItem(storageKey);
      localStorage.removeItem(legacyKey);
    } else {
      const data = await statusResp.json().catch(() => ({}));
      throw new Error(data.detail || "无法恢复上次上传，请刷新页面后重试。");
    }
  }
  if (!sessionId) {
    const startResp = await fetch("/api/upload/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: file.name, total_size: file.size, chunk_size: CHUNK_SIZE,
      }),
      signal,
    });
    const startData = await startResp.json().catch(() => ({}));
    if (!startResp.ok) throw new Error(startData.detail || "服务器暂时无法接收该文件，请稍后重试。");
    sessionId = startData.session_id;
    statusData = startData;
    localStorage.setItem(storageKey, sessionId);
  }

  const chunkSize = Number(statusData.chunk_size) || CHUNK_SIZE;
  const totalChunks = Number(statusData.total_chunks);
  if (!Number.isInteger(totalChunks) || totalChunks < 1) {
    throw new Error("文件信息校验失败，请重新选择文件。");
  }
  const received = new Set(statusData.received_chunks || []);
  const pending = [];
  const progress = new Map();
  for (let index = 0; index < totalChunks; index += 1) {
    const size = bytesForChunk(index, chunkSize, file.size);
    progress.set(index, received.has(index) ? size : 0);
    if (!received.has(index)) pending.push(index);
  }
  const report = () => {
    if (!onProgress) return;
    let current = 0;
    for (const value of progress.values()) current += value;
    onProgress(Math.min(file.size, current), file.size);
  };
  report();

  let cursor = 0;
  let fatalError = null;
  const worker = async () => {
    while (!fatalError) {
      const position = cursor++;
      if (position >= pending.length) return;
      const index = pending[position];
      const begin = index * chunkSize;
      const blob = file.slice(begin, begin + bytesForChunk(index, chunkSize, file.size));
      const digest = await sha256Hex(blob);
      let lastError = null;
      for (let attempt = 0; attempt < UPLOAD_RETRIES; attempt += 1) {
        if (signal?.aborted) throw new Error("上传已取消");
        try {
          await uploadChunkRequest(
            "/api/upload/" + encodeURIComponent(sessionId) + "/chunk/" + index,
            blob, digest,
            (loaded) => { progress.set(index, loaded); report(); },
          );
          progress.set(index, blob.size);
          report();
          lastError = null;
          break;
        } catch (error) {
          lastError = error;
          progress.set(index, 0);
          report();
          const status = Number(error.status || 0);
          const permanent = status >= 400 && status < 500 && ![408, 425, 429].includes(status);
          if (permanent) break;
          if (attempt + 1 < UPLOAD_RETRIES) {
            const delay = Math.min(8000, 700 * (2 ** attempt)) + Math.floor(Math.random() * 250);
            await new Promise((resolve) => setTimeout(resolve, delay));
          }
        }
      }
      if (lastError) { fatalError = lastError; return; }
    }
  };
  await Promise.all(
    Array.from({ length: Math.min(UPLOAD_PARALLELISM, pending.length) }, () => worker()),
  );
  if (fatalError) throw fatalError;

  const doneResp = await fetch("/api/upload/" + encodeURIComponent(sessionId) + "/complete", {
    method: "POST", signal,
  });
  const doneData = await doneResp.json().catch(() => ({}));
  if (!doneResp.ok) throw new Error(doneData.detail || "文件校验失败，请重新提交。");
  if (Number(doneData.size) !== file.size) {
    throw new Error("服务器收到的文件与原文件不一致，请重新上传。");
  }
  if (onProgress) onProgress(file.size, file.size);
  return sessionId;
}

/* ---------- 一键精剪：XHR 上传（有真实进度）+ 轮询后台任务 ---------- */
state.oneClickJobId = null;
state.oneClickTimer = null;

const oneClickInput = $("oneclick-reference");
const oneClickRun = $("oneclick-run");

function syncOneClickButton() {
  const hasReference = Boolean(oneClickInput.files?.length);
  const hasVideos = state.videos.length > 0;
  const hasCustomMusic = state.oneClickMusicMode !== "custom" || Boolean(state.oneClickMusicFile);
  oneClickRun.disabled = !hasReference || !hasVideos || !hasCustomMusic || Boolean(state.oneClickJobId);
}

oneClickInput.addEventListener("change", () => {
  const file = oneClickInput.files?.[0];
  $("oneclick-reference-name").textContent = file
    ? `${file.name} · ${fmtSize(file.size)}`
    : "未选择";
  $("oneclick-status").textContent = file
    ? (state.videos.length ? "参考视频已就绪，可以开始。" : "还需要先在上面选好你的录屏。")
    : "需要先在上面选好录屏。粒子、光效、贴纸这类素材特效无法模仿。";
  syncOneClickButton();
});

$("oneclick-pick").addEventListener("click", () => oneClickInput.click());
$("oneclick-music-pick").addEventListener("click", () => oneClickMusicInput.click());
oneClickMusicInput.addEventListener("change", (event) => {
  state.oneClickMusicFile = event.target.files?.[0] || null;
  if (state.oneClickMusicFile) {
    state.oneClickMusicMode = "custom";
    oneClickReferenceAudioToggle.checked = false;
  } else {
    state.oneClickMusicMode = oneClickReferenceAudioToggle.checked ? "reference" : "none";
  }
  $("oneclick-music-name").textContent = state.oneClickMusicFile
    ? `${state.oneClickMusicFile.name} · ${fmtSize(state.oneClickMusicFile.size)}`
    : "未选择";
  updateOneClickMusicStatus();
  syncOneClickButton();
});
$("oneclick-music-remove").addEventListener("click", () => {
  oneClickMusicInput.value = "";
  oneClickMusicInput.dispatchEvent(new Event("change"));
});

/** 用 XMLHttpRequest 上传，这样才能拿到真实的字节级进度。 */
function uploadOneClick(form, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/oneclick", true);
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable) onProgress(event.loaded, event.total);
    });
    xhr.addEventListener("load", () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText || "{}"); } catch (err) { /* 非 JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error(data.detail || `上传失败（HTTP ${xhr.status}）`));
    });
    // 只有网络层失败才走这里；服务端返回 4xx/5xx 走 load
    xhr.addEventListener("error", () => reject(new Error(
      "上传中断，请检查网络后重试。",
    )));
    xhr.addEventListener("abort", () => reject(new Error("上传已取消")));
    xhr.addEventListener("timeout", () => reject(new Error("上传超时，请检查网络后重试")));
    xhr.send(form);
  });
}

function renderOneClickProgress(job) {
  const bar = $("oneclick-progress-bar");
  const stage = $("oneclick-stage");
  if (bar) bar.style.width = `${job.progress || 0}%`;
  if (stage) stage.textContent = job.stage_label || job.stage;
}

function renderOneClickResult(data) {
  const video = $("oneclick-video");
  video.src = data.video_url;
  video.load();
  $("oneclick-download").href = data.download_url;

  const stats = $("oneclick-stats");
  stats.textContent = "";
  const ref = data.reference || {};
  const rows = [
    ["成片时长", `${Number(data.duration_sec).toFixed(1)} 秒`],
    ["片段数", `${data.clip_count} 段`],
    ["参考 BPM", ref.bpm ? `${Number(ref.bpm).toFixed(0)}` : "无音轨"],
    ["实际滤镜", data.applied_look === "original" ? "原片（置信度不足）" : (ref.look || "原片")],
    ["实际转场", data.applied_transition === "none" ? "硬切" : data.applied_transition],
    ["调色置信度", ref.look_confidence != null ? `${Math.round(ref.look_confidence * 100)}%` : "—"],
  ];
  rows.forEach(([label, value]) => {
    const wrap = document.createElement("div");
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = value;
    wrap.append(dt, dd);
    stats.appendChild(wrap);
  });

  const verify = data.verification || {};
  const verifyBox = $("oneclick-verify");
  if (verifyBox) {
    verifyBox.textContent = verify.ok
      ? "成片已通过校验：可正常播放、有画面、有声音。"
      : `成片校验发现问题：${(verify.problems || []).join("；")}`;
    verifyBox.classList.toggle("verify-bad", !verify.ok);
  }

  const notes = (data.notes || []).filter((line) => !line.includes("无法识别"));
  $("oneclick-status").textContent = notes.length ? notes.join(" ") : "完成，可预览或下载。";
  $("oneclick-result").classList.remove("hidden");
}

async function pollOneClick(jobId) {
  clearTimeout(state.oneClickTimer);
  try {
    const resp = await fetch(`/api/oneclick/${jobId}`);
    if (!resp.ok) throw new Error(`状态查询失败（HTTP ${resp.status}）`);
    const job = await resp.json();
    renderOneClickProgress(job);
    if (job.status === "done") {
      state.oneClickJobId = null;
      state.oneClickSubmissionKey = "";
      state.oneClickSubmissionFingerprint = "";
      syncOneClickButton();
      renderOneClickResult(job.result || {});
      $("oneclick-progress").classList.add("hidden");
      return;
    }
    if (job.status === "failed") {
      state.oneClickJobId = null;
      state.oneClickSubmissionKey = "";
      state.oneClickSubmissionFingerprint = "";
      syncOneClickButton();
      $("oneclick-status").textContent = `一键精剪失败：${job.error || "未知原因"}`;
      $("oneclick-progress").classList.add("hidden");
      return;
    }
    $("oneclick-status").textContent = job.message || job.stage_label || "处理中…";
    state.oneClickTimer = setTimeout(() => pollOneClick(jobId), 1500);
  } catch (err) {
    // 状态查询失败不代表任务失败，稍后重试
    $("oneclick-status").textContent = `暂时无法获取进度：${err.message}（任务仍在后台运行）`;
    state.oneClickTimer = setTimeout(() => pollOneClick(jobId), 3000);
  }
}

oneClickRun.addEventListener("click", async () => {
  const reference = oneClickInput.files?.[0];
  if (!reference || !state.videos.length) return;
  const status = $("oneclick-status");
  oneClickRun.disabled = true;
  $("oneclick-result").classList.add("hidden");
  $("oneclick-progress").classList.remove("hidden");
  $("oneclick-progress-bar").style.width = "0%";
  $("oneclick-stage").textContent = "正在上传";

  if (state.oneClickMusicMode === "custom" && !state.oneClickMusicFile) {
    status.textContent = "请先选择自定义背景音乐。";
    oneClickRun.disabled = false;
    return;
  }
  const videoCount = state.videos.length;
  const musicFile = state.oneClickMusicMode === "custom" ? state.oneClickMusicFile : null;
  const uploadFiles = [...state.videos, reference, ...(musicFile ? [musicFile] : [])];
  const fingerprint = JSON.stringify({
    videos: state.videos.map((file) => [file.name, file.size, file.lastModified]),
    reference: [reference.name, reference.size, reference.lastModified],
    musicMode: state.oneClickMusicMode,
    music: musicFile ? [musicFile.name, musicFile.size, musicFile.lastModified] : [],
    anchor: "kills",
    pre: $("kill-pre").value,
    post: $("kill-post").value,
  });
  if (!state.oneClickSubmissionKey || fingerprint !== state.oneClickSubmissionFingerprint) {
    state.oneClickSubmissionFingerprint = fingerprint;
    state.oneClickSubmissionKey = window.crypto?.randomUUID
      ? window.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  }

  let uploadPhase = true;
  try {
    let job;
    const totalBytes = uploadFiles.reduce((sum, file) => sum + file.size, 0);
    const sessions = [];
    let completedBytes = 0;
    for (let index = 0; index < uploadFiles.length; index += 1) {
      const file = uploadFiles[index];
      const label = index < videoCount
        ? "录屏 " + (index + 1)
        : index === videoCount ? "参考视频" : "背景音乐";
      $("oneclick-stage").textContent = "正在上传" + label;
      const sessionId = await chunkUploadFile(file, {
        onProgress: (uploadedBytes) => {
          const percent = totalBytes > 0
            ? Math.floor(((completedBytes + uploadedBytes) / totalBytes) * 100) : 0;
          $("oneclick-progress-bar").style.width = Math.min(99, percent) + "%";
          $("oneclick-stage").textContent = "正在上传" + label + " · " + percent + "%";
        },
      });
      sessions.push(sessionId);
      completedBytes += file.size;
    }
    // 所有素材已完整上传；100% 代表上传结束，后续进入后台识别阶段。
    $("oneclick-progress-bar").style.width = "100%";
    $("oneclick-stage").textContent = "上传完成，正在提交任务…";

    const requestBody = new FormData();
    requestBody.append("video_sessions", sessions.slice(0, videoCount).join(","));
    requestBody.append("reference_session", sessions[videoCount]);
    requestBody.append("music_mode", state.oneClickMusicMode);
    if (musicFile) requestBody.append("music_session", sessions[videoCount + 1]);
    requestBody.append("anchor", "kills");
    requestBody.append("kill_pre", $("kill-pre").value || "3");
    requestBody.append("kill_post", $("kill-post").value || "3");
    uploadPhase = false;
    const resp = await fetch("/api/oneclick", {
      method: "POST",
      headers: { "Idempotency-Key": state.oneClickSubmissionKey },
      body: requestBody,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || "任务提交失败，请重试。");
    job = data;
    if (!job.id) throw new Error("服务器未返回任务编号，请稍后在任务记录中确认是否已提交。");

    // 恢复任务进度轮询：提交成功后立即开始查询，后续由 pollOneClick 自行递归。
    state.oneClickJobId = job.id;
    syncOneClickButton();
    $("oneclick-stage").textContent = "已上传，正在识别…";
    status.textContent = "已上传，正在识别…";
    pollOneClick(job.id);

  } catch (err) {
    $("oneclick-progress").classList.add("hidden");
    status.textContent = `${uploadPhase ? "上传失败" : "任务提交失败"}：${err.message}`;
    oneClickRun.disabled = false;
  }
});

/* 初始化 */
renderVideoList();
refreshMe().then(() => {
  /* 未登录 → 每次打开都展示引导；已登录 → 直接进工作台 */
  if (state.user) showStudio();
  else showOnboarding();
});
loadProviders();
loadPresets();

/* 支持 #login / #register 直接打开对应表单（便于分享和自动化检查） */
if (location.hash === "#register") {
  setAuthMode("register");
  loginDialog.showModal();
} else if (location.hash === "#login") {
  setAuthMode("login");
  loginDialog.showModal();
}

/* 历史任务列表：解决「重新打开后记录消失」 */
async function loadHistory() {
  const hint = $("history-hint");
  try {
    const resp = await fetch("/api/v1/jobs?limit=20");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    renderHistory(data.jobs || []);
    hint.textContent = data.count
      ? `共 ${data.count} 条${data.signed_in ? "" : "（未登录，仅显示本机匿名任务）"}`
      : "";
  } catch (err) {
    hint.textContent = "无法加载历史任务";
    $("history-empty").classList.remove("hidden");
  }
}

function renderHistory(jobs) {
  const list = $("history-list");
  list.textContent = "";
  const empty = $("history-empty");
  if (!jobs.length) {
    empty.classList.remove("hidden");
    return;
  }
  empty.classList.add("hidden");
  jobs.forEach((job) => {
    const li = document.createElement("li");
    li.className = "history-item";

    const main = document.createElement("div");
    main.className = "history-main";
    const title = document.createElement("strong");
    title.textContent = job.videos?.[0] || "未命名任务";
    if (job.videos && job.videos.length > 1) {
      title.textContent += ` 等 ${job.videos.length} 段`;
    }
    const meta = document.createElement("span");
    meta.className = "muted small";
    const when = job.created_at ? new Date(job.created_at * 1000).toLocaleString() : "";
    const statusText = job.status === "done"
      ? `${job.clip_count} 段 · ${Number(job.duration_sec || 0).toFixed(1)} 秒`
      : job.status === "failed" ? "失败" : job.stage_label || job.status;
    meta.textContent = [when, statusText, job.anchor_label].filter(Boolean).join(" · ");
    main.append(title, meta);

    const actions = document.createElement("div");
    actions.className = "history-actions";

    if (job.status === "done" && job.has_output) {
      const open = document.createElement("button");
      open.type = "button";
      open.className = "ghost";
      open.textContent = "查看成片";
      open.addEventListener("click", () => restoreJob(job));
      actions.appendChild(open);

      const dl = document.createElement("a");
      dl.className = "ghost";
      dl.href = `/api/jobs/${job.id}/download`;
      dl.textContent = "下载";
      dl.setAttribute("download", "");
      actions.appendChild(dl);
    } else {
      const badge = document.createElement("span");
      badge.className = "demo-tag";
      badge.textContent = job.status === "failed" ? "失败" : "进行中";
      actions.appendChild(badge);
      if (job.status !== "failed") {
        const open = document.createElement("button");
        open.type = "button";
        open.className = "ghost";
        open.textContent = "查看进度";
        open.addEventListener("click", () => restoreJob(job));
        actions.appendChild(open);
      }
    }

    li.append(main, actions);
    list.appendChild(li);
  });
}

/** 点击历史任务：恢复到该任务的进度或成片。 */
function restoreJob(job) {
  state.jobId = job.id;
  if (job.status === "done") {
    state.inFlight = false;
    updateStartButton();
    finish(job);
    return;
  }
  if (job.status === "failed") {
    showError(job.error || "该任务已失败，请重新提交素材");
    return;
  }
  state.inFlight = true;
  updateStartButton();
  $("step-progress").classList.remove("hidden");
  renderJob(job);
  poll(0);
}

/* 支持 ?job=xxx 直接打开某次结果（可分享链接，也方便刷新后恢复） */
const presetJob = new URLSearchParams(location.search).get("job");
if (presetJob) {
  state.jobId = presetJob;
  state.inFlight = true;
  updateStartButton();
  $("step-progress").classList.remove("hidden");
  poll(0);
} else {
  /* 没指定 job 时，自动恢复最近一次「进行中」的任务（刷新不丢进度） */
  autoResumeLatest();
}

async function autoResumeLatest() {
  try {
    const resp = await fetch("/api/v1/jobs?limit=5");
    if (!resp.ok) return;
    const data = await resp.json();
    const running = (data.jobs || []).find(
      (job) => job.status !== "done" && job.status !== "failed"
    );
    if (!running) return;
    // 只在用户还没开始操作时自动接管，避免打断新提交
    if (state.videos.length || state.inFlight) return;
    restoreJob(running);
  } catch (err) {
    /* 静默失败：历史恢复不是关键路径 */
  }
}
