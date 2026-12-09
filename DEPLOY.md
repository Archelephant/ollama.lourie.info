# Deployment: GitHub Action + Docker + nginx

Ниже — пошаговая инструкция для текущего проекта. Замените плейсхолдеры:

- `OWNER/REPO` — владелец и имя репозитория на GitHub;
- `GITHUB_USER` — ваш логин GitHub;
- `SERVER` — хост, на котором работает nginx для `ollama.lourie.info`;
- `OLLAMA_HOST:8001` — адрес Ollama, куда nginx уже проксирует запросы.

Предполагается такая схема:

```
Интернет
  │
  ▼
nginx на SERVER (TLS, ollama.lourie.info)
  ├── /v1/*        → Ollama (существующий маршрут, не трогаем)
  ├── /api/tags    → Ollama (существующий маршрут, не трогаем)
  ├── /api/ps      → Ollama (существующий маршрут, не трогаем)
  ├── /api/models  → Flask-контейнер 127.0.0.1:5000  (новый)
  ├── /api/memory  → Flask-контейнер 127.0.0.1:5000  (новый)
  └── /            → Flask-контейнер 127.0.0.1:5000  (index.html)
```

Flask-контейнер сам обращается к Ollama по `OLLAMA_BASE` из `.env`.
Секретный ключ в образ не попадает — он передаётся только через `--env-file`.

---

## 1. GitHub: репозиторий и Action

### 1.1. Создать репозиторий

Создайте на GitHub пустой репозиторий (без README, без `.gitignore`).

В папке проекта:

```bash
git remote add origin git@github.com:OWNER/REPO.git
git add .
git commit -m "Initial commit"
git push -u origin main
```

> В проекте уже выполнен `git init`, но коммит намеренно не сделан.

### 1.2. Проверить workflow

В проекте уже создан файл `.github/workflows/docker.yml`. Он:

- собирает образ на каждый push в `main`;
- собирает образ на теги `v*`;
- на pull request только проверяет сборку, не публикует;
- публикует образ в GitHub Container Registry:
  `ghcr.io/OWNER/REPO:latest`, `:main`, `:sha-<commit>`;
- использует `GITHUB_TOKEN`, отдельный секрет для сборки не нужен.

### 1.3. Разрешить запись пакетов

В GitHub откройте:

**Settings → Actions → General → Workflow permissions**

Выберите **Read and write permissions** и сохраните.

Иначе job не сможет запушить образ в GHCR, несмотря на
`permissions: packages: write` в workflow.

### 1.4. Запустить сборку

Сделайте push в `main` или запустите workflow вручную:

**Actions → Docker image → Run workflow**.

После первого успешного запуска образ появится в:

**GitHub → Packages → ваш пакет**

Там же можно настроить видимость:

- **Public** — сервер сможет делать `docker pull` без авторизации;
- **Private** — на сервере нужен PAT с правом `read:packages`.

Для приватного пакета создайте classic PAT:

**GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic)**
→ scope `read:packages`.

Затем на сервере:

```bash
echo "$GHCR_PAT" | docker login ghcr.io -u GITHUB_USER --password-stdin
```

---

## 2. Сервер: запуск контейнера

Все команды ниже выполняются на `SERVER`, где работает nginx.

### 2.1. Установить Docker (если ещё нет)

```bash
docker --version
docker compose version
```

Если Docker не установлен — установите его по официальной инструкции
для вашего дистрибутива.

### 2.2. Подготовить `.env`

```bash
sudo mkdir -p /opt/ollama-status
sudo cp .env /opt/ollama-status/.env
sudo chmod 600 /opt/ollama-status/.env
sudo chown "$USER":"$USER" /opt/ollama-status/.env
```

Файл должен содержать как минимум:

```dotenv
OLLAMA_API_KEY=...
OLLAMA_BASE=https://ollama.lourie.info
```

> Важно: `docker --env-file` **не понимает** кавычки как в shell.  
> Пишите `KEY=value`, а не `KEY="value"`.  
> (`python-dotenv`/Flask с кавычками справляется, а в контейнере под gunicorn
> их увидит `docker --env-file`.)
>
> Не добавляйте к `OLLAMA_BASE` `#` или `?`: `requests` воспримет это как
> fragment/query и запросит `/` вместо `/api/tags`. В итоге вернётся
> HTML-страница с кодом 200 и ошибка `Invalid response from Ollama`.
> После изменения `.env` контейнер нужно **пересоздать**
> (`docker rm -f` + `docker run` или `docker compose up -d --force-recreate`):
> `docker restart` не перечитывает `--env-file`.

Для вашего текущего nginx Ollama — это `127.0.0.1:8001`. Если контейнер
запущен на том же сервере, лучше использовать внутренний адрес хоста:

```dotenv
OLLAMA_API_KEY=...
OLLAMA_BASE=http://host.docker.internal:8001
```

И запускать контейнер с прокидкой host-gateway:

```bash
docker run -d \
  --name ollama-status \
  --restart unless-stopped \
  --env-file /opt/ollama-status/.env \
  --add-host=host.docker.internal:host-gateway \
  -p 127.0.0.1:5000:5000 \
  ghcr.io/OWNER/REPO:latest
```

Тогда backend не будет ходить наружу на публичный nginx, а дойдёт прямо до
`127.0.0.1:8001` на хосте.

Если хотите ходить через публичный домен — оставьте
`OLLAMA_BASE=https://ollama.lourie.info`.

### 2.3. Скачать и запустить образ

Для публичного пакета:

```bash
docker pull ghcr.io/OWNER/REPO:latest
```

Для приватного — сначала `docker login` (см. выше), затем `docker pull`.

Запуск:

```bash
docker rm -f ollama-status 2>/dev/null || true

docker run -d \
  --name ollama-status \
  --restart unless-stopped \
  --env-file /opt/ollama-status/.env \
  -p 127.0.0.1:5000:5000 \
  ghcr.io/OWNER/REPO:latest
```

Порт опубликован только на `127.0.0.1` — снаружи контейнер доступен
исключительно через nginx.

### 2.4. Проверить контейнер

```bash
docker ps --filter name=ollama-status
docker logs --tail=50 ollama-status
curl -s http://127.0.0.1:5000/api/models | head -c 300
```

Ожидается JSON с полем `models`. Если вернулась ошибка — проверьте:

- `OLLAMA_BASE` и доступность Ollama с сервера;
- формат `.env`: для `docker --env-file` должно быть `KEY=value` **без кавычек**;
- ключ в `.env` совпадает с ключом в `map $http_authorization ...` nginx;
- если Flask ходит через публичный домен, а `location = /api/tags` в nginx
  защищён ключом — это нормально (бэкенд его передаёт).

---

## 3. nginx: добавить статус-страницу и API

### 3.1. Найти текущий конфиг

```bash
sudo nginx -T | less
ls -l /etc/nginx/sites-enabled/
```

Обычно файл лежит здесь:

```text
/etc/nginx/sites-available/ollama.lourie.info.conf
```

### 3.2. Сделать резервную копию

```bash
sudo cp /etc/nginx/sites-available/ollama.lourie.info.conf \
        /etc/nginx/sites-available/ollama.lourie.info.conf.bak.$(date +%F)
```

### 3.3. Заменить server-блок

У вас проверка ключа (`$is_valid_key`) висит на `location /`, поэтому **все**
пути требуют Bearer-ключ, включая будущую статус-страницу. Нужно сделать
наоборот:

1. оставить проверку ключа только для Ollama-маршрутов;
2. существующий `location /` перевести на Flask-бэкенд.

Готовый конфиг лежит в репозитории: `nginx/ollama.lourie.info.conf`.
Скопируйте его в `/etc/nginx/sites-available/ollama.lourie.info`, подставив
в директиве `map` свой настоящий ключ вместо `REPLACE_WITH_YOUR_KEY`.
Структура 443-блока после変更:

```nginx
map $http_authorization $is_valid_key {
    default 0;
    "Bearer REPLACE_WITH_YOUR_KEY" 1;
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name ollama.lourie.info;

    # SSL и certbot-строки — оставить как есть
    ...

    # Ollama: ключ обязателен, прокси на 127.0.0.1:8001
    location /v1/ { if ($is_valid_key = 0) { return 401 'Unauthorized'; } ... }
    location = /api/tags { if ($is_valid_key = 0) { return 401 'Unauthorized'; } ... }
    location = /api/ps   { if ($is_valid_key = 0) { return 401 'Unauthorized'; } ... }

    # Статус-страница: без ключа, прокси на 127.0.0.1:5000
    location = /api/models { proxy_pass http://127.0.0.1:5000; ... }
    location = /api/memory { proxy_pass http://127.0.0.1:5000; ... }
    location /             { proxy_pass http://127.0.0.1:5000; ... }
}
```

Важные моменты:

- **Не добавляйте второй `location /`** — он уже есть, его нужно заменить.
- `/v1/`, `/api/tags`, `/api/ps` теперь прописаны явно и сохраняют проверку
  ключа и прокси на `127.0.0.1:8001`. Без этого новый `location /` перехватил
  бы их на себя.
- `/api/tags` и `/api/ps` нужны бэкенду: он ходит к ним через `OLLAMA_BASE`
  с заголовком `Authorization`, поэтому проверка `$is_valid_key` должна
  остаться.
- `proxy_set_header Host localhost:8001` в Ollama-локациях сохранён из
  вашего текущего конфига; для бэкенда используйте `Host $host`.
- nginx и контейнер находятся на одном хосте, поэтому `127.0.0.1:5000`
  корректен. Если разнесете их по разным хостам — замените на внутренний IP.

### 3.4. Альтернатива: отдавать index.html напрямую из nginx

Если не хотите проксировать `/` в Flask:

```nginx
location / {
    auth_request off;
    auth_basic off;
    root /var/www/ollama-status;
    try_files $uri /index.html;
}
```

Тогда скопируйте `index.html` в `/var/www/ollama-status/`. API-маршруты
`/api/models` и `/api/memory` всё равно проксируйте в Flask.

### 3.5. Проверить и применить конфиг

```bash
sudo nginx -t
sudo systemctl reload nginx
```

Если `nginx -t` выдал ошибку — верните резервную копию и проверьте
синтаксис/дубли `location /`.

### 3.6. Проверить снаружи

```bash
# Статус-страница должна открыться без ключа
curl -I https://ollama.lourie.info/

# Публичный API без ключа
curl -s https://ollama.lourie.info/api/models | head -c 300

# Старый API Ollama должен по-прежнему требовать Bearer-ключ
curl -s -H "Authorization: Bearer $OLLAMA_API_KEY" \
  https://ollama.lourie.info/api/tags | head -c 300
```

Ожидаемо:

- `/` → `200`;
- `/api/models` → `200` и JSON с моделями;
- `/api/tags` с ключом → `200` и JSON Ollama;
- `/api/tags` без ключа → `401`.

---

## 4. Как обновлять приложение

После нового push в `main` GitHub Action соберёт новый `:latest`.

### 4.1. Автоматически: `deploy.sh`

В репозитории есть `deploy.sh`. Он:

- делает `docker pull` образа;
- пересоздаёт контейнер **только если образ изменился**;
- проверяет, что контейнер отвечает;
- при неудаче откатывается на предыдущий образ;
- удаляет старые dangling-образы (один предыдущий образ сохраняется для отката);
- не запускается параллельно сам с собой (`flock`).

Установка на сервере:

```bash
sudo install -m 0755 deploy.sh /usr/local/bin/ollama-status-deploy
```

Первый запуск вручную:

```bash
sudo /usr/local/bin/ollama-status-deploy
```

Проверить, что контейнер обновился:

```bash
docker ps --filter name=ollama-status
curl -s http://127.0.0.1:5000/api/models | head -c 200
```

Настройки по умолчанию совпадают с этой инструкцией:

| Переменная | Значение по умолчанию |
| --- | --- |
| `IMAGE` | `ghcr.io/archelephant/ollama.lourie.info:latest` |
| `CONTAINER` | `ollama-status` |
| `ENV_FILE` | `/opt/ollama-status/.env` |
| `PORT_BINDING` | `127.0.0.1:5000:5000` |
| `HEALTH_URL` | `http://127.0.0.1:5000/` |

Если имена отличаются, создайте `/etc/ollama-status-deploy.env`:

```dotenv
IMAGE=ghcr.io/OWNER/REPO:latest
CONTAINER=ollama-status
ENV_FILE=/opt/ollama-status/.env
PORT_BINDING=127.0.0.1:5000:5000
HEALTH_URL=http://127.0.0.1:5000/
# Если OLLAMA_BASE=http://host.docker.internal:8001:
# DOCKER_RUN_ARGS=--add-host=host.docker.internal:host-gateway
```

Для **приватного** пакета GHCR добавьте туда же токен с правом
`read:packages` (файл должен быть доступен только root):

```dotenv
GHCR_USER=your-github-username
GHCR_TOKEN=ghp_...
```

```bash
sudo chmod 600 /etc/ollama-status-deploy.env
```

### 4.2. Cron: проверка раз в сутки

```bash
sudo crontab -e
```

Добавьте строку (например, в 03:30):

```cron
30 3 * * * /usr/local/bin/ollama-status-deploy >> /var/log/ollama-status-deploy.log 2>&1
```

Лог можно ротировать через `/etc/logrotate.d/ollama-status-deploy`:

```text
/var/log/ollama-status-deploy.log {
    weekly
    rotate 8
    compress
    missingok
    notifempty
}
```

Если нужен деплой сразу после push, вместо cron можно повесить на GitHub
webhook или вызывать скрипт из CI по SSH. Cron проще и не требует хранить
SSH-ключ в GitHub.

### 4.3. Вручную (без скрипта)

```bash
docker pull ghcr.io/OWNER/REPO:latest

docker rm -f ollama-status

docker run -d \
  --name ollama-status \
  --restart unless-stopped \
  --env-file /opt/ollama-status/.env \
  -p 127.0.0.1:5000:5000 \
  ghcr.io/OWNER/REPO:latest
```

Если используете `docker compose` на сервере, замените в
`docker-compose.yml` `build: .` на:

```yaml
image: ghcr.io/OWNER/REPO:latest
```

и обновляйте так:

```bash
docker compose pull
docker compose up -d
```

---

## 5. Если что-то не работает

| Симптом | Что проверить |
| --- | --- |
| `docker pull` → `denied` | Приватный пакет: `docker login ghcr.io` с PAT `read:packages`; либо сделайте пакет публичным |
| Action падает на push | Settings → Actions → General → Workflow permissions → Read and write |
| `/api/models` → `502` | Контейнер не слушает `127.0.0.1:5000`; проверьте `docker ps`, `docker logs ollama-status` |
| `/api/models` → `{"error":"Invalid response from Ollama"}` | В `OLLAMA_BASE` попали `#`, `?`, кавычки или пробелы. Проверьте `docker exec ollama-status printenv OLLAMA_BASE` и `sed -n 's/^OLLAMA_BASE=//p' /opt/ollama-status/.env \| cat -A`; после правки пересоздайте контейнер |
| `/api/models` → `504` | Ollama недоступен по `OLLAMA_BASE`; проверьте `curl` к Ollama с сервера |
| `/` → `404` | В nginx нет `location /` на Flask, либо контейнер не содержит `index.html` |
| `/api/tags` перестал работать | Новый `location /` перехватил `/api/*`; оставьте точные `location = /api/tags` и `/api/ps` на Ollama |
