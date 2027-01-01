"""Чтение публичных Telegram-каналов через их веб-страницу t.me/s/канал."""
import hashlib
import random
import re
import time
from datetime import datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup

from collector.hh import USER_AGENT, html_to_text

MAX_PAGES = 50  # по 20 постов
MIN_LENGTH = 60  # короче — точно не вакансия


class Unavailable(Exception):
    """Канал не читается; остальные каналы можно продолжать."""


def post_text(node):
    """Текст поста; адреса спрятанных ссылок дописываются в скобках."""
    for a in node.select("a[href^=http]"):
        href, text = a["href"], a.get_text().strip()
        bare = re.sub(r"^https?://(www\.)?|/$", "", href)
        if text and bare not in text and text.lstrip("@").lower() != bare.removeprefix("t.me/").lower():
            a.append(f" ({href})")
    return html_to_text(str(node))


def parse_page(text, channel):
    posts = []
    for node in BeautifulSoup(text, "html.parser").select(".tgme_widget_message[data-post]"):
        number = int(node["data-post"].split("/")[1])
        stamp = node.select_one(".tgme_widget_message_date time")
        body = node.select_one(".tgme_widget_message_text.js-message_text")
        posts.append({
            "number": number,
            "external_id": f"{channel}/{number}",
            "url": f"https://t.me/{channel}/{number}",
            "published_at": stamp["datetime"] if stamp else None,
            "description": post_text(body) if body else "",
        })
    return posts


def text_hash(text):
    """Одинаковые посты в разных каналах дают один отпечаток."""
    return hashlib.sha256(" ".join(re.findall(r"\w+", text.lower())).encode()).hexdigest()


class Client:
    def __init__(self, pause=2.0):
        self.pause = pause
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT

    def page(self, channel, **where):
        """20 постов: последние, либо before=N — до поста N, либо after=N — после него."""
        time.sleep(self.pause * random.uniform(0.8, 1.4))
        try:
            r = self.session.get(f"https://t.me/s/{channel}", params=where, timeout=30, allow_redirects=False)
        except requests.RequestException as e:
            raise Unavailable(f"сеть: {type(e).__name__}") from e
        if r.is_redirect:
            raise Unavailable("канала нет или у него выключен просмотр в браузере")
        if r.status_code != 200:
            raise Unavailable(f"HTTP {r.status_code}")
        return parse_page(r.text, channel)

    def new_posts(self, channel, last_post_id, first_days):
        """Всё новее last_post_id, а при первом чтении — за first_days дней.

        Возвращает (посты от старых к новым, страниц, всё ли прочитано).
        """
        posts = self.page(channel)
        if not posts:
            raise Unavailable("на странице канала нет постов")
        read = self._catch_up if last_post_id else self._first_read
        found, pages, complete = read(channel, posts, last_post_id or first_days)
        return sorted({p["number"]: p for p in found}.values(), key=lambda p: p["number"]), pages, complete

    def _catch_up(self, channel, latest, last):
        """Идём вперёд от последнего прочитанного: не успели всё — в следующий раз продолжим без дыр."""
        newest = latest[-1]["number"]
        if latest[0]["number"] <= last + 1:
            return [p for p in latest if p["number"] > last], 1, True
        found, pages = [], 1
        while last < newest and pages < MAX_PAGES:
            posts = [p for p in self.page(channel, after=last) if p["number"] > last]
            pages += 1
            if not posts:
                raise Unavailable(f"после поста {last} канал ничего не отдал, хотя посты есть")
            found += posts
            last = posts[-1]["number"]
        return found, pages, last >= newest

    def _first_read(self, channel, posts, days):
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        found, pages = [], 1
        while True:
            fresh = [p for p in posts if (p["published_at"] or since) >= since]
            found += fresh
            if len(fresh) < len(posts) or not posts or posts[0]["number"] == 1:
                return found, pages, True
            if pages == MAX_PAGES:
                return found, pages, False
            posts = [p for p in self.page(channel, before=posts[0]["number"]) if p["number"] < posts[0]["number"]]
            pages += 1
