import { clp } from "../../lib/api";
import { mensajeError } from "../../lib/validar";
import { useEffect, useRef, useState } from "react";

// Vista del superadmin: un renglón por edificio con su estado de cobranza. "Abrir" cambia el edificio activo.
export default function Edificios({ lista, activo, onAbrir, error, onCrear, onEditar }) {
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const [confirmar, setConfirmar] = useState(null);
  const confirmarRef = useRef(null);
  useEffect(() => {
    if (!confirmar) return undefined;
    confirmarRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") setConfirmar(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [confirmar]);
  const crear = async (e) => {
    e.preventDefault();
    if (busy) return;
    const form = e.currentTarget; const data = Object.fromEntries(new FormData(form));
    setBusy(true); setMsg(null);
    try { await onCrear({ ...data, cupos_visitas: Number(data.cupos_visitas) }); form.reset(); setMsg({ ok: true, t: "Edificio creado. Ábralo para registrar unidades y residentes." }); }
    catch (x) { setMsg({ ok: false, t: mensajeError(x) }); } finally { setBusy(false); }
  };
  return (
    <div className="edificios-vista">
      <header className="vista-cab">
        <h2>Edificios</h2>
        <p>Cada edificio tiene sus propios residentes, accesos y cobranza. Abra uno para trabajar en él.</p>
      </header>
      {error && <p role="alert" className="aviso err">{error}</p>}
      {onCrear && <form className="fila-form" onSubmit={crear}>
        <label>Identificador<input name="id" pattern="[a-z0-9][a-z0-9_-]{1,39}" title="Minúsculas, números, guion y guion bajo (2 a 40 caracteres)" required /></label>
        <label>Nombre del edificio<input name="nombre" minLength={2} maxLength={120} required /></label>
        <label>Cupos de visitas<input name="cupos_visitas" type="number" min="0" max="10000" defaultValue="6" required /></label>
        <button className="btn" disabled={busy}>Crear edificio</button>
      </form>}
      {msg && <p role={msg.ok ? "status" : "alert"} className={`aviso ${msg.ok ? "ok" : "err"}`}>{msg.t}</p>}
      {confirmar && <div ref={confirmarRef} tabIndex={-1} className="confirmar" role="alertdialog" aria-label="Confirmar suspensión" onKeyDown={(e) => { if (e.key === "Escape") setConfirmar(null); }}><p>Suspender {confirmar.nombre} impedirá el acceso a sus usuarios y lectores.</p>
        <button type="button" className="btn peligro" disabled={busy} onClick={async () => { if (busy) return; setBusy(true); try { await onEditar(confirmar.id, { activo: false }); setConfirmar(null); } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); } finally { setBusy(false); } }}>Confirmar suspensión</button>
        <button type="button" className="btn sec" onClick={() => setConfirmar(null)}>Cancelar</button></div>}
      {!error && lista.length === 0 && <p className="vacio">Cargando edificios…</p>}
      {lista.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Edificio</th><th>Estado</th><th className="der">Departamentos</th><th className="der">Residentes</th><th className="der">Deuda total</th><th><span className="sr">Acción</span></th></tr></thead>
          <tbody>{lista.map((e) => (
            <tr key={e.id}>
              <td><b>{e.nombre}</b> <code>{e.id}</code></td>
              <td>{e.activo ? "Activo" : "Suspendido"}</td>
              <td className="der">{e.unidades}</td><td className="der">{e.residentes}</td>
              <td className="der">{clp(e.deuda_total)}</td>
              <td><button type="button" className="mini" onClick={() => onAbrir(e.id)} aria-label={`Abrir ${e.nombre}`}>{e.id === activo ? "Abierto" : "Abrir"}</button>
                {onEditar && <button type="button" className="mini" disabled={busy} onClick={async () => {
                  if (e.activo) { setConfirmar(e); return; }
                  if (busy) return;
                  setBusy(true); try { await onEditar(e.id, { activo: true }); } catch (x) { setMsg({ ok: false, t: mensajeError(x) }); } finally { setBusy(false); }
                }}>{e.activo ? "Suspender" : "Activar"}</button>}</td>
            </tr>))}</tbody>
        </table>
      )}
    </div>
  );
}
