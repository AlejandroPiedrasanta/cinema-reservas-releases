import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, Sparkles, Loader2, RefreshCw, AlertTriangle, ArrowDownCircle, ShieldCheck } from "lucide-react";
import { useSettings } from "@/context/SettingsContext";
import { useToast } from "@/hooks/use-toast";
import { apiMsg } from "@/lib/apiMsg";
import { checkGithubUpdates, applyGithubUpdate, getUpdateProgress, getUpdatesHistory } from "@/lib/api";
import { PENDING_KEY } from "@/components/GithubUpdateNotifier";

function fmtDate(iso) {
  if (!iso) return "";
  try { return new Date(iso).toLocaleDateString("es-GT", { day: "numeric", month: "long", year: "numeric" }); }
  catch { return ""; }
}

/** Convierte las notas de la versión (markdown sencillo) en una lista de frases. */
function notesToItems(md) {
  return (md || "")
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !/^#{1,6}\s/.test(l) && !/^para empezar/i.test(l))
    .map((l) => l.replace(/^[-*•]\s+/, "")
      .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")          // [texto](enlace) → texto
      .replace(/\*\*(.+?)\*\*/g, "$1").replace(/\*([^*]+)\*/g, "$1").replace(/(^|\s)_([^_]+)_/g, "$1$2")
      .replace(/`([^`]+)`/g, "$1"))
    .filter((l) => l.length > 2)
    .slice(0, 12);
}

/**
 * Actualizaciones, versión simple (app instalada con licencia): estado claro, un botón para
 * actualizar y las novedades de cada versión en lenguaje sencillo.
 */
export default function UpdatesSimple({ localVersion }) {
  const { toast } = useToast();
  const { autoCheckUpdates, changeAutoCheckUpdates } = useSettings();
  const [state, setState] = useState("checking");    // checking | latest | available | installing | error
  const [remote, setRemote] = useState("");
  const [error, setError] = useState("");
  const [errKind, setErrKind] = useState("check");    // check | install
  const [restarting, setRestarting] = useState(false);
  const [progress, setProgress] = useState(null);
  const [history, setHistory] = useState([]);
  const timer = useRef(null);

  const check = useCallback(async () => {
    setState("checking"); setError("");
    try {
      const r = await checkGithubUpdates();
      setRemote(r.remote_version || "");
      setState(r.has_updates ? "available" : "latest");
    } catch (e) {
      setError(apiMsg(e, "No se pudo revisar. Comprueba tu conexión a internet."));
      setErrKind("check");
      setState("error");
    }
  }, []);

  useEffect(() => {
    check();
    getUpdatesHistory().then((h) => {
      const list = (h || []).filter((v) => v.created_at);
      setHistory(list);
    }).catch(() => {});
    return () => clearInterval(timer.current);
  }, [check]);

  const install = async () => {
    setState("installing"); setProgress({ percent: 0, stage: "downloading" }); setRestarting(false);
    // marca: al volver a abrirse, la app confirma «Se actualizó a la versión X»
    try { localStorage.setItem(PENDING_KEY, JSON.stringify({ from: localVersion, to: remote, at: Date.now() })); } catch { /* ignore */ }
    clearInterval(timer.current);
    timer.current = setInterval(async () => {
      try { setProgress(await getUpdateProgress()); } catch { /* la app se está cerrando */ }
    }, 700);
    try {
      const r = await applyGithubUpdate(true);
      if (r.restarted) {
        setRestarting(true);                             // el instalador cierra y reabre la app
        return;
      }
      clearInterval(timer.current);
      try { localStorage.removeItem(PENDING_KEY); } catch { /* ignore */ }
      if (r.download_url) {
        window.open(r.download_url, "_blank");
        setState("available");
        toast({ title: "Descargando la versión nueva", description: r.message });
      } else {
        setState("latest");
        toast({ title: r.message || "Ya tienes la versión más reciente" });
      }
    } catch (e) {
      // si la app ya se estaba cerrando para instalar, no es un error
      if (!e?.response && (e?.code === "ERR_NETWORK" || e?.code === "ECONNABORTED")) { setRestarting(true); return; }
      clearInterval(timer.current);
      try { localStorage.removeItem(PENDING_KEY); } catch { /* ignore */ }
      setError(apiMsg(e, "No se pudo instalar la actualización. Inténtalo de nuevo."));
      setErrKind("install");
      setState("error");
    }
  };

  const pct = Math.max(3, Math.min(100, Math.round(progress?.percent || 0)));
  // Paso actual: 0 descargando · 1 instalando · 2 abriendo de nuevo
  const step = restarting ? 2 : (progress?.stage === "installing" || progress?.stage === "done") ? 1 : 0;
  const stageText = "No cierres nada: la app se cerrará un momento y volverá a abrirse sola.";

  const [showNews, setShowNews] = useState(false);
  const newsFor = state === "available" || state === "installing" ? remote : localVersion;
  const newsItem = history.find((v) => v.version === newsFor) || history[0];
  const news = notesToItems(newsItem?.body);

  const look = {
    checking: { color: "#94a3b8", icon: <Loader2 size={44} className="animate-spin" />, title: "Buscando…", sub: `Tienes la versión ${localVersion}` },
    latest: { color: "#10b981", icon: <CheckCircle2 size={44} />, title: "Estás al día", sub: `Versión ${localVersion}` },
    available: { color: "#7c3aed", icon: <Sparkles size={44} />, title: "Versión nueva", sub: `Tienes la ${localVersion}. Ya salió la ${remote}.` },
    installing: { color: "#7c3aed", icon: step === 0 ? <span className="text-2xl font-black">{pct}%</span> : <Loader2 size={44} className="animate-spin" />,
      title: `Actualizando a la ${remote}`, sub: stageText },
    error: { color: "#f59e0b", icon: <AlertTriangle size={44} />, title: errKind === "install" ? "No se pudo actualizar" : "No se pudo revisar", sub: error },
  }[state];
  const C = 289;   // perímetro del círculo (r = 46)

  return (
    <div className="max-w-md mx-auto space-y-4" data-testid="updates-simple">
      <div className="rounded-[32px] bg-white shadow-xl px-6 py-9 text-center" data-testid={`updates-state-${state}`}>
        <div className="relative mx-auto w-36 h-36 rounded-full flex items-center justify-center" style={{ color: look.color }}>
          <svg className="absolute inset-0 -rotate-90" viewBox="0 0 100 100" aria-hidden="true">
            <circle cx="50" cy="50" r="46" fill="none" stroke="#e2e8f0" strokeWidth="6" />
            <circle cx="50" cy="50" r="46" fill="none" stroke={look.color} strokeWidth="6" strokeLinecap="round"
              strokeDasharray={C} strokeDashoffset={state === "installing" ? C - (C * pct) / 100 : 0}
              style={{ transition: "stroke-dashoffset .5s, stroke .3s" }} />
          </svg>
          {look.icon}
        </div>
        <p className="mt-6 text-3xl font-black text-slate-900" style={{ fontFamily: "Cabinet Grotesk, sans-serif" }}>{look.title}</p>
        <p className="text-sm text-slate-500 mt-1 break-words">{look.sub}</p>

        {state === "installing" && (
          <ol className="mt-5 space-y-2 text-left max-w-[260px] mx-auto" data-testid="updates-steps">
            {["Descargando", "Instalando", "Abriendo de nuevo"].map((l, i) => (
              <li key={l} className={`flex items-center gap-3 text-sm font-bold ${i < step ? "text-emerald-600" : i === step ? "text-slate-900" : "text-slate-300"}`}>
                <span className={`w-6 h-6 rounded-full flex items-center justify-center text-[11px] font-black shrink-0 ${i < step ? "bg-emerald-100" : i === step ? "btn-primary text-white" : "bg-slate-100"}`}>
                  {i < step ? <CheckCircle2 size={14} /> : i === step ? <Loader2 size={12} className="animate-spin" /> : i + 1}
                </span>
                {l}{i === 0 && step === 0 ? ` · ${pct}%` : ""}
              </li>
            ))}
          </ol>
        )}

        <div className="mt-6">
          {state === "available" && (
            <button type="button" onClick={install} data-testid="updates-install"
              className="w-full py-3.5 rounded-2xl btn-primary text-white font-black flex items-center justify-center gap-2">
              <ArrowDownCircle size={18} /> Actualizar ahora
            </button>
          )}
          {state === "error" && errKind === "install" && (
            <button type="button" onClick={install} data-testid="updates-retry"
              className="w-full py-3.5 rounded-2xl btn-primary text-white font-black flex items-center justify-center gap-2 mb-2">
              <ArrowDownCircle size={18} /> Intentar de nuevo
            </button>
          )}
          {(state === "latest" || state === "error") && (
            <button type="button" onClick={check} data-testid="updates-check"
              className="w-full py-3 rounded-2xl bg-slate-100 hover:bg-slate-200 text-slate-700 font-black text-sm flex items-center justify-center gap-2">
              <RefreshCw size={15} /> Buscar de nuevo
            </button>
          )}
        </div>
        {state === "available" && (
          <p className="mt-3 flex items-center justify-center gap-1.5 text-[11px] text-slate-500">
            <ShieldCheck size={13} className="text-emerald-600 shrink-0" /> Tus reservas y ajustes se conservan.
          </p>
        )}

        {newsItem && (
          <button type="button" onClick={() => setShowNews((v) => !v)} data-testid="updates-news-toggle"
            className="mt-4 text-sm font-bold text-indigo-600 hover:text-indigo-800">
            {showNews ? "Ocultar novedades" : "¿Qué hay de nuevo?"}
          </button>
        )}
      </div>

      {showNews && newsItem && (
        <div className="rounded-[28px] bg-white shadow-xl p-5" data-testid="updates-news">
          <div className="flex items-center justify-between gap-3 mb-3">
            <p className="text-lg font-black text-slate-900" style={{ fontFamily: "Cabinet Grotesk, sans-serif" }}>Novedades de la {newsItem.version}</p>
            <span className="text-xs text-slate-400 shrink-0">{fmtDate(newsItem.created_at)}</span>
          </div>
          {news.length ? (
            <ul className="space-y-2">
              {news.map((t, i) => <li key={i} className="flex gap-2 text-sm text-slate-600 leading-snug"><span className="text-indigo-500">•</span><span>{t}</span></li>)}
            </ul>
          ) : <p className="text-sm text-slate-500">Mejoras y correcciones.</p>}
        </div>
      )}

      <label className="flex items-center justify-center gap-2 text-xs text-slate-500 cursor-pointer select-none">
        <input type="checkbox" checked={!!autoCheckUpdates} onChange={(e) => changeAutoCheckUpdates(e.target.checked)}
          data-testid="auto-check-toggle" className="accent-indigo-600" />
        Avisarme de versiones nuevas al abrir la app
      </label>
    </div>
  );
}

