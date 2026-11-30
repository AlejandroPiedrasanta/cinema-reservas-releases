// Debe ir primero: regula el reloj de animación (ahorro de energía con la app sin usar)
import "@/lib/rafGovernor";
import React from "react";
import ReactDOM from "react-dom/client";
import "@/index.css";
import App from "@/App";
import { MotionGlobalConfig } from "framer-motion";

// Solo en modo desarrollo: localStorage.cr_sin_animaciones = "1" muestra todo sin animar
// (para revisar pantallas en una pestaña en segundo plano, donde las animaciones no avanzan)
try {
  if (import.meta.env.DEV && localStorage.getItem("cr_sin_animaciones") === "1") MotionGlobalConfig.skipAnimations = true;
} catch { /* sin almacenamiento */ }

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
