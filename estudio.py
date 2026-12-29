
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
ESTÚDIO ÚLTIMO PARADIGMA
Núcleo de pesquisa e roteiro documental.

Não registra um caso como concluído.
A conclusão depende da validação posterior do vídeo.
"""

import json
import os
import re
import sys
import time
import hashlib
import urllib.parse
import urllib.request

from datetime import datetime, timezone
from pathlib import Path


RAIZ = Path(__file__).resolve().parent
SAIDA = RAIZ / "saida"
AGENDA = RAIZ / "agenda.json"

MODELO = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

API = (
    "https://generativelanguage.googleapis.com/v1beta/"
    "models/{modelo}:generateContent"
)


def agora():
    return datetime.now(timezone.utc).isoformat()


def ler_json(caminho, padrao):
    try:
        with caminho.open("r", encoding="utf-8") as arquivo:
            dado = json.load(arquivo)

        return dado if isinstance(dado, dict) else padrao.copy()

    except (OSError, json.JSONDecodeError):
        return padrao.copy()


def salvar_json(caminho, dado):
    caminho.parent.mkdir(parents=True, exist_ok=True)

    temporario = caminho.with_suffix(
        caminho.suffix + ".tmp"
    )

    with temporario.open("w", encoding="utf-8") as arquivo:
        json.dump(
            dado,
            arquivo,
            ensure_ascii=False,
            indent=2
        )

        arquivo.write("\n")

    os.replace(temporario, caminho)


def normalizar(texto):
    texto = str(texto or "").lower()

    texto = re.sub(
        r"[^a-z0-9áéíóúâêôãõç]+",
        " ",
        texto
    )

    return " ".join(texto.split())


def chave_caso(caso):

    pessoa = normalizar(
        caso.get("pessoa_principal", "")
    )

    evento = normalizar(
        caso.get("evento", caso.get("titulo", ""))
    )

    local = normalizar(
        caso.get("local", "")
    )

    base = "|".join([
        pessoa,
        evento,
        local
    ]).strip("|")

    if not base:
        base = normalizar(
            caso.get("titulo", "")
        )

    return hashlib.sha256(
        base.encode("utf-8")
    ).hexdigest()[:16]


def historico(agenda):

    usados = set()

    for item in agenda.get("temas_ja_usados", []) or []:
        usados.add(normalizar(item))

    for item in agenda.get("casos_produzidos", []) or []:

        if isinstance(item, dict):

            usados.add(
                normalizar(item.get("caso", ""))
            )

            usados.add(
                normalizar(item.get("nome_alternativo", ""))
            )

            if item.get("caso_id"):
                usados.add(str(item["caso_id"]))

    for item in agenda.get("casos", []) or []:

        if isinstance(item, dict):

            usados.add(
                normalizar(
                    item.get(
                        "titulo",
                        item.get("caso", "")
                    )
                )
            )

    return {
        item for item in usados if item
    }


def chamar_gemini(instrucao, temperatura=0.55):

    chave = os.getenv(
        "GEMINI_API_KEY",
        ""
    ).strip()

    if not chave:
        raise RuntimeError(
            "Falta configurar o segredo GEMINI_API_KEY no GitHub."
        )

    modelos = [MODELO]

    for alternativo in (
        "gemini-2.5-flash",
        "gemini-2.0-flash"
    ):

        if alternativo not in modelos:
            modelos.append(alternativo)

    ultimo_erro = None

    for modelo in modelos:

        url = API.format(
            modelo=urllib.parse.quote(modelo)
        )

        url += "?key=" + urllib.parse.quote(chave)

        corpo = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": instrucao
                        }
                    ]
                }
            ],
            "generationConfig": {
                "temperature": temperatura,
                "responseMimeType": "application/json",
                "maxOutputTokens": 8192
            }
        }

        requisicao = urllib.request.Request(
            url,
            data=json.dumps(corpo).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "UltimoParadigmaEstudio/2.0"
            },
            method="POST"
        )

        try:

            with urllib.request.urlopen(
                requisicao,
                timeout=120
            ) as resposta:

                dados = json.loads(
                    resposta.read().decode("utf-8")
                )

            partes = (
                dados.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [])
            )

            texto = "\n".join(
                parte.get("text", "")
                for parte in partes
            )

            texto = re.sub(
                r"^\s*```(?:json)?\s*|\s*```\s*$",
                "",
                texto,
                flags=re.I
            )

            return json.loads(texto)

        except Exception as erro:

            ultimo_erro = erro
            time.sleep(2)

    raise RuntimeError(
        f"Não foi possível obter resposta válida do Gemini: {ultimo_erro}"
    )


def verificar_fontes(fontes):

    verificadas = []

    for fonte in fontes:

        if not isinstance(fonte, dict):
            continue

        url = str(
            fonte.get("url", "")
        ).strip()

        if not url.startswith(
            ("https://", "http://")
        ):

            fonte["situacao"] = (
                "URL ausente ou inválida"
            )

            verificadas.append(fonte)
            continue

        try:

            requisicao = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "UltimoParadigmaEstudio/2.0"
                },
                method="GET"
            )

            with urllib.request.urlopen(
                requisicao,
                timeout=18
            ) as resposta:

                fonte["situacao"] = (
                    f"URL acessível (HTTP {resposta.status}); "
                    "conteúdo ainda exige conferência editorial"
                )

                fonte["url_final"] = resposta.geturl()

        except Exception as erro:

            fonte["situacao"] = (
                f"Não verificada: {type(erro).__name__}"
            )

        verificadas.append(fonte)

    return verificadas


def texto_pedido():

    return (
        os.getenv("INPUT_PEDIDO")
        or os.getenv("PEDIDO_VIDEO")
        or ""
    ).strip()


def montar_instrucao(pedido, bloqueados):

    if pedido:

        modo = (
            "PEDIDO PRIORITÁRIO DO USUÁRIO: "
            + pedido
        )

    else:

        modo = (
            "MODO AUTOMÁTICO DIÁRIO: escolha um caso real, "
            "bem documentado, inédito no histórico fornecido."
        )

    return f"""
Você é o núcleo editorial do canal brasileiro
ÚLTIMO PARADIGMA.

Produza tudo em português brasileiro.

{modo}

HISTÓRICO DE CASOS QUE NÃO PODEM SER REPETIDOS:

{json.dumps(sorted(bloqueados), ensure_ascii=False)}

REGRAS EDITORIAIS:

1. Trabalhe com casos reais e documentados.
2. Não invente fatos, datas, documentos ou fontes.
3. Não transforme especulação em fato.
4. Preserve a dignidade das vítimas.
5. Não use sensacionalismo gratuito.
6. Não invente falas ou citações diretas.
7. Identifique claramente hipóteses e controvérsias.
8. Prefira fontes primárias e institucionais.
9. Escreva para narração documental.
10. Mantenha uma narrativa cronológica e envolvente.

ESTRUTURA OBRIGATÓRIA:

Entregue APENAS JSON válido com:

{{
 "titulo": "Título do documentário",
 "subtitulo": "Linha de apoio",
 "pessoa_principal": "Pessoa ou grupo central",
 "evento": "Descrição do acontecimento",
 "local": "Local conhecido",
 "cidade": "Cidade ou vazio",
 "pais": "País",
 "periodo": "Data ou período documentado",
 "resumo": "Resumo factual",
 "duracao_alvo_minutos": 8,
 "palavras_chave_midia": [
   "termos específicos de busca"
 ],
 "fontes": [
   {{
     "nome": "Nome da fonte",
     "url": "https://...",
     "uso": "O que a fonte pode confirmar"
   }}
 ],
 "abertura": "Abertura narrada de 90 a 140 palavras",
 "secoes": [
   {{
     "titulo": "Contexto",
     "texto": "Texto completo"
   }},
   {{
     "titulo": "O acontecimento",
     "texto": "Texto completo"
   }},
   {{
     "titulo": "A investigação",
     "texto": "Texto completo"
   }},
   {{
     "titulo": "As evidências",
     "texto": "Texto completo"
   }},
   {{
     "titulo": "Hipóteses e controvérsias",
     "texto": "Texto completo"
   }},
   {{
     "titulo": "Conclusão",
     "texto": "Texto completo"
   }}
 ],
 "limites_e_duvidas": [
   "Pontos que exigem conferência"
 ]
}}

EXTENSÃO:

Busque aproximadamente 1.000 a 1.400 palavras
no roteiro completo.

Não repita ideias apenas para aumentar o tamanho.

FONTES:

Não invente endereços de sites.

Se não souber a URL exata de uma fonte,
deixe a lista vazia e registre a lacuna.

A resposta deve conter somente JSON válido.
"""


def main():

    SAIDA.mkdir(
        parents=True,
        exist_ok=True
    )

    agenda = ler_json(
        AGENDA,
        {
            "canal": "Último Paradigma",
            "temas_ja_usados": [],
            "casos_produzidos": [],
            "pedidos": []
        }
    )

    bloqueados = historico(agenda)

    pedido = texto_pedido()

    resultado = chamar_gemini(
        montar_instrucao(
            pedido,
            bloqueados
        )
    )

    if (
        not isinstance(resultado, dict)
        or not resultado.get("titulo")
        or not isinstance(resultado.get("secoes"), list)
    ):

        raise RuntimeError(
            "O Gemini não entregou um roteiro no formato esperado."
        )

    resultado["caso_id"] = chave_caso(
        resultado
    )

    titulo_normalizado = normalizar(
        resultado["titulo"]
    )

    if (
        titulo_normalizado in bloqueados
        or resultado["caso_id"] in bloqueados
    ):

        raise RuntimeError(
            "O caso parece repetido. "
            "A produção foi interrompida."
        )

    resultado["fontes"] = verificar_fontes(
        resultado.get("fontes", [])
    )

    resultado["modo"] = (
        "sob_demanda" if pedido
        else "automatico_diario"
    )

    resultado["pedido_original"] = pedido
    resultado["gerado_em"] = agora()
    resultado["status"] = "roteiro_pronto"

    salvar_json(
        SAIDA / "roteiro.json",
        resultado
    )

    linhas = [
        "ÚLTIMO PARADIGMA",
        resultado["titulo"],
        resultado.get("subtitulo", ""),
        "",
        "ABERTURA",
        resultado.get("abertura", "")
    ]

    for secao in resultado["secoes"]:

        linhas.extend([
            "",
            secao.get("titulo", "Seção"),
            secao.get("texto", "")
        ])

    linhas.extend([
        "",
        "FONTES PARA CONFERÊNCIA"
    ])

    for fonte in resultado.get("fontes", []):

        linhas.append(
            f"- {fonte.get('nome', 'Fonte')}: "
            f"{fonte.get('url', '')} | "
            f"{fonte.get('situacao', '')}"
        )

    linhas.extend([
        "",
        "PONTOS QUE EXIGEM CONFERÊNCIA"
    ])

    for item in resultado.get(
        "limites_e_duvidas", []
    ):

        linhas.append(f"- {item}")

    (SAIDA / "pacote.txt").write_text(
        "\n".join(linhas),
        encoding="utf-8"
    )

    print(
        f"Roteiro gerado: {resultado['titulo']}"
    )

    print(
        "A agenda ainda não foi marcada como concluída."
    )


if __name__ == "__main__":

    try:
        main()

    except Exception as erro:

        print(
            f"ERRO NO ESTÚDIO: {erro}",
            file=sys.stderr
        )

        raise
