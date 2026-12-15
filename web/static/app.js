/* TalkMe web studio frontend — vanilla JS, local model first, no API keys. */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);

  const LANGUAGES = [
    { code: "en", stt: "en-US", label: "English" },
    { code: "es", stt: "es-ES", label: "Español" },
    { code: "fr", stt: "fr-FR", label: "Français" },
    { code: "de", stt: "de-DE", label: "Deutsch" },
    { code: "it", stt: "it-IT", label: "Italiano" },
    { code: "pt", stt: "pt-PT", label: "Português" },
    { code: "nl", stt: "nl-NL", label: "Nederlands" },
    { code: "sv", stt: "sv-SE", label: "Svenska" },
    { code: "pl", stt: "pl-PL", label: "Polski" },
    { code: "tr", stt: "tr-TR", label: "Türkçe" },
    { code: "ru", stt: "ru-RU", label: "Русский" },
    { code: "ja", stt: "ja-JP", label: "日本語" },
    { code: "ko", stt: "ko-KR", label: "한국어" },
    { code: "hi", stt: "hi-IN", label: "हिन्दी" },
    { code: "ar", stt: "ar-SA", label: "العربية" },
    { code: "da", stt: "da-DK", label: "Dansk" },
    { code: "fi", stt: "fi-FI", label: "Suomi" },
    { code: "no", stt: "no-NO", label: "Norsk" },
  ];

  const ICONS = {
    play: '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13l10.5-6.5z"/></svg>',
    pause: '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true"><rect x="6.5" y="5" width="4" height="14" rx="1.2"/><rect x="13.5" y="5" width="4" height="14" rx="1.2"/></svg>',
    download: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4v11"/><path d="m7 11 5 5 5-5"/><path d="M5 20h14"/></svg>',
  };

  const state = {
    sessionId: sessionStorage.getItem("talkme_session") || null,
    settings: null,
    status: null,
    devices: null,
    transcript: [],
    busy: false,
    recording: false,
    startingRecording: false,
    mediaRecorder: null,
    stream: null,
    chunks: [],
    recordMime: "audio/webm",
    recordTimer: null,
    recordStartedAt: 0,
    autoplay: localStorage.getItem("talkme_autoplay") !== "0",
    previewPlayer: null,
  };

  const messagesEl = $("messages");
  const EMPTY_HTML = $("empty-state").outerHTML;

  // ------------------------------------------------------------- helpers

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  async function api(path, options = {}) {
    const opts = Object.assign({}, options);
    if (opts.body && !(opts.body instanceof FormData)) {
      opts.headers = Object.assign({}, opts.headers || {}, { "Content-Type": "application/json" });
    }
    const response = await fetch(path, opts);
    let data = null;
    try {
      data = await response.json();
    } catch (_err) {
      data = null;
    }
    if (!response.ok) {
      const message = (data && data.error) || `Request failed (${response.status})`;
      throw new Error(message);
    }
    return data || {};
  }

  function toast(message, kind = "info") {
    const region = $("toast-region");
    const node = el("div", `toast toast-${kind}`, message);
    region.append(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transition = "opacity 0.25s ease";
      setTimeout(() => node.remove(), 260);
    }, kind === "error" ? 5200 : 3200);
  }

  function countWords(text) {
    return (text || "").trim().split(/\s+/).filter(Boolean).length;
  }

  function formatTime(seconds) {
    if (!isFinite(seconds) || seconds < 0) seconds = 0;
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${String(secs).padStart(2, "0")}`;
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function setPage(name, updateUrl = true) {
    const pageName = ["chat", "voice", "setup"].includes(name) ? name : "chat";
    document.querySelectorAll("[data-page]").forEach((page) => {
      const active = page.dataset.page === pageName;
      page.hidden = !active;
      page.classList.toggle("active", active);
    });
    document.querySelectorAll("[data-page-target]").forEach((tab) => {
      const active = tab.dataset.pageTarget === pageName;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
      tab.tabIndex = active ? 0 : -1;
    });
    if (updateUrl && window.location.hash !== `#${pageName}`) {
      window.history.replaceState(null, "", `#${pageName}`);
    }
    if (pageName === "chat") scrollToBottom();
  }

  function saveTranscript() {
    try {
      sessionStorage.setItem("talkme_transcript", JSON.stringify(state.transcript.slice(-40)));
    } catch (_err) {
      /* storage may be unavailable */
    }
  }

  // -------------------------------------------------------------- players

  function createPlayer(src, options = {}) {
    const wrap = el("div", "player");
    const btn = el("button", "player-btn");
    btn.type = "button";
    btn.innerHTML = ICONS.play;
    btn.setAttribute("aria-label", "Play audio");

    const range = document.createElement("input");
    range.type = "range";
    range.className = "player-progress";
    range.min = "0";
    range.max = "1000";
    range.value = "0";
    range.setAttribute("aria-label", "Playback position");

    const time = el("span", "player-time", "0:00 / 0:00");

    const link = el("a", "player-download");
    link.href = src;
    link.download = options.downloadName || "talkme-answer.wav";
    link.title = "Download WAV";
    link.setAttribute("aria-label", "Download WAV");
    link.innerHTML = ICONS.download;

    const audio = new Audio();
    audio.preload = "metadata";
    audio.src = src;

    let seeking = false;
    const paint = () => {
      time.textContent = `${formatTime(audio.currentTime)} / ${formatTime(audio.duration)}`;
      const pct = audio.duration ? Math.min(100, (audio.currentTime / audio.duration) * 100) : 0;
      range.style.setProperty("--pct", `${pct}%`);
    };
    const syncButton = () => {
      btn.innerHTML = audio.paused ? ICONS.play : ICONS.pause;
      btn.setAttribute("aria-label", audio.paused ? "Play audio" : "Pause audio");
    };

    btn.addEventListener("click", () => {
      if (audio.paused) {
        audio.play().catch(() => toast("Playback was blocked by the browser.", "error"));
      } else {
        audio.pause();
      }
    });
    audio.addEventListener("loadedmetadata", paint);
    audio.addEventListener("timeupdate", () => {
      if (!seeking && audio.duration) {
        range.value = String(Math.round((audio.currentTime / audio.duration) * 1000));
      }
      paint();
    });
    range.addEventListener("input", () => {
      seeking = true;
      if (audio.duration) {
        audio.currentTime = (Number(range.value) / 1000) * audio.duration;
      }
      paint();
    });
    range.addEventListener("change", () => {
      seeking = false;
    });
    audio.addEventListener("play", syncButton);
    audio.addEventListener("pause", syncButton);
    audio.addEventListener("ended", () => {
      syncButton();
      range.value = "0";
      paint();
    });
    audio.addEventListener("error", () => {
      time.textContent = "audio unavailable";
      btn.disabled = true;
    });

    wrap.append(btn, range, time, link);
    if (options.autoplay) {
      audio.play().then(syncButton).catch(() => syncButton());
    }
    return { el: wrap, audio, syncButton };
  }

  // ------------------------------------------------------------- messages

  function turnLabel(role) {
    const label = el("p", "turn-label");
    if (role === "user") {
      label.textContent = "You";
    } else {
      const spark = el("span", "turn-spark");
      spark.setAttribute("aria-hidden", "true");
      label.append(spark, document.createTextNode("TalkMe"));
    }
    return label;
  }

  function buildMeta(entry) {
    const parts = [];
    const meta = entry.meta || {};
    if (typeof meta.llm_ms === "number") {
      parts.push(`${(meta.llm_ms / 1000).toFixed(1)}s reply`);
    }
    if (entry.audioUrl && typeof meta.tts_ms === "number") {
      parts.push(meta.cache_hit ? "voice cached" : `${(meta.tts_ms / 1000).toFixed(1)}s voice`);
    }
    if (typeof meta.speed === "number") {
      parts.push(`${formatSpeed(meta.speed)} ${meta.mode}`);
    }
    if (entry.text) {
      parts.push(`${countWords(entry.text)} words`);
    }
    if (entry.audioError) {
      parts.push(`voice failed: ${entry.audioError}`);
    }
    if (!parts.length) return null;

    const row = el("div", "turn-meta");
    parts.forEach((part, index) => {
      if (index) row.append(el("span", "", "·"));
      row.append(el("span", part.startsWith("voice failed") ? "warn" : "", part));
    });
    return row;
  }

  function pushEntry(entry, options = {}) {
    const persist = options.persist !== false;
    const empty = messagesEl.querySelector("#empty-state");
    if (empty) empty.remove();

    const article = el(
      "article",
      `turn ${entry.role === "user" ? "turn-user" : "turn-ai"}${entry.error ? " turn-error" : ""}`
    );
    article.append(turnLabel(entry.role));
    article.append(el("p", "turn-text", entry.text));

    if (entry.role === "ai" && entry.audioUrl) {
      const player = createPlayer(entry.audioUrl, { autoplay: Boolean(options.autoplay) });
      article.append(player.el);
    }
    if (entry.role === "ai") {
      const meta = buildMeta(entry);
      if (meta) article.append(meta);
    }

    messagesEl.append(article);
    if (persist) {
      state.transcript.push(entry);
      saveTranscript();
    }
    scrollToBottom();
    return article;
  }

  function appendPending() {
    const empty = messagesEl.querySelector("#empty-state");
    if (empty) empty.remove();
    const article = el("article", "turn turn-ai");
    article.append(turnLabel("ai"));
    const pending = el("div", "turn-pending");
    const typing = el("span", "typing");
    typing.setAttribute("aria-hidden", "true");
    typing.append(document.createElement("span"), document.createElement("span"), document.createElement("span"));
    pending.append(typing, el("span", "", "Thinking…"));
    article.append(pending);
    messagesEl.append(article);
    scrollToBottom();
    return article;
  }

  function restoreTranscript() {
    let saved = [];
    try {
      saved = JSON.parse(sessionStorage.getItem("talkme_transcript") || "[]");
    } catch (_err) {
      saved = [];
    }
    if (!Array.isArray(saved)) saved = [];
    state.transcript = saved.filter(
      (item) => item && (item.role === "user" || item.role === "ai") && typeof item.text === "string"
    );
    state.transcript.forEach((entry) => pushEntry(entry, { persist: false }));
  }

  function resetTranscriptView() {
    messagesEl.innerHTML = EMPTY_HTML;
    state.transcript = [];
    saveTranscript();
  }

  function updateMemoryHint(turns) {
    const hint = $("memory-hint");
    const settings = state.settings;
    if (!settings) return;
    if (settings.history_turns <= 0) {
      hint.textContent = "Memory is off — each question stands alone.";
      return;
    }
    const plural = settings.history_turns === 1 ? "" : "s";
    if (typeof turns === "number") {
      hint.textContent = `Context: ${turns} of ${settings.history_turns} remembered turn${plural}.`;
    } else {
      hint.textContent = `Follow-up questions remember the last ${settings.history_turns} turns.`;
    }
  }

  function setBusy(busy) {
    state.busy = busy;
    $("send-btn").disabled = busy;
    if (!state.recording && !state.startingRecording) {
      $("record-btn").disabled = busy;
    }
    const label = $("send-btn").querySelector("span");
    if (label) label.textContent = busy ? "Thinking…" : "Ask";
  }

  async function ask(rawMessage) {
    const text = (rawMessage || "").trim();
    if (!text || state.busy) return;

    const input = $("composer-input");
    input.value = "";
    autoResize(input);
    setBusy(true);
    pushEntry({ role: "user", text });
    const pending = appendPending();

    try {
      const data = await api("/api/chat", {
        method: "POST",
        body: JSON.stringify({ message: text, session_id: state.sessionId, speak: true }),
      });
      if (data.session_id) {
        state.sessionId = data.session_id;
        sessionStorage.setItem("talkme_session", data.session_id);
      }
      pending.remove();
      pushEntry(
        {
          role: "ai",
          text: data.answer,
          audioUrl: data.audio_url,
          audioError: data.audio_error,
          meta: data.meta,
        },
        { autoplay: state.autoplay }
      );
      if (typeof data.turns === "number") updateMemoryHint(data.turns);
      if (data.audio_error) {
        toast(`Answer shown, but the voice failed: ${data.audio_error}`, "error");
      }
    } catch (err) {
      pending.remove();
      pushEntry({ role: "ai", text: err.message || "The request failed.", error: true });
    } finally {
      setBusy(false);
      input.focus();
    }
  }

  // ------------------------------------------------------------- settings

  function initLanguages() {
    const select = $("lang-select");
    select.replaceChildren();
    LANGUAGES.forEach((lang) => {
      const option = el("option", "", lang.label);
      option.value = lang.code;
      select.append(option);
    });
  }

  function ensureLanguageOption(code) {
    const select = $("lang-select");
    if (![...select.options].some((option) => option.value === code)) {
      const option = el("option", "", code.toUpperCase());
      option.value = code;
      select.append(option);
    }
  }

  function moodFor(speed) {
    const value = Number(speed);
    if (value < 0.35) return "very slow · savour every word";
    if (value < 0.75) return "slow & deliberate";
    if (value < 1.25) return "natural pace";
    if (value < 2.5) return "quick & clear";
    if (value < 3.5) return "fast playback";
    return "maximum speed";
  }

  function formatSpeed(speed) {
    const value = Number(speed);
    const display = Number.isInteger(value) ? String(value) : String(Number(value.toFixed(2)));
    return `${display}×`;
  }

  function paintSpeed(speed) {
    const value = Number(speed);
    $("speed-slider").value = String(value);
    $("speed-value").textContent = formatSpeed(value);
    $("speed-mood").textContent = moodFor(value);
    document.querySelectorAll("#speed-presets .speed-option").forEach((button) => {
      const preset = Number(button.dataset.speed);
      button.classList.toggle("active", Math.abs(preset - value) < 0.001);
      button.setAttribute("aria-pressed", Math.abs(preset - value) < 0.001 ? "true" : "false");
    });
  }

  function populateModels() {
    const select = $("model-select");
    if (!select) return;
    const requested = (state.settings && state.settings.model) || "auto";
    const models = (state.status && state.status.models) || [];
    select.replaceChildren();
    const auto = el("option", "", "Auto — best local model");
    auto.value = "auto";
    select.append(auto);
    models.forEach((name) => {
      const option = el("option", "", name);
      option.value = name;
      select.append(option);
    });
    if (requested !== "auto" && !models.includes(requested)) {
      const option = el("option", "", `${requested} (not detected)`);
      option.value = requested;
      select.append(option);
    }
    select.value = requested;
  }

  function paintModelInfo() {
    const info = $("model-info");
    const status = state.status;
    if (!status) {
      info.textContent = "Checking your local models…";
      info.classList.remove("offline");
      return;
    }
    if (status.configured) {
      const provider = status.provider === "ollama" ? "Ollama on this machine" : status.provider;
      const count = (status.models || []).length;
      const suffix = count > 0 ? ` · ${count} model${count === 1 ? "" : "s"} ready` : " · no key needed";
      info.textContent = `${provider} · ${status.active_model}${suffix}`;
      info.classList.remove("offline");
    } else {
      info.textContent = status.llm_error || "No local model found. Start Ollama to chat.";
      info.classList.add("offline");
    }
  }

  function setStatusPill(status) {
    const pill = $("llm-pill");
    const text = $("llm-pill-text");
    if (status && status.configured) {
      pill.className = "statusline status-ok";
      const provider = status.provider === "ollama" ? "local" : status.provider;
      text.textContent = `${provider} · ${status.active_model}`;
      pill.title = `Connected to ${status.active_model} via ${status.provider}`;
    } else {
      pill.className = "statusline status-off";
      text.textContent = "local model offline";
      pill.title = (status && status.llm_error) || "Start Ollama, then reload";
    }
  }

  function applySettings(settings) {
    state.settings = settings;

    paintSpeed(settings.speed);

    document.querySelectorAll("#mode-group button").forEach((button) => {
      button.setAttribute("aria-checked", button.dataset.mode === settings.tts_mode ? "true" : "false");
    });

    ensureLanguageOption(settings.tts_lang);
    $("lang-select").value = settings.tts_lang;
    $("max-words-input").value = String(settings.max_words);

    populateModels();
    $("stt-select").value = settings.stt_backend || "google";
    $("prompt-input").value = settings.system_prompt || "";
    $("max-seconds-input").value = String(settings.max_seconds);
    $("history-turns-input").value = String(settings.history_turns);
    $("cache-toggle").checked = Boolean(settings.cache_enabled);

    const chip = $("budget-chip");
    chip.textContent = `up to ${settings.effective_max_words} words at this pace`;
    chip.title = settings.max_seconds > 0
      ? `Word cap for ${settings.max_seconds}s of speech at ${formatSpeed(settings.speed)}`
      : "Word cap (spoken-time budget disabled)";

    updateMemoryHint();
    paintModelInfo();
    if (state.devices) renderDevices();
  }

  async function loadSettings() {
    const settings = await api("/api/settings");
    applySettings(settings);
  }

  async function loadStatus() {
    try {
      const status = await api("/api/status");
      state.status = status;
      setStatusPill(status);
      paintModelInfo();
      populateModels();
    } catch (_err) {
      state.status = null;
      const pill = $("llm-pill");
      pill.className = "statusline status-off";
      $("llm-pill-text").textContent = "server offline";
      paintModelInfo();
    }
  }

  async function updateSetting(changes, options = {}) {
    try {
      const body = Object.assign({}, changes);
      if (options.persist) body.persist = true;
      const updated = await api("/api/settings", { method: "PUT", body: JSON.stringify(body) });
      applySettings(updated);
      if (Object.prototype.hasOwnProperty.call(changes, "model")) {
        await loadStatus();
      }
      return updated;
    } catch (err) {
      toast(err.message || "Could not save that setting.", "error");
      try {
        await loadSettings();
      } catch (_err) {
        /* ignore */
      }
      return null;
    }
  }

  // -------------------------------------------------------------- preview

  async function runPreview() {
    const text = $("preview-text").value.trim();
    if (!text) {
      toast("Type something to speak first.", "error");
      return;
    }
    const button = $("preview-btn");
    const original = button.innerHTML;
    button.disabled = true;
    button.textContent = "Rendering…";
    try {
      const settings = state.settings || {};
      const data = await api("/api/speak", {
        method: "POST",
        body: JSON.stringify({ text, speed: settings.speed, mode: settings.tts_mode }),
      });
      if (state.previewPlayer) state.previewPlayer.audio.pause();
      const holder = $("preview-player");
      holder.replaceChildren();
      state.previewPlayer = createPlayer(data.audio_url, {
        autoplay: true,
        downloadName: `talkme-preview-${data.mode}-${formatSpeed(data.speed).replace("×", "x")}.wav`,
      });
      holder.append(state.previewPlayer.el);
      $("preview-result").classList.remove("hidden");
      const timing = data.cache_hit ? "from cache" : `rendered in ${(data.tts_ms / 1000).toFixed(1)}s`;
      $("preview-meta").textContent =
        `${Number(data.audio_seconds).toFixed(1)}s of speech · ${formatSpeed(data.speed)} ${data.mode} · ${timing}`;
      const download = $("preview-download");
      download.href = data.audio_url;
      download.download = `talkme-preview-${data.mode}-${formatSpeed(data.speed).replace("×", "x")}.wav`;
      download.classList.remove("hidden");
    } catch (err) {
      toast(err.message || "Preview failed.", "error");
    } finally {
      button.disabled = false;
      button.innerHTML = original;
    }
  }

  // -------------------------------------------------------------- devices

  function renderDevices() {
    const container = $("devices-list");
    container.replaceChildren();
    const data = state.devices;
    if (!data || !Array.isArray(data.devices) || !data.devices.length) {
      container.append(el("p", "hint", "No audio devices found by PortAudio."));
      return;
    }
    const settings = state.settings || {};

    const addGroup = (title, kind) => {
      container.append(el("div", "device-group-title", title));
      let shown = 0;
      data.devices.forEach((device) => {
        const usable = kind === "input" ? device.is_input : device.is_output;
        if (!usable) return;
        shown += 1;
        const selected = kind === "input"
          ? settings.input_device === device.index
          : settings.output_device === device.index;
        const isDefault = kind === "input" ? device.is_default_input : device.is_default_output;

        const row = el("div", `device-row${selected ? " selected" : ""}`);
        const info = el("div", "device-info");
        const name = el("div", "device-name", `[${device.index}] ${device.name}`);
        name.title = device.name;
        const sub = el(
          "div",
          "device-sub",
          `${device.hostapi} · ${Math.round(device.default_samplerate)} Hz${isDefault ? " · system default" : ""}`
        );
        info.append(name, sub);

        const button = el("button", "linkbtn device-action");
        button.type = "button";
        if (selected) {
          button.textContent = "In use";
          button.disabled = true;
        } else {
          button.textContent = kind === "input" ? "Use for mic" : "Use for speaker";
          button.addEventListener("click", async () => {
            button.disabled = true;
            button.textContent = "Saving…";
            const key = kind === "input" ? "input_device" : "output_device";
            const updated = await updateSetting({ [key]: device.index }, { persist: true });
            if (updated) {
              toast(`Saved ${kind} device [${device.index}] to .env`, "ok");
              renderDevices();
            }
          });
        }
        row.append(info, button);
        container.append(row);
      });
      if (!shown) container.append(el("p", "hint", `No ${kind} devices.`));
    };

    addGroup("Input", "input");
    addGroup("Output", "output");
    container.append(
      el("p", "hint", "No selection means the system default. Picking a device saves it to .env for the desktop app.")
    );
  }

  async function loadDevices() {
    const container = $("devices-list");
    container.replaceChildren(el("p", "hint", "Looking for audio devices…"));
    try {
      state.devices = await api("/api/devices");
    } catch (err) {
      container.replaceChildren(el("p", "hint", err.message || "Could not list audio devices."));
      return;
    }
    renderDevices();
  }

  // ------------------------------------------------------------ self-check

  async function runSelfCheck() {
    const modal = $("selfcheck-modal");
    const body = $("selfcheck-body");
    modal.classList.remove("hidden");
    body.replaceChildren(el("p", "hint", "Running checks…"));
    try {
      const data = await api("/api/check");
      body.replaceChildren();
      (data.checks || []).forEach((check) => {
        const row = el("div", `check-row ${check.ok ? "ok" : "fail"}`);
        const icon = el("span", "check-icon", check.ok ? "✓" : "✗");
        const name = el("span", "check-name", check.name);
        const detail = el("span", "check-detail", check.detail || "");
        row.append(icon, name, detail);
        body.append(row);
      });
      if (!(data.checks || []).length) body.append(el("p", "hint", "No checks returned."));
    } catch (err) {
      body.replaceChildren(el("p", "hint", err.message || "Self-check failed."));
    }
  }

  function closeSelfCheck() {
    $("selfcheck-modal").classList.add("hidden");
  }

  // ------------------------------------------------------------- recording

  function setRecordingUI(active) {
    const button = $("record-btn");
    const label = $("record-label");
    button.classList.toggle("recording", active);
    button.setAttribute("aria-pressed", active ? "true" : "false");
    label.textContent = active ? "Stop" : "Talk";
    button.title = active ? "Click to finish recording" : "Click to start recording";
  }

  async function startRecording() {
    if (state.recording || state.startingRecording || state.busy) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
      toast("Recording is not supported in this browser. Please type instead.", "error");
      return;
    }
    state.startingRecording = true;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (_err) {
      state.startingRecording = false;
      toast("Microphone permission was denied or no microphone is available.", "error");
      return;
    }

    const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];
    const mimeType = candidates.find((type) => MediaRecorder.isTypeSupported(type)) || "";
    let recorder;
    try {
      recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    } catch (err) {
      stream.getTracks().forEach((track) => track.stop());
      state.startingRecording = false;
      toast(`Could not start recording: ${err.message}`, "error");
      return;
    }

    state.startingRecording = false;
    state.stream = stream;
    state.mediaRecorder = recorder;
    state.chunks = [];
    state.recordMime = recorder.mimeType || mimeType || "audio/webm";
    state.recording = true;
    state.recordStartedAt = Date.now();

    recorder.addEventListener("dataavailable", (event) => {
      if (event.data && event.data.size > 0) state.chunks.push(event.data);
    });
    recorder.addEventListener("stop", onRecordingStop, { once: true });
    recorder.start();
    setRecordingUI(true);
    $("record-btn").disabled = false;

    state.recordTimer = setInterval(() => {
      const secs = Math.floor((Date.now() - state.recordStartedAt) / 1000);
      $("record-label").textContent = `Stop 0:${String(secs).padStart(2, "0")}`;
      if (secs >= 59) stopRecording();
    }, 250);
  }

  function stopRecording() {
    if (!state.recording || !state.mediaRecorder) return;
    state.recording = false;
    if (state.recordTimer) {
      clearInterval(state.recordTimer);
      state.recordTimer = null;
    }
    try {
      if (state.mediaRecorder.state !== "inactive") {
        state.mediaRecorder.stop();
      } else {
        onRecordingStop();
      }
    } catch (_err) {
      onRecordingStop();
    }
  }

  async function onRecordingStop() {
    const blob = new Blob(state.chunks, { type: state.recordMime || "audio/webm" });
    state.chunks = [];
    if (state.stream) {
      state.stream.getTracks().forEach((track) => track.stop());
      state.stream = null;
    }
    state.mediaRecorder = null;
    setRecordingUI(false);

    if (!blob.size) {
      toast("Nothing was recorded.", "error");
      return;
    }

    const mime = blob.type || "audio/webm";
    const ext = mime.includes("mp4") ? ".mp4" : mime.includes("ogg") ? ".ogg" : mime.includes("wav") ? ".wav" : ".webm";
    const button = $("record-btn");
    button.disabled = true;
    $("record-label").textContent = "Transcribing…";

    try {
      const form = new FormData();
      form.append("audio", blob, `recording${ext}`);
      const data = await api("/api/transcribe", { method: "POST", body: form });
      if (data.text) {
        await ask(data.text);
      } else {
        toast(data.detail || "I did not catch that. Please try again.", "error");
      }
    } catch (err) {
      toast(err.message || "Transcription failed.", "error");
    } finally {
      if (!state.busy) button.disabled = false;
      setRecordingUI(false);
    }
  }

  // ------------------------------------------------------------- bindings

  function autoResize(textarea) {
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 150)}px`;
  }

  function bindEvents() {
    document.querySelectorAll("[data-page-target]").forEach((tab) => {
      tab.addEventListener("click", () => setPage(tab.dataset.pageTarget));
      tab.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const tabs = [...document.querySelectorAll("[data-page-target]")];
        const current = tabs.indexOf(tab);
        const next = event.key === "Home" ? 0
          : event.key === "End" ? tabs.length - 1
          : (current + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        tabs[next].focus();
        setPage(tabs[next].dataset.pageTarget);
      });
    });
    document.querySelectorAll("[data-page-link]").forEach((link) => {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        setPage(link.dataset.pageLink);
      });
    });
    window.addEventListener("hashchange", () => setPage(window.location.hash.slice(1), false));

    const input = $("composer-input");
    $("composer").addEventListener("submit", (event) => {
      event.preventDefault();
      ask(input.value);
    });
    input.addEventListener("input", () => autoResize(input));
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        ask(input.value);
      }
    });

    $("record-btn").addEventListener("click", () => {
      if (state.recording) stopRecording();
      else startRecording();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && state.recording) stopRecording();
      if (event.key === "Escape" && !$("selfcheck-modal").classList.contains("hidden")) closeSelfCheck();
    });

    messagesEl.addEventListener("click", (event) => {
      const suggestion = event.target.closest("[data-suggestion]");
      if (!suggestion || state.busy) return;
      ask(suggestion.dataset.suggestion);
    });

    const autoplay = $("autoplay-toggle");
    autoplay.checked = state.autoplay;
    autoplay.addEventListener("change", () => {
      state.autoplay = autoplay.checked;
      localStorage.setItem("talkme_autoplay", state.autoplay ? "1" : "0");
    });

    $("new-chat-btn").addEventListener("click", async () => {
      if (state.busy) return;
      try {
        if (state.sessionId) {
          await api("/api/reset", {
            method: "POST",
            body: JSON.stringify({ session_id: state.sessionId }),
          });
        }
      } catch (_err) {
        /* a new session id is created server-side anyway */
      }
      state.sessionId = null;
      sessionStorage.removeItem("talkme_session");
      resetTranscriptView();
      updateMemoryHint(0);
      toast("Started a new conversation.", "ok");
    });

    const speedSlider = $("speed-slider");
    speedSlider.addEventListener("input", () => paintSpeed(speedSlider.value));
    speedSlider.addEventListener("change", () => {
      updateSetting({ speed: Number(speedSlider.value) });
    });
    document.querySelectorAll("#speed-presets .speed-option").forEach((button) => {
      button.addEventListener("click", () => {
        const speed = Number(button.dataset.speed);
        paintSpeed(speed);
        updateSetting({ speed });
      });
    });

    document.querySelectorAll("#mode-group button").forEach((button) => {
      button.addEventListener("click", () => {
        document.querySelectorAll("#mode-group button").forEach((other) => {
          other.setAttribute("aria-checked", other === button ? "true" : "false");
        });
        updateSetting({ tts_mode: button.dataset.mode });
      });
    });

    $("lang-select").addEventListener("change", () => {
      const code = $("lang-select").value;
      const lang = LANGUAGES.find((item) => item.code === code);
      updateSetting({ tts_lang: code, stt_lang: lang ? lang.stt : code });
    });

    $("max-words-input").addEventListener("change", () => {
      const value = Math.max(3, Math.min(80, Math.round(Number($("max-words-input").value) || 20)));
      updateSetting({ max_words: value });
    });
    $("model-select").addEventListener("change", async () => {
      const updated = await updateSetting({ model: $("model-select").value });
      if (updated && state.status) {
        setStatusPill(state.status);
      }
    });
    $("stt-select").addEventListener("change", () => {
      updateSetting({ stt_backend: $("stt-select").value });
    });
    $("prompt-input").addEventListener("change", () => {
      updateSetting({ system_prompt: $("prompt-input").value });
    });
    $("max-seconds-input").addEventListener("change", () => {
      const value = Math.max(0, Math.min(300, Number($("max-seconds-input").value) || 0));
      updateSetting({ max_seconds: value });
    });
    $("history-turns-input").addEventListener("change", () => {
      const value = Math.max(0, Math.min(20, Math.round(Number($("history-turns-input").value) || 0)));
      updateSetting({ history_turns: value });
    });
    $("cache-toggle").addEventListener("change", () => {
      updateSetting({ cache_enabled: $("cache-toggle").checked });
    });

    $("save-settings-btn").addEventListener("click", async () => {
      const settings = state.settings;
      if (!settings) return;
      const hint = $("save-hint");
      hint.textContent = "Saving…";
      const payload = {
        speed: settings.speed,
        tts_mode: settings.tts_mode,
        tts_lang: settings.tts_lang,
        stt_lang: settings.stt_lang,
        stt_backend: settings.stt_backend,
        model: settings.model,
        system_prompt: settings.system_prompt,
        max_words: settings.max_words,
        max_seconds: settings.max_seconds,
        history_turns: settings.history_turns,
        history_words: settings.history_words,
        cache_enabled: settings.cache_enabled,
        input_device: settings.input_device,
        output_device: settings.output_device,
        persist: true,
      };
      try {
        const updated = await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
        applySettings(updated);
        hint.textContent = "Saved";
        toast("Settings saved to .env for next launch.", "ok");
      } catch (err) {
        hint.textContent = "";
        toast(err.message || "Could not save .env.", "error");
      }
    });

    $("preview-btn").addEventListener("click", runPreview);
    $("devices-btn").addEventListener("click", loadDevices);
    $("check-btn").addEventListener("click", runSelfCheck);
    $("selfcheck-close").addEventListener("click", closeSelfCheck);
    $("selfcheck-modal").addEventListener("click", (event) => {
      if (event.target === $("selfcheck-modal")) closeSelfCheck();
    });
  }

  async function init() {
    initLanguages();
    bindEvents();
    setPage(window.location.hash.slice(1) || "chat", false);
    restoreTranscript();
    await Promise.all([loadStatus(), loadSettings().catch((err) => {
      toast(err.message || "Could not load settings from the server.", "error");
    })]);
    paintModelInfo();
    populateModels();
    if (!state.transcript.length) updateMemoryHint();
  }

  init();
})();
