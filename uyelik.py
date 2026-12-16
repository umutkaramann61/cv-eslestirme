"""Üyelik: e-posta koduyla giriş, iş arayan / işveren hesapları, başvurular.

Giriş şifresizdir: e-postaya 6 haneli kod gider (10 dakika geçerli, en fazla 5 deneme).
Kod sunucuda saklanmaz; oturum çerezinde yalnızca gizli anahtarla imzalanmış özeti durur.
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from functools import wraps
from urllib.parse import quote

from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template,
                   request, session, url_for)

import cv
import db
import eposta

bp = Blueprint("uye", __name__)

TURLER = {"isarayan": "İş arayan", "isveren": "İşveren"}
KOD_SURE = 10 * 60
KOD_DENEME = 5
EPOSTA_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[a-z]{2,}$", re.I)
TELEFON_RE = re.compile(r"^(?:\+?90|0)?5\d{9}$")
CV_SAKLA_MAX = 3 * 1024 * 1024

import threading

_gonderimler = {}   # adres/eposta -> gönderim zamanları (bellekte, kötüye kullanıma karşı)
_denemeler = {}     # eposta -> hatalı kod sayısı


def _istemci():
    return request.headers.get("CF-Connecting-IP") or request.remote_addr or "?"


def _sinir(anahtar, adet, saniye):
    """Son `saniye` içinde `adet` kez yapıldıysa True (yapılamaz)."""
    simdi = time.time()
    z = [t for t in _gonderimler.get(anahtar, []) if simdi - t < saniye]
    if len(_gonderimler) > 5000:
        _gonderimler.clear()
    if len(z) >= adet:
        _gonderimler[anahtar] = z
        return True
    _gonderimler[anahtar] = z + [simdi]
    return False


def _ozet(eposta_adr, kod):
    return hmac.new(current_app.secret_key.encode(), f"{eposta_adr}|{kod}".encode(), hashlib.sha256).hexdigest()


def yetkili(u):
    """Render'daki ADMIN_EPOSTA ayarında yazan e-postalar: yönetim paneli + iş arayan/işveren arasında geçiş."""
    liste = {x.strip().lower() for x in os.environ.get("ADMIN_EPOSTA", "").split(",") if x.strip()}
    return bool(u and u["eposta"].lower() in liste)


def istemci_ip():
    return request.headers.get("CF-Connecting-IP") or request.remote_addr or "?"


def kim():
    """İşlemi yapan: üye e-postası (rolüyle) ya da şifreyle giren yönetici."""
    u = kullanici()
    if u:
        return f"{u['eposta']} ({'yönetici' if yetkili(u) else 'işveren' if u['tur'] == 'isveren' else 'iş arayan'})"
    return "yönetici (ortak şifre)" if session.get("admin") else "ziyaretçi"


def kaydet(islem, hedef="", kisi=None):
    try:
        db.islem_kaydet(kisi or kim(), islem, hedef, istemci_ip())
    except Exception:
        current_app.logger.exception("işlem kaydı yazılamadı")


def _oturum_ac(u):
    session["uid"] = u["id"]
    session.permanent = True
    if yetkili(u):
        session["admin"] = True
    kaydet("Giriş yaptı")


def kullanici():
    kid = session.get("uid")
    return db.kullanici_bul(kid=kid) if kid else None


def giris_gerekli(tur=None):
    def dekorator(f):
        @wraps(f)
        def sar(*a, **k):
            u = kullanici()
            if not u:
                session.pop("uid", None)
                flash("Devam etmek için giriş yapın.", "bilgi")
                return redirect(url_for("uye.giris", tur=tur or "", sonra=request.full_path))
            if tur and u["tur"] != tur and yetkili(u):  # yönetici: istenen bölüme kendiliğinden geçer
                db.kullanici_tur(u["id"], tur)
                u = kullanici()
            if tur and u["tur"] != tur:
                flash(f"Bu sayfa {TURLER[tur].lower()} hesapları içindir.", "hata")
                return redirect(url_for("uye.hesabim"))
            return f(u, *a, **k)
        return sar
    return dekorator


def _check_csrf():
    t = request.form.get("csrf", "")
    if not t or not hmac.compare_digest(t, session.get("csrf", "")):
        abort(400, "Oturum süresi doldu, sayfayı yenileyip tekrar deneyin.")


def _guvenli_sonra(adres):
    return adres if adres and adres.startswith("/") and not adres.startswith("//") else ""


def _bildir(alici, konu, satirlar, baglanti):
    """Bilgilendirme e-postası (arka planda; gönderilemezse sessizce geçilir)."""
    if not eposta.hazir() or not alici:
        return
    metin = "\n".join(satirlar) + f"\n\n{baglanti}\n\nBu e-posta {os.environ.get('SITE_ADI', 'Kariyer Eşleştirme')} sitesinden otomatik gönderildi."
    html = "".join(f"<p>{s}</p>" for s in satirlar) + f"<p><a href='{baglanti}'>Siteye git</a></p>"

    def gonder():
        try:
            eposta.gonder(alici, konu, metin, html)
        except Exception:
            pass
    threading.Thread(target=gonder, daemon=True).start()


BILDIRIM_ESIGI = 70        # CV'ye uygunluk puanı en az bu kadarsa yeni ilan bildirimi gider
BILDIRIM_GUNLUK_SINIR = 150  # Brevo ücretsiz planı günde 300 e-posta; giriş kodlarına pay bırakılır


def yeni_ilan_bildir(ilan_id, kok_adres):
    """İlan yayına girince, bildirimi açık iş arayanlardan CV'si bu ilana uyanlara e-posta gönderir (arka planda)."""
    def calis():
        try:
            import cv
            ilan = db.get_job(ilan_id)
            if not ilan or ilan["durum"] != "yayinda":
                return
            for k in db.bildirim_isteyenler():
                if db.bugun_bildirim_sayisi() >= BILDIRIM_GUNLUK_SINIR:
                    return
                try:
                    metin = cv.metin_cikar(k["cv_adi"] or "cv.txt", base64.b64decode(k["cv_veri"]))
                    sonuc = cv.puanla(cv.bilgi_cikar(metin, ""), ilan)
                except Exception:
                    continue
                if sonuc["skor"] < BILDIRIM_ESIGI or not sonuc["uygun"] or not db.bildirim_kaydet(ilan_id, k["id"], sonuc["skor"]):
                    continue
                yer = ilan["il"] + (f" / {ilan['ilce']}" if ilan.get("ilce") else "")
                _bildir(k["eposta"], f"Sana uygun yeni ilan: {ilan['baslik']}",
                        [f"Merhaba {k['ad'].split(' ')[0]},",
                         f"CV'ne uygun yeni bir ilan yayınlandı: \"{ilan['baslik']}\" – {ilan['firma']} ({yer}).",
                         f"CV'ne göre uygunluk puanın: {sonuc['skor']}/100.",
                         "Bu e-postaları istemiyorsan sitedeki \"Hesabım\" sayfasından kapatabilirsin."],
                        f"{kok_adres}/ilanlar#ilan-{ilan_id}")
        except Exception:
            pass
    threading.Thread(target=calis, daemon=True).start()


def acik():
    return eposta.hazir() or eposta.deneme_modu()


# ---------------------------------------------------------------- giriş
@bp.route("/giris", methods=["GET", "POST"])
def giris():
    tur = request.values.get("tur", "")
    sonra = _guvenli_sonra(request.values.get("sonra", ""))
    if session.get("uid") and kullanici():
        return redirect(sonra or url_for("uye.hesabim"))
    if not acik():
        return render_template("uye_giris.html", kapali=True, tur=tur, sonra=sonra)
    if request.method == "POST":
        _check_csrf()
        adr = request.form.get("eposta", "").strip().lower()
        if not EPOSTA_RE.match(adr):
            flash("Geçerli bir e-posta adresi yazın.", "hata")
            return render_template("uye_giris.html", tur=tur, sonra=sonra, eposta=adr)
        onceki = session.get("kod")
        if onceki and onceki.get("eposta") == adr and time.time() < onceki["son"] - KOD_SURE + 60:
            return redirect(url_for("uye.kod"))  # düğmeye iki kez basıldı: kod zaten gönderildi
        if _sinir("e:" + adr, 1, 60) or _sinir("a:" + _istemci(), 40, 3600):
            if onceki and onceki.get("eposta") == adr and time.time() < onceki["son"]:
                flash("Kod az önce gönderildi; e-postana gelen kodu yaz.", "bilgi")
                return redirect(url_for("uye.kod"))
            flash("Az önce kod gönderildi. Lütfen biraz bekleyip tekrar deneyin.", "hata")
            return render_template("uye_giris.html", tur=tur, sonra=sonra, eposta=adr)
        kod = f"{secrets.randbelow(10**6):06d}"
        session["kod"] = {"eposta": adr, "ozet": _ozet(adr, kod), "son": time.time() + KOD_SURE, "tur": tur, "sonra": sonra}
        _denemeler.pop(adr, None)
        if eposta.hazir():
            try:
                eposta.gonder(adr, f"Giriş kodun: {kod}",
                              f"Giriş kodun: {kod}\n\nKod 10 dakika geçerlidir. Bu isteği sen yapmadıysan bu e-postayı yok say.",
                              f"<p>Giriş kodun:</p><p style='font-size:28px;font-weight:bold;letter-spacing:4px'>{kod}</p>"
                              "<p>Kod 10 dakika geçerlidir. Bu isteği sen yapmadıysan bu e-postayı yok say.</p>")
            except Exception:
                session.pop("kod", None)
                flash("E-posta gönderilemedi. Lütfen biraz sonra tekrar deneyin.", "hata")
                return render_template("uye_giris.html", tur=tur, sonra=sonra, eposta=adr)
        else:
            flash(f"DENEME MODU (e-posta ayarı yok): giriş kodun {kod}", "bilgi")
        return redirect(url_for("uye.kod"))
    return render_template("uye_giris.html", tur=tur, sonra=sonra)


@bp.route("/giris/kod", methods=["GET", "POST"])
def kod():
    k = session.get("kod")
    if not k or time.time() > k["son"]:
        session.pop("kod", None)
        flash("Kodun süresi doldu. Yeniden kod iste.", "hata")
        return redirect(url_for("uye.giris"))
    if request.method == "POST":
        _check_csrf()
        girilen = re.sub(r"\D", "", request.form.get("kod", ""))
        if _denemeler.get(k["eposta"], 0) >= KOD_DENEME:
            session.pop("kod", None)
            flash("Çok fazla hatalı deneme. Yeniden kod iste.", "hata")
            return redirect(url_for("uye.giris"))
        if not hmac.compare_digest(_ozet(k["eposta"], girilen), k["ozet"]):
            _denemeler[k["eposta"]] = _denemeler.get(k["eposta"], 0) + 1
            kaydet("Hatalı giriş kodu", kisi=k["eposta"])
            flash(f"Kod hatalı. {KOD_DENEME - _denemeler[k['eposta']]} deneme hakkın kaldı.", "hata")
            return render_template("uye_kod.html", eposta=k["eposta"])
        session.pop("kod", None)
        _denemeler.pop(k["eposta"], None)
        u = db.kullanici_bul(eposta=k["eposta"])
        if u:
            _oturum_ac(u)
            return redirect(k.get("sonra") or url_for("uye.hesabim"))
        session["yeni"] = {"eposta": k["eposta"], "tur": k.get("tur", ""), "sonra": k.get("sonra", ""), "son": time.time() + 3600}
        return redirect(url_for("uye.kayit"))
    return render_template("uye_kod.html", eposta=k["eposta"])


@bp.route("/kayit", methods=["GET", "POST"])
def kayit():
    y = session.get("yeni")
    if not y or time.time() > y["son"]:
        session.pop("yeni", None)
        return redirect(url_for("uye.giris"))
    form = request.form if request.method == "POST" else {"tur": y.get("tur", "")}
    if request.method == "POST":
        _check_csrf()
        tur = form.get("tur", "")
        ad, tel, firma = form.get("ad", "").strip()[:80], form.get("telefon", "").strip()[:20], form.get("firma", "").strip()[:120]
        hatalar = []
        if tur not in TURLER:
            hatalar.append("Hesap türünü seçin: iş arayan mı, işveren mi?")
        if len(ad) < 3:
            hatalar.append("Adını ve soyadını yaz.")
        if not TELEFON_RE.match(re.sub(r"[\s()-]", "", tel)):
            hatalar.append("Telefon numaranı 05xx xxx xx xx biçiminde yaz.")
        if tur == "isveren" and len(firma) < 2:
            hatalar.append("Firma adını yaz.")
        if not form.get("kvkk"):
            hatalar.append("Devam etmek için aydınlatma metnini okuduğunuzu işaretleyin.")
        if not hatalar:
            if db.kullanici_bul(eposta=y["eposta"]):
                hatalar.append("Bu e-posta ile zaten bir hesap var. Giriş yapın.")
            else:
                u = db.kullanici_ekle(y["eposta"], tur, ad, tel, firma if tur == "isveren" else "")
                session.pop("yeni", None)
                _oturum_ac(u)
                if yetkili(u):
                    db.kullanici_tur(u["id"], tur)
                    flash("Hesabın oluşturuldu. Yönetici olarak tüm bölümlere girebilirsin.", "basari")
                elif tur == "isveren":
                    flash("Hesabın oluşturuldu. Site yönetimi hesabını onaylayınca ilan verebilir ve başvuruları görebilirsin.", "basari")
                else:
                    flash("Hesabın oluşturuldu. CV'ni yükle; ilanlara tek tıkla başvurabilirsin.", "basari")
                return redirect(y.get("sonra") or url_for("uye.hesabim"))
        for h in hatalar:
            flash(h, "hata")
    return render_template("uye_kayit.html", eposta=y["eposta"], form=form)


@bp.route("/cikis", methods=["POST"])
def cikis():
    _check_csrf()
    session.pop("uid", None)
    session.pop("admin", None)
    return redirect(url_for("index"))


# ---------------------------------------------------------------- hesabım
@bp.route("/hesabim")
@giris_gerekli()
def hesabim(u):
    if yetkili(u):
        session["admin"] = True
    if u["tur"] == "isveren":
        return render_template("hesap_isveren.html", u=u, ilanlar=db.sahip_ilanlari(u["id"]))
    return render_template("hesap_aday.html", u=u, basvurular=db.basvurularim(u["id"]), favoriler=db.favorilerim(u["id"]))


@bp.route("/favori/<int:ilan_id>", methods=["POST"])
def favori(ilan_id):
    _check_csrf()
    u = kullanici()
    geri = request.form.get("sonra", "")
    geri = geri if geri.startswith("/") and not geri.startswith("//") else url_for("ilanlar") + f"#ilan-{ilan_id}"
    if not u:
        return redirect(url_for("uye.giris", tur="isarayan", sonra=geri))
    if u["tur"] != "isarayan" or not db.get_job(ilan_id):
        abort(404)
    eklendi = db.favori_degistir(u["id"], ilan_id)
    if request.headers.get("X-Requested-With") == "fetch":
        return {"favori": eklendi}
    flash("İlan kaydedildi. \"Hesabım\" sayfasında görebilirsin." if eklendi else "İlan kaydettiklerinden çıkarıldı.", "basari")
    return redirect(geri)


@bp.route("/hesabim/bildirim", methods=["POST"])
@giris_gerekli("isarayan")
def bildirim(u):
    _check_csrf()
    acik_mi = request.form.get("bildirim") == "1"
    db.bildirim_ayarla(u["id"], acik_mi)
    flash("Sana uygun yeni ilan çıkınca e-posta gelecek." if acik_mi else "Yeni ilan e-postaları kapatıldı.", "basari")
    return redirect(url_for("uye.hesabim"))


@bp.route("/hesabim/tur", methods=["POST"])
@giris_gerekli()
def tur_degistir(u):
    _check_csrf()
    tur = request.form.get("tur", "")
    if yetkili(u) and tur in TURLER:
        db.kullanici_tur(u["id"], tur)
        flash(f"{TURLER[tur]} görünümüne geçtin.", "basari")
    return redirect(url_for("uye.hesabim"))


@bp.route("/hesabim/bilgiler", methods=["POST"])
@giris_gerekli()
def bilgiler(u):
    _check_csrf()
    ad, tel, firma = request.form.get("ad", "").strip()[:80], request.form.get("telefon", "").strip()[:20], request.form.get("firma", "").strip()[:120]
    if len(ad) < 3 or not TELEFON_RE.match(re.sub(r"[\s()-]", "", tel)) or (u["tur"] == "isveren" and len(firma) < 2):
        flash("Ad, telefon (05xx xxx xx xx) ve firma adı doğru yazılmalı.", "hata")
    else:
        db.kullanici_guncelle(u["id"], ad, tel, firma if u["tur"] == "isveren" else None)
        flash("Bilgilerin kaydedildi.", "basari")
    return redirect(url_for("uye.hesabim"))


@bp.route("/hesabim/sil", methods=["POST"])
@giris_gerekli()
def hesap_sil(u):
    _check_csrf()
    db.kullanici_sil(u["id"])
    session.pop("uid", None)
    flash("Hesabın ve bilgilerin silindi.", "basari")
    return redirect(url_for("index"))


@bp.route("/hesabim/cv", methods=["POST"])
@giris_gerekli("isarayan")
def cv_yukle(u):
    _check_csrf()
    if request.form.get("sil"):
        db.cv_kaydet(u["id"], "", "")
        flash("CV'n silindi.", "basari")
        return redirect(url_for("uye.hesabim"))
    f = request.files.get("cv_dosya")
    if not f or not f.filename:
        flash("Bir CV dosyası seçin.", "hata")
        return redirect(url_for("uye.hesabim"))
    veri = f.read()
    ad = re.sub(r"[^\w.\- ]", "_", f.filename)[-80:]
    if len(veri) > CV_SAKLA_MAX:
        flash("CV en fazla 3 MB olabilir.", "hata")
        return redirect(url_for("uye.hesabim"))
    try:
        metin = cv.metin_cikar(ad, veri)
    except ValueError as e:
        flash(str(e), "hata")
        return redirect(url_for("uye.hesabim"))
    except Exception:
        flash("CV okunamadı. Dosya bozuk veya şifreli olabilir.", "hata")
        return redirect(url_for("uye.hesabim"))
    if len(metin.strip()) < 30:
        flash("CV'den yazı okunamadı (fotoğraf/taranmış olabilir). Word ya da yazı içeren PDF yükleyin.", "hata")
        return redirect(url_for("uye.hesabim"))
    db.cv_kaydet(u["id"], ad, base64.b64encode(veri).decode("ascii"))
    flash("CV'n kaydedildi. Başvurduğun işverenler bu CV'yi görür.", "basari")
    return redirect(request.form.get("sonra") if _guvenli_sonra(request.form.get("sonra")) else url_for("uye.hesabim"))


@bp.route("/cv/<int:kid>")
def cv_indir(kid):
    """CV'yi yalnızca sahibi, başvurduğu ilanın işvereni ve yönetici indirebilir."""
    u = kullanici()
    izin = session.get("admin") or (u and (u["id"] == kid or (u["tur"] == "isveren" and u["onay"] == "onayli"
                                                                and db.isveren_gorebilir_mi(u["id"], kid))))
    if not izin:
        kaydet("CV'ye izinsiz erişim denemesi", f"üye #{kid}")
        abort(403)
    c = db.cv_getir(kid)
    if not c or not c["cv_veri"]:
        abort(404)
    ad = c["cv_adi"] or "cv"
    tur = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}.get(
        ad.rsplit(".", 1)[-1].lower(), "text/plain; charset=utf-8")
    return Response(base64.b64decode(c["cv_veri"]), mimetype=tur, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(ad)}", "Cache-Control": "private, no-store"})


# ---------------------------------------------------------------- başvuru (iş arayan)
@bp.route("/basvur/<int:ilan_id>", methods=["POST"])
@giris_gerekli("isarayan")
def basvur(u, ilan_id):
    _check_csrf()
    ilan = db.get_job(ilan_id)
    if not ilan or ilan["durum"] != "yayinda":
        flash("Bu ilana siteden başvurulamıyor.", "hata")
        return redirect(url_for("ilanlar"))
    if not u["cv_var"]:
        flash("Başvurmadan önce CV'ni yükle.", "hata")
        return redirect(url_for("uye.hesabim", basvur=ilan_id))
    if db.basvur(ilan_id, u["id"]):
        if ilan.get("sahip_id"):
            flash(f"\"{ilan['baslik']}\" ilanına başvurdun. İşveren CV'ni ve telefonunu görecek.", "basari")
        else:
            flash(f"\"{ilan['baslik']}\" ilanına başvurdun. Bu işveren henüz siteye üye değil; ilandaki iletişim bilgisiyle de başvurmanı öneririz.", "basari")
        sahip = db.kullanici_bul(kid=ilan["sahip_id"])
        if sahip:
            _bildir(sahip["eposta"], f"Yeni başvuru: {ilan['baslik']}",
                    [f"Merhaba {sahip['ad']},", f"\"{ilan['baslik']}\" ilanınıza {u['ad']} başvurdu.",
                     "Adayın telefonunu, e-postasını ve CV'sini sitedeki hesabınızdan görebilirsiniz."],
                    url_for("uye.ilan_basvurulari", ilan_id=ilan_id, _external=True))
    else:
        flash("Bu ilana zaten başvurmuşsun.", "bilgi")
    return redirect(url_for("uye.hesabim"))


@bp.route("/basvuru/<int:ilan_id>/geri-al", methods=["POST"])
@giris_gerekli("isarayan")
def geri_al(u, ilan_id):
    _check_csrf()
    db.basvuru_geri_al(ilan_id, u["id"])
    flash("Başvurun geri alındı.", "basari")
    return redirect(url_for("uye.hesabim"))


# ---------------------------------------------------------------- işveren
def _isveren_onayli(u):
    if u["onay"] != "onayli":
        flash("Hesabın site yönetiminin onayını bekliyor.", "hata")
        return False
    return True


@bp.route("/hesabim/ilan/yeni", methods=["GET", "POST"])
@giris_gerekli("isveren")
def ilan_yeni(u):
    from app import _form_as_job, validate_job
    if not _isveren_onayli(u):
        return redirect(url_for("uye.hesabim"))
    if not u["firma"]:
        flash("Önce aşağıdaki \"Hesap bilgilerim\" bölümünden firma adını yaz.", "hata")
        return redirect(url_for("uye.hesabim"))
    if request.method == "POST":
        _check_csrf()
        form = request.form.copy()
        form.pop("instagram", None)
        form["firma"] = u["firma"]
        form["iletisim"] = f"{u['ad']} – {u['telefon']} / {u['eposta']}"
        form["basvuru"] = "Site üzerinden başvuru"
        hatalar = validate_job(form)
        if hatalar:
            for h in hatalar:
                flash(h, "hata")
            return render_template("ilan_form.html", ilan=_form_as_job(form), mod="uye")
        db.add_job(form, durum="bekliyor", sahip_id=u["id"])
        flash("İlanın alındı. Site yönetimi kontrol edince yayına girecek.", "basari")
        return redirect(url_for("uye.hesabim"))
    return render_template("ilan_form.html", ilan={"firma": u["firma"]}, mod="uye")


@bp.route("/hesabim/ilan/<int:ilan_id>/duzenle", methods=["GET", "POST"])
@giris_gerekli("isveren")
def ilan_duzenle(u, ilan_id):
    """İşveren kendi ilanını düzenler; değişiklik site yönetiminin onayından sonra yayına girer."""
    from app import _form_as_job, validate_job
    if not _isveren_onayli(u):
        return redirect(url_for("uye.hesabim"))
    ilan = _kendi_ilani(u, ilan_id)
    if request.method == "POST":
        _check_csrf()
        form = request.form.copy()
        form.pop("instagram", None)
        form["firma"], form["iletisim"], form["basvuru"] = ilan["firma"], ilan["iletisim"], ilan["basvuru"]
        form["durum"] = "bekliyor"
        hatalar = validate_job(form)
        if hatalar:
            for h in hatalar:
                flash(h, "hata")
            return render_template("ilan_form.html", ilan=_form_as_job(form) | {"id": ilan_id}, mod="uye")
        db.update_job(ilan_id, form)
        flash("İlanın güncellendi. Site yönetimi kontrol edince yeniden yayına girecek; başvurular korunur.", "basari")
        return redirect(url_for("uye.hesabim"))
    return render_template("ilan_form.html", ilan=ilan, mod="uye")


def _kendi_ilani(u, ilan_id):
    ilan = db.get_job(ilan_id)
    if not ilan or ilan.get("sahip_id") != u["id"]:
        abort(404)
    return ilan


@bp.route("/hesabim/ilan/<int:ilan_id>")
@giris_gerekli("isveren")
def ilan_basvurulari(u, ilan_id):
    if not _isveren_onayli(u):
        return redirect(url_for("uye.hesabim"))
    ilan = _kendi_ilani(u, ilan_id)
    liste = db.ilan_basvurulari(ilan_id)
    for b in liste:  # CV'ye göre uygunluk puanı (yol gösterici)
        b["skor"] = None
        c = db.cv_getir(b["kid"])
        if c and c["cv_veri"]:
            try:
                bilgi = cv.bilgi_cikar(cv.metin_cikar(c["cv_adi"], base64.b64decode(c["cv_veri"])))
                b["skor"] = cv.puanla(bilgi, ilan)["skor"]
            except Exception:
                pass
    return render_template("hesap_basvurular.html", u=u, ilan=ilan, basvurular=liste)


@bp.route("/hesabim/ilan/<int:ilan_id>/basvuru/<int:kid>", methods=["POST"])
@giris_gerekli("isveren")
def basvuru_isaretle(u, ilan_id, kid):
    _check_csrf()
    _kendi_ilani(u, ilan_id)
    durum = request.form.get("durum", "")
    if durum in ("yeni", "inceleniyor", "gorusme", "olumsuz"):
        db.basvuru_durum(ilan_id, kid, durum)
        aday, ilan = db.kullanici_bul(kid=kid), db.get_job(ilan_id)
        mesaj = {"gorusme": "seni görüşmeye çağırmak istiyor. İşveren telefonla ya da e-postayla seninle iletişime geçecek.",
                 "olumsuz": "başvurunu bu sefer olumsuz değerlendirdi. Diğer ilanlara başvurmaya devam et!",
                 "inceleniyor": "başvurunu incelemeye aldı."}.get(durum)
        if aday and mesaj:
            _bildir(aday["eposta"], f"Başvurun güncellendi: {ilan['baslik']}",
                    [f"Merhaba {aday['ad']},", f"{ilan['firma']}, \"{ilan['baslik']}\" ilanına yaptığın {mesaj}"],
                    url_for("uye.hesabim", _external=True))
    return redirect(url_for("uye.ilan_basvurulari", ilan_id=ilan_id))


@bp.route("/hesabim/ilan/<int:ilan_id>/kapat", methods=["POST"])
@giris_gerekli("isveren")
def ilan_kapat(u, ilan_id):
    _check_csrf()
    _kendi_ilani(u, ilan_id)
    db.set_status(ilan_id, "pasif")
    flash("İlan yayından kaldırıldı.", "basari")
    return redirect(url_for("uye.hesabim"))
