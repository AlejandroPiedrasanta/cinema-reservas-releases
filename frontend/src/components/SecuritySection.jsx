import { useState, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Smartphone, Shield, KeyRound, Trash2, Loader2, Eye, EyeOff, MousePointer2, Copy, TextCursor, Lock, Clock, AlertTriangle, LockKeyhole, Bug, EyeClosed, Camera, MoveDiagonal, FileArchive, RotateCcw, Check, ShieldCheck } from "lucide-react";
import { useSettings } from "@/context/SettingsContext";
import { useToast } from "@/hooks/use-toast";
import { Section } from "@/components/appearance/SectionShell";
import { setAppPassword, removeAppPassword, setPageProtection, setAdvancedSecurity, getSecurityStatus, getZipPassword, setZipPassword, resetZipPassword } from "@/lib/api";

const PROTECTABLE_SECTIONS = [
  { key: "/base-de-datos", label: "Base de Datos" },
  { key: "/ajustes",       label: "Ajustes" },
  { key: "/socios",        label: "Socios" },
  { key: "/reservaciones", label: "Reservaciones" },
  { key: "/apariencia",    label: "Apariencia" },
  { key: "/actualizaciones", label: "Actualizaciones" },
  { key: "/calendario",    label: "Calendario" },
];

export function SecuritySection({ children }) {
  const { language, security, refreshSecurity } = useSettings();
  const { toast } = useToast();
  const es = language === "es";

  const [newPass, setNewPass] = useState("");
  const [confirmPass, setConfirmPass] = useState("");
  const [hint, setHint] = useState("");
  const [currentPass, setCurrentPass] = useState("");
  const [showPass, setShowPass] = useState(false);
  const [saving, setSaving] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [showRemove, setShowRemove] = useState(false);

  // ── Configuración avanzada ──
  const [advCfg, setAdvCfg] = useState({
    auto_lock_enabled: false,
    auto_lock_minutes: 5,
    max_attempts: 5,
    lockout_seconds: 60,
    protected_sections: [],
    block_devtools: false,
    blur_on_unfocus: false,
    block_printscreen: false,
    block_drag_drop: false,
    zip_password_enabled: true,
  });
  const [advSaving, setAdvSaving] = useState(false);

  // ── ZIP password state ──
  const [zipPwd, setZipPwd] = useState({ password: "", is_default: true, enabled: true });
  const [zipPwdNew, setZipPwdNew] = useState("");
  const [zipPwdSaving, setZipPwdSaving] = useState(false);
  const [zipPwdShow, setZipPwdShow] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const s = await getSecurityStatus();
        setAdvCfg({
          auto_lock_enabled: s.auto_lock_enabled || false,
          auto_lock_minutes: s.auto_lock_minutes || 5,
          max_attempts: s.max_attempts || 5,
          lockout_seconds: s.lockout_seconds || 60,
          protected_sections: s.protected_sections || [],
          block_devtools: s.block_devtools || false,
          blur_on_unfocus: s.blur_on_unfocus || false,
          block_printscreen: s.block_printscreen || false,
          block_drag_drop: s.block_drag_drop || false,
          zip_password_enabled: s.zip_password_enabled !== false,
        });
      } catch {}
      try {
        const z = await getZipPassword();
        setZipPwd(z);
      } catch {}
    })();
  }, []);

  const saveAdvCfg = async (patch = {}) => {
    const merged = { ...advCfg, ...patch };
    setAdvCfg(merged);
    setAdvSaving(true);
    try {
      await setAdvancedSecurity(patch);
      toast({ title: es ? "Configuración guardada ✓" : "Config saved ✓" });
      window.dispatchEvent(new CustomEvent("cp:security-updated"));
    } catch {
      toast({ title: "Error", variant: "destructive" });
    } finally {
      setAdvSaving(false);
    }
  };

  const toggleSection = (key) => {
    const has = advCfg.protected_sections.includes(key);
    const next = has ? advCfg.protected_sections.filter(k => k !== key) : [...advCfg.protected_sections, key];
    saveAdvCfg({ protected_sections: next });
  };

  const handleProtectionToggle = async () => {
    try {
      await setPageProtection(!security.protectionEnabled);
      await refreshSecurity();
      toast({ title: !security.protectionEnabled ? (es ? "Protección de página activada ✓" : "Page protection enabled ✓") : (es ? "Protección de página desactivada" : "Page protection disabled") });
    } catch { toast({ title: "Error", variant: "destructive" }); }
  };

  const handleSavePassword = async () => {
    if (newPass.length < 4) { toast({ title: es ? "Mínimo 4 caracteres" : "Minimum 4 characters", variant: "destructive" }); return; }
    if (newPass !== confirmPass) { toast({ title: es ? "Las contraseñas no coinciden" : "Passwords don't match", variant: "destructive" }); return; }
    if (security.passwordEnabled && !currentPass) { toast({ title: es ? "Escribe tu contraseña actual" : "Enter your current password", variant: "destructive" }); return; }
    setSaving(true);
    try {
      await setAppPassword(newPass, hint, currentPass);
      sessionStorage.setItem("cp_app_unlocked", "true");
      await refreshSecurity();
      setNewPass(""); setConfirmPass(""); setCurrentPass(""); setHint("");
      toast({ title: security.passwordEnabled ? (es ? "Contraseña actualizada ✓" : "Password updated ✓") : (es ? "Contraseña activada ✓ — se pedirá al abrir la app" : "Password enabled ✓") });
    } catch (e) {
      toast({ title: e.response?.data?.detail || "Error", variant: "destructive" });
    } finally { setSaving(false); }
  };

  const handleRemove = async () => {
    if (!currentPass) { toast({ title: es ? "Escribe tu contraseña actual para quitarla" : "Enter current password to remove it", variant: "destructive" }); return; }
    setRemoving(true);
    try {
      await removeAppPassword(currentPass);
      await refreshSecurity();
      setCurrentPass(""); setShowRemove(false);
      toast({ title: es ? "Contraseña eliminada — la app ya no está bloqueada" : "Password removed" });
    } catch (e) {
      toast({ title: e.response?.data?.detail || "Error", variant: "destructive" });
    } finally { setRemoving(false); }
  };

  const inputCls = "w-full bg-white/70 border border-white/80 rounded-xl px-3 py-2.5 text-sm text-slate-800 placeholder-slate-300 focus:outline-none focus:ring-2 focus:ring-indigo-300 transition-all";

  return (
    <Section
      icon={Shield}
      isNew
      id="seguridad"
      title={es ? "Seguridad y acceso" : "Security & access"}
      desc={es ? "Contraseña de la app y acceso desde el celular" : "App password and phone access"}
      keywords="seguridad contraseña password candado lock celular telefono movil internet remoto qr acceso"
      badge={security.passwordEnabled && (
        <span className="flex items-center gap-1.5 text-[10px] font-black px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-700">
          <Lock size={10} /> {es ? "PROTEGIDA" : "PROTECTED"}
        </span>
      )}
    >
      <div className="space-y-5">

        {/* ── App password ── */}
        <div>
          <div className="flex items-center gap-2 mb-3">
            <KeyRound size={13} className="text-slate-400" />
            <p className="text-[11px] font-black text-slate-400 uppercase tracking-widest">
              {es ? "Contraseña de la app" : "App password"}
            </p>
          </div>
          <p className="text-[10px] text-slate-400 mb-3">
            {es
              ? security.passwordEnabled
                ? "La app está protegida. Se pide la contraseña una vez por sesión del navegador."
                : "Al activarla, la app pedirá la contraseña al abrirla (una vez por sesión)."
              : "The app will ask for the password once per browser session."}
          </p>

          <div className="space-y-2.5">
            {security.passwordEnabled && (
              <div className="relative">
                <input type={showPass ? "text" : "password"} value={currentPass} onChange={e => setCurrentPass(e.target.value)}
                  placeholder={es ? "Contraseña actual *" : "Current password *"}
                  data-testid="security-current-password" className={inputCls} />
              </div>
            )}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <div className="relative">
                <input type={showPass ? "text" : "password"} value={newPass} onChange={e => setNewPass(e.target.value)}
                  placeholder={es ? (security.passwordEnabled ? "Nueva contraseña" : "Contraseña (mín. 4)") : "New password"}
                  data-testid="security-new-password" className={inputCls} />
                <button type="button" onClick={() => setShowPass(s => !s)} tabIndex={-1}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-300 hover:text-slate-500 transition-colors">
                  {showPass ? <EyeOff size={13} /> : <Eye size={13} />}
                </button>
              </div>
              <input type={showPass ? "text" : "password"} value={confirmPass} onChange={e => setConfirmPass(e.target.value)}
                placeholder={es ? "Confirmar contraseña" : "Confirm password"}
                data-testid="security-confirm-password" className={inputCls} />
            </div>
            <input type="text" value={hint} onChange={e => setHint(e.target.value)}
              placeholder={es ? "Pista de seguridad (por si la olvidas) — ej: mi película favorita" : "Security hint (in case you forget)"}
              data-testid="security-hint-input" className={inputCls} />
            <p className="text-[10px] text-slate-500 flex items-start gap-1.5">
              <ShieldCheck size={11} className="text-emerald-600 shrink-0 mt-px" />
              {es
                ? "Si la olvidas, en la pantalla de bloqueo podrás quitarla con tu clave de licencia (la del correo de compra)."
                : "If you forget it, you can remove it from the lock screen with your license key."}
            </p>

            <motion.button whileHover={{ scale: 1.01 }} whileTap={{ scale: 0.98 }}
              onClick={handleSavePassword} disabled={saving || !newPass}
              data-testid="security-save-password-btn"
              className="w-full flex items-center justify-center gap-2 py-3 rounded-2xl btn-primary text-white text-xs font-bold disabled:opacity-50">
              {saving ? <Loader2 size={14} className="animate-spin" /> : <KeyRound size={14} />}
              {security.passwordEnabled ? (es ? "Cambiar contraseña" : "Change password") : (es ? "Activar contraseña" : "Enable password")}
            </motion.button>
          </div>

          {/* Remove password */}
          {security.passwordEnabled && (
            <div className="mt-3">
              {!showRemove ? (
                <button onClick={() => setShowRemove(true)} data-testid="security-show-remove-btn"
                  className="text-[11px] font-bold text-slate-400 hover:text-red-500 transition-colors">
                  {es ? "Quitar la contraseña de la app…" : "Remove app password…"}
                </button>
              ) : (
                <motion.div initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }}
                  className="flex items-center gap-2 bg-red-50/70 border border-red-200/60 rounded-2xl p-3">
                  <p className="text-[10px] text-red-500 font-semibold flex-1">
                    {es ? "Escribe tu contraseña actual arriba y confirma para quitarla" : "Type your current password above and confirm"}
                  </p>
                  <motion.button whileHover={{ scale: 1.03 }} whileTap={{ scale: 0.95 }}
                    onClick={handleRemove} disabled={removing}
                    data-testid="security-remove-password-btn"
                    className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-red-500 hover:bg-red-600 text-white text-[10px] font-black disabled:opacity-50 transition-colors">
                    {removing ? <Loader2 size={11} className="animate-spin" /> : <Trash2 size={11} />}
                    {es ? "Quitar" : "Remove"}
                  </motion.button>
                </motion.div>
              )}
            </div>
          )}
        </div>

        {children && (
          <div className="border-t border-white/40 pt-5">
            <div className="flex items-center gap-2 mb-3">
              <Smartphone size={13} className="text-slate-400" />
              <p className="text-[11px] font-black text-slate-400 uppercase tracking-widest">
                {es ? "Acceso desde el celular" : "Phone access"}
              </p>
            </div>
            {children}
          </div>
        )}
      </div>
    </Section>
  );
}
