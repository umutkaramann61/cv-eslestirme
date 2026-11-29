"""CV yükleyerek eşleştirme: CV metninden anahtar kelimelerle bilgi çıkarır ve ilanları puanlar.

Puan (100 üzerinden):
  Uzmanlık alanları ........ 45  (ilanın aradığı alanlar CV'de geçiyor mu; robot markası dahil)
  Ortak anahtar kelimeler .. 15  (ilan başlığı/detayındaki önemli kelimeler CV'de geçiyor mu)
  Deneyim süresi ........... 10  (CV'deki iş tarihleri / "X yıl deneyim" ifadesi)
  Mezuniyet alanı .......... 15
  Şartlar .................. 10  (sürücü belgesi, askerlik)
  İl ....................... 5
"""
import io
import re
from datetime import date

import anahtar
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
                parcalar.append(" ".join(h.text for h in satir.cells))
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


def bilgi_cikar(cv_metni):
    m = anahtar.kucuk(cv_metni)
    il, ilce = anahtar.il_ilce_bul(m)
    alanlar, markalar = anahtar.uzmanlik_bul(m)
    mezuniyetler = [x for x, kel in anahtar.MEZUNIYET_KELIMELERI.items() if any(k in m for k in kel)]
    ay = _deneyim_ay(m)
    return {
        "metin": m, "il": il, "ilce": ilce, "uzmanliklar": alanlar, "robot_markalari": markalar,
        "mezuniyetler": mezuniyetler, "surucu_belgesi": anahtar.ehliyet_var(m), "askerlik": _askerlik(m),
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


# ---------------------------------------------------------------- puanlama
def puanla(bilgi, job):
    eslesen, eksik = [], []
    cv_alan = set(bilgi["uzmanliklar"])

    istenen = job.get("uzmanliklar") or []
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
                        eksik.append("Robot markası: " + " / ".join(job["robot_markalari"]))
                else:
                    p += 1
                    eslesen.append(alan)
            else:
                eksik.append(alan)
        uzmanlik = 45 * p / len(istenen)
    else:
        uzmanlik = 45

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
        (eslesen if oran >= 1 else eksik).append(f"Deneyim: {metin} (istenen {min_yil} yıl)")

    mez = job.get("mezuniyet_alanlari") or []
    if not mez:
        mezuniyet = 15
    elif set(mez) & set(bilgi["mezuniyetler"]):
        mezuniyet = 15
        eslesen.append("Mezuniyet alanı uygun")
    else:
        mezuniyet = 0
        eksik.append("Mezuniyet: " + " / ".join(mez))

    sartlar, karsilanan = 0, 0
    if job.get("surucu_belgesi"):
        sartlar += 1
        if bilgi["surucu_belgesi"]:
            karsilanan += 1
            eslesen.append("Sürücü belgesi")
        else:
            eksik.append("Sürücü belgesi isteniyor (CV'de bulunamadı)")
    if job.get("askerlik_sarti"):
        sartlar += 1
        if bilgi["askerlik"] in S.ASKERLIK_UYGUN:
            karsilanan += 1
            eslesen.append(f"Askerlik: {bilgi['askerlik']}")
        else:
            eksik.append("Askerlik yapılmış/muaf olmalı (CV'de bulunamadı)" if not bilgi["askerlik"]
                         else f"Askerlik yapılmış/muaf olmalı (CV'de: {bilgi['askerlik']})")
    belge = 10 * karsilanan / sartlar if sartlar else 10

    if not job.get("il") or not bilgi["il"]:
        il = 2.5
    elif job["il"] == bilgi["il"]:
        il = 5
    else:
        il = 0

    toplam = int(round(uzmanlik + kelime + sure + mezuniyet + belge + il))
    return {"ilan": job, "skor": max(0, min(100, toplam)), "eslesen": eslesen, "eksik": eksik}


def eslestir(bilgi, jobs, il_filtre=""):
    sonuc = [puanla(bilgi, j) for j in jobs if not (il_filtre and j.get("il") and j["il"] != il_filtre)]
    sonuc.sort(key=lambda r: r["skor"], reverse=True)
    return sonuc
