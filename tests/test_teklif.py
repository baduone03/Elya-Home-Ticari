"""Teklif: fiyat farkları, hareket yazmama, tek sayfa PDF, satışa aktarma."""
import re
from datetime import timedelta
from decimal import Decimal as D

import pytest

from core import schema
from services import cari, dokum, fis_pdf, iptal, paket, satis, stok, teklif
from services.ortak import IsKuraliHatasi
from tests.test_arayuz import _dugme, _hatasiz, at  # noqa: F401
from tests.test_paket import _uid, _urun, ev  # noqa: F401
from tests.yardimci import K, musteri
from utils.tarih import bugun


def _kalemler(u, **degis):
    """Paketin asıl kalemleri; degis: {"koltuk": {...}} günceller, None çıkarır."""
    sonuc = []
    for ad, adet in (("dolap", 1), ("sandalye", 2), ("koltuk", 1), ("temizlik", 1)):
        d = degis.get(ad, {})
        if d is not None:
            sonuc.append({"urun_id": u[ad], "varyant_id": "", "adet": adet, "asil": u[ad], **d})
    return sonuc


def _kaydet(repo, u, pid, **kw):
    kw = {"musteri_ad": "Ayşe Örnek", "kalemler": _kalemler(u), **kw}
    return teklif.teklif_kaydet(repo, K, paket_id=pid, **kw)


def _sat(repo, v, pid, m, tid, fiyat=39000):
    return satis.acik_hesap_satis(
        repo, K, satirlar=[], cari_id=m, vade=bugun() + timedelta(days=7), teklif_id=tid,
        paketler=[{"paket_id": pid, "adet": 1, "fiyat": fiyat, "kalemler": [
            {"varyant_id": v["dolap"], "adet": 1}, {"varyant_id": v["sandalye"], "adet": 2},
            {"varyant_id": v["kose"], "adet": 1}, {"varyant_id": v["temizlik"], "adet": 1}]}])


def test_fiyat_farklari(repo, ev):  # noqa: F811
    v, u, pid = ev
    h = teklif.hesapla(repo, pid, _kalemler(u))
    assert h.toplam == 40000 and not h.farklar                       # değişiklik yok
    h = teklif.hesapla(repo, pid, _kalemler(u, koltuk={"urun_id": u["kose"]}))
    assert h.toplam == 39000                                          # 20.000 − 21.000
    assert h.farklar == [("Köşe Koltuk (3+1 Koltuk yerine)", D("-1000.00"))]
    assert teklif.hesapla(repo, pid, _kalemler(u, sandalye={"adet": 4})).toplam == 42200
    ek = _uid(repo, _urun(repo, "Berjer", 3000, 6000, 1))
    h = teklif.hesapla(repo, pid, _kalemler(u) + [
        {"urun_id": ek, "varyant_id": "", "adet": 2, "asil": ""}])
    assert h.toplam == 52000 and h.farklar == [("Berjer (ek)", D(12000))]


def test_cikarilan_urun_paketteki_payi_kadar_duser(repo, ev):  # noqa: F811
    _, u, pid = ev
    # Ağırlıklar: 16.000 + 2×1.100 + 21.000 + 1.500 (hizmetin maliyeti) = 40.700
    h = teklif.hesapla(repo, pid, _kalemler(u, sandalye=None))
    pay = (D(40000) * 1100 / 40700).quantize(D("0.01"))
    assert h.toplam == 40000 - 2 * pay and h.farklar == [("Sandalye çıkarıldı", -2 * pay)]
    assert teklif.hesapla(repo, pid, _kalemler(u, sandalye={"adet": 1})).toplam == 40000 - pay


def test_son_fiyat_indirim_olarak_yazar(repo, ev):  # noqa: F811
    _, u, pid = ev
    h = teklif.hesapla(repo, pid, _kalemler(u, koltuk={"urun_id": u["kose"]}), 38500)
    assert h.toplam == 38500 and h.farklar[-1] == ("İndirim", D(-500))
    assert h.paket.fiyat + sum(f for _, f in h.farklar) == h.toplam


def test_fiyatsiz_urun_uyarir(repo, ev):  # noqa: F811
    _, u, pid = ev
    yeni = _uid(repo, _urun(repo, "Fiyatsız Koltuk", 0, 0, 1))
    h = teklif.hesapla(repo, pid, _kalemler(u, koltuk={"urun_id": yeni}))
    assert h.toplam == 40000 and "satış fiyatı girilmemiş" in h.uyarilar[0]


def test_gecersiz_girisler(repo, ev):  # noqa: F811
    _, u, pid = ev
    for kw in ({"musteri_ad": " "}, {"kalemler": []}, {"nakliye": "BELKI"}, {"telefon": "123"},
               {"gecerlilik_gun": 0}, {"teslim_tarihi": bugun() - timedelta(days=1)},
               {"musteri_id": "CAR-YOK"}, {"son_fiyat": -5},
               {"kalemler": _kalemler(u) + _kalemler(u)[:1]}):
        with pytest.raises(IsKuraliHatasi):
            _kaydet(repo, u, pid, **kw)
    assert not repo.read(schema.TEKLIFLER)


def test_teklif_hareket_yazmaz_ve_gizlilik(repo, ev):  # noqa: F811
    _, u, pid = ev
    once = {s: len(repo.read(s)) for s in schema.SEKMELER}
    tid = _kaydet(repo, u, pid, telefon="0555 000 00 09", daire="Gizli Evler B-12",
                  kalemler=_kalemler(u, sandalye=None), teklif_id="TKL-DENEME")
    assert _kaydet(repo, u, pid, teklif_id="TKL-DENEME") == tid       # yeniden deneme yazmaz
    fark = {s for s in schema.SEKMELER if len(repo.read(s)) != once[s]}
    assert fark == {schema.TEKLIFLER, schema.TEKLIF_KALEMLERI, schema.LOG}
    assert len(repo.read(schema.TEKLIFLER)) == 1
    log = repo.read(schema.LOG)[-1]
    assert not any(x in str(log) for x in ("Ayşe", "Gizli", "0555", "05550000009"))
    t = teklif.bul(repo, tid)
    assert (t.no, t.durum, t.toplam) == ("T-0001", "BEKLIYOR",
                                         teklif.hesapla(repo, pid, _kalemler(u, sandalye=None)).toplam)
    assert "Sandalye" not in " ".join(t.icerik) and t.farklar[0][0] == "Sandalye çıkarıldı"


def test_teklif_sonradan_degismez(repo, ev):  # noqa: F811
    v, u, pid = ev
    tid = _kaydet(repo, u, pid)
    paket.paket_kaydet(repo, K, paket_id=pid, ad="Gold", fiyat=50000,
                       kalemler=[[{"urun_id": u["dolap"], "adet": 1}]])
    stok.kalem_sil(repo, K, v["sandalye"])
    t = teklif.bul(repo, tid)
    assert t.toplam == t.paket_fiyat == 40000 and "2 × Sandalye" in t.icerik


def test_sure_kapatma_ve_acma(repo, ev):  # noqa: F811
    _, u, pid = ev
    tid = _kaydet(repo, u, pid, gecerlilik_gun=5)
    assert teklif.teklifler(repo, bugun() + timedelta(days=5))[0].durum == "BEKLIYOR"
    assert teklif.teklifler(repo, bugun() + timedelta(days=6))[0].durum == "GECTI"
    teklif.durum_yaz(repo, K, tid, kapat=True)
    assert teklif.bul(repo, tid).durum == "KAPALI"
    teklif.durum_yaz(repo, K, tid, kapat=False)
    assert teklif.bul(repo, tid).acik


def test_satisa_donunce_baglanir_ikinci_kez_satilmaz_silinince_acilir(repo, ev):  # noqa: F811
    v, u, pid = ev
    tid = _kaydet(repo, u, pid, kalemler=_kalemler(u, koltuk={"urun_id": u["kose"]}))
    m = teklif.musteriyi_hazirla(repo, K, tid)
    assert cari.bakiye(repo, m) == 0
    iid = _sat(repo, v, pid, m, tid)
    t = teklif.bul(repo, tid)
    assert (t.durum, t.islem_id, cari.bakiye(repo, m)) == ("SATIS", iid, t.toplam)
    satis_once = len(repo.read(schema.ISLEMLER))
    with pytest.raises(IsKuraliHatasi):
        _sat(repo, v, pid, m, tid)
    with pytest.raises(IsKuraliHatasi):
        teklif.durum_yaz(repo, K, tid, kapat=True)
    assert len(repo.read(schema.ISLEMLER)) == satis_once
    iptal.iptal_et(repo, K, iid, "")
    assert teklif.bul(repo, tid).durum == "BEKLIYOR"


def test_onaylanan_teklifin_musterisi(repo, ev):  # noqa: F811
    _, u, pid = ev
    a = _kaydet(repo, u, pid, telefon="05550000009")
    cid = teklif.musteriyi_hazirla(repo, K, a)
    c = repo.find(schema.CARILER, cid)
    assert (c["ad"], c["tip"]) == ("Ayşe Örnek", "MUSTERI")
    # Aynı ad ve telefonla ikinci teklif yeni kart açmaz
    assert teklif.musteriyi_hazirla(repo, K, _kaydet(repo, u, pid, telefon="+90 555 000 00 09")) == cid
    m = musteri(repo, "Kayıtlı Müşteri")
    assert teklif.musteriyi_hazirla(repo, K, _kaydet(repo, u, pid, musteri_id=m)) == m


def test_pdf_tek_sayfa(repo):
    kalemler = [_urun(repo, f"Uzun Adlı Örnek Ürün Modeli {n} 150x200 Sandıklı, Başlıklı", 100, 200)
                for n in range(26)]
    u = [_uid(repo, x) for x in kalemler]
    pid = paket.paket_kaydet(repo, K, ad="Büyük Paket", fiyat=150000,
                             kalemler=[[{"urun_id": x, "adet": 1}] for x in u[:22]])
    ks = [{"urun_id": x, "varyant_id": "", "adet": 2, "asil": x} for x in u[:8]]
    ks += [{"urun_id": x, "varyant_id": "", "adet": 1, "asil": x} for x in u[8:22]]
    ks += [{"urun_id": x, "varyant_id": "", "adet": 1, "asil": ""} for x in u[22:]]
    tid = teklif.teklif_kaydet(repo, K, paket_id=pid, kalemler=ks, musteri_ad="Çağla Şık Ğ",
                               daire="Örnek Evler", notlar="Uzun not " * 30)
    t = teklif.bul(repo, tid)
    pdf = fis_pdf.teklif_pdf(t)
    assert pdf[:5] == b"%PDF-" and len(re.findall(rb"/Type /Page\b", pdf)) == 1
    assert fis_pdf.teklif_pdf_adi(t) == "teklif-T-0001-Cagla-Sik-G.pdf"


def test_ekrandan_teklif_ve_satisa_aktarma(at):  # noqa: F811
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    at.segmented_control(key="islem_secim").set_value("📋 Teklif").run()
    _hatasiz(at)
    p, = paket.paketler(R)
    sayilar = {s: len(R.read(s)) for s in schema.SEKMELER}
    at.text_input(key="tkl_ad").input("Yeni Örnek Kişi").run()
    no = next(n for n, k in enumerate(p.kalemler) if len(k) > 1)
    kose = p.kalemler[no][1]
    secim = at.selectbox(key=f"tkl_veya_{no}")
    assert any("+1.000,00" in x for x in secim.options)              # fark seçerken görünür
    secim.set_value(kose.urun_id).run()
    lamba = next(v for v in stok.varyant_listesi(R) if v.urun_ad == "Lambader Örnek")
    at.selectbox(key="tkl_ekle").set_value(lamba.urun_id).run()
    komodin = next(n for n, k in enumerate(p.kalemler) if k[0].ad == "Komodin Örnek")
    at.button(key=f"tklb_cikar_{komodin}").click().run()
    at.text_input(key="tkl_daire").input("Örnek Evler 7").run()
    at.date_input(key="tkl_teslim").set_value(bugun() + timedelta(days=12)).run()
    _dugme(at, "Teklifi hazırla").click().run()
    at.run()
    _hatasiz(at)
    t, = teklif.teklifler(R)
    assert t.musteri_ad == "Yeni Örnek Kişi" and len(t.farklar) == 3
    assert {s for s in schema.SEKMELER if len(R.read(s)) != sayilar[s]} == {
        schema.TEKLIFLER, schema.TEKLIF_KALEMLERI, schema.LOG}

    _dugme(at, "satışa aktar").click().run()
    _hatasiz(at)
    assert at.session_state["islem_secim"] == "📄 Fatura"
    assert at.text_input(key="sat_daire").value == "Örnek Evler 7"
    assert at.date_input(key="sat_teslim").value == t.teslim_tarihi
    assert len(R.read(schema.ISLEMLER)) == sayilar[schema.ISLEMLER]   # henüz satış yok
    at.selectbox(key="sat_odeme_sekli").set_value("NAKIT").run()
    # Rengi teklifte seçilmeyen koltuğun rengi satışta sorulur
    assert _dugme(at, "Satışı kaydet").disabled
    kno = next(n for n, k in enumerate([k for k in t.kalemler if k.adet])
               if k.urun_id == kose.urun_id)
    at.selectbox(key=f"sat_pksec_{p.paket_id}_{kno}").set_value(kose.renkler[0].varyant_id).run()
    from services import ayarlar
    if _dugme(at, "Satışı kaydet").disabled:                          # demoda lambader stoğu yok
        ayarlar.eksi_stok_izni_ayarla(R, K, True)
        at.run()
    _dugme(at, "Satışı kaydet").click().run()
    at.run()
    _hatasiz(at)
    t = teklif.bul(R, t.teklif_id)
    assert t.durum == "SATIS"
    _, i = dokum.islem_ozeti(R, t.musteri_id, t.islem_id)
    fis = i.urunler[0]
    assert (i.toplam, fis.urun) == (t.toplam, t.paket_ad)
    assert len(fis.icerik) == len(t.icerik)
    assert cari.bakiye(R, t.musteri_id) == t.toplam
    assert "sat_teklif" not in at.session_state
