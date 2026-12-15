"use strict";

const DEFAULTS = {
  grid_w: 64,
  grid_h: 64,
  margin_left: 0,
  margin_top: 0,
  margin_right: 0,
  margin_bottom: 0,
  start_col: 0,
  start_row: 0,
  sprite_cols: 4,
  sprite_rows: 4,
  frames: 4,
  columns: 0,
  gap_x: 0,
  gap_y: 0,
  fps: 8,
  sheet_columns: 0,
};

const STORAGE_KEY = "rm2sprite-gui-settings-v1";
const DIRECTION_STORAGE_KEY = "rm2sprite-gui-direction";
const ANIMATION_DIRECTIONS = [
  "forward",
  "reverse",
  "pingpong",
  "pingpong_reverse",
];

const state = {
  documents: [],
  currentDoc: null,
  pages: [],
  currentPage: null,
  pageImage: null,
  settings: { ...DEFAULTS },
  zoom: 0.5,
  animScale: 1,
  pageCacheBust: 0,
  layout: null,
  previewFrame: 0,
  animationDirection: "forward",
  animationStep: 0,
  playing: false,
  animationStart: 0,
  animationRequest: null,
};

const $ = (id) => document.getElementById(id);
const docListEl = $("docList");
const docCountEl = $("docCount");
const pageListEl = $("pageList");
const pageCountEl = $("pageCount");
const statusEl = $("status");
const pageCanvas = $("pageCanvas");
const emptyPageEl = $("emptyPage");
const pageViewport = $("pageViewport");
const pageInfoEl = $("pageInfo");
const zoomInput = $("zoom");
const zoomValueEl = $("zoomValue");
const frameStripEl = $("frameStrip");
const frameInfoEl = $("frameInfo");
const frameCounterEl = $("frameCounter");
const animInfoEl = $("animInfo");
const animCanvas = $("animCanvas");
const animScaleInput = $("animScale");
const animScaleValueEl = $("animScaleValue");
const playBtn = $("playBtn");
const hostInput = $("host");
const folderPathInput = $("folderPath");
const scaleInput = $("scale");
const docSearchInput = $("docSearch");
const exportBtn = $("exportBtn");
const exportFormatSelect = $("exportFormat");
const animationDirectionSelect = $("animationDirection");
const settingInputs = Array.from(document.querySelectorAll("[data-key]"));

function setStatus(message, isError = false) {
  statusEl.textContent = message;
  statusEl.classList.toggle("error", isError);
}

function loadSettings() {
  try {
    const stored = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
    for (const key of Object.keys(DEFAULTS)) {
      if (Number.isFinite(Number(stored[key]))) {
        state.settings[key] = Number(stored[key]);
      }
    }
    const storedDirection = localStorage.getItem(DIRECTION_STORAGE_KEY);
    if (ANIMATION_DIRECTIONS.includes(storedDirection)) {
      state.animationDirection = storedDirection;
    }
  } catch (_error) {
    // Use defaults if localStorage is not available.
  }
  for (const input of settingInputs) {
    const key = input.dataset.key;
    input.value = state.settings[key];
  }
  animationDirectionSelect.value = state.animationDirection;
}

function saveSettings() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state.settings));
  } catch (_error) {
    // Ignore storage errors.
  }
}

function saveDirection() {
  try {
    localStorage.setItem(DIRECTION_STORAGE_KEY, state.animationDirection);
  } catch (_error) {
    // Ignore storage errors.
  }
}

function numValue(key, fallback = 0) {
  const value = Number(state.settings[key]);
  return Number.isFinite(value) ? value : fallback;
}

function getConfig() {
  const config = {};
  for (const key of Object.keys(DEFAULTS)) {
    config[key] = numValue(key, DEFAULTS[key]);
  }
  config.fps = Math.min(60, Math.max(0.5, config.fps));
  config.frames = Math.max(1, Math.round(config.frames));
  config.columns = Math.max(0, Math.round(config.columns));
  config.sheet_columns = Math.max(0, Math.round(config.sheet_columns));
  config.direction = state.animationDirection;
  return config;
}

function animationSequence(frameCount, direction = state.animationDirection) {
  if (frameCount <= 0) return [];
  const forward = Array.from({ length: frameCount }, (_, index) => index);
  if (direction === "forward") return forward;
  if (direction === "reverse") return forward.slice().reverse();

  const base =
    direction === "pingpong_reverse" ? forward.slice().reverse() : forward;
  if (base.length <= 2) return base;
  return base.concat(base.slice(1, -1).reverse());
}

function computeLayout() {
  const image = state.pageImage;
  if (!image) return null;

  const cfg = getConfig();
  const pageW = image.naturalWidth;
  const pageH = image.naturalHeight;
  const gridW = Math.max(1, cfg.grid_w);
  const gridH = Math.max(1, cfg.grid_h);
  const marginLeft = cfg.margin_left;
  const marginTop = cfg.margin_top;
  const marginRight = cfg.margin_right;
  const marginBottom = cfg.margin_bottom;
  const gapX = Math.max(0, cfg.gap_x) * gridW;
  const gapY = Math.max(0, cfg.gap_y) * gridH;
  const spriteW = Math.max(1, Math.round(Math.max(0.1, cfg.sprite_cols) * gridW));
  const spriteH = Math.max(1, Math.round(Math.max(0.1, cfg.sprite_rows) * gridH));
  const startX = marginLeft + cfg.start_col * gridW;
  const startY = marginTop + cfg.start_row * gridH;

  let columns = Math.round(cfg.columns);
  if (columns <= 0) {
    const available = pageW - marginRight - startX + gapX;
    columns = Math.max(1, Math.floor(available / (spriteW + gapX)));
  }

  const frames = [];
  const count = Math.max(1, Math.round(cfg.frames));
  for (let index = 0; index < count; index += 1) {
    const col = index % columns;
    const row = Math.floor(index / columns);
    frames.push({
      index,
      x: Math.round(startX + col * (spriteW + gapX)),
      y: Math.round(startY + row * (spriteH + gapY)),
      w: spriteW,
      h: spriteH,
    });
  }

  return {
    pageW,
    pageH,
    gridW,
    gridH,
    marginLeft,
    marginTop,
    marginRight,
    marginBottom,
    gapX,
    gapY,
    startX,
    startY,
    spriteW,
    spriteH,
    columns,
    frames,
  };
}

function clampPreviewFrame() {
  if (!state.layout || state.layout.frames.length === 0) {
    state.previewFrame = 0;
    return;
  }
  state.previewFrame = Math.max(
    0,
    Math.min(state.previewFrame, state.layout.frames.length - 1),
  );
}

function refreshLayout() {
  state.layout = computeLayout();
  clampPreviewFrame();
  if (!state.layout || state.layout.frames.length === 0) {
    state.animationStep = 0;
    stopAnimation();
  } else {
    syncAnimationStepToFrame();
  }
}

function syncAnimationStepToFrame() {
  const count = state.layout ? state.layout.frames.length : 0;
  const sequence = animationSequence(count, state.animationDirection);
  if (sequence.length === 0) {
    state.animationStep = 0;
    return sequence;
  }
  if (sequence[state.animationStep] === state.previewFrame) {
    return sequence;
  }
  const step = sequence.indexOf(state.previewFrame);
  if (step < 0) {
    state.animationStep = 0;
    state.previewFrame = sequence[0];
  } else {
    state.animationStep = step;
  }
  return sequence;
}

function renderAll() {
  refreshLayout();
  renderPageImage();
  renderFrameStrip();
  updateInfoText();
  drawAnimation();
  updateFrameCounter();
  highlightFrameCard();
}

function initCanvasSize(canvas, width, height) {
  const w = Math.max(1, Math.round(width));
  const h = Math.max(1, Math.round(height));
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
}

function drawClipped(ctx, image, box, destX, destY, destW, destH) {
  const srcLeft = Math.max(0, box.x);
  const srcTop = Math.max(0, box.y);
  const srcRight = Math.min(image.naturalWidth, box.x + box.w);
  const srcBottom = Math.min(image.naturalHeight, box.y + box.h);
  if (srcRight <= srcLeft || srcBottom <= srcTop) return;

  const scaleX = destW / box.w;
  const scaleY = destH / box.h;
  ctx.drawImage(
    image,
    srcLeft,
    srcTop,
    srcRight - srcLeft,
    srcBottom - srcTop,
    destX + (srcLeft - box.x) * scaleX,
    destY + (srcTop - box.y) * scaleY,
    (srcRight - srcLeft) * scaleX,
    (srcBottom - srcTop) * scaleY,
  );
}

function isOutsidePage(box, layout) {
  return (
    box.x < 0 ||
    box.y < 0 ||
    box.x + box.w > layout.pageW ||
    box.y + box.h > layout.pageH
  );
}

function fitZoom() {
  const image = state.pageImage;
  if (!image) return;
  const availableW = Math.max(100, pageViewport.clientWidth - 30);
  const zoom = Math.min(1, availableW / image.naturalWidth);
  state.zoom = Math.max(0.05, Math.min(1, zoom));
  zoomInput.value = state.zoom.toFixed(2);
  zoomValueEl.textContent = `${Math.round(state.zoom * 100)}%`;
}

function renderPageImage() {
  const ctx = pageCanvas.getContext("2d");
  const image = state.pageImage;
  const layout = state.layout;

  if (!image) {
    pageCanvas.classList.add("hidden");
    emptyPageEl.classList.remove("hidden");
    emptyPageEl.textContent = state.currentPage
      ? "Loading page…"
      : "Select a notebook and page to start.";
    return;
  }

  pageCanvas.classList.remove("hidden");
  emptyPageEl.classList.add("hidden");

  const displayW = Math.max(1, Math.round(image.naturalWidth * state.zoom));
  const displayH = Math.max(1, Math.round(image.naturalHeight * state.zoom));
  initCanvasSize(pageCanvas, displayW, displayH);

  const scale = pageCanvas.width / layout.pageW;
  ctx.clearRect(0, 0, pageCanvas.width, pageCanvas.height);
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(image, 0, 0, pageCanvas.width, pageCanvas.height);

  // Dim the area outside the page margins.
  const contentLeft = layout.marginLeft * scale;
  const contentTop = layout.marginTop * scale;
  const contentRight = pageCanvas.width - layout.marginRight * scale;
  const contentBottom = pageCanvas.height - layout.marginBottom * scale;
  ctx.fillStyle = "rgba(15, 23, 42, 0.10)";
  if (contentTop > 0) {
    ctx.fillRect(0, 0, pageCanvas.width, Math.max(0, contentTop));
  }
  if (contentBottom < pageCanvas.height) {
    ctx.fillRect(
      0,
      Math.max(0, contentBottom),
      pageCanvas.width,
      pageCanvas.height - Math.max(0, contentBottom),
    );
  }
  if (contentLeft > 0) {
    ctx.fillRect(
      0,
      Math.max(0, contentTop),
      Math.max(0, contentLeft),
      Math.max(0, contentBottom - contentTop),
    );
  }
  if (contentRight < pageCanvas.width) {
    ctx.fillRect(
      Math.max(0, contentRight),
      Math.max(0, contentTop),
      pageCanvas.width - Math.max(0, contentRight),
      Math.max(0, contentBottom - contentTop),
    );
  }

  // Draw the content boundary.
  ctx.save();
  ctx.strokeStyle = "rgba(37, 99, 235, 0.55)";
  ctx.lineWidth = 1;
  ctx.setLineDash([5, 4]);
  ctx.strokeRect(
    contentLeft,
    contentTop,
    Math.max(0, contentRight - contentLeft),
    Math.max(0, contentBottom - contentTop),
  );
  ctx.restore();

  // Draw the grid from the content origin.
  ctx.save();
  ctx.strokeStyle = "rgba(37, 99, 235, 0.22)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  const maxGridX = Math.max(layout.pageW - layout.marginRight, layout.marginLeft);
  const maxGridY = Math.max(layout.pageH - layout.marginBottom, layout.marginTop);
  for (let x = layout.marginLeft; x <= maxGridX + 0.001; x += layout.gridW) {
    const px = Math.round(x * scale) + 0.5;
    ctx.moveTo(px, contentTop);
    ctx.lineTo(px, contentBottom);
  }
  for (let y = layout.marginTop; y <= maxGridY + 0.001; y += layout.gridH) {
    const py = Math.round(y * scale) + 0.5;
    ctx.moveTo(contentLeft, py);
    ctx.lineTo(contentRight, py);
  }
  ctx.stroke();
  ctx.restore();

  // Draw frame boxes.
  layout.frames.forEach((frame, index) => {
    const x = frame.x * scale;
    const y = frame.y * scale;
    const w = frame.w * scale;
    const h = frame.h * scale;
    const outside = isOutsidePage(frame, layout);
    const color = outside
      ? "#dc2626"
      : index === state.previewFrame
        ? "#2563eb"
        : "#f59e0b";

    ctx.save();
    ctx.fillStyle = outside
      ? "rgba(220, 38, 38, 0.08)"
      : index === state.previewFrame
        ? "rgba(37, 99, 235, 0.13)"
        : "rgba(245, 158, 11, 0.07)";
    ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = color;
    ctx.lineWidth = index === state.previewFrame ? 2 : 1.5;
    if (outside) ctx.setLineDash([5, 3]);
    ctx.strokeRect(x, y, w, h);
    ctx.restore();

    if (w >= 14 && h >= 12) {
      const label = String(index + 1);
      ctx.save();
      ctx.font = "bold 11px Inter, system-ui, sans-serif";
      const textWidth = ctx.measureText(label).width;
      ctx.fillStyle = color;
      ctx.fillRect(x + 2, y + 2, textWidth + 7, 15);
      ctx.fillStyle = "#ffffff";
      ctx.fillText(label, x + 5, y + 13);
      ctx.restore();
    }
  });
}

function renderFrameStrip() {
  frameStripEl.innerHTML = "";
  const image = state.pageImage;
  const layout = state.layout;
  if (!image || !layout) {
    frameStripEl.innerHTML =
      '<div class="empty-small">Cutouts appear here.</div>';
    return;
  }

  layout.frames.forEach((frame, index) => {
    const scale = Math.min(130 / frame.w, 110 / frame.h);
    const width = Math.max(1, Math.round(frame.w * scale));
    const height = Math.max(1, Math.round(frame.h * scale));

    const card = document.createElement("button");
    card.type = "button";
    card.className = "frame-card";
    card.dataset.index = String(index);
    if (index === state.previewFrame) card.classList.add("selected");
    if (isOutsidePage(frame, layout)) card.classList.add("outside");
    card.title = `Frame ${index + 1}: x=${frame.x}, y=${frame.y}, ${frame.w}×${frame.h}px`;

    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    drawClipped(ctx, image, frame, 0, 0, width, height);

    const label = document.createElement("span");
    label.textContent = String(index + 1);

    card.appendChild(canvas);
    card.appendChild(label);
    card.addEventListener("click", () => selectPreviewFrame(index));
    frameStripEl.appendChild(card);
  });
}

function selectPreviewFrame(index) {
  const count = state.layout ? state.layout.frames.length : 0;
  if (count === 0) return;
  stopAnimation();
  state.previewFrame = Math.max(0, Math.min(index, count - 1));
  const sequence = animationSequence(count, state.animationDirection);
  const step = sequence.indexOf(state.previewFrame);
  state.animationStep = step >= 0 ? step : 0;
  renderPageImage();
  drawAnimation();
  updateFrameCounter();
  highlightFrameCard();
}

function stepPreviewFrame(direction) {
  const count = state.layout ? state.layout.frames.length : 0;
  if (count === 0) return;
  stopAnimation();
  const sequence = syncAnimationStepToFrame();
  if (sequence.length === 0) return;
  state.animationStep =
    (state.animationStep + direction + sequence.length) % sequence.length;
  state.previewFrame = sequence[state.animationStep];
  renderAll();
}

function highlightFrameCard() {
  const cards = frameStripEl.querySelectorAll(".frame-card");
  cards.forEach((card, index) => {
    card.classList.toggle("selected", index === state.previewFrame);
  });
}

function updateInfoText() {
  const layout = state.layout;
  const image = state.pageImage;

  if (state.currentPage && image) {
    pageInfoEl.textContent = `Page ${state.currentPage.index} • ${image.naturalWidth} × ${image.naturalHeight} px`;
  } else {
    pageInfoEl.textContent = "";
  }

  if (layout && layout.frames.length > 0) {
    const cfg = getConfig();
    const count = layout.frames.length;
    frameInfoEl.textContent = `${count} frame${count === 1 ? "" : "s"} • ${layout.spriteW} × ${layout.spriteH} px • ${layout.columns} col${layout.columns === 1 ? "" : "s"}`;
    const duration = Math.round(1000 / cfg.fps);
    animInfoEl.textContent = `${cfg.fps} fps • ${duration} ms/frame`;
  } else {
    frameInfoEl.textContent = "";
    animInfoEl.textContent = "";
  }
}

function updateFrameCounter() {
  const count = state.layout ? state.layout.frames.length : 0;
  if (count === 0) {
    frameCounterEl.textContent = "0 / 0";
  } else {
    frameCounterEl.textContent = `${state.previewFrame + 1} / ${count}`;
  }
}

function drawAnimation() {
  const ctx = animCanvas.getContext("2d");
  const image = state.pageImage;
  const layout = state.layout;

  if (!image || !layout || layout.frames.length === 0) {
    initCanvasSize(animCanvas, 320, 200);
    ctx.clearRect(0, 0, animCanvas.width, animCanvas.height);
    return;
  }

  const frame = layout.frames[state.previewFrame] || layout.frames[0];
  const fitScale = Math.min(360 / frame.w, 280 / frame.h, 3);
  const scale = fitScale * state.animScale;
  const width = Math.max(1, Math.round(frame.w * scale));
  const height = Math.max(1, Math.round(frame.h * scale));
  initCanvasSize(animCanvas, width, height);
  ctx.clearRect(0, 0, animCanvas.width, animCanvas.height);
  ctx.imageSmoothingEnabled = true;
  drawClipped(ctx, image, frame, 0, 0, width, height);
}

function currentFps() {
  return Math.min(60, Math.max(0.5, numValue("fps", 8)));
}

function startAnimation() {
  if (state.playing) return;
  if (!state.layout || state.layout.frames.length === 0) return;
  const sequence = syncAnimationStepToFrame();
  if (sequence.length === 0) return;
  state.playing = true;
  playBtn.textContent = "Pause";
  const elapsed = (state.animationStep * 1000) / currentFps();
  state.animationStart = performance.now() - elapsed;
  state.animationRequest = requestAnimationFrame(animationTick);
}

function stopAnimation() {
  state.playing = false;
  playBtn.textContent = "Play";
  if (state.animationRequest !== null) {
    cancelAnimationFrame(state.animationRequest);
    state.animationRequest = null;
  }
}

function animationTick(timestamp) {
  if (!state.playing) return;
  const frames = state.layout ? state.layout.frames : [];
  if (frames.length === 0) {
    stopAnimation();
    return;
  }

  const sequence = animationSequence(frames.length, state.animationDirection);
  if (sequence.length === 0) {
    stopAnimation();
    return;
  }
  const elapsed = timestamp - state.animationStart;
  const step = Math.floor(elapsed / (1000 / currentFps())) % sequence.length;
  const frameIndex = sequence[step];
  state.animationStep = step;
  if (frameIndex !== state.previewFrame) {
    state.previewFrame = frameIndex;
    drawAnimation();
    updateFrameCounter();
    highlightFrameCard();
  }
  state.animationRequest = requestAnimationFrame(animationTick);
}

function renderDocList() {
  const query = docSearchInput.value.trim().toLowerCase();
  const docs = state.documents.filter(
    (doc) =>
      !query ||
      doc.path.toLowerCase().includes(query) ||
      doc.name.toLowerCase().includes(query),
  );
  docCountEl.textContent = state.documents.length
    ? `${docs.length} / ${state.documents.length}`
    : "";

  docListEl.innerHTML = "";
  if (docs.length === 0) {
    docListEl.innerHTML =
      '<div class="empty-small">No notebooks found.</div>';
    return;
  }

  for (const doc of docs) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "doc-item";
    if (state.currentDoc && state.currentDoc.id === doc.id) {
      button.classList.add("selected");
    }

    const name = document.createElement("span");
    name.className = "doc-name";
    name.textContent = doc.name;

    const path = document.createElement("span");
    path.className = "doc-path";
    path.textContent = doc.path === doc.name ? doc.id : doc.path;

    button.appendChild(name);
    button.appendChild(path);
    button.addEventListener("click", () => selectDocument(doc));
    docListEl.appendChild(button);
  }
}

async function fetchJson(url, options) {
  const response = await fetch(url, options);
  let data = {};
  try {
    data = await response.json();
  } catch (_error) {
    // Keep the response status as the error source when the body is not JSON.
  }
  if (!response.ok) {
    throw new Error(data.error || `Request failed (${response.status}).`);
  }
  return data;
}

async function refreshDocuments() {
  const button = $("refreshDocs");
  button.disabled = true;
  setStatus("Connecting to tablet…");
  try {
    const host = hostInput.value.trim() || "http://10.11.99.1";
    const folder = folderPathInput.value.trim().replace(/^\/+|\/+$/g, "");
    const data = await fetchJson(
      `/api/documents?host=${encodeURIComponent(host)}&path=${encodeURIComponent(folder)}`,
    );
    state.documents = data.documents || [];
    renderDocList();
    const where = folder ? ` in “${folder}/”` : "";
    setStatus(`Found ${state.documents.length} notebook${state.documents.length === 1 ? "" : "s"}${where}.`);
  } catch (error) {
    setStatus(error.message || "Could not load documents.", true);
  } finally {
    button.disabled = false;
  }
}

async function loadDocument(doc, options = {}) {
  const { force = false, pageIndex = null } = options;
  state.currentDoc = doc;

  if (pageIndex === null) {
    state.currentPage = null;
    state.pageImage = null;
    state.pages = [];
    renderPageList();
    stopAnimation();
    renderPageImage();
  } else {
    stopAnimation();
  }

  renderDocList();
  setStatus(
    force
      ? `Refreshing “${doc.name}” from tablet and rendering pages…`
      : `Loading “${doc.name}” and rendering pages…`,
  );
  pageListEl.innerHTML = '<div class="empty-small">Loading pages…</div>';

  try {
    const host = hostInput.value.trim() || "http://10.11.99.1";
    const scale = Math.max(
      0.5,
      Math.min(4, parseFloat(scaleInput.value) || 2.573665480427046),
    );
    const data = await fetchJson("/api/load_document", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        host,
        id: doc.id,
        name: doc.path,
        scale,
        force,
      }),
    });
    state.pages = data.pages || [];
    state.pageCacheBust = Date.now();
    renderPageList();
    setStatus(
      `${force ? "Refreshed" : "Loaded"} ${state.pages.length} page${state.pages.length === 1 ? "" : "s"}.`,
    );
    if (state.pages.length > 0) {
      let targetPage = state.pages[0];
      if (pageIndex !== null) {
        targetPage =
          state.pages.find((page) => page.index === pageIndex) || state.pages[0];
      }
      selectPage(targetPage);
    }
  } catch (error) {
    pageListEl.innerHTML = `<div class="empty-small">${escapeHtml(error.message || "Could not load document.")}</div>`;
    setStatus(error.message || "Could not load document.", true);
  }
}

function selectDocument(doc) {
  return loadDocument(doc);
}

async function refreshCurrentDocument() {
  if (!state.currentDoc) {
    setStatus("Select a notebook first.", true);
    return;
  }
  const button = $("refreshPage");
  const pageIndex = state.currentPage ? state.currentPage.index : 1;
  button.disabled = true;
  try {
    await loadDocument(state.currentDoc, { force: true, pageIndex });
  } finally {
    button.disabled = false;
  }
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function renderPageList() {
  pageListEl.innerHTML = "";
  pageCountEl.textContent = state.pages.length
    ? `${state.pages.length} page${state.pages.length === 1 ? "" : "s"}`
    : "";

  if (state.pages.length === 0) {
    pageListEl.innerHTML =
      '<div class="empty-small">Select a notebook to load its pages.</div>';
    return;
  }

  for (const page of state.pages) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "page-card";
    if (state.currentPage && page.index === state.currentPage.index) {
      button.classList.add("selected");
    }

    const image = document.createElement("img");
    image.src =
      state.pageCacheBust > 0
        ? `${page.image_url}?v=${state.pageCacheBust}`
        : page.image_url;
    image.alt = `Page ${page.index}`;
    image.loading = "lazy";

    const label = document.createElement("span");
    label.textContent = `Page ${page.index}`;

    button.appendChild(image);
    button.appendChild(label);
    button.addEventListener("click", () => selectPage(page));
    pageListEl.appendChild(button);
  }
}

function highlightPageCard() {
  const cards = pageListEl.querySelectorAll(".page-card");
  cards.forEach((card, index) => {
    const page = state.pages[index];
    card.classList.toggle(
      "selected",
      Boolean(page && state.currentPage && page.index === state.currentPage.index),
    );
  });
}

function selectPage(page) {
  state.currentPage = page;
  state.pageImage = null;
  state.previewFrame = 0;
  state.animationStep = 0;
  stopAnimation();
  highlightPageCard();
  renderPageImage();
  setStatus(`Loading page ${page.index}…`);

  const image = new Image();
  image.onload = () => {
    if (!state.currentPage || state.currentPage.index !== page.index) return;
    state.pageImage = image;
    fitZoom();
    renderAll();
    setStatus(`Page ${page.index}: ${image.naturalWidth} × ${image.naturalHeight} px.`);
  };
  image.onerror = () => {
    setStatus(`Could not load page ${page.index} image.`, true);
  };
  image.src =
    state.pageCacheBust > 0
      ? `${page.image_url}?v=${state.pageCacheBust}`
      : `${page.image_url}?t=${Date.now()}`;
}

async function exportForAseprite() {
  if (!state.currentDoc || !state.currentPage || !state.pageImage) {
    setStatus("Select a page first.", true);
    return;
  }
  if (!state.layout || state.layout.frames.length === 0) {
    setStatus("Set at least one frame before export.", true);
    return;
  }

  exportBtn.disabled = true;
  const label = exportBtn.textContent;
  exportBtn.textContent = "Preparing…";
  const exportFormat = exportFormatSelect.value;
  setStatus("Preparing download…");

  try {
    const response = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        doc_id: state.currentDoc.id,
        page_index: state.currentPage.index,
        format: exportFormat,
        config: getConfig(),
      }),
    });
    if (!response.ok) {
      let message = "Export failed.";
      try {
        const data = await response.json();
        if (data.error) message = data.error;
      } catch (_error) {
        // Use generic error message when the body is not JSON.
      }
      throw new Error(message);
    }

    const blob = await response.blob();
    let filename =
      exportFormat === "sheet"
        ? `${state.currentDoc.name || "sprites"}_spritesheet.png`
        : `${state.currentDoc.name || "sprites"}_sprites.zip`;
    const disposition = response.headers.get("Content-Disposition") || "";
    const match = /filename\*?=(?:UTF-8''|")?([^";]+)/i.exec(disposition);
    if (match) {
      try {
        filename = decodeURIComponent(match[1].replaceAll('"', "").trim());
      } catch (_error) {
        // Keep fallback filename.
      }
    }

    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);

    const count = response.headers.get("X-Frame-Count") || state.layout.frames.length;
    setStatus(`Downloaded ${filename} (${count} frames).`);
  } catch (error) {
    setStatus(error.message || "Export failed.", true);
  } finally {
    exportBtn.disabled = false;
    exportBtn.textContent = label;
  }
}

function bindSplitter(splitter, onStart, onMove) {
  if (!splitter) return;
  let dragging = false;
  let startX = 0;
  let startY = 0;

  splitter.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    dragging = true;
    startX = event.clientX;
    startY = event.clientY;
    splitter.setPointerCapture(event.pointerId);
    splitter.classList.add("dragging");
    document.body.classList.add("resizing");
    onStart();
  });

  splitter.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    onMove(event.clientX - startX, event.clientY - startY);
  });

  const finish = (event) => {
    if (!dragging) return;
    dragging = false;
    splitter.classList.remove("dragging");
    document.body.classList.remove("resizing");
    try {
      splitter.releasePointerCapture(event.pointerId);
    } catch (_error) {
      // The pointer capture may already be released.
    }
  };
  splitter.addEventListener("pointerup", finish);
  splitter.addEventListener("pointercancel", finish);
}

function setupSplitters() {
  const sidebar = document.querySelector(".sidebar");
  const animationPanel = $("animationPanel");
  const pageViewport = $("pageViewport");
  let sidebarStart = 0;
  let animationStart = 0;
  let pageStart = 0;

  bindSplitter(
    $("sidebarSplitter"),
    () => {
      sidebarStart = sidebar.getBoundingClientRect().width;
    },
    (dx) => {
      const maxWidth = Math.min(650, window.innerWidth * 0.6);
      const width = Math.max(260, Math.min(maxWidth, sidebarStart + dx));
      sidebar.style.width = `${width}px`;
    },
  );

  bindSplitter(
    $("bottomSplitter"),
    () => {
      animationStart = animationPanel.getBoundingClientRect().width;
    },
    (dx) => {
      const parentWidth = animationPanel.parentElement.clientWidth;
      const maxWidth = Math.max(220, Math.min(650, parentWidth - 190));
      const width = Math.max(220, Math.min(maxWidth, animationStart - dx));
      animationPanel.style.width = `${width}px`;
    },
  );

  bindSplitter(
    $("pageSplitter"),
    () => {
      pageStart = pageViewport.getBoundingClientRect().height;
    },
    (_dx, dy) => {
      const maxHeight = Math.max(160, window.innerHeight * 0.8);
      const height = Math.max(160, Math.min(maxHeight, pageStart + dy));
      pageViewport.style.height = `${height}px`;
    },
  );
}

function bindEvents() {
  $("refreshDocs").addEventListener("click", refreshDocuments);
  $("refreshPage").addEventListener("click", refreshCurrentDocument);
  document.addEventListener("keydown", (event) => {
    if (event.key.toLowerCase() !== "r") return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const target = event.target;
    if (target instanceof HTMLElement) {
      const tag = target.tagName;
      if (
        tag === "INPUT" ||
        tag === "TEXTAREA" ||
        tag === "SELECT" ||
        target.isContentEditable
      ) {
        return;
      }
    }
    event.preventDefault();
    refreshCurrentDocument();
  });
  hostInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") refreshDocuments();
  });
  folderPathInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") refreshDocuments();
  });
  docSearchInput.addEventListener("input", renderDocList);
  scaleInput.addEventListener("change", () => {
    if (state.currentDoc) selectDocument(state.currentDoc);
  });

  for (const input of settingInputs) {
    input.addEventListener("input", () => {
      const key = input.dataset.key;
      const value = parseFloat(input.value);
      state.settings[key] = Number.isFinite(value) ? value : DEFAULTS[key];
      saveSettings();
      if (key === "fps" && state.playing) {
        const elapsed = (state.animationStep * 1000) / currentFps();
        state.animationStart = performance.now() - elapsed;
      }
      renderAll();
    });
  }

  $("resetSettings").addEventListener("click", () => {
    state.settings = { ...DEFAULTS };
    for (const input of settingInputs) {
      input.value = state.settings[input.dataset.key];
    }
    saveSettings();
    renderAll();
  });

  zoomInput.addEventListener("input", () => {
    state.zoom = Math.max(0.05, Math.min(1, parseFloat(zoomInput.value) || 0.5));
    zoomValueEl.textContent = `${Math.round(state.zoom * 100)}%`;
    renderPageImage();
  });
  $("fitPage").addEventListener("click", () => {
    fitZoom();
    renderPageImage();
  });

  animScaleInput.addEventListener("input", () => {
    const value = parseFloat(animScaleInput.value);
    state.animScale = Number.isFinite(value)
      ? Math.max(0.25, Math.min(4, value))
      : 1;
    animScaleValueEl.textContent = `${Math.round(state.animScale * 100)}%`;
    drawAnimation();
  });

  pageCanvas.addEventListener("click", (event) => {
    const image = state.pageImage;
    const layout = state.layout;
    if (!image || !layout) return;
    const rect = pageCanvas.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;
    const pageX = ((event.clientX - rect.left) / rect.width) * image.naturalWidth;
    const pageY = ((event.clientY - rect.top) / rect.height) * image.naturalHeight;
    const col = Math.floor((pageX - layout.marginLeft) / layout.gridW);
    const row = Math.floor((pageY - layout.marginTop) / layout.gridH);

    state.settings.start_col = col;
    state.settings.start_row = row;
    for (const input of settingInputs) {
      if (input.dataset.key === "start_col") input.value = col;
      if (input.dataset.key === "start_row") input.value = row;
    }
    saveSettings();
    renderAll();
  });

  playBtn.addEventListener("click", () => {
    if (state.playing) {
      stopAnimation();
    } else {
      startAnimation();
    }
  });

  $("prevFrame").addEventListener("click", () => stepPreviewFrame(-1));
  $("nextFrame").addEventListener("click", () => stepPreviewFrame(1));

  animationDirectionSelect.addEventListener("change", () => {
    state.animationDirection = animationDirectionSelect.value;
    saveDirection();
    stopAnimation();
    const count = state.layout ? state.layout.frames.length : 0;
    if (count > 0) {
      const sequence = animationSequence(count, state.animationDirection);
      state.animationStep = 0;
      state.previewFrame = sequence[0];
    }
    renderAll();
  });

  exportBtn.addEventListener("click", exportForAseprite);
}

function init() {
  loadSettings();
  bindEvents();
  setupSplitters();
  zoomValueEl.textContent = `${Math.round(state.zoom * 100)}%`;
  zoomInput.value = state.zoom;
  animScaleInput.value = state.animScale;
  animScaleValueEl.textContent = `${Math.round(state.animScale * 100)}%`;
  renderAll();
  refreshDocuments();
}

init();
