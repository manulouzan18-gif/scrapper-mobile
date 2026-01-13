import streamlit as st
import asyncio
import sys
import os
from playwright.async_api import async_playwright
import pandas as pd
import re
import io
import json
from openpyxl.styles import Font

# --- CONFIGURACIÓN DE PÁGINA Y DISEÑO ---
st.set_page_config(
    page_title="Analizador Mobile.de Pro",
    page_icon="🚗",
    layout="wide", # Aprovecha todo el ancho de la pantalla
    initial_sidebar_state="expanded"
)

# Instalación automática en Streamlit Cloud
try:
    if not os.path.exists("/home/appuser/.cache/ms-playwright"):
        os.system("playwright install chromium")
        os.system("playwright install-deps chromium")
except:
    pass

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

@st.cache_data
def cargar_catalogo():
    try:
        with open('marcas_modelos_full.json', 'r', encoding='utf-8') as f:
            return json.load(f)
    except:
        return None

async def ejecutar_scrapper(marca, modelo, año, variante):
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={'width': 1280, 'height': 800})
        page = await context.new_page()
        lista = []
        try:
            await page.goto("https://www.mobile.de/es/", wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(4)
            try: await page.click("button:has-text('Aceptar')", timeout=5000)
            except: pass

            await page.wait_for_selector('select', timeout=15000)
            sels = await page.query_selector_all('select')
            if len(sels) >= 2:
                await sels[0].select_option(label=marca)
                await asyncio.sleep(2)
                sels = await page.query_selector_all('select')
                await sels[1].select_option(label=modelo)
                await sels[3].select_option(label=str(año))
                await sels[6].select_option(label="Alemania")

            await page.get_by_role("button", name="Más filtros").click()
            await asyncio.sleep(2)
            await page.get_by_text("Datos básicos").click()
            for _ in range(3): await page.keyboard.press("Tab")
            await page.keyboard.type(variante, delay=100)
            await page.keyboard.press("Enter")
            await asyncio.sleep(2)
            
            btn = page.get_by_text("Ofertas", exact=False).last
            await btn.evaluate("n => n.click()")
            await page.wait_for_load_state("networkidle")
            u_base = page.url

            for i in range(1, 11):
                if i > 1:
                    await page.goto(f"{u_base}&pageNumber={i}", wait_until="domcontentloaded")
                    await asyncio.sleep(3)
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await asyncio.sleep(2)
                cards = await page.query_selector_all('article')
                for c in cards:
                    try:
                        txt = await c.inner_text()
                        if "€" in txt:
                            link_el = await c.query_selector('a')
                            rel = await link_el.get_attribute('href') if link_el else ""
                            full = f"https://www.mobile.de{rel}" if rel.startswith("/") else rel
                            m_a = re.search(r'/(\d{4})', txt); m_k = re.search(r'([\d\.]+)\s*km', txt)
                            p_raw = re.sub(r'[^\d]', '', next((l for l in txt.split('\n') if "€" in l), "0"))
                            if m_a and m_k:
                                lista.append({
                                    "Fabricante": marca, "Modelo": modelo, "Variante": variante,
                                    "Año": int(m_a.group(1)), "KM": int(m_k.group(1).replace('.','')),
                                    "Precio": int(p_raw), "Enlace": full
                                })
                    except: continue
            return pd.DataFrame(lista).drop_duplicates()
        finally:
            await browser.close()

# --- INTERFAZ VISUAL ---
st.title("🚗 Mobile.de Market Analyzer Pro")
st.markdown("---") # Separador visual

cat = cargar_catalogo()

if cat:
    with st.sidebar:
        st.image("https://upload.wikimedia.org/wikipedia/commons/thumb/6/65/Mobile.de_logo.svg/1280px-Mobile.de_logo.svg.png", width=150) # Logo estético
        st.header("Configuración")
        fabricantes = sorted(list(cat.keys()))
        m_sel = st.selectbox("Fabricante", fabricantes, index=fabricantes.index("Volkswagen") if "Volkswagen" in fabricantes else 0)
        mods = sorted(cat.get(m_sel, []))
        mo_sel = st.selectbox("Modelo", mods)
        v_in = st.text_input("Variante (GTI, Performance...)", "GTI")
        a_in = st.number_input("Año desde", 2000, 2026, 2020)
        st.info("El análisis procesará 10 páginas de resultados para mayor precisión.")

    if st.button("🚀 Iniciar Gran Análisis"):
        with st.spinner("Conectando con Mobile.de..."):
            df = asyncio.run(ejecutar_scrapper(m_sel, mo_sel, a_in, v_in))
            
            if not df.empty:
                # --- MÉTRICAS SUPERIORES ---
                c1, c2, c3 = st.columns(3)
                c1.metric("Resultados Totales", f"{len(df)} coches")
                c2.metric("Precio Promedio", f"{int(df['Precio'].mean()):,} €".replace(',', '.'))
                c3.metric("Kilometraje Medio", f"{int(df['KM'].mean()):,} km".replace(',', '.'))
                
                st.markdown("---")

                # --- DISEÑO POR PESTAÑAS ---
                tab1, tab2 = st.tabs(["📊 Precios Medios", "📋 Listado Detallado"])
                
                with tab1:
                    st.subheader("Análisis por Año y Kilometraje")
                    bins = [0, 20000, 30000, 40000, 50000, 60000, 70000, 80000, 90000, 100000]
                    lbs = ["0-20k", "20-30k", "30-40k", "40-50k", "50-60k", "60-70k", "70-80k", "80-90k", "90-100k"]
                    df['Tramo'] = pd.cut(df['KM'], bins=bins, labels=lbs)
                    res = df.dropna(subset=['Tramo']).pivot_table(values='Precio', index='Año', columns='Tramo', aggfunc='mean').round(0)
                    st.dataframe(res, use_container_width=True) # Tabla responsive

                with tab2:
                    st.subheader("Todos los vehículos encontrados")
                    st.dataframe(df.drop(columns=['Tramo']), use_container_width=True)

                # --- EXCEL ---
                out = io.BytesIO()
                with pd.ExcelWriter(out, engine='openpyxl') as wr:
                    df.drop(columns=['Tramo']).to_excel(wr, sheet_name='Listado', index=False)
                    res.to_excel(wr, sheet_name='Medias')
                    ws = wr.book['Listado']
                    for r in range(2, len(df) + 2):
                        cell = ws.cell(row=r, column=7)
                        if cell.value and str(cell.value).startswith("http"):
                            cell.hyperlink = cell.value; cell.font = Font(color="0000FF", underline="single")
                
                st.sidebar.markdown("---")
                st.sidebar.download_button("📥 Descargar Reporte Excel", out.getvalue(), f"Analisis_{mo_sel}.xlsx")
            else:
                st.error("No se han encontrado resultados.")
else:
    st.warning("⚠️ Catálogo no encontrado.")
