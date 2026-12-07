"""Esquema multi-tenant: toda tabla de negocio lleva ``edificio_id``."""
import enum
from datetime import date, datetime

from sqlalchemy import (JSON, Boolean, Date, DateTime, Enum, Float, ForeignKey, Index, Integer,
                        Numeric, String, UniqueConstraint)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .config import utcnow
from .db import Base


class Rol(str, enum.Enum):
    superadmin = "superadmin"
    admin = "admin"
    residente = "residente"
    conserje = "conserje"


class TipoTag(str, enum.Enum):
    vehicular = "vehicular"  # RFID UHF 10-15 m
    peatonal = "peatonal"    # RFID 13.56 MHz / llavero


class EstadoTag(str, enum.Enum):
    activo = "activo"
    perdido = "perdido"        # el residente lo reportó perdido: deja de abrir de inmediato
    bloqueado = "bloqueado"    # bloqueo administrativo (p. ej. morosidad, uso indebido)


class ModoAcceso(str, enum.Enum):
    """Qué credenciales vehiculares se exigen para abrir el portón."""
    sticker_o_patente = "sticker_o_patente"  # cualquiera de las dos (más cómodo)
    sticker_y_patente = "sticker_y_patente"  # ambas, del mismo vehículo (frente a clonación)
    solo_sticker = "solo_sticker"
    solo_patente = "solo_patente"


class EstadoVisita(str, enum.Enum):
    reservada = "reservada"
    llego = "llego"
    no_show = "no_show"
    cancelada = "cancelada"


class Edificio(Base):
    __tablename__ = "edificios"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # p.ej. "edificio_a"
    nombre: Mapped[str] = mapped_column(String(120))
    activo: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    cupos_visitas: Mapped[int] = mapped_column(Integer, default=6)
    max_estac_por_unidad: Mapped[int] = mapped_column(Integer, default=2)
    tolerancia_visita_min: Mapped[int] = mapped_column(Integer, default=20)
    device_api_key: Mapped[str] = mapped_column(String(80), unique=True)
    modo_acceso: Mapped[str] = mapped_column(String(30), default=ModoAcceso.sticker_o_patente.value)
    ventana_coincidencia_s: Mapped[int] = mapped_column(Integer, default=10)  # sticker_y_patente
    antirrebote_s: Mapped[int] = mapped_column(Integer, default=3)           # misma credencial repetida
    anti_passback: Mapped[bool] = mapped_column(Boolean, default=False)      # requiere dirección en la lectura
    umbral_confianza_patente: Mapped[float] = mapped_column(Float, default=0.85)


class Unidad(Base):
    __tablename__ = "unidades"
    __table_args__ = (UniqueConstraint("edificio_id", "numero"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    numero: Mapped[str] = mapped_column(String(20))
    coeficiente: Mapped[float] = mapped_column(Numeric(9, 6))  # copropiedad, suma ~1 por edificio
    codigo_cobro: Mapped[str] = mapped_column(String(30), unique=True)
    estacionamientos: Mapped[int] = mapped_column(Integer, default=0)
    torre: Mapped[str] = mapped_column(String(40), default="", server_default="")
    piso: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saldo_favor: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    residentes: Mapped[list["Residente"]] = relationship(back_populates="unidad")


class Residente(Base):
    __tablename__ = "residentes"
    __table_args__ = (
        Index("ix_residentes_edificio_unidad", "edificio_id", "unidad_id"),
        Index("ix_residentes_edificio_email", "edificio_id", "email"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"))
    nombre: Mapped[str] = mapped_column(String(120))
    rut: Mapped[str] = mapped_column(String(15), index=True)
    email: Mapped[str] = mapped_column(String(160), default="")
    telefono: Mapped[str] = mapped_column(String(20), default="", index=True)  # solo dígitos, con país
    password_hash: Mapped[str] = mapped_column(String(200), default="")
    rol: Mapped[Rol] = mapped_column(Enum(Rol), default=Rol.residente)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    session_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    unidad: Mapped[Unidad] = relationship(back_populates="residentes")


class Tag(Base):
    __tablename__ = "tags"
    __table_args__ = (
        UniqueConstraint("edificio_id", "uid"),
        Index("ix_tags_uid", "uid", unique=True),
        Index("ix_tags_unidad_tipo_estado", "unidad_id", "tipo", "estado"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"))
    residente_id: Mapped[int | None] = mapped_column(ForeignKey("residentes.id"))
    uid: Mapped[str] = mapped_column(String(40))  # canónico: ver services/credenciales.py
    formato: Mapped[str] = mapped_column(String(12), default="epc")  # epc | wiegand26 | wiegand34 | rc522
    tipo: Mapped[TipoTag] = mapped_column(Enum(TipoTag))
    estado: Mapped[str] = mapped_column(String(12), default=EstadoTag.activo.value)
    fecha_alta: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ultima_lectura: Mapped[datetime | None] = mapped_column(DateTime)

    @hybrid_property
    def activo(self) -> bool:
        return self.estado == EstadoTag.activo.value

    @activo.inplace.setter
    def _set_activo(self, valor: bool) -> None:
        self.estado = EstadoTag.activo.value if valor else EstadoTag.bloqueado.value

    @activo.inplace.expression
    def _activo_expr(cls):
        return cls.estado == EstadoTag.activo.value


class Visita(Base):
    __tablename__ = "visitas"
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"))
    nombre_visita: Mapped[str] = mapped_column(String(120))
    patente: Mapped[str] = mapped_column(String(12), default="")
    usa_estacionamiento: Mapped[bool] = mapped_column(Boolean, default=True)
    desde: Mapped[datetime] = mapped_column(DateTime)
    hasta: Mapped[datetime] = mapped_column(DateTime)
    codigo_qr: Mapped[str] = mapped_column(String(64), unique=True)
    usos_max: Mapped[int] = mapped_column(Integer, default=2)  # entrada + salida
    usos: Mapped[int] = mapped_column(Integer, default=0)
    estado: Mapped[EstadoVisita] = mapped_column(Enum(EstadoVisita), default=EstadoVisita.reservada)
    llegada_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (
        Index("ix_visitas_ventana", "edificio_id", "desde", "hasta"),
        Index("ix_visitas_no_show", "estado", "desde"),
        Index("ix_visitas_edificio_estado_hasta", "edificio_id", "estado", "hasta"),
        Index("ix_visitas_edificio_patente", "edificio_id", "patente"),
        Index("ix_visitas_unidad_id", "unidad_id"),
    )


class Regla(Base):
    __tablename__ = "reglas"
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    accion: Mapped[str] = mapped_column(String(60))  # p.ej. "reservar_quincho"
    tipo: Mapped[str] = mapped_column(String(40))    # horario | max_por_mes | bloquear_morosos | multa_cancelacion | anticipacion
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)


class EspacioComun(Base):
    __tablename__ = "espacios_comunes"
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    nombre: Mapped[str] = mapped_column(String(60))  # "quincho"
    accion: Mapped[str] = mapped_column(String(60))  # clave de reglas
    tarifa: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    aforo: Mapped[int] = mapped_column(Integer, default=0)  # personas máximas; 0 = sin límite
    garantia: Mapped[float] = mapped_column(Numeric(12, 2), default=0, server_default="0")


class ReservaEspacio(Base):
    __tablename__ = "reservas_espacio"
    __table_args__ = (
        Index("ix_reservas_espacio_slot", "espacio_id", "estado", "desde", "hasta"),
        Index("ix_reservas_espacio_unidad_espacio_desde", "unidad_id", "espacio_id", "desde"),
        Index("ix_reservas_espacio_edificio_hasta", "edificio_id", "hasta"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    espacio_id: Mapped[int] = mapped_column(ForeignKey("espacios_comunes.id"))
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"))
    desde: Mapped[datetime] = mapped_column(DateTime)
    hasta: Mapped[datetime] = mapped_column(DateTime)
    estado: Mapped[str] = mapped_column(String(20), default="confirmada")
    asistentes: Mapped[int] = mapped_column(Integer, default=0)  # personas previstas; se compara con el aforo
    cargo_id: Mapped[int | None] = mapped_column(ForeignKey("cargos.id"), unique=True)
    garantia_estado: Mapped[str] = mapped_column(String(20), default="", server_default="")
    penalizacion: Mapped[float] = mapped_column(Numeric(12, 2), default=0, server_default="0")


class Cargo(Base):
    """Cargo de gasto común (o multa/reserva) por unidad y periodo."""
    __tablename__ = "cargos"
    __table_args__ = (
        Index("ix_cargos_edificio_saldo_venc", "edificio_id", "saldo", "vencimiento"),
        Index("ix_cargos_edificio_periodo", "edificio_id", "periodo"),
        Index("ix_cargos_unidad_saldo_periodo", "unidad_id", "saldo", "periodo"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"), index=True)
    periodo: Mapped[str] = mapped_column(String(7))  # YYYY-MM
    concepto: Mapped[str] = mapped_column(String(80))
    categoria: Mapped[str] = mapped_column(String(20), default="")  # cuota_base | agua | fondo_reserva | ...
    monto: Mapped[float] = mapped_column(Numeric(14, 2))
    saldo: Mapped[float] = mapped_column(Numeric(14, 2))
    vencimiento: Mapped[date | None] = mapped_column(Date)


class LecturaMedidor(Base):
    __tablename__ = "lecturas_medidor"
    __table_args__ = (UniqueConstraint("unidad_id", "periodo", "servicio"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"))
    periodo: Mapped[str] = mapped_column(String(7))
    servicio: Mapped[str] = mapped_column(String(20))  # agua | gas | calefaccion
    consumo: Mapped[float] = mapped_column(Numeric(14, 3))


class Pago(Base):
    __tablename__ = "pagos"
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int | None] = mapped_column(ForeignKey("unidades.id"))
    monto: Mapped[float] = mapped_column(Numeric(14, 2))
    fecha: Mapped[date] = mapped_column(Date)
    referencia: Mapped[str] = mapped_column(String(200), default="")
    ref_banco: Mapped[str] = mapped_column(String(80), default="")  # id de transacción -> idempotencia
    conciliado: Mapped[bool] = mapped_column(Boolean, default=False)
    excedente: Mapped[float] = mapped_column(Numeric(14, 2), default=0, server_default="0")
    revertido: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    duplicado_de_id: Mapped[int | None] = mapped_column(ForeignKey("pagos.id"))
    __table_args__ = (
        UniqueConstraint("edificio_id", "ref_banco"),
        Index("ix_pagos_edificio_unidad_id", "edificio_id", "unidad_id", "id"),
        Index("ix_pagos_edificio_fecha", "edificio_id", "fecha"),
    )


class AplicacionPago(Base):
    """Trazabilidad de abonos: permite revertir exactamente los cargos afectados."""
    __tablename__ = "aplicaciones_pago"
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    pago_id: Mapped[int] = mapped_column(ForeignKey("pagos.id"), index=True)
    cargo_id: Mapped[int] = mapped_column(ForeignKey("cargos.id"), index=True)
    monto: Mapped[float] = mapped_column(Numeric(14, 2))


class Evento(Base):
    """Bitácora de eventos (auditoría + bus)."""
    __tablename__ = "eventos"
    __table_args__ = (
        Index("ix_eventos_edificio_id_pk", "edificio_id", "id"),
        Index("ix_eventos_edificio_tipo_id", "edificio_id", "tipo", "id"),
        Index("ix_eventos_creado", "creado"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(String(40), index=True)
    tipo: Mapped[str] = mapped_column(String(60), index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    creado: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AccesoLog(Base):
    __tablename__ = "accesos_log"
    __table_args__ = (
        Index("ix_accesos_log_antirrebote", "edificio_id", "punto", "token", "creado"),
        Index("ix_accesos_log_edificio_id_pk", "edificio_id", "id"),
        Index("ix_accesos_log_creado", "creado"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(String(40), index=True)
    token: Mapped[str] = mapped_column(String(80))  # valor canónico de la credencial
    punto: Mapped[str] = mapped_column(String(40))
    fuente: Mapped[str] = mapped_column(String(12), default="")  # sticker | patente | qr | tag | ""
    permitido: Mapped[bool] = mapped_column(Boolean)
    motivo: Mapped[str] = mapped_column(String(160), default="")
    creado: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LecturaPendiente(Base):
    """Lectura de sticker o de patente esperando su par (modo sticker_y_patente). Expira con la ventana."""
    __tablename__ = "lecturas_pendientes"
    __table_args__ = (
        Index("ix_lecturas_pendientes_edificio_creado", "edificio_id", "creado"),
        Index("ix_lecturas_pendientes_creado", "creado"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(String(40), index=True)
    punto: Mapped[str] = mapped_column(String(40))
    fuente: Mapped[str] = mapped_column(String(12))  # sticker | patente
    valor: Mapped[str] = mapped_column(String(80))
    vehiculo_id: Mapped[int | None] = mapped_column(ForeignKey("vehiculos.id"))
    creado: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Vehiculo(Base):
    """Patente registrada: habilita acceso por lector de patentes (LPR) y/o sticker RFID asociado."""
    __tablename__ = "vehiculos"
    __table_args__ = (UniqueConstraint("edificio_id", "patente"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"), index=True)
    patente: Mapped[str] = mapped_column(String(10))  # normalizada: mayúsculas sin guiones/espacios
    descripcion: Mapped[str] = mapped_column(String(80), default="")  # "Mazda 3 gris"
    tag_id: Mapped[int | None] = mapped_column(ForeignKey("tags.id"))  # sticker opcional
    activo: Mapped[bool] = mapped_column(Boolean, default=True)
    adentro: Mapped[bool] = mapped_column(Boolean, default=False)  # anti-passback: última pasada fue entrada


class IntentoLogin(Base):
    """Intentos de inicio de sesión: base del bloqueo temporal por fuerza bruta."""
    __tablename__ = "intentos_login"
    __table_args__ = (
        Index("ix_intentos_login_clave_exitoso_creado", "clave", "exitoso", "creado"),
        Index("ix_intentos_login_ip_exitoso_creado", "ip", "exitoso", "creado"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    clave: Mapped[str] = mapped_column(String(220), index=True)  # "edificio|correo" en minúsculas
    ip: Mapped[str] = mapped_column(String(64), default="", index=True)
    exitoso: Mapped[bool] = mapped_column(Boolean, default=False)
    creado: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class ConversacionWA(Base):
    """Conversación de WhatsApp a medias (p. ej. reservando una visita). Expira sola."""
    __tablename__ = "conversaciones_wa"
    id: Mapped[int] = mapped_column(primary_key=True)
    telefono: Mapped[str] = mapped_column(String(20), unique=True)
    estado: Mapped[str] = mapped_column(String(20))  # pidiendo | confirmando
    datos: Mapped[dict] = mapped_column(JSON, default=dict)
    actualizado: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MensajeWA(Base):
    """Id de cada mensaje ya procesado: Evolution API reintenta webhooks y no debe reservar dos veces."""
    __tablename__ = "mensajes_wa"
    id: Mapped[int] = mapped_column(primary_key=True)
    msg_id: Mapped[str] = mapped_column(String(120), unique=True)
    creado: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class Comunicado(Base):
    """Aviso oficial de la comunidad: muro digital que ven todos los residentes del edificio."""
    __tablename__ = "comunicados"
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    titulo: Mapped[str] = mapped_column(String(160))
    cuerpo: Mapped[str] = mapped_column(String(4000))
    categoria: Mapped[str] = mapped_column(String(20), default="aviso")  # aviso | mantencion | asamblea | urgente
    fijado: Mapped[bool] = mapped_column(Boolean, default=False)
    publicado_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    vigente_hasta: Mapped[datetime | None] = mapped_column(DateTime)
    autor_id: Mapped[int | None] = mapped_column(ForeignKey("residentes.id"))


class Encomienda(Base):
    """Paquete recibido en conserjería, asignado a una unidad hasta que el residente lo retira."""
    __tablename__ = "encomiendas"
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"), index=True)
    transportista: Mapped[str] = mapped_column(String(60), default="")  # Chilexpress, Mercado Libre, Correos…
    remitente: Mapped[str] = mapped_column(String(120), default="")
    descripcion: Mapped[str] = mapped_column(String(200), default="")
    estado: Mapped[str] = mapped_column(String(12), default="pendiente", index=True)  # pendiente | entregada
    recibida_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    recibida_por_id: Mapped[int | None] = mapped_column(ForeignKey("residentes.id"))
    entregada_at: Mapped[datetime | None] = mapped_column(DateTime)
    entregada_por_id: Mapped[int | None] = mapped_column(ForeignKey("residentes.id"))
    retirada_por: Mapped[str] = mapped_column(String(120), default="")  # nombre de quien firma el retiro


class AvisoPago(Base):
    """Aviso de transferencia del residente: el administrador lo concilia contra la cartola."""
    __tablename__ = "avisos_pago"
    __table_args__ = (UniqueConstraint("edificio_id", "banco", "nro_operacion"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    edificio_id: Mapped[str] = mapped_column(ForeignKey("edificios.id"), index=True)
    unidad_id: Mapped[int] = mapped_column(ForeignKey("unidades.id"), index=True)
    residente_id: Mapped[int | None] = mapped_column(ForeignKey("residentes.id"))
    monto: Mapped[float] = mapped_column(Numeric(14, 2))
    banco: Mapped[str] = mapped_column(String(60))
    nro_operacion: Mapped[str] = mapped_column(String(40))
    fecha_transferencia: Mapped[date] = mapped_column(Date)
    estado: Mapped[str] = mapped_column(String(12), default="pendiente", index=True)  # pendiente | aprobado | rechazado
    creado: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resuelto_at: Mapped[datetime | None] = mapped_column(DateTime)
    motivo: Mapped[str] = mapped_column(String(200), default="")


from . import operations_models  # noqa: E402,F401 — registra los dominios en Alembic
from . import commercial_models  # noqa: E402,F401
