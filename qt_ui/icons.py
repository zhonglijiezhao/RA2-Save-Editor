# -*- coding: utf-8 -*-
"""SF Symbols 风格的线性矢量图标（QPainter 2x 超采样抗锯齿绘制）。"""
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QIcon, QPainter, QPen, QColor, QPixmap, QBrush, QPolygonF
from PySide6.QtCore import QPoint


def _canvas(size=36):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)
    return pm, p


def icon(name, color='#3A3A3C'):
    pm, p = _canvas(36)
    pen = QPen(QColor(color), 1.75, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == 'overview':
        for (x, y) in ((4, 4), (13, 4), (4, 13), (13, 13)):
            p.drawRoundedRect(QRectF(x, y, 7, 7), 1.8, 1.8)
    elif name == 'objects':
        # 立方体
        top = QPolygonF([QPointF(12, 3), QPointF(20, 7.2), QPointF(12, 11.4), QPointF(4, 7.2)])
        p.drawPolygon(top)
        p.drawLine(QPointF(4, 7.2), QPointF(4, 16.5))
        p.drawLine(QPointF(20, 7.2), QPointF(20, 16.5))
        p.drawLine(QPointF(12, 11.4), QPointF(12, 20.8))
        p.drawLine(QPointF(4, 16.5), QPointF(12, 20.8))
        p.drawLine(QPointF(20, 16.5), QPointF(12, 20.8))
    elif name == 'houses':
        p.drawLine(QPointF(3, 11), QPointF(12, 3.5))
        p.drawLine(QPointF(12, 3.5), QPointF(21, 11))
        p.drawPolyline(QPolygonF([QPointF(5.5, 9), QPointF(5.5, 20), QPointF(18.5, 20), QPointF(18.5, 9)]))
        p.drawRect(QRectF(10, 14, 4, 6))
    elif name == 'map':
        p.drawPolyline(QPolygonF([QPointF(3, 6), QPointF(9, 4), QPointF(15, 6), QPointF(21, 4),
                                 QPointF(21, 18), QPointF(15, 20), QPointF(9, 18), QPointF(3, 20), QPointF(3, 6)]))
        p.drawLine(QPointF(9, 4), QPointF(9, 18))
        p.drawLine(QPointF(15, 6), QPointF(15, 20))
    elif name == 'triggers':
        p.drawPolygon(QPolygonF([QPointF(13.5, 2.5), QPointF(5, 13.5), QPointF(11.5, 13.5),
                                QPointF(10, 21.5), QPointF(19, 10), QPointF(12.5, 10), QPointF(13.5, 2.5)]))
    elif name == 'events':
        for y in (6, 12, 18):
            p.setBrush(QBrush(QColor(color)))
            p.drawEllipse(QPointF(4.8, y), 1.3, 1.3)
            p.setBrush(Qt.NoBrush)
            p.drawLine(QPointF(9.5, y), QPointF(20, y))
    elif name == 'actions':
        for y, xk in ((6, 9), (12, 15), (18, 11)):
            p.drawLine(QPointF(3.5, y), QPointF(20.5, y))
            p.setBrush(QBrush(QColor('#FFFFFF')))
            p.drawEllipse(QPointF(xk, y), 2.6, 2.6)
            p.setBrush(Qt.NoBrush)
    elif name == 'attach':
        # 两段链环，中间桥接线连接
        p.drawArc(QRectF(3, 8.5, 9, 7), 30 * 16, 300 * 16)
        p.drawArc(QRectF(12, 8.5, 9, 7), 210 * 16, 300 * 16)
        p.drawLine(QPointF(9.5, 12), QPointF(14.5, 12))
    elif name == 'ai':
        p.drawRoundedRect(QRectF(6, 6, 12, 12), 2.5, 2.5)
        p.drawRoundedRect(QRectF(9.5, 9.5, 5, 5), 1.2, 1.2)
        for c in (9, 12, 15):
            p.drawLine(QPointF(c, 2.8), QPointF(c, 6))
            p.drawLine(QPointF(c, 18), QPointF(c, 21.2))
            p.drawLine(QPointF(2.8, c), QPointF(6, c))
            p.drawLine(QPointF(18, c), QPointF(21.2, c))
    elif name == 'gift':
        p.drawRoundedRect(QRectF(4, 9.5, 16, 11), 1.8, 1.8)
        p.drawRoundedRect(QRectF(3, 6.5, 18, 3.5), 1.2, 1.2)
        p.drawLine(QPointF(12, 6.5), QPointF(12, 20.5))
        p.drawArc(QRectF(6.8, 3, 5.2, 4), 0, 180 * 16)
        p.drawArc(QRectF(12, 3, 5.2, 4), 0, 180 * 16)
    elif name == 'weapon':
        p.drawEllipse(QPointF(12, 12), 7, 7)
        p.drawLine(QPointF(12, 2.5), QPointF(12, 7))
        p.drawLine(QPointF(12, 17), QPointF(12, 21.5))
        p.drawLine(QPointF(2.5, 12), QPointF(7, 12))
        p.drawLine(QPointF(17, 12), QPointF(21.5, 12))
    elif name == 'search':
        p.drawEllipse(QPointF(10.5, 10.5), 6.5, 6.5)
        p.drawLine(QPointF(15.2, 15.2), QPointF(20.5, 20.5))
    elif name == 'folder':
        p.drawPath_rounded_folder() if hasattr(p, 'drawPath_rounded_folder') else None
        pts = [QPointF(3, 6.5), QPointF(9, 6.5), QPointF(10.8, 8.5), QPointF(21, 8.5),
               QPointF(21, 19), QPointF(3, 19)]
        p.drawPolygon(QPolygonF(pts))
    elif name == 'save':
        p.drawLine(QPointF(12, 3.5), QPointF(12, 15))
        p.drawLine(QPointF(7.5, 10.8), QPointF(12, 15.3))
        p.drawLine(QPointF(16.5, 10.8), QPointF(12, 15.3))
        p.drawPolyline(QPolygonF([QPointF(4, 14.5), QPointF(4, 19.5), QPointF(20, 19.5), QPointF(20, 14.5)]))
    elif name == 'sidebar':
        p.drawRoundedRect(QRectF(3, 4.5, 18, 15), 2.5, 2.5)
        p.drawLine(QPointF(9.5, 4.5), QPointF(9.5, 19.5))
    elif name == 'money':
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.setFont(_small_font())
        p.drawText(QRectF(4, 4, 16, 16), Qt.AlignCenter, '¥')
    elif name == 'shield':
        p.drawPolyline(QPolygonF([QPointF(12, 3), QPointF(20, 6), QPointF(20, 12),
                                 QPointF(17.5, 17.5), QPointF(12, 21), QPointF(6.5, 17.5),
                                 QPointF(4, 12), QPointF(4, 6), QPointF(12, 3)]))
    else:
        p.drawEllipse(QPointF(12, 12), 8, 8)

    p.end()
    return QIcon(pm)


def _small_font():
    from PySide6.QtGui import QFont
    f = QFont('Segoe UI')
    f.setPixelSize(11)
    f.setBold(True)
    return f
