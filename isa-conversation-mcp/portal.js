import { chromium } from 'playwright';

// Login real al portal de consultoras (documento + contraseña fija de UAT) para resolver el
// formData/documentoToken real de una consultora específica.
//
// Portado de unifyapps-console/lib/isa/portal.ts: usa un navegador real (Playwright/Chromium)
// en vez de replicar el POST/redirects/cookies a mano. La versión fetch-based siempre lograba el
// login (302 con credenciales correctas) pero /api/user/unify-info devolvía 401 — se probó
// exhaustivamente (cookie de sesión inicial, afinidad TCP, headers Referer/Sec-Fetch-* idénticos
// a un HAR real, token embebido en el HTML) y nada lo explicó. El navegador real corre lo que sea
// que el portal necesite del lado cliente (posiblemente localStorage/IndexedDB, invisible en un
// HAR de red), así que en vez de seguir adivinando el mecanismo, se deja que un Chromium real lo
// resuelva.
const PORTAL_HOST = process.env.PORTAL_HOST || 'https://sb2ppr.somosbelcorp.com';

// Contraseña fija confirmada para TODAS las cuentas en el ambiente UAT. NO usar en PROD.
// Sin default a propósito (aunque sea trivial): es una credencial real, no debería quedar
// hardcodeada en un archivo que se comparte/sube a un repo.
const PORTAL_UAT_PASSWORD = process.env.PORTAL_UAT_PASSWORD;

// Países disponibles en el <select id="ddlPais"> del form de login (mismos values que usa la
// propia página, ya no un PaisID numérico — Playwright interactúa con el <select> tal cual).
const SUPPORTED_PAIS_ISO = ['BO', 'CL', 'CO', 'CR', 'EC', 'SV', 'GT', 'MX', 'PA', 'PE', 'PR', 'DO'];

export async function fetchConsultoraFormData({ codigoUsuario, paisIso }) {
  if (!PORTAL_UAT_PASSWORD) {
    throw new Error(
      'Falta PORTAL_UAT_PASSWORD en el entorno. Configúralo en tu claude_desktop_config.json/mcp.json.'
    );
  }
  if (!SUPPORTED_PAIS_ISO.includes(paisIso)) {
    throw new Error(
      `"${paisIso}" no está en la lista de países del selector de login (${SUPPORTED_PAIS_ISO.join(', ')}).`
    );
  }

  // executablePath explícito: con headless:true a secas, Playwright intenta usar el binario
  // "headless shell" (más liviano), que en Windows crashea al arrancar (STATUS_DLL_INIT_FAILED —
  // un código de error NTSTATUS, así que esto es específico de Windows y no debería reproducirse
  // en Mac/Linux). chromium.executablePath() apunta al Chromium completo instalado para el SO
  // donde corre este proceso, que sí funciona en headless en cualquier plataforma — no hace falta
  // ninguna rama condicional por SO.
  const browser = await chromium.launch({ headless: true, executablePath: chromium.executablePath() });
  try {
    const context = await browser.newContext();
    const page = await context.newPage();

    await page.goto(`${PORTAL_HOST}/Login`, { waitUntil: 'domcontentloaded' });
    await page.selectOption('#ddlPais', paisIso);
    await page.fill('#txtUsuario', codigoUsuario);
    await page.fill('#txtContrasenia', PORTAL_UAT_PASSWORD);

    await Promise.all([
      page.waitForNavigation({ waitUntil: 'domcontentloaded', timeout: 20000 }).catch(() => null),
      page.click('#btnLogin')
    ]);

    // Tras el login, el portal redirige por /Bienvenida -> /portal/ (puede variar según si la
    // cuenta ya "conoce" el navegador). Si seguimos en /Login, el login falló.
    if (new URL(page.url()).pathname.toLowerCase().includes('/login')) {
      const errorText = await page
        .locator('[data-error], .error, #ErrorTextLabel')
        .first()
        .textContent()
        .catch(() => null);
      throw new Error(
        `El login no redirigió fuera de /Login (sigue en ${page.url()}). Documento/contraseña ` +
          `probablemente incorrectos.${errorText ? ` Mensaje del portal: ${errorText.trim()}` : ''}`
      );
    }

    // Llamar unify-info DESDE la página autenticada (hereda cookies/estado real del navegador,
    // en vez de que nosotros reconstruyamos manualmente qué credenciales necesita).
    const info = await page.evaluate(async () => {
      const res = await fetch('/api/user/unify-info', {
        headers: { Accept: 'application/json', 'X-Requested-With': 'XMLHttpRequest' }
      });
      const text = await res.text();
      return { ok: res.ok, status: res.status, text };
    });

    if (!info.ok) {
      throw new Error(
        `Login completado (llegamos a ${page.url()}) pero /api/user/unify-info devolvió ${info.status} ` +
          `desde el propio navegador: ${info.text.slice(0, 300)}`
      );
    }

    let parsed;
    try {
      parsed = JSON.parse(info.text);
    } catch {
      throw new Error(`unify-info no devolvió JSON válido: ${info.text.slice(0, 300)}`);
    }

    // La respuesta real anida consultoraId/paisISO/token dentro de customProperties (confirmado
    // con un login real) — no son campos planos de formData.
    const raw = parsed.formData;
    if (!raw?.customProperties) {
      throw new Error(`unify-info respondió sin formData.customProperties: ${info.text.slice(0, 300)}`);
    }

    return {
      username: raw.username,
      name: raw.name,
      email: raw.email,
      consultoraId: raw.customProperties.consultoraId,
      paisIso: raw.customProperties.paisISO,
      documentoToken: raw.customProperties.token
    };
  } finally {
    await browser.close();
  }
}

export const SUPPORTED_PAIS_ISO_LIST = SUPPORTED_PAIS_ISO;
