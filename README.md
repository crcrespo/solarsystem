# Solar Atlas

Atlas interactivo **3D, escrito en Python**, con elementos orbitales reales de NASA/JPL,
renderizado OpenGL en GPU y colores por clase orbital. Interfaz en español.

![Vista del atlas](exports/atlas-window.png)

## Abrir

En este Mac ya está instalado y los datos están descargados. Haz doble clic en
**`Abrir Atlas.command`**, o ejecuta desde esta carpeta:

```sh
.venv/bin/python -m solar_atlas
```

Instalación en otro equipo (Python 3.10 o posterior y una GPU compatible con OpenGL):

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
solar-atlas
```

En Windows: `.venv\Scripts\activate`, seguido de los mismos comandos de instalación.
La primera apertura descarga datos en un hilo aparte. Las siguientes usan la caché local
y funcionan sin conexión. Se ha verificado en macOS con Apple M4; otros sistemas necesitan
su propia comprobación de gráficos y rendimiento.

## Explorar

- **Botón izquierdo + arrastrar:** cambiar hacia dónde mira la cámara, manteniendo
  su posición. En el mapa se desplaza el punto de foco, sin orbitar alrededor de él.
  Rueda o gesto equivalente: acercar y alejar.
- Mayús + arrastrar: desplazar la vista. Clic: seleccionar un planeta o cuerpo menor
  y mostrar su ficha y su órbita resaltada.
- **Botón central + arrastrar:** desplazar la vista: horizontal para izquierda/derecha;
  vertical para arriba/abajo, en el plano de la pantalla.
  Se desplazan la cámara y su foco juntos, manteniendo la dirección, el campo de visión
  y el zoom. El arrastre vertical conserva la profundidad y el tamaño aparente
  de los cuerpos; no avanza hacia ellos. Ambos ejes están invertidos: la cámara se
  desplaza en sentido opuesto al arrastre, de modo que el mapa sigue al ratón.
- **Esc o clic en un espacio vacío:** quitar la selección y su órbita resaltada.
- **Volar por dentro:** entra en el cinturón de asteroides con cámara en primera persona.
  WASD o flechas para moverte; Q/E para bajar/subir; Mayús para acelerar; arrastrar el
  ratón para mirar. La rueda avanza/retrocede; Mayús + rueda ajusta la velocidad.
  El selector permite elegir vuelo
  lento, normal o rápido. Al soltar las teclas o pasar a otro control, el movimiento
  se detiene. «Volver al mapa» devuelve la vista anterior. Esc quita la selección
  sin salir del vuelo. Las vistas predefinidas
  también permiten salir del vuelo. Funciona con ambas escalas; cambiar de escala
  sitúa de nuevo la cámara dentro del cinturón.
- Buscar: nombres, designaciones y números de asteroides; también planetas.
- Filtros: familias orbitales, estelas y nombres de planetas.
- Vistas: interior, exterior, atlas completo y cenital.
- Espacio o Reproducir: animación. Velocidades negativas permiten retroceder.
- Línea de tiempo: intervalo de cuatro años alrededor de la fecha de descarga.
- Guardar imagen: PNG de la escena y JSON con fecha, escala, capas y procedencia.
- Abrir ficha oficial: acceso a SBDB o Horizons.

La **escala lineal** conserva distancias en UA. La **logarítmica** aplica
`r_visual = 4 · ln(1 + r_UA)` y mantiene la dirección tridimensional; comprime las
distancias exteriores y altera la geometría aparente de las órbitas. Las fichas siempre
muestran valores físicos. Los marcadores tienen tamaños ampliados para ser visibles.
El tamaño de cuerpos menores usa el diámetro cuando existe; si falta, se muestra un
marcador fijo y la ficha dice «No disponible». El color representa la clase orbital,
no el aspecto de la superficie.

## Datos oficiales y precisión

**Cuerpos menores:** [JPL SBDB Query API](https://ssd-api.jpl.nasa.gov/doc/sbdb_query.html).
Se descargan identificadores, clases, elementos osculantes a precisión completa,
época TDB, movimiento medio, banderas NEO/PHA, código de incertidumbre y diámetro
cuando está disponible. La posición se calcula mediante **Kepler / dos cuerpos**.
Es una aproximación que no integra perturbaciones planetarias ni fuerzas no gravitatorias.
Las épocas difieren por objeto; algunas son antiguas. La exactitud empeora lejos de
la época de los elementos. No equivale a pedir una efeméride Horizons para cada asteroide.

**Planetas:** [JPL Horizons](https://ssd-api.jpl.nasa.gov/doc/horizons.html).
Se usan los centros de los ocho planetas, origen en el Sol (`500@10`), vectores geométricos
sin correcciones de luz, plano eclíptico J2000, distancias AU y tiempos TDB. Se descargan
posiciones y velocidades diarias en un intervalo de ±730 días. La animación usa
interpolación cúbica de Hermite; **nunca extrapola**. Las líneas planetarias completas
son elipses osculantes tomadas de Horizons en la fecha de referencia, mientras que
el marcador animado sigue los vectores interpolados. Por ello no coincide exactamente
con la línea en todas las fechas.

### Catálogo completo

`solar-atlas fetch --profile full` descarga **todas las filas de JPL SBDB**, mediante
páginas de 20.000, sin excluir clases, fragmentos de cometas, órbitas abiertas ni
registros incompletos. Usa el último identificador como cursor para tolerar nuevos
descubrimientos durante la descarga. Al terminar obtiene el inventario completo de
identificadores en una única respuesta oficial, recupera los que faltan y retira los
fusionados: comprueba cobertura exacta antes de declarar la descarga completa.
Las páginas y su procedencia se conservan para reanudar una descarga
interrumpida y se indexan en `data/full/catalog.sqlite`, con búsqueda local sin conexión.
El modo completo se abre automáticamente una vez terminada la descarga.

El catálogo usa columnas SQLite con identificadores enteros y números científicos de
64 bits. El índice de búsqueda lee las fichas de la misma tabla, sin duplicar sus textos.
Para convertir un catálogo del formato anterior: `solar-atlas compact`.
La conversión compara todos los campos de todos los registros y verifica la integridad
y el índice antes de sustituir el archivo. Conserva las respuestas oficiales y reutiliza
las cachés gráficas cuando sus valores siguen siendo idénticos.

En la descarga local de 1.573.515 cuerpos, el catálogo pasó de **1.114,1 MB a 355,4 MB**
(68,1 % menos), sin perder campos ni precisión. El conjunto de datos, incluidas las
respuestas originales y las cachés, ocupa aproximadamente **696 MB**.

El catálogo completo incluye registros que todavía no se dibujan. La nube general
usa **detalle automático**: empieza con 120.000 cuerpos y aumenta la cantidad mientras
el tiempo de dibujo permite reservar un 30 % de margen para un objetivo de 60 FPS.
Puede llegar a todas las elipses del catálogo, y reduce la cantidad si el dibujo se
encarece. La selección de puntos es estable y refuerza las familias pequeñas;
no representa las proporciones del catálogo. **La búsqueda consulta todos los objetos
descargados**. Seleccionar una elipse fuera del detalle actual muestra su marcador y órbita. Los objetos
sin una elipse válida siguen disponibles con su ficha; no se inventan posiciones.

También se guardan el inventario de satélites de Horizons, las tablas oficiales de
elementos medios, propiedades físicas y descubrimiento, y los datos de la API JPL
de satélites de cuerpos menores (incluidos los no confirmados, como indica la fuente).
Están en `data/full/satellites.json` y las tablas originales en `data/satellite-*.html`.
Los satélites pueden buscarse y consultar su ficha; **todavía no se dibujan sus posiciones**.
Los elementos medios se conservan con su plano de referencia y no se convierten
en efemérides: JPL indica expresamente que no deben usarse para ese cálculo.

Las fechas de la interfaz se convierten de TDB a **UTC** con Astropy. El tiempo se
mantiene en float64 en CPU; para la GPU se restan las épocas y se transmiten días
relativos, evitando pasar un día juliano grande como float32. El shader almacena `1-e`
y utiliza fórmulas estables para las órbitas casi parabólicas. El renderizado es float32
y está destinado a exploración visual. Se dibujan **órbitas elípticas**; el catálogo completo
conserva también parábolas, hipérbolas, satélites y cuerpos sin elementos completos,
aunque estos todavía no tienen representación de posición en la vista. No se generan
asteroides ficticios ni se sustituyen silenciosamente los datos fallidos.

El catálogo inicial contiene **41.999 cuerpos menores** y ocho planetas. La selección
es por cupos de clases, ordenada por SPK-ID, y **no es una muestra estadísticamente
representativa** de la población ni el catálogo completo. Los conteos totales coincidentes
y los cargados se guardan por consulta en el manifiesto. El cupo NEO compartido puede
favorecer unas subclases sobre otras. Otros asteroides de clase AST no están incluidos
en las consultas iniciales.

## Actualizar o ampliar

```sh
solar-atlas fetch --refresh --date 2026-10-01
solar-atlas fetch --profile small
solar-atlas fetch --profile full
solar-atlas view --profile small
solar-atlas fetch --profile large
solar-atlas view --profile large
solar-atlas info
```

Sin `--date`, la referencia es la fecha UTC del día de ejecución. Los perfiles solicitan
aproximadamente hasta **8.400 / 42.000 / 210.000** objetos, según disponibilidad por familia;
no se garantiza alcanzar esos cupos. `large` aumenta las descargas y los buffers, y su
rendimiento no se ha medido todavía. Las consultas son secuenciales, con reintentos
acotados para fallos transitorios, caché comprimida y escritura atómica. Una actualización
fallida conserva el snapshot completo anterior. Las versiones de los servicios se registran
y los parsers validan campos, finitud y orden temporal.

Ubicación local: `data/`. También se puede configurar `--data-dir /ruta` o
`SOLAR_ATLAS_DATA`. `manifest-standard.json` permite auditar la procedencia;
`raw/` conserva las respuestas originales. Ni `data/` ni `.venv/` se incluyen en Git.
No ejecutes dos procesos de descarga simultáneamente contra la misma carpeta.

## Rendimiento y validación

Los elementos orbitales se suben una sola vez a la GPU. Cada fotograma actualiza el
tiempo; el shader resuelve Kepler, calcula las coordenadas 3D y aplica la escala visual.
El solver termina cuando converge, manteniendo hasta 32 iteraciones para los casos difíciles.
En el perfil completo, la primera apertura prepara `data/full/render-cache/` en segundo
plano: ejes orbitales, fase de referencia, velocidad angular, colores, tamaños e identificadores.
Estos datos se reutilizan mediante archivos binarios y sólo se reconstruyen si cambia el
catálogo, la fecha de referencia, la paleta o el formato. No se cargan millones de fichas en RAM.
Las posiciones sí dependen del tiempo; no se guardan como una posición fija para otras fechas.

El controlador mide periódicamente dibujo real con sincronización de GPU, sin incluir
el intercambio de buffers ni usar FPS de una vista quieta. Usa el percentil 90, ventanas
de hasta 30 muestras y pausas entre ajustes. Aumenta en bloques, reduce más rápido y
mantiene un presupuesto de unos 11,7 ms. Incluso en pausa solicita muestras de dibujo
a baja frecuencia. Ocultar familias o reducir detalle cambia los índices enviados a la GPU;
no deja puntos transparentes consumiendo cálculo. La selección del catálogo completo usa
una pasada de identificadores en GPU y lee sólo los píxeles próximos al clic.
Los puntos se dibujan en un lote y las estelas en otro. Se limita la selección de estelas
a 650, con 72 muestras cada una, repartidas entre familias, para conservar legibilidad
y evitar cientos de miles de órbitas superpuestas. Una órbita seleccionada se muestra
completa. Las estelas cubren hasta ¼ de órbita o diez años.

```sh
python -m pip install -e '.[dev]'
pytest -q
solar-atlas --smoke --screenshot exports/atlas-window.png
solar-atlas benchmark
```

Validación local: 50 pruebas de mecánica, descarga completa, conversión SQLite, caché gráfica, detalle automático,
datos, selección y navegación, además de una comprobación con OpenGL
real de escalas, extremos de fecha, filtros, búsqueda, selección, picking y concordancia
del shader con proyecciones CPU, incluyendo órbitas casi parabólicas.
El modo de vuelo se comprueba con eventos reales de teclado y ratón: desplazamiento,
aceleración, altura, giro, rueda, pérdida de foco, cambio de escala y regreso al mapa.

Medición inicial en **Apple M4**, 41.999 cuerpos menores y 648 estelas, 1280 × 800:
mediana **4,84 ms**, percentil 95 **5,87 ms**, 80 imágenes tras calentamiento. La medición
incluye renderizado y lectura síncrona del framebuffer; no es una promesa de FPS de la
interfaz. La interfaz solicita hasta unos 60 fotogramas por segundo mientras reproduce.
Puedes repetir `benchmark` en tu equipo.

Medición del catálogo completo en **Apple M4**, 1280 × 800, 650 estelas, 40 imágenes
por nivel: 120.000 / 300.000 / 750.000 / 1.571.226 cuerpos tuvieron medianas de
**4,27 / 4,48 / 6,49 / 9,85 ms**. El percentil 95 con todos los cuerpos fue **11,12 ms**.
Incluye lectura síncrona de imagen y no garantiza el mismo resultado en otras vistas o
equipos; el detalle se adapta durante el uso. El informe está en `exports/benchmark.json`.

Comprobación científica independiente: a medio día entre dos muestras de Mercurio cerca
del perihelio, la interpolación difirió **20,03 km** de una nueva consulta a Horizons.
Es una comprobación puntual, no una cota global del error. El informe con su URL y
parámetros está en `exports/scientific-validation.json`. Los elementos de los ocho
planetas reconstruyeron sus vectores de referencia con diferencias inferiores a
`2 × 10⁻¹⁴ AU` en CPU.

## Organización

```text
src/solar_atlas/
  data.py           Descargas, parsers, caché y manifiestos
  mechanics.py      Coordenadas físicas y cálculo de referencia
  render_data.py    Caché binaria de datos gráficos de todo el catálogo
  detail.py         Ajuste automático según el tiempo de dibujo
  renderer.py       Shaders y escena 3D
  navigation.py     Cámara en primera persona y movimiento
  ui.py             Interfaz PySide6
  palette.py        Colores y familias
  assets/colors.csv Colores por clase orbital
tests/              Comprobaciones científicas y de datos
```

Créditos completos en [ATTRIBUTION.md](ATTRIBUTION.md). Código propio bajo licencia MIT.
