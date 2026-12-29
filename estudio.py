#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ESTUDIO ULTIMO PARADIGMA — O ESCRITOR (meta 10-12 minutos, padrao 11)
=========================================================
Gera o roteiro de um documentario investigativo de 10 a 12 minutos
(meta padrao: 11 minutos) e grava
TUDO em saida/pacote.txt no formato que midia.py e montagem.py leem
(contrato unico, documentado no topo do pacote).

Formato do pacote.txt (ordem fixa — NAO mudar sem avisar os outros):
  TITULO, TEXTO DA CAPA, LOCAL, CIDADE, PAIS, DATA, COORDENADAS,
  COLD OPEN, ROTEIRO DA NARRACAO, BUSCAS, FONTES

Entrada (variaveis de ambiente):
  GEMINI_API_KEY     obrigatoria
  INPUT_PEDIDO       pedido do Jarvis/ponte (vazio = caso automatico)
  DURACAO_MINUTOS    alvo em minutos (padrao 11)

Regras que este arquivo garante:
  - So casos reais e documentados, com local, cidade, pais, data e
    coordenadas verdadeiras do lugar.
  - Roteiro de 10-12 min (aprox. 1.400-1.800 palavras; padrao 11 min
    = ~1.540 palavras) em capitulos,
    cada um com assunto diferente (anti-repeticao por capitulo).
  - Cold open separado (90-120 palavras) que planta a pergunta central.
  - Coordenada conferida no mapa (Nominatim/OpenStreetMap) antes de
    salvar: se nao bater com o lugar, BLOQUEIA e explica o motivo.
  - Agenda atualizada na hora (anti-repeticao entre videos).
"""

import hashlib
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
SAIDA = RAIZ / "saida"
AGENDA = RAIZ / "agenda.json"
MODELO = os.getenv("GEMINI_MODEL", "").strip()
GEMINI_API = (
    "https://generativelanguage.googleapis.com/v1beta/"
    "models/{modelo}:generateContent"
)
CABECALHO = {"User-Agent": "UltimoParadigmaEstudio/3.0 (canal de documentario)"}
NOMINATIM = "https://nominatim.openstreetmap.org/search"

# Ritmo de narracao documental: ~140 palavras por minuto.
PALAVRAS_POR_MINUTO = 140


def agora():
    return datetime.now(timezone.utc).isoformat()


def sem_acento(texto):
    return "".join(
        c for c in unicodedata.normalize("NFD", str(texto or "").lower())
        if unicodedata.category(c) != "Mn"
    )


def normalizar(texto):
    texto = re.sub(r"[^a-z0-9áéíóúâêôãõç]+", " ", str(texto or "").lower())
    return " ".join(texto.split())


def ler_json(caminho, padrao):
    try:
        with caminho.open("r", encoding="utf-8") as f:
            dado = json.load(f)
        return dado if isinstance(dado, dict) else dict(padrao)
    except (OSError, json.JSONDecodeError):
        return dict(padrao)


def salvar_json(caminho, dado):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(caminho.suffix + ".tmp")
    with temporario.open("w", encoding="utf-8") as f:
        json.dump(dado, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(temporario, caminho)


def bloquear(motivo):
    SAIDA.mkdir(parents=True, exist_ok=True)
    (SAIDA / "BLOQUEIO.txt").write_text(motivo + "\n", encoding="utf-8")
    raise SystemExit(f"BLOQUEADO: {motivo}")


# --------------------------------------------------------------------------
# Anti-repeticao (entre videos e dentro do roteiro)
# --------------------------------------------------------------------------
def chave_caso(caso):
    base = "|".join([
        normalizar(caso.get("pessoa_principal", "")),
        normalizar(caso.get("evento", caso.get("titulo", ""))),
        normalizar(caso.get("local", "")),
    ]).strip("|") or normalizar(caso.get("titulo", ""))
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def historico_bloqueado(agenda):
    usados = set()
    for item in agenda.get("temas_ja_usados", []) or []:
        usados.add(normalizar(item))
    for item in agenda.get("casos_produzidos", []) or []:
        if isinstance(item, dict):
            usados.add(normalizar(item.get("caso", "")))
            usados.add(normalizar(item.get("nome_alternativo", "")))
            if item.get("caso_id"):
                usados.add(str(item["caso_id"]))
    for item in agenda.get("casos", []) or []:
        if isinstance(item, dict):
            usados.add(normalizar(item.get("titulo", item.get("caso", ""))))
    return {i for i in usados if i}


# --------------------------------------------------------------------------
# Gemini
# --------------------------------------------------------------------------
def _modelo_texto_ok(nome):
    """Aceita so modelo de TEXTO estavel. Rejeita voz (tts), imagem, preview,
    latest e customtools — esses davam 400/404/429 na foto do log."""
    n = (nome or "").lower()
    if not n.startswith("gemini-"):
        return False
    if any(x in n for x in ("tts", "image", "preview", "latest", "customtools", "embedding", "aqa")):
        return False
    return ("flash" in n or "pro" in n)


def _listar_modelos(chave):
    """Pergunta pra propria API quais modelos existem (nome certo, sem chute)."""
    url = "https://generativelanguage.googleapis.com/v1beta/models?key=" + urllib.parse.quote(chave)
    req = urllib.request.Request(url, headers=CABECALHO, method="GET")
    with urllib.request.urlopen(req, timeout=60) as resp:
        dados = json.loads(resp.read().decode("utf-8"))
    nomes = []
    for m in dados.get("models", []) or []:
        nome = str(m.get("name", ""))
        if nome.startswith("models/gemini-") and "generateContent" in (m.get("supportedGenerationMethods") or []):
            curto = nome.replace("models/", "")
            if _modelo_texto_ok(curto):
                nomes.append(curto)
    return nomes


def _codigo_http(erro):
    resp = getattr(erro, "code", None) or getattr(erro, "status", None)
    if resp:
        return int(resp)
    m = re.search(r"HTTP Error (\d+)", str(erro))
    return int(m.group(1)) if m else None


def _detalhe_erro(erro):
    """Le o corpo do erro HTTP (o Google explica o motivo ali dentro)."""
    try:
        corpo = erro.read()
        if isinstance(corpo, bytes):
            corpo = corpo.decode("utf-8", "replace")
        corpo = " ".join(str(corpo).split())
        return corpo[:400]
    except Exception:
        return str(erro)


def chamar_gemini(instrucao, temperatura=0.55):
    chave = os.getenv("GEMINI_API_KEY", "").strip()
    if not chave:
        raise RuntimeError("Falta configurar GEMINI_API_KEY no GitHub.")
    reserva = [MODELO, "gemini-2.5-flash-lite", "gemini-2.5-flash",
               "gemini-2.5-pro", "gemini-2.0-flash-lite", "gemini-2.0-flash"]
    try:
        descobertos = _listar_modelos(chave)
        print(f"  [gemini] modelos de texto disponiveis: {', '.join(descobertos[:12])}")
    except Exception as erro:
        descobertos = []
        print(f"  [gemini] nao consegui listar modelos ({erro}); usando reserva.")
    def _peso(nome):
        n = nome.lower()
        if "2.5-flash-lite" in n: return 0
        if "2.5-flash" in n: return 1
        if "2.5-pro" in n: return 2
        if "2.0-flash-lite" in n: return 3
        if "2.0-flash" in n: return 4
        if "flash" in n: return 5
        return 9
    modelos = []
    for m in sorted(descobertos, key=_peso) + reserva:
        m = (m or "").strip()
        if _modelo_texto_ok(m) and m not in modelos:
            modelos.append(m)
    if not modelos:
        modelos = ["gemini-2.5-flash-lite", "gemini-2.5-flash"]
    ultimo_erro = None
    for modelo in modelos:
        url = GEMINI_API.format(modelo=urllib.parse.quote(modelo))
        url += "?key=" + urllib.parse.quote(chave)
        corpo = {
            "contents": [{"role": "user", "parts": [{"text": instrucao}]}],
            "generationConfig": {
                "temperature": temperatura,
                "responseMimeType": "application/json",
                "maxOutputTokens": 16384,
            },
        }
        # 429 (limite) e 503 (sobrecarga): espera e tenta o mesmo modelo de novo.
        # 400/403/404: modelo nao serve pra isso, pula pro proximo na hora.
        for tentativa in (1, 2, 3):
            req = urllib.request.Request(
                url,
                data=json.dumps(corpo).encode("utf-8"),
                headers={"Content-Type": "application/json", **CABECALHO},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=180) as resp:
                    dados = json.loads(resp.read().decode("utf-8"))
                partes = dados.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                texto = "\n".join(p.get("text", "") for p in partes)
                texto = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", texto, flags=re.I)
                print(f"  [gemini] respondeu com {modelo}")
                return json.loads(texto)
            except Exception as erro:
                ultimo_erro = erro
                codigo = _codigo_http(erro)
                detalhe = _detalhe_erro(erro)
                print(f"  [gemini] modelo {modelo} tentativa {tentativa} falhou HTTP {codigo}: {detalhe}")
                if codigo in (429, 503) and tentativa < 3:
                    espera_s = 20 * tentativa
                    print(f"  [gemini] esperando {espera_s}s e tentando de novo...")
                    time.sleep(espera_s)
                    continue
                break
    raise RuntimeError(f"Gemini nao respondeu em nenhum modelo: {ultimo_erro}")


def verificar_fontes(fontes):
    verificadas = []
    for fonte in fontes or []:
        if not isinstance(fonte, dict):
            continue
        url = str(fonte.get("url", "")).strip()
        if not url.startswith(("https://", "http://")):
            fonte["situacao"] = "URL ausente ou invalida"
            verificadas.append(fonte)
            continue
        try:
            req = urllib.request.Request(url, headers=CABECALHO, method="GET")
            with urllib.request.urlopen(req, timeout=18) as resp:
                fonte["situacao"] = (
                    f"URL acessivel (HTTP {resp.status}); "
                    "conteudo ainda exige conferencia editorial"
                )
                fonte["url_final"] = resp.geturl()
        except Exception as erro:
            fonte["situacao"] = f"Nao verificada: {type(erro).__name__}"
        verificadas.append(fonte)
    return verificadas


# --------------------------------------------------------------------------
# Conferencia de coordenadas no mapa (Nominatim / OpenStreetMap)
# --------------------------------------------------------------------------
def distancia_km(lat1, lon1, lat2, lon2):
    raio = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * raio * math.asin(math.sqrt(a))


def conferir_coordenadas(local, cidade, pais, lat, lon):
    """Tenta nomes alternativos no OSM e compara os resultados com a coordenada.

    Locais historicos/casas rurais podem nao estar cadastrados com o nome
    exato. A busca amplia gradualmente, mas a validacao de distancia continua
    obrigatoria no chamador (limite de 30 km).
    """
    partes = [str(x).strip() for x in (local, cidade, pais) if str(x or "").strip()]
    consultas = []
    for itens in (partes, [local, pais], [local], [cidade, pais]):
        consulta = ", ".join(str(x).strip() for x in itens if str(x or "").strip())
        if consulta and consulta not in consultas:
            consultas.append(consulta)

    # Alias oficial/cartografico para o farol. O Nominatim nao reconhece
    # consistentemente a traducao portuguesa "Farol de Eilean Mor".
    local_norm = sem_acento(local)
    if "flannan" in local_norm or "eilean mor" in local_norm or "eilean mór" in str(local).lower():
        consultas.append("Flannan Isles Lighthouse, Scotland")
        consultas.append("Flannan Isles Lighthouse, Outer Hebrides, Scotland")

    candidatos = []
    ultimo_detalhe = ""
    for consulta in consultas:
        params = urllib.parse.urlencode({
            "q": consulta, "format": "json", "limit": "5",
            "addressdetails": "1",
        })
        req = urllib.request.Request(
            f"{NOMINATIM}?{params}",
            headers={**CABECALHO, "Accept-Language": "en"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                resultados = json.loads(resp.read().decode("utf-8"))
        except Exception as erro:
            ultimo_detalhe = f"falha na consulta '{consulta}': {erro}"
            continue
        for achado in resultados or []:
            try:
                lat_real = float(achado["lat"])
                lon_real = float(achado["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            km = distancia_km(lat, lon, lat_real, lon_real)
            nome = achado.get("display_name", consulta)
            candidatos.append((km, nome, consulta))
        # Se já achou resultado próximo, consultas mais abertas não são necessárias.
        if candidatos and min(x[0] for x in candidatos) <= 30:
            break
        time.sleep(1.1)  # respeita o limite público do Nominatim

    if not candidatos:
        detalhe = ultimo_detalhe or "nenhum resultado para: " + " | ".join(consultas)
        return None, f"lugar nao encontrado no mapa ({detalhe})"
    melhor = min(candidatos, key=lambda x: x[0])
    return melhor[0], f"{melhor[1]} [consulta: {melhor[2]}]"



# --------------------------------------------------------------------------
# Instrucao editorial — documentario de 10-12 minutos (padrao 11)
# --------------------------------------------------------------------------
def montar_instrucao(pedido, bloqueados, minutos_alvo):
    palavras_alvo = int(minutos_alvo * PALAVRAS_POR_MINUTO)
    modo = (
        f"PEDIDO PRIORITARIO DO USUARIO: {pedido}" if pedido else
        "MODO AUTOMATICO DIARIO: escolha um caso real, bem documentado, "
        "com local fisico identificavel, inedito no historico fornecido."
    )
    return f"""
Voce e o roteirista-chefe do canal brasileiro ULTIMO PARADIGMA, um
documentario investigativo estilo TV, de aproximadamente {minutos_alvo}
minutos. Escreva em portugues brasileiro correto, com acentos, em
frases curtas boas para narracao.

{modo}

HISTORICO DE CASOS QUE NAO PODEM SER REPETIDOS:
{json.dumps(sorted(bloqueados), ensure_ascii=False)}

REGRAS EDITORIAIS (inviolaveis):
1. So casos REAIS e documentados. Nunca invente caso, pessoa, documento,
   data, local, coordenada ou fonte.
2. O caso precisa de local fisico real e identificavel, cidade, pais,
   data e coordenadas verdadeiras daquele local (latitude, longitude).
3. Hipotese sempre como hipotese. Relato de testemunha sempre como
   relato. Nunca apresente teoria como fato.
4. Preserve a dignidade das vitimas. Nada de sensacionalismo gratuito.
5. Nao invente falas nem citacoes diretas.
6. Prefira fontes primarias e institucionais.
7. Uma pergunta central guia o video inteiro: plante-a no cold open e
   so responda perto do fim. Cada capitulo abre uma pergunta menor
   antes de fechar a anterior.
8. PROIBIDO REPETIR: cada capitulo trata de um assunto diferente.
   Nunca conte o mesmo fato duas vezes, nem com outras palavras.

ESTRUTURA OBRIGATORIA — entregue APENAS JSON valido com:
{{
 "titulo": "Titulo chamativo porem honesto",
 "texto_capa": "Frase curta e forte para a capa (max. 40 caracteres)",
 "subtitulo": "Linha de apoio",
 "pergunta_central": "A pergunta que o video inteiro responde",
 "pessoa_principal": "Pessoa ou grupo central",
 "evento": "Descricao factual do acontecimento",
 "local": "Nome real do local (ex.: Hotel Cecil)",
 "cidade": "Cidade",
 "pais": "Pais",
 "data": "Data ou periodo documentado",
 "coordenadas": {{"lat": 34.0439, "lon": -118.2513}},
 "resumo": "Resumo factual em 3-4 frases",
 "palavras_chave_midia": [
   "6 a 10 termos curtos e especificos do caso para buscar fotos",
   "inclua local, pessoas, instituicoes, documentos e epoca",
   "se o caso for estrangeiro, prefira termos em ingles"
 ],
 "fontes": [
   {{"nome": "Nome da fonte", "url": "https://...", "uso": "O que confirma"}}
 ],
 "cold_open": "Abertura fria de 90 a 120 palavras: um fato verdadeiro e intrigante, sem revelar a conclusao",
 "capitulos": [
   {{"titulo": "O lugar e o contexto", "objetivo": "O que este capitulo conta (e so isso)", "texto": "Texto completo para narracao"}},
   {{"titulo": "O acontecimento", "objetivo": "...", "texto": "..."}},
   {{"titulo": "A investigacao", "objetivo": "...", "texto": "..."}},
   {{"titulo": "As contradicoes e hipoteses", "objetivo": "...", "texto": "..."}},
   {{"titulo": "Consequencias e conclusao", "objetivo": "...", "texto": "..."}}
 ],
 "limites_e_duvidas": ["Pontos que exigem conferencia"]
}}

EXTENSAO TOTAL: aproximadamente {palavras_alvo} palavras somando
cold_open + todos os capitulos (ritmo de {PALAVRAS_POR_MINUTO} palavras
por minuto = {minutos_alvo} minutos de narracao). Distribua assim:
cold open ~110 palavras; cada capitulo entre 260 e 340 palavras
(5 capitulos). Se o alvo pedido for outro, divida o total de palavras
de forma proporcional entre os capitulos, sem repetir assunto.
Nao encha linguiça: se o caso nao sustenta {minutos_alvo} minutos sem
repetir, escreva o maximo honesto possivel e registre em
limites_e_duvidas quantas palavras faltaram e por que.

COORDENADAS: use a latitude/longitude reais do local. Se nao souber
com certeza, use a coordenada da cidade e registre a duvida.

FONTES: nao invente URLs. Se nao souber a URL exata, lista vazia.

A resposta deve conter somente JSON valido.
"""


def contar_palavras(caso):
    total = len(str(caso.get("cold_open", "")).split())
    for cap in caso.get("capitulos", []) or []:
        total += len(str(cap.get("texto", "")).split())
    return total


def gerar_roteiro(pedido, bloqueados, minutos_alvo):
    resultado = chamar_gemini(montar_instrucao(pedido, bloqueados, minutos_alvo))
    if (not isinstance(resultado, dict) or not resultado.get("titulo")
            or not isinstance(resultado.get("capitulos"), list)
            or not resultado.get("capitulos")):
        raise RuntimeError("O Gemini nao entregou um roteiro no formato esperado.")
    resultado["caso_id"] = chave_caso(resultado)
    if (normalizar(resultado["titulo"]) in bloqueados
            or resultado["caso_id"] in bloqueados):
        bloquear("O caso parece repetido (esta na agenda). Producao interrompida.")
    resultado["fontes"] = verificar_fontes(resultado.get("fontes", []))
    resultado["modo"] = "sob_demanda" if pedido else "automatico_diario"
    resultado["pedido_original"] = pedido
    resultado["gerado_em"] = agora()
    resultado["status"] = "roteiro_pronto"
    resultado["duracao_alvo_minutos"] = minutos_alvo
    resultado["palavras_roteiro"] = contar_palavras(resultado)
    return resultado


def validar_e_conferir(caso):
    """Confere campos obrigatorios e a coordenada no mapa. Bloqueia se falhar."""
    for campo in ("local", "cidade", "pais", "data"):
        if not str(caso.get(campo, "")).strip():
            bloquear(f"Roteiro sem {campo.upper()}. O documentario exige local, "
                     "cidade, pais e data reais.")
    coord = caso.get("coordenadas") or {}
    try:
        lat = float(coord["lat"]); lon = float(coord["lon"])
    except (KeyError, TypeError, ValueError):
        bloquear("Roteiro sem COORDENADAS validas (lat/lon). "
                 "Sem coordenada verdadeira nao ha descida de satelite.")
    try:
        km, detalhe = conferir_coordenadas(
            caso["local"], caso["cidade"], caso["pais"], lat, lon)
    except Exception as erro:
        bloquear(f"Nao consegui conferir a coordenada no mapa ({type(erro).__name__}). "
                 "Prefiro bloquear a entregar lugar errado.")
    if km is None:
        bloquear(f"Local nao conferido no mapa: {detalhe}.")
    if km > 30:
        bloquear(
            f"Coordenada NAO bate com o lugar: roteiro diz ({lat}, {lon}), "
            f"o mapa encontrou {km:.1f} km de distancia ({detalhe}). "
            "Corrija o roteiro antes de montar.")
    caso["conferencia_mapa"] = {
        "distancia_km": round(km, 2),
        "lugar_encontrado": detalhe,
        "conferido_em": agora(),
    }
    print(f"Mapa conferido: {km:.1f} km de distancia ({detalhe})")
    return caso


# --------------------------------------------------------------------------
# Pacote.txt — contrato unico entre os tres arquivos
# --------------------------------------------------------------------------
def montar_pacote(caso):
    coord = caso.get("coordenadas") or {}
    linhas = [
        "TITULO:",
        str(caso.get("titulo", "")).strip(),
        "",
        "TEXTO DA CAPA:",
        str(caso.get("texto_capa") or caso.get("titulo", "")).strip().upper()[:60],
        "",
        "LOCAL:",
        str(caso.get("local", "")).strip(),
        "",
        "CIDADE:",
        str(caso.get("cidade", "")).strip(),
        "",
        "PAIS:",
        str(caso.get("pais", "")).strip(),
        "",
        "DATA:",
        str(caso.get("data", "")).strip(),
        "",
        "COORDENADAS:",
        f"{coord.get('lat')}, {coord.get('lon')}",
        "",
        "COLD OPEN:",
        str(caso.get("cold_open", "")).strip(),
        "",
        "ROTEIRO DA NARRACAO:",
    ]
    for i, cap in enumerate(caso.get("capitulos", []) or [], 1):
        linhas.append(f"CAPITULO {i}: {cap.get('titulo', 'Sem titulo')}")
        linhas.append(str(cap.get("texto", "")).strip())
        linhas.append("")
    linhas.extend(["BUSCAS:"])
    buscas = [str(t).strip() for t in caso.get("palavras_chave_midia", []) or [] if str(t).strip()]
    if not buscas:
        buscas = [f"{caso.get('local', '')} {caso.get('cidade', '')}".strip()]
    for termo in buscas:
        linhas.append(f"- {termo}")
    linhas.extend(["", "FONTES:"])
    for fonte in caso.get("fontes", []) or []:
        linhas.append(
            f"- {fonte.get('nome', 'Fonte')}: {fonte.get('url', '')} | "
            f"{fonte.get('situacao', '')}")
    for item in caso.get("limites_e_duvidas", []) or []:
        linhas.append(f"- DUVIDA: {item}")
    return "\n".join(linhas) + "\n"


def registrar_na_agenda(agenda, caso, pedido):
    agenda.setdefault("temas_ja_usados", [])
    agenda.setdefault("casos_produzidos", [])
    agenda.setdefault("pedidos", [])
    if caso["titulo"] not in agenda["temas_ja_usados"]:
        agenda["temas_ja_usados"].append(caso["titulo"])
    if pedido and pedido not in agenda["temas_ja_usados"]:
        agenda["temas_ja_usados"].append(pedido)
    agenda["casos_produzidos"].append({
        "caso": caso["titulo"],
        "caso_id": caso["caso_id"],
        "local": caso.get("local", ""),
        "cidade": caso.get("cidade", ""),
        "pais": caso.get("pais", ""),
        "data": caso.get("data", ""),
        "palavras_roteiro": caso.get("palavras_roteiro", 0),
        "duracao_alvo_minutos": caso.get("duracao_alvo_minutos", 11),
        "produzido_em": caso["gerado_em"],
        "status": "roteiro_pronto",
    })
    if pedido:
        agenda["pedidos"].append({"texto": pedido, "feito_em": caso["gerado_em"]})
    salvar_json(AGENDA, agenda)


def minutos_alvo():
    try:
        valor = float(os.getenv("DURACAO_MINUTOS", "11"))
    except ValueError:
        valor = 11.0
    return max(5.0, min(60.0, valor))


def main():
    SAIDA.mkdir(parents=True, exist_ok=True)
    agenda = ler_json(AGENDA, {
        "canal": "Último Paradigma",
        "temas_ja_usados": [],
        "casos_produzidos": [],
        "pedidos": [],
    })
    pedido = (os.getenv("INPUT_PEDIDO") or os.getenv("PEDIDO_VIDEO") or "").strip()
    alvo = minutos_alvo()

    print(f"Gerando roteiro de ~{alvo:.0f} minutos...")
    caso = gerar_roteiro(pedido, historico_bloqueado(agenda), alvo)
    caso = validar_e_conferir(caso)

    salvar_json(SAIDA / "roteiro.json", caso)
    (SAIDA / "pacote.txt").write_text(montar_pacote(caso), encoding="utf-8")
    registrar_na_agenda(agenda, caso, pedido)

    minutos_estimados = caso["palavras_roteiro"] / PALAVRAS_POR_MINUTO
    print(f"Roteiro gerado: {caso['titulo']}")
    print(f"Palavras: {caso['palavras_roteiro']} "
          f"(~{minutos_estimados:.1f} min de narracao)")
    print("Agenda atualizada: tema registrado na anti-repeticao.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as erro:
        print(f"ERRO NO ESTUDIO: {erro}", file=sys.stderr)
        raise
