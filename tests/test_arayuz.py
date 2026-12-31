"""Arayüz akışları (Streamlit AppTest, demo modu, sahte veri).

- Satış adımları arasında ve sayfa değişiminde girilen değerler korunur.
- Kayıt sonucu işlem numarasıyla ekranda kalır.
- Bağlantı koparsa "İşlemin durumunu kontrol et" aynı kimlikle sorgular; tekrar kaydetmek
  çift kayıt üretmez.
"""
from decimal import Decimal
from pathlib import Path

import pytest

from core import schema
from core.repo import BelirsizKayitHatasi
from services import cari, gider, iptal, rapor, stok

st_testing = pytest.importorskip("streamlit.testing.v1")
UYGULAMA = Path(__file__).resolve().parent.parent / "app.py"


@pytest.fixture
def at(monkeypatch):
    monkeypatch.setenv("APP_MODE", "demo")
    monkeypatch.setenv("DEMO_VERI", "1")
    from core import repo as repo_mod
    monkeypatch.setattr(repo_mod, "_repo_onbellegi", None)  # her test temiz demo verisi
    import streamlit as st
    st.cache_resource.clear()
    a = st_testing.AppTest.from_file(str(UYGULAMA), default_timeout=60).run()
    assert not a.exception
    return a


def _hatasiz(a):
    assert not a.exception, [e.value for e in a.exception]
    assert not a.error, [e.value for e in a.error]


def _islem(a, ad):
    """İşlem Gir'de işlem seçer: günlükler doğrudan, diğerleri açılır menüden."""
    ana = a.segmented_control(key="islem_ana")
    if ad in ana.options:
        ana.set_value(ad).run()
    else:
        _dugme(a, ad).click().run()


def _dugme(a, metin):
    return next(b for b in a.button if metin in b.label)


def _satis_musterisi_sec(a, R):
    """Satış faturasında önce müşteri seçilir; ürün kutusu sonra açılır."""
    if not a.session_state["sat_musteri_secili"] \
            if "sat_musteri_secili" in a.session_state else True:
        a.selectbox(key="sat_musteri").set_value(_musteri(R)).run()


def _urun_sec(a, onek, vid):
    """Ürün kutusundan seçer; renkli ürün tek satırdır, renk ayrıca düğmeyle seçilir."""
    R = a.session_state["repo"]
    aktif = stok.varyant_listesi(R, sadece_aktif=True)
    uid = next(v.urun_id for v in aktif if v.varyant_id == vid)
    if sum(v.urun_id == uid for v in aktif) > 1:
        a.selectbox(key=f"{onek}urun_sec").set_value("URUN:" + uid).run()
        a.button_group(key=f"{onek}renk_sec").set_value(vid).run()
    else:
        a.selectbox(key=f"{onek}urun_sec").set_value(vid).run()


def _sepete_ekle(a, R, sira=0):
    """Satışta ürün seçmek yeter: "Sepete ekle" düğmesi yok, kart olarak eklenir."""
    _satis_musterisi_sec(a, R)
    vid = stok.varyant_listesi(R, sadece_aktif=True)[sira].varyant_id
    _urun_sec(a, "sat_", vid)
    _hatasiz(a)
    return vid


def _html(a) -> str:
    return " ".join(str(h.proto.body) for h in a.get("html"))


def test_ana_sayfa_hizli_dugmeler_ve_kartlar_listeleri_acar(at):
    _hatasiz(at)
    metin = _html(at)
    assert "app/static/logo.jpg" not in metin                # büyük logo kalktı
    for ad in ("Teslim edilecek daireler", "Ödemesi geciken müşteriler", "Kritik stok"):
        assert ad in metin
    at.button(key="hizli_tahsilat").click().run()
    _hatasiz(at)
    assert at.session_state["islem_secim"] == "💵 Tahsilat"
    at.switch_page("views/ana_sayfa.py").run()
    at.button(key="hizli_satis").click().run()
    _hatasiz(at)
    assert at.session_state["islem_secim"] == "🛒 Satış" and at.selectbox(key="sat_musteri")
    # Kritik stok kartı → Stok listesi yalnızca kritikler; anahtar kapanınca tüm liste
    R = at.session_state["repo"]
    v = next(v for v in stok.varyant_listesi(R, sadece_aktif=True) if v.stok > 0 and not v.hizmet)
    stok.urun_duzenle(R, "t@example.com", v.varyant_id, ad=v.urun_ad, renk=v.renk, ebat=v.ebat,
                      alis_fiyat=v.alis_fiyat, satis_fiyat=v.satis_fiyat, kritik_seviye=999)
    kritik = {x.urun_id for x in stok.kritik_varyantlar(R)}
    at.switch_page("views/ana_sayfa.py").run()
    at.button(key="ac_stok").click().run()
    _hatasiz(at)

    def tablo(kolon):
        return next(d.value for d in at.dataframe if kolon in d.value.columns)
    assert at.session_state["stok_sekme"] == "Liste" and len(tablo("Kritik seviye")) == len(kritik)
    at.toggle(key="stok_kritik").set_value(False).run()
    assert len(tablo("Kritik seviye")) > len(kritik)
    # Geciken kartı → Cariler listesi yalnızca gecikenler; sayfadan çıkınca süzgeç kalkar
    from services import taksit
    geciken = taksit.geciken_musteriler(R)
    at.switch_page("views/ana_sayfa.py").run()
    at.button(key="ac_geciken").click().run()
    _hatasiz(at)
    assert list(tablo("Geciken")["Ad"]) == [m.ad for m in geciken]
    at.switch_page("views/stok.py").run()
    at.switch_page("views/cariler.py").run()
    _hatasiz(at)
    assert not [t for t in at.toggle if t.key == "cari_geciken"]
    # Daire kartı → Raporlar > Daireler
    at.switch_page("views/ana_sayfa.py").run()
    at.button(key="ac_daire").click().run()
    _hatasiz(at)
    assert at.session_state["rapor_sekme"] == "Daireler"


@pytest.fixture
def bos_at(at, monkeypatch):
    """İlk kurulum: hiç ürün ve cari yok."""
    from core import repo as repo_mod
    monkeypatch.delenv("DEMO_VERI")
    monkeypatch.setattr(repo_mod, "_repo_onbellegi", None)
    import streamlit as st
    st.cache_resource.clear()
    a = st_testing.AppTest.from_file(str(UYGULAMA), default_timeout=60).run()
    assert not a.session_state["repo"].read(schema.URUNLER)
    return a


def test_ilk_kurulumda_urun_ekle_baglantisi(bos_at):
    _hatasiz(bos_at)
    assert "Henüz ürün eklenmedi" in _html(bos_at)
    assert "Kritik seviyede ürün yok" not in _html(bos_at)
    _dugme(bos_at, "Ürün ekle").click().run()
    _hatasiz(bos_at)
    assert bos_at.session_state["stok_sekme"] == "Yeni ürün"


@pytest.mark.parametrize("islem, ad, tip, anahtar", [
    ("🛒 Satış", "satis", "MUSTERI", "sat_musteri_secili"),
    ("📥 Alış", "alis", "TEDARIKCI", "alis_tedarikci_0_secili")])
def test_cari_listesi_bosken_faturadan_cari_eklenir(bos_at, islem, ad, tip, anahtar):
    a = bos_at
    a.switch_page("views/islem_gir.py").run()
    _islem(a, islem)
    assert any("Henüz" in i.value for i in a.info)
    a.button(key=f"cari_ekle_{ad}").click().run()
    a.button(key="yc_kaydet").click().run()                  # adsız kaydedilmez
    assert a.error and not cari.cari_listesi(a.session_state["repo"])
    a.button(key=f"cari_ekle_{ad}").click().run()
    a.text_input(key="yc_ad").input("Yeni Örnek Cari").run()
    a.button(key="yc_kaydet").click().run()
    a.run()
    _hatasiz(a)
    c, = cari.cari_listesi(a.session_state["repo"])
    assert (c.ad, c.tip) == ("Yeni Örnek Cari", tip)
    assert a.session_state[anahtar] == c.cari_id             # eklenen cari seçili gelir


def _musteri(R):
    return next(c.cari_id for c in cari.cari_listesi(R)
                if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))


def test_satis_once_musteri_sonra_urun_ve_yalniz_acik_hesap(at):
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    _hatasiz(at)
    assert "sat_urun_sec" not in [x.key for x in at.selectbox]  # önce müşteri
    m = _musteri(R)
    at.selectbox(key="sat_musteri").set_value(m).run()
    # Seçilince liste kapanır, kart kalır; ekran bir kez ürün kutusuna kayar
    def git():
        # Demo verisinde paket var: ekran önce paket kutusuna kayar
        return any("st-key-sat_paket_sec" in h.proto.body for h in at.get("html"))
    assert "sat_musteri" not in [x.key for x in at.selectbox] and git()
    v1 = _sepete_ekle(at, R)
    assert not git()
    assert at.selectbox(key="sat_urun_sec").value is None      # seçim kutusu boşalır
    assert not [b for b in at.button if "Sepete ekle" in b.label]
    assert "sat_indirim" not in [x.key for x in at.text_input]   # indirim yok
    v2 = _sepete_ekle(at, R, 1)
    _sepete_ekle(at, R)                                          # aynı ürün: adet artar
    assert [(x["varyant_id"], x["adet"]) for x in at.session_state["sepet_satis"]] \
        == [(v1, 2), (v2, 1)]
    # Kartta −/+ adet ve fiyat; ✕ ile çıkarılır
    assert at.number_input(key=f"sat_adet_{v1}").value == 2
    at.number_input(key=f"sat_adet_{v1}").increment().run()
    assert at.session_state["sepet_satis"][0]["adet"] == 3
    at.text_input(key=f"sat_fiyat_{v2}").input("1.000").run()
    _hatasiz(at)
    assert at.session_state["sepet_satis"][1]["birim_fiyat"] == "1000.00"
    v3 = _sepete_ekle(at, R, 2)
    at.button(key=f"sil_sat_{v3}").click().run()
    assert [x["varyant_id"] for x in at.session_state["sepet_satis"]] == [v1, v2]
    # Ödeme şekli seçimi yok (yalnızca açık hesap); peşin/taksit/peşinat/vade yok
    assert not at.radio and [x.key for x in at.date_input] == ["sat_teslim"]   # vade sorulmaz
    assert not [x for x in at.number_input if "taksit" in x.key]
    assert "sat_pesinat" not in [x.key for x in at.text_input]
    metin = " ".join(x.value for x in at.markdown)
    assert "Şu anki borcu" in metin and "Satıştan sonra borcu" in metin
    at.switch_page("views/stok.py").run()                   # başka sayfaya git, dön
    at.switch_page("views/islem_gir.py").run()
    assert at.session_state["sat_musteri_secili"] == m
    assert len(at.session_state["sepet_satis"]) == 2
    onceki = cari.bakiye(R, m)
    n = len(R.read(schema.ISLEMLER))
    # Değiştir: sepet ve girilenler durur, yenisi seçilene kadar kaydet pasif
    at.selectbox(key="sat_odeme_sekli").set_value("NAKIT").run()
    at.button(key="degistir_satis").click().run()
    assert _dugme(at, "Satışı kaydet").disabled
    at.button(key="degisme_satis").click().run()
    assert not _dugme(at, "Satışı kaydet").disabled
    at.button(key="degistir_satis").click().run()
    m2 = next(str(c["cari_id"]) for c in R.read(schema.CARILER)
              if c["tip"] == "MUSTERI" and str(c["cari_id"]) != m)
    at.selectbox(key="sat_musteri").set_value(m2).run()
    assert at.session_state["sat_musteri_secili"] == m2
    assert not git()                                 # sepet doluyken ekran kaymaz
    assert not _dugme(at, "Satışı kaydet").disabled
    at.button(key="degistir_satis").click().run()
    at.selectbox(key="sat_musteri").set_value(m).run()
    _hatasiz(at)
    assert len(at.session_state["sepet_satis"]) == 2
    at.selectbox(key="sat_odeme_sekli").set_value(None).run()
    assert _dugme(at, "Satışı kaydet").disabled      # ödeme şekli seçilmeden kaydedilmez
    at.selectbox(key="sat_odeme_sekli").set_value("NAKIT").run()
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    assert len(R.read(schema.ISLEMLER)) == n + 1
    isl = R.read(schema.ISLEMLER)[-1]
    iid = isl["islem_id"]
    assert cari.bakiye(R, m) == onceki + isl["toplam"] and isl["pesinat"] == 0
    assert len([t for t in R.read(schema.TAKSITLER) if t["islem_id"] == iid]) == 1
    # 2. sayfa: satış özeti + PDF paylaş
    assert any("Satış özeti" in x.value for x in at.subheader)
    assert any(iid in s.value for s in at.success)          # işlem no ekranda kalır
    assert any("WhatsApp" in h.proto.body for h in at.get("html"))
    assert at.session_state["sepet_satis"] == []
    _dugme(at, "Yeni satış").click().run()
    _hatasiz(at)
    assert at.selectbox(key="sat_musteri").value is None


def test_baglanti_koparsa_durum_sorgusu_ve_cift_kayit_yok(at, monkeypatch):
    R = at.session_state["repo"]
    asil = R.uygula
    durum = {"ilk": True}

    def kopan(e, g=(), **kw):
        asil(e, g, **kw)                      # yazım gerçekleşti...
        if durum["ilk"]:
            durum["ilk"] = False
            raise BelirsizKayitHatasi("koptu", kw.get("kimlik", ""))   # ...yanıt kayboldu

    monkeypatch.setattr(R, "uygula", kopan)
    at.switch_page("views/kasa.py").run()
    at.text_input(key="gid_tutar_0").input("123").run()
    _dugme(at, "Gideri kaydet").click().run()
    assert any("Bağlantı koptu" in w.value for w in at.warning)
    giderler = [i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"]
    kimlik = giderler[-1]["islem_id"]
    # Kullanıcı tekrar kaydet'e basarsa aynı kimlik gider: çift kayıt yok
    _dugme(at, "Gideri kaydet").click().run()
    assert len([i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"]) == len(giderler)
    assert any(kimlik in s.value for s in at.success)
    # Durum sorgusu yolu (ayrı senaryo)
    durum["ilk"] = True
    at.text_input(key="gid_tutar_1").input("77").run()
    _dugme(at, "Gideri kaydet").click().run()
    _dugme(at, "İşlemin durumunu kontrol et").click().run()
    _hatasiz(at)
    yeni = [i for i in R.read(schema.ISLEMLER) if i["tip"] == "GIDER"][-1]["islem_id"]
    assert any(f"Kayıt bulundu: {yeni}" in s.value for s in at.success)
    assert len([i for i in R.read(schema.ISLEMLER) if i["islem_id"] == yeni]) == 1


def test_devir_ekrani_taksitli_devir_kaydeder(at):
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📒 Devir")
    _hatasiz(at)
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    onceki = cari.bakiye(R, m)
    at.selectbox(key="dvr_cari_0").set_value(m).run()
    at.text_input(key=f"dvr_tutar_{m}_0").input("3000").run()
    at.toggle(key=f"dvr_taksitli_{m}_0").set_value(True).run()
    at.number_input(key=f"dvr_ts_{m}_0").set_value(3).run()
    _hatasiz(at)
    assert at.dataframe                                    # plan önizlemesi görünür
    _dugme(at, "Devri kaydet").click().run()
    _hatasiz(at)
    iid = R.read(schema.ISLEMLER)[-1]["islem_id"]
    assert iid.startswith("DVR-") and any(iid in s.value for s in at.success)
    assert cari.bakiye(R, m) == onceki + 3000
    assert len([t for t in R.read(schema.TAKSITLER) if t["islem_id"] == iid]) == 3


def test_tutar_kutusu_binlik_ayiraci_gosterir_ve_hatayi_engeller(at):
    R = at.session_state["repo"]
    at.switch_page("views/kasa.py").run()
    at.text_input(key="gid_tutar_0").input("10000").run()
    assert at.text_input(key="gid_tutar_0").value == "10.000,00"
    at.text_input(key="gid_tutar_0").input("1.5000").run()     # hatalı yazım
    assert any("ayırac" in e.value or "biçim" in e.value for e in at.error)
    assert _dugme(at, "Gideri kaydet").disabled                # kaydedilemez
    at.text_input(key="gid_tutar_0").input("1.250,5").run()
    assert at.text_input(key="gid_tutar_0").value == "1.250,50"
    _dugme(at, "Gideri kaydet").click().run()
    _hatasiz(at)
    assert str(R.read(schema.ISLEMLER)[-1]["toplam"]) in ("1250.5", "1250.50")


def test_form_icinde_hatali_tutar_kaydi_engeller(at):
    """Alış kartında hatalı fiyat kaydı engeller; düzeltince kaydedilir."""
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📥 Alış")
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    at.selectbox(key="alis_tedarikci_0").set_value(t).run()
    vid = stok.varyant_listesi(R, sadece_aktif=True)[0].varyant_id
    _urun_sec(at, "alis_k_", vid)
    kutu = f"alis_k_fiyat_{vid}"
    assert "," in at.text_input(key=kutu).value              # varsayılan alış fiyatı biçimli
    at.text_input(key=kutu).input("1.5000").run()
    assert at.error                                           # kutunun altında uyarı
    n = len(R.read(schema.ISLEMLER))
    assert _dugme(at, "Alışı kaydet").disabled                # hatalı tutarla kayıt yok
    at.text_input(key=kutu).input("22.500").run()
    _hatasiz(at)
    assert [s["birim_fiyat"] for s in at.session_state["sepet_alis"]] == ["22500.00"]
    _dugme(at, "Alışı kaydet").click().run()
    _hatasiz(at)
    assert len(R.read(schema.ISLEMLER)) == n + 1 and at.session_state["sepet_alis"] == []


def test_cari_duzenle_islemsiz_carinin_tipini_degistirir(at):
    R = at.session_state["repo"]
    cid = cari.cari_ekle(R, "test", tip="MUSTERI", ad="Yanlış Tip Toptancı")
    at.switch_page("views/cariler.py").run()
    at.selectbox(key="cari_duzenle_sec").set_value(cid).run()
    tip = [r for r in at.radio if r.label == "Tip *"][-1]   # Yeni cari formundaki de "Tip *"
    assert not tip.disabled
    tip.set_value("TEDARIKCI")
    _dugme(at, "Değişiklikleri kaydet").click().run()
    _hatasiz(at)
    assert R.find(schema.CARILER, cid)["tip"] == "TEDARIKCI"
    # İşlemi olan carinin tip seçimi kapalıdır
    m = next(c.cari_id for c in cari.cari_listesi(R)
             if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id) and cari.islemi_var_mi(R, c.cari_id))
    at.selectbox(key="cari_duzenle_sec").set_value(m).run()
    assert [r.disabled for r in at.radio if r.label == "Tip *"][-1] is True


def test_tahsilat_cariye_aktar(at):
    """Müşterinin ödemesi doğrudan tedarikçiye: kasa değişmez, iki bakiye değişir."""
    R = at.session_state["repo"]
    from tests.yardimci import kasa as kasa_bakiye
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    mb, tb, kb = cari.bakiye(R, m), cari.bakiye(R, t), kasa_bakiye(R)
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "💵 Tahsilat")
    at.selectbox(key="tah_musteri_0").set_value(m).run()
    at.text_input(key=f"tah_tutar_{m}_0").input("1000").run()
    assert any("Tahsilattan sonra" in h.body for h in at.get("html"))   # önizleme
    assert cari.bakiye(R, m) == mb                                       # kayıt yazmaz
    at.radio(key="tah_hesap_0").set_value("CARI").run()
    assert _dugme(at, "Tahsilatı kaydet").disabled            # hedef seçilmeden kaydedilmez
    at.selectbox(key=f"tah_hedef_{m}_0").set_value(t).run()
    assert _dugme(at, "Tahsilatı kaydet").disabled            # ödeme şekli de zorunlu
    assert at.selectbox(key="tah_sekil_0").options == ["Kredi kartı", "Havale/EFT"]
    at.selectbox(key="tah_sekil_0").set_value("KREDI_KARTI").run()
    oniz = next(h.body for h in at.get("html") if "Tahsilattan sonra" in h.body)
    assert "Kime / virman" in oniz and "Kimden" not in oniz and "Kredi kartı" in oniz
    _hatasiz(at)
    _dugme(at, "Tahsilatı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m) == mb - 1000 and cari.bakiye(R, t) == tb + 1000
    assert kasa_bakiye(R) == kb
    assert any("hesabına aktarıldı" in s.value for s in at.success)


def test_tahsilat_pos_komisyonu(at):
    """POS seçilince komisyon oranı sorulur; kesinti gider, kalanı bankaya gelir. Taksit seçimi yok."""
    R = at.session_state["repo"]
    from services import ayarlar, banka
    from tests.yardimci import kasa as kasa_bakiye
    z = banka.banka_ekle(R, "test@example.com", ad="Ziraat")
    ayarlar.pos_oranlari_ayarla(R, "test@example.com", ["2,55", "4,15", "6,45"])
    m = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    mb, pos = cari.bakiye(R, m), kasa_bakiye(R).get("POS", 0)
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "💵 Tahsilat")
    at.selectbox(key="tah_musteri_0").set_value(m).run()
    assert not [s for s in at.selectbox if s.label == "Uygulanacak taksit"]
    assert not [x for x in at.metric if x.label == "Açık taksit"]
    at.text_input(key=f"tah_tutar_{m}_0").input("1000").run()
    assert not [t for t in at.segmented_control if t.key == "tah_pos_taksit_0"]  # yalnızca POS'ta
    at.radio(key="tah_hesap_0").set_value("POS").run()
    at.segmented_control(key="tah_pos_banka_0").set_value(z).run()
    _hatasiz(at)
    # varsayılan seçim tek çekim
    assert any("Tek çekim %2,55" in x.value and "974,50" in x.value for x in at.info)
    at.segmented_control(key="tah_pos_taksit_0").set_value(3).run()
    _hatasiz(at)
    assert any("3 taksit %6,45" in x.value and "935,50" in x.value for x in at.info)
    _dugme(at, "Tahsilatı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m) == mb - 1000
    assert kasa_bakiye(R).get("POS", 0) == pos                     # POS parası bankada
    # 1 iş günü sonra bankaya geçer: bugün bakiyede yok, "yolda" görünür
    assert z not in banka.banka_bakiyeleri(R)
    assert [(y.banka_id, y.net) for y in rapor.yoldaki_para(R)] == [(z, Decimal("935.50"))]
    assert any("POS komisyonu 64,50" in s.value for s in at.success)
    gid = [i for i in R.read(schema.ISLEMLER) if i["gider_kategori"] == "POS komisyonu"][-1]
    assert gid["aciklama"].startswith("3 taksit %6,45 POS komisyonu")
    # Kasa yalnızca nakit: komisyon bankadan düştüğü için Kasa > Giderler'de yok
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    assert [t.label for t in at.tabs] == ["Hareketler", "Giderler", "Gün sonu", "Bankaya aktar",
                                          "Açılış"]
    tablolar = [d.value for d in at.dataframe if "Kategori" in d.value.columns
                and "Tutar" in d.value.columns]
    assert not tablolar or "POS komisyonu" not in set(tablolar[0]["Kategori"])
    # Tarih aralığı yalnızca başlıktaki takvimde; ayrı Başlangıç/Bitiş kutusu yok
    assert [d.label for d in at.date_input if d.label in ("Başlangıç", "Bitiş")] == []
    from datetime import date
    at.date_input(key="kasa_aralik").set_value((date(2020, 1, 1), date(2020, 1, 31))).run()
    _hatasiz(at)
    assert any("01.01.2020 – 31.01.2020" in c.value for c in at.caption)
    assert any("Bu aralıkta gider yok" in i.value for i in at.info)


def test_odemede_cariye_aktar(at):
    """Ödeme ekranında "Cariye aktar": kasa değişmez, iki carinin bakiyesi değişir.
    (Gider ekranında Cariye aktar kullanıcı isteğiyle yok.)"""
    from tests.yardimci import kasa as kasa_bakiye
    R = at.session_state["repo"]
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    m = _musteri(R)
    tb, mb, kb = cari.bakiye(R, t), cari.bakiye(R, m), kasa_bakiye(R)
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📤 Ödeme")
    at.selectbox(key="odm_tedarikci_0").set_value(t).run()
    at.text_input(key=f"odm_tutar_{t}_0").input("300").run()
    at.radio(key="odm_hesap_0").set_value("CARI").run()
    assert _dugme(at, "kaydet").disabled                     # cari seçilmeden kaydedilmez
    at.selectbox(key=f"odm_aktar_{t}_0").set_value(m).run()
    _hatasiz(at)
    _dugme(at, "kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, t) == tb + 300 and cari.bakiye(R, m) == mb - 300
    assert kasa_bakiye(R) == kb


def test_stok_sekmeleri_ve_hareketler(at):
    R = at.session_state["repo"]
    v = next(x for x in stok.varyant_listesi(R, sadece_aktif=True) if x.stok > 0)
    at.switch_page("views/stok.py").run()
    _hatasiz(at)
    assert [t.label for t in at.tabs] == ["Liste", "Paketler", "Rapor", "Yeni ürün", "Düzenle", "Hareketler", "Ekstre", "Açıktan"]
    # Liste: "Sadece kritik" / "Pasifleri göster" kutucukları ve Kategori filtresi yok
    assert not at.checkbox
    assert "stok_kat" not in [x.key for x in at.selectbox]
    liste = next(d.value for d in at.dataframe if "Kritik seviye" in getattr(d.value, "columns", []))
    # Demo verisinde renkli ürün var: Renkler sütunu Stok'tan sonra gelir
    assert list(liste.columns) == ["Ürün", "Stok", "Renkler", "Alış", "Satış fiyatı",
                                   "Kritik seviye", "Durum"]
    from utils.para import tl
    aktif = [x for x in stok.varyant_listesi(R) if x.aktif]
    etiketler = [m.label for m in at.metric]
    i = etiketler.index("Stok değeri (alış)")
    assert etiketler[i + 1] == "Stok değeri (satış)"
    assert at.metric[i + 1].value == tl(sum((x.satis_fiyat * max(x.stok, 0) for x in aktif), 0))
    # Düzenle: ürün (renk/ebat) seçilir; fiyat ve renk aynı formda
    at.selectbox(key="urun_duzenle_sec").set_value(v.varyant_id).run()
    _hatasiz(at)
    at.text_input(key=f"d_satis_{v.varyant_id}").input("9999")
    _dugme(at, "Değişiklikleri kaydet").click().run()
    _hatasiz(at)
    assert next(x for x in stok.varyant_listesi(R) if x.varyant_id == v.varyant_id).satis_fiyat == 9999
    # Hareketler: iptal edilen işlem hep gizli ("İptal edilenleri göster" yok)
    iid = stok.depodan_cikis(R, "test", sebep="Diğer",
                             satirlar=[{"varyant_id": v.varyant_id, "adet": 1}])
    iptal.iptal_et(R, "test", iid, "deneme")
    at.selectbox(key="hareket_varyant").set_value(v.varyant_id).run()
    _hatasiz(at)
    tablo = [d.value for d in at.dataframe if "İşlem no" in d.value.columns][-1]
    assert tablo.iloc[0]["Kalan"] == v.stok and iid not in set(tablo["İşlem no"])
    assert not any(t.label == "İptal edilenleri göster" for t in at.toggle)


def test_cari_virman_ekrani(at):
    R = at.session_state["repo"]
    m = next(c for c in cari.cari_listesi(R) if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id))
    t = next(c for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    at.switch_page("views/cariler.py").run()
    _hatasiz(at)
    at.selectbox(key="cv_kaynak_0").set_value(m.cari_id).run()
    at.selectbox(key="cv_hedef_0").set_value(t.cari_id).run()
    at.text_input(key="cv_tutar_0").input("1000").run()
    at.text_input(key="cv_acik_0").input("mahsup").run()
    _hatasiz(at)
    assert any("Kayıttan sonra" in x.value for x in at.markdown)
    _dugme(at, "Virmanı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m.cari_id) == m.bakiye - 1000
    assert cari.bakiye(R, t.cari_id) == t.bakiye + 1000
    assert any("Cari virman kaydedildi" in s.value for s in at.success)


def test_urun_silme_ekrani(at):
    R = at.session_state["repo"]
    v = stok.varyant_listesi(R)[0]
    at.switch_page("views/stok.py").run()
    at.selectbox(key="urun_duzenle_sec").set_value(v.varyant_id).run()
    at.button(key=f"urun_sil_{v.varyant_id}").click().run()
    _hatasiz(at)
    assert next(x for x in stok.varyant_listesi(R) if x.varyant_id == v.varyant_id).silindi
    assert v.varyant_id not in at.selectbox(key="urun_duzenle_sec").options


def test_yeni_urun_tek_adimda_fiyat_ve_stokla(at):
    R = at.session_state["repo"]
    at.switch_page("views/stok.py").run()
    # renk, ebat, kategori, açıklama sorulmaz; form yok (fiyat kutudan çıkınca biçimlenir)
    yeni = [t.label for t in [*at.text_input, *at.text_area, *at.number_input]
            if t.key and t.key.startswith("yu_")]
    assert sorted(yeni) == sorted(["Ürün adı *", "Alış fiyatı (₺)", "Satış fiyatı (₺)",
                                   "Açılış stoğu", "Kritik seviye"])
    at.text_input(key="yu_ad_0").input("Deneme Dolap Beyaz")
    at.text_input(key="yu_alis_0").input("3000").run()
    assert at.text_input(key="yu_alis_0").value == "3.000,00"   # kutudan çıkınca biçim
    at.text_input(key="yu_satis_0").input("4500,5")
    at.number_input(key="yu_acilis_0").set_value(4)
    _dugme(at, "Ürünü kaydet").click().run()
    _hatasiz(at)
    v = next(x for x in stok.varyant_listesi(R) if x.urun_ad == "Deneme Dolap Beyaz")
    assert (v.renk, v.alis_fiyat, v.satis_fiyat, v.stok) == ("", 3000, Decimal("4500.50"), 4)
    assert at.text_input(key="yu_ad_1").value == ""   # kayıttan sonra kutular boş


def _sil_penceresi_ekrani():
    """Onay penceresinin içi doğrudan çizilir (AppTest tablo kutucuğunu ve araç çubuğu
    simgesini taklit edemez; tetik düğmesi ayrıca test edilir)."""
    import streamlit as st
    from views.ortak import _sil_penceresi_govde
    _sil_penceresi_govde(st.session_state["sil_idler"], "test")


def test_sil_penceresi_birden_fazla_islemi_iptal_eder():
    from core.repo import MemoryRepo
    from services import gider
    from tests.yardimci import kasa as kasa_bakiye
    R = MemoryRepo()
    g1 = gider.gider(R, "test@example.com", kategori="Kira", tutar=500, odeme_hesabi="NAKIT")
    g2 = gider.gider(R, "test@example.com", kategori="Yakıt", tutar=200, odeme_hesabi="NAKIT")
    a = st_testing.AppTest.from_function(_sil_penceresi_ekrani)
    a.session_state["repo"] = R
    a.session_state["kullanici"] = "test@example.com"
    a.session_state["sil_idler"] = [g1, g2]
    a.run()
    _hatasiz(a)
    _dugme(a, "Evet, sil (2)").click().run()
    _hatasiz(a)
    assert {str(R.find(schema.ISLEMLER, g)["iptal"]) for g in (g1, g2)} == {"1"}
    assert kasa_bakiye(R).get("NAKIT", 0) == 0
    assert a.session_state["_tablo_surum"] == 1          # tablo seçimleri temizlenir
    assert "2 işlem silindi" in a.session_state["_bildirim"]
    a.run()
    assert any("zaten silinmiş" in m.value for m in a.markdown)
    a.session_state["sil_idler"] = []
    a.run()
    assert any("kutucuğu işaretleyin" in i.value for i in a.info)


def test_silinebilir_tablo_kutucuklu(at):
    """Kasa hareketleri: satır kutucuklu (çoklu seçim) tablo; seçim yokken işlem kutusu yok."""
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    assert not [b for b in at.button if "Sil" in b.label]


def test_menu_kart_ve_siparis_yok_banka_var(at):
    from tests.yardimci import kasa as kasa_bakiye
    R = at.session_state["repo"]
    at.switch_page("views/banka.py").run()
    _hatasiz(at)
    assert any("Banka bakiyesi" == m.label for m in at.metric)
    from utils.para import tl
    banka = next(m for m in at.metric if m.label == "Banka bakiyesi").value
    assert banka == tl(kasa_bakiye(R).get("BANKA", 0))
    assert [t.label for t in at.tabs] == ["Hareketler", "Kasaya aktar", "Açılış", "Kartlar", "Bankalar"]
    assert any(set(d.value.columns) >= {"Tarih", "Giriş", "Çıkış", "Bakiye"} for d in at.dataframe)
    with pytest.raises(Exception):
        at.switch_page("views/kartlar.py").run()


def test_fatura_satis_ve_alis_ayrimi(at):
    from services import dokum
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    _hatasiz(at)
    assert at.segmented_control(key="islem_ana").options == \
        ["🛒 Satış", "💵 Tahsilat", "📥 Alış", "📤 Ödeme"]      # tek katman, günlük sıra
    assert at.selectbox(key="sat_musteri")                     # varsayılan: satış faturası
    _islem(at, "📥 Alış")
    _hatasiz(at)
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    v = stok.varyant_listesi(R, sadece_aktif=True)[0]
    at.selectbox(key="alis_tedarikci_0").set_value(t).run()
    assert any("Tedarikçiye borcumuz" in x.value for x in at.markdown)
    _urun_sec(at, "alis_k_", v.varyant_id)
    assert not [b for b in at.button if "Sepete ekle" in b.label]
    assert any("Alıştan sonra" in x.value for x in at.markdown)

    def onizleme():
        e = next(e for e in at.expander if "Fatura önizlemesi" in e.label)
        return e.get("html")[0].proto.body
    no = dokum.siradaki_fis_no(R, "ALIS")
    assert "ALIŞ FİŞİ" in onizleme() and f"Fiş No: {no}" in onizleme()
    assert "Alıştan sonra borcumuz" in onizleme()
    at.radio(key="alis_odeme_0").set_value("PESIN").run()
    assert "sonra" not in onizleme()                       # peşinde hesap değişmez (PDF gibi)
    at.radio(key="alis_odeme_0").set_value("VERESIYE").run()
    _dugme(at, "Alışı kaydet").click().run()
    _hatasiz(at)
    assert R.read(schema.ISLEMLER)[-1]["tip"] == "ALIS"
    assert any("Alış özeti" in x.value for x in at.subheader)
    assert any(f"Fiş No: **{no}**" in x.value for x in at.markdown)
    _dugme(at, "Yeni alış").click().run()
    _hatasiz(at)
    assert at.selectbox(key="alis_tedarikci_1").value is None
    assert stok.stok_adedi(R, v.varyant_id) == v.stok + 1


def test_stok_ve_banka_devri(at):
    from services import kasa
    from tests.yardimci import kasa as kasa_bakiye
    R = at.session_state["repo"]
    v = stok.varyant_listesi(R, sadece_aktif=True)[0]
    kb = kasa_bakiye(R)
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📒 Devir")
    at.segmented_control(key="devir_tur").set_value("Stok").run()
    _hatasiz(at)
    _urun_sec(at, "sdv_k_", v.varyant_id)
    # Adet ve fiyat kartta sonradan değiştirilir; silip yeniden eklemek gerekmez
    at.number_input(key=f"sdv_k_adet_{v.varyant_id}").set_value(3).run()
    at.number_input(key=f"sdv_k_adet_{v.varyant_id}").set_value(5).run()
    at.text_input(key=f"sdv_k_fiyat_{v.varyant_id}").input("1234").run()
    assert "5 adet" in _dugme(at, "Stok devrini kaydet").label
    _dugme(at, "Stok devrini kaydet").click().run()
    _hatasiz(at)
    i = R.read(schema.ISLEMLER)[-1]
    assert i["tip"] == "DEPO_GIRIS" and i["aciklama"].startswith("Devir")
    assert stok.stok_adedi(R, v.varyant_id) == v.stok + 5
    assert next(x for x in stok.varyant_listesi(R) if x.varyant_id == v.varyant_id).alis_fiyat == 1234
    assert kasa_bakiye(R) == kb                                  # kasaya dokunmaz

    at.segmented_control(key="devir_tur").set_value("Kasa / Banka").run()
    _hatasiz(at)
    at.radio(key="kdv_hesap_0").set_value("BANKA").run()
    at.text_input(key="kdv_tutar_BANKA_0").input("25.000").run()
    _dugme(at, "Banka devrini kaydet").click().run()
    _hatasiz(at)
    assert kasa.gecerli_acilislar(R)["BANKA"]["toplam"] == 25000
    assert kasa_bakiye(R)["BANKA"] == kb.get("BANKA", 0) + 25000
    at.radio(key="kdv_hesap_1").set_value("BANKA").run()         # ikinci kez girilemez
    assert any("zaten girilmiş" in m.value for m in at.info)


def test_islem_gecmisi_silinen_islemleri_gizler(at):
    R = at.session_state["repo"]
    gid = gider.gider(R, "test", kategori="Kira", tutar=10, odeme_hesabi="NAKIT")
    iptal.iptal_et(R, "test", gid, "")
    at.switch_page("views/ayarlar.py").run()
    _hatasiz(at)
    tablo = at.dataframe[-1].value
    assert list(tablo.columns) == ["Zaman", "Eylem", "Detay", "Kullanıcı", "Kayıt"]
    # tarih yalnızca 📅 düğmesiyle; Eylem / Ara / Kullanıcı filtreleri yok
    assert not [d for d in at.date_input if d.key in ("log_bas", "log_bit")]
    assert "log_eylem" not in [x.key for x in at.selectbox]
    assert "log_kul" not in [x.key for x in at.multiselect]
    # Silinen giderin GIDER ve IPTAL satırları gizli; log kaydı tabloda durur
    assert gid not in set(tablo["Kayıt"])
    assert [k["eylem"] for k in R.read(schema.LOG) if k["kayit_id"] == gid] == ["GIDER", "IPTAL"]


def test_ekstre_ve_fiste_pdf_whatsapp_gonderme(at):
    R = at.session_state["repo"]
    m = next(c for c in cari.cari_listesi(R)
             if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id) and c.bakiye)
    at.session_state["ekstre_cari"] = m.cari_id
    at.switch_page("views/cariler.py").run()
    _hatasiz(at)
    govdeler = [h.proto.body for h in at.get("html")]
    assert any("Ekstreyi PDF olarak WhatsApp" in g for g in govdeler)     # ekstre
    assert any("PDF&#x27;i WhatsApp&#x27;tan gönder" in g or "PDF'i WhatsApp'tan gönder" in g
               for g in govdeler)                                      # son alışveriş fişi
    indir = [b for b in at.get("download_button") if "PDF indir" in b.proto.label]
    assert len(indir) >= 2


def test_pos_tahsilatini_bankaya_aktar(at):
    """POS: "Parayı cariye aktar" yok; "Bankaya aktar" ile banka dokunarak seçilir,
    mavi bilgi "… bankasına geçecek gelir" olur; para ve komisyon o bankada görünür."""
    R = at.session_state["repo"]
    from services import ayarlar, banka
    from tests.yardimci import kasa as kasa_bakiye
    ayarlar.pos_oranlari_ayarla(R, "test@example.com", ["2,55"])
    z = banka.banka_ekle(R, "test@example.com", ad="Ziraat")
    banka.banka_ekle(R, "test@example.com", ad="Garanti")
    m = _musteri(R)
    mb, pos = cari.bakiye(R, m), kasa_bakiye(R).get("POS", 0)
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "💵 Tahsilat")
    at.selectbox(key="tah_musteri_0").set_value(m).run()
    at.text_input(key=f"tah_tutar_{m}_0").input("1000").run()
    at.radio(key="tah_hesap_0").set_value("POS").run()
    _hatasiz(at)
    assert not [x for x in at.toggle if x.key == "tah_pos_aktar_0"]   # cariye aktar kalktı
    assert not any("geçecek" in x.value for x in at.info)               # banka seçilmeden
    assert _dugme(at, "Tahsilatı kaydet").disabled                     # banka zorunlu
    at.segmented_control(key="tah_pos_banka_0").set_value(z).run()
    _hatasiz(at)
    assert any("**Ziraat** bankasına geçecek **gelir**: 974,50" in x.value for x in at.info)
    _dugme(at, "Tahsilatı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m) == mb - 1000
    assert kasa_bakiye(R).get("POS", 0) == pos
    assert z not in banka.banka_bakiyeleri(R)                          # 1 iş günü sonra
    assert any("günü bankaya geçer" in s.value for s in at.success)
    assert any("(POS) → Ziraat" in s.value for s in at.success)
    at.switch_page("views/banka.py").run()
    _hatasiz(at)
    assert any("Yolda: 974,50" in x.value and "Ziraat" in x.value for x in at.info)


def test_tahsilatta_banka_secilir(at):
    """Ödeme hesabı Banka: banka seçilmeden kayıt düğmesi pasif; seçilen bankaya yazılır."""
    R = at.session_state["repo"]
    from services import banka
    z = banka.banka_ekle(R, "test@example.com", ad="Ziraat")
    g = banka.banka_ekle(R, "test@example.com", ad="Garanti")
    m = _musteri(R)
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "💵 Tahsilat")
    at.selectbox(key="tah_musteri_0").set_value(m).run()
    at.text_input(key=f"tah_tutar_{m}_0").input("250").run()
    at.radio(key="tah_hesap_0").set_value("BANKA").run()
    _hatasiz(at)
    assert _dugme(at, "Tahsilatı kaydet").disabled
    at.segmented_control(key="tah_banka_0").set_value(g).run()
    _dugme(at, "Tahsilatı kaydet").click().run()
    _hatasiz(at)
    b = banka.banka_bakiyeleri(R)
    assert b[g] == Decimal("250.00") and z not in b


def test_banka_ekrani_banka_ekle(at):
    R = at.session_state["repo"]
    from services import banka
    at.switch_page("views/banka.py").run()
    _hatasiz(at)
    ad = next(x for x in at.text_input if x.label == "Banka adı *")
    ad.input("Ziraat")
    next(b for b in at.button if b.label == "Bankayı ekle").click().run()
    _hatasiz(at)
    assert [b.ad for b in banka.bankalar(R)] == ["Ziraat"]


def test_tahsilatta_pos_adi(at):
    R = at.session_state["repo"]
    m = _musteri(R)
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "💵 Tahsilat")
    at.selectbox(key="tah_musteri_0").set_value(m).run()
    r = at.radio(key="tah_hesap_0")
    assert "Kredi kartı (POS)" in r.options and "POS" not in r.options
    at.text_input(key=f"tah_tutar_{m}_0").input("100").run()
    at.radio(key="tah_hesap_0").set_value("POS").run()        # değer yine POS
    _hatasiz(at)
    assert at.segmented_control(key="tah_pos_taksit_0")       # çekim şekli aynen


def test_kasa_ve_banka_arasi_aktarim(at):
    """Kasa > Bankaya aktar: nakit → banka. Banka > Kasaya aktar: banka → kasa (ya da başka
    bankaya). Devir > Kasa / Banka'da POS yok, banka seçilir."""
    R = at.session_state["repo"]
    from services import banka
    from tests.yardimci import kasa as kasa_bakiye
    z = banka.banka_ekle(R, "test@example.com", ad="Ziraat")
    g = banka.banka_ekle(R, "test@example.com", ad="Garanti")
    nakit = kasa_bakiye(R).get("NAKIT", 0)
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    assert at.segmented_control(key="bankaya_aktar_banka_0").options == ["Ziraat", "Garanti"]
    at.segmented_control(key="bankaya_aktar_banka_0").set_value(z).run()
    at.text_input(key="bankaya_aktar_tutar_0").input("300").run()
    _dugme(at, "Bankaya aktar").click().run()
    _hatasiz(at)
    assert kasa_bakiye(R)["NAKIT"] == nakit - 300
    assert banka.banka_bakiyeleri(R)[z] == Decimal("300.00")

    at.switch_page("views/banka.py").run()
    _hatasiz(at)
    at.segmented_control(key="kasaya_aktar_kaynak_0").set_value(f"BANKA:{z}").run()
    assert at.segmented_control(key="kasaya_aktar_hedef_0").options == ["Kasa", "Garanti"]
    at.text_input(key="kasaya_aktar_tutar_0").input("100").run()
    _dugme(at, "Kasaya aktar").click().run()
    _hatasiz(at)
    assert kasa_bakiye(R)["NAKIT"] == nakit - 200
    assert banka.banka_bakiyeleri(R)[z] == Decimal("200.00")
    # bankadan bankaya
    at.segmented_control(key="kasaya_aktar_kaynak_1").set_value(f"BANKA:{z}").run()
    at.segmented_control(key="kasaya_aktar_hedef_1").set_value(f"BANKA:{g}").run()
    at.text_input(key="kasaya_aktar_tutar_1").input("50").run()
    _dugme(at, "Bankaya aktar").click().run()
    _hatasiz(at)
    assert banka.banka_bakiyeleri(R)[g] == Decimal("50.00")
    # Banka > Açılış: her banka ayrı
    assert at.selectbox(key="banka_acilis_hesap_0").options == ["Ziraat", "Garanti"]

    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📒 Devir")
    at.segmented_control(key="devir_tur").set_value("Kasa / Banka").run()
    assert at.radio(key="kdv_hesap_0").options == ["Kasa", "Banka"]
    at.radio(key="kdv_hesap_0").set_value("BANKA").run()
    _hatasiz(at)
    at.segmented_control(key="kdv_banka_0").set_value(z).run()
    _hatasiz(at)
    assert _dugme(at, "Ziraat devrini kaydet")


def test_kasa_yalnizca_nakit(at):
    """Kasa > Hareketler yalnızca nakittir; Giderler kasa ve banka giderlerini birlikte gösterir."""
    R = at.session_state["repo"]
    from services import banka
    from services import gider as gider_srv
    g = banka.banka_ekle(R, "test@example.com", ad="Garanti")
    gider_srv.gider(R, "test@example.com", kategori="Kira", tutar=70, odeme_hesabi="BANKA",
                    banka_id=g)
    gider_srv.gider(R, "test@example.com", kategori="Elektrik", tutar=40, odeme_hesabi="NAKIT")
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    assert not [x for x in at.radio if x.key == "kasa_hesap"]
    assert [m.label for m in at.metric][0] == "Kasa bakiyesi"
    hareket = [d.value for d in at.dataframe if "Saat" in d.value.columns][0]
    assert "Hesap" not in hareket.columns
    assert not any("Kira" in str(a) for a in hareket["Açıklama"])
    gider_t = [d.value for d in at.dataframe if "Kategori" in d.value.columns
               and "Tutar" in d.value.columns][0]
    assert list(gider_t.columns) == ["Tarih", "Kategori", "Tutar", "Nereden"]
    nereden = dict(zip(gider_t["Tutar"], gider_t["Nereden"]))
    assert nereden["40,00 ₺"] == "Kasa" and nereden["70,00 ₺"] == "Banka (Garanti)"


def test_son_giderlerde_silinen_gider_gorunmez(at):
    """Kasa > Giderler: silinen (iptal edilen) gider listeden kalkar."""
    R = at.session_state["repo"]
    from services import gider as gider_srv
    from services import iptal as iptal_srv
    a = gider_srv.gider(R, "test@example.com", kategori="Kira", tutar=111, odeme_hesabi="NAKIT")
    b = gider_srv.gider(R, "test@example.com", kategori="Elektrik", tutar=222,
                        odeme_hesabi="NAKIT")
    iptal_srv.iptal_et(R, "test@example.com", a, "")
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    tablo = [d.value for d in at.dataframe if "Nereden" in d.value.columns][0]
    assert "Durum" not in tablo.columns
    assert "222,00 ₺" in set(tablo["Tutar"]) and "111,00 ₺" not in set(tablo["Tutar"])
    assert b


def test_banka_hesap_ekstresi_carinin_ekstresini_acar(at):
    """Banka > Hareketler: 'İptal edilenleri göster' yoktur; 'Hesap ekstresi' düğmesi
    Cariler > Ekstre'yi seçilen işlemin carisiyle açar (AppTest tablo kutucuğunu
    taklit edemez: düğmenin bıraktığı yönlendirme test edilir)."""
    R = at.session_state["repo"]
    m = _musteri(R)
    at.switch_page("views/banka.py").run()
    _hatasiz(at)
    assert not any(t.label == "İptal edilenleri göster" for t in at.toggle)
    at.session_state["_git_ekstre"] = m
    at.switch_page("views/cariler.py").run()
    _hatasiz(at)
    assert at.selectbox(key="ekstre_cari").value == m
    assert at.session_state["cari_sekme"] == "📄 Ekstre"


def test_devirde_yil_sonu_devir_bakiyesi(at):
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📒 Devir")
    at.segmented_control(key="devir_tur").set_value("Yıl sonu").run()
    _hatasiz(at)
    assert any("Yıl sonu devir bakiyesi" in s.value for s in at.subheader)
    yil = at.selectbox(key="yil_sonu_yil").value
    assert any(f"{yil}'den {yil + 1}'ye devir bakiyesi" in i.value for i in at.info)


def test_raporlarda_taksit_tahsilat_orani_yok(at):
    at.switch_page("views/raporlar.py").run()
    _hatasiz(at)
    assert not any("Taksit tahsilat oranı" in m.label for m in at.metric)


def test_hicbir_ekranda_iptal_edilenleri_goster_yok(at):
    R = at.session_state["repo"]
    for sayfa in ("views/kasa.py", "views/banka.py", "views/cariler.py", "views/stok.py",
                  "views/ayarlar.py"):
        at.switch_page(sayfa).run()
        _hatasiz(at)
        assert not any(t.label == "İptal edilenleri göster" for t in at.toggle), sayfa
    m = _musteri(R)
    at.session_state["_git_ekstre"] = m
    at.switch_page("views/cariler.py").run()
    _hatasiz(at)
    assert not any(t.label == "İptal edilenleri göster" for t in at.toggle)


def test_gider_islem_girde_yok_kasada_bankadan_da_girilir(at):
    """Gider İşlem Gir'den Kasa > Giderler'e taşındı; bankadan ödenen de oradan girilir."""
    from services import banka
    R = at.session_state["repo"]
    at.session_state["islem_secim"] = "🧾 Gider"   # eski oturumdan kalan seçim hata vermez
    at.switch_page("views/islem_gir.py").run()
    _hatasiz(at)
    assert not any("Gider" in o for o in at.segmented_control(key="islem_ana").options)
    b1 = banka.banka_ekle(R, "t@example.com", ad="Örnekbank")
    banka.banka_ekle(R, "t@example.com", ad="İkincibank")
    at.switch_page("views/kasa.py").run()
    kasa_once = at.metric[0].value
    at.text_input(key="gid_tutar_0").input("250").run()
    at.radio(key="gid_hesap_0").set_value("BANKA").run()
    assert _dugme(at, "Gideri kaydet").disabled              # banka seçilmedi
    at.segmented_control(key="gid_hesap_0_banka").set_value(b1).run()
    _dugme(at, "Gideri kaydet").click().run()
    _hatasiz(at)
    assert banka.banka_bakiyeleri(R)[b1] == -250
    assert at.metric[0].value == kasa_once                   # kasadan düşmedi
    tablo = [d.value for d in at.dataframe if "Nereden" in d.value.columns][0]
    assert "Banka (Örnekbank)" in set(tablo["Nereden"])


def test_giderde_pos_ve_cariye_aktar_yok(at):
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    r = next(x for x in at.radio if x.key.startswith("gid_hesap_"))
    assert r.options == ["Kasa", "Banka"]   # POS ve Cariye aktar yok


def test_banka_eski_pos_suzgeci(at):
    """Eski POS hesabında bakiye varsa Banka > Hareketler'de "POS (eski)" süzgeci çıkar ve
    o bakiyenin hangi kayıtlardan geldiği görünür."""
    R = at.session_state["repo"]
    from services import banka
    from tests.yardimci import kasa as kasa_bakiye
    banka.banka_ekle(R, "test@example.com", ad="Örnekbank")
    pos = kasa_bakiye(R).get("POS", 0)
    assert pos   # demo veride eski POS tahsilatları var
    at.switch_page("views/banka.py").run()
    _hatasiz(at)
    sec = at.segmented_control(key="banka_filtre")
    assert "POS (eski)" in sec.options
    sec.set_value("__POS__").run()
    _hatasiz(at)
    from utils.para import tl
    assert next(m for m in at.metric if m.label == "POS (eski) bakiyesi").value == tl(pos)
    tablo = [d.value for d in at.dataframe if "Saat" in d.value.columns][0]
    assert len(tablo) > 0


def test_odemede_sirket_kredi_karti(at):
    """Banka > Kartlar'da kart eklenir; Ödeme'de "💳 Kredi kartı (şirket)" ile ödenir
    (kasa/banka değişmez, kart borcu artar); kart borcu bankadan ödenir."""
    R = at.session_state["repo"]
    from services import banka
    from services import kart as kart_srv
    from tests.yardimci import kasa as kasa_bakiye
    z = banka.banka_ekle(R, "test@example.com", ad="Örnekbank")
    at.switch_page("views/banka.py").run()
    _hatasiz(at)
    assert "Kartlar" in [t.label for t in at.tabs]
    at.text_input(key="kart_ekle_ad_0").input("Banka ticari").run()
    at.text_input(key="kart_ekle_limit_0").input("50000").run()
    _dugme(at, "Kartı ekle").click().run()
    _hatasiz(at)
    kk = kart_srv.kartlar(R)[0].kart_id
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    tb, nakit = cari.bakiye(R, t), kasa_bakiye(R)
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📤 Ödeme")
    at.selectbox(key="odm_tedarikci_0").set_value(t).run()
    at.text_input(key=f"odm_tutar_{t}_0").input("1200").run()
    r = at.radio(key="odm_hesap_0")
    assert r.options[-1] == "💳 Kredi kartı (şirket)"
    r.set_value("__KART__").run()
    _hatasiz(at)
    assert at.segmented_control(key="odm_hesap_0_kart").value == kk   # tek kart: seçili
    _dugme(at, "Ödemeyi kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, t) == tb + 1200
    assert kasa_bakiye(R) == nakit
    assert kart_srv.kart(R, kk).borc == Decimal("1200.00")
    # Kart borcu bankadan ödenir
    kart_srv.kart_borcu_ode(R, "test@example.com", kart_id=kk, tutar=1200,
                            odeme_hesabi="BANKA", banka_id=z)
    assert kart_srv.kart(R, kk).borc == 0
    assert banka.banka_bakiyeleri(R)[z] == Decimal("-1200.00")


def test_kart_limit_asimi_kaydi_engellemez(at):
    """Limit aşılınca sarı uyarı çıkar ama kayıt yapılır; kalan limit eksiye düşer."""
    R = at.session_state["repo"]
    from services import kart as kart_srv
    kk = kart_srv.kart_ekle(R, "test@example.com", ad="Örnek Kart", limit=300000)
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📤 Ödeme")
    at.selectbox(key="odm_tedarikci_0").set_value(t).run()
    at.text_input(key=f"odm_tutar_{t}_0").input("400000").run()
    at.radio(key="odm_hesap_0").set_value("__KART__").run()
    _hatasiz(at)
    assert any("limiti aşıyor" in w.value for w in at.warning)
    assert not _dugme(at, "Ödemeyi kaydet").disabled
    _dugme(at, "Ödemeyi kaydet").click().run()
    _hatasiz(at)
    assert kart_srv.kart(R, kk).kalan_limit == Decimal("-100000.00")


def test_stok_ekstre_sekmesi(at):
    """Stok > Ekstre: ürün seçilir; Giren/Çıkan, güncel stok, yürüyen kalanlı tablo, PDF."""
    R = at.session_state["repo"]
    v = next(x for x in stok.varyant_listesi(R, sadece_aktif=True) if x.stok > 0)
    at.switch_page("views/stok.py").run()
    _hatasiz(at)
    assert [t.label for t in at.tabs][-2] == "Ekstre"
    at.selectbox(key="stok_ekstre_urun").set_value(v.varyant_id).run()
    _hatasiz(at)
    assert {"Giren", "Çıkan"} <= {m.label for m in at.metric}
    assert any(f"Güncel stok: {v.stok} adet" in m.value for m in at.markdown)
    tablo = [d.value for d in at.dataframe if "Giren" in d.value.columns][0]
    assert tablo.iloc[0]["Kalan"] == v.stok


def test_fatura_iade_dugmeleri_ve_kayit(at):
    """İadeler açılır menüdedir (Teklif, iade, devir)."""
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    # Satış iadesi: müşteri → ürün kartı → kaydet; stok +, borç −
    _islem(at, "↩️ Satış iade")
    _hatasiz(at)
    m = _musteri(R)
    key = next(x.key for x in at.selectbox if x.key.startswith("siade_cari_"))
    at.selectbox(key=key).set_value(m).run()
    v = stok.varyant_listesi(R, sadece_aktif=True)[0]
    _urun_sec(at, "siade_k_", v.varyant_id)
    _hatasiz(at)
    metin = " ".join(x.value for x in at.markdown)
    assert "Şu anki borcu" in metin and "İadeden sonra borcu" in metin

    def onizleme():
        e = next(e for e in at.expander if "Fatura önizlemesi" in e.label)
        return e.get("html")[0].proto.body
    assert "SATIŞ İADE FİŞİ" in onizleme() and "Fiş No: 0001" in onizleme()
    onceki, stok0 = cari.bakiye(R, m), stok.stok_adedi(R, v.varyant_id)
    _dugme(at, "İadeyi kaydet").click().run()
    _hatasiz(at)
    i = R.read(schema.ISLEMLER)[-1]
    assert i["tip"] == "SATIS_IADE" and Decimal(str(i["toplam"])) == v.satis_fiyat
    assert stok.stok_adedi(R, v.varyant_id) == stok0 + 1
    assert cari.bakiye(R, m) == onceki - v.satis_fiyat
    assert at.session_state["sepet_siade"] == []
    # Alış iadesi: tedarikçi → ürün (alış fiyatıyla) → kaydet; stok −
    _islem(at, "↪️ Alış iade")
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    key = next(x.key for x in at.selectbox if x.key.startswith("aiade_cari_"))
    at.selectbox(key=key).set_value(t).run()
    _urun_sec(at, "aiade_k_", v.varyant_id)
    _hatasiz(at)
    assert "ALIŞ İADE FİŞİ" in onizleme() and "İadeden sonra" in onizleme()
    onceki_t = cari.bakiye(R, t)
    _dugme(at, "İadeyi kaydet").click().run()
    _hatasiz(at)
    assert R.read(schema.ISLEMLER)[-1]["tip"] == "ALIS_IADE"
    assert stok.stok_adedi(R, v.varyant_id) == stok0
    assert cari.bakiye(R, t) == onceki_t + v.alis_fiyat


def test_kasa_giderler_ekstre_dugmesi_gider_fisini_acar(at):
    """Kasa > Giderler: satır seçilince işlem kutusunda 📄 Ekstre; basınca gider fişi açılır."""
    R = at.session_state["repo"]
    from services import gider as gider_srv
    iid = gider_srv.gider(R, "test@example.com", kategori="Kira", tutar=10,
                          odeme_hesabi="NAKIT", aciklama="Aralık kirası")
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    gider_t = [d for d in at.dataframe if "Kategori" in d.value.columns
               and "Tutar" in d.value.columns][0]
    sira = list(gider_t.value["Kategori"]).index("Kira")
    at.session_state[gider_t.key] = {"selection": {"rows": [sira], "columns": []}}
    at.run()
    _hatasiz(at)
    _dugme(at, "📄 Ekstre").click().run()
    _hatasiz(at)
    metin = " ".join(x.value for x in at.markdown)
    assert "Gider fişi" in metin and "Kira" in metin and "10,00" in metin
    assert any("Aralık kirası" in c.value for c in at.caption)
    assert not any("WhatsApp" in b.label for b in at.button)   # PDF/WhatsApp yok


def test_stok_renkli_urun_ekle_listede_tek_satir_ve_renk_ekle(at):
    """Yeni ürün: renk/döşemeler ayrı adetlerle; listede tek satır; Düzenle'den renk eklenir."""
    R = at.session_state["repo"]
    at.switch_page("views/stok.py").run()
    yv = at.session_state["yu_surum"]
    at.text_input(key=f"yu_ad_{yv}").input("MDF Masa")
    at.text_input(key=f"yu_alis_{yv}").input("2000")
    at.text_input(key=f"yu_satis_{yv}").input("3500")
    at.toggle(key=f"yu_renkli_{yv}").set_value(True).run()
    _hatasiz(at)
    assert f"yu_acilis_{yv}" not in [x.key for x in at.number_input]   # tek açılış kutusu yok
    at.text_input(key=f"yu_renk_{yv}_0").input("Mavi")
    at.number_input(key=f"yu_renk_adet_{yv}_0").set_value(10)
    at.text_input(key=f"yu_renk_{yv}_1").input("Yeşil")
    at.number_input(key=f"yu_renk_adet_{yv}_1").set_value(7).run()
    _dugme(at, "Renk ekle").click().run()
    at.text_input(key=f"yu_renk_{yv}_2").input("Kırmızı")
    at.number_input(key=f"yu_renk_adet_{yv}_2").set_value(3).run()
    assert any("17" not in m.value and "20 adet" in m.value for m in at.markdown)
    _dugme(at, "Ürünü kaydet").click().run()
    _hatasiz(at)
    mdf = [v for v in stok.varyant_listesi(R) if v.urun_ad == "MDF Masa"]
    assert sorted((v.renk, v.stok) for v in mdf) == [("Kırmızı", 3), ("Mavi", 10), ("Yeşil", 7)]
    assert len({v.urun_id for v in mdf}) == 1
    assert {v.satis_fiyat for v in mdf} == {Decimal("3500")}
    # Liste: tek satır, Stok = toplam, Renkler sütununda dağılım
    at.text_input(key="stok_ara").input("MDF").run()
    liste = next(d.value for d in at.dataframe if "Renkler" in getattr(d.value, "columns", []))
    assert list(liste["Ürün"]) == ["MDF Masa"] and list(liste["Stok"]) == [20]
    assert liste.iloc[0]["Renkler"] == "Kırmızı 3 · Mavi 10 · Yeşil 7"
    # Düzenle: bu ürüne yeni renk
    at.selectbox(key="urun_duzenle_sec").set_value(mdf[0].varyant_id).run()
    rv = at.session_state["yr_surum"]
    at.text_input(key=f"yr_ad_{mdf[0].varyant_id}_{rv}").input("Beyaz")
    at.number_input(key=f"yr_adet_{mdf[0].varyant_id}_{rv}").set_value(5).run()
    at.button(key=f"yr_ekle_{mdf[0].varyant_id}_{rv}").click().run()
    _hatasiz(at)
    mdf = [v for v in stok.varyant_listesi(R) if v.urun_ad == "MDF Masa"]
    assert ("Beyaz", 5) in [(v.renk, v.stok) for v in mdf]
    assert len({v.urun_id for v in mdf}) == 1


def test_satista_renkli_urun_tek_satir_renk_dugmeyle_secilir(at):
    R = at.session_state["repo"]
    stok.urun_ekle_tam(R, "test", ad="70x110 masa", alis_fiyat=4000, satis_fiyat=6500,
                       renkler=[("Beyaz", 0), ("Hazar", 3), ("İrony", 5)])
    g = [v for v in stok.varyant_listesi(R) if v.urun_ad == "70x110 masa"]
    irony = next(v for v in g if v.renk == "İrony")
    at.switch_page("views/islem_gir.py").run()
    _satis_musterisi_sec(at, R)
    kutu = at.selectbox(key="sat_urun_sec")
    assert "URUN:" + irony.urun_id in kutu.options or any(
        "70x110 masa (3 renk · Stok: 8)" == o for o in kutu.options)
    assert not any(o.startswith("70x110 masa – ") for o in kutu.options)
    kutu.set_value("URUN:" + irony.urun_id).run()
    _hatasiz(at)
    renk = at.button_group(key="sat_renk_sec")
    assert renk.options == ["Beyaz (0)", "Hazar (3)", "İrony (5)"]
    renk.set_value(irony.varyant_id).run()
    _hatasiz(at)
    assert [s["varyant_id"] for s in at.session_state["sepet_satis"]] == [irony.varyant_id]
    assert "sat_renk_sec" not in [b.key for b in at.button_group]   # renk kutusu kapandı
    # Stok listesi: yalnızca stokta olan renkler
    at.switch_page("views/stok.py").run()
    at.text_input(key="stok_ara").input("70x110").run()
    liste = next(d.value for d in at.dataframe if "Renkler" in getattr(d.value, "columns", []))
    assert liste.iloc[0]["Renkler"] == "Hazar 3 · İrony 5 · +1 renk stok yok"


def test_satista_fatura_onizlemesi_kaydetmeden_gorunur(at):
    from utils.para import tl
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    _satis_musterisi_sec(at, R)
    assert not any("Fatura önizlemesi" in e.label for e in at.expander)   # sepet boş
    vid = _sepete_ekle(at, R)
    v = next(x for x in stok.varyant_listesi(R) if x.varyant_id == vid)
    once = len(R.read("islemler"))
    at.number_input(key=f"sat_adet_{vid}").set_value(2).run()
    _hatasiz(at)
    onizleme = next(e for e in at.expander if "Fatura önizlemesi" in e.label)
    html = onizleme.get("html")[0].proto.body
    borc = cari.bakiye(R, _musteri(R))
    assert v.urun_ad in html and tl(v.satis_fiyat * 2) in html
    from services import dokum
    assert f"Fiş No: {dokum.siradaki_fis_no(R)}" in html
    assert tl(borc + v.satis_fiyat * 2) in html
    assert len(R.read("islemler")) == once                                 # kayıt yazılmadı


def test_onizleme_kullanici_metnini_kacisler():
    from datetime import date
    from services import dokum, fis_pdf
    html = fis_pdf.onizleme_html("<b>Ali</b>", [dokum.UrunSatiri("<img src=x>", 1, Decimal(5))],
                                       Decimal(0), date(2026, 12, 25))
    assert "<img src=x" not in html and "&lt;img src=x&gt;" in html   # logo dışında resim yok
    assert html.count("<img") == 1 and "&lt;b&gt;Ali" in html


@pytest.mark.parametrize("tur, ad, key, onek, tip", [
    ("SATIS", "satis", "sat_musteri", "sat_", "MUSTERI"),
    ("ALIS", "alis", "alis_tedarikci_0", "alis_k_", "TEDARIKCI")])
def test_faturada_cari_carpiyla_kaldirilir_sepet_durur(at, tur, ad, key, onek, tip):
    R = at.session_state["repo"]
    at.switch_page("views/islem_gir.py").run()
    if tur == "ALIS":
        _islem(at, "📥 Alış")
    c = [str(x["cari_id"]) for x in R.read(schema.CARILER) if x["tip"] == tip]
    at.selectbox(key=key).set_value(c[0]).run()
    vid = next(v.varyant_id for v in stok.varyant_listesi(R, sadece_aktif=True) if v.stok >= 2)
    _urun_sec(at, onek, vid)
    at.number_input(key=f"{onek}adet_{vid}").set_value(2).run()
    at.text_input(key=f"{onek}fiyat_{vid}").input("1.250").run()
    at.button(key=f"cari_kaldir_{ad}").click().run()
    _hatasiz(at)
    assert at.selectbox(key=key).value is None
    assert any("1 ürün duruyor" in x.value for x in at.caption)
    assert not [b for b in at.button if "kaydet" in b.label and not b.disabled]        # carisiz kaydedilmez
    at.selectbox(key=key).set_value(c[-1]).run()
    _hatasiz(at)
    assert at.session_state[f"{key}_secili"] == c[-1]
    assert at.number_input(key=f"{onek}adet_{vid}").value == 2
    assert at.text_input(key=f"{onek}fiyat_{vid}").value == "1.250,00"


def test_satista_birlikte_dusen_parca(at):
    from services import parca
    from tests.yardimci import K
    R = at.session_state["repo"]
    sandalye = stok.urun_ekle_tam(R, K, ad="Sandalye X", satis_fiyat=900, acilis_stogu=10)
    stok.urun_ekle_tam(R, K, ad="Bacak X", renkler=[("Siyah", 60), ("Krom", 4)])
    v = {(x.urun_ad, x.renk): x for x in stok.varyant_listesi(R)}
    siyah, krom = v["Bacak X", "Siyah"].varyant_id, v["Bacak X", "Krom"].varyant_id
    parca.parca_bagla(R, K, urun_id=v["Sandalye X", ""].urun_id,
                      parca_urun_id=v["Bacak X", "Siyah"].urun_id, adet=4)
    at.switch_page("views/islem_gir.py").run()
    m = next(c for c in R.read(schema.CARILER) if c["tip"] == "MUSTERI")
    at.selectbox(key="sat_musteri").set_value(m["cari_id"]).run()
    _urun_sec(at, "sat_", sandalye)
    at.number_input(key=f"sat_adet_{sandalye}").set_value(2).run()
    _hatasiz(at)
    assert _dugme(at, "Satışı kaydet").disabled          # parça seçilmeden kaydedilmez
    at.selectbox(key=f"sat_parca_{sandalye}").set_value(krom).run()
    assert any("yetmiyor" in w.value for w in at.warning)
    at.selectbox(key="sat_odeme_sekli").set_value("HAVALE").run()
    assert not _dugme(at, "Satışı kaydet").disabled      # yetmese de engellenmez
    at.selectbox(key=f"sat_parca_{sandalye}").set_value(siyah).run()
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    assert stok.stok_adedi(R, sandalye) == 8
    assert stok.stok_adedi(R, siyah) == 52 and stok.stok_adedi(R, krom) == 4
    iid = R.read(schema.ISLEMLER)[-1]["islem_id"]
    assert [x["varyant_id"] for x in R.read(schema.ISLEM_SATIRLARI)
            if x["islem_id"] == iid] == [sandalye]       # fişte yalnızca sandalye


def test_satista_bagli_olmayan_ayak_secilir_onizlemede_gorunmez(at):
    from services import parca
    from tests.yardimci import K
    R = at.session_state["repo"]
    masa = stok.urun_ekle_tam(R, K, ad="Ayaklı masa X", satis_fiyat=5000, acilis_stogu=5)
    ayak = stok.urun_ekle_tam(R, K, ad="Masa ayağı X", acilis_stogu=9)
    at.switch_page("views/islem_gir.py").run()
    m = next(c for c in R.read(schema.CARILER) if c["tip"] == "MUSTERI")
    at.selectbox(key="sat_musteri").set_value(m["cari_id"]).run()
    _urun_sec(at, "sat_", masa)
    at.selectbox(key="sat_odeme_sekli").set_value("NAKIT").run()
    kutu = at.selectbox(key=f"sat_parca_{masa}")
    assert kutu.value == "YOK" and not _dugme(at, "Satışı kaydet").disabled   # isteğe bağlı
    assert not any("Ayaklı masa" in o for o in kutu.options)
    kutu.set_value(ayak).run()
    _hatasiz(at)
    assert f"sat_padet_{masa}" not in [n.key for n in at.number_input]   # takım: adet sorulmaz
    assert any("1 takım ayak" in x.value for x in at.markdown)
    onizleme = [h.proto.body for h in at.get("html") if "Ayaklı masa X" in h.proto.body]
    assert onizleme and not any("Masa ayağı" in h for h in onizleme)
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    assert stok.stok_adedi(R, masa) == 4 and stok.stok_adedi(R, ayak) == 8
    uid = next(v.urun_id for v in stok.varyant_listesi(R) if v.varyant_id == masa)
    assert [b.adet for b in parca.baglar(R, uid)] == [1]     # sonraki satışta hazır gelir


def test_stok_acik_giris(at):
    R = at.session_state["repo"]
    v = stok.varyant_listesi(R, sadece_aktif=True)[0]
    at.switch_page("views/stok.py").run()
    _urun_sec(at, "acik_giris_k_", v.varyant_id)
    at.number_input(key=f"acik_giris_k_adet_{v.varyant_id}").set_value(3).run()
    _dugme(at, "Girişi kaydet (3 adet)").click().run()
    _hatasiz(at)
    assert stok.stok_adedi(R, v.varyant_id) == v.stok + 3
    # Çıkışta stoktan fazlası kaydedilemez
    at.segmented_control(key="acik_yon").set_value("cikis").run()
    _urun_sec(at, "acik_cikis_k_", v.varyant_id)
    at.number_input(key=f"acik_cikis_k_adet_{v.varyant_id}").set_value(v.stok + 4).run()
    assert _dugme(at, "Çıkışı kaydet").disabled


def test_raporlar_favoriler_sekmesi(at):
    at.switch_page("views/raporlar.py").run()
    _hatasiz(at)
    assert [t.label for t in at.tabs] == ["Özet", "Daireler", "Favoriler"]
    govde = "".join(h.proto.body for h in at.tabs[2].get("html"))
    assert "Ayın favori ürünü" in govde and "Ayın müşterisi" in govde
    # Satışsız ayda da tüm başlıklar durur, karşılığında "Veri yok" yazar
    yil = at.selectbox(key="rapor_yil")
    yil.set_value(int(yil.options[-1])).run()
    _hatasiz(at)
    govde = "".join(h.proto.body for h in at.tabs[2].get("html"))
    for baslik in ("Ayın favori ürünü", "En çok kazandıran", "Favori renk", "Ayın müşterisi",
                   "En iyi gün"):
        assert baslik in govde
    assert govde.count("Veri yok") == 10   # favori ürün + 4 kart + 5 ürün satırı
    assert at.tabs[2].dataframe[0].value["Müşteri"].tolist() == ["Veri yok"]
    assert not at.tabs[2].info


def test_ayarlardan_satis_fis_no_sifirlama(at):
    at.switch_page("views/ayarlar.py").run()
    assert at.button(key="fis_no_sifirla_SATIS").disabled
    at.checkbox(key="fis_no_onay_SATIS").check().run()
    at.button(key="fis_no_sifirla_SATIS").click().run()
    _hatasiz(at)
    assert any("Sıradaki satış fişi: **0001**" in m.value for m in at.markdown)


def _paket_sat(at, R):
    """Demo paketini satış ekranında seçer; "veya"lı koltuk henüz seçilmemiştir."""
    from services import paket
    p, = paket.paketler(R)
    at.switch_page("views/islem_gir.py").run()
    _satis_musterisi_sec(at, R)
    at.selectbox(key="sat_paket_sec").set_value(p.paket_id).run()
    _hatasiz(at)
    return p


def test_paket_satisi_ekrandan(at):
    from services import dokum
    from utils.para import tl
    R = at.session_state["repo"]
    m, once = _musteri(R), stok.stok_adetleri(R)
    borc = cari.bakiye(R, m)
    p = _paket_sat(at, R)
    at.selectbox(key="sat_odeme_sekli").set_value("NAKIT").run()
    assert _dugme(at, "Satışı kaydet").disabled          # koltuk mu köşe mi seçilmedi
    no = next(n for n, k in enumerate(p.kalemler) if len(k) > 1)
    kose = p.kalemler[no][1].renkler[0]
    at.selectbox(key=f"sat_pksec_{p.paket_id}_{no}").set_value(kose.varyant_id).run()
    _hatasiz(at)
    assert not _dugme(at, "Satışı kaydet").disabled
    # Müşteriye özel: sandalye 2 → 4, komodin çıkar, lambader ekle, fiyat değiştir
    sand = next(n for n, k in enumerate(p.kalemler) if k[0].ad == "Sandalye Örnek")
    komodin = next(n for n, k in enumerate(p.kalemler) if k[0].ad == "Komodin Örnek")
    at.number_input(key=f"sat_pkk_{p.paket_id}_{sand}").set_value(4).run()
    at.button(key=f"sil_pkk_{p.paket_id}_{komodin}").click().run()
    lamba = next(v for v in stok.varyant_listesi(R) if v.urun_ad == "Lambader Örnek")
    at.selectbox(key=f"sat_pkekle_{p.paket_id}").set_value(lamba.urun_id).run()
    at.text_input(key=f"sat_pkfiyat_{p.paket_id}").input("135000").run()
    berjer = next(v for v in stok.varyant_listesi(R) if v.urun_ad == "Berjer Örnek")
    _urun_sec(at, "sat_", berjer.varyant_id)             # paketle birlikte tek ürün
    _hatasiz(at)
    # Sayfa değişince paket ve seçimler durur
    at.switch_page("views/kasa.py").run()
    at.switch_page("views/islem_gir.py").run()
    _hatasiz(at)
    onizleme = next(e for e in at.expander if "Fatura önizlemesi" in e.label)
    html = onizleme.get("html")[0].proto.body
    assert "4 × Sandalye Örnek" in html and "Lambader Örnek" in html and "Komodin" not in html
    assert tl(135000 + berjer.satis_fiyat) in html
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    toplam = 135000 + berjer.satis_fiyat
    assert cari.bakiye(R, m) == borc + toplam
    s = stok.stok_adetleri(R)
    sandalye = p.kalemler[sand][0].renkler[0].varyant_id
    assert once[sandalye] - s[sandalye] == 4
    assert once[kose.varyant_id] - s[kose.varyant_id] == 1
    assert once[lamba.varyant_id] - s[lamba.varyant_id] == 1
    assert s[p.kalemler[komodin][0].renkler[0].varyant_id] == once[p.kalemler[komodin][0].renkler[0].varyant_id]
    i = dokum.islem_ozeti(R, m, at.session_state["satis_ozet"]["islem"])[1]
    assert [u.urun for u in i.urunler] == [p.ad, "Berjer Örnek – Hardal"]
    assert any("içindekiler" in c.value for c in at.caption)
    from services import paket
    assert paket.paketler(R)[0].fiyat == p.fiyat         # paketin kendisi değişmedi
    _dugme(at, "Yeni satış").click().run()
    _hatasiz(at)
    assert not at.session_state["sat_paketler"] if "sat_paketler" in at.session_state else True


def test_pakette_depoda_eksikler_listelenir(at):
    R = at.session_state["repo"]
    p = _paket_sat(at, R)
    at.number_input(key=f"sat_pkadet_{p.paket_id}").set_value(3).run()
    _hatasiz(at)
    uyari = next(w.value for w in at.warning if "Depoda eksik" in w.value)
    assert "43 İnç LED TV Örnek: **1 adet**" in uyari and "Buzdolabı" not in uyari
    assert "Temizliği" not in uyari


def test_paket_tanimlama_ekrani(at):
    from services import paket
    R = at.session_state["repo"]
    at.switch_page("views/stok.py").run()
    _hatasiz(at)
    at.selectbox(key="pk_sec").set_value("YENI").run()
    v = at.session_state["pk_surum"]
    uid = {x.urun_ad: x.urun_id for x in stok.varyant_listesi(R)}
    assert _dugme(at, "Paketi kaydet").disabled
    at.text_input(key=f"pk_ad_{v}").input("Öğrenci Paketi").run()
    at.text_input(key=f"pk_fiyat_{v}").input("50000").run()
    for ad in ("Sandalye Örnek", "3+1 Koltuk Örnek", "Kurulum Örnek"):
        at.selectbox(key=f"pk_ekle_{v}").set_value(uid[ad]).run()
    at.number_input(key=f"pk_adet_{v}_{uid['Sandalye Örnek']}").set_value(2).run()
    at.selectbox(key=f"pk_veya_asil_{v}").set_value(uid["3+1 Koltuk Örnek"]).run()
    at.selectbox(key=f"pk_veya_diger_{v}").set_value(uid["Köşe Koltuk Örnek"]).run()
    at.button(key=f"pkb_veya_{v}").click().run()
    _hatasiz(at)
    _dugme(at, "Paketi kaydet").click().run()
    _hatasiz(at)
    yeni = next(p for p in paket.paketler(R) if p.ad == "Öğrenci Paketi")
    assert [[(u.ad, u.adet) for u in k] for k in yeni.kalemler] == [
        [("Sandalye Örnek", 2)], [("3+1 Koltuk Örnek", 1), ("Köşe Koltuk Örnek", 1)],
        [("Kurulum Örnek", 1)]]
    assert at.selectbox(key="pk_sec").value == yeni.paket_id   # yeni paket seçili kaldı
    at.button(key=f"pkb_sil_{yeni.paket_id}").click().run()
    _hatasiz(at)
    assert [p.ad for p in paket.paketler(R)] == ["1+1 Daire Paketi Örnek"]


def test_hizmet_ekleme_ekrani(at):
    R = at.session_state["repo"]
    at.switch_page("views/stok.py").run()
    yv = at.session_state["yu_surum"]
    at.button_group(key=f"yu_tur_{yv}").set_value("HIZMET").run()
    _hatasiz(at)
    assert f"yu_renkli_{yv}" not in [t.key for t in at.toggle]
    at.text_input(key=f"yu_ad_{yv}").input("Nakliye").run()
    at.text_input(key=f"yu_satis_{yv}").input("1500").run()
    _dugme(at, "Hizmeti kaydet").click().run()
    _hatasiz(at)
    v = next(x for x in stok.varyant_listesi(R) if x.urun_ad == "Nakliye")
    assert v.hizmet and v.satis_fiyat == 1500
    liste = next(d.value for d in at.dataframe if "Kritik seviye" in getattr(d.value, "columns", []))
    assert liste.set_index("Ürün").loc["Nakliye", "Durum"] == "Hizmet"
    # Alışta seçilemez, satışta seçilir
    at.selectbox(key="urun_duzenle_sec").set_value(v.varyant_id).run()
    _hatasiz(at)
    assert not any("renk ekle" in e.label or "Birlikte düşen" in e.label for e in at.expander)


def _satis_ekrani_dolu(at, R):
    """Müşteri + bir ürün + ödeme şekli seçilmiş satış ekranı."""
    at.switch_page("views/islem_gir.py").run()
    vid = _sepete_ekle(at, R)
    at.selectbox(key="sat_odeme_sekli").set_value("NAKIT").run()
    _hatasiz(at)
    return vid


def test_satista_daire_ve_teslim(at):
    from datetime import timedelta

    from services import teslimat
    from utils.tarih import bugun, gosterim
    R = at.session_state["repo"]
    m = _musteri(R)
    _satis_ekrani_dolu(at, R)
    assert not _dugme(at, "Satışı kaydet").disabled       # daire isteğe bağlı
    gun = bugun() + timedelta(days=5)
    at.date_input(key="sat_teslim").set_value(gun).run()
    assert _dugme(at, "Satışı kaydet").disabled           # tarih var, daire yok
    assert any("dairenin adını" in w.value for w in at.warning)
    at.text_input(key="sat_daire").input("Deneme Evleri <b>7</b>").run()
    at.switch_page("views/kasa.py").run()                 # sayfa değişince korunur
    at.switch_page("views/islem_gir.py").run()
    _hatasiz(at)
    onizleme = next(e for e in at.expander if "Fatura önizlemesi" in e.label)
    html = onizleme.get("html")[0].proto.body
    assert "Daire: Deneme Evleri &lt;b&gt;7&lt;/b&gt;" in html
    assert f"Teslim tarihi: {gosterim(gun)}" in html
    son_odeme = gosterim(gun + timedelta(days=7))        # vade teslimden başlar
    assert son_odeme in html
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    assert any("Deneme Evleri" in c.value for c in at.caption)
    t = next(t for t in teslimat.bekleyenler(R) if t.adres.startswith("Deneme Evleri"))
    assert (t.cari_id, t.planlanan_tarih, t.islem_id) \
        == (m, gun, at.session_state["satis_ozet"]["islem"])
    assert [gosterim(x["vade"]) for x in R.read(schema.TAKSITLER)
            if x["islem_id"] == t.islem_id] == [son_odeme]
    _dugme(at, "Yeni satış").click().run()                # sonraki satışa taşınmaz
    _satis_ekrani_dolu(at, R)
    assert at.text_input(key="sat_daire").value == ""
    assert at.date_input(key="sat_teslim").value is None
    # Ana Sayfa kartı
    at.switch_page("views/ana_sayfa.py").run()
    _hatasiz(at)
    ana = " ".join(str(h.proto.body) for h in at.get("html"))
    assert "Teslim edilecek daireler" in ana and "5 gün kaldı" in ana
    assert "Deneme Evleri &lt;b&gt;7&lt;/b&gt;" in ana


def test_dairesiz_satista_teslimat_yazilmaz(at):
    R = at.session_state["repo"]
    n = len(R.read(schema.TESLIMATLAR))
    _satis_ekrani_dolu(at, R)
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    assert len(R.read(schema.TESLIMATLAR)) == n


def test_gider_daireye_yazilir(at):
    from services import teslimat
    R = at.session_state["repo"]
    d = teslimat.daireler(R)[0]
    at.switch_page("views/kasa.py").run()
    _hatasiz(at)
    kutu = next(s for s in at.selectbox if s.label == "Hangi dairenin gideri?")
    assert kutu.value is None                             # boşsa genel gider
    kutu.set_value(d.teslimat.islem_id).run()
    next(t for t in at.text_input if t.label.startswith("Tutar")).input("750").run()
    _dugme(at, "Gideri kaydet").click().run()
    _hatasiz(at)
    assert teslimat.daireler(R)[0].kar == d.kar - 750
    from services import rapor as rapor_srv
    assert any(d.ad in g.aciklama for g in rapor_srv.gider_listesi(R))
    assert next(s for s in at.selectbox if s.label == "Hangi dairenin gideri?").value is None


def test_raporlar_daireler_sekmesi(at, monkeypatch):
    from services import teslimat
    from utils.para import tl
    R = at.session_state["repo"]
    from views import daire as daire_ekrani
    monkeypatch.setattr(daire_ekrani, "secimli_tablo", _ilk_satir_secili)
    at.switch_page("views/raporlar.py").run()
    _hatasiz(at)
    d = teslimat.daireler(R)[0]
    tablo = at.tabs[1].dataframe[0].value
    assert tablo["Daire"].tolist() == [x.ad for x in teslimat.daireler(R)]
    assert tablo["Kâr"][0] == tl(d.kar)
    at.button(key="daire_teslim").click().run()
    _hatasiz(at)
    t = next(x for x in teslimat.teslimatlar(R) if x.teslimat_id == d.teslimat.teslimat_id)
    assert t.durum == "TESLIM_EDILDI"
    at.segmented_control(key="daire_suzgec").set_value("teslim").run()
    assert at.tabs[1].dataframe[0].value["Daire"].tolist() == [d.ad]
    at.button(key="daire_geri").click().run()
    _hatasiz(at)
    assert d.ad in [x.adres for x in teslimat.bekleyenler(R)]


def _ilk_satir_secili(df, ad, *, tek=False, **kw):
    """AppTest tabloda satır seçemez: ilk satır seçilmiş gibi davranır."""
    import streamlit as st
    st.dataframe(df, hide_index=True)
    return [0]


def test_ana_sayfa_geciken_musteri_whatsapp_dugmesi(at):
    from urllib.parse import unquote
    from services import taksit
    R = at.session_state["repo"]
    liste = taksit.geciken_musteriler(R)
    assert liste                                             # demo veride geciken var
    metin = " ".join(h.proto.body for h in at.get("html"))
    assert "Ödemesi geciken müşteriler" in metin and liste[0].ad in metin
    linkler = [unquote(x.proto.url) for x in at.get("link_button")]
    assert len(linkler) == sum(1 for m in liste if m.telefon)
    assert any(liste[0].ad in x and x.startswith("https://wa.me/90") for x in linkler)


def test_giderde_tarih_ve_kasa_uyarisi(at):
    """Dünkü gider kendi gününe yazılır; kasa yetmezse uyarır ama engellemez."""
    from datetime import timedelta
    from utils.tarih import bugun
    R = at.session_state["repo"]
    dun = bugun() - timedelta(days=1)
    at.switch_page("views/kasa.py").run()
    next(d for d in at.date_input if (d.key or "").startswith("gid_tarih_")).set_value(dun).run()
    at.text_input(key="gid_tutar_0").input("9.999.999").run()
    assert any("eksiye düşer" in w.value for w in at.warning)
    _dugme(at, "Gideri kaydet").click().run()
    _hatasiz(at)
    i = R.read(schema.ISLEMLER)[-1]
    assert i["tip"] == "GIDER" and str(i["tarih"])[:10] == dun.isoformat()
    # Ödeme ekranında da uyarır
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "📤 Ödeme")
    t = next(c.cari_id for c in cari.cari_listesi(R) if c.tip == "TEDARIKCI")
    at.selectbox(key="odm_tedarikci_0").set_value(t).run()
    next(x for x in at.text_input if (x.key or "").startswith("odm_tutar")).input("100").run()
    assert any("Kasa bakiyesi" in w.value and "eksiye düşer" in w.value for w in at.warning)


def test_ayarlarda_pos_taksit_sayisi_artar_azalir(at):
    """Oranlar sırayla alt alta; en alttaki sayı kutusu yeni taksit satırı ekler / çıkarır."""
    from services import ayarlar, banka
    R = at.session_state["repo"]

    def satirlar():
        return [t.key for t in at.text_input if (t.key or "").startswith("pos_oran_")]

    at.switch_page("views/ayarlar.py").run()
    assert satirlar() == [f"pos_oran_{n}" for n in range(1, 10)]
    at.text_input(key="pos_oran_1").input("2,55").run()
    at.number_input(key="pos_taksit_sayisi").set_value(12).run()
    assert satirlar()[-1] == "pos_oran_12"
    at.text_input(key="pos_oran_12").input("18,4").run()
    at.button(key="pos_kaydet").click().run()
    _hatasiz(at)
    o = ayarlar.oku(R).pos_oranlari
    assert len(o) == 12 and o[0] == Decimal("2.55") and o[11] == Decimal("18.40")
    # Tahsilat'taki çekim şekillerinde de görünür
    banka.banka_ekle(R, "t@example.com", ad="Örnekbank")
    at.switch_page("views/islem_gir.py").run()
    _islem(at, "💵 Tahsilat")
    at.selectbox(key="tah_musteri_0").set_value(_musteri(R)).run()
    next(r for r in at.radio if (r.key or "").startswith("tah_")).set_value("POS").run()
    assert any("12 taksit" in x for x in at.segmented_control(key="tah_pos_taksit_0").options)
    at.switch_page("views/ayarlar.py").run()
    assert len(satirlar()) == 12
    at.number_input(key="pos_taksit_sayisi").set_value(6).run()
    at.text_input(key="pos_oran_6").input("abc").run()
    at.button(key="pos_kaydet").click().run()
    assert at.error and len(ayarlar.oku(R).pos_oranlari) == 12      # hatalı oran kaydedilmez
    at.text_input(key="pos_oran_6").input("9").run()
    at.button(key="pos_kaydet").click().run()
    _hatasiz(at)
    assert len(ayarlar.oku(R).pos_oranlari) == 6


def test_teslim_listesi_ekranda_isaretlenir_ve_ana_sayfada_gorunur(at, monkeypatch):
    from services import teslimat
    from views import daire as daire_ekrani
    monkeypatch.setattr(daire_ekrani, "secimli_tablo", _ilk_satir_secili)
    R = at.session_state["repo"]
    d = teslimat.daireler(R)[0]

    def kutular():
        return [s for s in at.selectbox if (s.key or "").startswith("teslim_durum_")]

    at.switch_page("views/raporlar.py").run()
    _hatasiz(at)
    n = len(kutular())
    assert n and at.button(key="teslim_liste_kaydet").disabled
    kutular()[0].set_value("EKSIK").run()
    next(t for t in at.text_input if (t.key or "").startswith("teslim_notu_")).input("<b>kırık</b>").run()
    assert at.button(key="daire_teslim").disabled            # önce liste kaydedilir
    at.button(key="teslim_liste_kaydet").click().run()
    _hatasiz(at)
    at.button(key="daire_teslim").click().run()
    _hatasiz(at)
    at.switch_page("views/ana_sayfa.py").run()
    _hatasiz(at)
    ana = " ".join(str(h.proto.body) for h in at.get("html"))
    assert d.ad in ana and "Eksik var" in ana and "&lt;b&gt;kırık&lt;/b&gt;" in ana
    assert f"{n - 1} / {n} ürün teslim edildi" in ana


# ---------------------------------------------------------------------------
# Başladığı işi menüye dönmeden bitirme (kullanıcı isteği)
# ---------------------------------------------------------------------------
def _tutar(at):
    return next(t for t in at.text_input if t.label.startswith("Tutar"))


def test_satistan_tahsilata_ve_yeni_satisa(at):
    from utils.para import tl_metin
    R = at.session_state["repo"]
    m = _musteri(R)
    _satis_ekrani_dolu(at, R)
    _dugme(at, "Satışı kaydet").click().run()
    _hatasiz(at)
    at.button(key="satbtn_tahsilat").click().run()
    _hatasiz(at)
    borc = cari.bakiye(R, m)
    assert at.session_state["islem_secim"] == "💵 Tahsilat"
    assert at.selectbox(key="tah_musteri_0").value == m
    assert _tutar(at).value == "" and _dugme(at, "Tahsilatı kaydet").disabled   # tutar boş gelir
    at.button(key="tah_tamami").click().run()
    assert _tutar(at).value == tl_metin(borc)
    _tutar(at).input("1000").run()
    _dugme(at, "Tahsilatı kaydet").click().run()
    _hatasiz(at)
    assert cari.bakiye(R, m) == borc - 1000
    kutu = " ".join(x.value for x in at.markdown)
    assert "Alınan tutar" in kutu and "1.000,00 ₺" in kutu and "Kalan borcu" in kutu
    assert f"{tl_metin(borc - 1000)} ₺" in kutu
    at.button(key="tahbtn_yeni_satis").click().run()
    _hatasiz(at)
    assert at.selectbox(key="sat_musteri").value is None      # boş satış formu
    at.run()                                                  # gelen müşteri bir kez uygulanır
    assert at.session_state["islem_secim"] == "🛒 Satış"


def test_ana_sayfadan_geciken_musteriye_tahsilat(at):
    from services import taksit
    m = taksit.geciken_musteriler(at.session_state["repo"])[0]
    at.button(key=f"gec_tahsilat_{m.cari_id}").click().run()
    _hatasiz(at)
    assert at.selectbox(key="tah_musteri_0").value == m.cari_id
    from utils.para import tl
    notlar = " ".join(c.value for c in at.caption)
    assert f"**{tl(m.kalan)}** kadarının ödeme günü geçti" in notlar
    assert "en eski borçtan" in notlar
    at.selectbox(key="tah_musteri_0").set_value(None).run()   # seçim zorla geri gelmez
    assert at.selectbox(key="tah_musteri_0").value is None


def test_cari_kartindan_satis_tahsilat_ve_bekleyen_teslim(at, monkeypatch):
    from services import teslimat
    from views import ortak
    R = at.session_state["repo"]
    t = teslimat.bekleyenler(R)[0]
    # Başka müşterinin yarım satışı: ürünler durur, müşteri değişir
    digeri = next(c.cari_id for c in cari.cari_listesi(R)
                  if c.tip == "MUSTERI" and c.cari_id != t.cari_id)
    at.switch_page("views/islem_gir.py").run()
    at.selectbox(key="sat_musteri").set_value(digeri).run()
    vid = _sepete_ekle(at, R)
    monkeypatch.setattr(ortak, "secimli_tablo", _ilk_satir_secili)

    def karti_ac():
        at.switch_page("views/cariler.py").run()
        at.text_input(key="cari_ara").input(t.cari_ad).run()
        _hatasiz(at)

    karti_ac()
    assert "Bekleyen teslimler" in " ".join(x.value for x in at.markdown)
    assert t.adres in _html(at)
    at.button(key="cari_kutu_satis").click().run()
    _hatasiz(at)
    assert at.session_state["sat_musteri_secili"] == t.cari_id
    assert [s["varyant_id"] for s in at.session_state["sepet_satis"]] == [vid]
    assert any("Yarım kalan" in i.value for i in at.info)
    karti_ac()
    at.button(key="cari_kutu_tahsilat").click().run()
    _hatasiz(at)
    assert at.selectbox(key="tah_musteri_0").value == t.cari_id


def test_daireden_gider_ekle(at, monkeypatch):
    from services import teslimat
    from views import daire as daire_ekrani
    monkeypatch.setattr(daire_ekrani, "secimli_tablo", _ilk_satir_secili)
    R = at.session_state["repo"]
    d = teslimat.daireler(R)[0]
    at.switch_page("views/raporlar.py").run()
    at.button(key="daire_gider").click().run()
    _hatasiz(at)
    assert at.session_state["kasa_sekme"] == "Giderler"
    assert at.selectbox(key="gid_daire_0").value == d.teslimat.islem_id
    assert at.selectbox(key="gid_kat_0").value == "Nakliye"
    assert any("dairesine yazılacak" in i.value and d.ad in i.value for i in at.info)
    _tutar(at).input("500").run()
    _dugme(at, "Gideri kaydet").click().run()
    _hatasiz(at)
    assert teslimat.daireler(R)[0].kar == d.kar - 500
    assert at.selectbox(key="gid_daire_1").value is None      # sonraki gider genel
    assert not any("dairesine yazılacak" in i.value for i in at.info)


def test_stok_listesinde_secilen_urunun_adedi_degisir(at, monkeypatch):
    from views import ortak
    from tests.yardimci import kasa as kasa_bakiye
    monkeypatch.setattr(ortak, "secimli_tablo", _ilk_satir_secili)
    R = at.session_state["repo"]
    v = next(v for v in stok.varyant_listesi(R, sadece_aktif=True)
             if not v.hizmet and not v.renk and v.stok > 0)
    kasa_once, cari_once = kasa_bakiye(R), [c.bakiye for c in cari.cari_listesi(R)]

    def kutu():
        return next(n for n in at.number_input if n.label == "🔢 Depodaki adet")

    at.switch_page("views/stok.py").run()
    at.text_input(key="stok_ara").input(v.urun_ad).run()
    _hatasiz(at)
    assert kutu().value == v.stok and _dugme(at, "Adedi kaydet").disabled   # değişmeden kayıt yok
    kutu().set_value(v.stok + 3).run()
    assert any(f"kaydedince **{v.stok + 3}** olacak (+3)" in c.value for c in at.caption)
    _dugme(at, "Adedi kaydet").click().run()
    _hatasiz(at)
    assert stok.stok_adedi(R, v.varyant_id) == v.stok + 3
    assert kutu().value == v.stok + 3 and _dugme(at, "Adedi kaydet").disabled
    assert any(f"stok {v.stok} → {v.stok + 3}" in s.value for s in at.success)
    kutu().set_value(0).run()
    _dugme(at, "Adedi kaydet").click().run()
    _hatasiz(at)
    assert stok.stok_adedi(R, v.varyant_id) == 0
    assert (kasa_bakiye(R), [c.bakiye for c in cari.cari_listesi(R)]) == (kasa_once, cari_once)


def test_stok_adedi_renkli_urunde_secili_renge_yazilir_hizmette_cikmaz(at, monkeypatch):
    from views import ortak
    monkeypatch.setattr(ortak, "secimli_tablo", _ilk_satir_secili)
    R = at.session_state["repo"]
    vid = stok.urun_ekle_tam(R, "t@example.com", ad="Renkli Deneme", alis_fiyat=1, satis_fiyat=2,
                             renkler=[("Mavi", 4), ("Yeşil", 5)])
    stok.urun_ekle_tam(R, "t@example.com", ad="Deneme Hizmeti", satis_fiyat=2, hizmet=True)
    uid = next(v.urun_id for v in stok.varyant_listesi(R) if v.renk == "Yeşil"
               and v.urun_ad == "Renkli Deneme")
    renkler = {v.renk: v.varyant_id for v in stok.varyant_listesi(R) if v.urun_id == uid}
    assert vid
    at.switch_page("views/stok.py").run()
    at.text_input(key="stok_ara").input("Renkli Deneme").run()
    at.selectbox(key="stok_kutu_renk").set_value(renkler["Yeşil"]).run()
    next(n for n in at.number_input if n.label == "🔢 Depodaki adet").set_value(9).run()
    _dugme(at, "Adedi kaydet").click().run()
    _hatasiz(at)
    assert [stok.stok_adedi(R, renkler[r]) for r in ("Mavi", "Yeşil")] == [4, 9]
    at.text_input(key="stok_ara").input("Deneme Hizmeti").run()
    _hatasiz(at)
    assert not [n for n in at.number_input if n.label == "🔢 Depodaki adet"]
