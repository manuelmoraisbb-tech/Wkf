#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Base de dados para https://leituramanga.net
Recolhe catálogo, dados dos mangás, capítulos e imagens de cada capítulo.

Instalação:
    pip install requests beautifulsoup4

Exemplos:
    python gerar_db_mangas.py
    python gerar_db_mangas.py --detalhes
    python gerar_db_mangas.py --detalhes --imagens --limite-mangas 5 --limite-capitulos 10
    python gerar_db_mangas.py --detalhes --imagens --continuar --compacto
    python gerar_db_mangas.py --offline mangas.zip --paginas 2

O script respeita o intervalo entre pedidos. Use --continuar para retomar.
"""
import argparse
import email
import hashlib
import json
import re
import sys
import time
import zipfile
from email import policy
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qs

import requests
from bs4 import BeautifulSoup

BASE = "https://leituramanga.net"
CDN = "https://cdn.leituramanga.net"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Referer": BASE + "/",
}
CACHE_DIR = Path(".cache_leituramanga")


def limpar(s):
    return re.sub(r"\s+", " ", s or "").strip()


def absoluto(url, base=BASE):
    return urljoin(base, url) if url else None


def slug_manga(url):
    p = urlparse(url).path.strip("/")
    m = re.match(r"^manga/([^/]+)$", p)
    return m.group(1) if m else None


def num_capitulo(texto):
    texto = str(texto or "")
    m = re.search(r"(?:chapter|cap[ií]tulo|cap\.?)\s*[-:#.]?\s*(\d+(?:[.,]\d+)?)", texto, re.I)
    if not m:
        m = re.search(r"/chapter/(\d+(?:[.,]\d+)?)", texto, re.I)
    return m.group(1).replace(",", ".") if m else None


def imagem_url(img, base):
    for attr in ("src", "data-src", "data-lazy-src", "data-original"):
        v = img.get(attr)
        if v and not v.startswith("data:"):
            return absoluto(v, base)
    srcset = img.get("srcset") or img.get("data-srcset")
    if srcset:
        return absoluto(srcset.split(",")[-1].strip().split()[0], base)
    return None


class Fonte:
    def __init__(self, delay=1.0, offline=None, cache=True):
        self.delay, self.cache = delay, cache
        self.sess = requests.Session()
        self.sess.headers.update(HEADERS)
        self.offline = {}
        if offline:
            for caminho in offline:
                self.carregar_offline(Path(caminho))
            print(f"[offline] {len(self.offline)} páginas carregadas", file=sys.stderr)
        elif cache:
            CACHE_DIR.mkdir(exist_ok=True)

    @staticmethod
    def norm(url):
        return url.split("#")[0].rstrip("/")

    def carregar_offline(self, caminho):
        if caminho.suffix.lower() == ".zip":
            with zipfile.ZipFile(caminho) as z:
                blobs = [z.read(n) for n in z.namelist() if not n.endswith("/")]
        elif caminho.is_dir():
            blobs = [p.read_bytes() for p in caminho.iterdir() if p.is_file()]
        else:
            blobs = [caminho.read_bytes()]
        for blob in blobs:
            try:
                msg = email.message_from_bytes(blob, policy=policy.default)
                url = msg.get("Snapshot-Content-Location")
                if not url:
                    continue
                for part in msg.walk():
                    if part.get_content_type() == "text/html":
                        raw = part.get_payload(decode=True) or b""
                        self.offline[self.norm(url)] = raw.decode("utf-8", "replace")
                        break
            except Exception:
                continue

    def html(self, url):
        url = absoluto(url)
        key = self.norm(url)
        if self.offline:
            return (self.offline.get(key) or self.offline.get(key + "/")
                    or self.offline.get(key.split("?")[0])
                    or self.offline.get(key.split("?")[0] + "/"))
        cachefile = CACHE_DIR / (hashlib.md5(url.encode()).hexdigest() + ".html")
        if self.cache and cachefile.exists():
            return cachefile.read_text(encoding="utf-8")
        for tentativa in range(3):
            try:
                r = self.sess.get(url, timeout=35)
                if r.status_code == 404:
                    return None
                r.raise_for_status()
                r.encoding = r.apparent_encoding or "utf-8"
                if self.cache:
                    CACHE_DIR.mkdir(exist_ok=True)
                    cachefile.write_text(r.text, encoding="utf-8")
                time.sleep(self.delay)
                return r.text
            except requests.RequestException as e:
                print(f" ! {url}: {e} (tentativa {tentativa+1}/3)", file=sys.stderr)
                time.sleep(2 * (tentativa + 1))
        return None

    def soup(self, url):
        raw = self.html(url)
        return BeautifulSoup(raw, "html.parser") if raw else None


def extrair_cards(soup):
    """Extrai os cartões do catálogo; suporta a estrutura atual do Next.js."""
    resultado = {}
    if not soup:
        return resultado
    for a in soup.select('a[href*="/manga/"]'):
        url = absoluto(a.get("href"))
        slug = slug_manga(url or "")
        if not slug:
            continue
        # O cartão contém o título, a capa e frequentemente o capítulo recente.
        card = a
        # Cartões atuais usam um contêiner "rounded-lg ... border ...".
        # Subir até ao cartão mais próximo evita misturar capítulos de outros mangás.
        for parent in a.parents:
            if parent.name in ("body", "html"):
                break
            classes = " ".join(parent.get("class", []))
            if parent.name == "div" and "rounded-lg" in classes and parent.find("img"):
                card = parent
                break
        titulo = limpar(a.get("title") or a.get_text(" ", strip=True))
        if not titulo:
            h = card.select_one("h2,h3,h4")
            titulo = limpar(h.get_text(" ", strip=True)) if h else ""
        img = card.find("img")
        poster = imagem_url(img, BASE) if img else None
        if not titulo and img:
            titulo = limpar(img.get("alt"))
        if not titulo:
            titulo = slug.replace("-", " ").title()
        recentes = []
        for ca in card.select('a[href*="/chapter/"]'):
            cu = absoluto(ca.get("href"))
            recentes.append({"capitulo": num_capitulo(cu) or num_capitulo(ca.get_text()), "url": cu})
        generos = [limpar(x.get_text(" ", strip=True)) for x in card.select('a[href*="/genre/"]')]
        tipo = None
        for palavra in ("manga", "manhwa", "manhua", "novel"):
            if palavra in limpar(card.get_text(" ", strip=True)).lower():
                tipo = palavra
                break
        atual = resultado.get(slug)
        item = {"slug": slug, "titulo": titulo, "url": url, "tipo": tipo,
                "poster": poster, "recentes": recentes, "generos": [g for g in generos if g]}
        if not atual or (not atual.get("poster") and poster):
            resultado[slug] = item
    return resultado


def url_catalogo(pagina):
    return f"{BASE}/comics?page={pagina}"


def total_paginas(soup):
    nums = []
    if not soup:
        return 1
    for a in soup.select('a[href*="page="]'):
        try:
            nums.append(int(parse_qs(urlparse(a["href"]).query).get("page", ["1"])[0]))
        except (ValueError, TypeError):
            pass
    return max(nums) if nums else 1


def coletar_catalogo(fonte, max_paginas):
    primeira = fonte.soup(url_catalogo(1))
    if not primeira:
        sys.exit("Não consegui abrir /comics?page=1. Verifique a ligação ou o bloqueio do site.")
    total = min(total_paginas(primeira), max_paginas) if max_paginas else total_paginas(primeira)
    catalogo = {}
    for n in range(1, total + 1):
        s = primeira if n == 1 else fonte.soup(url_catalogo(n))
        cards = extrair_cards(s)
        catalogo.update({k: v for k, v in cards.items() if k not in catalogo})
        print(f"[catálogo] página {n}/{total}: {len(cards)} itens; total {len(catalogo)}", file=sys.stderr)
    return catalogo


def separar_capitulo(texto, url):
    texto = limpar(texto)
    numero = num_capitulo(texto) or num_capitulo(url)
    titulo = None
    m = re.search(r"(?:Cap[ií]tulo|Chapter)\s*\d+(?:[.,]\d+)?\s*[-:–—]?\s*(.+)$", texto, re.I)
    if m:
        titulo = limpar(m.group(1)) or None
    return numero, titulo


def parse_detalhe(soup, manga):
    info = {"titulo": manga["titulo"], "poster": manga.get("poster"),
            "descricao": None, "generos": [], "capitulos": []}
    if not soup:
        return info
    h1 = soup.find("h1")
    if h1:
        info["titulo"] = limpar(h1.get_text(" ", strip=True)) or info["titulo"]
    meta_img = soup.find("meta", property="og:image")
    if meta_img and meta_img.get("content"):
        info["poster"] = absoluto(meta_img["content"])
    if not info["poster"]:
        for im in soup.find_all("img"):
            alt = limpar(im.get("alt"))
            if manga["titulo"].lower() in alt.lower():
                info["poster"] = imagem_url(im, manga["url"])
                break
    meta_desc = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", property="og:description")
    if meta_desc:
        info["descricao"] = limpar(meta_desc.get("content"))
    # Géneros: links explícitos /genre/slug.
    for a in soup.select('a[href*="/genre/"]'):
        nome = limpar(a.get_text(" ", strip=True))
        if nome and nome not in info["generos"]:
            info["generos"].append(nome)
    # Recolhe links de capítulo da página do mangá, sem assumir classes específicas.
    vistos = set()
    for a in soup.select('a[href*="/chapter/"]'):
        url = absoluto(a.get("href"), manga["url"])
        if not url or url in vistos:
            continue
        vistos.add(url)
        numero, titulo = separar_capitulo(a.get_text(" ", strip=True), url)
        info["capitulos"].append({"capitulo": numero, "titulo": titulo, "url": url})
    info["capitulos"].sort(key=lambda c: float(c["capitulo"] or 0), reverse=True)
    return info


def parse_capitulo(soup, url):
    titulo_pagina = limpar(soup.title.get_text()) if soup and soup.title else ""
    h1 = soup.find("h1") if soup else None
    htxt = limpar(h1.get_text(" ", strip=True)) if h1 else titulo_pagina
    # Manga slug vem do URL /manga/<slug>/chapter/<n>
    m = re.match(r"^/manga/([^/]+)/chapter/([^/]+)", urlparse(url).path)
    manga_slug = m.group(1) if m else None
    manga_nome = None
    manga_url = None
    if soup and manga_slug:
        manga_url = f"{BASE}/manga/{manga_slug}"
        link = soup.select_one(f'a[href="{manga_url}"]')
        manga_nome = limpar(link.get_text(" ", strip=True)) if link else manga_slug.replace("-", " ").title()
    numero, titulo = separar_capitulo(htxt, url)
    paginas, vistos = [], set()
    if soup:
        # As páginas do leitor são imagens CDN; exclui capas, avatares e banners.
        for img in soup.find_all("img"):
            u = imagem_url(img, url)
            alt = limpar(img.get("alt"))
            if not u or u in vistos:
                continue
            if "cdn.leituramanga.net" not in u:
                continue
            if not ("/page-" in u or re.search(r"p[aá]gina\s*\d+", alt, re.I)):
                continue
            vistos.add(u)
            mm = re.search(r"p[aá]gina\s*(\d+)", alt, re.I)
            paginas.append({"page": int(mm.group(1)) if mm else len(paginas) + 1, "url": u})
    paginas.sort(key=lambda x: x["page"])
    anterior = None
    if soup:
        for a in soup.find_all("a", href=True):
            if limpar(a.get_text(" ", strip=True)).lower() in ("anterior", "capítulo anterior"):
                anterior = absoluto(a["href"], url)
                break
    return {"manga": manga_nome, "manga_url": manga_url, "capitulo": numero,
            "titulo": titulo, "url": url, "paginas": paginas, "anterior": anterior}


def coletar_capitulos(fonte, manga, lista, limite, com_imagens, reaproveitar=None):
    reaproveitar = reaproveitar or {}
    alvo = lista[:limite] if limite else lista
    saida = []
    for c in alvo:
        if c["url"] in reaproveitar and (not com_imagens or reaproveitar[c["url"]].get("paginas")):
            saida.append(reaproveitar[c["url"]])
            continue
        if not com_imagens:
            saida.append({"manga": manga["titulo"], "capitulo": c.get("capitulo"),
                          "titulo": c.get("titulo"), "url": c["url"],
                          "total_paginas": 0, "paginas": []})
            continue
        s = fonte.soup(c["url"])
        if not s:
            dados = {"manga": manga["titulo"], "capitulo": c.get("capitulo"),
                     "titulo": c.get("titulo"), "url": c["url"], "paginas": []}
        else:
            dados = parse_capitulo(s, c["url"])
        saida.append({"manga": dados.get("manga") or manga["titulo"],
                      "capitulo": dados.get("capitulo") or c.get("capitulo"),
                      "titulo": c.get("titulo") or dados.get("titulo"),
                      "url": c["url"], "total_paginas": len(dados["paginas"]),
                      "paginas": dados["paginas"]})
        print(f"    capítulo {saida[-1]['capitulo']}: {saida[-1]['total_paginas']} páginas", file=sys.stderr)
    # Preserva capítulos antigos que não entraram no limite atual.
    usados = {x["url"] for x in saida}
    for old in reaproveitar.values():
        if old.get("url") not in usados:
            saida.append(old)
    saida.sort(key=lambda x: float(x.get("capitulo") or 0))
    return saida


def carregar_existente(path):
    p = Path(path)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {m["slug"]: m for m in data.get("mangas", [])}
    except Exception as e:
        sys.exit(f"Não foi possível ler o JSON existente: {e}")


def gravar(path, db, compacto=False):
    p = Path(path)
    tmp = Path(str(p) + ".tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False,
                              separators=(",", ":") if compacto else None,
                              indent=None if compacto else 2), encoding="utf-8")
    tmp.replace(p)


def main():
    ap = argparse.ArgumentParser(description="Gera base JSON do Leitura Manga")
    ap.add_argument("--saida", default="mangas_db.json")
    ap.add_argument("--paginas", type=int, help="máximo de páginas do catálogo")
    ap.add_argument("--detalhes", action="store_true", help="visitar cada mangá e recolher capítulos")
    ap.add_argument("--imagens", action="store_true", help="visitar cada capítulo e recolher as imagens")
    ap.add_argument("--limite-mangas", type=int)
    ap.add_argument("--limite-capitulos", type=int)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--continuar", action="store_true")
    ap.add_argument("--salvar-a-cada", type=int, default=5)
    ap.add_argument("--compacto", action="store_true")
    ap.add_argument("--sem-cache", action="store_true")
    ap.add_argument("--offline", nargs="+", help="ZIP(s), pasta(s) ou ficheiros MHTML para teste")
    args = ap.parse_args()

    fonte = Fonte(args.delay, args.offline, not args.sem_cache)
    catalogo = coletar_catalogo(fonte, args.paginas)
    lista = list(catalogo.values())
    if args.limite_mangas:
        lista = lista[:args.limite_mangas]
    existentes = carregar_existente(args.saida) if args.continuar else {}
    feitos = dict(existentes)
    processados = 0
    try:
        for i, m in enumerate(lista, 1):
            antigo = existentes.get(m["slug"], {})
            if antigo and not args.detalhes and not args.imagens:
                continue
            print(f"[{i}/{len(lista)}] {m['titulo']}", file=sys.stderr)
            detalhe = {"titulo": m["titulo"], "poster": m.get("poster"),
                       "descricao": None, "generos": m.get("generos", []),
                       "capitulos": m.get("recentes", [])}
            if args.detalhes or args.imagens:
                s = fonte.soup(m["url"])
                detalhe = parse_detalhe(s, m)
                if not detalhe["capitulos"]:
                    detalhe["capitulos"] = m.get("recentes", [])
            caps_antigos = {c["url"]: c for c in antigo.get("capitulos", [])}
            caps = coletar_capitulos(fonte, {**m, "titulo": detalhe["titulo"]},
                                     detalhe["capitulos"], args.limite_capitulos,
                                     args.imagens, caps_antigos)
            # Se não pediu detalhe/imagens, conserva a lista de capítulos recentes do cartão.
            feitos[m["slug"]] = {
                "slug": m["slug"], "titulo": detalhe["titulo"] or m["titulo"],
                "url": m["url"], "tipo": m.get("tipo"),
                "poster": detalhe["poster"] or m.get("poster"),
                "generos": sorted(set(detalhe.get("generos", []))),
                "descricao": detalhe.get("descricao"),
                "total_capitulos": len(detalhe["capitulos"]),
                "capitulos": caps,
            }
            processados += 1
            if processados % max(1, args.salvar_a_cada) == 0:
                db = {"fonte": BASE, "gerado_em": time.strftime("%Y-%m-%dT%H:%M:%S"),
                      "total_mangas": len(feitos), "mangas": list(feitos.values())}
                gravar(args.saida, db, args.compacto)
    except KeyboardInterrupt:
        print("\nInterrompido; a guardar o progresso.", file=sys.stderr)

    db = {"fonte": BASE, "gerado_em": time.strftime("%Y-%m-%dT%H:%M:%S"),
          "total_mangas": len(feitos), "mangas": list(feitos.values())}
    gravar(args.saida, db, args.compacto)
    ncap = sum(len(m.get("capitulos", [])) for m in db["mangas"])
    npag = sum(c.get("total_paginas", 0) for m in db["mangas"] for c in m.get("capitulos", []))
    print(f"\nOK: {args.saida} | {db['total_mangas']} mangás | {ncap} capítulos | {npag} páginas",
          file=sys.stderr)


if __name__ == "__main__":
    main()
