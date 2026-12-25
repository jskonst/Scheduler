#!/bin/sh
# One command line for the VM stack. Later --env-file wins, so .env.images
# (written by CI, digests only) overrides SCHEDULER_IMAGE lines in .env.production.
set -eu

root=$(CDPATH='' cd -- "$(dirname "$0")/../../.." && pwd)
cd "$root"

if [ "$#" -eq 0 ]; then
  echo "usage: $0 <аргументы docker compose>" >&2
  exit 1
fi

if [ ! -f .env.production ]; then
  echo "Нет $root/.env.production. Создайте его на сервере. CI этот файл не записывает." >&2
  exit 1
fi

backup_enabled=false
prev=
for arg in "$@"; do
  case "$arg" in
    --profile=backup|--profile=backup,*|--profile=*,backup|--profile=*,backup,*)
      backup_enabled=true
      ;;
  esac
  if [ "$prev" = "--profile" ] && [ "$arg" = "backup" ]; then
    backup_enabled=true
  fi
  case "$arg" in
    backup|backup-preflight)
      backup_enabled=true
      ;;
  esac
  prev=$arg
done
case ",${COMPOSE_PROFILES:-}," in
  *,backup,*) backup_enabled=true ;;
esac

if [ "$1" != "config" ]; then
  if grep -q '^ADMIN_TRUSTED_PROXY_CIDRS=192\.0\.2\.0/24$' .env.production; then
    echo "Замените ADMIN_TRUSTED_PROXY_CIDRS на подсеть сети vm-shared (docker network inspect vm-shared)." >&2
    exit 1
  fi
  if [ "$backup_enabled" = true ]; then
    offsite=$(grep -E '^PRODUCTION_OFFSITE_PATH=' .env.production | tail -n 1 | cut -d= -f2- | tr -d '\r')
    if [ -z "$offsite" ] || [ ! -d "$offsite" ] || [ ! -f "$offsite/.scheduler-offsite" ]; then
      echo "Профиль backup включён: PRODUCTION_OFFSITE_PATH должен быть смонтированным каталогом с файлом .scheduler-offsite." >&2
      exit 1
    fi
    mount_target=$(findmnt -n -T "$offsite" -o TARGET)
    if [ "$mount_target" != "$offsite" ]; then
      echo "PRODUCTION_OFFSITE_PATH ($offsite) не является точкой монтирования. Маркер на корневом диске не принимается." >&2
      exit 1
    fi
  fi
fi

# Optional local override, not copied by CI. Loaded after the VM file unless
# the caller already named docker-compose.proxy.yml.
if [ -f "$root/docker-compose.proxy.yml" ]; then
  proxy_already=false
  for arg in "$@"; do
    case "$arg" in
      *docker-compose.proxy.yml)
        proxy_already=true
        break
        ;;
    esac
  done
  if [ "$proxy_already" = false ]; then
    set -- -f "$root/docker-compose.proxy.yml" "$@"
  fi
fi

# Scheduler AI is opt-in on this VM: enabled only when .env.production sets
# SCHEDULER_AI_ENABLED=true (and provides SCHEDULER_AI_MODELS_DIR and
# DATABASE_AI_PASSWORD). AI compose files are loaded before the proxy override.
if [ -f "$root/docker-compose.ai.yml" ] && grep -Eq '^SCHEDULER_AI_ENABLED=true[[:space:]]*$' .env.production; then
  set -- -f "$root/docker-compose.ai.yml" -f "$root/docker-compose.ai.production.yml" "$@"
fi

if [ -f .env.images ]; then
  exec docker compose \
    --env-file .env.production \
    --env-file .env.images \
    -f docker-compose.yml \
    -f docker-compose.production.yml \
    -f deploy/vm/docker-compose.vm.yml \
    "$@"
fi

exec docker compose \
  --env-file .env.production \
  -f docker-compose.yml \
  -f docker-compose.production.yml \
  -f deploy/vm/docker-compose.vm.yml \
  "$@"
