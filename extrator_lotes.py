#!/usr/bin/env python3
"""
Extrator de Markdown em Lotes a partir de PDFs (Livros, Artigos, Teses e Relatórios)
Utiliza PyMuPDF para indexação de páginas e Docling para conversão com IA.
Otimizado para execução em CPU e GPU, compatível com Windows 11 e Linux.

Estrutura de pastas:
- Entrada: 'entrada/' (ou arquivo/pasta informado na linha de comando)
- Saída: 'saida/[subpasta/]<nome_do_pdf>/<nome_do_pdf>_paginas_X_a_Y.md'
"""

import os
import re
import sys
import time
import argparse
import unicodedata
from pathlib import Path

# Tentativa de importação com mensagens educativas (usa pymupdf preferencialmente)
try:
    # pyrefly: ignore [missing-import]
    import pymupdf as fitz
except ImportError:
    try:
        # pyrefly: ignore [missing-import]
        import fitz
    except ImportError:
        fitz = None

try:
    # pyrefly: ignore [missing-import]
    from docling.document_converter import DocumentConverter
except ImportError:
    DocumentConverter = None


def criar_conversor(forcar_cpu: bool = False, forcar_gpu: bool = False, num_threads: int | None = None):
    """
    Inicializa o DocumentConverter configurando opções de aceleração (CPU / GPU / Threads).
    Fallback automático para inicialização padrão caso haja variação de versão do Docling.
    """
    gpu_disponivel = False
    nome_gpu = None
    try:
        # pyrefly: ignore [missing-import]
        import torch
        if torch.cuda.is_available():
            gpu_disponivel = True
            nome_gpu = torch.cuda.get_device_name(0)
    except Exception:
        pass

    if forcar_cpu:
        print("[⚙️] Modo forçado: Executando exclusivamente em CPU (--cpu).")
    elif gpu_disponivel:
        print(f"[🚀] Aceleração por GPU ativada: {nome_gpu}")
    elif forcar_gpu:
        print("[!] Aviso: '--gpu' foi solicitada, mas nenhuma GPU CUDA foi encontrada pelo PyTorch.")
        print("    Para ativar sua GPU NVIDIA, instale o PyTorch com suporte a CUDA:")
        print("    pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124\n")
    else:
        print("[ℹ️] Nenhuma GPU CUDA detectada pelo PyTorch. Executando em CPU.")

    try:
        # pyrefly: ignore [missing-import]
        from docling.document_converter import DocumentConverter, PdfFormatOption
        # pyrefly: ignore [missing-import]
        from docling.datamodel.base_models import InputFormat
        # pyrefly: ignore [missing-import]
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        # pyrefly: ignore [missing-import]
        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions

        pipeline_options = PdfPipelineOptions()

        if forcar_cpu:
            dispositivo = AcceleratorDevice.CPU
        elif gpu_disponivel or forcar_gpu:
            dispositivo = AcceleratorDevice.CUDA
        else:
            dispositivo = AcceleratorDevice.AUTO

        acc_kwargs = {"device": dispositivo}
        if num_threads and num_threads > 0:
            acc_kwargs["num_threads"] = num_threads

        pipeline_options.accelerator_options = AcceleratorOptions(**acc_kwargs)

        return DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
            }
        )
    except Exception as e:
        if forcar_cpu or forcar_gpu or num_threads:
            print(f"[i] Aviso ao configurar acelerador ({e}). Utilizando inicialização padrão...")
        # pyrefly: ignore [missing-import]
        from docling.document_converter import DocumentConverter
        return DocumentConverter()


def calcular_pasta_saida(pdf_path: str, pasta_entrada: str = "entrada", pasta_saida_raiz: str = "saida", pasta_origem: str | None = None) -> str:
    """
    Calcula o diretório de saída preservando subpastas relativas à pasta de entrada
    (ex: entrada/busca_anterioridade/doc.pdf -> saida/busca_anterioridade/doc/).
    """
    abs_pdf = os.path.abspath(pdf_path)
    abs_entrada = os.path.abspath(pasta_entrada)
    nome_base = os.path.splitext(os.path.basename(abs_pdf))[0]

    try:
        dentro_de_entrada = os.path.commonpath([abs_pdf, abs_entrada]) == abs_entrada
    except ValueError:
        dentro_de_entrada = False

    if dentro_de_entrada:
        rel_dir = os.path.relpath(os.path.dirname(abs_pdf), abs_entrada)
        if rel_dir in ("", "."):
            return os.path.join(pasta_saida_raiz, nome_base)
        return os.path.join(pasta_saida_raiz, rel_dir, nome_base)

    if pasta_origem:
        abs_origem = os.path.abspath(pasta_origem)
        nome_origem = os.path.basename(abs_origem)
        rel_dir = os.path.relpath(os.path.dirname(abs_pdf), abs_origem)
        if rel_dir in ("", "."):
            return os.path.join(pasta_saida_raiz, nome_origem, nome_base)
        return os.path.join(pasta_saida_raiz, nome_origem, rel_dir, nome_base)

    return os.path.join(pasta_saida_raiz, nome_base)


def listar_pdfs_em_pasta(pasta: str) -> list[str]:
    """
    Lista todos os arquivos PDF dentro de uma pasta (incluindo subpastas) em ordem alfabética.
    """
    pdfs = []
    for raiz, dirs, arquivos in os.walk(pasta):
        dirs.sort()
        for f in sorted(arquivos):
            if f.lower().endswith(".pdf"):
                caminho = os.path.join(raiz, f)
                if os.path.isfile(caminho):
                    pdfs.append(caminho)
    return pdfs


def processar_pdf(pdf_path: str, converter, tamanho_lote: int, pasta_entrada: str = "entrada", pasta_origem: str | None = None):
    """
    Processa um único arquivo PDF em lotes, salvando os resultados em:
    saida/[subpasta/]<nome_do_pdf>/<nome_do_pdf>_paginas_X_a_Y.md
    """
    nome_base = os.path.splitext(os.path.basename(pdf_path))[0]
    pasta_saida = calcular_pasta_saida(pdf_path, pasta_entrada=pasta_entrada, pasta_origem=pasta_origem)
    os.makedirs(pasta_saida, exist_ok=True)

    print("\n" + "=" * 60)
    print(f"📄 DOCUMENTO: {os.path.basename(pdf_path)}")
    print(f"📁 DESTINO: {os.path.abspath(pasta_saida)}")
    print("=" * 60)

    # 1. Leitura do total de páginas com PyMuPDF
    print("Lendo a quantidade total de páginas...")
    try:
        doc = fitz.open(pdf_path)
        total_paginas = doc.page_count
        doc.close()
    except Exception as e:
        print(f"[!] Erro ao abrir o PDF '{pdf_path}' com PyMuPDF: {e}")
        return False

    print(f"Total de páginas detectadas: {total_paginas}")

    total_lotes = (total_paginas + tamanho_lote - 1) // tamanho_lote
    print(f"Tamanho do lote: {tamanho_lote} páginas por arquivo")
    print(f"Total de lotes calculados: {total_lotes}")

    # 2. Loop de processamento em lotes
    lote_num = 1
    lotes_sucesso = 0
    lotes_falha = 0
    tempo_inicio_doc = time.time()

    for pagina_inicial in range(1, total_paginas + 1, tamanho_lote):
        pagina_final = min(pagina_inicial + tamanho_lote - 1, total_paginas)

        nome_arquivo = f"{nome_base}_paginas_{pagina_inicial}_a_{pagina_final}.md"
        caminho_arquivo = os.path.join(pasta_saida, nome_arquivo)

        pct = (pagina_final / total_paginas) * 100
        print(f"\n[+] [Lote {lote_num}/{total_lotes}] Páginas {pagina_inicial} até {pagina_final} ({pct:.1f}%)...")
        tempo_inicio_lote = time.time()

        try:
            # Extrai o lote atual de páginas com Docling
            conv_res = converter.convert(pdf_path, page_range=(pagina_inicial, pagina_final))

            # Salva o arquivo Markdown gerado
            with open(caminho_arquivo, "w", encoding="utf-8") as arquivo:
                arquivo.write(conv_res.document.export_to_markdown())

            tempo_lote = time.time() - tempo_inicio_lote
            tamanho_kb = os.path.getsize(caminho_arquivo) / 1024
            print(f"[-] Lote concluído em {tempo_lote:.1f}s ({tamanho_kb:.1f} KB)")
            print(f"    Salvo como: {caminho_arquivo}")
            lotes_sucesso += 1

        except Exception as e:
            print(f"[!] Erro ao processar o lote {pagina_inicial}-{pagina_final}: {e}")
            lotes_falha += 1
            continue
        finally:
            lote_num += 1

    tempo_doc = time.time() - tempo_inicio_doc
    print(f"\n[✓] Concluído '{nome_base}' em {tempo_doc:.1f}s ({lotes_sucesso}/{total_lotes} lotes salvos)")
    if lotes_falha > 0:
        print(f"[!] Lotes com falha: {lotes_falha}")
    return True


def sanitizar_nome_arquivo(texto: str, max_len: int = 80) -> str:
    """
    Converte um título de capítulo em um nome de arquivo seguro para Linux e Windows.
    """
    normalizado = unicodedata.normalize("NFKD", texto)
    sem_acentos = "".join(c for c in normalizado if not unicodedata.combining(c))
    limpo = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", sem_acentos)
    limpo = re.sub(r"[^A-Za-z0-9._ -]+", "", limpo)
    limpo = re.sub(r"\s+", "_", limpo.strip())
    limpo = re.sub(r"_+", "_", limpo).strip("._-")
    if not limpo:
        limpo = "capitulo"
    return limpo[:max_len].rstrip("._-")


def extrair_capitulos_toc(pdf_path: str, nivel_toc: int | None = None) -> tuple[list[dict], str]:
    """
    Lê o sumário embutido (TOC/bookmarks) do PDF via PyMuPDF e calcula os intervalos
    de páginas de cada capítulo. Retorna (lista_capitulos, motivo_status).
    Caso o PDF não tenha sumário utilizável, retorna ([], motivo) para acionar fallback.
    """
    try:
        doc = fitz.open(pdf_path)
        total_paginas = doc.page_count
        toc = doc.get_toc()
        doc.close()
    except Exception as e:
        return [], f"Erro ao ler sumário com PyMuPDF: {e}"

    if not toc:
        return [], "PDF não possui sumário (TOC) embutido"

    entradas_validas = [
        (lvl, titulo.strip(), int(pag))
        for lvl, titulo, pag in toc
        if titulo and titulo.strip() and 1 <= int(pag) <= total_paginas
    ]
    if len(entradas_validas) < 2:
        return [], "Sumário (TOC) possui menos de 2 entradas válidas"

    if nivel_toc is not None:
        selecionadas = [(titulo, pag) for lvl, titulo, pag in entradas_validas if lvl == nivel_toc]
        if len(selecionadas) < 2:
            return [], f"Nível {nivel_toc} do sumário possui menos de 2 entradas válidas"
        origem_info = f"TOC nível {nivel_toc}"
    else:
        nivel_base = min(lvl for lvl, _, _ in entradas_validas)
        padrao_parte = re.compile(r"^(part|parte)\b", re.IGNORECASE)

        selecionadas = []
        expandiu_partes = False
        i = 0
        while i < len(entradas_validas):
            lvl, titulo, pag = entradas_validas[i]
            if lvl == nivel_base:
                # Se for uma "Part/Parte" com subcapítulos no nível seguinte, promove os capítulos
                if padrao_parte.match(titulo):
                    filhos = []
                    j = i + 1
                    while j < len(entradas_validas) and entradas_validas[j][0] > nivel_base:
                        if entradas_validas[j][0] == nivel_base + 1:
                            filhos.append((entradas_validas[j][1], entradas_validas[j][2]))
                        j += 1
                    if filhos:
                        selecionadas.extend(filhos)
                        expandiu_partes = True
                        i = j
                        continue
                selecionadas.append((titulo, pag))
            i += 1

        origem_info = (
            f"TOC nível {nivel_base} (com capítulos de Part/Parte no nível {nivel_base + 1})"
            if expandiu_partes
            else f"TOC nível {nivel_base}"
        )

    # Mantém apenas entradas com páginas em ordem não-decrescente e sem duplicatas idênticas
    ordenadas = []
    ultima_pagina = 0
    for titulo, pag in selecionadas:
        if pag < ultima_pagina:
            continue
        if ordenadas and ordenadas[-1] == (titulo, pag):
            continue
        ordenadas.append((titulo, pag))
        ultima_pagina = pag

    if len(ordenadas) < 2:
        return [], "Sumário possui menos de 2 capítulos sequenciais válidos"

    # Monta os intervalos de páginas de cada capítulo
    capitulos = []
    primeira_pagina = ordenadas[0][1]
    if primeira_pagina > 1:
        capitulos.append({
            "titulo": "Pre-Textual",
            "pagina_inicial": 1,
            "pagina_final": primeira_pagina - 1,
            "compartilha_pagina": False,
        })

    for idx, (titulo, pag_ini) in enumerate(ordenadas):
        if idx + 1 < len(ordenadas):
            prox_pag = ordenadas[idx + 1][1]
            if prox_pag > pag_ini:
                pag_fim = prox_pag - 1
                compartilha = False
            else:
                pag_fim = pag_ini
                compartilha = True
        else:
            pag_fim = total_paginas
            compartilha = False

        compartilha_com_anterior = (
            len(capitulos) > 0 and capitulos[-1]["pagina_final"] == pag_ini
        )
        capitulos.append({
            "titulo": titulo,
            "pagina_inicial": pag_ini,
            "pagina_final": pag_fim,
            "compartilha_pagina": compartilha or compartilha_com_anterior,
        })

    # Validação de cobertura (evita TOCs mal estruturados onde quase o livro inteiro cai num único item)
    if nivel_toc is None and total_paginas >= 100:
        maior_cap = max(c["pagina_final"] - c["pagina_inicial"] + 1 for c in capitulos)
        if maior_cap / total_paginas > 0.75:
            return [], (
                f"Sumário (TOC) inconsistente: uma única seção abrange "
                f"{maior_cap}/{total_paginas} páginas (tente --nivel-toc ou use o fallback por lotes)"
            )

    for num, cap in enumerate(capitulos, 1):
        cap["indice"] = num

    return capitulos, f"{len(capitulos)} capítulo(s) detectado(s) via {origem_info}"


def listar_capitulos_pdf(pdf_path: str, nivel_toc: int | None = None):
    """
    Exibe uma prévia rápida dos capítulos detectados em um PDF (sem inicializar a IA/GPU).
    """
    nome_doc = os.path.basename(pdf_path)
    capitulos, status = extrair_capitulos_toc(pdf_path, nivel_toc=nivel_toc)

    print("\n" + "=" * 60)
    print(f"📄 DOCUMENTO: {nome_doc}")
    print(f"📑 RESULTADO: {status}")
    print("=" * 60)

    if not capitulos:
        print("    ↳ Ação no modo --por-capitulo: fallback automático para lotes de páginas (--lote).")
        return

    largura = max(2, len(str(len(capitulos))))
    for cap in capitulos:
        qtd = cap["pagina_final"] - cap["pagina_inicial"] + 1
        aviso = " [compartilha página de transição]" if cap["compartilha_pagina"] else ""
        print(
            f"  {cap['indice']:0{largura}d}. {cap['titulo']} "
            f"(pág. {cap['pagina_inicial']}–{cap['pagina_final']}, {qtd} pág.){aviso}"
        )


def processar_pdf_por_capitulos(
    pdf_path: str,
    converter,
    tamanho_lote: int,
    pasta_entrada: str = "entrada",
    pasta_origem: str | None = None,
    nivel_toc: int | None = None,
):
    """
    Processa um PDF separando os arquivos Markdown por capítulo usando o sumário (TOC).
    Sempre aplica fallback automático para processar_pdf (lotes de páginas) caso o PDF
    não possua sumário utilizável.
    Capítulos maiores que 'tamanho_lote' páginas são processados em sub-lotes internos
    para proteger a memória e unidos em um único arquivo .md do capítulo.
    """
    capitulos, status = extrair_capitulos_toc(pdf_path, nivel_toc=nivel_toc)

    if not capitulos:
        print(f"\n[i] {os.path.basename(pdf_path)}: {status}.")
        print("[↪] Aplicando fallback automático para extração por lotes de páginas...")
        return processar_pdf(
            pdf_path,
            converter,
            tamanho_lote,
            pasta_entrada=pasta_entrada,
            pasta_origem=pasta_origem,
        )

    nome_base = os.path.splitext(os.path.basename(pdf_path))[0]
    pasta_saida = calcular_pasta_saida(pdf_path, pasta_entrada=pasta_entrada, pasta_origem=pasta_origem)
    os.makedirs(pasta_saida, exist_ok=True)

    print("\n" + "=" * 60)
    print(f"📄 DOCUMENTO: {os.path.basename(pdf_path)}")
    print(f"📁 DESTINO: {os.path.abspath(pasta_saida)}")
    print(f"📑 MODO: Por capítulo ({status})")
    print("=" * 60)

    largura = max(2, len(str(len(capitulos))))
    caps_sucesso = 0
    caps_falha = 0
    tempo_inicio_doc = time.time()

    for cap in capitulos:
        idx = cap["indice"]
        titulo = cap["titulo"]
        pag_ini = cap["pagina_inicial"]
        pag_fim = cap["pagina_final"]
        qtd_paginas = pag_fim - pag_ini + 1

        slug = sanitizar_nome_arquivo(titulo)
        nome_arquivo = f"{idx:0{largura}d}_{slug}_p{pag_ini}_a_{pag_fim}.md"
        caminho_arquivo = os.path.join(pasta_saida, nome_arquivo)

        aviso = " [página compartilhada]" if cap["compartilha_pagina"] else ""
        print(
            f"\n[+] [Capítulo {idx}/{len(capitulos)}] {titulo} "
            f"(Páginas {pag_ini} até {pag_fim} — {qtd_paginas} pág.){aviso}..."
        )
        tempo_inicio_cap = time.time()

        try:
            partes_md = []
            for sub_ini in range(pag_ini, pag_fim + 1, tamanho_lote):
                sub_fim = min(sub_ini + tamanho_lote - 1, pag_fim)
                if qtd_paginas > tamanho_lote:
                    print(f"    ↳ Sub-lote de proteção de memória: páginas {sub_ini} até {sub_fim}...")
                conv_res = converter.convert(pdf_path, page_range=(sub_ini, sub_fim))
                partes_md.append(conv_res.document.export_to_markdown())

            with open(caminho_arquivo, "w", encoding="utf-8") as arquivo:
                arquivo.write("\n\n".join(partes_md))

            tempo_cap = time.time() - tempo_inicio_cap
            tamanho_kb = os.path.getsize(caminho_arquivo) / 1024
            print(f"[-] Capítulo concluído em {tempo_cap:.1f}s ({tamanho_kb:.1f} KB)")
            print(f"    Salvo como: {caminho_arquivo}")
            caps_sucesso += 1

        except Exception as e:
            print(f"[!] Erro ao processar o capítulo '{titulo}' ({pag_ini}-{pag_fim}): {e}")
            caps_falha += 1
            continue

    tempo_doc = time.time() - tempo_inicio_doc
    print(f"\n[✓] Concluído '{nome_base}' em {tempo_doc:.1f}s ({caps_sucesso}/{len(capitulos)} capítulos salvos)")
    if caps_falha > 0:
        print(f"[!] Capítulos com falha: {caps_falha}")
    return True


def criar_conversor_com_imagens(
    forcar_cpu: bool = False,
    forcar_gpu: bool = False,
    num_threads: int | None = None,
    escala_imagem: float = 2.0,
):
    """
    Inicializa o DocumentConverter com extração local de imagens das figuras/diagramas
    das páginas (generate_picture_images=True) e escala configurável.
    Mantém aceleração em GPU (CUDA) ou CPU e aplica fallback para criar_conversor()
    caso a versão do Docling não suporte alguma opção.
    """
    gpu_disponivel = False
    nome_gpu = None
    try:
        # pyrefly: ignore [missing-import]
        import torch
        if torch.cuda.is_available():
            gpu_disponivel = True
            nome_gpu = torch.cuda.get_device_name(0)
    except Exception:
        pass

    if forcar_cpu:
        print("[⚙️] Modo forçado: Executando exclusivamente em CPU (--cpu).")
    elif gpu_disponivel:
        print(f"[🚀] Aceleração por GPU ativada: {nome_gpu}")
    elif forcar_gpu:
        print("[!] Aviso: '--gpu' foi solicitada, mas nenhuma GPU CUDA foi encontrada pelo PyTorch.")
        print("    Para ativar sua GPU NVIDIA, instale o PyTorch com suporte a CUDA:")
        print("    pip install torch torchvision --index-url https://download.pytorch.org/whl/cu124\n")
    else:
        print("[ℹ️] Nenhuma GPU CUDA detectada pelo PyTorch. Executando em CPU.")

    escala_segura = max(0.5, float(escala_imagem))
    print(f"[🖼️] Extração local de imagens ativada (escala: {escala_segura}x).")

    try:
        # pyrefly: ignore [missing-import]
        from docling.document_converter import DocumentConverter, PdfFormatOption
        # pyrefly: ignore [missing-import]
        from docling.datamodel.base_models import InputFormat
        # pyrefly: ignore [missing-import]
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        # pyrefly: ignore [missing-import]
        from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions

        pipeline_options = PdfPipelineOptions()
        pipeline_options.generate_picture_images = True
        pipeline_options.images_scale = escala_segura

        if forcar_cpu:
            dispositivo = AcceleratorDevice.CPU
        elif gpu_disponivel or forcar_gpu:
            dispositivo = AcceleratorDevice.CUDA
        else:
            dispositivo = AcceleratorDevice.AUTO

        acc_kwargs = {"device": dispositivo}
        if num_threads and num_threads > 0:
            acc_kwargs["num_threads"] = num_threads

        pipeline_options.accelerator_options = AcceleratorOptions(**acc_kwargs)

        return DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)
            }
        )
    except Exception as e:
        print(f"[!] Aviso ao configurar extração de imagens ({e}). Aplicando fallback para o conversor padrão...")
        return criar_conversor(forcar_cpu=forcar_cpu, forcar_gpu=forcar_gpu, num_threads=num_threads)


def exportar_markdown_com_imagens(
    docling_doc,
    pasta_imagens: str,
    prefixo_uri: str = "imagens/",
) -> tuple[str, int]:
    """
    Exporta um DoclingDocument para Markdown salvando as figuras detectadas em
    'pasta_imagens' e inserindo links relativos (ex: ![Image](imagens/image_...png)).
    Retorna (conteudo_markdown, qtd_novas_imagens).
    Aplica fallback seguro para export_to_markdown() padrão se necessário.
    """
    pasta_img_path = Path(pasta_imagens)
    pasta_img_path.mkdir(parents=True, exist_ok=True)
    antes = set(p.name for p in pasta_img_path.glob("*.png"))

    prefixo_normalizado = prefixo_uri if prefixo_uri.endswith("/") else f"{prefixo_uri}/"

    try:
        # pyrefly: ignore [missing-import]
        from docling_core.types.doc import ImageRefMode

        try:
            conteudo_md = docling_doc.export_to_markdown(
                image_mode=ImageRefMode.REFERENCED,
                image_dir=pasta_img_path,
                image_uri_prefix=prefixo_normalizado,
            )
        except TypeError:
            # Compatibilidade com versões anteriores do docling-core
            doc_ref = docling_doc._with_pictures_refs(
                image_dir=pasta_img_path,
                page_no=None,
                uri_prefix=prefixo_normalizado,
            )
            conteudo_md = doc_ref.export_to_markdown(image_mode=ImageRefMode.REFERENCED)

        depois = set(p.name for p in pasta_img_path.glob("*.png"))
        novas = len(depois - antes)
        return conteudo_md, novas

    except Exception as e:
        print(f"[!] Aviso ao exportar imagens para Markdown ({e}). Salvando texto padrão...")
        return docling_doc.export_to_markdown(), 0


def processar_pdf_com_imagens(
    pdf_path: str,
    converter,
    tamanho_lote: int,
    pasta_entrada: str = "entrada",
    pasta_origem: str | None = None,
    por_capitulo: bool = False,
    nivel_toc: int | None = None,
    nome_pasta_imagens: str = "imagens",
):
    """
    Processa um PDF extraindo texto em Markdown + imagens (figuras/diagramas) salvas
    localmente em '<pasta_saida>/imagens/' com links relativos no respectivo .md.
    Funciona tanto em lotes de páginas quanto em modo --por-capitulo (com fallback
    automático para lotes de páginas caso o PDF não tenha sumário utilizável).
    """
    nome_base = os.path.splitext(os.path.basename(pdf_path))[0]
    pasta_saida = calcular_pasta_saida(pdf_path, pasta_entrada=pasta_entrada, pasta_origem=pasta_origem)
    pasta_imagens = os.path.join(pasta_saida, nome_pasta_imagens)
    os.makedirs(pasta_saida, exist_ok=True)

    # Define os blocos de extração: capítulos (com fallback para lotes) ou lotes diretos
    blocos = []
    modo_descricao = f"Lotes de {tamanho_lote} páginas + Imagens"

    if por_capitulo:
        capitulos, status = extrair_capitulos_toc(pdf_path, nivel_toc=nivel_toc)
        if capitulos:
            largura = max(2, len(str(len(capitulos))))
            for cap in capitulos:
                slug = sanitizar_nome_arquivo(cap["titulo"])
                blocos.append({
                    "rotulo": f"Capítulo {cap['indice']}/{len(capitulos)}: {cap['titulo']}",
                    "nome_arquivo": f"{cap['indice']:0{largura}d}_{slug}_p{cap['pagina_inicial']}_a_{cap['pagina_final']}.md",
                    "pagina_inicial": cap["pagina_inicial"],
                    "pagina_final": cap["pagina_final"],
                    "aviso": " [página compartilhada]" if cap["compartilha_pagina"] else "",
                })
            modo_descricao = f"Por capítulo + Imagens ({status})"
        else:
            print(f"\n[i] {os.path.basename(pdf_path)}: {status}.")
            print("[↪] Aplicando fallback automático para extração por lotes de páginas (mantendo --imagens)...")

    if not blocos:
        try:
            doc = fitz.open(pdf_path)
            total_paginas = doc.page_count
            doc.close()
        except Exception as e:
            print(f"[!] Erro ao abrir o PDF '{pdf_path}' com PyMuPDF: {e}")
            return False

        total_lotes = (total_paginas + tamanho_lote - 1) // tamanho_lote
        for idx_lote, pagina_inicial in enumerate(range(1, total_paginas + 1, tamanho_lote), 1):
            pagina_final = min(pagina_inicial + tamanho_lote - 1, total_paginas)
            blocos.append({
                "rotulo": f"Lote {idx_lote}/{total_lotes}",
                "nome_arquivo": f"{nome_base}_paginas_{pagina_inicial}_a_{pagina_final}.md",
                "pagina_inicial": pagina_inicial,
                "pagina_final": pagina_final,
                "aviso": "",
            })

    print("\n" + "=" * 60)
    print(f"📄 DOCUMENTO: {os.path.basename(pdf_path)}")
    print(f"📁 DESTINO: {os.path.abspath(pasta_saida)}")
    print(f"🖼️ IMAGENS: {os.path.abspath(pasta_imagens)}")
    print(f"📑 MODO: {modo_descricao}")
    print("=" * 60)

    blocos_sucesso = 0
    blocos_falha = 0
    total_imagens = 0
    tempo_inicio_doc = time.time()

    for bloco in blocos:
        pag_ini = bloco["pagina_inicial"]
        pag_fim = bloco["pagina_final"]
        qtd_paginas = pag_fim - pag_ini + 1
        caminho_arquivo = os.path.join(pasta_saida, bloco["nome_arquivo"])

        print(
            f"\n[+] [{bloco['rotulo']}] Páginas {pag_ini} até {pag_fim} "
            f"({qtd_paginas} pág.){bloco['aviso']}..."
        )
        tempo_inicio_bloco = time.time()

        try:
            partes_md = []
            imgs_bloco = 0
            for sub_ini in range(pag_ini, pag_fim + 1, tamanho_lote):
                sub_fim = min(sub_ini + tamanho_lote - 1, pag_fim)
                if qtd_paginas > tamanho_lote:
                    print(f"    ↳ Sub-lote de proteção de memória: páginas {sub_ini} até {sub_fim}...")
                conv_res = converter.convert(pdf_path, page_range=(sub_ini, sub_fim))
                md_chunk, novas_imgs = exportar_markdown_com_imagens(
                    conv_res.document,
                    pasta_imagens=pasta_imagens,
                    prefixo_uri=f"{nome_pasta_imagens}/",
                )
                partes_md.append(md_chunk)
                imgs_bloco += novas_imgs

            with open(caminho_arquivo, "w", encoding="utf-8") as arquivo:
                arquivo.write("\n\n".join(partes_md))

            tempo_bloco = time.time() - tempo_inicio_bloco
            tamanho_kb = os.path.getsize(caminho_arquivo) / 1024
            total_imagens += imgs_bloco
            print(
                f"[-] Concluído em {tempo_bloco:.1f}s ({tamanho_kb:.1f} KB, "
                f"{imgs_bloco} imagem(ns) salva(s))"
            )
            print(f"    Salvo como: {caminho_arquivo}")
            blocos_sucesso += 1

        except Exception as e:
            print(f"[!] Erro ao processar '{bloco['rotulo']}' ({pag_ini}-{pag_fim}): {e}")
            blocos_falha += 1
            continue

    # Remove a pasta imagens/ se nenhuma imagem tiver sido extraída no PDF inteiro
    if os.path.isdir(pasta_imagens) and not os.listdir(pasta_imagens):
        try:
            os.rmdir(pasta_imagens)
        except OSError:
            pass

    tempo_doc = time.time() - tempo_inicio_doc
    print(
        f"\n[✓] Concluído '{nome_base}' em {tempo_doc:.1f}s "
        f"({blocos_sucesso}/{len(blocos)} arquivo(s) .md, {total_imagens} imagem(ns) salva(s))"
    )
    if blocos_falha > 0:
        print(f"[!] Blocos com falha: {blocos_falha}")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Extrator de Markdown em lotes a partir de PDFs usando Docling e PyMuPDF."
    )
    parser.add_argument(
        "pdf",
        nargs="?",
        default=None,
        help="Caminho do PDF ou pasta a ser processada (opcional se houver PDF em 'entrada/')"
    )
    parser.add_argument(
        "--todos",
        "-a",
        action="store_true",
        help="Processa todos os PDFs encontrados na pasta 'entrada/' sequencialmente"
    )
    parser.add_argument(
        "--lote",
        "-l",
        type=int,
        default=100,
        help="Quantidade de páginas por lote (padrão: 100). Em máquinas com pouca RAM em CPU, use 25 a 50."
    )
    parser.add_argument(
        "--cpu",
        action="store_true",
        help="Força a execução exclusivamente em CPU"
    )
    parser.add_argument(
        "--gpu",
        action="store_true",
        help="Prioriza ou valida a execução com aceleração em GPU (CUDA)"
    )
    parser.add_argument(
        "--threads",
        "-t",
        type=int,
        default=None,
        help="Número de threads de CPU a serem utilizadas (ex: 4)"
    )
    parser.add_argument(
        "--por-capitulo",
        "-c",
        action="store_true",
        help="Separa os arquivos Markdown por capítulo usando o sumário (TOC) do PDF, com fallback automático para --lote"
    )
    parser.add_argument(
        "--nivel-toc",
        type=int,
        default=None,
        help="Força um nível específico do sumário (TOC) no modo --por-capitulo (ex: 1 ou 2)"
    )
    parser.add_argument(
        "--listar-capitulos",
        action="store_true",
        help="Apenas lista os capítulos detectados no sumário dos PDFs (prévia rápida, sem rodar a IA/GPU)"
    )
    parser.add_argument(
        "--imagens",
        "-i",
        action="store_true",
        help="Extrai as imagens/figuras das páginas localmente para 'imagens/' e adiciona links relativos no .md"
    )
    parser.add_argument(
        "--escala-imagem",
        type=float,
        default=2.0,
        help="Escala/qualidade das imagens extraídas com --imagens (padrão: 2.0 ≈ 144 DPI; use 1.0 para arquivos mais leves)"
    )

    args = parser.parse_args()

    # Validação das bibliotecas instaladas
    if fitz is None:
        print("\n[!] O pacote 'PyMuPDF' não está instalado no ambiente virtual.")
        print("    Instale executando: pip install PyMuPDF\n")
        sys.exit(1)

    if DocumentConverter is None:
        print("\n[!] O pacote 'docling' não está instalado no ambiente virtual.")
        print("    Instale executando: pip install -r requirements.txt\n")
        sys.exit(1)

    # Identificação da lista de arquivos a processar
    arquivos_para_processar = []
    pasta_entrada = "entrada"
    pasta_origem = None

    if args.todos:
        # Modo: Processar todos os PDFs de entrada/
        if os.path.isdir(pasta_entrada):
            arquivos_para_processar = [
                os.path.join(pasta_entrada, f)
                for f in sorted(os.listdir(pasta_entrada))
                if f.lower().endswith(".pdf") and os.path.isfile(os.path.join(pasta_entrada, f))
            ]
        if not arquivos_para_processar:
            print(f"\n[!] Erro: A flag '--todos' foi informada, mas nenhum PDF foi encontrado na pasta '{pasta_entrada}/'.\n")
            sys.exit(1)
        print(f"\n[i] Modo em lote ativado: {len(arquivos_para_processar)} arquivo(s) encontrado(s) na pasta '{pasta_entrada}/'.")

    elif args.pdf:
        # Modo: Arquivo ou pasta específica informada pelo usuário
        caminho_direto = args.pdf
        caminho_em_entrada = os.path.join(pasta_entrada, args.pdf)

        if os.path.isfile(caminho_direto):
            arquivos_para_processar = [caminho_direto]
        elif os.path.isfile(caminho_em_entrada):
            arquivos_para_processar = [caminho_em_entrada]
        elif os.path.isdir(caminho_direto):
            pasta_origem = caminho_direto
            arquivos_para_processar = listar_pdfs_em_pasta(caminho_direto)
            if not arquivos_para_processar:
                print(f"\n[!] Erro: Nenhum arquivo PDF foi encontrado na pasta '{caminho_direto}'.\n")
                sys.exit(1)
            print(f"\n[i] Pasta informada: {len(arquivos_para_processar)} arquivo(s) PDF encontrado(s) em '{caminho_direto}'.")
        elif os.path.isdir(caminho_em_entrada):
            pasta_origem = caminho_em_entrada
            arquivos_para_processar = listar_pdfs_em_pasta(caminho_em_entrada)
            if not arquivos_para_processar:
                print(f"\n[!] Erro: Nenhum arquivo PDF foi encontrado na pasta '{caminho_em_entrada}'.\n")
                sys.exit(1)
            print(f"\n[i] Pasta informada: {len(arquivos_para_processar)} arquivo(s) PDF encontrado(s) em '{caminho_em_entrada}'.")
        else:
            print(f"\n[!] Erro: O arquivo ou pasta '{args.pdf}' não foi encontrado no diretório nem na pasta '{pasta_entrada}/'.")
            print("    Verifique o caminho e tente novamente.\n")
            sys.exit(1)

    else:
        # Nenhum arquivo e nenhuma flag informados: verifica a pasta entrada/
        pdfs_entrada = []
        if os.path.isdir(pasta_entrada):
            pdfs_entrada = [
                os.path.join(pasta_entrada, f)
                for f in sorted(os.listdir(pasta_entrada))
                if f.lower().endswith(".pdf") and os.path.isfile(os.path.join(pasta_entrada, f))
            ]

        if len(pdfs_entrada) == 1:
            arquivos_para_processar = [pdfs_entrada[0]]
            print(f"[i] Nenhum argumento informado. Processando o único PDF em '{pasta_entrada}/':")
            print(f"    -> {pdfs_entrada[0]}")
        elif len(pdfs_entrada) > 1:
            print(f"\n[i] Foram encontrados {len(pdfs_entrada)} arquivos PDF na pasta '{pasta_entrada}/':")
            for idx, p in enumerate(pdfs_entrada, 1):
                print(f"    {idx}. {os.path.basename(p)}")
            print("\nComo você deseja processar?")
            print(f"  • Um por um:    python extrator_lotes.py \"{pdfs_entrada[0]}\"")
            print(f"  • Todos na fila: python extrator_lotes.py --todos\n")
            sys.exit(0)
        else:
            print("\n[!] Erro: Nenhum arquivo PDF foi informado e nenhum PDF foi encontrado na pasta 'entrada/'.")
            print("    Coloque seu arquivo .pdf na pasta 'entrada/' ou passe o caminho:")
            print("    python extrator_lotes.py caminho/do/arquivo.pdf\n")
            sys.exit(1)

    # Modo prévia rápida: apenas lista os capítulos detectados sem carregar a IA/GPU
    if args.listar_capitulos:
        for pdf_file in arquivos_para_processar:
            listar_capitulos_pdf(pdf_file, nivel_toc=args.nivel_toc)
        sys.exit(0)

    # Inicializa o modelo Docling uma única vez para todos os documentos
    print("\nIniciando o modelo de IA (Docling)...")
    if args.imagens:
        converter = criar_conversor_com_imagens(
            forcar_cpu=args.cpu,
            forcar_gpu=args.gpu,
            num_threads=args.threads,
            escala_imagem=args.escala_imagem,
        )
    else:
        converter = criar_conversor(forcar_cpu=args.cpu, forcar_gpu=args.gpu, num_threads=args.threads)

    tamanho_lote = max(1, args.lote)
    tempo_inicio_geral = time.time()

    for idx, pdf_file in enumerate(arquivos_para_processar, 1):
        print(f"\n>>> Processando documento [{idx}/{len(arquivos_para_processar)}]: {os.path.basename(pdf_file)}")
        if args.imagens:
            processar_pdf_com_imagens(
                pdf_file,
                converter,
                tamanho_lote,
                pasta_entrada=pasta_entrada,
                pasta_origem=pasta_origem,
                por_capitulo=args.por_capitulo,
                nivel_toc=args.nivel_toc,
            )
        elif args.por_capitulo:
            processar_pdf_por_capitulos(
                pdf_file,
                converter,
                tamanho_lote,
                pasta_entrada=pasta_entrada,
                pasta_origem=pasta_origem,
                nivel_toc=args.nivel_toc,
            )
        else:
            processar_pdf(pdf_file, converter, tamanho_lote, pasta_entrada=pasta_entrada, pasta_origem=pasta_origem)

    tempo_total_geral = time.time() - tempo_inicio_geral
    print("\n" + "=" * 60)
    print("TODOS OS DOCUMENTOS FORAM PROCESSADOS COM SUCESSO!")
    print(f"Total de documentos: {len(arquivos_para_processar)}")
    print(f"Tempo total de execução: {tempo_total_geral:.1f}s")
    print(f"Pastas geradas dentro de: {os.path.abspath('saida')}")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()