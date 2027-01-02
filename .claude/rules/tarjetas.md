---
paths:
  - "views/finanzas/__init__.py"
  - "views/finanzas/recurrentes.py"
  - "views/compras.py"
---

# Tarjetas de crédito

## Gastos con tarjeta desde Transacciones

- **Regla común** (Transacciones, listas de compras y recurrentes): todo Gasto en una tarjeta lleva su `CompraTarjeta` enlazada, así sale en Tarjetas; se edita en «Editar compra» y se anula desde Tarjetas.
- En «Ingreso / gasto» (`form_movimiento()`), un Gasto en una tarjeta de crédito se guarda con `svc.registrar_compra_tarjeta()` (nunca solo con `registrar_movimiento`, que no crea la compra). Muestra las mismas opciones que «Nueva compra»: `opciones_compra()` y `guardar_compra()` son comunes a los dos formularios; una opción nueva va ahí. A la vista van solo las cuotas y las etiquetas; el saldo pendiente, «Afecta el cupo» y «Registrar como gasto» (para compras anteriores) van en «Más opciones», y un texto fuera de ella resume lo que se guardará. La tasa se pide solo a más de una cuota (`cuotas_y_tasa()`, también en listas de compras y recurrentes; a una cuota se guarda 0). Sin descripción se usa el nombre de la subcategoría.
- **Formulario y avisos:** la misma ventana (`ventana_movimiento()`) se abre desde Transacciones y desde Inicio («Registrar gasto», `ini_encabezado`; no sale con rol `L`). El monto va primero; si el botón está deshabilitado, un texto dice qué falta. `avisar_saldo()` avisa, sin impedir guardar, si un gasto deja en negativo una cuenta de ahorros (también al pagar una lista de compras, que además avisa si el costo está en $ 0).
- **Recurrentes:** `registrar_ocurrencia_recurrente()` crea también la compra (`_compra_de_gasto()`, común con las listas de compras) si es un Gasto en una tarjeta: a 1 cuota sin interés en el registro automático y en «Registrar todos»; al registrar uno a mano se eligen cuotas, tasa y etiquetas (`tarjeta=`).

## Pagar tarjeta

- «Pagar tarjeta» solo anota un pago hecho en el banco: la ventana lo dice arriba y su botón es «Registrar pago». En «Detalle por compra», la cuota de manejo va en su propia columna (`FilaPagoTarjeta.manejo`), nunca en «Interés».
- **Cuenta externa:** «Pagar desde» ofrece siempre «Otra cuenta (no está en la app)» (`CUENTA_EXTERNA`; `origen_id=None` en `pagar_tarjeta()`). El pago queda como un Ingreso en la tarjeta, que no suma en los ingresos del mes (`totales_y_categorias()` excluye los que tienen `PagoTarjetaCorte`) y se anula desde Transacciones.
- **Corte pagado:** cubierto el pago mínimo, `estados_cuenta_tarjetas()` devuelve el estado del corte siguiente (`corte_pagado` = el que se cubrió), sin esperar a la fecha límite. `PagoTarjetaCorte` (tabla aparte, por transferencia o por movimiento) anota el corte que paga cada «Pagar tarjeta», así un pago adelantado cuenta en el suyo; los pagos sin fila (transferencias, ingresos, los anteriores) cuentan por su fecha. Al calcular un corte, lo abonado a cortes posteriores vuelve a sumarse al saldo. Con un corte ya pagado, «Pago total» no incluye los cargos del siguiente (`total_adelantado`) y se anota en el ya pagado. Anular el pago devuelve la tarjeta a su corte (`_revertir_pagos_compras()` borra la marca).

## Cargos del corte de la tarjeta

- Los intereses y la cuota de manejo de cada corte se cargan como dos Gastos (`registrar_cargos_tarjeta()`). `CuentaUltimoCargoCorte` anota el corte, pero no basta: un cargo cuenta como cargado solo si su Gasto sigue activo (`EstadoTarjeta.intereses_cargados`, `manejo_cargado`), porque pudo anularse o eliminarse. `estados_cuenta_tarjetas()` lo reconoce por la descripción (`_texto_cargo()`), en la misma consulta de los pagos: no cambiar ese texto ni permitir editarlo. Volver a cargar registra solo el que falta. Lo ya cargado y sin pagar es `cargados_por_pagar`.

## Pasar compras al próximo corte

- El corte de una compra sale de su fecha (el mismo día de corte ya es del siguiente). «Pasar compras al próximo corte» (`ventana_mover_corte()`, bajo «Compras registradas») la mueve sin cambiar su fecha ni su gasto: `svc.mover_compras_de_corte()` guarda en `CompraTarjetaAplazada` (tabla aparte; `compra.aplazada`, siempre en la misma consulta) el corte del que salió, y desmarcarla borra la fila. Todo cálculo de cortes debe usar `_fecha_para_corte(compra)`, nunca `CompraTarjetaFecha`. Su primera cuota tras pasarla cobra interés desde ese corte.
- No se pasa una compra con pagos en este corte, ni una con interés si los intereses del corte ya se cargaron. En una tarjeta compartida cambia también en las otras familias.

## Etiquetas en «Compras registradas»

- La tabla de Tarjetas lleva una columna por etiqueta (claves `etq_<nombre>`, `svc.etiquetas_de_compras()`) con su parte de la **cuota del corte** (capital e intereses, `linea.total`), no del valor total de la compra: suman «Total cuota», y las compras sin cuota en este corte (próximo corte, pagadas, anuladas) van en «—». Debajo, el cuadro «Total por etiqueta» (`tabla_total_etiquetas()`, el mismo de «Pagar tarjeta») lleva lo que paga cada una en el corte (`svc.cuotas_por_etiqueta(estado)`, suma el pago mínimo) y el «Saldo de las compras». «Falta por pagar» sale solo si ya hubo pagos en el periodo, con `reparto_pago_tarjeta(..., "minimo", compras=)`. Si ninguna compra tiene etiquetas, no se muestran.

## Consultas de Tarjetas

- Tarjetas pasa a `estado_cuenta_tarjeta(cuenta=, compras=)` la tarjeta y las compras que ya cargó; las etiquetas y subcategorías se piden solo al abrir la ventana de editar. «Pagar tarjeta» saca de una sola lista la tarjeta y las cuentas para pagarla.
