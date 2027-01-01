"""Запуск: python -m collector.main [--parse-only]"""
import json
import os
import sys
from pathlib import Path

from collector import db, hh, llm, telegram

ROOT = Path(__file__).resolve().parent.parent


def collect_query(store, client, cfg, query, log):
    """Листает выдачу от новых к старым, пока на странице есть незнакомые вакансии."""
    found = []
    log["end"] = "limit"
    for page in range(cfg["max_pages"]):
        items, has_next, log["site_total"] = client.search(query, page, cfg["area"], cfg["search_in"])
        found += items
        log["pages"] = page + 1
        if not has_next or not items:
            log["end"] = "start"
            break
        if store.all_known("hh", query, items):
            log["end"] = "known"
            break
    # Пишем разом: если поиск оборвался, в следующий раз он пройдёт заново целиком.
    log["seen"] = len(found)
    log["new"] = store.add_found("hh", query, found)
    log["in_db"] = store.count_query("hh", query)


def collect_hh(store, client, cfg, queries, stats):
    logs = [{"kind": "hh", "name": q} for q in queries]
    stats["sources"] += logs
    try:
        for log in logs:
            try:
                collect_query(store, client, cfg, log["name"], log)
            except hh.Blocked as e:
                log["error"] = str(e)
                raise
        for row in store.to_fetch(cfg["max_vacancies_per_run"]):
            try:
                store.save_details(row["id"], client.vacancy(row["url"]))
                stats["fetched"] += 1
            except hh.Gone:
                store.mark_gone(row["id"])
                stats["gone"] += 1
    except hh.Blocked as e:
        stats["errors"].append(f"HH остановил сбор: {e}")
        for log in logs:
            if "seen" not in log:
                log.setdefault("error", "не проверен: HH остановил сбор раньше")


def collect_telegram(store, client, stats):
    for channel in store.channels():
        log = {"kind": "telegram", "name": channel["name"]}
        stats["sources"].append(log)
        try:
            posts, log["pages"], complete = client.new_posts(
                channel["name"], channel["last_post_id"], channel["first_days"])
        except telegram.Unavailable as e:
            log["error"] = str(e)
            store.channel_checked(channel["id"], error=str(e))
            continue
        log["end"] = "known" if complete else "limit"
        texts = [p for p in posts if len(p["description"]) >= telegram.MIN_LENGTH]
        log["seen"] = len(posts)
        log["short"] = len(posts) - len(texts)
        log["new"] = store.add_posts("telegram", [
            {**p, "title": p["description"].splitlines()[0][:200], "text_hash": telegram.text_hash(p["description"])}
            for p in texts])
        log["repeats"] = len(texts) - log["new"]
        # Курсор двигаем только после записи постов: при сбое они прочитаются заново.
        last = {"last_post_id": posts[-1]["number"], "last_post_at": posts[-1]["published_at"]} if posts else {}
        store.channel_checked(channel["id"], error=None, **last)


def parse_texts(store, cfg, queries, stats):
    if not os.environ.get("DEEPSEEK_API_KEY"):
        stats["errors"].append("LLM: ключа DEEPSEEK_API_KEY нет, тексты ждут разбора")
        return
    channels = {s["name"]: s for s in stats["sources"] if s["kind"] == "telegram"}
    parser = None
    try:
        parser = llm.Parser(cfg["parse_model"])
        for row in store.to_parse(cfg["max_parse_per_run"]):
            try:
                if row["source"] == "telegram":
                    vacancies = parser.parse_post(row, queries)
                    store.save_post(row, vacancies)
                    log = channels.get(row["external_id"].split("/")[0], {})
                    log["vacancies"] = log.get("vacancies", 0) + len(vacancies)
                    log["matched"] = log.get("matched", 0) + sum(bool(v["queries"]) for v in vacancies)
                else:
                    store.save_parsed(row["id"], parser.parse(row))
                stats["parsed"] += 1
            except llm.BadAnswer as e:
                store.count_llm_failure(row)
                stats["llm_failed"] += 1
                print(f"LLM: {row['title']}: {e}")
    except llm.Unavailable as e:
        stats["errors"].append(f"LLM остановлен: {e}")
    if parser:
        stats["tokens"] = parser.usage
        stats["restored_lines"] = parser.restored


def run(cfg, store, hh_client=None, tg_client=None):
    """Без клиентов — только разбор уже скачанных текстов. Журнал пишется и при сбое."""
    stats = {"started_at": db.now(), "mode": "collect" if hh_client or tg_client else "parse",
             "sources": [], "fetched": 0, "gone": 0, "parsed": 0, "llm_failed": 0, "errors": []}
    if run_id := os.environ.get("GITHUB_RUN_ID"):
        stats["url"] = f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{run_id}"
    try:
        queries = store.queries() or cfg["queries"]
        if hh_client:
            collect_hh(store, hh_client, cfg, queries, stats)
        if tg_client:
            collect_telegram(store, tg_client, stats)
        parse_texts(store, cfg, queries, stats)
        stats["waiting"] = store.counts()
    except Exception as e:
        stats["errors"].append(f"Сбой: {type(e).__name__}: {e}"[:500])
        raise
    finally:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        store.log_run(stats)
    return stats


def main():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    key = os.environ.get("SUPABASE_SECRET_KEY", "").strip()
    if not key:
        print("Секрета SUPABASE_SECRET_KEY нет, сбор пропущен")
        return
    store = db.Store(cfg["supabase_url"], key)
    clients = () if "--parse-only" in sys.argv else (hh.Client(cfg["pause_seconds"]), telegram.Client())
    stats = run(cfg, store, *clients)
    sys.exit(1 if stats["errors"] else 0)


if __name__ == "__main__":
    main()
