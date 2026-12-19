#!/bin/sh
# Local stand-in for PRODUCTION_OFFSITE_PATH.
#
# Production rejects BACKUP_REQUIRE_OFFSITE=false. This script creates a loop
# file, mounts it, and writes .scheduler-offsite only after the mount is up.
# The file lives on the same disk as PostgreSQL. It is not an independent copy.
# See deploy/vm/README.md.
set -eu

image=${OFFSITE_IMAGE_PATH:-/var/lib/scheduler/offsite.img}
mount=${OFFSITE_MOUNT:-/mnt/scheduler-offsite}
size=${OFFSITE_IMAGE_SIZE:-1G}
uid=${OFFSITE_OWNER_UID:-70}
gid=${OFFSITE_OWNER_GID:-70}

if [ "$(id -u)" -ne 0 ]; then
  echo "Запустите от root: sudo $0" >&2
  exit 1
fi

if [ -L "$image" ]; then
  echo "Образ $image не должен быть символической ссылкой." >&2
  exit 1
fi

mkdir -p "$(dirname "$image")" "$mount"

if [ ! -e "$image" ]; then
  if ! fallocate -l "$size" "$image"; then
    echo "fallocate не удался, образ не создан. Освободите место или задайте OFFSITE_IMAGE_SIZE." >&2
    exit 1
  fi
  chmod 0600 "$image"
fi

mount_target() {
  findmnt -n -T "$1" -o TARGET 2>/dev/null || true
}

if [ "$(mount_target "$mount")" != "$mount" ] && [ -f "$mount/.scheduler-offsite" ]; then
  echo "Удалите $mount/.scheduler-offsite: маркер нельзя оставлять на несмонтированном каталоге." >&2
  exit 1
fi

if [ "$(mount_target "$mount")" != "$mount" ]; then
  fstype=$(blkid -o value -s TYPE "$image" 2>/dev/null || true)
  if [ -z "$fstype" ]; then
    mkfs.ext4 -F -L scheduler-offsite "$image"
  elif [ "$fstype" != "ext4" ]; then
    echo "У образа тип $fstype, форматирование отменено." >&2
    exit 1
  fi
fi

fstab_line="$image $mount ext4 loop,nofail 0 2"
if ! grep -qxF "$fstab_line" /etc/fstab; then
  printf '%s\n' "$fstab_line" >> /etc/fstab
fi

if [ "$(mount_target "$mount")" != "$mount" ]; then
  mount "$mount"
fi

if [ "$(mount_target "$mount")" != "$mount" ]; then
  echo "Каталог $mount не смонтирован отдельной файловой системой." >&2
  exit 1
fi

loop_src=$(findmnt -n -o SOURCE -T "$mount")
loop_back=$(losetup -n -O BACK-FILE "$loop_src" 2>/dev/null || true)
if [ "$(readlink -f "$loop_back")" != "$(readlink -f "$image")" ]; then
  echo "Точка $mount смонтирована с $loop_src ($loop_back), а не с $image." >&2
  exit 1
fi

if [ -n "${SCHEDULER_BACKUP_IMAGE:-}" ] && docker image inspect "$SCHEDULER_BACKUP_IMAGE" >/dev/null 2>&1; then
  uid=$(docker run --rm --entrypoint id "$SCHEDULER_BACKUP_IMAGE" -u)
  gid=$(docker run --rm --entrypoint id "$SCHEDULER_BACKUP_IMAGE" -g)
fi

chown "$uid:$gid" "$mount"
chmod 0700 "$mount"
if [ ! -f "$mount/.scheduler-offsite" ]; then
  printf '%s\n' scheduler-offsite > "$mount/.scheduler-offsite"
fi
chown "$uid:$gid" "$mount/.scheduler-offsite"
chmod 0644 "$mount/.scheduler-offsite"

echo "Смонтировано: $mount ($(findmnt -n -o SOURCE,FSTYPE,TARGET -T "$mount"))"
echo "В .env.production: PRODUCTION_OFFSITE_PATH=$mount"
echo "Это тот же диск, что и у ВМ. Потеря диска забирает и базу, и эти копии."
