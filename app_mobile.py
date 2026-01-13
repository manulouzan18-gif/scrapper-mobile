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

# Comando para instalar el navegador en la nube automáticamente
if not os.path.exists("/home/appuser/.cache/ms-playwright"):
    os.system("playwright install chromium")

# Parche para Windows (solo si lo ejecutas en local, no afecta en la nube)
if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

@st.cache_data
def cargar_catalogo():
    try:
        with open('marcas_modelos_full.json', 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None

async def ejecutar_scrapper(marca, modelo, año, variante):
    async with async_playwright() as p:
        # En la nube siempre usamos headless=True para que no consuma recursos visuales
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
            base_url = page.url

            for i in range(1, 11):
                if i > 1:
                    await page.goto(f"{base_url}&pageNumber={i}")
                    await asyncio.sleep(3)
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await asyncio.sleep(2)
                cards = await page.query_selector_all('article')
                for c in cards:
                    try:
                        txt = await c.inner_text()
                        if "€" in txt:
                            link_el = await c.query_selector('a')
                            rel_link = await link_el.get_attribute('href') if link_el else ""
                            full_link = f"https://www.mobile.de{rel_link}" if rel_link.startswith("/") else rel_link
                            m_a = re.search(r'/(\d{4})', txt)
                            m_k = re.search(r'([\d\.]+)\s*km', txt)
                            p_raw = re.sub(r'[^\d]', '', next((l for l in txt.split('\n') if "€" in l), "0"))
                            if m_a and m_k:
                                lista.append({
                                    "Fabricante": marca, "Modelo": modelo, "Variante": variante,
                                    "Año": int(m_a.group(1)), "KM": int(m_k.group(1).replace('.','')),
                                    "Precio": int(p_raw), "Enlace": full_link
                                })
                    except: continue
            return pd.DataFrame(lista).drop_duplicates()
        finally:
            await browser.close()

# --- INTERFAZ STREAMLIT ---
st.title("🚗 Mobile.de Market Analyzer Pro")
catalogo = cargar_catalogo()

if catalogo:
    with st.sidebar:
        fabricantes = sorted(list(catalogo.keys()))
        marca_sel = st.selectbox("Fabricante", fabricantes, index=fabricantes.index("Volkswagen") if "Volkswagen" in fabricantes else 0)
        modelos_dis = sorted(catalogo.get(marca_sel, []))
        modelo_sel = st.selectbox("Modelo", modelos_dis)
        var_in = st.text_input("Variante", "GTI")
        a_in = st.number_input("Desde año", 2000, 2026, 2020)

    if st.button("🚀 Iniciar Análisis"):
        with st.spinner("Procesando datos en la nube..."):
            df = asyncio.run(ejecutar_scrapper(marca_sel, modelo_sel, a_in, var_in))
            if not df.empty:
                st.success(f"¡Hecho! {len(df)} anuncios analizados.")
                bins = [0, 20000, 30000, 40000, 50000, 60000, 70000, 80000, 90000, 100000]
                lbs = ["0-20k", "20-30k", "30-40k", "40-50k", "50-60k", "60-70k", "70-80k", "80-90k", "90-100k"]
                df['Tramo'] = pd.cut(df['KM'], bins=bins, labels=lbs)
                res = df.dropna(subset=['Tramo']).pivot_table(values='Precio', index='Año', columns='Tramo', aggfunc='mean').round(0)
                st.dataframe(res)
                
                output = io.BytesIO()
                with pd.ExcelWriter(output, engine='openpyxl') as writer:
                    df.drop(columns=['Tramo']).to_excel(writer, sheet_name='Listado', index=False)
                    res.to_excel(writer, sheet_name='Medias')
                    ws = writer.book['Listado']
                    for r in range(2, len(df) + 2):
                        cell = ws.cell(row=r, column=7) # Ajustar según columna Enlace
                        if cell.value and str(cell.value).startswith("http"):
                            cell.hyperlink = cell.value
                            cell.font = Font(color="0000FF", underline="single")
                st.download_button("📥 Descargar Excel", output.getvalue(), f"Analisis_{modelo_sel}.xlsx")

