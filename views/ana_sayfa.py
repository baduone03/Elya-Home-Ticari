"""Ana Sayfa: günün tarihi, hızlı düğmeler (Yeni satış / Tahsilat al) ve üç durum kartı:
teslim edilecek daireler, ödemesi geciken müşteriler, kritik stok.

Kartlar bilgisayarda yan yana, telefonda alt alta durur; her kart ilk ILK kaydı gösterir ve
altındaki düğmeyle ilgili listeyi süzülmüş olarak açar.
"""
import html

import streamlit as st

from services import ayarlar, stok, taksit, teslimat
from utils.para import tl
from utils.tarih import bugun, gosterim, gunlu
from views.ortak import bekleyen_bildirimi_goster, islem_ac, repo

ILK = 5     # kartta görünen kayıt; tamamı listede

bekleyen_bildirimi_goster()
R, g = repo(), bugun()


def git(sayfa: str, **durum) -> None:
    """Sayfayı istenen sekme / süzgeçle açar."""
    st.session_state.update(durum)
    st.switch_page(f"views/{sayfa}.py")


st.html("""
<style>
  [class*="st-key-ey_kart_"] { border-radius: 14px; background: #fff; padding: 0 0 12px;
                               overflow: hidden; }
  [class*="st-key-ey_kart_"] > :last-child { margin-top: auto; }   /* düğmeler aynı hizada */
  [class*="st-key-ey_git_"] { padding: 0 16px; }
  .ey-ust { display: flex; flex-wrap: wrap; align-items: baseline; gap: .2rem .8rem; }
  .ey-ust b { font-size: 1.5rem; }
  .ey-ust small { color: #6b6b6b; font-size: .95rem; }
  .ey-bas { display: flex; justify-content: space-between; align-items: center; gap: 8px;
            padding: 12px 16px; font-weight: 700; font-size: 1.05rem; background: #fdf8ee;
            border-bottom: 1px solid rgba(0,0,0,.08); }
  .ey-bas .rozet { background: #1f6b4a; color: #fff; border-radius: 999px; padding: 2px 10px;
                   font-size: .85rem; }
  .ey-bas .rozet.dikkat { background: #c2410c; }
  .ey-bas .rozet.sade { background: #2b2b2e; }
  .ey-satir { display: flex; justify-content: space-between; gap: 12px;
              padding: 10px 16px; border-bottom: 1px solid rgba(0,0,0,.06); }
  .ey-satir:last-child { border-bottom: 0; }
  .ey-satir .ad { overflow-wrap: anywhere; }
  .ey-satir .adet { font-weight: 700; color: #c2410c; white-space: nowrap; }
  .ey-satir .adet.eksi { color: #b91c1c; }
  .ey-satir .gun { font-weight: 700; text-align: right; white-space: nowrap; }
  .ey-satir .gun.eksi, .ey-satir .gun.eksi small { color: #b91c1c; }
  .ey-satir small { font-weight: 400; color: #757575; }
  .ey-satir small.alt { display: block; font-size: .85rem; }
  .ey-satir small.eksik { color: #b91c1c; }
  .ey-gtop { padding: 0 16px; color: #666; }
  .ey-bos { padding: 14px 16px; color: #1f6b4a; }
  .ey-bos.notr { color: #6b6b6b; }
  [class*="st-key-geciken_CAR"] { padding: 0 16px 6px; }
  [class*="st-key-gecdugme_"] { flex-wrap: nowrap; }
  [class*="st-key-gecdugme_"] button, [class*="st-key-gecdugme_"] a { padding: 0 8px; }
  .ey-gec b { display: block; overflow-wrap: anywhere; }
  .ey-gec .tutar { font-weight: 700; color: #b91c1c; }
  .ey-gec small { display: block; color: #757575; font-size: .85rem; }
  /* Kartlar dar ekranda (tablet, küçük pencere) sıkışmasın */
  @media (max-width: 1100px) {
    .st-key-ey_kartlar [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"])
      { flex-wrap: wrap; }
    .st-key-ey_kartlar [data-testid="stColumn"] { min-width: 100%; }
  }
</style>
""")

# --- Üst şerit ve hızlı düğmeler ------------------------------------------------------
st.html(f'<div class="ey-ust"><b>Bugün</b><small>{gunlu(g)}</small></div>')
with st.container(horizontal=True, key="hizli_dugmeler"):
    if st.button("🛒 Yeni satış", key="hizli_satis", type="primary", width="stretch"):
        islem_ac("🛒 Satış")
    if st.button("💵 Tahsilat al", key="hizli_tahsilat", width="stretch"):
        islem_ac("💵 Tahsilat")


def baslik(ad: str, sayi: int | None, sinif: str = "") -> str:
    rozet = "" if sayi is None else f'<span class="rozet {sinif}">{sayi}</span>'
    return f'<div class="ey-bas"><span>{ad}</span>{rozet}</div>'


def bos(metin: str, notr: bool = False) -> str:
    return f'<div class="ey-bos{" notr" if notr else ""}">{metin}</div>'


def kart(ad: str):
    return st.container(border=True, key=f"ey_kart_{ad}", gap="small", height="stretch")


def dugme(etiket: str, ad: str, sayi: int) -> bool:
    fazla = f" (+{sayi - ILK})" if sayi > ILK else ""
    with st.container(key=f"ey_git_{ad}"):
        return st.button(f"{etiket}{fazla} →", key=f"ac_{ad}", width="stretch")


# --- Teslim edilecek daireler ----------------------------------------------------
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


def daire_karti() -> None:
    daireler = teslimat.acik_daireler(R)    # en yakın teslim önce; sonda eksiği kalanlar
    dikkat = any(t.gecikmis(g) or not t.bekliyor for t, _ in daireler)
    with kart("daire"):
        st.html(baslik("Teslim edilecek daireler", len(daireler),
                       "dikkat" if dikkat else "sade" if daireler else "")
                + ("".join(daire_satiri(t, k) for t, k in daireler[:ILK])
                   or bos("✓ Teslim bekleyen daire yok")))
        if dugme("Daireleri aç", "daire", len(daireler)):
            # Teslim edilmiş ama eksiği kalan daire "bekleyen" süzgecinde görünmez
            hepsi = not daireler or any(not t.bekliyor for t, _ in daireler)
            git("raporlar", rapor_sekme="Daireler",
                daire_suzgec="hepsi" if hepsi else "bekleyen")


# --- Ödemesi geciken müşteriler ----------------------------------------------------
def geciken_satiri(m: taksit.GecikenMusteri, sablon: str) -> None:
    with st.container(key=f"geciken_{m.cari_id}", gap="small"):
        st.html(f'<div class="ey-gec"><b>{html.escape(m.ad)}</b>'
                f'<span class="tutar">{tl(m.kalan)}</span>'
                f'<small>Son ödeme: {gosterim(m.vade)} · {m.gun} gün geçti</small></div>')
        with st.container(horizontal=True, vertical_alignment="center", gap="small",
                          key=f"gecdugme_{m.cari_id}"):
            if st.button("💵 Tahsilat al", key=f"gec_tahsilat_{m.cari_id}", width="stretch"):
                islem_ac("💵 Tahsilat", m.cari_id)
            if wa := taksit.musteri_hatirlatma_linki(m, sablon):
                st.link_button("💬 Hatırlat", wa, width="stretch")
            else:
                st.caption("Telefon yok", width="content")


def geciken_karti() -> None:
    gecikenler = taksit.geciken_musteriler(R, g)
    with kart("geciken"):
        st.html(baslik("Ödemesi geciken müşteriler", len(gecikenler),
                       "dikkat" if gecikenler else "")
                + ("" if gecikenler else bos("✓ Ödemesi geciken müşteri yok")))
        if gecikenler:
            st.html(f'<div class="ey-gtop">Toplam geciken: '
                    f'<b>{tl(sum(m.kalan for m in gecikenler))}</b></div>')
            sablon = ayarlar.oku(R).whatsapp_sablonu
            for m in gecikenler[:ILK]:
                geciken_satiri(m, sablon)
        if dugme("Gecikenleri aç" if gecikenler else "Carileri aç", "geciken", len(gecikenler)):
            git("cariler", cari_sekme="📋 Liste", cari_ara="",
                **({"cari_geciken": True} if gecikenler else {}))


# --- Kritik stok -----------------------------------------------------------------
def kritik_karti() -> None:
    urun_var = any(not v.silindi and not v.hizmet for v in stok.varyant_listesi(R))
    kritik = stok.kritik_varyantlar(R)
    satirlar = "".join(
        f'<div class="ey-satir"><span class="ad">{html.escape(v.ad)}</span>'
        f'<span class="adet{" eksi" if v.stok < 0 else ""}">{v.stok}'
        f'<small> / kritik {v.kritik_seviye}</small></span></div>' for v in kritik[:ILK])
    with kart("stok"):
        if not urun_var:        # ilk kurulum: "kritik ürün yok" demek yanıltır
            st.html(baslik("Kritik stok", None) + bos("Henüz ürün eklenmedi", notr=True))
            if dugme("➕ Ürün ekle", "stok", 0):
                git("stok", stok_sekme="Yeni ürün")
            return
        st.html(baslik("Kritik stok", len(kritik), "dikkat" if kritik else "")
                + (satirlar or bos("✓ Kritik seviyede ürün yok")))
        if dugme("Kritik ürünleri aç" if kritik else "Stok listesini aç", "stok", len(kritik)):
            git("stok", stok_sekme="Liste", stok_ara="",
                **({"stok_kritik": True} if kritik else {}))


with st.container(key="ey_kartlar"):
    for sutun, ciz in zip(st.columns(3), (daire_karti, geciken_karti, kritik_karti)):
        with sutun:
            ciz()
