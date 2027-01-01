// Хранилище макета. При подключении Supabase меняется только этот файл.
const KEY = "vaca-marks";

export async function load() {
  const r = await fetch("demo.json");
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  const vacancies = await r.json();
  const marks = JSON.parse(localStorage.getItem(KEY) || "{}");
  return vacancies.map((v) => ({ ...v, status: "new", letter: "", ...marks[v.id] }));
}

export async function save(v) {
  const marks = JSON.parse(localStorage.getItem(KEY) || "{}");
  marks[v.id] = { status: v.status, letter: v.letter };
  localStorage.setItem(KEY, JSON.stringify(marks));
}
