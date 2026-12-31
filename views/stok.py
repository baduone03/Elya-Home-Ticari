import pandas as pd
import streamlit as st

from services import ayarlar, dokum, parca, rapor, stok
from services.ortak import IsKuraliHatasi
from utils.para import tl
from utils.tarih import gosterim
from views.ortak import (
    adet_girisi, bekleyen_bildirimi_goster, islem_kutusu, kaydet, kullanici, repo,
    fis_goster, secimi_temizle, secimli_tablo, silinebilir_tablo, takvim,
    tutar_girisi, kalici_temizle, kayit_dugmesi, kayit_sonucu_goster,
)
from views.paket import paket_sekmesi
from views.sepet import kart_sepeti
from views.stok_grafik import grafik_html

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

st.title("📦 Stok")

# Arayüzde "varyant" yoktur: her renk/ebat ayrı bir üründür (kimliği varyant_id).
# Silinmiş ürünler hiçbir listede gösterilmez.
kalemler = [v for v in stok.varyant_listesi(R) if not v.silindi]
kalem = {v.varyant_id: v for v in kalemler}
stoklu = {i: v for i, v in kalem.items() if not v.hizmet}   # hizmetin stok hareketi olmaz
urun_kayitlari = {str(u["urun_id"]): u for u in stok.urunler(R)}

SEKMELER = ["Liste", "Paketler", "Rapor", "Yeni ürün", "Düzenle", "Hareketler", "Ekstre", "Açıktan"]


def ad_yaz(v) -> str:
    """'Ürün – Renk – Ebat' (stok adedi olmadan)."""
    return v.ad


def sekmeye_git(sekme: str, degerler: dict) -> None:
    """Listede seçilen ürünle başka sekmeye geçer (düğme geri çağrısı)."""
    st.session_state["stok_sekme"] = sekme
    st.session_state.update(degerler)


def _sil(vidler: list[str]) -> None:
    for vid in vidler:
        stok.kalem_sil(R, K, vid)
    secimi_temizle()
    if st.session_state.get("urun_duzenle_sec") in vidler:
        st.session_state.pop("urun_duzenle_sec", None)


HIZMET_MALIYET_NOTU = ("Her satışta kârdan düşülür. Parasını ayrıca Gider olarak girecekseniz boş "
                       "bırakın; yoksa iki kez düşer.")
SIL_NOTU = ("Listelerden ve seçim kutularından kalkar. Geçmiş satış/alış kayıtları, fişler ve "
            "cari ekstreleri bozulmaz. Silinen ürün geri getirilemez; geçici gizlemek için "
            "'Pasifleştir'i kullanın.")


@st.dialog("🗑 Ürünü sil")
def urun_sil_penceresi(vidler: list[str]) -> None:
    for vid in vidler:
        st.markdown(f"**{ad_yaz(kalem[vid])}** · "
                    + ("hizmet" if kalem[vid].hizmet else f"stokta {kalem[vid].stok} adet"))
    st.caption(SIL_NOTU)
    c1, c2 = st.columns(2)
    if c1.button(f"Evet, sil ({len(vidler)})", type="primary", key="urun_sil_evet"):
        kaydet("urun_sil", lambda: _sil(vidler), basari=f"{len(vidler)} ürün silindi.")
    if c2.button("Vazgeç", key="urun_sil_vazgec"):
        st.rerun()


def adet_degistir(v) -> None:
    """Listede seçilen ürünün depodaki adedini düzeltir (sayım kaydı; Hareketler'den silinebilir)."""
    ad = f"stok_adet_{v.varyant_id}"
    kayit_sonucu_goster(ad)
    with st.container(border=True, key="stok_kutu_adet"):
        c1, c2 = st.columns(2, vertical_alignment="bottom")
        # Anahtarda stok var: kayıttan ya da araya giren satıştan sonra kutu yeni adetle açılır
        yeni = int(c1.number_input(
            "🔢 Depodaki adet", min_value=0, step=1, value=max(v.stok, 0),
            key=f"stok_kutu_adet_{v.varyant_id}_{v.stok}",
            help="Depoda gerçekte kaç tane varsa onu yazın. Yalnızca stok değişir; kasa ve "
                 "borçlar değişmez. Mal aldıysanız Alış'tan, sattıysanız Satış'tan girin."))
        fark = yeni - v.stok
        with c2:
            kayit_dugmesi(
                ad, "✔ Adedi kaydet",
                lambda kimlik: stok.sayim_duzelt(R, K, varyant_id=v.varyant_id, sayilan=yeni,
                                                 aciklama="", islem_id=kimlik),
                tur="STOK_DUZELTME", hazir=fark != 0,
                basari=lambda _: f"{ad_yaz(v)}: stok {v.stok} → {yeni} oldu.")
        if fark:
            st.caption(f"Şu an **{v.stok}**, kaydedince **{yeni}** olacak ({fark:+d}).")


# 8 sekme telefonda tek satıra sığsın
st.html("""<style>@media (max-width:640px){
.st-key-stok_sekme [role="tablist"]{gap:.45rem!important}
.st-key-stok_sekme [role="tab"]{padding-left:0!important;padding-right:0!important;min-width:0!important}
.st-key-stok_sekme [role="tab"] p{font-size:12.5px!important}}</style>""")
tab_liste, tab_paket, tab_rapor, tab_yeni, tab_duzenle, tab_hareket, tab_ekstre, tab_acik = st.tabs(
    SEKMELER, key="stok_sekme", on_change="rerun")

# ---------------------------------------------------------------------------
# Liste
# ---------------------------------------------------------------------------
with tab_liste:
    arama = st.text_input("Ara", placeholder="Ürün, renk, ebat…", key="stok_ara")

    a = arama.strip().casefold()
    gosterilen = [
        v for v in kalemler
        if not a or a in f"{v.urun_ad} {v.renk} {v.ebat} {v.kategori}".casefold()
    ]
    # Ana Sayfa'daki "Kritik ürünleri aç": yalnızca oradan gelince görünür
    yalniz_kritik = bool(st.session_state.get("stok_kritik"))
    if yalniz_kritik:
        st.toggle("Yalnızca kritik stoktakiler", key="stok_kritik")
        kritik_urunler = {v.urun_id for v in kalemler if v.aktif and v.kritik}
        gosterilen = [v for v in gosterilen if v.urun_id in kritik_urunler]
    # Aynı ürün kaydının renkleri/döşemeleri tek satırda toplanır (Stok = renklerin toplamı)
    gruplar: dict[str, list] = {}
    for v in gosterilen:
        gruplar.setdefault(v.urun_id, []).append(v)
    satir_gruplari = list(gruplar.values())
    # aktifler önce, sonra hizmetler, pasifler en altta (gri)
    satir_gruplari.sort(key=lambda g: (not any(v.aktif for v in g), g[0].hizmet))

    def renk_ozeti(g) -> str:
        """Yalnızca stokta olan renkler; stoksuzlar sayıyla özetlenir."""
        if len(g) == 1 and not g[0].renk:
            return ""
        var = [f"{v.renk or '—'} {v.stok}" for v in g if v.stok]
        yok = len(g) - len(var)
        if yok:
            var.append(f"{len(g)} renk, stok yok" if not var else f"+{yok} renk stok yok")
        return " · ".join(var)

    aktifler = [v for v in stoklu.values() if v.aktif]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Aktif ürün", len({v.urun_id for v in aktifler}))
    m2.metric("Kritik seviyede", sum(v.kritik for v in aktifler))
    m3.metric("Stok değeri (alış)", tl(sum((v.alis_fiyat * max(v.stok, 0) for v in aktifler), 0)))
    m4.metric("Stok değeri (satış)",
              tl(sum((v.satis_fiyat * max(v.stok, 0) for v in aktifler), 0)))

    stok_tablosu = "stok_liste_kritik" if yalniz_kritik else "stok_liste"
    if not gosterilen:
        st.info("Gösterilecek ürün yok. Eklemek için 'Yeni ürün' sekmesini kullanın.")
    else:
        df = pd.DataFrame([{
            "Ürün": g[0].urun_ad + (f" – {g[0].ebat}" if g[0].ebat else ""),
            "Stok": None if g[0].hizmet else sum(v.stok for v in g), "Renkler": renk_ozeti(g),
            "Alış": tl(g[0].alis_fiyat), "Satış fiyatı": tl(g[0].satis_fiyat),
            "Kritik seviye": None if g[0].hizmet else g[0].kritik_seviye,
            "Durum": ("Pasif" if not any(v.aktif for v in g) else "Hizmet" if g[0].hizmet
                      else "⚠️ Kritik" if any(v.kritik for v in g if v.aktif) else "Normal"),
        } for g in satir_gruplari])
        df = df.astype({"Stok": "Int64", "Kritik seviye": "Int64"})   # hizmette boş
        if not df["Renkler"].any():
            df = df.drop(columns=["Renkler"])

        def _renk(satir):
            if satir["Durum"] == "Pasif":
                stil = "color: #999"
            elif satir["Durum"] == "Hizmet":
                stil = ""
            elif satir["Stok"] < 0:
                stil = "background-color: #f8c9c4"
            elif satir["Durum"] == "⚠️ Kritik":
                stil = "background-color: #fde2c4"
            else:
                stil = ""
            return [stil] * len(satir)

        st.caption("☑️ Ürünün başındaki kutucuğu işaretleyin: altta ne yapılacağını seçeceğiniz "
                   "kutu açılır.")
        ssec = secimli_tablo(df.style.apply(_renk, axis=1), stok_tablosu)
        if ssec:
            secilen = [v for n in ssec for v in satir_gruplari[n]]
            v0 = secilen[0]
            with islem_kutusu(stok_tablosu, f"**{len(ssec)} ürün seçildi**" if len(ssec) > 1
                              else f"**{v0.urun_ad}** seçildi"):
                if len(ssec) == 1 and len(secilen) > 1:
                    # Renkli ürün: adet/düzenle/hareketler için renk seçilir
                    rmap = {v.varyant_id: v for v in secilen}
                    st.markdown("🎨 " + " · ".join(f"{v.renk or '—'}: **{v.stok}**"
                                                  for v in secilen))
                    v0 = rmap[st.selectbox("Renk", list(rmap), key="stok_kutu_renk",
                                           format_func=lambda i: f"{rmap[i].renk or '—'} "
                                                                 f"(Stok: {rmap[i].stok})")]
                if len(ssec) == 1:
                    if not v0.hizmet:
                        adet_degistir(v0)
                    d1, d2 = st.columns(2)
                    d1.button("✏️ Düzenle", key="stok_kutu_duzenle", width="stretch",
                              help="Ad, renk, ebat, fiyat, kritik seviye",
                              on_click=sekmeye_git, args=("Düzenle", {
                                  "urun_duzenle_sec": v0.varyant_id}))
                    d2.button("📜 Hareketler", key="stok_kutu_hareket", width="stretch",
                              disabled=v0.hizmet,
                              on_click=sekmeye_git, args=("Hareketler", {
                                  "hareket_varyant": v0.varyant_id}))
                aktifler_ = [v for v in secilen if v.aktif]
                d3, d4 = st.columns(2)
                if aktifler_:
                    if d3.button(f"⏸ Pasifleştir ({len(aktifler_)})", key="stok_kutu_pasif",
                                 width="stretch", help="Satış listelerinde görünmez. Kayıt silinmez."):
                        def pasif():
                            for v in aktifler_:
                                stok.kalem_aktiflik(R, K, v.varyant_id, False)
                            secimi_temizle()
                        kaydet("urun_aktif", pasif, basari=f"{len(aktifler_)} ürün pasifleştirildi.")
                else:
                    if d3.button(f"▶ Aktifleştir ({len(secilen)})", key="stok_kutu_aktif",
                                 width="stretch"):
                        def aktif():
                            for v in secilen:
                                stok.kalem_aktiflik(R, K, v.varyant_id, True)
                            secimi_temizle()
                        kaydet("urun_aktif", aktif, basari=f"{len(secilen)} ürün aktifleştirildi.")
                if d4.button("🗑 Sil", type="primary", key="stok_kutu_sil", width="stretch"):
                    urun_sil_penceresi([v.varyant_id for v in secilen])

with tab_paket:
    paket_sekmesi()

# ---------------------------------------------------------------------------
# Rapor: model model kalan stok grafiği; modele dokununca renkleri açılır
# ---------------------------------------------------------------------------
with tab_rapor:
    modeller = rapor.stok_raporu(R)
    if not modeller:
        st.info("Aktif ürün yok. Eklemek için 'Yeni ürün' sekmesini kullanın.")
    else:
        gruplar_ = [g for g in rapor.STOK_GRUPLARI if any(m.grup == g for m in modeller)]
        sec = st.pills("Grup", gruplar_, key="stok_rapor_grup", label_visibility="collapsed") \
            if len(gruplar_) > 1 else None
        st.caption("👆 Modele dokunun: hangi renkten kaç tane kaldığı açılır.")
        st.html(grafik_html([m for m in modeller if not sec or m.grup == sec]))

# ---------------------------------------------------------------------------
# Yeni ürün: ad + fiyatlar + açılış stoğu → satışa hazır
# Form KULLANILMAZ: fiyat kutusundan çıkınca "3.000,00" biçimine girsin (form içinde
# kutular yalnızca kaydette yenilenir). Kayıttan sonra sürüm artar, kutular boşalır.
# ---------------------------------------------------------------------------
with tab_yeni:
    yv = st.session_state.setdefault("yu_surum", 0)
    turler = {"URUN": "📦 Ürün", "HIZMET": "🧰 Hizmet"}
    hizmet = st.segmented_control("Tür", list(turler), format_func=turler.get, default="URUN",
                                  key=f"yu_tur_{yv}", label_visibility="collapsed") == "HIZMET"
    if hizmet:
        st.caption("Stoğu olmayan iş: daire temizliği, kurulum, nakliye… Pakete eklenir ya da tek "
                   "başına satılır.")
    ad = st.text_input("Hizmet adı *" if hizmet else "Ürün adı *", key=f"yu_ad_{yv}",
                       placeholder="ör. Daire temizliği" if hizmet else "ör. Köşe Koltuk Takımı")
    c3, c4 = st.columns(2)
    with c3:
        alis = tutar_girisi("Bize maliyeti" if hizmet else "Alış fiyatı", key=f"yu_alis_{yv}",
                            yardim=HIZMET_MALIYET_NOTU if hizmet else None)
    with c4:
        satis = tutar_girisi("Satış fiyatı", key=f"yu_satis_{yv}")
    if parca.ayak_mi(ad) and parca.takim_mi(ad):
        st.info("Masa ayağını **takım** olarak girin: 1 masanın ayakları = 1 takım. "
                "Alış fiyatı da 1 takımın fiyatıdır.")
    renkli = not hizmet and st.toggle(
        "🎨 Renk / adet", key=f"yu_renkli_{yv}",
        help="Aynı ürünün renkleri tek ürün altında, her biri kendi adediyle tutulur "
             "(ör. Köşe Koltuk: Gri 3, Krem 2).")
    renkler = None
    if hizmet:
        acilis = kritik = 0
    elif renkli:
        satirlar_key = f"yu_renk_sira_{yv}"
        sira = st.session_state.setdefault(satirlar_key, [0, 1])
        st.caption("Renk ve adet")
        renkler = []
        for rid in list(sira):
            with st.container(key=f"yurenk_{yv}_{rid}"):
                r1, r2, r3 = st.columns([5, 3, 1], vertical_alignment="center")
                renk_ad = r1.text_input("Renk", key=f"yu_renk_{yv}_{rid}",
                                        placeholder="ör. Gri",
                                        label_visibility="collapsed")
                with r2:
                    renk_adet = int(st.number_input("Adet", min_value=0, step=1, format="%d",
                                                    key=f"yu_renk_adet_{yv}_{rid}",
                                                    label_visibility="collapsed"))
                if r3.button("✕", key=f"yu_renk_sil_{yv}_{rid}", help="Satırı çıkar",
                             disabled=len(sira) == 1):
                    sira.remove(rid)
                    st.rerun()
                renkler.append((renk_ad, renk_adet))
        if st.button("➕ Renk ekle", key=f"yu_renk_ekle_{yv}"):
            sira.append(max(sira) + 1)
            st.rerun()
        dolu = [r for r in renkler if r[0].strip()]
        st.markdown(f":gray[Toplam:] **{sum(a for _, a in dolu)} adet** "
                    f":gray[({len(dolu)} renk)]")
        acilis = 0
        kritik = adet_girisi("Kritik seviye (her renk için)", key=f"yu_kritik_{yv}",
                             yardim="Bir rengin stoğu bu sayıya veya altına düşünce uyarı verilir. "
                                    "0 = uyarı yok.")
    else:
        c5, c6 = st.columns(2)
        with c5:
            acilis = adet_girisi("Açılış stoğu", key=f"yu_acilis_{yv}",
                                 yardim="Elde mevcut adet. Sayım kaydı olarak girilir.")
        with c6:
            kritik = adet_girisi("Kritik seviye", key=f"yu_kritik_{yv}",
                                 yardim="Stok bu sayıya veya altına düşünce uyarı verilir. "
                                        "0 = uyarı yok.")
    if st.button("Hizmeti kaydet" if hizmet else "Ürünü kaydet", type="primary", key=f"yu_kaydet_{yv}"):
        def _ekle():
            vid = stok.urun_ekle_tam(R, K, ad=ad, alis_fiyat=alis, satis_fiyat=satis,
                                     kritik_seviye=kritik, acilis_stogu=acilis,
                                     renkler=renkler, hizmet=hizmet)
            st.session_state["yu_surum"] = yv + 1   # başarıda kutular boşalır
            return vid
        kaydet("urun_ekle", _ekle, basari=f"{'Hizmet' if hizmet else 'Ürün'} eklendi: {ad.strip()}",
               imza=(ad.strip().casefold(),))


# ---------------------------------------------------------------------------
# Düzenle: ad, renk, ebat, fiyat, kritik seviye / pasifleştir / sil
# ---------------------------------------------------------------------------
with tab_duzenle:
    if not kalemler:
        st.caption("Henüz ürün yok.")
    else:
        if st.session_state.get("urun_duzenle_sec") not in kalem:
            st.session_state.pop("urun_duzenle_sec", None)
        vid = st.selectbox(
            "Ürün", list(kalem), key="urun_duzenle_sec",
            format_func=lambda i: ad_yaz(kalem[i]) + ("" if kalem[i].aktif else " (pasif)"))
        v = kalem[vid]
        u = urun_kayitlari.get(v.urun_id, {})
        with st.form(f"urun_duzenle_{vid}"):
            yeni_ad = st.text_input("Hizmet adı *" if v.hizmet else "Ürün adı *", value=v.urun_ad)
            yeni_renk, yeni_ebat, yeni_kritik = v.renk, v.ebat, v.kritik_seviye
            if not v.hizmet:
                c1, c2 = st.columns(2)
                yeni_renk = c1.text_input("Renk", value=v.renk)
                yeni_ebat = c2.text_input("Ebat", value=v.ebat)
            c3, c4 = st.columns(2)
            with c3:
                yeni_alis = tutar_girisi("Bize maliyeti" if v.hizmet else "Alış fiyatı",
                                         key=f"d_alis_{vid}", deger=v.alis_fiyat,
                                         yardim=HIZMET_MALIYET_NOTU if v.hizmet else None)
            with c4:
                yeni_satis = tutar_girisi("Satış fiyatı", key=f"d_satis_{vid}", deger=v.satis_fiyat)
            if not v.hizmet:
                yeni_kritik = adet_girisi("Kritik seviye", key=f"d_kritik_{vid}",
                                          deger=v.kritik_seviye)
            yeni_kat = st.text_input("Kategori", value=v.kategori)
            yeni_acik = st.text_area("Açıklama", value=str(u.get("aciklama", "")), height=80)
            if st.form_submit_button("Değişiklikleri kaydet", type="primary"):
                kaydet("urun_guncelle",
                       lambda: stok.urun_duzenle(R, K, vid, ad=yeni_ad, kategori=yeni_kat,
                                                 aciklama=yeni_acik, renk=yeni_renk,
                                                 ebat=yeni_ebat, alis_fiyat=yeni_alis,
                                                 satis_fiyat=yeni_satis,
                                                 kritik_seviye=yeni_kritik),
                       basari="Ürün güncellendi.")
        st.caption("Hizmetin stoğu yoktur." if v.hizmet else
                   f"Depoda: {v.stok} adet. Stok satış, alış ve devirle değişir.")
        b1, b2 = st.columns(2)
        if b1.button("⏸ Pasifleştir" if v.aktif else "▶ Aktifleştir", key=f"urun_aktif_{vid}",
                     width="stretch",
                     help="Pasif ürün satış listelerinde görünmez. Kayıt silinmez."):
            kaydet("urun_aktif", lambda: stok.kalem_aktiflik(R, K, vid, not v.aktif),
                   basari="Ürün pasifleştirildi." if v.aktif else "Ürün aktifleştirildi.")
        with b2:
            with st.popover("🗑 Ürünü sil", key=f"urun_sil_kutu_{vid}", width="stretch"):
                st.markdown(f"**{ad_yaz(v)}** silinsin mi?")
                st.caption(("" if v.hizmet else f"Stoktaki {v.stok} adet de listeden kalkar. ")
                           + SIL_NOTU)
                if st.button("Evet, sil", type="primary", key=f"urun_sil_{vid}"):
                    kaydet("urun_sil", lambda: _sil([vid]), basari=f"Ürün silindi: {ad_yaz(v)}")

        if not v.hizmet:   # hizmetin rengi ve parçası olmaz
            # Aynı ürüne yeni renk/döşeme: fiyatlar ve kritik seviye bu kalemden alınır
            kardes = [x for x in kalemler if x.urun_id == v.urun_id]
            with st.expander("🎨 Bu ürüne renk ekle"):
                st.caption("Mevcut renkler: " + (" · ".join(f"{x.renk or '(renksiz)'} {x.stok}"
                                                           for x in kardes)))
                rv = st.session_state.setdefault("yr_surum", 0)
                r1, r2 = st.columns([3, 2])
                yr_ad = r1.text_input("Renk *", key=f"yr_ad_{vid}_{rv}",
                                      placeholder="ör. Kırmızı")
                with r2:
                    yr_adet = adet_girisi("Adet", key=f"yr_adet_{vid}_{rv}")
                st.caption(f"Fiyatlar {ad_yaz(v)} ile aynı olur: alış {tl(v.alis_fiyat)}, "
                           f"satış {tl(v.satis_fiyat)}.")
                if st.button("➕ Renk ekle", key=f"yr_ekle_{vid}_{rv}", disabled=not v.aktif):
                    def _renk_ekle():
                        if not yr_ad.strip():
                            raise IsKuraliHatasi("Renk adını yazın.")
                        yeni = stok.varyant_ekle(R, K, urun_id=v.urun_id, renk=yr_ad, ebat=v.ebat,
                                                 alis_fiyat=v.alis_fiyat, satis_fiyat=v.satis_fiyat,
                                                 kritik_seviye=v.kritik_seviye, acilis_stogu=yr_adet)
                        st.session_state["yr_surum"] = rv + 1
                        return yeni
                    kaydet("renk_ekle", _renk_ekle,
                           basari=f"{v.urun_ad}: {yr_ad.strip()} eklendi ({yr_adet} adet).")

            # Birlikte düşen parça (ör. sandalye → 4 bacak): satışta stoktan düşer, fişte yazmaz
            bagli = parca.baglar(R, v.urun_id)
            with st.expander("🔗 Birlikte düşen parça" + (f" ({len(bagli)})" if bagli else ""),
                             expanded=bool(bagli)):
                st.caption(f"{v.urun_ad} satılınca bu parça da stoktan düşer; müşterinin fişinde "
                           "ve ekstresinde görünmez. Tüm renkler için geçerlidir. Birden çok eklerseniz satışta "
                           "hangisi olduğunu seçersiniz.")
                for b in bagli:
                    with st.container(key=f"yurenk_parca_{b.parca_id}"):
                        p1, p2 = st.columns([6, 1], vertical_alignment="center")
                        p1.markdown(f"**{b.parca_ad}** · 1 üründe {b.adet} {'takım' if b.takim else 'adet'}")
                        if p2.button("✕", key=f"parca_sil_{b.parca_id}", help="Kaldır"):
                            kaydet("parca_kaldir", lambda b=b: parca.parca_kaldir(R, K, b.parca_id),
                                   basari=f"{b.parca_ad} kaldırıldı.")
                secili = parca.secenekler(R).get(v.urun_id, [])
                if secili:   # kâr hesabında kullanılacak maliyet: ürün + parça
                    with st.container(border=True):
                        st.markdown("**1 adet satılınca maliyet**")
                        gorulen = set()
                        for o in secili:
                            anahtar = (o.varyant.urun_id, o.varyant.alis_fiyat)
                            if anahtar in gorulen:
                                continue   # aynı fiyatlı renkler tek satır
                            gorulen.add(anahtar)
                            renkler = [x.varyant.renk for x in secili if x.varyant.renk and
                                       (x.varyant.urun_id, x.varyant.alis_fiyat) == anahtar]
                            ad = o.varyant.urun_ad + (f" ({', '.join(renkler)})" if renkler else "")
                            if o.varyant.alis_fiyat:
                                st.markdown(
                                    f"{ad}  \n{tl(v.alis_fiyat)} + {o.adet} × "
                                    f"{tl(o.varyant.alis_fiyat)} = **{tl(v.alis_fiyat + o.maliyet)}**")
                            else:
                                st.markdown(f"{ad}  \n:orange[Alış fiyatı girilmemiş; maliyet "
                                            f"{tl(v.alis_fiyat)} sayılır.]")
                        st.caption(f"{v.urun_ad} alış fiyatı parçasız hali olmalı; yoksa parça "
                                   "iki kez sayılır.")
                pmap = {x.urun_id: x.urun_ad for x in stoklu.values() if x.urun_id != v.urun_id}
                pv = st.session_state.setdefault("parca_surum", 0)
                p_urun = st.selectbox("Parça", list(pmap), index=None, format_func=pmap.get,
                                      key=f"parca_urun_{v.urun_id}_{pv}",
                                      placeholder="Stoktan parça seçin…")
                if p_urun and parca.takim_mi(pmap[p_urun], v.urun_ad):
                    st.caption("Masa ayağı takım sayılır: 1 masa = 1 takım.")
                    p_adet = 1
                else:
                    p_adet = adet_girisi("1 üründe kaç adet", key=f"parca_adet_{v.urun_id}_{pv}",
                                         deger=1, en_az=1)
                if st.button("➕ Parçayı bağla", key=f"parca_ekle_{v.urun_id}", disabled=not p_urun):
                    def _bagla():
                        parca.parca_bagla(R, K, urun_id=v.urun_id, parca_urun_id=p_urun, adet=p_adet)
                        st.session_state["parca_surum"] = pv + 1
                    kaydet("parca_bagla", _bagla, basari=f"{pmap.get(p_urun)} bağlandı.")

# ---------------------------------------------------------------------------
# Hareketler: bir ürünün giriş/çıkış geçmişi
# ---------------------------------------------------------------------------
with tab_hareket:
    if not stoklu:
        st.info("Henüz ürün yok.")
    else:
        hmap = stoklu
        hid = st.selectbox("Ürün", list(hmap), index=None, key="hareket_varyant",
                           placeholder="Geçmişini görmek istediğiniz ürünü seçin…",
                           format_func=lambda i: hmap[i].etiket + ("" if hmap[i].aktif else " (pasif)"))
        if hid:
            st.metric("Şu an depoda", hmap[hid].stok)
            gecmis = stok.hareket_gecmisi(R, hid, iptaller=False)
            if not gecmis:
                st.caption("Bu ürünün hareketi yok.")
            else:
                silinebilir_tablo(pd.DataFrame([{
                    "Tarih": gosterim(h.tarih), "Hareket": h.hareket,
                    "Adet": f"+{h.miktar}" if h.miktar > 0 else f"−{-h.miktar}",
                    "Kalan": h.kalan, "Açıklama": h.aciklama, "İşlem no": h.islem_id,
                } for h in gecmis]), f"stok_hareket_{hid}", [h.islem_id for h in gecmis])
                st.caption("En yeni en üstte. Adet: + depoya girdi, − depodan çıktı. "
                           "'Kalan', o hareketten sonra depoda kalan adettir. "
                           "Silmek için satır başındaki kutucuğu işaretleyin; tablonun altında işlem kutusu açılır.")

# ---------------------------------------------------------------------------
# Ekstre (cari ekstresi gibi): ürün seç → giren/çıkan, yürüyen kalan, güncel stok, PDF
# ---------------------------------------------------------------------------
with tab_ekstre:
    if not stoklu:
        st.info("Henüz ürün yok.")
    else:
        emap = stoklu
        eid = st.selectbox("Ürün", list(emap), key="stok_ekstre_urun",
                           format_func=lambda i: emap[i].etiket
                           + ("" if emap[i].aktif else " (pasif)"))
        e_bas, e_bit = takvim("stok_ekstre", gun=90, tum_gecmis=True)
        try:
            e = stok.urun_ekstresi(R, eid, e_bas, e_bit)
        except IsKuraliHatasi as hata:
            st.error(str(hata))
        else:
            with st.container(border=True):
                m1, m2 = st.columns(2)
                m1.metric("Giren", f"{e.toplam_giren} adet")
                m2.metric("Çıkan", f"{e.toplam_cikan} adet")
                st.markdown(f"**{'Dönem sonu stok' if e.donem_var else 'Güncel stok'}: "
                            f"{e.kalan} adet · {tl(e.deger)}**"
                            + (f"  \n:gray[Dönem başında: {e.devir} adet]"
                               if e.donem_var else ""))
            if not e.satirlar:
                st.info("Bu ürünün hareketi yok." if e_bas is None
                        else "Bu tarih aralığında hareket yok.")
            else:
                st.caption("☑️ Satırın başındaki kutucuğu işaretleyin: tablonun altında işlem "
                           "kutusu (sil) ve satış/alışsa o işlemin fişi açılır.")
                sirali = list(reversed(e.satirlar))   # en yeni üstte
                esec = silinebilir_tablo(pd.DataFrame([{
                    "Tarih": gosterim(s.tarih), "İşlem": s.islem, "Açıklama": s.aciklama,
                    "Giren": s.giren or "", "Çıkan": s.cikan or "", "Kalan": s.kalan,
                    "İşlem no": s.islem_id,
                } for s in sirali]), f"stok_ekstre_tablo_{eid}", [s.islem_id for s in sirali],
                    column_config={"Açıklama": st.column_config.TextColumn(
                        "Açıklama", width="medium")})
                if len(esec) == 1 and sirali[esec[0]].cari_id:
                    secilen = sirali[esec[0]]
                    try:
                        od, oi = dokum.islem_ozeti(R, secilen.cari_id, secilen.islem_id)
                    except IsKuraliHatasi as hata:
                        st.warning(str(hata))
                    else:
                        st.markdown(f"#### 🧾 {dokum.fis_basligi(oi)} · {gosterim(oi.tarih)}")
                        fis_goster(od, oi, f"stok_fis_{oi.islem_id}")
            st.caption("Giren: alış, açılış stoğu ve stok devriyle depoya giren adet. Çıkan: "
                       "satışla depodan çıkan adet. Kalan: o hareketten sonra depoda kalan. "
                       "Değer: kalan × alış fiyatı. Silinen işlemler gösterilmez.")

# ---------------------------------------------------------------------------
# Açıktan giriş / çıkış (kullanıcı isteği: iade ürünler): yalnızca stok değişir
# ---------------------------------------------------------------------------
with tab_acik:
    kayit_sonucu_goster("acik")
    yonler = {"giris": "📥 Açıktan giriş", "cikis": "📤 Açıktan çıkış"}
    yon = st.segmented_control("Açıktan", list(yonler), format_func=yonler.get, key="acik_yon",
                               default="giris", label_visibility="collapsed") or "giris"
    giris = yon == "giris"
    st.caption(("Faturasız gelen ürün (ör. iade): stok artar." if giris else
                "Faturasız giden ürün (ör. iade): stok azalır.")
               + " Kasa ve cari bakiye değişmez. Hesaptan da düşülecekse İşlem Gir > "
               + ("Satış iade" if giris else "Alış iade") + " kullanın.")
    skey, onek = f"sepet_acik_{yon}", f"acik_{yon}_k_"
    asat = kart_sepeti(skey, onek, "alis_fiyat", stok_uyarisi=not giris, fiyatsiz=True)
    if asat:
        av = st.session_state.get("acik_surum", 0)
        anot = st.text_input("Not (isteğe bağlı)", key=f"acik_not_{av}",
                             placeholder="ör. Ayşe Hanım iade, kumaş hatası")
        toplam_adet = sum(int(s["adet"]) for s in asat)
        yetmiyor = not giris and not ayarlar.oku(R).eksi_stok_izni and any(
            int(s["adet"]) > kalem[s["varyant_id"]].stok for s in asat
            if s["varyant_id"] in kalem)

        def _acik_temizle():
            st.session_state[skey] = []
            kalici_temizle(onek)
            st.session_state["acik_surum"] = av + 1

        def _acik_kaydet(kimlik):
            fn = stok.depoya_giris if giris else stok.depodan_cikis
            return fn(R, K, sebep=stok.ACIK_GIRIS if giris else stok.ACIK_CIKIS,
                      satirlar=list(asat), aciklama=anot, islem_id=kimlik)

        with st.container(key="alt_cubuk_acik"):
            kayit_dugmesi("acik", f"✔ {'Girişi' if giris else 'Çıkışı'} kaydet "
                          f"({toplam_adet} adet)", _acik_kaydet,
                          tur="DEPO_GIRIS" if giris else "DEPO_CIKIS", hazir=not yetmiyor,
                          basari=lambda iid: f"{'Açıktan giriş' if giris else 'Açıktan çıkış'} "
                          f"kaydedildi — İşlem no: {iid} — {toplam_adet} adet",
                          temizle=_acik_temizle)

    acik = stok.acik_hareketler(R)
    if acik:
        st.markdown("**Kayıtlar**")
        silinebilir_tablo(pd.DataFrame([{
            "Tarih": gosterim(a.tarih), "İşlem": "Giriş" if a.giris else "Çıkış",
            "Ürünler": a.urunler, "Not": a.aciklama,
        } for a in acik]), "acik_kayitlar", [a.islem_id for a in acik])
