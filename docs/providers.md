# Провайдеры

[← К README](../README.md)

## Claude Pro

Установите актуальный Claude Code и выполните `claude auth login`, выбрав вход через Claude.ai. Переводчик вызывает установленный CLI в режиме `claude -p` с локальным входом и структурированным выводом. По умолчанию для глоссария используется Haiku, для перевода и редактуры — Sonnet. Имена моделей и `reasoning` передаются как `--model` и `--effort`. [CLI Claude Code](https://code.claude.com/docs/en/cli-reference) · [Использование лимитов подписки](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)

Для запуска требуются флаги `--safe-mode` и `--setting-sources`. Проверка входа испытана с официальным CLI 2.1.311 без аккаунта. Если установленный CLI не распознаёт флаги, команда `doctor` предложит обновление.

```bash
uv run ai-translator sample "книга.epub" --provider claude-code --edit --max-calls 3
```

## Google Antigravity

Установите [Antigravity CLI](https://antigravity.google/docs/getting-started?tab=cli), один раз запустите `agy` и выберите Google OAuth для входа в личный аккаунт. В Desktop выберите «Google через Antigravity». В CLI используется `--provider antigravity`. После входа перевод, редактура, глоссарий и сверка выполняются автоматически. Переводчик передаёт текст через stdin и читает структурированный ответ Antigravity.

```bash
uv run ai-translator doctor --provider antigravity
uv run ai-translator sample "книга.epub" --provider antigravity --no-auto-glossary --edit --max-calls 2
```

Проверка входа запускает Antigravity без запроса к модели. Если клиент завершится без статуса входа, переводчик сообщит, что вход не удалось подтвердить. При явном отказе авторизации перевод остановится до учёта первой попытки.

Пример переводит и редактирует один пакет без автосбора глоссария. Если лимит закончится при исправлении ответа, команда вернёт код 3. Повтор той же команды использует уже принятые ответы из кеша.

В профиле TOML можно задать `provider = "antigravity"` и настройки модели и reasoning каждого этапа. Идентификаторы моделей для своего аккаунта показывает `agy models`. По умолчанию выбран Gemini 3.8 Flash. Параметр использования дополнительных кредитов отключён в настройках запуска переводчика. Доступность моделей и объём квоты зависят от аккаунта. Запуск и отказ без входа проверены с CLI 1.5.13. Успешный перевод проверен на заглушке, вход с Google AI Plus пока не испытан. [Тарифы Google AI](https://one.google.com/intl/en/about/google-ai-plans/) · [Документация headless-режима](https://antigravity.google/docs/cli/headless/)

## Опциональный доступ по ключу

Провайдер `openai-api` использует Responses API и переменную окружения `OPENAI_API_KEY`. В этом режиме применяется оплата API. Если API отклонил запрос без обработки (HTTP 429, 500, 502 или 503), переводчик повторяет его до трёх раз с паузами 5, 20 и 60 секунд, учитывая заголовок `Retry-After`. Каждый повтор расходует лимит запросов и сообщается событием `retry`. Исчерпанная квота аккаунта, тайм-аут шлюза (HTTP 504), тайм-аут и обрыв соединения не повторяются, поскольку такой запрос мог быть уже оплачен. Провайдер по умолчанию выбирается через `provider = "openai-api"` в TOML или флагом команды. [Каталог моделей OpenAI API](https://developers.openai.com/api/docs/models)

```bash
uv run ai-translator translate "книга.txt" --provider openai-api
```

## Claude API по ключу

Провайдер `anthropic-api` обращается к Claude API через официальный Python SDK. Установите дополнение командой `uv sync --extra anthropic` или пакет `ai-translator[anthropic]`. Для входа выполните `ant auth login` (вход в Claude Console, отдельный от claude.ai) или задайте переменную `ANTHROPIC_API_KEY`. Оплата идёт по тарифам API. Команда `doctor --provider anthropic-api` проверяет вход запросом списка моделей без отправки текста книги.

По умолчанию все этапы используют `claude-opus-5-5`. Поле `reasoning` передаётся как уровень усилия (`low`, `medium`, `high`, `xhigh`, `max`), пустое значение оставляет выбор модели. Ответ возвращается по JSON-схеме этапа. Инструкции этапа помечены для кеширования, поэтому повторяющаяся часть запроса может читаться из кеша. Если модель отклонит запрос из соображений безопасности, API повторит его на резервной модели, которую Anthropic выбирает по категории отказа (`fallbacks: "default"`). Ответ резервной модели сохраняется в кеше переводчика под исходной моделью.

Встроенные повторы SDK отключены, чтобы каждая попытка учитывалась в лимите запросов. Ответы HTTP 429, 500 и 529 до начала потока повторяются по общим правилам переводчика с учётом `retry-after`. Тайм-аут, обрыв соединения и ошибка после начала потока не повторяются, поскольку запрос мог быть уже оплачен.

```bash
uv sync --extra anthropic
uv run ai-translator doctor --provider anthropic-api
uv run ai-translator sample "книга.epub" --provider anthropic-api --edit --max-calls 4
```
