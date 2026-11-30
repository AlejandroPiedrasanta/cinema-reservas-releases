import { useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import { QRCodeSVG } from "qrcode.react";
import { Smartphone, Loader2, Copy, Check, Send, RefreshCw, LogOut, AlertTriangle, Lock, Wifi, Eye, EyeOff, Info } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import { Section } from "@/components/appearance/SectionShell";
import { apiMsg } from "@/lib/apiMsg";
import { getRemoteStatus, setRemoteEnabled, setRemoteNotify, sendRemoteLink, restartRemote, logoutAllRemote } from "@/lib/api";

const inputCls = "w-full bg-white/70 border border-white/80 rounded-xl px-3 py-2.5 text-sm text-slate-800 placeholder-slate-300 focus:outline-none focus:ring-2 focus:ring-indigo-300 transition-all";

export default function RemoteAccessSection({ bare = false }) {
  const { toast } = useToast();
  const [st, setSt] = useState(null);
  const [askPass, setAskPass] = useState(false);
  const [pass, setPass] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [busy, setBusy] = useState("");
  const [copied, setCopied] = useState(false);
  const timer = useRef(null);

  const load = async () => {
    try { setSt(await getRemoteStatus()); } catch { /* sin servidor: se reintenta */ }
  };

  // Se consulta seguido mientras se descarga o conecta; despacio cuando ya está listo.
  useEffect(() => {
    load();
    return () => clearTimeout(timer.current);
  }, []);
  useEffect(() => {
    clearTimeout(timer.current);
    if (!st) return;
    const fast = st.enabled && ["downloading", "starting", "off"].includes(st.status);
    timer.current = setTimeout(load, fast ? 1500 : 8000);
  }, [st]);

  const run = async (key, fn, okMsg) => {
    setBusy(key);
    try {
      const r = await fn();
      if (okMsg) toast({ title: okMsg });
      await load();
      return r;
    } catch (e) {
      toast({ title: "No se pudo", description: apiMsg(e), variant: "destructive" });
    } finally {
      setBusy("");
    }
  };

  const enable = async () => {
    const r = await run("enable", () => setRemoteEnabled(true, pass));
    if (r) { setAskPass(false); setPass(""); }
  };
  const disable = () => run("enable", () => setRemoteEnabled(false), "Acceso desde el celular apagado");

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(st.url);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      toast({ title: "Copia la dirección a mano", description: st.url });
    }
  };

  const send = async () => {
    const r = await run("send", sendRemoteLink);
    if (!r) return;
    const parts = Object.entries(r.results || {});
    const bad = parts.filter(([, v]) => v !== "ok");
    toast({
      title: bad.length ? "Enviado con avisos" : "Dirección enviada",
      description: parts.map(([k, v]) => `${k}: ${v === "ok" ? "enviado" : v}`).join(" · "),
      variant: bad.length === parts.length ? "destructive" : undefined,
    });
  };

  const on = !!st?.enabled;
  const ready = on && st?.status === "on" && st?.url;

  const content = (
      <div className="space-y-4" data-testid="remote-access-section">
        {!st ? (
          <div className="flex items-center gap-2 text-xs text-slate-400"><Loader2 size={14} className="animate-spin" /> Cargando…</div>
        ) : st.cloud ? (
          <div className="flex items-start gap-2 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-[12px] text-emerald-800">
            <Wifi size={14} className="shrink-0 mt-0.5" />
            <span>Estás usando la <b>versión en la nube</b>: ya se abre desde cualquier lugar, con la PC apagada. No hace falta activar nada aquí.</span>
          </div>
        ) : (
          <>
            {/* ── Interruptor ── */}
            <div className="flex items-center justify-between p-3.5 rounded-2xl glass border border-white/50">
              <div className="flex-1 pr-3">
                <p className="text-sm font-bold text-slate-700">Abrir la app desde el celular</p>
                <p className="text-[11px] text-slate-500 mt-0.5">
                  Funciona con datos móviles o cualquier Wi-Fi. Pide la contraseña de la app para entrar.
                </p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={on}
                aria-label="Acceso desde el celular"
                data-testid="remote-toggle"
                disabled={busy === "enable" || !st.has_password}
                onClick={() => (on ? disable() : setAskPass(a => !a))}
                className={`relative w-12 h-6 rounded-full transition-all flex-shrink-0 disabled:opacity-50 ${on ? "btn-primary" : "bg-slate-200"}`}>
                <span className={`absolute top-0.5 w-5 h-5 rounded-full bg-white shadow transition-all ${on ? "left-[26px]" : "left-0.5"}`} />
              </button>
            </div>

            {!st.has_password && (
              <div className="flex items-start gap-2 p-3 rounded-xl bg-amber-50 border border-amber-200 text-[12px] text-amber-800">
                <Lock size={14} className="shrink-0 mt-0.5" />
                <span>
                  Para activarlo, primero pon arriba una contraseña de al menos {st.min_password} caracteres.
                  Así nadie más puede entrar a tus datos.
                </span>
              </div>
            )}

            {/* ── Confirmar con la contraseña ── */}
            {askPass && !on && st.has_password && (
              <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="space-y-2.5">
                <p className="text-[12px] text-slate-600">Escribe la contraseña de la app para confirmar.</p>
                <form className="flex gap-2" onSubmit={e => { e.preventDefault(); enable(); }}>
                  <div className="relative flex-1">
                    <input type={showPass ? "text" : "password"} value={pass} onChange={e => setPass(e.target.value)}
                      autoFocus autoComplete="current-password" placeholder="Contraseña de la app"
                      data-testid="remote-password" className={inputCls} />
                    <button type="button" onClick={() => setShowPass(s => !s)} tabIndex={-1}
                      aria-label={showPass ? "Ocultar contraseña" : "Ver contraseña"}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600">
                      {showPass ? <EyeOff size={13} /> : <Eye size={13} />}
                    </button>
                  </div>
                  <button type="submit" disabled={!pass || busy === "enable"} data-testid="remote-enable-btn"
                    className="px-4 rounded-xl btn-primary text-white text-xs font-bold disabled:opacity-50 flex items-center gap-1.5">
                    {busy === "enable" && <Loader2 size={13} className="animate-spin" />} Activar
                  </button>
                </form>
                <p className="text-[10px] text-slate-500">Necesita una contraseña de al menos {st.min_password} caracteres.</p>
              </motion.div>
            )}

            {/* ── Estado ── */}
            {on && st.status === "downloading" && (
              <div className="p-3.5 rounded-2xl glass border border-white/50">
                <p className="text-xs font-bold text-slate-700 flex items-center gap-2">
                  <Loader2 size={13} className="animate-spin" /> Preparando por primera vez… {st.progress}%
                </p>
                <div className="mt-2 h-1.5 rounded-full bg-slate-200 overflow-hidden">
                  <div className="h-full btn-primary transition-all" style={{ width: `${st.progress}%` }} />
                </div>
                <p className="text-[10px] text-slate-500 mt-1.5">Se descarga el conector gratuito de Cloudflare (solo esta vez).</p>
              </div>
            )}
            {on && (st.status === "starting" || st.status === "off") && (
              <p className="text-xs text-slate-600 flex items-center gap-2"><Loader2 size={13} className="animate-spin" /> Conectando…</p>
            )}
            {on && st.status === "error" && (
              <div className="flex items-start gap-2 p-3 rounded-xl bg-rose-50 border border-rose-200 text-[12px] text-rose-800">
                <AlertTriangle size={14} className="shrink-0 mt-0.5" />
                <div className="flex-1">
                  <p>No se pudo conectar: {st.error || "error desconocido"}. Se vuelve a intentar solo.</p>
                  <button onClick={() => run("restart", restartRemote)} disabled={busy === "restart"}
                    className="mt-1.5 font-bold underline">Reintentar ahora</button>
                </div>
              </div>
            )}

            {ready && (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-3">
                <div className="flex flex-col sm:flex-row gap-4 items-center p-4 rounded-2xl glass border border-white/50">
                  {st.is_local && (
                    <div className="bg-white p-2.5 rounded-xl shadow-sm shrink-0" data-testid="remote-qr">
                      <QRCodeSVG value={st.url} size={148} level="M" />
                    </div>
                  )}
                  <div className="flex-1 min-w-0 w-full">
                    <p className="text-[11px] font-black text-slate-400 uppercase tracking-widest">Tu dirección</p>
                    <p className="text-sm font-semibold text-slate-800 break-all mt-1 select-all" data-testid="remote-url">{st.url}</p>
                    {st.is_local && (
                      <p className="text-[11px] text-slate-500 mt-1.5">Escanea el código con la cámara del celular y entra con la contraseña de la app.</p>
                    )}
                    <div className="flex flex-wrap gap-2 mt-3">
                      <button onClick={copy} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white/80 border border-white text-xs font-bold text-slate-700 hover:bg-white">
                        {copied ? <Check size={13} className="text-emerald-600" /> : <Copy size={13} />} {copied ? "Copiada" : "Copiar"}
                      </button>
                      <button onClick={send} disabled={busy === "send"} data-testid="remote-send"
                        className="flex items-center gap-1.5 px-3 py-2 rounded-xl btn-primary text-white text-xs font-bold disabled:opacity-50">
                        {busy === "send" ? <Loader2 size={13} className="animate-spin" /> : <Send size={13} />} Enviar al celular
                      </button>
                      <button onClick={() => run("restart", restartRemote, "Pidiendo una dirección nueva…")} disabled={busy === "restart"}
                        title="La dirección anterior deja de funcionar"
                        className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white/80 border border-white text-xs font-bold text-slate-700 hover:bg-white disabled:opacity-50">
                        <RefreshCw size={13} className={busy === "restart" ? "animate-spin" : ""} /> Dirección nueva
                      </button>
                    </div>
                  </div>
                </div>

                {!st.is_local && (
                  <p className="text-[11px] text-amber-700 flex items-start gap-1.5">
                    <AlertTriangle size={12} className="shrink-0 mt-px" />
                    Estás viendo esto desde fuera de la PC. Si apagas el acceso o pides una dirección nueva, perderás la conexión.
                  </p>
                )}
              </motion.div>
            )}

            {/* ── Opciones ── */}
            {on && (
              <div className="space-y-2.5">
                <label className="flex items-start gap-2.5 text-[12px] text-slate-600 cursor-pointer">
                  <input type="checkbox" className="mt-0.5 accent-indigo-600" checked={!!st.notify} data-testid="remote-notify"
                    onChange={e => run("notify", () => setRemoteNotify(e.target.checked))} />
                  <span>
                    Avisarme la dirección nueva cada vez que cambie
                    {st.channels.length
                      ? <span className="text-slate-500"> (por {st.channels.join(", ")})</span>
                      : <span className="text-amber-700"> — configura Telegram, ntfy o correo en Recordatorios para recibirla</span>}
                  </span>
                </label>
                <div className="flex items-center justify-between gap-2 text-[12px] text-slate-600">
                  <span>{st.sessions === 1 ? "1 sesión abierta" : `${st.sessions} sesiones abiertas`} en celulares u otros equipos</span>
                  {st.sessions > 0 && (
                    <button onClick={() => run("logout", logoutAllRemote, "Se cerraron todas las sesiones")} disabled={busy === "logout"}
                      className="flex items-center gap-1 font-bold text-rose-600 hover:text-rose-700 shrink-0">
                      <LogOut size={12} /> Cerrar todas
                    </button>
                  )}
                </div>
              </div>
            )}

            <div className="flex items-start gap-2 text-[11px] text-slate-500 border-t border-white/40 pt-3">
              <Info size={12} className="shrink-0 mt-px" />
              <span>
                Es gratis y no hace falta abrir puertos ni crear cuentas. La PC tiene que estar encendida, con internet y con la app abierta.
                La dirección cambia cada vez que se reinicia la app; por eso conviene el aviso automático.
              </span>
            </div>
          </>
        )}
      </div>
  );
  if (bare) return content;
  return (
    <Section
      icon={Smartphone}
      isNew
      id="acceso-celular"
      title="Acceso desde el celular"
      desc="Abre la app desde tu teléfono, en cualquier lugar, gratis"
      keywords="celular telefono movil internet remoto fuera oficina qr tunel cloudflare acceso enlace direccion"
      badge={ready && (
        <span className="flex items-center gap-1.5 text-[10px] font-black px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-700">
          <Wifi size={10} /> ACTIVO
        </span>
      )}
    >
      {content}
    </Section>
  );
}
