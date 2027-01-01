"""Запуск: python -m collector.main [--parse-only]"""
import json
import os
import sys
from pathlib import Path

from collector import db, hh, llm

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "hh"


def collect_links(con, client, cfg, query):
    """Листает выдачу от новых к старым, пока на странице есть незнакомые вакансии."""
    found = []
    for page in range(cfg["max_pages"]):
        items, has_next = client.search(query, page, cfg["area"], cfg["search_in"])
        found += items
        if not has_next or not items:
            break
        if all(db.known_for_query(con, SOURCE, query, i["external_id"]) for i in items):
            break
    # Пишем разом: если поиск оборвался, в следующий раз он пройдёт заново целиком.
    return len(found), db.add_found(con, SOURCE, query, found)


def fetch_details(con, client, limit, stats):
    for row in db.to_fetch(con, limit):
        try:
            db.save_details(con, row["id"], client.vacancy(row["url"]))
            stats["fetched"] += 1
        except hh.Gone:
            db.mark_gone(con, row["id"])
            stats["gone"] += 1


def parse_texts(con, cfg, stats):
    if not os.environ.get("DEEPSEEK_API_KEY"):
        print("LLM: ключа DEEPSEEK_API_KEY нет, тексты сохранены и ждут разбора")
        return
    parser = None
    try:
        parser = llm.Parser(cfg["parse_model"])
        for row in db.to_parse(con, cfg["max_parse_per_run"]):
            try:
                db.save_parsed(con, row["id"], parser.parse(row))
                stats["parsed"] += 1
            except llm.BadAnswer as e:
                db.count_llm_failure(con, row["id"])
                stats["llm_failed"] += 1
                print(f"LLM: {row['title']}: {e}")
    except llm.Unavailable as e:
        stats["error"] = f"LLM: {e}"
        print(f"LLM остановлен: {e}")
    if parser:
        stats["tokens"] = parser.usage
        stats["restored_lines"] = parser.restored


def collect(cfg, con, client, stats):
    try:
        for query in cfg["queries"]:
            total, new = collect_links(con, client, cfg, query)
            stats["links"][query] = total
            stats["new"] += new
            print(f"{query}: ссылок {total}, новых {new}")
        fetch_details(con, client, cfg["max_vacancies_per_run"], stats)
    except hh.Blocked as e:
        stats["error"] = f"HH: {e}"
        print(f"HH остановил сбор: {e}")


def run(cfg, con, client=None):
    """Без client — только разбор уже скачанных текстов."""
    stats = {"links": {}, "new": 0, "fetched": 0, "gone": 0, "parsed": 0, "llm_failed": 0}
    if client:
        collect(cfg, con, client, stats)
    parse_texts(con, cfg, stats)
    stats["waiting"] = dict(con.execute("SELECT status, count(*) FROM vacancies GROUP BY status").fetchall())
    db.log_run(con, stats)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return stats


def main():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    path = Path(os.environ.get("DB_PATH") or ROOT / "data" / "vacancies.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    con = db.connect(path)
    try:
        client = None if "--parse-only" in sys.argv else hh.Client(cfg["pause_seconds"])
        stats = run(cfg, con, client)
    finally:
        con.close()
    sys.exit(1 if "error" in stats else 0)


if __name__ == "__main__":
    main()
