"""Indices compuestos de produccion e indice parcial de cobros SaaS.

Revision ID: 0017_indices_produccion
Revises: 0016_motor_qa_memoria
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa


revision = "0017_indices_produccion"
down_revision = "0016_motor_qa_memoria"
branch_labels = None
depends_on = None

_INDICES = [
    ("ix_residentes_edificio_unidad", "residentes", ["edificio_id", "unidad_id"], False),
    ("ix_residentes_edificio_email", "residentes", ["edificio_id", "email"], False),
    ("ix_tags_uid", "tags", ["uid"], True),
    ("ix_tags_unidad_tipo_estado", "tags", ["unidad_id", "tipo", "estado"], False),
    ("ix_visitas_no_show", "visitas", ["estado", "desde"], False),
    ("ix_visitas_edificio_estado_hasta", "visitas", ["edificio_id", "estado", "hasta"], False),
    ("ix_visitas_edificio_patente", "visitas", ["edificio_id", "patente"], False),
    ("ix_visitas_unidad_id", "visitas", ["unidad_id"], False),
    ("ix_reservas_espacio_slot", "reservas_espacio", ["espacio_id", "estado", "desde", "hasta"], False),
    ("ix_reservas_espacio_unidad_espacio_desde", "reservas_espacio", ["unidad_id", "espacio_id", "desde"], False),
    ("ix_reservas_espacio_edificio_hasta", "reservas_espacio", ["edificio_id", "hasta"], False),
    ("ix_cargos_edificio_saldo_venc", "cargos", ["edificio_id", "saldo", "vencimiento"], False),
    ("ix_cargos_edificio_periodo", "cargos", ["edificio_id", "periodo"], False),
    ("ix_cargos_unidad_saldo_periodo", "cargos", ["unidad_id", "saldo", "periodo"], False),
    ("ix_pagos_edificio_unidad_id", "pagos", ["edificio_id", "unidad_id", "id"], False),
    ("ix_pagos_edificio_fecha", "pagos", ["edificio_id", "fecha"], False),
    ("ix_eventos_edificio_id_pk", "eventos", ["edificio_id", "id"], False),
    ("ix_eventos_edificio_tipo_id", "eventos", ["edificio_id", "tipo", "id"], False),
    ("ix_eventos_creado", "eventos", ["creado"], False),
    ("ix_accesos_log_antirrebote", "accesos_log", ["edificio_id", "punto", "token", "creado"], False),
    ("ix_accesos_log_edificio_id_pk", "accesos_log", ["edificio_id", "id"], False),
    ("ix_accesos_log_creado", "accesos_log", ["creado"], False),
    ("ix_lecturas_pendientes_edificio_creado", "lecturas_pendientes", ["edificio_id", "creado"], False),
    ("ix_lecturas_pendientes_creado", "lecturas_pendientes", ["creado"], False),
    ("ix_intentos_login_clave_exitoso_creado", "intentos_login", ["clave", "exitoso", "creado"], False),
    ("ix_intentos_login_ip_exitoso_creado", "intentos_login", ["ip", "exitoso", "creado"], False),
    ("ix_notificaciones_outbox", "notificaciones", ["estado", "proximo_intento", "id"], False),
    ("ix_notificaciones_inbox", "notificaciones", ["edificio_id", "residente_id", "canal", "id"], False),
    ("ix_notificaciones_creado", "notificaciones", ["creado"], False),
    ("ix_incidencias_edificio_estado_id", "incidencias", ["edificio_id", "estado", "id"], False),
    ("ix_incidencias_edificio_autor_id", "incidencias", ["edificio_id", "autor_id", "id"], False),
    ("ix_incidencias_edificio_unidad_id", "incidencias", ["edificio_id", "unidad_id"], False),
    ("ix_comandos_acceso_disp_estado_id", "comandos_acceso", ["dispositivo_id", "estado", "id"], False),
    ("ix_comandos_acceso_expira", "comandos_acceso", ["expira"], False),
    ("ix_tokens_recuperacion_expira", "tokens_recuperacion", ["expira"], False),
    ("ix_adjuntos_op_edificio_entidad_id", "adjuntos_operacion", ["edificio_id", "entidad", "entidad_id", "id"], False),
    ("ix_adjuntos_op_entidad_creado", "adjuntos_operacion", ["entidad", "creado"], False),
    ("ix_registros_porteria_edificio_id_pk", "registros_porteria", ["edificio_id", "id"], False),
    ("ix_registros_porteria_entrada", "registros_porteria", ["entrada"], False),
    ("ix_errores_log_creado", "errores_log", ["creado"], False),
    ("ix_auditoria_ia_edificio_id_pk", "auditoria_consultas_ia", ["edificio_id", "id"], False),
    ("ix_auditoria_ia_creado", "auditoria_consultas_ia", ["creado"], False),
    ("ix_sesiones_memoria_actualizado", "sesiones_memoria", ["actualizado"], False),
]


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        insp = sa.inspect(bind)
        uqs = [uq for uq in insp.get_unique_constraints("cobros_saas") if uq.get("column_names") == ["edificio_id", "periodo"]]
        if uqs:
            nombre = uqs[0].get("name")
            if nombre:
                with op.batch_alter_table("cobros_saas") as batch_op:
                    batch_op.drop_constraint(nombre, type_="unique")
            else:
                naming = {"uq": "uq_%(table_name)s_%(column_0_name)s"}
                with op.batch_alter_table("cobros_saas", naming_convention=naming) as batch_op:
                    batch_op.drop_constraint("uq_cobros_saas_edificio_id", type_="unique")
    else:
        op.drop_constraint("cobros_saas_edificio_id_periodo_key", "cobros_saas", type_="unique")

    op.create_index(
        "uq_cobros_saas_edificio_periodo_activo",
        "cobros_saas",
        ["edificio_id", "periodo"],
        unique=True,
        postgresql_where=sa.text("estado <> 'anulado'"),
        sqlite_where=sa.text("estado != 'anulado'"),
    )

    for name, table, cols, uniq in _INDICES:
        op.create_index(name, table, cols, unique=uniq)


def downgrade() -> None:
    for name, table, _cols, _uniq in reversed(_INDICES):
        op.drop_index(name, table_name=table)

    op.drop_index("uq_cobros_saas_edificio_periodo_activo", table_name="cobros_saas")
    with op.batch_alter_table("cobros_saas") as batch_op:
        batch_op.create_unique_constraint("cobros_saas_edificio_id_periodo_key", ["edificio_id", "periodo"])
