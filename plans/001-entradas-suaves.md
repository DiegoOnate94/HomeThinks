# 001 — Animar cinco entradas que hoy aparecen de golpe

- **Status**: DONE (2026-12-28), sin commit
- **Cambio frente a este plan**: las ventanas centradas no usan `@starting-style`. Al abrirlas, React Aria cancela
  las transiciones en curso, así que se animan con `@keyframes ht-ventana` (mismos valores) sobre `[data-entering]`;
  con movimiento reducido, `ht-fundido`. El código vigente es el de `styles.py`.
- **Commit**: 9c59731
- **Severity**: MEDIUM
- **Category**: Missed opportunities
- **Estimated scope**: 2 archivos: `styles.py` (unas 50 líneas de CSS) y `views/compras.py` (1 línea)

## Problem

HomeThinks es una app Streamlit 1.68. Las ventanas corredizas, los `st.expander` y los avisos tras guardar ya entran con suavidad. Estos cinco elementos no:

1. **Globos de `st.popover`** (`[data-testid="stPopoverBody"]`): aparecen al instante bajo su botón. Son nueve usos, varios para confirmar que se elimina o anula algo: `views/calendario.py:246`, `views/common.py:280`, `views/compras.py:911`, `views/despensa.py:163` y `views/finanzas/__init__.py:790, 833, 890, 1104, 1517`.
2. **Ventanas centradas** (`st.dialog` sin `position="right"`): `views/inicio.py:363`, `views/inicio.py:388` y `views/compras.py:271`. Streamlit anima el fondo oscuro (300 ms), pero no la ventana.
3. **Fila «quitado de la lista · Deshacer»** (`views/compras.py:343`): reemplaza al artículo sin transición y es fácil no verla.
4. **Errores de las pantallas de acceso** (`acc_avisos` y `acc_errores`, en `views/acceso.py`): salen de golpe.
5. **QR de una invitación recién creada** (`hog_qr`, `views/hogar.py:134`): reemplaza al formulario sin transición.

Código actual que se modifica:

```css
/* styles.py:4338-4349 — actual */
/* Aviso tras guardar (mostrar_flash en views/common.py): entra con un fundido y baja 4 px, para que se
   note que algo cambió aunque la vista se redibuje igual. */
.st-key-ht_flash [data-testid="stAlert"] {
  transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
}
@starting-style {
  .st-key-ht_flash [data-testid="stAlert"] {
    opacity: 0;
    transform: translateY(-4px);
  }
}
```

```css
/* styles.py, al final de _RAW_CSS, dentro de @media (prefers-reduced-motion: reduce) — actual */
  .st-key-ht_flash [data-testid="stAlert"] {
    transition: opacity 200ms ease;
  }
```

```python
# views/compras.py:345 — actual
    fila = zona.container(key=f"lc_quitado_{quitado.lista_id}", horizontal=True, vertical_alignment="center")
```

## Target

| Elemento | Estado inicial | Transición |
| --- | --- | --- |
| Globo | `opacity: 0; translate: 0 -4px` | 150 ms, `var(--ease-out)` |
| Ventana centrada | `opacity: 0; transform: scale(0.97)` | 200 ms, `var(--ease-out)` |
| Fila «Deshacer» | `opacity: 0` | 200 ms, `var(--ease-out)` |
| Error de acceso | `opacity: 0; transform: translateY(-4px)` | 200 ms, `var(--ease-out)` |
| QR | `opacity: 0; transform: scale(0.97)` | 250 ms, `var(--ease-out)` |

Con `prefers-reduced-motion: reduce` queda solo el fundido de opacidad.

Tres decisiones que no se deben cambiar:

- **El globo usa la propiedad `translate`, no `transform` ni `scale`.** Streamlit lo ubica con `transform: translate(x, y)` en línea. Animar `transform` lo haría viajar por la pantalla y `scale` multiplicaría esa posición. `translate` se suma sin alterarla.
- **La ventana centrada se reconoce porque no tiene `stDialogResizeHandle`**, que Streamlit solo pone en las corredizas, desde que se abren. No usar las claves `ini_drawer_*` ni `lc_drawer_*`: el contenido puede llegar después de la ventana y `@starting-style` solo actúa cuando el elemento aparece.
- **La clave de la fila «Deshacer» debe incluir el artículo.** Streamlit usa la clave como identidad del contenedor: con la misma clave, al quitar un segundo artículo reutilizaría la fila anterior y no se animaría.

Los cierres siguen siendo instantáneos: Streamlit retira el elemento sin esperar. No intentar animarlos.

## Repo conventions to follow

- La curva ya existe en `styles.py:84`: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`. Usar `var(--ease-out)`; no agregar curvas ni escribir el `cubic-bezier`.
- Ejemplo a imitar: el aviso tras guardar (`.st-key-ht_flash`, `styles.py:4338`), con `transition` y `@starting-style`. No usar `@keyframes`.
- Las transiciones nombran propiedades concretas, nunca `all`.
- Comentarios del CSS en español, cortos, que expliquen el porqué.

## Steps

1. **`styles.py`, aviso tras guardar (línea 4338).** Reemplazar el bloque completo citado en «Problem» por:

   ```css
   /* Avisos tras guardar (mostrar_flash en views/common.py) y errores de las pantallas de acceso: entran con un
      fundido y bajan 4 px, para que se note que algo cambió aunque la vista se redibuje igual. */
   :is(.st-key-ht_flash, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"] {
     transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
   }
   @starting-style {
     :is(.st-key-ht_flash, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"] {
       opacity: 0;
       transform: translateY(-4px);
     }
   }
   /* Globos de st.popover: bajan 4 px desde su botón. Con translate y no transform, que Streamlit usa para ubicarlos
      (con scale se moverían de su sitio). */
   [data-testid="stPopoverBody"] {
     transition: opacity 150ms var(--ease-out), translate 150ms var(--ease-out);
   }
   @starting-style {
     [data-testid="stPopoverBody"] {
       opacity: 0;
       translate: 0 -4px;
     }
   }
   /* Ventanas centradas (st.dialog sin position): Streamlit solo anima el fondo. Las corredizas, que ya entran
      animadas, se reconocen por stDialogResizeHandle; la clave del contenido puede llegar después de abrirse. */
   [data-testid="stDialog"] > div:has(> [role="dialog"]):not(:has(> [data-testid="stDialogResizeHandle"])) {
     transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
   }
   @starting-style {
     [data-testid="stDialog"] > div:has(> [role="dialog"]):not(:has(> [data-testid="stDialogResizeHandle"])) {
       opacity: 0;
       transform: scale(0.97);
     }
   }
   /* Fila «Deshacer» de un artículo quitado (fila_quitado en views/compras.py): solo fundido, en su lugar */
   [class*="st-key-lc_quitado_"] {
     transition: opacity 200ms var(--ease-out);
   }
   @starting-style {
     [class*="st-key-lc_quitado_"] {
       opacity: 0;
     }
   }
   /* QR de una invitación recién creada, en lugar del formulario */
   .st-key-hog_qr {
     transition: opacity 250ms var(--ease-out), transform 250ms var(--ease-out);
   }
   @starting-style {
     .st-key-hog_qr {
       opacity: 0;
       transform: scale(0.97);
     }
   }
   ```

2. **`styles.py`, movimiento reducido (final de `_RAW_CSS`).** Dentro del `@media (prefers-reduced-motion: reduce)` que ya existe, reemplazar la regla `.st-key-ht_flash [data-testid="stAlert"] { transition: opacity 200ms ease; }` por:

   ```css
     :is(.st-key-ht_flash, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"],
     [data-testid="stDialog"] > div:has(> [role="dialog"]):not(:has(> [data-testid="stDialogResizeHandle"])),
     .st-key-hog_qr {
       transition: opacity 200ms ease;
     }
     [data-testid="stPopoverBody"] {
       transition: opacity 150ms ease;
     }
   ```

   Al no estar `transform` ni `translate` en `transition`, el desplazamiento y la escala desaparecen. La fila «Deshacer» no necesita regla: solo cambia la opacidad.

3. **`views/compras.py:345`, en `fila_quitado()`.** Agregar el artículo a la clave:

   ```python
       fila = zona.container(key=f"lc_quitado_{quitado.lista_id}_{quitado.articulo_id}", horizontal=True,
                             vertical_alignment="center")
   ```

   Las reglas existentes usan `[class*="st-key-lc_quitado_"]` y siguen aplicando. No tocar `lc_quitado_item_<lista>`, que es otra cosa (estado de la sesión).

## Boundaries

- Modificar solo `styles.py` y `views/compras.py`. `services.py` y `homethinks.db` tenían cambios sin confirmar de otro trabajo: no tocarlos, revertirlos ni incluirlos en un commit.
- No animar las ventanas corredizas, el menú lateral, los pasillos, las casillas de la lista, los indicadores ni los gráficos.
- No agregar dependencias, scripts de JavaScript ni esperas en Python.
- No ejecutar `streamlit run` (regla de `CLAUDE.md`): el usuario reinicia la app.
- Si el código no coincide con lo citado, DETENERSE e informar.

## Verification

**Mecánica**, desde la raíz del proyecto:

```powershell
python -m py_compile styles.py views/compras.py
```

```powershell
python -c "import styles; c = styles.CLEAN_CSS; assert c.count('{') == c.count('}'); assert c.count('@starting-style') == 6; assert 'translate: 0 -4px' in c; print('OK')"
```

El primero no muestra nada; el segundo, `OK` (hay 2 bloques `@starting-style` antes del cambio y 6 después).

**En la app**, tras pedir al usuario que reinicie con `python -m streamlit run app.py`:

- **Globo:** en Artículos y Despensa, abrir el filtro. Aparece bajo su botón y baja 4 px, sin cruzar la pantalla. Repetir con uno cerca del borde inferior, que se abre hacia arriba.
- **Ventana centrada:** en Inicio, pulsar un día del calendario y una comida del menú. Crece muy poco desde el centro, junto con el fondo. Al pulsar botones dentro de ella no debe repetirse la entrada.
- **Ventana corrediza:** en Transacciones, abrir «Ingreso / gasto». Entra desde la derecha igual que antes, sin fundido ni escala.
- **Fila «Deshacer»:** en una lista de prueba, quitar un artículo y luego otro. La fila se funde las dos veces. Usar «Deshacer» para restaurar.
- **Error de acceso:** con la sesión cerrada, entrar con un usuario inventado. El error baja 4 px. Un segundo error seguido puede cambiar solo el texto: es lo esperado. No repetir más de 4 veces: al quinto fallo se bloquea ese nombre 15 minutos.
- **QR:** en Familia y Miembros › Agregar persona › Invitar, crear una invitación y anularla al terminar.
- **Cámara lenta:** en DevTools › Animations, al 10 %, confirmar que el globo nunca sale de su posición final más de 4 px.
- **Movimiento reducido:** en DevTools › Rendering, activar `prefers-reduced-motion: reduce`. Solo queda el fundido.
- **Teléfono (menos de 640 px):** repetir el globo y la ventana centrada.

**Done when**: los dos comandos pasan, las cinco entradas se ven como se describe y las ventanas corredizas no cambiaron.
