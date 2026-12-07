// Frontend for the local voice agent. Talks only to this same-origin Flask
// server (server.py); the server is the only thing that talks to Ollama,
// Whisper and Piper. No external requests are made from here.
(() => {
  "use strict";

  const el = {
    statusDot: document.getElementById("status-dot"),
    statusBanner: document.getElementById("status-banner"),
    messages: document.getElementById("messages"),
    emptyState: document.getElementById("empty-state"),
    attachmentTray: document.getElementById("attachment-tray"),
    fileInput: document.getElementById("file-input"),
    attachButton: document.getElementById("attach-button"),
    textInput: document.getElementById("text-input"),
    micButton: document.getElementById("mic-button"),
    sendButton: document.getElementById("send-button"),
    speakerToggle: document.getElementById("speaker-toggle"),
    newChatButton: document.getElementById("new-chat"),
  };

  const state = {
    pendingAttachments: [], // [{id, filename}]
    mediaRecorder: null,
    audioChunks: [],
    isRecording: false,
    isBusy: false, // a chat/voice request is in flight
    speakReply: localStorage.getItem("voice-agent-speak-reply") === "true",
  };

  // ---------- Setup ----------

  el.speakerToggle.setAttribute("aria-pressed", String(state.speakReply));

  function init() {
    refreshHealth();
    loadHistory();
    wireEvents();
    autosizeTextarea();
    setInterval(refreshHealth, 15000);
  }

  function wireEvents() {
    el.sendButton.addEventListener("click", handleSend);
    el.textInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    });
    el.textInput.addEventListener("input", () => {
      autosizeTextarea();
      updateSendButtonState();
    });

    el.attachButton.addEventListener("click", () => el.fileInput.click());
    el.fileInput.addEventListener("change", () => {
      const file = el.fileInput.files[0];
      if (file) uploadFile(file);
      el.fileInput.value = "";
    });

    el.micButton.addEventListener("click", toggleRecording);

    el.speakerToggle.addEventListener("click", () => {
      state.speakReply = !state.speakReply;
      localStorage.setItem("voice-agent-speak-reply", String(state.speakReply));
      el.speakerToggle.setAttribute("aria-pressed", String(state.speakReply));
    });

    el.newChatButton.addEventListener("click", startNewChat);
  }

  function autosizeTextarea() {
    el.textInput.style.height = "auto";
    el.textInput.style.height = Math.min(el.textInput.scrollHeight, 140) + "px";
  }

  function updateSendButtonState() {
    const hasText = el.textInput.value.trim().length > 0;
    const hasAttachments = state.pendingAttachments.length > 0;
    el.sendButton.disabled = state.isBusy || (!hasText && !hasAttachments);
  }

  // ---------- Health / status ----------

  async function refreshHealth() {
    try {
      const res = await fetch("/api/health");
      const data = await res.json();
      applyHealth(data);
    } catch {
      setStatusDot("error", "Can't reach the local server.");
    }
  }

  function applyHealth(data) {
    if (!data.ollama_connected) {
      setStatusDot("error", "Ollama is not reachable");
      showBanner("Can't reach Ollama at localhost:11434. Run \"ollama serve\" in a terminal, then reload this page.");
      return;
    }
    if (data.whisper_status === "error") {
      setStatusDot("warn", "Voice input unavailable: " + data.whisper_error);
      showBanner("Speech-to-text failed to load: " + data.whisper_error + ". Typed chat still works.");
      return;
    }
    if (data.whisper_status === "loading") {
      setStatusDot("warn", "Speech-to-text is still loading");
      hideBanner();
      return;
    }
    setStatusDot("ok", "Connected to local model");
    hideBanner();
  }

  function setStatusDot(kind, title) {
    el.statusDot.className = "dot " + kind;
    el.statusDot.title = title;
  }

  function showBanner(text) {
    el.statusBanner.textContent = text;
    el.statusBanner.hidden = false;
  }

  function hideBanner() {
    el.statusBanner.hidden = true;
  }

  // ---------- History ----------

  async function loadHistory() {
    try {
      const res = await fetch("/api/history");
      const data = await res.json();
      if (data.length) {
        el.emptyState.remove();
        data.forEach((m) => appendMessageRow(m.role, m.text, { tool: m.tool, attachments: m.attachments }));
      }
    } catch {
      // Non-fatal: the chat still works for this session, it just starts empty.
    }
  }

  async function startNewChat() {
    try {
      await fetch("/api/reset", { method: "POST" });
    } catch {
      // Even if the request fails, clear the visible chat so the person
      // isn't stuck looking at a stale conversation.
    }
    el.messages.innerHTML = "";
    el.messages.appendChild(el.emptyState);
  }

  // ---------- Rendering ----------

  function appendMessageRow(role, text, options = {}) {
    if (el.emptyState.isConnected) el.emptyState.remove();

    const row = document.createElement("div");
    row.className = "row " + role;

    const group = document.createElement("div");
    group.className = "bubble-group";

    if (options.attachments && options.attachments.length) {
      const note = document.createElement("div");
      note.className = "attachment-note";
      note.textContent = "📎 " + options.attachments.join(", ");
      group.appendChild(note);
    }

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    group.appendChild(bubble);

    if (options.tool) {
      const badge = document.createElement("div");
      badge.className = "tool-badge";
      const resultText = options.tool.result === null || options.tool.result === undefined
        ? "no result"
        : String(options.tool.result);
      badge.textContent = `used ${options.tool.name}(${options.tool.argument}) → ${resultText}`;
      group.appendChild(badge);
    }

    if (options.audioUrl) {
      group.appendChild(buildAudioReplay(options.audioUrl, options.autoplay));
    }

    row.appendChild(group);
    el.messages.appendChild(row);
    el.messages.scrollTop = el.messages.scrollHeight;
    return row;
  }

  function buildAudioReplay(url, autoplay) {
    const audio = new Audio(url);
    const button = document.createElement("button");
    button.className = "audio-replay";
    button.type = "button";
    button.innerHTML = "&#9658; Play reply";
    button.addEventListener("click", () => {
      audio.currentTime = 0;
      audio.play();
    });
    if (autoplay) audio.play().catch(() => {
      // Autoplay can be blocked before the person has interacted with the
      // page at all; they can still tap "Play reply" manually.
    });
    return button;
  }

  function showTypingIndicator() {
    const row = document.createElement("div");
    row.className = "row assistant";
    row.id = "typing-row";
    row.innerHTML = '<div class="bubble-group"><div class="bubble typing-indicator"><span></span><span></span><span></span></div></div>';
    el.messages.appendChild(row);
    el.messages.scrollTop = el.messages.scrollHeight;
  }

  function removeTypingIndicator() {
    document.getElementById("typing-row")?.remove();
  }

  function showError(text) {
    appendMessageRow("error", text);
  }

  // ---------- Attachments ----------

  async function uploadFile(file) {
    const formData = new FormData();
    formData.append("file", file);

    const chip = buildPendingChip(file.name, true);
    el.attachmentTray.hidden = false;
    el.attachmentTray.appendChild(chip);

    try {
      const res = await fetch("/api/upload", { method: "POST", body: formData });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Upload failed.");

      state.pendingAttachments.push({ id: data.attachment_id, filename: data.filename });
      chip.querySelector(".chip-label").textContent = data.filename + (data.truncated ? " (truncated)" : "");
      updateSendButtonState();
    } catch (err) {
      chip.remove();
      if (!el.attachmentTray.children.length) el.attachmentTray.hidden = true;
      showError(err.message);
    }
  }

  function buildPendingChip(filename, loading) {
    const chip = document.createElement("div");
    chip.className = "attachment-chip";
    chip.innerHTML = `<span class="chip-label">${loading ? "Reading " + filename + "..." : filename}</span>`;

    const removeButton = document.createElement("button");
    removeButton.type = "button";
    removeButton.setAttribute("aria-label", "Remove attachment");
    removeButton.textContent = "✕";
    removeButton.addEventListener("click", () => {
      state.pendingAttachments = state.pendingAttachments.filter((a) => a.filename !== filename);
      chip.remove();
      if (!el.attachmentTray.children.length) el.attachmentTray.hidden = true;
      updateSendButtonState();
    });
    chip.appendChild(removeButton);
    return chip;
  }

  function clearAttachmentTray() {
    state.pendingAttachments = [];
    el.attachmentTray.innerHTML = "";
    el.attachmentTray.hidden = true;
  }

  // ---------- Sending ----------

  async function handleSend() {
    const text = el.textInput.value.trim();
    const attachmentIds = state.pendingAttachments.map((a) => a.id);
    const attachmentNames = state.pendingAttachments.map((a) => a.filename);
    if (!text && !attachmentIds.length) return;

    appendMessageRow("user", text || "(file only)", { attachments: attachmentNames });
    el.textInput.value = "";
    autosizeTextarea();
    clearAttachmentTray();
    setBusy(true);
    showTypingIndicator();

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          attachment_ids: attachmentIds,
          speak_reply: state.speakReply,
        }),
      });
      const data = await res.json();
      removeTypingIndicator();
      if (!res.ok) throw new Error(data.error || "Something went wrong.");
      appendMessageRow("assistant", data.text, { tool: data.tool, audioUrl: data.audio_url, autoplay: false });
    } catch (err) {
      removeTypingIndicator();
      showError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function setBusy(busy) {
    state.isBusy = busy;
    updateSendButtonState();
  }

  // ---------- Voice recording ----------

  async function toggleRecording() {
    if (state.isRecording) {
      stopRecording();
      return;
    }
    await startRecording();
  }

  async function startRecording() {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      showError("Microphone access was denied. Enable it in your browser's site settings and reload the page.");
      return;
    }

    const mimeType = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"]
      .find((type) => window.MediaRecorder && MediaRecorder.isTypeSupported(type));
    if (!mimeType) {
      showError("This browser can't record audio. Try Chrome, Edge, or Firefox.");
      stream.getTracks().forEach((t) => t.stop());
      return;
    }

    state.audioChunks = [];
    state.mediaRecorder = new MediaRecorder(stream, { mimeType });
    state.mediaRecorder.ondataavailable = (e) => {
      if (e.data.size > 0) state.audioChunks.push(e.data);
    };
    state.mediaRecorder.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      sendRecording(new Blob(state.audioChunks, { type: mimeType }), mimeType);
    };

    state.mediaRecorder.start();
    state.isRecording = true;
    el.micButton.classList.add("recording");
    el.micButton.setAttribute("aria-pressed", "true");
    el.micButton.title = "Recording, tap to stop";
  }

  function stopRecording() {
    state.isRecording = false;
    el.micButton.classList.remove("recording");
    el.micButton.classList.add("processing");
    el.micButton.setAttribute("aria-pressed", "false");
    el.micButton.title = "Talk";
    state.mediaRecorder?.stop();
  }

  async function sendRecording(blob, mimeType) {
    const extension = mimeType.includes("mp4") ? "mp4" : "webm";
    const formData = new FormData();
    formData.append("audio", blob, `recording.${extension}`);

    setBusy(true);
    showTypingIndicator();

    try {
      const res = await fetch("/api/voice", { method: "POST", body: formData });
      const data = await res.json();
      removeTypingIndicator();
      if (!res.ok) throw new Error(data.error || "Something went wrong.");

      appendMessageRow("user", data.transcribed_text);
      appendMessageRow("assistant", data.text, { tool: data.tool, audioUrl: data.audio_url, autoplay: true });
    } catch (err) {
      removeTypingIndicator();
      showError(err.message);
    } finally {
      el.micButton.classList.remove("processing");
      setBusy(false);
    }
  }

  init();
})();
