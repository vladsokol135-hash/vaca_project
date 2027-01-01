"""Чтение поиска и страниц вакансий hh.ru."""
import html
import json
import random
import re
import time

import requests
from bs4 import BeautifulSoup

BASE = "https://hh.ru"
USER_AGENT = "vaca-collector/0.1 (personal job search)"
STATE_RE = re.compile(r'id="HH-Lux-InitialState"[^>]*>(.*?)</template>', re.S)


class Blocked(Exception):
    """HH не отдал страницу: дальше в этом запуске идти не стоит."""


class Gone(Exception):
    """Вакансия удалена или скрыта."""


def page_state(text):
    """Данные страницы, которые HH кладёт в HTML в виде JSON."""
    m = STATE_RE.search(text)
    return json.loads(html.unescape(m[1])) if m else None


def parse_search(state):
    """Возвращает (вакансии страницы, есть ли следующая страница, сколько всего нашёл HH)."""
    result = state["vacancySearchResult"]
    items = [
        {
            "external_id": str(v["vacancyId"]),
            "url": f"{BASE}/vacancy/{v['vacancyId']}",
            "title": v["name"],
            "company": (v.get("company") or {}).get("visibleName"),
            "published_at": (v.get("publicationTime") or {}).get("$"),
        }
        for v in result["vacancies"]
    ]
    following = (result.get("paging") or {}).get("next") or {}
    return items, bool(following) and not following.get("disabled", False), result.get("totalResults")


def html_to_text(fragment):
    soup = BeautifulSoup(fragment or "", "html.parser")
    for li in soup.find_all("li"):
        li.insert(0, "- ")
    for tag in soup.find_all(["p", "li", "br", "ul", "ol", "div", "h1", "h2", "h3"]):
        tag.append("\n")
    lines = (re.sub(r"[ \t\xa0]+", " ", s).strip() for s in soup.get_text().splitlines())
    return "\n".join(s for s in lines if s)


def parse_vacancy(state):
    v = state["vacancyView"]["vacancyFull"]["vacancy"]
    pay = v.get("compensation") or {}
    return {
        "title": v["name"],
        "company": (v.get("company") or {}).get("name"),
        "area": (v.get("area") or {}).get("name"),
        "salary_from": pay.get("from"),
        "salary_to": pay.get("to"),
        "currency": pay.get("currencyCode"),
        "salary_gross": pay.get("gross"),
        "experience": v.get("workExperience"),
        "work_formats": v.get("workFormats") or [],
        "key_skills": v.get("keySkills") or [],
        "published_at": v.get("publicationTimeIso"),
        "description": html_to_text(v.get("description")),
    }


class Client:
    def __init__(self, pause=3.0):
        self.pause = pause
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._last = 0.0

    def _get(self, url, **params):
        wait = self._last + self.pause * random.uniform(0.8, 1.4) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            r = self.session.get(url, params=params or None, timeout=30)
        except requests.RequestException as e:
            raise Blocked(f"сеть: {type(e).__name__}") from e
        finally:
            self._last = time.monotonic()
        state = page_state(r.text)
        # Голый 404 без данных страницы HH отдаёт и тем, кого отсекает,
        # поэтому «удалена» — только 404/410 с нормальной страницей HH.
        if r.status_code in (404, 410) and state is not None:
            raise Gone(url)
        if r.status_code != 200 or state is None:
            raise Blocked(f"HTTP {r.status_code}, данных на странице нет: {url}")
        return state

    def search(self, query, page, area, search_in):
        params = {
            "text": query,
            "area": area,
            "order_by": "publication_time",
            "items_on_page": 50,
            "page": page,
        }
        if search_in == "name":
            params["search_field"] = "name"
        state = self._get(f"{BASE}/search/vacancy", **params)
        if "vacancySearchResult" not in state:
            raise Blocked("вместо поиска пришла другая страница")
        return parse_search(state)

    def vacancy(self, url):
        state = self._get(url)
        if not ((state.get("vacancyView") or {}).get("vacancyFull") or {}).get("vacancy"):
            raise Gone(url)
        return parse_vacancy(state)
