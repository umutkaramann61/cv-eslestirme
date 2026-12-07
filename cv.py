"""CV yükleyerek eşleştirme: CV metninden anahtar kelimelerle bilgi çıkarır ve ilanları puanlar.

Puan (100 üzerinden):
  Uzmanlık alanları ........ 45  (ilanın aradığı alanlar CV'de geçiyor mu; robot markası dahil)
  Beceriler ................ 15  (ilan metnindeki beceriler — pnömatik, Profinet, kumpas… — CV'de var mı;
                                 ilanda tanınan beceri yoksa ortak anahtar kelimelere bakılır)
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
    raise ValueError("Desteklenmeyen dosya türü. Lütfen PDF, Word (.docx) veya .txt yükleyin.")


# ---------------------------------------------------------------- CV'den bilgi
EGITIM_KELIMELERI = ("lise", "üniversite", "fakülte", "okul", "eğitim", "myo", "meslek yüksek", "önlisans", "lisans", "mezun")
ARALIK = re.compile(
    r"(?:(\d{1,2})[./](?=\d{4}))?((?:19|20)\d{2})\s*[-–—]\s*(?:(\d{1,2})[./](?=\d{4}))?((?:19|20)\d{2}|halen|hâlâ|hala|devam|günümüz|present|şu an)")


def _deneyim_ay(cv_kucuk):
    """İş tarih aralıklarından toplam deneyimi (ay) tahmin et; eğitim satırlarını atla."""
    bugun = date.today()
    toplam = 0
    for satir in cv_kucuk.splitlines():
        if any(k in satir for k in EGITIM_KELIMELERI):
            continue
        for m in ARALIK.finditer(satir):
            ba, by, sa, sy = m.groups()
            by = int(by)
            bitis_y = bugun.year if not sy[:1].isdigit() else int(sy)
            bitis_a = bugun.month if not sy[:1].isdigit() else int(sa or 12)
            ay = (bitis_y - by) * 12 + (bitis_a - int(ba or 1)) + 1
            if 0 < ay <= 12 * 40:
                toplam += ay
    acik = re.search(r"(\d{1,2})\s*(?:\+\s*)?(?:yıl|sene)(?:lık)?\s*(?:iş\s*)?(?:deneyim|tecrübe)", cv_kucuk)
    if acik:
        toplam = max(toplam, int(acik.group(1)) * 12)
    return toplam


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


# ---------------------------------------------------------------- anahtar kelime puanı
DURAK = set("""ve veya ile için gibi olan olarak bir bu şu çok daha en ilgili tercih tercihen
sahip olmak olması bilgi bilgisi bilen konusunda alanında aranıyor arıyoruz ariyoruz firmamız firmamızda
şirketimiz bünyemizde çalışacak çalışma çalışmak yapacak yapabilecek görev görevi sorumlu iş ilan ilanı
adaylar aday başvuru tam zamanlı yarı örnek bulunan olmayan yeni mezun mezunu istanbul ankara izmir
""".split())


def _onemli_kelimeler(job):
    metin = anahtar.kucuk(" ".join([job.get("baslik", ""), job.get("ilan_detayi", "")]))
    kelimeler = re.findall(r"[a-zçğıöşü0-9+#]{4,}", metin)
    goruldu, sonuc = set(), []
    for k in kelimeler:
        kok = k[:6]  # Türkçe ekleri kabaca at
        if k in DURAK or kok in goruldu:
            continue
        goruldu.add(kok)
        sonuc.append(k)
    return sonuc


def _kelime_puani(job, cv_kucuk):
    kelimeler = _onemli_kelimeler(job)
    if not kelimeler:
        return 15, []
    ortak = [k for k in kelimeler if anahtar.kelime_var(cv_kucuk, k[:max(4, min(len(k), 6))])]
    hedef = max(3, min(8, len(kelimeler) // 3))
    return 15 * min(1.0, len(ortak) / hedef), ortak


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
        # İlanda uzmanlık belli değil: ilan metniyle CV'nin ortak kelimelerine göre (en fazla 45)
        uzmanlik = 3 * _kelime_puani(job, bilgi["metin"])[0]

    isteneb = ilan_becerileri(job)
    if isteneb:
        var = [b for b in isteneb if b in bilgi["beceriler"]]
        kelime = 15 * len(var) / len(isteneb)
        eslesen += var
        eksik += [(b, "b:" + b) for b in isteneb if b not in var]
    else:
        kelime, ortak = _kelime_puani(job, bilgi["metin"])
        if ortak:
            eslesen.append("Ortak kelimeler: " + ", ".join(ortak[:5]))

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
    return {"ilan": job, "skor": max(0, min(100, toplam)), "eslesen": eslesen,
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
