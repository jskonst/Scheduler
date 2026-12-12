#!/bin/sh
# Private CA and a server certificate whose SAN is the Compose DNS name.
# The CA certificate is what PRODUCTION_DB_CA_FILE points at. The private keys
# stay on this host; do not copy them into Git or into GitHub.
set -eu

dest=${1:-/var/lib/scheduler/postgres-tls}
days=${CERT_DAYS:-3650}

if [ "$(id -u)" -ne 0 ]; then
  echo "Запустите от root, чтобы ключ сервера не лежал в домашнем каталоге: sudo $0 $dest" >&2
  exit 1
fi

if [ -e "$dest/ca.key" ] || [ -e "$dest/server.key" ] || [ -e "$dest/ca.crt" ] || [ -e "$dest/server.crt" ]; then
  echo "В $dest уже есть сертификаты. Скрипт их не перезаписывает." >&2
  exit 1
fi

mkdir -p "$dest"
chmod 0755 "$dest"
umask 077

openssl req -x509 -newkey rsa:2048 -nodes -days "$days" \
  -subj '/CN=Scheduler VM CA' \
  -addext 'basicConstraints=critical,CA:TRUE' \
  -keyout "$dest/ca.key" -out "$dest/ca.crt"

openssl req -newkey rsa:2048 -nodes \
  -subj '/CN=postgres' \
  -keyout "$dest/server.key" -out "$dest/server.csr"

cat > "$dest/server.ext" <<'EOF'
basicConstraints=CA:FALSE
subjectAltName=DNS:postgres,DNS:scheduler-postgres
extendedKeyUsage=serverAuth
keyUsage=digitalSignature,keyEncipherment
EOF

openssl x509 -req -days "$days" -sha256 \
  -in "$dest/server.csr" \
  -CA "$dest/ca.crt" -CAkey "$dest/ca.key" -CAcreateserial \
  -extfile "$dest/server.ext" -out "$dest/server.crt"

rm -f "$dest/server.csr" "$dest/ca.srl"
chmod 0644 "$dest/ca.crt" "$dest/server.crt" "$dest/server.ext"
chmod 0600 "$dest/ca.key" "$dest/server.key"

echo "CA: $dest/ca.crt"
echo "В .env.production:"
echo "  VM_POSTGRES_CERT_DIR=$dest"
echo "  PRODUCTION_DB_CA_FILE=$dest/ca.crt"
echo "  PRODUCTION_DATABASE_HOST=postgres"
