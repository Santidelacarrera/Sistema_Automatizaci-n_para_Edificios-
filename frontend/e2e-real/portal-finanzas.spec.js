const fs = require("fs");
const { test, expect } = require("@playwright/test");
const AxeBuilder = require("@axe-core/playwright").default;

const API = process.env.E2E_API || "http://localhost:8000";
const ED = process.env.E2E_EDIFICIO || "e2e_a";
const PASS = process.env.E2E_PASSWORD;

test.skip(!PASS || !API, "Ejecutar con scripts/e2e_local.py");

async function entrar(page, email = "admin@e2e.cl") {
  await page.goto("/");
  await page.getByLabel("Edificio", { exact: true }).fill(ED);
  await page.getByLabel("Correo", { exact: true }).fill(email);
  await page.getByLabel("Contraseña", { exact: true }).fill(PASS);
  await page.getByRole("button", { name: "Entrar", exact: true }).click();
}

function localISO(diasMas, hhmm) {
  const d = new Date(Date.now() + diasMas * 86400000);
  const f = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return hhmm ? `${f}T${hhmm}` : f;
}

test("portal Mi Depto <-> Conserjería: encomienda, comunicado, visita QR, reserva y axe-core", async ({ page, browser }) => {
  // 1. Admin registra encomienda para 102 y publica comunicado
  await entrar(page);
  await page.getByRole("button", { name: "Conserjería", exact: true }).click();
  const secEnc = page.locator('section[aria-labelledby="h-enc"]');
  await secEnc.getByLabel("Departamento").selectOption({ label: "102" });
  await secEnc.getByLabel("Transportista").fill("Blue Express");
  await secEnc.getByLabel("Detalle").fill("Caja libros E2E");
  await secEnc.getByRole("button", { name: "Registrar encomienda" }).click();
  await expect(secEnc.getByRole("status").first()).toContainText("Encomienda registrada");

  const secCom = page.locator('section[aria-labelledby="h-com"]');
  await secCom.getByLabel("Título").fill("Mantención bomba E2E");
  await secCom.getByLabel("Mensaje").fill("Corte programado el domingo entre 10 y 12 h.");
  await secCom.getByRole("button", { name: "Publicar comunicado" }).click();
  await expect(secCom.getByRole("status").first()).toContainText("Comunicado publicado");

  // 2. Residente (102) entra a Mi Depto, verifica encomienda/comunicado, crea visita QR, reserva espacio y pasa axe-core
  const resCtx = await browser.newContext();
  const resPage = await resCtx.newPage();
  try {
    await entrar(resPage, "residente@e2e.cl");
    await expect(resPage.getByRole("heading", { name: "Mi depto" })).toBeVisible();
    await expect(resPage.locator('section[aria-labelledby="h-paq"]')).toContainText("Blue Express");
    await expect(resPage.locator('section[aria-labelledby="h-muro"]')).toContainText("Mantención bomba E2E");

    const secVis = resPage.locator('section[aria-labelledby="h-vis"]');
    await secVis.getByLabel("Nombre de la visita").fill("Visita Portal E2E");
    await secVis.getByLabel("Desde").fill(localISO(1, "15:00"));
    await secVis.getByLabel("Hasta").fill(localISO(1, "17:00"));
    await secVis.getByRole("button", { name: "Crear pase" }).click();
    await expect(secVis.getByRole("status").first()).toContainText("Pase creado");
    await secVis.locator("li", { hasText: "Visita Portal E2E" }).getByRole("button", { name: "Ver código QR" }).click();
    const qrImg = secVis.getByRole("img", { name: "Código QR del pase de Visita Portal E2E" });
    await expect(qrImg).toBeVisible();
    expect(await qrImg.evaluate((img) => img.naturalWidth)).toBeGreaterThan(50);

    const secRes = resPage.locator('section[aria-labelledby="h-res"]');
    await expect(secRes.getByRole("heading", { name: "Reservar un espacio común" })).toBeVisible();
    await secRes.getByLabel("Espacio").selectOption({ label: "Quincho" });
    await secRes.getByLabel("Día").fill(localISO(7));
    await secRes.getByLabel("Desde").fill("14:00");
    await secRes.getByLabel("Hasta").fill("16:00");
    await secRes.getByLabel("Personas").fill("4");
    await secRes.getByRole("button", { name: "Reservar", exact: true }).click();
    await expect(secRes.getByRole("status").first()).toContainText("Reserva confirmada");

    const axe = await new AxeBuilder({ page: resPage }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(axe.violations.filter((v) => ["serious", "critical"].includes(v.impact))).toEqual([]);

    // 3. Admin entrega la encomienda y retira el comunicado; residente deja de ver la encomienda pendiente
    await secEnc.locator("tr", { hasText: "Blue Express" }).getByRole("button", { name: "Entregar" }).click();
    await secEnc.getByLabel("Nombre de quien retira").fill("Residente 102");
    await secEnc.getByRole("button", { name: "Confirmar entrega" }).click();
    await expect(secEnc.getByText("Retiró Residente 102")).toBeVisible();

    await secCom.locator("li", { hasText: "Mantención bomba E2E" }).getByRole("button", { name: "Retirar" }).click();
    await secCom.getByRole("button", { name: "Retirar comunicado" }).click();
    await expect(secCom.getByText("Mantención bomba E2E")).toHaveCount(0);

    await resPage.reload();
    await expect(resPage.getByRole("heading", { name: "Mi depto" })).toBeVisible();
    await expect(resPage.locator('section[aria-labelledby="h-paq"]')).not.toContainText("Blue Express");
  } finally {
    await resCtx.close();
  }
});

test("aviso de pago, aprobación admin, descarga PDF real y pago pasarela sandbox", async ({ page, browser, request }) => {
  // Asegurar que la unidad 102 tenga deuda > 0 incluso si este spec se ejecuta aislado
  const loginRes = await request.post(`${API}/auth/login`, { data: { edificio_id: ED, email: "residente@e2e.cl", password: PASS } });
  const resToken = (await loginRes.json()).access_token;
  const miDeptoData = await (await request.get(`${API}/edificios/${ED}/mi-depto`, { headers: { Authorization: `Bearer ${resToken}` } })).json();
  if ((miDeptoData.cuenta?.deuda || 0) <= 0) {
    const admLogin = await request.post(`${API}/auth/login`, { data: { edificio_id: ED, email: "admin@e2e.cl", password: PASS } });
    const admToken = (await admLogin.json()).access_token;
    await request.post(`${API}/edificios/${ED}/finanzas/multas`, {
      headers: { Authorization: `Bearer ${admToken}` },
      data: { unidad_id: miDeptoData.unidad.id, monto: 25000, motivo: "Cargo base E2E" },
    });
  }

  // 1. Residente avisa transferencia bancaria
  await entrar(page, "residente@e2e.cl");
  await expect(page.getByRole("heading", { name: "Mi depto" })).toBeVisible();
  const secAviso = page.locator('section[aria-labelledby="h-aviso"]');
  await secAviso.getByLabel("Monto (CLP)").fill("10000");
  await secAviso.getByLabel("Banco").fill("Banco de Chile");
  await secAviso.getByLabel("N.º de operación").fill("OP-E2E-102");
  await secAviso.getByRole("button", { name: "Avisar pago" }).click();
  await expect(secAviso.getByRole("status").first()).toContainText("Aviso enviado");

  // 2. Admin aprueba el aviso y descarga resumen financiero PDF
  const admCtx = await browser.newContext({ acceptDownloads: true });
  const admPage = await admCtx.newPage();
  try {
    await entrar(admPage);
    await admPage.getByRole("button", { name: "Conserjería", exact: true }).click();
    const secAv = admPage.locator('section[aria-labelledby="h-av"]');
    await secAv.locator("tr", { hasText: "OP-E2E-102" }).getByRole("button", { name: "Aprobar y abonar" }).click();
    await expect(secAv.getByRole("status").first()).toContainText("Se abonaron $10.000 al depto 102");

    await admPage.getByRole("button", { name: "Finanzas", exact: true }).click();
    const [dlFin] = await Promise.all([
      admPage.waitForEvent("download"),
      admPage.getByRole("button", { name: "Descargar resumen financiero PDF" }).click(),
    ]);
    const bufFin = fs.readFileSync(await dlFin.path());
    expect(bufFin.subarray(0, 5).toString("ascii")).toBe("%PDF-");
  } finally {
    await admCtx.close();
  }

  // 3. Residente descarga su estado de cuenta PDF y liquida el saldo restante vía Sandbox
  await page.reload();
  await expect(page.locator('section[aria-labelledby="h-aviso"]')).toContainText("OP-E2E-102");
  await expect(page.locator('section[aria-labelledby="h-aviso"]')).toContainText("Abonado");

  const [dlEstado] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Descargar estado de cuenta PDF" }).click(),
  ]);
  const bufEstado = fs.readFileSync(await dlEstado.path());
  expect(bufEstado.subarray(0, 5).toString("ascii")).toBe("%PDF-");

  const btnSandbox = page.getByRole("button", { name: "Pagar en línea (Sandbox)" });
  await expect(btnSandbox).toBeVisible();
  await btnSandbox.click();
  await expect(page.getByText(/Pago en línea sandbox autorizado/)).toBeVisible();
  await expect(page.getByText(/Al día, sin saldo pendiente/)).toBeVisible();
});

test("búsqueda global, dispositivos IoT laboratorio y aislamiento multi-tenant", async ({ page, request }) => {
  await entrar(page);
  await expect(page.getByRole("grid")).toBeVisible();

  // 1. Búsqueda global abre ficha del depto 102
  await page.getByLabel("Búsqueda global").fill("102");
  const resultado = page.locator(".busqueda-resultados button", { hasText: "Depto 102" }).first();
  await expect(resultado).toBeVisible();
  await resultado.click();
  await expect(page.getByRole("complementary", { name: "Departamento 102" })).toBeVisible();
  await page.getByRole("button", { name: "Cerrar ficha del departamento" }).click();

  // 2. Dispositivos IoT laboratorio (ciclo completo: registro -> heartbeat -> abrir -> obtener -> confirmar -> desactivar)
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
  await page.getByRole("button", { name: "Dispositivos", exact: true }).click();
  await page.getByLabel("Nombre del controlador").fill("Portón Lab E2E");
  await page.getByLabel("Puerta o punto de acceso").fill("vehicular");
  await page.getByRole("button", { name: "Registrar controlador" }).click();
  const claveBox = page.locator("div.aviso.ok", { hasText: /Clave del dispositivo #/ });
  await expect(claveBox).toBeVisible();
  const claveTxt = await claveBox.textContent();
  const devId = claveTxt.match(/Clave del dispositivo #(\d+)/)[1];
  const devClave = (await claveBox.locator("code.gestion-recibo").textContent()).trim();

  await page.getByRole("button", { name: "Gestionar Portón Lab E2E" }).click();
  await expect(page.getByRole("button", { name: "Autorizar apertura simulada" })).toBeVisible();

  const hb = await request.post(`${API}/api/v1/${ED}/dispositivos/${devId}/heartbeat`, {
    headers: { "X-Device-Key": devClave },
    data: { firmware: "1.0.0-e2e", bateria: 98 },
  });
  expect(hb.status()).toBe(200);

  await page.getByLabel("Motivo del ensayo").fill("Apertura controlada E2E laboratorio");
  await page.getByLabel("Contraseña para autorizar").fill(PASS);
  await page.getByRole("button", { name: "Autorizar apertura simulada" }).click();
  await expect(page.getByText("Operación registrada.")).toBeVisible();

  const obt = await request.post(`${API}/api/v1/${ED}/dispositivos/${devId}/comandos/obtener`, {
    headers: { "X-Device-Key": devClave },
  });
  expect(obt.status()).toBe(200);
  const cmd = (await obt.json()).comando;
  expect(cmd?.nonce).toBeTruthy();

  const conf = await request.post(`${API}/api/v1/${ED}/dispositivos/${devId}/comandos/${cmd.id}/confirmar`, {
    headers: { "X-Device-Key": devClave },
    data: { nonce: cmd.nonce, estado: "ejecutado" },
  });
  expect(conf.status()).toBe(200);

  await page.getByRole("button", { name: "Actualizar confirmaciones" }).click();
  const itemCmd = page.locator("li", { hasText: "Apertura controlada E2E laboratorio" });
  await expect(itemCmd).toContainText("ejecutado");
  await expect(itemCmd).toContainText("Confirmado");

  await page.getByRole("button", { name: "Actualizar estado" }).click();
  const itemDev = page.locator("li", { hasText: "Portón Lab E2E" });
  await expect(itemDev).toContainText("Conectado");
  await expect(itemDev).toContainText("Batería 98%");

  await page.getByRole("button", { name: "Desactivar dispositivo" }).click();
  await expect(page.getByText("Operación registrada.")).toBeVisible();

  // 3. Aislamiento multi-tenant: admin de e2e_a no puede consultar e2e_b
  const login = await request.post(`${API}/auth/login`, { data: { edificio_id: ED, email: "admin@e2e.cl", password: PASS } });
  const token = (await login.json()).access_token;
  const cross = await request.get(`${API}/edificios/e2e_b/panel`, { headers: { Authorization: `Bearer ${token}` } });
  expect(cross.status()).toBe(403);
});

test("gestión de pagos: comprobante PDF, conciliación manual y reversa auditada contra backend real", async ({ page, request }) => {
  const admLogin = await request.post(`${API}/auth/login`, { data: { edificio_id: ED, email: "admin@e2e.cl", password: PASS } });
  const headers = { Authorization: `Bearer ${(await admLogin.json()).access_token}` };
  const panel = await (await request.get(`${API}/edificios/${ED}/panel`, { headers })).json();
  const u103 = panel.unidades.find((u) => u.numero === "103");
  const reg = await request.post(`${API}/edificios/${ED}/pagos`, {
    headers,
    data: { unidad_id: u103.id, monto: 12000, referencia: "Pago E2E Reversa", ref_externa: "REV-E2E-103" },
  });
  expect(reg.status()).toBe(200);

  const concRes = await request.post(`${API}/edificios/${ED}/conciliacion`, {
    headers,
    multipart: {
      cartola: {
        name: "sinmatch.csv",
        mimeType: "text/csv",
        buffer: Buffer.from("fecha,descripcion,monto,id\n06/02/2026,Deposito sin match E2E,8500,sinmatch-e2e-1\n"),
      },
    },
  });
  expect(concRes.status()).toBe(200);

  await entrar(page);
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
  await page.getByRole("button", { name: "Consultar pagos" }).click();

  const itemSinMatch = page.locator("li", { hasText: "Deposito sin match E2E" }).first();
  await expect(itemSinMatch).toContainText("Sin conciliar");
  await itemSinMatch.getByRole("button", { name: "Conciliar manualmente" }).click();
  await page.getByLabel("Departamento destino").selectOption({ label: "202" });
  await page.getByRole("button", { name: "Confirmar conciliación" }).click();
  await expect(page.getByRole("status")).toContainText("Pago conciliado manualmente.");
  await expect(itemSinMatch).toContainText("Registrado");

  const itemPago = page.locator("li", { hasText: "Pago E2E Reversa" }).first();
  await expect(itemPago).toBeVisible();
  await expect(itemPago).toContainText("Registrado");

  const [dlComp] = await Promise.all([
    page.waitForEvent("download"),
    itemPago.getByRole("button", { name: "Comprobante PDF" }).click(),
  ]);
  expect(fs.readFileSync(await dlComp.path()).subarray(0, 5).toString("ascii")).toBe("%PDF-");

  await itemPago.getByRole("button", { name: /Revertir pago/ }).click();
  await page.getByLabel("Motivo de reversa").fill("Reversa auditada de prueba E2E");
  await page.getByRole("button", { name: "Confirmar reversa" }).click();
  await expect(itemPago).toContainText("Revertido");
});

test("PortalPropietario embebido: admin paga deuda de otra unidad (201) vía pasarela Sandbox", async ({ page, request }) => {
  const admLogin = await request.post(`${API}/auth/login`, { data: { edificio_id: ED, email: "admin@e2e.cl", password: PASS } });
  const headers = { Authorization: `Bearer ${(await admLogin.json()).access_token}` };
  const panel = await (await request.get(`${API}/edificios/${ED}/panel`, { headers })).json();
  const u101 = panel.unidades.find((u) => u.numero === "101");
  const u201 = panel.unidades.find((u) => u.numero === "201");
  const deuda201Inicial = (await (await request.get(`${API}/edificios/${ED}/unidades/${u201.id}/deuda`, { headers })).json()).deuda;
  if (deuda201Inicial <= 0) {
    const multa = await request.post(`${API}/edificios/${ED}/finanzas/multas`, {
      headers,
      data: { unidad_id: u201.id, monto: 15000, motivo: "Multa PortalPropietario E2E" },
    });
    expect(multa.status()).toBe(201);
  }
  const deuda101Antes = (await (await request.get(`${API}/edificios/${ED}/unidades/${u101.id}/deuda`, { headers })).json()).deuda;

  await entrar(page);
  await page.getByRole("gridcell", { name: /Departamento 201/ }).click();
  await page.getByRole("button", { name: /Ver Portal como este Propietario/ }).click();
  await expect(page.getByRole("heading", { name: "Mi depto" })).toBeVisible();

  const btnSandbox = page.getByRole("button", { name: "Pagar en línea (Sandbox)" });
  await expect(btnSandbox).toBeVisible();
  await btnSandbox.click();
  await expect(page.getByText(/Pago en línea sandbox autorizado/)).toBeVisible();
  await expect(page.getByText(/Al día, sin saldo pendiente/)).toBeVisible();

  const deuda201Despues = (await (await request.get(`${API}/edificios/${ED}/unidades/${u201.id}/deuda`, { headers })).json()).deuda;
  const deuda101Despues = (await (await request.get(`${API}/edificios/${ED}/unidades/${u101.id}/deuda`, { headers })).json()).deuda;
  expect(deuda201Despues).toBe(0);
  expect(deuda101Despues).toBe(deuda101Antes);
});
