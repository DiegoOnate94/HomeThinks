---
paths:
  - "views/despensa.py"
  - "views/recetario.py"
  - "views/menu.py"
---

# Despensa, recetario y planificador

## Productos comunes

- «Elige tus productos» (`ventana_productos_comunes()` en `views/despensa.py`) propone `svc.PRODUCTOS_COMUNES` ya elegidos y los guarda con `svc.crear_productos_comunes()`: sin precio, existencias ni mínimo (para no dar alertas de bajo stock), y los de Aseo no comestibles. Se abre desde «Primeros pasos» y desde la despensa vacía.
- `svc.productos_sugeridos()` solo propone los pasillos que tiene la familia (si no tiene ninguno de la lista, todos) y omite los nombres que ya existen, también de artículos eliminados. Los pasillos de `PRODUCTOS_COMUNES` deben llamarse igual que las subcategorías de Mercado en `GRUPOS_SUGERIDOS`.

## Artículo nuevo desde una receta

- En «Editar receta», «¿No está en la lista? Crear un artículo» (`form_articulo_ingrediente()` en `views/recetario.py`) llama a `svc.crear_articulo_ingrediente()`: crea el artículo (siempre comestible) y lo agrega a la receta en una sola transacción. Un error se muestra junto al formulario y conserva lo escrito.

## Vista de la semana

- **Vista de la semana del Planificador** (`grilla_semana()` en `views/menu.py`, hasta 14 días): cada comida es un botón que abre `ventana_comida()` (preparar, editar, quitar), así que no se repite en una lista debajo; un rango más largo sale solo como tarjetas por día. Se dibuja una columna por día, con el encabezado y exactamente un elemento por momento: `styles.py` (`menu_grilla_<n.º de momentos>`) las alinea con `display: contents`, y agregar otro elemento a una columna descuadra las filas. En el teléfono cada día es un bloque con sus comidas.

## Consultas de estas pantallas

- Artículos y Despensa pide una vez `listar_articulos(incluir_inactivos=True)` y de ahí saca los pasillos del filtro (`pasillos_de_articulos()`), los activos y los filtros (`filtrar_articulos()`): un filtro nuevo va ahí, no en otra consulta.
- Recetario: `listar_recetas()` y `obtener_receta()` traen los ingredientes y sus artículos en la misma consulta (son pocos por receta). La ventana de editar saca los comestibles de un solo `listar_articulos(incluir_inactivos=True)` y los pasillos de `listar_pasillos()`.
- Planificador de Menú: la página solo pide `listar_menu()` (y `hay_recetas()` si el rango está vacío). Las recetas se piden en sus ventanas, con `listar_recetas(con_ingredientes=False)`; los ingredientes de una comida los trae `_get_menu_dia()`, en una consulta.
