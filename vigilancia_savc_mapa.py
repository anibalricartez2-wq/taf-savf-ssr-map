import streamlit as st
import requests
import folium
from streamlit_folium import st_folium
from datetime import datetime, timezone
import re

st.set_page_config(page_title="Vigilancia FIR SAVC - Mapa", layout="wide")

# ==========================================
# AERÓDROMOS FIR SAVC
# ==========================================
ESTACIONES_SAVC = {
    "SAVC": {"nombre": "Comodoro Rivadavia", "lat": -45.7853, "lon": -67.4655},
    "SAVT": {"nombre": "Trelew", "lat": -43.2105, "lon": -65.2703},
    "SAVY": {"nombre": "Puerto Madryn", "lat": -42.7592, "lon": -65.1028},
    "SAVE": {"nombre": "Esquel", "lat": -42.9080, "lon": -71.1395},
    "SAVV": {"nombre": "Viedma", "lat": -40.8692, "lon": -63.0003},
    "SAWC": {"nombre": "El Calafate", "lat": -50.2803, "lon": -72.0531},
    "SAWG": {"nombre": "Río Gallegos", "lat": -51.6089, "lon": -69.3126},
    "SAWH": {"nombre": "Ushuaia", "lat": -54.8433, "lon": -68.2956},
    "SAWE": {"nombre": "Río Grande", "lat": -53.7777, "lon": -67.7494},
    "SAWP": {"nombre": "Perito Moreno", "lat": -46.5378, "lon": -70.9789},
    "SAWU": {"nombre": "Santa Cruz", "lat": -50.0165, "lon": -68.5792},
}

UMBRALES_VIS = [800, 1500, 3000, 5000]
UMBRALES_TECHO = [200, 500, 1000, 1500]
WX_SIG = ("TS", "GR", "GS", "FZ", "RA", "DZ", "SN", "SG", "PL", "FG", "SS", "DS", "FC", "VA", "BLSN", "DRSN")

# ==========================================
# CONSULTA API CHECKWX
# ==========================================
@st.cache_data(ttl=300)
def obtener_datos_checkwx(api_key: str, icaos: list):
    headers = {"X-API-Key": api_key}
    icaos_str = ",".join(icaos)
    metars, tafs = {}, {}

    try:
        r_m = requests.get(f"https://api.checkwx.com/metar/{icaos_str}/decoded", headers=headers, timeout=15)
        if r_m.status_code == 200:
            for item in r_m.json().get("data", []):
                metars[item["icao"]] = item

        r_t = requests.get(f"https://api.checkwx.com/taf/{icaos_str}/decoded", headers=headers, timeout=15)
        if r_t.status_code == 200:
            for item in r_t.json().get("data", []):
                tafs[item["icao"]] = item
    except Exception as e:
        st.error(f"Error consultando CheckWX: {e}")

    return metars, tafs

# ==========================================
# FUNCIONES AUXILIARES DE AUDITORÍA
# ==========================================
def parse_iso_utc(ts_str: str):
    if not ts_str:
        return None
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    except Exception:
        return None

def obtener_techo_ft(clouds: list):
    """Retorna el techo más bajo (BKN, OVC, VV) en pies, o 9999 si no hay techo."""
    if not clouds:
        return 9999
    techos = []
    for c in clouds:
        code = c.get("code", "")
        if code in ("BKN", "OVC", "VV"):
            alt = c.get("feet", c.get("base_feet_agl", 9999))
            if alt is not None:
                techos.append(alt)
    return min(techos) if techos else 9999

def obtener_vis_metros(vis_obj: dict):
    if not vis_obj:
        return 9999
    if "meters_float" in vis_obj and vis_obj["meters_float"] is not None:
        return float(vis_obj["meters_float"])
    if "meters" in vis_obj:
        raw = str(vis_obj["meters"]).replace(",", "").replace("+", "").strip()
        try:
            return float(raw)
        except Exception:
            pass
    return 9999

def extraer_wx_sig(conditions: list):
    """Extrae códigos de tiempo significativo relevantes."""
    encontrados = set()
    if not conditions:
        return encontrados
    for cond in conditions:
        code = cond.get("code", "").upper()
        for sig in WX_SIG:
            if sig in code:
                encontrados.add(sig)
    return encontrados

def cruza_umbral(v1: float, v2: float, umbrales: list):
    """Devuelve True si v1 y v2 están de distintos lados de algún umbral."""
    for u in umbrales:
        if (v1 < u <= v2) or (v2 < u <= v1):
            return u
    return None

def diff_angular(d1, d2):
    d = abs(d1 - d2) % 360
    return 360 - d if d > 180 else d

def periodos_taf_activos(taf_data: dict, ref_time: datetime):
    """Separa el periodo base vigente y los TEMPO/PROB vigentes en ref_time."""
    forecasts = taf_data.get("forecast", [])
    if not forecasts:
        return None, []

    base = forecasts[0]
    temporales = []

    for f in forecasts:
        ts = f.get("timestamp", {})
        dt_from = parse_iso_utc(ts.get("from"))
        dt_to = parse_iso_utc(ts.get("to"))
        if not dt_from or not dt_to:
            continue

        change = (f.get("change") or {}).get("indicator", {})
        code = (change.get("code") or "").upper() if isinstance(change, dict) else ""

        if dt_from <= ref_time <= dt_to:
            if code in ("TEMPO", "PROB30", "PROB40"):
                temporales.append(f)
            else:
                base = f
        elif dt_from <= ref_time and code in ("FM", "BECMG"):
            base = f

    return base, temporales

def comparar_bloque(m_data: dict, f_block: dict):
    """Compara un METAR contra un bloque de TAF y devuelve lista de desvíos."""
    desvios = []

    # --- VIENTO ---
    mw = m_data.get("wind") or {}
    fw = f_block.get("wind") or {}
    m_spd = mw.get("speed_kts") or 0
    m_gst = mw.get("gust_kts") or 0
    m_dir = mw.get("degrees")

    f_spd = fw.get("speed_kts") or 0
    f_gst = fw.get("gust_kts") or 0
    f_dir = fw.get("degrees")

    if abs(m_spd - f_spd) >= 10:
        desvios.append(f"Viento: METAR {m_spd} kt vs TAF {f_spd} kt")
    if abs(m_gst - f_gst) >= 10 and (m_gst > 0 or f_gst > 0):
        desvios.append(f"Ráfaga: METAR {m_gst} kt vs TAF {f_gst} kt")
    if m_dir is not None and f_dir is not None and (m_spd >= 10 or f_spd >= 10):
        da = diff_angular(m_dir, f_dir)
        if da >= 60:
            desvios.append(f"Dirección: {m_dir}° vs {f_dir}° (Δ{da}°)")

    # --- VISIBILIDAD ---
    m_vis = obtener_vis_metros(m_data.get("visibility"))
    f_vis = obtener_vis_metros(f_block.get("visibility"))
    u_vis = cruza_umbral(m_vis, f_vis, UMBRALES_VIS)
    if u_vis is not None:
        desvios.append(f"Visibilidad: {int(m_vis)} m vs TAF {int(f_vis)} m (umbral {u_vis} m)")

    # --- TECHO ---
    m_cig = obtener_techo_ft(m_data.get("clouds"))
    f_cig = obtener_techo_ft(f_block.get("clouds"))
    u_cig = cruza_umbral(m_cig, f_cig, UMBRALES_TECHO)
    if u_cig is not None:
        m_txt = f"{int(m_cig)} ft" if m_cig < 9999 else "SIN TECHO"
        f_txt = f"{int(f_cig)} ft" if f_cig < 9999 else "SIN TECHO"
        desvios.append(f"Techo: {m_txt} vs TAF {f_txt} (umbral {u_cig} ft)")

    # --- TIEMPO PRESENTE ---
    m_wx = extraer_wx_sig(m_data.get("conditions"))
    f_wx = extraer_wx_sig(f_block.get("conditions"))
    if m_wx != f_wx:
        faltan = m_wx - f_wx
        sobran = f_wx - m_wx
        if faltan:
            desvios.append(f"WX no previsto: {', '.join(sorted(faltan))}")
        if sobran:
            desvios.append(f"WX cesó/no ocurre: {', '.join(sorted(sobran))}")

    return desvios

def evaluar_cumplimiento_taf(m_data: dict, t_data: dict):
    """
    Devuelve: (cumple: bool | None, motivos: list[str])
    None = sin datos suficientes para auditar.
    """
    if not m_data or not t_data:
        return None, ["Falta METAR o TAF vigente"]

    ref_time = parse_iso_utc(m_data.get("observed")) or datetime.now(timezone.utc)
    base, temporales = periodos_taf_activos(t_data, ref_time)
    if not base:
        return None, ["TAF sin periodos decodificables"]

    desvios_base = comparar_bloque(m_data, base)
    if not desvios_base:
        return True, []

    # Si hay algún TEMPO/PROB vigente que sí justifique el METAR actual, se considera cumplido
    for temp in temporales:
        if len(comparar_bloque(m_data, temp)) == 0:
            return True, ["Cubierto por grupo TEMPO/PROB vigente"]

    return False, desvios_base

# ==========================================
# INTERFAZ STREAMLIT
# ==========================================
st.title("🛰️ Vigilancia FIR SAVC — Mapa de Cumplimiento TAF")

with st.sidebar:
    st.header("Configuración")
    api_key = st.text_input(
        "CheckWX API Key",
        type="password",
        value=st.secrets.get("CHECKWX_API_KEY", "") if hasattr(st, "secrets") else ""
    )
    mostrar_etiquetas = st.checkbox("Mostrar etiquetas ICAO en el mapa", value=True)
    if st.button("🔄 Actualizar datos"):
        st.cache_data.clear()

if not api_key:
    st.info("Ingresá tu API Key de CheckWX en la barra lateral para cargar el mapa.")
    st.stop()

metars, tafs = obtener_datos_checkwx(api_key, list(ESTACIONES_SAVC.keys()))

mapa = folium.Map(location=[-47.5, -68.0], zoom_start=5, tiles="CartoDB dark_matter")

resumen = []
ok_count = 0
fail_count = 0

for icao, info in ESTACIONES_SAVC.items():
    m_data = metars.get(icao)
    t_data = tafs.get(icao)
    m_raw = m_data.get("raw_text", "Sin METAR") if m_data else "Sin METAR"
    t_raw = t_data.get("raw_text", "Sin TAF") if t_data else "Sin TAF"

    cumple, motivos = evaluar_cumplimiento_taf(m_data, t_data)

    if cumple is True:
        color = "#2ecc71"
        estado_txt = "CUMPLE TAF"
        estado_ico = "🟢 OK"
        orden = 2
        ok_count += 1
    elif cumple is False:
        color = "#e74c3c"
        estado_txt = "DESVIACIÓN"
        estado_ico = "🔴 DESVIACIÓN"
        orden = 0
        fail_count += 1
    else:
        color = "#95a5a6"
        estado_txt = "SIN DATOS"
        estado_ico = "⚪ SIN DATOS"
        orden = 1

    motivos_html = "<br>".join([f"• {m}" for m in motivos]) if motivos else "Sin desviaciones detectadas."

    popup_html = f"""
    <div style="font-family: sans-serif; width: 340px; font-size: 12px;">
        <h4 style="margin: 0 0 4px 0; color: {color};">{icao} — {info['nombre']} ({estado_txt})</h4>
        <hr style="margin: 4px 0;">
        <b>Auditoría:</b><br>{motivos_html}<br><br>
        <b>METAR:</b><br><code>{m_raw}</code><br><br>
        <b>TAF:</b><br><code>{t_raw}</code>
    </div>
    """

    folium.CircleMarker(
        location=[info["lat"], info["lon"]],
        radius=11,
        color=color,
        fill=True,
        fill_color=color,
        fill_opacity=0.85,
        weight=2,
        tooltip=f"{icao} — {estado_txt}",
        popup=folium.Popup(popup_html, max_width=380),
    ).add_to(mapa)

    if mostrar_etiquetas:
        folium.Marker(
            location=[info["lat"], info["lon"]],
            icon=folium.DivIcon(
                icon_size=(60, 20),
                icon_anchor=(-14, 10),
                html=f'<div style="font-size:11px;font-weight:bold;color:white;text-shadow:1px 1px 2px black;">{icao}</div>',
            ),
        ).add_to(mapa)

    resumen.append({
        "_orden": orden,
        "ICAO": icao,
        "Estación": info["nombre"],
        "Estado": estado_ico,
        "Detalle": " | ".join(motivos) if motivos else "Dentro de parámetros",
    })

resumen.sort(key=lambda x: (x["_orden"], x["ICAO"]))
for r in resumen:
    r.pop("_orden", None)

c1, c2, c3 = st.columns(3)
c1.metric("🟢 Cumplen TAF", ok_count)
c2.metric("🔴 Con desviación", fail_count)
c3.metric("Total monitoreadas", len(ESTACIONES_SAVC))

col_mapa, col_lista = st.columns([2, 1])

with col_mapa:
    st_folium(mapa, width="100%", height=620, returned_objects=[])

with col_lista:
    st.subheader("Estado por estación")
    st.dataframe(resumen, use_container_width=True, hide_index=True)
