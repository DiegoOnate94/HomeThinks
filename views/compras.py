"""Vista: Listas de Compras."""
from datetime import timedelta
from decimal import Decimal
from html import escape

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

import reloj
import services as svc
import styles  # Sistema de Diseño Paper Card (el CSS se inyecta desde app.py)
from database import SessionLocal
from views.common import (anotar_uso, plural, ejecutar, en_lectura, familia_id, flash, form_agregar_compra, moneda, moneda_unitaria,
                          mostrar_flash, nombre_frecuencia, num, pedir_recarga, porcentaje, recargar_si_pedido, seccion_segura,
                          selector_id, solo_lectura, usuario_id, firma_filas)
from views.finanzas import avisar_saldo, cuotas_y_tasa, editor_reparto, input_sale_de_cuenta, monto_cuenta, texto_disponible
from views.sesion import sesion_ventana

SIN_PASILLO = "Sin pasillo"


def etiqueta_lista(lista) -> str:
    return (f"{lista.ListaCompraNombre} · {svc.ESTADOS_LISTA.get(lista.ListaEstado, lista.ListaEstado)}"
            f" · {plural(len(lista.detalles), 'artículo')} · #{lista.ListaCompraId}")


def agrupar_por_pasillo(detalles, agrupar: bool = False) -> dict[str, list]:
    """Ítems en orden alfabético; con `agrupar`, separados por pasillo (también en orden alfabético).

    Sin agrupar devuelve un único grupo con clave "".
    """
    ordenados = sorted(detalles, key=lambda d: svc.clave_alfabetica(d.articulo.ArticuloNombre))
    if not agrupar:
        return {"": ordenados}
    grupos: dict[str, list] = {}
    for det in sorted(ordenados, key=lambda d: (d.articulo.ArticuloPasillo is None,
                                                svc.clave_alfabetica(d.articulo.ArticuloPasillo))):
        grupos.setdefault(det.articulo.ArticuloPasillo or SIN_PASILLO, []).append(det)
    return grupos


# "" = todo el día; luego los momentos en el orden en que ocurren.
MOMENTOS_DIA = ["", *sorted(svc.MOMENTOS, key=svc.ORDEN_MOMENTO.get)]


def nombre_momento_dia(codigo: str) -> str:
    return "Todo el día" if not codigo else svc.MOMENTOS[codigo]


def compartir_lista(lista, agrupar: bool) -> None:
    """Texto de la lista listo para copiar (icono de copiar arriba a la derecha) y pegar en WhatsApp o email.

    Por defecto separa los artículos por pasillo (como la vista de la lista); se puede cambiar solo para el texto.
    """
    with st.expander(":material/share: Copiar lista como texto (WhatsApp / email)"):
        c = st.columns(2)
        solo = c[0].checkbox("Solo lo que falta por comprar", key=f"lc_txt_pend_{lista.ListaCompraId}",
                             value=lista.ListaEstado == "P")
        agrupar = c[1].checkbox(":material/signpost: Separar por pasillo", key=f"lc_txt_pasillo_{lista.ListaCompraId}",
                                value=agrupar, help="Agrupa el texto por pasillo, cada uno con su título.")
        st.caption("Pulsa el ícono de copiar en la esquina del recuadro y pégalo en WhatsApp o en un correo.")
        st.code(svc.lista_como_texto(lista, agrupar, solo_pendientes=solo), language=None, wrap_lines=True)


def panel_marcados(marcados: list, plegado: bool) -> None:
    """Artículos marcados para comprar: entran en la próxima lista que se genere. Se marcan con el botón
    "Marcar faltantes" del encabezado. `plegado`: si hay una lista pendiente, para no alejar sus artículos."""
    if not marcados:
        return
    with st.expander(f":material/shopping_cart: Marcados para comprar ({len(marcados)})", expanded=not plegado):
        if not en_lectura():
            st.caption("Se incluyen al generar la lista (aunque no estén en el menú ni bajo el mínimo) y la marca se "
                       "quita. También puedes pasarlos a una lista pendiente con 'Agregar marcados'.")
        for a in marcados:
            with st.container(key=f"lc_marc_row_{a.ArticuloId}"):
                c = st.columns([5, 2, 1], vertical_alignment="center")
            unidad = svc.unidad_compra_articulo(a)
            c[0].markdown(f"**{escape(a.ArticuloNombre)}**  \n<small>:material/signpost: {escape(a.ArticuloPasillo or SIN_PASILLO)}"
                          + (f" · stock {svc.fmt_cantidad(a.ArticuloStock)} {escape(a.ArticuloUnidad)}"
                             if a.ArticuloManejaInventario else " · :material/shopping_cart: sin inventario") + "</small>",
                          unsafe_allow_html=True)
            c[1].write(f"{svc.fmt_cantidad(a.ArticuloCantidadPorComprar or 1)} {unidad}")
            if not en_lectura() and c[2].button(":material/close:", key=f"lc_desmarcar_{a.ArticuloId}", help="Quitar la marca"):
                ejecutar(svc.desmarcar_para_comprar, familia_id(), a.ArticuloId,
                         ok=f"'{a.ArticuloNombre}' ya no está marcado.")


TODAS_FREC = "*"  # opción "(Todas)" del filtro de frecuencia ("" = sin frecuencia)
ORDENES_MARCAR = {"pasillo": "Pasillo", "nombre": "Artículo (A–Z)", "frecuencia": "Frecuencia (semanal primero)"}


def _guardar_marca(articulo_id: int, marcar: bool, cantidad=None) -> None:
    with SessionLocal() as db:
        try:
            if marcar:
                svc.marcar_para_comprar(db, familia_id(), articulo_id, cantidad)
            else:
                svc.desmarcar_para_comprar(db, familia_id(), articulo_id)
        except svc.ServiceError as e:
            st.toast(str(e), icon=":material/error:")


def alternar_marca(articulo_id: int) -> None:
    """Clic en la casilla de un artículo: guarda (o quita) la marca de inmediato."""
    _guardar_marca(articulo_id, st.session_state[f"lc_m_chk_{articulo_id}"])


def cambiar_cantidad_marca(articulo_id: int) -> None:
    """Cantidad de un artículo marcado; en 0 quita la marca."""
    cantidad = st.session_state[f"lc_m_cant_{articulo_id}"]
    _guardar_marca(articulo_id, bool(cantidad), cantidad)
    if not cantidad:
        st.session_state[f"lc_m_chk_{articulo_id}"] = False


@st.dialog("Marcar faltantes", width="medium", position="right", icon=":material/checklist:",
           on_dismiss=pedir_recarga)
def dialogo_marcar() -> None:
    """Todos los artículos en filas (por defecto los de compra manual) para recorrerlos y marcarlos de un clic.

    Va en una ventana corrediza: cada clic solo la redibuja, y al cerrarla se actualiza el resto de la vista.
    """
    with st.container(key="lc_drawer_marcar"), sesion_ventana() as db:
        st.caption("Marca lo que se acabó: cada marca se guarda al instante.")
        todos = svc.listar_articulos(db, familia_id(), incluir_inactivos=True)  # también da los pasillos y los marcados
        activos = [v for v in todos if v.articulo.ArticuloEstado == "A"]
        with st.container(border=True):
            with st.container(key="lc_m_filtros"):
                f = st.columns(2, vertical_alignment="bottom") + st.columns(2, vertical_alignment="bottom")
            busqueda = f[0].text_input("Nombre", placeholder="Ej: arroz", key="lc_m_f_nombre")
            pasillo = f[1].selectbox("Pasillo", ["(Todos)", *svc.pasillos_de_articulos(todos), "(Sin pasillo)"],
                                     key="lc_m_f_pasillo")
            frecuencia = f[2].selectbox("Frecuencia", [TODAS_FREC, *svc.FRECUENCIAS, ""], key="lc_m_f_frec",
                                        format_func=lambda c: "(Todas)" if c == TODAS_FREC
                                        else nombre_frecuencia(c or None))
            orden = f[3].selectbox("Ordenar por", list(ORDENES_MARCAR), format_func=ORDENES_MARCAR.get,
                                   key="lc_m_f_orden")
            manuales = any(not v.articulo.ArticuloManejaInventario for v in activos)
            solo_manual = st.toggle("Solo sin inventario", value=manuales, key="lc_m_f_manual", disabled=not manuales,
                                    help="Los que no llevan inventario: la app no sabe cuándo se acaban. Desactívalo para ver todos.")
        vistas = svc.filtrar_articulos(
            activos, nombre=busqueda,
            pasillo=None if pasillo == "(Todos)" else ("" if pasillo == "(Sin pasillo)" else pasillo),
            frecuencia=None if frecuencia == TODAS_FREC else frecuencia)
        articulos = [v.articulo for v in svc.ordenar_articulos(vistas, orden)
                     if not (solo_manual and manuales) or not v.articulo.ArticuloManejaInventario]
        marcados = sum(bool(v.articulo.ArticuloPorComprar) for v in activos)
        with st.container(key="lc_m_tabla"):
            bloqueada = solo_lectura(db)
            for a in articulos:
                fila_marcar(a, bloqueada)
            if not articulos:
                st.markdown("**Ningún artículo coincide con los filtros**")
        # Barra fija al pie del popup (styles.py).
        with st.container(key="lc_m_pie"):
            c = st.columns([4, 1], vertical_alignment="center")
        c[0].markdown(f"**{plural(marcados, 'marcado')}** <small>· {len(articulos)} a la vista</small>", unsafe_allow_html=True)
        if c[1].button("Listo", type="primary", key="lc_m_listo", width="stretch"):
            st.rerun()


def fila_marcar(a, bloqueada: bool = False) -> None:
    """Casilla con el nombre; pasillo, frecuencia, unidad y stock; y la cantidad solo si está marcado."""
    k = a.ArticuloId
    with st.container(key=f"lc_m_row_{k}"):
        c = st.columns([4, 3, 2], vertical_alignment="center")
    # El valor guardado va en `value`, no en session_state: si otro clic interrumpe el redibujado, lo escrito
    # en session_state no llega al navegador y la cantidad quedaría en 0.
    c[0].checkbox(f"**{a.ArticuloNombre}**", value=bool(a.ArticuloPorComprar), key=f"lc_m_chk_{k}",
                  on_change=alternar_marca, args=(k,), disabled=bloqueada)
    datos = [a.ArticuloPasillo or SIN_PASILLO, nombre_frecuencia(a.ArticuloFrecuenciaCompra),
             svc.unidad_compra_articulo(a)]
    if a.ArticuloManejaInventario:
        datos.append(f"stock {svc.fmt_cantidad(a.ArticuloStock)} {a.ArticuloUnidad}")
    c[1].markdown(f"<small>{escape(' · '.join(datos))}</small>", unsafe_allow_html=True)
    if a.ArticuloPorComprar:
        c[2].number_input(f"Cantidad de {a.ArticuloNombre}", value=num(a.ArticuloCantidadPorComprar or 1), min_value=0.0,
                          step=1.0, format="%g", key=f"lc_m_cant_{k}", label_visibility="collapsed",
                          on_change=cambiar_cantidad_marca, args=(k,), disabled=bloqueada)


def boton_agregar_marcados(lista, marcados: list) -> None:
    """Pasa a esta lista los artículos marcados para comprar. Sin marcados no se dibuja."""
    if marcados and not en_lectura() and st.button(f":material/add: Agregar marcados ({len(marcados)})", width="stretch",
                              key=f"lc_add_marc_{lista.ListaCompraId}",
                              help="Agrega a esta lista los artículos marcados para comprar."):
        ejecutar(svc.agregar_marcados_a_lista, familia_id(), lista.ListaCompraId, usuario_id=usuario_id(),
                 ok=f"{plural(len(marcados), 'artículo marcado agregado', 'artículos marcados agregados')} a la lista.")


def recalcular_lista(lista) -> None:
    """Recalcula la lista con el stock y el menú actuales."""
    lid = lista.ListaCompraId
    with st.expander(":material/refresh: Recalcular lista"):
        st.caption("Vuelve a calcular con el stock y el menú actuales: ajusta las cantidades calculadas, quita "
                   "lo que el stock ya cubre, agrega lo que ahora falta y conserva lo agregado a mano (avisa si "
                   "el stock ya lo cubre).")
        sin_rango = lista.ListaCompraFechaDesde is None
        minimo = st.checkbox("Incluir artículos bajo el stock mínimo", value=not sin_rango, disabled=not sin_rango,
                             key=f"lc_rec_min_{lid}",
                             help="Las listas generadas desde el menú siempre lo incluyen.")
        quitar = st.checkbox("Quitar lo agregado a mano si el stock ya lo cubre", key=f"lc_rec_quitar_{lid}")
        if st.button("Recalcular", type="primary", key=f"lc_recalcular_{lid}"):
            with SessionLocal() as db:
                try:
                    res = svc.recalcular_lista_compra(db, familia_id(), lid, incluir_stock_minimo=minimo,
                                                      quitar_manuales_cubiertos=quitar)
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            lineas = [f"- **{x.articulo}**: {svc.fmt_cantidad(x.antes)} → {svc.fmt_cantidad(x.despues)} {x.unidad} ({x.motivo})"
                      for x in res.cambios]
            texto = "Lista recalculada." + ("\n\n" + "\n".join(lineas) if lineas else " Sin cambios.")
            if res.avisos:
                texto += ("\n\n:material/warning: Agregados a mano que el stock ya cubre (se conservaron):\n\n"
                          + "\n".join(f"- {a}" for a in res.avisos))
            flash(texto, "warning" if res.avisos else "success")
            st.rerun()


def opciones_lista(lista, barra) -> bool:
    """«Opciones» de la lista pendiente: orden, copiar como texto y recalcular, que se usan de vez en cuando y en el
    teléfono dejaban el primer artículo a más de una pantalla. Devuelve si se ordena por pasillo."""
    with barra.popover(":material/tune: Opciones"):
        agrupar = toggle_agrupar(lista.ListaCompraId)
        compartir_lista(lista, agrupar)
        if not en_lectura():
            recalcular_lista(lista)
    return agrupar


def detalle_recetas(articulo, usos: list, con_rango: bool) -> None:
    """Recetas que usan el artículo, con sus comidas del menú."""
    st.markdown(f"**:material/restaurant: Recetas con {escape(articulo.ArticuloNombre)}**")
    if not usos:
        st.caption("Ninguna receta activa usa este artículo (se compra por stock mínimo o a mano).")
        return
    partes = []  # un solo st.markdown: en la lista comprada hay un globo por artículo y cada elemento se envía
    for u in usos:
        base = f"{svc.fmt_cantidad(u.cantidad)} {escape(u.unidad)} para {plural(u.porciones_base, 'porción', 'porciones')}"
        if u.comidas:
            partes.append(f"**{escape(u.receta_nombre)}** · <small>{base}</small>")
            lineas = []
            for cm in u.comidas:
                txt = (f"{cm.fecha.strftime('%d/%m/%Y')} · {svc.MOMENTOS.get(cm.momento, cm.momento)} · "
                       f"{plural(cm.comensales, 'comensal', 'comensales')} → {svc.fmt_cantidad(cm.cantidad)} {escape(u.unidad)}")
                lineas.append(f"- ~~{txt}~~ :material/check_circle: preparada" if cm.preparada else f"- {txt}")
            partes.append("\n".join(lineas))
        else:
            partes.append(f"{escape(u.receta_nombre)} · <small>{base}"
                          + (" · no está en el menú de esta lista" if con_rango else "") + "</small>")
    st.markdown("\n\n".join(partes), unsafe_allow_html=True)
    en_menu = [u for u in usos if u.comidas]
    if en_menu:
        total = sum((u.cantidad_menu for u in en_menu), Decimal(0))
        st.caption(f"Total pendiente en el menú de la lista: {svc.fmt_cantidad(total)} "
                   f"{escape(en_menu[0].unidad)}" if len({u.unidad for u in en_menu}) == 1
                   else "Las recetas usan unidades distintas para este ingrediente.")


AYUDA_RECETAS = "Ver en qué recetas se usa este ingrediente"


def etiqueta_recetas(usos: list) -> str:
    return f":material/restaurant: {len(usos)}" if usos else ":material/restaurant:"


def boton_recetas(contenedor, articulo, usos: list, con_rango: bool) -> None:
    """Globo con las recetas que usan el artículo (lista comprada)."""
    with contenedor.popover(etiqueta_recetas(usos), width="stretch", help=AYUDA_RECETAS):
        detalle_recetas(articulo, usos, con_rango)


@st.dialog("Recetas", width="small", icon=":material/restaurant:")
def ventana_recetas(articulo, usos: list, con_rango: bool) -> None:
    """Lo mismo en una ventana (lista pendiente): un globo por fila enviaba al navegador el detalle de todos los
    artículos cada vez que se marca uno."""
    with st.container(key="lc_drawer_recetas"):
        detalle_recetas(articulo, usos, con_rango)


def toggle_agrupar(lista_id: int) -> bool:
    """Ordenar la lista por pasillo (encendido por defecto). La elección se recuerda entre listas."""
    st.session_state.setdefault("lc_agrupar", True)
    return st.toggle(":material/signpost: Ordenar por pasillo", key="lc_agrupar",
                     help="Encendido: los artículos se agrupan por pasillo (en orden alfabético). "
                          "Apagado: todos en orden alfabético.")


def _plegar_pasillo(clave: str, pasillo: str) -> None:
    st.session_state[clave] = st.session_state.get(clave, set()) ^ {pasillo}


def _plegar_todos(clave: str, abiertos: set) -> None:
    st.session_state[clave] = abiertos


def pasillos_plegables(contenedor, lista_id: int, grupos: dict[str, list], detalle, barra=None):
    """Recorre los grupos de `agrupar_por_pasillo` dibujando el título de cada pasillo, y entrega (pasillo, ítems,
    abierto): quien llama dibuja los artículos solo si está abierto. Empiezan plegados, y lo que no se dibuja no se
    envía al navegador. `detalle(dets)` = texto junto al nombre. Va dentro de un st.fragment. El título es un botón y no
    un st.expander: con `on_change`, un expander se recrea (y se pierde el foco del campo en uso) cuando cambia su
    texto. Sin agrupar (clave "") no hay título. `barra`: dónde va «Abrir todos» (por defecto, sobre los pasillos)."""
    clave = f"lc_abiertos_{lista_id}"
    if "" in grupos:
        yield "", grupos[""], True
        return
    abiertos = st.session_state.setdefault(clave, set())
    if len(grupos) > 1:
        todos = abiertos >= set(grupos)
        (barra or contenedor).button(":material/unfold_less: Plegar todos" if todos else ":material/unfold_more: Abrir todos",
                                     key=f"lc_todos_pas_{lista_id}", type="tertiary", on_click=_plegar_todos,
                                     args=(clave, set() if todos else set(grupos)))
    for pasillo, dets in grupos.items():
        abierto = pasillo in abiertos
        contenedor.button(f":material/{'expand_more' if abierto else 'chevron_right'}: **{escape(pasillo)}** · "
                          f"{detalle(dets)}", key=f"lc_pas_{lista_id}_{pasillo}", type="tertiary", width="stretch",
                          on_click=_plegar_pasillo, args=(clave, pasillo))
        yield pasillo, dets, abierto


CABECERA_TABLA = ("<span class='ht-lc-cab'><span></span><span></span><span>Cantidad</span><span>Unidad</span>"
                  "<span>Total pagado</span><span>Precio por unidad</span><span>Recetas</span><span></span></span>")


def descartar_marcas(listas: list) -> None:
    """Olvida lo marcado de las listas que ya no están pendientes (compradas o eliminadas)."""
    prefijos = ("lc_marcas_", "lc_guardadas_", "lc_quitado_item_")
    vigentes = {f"{p}{l.ListaCompraId}" for l in listas if l.ListaEstado == "P" for p in prefijos}
    for clave in [c for c in st.session_state if str(c).startswith(prefijos) and c not in vigentes]:
        del st.session_state[clave]


def quitar_articulo(lista_id: int, detalle_id: int) -> None:
    """Quita el artículo sin pedir confirmación; en su lugar queda «Deshacer» (`fila_quitado`)."""
    with SessionLocal() as db:
        try:
            quitado = svc.quitar_item_lista(db, familia_id(), detalle_id)
        except svc.ServiceError as e:
            st.error(str(e))
            return
    st.session_state[f"lc_quitado_item_{lista_id}"] = quitado
    st.rerun()


def fila_quitado(zona, quitado) -> None:
    """Fila del último artículo quitado de la lista, donde estaba, con «Deshacer»."""
    # El artículo va en la clave: con la misma, al quitar otro se reutilizaría la fila y no se animaría (styles.py).
    fila = zona.container(key=f"lc_quitado_{quitado.lista_id}_{quitado.articulo_id}", horizontal=True,
                          vertical_alignment="center")
    fila.markdown(f"~~{escape(quitado.articulo_nombre)}~~ quitado de la lista")
    if fila.button(":material/undo: Deshacer", key=f"lc_deshacer_{quitado.lista_id}_{quitado.articulo_id}"):
        with SessionLocal() as db:
            try:
                svc.restaurar_item_lista(db, familia_id(), quitado)
            except svc.ServiceError as e:
                st.error(str(e))
                return
        st.session_state.pop(f"lc_quitado_item_{quitado.lista_id}", None)
        st.rerun()


def cantidad_lista(det) -> float:
    """Cantidad que propone la lista para el artículo."""
    return num(det.ListaCompraDetalleCantidadComprada or det.ListaCompraDetalleCantidad)


def cargar_marcas(lista) -> None:
    """Trae a la sesión del navegador las marcas guardadas en la base que esta sesión no conocía: tras recargar la
    página, o si otra persona de la familia marcó desde su equipo. `lc_guardadas_<lista>` es lo último que se leyó o
    guardó de cada artículo; lo marcado aquí que aún no se guardó no se toca. Llamarla solo al dibujar la página
    completa: en el fragmento, `lista` es la de la última carga y no lo que hay en la base."""
    lid, estado = lista.ListaCompraId, st.session_state
    marcas = estado.setdefault(f"lc_marcas_{lid}", {})
    guardadas = estado.setdefault(f"lc_guardadas_{lid}", {})
    for det in lista.detalles:
        k, marca = det.ListaCompraDetalleId, svc.marca_de_detalle(det)
        if marca == guardadas.get(k):
            continue
        guardadas[k] = marca
        base = cantidad_lista(det)
        cant_key = f"lc_cant_{k}_{base:g}"
        if marca is None:
            marcas.pop(k, None)
            valores = {f"lc_chk_{k}": False, f"lc_total_{k}": 0.0, cant_key: base}
        else:
            cantidad = marca.cantidad if marca.cantidad_lista == base else base
            marcas[k] = {"comprado": marca.comprado, "total": marca.total, "cant_key": cant_key, "cantidad": cantidad}
            valores = {f"lc_chk_{k}": marca.comprado, f"lc_total_{k}": marca.total or 0.0, cant_key: cantidad}
        # Solo los campos que ya están en pantalla; los demás toman su valor de `marcas` al dibujarse.
        for clave, valor in valores.items():
            if clave in estado:
                estado[clave] = valor


def guardar_marcas(lista, leidas: dict) -> None:
    """Guarda en la base lo que cambió desde la última vez. Va al final del fragmento, con la lista ya dibujada, para
    que la marca se vea sin esperar a la base. Si falla o se interrumpe, se reintenta con la siguiente acción."""
    guardadas = st.session_state.setdefault(f"lc_guardadas_{lista.ListaCompraId}", {})
    cambios = {}
    for det in lista.detalles:
        k = det.ListaCompraDetalleId
        m = leidas[k]
        marca = (svc.MarcaCompra(bool(m["comprado"]), round(m["total"], 4) if m["total"] else None,
                                 round(m["cantidad"], 4), cantidad_lista(det))
                 if m["comprado"] or m["total"] else None)
        if marca != guardadas.get(k):
            cambios[k] = marca
    if not cambios:
        return
    try:
        with SessionLocal() as db:
            svc.guardar_marcas_lista(db, familia_id(), lista.ListaCompraId, cambios)
    except (svc.ServiceError, SQLAlchemyError) as e:
        motivo = str(e) if isinstance(e, svc.ServiceError) else "No hay conexión con la base de datos."
        st.warning(f"Lo último que marcaste aún no se guardó y se perdería al recargar la página. {motivo}")
        return
    guardadas.update(cambios)


def leer_marca(marcas: dict, det) -> dict:
    """Lo marcado y escrito de un artículo de la lista pendiente. Streamlit olvida los campos que no se dibujan (pasillo
    plegado, otra pantalla), así que se guarda aparte, en `marcas` ({ListaCompraDetalleId: ...}); si el campo está a la
    vista vale lo suyo. `total` en None = nunca se marcó. En la base lo guarda `guardar_marcas()`."""
    k, estado = det.ListaCompraDetalleId, st.session_state
    antes = marcas.get(k, {})
    # La cantidad guardada va en la clave: si cambia (Recalcular, Agregar marcados o el mismo artículo agregado otra
    # vez), el campo se recrea con ella. Borrar la clave no basta: el navegador seguiría mostrando y enviando la
    # cantidad anterior.
    cant_bd = cantidad_lista(det)
    cant_key = f"lc_cant_{k}_{cant_bd:g}"
    m = {"comprado": estado.get(f"lc_chk_{k}", antes.get("comprado", det.ListaCompraDetalleComprado)),
         "total": estado.get(f"lc_total_{k}", antes.get("total")), "cant_key": cant_key,
         "cantidad": estado.get(cant_key, antes["cantidad"] if antes.get("cant_key") == cant_key else cant_bd)}
    if m["comprado"] or m["total"] is not None:
        marcas[k] = m
    return m


def texto_gastos(movs) -> str:
    """Una línea por gasto asentado: '- #12 · Mercado › Carnes: $ 50.000'."""
    return "\n".join(
        f"- #{m.MovimientoId} · "
        + (f"{m.subcategoria.categoria.CategoriaNombre} › {m.subcategoria.SubCategoriaNombre}" if m.subcategoria
           else "Sin subcategoría")
        + f": {monto_cuenta(m.MovimientoMonto, m.cuenta)}" for m in movs)


def cerrar_compra(lista_id: int, costo_real: float, items: list[dict], actualizar_ref: bool = False,
                  cuenta_id: int | None = None, subcategoria_id: int | None = None, repartir: bool = False,
                  tarjeta: dict | None = None, sale: float | None = None, parcial: bool = False) -> None:
    """Llama a finalizar_lista_compra y deja un resumen del abastecimiento (y del gasto asentado) como flash.
    `sale`: lo que salió de la cuenta si es en otra moneda. Con `parcial` solo se compra lo marcado y la lista sigue pendiente con lo demás."""
    with SessionLocal() as db:
        try:
            res = svc.finalizar_lista_compra(db, lista_id, Decimal(str(costo_real)), items,
                                                     familia_id=familia_id(),
                                                     actualizar_precio_referencia=actualizar_ref,
                                                     cuenta_id=cuenta_id, subcategoria_id=subcategoria_id,
                                                     usuario_id=usuario_id(), repartir_por_pasillo=repartir,
                                                     tarjeta=tarjeta, parcial=parcial, monto_cuenta=sale)
        except svc.ServiceError as e:
            st.error(str(e))
            return
        abastecidos = res.abastecidos
        movs = svc.movimientos_lista(db, res.lista_id)
        asiento = ""
        if movs:
            cuenta = movs[0].cuenta
            queda = (f"cupo disponible {monto_cuenta(cuenta.CuentaCupoDisponible, cuenta)}" if cuenta.CuentaTipo == "TCR"
                     else f"saldo {monto_cuenta(cuenta.CuentaSaldoActual, cuenta)}")
            queda = f" → {queda}" if svc.saldo_visible(cuenta) else ""
            asiento = (f"\n\n:material/payments: **Gasto registrado en Finanzas** en **{cuenta.CuentaNombre}**{queda}:\n\n"
                       + texto_gastos(movs))
    lineas = []
    for a in abastecidos:
        if a.maneja_inventario:
            txt = (f"- **{a.articulo_nombre}**: +{svc.fmt_cantidad(a.cantidad)} "
                   f"(stock {svc.fmt_cantidad(a.stock_anterior)} → {svc.fmt_cantidad(a.stock_nuevo)})")
        else:
            txt = f"- {a.articulo_nombre}: {svc.fmt_cantidad(a.cantidad)} (sin inventario)"
        if a.precio_unitario is not None:
            txt += f" · pagado {moneda_unitaria(a.precio_unitario)}/u"
            if a.precio_referencia_actualizado:
                txt += f" (precio ref. {moneda_unitaria(a.precio_referencia_anterior)} → {moneda_unitaria(a.precio_unitario)})"
        lineas.append(txt)
    if res.pendientes:
        # Sigue en la lista pendiente: la comprada (nueva) se da por vista para que el selector no salte a ella.
        st.session_state["lc_lista__ids"] = [*st.session_state.get("lc_lista__ids", []), res.lista_id]
        # El costo de esta compra no debe quedar escrito para la siguiente.
        for k in [k for k in st.session_state if str(k).startswith(f"lc_costo_{lista_id}_")]:
            del st.session_state[k]
        titulo = (f"Compra parcial registrada por {moneda(costo_real)} (lista #{res.lista_id}). "
                  f"{'Queda' if res.pendientes == 1 else 'Quedan'} {plural(res.pendientes, 'artículo')} por comprar en esta lista.")
    else:
        titulo = f"Compra cerrada por {moneda(costo_real)}."
    # El botón está al final de la página: en el teléfono el aviso de arriba queda fuera de la vista.
    flash(f"{titulo}{asiento}\n\nArtículos comprados:\n\n" + "\n".join(lineas),
          toast=f"Compra registrada por {moneda(costo_real)}.")
    st.rerun()


def texto_variacion(pct, contra: str) -> str:
    """'▲ +12,5% vs ref.' en rojo si subió, verde si bajó, gris si igual."""
    if pct is None:
        return ""
    if pct > 0:
        color, flecha = styles.ROJO, "▲"
    elif pct < 0:
        color, flecha = styles.VERDE, "▼"
    else:
        color, flecha = styles.SUBTITULO, "="
    valor = ("+" if pct > 0 else "−" if pct < 0 else "") + porcentaje(abs(pct)) if pct else "0 %"
    return f"<span style='color:{color};font-weight:600'>{flecha} {valor}</span> vs {escape(contra)}"


def selector_supermercado(key: str, activos: dict, marcados: int):
    """Al cerrar la compra: en qué supermercado se compró; se anota en todos los artículos marcados."""
    st.markdown("##### :material/storefront: Supermercado")
    if not activos:
        st.caption("Agrega tus supermercados con «Supermercados», arriba, para anotar dónde compraste y comparar "
                   "precios.")
        return None
    op = [None, *activos]
    if st.session_state.get(key) not in op:  # eliminado o desactivado en la ventana
        st.session_state.pop(key, None)
    sup_id = st.selectbox("¿Dónde compraste?", op, key=key, placeholder="Sin indicar",
                          format_func=lambda i: "Sin indicar" if i is None else activos[i].SupermercadoNombre)
    if sup_id is not None and marcados:
        st.caption(f"Se anota en {'el artículo marcado' if marcados == 1 else f'los {marcados} artículos marcados'}. "
                   "Si alguno lo compraste en otro, corrígelo después en la lista comprada.")
    return sup_id


def texto_mas_barato(barato, separador: str = "<br>") -> str:
    """'Más barato: D1 $ 2.500/u (12/11)' con el menor último precio registrado por supermercado."""
    if barato is None:
        return ""
    fecha = f" ({barato.fecha.strftime('%d/%m')})" if barato.fecha else ""
    return (f"{separador}Más barato: <b>{escape(barato.supermercado)}</b> "
            f"{moneda_unitaria(barato.precio_unitario)}/{escape(barato.unidad)}{fecha}")


def comparar_precio_html(pu, unidad: str, articulo, ultimo, barato=None, supermercado_id=None) -> str:
    """Compara el precio unitario pagado con el de referencia, con la última compra (misma unidad) y con el
    supermercado más barato (si es otro)."""
    partes = []
    if unidad == articulo.ArticuloUnidad and articulo.ArticuloPrecioReferencia:
        partes.append(texto_variacion(svc.variacion_precio(pu, articulo.ArticuloPrecioReferencia), "ref."))
    if ultimo is not None and ultimo.unidad == unidad:
        fecha = ultimo.fecha.strftime("%d/%m") if ultimo.fecha else "anterior"
        partes.append(texto_variacion(svc.variacion_precio(pu, ultimo.precio_unitario),
                                      f"última ({fecha}: {moneda_unitaria(ultimo.precio_unitario)})"))
    if barato is not None and barato.supermercado_id != supermercado_id:
        partes.append(texto_variacion(svc.variacion_precio(pu, barato.precio_unitario), barato.supermercado))
    return "<br>".join(p for p in partes if p)


def vista_reparto(lista, costo, pago: dict, subcategoria_id, items: list[dict] | None = None) -> None:
    """Muestra cómo se repartirá el costo entre subcategorías según el pasillo de los artículos."""
    por_sub = {s.SubCategoriaId: s for s in pago["subcategorias"]}
    detalle = {it["detalle_id"]: it for it in items} if items is not None else None
    reparto = svc.repartir_gasto_lista(lista.detalles, costo, pago["mapa"], por_sub.get(subcategoria_id), detalle)
    if not reparto:
        return
    st.dataframe([{
        "Subcategoría": r.nombre + ("" if r.por_pasillo else " (pasillo sin categoría)"),
        "Artículos": ", ".join(r.articulos),
        "Monto": moneda(r.monto),
    } for r in reparto], hide_index=True, width="stretch")
    st.caption("Reparto proporcional al total pagado de cada artículo (o a su precio estimado si no lo "
               "registraste). Se crea un Gasto por subcategoría.")


POR_PASILLO = -1  # opción «Según el pasillo de cada artículo» del selector de subcategoría


def selector_pago(lid: int, cuentas: list, subcategorias: list, principal_id, despensa_id, mapa: dict,
                  etiquetas: list[str], cierre: bool = True, valor: float = 0.0,
                  articulos: list | None = None, version: str = "") -> tuple:
    """Cuenta de pago (preselecciona la principal), subcategoría del gasto (preselecciona despensa) y si se
    reparte el gasto por pasillo (solo si hay pasillos asociados a una subcategoría del presupuesto).

    Al cerrar (`cierre=True`) la cuenta es opcional ("No registrar en Finanzas"); al re-asentar el gasto
    de una lista ya comprada es obligatoria. Con una tarjeta de crédito pide además lo de una compra con
    tarjeta (cuotas, tasa y reparto de `valor` entre etiquetas).
    Si hay pasillos con categoría, la subcategoría ofrece primero (y por defecto) «Según el pasillo de cada
    artículo», que reparte el gasto. `articulos` son los que se van a asentar: si alguno no tiene pasillo con
    categoría, se pide aparte la subcategoría para ellos.
    `valor` es en pesos: si la cuenta es en otra moneda se pide además lo que salió de ella (`sale`), con `version`
    en la clave del campo para que quede vacío tras una compra parcial.
    Devuelve (cuenta_id, subcategoria_id, repartir, tarjeta, sale, valido); `tarjeta` es None si no es tarjeta.
    """
    if cierre:
        st.markdown("##### :material/payments: Registro en Finanzas")
    por_cta = {c.CuentaId: c for c in cuentas}
    por_sub = {s.SubCategoriaId: s for s in subcategorias}
    op_cta = [None, *por_cta] if cierre else list(por_cta)
    op_sub = [None, *por_sub]
    cuenta_id = selector_id(
        "Cuenta de pago", op_cta, lambda i: "No registrar en Finanzas" if i is None else svc.etiqueta_cuenta_corta(por_cta[i]),
        f"lc_cuenta_{lid}", index=op_cta.index(principal_id) if principal_id in por_cta else 0,
        placeholder="No registrar en Finanzas")
    if cuenta_id is not None:
        texto_disponible(st, por_cta[cuenta_id])
    sale = (input_sale_de_cuenta(por_cta[cuenta_id], float(valor or 0), f"lc_sale_{lid}_{version}_{cuenta_id}")
            if cuenta_id is not None else None)
    if cuenta_id is not None:
        avisar_saldo(por_cta[cuenta_id], float(valor or 0) if sale is None else sale)
    # Debajo de la cuenta: la subcategoría y, si hace falta, la de lo que no tiene pasillo (su rótulo puede ocupar
    # dos líneas: los campos se alinean por abajo).
    c = st.columns(2, vertical_alignment="bottom")
    # "Según el pasillo" es una opción más de la subcategoría, elegida por defecto si hay pasillos con categoría.
    op_sub = [POR_PASILLO, *op_sub] if mapa else op_sub
    elegida = c[0].selectbox(
        "Subcategoría del gasto", op_sub,
        index=0 if mapa else (op_sub.index(despensa_id) if despensa_id in por_sub else 0),
        key=f"lc_subcat_{lid}", disabled=cuenta_id is None, placeholder="Sin subcategoría",
        format_func=lambda i: ("Según el pasillo de cada artículo" if i == POR_PASILLO
                               else "Sin subcategoría" if i is None
                               else f"{por_sub[i].categoria.CategoriaNombre} › {por_sub[i].SubCategoriaNombre}"),
        help=("«Según el pasillo» crea un Gasto en la categoría del presupuesto del pasillo de cada artículo "
              "(se configura en Artículos y Despensa › Pasillos)." if mapa else None))
    repartir = elegida == POR_PASILLO and cuenta_id is not None
    subcategoria_id = None if elegida == POR_PASILLO else elegida
    sin_categoria = [a.ArticuloNombre for a in (articulos or [])
                     if svc.clave_pasillo(a.ArticuloPasillo) not in mapa]
    if repartir and (sin_categoria or not articulos):
        op_resto = [None, *por_sub]
        subcategoria_id = c[1].selectbox(
            "¿Dónde anotar lo demás?", op_resto,
            index=op_resto.index(despensa_id) if despensa_id in por_sub else 0, key=f"lc_subcat_resto_{lid}",
            placeholder="Sin subcategoría",
            format_func=lambda i: "Sin subcategoría" if i is None
            else f"{por_sub[i].categoria.CategoriaNombre} › {por_sub[i].SubCategoriaNombre}",
            help=("Artículos sin pasillo o con un pasillo sin categoría: " + ", ".join(sin_categoria)) if sin_categoria
            else None)
    if not mapa and cuenta_id is not None:
        st.caption(":material/signpost: Para cargar cada pasillo a su categoría del presupuesto en vez de toda la compra "
                   "a una sola, asígnalas en Artículos y Despensa › Pasillos.")
    if cierre and cuenta_id is None:
        st.caption("La compra no se registrará como gasto en Finanzas.")
    elif cierre and not repartir:
        st.caption("Al cerrar, el costo real se registra como **Gasto** en esta cuenta y queda enlazado a la lista.")
    tarjeta, valido = opciones_tarjeta(lid, por_cta.get(cuenta_id), etiquetas, valor if sale is None else sale)
    valido = valido and (sale != 0 or not valor)  # sin costo no se registra gasto
    return cuenta_id, (subcategoria_id if cuenta_id is not None else None), repartir, tarjeta, sale, valido


def opciones_tarjeta(lid: int, cuenta, etiquetas: list[str], valor: float) -> tuple[dict | None, bool]:
    """Si se paga con tarjeta de crédito: cuotas, tasa y reparto entre etiquetas, como una compra en Tarjetas."""
    if cuenta is None or cuenta.CuentaTipo != "TCR":
        return None, True
    st.markdown("##### :material/credit_card: Compra con tarjeta")
    k = f"lc_tcr_{lid}"
    cuotas, tasa = cuotas_y_tasa(k)
    reparto, valido = editor_reparto(etiquetas, float(valor or 0), key=f"{k}_rep", tarjeta=cuenta)
    st.caption(":material/info: La compra queda también en **Tarjetas** con estas cuotas, tasa y etiquetas"
               " (una por subcategoría si repartes el gasto por pasillo).")
    return {"cuotas": cuotas, "tasa": tasa, "etiquetas": reparto}, valido


def datos_pago(db) -> dict:
    """Cuentas, subcategorías de gasto y preselecciones para `selector_pago`."""
    cuentas = svc.listar_cuentas(db, familia_id(), con_bolsillos=False)
    subcategorias, mapa = svc.subcategorias_y_pasillos(db, familia_id())
    principal, despensa = svc.cuenta_principal(cuentas), svc.subcategoria_despensa(subcategorias)
    return {"cuentas": cuentas,
            "subcategorias": subcategorias,
            "principal_id": principal.CuentaId if principal else None,
            "despensa_id": despensa.SubCategoriaId if despensa else None,
            "mapa": mapa,
            # Solo se piden al pagar con tarjeta de crédito.
            "etiquetas": [e.EtiquetaNombre for e in svc.listar_etiquetas(db, familia_id())]
            if any(c.CuentaTipo == "TCR" for c in cuentas) else []}


@st.fragment
def detalle_lista_pendiente(lista, ultimos: dict, pago: dict, recetas: dict, supers: list,
                            precios_sup: dict, lectura: bool) -> None:
    """Es un fragmento: marcar un artículo o escribir su precio recalcula solo la lista y su cierre, sin recargar
    la página ni consultar la BD (usa los datos ya cargados); al final guarda lo marcado (`guardar_marcas`), salvo
    con rol de solo lectura. Lo demás que guarda recarga la página completa."""
    with seccion_segura("la lista de compras"):
        _detalle_pendiente(lista, ultimos, pago, recetas, supers, precios_sup, lectura)


def _detalle_pendiente(lista, ultimos: dict, pago: dict, recetas: dict, supers: list, precios_sup: dict,
                       lectura: bool) -> None:
    """Los objetos vienen de una sesión que ya se cerró al volver a ejecutar el fragmento: no usar aquí relaciones
    que no se hayan cargado antes."""
    lid = lista.ListaCompraId
    con_rango = lista.ListaCompraFechaDesde is not None
    items: list[dict] = []
    estimado = Decimal(0)
    pagado_items = Decimal(0)
    if lectura:
        st.caption("Lo que falta por comprar. Las casillas marcadas son lo que ya lleva quien está comprando.")
    else:
        st.caption("Marca lo que compraste y escribe el **total pagado**.",
                   help="Con el total se calcula el precio por unidad y se compara con el precio de referencia y con tu "
                        "última compra (▲ rojo = subió, ▼ verde = bajó).")
    # Una sola línea sobre los artículos: opciones a la izquierda y «Abrir todos» a la derecha.
    barra = st.container(key=f"lc_barra_{lid}", horizontal=True, horizontal_alignment="distribute",
                         vertical_alignment="center")
    agrupar = opciones_lista(lista, barra)
    activos = {x.SupermercadoId: x for x in supers if x.SupermercadoEstado == "A"}
    sup_key = f"lc_super_{lid}"
    # El selector va al cierre (abajo); las filas comparan con lo elegido en la ejecución anterior.
    sup_elegido = st.session_state.get(sup_key) if st.session_state.get(sup_key) in activos else None
    # lc_tabla_ / lc_row_: en fila angosta cada artículo se acomoda en dos líneas (ver styles.py).
    # Cada elemento por fila pesa (se envía de nuevo con cada marca): un artículo sin marcar lleva cinco columnas, con
    # cantidad, unidad, total y precio en un solo st.markdown (.ht-lc-datos); al marcarlo pasa a ocho, con sus campos.
    tabla = st.container(key=f"lc_tabla_{lid}")
    ver_recetas = None  # artículo cuyo botón de recetas se pulsó: su ventana se abre al terminar
    ids = {d.ListaCompraDetalleId for d in lista.detalles}
    marcas = {k: m for k, m in st.session_state.get(f"lc_marcas_{lid}", {}).items() if k in ids}
    st.session_state[f"lc_marcas_{lid}"] = marcas
    leidas = {d.ListaCompraDetalleId: leer_marca(marcas, d) for d in lista.detalles}
    quitado = None if lectura else st.session_state.get(f"lc_quitado_item_{lid}")  # último artículo quitado, para deshacerlo
    if quitado is not None and any(d.ArticuloId == quitado.articulo_id for d in lista.detalles):
        quitado = None  # ya volvió a la lista (recalcular o agregarlo a mano)
    pasillo_quitado = (quitado.pasillo or SIN_PASILLO) if quitado is not None else None

    def cuantos(dets: list) -> str:
        n = sum(1 for d in dets if leidas[d.ListaCompraDetalleId]["comprado"])
        total = plural(len(dets), "artículo")
        return f"{total} · {plural(n, 'marcado')}" if n else total

    for pasillo, dets, abierto in pasillos_plegables(tabla, lid, agrupar_por_pasillo(lista.detalles, agrupar), cuantos,
                                                     barra):
        if abierto:
            tabla.markdown(CABECERA_TABLA, unsafe_allow_html=True)
        # «Deshacer» va en el lugar del artículo quitado: junto al que le seguía en su pasillo.
        aqui = quitado is not None and abierto and (not agrupar or pasillo == pasillo_quitado)
        for det in dets:
            a = det.articulo
            if aqui and svc.clave_alfabetica(a.ArticuloNombre) > svc.clave_alfabetica(quitado.articulo_nombre):
                fila_quitado(tabla, quitado)
                quitado, aqui = None, False
            k = det.ListaCompraDetalleId
            unidad = det.ListaCompraDetalleUnidad or a.ArticuloUnidad
            marca = leidas[k]
            comprado, cantidad, total = marca["comprado"], marca["cantidad"], marca["total"] or 0.0
            subtotal = Decimal(str(cantidad)) * Decimal(det.ListaCompraDetallePrecio or 0)
            if comprado:  # también los de un pasillo plegado
                items.append({"detalle_id": k, "cantidad": cantidad, "total": total or None})
                estimado += subtotal
                pagado_items += Decimal(str(total or 0))
            if not abierto:
                continue
            chk_key, total_key, cant_key = f"lc_chk_{k}", f"lc_total_{k}", marca["cant_key"]
            # Los campos salen al marcar el artículo: cada st.number_input recorre todo el estado de la sesión, y dos
            # por fila hacían lenta una lista larga. Si se desmarca quedan (deshabilitados), con lo ya escrito.
            con_campos = comprado or marca["total"] is not None
            # El valor va por st.session_state (sin `value=`): así vuelve lo marcado al abrir otra vez el pasillo.
            st.session_state.setdefault(chk_key, comprado)
            c = tabla.container(key=f"lc_row_{k}").columns([1, 4, 2, 1, 2, 3, 1, 1] if con_campos else [1, 4, 8, 1, 1],
                                                           vertical_alignment="center")
            c[0].checkbox("Comprado", key=chk_key, label_visibility="collapsed", disabled=lectura)
            extra = (f"stock {svc.fmt_cantidad(a.ArticuloStock)}" if a.ArticuloManejaInventario else ":material/shopping_cart: sin inventario")
            manual = num(det.ListaCompraDetalleCantidadManual)
            if manual > 0:
                extra += (" · :material/edit_note: agregado a mano" if manual >= num(det.ListaCompraDetalleCantidad)
                          else f" · :material/edit_note: {svc.fmt_cantidad(manual)} a mano")
            if not agrupar:
                extra += f" · :material/signpost: {escape(a.ArticuloPasillo or SIN_PASILLO)}"
            c[1].markdown(f"{'~~' if comprado else ''}**{escape(a.ArticuloNombre)}**{'~~' if comprado else ''}"
                          f"  \n<small>Sugerido: {svc.fmt_cantidad(det.ListaCompraDetalleCantidad)} "
                          f"{escape(unidad)} · {extra}</small>", unsafe_allow_html=True)
            if con_campos:
                st.session_state.setdefault(cant_key, cantidad)
                st.session_state.setdefault(total_key, total)
                c[2].number_input("Cantidad comprada", min_value=0.0, step=1.0, format="%.2f", key=cant_key,
                                  label_visibility="collapsed", disabled=lectura or not comprado)
                c[4].number_input("Total pagado", min_value=0.0, step=100.0, format="%.0f",
                                  key=total_key, label_visibility="collapsed", disabled=lectura or not comprado,
                                  help="Lo que pagaste por este artículo (cantidad completa)")
            pu = svc.precio_unitario(total, cantidad) if comprado else None
            barato = svc.mas_barato(precios_sup.get(a.ArticuloId, []), unidad)
            if pu is not None:
                comparacion = comparar_precio_html(pu, unidad, a, ultimos.get(a.ArticuloId), barato, sup_elegido)
                precio = (f"<b>{moneda_unitaria(pu)}</b> / {escape(unidad)}"
                          + (f"<br><small>{comparacion}</small>" if comparacion else ""))
            elif det.ListaCompraDetallePrecio is not None:
                precio = (f"<small>Ref. {moneda_unitaria(det.ListaCompraDetallePrecio)}/{escape(unidad)} · "
                          f"est. {moneda(subtotal)}{texto_mas_barato(barato)}</small>")
            elif barato is not None:
                precio = f"<small>{texto_mas_barato(barato, separador='')}</small>"
            else:
                precio = "<span class='ht-sin-precio'>—</span>"
            if con_campos:
                c[3].write(unidad)
                c[5].markdown(precio, unsafe_allow_html=True)
            else:
                cant_txt = svc.fmt_cantidad(cantidad)
                c[2].markdown(f"<span class='ht-lc-datos'><span>{cant_txt}</span><span>{escape(unidad)}</span>"
                              f"<span>—</span><span>{precio}</span></span>", unsafe_allow_html=True)
            usos = recetas.get(a.ArticuloId, [])
            if c[-2].button(etiqueta_recetas(usos), key=f"lc_rec_{k}", width="stretch", help=AYUDA_RECETAS):
                ver_recetas = (a, usos)
            if not lectura and c[-1].button(":material/close:", key=f"lc_quitar_{k}", help="Quitar de la lista"):
                quitar_articulo(lid, k)
        if aqui and quitado is not None:  # era el último de su pasillo
            fila_quitado(tabla, quitado)
            quitado = None
    if quitado is not None:  # su pasillo está plegado o se quedó sin artículos
        fila_quitado(tabla, quitado)

    st.divider()
    costo_key = f"lc_costo_{lid}_{num(lista.ListaCompraTotal):.0f}"  # se recrea si cambia el estimado de la lista
    with st.container(key=f"lc_totales_{lid}"):
        c = st.columns([2, 2, 2, 3], vertical_alignment="bottom")
    c[0].metric("Artículos marcados", f"{len(items)} / {len(lista.detalles)}")
    c[1].metric("Estimado de lo marcado", moneda(estimado))
    c[2].metric("Suma de lo pagado", moneda(pagado_items),
                delta=(f"{moneda(pagado_items - estimado)} frente al estimado" if pagado_items and estimado else None),
                delta_color="inverse")
    if lectura:  # sin el cierre de la compra
        if ver_recetas:
            ventana_recetas(*ver_recetas, con_rango)
        return
    # El costo sigue a la suma de lo pagado (o al estimado de lo marcado, si no hay totales; nunca al de toda la lista,
    # que en una compra parcial registraría un gasto de más) mientras no se escriba otro valor:
    # `auto_key` guarda el último que puso la app, y si el campo tiene uno distinto lo escribió la persona.
    suma, auto_key = float(pagado_items), f"lc_auto_{costo_key}"
    automatico = suma or float(round(estimado, 2))
    if st.session_state.get(costo_key) in (None, st.session_state.get(auto_key)):
        st.session_state[costo_key] = automatico
    st.session_state[auto_key] = automatico
    costo = c[3].number_input(":material/payments: Costo real de la compra", min_value=0.0, step=1000.0,
                              key=costo_key,
                              help="Lo que pagaste en esta compra. Toma la suma de lo pagado por artículo (o el estimado de lo "
                                   "marcado, si no escribiste totales); si pagaste otro valor (un descuento, un "
                                   "domicilio), escríbelo aquí.")
    if suma and costo != suma:
        c[3].button("Usar la suma", key=f"lc_usar_suma_{lid}",
                    on_click=lambda: st.session_state.__setitem__(costo_key, suma))
    sin_total = sum(1 for it in items if not it["total"])
    if suma and costo == suma and sin_total:
        st.caption(":orange[:material/warning:] El costo real no incluye "
                   f"{plural(sin_total, 'artículo marcado', 'artículos marcados')} sin total pagado.")
    actualizar_ref = st.checkbox(
        "Actualizar el precio de referencia de los artículos con el precio por unidad pagado",
        key=f"lc_act_ref_{lid}",
        help="Solo para artículos con total registrado y comprados en su unidad de inventario. "
             "Recalcula el costo de las recetas que los usan.")
    if any(it["cantidad"] <= 0 for it in items):
        st.warning("Hay artículos marcados con cantidad 0: escribe la cantidad antes de cerrar.")
    sup_id = selector_supermercado(sup_key, activos, len(items))
    for it in items:
        it["supermercado_id"] = sup_id
    marcados = {it["detalle_id"] for it in items}
    cuenta_id, subcategoria_id, repartir, tarjeta, sale, valido = selector_pago(
        lid, **pago, valor=costo, version=f"{num(lista.ListaCompraTotal):.0f}_{len(lista.detalles)}",
        articulos=[d.articulo for d in lista.detalles if d.ListaCompraDetalleId in marcados])
    if repartir and items:
        vista_reparto(lista, costo, pago, subcategoria_id, items)
    if items and not costo and cuenta_id is not None:
        st.warning("El costo real está en $ 0: la compra se guardará sin registrar ningún gasto. Escribe cuánto pagaste "
                   "en **Costo real de la compra**.")
    faltan = len(lista.detalles) - len(items)
    datos = (lid, costo, items, actualizar_ref, cuenta_id, subcategoria_id, repartir, tarjeta, sale)
    if not items:
        st.caption(":material/info: Para terminar la compra, marca lo que compraste.")
    with st.container(key=f"lc_cierre_{lid}"):
        b1, b2, b3 = st.columns([3, 2, 1]) if items and faltan else (*st.columns([3, 1]), None)
    if items and faltan:
        # Compra parcial: lo marcado pasa a una lista comprada y esta sigue pendiente con lo que falta.
        if b1.button(f":material/check_circle: Comprar marcados ({len(items)})", type="primary", width="stretch",
                     disabled=not valido, key=f"lc_parcial_{lid}",
                     help=f"Registra la compra de lo marcado. Los {faltan} artículos sin marcar siguen en esta lista "
                          "para comprarlos después."):
            cerrar_compra(*datos, parcial=True)
        with b2.popover(":material/done_all: Cerrar toda la lista", width="stretch"):
            st.write(f"Se registra la compra de lo marcado y la lista se cierra: "
                     f"**{plural(faltan, 'artículo')} sin marcar {'queda' if faltan == 1 else 'quedan'} como no "
                     f"{'comprado' if faltan == 1 else 'comprados'}**.")
            if st.button(":material/check_circle: Cerrar toda la lista", type="primary", disabled=not valido,
                         key=f"lc_cerrar_{lid}"):
                cerrar_compra(*datos)
        borrar = b3
    else:
        if b1.button(":material/check_circle: Terminar compra", type="primary", width="stretch",
                     disabled=not items or not valido, key=f"lc_cerrar_{lid}"):
            cerrar_compra(*datos)
        borrar = b2
    with borrar.popover(":material/delete: Eliminar lista", width="stretch"):
        st.write("¿Eliminar esta lista pendiente?")
        if st.button(":material/delete: Eliminar", type="primary", key=f"lc_del_{lid}"):
            ejecutar(svc.eliminar_lista_compra, familia_id(), lid, ok="Lista eliminada.")
    guardar_marcas(lista, leidas)
    anotar_uso()  # marcar no recarga la página: sin esto, una compra larga no contaría como tiempo en la app
    if ver_recetas:
        ventana_recetas(*ver_recetas, con_rango)


def asentar_gasto(lista, pago: dict) -> None:
    """Para una lista comprada sin gasto en Finanzas (nunca se asentó o se anuló): permite registrarlo."""
    lid = lista.ListaCompraId
    if not pago["cuentas"]:
        st.caption("Crea una cuenta en Finanzas para poder registrar este gasto.")
        return
    with st.expander(":material/payments: Registrar este gasto en Finanzas"):
        st.caption(f"Registra el costo real ({moneda(lista.ListaCompraCostoReal)}) como **Gasto** con la fecha "
                   "de la compra y lo enlaza a esta lista.")
        cuenta_id, subcategoria_id, repartir, tarjeta, sale, valido = selector_pago(
            lid, **pago, cierre=False, valor=num(lista.ListaCompraCostoReal),
            articulos=[d.articulo for d in lista.detalles if d.ListaCompraDetalleComprado])
        if repartir:
            vista_reparto(lista, lista.ListaCompraCostoReal, pago, subcategoria_id)
        if st.button("Registrar gasto", type="primary", key=f"lc_asentar_{lid}", disabled=not valido):
            with SessionLocal() as db:
                try:
                    svc.asentar_gasto_lista(db, familia_id(), lid, cuenta_id, subcategoria_id,
                                            usuario_id=usuario_id(), repartir_por_pasillo=repartir,
                                            tarjeta=tarjeta, monto_cuenta=sale)
                    cuenta = svc.obtener_cuenta(db, familia_id(), cuenta_id)
                    resumen = texto_gastos(svc.movimientos_lista(db, lid))
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            flash(f":material/payments: Gasto registrado en Finanzas en **{cuenta.CuentaNombre}**:\n\n" + resumen)
            st.rerun()


def anular_compra(lista, origen) -> None:
    """Popover para deshacer la compra de una lista comprada (stock, gastos y, si fue parcial, vuelta al origen)."""
    lid = lista.ListaCompraId
    with st.popover(":material/block: Anular compra"):
        destino = (f"los artículos vuelven a la lista pendiente **{escape(origen.ListaCompraNombre)}** y esta compra "
                   "parcial desaparece" if origen is not None else "la lista vuelve a quedar **pendiente** con sus "
                   "artículos sin marcar")
        st.markdown(f"Se descuenta del stock lo comprado, se anulan sus gastos en Finanzas (vuelve el saldo o el "
                    f"cupo) y {destino}. Los precios de referencia que hayas actualizado no cambian.")
        if st.button(":material/block: Anular compra", type="primary", key=f"lc_anular_{lid}"):
            with SessionLocal() as db:
                try:
                    res = svc.anular_compra_lista(db, familia_id(), lid)
                except svc.ServiceError as e:
                    st.error(str(e))
                    return
            st.session_state["lc_lista_ir"] = res.lista_id
            txt = ("Compra parcial anulada: sus artículos volvieron a la lista pendiente." if res.a_origen
                   else "Compra anulada: la lista volvió a quedar pendiente.")
            if res.gastos:
                txt += f" Se anularon {plural(res.gastos, 'gasto')} en Finanzas."
            if res.stock_insuficiente:
                txt += (" Stock en 0 (ya se había usado parte de lo comprado): "
                        + ", ".join(res.stock_insuficiente) + ".")
            flash(txt)
            st.rerun()


def detalle_lista_comprada(lista, anteriores: dict, pago: dict, recetas: dict, supers: list,
                           gastos: list, origen=None) -> None:
    con_rango = lista.ListaCompraFechaDesde is not None
    with st.container(key=f"lc_hist_met_{lista.ListaCompraId}"):
        c = st.columns(3)
    c[0].metric("Costo estimado", moneda(lista.ListaCompraTotal))
    c[1].metric("Costo real", moneda(lista.ListaCompraCostoReal))
    fecha = lista.ListaCompraFechaCompra
    c[2].metric("Fecha de compra", fecha.strftime("%d/%m/%Y %H:%M") if fecha else "—")
    if gastos:
        st.caption(f":material/payments: Gasto registrado en Finanzas en {gastos[0].cuenta.CuentaNombre}:")
        st.markdown(texto_gastos(gastos))
    else:
        st.caption("Esta compra no tiene un gasto registrado en Finanzas.")
        if num(lista.ListaCompraCostoReal) > 0 and not en_lectura():
            asentar_gasto(lista, pago)
    if not en_lectura():
        anular_compra(lista, origen)
    agrupar = toggle_agrupar(lista.ListaCompraId)
    compartir_lista(lista, agrupar)
    if not en_lectura():
        editar_supermercados_lista(lista, supers)
    with st.container(key="lc_comprada"):  # styles.py: sin tarjeta propia dentro de esta
        filas_lista_comprada(lista, anteriores, recetas, {x.SupermercadoId: x.SupermercadoNombre for x in supers}, agrupar)


@st.fragment
def filas_lista_comprada(lista, anteriores: dict, recetas: dict, supers: dict[int, str], agrupar: bool) -> None:
    """Artículos de una lista comprada por pasillo. Es un fragmento para abrir y plegar sin consultar la BD: al repetirse
    la sesión ya está cerrada, no usar relaciones que no se hayan cargado antes."""
    con_rango = lista.ListaCompraFechaDesde is not None

    def cuantos(dets: list) -> str:
        n = sum(1 for d in dets if d.ListaCompraDetalleComprado)
        return plural(n, "comprado") if n == len(dets) else f"{n} de {plural(len(dets), 'comprado')}"

    cuerpo = st.container(key=f"lc_hist_tabla_{lista.ListaCompraId}")
    for _, dets, abierto in pasillos_plegables(cuerpo, lista.ListaCompraId,
                                               agrupar_por_pasillo(lista.detalles, agrupar), cuantos):
        for det in dets if abierto else ():
            a = det.articulo
            unidad = det.ListaCompraDetalleUnidad or a.ArticuloUnidad
            with cuerpo.container(key=f"lc_hist_row_{det.ListaCompraDetalleId}"):
                fila, col_rec = st.columns([12, 1], vertical_alignment="center")
            boton_recetas(col_rec, a, recetas.get(a.ArticuloId, []), con_rango)
            if det.ListaCompraDetalleComprado:
                precio = ""
                if det.ListaCompraDetallePrecio is not None:
                    pu = Decimal(det.ListaCompraDetallePrecio)
                    total = pu * Decimal(det.ListaCompraDetalleCantidadComprada or 0)
                    precio = f" · {moneda(total)} ({moneda_unitaria(pu)}/{escape(unidad)})"
                    previo = anteriores.get(a.ArticuloId)
                    if previo is not None and previo.unidad == unidad:
                        fecha = previo.fecha.strftime("%d/%m/%Y") if previo.fecha else "anterior"
                        var = texto_variacion(svc.variacion_precio(pu, previo.precio_unitario),
                                              f"compra del {fecha} ({moneda_unitaria(previo.precio_unitario)})")
                        precio += f" · {var}"
                lugar = f" · en {escape(supers[det.SupermercadoId])}" if det.SupermercadoId in supers else ""
                fila.markdown(f":material/check_circle: **{escape(a.ArticuloNombre)}** — "
                            f"{svc.fmt_cantidad(det.ListaCompraDetalleCantidadComprada)} {escape(unidad)} "
                            f"<small>(sugerido {svc.fmt_cantidad(det.ListaCompraDetalleCantidad)}){lugar}{precio}</small>",
                            unsafe_allow_html=True)
            else:
                fila.markdown(f":material/radio_button_unchecked: ~~{escape(a.ArticuloNombre)}~~ — no comprado")


def editar_supermercados_lista(lista, supers: list) -> None:
    """En una lista comprada: dónde se compró cada artículo (para anotarlo en compras pasadas o corregirlo)."""
    comprados = sorted((d for d in lista.detalles if d.ListaCompraDetalleComprado),
                       key=lambda d: svc.clave_alfabetica(d.articulo.ArticuloNombre))
    if not supers or not comprados:
        return
    lid = lista.ListaCompraId
    sin = "Sin indicar"
    por_nombre = {x.SupermercadoNombre: x.SupermercadoId for x in supers}
    activos = [x.SupermercadoNombre for x in supers if x.SupermercadoEstado == "A"]
    with st.expander(":material/storefront: Supermercado de cada artículo"):
        st.caption("Anota o corrige dónde compraste cada artículo: sus precios entran en la comparación por "
                   "supermercado.")
        filas = [{"Artículo": d.articulo.ArticuloNombre,
                  "Supermercado": d.supermercado.SupermercadoNombre if d.supermercado else sin} for d in comprados]
        opciones = list(dict.fromkeys([sin, *activos, *(f["Supermercado"] for f in filas)]))
        c = st.columns([3, 2], vertical_alignment="bottom")
        todos = c[0].selectbox("Poner todos en", [None, *activos], format_func=lambda n: "—" if n is None else n,
                               key=f"lc_hist_sup_todos_{lid}", placeholder="—")
        if todos:
            filas = [{**f, "Supermercado": todos} for f in filas]
        # La firma de los ids y de la opción "todos" va en la clave: si cambian, la tabla se recrea.
        editado = st.data_editor(
            filas, hide_index=True, width="stretch", disabled=["Artículo"],
            key=f"lc_hist_sup_{lid}_{todos}_{firma_filas([d.ListaCompraDetalleId for d in comprados])}",
            column_config={"Supermercado": st.column_config.SelectboxColumn("Supermercado", options=opciones,
                                                                            required=True)})
        cambios = {d.ListaCompraDetalleId: por_nombre.get(f["Supermercado"])
                   for d, f in zip(comprados, editado)
                   if (d.supermercado.SupermercadoNombre if d.supermercado else sin) != f["Supermercado"]}
        if c[1].button(":material/save: Guardar supermercados", type="primary", width="stretch",
                       disabled=not cambios, key=f"lc_hist_sup_guardar_{lid}"):
            ejecutar(svc.asignar_supermercados_lista, familia_id(), lid, cambios,
                     ok=f"Supermercado actualizado en {plural(len(cambios), 'artículo')}.")


def comparar_supermercados(lista, precios_sup: dict) -> None:
    """Tabla con el último precio por unidad de cada artículo de la lista en cada supermercado."""
    dets = sorted(lista.detalles, key=lambda d: svc.clave_alfabetica(d.articulo.ArticuloNombre))
    filas_precios = []
    for d in dets:
        unidad = d.ListaCompraDetalleUnidad or d.articulo.ArticuloUnidad
        precios = [p for p in precios_sup.get(d.ArticuloId, []) if p.unidad == unidad]
        if precios:
            filas_precios.append((d.articulo.ArticuloNombre, unidad, precios))
    if not filas_precios:
        return
    nombres = sorted({p.supermercado for _, _, ps in filas_precios for p in ps}, key=str.casefold)
    with st.expander(":material/storefront: Comparar precios por supermercado"):
        st.caption("Último precio por unidad pagado en cada supermercado (solo compras con total pagado y "
                   "supermercado anotados). ★ = el más barato.")
        ganador: dict[str, int] = {}
        filas = []
        for nombre, unidad, precios in filas_precios:
            barato = precios[0]
            if len(precios) > 1:
                ganador[barato.supermercado] = ganador.get(barato.supermercado, 0) + 1
            por_sup = {p.supermercado: p for p in precios}
            fila = {"Artículo": f"{nombre} ({unidad})"}
            for n in nombres:
                p = por_sup.get(n)
                fila[n] = ("" if p is None else
                           f"{'★ ' if p is barato and len(precios) > 1 else ''}{moneda_unitaria(p.precio_unitario)}")
            filas.append(fila)
        st.dataframe(filas, hide_index=True, width="stretch")
        if ganador:
            st.caption("Más barato en: " + " · ".join(f"{n} {plural(c, 'artículo')}"
                                                      for n, c in sorted(ganador.items(), key=lambda x: -x[1])))


def vista_previa_lista(previa, todas: bool, frecuencia: str) -> None:
    """Resumen de lo que entrará en la lista antes de generarla."""
    if previa.incluidos == 0:
        if previa.otra_frecuencia:
            st.caption(f"Ningún artículo de compra {frecuencia} hace falta en ese rango: la lista quedaría vacía.")
        elif not previa.hay_menus:
            st.caption("No hay comidas pendientes en ese rango ni artículos bajo el stock mínimo o marcados: "
                       "la lista quedaría vacía.")
        else:
            st.caption("El stock actual cubre el menú del rango: la lista quedaría vacía.")
    else:
        partes = [f"{previa.por_menu} por el menú y el stock mínimo"] if previa.por_menu else []
        if previa.marcados:
            partes.append(f"{plural(previa.marcados, 'marcado')}")
        st.markdown(f"**Se {'incluirá' if previa.incluidos == 1 else 'incluirán'} {plural(previa.incluidos, 'artículo')}**"
                    + (f" <small>({' · '.join(partes)})</small>" if partes else ""), unsafe_allow_html=True)
    if previa.otra_frecuencia:
        n = len(previa.otra_frecuencia)
        verbo = ("También " if previa.incluidos else "Sí ") + ("hace" if n == 1 else "hacen")
        nombres = ", ".join(previa.otra_frecuencia[:6]) + ("…" if n > 6 else "")
        st.caption(f":orange[:material/warning:] {verbo} falta {plural(n, 'artículo')} que no "
                   f"{'es' if n == 1 else 'son'} de compra {frecuencia} ({nombres}). Elige **Todas** en «Tipo de lista» "
                   f"para {'incluirlo' if n == 1 else 'incluirlos'}.")
    if previa.manuales:
        nombres = ", ".join(previa.manuales[:6]) + ("…" if len(previa.manuales) > 6 else "")
        st.caption(f":material/shopping_cart: {len(previa.manuales)} sin inventario quedan fuera ({nombres}): si se acabaron, "
                   "usa «Agregar artículo».")
    st.caption(("Todas las frecuencias" if todas else f"Solo artículos de compra {frecuencia}")
               + ". Cantidad = lo que pide el menú + stock mínimo − stock actual.")


# Ventanas corredizas (como en Artículos y Despensa, el Recetario y el Planificador): st.dialog con
# position="right", panel a todo el alto que entra desde la derecha. Leen con `sesion_ventana()` porque se
# vuelven a ejecutar solas al cambiar sus campos; al guardar, ejecutar() recarga la página y la ventana se
# cierra. styles.py les pone fondo blanco por el contenedor st-key-lc_drawer_*.

@st.dialog("Crear lista desde el menú", width="medium", position="right", icon=":material/add:")
def ventana_generar() -> None:
    hoy = reloj.hoy()
    with st.container(key="lc_drawer_generar"), sesion_ventana() as db:
        activos = [v.articulo for v in svc.listar_articulos(db, familia_id())]  # marcados y bajo el mínimo salen de aquí
        marcados = svc.listar_por_comprar(db, familia_id(), activos=activos)
        # Tipo de lista = frecuencia de compra del artículo. Fuera de un form para que al cambiarlo se
        # ajuste el rango sugerido: 7 días semanal, 15 quincenal, 30 mensual.
        todas = "*"
        tipo = st.radio("Tipo de lista", [*svc.FRECUENCIAS, todas], horizontal=True, key="lc_tipo",
                        format_func=lambda c: "Todas" if c == todas else nombre_frecuencia(c))
        dias = svc.FRECUENCIAS[tipo][1] - 1 if tipo in svc.FRECUENCIAS else 6
        # Sin st.form: la vista previa de lo que entra en la lista se actualiza al cambiar cada campo.
        rango = st.date_input("Rango del menú", value=(hoy, hoy + timedelta(days=dias)),
                              format="DD/MM/YYYY", key=f"lc_rango_{tipo}")
        c = st.columns(2)
        m_desde = c[0].selectbox("Desde el momento (1.er día)", MOMENTOS_DIA, format_func=nombre_momento_dia,
                                 key="lc_m_desde",
                                 help="Ej: si compras el domingo por la tarde, empieza en la cena del domingo.")
        m_hasta = c[1].selectbox("Hasta el momento (último día)", MOMENTOS_DIA, format_func=nombre_momento_dia,
                                 key="lc_m_hasta", help="Ej: hasta el almuerzo del domingo siguiente.")
        incluir_marcados = st.checkbox(f"Incluir los artículos marcados para comprar ({len(marcados)})",
                                       value=True, disabled=not marcados, key="lc_incluir_marcados")
        n = st.session_state.get("lc_nonce", 0)
        nombre = st.text_input("Nombre (opcional)", placeholder="Se genera automáticamente", key=f"lc_nombre_{n}")
        rango_ok = isinstance(rango, (tuple, list)) and len(rango) == 2
        previa = None
        if rango_ok:
            try:
                previa = svc.previsualizar_lista_compra(db, familia_id(), rango[0], rango[1],
                                                        frecuencia=None if tipo == todas else tipo,
                                                        momento_desde=m_desde or None, momento_hasta=m_hasta or None,
                                                        incluir_marcados=incluir_marcados and bool(marcados),
                                                        activos=activos)
            except svc.ServiceError as e:
                st.error(str(e))
        if not rango_ok:
            st.caption("Selecciona la fecha inicial y la final del rango.")
        elif previa is not None:
            vista_previa_lista(previa, tipo == todas, nombre_frecuencia(tipo).lower() if tipo != todas else "")
        if st.button("Crear lista", type="primary", key="lc_generar",
                     disabled=previa is None or previa.incluidos == 0) and previa is not None:
            st.session_state["lc_nonce"] = n + 1
            ejecutar(svc.generar_lista_compra, familia_id(), rango[0], rango[1], nombre=nombre,
                     usuario_id=usuario_id(), frecuencia=None if tipo == todas else tipo,
                     momento_desde=m_desde or None, momento_hasta=m_hasta or None,
                     incluir_marcados=incluir_marcados, ok="Lista de compras generada.")


@st.dialog("Agregar artículo manualmente", width="medium", position="right", icon=":material/edit_note:")
def ventana_agregar() -> None:
    with st.container(key="lc_drawer_agregar"), sesion_ventana() as db:
        st.caption("Para lo que se te acabó, por ejemplo: 1 bolsa de arroz.")
        articulos = [v.articulo for v in svc.listar_articulos(db, familia_id())]
        pendientes = svc.listar_listas_compra(db, familia_id(), estado="P")
        form_agregar_compra("listas", articulos, pendientes)


@st.dialog("Supermercados", width="medium", position="right", icon=":material/storefront:")
def ventana_supermercados() -> None:
    with st.container(key="lc_drawer_supermercados"), sesion_ventana() as db:
        st.caption("Anota dónde compras. Al cerrar una lista eliges en qué supermercado compraste cada artículo, y "
                   "así se comparan sus precios.")
        n = st.session_state.get("lc_sup_nonce", 0)
        with st.container(horizontal=True, vertical_alignment="bottom"):
            nombre = st.text_input("Nuevo supermercado", placeholder="Ej: Éxito, D1, Plaza de mercado",
                                   key=f"lc_sup_nuevo_{n}", max_chars=svc.SUPERMERCADO_NOMBRE_MAX)
            if st.button(":material/add: Agregar", type="primary", key="lc_sup_agregar", disabled=not nombre.strip()):
                st.session_state["lc_sup_nonce"] = n + 1
                ejecutar(svc.crear_supermercado, familia_id(), nombre, ok=f"Supermercado '{nombre.strip()}' agregado.")
        supers = svc.listar_supermercados(db, familia_id(), incluir_inactivos=True)
        if not supers:
            st.info("Aún no hay supermercados.")
            return
        n_compras = svc.compras_por_supermercado(db, familia_id())
        for sup in supers:
            sid = sup.SupermercadoId
            activo = sup.SupermercadoEstado == "A"
            compras = n_compras.get(sid, 0)
            with st.container(border=True):
                with st.container(horizontal=True, vertical_alignment="bottom"):
                    nuevo = st.text_input("Nombre", value=sup.SupermercadoNombre, key=f"lc_sup_nom_{sid}",
                                          max_chars=svc.SUPERMERCADO_NOMBRE_MAX, label_visibility="collapsed")
                    if st.button(":material/save: Guardar", key=f"lc_sup_guardar_{sid}",
                                 disabled=nuevo.strip() == sup.SupermercadoNombre or not nuevo.strip()):
                        ejecutar(svc.actualizar_supermercado, familia_id(), sid, nombre=nuevo,
                                 ok=f"Supermercado renombrado a '{nuevo.strip()}'.")
                    if not activo:
                        if st.button(":material/refresh: Reactivar", key=f"lc_sup_activar_{sid}"):
                            ejecutar(svc.actualizar_supermercado, familia_id(), sid, activo=True,
                                     ok=f"'{sup.SupermercadoNombre}' reactivado.")
                    elif compras:
                        if st.button(":material/block: Desactivar", key=f"lc_sup_quitar_{sid}",
                                     help="Deja de ofrecerse al comprar; su historial de precios se conserva."):
                            ejecutar(svc.eliminar_supermercado, familia_id(), sid,
                                     ok=f"'{sup.SupermercadoNombre}' desactivado (su historial se conserva).")
                    elif st.button(":material/delete: Eliminar", key=f"lc_sup_quitar_{sid}"):
                        ejecutar(svc.eliminar_supermercado, familia_id(), sid,
                                 ok=f"'{sup.SupermercadoNombre}' eliminado.")
                st.caption(("" if activo else "Inactivo · ")
                           + (plural(compras, "artículo comprado", "artículos comprados") if compras else "Sin compras registradas"))


@st.fragment
def encabezado_compras(hay_articulos: bool) -> None:
    """Título a la izquierda y, a la derecha, "Lista del menú", "Marcar faltantes" y "Agregar artículo", que
    abren su ventana corrediza. Es un fragmento: abrir una ventana no vuelve a cargar la lista de detrás; lo que
    guarda recarga la página completa (`st.rerun()`)."""
    recargar_si_pedido()
    with st.container(key="lc_encabezado"):
        c = st.columns([3, 2], vertical_alignment="center")
    with c[0]:
        styles.render_page_header("Listas de Compras", "Genera la lista desde el menú, compra y actualiza el stock")
    if en_lectura():
        return
    sin_art = None if hay_articulos else "Primero crea artículos en 'Artículos y Despensa'."
    with c[1], st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        generar = st.button(":material/add: Lista del menú", type="primary", key="lc_btn_generar",
                            help="Lista semanal, quincenal o mensual a partir del menú y el stock")
        marcar = st.button(":material/checklist: Marcar faltantes", key="lc_btn_marcar", disabled=not hay_articulos,
                           help=sin_art or "Recorre los artículos y marca lo que falta para la próxima lista")
        agregar = st.button(":material/edit_note: Agregar artículo", key="lc_btn_agregar", disabled=not hay_articulos,
                            help=sin_art or "Agrega a mano lo que se te acabó a una lista")
        supers = st.button(":material/storefront: Supermercados", key="lc_btn_supermercados",
                           help="Dónde compras: para anotar en qué supermercado compraste cada artículo y comparar "
                                "precios")
    if generar:
        ventana_generar()
    elif marcar:
        dialogo_marcar()
    elif agregar:
        ventana_agregar()
    elif supers:
        ventana_supermercados()


def render(db) -> None:
    articulos = [v.articulo for v in svc.listar_articulos(db, familia_id())]
    with st.container(key="lc_zona_encabezado"):  # styles.py: el contenedor del fragmento, sin aspecto de tarjeta
        encabezado_compras(bool(articulos))
    mostrar_flash()

    marcados = svc.listar_por_comprar(db, familia_id(), activos=articulos)
    listas = svc.listar_listas_compra(db, familia_id())
    panel_marcados(marcados, plegado=any(l.ListaEstado == "P" for l in listas))
    descartar_marcas(listas)

    if not listas:
        st.info("Aún no hay listas de compras." if en_lectura() else
                "Aún no hay listas de compras. Crea una con «Lista del menú» o agrega un artículo con "
                "«Agregar artículo», arriba.")
        return
    por_id = {l.ListaCompraId: l for l in listas}
    with st.container(border=True):
        # selector_id: el texto lleva el estado y el número de ítems, que cambian al agregar o comprar. Una
        # lista nueva (generada o creada al agregar un artículo) se muestra de una vez.
        ir = st.session_state.pop("lc_lista_ir", None)  # tras anular una compra: la lista que quedó pendiente
        if ir in por_id:
            st.session_state["lc_lista"] = st.session_state["lc_lista__ultimo"] = ir
            st.session_state["lc_lista__ids"] = list(por_id)
        sel = selector_id("Lista", list(por_id), lambda i: etiqueta_lista(por_id[i]), "lc_lista",
                          ir_a_nuevas=True)
        lista = por_id[sel]
        # Corto, para que en el teléfono quepa en una línea.
        if lista.ListaCompraFechaDesde and lista.ListaCompraFechaHasta:
            datos = (f"Menú del {lista.ListaCompraFechaDesde.strftime('%d/%m')} "
                     f"al {lista.ListaCompraFechaHasta.strftime('%d/%m/%Y')}")
        else:
            datos = f"Creada el {lista.ListaCompraFecha.strftime('%d/%m/%Y')}"
        st.caption(datos + (f" · estimado {moneda(lista.ListaCompraTotal)}" if lista.ListaCompraTotal else ""))

        art_ids = [d.ArticuloId for d in lista.detalles]
        recetas = svc.recetas_por_articulo_lista(db, familia_id(), lista)
        supers = svc.listar_supermercados(db, familia_id(), incluir_inactivos=True)
        # Con las listas (todas, con sus detalles) y los supermercados ya cargados, los precios no consultan la base.
        precios_sup = svc.precios_por_supermercado(listas, art_ids)
        if lista.ListaEstado == "P":
            cargar_marcas(lista)
            boton_agregar_marcados(lista, marcados)
            ultimos, pago = svc.ultimos_precios_pagados(listas, art_ids), datos_pago(db)
            with st.container(key="lc_pendiente"):  # styles.py: sin tarjeta propia dentro de esta
                detalle_lista_pendiente(lista, ultimos, pago, recetas, supers, precios_sup, solo_lectura(db))
        else:
            detalle_lista_comprada(lista, svc.ultimos_precios_pagados(listas, art_ids, antes_de=lista),
                                   datos_pago(db), recetas, supers, svc.movimientos_lista(db, lista.ListaCompraId),
                                   svc.origen_pendiente(db, lista))
        comparar_supermercados(lista, precios_sup)
