// Banner de «Base de datos» (mismo estilo que el de Apariencia: tarjeta de vidrio, ícono con
// halo, título grande y, a la derecha, la PC y la nube con el estado real de tus datos).
import { useEffect, useState } from "react";
import PageBanner from "@/components/banners/PageBanner";
import { Database, HardDrive, Cloud, Check } from "lucide-react";
import { getStorageModes } from "@/lib/api";

const BG = "linear-gradient(135deg, #ecfeff 0%, #e0f2fe 45%, #ede9fe 100%)";
const TITLE = "linear-gradient(135deg, #134e4a 0%, #1e3a8a 55%, #4c1d95 100%)";

/* B · PC ⇄ nube con datos viajando (muestra el estado real) */
function DecoSync() {
  const [m, setM] = useState(null);
  useEffect(() => { getStorageModes().then(setM).catch(() => {}); }, []);
  const both = m?.local && m?.cloud;
  const label = !m ? "" : both ? "PC y nube sincronizadas" : m.cloud ? "En la nube" : "Solo en esta PC";
  return (
    <div className="absolute top-1/2 -translate-y-1/2 right-8 hidden lg:flex flex-col items-center gap-3 pointer-events-none">
      <div className="flex items-center gap-3">
        <div className="w-20 h-20 rounded-3xl flex items-center justify-center text-white shadow-2xl"
          style={{ background: "linear-gradient(135deg,#6366f1,#8b5cf6)", boxShadow: "0 18px 36px -12px rgba(99,102,241,.6)" }}>
          <HardDrive size={34} />
        </div>
        <div className="relative w-28 h-3">
          <div className="absolute inset-y-1 inset-x-0 rounded-full bg-white/70" />
          {[0, 1, 2].map((i) => (
            <span key={i} className={`absolute top-0 w-3 h-3 rounded-full ${both || m?.cloud ? "db-travel" : ""}`}
              style={{ animationDelay: `${i * 0.5}s`, left: both || m?.cloud ? 0 : `${15 + i * 30}%`,
                       background: i % 2 ? "#0ea5e9" : "#14b8a6", opacity: both || m?.cloud ? 1 : 0.35 }} />
          ))}
        </div>
        <div className="w-20 h-20 rounded-3xl flex items-center justify-center text-white shadow-2xl db-float"
          style={{ background: "linear-gradient(135deg,#0ea5e9,#14b8a6)", boxShadow: "0 18px 36px -12px rgba(14,165,233,.6)", opacity: m?.cloud ? 1 : 0.45 }}>
          <Cloud size={34} />
        </div>
      </div>
      {label && (
        <span className="text-[11px] font-black px-3 py-1 rounded-full bg-white/80 text-slate-700 flex items-center gap-1.5 shadow-sm">
          {both || m?.cloud ? <Check size={12} className="text-emerald-600" /> : null}{label}
        </span>
      )}
    </div>
  );
}

const PALETTE = {
  bg: BG, title: TITLE, sub: "#134e4a", blob1: "#a5f3fc", blob2: "#ddd6fe",
  shadow: "0 40px 100px -30px rgba(14,165,233,0.35), 0 20px 50px -20px rgba(124,58,237,0.25)",
  halo: "conic-gradient(from 0deg, #14b8a6, #0ea5e9, #8b5cf6, #14b8a6)",
  icon: "linear-gradient(135deg, #14b8a6, #6366f1)", iconShadow: "0 15px 40px -10px rgba(20,184,166,0.6)",
};

export default function DatabaseBanner() {
  return (
    <PageBanner icon={Database} title="Base de datos" subtitle="Elige dónde se guardan tus datos. Puedes activar las dos."
      deco={<DecoSync />} palette={PALETTE} testId="db-banner" />
  );
}
