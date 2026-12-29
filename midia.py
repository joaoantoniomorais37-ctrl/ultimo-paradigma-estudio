#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MIDIA — O CACADOR DE FOTOS (versao 28 minutos, relevancia rigorosa)
====================================================================
Le saida/pacote.txt (secoes LOCAL, CIDADE, PAIS, COORDENADAS, BUSCAS),
busca fotos REAIS do caso no Wikimedia Commons e baixa para saida/midia/.

Regras garantidas:
  - So licenca livre confirmada: CC0, dominio publico, CC BY, CC BY-SA.
    Rejeita NC, ND, GFDL, vazia ou nao confirmada. Nunca presume.
  - RELEVANCIA RIGOROSA (anti-homônimo): uma foto so conta como
    "ligada ao caso" se houver prova no titulo/descricao/categorias:
    nome do local + cidade do caso, ou nome do local + pais do caso,
    ou termo completo das BUSCAS, ou coordenada da propria imagem
    perto da coordenada do pacote. Foto de outro pais (ex.: hotel
    "Cecil" de Alexandria, Egito, quando o caso e Los Angeles) e
    REJEITADA, mesmo com o mesmo nome. Sem essa prova, a foto nao
    entra como principal; no maximo como reserva marcada "provavel".
  - Baixa primeiro para saida/midia_tmp, valida tudo e so substitui as
    fotos antigas se a busca nova der certo. Se falhar, preserva as antigas.
  - Sem duplicada (hash do arquivo).
  - Minimo de 6 fotos validas e pelo menos 4 com relacao COMPROVADA
    com o caso/local. Abaixo disso: bloqueia com
    saida/SEM_MIDIA_REAL.txt explicando o que faltou.
  - creditos.txt completo; o que nao existe fica "nao informado".
  - Classificacao e sempre "provavel pelo titulo" — nunca afirma que a
    foto retrata pessoa/acontecimento sem evidencia.

Para um video de 28 minutos, quanto mais foto comprovadamente ligada
ao caso, melhor: este arquivo baixa ate 40 candidatas validas (o editor
usa as melhores e distribui os reuses ate 4x por foto).
"""

import hashlib
import io
import json
import math
import re
import shutil
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

RAIZ = Path(__file__).resolve().parent
SAIDA = RAIZ / "saida"
PASTA = SAIDA / "midia"
TEMP = SAIDA / "midia_tmp"
CABECALHO = {"User-Agent": "UltimoParadigmaEstudio/3.0 (canal de documentario)"}
MINIMO = 6
MINIMO_RELEVANTES = 4
MAX_FOTOS = 40

PARADAS = {
    "de", "da", "do", "das", "dos", "e", "em", "no", "na", "nos", "nas",
    "o", "a", "os", "as", "um", "uma", "the", "of", "and", "at", "in",
    "on", "by", "for", "com", "sem", "para", "por",
}
# Palavras genericas: sozinhas nao provam nada (todo hotel tem "hotel").
GENERICAS = {
    "hotel", "tower", "bridge", "castle", "house", "building", "street",
    "road", "city", "town", "village", "church", "school", "hospital",
    "prison", "station", "park", "lake", "river", "mountain", "island",
    "museum", "palace", "theater", "theatre", "cinema", "market",
    "square", "photo", "photograph", "picture", "image", "file", "jpg",
    "jpeg", "png", "view", "front", "side", "inside", "outside", "main",
    "street", "avenue", "avenida", "rua", "praca", "praça", "torre",
    "ponte", "castelo", "igreja", "escola", "predio", "prédio", "casa",
}
# Pais em portugues (sem acento) -> como aparece nas fotos do Commons.
PAIS_VARIANTES = {
    "estados unidos": ["united states", "usa", "america"],
    "estados unidos da america": ["united states", "usa", "america"],
    "eua": ["united states", "usa", "america"],
    "reino unido": ["united kingdom", "great britain", "britain", "england", "scotland", "wales"],
    "inglaterra": ["england"],
    "franca": ["france"],
    "egito": ["egypt"],
    "alemanha": ["germany"],
    "italia": ["italy"],
    "espanha": ["spain"],
    "japao": ["japan"],
    "russia": ["russia"],
    "canada": ["canada"],
    "mexico": ["mexico"],
    "australia": ["australia"],
    "india": ["india"],
    "china": ["china"],
    "brasil": ["brazil", "brasil"],
    "portugal": ["portugal"],
    "argentina": ["argentina"],
    "chile": ["chile"],
    "peru": ["peru"],
    "colombia": ["colombia"],
}
# Outros paises: se a foto citar um destes (e nao o pais do caso), e
# outro lugar homonimo — rejeita na hora.
OUTROS_PAISES = [
    "egypt", "egito", "france", "franca", "germany", "alemanha", "italy",
    "italia", "spain", "espanha", "japan", "japao", "russia", "canada",
    "australia", "australia", "india", "china", "portugal", "mexico",
    "brazil", "brasil", "argentina", "chile", "peru", "colombia",
    "united kingdom", "reino unido", "england", "inglaterra", "scotland",
    "escocia", "ireland", "irlanda", "south africa", "africa do sul",
    "united states", "estados unidos",
]
# Cidades/regioes famosas de homonimos: se a foto citar uma destas
# (e nao a cidade do caso), e outro lugar — rejeita. Lista propositalmente
# pequena e so com nomes compridos/raros, para nao bloquear foto boa.
OUTRAS_CIDADES_CONHECIDAS = [
    "alexandria", "london", "londres", "queensland", "sydney", "melbourne",
    "toronto", "vancouver", "chicago", "new york", "nova york", "boston",
    "paris", "berlin", "madrid", "rome", "roma", "lisbon", "lisboa",
    "tokyo", "toquio", "beijing", "pequim", "mumbai", "delhi",
    "cairo", "johannesburg", "auckland", "edinburgh", "edimburgo",
    "dublin", "amsterdam", "brussels", "bruxelas", "vienna", "viena",
    "zurich", "genebra", "stockholm", "oslo", "copenhagen", "helsinki",
    "athens", "atenas", "istanbul", "moscow", "moscou", "seoul",
]


# --------------------------------------------------------------------------
# Leitura do pacote.txt
# --------------------------------------------------------------------------
def secao(texto, inicio):
    m = re.search(
        inicio + r"[^\n]*:?\s*\n(.*?)(?=\n[A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-ZÁÉÍÓÚÂÊÔÃÕÇ ]{3,}[^\n]*:|\Z)",
        texto, re.S)
    return m.group(1).strip() if m else ""


def primeira_linha(texto, inicio):
    valor = (secao(texto, inicio).splitlines() or [""])[0]
    return re.sub(r"^[^:]{0,30}:\s*", "", valor).strip()


# --------------------------------------------------------------------------
# Licenca e classificacao
# --------------------------------------------------------------------------
def sem_acento(texto):
    return "".join(
        c for c in unicodedata.normalize("NFD", str(texto or "").lower())
        if unicodedata.category(c) != "Mn")


def tokens(texto):
    return re.findall(r"[a-z0-9]+", sem_acento(texto))


def licenca_ok(nome):
    """Lista fechada: CC0, dominio publico, CC BY, CC BY-SA. O resto, nao."""
    n = str(nome or "").strip().lower().replace("_", " ")
    if not n:
        return False
    partes = n.replace("-", " ").split()
    if "nc" in partes or "nd" in partes or "noncommercial" in n:
        return False
    if n.startswith("cc0") or "public domain" in n or n == "pd":
        return True
    if partes[:2] == ["cc", "by"]:
        resto = [p for p in partes[2:] if p != "sa"]
        return all(p.replace(".", "").isdigit() for p in resto)
    return False


def classificar(texto):
    t = sem_acento(texto)
    if any(x in t for x in ["map", "mapa", "plan", "planta"]):
        return "mapa ou planta (provavel pelo titulo)"
    if any(x in t for x in ["newspaper", "jornal", "document", "documento",
                             "letter", "carta", "report", "relatorio", "archive"]):
        return "documento ou arquivo (provavel pelo titulo)"
    if any(x in t for x in ["portrait", "retrato"]):
        return "retrato (provavel pelo titulo)"
    if any(x in t for x in ["19", "18", "old", "antig", "historic", "histor"]):
        return "fotografia historica (provavel pelo titulo)"
    return "fotografia do local ou atual (provavel pelo titulo)"


# --------------------------------------------------------------------------
# Relevancia rigorosa (anti-homônimo)
# --------------------------------------------------------------------------
def distancia_km(lat1, lon1, lat2, lon2):
    raio = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * raio * math.asin(math.sqrt(a))


def palavras_fortes(texto):
    """Tokens uteis: mais de 2 letras, fora das palavrinhas paradas."""
    return [t for t in tokens(texto) if len(t) > 2 and t not in PARADAS]


def variantes_pais(pais):
    chave = " ".join(tokens(pais))
    variantes = list(PAIS_VARIANTES.get(chave, []))
    for tok in palavras_fortes(pais):
        if tok not in variantes:
            variantes.append(tok)
    return variantes


def avaliar_relevancia(texto_foto, pagina, local, cidade, pais, buscas,
                       coord_pacote):
    """Retorna (nivel, pontos, motivo).

    nivel 2 = relacao COMPROVADA com o caso (conta para o minimo);
    nivel 1 = provavel (so reserva, nunca conta como comprovada);
    nivel 0 = rejeitada (generica demais ou de outro lugar/pais).
    """
    toks = tokens(texto_foto)
    conjunto = set(toks)
    frase = " ".join(toks)

    locais = palavras_fortes(local)
    cidades = palavras_fortes(cidade)
    hits_local = [t for t in locais if t in conjunto]
    # Token raro do local: comprido e nao generico (ex.: "cecil").
    raro_local = any(len(t) >= 5 and t not in GENERICAS for t in hits_local)
    if not raro_local:
        raro_local = any(len(t) >= 4 and t not in GENERICAS for t in hits_local)

    hits_cidade = [t for t in cidades if t in conjunto]
    cidade_frase = " ".join(cidades)
    cidade_hit = (
        (cidade_frase and cidade_frase in frase)
        or len(hits_cidade) >= 2
        or (len(cidades) == 1 and hits_cidade)
        or any(len(t) >= 5 for t in hits_cidade)
    )

    variantes = variantes_pais(pais)
    pais_hit = any((" " in v and v in frase) or v in conjunto
                   for v in variantes if v)
    # Nome do pais em portugues tambem vale (token comprido presente).
    if not pais_hit:
        pais_hit = any(len(t) >= 4 and t in conjunto
                       for t in palavras_fortes(pais))

    # Outro pais citado (e nao o pais do caso) = outro lugar homonimo.
    alvo_norm = " ".join(tokens(pais))
    outro_pais = False
    for outro in OUTROS_PAISES:
        if outro == alvo_norm or outro in variantes:
            continue
        if (" " in outro and outro in frase) or outro in conjunto:
            outro_pais = True
            break
    if outro_pais and not pais_hit:
        return 0, 0, "foto cita outro pais (possivel lugar homonimo)"

    # Outra cidade/regiao conhecida citada no titulo (ex.: Alexandria,
    # London, Queensland) e nao a cidade do caso = outro lugar, mesmo
    # que o pais nao esteja escrito. Sem cidade/pais do caso, a foto
    # so pode ser "provavel" se nao houver NENHUMA pista de outro lugar.
    outra_cidade = False
    for nome in OUTRAS_CIDADES_CONHECIDAS:
        if nome == " ".join(tokens(cidade)):
            continue
        if (" " in nome and nome in frase) or nome in conjunto:
            outra_cidade = True
            break
    if outra_cidade and not cidade_hit and not pais_hit:
        return 0, 0, "foto cita outra cidade/regiao (possivel lugar homonimo)"

    # Coordenada da propria imagem perto da coordenada do pacote.
    geo_hit = False
    if coord_pacote:
        for coord in pagina.get("coordinates") or []:
            try:
                km = distancia_km(coord_pacote[0], coord_pacote[1],
                                  float(coord["lat"]), float(coord["lon"]))
                if km <= 50:
                    geo_hit = True
                    break
            except (KeyError, TypeError, ValueError):
                continue

    # Termo completo das BUSCAS (ex.: nome de pessoa do caso).
    busca_hit = False
    local_norm = " ".join(tokens(local))
    cidade_norm = " ".join(cidades)
    for termo in buscas:
        tt = palavras_fortes(termo)
        if len(tt) >= 2 and all(t in conjunto for t in tt):
            termo_norm = " ".join(tokens(termo))
            if termo_norm in (local_norm, f"{local_norm} {cidade_norm}",
                              f"{cidade_norm} {local_norm}"):
                continue  # termo so com local+cidade: quem prova e a regra abaixo
            if any(len(t) >= 5 and t not in GENERICAS for t in tt):
                busca_hit = True
                break

    pontos = (len(hits_local) * 10 + (5 if cidade_hit else 0)
              + (5 if pais_hit else 0) + (8 if geo_hit else 0)
              + (8 if busca_hit else 0))

    if geo_hit:
        return 2, pontos, "coordenada da imagem perto do local do pacote"
    if busca_hit:
        return 2, pontos, "termo completo das BUSCAS na foto"
    if len(hits_local) >= 2 and (cidade_hit or pais_hit):
        return 2, pontos, "local + cidade/pais do caso na foto"
    if raro_local and (cidade_hit or pais_hit):
        return 2, pontos, "nome raro do local + cidade/pais do caso na foto"
    if len(hits_local) >= 2 or raro_local:
        return 1, pontos, "so o nome do local (sem cidade/pais) — provavel"
    return 0, pontos, "sem ligacao comprovada com o caso/local"


# --------------------------------------------------------------------------
# Busca no Wikimedia Commons
# --------------------------------------------------------------------------
def buscar(termo):
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": termo + " filetype:bitmap", "gsrnamespace": "6",
        "gsrlimit": "40", "prop": "imageinfo|categories|coordinates",
        "cllimit": "20",
        "iiprop": "url|size|extmetadata", "iiurlwidth": "1600",
    }
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=CABECALHO)
    with urllib.request.urlopen(req, timeout=60) as r:
        dados = json.loads(r.read().decode("utf-8"))
    paginas = (dados.get("query") or {}).get("pages") or {}
    return list(paginas.values())


def buscar_por_categoria(categoria):
    """Fotos da categoria do lugar no Commons (ex.: 'Cecil Hotel (Los Angeles)').
    E a fonte mais precisa: quem esta na categoria do lugar e do lugar."""
    params = {
        "action": "query", "format": "json", "generator": "categorymembers",
        "gcmtitle": categoria, "gcmtype": "file", "gcmlimit": "50",
        "prop": "imageinfo|categories|coordinates", "cllimit": "20",
        "iiprop": "url|size|extmetadata", "iiurlwidth": "1600",
    }
    url = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=CABECALHO)
    with urllib.request.urlopen(req, timeout=60) as r:
        dados = json.loads(r.read().decode("utf-8"))
    paginas = (dados.get("query") or {}).get("pages") or {}
    return list(paginas.values())


def campo(meta, nome):
    valor = (meta.get(nome) or {}).get("value", "")
    valor = re.sub(r"<[^>]+>", "", str(valor)).strip()
    return valor or "nao informado"


def bloquear(motivo):
    SAIDA.mkdir(parents=True, exist_ok=True)
    (SAIDA / "SEM_MIDIA_REAL.txt").write_text(motivo + "\n", encoding="utf-8")
    raise SystemExit("BLOQUEADO: " + motivo)


# --------------------------------------------------------------------------
# Principal
# --------------------------------------------------------------------------
def main():
    SAIDA.mkdir(parents=True, exist_ok=True)
    pacote_path = SAIDA / "pacote.txt"
    if not pacote_path.exists():
        bloquear("Pacote nao encontrado (saida/pacote.txt). "
                 "Rode o estudio.py primeiro.")
    pacote = pacote_path.read_text(encoding="utf-8")

    local = primeira_linha(pacote, "LOCAL")
    cidade = primeira_linha(pacote, "CIDADE")
    pais = primeira_linha(pacote, "PAIS") or primeira_linha(pacote, "PAÍS")

    # Fallback honesto: se o pacote nao trouxer os campos, tenta o
    # roteiro.json (mesmo caso). Se ainda assim faltar, bloqueia.
    buscas_json = []
    if not local or not cidade:
        roteiro_path = SAIDA / "roteiro.json"
        if roteiro_path.exists():
            try:
                roteiro = json.loads(roteiro_path.read_text(encoding="utf-8"))
                local = local or str(roteiro.get("local", "")).strip()
                cidade = cidade or str(roteiro.get("cidade", "")).strip()
                pais = pais or str(roteiro.get("pais", "")).strip()
                buscas_json = [str(t).strip()
                               for t in roteiro.get("palavras_chave_midia", []) or []
                               if str(t).strip()]
            except Exception:
                pass
    if not local or not cidade:
        bloquear("Pacote sem LOCAL ou CIDADE (e roteiro.json sem esses campos).")

    # Coordenada do pacote (para a prova por geografia da imagem).
    coord_pacote = None
    coord_txt = primeira_linha(pacote, "COORDENADAS")
    try:
        lat_txt, lon_txt = [p.strip() for p in coord_txt.split(",")[:2]]
        coord_pacote = (float(lat_txt), float(lon_txt))
    except Exception:
        coord_pacote = None

    buscas = [re.sub(r"^[-*]\s*", "", linha).strip()
              for linha in secao(pacote, "BUSCAS").splitlines() if linha.strip()]
    if not buscas:
        buscas = buscas_json
    if not buscas:
        print("AVISO: pacote sem secao BUSCAS, usando local e cidade.")
        buscas = [local, f"{local} {cidade}", f"{cidade} {pais}"]

    # Ordem de busca: primeiro o mais especifico (local + cidade), que
    # traz o lugar CERTO; o nome sozinho vem depois. Nada de palavra
    # solta de 1 termo no inicio (foi isso que encheu o teste anterior
    # com hotel homonimo de outro pais).
    termos = []
    ordem = [f"{local} {cidade}", f"{local} {pais}", local] + list(buscas) \
        + [f"{cidade} {pais}"]
    for termo in ordem:
        termo = str(termo).strip()
        if termo and termo not in termos:
            termos.append(termo)
    print(f"Cacando fotos de: {local} | {cidade} | termos: {len(termos)}")

    candidatas, vistos = [], set()

    def coletar(paginas, origem):
        for pagina in paginas:
            titulo = pagina.get("title", "")
            if titulo in vistos:
                continue
            vistos.add(titulo)
            info = (pagina.get("imageinfo") or [{}])[0]
            meta = info.get("extmetadata") or {}
            licenca = campo(meta, "LicenseShortName")
            if info.get("width", 0) < 800 or not licenca_ok(licenca):
                continue
            categorias = " ".join(
                c.get("title", "").replace("Category:", "")
                for c in pagina.get("categories") or [])
            texto = titulo + " " + campo(meta, "ImageDescription") + " " + categorias
            nivel, pontos, motivo = avaliar_relevancia(
                texto, pagina, local, cidade, pais, buscas, coord_pacote)
            if nivel == 0:
                continue
            candidatas.append((nivel, pontos, titulo, info, meta, licenca, motivo))
        print(f"Origem: {origem} | candidatas aproveitaveis: {len(candidatas)}")

    # 1) Categorias do lugar: fonte mais precisa (quem esta na categoria
    #    do lugar, e do lugar). Ex.: "Cecil Hotel (Los Angeles)".
    for categoria in [f"Category:{local} ({cidade})", f"Category:{local}"]:
        time.sleep(1)
        try:
            paginas_cat = buscar_por_categoria(categoria)
        except Exception as e:
            print(f"Categoria falhou ({categoria}): {e}")
            continue
        if paginas_cat:
            coletar(paginas_cat, categoria)

    # 2) Busca por texto, com pausa entre consultas (o Commons limita
    #    pedidos seguidos — HTTP 429 — e some com resultados por um tempo).
    for termo in termos:
        time.sleep(1)
        try:
            paginas = buscar(termo)
        except Exception as e:
            print(f"Busca falhou ({termo}): {e}")
            continue
        if not paginas:
            print(f"Termo sem resultados no Commons: {termo} (seguindo para o proximo)")
            continue
        coletar(paginas, termo)

    # Comprovadas primeiro; entre elas, as de maior ligacao com o caso.
    candidatas.sort(key=lambda x: (-x[0], -x[1]))

    if TEMP.exists():
        shutil.rmtree(TEMP)
    TEMP.mkdir(parents=True)

    baixadas, comprovadas, hashes, creditos = 0, 0, set(), []
    for nivel, pontos, titulo, info, meta, licenca, motivo in candidatas:
        if baixadas >= MAX_FOTOS:
            break
        # Reserva "provavel" so entra se faltar foto comprovada para
        # fechar o minimo de 6 — e fica marcada nos creditos.
        if nivel == 1 and comprovadas >= MINIMO:
            continue
        url = info.get("thumburl") or info.get("url")
        try:
            req = urllib.request.Request(url, headers=CABECALHO)
            with urllib.request.urlopen(req, timeout=60) as r:
                dados = r.read()
            marca = hashlib.md5(dados).hexdigest()
            if marca in hashes:
                print(f"Duplicada ignorada: {titulo}")
                continue
            img = Image.open(io.BytesIO(dados)).convert("RGB")
            if img.width < 800:
                continue
            hashes.add(marca)
            baixadas += 1
            if nivel == 2:
                comprovadas += 1
            rotulo = ("comprovada" if nivel == 2 else
                      "PROVAVEL (revisar) — " + motivo)
            nome = f"foto_{baixadas:02d}.jpg"
            img.save(TEMP / nome, quality=90)
            creditos.append(
                "%s | %s | Relacao: %s | Tipo: %s | Autor: %s | Licenca: %s | "
                "Link da licenca: %s | Pagina original: %s"
                % (nome, titulo, rotulo,
                   classificar(titulo + " " + campo(meta, "ImageDescription")),
                   campo(meta, "Artist")[:80], licenca,
                   campo(meta, "LicenseUrl"),
                   info.get("descriptionurl", "nao informado")))
            print(f"Foto {baixadas}: {titulo} | nivel {nivel} | {motivo} | {licenca}")
        except Exception as e:
            print(f"Download falhou ({titulo}): {e}")
            continue

    print(f"Baixadas: {baixadas} | comprovadas ligadas ao caso: {comprovadas}")
    if comprovadas < MINIMO_RELEVANTES:
        shutil.rmtree(TEMP, ignore_errors=True)
        bloquear(f"Material sem prova suficiente de ligacao com o caso: so "
                 f"{comprovadas} foto(s) de {local}, {cidade} tem nome do "
                 f"local junto com cidade/pais do caso (ou termo completo "
                 f"das BUSCAS / coordenada perto). Minimo: "
                 f"{MINIMO_RELEVANTES} comprovadas. Fotos antigas "
                 f"preservadas. Confira a secao BUSCAS do pacote.")
    if baixadas < MINIMO:
        shutil.rmtree(TEMP, ignore_errors=True)
        bloquear(f"Somente {baixadas} imagens validas de {local}, {cidade}. "
                 f"Minimo: {MINIMO}. Fotos antigas preservadas.")

    (TEMP / "creditos.txt").write_text("\n".join(creditos) + "\n", encoding="utf-8")
    if PASTA.exists():
        shutil.rmtree(PASTA)
    shutil.move(str(TEMP), str(PASTA))
    sentinela = SAIDA / "SEM_MIDIA_REAL.txt"
    if sentinela.exists():
        sentinela.unlink()
    print(f"Material aprovado e substituido em {PASTA}")


if __name__ == "__main__":
    main()
