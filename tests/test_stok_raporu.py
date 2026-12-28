"""Stok > Rapor: model model kalan stok, renk dağılımı, durum ve grafik."""
import pytest

from services import ayarlar, rapor, stok
from tests.yardimci import K
from views.stok_grafik import eksen, grafik_html


def test_stok_raporu_gruplar_durum_ve_siralama(repo):
    stok.urun_ekle_tam(repo, K, ad="70x110 yemek masası", kritik_seviye=3,
                       renkler=[("Hazar", 12), ("Beyaz", 5), ("Ceviz", 2)])
    stok.urun_ekle_tam(repo, K, ad="80x130 masa", kritik_seviye=5, acilis_stogu=9)
    stok.urun_ekle_tam(repo, K, ad="Sandalye A", kritik_seviye=2, acilis_stogu=40)
    stok.urun_ekle_tam(repo, K, ad="Sandalye ayağı", renkler=[("Siyah", 200), ("Krom", 0)])
    bitti = stok.urun_ekle_tam(repo, K, ad="Puf")
    pasif = stok.urun_ekle_tam(repo, K, ad="Eski masa", acilis_stogu=4)
    stok.kalem_aktiflik(repo, K, pasif, False)
    m = {x.ad: x for x in rapor.stok_raporu(repo)}
    assert {a: (x.grup, x.stok, x.durum) for a, x in m.items()} == {
        "70x110 yemek masası": ("Masalar", 19, "KRITIK"),          # Ceviz kritik
        "80x130 masa": ("Masalar", 9, "AZALIYOR"),         # 9 <= 2 x 5
        "Sandalye A": ("Sandalyeler", 40, "YETERLI"),
        "Sandalye ayağı": ("Ayaklar", 200, "SEVIYESIZ"),
        "Puf": ("Koltuk", 0, "KRITIK")}
    assert [(r.ad, r.stok, r.durum) for r in m["70x110 yemek masası"].renkler] == [
        ("Hazar", 12, "YETERLI"), ("Beyaz", 5, "AZALIYOR"), ("Ceviz", 2, "KRITIK")]
    assert [x.ad for x in rapor.stok_raporu(repo)][:3] == ["70x110 yemek masası", "80x130 masa", "Puf"]
    assert bitti


def test_grafik_metni_kacislanir_ve_eksi_stok_bozmaz(repo):
    v = stok.urun_ekle_tam(repo, K, ad="<b>Masa</b>", renkler=[("<i>Mavi", 3), ("Gri", 1)])
    ayarlar.eksi_stok_izni_ayarla(repo, K, True)
    stok.depodan_cikis(repo, K, sebep=stok.ACIK_CIKIS,
                       satirlar=[{"varyant_id": v, "adet": 9}])
    html = grafik_html(rapor.stok_raporu(repo))
    assert "&lt;b&gt;Masa" in html and "<b>Masa" not in html and "&lt;i&gt;Mavi" in html
    assert "width:-" not in html and "<b>-6</b>" in html


@pytest.mark.parametrize("en_cok, beklenen", [
    (0, (1, 1)), (-3, (1, 1)), (4, (4, 1)), (9, (10, 2)), (19, (20, 5)), (47, (50, 10)),
    (240, (250, 50)), (1100, (1500, 500))])
def test_eksen(en_cok, beklenen):
    assert eksen(en_cok) == beklenen


def test_model_cubugu_renk_durumlarina_bolunur(repo):
    stok.urun_ekle_tam(repo, K, ad="Masa", kritik_seviye=3,
                       renkler=[("Hazar", 12), ("Ceviz", 5), ("Gri", 3)])
    ozet = grafik_html(rapor.stok_raporu(repo)).split("<summary>")[1].split("</summary>")[0]
    assert [w.split("%")[0] for w in ozet.split("width:")[1:]] == ["60.00", "25.00", "15.00"]


@pytest.mark.parametrize("grup, adlar", [
    ("Koltuk", ["Köşe Koltuk Takımı", "Berjer", "Köşe", "Çekyat", "Masaj koltuğu", "Üçlü kanepe", "Puf"]),
    ("Yatak odası", ["160x200 baza", "Ortopedik yatak", "Yatak Odası Takımı", "Gardırop 3 kapılı",
                     "Şifonyer", "KOMODİN", "Baza başlığı", "3 Kapaklı Elbise Dolabı"]),
    ("Masalar", ["80x130 masa", "Yemek odası takımı", "Çalışma masası"]),
    ("Sandalyeler", ["Klasik sandalye", "Bar taburesi"]),
    ("Sehpalar", ["Orta sehpa", "ZİGON 3lü"]),
    ("TV ünitesi", ["TV Ünitesi", "TV sehpası"]),
    ("Dolap, konsol", ["Mutfak dolabı", "Kitaplık", "Dresuar", "Ayakkabılık"]),
    ("Aydınlatma", ["Masa lambası", "Lambader", "AVİZE"]),
    ("Halı, perde, tekstil", ["Halı 80x150", "Yatak örtüsü", "Fon perde", "Yorgan", "Fon tül",
                             "Banyo paspas takımı"]),
    ("Beyaz eşya, elektronik", ["Buzdolabı", "Çamaşır makinesi", "Televizyon 43", "43 inç LED TV",
                               "Cam ankastre set"]),
    ("Aksesuar, dekor", ["Duvar saati", "Masa saati", "Yapay çiçek", "Biblo", "Tablo",
                         "Dekoratif panel"]),
    ("Diğer", ["Mdf raf", "Tabloluk"])])
def test_urun_adindan_grup(repo, grup, adlar):
    for ad in adlar:
        stok.urun_ekle_tam(repo, K, ad=ad, acilis_stogu=1)
    assert {m.ad: m.grup for m in rapor.stok_raporu(repo)} == {ad: grup for ad in adlar}
    assert f"<h4>{grup}</h4>" in (h := grafik_html(rapor.stok_raporu(repo))) and h.count("<h4>") == 1


def test_her_grup_grafikte_yer_alir():
    """Rapor grubu listede olmayan ürün grafikte kaybolurdu."""
    assert {g for g, _ in stok.URUN_GRUPLARI} | {"Ayaklar", "Diğer"} == set(rapor.STOK_GRUPLARI)


def test_olculu_modeller_kucukten_buyuge(repo):
    for ad in ("180x200 baza", "90x190 baza", "160x200 yatak", "160 X 200 baza"):
        stok.urun_ekle_tam(repo, K, ad=ad, acilis_stogu=3)
    stok.urun_ekle_tam(repo, K, ad="Şifonyer")            # bitti ama ölçüsüz: en sonda
    assert [x.ad for x in rapor.stok_raporu(repo)] == [
        "90x190 baza", "160 X 200 baza", "160x200 yatak", "180x200 baza", "Şifonyer"]
