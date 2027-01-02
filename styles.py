"""Sistema de Diseño UI de HomeThinks (estética Paper Card).

Uso en app.py:
    import styles
    styles.apply_custom_styles()              # una vez por ejecución, tras st.set_page_config
    with st.sidebar:
        styles.render_sidebar_brand()
        ...st.radio de navegación...
        styles.render_sidebar_profile("AD", "Administrador", "Hogar Principal")
    styles.render_page_header("Inventario", "Control de artículos del hogar")
"""
from base64 import b64encode
from html import escape
from pathlib import Path

import streamlit as st

# Paleta oficial (ver .claude/rules/interfaz.md > Colores). Ningún color fuera de esta lista.
SLATE_CHARCOAL = "#1E293B"   # Azul principal
SLATE_LIGHT = "#334155"      # Azul claro principal
PURE_WHITE = "#FFFFFF"       # Blanco
ANTIQUE_WHITE = "#F8F7F4"    # Fondo
BORDE = "#E2E8F0"            # Bordes
MUTED_GOLD = "#BFA181"       # Dorado
SUBTITULO = "#64748B"        # Texto secundario
STEEL_MIST = "#94A3B8"       # Azul texto
VERDE = "#15803D"
ROJO = "#BE123C"
AMARILLO = "#B45309"
AZUL = "#0369A1"
# Colores que se pueden elegir para una nota o evento del calendario (views/calendario.py), en este orden.
# "" = según el tipo (azul los eventos, dorado las notas). Su muestra se dibuja con CSS (_css_colores_calendario).
COLORES_CALENDARIO = (
    ("", "Según el tipo"),
    (AZUL, "Azul"),
    (MUTED_GOLD, "Dorado"),
    (VERDE, "Verde"),
    (ROJO, "Rojo"),
    (AMARILLO, "Ámbar"),
    (SLATE_CHARCOAL, "Azul oscuro"),
    (SUBTITULO, "Gris"),
)
# Derivados (alias de la paleta, se conservan por compatibilidad)
SIDEBAR_TEXTO = BORDE
INPUT_FONDO = ANTIQUE_WHITE

_ASSETS = Path(__file__).resolve().parent / "assets"
FAVICON = str(_ASSETS / "favicon.png")  # logo azul sobre disco blanco: se distingue en pestañas claras y oscuras
# Logo blanco con fondo transparente, para fondos oscuros: menú lateral y círculo del inicio de sesión.
LOGO_BLANCO = b64encode((_ASSETS / "logo_blanco.png").read_bytes()).decode()
# Ilustración de las pantallas de acceso (izquierda de la tarjeta; fondo en el móvil).
LOGIN_ARTE = b64encode((_ASSETS / "login_hogar.jpg").read_bytes()).decode()

# CSS crudo (sin <style>). No es f-string: las llaves son literales.
# apply_custom_styles() lo compacta antes de inyectarlo.
# No escribir etiquetas HTML (p. ej. "<script>", "<div>") ni siquiera en comentarios: st.html deja de tratar
# el bloque como solo-estilos y la página se queda sin todo este CSS.
_RAW_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600&family=Playfair+Display:wght@500;700&display=swap');

:root {
  --slate-charcoal: #1E293B;
  --slate-light: #334155;
  --antique-white: #F8F7F4;
  --pure-white: #FFFFFF;
  --muted-gold: #BFA181;
  --steel-mist: #94A3B8;
  --border: #E2E8F0;
  --input-bg: #F8F7F4;
  --sidebar-text: #E2E8F0;
  --sidebar-hover: #334155;
  --marco: 12px;         /* borde azul alrededor de la hoja de contenido (sin él en el inicio de sesión) */
  --fuera-hoja: calc(2 * var(--marco));  /* alto de la ventana que no es hoja */
  --ancho-menu: 272px;
  --ancho-tira: 72px;    /* menú contraído */
  --label-color: rgba(30, 41, 59, 0.7);  /* 0.7 ≈ 5.3:1 sobre blanco (WCAG AA para texto pequeño) */
  --card-shadow: 0 4px 20px rgba(0, 0, 0, 0.05);
  --card-border: 1px solid #E2E8F0;
  --subtitle-color: #64748B;
  --green: #15803D;
  --red: #BE123C;
  --yellow: #B45309;
  --blue: #0369A1;
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);  /* respuesta inmediata al presionar */
  --ease-hoja: cubic-bezier(0.645, 0.045, 0.355, 1);  /* recorrido en pantalla: el paso de hoja */
  /* Paso de hoja: crece con la ventana. Con un valor fijo, en una hoja muy ancha el borde se acerca tanto a la cámara
     que nunca entra en la pantalla, y se ve un acercamiento en vez de una hoja que pasa. */
  --ht-perspectiva: max(2400px, 240vw);
}

/* ---------- Chrome de Streamlit oculto (sin tocar el control del sidebar) ---------- */
#MainMenu,
footer,
[data-testid="stMainMenu"],
[data-testid="stDecoration"],
[data-testid="stAppDeployButton"],
[data-testid="stDeployButton"] {
  display: none !important;
}
/* st.html que solo trae un script (ajuste de expanders, cerrar_sidebar_movil): mide 0 px pero sumaría
   el espacio entre elementos (16 px); el script se ejecuta igual aunque su contenedor no se muestre. */
[data-testid="stElementContainer"]:has(> [data-testid="stHtml"] > script:only-child) {
  display: none;
}
/* Fondo sólido: el contenido (y la cabecera fija de la Despensa) pasa por debajo sin transparentarse */
[data-testid="stHeader"] {
  background: var(--antique-white);
}
/* El botón para reabrir el sidebar colapsado siempre visible */
[data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapsedControl"],
[data-testid="collapsedControl"] {
  display: flex !important;
  visibility: visible !important;
  opacity: 1 !important;
  z-index: 1000;
}
[data-testid="stExpandSidebarButton"] svg,
[data-testid="stSidebarCollapsedControl"] svg,
[data-testid="collapsedControl"] svg {
  color: var(--slate-charcoal) !important;
  fill: var(--slate-charcoal);
}

/* ---------- Base y tipografía ---------- */
html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
  background-color: var(--antique-white);
  font-family: 'Inter', sans-serif;
  color: var(--slate-charcoal);
}
.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button, .stApp select {
  font-family: 'Inter', sans-serif;
}
/* Popups (st.dialog): Streamlit los dibuja fuera de .stApp, así que no heredan las reglas de arriba */
[role="dialog"], [role="dialog"] p, [role="dialog"] li, [role="dialog"] label, [role="dialog"] input,
[role="dialog"] textarea, [role="dialog"] button, [role="dialog"] select,
[role="dialog"] h3, [role="dialog"] h4 {
  font-family: 'Inter', sans-serif;
}
[role="dialog"] h2, [role="dialog"] h2 p {
  font-family: 'Playfair Display', serif !important;
  color: var(--slate-charcoal);
  font-weight: 700;
}
.stApp h1, .stApp h2, .ht-brand-title, .ht-page-title {
  font-family: 'Playfair Display', serif !important;
  color: var(--slate-charcoal);
  font-weight: 700;
}

/* ---------- Labels de formularios ---------- */
[data-testid="stWidgetLabel"] p, [data-testid="stWidgetLabel"] label {
  font-size: 0.7rem !important;
  text-transform: uppercase;
  letter-spacing: 1.2px;
  font-weight: 700 !important;
  color: var(--label-color) !important;
}
/* Checkboxes y toggles: su rótulo es una frase que se lee, no un título de campo; va en texto normal */
[data-testid="stCheckbox"] [data-testid="stWidgetLabel"] p {
  font-size: 0.875rem !important;
  text-transform: none;
  letter-spacing: normal;
  font-weight: 500 !important;
  color: var(--slate-charcoal) !important;
}
/* Casilla u opción sin marcar: el borde del tema (#E2E8F0) casi no se ve sobre fondo blanco. Los
   interruptores (role="switch") y el menú lateral no llevan ese borde. */
[data-testid="stCheckbox"] label:not(:has(input:checked)):where(:not(:has(input[role="switch"]))) > span + div,
[data-testid="stMain"] [data-testid="stRadioOption"]:not(:has(input:checked)) > div > div:not([data-testid]),
[role="dialog"] [data-testid="stRadioOption"]:not(:has(input:checked)) > div > div:not([data-testid]) {
  border-color: var(--steel-mist);
}

/* ---------- Paper Cards: st.container(border=True), formularios y expanders ----------
   Streamlit >= 1.5x: st.container(border=True) es un stVerticalBlock hijo de stLayoutWrapper con
   data-test-scroll-behavior (sin clase "border"). Un st.container(key=...) sin borde tiene los mismos
   atributos, por eso se excluyen los contenedores con key (clase st-key-*).
   Los selectores con stVerticalBlockBorderWrapper / [class*="border"] cubren versiones anteriores. */
[data-testid="stMain"] [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"][data-test-scroll-behavior]:not([class*="st-key-"]),
[data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]),
[data-testid="stMain"] [data-testid="stVerticalBlock"][class*="border"],
[data-testid="stForm"],
[data-testid="stExpander"] details {
  background-color: var(--pure-white);
  border-radius: 10px !important;  /* como botones, campos y el ítem activo del menú */
  box-shadow: var(--card-shadow);
  border: var(--card-border) !important;
}
[data-testid="stMain"] [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"][data-test-scroll-behavior]:not([class*="st-key-"]),
[data-testid="stMain"] [data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]),
[data-testid="stMain"] [data-testid="stVerticalBlock"][class*="border"] {
  padding: 1.75rem;
}
[data-testid="stExpander"] details summary p {
  font-weight: 600;
}
/* Los st.fragment (el detalle de una lista, y los encabezados y botones que abren una ventana): su contenedor no lleva
   key y se vería como otra tarjeta. Para uno nuevo, dibujarlo dentro de un contenedor con key ht_frag_*. */
[data-testid="stMain"] :is(.st-key-lc_pendiente, .st-key-lc_comprada, .st-key-lc_zona_encabezado, [class*="st-key-ht_frag_"], [class*="st-key-cta_acc_"], [class*="st-key-bol_row_"]) > [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"][data-test-scroll-behavior]:not([class*="st-key-"]) {
  background-color: transparent;
  border: none !important;
  box-shadow: none;
  padding: 0 !important;  /* también donde una pantalla ajusta el de sus tarjetas en el móvil */
}
/* Una tarjeta dentro de otra no repite sombra */
[data-testid="stExpander"] [data-testid="stForm"],
[data-testid="stVerticalBlock"][data-test-scroll-behavior] [data-testid="stForm"],
[data-testid="stVerticalBlockBorderWrapper"] [data-testid="stForm"],
[data-testid="stVerticalBlock"][class*="border"] [data-testid="stForm"] {
  box-shadow: none;
}

/* ---------- Inputs: texto, número, fecha, área de texto, selectbox y multiselect ----------
   Streamlit >= 1.5x ya no usa data-baseweb en estos controles: el borde está en el *RootElement /
   *Container / *Field de cada widget, o en el [role="group"] de selectbox y multiselect.
   Los selectores data-baseweb cubren versiones anteriores. */
[data-testid="stTextInputRootElement"], [data-testid="stNumberInputContainer"],
[data-testid="stDateInputField"], [data-testid="stTimeInputTimeDisplay"], [data-testid="stTextAreaRootElement"],
[data-testid="stSelectbox"] [role="group"], [data-testid="stMultiSelect"] [role="group"],
[data-baseweb="input"], [data-baseweb="base-input"],
[data-baseweb="textarea"], [data-baseweb="select"] > div {
  background-color: var(--input-bg) !important;
  border: 1px solid var(--steel-mist) !important;
  border-radius: 10px !important;  /* como los botones y el ítem activo del menú */
  transition: border-color 0.15s ease, background-color 0.15s ease;
}
[data-testid="stTextInputRootElement"] input, [data-testid="stNumberInputContainer"] input,
[data-testid="stDateInputField"] input, [data-testid="stTextAreaRootElement"] textarea,
[data-testid="stSelectbox"] [role="group"] input, [data-testid="stMultiSelect"] [role="group"] input,
[data-baseweb="input"] input, [data-baseweb="base-input"] input,
[data-baseweb="textarea"] textarea {
  background-color: transparent !important;
  color: var(--slate-charcoal);
}
[data-testid="stTextInputRootElement"]:focus-within, [data-testid="stNumberInputContainer"]:focus-within,
[data-testid="stDateInputField"]:focus-within, [data-testid="stTimeInputTimeDisplay"]:focus-within,
[data-testid="stTextAreaRootElement"]:focus-within,
[data-testid="stSelectbox"] [role="group"]:focus-within, [data-testid="stMultiSelect"] [role="group"]:focus-within,
[data-baseweb="input"]:focus-within, [data-baseweb="base-input"]:focus-within,
[data-baseweb="textarea"]:focus-within, [data-baseweb="select"] > div:focus-within {
  border-color: var(--slate-charcoal) !important;
  background-color: var(--pure-white) !important;
}
/* number_input y date_input anidan un base-input dentro de input: evita doble borde */
[data-baseweb="input"] [data-baseweb="base-input"] {
  border: none !important;
  background-color: transparent !important;
}

/* ---------- Botones ---------- */
button[kind^="primary"], [data-testid^="stBaseButton-primary"] {
  background-color: var(--slate-charcoal) !important;
  border: 1px solid var(--slate-charcoal) !important;
  color: var(--pure-white) !important;
  border-radius: 10px !important;  /* como el ítem activo del menú y los botones de acción */
  font-weight: 600 !important;
}
button[kind^="primary"] p, [data-testid^="stBaseButton-primary"] p {
  color: var(--pure-white) !important;
  font-weight: 600 !important;
}
/* Hover solo con mouse: en pantallas táctiles el :hover se queda pegado tras tocar */
@media (hover: hover) and (pointer: fine) {
  button[kind^="primary"]:hover:not(:disabled), [data-testid^="stBaseButton-primary"]:hover:not(:disabled) {
    background-color: var(--slate-light) !important;
    border-color: var(--slate-light) !important;
  }
}
button[kind^="secondary"], [data-testid^="stBaseButton-secondary"],
[data-testid="stPopover"] > div > button {
  background-color: transparent !important;
  border: 1px solid var(--steel-mist) !important;
  color: var(--slate-charcoal) !important;
  border-radius: 10px !important;  /* como el ítem activo del menú y el botón principal */
}
@media (hover: hover) and (pointer: fine) {
  button[kind^="secondary"]:hover:not(:disabled),
  [data-testid^="stBaseButton-secondary"]:hover:not(:disabled),
  [data-testid="stPopover"] > div > button:hover {
    border-color: var(--slate-charcoal) !important;
  }
}
/* Color según el ícono de la etiqueta (Streamlit lo dibuja con aria-label="delete icon", etc.). Las listas de
   íconos son ICONOS_ACCION e ICONOS_ELIMINAR, más abajo en este archivo.
   Acción sobre un registro (pagar, registrar, agregar): dorado lleno con texto --slate-charcoal en negrita, como
   el ítem activo del menú; solo en secundarios y popovers.
   Eliminar, anular o quitar: rojo lleno con texto blanco en negrita, igual en secundarios, popovers y el
   primary que confirma (el mismo estilo de «Eliminar receta»). */
:is([data-testid^="stBaseButton-secondary"], [data-testid="stPopoverButton"]):has(%ACCION%) {
  background-color: var(--muted-gold) !important;
  border-color: var(--muted-gold) !important;
  color: var(--slate-charcoal) !important;
  font-weight: 600;
}
:is([data-testid^="stBaseButton-secondary"], [data-testid="stPopoverButton"]):has(%ACCION%) p {
  font-weight: 600;
}
:is([data-testid^="stBaseButton-secondary"], [data-testid="stPopoverButton"]):has(%ELIMINAR%) {
  background-color: var(--red) !important;
  border-color: var(--red) !important;
  color: var(--pure-white) !important;
  font-weight: 600;
}
:is([data-testid^="stBaseButton-secondary"], [data-testid="stPopoverButton"]):has(%ACCION%, %ELIMINAR%) p {
  color: inherit !important;
  font-weight: 600;
}
[data-testid^="stBaseButton-primary"]:has(%ELIMINAR%) {
  background-color: var(--red) !important;
  border-color: var(--red) !important;
}
@media (hover: hover) and (pointer: fine) {
  :is([data-testid^="stBaseButton-secondary"], [data-testid="stPopoverButton"]):has(%ACCION%):hover:not(:disabled) {
    background-color: var(--muted-gold) !important;
    background-image: linear-gradient(rgba(30, 41, 59, 0.12), rgba(30, 41, 59, 0.12)) !important;
    border-color: var(--muted-gold) !important;
  }
  :is([data-testid^="stBaseButton-secondary"], [data-testid^="stBaseButton-primary"], [data-testid="stPopoverButton"]):has(%ELIMINAR%):hover:not(:disabled) {
    background-color: var(--red) !important;
    background-image: linear-gradient(rgba(30, 41, 59, 0.18), rgba(30, 41, 59, 0.18)) !important;
    border-color: var(--red) !important;
  }
}
button:disabled {
  opacity: 0.5;
}

/* ---------- Marco y hoja ----------
   Con sesión iniciada (hay menú lateral) el azul envuelve toda la ventana y el contenido va en una hoja
   redondeada. El inicio de sesión no tiene menú y conserva su fondo claro. */
.stApp:has([data-testid="stSidebar"]),
.stApp:has([data-testid="stSidebar"]) [data-testid="stAppViewContainer"] {
  background-color: var(--slate-charcoal);
}
.stApp:has([data-testid="stSidebar"]) div:has(> [data-testid="stMain"]) {
  box-sizing: border-box;
  padding: var(--marco) var(--marco) var(--marco) 0;
}
.stApp:has([data-testid="stSidebar"]) [data-testid="stMain"] {
  border-radius: 20px;
}
@media screen {
  .stApp:has([data-testid="stSidebar"]) [data-testid="stMain"] {
    height: calc(100dvh - var(--fuera-hoja));
  }
}
.stApp:has([data-testid="stSidebar"]) [data-testid="stHeader"] {
  top: var(--marco);
  right: var(--marco);
  left: 0;
  width: auto;
  border-radius: 20px 20px 0 0;
}
/* Margen a los lados del contenido: crece con el ancho de la hoja (el % es de stMain, así que también cuenta si el
   menú está abierto). Streamlit deja 5rem fijos, que en una ventana mediana quitan mucho espacio. */
@media (min-width: 769px) {
  .stApp:has([data-testid="stSidebar"]) [data-testid="stMainBlockContainer"] {
    padding-left: clamp(1.25rem, calc(11% - 66px), 5rem);
    padding-right: clamp(1.25rem, calc(11% - 66px), 5rem);
  }
}
@media (max-width: 768px) {
  :root {
    --marco: 8px;
    --ancho-menu: 300px;
    --barra: 56px;  /* barra superior: botón del menú, logo y nombre */
    --fuera-hoja: calc(var(--barra) + var(--marco));
  }
  /* Aquí Streamlit pone stMain en absolute, a todo el ancho de la ventana (el menú abierto va encima) */
  .stApp:has([data-testid="stSidebar"]) div:has(> [data-testid="stMain"]) {
    padding: 0;
  }
  .stApp:has([data-testid="stSidebar"]) [data-testid="stMain"] {
    inset: var(--barra) var(--marco) var(--marco);
    width: auto;
  }
  /* La cabecera ya no va sobre la hoja: sin el espacio que Streamlit le reserva arriba */
  .stApp:has([data-testid="stSidebar"]) [data-testid="stMainBlockContainer"] {
    padding-top: 1.5rem;
  }
  /* Barra superior: la cabecera de Streamlit, en el azul del marco. A la izquierda el botón que abre el menú
     y en el centro la marca, dibujada con ::after (el logo es LOGO_BLANCO). */
  .stApp:has([data-testid="stSidebar"]) [data-testid="stHeader"] {
    inset: 0 0 auto 0;
    height: var(--barra);
    min-height: 0;
    border-radius: 0;
    background: var(--slate-charcoal);
  }
  .stApp:has([data-testid="stSidebar"]) [data-testid="stHeader"]::after {
    content: "HOMETHINKS";
    position: absolute;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    padding-left: 44px;
    background: url("data:image/png;base64,%LOGO%") left center / 34px 34px no-repeat;
    color: var(--pure-white);
    font-family: 'Playfair Display', serif;
    font-size: 1.2rem;
    font-weight: 700;
    letter-spacing: 0.5px;
    line-height: 34px;
    white-space: nowrap;
    pointer-events: none;
  }
  [data-testid="stHeader"] [data-testid="stExpandSidebarButton"] {
    position: absolute !important;
    top: calc((var(--barra) - 44px) / 2);
    left: var(--marco);
    width: 44px !important;
    height: 44px !important;
    margin: 0;
    padding: 0 !important;
    align-items: center;
    justify-content: center;
    border: none !important;
    border-radius: 10px !important;
    background: transparent !important;
    box-shadow: none;
  }
  [data-testid="stHeader"] [data-testid="stExpandSidebarButton"]:active {
    background: var(--sidebar-hover) !important;
  }
  [data-testid="stHeader"] [data-testid="stExpandSidebarButton"]:focus-visible {
    outline: 2px solid var(--muted-gold);
    outline-offset: -2px;
  }
  [data-testid="stHeader"] [data-testid="stExpandSidebarButton"] > * {
    display: none !important;
  }
  [data-testid="stHeader"] [data-testid="stExpandSidebarButton"]::before {
    content: "menu";
    font-family: "Material Symbols Rounded";
    font-size: 1.75rem;
    font-weight: 400;
    line-height: 1;
    color: var(--pure-white);
  }
}

/* ---------- Sidebar ---------- */
[data-testid="stSidebar"] {
  background-color: var(--slate-charcoal);
  border: none !important;
  box-shadow: none !important;
}
[data-testid="stSidebar"]:not([data-collapsed="true"]) {
  width: var(--ancho-menu) !important;
  min-width: var(--ancho-menu) !important;
  max-width: var(--ancho-menu) !important;
}
/* Contraído: en pantallas angostas no ocupa espacio; desde 769 px queda la tira de íconos (ver «Tira») */
@media (max-width: 768px) {
  [data-testid="stSidebar"][data-collapsed="true"] {
    width: 0 !important;
    min-width: 0 !important;
    max-width: 0 !important;
    overflow: hidden;
  }
}
/* El ancho es fijo: sin la manija para cambiarlo */
[data-testid="stSidebarResizeHandle"] {
  display: none;
}
[data-testid="stSidebar"] * {
  color: var(--sidebar-text);
}
[data-testid="stSidebar"] hr {
  border-color: var(--sidebar-hover);
}
[data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] {
  display: block !important;
  visibility: visible !important;
  opacity: 1 !important;
}

/* ---------- Sidebar a toda la altura: marca arriba, menú en medio y perfil abajo ----------
   El panel no se desplaza: solo lo hace el menú (sb_menu en app.py), entre la marca y el pie, así el pie
   nunca tapa las opciones de un grupo abierto. min-height: 0 deja que la columna se encoja al alto de la ventana. */
[data-testid="stSidebarContent"] {
  /* No se desplaza: sin espacio reservado a los lados para la barra de scroll */
  scrollbar-gutter: auto !important;
  padding: 0 !important;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
[data-testid="stSidebarUserContent"] {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
  padding: 0 14px;
}
[data-testid="stSidebarUserContent"] > div {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}
[data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] {
  flex: 1;
  gap: 0;
  min-height: 0;
}
[data-testid="stSidebar"] [data-testid="stLayoutWrapper"]:has(> .st-key-sb_menu) {
  flex: 1 1 0;  /* base 0: con auto, el contenedor con scroll se queda en 0 px */
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--sidebar-hover) transparent;
}
.st-key-sb_menu {
  gap: 0 !important;
  padding-bottom: 1rem;
}
/* Pie (perfil, familia activa y cerrar sesión): abajo, debajo del menú */
[data-testid="stSidebar"] [data-testid="stLayoutWrapper"]:has(> .st-key-sb_pie) {
  flex-shrink: 0;
}
.st-key-sb_pie {
  gap: 0 !important;
  padding: 0.6rem 0 var(--marco) 0;
  border-top: 1px solid var(--sidebar-hover);
  background-color: var(--slate-charcoal);
  pointer-events: auto;
}

/* ---------- Marca del sidebar ----------
   Arriba del todo. La franja de Streamlit con el botón de cerrar no ocupa espacio: va encima, a la derecha. */
[data-testid="stSidebarHeader"] {
  position: absolute;
  top: 1.1rem;
  right: 0.5rem;
  z-index: 3;
  width: auto;
  height: auto;
  margin: 0;
  padding: 0;
  background: transparent;
}
[data-testid="stSidebarHeader"] [data-testid="stLogoSpacer"] {
  display: none;
}
[data-testid="stSidebar"] [data-testid="stLayoutWrapper"]:has(> .st-key-sb_marca) {
  flex-shrink: 0;
}
/* Todo el bloque de la marca lleva al Dashboard: el botón «Ir al inicio» lo cubre sin verse */
.st-key-sb_marca {
  position: relative;
  gap: 0 !important;
}
.st-key-sb_logo, .st-key-sb_logo div {
  position: static !important;
}
.stApp .st-key-sb_logo button {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  min-height: 0;
  margin: 0;
  padding: 0;
  border: none;
  border-radius: 10px;
  background: transparent !important;
  transform: none !important;
  cursor: pointer;
}
.st-key-sb_logo button > * {
  opacity: 0;
}
.stApp .st-key-sb_logo button:focus-visible {
  outline: 2px solid var(--muted-gold);
  box-shadow: none;
}
.ht-brand-logo {
  transition: opacity 0.15s var(--ease-out);
}
.st-key-sb_marca [data-testid="stMarkdownContainer"] {
  margin-bottom: 0;  /* el -1rem de Streamlit montaba la primera opción sobre el separador */
}
.st-key-sb_marca:active .ht-brand-logo {
  opacity: 0.75;
}
@media (hover: hover) and (pointer: fine) {
  .st-key-sb_marca:hover .ht-brand-logo {
    opacity: 0.85;
  }
}
[class*="st-key-sb_directo_"] {
  margin-top: 0.35rem;
}
.st-key-sb_directo_inicio {
  margin-top: 0.75rem;
}
.ht-brand {
  background-color: var(--slate-charcoal);
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 1.25rem 0 1rem 0.35rem;
  border-bottom: 1px solid var(--sidebar-hover);
}
.ht-brand-logo {
  width: 46px;
  height: 46px;
  flex-shrink: 0;
}
.ht-brand-title {
  color: var(--pure-white) !important;
  font-size: 1.4rem;
  font-weight: 700;
  letter-spacing: 0.5px;
  white-space: nowrap;
  line-height: 1.15;
  text-transform: uppercase;
}
.ht-brand-sub {
  font-family: 'Inter', sans-serif;
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 2.5px;
  color: var(--muted-gold) !important;
  font-weight: 500;
  margin-top: 0.35rem;
}

/* ---------- Navegación: un st.radio por módulo, como menú de enlaces ----------
   El nombre de cada opción va en negrita de Markdown (strong, _etiqueta_menu en app.py): así el CSS lo separa
   del ícono y, con el menú contraído, lo muestra como tooltip. */
/* Título del grupo: un details propio (render_sidebar_group) que abre y cierra los enlaces de su contenedor sin
   volver a ejecutar la app. El nombre va en strong: con el menú contraído es el tooltip del ícono. */
.ht-nav-group {
  margin-top: 0.35rem;
}
.ht-nav-group summary {
  position: relative;
  display: flex;
  align-items: center;
  gap: 0.7rem;
  min-height: 2.5rem;
  padding: 0.25rem 0.85rem;
  border-radius: 10px;
  color: var(--muted-gold) !important;
  font-size: 0.95rem;
  font-weight: 600;
  cursor: pointer;
  list-style: none;
  user-select: none;
  transition: background-color 0.15s ease;
}
.ht-nav-group summary::-webkit-details-marker {
  display: none;
}
[data-testid="stSidebar"] .ht-nav-group summary strong {
  color: var(--muted-gold);
  font-weight: 600;
}
.ht-nav-group summary span {
  flex: none;
  color: var(--muted-gold) !important;
  font-family: "Material Symbols Rounded";
  font-size: 1.25rem;
  font-weight: 400;
  line-height: 1;
}
.ht-nav-group summary::after {
  content: "expand_more";
  margin-left: auto;
  font-family: "Material Symbols Rounded";
  font-size: 1.2rem;
  font-weight: 400;
  line-height: 1;
  transition: transform 0.18s var(--ease-out);
}
.ht-nav-group[open] summary::after {
  transform: rotate(180deg);
}
.ht-nav-group summary:focus-visible {
  outline: 2px solid var(--muted-gold);
  outline-offset: -2px;
}
@media (hover: hover) and (pointer: fine) {
  .ht-nav-group summary:hover {
    background-color: var(--sidebar-hover);
  }
}
/* Cerrado con la vista actual adentro: el título lleva la marca de la opción activa */
[class*="st-key-sb_grupo_"]:has(input:checked) .ht-nav-group:not([open]) summary {
  background-color: rgba(191, 161, 129, 0.14);
}
/* Los enlaces van un poco adentro de su título */
[class*="st-key-sb_grupo_"] [data-testid="stRadio"] {
  padding: 2px 0 0.25rem 0.75rem;
}
/* Las opciones sin grupo (Inicio, Calendario, Familia y Miembros) se ven como los títulos de los grupos */
[data-testid="stSidebar"] [class*="st-key-sb_directo_"] [data-testid="stRadioOption"] {
  min-height: 2.5rem;
}
[data-testid="stSidebar"] [class*="st-key-sb_directo_"] [data-testid="stRadioOption"]:not(:has(input:checked)) p :is(strong, span[role="img"]) {
  color: var(--muted-gold) !important;
  font-weight: 600;
}
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"]:has(> .ht-nav-group) {
  margin-bottom: 0;
}
[class*="st-key-sb_grupo_"] {
  gap: 0 !important;
}
[data-testid="stSidebar"] [data-testid="stRadio"] {
  margin-top: 0;
}
[data-testid="stSidebar"] [role="radiogroup"] {
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 100%;
}
[data-testid="stSidebar"] [role="radiogroup"] > div {
  width: 100%;
}
/* El contenedor del radio se ajusta al texto por defecto: a todo el ancho, para que el fondo del ítem activo
   ocupe la fila completa, igual que el hover. */
[data-testid="stSidebar"] [data-testid="stElementContainer"]:has([data-testid="stRadio"]),
[data-testid="stSidebar"] [data-testid="stRadio"] {
  width: 100% !important;
}
[data-testid="stSidebar"] [data-testid="stRadioOption"] {
  position: relative;
  display: flex;
  align-items: center;
  width: 100%;
  min-height: 2.25rem;
  padding: 0.25rem 0.85rem;
  border-radius: 10px;
  margin: 0;
  cursor: pointer;
  transition: background-color 0.15s ease;
}
/* Oculta el círculo del radio (primer div sin data-testid dentro de la opción) */
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:not([data-testid]) {
  display: none !important;
}
[data-testid="stSidebar"] [data-testid="stRadioOption"] p {
  display: flex;
  align-items: center;
  font-size: 0.92rem;
  white-space: nowrap;
}
[data-testid="stSidebar"] [data-testid="stRadioOption"] p strong {
  color: var(--sidebar-text);
  font-weight: 400;
}
[data-testid="stSidebar"] [data-testid="stRadioOption"] p span[role="img"] {
  flex: none;
  font-size: 1.25rem !important;
  margin-right: 0.7rem;
  color: var(--steel-mist) !important;
}
@media (hover: hover) and (pointer: fine) {
  [data-testid="stSidebar"] [data-testid="stRadioOption"]:hover {
    background-color: var(--sidebar-hover);
  }
  [data-testid="stSidebar"] [data-testid="stRadioOption"]:hover p span[role="img"] {
    color: var(--sidebar-text) !important;
  }
}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-focus-visible] {
  outline: 2px solid var(--muted-gold);
  outline-offset: -2px;
}
/* Opción activa: velo dorado tenue, marca a la izquierda e ícono dorado (sin fondo lleno) */
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) {
  background-color: rgba(191, 161, 129, 0.14);
}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked)::before {
  content: "";
  position: absolute;
  left: 0;
  top: 25%;
  bottom: 25%;
  width: 3px;
  border-radius: 3px;
  background-color: var(--muted-gold);
}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p strong {
  color: var(--pure-white);
  font-weight: 600;
}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:has(input:checked) p span[role="img"] {
  color: var(--muted-gold) !important;
}

/* ---------- Perfil del usuario activo: todo el bloque abre Mi Cuenta ---------- */
.st-key-sb_perfil {
  position: relative;
  gap: 0 !important;
  padding: 0.5rem;
  border-radius: 10px;
  transition: background-color 0.15s ease;
}
.st-key-sb_pie [data-testid="stMarkdownContainer"] {
  margin-bottom: 0;
}
.ht-profile {
  display: flex;
  align-items: center;
  gap: 0.85rem;
}
/* El botón «Mi Cuenta» cubre el bloque sin verse (su texto queda para lectores de pantalla) */
.st-key-sb_cuenta, .st-key-sb_cuenta div {
  position: static !important;
}
.stApp .st-key-sb_cuenta button {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  min-height: 0;
  margin: 0;
  padding: 0;
  border: none;
  border-radius: 10px;
  background: transparent !important;
  transform: none !important;
}
.st-key-sb_cuenta button > * {
  opacity: 0;
}
.stApp .st-key-sb_cuenta button:focus-visible {
  outline: 2px solid var(--muted-gold);
  box-shadow: none;
}
.st-key-sb_perfil:active {
  background-color: var(--sidebar-hover);
}
@media (hover: hover) and (pointer: fine) {
  .st-key-sb_perfil:hover {
    background-color: var(--sidebar-hover);
  }
}
/* Con Mi Cuenta abierta, el bloque se marca como la opción activa del menú */
.st-key-sb_perfil:has(.ht-profile-activo) {
  background-color: rgba(191, 161, 129, 0.14);
}
.ht-avatar {
  background-color: var(--slate-charcoal);
  color: var(--pure-white) !important;
}
.ht-avatar {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  background-color: var(--muted-gold);
  color: var(--slate-charcoal) !important;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 0.95rem;
  font-family: 'Inter', sans-serif;
  flex-shrink: 0;
}
.ht-profile-name {
  font-weight: 500;
  color: var(--pure-white) !important;
  font-size: 1rem;
  line-height: 1.25;
}
.ht-profile-meta {
  font-size: 0.85rem;
  color: var(--steel-mist) !important;
  line-height: 1.3;
}

/* Familia activa y cerrar sesión, debajo del perfil (app.py) */
.st-key-sb_sesion {
  margin-top: 0.5rem;
  gap: 0.6rem !important;
}
[data-testid="stSidebar"] .st-key-sb_sesion [data-testid="stWidgetLabel"] {
  /* El rótulo queda para lectores de pantalla: el nombre de la familia ya se entiende y el menú gana alto */
  position: absolute;
  width: 1px;
  height: 1px;
  min-height: 0;
  margin: 0;
  overflow: hidden;
  clip-path: inset(50%);
}
[data-testid="stSidebar"] .st-key-sb_sesion label p {
  color: var(--steel-mist) !important;
}
[data-testid="stSidebar"] .st-key-sb_sesion [role="group"] * {
  color: var(--slate-charcoal) !important;
}
[data-testid="stSidebar"] .st-key-sb_sesion [data-testid^="stBaseButton-secondary"] {
  border-color: var(--sidebar-hover) !important;
}
[data-testid="stSidebar"] .st-key-sb_sesion [data-testid^="stBaseButton-secondary"] * {
  color: var(--sidebar-text) !important;
}
@media (hover: hover) and (pointer: fine) {
  [data-testid="stSidebar"] .st-key-sb_sesion [data-testid^="stBaseButton-secondary"]:hover {
    background-color: var(--sidebar-hover) !important;
  }
}
[data-testid="stSidebar"] .st-key-sb_salir strong {
  font-weight: 500;
}
/* Ventana baja (celular acostado): la marca comparte fila con el botón de cerrar, y el nombre con
   Cerrar sesión, para que el logo y el pie sigan fijos y quede espacio para el menú. */
@media (max-height: 480px) {
  [data-testid="stSidebarHeader"] {
    top: 0.6rem;
  }
  .ht-brand {
    box-sizing: border-box;
    height: 3.5rem;
    padding: 0;
  }
  .ht-brand-logo {
    width: 34px;
    height: 34px;
  }
  .ht-brand-title {
    font-size: 1.1rem;
  }
  .ht-brand-sub {
    font-size: 0.7rem;
    letter-spacing: 1.8px;
    margin-top: 0.1rem;
  }
  [data-testid="stSidebar"] [data-testid="stLayoutWrapper"]:has(> .st-key-sb_pie) {
    padding-top: 0.5rem;
  }
  .st-key-sb_pie {
    flex-flow: row wrap !important;
    align-items: center;
    gap: 0.5rem !important;
    padding: 0.5rem 0;
  }
  .st-key-sb_pie > [data-testid="stLayoutWrapper"]:has(> .st-key-sb_perfil) {
    flex: 1;
    min-width: 0;
    width: auto;
  }
  .ht-avatar,
  .ht-profile-meta {
    display: none;
  }
  .st-key-sb_perfil {
    padding: 0.5rem 0.25rem;
  }
  .ht-profile > div {
    min-width: 0;
  }
  .ht-profile-name {
    font-size: 0.85rem;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  /* Cerrar sesión va junto al nombre; el selector de familia (si hay varias), en una segunda fila */
  .st-key-sb_pie > [data-testid="stLayoutWrapper"]:has(> .st-key-sb_sesion),
  .st-key-sb_sesion {
    display: contents !important;
  }
  .st-key-sb_sesion > [data-testid="stElementContainer"] {
    flex: 0 0 auto;
    width: auto;
  }
  .st-key-sb_sesion > [data-testid="stElementContainer"]:has([data-testid="stSelectbox"]) {
    flex: 1 0 100%;
    order: 1;
  }
  .st-key-sb_sesion [data-testid="stSelectbox"] label {
    display: none;
  }
}

/* Grupo cerrado: sin sus enlaces, con el menú abierto o contraído */
[data-testid="stSidebar"] [class*="st-key-sb_grupo_"]:has(.ht-nav-group:not([open])) [data-testid="stElementContainer"]:has([data-testid="stRadio"]) {
  display: none;
}

/* ---------- Botón del borde ----------
   En el móvil es igual para plegar; el de abrir es el de la barra superior, con sus propias reglas (más específicas). */
/* El mismo botón redondo, sobre el borde de la hoja, para contraer (‹) y expandir (›) */
[data-testid="stSidebarCollapseButton"] button,
[data-testid="stExpandSidebarButton"] {
  position: fixed !important;
  top: calc(var(--marco) + 3.6rem);
  left: calc(var(--ancho-menu) - 14px);
  z-index: 5;
  box-sizing: border-box;
  width: 28px !important;
  height: 28px !important;
  min-width: 0;
  min-height: 0 !important;
  margin: 0;
  padding: 0 !important;
  display: flex !important;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--sidebar-hover) !important;
  border-radius: 50% !important;
  background-color: var(--slate-charcoal) !important;  /* el del menú */
  box-shadow: 0 2px 8px rgba(30, 41, 59, 0.18);
  transition: background-color 0.15s var(--ease-out), border-color 0.15s var(--ease-out);
}
[data-testid="stExpandSidebarButton"] {
  left: calc(var(--ancho-tira) - 14px);
}
/* Una sola flecha en vez de la doble de Streamlit */
[data-testid="stSidebarCollapseButton"] button > *,
[data-testid="stExpandSidebarButton"] > * {
  display: none !important;
}
[data-testid="stSidebarCollapseButton"] button::before,
[data-testid="stExpandSidebarButton"]::before {
  content: "chevron_left";
  font-family: "Material Symbols Rounded";
  font-size: 1.25rem;
  line-height: 1;
  font-weight: 400;
  color: var(--sidebar-text);
}
[data-testid="stExpandSidebarButton"]::before {
  content: "chevron_right";
}
[data-testid="stSidebarCollapseButton"] button:focus-visible,
[data-testid="stExpandSidebarButton"]:focus-visible {
  outline: 2px solid var(--muted-gold);
  outline-offset: 2px;
}
/* Pantallas táctiles: se ve igual, pero recibe el toque en 46 px */
@media (pointer: coarse) {
  [data-testid="stSidebarCollapseButton"] button::after {
    content: "";
    position: absolute;
    inset: -10px;
  }
}

/* ---------- Escritorio: tira de íconos ----------
   Streamlit solo contrae el panel; el contenido sigue montado y aquí se muestra como una tira. */
@media (min-width: 769px) {
  [data-testid="stSidebar"][data-collapsed="true"] {
    width: var(--ancho-tira) !important;
    min-width: var(--ancho-tira) !important;
    max-width: var(--ancho-tira) !important;
    transform: none !important;
    visibility: visible !important;
  }
  /* El botón de expandir vive en la cabecera de la hoja: por encima de la tira */
  .stApp:has([data-testid="stSidebar"][data-collapsed="true"]) [data-testid="stHeader"] {
    z-index: 999992;
  }
  [data-collapsed="true"] .ht-brand {
    justify-content: center;
    padding: 1.25rem 0 1rem 0;
  }
  [data-collapsed="true"] .ht-brand > div {
    display: none;
  }
  [data-collapsed="true"] .ht-brand-logo {
    width: 40px;
    height: 40px;
  }
  [data-testid="stSidebar"][data-collapsed="true"] [data-testid="stLayoutWrapper"]:has(> .st-key-sb_menu) {
    scrollbar-width: none;
    /* Sin barra de scroll: un brillo en el borde de abajo avisa que hay más íconos (la primera capa se mueve con
       el contenido y lo tapa al llegar al final) */
    background:
      linear-gradient(var(--slate-charcoal), var(--slate-charcoal)) bottom / 100% 28px no-repeat local,
      linear-gradient(transparent, rgba(148, 163, 184, 0.35)) center bottom 1px / calc(100% - 4px) 24px no-repeat scroll;
  }
  /* Cada grupo: un divisor, su ícono dorado con una flecha pequeña y, si está abierto, los íconos de sus opciones */
  [data-collapsed="true"] .ht-nav-group {
    margin-top: 0.35rem;
    padding-top: 0.35rem;
    border-top: 1px solid var(--sidebar-hover);
  }
  [data-collapsed="true"] [class*="st-key-sb_directo_"]:not(.st-key-sb_directo_inicio) {
    padding-top: 0.35rem;
    border-top: 1px solid var(--sidebar-hover);
  }
  [data-collapsed="true"] .ht-nav-group summary {
    min-height: 2.25rem;
    padding: 0 12px;
  }
  [data-collapsed="true"] .ht-nav-group summary::after {
    position: absolute;
    right: 0;
    font-size: 0.8rem;
  }
  [data-collapsed="true"] [class*="st-key-sb_grupo_"] [data-testid="stRadio"] {
    padding: 2px 0 0 0;
  }
  [data-testid="stSidebar"][data-collapsed="true"] [data-testid="stRadioOption"] {
    min-height: 2.1rem;
    padding: 0 12px;
  }
  [data-testid="stSidebar"][data-collapsed="true"] [data-testid="stRadioOption"] p span[role="img"] {
    margin-right: 0;
  }
  /* Tooltip: el mismo nombre de la opción. position: fixed sin top ni left lo deja donde estaría en la fila, pero
     fuera del recorte del menú con scroll (ningún contenedor de arriba debe llevar transform ni filter). */
  [data-testid="stSidebar"][data-collapsed="true"] :is([data-testid="stRadioOption"] p strong, .ht-nav-group summary strong, .ht-profile > div:last-child, .st-key-sb_salir strong) {
    position: fixed;
    z-index: 10;
    margin-left: 50px;
    padding: 0.4rem 0.7rem;
    border-radius: 8px;
    border: 1px solid var(--sidebar-hover);
    background-color: var(--slate-charcoal);
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.22);
    color: var(--pure-white);
    font-size: 0.82rem;
    font-weight: 500;
    line-height: 1.2;
    white-space: nowrap;
    pointer-events: none;
    opacity: 0;
    transition: opacity 0.12s var(--ease-out);
  }
  /* data-focus-visible: solo con teclado (tras un clic, el radio sigue en :focus-visible y el tooltip se quedaría) */
  [data-testid="stSidebar"][data-collapsed="true"] :is([data-testid="stRadioOption"][data-focus-visible], .ht-nav-group summary:focus-visible, .st-key-sb_perfil:has(:focus-visible), .st-key-sb_salir button:focus-visible) :is([data-testid="stRadioOption"] p strong, .ht-nav-group summary strong, .ht-profile > div:last-child, .st-key-sb_salir strong) {
    opacity: 1;
  }
  /* Pie de la tira: foto y cerrar sesión. La familia activa se cambia con el menú abierto. */
  [data-collapsed="true"] .st-key-sb_pie {
    display: flex !important;
    flex-flow: column nowrap !important;
    align-items: stretch;
  }
  [data-collapsed="true"] .st-key-sb_perfil {
    padding: 2px;
  }
  [data-collapsed="true"] .ht-avatar {
    display: flex;
  }
  [data-testid="stSidebar"][data-collapsed="true"] .st-key-sb_sesion > [data-testid="stElementContainer"]:has([data-testid="stSelectbox"]) {
    display: none;
  }
  [data-testid="stSidebar"][data-collapsed="true"] .st-key-sb_salir button {
    min-height: 2.25rem;
    padding: 0 11px;
    justify-content: flex-start;
    border-color: transparent !important;
  }
  [data-collapsed="true"] .st-key-sb_salir p {
    display: flex;
    align-items: center;
  }
  [data-collapsed="true"] .st-key-sb_salir p span[role="img"] {
    font-size: 1.25rem !important;
  }
}
@media (min-width: 769px) and (hover: hover) and (pointer: fine) {
  [data-testid="stSidebar"][data-collapsed="true"] :is([data-testid="stRadioOption"], .ht-nav-group summary, .st-key-sb_perfil, .st-key-sb_salir button):hover :is([data-testid="stRadioOption"] p strong, .ht-nav-group summary strong, .ht-profile > div:last-child, .st-key-sb_salir strong) {
    opacity: 1;
  }
  [data-testid="stSidebarCollapseButton"] button:hover,
  [data-testid="stExpandSidebarButton"]:hover {
    background-color: var(--sidebar-hover) !important;
    border-color: var(--muted-gold) !important;
  }
}

/* ---------- Acceso, Familia y Miembros y Mi Cuenta ----------
   Los st.form ya están dentro de una tarjeta o de una ventana corrediza: sin marco propio pegado a los campos. */
.st-key-hog_cols [data-testid="stForm"],
[class*="st-key-hog_drawer_"] [data-testid="stForm"],
[class*="st-key-mic_drawer_"] [data-testid="stForm"],
[class*="st-key-usr_drawer_"] [data-testid="stForm"] {
  border: none !important;
  box-shadow: none !important;
  background-color: transparent !important;
}
/* Si las dos columnas no caben con un ancho cómodo, la derecha baja debajo de la izquierda */
.st-key-hog_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
}
.st-key-hog_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: min(100%, 22rem) !important;
}
/* En el teléfono, el botón queda junto al nombre */
@media (max-width: 640px) {
  [class*="st-key-hog_row_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
  }
  [class*="st-key-hog_row_"] [data-testid="stColumn"] {
    min-width: 0 !important;
  }
  [class*="st-key-hog_row_"] [data-testid="stColumn"]:last-child {
    flex: 0 0 7.5rem !important;
  }
}

/* ---------- Métricas: montos grandes (p. ej. $ 82.048.342) sin truncarse ---------- */
/* La métrica es un contenedor de consulta: en tarjetas angostas (p. ej. dos métricas por cuenta en
   Mis Cuentas) el monto se achica según el ancho disponible (13cqi) en vez de cortarse con "…". */
[data-testid="stMain"] [data-testid="stMetric"] {
  container-type: inline-size;
}
[data-testid="stMain"] [data-testid="stMetricValue"] {
  font-size: min(clamp(1.25rem, 2.2vw, 1.85rem), 13cqi);
}

/* ---------- Encabezado de página ---------- */
.ht-page-header {
  margin-bottom: 1.5rem;
}
.ht-page-title {
  font-size: 2rem !important;
  margin: 0 !important;
  padding: 0 !important;
  line-height: 1.2;
}
.ht-page-sub {
  color: var(--subtitle-color);
  font-size: 0.9rem;
  margin-top: 0.35rem;
}

/* Primeros pasos (Inicio): cada paso en una línea, con su botón a la derecha también en el teléfono. */
.st-key-ini_guia_titulo, [class*="st-key-ini_guia_paso_"] {
  flex-wrap: nowrap;
}
[class*="st-key-ini_guia_paso_"] {
  border-top: 1px solid #E2E8F0;
  padding-top: 0.6rem;
}
.st-key-ini_guia_titulo > :first-child,
[class*="st-key-ini_guia_paso_"] > :first-child { flex: 1 1 0; min-width: 0; }
.st-key-ini_guia_titulo > :last-child,
[class*="st-key-ini_guia_paso_"] > :last-child:not(:first-child) { flex: 0 0 auto; }
.st-key-ini_guia_titulo small, [class*="st-key-ini_guia_paso_"] small { color: #64748B; }
@media (max-width: 640px) {
  [class*="st-key-ini_guia_paso_"] small { display: none; }
}

/* ---------- Dashboard (Inicio) ---------- */
/* Los KPIs miden su propio ancho: con menos de 760px (p. ej. 1024px de pantalla) van de a dos por fila. */
.st-key-ini_kpis {
  container-type: inline-size;
}
@container (max-width: 760px) {
  .st-key-ini_kpis [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: 0.75rem !important;
  }
  .st-key-ini_kpis [data-testid="stColumn"] {
    flex: 1 1 calc(50% - 0.375rem) !important;
    width: calc(50% - 0.375rem) !important;
    min-width: calc(50% - 0.375rem) !important;
  }
}
/* El contenedor de la segunda fila (ini_kpis_extra) no es tarjeta: sin el relleno de las tarjetas KPI,
   para que quede alineado con la primera fila. */
.st-key-ini_kpis [data-testid="stLayoutWrapper"] > .st-key-ini_kpis_extra[data-test-scroll-behavior],
.st-key-ini_kpis [data-testid="stLayoutWrapper"] > .st-key-ini_kpis_extra {
  padding: 0 !important;
}
/* Presupuesto y Despensa: sus dos métricas se apilan si la tarjeta es angosta */
.st-key-ini_pre_met > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-ini_desp_met > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 0.5rem !important;
}
.st-key-ini_pre_met > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 7rem !important;
}
.st-key-ini_desp_met > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 5rem !important;
}
/* KPIs en 4 columnas: montos un poco más pequeños para que quepan completos */
.st-key-ini_kpis [data-testid="stMetricValue"] {
  font-size: clamp(1.1rem, 1.55vw, 1.6rem);
}
/* Tarjetas KPI más compactas para que etiquetas y montos no se recorten */
.st-key-ini_kpis [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"][data-test-scroll-behavior] {
  padding: 1rem 1.1rem;
}
.st-key-ini_kpis [data-testid="stMetricLabel"] * {
  white-space: normal !important;
  overflow: visible !important;
  text-overflow: clip !important;
}
/* El texto de comparación (delta, p. ej. "-$ 4.117.579 vs. nov") pasa a otra línea en vez de cortarse */
.st-key-ini_kpis [data-testid="stMetricDelta"] {
  height: auto !important;
  align-items: flex-start;
}
.st-key-ini_kpis [data-testid="stMetricDelta"] [data-testid="stMarkdownContainer"],
.st-key-ini_kpis [data-testid="stMetricDelta"] p {
  white-space: normal !important;
  overflow: visible !important;
  text-overflow: clip !important;
}
/* En pantallas angostas los KPIs van de a dos por fila en lugar de uno debajo del otro */
@media (max-width: 640px) {
  .st-key-ini_kpis [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: 0.75rem !important;
  }
  .st-key-ini_kpis [data-testid="stColumn"] {
    flex: 1 1 calc(50% - 0.375rem) !important;
    width: calc(50% - 0.375rem) !important;
    min-width: calc(50% - 0.375rem) !important;
  }
  .st-key-ini_kpis {
    gap: 0.75rem !important;
  }
  .st-key-ini_kpis [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"][data-test-scroll-behavior] {
    padding: 0.75rem 0.8rem !important;
  }
  .st-key-ini_kpis [data-testid="stMetricLabel"] p {
    font-size: 0.75rem !important;
  }
  .st-key-ini_kpis [data-testid="stMetricValue"] {
    font-size: 1.05rem !important;
  }
  .st-key-ini_kpis [data-testid="stMetricValue"] * {
    overflow: visible !important;
    text-overflow: clip !important;
  }
  /* Solo 4 KPI en móvil: la segunda fila (deudas y patrimonio) se oculta */
  [data-testid="stLayoutWrapper"]:has(> .st-key-ini_kpis_extra),
  .st-key-ini_kpis_extra {
    display: none !important;
  }
}

/* ---------- Despensa: cabecera de la tabla de artículos fija al hacer scroll ----------
   La tabla tiene su propio scroll (.st-key-art_scroll): la cabecera queda arriba de ese contenedor.
   El sticky va en el stLayoutWrapper que envuelve al contenedor de la cabecera. */
[data-testid="stLayoutWrapper"]:has(> .st-key-art_cab) {
  position: sticky;
  top: 0;
  z-index: 5;
}
/* Compras: cada artículo marcado en una sola fila también en el teléfono */
[class*="st-key-lc_marc_row_"] [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
  gap: 0.5rem !important;
}
[class*="st-key-lc_marc_row_"] [data-testid="stColumn"] {
  min-width: 0 !important;
}
[class*="st-key-lc_marc_row_"] [data-testid="stColumn"]:nth-child(3) {
  flex: 0 0 3rem !important;
}
[class*="st-key-lc_marc_row_"] [data-testid="stMarkdownContainer"],
[class*="st-key-lc_marc_row_"] [data-testid="stMarkdownContainer"] p {
  margin-bottom: 0 !important;
}
/* ---------- Compras: popup "Marcar faltantes" ----------
   Filas de altura fija: al marcar aparece la casilla de cantidad sin que se muevan las demás. */
.st-key-lc_m_tabla {
  gap: 0 !important;
  container-type: inline-size;
  container-name: lc_m_tabla;
}
[class*="st-key-lc_m_row_"] {
  min-height: 3.25rem;
  justify-content: center;
  border-bottom: 1px solid var(--border);
}
[class*="st-key-lc_m_row_"] [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
  gap: 0.75rem !important;
}
[class*="st-key-lc_m_row_"] [data-testid="stColumn"] {
  min-width: 0 !important;
}
[class*="st-key-lc_m_row_"] [data-testid="stMarkdownContainer"],
[class*="st-key-lc_m_row_"] [data-testid="stMarkdownContainer"] p,
.st-key-lc_m_pie [data-testid="stMarkdownContainer"],
.st-key-lc_m_pie [data-testid="stMarkdownContainer"] p {
  margin-bottom: 0 !important;
}
[class*="st-key-lc_m_row_"] [data-testid="stMarkdownContainer"] small {
  color: var(--subtitle-color);
}
[class*="st-key-lc_m_row_"] [data-testid="stCheckbox"] .stMarkdownEllipsis,
[class*="st-key-lc_m_row_"] [data-testid="stCheckbox"] p {
  white-space: normal !important;
  overflow: visible !important;
  text-overflow: clip !important;
}
[class*="st-key-lc_m_row_"] [data-testid="stCheckbox"] label {
  min-height: 44px;
  align-items: center;
}
/* Teléfono: nombre con sus datos debajo, y la cantidad a la derecha de ambos */
@container lc_m_tabla (max-width: 560px) {
  [class*="st-key-lc_m_row_"] {
    min-height: 4.75rem;
  }
  [class*="st-key-lc_m_row_"] [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr) 7.5rem;
    gap: 0 0.5rem !important;
  }
  [class*="st-key-lc_m_row_"] [data-testid="stColumn"] {
    width: auto !important;
  }
  [class*="st-key-lc_m_row_"] [data-testid="stColumn"]:nth-child(3) {
    grid-column: 2;
    grid-row: 1 / span 2;
    align-self: center;
  }
}
.st-key-lc_m_filtros [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
}
.st-key-lc_m_filtros [data-testid="stColumn"] {
  flex: 1 1 8.5rem !important;
  min-width: 0 !important;
  width: auto !important;
}
/* Teléfono (ventana "Marcar faltantes"): los cuatro filtros en dos columnas y la tarjeta con menos relleno, para ver antes la lista */
@media (max-width: 640px) {
  .st-key-lc_m_filtros [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem !important;
  }
  .st-key-lc_m_filtros [data-testid="stColumn"] {
    width: auto !important;
    min-width: 0 !important;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-lc_m_filtros) {
    padding: 0.75rem !important;
    gap: 0.5rem !important;
  }
}
/* Recetario en el teléfono: buscador sin rótulo a la vista (lo dice el texto de ejemplo; los lectores de
   pantalla lo siguen leyendo) y tarjeta con menos relleno */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> .st-key-rec_f_nombre) {
    padding: 0.75rem !important;
  }
  .st-key-rec_f_nombre [data-testid="stWidgetLabel"] {
    position: absolute;
    width: 1px;
    height: 1px;
    min-height: 0;
    margin: 0;
    overflow: hidden;
    clip-path: inset(50%);
  }
}
/* El marco de la ventana recorta con overflow: hidden, que anula el sticky; clip recorta igual y lo permite. */
[data-testid="stDialog"] div:has(> [role="dialog"] .st-key-lc_m_pie) {
  overflow: clip !important;
}
[data-testid="stLayoutWrapper"]:has(> .st-key-lc_m_pie) {
  position: sticky;
  bottom: -1.5rem;  /* compensa el relleno del fondo de la ventana corrediza: sin esto se ven filas por debajo */
  z-index: 5;
}
.st-key-lc_m_pie {
  background-color: var(--pure-white);
  border-top: 1px solid var(--border);
  padding: 0.6rem 0;
}
.st-key-lc_m_pie [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
}
.st-key-lc_m_pie [data-testid="stColumn"] {
  min-width: 0 !important;
}
.st-key-lc_m_pie [data-testid="stColumn"]:nth-child(2) {
  flex: 0 0 6rem !important;
}
/* Ventanas corredizas de Artículos y Despensa, el Recetario, el Planificador, las Listas de Compras, Mis Cuentas,
   Transacciones, Tarjetas, Presupuestos, Categorías, Recurrentes, Créditos, Préstamos, CDT,
   Familia y Miembros, Mi Cuenta, Calendario y Usuarios (st.dialog con position="right"): fondo blanco
   como las tarjetas */
div:has(> [role="dialog"] [class*="st-key-art_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-rec_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-menu_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-lc_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-cta_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-trx_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-tcr_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-pre_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-cat_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-rcr_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-cred_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-prs_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-cdt_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-hog_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-mic_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-cal_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-usr_drawer_"]),
div:has(> [role="dialog"] [class*="st-key-ini_drawer_"]) {
  background-color: var(--pure-white) !important;
}
/* ---------- Dashboard, primera fila: menú de varios días y calendario con clic ---------- */
/* Subtítulo dentro de las tarjetas de la primera fila («Próximos 14 días») */
.ht-ini-dia {
  font-size: 0.7rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 1.2px;
  color: var(--subtitle-color);
  margin-top: 0.35rem;
}
/* Encabezado del menú: título a la izquierda y las flechas para cambiar de día a la derecha */
.st-key-ini_menu_cab {
  flex-wrap: nowrap !important;
}
.st-key-ini_menu_cab [data-testid="stMarkdownContainer"],
.st-key-ini_menu_cab .ht-card-title {
  margin-bottom: 0 !important;
}
.st-key-ini_menu_nav {
  flex-wrap: nowrap !important;
}
.st-key-ini_menu_nav button {
  min-height: 2.1rem;
  padding: 0.15rem 0.6rem;
}
/* Menú de varios días: grilla días × momentos como la «Vista de la semana» del Planificador */
.st-key-ini_semana {
  gap: 0 !important;
  overflow-x: auto;
}
.st-key-ini_semana [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
  gap: 0.3rem !important;
  border-bottom: 1px solid var(--border);
  padding: 0.25rem 0;
}
.st-key-ini_semana [data-testid="stColumn"] {
  min-width: 0 !important;
  gap: 0.15rem !important;
}
.st-key-ini_semana [data-testid="stColumn"]:first-child {
  flex: 0 0 5.75rem !important;
}
.st-key-ini_semana [data-testid="stMarkdownContainer"] {
  margin-bottom: 0 !important;
}
.ht-ini-th {
  font-weight: 700;
  font-size: 0.7rem;
  letter-spacing: 1.2px;
  text-transform: uppercase;
  color: var(--label-color);
  padding: 0.1rem 0;
}
.ht-ini-th.ht-hoy {
  color: var(--slate-charcoal);
  border-bottom: 2px solid var(--muted-gold);
}
.ht-ini-th.ht-con-mes {
  letter-spacing: 0.2px;
  white-space: nowrap;
}
.ht-ini-momento {
  font-size: 0.8rem;
  font-weight: 600;
  color: var(--subtitle-color);
  white-space: nowrap;
  padding-top: 2px;
}
.ht-ini-vacio {
  font-size: 0.8rem;
  color: var(--steel-mist);
  padding: 2px 6px;
}
:is([class*="st-key-ini_comida_"], [class*="st-key-ini_hecha_"], [class*="st-key-menu_comida_"], [class*="st-key-menu_hecha_"]) button {
  justify-content: flex-start !important;
  min-height: 0 !important;
  padding: 2px 6px !important;
  border: none !important;
  border-left: 4px solid var(--muted-gold) !important;
  border-radius: 4px !important;
  color: var(--slate-charcoal) !important;
}
:is([class*="st-key-ini_comida_"], [class*="st-key-ini_hecha_"], [class*="st-key-menu_comida_"], [class*="st-key-menu_hecha_"]) button > div {
  justify-content: flex-start !important;
  min-width: 0;
}
:is([class*="st-key-ini_comida_"], [class*="st-key-ini_hecha_"], [class*="st-key-menu_comida_"], [class*="st-key-menu_hecha_"]) button p {
  font-size: 0.8rem;
  white-space: normal;
  text-align: left;
}
/* En Inicio, hasta tres líneas por comida */
:is([class*="st-key-ini_comida_"], [class*="st-key-ini_hecha_"]) button p {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  overflow: hidden;
}
:is([class*="st-key-ini_hecha_"], [class*="st-key-menu_hecha_"]) button {
  opacity: 0.55;
}
:is([class*="st-key-ini_hecha_"], [class*="st-key-menu_hecha_"]) button p {
  text-decoration: line-through;
}
@media (hover: hover) and (pointer: fine) {
  :is([class*="st-key-ini_comida_"], [class*="st-key-ini_hecha_"], [class*="st-key-menu_comida_"], [class*="st-key-menu_hecha_"]) button:hover {
    background-color: rgba(191, 161, 129, 0.18) !important;
  }
}
/* Cada día conserva un ancho mínimo: si la tarjeta es angosta, la grilla se desplaza de lado y el momento queda fijo.
   Con 37.5rem cabe entera una palabra de unas 11 letras («Trasnochada»); con menos se partían. Más ancho haría
   desplazar la grilla también en una pantalla de 1366 px. */
.st-key-ini_semana [data-testid="stHorizontalBlock"] {
  min-width: 37.5rem;
}
/* En el teléfono, el momento sin ícono (como en el Planificador): así se asoma el tercer día */
@media (max-width: 640px) {
  .st-key-ini_semana [data-testid="stHorizontalBlock"] {
    min-width: 36rem;
  }
  .st-key-ini_semana [data-testid="stColumn"]:first-child {
    flex-basis: 4.25rem !important;
  }
  .st-key-ini_semana .ht-ini-momento .ht-icon {
    display: none;
  }
}
/* Ventanas medianas: menos relleno en el menú y el calendario, para que se vea más de la semana */
@media (min-width: 641px) and (max-width: 1100px) {
  .st-key-ini_dia [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .ht-ini-card, > [data-testid="stLayoutWrapper"] > .st-key-ini_menu_cab) {
    padding: 1.1rem 1rem !important;
  }
}
.st-key-ini_semana [data-testid="stColumn"]:first-child {
  position: sticky;
  left: 0;
  z-index: 1;
  background-color: var(--pure-white);
}
/* Calendario del Dashboard: 7 columnas en todo ancho, un botón redondo por día */
.st-key-ini_cal_grid {
  gap: 0.15rem !important;
}
.st-key-ini_cal_grid [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
  gap: 0.1rem !important;
}
.st-key-ini_cal_grid [data-testid="stColumn"] {
  flex: 1 1 0 !important;
  min-width: 0 !important;
  width: auto !important;
}
.st-key-ini_cal_grid [data-testid="stMarkdownContainer"] {
  margin-bottom: 0 !important;
}
.st-key-ini_cal_grid .ht-cal-cab {
  white-space: nowrap;
  letter-spacing: 0;
  text-align: center;
}
[class*="st-key-ini_cd_"] {
  align-items: center;
  gap: 0 !important;
}
[class*="st-key-ini_cd_"] button {
  display: flex; /* con el inline-flex de Streamlit, los días sin ayuda no quedaban centrados */
  width: 2.1rem !important;
  max-width: 100%;
  height: 2.1rem;
  min-height: 0 !important;
  padding: 0 !important;
  margin: 0 auto;
  border-radius: 50% !important;
  color: var(--slate-charcoal) !important;
  justify-content: center;
  position: relative;
}
[class*="st-key-ini_cd_"][class*="_hoy"] button {
  background-color: var(--slate-charcoal) !important;
  color: var(--pure-white) !important;
}
[class*="st-key-ini_cd_"][class*="_hoy"] button p {
  font-weight: 600;
}
:is([class*="st-key-ini_cd_"][class*="_ev"], [class*="st-key-ini_cd_"][class*="_no"], [class*="st-key-ini_cd_"][class*="_ve"]) button p {
  font-weight: 700;
}
/* Punto debajo del número: azul si hay un evento, dorado si solo hay notas */
:is([class*="st-key-ini_cd_"][class*="_ev"], [class*="st-key-ini_cd_"][class*="_no"]) button::after {
  content: "";
  position: absolute;
  bottom: 3px;
  left: 50%;
  width: 6px;
  height: 6px;
  margin-left: -3px;
  border-radius: 50%;
  background-color: var(--muted-gold);
}
[class*="st-key-ini_cd_"][class*="_ev"] button::after {
  background-color: var(--blue);
}
/* Raya debajo del número: vencimiento (recurrente, crédito, tarjeta o préstamo). Si el día también tiene nota o evento, va al lado del punto */
[class*="st-key-ini_cd_"][class*="_ve"] button::before {
  content: "";
  position: absolute;
  bottom: 4px;
  left: 50%;
  width: 10px;
  height: 4px;
  margin-left: -5px;
  border-radius: 2px;
  background-color: var(--subtitle-color);
}
[class*="st-key-ini_cd_"][class*="_ve"][class*="_hoy"] button::before {
  background-color: var(--border);
}
:is([class*="st-key-ini_cd_"][class*="_ev_ve"], [class*="st-key-ini_cd_"][class*="_no_ve"]) button::before {
  margin-left: -1px;
}
:is([class*="st-key-ini_cd_"][class*="_ev_ve"], [class*="st-key-ini_cd_"][class*="_no_ve"]) button::after {
  margin-left: -9px;
}
.ht-leyenda i.ht-cal-vencimiento {
  height: 4px;
  vertical-align: middle;
  background-color: var(--subtitle-color);
}
@media (hover: hover) and (pointer: fine) {
  [class*="st-key-ini_cd_"]:not([class*="_hoy"]) button:hover {
    background-color: rgba(191, 161, 129, 0.18) !important;
  }
}
/* ---------- Artículos y Despensa ----------
   Encabezado (también los del Recetario, el Planificador, las Listas de Compras, Mis Cuentas, Transacciones,
   Tarjetas, Presupuestos, Categorías, Recurrentes, Créditos, Préstamos, CDT,
   Familia y Miembros, Mi Cuenta, Calendario y Usuarios: rec_, menu_, lc_, cta_, trx_, tcr_, pre_, cat_,
   rcr_, cred_, prs_, cdt_, hog_, mic_, cal_ y usr_encabezado): título a la izquierda y "Nuevo artículo" /
   "Importar Excel" a la derecha; si no caben, los botones pasan debajo del título. */
.st-key-art_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-ini_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-rec_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-menu_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-lc_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-cta_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-trx_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-tcr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-pre_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-cat_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-rcr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-cred_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-prs_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-cdt_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-hog_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-mic_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-cal_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-usr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  /* Solo cuenta si los botones bajan de línea (tablet, menú abierto): 1rem compensa el margen de -1rem que
     Streamlit pone a los textos y 1rem queda como separación. Hasta 768 px, la regla de abajo. */
  row-gap: 2rem !important;
  margin-bottom: 0.75rem;
}
.st-key-art_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-ini_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-rec_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-menu_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-lc_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-cta_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-trx_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-tcr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-pre_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-cat_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-rcr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-cred_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-prs_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-cdt_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-hog_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-mic_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-cal_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-usr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 18rem !important;
}
.st-key-art_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-ini_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-rec_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-menu_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-lc_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-cta_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-trx_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-tcr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-pre_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-cat_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-rcr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-cred_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-prs_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-cdt_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-hog_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-mic_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-cal_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-usr_encabezado > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {
  flex: 0 1 auto !important;
}
.st-key-art_encabezado .ht-page-header,
.st-key-ini_encabezado .ht-page-header,
.st-key-rec_encabezado .ht-page-header,
.st-key-menu_encabezado .ht-page-header,
.st-key-lc_encabezado .ht-page-header,
.st-key-cta_encabezado .ht-page-header,
.st-key-trx_encabezado .ht-page-header,
.st-key-tcr_encabezado .ht-page-header,
.st-key-pre_encabezado .ht-page-header,
.st-key-cat_encabezado .ht-page-header,
.st-key-rcr_encabezado .ht-page-header,
.st-key-cred_encabezado .ht-page-header,
.st-key-prs_encabezado .ht-page-header,
.st-key-cdt_encabezado .ht-page-header,
.st-key-hog_encabezado .ht-page-header,
.st-key-mic_encabezado .ht-page-header,
.st-key-cal_encabezado .ht-page-header,
.st-key-usr_encabezado .ht-page-header {
  margin-bottom: 0;
}
/* En pantallas angostas los botones pasan debajo del subtítulo: sin esto, el margen de -1rem que Streamlit
   pone a los textos se come la separación y quedan pegados. */
@media (max-width: 768px) {
  [class*="_encabezado"] [data-testid="stMarkdownContainer"]:has(> .ht-page-header) {
    margin-bottom: 0 !important;
  }
  [class*="_encabezado"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    row-gap: 1rem !important;
  }
}
/* Teléfono: los botones van igual en todas las vistas, en una cuadrícula de dos por línea y del mismo tamaño, con
   el principal siempre arriba a la izquierda. Uno solo mide al menos lo mismo (más si su texto no cabe). */
@media (max-width: 640px) {
  [class*="_encabezado"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {
    flex: 1 1 100% !important;
  }
  [class*="_encabezado"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.5rem !important;
  }
  [class*="_encabezado"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) [data-testid="stHorizontalBlock"] > [data-testid="stElementContainer"] {
    width: 100% !important;
    min-width: 0 !important;
  }
  [class*="_encabezado"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) [data-testid="stHorizontalBlock"] > [data-testid="stElementContainer"]:only-child {
    grid-column: 1 / -1;
    width: fit-content !important;
    min-width: calc(50% - 0.25rem) !important;
  }
  [class*="_encabezado"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) button {
    width: 100% !important;
    padding-inline: 0.5rem !important;
    white-space: nowrap;
  }
}
/* Teléfonos de menos de 375 px: letra un poco menor para que «Definir presupuesto» quepa en su mitad. */
@media (max-width: 374px) {
  [class*="_encabezado"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) button {
    padding-inline: 0.25rem !important;
    white-space: normal;
  }
  [class*="_encabezado"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) button p {
    font-size: 0.8125rem !important;
  }
}
/* Barra de filtros sobre el fondo (sin tarjeta): campos blancos; los interruptores toman el ancho de su texto
   y la barra pasa a otra línea si no cabe. */
.st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  gap: 0.6rem 0.75rem !important;
}
.st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 9.5rem !important;
}
.st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(1) {
  flex: 1.6 1 12rem !important;
}
.st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(4) {
  flex: 0 0 auto !important;
}
/* "Solo bajo stock" y "Solo manejan stock" van en la misma celda y nunca se separan. */
.st-key-art_filtros_si {
  flex-wrap: nowrap !important;
}
/* Filtros del móvil (botón de embudo y chips): no se ven en escritorio. */
.st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(5),
[data-testid="stLayoutWrapper"]:has(> .st-key-art_filtros_movil) {
  display: none !important;
}
/* Teléfono: buscador con el botón de filtros al lado (Pasillo y Frecuencia van dentro) y, debajo, los
   chips Bajo stock / Solo inventario / filtros elegidos. */
@media (max-width: 640px) {
  .st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
    gap: 0.5rem !important;
  }
  .st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(n+2):nth-child(-n+4) {
    display: none !important;
  }
  .st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(1) {
    flex: 1 1 auto !important;
  }
  .st-key-art_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(5) {
    display: flex !important;
    flex: 0 0 auto !important;
  }
  [data-testid="stLayoutWrapper"]:has(> .st-key-art_filtros_movil) {
    display: flex !important;
  }
  .st-key-art_fm_boton button {
    min-width: 44px;
    height: 100%;
    background-color: var(--pure-white);
  }
  /* Solo el embudo, sin la flecha del popover */
  .st-key-art_fm_boton button [data-testid="stIconMaterial"] {
    display: none;
  }
  /* Chips en una sola línea; si no caben, se desplazan de lado */
  .st-key-art_filtros_movil [data-testid="stButtonGroup"] div:has(> button) {
    flex-wrap: nowrap !important;
    overflow-x: auto;
    scrollbar-width: none;
  }
  .st-key-art_filtros_movil [data-testid="stButtonGroup"] button {
    flex: 0 0 auto;
    white-space: nowrap;
  }
}
.st-key-art_filtros :is([data-testid="stTextInputRootElement"], [data-testid="stSelectbox"] [role="group"]),
.st-key-art_filtros [data-testid="stTextInputRootElement"] input {
  background-color: var(--pure-white) !important;
}
.st-key-art_filtros [data-testid="stSelectbox"] [role="group"] {
  font-size: 0.85rem;
}
/* Tabla quieta en la pantalla: las filas se desplazan dentro de un contenedor del alto que queda en la
   ventana (encabezado, filtros y pie fuera de él), y el pie con la paginación y Guardar / Descartar
   siempre se ve. El height=520 de despensa.py solo es el valor inicial: Streamlit lo pone como
   flex-basis del stLayoutWrapper que envuelve al contenedor, así que el alto se cambia ahí. */
[data-testid="stLayoutWrapper"]:has(> .st-key-art_scroll) {
  flex: 0 0 max(18rem, calc(100dvh - 23rem - var(--fuera-hoja))) !important;
  height: max(18rem, calc(100dvh - 23rem - var(--fuera-hoja))) !important;
}
.st-key-art_scroll {
  gap: 0 !important;
}
/* Sin el relleno inferior de Streamlit la página no se desplaza: solo la tabla. */
[data-testid="stMain"]:has(.st-key-art_scroll) [data-testid="stMainBlockContainer"] {
  padding-bottom: 1.5rem !important;
}
.st-key-art_tabla {
  gap: 0 !important;
}
.st-key-art_pie {
  border-top: 1px solid var(--border);
  padding-top: 0.75rem;
}
.st-key-art_pie > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 0.5rem !important;
}
.st-key-art_pie > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 auto !important;
}
/* Teléfono: con encabezado y filtros apilados no queda alto para un scroll propio. La tabla crece con la
   página y el pie (paginación, Descartar y Guardar) queda fijo abajo de la pantalla, sin la nota. */
@media (max-width: 640px) {
  /* Más específico que la regla de @container art_tabla, que viene después */
  .st-key-art_tabla > [data-testid="stLayoutWrapper"]:has(> .st-key-art_scroll) {
    flex: 0 0 auto !important;
    height: auto !important;
  }
  .st-key-art_scroll {
    height: auto !important;
    overflow: visible !important;
  }
  [data-testid="stLayoutWrapper"]:has(> .st-key-art_pie) {
    position: sticky;
    bottom: 0;
    z-index: 5;
  }
  .st-key-art_pie {
    background-color: var(--pure-white);
    padding-bottom: 0.6rem;
  }
  .st-key-art_pie [data-testid="stColumn"]:nth-child(2) [data-testid="stElementContainer"]:has([data-testid="stMarkdown"]) {
    display: none;
  }
  /* Descartar y Guardar en la misma línea */
  .st-key-art_pie [data-testid="stColumn"]:nth-child(2) [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
  }
}
.st-key-art_pag button {
  min-height: 2.25rem;
  padding: 0.25rem 0.5rem;
}
.st-key-art_pag p {
  font-size: 0.85rem;
  white-space: nowrap;
}
/* Tabla: filas pegadas, separadas solo por su línea; las columnas de números y las acciones a la derecha. */
[class*="st-key-art_row_"] {
  border-bottom: 1px solid var(--border);
  padding: 0.55rem 0;
}
/* Las filas y la cabecera (contenedores con key) van pegadas; el panel de acciones (tarjeta sin key) se separa. */
.st-key-art_scroll > [data-testid="stLayoutWrapper"] {
  margin: 0 !important;
}
.st-key-art_scroll > [data-testid="stLayoutWrapper"]:has(> [data-test-scroll-behavior]:not([class*="st-key-"])) {
  margin: 0.75rem 0 !important;
}
/* Stock y mínimo editables: casilla angosta, alineada a la derecha como el resto de los números. */
[class*="st-key-art_row_"] [data-testid="stNumberInput"] {
  width: 100%;
  max-width: 8.5rem;
}
[class*="st-key-art_row_"] small,
.ht-art-manual {
  color: var(--subtitle-color);
}
.ht-art-manual {
  white-space: nowrap;
}
:is(.st-key-art_cab, [class*="st-key-art_row_"]) [data-testid="stColumn"]:nth-child(n+4) [data-testid="stVerticalBlock"] {
  align-items: flex-end;
}
:is(.st-key-art_cab, [class*="st-key-art_row_"]) [data-testid="stColumn"]:nth-child(n+4) [data-testid="stMarkdownContainer"] {
  text-align: right;
}
[class*="st-key-art_row_"] [data-testid="stButton"] button {
  min-height: 2.25rem;
  padding: 0.25rem 0.75rem;
}
[class*="st-key-art_row_"] [data-testid="stButton"] button p {
  font-size: 0.85rem;
}
/* Tabla angosta: cada fila de artículo (.st-key-art_row_*) se reacomoda como tarjeta compacta
   (nombre arriba; pasillo y frecuencia; Stock / Precio / Mínimo en 3 columnas; botones), y la
   cabecera de columnas se oculta porque cada casilla lleva su propio rótulo.
   Depende del ancho de la tabla (.st-key-art_tabla), no de la ventana: con la barra lateral
   abierta la tabla queda angosta aunque la ventana sea de portátil o tablet. */
.st-key-art_tabla {
  container-type: inline-size;
  container-name: art_tabla;
}
@container art_tabla (max-width: 860px) {
  /* Los títulos de columna pasan a ser una fila de botones para ordenar ("Ordenar por" + Artículo,
     Pasillo, …), sin "Acciones"; dejan de estar fijos porque la tabla ya no tiene scroll propio. */
  [data-testid="stLayoutWrapper"]:has(> .st-key-art_cab) {
    position: static;
  }
  .st-key-art_cab::before {
    content: "Ordenar por";
    font-size: 0.65rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 1.2px;
    color: var(--label-color);
  }
  .st-key-art_cab {
    gap: 0.25rem !important;
    padding-bottom: 0.5rem;
  }
  .st-key-art_cab [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: 0 0.9rem !important;
  }
  .st-key-art_cab [data-testid="stColumn"] {
    flex: 0 0 auto !important;
    width: auto !important;
    min-width: 0 !important;
  }
  .st-key-art_cab [data-testid="stColumn"]:nth-child(7) {
    display: none !important;
  }
  .st-key-art_cab [data-testid="stColumn"]:nth-child(n+4) [data-testid="stVerticalBlock"] {
    align-items: flex-start;
  }
  [class*="st-key-art_row_"] {
    padding: 0.75rem 0;
    border-bottom: 1px solid var(--border);
  }
  [class*="st-key-art_row_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: 0.5rem 0.6rem !important;
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"] {
    min-width: 0 !important;
    width: auto !important;
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(1) {
    flex: 1 1 100% !important;
  }
  /* El pasillo ya va debajo del nombre: su columna se oculta y la frecuencia ocupa la línea completa,
     para que Stock / Precio / Mínimo pasen juntos a la siguiente. */
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(2) {
    display: none !important;
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(3) {
    flex: 1 1 100% !important;
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(3) p {
    font-size: 0.85rem;
    color: var(--subtitle-color);
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(4),
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(5),
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(6) {
    flex: 1 1 calc(33.33% - 0.4rem) !important;
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(4)::before,
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(5)::before,
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(6)::before {
    display: block;
    font-size: 0.65rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 1.2px;
    color: var(--label-color);
    margin-bottom: 0.2rem;
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(4)::before { content: "Stock"; }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(5)::before { content: "Precio ref."; }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(6)::before { content: "Mínimo"; }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(4) [data-testid="stVerticalBlock"],
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(5) [data-testid="stVerticalBlock"],
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(6) [data-testid="stVerticalBlock"] {
    align-items: flex-start;
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(n+4) [data-testid="stMarkdownContainer"] {
    text-align: left;
  }
  /* "(Manual)" sin el guion: "— (Manual)" no cabe en un tercio de la fila */
  .ht-art-guion {
    display: none;
  }
  [class*="st-key-art_row_"] [data-testid="stColumn"]:nth-child(7) {
    flex: 1 1 100% !important;
    margin-top: 0.5rem;
  }
  /* Paginación sin el rango de artículos: ◀ Página 1 de 6 ▶ */
  .st-key-art_pag .ht-pag-rango {
    display: none;
  }
  [class*="st-key-art_row_"] [data-testid="stNumberInput"] {
    max-width: none;
  }
  /* Tarjetas más altas que las filas: más espacio para la tabla */
  [data-testid="stLayoutWrapper"]:has(> .st-key-art_scroll) {
    flex-basis: max(18rem, calc(100dvh - 18rem - var(--fuera-hoja))) !important;
    height: max(18rem, calc(100dvh - 18rem - var(--fuera-hoja))) !important;
  }
}
/* Paginación: Streamlit da al texto un margin-bottom de -16px, que lo deja 8 px más bajo que los
   botones al centrarlo; sin ese margen queda alineado. */
.st-key-art_pag [data-testid="stMarkdownContainer"] {
  margin-bottom: 0 !important;
}
/* En pantallas angostas el párrafo lleva 16 px de margen inferior: sin él, "1 de 6" queda centrado con los botones */
.st-key-art_pag [data-testid="stMarkdownContainer"] p {
  margin: 0 !important;
}
/* Tabla de teléfono: entre los dos botones solo cabe "1 de 6" */
@container art_tabla (max-width: 480px) {
  .st-key-art_pag .ht-pag-palabra {
    display: none;
  }
}

/* ---------- Recetario: lista de tarjetas ----------
   Las recetas van en filas de dos (.st-key-rec_fila_*). Con la lista angosta (barra lateral abierta en
   portátil o tablet, o teléfono) cada fila pasa a una sola columna. */
.st-key-rec_lista {
  container-type: inline-size;
  container-name: rec_lista;
}
@container rec_lista (max-width: 760px) {
  [class*="st-key-rec_fila_"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
  }
  [class*="st-key-rec_fila_"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
    flex: 1 1 100% !important;
    min-width: 0 !important;
    width: auto !important;
  }
}
/* Botones de la tarjeta: Editar receta ocupa el espacio y Eliminar queda angosto al lado, también en
   móvil (donde Streamlit los apilaría a todo el ancho, con el mismo peso). */
[class*="st-key-rec_acc_"] [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
  gap: 0.5rem !important;
}
[class*="st-key-rec_acc_"] [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
}
[class*="st-key-rec_acc_"] [data-testid="stColumn"]:nth-child(1) {
  flex: 1 1 0 !important;
}
[class*="st-key-rec_acc_"] [data-testid="stColumn"]:nth-child(2) {
  flex: 0 0 auto !important;
}
@media (max-width: 768px) {
  [class*="st-key-rec_acc_"] {
    margin-top: 0.75rem;  /* separa los botones de los datos de la receta */
  }
}
/* Botones de la tarjeta y de cada ingrediente: al menos 44 × 44 px */
[class*="st-key-rec_acc_"] button,
[class*="st-key-ing_row_"] [data-testid="stPopover"] button {
  min-width: 44px;
  min-height: 44px;
  padding-left: 0.5rem;
  padding-right: 0.5rem;
}

/* ---------- Recetario: ingredientes del popup "Editar receta" ----------
   Con el popup angosto (teléfono) cada ingrediente pasa a tarjeta compacta: nombre; unidad y costo;
   cantidad con Quitar en la misma línea. La cabecera se oculta. */
.st-key-rec_ing {
  container-type: inline-size;
  container-name: rec_ing;
}
@container rec_ing (max-width: 560px) {
  [data-testid="stLayoutWrapper"]:has(> .st-key-rec_ing_cab) {
    display: none;
  }
  [class*="st-key-ing_row_"] {
    padding: 0.6rem 0;
    border-bottom: 1px solid var(--border);
  }
  [class*="st-key-ing_row_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: 0.35rem 0.5rem !important;
  }
  [class*="st-key-ing_row_"] [data-testid="stColumn"] {
    min-width: 0 !important;
    width: auto !important;
  }
  [class*="st-key-ing_row_"] [data-testid="stColumn"]:nth-child(1) {
    flex: 1 1 100% !important;
    order: 1;
  }
  [class*="st-key-ing_row_"] [data-testid="stColumn"]:nth-child(3) {
    flex: 1 1 100% !important;
    order: 2;
  }
  [class*="st-key-ing_row_"] [data-testid="stColumn"]:nth-child(3) p {
    font-size: 0.85rem;
    color: var(--subtitle-color);
  }
  [class*="st-key-ing_row_"] [data-testid="stColumn"]:nth-child(2) {
    flex: 1 1 0 !important;
    order: 3;
  }
  [class*="st-key-ing_row_"] [data-testid="stColumn"]:nth-child(4) {
    flex: 0 0 auto !important;
    order: 4;
  }
}

/* ---------- Planificador: el calendario conserva sus 7 columnas en móvil ---------- */
/* Sin relleno lateral para que el día de hoy ("12 •") no se corte en ningún ancho */
.st-key-menu_cal_grid [class*="st-key-menu_cal_d_"] button {
  padding-left: 0 !important;
  padding-right: 0 !important;
}
@media (max-width: 640px) {
  .st-key-menu_cal_grid [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
    gap: 0.25rem !important;
  }
  .st-key-menu_cal_grid [data-testid="stColumn"] {
    flex: 1 1 0 !important;
    min-width: 0 !important;
    width: auto !important;
  }
  .st-key-menu_cal_grid button {
    padding: 0.25rem 0 !important;
    min-height: 2.1rem;
  }
}
/* ---------- Planificador: cada comida en fila angosta (tablet, 1024 px o móvil):
   la tarjeta arriba y Preparada / Editar / Quitar juntos en una fila debajo ---------- */
[class*="st-key-menu_row_"] {
  container-type: inline-size;
}
@container (max-width: 50rem) {
  [class*="st-key-menu_row_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: 0.6rem 0.4rem !important;
  }
  [class*="st-key-menu_row_"] [data-testid="stColumn"] {
    min-width: 0 !important;
    width: auto !important;
    flex: 1 1 0 !important;
  }
  /* La tarjeta de la comida desborda su columna ~1rem: el relleno evita que tape los botones */
  [class*="st-key-menu_row_"] [data-testid="stColumn"]:nth-child(1) {
    flex: 1 1 100% !important;
    padding-bottom: 1rem;
  }
  [class*="st-key-menu_row_"] [data-testid="stColumn"]:nth-child(2) {
    flex: 1.3 1 0 !important;
  }
  [class*="st-key-menu_row_"] button {
    padding-left: 0.3rem !important;
    padding-right: 0.3rem !important;
  }
  [class*="st-key-menu_row_"] button p {
    font-size: 0.85rem !important;
  }
  /* Sin la flecha del popover (Editar / Quitar) para que los tres rótulos quepan completos */
  [class*="st-key-menu_row_"] [data-testid="stPopoverButton"] div:has(> span > [data-testid="stIconMaterial"]) {
    display: none !important;
  }
}
/* ---------- Listas de Compras: totales y cierre de la lista pendiente ---------- */
[class*="st-key-lc_totales_"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
[class*="st-key-lc_cierre_"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
[class*="st-key-lc_hist_met_"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 0.75rem !important;
}
[class*="st-key-lc_totales_"] [data-testid="stColumn"],
[class*="st-key-lc_hist_met_"] [data-testid="stColumn"] {
  flex: 1 1 8rem !important;
  min-width: 0 !important;
  width: auto !important;
}
[class*="st-key-lc_totales_"] [data-testid="stColumn"]:nth-child(4) {
  flex: 1.5 1 16rem !important;
}
[class*="st-key-lc_hist_met_"] [data-testid="stColumn"]:nth-child(3) {
  flex: 1.5 1 12rem !important;
}
[class*="st-key-lc_cierre_"] [data-testid="stColumn"] {
  flex: 0 0 auto !important;
  min-width: 0 !important;
  width: auto !important;
}
[class*="st-key-lc_cierre_"] [data-testid="stColumn"]:nth-child(1) {
  flex: 1 1 16rem !important;
}
/* ---------- Listas de Compras: lista comprada — el botón de recetas toma su ancho ---------- */
[class*="st-key-lc_hist_row_"] [data-testid="stColumn"] {
  flex: 1 1 0 !important;
  min-width: 0 !important;
  width: auto !important;
}
[class*="st-key-lc_hist_row_"] [data-testid="stColumn"]:nth-child(2) {
  flex: 0 0 auto !important;
}
/* ---------- Listas de Compras: artículos de la lista pendiente en fila angosta (1024 px o móvil)
   Línea 1: casilla, artículo y quitar. Línea 2: cantidad, unidad, total pagado, precio y recetas,
   con sus rótulos visibles porque el encabezado de columnas se oculta. ---------- */
/* ---------- Listas de Compras: tabla de la lista pendiente (ancha). Casilla, unidad, recetas y quitar con
   ancho fijo para que Cantidad (con − / +) muestre su número completo; el encabezado usa las mismas columnas. ---------- */
[class*="st-key-lc_row_"] [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
}
[class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(1) { flex: 0 0 1.5rem !important; }
[class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(2) { flex: 4 1 0 !important; }
[class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(3) { flex: 3 1 0 !important; }
[class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(4) { flex: 0 0 4.5rem !important; }
[class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(5) { flex: 2 1 0 !important; }
[class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(6) { flex: 3 1 0 !important; }
[class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(7) { flex: 0 0 4rem !important; }
[class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(8) { flex: 0 0 2.75rem !important; }
/* Artículo sin marcar: cinco columnas. La tercera reúne cantidad, unidad, total y precio en una grilla con los mismos
   anchos que esas cuatro columnas (7.5rem = los 4.5rem de Unidad y las tres separaciones de 1rem). */
[class*="st-key-lc_row_"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5):last-child) > [data-testid="stColumn"]:nth-child(3) { flex: 8 1 7.5rem !important; }
[class*="st-key-lc_row_"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5):last-child) > [data-testid="stColumn"]:nth-child(4) { flex: 0 0 4rem !important; }
[class*="st-key-lc_row_"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5):last-child) > [data-testid="stColumn"]:nth-child(5) { flex: 0 0 2.75rem !important; }
/* Encabezado de la tabla: una sola pieza, con los anchos de las ocho columnas de arriba */
.ht-lc-cab {
  display: grid;
  grid-template-columns: 1.5rem minmax(0, 4fr) minmax(0, 3fr) 4.5rem minmax(0, 2fr) minmax(0, 3fr) 4rem 2.75rem;
  gap: 1rem;
  font-size: 0.875rem;
  font-weight: 600;
  color: var(--subtitle-color);
}
.ht-lc-datos {
  display: grid;
  grid-template-columns: minmax(0, 3fr) 4.5rem minmax(0, 2fr) minmax(0, 3fr);
  gap: 1rem;
  align-items: center;
}
[class*="st-key-lc_tabla_"] {
  container-type: inline-size;
}
/* Artículo recién quitado, con «Deshacer»: texto y botón en una línea, también en el teléfono */
[class*="st-key-lc_quitado_"] {
  flex-wrap: nowrap !important;
  padding: 0.6rem 0;
  border-bottom: 1px solid var(--border);
}
[class*="st-key-lc_quitado_"] > div:first-child {
  flex: 1 1 0 !important;
  min-width: 0 !important;
}
[class*="st-key-lc_quitado_"] > div:last-child {
  flex: none !important;
}
/* Título de cada pasillo (plegable): botón a todo el ancho, con el nombre a la izquierda */
[class*="st-key-lc_pas_"] button {
  justify-content: flex-start;
  min-height: 44px;
  padding: 0.5rem 0.25rem !important;
  border-bottom: 1px solid var(--border) !important;
  border-radius: 0 !important;
  text-align: left;
}
[class*="st-key-lc_pas_"] button > div {
  width: 100%;
  justify-content: flex-start;
}
[class*="st-key-lc_pas_"] button p {
  font-size: 1rem;
}
[class*="st-key-lc_todos_pas_"] {
  align-self: flex-end;
}
@media (hover: hover) and (pointer: fine) {
  [class*="st-key-lc_pas_"] button:hover {
    background-color: var(--antique-white) !important;
  }
}
@container (max-width: 50rem) {
  [class*="st-key-lc_tabla_"] > div:has(.ht-lc-cab) {
    display: none !important;
  }
  [class*="st-key-lc_row_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: 0.4rem 0.75rem !important;
    align-items: flex-end !important;
  }
  [class*="st-key-lc_row_"] [data-testid="stColumn"] {
    min-width: 0 !important;
    width: auto !important;
    flex: 0 0 auto !important;
  }
  [class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(1) { order: 1; align-self: center; flex: 0 0 1.5rem !important; overflow: visible; }
  [class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(2) { order: 2; flex: 1 1 calc(100% - 7rem) !important; align-self: center; }
  [class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(8) { order: 3; flex: 0 0 auto !important; align-self: center; }
  [class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(3) { order: 4; flex: 2 1 8.5rem !important; }
  [class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(4) { order: 5; flex: 0 0 auto !important; white-space: nowrap; }
  [class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(5) { order: 6; flex: 2 1 6rem !important; }
  [class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(6) { order: 7; flex: 3 1 5rem !important; }
  [class*="st-key-lc_row_"] [data-testid="stColumn"]:nth-child(7) { order: 8; flex: 0 0 auto !important; }
  /* Artículo sin marcar (sin campos): cantidad, unidad y total sobran, ya dice «Sugerido: 1 und» */
  .ht-lc-datos { display: block; }
  .ht-lc-datos > span:not(:last-child) { display: none; }
  [class*="st-key-lc_row_"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5):last-child) > [data-testid="stColumn"]:nth-child(3) { order: 7; flex: 3 1 5rem !important; }
  [class*="st-key-lc_row_"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5):last-child) > [data-testid="stColumn"]:nth-child(4) { order: 8; flex: 0 0 auto !important; }
  [class*="st-key-lc_row_"] [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(5):last-child) > [data-testid="stColumn"]:nth-child(5) { order: 3; flex: 0 0 auto !important; align-self: center; }
  [class*="st-key-lc_row_"] .ht-sin-precio {
    display: none;
  }
  /* Rótulos de Cantidad comprada y Total pagado (ocultos en la tabla ancha) */
  [class*="st-key-lc_row_"] [data-testid="stWidgetLabel"] {
    display: flex !important;
  }
  /* Separación entre artículos */
  [class*="st-key-lc_row_"] {
    border-bottom: 1px solid var(--border);
    padding-bottom: 0.6rem;
  }
}
/* ---------- Transacciones: el filtro "Tipo" del historial muestra todos sus valores (bajan de línea)
   y la × de cada valor tiene un área táctil mayor ---------- */
.st-key-fin_trx_tipos [role="group"] {
  max-height: none !important;
  height: auto !important;
  min-height: 40px;
}
.st-key-fin_trx_tipos [data-testid="stMultiSelectTagsContainer"] {
  min-width: 0 !important;  /* sin esto no se achica bajo el chip más ancho y saca los íconos del campo */
  flex-wrap: wrap !important;
  overflow: visible !important;
  height: auto !important;
  row-gap: 0.3rem;
  padding-top: 0.15rem;
  padding-bottom: 0.15rem;
}
/* Vacío ("Todos"): texto centrado y la misma altura que los demás filtros */
.st-key-fin_trx_tipos [data-testid="stMultiSelectTagsContainer"]:not(:has([aria-label^="Remove"])) input {
  margin-bottom: 0 !important;
}
.st-key-fin_trx_tipos [aria-label^="Remove"] {
  box-sizing: content-box;
  padding: 0.55rem 0.45rem;
  margin: -0.55rem -0.45rem -0.55rem -0.2rem;
}
/* ---------- Móvil: "Ordenar cuentas" con nombre y flechas en una fila; subcategorías con la × junto al nombre
   (en Despensa el selector de pasillo baja a su propia línea) ---------- */
@media (max-width: 640px) {
  [class*="st-key-fin_ordrow_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
    gap: 0.5rem !important;
  }
  [class*="st-key-fin_ordrow_"] [data-testid="stColumn"] {
    flex: 0 0 auto !important;
    min-width: 0 !important;
    width: auto !important;
  }
  [class*="st-key-fin_ordrow_"] [data-testid="stColumn"]:first-child {
    flex: 1 1 0 !important;
  }
  [class*="st-key-fin_subrow_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
    gap: 0.4rem 0.5rem !important;
  }
  [class*="st-key-fin_subrow_"] [data-testid="stColumn"] {
    min-width: 0 !important;
    width: auto !important;
  }
  [class*="st-key-fin_subrow_"] [data-testid="stColumn"]:first-child {
    flex: 1 1 calc(100% - 4rem) !important;
    order: 1;
  }
  [class*="st-key-fin_subrow_"] [data-testid="stColumn"]:last-child {
    flex: 0 0 auto !important;
    order: 2;
  }
  [class*="st-key-fin_subrow_"] [data-testid="stColumn"]:nth-child(2):not(:last-child) {
    flex: 1 1 100% !important;
    order: 3;
  }
}
/* ---------- Móvil: filas de solo métricas de a dos por fila (la tercera ocupa el ancho). No aplica a filas
   que también tienen botones o campos; el ícono de ayuda de una métrica no cuenta como botón. ---------- */
@media (max-width: 640px) {
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]):not(:has(> [data-testid="stColumn"] :is([data-testid="stButton"], [data-testid="stPopover"], [data-testid="stDownloadButton"], input, textarea, [data-testid="stSelectbox"]))) {
    flex-wrap: wrap !important;
    gap: 1rem 0.75rem !important;
  }
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]):not(:has(> [data-testid="stColumn"] :is([data-testid="stButton"], [data-testid="stPopover"], [data-testid="stDownloadButton"], input, textarea, [data-testid="stSelectbox"]))) > [data-testid="stColumn"] {
    flex: 1 1 calc(50% - 0.375rem) !important;
    min-width: calc(50% - 0.375rem) !important;
    width: auto !important;
  }
  /* Opciones de botones (st.segmented_control / st.pills): menos relleno para que dos opciones quepan en una línea */
  [data-testid="stButtonGroup"] button {
    padding-left: 0.6rem !important;
    padding-right: 0.6rem !important;
  }
}
/* ---------- Carga de archivos en español: Streamlit no permite cambiar estos textos. Las plantillas de carga
   masiva solo aceptan XLSX y CSV (views/common.py); si se agrega otro tipo, actualizar el texto. ---------- */
[data-testid="stFileUploaderDropzone"] button p {
  font-size: 0 !important;
}
[data-testid="stFileUploaderDropzone"] button p::after {
  content: "Subir archivo";
  font-size: 0.875rem;
}
[data-testid="stFileUploaderDropzoneInstructions"] span {
  font-size: 0 !important;
}
[data-testid="stFileUploaderDropzoneInstructions"] span::after {
  content: "Hasta 200 MB por archivo · XLSX, CSV";
  font-size: 0.875rem;
}
/* ---------- Montos: sin los botones − / + (nadie sube un monto de $ 100 en $ 100) ----------
   Los campos de dinero usan step de 100 o más; cantidades, cuotas y tasas usan steps menores y los conservan. */
[data-testid="stNumberInputContainer"]:has(input[step="100"]) [data-testid^="stNumberInputStep"],
[data-testid="stNumberInputContainer"]:has(input[step="1000"]) [data-testid^="stNumberInputStep"],
[data-testid="stNumberInputContainer"]:has(input[step="10000"]) [data-testid^="stNumberInputStep"],
[data-testid="stNumberInputContainer"]:has(input[step="100000"]) [data-testid^="stNumberInputStep"],
[data-testid="stNumberInputContainer"]:has(input[step="1000000"]) [data-testid^="stNumberInputStep"] {
  display: none !important;
}
/* ---------- Mis Cuentas: grilla de tarjetas de cuenta ----------
   Todas las tarjetas van en una sola fila de columnas que se envuelve según el ancho de la grilla
   (container query): 3 por fila desde 760 px, 2 por debajo y 1 por debajo de 480 px. */
.st-key-cta_grid {
  container-type: inline-size;
}
.st-key-cta_grid > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 1rem !important;
}
.st-key-cta_grid > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 0 0 calc((100% - 2rem) / 3) !important;
}
@container (max-width: 760px) {
  .st-key-cta_grid > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
    flex-basis: calc((100% - 1rem) / 2) !important;
  }
}
@container (max-width: 480px) {
  .st-key-cta_grid > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
    flex-basis: 100% !important;
  }
}
/* ---------- Mis Cuentas: métricas de la tarjeta de cuenta (Deuda/Cupo, Saldo total/Disponible) ----------
   Lado a lado mientras cada una tenga al menos 7rem; si la tarjeta es más angosta se apilan, en vez de que
   Streamlit encoja el valor hasta volverlo ilegible y corte la etiqueta. */
[class*="st-key-cta_met_"] [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 0.5rem !important;
}
[class*="st-key-cta_met_"] [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 7rem !important;
}
/* Botones "Abrir CDT" y "Opciones" de la cuenta: lado a lado si caben (7.5rem cada uno), si no apilados. */
[class*="st-key-cta_acc_"] [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 0.5rem !important;
}
[class*="st-key-cta_acc_"] [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 7.5rem !important;
}
/* ---------- Métricas (todas las vistas): etiqueta y texto inferior pasan a otra línea en vez de "…" ----------
   El valor sigue en una línea (Streamlit lo encoge para que quepa); solo cred_ind_* le permite partirse. */
[data-testid="stMetricLabel"] .stMarkdownEllipsis,
[data-testid="stMetricLabel"] p,
[data-testid="stMetricDelta"] .stMarkdownEllipsis,
[data-testid="stMetricDelta"] p {
  white-space: normal !important;
  overflow: visible !important;
  text-overflow: clip !important;
  word-break: normal !important;
  overflow-wrap: normal !important;
}
/* ---------- Vistas con dos columnas 3:2 (Presupuestos; Categorías y Etiquetas) ----------
   Lado a lado si caben con 26rem y 20rem (escritorio); si no (tablet, 1024 px), la columna derecha baja debajo. */
.st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
.st-key-cat_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 1rem !important;
}
.st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
.st-key-cat_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 3 1 26rem !important;
}
.st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2),
.st-key-cat_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {
  flex: 2 1 20rem !important;
}
/* Encabezado "Compras registradas": el interruptor "Ver anuladas" toma el ancho de su texto. */
.st-key-tcr_hdr [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
}
.st-key-tcr_hdr [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 10rem !important;
}
.st-key-tcr_hdr [data-testid="stColumn"]:nth-child(2) {
  flex: 0 0 auto !important;
}
/* ---------- Préstamos: "Con fecha de pago" pasa a dos líneas en vez de cortarse ---------- */
[class*="st-key-pre_fila_"] label .stMarkdownEllipsis,
[class*="st-key-pre_fila_"] label .stMarkdownEllipsis p {
  white-space: normal !important;
  overflow: visible !important;
  text-overflow: clip !important;
}
/* ---------- Créditos (y encabezado de Préstamos y CDT) ----------
   Encabezado: el botón Editar toma el ancho de su texto. */
:is([class*="st-key-cred_cab_"], [class*="st-key-prs_cab_"], [class*="st-key-cdt_cab_"]) [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
}
:is([class*="st-key-cred_cab_"], [class*="st-key-prs_cab_"], [class*="st-key-cdt_cab_"]) [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 0 !important;
}
:is([class*="st-key-cred_cab_"], [class*="st-key-prs_cab_"], [class*="st-key-cdt_cab_"]) [data-testid="stColumn"]:nth-child(2) {
  flex: 0 0 auto !important;
}
/* Indicadores: el valor puede ocupar dos líneas ("17 años y 9 meses"). */
[class*="st-key-cred_ind_"] [data-testid="stMetricValue"] .stMarkdownEllipsis,
[class*="st-key-cred_ind_"] [data-testid="stMetricValue"] p {
  white-space: normal !important;
  overflow: visible !important;
  text-overflow: clip !important;
}
/* Con la proyección de abonos a la vista (segunda pestaña, tabla desplegada) no van los botones del crédito real */
[data-testid="stLayoutWrapper"]:has(> [class*="st-key-cred_tabla_"] details[open] [role="tab"]:nth-of-type(2)[aria-selected="true"])
  ~ [data-testid="stLayoutWrapper"]:has(> [class*="st-key-cred_acc_"]) {
  display: none !important;
}
/* Pagar cuota / Abono a capital / Actualizar extracto: en fila si caben con 13rem, si no bajan. */
:is([class*="st-key-cred_acc_"], [class*="st-key-cdt_acc_"]) [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 0.5rem !important;
}
:is([class*="st-key-cred_acc_"], [class*="st-key-cdt_acc_"]) [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 13rem !important;
}
/* Créditos (cuatro botones): cada uno toma el ancho de su texto y crece; bajan de fila solo si no caben. */
[class*="st-key-cred_acc_"] [data-testid="stColumn"] {
  flex: 1 1 auto !important;
}
/* ---------- Mis Cuentas: cada bolsillo (barra + Opciones) en una sola fila ----------
   En todos los anchos: el botón toma el ancho de su texto ("Opciones" nunca se corta) y la barra el
   resto. Si la tarjeta es tan angosta que la barra quedaría por debajo de 6rem, el botón baja de fila.
   Igual en Categorías y Etiquetas: cada etiqueta con su botón Eliminar (etq_row_*). */
[class*="st-key-bol_row_"] [data-testid="stHorizontalBlock"],
[class*="st-key-etq_row_"] [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  gap: 0.25rem 0.5rem !important;
}
[class*="st-key-bol_row_"] [data-testid="stColumn"],
[class*="st-key-etq_row_"] [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 1 1 6rem !important;
}
[class*="st-key-bol_row_"] [data-testid="stColumn"]:nth-child(2),
[class*="st-key-etq_row_"] [data-testid="stColumn"]:nth-child(2) {
  flex: 0 0 auto !important;
}
/* ---------- Transacciones: filtros del historial (Tipo, Periodo, Cuenta, Ver anuladas) ----------
   En una fila si caben; si no, el interruptor "Ver anuladas" baja a su propia línea con el texto completo. */
.st-key-trx_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
  flex-wrap: wrap !important;
  row-gap: 0.5rem !important;
}
.st-key-trx_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
  min-width: 0 !important;
  width: auto !important;
  flex: 2 1 7rem !important;
}
.st-key-trx_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(1) {
  flex: 3 1 16rem !important;
}
.st-key-trx_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {  /* Periodo: "20 nov – 19 dic 26" completo */
  flex: 2.5 1 9rem !important;
}
.st-key-trx_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(4) {
  flex: 0 0 auto !important;
}
/* Teléfono: tarjeta del historial con menos relleno (la tabla gana ancho) y título en una línea */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-trx_filtros) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-trx_filtros) > [data-testid="stElementContainer"] h4 {
    font-size: 1.2rem !important;
    padding: 0 0 0.75rem !important;
  }
  .st-key-trx_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    column-gap: 0.6rem !important;
  }
  /* Periodo en su línea; debajo, Cuenta y "Ver anuladas" */
  .st-key-trx_filtros > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) {
    flex-basis: 100% !important;
  }
}
/* ---------- Transacciones: "Registro rápido" y "Transferencia" en el teléfono ----------
   Tipo, las cuentas y Descripción ocupan toda la línea; Monto | Fecha y Categoría | Subcategoría van de a dos. */
@media (max-width: 640px) {
  /* (ya no están en una tarjeta sino en su ventana corrediza: solo el espacio entre campos) */
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > :is(.st-key-fin_mov_fila_1, .st-key-fin_tra_fila_1)) {
    gap: 0.6rem !important;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > :is(.st-key-fin_mov_fila_1, .st-key-fin_tra_fila_1)) > [data-testid="stElementContainer"] h4 {
    font-size: 1.2rem !important;
    padding: 0 0 0.5rem !important;
  }
  :is([class*="st-key-fin_mov_fila_"], [class*="st-key-fin_tra_fila_"]) [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem !important;
  }
  :is([class*="st-key-fin_mov_fila_"], [class*="st-key-fin_tra_fila_"]) [data-testid="stColumn"] {
    width: auto !important;
    min-width: 0 !important;
  }
  [class*="st-key-fin_mov_fila_"] [data-testid="stColumn"]:nth-child(1),
  .st-key-fin_tra_fila_1 [data-testid="stColumn"],
  .st-key-fin_tra_fila_2 [data-testid="stColumn"]:nth-child(3) {
    grid-column: 1 / -1;
  }
  /* "Ingreso / Gasto" se entiende sin el rótulo "Tipo"; los lectores de pantalla lo siguen leyendo */
  .st-key-fin_mov_tipo [data-testid="stWidgetLabel"]:first-child {
    position: absolute;
    width: 1px;
    height: 1px;
    min-height: 0;
    margin: 0;
    overflow: hidden;
    clip-path: inset(50%);
  }
}
/* En las ventanas corredizas de Tarjetas sobra ancho: las filas "_par2_" van de a dos también en escritorio. */
:is([class*="st-key-tcr_drawer_"], .st-key-trx_tcr_opciones) [class*="_par2_"]:not(:has(> [data-testid="stLayoutWrapper"])) {
  display: grid !important;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1rem !important;
}
/* ---------- Tarjetas: formularios en el teléfono ----------
   Las filas con "_par2_" en su key ponen dos campos por línea. Sirve para filas de st.columns y para
   contenedores con los campos uno debajo del otro (que en escritorio siguen así). */
@media (max-width: 640px) {
  /* Nueva compra y Pagar van en su ventana corrediza: solo el espacio entre campos. */
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > :is(.st-key-tcr_compra_par2_valor, .st-key-tcr_pago_par2_monto)) {
    gap: 0.6rem !important;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-tcr_hdr) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  .st-key-tcr_hdr h4 {
    font-size: 1.2rem !important;
    padding: 0 0 0.5rem !important;
  }
  [class*="_par2_"]:not(:has(> [data-testid="stLayoutWrapper"])),
  [class*="_par2_"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem !important;
  }
  [class*="_par2_"] [data-testid="stColumn"] {
    width: auto !important;
    min-width: 0 !important;
  }
  /* "Pagar": sin la modalidad "Otro valor" la primera columna va vacía y dejaría un hueco.
     (st.popover no va dentro de stElementContainer: por eso también se busca "button") */
  [class*="_par2_"] [data-testid="stColumn"]:not(:has([data-testid="stElementContainer"], button)) {
    display: none;
  }
}
/* ---------- Recurrentes: formularios en el teléfono (usa también las filas "_par2_" de arriba) ---------- */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="st-key-rcr_cab_"]) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  [class*="st-key-rcr_cab_"] h4 {
    font-size: 1.2rem !important;
    padding: 0 0 0.5rem !important;
  }
  .st-key-rcr_cab_pend [data-testid="stColumn"]:not(:has([data-testid="stElementContainer"])) {
    display: none;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="_rcr_tipo"]),
  [class*="_rcr_tipo"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    gap: 0.6rem !important;
  }
  /* Toda la línea: la cuenta, el nombre de cada pendiente y su monto (si debajo van los botones) */
  [class*="_par2_clase"] [data-testid="stColumn"]:nth-child(1),
  [class*="st-key-rcr_pend_par2_"] [data-testid="stColumn"]:nth-child(1),
  [class*="st-key-rcr_pend_par2_"]:has(button) [data-testid="stColumn"]:nth-child(2) {
    grid-column: 1 / -1;
  }
  /* "Ingreso / Gasto" se entiende sin el rótulo "Tipo"; los lectores de pantalla lo siguen leyendo */
  [class*="_rcr_tipo"] [data-testid="stColumn"]:nth-child(1) [data-testid="stWidgetLabel"]:first-child {
    position: absolute;
    width: 1px;
    height: 1px;
    min-height: 0;
    margin: 0;
    overflow: hidden;
    clip-path: inset(50%);
  }
}
/* Tableta: nombre | monto arriba y "Registrar" | "Omitir" debajo, para que no se corten los textos */
@media (min-width: 641px) and (max-width: 1200px) {
  [class*="st-key-rcr_pend_par2_"] [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.5rem 1rem !important;
  }
  .st-key-rcr_cab_pend [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr) auto;
  }
  :is([class*="st-key-rcr_pend_par2_"], .st-key-rcr_cab_pend) [data-testid="stColumn"] {
    width: auto !important;
    min-width: 0 !important;
  }
}
/* ---------- Presupuestos ----------
   Los st.form ya están dentro de una tarjeta o de un popover: sin marco propio pegado a los campos. */
.st-key-pre_cols [data-testid="stForm"],
[data-testid="stPopoverBody"]:has([class*="st-key-pre_del_"]) [data-testid="stForm"] {
  border: none !important;
  box-shadow: none !important;
  background-color: transparent !important;
}
/* En el teléfono (usa también las filas "_par2_") */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-pre_par2_periodo),
  .st-key-pre_cols [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"][data-test-scroll-behavior]:not([class*="st-key-"]) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  .st-key-pre_cols h4 {
    font-size: 1.2rem !important;
    padding: 0 0 0.5rem !important;
  }
  .st-key-pre_cols [data-testid="stForm"] [data-testid="stVerticalBlock"] {
    gap: 0.6rem !important;
  }
  /* "2026" y "Diciembre" se entienden sin rótulo; los lectores de pantalla lo siguen leyendo */
  .st-key-pre_par2_periodo [data-testid="stWidgetLabel"] {
    position: absolute;
    width: 1px;
    height: 1px;
    min-height: 0;
    margin: 0;
    overflow: hidden;
    clip-path: inset(50%);
  }
  /* "Nombre de la subcategoría" ocupa dos líneas: los dos campos se alinean por abajo */
  .st-key-pre_def_par2_nueva > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    align-items: end;
  }
  .st-key-pre_def_par2_monto {
    align-items: end !important;
  }
  .st-key-pre_def_par2_monto button[data-testid="stBaseButton-primaryFormSubmit"] {
    width: 100%;
  }
  /* Una sola columna con las tarjetas de ambas: las de la derecha ("Por etiqueta") quedan al final. */
  .st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    flex-direction: column !important;
    flex-wrap: nowrap !important;
    gap: 1rem !important;
  }
  .st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
  .st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {
    display: contents !important;
  }
  .st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] {
    width: 100%;
    flex: none !important;
  }
  .st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"]:has([class*="st-key-pre_ejec_"]) {
    order: 2;
  }
  .st-key-pre_cols > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:nth-child(2) > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] {
    order: 3;
  }
  /* Cada rubro: "Editar" a la derecha del nombre, en vez de una línea aparte */
  [class*="st-key-pre_ejec_"] [data-testid="stHorizontalBlock"] {
    position: relative;
  }
  [class*="st-key-pre_ejec_"] [data-testid="stColumn"]:nth-child(1) [data-testid="stVerticalBlock"] {
    gap: 0.25rem !important;
  }
  [class*="st-key-pre_ejec_"] [data-testid="stColumn"]:nth-child(1) [data-testid="stElementContainer"]:first-child {
    display: flex;
    align-items: center;
    min-height: 44px;
    padding-right: 7rem;
  }
  [class*="st-key-pre_ejec_"] [data-testid="stColumn"]:nth-child(2) {
    position: absolute;
    top: 0;
    right: 0;
    width: 6.5rem !important;
    min-width: 0 !important;
    flex: none !important;
  }
}
/* ---------- Categorías y Etiquetas ----------
   Igual que en Presupuestos, los st.form van sin marco propio. */
.st-key-cat_cols [data-testid="stForm"],
.st-key-fin_mov_armar [data-testid="stForm"],
.st-key-art_drawer_comunes [data-testid="stForm"],
[class*="st-key-cat_drawer_"] [data-testid="stForm"] {
  border: none !important;
  box-shadow: none !important;
  background-color: transparent !important;
}
/* En esas dos ventanas el campo crece con lo elegido: el tope de alto de Streamlit escondía parte de la lista. */
[data-testid="stForm"] :is([class*="st-key-art_comunes_"], [class*="st-key-cat_armar_"]) [data-testid="stMultiSelect"] [role="group"] {
  max-height: none !important;
}
/* «Arma tus categorías» y «Elige tus productos»: una línea entre un grupo y el siguiente. */
[data-testid="stForm"] .stVerticalBlock[class*="st-key-art_comunes_"],
[data-testid="stForm"] .stVerticalBlock[class*="st-key-cat_armar_"] {
  gap: 0.75rem !important;
  padding-bottom: 1.25rem;
  border-bottom: 1px solid #E2E8F0;
}
/* En las ventanas corredizas sobra ancho: Rubro | Color en una línea también en escritorio. */
[class*="st-key-cat_drawer_"] [class*="st-key-cat_rubro_"] {
  display: grid !important;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 1rem !important;
}
[class*="st-key-cat_drawer_"] [class*="st-key-cat_rubro_"] > [data-testid="stElementContainer"] {
  width: auto !important;
  min-width: 0;
}
@media (max-width: 640px) {
  .st-key-cat_cols [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"][data-test-scroll-behavior]:not([class*="st-key-"]) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  .st-key-cat_cols h4 {
    font-size: 1.2rem !important;
    padding: 0 0 0.5rem !important;
  }
  .st-key-cat_cols [data-testid="stMarkdownContainer"]:has(h4) {
    margin-bottom: 0 !important;  /* el -1rem de Streamlit pegaba el título a la primera categoría */
  }
  .st-key-cat_cols [data-testid="stForm"] [data-testid="stVerticalBlock"],
  .st-key-cat_cols [data-testid="stExpanderDetails"] > [data-testid="stVerticalBlock"],
  [class*="st-key-cat_drawer_"] [data-testid="stVerticalBlock"] {
    gap: 0.6rem !important;
  }
  /* Rubro | Color y Nueva subcategoría | Agregar: el segundo toma solo el ancho que necesita */
  [class*="st-key-cat_rubro_"],
  [class*="st-key-cat_fila_sub_"] [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 0.6rem !important;
  }
  [class*="st-key-cat_rubro_"] > [data-testid="stElementContainer"] {
    width: auto !important;
    min-width: 0;
  }
  [class*="st-key-cat_fila_sub_"] [data-testid="stColumn"] {
    width: auto !important;
    min-width: 0 !important;
  }
  /* "Ingreso / Gasto" se entiende sin el rótulo "Tipo"; los lectores de pantalla lo siguen leyendo */
  .st-key-cat_nueva_tipo [data-testid="stWidgetLabel"]:first-child {
    position: absolute;
    width: 1px;
    height: 1px;
    min-height: 0;
    margin: 0;
    overflow: hidden;
    clip-path: inset(50%);
  }
}
/* ---------- Créditos: formularios ----------
   "Editar" es un st.form dentro de su ventana corrediza: sin marco propio. En las ventanas sobra ancho:
   las filas "_par2_" sin columnas (Monto | Fecha del abono, Entidad | Número) van de a dos también en escritorio. */
[class*="st-key-cred_drawer_"] [class*="_par2_"]:not(:has(> [data-testid="stLayoutWrapper"])) {
  display: grid !important;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1rem !important;
}
.st-key-cred_drawer_editar [data-testid="stForm"] {
  border: none !important;
  box-shadow: none !important;
  background-color: transparent !important;
}
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > :is(.st-key-cred_resumen, [class*="st-key-cred_cab_"])) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  [class*="st-key-cred_cab_"] h4 {
    font-size: 1.2rem !important;
    padding: 0 !important;
  }
  /* Contenedor "_grupo2_": sus filas de st.columns se funden en una sola grilla de dos campos por línea */
  [class*="_grupo2_"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem !important;
    align-items: end;
  }
  [class*="_grupo2_"] > [data-testid="stLayoutWrapper"],
  [class*="_grupo2_"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    display: contents !important;
  }
  [class*="_grupo2_"] [data-testid="stColumn"] {
    width: auto !important;
    min-width: 0 !important;
  }
  /* Toda la línea: el nombre, y el último campo de los grupos impares */
  [class*="_grupo2_datos"] [data-testid="stColumn"]:first-child,
  :is([class*="_grupo2_valores"], [class*="_grupo2_curso"]) > [data-testid="stLayoutWrapper"]:last-child [data-testid="stColumn"]:last-child {
    grid-column: 1 / -1;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="_grupo2_"]),
  [class*="st-key-cred_drawer_"] [data-testid="stVerticalBlock"] {
    gap: 0.6rem !important;
  }
}
/* ---------- Préstamos ----------
   En las ventanas corredizas sobra ancho: las filas "_par2_" sin columnas (Nota | Interés, Fecha | Nota del pago,
   Saldar todo | Confirmar) van de a dos también en escritorio. */
[class*="st-key-prs_drawer_"] [class*="_par2_"]:not(:has(> [data-testid="stLayoutWrapper"])) {
  display: grid !important;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1rem !important;
  align-items: end;
}
/* ---------- Préstamos: formularios en el teléfono (usa también las filas "_par2_") ---------- */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > :is([class*="st-key-prs_resumen_"], [class*="st-key-prs_cab_"])) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  [class*="st-key-prs_cab_"] h4 {
    font-size: 1.2rem !important;
    padding: 0 !important;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="st-key-pre_fila_"]),
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="st-key-pre_fila_"]) > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
  [class*="_sin_tasa"] [data-testid="stHorizontalBlock"],
  [class*="st-key-prs_drawer_"] [data-testid="stVerticalBlock"] {
    gap: 0.6rem !important;
  }
  /* Monto y fecha en una línea; debajo, "Con fecha de pago" con su fecha al lado */
  [class*="st-key-pre_fila_"] [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem !important;
  }
  [class*="st-key-pre_fila_"] [data-testid="stColumn"] {
    width: auto !important;
    min-width: 0 !important;
  }
  [class*="st-key-pre_fila_"] [data-testid="stColumn"]:nth-child(3) {
    grid-column: 1 / -1;
  }
  [class*="st-key-pre_fila_"] [data-testid="stColumn"]:nth-child(3) > [data-testid="stVerticalBlock"] {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    align-items: center;
    gap: 0.6rem !important;
  }
  /* Apagada no hay fecha al lado: el texto usa toda la línea */
  [class*="st-key-pre_fila_"] [data-testid="stColumn"]:nth-child(3):not(:has([data-testid="stDateInput"])) > [data-testid="stVerticalBlock"] {
    grid-template-columns: minmax(0, 1fr);
  }
}
/* ---------- CDT: formularios ----------
   "Editar" es un st.form dentro de su ventana corrediza: sin marco propio. En las ventanas sobra ancho: las
   filas "_par2_" sin columnas (Neto | Fecha, Intereses | Fecha, Entidad | Número) van de a dos también en escritorio. */
[class*="st-key-cdt_drawer_"] [class*="_par2_"]:not(:has(> [data-testid="stLayoutWrapper"])) {
  display: grid !important;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1rem !important;
  align-items: end;
}
.st-key-cdt_drawer_editar [data-testid="stForm"] {
  border: none !important;
  box-shadow: none !important;
  background-color: transparent !important;
}
/* En el teléfono (usa también las filas "_par2_" y el grupo "_grupo2_") */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > :is([class*="st-key-cdt_resumen_"], [class*="st-key-cdt_cab_"], [class*="_grupo2_cdt"])) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  [class*="st-key-cdt_cab_"] h4 {
    font-size: 1.2rem !important;
    padding: 0 !important;
  }
  /* El diálogo ya es una tarjeta: sin marco interno los campos ganan ancho */
  [role="dialog"] [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="_grupo2_cdt"]) {
    padding: 0 !important;
    border: none !important;
    box-shadow: none !important;
  }
  [class*="st-key-cdt_drawer_"] [data-testid="stVerticalBlock"] {
    gap: 0.6rem !important;
  }
  /* Sin intereses por cobrar el primer botón no existe: su columna vacía dejaría un hueco */
  [class*="st-key-cdt_acc_"] [data-testid="stColumn"]:not(:has(button)) {
    display: none;
  }
}
/* ---------- Mis Cuentas: formularios ----------
   Los st.form de "Opciones" van en una ventana corrediza: sin marco propio. En la cuenta, una línea los separa. */
:is(.st-key-cta_drawer_opciones, .st-key-cta_drawer_bolsillo) [data-testid="stForm"] {
  border: none !important;
  border-radius: 0 !important;
  box-shadow: none !important;
  background-color: transparent !important;
}
.st-key-cta_drawer_opciones :not(:first-child) > [data-testid="stForm"] {
  border-top: 1px solid var(--border) !important;
  padding-top: 0.75rem !important;
}
/* En el teléfono (usa también las filas "_par2_" y el grupo "_grupo2_") */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > :is([class*="st-key-cta_resumen_"], [class*="st-key-cta_met_"], [class*="st-key-cta_acc_"], .st-key-cta_nueva_grupo2_cuenta)) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-cta_nueva_grupo2_cuenta) h4 {
    font-size: 1.2rem !important;
    padding: 0 0 0.5rem !important;
  }
  :is(.st-key-cta_drawer_opciones, .st-key-cta_drawer_bolsillo) [data-testid="stVerticalBlock"] {
    gap: 0.6rem !important;
  }
  :is(.st-key-cta_drawer_opciones, .st-key-cta_drawer_bolsillo) hr {
    margin: 0.25rem 0 !important;
  }
  /* Campo con su botón al lado: el botón se alinea con el campo, no con el rótulo */
  :is([class*="st-key-cta_conv_par2_"], [class*="st-key-bol_ren_par2_"], [class*="st-key-bol_mov_par2_"]) {
    align-items: end;
  }
  /* Nueva cuenta: nombre y cuota de manejo (fila 4, solo tarjetas) usan toda la línea; sin columnas vacías */
  .st-key-cta_nueva_grupo2_cuenta > [data-testid="stLayoutWrapper"]:is(:first-child, :nth-child(4)) [data-testid="stColumn"]:first-child {
    grid-column: 1 / -1;
  }
  /* Fila 2 (moneda, saldo inicial y titular): cada campo usa toda la línea para que el texto no se corte */
  .st-key-cta_nueva_grupo2_cuenta > [data-testid="stLayoutWrapper"]:nth-child(2) [data-testid="stColumn"] {
    grid-column: 1 / -1;
  }
  :is(.st-key-cta_nueva_grupo2_cuenta, .st-key-cta_nueva_disponible) [data-testid="stColumn"]:not(:has([data-testid="stElementContainer"])) {
    display: none;
  }
  /* Ordenar cuentas: criterio y "Aplicar" en una fila */
  .st-key-fin_orden_auto [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
    gap: 0.6rem !important;
  }
  .st-key-fin_orden_auto [data-testid="stColumn"] {
    min-width: 0 !important;
    width: auto !important;
    flex: 1 1 0 !important;
  }
  .st-key-fin_orden_auto [data-testid="stColumn"]:nth-child(2) {
    flex: 0 0 auto !important;
  }
}
/* ---------- Planificador: tarjetas de cada día y ventanas corredizas ----------
   Los formularios de las ventanas, sin marco propio (quedaba pegado a los campos) */
[class*="st-key-menu_drawer_"] [data-testid="stForm"] {
  border: none !important;
  box-shadow: none !important;
  background-color: transparent !important;
}
/* En el teléfono (usa también las filas "_par2_") */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > :is(.st-key-menu_rango, .st-key-menu_semana, .st-key-menu_conf_par2_botones, [class*="st-key-menu_dia_"])) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  [class*="st-key-menu_dia_"] h3,
  .st-key-menu_semana h4,
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-menu_conf_par2_botones) h4 {
    font-size: 1.2rem !important;
    padding: 0 !important;
  }
  /* El margen inferior negativo de Streamlit haría que lo de abajo pise los títulos y los rótulos Lu…Do */
  :is([class*="st-key-menu_dia_"], .st-key-menu_semana, .st-key-menu_cal_grid) [data-testid="stMarkdownContainer"],
  [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-menu_conf_par2_botones) > [data-testid="stElementContainer"] > [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"] {
    margin-bottom: 0 !important;
  }
  :is(.st-key-menu_drawer_asignar, .st-key-menu_drawer_editar) [data-testid="stForm"] [data-testid="stVerticalBlock"] {
    gap: 0.6rem !important;
  }
  .st-key-menu_cal_grid {
    gap: 0.3rem !important;
  }
  .st-key-menu_cal_nav [data-testid="stColumn"]:nth-child(2) {
    flex: 4 1 0 !important;
  }
  .st-key-menu_cal_pie [data-testid="stColumn"]:nth-child(2) {
    flex: 0 0 5rem !important;
  }
  .st-key-menu_copia [data-testid="stHorizontalBlock"] {
    gap: 0.6rem !important;
  }
  /* Confirmación: "Sí, agregar" en toda la línea y las otras dos opciones debajo */
  .st-key-menu_conf_par2_botones [data-testid="stColumn"]:nth-child(1) {
    grid-column: 1 / -1;
  }
}
/* ---------- Planificador: semana en grilla (días × momentos) ---------- */
[class*="st-key-menu_grilla_"] {
  overflow-x: auto;
}
[class*="st-key-menu_grilla_"] [data-testid="stMarkdownContainer"] {
  margin-bottom: 0 !important;
}
.ht-dia-libre {
  display: none;
}
/* Ventana de una comida: sin el margen negativo de Streamlit, que pegaba la tarjeta al botón */
.st-key-menu_drawer_editar > [data-testid="stElementContainer"] [data-testid="stMarkdownContainer"] {
  margin-bottom: 0 !important;
}
/* Pantallas anchas: cada columna trae el encabezado y una casilla por momento; con display: contents esas casillas
   quedan en una sola grilla que se llena de arriba abajo, y así las filas se alinean entre días. Cada día mide al
   menos 5.5rem y lo que ocupe su palabra más larga («Trasnochada»): si no caben todos, la grilla se desplaza de lado. */
@media (min-width: 641px) {
  [class*="st-key-menu_grilla_"] [data-testid="stHorizontalBlock"] {
    display: grid !important;
    grid-auto-flow: column;
    grid-template-columns: 6.5rem;
    grid-auto-columns: minmax(min-content, 1fr);
    gap: 0 !important;
  }
  .st-key-menu_grilla_3 [data-testid="stHorizontalBlock"] {
    grid-template-rows: repeat(4, auto);
  }
  .st-key-menu_grilla_4 [data-testid="stHorizontalBlock"] {
    grid-template-rows: repeat(5, auto);
  }
  [class*="st-key-menu_grilla_"] [data-testid="stColumn"],
  [class*="st-key-menu_grilla_"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {
    display: contents !important;
  }
  [class*="st-key-menu_grilla_"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > * {
    width: auto !important;
    min-width: 5.5rem;
    padding: 0.35rem 0.3rem 0.35rem 0;
    border-bottom: 1px solid var(--border);
  }
  /* Streamlit permite partir las palabras; así min-content no las contaría */
  :is([class*="st-key-menu_comida_"], [class*="st-key-menu_hecha_"]) button p {
    overflow-wrap: normal;
    word-break: normal;
  }
  [class*="st-key-menu_cel_"] {
    gap: 0.25rem !important;
  }
  /* El momento queda fijo si la grilla se desplaza de lado */
  [class*="st-key-menu_grilla_"] [data-testid="stColumn"]:first-child > [data-testid="stVerticalBlock"] > * {
    position: sticky;
    left: 0;
    z-index: 1;
    background-color: var(--pure-white);
  }
}
/* Teléfono: un bloque por día con sus comidas, el momento a la izquierda; las casillas vacías no se ven */
@media (max-width: 640px) {
  [class*="st-key-menu_grilla_"] [data-testid="stHorizontalBlock"] {
    gap: 0 !important;
  }
  [class*="st-key-menu_grilla_"] [data-testid="stColumn"]:first-child,
  [class*="st-key-menu_grilla_"] [data-testid="stElementContainer"]:has(.ht-ini-vacio) {
    display: none;
  }
  [class*="st-key-menu_grilla_"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {
    gap: 0.3rem !important;
    padding: 0.6rem 0;
    border-bottom: 1px solid var(--border);
  }
  [class*="st-key-menu_grilla_"] [data-testid="stColumn"]:last-child > [data-testid="stVerticalBlock"] {
    border-bottom: none;
  }
  .ht-dia-libre {
    display: inline;
    margin-left: 0.6rem;
    font-weight: 400;
    letter-spacing: 0;
    text-transform: none;
    color: var(--subtitle-color);
  }
  [class*="st-key-menu_cel_"] {
    position: relative;
    padding-left: 5.5rem;
    gap: 0.25rem !important;
  }
  [class*="st-key-menu_cel_"]::before {
    position: absolute;
    left: 0;
    top: 50%;
    transform: translateY(-50%);
    font-size: 0.8rem;
    font-weight: 600;
    color: var(--subtitle-color);
  }
  [class*="st-key-menu_cel_D_"]::before { content: "Desayuno"; }
  [class*="st-key-menu_cel_A_"]::before { content: "Almuerzo"; }
  [class*="st-key-menu_cel_C_"]::before { content: "Cena"; }
  [class*="st-key-menu_cel_S_"]::before { content: "Snack"; }
  :is([class*="st-key-menu_comida_"], [class*="st-key-menu_hecha_"]) button {
    min-height: 2.75rem !important;
  }
  :is([class*="st-key-menu_comida_"], [class*="st-key-menu_hecha_"]) button p {
    font-size: 0.9rem;
  }
}
.st-key-art_cab {
  background-color: var(--pure-white);
  border-bottom: 1px solid var(--border);
  padding: 0.25rem 0;
}
/* Títulos de columna en gris pequeño; los que ordenan son botones y llevan su flecha al lado. */
.st-key-art_cab [data-testid="stMarkdownContainer"] p {
  font-size: 0.8rem;
  font-weight: 500;
  color: var(--subtitle-color);
}
.st-key-art_cab button {
  gap: 0.25rem;
}
.st-key-art_cab button [data-testid="stIconMaterial"] {
  font-size: 0.95rem;
  color: var(--steel-mist);
}
.ht-card-title {
  font-family: 'Inter', sans-serif;
  font-size: 0.7rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 1.2px;
  color: var(--label-color);
  margin-bottom: 0.75rem;
}
.ht-section-title {
  font-family: 'Playfair Display', serif;
  font-size: 1.35rem;
  font-weight: 700;
  color: var(--slate-charcoal);
  margin: 1.25rem 0 0.25rem 0;
}
/* Dashboard en móvil: las secciones van en el mismo orden que en pantallas anchas, una debajo de otra. */
@media (max-width: 640px) {
  /* Calendario: solo la semana de hoy y la siguiente; el mes completo está en «Abrir calendario» */
  .st-key-ini_cal_grid > [data-testid="stLayoutWrapper"]:has([class*="st-key-ini_cd_"]):not(:has([class*="_hoy"])) {
    display: none;
  }
  .st-key-ini_cal_grid > [data-testid="stLayoutWrapper"]:has([class*="_hoy"]) + [data-testid="stLayoutWrapper"] {
    display: flex !important;
  }
}
/* Leyenda de los gráficos del Dashboard. Con algo debajo (el botón del calendario), sin el margen de -1rem de
   Streamlit, que la dejaba pegada. */
[data-testid="stElementContainer"]:not(:last-child) > [data-testid="stMarkdown"] [data-testid="stMarkdownContainer"]:has(> .ht-leyenda) {
  margin-bottom: 0;
}
.ht-leyenda {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 0.3rem 0.9rem;
  font-size: 0.75rem;
  color: var(--slate-charcoal);
}
.ht-leyenda i {
  display: inline-block;
  width: 0.6rem;
  height: 0.6rem;
  border-radius: 2px;
  margin-right: 0.35rem;
}
.ht-list-row {
  display: flex;
  align-items: center;
  gap: 0.75rem;
  padding: 0.6rem 0;
  border-bottom: 1px solid var(--border);
  font-size: 0.9rem;
}
.ht-list-row:last-child {
  border-bottom: none;
}
.ht-list-main {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* Próximos vencimientos: el nombre puede ocupar dos líneas; si con el plazo y el monto al lado quedaría por
   debajo de 8rem, plazo y monto bajan a su propia línea, alineados a la derecha. */
.ht-list-row:has(> .ht-list-wrap) {
  flex-wrap: wrap;
  row-gap: 0.3rem;
}
.ht-list-main.ht-list-wrap {
  flex: 1 1 8rem;
  white-space: normal;
}
.ht-list-end {
  flex: 0 0 auto;
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 0.6rem;
}
.ht-list-sub {
  color: var(--subtitle-color);
  font-size: 0.78rem;
}
.ht-list-amount {
  font-weight: 600;
  white-space: nowrap;
}
.ht-amount-in {
  color: var(--green);
}
.ht-amount-out {
  color: var(--red);
}
/* Ícono Material Symbols en HTML en bloque (views.common.icono_html); misma fuente que :material/...: */
.ht-icon {
  font-family: 'Material Symbols Rounded';
  font-weight: normal;
  font-style: normal;
  font-size: 1.15em;
  line-height: 1;
  display: inline-block;
  vertical-align: -0.2em;
  white-space: nowrap;
  font-feature-settings: 'liga';
  -webkit-font-smoothing: antialiased;
  color: var(--steel-mist);
  user-select: none;
}
.ht-chip {
  display: inline-block;
  padding: 0.12rem 0.55rem;
  border-radius: 10px;  /* como tarjetas, botones, campos y pestañas */
  font-size: 0.7rem;
  font-weight: 600;
  white-space: nowrap;
  background-color: var(--input-bg);
  color: var(--slate-charcoal);
  border: 1px solid var(--border);
}
.ht-chip-gold {
  background-color: rgba(191, 161, 129, 0.18);
  border-color: rgba(191, 161, 129, 0.6);
}
/* Chips de estado: tinte suave del color semántico, texto en el color pleno (≥ 4.5:1) */
.ht-chip-alert {
  background-color: rgba(190, 18, 60, 0.08);
  border-color: rgba(190, 18, 60, 0.35);
  color: var(--red);
}
.ht-chip-ok {
  background-color: rgba(21, 128, 61, 0.08);
  border-color: rgba(21, 128, 61, 0.35);
  color: var(--green);
}
.ht-chip-warn {
  background-color: rgba(180, 83, 9, 0.08);
  border-color: rgba(180, 83, 9, 0.35);
  color: var(--yellow);
}
.ht-chip-info {
  background-color: rgba(3, 105, 161, 0.08);
  border-color: rgba(3, 105, 161, 0.35);
  color: var(--blue);
}

/* ---------- Calendario (views/calendario.py) y su tarjeta en el Dashboard ---------- */
.ht-cal-mes {
  text-align: center;
  font-family: 'Playfair Display', serif;
  font-weight: 700;
  font-size: 1.1rem;
  color: var(--slate-charcoal);
}
.ht-cal-cab {
  text-align: center;
  font-size: 0.7rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 1px;
  color: var(--subtitle-color);
}
/* Flechas y "Hoy" con ancho fijo, el mes ocupa el resto: nunca pasan a otra línea */
.st-key-cal_nav [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
  gap: 0.5rem !important;
}
.st-key-cal_nav [data-testid="stColumn"] {
  flex: 0 0 2.75rem !important;
  min-width: 0 !important;
  width: auto !important;
}
.st-key-cal_nav [data-testid="stColumn"]:nth-child(2) {
  flex: 1 1 0 !important;
}
.st-key-cal_nav [data-testid="stColumn"]:nth-child(4) {
  flex: 0 0 4rem !important;
}
/* Hoja angosta (tableta con el menú abierto): el día elegido pasa debajo del mes */
.st-key-cal_layout {
  container-type: inline-size;
  container-name: cal_layout;
}
@container cal_layout (max-width: 620px) {
  .st-key-cal_layout > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] {
    flex-wrap: wrap !important;
  }
  .st-key-cal_layout > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
    flex: 1 1 100% !important;
    width: 100% !important;
    min-width: 100% !important;
  }
}
.st-key-cal_grid, [class*="st-key-cal_sem_"] {
  gap: 0.5rem !important;
}
.st-key-cal_grid [data-testid="stHorizontalBlock"] {
  gap: 0.35rem !important;
}
.st-key-cal_grid [data-testid="stColumn"] {
  min-width: 0 !important;
}
.st-key-cal_grid [class*="st-key-cal_d_"] {
  gap: 0.2rem !important;
  min-height: 4.4rem;
}
.st-key-cal_grid [class*="st-key-cal_b_"] button {
  padding: 0.15rem 0 !important;
  min-height: 2rem;
}
/* El día de hoy («27 •») en una sola línea aunque la columna sea angosta */
.st-key-cal_grid [class*="st-key-cal_b_"] button p {
  white-space: nowrap;
}
.st-key-cal_grid [data-testid="stMarkdownContainer"] {
  margin-bottom: 0 !important;
}
.ht-cal-items {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.ht-cal-item {
  font-size: 0.66rem;
  line-height: 1.3;
  padding: 1px 4px;
  border-radius: 4px;
  border-left: 3px solid;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ht-cal-item.ht-cal-evento {
  background-color: rgba(3, 105, 161, 0.08);
  border-left-color: var(--blue);
  color: var(--blue);
}
.ht-cal-item.ht-cal-nota {
  background-color: rgba(191, 161, 129, 0.18);
  border-left-color: var(--muted-gold);
  color: var(--slate-charcoal);
}
.ht-cal-mas {
  font-size: 0.62rem;
  line-height: 1.3;
  color: var(--subtitle-color);
  padding: 1px 0 1px 4px; /* no más alto que un .ht-cal-item: ocupa su línea sin agrandar la semana */
}
.ht-cal-puntos {
  display: none;
  justify-content: center;
  gap: 2px;
  min-height: 5px;
}
:is(.ht-cal-puntos, .ht-mini-cal) i {
  display: inline-block;
  width: 5px;
  height: 5px;
  border-radius: 50%;
}
i.ht-cal-evento {
  background-color: var(--blue);
}
i.ht-cal-nota {
  background-color: var(--muted-gold);
}
/* Ícono de una nota o evento en las listas (views/calendario.py, _icono_nota): fondo suave de su color */
.ht-cal-icono {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 2px;
  border-radius: 5px;
  vertical-align: -0.3em;
  line-height: 1;
}
.ht-cal-icono .ht-icon {
  vertical-align: 0;
}
/* Agregar y editar van en una ventana corrediza: el st.form sin marco propio */
[class*="st-key-cal_drawer_"] [data-testid="stForm"] {
  border: none !important;
  border-radius: 0 !important;
  box-shadow: none !important;
  background-color: transparent !important;
}
[class*="st-key-cal_acc_"] {
  gap: 0.5rem !important;
  margin-top: -0.4rem;
}
.ht-mini-cal .ht-cal-mes {
  margin-bottom: 0.4rem;
}
.ht-mini-cal table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  margin: 0;
}
.ht-mini-cal :is(th, td) {
  border: none !important;
  background: transparent !important;
  text-align: center;
  padding: 0.1rem 0 !important;
}
.ht-mini-cal th {
  font-size: 0.68rem;
  font-weight: 700;
  color: var(--subtitle-color);
}
.ht-mini-cal td {
  font-size: 0.82rem;
  color: var(--slate-charcoal);
  height: 2.3rem;
  vertical-align: top;
}
.ht-mini-cal td span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.75rem;
  height: 1.75rem;
  border-radius: 50%;
}
.ht-mini-cal td.ht-mini-con span {
  font-weight: 700;
}
.ht-mini-cal td.ht-mini-hoy span {
  background-color: var(--slate-charcoal);
  color: var(--pure-white);
  font-weight: 600;
}
.ht-mini-cal td i {
  display: block;
  width: 7px;
  height: 7px;
  margin: 2px auto 0;
}
@media (max-width: 640px) {
  /* El calendario conserva sus 7 columnas: en cada día solo se ven puntos de color */
  .st-key-cal_grid [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap !important;
    gap: 0.2rem !important;
  }
  .st-key-cal_grid [data-testid="stColumn"] {
    flex: 1 1 0 !important;
    width: auto !important;
  }
  .st-key-cal_grid, [class*="st-key-cal_sem_"] {
    gap: 0.3rem !important;
  }
  .st-key-cal_nav [data-testid="stHorizontalBlock"] {
    gap: 0.3rem !important;
  }
  .st-key-cal_nav [data-testid="stColumn"] {
    flex: 0 0 2.5rem !important;
  }
  .st-key-cal_nav [data-testid="stColumn"]:nth-child(4) {
    flex: 0 0 3.5rem !important;
  }
  .ht-cal-mes {
    font-size: 1rem;
    white-space: nowrap;
  }
  .st-key-cal_grid [class*="st-key-cal_d_"] {
    min-height: 0;
    gap: 0.15rem !important;
  }
  .ht-cal-items {
    display: none;
  }
  .ht-cal-puntos {
    display: flex;
  }
  /* Puntos más grandes en el teléfono (con .st-key-cal_grid para ganarle a la regla general de 5 px) */
  .st-key-cal_grid .ht-cal-puntos {
    gap: 3px;
    min-height: 8px;
  }
  .st-key-cal_grid .ht-cal-puntos i {
    width: 8px;
    height: 8px;
  }
  /* «+N» cuando el día tiene más de tres notas o eventos (views/calendario.py, _celda_html) */
  .ht-cal-puntos {
    align-items: center;
  }
  .ht-cal-puntos-mas {
    font-size: 0.6rem;
    font-weight: 700;
    line-height: 8px;
    color: var(--subtitle-color);
  }
}

/* Dashboard en el teléfono: tarjetas, filas y KPIs compactos */
@media (max-width: 640px) {
  [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .ht-ini-card, > [data-testid="stLayoutWrapper"] > .st-key-ini_menu_cab) {
    padding: 1rem 0.75rem !important;
    gap: 0.6rem !important;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .ht-ini-card, > [data-testid="stLayoutWrapper"] > .st-key-ini_menu_cab) > [data-testid="stElementContainer"] [data-testid="stMarkdownContainer"] {
    margin-bottom: 0 !important;
  }
  [data-testid="stVerticalBlock"]:has(> [data-testid="stElementContainer"] .ht-ini-card, > [data-testid="stLayoutWrapper"] > .st-key-ini_menu_cab) .ht-card-title {
    margin-bottom: 0;
  }
  .ht-section-title {
    margin-top: 0.5rem;
  }
  .ht-list-row {
    padding: 0.45rem 0;
  }
  /* Vencimientos: plazo encima del monto, a la derecha, para que cada pago ocupe menos alto */
  .ht-list-row:has(> .ht-list-wrap) {
    flex-wrap: nowrap;
  }
  .ht-list-main.ht-list-wrap {
    flex: 1 1 0;
  }
  .ht-list-end {
    flex-direction: column;
    align-items: flex-end;
    gap: 0.2rem;
  }
  :is(.st-key-ini_pre_met, .st-key-ini_desp_met) [data-testid="stHorizontalBlock"] {
    gap: 0.6rem !important;
  }
  /* KPIs: las dos tarjetas de cada fila con la misma altura y la comparación en una línea */
  .st-key-ini_kpis [data-testid="stColumn"] > [data-testid="stVerticalBlock"],
  .st-key-ini_kpis [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"],
  .st-key-ini_kpis [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"] {
    height: 100% !important;
  }
  .st-key-ini_kpis [data-testid="stMetricDelta"],
  .st-key-ini_kpis [data-testid="stMetricDelta"] p {
    font-size: 0.7rem !important;
  }
}

/* ---------- Alertas (st.success / st.error / st.warning / st.info) ----------
   Los colores vienen de .streamlit/config.toml; aquí solo la forma: borde fino y radio de la paleta. */
[data-testid="stAlert"] [data-testid="stAlertContainer"] {
  border-radius: 10px;  /* como tarjetas, botones y campos */
}
/* Tooltips de ayuda (help=): 10 px como el resto de la app (Streamlit trae 8 px) */
[data-testid="stTooltipContent"] {
  border-radius: 10px !important;
}
/* Menús desplegables: lista de selectbox / multiselect (8 px en Streamlit) y panel de st.popover (12 px) */
[data-testid$="VirtualDropdown"], [data-testid="stPopoverBody"] {
  border-radius: 10px !important;
}
/* Tablas: sin la barra que Streamlit muestra al pasar el mouse (columnas, descargar, buscar y ampliar) */
[data-testid="stElementContainer"]:has([data-testid="stDataFrame"]) [data-testid="stElementToolbar"] {
  display: none !important;
}

/* Tablas (st.dataframe / st.data_editor): marco, lienzo y zona de scroll en 10 px (8 px en Streamlit) */
[data-testid="stDataFrameResizable"],
[data-testid="stDataFrame"] .stDataFrameGlideDataEditor,
[data-testid="stDataFrame"] .dvn-scroller {
  border-radius: 10px !important;
}
/* Calendario de st.date_input (8 px en Streamlit); los días conservan su radio */
[data-testid="stDateInputCalendar"] {
  border-radius: 10px !important;
}
/* st.pills: esquinas de 10 px en lugar de la píldora redonda de Streamlit */
[data-testid="stButtonGroup"] button[data-variant="pills"] {
  border-radius: 10px !important;
}
/* st.segmented_control: los botones van pegados, así que solo se redondean los extremos del grupo */
[data-testid="stButtonGroup"] button[data-variant="segmented_control"]:first-of-type {
  border-top-left-radius: 10px !important;
  border-bottom-left-radius: 10px !important;
}
[data-testid="stButtonGroup"] button[data-variant="segmented_control"]:last-of-type {
  border-top-right-radius: 10px !important;
  border-bottom-right-radius: 10px !important;
}
/* Enlaces del contenido en el azul de la paleta */
[data-testid="stMain"] [data-testid="stMarkdownContainer"] a {
  color: var(--blue);
}
/* Pestañas: píldoras (dorado lleno, texto --slate-charcoal en negrita, 10 px).
   Streamlit >= 1.6x usa React Aria: el subrayado activo es .react-aria-SelectionIndicator dentro de cada
   stTab y la línea base es el ::after del tablist (ya no hay data-baseweb="tab-highlight"); los dos se ocultan. */
[data-testid="stTabs"] [role="tablist"] {
  gap: 0.4rem;
}
[data-testid="stTabs"] [role="tablist"]::after,
[data-testid="stTab"] .react-aria-SelectionIndicator {
  display: none !important;
}
[data-testid="stTabs"] [role="tab"] {
  padding: 0 1rem;
  border-radius: 10px;
  transition: background-color 150ms var(--ease-out);
}
[data-testid="stTabs"] [role="tab"][aria-selected="true"] {
  background-color: var(--muted-gold);
}
[data-testid="stTabs"] [role="tab"][aria-selected="true"] p {
  color: var(--slate-charcoal) !important;
  font-weight: 600;
}
@media (hover: hover) and (pointer: fine) {
  [data-testid="stTabs"] [role="tab"]:not([aria-selected="true"]):hover {
    background-color: rgba(191, 161, 129, 0.16);
  }
}
.ht-date-badge {
  width: 46px;
  flex-shrink: 0;
  text-align: center;
  border-radius: 8px;
  background-color: var(--antique-white);
  border: 1px solid var(--border);
  padding: 0.2rem 0;
  line-height: 1.1;
}
.ht-date-day {
  font-family: 'Playfair Display', serif;
  font-size: 1.1rem;
  font-weight: 700;
  color: var(--slate-charcoal);
}
.ht-date-month {
  font-size: 0.62rem;
  text-transform: uppercase;
  letter-spacing: 1px;
  color: var(--subtitle-color);
}
/* Error boundary (views/common.seccion_segura): aviso en el lugar de la sección que falló */
.ht-error-card {
  display: flex;
  gap: 0.6rem;
  align-items: flex-start;
  padding: 0.75rem 0.9rem;
  border: 1px solid rgba(190, 18, 60, 0.35);
  border-radius: 10px;
  background-color: rgba(190, 18, 60, 0.08);
  color: var(--slate-charcoal);
  font-size: 0.88rem;
}
.ht-error-card .ht-icon { color: var(--red); font-size: 1.25rem; }
.ht-error-card strong { display: block; color: var(--red); }
.ht-error-card code { color: var(--slate-charcoal); background: transparent; padding: 0; }
.ht-empty {
  color: var(--subtitle-color);
  font-size: 0.88rem;
  padding: 0.5rem 0;
}

/* ---------- Inicio de sesión (views/acceso.py) ----------
   La tarjeta se ajusta al alto de la ventana para no generar scroll. Las medidas verticales son múltiplos de --u,
   que vale 1px si hay espacio y baja hasta 0.45px si no. --texto es lo que no se achica (letras), --minimos suma
   los campos y el botón en su alto mínimo (--campo-min y --boton-min), --medidas y --medidas-min lo que sí se achica en cada caso.
   Si se agrega o quita algo en la tarjeta, ajustar estos números. */
.stApp:has(.st-key-acc_login) {
  --campo-min: 40px;
  --boton-min: 42px;
  --texto: 140px;
  --minimos: calc(2 * var(--campo-min) + var(--boton-min));
  --medidas: 660;
  --medidas-min: 490;
  --aviso: 0px;
  --u: clamp(0.45px, min((100dvh - var(--texto) - var(--aviso)) / var(--medidas),
                         (100dvh - var(--texto) - var(--aviso) - var(--minimos)) / var(--medidas-min)), 1px);
}
/* Pantallas con título: cuatro campos, título y un enlace más */
.stApp:has(.ht-login-heading) {
  --texto: 260px;
  --minimos: calc(4 * var(--campo-min) + var(--boton-min));
  --medidas: 828;
  --medidas-min: 560;
}
.stApp:has(.st-key-acc_login [data-testid="stAlert"]) {
  --aviso: 80px;
}
@media (pointer: coarse) {
  .stApp:has(.st-key-acc_login) {
    --campo-min: 44px;
    --boton-min: 44px;
  }
}
/* El pie del inicio de sesión ocupa dos líneas */
@media (max-width: 375.9px) {
  .stApp:has(.st-key-acc_olvide) {
    --reserva-pie: 20px;
  }
}
/* "¿Olvidaste tu clave?" en su propia línea */
@media (max-width: 374px) {
  .stApp:has(.st-key-acc_olvide) {
    --texto: 185px;
    --reserva-enlace: calc(28px + 16 * var(--u));
  }
}
.stApp:has(.st-key-acc_login) [data-testid="stHeader"] {
  background: transparent;
}
.stApp:has(.st-key-acc_login) [data-testid="stMainBlockContainer"] {
  min-height: 100dvh;
  padding: calc(24 * var(--u)) 1rem;
  display: flex;
  flex-direction: column;
}
.stApp:has(.st-key-acc_login) [data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"] {
  justify-content: center;
}
[data-testid="stLayoutWrapper"]:has(> .st-key-acc_login) {
  width: 100%;
  max-width: 524px;
  margin: 0 auto;
}
.st-key-acc_login {
  background-color: var(--pure-white);
  border: var(--card-border);
  border-radius: 10px;  /* como las tarjetas, botones y campos de la app */
  box-shadow: 0 12px 40px rgba(30, 41, 59, 0.06);
  padding: calc(60 * var(--u)) 49px;
  gap: 0;
}
/* Al cargar, Streamlit dibuja marcadores (stSkeleton) más bajos que los campos y el pie puede faltar: mientras
   tanto la tarjeta reserva su altura final, para que no crezca ni se mueva. Medida con el inicio de sesión: lo fijo +
   lo que se achica + título + campos y botón. Las pantallas con título no la usan: "Sin familia" no lleva pie. */
.st-key-acc_login:is(:has([data-testid="stSkeleton"]), :not(:has(.ht-login-foot))):not(:has(.ht-login-heading)) {
  min-height: calc(111px + 413 * var(--u) + 1.3 * clamp(1.5rem, 32 * var(--u), 2rem)
                   + 2 * max(var(--campo-min), 53 * var(--u)) + max(var(--boton-min), 56 * var(--u))
                   + var(--reserva-enlace, 0px) + var(--reserva-pie, 0px));
}
/* Marcadores del alto del checkbox y los enlaces (Streamlit usa 40 px): nunca pasan de la altura final */
.st-key-acc_login [data-testid="stSkeleton"] {
  height: 28px !important;
}
.ht-login-brand {
  text-align: center;
  padding-bottom: calc(40 * var(--u) + 16px);  /* 16 compensan el margen inferior del Markdown de Streamlit */
}
.ht-login-logo {
  width: calc(84 * var(--u));
  height: calc(84 * var(--u));
  margin: 0 auto calc(18 * var(--u));
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background-color: var(--slate-charcoal);
  border: 2px solid var(--muted-gold);
  box-shadow: 0 6px 18px rgba(30, 41, 59, 0.14);
}
.ht-login-logo img {
  display: block;
  width: 70%;
  height: 70%;
}
.stApp .ht-login-title {
  font-family: 'Playfair Display', serif !important;
  font-size: clamp(1.5rem, 32 * var(--u), 2rem);
  font-weight: 700;
  letter-spacing: 2px;
  line-height: 1.3;
  color: var(--slate-charcoal);
  margin: 0;
  padding: 0;
}
.ht-login-sub {
  font-size: 0.85rem;
  font-weight: 600;
  letter-spacing: 2.4px;
  text-transform: uppercase;
  color: var(--slate-light);
}
.stApp .ht-login-heading {
  font-family: 'Playfair Display', serif !important;
  font-weight: 700;
  color: var(--slate-charcoal);
  font-size: 1.35rem;
  line-height: 1.3;
  margin: calc(28 * var(--u)) 0 0;
  padding: 0;
}
.ht-login-detail {
  font-size: 0.92rem;
  color: var(--subtitle-color);
  text-wrap: balance;
  margin-top: 4px;
}
.ht-login-brand:has(.ht-login-heading) {
  padding-bottom: calc(28 * var(--u) + 16px);
}
.st-key-acc_avisos:has([data-testid="stAlert"]) {
  padding-bottom: calc(24 * var(--u));
}
.st-key-acc_campos {
  position: relative;
}
.st-key-acc_campos, [class*="st-key-acc_paso_"] {
  gap: calc(16 * var(--u));
}
.st-key-acc_campos [data-testid="stForm"] {
  border: none !important;
  box-shadow: none;
  padding: 0;
}
.st-key-acc_campos [data-testid="stForm"] [data-testid="stVerticalBlock"] {
  gap: calc(24 * var(--u));
}
/* Rótulos en texto normal: solo aquí, el resto de la app los lleva en mayúsculas */
.st-key-acc_campos [data-testid="stTextInput"] [data-testid="stWidgetLabel"] {
  margin-bottom: calc(6 * var(--u));
}
.st-key-acc_campos [data-testid="stTextInput"] [data-testid="stWidgetLabel"] p {
  font-size: 1rem !important;
  font-weight: 500 !important;
  letter-spacing: normal;
  text-transform: none;
  color: var(--slate-charcoal) !important;
}
.st-key-acc_campos [data-testid="stTextInputRootElement"] {
  height: max(var(--campo-min), 53 * var(--u));
  border-radius: 10px !important;
}
.st-key-acc_campos [data-testid="stTextInputRootElement"]:not(:focus-within) {
  border-color: var(--border) !important;
}
.st-key-acc_campos [data-testid="stTextInputRootElement"] input {
  font-size: 1.05rem;
  padding: 0 20px;
}
.st-key-acc_campos [data-testid="stTextInputRootElement"] input::placeholder {
  color: var(--steel-mist);
  opacity: 1;
}
.st-key-acc_campos [data-testid="InputInstructions"] {
  display: none;
}
.st-key-acc_campos [data-testid="stCheckbox"] label {
  min-height: 28px;
  align-items: center;
}
.st-key-acc_campos [data-testid="stCheckbox"] label:not(:has(input:checked)) > span + div {
  border: 1px solid var(--subtitle-color);
}
.st-key-acc_campos [data-testid="stCheckbox"] [data-testid="stWidgetLabel"] p {
  font-size: 1rem !important;
  font-weight: 400 !important;
  color: var(--slate-light) !important;
}
.st-key-acc_campos [data-testid="stFormSubmitButton"] button {
  height: max(var(--boton-min), 56 * var(--u));
  min-height: 0 !important;
  margin-top: calc(8 * var(--u));
  border-radius: 10px !important;
}
.st-key-acc_campos [data-testid="stFormSubmitButton"] button p {
  font-size: 1.1rem;
}
[data-testid="stLayoutWrapper"]:has(> .st-key-acc_errores):not(:has([data-testid="stAlert"])) {
  display: none;
}
/* Familias archivadas (pantalla "Sin familia"): bloque secundario dentro de la tarjeta */
[data-testid="stMain"] .st-key-acc_campos [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="st-key-hog_row_arch_"]) {
  box-shadow: none;
  padding: 1rem 1.25rem;
  margin-top: 12px;
  gap: 0.75rem;
}
.st-key-acc_campos h4 {
  font-size: 1rem !important;
  padding: 0 0 0.75rem;
}
.st-key-acc_campos [class*="st-key-hog_row_arch_"] [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important;
}
.st-key-acc_campos [class*="st-key-hog_row_arch_"] [data-testid="stColumn"] {
  min-width: 0 !important;
}
.st-key-acc_campos [class*="st-key-hog_row_arch_"] [data-testid="stColumn"]:last-child {
  flex: 0 0 7.5rem !important;
}
.st-key-acc_volver, .st-key-acc_ayuda_ir {
  align-self: center;
  width: auto !important;
}
/* A la derecha del checkbox: alto del botón de enviar + su margen (8) + separación (24) */
.st-key-acc_olvide {
  position: absolute;
  right: 0;
  bottom: calc(max(var(--boton-min), 56 * var(--u)) + 32 * var(--u));
  width: auto !important;
}
.st-key-acc_olvide button, .st-key-acc_volver button, .st-key-acc_ayuda_ir button {
  height: 28px;
  min-height: 28px !important;
  padding: 0;
}
.st-key-acc_olvide button p, .st-key-acc_volver button p, .st-key-acc_ayuda_ir button p {
  font-size: 1rem;
  font-weight: 500;
  color: var(--slate-light);
}
@media (hover: hover) and (pointer: fine) {
  .st-key-acc_olvide button:hover p, .st-key-acc_volver button:hover p, .st-key-acc_ayuda_ir button:hover p {
    color: var(--slate-charcoal);
    text-decoration: underline;
  }
}
/* Táctil: 44 px de zona de toque sin mover el texto */
@media (pointer: coarse) {
  .st-key-acc_volver button, .st-key-acc_ayuda_ir button {
    position: relative;
  }
  .st-key-acc_olvide button::after, .st-key-acc_volver button::after, .st-key-acc_ayuda_ir button::after {
    content: "";
    position: absolute;
    inset: -8px 0;
  }
}
.ht-login-foot {
  margin-top: calc(35 * var(--u));
  padding-top: calc(24 * var(--u));
  border-top: 1px solid var(--border);
  text-align: center;
  text-wrap: balance;
  font-size: 0.92rem;
  color: var(--subtitle-color);
}
/* Ilustración (render_login_brand): en pantallas angostas es el fondo de la página, detrás de la tarjeta;
   desde 901 px ocupa la mitad izquierda de la tarjeta. isolation deja la capa z-index -1 sobre el fondo de stMain. */
.stApp:has(.st-key-acc_login) [data-testid="stMain"] {
  isolation: isolate;
}
/* Sin la atenuación de Streamlit al volver a ejecutar: con opacidad (o su transición) este bloque sería una capa
   propia y la ilustración taparía por un instante el fondo de la tarjeta. */
.st-key-acc_login [data-testid="stElementContainer"]:has(.ht-login-art) {
  position: static;
  opacity: 1 !important;
  transition: none !important;
}
.ht-login-art {
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  background: linear-gradient(135deg, var(--pure-white), var(--border));
  transition: opacity 200ms var(--ease-out);
}
/* Aparece con un fundido al cargar. Va aquí y no en la imagen, que en el móvil tiene su propia opacidad. */
@starting-style {
  .ht-login-art {
    opacity: 0;
  }
}
.ht-login-art img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  opacity: 0.4;
}
@media (min-width: 901px) {
  [data-testid="stLayoutWrapper"]:has(> .st-key-acc_login) {
    max-width: 1048px;
  }
  .st-key-acc_login {
    position: relative;
    padding-left: calc(50% + 49px);
  }
  .ht-login-art {
    position: absolute;
    inset: 0 auto 0 0;
    width: 50%;
    z-index: auto;
    border-radius: 10px 0 0 10px;
    border-right: var(--card-border);
    overflow: hidden;
  }
  .ht-login-art img {
    object-fit: contain;
    opacity: 1;
  }
}
@media (max-width: 640px) {
  .st-key-acc_login {
    padding: calc(36 * var(--u)) 24px;
    border-radius: 10px;
  }
  .st-key-acc_login:is(:has([data-testid="stSkeleton"]), :not(:has(.ht-login-foot))):not(:has(.ht-login-heading)) {
    min-height: calc(108px + 353 * var(--u) + 1.3 * clamp(1.5rem, 27 * var(--u), 1.7rem)
                     + 2 * max(var(--campo-min), 53 * var(--u)) + max(var(--boton-min), 56 * var(--u))
                     + var(--reserva-enlace, 0px) + var(--reserva-pie, 0px));
  }
  .ht-login-brand {
    padding-bottom: calc(28 * var(--u) + 16px);
  }
  .stApp .ht-login-title {
    font-size: clamp(1.5rem, 27 * var(--u), 1.7rem);
  }
  .st-key-acc_campos [data-testid="stCheckbox"] [data-testid="stWidgetLabel"] p,
  .st-key-acc_olvide button p {
    font-size: 0.875rem !important;
  }
  .ht-login-foot {
    font-size: 0.8rem;
  }
  /* Pantallas con título (formularios largos): marca más compacta para que los campos suban */
  .ht-login-brand:has(.ht-login-heading) .ht-login-logo {
    width: calc(64 * var(--u));
    height: calc(64 * var(--u));
    margin-bottom: calc(12 * var(--u));
  }
  .stApp .ht-login-heading {
    margin-top: calc(20 * var(--u));
  }
}
/* Teléfonos angostos (320 a 374 px): no cabe junto al checkbox, baja debajo del botón */
@media (max-width: 374px) {
  .st-key-acc_olvide {
    position: static;
    align-self: center;
  }
  [data-testid="stMain"] .st-key-acc_campos [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="st-key-hog_row_arch_"]) {
    padding: 0.85rem;
  }
  .st-key-acc_campos [class*="st-key-hog_row_arch_"] [data-testid="stHorizontalBlock"] {
    gap: 0.5rem;
  }
  .st-key-acc_campos [class*="st-key-hog_row_arch_"] [data-testid="stColumn"]:last-child {
    flex-basis: 6rem !important;
  }
}

/* ---------- Respuesta al toque y al clic (revisión de diciembre 2026) ---------- */
/* Sin el destello gris del navegador al tocar: la respuesta la dan los :active de abajo */
html {
  -webkit-tap-highlight-color: transparent;
}
/* El toque dispara el clic al instante (sin esperar un posible doble toque para zoom) */
button, a, label, summary, [role="button"], [role="option"], [role="tab"] {
  touch-action: manipulation;
}
/* Transiciones con propiedades concretas en lugar del "all" de Streamlit */
[data-testid^="stBaseButton-"], [data-testid="stPopover"] > div > button {
  transition: background-color 150ms ease, border-color 150ms ease, color 150ms ease,
              transform 140ms var(--ease-out) !important;
}
[data-testid="stExpander"] details {
  transition: border-color 150ms ease !important;
}
/* Al presionar, el botón se hunde un poco: confirma que la app recibió el clic */
[data-testid^="stBaseButton-"]:active:not(:disabled),
[data-testid="stPopover"] > div > button:active {
  transform: scale(0.97);
}
/* ---------- Miles en los campos numéricos (ver _MILES_SCRIPT) ----------
   El campo guarda 1500000; mientras no se escribe en él se dibuja encima 1.500.000, y al escribir el valor con miles
   va en una etiqueta sobre el campo. data-ht-miles lo pone el script; sin él se ve el número de siempre. */
[data-testid="stNumberInputContainer"][data-ht-miles] {
  position: relative;
}
[data-testid="stNumberInputContainer"][data-ht-miles]:not(:has(input:focus)) input {
  color: transparent !important;
  -webkit-text-fill-color: transparent !important;
}
[data-testid="stNumberInputContainer"][data-ht-miles]:not(:has(input:focus))::before {
  content: attr(data-ht-miles);
  position: absolute;
  left: 0;
  top: 50%;
  transform: translateY(-50%);
  padding-left: 0.75rem;
  color: var(--slate-charcoal);
  font-family: 'Inter', sans-serif;
  font-size: 0.875rem;
  white-space: nowrap;
  pointer-events: none;
}
[data-testid="stNumberInputContainer"][data-ht-miles]:has(input:disabled)::before {
  opacity: 0.5;
}
.ht-miles {
  position: fixed;
  z-index: 2147483000;  /* sobre las ventanas (st.dialog usa más de 1000000) */
  padding: 2px 8px;
  border-radius: 6px;
  background: var(--slate-charcoal);
  color: var(--pure-white);
  font: 600 0.8rem 'Inter', sans-serif;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  pointer-events: none;
}
.ht-miles[hidden], .ht-miles button[hidden] {
  display: none;
}
/* Sumas en el mismo campo: lo acumulado va a la izquierda de lo que se escribe (data-ht-suma, ver _MILES_SCRIPT) */
[data-testid="stNumberInputContainer"][data-ht-suma] {
  position: relative;
}
[data-testid="stNumberInputContainer"][data-ht-suma]:has(input:focus)::before {
  content: attr(data-ht-suma);
  position: absolute;
  left: 0.75rem;
  top: 50%;
  transform: translateY(-50%);
  color: var(--slate-light);
  font: 400 0.875rem 'Inter', sans-serif;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  pointer-events: none;
}
[data-testid="stNumberInputContainer"][data-ht-suma]:has(input:focus) input {
  padding-left: var(--ht-suma-ancho) !important;
}
/* El aviso de Streamlit («Press Enter to apply») quedaría encima de la suma */
[data-testid="stNumberInput"]:has([data-ht-suma]) [data-testid="InputInstructions"] {
  display: none;
}
/* Botón «+ Sumar» de la etiqueta: solo en pantallas táctiles, cuyo teclado numérico no suele traer el + */
.ht-miles button {
  display: none;
}
/* Pantallas táctiles: letra de 16 px en los campos (con menos, iOS amplía la página al tocarlos y no
   vuelve) y áreas táctiles de al menos 44 px. */
@media (pointer: coarse) {
  .stApp input, .stApp textarea, [role="dialog"] input, [role="dialog"] textarea {
    font-size: 16px !important;
  }
  [data-testid="stNumberInputContainer"][data-ht-miles]:not(:has(input:focus))::before,
  [data-testid="stNumberInputContainer"][data-ht-suma]:has(input:focus)::before {
    font-size: 16px;
  }
  .ht-miles:has(button:not([hidden])) {
    display: flex;
    align-items: center;
    gap: 8px;
    padding-right: 0;
  }
  .ht-miles button:not([hidden]) {
    display: block;
    min-height: 44px;
    padding: 0 12px;
    border: 0;
    border-radius: 6px;
    background: var(--muted-gold);
    color: var(--slate-charcoal);
    font: 600 0.85rem 'Inter', sans-serif;
    pointer-events: auto;
    touch-action: manipulation;
  }
  .stApp [data-testid^="stBaseButton-"], [role="dialog"] [data-testid^="stBaseButton-"] {
    min-height: 44px;
  }
  /* Opciones de botones (st.pills / st.segmented_control): 44 px y separadas si pasan a otra línea */
  [data-testid="stButtonGroup"] button[data-variant] {
    min-height: 44px;
  }
  [data-testid="stButtonGroup"] [role]:has(> button[data-variant]) {
    row-gap: 8px;
  }
  [data-testid="stButtonGroup"] [role]:has(> button[data-variant="pills"]) {
    column-gap: 8px;
  }
  /* Interruptores (st.toggle): la línea entera, con su texto, recibe el toque en 44 px de alto */
  [data-testid="stCheckbox"] label:has(input[role="switch"]) {
    min-height: 44px;
    align-items: center;
  }
  /* Botones de solo ícono: también 44 px de ancho (flechas de la vista de la semana del Planificador) */
  :is(.st-key-menu_sem_ant, .st-key-menu_sem_sig, .st-key-ini_menu_ant, .st-key-ini_menu_sig) [data-testid^="stBaseButton-"] {
    min-width: 44px;
  }
  /* El ojo de las contraseñas: ocupa el alto del campo y 44 px de ancho */
  [data-testid="stTextInputRootElement"] div:has(> button) {
    align-self: stretch;
    padding: 0;
  }
  [data-testid="stTextInputRootElement"] button {
    width: 44px;
    height: 100%;
    padding: 0;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  /* El ícono de ayuda "?" se ve igual; solo crece la zona que recibe el toque */
  [data-testid="stTooltipHoverTarget"] {
    position: relative;
  }
  [data-testid="stTooltipIcon"] [data-testid="stTooltipHoverTarget"]::after {
    content: "";
    position: absolute;
    inset: -12px;
  }
}
/* Avisos tras guardar (mostrar_flash en views/common.py) y errores de las pantallas de acceso: entran con un
   fundido y bajan 4 px, para que se note que algo cambió aunque la vista se redibuje igual. */
:is(.st-key-ht_flash, .st-key-ht_logro, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"] {
  transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
}
@starting-style {
  :is(.st-key-ht_flash, .st-key-ht_logro, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"] {
    opacity: 0;
    transform: translateY(-4px);
  }
}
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
/* Errores y advertencias dentro de una ventana: igual. role="alert" deja fuera los st.info, que son textos fijos */
[data-testid="stDialog"] [data-testid="stAlert"]:has(> [role="alert"]) {
  transition: opacity 200ms var(--ease-out), transform 200ms var(--ease-out);
}
@starting-style {
  [data-testid="stDialog"] [data-testid="stAlert"]:has(> [role="alert"]) {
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
   animadas, se reconocen por stDialogResizeHandle; la clave del contenido puede llegar después de abrirse.
   Con @keyframes y no @starting-style: al abrirse, Streamlit (React Aria) cancela las transiciones en curso y solo
   respeta las animaciones, mientras dura data-entering. */
[data-testid="stDialog"] > div[data-entering]:not(:has(> [data-testid="stDialogResizeHandle"])) {
  animation: ht-ventana 200ms var(--ease-out);
}
@keyframes ht-ventana {
  from { opacity: 0; transform: scale(0.97); }
}
@keyframes ht-fundido {
  from { opacity: 0; }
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
/* Pantallas de acceso: al pasar a otra, sus campos entran con un fundido (acc_paso_* en views/acceso.py) */
[class*="st-key-acc_paso_"] {
  transition: opacity 200ms var(--ease-out);
}
@starting-style {
  [class*="st-key-acc_paso_"] {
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
/* Contraseña temporal recién generada (Usuarios). Sin escala: la tarjeta ocupa todo el ancho */
[class*="st-key-usr_clave_"] {
  transition: opacity 250ms var(--ease-out), transform 250ms var(--ease-out);
}
@starting-style {
  [class*="st-key-usr_clave_"] {
    opacity: 0;
    transform: translateY(-4px);
  }
}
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
/* ---------- Insignias de Streamlit Community Cloud ----------
   En la nube, Streamlit pone dos insignias sobre la esquina inferior derecha (46 px de alto, fuera de la app: no se
   pueden quitar desde aquí). En el teléfono tapaban los botones de las barras fijas: ahí las barras suben.
   La de "Marcar faltantes" (lc_m_pie) sube en cualquier ancho: su ventana siempre llega a esa esquina.
   _NUBE_SCRIPT pone data-ht-nube en html solo en la nube; en el equipo no cambia nada. */
[data-ht-nube] .st-key-lc_m_pie {
  padding-bottom: 52px;
}
@media (max-width: 640px) {
  [data-ht-nube] .st-key-art_pie {
    padding-bottom: 52px;
  }
}
/* Tablet y escritorio: filas de tres campos con un rótulo de dos líneas ("Cuota sin seguros") o un interruptor
   encima del campo ("Con fecha de pago"): los campos se alinean por abajo. */
@media (min-width: 641px) {
  [class*="_grupo2_curso"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"],
  [class*="st-key-pre_fila_"] > [data-testid="stLayoutWrapper"] > [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"]:nth-child(3) [data-testid="stDateInput"]) {
    align-items: end;
  }
}
/* ---------- Paso de hoja al abrir una vista desde el menú ----------
   _HOJA_SCRIPT pone data-ht-paso en html mientras dura la transición (View Transitions API): el navegador
   fotografía la hoja actual y esa foto gira sobre el borde del menú; debajo queda la página en vivo, donde se
   dibuja la vista nueva. data-ht-hoja: "cargando" = página en blanco con renglones; "llegando" = tardó más de
   HOJA_ESPERA_MS: se ve lo que haya, sin los restos de la vista anterior. */
[data-ht-paso] {
  view-transition-name: none;  /* el resto de la página no se fotografía: el menú sigue recibiendo clics */
}
[data-ht-paso] .stApp div:has(> [data-testid="stMain"]) {
  view-transition-name: ht-hoja;
}
/* El botón redondo queda a medias sobre la hoja: va encima de ella */
[data-ht-paso] [data-testid="stSidebarCollapseButton"] button {
  view-transition-name: ht-plegar;
}
[data-ht-paso] [data-testid="stExpandSidebarButton"] {
  view-transition-name: ht-desplegar;
}
@media (max-width: 768px) {
  /* La barra superior no es parte de la hoja, y el menú abierto va sobre ella mientras se cierra */
  [data-ht-paso] .stApp div:has(> [data-testid="stMain"]),
  [data-ht-paso] [data-testid="stSidebarCollapseButton"] button,
  [data-ht-paso] [data-testid="stExpandSidebarButton"] {
    view-transition-name: none;
  }
  [data-ht-paso] [data-testid="stMain"] {
    view-transition-name: ht-hoja;
  }
  [data-ht-paso] [data-testid="stSidebar"] {
    view-transition-name: ht-menu;
  }
}
::view-transition {
  pointer-events: none;
}
::view-transition-group(*),
::view-transition-old(*),
::view-transition-new(*) {
  animation: none;
  mix-blend-mode: normal;
}
::view-transition-group(ht-hoja) {
  clip-path: inset(-100vh -100vw -100vh 0);  /* al pasar el borde no tapa el menú */
}
::view-transition-old(ht-menu),
::view-transition-old(ht-plegar),
::view-transition-old(ht-desplegar) {
  display: none;
}
::view-transition-old(ht-hoja) {
  z-index: 1;
  transform-origin: left center;
  backface-visibility: hidden;
  animation: ht-levantar-hoja 350ms var(--ease-out) both;
}
::view-transition-new(ht-hoja) {
  animation: ht-hoja-debajo 1s linear both paused;
}
/* Se levanta la esquina y ahí se queda: _HOJA_SCRIPT la pasa cuando la vista nueva está completa. La animación en
   pausa de la página de abajo mantiene abierta la transición mientras tanto. */
@keyframes ht-levantar-hoja {
  from { transform: perspective(var(--ht-perspectiva)) rotateY(0deg) skewY(0deg); }
  to { transform: perspective(var(--ht-perspectiva)) rotateY(-12deg) skewY(-0.7deg); }
}
@keyframes ht-hoja-debajo {
  from { filter: brightness(0.86); }
}
[data-testid="stMainBlockContainer"] {
  transition: opacity 200ms var(--ease-out);
}
[data-ht-hoja="cargando"] [data-testid="stMainBlockContainer"] {
  opacity: 0;
  transition: none;
}
[data-ht-hoja="cargando"] .stApp [data-testid="stMain"] {
  background-image:
    linear-gradient(90deg, transparent 47px, rgba(191, 161, 129, 0.55) 47px, rgba(191, 161, 129, 0.55) 48px, transparent 48px),
    repeating-linear-gradient(transparent 0, transparent 31px, var(--border) 31px, var(--border) 32px);
}
[data-ht-hoja] [data-testid="stMain"] [data-stale="true"] {
  visibility: hidden;
}
/* Movimiento reducido: sin escalas al presionar ni desplazamientos; los fundidos y colores se mantienen */
@media (prefers-reduced-motion: reduce) {
  [data-testid^="stBaseButton-"]:active:not(:disabled),
  [data-testid="stPopover"] > div > button:active {
    transform: none;
  }
  :is(.st-key-ht_flash, .st-key-ht_logro, .st-key-acc_avisos, .st-key-acc_errores) [data-testid="stAlert"],
  [data-testid="stDialog"] [data-testid="stAlert"]:has(> [role="alert"]),
  :is([class*="st-key-cal_sem_sig_"], [class*="st-key-cal_sem_ant_"]),
  .st-key-ht_logro [data-testid="stAlertDynamicIcon"],
  [class*="st-key-usr_clave_"],
  .st-key-hog_qr {
    transition: opacity 200ms ease;
  }
  [data-testid="stDialog"] > div[data-entering]:not(:has(> [data-testid="stDialogResizeHandle"])) {
    animation: ht-fundido 200ms ease;
  }
  [data-testid="stPopoverBody"] {
    transition: opacity 150ms ease;
  }
  html {
    scroll-behavior: auto !important;
  }
  ::view-transition-old(ht-hoja) {
    animation: none;
  }
}
"""


def _compact(text: str) -> str:
    """Quita indentación y líneas vacías para que el parser Markdown no lo trate como código."""
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


# Íconos que le dan color a un botón (ver "Botones" en _RAW_CSS). Un botón sin estos íconos queda neutro.
ICONOS_ACCION = ("payments", "check_circle", "add", "savings", "flag", "add_shopping_cart", "checklist", "refresh",
                 "play_arrow")
ICONOS_ELIMINAR = ("delete", "block", "cancel", "close")


def _con_iconos(css: str) -> str:
    """Cambia %ACCION% y %ELIMINAR% por el selector de sus íconos."""
    for marca, iconos in (("%ACCION%", ICONOS_ACCION), ("%ELIMINAR%", ICONOS_ELIMINAR)):
        css = css.replace(marca, ":is(" + ", ".join(f'[aria-label="{i} icon"]' for i in iconos) + ")")
    return css


def _css_colores_calendario() -> str:
    """Muestra de color delante de cada opción del campo Color del calendario (st.pills, en COLORES_CALENDARIO)."""
    base = '[class*="st-key-cal_colores_"] [role="radiogroup"] > button'  # no el botón de ayuda del rótulo
    reglas = [f"{base}::before {{ content: ''; flex: none; width: 0.75rem; height: 0.75rem; border-radius: 50%;"
              " margin-right: 0.4rem; box-shadow: inset 0 0 0 1px rgba(30, 41, 59, 0.15); }",
              f"{base} {{ display: inline-flex; align-items: center; }}"]
    for i, (color, _) in enumerate(COLORES_CALENDARIO, start=1):
        fondo = color or f"linear-gradient(135deg, {AZUL} 50%, {MUTED_GOLD} 50%)"
        reglas.append(f"{base}:nth-of-type({i})::before {{ background: {fondo}; }}")
    return "\n".join(reglas)


CLEAN_CSS = _compact(_con_iconos(_RAW_CSS).replace("%LOGO%", LOGO_BLANCO) + "\n" + _css_colores_calendario())
STYLE_BLOCK = f"<style>\n{CLEAN_CSS}\n</style>"


# Duración de abrir/cerrar un st.expander. Streamlit la fija en 500 ms dentro de su JS (Web Animations API
# sobre la altura del <details>), sin opción ni CSS que la cambie; este script la reemplaza en la página.
# Se aplica una sola vez por carga (window.__htExpander). Con movimiento reducido, abre sin animación.
# Revisar al actualizar Streamlit: depende de que el expander anime `height` del <details> con animate().
EXPANDER_MS = 250
_EXPANDER_SCRIPT = (
    "<script>(() => { if (window.__htExpander) return; window.__htExpander = true;"
    " const animar = Element.prototype.animate;"
    " Element.prototype.animate = function (frames, opciones) {"
    "  if (this.tagName === 'DETAILS' && frames && frames.height && opciones && typeof opciones === 'object'"
    "      && this.closest('[data-testid=\"stExpander\"]')) {"
    "   const reducido = window.matchMedia('(prefers-reduced-motion: reduce)').matches;"
    f"   opciones = {{ ...opciones, duration: reducido ? 0 : {EXPANDER_MS} }};"
    "  }"
    "  return animar.call(this, frames, opciones);"
    " };"
    "})();</script>"
)


# Paso de hoja: al elegir con el puntero otra opción del menú lateral (también el logo y el perfil), la vista actual
# se levanta como una hoja de cuaderno, espera a que la nueva esté completa debajo y pasa (CSS en "Paso de hoja" de
# _RAW_CSS). El menú sigue respondiendo: otro clic durante la espera cambia el destino de la misma hoja, y mientras
# pasa empieza la siguiente. Con el teclado, o en un navegador sin View Transitions, el cambio es directo.
# Se instala una sola vez por carga (window.__htHoja).
HOJA_PASAR_MS = 1200  # lo que tarda en pasar, ya con la vista nueva lista
HOJA_ESPERA_MS = 6000  # si la vista nueva no está completa, la hoja pasa de todos modos
HOJA_CLIC_MS = 500  # máximo que el clic espera a que el navegador fotografíe la vista actual (suele ser un cuadro)
HOJA_CALMA_MS = 150  # sin cambios durante este tiempo = completa (tablas y gráficos se dibujan justo después)
_HOJA_SCRIPT = """<script>(() => {
  if (window.__htHoja || !document.startViewTransition) return;
  window.__htHoja = true;
  const html = document.documentElement;
  const q = (s) => document.querySelector(s);
  let turno = 0;
  let espera = null;  // la hoja levantada que aguarda la vista nueva
  let retenido = null;  // la opción pulsada, que se abre cuando la vista actual ya está fotografiada

  // La vista nueva puede terminar antes de que el navegador acabe de fotografiar la hoja (más lento cuanto más grande
  // la pantalla): sin anotar aquí que ya se ejecutó, revisar() no lo vería y esperaría el máximo.
  new MutationObserver((cambios) => {
    if (!espera) return;
    espera.quieta = Date.now();
    if (cambios.some((c) => c.target.dataset.testScriptState !== 'notRunning' || c.oldValue !== 'notRunning')) espera.corrio = true;
  }).observe(document.body, { subtree: true, attributeFilter: ['data-test-script-state'], attributeOldValue: true });

  const revisar = (mia) => {
    if (espera !== mia) return;
    const ahora = Date.now();
    const corriendo = q('[data-testid="stApp"]')?.dataset.testScriptState !== 'notRunning';
    mia.corrio = mia.corrio || corriendo;
    if (!mia.corrio || corriendo || q('[data-testid="stMain"] :is([data-stale="true"], [data-testid="stSkeleton"])')) {
      mia.quieta = ahora;
    }
    const lista = ahora - mia.quieta >= %CALMA%;
    if (!lista && ahora - mia.desde < %ESPERA%) { setTimeout(revisar, 40, mia); return; }
    espera = null;
    if (lista) delete html.dataset.htHoja;
    else { html.dataset.htHoja = 'llegando'; limpiar(mia.turno); }
    mia.soltar();
  };
  const limpiar = (mio) => {
    if (mio !== turno || espera) return;
    if (q('[data-testid="stApp"]')?.dataset.testScriptState === 'notRunning') delete html.dataset.htHoja;
    else setTimeout(limpiar, 100, mio);
  };

  // Sin retener el clic, una vista que responde rápido llegaría antes que la foto y pasaría la hoja equivocada.
  const abrir = () => {
    const el = retenido;
    if (!el) return;
    retenido = null;
    if (espera) Object.assign(espera, { desde: Date.now(), quieta: Date.now(), corrio: false });
    el.click();
  };

  // Devuelve si el clic queda retenido
  const pasar = (el) => {
    const main = q('[data-testid="stMain"]');
    if (!main) return false;
    if (espera) {
      if (retenido) { retenido = el; return true; }
      Object.assign(espera, { desde: Date.now(), quieta: Date.now(), corrio: false });
      return false;
    }
    const mio = ++turno;
    const mia = { turno: mio, desde: Date.now(), quieta: Date.now(), corrio: false };
    const completa = new Promise((r) => { mia.soltar = r; });
    espera = mia;
    retenido = el;
    setTimeout(abrir, %CLIC%);
    html.dataset.htPaso = '';
    const t = document.startViewTransition(() => {
      abrir();
      html.dataset.htHoja = 'cargando';
      main.scrollTop = 0;
      if (window.matchMedia('(max-width: 768px)').matches) {
        q('[data-testid="stSidebar"][data-collapsed="false"] [data-testid="stSidebarCollapseButton"] button')?.click();
      }
      revisar(mia);
    });
    t.ready.then(async () => {
      const reducido = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      const levantar = document.getAnimations().find((a) => a.animationName === 'ht-levantar-hoja');
      await Promise.all([completa, levantar?.finished]);
      const mover = (parte, desde, hasta) => html.animate([desde, hasta], {
        pseudoElement: `::view-transition-${parte}(ht-hoja)`, fill: 'both',
        duration: reducido ? 200 : %PASAR%, easing: reducido ? 'ease' : getComputedStyle(html).getPropertyValue('--ease-hoja'),
      });
      const giro = (y, x) => `perspective(var(--ht-perspectiva)) rotateY(${y}deg) skewY(${x}deg)`;
      const hoja = reducido ? mover('old', { opacity: 1 }, { opacity: 0 })
        : mover('old', { transform: giro(-12, -0.7), filter: 'brightness(1)' }, { transform: giro(-100, -6), filter: 'brightness(0.8)' });
      mover('new', { filter: reducido ? 'none' : 'brightness(0.86)' }, { filter: reducido ? 'none' : 'brightness(1)' });
      await hoja.finished;
      t.skipTransition();
    }).catch(() => {});  // otra hoja la reemplazó
    t.finished.finally(() => { if (mio === turno) delete html.dataset.htPaso; });
    return true;
  };

  // Las opciones del menú no emiten "change" (react-aria) y al llegar el clic ya pueden verse elegidas: al apoyar
  // el puntero se anota si la opción ya estaba abierta. El teclado no pasa por aquí.
  const enlace = (e) => e.target.closest?.('[data-testid="stSidebar"] [class*="st-key-nav_"] [data-testid="stRadioOption"],'
    + ' .st-key-sb_logo button, .st-key-sb_cuenta button');
  let apoyado = null;
  document.addEventListener('pointerdown', (e) => {
    const el = enlace(e);
    apoyado = el && !(el.closest('.st-key-sb_logo') ? q('.st-key-nav_inicio [data-selected="true"]')
      : el.closest('.st-key-sb_cuenta') ? q('.ht-profile-activo') : el.dataset.selected === 'true') ? el : null;
  }, true);
  document.addEventListener('click', (e) => {
    const el = enlace(e);
    // react-aria repite el clic a los 80 ms si no lo ve llegar: mientras está retenido también se descarta
    if (el && (el === retenido || (el === apoyado && pasar(el)))) {
      e.preventDefault();
      e.stopImmediatePropagation();
    }
    apoyado = null;
  }, true);
})();</script>""".replace("%ESPERA%", str(HOJA_ESPERA_MS)).replace(
    "%CALMA%", str(HOJA_CALMA_MS)).replace("%CLIC%", str(HOJA_CLIC_MS)).replace("%PASAR%", str(HOJA_PASAR_MS))


# Miles en los campos numéricos (st.number_input): el campo del navegador (type="number") no admite puntos, así que
# el valor no se toca y solo se dibuja con formato, desde 1.000 (CSS en "Miles en los campos numéricos" de _RAW_CSS):
# encima del campo cuando no se está escribiendo (data-ht-miles) y en una etiqueta sobre él mientras se escribe.
# No escribir el valor con puntos en el campo: Streamlit leería 1.500.000 como 1,5. React copia el valor al atributo
# `value` salvo en el campo enfocado: por eso se vigila ese atributo. Se instala una vez por carga (window.__htMiles).
# Sumas: al escribir + el número pasa a `sumas` y el campo queda vacío para el siguiente, así siempre tiene un número
# válido; al salir, con Enter o con = se escribe el total, antes de que Streamlit lea el campo (fase de captura).
# Borrar con el campo vacío recupera el número anterior.
_MILES_SCRIPT = """<script>(() => {
  if (window.__htMiles) return;
  window.__htMiles = true;
  const CAMPO = '[data-testid="stNumberInputContainer"] input';
  const conMiles = (valor) => {
    const partes = /^(-?)([0-9]+)(?:[.]([0-9]+))?$/.exec(valor);
    if (!partes) return '';
    const entero = partes[2].replace(/^0+(?=[0-9])/, '');
    if (entero.length < 4) return '';
    return partes[1] + entero.replace(/[0-9](?=(?:[0-9]{3})+$)/g, '$&.') + (partes[3] ? ',' + partes[3] : '');
  };
  const etiqueta = document.createElement('div');
  etiqueta.className = 'ht-miles';
  etiqueta.hidden = true;
  etiqueta.setAttribute('aria-hidden', 'true');
  // Con esta marca, las ventanas de Streamlit (React Aria) no la dejan inactiva ni toman su clic como uno de afuera.
  etiqueta.setAttribute('data-react-aria-top-layer', 'true');
  const cifra = document.createElement('span');
  const boton = document.createElement('button');
  boton.type = 'button';
  boton.tabIndex = -1;
  boton.textContent = '+ Sumar';
  etiqueta.append(cifra, boton);
  document.body.appendChild(etiqueta);

  const sumas = new WeakMap();  // campo -> números ya sumados
  const mostrar = (n) => conMiles(String(n)) || String(n).replace('.', ',');
  const total = (campo) => Number([...(sumas.get(campo) || []), Number(campo.value) || 0]
    .reduce((a, b) => a + b, 0).toFixed(6));
  const escribir = (campo, valor) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(campo, valor);
    campo.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const dibujarSuma = (campo) => {
    const caja = campo.closest('[data-testid="stNumberInputContainer"]');
    const previos = sumas.get(campo);
    if (!caja) return;
    if (!previos) { caja.removeAttribute('data-ht-suma'); return; }
    let texto = mostrar(Number(previos.reduce((a, b) => a + b, 0).toFixed(6))) + ' +';
    if (campo.offsetWidth < texto.length * 9 + 90) texto = '+';  // campo angosto: el detalle va en la etiqueta
    caja.style.setProperty('--ht-suma-ancho', 'calc(0.75rem + ' + (texto.length + 0.5) + 'ch)');
    caja.setAttribute('data-ht-suma', texto);
  };
  const sumar = (campo) => {
    if (campo.value === '' || campo.disabled || campo.readOnly) return;
    sumas.set(campo, [...(sumas.get(campo) || []), Number(campo.value)]);
    escribir(campo, '');
    dibujarSuma(campo);
    ubicar();
  };
  const terminar = (campo) => {
    if (!sumas.has(campo)) return;
    const valor = total(campo);
    sumas.delete(campo);
    dibujarSuma(campo);
    escribir(campo, String(valor));
  };

  const marcar = (campo) => {
    const caja = campo.closest('[data-testid="stNumberInputContainer"]');
    const texto = conMiles(campo.value);
    if (!caja || (caja.getAttribute('data-ht-miles') || '') === texto) return;
    if (texto) caja.setAttribute('data-ht-miles', texto); else caja.removeAttribute('data-ht-miles');
  };
  const ubicar = () => {
    const campo = document.activeElement;
    const enCampo = campo && campo.matches(CAMPO);
    const previos = enCampo && sumas.get(campo);
    let texto = enCampo ? conMiles(campo.value) : '';
    if (previos) {
      const partes = [...previos, ...(campo.value === '' ? [] : [Number(campo.value)])].map(mostrar);
      texto = (partes.length > 3 ? '… + ' : '') + partes.slice(-3).join(' + ') + ' = ' + mostrar(total(campo));
    }
    // El botón sale en los campos de dinero (su paso es mayor que 1), no en días, cuotas o cantidades.
    boton.hidden = !enCampo || !(Number(campo.step) > 1) || !(Number(campo.value) > 0);
    etiqueta.hidden = !texto && (boton.hidden || !matchMedia('(pointer: coarse)').matches);
    if (etiqueta.hidden) return;
    const r = campo.closest('[data-testid="stNumberInputContainer"]').getBoundingClientRect();
    cifra.textContent = texto;
    etiqueta.style.right = (document.documentElement.clientWidth - r.right) + 'px';
    etiqueta.style.top = (r.top - etiqueta.offsetHeight - 4) + 'px';
  };
  let pendiente = false;
  const revisar = () => {
    if (pendiente) return;
    pendiente = true;
    requestAnimationFrame(() => {
      pendiente = false;
      document.querySelectorAll(CAMPO).forEach(marcar);
      ubicar();
    });
  };
  new MutationObserver((cambios) => {
    let nuevos = false;
    for (const c of cambios) {
      if (c.type === 'childList') nuevos = true;
      else if (c.target.matches(CAMPO)) marcar(c.target);
    }
    if (nuevos) revisar();
  }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['value'] });
  document.addEventListener('input', (e) => {
    if (e.target.matches?.(CAMPO)) { marcar(e.target); ubicar(); }
  }, true);
  document.addEventListener('beforeinput', (e) => {
    if (!e.target.matches?.(CAMPO) || (e.data !== '+' && e.data !== '=')) return;
    e.preventDefault();
    if (e.data === '+') sumar(e.target); else terminar(e.target);
  }, true);
  document.addEventListener('keydown', (e) => {
    const campo = e.target;
    if (!campo.matches?.(CAMPO) || !sumas.has(campo)) return;
    if (e.key === 'Enter') terminar(campo);
    else if (e.key === 'Backspace' && campo.value === '' && !campo.validity.badInput) {
      e.preventDefault();
      const previos = sumas.get(campo);
      const ultimo = previos.pop();
      if (!previos.length) sumas.delete(campo);
      escribir(campo, String(ultimo));
      dibujarSuma(campo);
      ubicar();
    }
  }, true);
  document.addEventListener('focusout', (e) => { if (e.target.matches?.(CAMPO)) terminar(e.target); }, true);
  // Al entrar a un campo se selecciona todo, como con Tab: si no, un clic en «0,00» deja el cursor al final y escribir
  // 20 daría 0,0020. Solo el primer clic: el siguiente ubica el cursor para corregir una cifra.
  let recien = null;
  document.addEventListener('focusin', (e) => {
    recien = e.target.matches?.(CAMPO) ? e.target : null;
    if (recien) recien.select();
  }, true);
  document.addEventListener('click', (e) => {
    if (recien && e.target === recien) recien.select();
    recien = null;
  }, true);
  document.addEventListener('beforeinput', () => { recien = null; }, true);
  // Sin soltar el campo: si perdiera el foco, el teclado del teléfono se cerraría.
  boton.addEventListener('pointerdown', (e) => { e.preventDefault(); e.stopPropagation(); });
  boton.addEventListener('mousedown', (e) => { e.preventDefault(); e.stopPropagation(); });
  boton.addEventListener('click', (e) => {
    e.stopPropagation();
    if (document.activeElement?.matches(CAMPO)) sumar(document.activeElement);
  });
  for (const tipo of ['focusin', 'focusout', 'keyup', 'click']) document.addEventListener(tipo, revisar, true);
  const mover = () => { if (!etiqueta.hidden) ubicar(); };
  document.addEventListener('scroll', mover, true);
  window.addEventListener('resize', mover);
  revisar();
})();</script>"""


# Marca la página cuando corre en Streamlit Community Cloud, que la muestra dentro de otra con la ruta /~/+/ (ver
# «Insignias de Streamlit Community Cloud» en el CSS).
_NUBE_SCRIPT = """<script>
  if (location.pathname.startsWith('/~/+')) document.documentElement.setAttribute('data-ht-nube', '');
</script>"""


# Selectores que admiten un nombre nuevo (accept_new_options): Streamlit solo guarda lo escrito con Enter o al tocar
# «Add: …», y lo borra al pasar a otro campo. Aquí se elige esa opción al salir (o la que ya existe con ese nombre, sin
# distinguir mayúsculas ni tildes). Con Escape se descarta. Los demás selectores no tienen la opción __creatable__.
_NUEVOS_SCRIPT = """<script>(() => {
  if (window.__htNuevos) return;
  window.__htNuevos = true;
  const plano = t => t.normalize('NFD').replace(/[\\u0300-\\u036f]/g, '').trim().toLowerCase();
  const elegir = (campo, destino) => {
    if (!campo.matches?.('[role="combobox"][aria-controls]') || !campo.value.trim()) return;
    const lista = document.getElementById(campo.getAttribute('aria-controls'));
    const nueva = lista?.querySelector('[data-key="__creatable__"]');
    if (!nueva || (destino && lista.contains(destino))) return;
    const igual = [...lista.querySelectorAll('[role="option"]')]
      .find(o => o !== nueva && plano(o.textContent) === plano(campo.value));
    (igual || nueva).click();
  };
  // isTrusted: la lista simula salidas del campo mientras se escribe
  document.addEventListener('focusout', e => { if (e.isTrusted) elegir(e.target, e.relatedTarget); }, true);
  // Tab: el selector descarta lo escrito antes de perder el foco
  document.addEventListener('keydown', e => { if (e.key === 'Tab') elegir(e.target); }, true);
})();</script>"""


def apply_custom_styles() -> None:
    """Inyecta las fuentes y el CSS global del sistema de diseño. Llamar una vez por ejecución."""
    if hasattr(st, "html"):
        # st.html con solo <style> se aplica a la página sin ocupar espacio ni pasar por Markdown.
        st.html(STYLE_BLOCK)
        st.html(_EXPANDER_SCRIPT, unsafe_allow_javascript=True)
        st.html(_HOJA_SCRIPT, unsafe_allow_javascript=True)
        st.html(_MILES_SCRIPT, unsafe_allow_javascript=True)
        st.html(_NUBE_SCRIPT, unsafe_allow_javascript=True)
        st.html(_NUEVOS_SCRIPT, unsafe_allow_javascript=True)
    else:
        st.markdown(STYLE_BLOCK, unsafe_allow_html=True)


def cerrar_sidebar_movil(nonce: int) -> None:
    """Tras elegir una vista: la muestra desde arriba (Streamlit conserva el scroll de la anterior) y, en
    pantallas angostas donde el sidebar tapa el contenido (hasta 768 px), lo cierra.
    `nonce` cambia en cada navegación para que el script se vuelva a ejecutar."""
    # El scroll se lleva arriba cuando la vista terminó de dibujarse (sin ejecución en curso ni elementos
    # viejos en pantalla); si se hace antes, el navegador conserva la posición al reemplazar el contenido.
    st.html(
        f"<script>/* nav {nonce} */"
        "(() => { const t0 = Date.now(); const arriba = () => {"
        "  const app = document.querySelector('[data-testid=\"stApp\"]');"
        "  const listo = app && app.dataset.testScriptState === 'notRunning'"
        "    && !document.querySelector('[data-stale=\"true\"]');"
        "  if (!listo && Date.now() - t0 < 5000) { setTimeout(arriba, 100); return; }"
        "  const m = document.querySelector('[data-testid=\"stMain\"]');"
        "  if (m) requestAnimationFrame(() => { m.scrollTop = 0; });"
        "  const op = document.querySelector('[data-testid=\"stSidebar\"] [data-testid=\"stRadioOption\"]:has(input:checked)');"
        "  if (op) op.scrollIntoView({ block: 'nearest' });"
        "}; arriba(); })();"
        "if (window.matchMedia('(max-width: 768px)').matches) {"
        "  const b = document.querySelector('[data-testid=\"stSidebar\"][data-collapsed=\"false\"]'"
        "    + ' [data-testid=\"stSidebarCollapseButton\"] button');"
        "  if (b) b.click();"
        "}</script>",
        unsafe_allow_javascript=True,
    )


def _render_html(html: str, sidebar: bool = False) -> None:
    target = st.sidebar if sidebar else st
    target.markdown(_compact(html), unsafe_allow_html=True)


def render_sidebar_brand(title: str = "HOMETHINKS", subtitle: str = "Panel del hogar", sidebar: bool = True) -> None:
    """Marca de la aplicación en la parte superior del sidebar. Con `sidebar=False` se dibuja en el contenedor
    actual (app.py la pone dentro de `sb_marca`, con el botón que lleva al Dashboard)."""
    _render_html(
        f"<div class='ht-brand'>"
        f"<img class='ht-brand-logo' src='data:image/png;base64,{LOGO_BLANCO}' alt=''>"
        f"<div><div class='ht-brand-title'>{escape(title)}</div>"
        f"<div class='ht-brand-sub'>{escape(subtitle)}</div></div>"
        f"</div>",
        sidebar=sidebar,
    )


def render_login_brand(titulo: str = "", detalle: str = "", sub: str = "Panel del hogar") -> None:
    """Logo y marca en la tarjeta de inicio de sesión. El nombre de la pantalla va en `sub`, o debajo en `titulo`."""
    pantalla = (f"<div class='ht-login-heading' role='heading' aria-level='2'>{escape(titulo)}</div>"
                f"<div class='ht-login-detail'>{escape(detalle)}</div>") if titulo else ""
    _render_html(
        f"<div class='ht-login-brand'>"
        f"<div class='ht-login-art'><img src='data:image/jpeg;base64,{LOGIN_ARTE}' alt=''></div>"
        f"<div class='ht-login-logo'><img src='data:image/png;base64,{LOGO_BLANCO}' alt=''></div>"
        f"<div class='ht-login-title' role='heading' aria-level='1'>HOMETHINKS</div>"
        f"<div class='ht-login-sub'>{escape(sub)}</div>"
        f"{pantalla}"
        f"</div>"
    )


def render_login_footer(texto: str) -> None:
    _render_html(f"<div class='ht-login-foot'>{escape(texto)}</div>")


def guardar_cookie(nombre: str, valor: str, vence: int) -> None:
    """Guarda una cookie hasta `vence` (segundos Unix). `valor` no debe llevar comillas ni punto y coma."""
    st.html(
        f"<script>document.cookie = '{nombre}={valor}; path=/; SameSite=Strict; expires='"
        f" + new Date({vence} * 1000).toUTCString() + (location.protocol === 'https:' ? '; Secure' : '');</script>",
        unsafe_allow_javascript=True,
    )


# Lee una cookie en el navegador y la devuelve a Python. Hace falta en Streamlit Community Cloud: su proxy quita
# casi todas las cookies de la conexión, así que st.context.cookies llega vacío aunque el navegador las tenga.
_LECTOR_COOKIE = st.components.v2.component(
    "ht_leer_cookie",
    # Con saltos de línea: Streamlit toma un texto de una sola línea por la ruta de un archivo.
    js="export default function ({ data, setStateValue }) {\n"
       "  const par = document.cookie.split('; ').find((c) => c.startsWith(data + '='));\n"
       "  setStateValue('valor', par ? par.slice(data.length + 1) : '');\n"
       "}\n",
)


def leer_cookie(nombre: str, key: str) -> str | None:
    """Valor de la cookie `nombre` leído en el navegador. En la primera ejecución de la sesión devuelve None
    (el navegador aún no respondió) y Streamlit vuelve a ejecutar la app en cuanto llega; "" = no existe."""
    resultado = _LECTOR_COOKIE(key=key, data=nombre, default={"valor": None}, height=0,
                               on_valor_change=lambda: None)
    return resultado.valor


def borrar_cookie(nombre: str) -> None:
    st.html(f"<script>document.cookie = '{nombre}=; path=/; SameSite=Strict; max-age=0';</script>",
            unsafe_allow_javascript=True)


def render_sidebar_group(title: str, icono: str) -> None:
    """Título plegable de un módulo en el menú (solo su ícono con el menú contraído). Va en el mismo contenedor que sus
    enlaces, que el CSS oculta mientras esté cerrado. `icono`: nombre de Material Symbols."""
    _render_html(f"<details class='ht-nav-group'><summary><span aria-hidden='true' translate='no'>{escape(icono)}</span>"
                 f"<strong>{escape(title)}</strong></summary></details>")


def render_sidebar_profile(
    initials: str = "AD",
    user_name: str = "Administrador",
    role_label: str = "Hogar Principal",
    activo: bool = False,
) -> None:
    """Perfil del usuario activo, al pie del sidebar. Llamar dentro de `with st.sidebar:`. `activo`: Mi Cuenta
    está abierta."""
    _render_html(
        f"<div class='ht-profile{' ht-profile-activo' if activo else ''}'>"
        f"<div class='ht-avatar'>{escape(initials)}</div>"
        f"<div><div class='ht-profile-name'>{escape(user_name)}</div>"
        f"<div class='ht-profile-meta'>{escape(role_label)}</div></div>"
        f"</div>"
    )


def render_page_header(title: str, subtitle: str) -> None:
    """Encabezado principal de cada vista: título h2 en Playfair Display y subtítulo."""
    _render_html(
        f"<div class='ht-page-header'>"
        f"<h2 class='ht-page-title'>{escape(title)}</h2>"
        f"<div class='ht-page-sub'>{escape(subtitle)}</div>"
        f"</div>"
    )


# ---------- Alias compatibles con la versión anterior (usados en app.py) ----------
def aplicar_estilos() -> None:
    apply_custom_styles()


def marca_sidebar() -> None:
    render_sidebar_brand()


def perfil_sidebar(nombre: str, usuario: str, familia: str) -> None:
    iniciales = "".join(p[0] for p in nombre.split()[:2]).upper() or "?"
    render_sidebar_profile(iniciales, nombre, familia)
