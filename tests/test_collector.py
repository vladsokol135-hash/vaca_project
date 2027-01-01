import html
import json

import pytest

from collector import db, hh, llm, main

CFG = {"queries": ["a", "b"], "area": 1, "search_in": "name", "max_pages": 5,
       "max_vacancies_per_run": 10, "parse_model": "m", "max_parse_per_run": 10}


def item(i):
    return {"external_id": str(i), "url": f"u/{i}", "title": f"t{i}", "company": "c",
            "published_at": f"2027-01-{i:02d}"}


DETAILS = {"title": "t", "company": "c", "area": "Москва", "salary_from": 1, "salary_to": None,
           "currency": "RUR", "salary_gross": False, "experience": None, "work_formats": ["REMOTE"],
           "key_skills": ["SQL"], "published_at": "2027-01-01", "description": "текст"}


class FakeHH:
    def __init__(self, pages, bad=()):
        self.pages, self.bad, self.searches, self.opened = pages, dict(bad), [], []

    def search(self, query, page, area, search_in):
        self.searches.append((query, page))
        pages = self.pages[query]
        return pages[page], page + 1 < len(pages)

    def vacancy(self, url):
        self.opened.append(url)
        if url in self.bad:
            raise self.bad[url]
        return dict(DETAILS)


class FakeStore:
    def __init__(self, profile_queries=()):
        self.rows, self.profile_queries, self.runs = {}, list(profile_queries), []

    def queries(self):
        return self.profile_queries

    def add_found(self, source, query, items):
        new = 0
        for i in items:
            if i["external_id"] not in self.rows:
                new += 1
                self.rows[i["external_id"]] = {**i, "id": i["external_id"], "status": "found",
                                               "queries": set(), "llm_attempts": 0}
            self.rows[i["external_id"]]["queries"].add(query)
        return new

    def all_known(self, source, query, items):
        return all(query in self.rows.get(i["external_id"], {"queries": ()})["queries"] for i in items)

    def _with(self, status, limit):
        rows = [r for r in self.rows.values() if r["status"] == status]
        return sorted(rows, key=lambda r: r["published_at"], reverse=True)[:limit]

    def to_fetch(self, limit):
        return self._with("found", limit)

    def to_parse(self, limit):
        return self._with("fetched", limit)

    def save_details(self, id, details):
        self.rows[id].update(status="fetched", description=details["description"])

    def mark_gone(self, id):
        self.rows[id]["status"] = "gone"

    def save_parsed(self, id, parsed):
        self.rows[id].update(parsed, status="parsed")

    def count_llm_failure(self, row):
        row["llm_attempts"] += 1

    def counts(self):
        return {s: len(self._with(s, 999)) for s in db.STATUSES}

    def log_run(self, stats):
        self.runs.append(stats)


@pytest.fixture
def store(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    return FakeStore()


def test_dedupe_between_queries_and_runs(store):
    client = FakeHH({"a": [[item(3), item(2)], [item(1)]], "b": [[item(3), item(4)]]})
    stats = main.run(CFG, store, client)
    assert stats["new"] == 4
    assert client.opened == ["u/4", "u/3", "u/2", "u/1"]  # от новых к старым
    assert store.rows["3"]["queries"] == {"a", "b"}

    client.searches.clear(), client.opened.clear()
    stats = main.run(CFG, store, client)
    assert stats["new"] == 0 and client.opened == []
    assert client.searches == [("a", 0), ("b", 0)]  # знакомая страница: дальше не листаем


def test_profile_queries_replace_config(store):
    store.profile_queries = ["b"]
    client = FakeHH({"b": [[item(1)]]})
    main.run(CFG, store, client)
    assert client.searches == [("b", 0)]


def test_block_keeps_progress_and_gone_is_skipped(store):
    client = FakeHH({"a": [[item(3), item(2), item(1)]], "b": [[]]},
                    {"u/3": hh.Gone(), "u/1": hh.Blocked("HTTP 403")})
    stats = main.run(CFG, store, client)
    assert "403" in stats["error"]
    assert stats["waiting"] == {"gone": 1, "fetched": 1, "found": 1, "parsed": 0}


def test_llm_result_saved_and_bad_answer_retried(store, monkeypatch):
    class FakeParser:
        usage = {}
        restored = 0

        def __init__(self, model):
            pass

        def parse(self, row):
            if row["id"] == "2":
                raise llm.BadAnswer("refusal")
            return {f: [f] for f in db.LLM_FIELDS}

    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    monkeypatch.setattr(llm, "Parser", FakeParser)
    main.run(CFG, store, FakeHH({"a": [[item(1), item(2)]], "b": [[]]}))
    assert store.rows["1"]["status"] == "parsed" and store.rows["1"]["requirements"] == ["requirements"]
    assert store.rows["2"]["status"] == "fetched" and store.rows["2"]["llm_attempts"] == 1


def test_page_parsing():
    state = {"vacancySearchResult": {
        "vacancies": [{"vacancyId": 7, "name": "A & B", "company": {"visibleName": "C"},
                       "publicationTime": {"$": "2027-01-01"}}],
        "paging": {"next": {"page": 1, "disabled": True}}}}
    page = f'<template id="HH-Lux-InitialState">{html.escape(json.dumps(state))}</template>'
    items, has_next = hh.parse_search(hh.page_state(page))
    assert items[0]["title"] == "A & B" and items[0]["url"].endswith("/vacancy/7")
    assert has_next is False
    assert hh.page_state("<html>404</html>") is None


def test_html_to_text():
    assert hh.html_to_text("<p>Мы <b>ищем</b>:</p><ul><li>SQL</li> <li><p>Python</p></li></ul>") == \
        "Мы ищем:\n- SQL\n- Python"


def test_bare_404_is_block(monkeypatch):
    class R:
        status_code, text = 404, "<html>404 Not Found</html>"
    client = hh.Client(pause=0)
    monkeypatch.setattr(client.session, "get", lambda *a, **k: R)
    with pytest.raises(hh.Blocked):
        client.vacancy("https://hh.ru/vacancy/1")


def test_deepseek_answers(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "x")
    good = json.dumps({f: ["п"] for f in db.LLM_FIELDS})
    replies = [(good, "stop"), ("{}", "stop"), ("", "stop"), (good[:20], "length")]

    def call(self, method, path, body=None):
        if path == "/models":
            return {"data": [{"id": "m"}]}
        text, reason = replies.pop(0)
        return {"choices": [{"message": {"content": text}, "finish_reason": reason}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2}}

    monkeypatch.setattr(llm.Parser, "_call", call)
    row = {"title": "t", "company": "c", "key_skills": [], "description": "d"}
    parser = llm.Parser("m")
    assert parser.parse(row)["requirements"] == ["п"]
    for _ in range(3):
        with pytest.raises(llm.BadAnswer):
            parser.parse(row)
    assert parser.usage == {"input": 40, "output": 8}
    with pytest.raises(llm.Unavailable):
        llm.Parser("другая")


def test_nothing_from_source_is_lost():
    parsed = {"responsibilities": ["Строить отчёты", "Проверять гипотезы"], "requirements": ["SQL"],
              "nice_to_have": [], "conditions": ["ДМС"], "tech_stack": []}
    source = "О нас\nМы делаем игры для детей и взрослых\nЧто для нас важно\nЗадачи:\n- Строить отчёты; проверять гипотезы\n- SQL\n- ДМС\n- Дружный коллектив"
    result, restored = llm.add_missing(parsed, source)
    assert result["conditions"] == ["ДМС", "Мы делаем игры для детей и взрослых", "Дружный коллектив"]
    assert restored == 2
