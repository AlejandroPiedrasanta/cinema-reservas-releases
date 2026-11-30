// ¿Dónde se guardan tus datos? Dos tarjetas que se deslizan (en el celular) con su
// interruptor: «En esta PC» y «En la nube». Se pueden activar las dos a la vez: la PC trabaja
// con su copia local y la sincroniza con MongoDB Atlas (ver /api/storage/modes en app.py).
import { useEffect, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { HardDrive, Cloud, Check, Loader2, Smartphone, WifiOff, RefreshCw, AlertTriangle } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import DataLocation from "@/components/DataLocation";
import { apiMsg } from "@/lib/apiMsg";
import { clearApiCache, getStorageModes, setStorageModes, syncStorageNow } from "@/lib/api";

function Switch({ on, onChange, label, testId, busy }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} data-testid={testId} disabled={busy}
      onClick={(e) => { e.stopPropagation(); onChange(!on); }}
      className={`relative w-[52px] h-[30px] rounded-full transition-colors shrink-0 disabled:opacity-60 ${on ? "bg-white/95" : "bg-white/40"}`}>
      <span className={`absolute top-[3px] w-6 h-6 rounded-full shadow transition-all flex items-center justify-center ${on ? "left-[25px] btn-primary" : "left-[3px] bg-white"}`}>
        {busy && <Loader2 size={12} className="animate-spin text-white" />}
      </span>
    </button>
  );
}

const ago = (iso) => {
  if (!iso) return "";
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 10) return "ahora";
  if (s < 60) return `hace ${s} s`;
  if (s < 3600) return `hace ${Math.round(s / 60)} min`;
  return `hace ${Math.round(s / 3600)} h`;
};

export default function StorageModes() {
  const { toast } = useToast();
  const [st, setSt] = useState(null);
  const [askUrl, setAskUrl] = useState(false);
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [idx, setIdx] = useState(0);
  const track = useRef(null);

  const load = () => getStorageModes().then(setSt).catch(() => {});
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, []);

  const apply = async (local, cloud, newUrl) => {
    setErr("");
    if (!local && !cloud) {
      toast({ title: "Deja al menos una activa", description: "Si apagas las dos, tus datos no se guardarían." });
      return;
    }
    if (cloud && !st?.has_url && !newUrl) { setAskUrl(true); return; }
    setBusy(cloud !== st?.cloud ? "cloud" : "local");
    try {
      const r = await setStorageModes({ local, cloud, url: newUrl || undefined });
      setSt(r);
      setAskUrl(false);
      setUrl("");
      clearApiCache();
      toast({ title: r.message });
    } catch (e) {
      const m = apiMsg(e, "No se pudo cambiar.");
      if (askUrl || newUrl) setErr(m); else toast({ title: "No se pudo", description: m, variant: "destructive" });
    } finally {
      setBusy("");
    }
  };

  const syncNow = async () => {
    setBusy("sync");
    try {
      const r = await syncStorageNow();
      clearApiCache();
      toast({ title: "Sincronizado", description: `${r.pushed || 0} subidos · ${r.pulled || 0} bajados` });
      load();
    } catch (e) {
      toast({ title: "No se pudo sincronizar", description: apiMsg(e), variant: "destructive" });
    } finally {
      setBusy("");
    }
  };

  const onScroll = () => {
    const el = track.current;
    if (el && el.firstChild) setIdx(Math.round(el.scrollLeft / (el.firstChild.offsetWidth + 16)));
  };
  const go = (i) => {
    const el = track.current;
    if (el && el.firstChild) el.scrollTo({ left: i * (el.firstChild.offsetWidth + 16), behavior: "smooth" });
  };

  if (!st) return <div className="h-64 rounded-[28px] glass animate-pulse" data-testid="storage-modes" />;

  if (st.cloud_runtime) {
    return (
      <div className="rounded-[28px] overflow-hidden shadow-xl bg-white" data-testid="storage-modes">
        <div className="p-5 text-white" style={{ background: "linear-gradient(135deg,#0ea5e9,#14b8a6)" }}>
          <Cloud size={34} />
          <p className="mt-4 text-2xl font-black" style={{ fontFamily: "Cabinet Grotesk, sans-serif" }}>En la nube</p>
          <p className="text-sm text-white/90">Estás usando la versión en la nube: tus datos están en MongoDB Atlas y la PC los recibe sola.</p>
        </div>
      </div>
    );
  }

  const sync = st.sync;
  const counts = st.counts || {};
  const localStatus = st.local
    ? `${counts.reservations ?? 0} reservas · ${counts.socios ?? 0} socios · copia diaria`
    : "Apagado: la PC usa la nube directamente";
  const cloudStatus = !st.cloud ? "Apagado"
    : st.mode === "cloud" ? "Conectado directamente"
      : sync?.status === "error" ? `Sin conexión: ${sync.error || "se reintenta solo"}`
        : sync?.status === "syncing" ? "Sincronizando…"
          : sync?.last_ok ? `Sincronizado ${ago(sync.last_ok)}` : "Conectando…";
  const cloudBad = st.cloud && sync?.status === "error";

  const cards = [
    { k: "local", icon: HardDrive, title: "En esta PC", desc: "Rápido, privado y funciona sin internet.", on: st.local,
      toggle: (v) => apply(v, st.cloud), grad: "linear-gradient(135deg,#6366f1,#8b5cf6)", status: localStatus },
    { k: "cloud", icon: Cloud, title: "En la nube", desc: "PC y celular con los mismos datos, en cualquier lugar.", on: st.cloud,
      toggle: (v) => apply(st.local, v), grad: "linear-gradient(135deg,#0ea5e9,#14b8a6)", status: cloudStatus },
  ];

  return (
    <div className="space-y-4" data-testid="storage-modes">
      <div ref={track} onScroll={onScroll}
        className="flex md:grid md:grid-cols-2 gap-4 overflow-x-auto md:overflow-visible snap-x snap-mandatory pb-2 -mx-4 px-4 md:mx-0 md:px-0 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {cards.map((c) => (
          <div key={c.k} className="snap-center shrink-0 w-[85%] md:w-auto rounded-[28px] overflow-hidden shadow-xl bg-white flex flex-col" data-testid={`storage-card-${c.k}`}>
            <div className="p-5 text-white relative transition-[background] duration-300"
              style={{ background: c.on ? c.grad : "linear-gradient(135deg,#94a3b8,#cbd5e1)" }}>
              <div className="flex items-start justify-between">
                <c.icon size={34} />
                <Switch on={c.on} onChange={c.toggle} label={c.title} testId={`storage-switch-${c.k}`} busy={busy === c.k} />
              </div>
              <p className="mt-6 text-2xl font-black" style={{ fontFamily: "Cabinet Grotesk, sans-serif" }}>{c.title}</p>
              <p className="text-sm text-white/90">{c.desc}</p>
            </div>
            <div className="p-4 flex-1">
              <p className={`text-xs font-bold flex items-start gap-1.5 ${c.k === "cloud" && cloudBad ? "text-amber-700" : c.on ? "text-emerald-600" : "text-slate-400"}`}>
                {c.k === "cloud" && cloudBad ? <AlertTriangle size={13} className="shrink-0 mt-px" /> : c.on ? <Check size={13} className="shrink-0 mt-px" /> : null}
                <span className="min-w-0 break-words">{c.status}</span>
              </p>
              {c.k === "local" && (
                <>
                  <p className="text-[11px] text-slate-500 mt-2 flex items-center gap-1.5"><WifiOff size={12} /> Sigue funcionando aunque se vaya el internet</p>
                  {st.local && <DataLocation compact />}
                </>
              )}
              {c.k === "cloud" && st.cloud && (
                <>
                  <p className="text-[11px] text-slate-500 mt-2 flex items-center gap-1.5"><Smartphone size={12} /> Ábrelo en el celular con tu dirección de Render</p>
                  {st.mode === "both" && (
                    <button onClick={syncNow} disabled={busy === "sync"} data-testid="storage-sync-now"
                      className="mt-3 flex items-center gap-1.5 text-xs font-bold text-sky-700 hover:text-sky-900 disabled:opacity-60">
                      <RefreshCw size={13} className={busy === "sync" ? "animate-spin" : ""} /> Sincronizar ahora
                    </button>
                  )}
                </>
              )}
              <AnimatePresence>
                {c.k === "cloud" && askUrl && !st.cloud && (
                  <motion.form initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}
                    className="space-y-2 mt-3 overflow-hidden" onSubmit={(e) => { e.preventDefault(); apply(st.local, true, url.trim()); }}>
                    <label className="text-[11px] font-bold text-slate-600 block" htmlFor="atlas-url">Dirección de tu base en Atlas</label>
                    <div className="flex gap-2">
                      <input id="atlas-url" value={url} onChange={(e) => { setUrl(e.target.value); setErr(""); }} autoFocus
                        placeholder="mongodb+srv://usuario:clave@cluster0…" data-testid="storage-atlas-url"
                        className="flex-1 min-w-0 bg-white border border-slate-200 rounded-xl px-3 py-2.5 text-xs font-mono text-slate-800 placeholder-slate-300 focus:outline-none focus:ring-2 focus:ring-sky-300" />
                      <button type="submit" disabled={!url.trim() || busy === "cloud"} data-testid="storage-connect"
                        className="shrink-0 px-4 rounded-xl btn-primary text-white text-xs font-bold flex items-center gap-1.5 disabled:opacity-60">
                        {busy === "cloud" && <Loader2 size={13} className="animate-spin" />} Conectar
                      </button>
                    </div>
                    {err && <p className="text-[11px] text-rose-600 font-semibold">{err}</p>}
                    <p className="text-[10px] text-slate-500">La encuentras en Atlas › Connect › Drivers. Cambia &lt;db_password&gt; por tu contraseña.</p>
                  </motion.form>
                )}
              </AnimatePresence>
            </div>
          </div>
        ))}
      </div>
      <div className="flex md:hidden justify-center gap-1.5">
        {cards.map((c, i) => (
          <button key={c.k} aria-label={c.title} onClick={() => go(i)}
            className={`h-2 rounded-full transition-all ${idx === i ? "w-6 btn-primary" : "w-2 bg-slate-300"}`} />
        ))}
      </div>
    </div>
  );
}
