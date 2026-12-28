import glob, os, re, subprocess, urllib.request
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

MODELO_URL = ("https://huggingface.co/rhasspy/piper-voices/resolve/main/"
              "pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx")
INTRO = 6.0
CORTE = 6.0
TRANSICAO = 0.6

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
    (r"cao\b", "ção"), (r"coes\b", "ções"), (r"oes\b", "ões"),
]

def corrigir(texto):
    for padrao, troca in TROCAS:
        texto = re.sub(padrao, troca, texto, flags=re.I)
    return texto

def secao(texto, inicio):
    m = re.search(inicio + r"[^\n]*:?\s*\n(.*?)(?=\n[A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-ZÁÉÍÓÚÂÊÔÃÕÇ ]{3,}[^\n]*:|\Z)",
                  texto, re.S)
    return m.group(1).strip() if m else ""

def fonte(tamanho):
    for c in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"]:
        if os.path.exists(c):
            return ImageFont.truetype(c, tamanho)
    return ImageFont.load_default()

def duracao(caminho):
    return float(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", caminho]).decode().strip())

def tempo_srt(s):
    ms = int(round(s * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    seg, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, seg, ms)

def baixar_voz():
    os.makedirs("voz", exist_ok=True)
    for sufixo in ["", ".json"]:
        destino = "voz/pt_BR-faber-medium.onnx" + sufixo
        if not os.path.exists(destino):
            req = urllib.request.Request(MODELO_URL + sufixo,
                headers={"User-Agent": "UltimoParadigmaEstudio/1.0"})
            with urllib.request.urlopen(req, timeout=300) as r, open(destino, "wb") as f:
                f.write(r.read())
    return "voz/pt_BR-faber-medium.onnx"

def narrar(texto, caminho):
    modelo = baixar_voz()
    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", texto) if len(f.strip()) > 1]
    pedacos, tempos = [], []
    for i, frase in enumerate(frases):
        pedaco = "saida/pedaco_%03d.wav" % i
        p = subprocess.run(
            ["piper", "--model", modelo, "--length-scale", "1.05",
             "--noise-scale", "0.45", "--noise-w", "0.55",
             "--sentence-silence", "0.3", "--output_file", pedaco],
            input=corrigir(frase).encode("utf-8"), capture_output=True)
        if p.returncode != 0:
            print(p.stderr.decode()[-500:])
            raise SystemExit("A voz falhou numa frase.")
        pedacos.append(pedaco)
        tempos.append((frase, duracao(pedaco)))
    with open("saida/lista_audio.txt", "w") as f:
        for p in pedacos:
            f.write("file '%s'\n" % os.path.basename(p))
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                    "-i", "saida/lista_audio.txt", "-c", "copy", caminho],
                   check=True, capture_output=True)
    for p in pedacos:
        os.remove(p)
    print("Frases narradas:", len(pedacos))
    return tempos

def preparar(caminho, largura, altura, brilho, foco=0.5):
    img = Image.open(caminho).convert("RGB")
    escala = max(largura / img.width, altura / img.height)
    img = img.resize((int(img.width * escala) + 1, int(img.height * escala) + 1))
    x = int((img.width - largura) * foco)
    y = (img.height - altura) // 2
    img = img.crop((x, y, x + largura, y + altura))
    return ImageEnhance.Brightness(img).enhance(brilho)

def quebrar(texto, limite):
    linhas, atual = [], ""
    for p in texto.split():
        if len(atual + " " + p) > limite and atual:
            linhas.append(atual)
            atual = p
        else:
            atual = (atual + " " + p).strip()
    if atual:
        linhas.append(atual)
    return linhas

def main():
    if os.path.exists("saida/SEM_MIDIA_REAL.txt"):
        raise SystemExit("SEM MIDIA REAL: montagem bloqueada.")
    fotos = sorted(glob.glob("saida/midia/foto_*.jpg"))
    if not fotos:
        raise SystemExit("Nenhuma foto real. Montagem bloqueada.")
    print("Fotos:", fotos)

    with open("saida/pacote.txt", encoding="utf-8") as f:
        pacote = f.read()
    capa = secao(pacote, "TEXTO DA CAPA")
    capa = (capa.splitlines() or ["ULTIMO PARADIGMA"])[0]
    capa = re.sub(r"^[^:]{0,30}:\s*", "", capa).strip().upper()[:40]
    titulo = secao(pacote, "TITULO") or secao(pacote, "TÍTULO")
    titulo = (titulo.splitlines() or [capa])[0]
    titulo = re.sub(r"^[^:]{0,30}:\s*", "", titulo).strip()
    if len(titulo) < 5:
        titulo = capa.title()
    roteiro = secao(pacote, "ROTEIRO DA NARRA")
    if not roteiro:
        raise SystemExit("Roteiro nao encontrado.")
    roteiro = re.sub(r"\[[^\]]*\]", "", roteiro)
    roteiro = re.sub(r"\s+", " ", roteiro).strip()
    print("Titulo:", titulo, "| Capa:", capa)

    os.makedirs("saida", exist_ok=True)
    tempos = narrar(roteiro, "saida/narracao.wav")
    total_voz = duracao("saida/narracao.wav")
    total = INTRO + total_voz + 1.5
    print("Voz:", round(total_voz), "s | Video:", round(total), "s")

    img = preparar(fotos[-1], 1280, 720, 0.55)
    d = ImageDraw.Draw(img)
    y = 720 - 90 - len(quebrar(capa, 14)) * 105
    for linha in quebrar(capa, 14):
        d.text((64, y), linha, font=fonte(96), fill=(255, 210, 40),
               stroke_width=4, stroke_fill=(0, 0, 0))
        y += 105
    d.text((64, 44), "ULTIMO PARADIGMA", font=fonte(40),
           fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    img.save("saida/capa.jpg", quality=92)

    img = preparar(fotos[0], 1920, 1080, 0.32)
    d = ImageDraw.Draw(img)
    d.text((960, 360), "ULTIMO PARADIGMA", font=fonte(84),
           fill=(255, 210, 40), stroke_width=3, stroke_fill=(0, 0, 0), anchor="mm")
    d.line([(620, 440), (1300, 440)], fill=(255, 210, 40), width=4)
    y = 530
    for linha in quebrar(titulo.upper(), 32)[:3]:
        d.text((960, y), linha, font=fonte(60), fill=(255, 255, 255),
               stroke_width=3, stroke_fill=(0, 0, 0), anchor="mm")
        y += 82
    img.save("saida/abertura.jpg", quality=92)
    print("Capa e abertura prontas")

    relogio, numero = INTRO, 0
    with open("saida/legendas.srt", "w", encoding="utf-8") as f:
        for frase, dur in tempos:
            partes = quebrar(corrigir(frase), 52)
            passo = dur / len(partes)
            for parte in partes:
                numero += 1
                f.write("%d\n%s --> %s\n%s\n\n" % (
                    numero, tempo_srt(relogio), tempo_srt(relogio + passo), parte))
                relogio += passo
    print("Legendas:", numero)

    n_cortes = max(1, int((total_voz + 1.5) / CORTE) + 1)
    segmentos = [("saida/abertura.jpg", INTRO + TRANSICAO, 0.5)]
    restante = total_voz + 1.5
    for i in range(n_cortes):
        dur = min(CORTE, restante) + TRANSICAO
        segmentos.append((fotos[i % len(fotos)], dur, [0.5, 0.2, 0.8, 0.35, 0.65][i % 5]))
        restante -= CORTE
        if restante <= 0:
            break
    print("Cortes de imagem:", len(segmentos))

    entradas, filtros = [], []
    for i, (foto, dur, foco) in enumerate(segmentos):
        entradas += ["-loop", "1", "-t", "%.2f" % dur, "-i", foto]
        if i == 0:
            zoom = "zoompan=z='min(zoom+0.0012,1.18)'"
        elif i % 2 == 1:
            zoom = "zoompan=z='min(zoom+0.0010,1.16)'"
        else:
            zoom = "zoompan=z='if(eq(on,1),1.16,max(zoom-0.0010,1.0))'"
        filtros.append(
            "[%d:v]scale=2200:1238:force_original_aspect_ratio=increase,"
            "crop=2200:1238:%d:0,format=rgb24,%s:d=%d:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1920x1080:fps=30,"
            "eq=contrast=1.08:saturation=0.82,"
            "colorbalance=rs=-0.04:bs=0.06:rh=0.05:bh=-0.04,"
            "format=yuv420p,setsar=1[v%d]"
            % (i, int(280 * foco), zoom, int(dur * 30), i))

    atual, acumulado = "v0", segmentos[0][1]
    for i in range(1, len(segmentos)):
        filtros.append("[%s][v%d]xfade=transition=fade:duration=%.2f:offset=%.2f[x%d]"
                       % (atual, i, TRANSICAO, acumulado - TRANSICAO, i))
        acumulado += segmentos[i][1] - TRANSICAO
        atual = "x%d" % i

    tarja = titulo.replace("'", "").replace(":", " -")[:60]
    filtros.append(
        "[%s]noise=alls=6:allf=t,vignette=angle=PI/4.2,"
        "drawbox=x=0:y=0:w=iw:h=70:color=black:t=fill,"
        "drawbox=x=0:y=ih-70:w=iw:h=70:color=black:t=fill,"
        "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
        "text='%s':fontsize=34:fontcolor=white:borderw=2:bordercolor=black:"
        "x=64:y=h-150:enable='between(t,%.2f,%.2f)',"
        "fade=t=in:st=0:d=0.8,fade=t=out:st=%.2f:d=1.2,"
        "subtitles=saida/legendas.srt:force_style="
        "'FontName=DejaVu Sans,FontSize=22,Bold=1,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,Outline=2,Alignment=2,MarginV=90'[v]"
        % (atual, tarja, INTRO, INTRO + 5, total - 1.2))

    n = len(segmentos)
    entradas += ["-i", "saida/narracao.wav",
                 "-f", "lavfi", "-t", "%.2f" % total, "-i", "sine=frequency=55",
                 "-f", "lavfi", "-t", "%.2f" % total, "-i", "sine=frequency=82.41",
                 "-f", "lavfi", "-t", "2.5", "-i", "sine=frequency=38"]
    filtros.append("[%d:a]adelay=%d|%d[voz]" % (n, int(INTRO * 1000), int(INTRO * 1000)))
    filtros.append("[%d:a]volume=0.04,lowpass=f=200[g1]" % (n + 1))
    filtros.append("[%d:a]volume=0.025,lowpass=f=200[g2]" % (n + 2))
    filtros.append("[%d:a]volume=0.5,afade=t=out:st=0.2:d=2.2[impacto]" % (n + 3))
    filtros.append("[voz][g1][g2][impacto]amix=inputs=4:duration=longest:"
                   "dropout_transition=0,alimiter=limit=0.95[a]")

    comando = (["ffmpeg", "-y"] + entradas +
               ["-filter_complex", ";".join(filtros),
                "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-pix_fmt", "yuv420p", "-r", "30",
                "-c:a", "aac", "-b:a", "160k", "-t", "%.2f" % total,
                "saida/video.mp4"])
    print("Montando...")
    subprocess.run(comando, check=True)
    print("VIDEO PRONTO: saida/video.mp4")

if __name__ == "__main__":
    main()
