"""Разовый перенос собранного из data/vacancies.db в Supabase. После переноса удалить вместе с базой."""
import json
import os
import sqlite3

from collector import db
from collector.main import ROOT

path = ROOT / "data" / "vacancies.db"
con = sqlite3.connect(path)
con.row_factory = sqlite3.Row
LISTS = ("work_formats", "key_skills", *db.LLM_FIELDS)
rows = []
for r in con.execute("SELECT * FROM vacancies"):
    row = dict(r)
    vid = row.pop("id")
    for f in LISTS:
        row[f] = json.loads(row[f] or "[]")
    if row["salary_gross"] is not None:
        row["salary_gross"] = bool(row["salary_gross"])
    row["queries"] = [q[0] for q in con.execute("SELECT query FROM vacancy_queries WHERE vacancy_id = ?", (vid,))]
    rows.append(row)
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
store = db.Store(os.environ.get("SUPABASE_URL") or cfg["supabase_url"], os.environ["SUPABASE_SECRET_KEY"].strip())
store._call("POST", "vacancies", {"on_conflict": "source,external_id"}, rows, "resolution=ignore-duplicates")
print("Перенесено:", store.counts())
