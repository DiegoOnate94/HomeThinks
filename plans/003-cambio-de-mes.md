# 003 — Mostrar hacia dónde se va al cambiar de mes en el Calendario

- **Status**: DONE (2026-12-28)
- **Commit**: a2a8fb8
- **Severity**: LOW
- **Category**: Missed opportunities
- **Estimated scope**: 2 archivos: `views/calendario.py` (unas 15 líneas) y `styles.py` (unas 25 líneas de CSS)

## Problem

En la página Calendario de HomeThinks (Streamlit 1.68), las flechas ‹ y › cambian el mes. La grilla se reemplaza de golpe por otra casi igual y solo el título dice si se avanzó o se retrocedió. Lo mismo pasa con «Hoy» y al guardar una nota en otro mes.

```python
# views/calendario.py:21 — actual
K_DIA, K_MES = "cal_dia", "cal_mes"
```

```python
# views/calendario.py:40-48 — actual
def _mover_mes(delta: int) -> None:
    m = st.session_state[K_MES]
    total = m.year * 12 + m.month - 1 + delta
    st.session_state[K_MES] = date(total // 12, total % 12 + 1, 1)


def _ir_a(d: date) -> None:
    st.session_state[K_DIA] = d
    st.session_state[K_MES] = _mes_de(d)
```

```python
# views/calendario.py, en _calendario_mes() — actual
        for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(mes.year, mes.month):
            cols = st.columns(7)
```

```css
/* styles.py:3482 — actual */
.st-key-cal_grid {
  gap: 0.5rem !important;
}
```

```css
/* styles.py:3637, dentro de @media (max-width: 640px) — actual */
  .st-key-cal_grid {
    gap: 0.3rem !important;
  }
```

## Target

| Acción | Estado inicial de las semanas | Transición |
| --- | --- | --- |
| Ir a un mes posterior | `opacity: 0; transform: translateX(12px)` | `opacity` y `transform`, 200 ms, `var(--ease-out)` |
| Ir a un mes anterior | `opacity: 0; transform: translateX(-12px)` | igual |
| Abrir la página por primera vez, elegir un día | ninguno | no se anima |

Con `prefers-reduced-motion: reduce` queda solo el fundido, `opacity 200ms ease`.

Cuatro decisiones que no se deben cambiar:

- **Solo se mueven las semanas.** Las flechas, el nombre del mes y los días de la semana quedan quietos: son el punto de referencia, y las flechas se pulsan varias veces seguidas.
- **El sentido va en la clave del contenedor**, junto con el mes. Streamlit usa la clave como identidad: al cambiar de mes crea un contenedor nuevo y `@starting-style` actúa; al elegir un día la clave es la misma y no se repite.
- **El sentido se guarda junto con su mes** (`(mes, sentido)`). El Dashboard cambia `cal_mes` por su cuenta (`_ir_calendario()` en `views/inicio.py`): así un sentido viejo no se aplica a ese mes.
- **`@starting-style` y no `@keyframes`, y sin animar la salida.** Streamlit retira el mes anterior sin esperar. No agregar esperas.

Caso aceptado: si se cambió de mes, se fue a otra página y se vuelve, las semanas entran una vez con el mismo movimiento. Casi siempre queda tapado por el paso de hoja; no agregar estado para evitarlo.

## Repo conventions to follow

- La curva ya existe en `styles.py:84`: `--ease-out: cubic-bezier(0.23, 1, 0.32, 1)`. Usar `var(--ease-out)`.
- Ejemplo a imitar en `styles.py`: el QR de invitación (`.st-key-hog_qr`), con `transition` y `@starting-style`, y su línea en el bloque de movimiento reducido.
- Las transiciones nombran propiedades concretas, nunca `all`.
- Comentarios en español, cortos, que expliquen el porqué.

## Steps

1. **`views/calendario.py:21`.** Después de la línea de `K_DIA, K_MES`, agregar:

   ```python
   K_SENTIDO = "cal_sentido"  # (mes, "sig" o "ant"): hacia dónde se fue al llegar a ese mes (animación en styles.py)
   ```

2. **`views/calendario.py:40-48`.** Reemplazar `_mover_mes()` e `_ir_a()` por:

   ```python
   def _ver_mes(mes: date) -> None:
       """Pasa a ese mes y anota si es posterior o anterior al que se veía."""
       actual = st.session_state.get(K_MES)
       if actual is not None and mes != actual:
           st.session_state[K_SENTIDO] = (mes, "sig" if mes > actual else "ant")
       st.session_state[K_MES] = mes


   def _mover_mes(delta: int) -> None:
       m = st.session_state[K_MES]
       total = m.year * 12 + m.month - 1 + delta
       _ver_mes(date(total // 12, total % 12 + 1, 1))


   def _ir_a(d: date) -> None:
       st.session_state[K_DIA] = d
       _ver_mes(_mes_de(d))
   ```

3. **`views/calendario.py`, en `_calendario_mes()`.** Las semanas pasan a un contenedor propio, dentro de `cal_grid` y después de la fila con los nombres de los días. Reemplazar las dos líneas citadas en «Problem» por:

   ```python
           # Mes y sentido en la clave: al cambiar de mes el contenedor es nuevo y entra desde ese lado (styles.py).
           de_mes, sentido = st.session_state.get(K_SENTIDO, (None, ""))
           semanas = st.container(key=f"cal_sem_{sentido if de_mes == mes else 'fijo'}_{mes:%Y_%m}")
           for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(mes.year, mes.month):
               cols = semanas.columns(7)
   ```

   El resto del ciclo no cambia.

4. **`styles.py`, separación entre semanas.** El contenedor nuevo necesita la misma que `cal_grid`. En la regla de la línea 3482 y en la de la línea 3637 (móvil), cambiar el selector `.st-key-cal_grid {` por:

   ```css
   .st-key-cal_grid, [class*="st-key-cal_sem_"] {
   ```

   Solo en esas dos, las que contienen únicamente `gap`.

5. **`styles.py`, animación.** Después del bloque `@starting-style` de `.st-key-hog_qr` («QR de una invitación recién creada»), agregar:

   ```css
   /* Calendario: al cambiar de mes las semanas entran desde el lado hacia el que se va (cal_sem_* en
      views/calendario.py). «fijo» = se abrió en ese mes: sin animación. */
   :is([class*="st-key-cal_sem_sig_"], [class*="st-key-cal_sem_ant_"]) {
     transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
   }
   @starting-style {
     [class*="st-key-cal_sem_sig_"] {
       opacity: 0;
       transform: translateX(12px);
     }
     [class*="st-key-cal_sem_ant_"] {
       opacity: 0;
       transform: translateX(-12px);
     }
   }
   ```

6. **`styles.py`, movimiento reducido.** Dentro de `@media (prefers-reduced-motion: reduce)`, en la regla que termina en `.st-key-hog_qr { transition: opacity 200ms ease; }`, agregar antes de `.st-key-hog_qr {` la línea:

   ```css
     :is([class*="st-key-cal_sem_sig_"], [class*="st-key-cal_sem_ant_"]),
   ```

## Boundaries

- Modificar solo `views/calendario.py` y `styles.py`.
- No tocar el calendario del Dashboard (`ini_cal_grid`), el del Planificador (`menu_cal_grid`) ni las flechas del menú de Inicio.
- No cambiar las consultas ni convertir la página en un `st.fragment`.
- `homethinks.db` tiene cambios sin confirmar: no tocarlo, revertirlo ni incluirlo en un commit.
- No agregar dependencias, scripts de JavaScript ni esperas en Python.
- No ejecutar `streamlit run` (regla de `CLAUDE.md`): el usuario reinicia la app.
- Si el código no coincide con lo citado, DETENERSE e informar.

## Verification

**Mecánica**, desde la raíz del proyecto:

```powershell
python -m py_compile styles.py views/calendario.py
```

```powershell
python -c "import styles; c = styles.CLEAN_CSS; assert c.count('{') == c.count('}'); assert c.count('@starting-style') == 8; assert c.count('st-key-cal_sem_') == 8; print('OK')"
```

El primero no muestra nada; el segundo, `OK` (antes del cambio hay 7 bloques `@starting-style`).

**En la app**, tras pedir al usuario que reinicie con `python -m streamlit run app.py`. No hace falta guardar nada:

- **Avanzar y retroceder:** con › las semanas entran desde la derecha; con ‹, desde la izquierda. Las flechas, el título y los nombres de los días no se mueven.
- **Varias veces seguidas:** pulsar › cinco veces rápido. Cada clic cuenta y ninguna semana queda corrida o transparente.
- **Contenido:** durante la entrada no debe notarse el mes anterior dentro de la grilla nueva. Si se nota, DETENERSE e informar: no compensar con un retraso.
- **Elegir un día:** no se repite la entrada.
- **«Hoy»:** desde un mes posterior entra desde la izquierda; desde uno anterior, desde la derecha; en el mes actual no hay movimiento.
- **Primera apertura** (página recargada): el mes aparece sin deslizarse.
- **Medidas:** la separación entre semanas y el alto de la grilla son los mismos de antes, también en el teléfono (menos de 640 px), y no aparece desplazamiento horizontal.
- **Cámara lenta:** en DevTools › Animations, al 10 %, las semanas nunca se alejan más de 12 px de su sitio.
- **Movimiento reducido:** en DevTools › Rendering, activar `prefers-reduced-motion: reduce`. Solo queda el fundido.

**Done when**: los dos comandos pasan, el lado de entrada coincide con el sentido en las flechas y en «Hoy», y nada se anima al elegir un día.
