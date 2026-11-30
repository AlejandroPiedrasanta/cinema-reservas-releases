// Herramientas de imagen en el navegador (sin servidor):
//  - shrinkImage: achica una foto antes de subirla (menos espacio en la base y en la nube).
//  - removeBackground: quita el fondo (modelo de IA que corre en el propio navegador).

const loadImg = (src) => new Promise((ok, fail) => {
  const im = new Image();
  im.onload = () => ok(im);
  im.onerror = () => fail(new Error("No se pudo leer la imagen."));
  im.src = src;
});

/** Devuelve un File más liviano (máx. `max` px de lado). PNG si se pide conservar transparencia. */
export async function shrinkImage(file, { max = 640, keepAlpha = false, quality = 0.86 } = {}) {
  if (!file || !file.type?.startsWith("image/")) throw new Error("Elige una imagen (JPG, PNG o WEBP).");
  if (file.type === "image/gif") return file;
  const url = URL.createObjectURL(file);
  try {
    const im = await loadImg(url);
    const scale = Math.min(1, max / Math.max(im.naturalWidth, im.naturalHeight));
    const w = Math.round(im.naturalWidth * scale), h = Math.round(im.naturalHeight * scale);
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    const ctx = c.getContext("2d");
    if (!keepAlpha) { ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, w, h); }
    ctx.drawImage(im, 0, 0, w, h);
    const type = keepAlpha ? "image/png" : "image/jpeg";
    const blob = await new Promise((ok) => c.toBlob(ok, type, quality));
    if (!blob) return file;
    const name = (file.name || "imagen").replace(/\.\w+$/, "") + (keepAlpha ? ".png" : ".jpg");
    return new File([blob], name, { type });
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** Recorta los bordes transparentes (después de quitar el fondo) para que el objeto llene el espacio. */
export async function trimTransparent(file, pad = 8) {
  const url = URL.createObjectURL(file);
  try {
    const im = await loadImg(url);
    const c = document.createElement("canvas");
    c.width = im.naturalWidth; c.height = im.naturalHeight;
    const ctx = c.getContext("2d");
    ctx.drawImage(im, 0, 0);
    const { data, width, height } = ctx.getImageData(0, 0, c.width, c.height);
    let x0 = width, y0 = height, x1 = -1, y1 = -1;
    for (let y = 0; y < height; y += 2) {
      for (let x = 0; x < width; x += 2) {
        if (data[(y * width + x) * 4 + 3] > 16) {
          if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
        }
      }
    }
    if (x1 < 0) return file;
    x0 = Math.max(0, x0 - pad); y0 = Math.max(0, y0 - pad);
    x1 = Math.min(width - 1, x1 + pad); y1 = Math.min(height - 1, y1 + pad);
    const out = document.createElement("canvas");
    out.width = x1 - x0 + 1; out.height = y1 - y0 + 1;
    out.getContext("2d").drawImage(c, x0, y0, out.width, out.height, 0, 0, out.width, out.height);
    const blob = await new Promise((ok) => out.toBlob(ok, "image/png"));
    return blob ? new File([blob], file.name.replace(/\.\w+$/, "") + ".png", { type: "image/png" }) : file;
  } finally {
    URL.revokeObjectURL(url);
  }
}

/**
 * Quita el fondo de una imagen con IA en el navegador (gratis, sin enviar la foto a ningún
 * servidor). La primera vez descarga el modelo (~40 MB) y luego queda en caché.
 * onProgress(0..100) opcional.
 */
export async function removeBackground(file, onProgress) {
  const mod = await import(/* @vite-ignore */ "https://cdn.jsdelivr.net/npm/@imgly/background-removal@1.7.0/+esm");
  const fn = mod.removeBackground || mod.default;
  const blob = await fn(file, {
    output: { format: "image/png" },
    progress: (key, cur, total) => { if (onProgress && total) onProgress(Math.round((cur / total) * 100)); },
  });
  return new File([blob], (file.name || "imagen").replace(/\.\w+$/, "") + "-sin-fondo.png", { type: "image/png" });
}
