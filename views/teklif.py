"""Fiyat teklifi (sayfa değil): İşlem Gir > Teklif ekranı ve satışa aktarma.

Hazırlanan teklif `tkl_kalemler`dedir: {"no", "asil" (paketteki ürünün kimliği, eklenende ""),
"secenekler": [(urun_id, adet)…] (pakette "veya" olanlar), "urun_id", "varyant_id", "adet"}.
`tkl_` önekli değerler sayfa değişince korunur; düğme anahtarları `tklb_` ile başlar.
"""
from decimal import Decimal
from html import escape

import pandas as pd
import streamlit as st

from core.repo import RepoHatasi
from services import cari, fis_pdf, paket, stok, teklif
from services.ortak import IsKuraliHatasi
from utils.para import tl, tl_metin
from utils.tarih import bugun, gosterim
from views.ortak import (
    genis_dugme, islem_kutusu, kalici_temizle, kaydet, kayit_dugmesi, kayit_sonucu_goster,
    kullanici, ozet_kutusu, pdf_paylas, repo, secimi_temizle, secimli_tablo, tutar_girisi,
)
from views.paket import SAT_PAKETLER, paket_durumu

SAT_TEKLIF = "sat_teklif"      # satış formu hangi tekliften doldu: {"id", "no", "paket_id"}
OZET = "teklif_ozet"           # kaydedilen teklifin kimliği (özet sayfası)
HATA = "_teklif_hata"


def _fark_metni(fark: Decimal | None) -> str:
    if fark is None:
        return "fiyatı girilmemiş"
    return f"+{tl(fark)}" if fark > 0 else f"−{tl(-fark)}" if fark < 0 else "fark yok"


def _renkler() -> dict[str, list]:
    sonuc: dict[str, list] = {}
    for v in stok.varyant_listesi(repo(), sadece_aktif=True):
        sonuc.setdefault(v.urun_id, []).append(v)
    return sonuc


# ---------------------------------------------------------------------------
# Hazırlama
# ---------------------------------------------------------------------------
def _paketi_yukle(pid: str) -> None:
    """Paket seçilince içindekiler gelir; "veya"lı kalemde ilk seçenek durur."""
    g = st.session_state
    kalici_temizle("tkl_adet_", "tkl_veya_", "tkl_renk_")
    pk = next((p for p in paket.paketler(repo(), yalniz_aktif=True) if p.paket_id == pid), None)
    g["tkl_kalemler"] = [
        {"no": no, "asil": k[0].urun_id, "secenekler": [(u.urun_id, u.adet) for u in k],
         "urun_id": u0.urun_id, "varyant_id": "", "adet": u0.adet}
        for no, k in enumerate(pk.kalemler if pk else [])
        if (u0 := next((u for u in k if u.renkler), None))]
    g["tkl_yuklu"] = pid


def _urun_yaz(k: dict, uid: str, adet: int) -> None:
    g = st.session_state
    k["urun_id"], k["varyant_id"], k["adet"] = uid, "", adet
    for onek in ("tkl_adet_", "tkl_renk_"):
        g.pop(f"{onek}{k['no']}", None)


def _veya_secildi(k: dict) -> None:
    uid = st.session_state.get(f"tkl_veya_{k['no']}")
    if uid:
        _urun_yaz(k, uid, dict(k["secenekler"]).get(uid, k["adet"]))


def _degistir(paket_adetleri: dict[str, int]) -> None:
    g = st.session_state
    no, uid = g.get("tkl_deg_eski"), g.get("tkl_deg_yeni")
    for k in g["tkl_kalemler"]:
        if k["no"] == no and uid:
            _urun_yaz(k, uid, paket_adetleri.get(k["asil"], k["adet"]))
            g.pop(f"tkl_veya_{no}", None)
    g["tkl_deg_eski"] = g["tkl_deg_yeni"] = None


def _ekle() -> None:
    g = st.session_state
    uid, g["tkl_ekle"] = g.get("tkl_ekle"), None
    if uid and all(k["urun_id"] != uid for k in g["tkl_kalemler"]):
        no = max((k["no"] for k in g["tkl_kalemler"]), default=0) + 100
        g["tkl_kalemler"].append({"no": no, "asil": "", "secenekler": [], "urun_id": uid,
                                  "varyant_id": "", "adet": 1})


def _cikar(no: int) -> None:
    g = st.session_state
    g["tkl_kalemler"] = [k for k in g["tkl_kalemler"] if k["no"] != no]


def _temizle() -> None:
    kalici_temizle("tkl_")


def _musteri_alani() -> tuple[str, str, str]:
    """(musteri_id, ad, telefon); yeni müşteri kart açılmadan yalnızca teklife yazılır."""
    g = st.session_state
    kayitli = {c.cari_id: c for c in cari.cari_listesi(repo())
               if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id)}
    turler = ["Yeni müşteri", "Kayıtlı müşteri"]
    g.setdefault("tkl_musteri_tur", turler[0])
    tur = turler[0]
    if kayitli:
        tur = st.radio("Kime?", turler, key="tkl_musteri_tur", horizontal=True)
    if tur == turler[1]:
        g.setdefault("tkl_musteri", None)
        cid = st.selectbox("Müşteri *", list(kayitli), index=None, key="tkl_musteri",
                           placeholder="Müşteri seçin…",
                           format_func=lambda i: kayitli[i].etiket if i in kayitli else str(i))
        return cid or "", kayitli[cid].ad if cid in kayitli else "", ""
    g.setdefault("tkl_ad", "")
    g.setdefault("tkl_tel", "")
    c1, c2 = st.columns(2)
    ad = c1.text_input("Müşteri adı *", key="tkl_ad", placeholder="ör. Ayşe Yılmaz")
    tel = c2.text_input("Telefon", key="tkl_tel", placeholder="05xx xxx xx xx",
                        help="Yazarsanız teklif doğrudan onun WhatsApp sohbetine gönderilir.")
    return "", ad.strip(), tel.strip()


def _icerik_alani(pk: paket.Paket, kalemler: list[dict], renkler: dict[str, list]) -> None:
    """Koltuk/köşe ve renk seçimi, ürün değiştirme, ekleme, adet ve çıkarma."""
    g = st.session_state
    adlar = {uid: v[0].urun_ad for uid, v in renkler.items()}
    asiller = {k[0].urun_id: k[0] for k in pk.kalemler}
    kullanilan = {k["urun_id"] for k in kalemler}

    def fark(asil_id: str, uid: str, adet: int) -> Decimal | None:
        return teklif.degisim_farki(asiller[asil_id], renkler.get(uid, []), adet)

    for k in kalemler:
        sec = {u: a for u, a in k["secenekler"] if u in renkler}
        if len(sec) > 1:
            anahtar = f"tkl_veya_{k['no']}"
            idler = [*sec, *([k["urun_id"]] if k["urun_id"] not in sec else [])]
            if g.get(anahtar) not in idler:
                g[anahtar] = k["urun_id"]
            st.selectbox(
                "🔀 " + " / ".join(adlar[u] for u in sec), idler, key=anahtar,
                on_change=_veya_secildi, args=(k,),
                format_func=lambda u, k=k, sec=sec: adlar.get(u, str(u)) + (
                    f" ({_fark_metni(fark(k['asil'], u, sec.get(u, k['adet'])))})"
                    if u != k["asil"] else " (pakette)"))
        if len(renkler[k["urun_id"]]) > 1:
            rmap = {v.varyant_id: v for v in renkler[k["urun_id"]]}
            anahtar = f"tkl_renk_{k['no']}"
            if g.get(anahtar) not in rmap:
                g[anahtar] = k["varyant_id"] or None
            k["varyant_id"] = st.selectbox(
                f"🎨 {adlar[k['urun_id']]} rengi", list(rmap), index=None, key=anahtar,
                placeholder="Sonra seçilecek",
                format_func=lambda i, rmap=rmap: rmap[i].ad if i in rmap else str(i)) or ""

    with st.expander("🔁 Paketteki bir ürünü başkasıyla değiştir"):
        g.setdefault("tkl_deg_eski", None)
        g.setdefault("tkl_deg_yeni", None)
        nolar = {k["no"]: k for k in kalemler if k["asil"] in asiller}
        eski = st.selectbox("Paketteki ürün", list(nolar), index=None, key="tkl_deg_eski",
                            placeholder="Hangisi değişecek?",
                            format_func=lambda n: adlar.get(nolar[n]["urun_id"], "") if n in nolar
                            else str(n))
        yeniler = [u for u in adlar if u not in kullanilan]
        yeni = st.selectbox(
            "Yerine", yeniler, index=None, key="tkl_deg_yeni", placeholder="🔍 Ürün ara…",
            format_func=lambda u: adlar.get(u, str(u)) + (
                f" ({_fark_metni(fark(nolar[eski]['asil'], u, asiller[nolar[eski]['asil']].adet))})"
                if eski in nolar else ""))
        genis_dugme("Değiştir", key="tklb_degistir", disabled=not (eski in nolar and yeni),
                    on_click=_degistir, args=({u: a.adet for u, a in asiller.items()},))
    g.setdefault("tkl_ekle", None)
    st.selectbox("➕ Pakete ek ürün ya da hizmet", [u for u in adlar if u not in kullanilan],
                 index=None, key="tkl_ekle", placeholder="🔍 Ürün ara…", on_change=_ekle,
                 format_func=lambda u: f"{adlar[u]} (+{tl(teklif.birim_fiyat(renkler[u]))})"
                 if u in adlar else str(u))
    with st.expander(f"İçindekiler ({len(kalemler)})"):
        st.caption("Paketin kendisi değişmez. Adedi artırınca satış fiyatı eklenir; çıkarılan "
                   "ürün paketteki payı kadar düşer.")
        for k in kalemler:
            anahtar = f"tkl_adet_{k['no']}"
            g.setdefault(anahtar, int(k["adet"]))
            a1, a2, a3 = st.columns([8, 9, 3], vertical_alignment="center")
            a1.markdown(adlar[k["urun_id"]])
            with a2:
                k["adet"] = int(st.number_input(f"{adlar[k['urun_id']]} adedi", min_value=1,
                                                step=1, format="%d", key=anahtar,
                                                label_visibility="collapsed"))
            a3.button("✕", key=f"tklb_cikar_{k['no']}", help="Tekliften çıkar",
                      on_click=_cikar, args=(k["no"],))


def _yeni_teklif() -> None:
    R, K, g = repo(), kullanici(), st.session_state
    kayit_sonucu_goster("teklif")
    pmap = {p.paket_id: p for p in paket.paketler(R, yalniz_aktif=True)}
    if not pmap:
        st.info("Teklif hazır paketten yapılır. Önce Stok > Paketler'den paketi oluşturun.")
        return
    if g.get("tkl_paket") not in pmap:
        g["tkl_paket"] = next(iter(pmap)) if len(pmap) == 1 else None
    pid = st.selectbox("📦 Paket *", list(pmap), index=None, key="tkl_paket",
                       placeholder="Hazır paket seçin…",
                       format_func=lambda i: f"{pmap[i].ad} · {tl(pmap[i].fiyat)}"
                       if i in pmap else str(i))
    if not pid:
        return
    if g.get("tkl_yuklu") != pid:
        _paketi_yukle(pid)
    musteri_id, ad, tel = _musteri_alani()

    renkler = _renkler()
    kalemler = g["tkl_kalemler"] = [k for k in g["tkl_kalemler"] if k["urun_id"] in renkler]
    st.markdown("**Müşteriye göre ayarla**")
    fiyat_yeri = st.empty()     # fark, seçim yapılır yapılmaz en üstte görünsün
    _icerik_alani(pmap[pid], kalemler, renkler)

    st.markdown("**Kapsam ve teslim**")
    k1, k2 = st.columns(2)
    secenek = {"DAHIL": "Dahil", "HARIC": "Hariç"}
    for anahtar in ("tkl_nakliye", "tkl_montaj"):
        g.setdefault(anahtar, "DAHIL")
    nakliye = k1.radio("🚚 Nakliye", list(secenek), key="tkl_nakliye", horizontal=True,
                       format_func=secenek.get)
    montaj = k2.radio("🔧 Montaj", list(secenek), key="tkl_montaj", horizontal=True,
                      format_func=secenek.get)
    g.setdefault("tkl_daire", "")
    g.setdefault("tkl_teslim", None)
    g.setdefault("tkl_gun", teklif.GECERLILIK_GUN)
    if g["tkl_teslim"] and g["tkl_teslim"] < bugun():   # gece açık kalan ekran
        g["tkl_teslim"] = None
    daire = st.text_input("Daire", key="tkl_daire", placeholder="ör. Park Evleri B Blok No:12")
    t1, t2 = st.columns(2)
    teslim = t1.date_input("Tahmini teslim tarihi", value=None, key="tkl_teslim",
                           min_value=bugun(), format="DD.MM.YYYY",
                           help="Boş bırakırsanız \"Birlikte belirlenecek\" yazar.")
    gun = t2.number_input("Kaç gün geçerli?", min_value=1, max_value=365, step=1, key="tkl_gun")
    with st.expander("🤝 Pazarlık ve not (isteğe bağlı)",
                     expanded=bool(g.get("tkl_son_fiyat") or g.get("tkl_not"))):
        son = tutar_girisi("Son fiyat", key="tkl_son_fiyat",
                           yardim="Yazarsanız teklifte bu fiyat görünür, aradaki fark "
                                  "\"İndirim\" olarak yazar. Boşsa hesaplanan fiyat geçerlidir.")
        g.setdefault("tkl_not", "")
        notlar = st.text_input("Teklifte yazacak not", key="tkl_not", max_chars=300,
                               placeholder="ör. Perde ölçüsü yerinde alınacaktır.")

    girdi = [{x: k[x] for x in ("urun_id", "varyant_id", "adet", "asil")} for k in kalemler]
    hesap = None
    try:
        hesap = teklif.hesapla(R, pid, girdi, son or None)
    except IsKuraliHatasi as e:
        st.error(str(e))
    if hesap:
        def kutu(anahtar):
            ozet_kutusu([("Paket fiyatı", tl(hesap.paket.fiyat))]
                        + [(escape(a), f"{'+' if f > 0 else '−'}{tl(abs(f))}")
                           for a, f in hesap.farklar],
                        ("Teklif fiyatı", tl(hesap.toplam)), anahtar)
        with fiyat_yeri.container():
            kutu("ozet_teklif")
            for u in hesap.uyarilar:
                st.warning(u)

    def yaz(kimlik):
        return teklif.teklif_kaydet(
            R, K, paket_id=pid, kalemler=girdi, musteri_ad=ad, telefon=tel,
            musteri_id=musteri_id, daire=daire, teslim_tarihi=teslim, gecerlilik_gun=gun,
            nakliye=nakliye, montaj=montaj, notlar=notlar, son_fiyat=son or None,
            teklif_id=kimlik)

    def basari(tid):
        g[OZET] = tid
        return "Teklif kaydedildi."

    def sorgu(kimlik):
        if not any(t.teklif_id == kimlik for t in teklif.teklifler(R)):
            return None
        g[OZET] = kimlik
        return "Teklif kaydedilmiş."

    st.caption("Teklif stoktan düşmez, müşterinin hesabına borç yazmaz.")
    with st.container(key="alt_cubuk_teklif"):
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown(":gray[Teklif fiyatı]  \n" + f"**{tl(hesap.toplam) if hesap else '—'}**")
        with c2:
            kayit_dugmesi("teklif", "✔ Teklifi hazırla", yaz, tur="teklif",
                          hazir=bool(hesap and ad), basari=basari, temizle=_temizle,
                          durum_sorgu=sorgu)


# ---------------------------------------------------------------------------
# Kayıtlı teklif: PDF, satışa aktarma, kapatma
# ---------------------------------------------------------------------------
def _satisa_aktar(teklif_id: str) -> None:
    """Müşteri onayladı: aynı kalemler satış formuna yazılır (satış orada kaydedilir)."""
    R, g = repo(), st.session_state
    try:
        t = teklif.bul(R, teklif_id)
        pk = next((p for p in paket.paketler(R, yalniz_aktif=True) if p.paket_id == t.paket_id),
                  None)
        if pk is None:
            raise IsKuraliHatasi(f"{t.paket_ad} paketi satışta değil. Stok > Paketler'den "
                                 "aktifleştirin ya da yeni teklif hazırlayın.")
        cid = teklif.musteriyi_hazirla(R, kullanici(), teklif_id)
    except (IsKuraliHatasi, RepoHatasi) as e:
        g[HATA] = str(e)
        return
    g["sepet_satis"] = []
    kalici_temizle("sat_")
    g[SAT_PAKETLER] = [paket_durumu(pk, t.toplam, [(k.urun_id, k.varyant_id, k.adet, k.ad)
                                                   for k in t.kalemler if k.adet])]
    g[f"sat_pkadet_{pk.paket_id}"] = 1
    g[f"sat_pkfiyat_{pk.paket_id}"] = tl_metin(t.toplam)
    g["sat_musteri_secili"] = cid
    g["sat_daire"], g["sat_teslim"] = t.daire, t.teslim_tarihi
    g["sat_aciklama"] = " · ".join(
        [f"Teklif {t.no}"] + [f"{a}: {d.lower()}" for a, d in t.kapsam] + ([t.notlar] if t.notlar
                                                                            else []))
    g[SAT_TEKLIF] = {"id": t.teklif_id, "no": t.no, "paket_id": pk.paket_id}
    g["islem_secim"], g["fatura_tur"] = "📄 Fatura", "Satış"
    g.pop("satis_ozet", None)
    g.pop(OZET, None)
    secimi_temizle()


def satis_teklifi() -> str:
    """Satış ekranında: form bir tekliften dolduysa bilgi satırı; bağlanacak teklifin kimliği."""
    g = st.session_state
    t = g.get(SAT_TEKLIF)
    if not t:
        return ""
    if not any(p["paket_id"] == t["paket_id"] for p in g.get(SAT_PAKETLER, [])):
        g.pop(SAT_TEKLIF)       # paket sepetten çıkarıldı: bu artık o teklifin satışı değil
        return ""
    st.info(f"**{t['no']}** teklifinden aktarıldı. Kontrol edip kaydedin; kaydedince teklif "
            "\"Satışa döndü\" olur.", icon="📋")
    return t["id"]


def _teklif_islemleri(t: teklif.Teklif, onek: str) -> None:
    R, K, g = repo(), kullanici(), st.session_state
    if g.get(HATA):
        st.error(g.pop(HATA))
    st.markdown(f"**{t.no}** · {escape(t.musteri_ad)} · {escape(t.paket_ad)}  \n"
                f":gray[{gosterim(t.gecerlilik)} tarihine kadar geçerli · "
                f"{teklif.DURUM_AD[t.durum]}]")
    ozet_kutusu([("Paket fiyatı", tl(t.paket_fiyat))]
                + [(escape(a), f"{'+' if f > 0 else '−'}{tl(abs(f))}") for a, f in t.farklar],
                ("Teklif fiyatı", tl(t.toplam)), f"ozet_teklif_{onek}")
    pdf_paylas(fis_pdf.teklif_pdf(t), fis_pdf.teklif_pdf_adi(t), f"{onek}_teklif_pdf",
               telefon=t.telefon, etiket="📲 Teklifi WhatsApp'tan gönder")
    if t.acik:
        if g.get("sepet_satis") or g.get(SAT_PAKETLER):
            st.warning("Satış ekranında kaydedilmemiş ürünler var; aktarınca onların yerine "
                       "bu teklif gelir.")
        genis_dugme("✔ Müşteri onayladı, satışa aktar", key=f"tklb_aktar_{onek}", type="primary",
                    on_click=_satisa_aktar, args=(t.teklif_id,))
        if genis_dugme("✖ Müşteri vazgeçti, kapat", key=f"tklb_kapat_{onek}"):
            kaydet("teklif_durum", lambda: teklif.durum_yaz(R, K, t.teklif_id, kapat=True),
                   basari=f"{t.no} kapatıldı.")
    elif t.durum == "KAPALI":
        if genis_dugme("↩️ Yeniden aç", key=f"tklb_ac_{onek}"):
            kaydet("teklif_durum", lambda: teklif.durum_yaz(R, K, t.teklif_id, kapat=False),
                   basari=f"{t.no} yeniden açıldı.")


def _teklif_listesi(liste: list[teklif.Teklif]) -> None:
    if not liste:
        st.info("Henüz teklif yok.")
        return
    secili = secimli_tablo(pd.DataFrame([{
        "No": t.no, "Müşteri": t.musteri_ad, "Fiyat": tl(t.toplam),
        "Durum": teklif.DURUM_AD[t.durum], "Tarih": gosterim(t.tarih),
        "Geçerlilik": gosterim(t.gecerlilik), "Paket": t.paket_ad} for t in liste]),
        "teklifler", tek=True)
    if secili:
        t = liste[secili[0]]
        with islem_kutusu("teklifler", f"**{escape(t.musteri_ad)}**"):
            _teklif_islemleri(t, "liste")


def teklif_ekrani() -> None:
    g = st.session_state
    liste = teklif.teklifler(repo())
    if g.get(OZET):
        t = next((t for t in liste if t.teklif_id == g[OZET]), None)
        if t:
            st.success("Teklif hazır.", icon="✅")
            _teklif_islemleri(t, "ozet")
            genis_dugme("➕ Yeni teklif", key="tklb_yeni", on_click=lambda: g.pop(OZET, None))
            return
        g.pop(OZET)
    bekleyen = sum(t.durum == "BEKLIYOR" for t in liste)
    yer = {"yeni": "➕ Yeni teklif", "liste": f"📋 Teklifler ({bekleyen} bekliyor)"}
    g.setdefault("teklif_yer", "yeni")
    sec = st.segmented_control("Teklif", list(yer), key="teklif_yer", format_func=yer.get,
                               label_visibility="collapsed", width="stretch",
                               on_change=secimi_temizle) or "yeni"
    if sec == "liste":
        _teklif_listesi(liste)
    else:
        _yeni_teklif()
