// Всё общение с Supabase. Чужие данные закрыты правилами самой базы.
import { KEY, URL } from "./config.js";

export const ready = Boolean(KEY);
const db = ready ? window.supabase.createClient(URL, KEY) : null;
const LIST = "id,title,company,salary_from,salary_to,currency,salary_gross,published_at";

async function ok(request) {
  const { data, error } = await request;
  if (error) throw new Error(error.message);
  return data;
}

export async function session() {
  return (await db.auth.getSession()).data.session;
}

export async function login(email, password) {
  const { error } = await db.auth.signInWithPassword({ email, password });
  if (error) throw new Error(error.code === "invalid_credentials" ? "Неверная почта или пароль" : error.message);
}

export const logout = () => db.auth.signOut({ scope: "local" });

export const profiles = () => ok(db.from("profiles").select("*").order("created_at"));
export const resumes = () => ok(db.from("resumes").select("*").order("created_at"));
export const channels = () => ok(db.from("channels").select("*").order("name"));
export const addChannels = (rows) => ok(db.from("channels").insert(rows));
export const runs = (from, count) => ok(db.from("runs").select("*").order("id", { ascending: false }).range(from, from + count - 1));
export const create = (table, row) => ok(db.from(table).insert(row).select().single());
export const remove = (table, id) => ok(db.from(table).delete().eq("id", id));
// Если строки уже нет, single() вернёт ошибку, и правка не пропадёт молча.
export const update = (table, id, row) => ok(db.from(table).update(row).eq("id", id).select("id").single());

async function pages(make) {
  const rows = [];
  for (;;) {
    const part = await ok(make().range(rows.length, rows.length + 999));
    rows.push(...part);
    if (part.length < 1000) return rows;
  }
}

/** Вакансии по запросам профиля вместе с его отметками, от новых к старым. */
export async function vacancies(profile) {
  if (!profile.queries.length) return [];
  const queries = profile.queries.map(normalize);
  const [rows, marks] = await Promise.all([
    pages(() => db.from("vacancies").select(LIST).overlaps("queries", queries)
      .order("published_at", { ascending: false }).order("id")),
    pages(() => db.from("marks").select("vacancy_id,status,letter").eq("profile_id", profile.id).order("vacancy_id")),
  ]);
  const byId = new Map(marks.map((m) => [m.vacancy_id, m]));
  return rows.map((v) => ({ ...v, status: byId.get(v.id)?.status ?? "new", letter: byId.get(v.id)?.letter ?? "" }));
}

export const normalize = (q) => q.toLowerCase().trim().replace(/\s+/g, " ");

export const details = (id) => ok(db.from("vacancies")
  .select("url,area,experience,work_formats,description,responsibilities,requirements,nice_to_have,conditions,tech_stack")
  .eq("id", id).single());

export const mark = (profileId, vacancyId, values) => ok(db.from("marks").upsert(
  { profile_id: profileId, vacancy_id: vacancyId, updated_at: new Date().toISOString(), ...values }));

export async function writeLetter(profileId, vacancyId) {
  const { data, error } = await db.functions.invoke("letter", { body: { profile_id: profileId, vacancy_id: vacancyId } });
  if (!error) return data.letter;
  const body = await error.context?.json?.().catch(() => null);
  throw new Error(body?.error ?? "Сервис писем не отвечает, попробуй позже");
}
