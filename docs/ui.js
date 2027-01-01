// Мелкие помощники для разметки.
export const $ = (id) => document.getElementById(id);

export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

export function button(text, onClick, className = "btn") {
  const b = el("button", { type: "button", className, textContent: text });
  b.addEventListener("click", onClick);
  return b;
}

/** Поле растёт по тексту. Новые браузеры умеют сами (field-sizing), остальным считаем высоту. */
export function grow(area) {
  if (CSS.supports("field-sizing", "content")) return area;
  const fit = () => {
    area.style.height = "auto";
    area.style.height = `${area.scrollHeight + area.offsetHeight - area.clientHeight}px`;
  };
  let width = 0;
  area.style.overflow = "hidden";
  area.addEventListener("input", fit);
  // Срабатывает при появлении на странице и при смене ширины.
  new ResizeObserver(() => { if (area.offsetWidth !== width) { width = area.offsetWidth; fit(); } }).observe(area);
  return area;
}

export function field(label, value, onInput, { rows = 0, placeholder = "" } = {}) {
  const input = el(rows ? "textarea" : "input", { value: value ?? "", placeholder });
  if (rows) { input.rows = rows; grow(input); }
  input.addEventListener("input", () => onInput(input.value));
  return el("label", { className: "field", textContent: label }, input);
}

let toastTimer;
export function toast(text, undo) {
  clearTimeout(toastTimer);
  const box = $("toast");
  const b = undo && button("Отменить", () => { box.hidden = true; undo(); }, "");
  box.replaceChildren(el("span", { textContent: text }), ...(b ? [b] : []));
  box.hidden = false;
  toastTimer = setTimeout(() => { box.hidden = true; }, 6000);
}

/** Откладывает сохранение до паузы в наборе; flush сохраняет сразу. */
export function saver(save, note) {
  let timer, pending = false, last = Promise.resolve();
  const flush = () => {
    clearTimeout(timer);
    if (!pending) return last;
    pending = false;
    last = save().then(() => note?.("Сохранено"), (e) => {
      pending = true;
      note?.("Не сохранено");
      toast(`Не удалось сохранить: ${e.message}`);
    });
    return last;
  };
  const touch = () => { pending = true; note?.("Сохраняю…"); clearTimeout(timer); timer = setTimeout(flush, 700); };
  return { touch, flush };
}
