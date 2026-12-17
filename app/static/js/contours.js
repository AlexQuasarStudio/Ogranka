/* Interactive 2D contour comparison inside the viewport area. */
let contourSource = null;
let contourState = { scale: 1, x: 0, y: 0, dragging: false, lastX: 0, lastY: 0, data: null };

function contourModelSource() {
  const model = currentModel();
  return model && model.source && model.source.kind === "contours" ? model.source : null;
}

function updateContourButtons() {
  const src = contourModelSource();
  for (const id of ["contourBtn", "contourZipBtn"]) {
    const btn = $(id);
    if (!btn) continue;
    btn.disabled = !src;
    btn.title = src ? "Открыть 2D-сравнение контуров" : "Доступно для реальных контуров";
  }
}

function contourValue(v) {
  return v == null || !Number.isFinite(+v) ? "—" : (+v).toFixed(4);
}

function contourSummary(data) {
  const w = data.worst || {};
  if (data.reference === false) {
    return `<h3>Без эталонного OBJ</h3>
      <p class="muted">Худшее из сечений: α = ${Number(data.angle_deg || 0).toFixed(2)}°. На сцене выбран α = ${Number(data.selected_angle_deg || 0).toFixed(2)}°. Показано максимальное изменение, которое вносит Фурье + МНК; сравнение с эталоном недоступно.</p>
      <table><thead><tr><th>Фурье − исходный</th><th>dmax</th><th>mean</th><th>RMSE</th></tr></thead>
      <tbody><tr><td>изменение</td><td>${contourValue(w.dmax)}</td><td>${contourValue(w.mean)}</td><td>${contourValue(w.rmse)}</td></tr></tbody></table>`;
  }
  const f = data.fft || {};
  return `<h3>Худшее сечение</h3>
    <p class="muted">Худшее сечение α = ${Number(data.angle_deg || 0).toFixed(2)}°, точек ${Number(data.points || 0)}. На сцене выбран α = ${Number(data.selected_angle_deg || 0).toFixed(2)}°. Перетаскивайте мышью, колесо или кнопки +/− — масштаб.</p>
    <table><thead><tr><th>контур</th><th>dmax</th><th>mean</th><th>RMSE</th></tr></thead>
    <tbody>
      <tr><td>исходный</td><td>${contourValue(w.dmax)}</td><td>${contourValue(w.mean)}</td><td>${contourValue(w.rmse)}</td></tr>
      <tr><td>Фурье + МНК</td><td>${contourValue(f.dmax)}</td><td>${contourValue(f.mean)}</td><td>${contourValue(f.rmse)}</td></tr>
    </tbody></table>`;
}

function applyContourTransform() {
  const svg = $("contourCanvas")?.querySelector("svg");
  if (!svg) return;
  svg.style.transform = `translate(${contourState.x}px, ${contourState.y}px) scale(${contourState.scale})`;
}

function fitContourView() {
  const canvas = $("contourCanvas");
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  const scale = Math.min(rect.width / 1000, rect.height / 640) * 0.96;
  contourState.scale = Math.max(0.1, scale || 1);
  contourState.x = (rect.width - 1000 * contourState.scale) / 2;
  contourState.y = (rect.height - 640 * contourState.scale) / 2;
  applyContourTransform();
}

function populateContourAngles(data) {
  const sel = $("contourAngle");
  if (!sel) return;
  const current = Number(data.selected_angle_deg || 0);
  const rows = data.angles || [];
  sel.innerHTML = rows.map((row) => {
    const deg = Number(row.angle_deg);
    return `<option value="${deg.toFixed(4)}">${deg.toFixed(2)}°</option>`;
  }).join("");
  if (rows.length) {
    let best = rows[0], delta = Infinity;
    for (const row of rows) {
      const d = Math.abs(Number(row.angle_deg) - current);
      if (d < delta) { best = row; delta = d; }
    }
    sel.value = Number(best.angle_deg).toFixed(4);
  }
}

function applyContourLayers() {
  const svg = $("contourCanvas")?.querySelector("svg");
  if (!svg) return;
  const show = {
    raw: $("contourRaw")?.checked !== false,
    fft: $("contourFft")?.checked !== false,
    ref: $("contourRef")?.checked !== false,
  };
  for (const node of svg.querySelectorAll("[data-layer]")) {
    node.style.display = show[node.getAttribute("data-layer")] ? "" : "none";
  }
}

function zoomContour(factor, cx, cy) {
  const canvas = $("contourCanvas");
  if (!canvas || !canvas.querySelector("svg")) return;
  const rect = canvas.getBoundingClientRect();
  const mx = cx == null ? rect.width / 2 : cx;
  const my = cy == null ? rect.height / 2 : cy;
  const before = contourState.scale;
  const next = Math.min(12, Math.max(0.08, before * factor));
  if (next === before) return;
  contourState.x = mx - (mx - contourState.x) * (next / before);
  contourState.y = my - (my - contourState.y) * (next / before);
  contourState.scale = next;
  applyContourTransform();
}

async function loadContourStage(fit = true) {
  const src = contourSource || contourModelSource();
  if (!src) {
    alert("Сравнение контуров доступно для папки с AllMergedContours");
    return;
  }
  contourSource = src;
  const canvas = $("contourCanvas");
  if (!canvas) return;
  if (!canvas.querySelector("svg")) canvas.innerHTML = "<p>Строю наложение контуров…</p>";
  $("contourSummary").textContent = "Обновляю метрики…";
  const angle = $("contourAngle")?.value;
  const body = { source: src };
  if (angle) body.angle = Number(angle);
  try {
    const data = await apiPost("/api/contours", body);
    contourState.data = data;
    canvas.innerHTML = data.svg || "<p>Нет рисунка</p>";
    $("contourSummary").innerHTML = contourSummary(data);
    const refChip = $("contourRef");
    if (refChip) {
      refChip.disabled = data.reference === false;
      if (refChip.disabled) refChip.checked = false;
    }
    if (fit) populateContourAngles(data);
    applyContourLayers();
    if (fit) {
      fitContourView();
      requestAnimationFrame(() => {
        fitContourView();
        setTimeout(fitContourView, 80);
      });
    } else {
      applyContourTransform();
    }
  } catch (err) {
    $("contourSummary").innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    if (!canvas.querySelector("svg")) {
      canvas.innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
    }
  }
}

function openContourStage() {
  const src = contourModelSource();
  if (!src) {
    alert("Сравнение контуров доступно для папки с AllMergedContours");
    return;
  }
  contourSource = src;
  $("viewers")?.classList.add("contour-hidden");
  $("contourStage")?.classList.remove("hidden");
  const angle = $("contourAngle");
  if (angle) angle.innerHTML = "";
  loadContourStage(true);
  setTimeout(fitContourView, 250);
  setTimeout(fitContourView, 800);
}

function closeContourStage() {
  $("contourStage")?.classList.add("hidden");
  $("viewers")?.classList.remove("contour-hidden");
}

async function downloadContoursZip() {
  const src = contourSource || contourModelSource();
  if (!src) {
    alert("Сравнение контуров доступно для папки с AllMergedContours");
    return;
  }
  const state = $("contourZipState");
  if (state) state.textContent = "Собираю ZIP…";
  try {
    const res = await fetch("/api/contours/zip", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Ogranka": "1" },
      body: JSON.stringify({ source: src }),
    });
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try { msg = (await res.json()).error || msg; } catch (err) { /* ignore */ }
      throw new Error(msg);
    }
    const blob = await res.blob();
    const disposition = res.headers.get("Content-Disposition") || "";
    const extended = disposition.match(/filename\*\s*=\s*UTF-8''([^;]+)/i);
    const plain = disposition.match(/filename="([^"]+)"/);
    let name = plain ? plain[1] : `${src.name || "contours"}-contours.zip`;
    if (extended) {
      try {
        name = decodeURIComponent(extended[1].replace(/^"|"$/g, ""));
      } catch (err) {
        name = plain ? plain[1] : name;
      }
    }
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    if (state) state.textContent = "ZIP сохранён";
  } catch (err) {
    if (state) state.textContent = `Ошибка: ${err.message}`;
    alert(`Не удалось сохранить архив: ${err.message}`);
  }
}

function initContourPanZoom() {
  const canvas = $("contourCanvas");
  if (!canvas) return;
  canvas.addEventListener("wheel", (event) => {
    if (!canvas.querySelector("svg")) return;
    event.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const mx = event.clientX - rect.left;
    const my = event.clientY - rect.top;
    const before = contourState.scale;
    const factor = Math.exp(-event.deltaY * 0.0014);
    const next = Math.min(12, Math.max(0.08, before * factor));
    contourState.x = mx - (mx - contourState.x) * (next / before);
    contourState.y = my - (my - contourState.y) * (next / before);
    contourState.scale = next;
    applyContourTransform();
  }, { passive: false });

  canvas.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || !canvas.querySelector("svg")) return;
    contourState.dragging = true;
    contourState.lastX = event.clientX;
    contourState.lastY = event.clientY;
    canvas.classList.add("dragging");
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!contourState.dragging) return;
    contourState.x += event.clientX - contourState.lastX;
    contourState.y += event.clientY - contourState.lastY;
    contourState.lastX = event.clientX;
    contourState.lastY = event.clientY;
    applyContourTransform();
  });
  const stop = (event) => {
    if (!contourState.dragging) return;
    contourState.dragging = false;
    canvas.classList.remove("dragging");
    try { canvas.releasePointerCapture(event.pointerId); } catch (err) { /* ignore */ }
  };
  canvas.addEventListener("pointerup", stop);
  canvas.addEventListener("pointercancel", stop);
}

document.addEventListener("DOMContentLoaded", () => {
  $("contourBtn")?.addEventListener("click", openContourStage);
  $("contourZipBtn")?.addEventListener("click", downloadContoursZip);
  $("contourBack")?.addEventListener("click", closeContourStage);
  $("contourClose")?.addEventListener("click", closeContourStage);
  $("contourFit")?.addEventListener("click", fitContourView);
  $("contourZoomIn")?.addEventListener("click", () => zoomContour(1.25));
  $("contourZoomOut")?.addEventListener("click", () => zoomContour(1 / 1.25));
  $("contourZipStage")?.addEventListener("click", downloadContoursZip);
  $("contourAngle")?.addEventListener("change", () => loadContourStage(false));
  for (const id of ["contourRaw", "contourFft", "contourRef"]) {
    $(id)?.addEventListener("change", applyContourLayers);
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeContourStage();
  });
  initContourPanZoom();
  if (window.ResizeObserver && $("contourCanvas")) {
    new ResizeObserver(() => {
      if (!$("contourStage")?.classList.contains("hidden") && !contourState.dragging) {
        fitContourView();
      }
    }).observe($("contourCanvas"));
  }
  updateContourButtons();
});
