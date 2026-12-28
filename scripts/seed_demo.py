"""SAHTE demo verisi üretir (gerçek müşteri bilgisi içermez).

Kullanım (repo kökünden):
    python scripts/seed_demo.py --kuru        # hiçbir yere yazmaz, yalnızca özet gösterir
    python scripts/seed_demo.py               # .streamlit/secrets.toml'daki TEST tablosuna yazar
                                              # (önce tablo adını gösterir ve onay ister)

Demo modunda örnek veriyle açmak için:
    APP_MODE=demo DEMO_VERI=1 streamlit run app.py

UYARI: Gerçek işletme tablosuna çalıştırmayın; ayrı bir test tablosu kullanın.
"""
from __future__ import annotations

import argparse
import sys
import tomllib
from datetime import timedelta
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

from core import schema  # noqa: E402
from core.repo import MemoryRepo, Repo, SheetsRepo, semayi_hazirla  # noqa: E402
from services import alis, cari, gider, paket, satis, stok, tahsilat  # noqa: E402
from utils.tarih import bugun  # noqa: E402

KULLANICI = "demo-veri"

# Örnek 1+1 daire paketi. Fiyatlar UYDURMADIR. (ad, alış, satış, depoya giren, pakette kaç adet)
PAKET_URUNLERI = (
    ("Buzdolabı 330 Lt Örnek", 13500, 17900, 3, 1),
    ("Çamaşır Makinesi 7 kg Örnek", 9800, 13500, 3, 1),
    ("Bulaşık Makinesi 3 Program Örnek", 8900, 12400, 3, 1),
    ("Cam Ankastre Set Örnek", 7600, 11200, 2, 1),
    ("43 İnç LED TV Örnek", 8200, 11500, 2, 1),
    ("TV Sehpası Örnek", 1900, 3400, 4, 1),
    ("70x80 Masa Örnek", 1700, 3100, 4, 1),
    ("3 Kapaklı Elbise Dolabı Örnek", 6400, 10500, 3, 1),
    ("Komodin Örnek", 800, 1600, 5, 1),
    ("150x200 Sandıklı Baza, Başlık, Yatak Örnek", 9200, 15800, 3, 1),
    ("Halı 4 m² Örnek", 1100, 2100, 4, 1),
    ("Halı 2 m² Örnek", 600, 1200, 8, 2),
    ("Banyo Paspas Takımı Örnek", 180, 400, 6, 1),
    ("Fon Tül Perde Takımı Örnek", 2400, 4500, 3, 1),
    ("Aksesuar Seti Örnek", 700, 1500, 5, 1),
    ("Dekoratif Panel Örnek", 900, 2200, 4, 1),
    ("Sarkıt LED Avize Örnek", 650, 1400, 5, 1),
)


def demo_veri_yukle(repo: Repo) -> dict[str, int]:
    """Sahte ürün, cari ve işlemler ekler. Boş olmayan tabloda çalışmaz."""
    if repo.read(schema.URUNLER) or repo.read(schema.ISLEMLER):
        raise SystemExit("Tabloda zaten veri var; demo verisi yalnızca boş tabloya yüklenir.")
    g = bugun()
    k = KULLANICI
    def urun(ad, alis_f, satis_f, kritik, renk="", ebat="", kategori=""):
        return stok.urun_ekle_tam(repo, k, ad=ad, renk=renk, ebat=ebat, kategori=kategori,
                                  alis_fiyat=alis_f, satis_fiyat=satis_f, kritik_seviye=kritik)

    koltuk = urun("Köşe Koltuk Örnek", 15000, 24500, 2, "Gri", kategori="Salon")
    koltuk_uid = next(x.urun_id for x in stok.varyant_listesi(repo) if x.varyant_id == koltuk)
    v = {
        "koltuk_gri": koltuk,
        "koltuk_krem": stok.varyant_ekle(repo, k, urun_id=koltuk_uid, renk="Krem", ebat="",
                                         alis_fiyat=15000, satis_fiyat=24500, kritik_seviye=2),
        "berjer": urun("Berjer Örnek", 3500, 6200, 2, "Hardal"),
        "yatak": urun("160x200 Baza + Başlık Örnek", 9000, 15500, 2),
        "gardirop": urun("Gardırop 3 Kapılı Örnek", 8000, 13800, 1),
        "masa": urun("Yemek Masası Örnek", 6000, 9800, 1),
        "sandalye": urun("Sandalye Örnek", 900, 1650, 8),
        "tv": urun("TV Ünitesi Örnek", 3200, 5600, 1),
        "sehpa": urun("Orta Sehpa Örnek", 1200, 2300, 2),
        "lamba": urun("Lambader Örnek", 600, 1250, 3),
        "hali": urun("Halı 160x230 Örnek", 1800, 3200, 2),
    }
    uclu = urun("3+1 Koltuk Örnek", 14500, 23500, 1, "Antrasit")
    paketlik = {ad: urun(ad, a, s, 1) for ad, a, s, _, _ in PAKET_URUNLERI}
    temizlik, kurulum = (stok.urun_ekle_tam(repo, k, ad=ad, alis_fiyat=a, satis_fiyat=s, hizmet=True)
                         for ad, a, s in (("Daire Temizliği Örnek", 1500, 2500),
                                          ("Kurulum Örnek", 0, 0)))
    uid = {x.varyant_id: x.urun_id for x in stok.varyant_listesi(repo)}
    stok.varyant_ekle(repo, k, urun_id=uid[uclu], renk="Bej", ebat="", alis_fiyat=14500,
                      satis_fiyat=23500, kritik_seviye=1, acilis_stogu=2)
    paket.paket_kaydet(repo, k, ad="1+1 Daire Paketi Örnek", fiyat=139000, kalemler=[
        *([{"urun_id": uid[paketlik[ad]], "adet": n}] for ad, _, _, _, n in PAKET_URUNLERI),
        [{"urun_id": uid[uclu], "adet": 1}, {"urun_id": koltuk_uid, "adet": 1}],
        [{"urun_id": uid[v["sehpa"]], "adet": 1}], [{"urun_id": uid[v["sandalye"]], "adet": 2}],
        [{"urun_id": uid[temizlik], "adet": 1}], [{"urun_id": uid[kurulum], "adet": 1}]])
    # Telefonlar 0555 000 00 xx: gerçek kişilere ait olmadığı varsayılan sahte numaralar
    m1 = cari.cari_ekle(repo, k, tip="MUSTERI", ad="Örnek Müşteri A", telefon="05550000001",
                        adres="Örnek Mah. Deneme Sk. No:1")
    m2 = cari.cari_ekle(repo, k, tip="MUSTERI", ad="Örnek Müşteri B", telefon="05550000002",
                        adres="Örnek Mah. Deneme Sk. No:2")
    t1 = cari.cari_ekle(repo, k, tip="TEDARIKCI", ad="Örnek Tedarikçi")

    alis.alis(repo, k, cari_id=t1, pesin=False, satirlar=[
        {"varyant_id": v["koltuk_gri"], "adet": 4, "birim_fiyat": 15000},
        {"varyant_id": v["koltuk_krem"], "adet": 3, "birim_fiyat": 15000},
        {"varyant_id": v["berjer"], "adet": 5, "birim_fiyat": 3500},
        {"varyant_id": v["yatak"], "adet": 6, "birim_fiyat": 9000},
        {"varyant_id": v["gardirop"], "adet": 4, "birim_fiyat": 8000},
        {"varyant_id": v["masa"], "adet": 4, "birim_fiyat": 6000},
        {"varyant_id": v["sandalye"], "adet": 24, "birim_fiyat": 900},
        {"varyant_id": v["tv"], "adet": 3, "birim_fiyat": 3200},
        {"varyant_id": v["sehpa"], "adet": 4, "birim_fiyat": 1200},
        {"varyant_id": v["lamba"], "adet": 3, "birim_fiyat": 600},
        {"varyant_id": v["hali"], "adet": 5, "birim_fiyat": 1800},
        {"varyant_id": uclu, "adet": 2, "birim_fiyat": 14500},
        *({"varyant_id": paketlik[ad], "adet": n, "birim_fiyat": a}
          for ad, a, _, n, _ in PAKET_URUNLERI)])
    satis.pesin_satis(repo, k, odeme_hesabi="POS", satirlar=[
        {"varyant_id": v["masa"], "adet": 1, "birim_fiyat": 9800}])
    satis.taksitli_satis(
        repo, k, cari_id=m1, pesinat=6000, pesinat_hesabi="NAKIT", taksit_sayisi=6,
        ilk_vade=g - timedelta(days=40),
        satirlar=[{"varyant_id": v["yatak"], "adet": 1, "birim_fiyat": 15500},
                  {"varyant_id": v["gardirop"], "adet": 1, "birim_fiyat": 13800}],
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=g + timedelta(days=2),
                                       adres="Örnek Park Evleri B-12", montaj=True))
    daire_satisi = satis.acik_hesap_satis(
        repo, k, cari_id=m2, vade=g + timedelta(days=3),
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=g + timedelta(days=9),
                                       adres="Örnek Rezidans A Blok D:5"),
        satirlar=[{"varyant_id": v["koltuk_krem"], "adet": 1, "birim_fiyat": 24500}])
    tahsilat.tahsilat(repo, k, cari_id=m1, tutar=5000, odeme_hesabi="BANKA")
    gider.gider(repo, k, kategori="Elektrik", tutar=1850, odeme_hesabi="BANKA")
    gider.gider(repo, k, kategori="Nakliye", tutar=1500, odeme_hesabi="NAKIT",
                aciklama="Koltuk taşıma", daire_islem_id=daire_satisi)
    return {s: len(repo.read(s)) for s in schema.SEKMELER}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sahte demo verisi yükler.")
    ap.add_argument("--kuru", action="store_true", help="Yazmadan, bellekte deneyip özet göster")
    ap.add_argument("--secrets", default=str(KOK / ".streamlit" / "secrets.toml"))
    args = ap.parse_args(argv)

    if args.kuru:
        r = MemoryRepo()
        semayi_hazirla(r)
        for s, n in demo_veri_yukle(r).items():
            print(f"  {s:<22} {n} satır")
        print("Kuru çalıştırma: hiçbir tabloya yazılmadı.")
        return 0

    with open(args.secrets, "rb") as f:
        secrets = tomllib.load(f)
    repo = SheetsRepo.secretsten(secrets)
    baslik = getattr(repo._ss, "title", "?")
    print(f"Hedef tablo: '{baslik}'")
    print("Bu tabloya SAHTE demo verisi yazılacak. Gerçek işletme tablosu ise İPTAL edin.")
    if input("Devam etmek için tablo adını aynen yazın: ").strip() != baslik:
        print("Onay verilmedi, hiçbir şey yazılmadı.")
        return 1
    semayi_hazirla(repo)
    for s, n in demo_veri_yukle(repo).items():
        print(f"  {s:<22} {n} satır")
    print("Tamam.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
