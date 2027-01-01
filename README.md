# vaca_project

Собирает вакансии аналитиков с hh.ru, раскладывает их на части и помогает откликаться:
отметки, сопроводительные письма, резюме в PDF.

| Что | Где |
|---|---|
| Сайт | `docs/`, GitHub Pages |
| Ночной сбор и разбор | `collector/`, GitHub Actions |
| База и вход | Supabase, схема в `supabase/schema.sql` |
| Письма | `supabase/functions/letter`, DeepSeek |

## Подключение

Секреты в Settings → Secrets and variables → Actions:

- `DEEPSEEK_API_KEY` — ключ DeepSeek.
- `SUPABASE_SECRET_KEY` — секретный ключ проекта (Project Settings → API Keys). Им сборщик пишет в базу.
- `SUPABASE_ACCESS_TOKEN` — токен аккаунта (supabase.com/dashboard/account/tokens). Нужен только
  для «Настройки Supabase»: применить схему, закрыть регистрацию, загрузить функцию. Потом можно удалить.

Регистрация на сайте закрыта. Нового человека добавляет владелец:
Supabase → Authentication → Users → Add user, с паролем и отметкой Auto Confirm.

## Настройки сбора (`config.json`)

Запросы берутся из профилей пользователей. `queries` нужны, только пока профилей нет.

| Поле | Смысл |
|---|---|
| `area` | регион HH, 1 — Москва |
| `search_in` | `name` — искать в названии, `all` — по всему тексту (намного больше лишнего) |
| `max_pages` | сколько страниц выдачи листать, по 50 вакансий |
| `max_vacancies_per_run` | сколько вакансий открыть за запуск, остальные ждут следующего |
| `pause_seconds` | пауза между запросами к HH |
| `parse_model` | модель DeepSeek для разбора |
| `max_parse_per_run` | сколько вакансий разобрать за запуск |

По расписанию сбор идёт только из основной ветки. При обновлении кода запускается
один разбор (`--parse-only`), без обращений к HH.
