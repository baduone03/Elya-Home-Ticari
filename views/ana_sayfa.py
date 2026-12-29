"""Ana Sayfa: işletme logosu (ortalanmış, koyu kartta), teslim edilecek daireler, ödemesi
geciken müşteriler ve kritik stok.

Logo `static/logo.jpg` (enableStaticServing ile /app/static/) özgün dosyadır, yeniden
sıkıştırılmaz. Beyaz daire, logonun geldiği koyu gri zeminle aynı tonda bir kartta durur.
"""
import html

import streamlit as st

from services import ayarlar, stok, taksit, teslimat
from utils.para import tl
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
daireler = teslimat.acik_daireler(R)    # en yakın teslim önce; sonda eksiği kalan teslimler
geciken = any(t.gecikmis(g) or not t.bekliyor for t, _ in daireler)


def daire_satiri(t: teslimat.TeslimatSatiri, kalemler: list[teslimat.TeslimKalemi]) -> str:
    if t.bekliyor:
        gun = gosterim(t.planlanan_tarih) or "Tarih verilmedi"
        alt = t.kalan_gun(g) if t.planlanan_tarih else ""
    else:
        gun, alt = "Eksik var", f"Teslim: {gosterim(t.teslim_tarihi)}"
    # Neden hâlâ açık: ürün ürün teslim listesinden (Raporlar > Daireler)
    neden = "".join(f'<small class="alt{" eksik" if d == "EKSIK" else ""}">{html.escape(m)}</small>'
                    for d, m in teslimat.acik_nedenleri(kalemler))
    kirmizi = " eksi" if t.gecikmis(g) or not t.bekliyor else ""
    return (f'<div class="ey-satir"><span class="ad">{html.escape(t.adres)}'
            f'<small class="alt">{html.escape(t.cari_ad)}</small>{neden}</span>'
            f'<span class="gun{kirmizi}">{gun}'
            + (f'<small class="alt">{alt}</small>' if alt else "") + '</span></div>')


teslim = "".join(daire_satiri(t, k) for t, k in daireler) \
    or '<div class="ey-bos">✓ Teslim bekleyen daire yok</div>'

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
  .ey-satir small.eksik {{ color: #b91c1c; }}
  .st-key-geciken_kart {{ border-radius: 14px; background: #fff; padding: 0 0 10px; }}
  .ey-gbas {{ display: flex; justify-content: space-between; align-items: center;
              padding: 12px 16px; font-weight: 700; font-size: 1.05rem; background: #fdf8ee;
              border-bottom: 1px solid rgba(0,0,0,.08); border-radius: 14px 14px 0 0; }}
  .ey-gbas .rozet {{ background: #1f6b4a; color: #fff; border-radius: 999px; padding: 2px 10px;
                     font-size: .85rem; }}
  .ey-gbas .rozet.dikkat {{ background: #b91c1c; }}
  .ey-gtop {{ padding: 10px 16px 0; color: #666; }}
  .ey-gbos {{ padding: 14px 16px 4px; color: #1f6b4a; }}
  [class*="st-key-geciken_CAR"] {{ padding: 4px 16px; flex-wrap: nowrap; }}
  .ey-gec b {{ display: block; overflow-wrap: anywhere; }}
  .ey-gec .tutar {{ font-weight: 700; color: #b91c1c; }}
  .ey-gec small {{ display: block; color: #888; font-size: .85rem; }}
  .ey-bos {{ padding: 14px 16px; color: #1f6b4a; }}
</style>
<div class="ey-kart">
  <div class="bas"><span>Teslim edilecek daireler</span>
  <span class="rozet {"dikkat" if geciken else "sade" if daireler else ""}">{len(daireler)}</span></div>
  {teslim}
</div>
""")


# --- Ödemesi geciken müşteriler ----------------------------------------------------
def geciken_satiri(m: taksit.GecikenMusteri, sablon: str) -> None:
    with st.container(horizontal=True, vertical_alignment="center", key=f"geciken_{m.cari_id}"):
        st.html(f'<div class="ey-gec"><b>{html.escape(m.ad)}</b>'
                f'<span class="tutar">{tl(m.kalan)}</span>'
                f'<small>Son ödeme: {gosterim(m.vade)} · {m.gun} gün geçti</small></div>',
                width="stretch")
        try:
            wa = taksit.whatsapp_linki(m.telefon,
                                       taksit.hatirlatma_mesaji(m.taksit, sablon, m.kalan))
        except ValueError:      # Ayarlar'daki şablon bozuksa boş mesajla aç
            wa = taksit.whatsapp_linki(m.telefon, "")
        if wa:
            st.link_button("💬 Hatırlat", wa, width="content")
        else:
            st.caption("Telefon yok", width="content")


ILK = 10
gecikenler = taksit.geciken_musteriler(R, g)
with st.container(border=True, key="geciken_kart", gap="small"):
    toplam = tl(sum(m.kalan for m in gecikenler)) if gecikenler else ""
    st.html(f'<div class="ey-gbas"><span>Ödemesi geciken müşteriler</span>'
            f'<span class="rozet {"dikkat" if gecikenler else ""}">{len(gecikenler)}</span></div>'
            + (f'<div class="ey-gtop">Toplam geciken: <b>{toplam}</b></div>' if gecikenler
               else '<div class="ey-gbos">✓ Ödemesi geciken müşteri yok</div>'))
    if gecikenler:
        sablon = ayarlar.oku(R).whatsapp_sablonu
        for m in gecikenler[:ILK]:
            geciken_satiri(m, sablon)
        if len(gecikenler) > ILK:
            with st.expander(f"{len(gecikenler) - ILK} müşteri daha"):
                for m in gecikenler[ILK:]:
                    geciken_satiri(m, sablon)

st.html(f"""
<div class="ey-kart" style="margin-top:0">
  <div class="bas"><span>Kritik stok</span>
  <span class="rozet {"dikkat" if kritik else ""}">{len(kritik)}</span></div>
  {govde}
</div>
""")
