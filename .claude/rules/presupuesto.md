---
paths:
  - "views/presupuestos.py"
  - "views/finanzas/__init__.py"
  - "views/despensa.py"
  - "views/compras.py"
---

# Presupuesto y categorías

## Gastos que cuentan en el presupuesto

- Un gasto cuenta en el presupuesto si su subcategoría tiene tope en el mes del gasto y `Movimiento.MovimientoAfectaPresupuesto` es verdadero (por defecto). En falso, el gasto sigue en los gastos del mes y en el saldo, pero no suma al tope y sale en «gastos sin presupuesto». Toda consulta nueva de ejecución del presupuesto debe filtrarlo (como `obtener_ejecucion_presupuesto`, `gasto_sin_presupuesto` y `_filtro_movimientos`).
- En Transacciones, la columna «Presupuesto» (`svc.estado_presupuesto_movimientos`, códigos `svc.ESTADOS_PRESUPUESTO`: Cuenta, Excluido, Sin tope, Sin subcategoría) lo muestra para movimientos y compras con tarjeta. Se cambia con el interruptor «Cuenta en el presupuesto» (`toggle_presupuesto()` en `views/finanzas/__init__.py`): en «Subcategoría y presupuesto» del movimiento (`actualizar_subcategoria_movimiento(..., afecta_presupuesto=)`) y en «Editar compra» (`actualizar_compra_tarjeta(..., afecta_presupuesto=)`). Solo gastos; en una cuenta privada, solo su titular. No se propaga a las copias de cuentas compartidas (como la clasificación).

## Pasillos y categorías del presupuesto

- Un pasillo no tiene tabla propia: existe si lo usa un artículo o si tiene subcategoría (`PasilloSubCategoria`), aunque aún no tenga artículos. Para elegir un pasillo, `svc.listar_pasillos()` (todos); para filtrar artículos, `pasillos_de_articulos()` (solo los que tienen).
- Cada pasillo (`Articulo.ArticuloPasillo`) se asocia a una subcategoría de gasto en la tabla `PasilloSubCategoria` (`FamiliaId`, `PasilloNombre`, `SubCategoriaId`): un pasillo tiene una sola, varias pueden compartirla. Se elige en Artículos y Despensa › botón «Pasillos» (`ventana_pasillos()` en `views/despensa.py`, ventana `art_drawer_pasillos`), que guarda con `svc.asignar_subcategorias_pasillos()`. Categorías muestra bajo cada subcategoría sus pasillos (`pasillos_por_subcategoria`) y avisa de los pasillos sin categoría.
- Al cerrar una lista (o «Registrar este gasto en Finanzas»), `mapa_pasillos()` reparte el costo: un Gasto por subcategoría según el pasillo de cada artículo (`repartir_gasto_lista`), así cada pasillo cuenta en su presupuesto. Lo de pasillos sin categoría va a la subcategoría elegida al cerrar; En `selector_pago()` de `views/compras.py` el reparto es una opción del selector «Subcategoría del gasto» («Según el pasillo de cada artículo», `POR_PASILLO`), la primera y por defecto si hay pasillos con categoría; con ella, la subcategoría para lo demás se pide aparte (`lc_subcat_resto_<lista>`) solo si algún artículo (`articulos=`) no tiene pasillo con categoría (`svc.clave_pasillo`).
- **Desde Presupuestos:** «Definir presupuesto» (`form_presupuesto()` en `views/presupuestos.py`) elige una subcategoría existente o crea una nueva (con su categoría de gasto, existente o escrita), y en ella y en «Editar» se eligen los pasillos que se le cargan (`selector_pasillos()`). Todo va en `svc.definir_presupuesto()`, una sola transacción: `_categoria_de_tipo()`, `_fijar_tope()` (también lo usa `guardar_presupuesto`) y `_fijar_pasillos()`, que deja exactamente esos pasillos en la subcategoría (mueve los que estaban en otra y suelta los demás; `pasillos=None` no los toca). Cada fila de la ejecución lleva el indicador dorado `chip_pasillos()` si recibe gasto de pasillos.
- `Categoria.CategoriaEsDespensa` y `SubCategoria.SubCategoriaPasillo` son obsoletos (el modelo anterior, que exigía marcar la categoría «de despensa»); `_migrar_pasillos()` de `database.py` los pasa a la tabla nueva al crearla.

## Subcategoría del presupuesto por etiqueta

- La parte de cada etiqueta en una compra con tarjeta puede contar en su propia subcategoría: `CompraTarjetaEtiqueta.SubCategoriaId` (NULL = la del gasto de la compra; así quedaron las compras anteriores). La compra sigue teniendo un solo Gasto.
- `EtiquetaSubCategoria` (tabla aparte de `Etiqueta`, que está referenciada) guarda la que se propone para cada etiqueta. Se elige en Categorías › «Etiquetas de compras» (`svc.asignar_subcategoria_etiqueta()`), solo se propone en compras nuevas o al agregar la etiqueta, y se cambia en cada compra con `selector_subcategorias_etiquetas()` («Nueva compra», «Ingreso / gasto» y «Editar compra»; `subcategorias_etiquetas=` en los servicios). Las listas de compras (que se reparten por pasillo) y los recurrentes no la usan: se ajusta después en «Editar compra».
- Toda suma de movimientos por categoría o subcategoría debe salir de `_partes_movimientos()`, que separa esas partes (ejecución del presupuesto, gasto sin presupuesto, gastos por categoría), nunca de `Movimiento.SubCategoriaId` directamente. `_filtro_movimientos()` también las tiene en cuenta. El estado `P` («Cuenta en parte») es una compra en la que solo algunas etiquetas suman a un tope.
- En una tarjeta compartida, la subcategoría de cada etiqueta no se propaga (como la clasificación).

## Familia sin categorías, «Arma tus categorías» y crear una al registrar

- Una familia nace sin categorías, por decisión del usuario (las que venían por defecto no se usaban): `sembrar_familia()` (`database.py`) solo crea la cuenta principal. No volver a sembrarlas ahí: corre en cada inicio para la familia 1.
- «Arma tus categorías» (`form_armar_categorias()` en `views/finanzas/__init__.py`) propone `svc.GRUPOS_SUGERIDOS` ya elegidos y guarda todo con `svc.armar_categorias()`, que completa lo que ya existe sin duplicarlo. En los grupos `con_pasillos` (Mercado) cada subcategoría queda también como pasillo cargado a ella; un pasillo que ya va a otra subcategoría activa no se mueve. Se abre desde «Primeros pasos», desde Categorías (mientras haya menos de `svc.POCAS_SUBCATEGORIAS` de gasto) y, desplegable, dentro de «Ingreso / gasto» (ahí no como ventana: solo cabe una y se perdería lo escrito).
- Sin ninguna categoría de gasto, «Ingreso / gasto» pide crearla o marcar «Registrar sin categoría».
- «¿No está la que buscas? Crear una» (`crear_categoria_aqui()` en `views/finanzas/__init__.py`), en «Ingreso / gasto» y «Nueva compra», llama a `svc.crear_clasificacion()` (categoría y subcategoría en una transacción; si ya existen, usa esas) y la deja elegida sin cerrar la ventana ni borrar lo escrito.

## Desactivar una categoría

- «Editar categoría» › «Desactivar categoría» (`svc.desactivar_categoria()`) deja `CategoriaEstado = "I"` sin tocar sus subcategorías: una subcategoría se puede elegir solo si ella **y** su categoría están activas (toda consulta o validación nueva debe revisar las dos). Los movimientos y topes que ya la usan la conservan. Se reactiva en «Desactivadas», al final de cada tarjeta de Categorías (`categorias_desactivadas()`, `svc.reactivar_categoria()`; no si ya hay otra activa con ese nombre y tipo). `eliminar_categoria()` con historial también la desactiva.
- No se desactiva mientras la use un recurrente activo o pausado: ya no se podría registrar.
- Al editar un movimiento o una compra, el selector agrega la subcategoría que ya tenía aunque esté desactivada (`con_subcategoria_actual()`), y el servicio la acepta (`_exigir_sub_elegible(sub, actual_id)`).

## Consultas de Transacciones, Presupuestos y Categorías

- Transacciones pide `listar_cuentas(incluir_inactivas=True, con_bolsillos=False)` antes que `listar_transacciones()` y deja las activas; las compras de esa lista llevan su reparto entre etiquetas con la subcategoría de cada una (de ahí salen «Clasificación» y «Presupuesto»). Los topes del presupuesto se leen con `_topes_presupuesto()` (una vez por sesión).
- Presupuestos usa `ejecucion_y_sin_presupuesto()` (topes y gasto fuera del presupuesto unidos con `union_all`: las dos consultas deben tener las mismas columnas) y `pasillos_con_subcategoria()` (pasillos y su `SubCategoriaId` juntos). `_en_cuenta_visible()` descarta las cuentas privadas de otra persona dentro de la misma consulta; sirve ahí porque lo que está fuera del presupuesto nunca se ve de esas cuentas. La ejecución y los pasillos quedan en `_memoria`: la ventana de editar los toma de ahí.
- Categorías usa `listar_categorias()` (con las subcategorías en la misma consulta), `pasillos_con_subcategoria()` y `etiquetas_con_uso()` (etiquetas con el número de compras de cada una).
