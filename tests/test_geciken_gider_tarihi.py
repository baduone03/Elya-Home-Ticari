"""Ana Sayfa'daki "Ödemesi geciken müşteriler" ve gidere geçmiş tarih yazma."""
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from core import schema
from services import (ayarlar, cari_virman, devir, fatura_iade, gider, iptal, rapor, satis,
                      tahsilat, taksit)
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, katalog, musteri, tedarikci
from utils.tarih import bugun, simdi


@pytest.fixture
def ortam(repo):
    _, a, _ = katalog(repo, stoklar=(100, 0))
    m = musteri(repo)
    g = bugun()

    def sat(tutar, gun, kim=m):
        return satis.acik_hesap_satis(repo, K, cari_id=kim, vade=g + timedelta(days=gun),
                                      satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": tutar}])
    return a, m, sat


def _gecikenler(repo):
    return [(x.cari_id, x.kalan, x.gun) for x in taksit.geciken_musteriler(repo)]


def test_yalniz_gunu_gecen_ve_odenmeyen(repo, ortam):
    _, m, sat = ortam
    sat(1000, -10)
    s2 = sat(500, -3)
    sat(700, 0)            # son günü bugün: gecikmedi
    sat(900, 5)
    assert _gecikenler(repo) == [(m, Decimal(1500), 10)]
    tahsilat.tahsilat(repo, K, cari_id=m, tutar=1200, odeme_hesabi="NAKIT")
    assert _gecikenler(repo) == [(m, Decimal(300), 3)]      # en eski satış kapandı
    iptal.iptal_et(repo, K, s2, "")
    assert _gecikenler(repo) == []


def test_iade_virman_ve_eski_alacak_dusulur(repo, ortam):
    """Taksite işlenmeyen düşüşler: borcu kapanan müşteriye hatırlatma çıkmaz."""
    a, m, sat = ortam
    sat(1000, -10)
    sat(500, -4)
    sat(800, 6)
    fatura_iade.satis_iade(repo, K, cari_id=m,
                           satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1000}])
    assert _gecikenler(repo) == [(m, Decimal(500), 4)]
    cari_virman.cari_virman(repo, K, kaynak_id=m, hedef_id=tedarikci(repo), tutar=200, aciklama="")
    assert _gecikenler(repo) == [(m, Decimal(300), 4)]
    devir.devir(repo, K, cari_id=m, tutar=300, bize_borclu=False)
    assert _gecikenler(repo) == []


def test_vadesiz_devir_borcu_gecikeni_sisirmez(repo, ortam):
    _, m, sat = ortam
    sat(1000, -2)
    devir.devir(repo, K, cari_id=m, tutar=5000, bize_borclu=True)
    assert _gecikenler(repo) == [(m, Decimal(1000), 2)]


def test_en_cok_geciken_once(repo, ortam):
    _, m, sat = ortam
    m2 = musteri(repo, ad="Mehmet", tel="")
    sat(100, -2)
    sat(50, -9, m2)
    liste = taksit.geciken_musteriler(repo)
    assert [x.cari_id for x in liste] == [m2, m]
    assert taksit.whatsapp_linki(liste[0].telefon, "x") is None


def test_hatirlatma_mesaji_toplam_gecikeni_yazar_ve_eski_sablon_yenilenir(repo, ortam):
    _, m, sat = ortam
    sat(1000, -10)
    sat(500, -3)
    repo.update(schema.AYARLAR, schema.AYAR_WHATSAPP_SABLONU,
                {"deger": schema.ESKI_WHATSAPP_SABLONU})     # ilk kurulumda yazılmış metin
    x = taksit.geciken_musteriler(repo)[0]
    mesaj = taksit.hatirlatma_mesaji(x.taksit, ayarlar.oku(repo).whatsapp_sablonu, x.kalan)
    assert "1.500,00 ₺" in mesaj and "taksit" not in mesaj


def test_gider_gecmis_gune_yazilir_ileri_gun_engellenir(repo):
    dun = datetime.combine(bugun() - timedelta(days=1), simdi().time())
    gider.gider(repo, K, kategori="Nakliye", tutar=250, odeme_hesabi="NAKIT", zaman=dun)
    assert rapor.kasa_dokumu(repo, hesap="NAKIT", baslangic=dun.date(), bitis=dun.date()).cikis == -250
    assert rapor.kasa_dokumu(repo, hesap="NAKIT", baslangic=bugun(), bitis=bugun()).hareketler == []
    assert [x.tarih[:10] for x in rapor.gider_listesi(repo)] == [dun.date().isoformat()]
    with pytest.raises(IsKuraliHatasi, match="ileri"):
        gider.gider(repo, K, kategori="Kira", tutar=1, odeme_hesabi="NAKIT",
                    zaman=datetime.combine(bugun() + timedelta(days=1), simdi().time()))
