"use client";
import { useEffect, useRef, useState } from "react";
import { clp } from "../../lib/api";
import { mensajeError } from "../../lib/validar";
import { fh } from "./ui";

const datosForm = (e) => Object.fromEntries(new FormData(e.currentTarget));

export function SeccionReglamentos({ datos, request, accion, esAdmin, busy }) {
  return (
    <>
      {esAdmin && (
        <section className="gestion-card">
          <h3>Publicar reglamento interno</h3>
          <form className="gestion-form" onSubmit={async (e) => {
            e.preventDefault();
            const f = e.currentTarget;
            const d = datosForm(e);
            const r = await accion(() => request("POST", "/reglamentos", {
              titulo: String(d.titulo || "").trim(),
              version: String(d.version || "1.0").trim(),
              contenido: String(d.contenido || "").trim(),
              vigente: true,
            }), "Reglamento publicado.");
            if (r) f.reset();
          }}>
            <label>Título del reglamento<input name="titulo" minLength={3} maxLength={160} required /></label>
            <label>Versión<input name="version" defaultValue="1.0" maxLength={20} required /></label>
            <label>Contenido normativo<textarea name="contenido" minLength={10} maxLength={50000} rows={4} required /></label>
            <button className="btn" disabled={busy}>Publicar reglamento</button>
          </form>
        </section>
      )}
      {!datos || datos.length === 0 ? <p className="vacio">No hay reglamentos registrados.</p> : (
        <ul className="items">
          {datos.map((r) => (
            <li key={r.id}>
              <b>{r.titulo}</b> · v{r.version} · <span className="etq">{r.vigente ? "Vigente" : "Derogado"}</span>
              {esAdmin && <>{" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => request("PATCH", `/reglamentos/${r.id}`, { vigente: !r.vigente }), r.vigente ? "Reglamento marcado como derogado." : "Reglamento reactivado.")}>{r.vigente ? "Marcar derogado" : "Marcar vigente"}</button></>}
              <p className="gestion-texto">{r.contenido}</p>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function SeccionCalendario({ datos }) {
  const eventos = datos?.eventos || [];
  return (
    <section className="gestion-card">
      <h3>Calendario comunitario ({datos?.total || 0} eventos)</h3>
      {eventos.length === 0 ? <p className="vacio">No hay actividades programadas en el calendario.</p> : (
        <ul className="items">
          {eventos.map((ev) => (
            <li key={`${ev.tipo}-${ev.id}`}>
              <span className="etq">{ev.tipo}</span> <b>{ev.titulo}</b> · {ev.fecha} · <small>{ev.estado}</small>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function SeccionCotizaciones({ request, accion, proveedores = [], busy }) {
  const [incidencias, setIncidencias] = useState([]);
  const [cotizaciones, setCotizaciones] = useState([]);
  const [err, setErr] = useState("");
  const recargar = async () => {
    try {
      const [cots, incs] = await Promise.all([request("GET", "/cotizaciones"), request("GET", "/incidencias")]);
      setCotizaciones(cots || []);
      setIncidencias((incs || []).filter((i) => !["resuelta", "cerrada"].includes(i.estado)));
      setErr("");
    } catch (e) { setErr(mensajeError(e)); }
  };
  useEffect(() => { recargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const nombreProv = (pid) => proveedores.find((p) => p.id === pid)?.nombre || `Proveedor #${pid}`;
  return (
    <section className="gestion-card">
      <h3>Cotizaciones de proveedores</h3>
      {err && <p role="alert" className="aviso err">{err}</p>}
      <form className="gestion-form" onSubmit={async (e) => {
        e.preventDefault();
        const f = e.currentTarget;
        const d = datosForm(e);
        const r = await accion(async () => {
          const res = await request("POST", "/cotizaciones", {
            incidencia_id: Number(d.incidencia_id),
            proveedor_id: Number(d.proveedor_id),
            monto: Number(d.monto),
            plazo_dias: Number(d.plazo_dias || 7),
            detalle: String(d.detalle || "").trim(),
          });
          await recargar();
          return res;
        }, "Cotización registrada.");
        if (r) f.reset();
      }}>
        <label>Incidencia<select name="incidencia_id" required><option value="">Elegir incidencia</option>{incidencias.map((i) => <option key={i.id} value={i.id}>#{i.id} · {i.titulo}</option>)}</select></label>
        <label>Proveedor cotizante<select name="proveedor_id" required><option value="">Elegir proveedor</option>{proveedores.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}</select></label>
        <label>Monto cotizado (CLP)<input name="monto" type="number" min="1" step="0.01" required /></label>
        <label>Plazo estimado (días)<input name="plazo_dias" type="number" min="1" max="3650" defaultValue="7" required /></label>
        <label>Detalle de cotización<input name="detalle" maxLength={400} /></label>
        <button className="btn" disabled={busy}>Registrar cotización</button>
      </form>
      {cotizaciones.length === 0 ? <p className="vacio">No hay cotizaciones registradas.</p> : (
        <ul className="items">
          {cotizaciones.map((c) => (
            <li key={c.id}>
              Incidencia #{c.incidencia_id} · <b>{nombreProv(c.proveedor_id)}</b> · {clp(c.monto)} ({c.plazo_dias} días) · <span className="etq">{c.estado}</span>
              {c.detalle ? ` · ${c.detalle}` : ""}
              {c.estado === "pendiente" && <>{" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(async () => { await request("POST", `/cotizaciones/${c.id}/seleccionar`, {}); await recargar(); }, "Cotización seleccionada.")}>Seleccionar</button></>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function SeccionAsistenciaYPadron({ request, accion, trabajadores = [], busy }) {
  const [asistencia, setAsistencia] = useState([]);
  const [padron, setPadron] = useState(null);
  const [err, setErr] = useState("");
  const recargar = async () => {
    try { setAsistencia((await request("GET", "/personal/asistencia")) || []); setErr(""); }
    catch (e) { setErr(mensajeError(e)); }
  };
  useEffect(() => { recargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const nombreTrab = (tid) => trabajadores.find((t) => t.id === tid)?.nombre || `Trabajador #${tid}`;
  return (
    <>
      <section className="gestion-card">
        <h3>Asistencia y turnos del personal</h3>
        {err && <p role="alert" className="aviso err">{err}</p>}
        <form className="fila-form" onSubmit={async (e) => {
          e.preventDefault();
          const f = e.currentTarget;
          const d = datosForm(e);
          const r = await accion(async () => {
            const res = await request("POST", "/personal/asistencia", {
              trabajador_id: Number(d.trabajador_id),
              fecha: d.fecha || undefined,
              tipo: d.tipo,
              entrada: d.entrada || "",
              salida: d.salida || "",
              observacion: d.observacion || "",
            });
            await recargar();
            return res;
          }, "Asistencia registrada.");
          if (r) f.reset();
        }}>
          <label>Trabajador<select name="trabajador_id" required><option value="">Elegir</option>{trabajadores.map((t) => <option key={t.id} value={t.id}>{t.nombre}</option>)}</select></label>
          <label>Fecha<input name="fecha" type="date" /></label>
          <label>Tipo de registro<select name="tipo"><option value="asistencia">Asistencia</option><option value="turno_extra">Turno extra</option><option value="permiso">Permiso</option><option value="licencia">Licencia</option><option value="inasistencia">Inasistencia</option></select></label>
          <label>Entrada<input name="entrada" type="time" /></label>
          <label>Salida<input name="salida" type="time" /></label>
          <label>Observación<input name="observacion" maxLength={300} /></label>
          <button className="btn" disabled={busy}>Registrar asistencia</button>
        </form>
        {asistencia.length === 0 ? <p className="vacio">Sin registros de asistencia.</p> : (
          <ul className="items">
            {asistencia.slice(0, 20).map((a) => (
              <li key={a.id}><b>{nombreTrab(a.trabajador_id)}</b> · {a.fecha} · <span className="etq">{a.tipo}</span>{a.entrada ? ` · ${a.entrada}-${a.salida || "…"}` : ""}{a.observacion ? ` · ${a.observacion}` : ""}</li>
            ))}
          </ul>
        )}
      </section>
      <section className="gestion-card">
        <h3>Padrón de copropietarios</h3>
        <button type="button" className="btn sec" disabled={busy} onClick={() => accion(async () => { setPadron(await request("GET", "/padron-copropietarios")); }, "Padrón de copropietarios actualizado.")}>Cargar padrón formal</button>
        {padron && (
          <div style={{ marginTop: 8 }}>
            <p className="nota">Copropietarios activos: <b>{padron.total_copropietarios}</b> · Alícuota cubierta: <b>{(padron.alicuota_cubierta * 100).toFixed(2)}%</b></p>
            {padron.padron.length === 0 ? <p className="vacio">No hay copropietarios inscritos en los registros de comunidad.</p> : (
              <ul className="items">
                {padron.padron.map((p) => (
                  <li key={p.registro_id}><b>{p.nombre}</b>{p.rut ? ` · ${p.rut}` : ""}{p.unidad ? ` · Depto ${p.unidad}` : ""} · Alícuota: {(p.alicuota * 100).toFixed(2)}%</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>
    </>
  );
}

export function SeccionAjustarCargo({ request, accion, busy, onChange }) {
  return (
    <section className="gestion-card">
      <h3>Ajuste o descuento sobre cargo</h3>
      <form className="fila-form" onSubmit={async (e) => {
        e.preventDefault();
        const f = e.currentTarget;
        const d = datosForm(e);
        const cid = Number(d.cargo_id);
        const r = await accion(async () => {
          const res = await request("POST", `/cargos/${cid}/ajustar`, {
            descuento: Number(d.descuento),
            motivo: String(d.motivo || "").trim(),
          });
          await onChange?.();
          return res;
        }, "Ajuste aplicado al cargo.");
        if (r) f.reset();
      }}>
        <label>ID del cargo<input name="cargo_id" type="number" min="1" required /></label>
        <label>Descuento (CLP)<input name="descuento" type="number" min="1" step="0.01" required /></label>
        <label className="ancho">Motivo del ajuste<input name="motivo" minLength={5} maxLength={200} required /></label>
        <button className="btn" disabled={busy}>Aplicar descuento</button>
      </form>
    </section>
  );
}

export function SeccionMemoriaYAuditoriaIA({ request, accion, busy }) {
  const [memoria, setMemoria] = useState(null);
  const [auditoriaIa, setAuditoriaIa] = useState(null);
  const cargarMem = async () => setMemoria(await request("GET", "/ia/memoria"));
  return (
    <section className="gestion-card">
      <h3>Memoria persistente y auditoría IA</h3>
      <div className="fila-form">
        <button type="button" className="btn sec" disabled={busy} onClick={() => accion(cargarMem, "Memoria IA cargada.")}>Ver memoria IA</button>
        <button type="button" className="btn sec" disabled={busy} onClick={() => accion(async () => setAuditoriaIa(await request("GET", "/ia/auditoria?limit=30")), "Auditoría IA cargada.")}>Ver auditoría IA</button>
      </div>
      <form className="gestion-form" style={{ marginTop: 12 }} onSubmit={async (e) => {
        e.preventDefault();
        const f = e.currentTarget;
        const d = datosForm(e);
        const r = await accion(async () => {
          const res = await request("POST", "/ia/memoria", {
            tipo: "episodica",
            categoria: d.categoria,
            clave_tema: String(d.clave_tema || "").trim(),
            resumen: String(d.resumen || "").trim(),
          });
          await cargarMem();
          return res;
        }, "Memoria guardada.");
        if (r) f.reset();
      }}>
        <label>Categoría<select name="categoria"><option value="decision">Decisión de comité</option><option value="consulta_privada">Nota administrativa privada</option><option value="norma">Criterio operativo</option></select></label>
        <label>Tema clave<input name="clave_tema" minLength={2} maxLength={120} required /></label>
        <label>Resumen verificado<textarea name="resumen" minLength={5} maxLength={4000} rows={2} required /></label>
        <button className="btn" disabled={busy}>Guardar en memoria IA</button>
      </form>
      {memoria && (
        <div style={{ marginTop: 8 }}>
          <p className="nota">Memorias episódicas vigentes: {memoria.episodicas?.length || 0} · Entidades: {memoria.entidades?.length || 0}</p>
          {memoria.episodicas?.length > 0 && (
            <ul className="items">
              {memoria.episodicas.map((m) => (
                <li key={m.id}>
                  <span className="etq">{m.categoria}</span> <b>{m.clave_tema}</b>: {m.resumen}{" "}
                  <button type="button" className="mini" disabled={busy} onClick={() => accion(async () => { await request("DELETE", `/ia/memoria/${m.id}`); await cargarMem(); }, "Memoria desactivada.")}>Archivar</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {auditoriaIa && (
        <ul className="items" style={{ marginTop: 8 }}>
          {auditoriaIa.length === 0 ? <li className="vacio">Sin consultas registradas.</li> : auditoriaIa.map((a) => (
            <li key={a.id}><b>{a.rol}</b> · {a.modo || a.modo_respuesta}{a.bloqueo_seguridad ? " (bloqueada)" : ""}: {a.pregunta}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function SeccionForenseYEventos({ request, accion, busy }) {
  const [token, setToken] = useState("");
  const [permitido, setPermitido] = useState("");
  const [forense, setForense] = useState(null);
  const [resumenEv, setResumenEv] = useState(null);

  const consultarForense = async (e) => {
    e?.preventDefault();
    const params = new URLSearchParams();
    if (token.trim()) params.set("token", token.trim());
    if (permitido !== "") params.set("permitido", permitido);
    const qs = params.toString() ? `?${params.toString()}` : "";
    await accion(async () => setForense(await request("GET", `/accesos/forense${qs}`)), "Historial forense cargado.");
  };

  return (
    <section className="gestion-card">
      <h3>Forense de accesos y resumen de eventos</h3>
      <form className="fila-form" onSubmit={consultarForense}>
        <label>Patente o UID (exacto)<input value={token} onChange={(e) => setToken(e.target.value)} maxLength={40} placeholder="Opcional" /></label>
        <label>Resultado<select value={permitido} onChange={(e) => setPermitido(e.target.value)}>
          <option value="">Todos</option><option value="true">Permitidos</option><option value="false">Rechazados</option>
        </select></label>
        <button className="btn sec" disabled={busy}>Consultar forense</button>
        <button type="button" className="btn sec" disabled={busy} onClick={() => accion(async () => setResumenEv(await request("GET", "/eventos/resumen")), "Resumen de eventos actualizado.")}>Resumen de eventos</button>
      </form>
      {forense && (
        forense.length === 0 ? <p className="vacio">Sin registros forenses para ese filtro.</p> : (
          <ul className="items" style={{ marginTop: 8 }}>
            {forense.slice(0, 20).map((f) => <li key={f.id}><code>{f.token}</code> · {f.punto} · {f.permitido ? "abrió" : "negado"} · {f.motivo} <small>{fh(f.creado)}</small></li>)}
          </ul>
        )
      )}
      {resumenEv && (
        <div style={{ marginTop: 8 }}>
          <p className="nota">Eventos recientes analizados: <b>{resumenEv.total}</b></p>
          <ul className="items">
            {resumenEv.por_tipo.slice(0, 15).map((ev) => <li key={ev.tipo}><b>{ev.tipo}</b>: {ev.cantidad}</li>)}
          </ul>
        </div>
      )}
    </section>
  );
}

export function SeccionAdjuntosIncidencia({ api, request, accion, incidenciaId, busy }) {
  const [lista, setLista] = useState([]);
  const [archivo, setArchivo] = useState(null);
  const [err, setErr] = useState("");
  const seqRef = useRef(0);
  const cargar = async () => {
    const seq = ++seqRef.current;
    try {
      const res = (await request("GET", `/adjuntos/incidencia/${incidenciaId}`)) || [];
      if (seq === seqRef.current) { setLista(res); setErr(""); }
    } catch (e) { if (seq === seqRef.current) setErr(mensajeError(e)); }
  };
  useEffect(() => { setLista([]); cargar(); return () => { seqRef.current++; }; }, [incidenciaId]); // eslint-disable-line react-hooks/exhaustive-deps

  const subir = async (e) => {
    e.preventDefault();
    if (busy) return;
    if (!archivo) { setErr("Elige un archivo PNG, JPG o PDF."); return; }
    if (archivo.size > 2 * 1024 * 1024) { setErr("El archivo supera 2 MiB."); return; }
    const form = e.currentTarget;
    setErr("");
    let b64;
    try {
      b64 = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => {
          const res = String(reader.result || "");
          const idx = res.indexOf(",");
          resolve(idx >= 0 ? res.slice(idx + 1) : res);
        };
        reader.onerror = () => reject(new Error("No se pudo leer el archivo."));
        reader.readAsDataURL(archivo);
      });
    } catch (readErr) {
      setErr(mensajeError(readErr));
      return;
    }
    const r = await accion(async () => {
      const res = await request("POST", `/adjuntos/incidencia/${incidenciaId}`, {
        nombre_archivo: archivo.name,
        mime_type: archivo.type || "application/octet-stream",
        contenido_base64: b64,
      });
      await cargar();
      return res;
    }, "Adjunto subido.");
    if (r) { setArchivo(null); form?.reset(); }
  };

  return (
    <div style={{ marginTop: 12 }}>
      <h4>Adjuntos ({lista.length})</h4>
      {err && <p role="alert" className="aviso err">{err}</p>}
      <form className="fila-form" onSubmit={subir}>
        <label>Subir archivo (PNG/JPG/PDF, máx. 2 MiB)<input type="file" accept=".png,.jpg,.jpeg,.pdf,image/png,image/jpeg,application/pdf" onChange={(e) => setArchivo(e.target.files?.[0] || null)} /></label>
        <button className="btn sec" disabled={busy || !archivo}>Subir adjunto</button>
      </form>
      {lista.length > 0 && (
        <ul className="items">
          {lista.map((a) => (
            <li key={a.id}>
              {a.nombre_archivo} ({a.mime_type})
              {api.descargar && <>{" "}<button type="button" className="mini" disabled={busy} onClick={() => accion(() => api.descargar(`/adjuntos/incidencia/${incidenciaId}/${a.id}/descargar`, a.nombre_archivo), "Adjunto descargado.")}>Descargar</button></>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
