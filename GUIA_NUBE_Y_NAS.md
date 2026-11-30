# Cinema Reservas en la nube (gratis) + respaldo en el NAS

Así queda montado:

| Pieza | Qué hace | Costo |
|---|---|---|
| **MongoDB Atlas** | Guarda los datos en internet. La PC y el celular ven lo mismo. | Gratis (512 MB) |
| **Render** | La app web, con dirección fija, abierta 24 h aunque la PC esté apagada. | Gratis |
| **Tu NAS UGREEN** | Copia automática de todos los datos cada noche (60 días). | Ya lo tienes |

Tiempo total: unos 30 minutos, una sola vez. Ninguna cuenta pide tarjeta.

---

## 1. Crear la base de datos en Atlas

1. Entra a <https://www.mongodb.com/cloud/atlas/register> y crea la cuenta (puedes usar Google).
2. **Create a cluster** → elige **M0 (Free)** → proveedor el que quieras, región la más cercana
   (p. ej. *Virginia* o *São Paulo*) → **Create**.
3. **Database Access** → **Add New Database User**:
   usuario `cinema`, contraseña larga **solo con letras y números** (sin `@ : / ? # %`).
   Rol: *Read and write to any database*. Guárdala.
4. **Network Access** → **Add IP Address** → **Allow access from anywhere** (`0.0.0.0/0`).
   Hace falta porque Render no tiene una IP fija. Tus datos quedan protegidos por el usuario y la
   contraseña del paso 3.
5. **Database → Connect → Drivers**: copia la dirección. Se ve así:
   `mongodb+srv://cinema:<password>@cluster0.abcde.mongodb.net/?retryWrites=true&w=majority`
   Cambia `<password>` por tu contraseña. **Esta es tu dirección de Atlas.**

## 2. Pasar tus datos a Atlas (desde la PC)

En Cinema Reservas, en tu computadora:

1. **Base de datos**: en la tarjeta **En la nube**, enciende el interruptor.
2. Pega la dirección de Atlas → **Conectar**. Deja **En esta PC** encendido también.
   La app sube todos tus datos sola y desde ahí los mantiene iguales en la PC y en la nube.
3. **Ajustes → Seguridad**: ponle a la app una contraseña de **8 caracteres o más**.
   Es la que pedirá la versión web. Sin contraseña, la versión en la nube no abre.

Con las dos encendidas, la PC funciona aunque no haya internet y se pone al día sola cuando
vuelve; lo que hagas en el celular llega a la PC en menos de un minuto (y al revés).
Si solo dejas **En la nube**, la PC trabaja directo en Atlas y necesita internet.

## 3. Publicar la app en Render

1. Entra a <https://render.com> → **Get Started** → entra con tu cuenta de **GitHub**.
2. **New → Blueprint** → elige el repositorio **cinema-reservas** → Render lee el archivo
   `render.yaml` y prepara todo solo.
3. Te pide **MONGO_URL**: pega tu dirección de Atlas → **Apply / Deploy**.
4. En 3-5 minutos aparece tu dirección, por ejemplo
   `https://cinema-reservas-xxxx.onrender.com`. **Esa dirección no cambia nunca.**

> Si no aparece la opción Blueprint: **New → Web Service** → repositorio `cinema-reservas`, y llena:
> Root Directory `app_servidor` · Build `pip install -r requirements.txt` ·
> Start `uvicorn app:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"` ·
> Instance type **Free** · Variables: `MONGO_URL` (tu dirección de Atlas), `CR_NUBE` = `1`,
> `PYTHON_VERSION` = `3.12.10`.

## 4. En el celular

1. Abre tu dirección de Render → entra con la contraseña de la app.
2. Menú del navegador → **Agregar a la pantalla de inicio**: queda como un ícono de app.
3. La sesión dura 30 días en ese celular.

### Que no tarde al abrir (opcional, gratis)

El plan gratis de Render "duerme" la app tras 15 minutos sin uso; al abrirla tarda ~1 minuto en
despertar. Para evitarlo:

1. Crea cuenta en <https://cron-job.org>.
2. **Create cronjob** → URL: `https://TU-DIRECCION.onrender.com/acceso` →
   cada **10 minutos** → guardar.

## 5. Respaldo automático en el NAS UGREEN

1. En el NAS: **Docker → Proyecto → Crear**. Nombre `cinema-respaldo`,
   carpeta por ejemplo `/docker/cinema-respaldo`.
2. Pega el contenido de `nas_respaldo/docker-compose.yml` y cambia `ATLAS_URL` por tu dirección de
   Atlas (paso 1.5).
3. **Desplegar**. Al arrancar hace un respaldo de prueba; en
   `/docker/cinema-respaldo/respaldos/` debe aparecer `cinema_AAAA-MM-DD_HHMM.gz`.
4. Después respalda solo cada noche a las 3:00 y borra los de más de 60 días.

Si el contenedor no arranca (NAS con procesador ARM o antiguo), cambia `mongo:8.0` por
`mongo:4.4` y vuelve a desplegar. En los registros del contenedor verás
`respaldo OK` o el motivo del error.

### Recuperar un respaldo del NAS

Si algún día se pierden datos en Atlas, en el NAS (Docker → terminal del contenedor):

```
mongorestore --uri="$ATLAS_URL" --gzip --archive=/respaldos/cinema_AAAA-MM-DD_HHMM.gz --drop
```

`--drop` reemplaza los datos actuales por los del respaldo.

---

### Bueno saber

- La versión web y la de la PC son la misma app y los mismos datos.
- En la versión web no están: avisos emergentes del sistema, elegir carpeta de datos, instalar
  actualizaciones ni la sincronización con Comprobantes (son cosas de la PC).
- Si cambias la contraseña de la app, se cierran las sesiones abiertas en los celulares.
- Atlas gratis guarda 512 MB: alcanza para miles de reservas. Fotos y comprobantes grandes son lo
  que más ocupa.
