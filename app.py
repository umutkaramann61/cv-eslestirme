"""İş arayan – İşletme eşleştirme sitesi (Flask)."""
import base64
import binascii
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.request
from functools import wraps

from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

import benzer
import cv
import db
import instagram
import matcher
import secenekler as S
import uyelik

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
# Varsayılan istek sınırı küçük; dosya alan adreslerde kendi sınırı var (istek_siniri). Sınırı aşan istek,
# gövdesi okunmadan (Content-Length başlığına bakılarak) reddedilir.
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024
ISTEK_SINIRI = {"/cv-eslestir": 6, "/cv-guncelle": 8, "/hesabim/cv": 4}  # MB
KVKK_UYARI = "Devam etmek için aydınlatma metnini okuduğunuzu işaretleyin."
CV_MAX_BAYT = 5 * 1024 * 1024
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)

# Site başka bir sitenin içine (iframe) gömüldüğünde de çerezlerin çalışması için
if os.environ.get("RENDER") or os.environ.get("COOKIE_SECURE") == "1":
    app.config.update(SESSION_COOKIE_SAMESITE="None", SESSION_COOKIE_SECURE=True)

SITE_ADI = os.environ.get("SITE_ADI", "Kariyer Eşleştirme")
OKUL_ADI = os.environ.get("OKUL_ADI", "Üsküdar İnovasyon Kurs Merkezi")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
FRAME_ANCESTORS = os.environ.get("FRAME_ANCESTORS", "*")

db.init_db(seed_file=os.path.join(BASE_DIR, "ornek_ilanlar.json"))
db.init_uyelik()
db.init_kayitlar()
app.register_blueprint(uyelik.bp)
app.permanent_session_lifetime = 30 * 24 * 3600


def _favori_idleri():
    if not session.get("uid") or request.endpoint not in ("ilanlar", "index", "form_doldur", "cv_eslestir", "cv_guncelle"):
        return set()
    try:
        return db.favori_idleri(session["uid"])
    except Exception:
        return set()


@app.context_processor
def inject_globals():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return {"SITE_ADI": SITE_ADI, "OKUL_ADI": OKUL_ADI, "S": S,
            "csrf_token": session["csrf"], "is_admin": session.get("admin", False),
            "uye": uyelik.kullanici() if session.get("uid") else None, "yetkili": uyelik.yetkili, "uyelik_acik": uyelik.acik(),
            "favori_idleri": _favori_idleri(),
            "deneyim_etiketi": dict(S.DENEYIM_SECENEKLERI)}


@app.before_request
def instagram_kontrol():
    # Süresi geldiyse Instagram'daki yeni ilan gönderilerini arka planda çek
    if request.method == "GET" and not request.path.startswith(("/static", "/saglik")):
        try:
            instagram.arka_planda_kontrol()
        except Exception:
            pass


@app.before_request
def istek_siniri():
    g.kim = uyelik.kim() if (session.get("uid") or session.get("admin")) else "ziyaretçi"
    if request.endpoint in KAYIT_ADLARI:  # silinmeden önce neye dokunulduğunu yaz
        try:
            g.hedef = _kayit_hedefi()
        except Exception:
            g.hedef = ""
    if request.path in ISTEK_SINIRI:
        request.max_content_length = ISTEK_SINIRI[request.path] * 1024 * 1024
    # Tam yedek (CV'lerle) büyük olabilir: yalnız yöneticinin yedek yüklemesinde sınır yükseltilir
    elif request.path == "/yonetim/yedek-yukle" and session.get("admin"):
        request.max_content_length = 300 * 1024 * 1024


# Kişisel verilere erişen / bir şey değiştiren sayfalar: kim, ne zaman, neye baktı kaydedilir
KAYIT_ADLARI = {
    "admin": "Yönetim panelini açtı", "admin_basvurular": "Tüm başvuruları görüntüledi",
    "admin_kayitlar": "İşlem kayıtlarını görüntüledi", "yedek_indir": "Yedek indirdi", "yedek_yukle": "Yedek yükledi",
    "ilan_yeni": "İlan ekledi", "ilan_duzenle": "İlanı düzenledi", "ilan_durum": "İlan durumunu değiştirdi",
    "ilan_sil": "İlanı sildi", "kullanici_onay": "İşveren onay durumunu değiştirdi", "ilan_sahip": "İlanı işverene bağladı",
    "uye.cv_indir": "CV indirdi", "uye.ilan_basvurulari": "Başvuranları görüntüledi",
    "uye.basvuru_isaretle": "Başvuru durumunu değiştirdi", "uye.basvur": "İlana başvurdu",
    "uye.geri_al": "Başvurusunu geri aldı", "uye.hesap_sil": "Hesabını sildi", "uye.cv_yukle": "CV yükledi",
    "uye.ilan_yeni": "İlan verdi", "uye.ilan_duzenle": "İlanını düzenledi", "uye.ilan_kapat": "İlanını kapattı",
    "uye.bilgiler": "Hesap bilgilerini güncelledi", "uye.bildirim": "Yeni ilan bildirimini değiştirdi",
}
SADECE_POST = {"ilan_yeni", "ilan_duzenle", "uye.ilan_yeni", "uye.ilan_duzenle", "uye.bilgiler"}


def _kayit_hedefi():
    a = request.view_args or {}
    parca = []
    if a.get("job_id") or a.get("ilan_id"):
        j = db.get_job(a.get("job_id") or a.get("ilan_id"))
        parca.append(f"ilan #{j['id']} {j['baslik']} – {j['firma']}" if j else f"ilan #{a.get('job_id') or a.get('ilan_id')}")
    if a.get("kid"):
        k = db.kullanici_bul(kid=a["kid"])
        parca.append(f"üye #{a['kid']} {k['ad']} ({k['eposta']})" if k else f"üye #{a['kid']}")
    for alan in ("durum", "onay", "sahip_id"):
        if request.endpoint in ("ilan_durum", "kullanici_onay", "ilan_sahip", "uye.basvuru_isaretle") and request.form.get(alan):
            parca.append(f"{alan}={request.form[alan]}")
    if request.endpoint == "yedek_indir":
        parca.append("tam yedek (üyeler, CV'ler, başvurular)" if request.args.get("tam") else "yalnız ilanlar")
    if request.args.get("ilan"):
        parca.append(f"ilan #{request.args['ilan']}")
    return " · ".join(parca)


@app.after_request
def islem_kaydi(resp):
    ad = KAYIT_ADLARI.get(request.endpoint or "")
    if ad and resp.status_code < 400 and not (request.endpoint in SADECE_POST and request.method != "POST"):
        if not (request.endpoint == "admin" and request.method != "GET"):
            try:
                db.islem_kaydet(g.get("kim") or uyelik.kim(), ad, g.get("hedef") or _kayit_hedefi(), uyelik.istemci_ip())
            except Exception:
                app.logger.exception("işlem kaydı yazılamadı")
    return resp


@app.after_request
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = f"frame-ancestors {FRAME_ANCESTORS}"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return resp


def check_csrf():
    token = request.form.get("csrf", "")
    if not token or not hmac.compare_digest(token, session.get("csrf", "")):
        abort(400, "Oturum süresi doldu, sayfayı yenileyip tekrar deneyin.")


def eposta_ile_yonetim():
    """ADMIN_EPOSTA ayarlıysa yönetime yalnızca o e-postalardaki kişisel hesaplarla (e-posta koduyla) girilir;
    ortak şifre kapalıdır. Her yöneticinin işlemi kendi adıyla kaydedilir."""
    return bool(os.environ.get("ADMIN_EPOSTA", "").strip())


def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if eposta_ile_yonetim():
            u = uyelik.kullanici()
            if not (u and uyelik.yetkili(u)):
                session.pop("admin", None)
                return redirect(url_for("uye.giris", sonra=request.path))
            session["admin"] = True
        elif not session.get("admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper


IG_RE = re.compile(r"^(?:https?://)?(?:www\.)?instagram\.com/(?:[\w.]+/)?(p|reel|tv)/([\w-]+)", re.I)


def normalize_instagram(link):
    """Instagram gönderi linkini standart biçime çevirir; geçersizse None döner."""
    m = IG_RE.match((link or "").strip())
    if not m:
        return None
    return f"https://www.instagram.com/{m.group(1).lower()}/{m.group(2)}/"


def prepare_admin_form(form):
    """Yönetici formu: Instagram linkini düzelt, boş başvuru/iletişim alanlarını doldur."""
    f = form.copy()
    hatalar = []
    link = f.get("instagram", "").strip()
    if link:
        norm = normalize_instagram(link)
        if not norm:
            hatalar.append("Instagram linki bir gönderi linki olmalı (ör. https://www.instagram.com/p/ABC123/).")
            norm = link
        f["instagram"] = norm
        if not f.get("basvuru", "").strip():
            f["basvuru"] = norm
        if not f.get("iletisim", "").strip():
            f["iletisim"] = "Instagram gönderisi"
    return f, hatalar


def validate_job(form):
    hatalar = []
    for alan, ad in [("firma", "Firma adı"), ("iletisim", "İletişim bilgisi"), ("baslik", "İlan başlığı"),
                     ("il", "İl"), ("sektor", "Sektör"), ("basvuru", "Başvuru yolu")]:
        if not form.get(alan, "").strip():
            hatalar.append(f"{ad} zorunludur.")
    if form.get("il") and form.get("il") not in S.ILLER:
        hatalar.append("Geçerli bir il seçin.")
    return hatalar


# ---------------------------------------------------------------- uyanık tutma
@app.route("/saglik")
def saglik():
    """Sitenin çalıştığını gösterir. Veritabanına bilerek dokunmaz (Neon'un ücretsiz süresi harcanmasın)."""
    return Response("ok", mimetype="text/plain", headers={"Cache-Control": "no-store"})


def _uyanik_tut(adres):
    """Render ücretsiz planda 15 dk ziyaret gelmezse siteyi uyutur; 10 dakikada bir kendine istek atar."""
    while True:
        time.sleep(600)
        try:
            urllib.request.urlopen(adres + "/saglik", timeout=30).close()
        except Exception:
            pass


# RENDER_EXTERNAL_URL'yi Render kendisi tanımlar. Kapatmak için: UYANIK_TUT=0
if os.environ.get("RENDER_EXTERNAL_URL") and os.environ.get("UYANIK_TUT", "1") != "0":
    threading.Thread(target=_uyanik_tut, args=(os.environ["RENDER_EXTERNAL_URL"].rstrip("/"),), daemon=True).start()


# ---------------------------------------------------------------- herkese açık
@app.route("/kvkk")
def kvkk():
    e = os.environ.get
    return render_template("kvkk.html", kvkk_onayli=e("KVKK_ONAYLI") == "1", kvkk_sorumlu=e("KVKK_SORUMLU", ""),
                           kvkk_iletisim=e("KVKK_ILETISIM", ""), kvkk_hukuki=e("KVKK_HUKUKI_SEBEP", ""))


@app.route("/")
def index():
    jobs = db.list_jobs()
    return render_template("index.html", ilan_sayisi=len(jobs), son=jobs[:3])


@app.route("/ilanlar")
def ilanlar():
    il = request.args.get("il", "")
    jobs = db.list_jobs()
    if il:
        jobs = [j for j in jobs if j.get("il") == il]
    u = uyelik.kullanici() if session.get("uid") else None
    basvurulan = db.basvurulan_ilanlar(u["id"]) if u and u["tur"] == "isarayan" else set()
    return render_template("ilanlar.html", ilanlar=jobs, secili_il=il, basvurulan=basvurulan)


@app.route("/is-ara")
def is_ara():
    """Seçim sayfası: CV yükle / formu doldur."""
    return render_template("is_ara.html")


@app.route("/cv-yukle")
def cv_yukle():
    return render_template("cv_yukle.html")


@app.route("/form-doldur", methods=["GET", "POST"])
def form_doldur():
    if request.method == "GET":
        return render_template("form_doldur.html", form={})
    check_csrf()
    if request.form.get("duzelt"):  # sonuç sayfasındaki "Bilgilerimi değiştir": form dolu olarak geri gelir
        return render_template("form_doldur.html", form=request.form)
    seeker, hatalar = matcher.parse_seeker(request.form)
    if not request.form.get("kvkk"):
        hatalar.append(KVKK_UYARI)
    if hatalar:
        for h in hatalar:
            flash(h, "hata")
        return render_template("form_doldur.html", form=request.form)
    sonuclar = matcher.match(seeker, db.list_jobs())
    # Gizlilik: iş arayan bilgileri kaydedilmez, yalnızca bu istekte işlenir.
    sayac = {}
    for r in [x for x in sonuclar if x["skor"] < 100][:5]:
        for e in r["eksik"]:
            anah = e.split(" (")[0] if e.startswith("Deneyim") else e
            sayac[anah] = sayac.get(anah, 0) + 1
    eksik_ozet = sorted(sayac.items(), key=lambda x: -x[1])[:10]
    return render_template("sonuc.html", sonuclar=sonuclar, seeker=seeker, eksik_ozet=eksik_ozet, gonderilen=request.form)


@app.route("/cv-eslestir", methods=["POST"])
def cv_eslestir():
    check_csrf()
    if not request.form.get("kvkk"):
        flash(KVKK_UYARI, "hata")
        return redirect(url_for("cv_yukle"))
    f = request.files.get("cv_dosya")
    if not f or not f.filename:
        flash("Lütfen bir CV dosyası seçin.", "hata")
        return redirect(url_for("cv_yukle"))
    try:
        veri = f.read()
        if len(veri) > CV_MAX_BAYT:
            flash("Dosya çok büyük (en fazla 5 MB).", "hata")
            return redirect(url_for("cv_yukle"))
        metin = cv.metin_cikar(f.filename, veri)
    except ValueError as e:
        flash(str(e), "hata")
        return redirect(url_for("cv_yukle"))
    except Exception:
        flash("CV okunamadı. Dosya bozuk veya şifreli olabilir; formu doldurarak deneyin.", "hata")
        return redirect(url_for("cv_yukle"))
    metin = metin.strip()
    if len(metin) < 30:
        flash("CV'den yazı okunamadı (taranmış/resim PDF olabilir). Word dosyası yükleyin veya formu doldurun.", "hata")
        return redirect(url_for("cv_yukle"))
    if len(metin) > cv.MAX_KARAKTER:
        flash("CV çok uzun. Lütfen birkaç sayfalık bir CV yükleyin.", "hata")
        return redirect(url_for("cv_yukle"))
    bilgi = cv.bilgi_cikar(metin, request.form.get("cinsiyet", ""))
    il_filtre = request.form.get("il", "").strip()
    sonuclar = cv.eslestir(bilgi, db.list_jobs(), il_filtre=il_filtre)
    # Gizlilik: CV kaydedilmez, yalnızca bu istekte işlenir.
    return _cv_sonuc(bilgi, sonuclar, veri, f.filename, il_filtre)


def _cv_sonuc(bilgi, sonuclar, veri, dosya_adi, il_filtre, guncel=None, onceki=None, eklenen=0, guncel_mime=None):
    """CV sonuç sayfası. CV sunucuda saklanmaz; güncelleme için sayfadaki gizli alanda kullanıcıya geri gönderilir."""
    oneri_listesi, oneri_no = cv.oneriler(bilgi, sonuclar)
    return render_template(
        "sonuc.html", sonuclar=sonuclar, seeker=None, cv_bilgi=bilgi, il_filtre=il_filtre, dosya_adi=dosya_adi,
        oneriler=oneri_listesi, oneri_no=oneri_no, oneri_obj={k: oneri_listesi[n] for k, n in oneri_no.items()},
        tavsiyeler=cv.tavsiyeler(bilgi, sonuclar),
        cv_b64=base64.b64encode(veri).decode("ascii"), guncel=guncel, onceki=onceki or {}, eklenen=eklenen,
        guncel_mime=guncel_mime,
        onceki_json=json.dumps({str(r["ilan"]["id"]): r["skor"] for r in sonuclar}))


@app.route("/cv-guncelle", methods=["POST"])
def cv_guncelle():
    check_csrf()
    dosya_adi = request.form.get("dosya_adi", "cv.docx")[:120]
    il_filtre = request.form.get("il", "").strip()
    try:
        veri = base64.b64decode(request.form.get("cv_b64", ""), validate=True)
    except (ValueError, binascii.Error):
        veri = b""
    if not veri or len(veri) > CV_MAX_BAYT:
        flash("CV bilgisi bulunamadı, lütfen CV'nizi yeniden yükleyin.", "hata")
        return redirect(url_for("cv_yukle"))
    ekler = []
    for no in dict.fromkeys(request.form.getlist("ek")):  # aynı madde kartta ve kutuda işaretlenmiş olabilir
        metin = request.form.get(f"ek_metin_{no}", "").strip()[:200]
        tip = request.form.get(f"ek_tip_{no}", "")
        if not metin:
            if tip == "Deneyim":
                flash("İş deneyimi işaretlendi ama yazılmadı: tarihleriyle bir satır yazın "
                      "(ör. 03/2021 – 06/2023  Firma — görev).", "hata")
            continue
        on_ek = {"Askerlik": "Askerlik durumu: ", "Mezuniyet": "Mezuniyet: ", "Deneyim": "İş deneyimi: "}.get(tip, "")
        ekler.append(on_ek + metin if on_ek and not metin.startswith(on_ek) else metin)
    if not ekler:
        flash("CV'ye eklemek için en az bir maddeyi işaretleyin.", "hata")
    try:
        onceki = {int(k): v for k, v in json.loads(request.form.get("onceki", "{}")).items()}
    except (ValueError, AttributeError):
        onceki = {}
    try:
        mime = None
        if ekler:
            veri, metin, uzanti, mime = cv.guncelle(veri, dosya_adi, ekler)
            kok = re.sub(r"(_guncel)?\.(pdf|txt|docx)$", "", dosya_adi, flags=re.I)
            dosya_adi = kok + "_guncel" + uzanti
        else:
            metin = cv.metin_cikar(dosya_adi, veri)
    except Exception:
        flash("CV güncellenemedi. Lütfen Word (.docx) dosyası yükleyerek tekrar deneyin.", "hata")
        return redirect(url_for("cv_yukle"))
    bilgi = cv.bilgi_cikar(metin, request.form.get("cinsiyet", ""))
    sonuclar = cv.eslestir(bilgi, db.list_jobs(), il_filtre=il_filtre)
    return _cv_sonuc(bilgi, sonuclar, veri, dosya_adi, il_filtre,
                     guncel=base64.b64encode(veri).decode("ascii") if ekler else None, guncel_mime=mime,
                     onceki=onceki if ekler else None, eklenen=len(ekler))


@app.errorhandler(413)
def cok_buyuk(_e):
    if request.path == "/hesabim/cv":
        flash("CV en fazla 3 MB olabilir.", "hata")
        return redirect(url_for("uye.hesabim"))
    if request.path.startswith("/yonetim"):
        flash("Dosya çok büyük.", "hata")
        return redirect(url_for("admin") if session.get("admin") else url_for("index"))
    flash("Dosya çok büyük (en fazla 5 MB).", "hata")
    return redirect(url_for("cv_yukle"))


@app.route("/ilan-ver", methods=["GET", "POST"])
def ilan_ver():
    if request.method == "GET":
        return render_template("ilan_form.html", ilan={}, mod="isletme")
    check_csrf()
    if request.form.get("web_sitesi"):  # bot tuzağı (gizli alan)
        return render_template("tesekkur.html")
    hatalar = validate_job(request.form)
    if not request.form.get("kvkk"):
        hatalar.append(KVKK_UYARI)
    if hatalar:
        for h in hatalar:
            flash(h, "hata")
        return render_template("ilan_form.html", ilan=_form_as_job(request.form), mod="isletme")
    form = request.form.copy()
    form.pop("instagram", None)
    db.add_job(form, durum="bekliyor")
    return render_template("tesekkur.html")


def _form_as_job(form):
    """Hatalı gönderimde formu yeniden doldurmak için."""
    d = {k: form.get(k, "") for k in db.NAMES}
    for k in ("mezuniyet_alanlari", "uzmanliklar", "robot_markalari"):
        d[k] = form.getlist(k)
    d["surucu_belgesi"] = form.get("surucu_belgesi") in ("1", "on")
    d["askerlik_sarti"] = form.get("askerlik_sarti") in ("1", "on")
    try:
        d["min_deneyim"] = int(form.get("min_deneyim") or 0)
    except ValueError:
        d["min_deneyim"] = 0
    return d


# ---------------------------------------------------------------- yönetici
KILIT_DENEME, KILIT_SANIYE = 5, 15 * 60
_hatali_girisler = {}  # adres -> hatalı deneme zamanları (bellekte; site yeniden başlayınca sıfırlanır)


# IP değiştiren botlara karşı: tüm adreslerden toplam hatalı deneme sınırı
GENEL_DENEME, GENEL_SANIYE = 20, 60 * 60
_tum_hatalar = []


def _genel_kilit_kalan():
    simdi = time.time()
    _tum_hatalar[:] = [t for t in _tum_hatalar if simdi - t < GENEL_SANIYE]
    return int(_tum_hatalar[0] + GENEL_SANIYE - simdi) + 1 if len(_tum_hatalar) >= GENEL_DENEME else 0


def _istemci():
    # Render, Cloudflare arkasında çalışır: gerçek adresi bu başlık verir (ziyaretçi değiştiremez)
    return request.headers.get("CF-Connecting-IP") or request.remote_addr or "?"


def _kilit_kalan(adres):
    """Bu adres kilitliyse kalan saniye, değilse 0."""
    simdi = time.time()
    zamanlar = [z for z in _hatali_girisler.get(adres, []) if simdi - z < KILIT_SANIYE]
    if zamanlar:
        _hatali_girisler[adres] = zamanlar
    else:
        _hatali_girisler.pop(adres, None)
    return int(zamanlar[-1] + KILIT_SANIYE - simdi) + 1 if len(zamanlar) >= KILIT_DENEME else 0


@app.route("/yonetim/giris", methods=["GET", "POST"])
def admin_login():
    if eposta_ile_yonetim():  # kişisel hesapla giriş; ortak şifre kapalı
        return redirect(url_for("uye.giris", sonra=url_for("admin")))
    if not ADMIN_PASSWORD:
        return render_template("admin_login.html", kapali=True)
    if request.method == "POST":
        check_csrf()
        adres = _istemci()
        kalan = _kilit_kalan(adres) or _genel_kilit_kalan()
        if kalan:
            flash(f"Çok fazla hatalı deneme yapıldı. {kalan // 60 + 1} dakika sonra tekrar deneyin.", "hata")
            return render_template("admin_login.html", kapali=False), 429
        if hmac.compare_digest(request.form.get("sifre", "").encode(), ADMIN_PASSWORD.encode()):
            _hatali_girisler.pop(adres, None)
            session["admin"] = True
            uyelik.kaydet("Yönetime ortak şifreyle girdi")
            return redirect(url_for("admin"))
        if len(_hatali_girisler) > 5000:  # bellek şişmesin
            _hatali_girisler.clear()
        _hatali_girisler.setdefault(adres, []).append(time.time())
        _tum_hatalar.append(time.time())
        uyelik.kaydet("Hatalı yönetici şifresi", kisi="ziyaretçi")
        hak = KILIT_DENEME - len(_hatali_girisler[adres])
        flash(f"Şifre hatalı. {hak} deneme hakkınız kaldı." if hak > 0
              else "Çok fazla hatalı deneme yapıldı. 15 dakika sonra tekrar deneyin.", "hata")
    return render_template("admin_login.html", kapali=False)


@app.route("/yonetim/cikis", methods=["POST"])
def admin_logout():
    check_csrf()
    session.pop("admin", None)
    return redirect(url_for("index"))


@app.route("/yonetim")
@admin_required
def admin():
    jobs = db.list_jobs(only_published=False)
    sira = {"bekliyor": 0, "yayinda": 1, "pasif": 2}
    jobs.sort(key=lambda j: (sira.get(j["durum"], 3), -j["id"]))
    bekleyen = sum(1 for j in jobs if j["durum"] == "bekliyor")
    for j in jobs:
        j["kalan"] = db.kalan_gun(j)
    benzer.benzerleri_isaretle(jobs)
    isverenler = db.kullanicilar("isveren")
    return render_template("admin.html", sure=db.ILAN_SURE_GUN, ilanlar=jobs, bekleyen=bekleyen, ig=instagram.durum(),
                           isverenler=isverenler, aday_sayisi=len(db.kullanicilar("isarayan")),
                           sahipler={k["id"]: k for k in isverenler}, basvuru_sayisi=len(db.tum_basvurular()), doluluk=db.doluluk())


@app.route("/yonetim/basvurular")
@admin_required
def admin_basvurular():
    liste = db.tum_basvurular()
    ilan = request.args.get("ilan", "")
    if ilan.isdigit():
        liste = [b for b in liste if b["ilan_id"] == int(ilan)]
    gruplar = {}
    for b in liste:
        gruplar.setdefault(b["ilan_id"], {"baslik": b["baslik"], "firma": b["firma"], "il": b["il"],
                                          "ilan_durum": b["ilan_durum"], "liste": []})["liste"].append(b)
    return render_template("admin_basvurular.html", gruplar=gruplar, toplam=len(liste))


@app.route("/yonetim/kullanici/<int:kid>/onay", methods=["POST"])
@admin_required
def kullanici_onay(kid):
    check_csrf()
    onay = request.form.get("onay", "")
    if onay in ("onayli", "red", "bekliyor"):
        db.kullanici_onay(kid, onay)
        flash({"onayli": "İşveren hesabı onaylandı.", "red": "İşveren hesabı reddedildi."}.get(onay, "Güncellendi."), "basari")
    return redirect(url_for("admin") + "#isverenler")


@app.route("/yonetim/ilan/<int:job_id>/sahip", methods=["POST"])
@admin_required
def ilan_sahip(job_id):
    """Okulun eklediği ilanı üye işverene bağla: işveren bu ilanın başvurularını görür ve ilanı düzenleyebilir."""
    check_csrf()
    kid = request.form.get("sahip_id", "0")
    kid = int(kid) if kid.isdigit() else 0
    sahip = db.kullanici_bul(kid=kid) if kid else None
    if kid and not (sahip and sahip["tur"] == "isveren" and sahip["onay"] == "onayli"):
        abort(400)
    if db.get_job(job_id):
        db.ilan_sahibi_ata(job_id, kid)
        flash(f"İlan {sahip['firma']} hesabına bağlandı; başvuruları artık işveren de görüyor." if sahip
              else "İlanın işveren bağlantısı kaldırıldı.", "basari")
    return redirect(url_for("admin") + f"#ilan-{job_id}")


@app.route("/yonetim/instagram/cek", methods=["POST"])
@admin_required
def instagram_cek():
    check_csrf()
    n = instagram.cek(zorla=True)
    if n is None:
        flash("Instagram'dan çekilemedi: " + (instagram.durum()["son_hata"] or "bağlantı kurulamadı."), "hata")
    elif n == 0:
        flash("Instagram'da yeni ilan gönderisi yok.", "bilgi")
    else:
        flash(f"Instagram'dan {n} yeni ilan geldi. Kontrol edip onaylayın.", "basari")
    return redirect(url_for("admin"))


@app.route("/yonetim/ilan/yeni", methods=["GET", "POST"])
@admin_required
def ilan_yeni():
    if request.method == "POST":
        check_csrf()
        form, hatalar = prepare_admin_form(request.form)
        hatalar += validate_job(form)
        if hatalar:
            for h in hatalar:
                flash(h, "hata")
            return render_template("ilan_form.html", ilan=_form_as_job(form), mod="yeni")
        esler = benzer.benzer_bul(dict(form), db.list_jobs(only_published=False))
        yeni_id = db.add_job(form, durum=form.get("durum") or "yayinda")
        if (form.get("durum") or "yayinda") == "yayinda" and yeni_id:
            uyelik.yeni_ilan_bildir(yeni_id, request.url_root.rstrip("/"))
        flash("İlan eklendi ve yayına alındı.", "basari")
        if esler:
            flash("Dikkat: bu ilana çok benzeyen ilan zaten var: " + ", ".join(f"#{j['id']} {j['baslik']}" for j in esler[:3])
                  + ". Aynı ilansa birini silin.", "hata")
        return redirect(url_for("admin"))
    return render_template("ilan_form.html", ilan={}, mod="yeni")


@app.route("/yonetim/ilan/<int:job_id>", methods=["GET", "POST"])
@admin_required
def ilan_duzenle(job_id):
    ilan = db.get_job(job_id)
    if not ilan:
        abort(404)
    if request.method == "POST":
        check_csrf()
        form, hatalar = prepare_admin_form(request.form)
        hatalar += validate_job(form)
        if hatalar:
            for h in hatalar:
                flash(h, "hata")
            return render_template("ilan_form.html", ilan=_form_as_job(form) | {"id": job_id}, mod="duzenle")
        db.update_job(job_id, form)
        flash("İlan güncellendi.", "basari")
        return redirect(url_for("admin"))
    return render_template("ilan_form.html", ilan=ilan, mod="duzenle")


@app.route("/yonetim/ilan/<int:job_id>/durum", methods=["POST"])
@admin_required
def ilan_durum(job_id):
    check_csrf()
    durum = request.form.get("durum", "")
    db.set_status(job_id, durum)
    if durum == "yayinda":
        uyelik.yeni_ilan_bildir(job_id, request.url_root.rstrip("/"))
    flash({"yayinda": f"İlan yayında (son başvuru tarihi yoksa {db.ILAN_SURE_GUN} gün).", "pasif": "İlan yayından kaldırıldı."}.get(durum, "Güncellendi."), "basari")
    return redirect(url_for("admin"))


@app.route("/yonetim/ilan/<int:job_id>/sil", methods=["POST"])
@admin_required
def ilan_sil(job_id):
    check_csrf()
    db.delete_job(job_id)
    flash("İlan silindi.", "basari")
    return redirect(url_for("admin"))


@app.route("/yonetim/kayitlar")
@admin_required
def admin_kayitlar():
    kisi, ara = request.args.get("kim", ""), request.args.get("ara", "").strip()
    yoneticiler = [x.strip() for x in os.environ.get("ADMIN_EPOSTA", "").split(",") if x.strip()]
    return render_template("admin_kayitlar.html", kayitlar=db.islem_kayitlari(kisi, ara), kisiler=db.kayit_kisileri(),
                           kisi=kisi, ara=ara, yoneticiler=yoneticiler, eposta_modu=eposta_ile_yonetim())


@app.route("/yonetim/yedek")
@admin_required
def yedek_indir():
    if request.args.get("tam"):
        data = json.dumps(db.tam_yedek(), ensure_ascii=False)
        ad = f"tam_yedek_{time.strftime('%Y-%m-%d')}.json"
    else:
        data = json.dumps(db.export_jobs(), ensure_ascii=False, indent=2)
        ad = "ilanlar_yedek.json"
    return Response(data, mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename={ad}", "Cache-Control": "no-store"})


@app.route("/yonetim/yedek-yukle", methods=["POST"])
@admin_required
def yedek_yukle():
    check_csrf()
    f = request.files.get("yedek")
    try:
        items = json.loads(f.read().decode("utf-8"))
        if isinstance(items, dict) and items.get("surum") == 2:
            i, k, b = db.tam_yedek_yukle(items)
            flash(f"Tam yedek yüklendi: {i} ilan, {k} üye, {b} başvuru eklendi.", "basari")
            return redirect(url_for("admin"))
        assert isinstance(items, list)
        n = 0
        for it in items:
            if it.get("baslik") and it.get("firma"):
                db.add_job(it)
                n += 1
        flash(f"{n} ilan içe aktarıldı.", "basari")
    except Exception:
        flash("Yedek dosyası okunamadı.", "hata")
    return redirect(url_for("admin"))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"\n  Site açıldı:  http://127.0.0.1:{port}\n  Yönetim:      http://127.0.0.1:{port}/yonetim\n")
    app.run(host="127.0.0.1", port=port, debug=False)
