// Tarjeta «Comprobantes»: conecta Cinema Reservas con el programa Comprobantes de Cinema
// Productions (clientes, pagos e imágenes de comprobante pasan solos entre los dos).
// Habla con /api/comprobantes/*. Si el servidor no trae la sincronización, no se muestra.
import { useEffect, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Receipt, Check, Loader2, RefreshCw, FolderOpen, AlertTriangle, Link2 } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import { apiMsg } from "@/lib/apiMsg";
import { api, clearApiCache } from "@/lib/api";

const ago = (iso) => {
  if (!iso) return "";
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 10) return "ahora";
  if (s < 60) return `hace ${s} s`;
  if (s < 3600) return `hace ${Math.round(s / 60)} min`;
  return `hace ${Math.round(s / 3600)} h`;
};

export default function ComprobantesCard() {
  const { toast } = useToast();
  const [st, setSt] = useState(null);
  const [busy, setBusy] = useState("");
  const [editPath, setEditPath] = useState(false);
  const [path, setPath] = useState("");
  const [confirmResync, setConfirmResync] = useState(false);
  const timer = useRef(null);

  const load = () => api.get("/comprobantes/sync").then((r) => setSt(r.data)).catch(() => setSt({ disponible: false }));
  useEffect(() => {
    load();
    timer.current = setInterval(() => { if (document.visibilityState === "visible") load(); }, 5000);
    return () => clearInterval(timer.current);
  }, []);

  const run = async (key, url, body, okMsg) => {
    setBusy(key);
    try {
      const r = await api.post(url, body ?? {}, { timeout: 120000 });
      setSt(r.data);
      clearApiCache();
      if (okMsg) toast({ title: typeof okMsg === "function" ? okMsg(r.data) : okMsg });
      return r.data;
    } catch (e) {
      toast({ title: "No se pudo", description: apiMsg(e), variant: "destructive" });
    } finally {
      setBusy("");
    }
  };

  if (!st) return <div className="h-40 rounded-[28px] glass animate-pulse" />;
  if (!st.disponible) return null;

  const on = !!st.conectado;
  const found = !!st.encontrado;
  const status = !found ? { c: "text-amber-700", t: "No se encontró Comprobantes en este equipo. Instálalo o elige dónde está." }
    : st.error ? { c: "text-rose-600", t: `Error: ${st.error}` }
      : on ? { c: "text-emerald-600", t: `Conectado · revisado ${ago(st.ultima)}` }
        : { c: "text-slate-400", t: "Apagado: los cambios no se pasan entre los programas" };

  return (
    <div className="rounded-[28px] overflow-hidden shadow-xl bg-white" data-testid="comprobantes-card">
      <div className="p-5 text-white relative transition-[background] duration-300"
        style={{ background: on ? "linear-gradient(135deg,#f59e0b,#f97316)" : "linear-gradient(135deg,#94a3b8,#cbd5e1)" }}>
        <div className="flex items-start justify-between gap-3">
          <Receipt size={34} />
          <button type="button" role="switch" aria-checked={on} aria-label="Conectar con Comprobantes"
            disabled={!found || !!busy} data-testid="comprobantes-switch"
            onClick={() => run("switch", on ? "/comprobantes/desconectar" : "/comprobantes/conectar", {},
              on ? "Desconectado de Comprobantes" : "Conectado: Reservas y Comprobantes ya están iguales")}
            className={`relative w-[52px] h-[30px] rounded-full transition-colors shrink-0 disabled:opacity-60 ${on ? "bg-white/95" : "bg-white/40"}`}>
            <span className={`absolute top-[3px] w-6 h-6 rounded-full shadow transition-all flex items-center justify-center ${on ? "left-[25px] bg-orange-500" : "left-[3px] bg-white"}`}>
              {busy === "switch" && <Loader2 size={12} className="animate-spin text-white" />}
            </span>
          </button>
        </div>
        <p className="mt-5 text-2xl font-black" style={{ fontFamily: "Cabinet Grotesk, sans-serif" }}>Comprobantes</p>
        <p className="text-sm text-white/90">Conecta con tu programa de comprobantes: clientes, pagos e imágenes pasan solos.</p>
      </div>

      <div className="p-4 space-y-3">
        <p className={`text-xs font-bold flex items-start gap-1.5 ${status.c}`}>
          {!found || st.error ? <AlertTriangle size={13} className="shrink-0 mt-px" /> : on ? <Check size={13} className="shrink-0 mt-px" /> : null}
          <span className="min-w-0 break-words">{status.t}</span>
        </p>

        {found && (
          <div className="grid grid-cols-2 gap-2">
            <div className="rounded-2xl bg-slate-50 px-3 py-2.5">
              <p className="text-xl font-black text-slate-900 leading-none" style={{ fontFamily: "Cabinet Grotesk, sans-serif" }}>{st.clientes ?? 0}</p>
              <p className="text-[11px] font-bold text-slate-500 mt-1">clientes en Comprobantes</p>
            </div>
            <div className="rounded-2xl bg-slate-50 px-3 py-2.5">
              <p className="text-xl font-black text-slate-900 leading-none flex items-center gap-1.5" style={{ fontFamily: "Cabinet Grotesk, sans-serif" }}>
                <Link2 size={16} className="text-orange-500" />{st.enlazados ?? 0}
              </p>
              <p className="text-[11px] font-bold text-slate-500 mt-1">enlazados con tus reservas</p>
            </div>
          </div>
        )}

        <div className="pt-1 border-t border-slate-100">
          <p className="text-[10px] font-black uppercase tracking-wider text-slate-400 flex items-center gap-1.5 mt-2"><FolderOpen size={12} /> Archivo de Comprobantes</p>
          {!editPath ? (
            <div className="flex items-center gap-2 mt-1">
              <p className="flex-1 min-w-0 text-[11px] text-slate-600 font-mono truncate" title={st.ruta}>{st.ruta || "—"}</p>
              <button type="button" onClick={() => { setPath(st.ruta || ""); setEditPath(true); }}
                className="shrink-0 text-[11px] font-black text-orange-600 hover:text-orange-700">Cambiar</button>
            </div>
          ) : (
            <form className="mt-1.5 space-y-1.5" onSubmit={async (e) => {
              e.preventDefault();
              const r = await run("path", "/comprobantes/ubicacion", { ruta: path.trim() }, "Ubicación guardada");
              if (r) setEditPath(false);
            }}>
              <div className="flex gap-2">
                <input value={path} onChange={(e) => setPath(e.target.value)} autoFocus placeholder="Ruta de historial.db o su carpeta"
                  className="flex-1 min-w-0 bg-white border border-slate-200 rounded-xl px-3 py-2 text-xs font-mono text-slate-800 focus:outline-none focus:ring-2 focus:ring-orange-300" />
                <button type="submit" disabled={busy === "path"} className="shrink-0 px-3 rounded-xl btn-primary text-white text-xs font-bold disabled:opacity-60">
                  {busy === "path" ? <Loader2 size={13} className="animate-spin" /> : "Guardar"}
                </button>
              </div>
              <div className="flex items-center justify-between">
                <p className="text-[10px] text-slate-500">Vacío = la ubicación normal del programa.</p>
                <button type="button" onClick={() => setEditPath(false)} className="text-[11px] font-bold text-slate-500">Cancelar</button>
              </div>
            </form>
          )}
        </div>

        {found && (
          <AnimatePresence mode="wait" initial={false}>
            {!confirmResync ? (
              <motion.button key="b" type="button" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
                onClick={() => setConfirmResync(true)} disabled={!!busy}
                className="flex items-center gap-1.5 text-xs font-bold text-orange-600 hover:text-orange-700 disabled:opacity-60">
                <RefreshCw size={13} className={busy === "resync" ? "animate-spin" : ""} /> Resincronizar todo
              </motion.button>
            ) : (
              <motion.div key="c" initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
                className="rounded-2xl bg-amber-50 border border-amber-200 p-3 text-[11px] text-amber-900 space-y-2">
                <p>Se vuelven a pasar todos los clientes, pagos e imágenes en los dos sentidos. Lo borrado en un solo programa se vuelve a crear.</p>
                <div className="flex gap-2">
                  <button type="button" onClick={async () => {
                    setConfirmResync(false);
                    await run("resync", "/comprobantes/resincronizar", {}, (s) => `Listo: ${s.hechos || 0} cambio(s) · ${s.enlazados || 0} clientes enlazados`);
                  }} className="px-3 py-1.5 rounded-xl bg-amber-500 text-white font-black">Sí, resincronizar</button>
                  <button type="button" onClick={() => setConfirmResync(false)} className="px-3 py-1.5 rounded-xl bg-white font-bold text-slate-600">Cancelar</button>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        )}
      </div>
    </div>
  );
}
