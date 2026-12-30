"""Генерация QR-кодов в палитре «Музлото»."""

import io
import segno


def generate_qr_svg(url: str) -> str:
    """Генерирует SVG QR-код на кремовой подложке --qr-paper."""
    qr = segno.make(url, error="M")
    buf = io.BytesIO()
    qr.save(
        buf,
        kind="svg",
        scale=8,
        border=2,
        dark="#0B1713",
        light="#F8F3E8",
        xmldecl=False,
    )
    return buf.getvalue().decode("utf-8")
