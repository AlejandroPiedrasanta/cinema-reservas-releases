// Apariencia (lo esencial): color, modo, estilo, texto, menú, animaciones y logo, con una
// vista previa de la app que cambia en vivo. Todo se aplica al momento y se guarda.
import { useRef } from "react";
import { motion } from "framer-motion";
import { Sun, Moon, Check, Type, PanelLeft, Sparkles, Image as ImageIcon, Palette, LayoutGrid, Trash2 } from "lucide-react";
import { useSettings, THEMES } from "@/context/SettingsContext";

const PRESET_INFO = [
  { id: "aurora", name: "Vidrio", desc: "Translúcido y con color" },
  { id: "crystal", name: "Nítido", desc: "Limpio y definido" },
  { id: "minimal", name: "Minimal", desc: "Blanco, sin adornos" },
];
const FONT = [{ id: "compact", name: "Pequeño", px: 12 }, { id: "normal", name: "Normal", px: 15 }, { id: "large", name: "Grande", px: 18 }];

function useAppearance() {
  const s = useSettings();
  const fileRef = useRef(null);
  const pickLogo = () => fileRef.current?.click();
  const onLogo = (e) => {
    const f = e.target.files?.[0]; e.target.value = "";
    if (!f) return;
    const r = new FileReader();
    r.onload = () => s.updateLogoSettings({ url: r.result, hidden: false });
    r.readAsDataURL(f);
  };
  const logoInput = <input ref={fileRef} type="file" accept="image/*" className="hidden" onChange={onLogo} />;
  return { ...s, pickLogo, logoInput };
}

function Seg({ options, value, onChange, testId }) {
  return (
    <div className="inline-flex p-1 rounded-2xl bg-slate-100 w-full sm:w-auto" data-testid={testId}>
      {options.map((o) => (
        <button key={o.id} type="button" onClick={() => onChange(o.id)}
          className={`relative flex-1 sm:flex-none px-3.5 py-2 rounded-xl text-xs font-bold transition-colors ${value === o.id ? "text-slate-900" : "text-slate-500 hover:text-slate-700"}`}>
          {value === o.id && <motion.span layoutId={`seg-${testId}`} className="absolute inset-0 rounded-xl bg-white shadow-sm" transition={{ type: "spring", stiffness: 500, damping: 35 }} />}
          <span className="relative flex items-center justify-center gap-1.5">{o.icon}{o.name}</span>
        </button>
      ))}
    </div>
  );
}

function Swatches({ a, big }) {
  const size = big ? "w-14 h-14" : "w-9 h-9";
  return (
    <div className={`flex flex-wrap ${big ? "gap-4" : "gap-2.5"}`}>
      {Object.values(THEMES).map((t) => {
        const on = !a.customAccent && a.theme === t.id;
        return (
          <button key={t.id} type="button" onClick={() => { if (a.customAccent) a.changeCustomAccent(""); a.changeTheme(t.id); }}
            title={t.name} aria-label={t.name} className="flex flex-col items-center gap-1.5">
            <motion.span whileHover={{ scale: 1.1 }} whileTap={{ scale: 0.9 }}
              className={`${size} rounded-full flex items-center justify-center text-white transition-shadow`}
              style={{ background: `linear-gradient(135deg, ${t.from}, ${t.to})`, boxShadow: on ? `0 0 0 3px white, 0 0 0 5px ${t.from}` : "none" }}>
              {on && <Check size={big ? 22 : 15} strokeWidth={3} />}
            </motion.span>
            {big && <span className="text-[11px] font-bold text-slate-600">{t.name}</span>}
          </button>
        );
      })}
      <label className="flex flex-col items-center gap-1.5 cursor-pointer" title="Otro color">
        <span className={`${size} rounded-full flex items-center justify-center border-2 border-dashed border-slate-300 relative overflow-hidden`}
          style={a.customAccent ? { background: a.customAccent, borderStyle: "solid", boxShadow: `0 0 0 3px white, 0 0 0 5px ${a.customAccent}` } : undefined}>
          {a.customAccent ? <Check size={big ? 22 : 15} className="text-white" strokeWidth={3} /> : <Palette size={big ? 20 : 14} className="text-slate-400" />}
          <input type="color" className="absolute inset-0 opacity-0 cursor-pointer" value={a.customAccent || "#6366f1"}
            onChange={(e) => a.changeCustomAccent(e.target.value)} />
        </span>
        {big && <span className="text-[11px] font-bold text-slate-600">Otro</span>}
      </label>
    </div>
  );
}

function LogoBox({ a }) {
  return (
    <div className="flex items-center gap-3">
      <button type="button" onClick={a.pickLogo}
        className="w-14 h-14 rounded-2xl border-2 border-dashed border-slate-200 hover:border-slate-300 flex items-center justify-center overflow-hidden bg-white shrink-0">
        {a.logoUrl ? <img src={a.logoUrl} alt="Logo" className="w-full h-full object-contain" /> : <ImageIcon size={20} className="text-slate-400" />}
      </button>
      <div className="min-w-0">
        <button type="button" onClick={a.pickLogo} className="text-sm font-bold text-slate-800 hover:underline">{a.logoUrl ? "Cambiar logo" : "Subir logo"}</button>
        <p className="text-[11px] text-slate-500">Se ve en el menú y en los PDF.</p>
        {a.logoUrl && <button type="button" onClick={() => a.updateLogoSettings({ url: "" })} className="mt-0.5 text-[11px] font-bold text-rose-600 flex items-center gap-1"><Trash2 size={11} /> Quitar</button>}
      </div>
      {a.logoInput}
    </div>
  );
}

/* Mini vista previa de la app con los ajustes actuales */
function Preview({ a }) {
  const dark = a.darkMode;
  return (
    <div className={`rounded-[28px] p-4 border ${dark ? "bg-slate-900 border-slate-700" : "bg-gradient-to-br from-slate-50 to-white border-white"} shadow-inner`}>
      <div className="flex gap-3">
        <div className={`${a.sidebarCompact ? "w-10" : "w-24"} shrink-0 rounded-2xl p-2 space-y-2 transition-all ${dark ? "bg-slate-800" : "bg-white shadow-sm"}`}>
          <div className="w-6 h-6 rounded-lg overflow-hidden mx-auto">{a.logoUrl ? <img src={a.logoUrl} alt="" className="w-full h-full object-contain" /> : <div className="w-full h-full btn-primary" />}</div>
          {[0, 1, 2].map((i) => (
            <div key={i} className={`flex items-center gap-1.5 rounded-lg px-1.5 py-1 ${i === 0 ? "btn-primary" : ""}`}>
              <span className={`w-2.5 h-2.5 rounded ${i === 0 ? "bg-white/90" : dark ? "bg-slate-600" : "bg-slate-300"}`} />
              {!a.sidebarCompact && <span className={`h-1.5 flex-1 rounded ${i === 0 ? "bg-white/70" : dark ? "bg-slate-600" : "bg-slate-200"}`} />}
            </div>
          ))}
        </div>
        <div className="flex-1 min-w-0 space-y-2">
          <p className="font-black gradient-text leading-none" style={{ fontSize: FONT.find((f) => f.id === (a.fontScale || "normal"))?.px + 6 }}>Panel</p>
          <div className={`rounded-2xl p-3 ${dark ? "bg-slate-800" : a.preset === "minimal" ? "bg-white border border-slate-100" : "glass"}`}>
            <div className={`h-2 w-2/3 rounded ${dark ? "bg-slate-600" : "bg-slate-200"}`} />
            <div className={`h-2 w-1/2 rounded mt-1.5 ${dark ? "bg-slate-700" : "bg-slate-100"}`} />
            <div className="mt-3 inline-flex px-3 py-1.5 rounded-xl btn-primary text-white text-[10px] font-black">Nueva reserva</div>
          </div>
        </div>
      </div>
    </div>
  );
}

const Row = ({ icon: Icon, title, children, last }) => (
  <div className={`flex flex-col sm:flex-row sm:items-center gap-3 px-5 py-4 ${last ? "" : "border-b border-slate-100"}`}>
    <div className="flex items-center gap-3 sm:w-40 shrink-0">
      <span className="w-8 h-8 rounded-xl bg-slate-100 text-slate-600 flex items-center justify-center"><Icon size={15} /></span>
      <span className="text-sm font-bold text-slate-800">{title}</span>
    </div>
    <div className="flex-1 min-w-0">{children}</div>
  </div>
);

/* ── A · Vista previa + controles ── */
export default function AppearanceQuick() {
  const a = useAppearance();
  return (
    <div className="grid grid-cols-1 lg:grid-cols-[1fr_340px] gap-5 items-start" data-testid="appearance-quick">
      <div className="rounded-[28px] bg-white shadow-lg overflow-hidden order-2 lg:order-1">
        <Row icon={Palette} title="Color"><Swatches a={a} /></Row>
        <Row icon={a.darkMode ? Moon : Sun} title="Modo">
          <Seg testId="a-mode" value={a.darkMode ? "dark" : "light"} onChange={(v) => a.changeDarkMode(v === "dark")}
            options={[{ id: "light", name: "Claro", icon: <Sun size={13} /> }, { id: "dark", name: "Oscuro", icon: <Moon size={13} /> }]} />
        </Row>
        <Row icon={LayoutGrid} title="Estilo">
          <Seg testId="a-style" value={a.preset} onChange={a.changePreset} options={PRESET_INFO.map((p) => ({ id: p.id, name: p.name }))} />
        </Row>
        <Row icon={Type} title="Texto">
          <Seg testId="a-font" value={a.fontScale || "normal"} onChange={a.changeFontScale} options={FONT} />
        </Row>
        <Row icon={PanelLeft} title="Menú">
          <Seg testId="a-menu" value={a.sidebarCompact ? "icons" : "names"} onChange={(v) => a.changeSidebarCompact(v === "icons")}
            options={[{ id: "names", name: "Con nombres" }, { id: "icons", name: "Solo íconos" }]} />
        </Row>
        <Row icon={Sparkles} title="Animaciones">
          <Seg testId="a-anim" value={a.animations ? "on" : "off"} onChange={(v) => a.changeAnimations(v === "on")}
            options={[{ id: "on", name: "Sí" }, { id: "off", name: "No" }]} />
        </Row>
        <Row icon={ImageIcon} title="Logo" last><LogoBox a={a} /></Row>
      </div>
      <div className="order-1 lg:order-2 lg:sticky lg:top-6 space-y-2">
        <p className="text-[11px] font-black uppercase tracking-widest text-slate-400 px-1">Así se ve</p>
        <Preview a={a} />
      </div>
    </div>
  );
}

