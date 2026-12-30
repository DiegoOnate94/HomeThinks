"""Vista: CDT (Certificados de Depósito a Término): apertura, calendario de intereses, cobro y liquidación."""
from datetime import date
from html import escape

import streamlit as st

import reloj
import services as svc
import styles
from views.common import (boton_ventana, cuando, ejecutar, en_lectura, familia_id, flash, mostrar_flash, num, plural, porcentaje,
                          usuario_id)
from views.finanzas import input_monto
from views.sesion import sesion_ventana

NONCE = "cdt_form_nonce"
PLAZOS_RAPIDOS = {90: "90 días", 180: "180 días", 360: "360 días", 540: "540 días", 720: "720 días"}


def _m(valor, moneda) -> str:
    """Monto en la moneda del CDT: '$ 1.000.000' (COP) o 'US$ 250,00 USD'."""
    texto = svc.fmt_monto(valor, moneda)
    if moneda is None or moneda.MonedaId == svc.DEFAULT_MONEDA_ID:
        return texto
    return f"{texto}\u00a0{moneda.MonedaCodigo}"


def _pct(valor) -> str:
    return porcentaje(valor, 2)


def _selector_subcategoria(subcategorias: list, key: str):
    por_id = {s.SubCategoriaId: s for s in subcategorias}
    return st.selectbox("Subcategoría del ingreso", [None, *por_id], key=key, placeholder="Sin subcategoría",
                        format_func=lambda i: "Sin subcategoría" if i is None
                        else f"{por_id[i].categoria.CategoriaNombre} › {por_id[i].SubCategoriaNombre}",
                        help="Los intereses se registran como ingreso en la cuenta del CDT.")


# ---------------------------------------------------------------------------
# Métricas
# ---------------------------------------------------------------------------
def seccion_metricas(cdts: list) -> None:
    resumenes = svc.resumen_cdts(cdts)
    with st.container(border=True):
        # Con key: identifica la tarjeta para compactarla en el teléfono (ver styles.py).
        if not resumenes:
            with st.container(key="cdt_resumen_0"):
                c = st.columns(3)
            c[0].metric("Capital invertido", _m(0, None))
            c[1].metric("Intereses por cobrar", _m(0, None))
            c[2].metric("Próximo pago", "—")
            return
        for i, r in enumerate(resumenes):
            if len(resumenes) > 1:
                st.caption(f":material/currency_exchange: {r.moneda.MonedaCodigo if r.moneda else 'COP'}")
            with st.container(key=f"cdt_resumen_{i}"):
                c = st.columns(3)
            c[0].metric("Capital invertido", svc.fmt_monto(r.invertido, r.moneda))
            c[1].metric("Intereses por cobrar", svc.fmt_monto(r.intereses_por_cobrar, r.moneda),
                        help="Intereses netos (después de retención) que faltan por recibir de los CDT activos.")
            if r.proximo_pago:
                c[2].metric("Próximo pago", r.proximo_pago.strftime("%d/%m/%Y"),
                            delta=f"{r.proximo_cdt} · {cuando(r.proximo_pago)}", delta_color="off")
            else:
                c[2].metric("Próximo pago", "—")


# ---------------------------------------------------------------------------
# Nuevo CDT
# ---------------------------------------------------------------------------
@st.dialog("Abrir CDT", width="medium", position="right", icon=":material/savings:")
def dialogo_nuevo_cdt(cuenta_id: int) -> None:
    """Apertura de un CDT con la cuenta fija ('Mis Cuentas' y página 'CDT'), en ventana corrediza desde la
    derecha (fondo blanco por st-key-cta_drawer_cdt, en styles.py)."""
    with st.container(key="cta_drawer_cdt"), sesion_ventana() as db:
        try:
            cuenta = svc.obtener_cuenta(db, familia_id(), cuenta_id)
        except svc.ServiceError as e:
            st.error(str(e))
            return
        form_nuevo_cdt(db, cuenta)


def form_nuevo_cdt(db, cuenta) -> None:
    n = st.session_state.get(NONCE, 0)
    k = f"cdt_new_{cuenta.CuentaId}_{n}"
    st.caption(f"Cuenta asociada: **{svc.etiqueta_cuenta(cuenta)}**. De aquí sale el capital y aquí llegan los "
               "intereses y el capital al vencimiento. El CDT queda en la moneda de esta cuenta.")
    cuenta_id = cuenta.CuentaId
    # Grupo "_grupo2_": en el teléfono las tres filas se reparten de a dos campos por línea (ver styles.py).
    with st.container(key=f"{k}_grupo2_cdt"):
        fila_banco, fila_monto, fila_plazo = st.columns(2), st.columns(3), st.columns(3)
    c = fila_banco
    entidad = c[0].text_input("Entidad", value=cuenta.CuentaEntidad or "", placeholder="Ej: Bancolombia",
                              key=f"{k}_entidad")
    numero = c[1].text_input("N.º (opcional)", max_chars=50, key=f"{k}_numero")
    c = fila_monto
    monto = input_monto(c[0], "Monto", cuenta, f"{k}_monto_{cuenta.MonedaId}")
    tasa = c[1].number_input("Tasa (% E.A.)", min_value=0.0, max_value=100.0, step=0.05, format="%.2f",
                             key=f"{k}_tasa", help="Tasa efectiva anual pactada con el banco.")
    apertura = c[2].date_input("Apertura", value=reloj.hoy(), format="DD/MM/YYYY", key=f"{k}_apertura")
    c = fila_plazo
    plazo = c[0].number_input("Plazo (días)", min_value=1, max_value=svc.MAX_PLAZO_CDT, value=360, step=30,
                              key=f"{k}_plazo", help="Plazos comunes: 90, 180, 360 o 540 días.")
    periodicidad = c[1].selectbox("Pago de interés", list(svc.PERIODICIDADES_CDT), index=4,
                                  key=f"{k}_period",
                                  # "Al vencimiento" no cabe en media pantalla del teléfono.
                                  format_func=lambda p: "Al vencer" if p == "V" else svc.PERIODICIDADES_CDT[p][0])
    retencion = c[2].number_input("Retención (%)", min_value=0.0, max_value=100.0,
                                  value=float(svc.RETENCION_CDT_DEFECTO), step=0.5, format="%.2f",
                                  key=f"{k}_ret", help="Retención en la fuente: se descuenta de cada pago de intereses.")
    existente = st.toggle("Es un CDT anterior: no descontar el capital de la cuenta",
                          key=f"{k}_existente")
    if monto > 0 and tasa > 0:
        try:
            pagos = svc.calcular_pagos_cdt(monto, tasa, apertura, int(plazo), periodicidad, retencion)
        except svc.ServiceError as e:
            st.caption(f":material/warning: {e}")
        else:
            mon = cuenta.moneda
            bruto = sum(num(p.bruto) for p in pagos)
            neto = sum(num(p.neto) for p in pagos)
            st.caption(f":material/info: Vence el **{pagos[-1].fecha.strftime('%d/%m/%Y')}** · {plural(len(pagos), 'pago')} de "
                       f"intereses · Intereses brutos {_m(bruto, mon)} − retención "
                       f"{_m(bruto - neto, mon)} = **{_m(neto, mon)} netos** · Recibes al final "
                       f"{_m(monto + (num(pagos[-1].neto)), mon)} (capital + último pago).")
            if len(pagos) > 1:
                st.dataframe([{"Fecha": p.fecha.strftime("%d/%m/%Y"), "Días": p.dias, "Bruto": _m(p.bruto, mon),
                               "Retención": _m(p.retencion, mon), "Neto": _m(p.neto, mon)} for p in pagos],
                             hide_index=True, width="stretch", height=min(38 + 35 * len(pagos), 250))
    if not existente:
        st.caption(f"El capital se descuenta de '{svc.nombre_cuenta(cuenta)}' (no cuenta como gasto).")
    if st.button("Crear CDT", type="primary", disabled=monto <= 0 or tasa <= 0, key=f"{k}_crear"):
        try:
            svc.crear_cdt(db, familia_id(), entidad, monto, tasa, int(plazo), apertura, periodicidad,
                          cuenta_id, retencion_pct=retencion, numero=numero,
                          descontar_de_cuenta=not existente, usuario_id=usuario_id())
        except svc.ServiceError as e:
            st.error(str(e))
            return
        st.session_state[NONCE] = n + 1
        flash(f"CDT en {entidad.strip()} creado con su calendario de intereses. Gestiónalo en el menú 'CDT'.")
        st.rerun()


# ---------------------------------------------------------------------------
# Tarjeta por CDT
# ---------------------------------------------------------------------------
def tabla_pagos(cdt) -> None:
    mon = cdt.moneda
    pagos = svc.pagos_cdt_ordenados(cdt)
    st.dataframe([{
        "#": i,
        "Fecha": p.CDTPagoFecha.strftime("%d/%m/%Y"),
        "Bruto": _m(p.CDTPagoMontoBruto, mon),
        "Retención": _m(p.CDTPagoRetencion, mon),
        "Neto": _m(p.CDTPagoMontoNeto, mon),
        "Estado": "Cobrado" if p.CDTPagoEstado == "C" else (
            "Por cobrar" if p.CDTPagoFecha <= reloj.hoy() else "Pendiente"),
    } for i, p in enumerate(pagos, start=1)], hide_index=True, width="stretch",
        height=min(38 + 35 * len(pagos), 320))


def form_cobrar(cdt, subcategorias: list) -> None:
    pago = svc.proximo_pago_cdt(cdt)
    pendientes = [p for p in cdt.pagos if p.CDTPagoEstado == "P"]
    if pago is None or len(pendientes) <= 1:
        return
    mon = cdt.moneda
    k = f"cdt_cob_{cdt.CDTId}"
    numero = svc.pagos_cdt_ordenados(cdt).index(pago) + 1
    st.markdown(f"**{_m(pago.CDTPagoMontoNeto, mon)} netos** · {pago.CDTPagoFecha.strftime('%d/%m/%Y')} "
                f"({cuando(pago.CDTPagoFecha)})")
    st.caption(f"Bruto {_m(pago.CDTPagoMontoBruto, mon)} − retención {_m(pago.CDTPagoRetencion, mon)}. Se "
               f"registra como ingreso en '{svc.nombre_cuenta(cdt.cuenta)}'.")
    with st.container(key=f"{k}_par2_neto"):
        neto = input_monto(st, "Neto", cdt.cuenta, f"{k}_neto_{pago.CDTPagoId}",
                           value=num(pago.CDTPagoMontoNeto),
                           help="Interés neto recibido. Ajústalo si el banco pagó un valor distinto al proyectado.")
        fecha = st.date_input("Fecha de pago", value=min(pago.CDTPagoFecha, reloj.hoy()), format="DD/MM/YYYY",
                              key=f"{k}_fecha")
    sub_id = _selector_subcategoria(subcategorias, f"{k}_sub")
    if st.button("Confirmar cobro", type="primary", key=f"{k}_ok"):
        ejecutar(svc.cobrar_pago_cdt, familia_id(), cdt.CDTId, pago.CDTPagoId, fecha, neto, sub_id,
                 usuario_id(), ok=f"Intereses de {svc.nombre_cdt(cdt)} cobrados ({_m(neto, mon)}).")


def form_liquidar(cdt, subcategorias: list) -> None:
    mon = cdt.moneda
    k = f"cdt_liq_{cdt.CDTId}"
    vencido = reloj.hoy() >= cdt.CDTFechaVencimiento
    pendientes = [p for p in svc.pagos_cdt_ordenados(cdt) if p.CDTPagoEstado == "P"]
    ultimo = pendientes[-1] if pendientes else None
    intereses = sum(num(p.CDTPagoMontoNeto) for p in pendientes)
    st.markdown(f"Recibes **{_m(num(cdt.CDTMontoInvertido) + intereses, mon)}** en "
                f"'{escape(svc.nombre_cuenta(cdt.cuenta))}'")
    st.caption(f"Capital {_m(cdt.CDTMontoInvertido, mon)} (vuelve a la cuenta, no es ingreso) + intereses netos "
               f"{_m(intereses, mon)} (se registran como ingreso).")
    neto = None
    with st.container(key=f"{k}_par2_neto"):
        if ultimo is not None:
            neto = input_monto(st, "Neto", cdt.cuenta, f"{k}_neto", value=num(ultimo.CDTPagoMontoNeto),
                               help="Interés neto del último pago. Ajústalo al valor que realmente abonó el banco.")
        fecha = st.date_input("Fecha", value=max(cdt.CDTFechaVencimiento, reloj.hoy()),
                              min_value=cdt.CDTFechaVencimiento, format="DD/MM/YYYY", key=f"{k}_fecha")
    sub_id = _selector_subcategoria(subcategorias, f"{k}_sub")
    if st.button("Confirmar liquidación", type="primary", key=f"{k}_ok"):
        ejecutar(svc.liquidar_cdt, familia_id(), cdt.CDTId, fecha, neto, sub_id, usuario_id(),
                 ok=f"CDT {svc.nombre_cdt(cdt)} liquidado: el capital y los intereses llegaron a "
                    f"'{svc.nombre_cuenta(cdt.cuenta)}'.")


def form_cancelar(cdt, subcategorias: list) -> None:
    mon = cdt.moneda
    k = f"cdt_can_{cdt.CDTId}"
    st.caption(f"El capital ({_m(cdt.CDTMontoInvertido, mon)}) vuelve a '{svc.nombre_cuenta(cdt.cuenta)}' y "
               "se eliminan los pagos de intereses pendientes. Indica los intereses netos que te reconoció el banco "
               "(0 si los pierdes por la cancelación).")
    with st.container(key=f"{k}_par2_int"):
        intereses = input_monto(st, "Intereses", cdt.cuenta, f"{k}_int")
        fecha = st.date_input("Fecha", value=reloj.hoy(), min_value=cdt.CDTFechaApertura,
                              format="DD/MM/YYYY", key=f"{k}_fecha")
    sub_id = _selector_subcategoria(subcategorias, f"{k}_sub") if intereses > 0 else None
    if st.button(":material/cancel: Confirmar cancelación", type="primary", key=f"{k}_ok"):
        ejecutar(svc.cancelar_cdt, familia_id(), cdt.CDTId, fecha, intereses, sub_id, usuario_id(),
                 ok=f"CDT {svc.nombre_cdt(cdt)} cancelado; el capital regresó a '{svc.nombre_cuenta(cdt.cuenta)}'.")


def form_editar(cdt) -> None:
    with st.form(f"cdt_edit_{cdt.CDTId}", border=False):
        with st.container(key=f"cdt_edit_par2_{cdt.CDTId}"):
            entidad = st.text_input("Entidad", value=cdt.CDTEntidad, max_chars=100)
            numero = st.text_input("Número del CDT", value=cdt.CDTNumero or "", max_chars=50)
        if st.form_submit_button("Guardar", type="primary"):
            ejecutar(svc.actualizar_datos_cdt, familia_id(), cdt.CDTId, entidad, numero, ok="CDT actualizado.")
    if not any(p.CDTPagoEstado == "C" for p in cdt.pagos):
        st.divider()
        st.caption("¿Lo registraste por error? Elimínalo (no se puede deshacer).")
        devolver = st.checkbox("Devolver el capital a la cuenta (si se descontó al crearlo)", value=True,
                               key=f"cdt_del_dev_{cdt.CDTId}")
        if st.button(":material/delete: Eliminar CDT", key=f"cdt_del_{cdt.CDTId}"):
            ejecutar(svc.eliminar_cdt, familia_id(), cdt.CDTId, devolver, ok="CDT eliminado.")


@st.fragment
def acciones_cdt(cdt_id: int, nombre: str, cobro: int | None, vence: date) -> None:
    """Botones del CDT. Es un fragmento: su ventana se abre sin recargar la página. `cobro` = número del próximo pago
    de intereses, o None si no hay uno antes de la liquidación."""
    accion = None
    c = st.columns(3)
    if cobro is not None and c[0].button(f":material/payments: Cobrar intereses #{cobro}", width="stretch",
                                         key=f"cdt_btn_cobrar_{cdt_id}"):
        accion = "cobrar"
    vencido = reloj.hoy() >= vence
    if c[1].button(":material/flag: Liquidar al vencimiento", width="stretch", key=f"cdt_btn_liquidar_{cdt_id}",
                   disabled=not vencido, help=None if vencido else f"Disponible desde el {vence.strftime('%d/%m/%Y')}."):
        accion = "liquidar"
    if c[2].button(":material/cancel: Cancelar anticipadamente", width="stretch", key=f"cdt_btn_cancelar_{cdt_id}"):
        accion = "cancelar"
    if accion:
        ventana_accion(accion, cdt_id, nombre)


def tarjeta_cdt(cdt) -> None:
    k = cdt.CDTId
    mon = cdt.moneda
    with st.container(border=True):
        periodicidad = svc.PERIODICIDADES_CDT.get(cdt.CDTPeriodicidadPago, ("—",))[0]
        detalle = " · ".join(x for x in (
            f"N.º {cdt.CDTNumero}" if cdt.CDTNumero else None, f"{_pct(cdt.CDTTasaEA)} E.A.",
            f"{cdt.CDTPlazoDias} días", f"Intereses: {periodicidad.lower()}",
            f"Cuenta: {svc.nombre_cuenta(cdt.cuenta)}" if cdt.cuenta else None) if x)
        # Con key: el botón Editar toma el ancho de su texto y el título el resto (ver styles.py).
        with st.container(key=f"cdt_cab_{cdt.CDTId}"):
            cab = st.columns([6, 1], vertical_alignment="center")
        cab[0].markdown(f"#### :material/savings: CDT {escape(cdt.CDTEntidad)}")
        with cab[1]:
            boton_ventana(":material/edit: Editar", ventana_accion, "editar", k, svc.nombre_cdt(cdt),
                          key=f"cdt_btn_editar_{k}", help="Editar entidad y número / eliminar")
        st.caption(detalle)
        total_neto = sum(num(p.CDTPagoMontoNeto) for p in cdt.pagos)
        cobrado = sum(num(p.CDTPagoMontoNeto) for p in cdt.pagos if p.CDTPagoEstado == "C")
        c = st.columns(3)
        c[0].metric("Capital invertido", svc.fmt_monto(cdt.CDTMontoInvertido, mon))
        c[1].metric("Intereses netos", svc.fmt_monto(total_neto, mon),
                    delta=f"{_m(cobrado, mon)} cobrados" if cobrado else None, delta_color="off",
                    help=f"Retención aplicada: {_pct(cdt.CDTRetencionPct or 0)}.")
        c[2].metric("Vencimiento", cdt.CDTFechaVencimiento.strftime("%d/%m/%Y"),
                    delta=cuando(cdt.CDTFechaVencimiento), delta_color="off" if reloj.hoy() < cdt.CDTFechaVencimiento
                    else "inverse")
        transcurrido = (reloj.hoy() - cdt.CDTFechaApertura).days
        avance = min(max(transcurrido / cdt.CDTPlazoDias, 0.0), 1.0) if cdt.CDTPlazoDias else 1.0
        st.progress(avance, text=f"Plazo transcurrido: {porcentaje(100 * avance, 0)} (abierto el "
                                 f"{cdt.CDTFechaApertura.strftime('%d/%m/%Y')})")
        if reloj.hoy() >= cdt.CDTFechaVencimiento:
            st.warning(":material/alarm: El CDT ya venció." if en_lectura() else
                       ":material/alarm: El CDT ya venció: liquídalo para registrar el capital y los intereses en tu cuenta.")
        with st.expander(":material/table_rows: Calendario de intereses"):
            tabla_pagos(cdt)
        if en_lectura():
            return
        # Con key: los botones bajan de fila cuando no caben completos (ver styles.py).
        pago = svc.proximo_pago_cdt(cdt)
        cobro = (svc.pagos_cdt_ordenados(cdt).index(pago) + 1
                 if pago is not None and sum(p.CDTPagoEstado == "P" for p in cdt.pagos) > 1 else None)
        with st.container(key=f"cdt_acc_{cdt.CDTId}"), st.container(key=f"ht_frag_cdt_{k}"):
            acciones_cdt(k, svc.nombre_cdt(cdt), cobro, cdt.CDTFechaVencimiento)


def seccion_cerrados(cdts: list) -> None:
    cerrados = [c for c in cdts if c.CDTEstado != "A"]
    if not cerrados:
        return
    with st.expander(f":material/inventory_2: CDT liquidados y cancelados ({len(cerrados)})"):
        st.dataframe([{
            "Entidad": svc.nombre_cdt(c),
            "Estado": svc.ESTADOS_CDT.get(c.CDTEstado, c.CDTEstado),
            "Capital": _m(c.CDTMontoInvertido, c.moneda),
            "Tasa E.A.": _pct(c.CDTTasaEA),
            "Apertura": c.CDTFechaApertura.strftime("%d/%m/%Y"),
            "Vencimiento": c.CDTFechaVencimiento.strftime("%d/%m/%Y"),
            "Intereses netos cobrados": _m(sum(num(p.CDTPagoMontoNeto) for p in c.pagos if p.CDTPagoEstado == "C"),
                                           c.moneda),
        } for c in cerrados], hide_index=True, width="stretch")


# ---------------------------------------------------------------------------
# Ventanas corredizas (como en Mis Cuentas): abrir un CDT y las acciones de cada CDT. Leen con `sesion_ventana()` porque
# se vuelven a ejecutar solas; al guardar, la página se recarga y la ventana se cierra.
# styles.py les pone fondo blanco (st-key-cdt_drawer_*).
# ---------------------------------------------------------------------------
def _cuentas_cdt(db) -> list:
    """Cuentas de ahorro (no bolsillos) que ve quien usa la app: de ellas sale el capital del CDT."""
    return [c for c in svc.listar_cuentas(db, familia_id(), tipo="AHO", con_bolsillos=False)
            if c.CuentaPadreId is None and svc.saldo_visible(c)]


@st.dialog("Abrir CDT", width="medium", position="right", icon=":material/savings:")
def ventana_abrir() -> None:
    """Apertura desde esta vista: primero se elige la cuenta de la que sale el capital."""
    from views.finanzas import indice_principal

    with st.container(key="cdt_drawer_abrir"), sesion_ventana() as db:
        cuentas = _cuentas_cdt(db)
        if not cuentas:
            st.info("Para abrir un CDT primero crea una cuenta de ahorro en 'Mis Cuentas'.")
            return
        por_id = {c.CuentaId: c for c in cuentas}
        cuenta_id = st.selectbox("Cuenta del CDT", list(por_id), index=indice_principal(cuentas),
                                 format_func=lambda i: svc.etiqueta_cuenta(por_id[i]), key="cdt_abrir_cuenta",
                                 help="El capital sale de esta cuenta y aquí llegan los intereses.")
        form_nuevo_cdt(db, por_id[cuenta_id])


# acción: (título, ícono)
ACCIONES = {
    "cobrar": ("Cobrar intereses", ":material/payments:"),
    "liquidar": ("Liquidar", ":material/flag:"),
    "cancelar": ("Cancelar anticipadamente", ":material/cancel:"),
    "editar": ("Editar CDT", ":material/edit:"),
}


def ventana_accion(accion: str, cdt_id: int, nombre: str) -> None:
    titulo, icono = ACCIONES[accion]
    st.dialog(f"{titulo} · {nombre}", width="medium", position="right",
              icon=icono)(_contenido_accion)(accion, cdt_id)


def _contenido_accion(accion: str, cdt_id: int) -> None:
    with st.container(key=f"cdt_drawer_{accion}"), sesion_ventana() as db:
        cdt = next((c for c in svc.listar_cdts(db, familia_id()) if c.CDTId == cdt_id and c.CDTEstado == "A"), None)
        if cdt is None:
            st.info("Este CDT ya no está activo. Cierra la ventana para actualizar la página.")
            return
        if accion == "editar":
            form_editar(cdt)
            return
        subcategorias = svc.listar_subcategorias(db, familia_id(), "Ingreso")
        if accion == "cobrar":
            form_cobrar(cdt, subcategorias)
        elif accion == "liquidar":
            form_liquidar(cdt, subcategorias)
        else:
            form_cancelar(cdt, subcategorias)


@st.fragment
def encabezado() -> None:
    """Título a la izquierda y "Abrir CDT" a la derecha, que abre su ventana corrediza."""
    with st.container(key="cdt_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("CDT", "Certificados de depósito a término: intereses, vencimientos y liquidación")
    if en_lectura():
        return
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        abrir = st.button(":material/savings: Abrir CDT", type="primary", key="cdt_btn_abrir",
                          help="El capital sale de una de tus cuentas de ahorro")
    if abrir:
        ventana_abrir()


def render(db) -> None:
    with st.container(key="ht_frag_encabezado_cdt"):
        encabezado()
    mostrar_flash()
    cdts = svc.listar_cdts(db, familia_id(), incluir_cerrados=True)
    activos = [c for c in cdts if c.CDTEstado == "A"]
    if any(not svc.saldo_visible(c) for c in svc.listar_cuentas(db, familia_id(), tipo="AHO", con_bolsillos=False)):
        st.caption(":material/lock: No se muestran los CDT de las cuentas privadas de otra persona.")
    seccion_metricas(activos)
    for cdt in activos:
        tarjeta_cdt(cdt)
    if not activos:
        with st.container(border=True):
            st.info("No hay CDT activos." if en_lectura() else
                    "No tienes CDT activos. Para abrir uno, usa «Abrir CDT», arriba.")
    seccion_cerrados(cdts)
