"""Vista: Presupuestos (tope mensual por subcategoría de gasto y su ejecución)."""
from datetime import date
from html import escape

import streamlit as st

import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import (MESES, ajuste_inicio_mes, ejecutar, familia_id, mostrar_flash, moneda, num, porcentaje,
                          rango_periodo)

UMBRAL_ALERTA = 85


def preparar_periodo(db) -> tuple[int, int]:
    """Fija el mes elegido (por defecto, el mes en curso) antes de dibujar el encabezado, que lo usa."""
    en_curso = svc.periodo_de_fecha(date.today(), svc.dia_inicio_mes(db, familia_id()))
    if st.session_state.pop("_inicio_mes_cambio", False):  # cambió el día de inicio: volver al mes en curso
        st.session_state["pre_anio"], st.session_state["pre_mes"] = en_curso.anio, en_curso.mes
    st.session_state.setdefault("pre_anio", en_curso.anio)
    st.session_state.setdefault("pre_mes", en_curso.mes)
    return st.session_state["pre_anio"], st.session_state["pre_mes"]


def selector_periodo(db) -> tuple[int, int]:
    hoy = date.today()
    dia = svc.dia_inicio_mes(db, familia_id())
    with st.container(border=True):
        with st.container(key="pre_par2_periodo"):  # en el teléfono, Año | Mes en una línea (styles.py)
            c = st.columns(2)
        anios = list(range(hoy.year - 2, hoy.year + 3))
        anio = c[0].selectbox("Año", anios, key="pre_anio")
        mes = c[1].selectbox("Mes", range(1, 13), format_func=lambda m: MESES[m - 1], key="pre_mes")
        with st.container(key="pre_periodo", horizontal=True, vertical_alignment="center",
                          horizontal_alignment="distribute"):
            st.markdown(f"Gastos del **{rango_periodo(svc.periodo_mes(anio, mes, dia))}**", width="content")
            ajuste_inicio_mes(db, "pre_inicio")
    return anio, mes


def resumen(ejecucion) -> None:
    total = sum(num(e.presupuesto) for e in ejecucion)
    gastado = sum(num(e.ejecutado) for e in ejecucion)
    with st.container(border=True):
        c = st.columns(3)
        c[0].metric("Presupuestado", moneda(total))
        c[1].metric("Ejecutado", moneda(gastado))
        c[2].metric("Disponible", moneda(total - gastado))
        if total > 0:
            pct = gastado / total * 100
            st.progress(min(pct / 100, 1.0), text=f"{porcentaje(pct)} del presupuesto total consumido")


def fila_ejecucion(e) -> bool:
    """Dibuja el rubro; devuelve True si se pulsó "Editar" (la ventana se abre después de la lista)."""
    pct = float(e.porcentaje)
    if pct > 100:
        icono, estado = ":red[:material/error:]", f"Excedido en {moneda(-e.restante)}"
    elif pct >= UMBRAL_ALERTA:
        icono, estado = ":orange[:material/warning:]", f"Atención: quedan {moneda(e.restante)}"
    else:
        icono, estado = ":green[:material/check_circle:]", f"Quedan {moneda(e.restante)}"
    with st.container(key=f"pre_ejec_{e.presupuesto_id}"):  # en el teléfono, Editar va junto al nombre
        c = st.columns([4, 1.5], vertical_alignment="center")
    with c[0]:
        st.markdown(f"{icono} **{escape(e.subcategoria_nombre)}** <small>· {escape(e.categoria_nombre)}</small>",
                    unsafe_allow_html=True)
        st.progress(min(pct / 100, 1.0),
                    text=f"{moneda(e.ejecutado)} de {moneda(e.presupuesto)} · {porcentaje(pct)} · {estado}")
    return c[1].button(":material/edit: Editar", width="stretch", key=f"pre_edit_{e.presupuesto_id}",
                       help=f"Editar o quitar el tope de {e.subcategoria_nombre}")


# ---------------------------------------------------------------------------
# Ventanas corredizas (como en Mis Cuentas): definir, copiar y editar. Abren su propia sesión de BD porque se
# vuelven a ejecutar solas; al guardar, ejecutar() recarga la página y la ventana se cierra.
# styles.py les pone fondo blanco (st-key-pre_drawer_*).
# ---------------------------------------------------------------------------
def ventana_editar(presupuesto_id: int, nombre: str, anio: int, mes: int) -> None:
    st.dialog(f"Editar: {nombre}", width="medium", position="right",
              icon=":material/edit:")(_contenido_editar)(presupuesto_id, anio, mes)


def _contenido_editar(presupuesto_id: int, anio: int, mes: int) -> None:
    with st.container(key="pre_drawer_editar"), SessionLocal() as db:
        e = next((x for x in svc.obtener_ejecucion_presupuesto(db, familia_id(), anio, mes)
                  if x.presupuesto_id == presupuesto_id), None)
        if e is None:
            st.info("Este tope ya no existe. Cierra la ventana para actualizar la página.")
            return
        st.markdown(f"**{escape(e.subcategoria_nombre)}** <small>· {escape(e.categoria_nombre)} · "
                    f"{MESES[mes - 1]} {anio}</small>  \n<small>Ejecutado {moneda(e.ejecutado)} · "
                    f"{porcentaje(float(e.porcentaje))}</small>", unsafe_allow_html=True)
        with st.form(f"form_pre_edit_{e.presupuesto_id}", border=False):
            nuevo = st.number_input("Monto presupuestado", min_value=0.0, value=num(e.presupuesto), step=10000.0,
                                    format="%.0f")
            if st.form_submit_button("Guardar", type="primary"):
                ejecutar(svc.guardar_presupuesto, e.subcategoria_id, anio, mes, nuevo, familia_id=familia_id(),
                         ok=f"Presupuesto de '{e.subcategoria_nombre}' actualizado.")
        st.caption("Quitarlo deja sus gastos del mes fuera del presupuesto (en «Gasto sin presupuesto»).")
        if st.button(":material/delete: Quitar del presupuesto", key=f"pre_del_{e.presupuesto_id}"):
            ejecutar(svc.eliminar_presupuesto, familia_id(), e.presupuesto_id,
                     ok=f"'{e.subcategoria_nombre}' quitada del presupuesto.")


def ventana_definir(anio: int, mes: int) -> None:
    st.dialog(f"Definir presupuesto · {MESES[mes - 1]} {anio}", width="medium", position="right",
              icon=":material/add:")(_contenido_definir)(anio, mes)


def _contenido_definir(anio: int, mes: int) -> None:
    with st.container(key="pre_drawer_definir"), SessionLocal() as db:
        form_presupuesto(db, anio, mes, svc.obtener_ejecucion_presupuesto(db, familia_id(), anio, mes))


def ventana_copiar(anio: int, mes: int) -> None:
    st.dialog("Copiar presupuesto", width="medium", position="right",
              icon=":material/content_copy:")(_contenido_copiar)(anio, mes)


def _contenido_copiar(anio: int, mes: int) -> None:
    with st.container(key="pre_drawer_copiar"):
        form_copiar(anio, mes)


def encabezado(anio: int, mes: int) -> None:
    """Título a la izquierda y, a la derecha, "Definir presupuesto" y "Copiar" para el mes elegido."""
    with st.container(key="pre_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Presupuestos", "Tope mensual por subcategoría de gasto y su ejecución")
    origen = MESES[(mes - 2) % 12]
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        definir = st.button(":material/add: Definir presupuesto", type="primary", key="pre_btn_definir",
                            help=f"Define o cambia el tope de una subcategoría en {MESES[mes - 1]} {anio}")
        copiar = st.button(":material/content_copy: Copiar mes anterior", key="pre_btn_copiar",
                           help=f"Copia los topes de {origen} a {MESES[mes - 1]}")
    if definir:
        ventana_definir(anio, mes)
    elif copiar:
        ventana_copiar(anio, mes)


def gasto_fuera(db, anio: int, mes: int) -> None:
    """Gastos del mes que no suman a ningún tope: así el Ejecutado cuadra con los gastos del Dashboard."""
    fuera = svc.gasto_sin_presupuesto(db, familia_id(), anio, mes)
    if not fuera:
        return
    total = sum(num(g.total) for g in fuera)
    with st.container(border=True):
        st.markdown("#### :material/warning: Gasto sin presupuesto")
        st.markdown(f"<span class='ht-chip ht-chip-warn'>{moneda(total)} fuera del presupuesto</span>",
                    unsafe_allow_html=True)
        st.caption("Estos gastos del mes no tienen subcategoría o su subcategoría no tiene tope, así que no suman "
                   "al Ejecutado. Asígnales subcategoría en Transacciones o define su tope en "
                   "'Definir presupuesto'.")
        for g in fuera:
            st.markdown(f"**{escape(g.nombre)}** <small>· {g.cantidad} gasto{'s' if g.cantidad != 1 else ''}"
                        f"</small> — {moneda(g.total)}", unsafe_allow_html=True)


def form_presupuesto(db, anio: int, mes: int, ejecucion) -> None:
    subs = svc.listar_subcategorias(db, familia_id(), "Gasto")
    if not subs:
        st.info("No hay subcategorías de gasto. Créalas en Finanzas › Categorías.")
        return
    actuales = {e.subcategoria_id: e.presupuesto for e in ejecucion}
    por_id = {s.SubCategoriaId: s for s in subs}
    with st.form("form_presupuesto", clear_on_submit=True, border=False):
        sub_id = st.selectbox(
            "Subcategoría", list(por_id),
            format_func=lambda i: f"{por_id[i].categoria.CategoriaNombre} › {por_id[i].SubCategoriaNombre}"
            + (f"  (actual {moneda(actuales[i])})" if i in actuales else ""))
        with st.container(key="pre_def_par2_monto"):  # en el teléfono, monto y botón en una línea
            monto = st.number_input("Monto del mes", min_value=0.0, step=10000.0, format="%.0f")
            guardar = st.form_submit_button("Guardar", type="primary")
        if guardar:
            ejecutar(svc.guardar_presupuesto, sub_id, anio, mes, monto, familia_id=familia_id(),
                     ok=f"Presupuesto de '{por_id[sub_id].SubCategoriaNombre}' guardado.")


def resumen_etiquetas(ejecucion) -> None:
    """Totales presupuestado / ejecutado por etiqueta (Vivienda, Ocio, Deudas…)."""
    grupos: dict[str, list] = {}
    for e in ejecucion:
        grupos.setdefault(e.etiqueta_nombre or "Sin etiqueta", []).append(e)
    with st.container(border=True):
        st.markdown("#### :material/sell: Por etiqueta")
        st.dataframe([{
            "Etiqueta": nombre,
            "Presupuestado": moneda(sum(num(x.presupuesto) for x in filas)),
            "Ejecutado": moneda(sum(num(x.ejecutado) for x in filas)),
            "Disponible": moneda(sum(num(x.restante) for x in filas)),
        } for nombre, filas in grupos.items()], hide_index=True, width="stretch")


def form_copiar(anio: int, mes: int) -> None:
    origen_anio, origen_mes = (anio - 1, 12) if mes == 1 else (anio, mes - 1)
    st.caption(f"Copia los topes de {MESES[origen_mes - 1]} {origen_anio} a {MESES[mes - 1]} {anio}.")
    sobrescribir = st.checkbox("Reemplazar los montos que ya existan en este mes", key="pre_copiar_sobre")
    if st.button(f":material/content_copy: Copiar desde {MESES[origen_mes - 1]}", type="primary",
                 key="pre_copiar"):
        ejecutar(svc.copiar_presupuesto_mes, familia_id(), origen_anio, origen_mes, anio, mes, sobrescribir,
                 ok=f"Presupuesto de {MESES[origen_mes - 1]} copiado a {MESES[mes - 1]}.")


def render(db) -> None:
    encabezado(*preparar_periodo(db))
    mostrar_flash()
    anio, mes = selector_periodo(db)
    ejecucion = svc.obtener_ejecucion_presupuesto(db, familia_id(), anio, mes)
    # Con key: si no caben lado a lado, la columna derecha baja debajo de la izquierda (ver styles.py).
    with st.container(key="pre_cols"):
        izq, der = st.columns([3, 2])
    with izq:
        if ejecucion:
            resumen(ejecucion)
            gasto_fuera(db, anio, mes)
            with st.container(border=True):
                st.markdown("#### :material/trending_up: Ejecución por rubro")
                st.caption(f":green[:material/check_circle:] bajo {UMBRAL_ALERTA} % · :orange[:material/warning:] desde {UMBRAL_ALERTA} % · :red[:material/error:] más de 100 %. "
                           "Solo cuentan gastos activos; las transferencias no suman.")
                etiqueta_actual = object()
                editar = None
                for e in ejecucion:  # ya viene ordenada por etiqueta
                    if e.etiqueta_nombre != etiqueta_actual:
                        etiqueta_actual = e.etiqueta_nombre
                        st.markdown(f"**:material/sell: {escape(etiqueta_actual or 'Sin etiqueta').upper()}**")
                    if fila_ejecucion(e):
                        editar = e
                if editar is not None:
                    ventana_editar(editar.presupuesto_id, editar.subcategoria_nombre, anio, mes)
        else:
            with st.container(border=True):
                st.info(f"No hay presupuesto definido para {MESES[mes - 1]} {anio}. Usa «Definir presupuesto» o "
                        "«Copiar mes anterior», arriba.")
            gasto_fuera(db, anio, mes)
    with der:
        if ejecucion:
            resumen_etiquetas(ejecucion)
