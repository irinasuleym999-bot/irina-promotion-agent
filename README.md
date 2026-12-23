# Irina Crowd Marketing Agent

Проект для исследования публичных обсуждений по темам блога Ирины и подготовки персональных черновиков комментариев для VK, Telegram и MAX.

## Реальная архитектура поиска

- **VK:** официальный метод `wall.search` через личный токен VK, заданный локально в переменной среды `VK_ACCESS_TOKEN`. Метод ищет публичные записи, доступные токену и API. Без токена поиск VK будет явно пропущен, а не имитирован. Документация/схема метода: https://github.com/VKCOM/vk-api-schema/blob/master/wall/methods.json
- **Telegram:** читает публичные preview-страницы `t.me/s/<channel>` только для каналов, явно перечисленных в `config/targets.csv` со статусом `needs_review`. Это не глобальный поиск по всему Telegram.
- **MAX:** официальный Bot API предназначен для взаимодействия бота с чатами и каналами, в которые он добавлен; глобального поиска всех публичных обсуждений API не предоставляет. Поэтому проект сообщает ограничение и не выдаёт фиктивные результаты. Для работы с конкретным каналом понадобятся ID чата/канала, бот и соответствующие права. Документация: https://dev.max.ru/docs-api

## Запуск локально (Windows CMD)

Из корневой папки проекта:

```cmd
python -m unittest discover -s scripts -p "test_*.py"
python -u scripts\\daily_research.py
python scripts\\process_tasks.py
```

Для VK задайте токен только в текущем окне CMD (не вставляйте его в чат и не сохраняйте в GitHub):

```cmd
set VK_ACCESS_TOKEN=ВАШ_ЛИЧНЫЙ_ТОКЕН
```

Затем запускайте исследование. Закрытие окна CMD удалит переменную из текущей сессии.

## JSON очередь

Результаты сохраняются в `tasks.json`. Новые задачи получают статус `pending_approval`. Проверка очереди принимает задания Instagram, VK, Telegram и MAX, валидирует формат и показывает число задач. Публикация не выполняется автоматически.

## Публикация

В репозитории есть отдельный модуль `scripts/publish_vk_approved.py` для одного явно одобренного VK-задания за запуск. Перед публикацией пользователь обязан проверить контекст публикации и правила сообщества. Токен VK должен иметь необходимые права. Модуль не включён в ежедневный workflow. Telegram и MAX публикация не реализованы в этом проекте.

## Честные ограничения

- Telegram-сбор охватывает только публичные каналы, заранее внесённые в CSV, а не весь мессенджер.
- MAX не имеет глобального публичного поиска в Bot API; можно работать только с чатами/каналами, где боту предоставлен доступ.
- GitHub Actions не получает локальные переменные среды компьютера. Для VK в облачном workflow нужен отдельный секрет GitHub, который владелец должен добавить самостоятельно; токены нельзя коммитить.
- Нулевое число результатов означает, что адаптер не извлёк доступных публикаций в этой конфигурации, а не отсутствие обсуждений на платформе.
- Поиск готовит только черновики. Массовая рассылка, спам, обход ограничений и CAPTCHA не выполняются.

## Целевые площадки Ирины

- VK: https://vk.ru/pravdairina
- Telegram: https://t.me/pravdairina
- MAX: https://max.ru/channel_granicy_bez_viny


## Удобный отчёт для проверки публикаций

После `python -u scripts\\daily_research.py` в папке `reports` создаётся файл `review-ГГГГ-ММ-ДД.html`. Открой его двойным щелчком в браузере. В нём для каждой найденной публикации показаны:
- ссылка на оригинал;
- текст публикации;
- черновик комментария;
- дата публикации, если API её вернул;
- доступные публичные счётчики лайков, комментариев, просмотров и репостов;
- прозрачная предварительная оценка релевантности и причины оценки.

Оценка — только сортировка для удобства. Она не доказывает актуальную активность обсуждения. Перед любым размещением нужно открыть публикацию, проверить свежесть, контекст и правила площадки, а черновик отредактировать под конкретный разговор. HTML-отчёт ничего не публикует.


## Instagram: поиск публичных публикаций по хештегам

Добавлен адаптер Instagram Graph API. Он использует официальный поиск хештегов и recent media, чтобы находить публичные публикации по выбранным хештегам. Для работы необходим профессиональный Instagram-аккаунт, связанный с Facebook Page, корректный Instagram User ID и токен с разрешениями, требуемыми Meta для Instagram Graph API. Возможность и доступность хештег-поиска зависят от типа приложения, разрешений и ограничений Meta.

Локально задайте переменные в CMD (не вставляйте токен в чат, файл или GitHub):
```cmd
set IG_ACCESS_TOKEN=ВАШ_ТОКЕН
set IG_USER_ID=ВАШ_INSTAGRAM_USER_ID
set IG_HASHTAGS=личныеграницы,отношения,чувствовины,самооценка,психологияотношений
```

Поиск запускается общей командой `python -u scripts\\daily_research.py`. Публикации Instagram попадут в общий HTML/CSV/JSON отчёт.

**Ограничение:** Graph API не даёт универсально комментировать чужие публикации. Этот модуль только находит публичные материалы и готовит черновики для ручной проверки. Публикация комментариев на сторонних постах не реализована и не должна имитироваться автоматизацией браузера.

## Ежедневный запуск

GitHub Actions запланирован на 05:00 UTC, что соответствует 10:00 в часовом поясе UTC+5. Облачный запуск выполняет исследование и сохраняет отчёты как артефакт workflow. Чтобы VK и Instagram работали в облаке, владелец репозитория должен добавить в GitHub Settings → Secrets and variables → Actions секреты `VK_ACCESS_TOKEN`, `IG_ACCESS_TOKEN` и `IG_USER_ID`. Если секреты не заданы, соответствующие адаптеры пропустят поиск и запишут причину в диагностику. Локальные переменные Windows не передаются в GitHub Actions.

Никакие токены не нужно отправлять в ChatGPT или коммитить в репозиторий.

## Проверка Telegram-бота

`python scripts\\check_telegram_publishing.py` выполняет только `getMe` и `getChat`: проверяет действительность токена и доступность канала. Скрипт намеренно не вызывает `getChatMember`, поскольку Telegram может отвечать `member list is inaccessible`. Поэтому программная проверка не подтверждает право публикации. Его нужно сверить вручную в канале: Управление каналом → Администраторы → выбрать бота → проверить право «Публикация сообщений». Тестовых сообщений скрипт не отправляет.


## MAX: отдельная авторизация чат-бота

Обычный вход в личный мессенджер MAX не авторизует API. Для API нужен зарегистрированный и прошедший модерацию чат-бот на платформе MAX для партнёров. После этого токен копируется в разделе «Чат-боты → выбрать бота → Настройки». Не отправляйте токен в чат и не добавляйте его в GitHub.

Для локального запуска в текущем окне CMD задайте:
```cmd
set MAX_BOT_TOKEN=ВАШ_ТОКЕН_БОТА
```
Затем запустите `python -u scripts\\daily_research.py`. Агент проверит токен официальным запросом `GET https://platform-api2.max.ru/me` и покажет, принял ли его API. Даже при успешной авторизации бот видит только чаты/каналы, куда его добавили и выдали права. Глобального поиска чужих публичных обсуждений MAX Bot API не предоставляет.

Официальные инструкции:
- https://dev.max.ru/docs/chatbots/bots-create/manage
- https://dev.max.ru/docs-api/


## Senler: read-only API connection check

The project includes a read-only check for the existing Senler.ru channel. It calls `POST https://senler.ru/api/groups/get` with API v2 parameters `group_id`, `access_token`, and `v=2`. It only verifies the configured channel identity; it does not read subscriber records, send messages, add/remove subscribers, or publish anything.

For GitHub Actions, add the repository secret `SENLER_ACCESS_TOKEN`. The channel ID is configured as `SENLER_GROUP_ID=1149528` in the workflow. Never commit or paste the token into chat. If the secret is absent, the check reports a skip and the rest of the research continues.

Run locally in Windows CMD after setting the token in the current window:
```cmd
set SENLER_ACCESS_TOKEN=YOUR_SENLER_KEY
set SENLER_GROUP_ID=1149528
python scripts\check_senler_api.py
```


## Senler: read-only subscription event monitoring

The daily workflow calls `subscribers/statSubscribe` for the previous 24 hours (Senler API v2), classifies subscribe/unsubscribe events, and writes a limited JSON report to the workflow artifact. It does not call any write methods and does not change Senler subscribers, groups, variables, bots, or deliveries. The report is an ephemeral GitHub Actions artifact and is not written back to Senler.

Incoming dialog/message text is **not** available through the documented Senler public API methods currently used by this project. The documented `subscribers/get` and `subscribers/statSubscribe` methods expose subscriber profiles and subscription events, not incoming dialog messages. Draft replies therefore cannot yet be generated from actual subscriber messages. Senler Dialogs are available in the Senler UI; a separate supported message-reading integration must be established before drafting replies can be automated. No messages are sent.
