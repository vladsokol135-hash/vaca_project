"""Запуск: python -m collector.main [--parse-only]"""
import json
import os
import sys
from pathlib import Path

from collector import db, hh, llm

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "hh"


def collect_links(store, client, cfg, query):
    """Листает выдачу от новых к старым, пока на странице есть незнакомые вакансии."""
    found = []
    for page in range(cfg["max_pages"]):
        items, has_next = client.search(query, page, cfg["area"], cfg["search_in"])
        found += items
        if not has_next or not items:
            break
        if store.all_known(SOURCE, query, items):
            break
    # Пишем разом: если поиск оборвался, в следующий раз он пройдёт заново целиком.
    return len(found), store.add_found(SOURCE, query, found)


def fetch_details(store, client, limit, stats):
    for row in store.to_fetch(limit):
        try:
            store.save_details(row["id"], client.vacancy(row["url"]))
            stats["fetched"] += 1
        except hh.Gone:
            store.mark_gone(row["id"])
            stats["gone"] += 1


def parse_texts(store, cfg, stats):
    if not os.environ.get("DEEPSEEK_API_KEY"):
        print("LLM: ключа DEEPSEEK_API_KEY нет, тексты сохранены и ждут разбора")
        return
    parser = None
    try:
        parser = llm.Parser(cfg["parse_model"])
        for row in store.to_parse(cfg["max_parse_per_run"]):
            try:
                store.save_parsed(row["id"], parser.parse(row))
                stats["parsed"] += 1
            except llm.BadAnswer as e:
                store.count_llm_failure(row)
                stats["llm_failed"] += 1
                print(f"LLM: {row['title']}: {e}")
    except llm.Unavailable as e:
        stats["error"] = f"LLM: {e}"
        print(f"LLM остановлен: {e}")
    if parser:
        stats["tokens"] = parser.usage
        stats["restored_lines"] = parser.restored


def collect(cfg, store, client, stats):
    try:
        for query in store.queries() or cfg["queries"]:
            total, new = collect_links(store, client, cfg, query)
            stats["links"][query] = total
            stats["new"] += new
            print(f"{query}: ссылок {total}, новых {new}")
        fetch_details(store, client, cfg["max_vacancies_per_run"], stats)
    except hh.Blocked as e:
        stats["error"] = f"HH: {e}"
        print(f"HH остановил сбор: {e}")


def run(cfg, store, client=None):
    """Без client — только разбор уже скачанных текстов."""
    stats = {"links": {}, "new": 0, "fetched": 0, "gone": 0, "parsed": 0, "llm_failed": 0}
    if client:
        collect(cfg, store, client, stats)
    parse_texts(store, cfg, stats)
    stats["waiting"] = store.counts()
    store.log_run(stats)
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return stats


def main():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    key = os.environ.get("SUPABASE_SECRET_KEY", "").strip()
    if not key:
        print("Секрета SUPABASE_SECRET_KEY нет, сбор пропущен")
        return
    store = db.Store(cfg["supabase_url"], key)
    client = None if "--parse-only" in sys.argv else hh.Client(cfg["pause_seconds"])
    stats = run(cfg, store, client)
    sys.exit(1 if "error" in stats else 0)


if __name__ == "__main__":
    main()
