#!/usr/bin/env bash
# Restaura un respaldo en una base VACÍA y muestra cuántas filas trae, para comprobar que sirve.
#   scripts/restaurar_db.sh respaldos/edificios-AAAAMMDD-HHMMSS.dump postgresql://usuario:clave@host/base_vacia
# Por seguridad nunca restaura sobre la base en uso (DATABASE_URL) salvo que se pase --sobrescribir.
# Haga esta prueba al menos una vez antes de depender de los respaldos.
set -euo pipefail
cd "$(dirname "$0")/.."
SOBRE=0; ARGS=()
for a in "$@"; do [ "$a" = "--sobrescribir" ] && SOBRE=1 || ARGS+=("$a"); done
[ "${#ARGS[@]}" -eq 2 ] || { echo "Uso: $0 archivo.dump postgresql://destino [--sobrescribir]"; exit 1; }
ARCHIVO="${ARGS[0]}"
DEST="${ARGS[1]/postgresql+psycopg:/postgresql:}"; DEST="${DEST/#postgres:/postgresql:}"
[ -f "$ARCHIVO" ] || { echo "No existe $ARCHIVO"; exit 1; }
command -v pg_restore >/dev/null || { echo "Falta pg_restore (instale postgresql-client)."; exit 1; }
command -v psql >/dev/null || { echo "Falta psql (instale postgresql-client)."; exit 1; }
if [ -z "${DATABASE_URL:-}" ] && [ -f .env ]; then
  DATABASE_URL="$({ grep -m1 '^DATABASE_URL=' .env || true; } | tr -d '\r' | sed -E "s/^DATABASE_URL=//; s/^[\"']//; s/[\"']$//")"
fi
ACTUAL="${DATABASE_URL:-}"; ACTUAL="${ACTUAL/postgresql+psycopg:/postgresql:}"; ACTUAL="${ACTUAL/#postgres:/postgresql:}"
if [ "$SOBRE" -eq 0 ] && [ -n "$ACTUAL" ] && [ "$DEST" = "$ACTUAL" ]; then
  echo "El destino es la base en uso. Restaure en una base vacía, o repita con --sobrescribir si de verdad quiere reemplazarla."; exit 1
fi
PGPASS_TMP=""
trap 'rm -f "${PGPASS_TMP:-}"' EXIT
if command -v python3 >/dev/null 2>&1; then
  PG_INFO="$(python3 - "$DEST" <<'PY'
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
  DEST_LIMPIO="$(printf '%s\n' "$PG_INFO" | sed -n '1p')"
  PGPASS_LINEA="$(printf '%s\n' "$PG_INFO" | sed -n '2p')"
  if [ -n "$PGPASS_LINEA" ]; then
    PGPASS_TMP="$(mktemp)"
    chmod 600 "$PGPASS_TMP"
    printf '%s\n' "$PGPASS_LINEA" > "$PGPASS_TMP"
    export PGPASSFILE="$PGPASS_TMP"
    DEST="$DEST_LIMPIO"
  fi
fi
OPCIONES=()
if [ "$SOBRE" -eq 1 ]; then
  OPCIONES+=(--clean --if-exists)
else
  TABLAS="$(psql "$DEST" -At -v ON_ERROR_STOP=1 -c "select count(*) from information_schema.tables where table_schema = 'public';")"
  [ "$TABLAS" = "0" ] || { echo "El destino no está vacío. No se ha modificado."; exit 1; }
fi
pg_restore --no-owner --no-privileges --exit-on-error --single-transaction --dbname="$DEST" ${OPCIONES[@]+"${OPCIONES[@]}"} "$ARCHIVO"
echo "Restauración terminada. Filas por tabla:"
psql "$DEST" -At -v ON_ERROR_STOP=1 -c "select 'unidades', count(*) from unidades union all select 'residentes', count(*) from residentes union all select 'vehiculos', count(*) from vehiculos union all select 'tags', count(*) from tags union all select 'cargos', count(*) from cargos union all select 'pagos', count(*) from pagos;"
