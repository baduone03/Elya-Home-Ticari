"""Tahsilatta "Cariye aktar": müşterinin parası kasaya girmeden başka bir cariye gider.

Örnek: Selim'in ödemesi doğrudan tedarikçi Örnek Metal'e yapıldı.
- Kasa değişmez.
- Selim'in borcu azalır, taksitlerine en eski vadeden dağıtılır.
- Örnek Metal'e borcumuz azalır (cari borç + tutar).
- Tek işlemdir; iptal edilince iki taraf birlikte geri alınır.
"""
from datetime import date
from decimal import Decimal

import pytest

from core import schema
from services import cari, devir, dokum, iptal, tahsilat, taksit
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, kasa, musteri, tedarikci


@pytest.fixture
def durum(repo):
    selim = musteri(repo, ad="Selim", tel="05320000001")
    metal = tedarikci(repo, ad="Örnek Metal")
    devir.devir(repo, K, cari_id=selim, tutar="6000", bize_borclu=True,
                taksit_sayisi=3, ilk_vade=date(2026, 11, 1))
    devir.devir(repo, K, cari_id=metal, tutar="5000", bize_borclu=False)  # tedarikçiye borcumuz
    return selim, metal


def test_aktarim_bakiyeleri_ve_taksitleri_gunceller_kasaya_dokunmaz(repo, durum):
    selim, metal = durum
    kasa_once = kasa(repo)
    s = tahsilat.tahsilat(repo, K, cari_id=selim, tutar="3000", odeme_hesabi="CARI",
                          hedef_cari_id=metal)
    assert cari.bakiye(repo, selim) == Decimal("3000")         # 6000 − 3000
    assert cari.bakiye(repo, metal) == Decimal("-2000")        # borcumuz 5000 → 2000
    assert kasa(repo) == kasa_once                            # kasa değişmez
    assert not [h for h in repo.read(schema.KASA_HAREKETLERI) if h["islem_id"] == s.islem_id]
    assert s.taksit_sayisi == 2                               # 2000 + 1000
    kalan = [t.kalan for t in taksit.acik_taksitler(repo, selim)]
    assert kalan == [Decimal("1000"), Decimal("2000")]
    i = repo.find(schema.ISLEMLER, s.islem_id)
    assert i["tip"] == "TAHSILAT" and i["odeme_hesabi"] == "CARI" and i["cari_id"] == selim
    assert tahsilat.aktarim_hedefi(repo, i)["cari_id"] == metal
    assert "Örnek Metal" in repo.read(schema.LOG)[-1]["detay"]


def test_aktarim_iptali_iki_tarafi_da_geri_alir(repo, durum):
    selim, metal = durum
    s = tahsilat.tahsilat(repo, K, cari_id=selim, tutar="3000", odeme_hesabi="CARI",
                          hedef_cari_id=metal)
    iptal.iptal_et(repo, K, s.islem_id, "Yanlış cari")
    assert cari.bakiye(repo, selim) == Decimal("6000")
    assert cari.bakiye(repo, metal) == Decimal("-5000")
    assert sum((t.kalan for t in taksit.acik_taksitler(repo, selim)), Decimal(0)) == Decimal("6000")


def test_aktarim_ayni_kimlikle_tekrar_yazilmaz(repo, durum):
    selim, metal = durum
    kimlik = "THS-20261212-TEKRAR"
    tahsilat.tahsilat(repo, K, cari_id=selim, tutar="1000", odeme_hesabi="CARI",
                      hedef_cari_id=metal, islem_id=kimlik)
    ikinci = tahsilat.tahsilat(repo, K, cari_id=selim, tutar="1000", odeme_hesabi="CARI",
                               hedef_cari_id=metal, islem_id=kimlik)
    assert ikinci.zaten_kayitli
    assert cari.bakiye(repo, metal) == Decimal("-4000")


def test_aktarim_hatalari(repo, durum):
    selim, metal = durum
    with pytest.raises(IsKuraliHatasi, match="aktarıldığı cariyi seçin"):
        tahsilat.tahsilat(repo, K, cari_id=selim, tutar="100", odeme_hesabi="CARI")
    with pytest.raises(IsKuraliHatasi, match="aynı cariye"):
        tahsilat.tahsilat(repo, K, cari_id=selim, tutar="100", odeme_hesabi="CARI",
                          hedef_cari_id=selim)
    with pytest.raises(IsKuraliHatasi, match="Perakende"):
        tahsilat.tahsilat(repo, K, cari_id=selim, tutar="100", odeme_hesabi="CARI",
                          hedef_cari_id=schema.PERAKENDE_CARI_ID)
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        tahsilat.tahsilat(repo, K, cari_id=selim, tutar="100", odeme_hesabi="CARI",
                          hedef_cari_id="YOK")
    assert cari.bakiye(repo, metal) == Decimal("-5000")       # hiçbiri yazılmadı


def test_aktarim_iki_carinin_dokumunde_gorunur(repo, durum):
    selim, metal = durum
    tahsilat.tahsilat(repo, K, cari_id=selim, tutar="3000", odeme_hesabi="CARI",
                      hedef_cari_id=metal)
    ds = dokum.cari_dokumu(repo, selim)
    son = ds.islemler[-1]
    assert son.tip_ad == "Tahsilat" and "Örnek Metal" in son.odeme_sekli
    assert son.alacak == Decimal("3000") and son.borc == 0
    assert ds.son_bakiye == Decimal("3000")

    da = dokum.cari_dokumu(repo, metal)
    gelen = da.islemler[-1]
    assert gelen.tip_ad == "Cariden aktarım" and "Selim" in gelen.odeme_sekli
    assert gelen.borc == Decimal("3000") and gelen.alacak == 0
    assert gelen.dagitim == []                                # Selim'in taksitleri burada yazmaz
    assert da.son_bakiye == Decimal("-2000")
    assert "Cariden aktarım" in dokum.dokum_html(da)
    # Hesap ekstresi de cari hareketlerinden gelir
    e = cari.ekstre(repo, metal)
    assert e.son_bakiye == Decimal("-2000")
    assert any("Selim" in s.aciklama for s in e.satirlar)


def _aciklama(repo, cid, iid):
    return next(dokum.satir_aciklamasi(x) for x in dokum.hesap_hareketleri(repo, cid).satirlar
                if x.islem_id == iid)


def test_aktarim_ekstrede_kimden_kime_ve_odeme_sekli(repo, durum):
    selim, metal = durum
    s = tahsilat.tahsilat(repo, K, cari_id=selim, tutar="3000", odeme_hesabi="CARI",
                          hedef_cari_id=metal, aktarim_odeme_sekli="KREDI_KARTI",
                          aciklama="Ekim ödemesi")
    for c in (selim, metal):
        assert _aciklama(repo, c, s.islem_id) == "Selim → Örnek Metal (Kredi kartı) — Ekim ödemesi"
    # fişte (iki caride de) ve önizlemede kimden kime
    from services import fis_pdf
    # fişin sahibi üstte yazar: yalnızca karşı taraf
    for c, satir in ((selim, ("Kime / virman", "Örnek Metal")), (metal, ("Kimden / virman", "Selim"))):
        d, i = dokum.islem_ozeti(repo, c, s.islem_id)
        assert i.aktarim == [satir, ("Ödeme şekli", "Kredi kartı")]
        assert satir[0] in dokum.fis_html(d, i)
        assert fis_pdf.fis_pdf(d, i).startswith(b"%PDF")
    html = fis_pdf.onizleme_html("Selim", [], 0, date(2026, 12, 28), tip="TAHSILAT", tutar=5,
                                 aktarim=dokum.aktarim_bilgisi("<b>Örnek", "Kredi kartı"))
    assert "Kime / virman" in html and "Kimden" not in html and "&lt;b&gt;Örnek" in html and "Kredi kartı" in html
    # yalnızca bilgi: kasa ve komisyon yok
    assert not [h for h in repo.read(schema.KASA_HAREKETLERI) if h["islem_id"] == s.islem_id]
    assert s.komisyon == 0
    # ödeme şekli seçilmemiş (eski) kayıtta da kimden kime yazar
    s2 = tahsilat.tahsilat(repo, K, cari_id=selim, tutar="10", odeme_hesabi="CARI",
                           hedef_cari_id=metal)
    for c in (selim, metal):
        assert _aciklama(repo, c, s2.islem_id) == "Selim → Örnek Metal"
    with pytest.raises(IsKuraliHatasi, match="Geçersiz ödeme şekli"):
        tahsilat.tahsilat(repo, K, cari_id=selim, tutar="10", odeme_hesabi="CARI",
                          hedef_cari_id=metal, aktarim_odeme_sekli="CEK")
    with pytest.raises(IsKuraliHatasi, match="yalnızca cariye aktarımda"):
        tahsilat.tahsilat(repo, K, cari_id=selim, tutar="10", odeme_hesabi="NAKIT",
                          aktarim_odeme_sekli="HAVALE")


# ---------------------------------------------------------------------------
# Diğer işlemlerde "Cariye aktar"
# ---------------------------------------------------------------------------
from services import aktarim, alis, gider, iade, odeme, satis  # noqa: E402
from tests.yardimci import katalog  # noqa: E402

D = Decimal


def _karsi(repo, iid):
    return aktarim.karsi_cari_bul(repo, repo.find(schema.ISLEMLER, iid))["cari_id"]


def test_odeme_baska_cari_hesabindan(repo, durum):
    """Örnek Metal'e ödemeyi Selim yaptı: Örnek Metal'e borcumuz azalır, Selim'in borcu azalır."""
    selim, metal = durum
    k0 = kasa(repo)
    oid = odeme.odeme(repo, K, cari_id=metal, tutar=1000, odeme_hesabi="CARI",
                      aktarim_cari_id=selim)
    assert cari.bakiye(repo, metal) == D(-4000) and cari.bakiye(repo, selim) == D(5000)
    assert kasa(repo) == k0 and _karsi(repo, oid) == selim
    iptal.iptal_et(repo, K, oid, "deneme")
    assert cari.bakiye(repo, metal) == D(-5000) and cari.bakiye(repo, selim) == D(6000)


def test_gider_cari_hesabina(repo, durum):
    """Nakliyeyi tedarikçi bizim yerimize ödedi: gider yazılır, tedarikçiye borçlanırız."""
    _, metal = durum
    k0 = kasa(repo)
    gid = gider.gider(repo, K, kategori="Nakliye", tutar=750, odeme_hesabi="CARI",
                      aktarim_cari_id=metal)
    assert cari.bakiye(repo, metal) == D(-5750) and kasa(repo) == k0
    from services import rapor
    from utils.tarih import bugun
    assert rapor.donem_ozeti(repo, bugun(), bugun()).gider == D(750)
    # Tedarikçinin ekstresinde ve dökümünde "Cariye aktarım" olarak görünür
    e = cari.ekstre(repo, metal)
    s = [x for x in e.satirlar if x.islem_id == gid][0]
    assert (s.tur, s.icerik, s.alacak) == ("Cariye aktarım", "Gider: Nakliye", D(750))
    d = [i for i in dokum.cari_dokumu(repo, metal).islemler if i.islem_id == gid][0]
    assert d.tip_ad == "Cariye aktarım" and d.toplam == D(750) and "Nakliye" in d.odeme_sekli


def test_pesin_alis_baska_cari_hesabindan(repo, durum):
    selim, metal = durum
    _, a, _ = katalog(repo)
    k0 = kasa(repo)
    aid = alis.alis(repo, K, cari_id=metal, satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 900}],
                    pesin=True, odeme_hesabi="CARI", aktarim_cari_id=selim)
    assert kasa(repo) == k0
    assert cari.bakiye(repo, metal) == D(-5000)               # peşin: Örnek Metal'e borç yok
    assert cari.bakiye(repo, selim) == D(5100)                # Selim ödedi: borcundan düşüldü
    d = dokum.cari_dokumu(repo, metal).islemler[-1]
    assert d.islem_id == aid and d.odeme_sekli == "Selim hesabından ödendi"
    with pytest.raises(IsKuraliHatasi, match="aynı cariye"):
        alis.alis(repo, K, cari_id=metal, satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 9}],
                  pesin=True, odeme_hesabi="CARI", aktarim_cari_id=metal)


def test_iade_baska_cariye_aktarilir(repo, durum):
    """Müşterinin alacağı (avansı) tedarikçinin hesabına aktarılır."""
    _, metal = durum
    ali = musteri(repo, ad="Ali", tel="05320000009")
    devir.devir(repo, K, cari_id=ali, tutar="400", bize_borclu=False)     # Ali'nin avansı
    k0 = kasa(repo)
    iade.iade(repo, K, cari_id=ali, tutar=400, odeme_hesabi="CARI", aktarim_cari_id=metal)
    assert cari.bakiye(repo, ali) == 0 and cari.bakiye(repo, metal) == D(-5400)
    assert kasa(repo) == k0


def test_pesin_satis_ve_pesinat_cariye_aktarilir(repo, durum):
    selim, metal = durum
    _, a, b = katalog(repo, stoklar=(5, 5))
    k0 = kasa(repo)
    sid = satis.pesin_satis(repo, K, satirlar=[{"varyant_id": b, "adet": 1, "birim_fiyat": 650}],
                            odeme_hesabi="CARI", aktarim_cari_id=metal)   # perakende müşteri
    assert kasa(repo) == k0 and cari.bakiye(repo, metal) == D(-4350)
    assert _karsi(repo, sid) == metal
    tid = satis.taksitli_satis(repo, K, cari_id=selim, taksit_sayisi=2, ilk_vade=date(2027, 1, 5),
                               pesinat=500, pesinat_hesabi="CARI", aktarim_cari_id=metal,
                               satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}])
    assert kasa(repo) == k0
    assert cari.bakiye(repo, selim) == D(7000)                # 6000 + 1500 − 500
    assert cari.bakiye(repo, metal) == D(-3850)
    d = [i for i in dokum.cari_dokumu(repo, selim).islemler if i.islem_id == tid][0]
    assert d.odeme_sekli == "Taksitli (2 taksit) · peşinat → Örnek Metal"
    g = [i for i in dokum.cari_dokumu(repo, metal).islemler if i.islem_id == tid][0]
    assert (g.tip_ad, g.toplam, g.urunler) == ("Cariden aktarım", D(500), [])
    iptal.iptal_et(repo, K, tid, "deneme")
    iptal.iptal_et(repo, K, sid, "deneme")
    assert cari.bakiye(repo, metal) == D(-5000) and cari.bakiye(repo, selim) == D(6000)


def test_aktarim_hatalari(repo, durum):
    selim, metal = durum
    with pytest.raises(IsKuraliHatasi, match="cariyi seçin"):
        gider.gider(repo, K, kategori="Kira", tutar=10, odeme_hesabi="CARI")
    with pytest.raises(IsKuraliHatasi, match="Perakende"):
        odeme.odeme(repo, K, cari_id=metal, tutar=10, odeme_hesabi="CARI",
                    aktarim_cari_id=schema.PERAKENDE_CARI_ID)
    with pytest.raises(IsKuraliHatasi, match="aynı cariye"):
        satis.taksitli_satis(repo, K, cari_id=selim, taksit_sayisi=1, ilk_vade=date(2027, 1, 5),
                             pesinat=1, pesinat_hesabi="CARI", aktarim_cari_id=selim,
                             satirlar=[{"varyant_id": katalog(repo)[1], "adet": 1,
                                        "birim_fiyat": 100}])
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        gider.gider(repo, K, kategori="Kira", tutar=10, odeme_hesabi="CARI",
                    aktarim_cari_id="CAR-YOK")
