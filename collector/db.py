"""Хранилище в Supabase через его REST API."""
from datetime import datetime, timezone

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

LLM_FIELDS = ("requirements", "responsibilities", "conditions", "nice_to_have", "tech_stack")
MAX_LLM_ATTEMPTS = 3
STATUSES = ("found", "fetched", "parsed", "gone", "skipped")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, url, key):
        self.base = url.rstrip("/") + "/rest/v1/"
        self.session = requests.Session()
        self.session.headers["apikey"] = key
        if not key.startswith("sb_"):  # старые ключи-JWT нужны и в Authorization
            self.session.headers["Authorization"] = f"Bearer {key}"
        retry = Retry(total=3, backoff_factor=1, status_forcelist=(502, 503, 504))
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def _call(self, method, path, params=None, body=None, prefer=None):
        r = self.session.request(method, self.base + path, params=params, json=body, timeout=60,
                                 headers={"Prefer": prefer} if prefer else None)
        if not r.ok:
            raise RuntimeError(f"Supabase {method} {path}: HTTP {r.status_code} {r.text[:300]}")
        return r

    def queries(self):
        """Запросы из профилей всех пользователей, без повторов."""
        rows = self._call("GET", "profiles", {"select": "queries", "order": "created_at"}).json()
        return list(dict.fromkeys(" ".join(q.lower().split()) for r in rows for q in r["queries"] if q.strip()))

    def add_found(self, source, query, items):
        if not items:
            return 0
        return self._call("POST", "rpc/add_found",
                          body={"p_source": source, "p_query": query, "p_items": items}).json()

    def all_known(self, source, query, items):
        ids = {i["external_id"] for i in items}
        quoted = query.replace("\\", "\\\\").replace('"', '\\"')
        rows = self._call("GET", "vacancies", {
            "select": "external_id", "source": f"eq.{source}", "queries": f'cs.{{"{quoted}"}}',
            "external_id": f"in.({','.join(ids)})"}).json()
        return len(rows) == len(ids)

    def to_fetch(self, limit):
        return self._call("GET", "vacancies", {
            "select": "id,url", "status": "eq.found", "order": "published_at.desc", "limit": limit}).json()

    def to_parse(self, limit):
        return self._call("GET", "vacancies", {
            "select": "id,source,external_id,url,title,company,key_skills,description,published_at,llm_attempts", "status": "eq.fetched",
            "llm_attempts": f"lt.{MAX_LLM_ATTEMPTS}", "order": "published_at.desc", "limit": limit}).json()

    def _update(self, vacancy_id, **values):
        self._call("PATCH", "vacancies", {"id": f"eq.{vacancy_id}"}, values)

    def save_details(self, vacancy_id, details):
        self._update(vacancy_id, **details, status="fetched", fetched_at=now())

    def mark_gone(self, vacancy_id):
        self._update(vacancy_id, status="gone")

    def save_parsed(self, vacancy_id, parsed):
        self._update(vacancy_id, **{f: parsed[f] for f in LLM_FIELDS}, status="parsed", parsed_at=now())

    def count_llm_failure(self, row):
        self._update(row["id"], llm_attempts=row["llm_attempts"] + 1)

    def channels(self):
        return self._call("GET", "channels", {"enabled": "is.true", "order": "id"}).json()

    def add_posts(self, source, posts):
        if not posts:
            return 0
        return self._call("POST", "rpc/add_posts", body={"p_source": source, "p_items": posts}).json()

    def channel_checked(self, channel_id, **values):
        self._call("PATCH", "channels", {"id": f"eq.{channel_id}"}, {"checked_at": now(), **values})

    def save_post(self, row, vacancies):
        """Пост может содержать несколько вакансий или ни одной."""
        if not vacancies:
            self._update(row["id"], status="skipped", parsed_at=now())
            return
        done = [{**v, "status": "parsed", "parsed_at": now()} for v in vacancies]
        if extra := done[1:]:
            common = {k: row[k] for k in ("source", "url", "description", "published_at")}
            self._call("POST", "vacancies", {"on_conflict": "source,external_id"},
                       [{**common, **v, "external_id": f"{row['external_id']}#{n}"} for n, v in enumerate(extra, 2)],
                       "resolution=merge-duplicates")
        # Исходный пост закрываем последним: при сбое он разберётся заново без дублей.
        self._update(row["id"], **done[0])

    def _count(self, **filters):
        r = self._call("HEAD", "vacancies", {"select": "id", **filters}, prefer="count=exact")
        return int(r.headers["Content-Range"].split("/")[1])

    def count_query(self, source, query):
        quoted = query.replace("\\", "\\\\").replace('"', '\\"')
        return self._count(source=f"eq.{source}", queries=f'cs.{{"{quoted}"}}')

    def counts(self):
        return {s: self._count(status=f"eq.{s}") for s in STATUSES}

    def log_run(self, stats):
        self._call("POST", "runs", body={"stats": stats})
