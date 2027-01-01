// Профили: запросы, резюме и промпт письма.
import * as resume from "./resume.js";
import * as store from "./store.js";
import { $, button, el, field, saver, toast } from "./ui.js";

const PROMPT = `Напиши короткое живое письмо на 120–180 слов на языке вакансии.
Начни с того, почему мой опыт подходит под главные задачи этой вакансии, и приведи 2–3 конкретных примера из резюме.
Пиши просто и по делу, без канцелярита и фраз вроде «с большим интересом ознакомился».
Если в вакансии просят что-то написать или ответить на вопрос, сделай это.
В конце предложи созвониться и подпишись моим именем.`;

export const newProfile = (name, queries, resumeId = null) =>
  store.create("profiles", { name, queries, resume_id: resumeId, letter_prompt: PROMPT });

let keep = null;
export const flush = () => keep?.flush();

/** ctx: { profile, profiles, changed(profile) } */
export function render(ctx) {
  const p = ctx.profile;
  const note = el("span", { className: "saved", role: "status" });
  keep?.flush();
  keep = saver(async () => {
    await store.update("profiles", p.id, { name: p.name.trim() || "Без названия", queries: p.queries, resume_id: p.resume_id, letter_prompt: p.letter_prompt });
  }, (t) => { note.textContent = t; });

  const pick = el("select", {}, new Option("не выбрано", ""), ...resume.all().map((r) => new Option(r.name, r.id, false, r.id === p.resume_id)));
  pick.addEventListener("change", () => { p.resume_id = pick.value || null; keep.touch(); });

  $("view-settings").replaceChildren(el("div", { className: "page-in" },
    el("h2", { textContent: "Настройки профиля" }),
    field("Название", p.name, (v) => { p.name = v.slice(0, 100); ctx.renamed(); keep.touch(); }),
    field("Что искать, каждый запрос с новой строки", p.queries.join("\n"), (v) => {
      p.queries = [...new Set(v.split("\n").map(store.normalize).filter(Boolean))].slice(0, 10);
      keep.touch();
    }, { rows: 3 }),
    el("p", { className: "hint", textContent: "На HH поиск идёт по названию вакансии в Москве. Посты из Telegram к запросам относит нейросеть. До 10 запросов. Вакансии по новым запросам появятся после ближайшего ночного сбора." }),
    el("label", { className: "field", textContent: "Резюме для писем" }, pick),
    field("Как писать сопроводительное письмо", p.letter_prompt, (v) => { p.letter_prompt = v; keep.touch(); }, { rows: 8 }),
    el("p", { className: "hint", textContent: "Выдумывать опыт, которого нет в резюме, нейросети запрещено отдельно, писать это сюда не нужно." }),
    el("div", { className: "row" }, note),
    el("div", { className: "row" },
      button("Добавить профиль", async () => {
        try {
          await keep.flush();
          ctx.changed(await newProfile("Новый профиль", [], p.resume_id));
        } catch (e) { toast(`Не удалось добавить: ${e.message}`); }
      }),
      ctx.profiles.length > 1 ? button("Удалить этот профиль", async () => {
        if (!confirm(`Удалить профиль «${p.name}» вместе с его отметками и письмами? Вернуть их будет нельзя.`)) return;
        try {
          await keep.flush();
          await store.remove("profiles", p.id);
          ctx.changed(null);
        } catch (e) { toast(`Не удалось удалить: ${e.message}`); }
      }) : null)));
}
