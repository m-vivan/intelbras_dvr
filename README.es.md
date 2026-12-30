<p align="center">
  <img src="custom_components/intelbras_dvr/brand/logo.png" width="128" alt="">
</p>

<h1 align="center">DVR Selfhost</h1>

<p align="center">
  Tu DVR Intelbras o Dahua en Home Assistant: canales en vivo y una línea de tiempo<br>
  de las grabaciones, también para cámaras iCSee/XMEye y Tapo con tarjeta de memoria.
</p>

> Fork de [constantini-ha/dvr-selfhost](https://github.com/constantini-ha/dvr-selfhost),
> de donde viene la mayor parte de este código. Licencia MIT original conservada.

<p align="center">
  <a href="https://github.com/m-vivan/intelbras_dvr/releases"><img src="https://img.shields.io/github/v/release/m-vivan/intelbras_dvr?style=flat-square&color=41BDF5" alt="versión"></a>
  <img src="https://img.shields.io/badge/Home_Assistant-2025.12+-41BDF5?style=flat-square" alt="Home Assistant">
  <img src="https://img.shields.io/badge/licencia-MIT-green?style=flat-square" alt="MIT">
</p>

<p align="center">
  <a href="README.md">English</a> · <a href="README.pt-BR.md">Português</a> · <b>Español</b>
</p>

> **No oficial.** Intelbras® y Dahua® son marcas registradas de sus dueños. Esta
> es una integración comunitaria, sin vínculo, respaldo ni soporte de Intelbras
> S.A. ni de Dahua Technology.

---

## Qué obtienes

```
  DVR ──┬── en vivo     una entidad de cámara por canal
        │               snapshot HTTP (digest) + stream RTSP
        │
        ├── grabaciones línea de tiempo en la página, la tarjeta y Medios
        │               descargadas por HTTP, convertidas a H.264 por Home Assistant
        │
        ├── eventos     movimiento, personas, vehículos y alarmas como sensores
        │
        └── él mismo    rastreado por MAC, así sigue solo a su nueva IP

  iCSee/XMEye y Tapo ── grabaciones de la tarjeta de la cámara, misma línea de tiempo
```

| | DVR | iCSee/XMEye | Tapo |
| --- | --- | --- | --- |
| En vivo | esta integración | `icsee_ptz` | cualquier integración |
| Grabaciones | convertidas a H.264 | como se grabaron, normalmente H.265 | como se grabaron |
| Marcas en la línea de tiempo | personas | movimiento | movimiento |
| Velocidades | 2x, 4x, 8x | 2x, 4x | 2x, 4x |
| SD/HD | sí | no | no |
| Contraseña | se pide aquí | la que ya tiene `icsee_ptz` | cuenta TP-Link, se pide aquí |

## La página Cámaras y la tarjeta

La integración añade **Cámaras** al menú lateral. Se abre en una cámara, en
vivo, con la línea de tiempo del día debajo; **Mosaico** muestra todos los
canales a la vez y un toque en cualquiera abre esa cámara. Los administradores
también tienen ahí el formulario de credenciales y el botón **Añadir al panel**.

El botón **SD/HD** en la vista Cámara cambia el en vivo al stream principal del DVR
y convierte las grabaciones con 1080 líneas en lugar de 540, a cualquier velocidad. El
DVR suele enviarlo en H.265 con la mitad del ancho (1080N), así que Home
Assistant lo convierte a H.264 con 1080 líneas, con el mismo formato que el SD,
que se reproduce en cualquier navegador. La cámara siempre abre en SD: la conversión en vivo solo corre
después de un toque en HD, usa unas tres cuartas partes de un núcleo del
procesador y se detiene en cuanto nadie mira (volvió a SD o al mosaico, cerró la
app o la dejó en segundo plano).

Haz el gesto de pinza en una cámara para hacer zoom (hasta 4x), arrastra para
mirar alrededor y toca dos veces para volver; con mouse, Ctrl + rueda, arrastrar y
doble clic.

La misma vista es una tarjeta de panel. Elige **Cámaras del DVR Selfhost** en
el selector de tarjetas, o escríbela a mano:

```yaml
type: custom:intelbras-dvr-card
columns: 2            # opcional
default_view: grid    # opcional: grid (por defecto) o timeline
title: Cámaras        # opcional
hide_title: true      # opcional: quita el nombre de la tarjeta; con una sola cámara, toda la barra
space_below: 60       # opcional: píxeles libres debajo de la tarjeta, para botones en la misma ventana
entities:             # opcional, por defecto todos los canales del DVR
  - camera.dvr_canal_1
```

El botón de sonido aparece en la cámara abierta cuando la imagen trae audio; toda cámara
se abre en silencio. Las grabaciones del DVR se convierten sin sonido.

La línea de tiempo funciona como en la app del propio DVR: arrastra la regla
bajo la aguja para retroceder o avanzar y suelta para ver desde ese momento. Los
tramos grabados aparecen pintados en ella. Cambia la escala (10 min, 1 h, 6 h,
24 h), pausa, salta un minuto, elige otro día y toca **En vivo** para volver al
presente. Una grabación puede ir a 2x, 4x u 8x.

El paso de personas también aparece marcado en la línea de tiempo, y los dos
botones de persona saltan al paso anterior o al siguiente. Quien encuentra a las
personas es el propio DVR; Home Assistant solo le pregunta los horarios, así que no
carga su máquina. Funciona en las cámaras con la detección inteligente de personas
activada en el DVR (Inteligencia Artificial, Detección Inteligente), en los días
grabados con ella activada.

Home Assistant convierte las grabaciones del DVR a H.264 mientras las ves, por eso
funcionan en cualquier navegador y en el iPhone. Eso usa el procesador de la
máquina de Home Assistant mientras haya una grabación en reproducción.

La tarjeta también muestra cámaras iCSee/XMEye añadidas con la integración
`icsee_ptz`: pon una en `camera` y la línea de tiempo sale de la tarjeta de memoria
de la propia cámara, con los movimientos marcados. La dirección y la contraseña son
las que Home Assistant ya tiene. Ese vídeo no se convierte, así que el navegador
tiene que reproducir lo que graba la cámara, normalmente H.265.

```yaml
type: custom:intelbras-dvr-card
camera: camera.icsee
```

Las cámaras Tapo con tarjeta de memoria funcionan igual. Deja la cámara en directo en
Home Assistant con cualquier integración, añade esta otra vez y elige **Grabaciones de
una cámara Tapo**. Pide la contraseña de la cuenta TP-Link, que la cámara exige para
entregar las grabaciones, y la "Compatibilidad con terceros" debe estar activada en la
aplicación Tapo. Todo queda en la red local. La tarjeta necesita entonces `on_card`:

```yaml
type: custom:intelbras-dvr-card
camera: camera.tapo
on_card: true
```

Un panel de tarjetas `picture-glance` puede tener un botón HD/SD, que cambia sus
cámaras entre dos entidades y recuerda la elección en cada navegador. Es una insignia
de una tarjeta de título. Cada canal del DVR tiene una versión ligera para eso, oculta
por defecto:

```yaml
type: heading
heading: Cámaras
badges:
  - type: custom:intelbras-dvr-quality-badge
    place: toolbar        # opcional: en la barra de arriba
    cameras:              # alta calidad: baja calidad
      camera.dvr_canal_1: camera.dvr_canal_1_leve
```

No hace falta ninguna otra biblioteca de tarjetas. La página y la tarjeta
hablan español, portugués e inglés, siguiendo a Home Assistant.

## Instalación

Necesita Home Assistant 2025.12 o más nuevo; se usa y se prueba en la 2026.12.

1. **HACS** (o Marketplace desde 2026.11) → ⋮ → **Repositorios personalizados**
2. URL `https://github.com/m-vivan/intelbras_dvr`, categoría *Integración*
3. Instala, reinicia y ve a **Ajustes → Dispositivos y servicios → Añadir integración → DVR Selfhost**

A mano: copia `custom_components/intelbras_dvr/` en tu `config/custom_components/`.

## Añadir el DVR

| Campo | Predeterminado | Qué es |
| --- | --- | --- |
| `host` | — | la IP del DVR, por ejemplo `172.16.0.12` |
| `username` | `admin` | usuario del DVR |
| `password` | — | contraseña del DVR |
| `channels` | `4` | cuántas entidades de cámara crear |
| `rtsp_port` | `554` | puerto RTSP |
| `rtsp_subtype` | `1` | stream en vivo: `0` principal, `1` substream |
| `http_port` | `80` | puerto HTTP |
| `event_codes` | `VideoMotion` | eventos que se vuelven sensores binarios |
| `event_auto_off` | `60` | segundos hasta que el sensor se apaga solo, `0` nunca |
| `track_by_mac` | `true` | seguir al DVR cuando cambie su IP |
| `scan_interval` | `300` | cada cuánto comprobar, en segundos |

Al enviar, la integración llama a `snapshot.cgi?channel=1` con autenticación
digest; si responde HTTP 200, se crean los canales. Todo, menos la dirección y el
acceso, se puede cambiar después en **Configurar**.

## Eventos

Cada canal recibe un sensor binario por código en `event_codes`: `VideoMotion`,
`SmartMotionHuman`, `SmartMotionVehicle`, `CrossLineDetection`,
`CrossRegionDetection`, `VideoLoss`, `VideoBlind` y `AlarmLocal`. Es el DVR quien
avisa, sin consultas repetidas. `VideoMotion` salta con cualquier cambio en la imagen;
para automatizaciones suele servir `SmartMotionHuman`, que exige la detección
inteligente activada en el DVR.

## Cuando cambia la IP

Nada que hacer. En cada ciclo la integración lee la tabla ARP local, aprende la
MAC del DVR la primera vez y, desde entonces, busca el aparato por esa MAC —
que sobrevive al cambio de concesión, a diferencia de la dirección. Cuando se
mueve, la entrada se actualiza, la integración se recarga, y toda cámara
`generic` que apuntaba a la dirección vieja pasa a apuntar a la nueva. Las
cámaras de otros aparatos no se modifican.

Requiere Home Assistant en la misma L2 que el DVR, con `network_mode: host` o
en máquina física. Un contenedor en bridge no ve la tabla ARP del host.

## Cambiar credenciales

```yaml
action: intelbras_dvr.apply_credentials
data:
  entry_id: <config_entry_id>   # opcional si solo hay un DVR
  host: 172.16.0.12
  username: admin
  password: nueva-contraseña
```

Valida contra el DVR, actualiza la entrada y recarga en el sitio — sin reiniciar
Home Assistant. El sensor **Último resultado** cuenta qué pasó: `OK:`, `FAIL:` o
`AUTO:`.

## Qué esperar

- **Bloqueo por intentos.** Estos DVR bloquean la IP del cliente unos 30 minutos
  tras 3 a 5 inicios de sesión fallidos. La integración detecta el HTTP 401 y
  pausa los reintentos 5 minutos, en lugar de empeorar el bloqueo.
- **Sesiones de reproducción.** Los equipos de entrada permiten una o dos a la
  vez. Si un vídeo no arranca, cierra los demás.
- **HEVC.** El stream principal en directo puede ser H.265, que Firefox
  reproduce mal; el substream, usado por defecto, es H.264. Las grabaciones del
  DVR se convierten, así que el códec del disco no importa; las de iCSee y Tapo no.
- **Panel de Medios.** Los últimos 7 días, por hora, en tramos de 5 minutos. La línea
  de tiempo llega a cualquier día que siga en el disco.
- **Cámaras iCSee.** Hacen una cosa a la vez: abrir una grabación interrumpe el en
  vivo por un momento.

## Seguridad y privacidad

- **Solo en la red local.** La integración habla con el DVR y las cámaras de tu red y
  con nada en internet. No abras sus puertos en el router.
- **Las contraseñas** quedan en la configuración del propio Home Assistant, que no está
  cifrada: trata las copias de seguridad como secretas. El DVR usa HTTP y RTSP sin
  cifrar, así que quien pueda escuchar tu red puede ver el vídeo.
- **Un usuario solo para esto.** Crea en el DVR un usuario para Home Assistant, solo con
  en vivo y reproducción, en lugar de usar `admin`.
- **Quién lo ve.** La página se abre para todos los usuarios de tu Home Assistant, pero
  el en vivo en HD y las grabaciones siguen el permiso que cada uno tiene en la entidad
  de la cámara, también en el panel de Medios. Por defecto, Home Assistant da todas las
  entidades a todos los usuarios.
- **Quién lo cambia.** Solo los administradores, y las automatizaciones, cambian la
  dirección y el acceso del DVR.
- **Los enlaces de vídeo** llevan una clave aleatoria y no piden acceso, como exigen los
  reproductores. Cada uno deja de valer al cerrar el vídeo, o 5 minutos después del
  último uso.

¿Encontraste un problema de seguridad? No pongas los detalles en una issue pública:
abre una pidiendo un contacto privado.

## Pruebas

```
pip install pytest-homeassistant-custom-component
python -m pytest tests --asyncio-mode=auto
```

## Licencia

[MIT](LICENSE).
