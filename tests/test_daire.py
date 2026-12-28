"""Daire: teslim takibi, daire gideri ve daire başına kâr (CLAUDE.md §5 DAİRE)."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import schema
from services import dokum, fatura_iade, fis_pdf, gider, iptal, rapor, satis, teslimat
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, katalog, musteri
from utils.tarih import bugun


@pytest.fixture
def ev(repo):
    """Müşteriye 2 × 1500 (alış 1000) + 1 × 650 (alış 400) satış; dairesi yazılı."""
    _, a, b = katalog(repo, stoklar=(20, 5))
    m = musteri(repo)
    iid = _sat(repo, m, a, b, daire="Örnek Evler B-12", tarih=bugun() + timedelta(days=3))
    return {"m": m, "a": a, "b": b, "iid": iid}


def _sat(repo, m, a, b=None, *, daire="", tarih=None):
    satirlar = [{"varyant_id": a, "adet": 2, "birim_fiyat": 1500}]
    if b:
        satirlar.append({"varyant_id": b, "adet": 1, "birim_fiyat": 650})
    return satis.acik_hesap_satis(
        repo, K, cari_id=m, vade=bugun() + timedelta(days=30), satirlar=satirlar,
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=tarih, adres=daire) if daire else None)


def _daire(repo):
    [d] = teslimat.daireler(repo)
    return d


def test_kar_satis_maliyet_ve_daire_giderinden(repo, ev):
    d = _daire(repo)
    assert (d.ad, d.fis_no, d.teslimat.cari_ad) == ("Örnek Evler B-12", "0001", "Ayşe Yılmaz")
    assert (d.satis, d.maliyet, d.gider, d.kar) == (3650, 2400, 0, 1250)
    assert d.bakiye == 3650 and not d.maliyetsiz and not d.iade
    gider.gider(repo, K, kategori="Nakliye", tutar="300.50", odeme_hesabi="NAKIT",
                aciklama="Taşıma", daire_islem_id=ev["iid"])
    gider.gider(repo, K, kategori="Kira", tutar=9000, odeme_hesabi="NAKIT")   # genel gider
    d = _daire(repo)
    assert d.giderler == [("Nakliye", "Taşıma", Decimal("300.50"))]
    assert d.kar == Decimal("949.50")
    # Daire gideri de her gider gibi kasadan çıkar ve rapora girer
    assert rapor.donem_ozeti(repo, bugun(), bugun()).gider == Decimal("9300.50")
    [k, n] = sorted(rapor.gider_listesi(repo), key=lambda g: g.kategori)
    assert n.aciklama == "🏠 Örnek Evler B-12 — Taşıma" and k.aciklama == ""


def test_silinen_gider_kardan_dusulmez(repo, ev):
    gid = gider.gider(repo, K, kategori="Nakliye", tutar=300, odeme_hesabi="NAKIT",
                      daire_islem_id=ev["iid"])
    assert _daire(repo).kar == 950
    iptal.iptal_et(repo, K, gid, "")
    assert _daire(repo).kar == 1250


def test_satis_silinince_daire_kalkar_gider_kalir(repo, ev):
    gider.gider(repo, K, kategori="Nakliye", tutar=300, odeme_hesabi="NAKIT",
                daire_islem_id=ev["iid"])
    [u] = iptal.onizleme(repo, ev["iid"]).uyarilar
    assert "1 gider (300,00 ₺) silinmez" in u
    iptal.iptal_et(repo, K, ev["iid"], "")
    assert teslimat.daireler(repo) == [] and teslimat.bekleyenler(repo) == []
    assert rapor.donem_ozeti(repo, bugun(), bugun()).gider == 300
    with pytest.raises(IsKuraliHatasi, match="daire bulunamadı"):
        gider.gider(repo, K, kategori="Nakliye", tutar=1, odeme_hesabi="NAKIT",
                    daire_islem_id=ev["iid"])


def test_teslim_edilen_dairenin_satisi_silinince_de_kalkar(repo, ev):
    teslimat.teslim_edildi(repo, K, _daire(repo).teslimat.teslimat_id)
    iptal.iptal_et(repo, K, ev["iid"], "")
    assert teslimat.daireler(repo) == []


def test_gider_yalniz_satisa_baglanir(repo, ev):
    g1 = gider.gider(repo, K, kategori="Kira", tutar=10, odeme_hesabi="NAKIT")
    for kimlik in (g1, "SAT-YOK"):
        with pytest.raises(IsKuraliHatasi, match="daire bulunamadı"):
            gider.gider(repo, K, kategori="Nakliye", tutar=1, odeme_hesabi="NAKIT",
                        daire_islem_id=kimlik)


def test_teslim_edildi_ve_geri_al(repo, ev):
    tid = _daire(repo).teslimat.teslimat_id
    teslimat.teslim_edildi(repo, K, tid)
    t = _daire(repo).teslimat
    assert not t.bekliyor and t.teslim_tarihi == bugun()
    teslimat.teslimi_geri_al(repo, K, tid)
    t = _daire(repo).teslimat
    assert t.bekliyor and t.teslim_tarihi is None
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        teslimat.teslimi_geri_al(repo, K, tid)
    assert not any("Örnek Evler" in str(k["detay"]) for k in repo.read(schema.LOG))


def test_daire_sonradan_yazilir_ve_degisir(repo, ev):
    iid = _sat(repo, ev["m"], ev["a"])
    [(kimlik, etiket)] = teslimat.dairesiz_satislar(repo).items()
    assert kimlik == iid and etiket.startswith("0002 · Ayşe Yılmaz")
    teslimat.daire_kaydet(repo, K, islem_id=iid, daire=" Örnek Kule 5 ")
    assert teslimat.dairesiz_satislar(repo) == {}
    d = next(d for d in teslimat.daireler(repo) if d.teslimat.islem_id == iid)
    assert d.ad == "Örnek Kule 5" and d.teslimat.planlanan_tarih is None
    assert not d.teslimat.gecikmis(date(2099, 1, 1))
    assert d.teslimat.kalan_gun(bugun()) == "Tarih verilmedi"
    teslimat.daire_kaydet(repo, K, islem_id=iid, daire="Örnek Kule 6", tarih=bugun())
    assert len(repo.read(schema.TESLIMATLAR)) == 2            # aynı kayıt güncellendi
    d = next(d for d in teslimat.daireler(repo) if d.teslimat.islem_id == iid)
    assert (d.ad, d.teslimat.kalan_gun(bugun())) == ("Örnek Kule 6", "Bugün")
    for hatali in ({"islem_id": iid, "daire": " "}, {"islem_id": "SAT-YOK", "daire": "X"}):
        with pytest.raises(IsKuraliHatasi):
            teslimat.daire_kaydet(repo, K, **hatali)


def test_siralama_bekleyen_once_en_yakin_tarih(repo, ev):
    for ad, gun in (("Tarihsiz", None), ("Geciken", bugun() - timedelta(days=2))):
        teslimat.daire_kaydet(repo, K, islem_id=_sat(repo, ev["m"], ev["a"]),
                              daire=ad, tarih=gun)
    assert [d.ad for d in teslimat.daireler(repo)] == ["Geciken", "Örnek Evler B-12", "Tarihsiz"]
    g = teslimat.daireler(repo)[0].teslimat
    assert g.gecikmis(bugun()) and g.kalan_gun(bugun()) == "2 gün gecikti"
    assert "Tarihsiz" not in [t.adres for t in teslimat.bu_haftaki_teslimatlar(repo)]
    teslimat.teslim_edildi(repo, K, g.teslimat_id)
    assert [d.ad for d in teslimat.daireler(repo)][-1] == "Geciken"


def test_maliyetsiz_urun_ve_iade_bildirilir(repo, ev):
    from services import stok
    bedava = stok.urun_ekle_tam(repo, K, ad="Fiyatsız", satis_fiyat=100, acilis_stogu=5)
    iid = _sat(repo, ev["m"], bedava, daire="Örnek Kule 9")
    fatura_iade.satis_iade(repo, K, cari_id=ev["m"],
                           satirlar=[{"varyant_id": ev["a"], "adet": 1, "birim_fiyat": 1500}])
    d = next(d for d in teslimat.daireler(repo) if d.teslimat.islem_id == iid)
    assert d.maliyetsiz == 1 and d.iade == 1500 and d.kar == 3000


def test_fis_ve_ekstrede_daire(repo, ev):
    gun = f"{bugun() + timedelta(days=3):%d.%m.%Y}"
    d, i = dokum.islem_ozeti(repo, ev["m"], ev["iid"])
    assert i.daire == [("Daire", "Örnek Evler B-12"), ("Teslim tarihi", gun)]
    assert "Örnek Evler B-12" in dokum.fis_html(d, i)
    assert fis_pdf.fis_pdf(d, i).startswith(b"%PDF")
    [s] = dokum.hesap_hareketleri(repo, ev["m"]).satirlar
    assert dokum.satir_aciklamasi(s) == "0001 nolu satış · Örnek Evler B-12"
    teslimat.teslim_edildi(repo, K, _daire(repo).teslimat.teslimat_id)
    i = dokum.islem_ozeti(repo, ev["m"], ev["iid"])[1]
    assert i.daire[1] == ("Teslim edildi", f"{bugun():%d.%m.%Y}")
    sade = _sat(repo, ev["m"], ev["a"])                      # dairesiz satışta satır çıkmaz
    d, i = dokum.islem_ozeti(repo, ev["m"], sade)
    assert i.daire == [] and "Daire" not in dokum.fis_html(d, i)


def test_odeme_vadesi_teslim_gununden_baslar(repo, ev):
    """7 gün: önce satış günü, tarih yazılınca o gün, teslim edilince gerçek gün esas alınır."""
    from services.fis_pdf import odeme_kutusu
    g = bugun()
    iid = satis.acik_hesap_satis(
        repo, K, cari_id=ev["m"], vade=g + timedelta(days=7), vade_gun=7, fis_odeme_sekli="NAKIT",
        satirlar=[{"varyant_id": ev["a"], "adet": 1, "birim_fiyat": 1500}])

    def denetle(beklenen):
        d, i = dokum.islem_ozeti(repo, ev["m"], iid)
        assert odeme_kutusu(i.vade_baslangic, i.vade_gun, "")[2] == f"{beklenen:%d.%m.%Y}"
        [t] = [t for t in repo.read(schema.TAKSITLER) if t["islem_id"] == iid]
        assert str(t["vade"])[:10] == beklenen.isoformat()     # kayıt da fişle aynı

    denetle(g + timedelta(days=7))
    tid = teslimat.daire_kaydet(repo, K, islem_id=iid, daire="Örnek 1", tarih=g + timedelta(days=11))
    denetle(g + timedelta(days=18))
    teslimat.teslim_edildi(repo, K, tid)
    denetle(g + timedelta(days=7))
    teslimat.daire_kaydet(repo, K, islem_id=iid, daire="Örnek 2", tarih=g + timedelta(days=20))
    denetle(g + timedelta(days=7))                             # teslim edilmiş: gerçek gün
    teslimat.teslimi_geri_al(repo, K, tid)
    denetle(g + timedelta(days=27))
    teslimat.daire_kaydet(repo, K, islem_id=iid, daire="Örnek 2", tarih=g - timedelta(days=30))
    denetle(g + timedelta(days=7))                             # satıştan önceye düşmez
    eski = [t for t in repo.read(schema.TAKSITLER) if t["islem_id"] == ev["iid"]]
    teslimat.daire_kaydet(repo, K, islem_id=ev["iid"], daire="Örnek 3", tarih=g)
    assert eski == [t for t in repo.read(schema.TAKSITLER) if t["islem_id"] == ev["iid"]]


def test_paketli_daire_fisi_tek_sayfaya_sigar():
    """1+1 paketi (22 kalem) + daire + ödeme kutusu tek A5 sayfada kalır."""
    import re

    from core.repo import MemoryRepo, semayi_hazirla
    from scripts.seed_demo import demo_veri_yukle
    from services import cari, paket
    r = MemoryRepo()
    semayi_hazirla(r)
    demo_veri_yukle(r)
    [p] = paket.paketler(r)
    m = next(c.cari_id for c in cari.cari_listesi(r) if c.tip == "MUSTERI")
    iid = satis.acik_hesap_satis(
        r, K, satirlar=[], cari_id=m, vade=bugun(), vade_gun=7, fis_odeme_sekli="KK_TAKSITLI",
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=bugun(), adres="Örnek Park Evleri B Blok No:12"),
        paketler=[{"paket_id": p.paket_id, "adet": 1, "fiyat": p.fiyat, "kalemler": [
            {"varyant_id": k[0].renkler[0].varyant_id, "adet": k[0].adet} for k in p.kalemler]}])
    pdf = fis_pdf.fis_pdf(*dokum.islem_ozeti(r, m, iid))
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 1


def test_dairesi_bos_teslimat_reddedilir(repo, ev):
    m = musteri(repo, ad="Adressiz", tel="", adres="")
    n = len(repo.read(schema.ISLEMLER))
    with pytest.raises(IsKuraliHatasi, match="Dairenin adını"):
        satis.acik_hesap_satis(
            repo, K, cari_id=m, vade=bugun(),
            satirlar=[{"varyant_id": ev["a"], "adet": 1, "birim_fiyat": 1500}],
            teslimat=satis.TeslimatGirdisi(planlanan_tarih=bugun()))
    assert len(repo.read(schema.ISLEMLER)) == n
