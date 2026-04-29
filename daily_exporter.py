"""Exportador automático de turnos para Excel.

Turnos configurados:
  Turno 1: 07:15 – 16:15
  Turno 2: 16:15 – 00:50 (dia seguinte)
  Turno 3: 00:50 – 07:15

Ao fim de cada turno, gera automaticamente um arquivo .xlsx na pasta
  C:\\Users\\<usuario>\\Desktop\\dashboard\\
  Nomeado como: 2026-02-19_Turno1.xlsx

Pode também ser acionado manualmente via DashboardWidget.
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Dict, Optional

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Definição de turnos
# ---------------------------------------------------------------------------

SHIFTS = [
    {
        "name": "Turno 1",
        "label": "Turno1",
        "start": "07:15",
        "end":   "16:15",
        "overnight": False,   # começo e fim no mesmo dia
    },
    {
        "name": "Turno 2",
        "label": "Turno2",
        "start": "16:15",
        "end":   "00:50",     # termina após meia-noite
        "overnight": True,
    },
    {
        "name": "Turno 3",
        "label": "Turno3",
        "start": "00:50",
        "end":   "07:15",
        "overnight": False,
    },
]


def _get_desktop_export_dir() -> Path:
    """Retorna  %USERPROFILE%\\Desktop\\dashboard, criando se necessário."""
    desktop = Path(os.environ.get("USERPROFILE", Path.home())) / "Desktop" / "dashboard"
    desktop.mkdir(parents=True, exist_ok=True)
    return desktop


def _current_shift() -> Optional[Dict]:
    """Retorna o turno atualmente ativo (ou None fora de hora)."""
    now = datetime.now()
    current_time = now.strftime("%H:%M")

    for shift in SHIFTS:
        s, e = shift["start"], shift["end"]
        if shift["overnight"]:
            # Turno 2: 16:15 – 00:50  →  ativo se >= 16:15 OU <= 00:50
            if current_time >= s or current_time <= e:
                return shift
        else:
            if s <= current_time <= e:
                return shift
    return None


def _shift_for_export_time(trigger_time: str) -> Optional[Dict]:
    """Dado o horário de disparo (fim de turno), retorna qual turno exportar."""
    for shift in SHIFTS:
        if shift["end"] == trigger_time:
            return shift
    return None


def _seconds_until(target_hhmm: str) -> float:
    """Segundos até o próximo HH:MM (pode ser amanhã)."""
    now = datetime.now()
    h, m = map(int, target_hhmm.split(":"))
    target = now.replace(hour=h, minute=m, second=5, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


# ---------------------------------------------------------------------------
# Gerador de Excel
# ---------------------------------------------------------------------------

def _to_hhmm(timestamp: str) -> str:
    """Extrai HH de um timestamp '2026-02-19 14:32:01'."""
    try:
        return timestamp[11:13]   # hora como string "14"
    except Exception:
        return "00"


def export_shift_to_excel(
    rows: List[Dict],
    shift: Dict,
    date_str: str,
    export_dir: Path,
) -> Path:
    """Gera o arquivo Excel de um turno e retorna o caminho criado.

    Estrutura:
      Aba 'Resumo'   – KPIs do turno
      Aba 'Registros'– Todos os registros do turno
      Aba 'Por Hora' – Contagem OK / REJ por hora
    """
    import openpyxl
    from openpyxl.styles import (
        Font, PatternFill, Alignment, Border, Side, numbers
    )
    from openpyxl.chart import BarChart, Reference
    from openpyxl.utils import get_column_letter

    # ── Cores ────────────────────────────────────────────────────────
    C_HEADER_BG   = "1F3864"   # azul escuro
    C_HEADER_FG   = "FFFFFF"
    C_OK_BG       = "C6EFCE"   # verde claro
    C_OK_FG       = "276221"
    C_REJ_BG      = "FFC7CE"   # vermelho claro
    C_REJ_FG      = "9C0006"
    C_TITLE_BG    = "2E75B6"
    C_TITLE_FG    = "FFFFFF"
    C_ALT_ROW     = "EBF3FB"

    def _fill(hex_color: str) -> PatternFill:
        return PatternFill("solid", fgColor=hex_color)

    def _font(bold=False, color="000000", size=10) -> Font:
        return Font(bold=bold, color=color, size=size, name="Calibri")

    def _border() -> Border:
        thin = Side(style="thin", color="BFBFBF")
        return Border(left=thin, right=thin, top=thin, bottom=thin)

    def _center() -> Alignment:
        return Alignment(horizontal="center", vertical="center")

    # ── Calcular KPIs ────────────────────────────────────────────────
    total  = len(rows)
    ok     = sum(1 for r in rows if r.get("result") == "OK")
    rej    = total - ok
    rate   = (ok / total * 100) if total else 0.0

    defect_counts: Dict[str, int] = {}
    for r in rows:
        if r.get("result") == "REJEITADO" and r.get("defect_type"):
            d = r["defect_type"]
            defect_counts[d] = defect_counts.get(d, 0) + 1

    # Por hora
    hourly: Dict[str, Dict[str, int]] = {}
    for r in rows:
        h = _to_hhmm(r.get("timestamp", ""))
        if h not in hourly:
            hourly[h] = {"ok": 0, "rej": 0}
        if r.get("result") == "OK":
            hourly[h]["ok"] += 1
        else:
            hourly[h]["rej"] += 1
    hourly_sorted = sorted(hourly.items())

    # ── Workbook ─────────────────────────────────────────────────────
    wb = openpyxl.Workbook()

    # ═══════════════════════════════════════════════════════════════
    # ABA 1 — RESUMO
    # ═══════════════════════════════════════════════════════════════
    ws_r = wb.active
    ws_r.title = "Resumo"
    ws_r.sheet_view.showGridLines = False
    ws_r.column_dimensions["A"].width = 28
    ws_r.column_dimensions["B"].width = 20

    def _write_kpi(ws, row: int, label: str, value, color_bg: str, color_fg: str):
        c_lbl = ws.cell(row=row, column=1, value=label)
        c_lbl.font = _font(bold=True, color="333333")
        c_lbl.fill = _fill("F2F2F2")
        c_lbl.border = _border()
        c_lbl.alignment = Alignment(vertical="center")

        c_val = ws.cell(row=row, column=2, value=value)
        c_val.font = _font(bold=True, color=color_fg, size=11)
        c_val.fill = _fill(color_bg)
        c_val.border = _border()
        c_val.alignment = _center()
        return c_val

    # Título
    ws_r.merge_cells("A1:B1")
    t = ws_r["A1"]
    t.value = f"RELATÓRIO DE INSPEÇÃO — {shift['name'].upper()}"
    t.font = _font(bold=True, color=C_TITLE_FG, size=13)
    t.fill = _fill(C_TITLE_BG)
    t.alignment = _center()
    ws_r.row_dimensions[1].height = 28

    ws_r.merge_cells("A2:B2")
    d = ws_r["A2"]
    d.value = f"Data: {date_str}   |   Período: {shift['start']} – {shift['end']}"
    d.font = _font(color="555555", size=9)
    d.fill = _fill("EBF3FB")
    d.alignment = _center()

    ws_r.cell(row=3, column=1).value = ""

    kpis = [
        ("Total de Inspeções", total,          "DDEBF7", "1F3864"),
        ("Total Aprovadas",    ok,              C_OK_BG,  C_OK_FG),
        ("Total Rejeitadas",   rej,             C_REJ_BG, C_REJ_FG),
        ("Taxa de Aprovação",  f"{rate:.1f} %", C_OK_BG if rate >= 95 else C_REJ_BG,
                                                C_OK_FG if rate >= 95 else C_REJ_FG),
    ]
    if defect_counts:
        top_defect = max(defect_counts, key=lambda k: defect_counts[k])
        kpis.append(("Defeito Mais Frequente", f"{top_defect} ({defect_counts[top_defect]}×)", "FFF2CC", "7F6000"))

    for i, (label, value, bg, fg) in enumerate(kpis):
        _write_kpi(ws_r, 4 + i, label, value, bg, fg)
        ws_r.row_dimensions[4 + i].height = 22

    # Defeitos individuais
    if defect_counts:
        row_d = 4 + len(kpis) + 1
        ws_r.merge_cells(f"A{row_d}:B{row_d}")
        h = ws_r[f"A{row_d}"]
        h.value = "CONTAGEM POR TIPO DE DEFEITO"
        h.font = _font(bold=True, color=C_HEADER_FG)
        h.fill = _fill(C_HEADER_BG)
        h.alignment = _center()
        row_d += 1
        for defect, count in sorted(defect_counts.items(), key=lambda x: -x[1]):
            ws_r.cell(row=row_d, column=1, value=defect).border = _border()
            c = ws_r.cell(row=row_d, column=2, value=count)
            c.fill = _fill(C_REJ_BG)
            c.font = _font(bold=True, color=C_REJ_FG)
            c.border = _border()
            c.alignment = _center()
            row_d += 1

    # ═══════════════════════════════════════════════════════════════
    # ABA 2 — REGISTROS
    # ═══════════════════════════════════════════════════════════════
    ws_d = wb.create_sheet("Registros")
    ws_d.sheet_view.showGridLines = False
    col_widths = [20, 12, 18, 12, 40]
    headers    = ["Data/Hora", "Resultado", "Tipo Defeito", "Confiança", "Arquivo"]
    for col, (h_lbl, w) in enumerate(zip(headers, col_widths), start=1):
        ws_d.column_dimensions[get_column_letter(col)].width = w
        cell = ws_d.cell(row=1, column=col, value=h_lbl)
        cell.font      = _font(bold=True, color=C_HEADER_FG)
        cell.fill      = _fill(C_HEADER_BG)
        cell.border    = _border()
        cell.alignment = _center()
    ws_d.row_dimensions[1].height = 18
    ws_d.freeze_panes = "A2"

    for row_i, rec in enumerate(rows, start=2):
        result = rec.get("result", "")
        is_ok  = result == "OK"
        alt    = (row_i % 2 == 0)

        vals = [
            rec.get("timestamp", ""),
            result,
            rec.get("defect_type") or "—",
            rec.get("confidence", 0),
            rec.get("filename") or "—",
        ]
        for col, val in enumerate(vals, start=1):
            cell = ws_d.cell(row=row_i, column=col, value=val)
            cell.border    = _border()
            cell.alignment = Alignment(vertical="center")

            if col == 2:   # Resultado
                cell.font = _font(bold=True,
                                  color=C_OK_FG if is_ok else C_REJ_FG)
                cell.fill = _fill(C_OK_BG if is_ok else C_REJ_BG)
                cell.alignment = _center()
            elif col == 4:  # Confiança – formatar como %
                cell.number_format = "0.000"
                cell.alignment = _center()
                cell.fill = _fill(C_ALT_ROW if alt else "FFFFFF")
            else:
                cell.fill = _fill(C_ALT_ROW if alt else "FFFFFF")

    # ═══════════════════════════════════════════════════════════════
    # ABA 3 — POR HORA (com gráfico)
    # ═══════════════════════════════════════════════════════════════
    ws_h = wb.create_sheet("Por Hora")
    ws_h.sheet_view.showGridLines = False
    ws_h.column_dimensions["A"].width = 10
    ws_h.column_dimensions["B"].width = 10
    ws_h.column_dimensions["C"].width = 12

    for col, h_lbl in enumerate(["Hora", "OK", "Reprovadas"], start=1):
        cell = ws_h.cell(row=1, column=col, value=h_lbl)
        cell.font   = _font(bold=True, color=C_HEADER_FG)
        cell.fill   = _fill(C_HEADER_BG)
        cell.border = _border()
        cell.alignment = _center()

    for row_i, (hour, counts) in enumerate(hourly_sorted, start=2):
        ws_h.cell(row=row_i, column=1, value=f"{hour}h").alignment = _center()
        ws_h.cell(row=row_i, column=2, value=counts["ok"]).alignment = _center()
        ws_h.cell(row=row_i, column=3, value=counts["rej"]).alignment = _center()
        for col in range(1, 4):
            ws_h.cell(row=row_i, column=col).border = _border()

    # Gráfico de barras agrupadas por hora
    if len(hourly_sorted) >= 2:
        chart = BarChart()
        chart.type        = "col"
        chart.grouping    = "clustered"
        chart.title       = f"Inspeções por Hora – {shift['name']}"
        chart.y_axis.title = "Quantidade"
        chart.x_axis.title = "Hora"
        chart.width  = 22
        chart.height = 14

        last_row = 1 + len(hourly_sorted)
        data_ref = Reference(ws_h, min_col=2, max_col=3, min_row=1, max_row=last_row)
        cats_ref = Reference(ws_h, min_col=1, min_row=2, max_row=last_row)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)

        # Cores OK=verde, REJ=vermelho
        chart.series[0].graphicalProperties.solidFill = "70AD47"
        chart.series[1].graphicalProperties.solidFill = "FF0000"

        ws_h.add_chart(chart, "E2")

    # ── Salvar ───────────────────────────────────────────────────────
    filename = f"{date_str}_{shift['label']}.xlsx"
    out_path = export_dir / filename
    wb.save(str(out_path))
    log.info("[Export] Arquivo salvo: %s", out_path)
    return out_path


# ---------------------------------------------------------------------------
# Scheduler automático
# ---------------------------------------------------------------------------

class ShiftExporter:
    """Daemon thread que dispara o export ao fim de cada turno.

    Inclui mecanismo de catch-up: ao iniciar, verifica os últimos
    CATCHUP_DAYS dias e gera automaticamente exports que não existem
    mas que possuem dados no banco.

    Garantias de robustez:
    - Loop inteiro protegido por try/except (thread nunca morre)
    - Auto-restart se a thread parar inesperadamente
    - Flag `alive` e propriedades `next_trigger` / `last_export_path`
      para monitoramento pelo dashboard
    """

    # Horários de disparo = fim de cada turno
    TRIGGER_TIMES = ["07:15", "16:15", "00:50"]
    CATCHUP_DAYS = 30   # Dias para trás ao verificar exports perdidos (fallback)
    _RETRY_WAIT = 60   # Segundos de espera antes de retry após erro fatal

    def __init__(self, db, export_dir: Optional[Path] = None):
        from inspection_db import InspectionDB
        self._db: InspectionDB = db
        self._export_dir = export_dir or _get_desktop_export_dir()
        self._callback = None   # chamado após export  (path: Path)

        # Estado observável pelo dashboard
        self._alive = False
        self._next_trigger: Optional[str] = None
        self._next_trigger_dt: Optional[datetime] = None
        self._last_export_path: Optional[Path] = None
        self._last_export_time: Optional[datetime] = None
        self._consecutive_errors = 0
        self._thread: Optional[threading.Thread] = None
        # Evento de shutdown — permite parar o scheduler e acordar a thread
        # imediatamente (sem esperar o próximo trigger). Antes usávamos
        # `threading.Event().wait(...)` (instâncias descartáveis), o que
        # impedia qualquer parada limpa.
        self._shutdown = threading.Event()

        self._start()

    def stop(self, wait: bool = False, timeout: float = 5.0) -> None:
        """Sinaliza o scheduler para parar. Acorda imediatamente o sleep."""
        self._shutdown.set()
        if wait and self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def set_callback(self, fn):
        """Registra função chamada com o Path do arquivo gerado."""
        self._callback = fn

    @property
    def alive(self) -> bool:
        """True se a thread do scheduler está rodando."""
        return self._alive and self._thread is not None and self._thread.is_alive()

    @property
    def next_trigger(self) -> Optional[str]:
        """Próximo horário de export agendado (HH:MM) ou None."""
        return self._next_trigger

    @property
    def next_trigger_dt(self) -> Optional[datetime]:
        """Datetime exato do próximo export agendado."""
        return self._next_trigger_dt

    @property
    def last_export_path(self) -> Optional[Path]:
        """Path do último arquivo exportado com sucesso."""
        return self._last_export_path

    @property
    def last_export_time(self) -> Optional[datetime]:
        """Datetime do último export bem-sucedido."""
        return self._last_export_time

    def ensure_alive(self) -> bool:
        """Re-inicia a thread se ela morreu. Retorna True se está viva."""
        if self.alive:
            return True
        log.warning("[Export] Thread do scheduler não está viva — reiniciando")
        self._start()
        return self.alive

    def _start(self):
        self._alive = False
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="ShiftExporter"
        )
        self._thread.start()

    def _loop(self):
        self._alive = True
        log.info("[Export] Scheduler iniciado — thread %s", threading.current_thread().name)

        # ── Catch-up: gerar exports perdidos dos últimos N dias ──────
        try:
            self._catchup_missed_exports()
        except Exception as exc:
            log.exception("[Export] Erro no catch-up de exports perdidos: %s", exc)

        while not self._shutdown.is_set():
            try:
                # Encontrar o próximo trigger mais próximo
                now = datetime.now()
                nxt_seconds = None
                nxt_trigger = None
                for trigger in self.TRIGGER_TIMES:
                    secs = _seconds_until(trigger)
                    if nxt_seconds is None or secs < nxt_seconds:
                        nxt_seconds = secs
                        nxt_trigger = trigger

                self._next_trigger = nxt_trigger
                self._next_trigger_dt = now + timedelta(seconds=nxt_seconds)
                log.info(
                    "[Export] Próximo export (%s) em %.0f min",
                    nxt_trigger, nxt_seconds / 60,
                )
                # Aguarda no evento de shutdown — retorna True se foi acordado
                # por stop() (interrompemos o loop), False após timeout natural.
                if self._shutdown.wait(nxt_seconds):
                    break

                # Após acordar, re-verificar qual trigger realmente deveria
                # ser exportado (protege contra suspend/resume do SO)
                shift = _shift_for_export_time(nxt_trigger)
                if shift:
                    out = self.export_shift(shift)
                    if out:
                        self._last_export_path = out
                        self._last_export_time = datetime.now()
                        self._consecutive_errors = 0
                        if self._callback:
                            try:
                                self._callback(out)
                            except Exception:
                                pass  # callback nunca deve derrubar o scheduler

            except Exception as exc:
                self._consecutive_errors += 1
                log.exception(
                    "[Export] Erro no loop do scheduler (tentativa %d): %s",
                    self._consecutive_errors, exc,
                )
                # Esperar antes de tentar novamente para evitar busy-loop —
                # mas continuar reagindo ao shutdown.
                if self._shutdown.wait(self._RETRY_WAIT):
                    break

        self._alive = False
        log.info("[Export] Scheduler encerrado")

    # ------------------------------------------------------------------
    # Catch-up de exports perdidos
    # ------------------------------------------------------------------

    def _catchup_missed_exports(self) -> None:
        """Verifica TODAS as datas com dados no DB e gera exports ausentes.

        Abordagem DB-driven: consulta as datas distintas que possuem inspeções
        e gera o relatório de cada turno cujo fim já passou e cujo arquivo
        .xlsx ainda não existe. Muito mais robusto que o antigo limite de N dias.
        """
        now = datetime.now()
        generated = 0

        try:
            dates = self._db.get_distinct_dates()
        except Exception as exc:
            log.warning("[Export] Catch-up: erro ao obter datas do DB: %s", exc)
            # Fallback: usar CATCHUP_DAYS
            dates = [
                (now - timedelta(days=d)).strftime("%Y-%m-%d")
                for d in range(self.CATCHUP_DAYS, -1, -1)
            ]

        for date_str in dates:
            for shift in SHIFTS:
                # Determinar se este turno já terminou
                if not self._shift_has_ended(shift, date_str, now):
                    continue

                # Verificar se o arquivo já existe
                filename = f"{date_str}_{shift['label']}.xlsx"
                out_path = self._export_dir / filename
                if out_path.exists():
                    continue

                # Consultar DB para ver se há dados
                self._db._flush_pending()
                rows = self._db.get_shift_data(
                    date_str=date_str,
                    shift_start=shift["start"],
                    shift_end=shift["end"],
                )

                if not rows:
                    continue

                # Gerar export retroativo
                try:
                    export_shift_to_excel(
                        rows=rows,
                        shift=shift,
                        date_str=date_str,
                        export_dir=self._export_dir,
                    )
                    generated += 1
                    log.info(
                        "[Export] Catch-up: gerado %s (%d registros)",
                        filename, len(rows),
                    )
                    if self._callback:
                        self._callback(out_path)
                except Exception as exc:
                    log.warning(
                        "[Export] Catch-up: erro ao gerar %s: %s",
                        filename, exc,
                    )

        if generated > 0:
            log.info("[Export] Catch-up concluído: %d exports retroativos gerados", generated)
        else:
            log.info("[Export] Catch-up: nenhum export perdido encontrado")

    @staticmethod
    def _shift_has_ended(shift: Dict, date_str: str, now: datetime) -> bool:
        """Retorna True se o turno referente a date_str já terminou."""
        end_h, end_m = map(int, shift["end"].split(":"))
        ref = datetime.strptime(date_str, "%Y-%m-%d")

        if shift["overnight"]:
            # Turno que cruza meia-noite: fim é no dia SEGUINTE
            end_dt = ref.replace(hour=end_h, minute=end_m) + timedelta(days=1)
        else:
            end_dt = ref.replace(hour=end_h, minute=end_m)

        return now > end_dt

    def export_shift(self, shift: Dict, date_str: Optional[str] = None) -> Optional[Path]:
        """Exporta um turno específico. Retorna o Path do arquivo ou None."""
        # Determinar data de referência
        now = datetime.now()
        if date_str is None:
            # Para turno 3 (00:50–07:15) exportado às 07:15, a data é a de hoje
            # Para turno 2 (16:15–00:50) exportado às 00:50, os dados são de ontem/hoje
            if shift["end"] == "00:50":
                # Shift 2 começa ontem e termina hoje de madrugada
                date_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")
            else:
                date_str = now.strftime("%Y-%m-%d")

        # Buscar dados do turno
        self._db._flush_pending()  # garantir que todos os dados estão no DB
        rows = self._db.get_shift_data(
            date_str=date_str,
            shift_start=shift["start"],
            shift_end=shift["end"],
        )

        log.info("[Export] %s %s: %d registros encontrados", shift["name"], date_str, len(rows))

        out_path = export_shift_to_excel(
            rows=rows,
            shift=shift,
            date_str=date_str,
            export_dir=self._export_dir,
        )
        return out_path

    def export_now(self, shift_label: Optional[str] = None) -> Optional[Path]:
        """Exporta manualmente o turno atual (ou o especificado por label)."""
        if shift_label:
            shift = next((s for s in SHIFTS if s["label"] == shift_label), None)
        else:
            shift = _current_shift()

        if not shift:
            log.warning("[Export] Nenhum turno ativo no momento para exportação manual")
            return None

        return self.export_shift(shift)

    def export_specific(self, date_str: str, shift_label: str) -> Optional[Path]:
        """Exporta um turno específico de uma data passada.

        Args:
            date_str: Data no formato 'YYYY-MM-DD'
            shift_label: Label do turno ('Turno1', 'Turno2', 'Turno3')

        Returns:
            Path do arquivo gerado ou None se não há dados.
        """
        shift = next((s for s in SHIFTS if s["label"] == shift_label), None)
        if not shift:
            log.warning("[Export] Turno '%s' não encontrado", shift_label)
            return None

        return self.export_shift(shift, date_str=date_str)

    @property
    def export_dir(self) -> Path:
        return self._export_dir
