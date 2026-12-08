"""Importa departamentos y residentes desde CSV. Idempotente y con errores reportados por línea.

    python scripts/importar_csv.py --edificio edificio_a departamentos.csv [--dry-run]

Columnas (cabecera obligatoria, orden libre, separador ',' o ';' detectado, UTF-8 con o sin BOM):

  numero             Departamento que la fila define o referencia. Obligatoria.
  coeficiente        Decimal (acepta coma). Obligatoria al crear un departamento nuevo.
  estacionamientos   Entero >= 0. Opcional (0 por defecto).
  codigo_cobro       Forma CC-XXXX-NNN (la usa el conciliador). Obligatoria al crear un departamento.
  nombre             Nombre del residente.
  rut                RUT con dígito verificador. Obligatorio si la fila trae residente.
  email, telefono    Opcionales; se validan si vienen.
  depto              Departamento del residente. Si falta, se usa numero.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import SessionLocal  # noqa: E402
from app.models import Edificio  # noqa: E402
from app.services.importacion import CAMPOS_UNIDAD, RE_CODIGO, Reporte, importar, leer_filas  # noqa: E402,F401


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Importa departamentos y residentes desde CSV.")
    p.add_argument("archivo")
    p.add_argument("--edificio", required=True, help="id del edificio destino")
    p.add_argument("--dry-run", action="store_true", help="valida y reporta sin escribir")
    args = p.parse_args(argv)
    try:
        with open(args.archivo, encoding="utf-8-sig") as f:
            texto = f.read()
    except (OSError, UnicodeDecodeError) as e:
        print(f"No se pudo leer el archivo: {e}", file=sys.stderr)
        return 2
    with SessionLocal() as db:
        if not db.get(Edificio, args.edificio):
            print(f"El edificio '{args.edificio}' no existe.", file=sys.stderr)
            return 2
        rep = importar(db, args.edificio, texto, dry_run=args.dry_run)
    modo = " (simulación, nada se escribió)" if args.dry_run else ""
    print(f"Departamentos: {rep.unidades_creadas} creados, {rep.unidades_actualizadas} actualizados{modo}")
    print(f"Residentes: {rep.residentes_creados} creados, {rep.residentes_actualizados} actualizados{modo}")
    print(f"Sin cambios: {rep.sin_cambios}")
    for a in rep.avisos:
        print(f"AVISO: {a}")
    for linea, msg in sorted(rep.errores):
        print(f"Línea {linea}: {msg}", file=sys.stderr)
    if rep.errores:
        print(f"{len(rep.errores)} fila(s) rechazada(s).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
