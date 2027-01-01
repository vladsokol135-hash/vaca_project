// Источники: список Telegram-каналов и журнал сбора.
import * as store from "./store.js";
import { $, button, el, field, toast } from "./ui.js";

const PAGE = 15;
const LATE_HOURS = 36;

const when = (iso) => new Date(iso).toLocaleString("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

/** «1 вакансия, 2 вакансии, 5 вакансий» */
function count(n, one, few, many) {
  const d = n % 10, h = n % 100;
  const word = d === 1 && h !== 11 ? one : d >= 2 && d <= 4 && (h < 12 || h > 14) ? few : many;
  return `${n.toLocaleString("ru-RU")} ${word}`;
}
const posts = (n) => count(n, "пост", "поста", "постов");
const jobs = (n) => count(n, "вакансия", "вакансии", "вакансий");

/** Имена каналов из ссылок, @имён и просто имён в любом порядке. */
export function channelNames(text) {
  const good = [], bad = [];
  for (const part of text.split(/[\s,;]+/).filter(Boolean)) {
    const name = part.replace(/^(https?:\/\/)?(www\.)?(t\.me|telegram\.me)\/(s\/)?/i, "").replace(/^@/, "").split(/[/?#]/)[0].toLowerCase();
    (/^[a-z][a-z0-9_]{3,31}$/.test(name) && name !== "joinchat" ? good : bad).push(name || part);
  }
  return { good: [...new Set(good)], bad };
}

function channelRow(c, redraw) {
  const act = (work) => async () => {
    try { await work(); await redraw(); } catch (e) { toast(`Не получилось: ${e.message}`); }
  };
  const state = c.error ? `Не читается: ${c.error}. Проверен ${when(c.checked_at)}`
    : c.checked_at ? `Проверен ${when(c.checked_at)}${c.last_post_at ? `, прочитан до поста от ${when(c.last_post_at)}` : ", свежих постов пока не было"}`
    : `Ещё не читался. Первый раз возьмём посты за ${count(c.first_days, "день", "дня", "дней")}`;
  return el("div", { className: "channel" },
    el("a", { href: `https://t.me/s/${c.name}`, target: "_blank", rel: "noopener", textContent: `@${c.name}` }),
    el("p", { className: c.error ? "warn" : "", textContent: c.enabled ? state : `На паузе. ${state}` }),
    el("div", { className: "row" },
      button(c.enabled ? "Пауза" : "Включить", act(() => store.update("channels", c.id, { enabled: !c.enabled })), "link"),
      button("Удалить", act(async () => {
        if (confirm(`Убрать @${c.name} из источников у всех? Уже найденные вакансии останутся.`)) await store.remove("channels", c.id);
      }), "link")));
}

/** Строка журнала по одному запросу HH или каналу. */
export function describe(s) {
  const name = s.kind === "hh" ? `HH, «${s.name}»` : `Telegram, @${s.name}`;
  if (s.error) return { warn: true, text: `${name}: ${s.error}` };
  const parts = [];
  if (s.kind === "hh") {
    if (s.site_total != null) parts.push(`на сайте ${jobs(s.site_total)}`);
    parts.push(`просмотрено ${s.seen}`, `новых ${s.new}`, `всего в базе ${s.in_db}`);
  } else {
    parts.push(`прочитано ${posts(s.seen)}`);
    if (s.seen) parts.push(`новых ${s.new}`);
    if (s.repeats) parts.push(`повторов ${s.repeats}`);
    if (s.short) parts.push(`без текста или слишком коротких ${s.short}`);
    if (s.vacancies != null) parts.push(`найдено ${jobs(s.vacancies)}`, `по запросам подошло ${s.matched}`);
  }
  const limit = s.end === "limit" && (s.kind === "hh" ? "дошли до предела страниц, более старые вакансии не просмотрены"
    : "прочитано не всё, остаток в следующий сбор");
  return { warn: Boolean(limit), text: `${name}: ${parts.join(", ")}${limit ? `. Внимание: ${limit}` : ""}` };
}

function runRow(run, open) {
  const s = run.stats, list = s.sources ?? [], errors = s.errors ?? [];
  const found = list.reduce((n, x) => n + (x.new ?? 0), 0);
  const failed = list.filter((x) => x.error).length;
  const head = s.mode === "parse" ? `только разбор, разобрано ${s.parsed}` : `новых ${found}, разобрано ${s.parsed}`;
  const trouble = errors.length ? "сбор прерван" : failed ? `не прочитано источников: ${failed}` : "";
  const line = (text, warn) => el("li", { className: warn ? "warn" : "", textContent: text });
  const w = s.waiting;
  return el("details", { className: "run", open },
    el("summary", {}, el("b", { textContent: when(run.finished_at) }), head, trouble ? el("span", { className: "warn", textContent: `, ${trouble}` }) : null),
    el("ul", {},
      ...errors.map((e) => line(e, true)),
      ...list.map(describe).map((d) => line(d.text, d.warn)),
      s.mode === "parse" ? null : line(`Открыто страниц вакансий на HH: ${s.fetched}${s.gone ? `, уже закрыты: ${s.gone}` : ""}`),
      line(`Нейросеть разобрала: ${s.parsed}${s.llm_failed ? `, не справилась: ${s.llm_failed}` : ""}`, s.llm_failed > 0),
      w ? line(`В очереди: открыть ${w.found}, разобрать ${w.fetched}. Готово к просмотру: ${w.parsed}. Посты без вакансий: ${w.skipped}`) : null,
      s.url?.startsWith("https://github.com/") ? el("li", {}, el("a", { href: s.url, target: "_blank", rel: "noopener", textContent: "Подробный лог на GitHub" })) : null));
}

export async function show() {
  const box = $("view-sources");
  const message = (text) => box.replaceChildren(el("div", { className: "page-in" }, el("p", { className: "hint", textContent: text })));
  if (!box.childElementCount) message("Загружаю…");
  let channels, runs;
  try {
    [channels, runs] = await Promise.all([store.channels(), store.runs(0, PAGE)]);
  } catch (e) {
    message(`Не удалось загрузить: ${e.message}`);
    return;
  }

  let text = "", days = 14;
  const daysField = field("Дней назад", days, (v) => { days = Number(v); });
  Object.assign(daysField.querySelector("input"), { type: "number", min: 1, max: 90, className: "short" });
  const add = button("Добавить", async () => {
    const { good, bad } = channelNames(text);
    const fresh = good.filter((n) => !channels.some((c) => c.name === n));
    if (bad.length) return toast(`Не похоже на открытый канал: ${bad.join(", ")}`);
    if (!Number.isInteger(days) || days < 1 || days > 90) return toast("Дней может быть от 1 до 90");
    if (!fresh.length) return toast(good.length ? "Эти каналы уже есть" : "Вставь ссылки на каналы");
    add.disabled = true;
    try {
      await store.addChannels(fresh.map((name) => ({ name, first_days: days })));
      await show();
      toast(`Добавлено: ${count(fresh.length, "канал", "канала", "каналов")}`);
    } catch (e) {
      add.disabled = false;
      toast(`Не удалось добавить: ${e.message}`);
    }
  }, "btn main");

  const last = runs.find((r) => r.stats.mode !== "parse");
  const late = last && Date.now() - new Date(last.finished_at) > LATE_HOURS * 3600e3;
  const log = el("div", { className: "list" }, ...runs.map((r, i) => runRow(r, i === 0)));
  let shown = runs.length;
  const more = button("Показать ещё", async () => {
    try {
      const next = await store.runs(shown, PAGE);
      shown += next.length;
      log.append(...next.map((r) => runRow(r, false)));
      more.hidden = next.length < PAGE;
    } catch (e) { toast(`Не удалось загрузить: ${e.message}`); }
  });
  more.hidden = runs.length < PAGE;

  box.replaceChildren(el("div", { className: "page-in" },
    el("h2", { textContent: "Источники" }),
    el("p", { className: "hint", textContent: "Каналы и журнал общие для всех, кто пользуется сайтом. Запросы для HH берутся из профилей." }),
    el("section", { className: "part" }, el("h3", { textContent: "Telegram-каналы" }),
      field("Ссылки или @имена, можно сразу списком", "", (v) => { text = v; }, { rows: 3, placeholder: "https://t.me/канал" }),
      daysField,
      el("p", { className: "hint", textContent: "За сколько дней взять посты в первый раз. Дальше каждый канал дочитывается с того поста, на котором остановились, даже если сбор несколько дней не запускался." }),
      el("div", { className: "row" }, add),
      channels.length ? el("div", { className: "list" }, ...channels.map((c) => channelRow(c, show)))
        : el("p", { className: "hint", textContent: "Каналов пока нет." })),
    el("section", { className: "part" }, el("h3", { textContent: "Журнал сбора" }),
      late ? el("p", { className: "warn", textContent: `Сбор давно не запускался, последний был ${when(last.finished_at)}.` }) : null,
      runs.length ? log : el("p", { className: "hint", textContent: "Сбор ещё не запускался." }),
      el("div", { className: "row" }, more))));
}
