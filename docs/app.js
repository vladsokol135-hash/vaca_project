import * as jobs from "./jobs.js";
import * as resume from "./resume.js";
import * as settings from "./settings.js";
import * as sources from "./sources.js";
import * as store from "./store.js";
import { $, button } from "./ui.js";

const VIEWS = { jobs: "Вакансии", resumes: "Резюме", sources: "Источники", settings: "Настройки" };
const LAST = "vaca-profile";
let profiles = [], profile = null, view = "jobs";

function fatal(text) {
  $("login").hidden = $("app").hidden = true;
  $("fatal").textContent = text;
  $("fatal").hidden = false;
}

function fillProfiles() {
  $("profile").replaceChildren(...profiles.map((p) => new Option(p.name || "Без названия", p.id, false, p === profile)));
}

const ctx = () => ({
  profile, profiles,
  renamed: fillProfiles,
  changed: async (next) => {
    profiles = await store.profiles();
    profile = profiles.find((p) => p.id === next?.id) ?? profiles[0];
    fillProfiles();
    show("settings");
  },
});

async function show(next) {
  await Promise.all([resume.flush(), settings.flush()]);
  view = next;
  $("toast").hidden = true;
  localStorage.setItem(LAST, profile.id);
  $("views").replaceChildren(...Object.entries(VIEWS).map(([id, name]) => {
    const b = button(name, () => show(id), "");
    b.setAttribute("aria-current", id === view);
    return b;
  }));
  for (const id of Object.keys(VIEWS)) $(`view-${id}`).hidden = id !== view;
  document.body.classList.remove("reading");
  if (view === "jobs") jobs.show(profile);
  if (view === "resumes") resume.render();
  if (view === "sources") sources.show();
  if (view === "settings") settings.render(ctx());
}

async function start() {
  $("login").hidden = true;
  [profiles] = await Promise.all([store.profiles(), resume.load()]);
  if (!profiles.length) {
    await settings.newProfile("Продуктовый аналитик", ["продуктовый аналитик"]);
    await settings.newProfile("Аналитик данных", ["аналитик данных"]);
    profiles = await store.profiles();
  }
  profile = profiles.find((p) => p.id === localStorage.getItem(LAST)) ?? profiles[0];
  fillProfiles();
  $("app").hidden = false;
  await show("jobs");
}

// Первое резюме сразу подходит всем профилям, где оно ещё не выбрано.
resume.whenFirst((r) => Promise.all(profiles.filter((p) => !p.resume_id).map(async (p) => {
  await store.update("profiles", p.id, { resume_id: r.id });
  p.resume_id = r.id;
})));

$("profile").addEventListener("change", (e) => {
  profile = profiles.find((p) => p.id === e.target.value);
  show(view);
});
$("logout").addEventListener("click", async () => {
  await Promise.all([resume.flush(), settings.flush()]);
  await store.logout();
  location.reload();
});
$("login").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target, submit = form.querySelector("button");
  submit.disabled = true;
  $("login-error").textContent = "";
  try {
    await store.login(form.email.value.trim(), form.password.value);
    form.reset();
    await start();
  } catch (err) {
    $("login").hidden = false;
    $("login-error").textContent = err.message;
  }
  submit.disabled = false;
});

if (!store.ready) fatal("Сайт готов, но база ещё не подключена.");
else {
  try {
    if (await store.session()) await start();
    else $("login").hidden = false;
  } catch (e) {
    fatal(`Не удалось загрузить данные: ${e.message}. Обнови страницу.`);
  }
}
