"""Secrets tanılama (kurulum sorunlarını bulmak için).

Giriş ekranında adresin sonuna `?tani=1` eklenince gösterilir.
GÜVENLİK: Hiçbir sır değeri (şifre, anahtar, client_id, e-posta, tablo kimliği)
ekrana yazılmaz; yalnızca var/yok, biçim doğru/yanlış bilgisi ve
sır olmayan redirect_uri adresi gösterilir.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

AUTH_ANAHTARLARI = ("redirect_uri", "cookie_secret", "client_id", "client_secret",
                    "server_metadata_url")
GOOGLE_METADATA = "https://accounts.google.com/.well-known/openid-configuration"
KIVRIK = "“”‘’"


def _satir_bilgisi(hata: Exception) -> str:
    """TOML hata mesajından YALNIZCA satır/sütun bilgisini çıkarır (değer sızdırmaz)."""
    m = re.search(r"line (\d+)(?:,? column (\d+))?", str(hata))
    if not m:
        return ""
    return f" (satır {m.group(1)}" + (f", sütun {m.group(2)})" if m.group(2) else ")")


def _temiz_mi(deger: Any) -> tuple[bool, str]:
    s = deger if isinstance(deger, str) else str(deger)
    if s != s.strip():
        return False, "başında/sonunda boşluk var"
    if "\n" in s:
        return False, "değer ikiye bölünmüş (içinde satır sonu var)"
    if any(k in s for k in KIVRIK):
        return False, "kıvrık tırnak var"
    if not s:
        return False, "boş"
    return True, ""


def secrets_tanisi(secrets_getir: Callable[[], Any]) -> list[tuple[str, bool, str]]:
    """[(kontrol adı, başarılı mı, açıklama)] döner. Sır değeri döndürmez."""
    sonuc: list[tuple[str, bool, str]] = []
    try:
        s = secrets_getir()
        bolumler = {k: s[k] for k in s.keys()}
    except Exception as e:  # TOML biçim hatası vb.
        sonuc.append(("Secrets metni okunabiliyor", False,
                      "Biçim hatası" + _satir_bilgisi(e)
                      + ". Tırnakları (düz \" ve ''' olmalı) ve köşeli parantezli başlıkları kontrol edin."))
        return sonuc
    sonuc.append(("Secrets metni okunabiliyor", True, ""))

    for bolum in ("app", "auth", "gcp"):
        var = bolum in bolumler and hasattr(bolumler[bolum], "keys")
        sonuc.append((f"[{bolum}] bölümü var", var,
                      "" if var else f"[{bolum}] başlığı bulunamadı veya yanlış yazılmış"))

    auth = bolumler.get("auth")
    if auth is not None and hasattr(auth, "keys"):
        for k in AUTH_ANAHTARLARI:
            if k not in auth:
                sonuc.append((f"auth → {k}", False, "satır yok"))
                continue
            ok, neden = _temiz_mi(auth[k])
            if ok and k == "client_id" and not str(auth[k]).endswith(".apps.googleusercontent.com"):
                ok, neden = False, "'.apps.googleusercontent.com' ile bitmiyor"
            if ok and k == "client_secret" and not str(auth[k]).startswith("GOCSPX-"):
                ok, neden = False, "'GOCSPX-' ile başlamıyor (yine de doğru olabilir)"
            if ok and k == "cookie_secret" and len(str(auth[k])) < 16:
                ok, neden = False, "çok kısa"
            if ok and k == "server_metadata_url" and str(auth[k]) != GOOGLE_METADATA:
                ok, neden = False, "Google adresiyle birebir aynı değil"
            if k == "redirect_uri" and ok:
                uri = str(auth[k])
                if not uri.endswith("/oauth2callback"):
                    ok, neden = False, f"'/oauth2callback' ile bitmeli. Şu an: {uri}"
                else:
                    neden = f"Değer: {uri} — Google Cloud'daki adresle birebir aynı olmalı"
            sonuc.append((f"auth → {k}", ok, neden))
        fazla = [k for k in auth.keys() if k not in AUTH_ANAHTARLARI]
        if fazla:
            sonuc.append(("auth → fazladan satır", False,
                          f"{len(fazla)} beklenmeyen anahtar var; yazım hatası olabilir"))

    app = bolumler.get("app")
    if app is not None and hasattr(app, "keys"):
        sid = app.get("spreadsheet_id") if hasattr(app, "get") else None
        ok, neden = _temiz_mi(sid) if sid is not None else (False, "satır yok")
        sonuc.append(("app → spreadsheet_id", ok, neden))
        ep = app.get("allowed_emails") if hasattr(app, "get") else None
        ep_ok = isinstance(ep, (list, tuple)) and len(ep) > 0 and all("@" in str(e) for e in ep)
        sonuc.append(("app → allowed_emails", ep_ok,
                      f"{len(ep)} e-posta" if ep_ok else "liste değil, boş ya da geçersiz e-posta var"))

    gcp = bolumler.get("gcp")
    if gcp is not None and hasattr(gcp, "keys"):
        metin = gcp.get("service_account_json") if hasattr(gcp, "get") else None
        if metin is None:
            sonuc.append(("gcp → service_account_json", False, "satır yok"))
        else:
            try:
                bilgi = json.loads(str(metin))
                eksik = [k for k in ("client_email", "private_key", "token_uri") if k not in bilgi]
                sonuc.append(("gcp → service_account_json", not eksik,
                              "" if not eksik else f"JSON'da eksik alan: {', '.join(eksik)}"))
            except json.JSONDecodeError as e:
                sonuc.append(("gcp → service_account_json", False,
                              f"JSON okunamadı (satır {e.lineno}); dosyanın tamamı yapıştırılmamış olabilir"))
    return sonuc


def baglanti_hatasi(hata: BaseException, servis_hesabi: str = "") -> str:
    """Tabloya bağlanma hatasını Türkçe sebep + çözüme çevirir.

    Google'ın ham mesajı ve sır değerleri gösterilmez. Servis hesabı adresi sır değildir
    (kurulum ekranında da yazar); hangi adresle paylaşılacağı görülsün diye yazılır."""
    zincir: list[BaseException] = []
    h: BaseException | None = hata
    while h is not None and h not in zincir:
        zincir.append(h)
        h = h.__cause__ or h.__context__
    turler = {type(x).__name__ for x in zincir}
    metin = " ".join(str(x) for x in zincir).lower()
    kod = next((k for x in zincir
                if isinstance(k := getattr(getattr(x, "response", None), "status_code", None), int)),
               None)
    adres = f" ({servis_hesabi})" if servis_hesabi else ""

    if "has not been used in project" in metin or "it is disabled" in metin:
        api = "Google Drive API" if "drive" in metin else "Google Sheets API"
        return (f"{api} kapalı. Google Cloud'da servis hesabının bulunduğu projede "
                f"etkinleştirin, birkaç dakika bekleyip sayfayı yenileyin.{adres}")
    if "not supported for this document" in metin:
        return ("Tablo bir Excel dosyası (.xlsx). Google Sheets'te yeni boş bir tablo açıp "
                "secrets'taki spreadsheet_id'yi onunla değiştirin.")
    if "RefreshError" in turler:
        return ("Google anahtarı kabul etmedi: servis hesabı ya da anahtarı silinmiş olabilir. "
                f"Yeni JSON anahtarı oluşturup secrets'ı yenileyin.{adres}")
    if kod == 404:
        return ("Tablo bulunamadı: secrets'taki spreadsheet_id yanlış. Tablonun adresinde "
                "/d/ ile /edit arasındaki kısım olmalı.")
    if kod == 403 or "PermissionError" in turler:
        return ("Tabloyu açma izni yok. Tabloyu Google Sheets'te şu adresle Düzenleyen olarak "
                f"paylaşın: {servis_hesabi or 'servis hesabı adresi'}. Zaten paylaşılmışsa "
                "secrets'taki spreadsheet_id başka bir tabloya ait olabilir.")
    if kod == 429:
        return "Google Sheets kota sınırına ulaşıldı. Bir dakika sonra sayfayı yenileyin."
    if "KeyError" in turler:
        return "Secrets'ta eksik satır var. Kurulum ekranının ürettiği metnin tamamını yapıştırın."
    if "pem" in metin or "MalformedError" in turler:
        return "Servis hesabı JSON'u bozuk yapıştırılmış. Dosyanın tamamını yeniden yapıştırın."
    return f"Beklenmeyen hata: {type(hata).__name__}" + (f" (kod {kod})" if kod else "")


def servis_hesabi_adresi(secrets: Any) -> str:
    """Secrets'taki servis hesabının adresi; okunamazsa boş."""
    try:
        return str(json.loads(str(secrets["gcp"]["service_account_json"])).get("client_email", ""))
    except Exception:
        return ""
