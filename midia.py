#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ÚLTIMO PARADIGMA — CAÇADOR DE IMAGENS

- Busca imagens no Wikimedia Commons.
- Aceita CC0, domínio público, CC BY e CC BY-SA.
- Rejeita licenças NC, ND, GFDL e desconhecidas.
- Exige pelo menos 6 imagens e 4 comprovadas.
- Não transforma imagens prováveis em comprovadas.
- Trata erros HTTP e mensagens de servidor ocupado no JSON.
- Respeita Retry-After.
- Usa pausas maiores entre consultas.
- Preserva a pasta anterior se a nova busca falhar.
"""

import hashlib
import io
import json
import math
import random
import re
import shutil
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image, UnidentifiedImageError


RAIZ = Path(__file__).resolve().parent
SAIDA = RAIZ / "saida"
PASTA = SAIDA / "midia"
TEMP = SAIDA / "midia_tmp"
BACKUP = SAIDA / "midia_backup"

API_COMMONS = "https://commons.wikimedia.org/w/api.php"

CABECALHO = {
    "User-Agent": (
        "UltimoParadigmaEstudio/5.0 "
        "(projeto educacional e documental)"
    ),
    "Accept": "application/json,image/*,*/*;q=0.8",
}

MINIMO = 6
MINIMO_RELEVANTES = 4
MAX_FOTOS = 40
TENTATIVAS_REDE = 6
ESPERA_BASE = 8
ESPERA_ENTRE_BUSCAS = 9
LIMITE_IMAGEM_BYTES = 30 * 1024 * 1024

CODIGOS_TEMPORARIOS = {
    "maxlag",
    "ratelimited",
    "readonly",
    "internal_api_error",
    "timeout",
}

PARADAS = {
    "de", "da", "do", "das", "dos", "e", "em", "no", "na",
    "nos", "nas", "o", "a", "os", "as", "um", "uma",
    "the", "of", "and", "at", "in", "on", "by", "for",
    "com", "sem", "para", "por",
}

GENERICAS = {
    "hotel", "tower", "bridge", "castle", "house", "building",
    "street", "road", "city", "town", "village", "church",
    "school", "hospital", "prison", "station", "park", "lake",
    "river", "mountain", "island", "museum", "palace",
    "theater", "theatre", "cinema", "market", "square",
    "photo", "photograph", "picture", "image", "file",
    "jpg", "jpeg", "png", "view", "front", "side",
    "inside", "outside", "main", "avenue", "avenida",
    "rua", "praca", "torre", "ponte", "castelo",
    "igreja", "escola", "predio", "casa",
}

PAIS_VARIANTES = {
    "estados unidos": ["united states", "usa", "america"],
    "estados unidos da america": ["united states", "usa", "america"],
    "eua": ["united states", "usa", "america"],
    "reino unido": [
        "united kingdom", "great britain", "britain",
        "england", "scotland", "wales",
    ],
    "escocia": ["scotland"],
    "scotland": ["scotland"],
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

OUTROS_PAISES = [
    "egypt", "egito", "france", "franca", "germany", "alemanha",
    "italy", "italia", "spain", "espanha", "japan", "japao",
    "russia", "canada", "australia", "india", "china", "portugal",
    "mexico", "brazil", "brasil", "argentina", "chile", "peru",
    "colombia", "united kingdom", "reino unido", "england",
    "inglaterra", "scotland", "escocia", "ireland", "irlanda",
    "south africa", "africa do sul", "united states",
    "estados unidos",
]

OUTRAS_CIDADES_CONHECIDAS = [
    "alexandria", "london", "londres", "queensland", "sydney",
    "melbourne", "toronto", "vancouver", "chicago", "new york",
    "nova york", "boston", "paris", "berlin", "madrid", "rome",
    "roma", "lisbon", "lisboa", "tokyo", "toquio", "beijing",
    "pequim", "mumbai", "delhi", "cairo", "johannesburg",
    "auckland", "edinburgh", "edimburgo", "dublin", "amsterdam",
    "brussels", "bruxelas", "vienna", "viena", "zurich", "genebra",
    "stockholm", "oslo", "copenhagen", "helsinki", "athens",
    "atenas", "istanbul", "moscow", "moscou", "seoul",
]


# ============================================================
# REDE E NOVAS TENTATIVAS
# ============================================================

def esperar_rede(tentativa, erro=None):
    espera = min(ESPERA_BASE * (2 ** (tentativa - 1)), 120)

    if isinstance(erro, urllib.error.HTTPError):
        retry = erro.headers.get("Retry-After")

        if retry:
            try:
                espera = max(espera, min(float(retry), 180))
            except (TypeError, ValueError):
                pass

    espera += random.uniform(1, 4)

    print(
        f"  Servidor ocupado. "
        f"Nova tentativa em {espera:.1f} segundos..."
    )

    time.sleep(espera)


def requisitar(
    url,
    timeout=60,
    dados_post=None,
    cabecalhos=None,
):
    headers = dict(CABECALHO)

    if cabecalhos:
        headers.update(cabecalhos)

    ultimo_erro = None

    for tentativa in range(1, TENTATIVAS_REDE + 1):
        requisicao = urllib.request.Request(
            url,
            data=dados_post,
            headers=headers,
            method="POST" if dados_post is not None else "GET",
        )

        try:
            with urllib.request.urlopen(
                requisicao,
                timeout=timeout,
            ) as resposta:
                return resposta.read()

        except urllib.error.HTTPError as erro:
            ultimo_erro = erro

            if erro.code not in (
                408, 425, 429, 500, 502, 503, 504
            ):
                raise

            if tentativa < TENTATIVAS_REDE:
                esperar_rede(tentativa, erro)

        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
        ) as erro:
            ultimo_erro = erro

            if tentativa < TENTATIVAS_REDE:
                esperar_rede(tentativa, erro)

    raise RuntimeError(
        f"Falha de rede após {TENTATIVAS_REDE} tentativas: "
        f"{ultimo_erro}"
    )


def erro_json_temporario(dados):
    erro = dados.get("error") or {}

    codigo = str(erro.get("code", "")).lower()
    mensagem = str(erro.get("info", "")).lower()

    sinais = (
        "too busy",
        "try again later",
        "currently busy",
        "rate limit",
        "maxlag",
        "readonly",
        "temporarily unavailable",
        "server is busy",
        "servidor ocupado",
    )

    return (
        codigo in CODIGOS_TEMPORARIOS
        or any(sinal in mensagem for sinal in sinais)
    )


def requisitar_json(url):
    ultimo_erro = None

    for tentativa in range(1, TENTATIVAS_REDE + 1):
        try:
            bruto = requisitar(url, timeout=60)

            dados = json.loads(bruto.decode("utf-8"))

            if "error" in dados:
                erro = dados.get("error") or {}

                if erro_json_temporario(dados):
                    ultimo_erro = (
                        erro.get("info", "Wikimedia ocupado")
                    )

                    if tentativa < TENTATIVAS_REDE:
                        esperar_rede(tentativa)
                        continue

                raise RuntimeError(
                    "Wikimedia Commons retornou erro: "
                    + str(erro.get("info", "erro desconhecido"))
                )

            return dados

        except (
            UnicodeDecodeError,
            json.JSONDecodeError,
        ) as erro:
            ultimo_erro = erro

            if tentativa < TENTATIVAS_REDE:
                esperar_rede(tentativa, erro)
                continue

            raise RuntimeError(
                f"Resposta inválida do Wikimedia: {erro}"
            )

        except RuntimeError as erro:
            if "Wikimedia Commons retornou erro:" in str(erro):
                raise

            ultimo_erro = erro

            if tentativa < TENTATIVAS_REDE:
                esperar_rede(tentativa, erro)
                continue

            raise

    raise RuntimeError(
        f"Wikimedia indisponível após várias tentativas: "
        f"{ultimo_erro}"
    )


# ============================================================
# LEITURA DO PACOTE
# ============================================================

def secao(texto, inicio):
    padrao = (
        inicio
        + r"[^\n]*:?\s*\n(.*?)(?=\n[A-ZÁÉÍÓÚÂÊÔÃÕÇ]"
        + r"[A-ZÁÉÍÓÚÂÊÔÃÕÇ ]{3,}[^\n]*:|\Z)"
    )

    resultado = re.search(padrao, texto, re.S | re.I)

    return resultado.group(1).strip() if resultado else ""


def primeira_linha(texto, inicio):
    valor = (secao(texto, inicio).splitlines() or [""])[0]

    return re.sub(
        r"^[^:]{0,30}:\s*",
        "",
        valor,
    ).strip()


def sem_acento(texto):
    return "".join(
        caractere
        for caractere in unicodedata.normalize(
            "NFD",
            str(texto or "").lower(),
        )
        if unicodedata.category(caractere) != "Mn"
    )


def tokens(texto):
    return re.findall(r"[a-z0-9]+", sem_acento(texto))


def palavras_fortes(texto):
    return [
        token
        for token in tokens(texto)
        if len(token) > 2 and token not in PARADAS
    ]


# ============================================================
# LICENÇAS E METADADOS
# ============================================================

def licenca_ok(nome):
    original = str(nome or "").strip().lower()

    if not original:
        return False

    normalizado = original.replace("_", " ").replace("-", " ")
    partes = normalizado.split()

    if any(
        termo in partes
        for termo in (
            "nc", "nd", "noncommercial", "noderivatives"
        )
    ):
        return False

    if "non commercial" in normalizado:
        return False

    if "no derivatives" in normalizado:
        return False

    if normalizado.startswith("cc0"):
        return True

    if normalizado in ("pd", "public domain"):
        return True

    if "public domain" in normalizado:
        return True

    if partes[:2] == ["cc", "by"]:
        restante = [
            parte for parte in partes[2:]
            if parte != "sa"
        ]

        if not restante:
            return True

        return all(
            parte.replace(".", "").isdigit()
            for parte in restante
        )

    return False


def campo(meta, nome):
    valor = (meta.get(nome) or {}).get("value", "")

    valor = re.sub(
        r"<[^>]+>",
        "",
        str(valor),
    ).strip()

    return valor or "não informado"


def classificar(texto):
    valor = sem_acento(texto)

    if any(x in valor for x in ("map", "mapa", "plan", "planta")):
        return "mapa ou planta"

    if any(x in valor for x in (
        "newspaper", "jornal", "document", "documento",
        "letter", "carta", "report", "relatorio", "archive",
    )):
        return "documento ou arquivo"

    if "portrait" in valor or "retrato" in valor:
        return "retrato"

    if any(x in valor for x in (
        "19", "18", "old", "antig", "historic", "histor",
    )):
        return "fotografia histórica"

    return "fotografia do local ou atual"


# ============================================================
# RELEVÂNCIA E PROTEÇÃO CONTRA HOMÔNIMOS
# ============================================================

def distancia_km(lat1, lon1, lat2, lon2):
    raio = 6371.0

    p1 = math.radians(lat1)
    p2 = math.radians(lat2)

    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)

    a = (
        math.sin(dp / 2) ** 2
        + math.cos(p1) * math.cos(p2)
        * math.sin(dl / 2) ** 2
    )

    return 2 * raio * math.asin(math.sqrt(a))


def variantes_pais(pais):
    chave = " ".join(tokens(pais))

    variantes = list(PAIS_VARIANTES.get(chave, []))

    for token in palavras_fortes(pais):
        if token not in variantes:
            variantes.append(token)

    return variantes


def avaliar_relevancia(
    texto_foto,
    pagina,
    local,
    cidade,
    pais,
    buscas,
    coord_pacote,
):
    conjunto = set(tokens(texto_foto))
    frase = " ".join(tokens(texto_foto))

    locais = palavras_fortes(local)
    cidades = palavras_fortes(cidade)

    hits_local = [
        token for token in locais
        if token in conjunto
    ]

    raro_local = any(
        len(token) >= 4 and token not in GENERICAS
        for token in hits_local
    )

    hits_cidade = [
        token for token in cidades
        if token in conjunto
    ]

    cidade_frase = " ".join(cidades)

    cidade_hit = bool(
        (cidade_frase and cidade_frase in frase)
        or len(hits_cidade) >= 2
        or (len(cidades) == 1 and hits_cidade)
        or any(len(token) >= 5 for token in hits_cidade)
    )

    variantes = variantes_pais(pais)

    pais_hit = any(
        (
            (" " in variante and variante in frase)
            or variante in conjunto
        )
        for variante in variantes
        if variante
    )

    if not pais_hit:
        pais_hit = any(
            len(token) >= 4 and token in conjunto
            for token in palavras_fortes(pais)
        )

    alvo_norm = " ".join(tokens(pais))
    outro_pais = False

    for outro in OUTROS_PAISES:
        if outro == alvo_norm or outro in variantes:
            continue

        if (
            (" " in outro and outro in frase)
            or outro in conjunto
        ):
            outro_pais = True
            break

    if outro_pais and not pais_hit:
        return 0, 0, "a imagem cita outro país"

    outra_cidade = False
    cidade_norm = " ".join(tokens(cidade))

    for nome in OUTRAS_CIDADES_CONHECIDAS:
        if nome == cidade_norm:
            continue

        if (
            (" " in nome and nome in frase)
            or nome in conjunto
        ):
            outra_cidade = True
            break

    if outra_cidade and not cidade_hit and not pais_hit:
        return 0, 0, "a imagem cita outra cidade ou região"

    geo_hit = False

    if coord_pacote:
        for coordenada in pagina.get("coordinates") or []:
            try:
                km = distancia_km(
                    coord_pacote[0],
                    coord_pacote[1],
                    float(coordenada["lat"]),
                    float(coordenada["lon"]),
                )

                if km <= 50:
                    geo_hit = True
                    break

            except (KeyError, TypeError, ValueError):
                continue

    busca_hit = False
    local_norm = " ".join(tokens(local))

    for termo in buscas:
        termos_busca = palavras_fortes(termo)

        if len(termos_busca) < 2:
            continue

        if not all(
            token in conjunto
            for token in termos_busca
        ):
            continue

        termo_norm = " ".join(tokens(termo))

        if termo_norm in (
            local_norm,
            f"{local_norm} {cidade_norm}",
            f"{cidade_norm} {local_norm}",
        ):
            continue

        if any(
            len(token) >= 5 and token not in GENERICAS
            for token in termos_busca
        ):
            busca_hit = True
            break

    pontos = (
        len(hits_local) * 10
        + (5 if cidade_hit else 0)
        + (5 if pais_hit else 0)
        + (8 if geo_hit else 0)
        + (8 if busca_hit else 0)
    )

    if geo_hit:
        return 2, pontos, "coordenada próxima ao local"

    if busca_hit:
        return 2, pontos, "termo específico das buscas encontrado"

    if len(hits_local) >= 2 and (cidade_hit or pais_hit):
        return 2, pontos, "local junto da cidade ou país"

    if raro_local and (cidade_hit or pais_hit):
        return 2, pontos, "nome específico do local confirmado"

    if len(hits_local) >= 2 or raro_local:
        return 1, pontos, "nome do local sem confirmação geográfica"

    return 0, pontos, "sem ligação comprovada"


# ============================================================
# CONSULTAS AO WIKIMEDIA COMMONS
# ============================================================

def extrair_paginas(dados):
    paginas = (dados.get("query") or {}).get("pages") or {}

    return list(paginas.values())


def buscar(termo):
    parametros = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": termo + " filetype:bitmap",
        "gsrnamespace": "6",
        "gsrlimit": "40",
        "prop": "imageinfo|categories|coordinates",
        "cllimit": "20",
        "iiprop": "url|size|extmetadata",
        "iiurlwidth": "1600",
    }

    url = API_COMMONS + "?" + urllib.parse.urlencode(parametros)

    return extrair_paginas(requisitar_json(url))


def buscar_por_categoria(categoria):
    parametros = {
        "action": "query",
        "format": "json",
        "generator": "categorymembers",
        "gcmtitle": categoria,
        "gcmtype": "file",
        "gcmlimit": "50",
        "prop": "imageinfo|categories|coordinates",
        "cllimit": "20",
        "iiprop": "url|size|extmetadata",
        "iiurlwidth": "1600",
    }

    url = API_COMMONS + "?" + urllib.parse.urlencode(parametros)

    return extrair_paginas(requisitar_json(url))


# ============================================================
# ARQUIVOS E SEGURANÇA
# ============================================================

def bloquear(motivo):
    SAIDA.mkdir(parents=True, exist_ok=True)

    (SAIDA / "SEM_MIDIA_REAL.txt").write_text(
        motivo + "\n",
        encoding="utf-8",
    )

    raise SystemExit("BLOQUEADO: " + motivo)


def limpar_temporarios():
    shutil.rmtree(TEMP, ignore_errors=True)


def substituir_pasta_com_seguranca():
    shutil.rmtree(BACKUP, ignore_errors=True)

    tinha_antiga = PASTA.exists()

    try:
        if tinha_antiga:
            PASTA.rename(BACKUP)

        TEMP.rename(PASTA)

        shutil.rmtree(BACKUP, ignore_errors=True)

    except Exception:
        if PASTA.exists() and tinha_antiga:
            shutil.rmtree(PASTA, ignore_errors=True)

        if BACKUP.exists():
            BACKUP.rename(PASTA)

        raise


# ============================================================
# EXECUÇÃO PRINCIPAL
# ============================================================

def main():
    SAIDA.mkdir(parents=True, exist_ok=True)

    pacote_path = SAIDA / "pacote.txt"

    if not pacote_path.exists():
        bloquear(
            "Pacote não encontrado em saida/pacote.txt. "
            "Execute estudio.py primeiro."
        )

    pacote = pacote_path.read_text(encoding="utf-8")

    local = primeira_linha(pacote, "LOCAL")
    cidade = primeira_linha(pacote, "CIDADE")

    pais = (
        primeira_linha(pacote, "PAIS")
        or primeira_linha(pacote, "PAÍS")
    )

    buscas_json = []
    roteiro_path = SAIDA / "roteiro.json"

    if (not local or not cidade or not pais) and roteiro_path.exists():
        try:
            roteiro = json.loads(
                roteiro_path.read_text(encoding="utf-8")
            )

            local = local or str(
                roteiro.get("local", "")
            ).strip()

            cidade = cidade or str(
                roteiro.get("cidade", "")
            ).strip()

            pais = pais or str(
                roteiro.get("pais", "")
            ).strip()

            buscas_json = [
                str(termo).strip()
                for termo in roteiro.get(
                    "palavras_chave_midia", []
                ) or []
                if str(termo).strip()
            ]

        except (
            OSError,
            json.JSONDecodeError,
            TypeError,
        ):
            pass

    if not local or not cidade or not pais:
        bloquear(
            "Pacote sem LOCAL, CIDADE ou PAIS. "
            "Confira pacote.txt e roteiro.json."
        )

    coord_pacote = None
    coord_txt = primeira_linha(pacote, "COORDENADAS")

    try:
        partes = [
            parte.strip()
            for parte in coord_txt.split(",")[:2]
        ]

        latitude = float(partes[0])
        longitude = float(partes[1])

        if not (
            -90 <= latitude <= 90
            and -180 <= longitude <= 180
        ):
            raise ValueError("Coordenadas fora dos limites")

        coord_pacote = (latitude, longitude)

    except (ValueError, TypeError, IndexError):
        coord_pacote = None

    buscas = [
        re.sub(r"^[-*]\s*", "", linha).strip()
        for linha in secao(pacote, "BUSCAS").splitlines()
        if linha.strip()
    ]

    if not buscas:
        buscas = buscas_json

    if not buscas:
        print("AVISO: pacote sem BUSCAS.")
        buscas = [
            local,
            f"{local} {cidade}",
            f"{local} {pais}",
            f"{cidade} {pais}",
        ]

    local_norm = sem_acento(local)

    if (
        "flannan" in local_norm
        or "eilean mor" in local_norm
    ):
        # Para este local, priorizar buscas específicas e evitar
        # consultas genéricas que aumentam a carga no servidor.
        ordem = [
            "Eilean Mor Flannan Isles",
            "Eilean Mor",
            "Eilean Mor lighthouse",
            "Flannan Isles lighthouse",
            "Flannan Isles",
            "Flannan Isles lighthouse keepers",
            "Flannan Islands lighthouse",
            "Flannan Isles Scotland",
            "Outer Hebrides Flannan lighthouse",
        ]
    else:
        ordem = [
            f"{local} {cidade}",
            f"{local} {pais}",
            local,
            *buscas,
            f"{cidade} {pais}",
        ]

    termos = []
    termos_vistos = set()

    for termo in ordem:
        termo = str(termo).strip()
        chave = termo.casefold()

        if termo and chave not in termos_vistos:
            termos.append(termo)
            termos_vistos.add(chave)

    print(
        f"Procurando imagens: {local} | {cidade} | {pais}"
    )
    print(f"Consultas planejadas: {len(termos)}")
    print(
        f"Critério: {MINIMO_RELEVANTES} comprovadas "
        f"e {MINIMO} imagens válidas."
    )

    candidatas = []
    vistos = set()

    def coletar(paginas, origem):
        novas = 0

        for pagina in paginas:
            titulo = str(
                pagina.get("title", "")
            ).strip()

            if not titulo or titulo in vistos:
                continue

            vistos.add(titulo)

            informacoes = pagina.get("imageinfo") or []

            if not informacoes:
                continue

            info = informacoes[0]
            meta = info.get("extmetadata") or {}

            try:
                largura = int(info.get("width", 0))
            except (TypeError, ValueError):
                largura = 0

            if largura < 800:
                continue

            licenca = campo(meta, "LicenseShortName")

            if not licenca_ok(licenca):
                continue

            categorias = " ".join(
                str(categoria.get("title", "")).replace(
                    "Category:", ""
                )
                for categoria in pagina.get("categories") or []
            )

            texto_foto = (
                titulo + " "
                + campo(meta, "ImageDescription") + " "
                + categorias
            )

            # As consultas específicas também servem para verificar
            # título, descrição e categorias da imagem. O termo raro
            # precisa aparecer no próprio material; a busca sozinha
            # nunca transforma uma imagem em comprovada.
            nivel, pontos, motivo = avaliar_relevancia(
                texto_foto,
                pagina,
                local,
                cidade,
                pais,
                termos,
                coord_pacote,
            )

            if nivel == 0:
                continue

            candidatas.append((
                nivel,
                pontos,
                titulo,
                info,
                meta,
                licenca,
                motivo,
            ))

            novas += 1

        print(
            f"Consulta: {origem} | "
            f"novas candidatas aproveitáveis: {novas}"
        )

    categorias = [
        f"Category:{local} ({cidade})",
        f"Category:{local}",
    ]

    if (
        "flannan" in local_norm
        or "eilean mor" in local_norm
    ):
        categorias.extend([
            "Category:Flannan Isles",
            "Category:Eilean Mor",
        ])

    for categoria in categorias:
        try:
            paginas = buscar_por_categoria(categoria)
            coletar(paginas, categoria)

        except Exception as erro:
            print(
                f"Categoria indisponível ({categoria}): {erro}"
            )

        time.sleep(
            ESPERA_ENTRE_BUSCAS + random.uniform(1, 3)
        )

    for indice, termo in enumerate(termos, start=1):
        try:
            paginas = buscar(termo)

            if paginas:
                coletar(paginas, termo)
            else:
                print(f"Sem resultados: {termo}")

        except Exception as erro:
            print(f"Busca falhou ({termo}): {erro}")

        if indice < len(termos):
            pausa = (
                ESPERA_ENTRE_BUSCAS
                + random.uniform(2, 6)
            )

            print(
                f"  Pausa de {pausa:.1f}s antes da próxima consulta."
            )

            time.sleep(pausa)

    candidatas.sort(
        key=lambda item: (
            -item[0],
            -item[1],
            item[2].casefold(),
        )
    )

    limpar_temporarios()
    TEMP.mkdir(parents=True, exist_ok=True)

    baixadas = 0
    comprovadas = 0
    hashes = set()
    creditos = []

    for (
        nivel,
        pontos,
        titulo,
        info,
        meta,
        licenca,
        motivo,
    ) in candidatas:

        if baixadas >= MAX_FOTOS:
            break

        if nivel == 1 and comprovadas >= MINIMO_RELEVANTES:
            continue

        url = info.get("thumburl") or info.get("url")

        if not url or not url.startswith("https://"):
            continue

        try:
            dados = requisitar(url, timeout=60)

            if (
                not dados
                or len(dados) > LIMITE_IMAGEM_BYTES
            ):
                print(
                    f"Imagem vazia ou grande demais: {titulo}"
                )
                continue

            marca = hashlib.sha256(dados).hexdigest()

            if marca in hashes:
                print(f"Imagem duplicada ignorada: {titulo}")
                continue

            try:
                with Image.open(io.BytesIO(dados)) as imagem:
                    imagem.verify()

                with Image.open(io.BytesIO(dados)) as imagem:
                    imagem = imagem.convert("RGB")

                    largura, altura = imagem.size

                    if largura < 800 or altura < 400:
                        continue

                    imagem_final = imagem.copy()

            except (
                UnidentifiedImageError,
                OSError,
                ValueError,
            ):
                print(
                    f"Arquivo não é imagem válida: {titulo}"
                )
                continue

            nome = f"foto_{baixadas + 1:02d}.jpg"

            imagem_final.save(
                TEMP / nome,
                format="JPEG",
                quality=90,
                optimize=True,
            )

            hashes.add(marca)
            baixadas += 1

            if nivel == 2:
                comprovadas += 1
                rotulo = "COMPROVADA"
            else:
                rotulo = "PROVÁVEL — revisar antes de usar"

            descricao = campo(meta, "ImageDescription")
            autor = campo(meta, "Artist")
            url_licenca = campo(meta, "LicenseUrl")

            pagina_original = info.get(
                "descriptionurl",
                "não informado",
            )

            creditos.append(
                f"{nome} | {titulo} | "
                f"Relação: {rotulo} — {motivo} | "
                f"Classificação: "
                f"{classificar(titulo + ' ' + descricao)} | "
                f"Autor: {autor[:200]} | "
                f"Licença: {licenca} | "
                f"Link da licença: {url_licenca} | "
                f"Página original: {pagina_original}"
            )

            print(
                f"Imagem {baixadas}: {titulo} "
                f"| nível {nivel} | {motivo} | {licenca}"
            )

        except Exception as erro:
            print(
                f"Download falhou ({titulo}): {erro}"
            )
            continue

    print(
        f"Total baixado: {baixadas} | "
        f"comprovadas: {comprovadas}"
    )

    if comprovadas < MINIMO_RELEVANTES:
        limpar_temporarios()

        bloquear(
            f"Material sem prova suficiente: apenas "
            f"{comprovadas} imagem(ns) comprovadas para "
            f"{local}, {cidade}, {pais}. "
            f"O mínimo é {MINIMO_RELEVANTES}. "
            "As imagens antigas foram preservadas."
        )

    if baixadas < MINIMO:
        limpar_temporarios()

        bloquear(
            f"Foram encontradas apenas {baixadas} imagens "
            f"válidas. O mínimo é {MINIMO}. "
            "As imagens antigas foram preservadas."
        )

    (TEMP / "creditos.txt").write_text(
        "\n".join(creditos) + "\n",
        encoding="utf-8",
    )

    try:
        substituir_pasta_com_seguranca()

    except Exception as erro:
        limpar_temporarios()

        bloquear(
            "Não foi possível substituir a pasta de mídia "
            "com segurança: " + str(erro)
        )

    sentinela = SAIDA / "SEM_MIDIA_REAL.txt"

    if sentinela.exists():
        sentinela.unlink()

    print(f"Mídia aprovada e salva em: {PASTA}")
    print(
        f"Imagens: {baixadas} | "
        f"comprovadas: {comprovadas}"
    )


if __name__ == "__main__":
    main()
