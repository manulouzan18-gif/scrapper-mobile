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

# --- CONFIGURACIÓN PARA DESPLIEGUE EN LA NUBE (Streamlit Cloud) ---
# Intentamos instalar los binarios del navegador si no están presentes
try:
    if not os.path.exists("/home/appuser/.cache/ms-playwright"):
        os.system("playwright install chromium")
        os.system("playwright install-deps chromium")
except Exception as e:
    pass

# Parche para Windows (necesario si pruebas el código en tu PC local con Python 3.14+)
if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

# --- CARGA DEL CATÁLOGO DESDE EL JSON ---
@st.cache_data
def cargar_catalogo():
    try:
        # Cargamos el archivo que subiste a GitHub
        with open('marcas_modelos_full.json', 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None

# --- MOTOR DE SCRAPPING ---
async def ejecutar_scrapper(marca, modelo, año, variante):
    async with async_playwright() as p:
        # En la nube (Streamlit Cloud) usamos headless=True para que funcione correctamente
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={'width': 1280, 'height': 800})
        page = await context.new_page()
        lista_vehiculos = []
        
        try:
            await page.goto("https://www.mobile.de/es/", wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(5)
            
            # Gestión de Cookies
            try:
                await page.click("button:has-text('Aceptar')", timeout=5000)
            except:
                pass

            # 1. Selección de Marca y Modelo
            await page.wait_for_selector('select', timeout=20000)
            selects = await page.query_selector_all('select')
            
            if len(selects) >= 2:
                await selects[0].select_option(label=marca)
                await asyncio.sleep(3)
                # Re-capturamos tras la carga dinámica de modelos
                selects = await page.query_selector_all('select')
                await selects[1].select_option(label=modelo)
                await selects[3].select_option(label=str(año))
                await selects[6].select_option(label="Alemania")

            # 2. Variante y Filtros
            await page.get_by_role("button", name="Más filtros").click()
            await asyncio.sleep(3)
            await page.get_by_text("Datos básicos").click()
            for _ in range(3): await page.keyboard.press("Tab")
            await page.keyboard.type(variante, delay=100)
            await page.keyboard.press("Enter")
            await asyncio.sleep(2)
            
            # 3. Acceso a resultados
            btn_ofertas = page.get_by_text("Ofertas", exact=False).last
            await btn_ofertas.evaluate("n => n.click()")
            await page.wait_for_load_state("networkidle")
            url_base = page.url

            # 4. Bucle de 10 páginas
            for i in range(1, 11):
                if i > 1:
                    await page.goto(f"{url_base}&pageNumber={i}", wait_until="domcontentloaded")
                    await asyncio.sleep(4)
                
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await asyncio.sleep(2)
                anuncios = await page.query_selector_all('article')
                
                for anuncio in anuncios:
                    try:
                        txt = await anuncio.inner_text()
                        if "€" in txt:
                            # Link Completo
                            link_el = await anuncio.query_selector('a')
                            rel_link = await link_el.get_attribute('href') if link_el else ""
                            full_link = f"https://www.mobile.de{rel_link}" if rel_link.startswith("/") else rel_link
                            
                            # Datos con Regex
                            m_año = re.search(r'/(\d{4})', txt)
                            m_km = re.search(r'([\d\.]+)\s*km', txt)
                            p_raw = re.sub(r'[^\d]', '', next((l for l in txt.split('\n') if "€" in l), "0"))
                            
                            if m_año and m_km:
                                lista_vehiculos.append({
                                    "Fabricante": marca,
                                    "Modelo": modelo,
                                    "Variante": variante,
                                    "Año": int(m_año.group(1)),
                                    "KM": int(m_km.group(1).replace('.','')),
                                    "Precio": int(p_raw),
                                    "Enlace": full_link
                                })
                    except: continue
            
            return pd.DataFrame(lista_vehiculos).drop_duplicates()
        finally:
            await browser.close()

# --- INTERFAZ STREAMLIT ---
st.set_page_config(page_title="Mobile.de Analyzer Pro", layout="wide")
st.title("🚗 Analizador de Mercado Profesional")

catalogo = cargar_catalogo()

if catalogo:
    with st.sidebar:
        st.header("Selección de Vehículo")
        # Listado de Marcas
        fabricantes = sorted(list(catalogo.keys()))
        marca_sel = st.selectbox("Fabricante", fabricantes, index=fabricantes.index("Volkswagen") if "Volkswagen" in fabricantes else 0)
        
        # Listado de Modelos Dinámico
        modelos_disponibles = sorted(catalogo.get(marca_sel, []))
        modelo_sel = st.selectbox("Modelo", modelos_disponibles)
        
        variante_in = st.text_input("Variante (ej: GTI)", value="GTI")
        año_in = st.number_input("Desde el año", min_value=2000, value=2020)

    if st.button("🚀 Iniciar Análisis Completo"):
        with st.spinner(f"Analizando mercado para {marca_sel} {modelo_sel}..."):
            # Ejecución asíncrona
            df = asyncio.run(ejecutar_scrapper(marca_sel, modelo_sel, año_in, variante_in))
            
            if not df.empty:
                st.success(f"¡Hecho! Se han analizado {len(df)} anuncios.")
                
                # Tramos de KM
                bins = [0, 20000, 30000, 40000, 50000, 60000, 70000, 80000, 90000, 100000]
                labels = ["0-20k", "20-30k", "30-40k", "40-50k", "50-60k", "60-70k", "70-80k", "80-90k", "90-100k"]
                df['Tramo'] = pd.cut(df['KM'], bins=bins, labels=labels)
                
                # Tabla Resumen
                resumen = df.dropna(subset=['Tramo']).pivot_table(
                    values='Precio', index='Año', columns='Tramo', aggfunc='mean'
                ).round(0)
                
                st.subheader("📊 Tabla de Precios Medios (€)")
                st.dataframe(resumen)
                
                # CREACIÓN DE EXCEL CON 2 PESTAÑAS Y HIPERVÍNCULOS
                output = io.BytesIO()
                with pd.ExcelWriter(output, engine='openpyxl') as writer:
                    df.drop(columns=['Tramo']).to_excel(writer, sheet_name='Listado Vehículos', index=False)
                    resumen.to_excel(writer, sheet_name='Precios Medios')
                    
                    # Formatear enlaces clicables
                    wb = writer.book
                    ws = wb['Listado Vehículos']
                    for row in range(2, len(df) + 2):
                        cell = ws.cell(row=row, column=7) # Columna del enlace
                        if cell.value and str(cell.value).startswith("http"):
                            cell.hyperlink = cell.value
                            cell.font = Font(color="0000FF", underline="single")
                
                st.download_button(
                    label="📥 Descargar Análisis Completo (Excel)",
                    data=output.getvalue(),
                    file_name=f"Analisis_{modelo_sel}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                )
            else:
                st.error("No se encontraron resultados suficientes.")
else:
    st.warning("⚠️ No se ha detectado el catálogo 'marcas_modelos_full.json'. Revisa tu repositorio de GitHub.")
