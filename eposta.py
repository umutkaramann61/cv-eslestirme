"""E-posta gönderimi (Brevo'nun ücretsiz paketi; günde 300 e-posta).

Render'ın ücretsiz paketi doğrudan e-posta (SMTP) göndermeye izin vermediği için Brevo'nun web (HTTPS) arayüzü kullanılır.
Ayarlar (Render → Environment):
  BREVO_API_KEY  Brevo → SMTP & API → API Keys bölümünden alınan anahtar
  MAIL_GONDEREN  Brevo'da doğrulanmış gönderen e-posta adresi
  MAIL_AD        Gönderen adı (isteğe bağlı)
Anahtar yoksa ve site kendi bilgisayarında çalışıyorsa DENEME modu: kod e-posta yerine ekranda gösterilir.
"""
import json
import os
import urllib.request

API = "https://api.brevo.com/v3/smtp/email"


def _ayar(ad):
    return os.environ.get(ad, "").strip()


def hazir():
    return bool(_ayar("BREVO_API_KEY") and _ayar("MAIL_GONDEREN"))


def deneme_modu():
    """E-posta ayarı yok ve site canlı sunucuda değil (yalnızca kendi bilgisayarında deneme)."""
    return not hazir() and not os.environ.get("RENDER") and os.environ.get("UYELIK_DENEME", "1") == "1"


def gonder(alici, konu, metin, html):
    veri = {"sender": {"email": _ayar("MAIL_GONDEREN"), "name": _ayar("MAIL_AD") or os.environ.get("SITE_ADI", "Kariyer Eşleştirme")},
            "to": [{"email": alici}], "subject": konu, "textContent": metin, "htmlContent": html}
    istek = urllib.request.Request(API, data=json.dumps(veri).encode("utf-8"), method="POST", headers={
        "api-key": _ayar("BREVO_API_KEY"), "content-type": "application/json", "accept": "application/json"})
    with urllib.request.urlopen(istek, timeout=15) as r:
        return 200 <= r.status < 300
