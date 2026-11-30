// Foto del socio que se toca (o se le suelta una imagen encima) para subirla o cambiarla.
// La foto se achica en el navegador antes de subirla.
import { useRef, useState } from "react";
import { motion } from "framer-motion";
import { Camera, Loader2 } from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import { apiMsg } from "@/lib/apiMsg";
import { uploadSocioPhoto } from "@/lib/api";
import { shrinkImage } from "@/lib/imageTools";

export default function SocioAvatarUpload({ socio, size = 52, onChanged, rounded = "rounded-2xl", badge = null }) {
  const { toast } = useToast();
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const [preview, setPreview] = useState(null);

  const upload = async (file) => {
    if (!file) return;
    setBusy(true);
    try {
      const small = await shrinkImage(file, { max: 512 });
      setPreview(URL.createObjectURL(small));
      await uploadSocioPhoto(socio.id, small);
      toast({ title: "Foto actualizada", description: socio.name });
      onChanged?.();
    } catch (e) {
      setPreview(null);
      toast({ title: "No se pudo subir la foto", description: apiMsg(e, e?.message), variant: "destructive" });
    } finally {
      setBusy(false);
    }
  };

  const src = preview || (socio.photo && socio.photo_content_type ? `data:${socio.photo_content_type};base64,${socio.photo}` : null);
  const px = { width: size, height: size };

  return (
    <motion.div
      role="button" tabIndex={0} aria-label={src ? `Cambiar la foto de ${socio.name}` : `Subir una foto de ${socio.name}`}
      title={src ? "Cambiar foto" : "Subir foto"}
      data-testid={`socio-avatar-${socio.id}`}
      onClick={(e) => { e.stopPropagation(); if (!busy) input.current?.click(); }}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.current?.click(); } }}
      onMouseDown={(e) => e.stopPropagation()}
      onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); e.stopPropagation(); setOver(false); upload(e.dataTransfer.files?.[0]); }}
      whileHover={{ scale: 1.06 }} whileTap={{ scale: 0.94 }} transition={{ type: "spring", stiffness: 420, damping: 18 }}
      className={`relative shrink-0 cursor-pointer group/avatar ${over ? "ring-4 ring-indigo-400" : ""} ${rounded}`}
      style={px}>
      {src
        ? <img src={src} alt={socio.name} decoding="async" className={`w-full h-full object-cover ring-2 ring-white/60 shadow-md ${rounded}`} />
        : <div className={`w-full h-full btn-primary flex items-center justify-center ring-2 ring-white/60 shadow-md ${rounded}`}>
            <span className="font-black text-white" style={{ fontSize: size * 0.38 }}>{socio.name?.charAt(0).toUpperCase()}</span>
          </div>}
      {/* Capa «cambiar foto»: al pasar el ratón en la PC; en el celular, la cámara pequeña siempre se ve */}
      <div className={`absolute inset-0 ${rounded} bg-slate-900/45 flex items-center justify-center text-white transition-opacity ${busy || over ? "opacity-100" : "opacity-0 group-hover/avatar:opacity-100"}`}>
        {busy ? <Loader2 size={size * 0.36} className="animate-spin" /> : <Camera size={size * 0.36} />}
      </div>
      <span className="absolute -top-1 -left-1 w-5 h-5 rounded-full btn-primary text-white flex items-center justify-center shadow-md ring-2 ring-white md:hidden">
        <Camera size={10} />
      </span>
      {badge}
      <input ref={input} type="file" accept="image/*" className="hidden" data-testid={`socio-avatar-input-${socio.id}`}
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
    </motion.div>
  );
}
