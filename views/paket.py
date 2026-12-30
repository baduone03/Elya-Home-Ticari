"""Hazır paket (sayfa değil): Stok > Paketler sekmesi ve satıştaki paket kartı."""
from decimal import Decimal

import streamlit as st

from services import ayarlar, paket, satis, stok
from services.ortak import SatirGirdisi
from utils.para import tl, tl_metin
from views.ortak import kalici_temizle, kaydet, kullanici, repo, tutar_girisi

# ---------------------------------------------------------------------------
# Satış: paket seçilince tek kart olur; içindekiler kartta değiştirilir.
# Satıştaki paketler `sat_paketler` listesindedir: {"paket_id", "ad", "adet", "fiyat",
# "kalemler": [{"no", "ad", "adet", "secenekler": [varyant_id…], "varyant_id" | None}]}
# ---------------------------------------------------------------------------
SAT_PAKETLER = "sat_paketler"
SAT_PAKET_SEC = "sat_paket_sec"


def paket_var_mi() -> bool:
    return bool(paket.paketler(repo(), yalniz_aktif=True))


def _kalem(no: int, ad: str, adet: int, varyantlar: list) -> dict:
    idler = [v.varyant_id for v in varyantlar]
    return {"no": no, "ad": ad, "adet": adet, "secenekler": idler,
            "varyant_id": idler[0] if len(idler) == 1 else None}


def paket_durumu(pk: paket.Paket, fiyat: Decimal,
                 kalemler: list[tuple[str, str, int, str]]) -> dict:
    """Tekliften aktarılan paketin satış kartı. kalemler: (urun_id, varyant_id, adet, ad);
    rengi teklifte seçilmemiş ürünün rengi kartta sorulur."""
    renkler: dict[str, list] = {}
    for v in stok.varyant_listesi(repo(), sadece_aktif=True):
        renkler.setdefault(v.urun_id, []).append(v)
    kart, eksik = [], []
    for no, (uid, vid, adet, ad) in enumerate(kalemler):
        if uid not in renkler:
            eksik.append(ad)
            continue
        k = _kalem(no, renkler[uid][0].urun_ad, adet, renkler[uid])
        if vid in k["secenekler"]:
            k["varyant_id"] = vid
        kart.append(k)
    return {"paket_id": pk.paket_id, "ad": pk.ad, "adet": 1, "fiyat": str(fiyat),
            "kalemler": kart, "eksik": eksik}


def _pakete_ekle() -> None:
    """Paket kutusundan seçim: kart açılır; aynı paket yeniden seçilirse adedi artar."""
    g = st.session_state
    pid, g[SAT_PAKET_SEC] = g.get(SAT_PAKET_SEC), None
    pk = next((p for p in paket.paketler(repo(), yalniz_aktif=True) if p.paket_id == pid), None)
    if pk is None:
        return
    secili = g.setdefault(SAT_PAKETLER, [])
    adet_key = f"sat_pkadet_{pid}"
    for s in secili:
        if s["paket_id"] == pid:
            s["adet"] = int(g.get(adet_key, s["adet"]) or 1) + 1
            g[adet_key] = s["adet"]
            return
    kalemler, eksik = [], []
    for no, k in enumerate(pk.kalemler):
        renkler = [v for u in k for v in u.renkler]
        ad = " / ".join(u.ad for u in k)
        if not renkler:
            eksik.append(ad)
            continue
        # Seçeneklerin adedi farklı olabilir (3'lü koltuk 1, tekli koltuk 2)
        kalemler.append(_kalem(no, ad, k[0].adet, renkler)
                        | {"adetler": {v.varyant_id: u.adet for u in k for v in u.renkler}})
    secili.append({"paket_id": pid, "ad": pk.ad, "adet": 1, "fiyat": str(pk.fiyat),
                   "kalemler": kalemler, "eksik": eksik})
    g[adet_key] = 1
    g[f"sat_pkfiyat_{pid}"] = tl_metin(pk.fiyat)


def _paketi_cikar(pid: str) -> None:
    g = st.session_state
    g[SAT_PAKETLER] = [s for s in g.get(SAT_PAKETLER, []) if s["paket_id"] != pid]
    for k in [k for k in g if isinstance(k, str) and k.startswith("sat_pk") and pid in k]:
        del g[k]


def _kalemi_cikar(s: dict, no: int) -> None:
    for onek in ("sat_pkk_", "sat_pksec_"):
        st.session_state.pop(f"{onek}{s['paket_id']}_{no}", None)
    s["kalemler"] = [k for k in s["kalemler"] if k["no"] != no]


def _kaleme_ekle(s: dict, key: str) -> None:
    """Paketin içine ürün/hizmet ekler (fiyat değişmez); zaten varsa adedi artar."""
    g = st.session_state
    uid, g[key] = g.get(key), None
    renkler = [v for v in stok.varyant_listesi(repo(), sadece_aktif=True) if v.urun_id == uid]
    if not renkler:
        return
    idler = {v.varyant_id for v in renkler}
    for k in s["kalemler"]:
        if set(k["secenekler"]) == idler:
            akey = f"sat_pkk_{s['paket_id']}_{k['no']}"
            k["adet"] = int(g.get(akey, k["adet"]) or 1) + 1
            g[akey] = k["adet"]
            return
    no = max((k["no"] for k in s["kalemler"]), default=0) + 100
    s["kalemler"].append(_kalem(no, renkler[0].urun_ad, 1, renkler))


def paket_sepeti() -> list[dict]:
    """Satış ekranında "Paket ekle" kutusu ve seçilen paketlerin kartları."""
    g = st.session_state
    pmap = {p.paket_id: p for p in paket.paketler(repo(), yalniz_aktif=True)}
    # Satış sürerken silinen / pasifleştirilen paket karttan kalkar
    secili = g[SAT_PAKETLER] = [s for s in g.get(SAT_PAKETLER, []) if s["paket_id"] in pmap]
    if not pmap:
        return []
    g.setdefault(SAT_PAKET_SEC, None)
    st.selectbox("📦 Paket ekle", list(pmap), index=None, key=SAT_PAKET_SEC,
                 placeholder="Hazır paket seçin…", on_change=_pakete_ekle,
                 format_func=lambda i: f"{pmap[i].ad} · {tl(pmap[i].fiyat)}" if i in pmap else i)
    vmap = {v.varyant_id: v for v in stok.varyant_listesi(repo())}
    for s in secili:
        _paket_karti(s, vmap)
    return secili


def _paket_karti(s: dict, vmap: dict) -> None:
    g, pid = st.session_state, s["paket_id"]
    adet_key, fiyat_key = f"sat_pkadet_{pid}", f"sat_pkfiyat_{pid}"
    g.setdefault(adet_key, s["adet"])
    g.setdefault(fiyat_key, tl_metin(Decimal(s["fiyat"])))
    s["kalemler"] = [k for k in s["kalemler"]
                     if any(i in vmap and vmap[i].aktif for i in k["secenekler"])]
    with st.container(border=True, key=f"skart_paket_{pid}"):
        c1, c2 = st.columns([6, 1], vertical_alignment="top")
        ust = c1.empty()
        c2.button("✕", key=f"sil_paket_{pid}", help="Paketi çıkar", on_click=_paketi_cikar,
                  args=(pid,))
        d1, d2 = st.columns(2, vertical_alignment="center")
        with d1:
            s["adet"] = int(st.number_input("Paket adedi", min_value=1, step=1, format="%d",
                                            key=adet_key, label_visibility="collapsed"))
        with d2:
            fiyat = tutar_girisi(f"{s['ad']} fiyatı", key=fiyat_key, gizli_etiket=True)
        s["fiyat"] = str(fiyat)
        ust.markdown(f"**📦 {s['ad']}**  \n:gray[Paket · {len(s['kalemler'])} kalem] · "
                     f"**{tl(fiyat * s['adet'])}**")
        if s.get("eksik"):
            st.warning("Şu an satışta olmadığı için pakete girmedi: " + ", ".join(s["eksik"]))

        # "Koltuk veya köşe" ve renk seçimleri kartta açık durur: seçilmeden kaydedilmez
        for k in s["kalemler"]:
            if len(k["secenekler"]) < 2:
                continue
            skey = f"sat_pksec_{pid}_{k['no']}"
            idler = [i for i in k["secenekler"] if i in vmap and vmap[i].aktif]
            if g.get(skey) not in idler:
                g[skey] = k["varyant_id"] if k["varyant_id"] in idler else None
            onceki = k["varyant_id"]
            k["varyant_id"] = st.selectbox(
                f"{k['ad']} *", idler, index=None, key=skey, placeholder="Hangisi? Seçin…",
                format_func=lambda i: vmap[i].etiket if i in vmap else str(i))
            if k["varyant_id"] != onceki and k["varyant_id"] in k.get("adetler", {}):
                k["adet"] = k["adetler"][k["varyant_id"]]
                g.pop(f"sat_pkk_{pid}_{k['no']}", None)

        with st.expander(f"İçindekiler ({len(s['kalemler'])})"):
            st.caption("Yalnızca bu satış için değişir. Fiyat kendiliğinden değişmez; gerekirse "
                       "yukarıdan siz düzeltin.")
            for k in s["kalemler"]:
                akey = f"sat_pkk_{pid}_{k['no']}"
                g.setdefault(akey, int(k["adet"]))
                a1, a2, a3 = st.columns([8, 9, 3], vertical_alignment="center")
                v = vmap.get(k["varyant_id"])
                a1.markdown(v.ad if v else f"{k['ad']} :orange[(seçilmedi)]")
                with a2:
                    k["adet"] = int(st.number_input(f"{k['ad']} adedi", min_value=1, step=1,
                                                    format="%d", key=akey,
                                                    label_visibility="collapsed"))
                a3.button("✕", key=f"sil_pkk_{pid}_{k['no']}", help="Paketten çıkar",
                          on_click=_kalemi_cikar, args=(s, k["no"]))
            ekle_key = f"sat_pkekle_{pid}"
            urunler = {v.urun_id: v.urun_ad for v in vmap.values() if v.aktif}
            g.setdefault(ekle_key, None)
            st.selectbox("Pakete ekle", list(urunler), index=None, key=ekle_key,
                         placeholder="Ürün ya da hizmet…", on_change=_kaleme_ekle,
                         args=(s, ekle_key), format_func=lambda i: urunler.get(i, str(i)))


def paket_hazir(paketler: list[dict]) -> bool:
    """Her pakette fiyat, en az bir ürün ve tüm seçimler (renk, koltuk/köşe) var mı?"""
    return all(Decimal(s["fiyat"]) > 0 and s["kalemler"]
               and all(k["varyant_id"] for k in s["kalemler"]) for s in paketler)


def paket_toplami(paketler: list[dict]) -> Decimal:
    return sum((Decimal(s["fiyat"]) * s["adet"] for s in paketler), Decimal(0))


def eksik_urunler(paketler: list[dict], satirlar: list[dict]) -> None:
    """Paketlerle birlikte satışta depoda yetmeyen ürünler: tek kutuda, alınacak adetle."""
    if not paketler:
        return    # tek ürünlerin uyarısı kendi kartında
    girdi = [SatirGirdisi(k["varyant_id"], k["adet"] * s["adet"], Decimal(0))
             for s in paketler for k in s["kalemler"] if k["varyant_id"]]
    girdi += [SatirGirdisi(s["varyant_id"], int(s["adet"]), Decimal(0)) for s in satirlar]
    eksik = satis.stok_eksikleri(repo(), girdi)
    if not eksik:
        return
    liste = "\n".join(f"- {v.ad}: **{n - max(v.stok, 0)} adet**" for v, n in eksik)
    if ayarlar.oku(repo()).eksi_stok_izni:
        st.info(f"**Alınacaklar** (depoda yok, stok eksiye düşer)\n{liste}")
    else:
        st.warning(f"**Depoda eksik**\n{liste}\n\nÖnce alışını girin ya da Ayarlar > Genel'den "
                   "eksi stoğa izin verin; yoksa satış kaydedilmez.")


# ---------------------------------------------------------------------------
# Stok > Paketler: tanımlama ve düzenleme
# Düzenlenen paket `pk_kalemler`dedir: [[{"urun_id", "adet"}, …], …] (iç liste: "veya").
# `pk_` önekli değerler sayfa değişince korunur; bu yüzden düğme anahtarları `pkb_` ile başlar.
# ---------------------------------------------------------------------------
YENI = "YENI"


def _yukle(p: paket.Paket | None) -> None:
    g = st.session_state
    kalici_temizle("pk_ad_", "pk_fiyat_", "pk_adet_", "pk_ekle_", "pk_veya_")
    v = g["pk_surum"] = g.get("pk_surum", 0) + 1
    g["pk_kalemler"] = [[{"urun_id": u.urun_id, "adet": u.adet} for u in k]
                        for k in (p.kalemler if p else [])]
    g[f"pk_ad_{v}"] = p.ad if p else ""
    g[f"pk_fiyat_{v}"] = tl_metin(p.fiyat) if p else ""


def _tanima_ekle(key: str) -> None:
    g = st.session_state
    uid, g[key] = g.get(key), None
    if uid and not any(u["urun_id"] == uid for k in g["pk_kalemler"] for u in k):
        g["pk_kalemler"].append([{"urun_id": uid, "adet": 1}])


def _tanimdan_cikar(uid: str) -> None:
    g = st.session_state
    g.pop(f"pk_adet_{g['pk_surum']}_{uid}", None)
    g["pk_kalemler"] = [k2 for k in g["pk_kalemler"]
                        if (k2 := [u for u in k if u["urun_id"] != uid])]


def paket_sekmesi() -> None:
    R, K, g = repo(), kullanici(), st.session_state
    liste = {p.paket_id: p for p in paket.paketler(R)}
    varyantlar = [v for v in stok.varyant_listesi(R) if not v.silindi]
    if not varyantlar:
        st.info("Önce 'Yeni ürün' sekmesinden ürünleri ve hizmetleri ekleyin; paketi onlardan "
                "oluşturursunuz.")
        return
    if sonraki := g.pop("_pk_sonraki", None):   # yeni kaydedilen paket seçili gelir
        g["pk_sec"] = sonraki
    if g.get("pk_sec") not in (*liste, YENI):
        g["pk_sec"] = next(iter(liste), YENI)
    sec = st.selectbox(
        "Paket", [*liste, YENI], key="pk_sec",
        format_func=lambda i: "➕ Yeni paket" if i == YENI or i not in liste else
        f"{liste[i].ad} · {tl(liste[i].fiyat)}" + ("" if liste[i].aktif else " (pasif)"))
    p = liste.get(sec)
    if g.get("pk_yuklu") != sec:
        _yukle(p)
        g["pk_yuklu"] = sec
    v = g["pk_surum"]
    ad = st.text_input("Paket adı *", key=f"pk_ad_{v}", placeholder="ör. 1+1 Daire Paketi")
    fiyat = tutar_girisi("Paket fiyatı *", key=f"pk_fiyat_{v}")

    adlar = {x.urun_id: x.urun_ad + (" (hizmet)" if x.hizmet else "") for x in varyantlar}
    kalemler = g["pk_kalemler"] = [k2 for k in g["pk_kalemler"]
                                   if (k2 := [u for u in k if u["urun_id"] in adlar])]
    icinde = {u["urun_id"] for k in kalemler for u in k}
    disarida = [i for i in adlar if i not in icinde]
    st.markdown(f"**İçindekiler** :gray[({len(kalemler)} kalem)]")
    ekle_key = f"pk_ekle_{v}"
    g.setdefault(ekle_key, None)
    st.selectbox("Ürün ya da hizmet ekle", disarida, index=None, key=ekle_key,
                 placeholder="🔍 Ara ve dokun…", format_func=lambda i: adlar.get(i, str(i)),
                 on_change=_tanima_ekle, args=(ekle_key,))
    for k in kalemler:
        for n, u in enumerate(k):
            uid = u["urun_id"]
            with st.container(key=f"yurenk_pk_{v}_{uid}"):
                a1, a2, a3 = st.columns([4, 4, 1], vertical_alignment="center")
                a1.markdown((":orange[**veya**] " if n else "") + adlar[uid])
                akey = f"pk_adet_{v}_{uid}"
                g.setdefault(akey, int(u["adet"]))
                with a2:
                    u["adet"] = int(st.number_input(f"{adlar[uid]} adedi", min_value=1, step=1,
                                                    format="%d", key=akey,
                                                    label_visibility="collapsed"))
                a3.button("✕", key=f"pkb_cikar_{v}_{uid}", help="Paketten çıkar",
                          on_click=_tanimdan_cikar, args=(uid,))
    if kalemler and disarida:
        with st.expander("🔀 \"Veya\" seçeneği ekle"):
            st.caption("Müşterinin iki üründen birini seçtiği kalem (ör. 3+1 koltuk veya köşe). "
                       "Hangisi olduğu satışta sorulur. Renkler için gerekmez; renk zaten sorulur.")
            asil = st.selectbox("Paketteki ürün", [k[0]["urun_id"] for k in kalemler], index=None,
                                key=f"pk_veya_asil_{v}", format_func=lambda i: adlar.get(i, str(i)),
                                placeholder="Seçin…")
            diger = st.selectbox("Yerine seçilebilen", disarida, index=None,
                                 key=f"pk_veya_diger_{v}", format_func=lambda i: adlar.get(i, str(i)),
                                 placeholder="Seçin…")

            def _veya():
                for k in g["pk_kalemler"]:
                    if k[0]["urun_id"] == asil:
                        k.append({"urun_id": diger, "adet": 1})
                g[f"pk_veya_asil_{v}"] = g[f"pk_veya_diger_{v}"] = None
            st.button("➕ Seçeneği ekle", key=f"pkb_veya_{v}", on_click=_veya,
                      disabled=not (asil and diger))

    if kalemler:
        renk = {}
        for x in varyantlar:
            if x.aktif:
                renk.setdefault(x.urun_id, []).append(x)
        taslak = paket.Paket("", ad, fiyat, "", True, [
            [paket.PaketUrunu(u["urun_id"], adlar[u["urun_id"]], u["adet"],
                              renk.get(u["urun_id"], [])) for u in k] for k in kalemler])
        hazir, biten = taslak.hazir_adet()
        kar = fiyat - taslak.maliyet
        with st.container(border=True, key="ozet_paket"):
            st.markdown(
                f"Maliyeti: **{tl(taslak.maliyet)}**  \n"
                f"Tek tek satılsa: **{tl(taslak.ayri_satis)}**"
                + (f"  \nPakette kâr: **{':red' if kar < 0 else ':green'}[{tl(kar)}]**"
                   if fiyat > 0 else "")
                + (f"  \nDepodan çıkacak paket: **{hazir}** :gray[(ilk biten: {biten})]"
                   if biten else ""))
        fiyatsiz = [u.ad for k in taslak.kalemler for u in k if not u.maliyet]
        if fiyatsiz:
            st.caption("Alış fiyatı / maliyeti girilmemiş, kâra 0 olarak girdi: "
                       + ", ".join(fiyatsiz))

    def _kaydet():
        pid = paket.paket_kaydet(R, K, ad=ad, fiyat=fiyat, kalemler=kalemler,
                                 paket_id=p.paket_id if p else None)
        g["pk_yuklu"] = None
        g["_pk_sonraki"] = pid
    if st.button("Paketi kaydet", type="primary", key=f"pkb_kaydet_{v}", width="stretch",
                 disabled=not (kalemler and fiyat > 0 and ad.strip())):
        kaydet("paket", _kaydet, basari=f"Paket kaydedildi: {ad.strip()}")
    if p is None:
        return
    b1, b2 = st.columns(2)
    if b1.button("⏸ Pasifleştir" if p.aktif else "▶ Aktifleştir", key=f"pkb_aktif_{sec}",
                 width="stretch", help="Pasif paket satışta görünmez. Kayıt silinmez."):
        kaydet("paket", lambda: paket.paket_aktiflik(R, K, sec, not p.aktif),
               basari=f"{p.ad} {'pasifleştirildi' if p.aktif else 'aktifleştirildi'}.")
    with b2.popover("🗑 Paketi sil", width="stretch"):
        st.markdown(f"**{p.ad}** silinsin mi?")
        st.caption("Satışta ve bu listede görünmez. İçindeki ürünler ve eski satışlar, fişler "
                   "değişmez. Geri getirilemez.")
        if st.button("Evet, sil", type="primary", key=f"pkb_sil_{sec}"):
            kaydet("paket", lambda: paket.paket_sil(R, K, sec), basari=f"Paket silindi: {p.ad}")
