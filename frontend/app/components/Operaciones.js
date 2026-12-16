"use client";
import { useEffect, useRef, useState } from "react";
import { clp } from "../../lib/api";
import { mensajeError } from "../../lib/validar";
import { Estado, fh, hoyISO } from "./ui";
import Dispositivos from "./Dispositivos";
import {
  SeccionAdjuntosIncidencia,
  SeccionAjustarCargo,
  SeccionAsistenciaYPadron,
  SeccionCalendario,
  SeccionCotizaciones,
  SeccionForenseYEventos,
  SeccionMemoriaYAuditoriaIA,
  SeccionReglamentos,
} from "./OperacionesAvanzado";

const TITULOS = { resumen: "Resumen", incidencias: "Incidencias", proveedores: "Proveedores y mantenimiento", contabilidad: "Contabilidad", personal: "Personal y comunidad", ia: "Asistente IA", asambleas: "Asambleas", reglamentos: "Reglamentos", calendario: "Calendario", documentos: "Documentos", encuestas: "Encuestas", notificaciones: "Notificaciones", automatizaciones: "Automatizaciones", dispositivos: "Dispositivos", soporte: "Soporte", suscripcion: "Mi suscripción" };
const CAMINOS = { resumen: "/dashboard", incidencias: "/incidencias", proveedores: "/proveedores", contabilidad: "/contabilidad/balance", personal: "/personal", ia: "/ia/analisis", asambleas: "/asambleas", reglamentos: "/reglamentos", calendario: "/calendario", documentos: "/documentos", encuestas: "/encuestas", notificaciones: "/notificaciones", automatizaciones: "/automatizaciones", dispositivos: "/dispositivos", soporte: "/soporte", suscripcion: "/suscripcion" };
const RESUMEN_ETQ = { unidades: "Unidades", residentes: "Residentes activos", ocupacion_pct: "Ocupación (%)", ingresos_mes: "Ingresos del mes", deuda: "Deuda total", saldo_favor: "Anticipos disponibles", deuda_vencida: "Deuda vencida", incidencias_abiertas: "Incidencias abiertas", incidencias_criticas: "Incidencias críticas", ordenes_pendientes: "Órdenes por aprobar", encomiendas_pendientes: "Paquetes por retirar" };
const datosForm = (e) => Object.fromEntries(new FormData(e.currentTarget));

export default function Operaciones({ api, esAdmin, unidades = [], onChange }) {
  const [tab, setTab] = useState(esAdmin ? "resumen" : "incidencias");
  const [datos, setDatos] = useState(null);
  const [detalle, setDetalle] = useState(null);
  const [personas, setPersonas] = useState([]);
  const [proveedores, setProveedores] = useState([]);
  const [provKpis, setProvKpis] = useState([]);
  const [planes, setPlanes] = useState([]);
  const [pagos, setPagos] = useState([]);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const [fuentes, setFuentes] = useState([]);
  const [respuesta, setRespuesta] = useState(null);
  const [reversa, setReversa] = useState(null);
  const [conciliarPago, setConciliarPago] = useState(null);
  const [conciliarUnidad, setConciliarUnidad] = useState("");
  const [unidadesEst, setUnidadesEst] = useState(unidades);
  const [contabExtra, setContabExtra] = useState({ movimientos: [], presupuestos: [], convenios: [], unidades: [] });
  const [filtroEstadoContab, setFiltroEstadoContab] = useState("todos");
  const [compromisos, setCompromisos] = useState([]);
  const [registrosComunidad, setRegistrosComunidad] = useState([]);
  const [anomalias, setAnomalias] = useState(null);
  const [auditoria, setAuditoria] = useState(null);
  const [entregasResumen, setEntregasResumen] = useState(null);
  const [entregasLista, setEntregasLista] = useState([]);
  const apiRef = useRef(api); apiRef.current = api;
  const secuencia = useRef(0);
  const detalleSeq = useRef(0);
  const request = (m, p, b) => apiRef.current.operar(m, p, b);
  useEffect(() => { if (unidades.length) setUnidadesEst(unidades); }, [unidades]);
  const cargar = async (seccion = tab) => {
    const ticket = ++secuencia.current;
    try {
      const result = await request("GET", CAMINOS[seccion]);
      if (ticket !== secuencia.current) return;
      setDatos(result);
      if (seccion === "contabilidad" && esAdmin) {
        const [movs, pres, convs, est] = await Promise.all([
          request("GET", "/contabilidad/movimientos"),
          request("GET", "/contabilidad/presupuestos"),
          request("GET", "/convenios-pago"),
          request("GET", "/estructura"),
        ]);
        if (ticket === secuencia.current) {
          setContabExtra({ movimientos: movs || [], presupuestos: pres || [], convenios: convs || [], unidades: est?.unidades || [] });
          if (est?.unidades?.length) setUnidadesEst(est.unidades);
        }
      } else if (seccion === "personal" && esAdmin) {
        const regs = await request("GET", "/registros-comunidad");
        if (ticket === secuencia.current) setRegistrosComunidad(regs || []);
      } else if (seccion === "proveedores" && esAdmin) {
        const kpis = await request("GET", "/proveedores/kpis");
        if (ticket === secuencia.current) setProvKpis(kpis || []);
      } else if (seccion === "automatizaciones" && esAdmin) {
        const [resEnt, listaEnt] = await Promise.all([
          request("GET", "/notificaciones/entregas/resumen"),
          request("GET", "/notificaciones/entregas"),
        ]);
        if (ticket === secuencia.current) {
          setEntregasResumen(resEnt || null);
          setEntregasLista(listaEnt || []);
        }
      }
    } catch (e) { if (ticket === secuencia.current) setMsg({ ok: false, t: mensajeError(e) }); }
  };
  useEffect(() => { setDatos(null); setDetalle(null); setCompromisos([]); setRespuesta(null); setReversa(null); setConciliarPago(null); setMsg(null); cargar(tab); return () => { secuencia.current++; detalleSeq.current++; }; }, [tab]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!esAdmin) return;
    Promise.all([request("GET", "/residentes"), request("GET", "/proveedores"), request("GET", "/mantenimientos")])
      .then(([r, p, m]) => { setPersonas(r); setProveedores(p); setPlanes(m); }).catch((e) => setMsg({ ok: false, t: mensajeError(e) }));
  }, [esAdmin]); // eslint-disable-line react-hooks/exhaustive-deps

  const accion = async (fn, texto = "Cambios guardados.") => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try { const r = await fn(); setMsg({ ok: true, t: texto }); await cargar(); return r; }
    catch (e) { setMsg({ ok: false, t: mensajeError(e) }); return null; }
    finally { setBusy(false); }
  };
  const cargarDetalle = async (id, tabActual = tab) => {
    const dTicket = ++detalleSeq.current;
    const det = await request("GET", `${CAMINOS[tabActual]}/${id}`);
    if (dTicket !== detalleSeq.current) return;
    setDetalle(det);
    if (tabActual === "asambleas") {
      const comp = (await request("GET", `/asambleas/${id}/compromisos`)) || [];
      if (dTicket === detalleSeq.current) setCompromisos(comp);
    }
  };
  const abrir = async (id, conservarMensaje = false) => {
    if (busy) return;
    setBusy(true); if (!conservarMensaje) setMsg(null);
    try { await cargarDetalle(id, tab); }
    catch (e) { setMsg({ ok: false, t: mensajeError(e) }); }
    finally { setBusy(false); }
  };
  const enviar = (ruta, transformar = (d) => d, despues) => async (e) => {
    e.preventDefault(); const f = e.currentTarget; const body = transformar(datosForm(e));
    const result = await accion(async () => {
      const res = await request("POST", ruta, body);
      if (despues) await despues(res);
      return res;
    });
    if (result) f.reset();
  };
  const personal = personas.filter((r) => r.activo && ["admin", "conserje"].includes(r.rol));
  const opcionesPersonal = personal.map((r) => <option key={r.id} value={r.id}>{r.nombre}</option>);

  return <section className="gestion-comunidad" aria-label="Gestión comunitaria">
    <header className="vista-cab"><h2>Gestión comunitaria</h2><p>Seguimiento, acuerdos y documentos de su comunidad.</p></header>
    <nav className="gestion-tabs" aria-label="Módulos de comunidad">
      {Object.entries(TITULOS).filter(([k]) => esAdmin || !["resumen", "proveedores", "contabilidad", "personal", "ia", "automatizaciones", "dispositivos", "soporte", "suscripcion"].includes(k)).map(([k, v]) =>
        <button key={k} type="button" className={`tab ${tab === k ? "on" : ""}`} aria-current={tab === k ? "page" : undefined} onClick={() => {
          if (k !== tab) { secuencia.current++; detalleSeq.current++; setDatos(null); setDetalle(null); setRespuesta(null); setTab(k); }
        }}>{v}{k === "dispositivos" && <span className="pill-prox" aria-hidden="true">Próx.</span>}</button>)}
    </nav>
    <Estado msg={msg} />
    {!datos && !msg && <p role="status">Cargando…</p>}
    {!datos && msg && !msg.ok && <p><button type="button" className="btn sec" disabled={busy} onClick={() => { setMsg(null); cargar(tab); }}>Reintentar</button></p>}
    {tab === "dispositivos" && esAdmin && datos && <Dispositivos api={api} lista={datos} recargar={() => cargar()} />}

    {tab === "suscripcion" && esAdmin && datos && <section className="gestion-card"><h3>Contrato de la comunidad</h3>
      {datos.contrato ? <p>{datos.plan.nombre} · {datos.contrato.estado} · Vigencia: {datos.contrato.vigente_hasta} · {clp(datos.plan.precio_mensual)} / mes</p> : <p>Su comunidad todavía no tiene un contrato comercial asignado.</p>}
      <ul>{Object.entries(datos.uso).map(([k, v]) => <li key={k}>{k}: {v}{datos.plan && ` de ${datos.plan["max_" + k]}`}</li>)}</ul>
      <p>Para solicitar cambios o renovar su contrato, contacte con soporte.</p></section>}

    {tab === "soporte" && esAdmin && <>
      <section className="gestion-card"><h3>Contactar con soporte</h3><form className="gestion-form" onSubmit={enviar("/soporte")}>
        <label>Asunto de soporte<input name="titulo" minLength={3} maxLength={160} required /></label><label>Descripción de la solicitud<textarea name="texto" minLength={3} maxLength={6000} required /></label>
        <button className="btn" disabled={busy}>Enviar solicitud</button></form></section>
      {datos?.length === 0 && <p className="vacio">No hay solicitudes de soporte.</p>}
      <ul className="items">{datos?.map((t) => <li key={t.id}><button className="mini" disabled={busy} onClick={() => abrir(t.id)}>{t.titulo}</button> · {t.estado}</li>)}</ul>
      {detalle && <section className="gestion-card"><h3>{detalle.titulo}</h3><ul className="items">{detalle.mensajes.map((m) => <li key={m.id}>{m.texto} <small>{fh(m.creado)}</small></li>)}</ul>
        <form className="gestion-form" onSubmit={enviar(`/soporte/${detalle.id}/mensajes`, undefined, () => cargarDetalle(detalle.id, "soporte"))}>
          <label>Mensaje a soporte<textarea name="texto" minLength={3} maxLength={6000} required /></label>
          <label>Estado de la solicitud<select name="estado"><option value="abierto">Abierta</option><option value="resuelto">Resuelta</option></select></label>
          <button className="btn" disabled={busy}>Actualizar solicitud</button></form></section>}
    </>}

    {tab === "resumen" && esAdmin && datos && <>
      <div className="gestion-indicadores">{Object.entries(datos).filter(([k]) => RESUMEN_ETQ[k]).map(([k, v]) => <article key={k}><span>{RESUMEN_ETQ[k]}</span><strong>{["ingresos_mes", "deuda", "saldo_favor", "deuda_vencida"].includes(k) ? clp(v) : v}</strong></article>)}</div>
      <section className="gestion-card"><h3>Registrar unidad</h3><form className="fila-form" onSubmit={enviar("/unidades", (d) => ({ ...d, coeficiente: Number(d.coeficiente), estacionamientos: Number(d.estacionamientos) }), () => onChange?.())}>
        <label>Número de unidad<input name="numero" required maxLength={20} /></label>
        <label>Coeficiente (0 a 1)<input name="coeficiente" type="number" step="0.000001" min="0.000001" max="1" required /></label>
        <label>Código de cobro<input name="codigo_cobro" maxLength={30} required /></label>
        <label>Estacionamientos<input name="estacionamientos" type="number" min="0" defaultValue="0" required /></label>
        <button className="btn" disabled={busy}>Registrar unidad</button>
      </form></section>
      <section className="gestion-card"><h3>Pagos y movimientos</h3>
        <button type="button" className="btn sec" disabled={busy} onClick={() => accion(async () => {
          const [listaPagos, est] = await Promise.all([
            request("GET", "/pagos"),
            unidadesEst.length ? Promise.resolve(null) : request("GET", "/estructura"),
          ]);
          setPagos(listaPagos);
          if (est?.unidades?.length) setUnidadesEst(est.unidades);
        }, "Pagos actualizados.")}>Consultar pagos</button>{" "}
        <button type="button" className="btn sec" disabled={busy} onClick={() => accion(() => api.descargar("/finanzas/exportar.csv", "movimientos.csv"), "Archivo descargado.")}>Exportar movimientos CSV</button>
        {pagos.length > 0 && <ul className="items">{pagos.map((p) => <li key={p.id}>{clp(p.monto)} · {p.fecha} · {p.referencia || p.ref_banco} · {p.revertido ? "Revertido" : p.conciliado ? "Registrado" : "Sin conciliar"}
          <button type="button" className="mini" disabled={busy} onClick={() => accion(() => api.descargar(`/pagos/${p.id}/comprobante.pdf`, `comprobante-${p.id}.pdf`), "Comprobante descargado.")}>Comprobante PDF</button>
          {!p.revertido && !p.conciliado && p.unidad_id == null && <button type="button" className="mini" disabled={busy} onClick={() => { setConciliarPago(p); setConciliarUnidad(""); setReversa(null); }}>Conciliar manualmente</button>}
          {!p.revertido && p.conciliado && <button type="button" className="mini" disabled={busy} onClick={() => { setReversa(p); setConciliarPago(null); }}>Revertir pago {p.id}</button>}</li>)}</ul>}
        {conciliarPago && <form className="confirmar" onKeyDown={(e) => { if (e.key === "Escape") setConciliarPago(null); }} onSubmit={async (e) => {
          e.preventDefault();
          if (!conciliarUnidad) return;
          const r = await accion(async () => {
            const res = await request("POST", `/pagos/${conciliarPago.id}/conciliar`, { unidad_id: Number(conciliarUnidad) });
            setPagos(await request("GET", "/pagos"));
            await onChange?.();
            return res;
          }, "Pago conciliado manualmente.");
          if (r) { setConciliarPago(null); setConciliarUnidad(""); }
        }}><p>Asignar abono de {clp(conciliarPago.monto)} ({conciliarPago.referencia || conciliarPago.ref_banco}) a un departamento:</p>
          <label>Departamento destino<select value={conciliarUnidad} onChange={(e) => setConciliarUnidad(e.target.value)} required>
            <option value="">Elegir unidad</option>
            {unidadesEst.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}
          </select></label>
          <button className="btn" disabled={busy || !conciliarUnidad}>Confirmar conciliación</button>
          <button type="button" className="btn sec" onClick={() => setConciliarPago(null)}>Cancelar</button></form>}
        {reversa && <form className="confirmar" onKeyDown={(e) => { if (e.key === "Escape") setReversa(null); }} onSubmit={async (e) => {
          e.preventDefault(); const d = datosForm(e);
          const r = await accion(async () => {
            const res = await request("POST", `/pagos/${reversa.id}/revertir`, d);
            setPagos(await request("GET", "/pagos"));
            await onChange?.();
            return res;
          });
          if (r) setReversa(null);
        }}><p>La reversa de {clp(reversa.monto)} restablecerá los cargos asociados y quedará auditada.</p>
          <label>Motivo de reversa<input name="motivo" minLength={10} maxLength={500} required /></label>
          <button className="btn peligro" disabled={busy}>Confirmar reversa</button><button type="button" className="btn sec" onClick={() => setReversa(null)}>Cancelar</button></form>}
      </section>
      <section className="gestion-card"><h3>Seguridad y auditoría</h3>
        <div className="fila-form">
          <button type="button" className="btn sec" disabled={busy} onClick={() => accion(async () => { setAnomalias(await request("GET", "/accesos/anomalias")); }, "Anomalías revisadas.")}>Revisar anomalías de acceso</button>
          <button type="button" className="btn sec" disabled={busy} onClick={() => accion(async () => { setAuditoria(await request("GET", "/auditoria")); }, "Auditoría cargada.")}>Ver auditoría reciente</button>
        </div>
        {anomalias && <div style={{ marginTop: 8 }}>
          {anomalias.intentos_anomalos.length === 0 && anomalias.credenciales_duplicadas.length === 0
            ? <p className="nota">Sin anomalías detectadas.</p>
            : <>
              {anomalias.intentos_anomalos.length > 0 && <ul className="items">{anomalias.intentos_anomalos.map((x, idx) => <li key={idx}>Rechazos reiterados: <code>{x.token}</code> en {x.punto} ({x.rechazos} veces)</li>)}</ul>}
              {anomalias.credenciales_duplicadas.length > 0 && <ul className="items">{anomalias.credenciales_duplicadas.map((x, idx) => <li key={idx}>Credencial duplicada ({x.tipo}): <code>{x.valor}</code> × {x.cantidad}</li>)}</ul>}
            </>}
        </div>}
        {auditoria && <ul className="items" style={{ marginTop: 8 }}>
          {auditoria.slice(0, 20).map((e) => <li key={e.id}><b>{e.tipo}</b> · <small>{fh(e.creado)}</small></li>)}
        </ul>}
      </section>
      <SeccionForenseYEventos request={request} accion={accion} busy={busy} />
    </>}

    {tab === "incidencias" && <>
      <section className="gestion-card"><h3>Reportar una incidencia</h3>
        <form className="gestion-form" onSubmit={enviar("/incidencias")}>
          <label>Título de incidencia<input name="titulo" minLength={3} maxLength={160} required /></label>
          <label>Descripción<textarea name="descripcion" minLength={3} maxLength={6000} required /></label>
          <label>Prioridad<select name="prioridad" defaultValue="normal"><option value="baja">Baja</option><option value="normal">Normal</option><option value="alta">Alta</option><option value="critica">Crítica</option></select></label>
          <button className="btn" disabled={busy}>Enviar incidencia</button>
        </form></section>
      {datos?.length === 0 && <p className="vacio">No hay incidencias registradas.</p>}
      <ul className="items">{datos?.map((i) => <li key={i.id}><button className="mini" disabled={busy} onClick={() => abrir(i.id)}>{i.titulo}</button><span className="etq">{i.estado.replaceAll("_", " ")}</span> · {i.prioridad}{i.vencimiento && ` · vence ${i.vencimiento}`}</li>)}</ul>
      {detalle && <section className="gestion-card" aria-label="Detalle de incidencia"><h3>{detalle.titulo}</h3><p>{detalle.descripcion}</p>
        {esAdmin && detalle.estado !== "cerrada" && <form className="fila-form" key={`${detalle.id}-${detalle.version}`} onSubmit={async (e) => {
          e.preventDefault(); const d = datosForm(e);
          const r = await accion(async () => {
            const res = await request("PATCH", `/incidencias/${detalle.id}`, { version: detalle.version, estado: d.estado,
              responsable_id: d.responsable_id ? Number(d.responsable_id) : null, vencimiento: d.vencimiento || null });
            await cargarDetalle(detalle.id, "incidencias");
            return res;
          });
          if (!r) return;
        }}><label htmlFor="incidencia-estado">Estado</label><select id="incidencia-estado" name="estado" defaultValue={detalle.estado}>{["abierta", "asignada", "en_progreso", "resuelta", "cerrada"].map((s) => <option key={s} value={s}>{s.replaceAll("_", " ")}</option>)}</select>
          <label>Responsable<select name="responsable_id" defaultValue={detalle.responsable_id || ""}><option value="">Sin asignar</option>{opcionesPersonal}</select></label>
          <label>Vencimiento<input type="date" name="vencimiento" defaultValue={detalle.vencimiento || ""} /></label>
          <button className="btn" disabled={busy}>Guardar seguimiento</button></form>}
        <h4>Comentarios</h4><ul className="items">{detalle.comentarios.map((c) => <li key={c.id}>{c.texto} <small>{fh(c.creado)}</small></li>)}</ul>
        {detalle.estado !== "cerrada" && <form className="fila-form" onSubmit={enviar(`/incidencias/${detalle.id}/comentarios`, undefined, () => cargarDetalle(detalle.id, "incidencias"))}>
          <label>Comentario<textarea name="texto" maxLength={4000} required /></label><button className="btn" disabled={busy}>Agregar comentario</button></form>}
        {esAdmin && !detalle.orden && !["cerrada", "resuelta"].includes(detalle.estado) && <>
          <h4>Orden de trabajo</h4><form className="gestion-form" onSubmit={enviar(`/incidencias/${detalle.id}/orden`, (d) => ({ ...d, proveedor_id: Number(d.proveedor_id) }), () => cargarDetalle(detalle.id, "incidencias"))}>
            <label>Proveedor<select name="proveedor_id" required><option value="">Elegir proveedor</option>{proveedores.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select></label>
            <label>Trabajo a realizar<textarea name="detalle" minLength={3} maxLength={4000} required /></label>
            <label>Presupuesto (CLP)<input name="presupuesto" type="number" min="0" step="0.01" required /></label><button className="btn" disabled={busy}>Crear orden de trabajo</button>
          </form></>}
        {detalle.orden && <><h4>Orden #{detalle.orden.id} · {detalle.orden.estado}</h4><p>{detalle.orden.detalle} · {clp(detalle.orden.presupuesto)}</p>
          {esAdmin && !["terminada", "rechazada"].includes(detalle.orden.estado) && <form className="fila-form" onSubmit={enviar(`/ordenes-trabajo/${detalle.orden.id}/estado`, (d) => ({ estado: d.estado, evaluacion: d.evaluacion ? Number(d.evaluacion) : null }), () => cargarDetalle(detalle.id, "incidencias"))}>
            <label>Acción sobre el trabajo<select name="estado">{({ pendiente: ["aprobada", "rechazada"], aprobada: ["en_progreso", "rechazada"], en_progreso: ["terminada"] }[detalle.orden.estado] || []).map((s) => <option key={s} value={s}>{s.replaceAll("_", " ")}</option>)}</select></label>
            {detalle.orden.estado === "en_progreso" && <label>Evaluación (1 a 5)<input name="evaluacion" type="number" min="1" max="5" /></label>}
            <button className="btn" disabled={busy}>Confirmar cambio de orden</button></form>}</>}
        <details><summary>Historial de cambios</summary><ul>{detalle.historial.map((h, i) => <li key={i}>{h.tipo} · {fh(h.creado)}</li>)}</ul></details>
        <SeccionAdjuntosIncidencia api={api} request={request} accion={accion} incidenciaId={detalle.id} busy={busy} />
      </section>}
    </>}

    {tab === "proveedores" && esAdmin && <>
      <section className="gestion-card"><h3>Registrar proveedor</h3><form className="gestion-form" onSubmit={enviar("/proveedores", (d) => ({ ...d, contrato_hasta: d.contrato_hasta || null }), async () => setProveedores(await request("GET", "/proveedores")))}>
        <label>Nombre del proveedor<input name="nombre" minLength={2} maxLength={120} required /></label>
        <label>RUT del proveedor<input name="rut" maxLength={15} required /></label>
        <label>Contacto<input name="contacto" maxLength={160} /></label><label>Servicios<input name="servicio" maxLength={160} /></label>
        <label>Fin de contrato<input type="date" name="contrato_hasta" /></label><button className="btn" disabled={busy}>Registrar proveedor</button>
      </form></section>
      {datos?.length === 0 ? <p className="vacio">No hay proveedores registrados.</p> :
        <ul className="items">{datos?.map((p) => {
          const kpi = provKpis.find((k) => k.proveedor_id === p.id);
          return <li key={p.id}><b>{p.nombre}</b> · {p.rut} · {p.servicio}
            <p>{p.contacto}{p.contrato_hasta && ` · Contrato hasta ${p.contrato_hasta}`}</p>
            {kpi && <small>{kpi.ordenes_terminadas}/{kpi.ordenes_totales} órdenes terminadas · Gasto acumulado: {clp(kpi.gasto_acumulado)}{kpi.evaluacion_promedio != null ? ` · Eval: ${kpi.evaluacion_promedio}/5` : ""}</small>}
          </li>;
        })}</ul>}
      <section className="gestion-card"><h3>Mantenimiento preventivo</h3><form className="gestion-form" onSubmit={enviar("/mantenimientos", (d) => ({ ...d, responsable_id: Number(d.responsable_id), intervalo_dias: Number(d.intervalo_dias) }), async () => setPlanes(await request("GET", "/mantenimientos")))}>
        <label>Tarea de mantenimiento<input name="titulo" minLength={3} maxLength={160} required /></label>
        <label>Responsable del mantenimiento<select name="responsable_id" required><option value="">Elegir</option>{opcionesPersonal}</select></label>
        <label>Intervalo en días<input name="intervalo_dias" type="number" min="1" max="3650" defaultValue="30" required /></label>
        <label>Próxima revisión<input name="proxima_fecha" type="date" required /></label><button className="btn" disabled={busy}>Programar mantenimiento</button>
      </form>{planes.length === 0 ? <p className="vacio">No hay planes de mantenimiento programados.</p> : <ul className="items">{planes.map((p) => <li key={p.id}>{p.titulo} · {p.proxima_fecha} · {p.activo ? "Activo" : "Pausado"}
        <button type="button" className="mini" disabled={busy} onClick={() => accion(async () => { await request("PATCH", `/mantenimientos/${p.id}`, { activo: !p.activo }); setPlanes(await request("GET", "/mantenimientos")); })}>{p.activo ? "Pausar" : "Activar"}</button></li>)}</ul>}</section>
      <SeccionCotizaciones request={request} accion={accion} proveedores={proveedores} busy={busy} />
    </>}

    {tab === "asambleas" && <>
      <p className="nota">Consultas comunitarias con registro de participación. La validez jurídica de las votaciones requiere revisión profesional.</p>
      {esAdmin && api.descargar && <p><button type="button" className="btn sec" disabled={busy} onClick={() => accion(() => api.descargar("/asambleas/informe-comite.pdf", "informe-comite.pdf"), "Informe para comité descargado.")}>Descargar informe para comité PDF</button></p>}
      {esAdmin && <section className="gestion-card"><h3>Preparar asamblea</h3><form className="gestion-form" onSubmit={enviar("/asambleas", (d) => ({ titulo: d.titulo, agenda: d.agenda, fecha: d.fecha, opciones: d.opciones.split("\n").map((s) => s.trim()).filter(Boolean) }))}>
        <label>Título de asamblea<input name="titulo" minLength={3} maxLength={160} required /></label>
        <label>Agenda<textarea name="agenda" minLength={3} maxLength={10000} required /></label>
        <label>Fecha de asamblea<input name="fecha" type="datetime-local" required /></label>
        <label>Opciones de votación (una por línea)<textarea name="opciones" defaultValue={"A favor\nEn contra\nAbstención"} required /></label>
        <button className="btn" disabled={busy}>Crear borrador de asamblea</button></form></section>}
      {datos?.length === 0 && <p className="vacio">No hay asambleas disponibles.</p>}
      <ul className="items">{datos?.map((a) => <li key={a.id}><button className="mini" disabled={busy} onClick={() => abrir(a.id)}>{a.titulo}</button> · {fh(a.fecha)} · {a.estado}</li>)}</ul>
      {detalle && <section className="gestion-card"><h3>{detalle.titulo}</h3><p>{detalle.agenda}</p><p>{detalle.participantes} representantes · {detalle.asistentes} asistentes</p>
        {esAdmin && detalle.estado === "borrador" && <><form className="fila-form" onSubmit={enviar(`/asambleas/${detalle.id}/participantes`, (d) => ({ residente_id: Number(d.residente_id) }), () => cargarDetalle(detalle.id, "asambleas"))}>
          <label>Representante autorizado<select name="residente_id" required><option value="">Elegir representante</option>{personas.filter((r) => r.activo && r.rol !== "conserje").map((r) => <option key={r.id} value={r.id}>{r.nombre} · {r.unidad}</option>)}</select></label>
          <button className="btn" disabled={busy}>Agregar al padrón</button></form>
          <button className="btn" disabled={busy || !detalle.participantes} onClick={() => accion(async () => { await request("POST", `/asambleas/${detalle.id}/abrir`); await cargarDetalle(detalle.id, "asambleas"); }, "Votación abierta. El padrón quedó fijado.")}>Abrir votación y fijar padrón</button></>}
        {detalle.estado === "abierta" && detalle.en_padron && !detalle.presente && <button className="btn" disabled={busy} onClick={() => accion(async () => { await request("POST", `/asambleas/${detalle.id}/asistencia`); await cargarDetalle(detalle.id, "asambleas"); })}>Confirmar mi asistencia</button>}
        {detalle.puede_votar && <form className="gestion-form" onSubmit={enviar(`/asambleas/${detalle.id}/votos`, (d) => ({ opcion: Number(d.opcion) }), () => cargarDetalle(detalle.id, "asambleas"))}>
          <fieldset><legend>Seleccione su voto. Al confirmar no podrá modificarlo.</legend>{detalle.opciones.map((o, i) => <label className="gestion-checkbox" key={i}><input type="radio" name="opcion" value={i} required />{o}</label>)}</fieldset>
          <button className="btn" disabled={busy}>Confirmar voto</button></form>}
        {detalle.mi_recibo && <p className="gestion-recibo">Recibo de su voto: <code>{detalle.mi_recibo}</code></p>}
        {esAdmin && detalle.estado === "abierta" && <form className="gestion-form" onSubmit={enviar(`/asambleas/${detalle.id}/cerrar`, undefined, () => cargarDetalle(detalle.id, "asambleas"))}>
          <label>Acta y acuerdos<textarea name="acta" minLength={3} maxLength={20000} required /></label><button className="btn" disabled={busy}>Cerrar votación y guardar acta</button></form>}
        {detalle.resultados && <><h4>Resultados</h4><table className="tabla"><thead><tr><th>Opción</th><th>Votos</th><th>Coeficiente</th></tr></thead><tbody>{detalle.resultados.map((r, i) => <tr key={i}><td>{r.opcion}</td><td>{r.votos}</td><td>{r.coeficiente}</td></tr>)}</tbody></table><h4>Acta</h4><p className="gestion-texto">{detalle.acta}</p>
          {api.descargar && <button type="button" className="btn sec" disabled={busy} onClick={() => accion(() => api.descargar(`/asambleas/${detalle.id}/acta.pdf`, `acta-asamblea-${detalle.id}.pdf`), "Acta PDF descargada.")}>Descargar acta PDF</button>}</>}
        <h4>Compromisos y acuerdos</h4>
        {compromisos.length === 0 ? <p className="vacio">Sin compromisos registrados para esta asamblea.</p> : <ul className="items">
          {compromisos.map((c) => <li key={c.id}>
            <b>{c.titulo}</b>{c.vencimiento ? ` · vence ${c.vencimiento}` : ""} · <span className="etq">{c.estado}</span>
            {esAdmin && c.estado !== "cumplido" && <>{" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(async () => { await request("PATCH", `/asambleas/${detalle.id}/compromisos/${c.id}`, { estado: "cumplido" }); await cargarDetalle(detalle.id, "asambleas"); }, "Compromiso marcado como cumplido.")}>Marcar cumplido</button></>}
          </li>)}
        </ul>}
        {esAdmin && <form className="fila-form" onSubmit={enviar(`/asambleas/${detalle.id}/compromisos`, (d) => ({ titulo: d.titulo, vencimiento: d.vencimiento || null, notas: d.notas || "" }), () => cargarDetalle(detalle.id, "asambleas"))}>
          <label>Nuevo compromiso<input name="titulo" minLength={3} maxLength={160} required /></label>
          <label>Vencimiento<input type="date" name="vencimiento" /></label>
          <label>Notas<input name="notas" maxLength={500} /></label>
          <button className="btn" disabled={busy}>Agregar compromiso</button>
        </form>}
      </section>}
    </>}

    {tab === "documentos" && <>
      {esAdmin && <section className="gestion-card"><h3>Subir documento</h3><form className="gestion-form" onSubmit={async (e) => {
        e.preventDefault(); const f = e.currentTarget; const r = await accion(() => api.subirDocumento(new FormData(f)), "Documento recibido para procesar."); if (r) f.reset();
      }}><label>Título del documento<input name="titulo" minLength={3} maxLength={160} required /></label>
        <label>Archivo<input type="file" name="file" accept=".pdf,.docx,.xlsx,.png,.jpg,.jpeg" required /></label>
        <label>Categoría<select name="categoria"><option value="general">General</option><option value="reglamento">Reglamento</option><option value="contrato">Contrato</option><option value="factura">Factura</option><option value="acta">Acta</option></select></label>
        <label>Vencimiento del documento<input type="date" name="vence" /></label>
        <label className="gestion-checkbox"><input type="checkbox" name="publico_comunidad" value="true" />Disponible para residentes</label>
        <button className="btn" disabled={busy}>Subir documento</button></form></section>}
      {datos?.length === 0 && <p className="vacio">No hay documentos disponibles.</p>}
      <ul className="items">{datos?.map((d) => <li key={d.id}><label className="gestion-checkbox"><input type="checkbox" checked={fuentes.includes(d.id)} onChange={(e) => setFuentes(e.target.checked ? [...fuentes, d.id] : fuentes.filter((id) => id !== d.id))} />{d.titulo}</label>
        <span className="etq">{d.categoria}</span>
        <button className="mini" disabled={busy} onClick={() => accion(() => api.descargar(`/documentos/${d.id}/descargar`, d.titulo), "Documento descargado.")}>Descargar</button>
        <button className="mini" disabled={busy} onClick={() => accion(async () => { const r = await request("GET", `/documentos/${d.id}/estado`); setRespuesta({ estado: r }); }, "Estado actualizado.")}>Ver procesamiento</button>
        {esAdmin && <details><summary>Subir nueva versión</summary><form onSubmit={async (e) => { e.preventDefault(); const f = e.currentTarget; const r = await accion(() => api.subirDocumento(new FormData(f), d.id), "Nueva versión recibida."); if (r) f.reset(); }}>
          <label>Nueva versión de {d.titulo}<input type="file" name="file" accept=".pdf,.docx,.xlsx,.png,.jpg,.jpeg" required /></label><button className="btn" disabled={busy}>Guardar versión</button></form></details>}
      </li>)}</ul>
      <form className="gestion-form" onSubmit={async (e) => { e.preventDefault(); const d = datosForm(e); await accion(async () => setRespuesta(await request("POST", "/documentos/preguntar", { pregunta: d.pregunta, documentos: fuentes })), "Consulta completada."); }}>
        {datos?.length > 0 && fuentes.length === 0 && <p className="nota">Marca uno o más documentos arriba para consultarlos.</p>}
        <label>Pregunta sobre los documentos seleccionados<textarea name="pregunta" minLength={3} maxLength={500} required /></label><button className="btn" disabled={busy || fuentes.length === 0 || fuentes.length > 25}>Consultar documentos</button>
      </form>
      {respuesta?.respuesta && <article className="gestion-card"><p>{respuesta.respuesta}</p>{(respuesta.fuentes || []).map((f, i) => <blockquote key={i}><strong>{f.titulo} · página {f.pagina}</strong><p>{f.fragmento}</p></blockquote>)}</article>}
      {respuesta?.estado && <pre className="gestion-texto">{JSON.stringify(respuesta.estado, null, 2)}</pre>}
    </>}

    {tab === "encuestas" && <>
      {esAdmin && <section className="gestion-card"><h3>Nueva encuesta comunitaria</h3>
        <form className="gestion-form" onSubmit={enviar("/encuestas")}>
          <label>Título de encuesta<input name="titulo" minLength={3} maxLength={160} required /></label>
          <label>Pregunta a la comunidad<textarea name="pregunta" minLength={5} maxLength={400} required /></label>
          <button className="btn" disabled={busy}>Publicar encuesta</button>
        </form>
      </section>}
      {datos?.length === 0 && <p className="vacio">No hay encuestas publicadas.</p>}
      <ul className="items">{datos?.map((enc) => (
        <li key={enc.id}>
          <b>{enc.titulo}</b> · {enc.total_respuestas} respuesta(s) · Satisfacción: <strong>{enc.indice_satisfaccion} / 5</strong> · <span className="etq">{enc.activa ? "Abierta" : "Cerrada"}</span>
          {esAdmin && <>{" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/encuestas/${enc.id}`, { activa: !enc.activa }), enc.activa ? "Encuesta cerrada." : "Encuesta reabierta.")}>{enc.activa ? "Cerrar encuesta" : "Reabrir encuesta"}</button></>}
          <p>{enc.pregunta}</p>
          {enc.activa && <form className="fila-form" onSubmit={enviar(`/encuestas/${enc.id}/responder`, (d) => ({ ...d, puntaje: Number(d.puntaje) }))}>
            <label>Puntaje (1 a 5)
              <select name="puntaje" defaultValue="5">
                {[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
            <label>Comentario (opcional)<input name="comentario" maxLength={400} /></label>
            <button className="btn" disabled={busy}>Enviar respuesta</button>
          </form>}
        </li>
      ))}</ul>
    </>}

    {tab === "notificaciones" && <>
      {datos?.length === 0 && <p className="vacio">No tiene notificaciones.</p>}
      <ul className="items">{datos?.map((n) => <li key={n.id}><b>{n.titulo}</b><p>{n.texto}</p><small>{fh(n.creado)}</small>
        {!n.leido ? <button className="mini" disabled={busy} onClick={() => accion(() => request("POST", `/notificaciones/${n.id}/leer`), "Notificación marcada como leída.")}>Marcar como leída</button> : <span className="etq">Leída</span>}</li>)}</ul>
    </>}

    {tab === "automatizaciones" && datos && esAdmin && <>
      <section className="gestion-card"><h3>Reglas de seguimiento y avisos</h3>
        <p>Programan incidencias preventivas y envían avisos en la app y por canales externos configurados (correo, WhatsApp, SMS o push). Pagos y aperturas siempre requieren autorización.</p>
        <form className="gestion-form" key={JSON.stringify(datos)} onSubmit={async (e) => {
          e.preventDefault(); const d = datosForm(e); await accion(() => request("PUT", "/automatizaciones", { activa: d.activa === "on", recordatorios_pago: d.recordatorios_pago === "on", contratos_dias: Number(d.contratos_dias), max_notificaciones: Number(d.max_notificaciones) }));
        }}><label className="gestion-checkbox"><input name="activa" type="checkbox" defaultChecked={datos.activa} />Automatizaciones activas</label>
          <label className="gestion-checkbox"><input name="recordatorios_pago" type="checkbox" defaultChecked={datos.recordatorios_pago} />Recordar deudas vencidas</label>
          <label>Avisar vencimientos con anticipación (días)<input name="contratos_dias" type="number" min="0" max="365" defaultValue={datos.contratos_dias} required /></label>
          <label>Máximo de avisos por ejecución<input name="max_notificaciones" type="number" min="1" max="1000" defaultValue={datos.max_notificaciones} required /></label>
          <button className="btn" disabled={busy}>Guardar automatizaciones</button></form>
        <button className="btn sec" disabled={busy} onClick={() => accion(() => request("POST", "/automatizaciones/ejecutar"), "Reglas revisadas; consulte las incidencias y notificaciones.")}>Ejecutar revisión ahora</button>
      </section>
      <section className="gestion-card">
        <h3>Centro de comunicaciones y entregas (Outbox)</h3>
        <p className="nota">Cada gasto común, circular y recordatorio se guarda en base de datos antes de despacharse. Ante cortes del proveedor de correo o mensajería no se pierden destinatarios.</p>
        {entregasResumen && (
          <div className="gestion-indicadores">
            <article><span>Enviados</span><strong>{entregasResumen.enviado || 0}</strong></article>
            <article><span>En cola / reintento</span><strong>{(entregasResumen.pendiente || 0) + (entregasResumen.reintento || 0) + (entregasResumen.enviando || 0)}</strong></article>
            <article><span>Fallidos</span><strong>{entregasResumen.fallido || 0}</strong></article>
            <article><span>Cancelados</span><strong>{entregasResumen.cancelado || 0}</strong></article>
          </div>
        )}
        <div className="acciones">
          <button type="button" className="btn" disabled={busy} onClick={async () => {
            if (busy) return;
            setBusy(true); setMsg(null);
            try {
              const r = await request("POST", "/comunicaciones/prueba-correo", {});
              const ok = r.estado === "enviado";
              setMsg({ ok, t: ok ? `Correo de prueba enviado a ${r.destino}.` : `Prueba de correo (${r.estado}): ${r.motivo || "revise la configuración SMTP"}` });
              await cargar("automatizaciones");
            } catch (e) { setMsg({ ok: false, t: mensajeError(e) }); }
            finally { setBusy(false); }
          }}>Enviar correo de prueba</button>
          <button type="button" className="btn sec" disabled={busy || !(entregasResumen?.fallido > 0)} onClick={async () => {
            if (busy) return;
            setBusy(true); setMsg(null);
            try {
              const r = await request("POST", "/notificaciones/entregas/reintentar", {});
              setMsg({ ok: true, t: `${r.reencoladas} entrega(s) reencoladas para envío.` });
              await cargar("automatizaciones");
            } catch (e) { setMsg({ ok: false, t: mensajeError(e) }); }
            finally { setBusy(false); }
          }}>Reintentar fallidos</button>
        </div>
        {entregasLista.length === 0 ? <p className="vacio">Sin entregas externas registradas todavía.</p> : (
          <table className="tabla">
            <thead><tr><th>Canal</th><th>Estado</th><th>Intentos</th><th>Detalle</th><th>Fecha</th></tr></thead>
            <tbody>{entregasLista.slice(0, 20).map((it) => (
              <tr key={it.id}>
                <td>{it.canal}</td>
                <td><span className="etq">{it.estado}</span></td>
                <td className="n">{it.intentos}</td>
                <td>{it.ultimo_error || "—"}</td>
                <td>{fh(it.creado)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </section>
    </>}

    {tab === "contabilidad" && datos && esAdmin && <>
      <div className="gestion-indicadores">
        <article><span>Caja disponible</span><strong>{clp(datos.caja_disponible)}</strong></article>
        <article><span>Ingresos acumulados</span><strong>{clp(datos.ingresos_totales)}</strong></article>
        <article><span>Egresos pagados</span><strong>{clp(datos.egresos_totales)}</strong></article>
        <article><span>Cuentas por cobrar</span><strong>{clp(datos.cuentas_por_cobrar)}</strong></article>
        <article><span>Cuentas por pagar</span><strong>{clp(datos.cuentas_por_pagar)}</strong></article>
        <article><span>Fondo de reserva</span><strong>{clp(datos.fondo_reserva?.recaudado || 0)}</strong></article>
      </div>
      <section className="gestion-card"><h3>Registrar ingreso, egreso o cuenta por pagar</h3>
        <form className="gestion-form" onSubmit={enviar("/contabilidad/movimientos", (d) => ({ ...d, monto: Number(d.monto), proveedor_id: d.proveedor_id ? Number(d.proveedor_id) : null }))}>
          <label>Tipo<select name="tipo"><option value="egreso">Egreso / Gasto proveedor</option><option value="ingreso">Ingreso extraordinario</option><option value="ajuste">Ajuste contable</option></select></label>
          <label>Categoría<input name="categoria" defaultValue="mantenimiento" required maxLength={40} /></label>
          <label>Concepto<input name="concepto" required minLength={3} maxLength={200} /></label>
          <label>Monto (CLP)<input name="monto" type="number" min="1" step="0.01" required /></label>
          <label>Estado<select name="estado"><option value="confirmado">Pagado / Confirmado</option><option value="pendiente">Cuenta por pagar (pendiente)</option></select></label>
          <label>Proveedor (opcional)<select name="proveedor_id"><option value="">Sin proveedor</option>{proveedores.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select></label>
          <button className="btn" disabled={busy}>Registrar en libro contable</button>
        </form>
      </section>
      <section className="gestion-card"><h3>Libro de movimientos contables</h3>
        <label>Filtrar por estado<select value={filtroEstadoContab} onChange={(e) => setFiltroEstadoContab(e.target.value)}>
          <option value="todos">Todos</option>
          <option value="pendiente">Pendiente</option>
          <option value="aprobado">Aprobado</option>
          <option value="pagado">Pagado</option>
          <option value="confirmado">Confirmado</option>
          <option value="anulado">Anulado</option>
        </select></label>
        {contabExtra.movimientos.filter((m) => filtroEstadoContab === "todos" || m.estado === filtroEstadoContab).length === 0
          ? <p className="vacio">No hay movimientos contables para mostrar.</p>
          : <ul className="items">
            {contabExtra.movimientos
              .filter((m) => filtroEstadoContab === "todos" || m.estado === filtroEstadoContab)
              .map((m) => (
                <li key={m.id}>
                  <b>{m.tipo.toUpperCase()}</b> · {m.concepto} · {clp(m.monto)} · {m.periodo} · <span className="etq">{m.estado}</span>
                  {m.estado === "pendiente" && <>
                    {" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/contabilidad/movimientos/${m.id}`, { estado: "aprobado" }), "Movimiento aprobado.")}>Aprobar</button>
                  </>}
                  {["pendiente", "aprobado"].includes(m.estado) && <>
                    {" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/contabilidad/movimientos/${m.id}`, { estado: "pagado" }), "Movimiento marcado como pagado.")}>Marcar pagado</button>
                  </>}
                  {m.estado !== "anulado" && <>
                    {" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/contabilidad/movimientos/${m.id}`, { estado: "anulado" }), "Movimiento anulado.")}>Anular</button>
                  </>}
                </li>
              ))}
          </ul>}
      </section>
      <section className="gestion-card"><h3>Presupuesto por rubro</h3>
        <form className="fila-form" onSubmit={enviar("/contabilidad/presupuestos", (d) => ({ ...d, monto_presupuestado: Number(d.monto_presupuestado) }))}>
          <label>Período (AAAA-MM)<input name="periodo" pattern="\d{4}-(0[1-9]|1[0-2])" title="Formato AAAA-MM" defaultValue={hoyISO().slice(0, 7)} required /></label>
          <label>Rubro<input name="categoria" defaultValue="mantenimiento" required /></label>
          <label>Presupuesto (CLP)<input name="monto_presupuestado" type="number" min="0" required /></label>
          <button className="btn" disabled={busy}>Guardar presupuesto</button>
        </form>
        {contabExtra.presupuestos.length > 0 && <ul className="items">
          {contabExtra.presupuestos.map((p) => <li key={p.id}>{p.periodo} · <b>{p.categoria}</b> · {clp(p.monto_presupuestado)}</li>)}
        </ul>}
      </section>
      <section className="gestion-card"><h3>Convenios de pago</h3>
        <form className="gestion-form" onSubmit={async (e) => {
          e.preventDefault(); const f = e.currentTarget; const d = datosForm(e);
          const montoTotal = Number(d.monto_total);
          const pieInicial = d.pie_inicial ? Number(d.pie_inicial) : 0;
          if (pieInicial >= montoTotal) { setMsg({ ok: false, t: "El pie inicial debe ser menor al monto total." }); return; }
          const r = await accion(() => request("POST", "/convenios-pago", {
            unidad_id: Number(d.unidad_id), monto_total: montoTotal, pie_inicial: pieInicial,
            cuotas: Number(d.cuotas), tasa_interes_pct: d.tasa_interes_pct ? Number(d.tasa_interes_pct) : 0,
            observaciones: d.observaciones || "",
          }));
          if (r) f.reset();
        }}>
          <label>Departamento<select name="unidad_id" required><option value="">Elegir unidad</option>{contabExtra.unidades.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}</select></label>
          <label>Monto total (CLP)<input name="monto_total" type="number" min="1" step="0.01" required /></label>
          <label>Pie inicial (CLP)<input name="pie_inicial" type="number" min="0" step="0.01" defaultValue="0" /></label>
          <label>Cuotas (1 a 60)<input name="cuotas" type="number" min="1" max="60" defaultValue="6" required /></label>
          <label>Tasa interés mensual (%)<input name="tasa_interes_pct" type="number" min="0" max="100" step="0.01" defaultValue="0" /></label>
          <label>Observaciones<input name="observaciones" maxLength={400} /></label>
          <button className="btn" disabled={busy}>Registrar convenio</button>
        </form>
        {contabExtra.convenios.length === 0 ? <p className="vacio">No hay convenios de pago registrados.</p> : <ul className="items">
          {contabExtra.convenios.map((c) => <li key={c.id}>Unidad #{c.unidad_id} · {clp(c.monto_total)} · {c.cuotas_pagadas}/{c.cuotas} cuota(s) · <span className="etq">{c.estado}</span>
            {c.estado === "activo" && <>
              {c.cuotas_pagadas < c.cuotas && <>{" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/convenios-pago/${c.id}`, { registrar_cuota: true }), "Cuota registrada en el convenio.")}>Registrar cuota</button></>}
              {" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/convenios-pago/${c.id}`, { estado: "incumplido" }), "Convenio marcado como incumplido.")}>Marcar incumplido</button>
              {" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/convenios-pago/${c.id}`, { estado: "anulado" }), "Convenio anulado.")}>Anular convenio</button>
            </>}
          </li>)}
        </ul>}
      </section>
      <SeccionAjustarCargo request={request} accion={accion} busy={busy} onChange={onChange} />
    </>}

    {tab === "personal" && datos && esAdmin && <>
      <section className="gestion-card"><h3>Registrar personal de planta y turnos</h3>
        <form className="gestion-form" onSubmit={enviar("/personal")}>
          <label>Nombre completo<input name="nombre" minLength={2} maxLength={120} required /></label>
          <label>RUT<input name="rut" maxLength={15} required /></label>
          <label>Cargo<select name="cargo"><option value="conserje">Conserje</option><option value="mayordomo">Mayordomo</option><option value="aseo">Personal de aseo</option><option value="mantencion">Técnico de mantención</option></select></label>
          <label>Turno asignado<input name="turno" defaultValue="Diurno 08:00-20:00" maxLength={80} required /></label>
          <button className="btn" disabled={busy}>Registrar trabajador</button>
        </form>
        {datos.length === 0 ? <p className="vacio">No hay trabajadores de planta registrados.</p> :
          <ul className="items">{datos.map((t) => <li key={t.id}><b>{t.nombre}</b> · {t.rut} · {t.cargo} · Turno: {t.turno} · <span className="etq">{t.activo ? "Activo" : "Inactivo"}</span>{" "}
            <button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/personal/${t.id}`, { activo: !t.activo }), t.activo ? "Trabajador desactivado." : "Trabajador reactivado.")}>{t.activo ? "Desactivar" : "Reactivar"}</button>
          </li>)}</ul>}
      </section>
      <section className="gestion-card"><h3>Registros de comunidad (copropietarios, comité, bienes comunes)</h3>
        <form className="gestion-form" onSubmit={enviar("/registros-comunidad")}>
          <label>Categoría<select name="categoria"><option value="copropietario">Copropietario</option><option value="arrendatario">Contrato de arriendo</option><option value="comite">Miembro de comité</option><option value="bien_comun">Bien común</option><option value="bodega_estac">Bodega / Estacionamiento</option></select></label>
          <label>Nombre o descripción<input name="titulo" minLength={2} maxLength={160} required /></label>
          <label>RUT (opcional)<input name="rut" maxLength={15} /></label>
          <label>Contacto / Detalle<input name="detalle" maxLength={500} /></label>
          <button className="btn" disabled={busy}>Guardar registro</button>
        </form>
        {registrosComunidad.length === 0 ? <p className="vacio">No hay registros de comunidad cargados.</p> : <ul className="items">
          {registrosComunidad.map((r) => <li key={r.id}><span className="etq">{r.categoria}</span> <b>{r.titulo}</b>{r.rut ? ` · ${r.rut}` : ""}{r.detalle ? ` · ${r.detalle}` : ""}</li>)}
        </ul>}
      </section>
      <SeccionAsistenciaYPadron request={request} accion={accion} trabajadores={datos || []} busy={busy} />
    </>}

    {tab === "ia" && datos && esAdmin && <>
      <section className="gestion-card"><h3>Analítica predictiva y estado del edificio</h3>
        <p>Proyección de caja a 30 días: <b>{clp(datos.resumen_financiero?.proyeccion_caja_30d || 0)}</b> · Incidencias abiertas: <b>{datos.incidencias?.abiertas || 0}</b></p>
        <h4>Recomendaciones automáticas</h4>
        <ul className="items">{datos.recomendaciones?.map((rec, i) => <li key={i}>{rec}</li>)}</ul>
      </section>
      <section className="gestion-card"><h3>Consultar asistente o redactar circular</h3>
        <form className="gestion-form" onSubmit={async (e) => {
          e.preventDefault(); const d = datosForm(e);
          await accion(async () => setRespuesta(await request("POST", "/ia/asistente", { pregunta: d.pregunta })), "Análisis generado.");
        }}>
          <label>Consulta administrativa o solicitud de borrador<textarea name="pregunta" minLength={3} maxLength={500} placeholder="Ej.: Resume el estado financiero y genera un borrador de circular para la comunidad" required /></label>
          <button className="btn" disabled={busy}>Consultar asistente</button>
        </form>
        {respuesta?.respuesta && <article className="gestion-card"><p>{respuesta.respuesta}</p>
          {(respuesta.clasificacion || respuesta.modo) && <p><small>Modo: {respuesta.clasificacion || respuesta.modo}</small></p>}
          {respuesta.borrador_circular && <pre className="gestion-texto">{`${respuesta.borrador_circular.asunto}\n\n${respuesta.borrador_circular.cuerpo}`}</pre>}</article>}
        <div className="fila-form">
          <button type="button" className="btn sec" disabled={busy} onClick={async () => {
            await accion(async () => {
              const r = await request("POST", "/ia/indexar", {});
              setRespuesta({ respuesta: `Base indexada: ${r.fuentes} fuente(s), ${r.fragmentos_totales} fragmento(s).`, clasificacion: "indexacion" });
            }, "Conocimiento indexado.");
          }}>Indexar conocimiento</button>
          <button type="button" className="btn sec" disabled={busy} onClick={async (e) => {
            const ta = e.currentTarget.closest("section")?.querySelector("textarea[name='pregunta']");
            const preg = ta?.value?.trim() || "";
            if (preg.length < 3) { setMsg({ ok: false, t: "Escribe una consulta de al menos 3 caracteres." }); return; }
            await accion(async () => setRespuesta(await request("POST", "/ia/preguntar", { pregunta: preg })), "Consulta con memoria respondida.");
          }}>Preguntar con memoria</button>
        </div>
      </section>
      <SeccionMemoriaYAuditoriaIA request={request} accion={accion} busy={busy} />
    </>}

    {tab === "reglamentos" && <SeccionReglamentos datos={datos} request={request} accion={accion} esAdmin={esAdmin} busy={busy} />}
    {tab === "calendario" && <SeccionCalendario datos={datos} />}
  </section>;
}
