"""Dashboard widget for the inspection system.

Modules
-------
  1. Summary cards   – OK / REJECT counts + rates per period
  2. Trend chart     – Bar chart (last 14 days) via QPainter
  3. History table   – Filterable QTableWidget of recent inspections
  4. Defect bar chart – Horizontal bars per defect class
  5. Alert panel     – Last N rejections

No external dependencies — pure PyQt6 + inspection_db.
"""

from __future__ import annotations

import math
import threading
from datetime import datetime, timedelta
from typing import List, Optional

from PyQt6.QtCore import Qt, QTimer, QRectF, QSize, pyqtSignal

try:
    from daily_exporter import SHIFTS, _current_shift
    _SHIFTS_AVAILABLE = True
except ImportError:
    SHIFTS = []
    _SHIFTS_AVAILABLE = False
    def _current_shift():  # type: ignore[misc]
        return None
from PyQt6.QtGui import (
    QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QBrush,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from inspection_db import InspectionDB

# ---------------------------------------------------------------------------
# Colour palette – two themes
# ---------------------------------------------------------------------------

PALETTE_DARK = {
    "bg": "#0D1117",
    "card": "#161B22",
    "border": "#30363D",
    "text": "#E6EDF3",
    "subtext": "#8B949E",
    "ok": "#3FB950",
    "rej": "#F85149",
    "bar_ok": "#238636",
    "bar_rej": "#B91C1C",
    "bar_neutral": "#1F6FEB",
    "header_bg": "#21262D",
    "row_alt": "#0D1117",
    "row_normal": "#161B22",
    "highlight": "#1F6FEB",
    "alert_bg": "#2D1B18",
    "alert_border": "#F85149",
}

PALETTE_LIGHT = {
    "bg": "#FFFFFF",
    "card": "#F6F8FA",
    "border": "#D0D7DE",
    "text": "#1F2328",
    "subtext": "#636C76",
    "ok": "#1A7F37",
    "rej": "#CF222E",
    "bar_ok": "#2DA44E",
    "bar_rej": "#CF222E",
    "bar_neutral": "#0969DA",
    "header_bg": "#EAF5FF",
    "row_alt": "#F6F8FA",
    "row_normal": "#FFFFFF",
    "highlight": "#0969DA",
    "alert_bg": "#FFEBE9",
    "alert_border": "#CF222E",
}


# ---------------------------------------------------------------------------
# Module 1 – Summary Cards
# ---------------------------------------------------------------------------

class _SummaryCard(QFrame):
    """Single stat card: period label + OK count + REJECT count + rate."""

    def __init__(self, period: str, palette: dict, parent=None):
        super().__init__(parent)
        self._palette = palette
        self._period = period
        self._ok = 0
        self._rej = 0
        self._build()

    def _build(self):
        self.setFrameShape(QFrame.Shape.Box)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        self._lbl_period = QLabel(self._period)
        f = self._lbl_period.font()
        f.setPointSize(8)
        f.setBold(True)
        self._lbl_period.setFont(f)

        self._lbl_ok = QLabel("OK: 0")
        self._lbl_rej = QLabel("REJ: 0")
        self._lbl_rate = QLabel("100.0 %")

        for lbl in (self._lbl_ok, self._lbl_rej, self._lbl_rate):
            f2 = lbl.font()
            f2.setPointSize(9)
            lbl.setFont(f2)

        layout.addWidget(self._lbl_period)
        layout.addWidget(self._lbl_ok)
        layout.addWidget(self._lbl_rej)
        layout.addWidget(self._lbl_rate)
        self._apply_style()

    def update_data(self, ok: int, rej: int):
        self._ok = ok
        self._rej = rej
        total = ok + rej
        rate = (ok / total * 100) if total else 100.0

        p = self._palette
        self._lbl_ok.setText(f"✅ OK: {ok}")
        self._lbl_rej.setText(f"❌ REJ: {rej}")
        self._lbl_rate.setText(f"Taxa OK: {rate:.1f} %")

        rate_color = p["ok"] if rate >= 95 else (p["rej"] if rate < 85 else "#E3B341")
        self._lbl_rate.setStyleSheet(f"color: {rate_color}; font-weight: bold;")

    def apply_palette(self, palette: dict):
        self._palette = palette
        self._apply_style()

    def _apply_style(self):
        p = self._palette
        self.setStyleSheet(f"""
            QFrame {{
                background: {p['card']};
                border: 1px solid {p['border']};
                border-radius: 8px;
            }}
        """)
        self._lbl_period.setStyleSheet(f"color: {p['subtext']}; border: none;")
        self._lbl_ok.setStyleSheet(f"color: {p['ok']}; border: none;")
        self._lbl_rej.setStyleSheet(f"color: {p['rej']}; border: none;")


class SummaryModule(QWidget):
    """Row of 4 summary cards: Turno Atual / Hoje / Semana / Mês."""

    def __init__(self, palette: dict, parent=None):
        super().__init__(parent)
        self._palette = palette
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._cards = {
            "shift": _SummaryCard("TURNO", palette, self),
            "today": _SummaryCard("HOJE", palette, self),
            "week":  _SummaryCard("SEMANA", palette, self),
            "month": _SummaryCard("MÊS", palette, self),
        }
        for card in self._cards.values():
            layout.addWidget(card)

    def refresh(self, summary: dict):
        # Turno card — título dinâmico com nome do turno
        shift_label = summary.get("shift_label", "TURNO")
        self._cards["shift"]._lbl_period.setText(shift_label)
        self._cards["shift"].update_data(
            summary.get("shift_ok", 0), summary.get("shift_rej", 0)
        )
        self._cards["today"].update_data(summary.get("today_ok", 0), summary.get("today_rej", 0))
        self._cards["week"].update_data(summary.get("week_ok", 0),   summary.get("week_rej", 0))
        self._cards["month"].update_data(summary.get("month_ok", 0), summary.get("month_rej", 0))

    def apply_palette(self, palette: dict):
        self._palette = palette
        for card in self._cards.values():
            card.apply_palette(palette)


# ---------------------------------------------------------------------------
# Module 2 – Trend Chart (pure QPainter)
# ---------------------------------------------------------------------------

class TrendChart(QWidget):
    """Grouped bar chart showing OK/REJECT per day for the last N days."""

    BAR_SPACING = 2
    GROUP_SPACING = 8

    def __init__(self, palette: dict, parent=None):
        super().__init__(parent)
        self._palette = palette
        self._data: List[dict] = []  # [{day, ok, rej}, ...]
        self.setMinimumHeight(160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_data(self, data: List[dict]):
        self._data = data
        self.update()

    def apply_palette(self, palette: dict):
        self._palette = palette
        self.update()

    def paintEvent(self, event):  # noqa: N802
        if not self._data:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = self._palette

        w = self.width()
        h = self.height()

        # Layout constants
        pad_left = 40
        pad_right = 12
        pad_top = 16
        pad_bottom = 36
        chart_w = w - pad_left - pad_right
        chart_h = h - pad_top - pad_bottom

        n = len(self._data)
        if n == 0 or chart_w <= 0 or chart_h <= 0:
            painter.end()
            return

        max_val = max(max(d["ok"], d["rej"]) for d in self._data)
        if max_val == 0:
            max_val = 1

        group_w = chart_w / n
        bar_w = max(2.0, (group_w - self.GROUP_SPACING) / 2 - self.BAR_SPACING)

        # Background
        painter.fillRect(0, 0, w, h, QColor(p["bg"]))

        # Grid lines (horizontal)
        grid_lines = 4
        grid_pen = QPen(QColor(p["border"]))
        grid_pen.setWidth(1)
        painter.setPen(grid_pen)
        font = QFont()
        font.setPointSize(7)
        painter.setFont(font)
        for i in range(grid_lines + 1):
            y = pad_top + chart_h - int(chart_h * i / grid_lines)
            painter.drawLine(pad_left, y, w - pad_right, y)
            val_label = str(int(max_val * i / grid_lines))
            painter.setPen(QColor(p["subtext"]))
            painter.drawText(2, y + 4, 34, 12, Qt.AlignmentFlag.AlignRight, val_label)
            painter.setPen(grid_pen)

        # Bars
        for idx, day_data in enumerate(self._data):
            gx = pad_left + idx * group_w + self.GROUP_SPACING / 2

            # OK bar
            ok_h = int(chart_h * day_data["ok"] / max_val)
            ok_rect = QRectF(gx, pad_top + chart_h - ok_h, bar_w, ok_h)
            painter.fillRect(ok_rect, QColor(p["bar_ok"]))

            # REJ bar
            rej_h = int(chart_h * day_data["rej"] / max_val)
            rej_rect = QRectF(gx + bar_w + self.BAR_SPACING, pad_top + chart_h - rej_h, bar_w, rej_h)
            painter.fillRect(rej_rect, QColor(p["bar_rej"]))

            # X label (day number only: MM-DD)
            label = day_data["day"][5:]  # "2026-02-19" → "02-19"
            painter.setPen(QColor(p["subtext"]))
            lx = int(gx)
            painter.drawText(lx, pad_top + chart_h + 4, int(group_w), 14,
                             Qt.AlignmentFlag.AlignHCenter, label)

        # Legend
        legend_y = 2
        legend_x = pad_left + 4
        painter.fillRect(QRectF(legend_x, legend_y, 10, 10), QColor(p["bar_ok"]))
        painter.setPen(QColor(p["text"]))
        painter.setFont(font)
        painter.drawText(legend_x + 14, legend_y, 30, 12, Qt.AlignmentFlag.AlignLeft, "OK")
        painter.fillRect(QRectF(legend_x + 48, legend_y, 10, 10), QColor(p["bar_rej"]))
        painter.drawText(legend_x + 62, legend_y, 40, 12, Qt.AlignmentFlag.AlignLeft, "REJ")

        painter.end()


# ---------------------------------------------------------------------------
# Module 3 – History Table
# ---------------------------------------------------------------------------

class HistoryModule(QWidget):
    """Filterable table of recent inspection records."""

    COLUMNS = ["Data/Hora", "Resultado", "Tipo Defeito", "Confiança", "Arquivo"]

    def __init__(self, palette: dict, parent=None):
        super().__init__(parent)
        self._palette = palette
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # Filter bar
        filter_bar = QWidget()
        filter_layout = QHBoxLayout(filter_bar)
        filter_layout.setContentsMargins(0, 0, 0, 0)
        filter_layout.setSpacing(6)

        lbl = QLabel("Filtro:")
        self._filter_combo = QComboBox()
        self._filter_combo.addItems(["Todos", "Apenas OK", "Apenas REJEITADO"])
        self._filter_combo.currentIndexChanged.connect(self._request_refresh)

        lbl_period = QLabel("Período:")
        self._period_combo = QComboBox()
        self._period_combo.addItems(["Turno Atual", "Hoje", "7 dias", "30 dias"])
        self._period_combo.setCurrentIndex(0)  # padrão: turno atual
        self._period_combo.currentIndexChanged.connect(self._request_refresh)

        filter_layout.addWidget(lbl)
        filter_layout.addWidget(self._filter_combo)
        filter_layout.addSpacing(8)
        filter_layout.addWidget(lbl_period)
        filter_layout.addWidget(self._period_combo)
        filter_layout.addStretch()

        self._table = QTableWidget()
        self._table.setColumnCount(len(self.COLUMNS))
        self._table.setHorizontalHeaderLabels(self.COLUMNS)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setColumnWidth(0, 140)
        self._table.setColumnWidth(1, 90)
        self._table.setColumnWidth(2, 160)
        self._table.setColumnWidth(3, 80)

        layout.addWidget(filter_bar)
        layout.addWidget(self._table)
        self._on_refresh_callback = None
        self._apply_style()

    def set_refresh_callback(self, callback):
        self._on_refresh_callback = callback

    def _request_refresh(self):
        if self._on_refresh_callback:
            self._on_refresh_callback()

    def get_filter(self) -> Optional[str]:
        idx = self._filter_combo.currentIndex()
        if idx == 1:
            return "OK"
        elif idx == 2:
            return "REJEITADO"
        return None

    def is_shift_mode(self) -> bool:
        """True when 'Turno Atual' is selected as the period filter."""
        return self._period_combo.currentIndex() == 0

    def get_days(self) -> int:
        idx = self._period_combo.currentIndex()
        # index 0 = Turno Atual (handled separately); indices 1-3 → days
        return [1, 1, 7, 30][idx]

    def load_rows(self, rows: List[dict]):
        p = self._palette
        current_count = self._table.rowCount()
        new_count = len(rows)

        # Ajustar número de linhas sem zerar toda a tabela (evita flickering)
        if new_count != current_count:
            self._table.setRowCount(new_count)

        for r, row in enumerate(rows):
            result = row.get("result", "")
            color = QColor(p["ok"]) if result == "OK" else QColor(p["rej"])

            values = [
                row.get("timestamp", ""),
                result,
                row.get("defect_type") or "—",
                f"{row.get('confidence', 0):.3f}",
                row.get("filename") or "—",
            ]
            for c, text in enumerate(values):
                existing = self._table.item(r, c)
                if existing and existing.text() == text:
                    continue  # célula não mudou — não recriar
                item = QTableWidgetItem(text)
                if c == 1:
                    item.setForeground(color)
                    item.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
                self._table.setItem(r, c, item)

    def apply_palette(self, palette: dict):
        self._palette = palette
        self._apply_style()

    def _apply_style(self):
        p = self._palette
        self._table.setStyleSheet(f"""
            QTableWidget {{
                background-color: {p['card']};
                color: {p['text']};
                gridline-color: {p['border']};
                border: 1px solid {p['border']};
            }}
            QHeaderView::section {{
                background-color: {p['header_bg']};
                color: {p['text']};
                border: 1px solid {p['border']};
                padding: 4px;
                font-weight: bold;
            }}
            QTableWidget::item:alternate {{
                background-color: {p['row_alt']};
            }}
            QComboBox {{
                background: {p['card']};
                color: {p['text']};
                border: 1px solid {p['border']};
                padding: 2px 6px;
                border-radius: 4px;
            }}
        """)


# ---------------------------------------------------------------------------
# Module 4 – Defect Bar Chart (horizontal)
# ---------------------------------------------------------------------------

class DefectChart(QWidget):
    """Horizontal bar chart showing defect type frequency."""

    def __init__(self, palette: dict, parent=None):
        super().__init__(parent)
        self._palette = palette
        self._data: List[dict] = []  # [{defect, count}, ...]
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_data(self, data: List[dict]):
        self._data = data
        self.update()

    def apply_palette(self, palette: dict):
        self._palette = palette
        self.update()

    def paintEvent(self, event):  # noqa: N802
        if not self._data:
            # Show empty state
            painter = QPainter(self)
            p = self._palette
            painter.fillRect(0, 0, self.width(), self.height(), QColor(p["bg"]))
            painter.setPen(QColor(p["subtext"]))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Sem rejeições no período")
            painter.end()
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = self._palette

        w = self.width()
        h = self.height()
        painter.fillRect(0, 0, w, h, QColor(p["bg"]))

        pad_left = 110
        pad_right = 48
        pad_top = 8
        pad_bottom = 8

        chart_w = w - pad_left - pad_right
        n = len(self._data)
        if n == 0 or chart_w <= 0:
            painter.end()
            return

        row_h = max(18, (h - pad_top - pad_bottom) // n)
        max_count = max(d["count"] for d in self._data) or 1

        colors = [
            QColor("#F85149"), QColor("#E3B341"), QColor("#A371F7"),
            QColor("#1F6FEB"), QColor("#3FB950"), QColor("#58A6FF"),
        ]

        font = QFont()
        font.setPointSize(8)
        painter.setFont(font)

        for i, item in enumerate(self._data):
            y = pad_top + i * row_h
            bar_h = max(4, row_h - 4)

            # Background track
            track_rect = QRectF(pad_left, y + 2, chart_w, bar_h - 4)
            painter.fillRect(track_rect, QColor(p["border"]))

            # Value bar
            bar_w = int(chart_w * item["count"] / max_count)
            bar_rect = QRectF(pad_left, y + 2, bar_w, bar_h - 4)
            color = colors[i % len(colors)]
            painter.fillRect(bar_rect, color)

            # Defect label (left)
            painter.setPen(QColor(p["text"]))
            painter.drawText(0, y, pad_left - 6, row_h,
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             str(item["defect"] or "desconh."))

            # Count label (right)
            painter.drawText(pad_left + bar_w + 4, y, pad_right - 4, row_h,
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             str(item["count"]))

        painter.end()


# ---------------------------------------------------------------------------
# Module 5 – Alert Panel
# ---------------------------------------------------------------------------

class AlertPanel(QWidget):
    """Scrollable list of the last N rejected parts."""

    def __init__(self, palette: dict, parent=None):
        super().__init__(parent)
        self._palette = palette
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(4, 4, 4, 4)
        self._content_layout.setSpacing(4)
        self._content_layout.addStretch()
        self._scroll.setWidget(self._content)
        layout.addWidget(self._scroll)
        self._apply_style()

    def load_rejections(self, rows: List[dict]):
        p = self._palette

        # Clear existing items (except the stretch)
        while self._content_layout.count() > 1:
            item = self._content_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        if not rows:
            lbl = QLabel("✅ Sem rejeições recentes")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(f"color: {p['ok']}; padding: 8px;")
            self._content_layout.insertWidget(0, lbl)
            return

        for row in rows:
            card = QFrame()
            card.setFrameShape(QFrame.Shape.Box)
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(8, 4, 8, 4)
            card_layout.setSpacing(8)

            lbl_time = QLabel(str(row.get("timestamp", ""))[:16])
            lbl_defect = QLabel(str(row.get("defect_type") or "—"))
            lbl_conf = QLabel(f"{row.get('confidence', 0):.3f}")

            lbl_defect.setStyleSheet(f"color: {p['rej']}; font-weight: bold;")
            for lbl in (lbl_time, lbl_conf):
                lbl.setStyleSheet(f"color: {p['subtext']};")

            card_layout.addWidget(lbl_time)
            card_layout.addWidget(lbl_defect, 1)
            card_layout.addWidget(lbl_conf)

            card.setStyleSheet(f"""
                QFrame {{
                    background: {p['alert_bg']};
                    border: 1px solid {p['alert_border']};
                    border-radius: 4px;
                }}
            """)
            self._content_layout.insertWidget(self._content_layout.count() - 1, card)

    def apply_palette(self, palette: dict):
        self._palette = palette
        self._apply_style()

    def _apply_style(self):
        p = self._palette
        self._scroll.setStyleSheet(f"""
            QScrollArea {{
                border: none;
                background: {p['bg']};
            }}
            QWidget {{
                background: {p['bg']};
            }}
        """)


# ---------------------------------------------------------------------------
# Shift helper
# ---------------------------------------------------------------------------

def _load_current_shift_rows(db: "InspectionDB", result_filter: Optional[str]) -> List[dict]:
    """Return rows for the currently active shift, or last 24 h if no shift is active."""
    shift = _current_shift()
    if shift is None:
        # Outside defined shifts → fall back to last 24 h
        return db.get_recent(limit=500, result_filter=result_filter, days=1)

    now = datetime.now()
    current_time = now.strftime("%H:%M")

    # Determine the calendar date on which this shift STARTED
    if shift["overnight"] and current_time <= shift["end"]:
        # We're in the after-midnight portion → shift started yesterday
        date_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    else:
        date_str = now.strftime("%Y-%m-%d")

    rows = db.get_shift_data(date_str, shift["start"], shift["end"])

    # Apply result filter in Python (small dataset per shift)
    if result_filter:
        rows = [r for r in rows if r.get("result") == result_filter]

    return rows


# ---------------------------------------------------------------------------
# Main Dashboard Widget
# ---------------------------------------------------------------------------

class DashboardWidget(QWidget):
    """Complete dashboard tab with all 5 modules."""

    REFRESH_INTERVAL_MS = 5000  # 5 s

    # Signals for thread-safe export callbacks (QTimer.singleShot from
    # background threads without event loops never fires in PyQt6)
    _sig_export_done = pyqtSignal(object)        # Path or None
    _sig_export_past_done = pyqtSignal(object, str, str)  # Path, date_str, label
    _sig_export_error = pyqtSignal(str)

    def __init__(self, db: InspectionDB, dark_mode: bool = True, parent=None):
        super().__init__(parent)
        self._db = db
        self._dark_mode = dark_mode
        self._palette = PALETTE_DARK if dark_mode else PALETTE_LIGHT
        self._sig_export_done.connect(self._on_export_done)
        self._sig_export_past_done.connect(self._on_export_past_done)
        self._sig_export_error.connect(self._on_export_error)
        self._build()
        self._setup_timer()
        self._setup_exporter()

    # ------------------------------------------------------------------
    # Build
    # ------------------------------------------------------------------

    def _build(self):
        p = self._palette
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # ── Header bar ─────────────────────────────────────────────────
        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)

        self._lbl_title = QLabel("📊 Dashboard de Produção")
        f = self._lbl_title.font()
        f.setPointSize(11)
        f.setBold(True)
        self._lbl_title.setFont(f)

        self._lbl_db_info = QLabel("")
        self._lbl_db_info.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self._btn_refresh = QPushButton("↻ Atualizar")
        self._btn_refresh.setMaximumWidth(110)
        self._btn_refresh.clicked.connect(self.refresh)

        self._btn_export = QPushButton("⬇ Exportar Turno")
        self._btn_export.setMaximumWidth(140)
        self._btn_export.setToolTip("Exportar o turno atual para Excel na pasta Dashboard da Área de Trabalho")
        self._btn_export.clicked.connect(self._on_export_now)

        self._btn_export_past = QPushButton("📅 Exportar Data/Turno")
        self._btn_export_past.setMaximumWidth(160)
        self._btn_export_past.setToolTip("Exportar um turno específico de uma data passada para Excel")
        self._btn_export_past.clicked.connect(self._on_export_past)

        self._btn_cleanup = QPushButton("🗑 Limpar antigos")
        self._btn_cleanup.setMaximumWidth(130)
        self._btn_cleanup.clicked.connect(self._on_cleanup)

        header_layout.addWidget(self._lbl_title)
        header_layout.addStretch()
        header_layout.addWidget(self._lbl_db_info)
        header_layout.addSpacing(12)
        header_layout.addWidget(self._btn_export)
        header_layout.addWidget(self._btn_export_past)
        header_layout.addWidget(self._btn_refresh)
        header_layout.addWidget(self._btn_cleanup)

        root.addWidget(header)

        # ── Module 1: Summary cards ────────────────────────────────────
        grp_summary = QGroupBox("Resumo")
        g_layout = QVBoxLayout(grp_summary)
        g_layout.setContentsMargins(6, 6, 6, 6)
        self._summary = SummaryModule(p)
        g_layout.addWidget(self._summary)
        root.addWidget(grp_summary)

        # ── Middle row: Trend + Defect charts ─────────────────────────
        mid_splitter = QSplitter(Qt.Orientation.Horizontal)

        grp_trend = QGroupBox("Tendência — últimos 14 dias")
        gt_layout = QVBoxLayout(grp_trend)
        gt_layout.setContentsMargins(6, 6, 6, 6)
        self._trend = TrendChart(p)
        gt_layout.addWidget(self._trend)

        grp_defect = QGroupBox("Defeitos (30 dias)")
        gd_layout = QVBoxLayout(grp_defect)
        gd_layout.setContentsMargins(6, 6, 6, 6)
        self._defect_chart = DefectChart(p)
        gd_layout.addWidget(self._defect_chart)

        mid_splitter.addWidget(grp_trend)
        mid_splitter.addWidget(grp_defect)
        mid_splitter.setStretchFactor(0, 3)
        mid_splitter.setStretchFactor(1, 2)

        root.addWidget(mid_splitter, 2)

        # ── Bottom row: History table + Alert panel ────────────────────
        bot_splitter = QSplitter(Qt.Orientation.Horizontal)

        grp_hist = QGroupBox("Histórico de Inspeções")
        gh_layout = QVBoxLayout(grp_hist)
        gh_layout.setContentsMargins(6, 6, 6, 6)
        self._history = HistoryModule(p)
        self._history.set_refresh_callback(self.refresh)
        gh_layout.addWidget(self._history)

        grp_alert = QGroupBox("⚠ Últimas Rejeições")
        ga_layout = QVBoxLayout(grp_alert)
        ga_layout.setContentsMargins(6, 6, 6, 6)
        self._alerts = AlertPanel(p)
        ga_layout.addWidget(self._alerts)

        bot_splitter.addWidget(grp_hist)
        bot_splitter.addWidget(grp_alert)
        bot_splitter.setStretchFactor(0, 3)
        bot_splitter.setStretchFactor(1, 2)

        root.addWidget(bot_splitter, 3)

        self._apply_style()

    def _setup_timer(self):
        self._timer = QTimer(self)
        self._timer.setInterval(self.REFRESH_INTERVAL_MS)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    def _setup_exporter(self):
        """Inicializa o ShiftExporter (auto-export ao fim de cada turno)."""
        try:
            from daily_exporter import ShiftExporter
            self._exporter = ShiftExporter(self._db)
            self._exporter.set_callback(self._on_export_done)
        except Exception as exc:
            self._exporter = None
            import logging
            logging.getLogger(__name__).warning("[Export] Falha ao inicializar: %s", exc)

    def _get_exporter_status(self) -> str:
        """Retorna string de status do scheduler para exibição no dashboard."""
        if not self._exporter:
            return "Scheduler: ❌ não inicializado"

        # Garantir que a thread esteja viva (auto-restart se necessário)
        self._exporter.ensure_alive()

        if not self._exporter.alive:
            return "Scheduler: ❌ parado"

        nxt = self._exporter.next_trigger
        nxt_dt = self._exporter.next_trigger_dt
        if nxt and nxt_dt:
            mins = max(0, (nxt_dt - datetime.now()).total_seconds() / 60)
            return f"Scheduler: ✅ ativo  |  Próx. export: {nxt} ({mins:.0f} min)"
        return "Scheduler: ✅ ativo"

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def refresh(self):
        """Pull fresh data from DB and update all modules."""
        try:
            # Calcular timestamp de início do turno atual
            shift = _current_shift()
            now = datetime.now()
            shift_start_ts = None
            shift_label = "FORA DE TURNO"
            if shift:
                shift_label = shift["name"].upper()
                s_time = shift["start"]
                if shift["overnight"] and now.strftime("%H:%M") <= shift["end"]:
                    # Estamos na parte após meia-noite (ex: Turno 2 entre 00:00–00:50)
                    yesterday = now - timedelta(days=1)
                    shift_start_ts = f"{yesterday.strftime('%Y-%m-%d')} {s_time}:00"
                else:
                    shift_start_ts = f"{now.strftime('%Y-%m-%d')} {s_time}:00"

            # Buscar contagem do turno atual separadamente
            shift_ok = shift_rej = 0
            if shift_start_ts:
                rows = self._db.get_shift_data(
                    now.strftime('%Y-%m-%d') if not (shift and shift["overnight"] and now.strftime("%H:%M") <= shift["end"])
                    else (now - timedelta(days=1)).strftime('%Y-%m-%d'),
                    shift["start"], shift["end"]
                ) if shift else []
                for r in rows:
                    if r.get("result") == "OK":
                        shift_ok += 1
                    else:
                        shift_rej += 1

            summary = self._db.get_summary(shift_start_ts)
            summary["shift_ok"] = shift_ok
            summary["shift_rej"] = shift_rej
            summary["shift_label"] = shift_label
            self._summary.refresh(summary)

            trend = self._db.get_trend(days=14)
            self._trend.set_data(trend)

            defects = self._db.get_defect_breakdown(days=30)
            self._defect_chart.set_data(defects)

            result_filter = self._history.get_filter()
            if self._history.is_shift_mode():
                rows = _load_current_shift_rows(self._db, result_filter)
            else:
                days = self._history.get_days()
                rows = self._db.get_recent(limit=200, result_filter=result_filter, days=days)
            self._history.load_rows(rows)

            rejections = self._db.get_last_rejections(limit=15)
            self._alerts.load_rejections(rejections)

            # DB info
            total = self._db.get_total_count()
            size_kb = self._db.get_db_size_kb()
            size_str = f"{size_kb/1024:.1f} MB" if size_kb > 1024 else f"{size_kb:.0f} KB"
            retention = self._db.get_retention_days()
            pending = self._db.get_pending_count()
            pending_str = f"  |  Buffer: {pending}" if pending > 0 else ""
            shift_info = ""
            if self._history.is_shift_mode():
                shift = _current_shift()
                if shift:
                    shift_info = f"  |  ▶ {shift['name']} ({shift['start']}–{shift['end']})"
                else:
                    shift_info = "  |  ▶ Fora de turno"
            sched_info = self._get_exporter_status()
            self._lbl_db_info.setText(
                f"Total: {total:,} registros  |  DB: {size_str}  |  "
                f"Retenção: {retention}d  |  "
                f"Atualizado: {datetime.now().strftime('%H:%M:%S')}"
                f"{shift_info}{pending_str}\n"
                f"{sched_info}"
            )
        except Exception as e:
            self._lbl_db_info.setText(f"Erro ao carregar: {e}")

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------

    def set_dark_mode(self, dark: bool):
        self._dark_mode = dark
        self._palette = PALETTE_DARK if dark else PALETTE_LIGHT
        p = self._palette

        self._summary.apply_palette(p)
        self._trend.apply_palette(p)
        self._defect_chart.apply_palette(p)
        self._history.apply_palette(p)
        self._alerts.apply_palette(p)
        self._apply_style()
        self.update()

    def _apply_style(self):
        p = self._palette
        self.setStyleSheet(f"""
            QWidget {{
                background-color: {p['bg']};
                color: {p['text']};
            }}
            QGroupBox {{
                border: 1px solid {p['border']};
                border-radius: 6px;
                margin-top: 8px;
                font-weight: bold;
                color: {p['text']};
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 8px;
                padding: 0 4px;
            }}
            QPushButton {{
                background: {p['card']};
                color: {p['text']};
                border: 1px solid {p['border']};
                border-radius: 4px;
                padding: 4px 8px;
            }}
            QPushButton:hover {{
                background: {p['highlight']};
                color: white;
            }}
            QSplitter::handle {{
                background: {p['border']};
            }}
        """)

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _on_export_now(self):
        """Botão manual: exporta o turno atual em thread separada."""
        if not self._exporter:
            self._lbl_db_info.setText("Export não disponível (daily_exporter não carregado)")
            return
        self._btn_export.setEnabled(False)
        self._btn_export.setText("⏳ Exportando...")
        threading.Thread(
            target=self._run_export_now,
            daemon=True,
            name="ManualExport",
        ).start()

    def _run_export_now(self):
        try:
            out = self._exporter.export_now()
            self._sig_export_done.emit(out)
        except Exception as exc:
            self._sig_export_error.emit(str(exc))

    def _on_export_past(self):
        """Diálogo para exportar um turno específico de uma data passada."""
        if not self._exporter:
            self._lbl_db_info.setText("Export não disponível (daily_exporter não carregado)")
            return

        from PyQt6.QtCore import QDate

        dlg = QDialog(self)
        dlg.setWindowTitle("Exportar Turno Específico")
        dlg.setMinimumWidth(320)
        form = QFormLayout(dlg)

        date_edit = QDateEdit()
        date_edit.setCalendarPopup(True)
        date_edit.setDate(QDate.currentDate().addDays(-1))
        date_edit.setMaximumDate(QDate.currentDate())
        date_edit.setDisplayFormat("dd/MM/yyyy")

        shift_combo = QComboBox()
        if _SHIFTS_AVAILABLE:
            for s in SHIFTS:
                shift_combo.addItem(
                    f"{s['name']}  ({s['start']} – {s['end']})",
                    s["label"],
                )

        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.accepted.connect(dlg.accept)
        btn_box.rejected.connect(dlg.reject)

        form.addRow("Data:", date_edit)
        form.addRow("Turno:", shift_combo)
        form.addRow(btn_box)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        sel_date = date_edit.date().toString("yyyy-MM-dd")
        sel_label = shift_combo.currentData()

        self._btn_export_past.setEnabled(False)
        self._btn_export_past.setText("⏳ Exportando...")

        threading.Thread(
            target=self._run_export_past,
            args=(sel_date, sel_label),
            daemon=True,
            name="PastExport",
        ).start()

    def _run_export_past(self, date_str: str, shift_label: str):
        try:
            out = self._exporter.export_specific(date_str, shift_label)
            self._sig_export_past_done.emit(out, date_str, shift_label)
        except Exception as exc:
            self._sig_export_error.emit(str(exc))

    def _on_export_past_done(self, path, date_str: str, shift_label: str):
        """Resultado do export retroativo."""
        self._btn_export_past.setEnabled(True)
        self._btn_export_past.setText("📅 Exportar Data/Turno")
        if path and path.exists():
            self._lbl_db_info.setText(
                f"✅ Excel retroativo salvo: {path.name}  |  {path.parent}"
            )
        else:
            self._lbl_db_info.setText(
                f"⚠ Sem dados para {shift_label} em {date_str}"
            )

    def _on_export_done(self, path):
        """Chamado (pode ser de outra thread via QTimer) após export OK."""
        self._btn_export.setEnabled(True)
        self._btn_export.setText("⬇ Exportar Turno")
        if path:
            self._lbl_db_info.setText(f"✅ Excel salvo: {path.name}  |  {path.parent}")
        else:
            self._lbl_db_info.setText("⚠ Nenhum turno ativo no momento")

    def _on_export_error(self, msg: str):
        self._btn_export.setEnabled(True)
        self._btn_export.setText("⬇ Exportar Turno")
        self._btn_export_past.setEnabled(True)
        self._btn_export_past.setText("📅 Exportar Data/Turno")
        self._lbl_db_info.setText(f"❌ Erro no export: {msg}")

    # ------------------------------------------------------------------
    # Cleanup button
    # ------------------------------------------------------------------

    def _on_cleanup(self):
        deleted = self._db.cleanup_old()
        if deleted > 0:
            self._db.vacuum()
            msg = f"Limpeza: {deleted:,} registros removidos (>{self._db.get_retention_days()} dias)"
        else:
            msg = f"Limpeza: nenhum registro com mais de {self._db.get_retention_days()} dias"
        self._lbl_db_info.setText(msg)
        self.refresh()
