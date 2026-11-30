"""
Cinema Productions - App Local Auto-contenida
==============================================
Ejecutar: python app.py  (o doble clic en start.bat)

Modos de base de datos:
  MONGO_URL=embedded          → Almacenamiento local en cinema_data.json (predeterminado)
  MONGO_URL=mongodb://...     → MongoDB externo (local o Atlas)
"""
from fastapi import FastAPI, APIRouter, HTTPException, UploadFile, File, Form, Body
from fastapi.responses import JSONResponse, Response, FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from dotenv import load_dotenv
import csv
import io
import os
import re
import json
import hashlib
import secrets
import logging
import base64
import uuid
import subprocess
import webbrowser
import threading
import time
import asyncio
import sys
from pathlib import Path
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional
from datetime import datetime, timezone, timedelta
from bson import ObjectId

try:                                    # sincronización con «Comprobantes Cinema Productions»
    import sync_comprobantes
except ImportError:
    sync_comprobantes = None


def _avisar_comprobantes():
    if sync_comprobantes is not None:
        sync_comprobantes.avisar()

# ROOT_DIR: dónde vive el módulo (para .env, cinema_data.json, backups, etc.)
ROOT_DIR = Path(__file__).parent

# Licencia (cinemaproductions.shop): el servidor solo arranca con una licencia activada en este
# equipo (la activa CinemaProductions.exe). CP_DEV_NO_LICENSE=1 para desarrollo.
if __name__ == "__main__":
    try:
        import license_core
    except ImportError:                 # borrar el modulo de licencia NO abre la app
        sys.stderr.write("[licencia] Falta el modulo de licencia. Reinstala Cinema Reservas.\n")
        sys.exit(3)
    # En el programa instalado (Windows) el instalador pone aqui la huella del modulo de
    # licencia original: si alguien lo cambia por uno falso, la app no arranca.
    _LC_SHA256 = "__LICENSE_CORE_SHA256__"
    if not _LC_SHA256.startswith("__"):
        import hashlib as _hl
        try:
            _lc_ok = _hl.sha256(Path(license_core.__file__).read_bytes()).hexdigest() == _LC_SHA256
        except Exception:
            _lc_ok = False
        if not _lc_ok:
            sys.stderr.write("[licencia] El modulo de licencia fue modificado. Reinstala Cinema Reservas.\n")
            sys.exit(3)
    license_core.require_valid_or_exit()

# BUNDLE_DIR: dónde PyInstaller extrae los recursos --add-data (build/, themes/, ...).
# En modo frozen (--onefile) es sys._MEIPASS (temp dir _MEI*). En dev = ROOT_DIR.
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BUNDLE_DIR = Path(sys._MEIPASS)
else:
    BUNDLE_DIR = ROOT_DIR

load_dotenv(ROOT_DIR / '.env')

DB_NAME = os.environ.get('DB_NAME', 'cinema_productions')
MONGO_URL = os.environ.get('MONGO_URL', 'embedded')
# Versión en la nube (Render u otro servidor): la app corre sin la PC; los datos viven en
# MongoDB Atlas y SIEMPRE se entra con la contraseña de la app.
_EN_NUBE = bool(os.environ.get("CR_NUBE") or os.environ.get("RENDER"))
CUSTOM_DB_FILE = ROOT_DIR / '.db_override'
# Cuando app.py está dentro de "_sistema (NO TOCAR)/", los backups deben quedar
# VISIBLES en el directorio superior (la carpeta raíz de la app de escritorio).
_VISIBLE_ROOT = ROOT_DIR.parent if ROOT_DIR.name.startswith('_sistema') else ROOT_DIR

# Carpeta de datos elegida por el cliente (Base de Datos > "¿Dónde guardamos tus datos?").
# Por defecto, la carpeta del programa. Se recuerda en ubicacion_datos.json.
DATA_LOCATION_FILE = ROOT_DIR / 'ubicacion_datos.json'


def _read_data_dir() -> Path:
    try:
        d = Path(json.loads(DATA_LOCATION_FILE.read_text(encoding='utf-8')).get('dir') or '')
        if d.is_absolute() and d.is_dir():
            return d
    except Exception:
        pass
    return _VISIBLE_ROOT


DATA_DIR = _read_data_dir()
DATA_FILE = DATA_DIR / 'cinema_data.json'
BACKUP_DIR = DATA_DIR / 'backups'
BACKUP_DIR.mkdir(parents=True, exist_ok=True)
UPDATES_DIR = ROOT_DIR / 'uploads' / 'updates'
UPDATES_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_COLLECTIONS = ['reservations', 'socios', 'app_settings', 'metas']

# ── Repo de GitHub de fábrica (pre-cargado, independiente de Emergent) ────────
DEFAULT_GITHUB_REPO = "https://github.com/AlejandroPiedrasanta/RESERVA-DE-EVENTOS"
DEFAULT_GITHUB_BRANCH = "main"

# ── Conexiones MongoDB "de fábrica" que vienen con el ejecutable de escritorio ─
# Vacio a proposito en la version que se vende: cada cliente usa su base local (o conecta
# su propio MongoDB desde Ajustes). Nunca incluir aqui credenciales propias: el codigo es publico.
FACTORY_SAVED_CONNECTIONS = []

_DEFAULT_AI_CONTEXT = (
    "# Contexto — Cinema Productions (App de escritorio independiente)\n\n"
    "Esta es la versión de escritorio: 100% local e independiente. Base de datos\n"
    "embebida (cinema_data.json) por defecto; puedes conectar tu propio MongoDB o\n"
    "MongoDB Atlas desde Ajustes → Base de Datos.\n\n"
    f"Repositorio oficial: {DEFAULT_GITHUB_REPO}\n"
)

# ── Auto-update config ────────────────────────────────────────────────────────
_UPDATE_SERVER_FILE = ROOT_DIR / 'update_server_url.txt'
_update_server_url = _UPDATE_SERVER_FILE.read_text().strip() if _UPDATE_SERVER_FILE.exists() else ""


def _read_baked_version() -> str:
    """Lee la versión REALMENTE en ejecución.

    CRÍTICO para el EXE (--onefile): el version.txt horneado en el build se
    empaqueta con `--add-data "version.txt;."`, por lo que PyInstaller lo extrae
    en `sys._MEIPASS` (BUNDLE_DIR), NO junto al .exe (ROOT_DIR). El instalador
    tampoco copia version.txt al directorio de instalación. Leer de ROOT_DIR
    provocaba que en modo congelado no se encontrara el archivo y la versión
    cayera a "0.0.0": el EXE mostraba una versión que NO concuerda con la
    instalada y creía SIEMPRE que había una actualización disponible.

    Prioridad:
      1. BUNDLE_DIR/version.txt  → versión horneada del binario en ejecución
         (siempre correcta tras un swap de binario en la auto-actualización).
      2. ROOT_DIR/version.txt    → modo desarrollo (BUNDLE_DIR == ROOT_DIR) o
         version.txt escrito junto al módulo.
    """
    for cand in (BUNDLE_DIR / 'version.txt', ROOT_DIR / 'version.txt', ROOT_DIR.parent / 'version.txt'):
        try:
            if cand.exists():
                v = (cand.read_text(encoding='utf-8') or '').strip()
                if v:
                    return v
        except Exception:
            pass
    return "0.0.0"


# Ruta preferida (para compatibilidad con código que la referencie).
_VERSION_FILE = BUNDLE_DIR / 'version.txt'
_local_version = _read_baked_version()
if os.environ.get("CP_TEST_LOCAL_VERSION"):     # solo pruebas: simular una version vieja
    _local_version = os.environ["CP_TEST_LOCAL_VERSION"].strip()
_update_status: dict = {"checked": False, "has_update": False}

# ── Determine effective MongoDB URL (override file takes priority) ────────────
_override_url = CUSTOM_DB_FILE.read_text().strip() if CUSTOM_DB_FILE.exists() else None
_effective_mongo_url = _override_url or MONGO_URL

_using_embedded = _effective_mongo_url.strip().lower() in ('embedded', '', 'local')

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)

if _using_embedded:
    from mongomock_motor import AsyncMongoMockClient
    _mongo_client = AsyncMongoMockClient()
    logger.warning("Usando base de datos embebida (cinema_data.json)")
else:
    try:
        from motor.motor_asyncio import AsyncIOMotorClient as _MotorClient
        _kw = {"serverSelectionTimeoutMS": 8000}
        if _effective_mongo_url.lower().startswith("mongodb+srv://"):
            try:
                import certifi as _certifi
                _kw["tlsCAFile"] = _certifi.where()     # TLS con certificados de certifi (Mac)
            except Exception:
                pass
        _mongo_client = _MotorClient(_effective_mongo_url, **_kw)
        logger.warning("Motor inicializado (base en la nube)")
    except Exception as _e:
        logger.error(f"Error al inicializar motor: {_e} — usando modo embebido")
        from mongomock_motor import AsyncMongoMockClient
        _mongo_client = AsyncMongoMockClient()
        _using_embedded = True

db = _mongo_client[DB_NAME]
client = _mongo_client  # alias


# ─── Embedded DB persistence ─────────────────────────────

def _serialize_doc(doc: dict) -> dict:
    """Convert MongoDB doc to JSON-serializable dict."""
    d = {}
    for k, v in doc.items():
        if k == '_id':
            d['__id'] = str(v)
        elif isinstance(v, ObjectId):
            d[k] = str(v)
        elif isinstance(v, list):
            d[k] = [_serialize_doc(i) if isinstance(i, dict) else i for i in v]
        else:
            d[k] = v
    return d


def _deserialize_doc(doc: dict) -> dict:
    """Restore JSON doc to MongoDB-compatible dict with ObjectId _id."""
    d = {}
    for k, v in doc.items():
        if k == '__id':
            try:
                d['_id'] = ObjectId(v)
            except Exception:
                d['_id'] = v
        elif isinstance(v, list):
            d[k] = [_deserialize_doc(i) if isinstance(i, dict) else i for i in v]
        else:
            d[k] = v
    return d


# Base local (embebida): todo vive en memoria y se guarda en DATA_FILE (cinema_data.json).
#   · Guardado seguro: se escribe a un temporal y se reemplaza (un corte de luz no deja
#     el archivo a medias) y la version anterior queda como cinema_data.json.bak.
#   · Si el archivo esta dañado al abrir: se usa el .bak y el dañado se guarda aparte
#     (cinema_data.danado-<fecha>.json); nunca se sobrescribe con una base vacia.
#   · Varios cambios seguidos se agrupan en un solo guardado.
DATA_BAK = DATA_FILE.with_name(DATA_FILE.name + '.bak')
EMBEDDED_COLLECTIONS = ['reservations', 'socios', 'app_settings', 'saved_themes', 'metas',
                        'reminder_log', 'reminder_sched']   # avisos ya mostrados: no repetirlos al reabrir
_save_lock = asyncio.Lock()
_save_pending = False


def _read_data_file(path: Path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict):
        raise ValueError("formato inesperado")
    return data


async def _load_embedded_data():
    if not DATA_FILE.exists() and not DATA_BAK.exists():
        logger.info("No saved data found — starting fresh.")
        return
    data, origen = None, DATA_FILE
    for cand in (DATA_FILE, DATA_BAK):
        if not cand.exists():
            continue
        try:
            data, origen = _read_data_file(cand), cand
            break
        except Exception as e:
            logger.error(f"No se pudo leer {cand.name}: {e}")
    if origen is not DATA_FILE and DATA_FILE.exists():
        # el principal esta dañado: apartarlo (no se borra) y seguir con la copia
        danado = DATA_FILE.with_name("cinema_data.danado-%s.json" % datetime.now().strftime("%Y%m%d-%H%M%S"))
        try:
            DATA_FILE.replace(danado)
            logger.error(f"cinema_data.json dañado: se aparto como {danado.name}")
        except Exception as e:
            logger.error(f"No se pudo apartar el archivo dañado: {e}")
    if data is None:
        logger.error("No hay copia legible de los datos: se empieza vacio (el dañado quedo guardado aparte).")
        return
    for col_name, docs in data.items():
        if docs and isinstance(docs, list):
            await db[col_name].insert_many([_deserialize_doc(d) for d in docs])
    logger.info(f"Loaded {sum(len(v) for v in data.values() if isinstance(v, list))} docs from {origen.name}")
    if origen is DATA_BAK:
        await _save_embedded_data()          # rehace el principal a partir de la copia


def _write_data_atomic(text: str) -> None:
    # Red de seguridad: si el archivo actual es grande y lo nuevo mucho mas chico (p. ej. se
    # arranco sin poder leer los datos), se guarda antes una copia fechada (max. 5).
    try:
        if DATA_FILE.exists():
            old_size = DATA_FILE.stat().st_size
            if old_size > 50_000 and len(text.encode('utf-8')) < old_size * 0.3:
                import shutil as _sh
                copia = DATA_FILE.with_name("cinema_data.copia-%s.json" % datetime.now().strftime("%Y%m%d-%H%M%S"))
                _sh.copy2(DATA_FILE, copia)
                logger.warning(f"Los datos bajaron de {old_size} a {len(text)} bytes: copia de seguridad en {copia.name}")
                for viejo in sorted(DATA_FILE.parent.glob("cinema_data.copia-*.json"))[:-5]:
                    viejo.unlink(missing_ok=True)
    except Exception as e:
        logger.error(f"No se pudo hacer la copia de seguridad previa: {e}")
    tmp = DATA_FILE.with_name(DATA_FILE.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    if DATA_FILE.exists():
        try:
            DATA_FILE.replace(DATA_BAK)
        except Exception:
            pass
    tmp.replace(DATA_FILE)


async def _save_embedded_data():
    """Guarda la base local. Solo actua en modo local (nunca escribe datos de la nube
    sobre el archivo local) y agrupa guardados seguidos."""
    global _save_pending
    if not _using_embedded:
        return
    _save_pending = True
    if _save_lock.locked():
        return                              # el guardado en curso recogera este cambio
    async with _save_lock:
        # Rendimiento: el endpoint y el middleware piden guardar casi a la vez; esperar un
        # instante los junta en UNA escritura (antes eran dos completas con fsync y .bak).
        await asyncio.sleep(0.05)
        while _save_pending and _using_embedded:
            _save_pending = False
            try:
                snap_db = db
                data = {}
                for col_name in EMBEDDED_COLLECTIONS:
                    docs = await snap_db[col_name].find({}).to_list(None)
                    data[col_name] = [_serialize_doc(d) for d in docs]
                if not _using_embedded or db is not snap_db:
                    break                       # se cambio de base mientras tanto: no escribir
                # convertir a texto en otro hilo (no congela el servidor) y sin sangria (mas chico)
                escrito = await asyncio.to_thread(_dump_and_write_if_changed, data)
                if escrito:
                    logger.info(f"Data saved → {DATA_FILE.name}")
            except Exception as e:
                logger.error(f"Failed to save data: {e}")
            await asyncio.sleep(0.2)        # agrupa los cambios que lleguen mientras tanto


_last_saved_digest = None


def _dump_and_write_if_changed(data) -> bool:
    """Convierte a JSON y escribe solo si cambio algo desde el ultimo guardado
    (el guardado de respaldo cada 60 s ya no reescribe el disco sin motivo)."""
    global _last_saved_digest
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    digest = hashlib.sha1(text.encode("utf-8")).digest()
    if digest == _last_saved_digest and DATA_FILE.exists():
        return False
    _write_data_atomic(text)
    _last_saved_digest = digest
    return True


async def _auto_save_loop():
    """Guardado de respaldo cada 60 s (solo en modo local)."""
    while True:
        await asyncio.sleep(60)
        await _save_embedded_data()


async def _use_embedded_db():
    """Pasa a la base local cargando lo que ya habia en cinema_data.json."""
    global db, client, _using_embedded, _autosave_task
    from mongomock_motor import AsyncMongoMockClient
    new_client = AsyncMongoMockClient()
    db = new_client[DB_NAME]
    client = new_client
    _using_embedded = True
    await _load_embedded_data()
    if _autosave_task is None or _autosave_task.done():
        _autosave_task = asyncio.create_task(_auto_save_loop())


_autosave_task = None


def _new_motor_client(url: str, timeout_ms: int = 8000, io_loop=None):
    """Cliente MongoDB (nube). Usa los certificados de certifi para TLS: en la app de Mac
    empaquetada Python no trae los del sistema y Atlas fallaria con CERTIFICATE_VERIFY_FAILED."""
    from motor.motor_asyncio import AsyncIOMotorClient
    # connectTimeoutMS también limita la búsqueda DNS de las direcciones mongodb+srv://
    kw = {"serverSelectionTimeoutMS": timeout_ms, "connectTimeoutMS": timeout_ms}
    if io_loop is not None:
        kw["io_loop"] = io_loop
    low = url.lower()
    if (low.startswith("mongodb+srv://") or "tls=true" in low or "ssl=true" in low) and "tlscafile" not in low:
        try:
            import certifi
            kw["tlsCAFile"] = certifi.where()
        except Exception:
            pass
    return AsyncIOMotorClient(url, **kw)


async def _new_motor_client_async(url: str, timeout_ms: int = 8000):
    """Igual que _new_motor_client pero sin congelar el servidor: crear el cliente de una
    dirección mongodb+srv:// hace una búsqueda DNS que bloquea. Se hace en otro hilo y con
    tiempo máximo, así la app sigue respondiendo mientras se conecta."""
    loop = asyncio.get_running_loop()
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_new_motor_client, url, timeout_ms, loop),
            timeout=timeout_ms / 1000 + 7)
    except asyncio.TimeoutError:
        raise RuntimeError("DNS timed out: no se encontró el servidor")


async def _mongo_ping(cli, timeout_ms: int = 8000):
    """Ping con tiempo máximo (por si el driver no respeta sus propios límites)."""
    await asyncio.wait_for(cli[DB_NAME].command("ping"), timeout=timeout_ms / 1000 + 7)


# ─── Lifespan ─────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    global db, client, _using_embedded, _autosave_task
    _task = None

    # ── Verify MongoDB connection or fall back to embedded ──────────────────
    if _EN_NUBE and _using_embedded:
        # el disco de un servidor en la nube se borra al reiniciar: sin Atlas se perderían datos
        raise RuntimeError("Versión en la nube: falta MONGO_URL con la dirección de MongoDB Atlas.")
    if _EN_NUBE:
        for _i in range(6):             # en la nube no hay base local de respaldo: se reintenta
            try:
                await asyncio.wait_for(db.command("ping"), timeout=10.0)
                break
            except Exception as _e:
                logger.error("Nube: MongoDB Atlas no responde (%s). Reintento %d/6", _e, _i + 1)
                await asyncio.sleep(5)
        else:
            raise RuntimeError("Versión en la nube: no se pudo conectar con MongoDB Atlas.")
    if not _using_embedded:
        try:
            await asyncio.wait_for(db.command("ping"), timeout=9.0)
            logger.warning("MongoDB Atlas: conexión verificada OK")
        except Exception as _conn_err:
            logger.error(
                f"MongoDB no accesible ({_conn_err}). "
                "Revisa tu conexión a internet o el archivo .env. "
                "Activando modo embebido temporal."
            )
            from mongomock_motor import AsyncMongoMockClient
            _fb = AsyncMongoMockClient()
            db = _fb[DB_NAME]
            client = _fb
            _using_embedded = True

    if _using_embedded:
        await _load_embedded_data()
        _task = _autosave_task = asyncio.create_task(_auto_save_loop())

    # ── SEED_APP_SETTINGS: sembrar github_config de fábrica ──────────────────
    # Persiste el repositorio oficial en la BD si no existe (funciona tanto en
    # embedded como en MongoDB real). Así la copia de seguridad y cualquier
    # herramienta que lea app_settings lo hereda automáticamente.
    try:
        existing = await db.app_settings.find_one({}, {"github_config": 1}) or {}
        gh = existing.get("github_config") or {}
        if not gh.get("repo_url"):
            await db.app_settings.update_one(
                {},
                {"$set": {
                    "github_config.repo_url": DEFAULT_GITHUB_REPO,
                    "github_config.branch": DEFAULT_GITHUB_BRANCH,
                }},
                upsert=True,
            )
            logger.warning(f"Factory GitHub repo seeded: {DEFAULT_GITHUB_REPO}")
            if _using_embedded:
                await _save_embedded_data()
    except Exception as _seed_err:
        logger.warning(f"No se pudo sembrar github_config de fábrica: {_seed_err}")

    # ── Seed default "Minimalista" theme si la BD está vacía ────────────────
    # (1) si existe un mirror local themes/saved_themes.json (viene con el ZIP
    #     descargable), se importa para no perder los temas subidos a GitHub;
    # (2) si sigue vacío, se crea un "Minimalista" mínimo por defecto;
    # (3) se marca default_theme_id/name/appearance_snapshot en app_settings.
    try:
        seeded_default_id = None
        seeded_default_snapshot = None
        themes_json_path = ROOT_DIR / "themes" / "saved_themes.json"
        if themes_json_path.exists():
            try:
                data = json.loads(themes_json_path.read_text(encoding="utf-8"))
                for t in (data.get("themes") or []):
                    name = t.get("name", "Minimalista")
                    existing = await db.saved_themes.find_one({"name": name})
                    if existing:
                        tid = existing["_id"]
                    else:
                        ins = await db.saved_themes.insert_one({
                            "name": name,
                            "snapshot": t.get("snapshot", {}),
                            "created_at": t.get("created_at") or datetime.now(timezone.utc).isoformat(),
                            "updated_at": t.get("updated_at") or "",
                            "is_default": bool(t.get("is_default", False)),
                        })
                        tid = ins.inserted_id
                    if t.get("is_default") and not seeded_default_id:
                        seeded_default_id = tid
                        seeded_default_snapshot = t.get("snapshot", {})
            except Exception as ex:
                logger.warning(f"No se pudo leer themes/saved_themes.json: {ex}")

        if await db.saved_themes.count_documents({}) == 0:
            default_snapshot = {"sidebar_style": "island", "nav_config": "[]"}
            ins = await db.saved_themes.insert_one({
                "name": "Minimalista",
                "snapshot": default_snapshot,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": "",
                "is_default": True,
            })
            seeded_default_id = ins.inserted_id
            seeded_default_snapshot = default_snapshot
            logger.warning("Seeded default 'Minimalista' theme (fallback)")

        cur_settings = await db.app_settings.find_one({}, {"default_theme_id": 1, "appearance_user_at": 1}) or {}
        existing_default = cur_settings.get("default_theme_id")
        if isinstance(existing_default, ObjectId):
            await db.app_settings.update_one(
                {}, {"$set": {"default_theme_id": str(existing_default)}}
            )
            existing_default = str(existing_default)

        if not existing_default:
            if not seeded_default_id:
                minimal = await db.saved_themes.find_one({"name": {"$regex": "^minimal", "$options": "i"}})
                if not minimal:
                    minimal = await db.saved_themes.find_one({}, sort=[("created_at", 1)])
                if minimal:
                    seeded_default_id = minimal["_id"]
                    seeded_default_snapshot = minimal.get("snapshot", {})
            if seeded_default_id:
                doc_st = await db.saved_themes.find_one({"_id": seeded_default_id}) or {}
                marca = {"default_theme_id": str(seeded_default_id),
                         "default_theme_name": doc_st.get("name", "Minimalista")}
                if not cur_settings.get("appearance_user_at"):   # no pisar la apariencia elegida
                    marca["appearance_snapshot"] = seeded_default_snapshot or doc_st.get("snapshot", {})
                    marca["appearance_updated_at"] = datetime.now(timezone.utc).isoformat()
                await db.app_settings.update_one(
                    {},
                    {"$set": marca},
                    upsert=True,
                )
                logger.warning(f"Marcado tema por defecto: {doc_st.get('name', 'Minimalista')}")

        if _using_embedded:
            # en segundo plano: el servidor ya puede contestar mientras se guarda (y si no
            # cambio nada, ni siquiera se escribe el archivo)
            asyncio.create_task(_save_embedded_data())
    except Exception as _theme_seed_err:
        logger.warning(f"No se pudo sembrar tema por defecto: {_theme_seed_err}")

    # ── Pull inicial de themes desde GitHub (best-effort, sin bloquear) ─────
    asyncio.create_task(_pull_themes_from_github_safe())

    # ── Check for updates in background ──────────────────────────────────────
    if not _EN_NUBE:   # en la nube no: avisos, recordatorios y copias diarias los hace la PC
        asyncio.create_task(_check_for_updates())
    # aviso de version nueva (notificacion + correo/Telegram/celular), una vez por version
    if not _EN_NUBE:
        asyncio.create_task(_update_announce_loop())

    # ── Recordatorios con notificación emergente del sistema ─────────────────
    _rem_task = asyncio.create_task(_reminder_loop() if not _EN_NUBE else asyncio.sleep(0))

    # ── Copia de seguridad automática diaria (en la carpeta de datosackups) ─
    if not _EN_NUBE:
        asyncio.create_task(_daily_auto_backup())
        asyncio.create_task(_sync_loop())           # PC + nube a la vez

    # ── Sincronización con el programa Comprobantes (si está instalado) ─────
    _sync_task = None
    if sync_comprobantes is not None:
        sync_comprobantes.configurar(DATA_DIR)
        _sync_task = asyncio.create_task(sync_comprobantes.bucle(lambda: db, _save_embedded_data))

    # ── Acceso desde el celular (túnel), si el cliente lo activó ─────────────
    _remote_task = asyncio.create_task(_remote_watchdog()) if not _EN_NUBE else asyncio.create_task(asyncio.sleep(0))

    yield
    _remote_task.cancel()
    await asyncio.to_thread(_stop_tunnel)
    _rem_task.cancel()
    if _sync_task:
        _sync_task.cancel()
    if _using_embedded:
        if _task:
            _task.cancel()
        await _save_embedded_data()
    _mongo_client.close()


app = FastAPI(title="Cinema Productions", lifespan=lifespan)
api_router = APIRouter(prefix="/api")


# ─── Helpers ──────────────────────────────────────────────

def doc_to_dict(doc: dict) -> dict:
    if doc is None:
        return {}
    d = {k: v for k, v in doc.items() if k != '_id'}
    if '_id' in doc:
        d['id'] = str(doc['_id'])
    return d


# ─── Models ───────────────────────────────────────────────

# ── Validaciones comunes (mensajes en español para mostrar tal cual) ─────────
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _v_name(v, label="El nombre"):
    if v is None:
        return v
    v = str(v).strip()
    if not v:
        raise ValueError(f"{label} es obligatorio")
    return v


def _v_date(v):
    if v is None:
        return v
    v = str(v).strip()
    try:
        datetime.strptime(v[:10], "%Y-%m-%d")
    except ValueError:
        raise ValueError("La fecha del evento no es válida (formato AAAA-MM-DD)")
    return v


def _v_email(v):
    if v is None:
        return v
    v = str(v).strip()
    if not v:
        return None
    if not _EMAIL_RE.match(v):
        raise ValueError("El correo electrónico no es válido")
    return v


def _v_non_negative(v, label):
    if v is not None and v < 0:
        raise ValueError(f"{label} no puede ser negativo")
    return v


class ReservationCreate(BaseModel):
    client_name: str
    client_phone: Optional[str] = None
    client_email: Optional[str] = None
    event_type: str
    event_date: str
    event_time: Optional[str] = None
    venue: Optional[str] = None
    guests_count: Optional[int] = None
    total_amount: float
    advance_paid: float = 0.0
    status: str = "Pendiente"
    notes: Optional[str] = None
    package_type: Optional[str] = None
    # el formulario permite elegir socio (y ubicaciones) ya al crear: antes se descartaban
    assigned_partners: Optional[list] = None
    locations: Optional[list] = None

    @field_validator("client_name")
    @classmethod
    def _name(cls, v):
        return _v_name(v, "El nombre del cliente")

    @field_validator("event_type")
    @classmethod
    def _type(cls, v):
        return _v_name(v, "El tipo de evento")

    @field_validator("event_date")
    @classmethod
    def _date(cls, v):
        return _v_date(v)

    @field_validator("client_email")
    @classmethod
    def _email(cls, v):
        return _v_email(v)

    @field_validator("guests_count")
    @classmethod
    def _guests(cls, v):
        return _v_non_negative(v, "El número de invitados")

    @field_validator("total_amount")
    @classmethod
    def _total(cls, v):
        return _v_non_negative(v, "El monto total")

    @field_validator("advance_paid")
    @classmethod
    def _adv(cls, v):
        return _v_non_negative(v, "El anticipo")

    @model_validator(mode="after")
    def _adv_le_total(self):
        if (self.advance_paid or 0) > (self.total_amount or 0) + 0.005:
            raise ValueError("El anticipo no puede ser mayor que el monto total")
        return self


class ReservationUpdate(BaseModel):
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    client_email: Optional[str] = None
    event_type: Optional[str] = None
    event_date: Optional[str] = None
    event_time: Optional[str] = None
    venue: Optional[str] = None
    guests_count: Optional[int] = None
    total_amount: Optional[float] = None
    advance_paid: Optional[float] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    locations: Optional[list] = None
    assigned_partners: Optional[list] = None
    package_type: Optional[str] = None

    @field_validator("client_name")
    @classmethod
    def _name(cls, v):
        return _v_name(v, "El nombre del cliente")

    @field_validator("event_type")
    @classmethod
    def _type(cls, v):
        return _v_name(v, "El tipo de evento")

    @field_validator("event_date")
    @classmethod
    def _date(cls, v):
        return _v_date(v)

    @field_validator("client_email")
    @classmethod
    def _email(cls, v):
        return "" if v is not None and not str(v).strip() else _v_email(v)

    @field_validator("guests_count")
    @classmethod
    def _guests(cls, v):
        return _v_non_negative(v, "El número de invitados")

    @field_validator("total_amount")
    @classmethod
    def _total(cls, v):
        return _v_non_negative(v, "El monto total")

    @field_validator("advance_paid")
    @classmethod
    def _adv(cls, v):
        return _v_non_negative(v, "El anticipo")


class SocioCreate(BaseModel):
    name: str
    role: str = "Fotógrafo"
    phone: Optional[str] = None
    email: Optional[str] = None
    notes: Optional[str] = None
    rate_per_event: Optional[float] = None

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return _v_name(v, "El nombre del socio")

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        return _v_email(v)

    @field_validator("rate_per_event")
    @classmethod
    def _rate(cls, v):
        return _v_non_negative(v, "La tarifa por evento")


class SocioUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    notes: Optional[str] = None
    rate_per_event: Optional[float] = None

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return _v_name(v, "El nombre del socio")

    @field_validator("email")
    @classmethod
    def _email(cls, v):
        return "" if v is not None and not str(v).strip() else _v_email(v)

    @field_validator("rate_per_event")
    @classmethod
    def _rate(cls, v):
        return _v_non_negative(v, "La tarifa por evento")


class NotificationSettingsModel(BaseModel):
    reminders_enabled: bool = False
    reminder_days: Optional[int] = 3
    reminder_periods: Optional[list] = None
    reminder_time: Optional[str] = "09:00"
    reminder_hours_before: Optional[int] = 0
    desktop_notifications: Optional[bool] = None
    email_enabled: Optional[bool] = None
    admin_email: Optional[str] = None
    admin_whatsapp: Optional[str] = None
    notification_channel: str = "email"
    resend_api_key: Optional[str] = None
    resend_sender_name: Optional[str] = None
    resend_cc: Optional[str] = None
    resend_subject_template: Optional[str] = None
    notify_client: Optional[bool] = False
    telegram_enabled: Optional[bool] = False
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    ntfy_enabled: Optional[bool] = False
    ntfy_topic: Optional[str] = None
    company_name: Optional[str] = None
    company_address: Optional[str] = None
    company_phone: Optional[str] = None
    company_email: Optional[str] = None
    company_logo: Optional[str] = None
    currency: Optional[str] = "Q"
    language: Optional[str] = "es"
    timezone: Optional[str] = None


class DBConnectRequest(BaseModel):
    url: str


# ─── Routes ───────────────────────────────────────────────

@api_router.get("/")
async def root():
    mode = "embedded" if _using_embedded else "mongodb"
    return {"message": "Cinema Productions API", "db_mode": mode}


@api_router.get("/stats")
async def get_stats():
    total = await db.reservations.count_documents({})
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    # Fetch all active reservations (include assigned_partners for real_income)
    all_res = await db.reservations.find(
        {},
        {"event_date": 1, "status": 1, "total_amount": 1, "advance_paid": 1,
         "assigned_partners": 1, "_id": 0}
    ).to_list(None)

    upcoming = sum(
        1 for d in all_res
        if d.get("event_date", "") >= today_str
        and d.get("status") not in ("Cancelado", "Completado")
    )
    active_docs = [d for d in all_res if d.get("status") not in ("Cancelado",)]

    total_pending = sum(
        max(0, (d.get("total_amount") or 0) - (d.get("advance_paid") or 0))
        for d in active_docs
    )
    total_event_amount = sum((d.get("total_amount") or 0) for d in active_docs)
    total_partner_cost = sum(
        p.get("payment", 0) or 0
        for d in active_docs
        for p in (d.get("assigned_partners") or [])
    )

    return {
        "total_reservations": total,
        "upcoming_events": upcoming,
        "pending_payment": round(total_pending, 2),
        "real_income": round(total_event_amount - total_partner_cost, 2),
    }


@api_router.get("/reservations")
async def list_reservations():
    docs = await db.reservations.find({}, {"receipt_images.data": 0}).to_list(None)
    return [doc_to_dict(d) for d in docs]


@api_router.post("/reservations", status_code=201)
async def create_reservation(reservation: ReservationCreate):
    doc = reservation.model_dump()
    doc["assigned_partners"] = doc.get("assigned_partners") or []
    if doc.get("locations") is None:
        doc.pop("locations", None)
    doc["receipt_images"] = []
    doc["created_at"] = datetime.now(timezone.utc).isoformat()
    result = await db.reservations.insert_one(doc)
    doc["id"] = str(result.inserted_id)
    doc.pop("_id", None)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    _avisar_comprobantes()
    return doc


@api_router.get("/reservations/{reservation_id}")
async def get_reservation(reservation_id: str):
    try:
        oid = ObjectId(reservation_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    doc = await db.reservations.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Reserva no encontrada")
    return doc_to_dict(doc)


@api_router.put("/reservations/{reservation_id}")
async def update_reservation(reservation_id: str, reservation: ReservationUpdate):
    try:
        oid = ObjectId(reservation_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    # Solo los campos que se enviaron. Un campo enviado vacio (null) se BORRA (antes se
    # ignoraba y la pantalla decia "guardado" aunque el dato volvia). Los obligatorios no.
    update_data = reservation.model_dump(exclude_unset=True)
    for k in ("client_name", "event_type", "event_date", "total_amount", "advance_paid", "status"):
        if update_data.get(k, "x") is None:
            update_data.pop(k)
    if not update_data:
        raise HTTPException(status_code=400, detail="Sin datos para actualizar")
    if "advance_paid" in update_data or "total_amount" in update_data:
        cur = await db.reservations.find_one({"_id": oid}, {"total_amount": 1, "advance_paid": 1})
        if not cur:
            raise HTTPException(status_code=404, detail="Reserva no encontrada")
        total = update_data.get("total_amount", cur.get("total_amount") or 0)
        adv = update_data.get("advance_paid", cur.get("advance_paid") or 0)
        if (adv or 0) > (total or 0) + 0.005:
            raise HTTPException(status_code=422, detail="El anticipo no puede ser mayor que el monto total")
    result = await db.reservations.update_one({"_id": oid}, {"$set": update_data})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Reserva no encontrada")
    doc = await db.reservations.find_one({"_id": oid})
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    _avisar_comprobantes()
    return doc_to_dict(doc)


@api_router.delete("/reservations/{reservation_id}")
async def delete_reservation(reservation_id: str):
    try:
        oid = ObjectId(reservation_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    previa = await db.reservations.find_one({"_id": oid}, {"receipt_images.data": 0}) or {}
    result = await db.reservations.delete_one({"_id": oid})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Reserva no encontrada")
    _borrar_imagenes_recibos(previa.get("receipt_images") or [])
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    _avisar_comprobantes()
    return {"message": "Reserva eliminada"}


def _borrar_imagenes_recibos(recibos):
    """Borra del disco las imagenes de comprobante guardadas como archivo."""
    if sync_comprobantes is None:
        return
    for img in recibos:
        if img.get("archivo"):
            sync_comprobantes.borrar_imagen(img)


@api_router.get("/receipt-files/{nombre}")
async def receipt_file(nombre: str):
    """Imagen de comprobante guardada como archivo (uploads/comprobantes). Su nombre es unico,
    asi que el navegador la guarda en cache para siempre."""
    p = sync_comprobantes.archivo_recibo(nombre) if sync_comprobantes is not None else None
    if p is None or not p.is_file():
        raise HTTPException(status_code=404, detail="Imagen no encontrada")
    tipo = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(str(p), media_type=tipo,
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ─── Comprobantes (programa de comprobantes del estudio) ──────────────────────
# Panel en Base de Datos: comprobantes_ui.js (se inyecta en index.html).

def _estado_comprobantes(extra=None):
    if sync_comprobantes is None:
        return {"disponible": False}
    s = dict(sync_comprobantes.estado)
    s["ruta"] = str(sync_comprobantes.ruta_historial())
    s["encontrado"] = sync_comprobantes.ruta_historial().is_file()
    s.update(extra or {})
    return {"disponible": True, **s}


def _sin_comprobantes():
    if sync_comprobantes is None:
        raise HTTPException(status_code=404, detail="Sincronización con Comprobantes no disponible")


@api_router.get("/comprobantes/sync")
async def comprobantes_sync_status():
    """Estado de la sincronización con el programa Comprobantes."""
    return _estado_comprobantes()


@api_router.post("/comprobantes/conectar")
async def comprobantes_conectar():
    _sin_comprobantes()
    await sync_comprobantes.conectar(db, True)
    await _save_embedded_data()
    return _estado_comprobantes()


@api_router.post("/comprobantes/desconectar")
async def comprobantes_desconectar():
    _sin_comprobantes()
    await sync_comprobantes.conectar(db, False)
    return _estado_comprobantes()


@api_router.post("/comprobantes/resincronizar")
async def comprobantes_resincronizar():
    _sin_comprobantes()
    r = await sync_comprobantes.resincronizar(db)
    await _save_embedded_data()
    return _estado_comprobantes({"hechos": r.get("hechos", 0)})


@api_router.get("/comprobantes/paquetes")
async def comprobantes_paquetes():
    """Paquetes del programa Comprobantes (para elegirlos al crear una reserva). Solo si esta conectado."""
    if sync_comprobantes is None or not (sync_comprobantes.estado.get("conectado")):
        return {"paquetes": [], "eventos": []}
    return await asyncio.to_thread(sync_comprobantes.leer_paquetes)


@api_router.post("/comprobantes/ahora")
async def comprobantes_ahora():
    """Lo llama Comprobantes al guardar un comprobante: sincroniza en seguida."""
    _sin_comprobantes()
    sync_comprobantes.avisar()
    return {"ok": True}


@api_router.post("/comprobantes/ubicacion")
async def comprobantes_ubicacion(body: dict):
    _sin_comprobantes()
    try:
        sync_comprobantes.elegir_ruta((body or {}).get("ruta") or None)
    except OSError as e:
        raise HTTPException(status_code=400, detail=f"No se pudo guardar la ubicación: {e}")
    await sync_comprobantes.sincronizar(db)
    await _save_embedded_data()
    return _estado_comprobantes()


@api_router.get("/comprobantes/ui.js")
async def comprobantes_ui_js():
    for d in (BUNDLE_DIR, ROOT_DIR):
        f = d / "comprobantes_ui.js"
        if f.is_file():
            return FileResponse(str(f), media_type="application/javascript",
                                headers={"Cache-Control": "no-cache"})
    return Response("", media_type="application/javascript")


@api_router.post("/reservations/{reservation_id}/receipts")
async def upload_receipt(reservation_id: str, file: UploadFile = File(...)):
    try:
        oid = ObjectId(reservation_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Archivo muy grande (máx 10MB)")
    b64 = base64.b64encode(content).decode("utf-8")
    receipt = {
        "id": str(uuid.uuid4()),
        "filename": file.filename,
        "content_type": file.content_type,
        "data": b64,
        "uploaded_at": datetime.now(timezone.utc).isoformat()
    }
    result = await db.reservations.update_one({"_id": oid}, {"$push": {"receipt_images": receipt}})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Reserva no encontrada")
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {k: v for k, v in receipt.items() if k != "data"}


@api_router.delete("/reservations/{reservation_id}/receipts/{receipt_id}")
async def delete_receipt(reservation_id: str, receipt_id: str):
    try:
        oid = ObjectId(reservation_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    previa = await db.reservations.find_one({"_id": oid}, {"receipt_images.data": 0}) or {}
    quitado = next((i for i in (previa.get("receipt_images") or []) if i.get("id") == receipt_id), None)
    result = await db.reservations.update_one(
        {"_id": oid}, {"$pull": {"receipt_images": {"id": receipt_id}}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Reserva no encontrada")
    if quitado:
        _borrar_imagenes_recibos([quitado])
        if quitado.get("comprobante_pago_id") is not None and (previa.get("comprobante_sync") or {}).get("cliente_id"):
            # vino de Comprobantes: que la sincronizacion no la vuelva a poner
            await db.reservations.update_one(
                {"_id": oid}, {"$addToSet": {"comprobante_sync.recibos_quitados": quitado["comprobante_pago_id"]}})
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"message": "Comprobante eliminado"}


@api_router.get("/export/reservations")
async def export_reservations(format: str = "csv"):
    docs = await db.reservations.find({}, {"receipt_images": 0}).to_list(None)
    data = [doc_to_dict(d) for d in docs]
    if format == "json":
        return JSONResponse(content=data,
                            headers={"Content-Disposition": "attachment; filename=reservaciones.json"})
    if not data:
        return Response("", media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=reservaciones.csv"})
    output = io.StringIO()
    fields = ["id", "client_name", "client_phone", "client_email", "event_type", "event_date",
              "event_time", "venue", "guests_count", "total_amount", "advance_paid", "status", "notes", "created_at"]
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(data)
    return Response(output.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=reservaciones.csv"})


@api_router.get("/calendar")
async def get_calendar_events():
    docs = await db.reservations.find(
        {"status": {"$nin": ["Cancelado"]}},
        # el calendario muestra hora, lugar, total y saldo: antes llegaban vacios
        {"client_name": 1, "event_date": 1, "event_type": 1, "status": 1, "_id": 1,
         "event_time": 1, "venue": 1, "total_amount": 1, "advance_paid": 1, "guests_count": 1,
         "package_type": 1, "client_phone": 1}
    ).to_list(None)
    return [doc_to_dict(d) for d in docs]


# ─── Socios ───────────────────────────────────────────────

@api_router.get("/socios")
async def list_socios():
    # incluye la foto: las pantallas de socios la muestran desde esta lista
    docs = await db.socios.find({}).to_list(None)
    return [doc_to_dict(d) for d in docs]


@api_router.post("/socios", status_code=201)
async def create_socio(socio: SocioCreate):
    doc = socio.model_dump()
    doc.update({"photo": None, "photo_content_type": None,
                "created_at": datetime.now(timezone.utc).isoformat()})
    result = await db.socios.insert_one(doc)
    doc["id"] = str(result.inserted_id)
    doc.pop("_id", None)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return doc


@api_router.get("/socios/{socio_id}")
async def get_socio(socio_id: str):
    try:
        oid = ObjectId(socio_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    doc = await db.socios.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Socio no encontrado")
    return doc_to_dict(doc)


@api_router.put("/socios/{socio_id}")
async def update_socio(socio_id: str, socio: SocioUpdate):
    try:
        oid = ObjectId(socio_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    # Campos enviados vacios (null) se borran (email, telefono, notas, tarifa); el nombre no.
    update_data = socio.model_dump(exclude_unset=True)
    for k in ("name", "role"):
        if update_data.get(k, "x") is None:
            update_data.pop(k)
    if not update_data:
        raise HTTPException(status_code=400, detail="Sin datos para actualizar")
    result = await db.socios.update_one({"_id": oid}, {"$set": update_data})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Socio no encontrado")
    doc = await db.socios.find_one({"_id": oid})
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return doc_to_dict(doc)


@api_router.delete("/socios/{socio_id}")
async def delete_socio(socio_id: str):
    try:
        oid = ObjectId(socio_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    result = await db.socios.delete_one({"_id": oid})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Socio no encontrado")
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"message": "Socio eliminado"}


@api_router.post("/socios/{socio_id}/photo")
async def upload_socio_photo(socio_id: str, file: UploadFile = File(...)):
    try:
        oid = ObjectId(socio_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    content = await file.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Archivo muy grande (máx 5MB)")
    b64 = base64.b64encode(content).decode("utf-8")
    result = await db.socios.update_one(
        {"_id": oid}, {"$set": {"photo": b64, "photo_content_type": file.content_type}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Socio no encontrado")
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"message": "Foto actualizada"}


@api_router.delete("/socios/{socio_id}/photo")
async def delete_socio_photo(socio_id: str):
    try:
        oid = ObjectId(socio_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    result = await db.socios.update_one({"_id": oid}, {"$set": {"photo": None, "photo_content_type": None}})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Socio no encontrado")
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"message": "Foto eliminada"}


@api_router.get("/financials")
async def get_financials():
    docs = await db.reservations.find(
        {"status": {"$nin": ["Cancelado"]}},
        {"total_amount": 1, "advance_paid": 1, "assigned_partners": 1}
    ).to_list(None)
    total_event = sum((d.get("total_amount") or 0) for d in docs)
    total_advance = sum((d.get("advance_paid") or 0) for d in docs)
    total_cost = total_paid = total_pending = 0
    for d in docs:
        for p in (d.get("assigned_partners") or []):
            amt = p.get("payment") or 0
            total_cost += amt
            if p.get("payment_status") == "Pagado":
                total_paid += amt
            else:
                total_pending += amt
    return {
        "total_event_amount": round(total_event, 2),
        "total_advance": round(total_advance, 2),
        "total_partner_cost": round(total_cost, 2),
        "total_paid_to_partners": round(total_paid, 2),
        "total_pending_to_partners": round(total_pending, 2),
        "real_income": round(total_event - total_cost, 2),
    }


@api_router.get("/settings")
async def get_app_settings():
    doc = await db.app_settings.find_one({}, {"_id": 0})
    if not doc:
        return {}
    doc.pop("app_password_hash", None)
    if doc.get("resend_api_key"):
        key = doc["resend_api_key"]
        doc["resend_api_key"] = "re_" + "*" * 20 + key[-4:] if len(key) > 4 else "****"
        doc["has_resend_key"] = True
    else:
        doc["has_resend_key"] = False
    # el token de Telegram no se devuelve: la pantalla muestra puntos y, si no se cambia,
    # al guardar no se toca (antes la pantalla lo veía vacío y al guardar lo borraba)
    doc["has_telegram_token"] = bool(doc.get("telegram_bot_token"))
    if doc.get("telegram_bot_token"):
        doc["telegram_bot_token"] = "****"
    return doc


@api_router.put("/settings")
async def update_app_settings(settings: NotificationSettingsModel):
    update_doc = {k: v for k, v in settings.model_dump().items() if v is not None}
    # Don't overwrite the real key if frontend sends a masked placeholder
    key = update_doc.get("resend_api_key") or ""
    if "****" in key or key.startswith("re_" + "*"):
        update_doc.pop("resend_api_key", None)
    telegram_token = update_doc.get("telegram_bot_token") or ""
    if "•" in telegram_token or "****" in telegram_token:
        update_doc.pop("telegram_bot_token", None)
    existing = await db.app_settings.find_one({}, {"_id": 0})
    if existing:
        await db.app_settings.update_one({}, {"$set": update_doc})
    else:
        await db.app_settings.insert_one(update_doc)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    asyncio.create_task(_run_reminders())             # aplicar ya los nuevos ajustes de aviso
    saved = await db.app_settings.find_one({}, {"_id": 0})
    if saved and saved.get("resend_api_key"):
        key = saved["resend_api_key"]
        saved["resend_api_key"] = "re_" + "*" * 20 + key[-4:] if len(key) > 4 else "****"
        saved["has_resend_key"] = True
    elif saved:
        saved["has_resend_key"] = False
    if saved:
        saved["has_telegram_token"] = bool(saved.get("telegram_bot_token"))
        if saved.get("telegram_bot_token"):
            saved["telegram_bot_token"] = "****"
    return saved or {}


@api_router.get("/settings/database")
async def get_db_stats():
    if _using_embedded:
        counts = {}
        total_docs = 0
        for col in ['reservations', 'socios', 'app_settings']:
            n = await db[col].count_documents({})
            counts[col] = n
            total_docs += n
        data_file_size = DATA_FILE.stat().st_size if DATA_FILE.exists() else 0

        def fmt(b):
            if b < 1024:
                return f"{b} B"
            elif b < 1024 ** 2:
                return f"{b / 1024:.1f} KB"
            return f"{b / (1024 ** 2):.2f} MB"

        return {
            "db_name": DB_NAME + " (embebida)",
            "collections": len(counts),
            "objects": total_docs,
            "data_size": fmt(data_file_size),
            "storage_size": fmt(data_file_size),
            "index_size": "0 B",
            "total_size": fmt(data_file_size),
            "used_size": fmt(data_file_size),
            "free_size": "Ilimitado (disco local)",
            "limit_size": "—",
            "used_pct": 0,
            "is_atlas": False,
            "current_url": "embedded (cinema_data.json)",
            "is_custom": False,
        }
    try:
        raw = await db.command("dbstats")
        storage_bytes = raw.get("storageSize", 0)
        data_bytes = raw.get("dataSize", 0)
        index_bytes = raw.get("indexSize", 0)

        def fmt(b):
            if b < 1024:
                return f"{b} B"
            elif b < 1024 ** 2:
                return f"{b / 1024:.1f} KB"
            return f"{b / (1024 ** 2):.2f} MB"

        is_custom = CUSTOM_DB_FILE.exists()
        current_url = CUSTOM_DB_FILE.read_text().strip() if is_custom else MONGO_URL
        display_url = current_url
        if "@" in current_url:
            proto_end = current_url.find("://") + 3
            at_pos = current_url.rfind("@")
            display_url = current_url[:proto_end] + "***:***@" + current_url[at_pos + 1:]
        is_atlas = current_url.startswith("mongodb+srv")
        used = storage_bytes + index_bytes
        limit_bytes = 512 * 1024 ** 2
        free_bytes = max(0, limit_bytes - used)
        return {
            "db_name": DB_NAME,
            "collections": raw.get("collections", 0),
            "objects": raw.get("objects", 0),
            "data_size": fmt(data_bytes),
            "storage_size": fmt(storage_bytes),
            "index_size": fmt(index_bytes),
            "total_size": fmt(used),
            "used_size": fmt(used),
            "free_size": fmt(free_bytes),
            "limit_size": fmt(limit_bytes),
            "used_pct": round(min(100, used / limit_bytes * 100), 1),
            "is_atlas": is_atlas,
            "current_url": display_url,
            "is_custom": is_custom,
        }
    except Exception as e:
        # Atlas not reachable — return safe fallback so UI doesn't crash
        is_custom = CUSTOM_DB_FILE.exists()
        current_url = CUSTOM_DB_FILE.read_text().strip() if is_custom else _effective_mongo_url
        display_url = current_url
        if "@" in current_url:
            proto_end = current_url.find("://") + 3
            at_pos = current_url.rfind("@")
            display_url = current_url[:proto_end] + "***:***@" + current_url[at_pos + 1:]
        return {
            "db_name": DB_NAME,
            "collections": 0,
            "objects": 0,
            "data_size": "—",
            "storage_size": "—",
            "index_size": "—",
            "total_size": "—",
            "current_url": display_url,
            "is_custom": is_custom,
            "connection_error": str(e),
        }


@api_router.post("/settings/database/test")
async def test_db_connection(req: DBConnectRequest):
    url = req.url.strip()
    if url.lower() in ("embedded", "", "local"):
        return {"success": True, "message": "Modo embebido seleccionado"}
    if not url.lower().startswith(("mongodb://", "mongodb+srv://")):
        raise HTTPException(status_code=400, detail="La dirección debe empezar por mongodb:// o mongodb+srv://")
    test_client = None
    try:
        test_client = await _new_motor_client_async(url, 8000)
        await _mongo_ping(test_client)
        return {"success": True, "message": "Conexión exitosa"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=_mongo_error_text(e))
    finally:
        if test_client is not None:
            test_client.close()


def _mongo_error_text(e: Exception) -> str:
    """Explica en palabras simples por que no conecta la base en la nube."""
    s = str(e)
    low = s.lower()
    if "authentication failed" in low or "bad auth" in low:
        return "Usuario o contraseña de la base de datos incorrectos."
    if "certificate" in low:
        return "No se pudo verificar el certificado seguro del servidor de la base de datos."
    if "dns" in low or "nodename nor servname" in low or "getaddrinfo" in low or "no answer" in low:
        return "No se encontró el servidor. Revisa la dirección y tu conexión a internet."
    if ("refused" in low or "denegó" in low or "10061" in low or "errno 111" in low
            or "unreachable" in low or "no route" in low or "10065" in low):
        return ("No responde el servidor de la base de datos (¿está encendido el NAS o el servidor, "
                "y el puerto es correcto?). Revisa también que estés en la misma red.")
    if "timed out" in low or "serverselectiontimeout" in low or "no replica set members" in low:
        return ("No responde el servidor de la base de datos. Revisa tu internet y, si es MongoDB Atlas, "
                "que en Network Access esté permitida la IP de este equipo.")
    return "No se pudo conectar: " + s[:300]


@api_router.post("/settings/database/connect")
async def switch_database(req: DBConnectRequest):
    global db, client, _using_embedded
    url = req.url.strip()

    # Switch to embedded mode
    if url.lower() in ('embedded', '', 'local'):
        CUSTOM_DB_FILE.unlink(missing_ok=True)
        if _using_embedded:
            # ya estaba en local: NO crear una base vacia (se perderian los datos)
            return {"success": True, "message": "Ya estás usando la base local. Tus datos se guardan en este equipo."}
        await _use_embedded_db()            # vuelve a la local con lo que ya tenia guardado
        return {"success": True, "message": "Modo embebido activado. Los datos se guardan localmente."}

    if not url.lower().startswith(("mongodb://", "mongodb+srv://")):
        raise HTTPException(status_code=400, detail="La dirección debe empezar por mongodb:// o mongodb+srv://")
    # Switch to MongoDB URL
    try:
        new_client = await _new_motor_client_async(url, 8000)
        await _mongo_ping(new_client)
    except Exception as e:
        raise HTTPException(status_code=400, detail=_mongo_error_text(e))
    if _using_embedded:
        await _save_embedded_data()         # deja la base local guardada antes de cambiar
    db = new_client[DB_NAME]
    client = new_client
    CUSTOM_DB_FILE.write_text(url)
    _using_embedded = False
    return {"success": True, "message": "Base de datos conectada correctamente"}


@api_router.get("/settings/database/factory-presets")
async def get_factory_presets():
    """Conexiones MongoDB de fábrica embebidas en la app de escritorio."""
    return {"presets": FACTORY_SAVED_CONNECTIONS}


@api_router.post("/settings/database/reset")
async def reset_database():
    global db, client, _using_embedded
    if CUSTOM_DB_FILE.exists():
        CUSTOM_DB_FILE.unlink()
    # Fall back to default MONGO_URL from .env
    default_url = MONGO_URL.strip()
    if default_url.lower() in ('embedded', '', 'local'):
        if not _using_embedded:             # si ya era local, se queda con sus datos
            await _use_embedded_db()
    else:
        if _using_embedded:
            await _save_embedded_data()
        new_client = await _new_motor_client_async(default_url)
        db = new_client[DB_NAME]
        client = new_client
        _using_embedded = False
    return {"success": True, "message": "Restaurado a la base de datos predeterminada."}


@api_router.delete("/data/clear-all")
async def clear_all_data_endpoint():
    try:
        await _create_backup(label="auto_pre_delete")
    except Exception:
        pass
    res_result = await db.reservations.delete_many({})
    soc_result = await db.socios.delete_many({})
    await db.app_settings.delete_many({})
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {
        "ok": True,
        "deleted_reservations": res_result.deleted_count,
        "deleted_socios": soc_result.deleted_count,
        "auto_backup_created": True,
    }


@api_router.post("/data/cleanup")
async def cleanup_data(action: str = "cancelled", months_old: int = 6):
    if action == "preview":
        cancelled_count = await db.reservations.count_documents({"status": "Cancelado"})
        cutoff = datetime.now(timezone.utc) - timedelta(days=months_old * 30)
        cutoff_str = cutoff.strftime("%Y-%m-%d")
        docs = await db.reservations.find({"status": "Completado"}).to_list(None)
        old_completed = sum(1 for d in docs if d.get("event_date", "") < cutoff_str)
        return {
            "ok": True,
            "cancelled_count": cancelled_count,
            "old_completed_count": old_completed,
            "months_threshold": months_old,
        }

    try:
        await _create_backup(label="auto_pre_cleanup")
    except Exception:
        pass

    if action == "cancelled":
        result = await db.reservations.delete_many({"status": "Cancelado"})
        if _using_embedded:
            asyncio.create_task(_save_embedded_data())
        return {"ok": True, "deleted": result.deleted_count, "message": f"{result.deleted_count} reservas canceladas eliminadas"}

    if action == "old_completed":
        cutoff = datetime.now(timezone.utc) - timedelta(days=months_old * 30)
        cutoff_str = cutoff.strftime("%Y-%m-%d")
        docs = await db.reservations.find({"status": "Completado"}).to_list(None)
        ids_to_delete = [d["_id"] for d in docs if d.get("event_date", "") < cutoff_str]
        if ids_to_delete:
            result = await db.reservations.delete_many({"_id": {"$in": ids_to_delete}})
            if _using_embedded:
                asyncio.create_task(_save_embedded_data())
            return {"ok": True, "deleted": result.deleted_count, "message": f"{result.deleted_count} reservas completadas antiguas eliminadas"}
        return {"ok": True, "deleted": 0, "message": "No hay reservas completadas antiguas para eliminar"}

    return {"ok": False, "message": "Acción no reconocida"}


# ─── Backup helper ─────────────────────────────────────────

async def _all_collections() -> list:
    try:
        names = await db.list_collection_names()
    except Exception:
        names = list(BACKUP_COLLECTIONS)
    return [n for n in names if not n.startswith("system.")] or list(BACKUP_COLLECTIONS)


def _backup_doc(doc: dict) -> dict:
    """Documento tal cual para el respaldo: el _id va aparte como texto y los demás campos
    (incluido un "id" propio, p. ej. el de las metas) no se tocan."""
    d = {k: v for k, v in doc.items() if k != '_id'}
    if '_id' in doc:
        d['_id'] = str(doc['_id'])
    return d


async def _backup_payload(label: str) -> dict:
    names = await _all_collections()
    data: dict = {"_meta": {"created_at": datetime.now(timezone.utc).isoformat(), "label": label,
                            "app": "Cinema Reservas", "version": _local_version, "collections": names}}
    for cname in names:
        docs = await db[cname].find({}).to_list(None)
        data[cname] = [_backup_doc(d) for d in docs]
    data["_meta"]["counts"] = {c: len(v) for c, v in data.items() if c != "_meta"}
    return data


# ─── Copia completa: lo que NO está en la base y se perdería al formatear el equipo ───
# Va en la clave "_extras" de la copia que se DESCARGA (Base de Datos > Descargar copia).
# Las copias automáticas de la carpeta backups\ no lo llevan: están en el mismo disco y
# repetir todas las imágenes en cada una lo llenaría.

def _extras_respaldo() -> dict:
    ex: dict = {"archivos": {}, "historial_db": None, "licencia": None, "equipo": {}}
    # 1) imágenes de comprobantes (uploads/comprobantes)
    carpeta = DATA_DIR / "uploads" / "comprobantes"
    if carpeta.is_dir():
        for f in sorted(carpeta.iterdir()):
            if f.is_file() and not f.name.endswith(".tmp"):
                try:
                    ex["archivos"][f.name] = base64.b64encode(f.read_bytes()).decode("ascii")
                except OSError as e:
                    logger.error(f"Copia: no se pudo leer {f.name}: {e}")
    # 2) historial.db del programa Comprobantes (copia consistente aunque esté abierto)
    if sync_comprobantes is not None:
        try:
            ruta = sync_comprobantes.ruta_historial()
            if ruta.is_file():
                import sqlite3
                import tempfile
                with tempfile.TemporaryDirectory() as t:
                    dst = Path(t) / "historial.db"
                    a, b = sqlite3.connect(str(ruta), timeout=10), sqlite3.connect(str(dst))
                    try:
                        a.backup(b)
                    finally:
                        a.close()
                        b.close()
                    ex["historial_db"] = base64.b64encode(dst.read_bytes()).decode("ascii")
                ex["equipo"]["ruta_historial"] = str(ruta)
        except Exception as e:
            logger.error(f"Copia: no se pudo incluir historial.db de Comprobantes: {e}")
    # 3) clave de licencia (para volver a activarla tras formatear; la maestra no se guarda)
    try:
        import license_core as _lc
        d = _lc._load()
        if d and d.get("key") and not d.get("master"):
            ex["licencia"] = {"clave": d["key"], "email": d.get("email", "")}
    except Exception:
        pass
    # 4) conexión a la base elegida a mano (NAS / nube), solo como constancia
    try:
        if CUSTOM_DB_FILE.exists():
            ex["equipo"]["conexion_base"] = CUSTOM_DB_FILE.read_text().strip()
    except OSError:
        pass
    return ex


def _restaurar_extras(ex) -> dict:
    """Devuelve a su sitio lo que falte. Nunca pisa ni borra lo que ya existe en este equipo."""
    hechos = {"imagenes": 0, "historial": False}
    if not isinstance(ex, dict) or sync_comprobantes is None:
        return hechos
    archivos = ex.get("archivos")
    for nombre, b64 in (archivos.items() if isinstance(archivos, dict) else []):
        p = sync_comprobantes.archivo_recibo(nombre)      # valida el nombre (sin rutas)
        if p is None or p.exists():
            continue
        try:
            datos = base64.b64decode(b64)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_bytes(datos)
            tmp.replace(p)
            hechos["imagenes"] += 1
        except Exception as e:
            logger.error(f"Restaurar: no se pudo escribir {nombre}: {e}")
    if ex.get("historial_db"):
        try:
            ruta = sync_comprobantes.ruta_historial()
            if not ruta.exists():
                datos = base64.b64decode(ex["historial_db"])
                if datos.startswith(b"SQLite format 3"):
                    ruta.parent.mkdir(parents=True, exist_ok=True)
                    ruta.write_bytes(datos)
                    hechos["historial"] = True
        except Exception as e:
            logger.error(f"Restaurar: no se pudo devolver historial.db: {e}")
    return hechos


async def _create_backup(label: str = "manual") -> dict:
    backup_data = await _backup_payload(label)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"backup_{label}_{ts}.json"
    filepath = BACKUP_DIR / filename
    # en otro hilo: la copia diaria (a los 20 s de abrir) ya no congela el servidor
    await asyncio.to_thread(lambda: filepath.write_text(
        json.dumps(backup_data, ensure_ascii=False, indent=1, default=str), encoding="utf-8"))
    # Keep only last 15 backups
    existing = sorted(BACKUP_DIR.glob("backup_*.json"), key=lambda f: f.stat().st_mtime)
    for old in existing[:-15]:
        old.unlink(missing_ok=True)
    total_docs = sum(len(v) for k, v in backup_data.items() if k != "_meta")
    return {"filename": filename, "docs": total_docs}


async def _daily_auto_backup():
    """Una copia automática al día (la primera vez que se abre la app ese día), si hay datos."""
    try:
        await asyncio.sleep(20)                      # no estorbar el arranque
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        if any(BACKUP_DIR.glob(f"backup_auto_{today}_*.json")):
            return
        n = await db.reservations.count_documents({}) + await db.socios.count_documents({})
        if n == 0:
            return
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        r = await _create_backup("auto")
        logger.warning(f"Copia automática diaria: {r['filename']} ({r['docs']} registros)")
    except Exception as e:
        logger.error(f"Copia automática diaria falló: {e}")


# ─── Backup endpoints ──────────────────────────────────────

@api_router.get("/backup/download")
async def download_full_backup():
    backup_data = await _backup_payload("descarga")
    extras = await asyncio.to_thread(_extras_respaldo)
    backup_data["_extras"] = extras
    backup_data["_meta"]["extras"] = {"imagenes": len(extras["archivos"]),
                                      "historial_comprobantes": bool(extras["historial_db"]),
                                      "licencia": bool(extras["licencia"])}
    ts = datetime.now().strftime("%Y-%m-%d_%H%M")
    filename = f"CinemaReservas_copia_{ts}.json"
    content = json.dumps(backup_data, ensure_ascii=False, indent=1, default=str)
    return Response(
        content=content.encode("utf-8"),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api_router.post("/backup/create")
async def create_server_backup():
    try:
        result = await _create_backup(label="manual")
        return {"success": True, **result, "message": f"Respaldo creado: {result['docs']} documentos"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al crear respaldo: {e}")


@api_router.get("/backup/history")
async def list_backups():
    files = sorted(BACKUP_DIR.glob("backup_*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    result = []
    for f in files:
        stat = f.stat()
        size_kb = stat.st_size / 1024
        size_str = f"{size_kb:.0f} KB" if size_kb < 1024 else f"{size_kb / 1024:.1f} MB"
        label = "auto" if "auto_" in f.name else "manual"
        kind = ("antes_restaurar" if "pre_restore" in f.name else "antes_borrar" if "pre_delete" in f.name
                else "automatica" if "auto_" in f.name else "manual")
        counts = {}
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            counts = (data.get("_meta") or {}).get("counts") or {
                c: len(v) for c, v in data.items() if c != "_meta" and isinstance(v, list)}
        except Exception:
            kind = "danada"
        result.append({
            "filename": f.name,
            "size": size_str,
            "label": label,
            "kind": kind,
            "reservations": counts.get("reservations", 0),
            "socios": counts.get("socios", 0),
            "metas": counts.get("metas", 0),
            "created_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        })
    return result


@api_router.get("/backup/{filename}/download")
async def download_backup_file(filename: str):
    if not filename.endswith(".json") or "/" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Nombre de archivo inválido")
    filepath = BACKUP_DIR / filename
    if not filepath.exists():
        raise HTTPException(status_code=404, detail="Respaldo no encontrado")
    return Response(
        content=filepath.read_bytes(),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@api_router.delete("/backup/{filename}")
async def delete_backup_file(filename: str):
    if not filename.endswith(".json") or "/" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Nombre de archivo inválido")
    filepath = BACKUP_DIR / filename
    if not filepath.exists():
        raise HTTPException(status_code=404, detail="Respaldo no encontrado")
    filepath.unlink()
    return {"success": True, "message": "Respaldo eliminado"}


async def _restore_from_data(backup_data) -> dict:
    if not isinstance(backup_data, dict) or not any(
            isinstance(v, list) for k, v in backup_data.items() if k != "_meta"):
        raise HTTPException(status_code=400, detail="Ese archivo no es una copia de seguridad de Cinema Reservas.")
    # antes de tocar nada: copia de lo que hay ahora (para poder deshacer)
    try:
        await _create_backup(label="auto_pre_restore")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo guardar una copia previa; no se restauró nada: {e}")
    # preparar TODO primero; si algo está mal no se borra nada
    prepared: dict = {}
    for cname, docs in backup_data.items():
        if cname == "_meta" or not isinstance(docs, list) or cname.startswith("system."):
            continue
        clean_docs = []
        for d in docs:
            if not isinstance(d, dict):
                continue
            d = dict(d)
            raw_id = d.pop("_id", None)
            if isinstance(raw_id, dict):                      # {"$oid": "..."}
                raw_id = raw_id.get("$oid")
            if raw_id is None and isinstance(d.get("id"), str) and ObjectId.is_valid(d["id"]):
                raw_id = d.pop("id")                          # formato antiguo: el _id venía como "id"
            # conservar el mismo ID: las reservas guardan el ID de sus socios asignados
            if isinstance(raw_id, str) and ObjectId.is_valid(raw_id):
                d["_id"] = ObjectId(raw_id)
            clean_docs.append(d)
        prepared[cname] = clean_docs
    restored: dict = {}
    for cname, clean_docs in prepared.items():
        await db[cname].delete_many({})
        if clean_docs:
            await db[cname].insert_many(clean_docs)
        restored[cname] = len(clean_docs)
    if _using_embedded:
        await _save_embedded_data()
    extras = await asyncio.to_thread(_restaurar_extras, backup_data.get("_extras"))
    total = sum(restored.values())
    msg = f"Copia restaurada: {restored.get('reservations', 0)} reservas y {restored.get('socios', 0)} socios."
    if extras["imagenes"]:
        msg += f" Se devolvieron {extras['imagenes']} imágenes de comprobantes."
    if extras["historial"]:
        msg += " Se restauró el historial del programa Comprobantes."
    return {"success": True, "restored": restored, "total": total, "extras": extras,
            "reservations": restored.get("reservations", 0), "socios": restored.get("socios", 0),
            "message": msg}


_COL_NAMES_ES = {"reservations": "Reservas", "socios": "Socios", "metas": "Metas", "app_settings": "Ajustes",
                 "saved_themes": "Temas", "reminder_log": "Avisos enviados", "reminder_sched": "Avisos programados"}


async def _preview_from_data(backup_data, size_bytes: int = 0) -> dict:
    if not isinstance(backup_data, dict) or not any(
            isinstance(v, list) for k, v in backup_data.items() if k != "_meta"):
        raise HTTPException(status_code=400, detail="Ese archivo no es una copia de seguridad de Cinema Reservas.")
    diff = []
    for cname, docs in backup_data.items():
        if cname == "_meta" or not isinstance(docs, list):
            continue
        cur = await db[cname].count_documents({})
        diff.append({"collection": _COL_NAMES_ES.get(cname, cname), "key": cname,
                     "current_count": cur, "backup_count": len(docs), "delta": len(docs) - cur})
    order = list(_COL_NAMES_ES)
    diff.sort(key=lambda d: order.index(d["key"]) if d["key"] in order else 99)
    kb = size_bytes / 1024
    meta = backup_data.get("_meta") or {}
    return {"size": (f"{kb:.0f} KB" if kb < 1024 else f"{kb/1024:.1f} MB") if size_bytes else "",
            "created_at": meta.get("created_at", ""),
            "total_current_docs": sum(d["current_count"] for d in diff),
            "total_backup_docs": sum(d["backup_count"] for d in diff),
            "collections_count": len(diff), "diff": diff,
            "reservations": next((d["backup_count"] for d in diff if d["key"] == "reservations"), 0),
            "socios": next((d["backup_count"] for d in diff if d["key"] == "socios"), 0)}


@api_router.post("/backup/preview")
async def preview_backup(file: UploadFile = File(...)):
    """Qué traería una copia (para confirmar antes de restaurar). No cambia nada."""
    raw = await file.read()
    try:
        backup_data = json.loads(raw)
    except Exception:
        raise HTTPException(status_code=400, detail="El archivo está dañado o no es una copia de seguridad.")
    return await _preview_from_data(backup_data, len(raw))


@api_router.post("/backup/restore")
async def restore_backup(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".json"):
        raise HTTPException(status_code=400, detail="Elige un archivo de copia de seguridad (.json).")
    try:
        backup_data = json.loads(await file.read())
    except Exception:
        raise HTTPException(status_code=400, detail="El archivo está dañado o no es una copia de seguridad.")
    return await _restore_from_data(backup_data)


@api_router.post("/backup/{filename}/restore")
async def restore_backup_file(filename: str):
    """Restaura una de las copias guardadas en este equipo (carpeta de datos > backups)."""
    if not filename.endswith(".json") or "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Nombre de archivo inválido")
    filepath = BACKUP_DIR / filename
    if not filepath.exists():
        raise HTTPException(status_code=404, detail="Esa copia ya no existe")
    try:
        backup_data = json.loads(filepath.read_text(encoding="utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Esa copia está dañada.")
    return await _restore_from_data(backup_data)


@api_router.get("/settings/database/stats-detailed")
async def db_stats_detailed():
    """Contadores por colección para preview de 'subir a la nube'."""
    try:
        names = await _all_collections()
        counts = {}
        for n in names:
            try:
                counts[n] = await db[n].estimated_document_count()
            except Exception:
                counts[n] = 0
        reservations = int(counts.get("reservations", 0))
        socios = int(counts.get("socios", 0))
        settings = int(counts.get("app_settings", 0)) + int(counts.get("appearance_settings", 0))
        themes = int(counts.get("saved_themes", 0))
        total = sum(int(v) for v in counts.values())
        try:
            current_url = CUSTOM_DB_FILE.read_text().strip() if CUSTOM_DB_FILE.exists() else os.environ.get('MONGO_URL', '')
        except Exception:
            current_url = ""
        is_atlas = "mongodb+srv" in (current_url or "") or ".mongodb.net" in (current_url or "")
        size_str = "—"
        try:
            st = await db.command("dbStats")
            data_size = int(st.get("dataSize", 0))
            if data_size < 1024:
                size_str = f"{data_size} B"
            elif data_size < 1024 * 1024:
                size_str = f"{data_size/1024:.1f} KB"
            else:
                size_str = f"{data_size/(1024*1024):.2f} MB"
        except Exception:
            pass
        return {
            "reservations": reservations,
            "socios": socios,
            "settings": max(settings, 1),
            "themes": themes,
            "total": total,
            "size": size_str,
            "is_cloud": is_atlas,
            "collections": counts,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al obtener detalle: {e}")


@api_router.post("/settings/database/optimize")
async def optimize_database():
    """Compacta y reordena: asegura índices e intenta compactar (se omite en embebido/Atlas)."""
    result = {"indexed": [], "compacted": [], "skipped": []}
    if _using_embedded:
        try:
            await _save_embedded_data()
        except Exception:
            pass
        return {"success": True, "message": "Base local reordenada y guardada.", **result}
    try:
        try:
            await db.reservations.create_index("event_date")
            await db.reservations.create_index("status")
            await db.reservations.create_index("created_at")
            result["indexed"].append("reservations")
        except Exception as e:
            result["skipped"].append(f"idx reservations: {str(e)[:60]}")
        try:
            await db.socios.create_index("name")
            result["indexed"].append("socios")
        except Exception as e:
            result["skipped"].append(f"idx socios: {str(e)[:60]}")
        for cname in await _all_collections():
            try:
                await db.command({"compact": cname})
                result["compacted"].append(cname)
            except Exception:
                result["skipped"].append(f"compact {cname} (no permitido aquí)")
        return {"success": True, "message": f"Optimización lista. Índices: {len(result['indexed'])}", **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al optimizar: {e}")


# ─── Import / Export adicionales ──────────────────────────

@api_router.post("/import/reservations")
async def import_reservations_csv(file: UploadFile = File(...)):
    content = await file.read()
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text))
    FIELD_MAP = {
        "client_name":  ["client_name", "nombre", "cliente", "name"],
        "client_phone": ["client_phone", "telefono", "teléfono", "phone"],
        "client_email": ["client_email", "email", "correo"],
        "event_type":   ["event_type", "tipo_evento", "tipo", "type"],
        "event_date":   ["event_date", "fecha", "date", "fecha_evento"],
        "event_time":   ["event_time", "hora", "time"],
        "venue":        ["venue", "lugar", "location", "ubicacion"],
        "guests_count": ["guests_count", "invitados", "guests"],
        "total_amount": ["total_amount", "total", "monto_total"],
        "advance_paid": ["advance_paid", "anticipo", "advance", "pago_anticipado"],
        "status":       ["status", "estado"],
        "notes":        ["notes", "notas", "note"],
    }

    def find_col(headers, candidates):
        headers_lower = {h.lower().strip(): h for h in headers}
        for c in candidates:
            if c.lower() in headers_lower:
                return headers_lower[c.lower()]
        return None

    imported = 0
    errors = []
    now_str = datetime.now(timezone.utc).isoformat()

    for i, row in enumerate(reader, start=2):
        try:
            headers = list(row.keys())
            def get(field):
                col = find_col(headers, FIELD_MAP.get(field, [field]))
                return row.get(col, "").strip() if col else ""
            client_name = get("client_name")
            if not client_name:
                errors.append(f"Fila {i}: nombre vacío — omitida")
                continue

            def to_float(s):
                s = re.sub(r"[^\d.]", "", s)
                return float(s) if s else 0.0

            doc = {
                "client_name":   client_name,
                "client_phone":  get("client_phone") or None,
                "client_email":  get("client_email") or None,
                "event_type":    get("event_type") or "Otro",
                "event_date":    get("event_date") or "",
                "event_time":    get("event_time") or None,
                "venue":         get("venue") or None,
                "guests_count":  int(get("guests_count")) if get("guests_count").isdigit() else None,
                "total_amount":  to_float(get("total_amount") or "0"),
                "advance_paid":  to_float(get("advance_paid") or "0"),
                "status":        get("status") or "Pendiente",
                "notes":         get("notes") or None,
                "receipts":      [],
                "locations":     [],
                "assigned_partners": [],
                "created_at":    now_str,
                "imported_from_csv": True,
            }
            await db.reservations.insert_one(doc)
            imported += 1
        except Exception as e:
            errors.append(f"Fila {i}: {str(e)}")

    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {
        "ok": True,
        "imported": imported,
        "errors": errors[:10],
        "message": f"{imported} reservas importadas correctamente" + (f" ({len(errors)} errores)" if errors else ""),
    }


@api_router.get("/export/reservations/xlsx")
async def export_reservations_xlsx():
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter
        import io as _io

        docs = await db.reservations.find({}, {"receipt_images": 0, "assigned_partners": 0}).to_list(None)
        data = [doc_to_dict(d) for d in docs]

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Reservas"
        headers = ["Nombre", "Teléfono", "Email", "Tipo Evento", "Fecha", "Hora",
                   "Lugar", "Invitados", "Total", "Anticipo", "Saldo", "Estado", "Notas", "Creado"]
        keys = ["client_name", "client_phone", "client_email", "event_type", "event_date",
                "event_time", "venue", "guests_count", "total_amount", "advance_paid",
                None, "status", "notes", "created_at"]
        header_fill = PatternFill("solid", fgColor="4F46E5")
        header_font = Font(color="FFFFFF", bold=True, size=11)
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")
        alt_fill = PatternFill("solid", fgColor="F8F7FF")
        for row_idx, doc in enumerate(data, start=2):
            fill = alt_fill if row_idx % 2 == 0 else None
            for col_idx, key in enumerate(keys, start=1):
                if key is None:
                    value = (doc.get("total_amount") or 0) - (doc.get("advance_paid") or 0)
                else:
                    value = doc.get(key, "")
                cell = ws.cell(row=row_idx, column=col_idx, value=value)
                if fill:
                    cell.fill = fill
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=8)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(max_len + 4, 40)
        buf = _io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="reservaciones_{ts}.xlsx"'},
        )
    except ImportError:
        return JSONResponse({"error": "openpyxl no instalado. Ejecuta: pip install openpyxl"}, status_code=500)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@api_router.post("/reminders/send")
async def trigger_reminders_manual():
    """Botón "Probar todos los canales": manda YA el aviso del próximo evento por cada canal
    activo (pop-up del equipo, Telegram, celular con ntfy, correo) y dice cómo fue en cada uno."""
    settings = await db.app_settings.find_one({}, {"_id": 0}) or {}
    msg = await _next_event_message(settings) or ("Prueba de recordatorio ✓",
                                                   ["Así te avisará Cinema Reservas de tus eventos."])
    results = {}
    if notificador.supported() and settings.get("desktop_notifications") is not False:
        r = await asyncio.to_thread(notificador.notify, msg[0], msg[1], "prueba-canales")
        results["Este equipo"] = "ok" if r["ok"] else r["error"]
    remote = _remote_channels(settings)
    if remote:
        rr = await _send_remote(settings, remote, msg[0], msg[1])
        for k, v in rr.items():
            results[_CHANNEL_NAMES[k].capitalize()] = v
    if not results:
        return {"success": False, "events_found": 0, "sent": 0, "results": {},
                "message": "No hay ningún canal activo. Activa al menos uno."}
    ok = [k for k, v in results.items() if v == "ok"]
    bad = [f"{k} ({v})" for k, v in results.items() if v != "ok"]
    return {"success": bool(ok), "events_found": 1, "sent": len(ok), "results": results,
            "message": ("Enviado a: " + ", ".join(ok) if ok else "No se pudo enviar")
                       + (". Falló: " + "; ".join(bad) if bad else "")}





# ── Auto-update detection (via shared MongoDB + GitHub) ───────────────────────

_gh_version_cache: dict = {"ts": 0.0, "version": "", "source": "", "notes": ""}


def _version_tuple(v: str):
    """Convierte '1.2.3' o '100' a tupla para comparar semánticamente.
    Si no puede parsear, cae a comparación por string."""
    v = (v or "").strip().lstrip("v")
    parts = []
    for p in v.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(-1)
    return tuple(parts) if parts else (0,)


def _is_newer(remote: str, local: str) -> bool:
    """True si remote > local (numéricamente si es posible)."""
    if not remote or remote == local:
        return False
    try:
        return _version_tuple(remote) > _version_tuple(local)
    except Exception:
        return remote != local


async def _fetch_github_version() -> dict:
    """Lee version.txt del repositorio GitHub configurado (raw). Cachea 3 min.
    Devuelve: {version, source, notes}. Si falla, version == ""."""
    import time as _t, urllib.request, urllib.error, json as _json

    # Cache de 3 minutos
    if _t.time() - _gh_version_cache["ts"] < 180 and _gh_version_cache["version"]:
        return {
            "version": _gh_version_cache["version"],
            "source": _gh_version_cache["source"],
            "notes": _gh_version_cache["notes"],
        }

    result = {"version": "", "source": "github", "notes": ""}
    if _is_managed_install():                 # instalador con licencia: releases publicas
        rel = await _find_managed_release()
        return {"version": rel.get("version", ""), "source": "github_release", "notes": rel.get("page", "")}
    try:
        cfg = await _get_github_cfg()
        repo_url = cfg.get("repo_url") or DEFAULT_GITHUB_REPO
        branch = cfg.get("branch") or "main"
        token = (cfg.get("token") or "").strip()
        owner, repo = _parse_github_url(repo_url)
        if not owner or not repo:
            return result

        headers = {"User-Agent": "cinema-productions-desktop"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        def _read_url(url: str, timeout: int = 6) -> str:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="ignore")

        # 1) Intento principal: version.txt en la rama configurada
        raw_urls = [
            f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/version.txt",
            f"https://raw.githubusercontent.com/{owner}/{repo}/main/version.txt",
            f"https://raw.githubusercontent.com/{owner}/{repo}/master/version.txt",
        ]
        # Deduplicar preservando orden
        seen = set()
        raw_urls = [u for u in raw_urls if not (u in seen or seen.add(u))]

        remote_version = ""
        used_url = ""
        for u in raw_urls:
            try:
                content = await asyncio.to_thread(_read_url, u, 6)
                candidate = (content or "").strip().splitlines()[0].strip() if content else ""
                candidate = candidate.lstrip("v").strip()
                if candidate:
                    remote_version = candidate
                    used_url = u
                    break
            except Exception:
                continue

        # 2) Fallback: último tag de GitHub
        if not remote_version:
            try:
                api_headers = {**headers, "Accept": "application/vnd.github+json"}

                def _get_tags():
                    req = urllib.request.Request(
                        f"https://api.github.com/repos/{owner}/{repo}/tags?per_page=1",
                        headers=api_headers,
                    )
                    with urllib.request.urlopen(req, timeout=6) as resp:
                        return _json.loads(resp.read().decode("utf-8", errors="ignore"))

                tags = await asyncio.to_thread(_get_tags)
                if tags and isinstance(tags, list):
                    tag_name = (tags[0].get("name") or "").lstrip("v").strip()
                    if tag_name:
                        remote_version = tag_name
                        used_url = f"https://github.com/{owner}/{repo}/releases/tag/{tags[0].get('name')}"
                        result["source"] = "github_tag"
            except Exception:
                pass

        result["version"] = remote_version
        if used_url:
            result["notes"] = used_url

        _gh_version_cache["ts"] = _t.time()
        _gh_version_cache["version"] = remote_version
        _gh_version_cache["source"] = result["source"]
        _gh_version_cache["notes"] = result["notes"]
    except Exception as e:
        logger.warning(f"GitHub version fetch failed: {e}")
    return result


# ── Actualizaciones de la instalacion gestionada (instalador con licencia) ──────
# Las versiones nuevas se publican como Releases en un repo publico:
#   Windows -> CinemaReservas-X.Y.Z-Setup.exe
#   macOS   -> CinemaReservas-X.Y.Z-arm64.dmg / CinemaReservas-X.Y.Z-x86_64.dmg
# La app descarga el instalador de su sistema y lo abre (los datos se conservan).
MANAGED_UPDATE_REPO = (os.environ.get("CP_UPDATE_REPO")
                       or "https://github.com/alejandropiedrasanta1-ui/cinema-reservas")


def _is_managed_install() -> bool:
    return os.environ.get("CP_MANAGED_INSTALL") == "1"


def _managed_asset_ok(name: str) -> bool:
    import platform
    name = name or ""
    if not name.startswith("CinemaReservas-"):
        return False
    if sys.platform == "win32":
        return name.endswith("-Setup.exe")
    if sys.platform == "darwin":
        arch = "arm64" if (platform.machine() or "").lower() in ("arm64", "aarch64") else "x86_64"
        return name.endswith("-%s.dmg" % arch)
    return False


def _managed_ssl_ctx():
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_managed_release_cache = {"ts": 0.0, "data": {}, "list": [], "list_ts": 0.0}


async def _find_managed_release(fresh: bool = False) -> dict:
    """Release publicado (no borrador ni prerelease) con la version mas alta que
    tenga el instalador de este sistema: {version, name, url, size, page, sha256}.
    Se guarda 10 min (GitHub permite 60 consultas/hora por IP sin cuenta)."""
    import urllib.request
    if not fresh and _managed_release_cache["data"] and time.time() - _managed_release_cache["ts"] < 600:
        return dict(_managed_release_cache["data"])
    owner, repo = _parse_github_url(MANAGED_UPDATE_REPO)
    if not owner or not repo:
        return {}

    def _get():
        req = urllib.request.Request(
            f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=20",
            headers={"User-Agent": "cinema-reservas", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=12, context=_managed_ssl_ctx()) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    try:
        releases = await asyncio.to_thread(_get)
    except Exception as e:
        # p. ej. limite de 60 consultas/hora por IP de la API de GitHub: plan B sin API
        logger.warning(f"No se pudieron consultar las actualizaciones ({MANAGED_UPDATE_REPO}): {e}")
        releases = []
    if isinstance(releases, list) and releases:
        _managed_release_cache.update(list=releases, list_ts=time.time())
    best = {}
    for rel in releases if isinstance(releases, list) else []:
        if rel.get("draft") or rel.get("prerelease"):
            continue
        key = _semver_key(rel.get("tag_name") or "")
        if key == (-1,):
            continue
        for a in rel.get("assets") or []:
            if _managed_asset_ok(a.get("name")) and a.get("browser_download_url"):
                if not best or key > best["_key"]:
                    digest = a.get("digest") or ""
                    best = {"_key": key, "version": (rel.get("tag_name") or "").lstrip("v"),
                            "name": a["name"], "url": a["browser_download_url"],
                            "size": a.get("size", 0), "page": rel.get("html_url", ""),
                            "sha256": digest[7:].lower() if digest.startswith("sha256:") else ""}
                break
    if not best:
        best = await _find_managed_release_fallback(owner, repo)
    out = {k: v for k, v in best.items() if not k.startswith("_")}
    if out:
        _managed_release_cache.update(ts=time.time(), data=dict(out))
    return out


async def _find_managed_release_fallback(owner: str, repo: str) -> dict:
    """Sin API de GitHub: lee version.txt del repo (raw.githubusercontent, sin el limite de
    60 consultas/hora) y comprueba que el instalador de esta plataforma este publicado en
    https://github.com/<repo>/releases/download/v<version>/<archivo>."""
    import platform
    import urllib.request

    def _get():
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{owner}/{repo}/main/version.txt",
                                     headers={"User-Agent": "cinema-reservas"})
        with urllib.request.urlopen(req, timeout=12, context=_managed_ssl_ctx()) as r:
            v = (r.read().decode("utf-8", "ignore").strip().splitlines() or [""])[0].strip().lstrip("v")
        if not v:
            return {}
        if sys.platform == "win32":
            name = f"CinemaReservas-{v}-Setup.exe"
        elif sys.platform == "darwin":
            arch = "arm64" if (platform.machine() or "").lower() in ("arm64", "aarch64") else "x86_64"
            name = f"CinemaReservas-{v}-{arch}.dmg"
        else:
            return {}
        url = f"https://github.com/{owner}/{repo}/releases/download/v{v}/{name}"
        head = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "cinema-reservas"})
        with urllib.request.urlopen(head, timeout=15, context=_managed_ssl_ctx()) as r:   # 404 si no esta
            size = int(r.headers.get("Content-Length") or 0)
        return {"version": v, "name": name, "url": url, "size": size, "sha256": "",
                "page": f"https://github.com/{owner}/{repo}/releases/tag/v{v}"}

    try:
        return await asyncio.to_thread(_get)
    except Exception as e:
        logger.warning(f"Tampoco se pudo leer la version publicada: {e}")
        return {}


async def _check_managed_update():
    global _update_status
    rel = await _find_managed_release()
    v = rel.get("version", "")
    _update_status = {
        "checked": True, "has_update": bool(v) and _is_newer(v, _local_version),
        "remote_version": v, "local_version": _local_version, "github_version": v,
        "source": "github_release", "filename": rel.get("name", ""), "notes": rel.get("page", ""),
        "file_size": rel.get("size", 0), "download_url": rel.get("url", ""), "asset_pending": False,
    }


UPDATE_ANNOUNCE_EVERY_S = 6 * 3600


async def _announce_update_once() -> dict:
    """Si hay una version nueva publicada y aun no se aviso de ESA version: notificacion del
    sistema + correo / Telegram / celular (los canales que el cliente configuro en Recordatorios).
    Devuelve lo que hizo (para pruebas)."""
    if not _is_managed_install():
        return {"skipped": "no es una instalacion gestionada"}
    await _check_managed_update()
    st = _update_status
    v = st.get("remote_version", "")
    if not (st.get("has_update") and v):
        return {"has_update": False}
    settings = await db.app_settings.find_one({}, {"_id": 0}) or {}
    if settings.get("update_notified_version") == v:
        return {"has_update": True, "already_notified": v}
    title = "Nueva versión %s de Cinema Reservas" % v
    lines = ["Ya está disponible la versión %s (tienes la %s)." % (v, _local_version),
             "Para instalarla: abre Cinema Reservas → Ajustes → Actualizaciones → Instalar.",
             "Tus reservas, socios y respaldos se conservan."]
    out = {"has_update": True, "version": v}
    try:
        res = await asyncio.to_thread(notificador.notify, title, lines[:2], "actualizacion", False)
        out["sistema"] = "ok" if res.get("ok") else res.get("error", "error")
    except Exception as e:
        out["sistema"] = str(e)[:120]
    channels = _remote_channels(settings)
    if channels:
        out.update(await _send_remote(settings, channels, title, lines,
                                      subject="Nueva versión de Cinema Reservas: %s" % v, icon="✨"))
    await db.app_settings.update_one({}, {"$set": {"update_notified_version": v}}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    logger.info("Aviso de actualizacion %s enviado: %s" % (v, out))
    return out


async def _update_announce_loop():
    """Revisa cada 6 h si salio una version nueva y avisa una sola vez por version."""
    await asyncio.sleep(90)                   # no competir con el arranque
    while True:
        try:
            await _announce_update_once()
        except Exception as e:
            logger.warning(f"Aviso de actualizacion: {e}")
        await asyncio.sleep(UPDATE_ANNOUNCE_EVERY_S)


async def _apply_managed_update(force: bool = False, dry_run: bool = False) -> dict:
    """Descarga el instalador nuevo y lo abre. Windows: el instalador cierra la app,
    reemplaza el programa y conserva reservas y respaldos. macOS: abre el .dmg."""
    import tempfile
    import urllib.request
    rel = await _find_managed_release(fresh=True)
    if not rel:
        raise HTTPException(status_code=404,
                            detail="No hay instaladores publicados todavía en " + MANAGED_UPDATE_REPO)
    new_v = rel["version"]
    if not force and not _is_newer(new_v, _local_version):
        return {"success": True, "restarted": False, "old_version": _local_version,
                "new_version": new_v, "message": "Ya tienes la última versión"}

    folder = Path(tempfile.gettempdir()) / "CinemaReservasUpdate"
    folder.mkdir(parents=True, exist_ok=True)
    dest, part = folder / rel["name"], folder / (rel["name"] + ".part")
    _reset_update_progress(rel["name"], rel.get("size", 0))

    def _download():
        nonlocal dest
        h = hashlib.sha256()
        req = urllib.request.Request(rel["url"], headers={"User-Agent": "cinema-reservas"})
        with urllib.request.urlopen(req, timeout=900, context=_managed_ssl_ctx()) as resp, open(part, "wb") as f:
            total = int(resp.headers.get("Content-Length") or rel.get("size") or 0)
            done = 0
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                _set_update_progress(downloaded=done, total=total, stage="downloading")
        if rel.get("sha256") and h.hexdigest() != rel["sha256"]:
            part.unlink(missing_ok=True)
            raise ValueError("la descarga llegó dañada (la huella SHA-256 no coincide); inténtalo de nuevo")
        try:
            os.replace(part, dest)
        except OSError:                  # un instalador anterior con ese nombre sigue abierto
            dest = folder / ("%s-%d%s" % (dest.stem, int(time.time()), dest.suffix))
            os.replace(part, dest)

    try:
        await asyncio.to_thread(_download)
        with open(dest, "rb") as fh:
            head = fh.read(2)
        if dest.stat().st_size < 5_000_000 or (sys.platform == "win32" and head != b"MZ"):
            raise ValueError("el archivo descargado no es un instalador válido")
    except Exception as e:
        _set_update_progress(stage="error", error=str(e))
        raise HTTPException(status_code=502, detail=f"No se pudo descargar la actualización: {e}")

    if dry_run:
        _set_update_progress(stage="done")
        return {"success": True, "restarted": False, "dry_run": True, "new_version": new_v,
                "path": str(dest), "message": "Descarga verificada (prueba, no se abrió)"}

    _set_update_progress(stage="installing")
    if sys.platform == "win32":
        # --auto: el instalador empieza solo, cierra la app, actualiza y la vuelve a abrir
        flags = 0x00000008 | 0x00000200            # DETACHED_PROCESS | NEW_PROCESS_GROUP
        try:
            subprocess.Popen([str(dest), "--auto"], cwd=str(folder), creationflags=flags | 0x01000000)
        except OSError:
            subprocess.Popen([str(dest), "--auto"], cwd=str(folder), creationflags=flags)
        msg = ("Instalando la versión %s… Cinema Reservas se cerrará y volverá a abrirse sola en "
               "menos de un minuto. Tus reservas y respaldos se conservan." % new_v)
        restarted = True
    else:
        bundle = _mac_app_bundle()
        if bundle and os.access(str(bundle.parent), os.W_OK):
            _mac_auto_install(dest, bundle)
            msg = ("Instalando la versión %s… Cinema Reservas se cerrará y volverá a abrirse sola. "
                   "Tus datos se conservan." % new_v)
            restarted = True
        else:   # carpeta sin permiso de escritura: el cliente la arrastra a mano
            subprocess.Popen(["open", str(dest)])
            msg = ("Se abrió la versión %s. Cierra Cinema Reservas y arrastra la app nueva a "
                   "Aplicaciones (reemplazar). Tus datos se conservan." % new_v)
            restarted = False
    _set_update_progress(stage="done")
    return {"success": True, "restarted": restarted, "old_version": _local_version,
            "new_version": new_v, "message": msg}


def _mac_app_bundle():
    """Ruta de «Cinema Reservas.app» que esta corriendo (None si no es la app de Mac)."""
    try:
        exe = Path(sys.executable).resolve()          # …/X.app/Contents/MacOS/CinemaReservas
        app = exe.parents[2]
        return app if app.suffix == ".app" else None
    except Exception:
        return None


def _mac_auto_install(dmg: Path, bundle: Path) -> None:
    """Instala el .dmg nuevo encima de la app actual y la vuelve a abrir. Lo hace un script
    aparte (sigue vivo cuando esta app se cierra): monta el .dmg, cierra la app, copia la
    nueva a un lado, cambia una por otra (si algo falla queda la vieja) y la abre."""
    import shlex
    import tempfile
    q = shlex.quote
    exe_path = str(bundle / "Contents" / "MacOS" / "CinemaReservas")
    script = f"""#!/bin/bash
sleep 2
MNT=$(mktemp -d /tmp/cr_upd.XXXXXX)
hdiutil attach -nobrowse -noautoopen -mountpoint "$MNT" {q(str(dmg))} >/dev/null || exit 1
NEW=$(ls -d "$MNT"/*.app | head -1)
[ -d "$NEW" ] || {{ hdiutil detach "$MNT" -quiet; exit 1; }}
TMP={q(str(bundle) + '.nuevo')}
rm -rf "$TMP"
ditto "$NEW" "$TMP" || {{ hdiutil detach "$MNT" -quiet; exit 1; }}
hdiutil detach "$MNT" -quiet
pkill -f {q(exe_path)}
sleep 1
pkill -9 -f {q(exe_path)} 2>/dev/null
rm -rf {q(str(bundle))} && mv "$TMP" {q(str(bundle))}
xattr -dr com.apple.quarantine {q(str(bundle))} 2>/dev/null
open {q(str(bundle))}
"""
    fd, path = tempfile.mkstemp(prefix="cr_actualizar_", suffix=".sh")
    with os.fdopen(fd, "w") as f:
        f.write(script)
    os.chmod(path, 0o755)
    subprocess.Popen(["/bin/bash", path], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def _check_for_updates():
    """
    Verifica si hay una versión nueva. Combina TRES fuentes con reglas de
    coordinación para evitar anunciar versiones sin binario descargable:

      1) GitHub Release que CONTIENE el asset de esta plataforma (fuente de
         verdad para binarios compilados — .exe / linux / macOS). Sólo se
         reporta has_update=True cuando el asset ya está publicado.
      2) version.txt en el repo (informativo — indica que hay un build en curso
         pero puede no estar aún disponible para esta plataforma).
      3) MongoDB compartida (app_updates), como respaldo con paquete descargable
         para builds no-binarios.

    Esta lógica arregla la carrera entre los 4 jobs de release (Windows / Linux
    x86 / Linux ARM / macOS) que publican al mismo tag en momentos distintos.
    """
    global _update_status
    if _is_managed_install():                 # instalador con licencia: repo publico de releases
        await _check_managed_update()
        return
    try:
        # 1) MongoDB (paquete de actualización, si existe)
        mongo_status = {"has_update": False, "remote_version": "", "filename": "",
                        "notes": "", "file_size": 0, "download_url": ""}
        try:
            latest = await db.app_updates.find_one({"is_latest": True}, sort=[("created_at", -1)])
            if latest:
                dl_url = f"{_update_server_url}/api/updates/download" if _update_server_url else ""
                mongo_status = {
                    "has_update": _is_newer(latest.get("version", ""), _local_version),
                    "remote_version": latest.get("version", ""),
                    "filename": latest.get("filename", ""),
                    "notes": latest.get("notes", ""),
                    "file_size": latest.get("file_size", 0),
                    "download_url": dl_url,
                }
        except Exception as e:
            logger.warning(f"Mongo update check failed: {e}")

        # 2) version.txt del repo (informativo)
        gh = await _fetch_github_version()
        gh_version = gh.get("version", "")

        # 3) GitHub Release con el asset de ESTA plataforma (fuente de verdad
        #    para binarios). Sólo si estamos ejecutando como binario congelado.
        release_status = {"has_update": False, "remote_version": "", "filename": "",
                          "notes": "", "file_size": 0, "download_url": ""}
        asset_pending = False  # version.txt anuncia una versión sin asset todavía
        if _is_frozen():
            try:
                asset_name = _current_asset_name()
                rel = await _find_release_asset(asset_name)
                rel_version = rel.get("version", "") if rel else ""
                if rel_version:
                    release_status = {
                        "has_update": _is_newer(rel_version, _local_version),
                        "remote_version": rel_version,
                        "filename": asset_name,
                        "notes": rel.get("url", ""),
                        "file_size": rel.get("size", 0),
                        "download_url": rel.get("url", ""),
                    }
                # ¿version.txt adelanta al release del asset? → build en curso
                if gh_version and rel_version and _is_newer(gh_version, rel_version):
                    asset_pending = True
                    logger.info(
                        f"Build pending for {asset_name}: version.txt={gh_version} "
                        f"pero release con asset está en v{rel_version}"
                    )
            except Exception as e:
                logger.warning(f"Release asset lookup failed: {e}")

        # Elegir la fuente ganadora
        candidates = []
        # En binarios congelados: SOLO el release con asset marca has_update=True.
        # version.txt se guarda como github_version informativo pero no genera banner.
        if _is_frozen():
            if release_status["remote_version"]:
                candidates.append(("github_release", release_status["remote_version"], release_status))
            # Mongo sigue siendo válido para paquetes no-binarios
            if mongo_status["remote_version"]:
                candidates.append(("mongo", mongo_status["remote_version"], mongo_status))
        else:
            # Modo fuente (dev): version.txt es la fuente principal, como antes
            if gh_version:
                candidates.append(("github", gh_version, {
                    "has_update": _is_newer(gh_version, _local_version),
                    "remote_version": gh_version,
                    "filename": "",
                    "notes": gh.get("notes", ""),
                    "file_size": 0,
                    "download_url": gh.get("notes", "") if gh.get("source") == "github_tag" else "",
                }))
            if mongo_status["remote_version"]:
                candidates.append(("mongo", mongo_status["remote_version"], mongo_status))

        if not candidates:
            _update_status = {"checked": True, "has_update": False,
                              "local_version": _local_version,
                              "github_version": gh_version, "remote_version": "",
                              "asset_pending": asset_pending}
            return

        # Ordenar por versión desc
        candidates.sort(key=lambda c: _version_tuple(c[1]), reverse=True)
        winner_source, winner_version, winner_payload = candidates[0]
        has_update = _is_newer(winner_version, _local_version)

        _update_status = {
            "checked": True,
            "has_update": has_update,
            "remote_version": winner_version,
            "local_version": _local_version,
            "github_version": gh_version,
            "source": winner_source,
            "filename": winner_payload.get("filename", ""),
            "notes": winner_payload.get("notes", ""),
            "file_size": winner_payload.get("file_size", 0),
            "download_url": winner_payload.get("download_url", ""),
            "asset_pending": asset_pending,
        }
        if has_update:
            logger.warning(
                f"Update available: {_local_version} → {winner_version} (source: {winner_source})"
            )
        elif asset_pending:
            logger.info(
                f"Build en curso: version.txt={gh_version} pero asset para esta "
                f"plataforma aún no publicado en release."
            )
    except Exception as e:
        logger.warning(f"Update check failed: {e}")
        _update_status = {"checked": True, "has_update": False,
                          "local_version": _local_version,
                          "github_version": "", "remote_version": "",
                          "asset_pending": False}


# ── APPEARANCE CLOUD SYNC ────────────────────────────────────────────────────

@api_router.get("/settings/appearance")
async def get_appearance_snapshot():
    doc = await db.app_settings.find_one({}, {"_id": 0, "appearance_snapshot": 1, "appearance_updated_at": 1})
    doc = doc or {}
    return {"snapshot": doc.get("appearance_snapshot"), "updated_at": doc.get("appearance_updated_at")}


@api_router.put("/settings/appearance")
async def save_appearance_snapshot(payload: dict = Body(...)):
    snapshot = payload.get("snapshot") or {}
    updated_at = datetime.now(timezone.utc).isoformat()
    await db.app_settings.update_one(
        {},
        # appearance_user_at: la eligió el usuario → nada automático la vuelve a cambiar
        {"$set": {"appearance_snapshot": snapshot, "appearance_updated_at": updated_at,
                  "appearance_user_at": updated_at}},
        upsert=True,
    )
    if _using_embedded:
        await _save_embedded_data()          # al momento: la app puede cerrarse enseguida
    return {"updated_at": updated_at}


# ── PAQUETES PROPIOS (Ajustes › Tipos de evento y paquetes) ──────────────────
# Lista que arma el usuario: nombre, precio, qué incluye y en qué tipos de evento aparece
# (vacío = en todos). Se guarda en app_settings, así viaja con la sincronización a la nube.
_DEFAULT_PACKAGES = [
    {"id": "basico", "name": "Básico", "price": 0, "includes": [], "event_types": []},
    {"id": "intermedio", "name": "Intermedio", "price": 0, "includes": [], "event_types": []},
    {"id": "completo", "name": "Completo", "price": 0, "includes": [], "event_types": []},
]


def _clean_packages(raw) -> list:
    out, seen = [], set()
    for i, p in enumerate(raw if isinstance(raw, list) else []):
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()[:60]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        try:
            price = round(max(0.0, float(p.get("price") or 0)), 2)
        except (TypeError, ValueError):
            price = 0
        includes = [str(x).strip()[:120] for x in (p.get("includes") or []) if str(x).strip()][:40]
        types = [str(x)[:60] for x in (p.get("event_types") or []) if str(x).strip()][:30]
        out.append({"id": str(p.get("id") or f"pk{i}")[:40], "name": name, "price": price,
                    "includes": includes, "event_types": types})
    return out[:60]


@api_router.get("/offer/packages")
async def get_offer_packages():
    doc = await db.app_settings.find_one({}, {"_id": 0, "custom_packages": 1}) or {}
    pk = doc.get("custom_packages")
    return {"packages": pk if isinstance(pk, list) else _DEFAULT_PACKAGES, "custom": isinstance(pk, list)}


@api_router.put("/offer/packages")
async def save_offer_packages(payload: dict = Body(...)):
    packages = _clean_packages(payload.get("packages"))
    await db.app_settings.update_one({}, {"$set": {"custom_packages": packages,
                                                   "updated_at": datetime.now(timezone.utc).isoformat()}},
                                     upsert=True)
    if _using_embedded:
        await _save_embedded_data()
        _sync_kick()
    return {"packages": packages, "custom": True}


# ── SAVED THEMES ─────────────────────────────────────────────────────────────

# ── SAVED THEMES: sincronización 3-vías Mongo ↔ JSON local ↔ GitHub ─────────

async def _get_github_cfg() -> dict:
    doc = await db.app_settings.find_one({}, {"github_config": 1}) or {}
    return doc.get("github_config") or {}


async def _themes_snapshot_payload_desktop() -> dict:
    docs = await db.saved_themes.find({}, sort=[("created_at", -1)]).to_list(500)
    settings_doc = await db.app_settings.find_one({}, {"default_theme_id": 1}) or {}
    default_id = str(settings_doc.get("default_theme_id") or "")
    return {
        "app": "Cinema Productions — Reserva de Eventos",
        "kind": "saved_themes_backup",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(docs),
        "themes": [
            {
                "id": str(d["_id"]),
                "name": d.get("name", ""),
                "snapshot": d.get("snapshot", {}),
                "created_at": d.get("created_at", ""),
                "updated_at": d.get("updated_at", ""),
                "is_default": (str(d["_id"]) == default_id) or bool(d.get("is_default", False)),
            }
            for d in docs
        ],
    }


def _themes_json_path() -> Path:
    return ROOT_DIR / "themes" / "saved_themes.json"


async def _write_themes_local_json_desktop(payload: Optional[dict] = None) -> dict:
    if payload is None:
        payload = await _themes_snapshot_payload_desktop()
    try:
        p = _themes_json_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception as e:
        logger.warning(f"[themes] no se pudo escribir JSON local: {e}")
    return payload


async def _pull_themes_from_github(cfg: dict) -> dict:
    """Descarga themes/saved_themes.json del repo y hace upsert por nombre."""
    import httpx
    repo_url = cfg.get("repo_url") or DEFAULT_GITHUB_REPO
    branch = cfg.get("branch") or DEFAULT_GITHUB_BRANCH
    token = (cfg.get("token") or "").strip()
    owner, repo = _parse_github_url(repo_url)
    if not owner or not repo:
        return {"ok": False, "reason": "bad_repo_url"}

    headers = {
        "Accept": "application/vnd.github.raw",
        "User-Agent": "cinema-productions-desktop",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    api_url = f"https://api.github.com/repos/{owner}/{repo}/contents/themes/saved_themes.json"

    try:
        async with httpx.AsyncClient(timeout=15) as h:
            r = await h.get(api_url, headers=headers, params={"ref": branch})
            if r.status_code == 404:
                return {"ok": True, "imported": 0, "reason": "no_remote_file"}
            if r.status_code != 200:
                return {"ok": False, "status": r.status_code, "error": r.text[:300]}
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else None
            if not data or "themes" not in data:
                # Retry sin Accept raw para obtener JSON envuelto
                headers2 = {**headers, "Accept": "application/vnd.github+json"}
                r2 = await h.get(api_url, headers=headers2, params={"ref": branch})
                if r2.status_code != 200:
                    return {"ok": False, "status": r2.status_code, "error": r2.text[:300]}
                b64 = (r2.json() or {}).get("content", "")
                try:
                    data = json.loads(base64.b64decode(b64).decode("utf-8"))
                except Exception as e:
                    return {"ok": False, "error": f"decode: {e}"}

        imported = 0
        updated = 0
        for t in (data.get("themes") or []):
            name = (t.get("name") or "").strip()
            if not name:
                continue
            snapshot = t.get("snapshot") or {}
            now_iso = datetime.now(timezone.utc).isoformat()
            existing = await db.saved_themes.find_one({"name": name})
            if existing:
                # actualiza solo si el snapshot difiere
                if existing.get("snapshot") != snapshot:
                    await db.saved_themes.update_one(
                        {"_id": existing["_id"]},
                        {"$set": {"snapshot": snapshot, "updated_at": t.get("updated_at") or now_iso}},
                    )
                    updated += 1
            else:
                await db.saved_themes.insert_one({
                    "name": name,
                    "snapshot": snapshot,
                    "created_at": t.get("created_at") or now_iso,
                    "updated_at": t.get("updated_at") or "",
                    "is_default": bool(t.get("is_default", False)),
                })
                imported += 1

        # Aplicar default remoto SOLO si cambio desde la ultima vez (antes se reaplicaba en cada
        # arranque: cambiaba appearance_updated_at, la pantalla se recargaba entera y se perdia
        # la apariencia elegida por el usuario).
        remote_default = next((t for t in (data.get("themes") or []) if t.get("is_default")), None)
        if remote_default:
            doc_local = await db.saved_themes.find_one({"name": remote_default.get("name")})
            if doc_local:
                clave = hashlib.sha1(json.dumps([doc_local.get("name", ""), doc_local.get("snapshot", {})],
                                                sort_keys=True, default=str).encode("utf-8")).hexdigest()
                actual = await db.app_settings.find_one(
                    {}, {"appearance_snapshot": 1, "appearance_user_at": 1, "themes_sync.default_aplicado": 1}) or {}
                ya = (actual.get("themes_sync") or {}).get("default_aplicado")
                if ya != clave:
                    cambios = {"default_theme_id": str(doc_local["_id"]),
                               "default_theme_name": doc_local.get("name", ""),
                               "themes_sync.default_aplicado": clave}
                    # primera vez con esta version: si ya hay apariencia, se respeta
                    # nunca encima de la apariencia que eligió el usuario
                    if not actual.get("appearance_user_at") and (ya is not None or not actual.get("appearance_snapshot")):
                        cambios["appearance_snapshot"] = doc_local.get("snapshot", {})
                        cambios["appearance_updated_at"] = datetime.now(timezone.utc).isoformat()
                    await db.app_settings.update_one({}, {"$set": cambios}, upsert=True)

        await db.app_settings.update_one(
            {},
            {"$set": {
                "themes_sync.last_pull_at": datetime.now(timezone.utc).isoformat(),
                "themes_sync.last_pull_count": imported + updated,
            }},
            upsert=True,
        )
        if _using_embedded:
            await _save_embedded_data()
        return {"ok": True, "imported": imported, "updated": updated}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}


async def _push_themes_to_github_desktop(payload: dict, cfg: dict) -> dict:
    import httpx
    token = (cfg.get("token") or "").strip()
    if not token:
        return {"skipped": True, "reason": "no_token"}
    repo_url = cfg.get("repo_url") or DEFAULT_GITHUB_REPO
    branch = cfg.get("branch") or DEFAULT_GITHUB_BRANCH
    owner, repo = _parse_github_url(repo_url)
    if not owner or not repo:
        return {"skipped": True, "reason": "bad_repo_url"}
    api_url = f"https://api.github.com/repos/{owner}/{repo}/contents/themes/saved_themes.json"
    content_b64 = base64.b64encode(
        json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    ).decode("ascii")
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "cinema-productions-desktop",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as h:
            sha = None
            try:
                r_get = await h.get(api_url, headers=headers, params={"ref": branch})
                if r_get.status_code == 200:
                    sha = r_get.json().get("sha")
            except Exception:
                pass
            body = {
                "message": f"chore(themes): sync {payload.get('count', 0)} theme(s) from desktop",
                "content": content_b64,
                "branch": branch,
            }
            if sha:
                body["sha"] = sha
            r = await h.put(api_url, headers=headers, json=body)
            if r.status_code in (200, 201):
                data = r.json()
                await db.app_settings.update_one(
                    {},
                    {"$set": {
                        "themes_sync.last_github_sha": (data.get("content") or {}).get("sha", ""),
                        "themes_sync.last_github_commit": (data.get("commit") or {}).get("sha", ""),
                        "themes_sync.last_github_at": datetime.now(timezone.utc).isoformat(),
                        "themes_sync.last_status": "ok",
                        "themes_sync.last_error": "",
                    }},
                    upsert=True,
                )
                return {"ok": True, "commit_sha": (data.get("commit") or {}).get("sha", "")}
            await db.app_settings.update_one(
                {},
                {"$set": {
                    "themes_sync.last_status": f"error_{r.status_code}",
                    "themes_sync.last_error": r.text[:300],
                    "themes_sync.last_github_at": datetime.now(timezone.utc).isoformat(),
                }},
                upsert=True,
            )
            return {"ok": False, "status": r.status_code, "error": r.text[:300]}
    except Exception as e:
        await db.app_settings.update_one(
            {},
            {"$set": {
                "themes_sync.last_status": "error_exception",
                "themes_sync.last_error": str(e)[:300],
                "themes_sync.last_github_at": datetime.now(timezone.utc).isoformat(),
            }},
            upsert=True,
        )
        return {"ok": False, "error": str(e)[:300]}


async def _sync_themes_all_channels_desktop(push_github: bool = True) -> dict:
    """Pull GitHub → Local Mongo upsert → JSON local → (Push si hay token)."""
    cfg = await _get_github_cfg()
    pull_res = await _pull_themes_from_github(cfg)
    payload = await _write_themes_local_json_desktop()
    push_res: dict = {"skipped": True, "reason": "disabled"}
    if push_github:
        push_res = await _push_themes_to_github_desktop(payload, cfg)
    if _using_embedded:
        await _save_embedded_data()
    return {
        "pull": pull_res,
        "local_ok": True,
        "local_path": str(_themes_json_path()),
        "count": payload.get("count", 0),
        "github": push_res,
    }


async def _pull_themes_from_github_safe():
    """Wrapper de startup: no lanza excepciones."""
    try:
        cfg = await _get_github_cfg()
        await _pull_themes_from_github(cfg)
        await _write_themes_local_json_desktop()
    except Exception as e:
        logger.warning(f"[themes] pull inicial falló: {e}")


@api_router.get("/themes")
async def list_saved_themes():
    docs = await db.saved_themes.find({}, sort=[("created_at", -1)]).to_list(200)
    settings_doc = await db.app_settings.find_one({}, {"default_theme_id": 1}) or {}
    default_id = str(settings_doc.get("default_theme_id") or "")
    return [
        {
            "id": str(d["_id"]),
            "name": d["name"],
            "snapshot": d.get("snapshot", {}),
            "created_at": d["created_at"],
            "updated_at": d.get("updated_at", ""),
            "is_default": (str(d["_id"]) == default_id) or bool(d.get("is_default", False)),
        }
        for d in docs
    ]


@api_router.post("/themes")
async def create_saved_theme(payload: dict = Body(...)):
    name = (payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="El nombre del tema es requerido")
    doc = {
        "name": name,
        "snapshot": payload.get("snapshot") or {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    result = await db.saved_themes.insert_one(doc)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    asyncio.create_task(_write_themes_local_json_desktop())
    return {"id": str(result.inserted_id), "name": name, "created_at": doc["created_at"]}


@api_router.delete("/themes/{theme_id}")
async def delete_saved_theme(theme_id: str):
    try:
        oid = ObjectId(theme_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    result = await db.saved_themes.delete_one({"_id": oid})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Tema no encontrado")
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"message": "Tema eliminado"}


@api_router.put("/themes/{theme_id}")
async def update_saved_theme(theme_id: str, payload: dict = Body(...)):
    try:
        oid = ObjectId(theme_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    update = {}
    if "snapshot" in payload:
        update["snapshot"] = payload.get("snapshot") or {}
    if payload.get("name"):
        update["name"] = str(payload["name"]).strip()
    if not update:
        raise HTTPException(status_code=400, detail="Sin cambios")
    update["updated_at"] = datetime.now(timezone.utc).isoformat()
    result = await db.saved_themes.update_one({"_id": oid}, {"$set": update})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Tema no encontrado")
    doc = await db.saved_themes.find_one({"_id": oid})
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {
        "id": str(doc["_id"]),
        "name": doc.get("name", ""),
        "snapshot": doc.get("snapshot", {}),
        "updated_at": doc.get("updated_at", ""),
    }


@api_router.post("/themes/{theme_id}/set-default")
async def set_default_theme(theme_id: str):
    try:
        oid = ObjectId(theme_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    doc = await db.saved_themes.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Tema no encontrado")
    await db.app_settings.update_one(
        {},
        {"$set": {
            "default_theme_id": str(oid),
            "default_theme_name": doc.get("name", ""),
            "appearance_snapshot": doc.get("snapshot", {}),
            "appearance_updated_at": datetime.now(timezone.utc).isoformat(),
        }},
        upsert=True,
    )
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"success": True, "default_theme_id": str(oid), "name": doc.get("name", "")}


@api_router.post("/themes/sync")
async def themes_sync_now():
    """Sincronización real de 3 vías desde el escritorio.

    1. PULL: baja themes/saved_themes.json del repo de GitHub (público o con
       token) y hace upsert por nombre en la BD local.
    2. LOCAL JSON: reescribe el mirror local ROOT_DIR/themes/saved_themes.json
       con el estado consolidado.
    3. PUSH: si hay token guardado en github_config.token, sube el JSON
       consolidado al repo (Contents API, upsert por SHA).
    """
    result = await _sync_themes_all_channels_desktop(push_github=True)
    return {"success": True, **result}


@api_router.get("/themes/sync/status")
async def themes_sync_status():
    doc = await db.app_settings.find_one(
        {},
        {"default_theme_id": 1, "default_theme_name": 1, "themes_sync": 1, "github_config": 1},
    ) or {}
    ts = doc.get("themes_sync") or {}
    gh_cfg = doc.get("github_config") or {}
    themes_json_path = ROOT_DIR / "themes" / "saved_themes.json"
    local_mtime = None
    if themes_json_path.exists():
        try:
            local_mtime = datetime.fromtimestamp(
                themes_json_path.stat().st_mtime, tz=timezone.utc
            ).isoformat()
        except Exception:
            pass
    return {
        "local_path": str(themes_json_path),
        "local_exists": themes_json_path.exists(),
        "local_mtime": local_mtime,
        "last_github_at": ts.get("last_github_at"),
        "last_github_sha": ts.get("last_github_sha"),
        "last_github_commit": ts.get("last_github_commit"),
        "last_pull_at": ts.get("last_pull_at"),
        "last_pull_count": ts.get("last_pull_count", 0),
        "last_status": ts.get("last_status") or "idle",
        "last_error": ts.get("last_error"),
        "github_configured": bool(gh_cfg.get("token")),
        "default_theme_id": str(doc.get("default_theme_id") or ""),
        "default_theme_name": doc.get("default_theme_name", ""),
    }


# ── APP SECURITY (password lock + page protection) ──────────────────────────

PBKDF2_ITERATIONS = 260000


def _hash_app_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def _verify_app_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, hash_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
        return secrets.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


@api_router.get("/security/status")
async def get_security_status():
    doc = await db.app_settings.find_one({}, {"_id": 0, "app_password_hash": 1, "app_password_hint": 1, "page_protection_enabled": 1, "security_config": 1}) or {}
    cfg = doc.get("security_config") or {}
    return {
        "password_enabled": bool(doc.get("app_password_hash")),
        "hint": doc.get("app_password_hint") or "",
        "protection_enabled": bool(doc.get("page_protection_enabled")),
        "auto_lock_enabled": bool(cfg.get("auto_lock_enabled", False)),
        "auto_lock_minutes": int(cfg.get("auto_lock_minutes", 5)),
        "max_attempts": int(cfg.get("max_attempts", 5)),
        "lockout_seconds": int(cfg.get("lockout_seconds", 60)),
        "protected_sections": cfg.get("protected_sections", []),
        "failed_attempts": int(cfg.get("failed_attempts", 0)),
        "locked_until": cfg.get("locked_until", ""),
    }


@api_router.post("/security/set-password")
async def set_app_password_endpoint(payload: dict = Body(...)):
    password = (payload.get("password") or "").strip()
    hint = (payload.get("hint") or "").strip()
    current = payload.get("current_password") or ""
    if len(password) < 4:
        raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 4 caracteres")
    doc = await db.app_settings.find_one({}, {"app_password_hash": 1}) or {}
    if doc.get("app_password_hash") and not _verify_app_password(current, doc["app_password_hash"]):
        raise HTTPException(status_code=401, detail="La contraseña actual es incorrecta")
    await db.app_settings.update_one(
        {},
        {"$set": {"app_password_hash": _hash_app_password(password), "app_password_hint": hint}},
        upsert=True,
    )
    msg = "Contraseña guardada"
    if len(password) < _REMOTE_MIN_PASSWORD:
        prev = await db.app_settings.find_one({}, {"remote_access_enabled": 1}) or {}
        if prev.get("remote_access_enabled"):
            await db.app_settings.update_one({}, {"$set": {"remote_access_enabled": False}})
            await asyncio.to_thread(_stop_tunnel)
            msg += (f". El acceso desde el celular se apagó: necesita una contraseña de al menos "
                    f"{_REMOTE_MIN_PASSWORD} caracteres")
    _remote_reset_sessions()
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"message": msg}


async def _attempts_guard() -> dict:
    """Límite de intentos fallidos (Ajustes > Seguridad). Si está bloqueado, 429 con la espera."""
    doc = await db.app_settings.find_one({}, {"security_config": 1}) or {}
    cfg = doc.get("security_config") or {}
    until = cfg.get("locked_until") or ""
    if until:
        try:
            left = (datetime.fromisoformat(until) - datetime.now(timezone.utc)).total_seconds()
        except Exception:
            left = 0
        if left > 0:
            raise HTTPException(status_code=429, detail=f"Demasiados intentos fallidos. Espera {int(left) + 1} segundos.")
    return cfg


async def _attempt_failed(cfg: dict, base_msg: str):
    max_att = int(cfg.get("max_attempts", 5) or 5)
    lock_s = int(cfg.get("lockout_seconds", 60) or 60)
    failed = int(cfg.get("failed_attempts", 0)) + 1
    upd = {"security_config.failed_attempts": failed}
    if failed >= max_att:
        upd = {"security_config.failed_attempts": 0,
               "security_config.locked_until": (datetime.now(timezone.utc) + timedelta(seconds=lock_s)).isoformat()}
    await db.app_settings.update_one({}, {"$set": upd}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    if failed >= max_att:
        raise HTTPException(status_code=429, detail=f"Demasiados intentos fallidos. Espera {lock_s} segundos.")
    left = max_att - failed
    raise HTTPException(status_code=401, detail=f"{base_msg}. Te queda{'n' if left != 1 else ''} {left} intento{'s' if left != 1 else ''}.")


async def _attempts_reset(cfg: dict):
    if cfg.get("failed_attempts") or cfg.get("locked_until"):
        await db.app_settings.update_one({}, {"$set": {"security_config.failed_attempts": 0,
                                                       "security_config.locked_until": ""}})
        if _using_embedded:
            asyncio.create_task(_save_embedded_data())


@api_router.post("/security/verify")
async def verify_app_password_endpoint(payload: dict = Body(...)):
    doc = await db.app_settings.find_one({}, {"app_password_hash": 1}) or {}
    if not doc.get("app_password_hash"):
        return {"valid": True}
    cfg = await _attempts_guard()
    if not _verify_app_password(payload.get("password") or "", doc["app_password_hash"]):
        await _attempt_failed(cfg, "Contraseña incorrecta")
    await _attempts_reset(cfg)
    return {"valid": True}


@api_router.post("/security/reset-with-license")
async def reset_password_with_license(payload: dict = Body(...)):
    """«¿Olvidaste tu contraseña?»: se quita la contraseña de la app con la clave de la
    licencia de este equipo (la del correo de compra) o la clave maestra."""
    doc = await db.app_settings.find_one({}, {"app_password_hash": 1}) or {}
    if not doc.get("app_password_hash"):
        return {"valid": True, "message": "La app no tiene contraseña."}
    cfg = await _attempts_guard()
    key = (payload.get("license_key") or "").strip().strip('"\'')
    norm = lambda k: "".join((k or "").split()).upper()
    ok = False
    try:
        import license_core as lc
        stored = (lc._load() or {}).get("key") or ""
        ok = bool(key) and (lc.is_master(key) or (stored and norm(key) == norm(stored)))
    except Exception:
        ok = False
    if not ok:
        await _attempt_failed(cfg, "Esa no es la clave de licencia de este equipo")
    await db.app_settings.update_one({}, {"$unset": {"app_password_hash": "", "app_password_hint": ""},
                                          "$set": {"security_config.failed_attempts": 0,
                                                   "security_config.locked_until": "",
                                                   "remote_access_enabled": False}})
    await asyncio.to_thread(_stop_tunnel)
    _remote_reset_sessions()
    if _using_embedded:
        await _save_embedded_data()
    return {"valid": True, "message": "Listo: se quitó la contraseña. Puedes crear una nueva en Ajustes › Seguridad."}


@api_router.post("/security/remove-password")
async def remove_app_password_endpoint(payload: dict = Body(...)):
    doc = await db.app_settings.find_one({}, {"app_password_hash": 1}) or {}
    if not doc.get("app_password_hash"):
        raise HTTPException(status_code=400, detail="No hay contraseña configurada")
    cfg = await _attempts_guard()
    if not _verify_app_password(payload.get("current_password") or "", doc["app_password_hash"]):
        await _attempt_failed(cfg, "La contraseña actual es incorrecta")
    await db.app_settings.update_one({}, {"$unset": {"app_password_hash": "", "app_password_hint": ""},
                                          "$set": {"remote_access_enabled": False}})
    await asyncio.to_thread(_stop_tunnel)
    _remote_reset_sessions()
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"message": "Contraseña eliminada"}


@api_router.put("/security/protection")
async def set_page_protection_endpoint(payload: dict = Body(...)):
    enabled = bool(payload.get("enabled"))
    await db.app_settings.update_one({}, {"$set": {"page_protection_enabled": enabled}}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"enabled": enabled}


@api_router.get("/updates/check")
async def check_for_updates_endpoint(refresh: bool = False):
    """Frontend calls this to get update status. Combines GitHub (version.txt)
    + MongoDB compartida. Con ?refresh=true fuerza re-lectura ignorando caché."""
    if refresh:
        _gh_version_cache["ts"] = 0.0
        await _check_for_updates()
    elif not _update_status.get("checked"):
        await _check_for_updates()
    return _update_status


@api_router.get("/updates/github-version")
async def get_github_version_endpoint(refresh: bool = False):
    """Devuelve la versión leída directamente de version.txt del repo GitHub.
    Útil para que la app de escritorio compare contra el número que subes al repo."""
    if refresh:
        _gh_version_cache["ts"] = 0.0
    gh = await _fetch_github_version()
    remote_version = gh.get("version", "")
    return {
        "local_version": _local_version,
        "github_version": remote_version,
        "has_update": _is_newer(remote_version, _local_version),
        "source": gh.get("source", "github"),
        "source_url": gh.get("notes", ""),
    }


@api_router.get("/updates/manifest")
async def update_manifest_endpoint(refresh: bool = False):
    """Pantalla Actualizaciones: version publicada con su instalador ya subido (programa
    instalado). Fuera de una instalacion gestionada no hay manifiesto (404, como antes)."""
    if not _is_managed_install():
        raise HTTPException(status_code=404, detail="Sin manifiesto")
    rel = await _find_managed_release(fresh=refresh)
    v = rel.get("version", "")
    if not v:
        return {"status": "not_available", "has_update": False, "local_version": _local_version}
    return {"status": "ready", "has_update": _is_newer(v, _local_version), "local_version": _local_version,
            "remote_version": v, "source_url": rel.get("page", ""),
            "manifest": {"release_url": rel.get("page", ""), "release_tag": "v" + v}}


@api_router.post("/updates/announce")
async def announce_update_endpoint():
    """Revisa ya si hay version nueva y, si no se aviso todavia, manda la notificacion y el
    correo / Telegram / celular configurados."""
    return await _announce_update_once()


@api_router.post("/updates/dismiss")
async def dismiss_update():
    """User dismissed the update banner."""
    global _update_status
    _update_status = {**_update_status, "has_update": False}
    return {"message": "OK"}


# ── AUTO-UPDATE (binario compilado) ─────────────────────────────────────────
# Copiar código fuente sobre un binario compilado NO actualiza nada (el código
# vive DENTRO del .exe/binario) y deja la instalación en estado inconsistente
# ("se arruina el exe"). Para binarios congelados SIEMPRE hay que reemplazar el
# propio binario descargándolo desde GitHub Releases.

def _is_frozen() -> bool:
    """True si estamos ejecutando como binario compilado (PyInstaller onefile)."""
    return getattr(sys, "frozen", False)


def _is_inno_installed() -> bool:
    """Detecta si el binario en ejecución fue instalado con el instalador Inno Setup.

    Criterios (Windows):
      1. Existe `unins000.exe` (o `unins001.exe`) junto al ejecutable — huella
         inequívoca de Inno Setup.
      2. FALLBACK: el ejecutable vive bajo %LocalAppData%\\CinemaProductions
         (DefaultDirName del installer.iss).

    Cuando esto es True, el auto-update NO debe hacer un swap de binario
    directo (rompería el registro/uninstaller/AppId). En su lugar, descarga
    `CinemaProductions-Setup.exe` y lo ejecuta con `/VERYSILENT` para que
    Inno haga el upgrade limpiamente conservando datos del usuario.
    """
    if sys.platform != "win32":
        return False
    try:
        exe_path = Path(sys.executable).resolve()
        install_dir = exe_path.parent
        for cand in ("unins000.exe", "unins001.exe", "unins002.exe"):
            if (install_dir / cand).exists():
                return True
        # Fallback: ruta bajo %LocalAppData%\CinemaProductions
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            local_root = Path(local_app).resolve() / "CinemaProductions"
            try:
                exe_path.relative_to(local_root)
                return True
            except ValueError:
                pass
    except Exception:
        pass
    return False


def _current_asset_name() -> str:
    """Nombre del asset de release para este SO/arquitectura.

    En Windows, si el binario fue instalado con Inno Setup (CinemaProductions-Setup.exe),
    el auto-update descarga el propio instalador y lo relanza con `/VERYSILENT`,
    ya que un swap directo del .exe rompería el registro/uninstaller. Para
    modo portable (usuario descargó `CinemaProductions.exe` suelto), se
    mantiene el swap directo del binario.
    """
    import platform
    sysname = platform.system()
    machine = (platform.machine() or "").lower()
    if sysname == "Windows":
        return "CinemaProductions-Setup.exe" if _is_inno_installed() else "CinemaProductions.exe"
    if sysname == "Darwin":
        return "CinemaProductions-macos-arm64"
    if machine in ("arm64", "aarch64"):
        return "CinemaProductions-linux-arm64"
    return "CinemaProductions-linux-x86_64"


def _semver_key(tag: str):
    """Convierte 'v1.0.25' o '1.0.25' en tupla (1,0,25) para comparación.
    Retorna (-1,) para tags no-semver (ej. 'latest-exe') → ordenan al final."""
    import re as _re
    m = _re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-.]|$)", (tag or "").strip())
    if not m:
        return (-1,)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


async def _find_release_asset(asset_name: str) -> dict:
    """Devuelve {tag, version, url, size} del release con MAYOR versión semver
    que contenga el asset indicado. Filtra drafts. Prioriza tags 'vX.Y.Z' sobre
    'latest-exe' u otros tags no-semver para evitar downgrades accidentales."""
    import urllib.request, json as _json
    cfg = await _get_github_cfg()
    repo_url = cfg.get("repo_url") or DEFAULT_GITHUB_REPO
    token = (cfg.get("token") or "").strip()
    owner, repo = _parse_github_url(repo_url)
    if not owner or not repo:
        return {}
    headers = {"User-Agent": "cinema-productions-desktop",
               "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def _get():
        req = urllib.request.Request(
            f"https://api.github.com/repos/{owner}/{repo}/releases?per_page=30",
            headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            return _json.loads(resp.read().decode("utf-8", errors="ignore"))

    try:
        releases = await asyncio.to_thread(_get)
    except Exception as e:
        logger.warning(f"No se pudieron listar releases de GitHub: {e}")
        return {}
    if not isinstance(releases, list):
        return {}

    # Recolectar TODOS los candidatos que tengan el asset, luego ordenar por
    # versión semver desc. Así el update siempre apunta al último release
    # oficial, no al primero devuelto por la API (que puede ser un prerelease
    # antiguo 'latest-exe' mezclado con la lista).
    candidates = []
    for rel in releases:
        if rel.get("draft"):
            continue
        tag = rel.get("tag_name") or ""
        for asset in (rel.get("assets") or []):
            if asset.get("name") == asset_name and asset.get("browser_download_url"):
                candidates.append({
                    "tag": tag,
                    "version": tag.lstrip("v"),
                    "url": asset["browser_download_url"],
                    "size": asset.get("size", 0),
                    "_sort": _semver_key(tag),
                    "_prerelease": bool(rel.get("prerelease")),
                })
                break  # 1 asset por release basta
    if not candidates:
        return {}
    # Prioridad: (a) semver descendente, (b) no-prerelease sobre prerelease.
    candidates.sort(key=lambda c: (c["_sort"], not c["_prerelease"]), reverse=True)
    chosen = candidates[0]
    return {k: v for k, v in chosen.items() if not k.startswith("_")}


def _spawn_inno_installer_silent(setup_exe_path: Path, current_exe_path: Path) -> None:
    """Lanza el nuevo `CinemaProductions-Setup.exe` en modo silencioso y RELANZA
    la app explícitamente al terminar.

    BUGFIX ("se queda en 'Recargando aplicación…' y no vuelve a abrir"):
      Antes se confiaba en `/RESTARTAPPLICATIONS` de Inno Setup para relanzar la
      app tras el upgrade. Eso NO funciona en el auto-updater porque:
        · Nosotros hacemos `taskkill /F` del proceso ANTES de correr el Setup,
          así que el Restart Manager de Inno nunca lo registró → no tiene nada
          que reiniciar.
        · El `[Run] postinstall` de installer.iss tiene `skipifsilent`, por lo
          que en modo `/VERYSILENT` tampoco lanza la app.
      Resultado: tras un upgrade silencioso la app NO se relanzaba → el frontend
      quedaba colgado en "Recargando aplicación…".

    Nueva estrategia (robusta, misma filosofía que `_spawn_swap_helper`):
      1. Cierra la instancia actual (taskkill).
      2. Corre el Setup con `/VERYSILENT` (SIN `/RESTARTAPPLICATIONS`).
      3. Verifica el exit code del instalador y que el .exe instalado exista.
      4. RELANZA el .exe instalado explícitamente vía `explorer.exe` (desescala
         privilegios y usa la sesión del usuario), con reintentos + verificación
         por `tasklist` y fallback a `start`.
      5. Consola VISIBLE + `_cp_update_failed.flag` en caso de error, para que el
         usuario vea el motivo y la app lo reporte al volver a arrancar.
    """
    if sys.platform != "win32":
        raise RuntimeError("Inno silent install sólo aplica a Windows")
    import subprocess as _sp
    install_dir = current_exe_path.parent
    bat = install_dir / "_cp_setup_apply.bat"
    log = install_dir / "_cp_setup_apply.log"
    fail_flag = install_dir / "_cp_update_failed.flag"
    app_exe = str(current_exe_path)
    exe_name = current_exe_path.name
    setup = str(setup_exe_path)
    script = (
        "@echo off\r\n"
        "setlocal enabledelayedexpansion\r\n"
        "title Actualizando Cinema Productions...\r\n"
        f'set "LOG={log}"\r\n'
        f'set "FAILFLAG={fail_flag}"\r\n'
        f'set "APPEXE={app_exe}"\r\n'
        f'set "APPDIR={install_dir}"\r\n'
        f'set "EXENAME={exe_name}"\r\n'
        f'del "{fail_flag}" >nul 2>&1\r\n'
        'echo [%DATE% %TIME%] === Cinema Productions installer update === > "!LOG!"\r\n'
        f'echo setup={setup} >> "!LOG!"\r\n'
        'echo appexe=!APPEXE! >> "!LOG!"\r\n'
        "echo.\r\n"
        "echo   ============================================\r\n"
        "echo    Actualizando Cinema Productions\r\n"
        "echo    No cierres esta ventana. Tardara un momento.\r\n"
        "echo   ============================================\r\n"
        "echo.\r\n"
        "echo   Cerrando la aplicacion...\r\n"
        "ping -n 3 127.0.0.1 >nul\r\n"
        'taskkill /F /IM "!EXENAME!" >nul 2>&1\r\n'
        "ping -n 2 127.0.0.1 >nul\r\n"
        "echo   Instalando la nueva version (silencioso)...\r\n"
        f'"{setup}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL /CLOSEAPPLICATIONS /LOG="{log}.inno" >> "!LOG!" 2>&1\r\n'
        'set "IEC=!ERRORLEVEL!"\r\n'
        'echo [!TIME!] installer exit code=!IEC! >> "!LOG!"\r\n'
        'if not "!IEC!"=="0" (\r\n'
        '  echo instalador: el Setup.exe termino con codigo !IEC!. > "!FAILFLAG!"\r\n'
        "  goto :fail\r\n"
        ")\r\n"
        f'del /F /Q "{setup}" >nul 2>&1\r\n'
        # Esperar a que el instalador libere el nuevo .exe
        "ping -n 3 127.0.0.1 >nul\r\n"
        'if not exist "!APPEXE!" (\r\n'
        '  echo instalador: no se encontro el ejecutable instalado tras el upgrade. > "!FAILFLAG!"\r\n'
        "  goto :fail\r\n"
        ")\r\n"
        "echo   Reiniciando la aplicacion...\r\n"
        # ── Relanzamiento robusto: explorer.exe (desescala privilegios) + retries
        "set RTRIES=0\r\n"
        ":relaunch\r\n"
        "set /a RTRIES+=1\r\n"
        'echo [!TIME!] Relanzando via explorer (intento !RTRIES!/3) >> "!LOG!"\r\n'
        'explorer "!APPEXE!"\r\n'
        "ping -n 13 127.0.0.1 >nul\r\n"
        'tasklist /FI "IMAGENAME eq !EXENAME!" 2>nul | find /I "!EXENAME!" >nul\r\n'
        "if !ERRORLEVEL! EQU 0 goto :launched\r\n"
        "if !RTRIES! LSS 3 goto :relaunch\r\n"
        'echo [!TIME!] fallback final: start directo >> "!LOG!"\r\n'
        'start "" /D "!APPDIR!" "!APPEXE!"\r\n'
        "ping -n 13 127.0.0.1 >nul\r\n"
        'tasklist /FI "IMAGENAME eq !EXENAME!" 2>nul | find /I "!EXENAME!" >nul\r\n'
        "if !ERRORLEVEL! EQU 0 goto :launched\r\n"
        'echo relanzamiento: la nueva version no arranco sola tras la actualizacion. > "!FAILFLAG!"\r\n'
        "goto :fail\r\n"
        ":launched\r\n"
        'echo [!TIME!] === update completo, app relanzada === >> "!LOG!"\r\n'
        "echo.\r\n"
        "echo   Listo! La aplicacion se esta abriendo de nuevo.\r\n"
        "echo   Esta ventana se cerrara sola...\r\n"
        "ping -n 3 127.0.0.1 >nul\r\n"
        '(goto) 2>nul & del "%~f0"\r\n'
        "exit /b 0\r\n"
        ":fail\r\n"
        'echo [!TIME!] ERROR en la actualizacion via instalador >> "!LOG!"\r\n'
        "echo.\r\n"
        "echo   ============================================\r\n"
        "echo    NO SE PUDO COMPLETAR LA ACTUALIZACION\r\n"
        "echo   ============================================\r\n"
        "echo.\r\n"
        "echo   Motivo:\r\n"
        '  type "!FAILFLAG!" 2>nul\r\n'
        "echo.\r\n"
        f'  echo   Detalles tecnicos en: {log}\r\n'
        "echo.\r\n"
        "echo   Solucion: abre Cinema Productions manualmente desde el\r\n"
        "echo   acceso directo del escritorio. Tus datos estan intactos.\r\n"
        "echo.\r\n"
        "timeout /t 3 /nobreak > nul\r\n"
        'del "%~f0" >nul 2>&1\r\n'
        "exit /b 1\r\n"
    )
    bat.write_text(script, encoding="ascii")
    # CREATE_NO_WINDOW: ejecuta el batch en background SIN mostrar ventana de cmd.
    # Los errores quedan en el .log y en el flag file; la app los reporta al reabrir.
    CREATE_NO_WINDOW = 0x08000000
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    _si = _sp.STARTUPINFO()
    _si.dwFlags |= _sp.STARTF_USESHOWWINDOW
    _si.wShowWindow = 0  # SW_HIDE
    _sp.Popen(
        ["cmd", "/c", str(bat)],
        cwd=str(install_dir),
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
        startupinfo=_si,
        stdin=_sp.DEVNULL, stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
        close_fds=True,
    )


def _spawn_swap_helper(exe_path: Path, new_path: Path):
    """Lanza un proceso externo independiente que espera a que ESTE proceso
    libere el binario, lo reemplaza por el nuevo y relanza la app. En Windows
    no se puede sobrescribir un .exe en ejecución: el helper hace polling hasta
    que el archivo se libera (al salir el proceso).

    Robusto ante:
      - Antivirus que bloquea el .new temporalmente (retries en move).
      - Batch previa colgada (limpia _cp_update.bak/.new residuales al iniciar).
      - Fallo del move (rollback desde .bak).
      - Log de cada paso en _cp_update.log para diagnóstico."""
    import subprocess, os as _os, stat as _stat, platform
    install_dir = exe_path.parent
    if platform.system() == "Windows":
        bat = install_dir / "_cp_update.bat"
        log = install_dir / "_cp_update.log"
        fail_flag = install_dir / "_cp_update_failed.flag"
        exe_name = exe_path.name
        old = str(exe_path)
        new = str(new_path)
        bak = old + ".bak"
        # NOTA sobre el bug "abre un cmd, se cierra y no pasa nada":
        # antes el helper corría DETACHED (sin ventana) y, si el relanzamiento
        # fallaba, se auto-borraba en SILENCIO → el usuario no veía nada ni sabía
        # por qué. Ahora:
        #   · La ventana está OCULTA (CREATE_NO_WINDOW); errores por log/flag.
        #   · El relanzamiento es más robusto (verifica y reintenta hasta 4 veces).
        #   · Si algo falla, se escribe un FLAG de error + se hace PAUSE para que
        #     el usuario LEA el motivo (no cierre silencioso). La app, al volver a
        #     arrancar, lee el flag y lo reporta como incidencia.
        script = (
            "@echo off\r\n"
            "setlocal enabledelayedexpansion\r\n"
            "title Actualizando Cinema Productions...\r\n"
            f'set "LOG={log}"\r\n'
            f'set "FAILFLAG={fail_flag}"\r\n'
            f'del "{fail_flag}" >nul 2>&1\r\n'
            'echo [%DATE% %TIME%] === Cinema Productions auto-update start === > "!LOG!"\r\n'
            f'echo old={old} >> "!LOG!"\r\n'
            f'echo new={new} >> "!LOG!"\r\n'
            f'echo bak={bak} >> "!LOG!"\r\n'
            "echo.\r\n"
            "echo   ============================================\r\n"
            "echo    Actualizando Cinema Productions\r\n"
            "echo    No cierres esta ventana. Tardara unos segundos.\r\n"
            "echo   ============================================\r\n"
            "echo.\r\n"
            "echo   Esperando a que la app se cierre...\r\n"
            # Esperar a que el proceso libere el .exe (hasta ~90s de espera suave)
            "set TRIES=0\r\n"
            ":waitloop\r\n"
            "set /a TRIES+=1\r\n"
            "ping -n 2 127.0.0.1 >nul\r\n"
            f'del "{bak}" >nul 2>&1\r\n'
            f'move /y "{old}" "{bak}" >nul 2>&1\r\n'
            f'if exist "{old}" (\r\n'
            "  if !TRIES! GEQ 30 (\r\n"
            f'    echo [!TIME!] taskkill tras !TRIES! intentos >> "!LOG!"\r\n'
            f'    taskkill /F /IM "{exe_name}" >nul 2>&1\r\n'
            "  )\r\n"
            "  if !TRIES! GEQ 90 (\r\n"
            f'    echo [!TIME!] ABORT: no se libero el .exe tras 90 intentos >> "!LOG!"\r\n'
            '    echo timeout: el .exe no se libero (otra ventana abierta?) > "!FAILFLAG!"\r\n'
            "    goto :fail\r\n"
            "  )\r\n"
            "  goto waitloop\r\n"
            ")\r\n"
            f'echo [!TIME!] .exe liberado, aplicando swap (intento inicial) >> "!LOG!"\r\n'
            "echo   Instalando la nueva version...\r\n"
            # Swap con retries: hasta 15 intentos con 1s de espera (AV puede bloquear el .new)
            "set MTRIES=0\r\n"
            ":moveloop\r\n"
            "set /a MTRIES+=1\r\n"
            f'move /y "{new}" "{old}" >nul 2>&1\r\n'
            f'if exist "{old}" goto :moveok\r\n'
            "if !MTRIES! GEQ 15 (\r\n"
            f'  echo [!TIME!] MOVE FAIL tras !MTRIES! intentos, rollback desde .bak >> "!LOG!"\r\n'
            f'  move /y "{bak}" "{old}" >nul 2>&1\r\n'
            f'  echo [!TIME!] rollback aplicado. Update ABORTADO. >> "!LOG!"\r\n'
            '  echo swap: no se pudo reemplazar el .exe (antivirus/permisos). Se restauro la version anterior. > "!FAILFLAG!"\r\n'
            "  goto :fail_relaunch\r\n"
            ")\r\n"
            "ping -n 2 127.0.0.1 >nul\r\n"
            "goto moveloop\r\n"
            ":moveok\r\n"
            f'echo [!TIME!] SWAP OK en !MTRIES! intento(s) (bak retenido para rollback) >> "!LOG!"\r\n'
            "echo   Version instalada. Reiniciando la app...\r\n"
            # ── Relanzamiento robusto ──
            #
            # Estrategia (probada contra el bug "no arranca sola, hay que abrirla a mano"):
            #
            # 1) USAR EXPLORER.EXE como método PRINCIPAL, no como último recurso.
            #    Cuando el .exe está en C:\Program Files\... el proceso padre
            #    (backend Python) suele correr ELEVADO. El CMD spawn hereda esa
            #    elevación. `start ""` desde un CMD elevado a veces falla en
            #    sesión distinta o queda pendiente de un consent UAC invisible.
            #    `explorer.exe <path>` SIEMPRE se ejecuta en la sesión del usuario
            #    logueado y DESESCALA privilegios → es el método MÁS ROBUSTO.
            #
            # 2) NO disparar múltiples métodos concurrentes. El bootloader de
            #    PyInstaller --onefile tarda 5-10s en extraer y aparecer en
            #    tasklist. Antes el batch chequeaba a 3s, no encontraba el
            #    proceso, disparaba powershell (2do launch), reintentaba `start`
            #    (3er launch)... 3-4 instancias compitiendo por el puerto 8001 →
            #    todas crasheaban → 0 apps corriendo.
            #
            # 3) Esperar suficiente entre intentos: 12s por intento (bootloader).
            "set RTRIES=0\r\n"
            ":relaunch\r\n"
            "set /a RTRIES+=1\r\n"
            f'echo [!TIME!] Relanzando app via explorer (intento !RTRIES!/3) >> "!LOG!"\r\n'
            # explorer.exe desescala privilegios y usa la shell del usuario
            f'explorer "{old}"\r\n'
            # Esperar 12s: tiempo suficiente para que el bootloader PyInstaller
            # extraiga el payload y el proceso final aparezca en tasklist.
            f'ping -n 13 127.0.0.1 >nul\r\n'
            f'tasklist /FI "IMAGENAME eq {exe_name}" 2>nul | find /I "{exe_name}" >nul\r\n'
            f'if !ERRORLEVEL! EQU 0 goto :launched\r\n'
            f'echo [!TIME!] Intento !RTRIES! sin proceso visible aun, reintentando >> "!LOG!"\r\n'
            "if !RTRIES! LSS 3 goto :relaunch\r\n"
            # Último recurso tras 3 intentos con explorer: `start` directo.
            # Sólo se dispara una vez, no en bucle, para no crear procesos
            # zombies compitiendo por el puerto 8001.
            f'echo [!TIME!] fallback final: start directo >> "!LOG!"\r\n'
            f'start "" /D "{install_dir}" "{old}"\r\n'
            f'ping -n 13 127.0.0.1 >nul\r\n'
            f'tasklist /FI "IMAGENAME eq {exe_name}" 2>nul | find /I "{exe_name}" >nul\r\n'
            f'if !ERRORLEVEL! EQU 0 goto :launched\r\n'
            "goto :fail_relaunch\r\n"
            ":launched\r\n"
            f'echo [!TIME!] === update completo, app relanzada — descartando bak === >> "!LOG!"\r\n'
            f'del "{bak}" >nul 2>&1\r\n'
            "echo.\r\n"
            "echo   Listo! La aplicacion se esta abriendo de nuevo.\r\n"
            "echo   Esta ventana se cerrara sola...\r\n"
            "ping -n 3 127.0.0.1 >nul\r\n"
            '(goto) 2>nul & del "%~f0"\r\n'
            "exit /b 0\r\n"
            # ── Relanzamiento fallo: NO cerrar en silencio ──
            ":fail_relaunch\r\n"
            f'echo [!TIME!] ERROR: la app no se pudo relanzar automaticamente — iniciando ROLLBACK >> "!LOG!"\r\n'
            '  echo launch_timeout: la nueva version no arranco tras la actualizacion. Se restauro la version anterior. > "!FAILFLAG!"\r\n'
            # Matar cualquier proceso residual del .exe nuevo (por si arranco y crasheo silencioso)
            f'taskkill /F /IM "{exe_name}" >nul 2>&1\r\n'
            "ping -n 2 127.0.0.1 >nul\r\n"
            # Rollback: restaurar .bak sobre el .exe actual
            f'if exist "{bak}" (\r\n'
            f'  del /F /Q "{old}" >nul 2>&1\r\n'
            f'  move /Y "{bak}" "{old}" >nul 2>&1\r\n'
            f'  echo [!TIME!] rollback OK — relanzando version previa >> "!LOG!"\r\n'
            f'  explorer "{old}"\r\n'
            f'  ping -n 8 127.0.0.1 >nul\r\n'
            f'  tasklist /FI "IMAGENAME eq {exe_name}" 2>nul | find /I "{exe_name}" >nul\r\n'
            f'  if !ERRORLEVEL! EQU 0 (\r\n'
            f'    echo [!TIME!] rollback exitoso, version previa corriendo >> "!LOG!"\r\n'
            f'  ) else (\r\n'
            f'    echo [!TIME!] rollback: version previa tampoco arranco automaticamente >> "!LOG!"\r\n'
            f'  )\r\n'
            f') else (\r\n'
            f'  echo [!TIME!] ERROR: no hay .bak para hacer rollback >> "!LOG!"\r\n'
            f')\r\n'
            ":fail\r\n"
            "echo.\r\n"
            "echo   ============================================\r\n"
            "echo    NO SE PUDO COMPLETAR LA ACTUALIZACION\r\n"
            "echo   ============================================\r\n"
            "echo.\r\n"
            "echo   Motivo:\r\n"
            f'  type "{fail_flag}" 2>nul\r\n'
            "echo.\r\n"
            f'  echo   Detalles tecnicos en: {log}\r\n'
            "echo.\r\n"
            "echo   Solucion: abre Cinema Productions manualmente desde el\r\n"
            "echo   acceso directo del escritorio. Tus datos estan intactos.\r\n"
            "echo.\r\n"
            "timeout /t 3 /nobreak > nul\r\n"
            'del "%~f0" >nul 2>&1\r\n'
            "exit /b 1\r\n"
        )
        bat.write_text(script, encoding="ascii")
        # CREATE_NO_WINDOW (0x08000000): batch en background, ventana OCULTA.
        # Los errores se registran en el .log y en el flag file para reportarlos
        # por GUI al reabrir la app.
        CREATE_NO_WINDOW = 0x08000000
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        _si = subprocess.STARTUPINFO()
        _si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        _si.wShowWindow = 0  # SW_HIDE
        subprocess.Popen(["cmd", "/c", str(bat)], cwd=str(install_dir),
                         creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                         startupinfo=_si,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True)
    else:
        sh = install_dir / "_cp_update.sh"
        log = install_dir / "_cp_update.log"
        old = str(exe_path)
        new = str(new_path)
        pid = _os.getpid()
        script = (
            "#!/usr/bin/env bash\n"
            f'LOG="{log}"\n'
            'echo "[$(date)] === auto-update start ===" > "$LOG"\n'
            f'PID={pid}\n'
            f'echo "waiting PID $PID to exit..." >> "$LOG"\n'
            'TRIES=0\n'
            'while kill -0 "$PID" 2>/dev/null; do\n'
            '  sleep 0.5\n'
            '  TRIES=$((TRIES+1))\n'
            '  if [ "$TRIES" -ge 120 ]; then\n'
            '    echo "[$(date)] timeout waiting, forcing kill" >> "$LOG"\n'
            '    kill -9 "$PID" 2>/dev/null || true\n'
            '    break\n'
            '  fi\n'
            'done\n'
            'sleep 0.5\n'
            f'echo "[$(date)] applying swap: {new} -> {old}" >> "$LOG"\n'
            f'if mv -f "{new}" "{old}"; then\n'
            f'  chmod +x "{old}"\n'
            f'  echo "[$(date)] swap OK, relaunching" >> "$LOG"\n'
            f'  nohup "{old}" >/dev/null 2>&1 &\n'
            'else\n'
            f'  echo "[$(date)] swap FAILED" >> "$LOG"\n'
            'fi\n'
            f'echo "[$(date)] === update done ===" >> "$LOG"\n'
            'rm -- "$0"\n'
        )
        sh.write_text(script)
        sh.chmod(sh.stat().st_mode | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)
        subprocess.Popen(["/usr/bin/env", "bash", str(sh)], cwd=str(install_dir),
                         start_new_session=True, close_fds=True)


# ── Progreso de descarga/instalación del auto-update (barra en el modal) ──────
# Estado compartido consultado por el frontend vía GET /api/github/update-progress
# tanto en modo portable (binary_swap) como instalador (inno_silent).
import threading as _pg_threading
_update_progress = {"active": False, "stage": "idle", "downloaded": 0, "total": 0,
                    "percent": 0, "name": "", "error": None}
_update_progress_lock = _pg_threading.Lock()


def _reset_update_progress(name: str = "", total: int = 0):
    with _update_progress_lock:
        _update_progress.update({
            "active": True, "stage": "starting", "downloaded": 0,
            "total": int(total or 0), "percent": 0, "name": name, "error": None,
        })


def _set_update_progress(downloaded=None, total=None, stage=None, error=None):
    with _update_progress_lock:
        if downloaded is not None:
            _update_progress["downloaded"] = int(downloaded)
        if total is not None and total:
            _update_progress["total"] = int(total)
        if stage is not None:
            _update_progress["stage"] = stage
        if error is not None:
            _update_progress["error"] = error
            _update_progress["active"] = False
        t = _update_progress["total"]
        d = _update_progress["downloaded"]
        _update_progress["percent"] = int(d * 100 / t) if t > 0 else (100 if stage == "done" else 0)
        if stage == "done":
            _update_progress["percent"] = 100
            _update_progress["active"] = False
        elif stage == "error":
            _update_progress["active"] = False


@api_router.get("/github/update-progress")
async def github_update_progress():
    """Estado actual de la descarga/instalación del auto-update para la barra
    del modal (modo escritorio: portable e instalador)."""
    with _update_progress_lock:
        return dict(_update_progress)



async def _apply_binary_update_frozen(dry_run: bool = False, force: bool = False):
    """Actualiza un binario compilado descargando el asset correspondiente desde
    GitHub Releases y programando el swap + relanzamiento. Los datos del usuario
    (.env, cinema_data.json, backups/, uploads/) NO se tocan: viven fuera del
    binario."""
    import sys as _sys, os as _os, shutil, threading, time as _time, urllib.request
    exe_path = Path(_sys.executable).resolve()
    install_dir = exe_path.parent
    asset_name = _current_asset_name()

    # Limpieza defensiva de residuos de intentos previos (evita "file in use" o
    # confusión si un update anterior falló a mitad).
    for stale in (
        install_dir / (exe_path.name + ".new"),
        install_dir / (exe_path.name + ".bak"),
        install_dir / (asset_name + ".new"),
        install_dir / "_cp_update.bat",
        install_dir / "_cp_setup_apply.bat",
    ):
        try:
            if stale.exists():
                stale.unlink()
        except Exception as _cerr:
            logger.warning(f"No se pudo limpiar residuo {stale}: {_cerr}")

    rel = await _find_release_asset(asset_name)
    if not rel or not rel.get("url"):
        raise HTTPException(status_code=404,
            detail=f"No se encontró el binario '{asset_name}' en las releases de GitHub. "
                   f"Verifica que el workflow 'Build Windows .exe' haya publicado el asset.")

    # La versión objetivo es la del release donde SÍ está publicado el asset
    # de esta plataforma. _find_release_asset ya prioriza el semver más alto,
    # así que rel.get('version') es autoritativo.
    new_version = rel.get("version", "")
    if not new_version:
        # Fallback: intentar version.txt remoto (release sin tag semver, ej.
        # 'latest-exe'). Nunca usarlo como fuente primaria.
        gh = await _fetch_github_version()
        new_version = gh.get("version", "")
    if not new_version:
        raise HTTPException(status_code=500,
            detail="El release existe pero no expone una versión (tag_name vacío). "
                   "Regenera el release desde GitHub Actions.")

    # Regla dura: si la versión remota es IGUAL a la local, nunca reinstalar,
    # ni siquiera con force=True. Evita gastar ancho de banda y un swap
    # innecesario en clics accidentales al botón "Actualizar".
    if new_version and new_version == _local_version:
        return {"success": True, "restarted": False,
                "old_version": _local_version, "new_version": new_version,
                "message": "Ya tienes esta versión instalada"}
    if new_version and not _is_newer(new_version, _local_version) and not force:
        return {"success": True, "restarted": False,
                "old_version": _local_version, "new_version": new_version,
                "message": "Ya estás en la última versión"}

    # Nombre del archivo temporal descargado:
    #   · modo binario (portable): "CinemaProductions.exe.new" → se swappea al viejo .exe
    #   · modo installer (Inno):    "CinemaProductions-Setup.exe.new" → se ejecuta silencioso
    new_path = install_dir / (asset_name + ".new")
    cfg = await _get_github_cfg()
    token = (cfg.get("token") or "").strip()
    dl_headers = {"User-Agent": "cinema-productions-desktop",
                  "Accept": "application/octet-stream"}
    if token:
        dl_headers["Authorization"] = f"Bearer {token}"

    # Validación: tamaño + "magic bytes" del binario. Evita que una respuesta
    # de error (HTML/JSON) se guarde como si fuera el ejecutable, lo que
    # "arruinaría" el exe al hacer el swap.
    def _valid_binary(p: Path) -> bool:
        try:
            if p.stat().st_size < 1_000_000:
                return False
            with open(p, "rb") as fh:
                head = fh.read(4)
            import platform as _pf
            s = _pf.system()
            if s == "Windows":
                return head[:2] == b"MZ"
            if s == "Darwin":
                return head in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe",
                                b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xcf",
                                b"\xfe\xed\xfa\xce")
            return head == b"\x7fELF"
        except Exception:
            return False

    total_size = int(rel.get("size") or 0)

    # ── DRY RUN: descarga + valida de forma síncrona, sin swap ni progreso ──
    if dry_run:
        def _download_dry():
            req = urllib.request.Request(rel["url"], headers=dl_headers)
            with urllib.request.urlopen(req, timeout=600) as resp, open(new_path, "wb") as f:
                shutil.copyfileobj(resp, f)
        try:
            if new_path.exists():
                new_path.unlink()
            await asyncio.to_thread(_download_dry)
        except Exception as e:
            try:
                if new_path.exists():
                    new_path.unlink()
            except Exception:
                pass
            raise HTTPException(status_code=502, detail=f"Descarga del binario falló: {e}")
        if not _valid_binary(new_path):
            try:
                new_path.unlink()
            except Exception:
                pass
            raise HTTPException(status_code=500,
                detail="El binario descargado es inválido o está corrupto; no se aplicó la actualización.")
        try:
            new_path.unlink()
        except Exception:
            pass
        return {"success": True, "restarted": False, "dry_run": True,
                "old_version": _local_version, "new_version": new_version,
                "asset": asset_name, "install_dir": str(install_dir),
                "message": "DRY RUN — binario descargado y verificado; no se aplicó el swap."}

    # ── FLUJO REAL: descarga CON PROGRESO + instalación en segundo plano ──────
    # Devolvemos de inmediato con status="installing" para que el modal empiece
    # a hacer polling a /github/update-progress y muestre la barra (Descargando
    # %, luego "Instalando…" y "Reiniciando…") tanto en portable como instalador.
    _reset_update_progress(name=asset_name, total=total_size)
    is_installer = _is_inno_installed() and asset_name.lower().endswith("setup.exe")
    install_mode = "inno_silent" if is_installer else "binary_swap"

    def _worker():
        import time as _t, os as _o, urllib.request as _u
        try:
            if new_path.exists():
                new_path.unlink()
            _set_update_progress(stage="downloading", downloaded=0, total=total_size)
            req = _u.Request(rel["url"], headers=dl_headers)
            with _u.urlopen(req, timeout=600) as resp, open(new_path, "wb") as f:
                try:
                    total = int(resp.headers.get("Content-Length") or total_size or 0)
                except Exception:
                    total = total_size
                done = 0
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    _set_update_progress(downloaded=done, total=total, stage="downloading")
            if not _valid_binary(new_path):
                try:
                    new_path.unlink()
                except Exception:
                    pass
                _set_update_progress(stage="error",
                    error="El binario descargado es inválido o está corrupto.")
                return
            # Descarga OK → instalar (installer silencioso o swap portable)
            _set_update_progress(stage="installing")
            _t.sleep(0.4)
            if is_installer:
                _spawn_inno_installer_silent(new_path, exe_path)
            else:
                _spawn_swap_helper(exe_path, new_path)
            _set_update_progress(stage="done")
            # Damos margen a que el helper detached quede lanzado antes de morir.
            _t.sleep(1.5)
            _o._exit(0)
        except Exception as e:
            logger.warning(f"Auto-actualización ({install_mode}) falló: {e}")
            try:
                if new_path.exists():
                    new_path.unlink()
            except Exception:
                pass
            _set_update_progress(stage="error", error=str(e))

    threading.Thread(target=_worker, daemon=True).start()

    return {"success": True, "restarted": True, "is_desktop": True,
            "status": "installing",
            "files_updated": 1,
            "old_version": _local_version, "new_version": new_version,
            "asset": asset_name, "install_dir": str(install_dir),
            "install_mode": install_mode,
            "message": "Descargando e instalando la nueva versión…"}


@api_router.get("/updates/last-result")
async def updates_last_result(clear: bool = False):
    """Devuelve el resultado del ÚLTIMO intento de auto-actualización.

    Si el helper de swap falló (no pudo reemplazar el .exe o no relanzó la app),
    dejó un archivo `_cp_update_failed.flag` con el motivo. Así la app puede
    AVISAR al usuario en vez de dejarlo sin saber por qué "no pasó nada".
    """
    try:
        install_dir = Path(sys.executable).resolve().parent
    except Exception:
        install_dir = ROOT_DIR
    flag = install_dir / "_cp_update_failed.flag"
    log = install_dir / "_cp_update.log"
    if not flag.exists():
        return {"failed": False}
    reason = ""
    log_tail = ""
    try:
        reason = flag.read_text(encoding="utf-8", errors="ignore").strip()
    except Exception:
        pass
    try:
        if log.exists():
            lines = log.read_text(encoding="utf-8", errors="ignore").splitlines()
            log_tail = "\n".join(lines[-25:])
    except Exception:
        pass
    if clear:
        try:
            flag.unlink()
        except Exception:
            pass
    return {
        "failed": True,
        "reason": reason or "La actualización no se completó.",
        "log_tail": log_tail,
        "current_version": _local_version,
    }


# ── AUTO-UPDATE: descarga, aplica y reinicia el ejecutable ──────────────────
@api_router.post("/updates/apply-and-restart")
async def apply_update_and_restart(payload: dict = Body(default={})):
    """Descarga el ZIP más reciente (del shared MongoDB), lo descomprime en la
    misma carpeta del ejecutable actual, y reinicia la app.

    Parámetros:
    - dry_run (bool): si True, no reinicia el proceso (útil para tests).
    - force (bool): si True, aplica aunque la versión sea la misma.

    Funcionamiento paso a paso:
    1. Localiza la carpeta donde se está ejecutando `app.py` (o el .exe).
    2. Consulta el último update en MongoDB (compartido con la app en la nube).
    3. Descarga el ZIP → ubicación temporal → lo extrae sobre la carpeta actual.
    4. Programa un reinicio del proceso (os.execv) tras responder al cliente.

    Requisitos: el ZIP debe estar cifrado con la contraseña que trae la app o
    debe usar la contraseña guardada en security_config.zip_password.
    """
    import sys, subprocess, zipfile, shutil, tempfile, threading, time

    dry_run = bool(payload.get("dry_run", False))
    force = bool(payload.get("force", False))

    # Binario compilado (.exe / ejecutable): reemplazar el propio binario desde
    # GitHub Releases en lugar de descomprimir código fuente encima (que no
    # actualiza nada y arruina la instalación).
    # Instalacion gestionada por el instalador (licencia): se descarga y abre el
    # instalador nuevo del repo publico de releases (no se toca app.py ni la licencia).
    if _is_managed_install():
        return await _apply_managed_update(force=force, dry_run=dry_run)

    if getattr(sys, 'frozen', False):
        return await _apply_binary_update_frozen(dry_run=dry_run, force=force)

    try:
        import pyzipper
        _has_pyzipper = True
    except ImportError:
        _has_pyzipper = False

    # 1) Últimas update en la BD
    latest = await db.app_updates.find_one({"is_latest": True}, sort=[("created_at", -1)])
    if not latest:
        raise HTTPException(status_code=404, detail="No hay actualizaciones disponibles")
    if latest["version"] == _local_version and not force:
        return {"success": True, "message": "Ya estás en la última versión", "restarted": False}

    # 2) Detectar carpeta del ejecutable actual
    if getattr(sys, 'frozen', False):
        install_dir = Path(sys.executable).resolve().parent
    else:
        install_dir = Path(__file__).resolve().parent

    # 3) Descargar ZIP a tmp
    tmp_dir = Path(tempfile.mkdtemp(prefix="cp_update_"))
    zip_path = tmp_dir / latest["filename"]

    if _update_server_url:
        # Descarga vía HTTP
        import urllib.request
        dl_url = f"{_update_server_url}/api/updates/download"
        try:
            with urllib.request.urlopen(dl_url, timeout=60) as resp:
                zip_path.write_bytes(resp.read())
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Descarga falló: {e}")
    else:
        # Sin server URL configurada — intentar leer directamente del disco (dev/mismo pod)
        local_zip = UPDATES_DIR / latest.get("stored_name", "")
        if local_zip.exists():
            shutil.copy2(str(local_zip), str(zip_path))
        else:
            raise HTTPException(status_code=400, detail="ZIP no encontrado ni en URL remota ni en /uploads/updates")

    # 4) Obtener contraseña del ZIP (si existe)
    zip_pwd = None
    try:
        sec = (await db.app_settings.find_one({}, {"security_config": 1}) or {}).get("security_config") or {}
        zip_pwd = sec.get("zip_password") or "2868"
    except Exception:
        zip_pwd = "2868"

    # 5) Extraer sobre la instalación
    extract_dir = tmp_dir / "extracted"
    extract_dir.mkdir(exist_ok=True)
    try:
        # Intentar como AES primero
        if _has_pyzipper:
            try:
                with pyzipper.AESZipFile(str(zip_path)) as zf:
                    zf.setpassword(zip_pwd.encode() if zip_pwd else None)
                    zf.extractall(str(extract_dir))
            except Exception:
                # Fallback a ZIP normal
                with zipfile.ZipFile(str(zip_path)) as zf:
                    zf.extractall(str(extract_dir))
        else:
            with zipfile.ZipFile(str(zip_path)) as zf:
                zf.extractall(str(extract_dir))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Descompresión falló (¿contraseña incorrecta?): {e}")

    # 6) Localizar la subcarpeta 'cinema-productions/' dentro del extract
    src_root = extract_dir / "cinema-productions"
    if not src_root.exists():
        # Puede que el ZIP no tenga esa subcarpeta
        src_root = extract_dir

    # 7) Copiar archivos NO destructivamente (preserva backups, data locales, .env con datos del usuario)
    preserve = {".env", "cinema_data.json", "ubicacion_datos.json", "backups", "uploads"}
    copied = 0
    for item in src_root.rglob("*"):
        if not item.is_file():
            continue
        rel = item.relative_to(src_root)
        if rel.parts and rel.parts[0] in preserve:
            continue
        dest = install_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(item), str(dest))
        copied += 1

    # 8) Actualizar version.txt
    version_file = install_dir / "version.txt"
    try:
        version_file.write_text(latest["version"])
    except Exception:
        pass

    # 9) Programar reinicio del proceso en background (a menos que sea dry_run)
    if dry_run:
        try:
            shutil.rmtree(str(tmp_dir), ignore_errors=True)
        except Exception:
            pass
        return {
            "success": True,
            "restarted": False,
            "dry_run": True,
            "old_version": _local_version,
            "new_version": latest["version"],
            "files_updated": copied,
            "install_dir": str(install_dir),
            "message": "DRY RUN — archivos copiados pero el proceso NO se reinició",
        }

    def _restart_process():
        time.sleep(2)  # dar tiempo a que la respuesta HTTP termine
        try:
            # Limpieza
            shutil.rmtree(str(tmp_dir), ignore_errors=True)
        except Exception:
            pass

        # En Windows, spawn el hijo sin ventana de consola visible.
        popen_kwargs = {"cwd": str(install_dir)}
        if sys.platform == "win32":
            # DETACHED_PROCESS (0x00000008) + CREATE_NO_WINDOW (0x08000000)
            # → nuevo proceso sin heredar la consola, sin ventana negra.
            popen_kwargs["creationflags"] = 0x00000008 | 0x08000000
            popen_kwargs["close_fds"] = True

        try:
            if getattr(sys, 'frozen', False):
                # Ejecutable compilado: relanzar
                subprocess.Popen([str(sys.executable)], **popen_kwargs)
            else:
                # Modo desarrollo: relanzar el python actual
                launcher = install_dir / "launcher.pyw"
                if launcher.exists():
                    subprocess.Popen([sys.executable, str(launcher)], **popen_kwargs)
                else:
                    subprocess.Popen([sys.executable, str(install_dir / "app.py")], **popen_kwargs)
            # Terminar este proceso
            os._exit(0)
        except Exception as e:
            logger.error(f"Restart failed: {e}")

    threading.Thread(target=_restart_process, daemon=True).start()

    return {
        "success": True,
        "restarted": True,
        "old_version": _local_version,
        "new_version": latest["version"],
        "files_updated": copied,
        "install_dir": str(install_dir),
        "message": "Actualización aplicada. La app se reiniciará en 2 segundos.",
    }


# ── APP UPDATES (local + remote check) ──────────────────────────────────────

@api_router.post("/updates/upload")
async def upload_app_update_local(
    file: UploadFile = File(...),
    version: str = Form(...),
    notes: str = Form(""),
    channel: str = Form("stable"),
):
    content = await file.read()
    file_id = str(uuid.uuid4())
    safe_name = f"{file_id}_{file.filename}"
    file_path = UPDATES_DIR / safe_name
    file_path.write_bytes(content)
    await db.app_updates.update_many({}, {"$set": {"is_latest": False}})
    doc = {
        "version": version, "filename": file.filename, "stored_name": safe_name,
        "notes": notes, "channel": channel, "file_size": len(content),
        "created_at": datetime.now(timezone.utc).isoformat(), "is_latest": True,
    }
    result = await db.app_updates.insert_one(doc)
    return {**{k: v for k, v in doc.items() if k != "_id"}, "id": str(result.inserted_id)}


@api_router.get("/updates/latest")
async def get_latest_update_local():
    doc = await db.app_updates.find_one({"is_latest": True}, sort=[("created_at", -1)])
    if not doc:
        raise HTTPException(status_code=404, detail="No hay actualizaciones disponibles")
    return {"id": str(doc["_id"]), "version": doc["version"], "filename": doc["filename"],
            "notes": doc.get("notes", ""), "channel": doc.get("channel", "stable"),
            "file_size": doc["file_size"], "created_at": doc["created_at"]}


_gh_hist_cache = {"data": None, "ts": 0.0, "loading": False}
_GH_HIST_TTL = 300  # 5 min


def _gh_hist_fresh() -> bool:
    import time as _t
    return _gh_hist_cache["data"] is not None and (_t.time() - _gh_hist_cache["ts"]) < _GH_HIST_TTL


async def _fetch_gh_tag_records_local(owner: str, repo: str, token: str) -> list:
    """Tags de GitHub + fecha/nota de cada commit EN PARALELO. Cacheado 5 min."""
    import time as _t, urllib.request, json as _json
    if _gh_hist_fresh():
        return _gh_hist_cache["data"]
    _gh_hist_cache["loading"] = True

    headers = {"User-Agent": "cinema-productions", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def _get_json(url, timeout):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return _json.loads(resp.read().decode())

    try:
        tags_data = await asyncio.to_thread(
            _get_json, f"https://api.github.com/repos/{owner}/{repo}/tags?per_page=30", 6
        )
    except Exception as e:
        logger.warning(f"No se pudo leer tags de GitHub: {e}")
        _gh_hist_cache["loading"] = False
        return _gh_hist_cache["data"] or []

    tags_data = tags_data[:20]

    async def _one(tag):
        tag_name = tag.get("name", "")
        version = tag_name.lstrip("v")
        commit_sha = tag.get("commit", {}).get("sha", "")
        commit_url = tag.get("commit", {}).get("url", "")
        created_at, notes = "", ""
        if commit_url:
            try:
                cdata = await asyncio.to_thread(_get_json, commit_url, 5)
                created_at = cdata.get("commit", {}).get("author", {}).get("date", "")
                notes = cdata.get("commit", {}).get("message", "")[:200]
            except Exception:
                pass
        return {
            "id": f"gh:{tag_name}",
            "version": version,
            "filename": "",
            "notes": notes,
            "channel": "github",
            "file_size": 0,
            "created_at": created_at,
            "is_latest": False,
            "source": "github_tag",
            "commit_short": commit_sha[:7],
            "author": "",
            "branch": "main",
        }

    try:
        recs = list(await asyncio.gather(*[_one(t) for t in tags_data]))
        _gh_hist_cache["data"] = recs
        _gh_hist_cache["ts"] = _t.time()
        return recs
    finally:
        _gh_hist_cache["loading"] = False


async def _managed_history() -> list:
    """Instalacion con licencia: versiones publicadas en el repo publico de releases.
    Reutiliza la consulta del buscador de actualizaciones (no gasta consultas extra)."""
    if time.time() - _managed_release_cache.get("list_ts", 0) > 600:
        await _find_managed_release()
    out = []
    for rel in _managed_release_cache.get("list") or []:
        if rel.get("draft") or rel.get("prerelease"):
            continue
        v = (rel.get("tag_name") or "").lstrip("v")
        if not v:
            continue
        mine = next((a for a in rel.get("assets") or [] if _managed_asset_ok(a.get("name"))), None)
        out.append({
            "id": rel.get("tag_name"), "version": v, "filename": (mine or {}).get("name", ""),
            "notes": "" if (rel.get("name") or "").replace("Cinema Reservas", "").strip().lstrip("v") == v
                     else (rel.get("name") or "").replace("Cinema Reservas", "").strip(),
            "channel": "stable", "file_size": (mine or {}).get("size", 0),
            "created_at": rel.get("published_at") or rel.get("created_at") or "",
            "is_latest": v == _local_version, "source": "release", "url": rel.get("html_url", ""),
            "body": (rel.get("body") or "")[:4000],            # novedades de esa versión (texto)
        })
    if not any(r["is_latest"] for r in out):
        out.append({"id": "local", "version": _local_version, "filename": "", "notes": "Instalada en este equipo",
                    "channel": "stable", "file_size": 0, "created_at": "", "is_latest": True,
                    "source": "release", "url": "", "body": ""})
    out.sort(key=lambda r: _version_tuple(r["version"]), reverse=True)
    return out


@api_router.get("/updates/history")
async def get_update_history_local():
    """Historial de versiones (local + tags de GitHub). Respuesta INMEDIATA:
    los registros locales se devuelven al instante y los tags de GitHub se
    cachean (5 min) y se refrescan en segundo plano, sin bloquear nunca."""
    if _is_managed_install():
        return await _managed_history()
    # 1) Registros locales
    cursor = db.app_updates.find({}, sort=[("created_at", -1)])
    docs = await cursor.to_list(200)
    local_records = [{
        "id": str(d["_id"]),
        "version": d.get("version", "?"),
        "filename": d.get("filename", ""),
        "notes": d.get("notes", ""),
        "channel": d.get("channel", "stable"),
        "file_size": d.get("file_size", 0),
        "created_at": d.get("created_at", ""),
        "is_latest": d.get("is_latest", False),
        "source": d.get("source", "package"),
        "commit_short": d.get("commit_short", ""),
        "author": d.get("author", ""),
        "branch": d.get("branch", ""),
    } for d in docs]

    # 2) Tags de GitHub — desde caché; refresco en segundo plano si hace falta
    cfg = await _get_github_cfg()
    repo_url = cfg.get("repo_url", "")
    token = cfg.get("token", "")
    owner, repo = _parse_github_url(repo_url)
    if owner and repo:
        if _gh_hist_fresh():
            github_records = _gh_hist_cache["data"] or []
        else:
            if not _gh_hist_cache["loading"]:
                asyncio.create_task(_fetch_gh_tag_records_local(owner, repo, token))
            github_records = _gh_hist_cache["data"] or []
        seen_versions = {r["version"] for r in local_records}
        for gr in github_records:
            if gr["version"] not in seen_versions:
                local_records.append(gr)
                seen_versions.add(gr["version"])

    # 3) Ordenar por created_at descendente y marcar la primera como is_latest
    local_records.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    if local_records:
        for r in local_records:
            r["is_latest"] = False
        local_records[0]["is_latest"] = True

    return local_records


@api_router.get("/updates/download/{update_id}")
async def download_update_local(update_id: str):
    try:
        oid = ObjectId(update_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    doc = await db.app_updates.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Actualización no encontrada")
    file_path = UPDATES_DIR / doc["stored_name"]
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")

    def iter_file():
        with open(file_path, "rb") as f:
            while chunk := f.read(1024 * 1024):
                yield chunk

    return StreamingResponse(iter_file(), media_type="application/octet-stream",
                             headers={"Content-Disposition": f'attachment; filename="{doc["filename"]}"'})


@api_router.put("/updates/{update_id}/set-latest")
async def set_latest_update_local(update_id: str):
    try:
        oid = ObjectId(update_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    await db.app_updates.update_many({}, {"$set": {"is_latest": False}})
    result = await db.app_updates.update_one({"_id": oid}, {"$set": {"is_latest": True}})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="No encontrado")
    return {"message": "Versión marcada como activa"}


@api_router.delete("/updates/{update_id}")
async def delete_update_local(update_id: str):
    try:
        oid = ObjectId(update_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    doc = await db.app_updates.find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="No encontrado")
    file_path = UPDATES_DIR / doc["stored_name"]
    if file_path.exists():
        file_path.unlink()
    await db.app_updates.delete_one({"_id": oid})
    if doc.get("is_latest"):
        newer = await db.app_updates.find_one({}, sort=[("created_at", -1)])
        if newer:
            await db.app_updates.update_one({"_id": newer["_id"]}, {"$set": {"is_latest": True}})
    return {"message": "Actualización eliminada"}


@api_router.get("/updates/check-remote")
async def check_remote_update(url: str, current_version: str = "0.0.0"):
    """Check a remote server for updates. Used by Desktop App."""
    import httpx
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{url.rstrip('/')}/api/updates/latest")
            if r.status_code == 404:
                return {"has_update": False, "message": "No hay actualizaciones en el servidor remoto"}
            r.raise_for_status()
            remote = r.json()
            has_update = remote["version"] != current_version
            return {
                "has_update": has_update,
                "remote_version": remote["version"],
                "current_version": current_version,
                "filename": remote["filename"],
                "notes": remote.get("notes", ""),
                "file_size": remote.get("file_size", 0),
                "download_url": f"{url.rstrip('/')}/api/updates/download/{remote['id']}",
            }
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo conectar al servidor: {str(e)}")


# ═══════════════════════════════════════════════════════════════════════════
#  Endpoints extra para paridad con la web (evitan pantallas en blanco por 404).
#  La app de escritorio es INDEPENDIENTE: GitHub es solo informativo, las
#  integraciones que requieren nube devuelven respuestas controladas.
# ═══════════════════════════════════════════════════════════════════════════

async def _get_github_cfg() -> dict:
    doc = await db.app_settings.find_one({}, {"github_config": 1}) or {}
    cfg = doc.get("github_config") or {}
    if not cfg.get("repo_url"):
        cfg = {"repo_url": DEFAULT_GITHUB_REPO, "branch": DEFAULT_GITHUB_BRANCH}
    return cfg


def _parse_github_url(url: str):
    if not url:
        return None, None
    m = re.match(r"^https?://github\.com/([^/]+)/([^/.]+?)(?:\.git)?/?$", url.strip())
    return (m.group(1), m.group(2)) if m else (None, None)


@api_router.get("/github/config")
async def get_github_config():
    cfg = await _get_github_cfg()
    repo_url = cfg.get("repo_url") or DEFAULT_GITHUB_REPO
    return {
        "repo_url": repo_url,
        "has_token": bool(cfg.get("token")),
        "last_commit_sha": cfg.get("last_commit_sha", ""),
        "last_check_at": cfg.get("last_check_at", ""),
        "branch": cfg.get("branch", DEFAULT_GITHUB_BRANCH),
        "is_configured": True,
        "is_desktop": True,
        "suggested_repo": DEFAULT_GITHUB_REPO,
        # instalacion con licencia: se actualiza desde el repo publico de releases
        "managed": _is_managed_install(),
        "local_version": _local_version,
    }


@api_router.post("/github/config")
async def save_github_config(payload: dict = Body(...)):
    repo_url = (payload.get("repo_url") or "").strip() or DEFAULT_GITHUB_REPO
    branch = (payload.get("branch") or DEFAULT_GITHUB_BRANCH).strip()
    owner, _ = _parse_github_url(repo_url)
    if not owner:
        raise HTTPException(status_code=400, detail="URL de GitHub inválida. Formato: https://github.com/usuario/repo")
    update = {"github_config.repo_url": repo_url, "github_config.branch": branch}
    token = (payload.get("token") or "").strip()
    if token:
        update["github_config.token"] = token
    elif payload.get("clear_token"):
        update["github_config.token"] = ""
    await db.app_settings.update_one({}, {"$set": update}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"success": True, "repo_url": repo_url, "branch": branch}


@api_router.get("/github/check-updates")
async def check_github_updates():
    """Solo informativo en escritorio: revisa si hay commits nuevos en el repo."""
    import httpx
    if _is_managed_install():                 # instalador con licencia: releases publicas
        rel = await _find_managed_release(fresh=True)     # boton "Buscar actualizacion"
        v = rel.get("version", "")
        has = bool(v) and _is_newer(v, _local_version)
        # remote_sha = "v<version>": la ventana de aviso solo aparece si trae un identificador
        # (antes iba vacio y el aviso automatico nunca salia en los programas instalados)
        tag = ("v" + v) if has else ""
        return {
            "has_updates": has, "is_desktop": True, "remote_sha": tag, "remote_sha_short": tag,
            "local_sha": "", "local_sha_short": "", "local_version": _local_version,
            "remote_version": v, "branch": "releases", "commits_ahead": 1 if has else 0,
            "commits": ([{"sha": "v" + v, "full_sha": "", "message": "Cinema Reservas v%s" % v,
                          "author": "Cinema Productions", "date": "", "url": rel.get("page", "")}]
                        if has else []),
            "repo_url": MANAGED_UPDATE_REPO,
        }
    cfg = await _get_github_cfg()
    repo_url = cfg.get("repo_url") or DEFAULT_GITHUB_REPO
    branch = cfg.get("branch") or DEFAULT_GITHUB_BRANCH
    owner, repo = _parse_github_url(repo_url)
    if not owner:
        raise HTTPException(status_code=400, detail="URL de GitHub inválida")
    headers = {"Accept": "application/vnd.github+json"}
    if cfg.get("token"):
        headers["Authorization"] = f"Bearer {cfg['token']}"

    # Ejecutar en paralelo el fetch de commits y version.txt para responder rápido
    async def _fetch_commits():
        async with httpx.AsyncClient(timeout=6) as http:
            return await http.get(
                f"https://api.github.com/repos/{owner}/{repo}/commits",
                headers=headers, params={"sha": branch, "per_page": 10},
            )

    async def _fetch_ver():
        try:
            gh = await _fetch_github_version()
            return gh.get("version", "") or ""
        except Exception as e:
            logger.warning(f"No se pudo leer remote_version en check-updates: {e}")
            return ""

    try:
        r, remote_version = await asyncio.gather(_fetch_commits(), _fetch_ver())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Sin conexión a GitHub: {e}")
    if r.status_code == 404:
        raise HTTPException(status_code=404, detail="Repositorio no encontrado (¿privado y sin token?)")
    if r.status_code != 200:
        raise HTTPException(status_code=502, detail=f"GitHub respondió {r.status_code}")
    commits = r.json() or []
    remote_sha = commits[0]["sha"] if commits else ""
    last_seen = cfg.get("last_commit_sha", "")

    # Decisión de "hay actualizaciones":
    # Las releases se distribuyen por TAG (v1.0.x) y cada .exe embebe su version.txt.
    # La fuente de verdad es version.txt del repo: solo hay update real cuando la
    # versión remota es MAYOR que la local. El SHA de main NO se usa como criterio
    # porque cambia con commits que no bumpean versión (auto-commits, docs, CI,
    # cambios en workflows…) y provocaba el falso positivo "Nueva versión v1.0.14"
    # cuando el usuario ya tenía v1.0.14 instalada.
    # Solo cae al SHA como fallback cuando no hay información de versión.
    sha_differs = bool(remote_sha) and remote_sha != last_seen
    if remote_version and _local_version:
        has_updates = _is_newer(remote_version, _local_version)
    else:
        has_updates = sha_differs

    new_commits = [{
        "sha": c["sha"][:7],
        "full_sha": c["sha"],
        "message": (c.get("commit", {}).get("message") or "").split("\n")[0][:200],
        "author": c.get("commit", {}).get("author", {}).get("name", "?"),
        "date": c.get("commit", {}).get("author", {}).get("date", ""),
        "url": c.get("html_url", ""),
    } for c in commits[:5]]

    # Persistir estado. SOLO sincronizamos last_commit_sha con el remoto cuando
    # de verdad NO hay update (mismo SHA que el aplicado). Si hay update pendiente,
    # NO se sobrescribe last_commit_sha para no "enterrar" los commits pendientes.
    set_fields = {
        "github_config.last_check_at": datetime.now(timezone.utc).isoformat(),
        "github_config.last_remote_sha": remote_sha,
    }
    if not has_updates and remote_sha and not sha_differs:
        set_fields["github_config.last_commit_sha"] = remote_sha
    await db.app_settings.update_one({}, {"$set": set_fields}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())

    return {
        "has_updates": has_updates,
        "is_desktop": True,
        "remote_sha": remote_sha,
        "remote_sha_short": remote_sha[:7],
        "local_sha": last_seen,
        "local_sha_short": last_seen[:7] if last_seen else "",
        "local_version": _local_version,
        "remote_version": remote_version,
        "branch": branch,
        "commits_ahead": len(new_commits) if has_updates else 0,
        "commits": new_commits,
        "repo_url": repo_url,
    }


@api_router.post("/github/apply-update")
async def apply_github_update(payload: dict = Body(default={})):
    """AUTO-UPDATE desde GitHub: descarga los archivos actualizados del repositorio
    y los aplica sobre la instalación actual, sin intervención manual.

    Funcionamiento:
    1. Localiza la carpeta del ejecutable actual.
    2. Descarga el tarball del repositorio desde GitHub API.
    3. Descomprime en temp dir.
    4. Copia backend/*, frontend/build/*, y archivos raíz sobre la instalación,
       PRESERVANDO .env, cinema_data.json, backups/ y uploads/.
    5. Actualiza last_commit_sha en la BD.
    6. Programa reinicio del proceso (o solo copia si dry_run=true).
    """
    import sys, subprocess, tarfile, shutil, tempfile, threading, time
    import urllib.request

    dry_run = bool(payload.get("dry_run", False))

    cfg = await _get_github_cfg()
    repo_url = cfg.get("repo_url", "")
    branch = cfg.get("branch", "main")
    token = cfg.get("token", "")

    if not repo_url:
        raise HTTPException(status_code=400, detail="Sin repositorio de GitHub configurado")

    owner, repo = _parse_github_url(repo_url)
    if not owner:
        raise HTTPException(status_code=400, detail=f"URL de GitHub inválida: {repo_url}")

    # Binario compilado (.exe / ejecutable): NO se puede actualizar copiando
    # código fuente encima (el código vive dentro del binario, así que "no
    # recibe la actualización" y la instalación queda inconsistente). Se
    # descarga y reemplaza el binario desde GitHub Releases.
    # Instalacion gestionada por el instalador (licencia): se descarga y abre el
    # instalador nuevo del repo publico de releases (no se toca app.py ni la licencia).
    if _is_managed_install():
        return await _apply_managed_update(force=bool(payload.get("force", False)), dry_run=dry_run)

    if getattr(sys, 'frozen', False):
        return await _apply_binary_update_frozen(
            dry_run=dry_run, force=bool(payload.get("force", False)))

    # 1) Detectar carpeta de instalación
    if getattr(sys, 'frozen', False):
        install_dir = Path(sys.executable).resolve().parent
    else:
        install_dir = Path(__file__).resolve().parent

    tmp_dir = Path(tempfile.mkdtemp(prefix="cp_gh_update_"))

    try:
        # 2) Descargar tarball desde GitHub API (respeta rama)
        api_url = f"https://api.github.com/repos/{owner}/{repo}/tarball/{branch}"
        req = urllib.request.Request(api_url, headers={
            "User-Agent": "cinema-productions-updater",
            "Accept": "application/vnd.github+json",
        })
        if token:
            req.add_header("Authorization", f"Bearer {token}")

        tar_path = tmp_dir / "repo.tar.gz"
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                tar_path.write_bytes(resp.read())
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Descarga desde GitHub falló: {e}")

        # 3) Extraer
        extract_dir = tmp_dir / "extracted"
        extract_dir.mkdir()
        with tarfile.open(str(tar_path), "r:gz") as tar:
            tar.extractall(str(extract_dir))

        # GitHub tarball crea una única carpeta owner-repo-sha/
        subdirs = [d for d in extract_dir.iterdir() if d.is_dir()]
        if not subdirs:
            raise HTTPException(status_code=500, detail="Tarball vacío o corrupto")
        src_root = subdirs[0]

        # 4) Aplicar sobre la instalación.
        # IMPORTANTE: la instalación de escritorio tiene layout PLANO:
        #   install_dir/app.py   (= backend/standalone_app.py del repo)
        #   install_dir/build/   (= frontend/build/ del repo — UI que se sirve)
        #   install_dir/<archivos raíz>
        # El repo es ANIDADO (backend/, frontend/), así que hay que REMAPEAR,
        # no copiar tal cual (ese era el bug: caía en frontend/build y backend/).
        preserve = {".env", "cinema_data.json", "ubicacion_datos.json", "cinema_data.json.bak", "backups", "uploads", ".db_override"}
        copied = 0
        skipped_preserve = 0

        def _copy_file(src_file, dst_file):
            nonlocal copied
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src_file), str(dst_file))
            copied += 1

        # 4a) UI compilada: raíz/build (versión PC) o frontend/build -> install_dir/build/*
        repo_build = src_root / "build"
        if not (repo_build / "index.html").exists():
            repo_build = src_root / "frontend" / "build"
        if repo_build.exists() and (repo_build / "index.html").exists():
            dst_build = install_dir / "build"
            if dst_build.exists():
                shutil.rmtree(str(dst_build), ignore_errors=True)
            shutil.copytree(str(repo_build), str(dst_build))
            copied += sum(1 for f in dst_build.rglob("*") if f.is_file())

        # 4b) Backend: raíz/app.py (versión PC) o backend/standalone_app.py -> install_dir/app.py
        repo_app = src_root / "app.py"
        if not repo_app.exists():
            repo_app = src_root / "backend" / "standalone_app.py"
        if repo_app.exists():
            _copy_file(repo_app, install_dir / "app.py")
        # Otros módulos .py del backend (por si app.py los importa) -> raíz
        repo_backend = src_root / "backend"
        if repo_backend.exists():
            for pyf in repo_backend.glob("*.py"):
                if pyf.name in {"standalone_app.py", "server.py"}:
                    continue
                _copy_file(pyf, install_dir / pyf.name)

        # 4c) Archivos raíz del repo (version.txt, README, etc.) -> install_dir
        _skip_root = {".git", "node_modules", "__pycache__", ".cache", "backend",
                      "frontend", "memory", "tests", "test_reports", ".emergent"}
        for item in src_root.iterdir():
            if item.name in preserve:
                skipped_preserve += 1
                continue
            if item.name in _skip_root:
                continue
            if item.is_file():
                _copy_file(item, install_dir / item.name)


        # 5) Guardar SHA aplicado
        remote_sha = cfg.get("last_remote_sha", "")
        if remote_sha:
            await db.app_settings.update_one(
                {}, {"$set": {"github_config.last_commit_sha": remote_sha}}, upsert=True)
            if _using_embedded:
                await _save_embedded_data()

        # 6) Reiniciar (o no, si dry_run)
        if dry_run:
            shutil.rmtree(str(tmp_dir), ignore_errors=True)
            return {
                "success": True, "is_desktop": True, "restarted": False, "dry_run": True,
                "files_updated": copied, "files_preserved": skipped_preserve,
                "install_dir": str(install_dir),
                "message": f"DRY RUN — {copied} archivos actualizados, {skipped_preserve} preservados",
            }

        def _restart_process():
            time.sleep(2)
            try:
                shutil.rmtree(str(tmp_dir), ignore_errors=True)
            except Exception:
                pass
            try:
                if getattr(sys, 'frozen', False):
                    subprocess.Popen([str(sys.executable)], cwd=str(install_dir))
                else:
                    launcher = install_dir / "launcher.pyw"
                    if launcher.exists():
                        subprocess.Popen([sys.executable, str(launcher)], cwd=str(install_dir))
                    else:
                        subprocess.Popen([sys.executable, str(install_dir / "app.py")], cwd=str(install_dir))
                os._exit(0)
            except Exception as e:
                logger.error(f"Restart failed: {e}")

        threading.Thread(target=_restart_process, daemon=True).start()

        return {
            "success": True, "is_desktop": True, "restarted": True,
            "files_updated": copied, "files_preserved": skipped_preserve,
            "install_dir": str(install_dir),
            "message": f"✓ Actualización aplicada — {copied} archivos actualizados. La app se reiniciará en 2 segundos.",
        }
    except HTTPException:
        try: shutil.rmtree(str(tmp_dir), ignore_errors=True)
        except Exception: pass
        raise
    except Exception as e:
        try: shutil.rmtree(str(tmp_dir), ignore_errors=True)
        except Exception: pass
        raise HTTPException(status_code=500, detail=f"Error inesperado al aplicar update: {type(e).__name__}: {e}")


# ─── GitHub: conectar cuenta / push (paridad con la nube) ─────────────────────
# En escritorio la cuenta de GitHub sirve para AUTENTICAR la descarga de
# actualizaciones (repos privados / mayor rate limit). Validamos el token contra
# la API de GitHub y guardamos usuario/avatar. NO usamos `git` (puede no estar
# instalado en la PC del usuario).
@api_router.post("/github/connect")
async def github_connect(payload: dict = Body(...)):
    """Valida un Personal Access Token de GitHub y guarda la cuenta conectada."""
    import urllib.request, urllib.error, json as _json

    token = (payload.get("token") or "").strip()
    repo_url = (payload.get("repo_url") or DEFAULT_GITHUB_REPO).strip()
    branch = (payload.get("branch") or DEFAULT_GITHUB_BRANCH).strip()

    if not token:
        raise HTTPException(status_code=400, detail="Token requerido. Crea uno en https://github.com/settings/tokens con scope 'repo'.")

    try:
        req = urllib.request.Request(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "cinema-productions",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            user_data = _json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        detail = "Token inválido o expirado" if e.code == 401 else f"GitHub API error: {e.code}"
        raise HTTPException(status_code=400, detail=detail)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"No se pudo contactar GitHub: {e}")

    username = user_data.get("login", "")
    avatar = user_data.get("avatar_url", "")

    await db.app_settings.update_one(
        {},
        {"$set": {
            "github_config.token": token,
            "github_config.repo_url": repo_url,
            "github_config.branch": branch,
            "github_config.username": username,
            "github_config.avatar_url": avatar,
            "github_config.connected_at": datetime.now(timezone.utc).isoformat(),
        }},
        upsert=True,
    )
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())

    return {
        "success": True,
        "username": username,
        "avatar_url": avatar,
        "repo_url": repo_url,
        "branch": branch,
    }


@api_router.post("/github/disconnect")
async def github_disconnect():
    """Desconecta la cuenta de GitHub (borra token/usuario/avatar). Conserva repo_url."""
    await db.app_settings.update_one(
        {},
        {"$unset": {
            "github_config.token": "",
            "github_config.username": "",
            "github_config.avatar_url": "",
            "github_config.connected_at": "",
        }},
        upsert=True,
    )
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"success": True}


# ─────────────────────────────────────────────────────────────────────
# Push al repositorio DESDE EL .EXE (sin git binario)
#
# El .exe portable NO tiene `git.exe` disponible ni un checkout de trabajo.
# Publicamos los archivos que existen en la carpeta de instalación / bundle
# usando la GitHub Git Data API (blobs + tree + commit + ref). Es UN solo
# commit atómico con todos los archivos, sin dependencias externas.
#
# Alcance: archivos que el .exe SÍ tiene localmente (version.txt, temas,
# config, backups exportados). NO se suben backend/ ni frontend/ porque el
# .exe no carga sus fuentes — sólo el bundle empaquetado por PyInstaller.
# ─────────────────────────────────────────────────────────────────────
_desktop_push_state = {
    "status": "idle",          # idle | running | done | error
    "progress": 0,
    "message": "",
    "detail": "",
    "step": 0,
    "total_steps": 6,
    "started_at": None,
    "finished_at": None,
    "result": None,
    "error": None,
}


def _set_desktop_push(progress=None, message=None, status=None, step=None, detail=None):
    if progress is not None: _desktop_push_state["progress"] = int(progress)
    if message is not None:  _desktop_push_state["message"] = str(message)
    if status is not None:   _desktop_push_state["status"] = status
    if step is not None:     _desktop_push_state["step"] = int(step)
    if detail is not None:   _desktop_push_state["detail"] = str(detail)


def _iter_desktop_push_files():
    """Devuelve una lista de (repo_path, absolute_local_path) que el .exe
    puede subir al repositorio. Incluye SOLO archivos que existan localmente.

    Fuentes:
      · install_dir/version.txt   → repo:/version.txt
      · install_dir/themes/*.json → repo:/themes/*.json
      · install_dir/version.json  → repo:/version.json  (si algún día lo cachea)
      · install_dir/bootstrap.sh  → repo:/bootstrap.sh  (si el usuario lo tiene local)
      · install_dir/backups/*.json (config exportado) → repo:/backups/*.json
    """
    import sys as _sys
    exe_path = Path(_sys.executable)
    # Cuando corre con --onefile, sys.executable apunta al bootloader (.exe).
    # Los archivos externos que puede editar el usuario viven al lado del .exe.
    install_dir = exe_path.parent if exe_path.suffix.lower() == ".exe" else Path.cwd()

    candidates: list[tuple[str, Path]] = []
    # 1) version.txt / version.json
    for name in ("version.txt", "version.json", "bootstrap.sh"):
        p = install_dir / name
        if p.exists() and p.is_file() and p.stat().st_size < 2 * 1024 * 1024:
            candidates.append((name, p))
    # 2) themes/
    tdir = install_dir / "themes"
    if tdir.exists() and tdir.is_dir():
        for p in tdir.rglob("*"):
            if p.is_file() and p.suffix.lower() in {".json", ".css"} and p.stat().st_size < 1024 * 1024:
                rel = p.relative_to(install_dir).as_posix()
                candidates.append((rel, p))
    # 3) backups/ (archivos JSON pequeños)
    bdir = install_dir / "backups"
    if bdir.exists() and bdir.is_dir():
        for p in bdir.rglob("*.json"):
            if p.is_file() and p.stat().st_size < 2 * 1024 * 1024:
                rel = p.relative_to(install_dir).as_posix()
                candidates.append((rel, p))
    return candidates


async def _do_desktop_push(payload: dict):
    """Ejecuta el push vía GitHub API. Actualiza `_desktop_push_state` en vivo."""
    import base64
    import httpx
    _desktop_push_state["result"] = None
    _desktop_push_state["error"] = None
    _desktop_push_state["started_at"] = datetime.now(timezone.utc).isoformat()
    _desktop_push_state["finished_at"] = None
    _set_desktop_push(progress=2, message="Verificando credenciales…", status="running", step=1,
                      detail="Leyendo configuración de GitHub")

    try:
        cfg = await _get_github_cfg()
        token = (cfg.get("token") or "").strip()
        repo_url = (cfg.get("repo_url") or "").strip()
        branch = (cfg.get("branch") or DEFAULT_GITHUB_BRANCH).strip()
        owner, repo = _parse_github_url(repo_url)
        if not token or not owner or not repo:
            raise RuntimeError("Falta token o repositorio configurado. Conéctate primero en GitHub → Conectar cuenta.")

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "cinema-productions-desktop",
        }
        message = (payload.get("message") or f"Cambios desde la app de escritorio — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}").strip()

        files = _iter_desktop_push_files()
        if not files:
            _set_desktop_push(progress=100, message="No hay archivos locales para subir.",
                              status="done", step=6, detail="Nada que publicar")
            _desktop_push_state["result"] = {"success": True, "nothing_to_commit": True,
                                              "message": "El .exe no tiene archivos locales editables."}
            _desktop_push_state["finished_at"] = datetime.now(timezone.utc).isoformat()
            return

        _set_desktop_push(progress=15, message=f"Preparando {len(files)} archivo(s)…", step=2,
                          detail="Codificando en base64 para la API de GitHub")

        base = f"https://api.github.com/repos/{owner}/{repo}"
        async with httpx.AsyncClient(timeout=45, headers=headers) as http:
            # 1) Obtener SHA de la rama y del último commit
            r = await http.get(f"{base}/git/ref/heads/{branch}")
            if r.status_code == 404:
                # rama no existe: usar la rama por defecto del repo
                rr = await http.get(base)
                default_branch = (rr.json() or {}).get("default_branch") if rr.status_code == 200 else None
                if not default_branch:
                    raise RuntimeError(f"Rama '{branch}' no existe y no se pudo determinar la rama por defecto.")
                branch = default_branch
                r = await http.get(f"{base}/git/ref/heads/{branch}")
            if r.status_code != 200:
                raise RuntimeError(f"No se pudo leer la rama '{branch}': HTTP {r.status_code}")
            ref_sha = r.json()["object"]["sha"]

            rc = await http.get(f"{base}/git/commits/{ref_sha}")
            if rc.status_code != 200:
                raise RuntimeError(f"No se pudo leer el commit base: HTTP {rc.status_code}")
            base_tree_sha = rc.json()["tree"]["sha"]

            # 2) Crear blobs
            _set_desktop_push(progress=30, message="Subiendo archivos a GitHub…", step=3,
                              detail=f"Creando {len(files)} blob(s)")
            tree_entries = []
            for i, (rel, local) in enumerate(files):
                try:
                    data = local.read_bytes()
                except Exception as e:
                    logger.warning(f"[desktop-push] no se pudo leer {local}: {e}")
                    continue
                b64 = base64.b64encode(data).decode("ascii")
                rb = await http.post(f"{base}/git/blobs", json={"content": b64, "encoding": "base64"})
                if rb.status_code not in (200, 201):
                    raise RuntimeError(f"Fallo blob {rel}: HTTP {rb.status_code} · {rb.text[:200]}")
                tree_entries.append({
                    "path": rel,
                    "mode": "100755" if rel.endswith(".sh") else "100644",
                    "type": "blob",
                    "sha": rb.json()["sha"],
                })
                pct = 30 + int(40 * (i + 1) / max(1, len(files)))
                _set_desktop_push(progress=pct, detail=f"blob {i+1}/{len(files)} · {rel}")

            if not tree_entries:
                raise RuntimeError("Ningún archivo pudo prepararse para el commit.")

            # 3) Crear tree (base_tree preserva el resto del repo)
            _set_desktop_push(progress=75, message="Ensamblando árbol de archivos…", step=4)
            rt = await http.post(f"{base}/git/trees",
                                  json={"base_tree": base_tree_sha, "tree": tree_entries})
            if rt.status_code not in (200, 201):
                raise RuntimeError(f"Fallo create tree: HTTP {rt.status_code} · {rt.text[:200]}")
            new_tree_sha = rt.json()["sha"]

            # 4) Crear commit
            _set_desktop_push(progress=85, message="Creando commit…", step=5,
                              detail=f"{len(tree_entries)} archivo(s)")
            commit_msg = f"{message}\n\n[desktop app] [skip ci]"
            rcc = await http.post(f"{base}/git/commits",
                                  json={"message": commit_msg, "tree": new_tree_sha, "parents": [ref_sha]})
            if rcc.status_code not in (200, 201):
                raise RuntimeError(f"Fallo create commit: HTTP {rcc.status_code} · {rcc.text[:200]}")
            new_commit_sha = rcc.json()["sha"]

            # 5) Actualizar la ref de la rama
            _set_desktop_push(progress=95, message="Publicando en la rama…", step=6,
                              detail=f"origin/{branch}")
            ru = await http.patch(f"{base}/git/refs/heads/{branch}",
                                   json={"sha": new_commit_sha, "force": False})
            if ru.status_code not in (200, 201):
                raise RuntimeError(f"Fallo update ref: HTTP {ru.status_code} · {ru.text[:200]}")

        _set_desktop_push(progress=100, message="¡Cambios publicados en GitHub!", status="done",
                          step=6, detail=f"commit {new_commit_sha[:7]} · {len(tree_entries)} archivo(s)")
        _desktop_push_state["result"] = {
            "success": True,
            "nothing_to_commit": False,
            "commit_sha": new_commit_sha,
            "commit_short": new_commit_sha[:7],
            "branch": branch,
            "files_changed": len(tree_entries),
            "repo_url": repo_url,
            "via": "github_api",
        }
        _desktop_push_state["finished_at"] = datetime.now(timezone.utc).isoformat()

        # Persistir metadatos del último push
        try:
            await db.app_settings.update_one(
                {},
                {"$set": {
                    "github_config.last_commit_sha": new_commit_sha,
                    "github_config.last_push_at": datetime.now(timezone.utc).isoformat(),
                    "github_config.last_push_message": message,
                    "github_config.last_push_files": len(tree_entries),
                }},
                upsert=True,
            )
        except Exception:
            pass
    except Exception as e:
        logger.warning(f"[desktop-push] falló: {e}")
        _set_desktop_push(progress=0, message=f"Error: {e}", status="error")
        _desktop_push_state["error"] = str(e)[:400]
        _desktop_push_state["finished_at"] = datetime.now(timezone.utc).isoformat()


@api_router.post("/github/push-all")
async def github_push_all(payload: dict = Body(default={})):
    """Publica los archivos LOCALES del .exe al repositorio vía GitHub API.

    A diferencia del server web (que clona con `git`), aquí usamos la Git
    Data API para no depender de un binario `git` en la PC del usuario.
    Sube: version.txt, version.json, bootstrap.sh (si existe), themes/, backups/.
    """
    if _desktop_push_state.get("status") == "running":
        return {
            "status": "already_running",
            "message": "Ya hay un push en curso.",
            "progress": _desktop_push_state.get("progress", 0),
        }
    cfg = await _get_github_cfg()
    if not (cfg.get("token") or "").strip():
        raise HTTPException(status_code=400,
                            detail="Sin cuenta conectada. Usa 'Conectar con GitHub' primero.")

    _desktop_push_state["result"] = None
    _desktop_push_state["error"] = None
    _set_desktop_push(progress=1, message="En cola…", status="running", step=0,
                      detail="Preparando push desde la app de escritorio")
    asyncio.create_task(_do_desktop_push(payload))
    return {"status": "started",
            "message": "Push iniciado. Sigue el progreso en /github/push-status."}


@api_router.get("/github/push-status")
async def github_push_status():
    """Estado del push en curso (o el último resultado)."""
    return {
        **_desktop_push_state,
        "is_desktop": True,
    }


# ─── Metas (Goals) ────────────────────────────────────────

class MetaUpsert(BaseModel):
    year: int
    month: Optional[int] = None  # 1-12 or None for annual
    type: str  # "ventas" | "ganancias" | "gastos"
    amount: float


@api_router.get("/metas")
async def get_metas(year: int, type: str):
    if type not in ("ventas", "ganancias", "gastos"):
        raise HTTPException(status_code=400, detail="type inválido")
    cursor = db.metas.find({"year": year, "type": type}, {"_id": 0})
    goals = await cursor.to_list(200)
    return {"year": year, "type": type, "goals": goals}


@api_router.put("/metas")
async def upsert_meta(meta: MetaUpsert):
    if meta.type not in ("ventas", "ganancias", "gastos"):
        raise HTTPException(status_code=400, detail="type inválido")
    key = {"year": meta.year, "type": meta.type, "month": meta.month}
    payload = {
        **key,
        "amount": float(meta.amount or 0),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.metas.update_one(
        key,
        {"$set": payload, "$setOnInsert": {"id": str(uuid.uuid4())}},
        upsert=True,
    )
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"ok": True, **payload}


@api_router.delete("/metas")
async def delete_meta(year: int, type: str, month: Optional[int] = None):
    await db.metas.delete_one({"year": year, "type": type, "month": month})
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"ok": True}


@api_router.get("/metas/progress")
async def metas_progress(year: int, type: str):
    """Return per-month actual values + goals + reached flags."""
    if type not in ("ventas", "ganancias", "gastos"):
        raise HTTPException(status_code=400, detail="type inválido")

    # Fetch reservations for that year (event_date is 'YYYY-MM-DD' string)
    start = f"{year}-01-01"
    end = f"{year}-12-31"
    cursor = db.reservations.find(
        {"status": {"$nin": ["Cancelado"]}, "event_date": {"$gte": start, "$lte": end}},
        {"total_amount": 1, "event_date": 1, "assigned_partners": 1, "_id": 0},
    )
    docs = await cursor.to_list(20000)

    # Aggregate by month
    monthly = {m: {"ventas": 0.0, "gastos": 0.0} for m in range(1, 13)}
    for d in docs:
        ed = d.get("event_date") or ""
        try:
            m = int(ed.split("-")[1])
        except Exception:
            continue
        if m < 1 or m > 12:
            continue
        monthly[m]["ventas"] += float(d.get("total_amount") or 0)
        for p in (d.get("assigned_partners") or []):
            monthly[m]["gastos"] += float(p.get("payment") or 0)

    # Fetch goals for year+type
    goal_cursor = db.metas.find({"year": year, "type": type}, {"_id": 0})
    goal_docs = await goal_cursor.to_list(200)
    goal_by_month = {}
    annual_goal = 0.0
    for g in goal_docs:
        if g.get("month") is None:
            annual_goal = float(g.get("amount") or 0)
        else:
            goal_by_month[int(g["month"])] = float(g.get("amount") or 0)

    def actual_for(m):
        v = monthly[m]
        if type == "ventas":
            return round(v["ventas"], 2)
        if type == "gastos":
            return round(v["gastos"], 2)
        # ganancias
        return round(v["ventas"] - v["gastos"], 2)

    months_out = []
    annual_actual = 0.0
    # Meta mensual derivada de la anual (ventas/ganancias). En gastos NO se auto-deriva.
    auto_monthly = 0.0
    if type != "gastos" and annual_goal > 0:
        auto_monthly = round(annual_goal / 12.0, 2)

    for m in range(1, 13):
        act = actual_for(m)
        annual_actual += act
        custom = goal_by_month.get(m)
        is_custom = custom is not None
        if is_custom:
            goal = float(custom)
        else:
            goal = auto_monthly
        pct = (act / goal * 100) if goal > 0 else 0.0
        months_out.append({
            "month": m,
            "actual": round(act, 2),
            "goal": round(goal, 2),
            "percent": round(pct, 2),
            "reached": goal > 0 and act >= goal,
            "is_custom": is_custom,
            "is_auto": (not is_custom) and goal > 0,
        })

    ann_pct = (annual_actual / annual_goal * 100) if annual_goal > 0 else 0.0
    return {
        "year": year,
        "type": type,
        "months": months_out,
        "annual_goal": round(annual_goal, 2),
        "annual_actual": round(annual_actual, 2),
        "annual_percent": round(ann_pct, 2),
        "annual_reached": annual_goal > 0 and annual_actual >= annual_goal,
        "auto_monthly": auto_monthly,
    }


# ─── Contexto para IA (local) ────────────────────────────────────────────────
@api_router.get("/ai-context")
async def get_ai_context():
    doc = await db.app_settings.find_one({}, {"ai_context": 1}) or {}
    ctx = doc.get("ai_context") or {}
    if not ctx.get("content"):
        return {"content": _DEFAULT_AI_CONTEXT, "updated_at": "", "is_default": True}
    return {"content": ctx.get("content", ""), "updated_at": ctx.get("updated_at", ""), "is_default": False}


@api_router.post("/ai-context")
async def save_ai_context(payload: dict = Body(...)):
    content = payload.get("content", "")
    if not isinstance(content, str):
        raise HTTPException(status_code=400, detail="content debe ser string")
    await db.app_settings.update_one(
        {}, {"$set": {"ai_context": {"content": content,
                                     "updated_at": datetime.now(timezone.utc).isoformat()}}}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"success": True, "updated_at": datetime.now(timezone.utc).isoformat()}


@api_router.post("/ai-context/reset")
async def reset_ai_context():
    await db.app_settings.update_one(
        {}, {"$set": {"ai_context": {"content": _DEFAULT_AI_CONTEXT,
                                     "updated_at": datetime.now(timezone.utc).isoformat()}}}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"success": True, "content": _DEFAULT_AI_CONTEXT}


# ─── Seguridad avanzada (config) ──────────────────────────────────────────────
@api_router.put("/security/advanced-config")
async def set_advanced_security_config(payload: dict = Body(...)):
    update = {}
    if "auto_lock_enabled" in payload:
        update["security_config.auto_lock_enabled"] = bool(payload["auto_lock_enabled"])
    if "auto_lock_minutes" in payload:
        m = int(payload["auto_lock_minutes"])
        if 1 <= m <= 120:
            update["security_config.auto_lock_minutes"] = m
    if "max_attempts" in payload:
        n = int(payload["max_attempts"])
        if 3 <= n <= 20:
            update["security_config.max_attempts"] = n
    if "lockout_seconds" in payload:
        s = int(payload["lockout_seconds"])
        if 10 <= s <= 3600:
            update["security_config.lockout_seconds"] = s
    if "protected_sections" in payload and isinstance(payload["protected_sections"], list):
        update["security_config.protected_sections"] = payload["protected_sections"]
    if update:
        await db.app_settings.update_one({}, {"$set": update}, upsert=True)
        if _using_embedded:
            asyncio.create_task(_save_embedded_data())
    return {"success": True, "updated_keys": list(update.keys())}


# ─── Contraseña del ZIP (cifrado AES-256 de backups) ──────────────────────────
# Paridad con la versión en la nube: el frontend compartido (SecuritySection)
# consume estos endpoints para ver/cambiar/restaurar la contraseña con la que se
# cifran los backups .zip. En escritorio el valor por defecto es 2868.
@api_router.get("/security/zip-password")
async def get_zip_password():
    """Devuelve la contraseña actual del ZIP (visible para el dueño de la app)."""
    doc = await db.app_settings.find_one({}, {"security_config": 1}) or {}
    cfg = doc.get("security_config") or {}
    pwd = cfg.get("zip_password") or DEFAULT_ZIP_PASSWORD_STANDALONE
    return {
        "password": pwd,
        "is_default": pwd == DEFAULT_ZIP_PASSWORD_STANDALONE,
        "enabled": bool(cfg.get("zip_password_enabled", True)),
    }


@api_router.post("/security/zip-password")
async def set_zip_password(payload: dict = Body(...)):
    """Cambia la contraseña usada al cifrar los backups .zip."""
    new_pwd = (payload.get("new_password") or "").strip()
    if len(new_pwd) < 3:
        raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 3 caracteres")
    if len(new_pwd) > 64:
        raise HTTPException(status_code=400, detail="La contraseña no puede exceder 64 caracteres")
    await db.app_settings.update_one(
        {},
        {"$set": {"security_config.zip_password": new_pwd}},
        upsert=True,
    )
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"success": True, "password": new_pwd}


@api_router.post("/security/zip-password/reset")
async def reset_zip_password():
    """Restaura la contraseña ZIP al valor de fábrica (2868)."""
    await db.app_settings.update_one(
        {},
        {"$set": {"security_config.zip_password": DEFAULT_ZIP_PASSWORD_STANDALONE}},
        upsert=True,
    )
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"success": True, "password": DEFAULT_ZIP_PASSWORD_STANDALONE}


# ─── Notificaciones (endpoints de prueba / pendientes) ────────────────────────
@api_router.get("/notifications/pending")
async def get_pending_notifications():
    settings_doc = await db.app_settings.find_one({}, {"_id": 0})
    periods = (settings_doc.get("reminder_periods") if settings_doc else None) or [3]
    days = max(periods) if periods else 3
    today = datetime.now(timezone.utc).date()
    end = (today + timedelta(days=days)).isoformat()
    cursor = db.reservations.find(
        {"event_date": {"$gte": today.isoformat(), "$lte": end}, "status": {"$nin": ["Cancelado", "Completado"]}},
        {"client_name": 1, "event_date": 1, "event_type": 1, "venue": 1, "_id": 1})
    docs = await cursor.to_list(100)
    return [doc_to_dict(d) for d in docs]


# ─── Recordatorios con notificación emergente del sistema (Windows / macOS) ───
# El servidor revisa cada 30 s qué recordatorios tocan y muestra un pop-up nativo.
# No depende del minuto exacto: si la app estaba cerrada a la hora del aviso, avisa
# en cuanto se abre. Cada aviso se registra en db.reminder_log para no repetirlo.
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
import notificador  # noqa: E402
notificador.set_data_dir(ROOT_DIR)

_reminder_state = {"last_check": "", "last_sent": [], "error": "", "sched_sig": None, "scheduled": 0}
_reminder_lock = asyncio.Lock()
_ACTIVE_FILTER = {"status": {"$nin": ["Cancelado", "Completado", "Cancelada", "Completada"]}}


def _reminder_now(settings: dict) -> datetime:
    """Hora local (sin zona) según la zona horaria de Ajustes, o la del equipo."""
    tzname = (settings or {}).get("timezone")
    if tzname:
        try:
            from zoneinfo import ZoneInfo
            return datetime.now(ZoneInfo(tzname)).replace(tzinfo=None)
        except Exception:
            pass
    return datetime.now()


def _parse_hhmm(v, default=None):
    try:
        h, m = str(v or "").strip()[:5].split(":")
        return int(h), int(m)
    except Exception:
        return default


def _reminder_periods(settings: dict) -> list:
    raw = settings.get("reminder_periods") or [settings.get("reminder_days", 3)]
    out = set()
    for p in raw if isinstance(raw, list) else [raw]:
        try:
            p = int(p)
            if 0 <= p <= 60:
                out.add(p)
        except Exception:
            pass
    return sorted(out) or [3]


def _when_text(days_left: int, ev_time: str) -> str:
    when = {0: "Hoy", 1: "Mañana", 2: "Pasado mañana"}.get(days_left, "En %d días" % days_left)
    return when + (" a las %s" % ev_time if ev_time else "")


def _reminder_plan(docs: list, settings: dict, now: datetime) -> tuple:
    """Devuelve (vencidos, proximos). Cada elemento: dict con key, at, title, lines, covers."""
    periods = _reminder_periods(settings)
    rh, rm = _parse_hhmm(settings.get("reminder_time"), (9, 0))
    try:
        hours_before = max(0, int(settings.get("reminder_hours_before") or 0))
    except Exception:
        hours_before = 0
    today = now.date()
    due, upcoming = [], []
    for d in docs:
        try:
            ev_date = datetime.strptime(str(d.get("event_date") or "")[:10], "%Y-%m-%d").date()
        except Exception:
            continue
        rid = str(d.get("_id") or d.get("id") or "")
        et = _parse_hhmm(d.get("event_time"))
        ev_dt = datetime.combine(ev_date, datetime.min.time()).replace(hour=et[0], minute=et[1]) if et else None
        if ev_dt and ev_dt <= now:
            continue                                  # ya empezó
        days_left = (ev_date - today).days
        if days_left < 0:
            continue
        name = (d.get("client_name") or "Cliente").strip()
        kind = (d.get("event_type") or "Evento").strip()
        ev_time = "%02d:%02d" % et if et else ""
        title = "%s · %s" % (kind, name)
        place = (d.get("venue") or "").strip()

        def item(key, at, lines, covers=None):
            return {"key": key, "at": at, "title": title, "lines": lines,
                    "covers": covers or [key], "event_date": ev_date.isoformat(), "days_left": days_left}

        # avisos por días de anticipación (a la hora diaria configurada)
        trig = []
        for p in periods:
            at = datetime.combine(ev_date - timedelta(days=p), datetime.min.time()).replace(hour=rh, minute=rm)
            key = "%s|%s|d%d" % (rid, ev_date.isoformat(), p)
            if at <= now:
                trig.append(key)                      # orden: el periodo más corto primero
            else:
                upcoming.append(item(key, at, [_when_text(p, ev_time) + (" · " + place if place else ""),
                                               "Recordatorio de evento"]))
        day_item = None
        if trig:                                      # solo el aviso más reciente; los anteriores
            lines = [_when_text(days_left, ev_time) + (" · " + place if place else ""),   # quedan cubiertos
                     "Recordatorio de evento"]
            day_item = item(trig[0], now, lines, trig)
        # aviso X horas antes (solo si la reserva tiene hora)
        if hours_before and ev_dt:
            at = ev_dt - timedelta(hours=hours_before)
            key = "%s|%s|h%d" % (rid, ev_date.isoformat(), hours_before)
            mins = int((ev_dt - now).total_seconds() // 60)
            left = ("Empieza en %d h %02d min" % (mins // 60, mins % 60)) if mins >= 60 else "Empieza en %d min" % max(mins, 0)
            if at <= now:
                h_item = item(key, now, [left + " (%s)" % ev_time + (" · " + place if place else ""),
                                         "Recordatorio de evento"])
                if day_item:                          # tocan los dos a la vez: un solo pop-up
                    h_item["covers"] = [key] + day_item["covers"]
                    h_item["also"] = day_item["key"]
                    day_item = None
                due.append(h_item)
            else:
                upcoming.append(item(key, at, ["Empieza en %d h (%s)" % (hours_before, ev_time)
                                               + (" · " + place if place else ""), "Recordatorio de evento"]))
        if day_item:
            due.append(day_item)
    upcoming.sort(key=lambda x: x["at"])
    return due, upcoming


async def _reminder_docs(now: datetime, settings: dict) -> list:
    periods = _reminder_periods(settings)
    end = (now.date() + timedelta(days=max(periods) + 45)).isoformat()   # +45: se programan en Windows
    q = {"event_date": {"$gte": now.date().isoformat(), "$lte": end}, **_ACTIVE_FILTER}
    return await db.reservations.find(
        q, {"client_name": 1, "event_type": 1, "event_date": 1, "event_time": 1, "venue": 1, "status": 1}
    ).to_list(None)


def _remote_channels(settings: dict) -> list:
    """Canales por internet activos y configurados (además del pop-up del equipo)."""
    out = []
    if settings.get("telegram_enabled") and settings.get("telegram_bot_token") and settings.get("telegram_chat_id"):
        out.append("telegram")
    if settings.get("ntfy_enabled") and (settings.get("ntfy_topic") or "").strip():
        out.append("ntfy")
    if settings.get("email_enabled") is not False and settings.get("resend_api_key") and settings.get("admin_email"):
        out.append("email")
    return out


async def _send_remote(settings: dict, channels: list, title: str, lines: list,
                       subject: str = "", icon: str = "🔔") -> dict:
    """Envía un aviso por Telegram / ntfy (celular) / correo. Devuelve {canal: ok|error}."""
    import httpx
    import html as _html
    body = "\n".join(l for l in lines if l)
    company = settings.get("company_name") or settings.get("resend_sender_name") or "Cinema Reservas"
    results: dict = {}
    async with httpx.AsyncClient(timeout=15) as c:
        for ch in channels:
            try:
                if ch == "telegram":
                    r = await c.post(
                        f"https://api.telegram.org/bot{settings['telegram_bot_token']}/sendMessage",
                        json={"chat_id": settings["telegram_chat_id"], "parse_mode": "HTML",
                              "text": f"{icon} <b>{_html.escape(title)}</b>\n{_html.escape(body)}"})
                    r.raise_for_status()
                elif ch == "ntfy":
                    # JSON: admite acentos y emojis (las cabeceras HTTP no)
                    r = await c.post("https://ntfy.sh/", json={
                        "topic": settings["ntfy_topic"].strip(), "title": title, "message": body or title,
                        "priority": 4, "tags": ["bell"]})
                    r.raise_for_status()
                elif ch == "email":
                    import resend as _resend
                    _resend.api_key = settings["resend_api_key"]
                    rows = "".join(f"<p style='margin:4px 0;color:#334155'>{_html.escape(l)}</p>" for l in lines if l)
                    await asyncio.to_thread(_resend.Emails.send, {
                        "from": f"{company} <onboarding@resend.dev>",
                        "to": [settings["admin_email"]],
                        "subject": subject or f"Recordatorio: {title}",
                        "html": (f"<div style='font-family:Segoe UI,Arial,sans-serif;padding:16px'>"
                                 f"<h2 style='margin:0 0 8px;color:#4f46e5'>{icon} {_html.escape(title)}</h2>{rows}"
                                 f"<p style='margin-top:16px;color:#94a3b8;font-size:12px'>Enviado por Cinema Reservas</p></div>"),
                    })
                results[ch] = "ok"
            except Exception as e:
                results[ch] = _friendly_channel_error(ch, e)
    return results


def _friendly_channel_error(ch: str, e: Exception) -> str:
    """Mensaje claro y SIN datos secretos (los errores de httpx incluyen la URL con el token)."""
    import httpx
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        if ch == "telegram":
            return {401: "el token del bot no es válido", 404: "el token del bot no es válido",
                    400: "el chat ID no es válido o no le has escrito al bot",
                    403: "el bot no puede escribirte: ábrelo en Telegram y pulsa Iniciar"}.get(code, f"error {code}")
        if ch == "ntfy":
            return {429: "demasiados envíos, prueba en un minuto"}.get(code, f"error {code} del servicio ntfy")
        return f"error {code}"
    if isinstance(e, (httpx.ConnectError, httpx.TimeoutException)):
        return "sin conexión a internet"
    msg = str(e)
    if ch == "email":
        low = msg.lower()
        if "api key" in low or "unauthorized" in low or "401" in low:
            return "la clave de Resend no es válida"
        if "testing emails" in low or "verify a domain" in low or "own email" in low:
            return "con la cuenta gratis de Resend solo puedes enviarte a tu propio correo"
    return re.sub(r"https?://\S+", "", msg)[:140] or "error desconocido"


_CHANNEL_NAMES = {"telegram": "Telegram", "ntfy": "celular (ntfy)", "email": "correo"}


async def _run_reminders() -> dict:
    """Revisa y envía los recordatorios que ya tocan, por todos los canales activos:
    pop-up del equipo + Telegram / celular (ntfy) / correo. Devuelve un resumen."""
    async with _reminder_lock:
        settings = await db.app_settings.find_one({}, {"_id": 0}) or {}
        now = _reminder_now(settings)
        _reminder_state["last_check"] = now.strftime("%Y-%m-%d %H:%M:%S")
        desk_on = notificador.supported() and settings.get("desktop_notifications") is not False
        remote = _remote_channels(settings)
        active = bool(settings.get("reminders_enabled")) and (desk_on or bool(remote))
        due, upcoming = [], []
        if active:
            docs = await _reminder_docs(now, settings)
            due, upcoming = _reminder_plan(docs, settings, now)
        await _sync_windows_schedule(upcoming if desk_on else [], settings)
        if not due:
            return {"sent": 0, "due": 0}
        sent_keys = {d["key"] for d in await db.reminder_log.find(
            {"key": {"$in": [it["key"] for it in due]}}, {"key": 1}).to_list(None)}
        pending = [it for it in due if it["key"] not in sent_keys]
        if not pending:
            return {"sent": 0, "due": 0}
        # los que Windows ya mostró a su hora (programados) no se repiten en pantalla,
        # pero sí se mandan al celular / Telegram / correo
        sched_keys = {d["key"] for d in await db.reminder_sched.find(
            {"key": {"$in": [it["key"] for it in pending]}, "at": {"$lte": now.strftime("%Y-%m-%dT%H:%M")}},
            {"key": 1}).to_list(None)}
        ok_items, errors = [], []
        many = len(pending) > 4
        if many:                                     # muchos a la vez: un solo aviso de resumen
            names = ", ".join(it["title"].split(" · ", 1)[-1] for it in pending[:3])
            title = "Tienes %d eventos próximos" % len(pending)
            lines = [names + ("…" if len(pending) > 3 else ""), "Abre Cinema Reservas para ver el detalle"]
            ok = False
            if desk_on:
                res = await asyncio.to_thread(notificador.notify, title, lines, "resumen")
                ok = ok or res["ok"]
                if not res["ok"]:
                    errors.append(res["error"])
            if remote:
                rr = await _send_remote(settings, remote, title, lines)
                ok = ok or any(v == "ok" for v in rr.values())
                errors += [f"{_CHANNEL_NAMES[k]}: {v}" for k, v in rr.items() if v != "ok"]
            if ok:
                ok_items = list(pending)
        else:
            for it in pending:
                ok = False
                if desk_on:
                    if it["key"] in sched_keys:
                        ok = True                    # ya lo mostró Windows
                    else:
                        res = await asyncio.to_thread(notificador.notify, it["title"], it["lines"],
                                                      it["key"].replace("|", "-")[-60:])
                        ok = res["ok"]
                        if not res["ok"]:
                            errors.append(res["error"])
                if remote:
                    rr = await _send_remote(settings, remote, it["title"], it["lines"])
                    ok = ok or any(v == "ok" for v in rr.values())
                    errors += [f"{_CHANNEL_NAMES[k]}: {v}" for k, v in rr.items() if v != "ok"]
                if ok:
                    ok_items.append(it)
        _reminder_state["error"] = "; ".join(dict.fromkeys(errors))[:400]
        stamp = datetime.now(timezone.utc).isoformat()
        for it in ok_items:
            for k in it["covers"]:
                await db.reminder_log.update_one({"key": k}, {"$set": {"key": k, "sent_at": stamp,
                                                  "event_date": it["event_date"]}}, upsert=True)
            _reminder_state["last_sent"] = ([{"title": it["title"], "text": it["lines"][0],
                                              "at": now.strftime("%Y-%m-%d %H:%M")}]
                                            + _reminder_state["last_sent"])[:5]
        if ok_items:
            await db.reminder_log.delete_many({"event_date": {"$lt": (now.date() - timedelta(days=1)).isoformat()}})
            if _using_embedded:
                asyncio.create_task(_save_embedded_data())
        return {"sent": len(ok_items), "due": len(pending)}


def _aware_iso(at: datetime, settings: dict) -> str:
    tzname = (settings or {}).get("timezone")
    if tzname:
        try:
            from zoneinfo import ZoneInfo
            return at.replace(tzinfo=ZoneInfo(tzname)).isoformat()
        except Exception:
            pass
    return at.astimezone().isoformat()


async def _sync_windows_schedule(upcoming: list, settings: dict) -> None:
    """Deja programados en Windows los próximos avisos para que salgan aunque la app esté
    cerrada. Solo vuelve a programar cuando algo cambia (reservas o ajustes)."""
    if sys.platform != "win32":
        return
    items = upcoming[:200]
    sig = tuple((it["key"], it["at"].strftime("%Y-%m-%dT%H:%M"), it["title"], tuple(it["lines"])) for it in items)
    if sig == _reminder_state["sched_sig"]:
        return
    res = await asyncio.to_thread(notificador.schedule, [
        {"key": it["key"], "when": _aware_iso(it["at"], settings), "title": it["title"], "lines": it["lines"]}
        for it in items])
    if not res["ok"]:
        _reminder_state["error"] = "No se pudieron programar los avisos en Windows: " + res["error"]
        return
    _reminder_state["sched_sig"] = sig
    _reminder_state["scheduled"] = res["count"]
    if _reminder_state["error"].startswith("No se pudieron programar"):
        _reminder_state["error"] = ""
    # se conservan los ya vencidos (Windows los acaba de mostrar) para no repetirlos
    now_s = _reminder_now(settings).strftime("%Y-%m-%dT%H:%M")
    old_s = (_reminder_now(settings) - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
    await db.reminder_sched.delete_many({"$or": [{"at": {"$gt": now_s}}, {"at": {"$lt": old_s}}]})
    if items:
        await db.reminder_sched.insert_many([{"key": it["key"], "at": it["at"].strftime("%Y-%m-%dT%H:%M")}
                                             for it in items])
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())


async def _reminder_loop():
    await asyncio.sleep(8)                            # deja arrancar la app primero
    while True:
        try:
            await _run_reminders()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            _reminder_state["error"] = str(e)[:300]
            logger.warning(f"Recordatorios: {e}")
        await asyncio.sleep(30)


# ─── Ubicación de los datos (carpeta elegida por el cliente) ──────────────────
def _dir_info(d: Path) -> dict:
    f = d / 'cinema_data.json'
    info = {"exists": f.exists(), "size": 0, "modified": ""}
    if f.exists():
        st = f.stat()
        info.update(size=st.st_size, modified=datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"))
    return info


@api_router.get("/storage/location")
async def storage_location():
    return {
        "dir": str(DATA_DIR), "default_dir": str(_VISIBLE_ROOT),
        "is_default": DATA_DIR.resolve() == _VISIBLE_ROOT.resolve(),
        "data_file": str(DATA_FILE), "backups_dir": str(BACKUP_DIR),
        "local_db_in_use": bool(_using_embedded), **_dir_info(DATA_DIR),
    }


def _pick_folder_dialog(start: str) -> str:
    """Selector de carpeta del sistema (lo abre el servidor: corre en este mismo equipo)."""
    if sys.platform == "win32":
        ps = ("Add-Type -AssemblyName System.Windows.Forms;"
              "[System.Windows.Forms.Application]::EnableVisualStyles();"
              "$o=New-Object System.Windows.Forms.Form -Property @{TopMost=$true;ShowInTaskbar=$false;"
              "StartPosition='CenterScreen';Width=1;Height=1;Opacity=0};$o.Show();$o.Activate();"
              "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
              "$d.Description='Elige la carpeta donde Cinema Reservas guardara tus datos';"
              "$d.ShowNewFolderButton=$true;$d.SelectedPath=$env:CP_START;"
              "if($d.ShowDialog($o) -eq 'OK'){[Console]::Out.WriteLine('SEL:'+$d.SelectedPath)};$o.Close()")
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\\Windows"), r"System32\\WindowsPowerShell\\v1.0\\powershell.exe")
        env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
        env["CP_START"] = start
        r = subprocess.run([exe, "-NoProfile", "-STA", "-NonInteractive", "-Command", ps], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=900, env=env,
                           creationflags=0x08000000)
        for line in (r.stdout or "").splitlines():
            if line.startswith("SEL:"):
                return line[4:].strip()
        return ""
    if sys.platform == "darwin":
        r = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt '
                            '"Elige la carpeta donde Cinema Reservas guardará tus datos")'],
                           capture_output=True, text=True, timeout=900)
        return (r.stdout or "").strip().rstrip("/")
    return ""


@api_router.post("/storage/choose-folder")
async def storage_choose_folder():
    path = await asyncio.to_thread(_pick_folder_dialog, str(DATA_DIR))
    if not path:
        return {"cancelled": True}
    return {"cancelled": False, "dir": path, **_dir_info(Path(path))}


@api_router.post("/storage/open-folder")
async def storage_open_folder():
    try:
        if sys.platform == "win32":
            os.startfile(str(DATA_DIR))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(DATA_DIR)])
        return {"ok": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo abrir la carpeta: {e}")


@api_router.post("/storage/location")
async def storage_set_location(payload: dict = Body(...)):
    """Cambia la carpeta de datos. mode: (vacío) pregunta si ya hay datos allí,
    "replace" lleva tus datos actuales, "use_existing" abre los datos que ya hay allí.
    Nunca borra nada: la copia anterior queda en la carpeta vieja."""
    global DATA_DIR, DATA_FILE, DATA_BAK, BACKUP_DIR
    import shutil
    raw = str(payload.get("dir") or "").strip()
    mode = str(payload.get("mode") or "").strip()
    target = Path(raw) if raw else _VISIBLE_ROOT
    if not target.is_absolute():
        raise HTTPException(status_code=400, detail="Elige una carpeta completa (por ejemplo D:\\Mis datos).")
    try:
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".prueba_escritura"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except Exception:
        raise HTTPException(status_code=400, detail="No se puede escribir en esa carpeta. Elige otra o revisa los permisos.")
    if target.resolve() == DATA_DIR.resolve():
        return {"ok": True, "changed": False, "dir": str(DATA_DIR)}
    new_file = target / 'cinema_data.json'
    if new_file.exists() and mode not in ("replace", "use_existing"):
        return {"ok": False, "needs_choice": True, "dir": str(target), **_dir_info(target)}

    async with _save_lock:
        old_dir, old_backups = DATA_DIR, BACKUP_DIR
        if mode == "use_existing" and new_file.exists():
            try:
                _read_data_file(new_file)            # que sea un archivo valido antes de cambiar
            except Exception:
                raise HTTPException(status_code=400, detail="El archivo de datos de esa carpeta está dañado.")
        else:
            # tus datos actuales, completos y al día, al archivo nuevo
            if _using_embedded:
                data = {}
                for col_name in EMBEDDED_COLLECTIONS:
                    docs = await db[col_name].find({}).to_list(None)
                    data[col_name] = [_serialize_doc(d) for d in docs]
                text = json.dumps(data, ensure_ascii=False, indent=1, default=str)
            elif DATA_FILE.exists():
                text = DATA_FILE.read_text(encoding="utf-8")
            else:
                text = None
            if text is not None:
                if new_file.exists():
                    try:
                        new_file.replace(new_file.with_name("cinema_data.antes_de_mover.json"))
                    except Exception:
                        pass
                tmp = new_file.with_name("cinema_data.json.tmp")
                tmp.write_text(text, encoding="utf-8")
                tmp.replace(new_file)
        # copias de seguridad: se copian (no se mueven) a la carpeta nueva
        new_backups = target / 'backups'
        new_backups.mkdir(parents=True, exist_ok=True)
        try:
            for f in old_backups.glob("*.json"):
                if not (new_backups / f.name).exists():
                    shutil.copy2(f, new_backups / f.name)
        except Exception as e:
            logger.warning(f"No se pudieron copiar todas las copias de seguridad: {e}")
        DATA_DIR, DATA_FILE, BACKUP_DIR = target, new_file, new_backups
        DATA_BAK = DATA_FILE.with_name(DATA_FILE.name + '.bak')
        if target.resolve() == _VISIBLE_ROOT.resolve():
            DATA_LOCATION_FILE.unlink(missing_ok=True)
        else:
            DATA_LOCATION_FILE.write_text(json.dumps({"dir": str(target)}, ensure_ascii=False), encoding="utf-8")

    if mode == "use_existing" and _using_embedded:
        try:
            file_cols = set(_read_data_file(DATA_FILE).keys())
        except Exception:
            file_cols = set()
        for col_name in set(EMBEDDED_COLLECTIONS) | file_cols:   # cargar los datos que ya había allí
            await db[col_name].delete_many({})
        await _load_embedded_data()
    logger.warning(f"Carpeta de datos: {old_dir} -> {DATA_DIR}")
    return {"ok": True, "changed": True, "dir": str(DATA_DIR), "previous_dir": str(old_dir),
            "reloaded": mode == "use_existing"}


# ─── Licencia (Ajustes > Licencia) ─────────────────────────────────────────────
def _license_info() -> dict:
    """Licencia activa en este equipo, sin revelar la clave completa."""
    try:
        import license_core as lc
    except ImportError:
        return {"available": False}
    st = lc.check_local()
    d = lc._load() or {}
    key = d.get("key") or st.key or ""
    master = bool(d.get("master")) and lc.is_master(key)
    if master:
        masked = "Clave maestra"
    elif len(key) > 8:
        masked = key[:4] + "•" * 6 + key[-4:]
    else:
        masked = "•" * len(key)
    def iso(ts):
        try:
            return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat() if ts else ""
        except Exception:
            return ""
    last = d.get("last_check") or d.get("activated_at")
    try:
        mid = lc.machine_id()
    except Exception:
        mid = ""
    return {
        "available": True,
        "active": bool(st.valid),
        "reason": st.reason or "",
        "master": master,
        "type": "Licencia maestra" if master else ("Licencia" if key else ""),
        "email": "" if master else (d.get("email") or st.email or ""),
        "key_masked": masked,
        "activated_at": iso(d.get("activated_at")),
        "last_check": iso(last),
        "next_check": "" if master or not last else iso(float(last) + lc.RECHECK_DAYS * 86400),
        "offline_until": "" if master or not last else iso(float(last) + lc.GRACE_DAYS * 86400),
        "recheck_days": lc.RECHECK_DAYS, "grace_days": lc.GRACE_DAYS, "max_devices": lc.MAX_DEVICES,
        "machine": mid[:9].upper().rstrip("-"),
        "buy_url": lc.buy_url(),
        "product": lc.APP_NAME, "version": _local_version,
    }


@api_router.get("/license")
async def license_status():
    return await asyncio.to_thread(_license_info)


@api_router.post("/license/recheck")
async def license_recheck():
    """Verificar ahora con el servidor de licencias (renueva los días sin internet)."""
    def _run():
        try:
            import license_core as lc
            before = (lc._load() or {}).get("last_check")
            lc.recheck_online()
            after = (lc._load() or {}).get("last_check")
            return before != after
        except Exception:
            return False
    renewed = await asyncio.to_thread(_run)
    info = await asyncio.to_thread(_license_info)
    if info.get("master"):
        msg = "La licencia maestra no necesita verificarse."
    elif renewed:
        msg = "Licencia verificada ✓"
    elif info.get("active"):
        msg = "No se pudo verificar ahora (¿sin internet?). Tu licencia sigue activa."
    else:
        msg = info.get("reason") or "No se pudo verificar la licencia."
    return {**info, "message": msg, "renewed": renewed}


@api_router.post("/license/deactivate")
async def license_deactivate():
    """Libera este equipo en el servidor de licencias (para usar la clave en otra computadora)."""
    def _run():
        import license_core as lc
        st = lc.deactivate_online()
        return {"ok": st.valid, "message": st.reason}
    return await asyncio.to_thread(_run)


@api_router.post("/system/flush")
async def system_flush():
    """Lo llama la app justo antes de cerrarse: deja todo guardado en disco antes de
    detener el servidor (así no se pierde un cambio hecho en el último instante)."""
    if _using_embedded:
        await _save_embedded_data()
        async with _save_lock:          # espera a que termine el guardado en curso
            pass
        if _save_pending:
            await _save_embedded_data()
            async with _save_lock:
                pass
    return {"ok": True}


@api_router.get("/notifications/desktop/status")
async def desktop_notifications_status():
    settings = await db.app_settings.find_one({}, {"_id": 0}) or {}
    now = _reminder_now(settings)
    docs = await _reminder_docs(now, settings)
    _, upcoming = _reminder_plan(docs, settings, now)
    sent_keys = {d["key"] for d in await db.reminder_log.find(
        {"key": {"$in": [u["key"] for u in upcoming]}}, {"key": 1}).to_list(None)}
    nxt = [{"title": u["title"], "at": u["at"].strftime("%Y-%m-%d %H:%M"), "days_left": u["days_left"]}
           for u in upcoming if u["key"] not in sent_keys][:5]
    setting = await asyncio.to_thread(notificador.windows_setting) if sys.platform == "win32" else ""
    return {
        "supported": notificador.supported(),
        "platform": "windows" if sys.platform == "win32" else ("mac" if sys.platform == "darwin" else sys.platform),
        "reminders_enabled": bool(settings.get("reminders_enabled")),
        "desktop_enabled": settings.get("desktop_notifications") is not False,
        "blocked": setting if setting and setting not in ("Enabled", "Unknown") else "",
        "blocked_text": notificador.BLOCKED_TEXT.get(setting, "") if setting not in ("Enabled", "Unknown", "") else "",
        "now": now.strftime("%Y-%m-%d %H:%M"),
        "last_check": _reminder_state["last_check"],
        "last_sent": _reminder_state["last_sent"],
        "error": _reminder_state["error"],
        "scheduled_in_windows": _reminder_state["scheduled"] if sys.platform == "win32" else 0,
        "channels": _remote_channels(settings),
        "next": nxt,
    }


@api_router.post("/notifications/desktop/test")
async def desktop_notifications_test():
    res = await asyncio.to_thread(
        notificador.notify, "Prueba de recordatorio ✓",
        ["Así te avisará Cinema Reservas de tus próximos eventos.", "Se queda en pantalla hasta que la cierres."],
        "prueba")
    if not res["ok"]:
        raise HTTPException(status_code=500, detail=res["error"] or "No se pudo mostrar la notificación")
    return {"ok": True, "message": "Notificación enviada. Debe aparecer en la esquina de la pantalla."}


async def _next_event_message(settings: dict):
    """(título, líneas) del próximo evento, o None si no hay."""
    now = _reminder_now(settings)
    docs = await db.reservations.find(
        {"event_date": {"$gte": now.date().isoformat()}, **_ACTIVE_FILTER},
        {"client_name": 1, "event_type": 1, "event_date": 1, "event_time": 1, "venue": 1}
    ).sort("event_date", 1).to_list(20)
    for d in docs:
        et = _parse_hhmm(d.get("event_time"))
        if d.get("event_date") == now.date().isoformat() and et and (et[0], et[1]) <= (now.hour, now.minute):
            continue
        days_left = (datetime.strptime(d["event_date"][:10], "%Y-%m-%d").date() - now.date()).days
        place = (d.get("venue") or "").strip()
        return ("%s · %s" % (d.get("event_type") or "Evento", d.get("client_name") or "Cliente"),
                [_when_text(days_left, "%02d:%02d" % et if et else "") + (" · " + place if place else ""),
                 "Próximo evento (%s)" % d["event_date"][:10]])
    return None


@api_router.post("/notifications/desktop/next")
async def desktop_notifications_next():
    """Avisa ahora mismo del próximo evento con el pop-up del equipo."""
    settings = await db.app_settings.find_one({}, {"_id": 0}) or {}
    msg = await _next_event_message(settings)
    if not msg:
        res = await asyncio.to_thread(notificador.notify, "Sin eventos próximos",
                                      ["No tienes reservas pendientes."], "proximo", False)
    else:
        res = await asyncio.to_thread(notificador.notify, msg[0], msg[1], "proximo")
    if not res["ok"]:
        raise HTTPException(status_code=500, detail=res["error"] or "No se pudo mostrar la notificación")
    return {"ok": True, "message": "Aviso del próximo evento enviado."}


@api_router.post("/notifications/desktop/open-settings")
async def desktop_notifications_open_settings():
    return {"ok": notificador.open_settings()}


@api_router.post("/reminders/test-email")
async def test_email_connection():
    settings_doc = await db.app_settings.find_one({}, {"_id": 0})
    if not settings_doc or not settings_doc.get("resend_api_key"):
        raise HTTPException(status_code=400, detail="Ingresa tu API Key de Resend primero")
    if not settings_doc.get("admin_email"):
        raise HTTPException(status_code=400, detail="Ingresa un Email Destino primero")
    try:
        import resend as _resend
        _resend.api_key = settings_doc["resend_api_key"]
        sender = settings_doc.get("sender_name") or "Cinema Productions"
        await asyncio.to_thread(_resend.Emails.send, {
            "from": f"{sender} <onboarding@resend.dev>",
            "to": [settings_doc["admin_email"]],
            "subject": f"Prueba de email — {sender}",
            "html": "<p>Conexion de email correcta.</p>",
        })
        return {"success": True, "message": f"Email de prueba enviado a {settings_doc['admin_email']}"}
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error al enviar: " + _friendly_channel_error("email", e))


@api_router.post("/telegram/test")
async def telegram_test():
    import httpx
    doc = await db.app_settings.find_one({}, {"_id": 0})
    if not doc or not doc.get("telegram_bot_token") or not doc.get("telegram_chat_id"):
        return {"ok": False, "error": "Configura el token y chat_id de Telegram primero"}
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(
                f"https://api.telegram.org/bot{doc['telegram_bot_token']}/sendMessage",
                json={"chat_id": doc["telegram_chat_id"],
                      "text": "<b>Cinema Productions</b> — Prueba ✓", "parse_mode": "HTML"})
            r.raise_for_status()
        return {"ok": True, "message": "Mensaje enviado a Telegram"}
    except Exception as e:
        return {"ok": False, "error": "Error de Telegram: " + _friendly_channel_error("telegram", e)}


@api_router.post("/ntfy/test")
async def ntfy_test():
    import httpx
    doc = await db.app_settings.find_one({}, {"_id": 0})
    if not doc or not doc.get("ntfy_topic"):
        return {"ok": False, "error": "Configura el tema de ntfy primero"}
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            # JSON: admite acentos y emojis (en cabeceras HTTP un "—" hacía fallar la prueba)
            r = await c.post("https://ntfy.sh/", json={
                "topic": doc["ntfy_topic"].strip(), "title": "Cinema Reservas — Prueba ✓",
                "message": "Tu celular recibirá aquí los recordatorios de tus eventos.",
                "priority": 4, "tags": ["bell"]})
            r.raise_for_status()
        return {"ok": True, "message": f"Notificación enviada al tema: {doc['ntfy_topic']}"}
    except Exception as e:
        return {"ok": False, "error": "Error de ntfy: " + _friendly_channel_error("ntfy", e)}


# ─── Web Push / Gmail (no disponibles offline → respuestas controladas) ───────
@api_router.get("/push/vapid-key")
async def get_vapid_key():
    return {"publicKey": ""}


@api_router.post("/push/subscribe")
async def push_subscribe(payload: dict = Body(default={})):
    return {"ok": True, "desktop": True}


@api_router.delete("/push/unsubscribe")
async def push_unsubscribe(endpoint: str = ""):
    return {"ok": True}


@api_router.post("/push/test")
async def push_test():
    return {"ok": False, "error": "Las notificaciones push del navegador no están disponibles en la app de escritorio local."}


@api_router.get("/oauth/gmail/status")
async def gmail_status():
    return {"connected": False, "email": "", "connected_at": None, "desktop": True}


@api_router.get("/oauth/gmail/start")
async def gmail_oauth_start():
    raise HTTPException(status_code=400, detail="El inicio de sesión con Gmail no está disponible en la app de escritorio. Usa Resend, Telegram o ntfy.")


@api_router.delete("/oauth/gmail/disconnect")
async def gmail_disconnect():
    return {"ok": True}


@api_router.post("/oauth/gmail/test")
async def gmail_test():
    raise HTTPException(status_code=400, detail="Gmail no disponible en la app de escritorio.")


# ─── Deployment helpers (informativo) ─────────────────────────────────────────
@api_router.get("/deployment/env-template")
async def get_env_template():
    tpl = ("# Cinema Productions — Config\nMONGO_URL=embedded\nDB_NAME=cinema_productions\n")
    return Response(content=tpl.encode(), media_type="text/plain",
                    headers={"Content-Disposition": 'attachment; filename=".env.template"'})


@api_router.post("/deployment/health-check")
async def health_check_url(url: str):
    import httpx
    if not url.startswith(("http://", "https://")):
        return {"ok": False, "error": "URL inválida"}
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as c:
            r = await c.get(url)
            return {"ok": r.status_code < 400, "status": r.status_code}
    except Exception as e:
        return {"ok": False, "error": str(e)[:100]}


# ═══════════════════════════════════════════════════════════════════
# DIAGNÓSTICO DE LA APP (versión desktop/standalone)
# ═══════════════════════════════════════════════════════════════════

DEFAULT_ZIP_PASSWORD_STANDALONE = "2868"


@api_router.get("/diagnostic")
async def run_diagnostic():
    """Chequeos de salud de la app: dependencias, DB embedded/remota, GitHub, seguridad."""
    import importlib.util

    checks = []

    def add(id_, label, ok, detail="", severity="error", fixable=False):
        checks.append({
            "id": id_,
            "label": label,
            "ok": bool(ok),
            "detail": detail,
            "severity": severity if not ok else "ok",
            "fixable": bool(fixable),
        })

    # 1) Dependencias Python críticas (SOLO las que la app de escritorio usa)
    critical_py = ["fastapi", "motor", "pymongo", "pydantic", "pyzipper", "dns"]
    # nota: apscheduler/bcrypt NO se usan en desktop (contraseñas via hashlib.pbkdf2)
    missing_py = [p for p in critical_py if importlib.util.find_spec(p) is None]
    add("python_deps",
        f"Dependencias Python ({len(critical_py)} críticas)",
        not missing_py,
        f"Faltantes: {', '.join(missing_py)}" if missing_py else f"Todas instaladas: {', '.join(critical_py)}",
        fixable=True,
    )

    # 2) MongoDB (embedded o real)
    try:
        if _using_embedded:
            add("mongo_conn", "Base de datos local (embedded)", True,
                f"Modo embedded — datos en cinema_data.json")
        else:
            await db.command("ping")
            server_info = await db.client.server_info()
            mongo_version = server_info.get("version", "?")
            add("mongo_conn", f"MongoDB conectado (v{mongo_version})", True,
                f"URL: {_effective_mongo_url[:35]}...")
    except Exception as e:
        add("mongo_conn", "MongoDB conectado", False, str(e)[:200], fixable=True)

    # 3) Archivo de datos embedded existe y es escribible
    if _using_embedded:
        data_file = ROOT_DIR / "cinema_data.json"
        add("embedded_data_file",
            "Archivo de datos (cinema_data.json)",
            data_file.exists(),
            f"OK — {data_file.stat().st_size} bytes" if data_file.exists() else "No existe todavía",
            severity="info",
        )

    # 4) Repositorio GitHub configurado
    cfg = await _get_github_cfg()
    repo_url = cfg.get("repo_url", "")
    is_default_repo = repo_url == DEFAULT_GITHUB_REPO
    add("github_default_repo",
        "Repositorio GitHub por defecto",
        is_default_repo,
        f"OK: {repo_url}" if is_default_repo else (f"Otro repo: {repo_url}" if repo_url else "Sin repo configurado"),
        severity="warning",
        fixable=True,
    )

    # 5) Token de GitHub
    add("github_token",
        "Cuenta de GitHub vinculada",
        bool(cfg.get("token")),
        f"Conectado como @{cfg.get('username', '?')}" if cfg.get("token") else "Sin token — usa 'Conectar con GitHub'",
        severity="warning",
    )

    # 6) Directorio de backups escribible
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        test_file = BACKUP_DIR / ".diagnostic_test"
        test_file.write_text("ok")
        test_file.unlink()
        add("backup_writable", "Directorio de backups escribible", True, str(BACKUP_DIR))
    except Exception as e:
        add("backup_writable", "Directorio de backups escribible", False, str(e)[:120], fixable=True)

    # 7) Contraseña ZIP configurada
    sec_cfg = (await db.app_settings.find_one({}, {"security_config": 1}) or {}).get("security_config") or {}
    zip_pwd = sec_cfg.get("zip_password") or DEFAULT_ZIP_PASSWORD_STANDALONE
    add("zip_password",
        "Contraseña ZIP configurada",
        len(zip_pwd) >= 3,
        f"Longitud: {len(zip_pwd)} chars ({'DEFAULT (2868)' if zip_pwd == DEFAULT_ZIP_PASSWORD_STANDALONE else 'personalizada'})",
        severity="warning",
        fixable=True,
    )

    # 8) Espacio en disco (aviso si <100MB libres)
    try:
        import shutil as _sh
        free_bytes = _sh.disk_usage(str(ROOT_DIR)).free
        free_mb = free_bytes // (1024 * 1024)
        add("disk_space",
            "Espacio libre en disco",
            free_mb >= 100,
            f"{free_mb} MB libres",
            severity="warning",
        )
    except Exception as e:
        add("disk_space", "Espacio libre en disco", True, "N/A")

    # Score global
    total = len(checks)
    ok_count = sum(1 for c in checks if c["ok"])
    errors = sum(1 for c in checks if not c["ok"] and c["severity"] == "error")
    warnings = sum(1 for c in checks if not c["ok"] and c["severity"] == "warning")

    return {
        "checks": checks,
        "summary": {
            "total": total,
            "ok": ok_count,
            "errors": errors,
            "warnings": warnings,
            "score": round((ok_count / total) * 100) if total else 0,
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@api_router.post("/diagnostic/fix")
async def diagnostic_fix(payload: dict = Body(...)):
    """Corrige el chequeo indicado por id."""
    global client, db
    check_id = (payload.get("id") or "").strip()
    if not check_id:
        raise HTTPException(status_code=400, detail="Falta 'id'")

    fixed = False
    detail = ""

    if check_id == "python_deps":
        # Instalación robusta: usa el intérprete actual (pip como módulo, no del PATH),
        # prioriza las wheels OFFLINE de libs/ (-r requirements.txt) y cae a online.
        import importlib.util, sys as _sys
        crit = ["fastapi", "motor", "pymongo", "pydantic", "pyzipper"]
        req = ROOT_DIR / "requirements.txt"
        libs = ROOT_DIR / "libs"
        has_libs = libs.exists() and any(libs.glob("*.whl"))
        base = [_sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q"]

        attempts = []
        if req.exists() and has_libs:
            attempts.append(base + ["--no-index", "--find-links", str(libs), "-r", str(req)])
        if req.exists():
            attempts.append(base + ["-r", str(req)])
        missing = [p for p in crit if importlib.util.find_spec(p) is None]
        if missing and has_libs:
            attempts.append(base + ["--no-index", "--find-links", str(libs)] + missing)
        if missing:
            attempts.append(base + missing)

        out = ""
        for cmd in attempts:
            try:
                r = subprocess.run(cmd, cwd=str(ROOT_DIR), capture_output=True, text=True, timeout=300)
                out = ((r.stdout or "") + (r.stderr or ""))[-600:]
                if r.returncode == 0:
                    break
            except Exception as e:
                out += f"\n{e}"

        importlib.invalidate_caches()
        still = [p for p in crit if importlib.util.find_spec(p) is None]
        if not still:
            fixed = True
            try:
                (ROOT_DIR / ".deps_ok").write_text("ok", encoding="utf-8")
            except Exception:
                pass
            detail = "Dependencias instaladas correctamente" + (" (offline desde libs/)" if has_libs else " (descarga online)")
        else:
            fixed = False
            detail = f"Aún faltan: {', '.join(still)}. Detalle: {out[-300:]}"
    elif check_id == "github_default_repo":
        await db.app_settings.update_one(
            {},
            {"$set": {
                "github_config.repo_url": DEFAULT_GITHUB_REPO,
                "github_config.branch": DEFAULT_GITHUB_BRANCH,
            }},
            upsert=True,
        )
        if _using_embedded:
            await _save_embedded_data()
        fixed = True
        detail = f"Repositorio restaurado a {DEFAULT_GITHUB_REPO}"
    elif check_id == "backup_writable":
        try:
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            fixed = True
            detail = f"Directorio creado: {BACKUP_DIR}"
        except Exception as e:
            detail = str(e)
    elif check_id == "mongo_conn":
        if _using_embedded:
            fixed = True
            detail = "Modo embedded — no requiere reconexión"
        else:
            try:
                from motor.motor_asyncio import AsyncIOMotorClient
                new_client = AsyncIOMotorClient(_effective_mongo_url)
                await new_client[DB_NAME].command("ping")
                client = new_client
                db = new_client[DB_NAME]
                fixed = True
                detail = "Reconectado exitosamente"
            except Exception as e:
                detail = f"Reconexión falló: {e}"
    elif check_id == "zip_password":
        await db.app_settings.update_one(
            {},
            {"$set": {"security_config.zip_password": DEFAULT_ZIP_PASSWORD_STANDALONE}},
            upsert=True,
        )
        if _using_embedded:
            await _save_embedded_data()
        fixed = True
        detail = f"Contraseña ZIP restaurada a {DEFAULT_ZIP_PASSWORD_STANDALONE}"
    else:
        raise HTTPException(status_code=400, detail=f"'{check_id}' no es corregible automáticamente")

    return {"success": fixed, "id": check_id, "detail": detail}


@api_router.post("/diagnostic/fix-all")
async def diagnostic_fix_all():
    """Ejecuta el diagnóstico y aplica todas las correcciones fixables."""
    diag = await run_diagnostic()
    results = []
    fixed_count = 0
    failed_count = 0

    for check in diag["checks"]:
        if check["ok"] or not check.get("fixable"):
            continue
        try:
            res = await diagnostic_fix({"id": check["id"]})
            results.append({
                "id": check["id"],
                "label": check["label"],
                "success": res.get("success", False),
                "detail": res.get("detail", "")[:200],
            })
            if res.get("success"):
                fixed_count += 1
            else:
                failed_count += 1
        except HTTPException as e:
            results.append({
                "id": check["id"],
                "label": check["label"],
                "success": False,
                "detail": str(e.detail)[:200],
            })
            failed_count += 1
        except Exception as e:
            results.append({
                "id": check["id"],
                "label": check["label"],
                "success": False,
                "detail": str(e)[:200],
            })
            failed_count += 1

    final_diag = await run_diagnostic()

    return {
        "success": failed_count == 0,
        "fixed": fixed_count,
        "failed": failed_count,
        "results": results,
        "final_score": final_diag["summary"]["score"],
        "final_errors": final_diag["summary"]["errors"],
        "final_warnings": final_diag["summary"]["warnings"],
    }


# ═══════════════════════════════════════════════════════════════════════════
#  Error Reporting (exe)  ·  logs visibles + reporte automático a GitHub Issues
#  Igual que el backend de preview, pero autocontenido para el ejecutable.
# ═══════════════════════════════════════════════════════════════════════════
ERROR_LOG_FILE = ROOT_DIR / "error_reports.log"


def _parse_github_url_desktop(url: str):
    import re as _re2
    if not url:
        return None, None
    m = _re2.match(r"^https?://github\.com/([^/]+)/([^/.]+?)(?:\.git)?/?$", url.strip())
    if not m:
        return None, None
    return m.group(1), m.group(2)


def _error_fingerprint_desktop(source: str, message: str, stack: str) -> str:
    first_line = ""
    if stack:
        for ln in str(stack).splitlines():
            if ln.strip():
                first_line = ln.strip()
                break
    base = f"{source}|{(message or '')[:200]}|{first_line[:200]}"
    return hashlib.sha256(base.encode("utf-8", "replace")).hexdigest()[:16]


async def _get_error_settings_desktop() -> dict:
    doc = await db.app_settings.find_one({}, {"error_reporting": 1}) or {}
    cfg = doc.get("error_reporting") or {}
    return {"auto_report_github": cfg.get("auto_report_github", True),
            "notify_user": cfg.get("notify_user", True)}


def _create_github_issue_desktop(token: str, owner: str, repo: str, title: str, body: str, labels: list) -> Optional[str]:
    import urllib.request, json as _json, ssl as _ssl
    try:
        import certifi as _certifi
        ctx = _ssl.create_default_context(cafile=_certifi.where())
    except Exception:
        ctx = _ssl.create_default_context()
    url = f"https://api.github.com/repos/{owner}/{repo}/issues"
    data = _json.dumps({"title": title[:250], "body": body[:60000], "labels": labels}).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "cinema-productions-desktop",
        "Content-Type": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            return _json.loads(r.read().decode("utf-8")).get("html_url")
    except Exception as e:
        logger.warning(f"[errors] GitHub issue error: {e}")
        return None


async def _persist_error_report_desktop(payload: dict) -> dict:
    now = datetime.now(timezone.utc)
    source = (payload.get("source") or "unknown").strip()[:60]
    message = (payload.get("message") or "Error desconocido").strip()[:2000]
    stack = (payload.get("stack") or "")[:8000]
    level = (payload.get("level") or "error").strip()[:20]
    context = payload.get("context") or {}
    version = str(payload.get("version") or _local_version)[:40]
    platform_info = str(payload.get("platform") or "")[:120]
    fingerprint = _error_fingerprint_desktop(source, message, stack)

    logger.error(f"[error_report] source={source} fp={fingerprint} :: {message}")
    try:
        with open(ERROR_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{now.isoformat()} [{level}] {source} ({fingerprint}) {message}\n")
            if stack:
                f.write(stack[:4000] + "\n")
    except Exception:
        pass

    settings = await _get_error_settings_desktop()
    existing = await db.error_reports.find_one({"fingerprint": fingerprint, "resolved": {"$ne": True}})
    if existing:
        await db.error_reports.update_one({"_id": existing["_id"]},
            {"$set": {"last_seen": now.isoformat()}, "$inc": {"count": 1}})
        doc = await db.error_reports.find_one({"_id": existing["_id"]})
        return {"id": str(doc["_id"]), "fingerprint": fingerprint, "count": doc.get("count", 1),
                "github_issue_url": doc.get("github_issue_url"), "deduped": True,
                "notify_user": settings["notify_user"]}

    record = {"source": source, "message": message, "stack": stack, "level": level,
              "context": context, "version": version, "platform": platform_info,
              "fingerprint": fingerprint, "count": 1, "resolved": False,
              "first_seen": now.isoformat(), "last_seen": now.isoformat(),
              "created_at": now.isoformat(), "github_issue_url": None}
    res = await db.error_reports.insert_one(record)
    rid = str(res.inserted_id)

    issue_url = None
    if settings["auto_report_github"]:
        cfg = await _get_github_cfg()
        token = (cfg.get("token") or "").strip()
        owner, repo = _parse_github_url_desktop(cfg.get("repo_url", ""))
        if token and owner and repo:
            title = f"[{source}] {message[:120]}"
            body = "\n".join([
                f"**Reporte automático de error (app de escritorio)** · `{fingerprint}`", "",
                f"- **Origen:** {source}", f"- **Nivel:** {level}",
                f"- **Versión app:** {version or 'n/a'}", f"- **Plataforma:** {platform_info or 'n/a'}",
                f"- **Fecha (UTC):** {now.isoformat()}", "",
                "### Mensaje", "```", message, "```",
            ] + (["### Stack trace", "```", stack[:6000], "```"] if stack else [])
              + ["", "_Generado automáticamente por CinemaProductions._"])
            issue_url = await asyncio.to_thread(_create_github_issue_desktop, token, owner, repo, title, body, ["bug", "auto-report", f"src:{source}"])
            if issue_url:
                await db.error_reports.update_one({"_id": res.inserted_id}, {"$set": {"github_issue_url": issue_url}})

    return {"id": rid, "fingerprint": fingerprint, "count": 1, "github_issue_url": issue_url,
            "deduped": False, "notify_user": settings["notify_user"]}


@api_router.post("/errors/report")
async def report_error_desktop(payload: dict = Body(...)):
    result = await _persist_error_report_desktop(payload)
    return {"success": True, **result}


@api_router.get("/errors")
async def list_errors_desktop(limit: int = 50, include_resolved: bool = False):
    q = {} if include_resolved else {"resolved": {"$ne": True}}
    docs = await db.error_reports.find(q, sort=[("last_seen", -1)]).to_list(min(max(limit, 1), 200))
    items = [doc_to_dict(d) for d in docs]
    all_open = await db.error_reports.find({"resolved": {"$ne": True}}).to_list(1000)
    return {"items": items, "open_count": len(all_open)}


@api_router.get("/errors/settings")
async def get_error_settings_desktop():
    return await _get_error_settings_desktop()


@api_router.put("/errors/settings")
async def update_error_settings_desktop(payload: dict = Body(...)):
    update = {}
    if "auto_report_github" in payload:
        update["error_reporting.auto_report_github"] = bool(payload["auto_report_github"])
    if "notify_user" in payload:
        update["error_reporting.notify_user"] = bool(payload["notify_user"])
    if update:
        await db.app_settings.update_one({}, {"$set": update}, upsert=True)
    return await _get_error_settings_desktop()


@api_router.post("/errors/{error_id}/resolve")
async def resolve_error_desktop(error_id: str):
    try:
        oid = ObjectId(error_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    r = await db.error_reports.update_one({"_id": oid}, {"$set": {"resolved": True, "resolved_at": datetime.now(timezone.utc).isoformat()}})
    if getattr(r, "matched_count", 1) == 0:
        raise HTTPException(status_code=404, detail="Incidencia no encontrada")
    return {"success": True}


@api_router.delete("/errors/{error_id}")
async def delete_error_desktop(error_id: str):
    try:
        oid = ObjectId(error_id)
    except Exception:
        raise HTTPException(status_code=400, detail="ID inválido")
    await db.error_reports.delete_one({"_id": oid})
    return {"success": True}


@api_router.post("/errors/clear-resolved")
async def clear_resolved_errors_desktop():
    r = await db.error_reports.delete_many({"resolved": True})
    return {"success": True, "deleted": getattr(r, "deleted_count", 0)}


@app.exception_handler(Exception)
async def _global_exception_handler_desktop(request, exc):
    import traceback as _tb
    from starlette.requests import Request as _Req  # noqa
    stack = "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))
    ref, issue = None, None
    try:
        result = await _persist_error_report_desktop({
            "source": "backend", "message": f"{type(exc).__name__}: {exc}",
            "stack": stack, "level": "error",
            "context": {"path": str(getattr(request, 'url', '')), "method": getattr(request, 'method', '')},
        })
        ref = result.get("fingerprint")
        issue = result.get("github_issue_url")
    except Exception:
        pass
    return JSONResponse(status_code=500, content={
        "error": True,
        "detail": f"Ocurrió un error en el servidor: {type(exc).__name__}",
        "message": str(exc)[:500], "reference": ref,
        "github_issue_url": issue, "reported": bool(ref),
    })


# ─── MODO DEMO: 40 reservas y 8 socios de ejemplo (marcados is_demo) ─────────────────
# Sirven para mostrar la app. Al apagar el demo se borran SOLO estos; los datos reales no se tocan.
_DEMO_CLIENTS = ["Familia Rodríguez", "Ana y Luis", "Sofía Martínez", "Grupo Andino", "Carlos Méndez",
                 "Valeria y Diego", "Colegio San José", "Laura Pérez", "Banco Central", "Mariana López",
                 "Familia Castillo", "Pedro y Camila", "TechGT", "Isabella Ramírez", "Hotel Real",
                 "Daniela Fuentes", "Familia Morales", "Andrea y Pablo", "Fundación Luz", "Gabriel Herrera"]
_DEMO_VENUES = ["Hotel Westin Camino Real", "Jardín La Ceiba", "Hacienda San Pedro", "Antigua Guatemala",
                "Salón Los Arcos", "Casa Santo Domingo", "Club Mayan Golf", "Terraza Zona 10",
                "Iglesia La Merced", "Finca El Zapote"]
_DEMO_SOCIOS = [("Lucía Barrios", "Fotógrafo"), ("Óscar Chávez", "Videógrafo"), ("María José López", "Fotógrafo"),
                ("Diego Hernández", "Videógrafo"), ("Gabriela Ruiz", "Asistente"), ("Andrés Pineda", "Fotógrafo"),
                ("Fernanda Soto", "Asistente"), ("Kevin Ramírez", "Videógrafo")]
_DEMO_TYPES = [("Boda", 8, 9000, 22000, 120), ("Quinceañera", 5, 5000, 12000, 90), ("Fiesta Social", 4, 2500, 7000, 60),
               ("Evento Corporativo", 3, 6000, 15000, 150), ("Conferencia", 2, 3000, 8000, 100), ("Otro", 1, 1500, 4000, 40)]


@api_router.get("/demo/status")
async def demo_status():
    n = await db.reservations.count_documents({"is_demo": True})
    k = await db.socios.count_documents({"is_demo": True})
    return {"active": bool(n or k), "reservations": n, "socios": k}


@api_router.post("/demo/enable")
async def demo_enable():
    st = await demo_status()
    if st["active"]:
        return st
    import random
    rnd = random.Random()
    now = datetime.now(timezone.utc)
    today = datetime.now().date()
    socios = []
    for name, role in _DEMO_SOCIOS:
        doc = {"name": name, "role": role, "phone": f"+502 5{rnd.randint(100, 999)} {rnd.randint(1000, 9999)}",
               "email": None, "notes": "[DEMO] socio de ejemplo", "rate_per_event": float(rnd.choice([600, 800, 1000, 1200, 1500])),
               "photo": None, "photo_content_type": None, "created_at": now.isoformat(), "is_demo": True}
        res = await db.socios.insert_one(doc)
        socios.append({"id": str(res.inserted_id), "name": name, "role": role, "rate": doc["rate_per_event"]})
    types = [t for t in _DEMO_TYPES for _ in range(t[1])]
    docs = []
    for i in range(40):
        name, _, lo, hi, guests = rnd.choice(types)
        day = today + timedelta(days=rnd.randint(-75, 120))
        total = float(rnd.randrange(lo, hi, 500))
        past = day < today
        paid = past or rnd.random() < 0.35
        advance = total if paid else float(round(total * rnd.choice([0.25, 0.3, 0.5]) / 100) * 100)
        team = rnd.sample(socios, rnd.randint(1, 3))
        partners = [{"socio_id": x["id"], "name": x["name"], "role": x["role"], "payment": x["rate"],
                     "payment_status": "Pagado" if past and rnd.random() < 0.8 else "Pendiente"} for x in team]
        docs.append({
            "client_name": rnd.choice(_DEMO_CLIENTS), "client_phone": f"+502 4{rnd.randint(100, 999)} {rnd.randint(1000, 9999)}",
            "client_email": None, "event_type": name, "event_date": day.isoformat(),
            "event_time": rnd.choice(["10:00", "12:00", "15:00", "16:30", "18:00", "19:00", "20:00"]),
            "venue": rnd.choice(_DEMO_VENUES), "guests_count": rnd.randint(guests // 2, guests * 2),
            "total_amount": total, "advance_paid": advance, "status": "Pagado" if paid else "Reservado",
            "notes": "[DEMO] reserva de ejemplo", "package_type": None, "assigned_partners": partners,
            "locations": None, "receipt_images": [], "created_at": (now - timedelta(days=rnd.randint(1, 90))).isoformat(),
            "is_demo": True,
        })
    await db.reservations.insert_many(docs)
    if _using_embedded:
        await _save_embedded_data()
    return await demo_status()


@api_router.post("/demo/disable")
async def demo_disable():
    ids = [str(d["_id"]) for d in await db.socios.find({"is_demo": True}, {"_id": 1}).to_list(None)]
    r = await db.reservations.delete_many({"is_demo": True})
    k = await db.socios.delete_many({"is_demo": True})
    if ids:   # si asignaste un socio de ejemplo a una reserva real, se le quita
        await db.reservations.update_many({"assigned_partners.socio_id": {"$in": ids}},
                                          {"$pull": {"assigned_partners": {"socio_id": {"$in": ids}}}})
    if _using_embedded:
        await _save_embedded_data()
    return {"active": False, "removed_reservations": r.deleted_count, "removed_socios": k.deleted_count}


# ─── GUARDAR EN ESTA PC Y EN LA NUBE A LA VEZ (sincronización en dos sentidos) ────────
# La PC sigue trabajando con su base local (rápida y sin internet) y cada 30 s, y unos
# segundos después de cada cambio, intercambia cambios con MongoDB Atlas. Lo que se hace en
# el celular (versión en la nube) llega a la PC y al revés. Si el mismo registro cambió en
# los dos lados, gana el más reciente (updated_at / created_at).
SYNC_CFG_FILE = ROOT_DIR / "nube_sync.json"
SYNC_STATE_FILE = ROOT_DIR / "nube_sync_estado.json"
_SYNC_COLLS = ["reservations", "socios", "app_settings", "saved_themes", "metas"]
_SYNC_SINGLETON = {"app_settings"}          # un solo documento (su _id puede variar)
_sync = {"client": None, "url": "", "status": "off", "last_ok": "", "error": "",
         "running": False, "again": False, "pulled": 0, "pushed": 0, "kick": None}


def _sync_cfg() -> dict:
    try:
        return json.loads(SYNC_CFG_FILE.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _sync_save_cfg(cfg: dict):
    SYNC_CFG_FILE.write_text(json.dumps(cfg), encoding="utf-8")


def _sync_load_state() -> dict:
    try:
        return json.loads(SYNC_STATE_FILE.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _sync_save_state(state: dict):
    tmp = SYNC_STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    tmp.replace(SYNC_STATE_FILE)


def _sync_key(coll: str, doc: dict) -> str:
    return "_unico" if coll in _SYNC_SINGLETON else str(doc.get("_id"))


def _sync_hash(doc) -> Optional[str]:
    if doc is None:
        return None
    body = {k: v for k, v in doc.items() if k != "_id"}
    return hashlib.sha1(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def _sync_stamp(doc: dict) -> str:
    return str(doc.get("updated_at") or doc.get("created_at") or "")


def _sync_active() -> bool:
    cfg = _sync_cfg()
    return bool(cfg.get("enabled") and cfg.get("url") and _using_embedded and not _EN_NUBE)


async def _sync_remote_db(url: str):
    if _sync["client"] is None or _sync["url"] != url:
        _sync["client"] = await _new_motor_client_async(url, 8000)
        _sync["url"] = url
    return _sync["client"][DB_NAME]


async def _put(coll_obj, coll: str, cur: Optional[dict], new: dict):
    """Escribe «new» en una colección donde hoy está «cur» (o nada)."""
    if coll in _SYNC_SINGLETON:
        body = {k: v for k, v in new.items() if k != "_id"}
        if cur is not None:
            await coll_obj.replace_one({"_id": cur["_id"]}, body)
        else:
            await coll_obj.insert_one(body)
    else:
        await coll_obj.replace_one({"_id": new["_id"]}, new, upsert=True)


async def _sync_once() -> dict:
    """Una pasada de sincronización. Devuelve cuántos cambios bajaron y subieron."""
    if not _sync_active():
        return {"skipped": True}
    if _sync["running"]:
        _sync["again"] = True
        return {"busy": True}
    _sync["running"] = True
    _sync["status"] = "syncing"
    pulled = pushed = 0
    try:
        rdb = await _sync_remote_db(_sync_cfg()["url"])
        await asyncio.wait_for(rdb.command("ping"), timeout=10)
        state = _sync_load_state()
        changed_local = False
        for coll in _SYNC_COLLS:
            nodemo = {"is_demo": {"$ne": True}}      # los datos de ejemplo no se suben a la nube
            L = {_sync_key(coll, d): d for d in await db[coll].find(nodemo).to_list(None)}
            R = {_sync_key(coll, d): d for d in await rdb[coll].find(nodemo).to_list(None)}
            B = state.get(coll, {})
            newB = {}
            for k in set(L) | set(R) | set(B):
                l, r = L.get(k), R.get(k)
                lh, rh, bh = _sync_hash(l), _sync_hash(r), B.get(k)
                if lh == rh:
                    if lh:
                        newB[k] = lh
                    continue
                if lh == bh:
                    pull = True                 # solo cambió la nube
                elif rh == bh:
                    pull = False                # solo cambió la PC
                elif l is None:
                    pull = True                 # borrado en la PC pero editado en la nube: se conserva
                elif r is None:
                    pull = False
                else:
                    pull = _sync_stamp(r) > _sync_stamp(l)   # cambió en los dos: gana el más reciente
                if pull:
                    if r is None:
                        await db[coll].delete_one({"_id": l["_id"]})
                    else:
                        await _put(db[coll], coll, l, r)
                        newB[k] = rh
                    changed_local = True
                    pulled += 1
                else:
                    if l is None:
                        await rdb[coll].delete_one({"_id": r["_id"]})
                    else:
                        await _put(rdb[coll], coll, r, l)
                        newB[k] = lh
                    pushed += 1
            state[coll] = newB
        _sync_save_state(state)
        if changed_local:
            await _save_embedded_data()
        _sync.update(status="ok", error="", last_ok=datetime.now(timezone.utc).isoformat(),
                     pulled=_sync["pulled"] + pulled, pushed=_sync["pushed"] + pushed)
        if pulled or pushed:
            logger.warning("Nube: %d cambios bajados, %d subidos", pulled, pushed)
    except Exception as e:
        _sync.update(status="error", error=_mongo_error_text(e))
    finally:
        _sync["running"] = False
    if _sync["again"]:
        _sync["again"] = False
        _sync_kick(1)
    return {"pulled": pulled, "pushed": pushed}


def _sync_kick(delay: float = 3.0):
    """Pide una sincronización pronto (agrupa cambios seguidos)."""
    if not _sync_active():
        return
    t = _sync.get("kick")
    if t and not t.done():
        t.cancel()

    async def _later():
        await asyncio.sleep(delay)
        await _sync_once()
    _sync["kick"] = asyncio.create_task(_later())


async def _sync_loop():
    await asyncio.sleep(5)
    while True:
        try:
            if _sync_active():
                await _sync_once()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Sincronización con la nube: %s", e)
        await asyncio.sleep(30)


async def _dump_collections(source_db) -> dict:
    return {c: await source_db[c].find({}).to_list(None) for c in _SYNC_COLLS}


async def _local_from_snapshot(snap: dict):
    """Deja la base local igual a «snap» y marca todo como sincronizado."""
    state = {}
    for c, docs in snap.items():
        await db[c].delete_many({})
        if docs:
            await db[c].insert_many([dict(d) for d in docs])
        state[c] = {_sync_key(c, d): _sync_hash(d) for d in docs}
    _sync_save_state(state)
    await _save_embedded_data()


def _mask_url(url: str) -> str:
    return re.sub(r"//([^:/@]+):[^@]*@", r"//\1:••••@", url or "")


@api_router.get("/storage/modes")
async def storage_modes():
    cfg = _sync_cfg()
    direct = not _using_embedded
    try:
        stats = {c: await db[c].count_documents({}) for c in ("reservations", "socios", "metas")}
    except Exception:
        stats = {}
    url = cfg.get("url") or (CUSTOM_DB_FILE.read_text().strip() if direct and CUSTOM_DB_FILE.exists() else "")
    return {
        "cloud_runtime": _EN_NUBE,
        "local": _using_embedded,
        "cloud": direct or bool(cfg.get("enabled")),
        "mode": "cloud" if direct else ("both" if cfg.get("enabled") else "local"),
        "url": _mask_url(url),
        "has_url": bool(url),
        "sync": {k: _sync[k] for k in ("status", "last_ok", "error", "pulled", "pushed")} if cfg.get("enabled") else None,
        "counts": stats,
    }


@api_router.post("/storage/modes")
async def set_storage_modes(payload: dict = Body(...)):
    """{local: bool, cloud: bool, url?: str}. Al menos una de las dos."""
    global db, client, _using_embedded
    if _EN_NUBE:
        raise HTTPException(status_code=400, detail="En la versión en la nube los datos ya están en la nube.")
    want_local, want_cloud = bool(payload.get("local")), bool(payload.get("cloud"))
    if not want_local and not want_cloud:
        raise HTTPException(status_code=400, detail="Deja al menos una opción activa: si no, tus datos no se guardarían.")
    cfg = _sync_cfg()
    url = (payload.get("url") or "").strip() or cfg.get("url") or \
        (CUSTOM_DB_FILE.read_text().strip() if CUSTOM_DB_FILE.exists() else "")
    if want_cloud:
        if not url.lower().startswith(("mongodb://", "mongodb+srv://")):
            raise HTTPException(status_code=400, detail="Pega la dirección de tu base en Atlas (empieza con mongodb+srv://).")
        test = None
        try:
            test = await _new_motor_client_async(url, 8000)
            await _mongo_ping(test)
        except Exception as e:
            raise HTTPException(status_code=400, detail=_mongo_error_text(e))
        finally:
            if test is not None:
                test.close()

    was_direct = not _using_embedded
    if want_local:
        if was_direct:
            # venía trabajando directo en la nube: la copia local puede ser vieja, se trae la de la nube
            snap = await _dump_collections(db)
            CUSTOM_DB_FILE.unlink(missing_ok=True)
            await _use_embedded_db()
            await _local_from_snapshot(snap)
        if want_cloud:
            first = not cfg.get("enabled") or cfg.get("url") != url
            _sync_save_cfg({"enabled": True, "url": url})
            if first and not was_direct:
                SYNC_STATE_FILE.unlink(missing_ok=True)      # primera vez: se juntan las dos sin borrar nada
            elif was_direct:
                pass                                         # estado ya marcado al copiar
            # la primera sincronización puede tardar (sube todo): se hace en segundo plano
            # para que la pantalla no se quede esperando; la tarjeta muestra «Sincronizando…»
            _sync["status"] = "syncing"
            asyncio.create_task(_sync_once())
            msg = ("Conectado: tus datos se guardan en esta PC y en la nube. "
                   "La primera sincronización sigue en segundo plano.")
        else:
            _sync_save_cfg({"enabled": False, "url": url})
            msg = "Listo: tus datos se guardan solo en esta PC."
    else:
        # solo nube: primero se sube lo último de la PC, luego se trabaja directo en Atlas
        if _using_embedded and cfg.get("enabled"):
            await _sync_once()
        elif _using_embedded:
            _sync_save_cfg({"enabled": True, "url": url})
            SYNC_STATE_FILE.unlink(missing_ok=True)
            await _sync_once()
        if _using_embedded:
            await _save_embedded_data()
        new_client = await _new_motor_client_async(url, 8000)
        db = new_client[DB_NAME]
        client = new_client
        CUSTOM_DB_FILE.write_text(url)
        _using_embedded = False
        _sync_save_cfg({"enabled": False, "url": url})
        msg = "Listo: tus datos se guardan solo en la nube (la PC necesita internet)."
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"ok": True, "message": msg, **(await storage_modes())}


@api_router.post("/storage/sync-now")
async def storage_sync_now():
    if not _sync_active():
        raise HTTPException(status_code=400, detail="La sincronización con la nube no está activada.")
    res = await _sync_once()
    if _sync["status"] == "error":
        raise HTTPException(status_code=502, detail=_sync["error"] or "No se pudo sincronizar.")
    return {"ok": True, **res}


# ─── ACCESO DESDE EL CELULAR (túnel gratis de Cloudflare + inicio de sesión) ─────────────
# La app sigue corriendo en la PC del cliente. Al activarlo se abre un túnel gratuito de
# Cloudflare (sin cuenta, sin abrir puertos del router) que da una dirección
# https://xxxx.trycloudflare.com. Todo lo que llega desde fuera de la PC (internet o la red
# local) tiene que iniciar sesión con la contraseña de la app; la propia PC no.
from fastapi import Request  # noqa: E402
from fastapi.responses import RedirectResponse, HTMLResponse  # noqa: E402
import html as _html_mod  # noqa: E402
import platform as _platform  # noqa: E402
import shutil as _shutil  # noqa: E402

_REMOTE_COOKIE = "cr_sesion"
_REMOTE_SESSION_DAYS = 30
_REMOTE_MIN_PASSWORD = 8
_remote_sessions: dict = {}            # token -> vence (epoch); se pierden al reiniciar
_remote_state = {"proc": None, "url": "", "status": "off", "error": "", "progress": 0,
                 "since": "", "starting": False}
_remote_fail = {"count": 0, "until": 0.0}    # límite de intentos SOLO para entradas remotas
_self_origin: dict = {}                # esquema y puerto de la app (se ven en peticiones locales)
_sec_cache = {"t": -99.0, "has": False, "enabled": False}
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
_PROXY_HEADERS = ("cf-connecting-ip", "cf-ray", "x-forwarded-for", "x-forwarded-host", "forwarded")
_REMOTE_OPEN_PATHS = {"/acceso", "/api/remote/login", "/favicon.ico", "/logo.png"}
_TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def _is_local_request(request) -> bool:
    """La petición viene de la propia PC (ventana de la app), no del túnel ni de la red."""
    client = request.client.host if request.client else ""
    if client not in _LOOPBACK:
        return False
    if any(h in request.headers for h in _PROXY_HEADERS):
        return False
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
    return host in ("localhost", "127.0.0.1", "::1", "testserver", "")


def _via_tunnel(request) -> bool:
    return "cf-ray" in request.headers or "cf-connecting-ip" in request.headers


async def _security_flags() -> dict:
    now = time.monotonic()
    if now - _sec_cache["t"] > 3:
        doc = await db.app_settings.find_one({}, {"app_password_hash": 1, "remote_access_enabled": 1}) or {}
        _sec_cache.update(t=now, has=bool(doc.get("app_password_hash")),
                          enabled=bool(doc.get("remote_access_enabled")))
    return _sec_cache


def _tok_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def _remote_reset_sessions():
    """Cierra todas las sesiones del celular (al cambiar o quitar la contraseña)."""
    _remote_sessions.clear()
    _sec_cache["t"] = -99.0
    asyncio.create_task(_db_sessions_clear())


async def _db_sessions_clear():
    try:
        await db.remote_sessions.delete_many({})
    except Exception:
        pass


async def _session_ok(request) -> bool:
    """Sesiones en memoria + en la base de datos (así sobreviven a un reinicio del servidor,
    p. ej. cuando el plan gratis de la nube lo duerme y lo despierta)."""
    tok = request.cookies.get(_REMOTE_COOKIE) or ""
    if not tok:
        return False
    exp = _remote_sessions.get(tok)
    if not exp:
        try:
            doc = await db.remote_sessions.find_one({"_id": _tok_hash(tok)})
        except Exception:
            doc = None
        exp = float(doc.get("exp", 0)) if doc else 0
        if exp:
            _remote_sessions[tok] = exp
    if not exp:
        return False
    if exp < time.time():
        _remote_sessions.pop(tok, None)
        try:
            await db.remote_sessions.delete_one({"_id": _tok_hash(tok)})
        except Exception:
            pass
        return False
    return True


def _simple_page(title: str, body_html: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(status_code=status, content=f"""<!doctype html><html lang="es"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_html_mod.escape(title)}</title><style>
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#0f0f17;color:#e5e7eb;padding:16px;box-sizing:border-box}}
.c{{max-width:380px;text-align:center}} h1{{font-size:20px;margin:0 0 10px}} p{{color:#9ca3af;line-height:1.5}}
</style></head><body><div class="c"><h1>{_html_mod.escape(title)}</h1>{body_html}</div></body></html>""")


@app.middleware("http")
async def _remote_auth(request, call_next):
    """Puerta de entrada para todo lo que no viene de la propia PC."""
    if _is_local_request(request):
        if not _self_origin:
            srv = request.scope.get("server") or ("127.0.0.1", 8001)
            _self_origin.update(scheme=request.url.scheme, port=int(srv[1]))
        return await call_next(request)

    flags = await _security_flags()
    if _EN_NUBE and not flags["has"]:
        return _simple_page("Falta la contraseña",
                            "<p>Esta es la versión en la nube de Cinema Reservas. Para protegerla, "
                            "ponle una contraseña a la app desde la computadora "
                            "(Ajustes › Seguridad) y vuelve a abrir esta página.</p>", 503)
    if not _EN_NUBE and _via_tunnel(request) and not (flags["has"] and flags["enabled"]):
        return _simple_page("Acceso desactivado",
                            "<p>El acceso desde el celular está apagado en este momento. "
                            "Actívalo en la PC: Ajustes › Acceso desde el celular.</p>", 403)
    if not flags["has"]:
        return await call_next(request)        # red local sin contraseña: como siempre

    # Otra página web (aunque sea otro túnel *.trycloudflare.com) no puede usar la sesión
    origin = request.headers.get("origin")
    if origin:
        from urllib.parse import urlparse
        if (urlparse(origin).netloc or "").lower() != (request.headers.get("host") or "").lower():
            return JSONResponse({"detail": "Origen no permitido."}, status_code=403)

    path = request.url.path
    if path in _REMOTE_OPEN_PATHS or await _session_ok(request):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Tu sesión terminó. Vuelve a entrar con la contraseña."}, status_code=401)
    from urllib.parse import quote
    nxt = path + (("?" + request.url.query) if request.url.query else "")
    return RedirectResponse("/acceso?next=" + quote(nxt, safe=""), status_code=303)


@app.get("/acceso", include_in_schema=False)
async def remote_login_page():
    doc = await db.app_settings.find_one({}, {"company_name": 1, "app_password_hint": 1}) or {}
    company = _html_mod.escape(doc.get("company_name") or "Cinema Reservas")
    hint = _html_mod.escape(doc.get("app_password_hint") or "")
    hint_html = f'<p class="hint">Pista: {hint}</p>' if hint else ""
    return HTMLResponse(headers={"Cache-Control": "no-store"}, content=f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0f0f17"><title>Entrar · {company}</title>
<link rel="icon" href="/favicon.ico"><style>
*{{box-sizing:border-box}}
body{{margin:0;min-height:100vh;min-height:100dvh;display:flex;align-items:center;justify-content:center;
padding:16px;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
background:radial-gradient(circle at 50% 0%,#2a1f4d 0%,#0f0f17 60%);color:#f3f4f6}}
.card{{width:100%;max-width:360px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.08);
border-radius:20px;padding:28px 22px;backdrop-filter:blur(8px)}}
.logo{{display:block;width:64px;height:64px;margin:0 auto 14px;border-radius:16px;object-fit:contain}}
h1{{font-size:20px;text-align:center;margin:0 0 4px}} .sub{{text-align:center;color:#9ca3af;font-size:14px;margin:0 0 22px}}
label{{display:block;font-size:13px;color:#cbd5e1;margin-bottom:6px}}
.pw{{position:relative}}
input{{width:100%;font-size:17px;padding:14px 48px 14px 14px;border-radius:12px;border:1px solid rgba(255,255,255,.14);
background:rgba(0,0,0,.35);color:#fff;outline:none}}
input:focus{{border-color:#8b5cf6;box-shadow:0 0 0 3px rgba(139,92,246,.25)}}
.eye{{position:absolute;right:6px;top:50%;transform:translateY(-50%);background:none;border:0;color:#9ca3af;
font-size:13px;padding:10px;cursor:pointer}}
button.go{{width:100%;margin-top:16px;font-size:16px;font-weight:600;padding:14px;border:0;border-radius:12px;
background:#7c3aed;color:#fff;cursor:pointer}} button.go:disabled{{opacity:.6}}
.err{{min-height:20px;color:#fca5a5;font-size:14px;margin-top:12px;text-align:center}}
.hint{{color:#9ca3af;font-size:13px;margin:10px 0 0}}
</style></head><body><form class="card" id="f" autocomplete="on">
<img class="logo" src="/logo.png" alt="" onerror="this.style.display='none'">
<h1>{company}</h1><p class="sub">Entra con la contraseña de la app</p>
<label for="p">Contraseña</label>
<div class="pw"><input id="p" type="password" autocomplete="current-password" required autofocus>
<button type="button" class="eye" id="eye">Ver</button></div>{hint_html}
<button class="go" id="b" type="submit">Entrar</button><div class="err" id="e" role="alert"></div>
</form><script>
const f=document.getElementById('f'),p=document.getElementById('p'),b=document.getElementById('b'),e=document.getElementById('e');
document.getElementById('eye').onclick=function(){{p.type=p.type==='password'?'text':'password';this.textContent=p.type==='password'?'Ver':'Ocultar'}};
f.onsubmit=async(ev)=>{{ev.preventDefault();e.textContent='';b.disabled=true;b.textContent='Entrando…';
try{{const r=await fetch('/api/remote/login',{{method:'POST',headers:{{'Content-Type':'application/json'}},
body:JSON.stringify({{password:p.value}}),credentials:'same-origin'}});
const d=await r.json().catch(()=>({{}}));
if(r.ok){{try{{sessionStorage.setItem('cp_app_unlocked','true')}}catch(_){{}}
let n=new URLSearchParams(location.search).get('next')||'/';if(!n.startsWith('/')||n.startsWith('//'))n='/';
location.replace(n);return}}
e.textContent=d.detail||'No se pudo entrar.';}}catch(_){{e.textContent='Sin conexión con la PC. ¿Está encendida y con la app abierta?'}}
b.disabled=false;b.textContent='Entrar';p.select();}};
</script></body></html>""")


@api_router.post("/remote/login")
async def remote_login(request: Request, payload: dict = Body(...)):
    doc = await db.app_settings.find_one({}, {"app_password_hash": 1}) or {}
    if not doc.get("app_password_hash"):
        raise HTTPException(status_code=400, detail="La app no tiene contraseña.")
    now = time.time()
    if _remote_fail["until"] > now:
        raise HTTPException(status_code=429,
                            detail=f"Demasiados intentos. Espera {int((_remote_fail['until'] - now) / 60) + 1} min.")
    ok = await asyncio.to_thread(_verify_app_password, payload.get("password") or "", doc["app_password_hash"])
    if not ok:
        _remote_fail["count"] += 1
        if _remote_fail["count"] % 5 == 0:     # cada 5 fallos: 15 min de espera (desde internet)
            _remote_fail["until"] = now + 15 * 60
            raise HTTPException(status_code=429, detail="Demasiados intentos. Espera 15 min.")
        raise HTTPException(status_code=401, detail="Contraseña incorrecta.")
    _remote_fail.update(count=0, until=0.0)
    for t, exp in list(_remote_sessions.items()):
        if exp < now:
            _remote_sessions.pop(t, None)
    tok = secrets.token_urlsafe(32)
    _remote_sessions[tok] = now + _REMOTE_SESSION_DAYS * 86400
    try:
        await db.remote_sessions.update_one({"_id": _tok_hash(tok)},
                                            {"$set": {"exp": _remote_sessions[tok]}}, upsert=True)
        await db.remote_sessions.delete_many({"exp": {"$lt": now}})
    except Exception:
        pass
    resp = JSONResponse({"ok": True})
    resp.set_cookie(_REMOTE_COOKIE, tok, max_age=_REMOTE_SESSION_DAYS * 86400, httponly=True,
                    samesite="lax", secure=_via_tunnel(request) or _EN_NUBE or request.url.scheme == "https", path="/")
    return resp


@api_router.post("/remote/logout")
async def remote_logout(request: Request):
    tok = request.cookies.get(_REMOTE_COOKIE) or ""
    _remote_sessions.pop(tok, None)
    try:
        await db.remote_sessions.delete_one({"_id": _tok_hash(tok)})
    except Exception:
        pass
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(_REMOTE_COOKIE, path="/")
    return resp


# ── El túnel (cloudflared) ───────────────────────────────────────────────────────────

def _tools_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "CinemaProductions"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "CinemaReservas"
    else:
        base = Path.home() / ".cinema_reservas"
    d = base / "herramientas"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cloudflared_path() -> Path:
    return _tools_dir() / ("cloudflared.exe" if sys.platform == "win32" else "cloudflared")


def _cloudflared_download_url() -> str:
    base = "https://github.com/cloudflare/cloudflared/releases/latest/download/"
    arm = _platform.machine().lower() in ("arm64", "aarch64")
    if sys.platform == "win32":
        return base + "cloudflared-windows-amd64.exe"      # en Windows ARM corre emulado
    if sys.platform == "darwin":
        return base + ("cloudflared-darwin-arm64.tgz" if arm else "cloudflared-darwin-amd64.tgz")
    return base + ("cloudflared-linux-arm64" if arm else "cloudflared-linux-amd64")


async def _ensure_cloudflared() -> Path:
    """Descarga cloudflared (gratis, oficial de Cloudflare) la primera vez."""
    exe = _cloudflared_path()
    if exe.is_file() and exe.stat().st_size > 5_000_000:
        return exe
    import httpx
    url = _cloudflared_download_url()
    tmp = exe.with_name(exe.name + ".part")
    _remote_state.update(status="downloading", progress=0, error="")
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=20), follow_redirects=True) as c:
        async with c.stream("GET", url) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            got = 0
            with open(tmp, "wb") as fh:
                async for chunk in r.aiter_bytes(256 * 1024):
                    fh.write(chunk)
                    got += len(chunk)
                    if total:
                        _remote_state["progress"] = int(got * 100 / total)
    if url.endswith(".tgz"):
        import tarfile

        def _extract():
            with tarfile.open(tmp) as tf:
                m = next(x for x in tf.getmembers() if x.isfile() and x.name.rsplit("/", 1)[-1] == "cloudflared")
                with tf.extractfile(m) as src, open(exe, "wb") as dst:
                    _shutil.copyfileobj(src, dst)
        await asyncio.to_thread(_extract)
        tmp.unlink(missing_ok=True)
    else:
        os.replace(tmp, exe)
    if sys.platform != "win32":
        exe.chmod(0o755)
    if exe.stat().st_size < 5_000_000 or (sys.platform == "win32" and exe.read_bytes()[:2] != b"MZ"):
        exe.unlink(missing_ok=True)
        raise RuntimeError("la descarga de cloudflared llegó incompleta")
    return exe


def _tunnel_pidfile() -> Path:
    return _tools_dir() / "tunel.pid"


def _kill_stale_tunnel():
    """Si la app se cerró de golpe, el túnel anterior puede seguir vivo: se cierra."""
    pf = _tunnel_pidfile()
    try:
        pid = int(pf.read_text().strip())
    except Exception:
        return
    try:
        if sys.platform == "win32":
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, creationflags=0x08000000).stdout
            if "cloudflared" in out.lower():
                subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                               creationflags=0x08000000)
        else:
            out = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True).stdout
            if "cloudflared" in out:
                os.kill(pid, 15)
    except Exception:
        pass
    pf.unlink(missing_ok=True)


def _tunnel_running() -> bool:
    p = _remote_state.get("proc")
    return bool(p and p.poll() is None)


def _stop_tunnel():
    p = _remote_state.get("proc")
    _remote_state["proc"] = None            # primero: así el lector no lo toma como una caída
    if p and p.poll() is None:
        try:
            p.terminate()
            p.wait(timeout=5)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
    _remote_state.update(proc=None, url="", status="off", error="", progress=0, since="")
    _tunnel_pidfile().unlink(missing_ok=True)


async def _start_tunnel():
    if _remote_state["starting"] or _tunnel_running():
        return
    _remote_state["starting"] = True
    try:
        exe = await _ensure_cloudflared()
        await asyncio.to_thread(_kill_stale_tunnel)
        scheme = _self_origin.get("scheme") or "http"
        port = _self_origin.get("port") or 8001
        args = [str(exe), "tunnel", "--no-autoupdate", "--url", f"{scheme}://localhost:{port}"]
        if scheme == "https":
            args.append("--no-tls-verify")      # el certificado de la app es propio (autofirmado)
        kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, **kw)
        _remote_state.update(proc=proc, url="", status="starting", error="", progress=100)
        try:
            _tunnel_pidfile().write_text(str(proc.pid))
        except Exception:
            pass
        loop = asyncio.get_running_loop()
        tail: list = []

        def _reader():
            for raw in proc.stderr:
                line = raw.decode("utf-8", "replace").strip()
                tail.append(line)
                del tail[:-15]
                m = _TUNNEL_URL_RE.search(line)
                if m and not _remote_state["url"]:
                    loop.call_soon_threadsafe(asyncio.create_task, _tunnel_ready(m.group(0)))
            if _remote_state.get("proc") is proc:
                low = " ".join(tail).lower()
                if "429" in low or "too many" in low:
                    err = "Cloudflare pidió esperar unos minutos antes de dar otra dirección"
                elif "dial tcp" in low or "no such host" in low or "network" in low:
                    err = "sin conexión a internet"
                else:
                    err = "el túnel se cerró (" + (tail[-1][-120:] if tail else "sin detalle") + ")"
                fails = _remote_state.get("fails", 0) + 1
                _remote_state.update(status="error", url="", error=err, fails=fails,
                                     next_try=time.monotonic() + min(300, 10 * 2 ** min(fails, 5)))
        threading.Thread(target=_reader, daemon=True).start()
    except Exception as e:
        fails = _remote_state.get("fails", 0) + 1
        _remote_state.update(status="error", error=_friendly_tunnel_error(e), fails=fails,
                             next_try=time.monotonic() + min(300, 10 * 2 ** min(fails, 5)))
    finally:
        _remote_state["starting"] = False


def _friendly_tunnel_error(e: Exception) -> str:
    import httpx
    if isinstance(e, (httpx.ConnectError, httpx.TimeoutException)):
        return "sin conexión a internet"
    if isinstance(e, httpx.HTTPStatusError):
        return f"no se pudo descargar el programa del túnel (error {e.response.status_code})"
    return re.sub(r"https?://\S+", "", str(e))[:160] or "error desconocido"


async def _tunnel_ready(url: str):
    _remote_state.update(url=url, status="on", error="", fails=0, next_try=0, since=datetime.now(timezone.utc).isoformat())
    logger.warning("Acceso desde el celular listo: %s", url)
    try:
        settings = await db.app_settings.find_one({}, {"_id": 0}) or {}
        if settings.get("remote_notify", True) and settings.get("remote_last_url") != url:
            await db.app_settings.update_one({}, {"$set": {"remote_last_url": url}}, upsert=True)
            chans = _remote_channels(settings)
            if chans:
                await _send_remote(settings, chans, "Acceso desde el celular",
                                   ["Nueva dirección para abrir Cinema Reservas desde tu celular:", url,
                                    "Entra con la contraseña de la app."],
                                   subject="Tu nueva dirección de Cinema Reservas", icon="📱")
    except Exception as e:
        logger.warning("No se pudo avisar la dirección del celular: %s", e)


async def _remote_watchdog():
    """Arranca el túnel al abrir la app (si está activado) y lo levanta otra vez si se cae."""
    waited = 0
    while True:
        try:
            flags = await _security_flags()
            want = flags["has"] and flags["enabled"]
            if not want:
                if _tunnel_running():
                    await asyncio.to_thread(_stop_tunnel)
            elif not _tunnel_running() and not _remote_state["starting"]:
                if not _self_origin and waited < 30:
                    waited += 5                 # se espera a que la ventana de la app diga su puerto
                elif time.monotonic() >= _remote_state.get("next_try", 0):
                    if not _self_origin:
                        _self_origin.update(scheme="https" if globals().get("_ssl_cert_file") else "http",
                                            port=8001)
                    await _start_tunnel()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Vigilante del túnel: %s", e)
        await asyncio.sleep(5)


@api_router.get("/remote/status")
async def remote_status(request: Request):
    doc = await db.app_settings.find_one({}, {"_id": 0}) or {}
    return {
        "enabled": bool(doc.get("remote_access_enabled")),
        "has_password": bool(doc.get("app_password_hash")),
        "status": _remote_state["status"] if (doc.get("remote_access_enabled") or _tunnel_running()) else "off",
        "url": _remote_state["url"],
        "error": _remote_state["error"],
        "progress": _remote_state["progress"],
        "since": _remote_state["since"],
        "notify": doc.get("remote_notify", True),
        "channels": [_CHANNEL_NAMES[c] for c in _remote_channels(doc)],
        "sessions": sum(1 for e in _remote_sessions.values() if e > time.time()),
        "is_local": _is_local_request(request),
        "min_password": _REMOTE_MIN_PASSWORD,
        "cloud": _EN_NUBE,
    }


@api_router.post("/remote/enable")
async def remote_enable(request: Request, payload: dict = Body(...)):
    enabled = bool(payload.get("enabled"))
    if _EN_NUBE:
        raise HTTPException(status_code=400, detail="La versión en la nube ya se abre desde cualquier lugar.")
    if enabled:
        doc = await db.app_settings.find_one({}, {"app_password_hash": 1}) or {}
        if not doc.get("app_password_hash"):
            raise HTTPException(status_code=400,
                                detail="Primero ponle contraseña a la app (Ajustes › Seguridad).")
        pw = payload.get("password") or ""
        if not await asyncio.to_thread(_verify_app_password, pw, doc["app_password_hash"]):
            raise HTTPException(status_code=401, detail="La contraseña no es correcta.")
        if len(pw) < _REMOTE_MIN_PASSWORD:
            raise HTTPException(status_code=400, detail=(
                f"Para abrir la app por internet la contraseña debe tener al menos {_REMOTE_MIN_PASSWORD} "
                "caracteres. Cámbiala en Ajustes › Seguridad y vuelve a intentarlo."))
    await db.app_settings.update_one({}, {"$set": {"remote_access_enabled": enabled}}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    _sec_cache["t"] = -99.0
    if enabled:
        _remote_state.update(fails=0, next_try=0)
        asyncio.create_task(_start_tunnel())
    else:
        await asyncio.to_thread(_stop_tunnel)
        _remote_reset_sessions()
    return {"ok": True}


@api_router.put("/remote/notify")
async def remote_set_notify(payload: dict = Body(...)):
    await db.app_settings.update_one({}, {"$set": {"remote_notify": bool(payload.get("notify"))}}, upsert=True)
    if _using_embedded:
        asyncio.create_task(_save_embedded_data())
    return {"ok": True}


@api_router.post("/remote/send")
async def remote_send_link():
    if not _remote_state["url"]:
        raise HTTPException(status_code=400, detail="El acceso todavía no está listo.")
    settings = await db.app_settings.find_one({}, {"_id": 0}) or {}
    chans = _remote_channels(settings)
    if not chans:
        raise HTTPException(status_code=400, detail=(
            "No hay canales de aviso configurados. Configura Telegram, ntfy o correo en Ajustes › Recordatorios."))
    res = await _send_remote(settings, chans, "Acceso desde el celular",
                             ["Abre Cinema Reservas desde tu celular:", _remote_state["url"],
                              "Entra con la contraseña de la app."],
                             subject="Tu dirección de Cinema Reservas", icon="📱")
    return {"results": {_CHANNEL_NAMES.get(k, k): v for k, v in res.items()}}


@api_router.post("/remote/logout-all")
async def remote_logout_all():
    n = len(_remote_sessions)
    _remote_sessions.clear()
    try:
        n = max(n, (await db.remote_sessions.delete_many({})).deleted_count)
    except Exception:
        pass
    return {"closed": n}


@api_router.post("/remote/restart")
async def remote_restart():
    """Pide una dirección nueva (la anterior deja de funcionar)."""
    await asyncio.to_thread(_stop_tunnel)
    asyncio.create_task(_start_tunnel())
    return {"ok": True}


import atexit as _atexit_remote  # noqa: E402
_atexit_remote.register(_stop_tunnel)


# ─── App config ───────────────────────────────────────────

app.include_router(api_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def _save_local_after_changes(request, call_next):
    """Base local: tras cualquier cambio correcto (crear, editar, borrar...) se guarda en
    disco, aunque el endpoint olvide hacerlo. Los guardados seguidos se agrupan."""
    response = await call_next(request)
    if (_using_embedded and request.method in ("POST", "PUT", "PATCH", "DELETE")
            and request.url.path.startswith("/api/") and response.status_code < 400):
        asyncio.create_task(_save_embedded_data())
        if not request.url.path.startswith(("/api/storage/", "/api/remote/")):
            _sync_kick()                    # PC + nube: sube el cambio en unos segundos
    return response


from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.encoders import jsonable_encoder  # noqa: E402


@app.exception_handler(RequestValidationError)
async def _validation_error_es(request, exc: RequestValidationError):
    """Errores de datos con un mensaje claro en español (y el detalle tecnico aparte)."""
    msgs = []
    for err in exc.errors():
        m = str(err.get("msg", ""))
        if m.startswith("Value error, "):
            m = m[len("Value error, "):]
        elif err.get("type") == "missing":
            m = "Falta el campo «%s»" % (err.get("loc") or ["?"])[-1]
        elif "valid number" in m or "valid integer" in m:
            m = "El campo «%s» debe ser un número" % (err.get("loc") or ["?"])[-1]
        msgs.append(m)
    return JSONResponse(status_code=422, content={"detail": "; ".join(dict.fromkeys(msgs)) or "Datos no válidos",
                                                  "errors": jsonable_encoder(exc.errors())})


from starlette.exceptions import HTTPException as _StarletteHTTPException  # noqa: E402
from fastapi.exception_handlers import http_exception_handler as _default_http_handler  # noqa: E402


@app.exception_handler(_StarletteHTTPException)
async def _http_error_es(request, exc):
    """Las funciones de la version en la nube que no existen en escritorio respondian
    "Not Found" en ingles y la pantalla lo mostraba tal cual."""
    if exc.status_code == 404 and exc.detail == "Not Found" and request.url.path.startswith("/api/"):
        return JSONResponse(status_code=404,
                            content={"detail": "Esta función no está disponible en la versión de escritorio."})
    if exc.status_code == 405 and request.url.path.startswith("/api/"):
        return JSONResponse(status_code=405, content={"detail": "Operación no permitida."})
    return await _default_http_handler(request, exc)


_UPDATE_PATHS = ("/api/updates/apply-and-restart", "/api/github/apply-update")


@app.middleware("http")
async def _only_local_origin_for_updates(request, call_next):
    """Instalar actualizaciones solo desde la propia app (localhost). Evita que otra
    pagina web o un equipo de la red dispare la descarga y apertura del instalador."""
    if request.method == "POST" and request.url.path in _UPDATE_PATHS:
        from urllib.parse import urlparse
        origin = request.headers.get("origin") or request.headers.get("referer") or ""
        host = (urlparse(origin).hostname or "") if origin else ""
        client = request.client.host if request.client else ""
        if (origin and host not in ("localhost", "127.0.0.1", "::1")) or \
                client not in ("127.0.0.1", "::1", "localhost", "testclient"):
            return JSONResponse({"detail": "Las actualizaciones solo se instalan desde la propia app."},
                                status_code=403)
    return await call_next(request)

# ─── Serve React build (SPA) ─────────────────────────────

_LOCAL_INJECT = '<script>window.__API_BASE_URL__=window.location.origin;</script>'

# Scripts externos que hay que eliminar para evitar pantalla en blanco offline
_EXTERNAL_SCRIPTS_TO_REMOVE = [
    '<script src="https://assets.emergent.sh/scripts/emergent-main.js"></script>',
    # PostHog analytics (hace llamadas externas que cuelgan offline)
]


def _inject_local_url(html: str) -> str:
    """
    1. Inyecta la URL local de la API.
    2. Elimina scripts externos que causan pantalla en blanco sin internet.
    """
    # Eliminar scripts externos
    for script in _EXTERNAL_SCRIPTS_TO_REMOVE:
        html = html.replace(script, "<!-- removed for offline use -->")

    # Eliminar script de posthog (bloquea la carga sin internet)
    import re as _re
    html = _re.sub(
        r'<script[^>]*>\s*!function\(e,t\)\{var r,s,o,i;t\.__SV.*?posthog\.init\([^)]+\)\s*</script>',
        '<!-- analytics removed for offline use -->',
        html,
        flags=_re.DOTALL,
    )

    # Inyectar URL local (+ panel «Conectar con Comprobantes» de Base de Datos)
    extra = ""      # «Comprobantes» ya es una tarjeta de la propia app (antes se inyectaba comprobantes_ui.js)
    return html.replace("</head>", _LOCAL_INJECT + extra + "</head>", 1)


def _resolve_build_dir() -> Optional[Path]:
    """Localiza la carpeta build/ del frontend en runtime.

    Prioridades:
      1. BUNDLE_DIR/build      → PyInstaller onefile (sys._MEIPASS/build)
      2. ROOT_DIR/build        → ejecución en dev / desde source
      3. ROOT_DIR.parent/build → cuando standalone_app está en backend/ y
                                 el build vive un nivel arriba (repo layout).
    Devuelve el primer path que contenga index.html; None si ninguno.
    """
    candidates = [
        BUNDLE_DIR / "build",
        ROOT_DIR / "build",
        ROOT_DIR.parent / "build",
        ROOT_DIR.parent / "frontend" / "build",
    ]
    seen = set()
    for c in candidates:
        try:
            c_res = c.resolve()
        except Exception:
            continue
        if c_res in seen:
            continue
        seen.add(c_res)
        if (c_res / "index.html").is_file():
            logging.getLogger(__name__).info("Frontend build dir: %s", c_res)
            return c_res
    logging.getLogger(__name__).warning(
        "No se encontró build/index.html en ninguna ubicación esperada: %s",
        [str(c) for c in candidates],
    )
    return None


BUILD_DIR = _resolve_build_dir()
if BUILD_DIR is not None:
    _static_dir = BUILD_DIR / "static"
    if _static_dir.is_dir():
        # Assets con hash en el nombre (main.abc123.js, main.def456.css, etc.).
        # Como el nombre cambia en cada build, podemos servirlos con caché
        # AGRESIVA e inmutable → segunda visita = 0 requests de red, carga
        # instantánea desde el disco del navegador.
        class _ImmutableStatic(StaticFiles):
            async def get_response(self, path, scope):
                resp = await super().get_response(path, scope)
                try:
                    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                except Exception:
                    pass
                return resp

        app.mount("/static", _ImmutableStatic(directory=str(_static_dir)), name="static")

    # Vite deja las pantallas en build/assets (nombres con hash): antes salian por la ruta
    # comodin SIN cache y se descargaban y compilaban enteras en cada arranque.
    _assets_dir = BUILD_DIR / "assets"
    if _assets_dir.is_dir():
        class _AssetsInmutables(StaticFiles):
            async def get_response(self, path, scope):
                resp = await super().get_response(path, scope)
                try:
                    if resp.status_code == 200:
                        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                except Exception:
                    pass
                return resp

        app.mount("/assets", _AssetsInmutables(directory=str(_assets_dir)), name="assets")

    @app.get("/favicon.ico")
    async def favicon():
        f = BUILD_DIR / "favicon.ico"
        return FileResponse(str(f)) if f.exists() else Response(status_code=204)

    @app.get("/manifest.json")
    async def manifest_json():
        f = BUILD_DIR / "manifest.json"
        return FileResponse(str(f)) if f.exists() else Response("{}", media_type="application/json")

    # Cache-Control para HTML: nunca cachear. Si cacheamos index.html, tras un
    # update los navegadores siguen apuntando a chunks JS antiguos (con hash
    # viejo) que ya no existen → pantalla en blanco. Los assets estáticos con
    # hash (StaticFiles /static/*) sí pueden cachearse porque su nombre cambia.
    _NO_CACHE_HEADERS = {
        "Cache-Control": "no-cache, no-store, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Expires": "0",
    }

    @app.get("/")
    async def serve_index():
        html_path = BUILD_DIR / "index.html"
        html = _inject_local_url(html_path.read_text(encoding="utf-8"))
        return Response(content=html, media_type="text/html; charset=utf-8", headers=_NO_CACHE_HEADERS)

    @app.get("/{path:path}")
    async def serve_spa(path: str):
        # Nunca devolver HTML para rutas de API desconocidas (causaría que el
        # frontend interprete HTML como JSON → pantalla en blanco).
        if path.startswith("api/") or path == "api":
            return JSONResponse({"detail": "Esta función no está disponible en la versión de escritorio."},
                                status_code=404)
        f = BUILD_DIR / path
        if f.exists() and f.is_file():
            # sw.js e index.html: no cachear para poder actualizar en caliente.
            if path in ("sw.js", "index.html", "manifest.json"):
                return FileResponse(str(f), headers=_NO_CACHE_HEADERS)
            return FileResponse(str(f))
        html_path = BUILD_DIR / "index.html"
        html = _inject_local_url(html_path.read_text(encoding="utf-8"))
        return Response(content=html, media_type="text/html; charset=utf-8", headers=_NO_CACHE_HEADERS)
else:
    # Sin frontend build: exponer una landing mínima para no romper el navegador.
    _MISSING_BUILD_HTML = (
        "<!doctype html><meta charset='utf-8'>"
        "<title>Cinema Productions</title>"
        "<style>body{font-family:system-ui;padding:40px;max-width:640px;margin:auto;"
        "color:#222;background:#faf7ff}code{background:#eee;padding:2px 6px;border-radius:4px}</style>"
        "<h1>Frontend no empaquetado</h1>"
        "<p>El backend arrancó, pero <code>build/index.html</code> no está en el .exe. "
        "Reconstruye el ejecutable asegurándote de que <code>frontend/build/</code> se "
        "generó con <code>yarn build</code> antes de PyInstaller y que "
        "<code>--add-data \"backend/_bundle/build;build\"</code> se pasó correctamente.</p>"
        "<p>API disponible en <a href='/api/'>/api/</a>.</p>"
    )

    @app.get("/")
    async def serve_index_missing():
        return Response(content=_MISSING_BUILD_HTML, media_type="text/html; charset=utf-8")

    @app.get("/favicon.ico")
    async def favicon_missing():
        return Response(status_code=204)


# ─── Entry point ─────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn

    # En modo --windowed (frozen sin consola) sys.stdout puede ser None.
    # Redirigimos los prints a un log file para no crashear con AttributeError.
    if getattr(sys, "frozen", False) and (sys.stdout is None or not hasattr(sys.stdout, "write")):
        _log_dir = ROOT_DIR / "logs" if not getattr(sys, "_MEIPASS", None) else Path.home() / "CinemaProductions" / "logs"
        try:
            _log_dir.mkdir(parents=True, exist_ok=True)
            _log_path = _log_dir / "cinema.log"
            _log_fh = open(_log_path, "a", encoding="utf-8", buffering=1)
            sys.stdout = _log_fh
            sys.stderr = _log_fh
        except Exception:
            # Último recurso: descartar stdout/stderr.
            import io as _io
            sys.stdout = _io.StringIO()
            sys.stderr = _io.StringIO()

    db_label = "Embebida (cinema_data.json)" if _using_embedded else MONGO_URL[:40]

    # ── SSL autofirmado auto-generado (primer arranque) ──────────────
    # Genera un cert RSA-2048 self-signed con SAN=[localhost, 127.0.0.1]
    # y lo cachea en %LOCALAPPDATA%\CinemaProductions\ssl (10 años).
    # Reutilizado en siguientes arranques (idempotente).
    _ssl_cert_file = None
    _ssl_key_file = None
    _ssl_disabled = os.environ.get("CP_DISABLE_SSL", "").strip() in ("1", "true", "yes")
    if not _ssl_disabled:
        try:
            from ssl_bootstrap import ensure_local_certificate  # type: ignore
        except ImportError:
            try:
                from backend.ssl_bootstrap import ensure_local_certificate  # type: ignore
            except ImportError:
                ensure_local_certificate = None  # noqa: N816
        if ensure_local_certificate is not None:
            try:
                _cf, _kf = ensure_local_certificate()
                _ssl_cert_file, _ssl_key_file = str(_cf), str(_kf)
                print(f"  SSL:  {_cf}")
            except Exception as _e:
                print(f"  SSL:  DESHABILITADO ({_e}) — usando HTTP")
                _ssl_cert_file = _ssl_key_file = None

    _scheme = "https" if _ssl_cert_file else "http"
    _base_url = f"{_scheme}://localhost:8001"

    def _wait_port(host="127.0.0.1", port=8001, timeout=45.0):
        """Espera hasta que el servidor acepte conexiones TCP."""
        import socket as _socket
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                with _socket.create_connection((host, port), timeout=1.0):
                    return True
            except OSError:
                time.sleep(0.4)
        return False

    def _open_browser():
        # BUGFIX «instala pero no abre»: la app de escritorio NO tiene ventana
        # propia — su unica UI es una pestana del navegador. Antes se hacia
        # time.sleep(3) fijo y luego webbrowser.open(); pero en arranque en frio
        # de --onefile (extraccion de _MEIxxx) + verificacion de MongoDB Atlas
        # (hasta 9s bloqueando el startup de uvicorn) el servidor rara vez esta
        # listo a los 3s: el navegador abria en «no se puede conectar» y no
        # reintentaba, dando la sensacion de que la app «no abre». Ahora
        # sondeamos el puerto igual que launcher.pyw y solo abrimos cuando el
        # servidor responde de verdad.
        if _wait_port():
            try:
                webbrowser.open(_base_url)
            except Exception:
                pass
        else:
            try:
                (ROOT_DIR / "error_log.txt").write_text(
                    "Cinema Productions: el servidor local no respondio en el "
                    "puerto 8001 dentro del tiempo esperado.\n\n"
                    "Posibles causas:\n"
                    "  - El puerto 8001 esta ocupado por otra aplicacion.\n"
                    "  - Un antivirus bloqueo la extraccion del ejecutable.\n\n"
                    "Abre manualmente http://localhost:8001 en tu navegador o "
                    "revisa el archivo de log del servidor.",
                    encoding="utf-8", errors="ignore",
                )
            except Exception:
                pass

    # El launcher grafico abre el navegador con mejor timing; si nos lanza,
    # define CP_NO_BROWSER=1 para no abrir dos pestanas.
    if not os.environ.get("CP_NO_BROWSER"):
        threading.Thread(target=_open_browser, daemon=True).start()

    print("\n" + "=" * 54)
    print("  CINEMA PRODUCTIONS — Gestor de Reservas")
    print("=" * 54)
    print(f"  URL:  {_base_url}")
    print(f"  BD:   {db_label}")
    print(f"  Datos: {DATA_FILE.name if _using_embedded else 'MongoDB'}")
    print("  Para cerrar: Ctrl+C  o  cierra esta ventana")
    print("=" * 54 + "\n")

    # ── Shutdown limpio para evitar "Failed to remove temporary directory _MEIxxx" ──
    # PyInstaller onefile extrae recursos a %TEMP%/_MEIxxx y trata de borrarlo al
    # salir. Si uvicorn/threads/loggers todavia tienen handles abiertos, Windows
    # rechaza el rmdir y el bootloader muestra un popup Warning. Forzamos:
    #   1) Cerrar file handlers de logging (liberan .log dentro de _MEI si hay)
    #   2) uvicorn.Server con should_exit + config controlada
    #   3) atexit + signal handlers que fuerzan flush y cierre de stdio
    import atexit
    import signal as _signal
    import logging as _logging

    def _graceful_shutdown(*_a, **_kw):
        try:
            _logging.shutdown()
        except Exception:
            pass
        try:
            if hasattr(sys.stdout, "flush"): sys.stdout.flush()
            if hasattr(sys.stderr, "flush"): sys.stderr.flush()
        except Exception:
            pass
        try:
            _fh = globals().get("_log_fh")
            if _fh and not _fh.closed:
                _fh.close()
        except Exception:
            pass

    atexit.register(_graceful_shutdown)
    for _sig in (getattr(_signal, "SIGINT", None), getattr(_signal, "SIGTERM", None), getattr(_signal, "SIGBREAK", None)):
        if _sig is not None:
            try:
                _signal.signal(_sig, lambda *_a: (_graceful_shutdown(), sys.exit(0)))
            except Exception:
                pass

    _uv_kwargs = dict(host="0.0.0.0", port=8001, log_level="warning", access_log=False)
    if _ssl_cert_file and _ssl_key_file:
        _uv_kwargs["ssl_certfile"] = _ssl_cert_file
        _uv_kwargs["ssl_keyfile"] = _ssl_key_file
    config = uvicorn.Config(app, **_uv_kwargs)
    server = uvicorn.Server(config)
    try:
        server.run()
    finally:
        _graceful_shutdown()
