// Конструктор резюме.
import { build, order, SECTIONS } from "./pdf.js";
import * as store from "./store.js";
import { $, button, el, field, saver, toast } from "./ui.js";

const SAMPLE = { experience: [{}], education: [{}] };
let list = [], current = null, keep = null, onFirst = null;

/** Вызывается, когда появилось первое резюме. */
export const whenFirst = (fn) => { onFirst = fn; };

export async function load() {
  list = await store.resumes();
  current = list.find((r) => r.id === current?.id) ?? list[0] ?? null;
  return list;
}

export const all = () => list;
export const flush = () => keep?.flush();

async function add(name, data) {
  await keep?.flush();
  try {
    current = await store.create("resumes", { name, data });
    list.push(current);
    if (list.length === 1) await onFirst?.(current);
    render();
  } catch (e) {
    toast(`Не удалось создать резюме: ${e.message}`);
  }
}

async function drop() {
  if (!confirm(`Удалить резюме «${current.name}»? Вернуть его будет нельзя.`)) return;
  try {
    await keep?.flush();
    await store.remove("resumes", current.id);
  } catch (e) {
    toast(`Не удалось удалить: ${e.message}`);
    return;
  }
  list = list.filter((r) => r !== current);
  current = list[0] ?? null;
  render();
}

async function pdf(win) {
  if (win === null) {
    toast("Браузер не дал открыть вкладку. Разреши всплывающие окна или скачай файл.");
    return;
  }
  keep.flush();
  try {
    await build(current, win);
  } catch (e) {
    win?.close();
    toast(`Не удалось собрать PDF: ${e.message}`);
  }
}

function group(key, addLabel, make) {
  const d = current.data;
  d[key] ??= [];
  const rows = d[key].map((row, i) => {
    const set = (k) => (value) => { row[k] = value; keep.touch(); };
    const move = (by) => { d[key].splice(i, 1); d[key].splice(i + by, 0, row); keep.touch(); render(); };
    const tools = el("div", { className: "row" },
      i > 0 ? button("Выше", () => move(-1), "link") : null,
      i < d[key].length - 1 ? button("Ниже", () => move(1), "link") : null,
      button("Удалить", () => {
        d[key].splice(i, 1); keep.touch(); render();
        toast("Запись удалена", () => { d[key].splice(i, 0, row); keep.touch(); render(); });
      }, "link"));
    return el("div", { className: "job" }, ...make(row, set), tools);
  });
  return [...rows,
    el("div", { className: "row" }, button(addLabel, () => { d[key].push({}); keep.touch(); render(); }))];
}

/** Раздел с кнопками порядка: как стоит в форме, так будет и в PDF. */
function part(key, content) {
  const keys = order(current.data), at = keys.indexOf(key);
  const move = (by) => {
    keys.splice(at, 1);
    keys.splice(at + by, 0, key);
    current.data.order = keys;
    keep.touch();
    render();
    document.querySelector(`[data-part="${key}"]`).scrollIntoView({ block: "nearest" });
  };
  const arrow = (text, by, off) => {
    const b = button(text, () => move(by), "link");
    b.disabled = off;
    b.ariaLabel = `${SECTIONS[key]}: ${text.toLowerCase()}`;
    return b;
  };
  const box = el("section", { className: "part" }, el("div", { className: "part-head" },
    el("h3", { textContent: SECTIONS[key] }), arrow("Поднять", -1, at === 0), arrow("Опустить", 1, at === keys.length - 1)), ...content);
  box.dataset.part = key;
  return box;
}

export function render() {
  const page = $("view-resumes");
  const top = page.scrollTop;
  const box = el("div", { className: "page-in" }, el("h2", { textContent: "Резюме" }));
  page.replaceChildren(box);
  if (!current) {
    box.append(el("p", { className: "hint", textContent: "Заполни резюме один раз: из него собирается PDF и по нему пишутся сопроводительные письма. Можно сделать несколько, под разные профили." }),
      el("div", { className: "row" }, button("Создать резюме", () => add("Моё резюме", structuredClone(SAMPLE)), "btn main")));
    return;
  }
  const r = current, d = r.data;
  const note = el("span", { className: "saved", role: "status" });
  // Между перерисовками одной записи сохранялка остаётся прежней, чтобы не терять правку.
  if (keep?.id !== r.id) {
    keep?.flush();
    keep = { id: r.id, ...saver(() => store.update("resumes", r.id, { name: r.name.trim() || "Без названия", data: r.data }), (t) => keep.note(t)) };
  }
  keep.note = (t) => { note.textContent = t; };
  const set = (k) => (value) => { d[k] = value; keep.touch(); };
  const pick = el("select", { ariaLabel: "Какое резюме" }, ...list.map((x) => new Option(x.name, x.id, false, x === r)));
  pick.addEventListener("change", () => { current = list.find((x) => x.id === pick.value); render(); });

  const parts = {
    experience: () => group("experience", "Добавить место работы", (row, s) => [
      el("div", { className: "pair" }, field("Компания", row.company, s("company")), field("Должность", row.role, s("role"))),
      field("Период", row.period, s("period"), { placeholder: "март 2023 – сейчас" }),
      field("Что делал и чего добился, каждый пункт с новой строки", row.text, s("text"), { rows: 5 })]),
    skills: () => [field("Через запятую", d.skills, set("skills"), { rows: 2, placeholder: "SQL, Python, A/B-тесты" })],
    education: () => group("education", "Добавить образование", (row, s) => [
      el("div", { className: "pair" }, field("Учебное заведение", row.place, s("place")), field("Специальность", row.degree, s("degree"))),
      field("Период или год", row.period, s("period"))]),
    languages: () => [field("Какие и на каком уровне", d.languages, set("languages"), { placeholder: "Английский B2" })],
    summary: () => [field("Пара предложений", d.summary, set("summary"), { rows: 3 })],
    extra: () => [field("Курсы, проекты, публикации", d.extra, set("extra"), { rows: 3 })],
  };

  box.append(
    el("div", { className: "row" }, pick,
      button("Новое", () => add("Новое резюме", structuredClone(SAMPLE))),
      button("Сделать копию", () => add(`${r.name} (копия)`.slice(0, 100), structuredClone(d))),
      button("Удалить", drop)),
    field("Название для себя, в PDF не попадает", r.name, (v) => { r.name = v.slice(0, 100); pick.selectedOptions[0].textContent = v; keep.touch(); }),
    el("div", { className: "pair" },
      field("Имя и фамилия", d.full_name, set("full_name")),
      field("Должность", d.position, set("position"), { placeholder: "Продуктовый аналитик" }),
      field("Телефон", d.phone, set("phone")),
      field("Почта", d.email, set("email")),
      field("Город", d.city, set("city")),
      field("Ссылки, через запятую", d.links, set("links"), { placeholder: "t.me/…, github.com/…" })),
    el("p", { className: "hint", textContent: "Телефон, почта, город и ссылки попадают только в PDF. В нейросеть они не отправляются." }),
    el("p", { className: "hint", textContent: "Ниже разделы стоят в том же порядке, что и в PDF. Пустые в PDF не попадут." }),
    ...order(d).map((key) => part(key, parts[key]())),
    el("div", { className: "row bar" }, button("Скачать PDF", () => pdf(), "btn main"),
      button("Посмотреть", () => pdf(window.open("", "_blank"))), note));
  page.scrollTop = top;
}
