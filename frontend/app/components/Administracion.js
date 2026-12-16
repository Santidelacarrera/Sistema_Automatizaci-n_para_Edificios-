import { useEffect, useRef, useState } from "react";
import { erroresRegla, erroresResidente, mensajeError } from "../../lib/validar";

import AjustesAcceso from "./AjustesAcceso";
import PruebaAlcance from "./PruebaAlcance";
import { BannerProximamente, Cargando } from "./ui";

const SECCIONES = [["residentes", "Residentes"], ["tags", "Tags RFID"], ["reglas", "Reglas"], ["acceso", "Acceso"], ["alcance", "Prueba de alcance"]];
const SECCIONES_PROX = new Set(["tags", "acceso", "alcance"]);
const ROLES = { residente: "Residente", admin: "Administrador", conserje: "Conserje" };
const TIPO_REGLA = {
  horario: "Horario permitido",
  max_por_mes: "Máximo por mes",
  bloquear_morosos: "Bloqueo a morosos",
  anticipacion: "Anticipación",
};
const VACIO_RESIDENTE = { nombre: "", rut: "", email: "", telefono: "", unidad_id: "", rol: "residente", activo: true, password: "" };

// Mensaje de estado común a las tres secciones.
function Aviso({ msg }) {
  if (!msg) return null;
  return <p role="status" aria-live={msg.ok ? "polite" : "assertive"} className={`aviso ${msg.ok ? "ok" : "err"}`}>{msg.t}</p>;
}

// Campo con su error debajo (el error también va en aria-describedby para lectores de pantalla).
function Campo({ id, label, error, children, ayuda }) {
  return (
    <div className="campo">
      <label htmlFor={id}>{label}</label>
      {children}
      {ayuda && !error && <span className="ayuda" id={`${id}-ayuda`}>{ayuda}</span>}
      {error && <span className="error-campo" id={`${id}-error`}>{error}</span>}
    </div>
  );
}

function Residentes({ api, data, onChange }) {
  const [lista, setLista] = useState(null);
  const [form, setForm] = useState(VACIO_RESIDENTE);
  const [editando, setEditando] = useState(null); // id del residente en edición
  const [errores, setErrores] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  const cargar = async () => setLista(await api.residentes());
  useEffect(() => { cargar().catch((e) => { setLista([]); setMsg({ ok: false, t: mensajeError(e.detail ?? e.message) }); }); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const editar = (r) => {
    setEditando(r.id); setErrores({}); setMsg(null);
    setForm({ nombre: r.nombre, rut: r.rut, email: r.email, telefono: r.telefono, unidad_id: String(r.unidad_id), rol: r.rol, activo: r.activo, password: "" });
  };
  const [confirmarAnon, setConfirmarAnon] = useState(null);
  const [resetMfaTarget, setResetMfaTarget] = useState(null);
  const [adminPassMfa, setAdminPassMfa] = useState("");
  const mfaDialogRef = useRef(null);
  const anonDialogRef = useRef(null);
  useEffect(() => {
    if (!resetMfaTarget) return undefined;
    mfaDialogRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") { setResetMfaTarget(null); setAdminPassMfa(""); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [resetMfaTarget]);
  useEffect(() => {
    if (!confirmarAnon) return undefined;
    anonDialogRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") setConfirmarAnon(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [confirmarAnon]);
  const ejecutarResetMfa = async (e) => {
    e.preventDefault(); if (busy || !resetMfaTarget || !adminPassMfa) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("POST", `/residentes/${resetMfaTarget.id}/mfa/reset`, { password: adminPassMfa });
      setMsg({ ok: true, t: `Segundo factor (MFA) reseteado para ${resetMfaTarget.nombre}.` });
      setResetMfaTarget(null); setAdminPassMfa("");
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const exportarDatos = async (r) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      const datos = await api.operar("GET", `/residentes/${r.id}/datos-personales`);
      const blob = new Blob([JSON.stringify(datos, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = `datos-residente-${r.id}.json`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setMsg({ ok: true, t: `Datos personales de ${r.nombre} exportados (evento auditado).` });
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const ejecutarAnonimizar = async (r) => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.operar("POST", `/residentes/${r.id}/anonimizar`, {});
      setConfirmarAnon(null); setMsg({ ok: true, t: `Cuenta de ${r.nombre} anonimizada de forma irreversible.` });
      await cargar(); await onChange?.();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const limpiar = () => { setEditando(null); setForm(VACIO_RESIDENTE); setErrores({}); };
  const nuevo = () => { limpiar(); setMsg(null); };
  const set = (k) => (e) => setForm((prev) => ({ ...prev, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));

  const guardar = async (e) => {
    e.preventDefault();
    if (busy) return;
    const err = erroresResidente(form);
    if (form.password && form.password.length < 8) err.password = "La contraseña debe tener al menos 8 caracteres.";
    setErrores(err);
    if (Object.keys(err).length) { setMsg({ ok: false, t: "Revisa los campos marcados." }); return; }
    const cuerpo = { ...form, unidad_id: Number(form.unidad_id) };
    if (!cuerpo.password) delete cuerpo.password;
    if (!editando) delete cuerpo.activo;
    setBusy(true);
    try {
      if (editando) await api.editarResidente(editando, cuerpo);
      else await api.crearResidente(cuerpo);
      setMsg({ ok: true, t: editando ? "Residente actualizado." : "Residente creado. Ya puede entrar con su correo y contraseña." });
      limpiar(); await cargar(); await onChange?.();  // no se borra el mensaje de éxito
    } catch (x) {
      setMsg({ ok: false, t: mensajeError(x) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="admin-seccion">
      <BannerProximamente
        modulo="Stickers vehiculares y tags RFID"
        detalle="El hardware físico de portón queda en pausa para Fase 2. Puedes pre-registrar tags si deseas, mientras comunicaciones, cobranza y portería funcionan al 100 %."
      />
      {lista === null ? <Cargando /> : lista.length === 0 ? (
        <p className="vacio">No hay residentes registrados todavía.</p>
      ) : (
        <table className="tabla">
          <thead><tr><th>Nombre</th><th>RUT</th><th>Depto</th><th>Rol</th><th>Estado</th><th><span className="sr">Acción</span></th></tr></thead>
          <tbody>{lista.map((r) => (
            <tr key={r.id} className={r.activo ? "" : "inactivo"}>
              <td>{r.nombre}</td><td>{r.rut}</td><td className="n">{r.unidad}</td>
              <td>{ROLES[r.rol] || r.rol}</td><td>{r.activo ? "Activo" : "Dado de baja"}</td>
              <td>{r.rol !== "superadmin" && <button type="button" className="mini" disabled={busy} onClick={() => editar(r)} aria-label={`Editar a ${r.nombre}`}>Editar</button>}
                {api.operar && <button type="button" className="mini" disabled={busy} onClick={() => exportarDatos(r)}>Exportar datos</button>}
                {api.operar && r.activo && r.rol !== "superadmin" && (
                  <button type="button" className="mini" disabled={busy} onClick={() => { setResetMfaTarget(r); setAdminPassMfa(""); }}>Resetear MFA</button>
                )}
                {api.operar && r.activo && r.rol !== "superadmin" && (
                  <button type="button" className="mini" disabled={busy} onClick={() => setConfirmarAnon(r)}>Anonimizar</button>
                )}</td>
            </tr>))}</tbody>
        </table>
      )}
      {resetMfaTarget && (
        <form ref={mfaDialogRef} tabIndex={-1} className="aviso" role="dialog" aria-label="Confirmar reseteo de MFA" onSubmit={ejecutarResetMfa}
          onKeyDown={(e) => { if (e.key === "Escape") { setResetMfaTarget(null); setAdminPassMfa(""); } }}>
          <p>Resetear segundo factor (TOTP) de <b>{resetMfaTarget.nombre}</b>. Su sesión actual quedará cerrada.</p>
          <label>Tu contraseña de administrador
            <input type="password" value={adminPassMfa} onChange={(e) => setAdminPassMfa(e.target.value)} required autoComplete="current-password" />
          </label>{" "}
          <button type="submit" className="btn" disabled={busy}>Confirmar reseteo MFA</button>{" "}
          <button type="button" className="btn sec" onClick={() => { setResetMfaTarget(null); setAdminPassMfa(""); }}>Cancelar</button>
        </form>
      )}
      {confirmarAnon && (
        <div ref={anonDialogRef} tabIndex={-1} className="aviso err" role="alertdialog" aria-label="Confirmar anonimización"
          onKeyDown={(e) => { if (e.key === "Escape") setConfirmarAnon(null); }}>
          <p>¿Anonimizar definitivamente a <b>{confirmarAnon.nombre}</b>? Se borrarán sus datos identificables y perderá el acceso. Esta acción no se puede deshacer.</p>
          <button type="button" className="btn peligro" disabled={busy} onClick={() => ejecutarAnonimizar(confirmarAnon)}>Confirmar anonimización</button>{" "}
          <button type="button" className="btn sec" onClick={() => setConfirmarAnon(null)}>Cancelar</button>
        </div>
      )}

      <form className="form-admin" onSubmit={guardar} noValidate aria-labelledby="form-residente">
        <h3 id="form-residente">{editando ? "Editar residente" : "Nuevo residente"}</h3>
        <div className="grilla-form">
          <Campo id="res-nombre" label="Nombre completo" error={errores.nombre}>
            <input id="res-nombre" value={form.nombre} onChange={set("nombre")} aria-invalid={!!errores.nombre} aria-describedby={errores.nombre ? "res-nombre-error" : undefined} /></Campo>
          <Campo id="res-rut" label="RUT" error={errores.rut} ayuda="Con puntos y guion, ej. 12.345.678-5">
            <input id="res-rut" value={form.rut} onChange={set("rut")} aria-invalid={!!errores.rut} aria-describedby={errores.rut ? "res-rut-error" : "res-rut-ayuda"} inputMode="text" /></Campo>
          <Campo id="res-unidad" label="Departamento" error={errores.unidad_id}>
            <select id="res-unidad" value={form.unidad_id} onChange={set("unidad_id")} aria-invalid={!!errores.unidad_id} aria-describedby={errores.unidad_id ? "res-unidad-error" : undefined}>
              <option value="">Elige…</option>
              {data.unidades.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}
            </select></Campo>
          <Campo id="res-email" label="Correo" error={errores.email}>
            <input id="res-email" type="email" value={form.email} onChange={set("email")} aria-invalid={!!errores.email} aria-describedby={errores.email ? "res-email-error" : undefined} /></Campo>
          <Campo id="res-telefono" label="Teléfono WhatsApp" error={errores.telefono} ayuda="Celular de 9 dígitos; se completa con +56">
            <input id="res-telefono" type="tel" value={form.telefono} onChange={set("telefono")} aria-invalid={!!errores.telefono} aria-describedby={errores.telefono ? "res-telefono-error" : "res-telefono-ayuda"} /></Campo>
          <Campo id="res-rol" label="Rol">
            <select id="res-rol" value={form.rol} onChange={set("rol")}>
              {Object.entries(ROLES).map(([k, t]) => <option key={k} value={k}>{t}</option>)}
            </select></Campo>
          <Campo id="res-password" label={editando ? "Nueva contraseña (opcional)" : "Contraseña (opcional)"} error={errores.password}
            ayuda="Sin contraseña no podrá entrar a la app todavía.">
            <input id="res-password" type="password" value={form.password} onChange={set("password")} autoComplete="new-password" aria-invalid={!!errores.password} aria-describedby={errores.password ? "res-password-error" : "res-password-ayuda"} /></Campo>
          {editando && (
            <label className="chk"><input type="checkbox" checked={form.activo} onChange={set("activo")} />Activo (desmarcar para dar de baja)</label>
          )}
        </div>
        <div className="acciones">
          <button className="btn" disabled={busy}>{editando ? "Guardar cambios" : "Crear residente"}</button>
          {editando && <button type="button" className="btn sec" onClick={nuevo}>Cancelar edición</button>}
        </div>
        <Aviso msg={msg} />
      </form>
    </div>
  );
}

function Tags({ api, data, onChange }) {
  const [lista, setLista] = useState(null);
  const [form, setForm] = useState({ unidad_id: "", uid: "", tipo: "vehicular", residente_id: "" });
  const [errores, setErrores] = useState({});
  const [msg, setMsg] = useState(null);
  const [residentes, setResidentes] = useState([]);
  const [busy, setBusy] = useState(false);

  const cargar = async () => setLista(await api.tags());
  useEffect(() => {
    cargar().catch((x) => { setLista([]); setMsg({ ok: false, t: mensajeError(x) }); });
    api.residentes().then(setResidentes).catch((x) => setMsg({ ok: false, t: mensajeError(x) }));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const delDepto = residentes.filter((r) => String(r.unidad_id) === form.unidad_id && r.activo);
  const alta = async (e) => {
    e.preventDefault();
    if (busy) return;
    const err = {};
    const uid = form.uid.trim();
    if (!form.unidad_id) err.unidad_id = "Elige el departamento.";
    const hexPar = /^[0-9A-Fa-f]+$/.test(uid) && uid.length % 2 === 0;
    const epcOk = form.tipo === "vehicular" && hexPar && uid.length >= 12 && uid.length <= 24;
    const rfidOk = form.tipo === "peatonal" && hexPar && uid.length >= 8 && uid.length <= 20;
    if (!epcOk && !rfidOk) {
      err.uid = form.tipo === "vehicular"
        ? "El UID vehicular requiere entre 12 y 24 caracteres hexadecimales pares (o entre 8 y 20 si es peatonal)."
        : "El UID tiene entre 8 y 20 caracteres hexadecimales pares (0-9, A-F). Búscalo en el llavero o en el lector.";
    }
    setErrores(err);
    if (Object.keys(err).length) { setMsg({ ok: false, t: "Revisa los campos marcados." }); return; }
    setBusy(true);
    try {
      await api.crearTag({ unidad_id: Number(form.unidad_id), uid, tipo: form.tipo, residente_id: form.residente_id ? Number(form.residente_id) : null });
      setMsg({ ok: true, t: "Tag registrado." });
      setForm((prev) => ({ ...prev, uid: "", residente_id: "" })); await cargar(); await onChange?.();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const cambiar = async (t, cambios, texto) => {
    if (busy) return;
    setBusy(true);
    try { await api.editarTag(t.id, cambios); setMsg({ ok: true, t: texto }); await cargar(); await onChange?.(); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };

  return (
    <div className="admin-seccion">
      <BannerProximamente
        modulo="Stickers vehiculares y tags RFID"
        detalle="El hardware físico de portón queda en pausa para Fase 2. Puedes pre-registrar tags si deseas, mientras comunicaciones, cobranza y portería funcionan al 100 %."
      />
      {lista === null ? <Cargando /> : lista.length === 0 ? (
        <p className="vacio">No hay tags registrados todavía.</p>
      ) : (
        <table className="tabla">
          <thead><tr><th>UID</th><th>Tipo</th><th>Depto</th><th>Residente</th><th>Estado</th><th><span className="sr">Acciones</span></th></tr></thead>
          <tbody>{lista.map((t) => (
            <tr key={t.id} className={t.activo ? "" : "inactivo"}>
              <td><code>{t.uid}</code></td><td>{t.tipo === "vehicular" ? "Vehicular" : "Peatonal"}</td>
              <td className="n">{t.unidad}</td><td>{t.residente || <span className="sin-pat">Sin asignar</span>}</td>
              <td>{t.activo ? "Activo" : "Desactivado"}</td>
              <td className="acc">
                <button type="button" className="mini" disabled={busy} onClick={() => cambiar(t, { activo: !t.activo }, t.activo ? "Tag desactivado: ya no abre el portón." : "Tag reactivado.")}>
                  {t.activo ? "Desactivar" : "Reactivar"}</button>
                {t.residente_id && <button type="button" className="mini" disabled={busy} onClick={() => cambiar(t, { residente_id: null }, "Tag desvinculado del residente.")}>Desvincular</button>}
              </td>
            </tr>))}</tbody>
        </table>
      )}

      <form className="form-admin" onSubmit={alta} noValidate aria-labelledby="form-tag">
        <h3 id="form-tag">Registrar tag</h3>
        <div className="grilla-form">
          <Campo id="tag-unidad" label="Departamento" error={errores.unidad_id}>
            <select id="tag-unidad" value={form.unidad_id} onChange={(e) => setForm({ ...form, unidad_id: e.target.value, residente_id: "" })} aria-invalid={!!errores.unidad_id} aria-describedby={errores.unidad_id ? "tag-unidad-error" : undefined}>
              <option value="">Elige…</option>
              {data.unidades.map((u) => <option key={u.id} value={u.id}>{u.numero}</option>)}
            </select></Campo>
          <Campo id="tag-uid" label="UID del tag" error={errores.uid} ayuda={form.tipo === "vehicular" ? "EPC-96 (24 hex, ej. E2801170000000000000C401)" : "Hexadecimal, ej. 04A1B2C3"}>
            <input id="tag-uid" maxLength={form.tipo === "vehicular" ? 24 : 20} value={form.uid} onChange={(e) => setForm({ ...form, uid: e.target.value.toUpperCase() })} aria-invalid={!!errores.uid} aria-describedby={errores.uid ? "tag-uid-error" : "tag-uid-ayuda"} /></Campo>
          <Campo id="tag-tipo" label="Tipo">
            <select id="tag-tipo" value={form.tipo} onChange={(e) => setForm({ ...form, tipo: e.target.value })}>
              <option value="vehicular">Vehicular (portón, 10 a 15 m)</option>
              <option value="peatonal">Peatonal (llavero)</option>
            </select></Campo>
          <Campo id="tag-residente" label="Residente (opcional)">
            <select id="tag-residente" value={form.residente_id} onChange={(e) => setForm({ ...form, residente_id: e.target.value })} disabled={!form.unidad_id}>
              <option value="">Sin asignar</option>
              {delDepto.map((r) => <option key={r.id} value={r.id}>{r.nombre}</option>)}
            </select></Campo>
        </div>
        <div className="acciones"><button className="btn" disabled={busy}>Registrar tag</button></div>
        <Aviso msg={msg} />
      </form>
    </div>
  );
}

function formatoParamsRegla(tipo, params) {
  const p = params || {};
  if (tipo === "horario") return `${p.desde || "—"} a ${p.hasta || "—"}`;
  if (tipo === "max_por_mes") return `Máx. ${p.max ?? "—"} al mes`;
  if (tipo === "bloquear_morosos") return `Deuda máx. $${Number(p.deuda_max || 0).toLocaleString("es-CL")}`;
  if (tipo === "anticipacion") {
    const partes = [];
    if (p.min_horas !== undefined && p.min_horas !== null) partes.push(`Mín. ${p.min_horas} h`);
    if (p.max_dias !== undefined && p.max_dias !== null) partes.push(`Máx. ${p.max_dias} d`);
    return partes.join(" · ") || "—";
  }
  return JSON.stringify(p);
}

function Reglas({ api }) {
  const [lista, setLista] = useState(null);
  const [espacios, setEspacios] = useState([]);
  const [form, setForm] = useState({ accion: "", tipo: "horario", desde: "10:00", hasta: "22:00", max: "2", deuda_max: "0", min_horas: "", max_dias: "" });
  const [errores, setErrores] = useState({});
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  const cargar = async () => setLista(await api.reglas());
  useEffect(() => {
    cargar().catch((x) => { setLista([]); setMsg({ ok: false, t: mensajeError(x) }); });
    api.espacios().then((e) => { setEspacios(e); if (e[0]) setForm((f) => ({ ...f, accion: e[0].accion })); }).catch((x) => setMsg({ ok: false, t: mensajeError(x) }));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const params = () => {
    if (form.tipo === "horario") return { desde: form.desde, hasta: form.hasta };
    if (form.tipo === "max_por_mes") return { max: Number(form.max) };
    if (form.tipo === "bloquear_morosos") return { deuda_max: Number(form.deuda_max) };
    const p = {};
    if (form.min_horas !== "") p.min_horas = Number(form.min_horas);
    if (form.max_dias !== "") p.max_dias = Number(form.max_dias);
    return p;
  };
  const alta = async (e) => {
    e.preventDefault();
    if (busy) return;
    const err = erroresRegla({ tipo: form.tipo, params: params() });
    if (!form.accion) err.accion = "Elige el espacio común.";
    setErrores(err);
    if (Object.keys(err).length) { setMsg({ ok: false, t: "Revisa los campos marcados." }); return; }
    setBusy(true);
    try {
      await api.crearRegla({ accion: form.accion, tipo: form.tipo, params: params() });
      setMsg({ ok: true, t: "Regla creada." }); await cargar();
    } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const activar = async (r) => {
    if (busy) return;
    setBusy(true);
    try { await api.editarRegla(r.id, { activa: !r.activa }); setMsg({ ok: true, t: r.activa ? "Regla pausada." : "Regla activada." }); await cargar(); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); }
    finally { setBusy(false); }
  };
  const nombreEspacio = (accion) => espacios.find((e) => e.accion === accion)?.nombre ?? accion;

  return (
    <div className="admin-seccion">
      {lista === null ? <Cargando filas={2} /> : lista.length === 0 ? (
        <p className="vacio">No hay reglas configuradas todavía.</p>
      ) : (
        <table className="tabla">
          <thead><tr><th>Espacio</th><th>Regla</th><th>Detalle</th><th>Estado</th><th><span className="sr">Acción</span></th></tr></thead>
          <tbody>{lista.map((r) => (
            <tr key={r.id} className={r.activa ? "" : "inactivo"}>
              <td>{nombreEspacio(r.accion)}</td><td>{TIPO_REGLA[r.tipo] || r.tipo}</td>
              <td>{formatoParamsRegla(r.tipo, r.params)}</td><td>{r.activa ? "Vigente" : "En pausa"}</td>
              <td><button type="button" className="mini" disabled={busy} onClick={() => activar(r)}>{r.activa ? "Pausar" : "Activar"}</button></td>
            </tr>))}</tbody>
        </table>
      )}

      <form className="form-admin" onSubmit={alta} noValidate aria-labelledby="form-regla">
        <h3 id="form-regla">Nueva regla</h3>
        <div className="grilla-form">
          <Campo id="regla-espacio" label="Espacio común" error={errores.accion}>
            <select id="regla-espacio" value={form.accion} onChange={(e) => setForm({ ...form, accion: e.target.value })} aria-invalid={!!errores.accion} aria-describedby={errores.accion ? "regla-espacio-error" : undefined}>
              {espacios.map((e) => <option key={e.id} value={e.accion}>{e.nombre}</option>)}
            </select></Campo>
          <Campo id="regla-tipo" label="Tipo de regla">
            <select id="regla-tipo" value={form.tipo} onChange={(e) => setForm({ ...form, tipo: e.target.value })}>
              {Object.entries(TIPO_REGLA).map(([k, t]) => <option key={k} value={k}>{t}</option>)}
            </select></Campo>
          {form.tipo === "horario" && (<>
            <Campo id="regla-desde" label="Desde"><input id="regla-desde" type="time" value={form.desde} onChange={(e) => setForm({ ...form, desde: e.target.value })} /></Campo>
            <Campo id="regla-hasta" label="Hasta" error={errores.hasta}><input id="regla-hasta" type="time" value={form.hasta} onChange={(e) => setForm({ ...form, hasta: e.target.value })} aria-invalid={!!errores.hasta} aria-describedby={errores.hasta ? "regla-hasta-error" : undefined} /></Campo>
          </>)}
          {form.tipo === "max_por_mes" && (
            <Campo id="regla-max" label="Máximo de usos por mes" error={errores.max}><input id="regla-max" type="number" min="1" max="31" value={form.max} onChange={(e) => setForm({ ...form, max: e.target.value })} aria-invalid={!!errores.max} aria-describedby={errores.max ? "regla-max-error" : undefined} /></Campo>)}
          {form.tipo === "bloquear_morosos" && (
            <Campo id="regla-deuda" label="Deuda máxima permitida ($)" error={errores.deuda_max} ayuda="0 = sin ninguna deuda"><input id="regla-deuda" type="number" min="0" value={form.deuda_max} onChange={(e) => setForm({ ...form, deuda_max: e.target.value })} aria-invalid={!!errores.deuda_max} aria-describedby={errores.deuda_max ? "regla-deuda-error" : "regla-deuda-ayuda"} /></Campo>)}
          {form.tipo === "anticipacion" && (<>
            <Campo id="regla-min" label="Anticipación mínima (horas)" error={errores.min_horas}><input id="regla-min" type="number" min="0" max="8760" value={form.min_horas} onChange={(e) => setForm({ ...form, min_horas: e.target.value })} aria-invalid={!!errores.min_horas} aria-describedby={errores.min_horas ? "regla-min-error" : undefined} /></Campo>
            <Campo id="regla-max-dias" label="Anticipación máxima (días)" error={errores.max_dias}><input id="regla-max-dias" type="number" min="1" max="365" value={form.max_dias} onChange={(e) => setForm({ ...form, max_dias: e.target.value })} aria-invalid={!!errores.max_dias} aria-describedby={errores.max_dias ? "regla-max-dias-error" : undefined} /></Campo>
          </>)}
        </div>
        <div className="acciones"><button className="btn" disabled={busy}>Crear regla</button></div>
        <Aviso msg={msg} />
      </form>
    </div>
  );
}

function ImportarNomina({ api, onChange }) {
  const [archivo, setArchivo] = useState(null);
  const [res, setRes] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);

  const bajarPlantilla = async () => {
    if (busy) return;
    setBusy(true); setMsg(null);
    try {
      await api.descargar("/nomina/plantilla.csv", "plantilla-nomina.csv");
      setMsg({ ok: true, t: "Plantilla CSV descargada." });
    } catch (e) {
      setMsg({ ok: false, t: mensajeError(e.detail ?? e.message) });
    } finally {
      setBusy(false);
    }
  };

  const ejecutar = async (dryRun) => {
    if (busy || !archivo) return;
    setBusy(true); setMsg(null); setRes(null);
    try {
      const r = await api.importarNomina(archivo, dryRun);
      setRes(r);
      setMsg({
        ok: true,
        t: dryRun
          ? "Simulación completada (no se guardaron cambios)."
          : "Nómina importada correctamente.",
      });
      if (!dryRun) await onChange?.();
    } catch (e) {
      setMsg({ ok: false, t: mensajeError(e.detail ?? e.message) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="admin-seccion">
      <h3>Carga masiva de departamentos y residentes (CSV)</h3>
      <p className="ayuda">
        Importa departamentos, coeficientes (alícuotas), códigos de cobro y residentes de forma idempotente desde un archivo CSV (acepta comas o punto y coma, UTF-8 o Excel Windows-1252).
      </p>
      <div className="acciones">
        <button type="button" className="btn sec" disabled={busy} onClick={bajarPlantilla}>
          Descargar plantilla CSV
        </button>
      </div>
      <div className="form-admin">
        <div className="campo">
          <label htmlFor="csv-nomina">Archivo CSV de nómina</label>
          <input
            id="csv-nomina"
            type="file"
            accept=".csv,text/csv"
            onChange={(e) => { setArchivo(e.target.files?.[0] || null); setRes(null); setMsg(null); }}
          />
          <span className="ayuda">Columnas: numero, coeficiente, estacionamientos, codigo_cobro, nombre, rut, email, telefono, depto.</span>
        </div>
        <div className="acciones">
          <button type="button" className="btn sec" disabled={busy || !archivo} onClick={() => ejecutar(true)}>
            Simular importación
          </button>
          <button type="button" className="btn" disabled={busy || !archivo} onClick={() => ejecutar(false)}>
            Importar nómina
          </button>
        </div>
        <Aviso msg={msg} />
      </div>
      {res && (
        <div className="admin-seccion">
          <ul className="items">
            <li><b>Departamentos creados:</b> {res.unidades_creadas} · <b>actualizados:</b> {res.unidades_actualizadas}</li>
            <li><b>Residentes creados:</b> {res.residentes_creados} · <b>actualizados:</b> {res.residentes_actualizados} · <b>Sin cambios:</b> {res.sin_cambios}</li>
          </ul>
          {res.avisos?.length > 0 && (
            <div role="status" className="aviso">
              <ul>{res.avisos.map((a, i) => <li key={i}>{a}</li>)}</ul>
            </div>
          )}
          {res.errores?.length > 0 && (
            <table className="tabla">
              <thead><tr><th>Línea</th><th>Detalle</th></tr></thead>
              <tbody>{res.errores.map((er, i) => (
                <tr key={i}><td className="n">{er.linea}</td><td>{er.detalle}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}

function Sistema({ api }) {
  const [diag, setDiag] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const cargar = async () => {
    if (busy) return;
    setBusy(true);
    try { setDiag(await api.operar("GET", "/diagnostico")); setErr(""); }
    catch (e) { setErr(mensajeError(e.detail ?? e.message)); }
    finally { setBusy(false); }
  };
  useEffect(() => { cargar(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="admin-seccion">
      <h3>Diagnóstico operativo del edificio</h3>
      <button type="button" className="btn sec" disabled={busy} onClick={cargar}>Actualizar diagnóstico</button>
      {err && <p role="alert" className="aviso err">{err}</p>}
      {!diag && !err && <p role="status">Cargando diagnóstico…</p>}
      {diag && (<>
        <ul className="items">
          <li><b>Base de datos:</b> {diag.base_de_datos} · <b>Cola:</b> {diag.cola?.modo}</li>
          <li><b>Correo SMTP:</b> {diag.correo?.configurado ? `Configurado (${diag.correo.servidor}:${diag.correo.puerto})` : `No configurado — ${diag.correo?.motivo}`}</li>
          <li><b>WhatsApp:</b> {diag.whatsapp?.configurado ? `Configurado (${diag.whatsapp.proveedor})` : `No configurado (${diag.whatsapp?.proveedor})`}</li>
          <li><b>MFA privilegiado:</b> {diag.mfa?.clave_configurada ? "Clave configurada" : "Sin clave Fernet"} · {diag.mfa?.obligatorio ? "Obligatorio" : "Opcional"}</li>
          <li><b>Pasarela de pago:</b> {diag.pasarela?.habilitada ? `${diag.pasarela.proveedor}${diag.pasarela.es_sandbox ? " (sandbox)" : ""}` : "Sin pasarela activa (usa transferencia + cartola)"}</li>
          <li><b>DOCMIND AI:</b> {diag.docmind?.configurado ? "Conectado" : "No configurado"} · <b>Push FCM:</b> {diag.canales_extra?.push_fcm ? "Sí" : "No"} · <b>SMS Twilio:</b> {diag.canales_extra?.sms_twilio ? "Sí" : "No"}</li>
        </ul>
        {diag.advertencias?.length > 0 && (
          <div role="alert" className="aviso err">
            <b>Advertencias de configuración:</b>
            <ul>{diag.advertencias.map((a, i) => <li key={i}>{a}</li>)}</ul>
          </div>
        )}
      </>)}
    </div>
  );
}

export default function Administracion({ api, data, onChange }) {
  const [seccion, setSeccion] = useState("residentes");
  const secciones = api.operar ? [...SECCIONES, ["nomina", "Importar CSV"], ["sistema", "Sistema"]] : SECCIONES;
  return (
    <div className="admin-vista">
      <header className="vista-cab">
        <h2>Administración</h2>
        <p>Residentes, tags RFID y reglas del edificio. Cada cambio queda registrado; los datos dados de baja se conservan.</p>
      </header>
      <nav className="subtabs" aria-label="Sección de administración">
        {secciones.map(([k, t]) => (
          <button key={k} type="button" className={seccion === k ? "tab on" : "tab"} aria-current={seccion === k ? "true" : undefined} onClick={() => setSeccion(k)}>
            {t}{SECCIONES_PROX.has(k) && <span className="pill-prox" aria-hidden="true">Próx.</span>}
          </button>))}
      </nav>
      {seccion === "residentes" && <Residentes api={api} data={data} onChange={onChange} />}
      {seccion === "tags" && <Tags api={api} data={data} onChange={onChange} />}
      {seccion === "reglas" && <Reglas api={api} />}
      {seccion === "acceso" && <AjustesAcceso api={api} />}
      {seccion === "alcance" && <PruebaAlcance api={api} />}
      {seccion === "nomina" && api.operar && <ImportarNomina api={api} onChange={onChange} />}
      {seccion === "sistema" && api.operar && <Sistema api={api} />}
    </div>
  );
}
