"""Ana Sayfa: işletme logosu (ortalanmış, koyu kartta), teslim edilecek daireler ve kritik stok.

Logo `static/logo.jpg` (enableStaticServing ile /app/static/) özgün dosyadır, yeniden
sıkıştırılmaz. Beyaz daire, logonun geldiği koyu gri zeminle aynı tonda bir kartta durur.
"""
import html

import streamlit as st

from services import stok, teslimat
from utils.tarih import bugun, gosterim
from views.ortak import bekleyen_bildirimi_goster, repo

bekleyen_bildirimi_goster()
R = repo()

st.html("""
<style>
  /* Logo beyaz dairedir; logonun geldiği koyu gri zeminde ortalı durur. */
  .ey-kapak { display: flex; justify-content: center; border-radius: 20px; padding: 26px 12px;
              background: #3b3c40; box-shadow: 0 10px 28px rgba(0,0,0,.18); }
  .ey-logo { width: min(290px, 74vw); aspect-ratio: 1; border-radius: 50%; overflow: hidden; }
  .ey-logo img { display: block; width: 100%; height: 100%; }
</style>
<div class="ey-kapak"><div class="ey-logo">
  <img src="app/static/logo.jpg" alt="Elya Home logosu">
</div></div>
""")


# --- Teslim edilecek daireler ----------------------------------------------------
g = bugun()
daireler = teslimat.bekleyenler(R)      # en yakın teslim önce, tarihsizler sonda
geciken = any(t.gecikmis(g) for t in daireler)
teslim = "".join(
    f'<div class="ey-satir"><span class="ad">{html.escape(t.adres)}'
    f'<small class="alt">{html.escape(t.cari_ad)}</small></span>'
    f'<span class="gun{" eksi" if t.gecikmis(g) else ""}">'
    f'{gosterim(t.planlanan_tarih) or "Tarih verilmedi"}'
    + (f'<small class="alt">{t.kalan_gun(g)}</small>' if t.planlanan_tarih else "")
    + '</span></div>' for t in daireler) or '<div class="ey-bos">✓ Teslim bekleyen daire yok</div>'

# --- Kritik stok -----------------------------------------------------------------
kritik = stok.kritik_varyantlar(R)
if not kritik:
    govde = '<div class="ey-bos">✓ Kritik seviyede ürün yok</div>'
else:
    govde = "".join(
        f'<div class="ey-satir"><span class="ad">'
        f'{html.escape(" – ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p))}</span>'
        f'<span class="adet{" eksi" if v.stok < 0 else ""}">{v.stok}'
        f'<small> / kritik {v.kritik_seviye}</small></span></div>'
        for v in kritik)
st.html(f"""
<style>
  .ey-kart {{ border: 1px solid rgba(0,0,0,.10); border-radius: 14px; overflow: hidden;
              margin-top: 18px; background: #fff; }}
  .ey-kart .bas {{ display: flex; justify-content: space-between; align-items: center;
                   padding: 12px 16px; font-weight: 700; font-size: 1.05rem;
                   border-bottom: 1px solid rgba(0,0,0,.08); background: #fdf8ee; }}
  .ey-kart .rozet {{ background: #1f6b4a; color: #fff;
                     border-radius: 999px; padding: 2px 10px; font-size: .85rem; }}
  .ey-kart .rozet.dikkat {{ background: #c2410c; }}
  .ey-kart .rozet.sade {{ background: #2b2b2e; }}
  .ey-satir {{ display: flex; justify-content: space-between; gap: 12px;
               padding: 11px 16px; border-bottom: 1px solid rgba(0,0,0,.06); }}
  .ey-satir:last-child {{ border-bottom: 0; }}
  .ey-satir .ad {{ overflow-wrap: anywhere; }}
  .ey-satir .adet {{ font-weight: 700; color: #c2410c; white-space: nowrap; }}
  .ey-satir .adet.eksi {{ color: #b91c1c; }}
  .ey-satir .gun {{ font-weight: 700; text-align: right; white-space: nowrap; }}
  .ey-satir .gun.eksi, .ey-satir .gun.eksi small {{ color: #b91c1c; }}
  .ey-satir small.alt {{ display: block; font-size: .85rem; }}
  .ey-satir small {{ font-weight: 400; color: #888; }}
  .ey-bos {{ padding: 14px 16px; color: #1f6b4a; }}
</style>
<div class="ey-kart">
  <div class="bas"><span>Teslim edilecek daireler</span>
  <span class="rozet {"dikkat" if geciken else "sade" if daireler else ""}">{len(daireler)}</span></div>
  {teslim}
</div>
<div class="ey-kart">
  <div class="bas"><span>Kritik stok</span>
  <span class="rozet {"dikkat" if kritik else ""}">{len(kritik)}</span></div>
  {govde}
</div>
""")
