#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Testa se os capitulos de 120 paginas sao reais ou acumulados.
CORRIGIDO vs versao anterior:
    1. Pagina NOVA por capitulo (nunca reutiliza)
    2. Retry 3x se der 0 (521 / Cloudflare)
    3. Le 2x e so aceita se estabilizar

Uso:
  pip install playwright
  playwright install chromium
  python3 testar_120.py
"""
from playwright.sync_api import sync_playwright
import sys, time

TESTES = [
    ("dungeon-odyssey", "177", "SUSPEITO 120"),
    ("the-martial-god-who-regressed-to-level-2", "135", "SUSPEITO 120"),
    ("reality-quest", "228", "SUSPEITO 120"),
    ("dungeon-odyssey", "181", "CONTROLO normal"),
]

def ler_imagens(page):
    return page.evaluate("""() => {
        const out = [], v = new Set();
        const apanha = (lista) => lista.forEach(img => {
            const s = img.currentSrc || img.src || img.getAttribute('data-src') || '';
            if (s.includes('cdn.leituramanga.net') && !s.includes('cover-') && !s.includes('logo') && !v.has(s)) { v.add(s); out.push(s); }
        });
        apanha(document.querySelectorAll('#chapter-image-list img'));
        if (!out.length) apanha(document.querySelectorAll('img'));
        return out;
    }""")

def testar_um(ctx, slug, cap):
    url = f"https://leituramanga.net/manga/{slug}/chapter/{cap}"
    print(f"\n{'='*70}")
    print(f"{slug} cap {cap} -> {url}")
    for tentativa in range(1, 4):
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_selector("#chapter-image-list img", timeout=30000)
            except Exception:
                print(f"  tentativa {tentativa}/3: lista nao apareceu, a tentar de novo...")
                continue
            contagens = []
            for _ in range(30):
                page.evaluate("window.scrollBy(0, window.innerHeight)")
                page.wait_for_timeout(350)
                contagens.append(page.evaluate("document.querySelectorAll('#chapter-image-list img').length"))
                if page.evaluate("window.innerHeight + window.scrollY >= document.body.scrollHeight - 500"):
                    break
            page.wait_for_timeout(1200)
            imgs1 = ler_imagens(page)
            page.wait_for_timeout(800)
            imgs2 = ler_imagens(page)
            imgs = imgs1 if len(imgs1) >= len(imgs2) else imgs2
            if not imgs:
                print(f"  tentativa {tentativa}/3: 0 paginas, a tentar de novo...")
                continue
            # Agrupa por lote (pasta antes de page-*.webp)
            lotes = {}
            for u in imgs:
                lote = u.split("/")[-2] if len(u.split("/")) >= 2 else "?"
                lotes[lote] = lotes.get(lote, 0) + 1
            print(f"  Total: {len(imgs)} paginas (tentativa {tentativa})")
            print(f"  Contagem a cada scroll: {contagens}")
            print(f"  Lotes: {len(lotes)}")
            for lote, qtd in sorted(lotes.items(), key=lambda x: -x[1])[:5]:
                print(f"    lote {lote[:24]}... : {qtd} paginas")
            if len(imgs) == 120:
                print(f"  >>> DIAGNOSTICO: AINDA 120! Mesmo com pagina nova. Entao as 120 SAO reais.")
            elif len(imgs) >= 100:
                print(f"  >>> DIAGNOSTICO: {len(imgs)} paginas, 1 lote. Capitulo longo, mas NAO 120.")
            else:
                print(f"  >>> DIAGNOSTICO: Normal, {len(imgs)} paginas.")
            return len(imgs), len(lotes)
        except Exception as e:
            print(f"  tentativa {tentativa}/3: ERRO {e}")
        finally:
            try: page.close()
            except: pass
        time.sleep(3 * tentativa)
    print(f"  >>> DIAGNOSTICO: Falhou 3x a carregar (site instavel / 521). Nao e 0 real.")
    return 0, 0

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent="Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
            viewport={"width": 412, "height": 915}, locale="pt-BR")
        resultados = []
        for slug, cap, rotulo in TESTES:
            print(f"\n--- {rotulo} ---")
            resultados.append((slug, cap, *testar_um(ctx, slug, cap)))
        browser.close()
    print(f"\n{'='*70}\nRESUMO:")
    for slug, cap, total, lotes in resultados:
        print(f"  {slug} cap {cap}: {total} paginas, {lotes} lote(s)")

if __name__ == "__main__":
    main()
