"""GİDER: kasa − tutar, gider_kategori zorunlu, cari yok (CLAUDE.md §5)."""
from __future__ import annotations

from datetime import datetime

from core import schema
from core.repo import Repo
from services import aktarim, banka, kart
from services.ortak import (
    IsKuraliHatasi, YazmaPaketi, aktif_mi, islem_servisi, log_satiri, metin, zorunlu,
)
from services.ortak import tutar as tutar_dogrula
from utils.para import tl
from utils.tarih import bugun, iso_zaman


@islem_servisi("GIDER")
def gider(repo: Repo, kullanici: str, *, kategori: str, tutar, odeme_hesabi: str,
          aciklama: str = "", aktarim_cari_id: str | None = None, banka_id: str = "",
          daire_islem_id: str = "", zaman: datetime | None = None, islem_id: str) -> str:
    """odeme_hesabi = CARI: gideri bir cari bizim yerimize ödedi (ona alacak yazılır).
    daire_islem_id: gider bir dairenin (satışın) gideriyse o satış; daire kârından düşer."""
    kategori = zorunlu(kategori, "Gider kategorisi")
    miktar = tutar_dogrula(tutar, "Tutar")
    daire_id = metin(daire_islem_id)
    if daire_id:
        s = repo.find(schema.ISLEMLER, daire_id)
        if s is None or metin(s["tip"]) != "SATIS" or aktif_mi(s["iptal"]):
            raise IsKuraliHatasi("Seçilen daire bulunamadı; satışı silinmiş olabilir.")
    karsi = None
    if aktarim.aktarim_mi(odeme_hesabi):
        hesap = aktarim.CARI
        karsi = aktarim.karsi_cari(repo, aktarim_cari_id)
    else:
        hesap = kart.odeme_hesabi_coz(repo, odeme_hesabi, miktar)
    bid = "" if karsi else banka.hesap_bankasi(repo, hesap, banka_id)
    if zaman and zaman.date() > bugun():
        raise IsKuraliHatasi("Gider tarihi ileri bir gün olamaz.")
    tarih = iso_zaman(zaman) if zaman else iso_zaman()

    p = YazmaPaketi()
    p.ekle(schema.ISLEMLER, {
        "islem_id": islem_id, "tarih": tarih, "tip": "GIDER", "cari_id": "",
        "ara_toplam": miktar, "indirim": 0, "toplam": miktar, "pesinat": 0,
        "odeme_hesabi": hesap, "gider_kategori": kategori,
        "aciklama": metin(aciklama), "kullanici": kullanici, "iptal": 0,
        "daire_islem_id": daire_id,
    })
    if karsi is None:
        kart.cikis_ekle(p, hesap, miktar, tarih=tarih, islem_id=islem_id,
                        aciklama=f"Gider: {kategori}", banka_id=bid)
    else:
        aktarim.hareket_ekle(p, karsi, giris=False, tutar=miktar, tarih=tarih, islem_id=islem_id,
                             aciklama=f"Cariye aktarım: {kategori} gideri")
    yer = f"→ {metin(karsi['ad'])} hesabından" if karsi else kart.hesap_adi(repo, hesap, bid)
    p.ekle(schema.LOG, log_satiri(kullanici, "GIDER", islem_id,
                                  f"{kategori} {tl(miktar)} ({yer})"
                                  + (f", daire gideri (satış {daire_id})" if daire_id else "")))
    p.yaz(repo)
    return islem_id
