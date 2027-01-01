import { load, save } from "./store.js";

const TABS = [
  { id: "new", name: "Новые", has: ["new"], empty: "Новых вакансий нет. Следующие появятся после ночного сбора." },
  { id: "fit", name: "Подходят", has: ["fit"], empty: "Здесь будут вакансии, которые ты отметишь как подходящие." },
  { id: "sent", name: "Отклики", has: ["applied", "interview", "offer", "refused"], empty: "Откликов пока нет." },
  { id: "no", name: "Не подходят", has: ["no"], empty: "Пусто." },
];
const SENT = { applied: "Отклик", interview: "Интервью", offer: "Оффер", refused: "Отказ" };
// Кнопки под вакансией: [новый статус, подпись]; первая — главная.
const ACTIONS = {
  new: [["fit", "Подходит"], ["no", "Не подходит"]],
  fit: [["applied", "Отклик отправлен"], ["no", "Не подходит"]],
  applied: [["interview", "Позвали на интервью"], ["refused", "Отказ"]],
  interview: [["offer", "Оффер"], ["refused", "Отказ"]],
  offer: [], refused: [],
  no: [["new", "Вернуть в новые"]],
};
const EXPERIENCE = { noExperience: "Без опыта", between1And3: "Опыт 1–3 года", between3And6: "Опыт 3–6 лет", moreThan6: "Опыт от 6 лет" };
const FORMATS = { REMOTE: "удалённо", HYBRID: "гибрид", ON_SITE: "офис", FIELD_WORK: "разъездная" };
const CURRENCY = { RUR: "₽", USD: "$", EUR: "€" };

const $ = (id) => document.getElementById(id);
const state = { all: [], tab: "new", query: "", open: null };
let toastTimer;

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}

function pay(v) {
  if (!v.salary_from && !v.salary_to) return "Зарплата не указана";
  const n = (x) => x.toLocaleString("ru-RU");
  const range = v.salary_from && v.salary_to
    ? (v.salary_from === v.salary_to ? n(v.salary_from) : `${n(v.salary_from)} – ${n(v.salary_to)}`)
    : v.salary_from ? `от ${n(v.salary_from)}` : `до ${n(v.salary_to)}`;
  const tax = v.salary_gross === null ? "" : v.salary_gross ? " до вычета налогов" : " на руки";
  return `${range} ${CURRENCY[v.currency] || v.currency}${tax}`;
}

const day = (iso) => new Date(iso).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });
const tabOf = (status) => TABS.find((t) => t.has.includes(status));
const inQuery = () => state.all.filter((v) => !state.query || v.queries.includes(state.query));
const visible = () => inQuery().filter((v) => tabOf(v.status).id === state.tab);

function section(title, items) {
  if (!items.length) return null;
  return el("section", {}, el("h3", { textContent: title }),
    el("ul", { className: "points" }, ...items.map((t) => el("li", { textContent: t }))));
}

function fold(title, content) {
  return el("details", {}, el("summary", { textContent: title }), content);
}

function letterBox(v) {
  const area = el("textarea", { value: v.letter, ariaLabel: "Сопроводительное письмо" });
  area.addEventListener("input", () => { v.letter = area.value; save(v); });
  const copy = el("button", { className: "btn", textContent: "Скопировать" });
  copy.addEventListener("click", async () => {
    await navigator.clipboard.writeText(area.value);
    toast("Письмо скопировано");
  });
  return el("section", { className: "letter" }, el("h3", { textContent: "Сопроводительное письмо" }),
    el("p", { textContent: "В макете письмо можно вписать руками. После подключения базы его напишет DeepSeek." }), area, copy);
}

function renderDetail() {
  const box = $("detail");
  const v = state.all.find((x) => x.id === state.open);
  document.body.classList.toggle("reading", Boolean(v));
  if (!v) {
    box.replaceChildren(el("p", { className: "empty", textContent: "Выбери вакансию из списка." }));
    return;
  }
  const back = el("button", { className: "back", textContent: "← К списку" });
  back.addEventListener("click", () => { state.open = null; render(); });
  const facts = [pay(v), EXPERIENCE[v.experience], v.work_formats.map((f) => FORMATS[f] || f).join(", "), v.area,
    `Опубликована ${day(v.published_at)}`].filter(Boolean);
  const body = el("div", { className: "body" }, back,
    el("h2", { textContent: v.title }),
    el("p", { className: "company", textContent: v.company || "" }),
    el("ul", { className: "facts" }, ...facts.map((f) => el("li", { textContent: f }))),
    el("a", { href: v.url, target: "_blank", rel: "noopener", textContent: "Открыть на hh.ru" }),
    ["fit", ...Object.keys(SENT)].includes(v.status) ? letterBox(v) : null,
    section("Обязанности", v.responsibilities),
    section("Требования", v.requirements),
    section("Будет плюсом", v.nice_to_have),
    v.tech_stack.length ? el("section", {}, el("h3", { textContent: "Стек" }),
      el("p", { className: "stack", textContent: v.tech_stack.join(", ") })) : null,
    v.conditions.length ? fold("Условия и всё остальное",
      el("ul", { className: "points" }, ...v.conditions.map((t) => el("li", { textContent: t })))) : null,
    fold("Исходный текст", el("p", { className: "original", textContent: v.description })));
  const buttons = ACTIONS[v.status].map(([status, label], i) => {
    const b = el("button", { className: i ? "btn" : "btn main", textContent: label });
    b.addEventListener("click", () => mark(v, status));
    return b;
  });
  box.replaceChildren(body, ...(buttons.length ? [el("div", { className: "actions" }, ...buttons)] : []));
  box.scrollTop = 0;
}

function renderList() {
  const items = visible();
  const nodes = items.map((v) => {
    const b = el("button", { className: "item" }, el("b", { textContent: v.title }),
      el("span", { textContent: v.company || "" }), el("span", { className: "pay", textContent: pay(v) }),
      el("span", { textContent: (SENT[v.status] ? `${SENT[v.status]} · ` : "") + day(v.published_at) }));
    b.setAttribute("aria-current", v.id === state.open);
    b.addEventListener("click", () => { state.open = v.id; render(); });
    return b;
  });
  if (!items.length) nodes.push(el("p", { className: "empty", textContent: TABS.find((t) => t.id === state.tab).empty }));
  if (state.tab === "sent" && items.length) {
    nodes.unshift(el("dl", { className: "stats" }, ...Object.entries(SENT).map(([id, name]) =>
      el("div", {}, el("dt", { textContent: name }), el("dd", { textContent: items.filter((v) => v.status === id).length })))));
  }
  $("list").replaceChildren(...nodes);
}

function renderTabs() {
  $("tabs").replaceChildren(...TABS.map((t) => {
    const count = inQuery().filter((v) => t.has.includes(v.status)).length;
    const b = el("button", { textContent: `${t.name} ${count}` });
    b.setAttribute("aria-current", t.id === state.tab);
    b.addEventListener("click", () => { state.tab = t.id; openFirst(); render(); });
    return b;
  }));
}

const wide = () => matchMedia("(min-width: 761px)").matches;
function openFirst() { state.open = wide() ? visible()[0]?.id ?? null : null; }
function render() { renderTabs(); renderList(); renderDetail(); }

async function mark(v, status) {
  const before = v.status;
  const at = visible().indexOf(v);
  v.status = status;
  await save(v);
  // Вакансия ушла из раздела — сразу показываем следующую, чтобы разбирать подряд.
  const left = visible();
  if (!left.includes(v)) state.open = left[Math.min(at, left.length - 1)]?.id ?? null;
  render();
  toast(`${v.title.slice(0, 32)}${v.title.length > 32 ? "…" : ""}: ${(SENT[status] || tabOf(status).name).toLowerCase()}`, async () => {
    v.status = before;
    await save(v);
    state.tab = tabOf(before).id;
    state.open = v.id;
    render();
  });
}

function toast(text, undo) {
  clearTimeout(toastTimer);
  const box = $("toast");
  const b = undo && el("button", { textContent: "Отменить" });
  b?.addEventListener("click", () => { box.hidden = true; undo(); });
  box.replaceChildren(el("span", { textContent: text }), ...(b ? [b] : []));
  box.hidden = false;
  toastTimer = setTimeout(() => { box.hidden = true; }, 6000);
}

try {
  state.all = (await load()).sort((a, b) => b.published_at.localeCompare(a.published_at));
  const queries = [...new Set(state.all.flatMap((v) => v.queries))].sort();
  $("profile").append(new Option("все", ""), ...queries.map((q) => new Option(q, q)));
  $("profile").addEventListener("change", (e) => { state.query = e.target.value; openFirst(); render(); });
  openFirst();
  render();
} catch (e) {
  $("list").replaceChildren(el("p", { className: "empty", textContent: `Не удалось загрузить вакансии: ${e.message}. Обнови страницу.` }));
}
