---
paths:
  - "services.py"
  - "app.py"
  - "views/**/*.py"
---

# Rendimiento y consultas

## Consultas

- **Consultas:** PostgreSQL sí exige las claves foráneas (SQLite no), y cada consulta cuesta un viaje por la red: evitar consultas por fila. Para totales de varios meses usar `totales_meses()` (una sola consulta), no `totales_mes()` en un ciclo; `_vencimientos()` recibe las listas que `resumen_inicio()` ya consultó. En las listas, cargar las relaciones a un solo registro (cuenta, moneda, titular, categoría) con `joinedload` (van en la misma consulta) y solo las colecciones con `selectinload` (una consulta más cada una). Una página pide `listar_cuentas()` una vez y la pasa a sus secciones; con `incluir_tarjetas_ocultas=True`, `sin_tarjetas_ocultas()` saca de ahí la lista visible. Solo funciones SQL estándar (`func.lower`, `count`, `sum`, `coalesce`…; la única excepción es `ajustar_secuencias()`, que usa las de PostgreSQL y solo actúa allí), `group_by` con todas las columnas no agregadas.

## Menos viajes a la base

- **Menos viajes a la base:** `app.py` abre una sola `SessionLocal()` por ejecución y la pasa a todo (acceso, menú y vista): con PostgreSQL cada sesión cuesta unos tres viajes más. No abrir otra para leer; las ventanas y los fragmentos que consultan, que también se ejecutan solos, usan `with sesion_ventana() as db` (`views/sesion.py`), que toma la de la página si se está dibujando. Hay tres tipos de fragmento: los de botones que abren ventanas no consultan; los de listas ya cargadas (`detalle_lista_pendiente()`, `filas_lista_comprada()`, `proyeccion_abonos()`) tampoco, y usan los objetos de la página; los que cambian de datos por su cuenta (`_menu_dias()`) consultan con `sesion_ventana()`. Guardar siempre con `SessionLocal()` aparte (`ejecutar()`). `_memoria(db)` de `services.py` guarda en esa sesión lo ya consultado (usuario, familias y rol, día de inicio del mes, cuentas ocultas, filtro de movimientos, solicitudes) y se vacía al guardar o deshacer; los permisos de escritura no se leen de ahí (`rol_en_familia()`; para dibujar, `rol_para_mostrar()`).
  - Para varias tarjetas usar `estados_cuenta_tarjetas()`, y para varias cuentas `familias_compartidas_de()`: nunca `estado_cuenta_tarjeta()` ni `familias_compartidas()` en un ciclo. `estado_cuenta_tarjeta()` usa la misma función, así que el cálculo está en un solo lugar.
  - **Ventanas sin recargar la página de detrás:** en todas las pantallas (también los días del calendario del Dashboard, `_dias_mes()`), los botones que abren una ventana van en un `st.fragment`, así que al pulsarlos solo se ejecutan ellos y la ventana. Para un botón suelto (uno por fila, por ejemplo) usar `boton_ventana(etiqueta, abrir, *args, key=)` de `views/common.py`; los encabezados y los grupos de botones (`acciones_cuenta()`, `acciones_credito()`, `acciones_cdt()`…) son fragmentos propios. Nunca devolver «se pulsó» para abrir la ventana al final de la página. El Planificador deja el rango que se ve en `RANGO_VENTANAS`, que su encabezado lee al pulsar. Un fragmento así recibe valores simples (id y nombre), no consulta y se dibuja dentro de un contenedor `ht_frag_*` (o `lc_zona_encabezado`, `cta_acc_*`, `bol_row_*`), porque si no `styles.py` le daría aspecto de tarjeta. Lo que guarda debe terminar en `st.rerun()`; una ventana que guarda sin cerrarse («Marcar faltantes», «Ordenar cuentas», editar una receta) lleva `on_dismiss=pedir_recarga`, y su fragmento empieza con `recargar_si_pedido()` (`views/common.py`; `boton_ventana()` ya lo hace): con `on_dismiss="rerun"` solo se recargaría el fragmento.
  - Si la página ya tiene la lista, derivar de ella: `cuenta_principal(cuentas)`, `subcategoria_despensa(subcategorias)`, `listar_por_comprar(activos=)`, `pasillos_por_subcategoria(pasillos_con_subcategoria(...))`, `listar_prestamos(tipo=None)` (ambos tipos).
  - Una lista que carga la cuenta de cada registro (CDT, créditos…) con `populate_existing` deja esa cuenta sin sus bolsillos cargados: consultarla antes que `listar_cuentas()` si luego se muestran los bolsillos.

## Memoria del proceso

- **Limpieza de memoria:** Streamlit termina cada ejecución con `gc.collect(2)`, que recorría todo lo cargado (unos 70 ms en local, más en la nube) antes de que llegara el aviso de «terminado» que espera el paso de hoja. `_apartar_memoria()` (última línea de `app.py`) lo saca de ese recorrido con `gc.freeze()`, una vez por proceso y de nuevo si se vuelven a importar los módulos (`id(svc)`), con `unfreeze()` y `collect()` antes para liberar los anteriores. Dejarla al final, con la primera página ya dibujada, y no desactivar `runner.postScriptGC`.
