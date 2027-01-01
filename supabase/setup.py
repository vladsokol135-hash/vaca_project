"""Настраивает проект Supabase: схема, закрытая регистрация, секреты функции, ключ для сайта."""
import json
import os
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
REF = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))["supabase_url"].split("//")[1].split(".")[0]
API = f"https://api.supabase.com/v1/projects/{REF}"
session = requests.Session()
session.headers["Authorization"] = f"Bearer {os.environ['SUPABASE_ACCESS_TOKEN'].strip()}"


def call(method, path, body=None):
    r = session.request(method, API + path, json=body, timeout=120)
    if not r.ok:
        raise SystemExit(f"{method} {path}: HTTP {r.status_code} {r.text[:500]}")
    return r.json() if r.text else None


# Сначала закрываем регистрацию: сайт открытый, а письма платные.
call("PATCH", "/config/auth", {"disable_signup": True})
if call("GET", "/config/auth").get("disable_signup") is not True:
    raise SystemExit("Регистрация не закрылась")
print("Регистрация закрыта: новых людей добавляет владелец")

call("POST", "/database/query", {"query": (ROOT / "supabase/schema.sql").read_text(encoding="utf-8")})
print("Схема применена")

call("POST", "/secrets", [{"name": "DEEPSEEK_API_KEY", "value": os.environ["DEEPSEEK_API_KEY"].strip()}])
print("Ключ DeepSeek передан функции")

keys = call("GET", "/api-keys")
public = next((k["api_key"] for k in keys if k.get("type") == "publishable"), None) \
    or next((k["api_key"] for k in keys if k.get("name") == "anon"), None)
if not public:
    raise SystemExit("Публичный ключ проекта не найден")
(ROOT / "docs/config.js").write_text(
    "// Публичный ключ: доступ к данным ограничивают правила базы, а не он.\n"
    f'export const URL = "https://{REF}.supabase.co";\nexport const KEY = "{public}";\n', encoding="utf-8")
print("Публичный ключ записан в docs/config.js")
