"""Sayfa değil: Kasa > Giderler sekmesinin üstündeki gider giriş formu.

Gider İşlem Gir'de değil burada girilir (kullanıcı isteği). Kasadan ya da bankadan ödenir;
POS, kart ve cariye aktar yoktur.
"""
import streamlit as st

from services import ayarlar, gider
from utils.para import tl
from views.daire import daire_sec
from views.ortak import banka_degeri, banka_sec, kayit_dugmesi, kayit_sonucu_goster, tutar_girisi

HESAP_AD = {"NAKIT": "Kasa", "BANKA": "Banka"}


def gider_girisi(R, K) -> None:
    kayit_sonucu_goster("gider")
    v = st.session_state.get("_surum_gider", 0)
    with st.container(border=True, key="gider_girisi"):
        st.markdown("#### ➕ Gider gir")
        kategori = st.selectbox("Kategori *", ayarlar.oku(R).gider_kategorileri, key=f"gid_kat_{v}",
                                help="Kategoriler Ayarlar ekranından düzenlenir.")
        tutar = tutar_girisi("Tutar *", key=f"gid_tutar_{v}")
        hesap = st.radio("Nereden ödendi? *", list(HESAP_AD), format_func=HESAP_AD.get,
                         horizontal=True, key=f"gid_hesap_{v}")
        banka_key = f"gid_hesap_{v}_banka"
        eksik = hesap == "BANKA" and banka_sec(banka_key, tutar=tutar, cikis=True) is None
        daire = daire_sec(f"gid_daire_{v}")
        aciklama = st.text_input("Açıklama", key=f"gid_aciklama_{v}")
        kayit_dugmesi(
            "gider", f"✔ Gideri kaydet ({tl(tutar)})",
            lambda kimlik: gider.gider(R, K, kategori=kategori, tutar=tutar, odeme_hesabi=hesap,
                                       banka_id=banka_degeri(banka_key, hesap),
                                       aciklama=aciklama, daire_islem_id=daire, islem_id=kimlik),
            tur="GIDER", hazir=tutar > 0 and not eksik,
            basari=lambda iid: (f"Gider kaydedildi — İşlem no: {iid} — {kategori} {tl(tutar)} "
                                f"({HESAP_AD[hesap]})"),
            temizle=lambda: st.session_state.__setitem__("_surum_gider", v + 1))
