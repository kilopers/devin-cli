# devin-cli — развёртывание на новом сервере

Переносимый deploy-бандл воркера devin-cli: очередь задач, веб-панель,
телеграм-бот, агенты Devin/Claude/DeepSeek. Приложение разворачивается
**готовым docker-образом** (`ghcr.io/kilopers/devin-cli:latest`) —
исходники не нужны.

Схема: распаковал → заполнил `.env` → `docker compose up -d` →
авторизовал Devin → работает.

## Требования

- Linux-сервер с Docker и compose-плагином (`docker compose version`).
- ~4–5 ГБ свободного места (образ воркера ~2 ГБ + mysql + whisper).
- Открытый порт для веб-панели (по умолчанию 80) или свой reverse-proxy.

## Шаг 1. Скачать и распаковать

```bash
# актуальная версия бандла отдаётся самим воркером:
wget https://ai.kilop.ru/devin-cli-deploy.zip
unzip devin-cli-deploy.zip
cd devin-cli-deploy
```

## Шаг 2. Заполнить `.env`

```bash
cp .env.example .env
nano .env   # или vi
```

Минимально необходимое — остальное можно дописать позже:

| Ключ | Зачем | Обязательность |
|---|---|---|
| `MYSQL_PASSWORD` | пароль БД очереди задач | **обязательно** — без него compose не стартует |
| `WEB_ADMIN_PASSWORD` | вход в веб-панель (логин `admin`) | настоятельно рекомендуется; пусто = панель без авторизации! |
| `WEB_PORT` | порт панели на хосте | по умолчанию 80; занят — поставь например 8080 |
| `TELEGRAM_BOT_TOKEN` + `TG_USERNAME` | телеграм-бот: задачи голосом/текстом | опционально |
| `GEMINI_API_KEY` | распознавание голоса (Gemini) | опционально; альтернативы — `STT_PROVIDER`+`STT_API_KEY` (Groq/OpenAI/Yandex, см. комментарии в `.env.example`) |
| `WATCHTOWER_HTTP_API_TOKEN` | автообновление образа + deploy-hook (`openssl rand -hex 20`) | рекомендуется |
| `PUBLIC_URL` | публичный адрес панели (`https://worker.example.com`) — подставляется в ссылки и системную инструкцию агентов | если панель снаружи |
| `DEPLOY_TOKEN` | токен приёма deploy-статусов из CI/CD | опционально |
| `DEVIN_MODEL` | модель по умолчанию (`swe`) | есть дефолт |
| `WORKER_THREADS` | параллельные задачи (1–8) | дефолт 3 |

В `.env.example` **каждая** переменная прокомментирована — читай его
как справочник.

## Шаг 3. Доступ к образу на ghcr.io

Если образ `ghcr.io/kilopers/devin-cli` приватный (по умолчанию — да):

```bash
echo "ghp_ВАШ_PAT" | docker login ghcr.io -u USERNAME --password-stdin
# PAT: GitHub → Settings → Developer settings → PAT, scope read:packages
```

Важно: login должен быть выполнен **под тем же пользователем, из-под
которого запускается compose** (watchtower монтирует
`/root/.docker/config.json` — если запускаешь от root, логинься от root).
Если watchtower с автообновлением не нужен — удали сервис `watchtower`
из `docker-compose.yml` вместе с этим монтированием.

## Шаг 4. Запуск

```bash
docker compose up -d
docker compose ps          # devin, mysql, whisper, watchtower — Up/healthy
docker compose logs -f devin   # первые минуты — миграции БД, старт воркера
```

Панель: `http://<сервер>/` (или `:$WEB_PORT`). Логин `admin`, пароль —
`WEB_ADMIN_PASSWORD` из `.env`.

## Шаг 5. Авторизация Devin — обязательно!

Без неё агент не выполнит ни одной задачи. В compose есть сервис-профиль:

```bash
docker compose --profile auth run --rm auth
```

Пройди manual token flow (ссылка → токен → ввод). Данные авторизации
сохранятся в `./devin-data` и переживают перезапуски.

Альтернатива: скопировать каталог `devin-data/` с уже работающего
сервера — авторизация и сессии перенесутся целиком.

## Шаг 6. Проекты и git

- **Проекты** кладутся в `./projects/<имя>/` (один каталог = один
  проект, внутри — git-репозиторий). Multi-project режим включится сам.
  Либо задай `GIT_REPO_URL` в `.env` — репозиторий склонируется.
- **Приватные репозитории**: compose монтирует `~/.ssh` хоста read-only.
  Сгенерируй ключ (`ssh-keygen -t ed25519`), добавь его как deploy key
  в GitHub/GitLab. Без ключа агент не сможет клонировать и пушить.
- **Кастомная папка проекта** (настройки проекта → «Папка проекта»):
  работа задач может идти в произвольном каталоге вне `./projects/`.
  Чтобы путь был виден внутри контейнера и переживал его пересоздание,
  примонтируй каталог хоста в `docker-compose.yml` сервиса worker,
  например `- /srv/bigrepo:/srv/bigrepo`, и указывай путь именно так,
  как он виден в контейнере (`/srv/bigrepo`). Панель предупредит, если
  путь не лежит на примонтированном томе. Каталоги внутри `./projects/`
  заняты — каждый из них сам является проектом. При удалении проекта
  кастомная папка остаётся на диске.
- Проверка: поставь тестовую задачу из веб-панели и смотри ленту.

## Опционально

- **HTTPS + вебхуки телеграма**: подними reverse-proxy (nginx/Traefik)
  перед панелью, пропиши `TELEGRAM_WEBHOOK_URL=https://<домен>/` в `.env`,
  в боте `/setwebhook` — голосовые будут уходить в задачи автоматически.
- **Прокси** (если devin/telegram API недоступны напрямую): положи
  `mihomo/config.yaml` (шаблон — `mihomo.example.yaml`) или задай
  `HTTP_PROXY`/`HTTPS_PROXY` в `.env`.
- **SSH агента к хосту** (`/host-keys/host_key`): создай каталог
  `host-keys/` и положи туда приватный ключ хоста, если хочешь, чтобы
  агенты управляли самим сервером. В бандл ключ не входит — это секрет.

## Воркер в LAN за reverse-proxy (без белого IP)

Воркеру **не нужен белый IP**: весь тяжёлый трафик (Devin API, git,
telegram API, STT) — исходящий. Входящие нужны только для веб-панели,
вебхука телеграма и внешних API (`/api/ext/task`, `/deploy`) — и все они
приходят через reverse-proxy. А если входящих нет совсем, телеграм
переводится на long-polling и воркер полностью живёт на исходящих
соединениях.

### Настройка воркера

```env
PUBLIC_URL=https://devin.example.com     # публичный адрес (домен прокси)
WEB_BEHIND_PROXY=1                       # доверять X-Forwarded-* прокси
TELEGRAM_WEBHOOK_URL=https://devin.example.com   # если входящие есть
# — или, если входящих нет вообще:
TELEGRAM_POLLING=1                       # long-polling, вебхук не нужен
```

### Требования к reverse-proxy

- **Домен или поддомен целиком, без подпути** — панель жёстко живёт на
  `/api`, `/static`, `/files`; проксировать `worker.lan/` как
  `example.com/devin/` НЕ получится.
- Прокидывать заголовки `X-Forwarded-Proto`, `X-Forwarded-Host`,
  `X-Forwarded-For` (в nginx — `proxy_set_header`, traefik/caddy делают
  сами).
- `client_max_body_size ≥ 50m` — вложения `/api/attach` и файлообменник
  принимают до 50 МБ (дефолт nginx 1m режет аплоады с 413).
- `proxy_read_timeout ≥ 150s` — `/api/stt` синхронный, whisper на длинных
  голосовых работает до 2 минут (дефолт nginx 60s обрежет ответ).
- Вебсокеты **не нужны** — панель работает на поллинге.
- TLS: для вебхука телеграма нужен валидный сертификат (проще всего
  Let's Encrypt на прокси). Для режима `TELEGRAM_POLLING=1` TLS
  вообще не обязателен телеграму — нужен только для удобства людей.

Пример server-блока nginx:

```nginx
server {
    listen 443 ssl;
    server_name devin.example.com;
    client_max_body_size 50m;
    location / {
        proxy_pass http://192.168.1.50:8080;   # воркер в LAN
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 150s;
    }
}
```

### Как выпустить LAN-воркер наружу без белого IP

- **Reverse-proxy на соседней машине LAN** — если на роутере можно
  пробросить 80/443 хотя бы на одну машину.
- **Reverse-туннель наружу** до любого публичного VPS:
  chisel (`chisel client`/`server`), frp, cloudflared
  (cloudflare tunnel — бесплатно, TLS из коробки), или банальный
  `ssh -R 443:localhost:8080 vps` с nginx на VPS.

### Нюансы и edge cases

- `WEB_BEHIND_PROXY` пустой = авто: доверие к `X-Forwarded-*` включается
  при заданном `PUBLIC_URL`, secure-куки выключены — вход возможен и
  через прокси, и напрямую по `http://<lan-ip>:<port>`.
- `WEB_BEHIND_PROXY=1` + `PUBLIC_URL` на https = secure-куки: сессия
  живёт только в https — вход напрямую по http перестанет работать,
  заходи только через прокси.
- С включённым proxy-режимом **не открывай порт воркера наружу напрямую**:
  любой клиент сможет подделать `X-Forwarded-For`/host. Прямой доступ —
  только внутри доверенной LAN.
- `TELEGRAM_POLLING=1` при старте сам снимает вебхук у бота (однократно,
  конфликт 409 логируется) — переключение webhook → polling просто
  перезапуском. Обратно: убери переменную и перезапусти.
- Проверка, что вебхук доходит: `curl -X POST https://<домен>/badpath`
  должен ответить 403 (секрет не сошёлся — значит путь дошёл до воркера);
  502/504 — проблема прокси, а не воркера.

## Перенос существующего воркера (вместо чистой установки)

Если нужно переехать со старого сервера **со всем состоянием**
(очередь, история задач, настройки, инструкции, сессии):

1. На старом сервере: `docker compose down`, затем скопируй каталоги:
   - `mysql-data/` — база (задачи, пользователи, kv-настройки);
   - `projects/` — проекты;
   - `devin-data/` — авторизация и сессии Devin;
   - `tasks/` — файлы задач.
2. На новом: положи их рядом с compose-файлом до первого запуска,
   `.env` перенеси как есть (пароли БД должны совпадать).
3. `docker compose up -d` — воркер поднимется на старом состоянии.

## Структура после запуска

```
devin-cli-deploy/
├── docker-compose.yml
├── .env                  # твои секреты — не коммить, не передавать
├── projects/             # проекты (git-репы), создаётся сам
├── tasks/                # очередь/архив задач
├── mysql-data/           # база
├── devin-data/           # авторизация + сессии Devin
├── mihomo/               # конфиг прокси (если используешь)
└── host-keys/            # ssh-ключ хоста (если используешь)
```

## Траблшутинг

| Симптом | Причина и лечение |
|---|---|
| `mysql в unhealthy`, compose не стартует | не задан `MYSQL_PASSWORD` в `.env` |
| `pull access denied` для ghcr.io | нет `docker login ghcr.io` или PAT без `read:packages` |
| Панель открывается, задачи падают сразу | не пройдена авторизация Devin — шаг 5 |
| Агент не может клонировать репо | нет ssh-ключа/deploy key — шаг 6 |
| Голосовые не распознаются | нет `GEMINI_API_KEY`/`STT_*` — воркер/whisper продолжат работать, просто без STT |
| Порт 80 занят | `WEB_PORT=8080` в `.env` |
| Сбросить пароль веб-панели | удали kv-ключ `admin_password_hash` в БД и перезапусти с новым `WEB_ADMIN_PASSWORD` |

## Обновление

Watchtower сам подтягивает `ghcr.io/kilopers/devin-cli:latest` каждые
5 минут (если включён). Ручное обновление:

```bash
docker compose pull devin && docker compose up -d devin
```
