"""Cari – banka – kasa bütünlüğü: rastgele karışık işlemler, programdan BAĞIMSIZ tutulan basit
bir defterle her adımda karşılaştırılır (kasa, her banka, yoldaki POS, kart borcu, her cari,
stok) ve ekranların okuduğu dökümler (kasa/banka hareketleri, cari ekstresi, gider listesi,
raporlar, yıl sonu) aynı rakamı vermelidir."""
import random
from collections import Counter
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest

from core import schema
from services import (alis, banka, cari, cari_virman, devir, dokum, fatura_iade, gider, iptal,
                      kart, odeme, rapor, satis, stok, tahsilat)
from services import kasa as kasa_srv
from tests.yardimci import K, katalog, musteri, tedarikci
from utils.tarih import bugun

BAS, SON = date(2020, 1, 1), date(2035, 12, 31)
ORANLAR = [Decimal("0"), Decimal("2.55"), Decimal("6.45")]


def _temiz(c) -> dict:
    return {k: v for k, v in c.items() if v}


class Defter:
    """Beklenen bakiyeler: her işlem yalnızca {hesap: ±tutar} etkisidir; silme tersini ekler."""

    def __init__(self):
        self.b = Counter()
        self.etki: dict[str, dict] = {}

    def ekle(self, iid: str, etki: dict) -> None:
        self.etki[iid] = etki
        for k, v in etki.items():
            self.b[k] += Decimal(v)

    def sil(self, iid: str) -> None:
        for k, v in self.etki.pop(iid).items():
            self.b[k] -= Decimal(v)

    def grup(self, tur: str) -> dict:
        return _temiz({k[1]: v for k, v in self.b.items() if k[0] == tur})

    def tek(self, tur: str) -> Decimal:
        return Decimal(self.b[(tur, "")])


def _karsilastir(r, d: Defter, cariler, bankalar, kk) -> None:
    kasa = rapor.kasa_bakiyeleri(r)
    assert kasa["NAKIT"] == d.tek("kasa") and kasa["POS"] == 0
    assert _temiz(banka.banka_bakiyeleri(r)) == d.grup("banka")
    assert kasa["BANKA"] == sum(d.grup("banka").values())
    yol = Counter()
    for y in rapor.yoldaki_para(r):
        yol[y.banka_id] += y.net
    assert _temiz(yol) == d.grup("yolda")
    assert _temiz(cari.bakiyeler(r)) == d.grup("cari")
    assert _temiz(stok.stok_adetleri(r)) == d.grup("stok")
    assert kart.kart(r, kk).borc == d.tek("kart")
    # Ekranların okuduğu dökümler aynı bakiyeye varır, satır satır da tutar
    k = rapor.kasa_dokumu(r, hesap="NAKIT", baslangic=BAS, bitis=SON, iptaller=False)
    assert k.kapanis == d.tek("kasa") == k.devir + sum(h.tutar for h in k.hareketler)
    for b in bankalar:
        x = rapor.kasa_dokumu(r, hesap="BANKA", banka=b, iptaller=False, pos_net=True)
        assert x.kapanis == d.grup("banka").get(b, 0)
        if x.hareketler:
            assert x.hareketler[-1].bakiye == x.kapanis
    for c in cariler:
        h = dokum.hesap_hareketleri(r, c)
        yon = 1 if h.cari_tip == "MUSTERI" else -1
        assert h.kalan == d.grup("cari").get(c, 0) == yon * (h.toplam_sol - h.toplam_sag)
        if h.satirlar:
            assert h.satirlar[-1].kalan == h.kalan
    assert {c.cari_id: c.bakiye for c in cari.cari_listesi(r) if c.bakiye} == d.grup("cari")
    # Raporlar: satış ve gider toplamı, gider listesi (bugüne kadarki) aynı defterden
    o = rapor.donem_ozeti(r, BAS, bugun())
    assert o.satis == d.tek("satis") and o.gider == d.tek("gider")
    assert sum(g.tutar for g in rapor.gider_listesi(r, BAS, bugun())) == d.tek("gider")
    # Para yoktan var olmaz: varlıklar − borçlar = satış − alış − gider + başlangıç bakiyeleri
    net = (d.tek("kasa") + sum(d.grup("banka").values()) + sum(d.grup("yolda").values())
           + sum(d.grup("cari").values()) - d.tek("kart"))
    assert net == (d.tek("satis") - d.tek("alis") - d.tek("gider") - d.tek("yolda_gider")
                   + d.tek("baslangic"))
    y = rapor.yil_sonu_devri(r, bugun().year)
    assert y.kasa_toplam == kasa["NAKIT"] + kasa["BANKA"]
    assert {c.cari_id: c.bakiye for c in y.cariler} == d.grup("cari")


@pytest.mark.parametrize("tohum", range(6))
def test_cari_banka_kasa_her_adimda_deftere_uyar(repo, monkeypatch, tohum):
    r, z = repo, random.Random(tohum)
    _, a, b = katalog(r, stoklar=(500, 500))
    mus = [musteri(r), musteri(r, ad="Mehmet", tel="05330000000")]
    ted = [tedarikci(r), tedarikci(r, ad="Örnek Metal")]
    ban = [banka.banka_ekle(r, K, ad="Birinci"), banka.banka_ekle(r, K, ad="İkinci")]
    kk = kart.kart_ekle(r, K, ad="Şirket kartı", limit=1_000_000)
    d = Defter()
    d.b[("stok", a)] = d.b[("stok", b)] = 500
    n = 0

    def tutar():
        return Decimal(z.randint(100, 500000)) / 100

    def yer(isaret, t):
        """Kasa ya da rastgele banka: (servis parametreleri, beklenen etki)."""
        if z.random() < .5:
            return {"odeme_hesabi": "NAKIT"}, {("kasa", ""): isaret * t}
        bid = z.choice(ban)
        return {"odeme_hesabi": "BANKA", "banka_id": bid}, {("banka", bid): isaret * t}

    def islem(tur, iid):
        t, m, s = tutar(), z.choice(mus), z.choice(ted)
        adet, fiyat, v = z.randint(1, 3), tutar(), z.choice([a, b])
        satir = [{"varyant_id": v, "adet": adet, "birim_fiyat": fiyat}]
        top = adet * fiyat
        if tur == "satis":
            satis.acik_hesap_satis(r, K, satirlar=satir, cari_id=m, islem_id=iid,
                                   vade=bugun() + timedelta(days=7))
            return {("cari", m): top, ("satis", ""): top, ("stok", v): -adet}
        if tur == "satis_iade":
            fatura_iade.satis_iade(r, K, satirlar=satir, cari_id=m, islem_id=iid)
            return {("cari", m): -top, ("satis", ""): -top, ("stok", v): adet}
        if tur == "alis":
            alis.alis(r, K, cari_id=s, satirlar=satir, pesin=False, islem_id=iid)
            return {("cari", s): -top, ("alis", ""): top, ("stok", v): adet}
        if tur == "alis_pesin":
            p, e = yer(-1, top)
            alis.alis(r, K, cari_id=s, satirlar=satir, pesin=True, islem_id=iid, **p)
            return {**e, ("alis", ""): top, ("stok", v): adet}
        if tur == "alis_iade":
            fatura_iade.alis_iade(r, K, satirlar=satir, cari_id=s, islem_id=iid)
            return {("cari", s): top, ("alis", ""): -top, ("stok", v): -adet}
        if tur == "tahsilat":
            p, e = yer(1, t)
            tahsilat.tahsilat(r, K, cari_id=m, tutar=t, islem_id=iid, **p)
            return {**e, ("cari", m): -t}
        if tur == "tahsilat_pos":
            bid, oran = z.choice(ban), z.choice(ORANLAR)
            kom = (t * oran / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
            tahsilat.tahsilat(r, K, cari_id=m, tutar=t, odeme_hesabi="POS", banka_id=bid,
                              komisyon_orani=oran, pos_taksit=1, islem_id=iid)
            return {("yolda", bid): t - kom, ("yolda_gider", ""): kom, ("cari", m): -t}
        if tur == "tahsilat_cariye":
            tahsilat.tahsilat(r, K, cari_id=m, tutar=t, odeme_hesabi="CARI", hedef_cari_id=s,
                              aktarim_odeme_sekli="HAVALE", islem_id=iid)
            return {("cari", m): -t, ("cari", s): t}
        if tur == "odeme":
            p, e = yer(-1, t)
            odeme.odeme(r, K, cari_id=s, tutar=t, islem_id=iid, **p)
            return {**e, ("cari", s): t}
        if tur == "odeme_kart":
            odeme.odeme(r, K, cari_id=s, tutar=t, odeme_hesabi=kk, islem_id=iid)
            return {("kart", ""): t, ("cari", s): t}
        if tur == "kart_borcu":
            p, e = yer(-1, t)
            kart.kart_borcu_ode(r, K, kart_id=kk, tutar=t, islem_id=iid, **p)
            return {**e, ("kart", ""): -t}
        if tur == "gider":
            p, e = yer(-1, t)
            gider.gider(r, K, kategori="Kira", tutar=t, islem_id=iid, **p)
            return {**e, ("gider", ""): t}
        if tur == "bankaya":
            kasa_srv.virman(r, K, kaynak="NAKIT", hedef="BANKA", hedef_banka_id=ban[0], tutar=t,
                            islem_id=iid)
            return {("kasa", ""): -t, ("banka", ban[0]): t}
        if tur == "kasaya":
            kasa_srv.virman(r, K, kaynak="BANKA", hedef="NAKIT", kaynak_banka_id=ban[1], tutar=t,
                            islem_id=iid)
            return {("kasa", ""): t, ("banka", ban[1]): -t}
        if tur == "bankadan_bankaya":
            kasa_srv.virman(r, K, kaynak="BANKA", hedef="BANKA", kaynak_banka_id=ban[0],
                            hedef_banka_id=ban[1], tutar=t, islem_id=iid)
            return {("banka", ban[0]): -t, ("banka", ban[1]): t}
        if tur == "cari_virman":
            cari_virman.cari_virman(r, K, kaynak_id=m, hedef_id=s, tutar=t, aciklama="",
                                    islem_id=iid)
            return {("cari", m): -t, ("cari", s): t}
        if tur == "devir":
            borclu, c = z.random() < .5, z.choice(mus + ted)
            devir.devir(r, K, cari_id=c, tutar=t, bize_borclu=borclu, islem_id=iid)
            return {("cari", c): t if borclu else -t, ("baslangic", ""): t if borclu else -t}
        raise AssertionError(tur)

    kasa_srv.acilis_bakiyesi(r, K, hesap="NAKIT", tutar=1000, islem_id="ACL-1")
    d.ekle("ACL-1", {("kasa", ""): 1000, ("baslangic", ""): 1000})
    kasa_srv.acilis_bakiyesi(r, K, hesap="BANKA", banka_id=ban[0], tutar=2000, islem_id="ACL-2")
    d.ekle("ACL-2", {("banka", ban[0]): 2000, ("baslangic", ""): 2000})

    turler = ["satis", "satis_iade", "alis", "alis_pesin", "alis_iade", "tahsilat", "tahsilat_pos",
              "tahsilat_cariye", "odeme", "odeme_kart", "kart_borcu", "gider", "bankaya", "kasaya",
              "bankadan_bankaya", "cari_virman", "devir"]
    onek = {"satis": "SAT", "satis_iade": "SIA", "alis": "ALS", "alis_pesin": "ALS",
            "alis_iade": "AIA", "tahsilat": "THS", "tahsilat_pos": "THS", "tahsilat_cariye": "THS",
            "odeme": "ODM", "odeme_kart": "ODM", "kart_borcu": "KKO", "gider": "GDR",
            "bankaya": "VRM", "kasaya": "VRM", "bankadan_bankaya": "VRM", "cari_virman": "CVR",
            "devir": "DVR"}
    sira = turler * 3
    z.shuffle(sira)
    for tur in sira:
        n += 1
        iid = f"{onek[tur]}-T{n:03d}"
        d.ekle(iid, islem(tur, iid))
        if z.random() < .25:                       # araya rastgele silme
            sil = z.choice(sorted(d.etki))
            iptal.iptal_et(r, K, sil, "")
            d.sil(sil)
        _karsilastir(r, d, mus + ted, ban, kk)

    # Yoldaki POS parasının günü gelince bankaya geçer; komisyon gidere girer
    ileri = bugun() + timedelta(days=30)
    beklenen = Counter(d.grup("banka"))
    for bid, v in d.grup("yolda").items():
        beklenen[bid] += v
    monkeypatch.setattr(rapor, "bugun_", lambda: ileri)
    monkeypatch.setattr(banka, "bugun", lambda: ileri)
    assert _temiz(banka.banka_bakiyeleri(r)) == _temiz(beklenen)
    assert rapor.yoldaki_para(r) == []
    assert rapor.donem_ozeti(r, BAS, SON).gider == d.tek("gider") + d.tek("yolda_gider")
    monkeypatch.undo()

    # Her şey silinince tüm bakiyeler sıfırlanır
    for iid in z.sample(sorted(d.etki), len(d.etki)):
        iptal.iptal_et(r, K, iid, "")
        d.sil(iid)
    _karsilastir(r, d, mus + ted, ban, kk)
    assert not d.grup("cari") and not d.grup("banka") and d.tek("kasa") == 0
    assert not [i for i in r.read(schema.ISLEMLER)
                if i["tip"] == "GIDER" and str(i["iptal"]) not in ("1", "1.0")]
