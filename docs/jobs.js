// Страница вакансий: список, карточка, отметки, письма.
import * as store from "./store.js";
import { $, button, el, grow, saver, toast } from "./ui.js";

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

const state = { profile: null, all: [], tab: "new", open: null };
let letterSaver = null;

function pay(v) {
  if (!v.salary_from && !v.salary_to) return "Зарплата не указана";
  const n = (x) => x.toLocaleString("ru-RU");
  const range = v.salary_from && v.salary_to
    ? (v.salary_from === v.salary_to ? n(v.salary_from) : `${n(v.salary_from)} – ${n(v.salary_to)}`)
    : v.salary_from ? `от ${n(v.salary_from)}` : `до ${n(v.salary_to)}`;
  const tax = v.salary_gross === null ? "" : v.salary_gross ? " до вычета налогов" : " на руки";
  return `${range} ${CURRENCY[v.currency] || v.currency || ""}${tax}`;
}

const day = (iso) => iso ? new Date(iso).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" }) : "";
const sourceOf = (url) => url.startsWith("https://t.me/") ? `Telegram, @${url.split("/")[3]}` : "HeadHunter";
const tabOf = (status) => TABS.find((t) => t.has.includes(status));
const visible = () => state.all.filter((v) => tabOf(v.status).id === state.tab);
const short = (v) => v.title.length > 32 ? `${v.title.slice(0, 32)}…` : v.title;

function section(title, items) {
  if (!items.length) return null;
  return el("section", {}, el("h3", { textContent: title }),
    el("ul", { className: "points" }, ...items.map((t) => el("li", { textContent: t }))));
}

const fold = (title, content) => el("details", {}, el("summary", { textContent: title }), content);

/** Пишет письмо; профиль запоминаем, чтобы его смена во время ожидания ничего не перепутала. */
async function writeLetter(v) {
  if (v.writing) return;
  const before = v.letter;
  await letterSaver?.flush();
  v.writing = true;
  v.letterError = "";
  refreshLetter(v);
  const profile = state.profile;
  try {
    v.letter = await store.writeLetter(profile.id, v.id);
    toast(`Письмо готово: ${short(v)}`, before ? async () => {
      await store.mark(profile.id, v.id, { letter: before });
      v.letter = before;
      refreshLetter(v);
    } : undefined);
  } catch (e) {
    v.letterError = e.message;
  }
  v.writing = false;
  refreshLetter(v);
}

function refreshLetter(v) {
  if (state.open === v.id) document.querySelector(".letter")?.replaceWith(letterBox(v));
}

function letterBox(v) {
  const profile = state.profile;
  const area = grow(el("textarea", { value: v.letter, ariaLabel: "Сопроводительное письмо", disabled: Boolean(v.writing) }));
  const keep = saver(() => store.mark(profile.id, v.id, { letter: v.letter }));
  letterSaver = keep;
  area.addEventListener("input", () => { v.letter = area.value; keep.touch(); });
  area.addEventListener("blur", keep.flush);
  const copy = button("Скопировать", async () => {
    await navigator.clipboard.writeText(area.value);
    toast("Письмо скопировано");
  });
  const write = button(v.letter ? "Написать заново" : "Написать письмо", () => writeLetter(v));
  copy.disabled = write.disabled = Boolean(v.writing);
  const note = v.writing ? "Пишу письмо, обычно это до минуты…" : v.letterError;
  return el("section", { className: "letter" }, el("h3", { textContent: "Сопроводительное письмо" }),
    note ? el("p", { role: "status", textContent: note }) : null, area, el("div", { className: "row" }, copy, write));
}

async function renderDetail() {
  const box = $("detail");
  const v = state.all.find((x) => x.id === state.open);
  document.body.classList.toggle("reading", Boolean(v));
  if (!v) {
    box.replaceChildren(el("p", { className: "empty", textContent: state.all.length ? "Выбери вакансию из списка." : "" }));
    return;
  }
  const back = button("← К списку", () => { state.open = null; render(); }, "back");
  const title = [back, el("h2", { textContent: v.title }), el("p", { className: "company", textContent: v.company || "Компания не указана" })];
  if (!v.full) {
    box.replaceChildren(el("div", { className: "body" }, ...title, el("p", { textContent: "Загружаю…" })));
    try {
      v.full = await store.details(v.id);
    } catch (e) {
      if (state.open === v.id) box.replaceChildren(el("div", { className: "body" }, ...title, el("p", { textContent: `Не удалось загрузить: ${e.message}` }), button("Повторить", renderDetail)));
      return;
    }
    if (state.open !== v.id) return;
  }
  const f = v.full;
  const facts = [pay(v), EXPERIENCE[f.experience], f.work_formats.map((x) => FORMATS[x] || x).join(", "), f.area,
    v.published_at && `Опубликована ${day(v.published_at)}`, sourceOf(f.url)].filter(Boolean);
  const body = el("div", { className: "body" }, ...title,
    el("ul", { className: "facts" }, ...facts.map((t) => el("li", { textContent: t }))),
    /^https:\/\//.test(f.url) ? el("a", { href: f.url, target: "_blank", rel: "noopener", textContent: "Открыть вакансию" }) : null,
    v.status === "fit" || SENT[v.status] ? letterBox(v) : null,
    section("Обязанности", f.responsibilities),
    section("Требования", f.requirements),
    section("Будет плюсом", f.nice_to_have),
    f.tech_stack.length ? el("section", {}, el("h3", { textContent: "Стек" }),
      el("p", { className: "stack", textContent: f.tech_stack.join(", ") })) : null,
    f.conditions.length ? fold("Условия и всё остальное",
      el("ul", { className: "points" }, ...f.conditions.map((t) => el("li", { textContent: t })))) : null,
    fold("Исходный текст", el("p", { className: "original", textContent: f.description })));
  const buttons = ACTIONS[v.status].map(([status, label], i) =>
    button(label, () => mark(v, status), i ? "btn" : "btn main"));
  box.replaceChildren(body, ...(buttons.length ? [el("div", { className: "actions" }, ...buttons)] : []));
  box.scrollTop = 0;
}

function renderList() {
  const items = visible();
  const nodes = items.map((v) => {
    const b = el("button", { className: "item" },
      el("span", { className: "firm", textContent: v.company || "Компания не указана" }), el("b", { textContent: v.title }), el("span", { className: "pay", textContent: pay(v) }),
      el("span", { textContent: [SENT[v.status], day(v.published_at)].filter(Boolean).join(" · ") }));
    b.setAttribute("aria-current", v.id === state.open);
    b.addEventListener("click", () => { state.open = v.id; render(); });
    return b;
  });
  if (!items.length) {
    const text = state.profile.queries.length ? tabOf(TABS.find((t) => t.id === state.tab).has[0]).empty
      : "В профиле нет поисковых запросов. Добавь их в настройках.";
    nodes.push(el("p", { className: "empty", textContent: text }));
  }
  if (state.tab === "sent" && items.length) {
    nodes.unshift(el("dl", { className: "stats" }, ...Object.entries(SENT).map(([id, name]) =>
      el("div", {}, el("dt", { textContent: name }), el("dd", { textContent: items.filter((v) => v.status === id).length })))));
  }
  const top = $("list").scrollTop;
  $("list").replaceChildren(...nodes);
  $("list").scrollTop = top;
}

function renderTabs() {
  $("tabs").replaceChildren(...TABS.map((t) => {
    const b = button(`${t.name} ${state.all.filter((v) => t.has.includes(v.status)).length}`,
      () => { state.tab = t.id; openFirst(); render(); }, "");
    b.setAttribute("aria-current", t.id === state.tab);
    return b;
  }));
}

function openFirst() {
  state.open = matchMedia("(min-width: 761px)").matches ? visible()[0]?.id ?? null : null;
}

function render() {
  letterSaver?.flush();
  letterSaver = null;
  renderTabs(); renderList(); renderDetail();
}

async function setStatus(v, status) {
  const before = v.status;
  v.status = status;
  try {
    await store.mark(state.profile.id, v.id, { status });
    return true;
  } catch (e) {
    v.status = before;
    render();
    toast(`Не удалось сохранить отметку: ${e.message}`);
    return false;
  }
}

async function mark(v, status) {
  const before = v.status;
  const at = visible().indexOf(v);
  const saved = setStatus(v, status);
  // Вакансия ушла из раздела — сразу показываем следующую, чтобы разбирать подряд.
  const left = visible();
  if (!left.includes(v)) state.open = left[Math.min(at, left.length - 1)]?.id ?? null;
  render();
  if (!await saved) return;
  toast(`${short(v)}: ${(SENT[status] || tabOf(status).name).toLowerCase()}`, async () => {
    if (!await setStatus(v, before)) return;
    state.tab = tabOf(before).id;
    state.open = v.id;
    render();
  });
  if (status === "fit" && !v.letter) writeLetter(v);
}

export async function show(profile) {
  await letterSaver?.flush();
  Object.assign(state, { profile, all: [], open: null });
  document.body.classList.remove("reading");
  $("tabs").replaceChildren();
  $("detail").replaceChildren();
  $("list").replaceChildren(el("p", { className: "empty", textContent: "Загружаю вакансии…" }));
  try {
    const all = await store.vacancies(profile);
    if (state.profile !== profile) return;
    state.all = all;
  } catch (e) {
    $("list").replaceChildren(el("p", { className: "empty", textContent: `Не удалось загрузить вакансии: ${e.message}` }));
    return;
  }
  openFirst();
  render();
}
