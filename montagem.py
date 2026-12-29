#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MONTAGEM — O EDITOR (visual de cinema, meta 8-15 min, ideal 10-12)
=========================================================
Le saida/pacote.txt + saida/midia/, narra com Piper pt_BR-faber-medium
e monta saida/video.mp4 em 1280x720 30fps (leve para baixar no celular).

Estrutura do video (padrao documentario de TV):
  1. COLD OPEN (25-45s) — foto forte, batimento cardiaco, sem vinheta
  2. VINHETA do canal (impacto grave + abertura)
  3. DESCIDA DE SATELITE — Esri World Imagery zoom 5 -> 9 -> 13 -> 16,
     com pino, circulos, coordenadas na tela e credito na imagem.
     Se qualquer pedaco do satelite falhar, BLOQUEIA (nada quebrado).
  4. CAPITULOS — foto real com zoom/pan suave (Ken Burns), cada foto
     no maximo 4 vezes (recorte/movimento diferentes); se faltar foto,
     o plano fica mais longo em vez de repetir mais.
  5. Tarjas pretas de cinema, vinheta, cor fria dessaturada, legenda
     sincronizada frase a frase, tarja de identificacao so com dado
     confirmado (campo vazio nao aparece).
  6. Som: voz em primeiro plano, drone grave, vento, piano esparso —
     tudo bem baixo, nunca abafando a voz. Batimento so no cold open.

Saidas: video.mp4, capa.jpg, abertura.jpg, legendas.srt, narracao.wav,
qualidade.txt (duracao, meta, tamanho, fotos usadas, maior reuso,
local conferido, creditos).

Conferencia de lugar: a coordenada do pacote e conferida no mapa
(Nominatim) antes de montar; se estiver a mais de 30 km do lugar real,
bloqueia. (O estudio.py ja confere; aqui e a segunda trava.)
"""

import glob
import hashlib
import io
import json
import math
import os
import re
import subprocess
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

RAIZ = Path(__file__).resolve().parent
SAIDA = RAIZ / "saida"
PASTA_MIDIA = SAIDA / "midia"
CABECALHO = {"User-Agent": "UltimoParadigmaEstudio/3.0 (canal de documentario)"}
VOZ_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
    "pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx"
)
NOMINATIM = "https://nominatim.openstreetmap.org/search"
ESRI_TILE = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/"
    "World_Imagery/MapServer/tile/{z}/{x}/{y}"
)

LARGURA, ALTURA, FPS = 1280, 720, 30
INTRO = 6.0        # abertura/vinheta antes do capitulo 1
CORTE_MIN = 7.0    # plano minimo por foto (segundos de narracao)
CORTE_MAX = 14.0   # plano maximo (se faltar foto, estica ate aqui)
MAX_REUSO = 4      # cada foto aparece no maximo 4 vezes
TRANSICAO = 0.6
META_MIN, META_MAX = 8 * 60, 15 * 60  # faixa de referencia do relatorio


# --------------------------------------------------------------------------
# Pacote.txt
# --------------------------------------------------------------------------
def secao(texto, inicio):
    m = re.search(
        inicio + r"[^\n]*:?\s*\n(.*?)(?=\n[A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-ZÁÉÍÓÚÂÊÔÃÕÇ ]{3,}[^\n]*:|\Z)",
        texto, re.S)
    return m.group(1).strip() if m else ""


def primeira_linha(texto, inicio):
    valor = (secao(texto, inicio).splitlines() or [""])[0]
    return re.sub(r"^[^:]{0,30}:\s*", "", valor).strip()


def bloquear(motivo):
    SAIDA.mkdir(parents=True, exist_ok=True)
    (SAIDA / "BLOQUEIO.txt").write_text(motivo + "\n", encoding="utf-8")
    raise SystemExit(f"BLOQUEADO: {motivo}")


# --------------------------------------------------------------------------
# Acentos para a voz (regras de palavra inteira — nunca mutilam nomes)
# --------------------------------------------------------------------------
TROCAS = [
    (r"\bciencia(s)?\b", r"ciência\1"), (r"\bseguranca\b", "segurança"),
    (r"\brazao\b", "razão"), (r"\bfisica\b", "física"),
    (r"\blogica\b", "lógica"), (r"\bcameras\b", "câmeras"),
    (r"\bcamera\b", "câmera"), (r"\bultimo\b", "último"),
    (r"\bultima\b", "última"), (r"\banalise\b", "análise"),
    (r"\bnao\b", "não"), (r"\bsao\b", "são"), (r"\bestao\b", "estão"),
    (r"\btambem\b", "também"), (r"\balguem\b", "alguém"),
    (r"\bninguem\b", "ninguém"), (r"\bate\b", "até"),
    (r"\bhistoria\b", "história"), (r"\bmemoria\b", "memória"),
    (r"\bpolicia\b", "polícia"), (r"\bnoticia\b", "notícia"),
    (r"\binicio\b", "início"), (r"\bpredio\b", "prédio"),
    (r"\bvitima(s)?\b", r"vítima\1"), (r"\bunico\b", "único"),
    (r"\bunica\b", "única"), (r"\bpublico\b", "público"),
    (r"\bseculo\b", "século"), (r"\bdecada\b", "década"),
    (r"\bepoca\b", "época"), (r"\barea\b", "área"),
    (r"\bagua\b", "água"), (r"\bpossivel\b", "possível"),
    (r"\bimpossivel\b", "impossível"), (r"\bprovavel\b", "provável"),
    (r"\bresponsavel\b", "responsável"), (r"\bmisterio(s)?\b", r"mistério\1"),
    (r"\bsilencio\b", "silêncio"), (r"\bpadrao\b", "padrão"),
    (r"\bfenomeno(s)?\b", r"fenômeno\1"), (r"\btecnica\b", "técnica"),
    (r"\bquestao\b", "questão"), (r"\bacoes\b", "ações"),
    (r"\bacao\b", "ação"), (r"\binformacao\b", "informação"),
    (r"\binformacoes\b", "informações"),
]


def corrigir(texto):
    for padrao, troca in TROCAS:
        texto = re.sub(padrao, troca, texto, flags=re.I)
    return texto


# --------------------------------------------------------------------------
# Utilidades de imagem / tempo
# --------------------------------------------------------------------------
def fonte_imagem(tamanho):
    for caminho in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]:
        if os.path.exists(caminho):
            return ImageFont.truetype(caminho, tamanho)
    return ImageFont.load_default()


def duracao_audio(caminho):
    saida = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", str(caminho),
    ]).decode().strip()
    return float(saida)


def tempo_srt(segundos):
    ms = int(round(segundos * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def quebrar(texto, limite):
    linhas, atual = [], ""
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
    escala = max(largura / img.width, altura / img.height)
    img = img.resize((int(img.width * escala) + 1, int(img.height * escala) + 1))
    x = int((img.width - largura) * foco)
    y = (img.height - altura) // 2
    img = img.crop((x, y, x + largura, y + altura))
    return ImageEnhance.Brightness(img).enhance(brilho)


# --------------------------------------------------------------------------
# Conferencia no mapa (segunda trava)
# --------------------------------------------------------------------------
def distancia_km(lat1, lon1, lat2, lon2):
    raio = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * raio * math.asin(math.sqrt(a))


def conferir_lugar(local, cidade, pais, lat, lon):
    consulta = ", ".join(p for p in [local, cidade, pais] if p)
    params = urllib.parse.urlencode({
        "q": consulta, "format": "json", "limit": "1", "addressdetails": "1",
    })
    req = urllib.request.Request(
        f"{NOMINATIM}?{params}",
        headers={**CABECALHO, "Accept-Language": "pt-BR"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        resultados = json.loads(resp.read().decode("utf-8"))
    if not resultados:
        bloquear(f"Lugar nao encontrado no mapa para conferir: {consulta}.")
    achado = resultados[0]
    km = distancia_km(lat, lon, float(achado["lat"]), float(achado["lon"]))
    if km > 30:
        bloquear(
            f"Coordenada a {km:.1f} km do lugar real ({consulta}). "
            "Limite de seguranca: 30 km. Montagem interrompida.")
    return km, achado.get("display_name", "")


# --------------------------------------------------------------------------
# Satelite Esri — descida com zoom (bloqueia se qualquer tile falhar)
# --------------------------------------------------------------------------
def tile_xy(lat, lon, z):
    n = 2 ** z
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.log(math.tan(lat_rad) + 1 / math.cos(lat_rad))
             / math.pi) / 2.0 * n)
    return x, y


def baixar_tile(z, x, y):
    url = ESRI_TILE.format(z=z, x=x, y=y)
    req = urllib.request.Request(url, headers=CABECALHO)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def montar_mosaico(lat, lon, z, grade=3):
    """Grade NxN de tiles centrada no ponto. Falha = excecao (bloqueia)."""
    cx, cy = tile_xy(lat, lon, z)
    tamanho = 256
    mosaico = Image.new("RGB", (grade * tamanho, grade * tamanho), (0, 0, 0))
    meio = grade // 2
    for dy in range(-meio, grade - meio):
        for dx in range(-meio, grade - meio):
            dados = baixar_tile(z, cx + dx, cy + dy)
            tile = Image.open(io.BytesIO(dados)).convert("RGB")
            mosaico.paste(tile, ((dx + meio) * tamanho, (dy + meio) * tamanho))
    return mosaico


def desenhar_pino(img, lat, lon, z, grade=3):
    """Pino e circulos no centro (o ponto esta no centro do mosaico)."""
    d = ImageDraw.Draw(img, "RGBA")
    cx, cy = img.width // 2, img.height // 2
    for raio, cor in [(150, (255, 210, 40, 180)), (90, (255, 210, 40, 220))]:
        d.ellipse([cx - raio, cy - raio, cx + raio, cy + raio],
                  outline=cor, width=5)
    d.ellipse([cx - 14, cy - 14, cx + 14, cy + 14],
              fill=(255, 60, 40, 255), outline=(255, 255, 255, 255), width=4)
    d.line([(cx, cy - 90), (cx, cy - 22)], fill=(255, 60, 40, 255), width=8)
    return img


def gerar_descida_satelite(lat, lon, local, cidade):
    """Gera os 4 niveis de zoom. Se algo falhar, bloqueia (nada quebrado)."""
    pasta = SAIDA / "satelite"
    pasta.mkdir(parents=True, exist_ok=True)
    arquivos = []
    try:
        for i, z in enumerate([5, 9, 13, 16], 1):
            mosaico = montar_mosaico(lat, lon, z, grade=3)
            # No ultimo nivel, desenha pino/circulos/coordenadas.
            if z == 16:
                mosaico = desenhar_pino(mosaico, lat, lon, z)
                d = ImageDraw.Draw(mosaico)
                texto = f"{local} — {cidade}  |  {lat:.5f}, {lon:.5f}"
                d.rectangle([20, mosaico.height - 70, 980, mosaico.height - 18],
                            fill=(0, 0, 0))
                d.text((36, mosaico.height - 58), texto,
                       font=fonte_imagem(30), fill=(255, 255, 255))
                d.rectangle([20, 18, 560, 66], fill=(0, 0, 0))
                d.text((36, 28), "Imagem: Esri World Imagery",
                       font=fonte_imagem(28), fill=(255, 255, 255))
            caminho = pasta / f"zoom_{i:02d}.jpg"
            mosaico.save(caminho, quality=88)
            arquivos.append(caminho)
    except SystemExit:
        raise
    except Exception as erro:
        bloquear(f"Satelite incompleto ({type(erro).__name__}: {erro}). "
                 "Prefiro bloquear a mostrar imagem quebrada.")
    return arquivos


# --------------------------------------------------------------------------
# Voz
# --------------------------------------------------------------------------
def baixar_voz():
    pasta = RAIZ / "voz"
    pasta.mkdir(parents=True, exist_ok=True)
    for sufixo in ["", ".json"]:
        destino = pasta / ("pt_BR-faber-medium.onnx" + sufixo)
        if not destino.exists():
            req = urllib.request.Request(VOZ_URL + sufixo, headers=CABECALHO)
            temporario = destino.with_suffix(destino.suffix + ".tmp")
            with urllib.request.urlopen(req, timeout=300) as r, \
                    temporario.open("wb") as f:
                f.write(r.read())
            os.replace(temporario, destino)
    return str(pasta / "pt_BR-faber-medium.onnx")


def narrar(texto, caminho, rotulo=""):
    modelo = baixar_voz()
    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", texto) if len(f.strip()) > 1]
    if not frases:
        bloquear(f"Sem texto para narrar ({rotulo}).")
    pedacos, tempos = [], []
    for i, frase in enumerate(frases):
        pedaco = SAIDA / f"pedaco_{rotulo}_{i:03d}.wav" if rotulo else SAIDA / f"pedaco_{i:03d}.wav"
        p = subprocess.run(
            ["piper", "--model", modelo, "--length-scale", "1.05",
             "--noise-scale", "0.45", "--noise-w", "0.55",
             "--sentence-silence", "0.3", "--output_file", str(pedaco)],
            input=corrigir(frase).encode("utf-8"), capture_output=True)
        if p.returncode != 0:
            print(p.stderr.decode(errors="replace")[-500:])
            raise SystemExit("A voz falhou numa frase.")
        pedacos.append(pedaco)
        tempos.append((frase, duracao_audio(pedaco)))
    lista = SAIDA / f"lista_audio_{rotulo}.txt" if rotulo else SAIDA / "lista_audio.txt"
    lista.write_text("".join(f"file '{p.name}'\n" for p in pedacos), encoding="utf-8")
    subprocess.run(
        ["ffmpeg", "-y", "-nostdin", "-f", "concat", "-safe", "0",
         "-i", str(lista), "-c", "copy", str(caminho)],
        check=True, capture_output=True)
    for p in pedacos:
        p.unlink(missing_ok=True)
    print(f"Narracao {rotulo or 'principal'}: {len(pedacos)} frases")
    return tempos


# --------------------------------------------------------------------------
# Plano de imagens: cada foto no maximo 4x, plano estica se faltar foto
# --------------------------------------------------------------------------
def planejar_segmentos(fotos, duracao_narracao):
    """Retorna lista de (foto, duracao_do_plano, foco)."""
    segmentos = []
    uso = Counter()
    restante = duracao_narracao
    indice = 0
    guard = 0
    while restante > 0.5 and guard < 10000:
        guard += 1
        # Quanto sobra para as fotos que ainda podem aparecer?
        # Cada foto pode aparecer MAX_REUSO vezes; a ultima aparicao de
        # cada foto pode esticar ate CORTE_MAX (ou ate o fim, se for a
        # ultima foto disponivel). Assim o teto NUNCA e furado.
        disponiveis = [f for f in fotos if uso[f] < MAX_REUSO]
        if not disponiveis:
            break  # nao deveria acontecer (o esticamento abaixo evita)
        ordenadas = sorted(disponiveis, key=lambda f: (uso[f], fotos.index(f)))
        foto = ordenadas[0]
        ultima_chance = (uso[foto] == MAX_REUSO - 1)
        restantes_fotos = len(disponiveis)
        # Capacidade maxima que ainda cabe depois deste plano:
        # (MAX_REUSO - uso) aparicoes por foto, cada uma ate CORTE_MAX,
        # contando que a ultima aparicao de cada foto pode esticar.
        capacidade_depois = 0
        for f in fotos:
            faltam = MAX_REUSO - uso[f] - (1 if f == foto else 0)
            if faltam > 0:
                capacidade_depois += faltam * CORTE_MAX
        # Maior duracao segura agora sem furar o teto nem deixar buraco:
        teto_agora = CORTE_MAX
        if ultima_chance and len(disponiveis) == 1:
            # Ultima foto, ultima vez: estica ate o fim sem repetir.
            teto_agora = restante
        dur = min(teto_agora, restante)
        # Se o resto nao couber no que falta, estica este plano (ainda
        # dentro do teto: se for a ultima aparicao desta foto, ela
        # absorve o excesso em vez de outra foto repetir alem da conta).
        if restante - dur > capacidade_depois:
            if ultima_chance:
                dur = restante - capacidade_depois
                dur = max(dur, 0.5)
            else:
                # Ainda ha aparicoes futuras: este plano fica no maximo
                # e as proximas aparicoes absorvem o restante.
                dur = min(CORTE_MAX, restante)
        # Evita plano curto demais no fim quando ainda ha foto sobrando.
        if 0 < restante - dur < CORTE_MIN and restante > dur:
            if ultima_chance or len(disponiveis) == 1:
                dur = restante
        dur = max(min(dur, restante), 0.5)
        foco = [0.5, 0.2, 0.8, 0.35, 0.65][indice % 5]
        segmentos.append((foto, dur, foco))
        uso[foto] += 1
        restante -= dur
        indice += 1
    return segmentos, uso


# --------------------------------------------------------------------------
# Principal
# --------------------------------------------------------------------------
def main():
    SAIDA.mkdir(parents=True, exist_ok=True)
    if (SAIDA / "SEM_MIDIA_REAL.txt").exists():
        raise SystemExit("SEM MIDIA REAL: montagem bloqueada. "
                         "Veja saida/SEM_MIDIA_REAL.txt")
    fotos = sorted(glob.glob(str(PASTA_MIDIA / "foto_*.jpg")))
    if not fotos:
        raise SystemExit("Nenhuma foto real. Montagem bloqueada.")
    fotos = [Path(f) for f in fotos]
    # Foto marcada "PROVAVEL" nos creditos (sem prova de ligacao com o
    # caso) NUNCA entra no video — nem para fechar numero.
    creditos_path0 = PASTA_MIDIA / "creditos.txt"
    if creditos_path0.exists():
        provaveis = set()
        for linha in creditos_path0.read_text(encoding="utf-8").splitlines():
            if "PROVAVEL" in linha:
                provaveis.add(linha.split("|")[0].strip())
        if provaveis:
            antes = len(fotos)
            fotos = [f for f in fotos if f.name not in provaveis]
            print(f"Fotos provaveis ignoradas na montagem: {antes - len(fotos)}")
            if not fotos:
                raise SystemExit(
                    "So havia fotos PROVAVEIS (sem prova de ligacao). "
                    "Montagem bloqueada — rode o midia.py de novo.")
    print(f"Fotos: {len(fotos)}")

    pacote_path = SAIDA / "pacote.txt"
    if not pacote_path.exists():
        bloquear("Pacote nao encontrado. Rode estudio.py e midia.py antes.")
    pacote = pacote_path.read_text(encoding="utf-8")

    titulo = primeira_linha(pacote, "TITULO") or "ULTIMO PARADIGMA"
    capa_texto = (primeira_linha(pacote, "TEXTO DA CAPA") or titulo).upper()[:60]
    local = primeira_linha(pacote, "LOCAL")
    cidade = primeira_linha(pacote, "CIDADE")
    pais = primeira_linha(pacote, "PAIS") or primeira_linha(pacote, "PAÍS")
    data = primeira_linha(pacote, "DATA")
    cold_open = secao(pacote, "COLD OPEN")
    roteiro = secao(pacote, "ROTEIRO DA NARRACAO")
    if not roteiro:
        bloquear("Roteiro nao encontrado no pacote (ROTEIRO DA NARRACAO).")

    coord_txt = primeira_linha(pacote, "COORDENADAS")
    try:
        lat_txt, lon_txt = [p.strip() for p in coord_txt.split(",")[:2]]
        lat, lon = float(lat_txt), float(lon_txt)
    except Exception:
        bloquear("Pacote sem COORDENADAS validas. Sem coordenada nao ha satelite.")

    print("Conferindo o lugar no mapa (segunda trava)...")
    km, lugar_mapa = conferir_lugar(local, cidade, pais, lat, lon)
    print(f"Mapa: {km:.1f} km ({lugar_mapa})")

    # --- Narracoes separadas: cold open e corpo ---
    roteiro_limpo = re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]", "", roteiro)).strip()
    tempos_corpo = narrar(roteiro_limpo, SAIDA / "narracao_corpo.wav", "corpo")
    if cold_open:
        tempos_cold = narrar(
            re.sub(r"\s+", " ", cold_open).strip(),
            SAIDA / "narracao_cold.wav", "cold")
    else:
        tempos_cold = []
    total_cold = duracao_audio(SAIDA / "narracao_cold.wav") if tempos_cold else 0.0
    total_corpo = duracao_audio(SAIDA / "narracao_corpo.wav")
    # Descida de satelite: ~14s (3.5s por nivel) logo apos a vinheta.
    DUR_SATELITE = 14.0
    total_voz = total_cold + total_corpo
    total = total_cold + INTRO + DUR_SATELITE + total_corpo + 1.5
    print(f"Cold open: {round(total_cold)}s | Corpo: {round(total_corpo)}s "
          f"| Video: ~{round(total)}s ({round(total/60,1)} min)")

    # --- Satelite (bloqueia se falhar) ---
    print("Baixando imagens de satelite (Esri)...")
    satelite = gerar_descida_satelite(lat, lon, local, cidade)

    # --- Capa e abertura (720p) ---
    img = preparar_imagem(fotos[-1], LARGURA, ALTURA, 0.55)
    d = ImageDraw.Draw(img)
    y = ALTURA - 90 - len(quebrar(capa_texto, 14)) * 105
    for linha in quebrar(capa_texto, 14):
        d.text((64, y), linha, font=fonte_imagem(96), fill=(255, 210, 40),
               stroke_width=4, stroke_fill=(0, 0, 0))
        y += 105
    d.text((64, 44), "ULTIMO PARADIGMA", font=fonte_imagem(40),
           fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    img.save(SAIDA / "capa.jpg", quality=92)

    img = preparar_imagem(fotos[0], LARGURA, ALTURA, 0.32)
    d = ImageDraw.Draw(img)
    d.text((LARGURA // 2, 300), "ULTIMO PARADIGMA", font=fonte_imagem(84),
           fill=(255, 210, 40), stroke_width=3, stroke_fill=(0, 0, 0), anchor="mm")
    d.line([(LARGURA // 2 - 340, 380), (LARGURA // 2 + 340, 380)],
           fill=(255, 210, 40), width=4)
    y = 460
    for linha in quebrar(titulo.upper(), 32)[:3]:
        d.text((LARGURA // 2, y), linha, font=fonte_imagem(60),
               fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0),
               anchor="mm")
        y += 82
    img.save(SAIDA / "abertura.jpg", quality=92)
    print("Capa e abertura prontas")

    # --- Legendas sincronizadas (cold open + corpo) ---
    relogio, numero = 0.0, 0
    linhas_srt = []
    for frase, dur in tempos_cold:
        for parte in quebrar(corrigir(frase), 52):
            numero += 1
            passo = dur / max(1, len(quebrar(corrigir(frase), 52)))
            linhas_srt.append((numero, relogio, relogio + passo, parte))
            relogio += passo
    inicio_corpo = total_cold + INTRO + DUR_SATELITE
    relogio = inicio_corpo
    for frase, dur in tempos_corpo:
        partes = quebrar(corrigir(frase), 52)
        passo = dur / max(1, len(partes))
        for parte in partes:
            numero += 1
            linhas_srt.append((numero, relogio, relogio + passo, parte))
            relogio += passo
    with (SAIDA / "legendas.srt").open("w", encoding="utf-8") as f:
        for nro, ini, fim, txt in linhas_srt:
            f.write("%d\n%s --> %s\n%s\n\n" % (nro, tempo_srt(ini), tempo_srt(fim), txt))
    print(f"Legendas: {numero}")

    # --- Segmentos de imagem ---
    corpo_segmentos, uso = planejar_segmentos(fotos, total_corpo + 1.5)
    dur_por_nivel = DUR_SATELITE / max(1, len(satelite))
    segmentos = []  # (arquivo, duracao, foco, tipo)
    if tempos_cold:
        segmentos.append((str(fotos[-1]), total_cold + TRANSICAO, 0.5, "cold"))
    segmentos.append((str(SAIDA / "abertura.jpg"), INTRO + TRANSICAO, 0.5, "vinheta"))
    for arq in satelite:
        segmentos.append((str(arq), dur_por_nivel + TRANSICAO, 0.5, "satelite"))
    for foto, dur, foco in corpo_segmentos:
        segmentos.append((str(foto), dur, foco, "foto"))
    print(f"Planos: {len(segmentos)} | fotos unicas: {len(set(s[0] for s in segmentos if s[3] == 'foto'))} "
          f"| maior reuso: {max(uso.values()) if uso else 0}x")

    # --- Filtros: Ken Burns suave + cinema (720p) ---
    entradas, filtros = [], []
    for i, (foto, dur, foco, tipo) in enumerate(segmentos):
        entradas += ["-loop", "1", "-t", "%.2f" % dur, "-i", foto]
        if tipo == "satelite":
            zoom = "zoompan=z='min(zoom+0.0006,1.08)'"
        elif i % 2 == 1:
            zoom = "zoompan=z='min(zoom+0.0010,1.16)'"
        elif i % 2 == 0 and tipo == "foto":
            zoom = "zoompan=z='if(eq(on,1),1.16,max(zoom-0.0010,1.0))'"
        else:
            zoom = "zoompan=z='min(zoom+0.0012,1.18)'"
        filtros.append(
            "[%d:v]scale=1600:900:force_original_aspect_ratio=increase,"
            "crop=1600:900:%d:0,format=rgb24,%s:d=%d:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=%dx%d:fps=%d,"
            "eq=contrast=1.08:saturation=0.78,"
            "colorbalance=rs=-0.04:bs=0.06:rh=0.05:bh=-0.04,"
            "format=yuv420p,setsar=1[v%d]"
            % (i, int(320 * foco), zoom, int(dur * FPS),
               LARGURA, ALTURA, FPS, i))

    atual, acumulado = "v0", segmentos[0][1]
    for i in range(1, len(segmentos)):
        filtros.append(
            "[%s][v%d]xfade=transition=fade:duration=%.2f:offset=%.2f[x%d]"
            % (atual, i, TRANSICAO, acumulado - TRANSICAO, i))
        acumulado += segmentos[i][1] - TRANSICAO
        atual = f"x{i}"

    # Tarja de identificacao: so dado confirmado; vazio nao aparece.
    ident = " • ".join(p for p in [local, cidade, pais, data] if p)
    tarja = titulo.replace("'", "").replace(":", " -")[:60]
    ident_esc = ident.replace("'", "").replace(":", " -")[:90]
    filtros.append(
        "[%s]noise=alls=6:allf=t,vignette=angle=PI/4.2,"
        "drawbox=x=0:y=0:w=iw:h=56:color=black:t=fill,"
        "drawbox=x=0:y=ih-56:w=iw:h=56:color=black:t=fill,"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "text='%s':fontsize=28:fontcolor=white:borderw=2:bordercolor=black:"
        "x=48:y=h-120:enable='between(t,%.2f,%.2f)',"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "text='%s':fontsize=22:fontcolor=0xFFD200:borderw=2:bordercolor=black:"
        "x=48:y=18:enable='between(t,%.2f,%.2f)',"
        "fade=t=in:st=0:d=0.8,fade=t=out:st=%.2f:d=1.2,"
        "subtitles=%s:force_style="
        "'FontName=DejaVu Sans,FontSize=20,Bold=1,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,Outline=2,Alignment=2,MarginV=70'[v]"
        % (atual, tarja, INTRO + total_cold, INTRO + total_cold + 6,
           ident_esc, INTRO + total_cold, total - 1,
           total - 1.2, (SAIDA / "legendas.srt").as_posix()))

    # --- Audio de cinema (voz em primeiro plano, resto bem baixo) ---
    n = len(segmentos)
    entradas += [
        "-i", str(SAIDA / "narracao_cold.wav"),
        "-i", str(SAIDA / "narracao_corpo.wav"),
        "-f", "lavfi", "-t", "%.2f" % total, "-i", "sine=frequency=55",
        "-f", "lavfi", "-t", "%.2f" % total, "-i", "sine=frequency=82.41",
        "-f", "lavfi", "-t", "%.2f" % total, "-i", "anoisesrc=d=0.9:c=white:r=1200:a=0.25",
        "-f", "lavfi", "-t", "%.2f" % total, "-i", "sine=frequency=220",
    ]
    # indices: n=cold, n+1=corpo, n+2=drone55, n+3=drone82, n+4=vento(noise), n+5=piano(sine 220)
    filtros.append("[%d:a]volume=1.0[vozcold]" % n)
    filtros.append("[%d:a]adelay=%d|%d[vozcorpo]"
                   % (n + 1, int(inicio_corpo * 1000), int(inicio_corpo * 1000)))
    filtros.append("[%d:a]volume=0.035,lowpass=f=200[g1]" % (n + 2))
    filtros.append("[%d:a]volume=0.020,lowpass=f=200[g2]" % (n + 3))
    filtros.append("[%d:a]volume=0.05,lowpass=f=500,afade=t=in:st=0:d=2,"
                   "afade=t=out:st=%.2f:d=3[vento]" % (n + 4, max(0.0, total - 3)))
    filtros.append("[%d:a]volume=0.012,afade=t=in:st=0:d=3,"
                   "afade=t=out:st=%.2f:d=4[piano]" % (n + 5, max(0.0, total - 4)))
    # Batimento cardiaco: so no cold open (sine grave pulsante via tremolo)
    filtros.append(
        "[%d:a]volume=0.35,tremolo=f=1.1:d=0.85,lowpass=f=300,"
        "afade=t=out:st=%.2f:d=0.8[batimento]" % (n + 2, max(0.0, total_cold - 0.8)))
    filtros.append(
        "[vozcold][vozcorpo][g1][g2][vento][piano][batimento]"
        "amix=inputs=7:duration=longest:dropout_transition=0,"
        "alimiter=limit=0.95[a]" % ())

    comando = [
        "ffmpeg", "-y", "-nostdin", *entradas,
        "-filter_complex", ";".join(filtros),
        "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "21",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "128k", "-t", "%.2f" % total,
        str(SAIDA / "video.mp4"),
    ]
    print("Montando (720p)...")
    subprocess.run(comando, check=True)
    print("VIDEO PRONTO: saida/video.mp4")

    # --- Relatorio qualidade.txt ---
    video = SAIDA / "video.mp4"
    dur_real = duracao_audio(video) if video.exists() else total
    tamanho_mb = round(video.stat().st_size / 1048576, 1) if video.exists() else 0
    try:
        alvo_min = float(os.getenv("DURACAO_MINUTOS", "11") or 11)
    except ValueError:
        alvo_min = 11.0
    dentro_meta = (META_MIN <= dur_real <= META_MAX) if alvo_min == 11 else ((alvo_min * 0.8 * 60) <= dur_real <= (alvo_min * 1.2 * 60))
    maior_reuso = max(uso.values()) if uso else 0
    creditos_path = PASTA_MIDIA / "creditos.txt"
    creditos = creditos_path.read_text(encoding="utf-8")[:3000] \
        if creditos_path.exists() else "nao informado"
    relatorio = [
        "ULTIMO PARADIGMA — RELATORIO DE QUALIDADE",
        f"Titulo: {titulo}",
        f"Duracao: {dur_real:.1f}s ({dur_real/60:.1f} min)",
        f"Meta do canal (8-15 min, ideal 10-12; alvo pedido: {alvo_min:.0f} min): {'SIM' if dentro_meta else 'FORA — confira o roteiro/palavras'}",
        f"Tamanho do arquivo: {tamanho_mb} MB",
        f"Fotos unicas usadas: {len(uso)} de {len(fotos)} disponiveis",
        f"Maior reuso por foto: {maior_reuso}x (limite do plano: {MAX_REUSO}x)",
        f"Planos de imagem: {len(segmentos)}",
        f"Local conferido no mapa: {local} — {cidade} ({km:.1f} km, {lugar_mapa})",
        f"Coordenadas: {lat}, {lon}",
        "Creditos das fotos:",
        creditos,
        "Imagem de satelite: Esri World Imagery (descida zoom 5/9/13/16).",
    ]
    (SAIDA / "qualidade.txt").write_text("\n".join(relatorio) + "\n", encoding="utf-8")
    print("Relatorio: saida/qualidade.txt")


if __name__ == "__main__":
    main()
