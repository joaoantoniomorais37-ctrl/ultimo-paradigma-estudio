import glob, os, re, subprocess, urllib.request

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

MODELO_URL = ("https://huggingface.co/rhasspy/piper-voices/resolve/main/"
              "pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx")

def secao(texto, inicio, fins):
    m = re.search(inicio + r":?\s*\n?(.*?)(?=\n(?:" + "|".join(fins) + r"):|\Z)",
                  texto, re.S | re.I)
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
    frases = re.split(r"(?<=[.!?])\s+", texto)
    pedacos = []
    for i, frase in enumerate(frases):
        if len(frase.strip()) < 2:
            continue
        pedaco = "saida/pedaco_%03d.wav" % i
        processo = subprocess.run(
            ["piper", "--model", modelo, "--length-scale", "1.12",
             "--sentence-silence", "0.35", "--output_file", pedaco],
            input=frase.encode("utf-8"), capture_output=True)
        if processo.returncode != 0:
            print(processo.stderr.decode()[-500:])
            raise SystemExit("A voz Piper falhou numa frase.")
        pedacos.append(pedaco)
    print("Frases narradas:", len(pedacos))
    with open("saida/lista_audio.txt", "w") as f:
        for p in pedacos:
            f.write("file '%s'\n" % os.path.basename(p))
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                    "-i", "saida/lista_audio.txt", "-c", "copy", caminho],
                   check=True, capture_output=True)
    for p in pedacos:
        os.remove(p)

def main():
    if os.path.exists("saida/SEM_MIDIA_REAL.txt"):
        raise SystemExit("SEM MIDIA REAL: montagem bloqueada, caso sem foto verdadeira.")
    fotos = sorted(glob.glob("saida/midia/foto_*.jpg"))
    if not fotos:
        raise SystemExit("Nenhuma foto real em saida/midia. Montagem bloqueada.")
    print("Fotos reais:", fotos)

    with open("saida/pacote.txt", encoding="utf-8") as f:
        pacote = f.read()
    roteiro = secao(pacote, "ROTEIRO DA NARRACAO", ["LEGENDAS", "IMAGENS", "AVISOS"])
    if not roteiro:
        roteiro = secao(pacote, "ROTEIRO DA NARRAÇÃO", ["LEGENDAS", "IMAGENS", "AVISOS"])
    capa_texto = secao(pacote, "TEXTO DA CAPA", ["DESCRICAO", "DESCRIÇÃO", "TAGS"])
    capa_texto = (capa_texto.splitlines() or ["ULTIMO PARADIGMA"])[0].strip().upper()[:40]
    legendas = secao(pacote, "LEGENDAS", ["IMAGENS", "AVISOS"])
    linhas = [l.strip(" -*") for l in legendas.splitlines() if len(l.strip()) > 3]
    if not roteiro:
        raise SystemExit("Roteiro nao encontrado no pacote.")
    roteiro_limpo = re.sub(r"\[[^\]]*\]", "", roteiro)
    roteiro_limpo = re.sub(r"\s+", " ", roteiro_limpo).strip()
    print("Roteiro:", len(roteiro_limpo.split()), "palavras | capa:", capa_texto)

    os.makedirs("saida", exist_ok=True)
    print("Narrando com a voz da casa...")
    narrar(roteiro_limpo, "saida/narracao.wav")
    total = duracao_audio("saida/narracao.wav")
    print("Narracao pronta:", round(total), "segundos")

    img = Image.open(fotos[-1]).convert("RGB")
    escala = max(1280 / img.width, 720 / img.height)
    img = img.resize((int(img.width * escala) + 1, int(img.height * escala) + 1))
    x = (img.width - 1280) // 2
    y = (img.height - 720) // 2
    img = img.crop((x, y, x + 1280, y + 720))
    img = ImageEnhance.Brightness(img).enhance(0.55)
    desenho = ImageDraw.Draw(img)
    linhas_capa, atual = [], ""
    for p in capa_texto.split():
        if len(atual + " " + p) > 14 and atual:
            linhas_capa.append(atual)
            atual = p
        else:
            atual = (atual + " " + p).strip()
    if atual:
        linhas_capa.append(atual)
    y = 720 - 90 - len(linhas_capa) * 105
    for linha in linhas_capa:
        desenho.text((64, y), linha, font=fonte(96), fill=(255, 210, 40),
                     stroke_width=4, stroke_fill=(0, 0, 0))
        y += 105
    desenho.text((64, 44), "ULTIMO PARADIGMA", font=fonte(40),
                 fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
    img.save("saida/capa.jpg", quality=92)
    print("Capa pronta: saida/capa.jpg")

    if not linhas:
        linhas = [roteiro_limpo[i:i + 60] for i in range(0, len(roteiro_limpo), 60)]
    passo = total / len(linhas)
    with open("saida/legendas.srt", "w", encoding="utf-8") as f:
        for i, linha in enumerate(linhas):
            f.write("%d\n%s --> %s\n%s\n\n" % (
                i + 1, tempo_srt(i * passo), tempo_srt((i + 1) * passo), linha))
    print("Legendas prontas:", len(linhas), "falas")

    por_foto = total / len(fotos)
    entradas, filtros = [], []
    for i, foto in enumerate(fotos):
        entradas += ["-loop", "1", "-t", "%.2f" % por_foto, "-i", foto]
        filtros.append(
            "[%d:v]scale=1920:1080:force_original_aspect_ratio=increase,"
            "crop=1920:1080,zoompan=z='min(zoom+0.0008,1.12)':d=%d:"
            "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1920x1080:fps=30,"
            "eq=brightness=-0.08:saturation=0.75,setsar=1[v%d]"
            % (i, int(por_foto * 30), i))
    concat = "".join("[v%d]" % i for i in range(len(fotos)))
    filtros.append(concat + "concat=n=%d:v=1:a=0[base]" % len(fotos))
    filtros.append("[base]subtitles=saida/legendas.srt:force_style="
                   "'FontName=DejaVu Sans,FontSize=22,Bold=1,PrimaryColour=&HFFFFFF,"
                   "OutlineColour=&H000000,Outline=2,Alignment=2,MarginV=48'[v]")
    comando = (["ffmpeg", "-y"] + entradas +
               ["-i", "saida/narracao.wav", "-filter_complex", ";".join(filtros),
                "-map", "[v]", "-map", "%d:a" % len(fotos),
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-c:a", "aac", "-b:a", "160k", "-shortest",
                "saida/video.mp4"])
    print("Montando o video...")
    subprocess.run(comando, check=True)
    print("VIDEO PRONTO: saida/video.mp4")

if __name__ == "__main__":
    main()
