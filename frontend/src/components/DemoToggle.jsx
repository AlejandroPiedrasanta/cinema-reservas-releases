// Interruptor «Activar demo» del Panel: crea 40 reservas y 8 socios de ejemplo para mostrar
// la app; al apagarlo se borran solo esos (los datos reales no se tocan).
import { useEffect, useState } from "react";
import { Loader2, Sparkles } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import { apiMsg } from "@/lib/apiMsg";
import { api, clearApiCache } from "@/lib/api";

export default function DemoToggle({ onChanged }) {
  const { toast } = useToast();
  const [on, setOn] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/demo/status").then((r) => setOn(!!r.data.active)).catch(() => {}); }, []);

  const toggle = async () => {
    if (busy) return;
    setBusy(true);
    try {
      const r = await api.post(on ? "/demo/disable" : "/demo/enable", null, { timeout: 60000 });
      const now = !!r.data.active;
      setOn(now);
      clearApiCache();
      toast(now
        ? { title: "Demo activado", description: "Se agregaron 40 reservas y 8 socios de ejemplo." }
        : { title: "Demo desactivado", description: "Se quitaron los datos de ejemplo. Tus datos siguen intactos." });
      onChanged?.(now);
    } catch (e) {
      toast({ title: "No se pudo", description: apiMsg(e), variant: "destructive" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <button type="button" role="switch" aria-checked={on} onClick={toggle} disabled={busy} data-testid="demo-toggle"
      title={on ? "Quitar los datos de ejemplo" : "Llenar la app con 40 reservas de ejemplo"}
      className={`flex items-center gap-2.5 pl-3.5 pr-2 py-2 rounded-full text-xs font-black transition-colors border ${on ? "bg-amber-50 border-amber-200 text-amber-800" : "bg-white/80 border-white text-slate-600 hover:text-slate-900"}`}>
      {busy ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} className={on ? "text-amber-500" : "text-slate-400"} />}
      {on ? "Demo activo" : "Activar demo"}
      <span className={`relative w-10 h-6 rounded-full transition-colors ${on ? "bg-amber-500" : "bg-slate-300"}`}>
        <span className={`absolute top-0.5 w-5 h-5 rounded-full bg-white shadow transition-all ${on ? "left-[18px]" : "left-0.5"}`} />
      </span>
    </button>
  );
}
