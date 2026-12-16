"""CV yükleyerek eşleştirme: CV metninden anahtar kelimelerle bilgi çıkarır ve ilanları puanlar.

Puan (100 üzerinden):
  Uzmanlık alanları ........ 45  (ilanın aradığı alanlar CV'de geçiyor mu; robot markası dahil)
  Beceriler ................ 15  (ilan metnindeki beceriler — pnömatik, Profinet, kumpas… — CV'de var mı;
                                 ilanda tanınan beceri yoksa ortak teknik terimlere bakılır)
  Deneyim süresi ........... 10  (CV'deki iş tarihleri / "X yıl deneyim" ifadesi)
  Mezuniyet alanı .......... 15
  Şartlar .................. 10  (sürücü belgesi, askerlik)
  İl ....................... 5
"""
import io
import re
from datetime import date

import anahtar
import mezuniyet as mez
import secenekler as S

MAX_KARAKTER = 30000


# ---------------------------------------------------------------- metin çıkarma
def metin_cikar(dosya_adi, veri):
    ad = (dosya_adi or "").lower()
    if ad.endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((s.extract_text() or "") for s in PdfReader(io.BytesIO(veri)).pages)
    if ad.endswith(".docx"):
        import docx
        d = docx.Document(io.BytesIO(veri))
        parcalar = [p.text for p in d.paragraphs]
        for tablo in d.tables:
            for satir in tablo.rows:
                for h in satir.cells:  # hücre içindeki satırları ayrı tut (tek başına "B" gibi satırlar için)
                    parcalar.extend(p.text for p in h.paragraphs)
        # Resim ve simgelerin açıklamaları (Word simgelerinde ör. "Car with solid fill")
        for etiket in d.element.body.iter():
            if str(etiket.tag).endswith("}docPr"):
                aciklama = " ".join(x for x in (etiket.get("descr"), etiket.get("title"), etiket.get("name")) if x)
                if aciklama:
                    parcalar.append(f"[görsel: {aciklama}]")
        return "\n".join(parcalar)
    if ad.endswith(".txt"):
        for kod in ("utf-8", "cp1254", "latin-1"):
            try:
                return veri.decode(kod)
            except UnicodeDecodeError:
                continue
    raise ValueError(dosya_turu_hatasi(ad))


def dosya_turu_hatasi(ad):
    """Desteklenmeyen dosya için anlaşılır açıklama."""
    uz = ad.rsplit(".", 1)[-1].lower() if "." in ad else ""
    if uz == "doc":
        return "Eski Word dosyası (.doc) okunamıyor. Word'de açıp \"Farklı Kaydet → Word Belgesi (.docx)\" seçin ve onu yükleyin."
    if uz in ("jpg", "jpeg", "png", "heic", "webp", "gif", "bmp"):
        return "Fotoğraf veya resim dosyasındaki yazı okunamıyor. CV'nin PDF ya da Word (.docx) halini yükleyin ya da formu doldurun."
    if uz in ("odt", "rtf", "pages"):
        return f".{uz} dosyası okunamıyor. Dosyayı PDF ya da Word (.docx) olarak kaydedip yükleyin."
    if uz in ("zip", "rar", "7z"):
        return "Sıkıştırılmış dosya (.zip/.rar) yüklenemez. İçindeki CV'yi (PDF veya .docx) yükleyin."
    return "Bu dosya türü desteklenmiyor. Lütfen PDF, Word (.docx) veya .txt yükleyin."


# ---------------------------------------------------------------- CV'den bilgi
EGITIM_KELIMELERI = ("lise", "üniversite", "fakülte", "okul", "eğitim", "myo", "meslek yüksek", "önlisans", "lisans", "mezun",
                     "mtal", "mühendisliğ", "university", "bachelor", "high school")
# Bir tarih aralığının hemen altında not ortalaması varsa o satır eğitimdir ("Mekatronik Müh. 2022-2026" / "GANO: 3.01")
NOT_ORTALAMASI = re.compile(r"(?<![a-zçğıöşü])(gano|agno|gpa|not ortalaması|diploma notu)(?![a-zçğıöşü])")
AYLAR = {a: n for n, adlar in enumerate(("oca jan", "şub sub feb", "mar", "nis apr", "may", "haz jun", "tem jul", "ağu agu aug",
                                         "eyl sep", "eki oct", "kas nov", "ara dec"), 1) for a in adlar.split()}
_AY_ADI = r"(?:ocak|oca|şubat|şub|subat|mart|mar|nisan|nis|mayıs|mayis|may|haziran|haz|temmuz|tem|ağustos|ağu|agustos|eylül|eylul|eyl|ekim|eki|kasım|kasim|kas|aralık|aralik|ara|jan(?:uary)?|feb(?:ruary)?|march|apr(?:il)?|june?|july?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_TARIH = r"(?:(?:(?:\d{1,2}\s*[./\s]\s*)?(%s)\.?,?\s*[-/]?\s*|(?:\d{1,2}\s*[./-]\s*)?(\d{1,2})\s*[./-]\s*)?((?:19|20)\d{2})(?!\d)(?:\s*yılı)?)" % _AY_ADI
_DEVAM = r"(halen|hâlen|hâlâ|hala|devam|günümüz|bugün|present|current|şu ?an|şimdi)"
ARALIK = re.compile(r"(?<![\d./])" + _TARIH + r"\s*(?:[-–—−→]|ile\s|(?:işten\s+)?(?:çıkış|bitiş|ayrılış)(?:\s+tarihi)?\s*[:\-–]?)\s*(?:"
                    + _TARIH + "|" + _DEVAM + ")")
SURE = re.compile(r"(?<!\d)(\d{1,3})\s*(iş\s*)?(gün|hafta|ay|yıl)(?:ü|lük|lık)?(?![a-zçğıöşü])")
# Bölüm başlıkları (kısa, rakamsız satırlar). Yalnızca iş/staj bölümündeki tarihler deneyim sayılır.
EGITIM_BASLIK = re.compile(r"^\W*(eğitim|öğrenim|education|okul|akademik)")
IS_BASLIK = re.compile(r"deneyim|tecrübe|kariyer|iş geçmiş|çalışma|çalıştığ|staj|experience|iş hayat|^\W*ek bilgi")
DIGER_BASLIK = re.compile(r"sertifika|kurs|seminer|proje|gönüllü|dil|yabancı|yetenek|beceri|yetkinlik|referans|hobi|ilgi alan|"
                          r"kişisel|iletişim|hakkımda|ödül|başarı|etkinlik|kulüp|topluluk|bilgisayar|özet|profil|skills|"
                          r"language|certific|volunteer|reference|ehliyet|askerlik|aktivite")
EGITIM_EK = ("programı", "bölümü", "yüksekokul", "akademi", "kolej", "college", "school", "yüksek lisans", "doktora", "master")
IS_KELIMESI = re.compile(r"staj|çalış|a\.ş|ltd|şti|san\.|tic\.|firma|şirket|görev|pozisyon|teknisyen|operatör|sorumlu|uzman|"
                         r"asistan|eleman|işçi|usta|intern|engineer|technician|mühendis(?!liğ)|fabrika|holding")


def _tarih_ay(ad, sayi, yil):
    """Ay sırası (yıl*12+ay) ve ayın belli olup olmadığı. Yalnız yıl yazılmışsa yılın ortası sayılır."""
    ay = AYLAR.get(ad[:3]) if ad else int(sayi) if sayi else None
    belli = bool(ay and 1 <= ay <= 12)
    return int(yil) * 12 + (ay if belli else 7), belli


def _sure_ay(m):
    n, birim = int(m.group(1)), m.group(3)
    if birim == "yıl":
        return n * 12
    if birim == "hafta":
        return max(1, round(n / 4.3))
    if birim == "gün":
        return max(1, round(n / (22 if m.group(2) else 30)))
    return n


def _duzelt(metin):
    """Farklı tarih yazımlarını tek biçime getir: "2024/07" → "07/2024", "Haziran-Ağustos 2024" → "haziran 2024 - ağustos 2024"."""
    metin = re.sub(r"(?<![\d./])((?:19|20)\d{2})[./-](0?[1-9]|1[0-2])(?![\d./])", r"\2/\1", metin)
    return re.sub(r"(?<![a-zçğıöşü])(" + _AY_ADI + r")\.?\s*[-–—]\s*(" + _AY_ADI + r")\.?,?\s+((?:19|20)\d{2})(?!\d)",
                  r"\1 \3 - \2 \3", metin)


def _deneyim_ay(cv_kucuk):
    """Toplam iş deneyimi (ay): her iş/staj kendi giriş–çıkış tarihi arasında sayılır; bugüne kadar saymak için
    CV'de açıkça "halen / devam" yazmalıdır. Okul, sertifika, proje, gönüllülük gibi bölümlerdeki tarihler sayılmaz;
    çakışan işler bir kez sayılır."""
    bugun = date.today().year * 12 + date.today().month
    satirlar, bolum, bolumler = _duzelt(cv_kucuk).splitlines(), "", []
    for satir in satirlar:
        if satir.strip() and len(satir.split()) <= 5 and not re.search(r"\d", satir):
            # İngilizce büyük harfli başlıklar Türkçe küçültmede "EDUCATION" → "educatıon" olur: ikisine de bak
            satir = satir + " " + satir.replace("ı", "i")
            if EGITIM_BASLIK.search(satir):
                bolum = "egitim"
            elif re.search(r"gönüllü|volunteer|sosyal sorumluluk", satir):
                bolum = "diger"
            elif IS_BASLIK.search(satir):
                bolum = "is"
            elif DIGER_BASLIK.search(satir):
                bolum = "diger"
        bolumler.append(bolum)
    is_bolumu_var = "is" in bolumler
    metin, aylar, bulunan = "\n".join(satirlar), set(), set()

    def egitim_satiri(satir):
        return any(k in satir for k in EGITIM_KELIMELERI + EGITIM_EK) and not IS_KELIMESI.search(satir)

    def sayilmaz(n, son):
        satir = " ".join(satirlar[n:son + 1])
        if re.match(r"\W*(iş |staj )?deneyim", satir):
            return False
        if bolumler[n] in ("egitim", "diger") or (is_bolumu_var and bolumler[n] != "is"):
            return True
        if egitim_satiri(satir) or NOT_ORTALAMASI.search(" ".join(satirlar[son + 1:son + 3])):
            return True
        if IS_KELIMESI.search(satir):
            return False
        # Satırda tarihten başka bir şey yoksa yakınındaki satır neyse odur (önce üstteki, sonra alttaki)
        kalan = ARALIK.sub("", satir).strip(" ()|,.:;•-–")
        if len(kalan) < 4:
            for k in (n - 1, son + 1):
                if 0 <= k < len(satirlar) and satirlar[k].strip():
                    if IS_KELIMESI.search(satirlar[k]):
                        return False
                    if egitim_satiri(satirlar[k]):
                        return True
        return False

    for m in ARALIK.finditer(metin):
        n, son = metin.count("\n", 0, m.start()), metin.count("\n", 0, m.end())
        bulunan.update(range(n, son + 1))
        if sayilmaz(n, son):
            continue
        ba, bs, by, sa, ss, sy, _devam = m.groups()
        bas, bas_belli = _tarih_ay(ba, bs, by)
        bit, bit_belli = _tarih_ay(sa, ss, sy) if sy else (bugun, True)
        if bas_belli and bit_belli:
            bit += 1  # son ay da çalışılmış sayılır
        elif (sure := SURE.search(" ".join(satirlar[n:son + 1]))):
            bit = bas + _sure_ay(sure)
        elif by == sy:
            bit = bas + (6 if not bas_belli else 1)  # "2020 – 2020": süre bilinmiyor
        if 0 < bit - bas <= 12 * 45:
            aylar.update(range(bas, min(bit, bugun + 1)))
    for n, satir in enumerate(satirlar):  # "2020 – 2 ay", "2024 Yaz Stajı (40 iş günü)"
        yil, sure = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)", satir), SURE.search(satir)
        if yil and sure and n not in bulunan and not sayilmaz(n, n):
            bas = int(yil.group(1)) * 12 + 6
            aylar.update(range(bas, min(bas + _sure_ay(sure), bugun + 1)))
    if aylar:
        return len(aylar)
    acik = re.search(r"(\d{1,2})\s*(?:\+\s*)?(yıl|sene|ay)(?:lık|lik)?\s*(?:iş\s*)?(?:deneyim|tecrübe)", cv_kucuk)
    return int(acik.group(1)) * (1 if acik.group(2) == "ay" else 12) if acik else 0


def _askerlik(m):
    if re.search(r"askerlik[^\n]{0,40}(yapıldı|yapıldi|tamamland|terhis)", m) or "terhis" in m:
        return "Yapıldı"
    if re.search(r"askerlik[^\n]{0,40}muaf", m) or "muaf" in m:
        return "Muaf"
    if re.search(r"askerlik[^\n]{0,40}(tecil|erteleme)", m):
        return "Tecilli"
    return ""


def _cinsiyet(m, secilen):
    """Kullanıcının seçimi; seçmediyse CV'de açıkça yazıyorsa ("Cinsiyet: Kadın"). İsimden tahmin edilmez."""
    if secilen in ("Kadın", "Erkek"):
        return secilen
    s = re.search(r"cinsiyet\w*\s*[:\-–]?\s*(kadın|erkek|bayan|bay)(?![a-zçğıöşü])", m)
    return {"kadın": "Kadın", "bayan": "Kadın", "erkek": "Erkek", "bay": "Erkek"}[s.group(1)] if s else ""


def bilgi_cikar(cv_metni, cinsiyet=""):
    m = anahtar.kucuk(cv_metni)
    il, ilce = anahtar.il_ilce_bul(m)
    alanlar, markalar = anahtar.uzmanlik_bul(m)
    beceriler = anahtar.beceri_bul(m)
    mezuniyet = mez.bul(cv_metni)  # her düzeyden (lise, önlisans, lisans) en fazla bir bölüm
    ay = _deneyim_ay(m)
    return {
        "metin": m, "il": il, "ilce": ilce, "uzmanliklar": alanlar, "robot_markalari": markalar, "beceriler": beceriler,
        "mezuniyetler": list(mezuniyet.values()), "mezuniyet": mezuniyet, "cinsiyet": _cinsiyet(m, cinsiyet), "surucu_belgesi": anahtar.ehliyet_var(m), "ehliyet_sinifi": anahtar.ehliyet_bul(m) or "", "askerlik": _askerlik(m),
        "deneyim_ay": ay, "deneyim_metni": _yil_metni(ay) if ay else "",
    }


def _yil_metni(ay):
    if ay < 12:
        return f"{ay} ay"
    y, a = divmod(ay, 12)
    return f"{y} yıl" + (f" {a} ay" if a else "")


# ---------------------------------------------------------------- ortak teknik terimler
def _terim_puani(job, cv_kucuk):
    """İlan ve CV'de ortak teknik terimler. Dönüş: (0–15 puan, ortak terimler)."""
    ilan = anahtar.teknik_terimler(anahtar.kucuk(" ".join([job.get("baslik", ""), job.get("ilan_detayi", "")])))
    if not ilan:
        return 7.5, []  # ilanda teknik terim yok: ne tam puan ne sıfır
    ortak = [k for k in ilan if anahtar.kelime_var(cv_kucuk, k)]
    return 15 * min(1.0, len(ortak) / min(3, len(ilan))), ortak


def ilan_becerileri(job):
    """İlan başlığı ve metninde geçen beceriler (uzmanlık alanlarından ayrı)."""
    return anahtar.beceri_bul(anahtar.kucuk(" ".join([job.get("baslik", ""), job.get("ilan_detayi", "")])))


# ---------------------------------------------------------------- puanlama
def puanla(bilgi, job):
    eslesen, eksik = [], []
    cv_alan = set(bilgi["uzmanliklar"])

    istenen = anahtar.ilan_uzmanliklari(job)
    if istenen:
        p = 0.0
        for alan in istenen:
            if alan in cv_alan:
                if alan == "Robot Programlama" and job.get("robot_markalari"):
                    ortak = set(job["robot_markalari"]) & set(bilgi["robot_markalari"])
                    if ortak:
                        p += 1
                        eslesen.append(f"{alan} ({', '.join(sorted(ortak))})")
                    else:
                        p += 0.5
                        eslesen.append(alan)
                        for mk in job["robot_markalari"]:
                            eksik.append((f"Robot markası: {mk}", "m:" + mk))
                else:
                    p += 1
                    eslesen.append(alan)
            else:
                eksik.append((alan, "u:" + alan))
        uzmanlik = 45 * p / len(istenen)
    else:
        # İlanda uzmanlık belli değil: ilan metniyle CV'nin ortak teknik terimlerine göre (en fazla 45)
        uzmanlik = 3 * _terim_puani(job, bilgi["metin"])[0]

    isteneb = ilan_becerileri(job)
    if isteneb:
        var = [b for b in isteneb if b in bilgi["beceriler"]]
        kelime = 15 * len(var) / len(isteneb)
        eslesen += var
        eksik += [(b, "b:" + b) for b in isteneb if b not in var]
    else:
        kelime, ortak = _terim_puani(job, bilgi["metin"])
        if ortak:
            eslesen.append("Ortak teknik terimler: " + ", ".join(ortak[:5]))

    min_yil = int(job.get("min_deneyim") or 0)
    if min_yil <= 0:
        sure = 10
    else:
        oran = min(1.0, bilgi["deneyim_ay"] / (min_yil * 12))
        sure = 10 * oran
        metin = bilgi["deneyim_metni"] or "bulunamadı"
        if oran >= 1:
            eslesen.append(f"Deneyim: {metin} (istenen {min_yil} yıl)")
        else:
            eksik.append((f"Deneyim: {metin} (istenen {min_yil} yıl)", "deneyim"))

    istenen_mez = job.get("mezuniyet_alanlari") or []
    if not istenen_mez:
        mezuniyet = 15
    elif set(istenen_mez) & set(bilgi["mezuniyetler"]):
        mezuniyet = 15
        eslesen.append("Mezuniyet alanı uygun")
    else:
        mezuniyet = 0
        # Bölümlerden biri yeterli: tek madde. CV'de o düzeyden mezuniyet varsa ikincisi önerilmez.
        eklenebilir = [x for x in istenen_mez if mez.secenek_duzeyi(x) not in bilgi["mezuniyet"]]
        eksik.append(("Mezuniyet: " + " / ".join(istenen_mez) + (" (biri)" if len(istenen_mez) > 1 else ""),
                      "mez" if eklenebilir else None))

    sartlar, karsilanan = 0, 0
    if job.get("surucu_belgesi"):
        sartlar += 1
        if bilgi["surucu_belgesi"]:
            karsilanan += 1
            eslesen.append("Sürücü belgesi")
        else:
            eksik.append(("Sürücü belgesi isteniyor (CV'de bulunamadı)", "ehliyet"))
    if job.get("askerlik_sarti") and bilgi["cinsiyet"] != "Kadın":
        sartlar += 1
        if bilgi["askerlik"] in S.ASKERLIK_UYGUN:
            karsilanan += 1
            eslesen.append(f"Askerlik: {bilgi['askerlik']}")
        else:
            eksik.append(("Askerlik yapılmış/muaf olmalı (CV'de bulunamadı)" if not bilgi["askerlik"]
                          else f"Askerlik yapılmış/muaf olmalı (CV'de: {bilgi['askerlik']})", "askerlik"))
    belge = 10 * karsilanan / sartlar if sartlar else 10

    if not job.get("il") or not bilgi["il"]:
        il = 2.5
    elif job["il"] == bilgi["il"]:
        il = 5
    else:
        il = 0

    toplam = int(round(uzmanlik + kelime + sure + mezuniyet + belge + il))
    duzey = mez.yetmeyen_duzey(job, bilgi["mezuniyet"])
    if duzey:
        toplam = min(toplam, mez.DUZEY_TAVANI)
        eksik.insert(0, (f"Eğitim düzeyi: en az {mez.DUZEY_ADI[duzey]} isteniyor", None))
    eksik_k = [e if isinstance(e, tuple) else (e, None) for e in eksik]
    # Uygun: eğitim düzeyi yetiyor, puanı yeterli ve en az bir uzmanlık/beceri ortak
    # (CV'de hiç uzmanlık bulunamadıysa ortaklık aranmaz).
    ortak_var = bool(cv_alan & set(istenen) or set(bilgi["beceriler"]) & set(isteneb)
                     or (not istenen and not isteneb))
    skor = max(0, min(100, toplam))
    dokum = [("Uzmanlık", uzmanlik, 45), ("Beceriler", kelime, 15), ("Deneyim", sure, 10),
             ("Mezuniyet", mezuniyet, 15), ("Şartlar", belge, 10), ("Konum", il, 5)]
    return {"ilan": job, "skor": skor, "eslesen": eslesen, "dokum": [(a, int(round(p)), m) for a, p, m in dokum],
            "tavan": bool(duzey),
            "uygun": not duzey and skor >= S.UYGUNLUK_SINIRI and (ortak_var or not cv_alan),
            "eksik": [e[0] for e in eksik_k], "eksik_k": eksik_k}


def eslestir(bilgi, jobs, il_filtre=""):
    sonuc = [puanla(bilgi, j) for j in jobs if not (il_filtre and j.get("il") and j["il"] != il_filtre)]
    sonuc.sort(key=lambda r: r["skor"], reverse=True)
    return sonuc


# ---------------------------------------------------------------- CV'yi güçlendirme önerileri
DENEYIM_ORNEK = "ör. 03/2021 – 06/2023  Örnek Fabrika — Bakım teknisyeni"


def _oneri_bilgisi(anah):
    """Eksik anahtarı -> (tür, başlık, CV'ye eklenecek önerilen metin, seçenekler, yer tutucu)."""
    tur, _, deger = anah.partition(":")
    if tur == "u":
        return "Uzmanlık", deger, anahtar.UZMANLIK_IFADE.get(deger, deger), None, ""
    if tur == "m":
        return "Robot markası", f"{deger} robot deneyimi", f"Robot programlama: {deger}", None, ""
    if tur == "b":
        return "Beceri", deger, deger, None, ""
    if anah == "ehliyet":
        return "Belge", "Sürücü belgesi", "Sürücü belgesi: B sınıfı", None, ""
    if anah == "askerlik":
        return "Askerlik", "Askerlik durumu", "Yapıldı", S.ASKERLIK_DURUMLARI, ""
    if anah == "deneyim":
        return "Deneyim", "İş deneyimi (tarihleriyle)", "", None, DENEYIM_ORNEK
    return "Diğer", anah, anah, None, ""


def oneriler(bilgi, sonuclar):
    """İlanların 'Eksik' listelerindeki HER madde + CV'lerde genelde bulunan bilgiler (askerlik, ehliyet).
    Dönüş: (öneri listesi, anahtar -> öneri no)."""
    toplanan, mez_sayi = {}, {}
    for r in sonuclar:
        for _metin, anah in r.get("eksik_k", []):
            if not anah:
                continue
            if anah == "mez":  # seçenekler: istenen ve CV'de o düzeyden mezuniyeti olmayan bölümler
                for x in r["ilan"].get("mezuniyet_alanlari") or []:
                    if mez.secenek_duzeyi(x) not in bilgi["mezuniyet"]:
                        mez_sayi[x] = mez_sayi.get(x, 0) + 1
            o = toplanan.setdefault(anah, {"anahtar": anah, "ilanlar": [], "genel": False})
            if r["ilan"]["baslik"] not in o["ilanlar"]:
                o["ilanlar"].append(r["ilan"]["baslik"])
    # Hiçbir ilan istemese de CV'de olması beklenen bilgiler
    if not bilgi["askerlik"] and bilgi["cinsiyet"] != "Kadın":
        toplanan.setdefault("askerlik", {"anahtar": "askerlik", "ilanlar": [], "genel": True})
    if not bilgi["surucu_belgesi"]:
        toplanan.setdefault("ehliyet", {"anahtar": "ehliyet", "ilanlar": [], "genel": True})
    # Önce genel bilgiler (askerlik, ehliyet…), sonra en çok ilanda istenenler
    liste = sorted(toplanan.values(), key=lambda o: (bool(o["ilanlar"]), -len(o["ilanlar"]), o["anahtar"]))
    for i, o in enumerate(liste):
        o["no"] = i
        if o["anahtar"] == "mez":
            secenek = sorted(mez_sayi, key=lambda x: -mez_sayi[x])
            o.update(tip="Mezuniyet", baslik="Mezuniyet alanı", ifade="", secenekler=secenek,
                     yer_tutucu="— Mezun olduğun bölümü seç —")
        else:
            o["tip"], o["baslik"], o["ifade"], o["secenekler"], o["yer_tutucu"] = _oneri_bilgisi(o["anahtar"])
        if not o["ilanlar"]:
            o["genel"] = True
    return liste, {o["anahtar"]: o["no"] for o in liste}


def tavsiyeler(bilgi, sonuclar, en_cok=5):
    """İşaretlenerek eklenemeyen, CV'nin yazımıyla ilgili tavsiyeler."""
    t = []
    ust = sonuclar[:en_cok]
    if not bilgi["deneyim_ay"] and any(int(r["ilan"].get("min_deneyim") or 0) > 0 for r in ust):
        t.append("İş deneyimlerini tarihleriyle yaz (ör. \"03/2021 – 06/2023  Firma adı — görevin\"). "
                 "Tarih olmadan deneyim süren hesaplanamıyor.")
    if not bilgi["il"]:
        t.append("CV'nin başına yaşadığın il ve ilçeyi yaz (ör. \"Üsküdar / İstanbul\"). İşverenler yakın adayları tercih ediyor.")
    if not bilgi["mezuniyetler"]:
        t.append("Okulunu ve bölümünü açıkça yaz (ör. \"Endüstriyel Otomasyon Teknolojileri Alanı\").")
    return t


# ---------------------------------------------------------------- CV'yi güncelleme
def guncelle(veri, dosya_adi, ekler):
    """Onaylanan maddeleri kullanıcının kendi CV dosyasına (aynı biçimde) ekler.
    Dönüş: (yeni_dosya, yeni_metin, uzantı, mime)."""
    import cv_duzenle
    yeni, uzanti, mime = cv_duzenle.ekle(veri, dosya_adi, ekler)
    return yeni, metin_cikar("cv" + uzanti, yeni), uzanti, mime
