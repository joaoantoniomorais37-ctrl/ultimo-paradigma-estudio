#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ÚLTIMO PARADIGMA — MONTADOR DE DOCUMENTÁRIOS

Entradas:
  saida/pacote.txt
  saida/midia/foto_XX.jpg
  saida/midia/creditos.txt

Saídas:
  saida/video.mp4
  saida/capa.jpg
  saida/abertura.jpg
  saida/legendas.srt
  saida/qualidade.txt
"""

import glob
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont


# ============================================================
# CONFIGURAÇÕES
# ============================================================

RAIZ = Path(__file__).resolve().parent
SAIDA = RAIZ / "saida"
PASTA_MIDIA = SAIDA / "midia"
PASTA_SATELITE = SAIDA / "satelite"
PASTA_VOZ = RAIZ / "voz"
PASTA_TEMP = SAIDA / "temporarios"

CABECALHO = {
    "User-Agent": "UltimoParadigmaEstudio/4.0 (documentario)"
}

VOZ_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
    "pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx"
)

NOMINATIM = "https://nominatim.openstreetmap.org/search"

ESRI_TILE = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/"
    "World_Imagery/MapServer/tile/{z}/{y}/{x}"
)

LARGURA = 1280
ALTURA = 720
FPS = 30

INTRO = 6.0
DUR_SATELITE = 14.0
CORTE_MIN = 7.0
CORTE_MAX = 14.0
MAX_REUSO = 4
TRANSICAO = 0.6

CRF_VIDEO = "19"
PRESET_VIDEO = "medium"
BITRATE_AUDIO = "192k"

TENTATIVAS_REDE = 4


# ============================================================
# REDE
# ============================================================

def requisitar(url, timeout=60):
    ultimo_erro = None

    for tentativa in range(1, TENTATIVAS_REDE + 1):
        req = urllib.request.Request(
            url,
            headers=CABECALHO,
        )

        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()

        except urllib.error.HTTPError as erro:
            ultimo_erro = erro

            if erro.code not in (408, 425, 429, 500, 502, 503, 504):
                raise

            if tentativa < TENTATIVAS_REDE:
                espera = min(6 * tentativa, 40)

                retry = erro.headers.get("Retry-After")
                if retry:
                    try:
                        espera = max(
                            espera,
                            min(float(retry), 90),
                        )
                    except (TypeError, ValueError):
                        pass

                espera += random.uniform(0.3, 1.2)
                print(f"  Nova tentativa de rede em {espera:.1f}s.")
                time.sleep(espera)

        except (
            urllib.error.URLError,
            TimeoutError,
            ConnectionError,
        ) as erro:
            ultimo_erro = erro

            if tentativa < TENTATIVAS_REDE:
                espera = 5 * tentativa + random.uniform(0.2, 1.0)
                time.sleep(espera)

    raise RuntimeError(
        f"Falha de rede após {TENTATIVAS_REDE} tentativas: {ultimo_erro}"
    )


# ============================================================
# PACOTE
# ============================================================

def secao(texto, inicio):
    m = re.search(
        inicio + r"[^\n]*:?\s*\n(.*?)(?=\n[A-ZÁÉÍÓÚÂÊÔÃÕÇ]"
        r"[A-ZÁÉÍÓÚÂÊÔÃÕÇ ]{3,}[^\n]*:|\Z)",
        texto,
        re.S | re.I,
    )
    return m.group(1).strip() if m else ""


def primeira_linha(texto, inicio):
    valor = (secao(texto, inicio).splitlines() or [""])[0]
    return re.sub(r"^[^:]{0,30}:\s*", "", valor).strip()


def bloquear(motivo):
    SAIDA.mkdir(parents=True, exist_ok=True)

    (SAIDA / "BLOQUEIO.txt").write_text(
        motivo + "\n",
        encoding="utf-8",
    )

    raise SystemExit("BLOQUEADO: " + motivo)


# ============================================================
# PRONÚNCIA
# ============================================================

TROCAS = [
    (r"\bciencia(s)?\b", r"ciência\1"),
    (r"\bseguranca\b", "segurança"),
    (r"\brazao\b", "razão"),
    (r"\bfisica\b", "física"),
    (r"\blogica\b", "lógica"),
    (r"\bcameras\b", "câmeras"),
    (r"\bcamera\b", "câmera"),
    (r"\bultimo\b", "último"),
    (r"\bultima\b", "última"),
    (r"\banalise\b", "análise"),
    (r"\bnao\b", "não"),
    (r"\bsao\b", "são"),
    (r"\bestao\b", "estão"),
    (r"\btambem\b", "também"),
    (r"\balguem\b", "alguém"),
    (r"\bninguem\b", "ninguém"),
    (r"\bate\b", "até"),
    (r"\bhistoria\b", "história"),
    (r"\bmemoria\b", "memória"),
    (r"\bpolicia\b", "polícia"),
    (r"\bnoticia\b", "notícia"),
    (r"\binicio\b", "início"),
    (r"\bpredio\b", "prédio"),
    (r"\bvitima(s)?\b", r"vítima\1"),
    (r"\bunico\b", "único"),
    (r"\bunica\b", "única"),
    (r"\bpublico\b", "público"),
    (r"\bseculo\b", "século"),
    (r"\bdecada\b", "década"),
    (r"\bepoca\b", "época"),
    (r"\barea\b", "área"),
    (r"\bagua\b", "água"),
    (r"\bpossivel\b", "possível"),
    (r"\bimpossivel\b", "impossível"),
    (r"\bprovavel\b", "provável"),
    (r"\bresponsavel\b", "responsável"),
    (r"\bmisterio(s)?\b", r"mistério\1"),
    (r"\bsilencio\b", "silêncio"),
    (r"\bpadrao\b", "padrão"),
    (r"\bfenomeno(s)?\b", r"fenômeno\1"),
    (r"\btecnica\b", "técnica"),
    (r"\bquestao\b", "questão"),
    (r"\bacoes\b", "ações"),
    (r"\bacao\b", "ação"),
    (r"\binformacao\b", "informação"),
    (r"\binformacoes\b", "informações"),
]


def corrigir(texto):
    for padrao, troca in TROCAS:
        texto = re.sub(padrao, troca, texto, flags=re.I)
    return texto


# ============================================================
# UTILIDADES
# ============================================================

def executar(comando, descricao):
    print(descricao)

    processo = subprocess.run(
        comando,
        capture_output=True,
        text=True,
    )

    if processo.returncode != 0:
        detalhe = (processo.stderr or processo.stdout or "")[-6000:]
        raise RuntimeError(f"{descricao} falhou:\n{detalhe}")

    return processo


def verificar_programas():
    for programa in ("ffmpeg", "ffprobe", "piper"):
        if shutil.which(programa) is None:
            bloquear(
                f"Programa obrigatório não encontrado: {programa}"
            )


def fonte_imagem(tamanho):
    caminhos = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]

    for caminho in caminhos:
        if os.path.exists(caminho):
            return ImageFont.truetype(caminho, tamanho)

    return ImageFont.load_default()


def duracao_audio(caminho):
    resultado = subprocess.check_output([
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "csv=p=0",
        str(caminho),
    ]).decode().strip()

    valor = float(resultado)

    if valor <= 0:
        raise RuntimeError(f"Áudio com duração inválida: {caminho}")

    return valor


def tempo_srt(segundos):
    ms = int(round(segundos * 1000))

    horas, ms = divmod(ms, 3600000)
    minutos, ms = divmod(ms, 60000)
    segundos, ms = divmod(ms, 1000)

    return (
        f"{horas:02d}:{minutos:02d}:"
        f"{segundos:02d},{ms:03d}"
    )


def quebrar(texto, limite):
    linhas = []
    atual = ""

    for palavra in str(texto).split():
        if len(atual + " " + palavra) > limite and atual:
            linhas.append(atual)
            atual = palavra
        else:
            atual = (atual + " " + palavra).strip()

    if atual:
        linhas.append(atual)

    return linhas


def preparar_imagem(caminho, largura, altura, brilho, foco=0.5):
    with Image.open(caminho) as original:
        img = original.convert("RGB")

    escala = max(
        largura / img.width,
        altura / img.height,
    )

    img = img.resize((
        int(img.width * escala) + 1,
        int(img.height * escala) + 1,
    ))

    x = int((img.width - largura) * foco)
    x = max(0, min(x, img.width - largura))
    y = (img.height - altura) // 2

    img = img.crop((
        x,
        y,
        x + largura,
        y + altura,
    ))

    return ImageEnhance.Brightness(img).enhance(brilho)


# ============================================================
# CONFERÊNCIA GEOGRÁFICA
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


def conferir_lugar(local, cidade, pais, lat, lon):
    consultas = [
        ", ".join(p for p in [local, cidade, pais] if p),
        ", ".join(p for p in [local, pais] if p),
    ]

    if "flannan" in local.lower() or "eilean" in local.lower():
        consultas.extend([
            "Flannan Isles Lighthouse, Scotland",
            "Flannan Isles Lighthouse, Outer Hebrides, Scotland",
        ])

    resultados_validos = []

    for consulta in dict.fromkeys(consultas):
        parametros = urllib.parse.urlencode({
            "q": consulta,
            "format": "json",
            "limit": "5",
            "addressdetails": "1",
        })

        url = f"{NOMINATIM}?{parametros}"

        try:
            dados = json.loads(
                requisitar(url, timeout=35).decode("utf-8")
            )

        except Exception as erro:
            print(f"Consulta de mapa falhou ({consulta}): {erro}")
            time.sleep(1.2)
            continue

        for achado in dados or []:
            try:
                km = distancia_km(
                    lat,
                    lon,
                    float(achado["lat"]),
                    float(achado["lon"]),
                )

                resultados_validos.append((
                    km,
                    achado.get("display_name", consulta),
                ))

            except (KeyError, TypeError, ValueError):
                continue

        if resultados_validos and min(
            item[0] for item in resultados_validos
        ) <= 30:
            break

        time.sleep(1.2)

    # Exceção geográfica controlada para o Riverside Hospital.
    # O local histórico pode não estar indexado no OpenStreetMap.
    # A coordenada ainda precisa estar a até 30 km da referência.
    def normalizar(valor):
        return re.sub(
            r"[^a-z0-9]+",
            " ",
            str(valor or "").lower(),
        ).strip()

    local_norm = normalizar(local)
    cidade_norm = normalizar(cidade)
    pais_norm = normalizar(pais)

    eh_riverside_historico = (
        "riverside hospital" in local_norm
        and "north brother island" in local_norm
        and (
            "new york" in cidade_norm
            or "nova york" in cidade_norm
        )
        and any(
            termo in pais_norm
            for termo in (
                "united states",
                "estados unidos",
                "eua",
                "us",
            )
        )
    )

    if eh_riverside_historico:
        distancia_referencia = distancia_km(
            lat,
            lon,
            40.801483,
            -73.898125,
        )

        if distancia_referencia <= 30:
            return (
                distancia_referencia,
                "Riverside Hospital (local histórico), "
                "North Brother Island, New York",
            )

    if not resultados_validos:
        bloquear(
            f"Lugar não encontrado no mapa: {local}, {cidade}, {pais}"
        )

    km, nome = min(
        resultados_validos,
        key=lambda item: item[0],
    )

    if km > 30:
        bloquear(
            f"Coordenada a {km:.1f} km do local procurado. "
            f"Resultado do mapa: {nome}"
        )

    return km, nome


# ============================================================
# SATÉLITE
# ============================================================

def tile_xy(lat, lon, zoom):
    lat = max(-85.0511, min(85.0511, lat))
    n = 2 ** zoom

    x = int((lon + 180.0) / 360.0 * n)

    lat_rad = math.radians(lat)

    y = int(
        (
            1.0
            - math.log(
                math.tan(lat_rad) + 1 / math.cos(lat_rad)
            ) / math.pi
        ) / 2.0 * n
    )

    return x, y


def baixar_tile(zoom, x, y):
    url = ESRI_TILE.format(
        z=zoom,
        x=x,
        y=y,
    )

    return requisitar(url, timeout=45)


def montar_mosaico(lat, lon, zoom, grade=3):
    centro_x, centro_y = tile_xy(lat, lon, zoom)

    tamanho = 256

    mosaico = Image.new(
        "RGB",
        (grade * tamanho, grade * tamanho),
        (0, 0, 0),
    )

    meio = grade // 2

    for dy in range(-meio, grade - meio):
        for dx in range(-meio, grade - meio):
            dados = baixar_tile(
                zoom,
                centro_x + dx,
                centro_y + dy,
            )

            with Image.open(io.BytesIO(dados)) as original:
                tile = original.convert("RGB")

            mosaico.paste(
                tile,
                (
                    (dx + meio) * tamanho,
                    (dy + meio) * tamanho,
                ),
            )

    return mosaico


def desenhar_pino(img):
    desenho = ImageDraw.Draw(img, "RGBA")

    cx = img.width // 2
    cy = img.height // 2

    desenho.ellipse(
        [cx - 150, cy - 150, cx + 150, cy + 150],
        outline=(255, 210, 40, 180),
        width=5,
    )

    desenho.ellipse(
        [cx - 90, cy - 90, cx + 90, cy + 90],
        outline=(255, 210, 40, 220),
        width=5,
    )

    desenho.ellipse(
        [cx - 14, cy - 14, cx + 14, cy + 14],
        fill=(255, 60, 40, 255),
        outline=(255, 255, 255, 255),
        width=4,
    )

    return img


def gerar_descida_satelite(lat, lon, local, cidade):
    PASTA_SATELITE.mkdir(
        parents=True,
        exist_ok=True,
    )

    arquivos = []

    for indice, zoom in enumerate([5, 9, 13, 16], start=1):
        mosaico = montar_mosaico(
            lat,
            lon,
            zoom,
            grade=3,
        )

        if zoom == 16:
            mosaico = desenhar_pino(mosaico)
            desenho = ImageDraw.Draw(mosaico)

            texto = (
                f"{local} - {cidade} | "
                f"{lat:.5f}, {lon:.5f}"
            )

            desenho.rectangle(
                [
                    20,
                    mosaico.height - 70,
                    mosaico.width - 20,
                    mosaico.height - 18,
                ],
                fill=(0, 0, 0, 220),
            )

            desenho.text(
                (36, mosaico.height - 58),
                texto,
                font=fonte_imagem(25),
                fill=(255, 255, 255),
            )

            desenho.text(
                (25, 25),
                "Imagem: Esri World Imagery",
                font=fonte_imagem(22),
                fill=(255, 255, 255),
                stroke_width=2,
                stroke_fill=(0, 0, 0),
            )

        caminho = PASTA_SATELITE / f"zoom_{indice:02d}.jpg"

        mosaico.save(
            caminho,
            quality=92,
            optimize=True,
        )

        arquivos.append(caminho)

    return arquivos


# ============================================================
# NARRAÇÃO PIPER
# ============================================================

def baixar_voz():
    PASTA_VOZ.mkdir(
        parents=True,
        exist_ok=True,
    )

    modelo = PASTA_VOZ / "pt_BR-faber-medium.onnx"
    configuracao = PASTA_VOZ / "pt_BR-faber-medium.onnx.json"

    arquivos = [
        (modelo, VOZ_URL),
        (configuracao, VOZ_URL + ".json"),
    ]

    for destino, url in arquivos:
        if destino.exists() and destino.stat().st_size > 1000:
            continue

        temporario = destino.with_suffix(
            destino.suffix + ".tmp"
        )

        temporario.unlink(missing_ok=True)

        dados = requisitar(
            url,
            timeout=300,
        )

        if len(dados) < 1000:
            raise RuntimeError(
                f"Arquivo de voz incompleto: {destino.name}"
            )

        temporario.write_bytes(dados)
        os.replace(temporario, destino)

    return modelo


def caminho_temporario(caminho):
    return caminho.with_name(
        caminho.stem + ".tmp" + caminho.suffix
    )


def narrar(texto, destino, rotulo):
    modelo = baixar_voz()

    PASTA_TEMP.mkdir(
        parents=True,
        exist_ok=True,
    )

    frases = [
        frase.strip()
        for frase in re.split(r"(?<=[.!?])\s+", texto)
        if len(frase.strip()) > 1
    ]

    if not frases:
        bloquear(
            f"Não existe texto para narrar: {rotulo}"
        )

    pedacos = []
    tempos = []

    for indice, frase in enumerate(frases):
        pedaco = PASTA_TEMP / (
            f"pedaco_{rotulo}_{indice:04d}.wav"
        )

        processo = subprocess.run(
            [
                "piper",
                "--model", str(modelo),
                "--length-scale", "1.02",
                "--noise-scale", "0.45",
                "--noise-w", "0.55",
                "--sentence-silence", "0.30",
                "--output_file", str(pedaco),
            ],
            input=corrigir(frase).encode("utf-8"),
            capture_output=True,
        )

        if processo.returncode != 0:
            erro = processo.stderr.decode(
                errors="replace"
            )[-2000:]

            raise RuntimeError(
                f"Falha ao gerar voz: {erro}"
            )

        if not pedaco.exists() or pedaco.stat().st_size < 100:
            raise RuntimeError(
                f"Piper gerou áudio vazio na frase {indice + 1}."
            )

        pedacos.append(pedaco)

        tempos.append((
            frase,
            duracao_audio(pedaco),
        ))

    lista = PASTA_TEMP / f"lista_{rotulo}.txt"

    linhas = []

    for pedaco in pedacos:
        caminho_lista = str(
            pedaco.resolve()
        ).replace("'", "'\\''")

        linhas.append(
            f"file '{caminho_lista}'\n"
        )

    lista.write_text(
        "".join(linhas),
        encoding="utf-8",
    )

    destino = Path(destino)
    temporario_final = caminho_temporario(destino)

    temporario_final.unlink(missing_ok=True)

    executar(
        [
            "ffmpeg",
            "-y",
            "-nostdin",
            "-f", "concat",
            "-safe", "0",
            "-i", str(lista),
            "-c:a", "pcm_s16le",
            str(temporario_final),
        ],
        f"Juntando narração {rotulo}",
    )

    if (
        not temporario_final.exists()
        or temporario_final.stat().st_size < 1000
    ):
        raise RuntimeError(
            f"Áudio final da narração está vazio: {rotulo}"
        )

    os.replace(
        temporario_final,
        destino,
    )

    for pedaco in pedacos:
        pedaco.unlink(missing_ok=True)

    lista.unlink(missing_ok=True)

    print(
        f"Narração pronta: {rotulo} "
        f"({len(frases)} frases)"
    )

    return tempos


# ============================================================
# FOTOS E PLANEJAMENTO
# ============================================================

def carregar_fotos_validas():
    fotos = [
        Path(caminho)
        for caminho in sorted(
            glob.glob(str(PASTA_MIDIA / "foto_*.jpg"))
        )
    ]

    if not fotos:
        bloquear(
            "Nenhuma foto encontrada em saida/midia."
        )

    creditos = PASTA_MIDIA / "creditos.txt"

    if creditos.exists():
        provaveis = set()

        for linha in creditos.read_text(
            encoding="utf-8"
        ).splitlines():
            if "PROVÁVEL" in linha.upper() or "PROVAVEL" in linha.upper():
                provaveis.add(
                    linha.split("|")[0].strip()
                )

        antes = len(fotos)

        fotos = [
            foto
            for foto in fotos
            if foto.name not in provaveis
        ]

        print(
            f"Fotos prováveis ignoradas: {antes - len(fotos)}"
        )

    if not fotos:
        bloquear(
            "Todas as imagens foram classificadas como prováveis."
        )

    return fotos


def planejar_segmentos(fotos, duracao_narracao):
    segmentos = []
    uso = Counter()

    restante = duracao_narracao
    indice = 0

    while restante > 0.5:
        disponiveis = [
            foto
            for foto in fotos
            if uso[foto] < MAX_REUSO
        ]

        if not disponiveis:
            raise RuntimeError(
                "Não existem fotos suficientes para cobrir "
                "a narração sem ultrapassar o limite de reutilização."
            )

        ordenadas = sorted(
            disponiveis,
            key=lambda foto: (
                uso[foto],
                fotos.index(foto),
            ),
        )

        foto = ordenadas[0]

        duracao = min(
            CORTE_MAX,
            restante,
        )

        if (
            restante - duracao < CORTE_MIN
            and restante > duracao
        ):
            duracao = restante

        duracao = max(
            0.5,
            min(duracao, restante),
        )

        foco = [
            0.5,
            0.2,
            0.8,
            0.35,
            0.65,
        ][indice % 5]

        segmentos.append((
            foto,
            duracao,
            foco,
        ))

        uso[foto] += 1
        restante -= duracao
        indice += 1

    return segmentos, uso


# ============================================================
# CAPA E ABERTURA
# ============================================================

def gerar_capa(fotos, titulo, capa_texto):
    img = preparar_imagem(
        fotos[-1],
        LARGURA,
        ALTURA,
        0.52,
    )

    desenho = ImageDraw.Draw(img)

    linhas = quebrar(capa_texto, 18)
    y = ALTURA - 90 - len(linhas) * 100

    for linha in linhas:
        desenho.text(
            (64, y),
            linha,
            font=fonte_imagem(86),
            fill=(255, 210, 40),
            stroke_width=4,
            stroke_fill=(0, 0, 0),
        )

        y += 100

    desenho.text(
        (64, 44),
        "ÚLTIMO PARADIGMA",
        font=fonte_imagem(38),
        fill=(255, 255, 255),
        stroke_width=2,
        stroke_fill=(0, 0, 0),
    )

    img.save(
        SAIDA / "capa.jpg",
        quality=94,
        optimize=True,
    )

    img = preparar_imagem(
        fotos[0],
        LARGURA,
        ALTURA,
        0.34,
    )

    desenho = ImageDraw.Draw(img)

    desenho.text(
        (LARGURA // 2, 280),
        "ÚLTIMO PARADIGMA",
        font=fonte_imagem(76),
        fill=(255, 210, 40),
        stroke_width=3,
        stroke_fill=(0, 0, 0),
        anchor="mm",
    )

    desenho.line(
        [
            (LARGURA // 2 - 330, 355),
            (LARGURA // 2 + 330, 355),
        ],
        fill=(255, 210, 40),
        width=4,
    )

    y = 430

    for linha in quebrar(titulo.upper(), 34)[:3]:
        desenho.text(
            (LARGURA // 2, y),
            linha,
            font=fonte_imagem(52),
            fill=(255, 255, 255),
            stroke_width=3,
            stroke_fill=(0, 0, 0),
            anchor="mm",
        )

        y += 75

    img.save(
        SAIDA / "abertura.jpg",
        quality=94,
        optimize=True,
    )


# ============================================================
# LEGENDAS
# ============================================================

def gerar_legendas(tempos_cold, tempos_corpo, inicio_corpo):
    relogio = 0.0
    numero = 0
    linhas_srt = []

    blocos = [
        (tempos_cold, 0.0),
        (tempos_corpo, inicio_corpo),
    ]

    for tempos, inicio in blocos:
        relogio = inicio

        for frase, duracao in tempos:
            partes = quebrar(
                corrigir(frase),
                52,
            )

            passo = duracao / max(1, len(partes))

            for parte in partes:
                numero += 1

                linhas_srt.append((
                    numero,
                    relogio,
                    relogio + passo,
                    parte,
                ))

                relogio += passo

    destino = SAIDA / "legendas.srt"

    with destino.open(
        "w",
        encoding="utf-8",
    ) as arquivo:
        for numero, inicio, fim, texto in linhas_srt:
            arquivo.write(
                f"{numero}\n"
                f"{tempo_srt(inicio)} --> {tempo_srt(fim)}\n"
                f"{texto}\n\n"
            )

    return destino


# ============================================================
# FILTROS FFMPEG
# ============================================================

def escapar_filtro(texto):
    return (
        str(texto)
        .replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace(",", "\\,")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def montar_video(
    segmentos,
    total,
    inicio_corpo,
    total_cold,
    titulo,
    identificacao,
    legenda,
):
    if not segmentos:
        raise RuntimeError(
            "Não existem segmentos para montar o vídeo."
        )

    entradas = []
    filtros = []

    for indice, (arquivo, duracao, foco, tipo) in enumerate(segmentos):
        entradas.extend([
            "-loop", "1",
            "-t", f"{duracao:.3f}",
            "-i", str(arquivo),
        ])

        if tipo == "satelite":
            zoom = "zoompan=z='min(zoom+0.0006,1.08)'"

        elif indice % 2 == 1:
            zoom = "zoompan=z='min(zoom+0.0009,1.14)'"

        elif tipo == "foto":
            zoom = (
                "zoompan=z="
                "'if(eq(on,1),1.12,max(zoom-0.0007,1.0))'"
            )

        else:
            zoom = "zoompan=z='min(zoom+0.0010,1.16)'"

        quadros = max(
            1,
            int(round(duracao * FPS)),
        )

        filtros.append(
            f"[{indice}:v]"
            "scale=1600:900:force_original_aspect_ratio=increase,"
            "crop=1600:900,"
            "format=rgb24,"
            f"{zoom}:d={quadros}:"
            "x='iw/2-(iw/zoom/2)':"
            "y='ih/2-(ih/zoom/2)':"
            f"s={LARGURA}x{ALTURA}:fps={FPS},"
            "eq=contrast=1.07:saturation=0.80,"
            "colorbalance=rs=-0.03:bs=0.05:rh=0.04:bh=-0.03,"
            "format=yuv420p,setsar=1"
            f"[v{indice}]"
        )

    atual = "v0"
    acumulado = segmentos[0][1]

    for indice in range(1, len(segmentos)):
        deslocamento = acumulado - TRANSICAO

        filtros.append(
            f"[{atual}][v{indice}]"
            "xfade=transition=fade:"
            f"duration={TRANSICAO}:"
            f"offset={deslocamento:.3f}"
            f"[x{indice}]"
        )

        acumulado += (
            segmentos[indice][1] - TRANSICAO
        )

        atual = f"x{indice}"

    fonte = (
        "/usr/share/fonts/truetype/dejavu/"
        "DejaVuSans-Bold.ttf"
    )

    fonte_parametro = ""

    if os.path.exists(fonte):
        fonte_parametro = (
            f"fontfile='{escapar_filtro(fonte)}':"
        )

    titulo_filtro = escapar_filtro(
        titulo.replace("'", "")[:65]
    )

    identificacao_filtro = escapar_filtro(
        identificacao.replace("'", "")[:100]
    )

    legenda_filtro = escapar_filtro(
        str(Path(legenda).resolve())
    )

    filtros.append(
        f"[{atual}]"
        "noise=alls=3:allf=t,"
        "vignette=angle=PI/4.2,"
        "drawbox=x=0:y=0:w=iw:h=52:color=black@0.72:t=fill,"
        "drawbox=x=0:y=ih-52:w=iw:h=52:color=black@0.72:t=fill,"
        f"drawtext={fonte_parametro}"
        f"text='{titulo_filtro}':"
        "fontsize=23:fontcolor=white:"
        "borderw=2:bordercolor=black:"
        "x=42:y=15,"
        f"drawtext={fonte_parametro}"
        f"text='{identificacao_filtro}':"
        "fontsize=19:fontcolor=0xFFD200:"
        "borderw=2:bordercolor=black:"
        "x=42:y=h-82,"
        f"subtitles=filename='{legenda_filtro}':"
        "force_style="
        "'FontName=DejaVu Sans,FontSize=20,Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "Outline=2,Alignment=2,MarginV=70',"
        "fade=t=in:st=0:d=0.8,"
        f"fade=t=out:st={max(0, total - 1.5):.3f}:d=1.2"
        "[video_final]"
    )

    quantidade_imagens = len(segmentos)

    indice_corpo = quantidade_imagens

    entradas.extend([
        "-i",
        str(SAIDA / "narracao_corpo.wav"),
    ])

    indice_drone1 = quantidade_imagens + 1

    entradas.extend([
        "-f", "lavfi",
        "-t", f"{total:.3f}",
        "-i", "sine=frequency=55",
    ])

    indice_drone2 = quantidade_imagens + 2

    entradas.extend([
        "-f", "lavfi",
        "-t", f"{total:.3f}",
        "-i", "sine=frequency=82.41",
    ])

    indice_vento = quantidade_imagens + 3

    entradas.extend([
        "-f", "lavfi",
        "-t", f"{total:.3f}",
        "-i", f"anoisesrc=d={total:.3f}:c=white:r=1200:a=0.25",
    ])

    indice_piano = quantidade_imagens + 4

    entradas.extend([
        "-f", "lavfi",
        "-t", f"{total:.3f}",
        "-i", "sine=frequency=220",
    ])

    filtros.append(
        f"[{indice_corpo}:a]"
        f"adelay={int(inicio_corpo * 1000)}|"
        f"{int(inicio_corpo * 1000)},"
        "volume=1.0[vozcorpo]"
    )

    fontes_audio = ["[vozcorpo]"]

    tem_cold = (
        (SAIDA / "narracao_cold.wav").exists()
        and total_cold > 0.1
    )

    if tem_cold:
        indice_cold = quantidade_imagens + 5

        entradas.extend([
            "-i",
            str(SAIDA / "narracao_cold.wav"),
        ])

        filtros.append(
            f"[{indice_cold}:a]"
            "volume=1.0[vozcold]"
        )

        fontes_audio.append("[vozcold]")

    filtros.extend([
        f"[{indice_drone1}:a]volume=0.025,lowpass=f=180[drone1]",
        f"[{indice_drone2}:a]volume=0.012,lowpass=f=180[drone2]",
        (
            f"[{indice_vento}:a]"
            "volume=0.025,lowpass=f=500,"
            "afade=t=in:st=0:d=2,"
            f"afade=t=out:st={max(0, total - 3):.3f}:d=3"
            "[vento]"
        ),
        (
            f"[{indice_piano}:a]"
            "volume=0.008,"
            "afade=t=in:st=0:d=3,"
            f"afade=t=out:st={max(0, total - 4):.3f}:d=4"
            "[piano]"
        ),
    ])

    fontes_audio.extend([
        "[drone1]",
        "[drone2]",
        "[vento]",
        "[piano]",
    ])

    if tem_cold:
        filtros.append(
            f"[{indice_drone1}:a]"
            "volume=0.16,"
            "tremolo=f=1.1:d=0.85,"
            "lowpass=f=300,"
            f"atrim=duration={total_cold:.3f}"
            "[batimento]"
        )

        fontes_audio.append("[batimento]")

    filtros.append(
        "".join(fontes_audio)
        + f"amix=inputs={len(fontes_audio)}:"
        "duration=longest:"
        "dropout_transition=0,"
        "loudnorm=I=-16:TP=-1.5:LRA=11,"
        "alimiter=limit=0.95[audio_final]"
    )

    comando = [
        "ffmpeg",
        "-y",
        "-nostdin",
        *entradas,
        "-filter_complex",
        ";".join(filtros),
        "-map", "[video_final]",
        "-map", "[audio_final]",
        "-c:v", "libx264",
        "-preset", PRESET_VIDEO,
        "-crf", CRF_VIDEO,
        "-pix_fmt", "yuv420p",
        "-r", str(FPS),
        "-profile:v", "high",
        "-level:v", "4.0",
        "-c:a", "aac",
        "-b:a", BITRATE_AUDIO,
        "-ar", "48000",
        "-movflags", "+faststart",
        "-t", f"{total:.3f}",
        str(SAIDA / "video.mp4"),
    ]

    executar(
        comando,
        "Renderizando documentário em HD 720p",
    )


# ============================================================
# CONFERÊNCIA TÉCNICA
# ============================================================

def conferir_video(caminho):
    resultado = subprocess.check_output([
        "ffprobe",
        "-v", "error",
        "-show_entries",
        "format=duration,size:"
        "stream=codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json",
        str(caminho),
    ]).decode("utf-8")

    dados = json.loads(resultado)

    streams = dados.get("streams", [])
    formato = dados.get("format", {})

    video = next(
        (
            stream for stream in streams
            if stream.get("codec_type") == "video"
        ),
        None,
    )

    audio = next(
        (
            stream for stream in streams
            if stream.get("codec_type") == "audio"
        ),
        None,
    )

    if not video:
        bloquear("O MP4 não possui faixa de vídeo válida.")

    if not audio:
        bloquear("O MP4 não possui faixa de áudio válida.")

    largura = int(video.get("width", 0))
    altura = int(video.get("height", 0))

    if (largura, altura) != (LARGURA, ALTURA):
        bloquear(
            f"Resolução incorreta: {largura}x{altura}. "
            f"Esperado: {LARGURA}x{ALTURA}."
        )

    if video.get("codec_name") != "h264":
        bloquear("Codec de vídeo inesperado. Esperado: H.264.")

    if audio.get("codec_name") != "aac":
        bloquear("Codec de áudio inesperado. Esperado: AAC.")

    duracao = float(formato.get("duration", 0))
    tamanho = int(formato.get("size", 0))

    if duracao < 30:
        bloquear("Vídeo final muito curto ou incompleto.")

    if tamanho < 100000:
        bloquear("Arquivo final muito pequeno.")

    return {
        "largura": largura,
        "altura": altura,
        "fps": video.get("r_frame_rate", "não informado"),
        "codec_video": video.get("codec_name"),
        "codec_audio": audio.get("codec_name"),
        "duracao": duracao,
        "tamanho": tamanho,
    }


# ============================================================
# PRINCIPAL
# ============================================================

def main():
    SAIDA.mkdir(
        parents=True,
        exist_ok=True,
    )

    verificar_programas()

    if (SAIDA / "SEM_MIDIA_REAL.txt").exists():
        raise SystemExit(
            "Mídia real insuficiente. "
            "Confira saida/SEM_MIDIA_REAL.txt."
        )

    pacote_path = SAIDA / "pacote.txt"

    if not pacote_path.exists():
        bloquear(
            "Pacote não encontrado. Execute estudio.py primeiro."
        )

    pacote = pacote_path.read_text(
        encoding="utf-8",
    )

    fotos = carregar_fotos_validas()

    titulo = (
        primeira_linha(pacote, "TITULO")
        or "ÚLTIMO PARADIGMA"
    )

    texto_capa = (
        primeira_linha(pacote, "TEXTO DA CAPA")
        or titulo
    ).upper()[:60]

    local = primeira_linha(pacote, "LOCAL")
    cidade = primeira_linha(pacote, "CIDADE")

    pais = (
        primeira_linha(pacote, "PAIS")
        or primeira_linha(pacote, "PAÍS")
    )

    data = primeira_linha(pacote, "DATA")

    cold_open = secao(
        pacote,
        "COLD OPEN",
    )

    roteiro = secao(
        pacote,
        "ROTEIRO DA NARRACAO",
    )

    if not roteiro.strip():
        bloquear("Roteiro da narração não encontrado.")

    coordenadas = primeira_linha(
        pacote,
        "COORDENADAS",
    )

    try:
        latitude_txt, longitude_txt = [
            parte.strip()
            for parte in coordenadas.split(",")[:2]
        ]

        latitude = float(latitude_txt)
        longitude = float(longitude_txt)

    except (ValueError, TypeError):
        bloquear("Coordenadas inválidas no pacote.")

    if not (
        -90 <= latitude <= 90
        and -180 <= longitude <= 180
    ):
        bloquear("Coordenadas fora dos limites geográficos.")

    print("Conferindo o local no mapa...")

    km, lugar_mapa = conferir_lugar(
        local,
        cidade,
        pais,
        latitude,
        longitude,
    )

    print(
        f"Local conferido: {km:.1f} km — {lugar_mapa}"
    )

    roteiro_limpo = re.sub(
        r"\s+",
        " ",
        re.sub(r"\[[^\]]*\]", "", roteiro),
    ).strip()

    caminho_corpo = SAIDA / "narracao_corpo.wav"
    caminho_cold = SAIDA / "narracao_cold.wav"

    tempos_corpo = narrar(
        roteiro_limpo,
        caminho_corpo,
        "corpo",
    )

    tempos_cold = []

    if cold_open.strip():
        tempos_cold = narrar(
            re.sub(r"\s+", " ", cold_open).strip(),
            caminho_cold,
            "cold",
        )
    else:
        caminho_cold.unlink(missing_ok=True)

    total_cold = (
        duracao_audio(caminho_cold)
        if tempos_cold
        else 0.0
    )

    total_corpo = duracao_audio(caminho_corpo)

    inicio_corpo = (
        total_cold
        + INTRO
        + DUR_SATELITE
    )

    print(
        f"Cold open: {total_cold:.1f}s | "
        f"Corpo: {total_corpo:.1f}s"
    )

    print("Preparando descida de satélite...")

    satelite = gerar_descida_satelite(
        latitude,
        longitude,
        local,
        cidade,
    )

    gerar_capa(
        fotos,
        titulo,
        texto_capa,
    )

    legenda = gerar_legendas(
        tempos_cold,
        tempos_corpo,
        inicio_corpo,
    )

    corpo_segmentos, uso = planejar_segmentos(
        fotos,
        total_corpo + 1.5,
    )

    segmentos = []

    if tempos_cold:
        segmentos.append((
            fotos[-1],
            total_cold + TRANSICAO,
            0.5,
            "cold",
        ))

    segmentos.append((
        SAIDA / "abertura.jpg",
        INTRO + TRANSICAO,
        0.5,
        "vinheta",
    ))

    duracao_satelite = DUR_SATELITE / len(satelite)

    for arquivo in satelite:
        segmentos.append((
            arquivo,
            duracao_satelite + TRANSICAO,
            0.5,
            "satelite",
        ))

    for foto, duracao, foco in corpo_segmentos:
        segmentos.append((
            foto,
            duracao,
            foco,
            "foto",
        ))

    total = (
        sum(segmento[1] for segmento in segmentos)
        - TRANSICAO * (len(segmentos) - 1)
    )

    if total <= 0:
        bloquear("Duração calculada do vídeo inválida.")

    print(
        f"Planos: {len(segmentos)} | "
        f"Fotos únicas: {len(uso)} | "
        f"Maior reutilização: {max(uso.values()) if uso else 0}x"
    )

    identificacao = " | ".join(
        parte
        for parte in [local, cidade, pais, data]
        if parte
    )

    montar_video(
        segmentos,
        total,
        inicio_corpo,
        total_cold,
        titulo,
        identificacao,
        legenda,
    )

    video = SAIDA / "video.mp4"

    if not video.exists():
        bloquear("O vídeo final não foi encontrado.")

    dados = conferir_video(video)

    tamanho_mb = round(
        dados["tamanho"] / 1048576,
        2,
    )

    duracao_minutos = dados["duracao"] / 60

    creditos_path = PASTA_MIDIA / "creditos.txt"

    creditos = (
        creditos_path.read_text(
            encoding="utf-8",
        )[:5000]
        if creditos_path.exists()
        else "Não informado."
    )

    relatorio = [
        "ÚLTIMO PARADIGMA — RELATÓRIO DE QUALIDADE",
        "",
        f"Título: {titulo}",
        f"Resolução: {dados['largura']}x{dados['altura']}",
        f"Quadros por segundo: {dados['fps']}",
        f"Codec de vídeo: {dados['codec_video']}",
        f"Codec de áudio: {dados['codec_audio']}",
        f"Duração: {dados['duracao']:.1f} segundos",
        f"Duração em minutos: {duracao_minutos:.2f}",
        f"Tamanho: {tamanho_mb} MB",
        f"Fotos aprovadas: {len(fotos)}",
        f"Fotos únicas utilizadas: {len(uso)}",
        f"Maior reutilização: {max(uso.values()) if uso else 0}x",
        f"Quantidade de planos: {len(segmentos)}",
        f"Local conferido: {local} - {cidade} - {pais}",
        f"Distância da verificação: {km:.2f} km",
        f"Resultado do mapa: {lugar_mapa}",
        f"Coordenadas: {latitude}, {longitude}",
        "",
        "CRÉDITOS DAS IMAGENS:",
        creditos,
        "",
        "IMAGENS DE SATÉLITE:",
        "Esri World Imagery.",
        "",
        "EXPORTAÇÃO:",
        "1280x720 (HD)",
        "30 FPS",
        "H.264",
        "AAC 192 kbps",
        "CRF 19",
        "Preset medium",
        "",
        "VALIDAÇÃO:",
        "Faixa de vídeo: OK",
        "Faixa de áudio: OK",
        "Resolução: OK",
        "Arquivo MP4: OK",
    ]

    (SAIDA / "qualidade.txt").write_text(
        "\n".join(relatorio) + "\n",
        encoding="utf-8",
    )

    print("")
    print("====================================")
    print("DOCUMENTÁRIO FINALIZADO")
    print("====================================")
    print(f"Arquivo: {video}")
    print(
        f"Resolução: {dados['largura']}x{dados['altura']}"
    )
    print(
        f"Duração: {duracao_minutos:.2f} minutos"
    )
    print(f"Tamanho: {tamanho_mb} MB")
    print("Validação técnica: APROVADA")
    print("====================================")


if __name__ == "__main__":
    try:
        main()

    except SystemExit:
        raise

    except Exception as erro:
        print(
            f"ERRO NA MONTAGEM: "
            f"{type(erro).__name__}: {erro}"
        )
        raise
