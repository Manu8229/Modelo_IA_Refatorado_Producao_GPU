"""
Gerador de apresentação PowerPoint — Sistema de Inspeção Visual com IA
Executar: python gerar_apresentacao.py
Saída:    Apresentacao_Sistema_Inspecao_IA.pptx
"""

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
import os


# ── Paleta de Cores ──────────────────────────────────────────────────────────
DARK_BG        = RGBColor(0x0D, 0x11, 0x17)   # Fundo escuro principal
CARD_BG        = RGBColor(0x16, 0x1B, 0x22)   # Fundo cards
ACCENT_BLUE    = RGBColor(0x1F, 0x6F, 0xEB)   # Azul destaque
ACCENT_GREEN   = RGBColor(0x3F, 0xB9, 0x50)   # Verde OK
ACCENT_RED     = RGBColor(0xF8, 0x51, 0x49)   # Vermelho rejeição
ACCENT_ORANGE  = RGBColor(0xF0, 0x88, 0x3E)   # Laranja alerta
WHITE          = RGBColor(0xFF, 0xFF, 0xFF)
LIGHT_GRAY     = RGBColor(0x8B, 0x94, 0x9E)
MEDIUM_GRAY    = RGBColor(0x30, 0x36, 0x3D)
YELLOW_GOLD    = RGBColor(0xF5, 0xC5, 0x18)


def set_slide_bg(slide, color):
    """Define cor de fundo sólida para o slide."""
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_shape_rect(slide, left, top, width, height, fill_color, border_color=None):
    """Adiciona retângulo com cor de preenchimento."""
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill_color
    if border_color:
        shape.line.color.rgb = border_color
        shape.line.width = Pt(1)
    else:
        shape.line.fill.background()
    return shape


def add_text_box(slide, left, top, width, height, text, font_size=18,
                 color=WHITE, bold=False, alignment=PP_ALIGN.LEFT, font_name="Segoe UI"):
    """Adiciona caixa de texto formatada."""
    txBox = slide.shapes.add_textbox(left, top, width, height)
    tf = txBox.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(font_size)
    p.font.color.rgb = color
    p.font.bold = bold
    p.font.name = font_name
    p.alignment = alignment
    return txBox


def add_bullet_list(slide, left, top, width, height, items, font_size=16,
                    color=WHITE, bullet_color=ACCENT_BLUE, spacing=Pt(8)):
    """Adiciona lista com marcadores."""
    txBox = slide.shapes.add_textbox(left, top, width, height)
    tf = txBox.text_frame
    tf.word_wrap = True

    for i, item in enumerate(items):
        if i == 0:
            p = tf.paragraphs[0]
        else:
            p = tf.add_paragraph()
        p.text = item
        p.font.size = Pt(font_size)
        p.font.color.rgb = color
        p.font.name = "Segoe UI"
        p.space_after = spacing
        p.level = 0
    return txBox


def add_icon_card(slide, left, top, width, height, icon_text, title, desc,
                  card_color=CARD_BG, icon_color=ACCENT_BLUE):
    """Card com ícone emoji, título e descrição."""
    card = add_shape_rect(slide, left, top, width, height, card_color, MEDIUM_GRAY)

    # Ícone
    add_text_box(slide, left + Inches(0.2), top + Inches(0.15),
                 Inches(0.6), Inches(0.5), icon_text,
                 font_size=24, color=icon_color, bold=True, alignment=PP_ALIGN.CENTER)

    # Título
    add_text_box(slide, left + Inches(0.15), top + Inches(0.6),
                 width - Inches(0.3), Inches(0.4), title,
                 font_size=13, color=WHITE, bold=True)

    # Descrição
    add_text_box(slide, left + Inches(0.15), top + Inches(1.0),
                 width - Inches(0.3), height - Inches(1.2), desc,
                 font_size=10, color=LIGHT_GRAY)


# ═══════════════════════════════════════════════════════════════════════════════
#  GERAÇÃO DOS SLIDES
# ═══════════════════════════════════════════════════════════════════════════════

def build_presentation() -> Presentation:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    slide_w = prs.slide_width
    slide_h = prs.slide_height

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 1 — CAPA
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    set_slide_bg(slide, DARK_BG)

    # Barra lateral esquerda azul
    add_shape_rect(slide, 0, 0, Inches(0.12), slide_h, ACCENT_BLUE)

    # Linha decorativa superior
    add_shape_rect(slide, Inches(0.5), Inches(1.0), Inches(1.2), Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(1.2), Inches(10), Inches(1.2),
                 "SISTEMA DE INSPEÇÃO VISUAL", font_size=42, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(2.2), Inches(10), Inches(1.0),
                 "COM INTELIGÊNCIA ARTIFICIAL", font_size=38, color=ACCENT_BLUE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(3.5), Inches(10), Inches(0.6),
                 "Detecção inteligente de defeitos em Mancais  —  OP80",
                 font_size=20, color=LIGHT_GRAY)

    # Linha decorativa inferior
    add_shape_rect(slide, Inches(0.5), Inches(4.4), Inches(4.0), Inches(0.03), MEDIUM_GRAY)

    add_text_box(slide, Inches(0.5), Inches(4.7), Inches(6), Inches(0.5),
                 "Substituição do Controlador Keyence  |  YOLOv8 + PLC Siemens S7",
                 font_size=14, color=LIGHT_GRAY)

    # Tag de versão
    add_text_box(slide, Inches(0.5), Inches(6.5), Inches(4), Inches(0.4),
                 "Fevereiro 2026   •   Versão 1.0",
                 font_size=12, color=MEDIUM_GRAY)

    # Card visual à direita com placeholder para foto
    card_right = add_shape_rect(slide, Inches(8.2), Inches(1.0), Inches(4.5), Inches(5.0),
                                CARD_BG, MEDIUM_GRAY)
    add_text_box(slide, Inches(8.5), Inches(2.8), Inches(4.0), Inches(1.0),
                 "[INSERIR FOTO DO MANCAL\nOU DO SISTEMA EM OPERAÇÃO]",
                 font_size=14, color=MEDIUM_GRAY, alignment=PP_ALIGN.CENTER)
    add_text_box(slide, Inches(8.5), Inches(4.0), Inches(4.0), Inches(0.4),
                 "📷  Espaço para imagem",
                 font_size=11, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 2 — O PROBLEMA
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_RED)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "O PROBLEMA  —  Controlador Keyence na OP80",
                 font_size=30, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.1), Inches(12), Inches(0.5),
                 "O equipamento atual não atende às necessidades de qualidade da operação.",
                 font_size=16, color=LIGHT_GRAY)

    # Card: Defeitos que PASSAM
    add_shape_rect(slide, Inches(0.5), Inches(1.9), Inches(5.8), Inches(4.8),
                   CARD_BG, ACCENT_RED)

    add_text_box(slide, Inches(0.7), Inches(2.0), Inches(5.4), Inches(0.5),
                 "❌  DEFEITOS QUE ESCAPAM (Falsos Negativos)",
                 font_size=17, color=ACCENT_RED, bold=True)

    add_text_box(slide, Inches(0.7), Inches(2.6), Inches(5.4), Inches(0.4),
                 "O Controlador NÃO detecta:",
                 font_size=14, color=LIGHT_GRAY)

    falsos_neg = [
        "▸  Plásticos incrustados na superfície",
        "▸  Poros (porosidade do material)",
        "▸  Trincas / Fissuras",
        "",
        "Peças defeituosas seguem na linha e chegam ao",
        "cliente, gerando reclamações e custos de garantia."
    ]
    add_bullet_list(slide, Inches(0.7), Inches(3.1), Inches(5.4), Inches(3.3),
                    falsos_neg, font_size=14, color=WHITE, spacing=Pt(6))

    # Card: Peças boas REJEITADAS
    add_shape_rect(slide, Inches(6.8), Inches(1.9), Inches(5.8), Inches(4.8),
                   CARD_BG, ACCENT_ORANGE)

    add_text_box(slide, Inches(7.0), Inches(2.0), Inches(5.4), Inches(0.5),
                 "⚠️  PEÇAS BOAS REJEITADAS (Falsos Positivos)",
                 font_size=17, color=ACCENT_ORANGE, bold=True)

    add_text_box(slide, Inches(7.0), Inches(2.6), Inches(5.4), Inches(0.4),
                 "O Controlador REPROVA indevidamente:",
                 font_size=14, color=LIGHT_GRAY)

    falsos_pos = [
        "▸  Acabamento do assento do mancal",
        "▸  Brilho natural da usinagem",
        "▸  Riscos superficiais da ferramenta de corte",
        "",
        "Peças dentro da especificação são rejeitadas,",
        "gerando refugo desnecessário, retrabalho",
        "e perda de produtividade."
    ]
    add_bullet_list(slide, Inches(7.0), Inches(3.1), Inches(5.4), Inches(3.3),
                    falsos_pos, font_size=14, color=WHITE, spacing=Pt(6))

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 3 — IMPACTO
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_ORANGE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "IMPACTO NA OPERAÇÃO",
                 font_size=30, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.0), Inches(12), Inches(0.5),
                 "Consequências diretas das falhas do Controlador Keyence",
                 font_size=16, color=LIGHT_GRAY)

    # 4 cards de impacto
    cards_data = [
        ("🚨", "Escape de Defeitos",
         "Peças com poros, plásticos e trincas passam sem detecção e chegam ao cliente final.",
         ACCENT_RED),
        ("📦", "Refugo desnecessário",
         "Peças boas são descartadas por falsa rejeição do acabamento e brilho da usinagem.",
         ACCENT_ORANGE),
        ("💰", "Custo de Garantia",
         "Defeitos que escapam geram devoluções, reclamações (PPM) e custos de contenção.",
         ACCENT_RED),
        ("⏱️", "Perda de Produtividade",
         "Reinspeção manual, retrabalho e paradas para ajuste do equipamento.",
         ACCENT_ORANGE),
    ]

    for i, (icon, title, desc, icon_clr) in enumerate(cards_data):
        col = i % 2
        row = i // 2
        x = Inches(0.5) + col * Inches(6.3)
        y = Inches(1.8) + row * Inches(2.5)
        add_icon_card(slide, x, y, Inches(5.8), Inches(2.2),
                      icon, title, desc, CARD_BG, icon_clr)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 4 — A SOLUÇÃO
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "A SOLUÇÃO  —  Visão Computacional com IA",
                 font_size=30, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.05), Inches(12), Inches(0.6),
                 "Sistema inteligente que aprende a distinguir defeitos reais de características normais de usinagem.",
                 font_size=16, color=LIGHT_GRAY)

    # Bloco principal
    add_shape_rect(slide, Inches(0.5), Inches(1.8), Inches(7.5), Inches(5.0), CARD_BG, MEDIUM_GRAY)

    solution_items = [
        "✦  Modelo YOLOv8 treinado especificamente para defeitos em mancais",
        "",
        "✦  Remoção inteligente de fundo (rembg) para isolar a peça",
        "",
        "✦  Filtros por classe: confiança mínima + área mínima por defeito",
        "",
        "✦  Proteção anti-falso-positivo: ignora acabamento e brilho de usinagem",
        "",
        "✦  Decisão automática OK / REJEITADO em milissegundos",
        "",
        "✦  Integração nativa com PLC Siemens S7 (protocolo de handshake)",
        "",
        "✦  Dashboard em tempo real com histórico e exportação por turno",
    ]
    add_bullet_list(slide, Inches(0.8), Inches(2.0), Inches(6.8), Inches(4.5),
                    solution_items, font_size=15, color=WHITE, spacing=Pt(2))

    # Card lateral: tecnologias
    add_shape_rect(slide, Inches(8.5), Inches(1.8), Inches(4.3), Inches(5.0), CARD_BG, ACCENT_BLUE)

    add_text_box(slide, Inches(8.7), Inches(1.9), Inches(3.9), Inches(0.5),
                 "Tecnologias Utilizadas", font_size=16, color=ACCENT_BLUE, bold=True)

    techs = [
        "🧠  YOLOv8 (Ultralytics)",
        "     Rede neural de detecção de objetos",
        "",
        "🖼️  rembg (U²-Net)",
        "     Segmentação e remoção de fundo",
        "",
        "⚡  CUDA / GPU",
        "     Inferência acelerada por hardware",
        "",
        "🖥️  PyQt6",
        "     Interface gráfica industrial",
        "",
        "🔌  Snap7 + PLC Siemens",
        "     Comunicação bidirecional",
        "",
        "📊  SQLite + Excel",
        "     Rastreabilidade e relatórios",
    ]
    add_bullet_list(slide, Inches(8.7), Inches(2.5), Inches(3.9), Inches(4.0),
                    techs, font_size=11, color=WHITE, spacing=Pt(1))

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 5 — COMO FUNCIONA (FLUXO)
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "COMO FUNCIONA  —  Fluxo de Inspeção",
                 font_size=30, color=WHITE, bold=True)

    # Etapas do fluxo como cards horizontais
    steps = [
        ("1", "CAPTURA", "Câmera Keyence\ngera imagem\nGRADIENT + NORMAL", ACCENT_BLUE),
        ("2", "PRÉ-PROCESSAMENTO", "Remoção de fundo\n(rembg / U²-Net)\nIsola a peça", RGBColor(0x8B, 0x5C, 0xF6)),
        ("3", "DETECÇÃO IA", "YOLOv8 analisa\nimagem gradient\nIdentifica defeitos", ACCENT_BLUE),
        ("4", "FILTRAGEM", "Confiança mínima\nÁrea mínima\nAnti-falso-positivo", RGBColor(0x8B, 0x5C, 0xF6)),
        ("5", "DECISÃO", "OK → Peça aprovada\nREJEITADO → Defeito\nconfirmado", ACCENT_GREEN),
        ("6", "PLC + LOG", "Envia resultado ao\nPLC Siemens S7\nRegistra no banco", ACCENT_BLUE),
    ]

    card_w = Inches(1.85)
    gap = Inches(0.15)
    start_x = Inches(0.4)
    y_top = Inches(1.5)

    for i, (num, title, desc, color) in enumerate(steps):
        x = start_x + i * (card_w + gap)

        # Número
        circle = add_shape_rect(slide, x + Inches(0.65), y_top, Inches(0.55), Inches(0.55), color)
        add_text_box(slide, x + Inches(0.65), y_top + Inches(0.05),
                     Inches(0.55), Inches(0.45), num,
                     font_size=22, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

        # Card
        add_shape_rect(slide, x, y_top + Inches(0.75), card_w, Inches(2.8), CARD_BG, color)

        add_text_box(slide, x + Inches(0.1), y_top + Inches(0.85),
                     card_w - Inches(0.2), Inches(0.5), title,
                     font_size=13, color=color, bold=True, alignment=PP_ALIGN.CENTER)

        add_text_box(slide, x + Inches(0.1), y_top + Inches(1.4),
                     card_w - Inches(0.2), Inches(2.0), desc,
                     font_size=11, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)

        # Seta entre cards
        if i < len(steps) - 1:
            add_text_box(slide, x + card_w - Inches(0.05), y_top + Inches(1.7),
                         Inches(0.4), Inches(0.4), "→",
                         font_size=20, color=MEDIUM_GRAY, alignment=PP_ALIGN.CENTER)

    # Nota inferior
    add_text_box(slide, Inches(0.5), Inches(5.3), Inches(12), Inches(0.8),
                 "🔑  Ponto-chave: A detecção usa APENAS a imagem GRADIENT (processada). "
                 "A imagem NORMAL (original) é utilizada somente para visualização do operador.",
                 font_size=13, color=LIGHT_GRAY)

    # Box de destaque
    add_shape_rect(slide, Inches(0.5), Inches(6.0), Inches(12.3), Inches(1.0), CARD_BG, ACCENT_BLUE)
    add_text_box(slide, Inches(0.7), Inches(6.1), Inches(11.8), Inches(0.8),
                 "⚡  Tempo de processamento: < 200ms por peça  |  "
                 "Imagens da câmera Keyence existente  |  Sem necessidade de hardware adicional",
                 font_size=14, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 6 — APROVEITAMENTO DA INFRAESTRUTURA
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_GREEN)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "APROVEITAMENTO DA INFRAESTRUTURA EXISTENTE",
                 font_size=28, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.05), Inches(12), Inches(0.5),
                 "Zero investimento em câmera ou iluminação — reutilizamos o que já existe na OP80.",
                 font_size=16, color=LIGHT_GRAY)

    # Card: O que já temos
    add_shape_rect(slide, Inches(0.5), Inches(1.8), Inches(5.8), Inches(4.8), CARD_BG, ACCENT_GREEN)

    add_text_box(slide, Inches(0.7), Inches(1.9), Inches(5.4), Inches(0.5),
                 "✅  O QUE JÁ TEMOS (OP80)", font_size=17, color=ACCENT_GREEN, bold=True)

    existing = [
        "▸  Câmera industrial Keyence instalada",
        "▸  Iluminação estruturada configurada",
        "▸  Imagens GRADIENT já geradas pelo Controlador",
        "▸  Imagens NORMAL (foto original da peça)",
        "▸  Rede industrial conectada ao PLC Siemens",
        "▸  Estrutura de pastas de rede funcionando",
    ]
    add_bullet_list(slide, Inches(0.7), Inches(2.6), Inches(5.4), Inches(3.5),
                    existing, font_size=14, color=WHITE, spacing=Pt(10))

    # Card: O que adicionamos
    add_shape_rect(slide, Inches(6.8), Inches(1.8), Inches(5.8), Inches(4.8), CARD_BG, ACCENT_BLUE)

    add_text_box(slide, Inches(7.0), Inches(1.9), Inches(5.4), Inches(0.5),
                 "🆕  O QUE O SISTEMA ADICIONA", font_size=17, color=ACCENT_BLUE, bold=True)

    new_stuff = [
        "▸  Modelo de IA treinado para mancais (YOLOv8)",
        "▸  Software de inspeção (Python / PyQt6)",
        "▸  Comunicação direta PC ↔ PLC (Snap7)",
        "▸  Dashboard de produção em tempo real",
        "▸  Exportação automática de relatórios (Excel)",
        "▸  Banco de dados SQLite para rastreabilidade",
    ]
    add_bullet_list(slide, Inches(7.0), Inches(2.6), Inches(5.4), Inches(3.5),
                    new_stuff, font_size=14, color=WHITE, spacing=Pt(10))

    # Destaque inferior
    add_shape_rect(slide, Inches(2.0), Inches(6.8), Inches(9.3), Inches(0.5), ACCENT_GREEN)
    add_text_box(slide, Inches(2.0), Inches(6.8), Inches(9.3), Inches(0.5),
                 "💡  Investimento principal: COMPUTADOR (PC/GPU) + SOFTWARE — câmera e iluminação já existem",
                 font_size=14, color=DARK_BG, bold=True, alignment=PP_ALIGN.CENTER)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 7 — CLASSES DE DEFEITOS
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "O QUE O SISTEMA DETECTA",
                 font_size=30, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.05), Inches(12), Inches(0.5),
                 "3 classes de defeitos treinadas com imagens reais de produção da OP80",
                 font_size=16, color=LIGHT_GRAY)

    defect_cards = [
        ("PORO", "Porosidade na\nsuperfície do mancal",
         "Confiança mín.: 0.1%\nÁrea mín.: 0.1 px²\nSensibilidade máxima para\nnão deixar escapar",
         ACCENT_RED, "[FOTO PORO]"),
        ("RISCO PROFUNDO", "Riscos profundos na\nsuperfície (não cosmético)",
         "Confiança mín.: 30%\nÁrea mín.: 30 px²\nFiltra riscos superficiais\nde usinagem (cosméticos)",
         ACCENT_ORANGE, "[FOTO RISCO]"),
        ("AMASSADO", "Deformações\nmecânicas na peça",
         "Confiança mín.: 60%\nÁrea mín.: 50 px²\nAlta confiança exigida\npara evitar falsos alarmes",
         YELLOW_GOLD, "[FOTO AMASSADO]"),
    ]

    for i, (name, desc, params, color, photo_placeholder) in enumerate(defect_cards):
        x = Inches(0.5) + i * Inches(4.2)

        add_shape_rect(slide, x, Inches(1.8), Inches(3.8), Inches(5.0), CARD_BG, color)

        # Nome da classe
        add_shape_rect(slide, x, Inches(1.8), Inches(3.8), Inches(0.6), color)
        add_text_box(slide, x, Inches(1.85), Inches(3.8), Inches(0.5),
                     name, font_size=18, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

        # Placeholder para foto
        add_shape_rect(slide, x + Inches(0.3), Inches(2.6), Inches(3.2), Inches(1.5),
                       RGBColor(0x0D, 0x15, 0x20), MEDIUM_GRAY)
        add_text_box(slide, x + Inches(0.3), Inches(3.1), Inches(3.2), Inches(0.5),
                     photo_placeholder, font_size=12, color=MEDIUM_GRAY, alignment=PP_ALIGN.CENTER)

        # Descrição
        add_text_box(slide, x + Inches(0.2), Inches(4.2), Inches(3.4), Inches(0.6),
                     desc, font_size=13, color=WHITE)

        # Parâmetros
        add_text_box(slide, x + Inches(0.2), Inches(4.9), Inches(3.4), Inches(1.5),
                     params, font_size=11, color=LIGHT_GRAY)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 8 — FILTRAGEM INTELIGENTE
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_GREEN)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(12), Inches(0.7),
                 "FILTRAGEM INTELIGENTE  —  Eliminando Falsos Positivos",
                 font_size=28, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.1), Inches(12), Inches(0.5),
                 "Como o sistema evita o maior problema do Controlador: rejeitar peças boas.",
                 font_size=16, color=LIGHT_GRAY)

    # Card: Pipeline de filtragem
    add_shape_rect(slide, Inches(0.5), Inches(1.8), Inches(7.5), Inches(5.2), CARD_BG, MEDIUM_GRAY)

    add_text_box(slide, Inches(0.7), Inches(1.9), Inches(7.0), Inches(0.5),
                 "Pipeline de Filtragem em 5 Etapas:", font_size=16, color=ACCENT_BLUE, bold=True)

    filter_steps = [
        "① Inferência YOLO com confiança baixa (0.01)",
        "   → Captura TODOS os candidatos possíveis",
        "",
        "② Filtro de Confiança por Classe",
        "   → Cada defeito tem limiar próprio (poro: 0.1%, risco: 30%, amassado: 60%)",
        "",
        "③ Filtro de Área Mínima",
        "   → Elimina detecções microscópicas / ruído",
        "",
        "④ Máscara de Fundo (rembg)",
        "   → Analisa APENAS a peça, ignora fundo / fixações",
        "",
        "⑤ Anti-Falso-Positivo",
        "   → Limita detecções por imagem; requer confiança extra para múltiplos",
    ]
    add_bullet_list(slide, Inches(0.7), Inches(2.5), Inches(7.0), Inches(4.2),
                    filter_steps, font_size=13, color=WHITE, spacing=Pt(2))

    # Card: Resultado
    add_shape_rect(slide, Inches(8.5), Inches(1.8), Inches(4.3), Inches(2.3), CARD_BG, ACCENT_GREEN)
    add_text_box(slide, Inches(8.7), Inches(1.9), Inches(3.9), Inches(0.5),
                 "✅  RESULTADO", font_size=16, color=ACCENT_GREEN, bold=True)
    result_items = [
        "Acabamento de usinagem → IGNORADO",
        "Brilho superficial → IGNORADO",
        "Riscos de ferramenta → IGNORADO",
        "",
        "Poros reais → DETECTADO ✓",
        "Trincas reais → DETECTADO ✓",
        "Amassados → DETECTADO ✓",
    ]
    add_bullet_list(slide, Inches(8.7), Inches(2.5), Inches(3.9), Inches(1.5),
                    result_items, font_size=12, color=WHITE, spacing=Pt(3))

    # Card: Calibração
    add_shape_rect(slide, Inches(8.5), Inches(4.4), Inches(4.3), Inches(2.6), CARD_BG, ACCENT_BLUE)
    add_text_box(slide, Inches(8.7), Inches(4.5), Inches(3.9), Inches(0.5),
                 "🎛️  CALIBRAÇÃO CONTÍNUA", font_size=16, color=ACCENT_BLUE, bold=True)
    calib_items = [
        "▸ Thresholds ajustáveis pela GUI",
        "▸ Calibração automática por script",
        "▸ Precisão mínima configurável (99%)",
        "▸ Sem necessidade de retreinar modelo",
    ]
    add_bullet_list(slide, Inches(8.7), Inches(5.1), Inches(3.9), Inches(1.8),
                    calib_items, font_size=12, color=WHITE, spacing=Pt(6))

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 9 — INTEGRAÇÃO PLC SIEMENS
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "INTEGRAÇÃO COM PLC SIEMENS S7",
                 font_size=30, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.05), Inches(12), Inches(0.5),
                 "Comunicação bidirecional robusta via protocolo Snap7 — DB7000",
                 font_size=16, color=LIGHT_GRAY)

    # Protocolo de handshake
    add_shape_rect(slide, Inches(0.5), Inches(1.8), Inches(7.5), Inches(5.2), CARD_BG, MEDIUM_GRAY)

    add_text_box(slide, Inches(0.7), Inches(1.9), Inches(7.0), Inches(0.5),
                 "Protocolo de Comunicação (Handshake)", font_size=16, color=ACCENT_BLUE, bold=True)

    protocol_steps = [
        "① PLC seta BIT 17 (start) → Sinaliza: 'Nova peça pronta'",
        "",
        "② Sistema lê imagens da pasta de rede",
        "   → Câmera Keyence salva imagens via controlador",
        "",
        "③ IA processa a imagem (< 200ms)",
        "   → YOLO + filtragem + decisão",
        "",
        "④ Sistema escreve resultado no DB7000:",
        "   → BIT 5 = TRUE: Peça APROVADA",
        "   → BIT 6 = TRUE: Peça REJEITADA",
        "   (Escrita atômica — nunca ambos ao mesmo tempo)",
        "",
        "⑤ PLC confirma leitura (ACK) e limpa bits",
        "   → Ciclo completo, pronto para próxima peça",
    ]
    add_bullet_list(slide, Inches(0.7), Inches(2.5), Inches(7.0), Inches(4.3),
                    protocol_steps, font_size=13, color=WHITE, spacing=Pt(2))

    # Card: Segurança
    add_shape_rect(slide, Inches(8.5), Inches(1.8), Inches(4.3), Inches(2.5), CARD_BG, ACCENT_GREEN)
    add_text_box(slide, Inches(8.7), Inches(1.9), Inches(3.9), Inches(0.5),
                 "🔒  SEGURANÇA", font_size=16, color=ACCENT_GREEN, bold=True)

    safety_items = [
        "▸ Heartbeat (BIT 4): sistema vivo",
        "▸ Toggle a cada 1s, timeout em 3 ciclos",
        "▸ Auto-reconexão em caso de falha",
        "▸ Escrita atômica (BIT5 XOR BIT6)",
        "▸ Timeout de 30s com fallback seguro",
    ]
    add_bullet_list(slide, Inches(8.7), Inches(2.5), Inches(3.9), Inches(1.7),
                    safety_items, font_size=12, color=WHITE, spacing=Pt(5))

    # Card: Bits
    add_shape_rect(slide, Inches(8.5), Inches(4.5), Inches(4.3), Inches(2.5), CARD_BG, MEDIUM_GRAY)
    add_text_box(slide, Inches(8.7), Inches(4.6), Inches(3.9), Inches(0.5),
                 "📋  MAPEAMENTO DE BITS", font_size=14, color=ACCENT_BLUE, bold=True)

    bits_items = [
        "BIT 4  → Sistema habilitado (heartbeat)",
        "BIT 5  → Peça aprovada (OK)",
        "BIT 6  → Peça rejeitada (NOK)",
        "BIT 16 → PLC pronto (acknowledge)",
        "BIT 17 → PLC start (nova peça)",
    ]
    add_bullet_list(slide, Inches(8.7), Inches(5.2), Inches(3.9), Inches(1.5),
                    bits_items, font_size=11, color=LIGHT_GRAY, spacing=Pt(5))

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 10 — DASHBOARD E RASTREABILIDADE
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "DASHBOARD E RASTREABILIDADE",
                 font_size=30, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.05), Inches(12), Inches(0.5),
                 "Visão completa da produção em tempo real, com histórico e exportação automática.",
                 font_size=16, color=LIGHT_GRAY)

    # Card principal: Dashboard foto placeholder
    add_shape_rect(slide, Inches(0.5), Inches(1.8), Inches(7.5), Inches(4.5), CARD_BG, MEDIUM_GRAY)
    add_text_box(slide, Inches(1.5), Inches(3.5), Inches(5.5), Inches(1.0),
                 "[INSERIR SCREENSHOT DO DASHBOARD AQUI]",
                 font_size=16, color=MEDIUM_GRAY, alignment=PP_ALIGN.CENTER)
    add_text_box(slide, Inches(1.5), Inches(4.5), Inches(5.5), Inches(0.5),
                 "📸  Capture uma imagem do Dashboard em operação",
                 font_size=12, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)

    # Cards de funcionalidades
    dash_features = [
        ("📊", "Estatísticas em\nTempo Real",
         "Contadores OK/NOK\nTaxa de aprovação\nDefectivos por classe"),
        ("📈", "Gráfico de\nTendência",
         "Barras dos últimos\n14 dias\nIdentifica tendências"),
        ("📋", "Histórico\nFiltrável",
         "Tabela com todas\ninspeções, filtros\npor data e resultado"),
        ("📄", "Exportação Excel\nPor Turno",
         "Turno 1: 07:15-16:15\nTurno 2: 16:15-00:50\nTurno 3: 00:50-07:15"),
    ]

    for i, (icon, title, desc) in enumerate(dash_features):
        x = Inches(8.5)
        y = Inches(1.8) + i * Inches(1.35)
        add_shape_rect(slide, x, y, Inches(4.3), Inches(1.2), CARD_BG, MEDIUM_GRAY)
        add_text_box(slide, x + Inches(0.1), y + Inches(0.1),
                     Inches(0.5), Inches(0.5), icon,
                     font_size=18, color=ACCENT_BLUE)
        add_text_box(slide, x + Inches(0.6), y + Inches(0.05),
                     Inches(1.5), Inches(1.1), title,
                     font_size=12, color=WHITE, bold=True)
        add_text_box(slide, x + Inches(2.2), y + Inches(0.05),
                     Inches(2.0), Inches(1.1), desc,
                     font_size=10, color=LIGHT_GRAY)

    # Nota inferior: Retenção de dados
    add_shape_rect(slide, Inches(0.5), Inches(6.5), Inches(12.3), Inches(0.7), CARD_BG, ACCENT_BLUE)
    add_text_box(slide, Inches(0.7), Inches(6.55), Inches(11.8), Inches(0.6),
                 "🗄️  Banco de dados SQLite com retenção de 90 dias  |  Auto-limpeza diária  |  "
                 "Thread-safe para operação 24/7  |  Exportação Desktop automática",
                 font_size=13, color=WHITE, alignment=PP_ALIGN.CENTER)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 11 — SEGURANÇA E CONFIABILIDADE
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_GREEN)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "SEGURANÇA E CONFIABILIDADE",
                 font_size=30, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.05), Inches(12), Inches(0.5),
                 "Projetado para ambiente industrial 24/7 com múltiplas camadas de proteção.",
                 font_size=16, color=LIGHT_GRAY)

    safety_cards = [
        ("🔄", "Heartbeat Bidirecional",
         "Toggle do BIT 4 a cada 1s confirma que o sistema está vivo. "
         "Se parar: PLC detecta falha em 3 segundos e aciona contingência.",
         ACCENT_GREEN),
        ("⚛️", "Escrita Atômica",
         "Resultado OK ou REJEITADO nunca é ambíguo — escrita atômica garante que "
         "apenas UM bit esteja ativo. Impossível aprovar e rejeitar ao mesmo tempo.",
         ACCENT_BLUE),
        ("🔌", "Auto-Reconexão",
         "Se a comunicação PLC cair, o sistema tenta reconectar automaticamente. "
         "Timeout de 30s antes de fallback seguro (rejeição).",
         RGBColor(0x8B, 0x5C, 0xF6)),
        ("🛡️", "Anti-Falso-Positivo",
         "Limita detecções por imagem e exige confiança extra para múltiplos defeitos na mesma peça. "
         "Proteção contra ruído e reflexos.",
         ACCENT_GREEN),
        ("🧠", "GPU Warmup Automático",
         "Na inicialização, o sistema aquece GPU e modelos ONNX para garantir que a "
         "primeira peça seja processada na velocidade normal.",
         ACCENT_BLUE),
        ("📝", "Log Completo",
         "Toda inspeção é registrada com timestamp, resultado, confiança, duração e arquivo. "
         "Rastreabilidade total para auditoria.",
         RGBColor(0x8B, 0x5C, 0xF6)),
    ]

    for i, (icon, title, desc, color) in enumerate(safety_cards):
        col = i % 3
        row = i // 3
        x = Inches(0.3) + col * Inches(4.2)
        y = Inches(1.8) + row * Inches(2.6)

        add_shape_rect(slide, x, y, Inches(4.0), Inches(2.3), CARD_BG, color)
        add_text_box(slide, x + Inches(0.15), y + Inches(0.1),
                     Inches(0.5), Inches(0.5), icon, font_size=22, color=color)
        add_text_box(slide, x + Inches(0.65), y + Inches(0.1),
                     Inches(3.2), Inches(0.4), title, font_size=14, color=WHITE, bold=True)
        add_text_box(slide, x + Inches(0.15), y + Inches(0.6),
                     Inches(3.7), Inches(1.6), desc, font_size=11, color=LIGHT_GRAY)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 12 — COMPARATIVO
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "COMPARATIVO  —  Controlador vs. Sistema IA",
                 font_size=30, color=WHITE, bold=True)

    # Tabela comparativa manual
    headers = ["CRITÉRIO", "CONTROLADOR KEYENCE", "SISTEMA IA (YOLO)"]
    rows = [
        ["Detecção de poros", "❌  Não detecta", "✅  Alta sensibilidade (conf. 0.1%)"],
        ["Detecção de plásticos", "❌  Não detecta", "✅  Detecta com remoção de fundo"],
        ["Detecção de trincas", "❌  Não detecta", "✅  Classe treinada dedicada"],
        ["Acabamento usinagem", "❌  Rejeita (falso positivo)", "✅  IGNORA (filtro inteligente)"],
        ["Brilho superficial", "❌  Rejeita (falso positivo)", "✅  IGNORA (sem impacto)"],
        ["Calibração", "⚠️  Complexa / limitada", "✅  Ajuste por GUI em tempo real"],
        ["Rastreabilidade", "⚠️  Limitada", "✅  Banco de dados + Excel por turno"],
        ["Comunicação PLC", "✅  Integrada", "✅  Snap7 com heartbeat e handshake"],
        ["Adaptabilidade", "❌  Fixo por programação", "✅  Retreinável com novas imagens"],
        ["Custo de manutenção", "⚠️  Licenças + suporte Keyence", "✅  Software próprio, sem licença"],
    ]

    # Header row
    col_widths = [Inches(2.5), Inches(4.5), Inches(4.5)]
    col_starts = [Inches(0.5), Inches(3.1), Inches(7.7)]
    row_h = Inches(0.45)
    table_top = Inches(1.3)

    # Header bg
    for j, (header, cx, cw) in enumerate(zip(headers, col_starts, col_widths)):
        add_shape_rect(slide, cx, table_top, cw, Inches(0.5), ACCENT_BLUE)
        add_text_box(slide, cx + Inches(0.1), table_top + Inches(0.05),
                     cw - Inches(0.2), Inches(0.4), header,
                     font_size=12, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

    # Data rows
    for i, row_data in enumerate(rows):
        y = table_top + Inches(0.55) + i * row_h
        bg = CARD_BG if i % 2 == 0 else RGBColor(0x10, 0x14, 0x1C)

        for j, (cell, cx, cw) in enumerate(zip(row_data, col_starts, col_widths)):
            add_shape_rect(slide, cx, y, cw, row_h, bg, MEDIUM_GRAY)
            font_clr = WHITE if j == 0 else (ACCENT_RED if "❌" in cell else (ACCENT_GREEN if "✅" in cell else ACCENT_ORANGE))
            add_text_box(slide, cx + Inches(0.1), y + Inches(0.02),
                         cw - Inches(0.2), row_h - Inches(0.04), cell,
                         font_size=11, color=font_clr,
                         alignment=PP_ALIGN.CENTER if j > 0 else PP_ALIGN.LEFT,
                         bold=(j == 0))

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 13 — BENEFÍCIOS
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_GREEN)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "BENEFÍCIOS DO SISTEMA",
                 font_size=30, color=WHITE, bold=True)

    benefits = [
        ("🎯", "Detecção Precisa", "Identifica poros, plásticos e trincas que o Controlador não vê.\nReduz escape de peças defeituosas ao cliente.", ACCENT_GREEN),
        ("📉", "Redução de Refugo", "Elimina falsa rejeição por acabamento e brilho de usinagem.\nMenos peças boas descartadas = mais produtividade.", ACCENT_BLUE),
        ("💰", "Economia", "Sem custo de licença de software. Sem câmera adicional.\nROI rápido pela redução de refugo e garantia.", YELLOW_GOLD),
        ("📊", "Rastreabilidade Total", "Cada peça inspecionada é registrada com foto, resultado e confiança.\nExportação Excel por turno para controle de qualidade.", ACCENT_BLUE),
        ("🔧", "Manutenção Simples", "Thresholds ajustáveis pela interface. Modelo retreinável.\nSem dependência de fornecedor externo.", ACCENT_GREEN),
        ("🏭", "Pronto para Produção", "Integração PLC testada. Heartbeat. Auto-reconexão.\nDashboard 24/7. Executável Windows com 1 clique.", ACCENT_GREEN),
    ]

    for i, (icon, title, desc, color) in enumerate(benefits):
        col = i % 3
        row = i // 3
        x = Inches(0.3) + col * Inches(4.2)
        y = Inches(1.3) + row * Inches(3.0)

        add_shape_rect(slide, x, y, Inches(4.0), Inches(2.7), CARD_BG, color)

        # Barra colorida no topo do card
        add_shape_rect(slide, x, y, Inches(4.0), Inches(0.08), color)

        add_text_box(slide, x + Inches(0.15), y + Inches(0.2),
                     Inches(0.5), Inches(0.5), icon, font_size=26, color=color)
        add_text_box(slide, x + Inches(0.7), y + Inches(0.25),
                     Inches(3.1), Inches(0.4), title, font_size=16, color=WHITE, bold=True)
        add_text_box(slide, x + Inches(0.15), y + Inches(0.8),
                     Inches(3.7), Inches(1.8), desc, font_size=13, color=LIGHT_GRAY)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 14 — INTERFACE DO SISTEMA
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "INTERFACE DO SISTEMA",
                 font_size=30, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(1.05), Inches(12), Inches(0.5),
                 "Interface gráfica moderna, projetada para operadores industriais.",
                 font_size=16, color=LIGHT_GRAY)

    # Placeholder grande para screenshot
    add_shape_rect(slide, Inches(0.5), Inches(1.8), Inches(8.0), Inches(5.0), CARD_BG, MEDIUM_GRAY)
    add_text_box(slide, Inches(2.0), Inches(3.8), Inches(5.5), Inches(1.0),
                 "[INSERIR SCREENSHOT DA INTERFACE PRINCIPAL AQUI]",
                 font_size=16, color=MEDIUM_GRAY, alignment=PP_ALIGN.CENTER)
    add_text_box(slide, Inches(2.0), Inches(4.8), Inches(5.5), Inches(0.5),
                 "📸  Capture a tela do sistema em operação",
                 font_size=12, color=LIGHT_GRAY, alignment=PP_ALIGN.CENTER)

    # Features laterais
    gui_features = [
        ("🔍", "Modo Simulação", "Teste com imagens salvas\nsem conectar ao PLC"),
        ("⚡", "Modo Tempo Real", "Monitora pasta de rede\nresultado automático ao PLC"),
        ("🎨", "Tema Dark / Light", "Interface adaptável\npara diferentes ambientes"),
        ("🎛️", "Calibração Online", "Ajuste thresholds sem\nparar produção"),
        ("📊", "Aba Dashboard", "Estatísticas e gráficos\nintegrados na GUI"),
    ]

    for i, (icon, title, desc) in enumerate(gui_features):
        y = Inches(1.8) + i * Inches(1.0)
        add_shape_rect(slide, Inches(8.8), y, Inches(4.0), Inches(0.9), CARD_BG, MEDIUM_GRAY)
        add_text_box(slide, Inches(8.9), y + Inches(0.05),
                     Inches(0.4), Inches(0.4), icon, font_size=16, color=ACCENT_BLUE)
        add_text_box(slide, Inches(9.4), y + Inches(0.05),
                     Inches(1.5), Inches(0.35), title, font_size=12, color=WHITE, bold=True)
        add_text_box(slide, Inches(9.4), y + Inches(0.4),
                     Inches(3.3), Inches(0.5), desc, font_size=10, color=LIGHT_GRAY)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 15 — PRÓXIMOS PASSOS
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)
    add_shape_rect(slide, 0, 0, slide_w, Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(0.3), Inches(10), Inches(0.7),
                 "PRÓXIMOS PASSOS E EXPANSÃO",
                 font_size=30, color=WHITE, bold=True)

    next_steps = [
        ("1", "Validação em Produção",
         "Rodar em paralelo com o Controlador por 2 semanas. Comparar resultados e ajustar thresholds finais.",
         ACCENT_BLUE),
        ("2", "Homologação",
         "Aprovar com Qualidade e Engenharia. Documentar taxa de detecção, falsos positivos e tempo de ciclo.",
         ACCENT_GREEN),
        ("3", "Go-Live OP80",
         "Substituir o controle pelo Controlador. Sistema IA passa a ser o inspetor oficial da operação.",
         RGBColor(0x8B, 0x5C, 0xF6)),
        ("4", "Expansão",
         "Replicar para outras OPs e produtos. O mesmo framework suporta novos modelos com retreinamento.",
         YELLOW_GOLD),
    ]

    for i, (num, title, desc, color) in enumerate(next_steps):
        y = Inches(1.3) + i * Inches(1.45)

        # Número
        add_shape_rect(slide, Inches(0.5), y, Inches(0.7), Inches(0.7), color)
        add_text_box(slide, Inches(0.5), y + Inches(0.08),
                     Inches(0.7), Inches(0.5), num,
                     font_size=24, color=WHITE, bold=True, alignment=PP_ALIGN.CENTER)

        # Card
        add_shape_rect(slide, Inches(1.4), y, Inches(11.0), Inches(1.2), CARD_BG, color)
        add_text_box(slide, Inches(1.6), y + Inches(0.05),
                     Inches(10.5), Inches(0.4), title,
                     font_size=16, color=WHITE, bold=True)
        add_text_box(slide, Inches(1.6), y + Inches(0.5),
                     Inches(10.5), Inches(0.7), desc,
                     font_size=13, color=LIGHT_GRAY)

    # ────────────────────────────────────────────────────────────────────────
    # SLIDE 16 — ENCERRAMENTO
    # ────────────────────────────────────────────────────────────────────────
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_slide_bg(slide, DARK_BG)

    # Barra lateral esquerda azul
    add_shape_rect(slide, 0, 0, Inches(0.12), slide_h, ACCENT_BLUE)

    add_shape_rect(slide, Inches(0.5), Inches(1.5), Inches(1.2), Inches(0.06), ACCENT_BLUE)

    add_text_box(slide, Inches(0.5), Inches(1.7), Inches(12), Inches(1.0),
                 "OBRIGADO", font_size=48, color=WHITE, bold=True)

    add_text_box(slide, Inches(0.5), Inches(2.8), Inches(12), Inches(0.8),
                 "Sistema de Inspeção Visual com Inteligência Artificial",
                 font_size=24, color=ACCENT_BLUE)

    add_shape_rect(slide, Inches(0.5), Inches(3.8), Inches(4.0), Inches(0.03), MEDIUM_GRAY)

    add_text_box(slide, Inches(0.5), Inches(4.2), Inches(10), Inches(0.5),
                 "Detecção inteligente  •  Zero falso positivo por acabamento  •  Integração PLC nativa",
                 font_size=16, color=LIGHT_GRAY)

    add_text_box(slide, Inches(0.5), Inches(5.0), Inches(10), Inches(0.5),
                 "OP80  •  Mancais  •  YOLOv8  •  PLC Siemens S7",
                 font_size=14, color=MEDIUM_GRAY)

    # Card de resumo
    add_shape_rect(slide, Inches(8.0), Inches(1.5), Inches(4.8), Inches(4.5), CARD_BG, ACCENT_BLUE)

    summary_items = [
        "✅  Detecta poros, plásticos e trincas",
        "",
        "✅  Elimina falsa rejeição por acabamento",
        "",
        "✅  Sem câmera adicional — usa Keyence",
        "",
        "✅  Integração PLC com heartbeat",
        "",
        "✅  Dashboard + Excel por turno",
        "",
        "✅  Software próprio — sem licença",
    ]
    add_bullet_list(slide, Inches(8.3), Inches(1.8), Inches(4.2), Inches(4.0),
                    summary_items, font_size=14, color=WHITE, spacing=Pt(2))

    add_text_box(slide, Inches(0.5), Inches(6.5), Inches(6), Inches(0.4),
                 "Fevereiro 2026", font_size=12, color=MEDIUM_GRAY)

    return prs


# ═══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    output_path = os.path.join(os.path.dirname(__file__), "Apresentacao_Sistema_Inspecao_IA.pptx")
    prs = build_presentation()
    prs.save(output_path)
    print(f"✅  Apresentação gerada com sucesso: {output_path}")
    print(f"    Total de slides: {len(prs.slides)}")
    print(f"\n📌  Lembre-se de inserir as fotos nos placeholders marcados!")
