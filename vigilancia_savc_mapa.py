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

# Polígono aproximado de la FIR Comodoro Rivadavia (SAVF)
# (Ajustar vértices con AIP Argentina ENR 2.1 si se requiere precisión cartográfica exacta)
FIR_SAVF_COORDS = [
    [-41.0, -71.9],  # NO - Frontera Chile / 41°S
    [-41.0, -63.0],  # N  - Costa Atlántica / Viedma aprox
    [-41.0, -50.0],  # NE - Proyección oceánica (encuadre regional)
    [-60.0, -50.0],  # SE - Sur Atlántico
    [-60.0, -67.2],  # S  - Cabo de Hornos / Mar de Drake
    [-55.0, -67.2],  # Tierra del Fuego / Canal Beagle
    [-52.3, -68.4],  # Estrecho de Magallanes
    [-50.5, -73.5],  # Frontera Chile (Santa Cruz)
    [-46.0, -71.9],  # Frontera Chile (Chubut/Santa Cruz)
    [-41.0, -71.9],  # Cierre
]

COLOR_SIGMET = {
    "TS": "#9b59b6",    # Tormenta (violeta)
    "TURB": "#e67e22",  # Turbulencia (naranja)
    "ICE": "#00bcd4",   # Engelamiento (cian)
    "MTW": "#f1c40f",   # Onda de montaña (amarillo)
    "VA": "#2c3e50",    # Ceniza volcánica (gris oscuro)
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
    try:
        r = requests.get(
            "https://aviationweather.gov/api/data/isigmet?format=json",
            headers=headers,
            timeout=15,
        )
        if r.status_code == 200 and r.text.strip():
            for s in r.json():
                icao_emisor = str(s.get("icaoId") or "").upper()
                raw = str(s.get("rawSigmet") or "").upper()
                if icao_emisor == "SAVF" or "SAVF" in raw or "COMODORO" in raw:
                    sigmets_savf.append(s)
    except Exception as e:
        st.warning(f"No se pudieron consultar SIGMETs: {e}")
    return sigmets_savf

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
sigmets = obtener_sigmets_savf()

st.caption(f"Última consulta a AviationWeather: **{ultima_act}** · Refresh automático de caché cada **15 min**.")

# Mapa con OpenStreetMap por defecto + capas alternativas
mapa = folium.Map(location=[-48.5, -67.5], zoom_start=5, tiles="OpenStreetMap")

folium.TileLayer(
    tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attr="Esri",
    name="Satélite (Esri)",
).add_to(mapa)

folium.TileLayer(
    tiles="https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
    attr="CARTO",
    name="Oscuro (Carto)",
).add_to(mapa)

# 1) Límite FIR SAVF
if mostrar_fir:
    folium.Polygon(
        locations=FIR_SAVF_COORDS,
        color="#3498db",
        weight=2,
        dash_array="6, 6",
        fill=True,
        fill_color="#3498db",
        fill_opacity=0.05,
        tooltip="FIR Comodoro Rivadavia (SAVF)",
    ).add_to(mapa)

# 2) SIGMET vigentes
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
            fill_opacity=0.28,
            tooltip=f"SIGMET {hazard}",
            popup=folium.Popup(
                f"<div style='width:300px;font-size:11px;'><b>SIGMET {hazard}</b><br><code>{raw_s}</code></div>",
                max_width=320,
            ),
        ).add_to(mapa)

folium.LayerControl().add_to(mapa)

# 3) Estaciones METAR/TAF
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

    # Guardar para el boletín siempre (independiente del filtro visual)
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

    # Aplicar filtro visual de clasificación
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
        fill_opacity=0.85,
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
                html=f'<div style="font-size:11px;font-weight:bold;color:#111;background:rgba(255,255,255,0.8);padding:1px 4px;border-radius:3px;">{icao}</div>',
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

# ==========================================
# BOLETÍN DE DESVÍOS
# ==========================================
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
