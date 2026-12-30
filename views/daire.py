"""Sayfa değil: satıştaki "Daire ve teslim" alanı, giderdeki daire seçimi ve Raporlar >
Daireler sekmesi (kurallar: services/teslimat.py)."""
from __future__ import annotations

from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from services import dokum, teslimat
from utils.para import tl
from utils.tarih import bugun, gosterim
from views.ortak import (
    fis_goster, genis_dugme, islem_kutusu, kaydet, kullanici, ozet_kutusu, repo, secimi_temizle,
    secimli_tablo,
)

ORNEK = "ör. Park Evleri B Blok No:12"


# ---------------------------------------------------------------------------
# Satış
# ---------------------------------------------------------------------------
def daire_alani(paketli: bool) -> tuple[str, date | None, bool]:
    """Satışta isteğe bağlı daire ve teslim tarihi: (daire, tarih, kaydedilebilir mi)."""
    g = st.session_state
    g.setdefault("sat_daire", "")
    g.setdefault("sat_teslim", None)
    acik = paketli or bool(g["sat_daire"] or g["sat_teslim"])
    with st.expander("🏠 Daire ve teslim (isteğe bağlı)", expanded=acik):
        daire = st.text_input(
            "Hangi daire?", key="sat_daire", placeholder=ORNEK,
            help="Fişte yazar. Teslim günü yaklaşınca Ana Sayfa'da, dairenin kârı "
                 "Raporlar > Daireler'de görünür.").strip()
        tarih = st.date_input("Teslim tarihi", value=None, key="sat_teslim", format="DD.MM.YYYY",
                              help="Fişteki ödeme vadesi bu günden başlar. Belli değilse boş "
                                   "bırakın, sonradan yazabilirsiniz.")
        eksik = bool(tarih and not daire)
        if eksik:
            st.warning("Teslim tarihi için dairenin adını da yazın.")
    return daire, tarih, not eksik


# ---------------------------------------------------------------------------
# Gider
# ---------------------------------------------------------------------------
def daire_sec(key: str) -> str:
    """Gider bir dairenin gideriyse o satışın kimliği; daire yoksa kutu hiç çıkmaz."""
    daireler = {d.teslimat.islem_id: d for d in teslimat.daireler(repo())}
    if not daireler:
        return ""
    return st.selectbox(
        "Hangi dairenin gideri?", list(daireler), index=None, key=key,
        placeholder="Genel gider (daireye ait değil)",
        format_func=lambda i: daireler[i].etiket if i in daireler else str(i),
        help="Nakliye, montaj gibi bir daireye yapılan gideri o daireye yazarsanız dairenin "
             "kârından düşer. Kira, elektrik gibi giderlerde boş bırakın.") or ""


def daire_uyarisi(islem_id: str | None) -> None:
    """Gider formunun üstünde seçili daire: masraf yanlış daireye yazılmasın."""
    d = next((d for d in teslimat.daireler(repo()) if d.teslimat.islem_id == islem_id), None) \
        if islem_id else None
    if d:
        st.info(f"Bu gider **{escape(d.etiket)}** dairesine yazılacak.", icon="🏠")


# ---------------------------------------------------------------------------
# Raporlar > Daireler
# ---------------------------------------------------------------------------
def _teslim_metni(t: teslimat.TeslimatSatiri, g: date) -> str:
    if not t.bekliyor:
        return "✔ " + (gosterim(t.teslim_tarihi) or "Teslim edildi")
    if t.planlanan_tarih is None:
        return "Tarih verilmedi"
    return f"{gosterim(t.planlanan_tarih)} · {t.kalan_gun(g)}"


def _teslim_listesi(t: teslimat.TeslimatSatiri) -> bool:
    """Dairenin ürünleri ve durumları; kaydedilmemiş işaret varsa True."""
    R, K = repo(), kullanici()
    kalemler = teslimat.teslim_kalemleri(R, {t.islem_id: not t.bekliyor})[t.islem_id]
    secenek = list(teslimat.KALEM_DURUM_AD) if t.bekliyor else ["TESLIM", "EKSIK"]
    v = st.session_state.setdefault("teslim_surum", 0)
    degisen: dict[str, tuple[str, str]] = {}
    with st.expander("📋 Ürün ürün teslim listesi",
                     expanded=t.bekliyor or any(k.durum == "EKSIK" for k in kalemler)):
        biten = sum(k.durum == "TESLIM" for k in kalemler)
        st.caption(f"{biten} / {len(kalemler)} ürün teslim edildi. Yalnızca takip içindir; "
                   "stok ve para değişmez.")
        # Telefonda uzun ürün adı kutuyu alt satıra itmesin: ad kendi içinde satır atlar
        st.html("<style>[class*='st-key-teslimsatir_'] { flex-wrap: nowrap !important; }"
                "[class*='st-key-teslimsatir_'] > :first-child { min-width: 0 !important;"
                " flex: 1 1 0 !important; }</style>")
        for k in kalemler:
            # Durum anahtarda: teslim edilip geri alınan dairede kutu yeni durumla açılır
            ek = f"{k.satir_id}_{int(t.bekliyor)}_{v}"
            with st.container(key=f"teslimkalem_{ek}", gap="small", width=620):
                with st.container(horizontal=True, vertical_alignment="center",
                                  key=f"teslimsatir_{ek}"):
                    st.html(f"<span style='overflow-wrap:anywhere'>{escape(k.ad)}</span>",
                            width="stretch")
                    durum = st.selectbox(
                        f"{k.ad} durumu", secenek, index=secenek.index(k.durum),
                        format_func=teslimat.KALEM_DURUM_AD.get, key=f"teslim_durum_{ek}",
                        label_visibility="collapsed", width=165)
                notu = ""
                if durum == "EKSIK":
                    notu = st.text_input(
                        f"{k.ad} notu", value=k.notu, key=f"teslim_notu_{ek}", max_chars=120,
                        placeholder="Ne eksik? ör. 1 tanesi kırık (isteğe bağlı)",
                        label_visibility="collapsed").strip()
            if (durum, notu) != (k.durum, k.notu if k.durum == "EKSIK" else ""):
                degisen[k.satir_id] = (durum, notu)

        def yaz():
            teslimat.kalemleri_isaretle(R, K, t.teslimat_id, degisen)
            st.session_state["teslim_surum"] = v + 1

        if genis_dugme(f"Listeyi kaydet ({len(degisen)} değişiklik)" if degisen
                       else "Listeyi kaydet", key="teslim_liste_kaydet", type="primary",
                       disabled=not degisen):
            kaydet("daire", yaz, basari="Teslim listesi kaydedildi.")
    return bool(degisen)


def _daire_detayi(d: teslimat.Daire, g: date) -> None:
    R, K, t = repo(), kullanici(), d.teslimat
    st.markdown(f"**Fiş No {d.fis_no}** · Satış {gosterim(d.satis_tarihi)}")
    ozet_kutusu(
        [("Satış", tl(d.satis)), ("Ürün ve hizmet maliyeti", f"−{tl(d.maliyet)}")]
        + [(escape(f"{ad}: {aciklama}" if aciklama else ad), f"−{tl(tutar)}")
           for ad, aciklama, tutar in d.giderler],
        ("Bu daireden kâr" if d.kar >= 0 else "Bu daireden zarar", tl(abs(d.kar))), "ozet_daire")
    if d.maliyetsiz:
        st.warning(f"{d.maliyetsiz} ürün alış fiyatı girilmeden satılmış; gerçek kâr "
                   "görünenden düşüktür.")
    if d.iade:
        st.warning(f"Bu müşterinin {tl(d.iade)} satış iadesi var; iadeler dairenin kârından "
                   "düşülmez.")
    if genis_dugme("➕ Bu daireye gider ekle", key="daire_gider"):
        st.session_state.update(kasa_sekme="Giderler", _git_gider_daire=t.islem_id)
        st.switch_page("views/kasa.py")
    st.caption(dokum.bakiye_metni(d.bakiye, "MUSTERI"))
    kayitsiz = _teslim_listesi(t)
    if t.bekliyor:
        st.caption("Önce teslim listesini kaydedin." if kayitsiz else
                   "Daire bitince basın: eksik / hasarlı işaretlenmeyen tüm ürünler teslim "
                   "edilmiş sayılır.")
        if genis_dugme("✔ Daire teslim edildi", key="daire_teslim", type="primary",
                       disabled=kayitsiz):
            kaydet("daire", lambda: teslimat.teslim_edildi(R, K, t.teslimat_id),
                   basari="Daire teslim edildi.")
    elif genis_dugme("↩️ Teslimi geri al", key="daire_geri", disabled=kayitsiz):
        kaydet("daire", lambda: teslimat.teslimi_geri_al(R, K, t.teslimat_id),
               basari="Daire yeniden teslim bekliyor.")
    with st.expander("✏️ Daire adını / teslim tarihini değiştir"):
        ad = st.text_input("Daire *", value=d.ad, key=f"daire_ad_{t.teslimat_id}")
        tarih = st.date_input("Teslim tarihi", value=t.planlanan_tarih, format="DD.MM.YYYY",
                              key=f"daire_tarih_{t.teslimat_id}")
        if genis_dugme("Değişikliği kaydet", key="daire_duzenle", disabled=not ad.strip()):
            kaydet("daire", lambda: teslimat.daire_kaydet(R, K, islem_id=t.islem_id, daire=ad,
                                                          tarih=tarih),
                   basari="Daire güncellendi.")
    if st.toggle("🧾 Satış fişini göster", key=f"daire_fis_{t.teslimat_id}"):
        fis_goster(*dokum.islem_ozeti(R, t.cari_id, t.islem_id), "daire_pdf")


def _daire_ekle() -> None:
    """Dairesi yazılmadan kaydedilmiş satışa sonradan daire yazma."""
    R, K = repo(), kullanici()
    satislar = teslimat.dairesiz_satislar(R)
    if not satislar:
        return
    with st.expander("➕ Eski bir satışa daire yaz"):
        v = st.session_state.setdefault("daire_ek_surum", 0)
        iid = st.selectbox("Satış *", list(satislar), index=None, key=f"daire_ek_satis_{v}",
                           placeholder="Satış seçin…", format_func=lambda i: satislar.get(i, str(i)))
        ad = st.text_input("Daire *", key=f"daire_ek_ad_{v}", placeholder=ORNEK)
        tarih = st.date_input("Teslim tarihi", value=None, format="DD.MM.YYYY",
                              key=f"daire_ek_tarih_{v}")

        def yaz():
            teslimat.daire_kaydet(R, K, islem_id=iid, daire=ad, tarih=tarih)
            st.session_state["daire_ek_surum"] = v + 1

        if genis_dugme("Daireyi kaydet", key="daire_ek_kaydet", type="primary",
                       disabled=not (iid and ad.strip())):
            kaydet("daire", yaz, basari="Daire kaydedildi.")


def daire_sekmesi() -> None:
    R, g = repo(), bugun()
    tum = teslimat.daireler(R)
    st.caption("Tüm daireler listelenir; yukarıdaki yıl ve ay seçimi bu sekmeyi etkilemez.")
    if not tum:
        st.info("Henüz daire yok. Satış girerken \"🏠 Daire ve teslim\" bölümüne dairenin adını "
                "yazınca burada görünür.")
        _daire_ekle()
        return
    bekleyen = sum(d.teslimat.bekliyor for d in tum)
    secenek = {"hepsi": f"Tümü ({len(tum)})", "bekleyen": f"Teslim bekleyen ({bekleyen})",
               "teslim": f"Teslim edilen ({len(tum) - bekleyen})"}
    suz = st.segmented_control("Göster", list(secenek), default="hepsi", key="daire_suzgec",
                               format_func=secenek.get, label_visibility="collapsed",
                               on_change=secimi_temizle) or "hepsi"
    liste = [d for d in tum if suz == "hepsi" or d.teslimat.bekliyor == (suz == "bekleyen")]
    if not liste:
        st.info("Bu grupta daire yok.")
    else:
        ozet_kutusu([(f"Satış ({len(liste)} daire)", tl(sum(d.satis for d in liste))),
                     ("Maliyet", f"−{tl(sum(d.maliyet for d in liste))}"),
                     ("Dairelere yazılan gider", f"−{tl(sum(d.gider for d in liste))}")],
                    ("Dairelerden kalan", tl(sum(d.kar for d in liste))), "ozet_daireler")
        # Tablonun araç düğmeleri telefonda üstündeki satırın sağına biner; tutarı kapatmasın
        st.caption("Ayrıntı için kutucuğa dokunun")
        secili = secimli_tablo(pd.DataFrame([{
            "Daire": d.ad, "Kâr": tl(d.kar), "Teslim": _teslim_metni(d.teslimat, g),
            "Müşteri": d.teslimat.cari_ad, "Satış": tl(d.satis), "Maliyet": tl(d.maliyet),
            "Gider": tl(d.gider),
        } for d in liste]), "daireler", tek=True)
        if secili:
            d = liste[secili[0]]
            with islem_kutusu("daireler", f"**{escape(d.etiket)}**"):
                _daire_detayi(d, g)
    _daire_ekle()
    st.caption("Kâr = satış − ürünlerin satıldığı günkü alış fiyatı − o daireye yazılan giderler. "
               "Kira gibi genel giderler ve kart komisyonu dahil değildir.")
