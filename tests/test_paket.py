"""Paket satışı ve hizmet kalemleri: fiyat dağıtımı, stok, fiş, iptal, seçenekli ürün."""
from datetime import timedelta
from decimal import Decimal as D

import pytest

from core import schema
from services import (
    alis, ayarlar, cari, dokum, fatura_iade, fis_pdf, iptal, paket, rapor, satis, stok,
)
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, musteri, tedarikci
from utils.tarih import bugun


def _urun(repo, ad, alis_f, satis_f, adet=0, **kw):
    return stok.urun_ekle_tam(repo, K, ad=ad, alis_fiyat=alis_f, satis_fiyat=satis_f,
                              acilis_stogu=adet, **kw)


def _uid(repo, vid):
    return next(v.urun_id for v in stok.varyant_listesi(repo) if v.varyant_id == vid)


@pytest.fixture
def ev(repo):
    """Paket: buzdolabı + 2 sandalye + (koltuk veya köşe) + temizlik hizmeti = 40.000 ₺."""
    v = {"dolap": _urun(repo, "Buzdolabı", 12000, 16000, 3),
         "sandalye": _urun(repo, "Sandalye", 700, 1100, 10),
         "koltuk": _urun(repo, "3+1 Koltuk", 14000, 21000, 1),
         "kose": _urun(repo, "Köşe Koltuk", 13000, 20000, 2),
         "temizlik": _urun(repo, "Daire Temizliği", 1500, 0, hizmet=True)}
    u = {a: _uid(repo, x) for a, x in v.items()}
    pid = paket.paket_kaydet(repo, K, ad="Gold", fiyat=40000, kalemler=[
        [{"urun_id": u["dolap"], "adet": 1}], [{"urun_id": u["sandalye"], "adet": 2}],
        [{"urun_id": u["koltuk"], "adet": 1}, {"urun_id": u["kose"], "adet": 1}],
        [{"urun_id": u["temizlik"], "adet": 1}]])
    return v, u, pid


def _sec(v, pid, *, adet=1, fiyat=40000, koltuk="koltuk"):
    return [{"paket_id": pid, "adet": adet, "fiyat": fiyat, "kalemler": [
        {"varyant_id": v["dolap"], "adet": 1}, {"varyant_id": v["sandalye"], "adet": 2},
        {"varyant_id": v[koltuk], "adet": 1}, {"varyant_id": v["temizlik"], "adet": 1}]}]


def _sat(repo, m, paketler, satirlar=()):
    return satis.acik_hesap_satis(repo, K, satirlar=list(satirlar), paketler=paketler, cari_id=m,
                                  vade=bugun() + timedelta(days=7))


@pytest.mark.parametrize("fiyat, kalemler", [
    ("145000", [(1, "18000"), (2, "1650"), (3, "0"), (1, "24500")]),
    ("100", [(3, "1"), (3, "1")]),            # tek adetli kalem yok: kalem bölünür
    ("0.05", [(2, "7"), (4, "3")]),
    ("999.99", [(1, "0"), (7, "0")]),         # hiç satış fiyatı yok: eşit
])
def test_paket_fiyati_kurusu_kurusuna_dagitilir(fiyat, kalemler):
    kalemler = [(a, D(f)) for a, f in kalemler]
    paylar = paket.fiyat_dagit(D(fiyat), kalemler)
    assert sum(a * b for p in paylar for a, b in p) == D(fiyat)
    assert [sum(a for a, _ in p) for p in paylar] == [a for a, _ in kalemler]
    assert all(b >= 0 for p in paylar for _, b in p)


def test_paket_satisi_stok_borc_kar_ve_iptal(repo, ev):
    v, _, pid = ev
    m = musteri(repo)
    iid = _sat(repo, m, _sec(v, pid), [{"varyant_id": v["sandalye"], "adet": 1, "birim_fiyat": 1000}])
    assert cari.bakiye(repo, m) == D(41000)
    s = stok.stok_adetleri(repo)
    assert (s[v["dolap"]], s[v["sandalye"]], s[v["koltuk"]], s[v["kose"]]) == (2, 7, 0, 2)
    assert v["temizlik"] not in s                                # hizmetin stok hareketi yok
    o = rapor.donem_ozeti(repo, bugun(), bugun())
    assert o.satis == D(41000)
    assert o.maliyet == D(12000 + 3 * 700 + 14000 + 1500)        # temizliğin maliyeti de düşer
    # Satırların toplamı işlem toplamına eşit; hizmet "en çok satan" ürün sayılmaz
    satir = [x for x in repo.read(schema.ISLEM_SATIRLARI) if x["islem_id"] == iid]
    assert sum(D(str(x["birim_fiyat"])) * int(x["adet"]) for x in satir) == D(41000)
    assert "Daire Temizliği" not in [c.etiket for c in rapor.en_cok_satanlar(repo)]
    iptal.iptal_et(repo, K, iid, "")
    s = stok.stok_adetleri(repo)
    assert (s[v["dolap"]], s[v["sandalye"]], s[v["koltuk"]]) == (3, 10, 1)
    assert cari.bakiye(repo, m) == 0


def test_fiste_paket_tek_kalem_icindekiler_fiyatsiz(repo, ev):
    v, _, pid = ev
    m = musteri(repo)
    iid = _sat(repo, m, _sec(v, pid, koltuk="kose"),
               [{"varyant_id": v["sandalye"], "adet": 1, "birim_fiyat": 1000}])
    d, i = dokum.islem_ozeti(repo, m, iid)
    assert [(u.urun, u.adet, u.tutar) for u in i.urunler] == [
        ("Gold", 1, D(40000)), ("Sandalye", 1, D(1000))]
    assert i.urunler[0].icerik == ["Buzdolabı", "2 × Sandalye", "Köşe Koltuk", "Daire Temizliği"]
    html = dokum.fis_html(d, i)
    assert "2 × Sandalye" in html and "16.000" not in html
    assert fis_pdf.fis_pdf(d, i).startswith(b"%PDF")
    # Satıştan sonra paket değişse de fiş değişmez
    paket.paket_kaydet(repo, K, paket_id=pid, ad="Yeni ad", fiyat=1, kalemler=[
        [{"urun_id": _uid(repo, v["dolap"]), "adet": 1}]])
    assert dokum.islem_ozeti(repo, m, iid)[1].urunler == i.urunler
    # Ürünün stok ekstresinde dağıtılmış pay değil paketin adı yazar
    assert "1 × Gold paketiyle" in stok.urun_ekstresi(repo, v["dolap"]).satirlar[-1].aciklama


def test_uzun_paket_listesi_pdf(repo):
    u = dokum.UrunSatiri("Paket", 1, D(1), [f"Ürün {n} " + "uzun ad " * 6 for n in range(120)])
    m = musteri(repo)
    d, i = dokum.islem_ozeti(repo, m, _sat(repo, m, [], [
        {"varyant_id": _urun(repo, "A", 1, 1, 1), "adet": 1, "birim_fiyat": 1}]))
    i.urunler = [u]
    assert fis_pdf.fis_pdf(d, i).startswith(b"%PDF")


def test_iki_paket_ve_stok_yetmezse_engellenir(repo, ev):
    v, _, pid = ev
    m = musteri(repo)
    once = {s: len(repo.read(s)) for s in schema.SEKMELER}
    with pytest.raises(IsKuraliHatasi, match="3.1 Koltuk: istenen 2, stokta 1"):
        _sat(repo, m, _sec(v, pid, adet=2))
    assert {s: len(repo.read(s)) for s in schema.SEKMELER} == once
    # Paketteki ve ayrıca eklenen aynı ürün birlikte sayılır
    with pytest.raises(IsKuraliHatasi, match="Sandalye: istenen 11, stokta 10"):
        _sat(repo, m, _sec(v, pid), [{"varyant_id": v["sandalye"], "adet": 9, "birim_fiyat": 1}])
    ayarlar.eksi_stok_izni_ayarla(repo, K, True)
    iid = _sat(repo, m, _sec(v, pid, adet=2))
    assert stok.stok_adedi(repo, v["koltuk"]) == -1 and stok.stok_adedi(repo, v["sandalye"]) == 6
    u = dokum.islem_ozeti(repo, m, iid)[1].urunler[0]
    assert (u.adet, u.tutar, u.icerik[1]) == (2, D(80000), "2 × Sandalye")   # 1 paketin içi


def test_gecersiz_paket_satisi(repo, ev):
    v, _, pid = ev
    m = musteri(repo)
    for degis, hata in (({"kalemler": []}, "içi boş"), ({"fiyat": 0}, "fiyatı"),
                        ({"adet": 0}, "adedi"), ({"paket_id": "yok"}, "bulunamadı")):
        with pytest.raises(IsKuraliHatasi, match=hata):
            _sat(repo, m, [{**_sec(v, pid)[0], **degis}])
    with pytest.raises(IsKuraliHatasi):   # ne paket ne ürün
        _sat(repo, m, [])
    paket.paket_aktiflik(repo, K, pid, False)
    with pytest.raises(IsKuraliHatasi, match="pasif"):
        _sat(repo, m, _sec(v, pid))


def test_paket_duzenleme_kayit_silmez(repo, ev):
    v, u, pid = ev
    with pytest.raises(IsKuraliHatasi, match="zaten var"):
        paket.paket_kaydet(repo, K, ad="gold", fiyat=1, kalemler=[[{"urun_id": u["dolap"], "adet": 1}]])
    with pytest.raises(IsKuraliHatasi, match="iki kez"):
        paket.paket_kaydet(repo, K, ad="B", fiyat=1, kalemler=[
            [{"urun_id": u["dolap"], "adet": 1}], [{"urun_id": u["dolap"], "adet": 1}]])
    for bos in ([], [[]]):
        with pytest.raises(IsKuraliHatasi, match="en az bir"):
            paket.paket_kaydet(repo, K, ad="B", fiyat=1, kalemler=bos)
    paket.paket_kaydet(repo, K, paket_id=pid, ad="Gold", fiyat=45000, kalemler=[
        [{"urun_id": u["sandalye"], "adet": 4}], [{"urun_id": u["dolap"], "adet": 1}]])
    p, = paket.paketler(repo)
    assert p.fiyat == D(45000)
    assert [[(x.ad, x.adet) for x in k] for k in p.kalemler] == [[("Sandalye", 4)], [("Buzdolabı", 1)]]
    assert len(repo.read(schema.PAKET_KALEMLERI)) == 5           # çıkanlar durur (aktif = 0)
    paket.paket_kaydet(repo, K, paket_id=pid, ad="Gold", fiyat=45000, kalemler=[
        [{"urun_id": u["kose"], "adet": 1}]])                    # çıkarılan ürün geri eklenir
    assert [x.ad for k in paket.paketler(repo)[0].kalemler for x in k] == ["Köşe Koltuk"]
    paket.paket_sil(repo, K, pid)
    assert paket.paketler(repo) == [] and len(repo.read(schema.PAKETLER)) == 1


def test_paket_maliyet_ve_depodan_cikabilecek_adet(repo, ev):
    v, _, pid = ev
    p, = paket.paketler(repo)
    assert p.maliyet == D(12000 + 1400 + 14000 + 1500)           # seçenekte pahalı olan
    assert p.ayri_satis == D(16000 + 2200 + 21000)
    assert p.hazir_adet() == (3, "Buzdolabı")                    # 1 koltuk + 2 köşe = 3
    stok.kalem_sil(repo, K, v["koltuk"])
    p, = paket.paketler(repo)
    assert [x.ad for x in p.kalemler[2]] == ["Köşe Koltuk"] and p.hazir_adet()[0] == 2
    stok.kalem_aktiflik(repo, K, v["dolap"], False)
    assert paket.paketler(repo)[0].kalemler[0][0].renkler == []


def test_hizmet_stoga_giremez(repo):
    h = _urun(repo, "Kurulum", 500, 1000, hizmet=True)
    t, m = tedarikci(repo), musteri(repo)
    satir = [{"varyant_id": h, "adet": 1, "birim_fiyat": 100}]
    for dene in (lambda: alis.alis(repo, K, cari_id=t, satirlar=satir, pesin=False),
                 lambda: fatura_iade.alis_iade(repo, K, cari_id=t, satirlar=satir),
                 lambda: stok.depoya_giris(repo, K, sebep="Diğer", satirlar=satir),
                 lambda: stok.stok_devri(repo, K, satirlar=satir),
                 lambda: stok.sayim_duzelt(repo, K, varyant_id=h, sayilan=3, aciklama=""),
                 lambda: stok.toplu_sayim(repo, K, sayimlar={h: 3}, aciklama="")):
        with pytest.raises(IsKuraliHatasi, match="hizmet"):
            dene()
    for kw in ({"adet": 2}, {"kritik_seviye": 1}, {"renk": "Gri"}, {"renkler": [("Gri", 1)]}):
        with pytest.raises(IsKuraliHatasi, match="olmaz"):
            _urun(repo, "Nakliye", 1, 1, hizmet=True, **kw)
    # Tek başına satılır ve iade alınır; stok hareketi yazılmaz
    _sat(repo, m, [], satir)
    fatura_iade.satis_iade(repo, K, cari_id=m, satirlar=satir)
    assert cari.bakiye(repo, m) == 0 and repo.read(schema.STOK_HAREKETLERI) == []
    v = next(x for x in stok.varyant_listesi(repo) if x.varyant_id == h)
    assert v.etiket == "Kurulum (Hizmet)" and not v.kritik
    assert rapor.stok_raporu(repo) == []
