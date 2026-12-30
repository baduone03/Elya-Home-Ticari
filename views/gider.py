"""Sayfa değil: Kasa > Giderler sekmesinin üstündeki gider giriş formu.

Gider İşlem Gir'de değil burada girilir (kullanıcı isteği). Kasadan ya da bankadan ödenir;
POS, kart ve cariye aktar yoktur.
"""
from datetime import datetime

import streamlit as st

from services import ayarlar, gider, kasa
from utils.para import tl
from utils.tarih import bugun, gosterim, simdi
from views.daire import daire_sec, daire_uyarisi
from views.ortak import banka_degeri, banka_sec, kayit_dugmesi, kayit_sonucu_goster, tutar_girisi

HESAP_AD = {"NAKIT": "Kasa", "BANKA": "Banka"}


def gider_girisi(R, K, bas, bit) -> None:
    """bas, bit: altta listelenen tarih aralığı (dışında kalan gider için bilgi verilir)."""
    kayit_sonucu_goster("gider")
    v = st.session_state.get("_surum_gider", 0)
    kategoriler = ayarlar.oku(R).gider_kategorileri
    if gelen := st.session_state.pop("_git_gider_daire", ""):   # Raporlar > Daireler'den
        st.session_state[f"gid_daire_{v}"] = gelen
        if "Nakliye" in kategoriler:        # daireye kira değil çoğunlukla nakliye yazılır
            st.session_state[f"gid_kat_{v}"] = "Nakliye"
    with st.container(border=True, key="gider_girisi"):
        st.markdown("#### ➕ Gider gir")
        daire_uyarisi(st.session_state.get(f"gid_daire_{v}"))
        kategori = st.selectbox("Kategori *", kategoriler, key=f"gid_kat_{v}",
                                help="Kategoriler Ayarlar ekranından düzenlenir.")
        g = bugun()
        # Anahtarda bugün var: gece açık kalan ekranda dünün tarihi seçili kalmasın
        tarih = st.date_input("Tarih *", value=g, max_value=g, format="DD.MM.YYYY",
                              key=f"gid_tarih_{v}_{g}",
                              help="Gider hangi gün ödendiyse o gün. Kasa ve raporlarda o güne yazılır.") or g
        if not bas <= tarih <= bit:
            st.caption("Bu gün aşağıdaki listenin tarih aralığı dışında; görmek için 📅 ile aralığı "
                       "değiştirin.")
        tutar = tutar_girisi("Tutar *", key=f"gid_tutar_{v}")
        hesap = st.radio("Nereden ödendi? *", list(HESAP_AD), format_func=HESAP_AD.get,
                         horizontal=True, key=f"gid_hesap_{v}")
        banka_key = f"gid_hesap_{v}_banka"
        eksik = hesap == "BANKA" and banka_sec(banka_key, tutar=tutar, cikis=True) is None
        if hesap == "NAKIT" and tutar > 0 and (u := kasa.bakiye_uyarisi(R, "NAKIT", tutar)):
            st.warning(u)   # engellemez
        daire = daire_sec(f"gid_daire_{v}")
        aciklama = st.text_input("Açıklama", key=f"gid_aciklama_{v}")
        kayit_dugmesi(
            "gider", f"✔ Gideri kaydet ({tl(tutar)})",
            lambda kimlik: gider.gider(R, K, kategori=kategori, tutar=tutar, odeme_hesabi=hesap,
                                       banka_id=banka_degeri(banka_key, hesap),
                                       aciklama=aciklama, daire_islem_id=daire,
                                       zaman=(None if tarih == g
                                              else datetime.combine(tarih, simdi().time())),
                                       islem_id=kimlik),
            tur="GIDER", hazir=tutar > 0 and not eksik,
            basari=lambda iid: (f"Gider kaydedildi — İşlem no: {iid} — {kategori} {tl(tutar)} "
                                f"({HESAP_AD[hesap]}"
                                + (")" if tarih == g else f", {gosterim(tarih)})")),
            temizle=lambda: st.session_state.__setitem__("_surum_gider", v + 1))
