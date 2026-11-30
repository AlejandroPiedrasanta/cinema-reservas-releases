// Ajustes › «Tipos de evento y paquetes»: lo que ofreces, para no escribirlo a mano en cada reserva.
//  · Paquetes: nombre, precio, qué incluye y en qué tipos de evento aparece. Se guardan en el
//    servidor (/api/offer/packages) y viajan con la sincronización a la nube.
//  · Tipos de evento: agregar los tuyos, renombrar, color, icono, ocultar, ordenar y eliminar.
//    Se guardan con la apariencia (cp_event_configs), que también se sincroniza.
import { useEffect, useMemo, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import {
  Package, Tags, Plus, Trash2, ArrowUp, ArrowDown, Save, Loader2, Eye, EyeOff, RotateCcw, Check, Palette,
} from "lucide-react";
import { Section } from "@/components/appearance/SectionShell";
import { useSettings } from "@/context/SettingsContext";
import { useToast } from "@/hooks/use-toast";
import { api } from "@/lib/api";
import { apiMsg } from "@/lib/apiMsg";
import {
  getEventTypeList, getEventTypeName, getEventConfig, isEventTypeHidden,
  AVAILABLE_COLORS, AVAILABLE_ICONS, EVENT_TYPES,
} from "@/lib/eventConfig";

const newId = () => `pk${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

function Tab({ on, onClick, icon: Icon, children, testId }) {
  return (
    <button type="button" onClick={onClick} data-testid={testId}
      className={`flex-1 flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl text-sm font-bold transition-colors ${on ? "btn-primary text-white shadow" : "text-slate-500 hover:bg-white/60"}`}>
      <Icon size={15} /> {children}
    </button>
  );
}

const iconBtn = "w-8 h-8 shrink-0 rounded-lg grid place-items-center text-slate-500 hover:text-slate-900 hover:bg-slate-100 disabled:opacity-30 disabled:pointer-events-none";

// ── Paquetes ────────────────────────────────────────────────────────────────
function PackagesEditor() {
  const { toast } = useToast();
  const { currencySymbol, eventConfigs } = useSettings();
  const [list, setList] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const types = useMemo(() => getEventTypeList(), [eventConfigs]);   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    api.get("/offer/packages")
      .then((r) => setList((r.data?.packages || []).map((p) => ({ ...p, _inc: (p.includes || []).join("\n") }))))
      .catch(() => setList([]));
  }, []);

  const upd = (i, patch) => { setList((l) => l.map((p, j) => (j === i ? { ...p, ...patch } : p))); setDirty(true); };
  const move = (i, d) => {
    setList((l) => { const n = [...l]; [n[i], n[i + d]] = [n[i + d], n[i]]; return n; });
    setDirty(true);
  };
  const del = (i) => { setList((l) => l.filter((_, j) => j !== i)); setDirty(true); };
  const add = () => {
    setList((l) => [...l, { id: newId(), name: "", price: "", includes: [], event_types: [], _inc: "" }]);
    setDirty(true);
  };
  const toggleType = (i, t) => {
    const cur = list[i].event_types || [];
    upd(i, { event_types: cur.includes(t) ? cur.filter((x) => x !== t) : [...cur, t] });
  };

  const save = async () => {
    const names = list.map((p) => p.name.trim().toLowerCase()).filter(Boolean);
    if (list.some((p) => !p.name.trim())) { toast({ title: "Ponle nombre a cada paquete", variant: "destructive" }); return; }
    if (new Set(names).size !== names.length) { toast({ title: "Hay dos paquetes con el mismo nombre", variant: "destructive" }); return; }
    setSaving(true);
    try {
      const body = list.map(({ _inc, ...p }) => ({
        ...p, name: p.name.trim(), price: Number(p.price) || 0,
        includes: _inc.split("\n").map((x) => x.trim()).filter(Boolean),
      }));
      const r = await api.put("/offer/packages", { packages: body });
      setList(r.data.packages.map((p) => ({ ...p, _inc: (p.includes || []).join("\n") })));
      setDirty(false);
      toast({ title: "Paquetes guardados", description: "Ya aparecen al crear una reserva." });
    } catch (e) {
      toast({ title: "No se pudieron guardar", description: apiMsg(e), variant: "destructive" });
    } finally {
      setSaving(false);
    }
  };

  if (!list) return <div className="h-32 rounded-2xl bg-white/40 animate-pulse" />;

  return (
    <div className="space-y-3" data-testid="offer-packages">
      <p className="text-xs text-slate-500">
        Al crear una reserva eliges el paquete y el <b>monto total se llena solo</b> con su precio.
        Lo que pongas en «Qué incluye» se muestra debajo para que no se te olvide nada.
      </p>
      {list.length === 0 && (
        <p className="text-sm text-slate-500 bg-white/60 rounded-2xl p-4 text-center">Aún no tienes paquetes. Agrega el primero.</p>
      )}
      <AnimatePresence initial={false}>
        {list.map((p, i) => (
          <motion.div key={p.id} layout initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, height: 0 }}
            className="bg-white rounded-2xl border border-slate-200 p-3 sm:p-4 space-y-3" data-testid={`offer-package-${i}`}>
            <div className="flex flex-wrap sm:flex-nowrap items-center gap-2">
              <span className="w-9 h-9 shrink-0 rounded-xl btn-primary text-white grid place-items-center"><Package size={16} /></span>
              <input value={p.name} onChange={(e) => upd(i, { name: e.target.value })} placeholder="Nombre del paquete (ej. Boda Premium)"
                data-testid={`offer-package-name-${i}`} maxLength={60}
                className="flex-1 min-w-[160px] bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-sm font-bold text-slate-800 focus:outline-none focus:ring-2 focus:ring-violet-300" />
              <div className="flex items-center bg-slate-50 border border-slate-200 rounded-xl pl-3 w-36 focus-within:ring-2 focus-within:ring-violet-300">
                <span className="text-xs font-black text-slate-400">{currencySymbol}</span>
                <input type="number" min="0" step="any" value={p.price} onChange={(e) => upd(i, { price: e.target.value })} placeholder="Precio"
                  data-testid={`offer-package-price-${i}`}
                  className="w-full bg-transparent px-2 py-2 text-sm font-bold text-slate-800 focus:outline-none" />
              </div>
              <div className="flex items-center">
                <button type="button" className={iconBtn} disabled={i === 0} onClick={() => move(i, -1)} aria-label="Subir"><ArrowUp size={15} /></button>
                <button type="button" className={iconBtn} disabled={i === list.length - 1} onClick={() => move(i, 1)} aria-label="Bajar"><ArrowDown size={15} /></button>
                <button type="button" className={`${iconBtn} hover:!text-rose-600 hover:!bg-rose-50`} onClick={() => del(i)} aria-label="Eliminar paquete"
                  data-testid={`offer-package-delete-${i}`}><Trash2 size={15} /></button>
              </div>
            </div>
            <textarea value={p._inc} onChange={(e) => upd(i, { _inc: e.target.value })} rows={3}
              placeholder={"Qué incluye (uno por renglón)\nEj.: 8 horas de cobertura\nÁlbum impreso 30x30\nVideo resumen de 3 min"}
              data-testid={`offer-package-includes-${i}`}
              className="w-full bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 text-xs text-slate-700 focus:outline-none focus:ring-2 focus:ring-violet-300 resize-y" />
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] font-bold text-slate-500 mr-1">Aparece en:</span>
              <button type="button" onClick={() => upd(i, { event_types: [] })}
                className={`px-2.5 py-1 rounded-full text-[11px] font-bold border ${!p.event_types?.length ? "btn-primary text-white border-transparent" : "border-slate-200 text-slate-500 bg-white"}`}>
                Todos los eventos
              </button>
              {types.map((t) => {
                const on = p.event_types?.includes(t); const c = getEventConfig(t);
                return (
                  <button key={t} type="button" onClick={() => toggleType(i, t)}
                    className="px-2.5 py-1 rounded-full text-[11px] font-bold border transition-colors"
                    style={on ? { background: c.fg, color: "#fff", borderColor: c.fg } : { color: c.fg, borderColor: `${c.fg}40` }}>
                    {getEventTypeName(t)}
                  </button>
                );
              })}
            </div>
          </motion.div>
        ))}
      </AnimatePresence>
      <div className="flex flex-wrap gap-2 pt-1">
        <button type="button" onClick={add} data-testid="offer-package-add"
          className="flex items-center gap-1.5 px-4 py-2.5 rounded-xl border-2 border-dashed border-slate-300 text-sm font-bold text-slate-600 hover:border-violet-400 hover:text-violet-700">
          <Plus size={15} /> Agregar paquete
        </button>
        <button type="button" onClick={save} disabled={!dirty || saving} data-testid="offer-package-save"
          className="ml-auto flex items-center gap-1.5 px-5 py-2.5 rounded-xl btn-primary text-white text-sm font-bold disabled:opacity-50">
          {saving ? <Loader2 size={15} className="animate-spin" /> : dirty ? <Save size={15} /> : <Check size={15} />}
          {dirty ? "Guardar paquetes" : "Guardado"}
        </button>
      </div>
    </div>
  );
}

// ── Tipos de evento ─────────────────────────────────────────────────────────
function EventTypesEditor() {
  const { toast } = useToast();
  const { eventConfigs, updateEventTypeConfig, resetEventTypeConfig, replaceEventTypeConfigs } = useSettings();
  const [open, setOpen] = useState(null);
  const [newName, setNewName] = useState("");
  const [confirmDel, setConfirmDel] = useState(null);
  const list = useMemo(() => getEventTypeList({ includeHidden: true }), [eventConfigs]);   // eslint-disable-line react-hooks/exhaustive-deps

  const withOrder = (keys, base = eventConfigs) => {
    const next = { ...base };
    keys.forEach((k, i) => { next[k] = { ...(next[k] || {}), order: i }; });
    return next;
  };
  const move = (i, d) => {
    const keys = [...list]; [keys[i], keys[i + d]] = [keys[i + d], keys[i]];
    replaceEventTypeConfigs(withOrder(keys));
  };
  const add = () => {
    const name = newName.trim();
    if (!name) return;
    const taken = list.some((k) => k.toLowerCase() === name.toLowerCase() || getEventTypeName(k).toLowerCase() === name.toLowerCase());
    if (taken) { toast({ title: "Ese tipo de evento ya existe", variant: "destructive" }); return; }
    const used = new Set(list.map((k) => getEventConfig(k).fg));
    const fg = AVAILABLE_COLORS.find((c) => !used.has(c)) || AVAILABLE_COLORS[list.length % AVAILABLE_COLORS.length];
    const base = { ...eventConfigs, [name]: { custom: true, fg, iconName: "Star", hidden: false } };
    replaceEventTypeConfigs(withOrder([...list, name], base));
    setNewName("");
    setOpen(name);
    toast({ title: `«${name}» agregado`, description: "Ya aparece al crear una reserva." });
  };
  const remove = (k) => {
    const next = { ...eventConfigs }; delete next[k];
    replaceEventTypeConfigs(next);
    setConfirmDel(null);
    toast({ title: "Tipo de evento eliminado", description: "Las reservas que ya lo tenían lo conservan." });
  };
  const visibleCount = list.filter((k) => !isEventTypeHidden(k)).length;

  return (
    <div className="space-y-3" data-testid="offer-event-types">
      <p className="text-xs text-slate-500">
        Estos son los tipos que aparecen arriba en «Nueva reserva». Agrega los tuyos, cámbiales el nombre,
        color o icono, ocúltalos o cambia su orden.
      </p>
      <div className="space-y-2">
        {list.map((k, i) => {
          const c = getEventConfig(k); const Icon = c.icon; const cfg = eventConfigs[k] || {};
          const hidden = isEventTypeHidden(k); const custom = !!cfg.custom && !EVENT_TYPES.includes(k);
          const isOpen = open === k;
          return (
            <motion.div key={k} layout className={`bg-white rounded-2xl border border-slate-200 ${hidden ? "opacity-60" : ""}`} data-testid={`offer-type-${i}`}>
              <div className="flex items-center gap-2 p-2.5">
                <button type="button" onClick={() => setOpen(isOpen ? null : k)} title="Cambiar color e icono"
                  className="relative w-10 h-10 shrink-0 rounded-xl grid place-items-center text-white shadow" style={{ background: `linear-gradient(140deg, ${c.fg}, ${c.fg}cc)` }}>
                  <Icon size={18} />
                  <span className="absolute -bottom-1 -right-1 w-4 h-4 rounded-full bg-white grid place-items-center shadow"><Palette size={9} className="text-slate-500" /></span>
                </button>
                <input value={cfg.name ?? k} placeholder={k} maxLength={40} title="Escribe para cambiarle el nombre"
                  onChange={(e) => updateEventTypeConfig(k, { name: e.target.value === k ? undefined : e.target.value })}
                  onBlur={(e) => { if (!e.target.value.trim()) updateEventTypeConfig(k, { name: undefined }); }}
                  data-testid={`offer-type-name-${i}`}
                  className="flex-1 min-w-0 bg-transparent px-2 py-2 text-sm font-bold text-slate-800 rounded-lg focus:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-violet-300" />
                {custom && <span className="hidden sm:inline text-[10px] font-black uppercase tracking-wide text-violet-600 bg-violet-50 rounded-full px-2 py-0.5">Tuyo</span>}
                <button type="button" className={iconBtn} title={hidden ? "Mostrar al crear reservas" : "Ocultar al crear reservas"}
                  disabled={!hidden && visibleCount <= 1} data-testid={`offer-type-visible-${i}`}
                  onClick={() => updateEventTypeConfig(k, { hidden: !hidden })}>
                  {hidden ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
                <button type="button" className={iconBtn} disabled={i === 0} onClick={() => move(i, -1)} aria-label="Subir"><ArrowUp size={15} /></button>
                <button type="button" className={iconBtn} disabled={i === list.length - 1} onClick={() => move(i, 1)} aria-label="Bajar"><ArrowDown size={15} /></button>
                {custom ? (
                  confirmDel === k ? (
                    <button type="button" onClick={() => remove(k)} data-testid={`offer-type-delete-confirm-${i}`}
                      className="shrink-0 px-2.5 h-8 rounded-lg bg-rose-600 text-white text-[11px] font-black">¿Eliminar?</button>
                  ) : (
                    <button type="button" className={`${iconBtn} hover:!text-rose-600 hover:!bg-rose-50`} onClick={() => setConfirmDel(k)}
                      aria-label="Eliminar tipo" data-testid={`offer-type-delete-${i}`}><Trash2 size={15} /></button>
                  )
                ) : (
                  <button type="button" className={iconBtn} title="Volver a como venía de fábrica"
                    disabled={!cfg.name && !cfg.fg && !cfg.iconName} onClick={() => resetEventTypeConfig(k)}><RotateCcw size={15} /></button>
                )}
              </div>
              <AnimatePresence>
                {isOpen && (
                  <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} className="overflow-hidden">
                    <div className="px-3 pb-3 pt-1 space-y-3 border-t border-slate-100">
                      <div>
                        <p className="text-[11px] font-bold text-slate-500 mb-1.5">Color</p>
                        <div className="flex flex-wrap gap-1.5">
                          {AVAILABLE_COLORS.map((col) => (
                            <button key={col} type="button" onClick={() => updateEventTypeConfig(k, { fg: col })} aria-label={col}
                              className="w-7 h-7 rounded-full grid place-items-center" style={{ background: col }}>
                              {c.fg === col && <Check size={13} className="text-white" strokeWidth={3} />}
                            </button>
                          ))}
                        </div>
                      </div>
                      <div>
                        <p className="text-[11px] font-bold text-slate-500 mb-1.5">Icono</p>
                        <div className="flex flex-wrap gap-1.5">
                          {AVAILABLE_ICONS.map(({ name, component: Ic }) => {
                            const on = c.iconName === name;
                            return (
                              <button key={name} type="button" onClick={() => updateEventTypeConfig(k, { iconName: name })} aria-label={name}
                                className="w-9 h-9 rounded-xl grid place-items-center border transition-colors"
                                style={on ? { background: c.fg, color: "#fff", borderColor: c.fg } : { color: c.fg, borderColor: `${c.fg}30` }}>
                                <Ic size={16} />
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          );
        })}
      </div>
      <form className="flex gap-2 pt-1" onSubmit={(e) => { e.preventDefault(); add(); }}>
        <input value={newName} onChange={(e) => setNewName(e.target.value)} maxLength={40}
          placeholder="Nuevo tipo de evento (ej. Bautizo, Graduación, Sesión de fotos)" data-testid="offer-type-new"
          className="flex-1 min-w-0 bg-white border border-slate-200 rounded-xl px-3 py-2.5 text-sm text-slate-800 focus:outline-none focus:ring-2 focus:ring-violet-300" />
        <button type="submit" disabled={!newName.trim()} data-testid="offer-type-add"
          className="shrink-0 flex items-center gap-1.5 px-4 rounded-xl btn-primary text-white text-sm font-bold disabled:opacity-50">
          <Plus size={15} /> Agregar
        </button>
      </form>
    </div>
  );
}

export default function OfferSettingsSection() {
  const [tab, setTab] = useState("packages");
  return (
    <Section icon={Package} title="Tipos de evento y paquetes" isNew id="tipos-y-paquetes"
      desc="Tus paquetes con precio y los tipos de evento que ofreces, listos al crear una reserva."
      keywords="paquetes precios catalogo catálogo servicios tipos de evento boda quinceañera bautizo">
      <div className="space-y-4">
        <div className="flex gap-1 p-1 rounded-2xl bg-white/50 border border-white/60">
          <Tab on={tab === "packages"} onClick={() => setTab("packages")} icon={Package} testId="offer-tab-packages">Paquetes</Tab>
          <Tab on={tab === "types"} onClick={() => setTab("types")} icon={Tags} testId="offer-tab-types">Tipos de evento</Tab>
        </div>
        {tab === "packages" ? <PackagesEditor /> : <EventTypesEditor />}
      </div>
    </Section>
  );
}
