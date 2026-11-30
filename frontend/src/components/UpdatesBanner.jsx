// Banner de «Actualizaciones» (estilo Apariencia) con un cohete que despega.
import { Package, Rocket, Sparkles } from "lucide-react";
import PageBanner from "@/components/banners/PageBanner";

const PALETTE = {
  bg: "linear-gradient(135deg, #ecfdf5 0%, #f0f9ff 45%, #f5f3ff 100%)",
  title: "linear-gradient(135deg, #064e3b 0%, #1e3a8a 55%, #5b21b6 100%)",
  sub: "#064e3b", blob1: "#a7f3d0", blob2: "#ddd6fe",
  shadow: "0 40px 100px -30px rgba(16,185,129,0.32), 0 20px 50px -20px rgba(124,58,237,0.25)",
  halo: "conic-gradient(from 0deg, #10b981, #0ea5e9, #8b5cf6, #10b981)",
  icon: "linear-gradient(135deg, #10b981, #6366f1)", iconShadow: "0 15px 40px -10px rgba(16,185,129,0.55)",
};

/* A · Cohete despegando con estrellitas */
function DecoRocket() {
  return (
    <div className="absolute top-1/2 -translate-y-1/2 right-16 hidden lg:block w-44 h-40 pointer-events-none">
      {[[8, 12, 0], [130, 6, .7], [150, 90, 1.3], [20, 100, 1.9], [90, 120, .4]].map(([x, y, d], i) => (
        <Sparkles key={i} size={i % 2 ? 14 : 18} className="absolute text-amber-400 upd-twinkle" style={{ left: x, top: y, animationDelay: `${d}s` }} />
      ))}
      <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 upd-rocket">
        <div className="w-24 h-24 rounded-[2rem] flex items-center justify-center text-white shadow-2xl"
          style={{ background: "linear-gradient(135deg,#8b5cf6,#ec4899)", boxShadow: "0 20px 40px -12px rgba(139,92,246,.6)" }}>
          <Rocket size={44} strokeWidth={1.8} />
        </div>
        <div className="mx-auto mt-1 w-6 h-10 rounded-full upd-flame" style={{ background: "linear-gradient(180deg,#fbbf24,#f97316 60%,transparent)" }} />
      </div>
    </div>
  );
}

export default function UpdatesBanner({ title = "Actualizaciones", subtitle = "Mantén Cinema Reservas al día · tus datos se conservan" }) {
  return <PageBanner icon={Package} title={title} subtitle={subtitle} deco={<DecoRocket />} palette={PALETTE} testId="updates-banner" />;
}
