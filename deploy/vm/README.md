# Scheduler на VM рядом с картой выпускников

Стек ставится в `~/scheduler` на ту же машину, где уже работают карта выпускников
(`~/alumni_map`, проект Compose `alumni_map`) и Vaultwarden. Наружу по-прежнему
смотрит только общий Caddy 2 карты: он выпускает сертификаты Let's Encrypt и
подключает файлы `~/alumni_map/deploy/compose/extra/*.caddy`. PostgreSQL Scheduler
— свой контейнер, не PostGIS карты. Порты Postgres, админки и сайта на хост не
публикуются.

Имена уже заведены:

| Куда | Имя |
| --- | --- |
| Публичный сайт | `schedule.jskonst.ru` |
| Админка и Mini App | `scheduleradm.jskonst.ru` |

Секреты пишутся только в `~/scheduler/.env.production` на сервере. CI этот файл не
читает и не перезаписывает.

## Почему два имени

Админка и сайт — разные процессы, и оба обслуживают `/` и `/api/...`. У админки нет
префикса пути: запросы SPA идут на `/api/...`, cookie сессии с `Path=/`, Mini App
открывается как `https://scheduleradm.jskonst.ru/app`. Сайт на том же хосте забрал
бы эти пути. SSH-туннель вместо публичной админки не подходит: кнопку меню бота
открывает клиент Telegram, а не оператор. Два A-имени на одном IP — рабочая схема,
та же, что у Vaultwarden за этим Caddy.

## Память

Постоянно (потолки, не резерв):

| Сервис | Потолок |
| --- | --- |
| postgres | 512 МБ, `shared_buffers=128MB`, `max_connections=40` |
| bot, parser-worker | по 256 МБ |
| admin, migrator (разовый) | 192 МБ |
| site, privacy-worker, postgres-bootstrap (разовый) | 128 МБ |
| log-reader | 96 МБ |
| preflight (разовый) | 128 МБ, как в production-файле |
| backup (только с `--profile backup`) | 256 МБ |
| backup-preflight (только с `--profile backup`, разовый) | 128 МБ |

Пул соединений runtime-ролей в этом файле — 5. Вместе с лимитом Postgres это
рассчитано на ВМ около 4 ГБ, где уже есть другие контейнеры.

На этой ВМ не запускаются:

- `docker-compose.monitoring.yml`: Prometheus (512 МБ), Alertmanager (128 МБ),
  Blackbox (128 МБ), Node Exporter (128 МБ). Файл в команду деплоя не входит.
- `sync` (профиль `tools`) и `telegram-mock` (профиль `ci`).
- `backup` и `backup-preflight` (профиль `backup`). Обычный `up -d` и job
  `deploy-vm` их не стартуют. `age`, `BACKUP_AGE_RECIPIENT` и
  `/mnt/scheduler-offsite` для первого запуска не нужны.

Журналы по-прежнему идут syslog на `127.0.0.1:15140/udp` (`SCHEDULER_LOG_PORT`).
Это loopback хоста, не публичный порт приложения.

## Резервные копии выключены

На этой ВМ копирование по умолчанию не запускается. Сервисы `backup` и
`backup-preflight` стоят за профилем Compose `backup`. Код приложения не менялся:
`BACKUP_REQUIRE_OFFSITE=false` по-прежнему отвергается, если backup всё же
запущен в production.

`postgres-bootstrap` зависит от `backup-preflight` только когда этот сервис
включён профилем (`required: false`). Без профиля стек поднимается без `age` и
без `/mnt/scheduler-offsite`. Образ `SCHEDULER_BACKUP_IMAGE` всё равно нужен:
из него запускается bootstrap ролей.

Когда копирование понадобится:

1. `sudo apt-get install -y age` и `sudo ~/scheduler/deploy/vm/scripts/age-recipient.sh`.
   Identity унесите с ВМ. В `.env.production` впишите только публичный
   `BACKUP_AGE_RECIPIENT`.
2. `sudo ~/scheduler/deploy/vm/scripts/setup-offsite-loop.sh`. Это loop-файл на
   том же диске, не отдельный сервер. Маркер `.scheduler-offsite` пишется только
   внутрь смонтированной ФС. Поломка диска забирает и базу, и эти копии.
3. Раскомментируйте в `.env.production` `PRODUCTION_OFFSITE_PATH`,
   `BACKUP_AGE_RECIPIENT` и `BACKUP_OFFSITE_RETENTION_MODE`.
4. Запускайте команды с `--profile backup`, например:

```bash
cd ~/scheduler
./deploy/vm/scripts/compose.sh --profile backup run --rm --no-deps backup-preflight
./deploy/vm/scripts/compose.sh --profile backup up -d backup
```

`compose.sh` проверяет маркер и точку монтирования только если включён профиль
`backup` или в команде явно названы `backup` / `backup-preflight`.

Позже отдельное хранилище монтируется на тот же путь (или меняется
`PRODUCTION_OFFSITE_PATH`), маркер создаётся уже на новом томе. Флаг
`BACKUP_REQUIRE_OFFSITE` не менять.

## 1. DNS

Две A-записи на публичный IP этой ВМ. Порты 80 и 443 уже отданы Caddy карты.

- `schedule.jskonst.ru`
- `scheduleradm.jskonst.ru`

Проверка: `dig +short schedule.jskonst.ru` и то же для `scheduleradm.jskonst.ru`.

## 2. Сеть Docker

Сеть `vm-shared` уже есть (её создавала карта). Заново не создавайте.

```bash
docker network inspect vm-shared --format '{{range .IPAM.Config}}{{.Subnet}}{{println}}{{end}}'
```

Запишите подсеть. Её нужно будет вписать в `ADMIN_TRUSTED_PROXY_CIDRS`. Это должна
быть подсеть именно `vm-shared`, не `172.16.0.0/12` и не `0.0.0.0/0`: иначе
доверенным станет любой контейнер из других сетей Docker. Контейнеры на
`vm-shared` (Caddy, карта, Vaultwarden) технически могут подставить
`X-Forwarded-For`. Не добавляйте в эту сеть лишние сервисы.

## 3. Каталог и файлы

`~/scheduler` не делайте git-клоном: так проще не закоммитить `.env.production`.
До первого тега скопируйте скрипты из репозитория (репозиторий публичный):

```bash
git clone --depth 1 https://github.com/jskonst/Scheduler.git /tmp/scheduler-src
mkdir -p ~/scheduler
cp -a /tmp/scheduler-src/docker-compose.yml /tmp/scheduler-src/docker-compose.production.yml ~/scheduler/
mkdir -p ~/scheduler/deploy
cp -a /tmp/scheduler-src/deploy/vm ~/scheduler/deploy/
rm -rf /tmp/scheduler-src
chmod 755 ~/scheduler/deploy/vm/postgres/*.sh ~/scheduler/deploy/vm/scripts/*.sh
```

Дальше те же файлы обновляет CI. Сертификаты, `.env.production` и `.env.images` он
не затирает: их нет в списке копирования.

Если на этой ВМ `scheduler-bot` ходит к `api.telegram.org` через локальный
прокси, положите рядом со стеком обычный файл `~/scheduler/docker-compose.proxy.yml`
и нужные ему локальные файлы, например в `~/scheduler/proxy/`. Их нет в
репозитории: не коммитьте конфиг прокси, адреса и учётные данные. `compose.sh`
сам добавляет `-f ~/scheduler/docker-compose.proxy.yml` после
`deploy/vm/docker-compose.vm.yml`, если этот путь — обычный файл. Если тот же
файл уже указан в аргументах, второй раз он не подключается. Job `deploy-vm`
обновляет `compose.sh` и остальные файлы из списка копирования и не удаляет и
не перезаписывает `~/scheduler/docker-compose.proxy.yml` и `~/scheduler/proxy/`.

## 4. TLS для PostgreSQL

Сертификат выписан на DNS-имя сервиса внутри Compose (`postgres`), потому что
клиенты ходят с `DATABASE_SSLMODE=verify-full`.

```bash
sudo ~/scheduler/deploy/vm/postgres/issue-certs.sh
```

Ключи остаются в `/var/lib/scheduler/postgres-tls`. Повторный запуск ничего не
перезаписывает. В `.env.production` попадут только пути, которые печатает скрипт:
`VM_POSTGRES_CERT_DIR` и `PRODUCTION_DB_CA_FILE`. Приватный ключ сервера в контейнеры
приложения не монтируется.

## 5. Получатель age (необязательно)

Пропустите этот шаг, пока копирование выключено. Он нужен только вместе с
`--profile backup`.

Нужен пакет `age` (`sudo apt-get install -y age`) либо уже скачанный backup-образ
в `SCHEDULER_BACKUP_IMAGE`.

```bash
sudo ~/scheduler/deploy/vm/scripts/age-recipient.sh
```

Скрипт печатает `BACKUP_AGE_RECIPIENT=age1...`. Эту строку впишите в
`.env.production`. Файл identity (`/var/lib/scheduler/age/backup_age_identity`)
скопируйте с ВМ в отдельное хранилище и удалите копию на ВМ. В работающий
контейнер `backup` его не подключают: он нужен только когда вы сами проверяете
восстановление.

## 6. Каталог копий (необязательно)

Пропустите этот шаг, пока копирование выключено.

Проверьте свободное место (`df -h /`). По умолчанию образ 1 ГБ. Если место есть
и дампы будут больше, задайте размер до первого запуска, например
`sudo OFFSITE_IMAGE_SIZE=2G ~/scheduler/deploy/vm/scripts/setup-offsite-loop.sh`.
Иначе:

```bash
sudo ~/scheduler/deploy/vm/scripts/setup-offsite-loop.sh
```

Скрипт монтирует `/var/lib/scheduler/offsite.img` на `/mnt/scheduler-offsite`,
пишет строку в `/etc/fstab` и создаёт маркер. Владелец каталога — uid пользователя
`postgres` в backup-образе (у `postgres:16-alpine` это 70). Если
`backup-preflight` позже скажет, что каталог недоступен для записи, скачайте
образ, выполните `sudo SCHEDULER_BACKUP_IMAGE=... ~/scheduler/deploy/vm/scripts/setup-offsite-loop.sh`
ещё раз и перезапустите preflight.

Проверка, что маркер не лежит на корневом диске:

```bash
sudo umount /mnt/scheduler-offsite
test ! -f /mnt/scheduler-offsite/.scheduler-offsite && echo "маркер скрыт, так и должно быть"
sudo mount /mnt/scheduler-offsite
test -f /mnt/scheduler-offsite/.scheduler-offsite
```

`PRODUCTION_OFFSITE_PATH=/mnt/scheduler-offsite`.

## 7. Файл окружения

На сервере:

```bash
cp ~/scheduler/deploy/vm/.env.production.example ~/scheduler/.env.production
chmod 600 ~/scheduler/.env.production
```

Каждый секрет — свой запуск, значения разные:

```bash
openssl rand -base64 32
```

Так заполните:

- `POSTGRES_SUPERUSER_PASSWORD`
- `DATABASE_MIGRATOR_PASSWORD`
- `DATABASE_BOT_PASSWORD`
- `DATABASE_PARSER_PASSWORD`
- `DATABASE_PRIVACY_PASSWORD`
- `DATABASE_ADMIN_PASSWORD`
- `DATABASE_SITE_PASSWORD`
- `DATABASE_BACKUP_PASSWORD`
- `DATABASE_RESTORE_PASSWORD`
- `ADMIN_METRICS_TOKEN`

`BOT_TOKEN` возьмите у BotFather, не из `openssl`. `BACKUP_AGE_RECIPIENT` нужен
только если включаете `--profile backup` (шаг 5). `ADMIN_TRUSTED_PROXY_CIDRS` — подсеть из шага 2 (если адресов несколько, через
запятую, без пробела вокруг `0.0.0.0/0`). Пока там пример `192.0.2.0/24`,
`compose.sh` откажется поднимать стек.

Уже проставлены и менять их не нужно:

```text
ADMIN_PUBLIC_URL=https://scheduleradm.jskonst.ru
SITE_PUBLIC_URL=https://schedule.jskonst.ru
PRODUCTION_DATABASE_HOST=postgres
```

Строки `SCHEDULER_IMAGE` и `SCHEDULER_BACKUP_IMAGE` в примере — заглушки для
`config`. Рабочие digest CI записывает в `~/scheduler/.env.images`, и этот файл
перекрывает заглушки. Не вставляйте секреты в `.env.images`.

## 8. Caddy

В сниппете адреса по умолчанию уже `schedule.jskonst.ru` и
`scheduleradm.jskonst.ru`. Caddy подставит одноимённые переменные, только если они
есть в окружении контейнера.

```bash
cp ~/scheduler/deploy/vm/caddy/scheduler.caddy ~/alumni_map/deploy/compose/extra/scheduler.caddy
```

В `~/alumni_map/.env` добавьте хосты без `https://`:

```text
SCHEDULER_SITE_DOMAIN=schedule.jskonst.ru
SCHEDULER_ADMIN_DOMAIN=scheduleradm.jskonst.ru
```

Чтобы контейнер Caddy их увидел, в `~/alumni_map/deploy/compose/docker-compose.prod.yml`
у сервиса `caddy` рядом с `VAULTWARDEN_DOMAIN` добавьте:

```yaml
SCHEDULER_SITE_DOMAIN: ${SCHEDULER_SITE_DOMAIN:-}
SCHEDULER_ADMIN_DOMAIN: ${SCHEDULER_ADMIN_DOMAIN:-}
```

CI карты при выкладке перезаписывает `docker-compose.prod.yml` и не трогает
`extra/`. Пока этих строк в репозитории карты нет, после каждого деплоя карты
верните их. Пока переменные в контейнер не переданы, Caddy берёт те же имена из
значений по умолчанию в сниппете, так что сайты Scheduler не зависят от этой
правки. Пустой сниппет при ошибке просто уберите из `extra/` и снова поднимите
Caddy: карта вернётся.

Перезагрузка Caddy:

```bash
cd ~/alumni_map
docker compose -f docker-compose.yml -f deploy/compose/docker-compose.prod.yml up -d caddy
```

Админка: Caddy не ставит `X-Frame-Options` и не подменяет CSP. Приложение само
разрешает встраивание с `https://web.telegram.org`. Заголовок `X-Forwarded-For`
прокси заменяет на адрес клиента, а не дополняет. `CF-Connecting-IP` сбрасывается.
`/metrics` снаружи отвечает 404. Сайт получает `X-Frame-Options: DENY`.

## 9. Секреты GitHub

В репозитории `jskonst/Scheduler`: Settings → Secrets and variables → Actions.
Те же имена, что у карты. Значения — не содержимое `.env.production`.

| Секрет | Что это |
| --- | --- |
| `DEPLOY_SSH_KEY` | приватный ключ отдельной пары для CI, целиком |
| `DEPLOY_SSH_HOST` | IP или имя ВМ |
| `DEPLOY_SSH_USER` | пользователь на ВМ из группы `docker` |
| `DEPLOY_SSH_PORT` | необязательно, только если SSH не на 22 |

Пара создаётся на машине оператора, не в чате и не в git:

```bash
ssh-keygen -t ed25519 -f deploy_ed25519 -N ''
ssh-copy-id -i deploy_ed25519.pub <пользователь>@<vm>
ssh -i deploy_ed25519 <пользователь>@<vm> 'docker ps'
gh secret set DEPLOY_SSH_KEY < deploy_ed25519
gh secret set DEPLOY_SSH_HOST --body "<vm>"
gh secret set DEPLOY_SSH_USER --body "<пользователь>"
shred -u deploy_ed25519
```

Если какого-то из трёх обязательных секретов нет, job `deploy-vm` пропускается,
сборка образов при этом не считается ошибкой.

Образы публикует workflow тега `v*` в `ghcr.io/jskonst/scheduler` и
`ghcr.io/jskonst/scheduler-backup`. Если `docker pull` на ВМ ответит отказом,
один раз войдите с classic PAT со scope `read:packages` (токен в git не кладите):

```bash
echo "$GHCR_PAT" | docker login ghcr.io -u jskonst --password-stdin
```

Либо откройте пакеты GHCR для чтения без логина.

Job использует environment `prod`. Пока у него нет required reviewers, деплой не
ждёт подтверждения. Ревьюеров можно включить в Settings → Environments → prod,
как у карты.

## 10. Что делает CI после тега

Образы собираются только workflow `Release images` на теге `v*` (после CI и
CodeQL и smoke-теста), не на каждом push в `master`. Job `deploy-vm` идёт следом,
если секреты заданы.

На сервере он копирует compose-файлы и `deploy/vm` в `~/scheduler`, записывает
`~/scheduler/.env.images` с digest и выполняет:

```bash
./deploy/vm/scripts/compose.sh config --quiet
./deploy/vm/scripts/compose.sh pull
./deploy/vm/scripts/compose.sh run --rm --no-deps preflight
./deploy/vm/scripts/compose.sh up -d bot parser-worker privacy-worker admin site
./deploy/vm/scripts/compose.sh run --rm --no-deps preflight --database
```

`up` по зависимостям поднимает `log-reader`, Postgres, bootstrap восьми ролей и
migrator. Роли те же, что создаёт `scheduler-postgres-bootstrap` из backup-образа.
Следующий шаг скрипт не начинает, если предыдущий завершился с ошибкой.

Первый успешный прогон возможен после обязательных шагов 1–4 и 7–9. Шаги 5 и 6
нужны только для `--profile backup`. Если job пропустился из-за
пустых секретов, добавьте секреты и перезапустите workflow этого тега (Re-run all
jobs).

Откат: в `.env.images` впишите digest предыдущего выпуска и на сервере повторите
команды из блока выше. Незашифрованный dump и зашифрованные копии сами на старую
схему не откатываются; схема восстановления — в `docs/operations.md`.

## Проверка

Подождите выпуск сертификата Caddy (первый запрос к новому имени может занять
около полминуты).

```bash
cd ~/scheduler
./deploy/vm/scripts/compose.sh ps
curl -fsS https://schedule.jskonst.ru/api/ready
curl -fsS https://scheduleradm.jskonst.ru/api/ready
curl -sS -o /dev/null -w '%{http_code}\n' https://scheduleradm.jskonst.ru/metrics
./deploy/vm/scripts/compose.sh exec bot wget -q -O - http://127.0.0.1:8082/ready
./deploy/vm/scripts/compose.sh exec parser-worker wget -q -O - http://127.0.0.1:8083/ready
./deploy/vm/scripts/compose.sh exec privacy-worker wget -q -O - http://127.0.0.1:8084/ready
```

`/metrics` снаружи должен вернуть 404. Внутри админки метрики по-прежнему с
`ADMIN_METRICS_TOKEN`. Вход в админку — через Telegram Mini App на
`https://scheduleradm.jskonst.ru/app`. Аварийный вход по общему ключу в production
выключен (`ADMIN_ACCESS_LOGIN_ENABLED=false`).

Postgres с хоста не открывается: порта 5432 нет. Проверка TLS из сети Compose:

```bash
./deploy/vm/scripts/compose.sh exec postgres sh -ec \
  'PGPASSWORD="$POSTGRES_PASSWORD" PGSSLMODE=verify-full PGSSLROOTCERT=/var/lib/postgresql/tls/ca.crt psql -h postgres -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT 1"'
```
