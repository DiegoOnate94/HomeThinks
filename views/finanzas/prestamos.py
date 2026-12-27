"""Vista: Préstamos entre personas, en dos pestañas.

- Me deben (O): dinero que le presté a otra persona.
- Debo (R): dinero que otra persona me prestó.
Los créditos con bancos (tabla de amortización) van en la vista Créditos.
"""
from datetime import date
from html import escape

import streamlit as st

import reloj
import services as svc
import styles
from database import SessionLocal
from views.common import (boton_ventana, ejecutar, familia_id, flash, mostrar_flash, num, plural, porcentaje,
                          usuario_id)
from views.finanzas import formato_campo, input_monto
from views.sesion import sesion_ventana

SIN_CUENTA = 0
SOLO_VALOR, CON_TASA = "valor", "tasa"
ACUERDOS = {SOLO_VALOR: ":material/payments: Solo el valor", CON_TASA: ":material/trending_up: Con tasa de interés"}

# Textos de la vista según el tipo de préstamo.
TEXTOS = {
    svc.PRESTAMO_OTORGADO: {
        "icono": ":material/call_made:",
        "pendiente": "Me deben",
        "pendiente_uno": "Me debe",
        "pagado": "Recuperado",
        "pagado_uno": "Me ha devuelto",
        "nuevo": ":material/add: Prestar dinero",
        "persona": "¿A quién le prestas?",
        "persona_ej": "Ej: Juan Pérez",
        "historial": "Ya le has prestado a",
        "cuenta_nuevo": "¿De dónde sale el dinero?",
        "cuenta_nuevo_ayuda": "El monto se descuenta del saldo de la cuenta (no cuenta como gasto: es dinero que "
                              "te deben).",
        "no_mover": "Es un préstamo anterior: no descontar el dinero de la cuenta",
        "parcial": "Ya me ha devuelto una parte",
        "saldo_parcial": "Saldo que aún me debe",
        "cuenta_pago": "¿Dónde recibiste el dinero?",
        "cuenta_pago_ayuda": "El capital vuelve al saldo de la cuenta (no es ingreso).",
        "interes_tipo": "Ingreso",
        "interes_nota": "Los intereses se registran como ingreso en la cuenta.",
        "sub_interes": "Subcategoría del ingreso por intereses",
        "mov_cuenta": "salió de",
        "vacio": "Nadie te debe dinero en este momento.",
        "cerrados": "Préstamos cobrados o condonados",
        "condonar": "Perdonas los {saldo} pendientes. Puedes reactivarlo luego.",
        "pago_ok": "Pago de {persona} registrado ({monto}).",
    },
    svc.PRESTAMO_RECIBIDO: {
        "icono": ":material/call_received:",
        "pendiente": "Debo",
        "pendiente_uno": "Le debo",
        "pagado": "Pagado",
        "pagado_uno": "Le he pagado",
        "nuevo": ":material/add: Registrar dinero que me prestaron",
        "persona": "¿Quién te prestó?",
        "persona_ej": "Ej: Mamá, Carlos",
        "historial": "Ya te han prestado",
        "cuenta_nuevo": "¿A dónde llegó el dinero?",
        "cuenta_nuevo_ayuda": "El monto se suma al saldo de la cuenta (no cuenta como ingreso: es dinero que "
                              "debes).",
        "no_mover": "Es un préstamo anterior: no sumar el dinero a la cuenta",
        "parcial": "Ya he pagado una parte",
        "saldo_parcial": "Saldo que aún debo",
        "cuenta_pago": "¿De dónde sale el pago?",
        "cuenta_pago_ayuda": "El capital se descuenta del saldo de la cuenta (no es gasto).",
        "interes_tipo": "Gasto",
        "interes_nota": "Los intereses se registran como gasto en la cuenta (en pesos, cuentan en el presupuesto).",
        "sub_interes": "Subcategoría del gasto por intereses",
        "mov_cuenta": "llegó a",
        "vacio": "No le debes dinero a nadie.",
        "cerrados": "Préstamos pagados o condonados",
        "condonar": "Te perdonaron los {saldo} pendientes. Puedes reactivarlo luego.",
        "pago_ok": "Pago a {persona} registrado ({monto}).",
    },
}


def _m(valor, moneda) -> str:
    """Monto en la moneda del préstamo: '$ 1.000.000' (COP) o 'US$ 250,00 USD'."""
    texto = svc.fmt_monto(valor, moneda)
    if moneda is None or moneda.MonedaId == svc.DEFAULT_MONEDA_ID:
        return texto
    return f"{texto}\u00a0{moneda.MonedaCodigo}"


def _mayuscula(texto: str) -> str:
    """Primera letra en mayúscula sin tocar el resto (los nombres propios se conservan)."""
    return texto[:1].upper() + texto[1:]


def _cuando(fecha: date) -> str:
    dias = (fecha - reloj.hoy()).days
    return f"hace {-dias} días" if dias < 0 else ("hoy" if dias == 0 else f"en {dias} días")


def _input_valor(contenedor, etiqueta: str, cuenta, key: str, moneda=None, **kwargs) -> float:
    """Campo de dinero en la moneda de la cuenta; sin cuenta, en `moneda` (la del préstamo; None = COP)."""
    if cuenta is not None:
        return input_monto(contenedor, etiqueta, cuenta, key, **kwargs)
    base = moneda is None or moneda.MonedaId == svc.DEFAULT_MONEDA_ID
    return contenedor.number_input(etiqueta if base else f"{etiqueta} ({moneda.MonedaCodigo})", min_value=0.0,
                                   **formato_campo(base), key=key, **kwargs)


def _selector_cuenta(cuentas: list, key: str, etiqueta: str, *, ayuda: str, moneda_id: int | None = None,
                     preferida: int | None = None):
    """Propone la cuenta principal; si no está entre las de `moneda_id`, `preferida` (la cuenta del préstamo)."""
    por_id = {c.CuentaId: c for c in cuentas if moneda_id is None or c.MonedaId == moneda_id}
    ids = [SIN_CUENTA, *por_id]
    principal = next((ids.index(i) for i, c in por_id.items() if c.CuentaEsPrincipal),
                     ids.index(preferida) if preferida in por_id else 0)
    elegido = st.selectbox(etiqueta, ids, index=principal, key=key, help=ayuda,
                           format_func=lambda i: "Efectivo / fuera de mis cuentas" if i == SIN_CUENTA
                           else svc.etiqueta_cuenta(por_id[i]))
    return None if elegido == SIN_CUENTA else por_id[elegido]


def _selector_subcategoria(subcategorias: list, key: str, etiqueta: str):
    por_id = {s.SubCategoriaId: s for s in subcategorias}
    return st.selectbox(etiqueta, [None, *por_id], key=key, placeholder="Sin subcategoría",
                        format_func=lambda i: "Sin subcategoría" if i is None
                        else f"{por_id[i].categoria.CategoriaNombre} › {por_id[i].SubCategoriaNombre}")


def _resumen_cuotas(saldo, tasa, cuota) -> str:
    """'faltan 10 cuotas' según el saldo, la tasa y la cuota ('' si no se puede calcular)."""
    n = svc.cuotas_restantes_prestamo(saldo, tasa, cuota)
    return "" if not n else f"{'falta' if n == 1 else 'faltan'} {plural(n, 'cuota')}"


# ---------------------------------------------------------------------------
# Métricas
# ---------------------------------------------------------------------------
def seccion_metricas(tipo: str, prestamos: list, t: dict) -> None:
    resumenes = svc.resumen_prestamos(prestamos)
    with st.container(border=True):
        # Con key: identifica la tarjeta para compactarla en el teléfono (ver styles.py).
        if not resumenes:
            with st.container(key=f"prs_resumen_{tipo}_0"):
                c = st.columns(3)
            c[0].metric(t["pendiente"], _m(0, None))
            c[1].metric(t["pagado"], _m(0, None))
            c[2].metric("Próximo pago acordado", "—")
            return
        for i, r in enumerate(resumenes):
            if len(resumenes) > 1:
                st.caption(f":material/currency_exchange: {r.moneda.MonedaCodigo if r.moneda else 'COP'}")
            with st.container(key=f"prs_resumen_{tipo}_{i}"):
                c = st.columns(3)
            c[0].metric(t["pendiente"], svc.fmt_monto(r.por_cobrar, r.moneda),
                        delta=f"{plural(r.activos, 'préstamo activo', 'préstamos activos')}" + (f" · {plural(r.vencidos, 'vencido')}" if r.vencidos
                                                                      else ""),
                        delta_color="inverse" if r.vencidos else "off",
                        help="Saldo pendiente de los préstamos activos.")
            c[1].metric(t["pagado"], svc.fmt_monto(r.recuperado, r.moneda),
                        delta=f"+ {_m(r.intereses, r.moneda)} en intereses" if r.intereses > 0 else None,
                        delta_color="off", help="Capital ya pagado de los préstamos activos.")
            if r.proximo_vence:
                vencido = r.proximo_vence < reloj.hoy()
                c[2].metric("Próximo pago acordado", r.proximo_vence.strftime("%d/%m/%Y"),
                            delta=f"{r.proximo_deudor} · {_cuando(r.proximo_vence)}",
                            delta_color="inverse" if vencido else "off")
            else:
                c[2].metric("Próximo pago acordado", "—")


# ---------------------------------------------------------------------------
# Nuevo préstamo
# ---------------------------------------------------------------------------
def form_nuevo_prestamo(tipo: str, cuentas: list, personas: list[str]) -> None:
    t = TEXTOS[tipo]
    nonce = f"pre_form_nonce_{tipo}"
    n = st.session_state.get(nonce, 0)
    k = f"pre_new_{tipo}_{n}"
    c = st.columns(2)
    persona = c[0].text_input(t["persona"], placeholder=t["persona_ej"], max_chars=150, key=f"{k}_persona")
    if personas:
        c[0].caption(f"{t['historial']}: " + ", ".join(personas[:8]) + ("…" if len(personas) > 8 else ""))
    with c[1]:
        cuenta = _selector_cuenta(cuentas, f"{k}_cta", t["cuenta_nuevo"], ayuda=t["cuenta_nuevo_ayuda"])
    # Con key: el texto de "Con fecha de pago" pasa a dos líneas en columnas angostas (ver styles.py).
    with st.container(key=f"pre_fila_{tipo}"):
        c = st.columns(3)
    monto = _input_valor(c[0], "Monto", cuenta, f"{k}_monto_{cuenta.MonedaId if cuenta else 0}")
    fecha = c[1].date_input("Fecha", value=reloj.hoy(), format="DD/MM/YYYY", key=f"{k}_fecha")
    con_fecha = c[2].toggle("Con fecha de pago", key=f"{k}_confecha")
    vence = None
    if con_fecha:
        vence = c[2].date_input("Fecha de pago acordada", value=fecha, min_value=fecha, format="DD/MM/YYYY",
                                key=f"{k}_vence", label_visibility="collapsed")
    acuerdo = st.segmented_control(
        "Acuerdo", list(ACUERDOS), default=SOLO_VALOR, key=f"{k}_acuerdo", format_func=ACUERDOS.get,
        help="Solo el valor: no se acordó una tasa; registras cuánto se prestó y los pagos como un solo valor. "
             "Con tasa: indicas el % mensual y separas capital e intereses en cada pago.") or SOLO_VALOR
    # "_par2_" en la key: dos campos por línea en el teléfono. Sin tasa va el texto explicativo: uno por línea.
    with st.container(key=f"{k}_par2_tasa" if acuerdo == CON_TASA else f"{k}_sin_tasa"):
        c = st.columns(2)
    tasa = 0.0
    if acuerdo == CON_TASA:
        tasa = c[0].number_input("Interés (% mes)", min_value=0.0, max_value=100.0, step=0.5,
                                 format="%.2f", key=f"{k}_tasa",
                                 help="Interés mensual acordado. Es informativo: los intereses se registran cuando se pagan.")
    else:
        c[0].caption(":material/payments: Sin tasa de interés. Si al pagar se devuelve más del saldo, la diferencia "
                     "queda como intereses.")
    descripcion = c[1].text_input("Nota (opcional)", placeholder="Ej: Para el arreglo del carro",
                                  max_chars=250, key=f"{k}_desc")
    cuota = proxima = None
    if st.toggle("Se paga una cuota fija cada mes", key=f"{k}_concuota",
                 help="El mismo valor todos los meses. Si hay tasa de interés, la cuota ya la incluye."):
        with st.container(key=f"{k}_par2_cuota"):
            c = st.columns(2)
        cuota = _input_valor(c[0], "Cuota", cuenta,
                             f"{k}_cuota_{cuenta.MonedaId if cuenta else 0}")
        proxima = c[1].date_input("Próxima cuota", value=svc.siguiente_mes(fecha), min_value=fecha,
                                  format="DD/MM/YYYY", key=f"{k}_proxima_{fecha}",
                                  help="Las siguientes vencen el mismo día de cada mes.")
    existente = False
    saldo = monto
    if cuenta is not None:
        existente = st.toggle(t["no_mover"], key=f"{k}_existente")
    else:
        st.caption(":material/payments: Sin cuenta: se registra la deuda pero no se toca ningún saldo.")
    if existente or cuenta is None:
        if st.toggle(t["parcial"], key=f"{k}_parcial"):
            saldo = _input_valor(st, t["saldo_parcial"], cuenta, f"{k}_saldo_{monto:.2f}",
                                 value=float(monto), max_value=float(monto))
    mon = cuenta.moneda if cuenta else None
    if monto > 0 and tasa > 0:
        st.caption(f":material/info: Interés mensual estimado: **{_m(num(saldo) * tasa / 100, mon)}** sobre el saldo de "
                   f"{_m(saldo, mon)}.")
    if cuota and monto > 0 and (faltan := _resumen_cuotas(saldo, tasa, cuota)):
        st.caption(f":material/event_repeat: Con {_m(cuota, mon)} al mes, {faltan} para pagar todo.")
    if st.button("Registrar préstamo", type="primary",
                 disabled=monto <= 0 or not persona.strip() or cuota == 0,
                 key=f"{k}_crear"):
        with SessionLocal() as db:
            try:
                p = svc.crear_prestamo(db, familia_id(), persona, monto, fecha,
                                       cuenta.CuentaId if cuenta else None,
                                       descontar_de_cuenta=cuenta is not None and not existente,
                                       saldo_actual=saldo, tasa_mensual=tasa or None, fecha_vence=vence,
                                       descripcion=descripcion, usuario_id=usuario_id(), tipo=tipo,
                                       cuota_fija=cuota, proxima_cuota=proxima)
            except svc.ServiceError as e:
                st.error(str(e))
                return
            texto = _mayuscula(svc.describir_prestamo(p))
        st.session_state[nonce] = n + 1
        flash(f"{texto} registrado.")
        st.rerun()


# ---------------------------------------------------------------------------
# Tarjeta por préstamo
# ---------------------------------------------------------------------------
def tabla_abonos(prestamo) -> None:
    abonos = svc.abonos_prestamo(prestamo)
    mon = prestamo.moneda
    if not abonos:
        st.caption("Aún no hay pagos registrados.")
        return
    st.dataframe([{
        "Fecha": a.PrestamoAbonoFecha,
        "Capital": _m(a.PrestamoAbonoCapital, mon),
        "Intereses": _m(a.PrestamoAbonoInteres, mon) if num(a.PrestamoAbonoInteres) > 0 else "",
        "Cuenta": svc.nombre_cuenta(a.cuenta) if a.cuenta else "Efectivo / fuera de cuentas",
        "Nota": a.PrestamoAbonoDescripcion or "",
    } for a in abonos], hide_index=True, width="stretch", height=min(38 + 35 * len(abonos), 280),
        column_config={"Fecha": st.column_config.DateColumn(format="DD/MM/YYYY")})


def form_pago(prestamo, cuentas: list, subcategorias: list, t: dict) -> None:
    k = f"pre_abo_{prestamo.PrestamoId}"
    mon = prestamo.moneda
    saldo = num(prestamo.PrestamoSaldo)
    st.markdown(f"Saldo pendiente: **{_m(saldo, mon)}**")
    cuenta = _selector_cuenta(cuentas, f"{k}_cta", t["cuenta_pago"], ayuda=t["cuenta_pago_ayuda"],
                              moneda_id=prestamo.MonedaId, preferida=prestamo.CuentaId)
    # Con cuota fija, el pago viene lleno con lo que falta de la próxima cuota. La clave cambia con cada
    # pago y con la cuota para volver a proponer el valor correcto.
    proxima = svc.proxima_cuota_prestamo(prestamo)
    sufijo = f"{cuenta.CuentaId if cuenta else 0}_{len(prestamo.abonos)}_{num(prestamo.PrestamoCuotaValor):.2f}"
    # El valor propuesto va en value= y no en session_state: así se ve aunque el panel se abra por primera vez
    # después de otra interacción. "Saldar todo" cambia la clave para proponer el saldo completo.
    clave_saldar = f"{k}_saldar_{sufijo}"
    saldar = st.session_state.get(clave_saldar, 0)
    sufijo_capital = f"{sufijo}_{saldar}"
    sugerido = num(proxima.monto) if proxima else 0.0
    if proxima:
        st.caption(f":material/event_repeat: Próxima cuota: {_m(proxima.monto, mon)} el "
                   f"{proxima.fecha.strftime('%d/%m/%Y')}.")
    detallar = True
    if svc.prestamo_sin_tasa(prestamo):
        detallar = st.toggle("Separar capital e intereses", key=f"{k}_detallar",
                             help="Préstamo sin tasa: por defecto registras solo el valor pagado.")
    if detallar:
        with st.container(key=f"{k}_par2_capital"):
            c = st.columns(2)
        interes_mes = num(svc.interes_mensual_prestamo(prestamo))
        if proxima:
            interes_mes = min(interes_mes, sugerido)
        propuesto = saldo if saldar else (min(sugerido - interes_mes, saldo) if proxima else 0.0)
        capital = _input_valor(c[0], "Capital", cuenta, f"{k}_cap_{sufijo_capital}", mon, value=propuesto,
                               max_value=saldo)
        interes = _input_valor(c[1], "Intereses", cuenta, f"{k}_int_{sufijo}", mon, value=interes_mes)
    else:
        valor = _input_valor(st, "Valor del pago", cuenta, f"{k}_valor_{sufijo_capital}", mon,
                             value=saldo if saldar else sugerido)
        capital, interes = (num(x) for x in svc.repartir_pago_prestamo(prestamo, valor))
        if interes > 0:
            st.caption(f"Abona {_m(capital, mon)} al saldo y {_m(interes, mon)} quedan como intereses "
                       f"({t['interes_tipo'].lower()}).")
    sub_id = None
    if interes > 0 and cuenta is not None:
        sub_id = _selector_subcategoria(subcategorias, f"{k}_sub", t["sub_interes"])
        st.caption(t["interes_nota"])
    with st.container(key=f"{k}_par2_fecha"):
        fecha = st.date_input("Fecha del pago", value=reloj.hoy(), min_value=prestamo.PrestamoFecha,
                              format="DD/MM/YYYY", key=f"{k}_fecha")
        nota = st.text_input("Nota (opcional)", max_chars=250, key=f"{k}_nota")
    with st.container(key=f"{k}_par2_botones"):
        st.button("Saldar todo", key=f"{k}_todo", help="Pone el saldo completo como abono a capital.",
                  on_click=lambda: st.session_state.__setitem__(clave_saldar, saldar + 1))
        confirmar = st.button("Confirmar pago", type="primary", disabled=capital + interes <= 0, key=f"{k}_ok")
    if confirmar:
        completo = capital >= saldo
        ejecutar(svc.registrar_abono_prestamo, familia_id(), prestamo.PrestamoId, capital, interes,
                 cuenta.CuentaId if cuenta else None, fecha, subcategoria_id=sub_id, descripcion=nota,
                 usuario_id=usuario_id(),
                 ok=t["pago_ok"].format(persona=prestamo.PrestamoContraparte, monto=_m(capital + interes, mon))
                    + (" Préstamo saldado." if completo else ""))


def form_editar(prestamo) -> None:
    """Sin st.form: los campos de fecha y de cuota solo aparecen al activar su opción."""
    k = f"pre_edit_{prestamo.PrestamoId}"
    persona = st.text_input("Persona", value=prestamo.PrestamoContraparte, max_chars=150, key=f"{k}_persona")
    with st.container(key=f"{k}_par2_nota"):
        descripcion = st.text_input("Nota", value=prestamo.PrestamoDescripcion or "", max_chars=250,
                                    key=f"{k}_desc")
        tasa = st.number_input("Interés (% mes)", min_value=0.0, max_value=100.0, step=0.5,
                               format="%.2f", value=num(prestamo.PrestamoTasa), key=f"{k}_tasa",
                               help="Interés mensual acordado. Déjalo en 0 para un préstamo de solo el valor (sin tasa).")
    vence = cuota = proxima = None
    if st.toggle("Con fecha de pago", value=prestamo.PrestamoFechaVence is not None, key=f"{k}_confecha"):
        vence = st.date_input("Fecha de pago acordada", min_value=prestamo.PrestamoFecha, format="DD/MM/YYYY",
                              value=prestamo.PrestamoFechaVence or max(reloj.hoy(), prestamo.PrestamoFecha),
                              key=f"{k}_vence")
    if st.toggle("Se paga una cuota fija cada mes", value=bool(prestamo.PrestamoCuotaValor), key=f"{k}_concuota",
                 help="El mismo valor todos los meses. Si hay tasa de interés, la cuota ya la incluye."):
        actual = svc.proxima_cuota_prestamo(prestamo)
        sugerida = actual.fecha if actual else svc.siguiente_mes(prestamo.PrestamoFecha)
        with st.container(key=f"{k}_par2_cuota"):
            cuota = _input_valor(st, "Cuota", prestamo.cuenta, f"{k}_cuota",
                                 value=num(prestamo.PrestamoCuotaValor))
            proxima = st.date_input("Próxima cuota", value=sugerida, min_value=prestamo.PrestamoFecha,
                                    format="DD/MM/YYYY", key=f"{k}_proxima_{sugerida}",
                                    help="Las siguientes vencen el mismo día de cada mes.")
        if cuota and (faltan := _resumen_cuotas(prestamo.PrestamoSaldo, tasa, cuota)):
            st.caption(f":material/event_repeat: Con {_m(cuota, prestamo.moneda)} al mes, {faltan} para pagar todo.")
    if st.button("Guardar", type="primary", disabled=not persona.strip() or cuota == 0, key=f"{k}_ok"):
        ejecutar(svc.actualizar_datos_prestamo, familia_id(), prestamo.PrestamoId, persona,
                 descripcion=descripcion, fecha_vence=vence, tasa_mensual=tasa or None,
                 cuota_fija=cuota, proxima_cuota=proxima, ok="Préstamo actualizado.")


def form_mas(prestamo, t: dict) -> None:
    """Acciones de corrección: eliminar un pago, condonar o eliminar el préstamo."""
    k = f"pre_mas_{prestamo.PrestamoId}"
    mon = prestamo.moneda
    texto = _mayuscula(svc.describir_prestamo(prestamo))
    abonos = svc.abonos_prestamo(prestamo)
    if abonos:
        st.markdown("**Eliminar un pago registrado por error**")
        por_id = {a.PrestamoAbonoId: a for a in abonos}
        abono_id = st.selectbox(
            "Pago", list(por_id), key=f"{k}_abono", label_visibility="collapsed",
            format_func=lambda i: f"{por_id[i].PrestamoAbonoFecha.strftime('%d/%m/%Y')} · capital "
                                  f"{_m(por_id[i].PrestamoAbonoCapital, mon)} · intereses "
                                  f"{_m(por_id[i].PrestamoAbonoInteres, mon)}")
        st.caption("El capital vuelve a la deuda, la cuenta se revierte y el movimiento de intereses se "
                   "elimina.")
        if st.button(":material/delete: Eliminar pago", key=f"{k}_del_abono"):
            ejecutar(svc.eliminar_abono_prestamo, familia_id(), prestamo.PrestamoId, abono_id,
                     ok="Pago eliminado.")
        st.divider()
    st.markdown("**Condonar el saldo**")
    st.caption(t["condonar"].format(saldo=_m(prestamo.PrestamoSaldo, mon)))
    if st.button(":material/block: Condonar préstamo", key=f"{k}_condonar"):
        ejecutar(svc.condonar_prestamo, familia_id(), prestamo.PrestamoId, ok=f"{texto} condonado.")
    if not abonos:
        st.divider()
        st.markdown("**Eliminar préstamo**")
        st.caption("Solo para registros por error."
                   + (" El saldo de la cuenta se revierte." if prestamo.PrestamoDescontoCuenta else ""))
        confirmar = st.checkbox("Confirmo que quiero eliminarlo", key=f"{k}_conf")
        if st.button(":material/delete: Eliminar préstamo", disabled=not confirmar, key=f"{k}_del"):
            ejecutar(svc.eliminar_prestamo, familia_id(), prestamo.PrestamoId,
                     ok=f"{texto} eliminado.")


def tarjeta_prestamo(prestamo, t: dict) -> None:
    """Dibuja el préstamo con sus botones («Editar», «Registrar pago», «Más opciones»), que abren su ventana."""
    ventana = (prestamo.PrestamoId, prestamo.PrestamoTipo, prestamo.PrestamoContraparte)
    k = prestamo.PrestamoId
    mon = prestamo.moneda
    with st.container(border=True):
        detalle = [f"Desde el {prestamo.PrestamoFecha.strftime('%d/%m/%Y')}"]
        if prestamo.cuenta is not None and prestamo.PrestamoDescontoCuenta:
            detalle.append(f"{t['mov_cuenta']} {svc.nombre_cuenta(prestamo.cuenta)}")
        if prestamo.PrestamoTasa:
            detalle.append(f"{porcentaje(prestamo.PrestamoTasa, 2)} mensual")
        else:
            detalle.append("solo el valor (sin tasa)")
        if prestamo.PrestamoCuotaValor:
            detalle.append(f"cuota fija de {_m(prestamo.PrestamoCuotaValor, mon)} al mes")
        if prestamo.PrestamoDescripcion:
            detalle.append(prestamo.PrestamoDescripcion)
        # Con key: el botón Editar toma el ancho de su texto y el título el resto (ver styles.py).
        with st.container(key=f"prs_cab_{prestamo.PrestamoId}"):
            cab = st.columns([6, 1], vertical_alignment="center")
        cab[0].markdown(f"#### {t['icono']} {escape(prestamo.PrestamoContraparte)}")
        with cab[1]:
            boton_ventana(":material/edit: Editar", ventana_accion, "editar", *ventana, key=f"prs_btn_editar_{k}",
                          help="Editar datos del préstamo")
        st.caption(" · ".join(detalle))
        intereses = svc.intereses_prestamo(prestamo)
        c = st.columns(3)
        c[0].metric(t["pendiente_uno"], svc.fmt_monto(prestamo.PrestamoSaldo, mon))
        c[1].metric(t["pagado_uno"], svc.fmt_monto(svc.recuperado_prestamo(prestamo), mon),
                    delta=f"+ {_m(intereses, mon)} intereses" if intereses > 0 else None, delta_color="off")
        cuota = svc.proxima_cuota_prestamo(prestamo)
        if cuota:
            atrasadas = svc.cuotas_atrasadas_prestamo(prestamo)
            c[2].metric("Próxima cuota", svc.fmt_monto(cuota.monto, mon),
                        delta=f"{cuota.fecha.strftime('%d/%m/%Y')} · "
                              + (plural(atrasadas, "cuota atrasada", "cuotas atrasadas") if atrasadas
                                 else _cuando(cuota.fecha)),
                        delta_color="inverse" if atrasadas else "off", delta_arrow="off")
        elif prestamo.PrestamoFechaVence:
            vencido = svc.prestamo_vencido(prestamo)
            c[2].metric("Fecha de pago acordada", prestamo.PrestamoFechaVence.strftime("%d/%m/%Y"),
                        delta=("Vencido " if vencido else "") + _cuando(prestamo.PrestamoFechaVence),
                        delta_color="inverse" if vencido else "off")
        else:
            c[2].metric("Fecha de pago acordada", "Sin fecha")
        monto = num(prestamo.PrestamoMonto)
        avance = min(max(num(svc.recuperado_prestamo(prestamo)) / monto, 0.0), 1.0) if monto > 0 else 0.0
        st.progress(avance, text=f"{t['pagado']} {porcentaje(100 * avance, 0)} de {_m(monto, mon)}")
        if cuota:
            notas = [_resumen_cuotas(prestamo.PrestamoSaldo, prestamo.PrestamoTasa, prestamo.PrestamoCuotaValor)]
            if prestamo.PrestamoFechaVence:
                notas.append(f"pago total acordado para el {prestamo.PrestamoFechaVence.strftime('%d/%m/%Y')}")
            if notas := [x for x in notas if x]:
                st.caption(f":material/event_repeat: {_mayuscula(' · '.join(notas))}")
        with st.expander(f":material/table_rows: Pagos ({len(prestamo.abonos)})"):
            tabla_abonos(prestamo)
        with st.container(key=f"prs_acc_par2_{prestamo.PrestamoId}"):
            c = st.columns(2)
        with c[0]:
            boton_ventana(":material/payments: Registrar pago", ventana_accion, "pago", *ventana, width="stretch",
                          key=f"prs_btn_pago_{k}")
        with c[1]:
            boton_ventana(":material/more_horiz: Más opciones", ventana_accion, "mas", *ventana, width="stretch",
                          key=f"prs_btn_mas_{k}", help="Eliminar un pago, condonar o eliminar el préstamo")


def seccion_cerrados(tipo: str, prestamos: list, t: dict) -> None:
    cerrados = [p for p in prestamos if p.PrestamoEstado != "A"]
    if not cerrados:
        return
    with st.expander(f":material/check_circle: {t['cerrados']} ({len(cerrados)})"):
        st.dataframe([{
            "Persona": p.PrestamoContraparte,
            "Fecha": p.PrestamoFecha,
            "Monto": _m(p.PrestamoMonto, p.moneda),
            "Intereses": _m(svc.intereses_prestamo(p), p.moneda),
            "Estado": "Pagado" if p.PrestamoEstado == "P" else f"Condonado ({_m(p.PrestamoSaldo, p.moneda)})",
            "Último pago": max((a.PrestamoAbonoFecha for a in p.abonos), default=None),
        } for p in cerrados], hide_index=True, width="stretch",
            column_config={"Fecha": st.column_config.DateColumn(format="DD/MM/YYYY"),
                           "Último pago": st.column_config.DateColumn(format="DD/MM/YYYY")})
        condonados = {p.PrestamoId: p for p in cerrados if p.PrestamoEstado == "C"}
        if condonados:
            c = st.columns([3, 1], vertical_alignment="bottom")
            pid = c[0].selectbox("Reactivar un préstamo condonado", list(condonados), key=f"pre_reactivar_{tipo}",
                                 format_func=lambda i: f"{condonados[i].PrestamoContraparte} · "
                                                       f"{_m(condonados[i].PrestamoSaldo, condonados[i].moneda)}")
            if c[1].button("Reactivar", key=f"pre_reactivar_ok_{tipo}", width="stretch"):
                ejecutar(svc.reactivar_prestamo, familia_id(), pid, ok="Préstamo reactivado.")


def panel_tipo(todos: list, tipo: str) -> None:
    """Dibuja la pestaña con los préstamos de ese tipo."""
    t = TEXTOS[tipo]
    prestamos = [p for p in todos if p.PrestamoTipo == tipo]
    activos = [p for p in prestamos if p.PrestamoEstado == "A"]
    seccion_metricas(tipo, prestamos, t)
    for prestamo in activos:
        tarjeta_prestamo(prestamo, t)
    if not prestamos:
        with st.container(border=True):
            boton = "Prestar dinero" if tipo == svc.PRESTAMO_OTORGADO else "Me prestaron"
            st.info(f"{t['vacio']} Para registrar uno, usa «{boton}», arriba.")
    elif not activos:
        st.info(t["vacio"])
    seccion_cerrados(tipo, prestamos, t)


# ---------------------------------------------------------------------------
# Ventanas corredizas (como en Mis Cuentas): nuevo préstamo de cada tipo y las acciones de cada préstamo. Leen con
# `sesion_ventana()` porque se vuelven a ejecutar solas; al guardar, la página se recarga y la ventana se
# cierra. styles.py les pone fondo blanco (st-key-prs_drawer_*).
# ---------------------------------------------------------------------------
def _cuentas(db) -> list:
    """Cuentas de ahorro que ve quien usa la app (las privadas de otra persona no se ofrecen)."""
    return [c for c in svc.listar_cuentas(db, familia_id(), tipo="AHO", con_bolsillos=False)
            if svc.saldo_visible(c)]


def ventana_nuevo(tipo: str) -> None:
    titulo = "Prestar dinero" if tipo == svc.PRESTAMO_OTORGADO else "Registrar dinero que me prestaron"
    st.dialog(titulo, width="medium", position="right", icon=":material/add:")(_contenido_nuevo)(tipo)


def _contenido_nuevo(tipo: str) -> None:
    with st.container(key=f"prs_drawer_nuevo_{tipo}"), sesion_ventana() as db:
        form_nuevo_prestamo(tipo, _cuentas(db), svc.listar_contrapartes(db, familia_id(), tipo))


# acción: (título, ícono)
ACCIONES = {
    "pago": ("Registrar pago", ":material/payments:"),
    "editar": ("Editar préstamo", ":material/edit:"),
    "mas": ("Más opciones", ":material/more_horiz:"),
}


def ventana_accion(accion: str, prestamo_id: int, tipo: str, contraparte: str) -> None:
    titulo, icono = ACCIONES[accion]
    st.dialog(f"{titulo} · {contraparte}", width="medium", position="right",
              icon=icono)(_contenido_accion)(accion, prestamo_id, tipo)


def _contenido_accion(accion: str, prestamo_id: int, tipo: str) -> None:
    t = TEXTOS[tipo]
    with st.container(key=f"prs_drawer_{accion}"), sesion_ventana() as db:
        prestamo = next((p for p in svc.listar_prestamos(db, familia_id(), tipo=tipo)
                         if p.PrestamoId == prestamo_id and p.PrestamoEstado == "A"), None)
        if prestamo is None:
            st.info("Este préstamo ya no está activo. Cierra la ventana para actualizar la página.")
            return
        if accion == "pago":
            form_pago(prestamo, _cuentas(db), svc.listar_subcategorias(db, familia_id(), t["interes_tipo"]), t)
        elif accion == "editar":
            form_editar(prestamo)
        else:
            form_mas(prestamo, t)


@st.fragment
def encabezado() -> None:
    """Título a la izquierda y, a la derecha, un botón para registrar cada tipo de préstamo."""
    with st.container(key="prs_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Préstamos", "Dinero que prestaste o que te prestaron otras personas")
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        prestar = st.button(":material/call_made: Prestar dinero", type="primary", key="prs_btn_prestar",
                            help="Dinero que le prestas a otra persona (va en «Me deben»)")
        recibir = st.button(":material/call_received: Me prestaron", key="prs_btn_recibir",
                            help="Dinero que otra persona te prestó (va en «Debo»)")
    if prestar:
        ventana_nuevo(svc.PRESTAMO_OTORGADO)
    elif recibir:
        ventana_nuevo(svc.PRESTAMO_RECIBIDO)


def render(db) -> None:
    with st.container(key="ht_frag_encabezado_prs"):
        encabezado()
    mostrar_flash()
    if any(not svc.saldo_visible(c) for c in svc.listar_cuentas(db, familia_id(), tipo="AHO", con_bolsillos=False)):
        st.caption(":material/lock: No se muestran los préstamos de las cuentas privadas de otra persona.")
    prestamos = svc.listar_prestamos(db, familia_id(), incluir_cerrados=True, tipo=None)
    tab_me_deben, tab_debo = st.tabs([":material/call_made: Me deben", ":material/call_received: Debo"])
    with tab_me_deben:
        panel_tipo(prestamos, svc.PRESTAMO_OTORGADO)
    with tab_debo:
        st.caption("Préstamos de familiares o amigos. Los créditos con bancos se manejan en 'Créditos'.")
        panel_tipo(prestamos, svc.PRESTAMO_RECIBIDO)
