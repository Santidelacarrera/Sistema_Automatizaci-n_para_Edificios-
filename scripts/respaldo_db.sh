#!/usr/bin/env bash
# Copia de seguridad de la base (PostgreSQL / Supabase) en formato comprimido de pg_dump.
#   DATABASE_URL=postgresql+psycopg://... scripts/respaldo_db.sh
# Variables: RESPALDO_DIR (por defecto ./respaldos), RESPALDO_DIAS (por defecto 14: borra copias más viejas).
# Programar a diario con cron, p. ej.:  15 3 * * *  cd /ruta/al/proyecto && scripts/respaldo_db.sh >> respaldos/respaldo.log 2>&1
# Nunca imprime la cadena de conexión (lleva la contraseña). Los archivos quedan con permiso 600.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -z "${DATABASE_URL:-}" ] && [ -f .env ]; then
  DATABASE_URL="$({ grep -m1 '^DATABASE_URL=' .env || true; } | tr -d '\r' | sed -E "s/^DATABASE_URL=//; s/^[\"']//; s/[\"']$//")"
fi
[ -n "${DATABASE_URL:-}" ] || { echo "Falta DATABASE_URL (en el entorno o en .env)."; exit 1; }
URL="${DATABASE_URL/postgresql+psycopg:/postgresql:}"   # pg_dump no entiende el prefijo de SQLAlchemy
case "$URL" in postgresql:*|postgres:*) ;; *) echo "DATABASE_URL no es de PostgreSQL: este script no sirve para SQLite."; exit 1;; esac
command -v pg_dump >/dev/null || { echo "Falta pg_dump (instale postgresql-client)."; exit 1; }

DIR="${RESPALDO_DIR:-./respaldos}"; DIAS="${RESPALDO_DIAS:-14}"
mkdir -p "$DIR"; chmod 700 "$DIR"
ARCHIVO="$DIR/edificios-$(date +%Y%m%d-%H%M%S).dump"
TMP_ARCHIVO="$ARCHIVO.tmp"
PGPASS_TMP=""
umask 077
trap 'rm -f "$TMP_ARCHIVO" "$ARCHIVO.err" "${PGPASS_TMP:-}"' EXIT

if command -v python3 >/dev/null 2>&1; then
  PG_INFO="$(python3 - "$URL" <<'PY'
import sys, urllib.parse
u = urllib.parse.urlsplit(sys.argv[1])
if not u.password:
    print(sys.argv[1]); print("")
else:
    host = u.hostname or "localhost"; port = u.port or 5432; db = (u.path or "/").lstrip("/") or "*"
    user = urllib.parse.unquote(u.username or ""); pw = urllib.parse.unquote(u.password)
    esc = lambda s: s.replace("\\", "\\\\").replace(":", "\\:")
    host_url = f"[{host}]" if ":" in host else host
    netloc = f"{urllib.parse.quote(user, safe='')}@{host_url}:{port}"
    print(urllib.parse.urlunsplit((u.scheme, netloc, u.path, u.query, "")))
    print(f"{esc(host)}:{port}:{esc(db)}:{esc(user)}:{esc(pw)}")
PY
)"
  URL_LIMPIA="$(printf '%s\n' "$PG_INFO" | sed -n '1p')"
  PGPASS_LINEA="$(printf '%s\n' "$PG_INFO" | sed -n '2p')"
  if [ -n "$PGPASS_LINEA" ]; then
    PGPASS_TMP="$(mktemp)"
    chmod 600 "$PGPASS_TMP"
    printf '%s\n' "$PGPASS_LINEA" > "$PGPASS_TMP"
    export PGPASSFILE="$PGPASS_TMP"
    URL="$URL_LIMPIA"
  fi
fi

if ! pg_dump --format=custom --no-owner --no-privileges --dbname="$URL" --file="$TMP_ARCHIVO" 2>"$ARCHIVO.err"; then
  sed -E 's#(postgres(ql)?(\+[a-z]+)?://[^:/ ]+:)[^@ ]+@#\1****@#g' "$ARCHIVO.err" >&2
  echo "El respaldo falló."; exit 1
fi
pg_restore --list "$TMP_ARCHIVO" >/dev/null || { echo "El archivo generado no se puede leer: respaldo inválido."; exit 1; }
mv "$TMP_ARCHIVO" "$ARCHIVO"
find "$DIR" -name 'edificios-*.dump' -mtime "+$DIAS" -delete
echo "Respaldo listo: $ARCHIVO ($(du -h "$ARCHIVO" | cut -f1)). Se conservan $DIAS días."
