import { motion } from "framer-motion";
import { GraduationCap, Play } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useSettings } from "@/context/SettingsContext";
import { Section } from "./SectionShell";

// El tutorial ya no se abre solo al iniciar o instalar la app: solo con este botón.
export function TutorialSection() {
  const { language, startTour } = useSettings();
  const navigate = useNavigate();
  const es = language === "es";

  return (
    <Section
      icon={GraduationCap}
      id="tutorial-section"
      title={es ? "Tutorial" : "Tutorial"}
      desc={es ? "Guía de 7 pasos por lo esencial, cuando la quieras ver" : "7-step guide covering the essentials, whenever you want"}
      keywords="tutorial bienvenida guia pasos ayuda onboarding aprender tour"
    >
      <motion.button whileHover={{ scale: 1.02 }} whileTap={{ scale: 0.98 }}
        onClick={() => { navigate("/dashboard"); setTimeout(() => startTour(), 300); }}
        data-testid="start-tour-btn"
        className="w-full flex items-center justify-center gap-2 py-3 rounded-2xl btn-primary text-white text-sm font-bold">
        <Play size={15} /> {es ? "Ver el tutorial" : "Watch tutorial"}
      </motion.button>
    </Section>
  );
}
