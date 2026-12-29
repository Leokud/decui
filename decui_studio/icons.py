"""Crisp theme-aware programmatic vector icons for DECUI Studio."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _make_canvas(size: int = 16) -> tuple[QPixmap, QPainter]:
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, painter


def _stroke(painter: QPainter, color: QColor, width: float = 1.5) -> None:
    pen = QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)


def studio_icon(name: str, *, theme: str = "dark", tone: str = "normal", size: int = 16) -> QIcon:
    """Render a crisp 2x vector icon for Studio toolbars, tabs, and buttons."""
    if theme == "dark":
        palette = {
            "normal": QColor("#ced0d6"),
            "muted": QColor("#9da0a8"),
            "primary": QColor("#ffffff"),
            "accent": QColor("#6ea8fe"),
            "success": QColor("#6ee7b7"),
            "warning": QColor("#fbbf24"),
            "danger": QColor("#f87171"),
            "entity": QColor("#6ea8fe"),
            "project": QColor("#c084fc"),
        }
    else:
        palette = {
            "normal": QColor("#243c5d"),
            "muted": QColor("#566577"),
            "primary": QColor("#ffffff"),
            "accent": QColor("#225da6"),
            "success": QColor("#15803d"),
            "warning": QColor("#b45309"),
            "danger": QColor("#b91c1c"),
            "entity": QColor("#225da6"),
            "project": QColor("#6d28d9"),
        }
    color = palette.get(tone, palette["normal"])
    pm, p = _make_canvas(size)
    _stroke(p, color, 1.5)

    if name == "new":
        p.drawRoundedRect(QRectF(3, 2, 10, 12), 1.5, 1.5)
        p.drawLine(QPointF(8, 5.5), QPointF(8, 10.5))
        p.drawLine(QPointF(5.5, 8), QPointF(10.5, 8))
    elif name == "templates":
        p.drawRoundedRect(QRectF(2.5, 2.5, 4.5, 4.5), 1, 1)
        p.drawRoundedRect(QRectF(9, 2.5, 4.5, 4.5), 1, 1)
        p.drawRoundedRect(QRectF(2.5, 9, 4.5, 4.5), 1, 1)
        p.drawRoundedRect(QRectF(9, 9, 4.5, 4.5), 1, 1)
    elif name == "open":
        path = QPainterPath()
        path.moveTo(2, 4.5)
        path.lineTo(6.5, 4.5)
        path.lineTo(8, 6)
        path.lineTo(14, 6)
        path.lineTo(14, 12.5)
        path.lineTo(2, 12.5)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "save":
        p.drawRoundedRect(QRectF(2.5, 2.5, 11, 11), 1.5, 1.5)
        p.drawRect(QRectF(5, 2.5, 5.5, 3.8))
        p.drawRect(QRectF(4.8, 9, 6.4, 4.5))
    elif name == "undo":
        p.drawArc(QRectF(4, 5, 8.5, 7), 0 * 16, 180 * 16)
        p.drawLine(QPointF(4, 8.5), QPointF(4, 5.5))
        p.drawLine(QPointF(4, 8.5), QPointF(7, 8.5))
    elif name == "redo":
        p.drawArc(QRectF(3.5, 5, 8.5, 7), 0 * 16, 180 * 16)
        p.drawLine(QPointF(12, 8.5), QPointF(12, 5.5))
        p.drawLine(QPointF(12, 8.5), QPointF(9, 8.5))
    elif name == "search":
        p.drawEllipse(QPointF(7, 7), 4.2, 4.2)
        p.drawLine(QPointF(10.2, 10.2), QPointF(13.5, 13.5))
    elif name == "check":
        _stroke(p, palette["success"] if tone == "normal" else color, 1.7)
        p.drawEllipse(QPointF(8, 8), 5.8, 5.8)
        p.drawLine(QPointF(5.2, 8.1), QPointF(7.2, 10.2))
        p.drawLine(QPointF(7.2, 10.2), QPointF(11.1, 5.8))
    elif name == "run":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        tri = QPainterPath()
        tri.moveTo(4.5, 3)
        tri.lineTo(13, 8)
        tri.lineTo(4.5, 13)
        tri.closeSubpath()
        p.drawPath(tri)
    elif name == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(palette["danger"] if tone == "normal" else color)
        p.drawRoundedRect(QRectF(4, 4, 8, 8), 1.5, 1.5)
    elif name == "actions":
        for y in (4.5, 8, 11.5):
            p.drawLine(QPointF(3, y), QPointF(13, y))
    elif name == "sun":
        _stroke(p, palette["warning"] if tone == "normal" else color, 1.5)
        p.drawEllipse(QPointF(8, 8), 2.8, 2.8)
        for dx, dy in ((0, -5), (0, 5), (-5, 0), (5, 0), (-3.6, -3.6), (3.6, 3.6), (-3.6, 3.6), (3.6, -3.6)):
            p.drawLine(QPointF(8 + dx * 0.78, 8 + dy * 0.78), QPointF(8 + dx, 8 + dy))
    elif name == "moon":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        outer = QPainterPath()
        outer.addEllipse(QPointF(8, 8), 5.3, 5.3)
        inner = QPainterPath()
        inner.addEllipse(QPointF(10.2, 6.2), 4.2, 4.2)
        p.drawPath(outer.subtracted(inner))
    elif name == "book":
        p.drawRoundedRect(QRectF(3, 2.5, 10, 11), 1.5, 1.5)
        p.drawLine(QPointF(6, 2.5), QPointF(6, 13.5))
        p.drawLine(QPointF(8.2, 6), QPointF(11, 6))
        p.drawLine(QPointF(8.2, 8.8), QPointF(11, 8.8))
    elif name == "entity":
        p.drawRoundedRect(QRectF(2.5, 2.5, 11, 11), 2, 2)
        p.drawLine(QPointF(2.5, 6), QPointF(13.5, 6))
        p.drawLine(QPointF(6.5, 6), QPointF(6.5, 13.5))
    elif name == "settings":
        p.drawLine(QPointF(3, 5), QPointF(13, 5))
        p.drawLine(QPointF(3, 11), QPointF(13, 11))
        p.setBrush(color)
        p.drawEllipse(QPointF(6, 5), 1.6, 1.6)
        p.drawEllipse(QPointF(10, 11), 1.6, 1.6)
    elif name == "form":
        p.drawRoundedRect(QRectF(2.5, 2.5, 11, 11), 2, 2)
        p.drawRect(QRectF(4.5, 4.8, 7, 2.2))
        p.drawRect(QRectF(4.5, 9, 3, 2.2))
        p.drawRect(QRectF(8.8, 9, 2.7, 2.2))
    elif name == "report":
        p.drawLine(QPointF(2.5, 13), QPointF(13.5, 13))
        p.setBrush(color)
        p.drawRect(QRectF(3.5, 8.5, 2, 4))
        p.drawRect(QRectF(7, 5, 2, 7.5))
        p.drawRect(QRectF(10.5, 3.2, 2, 9.3))
    elif name == "register":
        p.drawEllipse(QRectF(3, 2.5, 10, 3.4))
        p.drawArc(QRectF(3, 6.3, 10, 3.4), 180 * 16, 180 * 16)
        p.drawArc(QRectF(3, 10.1, 10, 3.4), 180 * 16, 180 * 16)
        p.drawLine(QPointF(3, 4.2), QPointF(3, 11.8))
        p.drawLine(QPointF(13, 4.2), QPointF(13, 11.8))
    elif name == "movement":
        p.drawLine(QPointF(3, 5.5), QPointF(13, 5.5))
        p.drawLine(QPointF(10.5, 3.2), QPointF(13, 5.5))
        p.drawLine(QPointF(10.5, 7.8), QPointF(13, 5.5))
        p.drawLine(QPointF(13, 10.5), QPointF(3, 10.5))
        p.drawLine(QPointF(5.5, 8.2), QPointF(3, 10.5))
        p.drawLine(QPointF(5.5, 12.8), QPointF(3, 10.5))
    elif name == "workflow":
        p.drawRoundedRect(QRectF(2.5, 3, 4.2, 3.6), 1, 1)
        p.drawRoundedRect(QRectF(9.3, 9.4, 4.2, 3.6), 1, 1)
        p.drawLine(QPointF(6.7, 4.8), QPointF(11.4, 4.8))
        p.drawLine(QPointF(11.4, 4.8), QPointF(11.4, 9.4))
    elif name == "seed":
        p.drawRoundedRect(QRectF(3, 3, 10, 10), 1.8, 1.8)
        p.drawLine(QPointF(5.5, 6.5), QPointF(10.5, 6.5))
        p.drawLine(QPointF(5.5, 9.5), QPointF(8.8, 9.5))
    elif name == "code":
        p.drawLine(QPointF(6, 4.5), QPointF(2.8, 8))
        p.drawLine(QPointF(2.8, 8), QPointF(6, 11.5))
        p.drawLine(QPointF(10, 4.5), QPointF(13.2, 8))
        p.drawLine(QPointF(13.2, 8), QPointF(10, 11.5))
        p.drawLine(QPointF(8.8, 3.5), QPointF(7.2, 12.5))
    elif name == "overview":
        p.drawRoundedRect(QRectF(2.5, 3, 4.2, 3.5), 1, 1)
        p.drawRoundedRect(QRectF(9.3, 3, 4.2, 3.5), 1, 1)
        p.drawRoundedRect(QRectF(5.9, 9.5, 4.2, 3.5), 1, 1)
        p.drawLine(QPointF(6.7, 4.8), QPointF(9.3, 4.8))
        p.drawLine(QPointF(4.6, 6.5), QPointF(7.4, 9.5))
        p.drawLine(QPointF(11.4, 6.5), QPointF(8.6, 9.5))
    elif name == "add":
        p.drawLine(QPointF(8, 3.5), QPointF(8, 12.5))
        p.drawLine(QPointF(3.5, 8), QPointF(12.5, 8))
    elif name == "edit":
        pen_path = QPainterPath()
        pen_path.moveTo(3.2, 12.8)
        pen_path.lineTo(4.2, 9.4)
        pen_path.lineTo(10.6, 3.0)
        pen_path.lineTo(13.0, 5.4)
        pen_path.lineTo(6.6, 11.8)
        pen_path.closeSubpath()
        p.drawPath(pen_path)
        p.drawLine(QPointF(9.1, 4.5), QPointF(11.5, 6.9))
    elif name == "duplicate":
        p.drawRoundedRect(QRectF(5.2, 5.2, 7.8, 7.8), 1.4, 1.4)
        p.drawLine(QPointF(3, 10.2), QPointF(3, 3.5))
        p.drawLine(QPointF(3, 3.5), QPointF(9.7, 3.5))
    elif name == "delete":
        p.drawLine(QPointF(3.5, 4.5), QPointF(12.5, 4.5))
        p.drawRoundedRect(QRectF(4.5, 4.5, 7, 8.5), 1.2, 1.2)
        p.drawLine(QPointF(6.5, 2.8), QPointF(9.5, 2.8))
    elif name == "up":
        p.drawLine(QPointF(8, 12.5), QPointF(8, 3.5))
        p.drawLine(QPointF(4.5, 7), QPointF(8, 3.5))
        p.drawLine(QPointF(11.5, 7), QPointF(8, 3.5))
    elif name == "down":
        p.drawLine(QPointF(8, 3.5), QPointF(8, 12.5))
        p.drawLine(QPointF(4.5, 9), QPointF(8, 12.5))
        p.drawLine(QPointF(11.5, 9), QPointF(8, 12.5))
    elif name == "preview":
        p.drawArc(QRectF(2.2, 4.2, 11.6, 7.6), 0, 180 * 16)
        p.drawArc(QRectF(2.2, 4.2, 11.6, 7.6), 180 * 16, 180 * 16)
        p.drawEllipse(QPointF(8, 8), 2.1, 2.1)
    elif name == "badge_doc" or name == "badge_cat":
        p.setPen(Qt.PenStyle.NoPen)
        bg = QColor("#1e7a6d") if name == "badge_doc" else QColor("#2563ae")
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), 4, 4)
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont("", 9, QFont.Weight.Bold))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "Д" if name == "badge_doc" else "С")

    p.end()
    return QIcon(pm)
