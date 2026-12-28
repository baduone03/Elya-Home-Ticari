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
from services import alis, cari, gider, satis, stok, tahsilat  # noqa: E402
from utils.tarih import bugun  # noqa: E402

KULLANICI = "demo-veri"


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
        {"varyant_id": v["hali"], "adet": 5, "birim_fiyat": 1800}])
    satis.pesin_satis(repo, k, odeme_hesabi="POS", satirlar=[
        {"varyant_id": v["masa"], "adet": 1, "birim_fiyat": 9800}])
    satis.taksitli_satis(
        repo, k, cari_id=m1, pesinat=6000, pesinat_hesabi="NAKIT", taksit_sayisi=6,
        ilk_vade=g - timedelta(days=40),
        satirlar=[{"varyant_id": v["yatak"], "adet": 1, "birim_fiyat": 15500},
                  {"varyant_id": v["gardirop"], "adet": 1, "birim_fiyat": 13800}],
        teslimat=satis.TeslimatGirdisi(planlanan_tarih=g + timedelta(days=2), montaj=True))
    satis.acik_hesap_satis(repo, k, cari_id=m2, vade=g + timedelta(days=3),
                           satirlar=[{"varyant_id": v["koltuk_krem"], "adet": 1, "birim_fiyat": 24500}])
    tahsilat.tahsilat(repo, k, cari_id=m1, tutar=5000, odeme_hesabi="BANKA")
    gider.gider(repo, k, kategori="Elektrik", tutar=1850, odeme_hesabi="BANKA")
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
