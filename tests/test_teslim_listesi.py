"""Dairenin ürün ürün teslim listesi (CLAUDE.md §5 DAİRE)."""
import pytest

from core import schema
from services import iptal, satis, teslimat
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, katalog, musteri
from utils.tarih import bugun


@pytest.fixture
def ev(repo):
    _, a, b = katalog(repo, stoklar=(20, 5))
    iid = satis.acik_hesap_satis(
        repo, K, cari_id=musteri(repo), vade=bugun(),
        satirlar=[{"varyant_id": a, "adet": 4, "birim_fiyat": 1500},
                  {"varyant_id": b, "adet": 1, "birim_fiyat": 650}],
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=None, adres="Örnek Evler 1"))
    [t] = teslimat.bekleyenler(repo)
    s = [str(x["satir_id"]) for x in repo.read(schema.ISLEM_SATIRLARI)]
    return iid, t.teslimat_id, s


def _durumlar(repo):
    [(t, k)] = teslimat.acik_daireler(repo)
    return t.durum, [x.durum for x in k]


def test_isaretsiz_dairede_neden_yazmaz(repo, ev):
    assert _durumlar(repo) == ("BEKLIYOR", ["", ""])
    [(_, k)] = teslimat.acik_daireler(repo)
    assert teslimat.acik_nedenleri(k) == [] and k[0].ad.startswith("4 × ")


def test_isaretleme_yalniz_bilgidir_ve_nedeni_yazar(repo, ev):
    _, tid, (s1, s2) = ev
    once = {x: repo.read(x) for x in (schema.STOK_HAREKETLERI, schema.CARI_HAREKETLERI,
                                      schema.KASA_HAREKETLERI, schema.TAKSITLER)}
    teslimat.kalemleri_isaretle(repo, K, tid, {s1: ("TESLIM", "yok sayılır"), s2: ("EKSIK", "ayağı kırık")})
    [(_, k)] = teslimat.acik_daireler(repo)
    assert [(x.durum, x.notu) for x in k] == [("TESLIM", ""), ("EKSIK", "ayağı kırık")]
    n = teslimat.acik_nedenleri(k)
    assert n[0][1] == "1 / 2 ürün teslim edildi"
    assert n[1][0] == "EKSIK" and "ayağı kırık" in n[1][1] and len(n) == 2
    assert all(repo.read(x) == v for x, v in once.items())
    log = repo.read(schema.LOG)[-1]
    assert log["eylem"] == "TESLIM_LISTESI" and "kırık" not in log["detay"]


def test_eksigi_kalan_teslim_edilmis_daire_acik_gorunur(repo, ev):
    iid, tid, (s1, s2) = ev
    teslimat.kalemleri_isaretle(repo, K, tid, {s1: ("HAZIR", ""), s2: ("EKSIK", "")})
    teslimat.teslim_edildi(repo, K, tid)
    assert _durumlar(repo) == ("TESLIM_EDILDI", ["TESLIM", "EKSIK"])
    teslimat.teslimi_geri_al(repo, K, tid)
    assert _durumlar(repo) == ("BEKLIYOR", ["HAZIR", "EKSIK"])       # eski durumlar döner
    teslimat.teslim_edildi(repo, K, tid)
    teslimat.kalemleri_isaretle(repo, K, tid, {s2: ("TESLIM", "")})
    assert teslimat.acik_daireler(repo) == []


def test_satis_silinince_kalkar_ve_isaretlenemez(repo, ev):
    iid, tid, (_, s2) = ev
    teslimat.kalemleri_isaretle(repo, K, tid, {s2: ("EKSIK", "")})
    teslimat.teslim_edildi(repo, K, tid)
    iptal.iptal_et(repo, K, iid, "")
    assert teslimat.acik_daireler(repo) == []
    with pytest.raises(IsKuraliHatasi):
        teslimat.kalemleri_isaretle(repo, K, tid, {s2: ("TESLIM", "")})


@pytest.mark.parametrize("degisen", [{}, {"STR-YOK": ("HAZIR", "")}, {None: ("BOZUK", "")}])
def test_hatali_isaretleme_engellenir(repo, ev, degisen):
    _, tid, (s1, _) = ev
    with pytest.raises(IsKuraliHatasi):
        teslimat.kalemleri_isaretle(repo, K, tid, {k or s1: v for k, v in degisen.items()})
    assert _durumlar(repo) == ("BEKLIYOR", ["", ""])
