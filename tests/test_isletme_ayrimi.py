"""Elya Home, B&K Home programından türetildi: iki işletmenin verisi ve adı karışmamalı."""
import re
from pathlib import Path

import pytest

from core.repo import RepoHatasi, SheetsRepo, yabanci_tablo_engeli

KOK = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("baslik", ["B&K Home Veri", "BK Mobilya", "bk-mobilya veri", "b & k home"])
def test_bk_tablosu_reddedilir(baslik):
    with pytest.raises(RepoHatasi, match="ayrı bir tablo"):
        yabanci_tablo_engeli(baslik)


@pytest.mark.parametrize("baslik", ["Elya Home Veri", "", "Veri tablosu", "Baykal"])
def test_diger_tablolar_acilir(baslik):
    yabanci_tablo_engeli(baslik)


def test_bk_tablosuna_baglanirken_hicbir_istek_yapilmaz(monkeypatch):
    import gspread

    class Tablo:
        title = "B&K Home Veri"

        def __getattr__(self, ad):
            raise AssertionError(f"tabloya dokunuldu: {ad}")

    class Istemci:
        def open_by_key(self, _):
            return Tablo()

    monkeypatch.setattr(gspread, "service_account_from_dict", lambda _: Istemci())
    with pytest.raises(RepoHatasi):
        SheetsRepo.baglan("{}", "x")


def test_ekran_ve_belgelerde_diger_isletmenin_adi_yok():
    desen = re.compile(r"B&(amp;)?K|BK Mobilya|QNBpay", re.IGNORECASE)
    dosyalar = [KOK / "app.py", KOK / "static" / "manifest.webmanifest"]
    for k in ("services", "views", "utils", "core"):
        dosyalar += (KOK / k).glob("*.py")
    assert [str(p) for p in dosyalar if p.name != "repo.py" and desen.search(p.read_text("utf-8"))] == []
