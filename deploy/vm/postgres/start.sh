#!/bin/sh
# Enable TLS inside the official postgres:16 image and keep the process inside
# a 512 MiB cgroup. Clients use DATABASE_SSLMODE=verify-full and connect to the
# Compose DNS name "postgres", which must be on the server certificate.
set -eu

tls_dir=/var/lib/postgresql/tls
mkdir -p "$tls_dir"
cp /vm-tls/certs/server.key "$tls_dir/server.key"
cp /vm-tls/certs/server.crt "$tls_dir/server.crt"
cp /vm-tls/certs/ca.crt "$tls_dir/ca.crt"
chown -R postgres:postgres "$tls_dir"
chmod 0700 "$tls_dir"
chmod 0600 "$tls_dir/server.key"
chmod 0644 "$tls_dir/server.crt" "$tls_dir/ca.crt"

exec docker-entrypoint.sh postgres \
  -c ssl=on \
  -c ssl_cert_file=/var/lib/postgresql/tls/server.crt \
  -c ssl_key_file=/var/lib/postgresql/tls/server.key \
  -c ssl_ca_file=/var/lib/postgresql/tls/ca.crt \
  -c hba_file=/vm-tls/pg_hba.conf \
  -c password_encryption=scram-sha-256 \
  -c listen_addresses='*' \
  -c shared_buffers=128MB \
  -c effective_cache_size=256MB \
  -c work_mem=4MB \
  -c maintenance_work_mem=32MB \
  -c wal_buffers=4MB \
  -c max_wal_size=256MB \
  -c min_wal_size=32MB \
  -c checkpoint_completion_target=0.9 \
  -c max_connections=40 \
  -c superuser_reserved_connections=3 \
  -c max_parallel_workers_per_gather=0 \
  -c max_parallel_workers=2 \
  -c max_worker_processes=4 \
  -c huge_pages=off
