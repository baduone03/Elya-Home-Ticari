"""DAİRE: teslim takibi ve daire başına kâr (CLAUDE.md §5 DAİRE).

Kayıt satışla birlikte (services/satis.py) ya da sonradan (`daire_kaydet`) açılır; `adres`
kolonu dairenin adıdır ("Park Evleri B-12"). Kâr saklanmaz, hesaplanır (`daireler`).
Log'a daire/adres/telefon YAZILMAZ.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from core import schema
from core.ids import yeni_id
from core.repo import Repo
from services import dokum, stok
from services.ortak import (
    SIFIR, IsKuraliHatasi, YazmaPaketi, aktif_mi, kilitli, log_satiri, metin, tamsayi, zorunlu,
)
from utils.para import tl, yuvarla
from utils.tarih import bugun as bugun_, gosterim, iso_tarih, tarih_coz

DURUM_AD = {"BEKLIYOR": "Bekliyor", "TESLIM_EDILDI": "Teslim edildi", "IPTAL": "İptal"}
# Dairedeki tek ürünün durumu (islem_satirlari.teslim_durum)
KALEM_DURUM_AD = {"": "Bekliyor", "HAZIR": "Hazır", "TESLIM": "Teslim edildi",
                  "EKSIK": "Eksik / hasarlı"}


@dataclass
class TeslimatSatiri:
    teslimat_id: str
    islem_id: str
    cari_id: str
    cari_ad: str
    telefon: str
    planlanan_tarih: date | None
    adres: str
    montaj: bool
    durum: str
    notlar: str
    teslim_tarihi: date | None = None

    @property
    def bekliyor(self) -> bool:
        return self.durum == "BEKLIYOR"

    def gecikmis(self, bugun: date) -> bool:
        return bool(self.bekliyor and self.planlanan_tarih and self.planlanan_tarih < bugun)

    def kalan_gun(self, bugun: date) -> str:
        """Bekleyen teslimin günlük dille durumu: "3 gün kaldı", "Bugün", "2 gün gecikti"."""
        if self.planlanan_tarih is None:
            return "Tarih verilmedi"
        n = (self.planlanan_tarih - bugun).days
        if n < 0:
            return f"{-n} gün gecikti"
        return {0: "Bugün", 1: "Yarın"}.get(n, f"{n} gün kaldı")


def teslimatlar(repo: Repo, *, durum: str | None = None) -> list[TeslimatSatiri]:
    """Teslimatlar planlanan tarih sırasıyla (en yakın/geçmiş önce)."""
    cariler = {str(c["cari_id"]): c for c in repo.read(schema.CARILER)}
    sonuc = []
    for t in repo.read(schema.TESLIMATLAR):
        if durum and metin(t["durum"]) != durum:
            continue
        c = cariler.get(str(t["cari_id"]), {})
        sonuc.append(TeslimatSatiri(
            teslimat_id=str(t["teslimat_id"]), islem_id=str(t["islem_id"]),
            cari_id=str(t["cari_id"]), cari_ad=metin(c.get("ad")) or "(cari bulunamadı)",
            telefon=metin(c.get("telefon")), planlanan_tarih=tarih_coz(t["planlanan_tarih"]),
            adres=metin(t["adres"]), montaj=aktif_mi(t["montaj"]), durum=metin(t["durum"]),
            notlar=metin(t["notlar"]), teslim_tarihi=tarih_coz(t.get("teslim_tarihi")),
        ))
    sonuc.sort(key=lambda t: (t.planlanan_tarih or date.max, t.teslimat_id))
    return sonuc


def bekleyenler(repo: Repo) -> list[TeslimatSatiri]:
    return teslimatlar(repo, durum="BEKLIYOR")


def bu_haftaki_teslimatlar(repo: Repo, bugun: date | None = None) -> list[TeslimatSatiri]:
    """Bekleyen ve planlanan tarihi bugünden itibaren 7 gün içinde olanlar;
    tarihi geçmiş ama hâlâ bekleyenler de (gecikmiş olarak) dahildir."""
    g = bugun or bugun_()
    return [t for t in bekleyenler(repo)
            if t.planlanan_tarih and t.planlanan_tarih <= g + timedelta(days=6)]


def _vadeyi_tasi(p: YazmaPaketi, repo: Repo, islem_id, planlanan=None, teslim=None) -> None:
    """Teslim günü değişince satışın ödeme vadesi de onunla kayar (fişteki son ödeme tarihiyle
    aynı kalır). Fişinde vade yazmayan ya da birden çok taksitli satışa dokunmaz."""
    s = repo.find(schema.ISLEMLER, str(islem_id))
    gun = tamsayi(s.get("vade_gun"), "vade") if s else 0
    taksitler = [t for t in repo.read(schema.TAKSITLER) if str(t["islem_id"]) == str(islem_id)]
    if gun and len(taksitler) == 1 and metin(taksitler[0]["durum"]) != "IPTAL":
        vade = dokum.vade_baslangici(s["tarih"], planlanan, teslim) + timedelta(days=gun)
        p.guncelle(schema.TAKSITLER, str(taksitler[0]["taksit_id"]), {"vade": iso_tarih(vade)})


@kilitli
def teslim_edildi(repo: Repo, kullanici: str, teslimat_id: str) -> None:
    t = repo.find(schema.TESLIMATLAR, teslimat_id)
    if t is None:
        raise IsKuraliHatasi("Teslimat bulunamadı.")
    if metin(t["durum"]) != "BEKLIYOR":
        raise IsKuraliHatasi(
            f"Bu teslimat zaten '{DURUM_AD.get(metin(t['durum']), t['durum'])}' durumunda.")
    p = YazmaPaketi()
    p.guncelle(schema.TESLIMATLAR, teslimat_id,
               {"durum": "TESLIM_EDILDI", "teslim_tarihi": iso_tarih(bugun_())})
    _vadeyi_tasi(p, repo, t["islem_id"], teslim=bugun_())
    p.ekle(schema.LOG, log_satiri(
        kullanici, "TESLIM_EDILDI", teslimat_id,
        f"İşlem {t['islem_id']}" + (" (montajlı)" if aktif_mi(t["montaj"]) else "")))
    p.yaz(repo)


@kilitli
def teslimi_geri_al(repo: Repo, kullanici: str, teslimat_id: str) -> None:
    """Yanlışlıkla "teslim edildi" denen daireyi yeniden bekleyenlere alır."""
    t = repo.find(schema.TESLIMATLAR, teslimat_id)
    if t is None or metin(t["durum"]) != "TESLIM_EDILDI":
        raise IsKuraliHatasi("Teslim edilmiş daire bulunamadı.")
    p = YazmaPaketi()
    p.guncelle(schema.TESLIMATLAR, teslimat_id, {"durum": "BEKLIYOR", "teslim_tarihi": ""})
    _vadeyi_tasi(p, repo, t["islem_id"], t["planlanan_tarih"])
    p.ekle(schema.LOG, log_satiri(kullanici, "TESLIM_GERI_AL", teslimat_id,
                                  f"İşlem {t['islem_id']}"))
    p.yaz(repo)


@kilitli
def daire_kaydet(repo: Repo, kullanici: str, *, islem_id: str, daire: str,
                 tarih: date | None = None) -> str:
    """Satışın dairesini ve planlanan teslim gününü yazar; dairesi yoksa açar."""
    daire = zorunlu(daire, "Daire")
    s = repo.find(schema.ISLEMLER, metin(islem_id))
    if s is None or metin(s["tip"]) != "SATIS" or aktif_mi(s["iptal"]):
        raise IsKuraliHatasi("Satış bulunamadı; silinmiş olabilir.")
    if not metin(s["cari_id"]):
        raise IsKuraliHatasi("Müşterisi olmayan satışa daire yazılamaz.")
    iid, gun = str(s["islem_id"]), iso_tarih(tarih) if tarih else ""
    p = YazmaPaketi()
    eski = next((t for t in repo.read(schema.TESLIMATLAR) if str(t["islem_id"]) == iid), None)
    if eski:
        tid = str(eski["teslimat_id"])
        p.guncelle(schema.TESLIMATLAR, tid, {"adres": daire, "planlanan_tarih": gun})
    else:
        tid = yeni_id("teslimat")
        p.ekle(schema.TESLIMATLAR, {
            "teslimat_id": tid, "islem_id": iid, "cari_id": s["cari_id"],
            "planlanan_tarih": gun, "adres": daire, "montaj": 0, "durum": "BEKLIYOR",
            "notlar": ""})
    _vadeyi_tasi(p, repo, iid, gun, (eski or {}).get("teslim_tarihi"))
    p.ekle(schema.LOG, log_satiri(kullanici, "DAIRE_KAYDET", tid, f"Satış {iid}"))
    p.yaz(repo)
    return tid


# ---------------------------------------------------------------------------
# Ürün ürün teslim listesi
# ---------------------------------------------------------------------------
@dataclass
class TeslimKalemi:
    satir_id: str
    urun: str
    adet: int
    durum: str          # KALEM_DURUM_AD anahtarı
    notu: str

    @property
    def ad(self) -> str:
        return f"{self.adet} × {self.urun}" if self.adet > 1 else self.urun


def teslim_kalemleri(repo: Repo, satislar: dict[str, bool]) -> dict[str, list[TeslimKalemi]]:
    """satislar: islem_id → daire teslim edildi mi. Teslim edilen dairede eksik / hasarlı
    işaretlenmemiş her ürün teslim edilmiş sayılır (kayıt değişmez; teslim geri alınınca
    ürünler eski durumuna döner)."""
    ad = {v.varyant_id: v.ad for v in stok.varyant_listesi(repo)} if satislar else {}
    sonuc: dict[str, list[TeslimKalemi]] = {i: [] for i in satislar}
    for s in repo.read(schema.ISLEM_SATIRLARI) if satislar else []:
        iid = str(s["islem_id"])
        if iid not in satislar:
            continue
        durum = metin(s.get("teslim_durum"))
        if durum not in KALEM_DURUM_AD:      # tabloda elle bozulmuşsa
            durum = ""
        if satislar[iid] and durum != "EKSIK":
            durum = "TESLIM"
        sonuc[iid].append(TeslimKalemi(
            str(s["satir_id"]), ad.get(str(s["varyant_id"]), "(ürün bulunamadı)"),
            tamsayi(s["adet"], "adet"), durum, metin(s.get("teslim_notu"))))
    return sonuc


def _adlar(kalemler: list[TeslimKalemi], en_cok: int = 3) -> str:
    adlar = [k.ad + (f" ({k.notu})" if k.notu else "") for k in kalemler[:en_cok]]
    fazla = len(kalemler) - en_cok
    return ", ".join(adlar) + (f" ve {fazla} ürün daha" if fazla > 0 else "")


def acik_nedenleri(kalemler: list[TeslimKalemi]) -> list[tuple[str, str]]:
    """Dairenin neden açık olduğu: (durum, metin). Hiç ürün işaretlenmemişse boştur."""
    if not any(k.durum for k in kalemler):
        return []
    gruplar = {d: [k for k in kalemler if k.durum == d] for d in KALEM_DURUM_AD}
    sonuc = [(d, f"{ad}: {_adlar(gruplar[d])}")
             for d, ad in (("EKSIK", "Eksik / hasarlı"), ("", "Bekliyor"), ("HAZIR", "Hazır"))
             if gruplar[d]]
    return [("TESLIM", f"{len(gruplar['TESLIM'])} / {len(kalemler)} ürün teslim edildi")] + sonuc


def acik_daireler(repo: Repo) -> list[tuple[TeslimatSatiri, list[TeslimKalemi]]]:
    """Teslim bekleyenler; ardından teslim edilmiş ama eksik / hasarlı ürünü kalmış daireler."""
    gecerli = {str(i["islem_id"]) for i in repo.read(schema.ISLEMLER) if not aktif_mi(i["iptal"])}
    liste = [t for t in teslimatlar(repo) if t.durum != "IPTAL" and t.islem_id in gecerli]
    kalemler = teslim_kalemleri(repo, {t.islem_id: not t.bekliyor for t in liste})
    return ([(t, kalemler[t.islem_id]) for t in liste if t.bekliyor]
            + [(t, kalemler[t.islem_id]) for t in liste if not t.bekliyor
               and any(k.durum == "EKSIK" for k in kalemler[t.islem_id])])


@kilitli
def kalemleri_isaretle(repo: Repo, kullanici: str, teslimat_id: str,
                       degisen: dict[str, tuple[str, str]]) -> int:
    """degisen: satir_id → (durum, not). Yalnızca bilgidir: stok, kasa ve cari değişmez."""
    t = repo.find(schema.TESLIMATLAR, teslimat_id)
    s = repo.find(schema.ISLEMLER, str(t["islem_id"])) if t else None
    if s is None or aktif_mi(s["iptal"]) or metin(t["durum"]) == "IPTAL":
        raise IsKuraliHatasi("Daire bulunamadı; satışı silinmiş olabilir.")
    if not degisen:
        raise IsKuraliHatasi("Değişen ürün yok.")
    satirlar = {str(x["satir_id"]) for x in repo.read(schema.ISLEM_SATIRLARI)
                if str(x["islem_id"]) == str(t["islem_id"])}
    p = YazmaPaketi()
    for sid, (durum, notu) in degisen.items():
        if sid not in satirlar:
            raise IsKuraliHatasi("Ürün bu dairede bulunamadı.")
        if durum not in KALEM_DURUM_AD:
            raise IsKuraliHatasi("Geçersiz ürün durumu.")
        p.guncelle(schema.ISLEM_SATIRLARI, sid, {
            "teslim_durum": durum, "teslim_notu": metin(notu) if durum == "EKSIK" else ""})
    p.ekle(schema.LOG, log_satiri(kullanici, "TESLIM_LISTESI", teslimat_id,
                                  f"İşlem {t['islem_id']}: {len(degisen)} ürün işaretlendi"))
    p.yaz(repo)
    return len(degisen)


# ---------------------------------------------------------------------------
# Daire başına kâr
# ---------------------------------------------------------------------------
@dataclass
class Daire:
    teslimat: TeslimatSatiri
    fis_no: str
    satis_tarihi: date | None
    satis: Decimal                       # satışın toplamı
    maliyet: Decimal                     # Σ birim_maliyet × adet (satıldığı günkü)
    maliyetsiz: int                      # alış fiyatı girilmeden satılmış ürün sayısı
    bakiye: Decimal                      # müşterinin hesabı (+ bize borçlu)
    iade: Decimal                        # müşterinin satış iadeleri (kârdan düşülmez)
    giderler: list[tuple[str, str, Decimal]] = field(default_factory=list)  # ad, açıklama, tutar

    @property
    def ad(self) -> str:
        return self.teslimat.adres

    @property
    def etiket(self) -> str:
        return f"{self.ad} · {self.teslimat.cari_ad}"

    @property
    def gider(self) -> Decimal:
        return sum((t for _, _, t in self.giderler), SIFIR)

    @property
    def kar(self) -> Decimal:
        return yuvarla(self.satis - self.maliyet - self.gider)


def daireler(repo: Repo) -> list[Daire]:
    """Satışı silinmemiş daireler: önce bekleyenler (en yakın teslim önce), sonra teslim
    edilenler (en yeni önce). Satış iadesi daireye bağlı olmadığı için kârdan düşülmez."""
    islemler = {str(i["islem_id"]): i for i in repo.read(schema.ISLEMLER)
                if not aktif_mi(i["iptal"])}
    liste = [t for t in teslimatlar(repo) if t.islem_id in islemler and t.durum != "IPTAL"]
    if not liste:
        return []
    idler = {t.islem_id for t in liste}
    hizmet = {v.varyant_id for v in stok.varyant_listesi(repo) if v.hizmet}
    maliyet: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    maliyetsiz: dict[str, set[str]] = defaultdict(set)
    for s in repo.read(schema.ISLEM_SATIRLARI):
        iid = str(s["islem_id"])
        if iid in idler:
            birim = yuvarla(s["birim_maliyet"])
            maliyet[iid] += birim * tamsayi(s["adet"], "adet")
            if not birim and str(s["varyant_id"]) not in hizmet:
                maliyetsiz[iid].add(str(s["varyant_id"]))
    giderler: dict[str, list] = defaultdict(list)
    iade: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    for i in islemler.values():
        if metin(i["tip"]) == "SATIS_IADE":
            iade[str(i["cari_id"])] += yuvarla(i["toplam"])
        if metin(i.get("daire_islem_id")) in idler:
            giderler[metin(i["daire_islem_id"])].append(
                (metin(i["gider_kategori"]), metin(i["aciklama"]), yuvarla(i["toplam"])))
    bakiye: dict[str, Decimal] = defaultdict(lambda: SIFIR)
    for h in repo.read(schema.CARI_HAREKETLERI):
        bakiye[str(h["cari_id"])] += yuvarla(h["borc"]) - yuvarla(h["alacak"])
    fis_no = dokum.fis_numaralari(repo)
    sonuc = [Daire(
        teslimat=t, fis_no=fis_no.get(t.islem_id, ""),
        satis_tarihi=tarih_coz(islemler[t.islem_id]["tarih"]),
        satis=yuvarla(islemler[t.islem_id]["toplam"]), maliyet=yuvarla(maliyet[t.islem_id]),
        maliyetsiz=len(maliyetsiz[t.islem_id]), bakiye=yuvarla(bakiye[t.cari_id]),
        iade=yuvarla(iade[t.cari_id]), giderler=giderler[t.islem_id]) for t in liste]
    teslim = [d for d in sonuc if not d.teslimat.bekliyor]
    teslim.sort(key=lambda d: d.teslimat.teslim_tarihi or d.satis_tarihi or date.min, reverse=True)
    return [d for d in sonuc if d.teslimat.bekliyor] + teslim


def dairesiz_satislar(repo: Repo) -> dict[str, str]:
    """Dairesi yazılmamış geçerli satışlar, en yeni önce: işlem kimliği → "0012 · Müşteri …"."""
    var = {str(t["islem_id"]) for t in repo.read(schema.TESLIMATLAR)}
    ad = {str(c["cari_id"]): metin(c["ad"]) for c in repo.read(schema.CARILER)}
    fis_no = dokum.fis_numaralari(repo)
    satislar = [i for i in repo.read(schema.ISLEMLER)
                if metin(i["tip"]) == "SATIS" and not aktif_mi(i["iptal"])
                and metin(i["cari_id"]) and str(i["islem_id"]) not in var]
    satislar.sort(key=lambda i: str(i["tarih"]), reverse=True)
    return {str(i["islem_id"]): f"{fis_no.get(str(i['islem_id']), '')} · "
            f"{ad.get(str(i['cari_id']), '?')} · {gosterim(i['tarih'])} · {tl(i['toplam'])}"
            for i in satislar}
