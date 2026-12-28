"""PAKET: birden çok ürün ve hizmetin tek fiyatla satılması (ör. 1+1 daire paketi).

CLAUDE.md §5 PAKET:
- Paket = ad + fiyat + içindekiler (ürün/hizmet ve adedi). Renk pakette değil satışta seçilir.
- Aynı sıradaki ürünler birbirinin yerine geçer ("3+1 koltuk VEYA köşe"): satışta biri seçilir.
- Satışta paket içindeki ürünlere açılır: her ürün `islem_satirlari`'na ayrı satır olur, stoktan
  ayrı düşer, kendi maliyeti yazılır. Fişte tek kalem görünür (paketin adı ve fiyatı, altında
  fiyatsız içindekiler).
- Paket fiyatı satırlara satış fiyatları oranında dağıtılır (`fiyat_dagit`); satırların toplamı
  paket fiyatına kuruşu kuruşuna eşittir. Raporlar bu yüzden ek kurala gerek duymaz.
- Paket sonradan değişse de satılmış paketin adı, fiyatı ve içindekiler değişmez.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, SatirGirdisi, YazmaPaketi, aktif_mi, kilitli, log_satiri, metin,
    tamsayi, tutar, zorunlu,
)
from utils.para import tl, yuvarla
from utils.tarih import iso_zaman


@dataclass
class PaketUrunu:
    urun_id: str
    ad: str
    adet: int                                     # 1 pakette kaç adet
    renkler: list[stok.VaryantSatiri] = field(default_factory=list)   # satıştaki renkleri

    @property
    def hizmet(self) -> bool:
        return any(v.hizmet for v in self.renkler)

    @property
    def maliyet(self) -> Decimal:
        """1 pakete düşen maliyet (renklerin en pahalısı)."""
        return yuvarla(max((v.alis_fiyat for v in self.renkler), default=SIFIR) * self.adet)

    @property
    def satis_tutari(self) -> Decimal:
        return yuvarla(max((v.satis_fiyat for v in self.renkler), default=SIFIR) * self.adet)


@dataclass
class Paket:
    paket_id: str
    ad: str
    fiyat: Decimal
    aciklama: str
    aktif: bool
    kalemler: list[list[PaketUrunu]]   # her kalem: birbirinin yerine geçen ürünler

    @property
    def maliyet(self) -> Decimal:
        """Bir paketin maliyeti; seçenekli kalemde en pahalı seçenek sayılır."""
        return sum((max(u.maliyet for u in k) for k in self.kalemler), SIFIR)

    @property
    def ayri_satis(self) -> Decimal:
        """İçindekiler tek tek satılsa tutarı (seçenekli kalemde en pahalısı)."""
        return sum((max(u.satis_tutari for u in k) for k in self.kalemler), SIFIR)

    def hazir_adet(self) -> tuple[int, str]:
        """Depodaki ürünlerle çıkabilecek paket sayısı ve ilk biten ürün (stoklu ürün yoksa 0, "")."""
        en_az, biten = None, ""
        for k in self.kalemler:
            if any(u.hizmet for u in k):
                continue
            n = sum(max(v.stok, 0) // u.adet for u in k for v in u.renkler)
            if en_az is None or n < en_az:
                en_az, biten = n, " / ".join(u.ad for u in k)
        return en_az or 0, biten


def paketler(repo: Repo, *, yalniz_aktif: bool = False) -> list[Paket]:
    """Silinmemiş paketler, ada göre. Silinen ürün paketin içinde görünmez; pasif ürün ya da
    rengi kalmayan ürün `renkler` boş olarak döner (satışta seçilemez)."""
    adlar = {str(u["urun_id"]): metin(u["ad"]) for u in stok.urunler(repo)}
    renkler: dict[str, list[stok.VaryantSatiri]] = {}
    for v in stok.varyant_listesi(repo, sadece_aktif=True):
        renkler.setdefault(v.urun_id, []).append(v)
    icerik: dict[str, dict[int, list[PaketUrunu]]] = {}
    for k in repo.read(schema.PAKET_KALEMLERI):
        uid = str(k["urun_id"])
        if aktif_mi(k["aktif"]) and uid in adlar:
            icerik.setdefault(str(k["paket_id"]), {}).setdefault(
                tamsayi(k["sira"], "sıra"), []).append(PaketUrunu(
                    uid, adlar[uid], tamsayi(k["adet"], "adet", en_az=1), renkler.get(uid, [])))
    sonuc = [Paket(str(p["paket_id"]), metin(p["ad"]), yuvarla(p["fiyat"]), metin(p["aciklama"]),
                   aktif_mi(p["aktif"]),
                   [k for _, k in sorted(icerik.get(str(p["paket_id"]), {}).items())])
             for p in repo.read(schema.PAKETLER) if not stok.silindi_mi(p["aktif"])]
    return sorted((p for p in sonuc if p.aktif or not yalniz_aktif),
                  key=lambda p: p.ad.casefold())


def _bul(repo: Repo, paket_id: str) -> Paket:
    p = next((x for x in paketler(repo) if x.paket_id == metin(paket_id)), None)
    if p is None:
        raise IsKuraliHatasi("Paket bulunamadı.")
    return p


@kilitli
def paket_kaydet(repo: Repo, kullanici: str, *, ad: str, fiyat, kalemler, aciklama: str = "",
                 paket_id: str | None = None) -> str:
    """Yeni paket açar ya da (paket_id verilirse) günceller; tek atomik yazım.

    kalemler: [[{"urun_id", "adet"}, …], …] — iç listede birden çok ürün varsa satışta biri
    seçilir. Paketten çıkarılan ürünün satırı silinmez, `aktif` = 0 olur."""
    ad = zorunlu(ad, "Paket adı")
    bedel = tutar(fiyat, "Paket fiyatı")
    if any(p.ad.casefold() == ad.casefold() and p.paket_id != paket_id for p in paketler(repo)):
        raise IsKuraliHatasi(f"'{ad}' adında bir paket zaten var.")
    urunler = {str(u["urun_id"]): metin(u["ad"]) for u in stok.urunler(repo)}
    istenen: dict[str, tuple[int, int]] = {}   # urun_id → (sıra, adet)
    for sira, kalem in enumerate((k for k in kalemler or [] if k), start=1):
        for u in kalem:
            uid = metin(u.get("urun_id"))
            if uid not in urunler:
                raise IsKuraliHatasi("Paketteki bir ürün bulunamadı.")
            if uid in istenen:
                raise IsKuraliHatasi(f"{urunler[uid]} pakette iki kez var; adedini artırın.")
            istenen[uid] = (sira, tamsayi(u.get("adet"), f"{urunler[uid]} adedi", en_az=1))
    if not istenen:
        raise IsKuraliHatasi("Pakete en az bir ürün ekleyin.")

    p = YazmaPaketi()
    if paket_id:
        _bul(repo, paket_id)
        p.guncelle(schema.PAKETLER, paket_id,
                   {"ad": ad, "fiyat": bedel, "aciklama": metin(aciklama)})
    else:
        paket_id = yeni_id("paket")
        p.ekle(schema.PAKETLER, {"paket_id": paket_id, "ad": ad, "fiyat": bedel,
                                 "aciklama": metin(aciklama), "aktif": 1,
                                 "olusturma": iso_zaman()})
    for k in repo.read(schema.PAKET_KALEMLERI):
        if str(k["paket_id"]) != paket_id or not aktif_mi(k["aktif"]):
            continue
        yeni_hali = istenen.pop(str(k["urun_id"]), None)
        if yeni_hali is None:
            p.guncelle(schema.PAKET_KALEMLERI, str(k["kalem_id"]), {"aktif": 0})
        elif yeni_hali != (tamsayi(k["sira"], "sıra"), tamsayi(k["adet"], "adet")):
            p.guncelle(schema.PAKET_KALEMLERI, str(k["kalem_id"]),
                       {"sira": yeni_hali[0], "adet": yeni_hali[1]})
    for uid, (sira, adet) in istenen.items():
        p.ekle(schema.PAKET_KALEMLERI, {
            "kalem_id": yeni_id("paket_kalem"), "paket_id": paket_id, "sira": sira,
            "urun_id": uid, "adet": adet, "aktif": 1})
    p.ekle(schema.LOG, log_satiri(kullanici, "PAKET_KAYDET", paket_id, f"{ad} · {tl(bedel)}"))
    p.yaz(repo)
    return paket_id


def _durum_yaz(repo: Repo, kullanici: str, paket_id: str, deger: int, eylem: str) -> None:
    pk = _bul(repo, paket_id)
    p = YazmaPaketi()
    p.guncelle(schema.PAKETLER, pk.paket_id, {"aktif": deger})
    p.ekle(schema.LOG, log_satiri(kullanici, eylem, pk.paket_id, pk.ad))
    p.yaz(repo)


@kilitli
def paket_aktiflik(repo: Repo, kullanici: str, paket_id: str, aktif: bool) -> None:
    _durum_yaz(repo, kullanici, paket_id, int(aktif),
               "PAKET_AKTIFLESTIR" if aktif else "PAKET_PASIFLESTIR")


@kilitli
def paket_sil(repo: Repo, kullanici: str, paket_id: str) -> None:
    """Paket listelerden kalkar (aktif = -1; kayıt silinmez). İçindeki ürünler ve eski
    satışlar değişmez."""
    _durum_yaz(repo, kullanici, paket_id, stok.SILINDI, "PAKET_SIL")


# ---------------------------------------------------------------------------
# Satış
# ---------------------------------------------------------------------------
@dataclass
class SatisPaketi:
    satis_paket_id: str
    paket_id: str
    ad: str
    adet: int
    fiyat: Decimal   # 1 paketin fiyatı

    @property
    def tutar(self) -> Decimal:
        return yuvarla(self.fiyat * self.adet)


def fiyat_dagit(fiyat: Decimal, kalemler: list[tuple[int, Decimal]]
                ) -> list[list[tuple[int, Decimal]]]:
    """Paket fiyatını (adet, 1 adedin satış fiyatı) kalemlerine oranla böler.

    Her kalem için [(adet, birim fiyat), …] döner; Σ adet × birim = fiyat (kuruş farkı en pahalı
    kalemin bir adedine yazılır; tek adetli kalem yoksa o kalem iki parçaya bölünür).
    Hiçbirinin satış fiyatı yoksa eşit bölünür."""
    toplam = sum((a * f for a, f in kalemler), SIFIR)
    if toplam <= 0:
        kalemler = [(a, Decimal(1)) for a, _ in kalemler]
        toplam = Decimal(sum(a for a, _ in kalemler))
    birimler = [(fiyat * f / toplam).quantize(Decimal("0.01"), ROUND_DOWN) for _, f in kalemler]
    fark = fiyat - sum((a * b for (a, _), b in zip(kalemler, birimler)), SIFIR)
    sonuc = [[(a, b)] for (a, _), b in zip(kalemler, birimler)]
    if fark:
        n = max(range(len(kalemler)), key=lambda i: (kalemler[i][0] == 1 and birimler[i] > 0, birimler[i]))
        a, b = sonuc[n][0]
        sonuc[n] = ([(a - 1, b)] if a > 1 else []) + [(1, b + fark)]
    return sonuc


def ac(repo: Repo, secilenler) -> tuple[list[SatirGirdisi], list[SatisPaketi]]:
    """Satılan paketleri ürün satırlarına açar.

    secilenler: [{"paket_id", "adet", "fiyat", "kalemler": [{"varyant_id", "adet"}]}];
    kalemlerdeki adet 1 paket içindir. İçerik satışta değiştirilebildiği için (ürün çıkarma,
    ekleme) paketin tanımıyla aynı olması beklenmez."""
    satirlar: list[SatirGirdisi] = []
    basliklar: list[SatisPaketi] = []
    if not secilenler:
        return satirlar, basliklar
    varyantlar = {v.varyant_id: v for v in stok.varyant_listesi(repo)}
    for s in secilenler:
        pk = _bul(repo, s.get("paket_id"))
        if not pk.aktif:
            raise IsKuraliHatasi(f"{pk.ad} paketi pasif; satışı yapılamaz.")
        sp = SatisPaketi(yeni_id("satis_paket"), pk.paket_id, pk.ad,
                         tamsayi(s.get("adet"), f"{pk.ad} adedi", en_az=1),
                         tutar(s.get("fiyat"), f"{pk.ad} fiyatı"))
        kalemler: list[tuple[str, int, Decimal]] = []
        for k in s.get("kalemler") or []:
            v = varyantlar.get(metin(k.get("varyant_id")))
            if v is None:
                raise IsKuraliHatasi(f"{pk.ad} paketindeki bir ürün bulunamadı.")
            # Satış fiyatı girilmemiş ürün (yalnızca paketle satılan) alış fiyatıyla pay alır
            kalemler.append((v.varyant_id, tamsayi(k.get("adet"), f"{v.urun_ad} adedi", en_az=1),
                             v.satis_fiyat or v.alis_fiyat))
        if not kalemler:
            raise IsKuraliHatasi(f"{pk.ad} paketinin içi boş; en az bir ürün ekleyin.")
        paylar = fiyat_dagit(sp.fiyat, [(a, f) for _, a, f in kalemler])
        satirlar += [SatirGirdisi(vid, adet * sp.adet, birim, satis_paket_id=sp.satis_paket_id)
                     for (vid, _, _), parcalar in zip(kalemler, paylar)
                     for adet, birim in parcalar]
        basliklar.append(sp)
    return satirlar, basliklar
