"""SQLite: вакансии, по каким запросам найдены, журнал запусков."""
import json
import sqlite3
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS vacancies (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    external_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT,
    area TEXT,
    salary_from INTEGER,
    salary_to INTEGER,
    currency TEXT,
    salary_gross INTEGER,
    experience TEXT,
    work_formats TEXT,      -- JSON-список
    key_skills TEXT,        -- JSON-список
    description TEXT,       -- очищенный текст вакансии
    requirements TEXT,      -- дальше JSON-списки от LLM
    responsibilities TEXT,
    conditions TEXT,
    nice_to_have TEXT,
    tech_stack TEXT,
    status TEXT NOT NULL DEFAULT 'found',  -- found, fetched, parsed, gone
    llm_attempts INTEGER NOT NULL DEFAULT 0,
    published_at TEXT,
    found_at TEXT NOT NULL,
    fetched_at TEXT,
    parsed_at TEXT,
    UNIQUE (source, external_id)
);
CREATE TABLE IF NOT EXISTS vacancy_queries (
    vacancy_id INTEGER NOT NULL REFERENCES vacancies(id),
    query TEXT NOT NULL,
    PRIMARY KEY (vacancy_id, query)
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    finished_at TEXT NOT NULL,
    stats TEXT NOT NULL
);
"""
LLM_FIELDS = ("requirements", "responsibilities", "conditions", "nice_to_have", "tech_stack")
MAX_LLM_ATTEMPTS = 3


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def add_found(con, source, query, items):
    """Добавляет ссылки без дублей, возвращает число новых."""
    new = 0
    with con:
        for it in items:
            cur = con.execute(
                "INSERT OR IGNORE INTO vacancies"
                " (source, external_id, url, title, company, published_at, found_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (source, it["external_id"], it["url"], it["title"], it["company"],
                 it["published_at"], now()),
            )
            new += cur.rowcount
            con.execute(
                "INSERT OR IGNORE INTO vacancy_queries"
                " SELECT id, ? FROM vacancies WHERE source = ? AND external_id = ?",
                (query, source, it["external_id"]),
            )
    return new


def known_for_query(con, source, query, external_id):
    return con.execute(
        "SELECT 1 FROM vacancies v JOIN vacancy_queries q ON q.vacancy_id = v.id"
        " WHERE v.source = ? AND v.external_id = ? AND q.query = ?",
        (source, external_id, query),
    ).fetchone() is not None


def to_fetch(con, limit):
    return con.execute(
        "SELECT id, url FROM vacancies WHERE status = 'found'"
        " ORDER BY published_at DESC LIMIT ?", (limit,)
    ).fetchall()


def save_details(con, vacancy_id, d):
    row = {**d, "work_formats": json.dumps(d["work_formats"], ensure_ascii=False),
           "key_skills": json.dumps(d["key_skills"], ensure_ascii=False)}
    sets = ", ".join(f"{k} = :{k}" for k in row)
    with con:
        con.execute(
            f"UPDATE vacancies SET {sets}, status = 'fetched', fetched_at = :ts WHERE id = :id",
            {**row, "ts": now(), "id": vacancy_id},
        )


def mark_gone(con, vacancy_id):
    with con:
        con.execute("UPDATE vacancies SET status = 'gone' WHERE id = ?", (vacancy_id,))


def to_parse(con, limit):
    return con.execute(
        "SELECT id, title, company, key_skills, description FROM vacancies"
        " WHERE status = 'fetched' AND llm_attempts < ?"
        " ORDER BY published_at DESC LIMIT ?", (MAX_LLM_ATTEMPTS, limit)
    ).fetchall()


def save_parsed(con, vacancy_id, parsed):
    values = [json.dumps(parsed[f], ensure_ascii=False) for f in LLM_FIELDS]
    sets = ", ".join(f"{f} = ?" for f in LLM_FIELDS)
    with con:
        con.execute(
            f"UPDATE vacancies SET {sets}, status = 'parsed', parsed_at = ? WHERE id = ?",
            (*values, now(), vacancy_id),
        )


def count_llm_failure(con, vacancy_id):
    with con:
        con.execute("UPDATE vacancies SET llm_attempts = llm_attempts + 1 WHERE id = ?", (vacancy_id,))


def log_run(con, stats):
    with con:
        con.execute("INSERT INTO runs (finished_at, stats) VALUES (?, ?)",
                    (now(), json.dumps(stats, ensure_ascii=False)))
