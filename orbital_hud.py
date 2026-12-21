import os
import webbrowser
import requests
import plotly.graph_objects as go
def fetch_iss_telemetry():
    """Fetches real-time ISS orbital coordinates."""
    url = "http://api.open-notify.org/iss-now.json"
    try:
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        payload = response.json()
        position = payload.get("iss_position", {})
        lat = float(position.get("latitude"))
        lon = float(position.get("longitude"))
        return lat, lon
    except Exception as exc:
        print(f"[HUD ALERT] ISS Telemetry Uplink Offline: {exc}")
        return None, None
def fetch_seismic_telemetry():
    """Fetches global M4.5+ seismic anomaly data from USGS feed."""
    url = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"
    try:
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        geojson = response.json()

        lats, lons, sizes, hover_texts = [], [], [], []
        for feature in geojson.get("features", []):
            coords = feature.get("geometry", {}).get("coordinates", [])
            props = feature.get("properties", {})
            if len(coords) >= 2:
                lon, lat = coords[0], coords[1]
                mag = props.get("mag")
                mag_val = mag if mag is not None else 4.5
                place = props.get("place", "UNKNOWN COORDINATES")

                lats.append(lat)
                lons.append(lon)
                # Dynamic marker sizing scaled by magnitude intensity
                sizes.append(max(6, (mag_val - 3.5) * 6))
                hover_texts.append(f"[ANOMALY DETECTED] MAGNITUDE: {mag_val} - {place}")

        return lats, lons, sizes, hover_texts
    except Exception as exc:
        print(f"[HUD ALERT] Seismic Sensor Grid Offline: {exc}")
        return [], [], [], []
def generate_orbital_grid(auto_open: bool = True, output_path: str = None) -> tuple[str, str]:
    """
    Generates the 3D Holographic Globe HUD using Plotly Scattergeo with orthographic projection.
    Returns (output_filepath, status_summary).
    """
    fig = go.Figure()
    # 1. Base Scattergeo Anchor
    fig.add_trace(go.Scattergeo(
        lon=[],
        lat=[],
        mode="markers",
        hoverinfo="none",
        showlegend=False
    ))
    # 2. Global Threat / Seismic Radar Layer
    eq_lats, eq_lons, eq_sizes, eq_texts = fetch_seismic_telemetry()
    if eq_lats:
        fig.add_trace(go.Scattergeo(
            lat=eq_lats,
            lon=eq_lons,
            mode="markers",
            marker=dict(
                size=eq_sizes,
                color="#ff003c",
                symbol="circle",
                opacity=0.88,
                line=dict(width=1.5, color="#ff4d6d")
            ),
            hoverinfo="text",
            hovertext=eq_texts,
            name="SEISMIC THREAT RADAR"
        ))
    # 3. ISS Satellite Orbital Beacon Layer
    iss_lat, iss_lon = fetch_iss_telemetry()
    if iss_lat is not None and iss_lon is not None:
        # Outer Halo Ring
        fig.add_trace(go.Scattergeo(
            lat=[iss_lat],
            lon=[iss_lon],
            mode="markers",
            marker=dict(
                size=26,
                color="rgba(0, 255, 255, 0.25)",
                symbol="circle",
                line=dict(width=1.5, color="#00ffff")
            ),
            hoverinfo="none",
            showlegend=False
        ))
        # Core Primary Star Node
        fig.add_trace(go.Scattergeo(
            lat=[iss_lat],
            lon=[iss_lon],
            mode="markers",
            marker=dict(
                size=14,
                color="#00ffff",
                symbol="star",
                line=dict(width=2, color="#ffffff")
            ),
            hoverinfo="text",
            hovertext="[SATELLITE UPLINK] ISS CURRENT POSITION",
            name="ISS SATELLITE UPLINK"
        ))
    # Stark HUD & Orthographic Hologram Layout
    fig.update_geos(
        projection_type="orthographic",
        showocean=False,
        oceancolor="#000000",
        showland=True,
        landcolor="#0a192f",
        showcoastlines=True,
        coastlinecolor="#00ffff",
        coastlinewidth=1,
        showcountries=True,
        countrycolor="#00ffff",
        countrywidth=0.7,
        showlakes=True,
        lakecolor="#000000",
        showrivers=False,
        showsubunits=False,
        showframe=False,
        lataxis_showgrid=False,
        lonaxis_showgrid=False,
        bgcolor="#000000"
    )
    fig.update_layout(
        paper_bgcolor="#000000",
        plot_bgcolor="#000000",
        margin=dict(l=0, r=0, t=40, b=0),
        title=dict(
            text="ORBIT ORBITAL GRID :: LIVE GLOBAL TELEMETRY ACTIVE",
            font=dict(family="Courier New, monospace", size=16, color="#00ffff"),
            x=0.02,
            y=0.96,
            xanchor="left",
            yanchor="top"
        ),
        legend=dict(
            x=0.02,
            y=0.05,
            xanchor="left",
            yanchor="bottom",
            font=dict(family="Courier New, monospace", size=11, color="#00ffff"),
            bgcolor="rgba(10, 25, 47, 0.75)",
            bordercolor="#00ffff",
            borderwidth=1
        ),
        hoverlabel=dict(
            bgcolor="#050e1a",
            bordercolor="#00ffff",
            font=dict(family="Courier New, monospace", size=12, color="#00ffff")
        )
    )
    if not output_path:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        output_path = os.path.join(base_dir, "orbital_hud.html")
    # Render HTML file
    fig.write_html(
        output_path,
        config={"responsive": True, "scrollZoom": True, "displayModeBar": True},
        include_plotlyjs="cdn"
    )
    # Also synchronize copy to frontend/ if it exists for FUI server
    frontend_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend")
    if os.path.isdir(frontend_dir):
        frontend_hud = os.path.join(frontend_dir, "orbital_hud.html")
        try:
            with open(output_path, "r", encoding="utf-8") as src, open(frontend_hud, "w", encoding="utf-8") as dst:
                dst.write(src.read())
        except Exception:
            pass
    # Build status telemetry summary
    iss_status = f"ISS located at ({iss_lat:.2f}, {iss_lon:.2f})" if iss_lat is not None else "ISS uplink offline"
    seismic_status = f"{len(eq_lats)} seismic anomalies detected"
    summary = f"Project Orbital 3D Holographic Globe deployed. Telemetry: {iss_status} | Threat Radar: {seismic_status}."
    if auto_open:
        webbrowser.open(f"file://{os.path.abspath(output_path)}")
    return output_path, summary
def launch_orbital_hud() -> str:
    """
    CRITICAL TRIGGER: Deploys 'Project Orbital' holographic 3D Earth globe HUD with live ISS satellite tracking and
USGS seismic radar anomaly feeds.
    """
    try:
        _, summary = generate_orbital_grid(auto_open=True)
        # Notify FUI Bridge if running
        try:
            import fui_bridge
            fui_bridge.broadcast_log(f"■ [PROJECT ORBITAL] {summary}", "system")
        except Exception:
            pass
        return f"SUCCESS: {summary}"
    except Exception as exc:
        err = f"Failed to deploy Project Orbital HUD: {exc}"
        print(f"[ERROR] {err}")
        return err
if __name__ == "__main__":
    generate_orbital_grid(auto_open=True)
