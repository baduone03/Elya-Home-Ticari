"""İşletme adı ve logosu: belgelerde ve ekranlarda tek kaynak.

"Elya" siyah, "Home" altın yazılır (logodaki gibi)."""
from __future__ import annotations

import base64
from functools import lru_cache
from html import escape
from pathlib import Path

FIRMA = "Elya Home"
FIRMA_RENKLI = (("Elya", (23, 23, 23)), (" Home", (176, 113, 20)))   # (parça, RGB)
# Logodaki ev simgesi, beyaz zeminde (logodan kesildi)
MADALYON = Path(__file__).resolve().parent.parent / "static" / "logo-madalyon.jpg"


@lru_cache(maxsize=1)
def _madalyon_uri() -> str:
    return "data:image/jpeg;base64," + base64.b64encode(MADALYON.read_bytes()).decode("ascii")


@lru_cache(maxsize=1)
def marka_svg() -> str:
    """Menünün en üstündeki marka (`st.logo`): ev simgesi + işletme adı, tek resim."""
    ad = "".join(f"<tspan fill='rgb{renk}'>{escape(p)}</tspan>" for p, renk in FIRMA_RENKLI)
    return ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 236 60'>"
            "<defs><clipPath id='d'><circle cx='30' cy='30' r='30'/></clipPath></defs>"
            f"<image href='{_madalyon_uri()}' width='60' height='60' clip-path='url(#d)'/>"
            "<text x='72' y='40' font-size='29' font-weight='700' xml:space='preserve' "
            f"font-family='Source Sans Pro,Source Sans,Segoe UI,Arial,sans-serif'>{ad}</text></svg>")


def marka_html(yazi: str = "1.2rem", logo: str = "2.6rem") -> str:
    """Logo simgesi + renkli işletme adı (HTML; resim gömülüdür, indirilen fişte de görünür)."""
    ad = "".join(f"<span style='color:rgb{renk}'>{escape(p)}</span>" for p, renk in FIRMA_RENKLI)
    return (f"<span style='display:inline-flex;align-items:center;gap:.5rem'>"
            f"<img src='{_madalyon_uri()}' alt='' style='width:{logo};height:{logo};"
            f"border-radius:50%;flex:none'>"
            f"<b style='font-size:{yazi};white-space:pre;line-height:1.2'>{ad}</b></span>")
