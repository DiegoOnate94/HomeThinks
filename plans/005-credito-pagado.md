# 005 — Dar un aviso especial al terminar de pagar un crédito

- **Status**: DONE (2026-12-29)
- **Commit**: a31a2e4
- **Severity**: LOW
- **Category**: Missed opportunities (momento poco frecuente)
- **Estimated scope**: 3 archivos: `views/common.py` (unas 8 líneas), `views/finanzas/creditos.py` (3 líneas) y `styles.py` (unas 18 líneas de CSS)

## Problem

Terminar de pagar un crédito ocurre una vez en años, y HomeThinks (Streamlit 1.68) lo trata como cualquier cuota: sale «Cuota #60 de 'Moto' pagada ($ 507.128).», la tarjeta del crédito desaparece y nada dice que la deuda terminó. Pasa igual con un abono a capital que cubre todo el saldo.

```python
# views/finanzas/creditos.py:307-311, en form_pagar() — actual
    if st.button("Confirmar pago", type="primary", key=f"{k}_ok", disabled=cuenta is None or sale == 0):
        ejecutar(svc.pagar_cuota_credito, familia_id(), credito.CreditoId, cuota.CreditoCuotaNumero, cuenta_id,
                 sub_id, fecha, usuario_id(), monto_cuenta=sale,
                 ok=f"Cuota #{cuota.CreditoCuotaNumero} de '{credito.CreditoNombre}' pagada ({moneda(total)})"
```

```python
# views/finanzas/creditos.py:340-342, en form_abono() — actual
        ejecutar(svc.registrar_abono_capital_credito, familia_id(), credito.CreditoId, monto, cuenta_id, modo,
                 sub_id, fecha, usuario_id(), monto_cuenta=sale,
                 ok=f"Abono de {moneda(monto)} aplicado a '{credito.CreditoNombre}'"
```

## Target

Solo cuando el crédito queda pagado, el aviso lleva un título, «Terminaste de pagar 'Moto'», un sello verde (`:material/verified:`) y debajo el texto de siempre. Movimiento:

- **El aviso** entra como los demás: `opacity: 0; translateY(-4px)` → su sitio, `200ms var(--ease-out)`.
- **El sello** entra después: `opacity: 0; scale(0.6)` → su sitio, `400ms var(--ease-out)`, con `150ms` de espera.
- **Con movimiento reducido**, ambos solo se funden: `200ms ease`, sin espera.

Decisiones que no se deben cambiar:

- **No escalar el aviso.** Ocupa todo el ancho de la página: con `scale(0.95)`, en una pantalla grande cada borde se movería decenas de píxeles. El sello mide unos 20 px, y por eso su escala parte de 0.6: con 0.9 no se notaría.
- **Sin confeti, rebote ni `st.balloons()`.** El tono de la app es sobrio.
- **Solo al terminar un crédito.** Las demás cuotas y abonos conservan su aviso.
- **La condición se calcula antes de guardar**, en el formulario: es la última cuota si queda una pendiente, y el abono cubre todo si es igual al saldo. No consultar la base otra vez ni cambiar `services.py`.

## Repo conventions to follow

- La curva ya existe en `styles.py`: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`. Usar `var(--ease-out)`.
- Ejemplo a imitar: el aviso tras guardar (`.st-key-ht_flash` en `styles.py`, `mostrar_flash()` en `views/common.py`), con `transition` y `@starting-style`.
- Las transiciones nombran propiedades concretas, nunca `all`.
- Comentarios en español, cortos, que expliquen el porqué. Los íconos son Material Symbols, no emojis.

## Steps

1. **`views/common.py`, `flash()`.** Reemplazar la función completa por:

   ```python
   def flash(msg: str, tipo: str = "success", toast: str | None = None, logro: str | None = None) -> None:
       """Deja un aviso para la próxima ejecución. `toast` lo muestra además en una esquina fija: para acciones
       que se lanzan desde abajo de la página (barra fija), donde el aviso de arriba queda fuera de la vista.
       Con `msg` vacío solo se muestra el toast. `logro` es el título de un aviso especial, para algo que pasa muy
       de vez en cuando (terminar de pagar un crédito): no usarlo en acciones comunes."""
       st.session_state["_flash"] = (tipo, msg, toast, logro)
   ```

2. **`views/common.py`, `mostrar_flash()`.** Reemplazar la función completa por:

   ```python
   def mostrar_flash() -> None:
       if "_flash" in st.session_state:
           tipo, msg, toast, logro = st.session_state.pop("_flash")
           if toast:
               ok = tipo == "success"
               st.toast(toast, icon=":material/check_circle:" if ok else ":material/error:",
                        duration="short" if ok else "long")
           if logro:
               with st.container(key="ht_logro"):  # su ícono entra después del aviso (styles.py)
                   st.success(msg, title=logro, icon=":material/verified:")
           elif msg:
               # El key da el gancho de la animación de entrada (.st-key-ht_flash en styles.py): solo estos
               # avisos se animan, no los st.info fijos que se vuelven a dibujar en cada cambio de vista.
               with st.container(key="ht_flash"):
                   getattr(st, tipo)(msg)
   ```

3. **`views/common.py`, `ejecutar()`.** Reemplazar la función completa por:

   ```python
   def ejecutar(fn, *args, ok: str | None = None, logro: str | None = None, **kwargs) -> bool:
       """Ejecuta un servicio en una sesión nueva; muestra errores de negocio y recarga si hubo éxito.
       `logro`: ver flash()."""
       with SessionLocal() as db:
           try:
               fn(db, *args, **kwargs)
           except svc.ServiceError as e:
               st.error(str(e))
               return False
       if ok:
           flash(ok, logro=logro)
       st.rerun()
       return True
   ```

4. **`views/finanzas/creditos.py`, `form_pagar()`.** Entre la línea `sub_id, fecha, usuario_id(), monto_cuenta=sale,` y la que empieza por `ok=f"Cuota #`, agregar (con la misma sangría que `ok=`):

   ```python
   logro=(f"Terminaste de pagar '{credito.CreditoNombre}'"
          if len(svc.cuotas_pendientes_credito(credito)) == 1 else None),
   ```

5. **`views/finanzas/creditos.py`, `form_abono()`.** Igual, entre `sub_id, fecha, usuario_id(), monto_cuenta=sale,` y la línea que empieza por `ok=f"Abono de`:

   ```python
   logro=f"Terminaste de pagar '{credito.CreditoNombre}'" if monto == saldo else None,
   ```

6. **`styles.py`, el aviso.** En los tres selectores `:is(.st-key-ht_flash, .st-key-acc_avisos, .st-key-acc_errores)` (la transición, su `@starting-style` y el bloque de movimiento reducido), agregar `.st-key-ht_logro`:

   ```css
   :is(.st-key-ht_flash, .st-key-ht_logro, .st-key-acc_avisos, .st-key-acc_errores)
   ```

7. **`styles.py`, el sello.** Justo antes del comentario «Errores y advertencias dentro de una ventana», agregar:

   ```css
   /* Aviso de un logro (crédito pagado): el sello entra después del aviso. No escalar el aviso: ocupa todo el ancho */
   .st-key-ht_logro [data-testid="stAlertDynamicIcon"] {
     transition: opacity 400ms var(--ease-out) 150ms, transform 400ms var(--ease-out) 150ms;
   }
   @starting-style {
     .st-key-ht_logro [data-testid="stAlertDynamicIcon"] {
       opacity: 0;
       transform: scale(0.6);
     }
   }
   ```

8. **`styles.py`, movimiento reducido.** En el último bloque `@media (prefers-reduced-motion: reduce)`, agregar el sello a la lista que ya termina en `.st-key-hog_qr` y usa `transition: opacity 200ms ease`. Reemplazar allí `  .st-key-hog_qr {` por:

   ```css
     .st-key-ht_logro [data-testid="stAlertDynamicIcon"],
     .st-key-hog_qr {
   ```

## Boundaries

- Modificar solo `views/common.py`, `views/finanzas/creditos.py` y `styles.py`.
- No tocar `services.py`, los textos actuales, los préstamos, las tarjetas ni los CDT.
- `homethinks.db` tiene cambios sin confirmar: no tocarlo, revertirlo ni incluirlo en un commit.
- No agregar dependencias, JavaScript ni esperas en Python.
- No ejecutar `streamlit run` (regla de `CLAUDE.md`): el usuario reinicia la app.
- Si el código no coincide con lo citado, DETENERSE e informar.

## Verification

**Mecánica**, desde la raíz del proyecto:

```powershell
python -m py_compile styles.py views/common.py views/finanzas/creditos.py
```

```powershell
python -c "import styles; c = styles.CLEAN_CSS; assert c.count('{') == c.count('}'); assert c.count('@starting-style') == 10; assert c.count('st-key-ht_logro') == 6; print('OK')"
```

El primero no muestra nada; el segundo, `OK` (antes del cambio hay 9 bloques `@starting-style`).

**Lógica**, con una base de prueba (variable `HOMETHINKS_DB_URL` apuntando a un SQLite temporal, nunca `homethinks.db`) y `AppTest`: un crédito de 2 cuotas.

- Al pagar la primera sale el aviso de siempre, sin título; al pagar la segunda, el título «Terminaste de pagar…» con el sello.
- Un abono parcial no lleva título; uno por todo el saldo, sí.
- En la ejecución siguiente el aviso ya no está.

**En la app**, tras reiniciarla. No pagar un crédito real para probar: usar una familia de prueba.

- El aviso aparece arriba y el sello crece justo después; se lee completo desde el principio.
- En DevTools › Animations, al 10 %, el aviso no cambia de ancho y el sello no mueve el título.
- En el teléfono (375 × 812), el título pasa a dos líneas sin desbordar.
- Con «prefers-reduced-motion» (DevTools › Rendering), el aviso y el sello solo se funden.

**Done when**: los dos comandos pasan y el aviso con sello sale solo cuando un crédito queda pagado.
