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

La barra superior conecta **Vía Láctea**, **Sistema solar** y **Sagittarius A*** en la
misma ventana. El botón **Agujero negro** del atlas entra en la vista relativista;
**Volver** regresa a la vista anterior sin perder su estado. El laboratorio también
se abre por separado con `solar-atlas black-hole`, sin cargar datos del sistema solar.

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

Validación local: 74 pruebas de mecánica, relatividad, órbitas de partículas, descarga completa, conversión SQLite, caché gráfica, detalle automático,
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

## Vía Láctea: las tres escalas en una ventana

![Mapa galáctico navegable](exports/galaxy-window.png)

La barra superior conecta **Vía Láctea → Sistema solar → Sagittarius A*** en una sola
ventana. El Sol ocupa su posición en el mapa galáctico y el agujero negro se ancla en el
centro. Usa los botones de destino o **doble clic en sus marcadores** para viajar y
entrar en la vista detallada. Acercar con la rueda a uno de los destinos también activa
la transición. La fecha, selección, filtros y cámara del sistema solar se conservan;
la vista del agujero negro se reutiliza. Las vistas ocultas dejan de solicitar dibujo
y se detienen sus temporizadores de vuelo o animación. Sus buffers permanecen en
memoria para regresar rápido.

El mapa usa **kilopársecs (kpc)**; el detalle solar usa UA y el agujero negro, `r_g`.
Los destinos cambian el origen y las unidades después de un acercamiento animado.
No se intenta representar todas esas distancias con un único buffer float32: se
perderían las posiciones planetarias. El viaje es una transición visual entre escalas,
no una trayectoria física ni un zoom continuo que dibuje simultáneamente todos los
planetas y la galaxia con la misma cámara. El agujero negro conserva su cámara propia.

El modelo utiliza **4,30 millones de masas solares** y una separación Sol–centro de
**≈27.000 años luz**, según [ESO/GRAVITY (2021)](https://www.eso.org/public/news/eso2119/).
El marco Galactocentric de Astropy adopta esa distancia, una altura solar de 20,8 pc y
el Sol sobre el eje X negativo. Estos son parámetros de referencia; no un ajuste
conjunto actualizado de la galaxia.

Los brazos, barra y bulbo son una **reconstrucción ilustrativa estática**, con hasta
**420.000 partículas**. El esquema de brazos estelares principales y menores toma como
referencia [NASA/Spitzer](https://science.nasa.gov/resource/the-milky-way-galaxy/);
la geometría concreta y cada partícula son sintéticas. No es un catálogo completo
de estrellas ni una simulación gravitatoria de la galaxia. El detalle automático
empieza con 240.000 partículas y conserva el presupuesto de dibujo con un 30 % de
margen. Los atributos se generan una vez, se envían en un lote a la GPU y se reutilizan.
Los tamaños de los marcadores y sus colores son aproximaciones visuales.

**Cerca del Sol** revela una muestra real de **12.000 estrellas de ESA/Gaia DR3**.
La consulta selecciona las más brillantes con `G<10`, paralaje `>2 mas` y señal/ruido
de paralaje `>20`: se sitúan a menos de 500 pc, pero la muestra no es completa.
Las distancias usan la inversa de la paralaje, sin corrección del cero; las posiciones
son estáticas en la época `ref_epoch` del catálogo, sin propagación de movimientos
propios. Cada estrella se puede seleccionar para ver su identificador, magnitud y
distancia aproximada. El color usa BP–RP de forma ilustrativa, sin reconstrucción
espectral. Crédito: **ESA/Gaia/DPAC**.

La consulta oficial se ejecuta en un hilo aparte la primera vez que se abre el mapa.
La muestra se conserva en `data/galaxy/gaia.sqlite`, con valores científicos de 64 bits
y procedencia: consulta ADQL, fecha, marco y SHA-256. La respuesta original se guarda
comprimida. Ambos archivos ocupan aproximadamente **2,00 MB** y se reutilizan sin red.
Si el servicio no responde y no existe caché, el mapa muestra explícitamente que Gaia
no está disponible, sin inventar estrellas observadas.

```sh
solar-atlas galaxy
solar-atlas galaxy --smoke --screenshot exports/galaxy-window.png
```

La comprobación nativa verifica selección de Gaia y destinos, WASD, giro con posición
fija, arrastre central vertical sin zoom, doble clic, entrada con rueda, regreso entre
las tres escalas y parada de las animaciones ocultas. En **Apple M4**, el mapa con
420.000 partículas a 1160 × 645 tuvo una mediana de **≈4 ms** en 30 imágenes después
del calentamiento, incluyendo sincronización de GPU y lectura de imagen. Es una
medición de esa vista, no una garantía de FPS; informe en `exports/galaxy-validation.json`.

## Laboratorio de agujero negro

![Escena relativista de partículas](exports/black-hole-scene.png)

La pantalla integra geodésicas nulas de **Schwarzschild**: un agujero negro sin rotación.
En la vista integrada representa Sagittarius A* con la masa de referencia anterior.
Su disco brillante es una visualización idealizada: no reproduce el flujo observado
de Sagittarius A*. El comando independiente conserva la masa inicial de 100 millones
de soles y los controles del laboratorio.
En unidades `r_g = GM/c²`, resuelve `u″ + u = 3u²`, con `u = 1/r`, mediante RK4 en
float64. Prepara una tabla de trayectorias concentrada alrededor del borde de la sombra;
la GPU la interpola para encontrar el disco y el fondo en cada píxel. Cambiar la distancia
recalcula la tabla en un hilo aparte; orbitar, inclinar la vista o cambiar la emisión la reutiliza.
Cada tabla ocupa unos 34 MB en RAM; sólo se conservan las dos más recientes, sin archivos
de datos adicionales ni nuevas dependencias.

- Izquierdo + arrastrar: orbitar alrededor del agujero negro. Rueda: cambiar distancia.
- **Partículas individuales entre 6 y 26 r_g**, en órbitas circulares keplerianas.
  La vista inicial tiene **1.002.983 trazadores**; el control de densidad modifica la cantidad,
  hasta 1.179.648. Son puntos muy finos con variaciones de brillo que forman corrientes.
  Se distribuyen en tres planos ligeramente inclinados, con espacio vacío entre ellos.
  No hay una superficie continua debajo: las emisiones de las partículas se suman.
- Lente gravitacional e imágenes de ambos lados del disco; horizonte a **2 r_g**, esfera
  de fotones a **3 r_g** y parámetro de impacto crítico **√27 r_g**.
- Corrimiento gravitacional y Doppler: `g = √(1−3/r) / [√(1−2/R)·(1−Ωλ)]`, con
  `Ω = r^(−3/2)` y `λ = L_z/E`. El brillo bolométrico se transforma como `g⁴`.
- Masa, temperatura máxima, exposición y velocidad del tiempo ajustables. La masa cambia
  las distancias físicas y el tiempo; con distancias en r_g, la geometría visual es idéntica.
- **Vista cinematográfica**: encuadre cercano y desplazado, con la sombra en el lateral,
  cámara a 45 r_g y campo de visión de 20°. **Plano general** centra la escena a 80 r_g.
- **Color cinematográfico** aplica una paleta dorada. **Resplandor** añade bloom en HDR,
  calculado por separado a menor resolución. Se pueden desactivar para ver el color
  térmico aproximado y la imagen sin el efecto de lente; no cambian las geodésicas.
- La animación de las partículas incluye el retraso de propagación de la luz. El selector
  indica la aceleración temporal; **×1** es tiempo propio del observador sin aceleración.
- Desactivar la lente permite comparar con rayos rectos; desactivar Doppler elimina la
  asimetría debida al movimiento del gas. Son controles educativos.
- Guardar imagen exporta PNG y un JSON con parámetros físicos y opciones de visualización.

La emisión usa un **perfil térmico newtoniano idealizado con borde de torque nulo**;
no es un modelo Novikov–Thorne ni una simulación magnetohidrodinámica. Cada trazador
tiene posición orbital, fase, tamaño luminoso y brillo propios. La GPU consulta un pequeño
índice espacial para encontrar los trazadores próximos a cada cruce del rayo; sólo ocupa
18,9 MB en RAM. El coste de buscar partículas es acotado por píxel y no recorre el millón
de trazadores en cada imagen. Es una nube emisiva idealizada, sin simular colisiones
ni absorción del gas; la emisión se desvanece hacia el borde exterior.
Las posiciones iniciales y las estrellas son sintéticas, y el color aproxima Planck con
tres longitudes de onda.
La cámara representa un observador estático en cada posición: sus movimientos no
simulan la dinámica ni la aberración de una nave. Se truncan los rayos después de dos
vueltas y cuatro cruces por plano; las imágenes de orden superior se omiten.

Está inspirado visualmente en *Interstellar*, cuyo Gargantua usa **Kerr**, con rotación.
Esta versión no incluye spin ni arrastre del espacio-tiempo. Las fuentes y el alcance
también están disponibles en el botón **Física y fuentes**:
[Bruneton (2020)](https://arxiv.org/abs/2010.08735),
[James, von Tunzelmann, Franklin y Thorne (2015)](https://arxiv.org/abs/1502.03808),
[NASA: disco y lente gravitacional](https://www.nasa.gov/universe/nasa-visualization-shows-a-black-holes-warped-world/).

```sh
solar-atlas black-hole --smoke --screenshot exports/black-hole-window.png
```

La comprobación nativa mide la sombra frente a su tamaño analítico y verifica lente,
Doppler, arrastre, rueda, cambio de distancia, animación, densidad y pausa. Verifica que
una nube sin partículas coincide exactamente con el fondo: no queda un disco oculto.
En Apple M4, a 1126 × 739, la sombra en plano general y sin bloom midió **65,0 píxeles**,
frente a **65,24** esperados. En 30 imágenes de la vista cinematográfica con un millón
de partículas y bloom, renderizado más lectura síncrona tuvo mediana de unos **3 ms**.
Es una medición de esta vista, no una garantía de FPS. Informe en
`exports/black-hole-validation.json`. Las pruebas comprueban también el invariante
de las geodésicas, la captura crítica y la deflexión de Einstein en campo débil.

## Organización

```text
src/solar_atlas/
  data.py           Descargas, parsers, caché y manifiestos
  mechanics.py      Coordenadas físicas y cálculo de referencia
  render_data.py    Caché binaria de datos gráficos de todo el catálogo
  detail.py         Ajuste automático según el tiempo de dibujo
  black_hole_physics.py Geodésicas y escalas físicas de Schwarzschild
  black_hole.py      Vista integrada o independiente y renderizado relativista
  black_hole_particles.py Trazadores discretos y su índice espacial
  black_hole_validation.py Comprobación nativa del laboratorio
  galaxy_data.py     Modelo ilustrativo, muestra Gaia y almacenamiento SQLite
  galaxy.py          Mapa galáctico y transiciones entre escalas
  galaxy_validation.py Pruebas nativas de navegación y viajes
  renderer.py       Shaders y escena 3D
  navigation.py     Cámara en primera persona y movimiento
  ui.py             Interfaz PySide6
  palette.py        Colores y familias
  assets/colors.csv Colores por clase orbital
tests/              Comprobaciones científicas y de datos
```

Créditos completos en [ATTRIBUTION.md](ATTRIBUTION.md). Código propio bajo licencia MIT.
