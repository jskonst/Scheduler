#!/bin/sh
# Create an age identity once. Print the public recipient for BACKUP_AGE_RECIPIENT.
# Copy the identity file off the VM. The running backup container must not receive it.
set -eu

dest=${1:-/var/lib/scheduler/age}
identity="$dest/backup_age_identity"

if [ "$(id -u)" -ne 0 ]; then
  echo "Запустите от root: sudo $0" >&2
  exit 1
fi

mkdir -p "$dest"
chmod 0700 "$dest"

run_keygen() {
  if command -v age-keygen >/dev/null 2>&1; then
    if [ ! -f "$identity" ]; then
      umask 077
      age-keygen -o "$identity"
    fi
    age-keygen -y "$identity"
    return 0
  fi
  image=${SCHEDULER_BACKUP_IMAGE:-}
  if [ -z "$image" ] || ! docker image inspect "$image" >/dev/null 2>&1; then
    echo "Нет age-keygen и нет локального образа SCHEDULER_BACKUP_IMAGE." >&2
    echo "Установите пакет age (sudo apt-get install -y age) либо сначала скачайте backup-образ и задайте SCHEDULER_BACKUP_IMAGE." >&2
    exit 1
  fi
  if [ ! -f "$identity" ]; then
    docker run --rm --user 0:0 --entrypoint age-keygen -v "$dest:/keys" "$image" -o /keys/backup_age_identity
    chmod 0600 "$identity"
  fi
  docker run --rm --entrypoint age-keygen -v "$identity:/keys/backup_age_identity:ro" "$image" -y /keys/backup_age_identity
}

recipient=$(run_keygen | tr -d '\r' | grep '^age1' | tail -n 1) || exit 1
case "$recipient" in
  age1*) ;;
  *)
    echo "Не удалось получить recipient age." >&2
    exit 1
    ;;
esac

echo "Файл identity: $identity"
echo "Скопируйте его с ВМ в отдельное хранилище и удалите копию на ВМ."
echo "В постоянно работающий backup-контейнер identity не подключайте."
echo "В .env.production одна строка:"
echo "BACKUP_AGE_RECIPIENT=$recipient"
