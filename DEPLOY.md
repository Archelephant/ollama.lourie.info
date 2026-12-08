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
OLLAMA_API_KEY="..."
OLLAMA_BASE="https://ollama.lourie.info"
```

Если Flask-контейнер и Ollama находятся на одном хосте и Ollama доступен
напрямую на `127.0.0.1:8001`, лучше указать:

```dotenv
OLLAMA_BASE="http://127.0.0.1:8001"
```

Тогда backend не будет ходить через публичный nginx. Если Ollama на другом
хосте — укажите его внутренний адрес, доступный с `SERVER`.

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

Ожидается JSON с полем `models`. Если вернулась ошибка — проверьте
`OLLAMA_BASE`, `OLLAMA_API_KEY` и доступность Ollama с сервера.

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

### 3.3. Добавить новые location

Откройте существующий `server { ... }` для `ollama.lourie.info` и добавьте
блоки ниже. **Не удаляйте** существующие `location /v1/`, `/api/tags`,
`/api/ps` и их настройки — они должны продолжать идти в Ollama.

```nginx
server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name ollama.lourie.info;

    # Ваши существующие SSL-директивы оставьте как есть.
    ssl_certificate     /etc/letsencrypt/live/ollama.lourie.info/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/ollama.lourie.info/privkey.pem;

    # ---------------------------------------------------------------
    # СУЩЕСТВУЮЩИЕ маршруты Ollama — оставить без изменений.
    # Пример; замените адрес/порт на ваш реальный upstream.
    # ---------------------------------------------------------------
    location /v1/ {
        proxy_pass http://OLLAMA_HOST:8001;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 3600s;
        proxy_buffering off;
    }

    location = /api/tags {
        proxy_pass http://OLLAMA_HOST:8001;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location = /api/ps {
        proxy_pass http://OLLAMA_HOST:8001;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # ---------------------------------------------------------------
    # НОВЫЕ публичные маршруты статус-страницы.
    # Точные location (=) имеют приоритет над префиксными /api/.
    # ---------------------------------------------------------------
    location = /api/models {
        # Если key/auth_request задан на уровне server — отключаем его
        # только для публичных страниц. Если таких директив нет — строки
        # ниже можно удалить.
        auth_request off;
        auth_basic off;

        proxy_pass http://127.0.0.1:5000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 30s;
    }

    location = /api/memory {
        auth_request off;
        auth_basic off;

        proxy_pass http://127.0.0.1:5000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 30s;
    }

    # Статус-страница. Если location / уже существует — замените его,
    # второй location / в одном server-блоке недопустим.
    location / {
        auth_request off;
        auth_basic off;

        proxy_pass http://127.0.0.1:5000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 30s;
    }
}
```

Важные моменты:

- Если nginx и контейнер на разных хостах, замените `127.0.0.1:5000`
  на внутренний IP сервера с контейнером и закройте порт firewall'ом.
- Если в вашем конфиге авторизация сделана через `auth_request` или
  `auth_basic` на уровне `server`, строки `auth_request off;` /
  `auth_basic off;` нужны, чтобы страница была публичной.
  Если авторизации нет — их можно убрать. Если `nginx -t` ругается на
  неизвестную директиву `auth_request`, модуль не собран — удалите только
  эту строку.
- `location = /api/models` и `location = /api/memory` не конфликтуют с
  существующим `location /api/`: точное совпадение имеет приоритет.
- `/api/tags` и `/api/ps` должны остаться на Ollama. Не проксируйте их
  в Flask — frontend их не вызывает, а backend обращается к ним через
  `OLLAMA_BASE`.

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

На сервере:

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
| `/api/models` → `504` | Ollama недоступен по `OLLAMA_BASE`; проверьте `curl` к Ollama с сервера |
| `/` → `404` | В nginx нет `location /` на Flask, либо контейнер не содержит `index.html` |
| `/api/tags` перестал работать | Новый `location /` перехватил `/api/*`; оставьте точные `location = /api/tags` и `/api/ps` на Ollama |
