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

  // 2. Dispositivos IoT laboratorio
  await page.getByRole("button", { name: "Gestión comunitaria", exact: true }).click();
  await page.getByRole("button", { name: "Dispositivos", exact: true }).click();
  await page.getByLabel("Nombre del controlador").fill("Portón Lab E2E");
  await page.getByLabel("Puerta o punto de acceso").fill("vehicular");
  await page.getByRole("button", { name: "Registrar controlador" }).click();
  await expect(page.getByText(/Clave del dispositivo #/)).toBeVisible();
  await page.getByRole("button", { name: "Gestionar Portón Lab E2E" }).click();
  await expect(page.getByRole("button", { name: "Autorizar apertura simulada" })).toBeVisible();
  await page.getByRole("button", { name: "Desactivar dispositivo" }).click();
  await expect(page.getByText("Operación registrada.")).toBeVisible();

  // 3. Aislamiento multi-tenant: admin de e2e_a no puede consultar e2e_b
  const login = await request.post(`${API}/auth/login`, { data: { edificio_id: ED, email: "admin@e2e.cl", password: PASS } });
  const token = (await login.json()).access_token;
  const cross = await request.get(`${API}/edificios/e2e_b/panel`, { headers: { Authorization: `Bearer ${token}` } });
  expect(cross.status()).toBe(403);
});
