---
paths:
  - "views/inicio.py"
  - "views/calendario.py"
---

# Inicio (Dashboard) y Calendario

## Calendario del hogar

- Opción «Calendario», sin grupo en el menú (`views/calendario.py`, ícono `event_note`). Tabla `CalendarioNota` por familia: `CalendarioNotaTipo` `E` = Evento, `N` = Nota (`svc.TIPOS_CALENDARIO`); `CalendarioNotaHora` en NULL = todo el día. `CalendarioNotaColor` (`#RRGGBB`) en NULL = color del tipo; en el formulario se elige con `st.pills` entre `styles.COLORES_CALENDARIO` (colores de la paleta, cada opción con su muestra dibujada por `_css_colores_calendario()` en `styles.py`, sobre `st-key-cal_colores_*`).
- Servicios: `listar_calendario`, `proximas_notas_calendario` (filtra las notas ya cargadas; `svc.DIAS_PROXIMOS_CALENDARIO` = 14), `crear_nota_calendario`, `actualizar_nota_calendario`, `eliminar_nota_calendario`.
- Mes en grilla de 7 columnas (`cal_grid`, cada día en `cal_d_<fecha>`): en escritorio muestra hasta dos títulos por día y en el móvil solo puntos (eventos azul `#0369A1`, notas dorado). Al lado, el día elegido con editar (ventana corrediza) y eliminar; «Nueva nota o evento» arriba a la derecha (`cal_btn_nuevo`, de entrada en el día elegido) abre el formulario en su ventana. Con rol `L` no se ven.

## Dashboard

- **Dashboard en el teléfono:** las secciones van en el mismo orden que en pantallas anchas (menú, calendario, periodo y KPIs, gráficos, vencimientos, presupuesto, cocina), por decisión del usuario: `styles.py` no lo cambia. Solo oculta la segunda fila de KPIs (`ini_kpis_extra`) y del calendario deja la semana de hoy y la siguiente.
- **Dashboard sin datos repetidos:** cada cifra sale una sola vez. Los vencimientos van en su tarjeta (sin KPI con el conteo) y el total de gastos en «Gastos del mes» (no en el centro de la dona).
- **Dashboard, primera fila** (antes del periodo y los KPIs), en `views/inicio.py`:
  - `_menu_dias()` (columna ancha, `st.columns([3, 2])`): `DIAS_MENU` (5) días desde hoy, que se corren de a un día con las flechas del encabezado (`ini_menu_nav`, «Hoy» vuelve; el corrimiento va en `K_MENU`). Es un `st.fragment`: lee con `sesion_ventana()`, así cambiar de día no vuelve a consultar todo el Dashboard; recibe solo valores simples, su contenedor ya se ve como tarjeta (sin `st.container(border=True)`) y un botón que navega necesita `st.rerun()`. En grilla días × momentos como la «Vista de la semana» del Planificador (`grilla_semana`, `MOMENTOS_GRILLA`), hecha con columnas en `ini_semana` (ancho mínimo por día; si no cabe se desplaza de lado con el momento fijo). Cada comida es un botón `tertiary` (`ini_comida_<id>`; ya preparada, `ini_hecha_<id>`, tachada y atenuada) con el borde del color de su receta (un `<style>` por comida, con `st.html`), que abre `_ventana_comida()` (`st.dialog` centrado): «Marcar como preparada» / «Desmarcar» (`preparar_comida` / `desmarcar_comida` de `views/menu.py`, que descuentan o reponen el stock) y «Abrir el planificador» (`_ir_menu()`, que pone `CLAVE_RANGO` en la semana de esa comida). Con rol `L` solo se ve y se navega.
  - **Primeros pasos** (`_guia()`, encima del menú): siete pasos (`GUIA` y `svc.PASOS_GUIA`; los que abren una ventana, en `VENTANAS_GUIA`) que se marcan solos con lo que la familia ya registró. Sale mientras falte alguno y nadie la haya ocultado (`svc.ocultar_guia()`, tabla `FamiliaGuiaOculta`: vale para toda la familia); no con rol `L`. No cuesta consultas: lo hecho viene en `_columnas_uso()`, con las cuentas. Un paso nuevo va en los tres sitios.
  - `_calendario()`: mes en curso con un botón `tertiary` por día (`ini_cd_<fecha>` con sufijos `_hoy`, `_ev` = con evento, `_no` = solo notas, `_ve` = con vencimientos, que `styles.py` usa para el círculo de hoy, el punto azul o dorado y la raya gris) y debajo las tres próximas notas. Los vencimientos son los tipos de `EN_CALENDARIO`: recurrentes por registrar y el próximo pago de cada crédito, tarjeta y préstamo; los CDT salen solo en «Próximos vencimientos», por decisión del usuario. Se toman de `ResumenInicio.vencimientos`, sin otra consulta y con la misma privacidad (monto `None` = no se muestra) (`DIAS_VENCIMIENTOS` = 30 alcanza hasta el fin del mes; no bajarlo). Cada día abre `_ventana_dia()`: sus notas, eventos y vencimientos (con un botón a la pantalla de cada tipo), «Agregar nota o evento» y «Ver en el calendario» (`_ir_calendario()`: fija `cal_dia`/`cal_mes` y, para agregar, `calendario.ABRIR_NUEVA`, que `render()` del Calendario consume para abrir `ventana_nueva`).
  - Los botones de las ventanas navegan con `on_click` (el estado del menú lateral solo se cambia en callbacks) y luego `st.rerun()` para salir del fragmento del diálogo. Su contenido va en `ini_drawer_*` (fondo blanco).

## Consultas de estas pantallas

- El Dashboard (`resumen_inicio()`) usa variantes que ahorran consultas: `totales_y_categorias()` (tendencia y gastos por categoría), `articulos_por_atender()` (bajo stock y por comprar), `listar_cuentas(incluir_inactivas=True, con_bolsillos=False)` (anota de paso las cuentas ocultas) y `listar_menu()` (sin ingredientes). La consulta de cuentas lleva `con_uso=True`: averigua de paso (`_columnas_uso()`) si la familia tiene créditos, CDT, préstamos y recurrentes, y con `_en_uso()` no se piden los que no tiene. Sus filtros de estado deben ser los de cada `listar_*`.
- Calendario: `listar_calendario(..., dia=)` trae en la misma consulta el mes y el día elegido, que puede ser de otro mes; la ventana de editar recibe la nota ya cargada y no consulta.
