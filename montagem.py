
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ULTIMO PARADIGMA — EDITOR DE DOCUMENTARIOS

Saida:
- video.mp4: 1280x720, 30 FPS, H.264
- capa.jpg
- abertura.jpg
- legendas.srt
- narracao.wav
- qualidade.txt

Melhorias:
- Corrige a ausencia de narracao_cold.wav.
- Corrige os caminhos dos arquivos temporarios de voz.
- Exportacao HD 720p com qualidade CRF 19.
- Audio com normalizacao e limitador.
- Conferencia tecnica do MP4 depois da montagem.
- Mantem a verificacao de local e a protecao contra imagens PROVAVEIS.
"""

import glob
import io
import json
import math
import os
import re
import shutil
import subprocess
import urllib.parse
import urllib.request

from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont


# ============================================================
# CONFIGURACAO
# ============================================================

RAIZ = Path(__file__).resolve().parent
SAIDA = RAIZ / "saida"
PASTA_MIDIA = SAIDA / "midia"
PASTA_SATELITE = SAIDA / "satelite"
PASTA_VOZ = RAIZ / "voz"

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
    "World_Imagery/MapServer/tile/{z}/{x}/{y}"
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


# ============================================================
# LEITURA DO PACOTE
# ============================================================

def secao(texto, inicio):
    m = re.search(
        inicio + r"[^\n]*:?\s*\n(.*?)(?=\n[A-ZÁÉÍÓÚÂÊÔÃÕÇ]"
        r"[A-ZÁÉÍÓÚÂÊÔÃÕÇ ]{3,}[^\n]*:|\Z)",
        texto,
        re.S
    )
    return m.group(1).strip() if m else ""


def primeira_linha(texto, inicio):
    valor = (secao(texto, inicio).splitlines() or [""])[0]
    return re.sub(r"^[^:]{0,30}:\s*", "", valor).strip()


def bloquear(motivo):
    SAIDA.mkdir(parents=True, exist_ok=True)

    (SAIDA / "BLOQUEIO.txt").write_text(
        motivo + "\n",
        encoding="utf-8"
    )

    raise SystemExit("BLOQUEADO: " + motivo)


# ============================================================
# CORRECAO DE PRONUNCIA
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
        text=True
    )

    if processo.returncode != 0:
        detalhe = (processo.stderr or processo.stdout or "")[-5000:]

        raise RuntimeError(
            f"{descricao} falhou.\n{detalhe}"
        )

    return processo


def verificar_programas():
    for programa in ("ffmpeg", "ffprobe", "piper"):
        if shutil.which(programa) is None:
            bloquear(
                f"Programa obrigatorio nao encontrado: {programa}"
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
        str(caminho)
    ]).decode().strip()

    return float(resultado)


def tempo_srt(segundos):
    ms = int(round(segundos * 1000))

    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)

    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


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
    img = Image.open(caminho).convert("RGB")

    escala = max(
        largura / img.width,
        altura / img.height
    )

    img = img.resize((
        int(img.width * escala) + 1,
        int(img.height * escala) + 1
    ))

    x = int((img.width - largura) * foco)
    x = max(0, min(x, img.width - largura))

    y = (img.height - altura) // 2

    img = img.crop((
        x,
        y,
        x + largura,
        y + altura
    ))

    return ImageEnhance.Brightness(img).enhance(brilho)


# ============================================================
# CONFERENCIA GEOGRAFICA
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
    consulta = ", ".join(
        p for p in [local, cidade, pais] if p
    )

    params = urllib.parse.urlencode({
        "q": consulta,
        "format": "json",
        "limit": "1",
        "addressdetails": "1"
    })

    req = urllib.request.Request(
        f"{NOMINATIM}?{params}",
        headers={
            **CABECALHO,
            "Accept-Language": "pt-BR"
        }
    )

    with urllib.request.urlopen(req, timeout=30) as resp:
        resultados = json.loads(
            resp.read().decode("utf-8")
        )

    if not resultados:
        bloquear(
            f"Lugar nao encontrado no mapa: {consulta}"
        )

    achado = resultados[0]

    km = distancia_km(
        lat,
        lon,
        float(achado["lat"]),
        float(achado["lon"])
    )

    if km > 30:
        bloquear(
            f"Coordenada a {km:.1f} km do lugar real. "
            "Montagem interrompida."
        )

    return km, achado.get("display_name", "")


# ============================================================
# SATELITE
# ============================================================

def tile_xy(lat, lon, z):
    n = 2 ** z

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


def baixar_tile(z, x, y):
    url = ESRI_TILE.format(
        z=z,
        x=x,
        y=y
    )

    req = urllib.request.Request(
        url,
        headers=CABECALHO
    )

    with urllib.request.urlopen(req, timeout=40) as resp:
        return resp.read()


def montar_mosaico(lat, lon, z, grade=3):
    cx, cy = tile_xy(lat, lon, z)

    tamanho = 256

    mosaico = Image.new(
        "RGB",
        (grade * tamanho, grade * tamanho),
        (0, 0, 0)
    )

    meio = grade // 2

    for dy in range(-meio, grade - meio):
        for dx in range(-meio, grade - meio):

            dados = baixar_tile(
                z,
                cx + dx,
                cy + dy
            )

            tile = Image.open(
                io.BytesIO(dados)
            ).convert("RGB")

            mosaico.paste(
                tile,
                (
                    (dx + meio) * tamanho,
                    (dy + meio) * tamanho
                )
            )

    return mosaico


def desenhar_pino(img):
    d = ImageDraw.Draw(img, "RGBA")

    cx = img.width // 2
    cy = img.height // 2

    for raio, cor in [
        (150, (255, 210, 40, 180)),
        (90, (255, 210, 40, 220))
    ]:
        d.ellipse(
            [
                cx - raio,
                cy - raio,
                cx + raio,
                cy + raio
            ],
            outline=cor,
            width=5
        )

    d.ellipse(
        [
            cx - 14,
            cy - 14,
            cx + 14,
            cy + 14
        ],
        fill=(255, 60, 40, 255),
        outline=(255, 255, 255, 255),
        width=4
    )

    return img


def gerar_descida_satelite(lat, lon, local, cidade):
    PASTA_SATELITE.mkdir(
        parents=True,
        exist_ok=True
    )

    arquivos = []

    try:
        for i, z in enumerate([5, 9, 13, 16], 1):

            mosaico = montar_mosaico(
                lat,
                lon,
                z,
                grade=3
            )

            if z == 16:
                mosaico = desenhar_pino(mosaico)

                d = ImageDraw.Draw(mosaico)

                texto = (
                    f"{local} - {cidade} | "
                    f"{lat:.5f}, {lon:.5f}"
                )

                d.rectangle(
                    [
                        20,
                        mosaico.height - 70,
                        1100,
                        mosaico.height - 18
                    ],
                    fill=(0, 0, 0)
                )

                d.text(
                    (36, mosaico.height - 58),
                    texto,
                    font=fonte_imagem(25),
                    fill=(255, 255, 255)
                )

                d.rectangle(
                    [20, 18, 560, 66],
                    fill=(0, 0, 0)
                )

                d.text(
                    (36, 28),
                    "Imagem: Esri World Imagery",
                    font=fonte_imagem(28),
                    fill=(255, 255, 255)
                )

            caminho = PASTA_SATELITE / f"zoom_{i:02d}.jpg"

            mosaico.save(
                caminho,
                quality=92,
                optimize=True
            )

            arquivos.append(caminho)

    except Exception as erro:
        bloquear(
            f"Satelite incompleto: {type(erro).__name__}: {erro}"
        )

    return arquivos


# ============================================================
# NARRACAO
# ============================================================

def baixar_voz():
    PASTA_VOZ.mkdir(
        parents=True,
        exist_ok=True
    )

    modelo = PASTA_VOZ / "pt_BR-faber-medium.onnx"
    configuracao = PASTA_VOZ / "pt_BR-faber-medium.onnx.json"

    for destino, url in [
        (modelo, VOZ_URL),
        (configuracao, VOZ_URL + ".json")
    ]:

        if destino.exists() and destino.stat().st_size > 1000:
            continue

        temporario = destino.with_suffix(
            destino.suffix + ".tmp"
        )

        req = urllib.request.Request(
            url,
            headers=CABECALHO
        )

        with urllib.request.urlopen(req, timeout=300) as resp:
            with temporario.open("wb") as f:
                shutil.copyfileobj(resp, f)

        if temporario.stat().st_size < 1000:
            temporario.unlink(missing_ok=True)
            raise RuntimeError(
                "Arquivo de voz baixado parece incompleto."
            )

        os.replace(temporario, destino)

    return str(modelo)


def narrar(texto, caminho, rotulo=""):
    modelo = baixar_voz()

    frases = [
        f.strip()
        for f in re.split(r"(?<=[.!?])\s+", texto)
        if len(f.strip()) > 1
    ]

    if not frases:
        bloquear(
            f"Nao existe texto para narrar: {rotulo}"
        )

    pedacos = []
    tempos = []

    for i, frase in enumerate(frases):

        nome = (
            f"pedaco_{rotulo}_{i:03d}.wav"
            if rotulo
            else f"pedaco_{i:03d}.wav"
        )

        pedaco = SAIDA / nome

        processo = subprocess.run(
            [
                "piper",
                "--model", modelo,
                "--length-scale", "1.02",
                "--noise-scale", "0.45",
                "--noise-w", "0.55",
                "--sentence-silence", "0.30",
                "--output_file", str(pedaco)
            ],
            input=corrigir(frase).encode("utf-8"),
            capture_output=True
        )

        if processo.returncode != 0:
            erro = processo.stderr.decode(
                errors="replace"
            )[-1000:]

            raise RuntimeError(
                f"Falha na voz: {erro}"
            )

        if not pedaco.exists() or pedaco.stat().st_size < 100:
            raise RuntimeError(
                "A voz gerou um arquivo vazio."
            )

        pedacos.append(pedaco)

        tempos.append((
            frase,
            duracao_audio(pedaco)
        ))

    lista = SAIDA / f"lista_audio_{rotulo or 'principal'}.txt"

    # Caminhos absolutos: evita o erro de o FFmpeg procurar
    # os arquivos temporarios na pasta errada.
    linhas = []

    for p in pedacos:
        caminho = str(p.resolve()).replace("'", "'\\''")
        linhas.append(f"file '{caminho}'\n")

    lista.write_text(
        "".join(linhas),
        encoding="utf-8"
    )

    temporario_final = caminho_temporario(caminho)

    executar(
        [
            "ffmpeg",
            "-y",
            "-nostdin",
            "-f", "concat",
            "-safe", "0",
            "-i", str(lista),
            "-c:a", "pcm_s16le",
            str(temporario_final)
        ],
        f"Juntando narracao {rotulo or 'principal'}"
    )

    os.replace(
        temporario_final,
        caminho
    )

    for p in pedacos:
        p.unlink(missing_ok=True)

    lista.unlink(missing_ok=True)

    print(
        f"Narracao pronta: {rotulo or 'principal'} "
        f"({len(frases)} frases)"
    )

    return tempos


def caminho_temporario(caminho):
    return caminho.with_name(
        caminho.stem + ".tmp" + caminho.suffix
    )


# ============================================================
# PLANEJAMENTO DAS FOTOS
# ============================================================

def planejar_segmentos(fotos, duracao_narracao):
    segmentos = []
    uso = Counter()

    restante = duracao_narracao
    indice = 0
    guard = 0

    while restante > 0.5 and guard < 10000:
        guard += 1

        disponiveis = [
            f for f in fotos
            if uso[f] < MAX_REUSO
        ]

        if not disponiveis:
            break

        ordenadas = sorted(
            disponiveis,
            key=lambda f: (
                uso[f],
                fotos.index(f)
            )
        )

        foto = ordenadas[0]

        ultima_chance = (
            uso[foto] == MAX_REUSO - 1
        )

        capacidade_depois = 0

        for f in fotos:
            faltam = (
                MAX_REUSO
                - uso[f]
                - (1 if f == foto else 0)
            )

            if faltam > 0:
                capacidade_depois += faltam * CORTE_MAX

        dur = min(
            CORTE_MAX,
            restante
        )

        if ultima_chance and len(disponiveis) == 1:
            dur = restante

        elif restante - dur > capacidade_depois:
            if ultima_chance:
                dur = max(
                    0.5,
                    restante - capacidade_depois
                )

        if (
            0 < restante - dur < CORTE_MIN
            and restante > dur
            and (ultima_chance or len(disponiveis) == 1)
        ):
            dur = restante

        dur = max(
            0.5,
            min(dur, restante)
        )

        foco = [
            0.5,
            0.2,
            0.8,
            0.35,
            0.65
        ][indice % 5]

        segmentos.append((
            foto,
            dur,
            foco
        ))

        uso[foto] += 1
        restante -= dur
        indice += 1

    if restante > 1:
        raise RuntimeError(
            "Nao existem fotos suficientes para cobrir "
            "toda a narracao sem ultrapassar o limite de reuso."
        )

    return segmentos, uso


# ============================================================
# VERIFICACAO DE FOTOS
# ============================================================

def carregar_fotos_validas():
    fotos = sorted(
        glob.glob(str(PASTA_MIDIA / "foto_*.jpg"))
    )

    fotos = [
        Path(f)
        for f in fotos
    ]

    if not fotos:
        bloquear(
            "Nenhuma foto encontrada. Montagem interrompida."
        )

    creditos = PASTA_MIDIA / "creditos.txt"

    if creditos.exists():
        provaveis = set()

        for linha in creditos.read_text(
            encoding="utf-8"
        ).splitlines():

            if "PROVAVEL" in linha.upper():
                provaveis.add(
                    linha.split("|")[0].strip()
                )

        antes = len(fotos)

        fotos = [
            f for f in fotos
            if f.name not in provaveis
        ]

        print(
            "Fotos provaveis ignoradas: "
            f"{antes - len(fotos)}"
        )

    if not fotos:
        bloquear(
            "Todas as fotos foram classificadas como PROVAVEIS. "
            "Nao e seguro montar o documentario."
        )

    return fotos


# ============================================================
# CAPA E ABERTURA
# ============================================================

def gerar_capa(fotos, titulo, capa_texto):
    img = preparar_imagem(
        fotos[-1],
        LARGURA,
        ALTURA,
        0.52
    )

    d = ImageDraw.Draw(img)

    linhas = quebrar(capa_texto, 18)

    y = ALTURA - 90 - len(linhas) * 100

    for linha in linhas:
        d.text(
            (64, y),
            linha,
            font=fonte_imagem(86),
            fill=(255, 210, 40),
            stroke_width=4,
            stroke_fill=(0, 0, 0)
        )

        y += 100

    d.text(
        (64, 44),
        "ULTIMO PARADIGMA",
        font=fonte_imagem(38),
        fill=(255, 255, 255),
        stroke_width=2,
        stroke_fill=(0, 0, 0)
    )

    img.save(
        SAIDA / "capa.jpg",
        quality=94,
        optimize=True
    )

    img = preparar_imagem(
        fotos[0],
        LARGURA,
        ALTURA,
        0.34
    )

    d = ImageDraw.Draw(img)

    d.text(
        (LARGURA // 2, 280),
        "ULTIMO PARADIGMA",
        font=fonte_imagem(76),
        fill=(255, 210, 40),
        stroke_width=3,
        stroke_fill=(0, 0, 0),
        anchor="mm"
    )

    d.line(
        [
            (LARGURA // 2 - 330, 355),
            (LARGURA // 2 + 330, 355)
        ],
        fill=(255, 210, 40),
        width=4
    )

    y = 430

    for linha in quebrar(titulo.upper(), 34)[:3]:
        d.text(
            (LARGURA // 2, y),
            linha,
            font=fonte_imagem(52),
            fill=(255, 255, 255),
            stroke_width=3,
            stroke_fill=(0, 0, 0),
            anchor="mm"
        )

        y += 75

    img.save(
        SAIDA / "abertura.jpg",
        quality=94,
        optimize=True
    )


# ============================================================
# LEGENDAS
# ============================================================

def gerar_legendas(tempos_cold, tempos_corpo, inicio_corpo):
    relogio = 0.0
    numero = 0
    linhas_srt = []

    for frase, dur in tempos_cold:
        partes = quebrar(
            corrigir(frase),
            52
        )

        passo = dur / max(1, len(partes))

        for parte in partes:
            numero += 1

            linhas_srt.append((
                numero,
                relogio,
                relogio + passo,
                parte
            ))

            relogio += passo

    relogio = inicio_corpo

    for frase, dur in tempos_corpo:
        partes = quebrar(
            corrigir(frase),
            52
        )

        passo = dur / max(1, len(partes))

        for parte in partes:
            numero += 1

            linhas_srt.append((
                numero,
                relogio,
                relogio + passo,
                parte
            ))

            relogio += passo

    destino = SAIDA / "legendas.srt"

    with destino.open(
        "w",
        encoding="utf-8"
    ) as f:

        for nro, ini, fim, txt in linhas_srt:
            f.write(
                f"{nro}\n"
                f"{tempo_srt(ini)} --> {tempo_srt(fim)}\n"
                f"{txt}\n\n"
            )

    return destino


# ============================================================
# FILTRO DE TEXTO PARA FFMPEG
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


# ============================================================
# CONSTRUCAO DO VIDEO
# ============================================================

def montar_video(segmentos, total, inicio_corpo, total_cold,
                 titulo, ident, legenda):

    entradas = []
    filtros = []

    for i, (arquivo, dur, foco, tipo) in enumerate(segmentos):

        entradas += [
            "-loop", "1",
            "-t", f"{dur:.3f}",
            "-i", str(arquivo)
        ]

        if tipo == "satelite":
            zoom = "zoompan=z='min(zoom+0.0006,1.08)'"

        elif i % 2 == 1:
            zoom = "zoompan=z='min(zoom+0.0009,1.14)'"

        elif tipo == "foto":
            zoom = (
                "zoompan=z="
                "'if(eq(on,1),1.12,max(zoom-0.0007,1.0))'"
            )

        else:
            zoom = "zoompan=z='min(zoom+0.0010,1.16)'"

        frames = max(
            1,
            int(round(dur * FPS))
        )

        filtros.append(
            f"[{i}:v]"
            "scale=1600:900:force_original_aspect_ratio=increase,"
            "crop=1600:900,"
            "format=rgb24,"
            f"{zoom}:d={frames}:"
            "x='iw/2-(iw/zoom/2)':"
            "y='ih/2-(ih/zoom/2)':"
            f"s={LARGURA}x{ALTURA}:fps={FPS},"
            "eq=contrast=1.07:saturation=0.80,"
            "colorbalance=rs=-0.03:bs=0.05:rh=0.04:bh=-0.03,"
            "format=yuv420p,setsar=1"
            f"[v{i}]"
        )

    atual = "v0"
    acumulado = segmentos[0][1]

    for i in range(1, len(segmentos)):
        offset = acumulado - TRANSICAO

        filtros.append(
            f"[{atual}][v{i}]"
            f"xfade=transition=fade:"
            f"duration={TRANSICAO}:"
            f"offset={offset:.3f}"
            f"[x{i}]"
        )

        acumulado += (
            segmentos[i][1] - TRANSICAO
        )

        atual = f"x{i}"

    fonte = (
        "/usr/share/fonts/truetype/dejavu/"
        "DejaVuSans-Bold.ttf"
    )

    if not os.path.exists(fonte):
        fonte = ""

    fonte_parametro = (
        f"fontfile='{escapar_filtro(fonte)}':"
        if fonte else ""
    )

    titulo_filtro = escapar_filtro(
        titulo.replace("'", "")[:65]
    )

    ident_filtro = escapar_filtro(
        ident.replace("'", "")[:100]
    )

    legenda_filtro = escapar_filtro(
        str(legenda.resolve())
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
        f"text='{ident_filtro}':"
        "fontsize=19:fontcolor=0xFFD200:"
        "borderw=2:bordercolor=black:"
        "x=42:y=h-82,"
        f"subtitles=filename='{legenda_filtro}':"
        "force_style="
        "'FontName=DejaVu Sans,FontSize=20,Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "Outline=2,Alignment=2,MarginV=70',"
        "fade=t=in:st=0:d=0.8,"
        f"fade=t=out:st={max(0,total-1.5):.3f}:d=1.2"
        "[video_final]"
    )

    # --------------------------------------------------------
    # AUDIO
    # --------------------------------------------------------

    n = len(segmentos)

    tem_cold = (
        SAIDA / "narracao_cold.wav"
    ).exists() and total_cold > 0.1

    indice_corpo = n

    entradas += [
        "-i",
        str(SAIDA / "narracao_corpo.wav")
    ]

    indice_drone1 = n + 1

    entradas += [
        "-f", "lavfi",
        "-t", f"{total:.3f}",
        "-i", "sine=frequency=55"
    ]

    indice_drone2 = n + 2

    entradas += [
        "-f", "lavfi",
        "-t", f"{total:.3f}",
        "-i", "sine=frequency=82.41"
    ]

    indice_vento = n + 3

    entradas += [
        "-f", "lavfi",
        "-t", f"{total:.3f}",
        "-i", "anoisesrc=d=0.9:c=white:r=1200:a=0.25"
    ]

    indice_piano = n + 4

    entradas += [
        "-f", "lavfi",
        "-t", f"{total:.3f}",
        "-i", "sine=frequency=220"
    ]

    filtros.append(
        f"[{indice_corpo}:a]"
        f"adelay={int(inicio_corpo*1000)}|"
        f"{int(inicio_corpo*1000)},"
        "volume=1.0[vozcorpo]"
    )

    fontes_audio = [
        "[vozcorpo]"
    ]

    if tem_cold:
        indice_cold = n + 5

        entradas += [
            "-i",
            str(SAIDA / "narracao_cold.wav")
        ]

        filtros.append(
            f"[{indice_cold}:a]"
            "volume=1.0[vozcold]"
        )

        fontes_audio.append("[vozcold]")

    filtros.append(
        f"[{indice_drone1}:a]"
        "volume=0.025,lowpass=f=180[drone1]"
    )

    filtros.append(
        f"[{indice_drone2}:a]"
        "volume=0.012,lowpass=f=180[drone2]"
    )

    filtros.append(
        f"[{indice_vento}:a]"
        "volume=0.025,lowpass=f=500,"
        "afade=t=in:st=0:d=2,"
        f"afade=t=out:st={max(0,total-3):.3f}:d=3"
        "[vento]"
    )

    filtros.append(
        f"[{indice_piano}:a]"
        "volume=0.008,"
        "afade=t=in:st=0:d=3,"
        f"afade=t=out:st={max(0,total-4):.3f}:d=4"
        "[piano]"
    )

    fontes_audio += [
        "[drone1]",
        "[drone2]",
        "[vento]",
        "[piano]"
    ]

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

    entradas_audio = "".join(fontes_audio)

    filtros.append(
        f"{entradas_audio}"
        f"amix=inputs={len(fontes_audio)}:"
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
        str(SAIDA / "video.mp4")
    ]

    executar(
        comando,
        "Renderizando documentario em HD 720p"
    )


# ============================================================
# CONFERENCIA TECNICA DO VIDEO
# ============================================================

def conferir_video(caminho):
    resultado = subprocess.check_output([
        "ffprobe",
        "-v", "error",
        "-show_entries",
        "format=duration,size:"
        "stream=codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json",
        str(caminho)
    ]).decode("utf-8")

    dados = json.loads(resultado)

    streams = dados.get("streams", [])
    formato = dados.get("format", {})

    video = next(
        (
            s for s in streams
            if s.get("codec_type") == "video"
        ),
        None
    )

    audio = next(
        (
            s for s in streams
            if s.get("codec_type") == "audio"
        ),
        None
    )

    if not video:
        bloquear(
            "O MP4 nao possui faixa de video valida."
        )

    if not audio:
        bloquear(
            "O MP4 nao possui faixa de audio valida."
        )

    largura = int(video.get("width", 0))
    altura = int(video.get("height", 0))

    if largura != LARGURA or altura != ALTURA:
        bloquear(
            f"Resolucao incorreta: {largura}x{altura}. "
            "Esperado: 1280x720."
        )

    if video.get("codec_name") != "h264":
        bloquear(
            "Codec de video inesperado. Esperado: H.264."
        )

    if audio.get("codec_name") != "aac":
        bloquear(
            "Codec de audio inesperado. Esperado: AAC."
        )

    duracao = float(formato.get("duration", 0))
    tamanho = int(formato.get("size", 0))

    if duracao < 30:
        bloquear(
            "Video final muito curto. Arquivo pode estar incompleto."
        )

    if tamanho < 100000:
        bloquear(
            "Arquivo final muito pequeno. Possivel falha de renderizacao."
        )

    return {
        "largura": largura,
        "altura": altura,
        "fps": video.get("r_frame_rate", "nao informado"),
        "codec_video": video.get("codec_name"),
        "codec_audio": audio.get("codec_name"),
        "duracao": duracao,
        "tamanho": tamanho
    }


# ============================================================
# PRINCIPAL
# ============================================================

def main():
    SAIDA.mkdir(
        parents=True,
        exist_ok=True
    )

    verificar_programas()

    if (SAIDA / "SEM_MIDIA_REAL.txt").exists():
        raise SystemExit(
            "SEM MIDIA REAL: montagem bloqueada. "
            "Confira saida/SEM_MIDIA_REAL.txt"
        )

    pacote_path = SAIDA / "pacote.txt"

    if not pacote_path.exists():
        bloquear(
            "Pacote nao encontrado. Rode estudio.py primeiro."
        )

    pacote = pacote_path.read_text(
        encoding="utf-8"
    )

    fotos = carregar_fotos_validas()

    print(
        f"Fotos aprovadas para montagem: {len(fotos)}"
    )

    titulo = (
        primeira_linha(pacote, "TITULO")
        or "ULTIMO PARADIGMA"
    )

    capa_texto = (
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
        "COLD OPEN"
    )

    roteiro = secao(
        pacote,
        "ROTEIRO DA NARRACAO"
    )

    if not roteiro:
        bloquear(
            "Roteiro da narracao nao encontrado."
        )

    coord_txt = primeira_linha(
        pacote,
        "COORDENADAS"
    )

    try:
        lat_txt, lon_txt = [
            p.strip()
            for p in coord_txt.split(",")[:2]
        ]

        lat = float(lat_txt)
        lon = float(lon_txt)

    except Exception:
        bloquear(
            "Coordenadas invalidas no pacote."
        )

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        bloquear(
            "Coordenadas fora dos limites geograficos."
        )

    print("Conferindo o local no mapa...")

    km, lugar_mapa = conferir_lugar(
        local,
        cidade,
        pais,
        lat,
        lon
    )

    print(
        f"Local conferido: {km:.1f} km - {lugar_mapa}"
    )

    # --------------------------------------------------------
    # NARRACOES
    # --------------------------------------------------------

    roteiro_limpo = re.sub(
        r"\s+",
        " ",
        re.sub(r"\[[^\]]*\]", "", roteiro)
    ).strip()

    caminho_corpo = SAIDA / "narracao_corpo.wav"
    caminho_cold = SAIDA / "narracao_cold.wav"

    tempos_corpo = narrar(
        roteiro_limpo,
        caminho_corpo,
        "corpo"
    )

    tempos_cold = []

    if cold_open.strip():
        tempos_cold = narrar(
            re.sub(r"\s+", " ", cold_open).strip(),
            caminho_cold,
            "cold"
        )
    else:
        caminho_cold.unlink(missing_ok=True)

    total_cold = (
        duracao_audio(caminho_cold)
        if tempos_cold
        else 0.0
    )

    total_corpo = duracao_audio(
        caminho_corpo
    )

    inicio_corpo = (
        total_cold
        + INTRO
        + DUR_SATELITE
    )

    print(
        f"Cold open: {total_cold:.1f}s | "
        f"Corpo: {total_corpo:.1f}s"
    )

    # --------------------------------------------------------
    # SATELITE
    # --------------------------------------------------------

    print("Preparando descida de satelite...")

    satelite = gerar_descida_satelite(
        lat,
        lon,
        local,
        cidade
    )

    # --------------------------------------------------------
    # CAPA E ABERTURA
    # --------------------------------------------------------

    gerar_capa(
        fotos,
        titulo,
        capa_texto
    )

    print("Capa e abertura prontas.")

    # --------------------------------------------------------
    # LEGENDAS
    # --------------------------------------------------------

    legenda = gerar_legendas(
        tempos_cold,
        tempos_corpo,
        inicio_corpo
    )

    # --------------------------------------------------------
    # PLANOS
    # --------------------------------------------------------

    corpo_segmentos, uso = planejar_segmentos(
        fotos,
        total_corpo + 1.5
    )

    segmentos = []

    if tempos_cold:
        segmentos.append((
            fotos[-1],
            total_cold + TRANSICAO,
            0.5,
            "cold"
        ))

    segmentos.append((
        SAIDA / "abertura.jpg",
        INTRO + TRANSICAO,
        0.5,
        "vinheta"
    ))

    dur_satelite = DUR_SATELITE / len(satelite)

    for arquivo in satelite:
        segmentos.append((
            arquivo,
            dur_satelite + TRANSICAO,
            0.5,
            "satelite"
        ))

    for foto, dur, foco in corpo_segmentos:
        segmentos.append((
            foto,
            dur,
            foco,
            "foto"
        ))

    total = (
        sum(s[1] for s in segmentos)
        - TRANSICAO * (len(segmentos) - 1)
    )

    if total <= 0:
        bloquear(
            "Duracao calculada do video invalida."
        )

    print(
        f"Planos: {len(segmentos)} | "
        f"Fotos unicas: {len(uso)} | "
        f"Maior reuso: {max(uso.values()) if uso else 0}x"
    )

    # --------------------------------------------------------
    # RENDERIZACAO
    # --------------------------------------------------------

    ident = " | ".join(
        p for p in [
            local,
            cidade,
            pais,
            data
        ]
        if p
    )

    montar_video(
        segmentos,
        total,
        inicio_corpo,
        total_cold,
        titulo,
        ident,
        legenda
    )

    # --------------------------------------------------------
    # VALIDACAO FINAL
    # --------------------------------------------------------

    video = SAIDA / "video.mp4"

    if not video.exists():
        bloquear(
            "O FFmpeg terminou, mas video.mp4 nao foi encontrado."
        )

    dados = conferir_video(video)

    tamanho_mb = round(
        dados["tamanho"] / 1048576,
        2
    )

    duracao_min = dados["duracao"] / 60

    creditos_path = PASTA_MIDIA / "creditos.txt"

    creditos = (
        creditos_path.read_text(
            encoding="utf-8"
        )[:5000]
        if creditos_path.exists()
        else "Nao informado."
    )

    relatorio = [
        "ULTIMO PARADIGMA — RELATORIO DE QUALIDADE",
        "",
        f"Titulo: {titulo}",
        f"Resolucao: {dados['largura']}x{dados['altura']}",
        f"Quadros por segundo: {dados['fps']}",
        f"Codec de video: {dados['codec_video']}",
        f"Codec de audio: {dados['codec_audio']}",
        f"Duracao: {dados['duracao']:.1f} segundos",
        f"Duracao em minutos: {duracao_min:.2f}",
        f"Tamanho: {tamanho_mb} MB",
        f"Fotos aprovadas: {len(fotos)}",
        f"Fotos unicas utilizadas: {len(uso)}",
        f"Maior reuso por foto: {max(uso.values()) if uso else 0}x",
        f"Quantidade de planos: {len(segmentos)}",
        f"Local conferido: {local} - {cidade} - {pais}",
        f"Distancia da verificacao: {km:.2f} km",
        f"Resultado do mapa: {lugar_mapa}",
        f"Coordenadas: {lat}, {lon}",
        "",
        "CREDITOS DAS IMAGENS:",
        creditos,
        "",
        "SATELITE:",
        "Esri World Imagery.",
        "",
        "CONFIGURACAO DE EXPORTACAO:",
        "1280x720 (HD)",
        "30 FPS",
        "H.264",
        "AAC 192 kbps",
        "CRF 19",
        "Preset medium",
        "",
        "VALIDACAO:",
        "Faixa de video: OK",
        "Faixa de audio: OK",
        "Resolucao: OK",
        "Arquivo MP4: OK",
    ]

    (SAIDA / "qualidade.txt").write_text(
        "\n".join(relatorio) + "\n",
        encoding="utf-8"
    )

    print("")
    print("====================================")
    print("DOCUMENTARIO FINALIZADO")
    print("====================================")
    print(f"Arquivo: {video}")
    print(f"Resolucao: {dados['largura']}x{dados['altura']}")
    print(f"Duracao: {duracao_min:.2f} minutos")
    print(f"Tamanho: {tamanho_mb} MB")
    print("Validacao tecnica: APROVADA")
    print("====================================")


if __name__ == "__main__":
    try:
        main()

    except SystemExit:
        raise

    except Exception as erro:
        print(
            f"ERRO NA MONTAGEM: {type(erro).__name__}: {erro}"
        )

        raise
