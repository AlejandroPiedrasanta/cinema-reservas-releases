// Banner de «Ajustes» (estilo Apariencia) con engranajes que giran despacio.
import { Cog, Settings } from "lucide-react";
import PageBanner from "@/components/banners/PageBanner";

const PALETTE = {
  bg: "linear-gradient(135deg, #f1f5f9 0%, #eef2ff 45%, #fef3c7 100%)",
  title: "linear-gradient(135deg, #0f172a 0%, #3730a3 55%, #92400e 100%)",
  sub: "#1e293b", blob1: "#c7d2fe", blob2: "#fde68a",
  shadow: "0 40px 100px -30px rgba(99,102,241,0.32), 0 20px 50px -20px rgba(245,158,11,0.25)",
  halo: "conic-gradient(from 0deg, #6366f1, #f59e0b, #64748b, #6366f1)",
  icon: "linear-gradient(135deg, #475569, #6366f1)", iconShadow: "0 15px 40px -10px rgba(71,85,105,0.55)",
};

/* A · Engranajes girando despacio */
function DecoGears() {
  const g = [
    { s: 96, c1: "#6366f1", c2: "#4338ca", cls: "set-spin", x: 0, y: 0 },
    { s: 64, c1: "#f59e0b", c2: "#d97706", cls: "set-spin-rev", x: -18, y: 46 },
    { s: 48, c1: "#64748b", c2: "#334155", cls: "set-spin", x: 70, y: 64 },
  ];
  return (
    <div className="absolute top-1/2 -translate-y-1/2 right-16 hidden lg:block w-44 h-36 pointer-events-none">
      {g.map((x, i) => (
        <div key={i} className="absolute rounded-full flex items-center justify-center text-white shadow-2xl"
          style={{ width: x.s, height: x.s, left: 40 + x.x, top: x.y - 10, background: `linear-gradient(135deg, ${x.c1}, ${x.c2})`, boxShadow: `0 18px 34px -12px ${x.c2}aa` }}>
          <Cog size={x.s * 0.7} strokeWidth={1.6} className={x.cls} />
        </div>
      ))}
    </div>
  );
}

export default function SettingsBanner({ title = "Ajustes", subtitle = "Personaliza tu experiencia" }) {
  return <PageBanner icon={Settings} title={title} subtitle={subtitle} deco={<DecoGears />} palette={PALETTE} testId="settings-banner" />;
}
