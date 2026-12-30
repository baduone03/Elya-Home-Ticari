"""TEKLİF: hazır paketten müşteriye özel fiyat teklifi (CLAUDE.md §5 TEKLİF).

- Teklif yalnızca `teklifler` ve `teklif_kalemleri` sekmelerine yazılır; stok, kasa, cari ve
  raporlara DOKUNMAZ. Ürün adları ve farklar teklif günündeki haliyle saklanır.
- Fiyat = paket fiyatı + farklar. Ürün değişince satış fiyatları arasındaki fark, eklenen ürünün
  satış fiyatı eklenir; çıkarılan ürün paketin içindeki payı kadar düşer (`hesapla`).
- Müşteri onaylayınca kalemler satış formuna aktarılır; satış kaydedilince teklif satışa bağlanır
  (`satisa_bagla`, aynı atomik yazım). Satış silinirse teklif yeniden bekler.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from core import schema
from core.repo import Repo
from core.ids import yeni_id
from services import cari, dokum, paket, stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, cari_silindi_mi, kilitli, log_satiri, metin,
    tamsayi, tutar, zorunlu,
)
from utils import telefon as telefon_
from utils.para import tl, yuvarla
from utils.tarih import bugun as bugun_, iso_tarih, iso_zaman, tarih_coz

GECERLILIK_GUN = 15
KAPSAM_AD = {"DAHIL": "Fiyata dahil", "HARIC": "Fiyata dahil değil"}
DURUM_AD = {"BEKLIYOR": "Cevap bekliyor", "GECTI": "Süresi geçti", "SATIS": "Satışa döndü",
            "KAPALI": "Kapatıldı"}


# ---------------------------------------------------------------------------
# Fiyat hesabı (kayıt yazmaz)
# ---------------------------------------------------------------------------
@dataclass
class Kalem:
    urun_id: str
    varyant_id: str       # renk belli değilse boş
    ad: str
    adet: int             # 0: paketten çıkarılan ürün (yalnızca farkı yazar)
    fark: Decimal = SIFIR
    fark_adi: str = ""


@dataclass
class Hesap:
    paket: paket.Paket
    kalemler: list[Kalem]
    toplam: Decimal                       # müşteriye verilen fiyat
    uyarilar: list[str] = field(default_factory=list)

    @property
    def hesaplanan(self) -> Decimal:
        return yuvarla(self.paket.fiyat + sum((k.fark for k in self.kalemler), SIFIR))

    @property
    def farklar(self) -> list[tuple[str, Decimal]]:
        return _fark_satirlari(self.paket.fiyat, self.kalemler, self.toplam)


def _fark_satirlari(paket_fiyati: Decimal, kalemler: list[Kalem],
                    toplam: Decimal) -> list[tuple[str, Decimal]]:
    """Paket fiyatından toplama giden satırlar; elle verilen son fiyat "İndirim" olur."""
    satirlar = [(k.fark_adi, k.fark) for k in kalemler if k.fark]
    kalan = toplam - paket_fiyati - sum((t for _, t in satirlar), SIFIR)
    if kalan:
        satirlar.append(("İndirim" if kalan < 0 else "Ek bedel", yuvarla(kalan)))
    return satirlar


def birim_fiyat(renkler: list[stok.VaryantSatiri], varyant_id: str = "") -> Decimal:
    """Seçilen rengin satış fiyatı; renk belli değilse en ucuz renginki."""
    secili = [v.satis_fiyat for v in renkler if v.varyant_id == varyant_id]
    return secili[0] if secili else min((v.satis_fiyat for v in renkler), default=SIFIR)


def degisim_farki(asil: paket.PaketUrunu, renkler: list[stok.VaryantSatiri], adet: int,
                  varyant_id: str = "") -> Decimal | None:
    """Paketteki ürünün yerine başkası verilince fark; fiyatlardan biri girilmemişse None."""
    eski, yeni = birim_fiyat(asil.renkler), birim_fiyat(renkler, varyant_id)
    return yuvarla(yeni * adet - eski * asil.adet) if eski and yeni else None


def _paylar(pk: paket.Paket) -> dict[str, Decimal]:
    """Paket fiyatından 1 adet ürüne düşen pay (asıl ürünler; satıştaki dağıtımla aynı oran)."""
    agirlik = {}
    for k in pk.kalemler:
        u = k[0]
        agirlik[u.urun_id] = (birim_fiyat(u.renkler)
                              or max((v.alis_fiyat for v in u.renkler), default=SIFIR))
    toplam = sum((agirlik[k[0].urun_id] * k[0].adet for k in pk.kalemler), SIFIR)
    return {u: yuvarla(pk.fiyat * a / toplam) if toplam else SIFIR for u, a in agirlik.items()}


def hesapla(repo: Repo, paket_id: str, kalemler: list[dict], son_fiyat=None) -> Hesap:
    """kalemler: [{"urun_id", "varyant_id", "adet", "asil"}]; asil = paketteki hangi ürünün
    yerinde durduğu (kalemin ilk ürünü), sonradan eklenende boş. Listede yeri olmayan paket
    ürünü çıkarılmış sayılır. son_fiyat: pazarlık sonucu verilen fiyat (boşsa hesaplanan)."""
    pk = next((p for p in paket.paketler(repo, yalniz_aktif=True)
               if p.paket_id == metin(paket_id)), None)
    if pk is None:
        raise IsKuraliHatasi("Paket satışta değil; silinmiş ya da pasif olabilir.")
    renkler: dict[str, list[stok.VaryantSatiri]] = {}
    for v in stok.varyant_listesi(repo, sadece_aktif=True):
        renkler.setdefault(v.urun_id, []).append(v)
    asiller = {k[0].urun_id: k[0] for k in pk.kalemler}
    pay = _paylar(pk)
    sonuc, uyarilar, yerlesen, gorulen = [], [], set(), set()
    for g in kalemler:
        uid, vid = metin(g.get("urun_id")), metin(g.get("varyant_id"))
        secenek = renkler.get(uid)
        if not secenek:
            raise IsKuraliHatasi("Teklifteki bir ürün artık satışta değil; çıkarıp yeniden seçin.")
        ad = secenek[0].urun_ad
        secili = next((v for v in secenek if v.varyant_id == vid), None)
        if vid and secili is None:
            raise IsKuraliHatasi(f"{ad} için seçilen renk satışta değil.")
        if uid in gorulen:
            raise IsKuraliHatasi(f"{ad} teklifte iki kez var; adedini artırın.")
        gorulen.add(uid)
        adet = tamsayi(g.get("adet"), f"{ad} adedi", en_az=1)
        k = Kalem(uid, vid, secili.ad if secili else ad, adet)
        fiyat = birim_fiyat(secenek, vid)
        asil = asiller.get(metin(g.get("asil")))
        if asil is None:
            k.fark, k.fark_adi = yuvarla(fiyat * adet), f"{k.ad} (ek)"
            if not fiyat:
                uyarilar.append(f"{ad}: satış fiyatı girilmemiş, fiyata eklenmedi.")
        else:
            if asil.urun_id in yerlesen:
                raise IsKuraliHatasi(f"{asil.ad} yerine iki ürün seçilmiş.")
            yerlesen.add(asil.urun_id)
            if uid != asil.urun_id:
                fark = degisim_farki(asil, secenek, adet, vid)
                if fark is None:
                    uyarilar.append(f"{asil.ad} yerine {ad}: satış fiyatı girilmemiş, fark "
                                    "hesaplanamadı.")
                k.fark, k.fark_adi = fark or SIFIR, f"{k.ad} ({asil.ad} yerine)"
            elif adet < asil.adet:
                k.fark = -yuvarla(pay[uid] * (asil.adet - adet))
                k.fark_adi = f"{ad} ({asil.adet - adet} adet eksik)"
            else:
                k.fark = yuvarla(fiyat * adet - birim_fiyat(asil.renkler) * asil.adet)
                k.fark_adi = (f"{ad} ({adet - asil.adet} adet fazla)" if adet > asil.adet
                              else f"{k.ad} (renk farkı)")
                if adet > asil.adet and not fiyat:
                    uyarilar.append(f"{ad}: satış fiyatı girilmemiş, fiyata eklenmedi.")
        sonuc.append(k)
    if not sonuc:
        raise IsKuraliHatasi("Teklifte en az bir ürün olmalı.")
    for uid, u in asiller.items():
        if uid not in yerlesen:
            sonuc.append(Kalem(uid, "", u.ad, 0, -yuvarla(pay[uid] * u.adet),
                               f"{u.ad} çıkarıldı"))
    h = Hesap(pk, sonuc, SIFIR, uyarilar)
    h.toplam = tutar(son_fiyat, "Son fiyat") if son_fiyat else h.hesaplanan
    if h.toplam <= 0:
        raise IsKuraliHatasi("Teklif fiyatı 0'dan büyük olmalı.")
    return h


# ---------------------------------------------------------------------------
# Kayıt
# ---------------------------------------------------------------------------
@dataclass
class Teklif:
    teklif_id: str
    no: str
    tarih: date
    musteri_id: str
    musteri_ad: str
    telefon: str
    daire: str
    teslim_tarihi: date | None
    gecerlilik: date
    nakliye: str
    montaj: str
    notlar: str
    paket_id: str
    paket_ad: str
    paket_fiyat: Decimal
    toplam: Decimal
    durum: str                  # DURUM_AD anahtarı (süre ve satış durumundan hesaplanır)
    islem_id: str
    kalemler: list[Kalem] = field(default_factory=list)

    @property
    def icerik(self) -> list[str]:
        return dokum.paket_icerigi([(k.ad, k.adet) for k in self.kalemler if k.adet])

    @property
    def farklar(self) -> list[tuple[str, Decimal]]:
        return _fark_satirlari(self.paket_fiyat, self.kalemler, self.toplam)

    @property
    def acik(self) -> bool:
        return self.durum in ("BEKLIYOR", "GECTI")

    @property
    def kapsam(self) -> list[tuple[str, str]]:
        return [("Nakliye", KAPSAM_AD.get(self.nakliye, "")),
                ("Montaj", KAPSAM_AD.get(self.montaj, ""))]


def teklifler(repo: Repo, bugun: date | None = None) -> list[Teklif]:
    """Teklifler, en yeni önce. No kayıt sırasıdır, saklanmaz ("T-0001")."""
    g = bugun or bugun_()
    kalemler: dict[str, list[Kalem]] = {}
    for k in sorted(repo.read(schema.TEKLIF_KALEMLERI), key=lambda k: tamsayi(k["sira"], "sıra")):
        kalemler.setdefault(str(k["teklif_id"]), []).append(Kalem(
            str(k["urun_id"]), metin(k["varyant_id"]), metin(k["ad"]),
            tamsayi(k["adet"], "adet"), yuvarla(k["fark"]), metin(k["fark_adi"])))
    satislar = {str(i["islem_id"]) for i in repo.read(schema.ISLEMLER) if not aktif_mi(i["iptal"])}
    sonuc = []
    for n, t in enumerate(repo.read(schema.TEKLIFLER), start=1):
        gecerlilik = tarih_coz(t["gecerlilik"]) or tarih_coz(t["tarih"])
        satildi = metin(t["islem_id"]) in satislar
        durum = ("SATIS" if satildi else "KAPALI" if metin(t["durum"]) == "KAPALI"
                 else "GECTI" if gecerlilik < g else "BEKLIYOR")
        sonuc.append(Teklif(
            str(t["teklif_id"]), f"T-{n:04d}", tarih_coz(t["tarih"]), metin(t["musteri_id"]),
            metin(t["musteri_ad"]), metin(t["telefon"]), metin(t["daire"]),
            tarih_coz(t["teslim_tarihi"]), gecerlilik, metin(t["nakliye"]), metin(t["montaj"]),
            metin(t["notlar"]), str(t["paket_id"]), metin(t["paket_ad"]),
            yuvarla(t["paket_fiyat"]), yuvarla(t["toplam"]), durum,
            metin(t["islem_id"]) if satildi else "", kalemler.get(str(t["teklif_id"]), [])))
    return sonuc[::-1]


def bul(repo: Repo, teklif_id: str) -> Teklif:
    t = next((t for t in teklifler(repo) if t.teklif_id == metin(teklif_id)), None)
    if t is None:
        raise IsKuraliHatasi("Teklif bulunamadı.")
    return t


@kilitli
def teklif_kaydet(repo: Repo, kullanici: str, *, paket_id: str, kalemler: list[dict],
                  musteri_ad: str = "", telefon: str = "", musteri_id: str = "",
                  daire: str = "", teslim_tarihi: date | None = None,
                  gecerlilik_gun: int = GECERLILIK_GUN, nakliye: str = "DAHIL",
                  montaj: str = "DAHIL", notlar: str = "", son_fiyat=None,
                  teklif_id: str | None = None) -> str:
    """Teklifi yazar; aynı kimlikle ikinci çağrı yeniden yazmaz. Stok/kasa/cari hareketi yok."""
    if teklif_id and repo.find(schema.TEKLIFLER, teklif_id):
        return teklif_id
    if metin(musteri_id):
        c = repo.find(schema.CARILER, metin(musteri_id))
        if c is None or cari_silindi_mi(c) or metin(c["tip"]) != "MUSTERI":
            raise IsKuraliHatasi("Müşteri bulunamadı.")
        musteri_ad, telefon = metin(c["ad"]), metin(c["telefon"])
    ad = zorunlu(musteri_ad, "Müşteri adı")
    if metin(telefon):
        try:
            telefon = telefon_.normalize(telefon)
        except ValueError as e:
            raise IsKuraliHatasi(str(e)) from None
    if nakliye not in KAPSAM_AD or montaj not in KAPSAM_AD:
        raise IsKuraliHatasi("Nakliye ve montajın fiyata dahil olup olmadığını seçin.")
    gun = tamsayi(gecerlilik_gun, "Geçerlilik", en_az=1)
    if gun > 365:
        raise IsKuraliHatasi("Geçerlilik en çok 365 gün olabilir.")
    if teslim_tarihi and teslim_tarihi < bugun_():
        raise IsKuraliHatasi("Tahmini teslim tarihi geçmiş bir gün olamaz.")
    h = hesapla(repo, paket_id, kalemler, son_fiyat)
    tid = teklif_id or yeni_id("teklif")
    p = YazmaPaketi()
    p.ekle(schema.TEKLIFLER, {
        "teklif_id": tid, "tarih": iso_zaman(), "musteri_id": metin(musteri_id),
        "musteri_ad": ad, "telefon": metin(telefon), "daire": metin(daire),
        "teslim_tarihi": iso_tarih(teslim_tarihi) if teslim_tarihi else "",
        "gecerlilik": iso_tarih(bugun_() + timedelta(days=gun)), "nakliye": nakliye,
        "montaj": montaj, "notlar": metin(notlar), "paket_id": h.paket.paket_id,
        "paket_ad": h.paket.ad, "paket_fiyat": h.paket.fiyat, "toplam": h.toplam,
        "durum": "BEKLIYOR", "islem_id": "", "kullanici": kullanici})
    for sira, k in enumerate(h.kalemler, start=1):
        p.ekle(schema.TEKLIF_KALEMLERI, {
            "kalem_id": yeni_id("teklif_kalem"), "teklif_id": tid, "sira": sira,
            "urun_id": k.urun_id, "varyant_id": k.varyant_id, "ad": k.ad, "adet": k.adet,
            "fark": k.fark, "fark_adi": k.fark_adi if k.fark else ""})
    p.ekle(schema.LOG, log_satiri(kullanici, "TEKLIF", tid, f"{h.paket.ad} · {tl(h.toplam)}"))
    p.kontrol = lambda r: r.find(schema.TEKLIFLER, tid) is not None
    p.yaz(repo)
    return tid


@kilitli
def durum_yaz(repo: Repo, kullanici: str, teklif_id: str, *, kapat: bool) -> None:
    """Müşteri vazgeçince teklif kapatılır; gerekirse yeniden açılır. Kayıt silinmez."""
    t = bul(repo, teklif_id)
    if t.durum == "SATIS":
        raise IsKuraliHatasi("Bu teklif satışa dönmüş.")
    p = YazmaPaketi()
    p.guncelle(schema.TEKLIFLER, t.teklif_id, {"durum": "KAPALI" if kapat else "BEKLIYOR"})
    p.ekle(schema.LOG, log_satiri(kullanici, "TEKLIF_KAPAT" if kapat else "TEKLIF_AC",
                                  t.teklif_id, t.no))
    p.yaz(repo)


# ---------------------------------------------------------------------------
# Satışa aktarma
# ---------------------------------------------------------------------------
@kilitli
def musteriyi_hazirla(repo: Repo, kullanici: str, teklif_id: str) -> str:
    """Onaylanan teklifin müşterisi: kayıtlıysa o, aynı ad ve telefonla biri varsa o, yoksa
    yeni müşteri kartı açılır. Cari hareketi yazmaz. cari_id döner."""
    t = bul(repo, teklif_id)
    if t.durum == "SATIS":
        raise IsKuraliHatasi("Bu teklif zaten satışa dönmüş.")
    c = repo.find(schema.CARILER, t.musteri_id) if t.musteri_id else None
    if c and not cari_silindi_mi(c) and metin(c["tip"]) == "MUSTERI":
        return t.musteri_id

    def tel(x):
        try:
            return telefon_.normalize(metin(x)) if metin(x) else ""
        except ValueError:
            return metin(x)
    cid = next((str(c["cari_id"]) for c in cari.ayni_adli_cariler(repo, "MUSTERI", t.musteri_ad)
                if tel(c["telefon"]) == tel(t.telefon)), None)
    cid = cid or cari.cari_ekle(repo, kullanici, tip="MUSTERI", ad=t.musteri_ad,
                                telefon=t.telefon)
    p = YazmaPaketi()
    p.guncelle(schema.TEKLIFLER, t.teklif_id, {"musteri_id": cid})
    p.ekle(schema.LOG, log_satiri(kullanici, "TEKLIF_ONAY", t.teklif_id, t.no))
    p.yaz(repo)
    return cid


def satisa_bagla(repo: Repo, p: YazmaPaketi, teklif_id: str, islem_id: str) -> None:
    """Satışın yazma paketine teklifi ekler (tek atomik yazım). Aynı teklif iki kez satılamaz."""
    if bul(repo, teklif_id).durum == "SATIS":
        raise IsKuraliHatasi("Bu teklif zaten satışa dönmüş; aynı teklif iki kez satılamaz.")
    p.guncelle(schema.TEKLIFLER, metin(teklif_id), {"durum": "BEKLIYOR", "islem_id": islem_id})
