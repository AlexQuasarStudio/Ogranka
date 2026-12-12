/* Contour comparison and export for models with shadow contours. */
let contourSource = null;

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
    btn.title = src
      ? "Сравнить исходный, Фурье и эталонный контуры"
      : "Доступно для реальных контуров";
  }
}

function contourValue(v) {
  return v == null || !Number.isFinite(+v) ? "—" : (+v).toFixed(4);
}

function contourSummary(data) {
  const w = data.worst || {};
  if (data.reference === false) {
    return `<h3>Без эталонного OBJ: α = ${Number(data.angle_deg || 0).toFixed(2)}°</h3>
      <p class="muted">Точек в контуре: ${Number(data.points || 0)}. Показано максимальное изменение, которое вносит Фурье + МНК; сравнение с эталоном недоступно.</p>
      <div class="table-wrap" style="max-height:none"><table><thead><tr><th>Фурье − исходный</th><th>dmax</th><th>mean</th><th>RMSE</th></tr></thead><tbody><tr><td>изменение</td><td>${contourValue(w.dmax)}</td><td>${contourValue(w.mean)}</td><td>${contourValue(w.rmse)}</td></tr></tbody></table></div>`;
  }
  const f = data.fft || {};
  const rows = [
    ["исходный шумный", w],
    ["Фурье + МНК", f],
  ].map(([label, m]) => `<tr><td>${escapeHtml(label)}</td><td>${contourValue(m.dmax)}</td><td>${contourValue(m.mean)}</td><td>${contourValue(m.rmse)}</td></tr>`).join("");
  return `<h3>Худшее сечение: α = ${Number(data.angle_deg || 0).toFixed(2)}°</h3>
    <p class="muted">Точек в контуре: ${Number(data.points || 0)}. Увеличение в точке максимального отклонения уже встроено в рисунок.</p>
    <div class="table-wrap" style="max-height:none"><table><thead><tr><th>контур</th><th>dmax</th><th>mean</th><th>RMSE</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

function openContourModal() {
  const modal = $("contourModal");
  if (modal) modal.classList.remove("hidden");
}

function closeContourModal() {
  const modal = $("contourModal");
  if (modal) modal.classList.add("hidden");
}

async function showContours() {
  const src = contourModelSource();
  if (!src) {
    alert("Сравнение контуров доступно для папки с AllMergedContours");
    return;
  }
  contourSource = src;
  openContourModal();
  $("contourSvg").innerHTML = "<p>Строю наложение контуров…</p>";
  $("contourSummary").innerHTML = "";
  $("contourZipState").textContent = "";
  try {
    const data = await apiPost("/api/contours", { source: src });
    $("contourSvg").innerHTML = data.svg || "<p>Нет рисунка</p>";
    $("contourSummary").innerHTML = contourSummary(data);
  } catch (err) {
    $("contourSvg").innerHTML = `<p class="error">${escapeHtml(err.message)}</p>`;
  }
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
    const match = disposition.match(/filename="([^"]+)"/);
    const name = match ? match[1] : `${src.name || "contours"}-contours.zip`;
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

document.addEventListener("DOMContentLoaded", () => {
  $("contourBtn")?.addEventListener("click", showContours);
  $("contourZipBtn")?.addEventListener("click", downloadContoursZip);
  $("contourZipModalBtn")?.addEventListener("click", downloadContoursZip);
  $("contourClose")?.addEventListener("click", closeContourModal);
  $("contourModal")?.addEventListener("click", (event) => {
    if (event.target === $("contourModal")) closeContourModal();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeContourModal();
  });
  updateContourButtons();
});
