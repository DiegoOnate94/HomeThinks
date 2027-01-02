---
paths:
  - "app.py"
  - "styles.py"
  - "views/**/*.py"
---

# Convenciones de la interfaz

## Base de toda vista

- **Regla de implementación UI:** toda vista (`views/`) importa `styles.py` y encapsula formularios y bloques en `st.container(border=True)`, sin `key` (con `key` no recibe el estilo de tarjeta). Un fragmento suelto ya se ve como tarjeta: no ponerle otra dentro.
- **Encabezados:** toda vista usa `styles.render_page_header(titulo, subtitulo)`, con título sin emoji y un subtítulo corto. Nunca `st.header`.
- **Navegación:** si se renombra una opción del menú en `app.py`, actualizar también `IR` en `views/inicio.py`, `OPCION_TARJETAS` y «Ir a Recurrentes» en `views/finanzas/__init__.py`, que navegan por el texto exacto de la opción.
- **Error boundary:** `seccion_segura(nombre, db)` de `views/common.py` (context manager). Si el bloque falla muestra en su lugar un aviso en español (`.ht-error-card` en `styles.py`, «No se pudo mostrar {nombre}» con un código de referencia), escribe la traza en la consola con ese código (logger `homethinks`), hace `db.rollback()` y deja seguir al resto de la página; un `ServiceError` sin atrapar se muestra con su mensaje. `st.rerun()`/`st.stop()` pasan (heredan de `BaseException`). Envuelve la vista en `app.py` y cada tarjeta del Dashboard (`views/inicio.py`); toda tarjeta nueva del Dashboard va dentro de una.

## Colores

- **Paleta cerrada (diciembre 2026):** solo estos colores, definidos como constantes en `styles.py` y como variables CSS. No escribir hex sueltos en las vistas: usar `styles.ROJO`, `styles.VERDE`, etc.
  - `#1E293B` azul principal · `#334155` azul claro principal · `#FFFFFF` blanco · `#F8F7F4` fondo · `#E2E8F0` bordes · `#BFA181` dorado · `#64748B` texto secundario · `#94A3B8` azul texto.
  - Semánticos: `#15803D` verde (ingresos, bajadas de precio, éxito), `#BE123C` rojo (errores, alertas, subidas de precio), `#B45309` amarillo (advertencias), `#0369A1` azul (información, enlaces). Fondos de chips y alertas: el mismo color con opacidad 0.08 y borde 0.35.
  - Chips: `.ht-chip`, `.ht-chip-gold`, `.ht-chip-ok`, `.ht-chip-warn`, `.ht-chip-alert`, `.ht-chip-info`. Montos: `.ht-amount-in` (verde) y `.ht-amount-out` (rojo).
- **Colores:** el color por defecto es `#BFA181` (`svc.COLOR_DEFECTO`). Para mostrar el color de recetas o categorías usar `color_ui()` de `views/common.py`, que muestra el azul antiguo `#4F8BF9` (`svc.COLOR_DEFECTO_ANTERIOR`) como dorado.

## Textos, cifras y fechas

- **Textos:** palabras de uso común en la interfaz («registrar», «terminar compra»); nunca nombres de campos ni términos contables como «asentar» o «abastecer».
- **Mismo nombre para lo mismo:** «artículos» (no «ítems»), «sin inventario» (no «compra manual»), «Gastado» (no «Ejecutado»), y «rubro» para lo que agrupa categorías («etiqueta» es solo la del reparto de compras con tarjeta).
- **Cifras y fechas:** montos con `moneda()` / `svc.fmt_monto()` (el signo va antes del símbolo, sin «-0» y sin código de moneda: el símbolo ya la distingue); cantidades con `svc.fmt_cantidad()` (coma decimal), nunca `:g` salvo en las `key`; días relativos con `cuando()` de `views/common.py` («hoy», «mañana», «ayer»).
- **Porcentajes:** usar `porcentaje()` de `views/common.py` (coma decimal: `12,3 %`). No usar `:.1f %` ni `:.1%`.
- **Montos sin dato:** mostrar `Sin precio` (o equivalente) en lugar de `$ 0` cuando falta la información.
- **Mes de las finanzas:** puede empezar en un día distinto del 1 (`Familia.FamiliaDiaInicioMes`, se edita con `ajuste_inicio_mes()` en Dashboard y Presupuestos). Nunca calcular el mes en curso con `hoy.year`/`hoy.month`: usar `svc.periodo_de_fecha(reloj.hoy(), svc.dia_inicio_mes(db, familia_id))`, y `rango_periodo()` de `views/common.py` para mostrar las fechas. El periodo lleva el nombre del mes con la mayor parte de sus días (`svc.periodo_mes()`; los topes se guardan con ese nombre, no cambiar la regla): si no empieza el día 1 (`mes_corrido()`), «Enero» el 27 de diciembre confunde, así que se muestran las fechas junto al nombre o se dice «del mes».

## Íconos, botones y pestañas

- **Íconos en las vistas:** sin emojis. En etiquetas de botones, pestañas, expanders, popovers, métricas, Markdown y captions usar `:material/<nombre>:` (para estados, con color: `:red[:material/error:]`, `:orange[:material/warning:]`, `:green[:material/check_circle:]`). En HTML en bloque (`<div>`, tablas) usar `icono_html()` de `views/common.py`. Los selectores, multiselect y tablas (`st.dataframe`) no muestran íconos: ahí va texto plano, y la cuenta principal se marca con `★`. Validar nombres contra `streamlit.material_icon_names.ALL_MATERIAL_ICONS`.
- **Botones:** la acción principal lleva `type="primary"`, una sola visible por vista o bloque. Los botones que se repiten (uno por fila o por categoría) van como secundarios.
- **Color de los botones:** lo decide el ícono de la etiqueta, no la vista (listas `ICONOS_ACCION` e `ICONOS_ELIMINAR` en `styles.py`).
  - Principal: `type="primary"`, fondo `#1E293B` y texto `#FFFFFF` en negrita (`font-weight: 600`).
  - Secundario (editar, opciones, navegar, cancelar): fondo transparente, borde `1px solid #94A3B8` y texto `#1E293B`.
  - Acción sobre un registro (`payments`, `check_circle`, `add`, `savings`, `flag`, `add_shopping_cart`, `checklist`, `refresh`, `play_arrow`): fondo y borde dorado lleno `#BFA181`, texto `#1E293B` en negrita (al pasar el mouse se oscurece un poco).
  - Eliminar, anular, quitar (`delete`, `block`, `cancel`, `close`): rojo lleno `#BE123C` con texto blanco en negrita (el estilo de «Eliminar receta»), sean secundarios, popovers o el que confirma con `type="primary"`. Todo botón que borre o anule debe llevar uno de estos íconos, también el de confirmar.
- **Pestañas (`st.tabs`):** píldoras: la elegida con fondo `#BFA181`, texto `#1E293B` en negrita, sin subrayado.
- **Botones del encabezado:** una sola distribución para todas las vistas: a la derecha del título y, en el teléfono, debajo en una cuadrícula de dos por línea del mismo tamaño, con el principal primero (reglas de `[class*="_encabezado"]` en `styles.py`). No agregar excepciones por vista; un texto nuevo debe caber en media línea a 360 px.

## Ventanas

- **Ventanas corredizas:** en todas las pantallas, crear, importar, editar y las acciones sobre un registro («Opciones», pagar, abonar, copiar, ordenar, pasar compras al próximo corte…) se abren en `st.dialog(..., width="medium", position="right")`, panel a todo el alto que entra desde la derecha.
  - Los botones que crean van arriba a la derecha, en el contenedor `<prefijo>_encabezado`, y el contenido de la ventana en uno `<prefijo>_drawer_*`, al que `styles.py` le da fondo blanco. Una pantalla nueva necesita su prefijo en las dos reglas. Prefijos: `art` (Despensa), `rec` (Recetario), `menu` (Planificador), `lc` (Compras), `cta` (Mis Cuentas), `trx` (Transacciones), `tcr` (Tarjetas), `pre` (Presupuestos), `cat` (Categorías), `rcr` (Recurrentes), `cred` (Créditos), `prs` (Préstamos), `cdt` (CDT), `hog` (Familia y Miembros), `mic` (Mi Cuenta), `cal` (Calendario), `usr` (Usuarios) e `ini` (Inicio).
  - No son corredizas: las ventanas cortas de consulta (las recetas de un artículo en Compras; la comida y el día en Inicio), que van centradas, y las confirmaciones de eliminar o anular y los ajustes de un movimiento en Transacciones, que van en `st.popover`.
  - Las que consultan la BD leen con `sesion_ventana()`, porque se vuelven a ejecutar solas: al abrirse usan la sesión de la página (la presta `sesion_pagina()` en `app.py`) y después una propia. `panel_carga_masiva(..., en_ventana=True)` la dibuja sin expander.

## Selectores, tablas y campos

- **Selectores con texto que cambia:** un `st.selectbox` que queda en la página (no dentro de una ventana corrediza) y cuyas opciones muestran datos que cambian al guardar (saldo, cupo, número de ítems) va con `selector_id()` de `views/common.py`, no con `st.selectbox`. Streamlit guarda el texto de la opción: si cambia, el estado queda con el texto viejo en vez del id y el selector vuelve a la primera opción. Para leer la opción antes de dibujar el selector, llamar antes a `restaurar_seleccion()` (como el encabezado de Tarjetas). Ejemplos: Tarjetas (`fin_tar_tarjeta`) y en Compras la lista (`lc_lista`, con `ir_a_nuevas=True` para mostrar una lista recién creada) y la cuenta de pago.
- **Selectores que admiten un nombre nuevo (`accept_new_options`):** lo escrito se conserva al pasar a otro campo, sin pulsar Enter (`_NUEVOS_SCRIPT` en `styles.py`, sin código por campo). Revisar al actualizar Streamlit: depende de la opción `data-key="__creatable__"` de la lista.
- **Selectores con la opción `None`:** un `st.selectbox` con `None` entre sus opciones («Sin categoría», «Ninguna»…) debe llevar `placeholder=` con ese mismo texto: al volver a dibujarse, Streamlit toma `None` como «sin selección» y mostraría «Choose an option».
- **Tablas con selección:** un `st.dataframe(on_select=...)` guarda la fila elegida por posición. Su `key` debe llevar `firma_filas()` de `views/common.py` con los ids de las filas (como Tarjetas, Recurrentes y Transacciones): si entra una fila o cambia el orden, la tabla se recrea sin selección y Editar o Anular no actúan sobre otro registro.
- **Campos con valor de la BD en la página:** con `key` fija, Streamlit ignora un `value=` nuevo. Si el dato puede cambiar desde otra acción de la misma página (una ventana, «Agregar marcados», «Recalcular»), el valor guardado va en la clave (`stk_{id}_{n}_{stock}` en Despensa, `lc_cant_{id}_{cantidad}` en Compras). Para volver a mostrar el valor guardado, asignarlo (`st.session_state[key] = valor`, en un callback o antes de dibujar el campo): borrar la clave no actualiza el navegador, que sigue mostrando y enviando el valor anterior.

## Avisos y móvil

- **Avisos tras guardar:** usar `flash()` de `views/common.py` (se muestra animado arriba de la vista). Si la acción se lanza desde abajo de la página (barra fija), pasar `toast=` para que el resultado se vea sin mover el scroll.
- **Móvil:** para reacomodar columnas, envolver la fila en `st.container(key=...)` y escribir el CSS en `styles.py` dentro de `@media (max-width: 640px)` sobre `.st-key-<key>`. Ejemplos existentes: `art_row_*` (Despensa), `menu_cal_grid` (calendario), `ini_kpis` (KPIs de dos en dos).
