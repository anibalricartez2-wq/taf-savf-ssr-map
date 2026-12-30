import streamlit as st
import requests
import folium
from streamlit_folium import st_folium
from datetime import datetime, timezone

st.set_page_config(page_title="Vigilancia FIR SAVC - Mapa", layout="wide")

# ==========================================
# AERÓDROMOS FIR SAVC CLASIFICADOS
# ==========================================
ESTACIONES_SAVC = {
    # Internacionales
    "SAVC": {"nombre": "Comodoro Rivadavia", "lat": -45.7853, "lon": -67.4655, "tipo": "Internacional"},
    "SAWG": {"nombre": "Río Gallegos", "lat": -51.6089, "lon": -69.3126, "tipo": "Internacional"},
    "SAWH": {"nombre": "Ushuaia", "lat": -54.8433, "lon": -68.2956, "tipo": "Internacional"},
    "SAWE": {"nombre": "Río Grande", "lat": -53.7777, "lon": -67.7494, "tipo": "Internacional"},
    # Nacionales
    "SAVT": {"nombre": "Trelew", "lat": -43.2105, "lon": -65.2703, "tipo": "Nacional"},
    "SAVE": {"nombre": "Esquel", "lat": -42.9080, "lon": -71.1395, "tipo": "Nacional"},
    "SAVV": {"nombre": "Viedma", "lat": -40.8692, "lon": -63.0003, "tipo": "Nacional"},
    "SAWC": {"nombre": "El Calafate", "lat": -50.2803, "lon": -72.0531, "tipo": "Nacional"},
}

# Polígono oficial aproximado de la FIR Comodoro Rivadavia (SAVF)
# Nota: El límite sur hacia el Polo Sur se proyecta a -85.0° para compatibilidad con Web Mercator (Leaflet/OSM).
FIR_SAVF_COORDS = [
    # Inicio (Norte / Límite con FIR Ezeiza)
    [-39.2833, -63.1167],  # 39°17'S 063°07'W (Costa bonaerense)
    [-46.0000, -45.0000],  # 46°00'S 045°00'W
    # Este (Sector Oceánico Atlántico)
    [-46.0000, -10.0000],  # 46°00'S 010°00'W
    [-85.0000, -10.0000],  # Meridiano 010°00'W hacia el Polo Sur
    # Sur y Suroeste (Sector Antártico y Pasaje de Drake)
    [-85.0000, -74.0000],  # Desde Polo Sur por meridiano 074°00'W
    [-60.0000, -74.0000],  # 60°00'S 074°00'W
    [-60.0000, -67.2667],  # 60°00'S 067°16'W
    # Canal Beagle e Isla de los Estados
    [-58.3500, -67.2667],  # 58°21'S 067°16'W
    [-56.3667, -67.2667],  # 56°22'S 067°16'W
    [-56.3667, -65.7167],  # 56°22'S 065°43'W
    [-55.3667, -65.7167],  # 55°22'S 065°43'W
    [-55.1833, -66.0667],  # 55°11'S 066°04'W
    [-55.1167, -66.4167],  # 55°07'S 066°25'W
    # Oeste (Límite internacional fronterizo con Chile)
    [-54.8500, -68.6000],  # Canal Beagle / Isla Grande TdF
    [-52.6500, -68.6000],  # Boca Oriental Estrecho de Magallanes aprox.
    [-52.0000, -70.0000],  # Límite Santa Cruz / Magallanes
    [-51.7000, -72.2500],  # Última Esperanza / El Calafate
    [-50.5000, -73.5000],  # Hielo Continental Sur
    [-49.3000, -73.1000],  # El Chaltén / Fitz Roy
    [-48.0000, -72.3000],  # Lago O'Higgins / San Martín
    [-46.8000, -71.9500],  # Perito Moreno / Lago Buenos Aires
    [-45.0000, -71.6500],  # Límite Chubut
    [-43.5000, -71.7500],  # Futaleufú / Trevelin
    [-42.0000, -71.7500],  # Lago Puelo / El Bolsón
    [-41.4500, -71.8500],  # 41°27'S - Frontera Chile
    # Noroeste (Arco 35 NM VOR BAR y cierre con FIR Ezeiza)
    [-41.7000, -71.1500],  # Referencia sur arco 35 NM VOR BAR
    [-41.3333, -70.4500],  # 41°20'S 070°27'W
    [-39.2833, -63.1167],  # Cierre en 39°17'S 063°07'W
]

COLOR_SIGMET = {
    "TS": "#9b59b6",    # Tormenta (violeta)
    "TURB": "#e67e22",  # Turbulencia (naranja)
    "ICE": "#00bcd4",   # Engelamiento (cian)
    "MTW": "#f1c40f",   # Onda de montaña (amarillo)
    "VA": "#2c3e50",    # Ceniza volcánica (gris oscuro)
}

SIGWX_URLS = {
    "SIGWX Alto Nivel — Américas (SWH / FL250–FL630)": [
        "https://aviationweather.gov/data/products/sigwx/swh_americas.png",
        "https://aviationweather.gov/data/products/sigwx/swh_americas.gif",
    ],
    "SIGWX Alto Nivel — Atlántico / Sudamérica (Area B1)": [
        "https://aviationweather.gov/data/products/sigwx/swh_b1.png",
        "https://aviationweather.gov/data/products/sigwx/swh_b1.gif",
    ],
    "SIGWX Nivel Medio — Américas (SWM / FL100–FL450)": [
        "https://aviationweather.gov/data/products/sigwx/swm_americas.png",
        "https://aviationweather.gov/data/products/sigwx/swm_americas.gif",
    ],
}

UMBRALES_VIS = [800, 1500, 3000, 5000]
UMBRALES_TECHO = [200, 500, 1000, 1500]
WX_SIG = ("TS", "GR", "GS", "FZ", "RA", "DZ", "SN", "SG", "PL", "FG", "SS", "DS", "FC", "VA", "BLSN", "DRSN")

# ==========================================
# CONSULTAS GRATUITAS SIN API KEY (REFRESH 15 MIN)
# ==========================================
@st.cache_data(ttl=900)
def obtener_datos_awc(icaos: list):
    ids = ",".join(icaos)
    headers = {"User-Agent": "Vigilancia-FIR-SAVC-Streamlit/1.0"}
    metars, tafs = {}, {}

    try:
        r_m = requests.get(
            f"https://aviationweather.gov/api/data/metar?ids={ids}&format=json",
            headers=headers,
            timeout=15,
        )
        if r_m.status_code == 200 and r_m.text.strip():
            for item in r_m.json():
                metars[item.get("icaoId")] = item

        r_t = requests.get(
            f"https://aviationweather.gov/api/data/taf?ids={ids}&format=json",
            headers=headers,
            timeout=15,
        )
        if r_t.status_code == 200 and r_t.text.strip():
            for item in r_t.json():
                tafs[item.get("icaoId")] = item
    except Exception as e:
        st.error(f"Error consultando METAR/TAF en AviationWeather: {e}")

    ultima_actualizacion = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    return metars, tafs, ultima_actualizacion

@st.cache_data(ttl=900)
def obtener_sigmets_savf():
    headers = {"User-Agent": "Vigilancia-FIR-SAVC-Streamlit/1.0"}
    sigmets_savf = []
    sigmets_arg = []
    try:
        r = requests.get(
            "https://aviationweather.gov/api/data/isigmet?format=json",
            headers=headers,
            timeout=15,
        )
        if r.status_code == 200 and r.text.strip():
            for s in r.json():
                icao_emisor = str(s.get("icaoId") or "").upper()
                fir_id = str(s.get("firId") or "").upper()
                fir_name = str(s.get("firName") or "").upper()
                raw = str(s.get("rawSigmet") or "").upper()

                if fir_id.startswith("SA") or icao_emisor.startswith("SA"):
                    sigmets_arg.append(s)

                if (
                    fir_id in ("SAVF", "SAVC")
                    or icao_emisor in ("SAVF", "SAVC")
                    or "SAVF" in raw
                    or "SAVC" in raw
                    or "COMODORO" in raw
                    or "COMODORO" in fir_name
                ):
                    sigmets_savf.append(s)
    except Exception as e:
        st.warning(f"No se pudieron consultar SIGMETs: {e}")
    return sigmets_savf, sigmets_arg

@st.cache_data(ttl=900)
def descargar_imagen_sigwx(urls: list):
    headers = {"User-Agent": "Vigilancia-FIR-SAVC-Streamlit/1.0"}
    for u in urls:
        try:
            r = requests.get(u, headers=headers, timeout=15)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                return r.content, u
        except Exception:
            continue
    return None, None

# ==========================================
# FUNCIONES AUXILIARES DE AUDITORÍA
# ==========================================
def obtener_vis_metros(vis_val):
    if vis_val is None:
        return 9999
    if isinstance(vis_val, (int, float)):
        return float(vis_val) * 1609.34 if vis_val <= 15 else float(vis_val)
    s = str(vis_val).replace("+", "").strip()
    try:
        v = float(s)
        return v * 1609.34 if v <= 15 else v
    except Exception:
        return 9999

def obtener_techo_ft(clouds: list):
    if not clouds:
        return 9999
    techos = []
    for c in clouds:
        cover = str(c.get("cover", "")).upper()
        if cover in ("BKN", "OVC", "OVX", "VV"):
            base = c.get("base")
            if isinstance(base, (int, float)):
                techos.append(base)
    return min(techos) if techos else 9999

def extraer_wx_sig(wx_str: str):
    encontrados = set()
    if not wx_str:
        return encontrados
    w = wx_str.upper()
    for sig in WX_SIG:
        if sig in w:
            encontrados.add(sig)
    return encontrados

def cruza_umbral(v1: float, v2: float, umbrales: list):
    for u in umbrales:
        if (v1 < u <= v2) or (v2 < u <= v1):
            return u
    return None

def diff_angular(d1, d2):
    d = abs(d1 - d2) % 360
    return 360 - d if d > 180 else d

def fcst_activos(taf_data: dict, ref_epoch: float):
    fcsts = taf_data.get("fcsts") or []
    if not fcsts:
        return None, []

    base = fcsts[0]
    temporales = []

    for f in fcsts:
        t_from = f.get("timeFrom", 0)
        t_to = f.get("timeTo", 0)
        fcst_change = str(f.get("fcstChange") or "").upper()

        if t_from <= ref_epoch <= t_to:
            if fcst_change in ("TEMPO", "PROB"):
                temporales.append(f)
            else:
                base = f
        elif t_from <= ref_epoch and fcst_change in ("FM", "BECMG"):
            base = f

    return base, temporales

def comparar_bloque(m_data: dict, f_block: dict, filtros: dict):
    desvios = []

    # --- VIENTO / RÁFAGAS ---
    m_spd = m_data.get("wspd") or 0
    m_gst = m_data.get("wgst") or 0
    m_dir = m_data.get("wdir")

    f_spd = f_block.get("wspd") or 0
    f_gst = f_block.get("wgst") or 0
    f_dir = f_block.get("wdir")

    if filtros["viento"]:
        if abs(m_spd - f_spd) >= 10:
            desvios.append(f"Viento: METAR {m_spd} kt vs TAF {f_spd} kt")
        if abs(m_gst - f_gst) >= 10 and (m_gst > 0 or f_gst > 0):
            desvios.append(f"Ráfaga: METAR {m_gst} kt vs TAF {f_gst} kt")

    # --- DIRECCIÓN ---
    if filtros["direccion"]:
        if isinstance(m_dir, (int, float)) and isinstance(f_dir, (int, float)) and (m_spd >= 10 or f_spd >= 10):
            da = diff_angular(m_dir, f_dir)
            if da >= 60:
                desvios.append(f"Dirección: {int(m_dir)}° vs {int(f_dir)}° (Δ{int(da)}°)")

    # --- VISIBILIDAD ---
    if filtros["visibilidad"]:
        m_vis = obtener_vis_metros(m_data.get("visib"))
        f_vis = obtener_vis_metros(f_block.get("visib"))
        u_vis = cruza_umbral(m_vis, f_vis, UMBRALES_VIS)
        if u_vis is not None:
            desvios.append(f"Visibilidad: {int(m_vis)} m vs TAF {int(f_vis)} m (umbral {u_vis} m)")

    # --- TECHO ---
    if filtros["techo"]:
        m_cig = obtener_techo_ft(m_data.get("clouds"))
        f_cig = obtener_techo_ft(f_block.get("clouds"))
        u_cig = cruza_umbral(m_cig, f_cig, UMBRALES_TECHO)
        if u_cig is not None:
            m_txt = f"{int(m_cig)} ft" if m_cig < 9999 else "SIN TECHO"
            f_txt = f"{int(f_cig)} ft" if f_cig < 9999 else "SIN TECHO"
            desvios.append(f"Techo: {m_txt} vs TAF {f_txt} (umbral {u_cig} ft)")

    # --- TIEMPO PRESENTE (WX) ---
    if filtros["wx"]:
        m_wx = extraer_wx_sig(m_data.get("wxString"))
        f_wx = extraer_wx_sig(f_block.get("wxString"))
        if m_wx != f_wx:
            faltan = m_wx - f_wx
            sobran = f_wx - m_wx
            if faltan:
                desvios.append(f"WX no previsto: {', '.join(sorted(faltan))}")
            if sobran:
                desvios.append(f"WX cesó/no ocurre: {', '.join(sorted(sobran))}")

    return desvios

def evaluar_cumplimiento_taf(m_data: dict, t_data: dict, filtros: dict):
    if not m_data or not t_data:
        return None, ["Falta METAR o TAF vigente"]

    ref_epoch = m_data.get("obsTime") or datetime.now(timezone.utc).timestamp()
    base, temporales = fcst_activos(t_data, ref_epoch)
    if not base:
        return None, ["TAF sin periodos decodificables"]

    desvios_base = comparar_bloque(m_data, base, filtros)
    if not desvios_base:
        return True, []

    for temp in temporales:
        if len(comparar_bloque(m_data, temp, filtros)) == 0:
            return True, ["Cubierto por TEMPO/PROB vigente"]

    return False, desvios_base

def generar_boletin(desvios_int: list, desvios_nac: list, sigmets: list, fecha_utc: str, filtros: dict):
    criterios_activos = [k.upper() for k, v in filtros.items() if v]
    lineas = [
        "==================================================",
        "  BOLETÍN DE DESVÍOS METAR/TAF — FIR SAVC",
        f"  Emisión: {fecha_utc}",
        f"  Criterios activos: {', '.join(criterios_activos) if criterios_activos else 'NINGUNO'}",
        "==================================================",
        "",
    ]

    lineas.append("■ AERÓDROMOS INTERNACIONALES (SAVC, SAWG, SAWH, SAWE)")
    lineas.append("--------------------------------------------------")
    if desvios_int:
        for d in desvios_int:
            lineas.append(f"• {d['icao']} ({d['nombre']})")
            lineas.append(f"  Desvío: {' | '.join(d['motivos'])}")
            lineas.append(f"  METAR : {d['metar']}")
            lineas.append(f"  TAF   : {d['taf']}")
            lineas.append("")
    else:
        lineas.append("  Sin desviaciones registradas.")
        lineas.append("")

    lineas.append("■ AERÓDROMOS NACIONALES (SAVT, SAVE, SAVV, SAWC)")
    lineas.append("--------------------------------------------------")
    if desvios_nac:
        for d in desvios_nac:
            lineas.append(f"• {d['icao']} ({d['nombre']})")
            lineas.append(f"  Desvío: {' | '.join(d['motivos'])}")
            lineas.append(f"  METAR : {d['metar']}")
            lineas.append(f"  TAF   : {d['taf']}")
            lineas.append("")
    else:
        lineas.append("  Sin desviaciones registradas.")
        lineas.append("")

    lineas.append("■ SIGMET VIGENTES (FIR SAVF)")
    lineas.append("--------------------------------------------------")
    if sigmets:
        for s in sigmets:
            hazard = str(s.get("hazard") or "OTRO").upper()
            raw_s = s.get("rawSigmet", "Sin texto")
            lineas.append(f"• [{hazard}] {raw_s}")
            lineas.append("")
    else:
        lineas.append("  Sin SIGMET vigentes.")
        lineas.append("")

    return "\n".join(lineas)

# ==========================================
# GENERADOR DE PROPUESTA TAF AMD (FORMATO OMM)
# ==========================================
def formatear_viento_omm(wdir, wspd, wgst):
    spd = int(round(wspd or 0))
    gst = int(round(wgst or 0))
    if spd == 0:
        return "00000KT"
    if isinstance(wdir, (int, float)):
        dir_str = f"{int(round(wdir / 10.0) * 10) % 360:03d}"
        if dir_str == "000":
            dir_str = "360"
    else:
        dir_str = "VRB"
    if gst > spd:
        return f"{dir_str}{spd:02d}G{gst:02d}KT"
    return f"{dir_str}{spd:02d}KT"

def formatear_vis_omm(vis_val):
    vis_m = obtener_vis_metros(vis_val)
    if vis_m >= 9999:
        return "9999"
    if vis_m < 800:
        v = int(vis_m // 50 * 50)
    elif vis_m < 5000:
        v = int(vis_m // 100 * 100)
    else:
        v = int(vis_m // 1000 * 1000)
    return f"{max(0, min(9999, v)):04d}"

def formatear_nubes_omm(clouds: list):
    if not clouds:
        return "NSC"
    partes = []
    for c in clouds:
        cover = str(c.get("cover", "")).upper()
        base = c.get("base")
        if cover in ("CLR", "SKC", "NSC", "CAVOK"):
            continue
        if cover in ("FEW", "SCT", "BKN", "OVC", "VV") and isinstance(base, (int, float)):
            alt_hh = max(0, int(round(base / 100.0)))
            partes.append(f"{cover}{alt_hh:03d}")
    return " ".join(partes) if partes else "NSC"

def formatear_grupo_taf_fcst(f_block: dict):
    """Formatea un bloque futuro (FM / BECMG / TEMPO) al estilo OMM."""
    fcst_change = str(f_block.get("fcstChange") or "").upper()
    t_from = f_block.get("timeFrom")
    t_to = f_block.get("timeTo")

    prefijo = ""
    if t_from and t_to:
        dt_f = datetime.fromtimestamp(t_from, tz=timezone.utc)
        dt_t = datetime.fromtimestamp(t_to, tz=timezone.utc)
        if fcst_change == "FM":
            prefijo = f"FM{dt_f.strftime('%d%H%M')}"
        elif fcst_change in ("BECMG", "TEMPO"):
            prefijo = f"{fcst_change} {dt_f.strftime('%d%H')}/{dt_t.strftime('%d%H')}"
        elif fcst_change == "PROB":
            prob = f_block.get("probability", 30)
            prefijo = f"PROB{prob} TEMPO {dt_f.strftime('%d%H')}/{dt_t.strftime('%d%H')}"

    w_str = formatear_viento_omm(f_block.get("wdir"), f_block.get("wspd"), f_block.get("wgst"))
    v_str = formatear_vis_omm(f_block.get("visib"))
    wx_str = str(f_block.get("wxString") or "").strip().upper()
    c_str = formatear_nubes_omm(f_block.get("clouds"))

    partes = [p for p in [prefijo, w_str, v_str, wx_str, c_str] if p]
    return " ".join(partes)

def proponer_taf_amd(icao: str, m_data: dict, t_data: dict, ahora_utc: datetime):
    """Genera una propuesta de TAF AMD en formato OMM a partir de la hora actual UTC."""
    emision_str = ahora_utc.strftime("%d%H%M") + "Z"
    inicio_val = ahora_utc.strftime("%d%H")

    valid_to_epoch = t_data.get("validTimeTo")
    if valid_to_epoch:
        dt_fin = datetime.fromtimestamp(valid_to_epoch, tz=timezone.utc)
        fin_val = dt_fin.strftime("%d%H")
    else:
        fin_val = "XX00"

    w_amd = formatear_viento_omm(m_data.get("wdir"), m_data.get("wspd"), m_data.get("wgst"))
    v_amd = formatear_vis_omm(m_data.get("visib"))
    wx_amd = str(m_data.get("wxString") or "").strip().upper()
    c_amd = formatear_nubes_omm(m_data.get("clouds"))

    if v_amd == "9999" and not wx_amd and c_amd == "NSC":
        bloque_base = f"{w_amd} CAVOK"
    else:
        partes_base = [p for p in [w_amd, v_amd, wx_amd, c_amd] if p]
        bloque_base = " ".join(partes_base)

    lineas = [f"TAF AMD {icao} {emision_str} {inicio_val}/{fin_val} {bloque_base}"]

    ref_epoch = ahora_utc.timestamp()
    for f in (t_data.get("fcsts") or []):
        t_from = f.get("timeFrom", 0)
        fcst_change = str(f.get("fcstChange") or "").upper()
        if fcst_change in ("FM", "BECMG", "TEMPO", "PROB") and t_from > ref_epoch:
            lineas.append(f"  {formatear_grupo_taf_fcst(f)}")

    lineas[-1] = lineas[-1] + "="
    return "\n".join(lineas)

# ==========================================
# INTERFAZ STREAMLIT
# ==========================================
st.title("🛰️ Vigilancia FIR SAVC — Mapa de Cumplimiento TAF y SIGMET")

with st.sidebar:
    st.header("Clasificación de aeródromos")
    filtro_tipo = st.radio(
        "Mostrar en mapa y tabla:",
        ["Todos", "Internacionales", "Nacionales"],
        index=0,
    )

    st.divider()
    st.header("Desviaciones a avisar")
    filtros = {
        "viento": st.checkbox("Viento / Ráfagas (≥ 10 kt)", value=True),
        "direccion": st.checkbox("Dirección de viento (≥ 60°)", value=True),
        "visibilidad": st.checkbox("Visibilidad (umbrales)", value=True),
        "techo": st.checkbox("Techo BKN/OVC (umbrales)", value=True),
        "wx": st.checkbox("Tiempo presente (WX)", value=True),
    }

    st.divider()
    st.header("Capas del mapa")
    mostrar_fir = st.checkbox("Mostrar límite FIR SAVF", value=True)
    mostrar_sigmets = st.checkbox("Mostrar SIGMET vigentes", value=True)
    mostrar_etiquetas = st.checkbox("Mostrar etiquetas ICAO", value=True)

    st.divider()
    if st.button("🔄 Forzar actualización ahora"):
        st.cache_data.clear()

# Consultas a AviationWeather (caché de 15 min)
metars, tafs, ultima_act = obtener_datos_awc(list(ESTACIONES_SAVC.keys()))
sigmets, sigmets_arg = obtener_sigmets_savf()

st.caption(f"Última consulta a AviationWeather: **{ultima_act}** · Refresh automático de caché cada **15 min**.")

tab_mapa, tab_sigwx, tab_amd = st.tabs([
    "🗺️ Mapa y Vigilancia",
    "🌩️ Carta SIGWX",
    "✍️ Propuesta TAF AMD",
])

# ==========================================
# PESTAÑA 1: MAPA Y VIGILANCIA
# ==========================================
with tab_mapa:
    mapa = folium.Map(location=[-48.5, -67.5], zoom_start=5, tiles=None)

    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri",
        name="Satélite (Esri)",
        show=True,
    ).add_to(mapa)

    folium.TileLayer(
        tiles="OpenStreetMap",
        name="Mapa (OpenStreetMap)",
        show=False,
    ).add_to(mapa)

    folium.TileLayer(
        tiles="https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
        attr="CARTO",
        name="Oscuro (Carto)",
        show=False,
    ).add_to(mapa)

    if mostrar_fir:
        folium.Polygon(
            locations=FIR_SAVF_COORDS,
            color="#38bdf8",
            weight=2,
            dash_array="6, 6",
            fill=True,
            fill_color="#38bdf8",
            fill_opacity=0.06,
            tooltip="FIR Comodoro Rivadavia (SAVF)",
        ).add_to(mapa)

    if mostrar_sigmets and sigmets:
        for s in sigmets:
            coords = s.get("coords") or []
            if len(coords) < 3:
                continue
            poly = [[c["lat"], c["lon"]] for c in coords if "lat" in c and "lon" in c]
            if len(poly) < 3:
                continue
            hazard = str(s.get("hazard") or "OTRO").upper()
            color_s = COLOR_SIGMET.get(hazard, "#ff4757")
            raw_s = s.get("rawSigmet", "Sin texto")

            folium.Polygon(
                locations=poly,
                color=color_s,
                weight=2,
                fill=True,
                fill_color=color_s,
                fill_opacity=0.32,
                tooltip=f"SIGMET {hazard}",
                popup=folium.Popup(
                    f"<div style='width:300px;font-size:11px;'><b>SIGMET {hazard}</b><br><code>{raw_s}</code></div>",
                    max_width=320,
                ),
            ).add_to(mapa)

    folium.LayerControl().add_to(mapa)

    resumen = []
    desvios_int = []
    desvios_nac = []
    ok_count = 0
    fail_count = 0

    for icao, info in ESTACIONES_SAVC.items():
        m_data = metars.get(icao)
        t_data = tafs.get(icao)
        m_raw = m_data.get("rawOb", "Sin METAR") if m_data else "Sin METAR"
        t_raw = t_data.get("rawTAF", "Sin TAF") if t_data else "Sin TAF"

        cumple, motivos = evaluar_cumplimiento_taf(m_data, t_data, filtros)

        if cumple is False:
            registro_desvio = {
                "icao": icao,
                "nombre": info["nombre"],
                "motivos": motivos,
                "metar": m_raw,
                "taf": t_raw,
            }
            if info["tipo"] == "Internacional":
                desvios_int.append(registro_desvio)
            else:
                desvios_nac.append(registro_desvio)

        if filtro_tipo == "Internacionales" and info["tipo"] != "Internacional":
            continue
        if filtro_tipo == "Nacionales" and info["tipo"] != "Nacional":
            continue

        if cumple is True:
            color, estado_txt, estado_ico, orden = "#2ecc71", "CUMPLE TAF", "🟢 OK", 2
            ok_count += 1
        elif cumple is False:
            color, estado_txt, estado_ico, orden = "#e74c3c", "DESVIACIÓN", "🔴 DESVIACIÓN", 0
            fail_count += 1
        else:
            color, estado_txt, estado_ico, orden = "#95a5a6", "SIN DATOS", "⚪ SIN DATOS", 1

        motivos_html = "<br>".join([f"• {m}" for m in motivos]) if motivos else "Sin desviaciones detectadas."
        badge_tipo = "INT" if info["tipo"] == "Internacional" else "NAC"

        popup_html = f"""
        <div style="font-family: sans-serif; width: 340px; font-size: 12px;">
            <h4 style="margin: 0 0 4px 0; color: {color};">{icao} [{badge_tipo}] — {info['nombre']} ({estado_txt})</h4>
            <hr style="margin: 4px 0;">
            <b>Auditoría:</b><br>{motivos_html}<br><br>
            <b>METAR:</b><br><code>{m_raw}</code><br><br>
            <b>TAF:</b><br><code>{t_raw}</code>
        </div>
        """

        folium.CircleMarker(
            location=[info["lat"], info["lon"]],
            radius=12 if info["tipo"] == "Internacional" else 10,
            color=color,
            fill=True,
            fill_color=color,
            fill_opacity=0.88,
            weight=2,
            tooltip=f"{icao} [{badge_tipo}] — {estado_txt}",
            popup=folium.Popup(popup_html, max_width=380),
        ).add_to(mapa)

        if mostrar_etiquetas:
            folium.Marker(
                location=[info["lat"], info["lon"]],
                icon=folium.DivIcon(
                    icon_size=(80, 20),
                    icon_anchor=(-14, 10),
                    html=f'<div style="font-size:11px;font-weight:bold;color:#111;background:rgba(255,255,255,0.85);padding:1px 4px;border-radius:3px;">{icao}</div>',
                ),
            ).add_to(mapa)

        resumen.append({
            "_orden": orden,
            "ICAO": icao,
            "Tipo": badge_tipo,
            "Estación": info["nombre"],
            "Estado": estado_ico,
            "Detalle": " | ".join(motivos) if motivos else "Dentro de parámetros",
        })

    resumen.sort(key=lambda x: (x["_orden"], x["Tipo"], x["ICAO"]))
    for r in resumen:
        r.pop("_orden", None)

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("🟢 Cumplen TAF", ok_count)
    c2.metric("🔴 Con desviación", fail_count)
    c3.metric("INT con desvío", len(desvios_int))
    c4.metric("NAC con desvío", len(desvios_nac))
    c5.metric("⚠️ SIGMET SAVF", len(sigmets))

    col_mapa, col_lista = st.columns([2, 1])

    with col_mapa:
        st_folium(mapa, use_container_width=True, height=620, returned_objects=[])

    with col_lista:
        st.subheader("Estado por estación")
        st.dataframe(resumen, use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("📋 Boletín de Desvíos (Internacionales / Nacionales / SIGMET)")

    texto_boletin = generar_boletin(desvios_int, desvios_nac, sigmets, ultima_act, filtros)
    st.text_area("Vista previa del boletín (listo para copiar):", texto_boletin, height=300)

    st.download_button(
        label="⬇️ Descargar Boletín (.txt)",
        data=texto_boletin,
        file_name=f"boletin_desvios_SAVC_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M')}Z.txt",
        mime="text/plain",
    )

    with st.expander("🔍 Ver SIGMET recibidos (debug)"):
        st.write(f"Filtrados para SAVF/SAVC: **{len(sigmets)}** | Total Argentina (`SA*`): **{len(sigmets_arg)}**")
        for s in sigmets_arg:
            st.json({
                "icaoId": s.get("icaoId"),
                "firId": s.get("firId"),
                "firName": s.get("firName"),
                "hazard": s.get("hazard"),
                "coords_count": len(s.get("coords") or []),
                "rawSigmet": s.get("rawSigmet"),
            })

# ==========================================
# PESTAÑA 2: CARTA SIGWX (AUTOMÁTICA)
# ==========================================
with tab_sigwx:
    st.subheader("🌩️ Cartas de Tiempo Significativo (SIGWX)")

    opcion_sigwx = st.selectbox(
        "Seleccioná la carta a visualizar:",
        list(SIGWX_URLS.keys()),
        index=0,
    )

    img_bytes, url_ok = descargar_imagen_sigwx(SIGWX_URLS[opcion_sigwx])

    if img_bytes:
        st.image(img_bytes, caption=f"{opcion_sigwx} — Fuente: {url_ok}", use_container_width=True)
    else:
        st.warning(
            "No se pudo descargar automáticamente la imagen SIGWX en este momento "
            "(el servidor puede haber cambiado el nombre del archivo o estar en actualización)."
        )
        c_a, c_b = st.columns(2)
        with c_a:
            st.link_button(
                "🔗 Abrir AviationWeather — SIGWX",
                "https://aviationweather.gov/gfa/#sigwx",
                use_container_width=True,
            )
        with c_b:
            st.link_button(
                "🔗 Abrir SMN — Meteorología Aeronáutica",
                "https://www.smn.gob.ar/aeronautica",
                use_container_width=True,
            )

    with st.expander("Usar otra URL directa de imagen (opcional)"):
        url_manual = st.text_input("URL directa (PNG / JPG / GIF):", placeholder="https://.../sigwx.png")
        if url_manual.strip():
            try:
                st.image(url_manual.strip(), caption="Carta SIGWX personalizada", use_container_width=True)
            except Exception as e:
                st.error(f"No se pudo cargar la imagen: {e}")

# ==========================================
# PESTAÑA 3: PROPUESTA TAF AMD (FORMATO OMM)
# ==========================================
with tab_amd:
    st.subheader("✍️ Propuesta de TAF AMD (Formato OMM / OACI)")
    st.markdown(
        "Genera un borrador de **enmienda (`TAF AMD`)** tomando el **METAR actual** como condición inicial "
        "desde la hora UTC de consulta hasta el fin de validez del TAF vigente, conservando los grupos futuros "
        "(`FM`, `BECMG`, `TEMPO`, `PROB`)."
    )

    ahora_utc = datetime.now(timezone.utc)
    lista_icaos = list(ESTACIONES_SAVC.keys())
    con_desvio = [d["icao"] for d in (desvios_int + desvios_nac)]
    idx_default = lista_icaos.index(con_desvio[0]) if con_desvio else 0

    icao_sel = st.selectbox(
        "Seleccioná el aeródromo:",
        lista_icaos,
        index=idx_default,
        format_func=lambda x: f"{x} — {ESTACIONES_SAVC[x]['nombre']}" + (" 🔴 (DESVIACIÓN)" if x in con_desvio else " 🟢"),
    )

    m_sel = metars.get(icao_sel)
    t_sel = tafs.get(icao_sel)

    if not m_sel or not t_sel:
        st.warning(f"No hay METAR y TAF completos vigentes para **{icao_sel}** en este momento.")
    else:
        cumple_sel, motivos_sel = evaluar_cumplimiento_taf(m_sel, t_sel, filtros)
        if cumple_sel is False:
            st.error(f"**Desvíos detectados en {icao_sel}:** " + " | ".join(motivos_sel))
        elif cumple_sel is True:
            st.success(f"**{icao_sel}** actualmente cumple el TAF vigente (podés generar una propuesta igual si querés ajustar algo).")

        c_orig1, c_orig2 = st.columns(2)
        with c_orig1:
            st.markdown("**METAR vigente:**")
            st.code(m_sel.get("rawOb", "Sin METAR"), language="text")
        with c_orig2:
            st.markdown("**TAF vigente:**")
            st.code(t_sel.get("rawTAF", "Sin TAF"), language="text")

        st.divider()
        propuesta_txt = proponer_taf_amd(icao_sel, m_sel, t_sel, ahora_utc)
        amd_editado = st.text_area(
            "Propuesta TAF AMD (editable antes de emitir/copiar):",
            value=propuesta_txt,
            height=180,
        )

        st.download_button(
            label=f"⬇️ Descargar TAF AMD {icao_sel} (.txt)",
            data=amd_editado,
            file_name=f"TAF_AMD_{icao_sel}_{ahora_utc.strftime('%d%H%M')}Z.txt",
            mime="text/plain",
        )
