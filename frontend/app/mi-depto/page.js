"use client";
import { useEffect, useState } from "react";
import { client, session } from "../../lib/api";

export default function RetornoPasarela() {
  const [estado, setEstado] = useState({ cargando: true, ok: false, texto: "Confirmando pago…" });

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const token = params.get("token_ws") || params.get("payment_id") || params.get("token") || "";
    const sess = session.get();
    if (!sess || sess.demo) {
      setEstado({ cargando: false, ok: false, texto: "Inicie sesión para consultar el estado de su pago." });
      return;
    }
    if (!token) {
      setEstado({ cargando: false, ok: false, texto: "No se recibió identificador de transacción desde la pasarela." });
      return;
    }
    client(sess)
      .operar("POST", "/pagos/pasarela/confirmar-token", { token })
      .then((r) => {
        if (r.estado === "autorizada") {
          setEstado({ cargando: false, ok: true, texto: `Pago confirmado (${r.orden_compra}).` });
        } else {
          setEstado({ cargando: false, ok: false, texto: `La transacción quedó en estado ${r.estado}.` });
        }
      })
      .catch((e) => setEstado({ cargando: false, ok: false, texto: e.message || "No se pudo confirmar el pago." }));
  }, []);

  return (
    <main className="entrada">
      <section className="entrada-form">
        <h1>Confirmación de pago</h1>
        <p role="status" className={`aviso ${estado.cargando ? "" : estado.ok ? "ok" : "err"}`}>{estado.texto}</p>
        <a className="btn" href="/">Volver a Mi Depto</a>
      </section>
    </main>
  );
}
