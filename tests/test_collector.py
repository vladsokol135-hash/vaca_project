import html
import json

import pytest

from collector import db, hh, llm, main, telegram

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
        return pages[page], page + 1 < len(pages), sum(map(len, pages))

    def vacancy(self, url):
        self.opened.append(url)
        if url in self.bad:
            raise self.bad[url]
        return dict(DETAILS)


class FakeStore:
    def __init__(self, profile_queries=()):
        self.rows, self.profile_queries, self.runs = {}, list(profile_queries), []
        self.channel_rows = []

    def queries(self):
        return self.profile_queries

    def add_found(self, source, query, items):
        new = 0
        for i in items:
            if i["external_id"] not in self.rows:
                new += 1
                self.rows[i["external_id"]] = {**i, "id": i["external_id"], "source": source, "status": "found",
                                               "queries": set(), "llm_attempts": 0}
            self.rows[i["external_id"]]["queries"].add(query)
        return new

    def all_known(self, source, query, items):
        return all(query in self.rows.get(i["external_id"], {"queries": ()})["queries"] for i in items)

    def channels(self):
        return self.channel_rows

    def add_posts(self, source, posts):
        fresh = [p for p in posts if p["text_hash"] not in {r.get("text_hash") for r in self.rows.values()}]
        for p in fresh:
            self.rows[p["external_id"]] = {**p, "id": p["external_id"], "source": source, "status": "fetched", "llm_attempts": 0}
        return len(fresh)

    def channel_checked(self, id, **values):
        next(c for c in self.channel_rows if c["id"] == id).update(values)

    def save_post(self, row, vacancies):
        row.update(status="parsed" if vacancies else "skipped", vacancies=vacancies)

    def count_query(self, source, query):
        return sum(query in r["queries"] for r in self.rows.values())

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
    assert [(s["seen"], s["new"], s["end"], s["in_db"]) for s in stats["sources"]] == [(3, 3, "start", 3), (2, 1, "start", 2)]
    assert client.opened == ["u/4", "u/3", "u/2", "u/1"]  # от новых к старым
    assert store.rows["3"]["queries"] == {"a", "b"}

    client.searches.clear(), client.opened.clear()
    stats = main.run(CFG, store, client)
    assert [s["new"] for s in stats["sources"]] == [0, 0] and client.opened == []
    assert stats["sources"][0]["end"] == "known"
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
    assert "403" in stats["errors"][0] and store.runs == [stats]
    assert stats["waiting"] == {"gone": 1, "fetched": 1, "found": 1, "parsed": 0, "skipped": 0}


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
        "paging": {"next": {"page": 1, "disabled": True}}, "totalResults": 1}}
    page = f'<template id="HH-Lux-InitialState">{html.escape(json.dumps(state))}</template>'
    items, has_next, total = hh.parse_search(hh.page_state(page))
    assert items[0]["title"] == "A & B" and items[0]["url"].endswith("/vacancy/7")
    assert has_next is False and total == 1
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


def page(numbers, text="Ищем аналитика данных в команду, подробности по ссылке, номер {}"):
    return [{"number": n, "external_id": f"ch/{n}", "url": f"https://t.me/ch/{n}",
             "published_at": f"2027-01-01T00:00:{n % 60:02d}+00:00", "description": text.format(n)} for n in numbers]


class FakeTelegram(telegram.Client):
    """20 постов на странице, как в настоящем канале."""
    def __init__(self, last):
        self.last, self.calls = last, 0

    def page(self, channel, before=None, after=None):
        self.calls += 1
        if channel == "closed":
            raise telegram.Unavailable("закрыт")
        if after:
            return page(range(after + 1, min(after + 20, self.last) + 1))
        top = (before or self.last + 1) - 1
        return page(range(max(1, top - 19), top + 1))


def test_telegram_reads_exactly_what_was_missed(store):
    store.channel_rows = [{"id": 1, "name": "closed", "last_post_id": 0, "first_days": 14},
                          {"id": 2, "name": "ch", "last_post_id": 100, "first_days": 14}]
    stats = main.run(CFG, store, None, FakeTelegram(155))
    closed, ch = stats["sources"]
    assert closed["error"] == "закрыт" and store.channel_rows[0]["error"] == "закрыт"
    assert (ch["seen"], ch["new"], ch["pages"], ch["end"]) == (55, 55, 4, "known")
    assert sorted(r["number"] for r in store.rows.values()) == list(range(101, 156))
    assert store.channel_rows[1]["last_post_id"] == 155

    client = FakeTelegram(155)
    assert main.run(CFG, store, None, client)["sources"][1]["seen"] == 0 and client.calls == 2


def test_telegram_continues_after_limit_without_gaps(store, monkeypatch):
    monkeypatch.setattr(telegram, "MAX_PAGES", 3)
    store.channel_rows = [{"id": 2, "name": "ch", "last_post_id": 1, "first_days": 14}]
    ends = [main.run(CFG, store, None, FakeTelegram(95))["sources"][0]["end"] for _ in range(3)]
    assert ends == ["limit", "limit", "known"]
    assert sorted(r["number"] for r in store.rows.values()) == list(range(2, 96))


def test_telegram_first_read_stops_at_date(monkeypatch):
    client = FakeTelegram(100)
    old = client.page
    client.page = lambda *a, **k: [{**p, "published_at": "2020" if p["number"] <= 70 else "9999"} for p in old(*a, **k)]
    posts, pages, complete = client.new_posts("ch", 0, 14)
    assert [p["number"] for p in posts] == list(range(71, 101)) and (pages, complete) == (2, True)


def test_cursor_stays_when_saving_fails(store):
    store.channel_rows = [{"id": 2, "name": "ch", "last_post_id": 100, "first_days": 14}]
    store.add_posts = lambda *a: 1 / 0
    with pytest.raises(ZeroDivisionError):
        main.run(CFG, store, None, FakeTelegram(110))
    assert store.channel_rows[0]["last_post_id"] == 100
    assert "ZeroDivisionError" in store.runs[0]["errors"][0]


def test_telegram_page():
    html_page = """<div class="tgme_widget_message" data-post="Ch/7"><div class="tgme_widget_message_text js-message_text">
    <b>Аналитик</b><br/><a href="https://x.io/job">Описание</a> <a href="https://t.me/hr">@hr</a> https://y.io</div>
    <a class="tgme_widget_message_date"><time datetime="2027-01-01T10:00:00+00:00"></time></a></div>"""
    post, = telegram.parse_page(html_page, "ch")
    assert post["number"] == 7 and post["url"] == "https://t.me/ch/7"
    assert post["description"] == "Аналитик\nОписание (https://x.io/job) @hr https://y.io"
    assert telegram.text_hash("Ищем, SQL!") == telegram.text_hash("ищем sql")


def test_post_title_is_not_repeated_in_conditions():
    empty = {f: [] for f in db.LLM_FIELDS}
    parsed, n = llm.add_missing({**empty, "title": "Senior Data Scientist"}, "Senior Data Scientist\nTel Aviv, Israel.")
    assert parsed["conditions"] == ["Tel Aviv, Israel."] and n == 1
