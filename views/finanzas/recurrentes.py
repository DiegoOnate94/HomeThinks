"""Vista: Movimientos recurrentes (gastos e ingresos fijos): pendientes por registrar, próximos y configuración."""
from datetime import date
from html import escape

import streamlit as st

import reloj
import services as svc
import styles
from database import SessionLocal
from views.common import (boton_ventana, cuando, ejecutar, en_lectura, familia_id, firma_filas, flash, mostrar_flash, num, plural,
                          usuario_id)
from views.finanzas import (cuotas_y_tasa, editor_reparto, es_moneda_base, etiqueta_cuenta, input_monto,
                            monto_cuenta)
from views.sesion import sesion_ventana

NONCE = "rec_form_nonce"
TABLA_NONCE = "rec_tabla_nonce"
TIPOS = list(svc.TIPOS_MOVIMIENTO)  # ["Ingreso", "Gasto"]


def _es_ingreso(rec) -> bool:
    return rec.TipoMovimientoId == svc.TIPOS_MOVIMIENTO["Ingreso"]


def _monto(rec, valor=None) -> str:
    return monto_cuenta(rec.MovimientoRecurrenteMonto if valor is None else valor, rec.cuenta)


def _clasificacion(rec) -> str:
    if rec.subcategoria:
        return f"{rec.categoria.CategoriaNombre} › {rec.subcategoria.SubCategoriaNombre}"
    return rec.categoria.CategoriaNombre if rec.categoria else "Sin categoría"


# ---------------------------------------------------------------------------
# Métricas
# ---------------------------------------------------------------------------
def seccion_metricas(recurrentes: list, pendientes: list) -> None:
    resumenes = svc.resumen_recurrentes(recurrentes)
    with st.container(border=True):
        if not resumenes:
            c = st.columns(3)
            c[0].metric("Ingresos fijos / mes", monto_cuenta(0, _CuentaBase))
            c[1].metric("Gastos fijos / mes", monto_cuenta(0, _CuentaBase))
            c[2].metric("Pendientes por registrar", len(pendientes))
            return
        for i, r in enumerate(resumenes):
            if len(resumenes) > 1:
                st.caption(f":material/currency_exchange: {r.moneda.MonedaCodigo if r.moneda else 'COP'}")
            c = st.columns(3)
            c[0].metric("Ingresos fijos / mes", svc.fmt_monto(r.ingresos_mes, r.moneda),
                        help="Estimado: cada recurrente activo llevado a su equivalente mensual.")
            c[1].metric("Gastos fijos / mes", svc.fmt_monto(r.gastos_mes, r.moneda),
                        delta=f"Balance {svc.fmt_monto(r.ingresos_mes - r.gastos_mes, r.moneda)}", delta_color="off")
            if i == 0:
                c[2].metric("Pendientes por registrar", len(pendientes),
                            help="Ocurrencias cuya fecha ya llegó y aún no se registran como movimiento.")


class _CuentaMoneda:
    """Adaptador mínimo para formatear montos con `monto_cuenta` a partir de una moneda."""

    def __init__(self, moneda):
        self.moneda = moneda

    @property
    def MonedaId(self):  # noqa: N802 (nombre del modelo)
        return self.moneda.MonedaId if self.moneda else svc.DEFAULT_MONEDA_ID


_CuentaBase = _CuentaMoneda(None)


# ---------------------------------------------------------------------------
# Pendientes y próximos
# ---------------------------------------------------------------------------
def form_registrar(o, cuentas: list, etiquetas: list[str]) -> None:
    rec = o.recurrente
    k = f"rec_reg_{rec.MovimientoRecurrenteId}_{o.fecha.isoformat()}"
    signo = "+ " if _es_ingreso(rec) else "− "
    st.markdown(f"**{escape(rec.MovimientoRecurrenteDescripcion)}** · {signo}{_monto(rec)}  \n"
                f"<small>Fecha prevista {o.fecha.strftime('%d/%m/%Y')} ({cuando(o.fecha)}) · "
                f"{escape(_clasificacion(rec))}</small>", unsafe_allow_html=True)
    por_id = {c.CuentaId: c for c in cuentas}
    ids = list(por_id)
    cuenta_id = st.selectbox("Cuenta", ids, index=ids.index(rec.CuentaId) if rec.CuentaId in ids else 0,
                             format_func=lambda i: etiqueta_cuenta(por_id[i]), key=f"{k}_cta")
    # El monto del recurrente solo sirve de propuesta en su moneda: $ 50.000 no son US$ 50.000.
    misma_moneda = por_id[cuenta_id].MonedaId == rec.cuenta.MonedaId
    if not misma_moneda:
        st.caption(f":material/currency_exchange: El recurrente es de {_monto(rec)} y esta cuenta es en "
                   f"{svc.codigo_moneda(por_id[cuenta_id])}: escribe el monto en la moneda de la cuenta.")
    with st.container(key=f"{k}_par2_monto"):
        c = st.columns(2)
    monto = input_monto(c[0], "Monto real", por_id[cuenta_id], f"{k}_monto_{cuenta_id}",
                        value=num(rec.MovimientoRecurrenteMonto) if misma_moneda else 0.0,
                        help="Ajústalo si este periodo el valor fue distinto (p. ej. servicios públicos).")
    fecha = c[1].date_input("Fecha", value=o.fecha, format="DD/MM/YYYY", key=f"{k}_fecha")
    tarjeta, valido = None, True
    if por_id[cuenta_id].CuentaTipo == "TCR" and not _es_ingreso(rec):
        st.markdown("##### :material/credit_card: Compra con tarjeta")
        kt = f"{k}_tcr_{cuenta_id}"
        cuotas, tasa = cuotas_y_tasa(kt)
        reparto, valido = editor_reparto(etiquetas, monto, key=f"{kt}_rep", tarjeta=por_id[cuenta_id])
        st.caption("La compra queda también en **Tarjetas**, en las compras registradas de esta tarjeta.")
        tarjeta = {"cuotas": cuotas, "tasa": tasa, "etiquetas": reparto}
    if st.button(":material/check_circle: Registrar movimiento", type="primary", disabled=monto <= 0 or not valido,
                 key=f"{k}_ok"):
        st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
        ejecutar(svc.registrar_ocurrencia_recurrente, familia_id(), rec.MovimientoRecurrenteId, o.fecha,
                 monto=monto, fecha_registro=fecha, cuenta_id=cuenta_id, usuario_id=usuario_id(), tarjeta=tarjeta,
                 ok=f"'{rec.MovimientoRecurrenteDescripcion}' del {o.fecha.strftime('%d/%m/%Y')} registrado.")


def seccion_pendientes(pendientes: list) -> None:
    with st.container(border=True):
        with st.container(key="rcr_cab_pend"):
            c = st.columns([3, 1], vertical_alignment="center")
        c[0].markdown(f"#### :material/alarm: Pendientes por registrar ({len(pendientes)})")
        if not pendientes:
            st.caption("Todo al día: no hay recurrentes con fecha vencida.")
            return
        if not en_lectura() and c[1].button(f"Registrar todos ({len(pendientes)})", type="primary", width="stretch",
                       key="rec_reg_todos", help="Registra cada ocurrencia con su monto fijo, en su fecha."):
            st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
            ejecutar(svc.registrar_pendientes_recurrentes, familia_id(), usuario_id=usuario_id(),
                     ok=f"{plural(len(pendientes), 'movimiento recurrente registrado', 'movimientos recurrentes registrados')}.")
        siguientes = {}  # solo la primera ocurrencia de cada recurrente se puede registrar u omitir (van en orden)
        for o in pendientes:
            siguientes.setdefault(o.recurrente.MovimientoRecurrenteId, o)
        for o in pendientes:
            rec = o.recurrente
            es_siguiente = siguientes[rec.MovimientoRecurrenteId] is o
            with st.container(key=f"rcr_pend_par2_{rec.MovimientoRecurrenteId}_{o.fecha.isoformat()}"):
                fila = st.columns([3.6, 1.6, 1.9, 1.5], vertical_alignment="center")
            icono = ":green[:material/arrow_upward:]" if _es_ingreso(rec) else ":red[:material/arrow_downward:]"
            fila[0].markdown(f"{icono} **{escape(rec.MovimientoRecurrenteDescripcion)}**  \n"
                             f"<small>{o.fecha.strftime('%d/%m/%Y')} ({cuando(o.fecha)}) · "
                             f"{escape(svc.nombre_cuenta(rec.cuenta))} · {escape(_clasificacion(rec))}</small>",
                             unsafe_allow_html=True)
            fila[1].markdown(f"**{('+ ' if _es_ingreso(rec) else '− ') + _monto(rec)}**")
            if en_lectura():
                continue
            if not es_siguiente:
                fila[2].caption("Registra antes la anterior")
                continue
            with fila[2]:
                boton_ventana(":material/check_circle: Registrar", ventana_registrar, rec.MovimientoRecurrenteId, o.fecha,
                              width="stretch", key=f"rec_reg_btn_{rec.MovimientoRecurrenteId}_{o.fecha.isoformat()}",
                              help="Revisa monto, cuenta y fecha antes de registrarlo")
            if fila[3].button(":material/skip_next: Omitir", key=f"rec_omit_{rec.MovimientoRecurrenteId}_{o.fecha.isoformat()}",
                              width="stretch", help="Salta esta fecha sin registrar movimiento."):
                st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
                ejecutar(svc.omitir_ocurrencia_recurrente, familia_id(), rec.MovimientoRecurrenteId, o.fecha,
                         ok=f"Se omitió '{rec.MovimientoRecurrenteDescripcion}' del {o.fecha.strftime('%d/%m/%Y')}.")


def seccion_proximos(recurrentes: list) -> None:
    proximos = svc.proximas_recurrentes(recurrentes, dias=30)
    with st.expander(f":material/calendar_month: Próximos 30 días ({len(proximos)})"):
        if not proximos:
            st.caption("No hay recurrentes programados en los próximos 30 días.")
            return
        st.dataframe([{
            "Fecha": o.fecha.strftime("%d/%m/%Y"),
            "Tipo": "Ingreso" if _es_ingreso(o.recurrente) else "Gasto",
            "Descripción": o.recurrente.MovimientoRecurrenteDescripcion,
            "Cuenta": svc.nombre_cuenta(o.recurrente.cuenta),
            "Monto": _monto(o.recurrente),
        } for o in proximos], hide_index=True, width="stretch")


# ---------------------------------------------------------------------------
# Formulario (crear / editar)
# ---------------------------------------------------------------------------
def campos_recurrente(db, cuentas: list, k: str, rec=None) -> dict:
    """Campos del recurrente; sin st.form para que categoría y día cambien en vivo.

    Las filas "_par2_" ponen dos campos por línea en el teléfono (styles.py)."""
    with st.container(key=f"{k}_rcr_tipo"):
        c = st.columns([2, 4])
    tipo_actual = ("Ingreso" if _es_ingreso(rec) else "Gasto") if rec else "Gasto"
    tipo = c[0].radio("Tipo", TIPOS, index=TIPOS.index(tipo_actual), horizontal=True, key=f"{k}_tipo")
    descripcion = c[1].text_input("Descripción", value=rec.MovimientoRecurrenteDescripcion if rec else "",
                                  placeholder="Ej: Arriendo, Salario, Netflix", max_chars=250, key=f"{k}_desc")
    por_cta = {x.CuentaId: x for x in cuentas}
    ids = list(por_cta)
    defecto = (ids.index(rec.CuentaId) if rec and rec.CuentaId in ids
               else next((i for i, x in enumerate(cuentas) if x.CuentaEsPrincipal), 0))
    with st.container(key=f"{k}_par2_clase"):
        c = st.columns([3, 2, 2])
    cuenta_id = c[0].selectbox("Cuenta", ids, index=defecto, format_func=lambda i: etiqueta_cuenta(por_cta[i]),
                               key=f"{k}_cta")
    if por_cta[cuenta_id].CuentaTipo == "TCR" and tipo == "Gasto":
        st.caption(":material/credit_card: Cada pago queda también como compra en **Tarjetas**, a 1 cuota. Al registrarlo a "
                   "mano puedes elegir cuotas, tasa y etiquetas.")
    categorias = svc.listar_categorias(db, familia_id(), tipo)
    por_cat = {x.CategoriaId: x for x in categorias}
    cats = [None, *por_cat]
    cat_id = c[1].selectbox("Categoría", cats, key=f"{k}_cat_{tipo}", placeholder="Sin categoría",
                            index=cats.index(rec.CategoriaId) if rec and rec.CategoriaId in cats else 0,
                            format_func=lambda i: "Sin categoría" if i is None else por_cat[i].CategoriaNombre)
    subs = svc.subcategorias_activas(por_cat[cat_id]) if cat_id else []
    por_sub = {s.SubCategoriaId: s for s in subs}
    opciones_sub = [None, *por_sub]
    sub_id = c[2].selectbox("Subcategoría", opciones_sub, key=f"{k}_sub_{tipo}_{cat_id}", disabled=not subs,
                            placeholder="Ninguna",
                            index=opciones_sub.index(rec.SubCategoriaId) if rec and rec.SubCategoriaId in opciones_sub
                            else 0,
                            format_func=lambda i: "Ninguna" if i is None else por_sub[i].SubCategoriaNombre)
    frecs = list(svc.FRECUENCIAS_RECURRENTE)
    misma_moneda = rec is not None and por_cta[cuenta_id].MonedaId == rec.cuenta.MonedaId
    with st.container(key=f"{k}_par2_monto"):
        c = st.columns(2)
    monto = input_monto(c[0], "Monto", por_cta[cuenta_id], f"{k}_monto_{por_cta[cuenta_id].MonedaId}",
                        value=num(rec.MovimientoRecurrenteMonto) if misma_moneda else 0.0)
    if rec and not misma_moneda:
        st.caption(f":material/currency_exchange: Antes era de {_monto(rec)}: escribe el monto en la moneda de la "
                   "cuenta nueva.")
    if not es_moneda_base(por_cta[cuenta_id]):
        st.caption(":material/currency_exchange: En otra moneda no suma en los totales del mes ni en el presupuesto.")
    frecuencia = c[1].selectbox("Frecuencia", frecs, key=f"{k}_frec",
                                index=frecs.index(rec.MovimientoRecurrenteFrecuencia) if rec else frecs.index("M"),
                                format_func=lambda f: svc.FRECUENCIAS_RECURRENTE[f][0])
    with st.container(key=f"{k}_par2_fechas"):
        c = st.columns(2)
    if rec:
        inicio = rec.MovimientoRecurrenteFechaInicio
        c[0].date_input("Fecha de inicio", value=inicio, format="DD/MM/YYYY", disabled=True, key=f"{k}_ini",
                        help="La fecha de inicio no se cambia; edita la frecuencia o el día.")
    else:
        inicio = c[0].date_input("Fecha de inicio", value=reloj.hoy(), format="DD/MM/YYYY", key=f"{k}_ini",
                                 help="Primera fecha posible. Las fechas pasadas quedan como pendientes por registrar.")
    dia = None
    if frecuencia in ("M", "A", "Q"):
        tope = 15 if frecuencia == "Q" else 31
        actual = rec.MovimientoRecurrenteDia if rec and rec.MovimientoRecurrenteFrecuencia == frecuencia else None
        sugerido = actual or (inicio.day - 15 if frecuencia == "Q" and inicio.day > 15 else inicio.day)
        dia = c[1].number_input("Primer día" if frecuencia == "Q" else "Día del mes", min_value=1,
                                max_value=tope, value=min(sugerido, tope), step=1, key=f"{k}_dia_{frecuencia}",
                                help="Quincenal: el segundo pago cae 15 días después (p. ej. 15 y 30). Un día 31 "
                                     "se ajusta al último día de los meses cortos.")
    else:
        c[1].caption("Se repite desde la fecha de inicio "
                     + ("cada día." if frecuencia == "D" else "cada 7 días."))
    con_fin = st.toggle("Tiene fecha de fin", value=bool(rec and rec.MovimientoRecurrenteFechaFin), key=f"{k}_confin")
    fin = None
    if con_fin:
        fin = st.date_input("Fecha de fin", format="DD/MM/YYYY", key=f"{k}_fin", min_value=inicio,
                            value=(rec.MovimientoRecurrenteFechaFin if rec and rec.MovimientoRecurrenteFechaFin
                                   else max(inicio, reloj.hoy())))
    automatico = st.toggle(
        "Registrar automáticamente", value=bool(rec and rec.MovimientoRecurrenteAutomatico), key=f"{k}_auto",
        help="Al llegar la fecha, se registra solo con el monto fijo la próxima vez que alguien de la familia abra "
             "la app. Déjalo apagado si el valor cambia cada vez (p. ej. servicios públicos).")
    return dict(cuenta_id=cuenta_id, tipo=tipo, monto=monto, descripcion=descripcion, frecuencia=frecuencia,
                inicio=inicio, dia=int(dia) if dia else None, fecha_fin=fin, categoria_id=cat_id,
                subcategoria_id=sub_id, automatico=automatico)


def form_nuevo(db, cuentas: list) -> None:
    n = st.session_state.get(NONCE, 0)
    k = f"rec_new_{n}"
    if not cuentas:
        st.info("Primero crea una cuenta en 'Mis Cuentas'.")
        return
    v = campos_recurrente(db, cuentas, k)
    if v["descripcion"].strip() and v["monto"] > 0:
        try:
            fechas = list(_primeras(v))
        except svc.ServiceError as e:
            st.caption(f":material/warning: {e}")
        else:
            st.caption(":material/info: Próximas fechas: " + (", ".join(f.strftime("%d/%m/%Y") for f in fechas) or "ninguna"))
    if st.button("Crear recurrente", type="primary", disabled=v["monto"] <= 0, key=f"{k}_crear"):
        with SessionLocal() as s:
            try:
                svc.crear_recurrente(s, familia_id(), v["cuenta_id"], v["tipo"], v["monto"], v["descripcion"],
                                     v["frecuencia"], v["inicio"], dia=v["dia"], fecha_fin=v["fecha_fin"],
                                     categoria_id=v["categoria_id"], subcategoria_id=v["subcategoria_id"],
                                     automatico=v["automatico"], usuario_id=usuario_id())
            except svc.ServiceError as e:
                st.error(str(e))
                return
        st.session_state[NONCE] = n + 1
        st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
        flash(f"Recurrente '{v['descripcion'].strip()}' creado.")
        st.rerun()


def _primeras(v: dict, cantidad: int = 4):
    dia = v["dia"] if v["frecuencia"] in ("M", "A", "Q") else None
    for i, f in enumerate(svc.iterar_fechas_recurrencia(v["frecuencia"], v["inicio"], dia, v["inicio"],
                                                        v["fecha_fin"])):
        if i >= cantidad:
            return
        yield f


# ---------------------------------------------------------------------------
# Listado y acciones
# ---------------------------------------------------------------------------
def tabla_recurrentes(recurrentes: list):
    filas = [{
        "Estado": {"A": "Activo", "P": "Pausado", "I": "Inactivo"}.get(r.MovimientoRecurrenteEstado, "")
        if r.MovimientoRecurrenteProximaFecha or r.MovimientoRecurrenteEstado != "A" else "Finalizado",
        "Tipo": "Ingreso" if _es_ingreso(r) else "Gasto",
        "Descripción": r.MovimientoRecurrenteDescripcion,
        "Monto": _monto(r),
        "Frecuencia": svc.describir_frecuencia(r),
        "Registro": "Automático" if r.MovimientoRecurrenteAutomatico else "Manual",
        "Próxima": r.MovimientoRecurrenteProximaFecha.strftime("%d/%m/%Y") if r.MovimientoRecurrenteProximaFecha
        else "—",
        "Cuenta": svc.nombre_cuenta(r.cuenta),
        "Categoría": _clasificacion(r),
    } for r in recurrentes]
    evento = st.dataframe(filas, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                          # firma_filas: si el registro automático u otra acción cambia el orden, la selección
                          # (por posición) no pasa a otro recurrente.
                          key=f"rec_tabla_{st.session_state.get(TABLA_NONCE, 0)}_"
                              f"{firma_filas(r.MovimientoRecurrenteId for r in recurrentes)}")
    sel = evento.selection.rows if evento else []
    return recurrentes[sel[0]] if sel and sel[0] < len(recurrentes) else None


def historial_recurrente(db, rec, contenedor) -> None:
    with contenedor.popover(":material/receipt_long: Historial", width="stretch"):
        movs = svc.ultimos_movimientos_recurrente(db, familia_id(), rec.MovimientoRecurrenteId)
        if movs:
            st.dataframe([{"Fecha": m.MovimientoFecha.strftime("%d/%m/%Y"), "Cuenta": m.cuenta.CuentaNombre,
                           "Monto": monto_cuenta(m.MovimientoMonto, m.cuenta),
                           "Estado": "Activo" if m.MovimientoEstado == "A" else "Anulado"} for m in movs],
                         hide_index=True, width="stretch")
        else:
            st.caption("Aún no ha generado movimientos.")


def panel_acciones(db, rec) -> None:
    if rec is None:
        st.caption("Selecciona un recurrente de la tabla para ver su historial." if en_lectura() else
                   "Selecciona un recurrente de la tabla para editarlo, pausarlo, eliminarlo o ver su historial.")
        return
    nombre = rec.MovimientoRecurrenteDescripcion
    if en_lectura():
        historial_recurrente(db, rec, st)
        return
    with st.container(key="rcr_par2_acciones"):
        c = st.columns(4)
    with c[0]:
        boton_ventana(":material/edit: Editar", ventana_editar, rec.MovimientoRecurrenteId, nombre, width="stretch",
                      key=f"rec_edit_btn_{rec.MovimientoRecurrenteId}")
    if rec.MovimientoRecurrenteEstado == "A":
        if c[1].button(":material/pause: Pausar", width="stretch", key=f"rec_pausa_{rec.MovimientoRecurrenteId}",
                       help="Deja de generar pendientes hasta que lo reanudes."):
            st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
            ejecutar(svc.pausar_recurrente, familia_id(), rec.MovimientoRecurrenteId, ok=f"'{nombre}' pausado.")
    elif rec.MovimientoRecurrenteEstado == "P":
        if c[1].button(":material/play_arrow: Reanudar", width="stretch", key=f"rec_reanuda_{rec.MovimientoRecurrenteId}",
                       help="Las fechas que pasaron durante la pausa no se generan."):
            st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
            ejecutar(svc.reanudar_recurrente, familia_id(), rec.MovimientoRecurrenteId, ok=f"'{nombre}' reanudado.")
    historial_recurrente(db, rec, c[2])
    with c[3].popover(":material/delete: Eliminar", width="stretch"):
        st.caption("Si ya generó movimientos se inactiva (el histórico se conserva); si no, se elimina. Los "
                   "movimientos registrados no se borran.")
        if st.button(":material/delete: Confirmar", type="primary", key=f"rec_del_{rec.MovimientoRecurrenteId}"):
            with SessionLocal() as s:
                try:
                    eliminado = svc.eliminar_recurrente(s, familia_id(), rec.MovimientoRecurrenteId)
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
            flash(f"'{nombre}' eliminado." if eliminado else f"'{nombre}' tenía movimientos: se inactivó.")
            st.rerun()


# ---------------------------------------------------------------------------
# Ventanas corredizas (como en Mis Cuentas): nuevo, editar y registrar una ocurrencia. Leen con `sesion_ventana()` porque
# se vuelven a ejecutar solas; al guardar, la página se recarga y la ventana se cierra.
# styles.py les pone fondo blanco (st-key-rcr_drawer_*).
# ---------------------------------------------------------------------------
@st.dialog("Nuevo movimiento recurrente", width="medium", position="right", icon=":material/add:")
def ventana_nuevo() -> None:
    with st.container(key="rcr_drawer_nuevo"), sesion_ventana() as db:
        form_nuevo(db, svc.listar_cuentas(db, familia_id(), con_bolsillos=False))


def _recurrente_en_ventana(db, recurrente_id: int):
    rec = next((r for r in svc.recurrentes_visibles(db, familia_id()) if r.MovimientoRecurrenteId == recurrente_id),
               None)
    if rec is None:
        st.info("Este recurrente ya no está disponible. Cierra la ventana para actualizar la página.")
    return rec


def ventana_editar(recurrente_id: int, nombre: str) -> None:
    st.dialog(f"Editar: {nombre}", width="medium", position="right",
              icon=":material/edit:")(_contenido_editar)(recurrente_id)


def _contenido_editar(recurrente_id: int) -> None:
    with st.container(key="rcr_drawer_editar"), sesion_ventana() as db:
        rec = _recurrente_en_ventana(db, recurrente_id)
        if rec is None:
            return
        k = f"rec_edit_{rec.MovimientoRecurrenteId}"
        v = campos_recurrente(db, svc.listar_cuentas(db, familia_id(), con_bolsillos=False), k, rec)
        st.caption("Los movimientos ya registrados no cambian.")
        if st.button("Guardar cambios", type="primary", disabled=v["monto"] <= 0, key=f"{k}_ok"):
            st.session_state[TABLA_NONCE] = st.session_state.get(TABLA_NONCE, 0) + 1
            ejecutar(svc.actualizar_recurrente, familia_id(), rec.MovimientoRecurrenteId, v["cuenta_id"], v["tipo"],
                     v["monto"], v["descripcion"], v["frecuencia"], dia=v["dia"], fecha_fin=v["fecha_fin"],
                     categoria_id=v["categoria_id"], subcategoria_id=v["subcategoria_id"],
                     automatico=v["automatico"], ok=f"'{v['descripcion'].strip()}' actualizado.")


@st.dialog("Registrar recurrente", width="medium", position="right", icon=":material/check_circle:")
def ventana_registrar(recurrente_id: int, fecha: date) -> None:
    with st.container(key="rcr_drawer_registrar"), sesion_ventana() as db:
        pendientes = svc.pendientes_recurrentes(svc.recurrentes_visibles(db, familia_id()))
        o = next((x for x in pendientes
                  if x.recurrente.MovimientoRecurrenteId == recurrente_id and x.fecha == fecha), None)
        if o is None:
            st.info("Esta fecha ya no está pendiente. Cierra la ventana para actualizar la página.")
            return
        form_registrar(o, svc.listar_cuentas(db, familia_id(), con_bolsillos=False),
                       [e.EtiquetaNombre for e in svc.listar_etiquetas(db, familia_id())])


@st.fragment
def encabezado() -> None:
    """Título a la izquierda y "Nuevo recurrente" a la derecha, que abre su ventana corrediza."""
    with st.container(key="rcr_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Recurrentes", "Gastos e ingresos fijos: arriendo, salario, suscripciones")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        nuevo = st.button(":material/add: Nuevo recurrente", type="primary", key="rcr_btn_nuevo",
                          help="Un gasto o ingreso que se repite: arriendo, salario, una suscripción…")
    if nuevo:
        ventana_nuevo()


def render(db) -> None:
    with st.container(key="ht_frag_encabezado_rcr"):
        encabezado()
    mostrar_flash()
    recurrentes = svc.recurrentes_visibles(db, familia_id())
    pendientes = svc.pendientes_recurrentes(recurrentes)
    seccion_metricas(recurrentes, pendientes)
    seccion_pendientes(pendientes)
    seccion_proximos(recurrentes)
    if not recurrentes:
        with st.container(border=True):
            st.info("Aún no hay movimientos recurrentes." if en_lectura() else
                    "Aún no tienes movimientos recurrentes. Crea el primero con «Nuevo recurrente», arriba.")
    if recurrentes:
        with st.container(border=True):
            with st.container(key="rcr_cab_mis"):
                st.markdown("#### :material/event_repeat: Mis recurrentes")
            panel_acciones(db, tabla_recurrentes(recurrentes))
