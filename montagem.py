import glob, os, re, subprocess, urllib.request

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

MODELO_URL = ("https://huggingface.co/rhasspy/piper-voices/resolve/main/"
              "pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx")
ABERTURA = 3.5
TRANSICAO = 0.8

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

def duracao_audio(caminho):
    saida = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", caminho]).decode().strip()
    return float(saida)

def tempo_srt(segundos):
    ms = int(round(segundos * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)

def baixar_voz():
    os.makedirs("voz", exist_ok=True)
    for sufixo in ["", ".json"]:
        destino = "voz/pt_BR-faber-medium.onnx" + sufixo
        if not os.path.exists(destino):
            print("Baixando a voz brasileira", sufixo or "(modelo)", "...")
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
        processo = subprocess.run(
            ["piper", "--model", modelo, "--length-scale", "1.12",
             "--sentence-silence", "0.35", "--output_file", pedaco],
            input=frase.encode("utf-8"), capture_output=True)
        if processo.returncode != 0:
            print(processo.stderr.decode()[-500:])
            raise SystemExit("A voz Piper falhou numa frase.")
        pedacos.append(pedaco)
        tempos.append((frase, duracao_audio(pedaco)))
    print("Frases narradas:", len(pedacos))
    with open("saida/lista_audio.txt", "w") as f:
        for p in pedacos:
            f.write("file '%s'\n" % os.path.basename(p))
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                    "-i", "saida/lista_audio.txt", "-c", "copy", caminho],
                   check=True, capture_output=True)
    for p in pedacos:
        os.remove(p)
    return tempos

def preparar_foto(caminho, largura, altura, brilho):
    img = Image.open(caminho).convert("RGB")
    escala = max(largura / img.width, altura / img.height)
    img = img.resize((int(img.width * escala) + 1, int(img.height * escala) + 1))
    x = (img.width - largura) // 2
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
        raise SystemExit("SEM MIDIA REAL: montagem bloqueada, caso sem foto verdadeira.")
    fotos = sorted(glob.glob("saida/midia/foto_*.jpg"))
    if not fotos:
        raise SystemExit("Nenhuma foto real em saida/midia. Montagem bloqueada.")
    print("Fotos reais:", fotos)

    with open("saida/pacote.txt", encoding="utf-8") as f:
        pacote = f.read()
    titulo = (secao(pacote, "TITULO").splitlines() or [""])[0].strip()
    if not titulo:
        titulo = (secao(pacote, "TÍTULO").splitlines() or ["ULTIMO PARADIGMA"])[0].strip()
    roteiro = secao(pacote, "ROTEIRO DA NARRA")
    capa_texto = secao(pacote, "TEXTO DA CAPA")
    capa_texto = (capa_texto.splitlines() or ["ULTIMO PARADIGMA"])[0].strip().upper()[:40]
    if not roteiro:
        raise SystemExit("Roteiro nao encontrado no pacote.")
    roteiro_limpo = re.sub(r"\[[^\]]*\]", "", roteiro)
    roteiro_limpo = re.sub(r"\s+", " ", roteiro_limpo).strip()
    print("Titulo:", titulo)
    print("Roteiro:", len(roteiro_limpo.split()), "palavras | capa:", capa_texto)

    os.makedirs("saida", exist_ok=True)
    print("Narrando com a voz da casa...")
    tempos = narrar(roteiro_limpo, "saida/narracao.wav")
    total_voz = duracao_audio("saida/narracao.wav")
    total = ABERTURA + total_voz + 1.0
    print("Narracao:", round(total_voz), "s | video:", round(total), "s")

    img = preparar_foto(fotos[-1], 1280, 720, 0.55)
    desenho = ImageDraw.Draw(img)
    y = 720 - 90 - len(quebrar(capa_texto, 14)) * 105
    for linha in quebrar(capa_texto, 14):
        desenho.text((64, y), linha, font=fonte(96), fill=(255, 210, 40),
                     stroke_width=4, stroke_fill=(0, 0, 0))
        y += 105
    desenho.text((64, 44), "ULTIMO PARADIGMA", font=fonte(40),
                 fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    img.save("saida/capa.jpg", quality=92)
    print("Capa pronta")

    img = preparar_foto(fotos[0], 1920, 1080, 0.35)
    desenho = ImageDraw.Draw(img)
    desenho.text((960, 380), "ULTIMO PARADIGMA", font=fonte(72),
                 fill=(255, 210, 40), stroke_width=3, stroke_fill=(0, 0, 0),
                 anchor="mm")
    desenho.line([(660, 450), (1260, 450)], fill=(255, 210, 40), width=4)
    y = 540
    for linha in quebrar(titulo.upper(), 34)[:3]:
        desenho.text((960, y), linha, font=fonte(58),
                     fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0),
                     anchor="mm")
        y += 78
    img.save("saida/abertura.jpg", quality=92)
    print("Abertura pronta")

    relogio = ABERTURA
    numero = 0
    with open("saida/legendas.srt", "w", encoding="utf-8") as f:
        for frase, duracao in tempos:
            pedacos = quebrar(frase, 52)
            passo = duracao / len(pedacos)
            for pedaco in pedacos:
                numero += 1
                f.write("%d\n%s --> %s\n%s\n\n" % (
                    numero, tempo_srt(relogio), tempo_srt(relogio + passo), pedaco))
                relogio += passo
    print("Legendas casadas com a voz:", numero, "falas")

    segmentos = [("saida/abertura.jpg", ABERTURA + TRANSICAO)]
    por_foto = (total_voz + 1.0) / len(fotos)
    for foto in fotos:
        segmentos.append((foto, por_foto + TRANSICAO))

    entradas, filtros = [], []
    for i, (foto, duracao) in enumerate(segmentos):
        entradas += ["-loop", "1", "-t", "%.2f" % duracao, "-i", foto]
        if i == 0:
            zoom = "zoompan=z='min(zoom+0.0006,1.08)'"
        elif i % 2 == 1:
            zoom = "zoompan=z='min(zoom+0.0010,1.15)'"
        else:
            zoom = "zoompan=z='if(eq(on,1),1.15,max(zoom-0.0010,1.0))'"
        filtros.append(
            "[%d:v]scale=1920:1080:force_original_aspect_ratio=increase,"
            "crop=1920:1080,format=rgb24,%s:d=%d:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1920x1080:fps=30,"
            "format=yuv420p,setsar=1[v%d]"
            % (i, zoom, int(duracao * 30), i))

    atual, acumulado = "v0", segmentos[0][1]
    for i in range(1, len(segmentos)):
        destino = "x%d" % i
        filtros.append("[%s][v%d]xfade=transition=fade:duration=%.2f:offset=%.2f[%s]"
                       % (atual, i, TRANSICAO, acumulado - TRANSICAO, destino))
        acumulado += segmentos[i][1] - TRANSICAO
        atual = destino

    filtros.append("[%s]vignette=angle=PI/4.2,"
                   "fade=t=in:st=0:d=1.2,fade=t=out:st=%.2f:d=1.2,"
                   "subtitles=saida/legendas.srt:force_style="
                   "'FontName=DejaVu Sans,FontSize=22,Bold=1,PrimaryColour=&H00FFFFFF,"
                   "OutlineColour=&H00000000,Outline=2,Alignment=2,MarginV=48'[v]"
                   % (atual, total - 1.2))

    n = len(segmentos)
    entradas += ["-i", "saida/narracao.wav",
                 "-f", "lavfi", "-t", "%.2f" % total, "-i", "sine=frequency=55",
                 "-f", "lavfi", "-t", "%.2f" % total, "-i", "sine=frequency=82.41"]
    filtros.append("[%d:a]adelay=%d|%d,volume=1.0[voz]" % (n, int(ABERTURA * 1000), int(ABERTURA * 1000)))
    filtros.append("[%d:a]volume=0.05,lowpass=f=200[grave1]" % (n + 1))
    filtros.append("[%d:a]volume=0.03,lowpass=f=200[grave2]" % (n + 2))
    filtros.append("[voz][grave1][grave2]amix=inputs=3:duration=longest:"
                   "dropout_transition=0,alimiter=limit=0.95[a]")

    comando = (["ffmpeg", "-y"] + entradas +
               ["-filter_complex", ";".join(filtros),
                "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-pix_fmt", "yuv420p", "-r", "30",
                "-c:a", "aac", "-b:a", "160k", "-t", "%.2f" % total,
                "saida/video.mp4"])
    print("Montando o video com abertura, transicoes e clima...")
    subprocess.run(comando, check=True)
    print("VIDEO PRONTO: saida/video.mp4")

if __name__ == "__main__":
    main()
