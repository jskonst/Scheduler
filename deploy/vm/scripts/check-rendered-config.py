#!/usr/bin/env python3
"""Assert the merged VM compose config keeps the production safety rules."""

import json
import sys


def fail(message):
    print(message, file=sys.stderr)
    sys.exit(1)


def env_map(service):
    raw = service.get("environment") or {}
    if isinstance(raw, dict):
        return {str(key): str(value) for key, value in raw.items()}
    mapped = {}
    for item in raw:
        key, _, value = str(item).partition("=")
        mapped[key] = value
    return mapped


def published_ports(service):
    ports = service.get("ports") or []
    found = []
    for port in ports:
        if isinstance(port, dict):
            found.append(str(port.get("published", "")))
        else:
            found.append(str(port))
    return found


def main():
    profile_backup = len(sys.argv) > 2 and sys.argv[2] == "backup"
    with open(sys.argv[1], encoding="utf-8") as handle:
        config = json.load(handle)
    services = config["services"]
    for name in ("prometheus", "alertmanager", "blackbox", "node-exporter", "telegram-mock"):
        if name in services:
            fail(f"{name} must stay out of the VM stack")

    admin = services["admin"]
    site = services["site"]
    postgres = services["postgres"]
    if "scheduler-admin" not in (admin.get("networks") or {}).get("shared", {}).get("aliases", []):
        fail("admin is missing the scheduler-admin alias on vm-shared")
    if "scheduler-site" not in (site.get("networks") or {}).get("shared", {}).get("aliases", []):
        fail("site is missing the scheduler-site alias on vm-shared")
    if "default" not in (admin.get("networks") or {}) or "default" not in (site.get("networks") or {}):
        fail("admin and site must stay on the compose network to reach postgres")
    if "shared" in (postgres.get("networks") or {}):
        fail("postgres must not join vm-shared")
    if postgres.get("profiles"):
        fail(f"postgres profiles must be empty, got {postgres.get('profiles')}")

    for name in ("admin", "site", "postgres"):
        for published in published_ports(services[name]):
            if published not in ("", "None"):
                fail(f"{name} publishes host port {published}")

    depends = services["postgres-bootstrap"].get("depends_on") or {}
    backup_dep = depends.get("backup-preflight") or {}
    if backup_dep.get("required", True):
        fail("postgres-bootstrap must treat backup-preflight as optional")

    if profile_backup:
        for name in ("backup", "backup-preflight"):
            if name not in services:
                fail(f"{name} must be present when profile backup is enabled")
            if "backup" not in (services[name].get("profiles") or []):
                fail(f"{name} must stay behind the backup profile")
            value = env_map(services[name]).get("BACKUP_REQUIRE_OFFSITE")
            if value != "true":
                fail(f"{name} BACKUP_REQUIRE_OFFSITE={value!r}, production requires true")
    else:
        for name in ("backup", "backup-preflight"):
            if name in services:
                fail(f"{name} must stay disabled unless profile backup is enabled")

    admin_env = env_map(admin)
    if admin_env.get("DATABASE_SSLMODE") != "verify-full":
        fail("admin DATABASE_SSLMODE is not verify-full")
    if admin_env.get("ADMIN_PUBLIC_URL") != "https://scheduleradm.jskonst.ru":
        fail(f"ADMIN_PUBLIC_URL={admin_env.get('ADMIN_PUBLIC_URL')!r}")
    preflight_env = env_map(services["preflight"])
    if preflight_env.get("SITE_PUBLIC_URL") != "https://schedule.jskonst.ru":
        fail(f"SITE_PUBLIC_URL={preflight_env.get('SITE_PUBLIC_URL')!r}")
    if "sha256:" not in services["admin"].get("image", ""):
        fail("admin image is not pinned by digest")
    mem = str(postgres.get("mem_limit"))
    if mem not in {"536870912", "512m", "512mb", "512M"}:
        fail(f"postgres mem_limit={mem!r}")
    print("vm compose config checks passed")


if __name__ == "__main__":
    main()
