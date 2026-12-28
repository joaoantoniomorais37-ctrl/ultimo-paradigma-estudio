import hashlib, io, json, os, re, shutil, unicodedata
import urllib.parse, urllib.request
from PIL import Image

CABECALHO = {"User-Agent": "UltimoParadigmaEstudio/1.0 (canal de documentario)"}
MINIMO = 6
MINIMO_RELEVANTES = 4
PASTA = "saida/midia"
TEMP = "saida/midia_tmp"

def secao(texto, inicio):
    m = re.search(inicio + r"[^\n]*:?\s*\n(.*?)(?=\n[A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-ZÁÉÍÓÚÂÊÔÃÕÇ ]{3,}[^\n]*:|\Z)",
                  texto, re.S)
    return m.group(1).strip() if m else ""

def primeira_linha(texto, inicio):
    valor = (secao(texto, inicio).splitlines() or [""])[0]
    return re.sub(r"^[^:]{0,30}:\s*", "", valor).strip()

def sem_acento(texto):
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower())
                   if unicodedata.category(c) != "Mn")

def licenca_ok(nome):
    n = nome.strip().lower().replace("_", " ")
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

def buscar(termo):
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": termo + " filetype:bitmap", "gsrnamespace": "6",
        "gsrlimit": "30", "prop": "imageinfo",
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
    os.makedirs("saida", exist_ok=True)
    with open("saida/SEM_MIDIA_REAL.txt", "w", encoding="utf-8") as f:
        f.write(motivo + "\n")
    raise SystemExit("BLOQUEADO: " + motivo)

def main():
    with open("saida/pacote.txt", encoding="utf-8") as f:
        pacote = f.read()
    local = primeira_linha(pacote, "LOCAL")
    cidade = primeira_linha(pacote, "CIDADE")
    pais = primeira_linha(pacote, "PAIS") or primeira_linha(pacote, "PAÍS")
    if not local or not cidade:
        bloquear("Pacote sem LOCAL ou CIDADE.")
    buscas = [re.sub(r"^[-*]\s*", "", linha).strip()
              for linha in secao(pacote, "BUSCAS").splitlines() if linha.strip()]
    if not buscas:
        print("AVISO: pacote sem secao BUSCAS, usando local e cidade.")
        buscas = [local, local + " " + cidade, cidade + " " + pais]
    termos = buscas + [local, local + " " + cidade]
    print("Cacando fotos de:", local, "|", cidade, "| termos:", len(termos))

    palavras_chave = set()
    for termo in buscas + [local]:
        for palavra in sem_acento(termo).split():
            if len(palavra) > 3:
                palavras_chave.add(palavra)

    candidatas, vistos = [], set()
    for termo in termos:
        try:
            paginas = buscar(termo)
        except Exception as e:
            print("Busca falhou:", termo, e)
            continue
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
            descricao = campo(meta, "ImageDescription")
            texto = sem_acento(titulo + " " + descricao)
            pontos = sum(3 for p in palavras_chave if p in texto)
            if sem_acento(cidade) in texto:
                pontos += 1
            candidatas.append((pontos, titulo, info, meta, licenca))
        print("Termo:", termo, "| candidatas com licenca ok:", len(candidatas))

    candidatas.sort(key=lambda x: -x[0])
    if os.path.exists(TEMP):
        shutil.rmtree(TEMP)
    os.makedirs(TEMP)

    baixadas, relevantes, hashes, creditos = 0, 0, set(), []
    for pontos, titulo, info, meta, licenca in candidatas:
        if baixadas >= 14:
            break
        url = info.get("thumburl") or info.get("url")
        try:
            req = urllib.request.Request(url, headers=CABECALHO)
            with urllib.request.urlopen(req, timeout=60) as r:
                dados = r.read()
            marca = hashlib.md5(dados).hexdigest()
            if marca in hashes:
                print("Duplicada ignorada:", titulo)
                continue
            img = Image.open(io.BytesIO(dados)).convert("RGB")
            if img.width < 800:
                continue
            hashes.add(marca)
            baixadas += 1
            if pontos >= 3:
                relevantes += 1
            nome = "foto_%02d.jpg" % baixadas
            img.save(os.path.join(TEMP, nome), quality=90)
            creditos.append(
                "%s | %s | Tipo: %s | Autor: %s | Licenca: %s | "
                "Link da licenca: %s | Pagina original: %s"
                % (nome, titulo, classificar(titulo + " " + campo(meta, "ImageDescription")),
                   campo(meta, "Artist")[:80], licenca,
                   campo(meta, "LicenseUrl"), info.get("descriptionurl", "nao informado")))
            print("Foto", baixadas, ":", titulo, "| pontos", pontos, "|", licenca)
        except Exception as e:
            print("Download interrompido ou falhou:", titulo, e)
            continue

    print("Baixadas:", baixadas, "| relevantes ao caso:", relevantes)
    if baixadas < MINIMO:
        shutil.rmtree(TEMP, ignore_errors=True)
        bloquear("Somente %d imagens validas de %s, %s. Minimo: %d. "
                 "Fotos antigas preservadas." % (baixadas, local, cidade, MINIMO))
    if relevantes < MINIMO_RELEVANTES:
        shutil.rmtree(TEMP, ignore_errors=True)
        bloquear("Material generico demais: so %d de %d imagens tem relacao "
                 "com o caso. Fotos antigas preservadas." % (relevantes, baixadas))

    with open(os.path.join(TEMP, "creditos.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(creditos) + "\n")
    if os.path.exists(PASTA):
        shutil.rmtree(PASTA)
    shutil.move(TEMP, PASTA)
    if os.path.exists("saida/SEM_MIDIA_REAL.txt"):
        os.remove("saida/SEM_MIDIA_REAL.txt")
    print("Material aprovado e substituido em", PASTA)

if __name__ == "__main__":
    main()
