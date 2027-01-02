---
paths:
  - "styles.py"
  - "app.py"
  - ".streamlit/config.toml"
---

# Estilos (CSS), menú lateral y configuración de Streamlit

## Aspecto

- **Aplicación de la paleta:**
  - **Marco y hoja:** con sesión iniciada, el azul `#1E293B` envuelve toda la ventana y el contenido (`stMain`) es una hoja `#F8F7F4` con esquinas de 20 px, separada `--marco` (12 px; 8 px hasta 768 px). Las reglas dependen de `.stApp:has([data-testid="stSidebar"])`: el inicio de sesión no tiene menú y no lleva marco. Un alto calculado con `100dvh` dentro de la hoja debe restar `var(--fuera-hoja)`.
  - **Margen a los lados del contenido** (desde 769 px): entre 1.25rem y 5rem según el ancho de la hoja, no de la ventana (el % es de `stMain`), así que se ajusta también al abrir el menú. Vale para todas las vistas; no ponerle otro a una sola.
  - **Barra superior del móvil** (hasta 768 px, con sesión iniciada): es `stHeader` en azul, de `--barra` (56 px) y fuera de la hoja, así que no se mueve con el scroll. Lleva a la izquierda el botón que abre el menú (`stExpandSidebarButton`, ícono `menu`) y en el centro el logo y el nombre, dibujados con `::after` (`%LOGO%` en `_RAW_CSS` se cambia por `LOGO_BLANCO`).
  - Sidebar oscuro (`--slate-charcoal`): `#1E293B` con texto inactivo `#E2E8F0`, separadores y hover `#334155`.
  - Ítem activo del menú: sin pastilla llena; velo dorado (`rgba(191,161,129,0.14)`) con esquinas de 10 px, marca dorada de 3 px a la izquierda, ícono `#BFA181` y texto blanco en negrita. «Mi Cuenta» abierta lleva el mismo velo en el pie.
  - Acentos (`--muted-gold`): `#BFA181` con texto `#1E293B` en negrita (`font-weight: 600`).
  - Esquinas: `border-radius: 10px` en tarjetas, botones, campos, pestañas y el ítem activo del menú.
  - Botones y pestañas: ver «Color de los botones» y «Pestañas» en `interfaz.md`.
  - Fondo principal (`--antique-white`): `#F8F7F4`.
  - Tarjetas de contenido (`--pure-white`): `#FFFFFF` con `box-shadow: 0 4px 20px rgba(0,0,0,0.05)` y borde `1px solid #E2E8F0`. Separadores de filas y tablas también en `#E2E8F0`.
  - Inputs y selectores: fondo `#F8F7F4`, borde `1px solid #94A3B8` (`--steel-mist`); al enfocar (`:focus`), borde `#1E293B` y fondo `#FFFFFF`.
- **Tipografía:**
  - Títulos (`h1`, `h2`, marca): `'Playfair Display', serif` en color `#1E293B`.
  - Cuerpo, navegación y controles: `'Inter', sans-serif`.
  - Labels de formularios: `0.7rem`, `text-transform: uppercase`, `letter-spacing: 1.2px`, `font-weight: 700`, `color: rgba(30, 41, 59, 0.7)` (0.7 para cumplir contraste WCAG AA a ese tamaño).

## Menú lateral y paso de hoja

- **Menú lateral:** íconos de línea Material Symbols (`:material/<nombre>:`), no emojis, uno distinto por opción. Las opciones de `MODULOS` en `app.py` son texto plano; el ícono de cada opción está en `ICONOS` y el de cada grupo en el segundo campo de `MODULOS`.
- **Panel lateral fijo:** el panel no se desplaza: la marca (`HOMETHINKS / PANEL DEL HOGAR`) queda arriba, el pie (`sb_pie` en `app.py`: perfil, familia activa y cerrar sesión) abajo y entre ellos el menú (`sb_menu`), que es la única parte con scroll. Los grupos se pliegan y empiezan cerrados: el título (`styles.render_sidebar_group()`) es un `<details>` propio dentro de `sb_grupo_<módulo>` y el CSS oculta los enlaces mientras no tenga `open`, sin volver a ejecutar la app. Vale igual con el menú contraído (es el mismo `<details>`: un grupo abierto sigue abierto al contraer). Un grupo cerrado que contiene la vista actual lleva el velo dorado. «Inicio», «Calendario» y «Familia y Miembros» van sin grupo (`DIRECTOS` en `app.py`, `sb_directo_<módulo>`), con el aspecto de un título de grupo. En cada grupo va primero lo de uso diario. El nombre del grupo es solo su título; `navegar()` usa la clave del módulo (`recetas` = «Cocina y compras», `deudas` = «Créditos y ahorro»). El título de cada página es el de su opción, con dos excepciones: «Inicio» muestra un saludo y «Usuarios» se titula «Administrador de Usuarios». «Mi Cuenta» no está en los grupos: se abre desde la foto y el nombre del pie (`sb_perfil`, con `navegar("cuenta", CUENTA)`).
- **Menú contraído:** el botón redondo del borde de la hoja (‹ / ›), con el mismo azul del menú, es el de Streamlit (`stSidebarCollapseButton` / `stExpandSidebarButton`), que recuerda el estado en el navegador. Desde 769 px, contraído, `styles.py` deja una tira de 72 px (`--ancho-tira`): logo, el ícono de cada grupo (dorado, con una flecha pequeña; al pulsarlo muestra u oculta los íconos de sus opciones), divisores entre grupos, foto y cerrar sesión; la familia activa se cambia con el menú abierto. Hasta 768 px se pliega con el mismo botón redondo, se oculta del todo y se abre desde la barra superior. El tooltip es el mismo nombre de la opción, que por eso va en negrita de Markdown (`**…**`, `_etiqueta_menu()`): se muestra con `position: fixed` para salir del recorte del scroll, así que ningún contenedor del panel debe llevar `transform` ni `filter`.
- **Paso de hoja:** al elegir con el puntero otra opción del menú lateral (también el logo y el perfil), la vista actual se levanta como una hoja de cuaderno, espera a que la nueva esté completa debajo (sin ejecución en curso ni elementos viejos durante `HOJA_CALMA_MS`; máximo `HOJA_ESPERA_MS`) y pasa en `HOJA_PASAR_MS` (1200). Es la View Transitions API del navegador: `_HOJA_SCRIPT` en `styles.py` (instalado una vez por carga) y el CSS «Paso de hoja» de `_RAW_CSS`; Python no interviene. Levantar es CSS y pasar es `html.animate()` sobre `::view-transition-*(ht-hoja)`; la animación en pausa de la página de abajo mantiene abierta la transición durante la espera. El clic se retiene hasta que el navegador fotografía la vista actual (máximo `HOJA_CLIC_MS`) y entonces se repite con `el.click()`: si no, una vista rápida llegaría antes que la foto. Un clic durante la espera cambia el destino de la misma hoja; mientras pasa, empieza otra. La perspectiva del giro (`--ht-perspectiva`) crece con el ancho de la ventana: con un valor fijo, en pantallas grandes el borde de la hoja no llegaba a verse. `data-ht-paso` en `html` dura lo que la transición; `data-ht-hoja` es `cargando` (contenido oculto) o `llegando` (se agotó la espera). Los elementos con `view-transition-name` no reciben clics mientras dura: el menú de escritorio no debe llevarlo. Sin animación con el teclado, desde los accesos del Dashboard o en navegadores sin esa API; con movimiento reducido es un fundido. Revisar al actualizar Streamlit: depende de `stRadioOption`, `data-selected`, `data-stale`, `data-collapsed` y `data-test-script-state`.

## Campos numéricos

- **Miles en los campos numéricos:** todo `st.number_input` muestra los puntos de miles desde 1.000, sin código por campo (`_MILES_SCRIPT` y «Miles en los campos numéricos» en `styles.py`): sobre el campo cuando no se escribe en él (`data-ht-miles`) y en una etiqueta encima (`.ht-miles`) mientras se escribe. Es solo dibujo: nunca escribir puntos en el valor del campo, porque Streamlit leería `1.500.000` como 1,5. Revisar al actualizar Streamlit: depende de `stNumberInputContainer` y de que React copie el valor al atributo `value`.
- **Sumas en los campos numéricos:** en todo `st.number_input` se puede escribir `12000+8500` (también en `_MILES_SCRIPT`): el `+` guarda el número y vacía el campo para el siguiente, y al salir, con Enter o con `=` queda el total; Python solo recibe ese total. Lo acumulado se dibuja a la izquierda (`data-ht-suma`) y la operación en la etiqueta de arriba. En pantallas táctiles la etiqueta trae «+ Sumar», solo en campos con paso mayor que 1 (dinero). Lleva `data-react-aria-top-layer` para funcionar sobre las ventanas (`st.dialog` deja inactivo lo de afuera). La ayuda de los montos principales es `AYUDA_SUMA` (`views/finanzas`).
- **Entrar a un campo numérico selecciona todo** (también en `_MILES_SCRIPT`: `focusin` y el primer clic): sin eso, un clic en «0,00» dejaba el cursor al final y escribir 20 guardaba 0,002. El segundo clic ubica el cursor. En `services.py`, el monto de un movimiento, transferencia, compra, recurrente, préstamo o CDT se valida con `_importe()`, que rechaza lo que redondeado al centavo queda en cero.

## Nube, táctil y selectores CSS

- **Insignias de la nube:** Streamlit Community Cloud pone dos insignias (46 px de alto) sobre la esquina inferior derecha. `_NUBE_SCRIPT` de `styles.py` marca `html` con `data-ht-nube` solo allí, y las barras fijas de abajo suben con esa marca: `art_pie` en el móvil (en pantallas anchas no es fija) y `lc_m_pie` en cualquier ancho. Una barra fija nueva abajo debe agregarse a esa regla.
- **Táctil y hover:** todo `:hover` nuevo va dentro de `@media (hover: hover) and (pointer: fine)` (en el móvil se queda pegado). Las transiciones nombran propiedades concretas, nunca `all`, con `var(--ease-out)` para respuestas al presionar. Los tamaños táctiles (16 px en campos, 44 px en botones) van en el bloque `@media (pointer: coarse)` al final de `styles.py`.
- **Selectores CSS de Streamlit (≥ 1.5x):**
  - Tarjeta de `st.container(border=True)`: `stLayoutWrapper > stVerticalBlock[data-test-scroll-behavior]`.
  - Inputs: `stTextInputRootElement`, `stNumberInputContainer`, `stDateInputField`, `stTextAreaRootElement`, y `[role="group"]` dentro de `stSelectbox` / `stMultiSelect`.
  - `data-baseweb` ya no existe en estos controles.
  - `position: sticky` se aplica al `stLayoutWrapper` padre del contenedor con `key`, no al contenedor.

## Configuración de Streamlit

- `.streamlit/config.toml` tiene `client.toolbarMode = "viewer"`: sin menús de desarrollo (Deploy, Rerun, Clear cache), tampoco desde localhost. Para recargar tras un cambio, recargar la página o reiniciar.
- `browser.gatherUsageStats = false` (sin estadísticas de uso a Streamlit) y `server.maxUploadSize = 10` (MB, para la carga masiva). `defusedxml` (en `requirements.txt`) hace que openpyxl rechace los .xlsx con entidades XML (`openpyxl.xml.DEFUSEDXML`); openpyxl lo detecta al importarse, así que tras instalarlo hay que reiniciar.
- `client.showErrorDetails = "none"`: un error no previsto muestra solo el aviso genérico de Streamlit (en inglés); tipo, mensaje y traza van a la consola del servidor. Para depurar en el navegador, poner `"full"` temporalmente. Los mensajes para el usuario van siempre como `svc.ServiceError`.
- `.streamlit/config.toml` mapea los colores de Streamlit (`redColor`, `greenColor`, `yellowColor`, `blueColor`, `borderColor`, `linkColor`, `chartCategoricalColors`) a esta paleta, para que `st.error`, `st.success`, `st.warning`, `st.info` y los deltas de `st.metric` no usen el rojo ni el verde por defecto.
