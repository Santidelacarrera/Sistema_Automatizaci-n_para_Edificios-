"use client";
import { useState } from "react";
import { clp } from "../../lib/api";
import { mensajeError } from "../../lib/validar";
import { Cargando, Confirmar, Estado, fh, useLista } from "./ui";
import Icono from "./Icono";

const CAT = { aviso: "Aviso", mantencion: "Mantención", asamblea: "Asamblea", urgente: "Urgente" };
const TRANSPORTISTAS = ["Chilexpress", "Mercado Libre", "Correos de Chile", "Starken", "Blue Express"];

export function Encomiendas({ api, data, onChange }) {
  const [lista, recargar, err] = useLista(() => api.encomiendas(), [api.encomiendas]);
  const [f, setF] = useState({ unidad_id: "", transportista: "", descripcion: "" });
  const [msg, setMsg] = useState(null);
  const [entregando, setEntregando] = useState(null);
  const [quien, setQuien] = useState("");
  const [busy, setBusy] = useState(false);

  const registrar = async (e) => {
    e.preventDefault(); if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.recibirEncomienda({ ...f, unidad_id: Number(f.unidad_id) });
      setF({ unidad_id: "", transportista: "", descripcion: "" });
      setMsg({ ok: true, t: "Encomienda registrada. El residente recibe el aviso." }); await recargar(); onChange?.();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const entregar = async () => {
    if (busy) return;
    setBusy(true);
    try {
      await api.entregarEncomienda(entregando, quien.trim());
      setMsg({ ok: true, t: "Entrega registrada con fecha y hora." }); setEntregando(null); setQuien(""); await recargar(); onChange?.();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const pendientes = (lista || []).filter((x) => x.estado === "pendiente").length;

  return (
    <section aria-labelledby="h-enc">
      <h3 id="h-enc">Encomiendas{lista ? <span className="cuenta">{pendientes} por retirar</span> : null}</h3>
      <form className="fila-form" onSubmit={registrar}>
        <label>Departamento
          <select value={f.unidad_id} onChange={(e) => setF({ ...f, unidad_id: e.target.value })} required>
            <option value="">Elegir</option>
            {data.unidades.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}
          </select></label>
        <label>Transportista
          <input list="transportistas" value={f.transportista} onChange={(e) => setF({ ...f, transportista: e.target.value })} maxLength={60} autoComplete="off" />
          <datalist id="transportistas">{TRANSPORTISTAS.map((t) => <option key={t} value={t} />)}</datalist></label>
        <label className="ancho">Detalle
          <input value={f.descripcion} onChange={(e) => setF({ ...f, descripcion: e.target.value })} maxLength={200} placeholder="Caja mediana, sobre, bulto grande…" /></label>
        <button className="btn" disabled={!f.unidad_id || busy}>Registrar encomienda</button>
      </form>
      <Estado msg={msg} />{err && <Estado msg={{ ok: false, t: err }} />}
      {!lista ? <Cargando /> : lista.length === 0 ? (
        <p className="vacio">Aún no hay encomiendas. Al registrar la primera, el residente la ve en su portal y recibe un WhatsApp.</p>
      ) : (
        <table className="tabla">
          <thead><tr><th>Depto</th><th>Paquete</th><th>Llegó</th><th>Estado</th><th><span className="solo-lector">Acciones</span></th></tr></thead>
          <tbody>{lista.map((e) => (
            <tr key={e.id} className={e.estado === "entregada" ? "hecho" : ""}>
              <td className="num">{e.unidad}</td>
              <td><span className="con-icono"><Icono n="paquete" />{e.transportista || "Sin transportista"}</span>{e.descripcion ? <small>{e.descripcion}</small> : null}</td>
              <td>{fh(e.recibida_at)}</td>
              <td>{e.estado === "entregada" ? <>Retiró {e.retirada_por}<small>{fh(e.entregada_at)}</small></> : "Por retirar"}</td>
              <td className="acc">{e.estado === "pendiente" && entregando !== e.id && <button type="button" className="mini" disabled={busy} onClick={() => { setEntregando(e.id); setQuien(""); setMsg(null); }}>Entregar</button>}</td>
            </tr>))}</tbody>
        </table>)}
      {entregando && (
        <Confirmar pregunta="Quien firma el retiro:" etiqueta="Confirmar entrega" deshabilitado={quien.trim().length < 2 || busy}
          onConfirmar={entregar} onCancelar={() => setEntregando(null)}>
          <input aria-label="Nombre de quien retira" value={quien} onChange={(e) => setQuien(e.target.value)} maxLength={120} autoFocus />
        </Confirmar>)}
    </section>
  );
}

export function Comunicados({ api }) {
  const [lista, recargar, err] = useLista(() => api.comunicados(), [api.comunicados]);
  const vacio = { titulo: "", cuerpo: "", categoria: "aviso", fijado: false };
  const [f, setF] = useState(vacio);
  const [msg, setMsg] = useState(null);
  const [retirando, setRetirando] = useState(null);
  const [busy, setBusy] = useState(false);
  const [ft, setFt] = useState({ torre: "", titulo: "", cuerpo: "" });

  const publicar = async (e) => {
    e.preventDefault(); if (busy) return;
    const titulo = f.titulo.trim();
    const cuerpo = f.cuerpo.trim();
    if (titulo.length < 3 || !cuerpo) {
      setMsg({ ok: false, t: "Escribe un título (mínimo 3 caracteres) y el mensaje." });
      return;
    }
    setBusy(true); setMsg(null);
    try { await api.publicarComunicado({ ...f, titulo, cuerpo }); setF(vacio); setMsg({ ok: true, t: "Comunicado publicado en el muro." }); await recargar(); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const fijar = async (c) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try { await api.editarComunicado(c.id, { fijado: !c.fijado }); await recargar(); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const retirar = async () => {
    if (busy || !retirando) return;
    setBusy(true); setMsg(null);
    try { await api.retirarComunicado(retirando.id); setRetirando(null); await recargar(); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  return (
    <section aria-labelledby="h-com">
      <h3 id="h-com">Comunicados</h3>
      <form className="fila-form" onSubmit={publicar}>
        <label className="ancho">Título<input value={f.titulo} onChange={(e) => setF({ ...f, titulo: e.target.value })} minLength={3} maxLength={160} required /></label>
        <label>Tipo
          <select value={f.categoria} onChange={(e) => setF({ ...f, categoria: e.target.value })}>
            {Object.entries(CAT).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
        <label className="completo">Mensaje<textarea value={f.cuerpo} onChange={(e) => setF({ ...f, cuerpo: e.target.value })} maxLength={4000} rows={3} required /></label>
        <label className="chk"><input type="checkbox" checked={f.fijado} onChange={(e) => setF({ ...f, fijado: e.target.checked })} />Mantener arriba del muro</label>
        <button className="btn" disabled={busy}>Publicar comunicado</button>
      </form>
      {api.operar && (
        <details style={{ margin: "0.75rem 0" }}>
          <summary>Enviar comunicado segmentado por torre</summary>
          <form className="fila-form" style={{ marginTop: "0.5rem" }} onSubmit={async (e) => {
            e.preventDefault(); if (busy) return;
            setBusy(true); setMsg(null);
            try {
              const r = await api.operar("POST", "/comunicados-torre", {
                torre: ft.torre.trim(), titulo: ft.titulo.trim(), cuerpo: ft.cuerpo.trim(),
              });
              setFt({ torre: "", titulo: "", cuerpo: "" });
              setMsg({ ok: true, t: `Comunicado enviado a Torre ${r.torre} (${r.notificados} residente(s)).` });
              await recargar();
            } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
            finally { setBusy(false); }
          }}>
            <label>Torre destino<input value={ft.torre} onChange={(e) => setFt({ ...ft, torre: e.target.value })} maxLength={40} required /></label>
            <label className="ancho">Asunto por torre<input value={ft.titulo} onChange={(e) => setFt({ ...ft, titulo: e.target.value })} minLength={3} maxLength={140} required /></label>
            <label className="completo">Contenido por torre<textarea value={ft.cuerpo} onChange={(e) => setFt({ ...ft, cuerpo: e.target.value })} maxLength={4000} rows={2} required /></label>
            <button className="btn sec" disabled={busy}>Enviar a torre</button>
          </form>
        </details>
      )}
      <Estado msg={msg} />{err && <Estado msg={{ ok: false, t: err }} />}
      {!lista ? <Cargando /> : lista.length === 0 ? (
        <p className="vacio">El muro está vacío. Publica cortes de agua, mantenciones o citaciones a asamblea y los residentes los leen en Mi depto.</p>
      ) : (
        <ul className="items">{lista.map((c) => (
          <li key={c.id}>
            <div className="items-cab">
              <b>{c.fijado ? <Icono n="fijar" titulo="Fijado" /> : null} {c.titulo}</b>
              <span className={`etq etq-${c.categoria}`}>{CAT[c.categoria]}</span>
              <time dateTime={c.publicado_at}>{fh(c.publicado_at)}</time>
            </div>
            <p>{c.cuerpo}</p>
            <div className="acc">
              <button type="button" className="mini" disabled={busy} onClick={() => fijar(c)}>{c.fijado ? "Quitar de arriba" : "Mantener arriba"}</button>
              <button type="button" className="mini" disabled={busy} onClick={() => setRetirando(c)}>Retirar</button>
            </div>
          </li>))}</ul>)}
      {retirando && <Confirmar pregunta={`¿Retirar «${retirando.titulo}» del muro?`} etiqueta="Retirar comunicado" peligro deshabilitado={busy} onConfirmar={retirar} onCancelar={() => setRetirando(null)} />}
    </section>
  );
}

export function AvisosPago({ api, onChange }) {
  const [lista, recargar, err] = useLista(() => api.avisosPago(), [api.avisosPago]);
  const [msg, setMsg] = useState(null);
  const [rechazando, setRechazando] = useState(null);
  const [motivo, setMotivo] = useState("");
  const [busy, setBusy] = useState(false);

  const resolver = async (a, aprobar) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api.resolverAviso(a.id, aprobar, aprobar ? "" : motivo.trim());
      setMsg({ ok: true, t: !aprobar ? "Aviso rechazado; el residente verá el motivo."
        : r.ya_conciliado ? `La cartola ya había abonado ${clp(a.monto)} al depto ${a.unidad}; no se abonó de nuevo.` : `Se abonaron ${clp(a.monto)} al depto ${a.unidad}.` });
      setRechazando(null); setMotivo(""); await recargar(); onChange?.();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  return (
    <section aria-labelledby="h-av">
      <h3 id="h-av">Transferencias avisadas por residentes</h3>
      <Estado msg={msg} />{err && <Estado msg={{ ok: false, t: err }} />}
      {!lista ? <Cargando /> : lista.length === 0 ? (
        <p className="vacio">Ningún residente ha avisado una transferencia. Cuando lo hagan, aparecerá aquí para aprobarla.</p>
      ) : (
        <table className="tabla">
          <thead><tr><th>Depto</th><th className="der">Monto</th><th>Banco y operación</th><th>Estado</th><th><span className="solo-lector">Acciones</span></th></tr></thead>
          <tbody>{lista.map((a) => (
            <tr key={a.id} className={a.estado !== "pendiente" ? "hecho" : ""}>
              <td className="num">{a.unidad}</td><td className="der">{clp(a.monto)}</td>
              <td>{a.banco}<small>Operación {a.nro_operacion}</small></td>
              <td>{{ pendiente: "Por revisar", aprobado: "Aprobado", rechazado: "Rechazado" }[a.estado]}{a.motivo ? <small>{a.motivo}</small> : null}</td>
              <td className="acc">{a.estado === "pendiente" && (<>
                <button type="button" className="mini" disabled={busy} onClick={() => resolver(a, true)}>Aprobar y abonar</button>
                <button type="button" className="mini" disabled={busy} onClick={() => { setRechazando(a); setMotivo(""); }}>Rechazar</button></>)}</td>
            </tr>))}</tbody>
        </table>)}
      {rechazando && (
        <Confirmar pregunta={`Rechazar el aviso del depto ${rechazando.unidad}. Motivo:`} etiqueta="Rechazar aviso" peligro
          deshabilitado={!motivo.trim() || busy} onConfirmar={() => resolver(rechazando, false)} onCancelar={() => setRechazando(null)}>
          <input aria-label="Motivo del rechazo" value={motivo} onChange={(e) => setMotivo(e.target.value)} maxLength={200} autoFocus />
        </Confirmar>)}
    </section>
  );
}

export function Espacios({ api }) {
  const [lista, recargar, err] = useLista(() => api.espacios(), [api.espacios]);
  const [edit, setEdit] = useState(null);
  const [bloqueoEsp, setBloqueoEsp] = useState(null);
  const [bloqueos, setBloqueos] = useState([]);
  const [nb, setNb] = useState({ desde: "", hasta: "", motivo: "" });
  const [stats, setStats] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const guardar = async (e) => {
    e.preventDefault(); if (busy || !edit) return;
    setBusy(true); setMsg(null);
    try {
      await api.editarEspacio(edit.id, { tarifa: Number(edit.tarifa), garantia: Number(edit.garantia || 0), aforo: Number(edit.aforo) });
      setMsg({ ok: true, t: `${edit.nombre}: garantía, tarifa y aforo guardados.` }); setEdit(null); await recargar();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const abrirBloqueos = async (e) => {
    if (busy) return;
    setBusy(true); setEdit(null); setBloqueoEsp(e); setBloqueos([]); setMsg(null);
    try { setBloqueos(await api.operar("GET", `/espacios-comunes/${e.id}/bloqueos`)); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const crearBloqueo = async (ev) => {
    ev.preventDefault(); if (busy || !bloqueoEsp) return;
    if (!nb.motivo.trim()) { setMsg({ ok: false, t: "Escribe el motivo del bloqueo." }); return; }
    if (nb.desde && nb.hasta && nb.hasta <= nb.desde) { setMsg({ ok: false, t: "El término del bloqueo debe ser posterior al inicio." }); return; }
    setBusy(true); setMsg(null);
    try {
      await api.operar("POST", `/espacios-comunes/${bloqueoEsp.id}/bloqueos`, { ...nb, motivo: nb.motivo.trim() });
      setNb({ desde: "", hasta: "", motivo: "" });
      setMsg({ ok: true, t: "Bloqueo por mantención registrado." });
      setBloqueos(await api.operar("GET", `/espacios-comunes/${bloqueoEsp.id}/bloqueos`));
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const eliminarBloqueo = async (id) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("DELETE", `/espacios-comunes/bloqueos/${id}`);
      setBloqueos((b) => b.filter((x) => x.id !== id));
      setMsg({ ok: true, t: "Bloqueo eliminado." });
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  return (
    <section aria-labelledby="h-esp">
      <h3 id="h-esp">Espacios comunes</h3>
      {api.operar && (
        <p><button type="button" className="btn sec" disabled={busy} onClick={async () => {
          if (busy) return;
          setBusy(true); setMsg(null);
          try { setStats(await api.operar("GET", "/espacios-comunes/estadisticas")); }
          catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
          finally { setBusy(false); }
        }}>Ver estadísticas de uso</button></p>
      )}
      {stats && (
        <ul className="items compacta" style={{ marginBottom: "0.75rem" }}>
          {stats.map((s) => (
            <li key={s.espacio_id}><b>{s.nombre}</b>: {s.total_reservas} reserva(s) ({s.confirmadas} confirmada(s), {s.canceladas} cancelada(s)) · Recaudación est.: {clp(s.recaudacion_estimada)}</li>
          ))}
        </ul>
      )}
      <Estado msg={msg} />{err && <Estado msg={{ ok: false, t: err }} />}
      {!lista ? <Cargando filas={2} /> : lista.length === 0 ? <p className="vacio">No hay espacios comunes configurados.</p> : (
        <table className="tabla">
          <thead><tr><th>Espacio</th><th className="der">Tarifa de uso</th><th className="der">Garantía</th><th className="der">Aforo</th><th><span className="solo-lector">Acciones</span></th></tr></thead>
          <tbody>{lista.map((e) => (
            <tr key={e.id}><td>{e.nombre}</td><td className="der">{e.tarifa ? clp(e.tarifa) : "Sin costo"}</td>
              <td className="der">{e.garantia ? clp(e.garantia) : "Sin garantía"}</td>
              <td className="der">{e.aforo ? `${e.aforo} personas` : "Sin límite"}</td>
              <td className="acc"><button type="button" className="mini" disabled={busy} onClick={() => { setBloqueoEsp(null); setEdit({ ...e, garantia: e.garantia ?? 0 }); setMsg(null); }}>Editar</button>
                {api.operar && <button type="button" className="mini" disabled={busy} onClick={() => abrirBloqueos(e)}>Bloqueos</button>}</td></tr>))}</tbody>
        </table>)}
      {edit && (
        <form className="fila-form" onSubmit={guardar}>
          <b className="fila-titulo">{edit.nombre}</b>
          <label>Tarifa de uso (CLP)<input type="number" min="0" step="500" value={edit.tarifa} onChange={(e) => setEdit({ ...edit, tarifa: e.target.value })} required /></label>
          <label>Garantía (CLP)<input type="number" min="0" step="500" value={edit.garantia ?? 0} onChange={(e) => setEdit({ ...edit, garantia: e.target.value })} required /></label>
          <label>Aforo (0 = sin límite)<input type="number" min="0" max="1000" value={edit.aforo} onChange={(e) => setEdit({ ...edit, aforo: e.target.value })} required /></label>
          <button className="btn" disabled={busy}>Guardar</button>
          <button type="button" className="btn sec" onClick={() => setEdit(null)}>Cancelar</button>
        </form>)}
      {bloqueoEsp && (
        <div className="gestion-card" style={{ marginTop: "0.75rem" }}>
          <h4>Bloqueos de mantención: {bloqueoEsp.nombre}</h4>
          <form className="fila-form" onSubmit={crearBloqueo}>
            <label>Inicio bloqueo<input type="datetime-local" value={nb.desde} onChange={(e) => setNb({ ...nb, desde: e.target.value })} required /></label>
            <label>Fin bloqueo<input type="datetime-local" value={nb.hasta} min={nb.desde} onChange={(e) => setNb({ ...nb, hasta: e.target.value })} required /></label>
            <label className="ancho">Motivo bloqueo<input value={nb.motivo} onChange={(e) => setNb({ ...nb, motivo: e.target.value })} maxLength={180} required /></label>
            <button className="btn" disabled={busy}>Bloquear horario</button>
            <button type="button" className="btn sec" onClick={() => setBloqueoEsp(null)}>Cerrar bloqueos</button>
          </form>
          {bloqueos.length === 0 ? <p className="vacio">Sin bloqueos programados.</p> : (
            <ul className="items compacta">
              {bloqueos.map((b) => <li key={b.id}>{fh(b.desde)} — {fh(b.hasta)} · {b.motivo} <button type="button" className="mini" disabled={busy} onClick={() => eliminarBloqueo(b.id)}>Eliminar bloqueo</button></li>)}
            </ul>
          )}
        </div>)}
      <p className="nota">La tarifa se carga sola al gasto común de quien reserva. El horario permitido se define en Administración, en Reglas.</p>
    </section>
  );
}

export function LibroPorteria({ api, data }) {
  const [lista, recargar, err] = useLista(() => api.operar("GET", "/porteria/ingresos?limit=50"), [api.operar]);
  const [filtroTipo, setFiltroTipo] = useState("");
  const vacio = { tipo: "delivery", nombre: "", empresa: "", rut: "", unidad_id: "", motivo: "" };
  const [f, setF] = useState(vacio);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  const registrar = async (e) => {
    e.preventDefault(); if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("POST", "/porteria/ingresos", {
        ...f, unidad_id: f.unidad_id ? Number(f.unidad_id) : null,
      });
      setF(vacio); setMsg({ ok: true, t: "Ingreso registrado en el libro de portería." });
      await recargar();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  const marcarSalida = async (id) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("POST", `/porteria/ingresos/${id}/salida`, {});
      setMsg({ ok: true, t: "Salida registrada." }); await recargar();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  const numDepto = (uid) => data.unidades.find((u) => u.id === uid)?.numero || "Áreas comunes";
  const visibles = (lista || []).filter((r) => !filtroTipo || r.tipo === filtroTipo);

  return (
    <section aria-labelledby="h-port">
      <h3 id="h-port">Libro de portería (proveedores, trabajadores y delivery)</h3>
      <form className="fila-form" onSubmit={registrar}>
        <label>Tipo de ingreso
          <select value={f.tipo} onChange={(e) => setF({ ...f, tipo: e.target.value })}>
            <option value="delivery">Delivery / Reparto</option>
            <option value="proveedor">Proveedor técnico</option>
            <option value="trabajador">Trabajador / Contratista</option>
          </select>
        </label>
        <label>Nombre completo<input value={f.nombre} onChange={(e) => setF({ ...f, nombre: e.target.value })} minLength={2} maxLength={120} required /></label>
        <label>Empresa / reparto<input value={f.empresa} onChange={(e) => setF({ ...f, empresa: e.target.value })} maxLength={120} /></label>
        <label>RUT (opcional)<input value={f.rut} onChange={(e) => setF({ ...f, rut: e.target.value })} maxLength={20} /></label>
        <label>Departamento destino (opcional)
          <select value={f.unidad_id} onChange={(e) => setF({ ...f, unidad_id: e.target.value })}>
            <option value="">Áreas comunes / Administración</option>
            {data.unidades.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}
          </select>
        </label>
        <label className="ancho">Motivo de visita<input value={f.motivo} onChange={(e) => setF({ ...f, motivo: e.target.value })} maxLength={200} /></label>
        <button className="btn" disabled={busy}>Registrar ingreso</button>
      </form>
      <div className="fila-form" style={{ marginTop: "0.5rem" }}>
        <label>Filtrar por tipo
          <select aria-label="Filtrar ingresos por tipo" value={filtroTipo} onChange={(e) => setFiltroTipo(e.target.value)}>
            <option value="">Todos</option>
            <option value="delivery">Delivery</option>
            <option value="proveedor">Proveedor</option>
            <option value="trabajador">Trabajador</option>
          </select>
        </label>
      </div>
      <Estado msg={msg} />{err && <Estado msg={{ ok: false, t: err }} />}
      {!lista ? <Cargando /> : visibles.length === 0 ? (
        <p className="vacio">{lista.length > 0 ? "No hay ingresos de ese tipo." : "No hay ingresos de portería registrados todavía."}</p>
      ) : (
        <table className="tabla">
          <thead><tr><th>Tipo</th><th>Persona / Empresa</th><th>Destino</th><th>Entrada</th><th>Salida</th><th><span className="solo-lector">Acciones</span></th></tr></thead>
          <tbody>{visibles.map((r) => (
            <tr key={r.id} className={r.salida ? "hecho" : ""}>
              <td>{r.tipo}</td>
              <td><b>{r.nombre}</b>{r.empresa ? <small>{r.empresa}</small> : null}</td>
              <td className="num">{r.unidad_id ? numDepto(r.unidad_id) : "Común"}</td>
              <td>{fh(r.entrada)}</td>
              <td>{r.salida ? fh(r.salida) : "En edificio"}</td>
              <td className="acc">{!r.salida && <button type="button" className="mini" disabled={busy} onClick={() => marcarSalida(r.id)}>Marcar salida</button>}</td>
            </tr>))}</tbody>
        </table>
      )}
    </section>
  );
}

export default function Comunidad({ api, data, esAdmin, onChange }) {
  return (
    <div className="seccion-vista">
      <header className="vista-cab"><h2>Conserjería</h2>
        <p>{esAdmin ? "Paquetes de recepción, libro de portería, avisos oficiales, transferencias que informan los residentes y espacios comunes." : "Registro y entrega de paquetes y control de portería."}</p></header>
      <Encomiendas api={api} data={data} onChange={onChange} />
      {api.operar && <LibroPorteria api={api} data={data} />}
      {esAdmin && <Comunicados api={api} />}
      {esAdmin && <AvisosPago api={api} onChange={onChange} />}
      {esAdmin && <Espacios api={api} />}
    </div>
  );
}
