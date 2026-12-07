# Créditos y procedencia

Este proyecto tiene implementación propia.
La licencia MIT de este repositorio se aplica a su código propio; las fuentes externas
conservan sus condiciones originales y sus atribuciones.

Los elementos de cuerpos menores proceden de **NASA/JPL Small-Body Database**:

- [SBDB Query API](https://ssd-api.jpl.nasa.gov/doc/sbdb_query.html)
- [Clases y filtros oficiales](https://ssd-api.jpl.nasa.gov/doc/sbdb_filter.html)

Los vectores y elementos de los planetas proceden de **NASA/JPL Horizons**:

- [Horizons API](https://ssd-api.jpl.nasa.gov/doc/horizons.html)
- [Documentación científica](https://ssd.jpl.nasa.gov/horizons/manual.html)

Los manifiestos locales registran URLs exactas, parámetros, fecha UTC de descarga,
firma/versiones del servicio y SHA-256 de las respuestas comprimidas. La aplicación no
está afiliada con NASA/JPL.

El shader de etiquetas en perspectiva adapta la estructura del shader de texto de
**VisPy**, distribuido bajo BSD de tres cláusulas. Su aviso se conserva en
`LICENSES/VisPy.txt`; las dependencias instaladas conservan sus respectivas licencias.

El laboratorio de agujero negro implementa las geodésicas de Schwarzschild y un disco
térmico idealizado. No utiliza imágenes ni datos de un agujero negro observado; el fondo
estelar y las posiciones iniciales de las partículas son sintéticos. Las partículas son
trazadores en órbitas circulares, con emisión idealizada; no se simula la dinámica del gas.
Referencias físicas y de renderizado:

- [Eric Bruneton: Real-time High-Quality Rendering of Non-Rotating Black Holes (2020)](https://arxiv.org/abs/2010.08735)
- [James, von Tunzelmann, Franklin y Thorne: Gravitational Lensing by Spinning Black Holes (2015)](https://arxiv.org/abs/1502.03808)
- [NASA: A Black Hole’s Warped World](https://www.nasa.gov/universe/nasa-visualization-shows-a-black-holes-warped-world/)

La implementación es propia; se citan las ecuaciones y el enfoque de precálculo,
sin incorporar código ni recursos gráficos externos.

El mapa de la Vía Láctea utiliza una reconstrucción propia de partículas, ilustrativa
y estática, cuya estructura conceptual toma como referencia
[NASA/Spitzer](https://science.nasa.gov/resource/the-milky-way-galaxy/). No utiliza imágenes
de NASA como textura ni presenta las partículas sintéticas como estrellas medidas.
La masa de referencia de Sagittarius A* y la distancia al Sol proceden de
[ESO/GRAVITY (2021)](https://www.eso.org/public/news/eso2119/).
La vista cercana al agujero negro sigue siendo una simulación idealizada; no una
reconstrucción del disco observado de Sagittarius A*.

La muestra de estrellas cercanas procede del [Archivo ESA/Gaia DR3](https://gea.esac.esa.int/archive/).
Este trabajo utiliza datos de la misión Gaia de ESA, procesados por el consorcio
Gaia Data Processing and Analysis Consortium (DPAC), cuyo apoyo procede de instituciones
nacionales participantes en su acuerdo multilateral. Crédito: **ESA/Gaia/DPAC**.
Los datos conservan sus [condiciones y reconocimiento originales](https://www.cosmos.esa.int/web/gaia/acknowledge),
independientemente de la licencia del código. SQLite registra la consulta ADQL, fecha,
SHA-256, época, filtro de calidad y marco utilizado, y conserva la respuesta oficial
comprimida. Las distancias son inversas de paralaje sin corrección del cero y la
muestra de hasta 12.000 estrellas brillantes no es un censo completo.
