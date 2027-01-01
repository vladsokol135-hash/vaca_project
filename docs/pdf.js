// Сборка PDF с настоящим текстом: его можно выделить, и его читают системы подбора.
const ACCENT = "#0b6b57", MUTED = "#5c6b67", LINE = "#cfd8d5";

function script(src) {
  return new Promise((done, fail) => {
    const s = document.createElement("script");
    s.src = src;
    s.onload = done;
    s.onerror = () => fail(new Error("не загрузился модуль PDF"));
    document.head.append(s);
  });
}

let loaded;
function library() {
  loaded ??= script("vendor/pdfmake.min.js").then(() => script("vendor/vfs_fonts.js")).catch((e) => { loaded = null; throw e; });
  return loaded;
}

const clean = (s) => String(s ?? "").trim();
const lines = (s) => clean(s).split("\n").map((x) => x.replace(/^[-–—•*]\s*/, "").trim()).filter(Boolean);
const list = (s) => clean(s).split(",").map((x) => x.trim()).filter(Boolean);

function heading(text) {
  return [
    { text, fontSize: 12.5, bold: true, color: ACCENT, margin: [0, 15, 0, 3] },
    { canvas: [{ type: "line", x1: 0, y1: 0, x2: 499, y2: 0, lineWidth: 0.7, lineColor: LINE }], margin: [0, 0, 0, 7] },
  ];
}

/** Запись с периодом справа; шапка не отрывается от первого пункта. */
function entry(title, place, period, points = []) {
  const bullets = (items, top) => ({ ul: items, markerColor: ACCENT, margin: [0, top, 0, 0] });
  const head = {
    columns: [
      { width: "*", stack: [title && { text: title, bold: true, fontSize: 11 }, place && { text: place, color: MUTED }].filter(Boolean) },
      { width: 130, text: period, alignment: "right", color: MUTED },
    ],
    columnGap: 12,
  };
  return [{ unbreakable: true, stack: [head, ...(points.length ? [bullets(points.slice(0, 1), 3)] : [])] },
    ...(points.length > 1 ? [bullets(points.slice(1), 0)] : []), { text: "", margin: [0, 0, 0, 7] }];
}

export function definition(d) {
  const contacts = [clean(d.city), clean(d.phone), clean(d.email)].filter(Boolean);
  const links = list(d.links).map((x) => ({ text: x, color: ACCENT, link: /^https?:\/\//i.test(x) ? x : `https://${x}` }));
  const contactLine = [...contacts.map((text) => ({ text })), ...links].flatMap((x, i) => (i ? [{ text: "   |   ", color: LINE }, x] : [x]));
  const content = [{ text: clean(d.full_name) || "Резюме", fontSize: 23, bold: true }];
  if (clean(d.position)) content.push({ text: clean(d.position), fontSize: 13.5, color: ACCENT, margin: [0, 1, 0, 0] });
  if (contactLine.length) content.push({ text: contactLine, color: MUTED, margin: [0, 7, 0, 0] });

  // Заголовок держится вместе с первым блоком раздела, чтобы не остаться один внизу страницы.
  const section = (title, [first, ...rest]) => {
    if (first) content.push({ unbreakable: true, stack: [...heading(title), first] }, ...rest);
  };
  const paragraphs = (s) => clean(s) ? [{ text: clean(s) }] : [];
  section("О себе", paragraphs(d.summary));
  section("Навыки", list(d.skills).length ? [{ text: list(d.skills).join(", ") }] : []);
  section("Опыт работы", (d.experience ?? [])
    .filter((r) => [r.company, r.role, r.period, r.text].some(clean))
    .flatMap((r) => entry(clean(r.role) || clean(r.company), clean(r.role) && clean(r.company), clean(r.period), lines(r.text))));
  section("Образование", (d.education ?? [])
    .filter((r) => [r.place, r.degree, r.period].some(clean))
    .flatMap((r) => entry(clean(r.place), clean(r.degree), clean(r.period))));
  section("Языки", paragraphs(d.languages));
  section("Дополнительно", paragraphs(d.extra));

  return {
    pageSize: "A4",
    pageMargins: [48, 44, 48, 44],
    info: { title: [clean(d.full_name), clean(d.position)].filter(Boolean).join(", ") || "Резюме" },
    defaultStyle: { font: "Roboto", fontSize: 10.5, lineHeight: 1.22, color: "#1b2422" },
    content,
  };
}

/** win — заранее открытая вкладка: после ожидания браузер её уже не разрешит. */
export async function build(resume, win) {
  await library();
  const d = resume.data;
  const doc = window.pdfMake.createPdf(definition(d));
  if (win) return doc.open(win);
  const name = [clean(d.full_name), clean(d.position)].filter(Boolean).join(" - ") || resume.name;
  return doc.download(`${name.replace(/[\\/:*?"<>|]+/g, " ")}.pdf`);
}
