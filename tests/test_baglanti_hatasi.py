"""Tabloya bağlanamayınca ekranda gerçek sebep yazar (gerçek gspread hata türleriyle)."""
import gspread
import pytest
from google.auth.exceptions import RefreshError

from core.repo import SheetsRepo
from core.tani import baglanti_hatasi, servis_hesabi_adresi

ADRES = "robot@ornek.iam.gserviceaccount.com"


class Yanit:
    def __init__(self, kod, mesaj):
        self.status_code, self.text, self._m = kod, mesaj, mesaj

    def json(self):
        return {"error": {"code": self.status_code, "message": self._m, "status": "X"}}


def _baglan(monkeypatch, kod, mesaj):
    """Gerçek gspread istemcisi; yalnızca HTTP katmanı sahtedir."""
    def istek(self, *a, **k):
        raise gspread.exceptions.APIError(Yanit(kod, mesaj))

    monkeypatch.setattr(gspread.http_client.HTTPClient, "request", istek)
    monkeypatch.setattr(gspread, "service_account_from_dict",
                        lambda _: gspread.Client(auth=None, session=object()))
    with pytest.raises(Exception) as e:
        SheetsRepo.baglan("{}", "GIZLI-TABLO-KIMLIGI")
    return baglanti_hatasi(e.value, ADRES)


@pytest.mark.parametrize("kod, mesaj, beklenen", [
    (403, "Google Sheets API has not been used in project 123 before or it is disabled.",
     "Google Sheets API kapalı"),
    (403, "The caller does not have permission", ADRES),
    (404, "Requested entity was not found.", "spreadsheet_id yanlış"),
    (400, "This operation is not supported for this document", "Excel dosyası"),
    (429, "Quota exceeded", "kota"),
    (500, "Internal error GIZLI", "kod 500"),
])
def test_sebep_yazar_sir_yazmaz(monkeypatch, kod, mesaj, beklenen):
    m = _baglan(monkeypatch, kod, mesaj)
    assert beklenen in m
    assert "GIZLI" not in m


def test_anahtar_ve_secrets_hatalari():
    assert "anahtarı kabul etmedi" in baglanti_hatasi(RefreshError("invalid_grant"))
    assert "eksik satır" in baglanti_hatasi(KeyError("app"))
    assert "bozuk" in baglanti_hatasi(ValueError("Unable to load PEM file"))


def test_servis_hesabi_adresi():
    assert servis_hesabi_adresi({"gcp": {"service_account_json": f'{{"client_email": "{ADRES}"}}'}}) == ADRES
    assert servis_hesabi_adresi({}) == ""
