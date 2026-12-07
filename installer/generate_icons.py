"""
Generate ExamProctor.png (1024x1024) and multi-resolution ExamProctor.ico
for Nuitka + WiX v5 + macOS bundle packaging using PySide6 (zero extra deps).
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path
from typing import List


def _pack_ico(png_blobs: List[bytes], sizes: List[int]) -> bytes:
    """Build a valid Windows multi-size PNG-compressed .ico container."""
    count = len(png_blobs)
    header = struct.pack("<HHH", 0, 1, count)
    offset = 6 + 16 * count
    entries = []
    for size, blob in zip(sizes, png_blobs):
        dim = 0 if size >= 256 else size
        entries.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset))
        offset += len(blob)
    return header + b"".join(entries) + b"".join(png_blobs)


def generate_icons(out_dir: Path, source_logo: Path | None = None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    png_path = out_dir / "ExamProctor.png"
    logo64_path = out_dir / "ExamProctor_logo_64.png"
    ico_path = out_dir / "ExamProctor.ico"
    repo_assets = Path(__file__).resolve().parent / "assets"
    logo_candidate = source_logo or (
        out_dir / "logo.jpeg"
        if (out_dir / "logo.jpeg").is_file()
        else (repo_assets / "logo.jpeg" if (repo_assets / "logo.jpeg").is_file() else None)
    )

    from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

    _app = QGuiApplication.instance() or QGuiApplication([sys.argv[0], "-platform", "offscreen"])

    src_img = None
    if logo_candidate is not None and logo_candidate.is_file():
        loaded = QImage(str(logo_candidate))
        if not loaded.isNull():
            src_img = loaded

    def _render(size: int) -> bytes:
        img = QImage(size, size, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        s = float(size)
        if src_img is not None:
            # Render the official logo centered on a clean rounded-square white badge
            inset = max(1.0, s * 0.04)
            radius = max(3.0, s * 0.18)
            badge = QPainterPath()
            badge.addRoundedRect(QRectF(inset, inset, s - 2 * inset, s - 2 * inset), radius, radius)
            p.fillPath(badge, QColor("#ffffff"))
            border_pen = QPen(QColor("#cbd5e1"), max(1.0, s * 0.02))
            p.setPen(border_pen)
            p.drawPath(badge)

            pad = max(2, int(round(s * 0.12)))
            avail = max(4, size - 2 * pad)
            scaled = src_img.scaled(
                avail,
                avail,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (size - scaled.width()) // 2
            y = (size - scaled.height()) // 2
            p.drawImage(x, y, scaled)
        else:
            grad = QLinearGradient(0.0, 0.0, s, s)
            grad.setColorAt(0.0, QColor("#0f172a"))
            grad.setColorAt(1.0, QColor("#1d4ed8"))

            shield = QPainterPath()
            shield.moveTo(s * 0.50, s * 0.08)
            shield.lineTo(s * 0.86, s * 0.22)
            shield.lineTo(s * 0.82, s * 0.60)
            shield.quadTo(s * 0.72, s * 0.84, s * 0.50, s * 0.94)
            shield.quadTo(s * 0.28, s * 0.84, s * 0.18, s * 0.60)
            shield.lineTo(s * 0.14, s * 0.22)
            shield.closeSubpath()

            p.fillPath(shield, grad)
            border_pen = QPen(QColor("#38bdf8"), max(1.5, s * 0.04))
            p.setPen(border_pen)
            p.drawPath(shield)

            chk_pen = QPen(QColor("#34d399"), max(2.0, s * 0.085))
            chk_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            chk_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(chk_pen)
            chk = QPainterPath()
            chk.moveTo(QPointF(s * 0.34, s * 0.52))
            chk.lineTo(QPointF(s * 0.46, s * 0.64))
            chk.lineTo(QPointF(s * 0.68, s * 0.38))
            p.drawPath(chk)
        p.end()

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())

    png_path.write_bytes(_render(1024))
    logo64_path.write_bytes(_render(64))
    ico_sizes = [256, 128, 64, 48, 32, 16]
    ico_blobs = [_render(sz) for sz in ico_sizes]
    ico_path.write_bytes(_pack_ico(ico_blobs, ico_sizes))

    # Generate WiX v5 MSI UI bitmaps (24-bit RGB BMP required by Windows Installer Bitmap controls)
    banner_bmp = out_dir / "WixUIBanner.bmp"
    banner_img = QImage(493, 58, QImage.Format.Format_RGB888)
    banner_img.fill(QColor("#ffffff"))
    bp = QPainter(banner_img)
    bp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    bp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    if src_img is not None:
        scaled_b = src_img.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        bp.drawImage(493 - scaled_b.width() - 10, (58 - scaled_b.height()) // 2, scaled_b)
    bp.end()
    banner_img.save(str(banner_bmp), "BMP")

    dialog_bmp = out_dir / "WixUIDialog.bmp"
    dialog_img = QImage(493, 312, QImage.Format.Format_RGB888)
    dialog_img.fill(QColor("#ffffff"))
    dp = QPainter(dialog_img)
    dp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    dp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    side_grad = QLinearGradient(0.0, 0.0, 164.0, 312.0)
    side_grad.setColorAt(0.0, QColor("#0f172a"))
    side_grad.setColorAt(1.0, QColor("#1e3a8a"))
    dp.fillRect(0, 0, 164, 312, side_grad)
    if src_img is not None:
        badge_path = QPainterPath()
        badge_path.addRoundedRect(QRectF(26.0, 84.0, 112.0, 112.0), 18.0, 18.0)
        dp.fillPath(badge_path, QColor("#ffffff"))
        scaled_d = src_img.scaled(92, 92, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        dp.drawImage(26 + (112 - scaled_d.width()) // 2, 84 + (112 - scaled_d.height()) // 2, scaled_d)
    dp.end()
    dialog_img.save(str(dialog_bmp), "BMP")

    print(
        f"Generated {png_path}, {logo64_path}, {ico_path}, {banner_bmp} and {dialog_bmp} "
        f"(logo={'yes' if src_img is not None else 'fallback'})"
    )


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent / "assets"
    generate_icons(target)
