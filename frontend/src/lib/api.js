import axios from "axios";

const BASE = `${window.__API_BASE_URL__ || process.env.REACT_APP_BACKEND_URL}/api`;

// Timeout global (30s) para que si un endpoint tarda demasiado (ej. GitHub API
// caído en la app de escritorio) el frontend no se quede colgado en spinners.
export const api = axios.create({ baseURL: BASE, timeout: 30000 });

// ── Caché corta de lecturas (rapidez al cambiar de página) ────────────────────
// Las listas principales (reservas, socios, metas…) se guardan 30 s en memoria:
// al volver a una página se muestran al instante en vez de esperar al servidor.
// Un cambio (POST/PUT/PATCH/DELETE) borra SOLO las lecturas que afecta (antes cualquier
// escritura —incluso un reporte de error o guardar la apariencia— vaciaba toda la caché
// y obligaba a pedir todo otra vez). Así nunca se ve un dato viejo después de guardar.
// Peticiones iguales al mismo tiempo se unen en una.
const CACHE_TTL_MS = 30000;
const CACHEABLE = /^\/(stats|reservations(\/[\w-]+)?|socios(\/[\w-]+)?|calendar|catalog|financials|metas(\/progress)?|settings|settings\/appearance|themes)(\?.*)?$/;
const _cache = new Map();      // url -> { t, response }
const _inflight = new Map();   // url -> Promise<response>
export const clearApiCache = () => { _cache.clear(); _inflight.clear(); };

// Qué lecturas en caché invalida cada escritura, según su ruta. null = ninguna (la escritura
// no toca datos guardados en caché). Lo que no aparece aquí borra toda la caché (seguro).
const DATA_KEYS = /^\/(stats|reservations|socios|calendar|financials|metas)\b/;
const INVALIDATION_RULES = [
  [/^\/(errors|notifications|reminders|security|license|github|updates|update-progress|push|oauth|whatsapp|telegram|ntfy|download)\b/, null],
  [/^\/backup\/(create|cloud\/create)\b/, null],
  [/^\/settings\/database\/(test|compare)\b/, null],
  [/^\/(reservations|socios|metas)\b/, DATA_KEYS],
  [/^\/catalog\b/, /^\/(catalog|stats|financials)\b/],
  [/^\/settings\/appearance\b/, /^\/settings\/appearance\b/],
  [/^\/themes\b/, /^\/(themes|settings\/appearance)\b/],
  [/^\/settings(\?|$)/, /^\/(settings(\?|$)|stats|financials|metas|calendar|reservations)/],
];
const apiPath = (u) => String(u || "")
  .replace(/^https?:\/\/[^/]+/, "")
  .replace(/^\/api(?=\/|$)/, "");
export const invalidateApiCache = (writeUrl) => {
  const path = apiPath(writeUrl);
  const rule = INVALIDATION_RULES.find(([re]) => re.test(path));
  if (!rule) { clearApiCache(); return; }
  const affected = rule[1];
  if (!affected) return;
  for (const k of [..._cache.keys()]) if (affected.test(k)) _cache.delete(k);
  for (const k of [..._inflight.keys()]) if (affected.test(k)) _inflight.delete(k);
};
const _baseAdapter = axios.getAdapter(api.defaults.adapter);
api.defaults.adapter = (config) => {
  const method = (config.method || "get").toLowerCase();
  const url = apiPath(config.url);
  if (method !== "get") {
    return _baseAdapter(config).then((res) => { invalidateApiCache(url); return res; });
  }
  const key = url + (config.params ? "?" + new URLSearchParams(config.params).toString() : "");
  if (!CACHEABLE.test(url) || config.noCache) return _baseAdapter(config);
  const hit = _cache.get(key);
  if (hit && Date.now() - hit.t < CACHE_TTL_MS) {
    return Promise.resolve({ ...hit.response, config, request: hit.response.request });
  }
  if (_inflight.has(key)) return _inflight.get(key).then((r) => ({ ...r, config }));
  const p = _baseAdapter(config).then((res) => {
    if (res.status >= 200 && res.status < 300) _cache.set(key, { t: Date.now(), response: res });
    return res;
  }).finally(() => _inflight.delete(key));
  _inflight.set(key, p);
  return p;
};
// Los cambios hechos con fetch() directo (restaurar, importar, borrar todo…) también
// invalidan la caché (solo la parte afectada; lo desconocido, toda).
if (typeof window !== "undefined" && window.fetch && !window.__cpFetchPatched) {
  window.__cpFetchPatched = true;
  const _fetch = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const m = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
    const write = m !== "GET" && m !== "HEAD";
    const target = typeof input === "string" ? input : (input && input.url) || "";
    // solo las llamadas a nuestra propia API tocan la caché
    const ours = /\/api(\/|$)/.test(target);
    if (write && ours) invalidateApiCache(target);
    return _fetch(input, init).then((r) => { if (write && ours) invalidateApiCache(target); return r; });
  };
}

// Interceptor de respuestas: reporta automáticamente los fallos de backend
// (errores 5xx y errores de red) para que no pasen desapercibidos. Se evita
// reportar el propio endpoint de reporte para no entrar en bucle.
api.interceptors.response.use(
  (r) => r,
  async (error) => {
    // Sin respuesta = el servidor interno no está disponible: un solo aviso de «Reconectando…»
    const st0 = error?.response?.status;
    // 500 vacío = el proxy de desarrollo no encuentra el servidor (un error real del servidor trae mensaje)
    const emptyBody = error?.response && (error.response.data === "" || error.response.data == null);
    const unreachable = (!error?.response && error?.code !== "ERR_CANCELED") || st0 === 502 || st0 === 503 || st0 === 504 || (st0 === 500 && emptyBody);
    if (unreachable && typeof window !== "undefined") {
      window.__cpServerDown = Date.now();
      try { window.dispatchEvent(new CustomEvent("cp:server-down")); } catch { /* nada */ }
    }
    try {
      const cfg = error?.config || {};
      const url = cfg.url || "";
      const status = error?.response?.status;
      // consultas que dependen de internet (buscar actualizaciones, GitHub, etc.): si fallan
      // por la conexión no es un error de la app, no se muestra el aviso rojo de incidencia
      const isReportCall = url.includes("/errors/report") || /\/(github|updates)\/|\/themes\/sync|update-progress/.test(url);
      const isServerOrNetwork = !error?.response || (status >= 500);
      if (!isReportCall && isServerOrNetwork) {
        const backendIssue = error?.response?.data?.github_issue_url;
        const { reportError } = await import("@/lib/errorReporter");
        // Si el backend ya reportó (500 con reference), solo notificamos.
        if (error?.response?.data?.reported) {
          try {
            window.dispatchEvent(new CustomEvent("cp:error-reported", {
              detail: {
                fingerprint: error.response.data.reference,
                github_issue_url: backendIssue,
                message: error.response.data.message || "Error del servidor",
                source: "backend",
              },
            }));
          } catch { /* ignore */ }
        } else {
          reportError({
            source: "frontend",
            message: `Fallo de API ${cfg.method?.toUpperCase() || ""} ${url}: ${error?.message || status || "sin respuesta"}`,
            stack: error?.stack || "",
            context: { url, method: cfg.method, status: status || "network_error" },
          });
        }
      }
    } catch { /* nunca romper el flujo por el reporte */ }
    return Promise.reject(error);
  }
);

export const getStats = () => api.get("/stats").then(r => r.data);
export const getReservations = () => api.get("/reservations").then(r => r.data);
export const getReservation = (id) => api.get(`/reservations/${id}`).then(r => r.data);
export const createReservation = (data) => api.post("/reservations", data).then(r => r.data);
export const updateReservation = (id, data) => api.put(`/reservations/${id}`, data).then(r => r.data);
export const deleteReservation = (id) => api.delete(`/reservations/${id}`).then(r => r.data);
export const getCalendarEvents = () => api.get("/calendar").then(r => r.data);

export const uploadReceipt = (id, file) => {
  const form = new FormData();
  form.append("file", file);
  return api.post(`/reservations/${id}/receipts`, form).then(r => r.data);
};

export const deleteReceipt = (id, receiptId) =>
  api.delete(`/reservations/${id}/receipts/${receiptId}`).then(r => r.data);

// Archivo servido por la API (p. ej. "/api/receipt-files/abc.jpg"): si la API vive en otro
// origen (window.__API_BASE_URL__) se le antepone; si no, se deja relativa.
export const apiFileUrl = (u) =>
  (typeof u === "string" && u.startsWith("/api/") ? `${BASE}${u.slice(4)}` : u);

// Imagen de un comprobante. Contrato nuevo: el servidor puede mandar `url` SIN `data`
// (el navegador la descarga aparte y la guarda en caché); los antiguos traen base64.
export const receiptSrc = (img) =>
  (img?.url ? apiFileUrl(img.url) : `data:${img?.content_type};base64,${img?.data}`);

// Socios
export const getSocios = () => api.get("/socios").then(r => r.data);
export const getSocio = (id) => api.get(`/socios/${id}`).then(r => r.data);
export const createSocio = (data) => api.post("/socios", data).then(r => r.data);
export const updateSocio = (id, data) => api.put(`/socios/${id}`, data).then(r => r.data);
export const deleteSocio = (id) => api.delete(`/socios/${id}`).then(r => r.data);
export const uploadSocioPhoto = (id, file) => {
  const form = new FormData();
  form.append("file", file);
  return api.post(`/socios/${id}/photo`, form).then(r => r.data);
};
export const deleteSocioPhoto = (id) => api.delete(`/socios/${id}/photo`).then(r => r.data);
export const getFinancials = () => api.get("/financials").then(r => r.data);

// Metas (Goals)
export const getMetas = (year, type) => api.get(`/metas?year=${year}&type=${type}`).then(r => r.data);
export const upsertMeta = (data) => api.put("/metas", data).then(r => r.data);
export const deleteMeta = (year, type, month) => {
  const q = month == null ? `year=${year}&type=${type}` : `year=${year}&type=${type}&month=${month}`;
  return api.delete(`/metas?${q}`).then(r => r.data);
};
export const getMetasProgress = (year, type) => api.get(`/metas/progress?year=${year}&type=${type}`).then(r => r.data);

// Catálogo de Ventas (Sales Catalog)
export const getCatalog = () => api.get("/catalog").then(r => r.data);
export const createCatalogService = (data) => api.post("/catalog", data).then(r => r.data);
export const updateCatalogService = (id, data) => api.put(`/catalog/${id}`, data).then(r => r.data);
export const deleteCatalogService = (id) => api.delete(`/catalog/${id}`).then(r => r.data);
export const reorderCatalog = (order) => api.post("/catalog/reorder", { order }).then(r => r.data);
export const uploadCatalogMedia = (id, file, onProgress) => {
  const form = new FormData();
  form.append("file", file);
  return api.post(`/catalog/${id}/media`, form, {
    timeout: 120000,
    onUploadProgress: (e) => {
      if (onProgress && e.total) onProgress(Math.round((e.loaded / e.total) * 100));
    },
  }).then(r => r.data);
};
export const reorderCatalogMedia = (id, order) => api.post(`/catalog/${id}/media/reorder`, { order }).then(r => r.data);
export const deleteCatalogMedia = (mediaId) => api.delete(`/catalog/media/${mediaId}`).then(r => r.data);
// URL absoluta para mostrar / descargar un archivo del catálogo
export const catalogMediaUrl = (mediaId, download = false) =>
  `${BASE}/catalog/media/${mediaId}${download ? "?download=1" : ""}`;

// App Settings
export const getAppSettings = () => api.get("/settings").then(r => r.data);
export const updateAppSettings = (data) => api.put("/settings", data).then(r => r.data);

// Database Settings
export const getDbStats = () => api.get("/settings/database").then(r => r.data);
export const testDbConnection = (url) => api.post("/settings/database/test", { url }).then(r => r.data);
export const compareDatabase = (url) => api.post("/settings/database/compare", { url }).then(r => r.data);
export const switchDatabase = (url) => api.post("/settings/database/connect", { url }).then(r => r.data);
export const resetDatabase = () => api.post("/settings/database/reset").then(r => r.data);
export const optimizeDatabase = () => api.post("/settings/database/optimize").then(r => r.data);
export const getFactoryPresets = () => api.get("/settings/database/factory-presets").then(r => r.data);

// Reminders
export const sendTestReminder   = () => api.post("/reminders/send").then(r => r.data);
export const testEmailConnection = () => api.post("/reminders/test-email").then(r => r.data);

// Carpeta donde se guardan los datos (Base de Datos > "¿Dónde guardamos tus datos?")
export const getDataLocation    = () => api.get("/storage/location").then(r => r.data);
// ¿Dónde se guardan los datos? (en esta PC, en la nube o en las dos a la vez)
export const getStorageModes = () => api.get("/storage/modes").then(r => r.data);
export const setStorageModes = (data) => api.post("/storage/modes", data, { timeout: 120000 }).then(r => r.data);
export const syncStorageNow = () => api.post("/storage/sync-now", null, { timeout: 120000 }).then(r => r.data);
export const chooseDataFolder   = () => api.post("/storage/choose-folder", null, { timeout: 0 }).then(r => r.data);
export const setDataLocation    = (dir, mode) => api.post("/storage/location", { dir, mode }).then(r => r.data);
export const openDataFolder     = () => api.post("/storage/open-folder").then(r => r.data);

// Licencia activa (Ajustes > Licencia)
export const getLicense     = () => api.get("/license").then(r => r.data);
export const resetPasswordWithLicense = (license_key) => api.post("/security/reset-with-license", { license_key }).then(r => r.data);
export const recheckLicense = () => api.post("/license/recheck", null, { timeout: 30000 }).then(r => r.data);

// Notifications
// Pop-ups nativos de Windows/macOS (los muestra el servidor, y Windows los guarda programados)
export const getDesktopNotifStatus = () => api.get("/notifications/desktop/status").then(r => r.data);
export const testDesktopNotif     = () => api.post("/notifications/desktop/test").then(r => r.data);
export const notifyNextDesktop    = () => api.post("/notifications/desktop/next").then(r => r.data);
export const openNotifSettings    = () => api.post("/notifications/desktop/open-settings").then(r => r.data);
export const getPendingNotifications = () => api.get("/notifications/pending").then(r => r.data);

// Backup
export const getBackupHistory = () => api.get("/backup/history").then(r => r.data);
export const createServerBackup = () => api.post("/backup/create").then(r => r.data);
export const deleteBackupFile = (filename) => api.delete(`/backup/${filename}`).then(r => r.data);
export const downloadBackupUrl = () => `${BASE}/backup/download`;
export const downloadBackupFileUrl = (filename) => `${BASE}/backup/${encodeURIComponent(filename)}/download`;
export const restoreBackup = (file) => {
  const form = new FormData();
  form.append("file", file);
  return api.post("/backup/restore", form).then(r => r.data);
};
export const restoreBackupFile = (filename) => api.post(`/backup/${encodeURIComponent(filename)}/restore`, null, { timeout: 120000 }).then(r => r.data);
export const getDataSummary = () => api.get("/settings/database/stats-detailed", { noCache: true }).then(r => r.data);
export const previewBackup = (file) => {
  const form = new FormData();
  form.append("file", file);
  return api.post("/backup/preview", form, { timeout: 45000 }).then(r => r.data);
};
export const createCloudBackup = () => api.post("/backup/cloud/create", null, { timeout: 60000 }).then(r => r.data);
export const listCloudBackups = () => api.get("/backup/cloud/list").then(r => r.data);

// Updates
export const getUpdatesHistory = () => api.get("/updates/history").then(r => r.data);
export const getLatestUpdate = () => api.get("/updates/latest").then(r => r.data);
export const deleteUpdate = (id) => api.delete(`/updates/${id}`).then(r => r.data);
export const setLatestUpdate = (id) => api.put(`/updates/${id}/set-latest`).then(r => r.data);
export const checkRemoteUpdate = (url, currentVersion) =>
  api.get(`/updates/check-remote?url=${encodeURIComponent(url)}&current_version=${currentVersion}`).then(r => r.data);
export const getUpdateDownloadUrl = (id) => `${BASE}/updates/download/${id}`;
export const uploadAppUpdate = (file, version, notes, channel) => {
  const form = new FormData();
  form.append("file", file);
  form.append("version", version);
  form.append("notes", notes || "");
  form.append("channel", channel || "stable");
  return api.post("/updates/upload", form).then(r => r.data);
};
export const checkForUpdates = () => api.get("/updates/check").then(r => r.data);
export const getUpdateManifest = (refresh = false) =>
  api.get("/updates/manifest", { params: refresh ? { refresh: true } : {} }).then(r => r.data);

// Appearance cloud sync & saved themes
export const getCloudAppearance = () => api.get("/settings/appearance").then(r => r.data);
export const saveCloudAppearance = (snapshot) => api.put("/settings/appearance", { snapshot }).then(r => r.data);
export const getSavedThemes = () => api.get("/themes").then(r => r.data);
export const createSavedTheme = (name, snapshot) => api.post("/themes", { name, snapshot }).then(r => r.data);
export const updateSavedTheme = (id, snapshot, name) => api.put(`/themes/${id}`, { snapshot, ...(name ? { name } : {}) }).then(r => r.data);
export const deleteSavedTheme = (id) => api.delete(`/themes/${id}`).then(r => r.data);
export const setDefaultTheme = (id) => api.post(`/themes/${id}/set-default`).then(r => r.data);
export const syncThemesNow = () => api.post("/themes/sync").then(r => r.data);
export const getThemesSyncStatus = () => api.get("/themes/sync/status").then(r => r.data);

// App security
export const getSecurityStatus = () => api.get("/security/status").then(r => r.data);
export const setAppPassword = (password, hint, current_password) => api.post("/security/set-password", { password, hint, current_password }).then(r => r.data);
export const verifyAppPassword = (password) => api.post("/security/verify", { password }).then(r => r.data);
export const removeAppPassword = (current_password) => api.post("/security/remove-password", { current_password }).then(r => r.data);
export const setPageProtection = (enabled) => api.put("/security/protection", { enabled }).then(r => r.data);
export const setAdvancedSecurity = (data) => api.put("/security/advanced-config", data).then(r => r.data);
export const getZipPassword = () => api.get("/security/zip-password").then(r => r.data);
export const setZipPassword = (new_password) => api.post("/security/zip-password", { new_password }).then(r => r.data);
export const resetZipPassword = () => api.post("/security/zip-password/reset").then(r => r.data);

// Acceso desde el celular (túnel gratis de Cloudflare)
export const getRemoteStatus = () => api.get("/remote/status").then(r => r.data);
export const setRemoteEnabled = (enabled, password) => api.post("/remote/enable", { enabled, password }).then(r => r.data);
export const setRemoteNotify = (notify) => api.put("/remote/notify", { notify }).then(r => r.data);
export const sendRemoteLink = () => api.post("/remote/send").then(r => r.data);
export const restartRemote = () => api.post("/remote/restart").then(r => r.data);
export const logoutAllRemote = () => api.post("/remote/logout-all").then(r => r.data);

// GitHub Integration
export const getGithubConfig = () => api.get("/github/config").then(r => r.data);
export const saveGithubConfig = (data) => api.post("/github/config", data).then(r => r.data);
export const connectGithub = (token, repo_url, branch) => api.post("/github/connect", { token, repo_url, branch }).then(r => r.data);
export const disconnectGithub = () => api.post("/github/disconnect").then(r => r.data);
export const githubPushAll = (message, version, versionName, include) =>
  api.post("/github/push-all", { message, version, version_name: versionName, include }).then(r => r.data);
export const getGithubPushStatus = () => api.get("/github/push-status").then(r => r.data);
export const getGithubPushPreview = () => api.get("/github/push-preview").then(r => r.data);
export const getGithubPushDiff = (refresh = false) =>
  api.get("/github/push-diff", { params: { refresh }, timeout: 180000 }).then(r => r.data);
export const getGithubNextVersion = () => api.get("/github/next-version").then(r => r.data);
export const getGithubStorage = () => api.get("/github/storage").then(r => r.data);
export const triggerGithubBuildExe = (version) => api.post("/github/build-exe", version ? { version } : {}).then(r => r.data);
export const deleteGithubBuilds = (opts = {}) =>
  api.delete("/github/builds", { data: opts, timeout: 120000 }).then(r => r.data);
export const applyUpdateAndRestart = () => api.post("/updates/apply-and-restart", {}, { timeout: 600000 }).then(r => r.data);
export const runDiagnostic = () => api.get("/diagnostic").then(r => r.data);
export const fixDiagnosticIssue = (id) => api.post("/diagnostic/fix", { id }).then(r => r.data);
export const fixAllDiagnosticIssues = () => api.post("/diagnostic/fix-all").then(r => r.data);
export const checkGithubUpdates = () => api.get("/github/check-updates").then(r => r.data);
export const applyGithubUpdate = (force = true) => api.post("/github/apply-update", { force }, { timeout: 600000 }).then(r => r.data);
export const getUpdateProgress = () => api.get("/github/update-progress").then(r => r.data);

// Ping ligero para detectar cuando el backend vuelve tras una auto-actualización.
// Usa un cliente sin baseURL para evitar redirects y con timeout corto.
export const pingBackend = () => axios.get(`${BASE}/`, { timeout: 2500 }).then(r => r.data);

// Espera hasta que el backend NUEVO esté arriba tras un reinicio por
// actualización. Devuelve true si el binario nuevo respondió antes de
// `timeoutMs`, false si se agotó el tiempo. Poll cada 500ms.
//
// BUG HISTÓRICO (pantalla en blanco): el backend viejo no muere de inmediato
// (programa su salida ~3s después de responder). La versión anterior de esta
// función esperaba solo 1.5s y luego recargaba en cuanto "algo" respondía →
// pegaba al servidor VIEJO que estaba a punto de morir, recargaba dentro de la
// "zona muerta" del swap del .exe y mostraba pantalla en blanco.
//
// ARREGLO: no basta con que "algo responda". Solo consideramos listo cuando:
//   1. El backend reporta una `version` DISTINTA a la vieja (= binario nuevo), o
//   2. (fallback, si no sabemos la versión) hemos visto caer el servidor
//      (`sawDown`) y luego volver a responder.
export const waitBackendReady = async (expectedVersionOrTimeout = null, timeoutMs = 120000) => {
  // Compatibilidad: si el 1er argumento es un número, es el timeout (firma vieja).
  let oldVersion = null;
  if (typeof expectedVersionOrTimeout === "number") {
    timeoutMs = expectedVersionOrTimeout;
  } else if (expectedVersionOrTimeout != null) {
    oldVersion = String(expectedVersionOrTimeout);
  }

  const start = Date.now();
  let sawDown = false;
  // Espera inicial > al retardo de apagado del backend (~3s) + margen del swap,
  // para no pegarle al servidor viejo justo antes de morir.
  await new Promise(r => setTimeout(r, 3500));

  while (Date.now() - start < timeoutMs) {
    try {
      const data = await pingBackend();
      const v = data && data.version != null ? String(data.version) : null;

      if (oldVersion != null) {
        // Sabemos la versión previa: solo aceptamos si cambió (= binario nuevo).
        if (v && v !== oldVersion) {
          await new Promise(r => setTimeout(r, 400));
          return true;
        }
        // Respondió pero sigue la versión vieja → servidor viejo aún muriendo.
        // Si además ya lo vimos caer y volver, aceptamos como fallback.
        if (sawDown && v) {
          await new Promise(r => setTimeout(r, 400));
          return true;
        }
      } else {
        // No sabemos la versión: exigimos haber visto caer el servidor antes de
        // aceptar, así garantizamos que es el proceso recién reiniciado.
        if (sawDown) {
          await new Promise(r => setTimeout(r, 400));
          return true;
        }
      }
    } catch {
      // El servidor dejó de responder: el binario viejo murió. A partir de aquí
      // el próximo ping exitoso será (casi seguro) el binario nuevo.
      sawDown = true;
    }
    await new Promise(r => setTimeout(r, 500));
  }
  return false;
};

// Recarga "dura" tras aplicar una actualización: desregistra el service
// worker y borra el caché HTTP + Cache API antes de forzar un reload con
// cache-bust. Sin esto, el navegador puede quedarse con un index.html viejo
// que referencia chunks JS que ya no existen → pantalla en blanco.
export const hardReloadAfterUpdate = async () => {
  try {
    if ("serviceWorker" in navigator) {
      const regs = await navigator.serviceWorker.getRegistrations();
      await Promise.all(regs.map(r => r.unregister().catch(() => {})));
    }
  } catch { /* ignore */ }
  try {
    if (typeof caches !== "undefined" && caches.keys) {
      const keys = await caches.keys();
      await Promise.all(keys.map(k => caches.delete(k).catch(() => false)));
    }
  } catch { /* ignore */ }
  // Cache-bust: fuerza al navegador a pedir index.html nuevo.
  const url = new URL(window.location.href);
  url.searchParams.set("_v", Date.now().toString());
  window.location.replace(url.toString());
};

// AI Context (Contexto para la próxima IA)
export const getAiContext = () => api.get("/ai-context").then(r => r.data);
export const saveAiContext = (content) => api.post("/ai-context", { content }).then(r => r.data);
export const resetAiContext = () => api.post("/ai-context/reset").then(r => r.data);



// ─── Admin: user management (Soporte avanzado > Usuarios) ───────────────
const adminHeaders = (password) => ({ headers: { "X-Admin-Password": password || "" } });
export const adminListUsers   = (pwd)               => api.get("/admin/users", adminHeaders(pwd)).then(r => r.data);
export const adminDisableUser = (pwd, userId)       => api.post(`/admin/users/${userId}/disable`, {}, adminHeaders(pwd)).then(r => r.data);
export const adminEnableUser  = (pwd, userId)       => api.post(`/admin/users/${userId}/enable`, {}, adminHeaders(pwd)).then(r => r.data);
export const adminRevokePlan  = (pwd, userId)       => api.post(`/admin/users/${userId}/revoke`, {}, adminHeaders(pwd)).then(r => r.data);
export const adminGrantPlan   = (pwd, userId, plan, months=1) => api.post(`/admin/users/${userId}/grant`, { plan, months }, adminHeaders(pwd)).then(r => r.data);
export const adminDeleteUser  = (pwd, userId)       => api.delete(`/admin/users/${userId}`, adminHeaders(pwd)).then(r => r.data);

// ─── Admin: PayPal credentials management ───────────────────────────────
export const adminGetPaypalConfig    = (pwd)          => api.get("/admin/paypal/config", adminHeaders(pwd)).then(r => r.data);
export const adminUpdatePaypalConfig = (pwd, payload) => api.patch("/admin/paypal/config", payload, adminHeaders(pwd)).then(r => r.data);
export const adminTestPaypalConfig   = (pwd)          => api.post("/admin/paypal/test", {}, adminHeaders(pwd)).then(r => r.data);

// ─── Admin: Google Sign-In credentials management ───────────────────────
export const adminGetGoogleLoginConfig    = (pwd)          => api.get("/admin/google-login/config", adminHeaders(pwd)).then(r => r.data);
export const adminUpdateGoogleLoginConfig = (pwd, payload) => api.patch("/admin/google-login/config", payload, adminHeaders(pwd)).then(r => r.data);
export const getGoogleAuthConfig          = ()             => api.get("/auth/google-config").then(r => r.data);

// ─── Error Reporting / Incidencias ──────────────────────────────────────
export const reportErrorToServer = (payload) => api.post("/errors/report", payload).then(r => r.data);
export const listErrors = (includeResolved = false) =>
  api.get("/errors", { params: { include_resolved: includeResolved } }).then(r => r.data);
export const resolveError = (id) => api.post(`/errors/${id}/resolve`).then(r => r.data);
export const deleteError = (id) => api.delete(`/errors/${id}`).then(r => r.data);
export const clearResolvedErrors = () => api.post("/errors/clear-resolved").then(r => r.data);
export const getErrorSettings = () => api.get("/errors/settings").then(r => r.data);
export const updateErrorSettings = (data) => api.put("/errors/settings", data).then(r => r.data);
export const getUpdateLastResult = (clear = false) =>
  api.get("/updates/last-result", { params: { clear } }).then(r => r.data);

