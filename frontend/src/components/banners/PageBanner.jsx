// Banner grande de página (estilo Apariencia): tarjeta de vidrio con dos manchas de color,
// ícono con halo, título con degradado, subtítulo y una decoración a la derecha (`deco`).
import { motion } from "framer-motion";

export default function PageBanner({ icon: Icon, title, subtitle, deco, palette, testId }) {
  const p = palette;
  return (
    <motion.div
      initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25, ease: "easeOut" }}
      className="page-banner relative mb-8 overflow-hidden rounded-[2.5rem] p-7 md:p-10 border border-white/70"
      style={{ background: p.bg, boxShadow: p.shadow }}
      data-testid={testId}
    >
      <div className="absolute -top-24 -right-16 w-80 h-80 rounded-full opacity-60"
        style={{ background: `radial-gradient(closest-side, ${p.blob1} 30%, ${p.blob1}80 70%, ${p.blob1}00 100%)`, transform: "scale(1.4)" }} />
      <div className="absolute -bottom-32 -left-20 w-96 h-96 rounded-full opacity-50"
        style={{ background: `radial-gradient(closest-side, ${p.blob2} 30%, ${p.blob2}80 70%, ${p.blob2}00 100%)`, transform: "scale(1.4)" }} />

      {deco}

      <div className="relative z-10 flex items-center gap-4 md:gap-5">
        <div className="relative flex-shrink-0">
          <div className="absolute inset-0 rounded-full blur-2xl opacity-70" style={{ background: p.halo }} />
          <div className="relative w-16 h-16 md:w-20 md:h-20 rounded-3xl flex items-center justify-center shadow-2xl"
            style={{ background: p.icon, boxShadow: p.iconShadow }}>
            <Icon size={32} className="text-white" strokeWidth={2.2} />
          </div>
        </div>
        <div className="min-w-0">
          <motion.h1 initial={{ opacity: 0, x: -10 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: 0.05, duration: 0.25 }}
            className="page-banner-title text-[clamp(2rem,9vw,3.75rem)] font-black tracking-tight leading-none"
            style={{ fontFamily: "Cabinet Grotesk, sans-serif", background: p.title, WebkitBackgroundClip: "text", WebkitTextFillColor: "transparent", backgroundClip: "text" }}>
            {title}
          </motion.h1>
          {subtitle && (
            <motion.p initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.1, duration: 0.25 }}
              className="page-banner-sub text-sm md:text-base font-bold mt-2" style={{ color: p.sub, opacity: 0.75 }}>
              {subtitle}
            </motion.p>
          )}
        </div>
      </div>
    </motion.div>
  );
}
