"""İş arayan bilgileri ile işletme ilanlarını eşleştirir.

Puan (100 üzerinden):
  Uzmanlık alanları ........ 45  (ilanın aradığı alanlarda deneyim var mı; robot markası dahil)
  Deneyim süresi ........... 20  (ilgili alanlardaki toplam süre / istenen en az süre)
  Mezuniyet alanı .......... 15
  Şartlar .................. 10  (sürücü belgesi ve askerlik; istenenler karşılanıyor mu)
  İlçe ..................... 10  (aynı ilçe ise)
Filtreler: il aynı olmalı; iş arayan sektör seçtiyse sektör aynı olmalı ("Tümü" ise hepsi).
"""
import re
from datetime import date

import anahtar
import mezuniyet as mezun
from secenekler import ASKERLIK_UYGUN, MAKS_DENEYIM, UYGUNLUK_SINIRI


def _months(giris, cikis):
    """'YYYY-MM' biçimindeki iki tarih arasındaki ay sayısı (çıkış boşsa bugün)."""
    try:
        gy, gm = map(int, giris.split("-")[:2])
    except (ValueError, AttributeError):
        return 0
    if cikis:
        try:
            cy, cm = map(int, cikis.split("-")[:2])
        except ValueError:
            return 0
    else:
        t = date.today()
        cy, cm = t.year, t.month
    return max(0, (cy - gy) * 12 + (cm - gm) + 1)


def _toplam_ay(deneyimler):
    """İşlerin toplam süresi; aynı aylara denk gelen işler bir kez sayılır."""
    aylar = set()
    for d in deneyimler:
        y, a = map(int, d["giris"].split("-")[:2])
        aylar.update(range(y * 12 + a, y * 12 + a + d["ay"]))
    return len(aylar)


def parse_seeker(form):
    """İş arayan formundan sözlük üret. Hatalar listesi de döner."""
    s = {
        "il": form.get("il", "").strip(),
        "ilce": form.get("ilce", "").strip(),
        "sektor": form.get("sektor", "").strip(),  # boş = Tümü
        "mezuniyet": form.get("mezuniyet", "").strip(),
        "surucu_belgesi": form.get("surucu_belgesi") in ("1", "on"),
        "cinsiyet": form.get("cinsiyet", "").strip(),
        "askerlik": "" if form.get("cinsiyet") == "Kadın" else form.get("askerlik", "").strip(),
        "deneyimler": [],
    }
    hatalar = []
    if not s["il"]:
        hatalar.append("Lütfen il seçin.")
    for i in range(1, MAKS_DENEYIM + 1):
        getlist = getattr(form, "getlist", None)
        alanlar = getlist(f"d{i}_alan") if getlist else form.get(f"d{i}_alan", [])
        if isinstance(alanlar, str):
            alanlar = [alanlar]
        alanlar = [a.strip() for a in alanlar if a and a.strip()]
        if not alanlar:
            continue
        giris = form.get(f"d{i}_giris", "").strip()
        cikis = form.get(f"d{i}_cikis", "").strip()
        if not giris:
            hatalar.append(f"{i}. deneyim için giriş tarihini girin.")
            continue
        if form.get(f"d{i}_devam"):
            cikis = ""  # hâlâ çalışıyor: bugüne kadar sayılır
        elif not cikis:
            hatalar.append(f"{i}. deneyim için çıkış tarihini girin ya da \"Hâlâ burada çalışıyorum\" kutusunu işaretleyin.")
            continue
        bu_ay = date.today().strftime("%Y-%m")
        if not all(re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", t) for t in (giris, cikis or giris)):
            hatalar.append(f"{i}. deneyimin tarihlerini yıl-ay olarak yazın (ör. 2020-06).")
            continue
        if giris > bu_ay or cikis > bu_ay:
            hatalar.append(f"{i}. deneyimde ileri bir tarih girilemez.")
            continue
        if cikis and cikis < giris:
            hatalar.append(f"{i}. deneyimde çıkış tarihi girişten önce olamaz.")
            continue
        markalar = form.getlist(f"d{i}_marka") if hasattr(form, "getlist") else form.get(f"d{i}_marka", [])
        s["deneyimler"].append({"alanlar": alanlar, "firma": form.get(f"d{i}_firma", "").strip(),
                                "giris": giris, "cikis": cikis,
                                "ay": _months(giris, cikis), "sure": _yil_metni(_months(giris, cikis)),
                                "markalar": list(markalar)})
    return s, hatalar


def _yil_metni(ay):
    if ay < 12:
        return f"{ay} ay"
    y, a = divmod(ay, 12)
    return f"{y} yıl" + (f" {a} ay" if a else "")


def score(seeker, job):
    eslesen, eksik = [], []
    deneyim_ay = {}
    deneyim_marka = {}
    for d in seeker["deneyimler"]:
        for alan in d["alanlar"]:
            deneyim_ay[alan] = deneyim_ay.get(alan, 0) + d["ay"]
            deneyim_marka.setdefault(alan, set()).update(d["markalar"])

    # 1) Uzmanlık (45)
    istenen = anahtar.ilan_uzmanliklari(job)
    if istenen:
        puan_alan = 0.0
        for alan in istenen:
            if alan in deneyim_ay:
                if alan == "Robot Programlama" and job.get("robot_markalari"):
                    ortak = set(job["robot_markalari"]) & deneyim_marka.get(alan, set())
                    if ortak:
                        puan_alan += 1
                        eslesen.append(f"{alan} ({', '.join(sorted(ortak))})")
                    else:
                        puan_alan += 0.5
                        eslesen.append(alan)
                        eksik.append("Robot markası: " + " / ".join(job["robot_markalari"]))
                else:
                    puan_alan += 1
                    eslesen.append(alan)
            else:
                eksik.append(alan)
        uzmanlik = 45 * puan_alan / len(istenen)
    else:
        uzmanlik = 22  # ilanda uzmanlık belli değil: ne tam puan ne sıfır

    # 2) Deneyim süresi (20)
    # Aynı işteki birden fazla alan süreyi katlamasın: ilgili alanı içeren işlerin süresi bir kez sayılır
    ilgili_ay = _toplam_ay(d for d in seeker["deneyimler"]
                    if not istenen or set(d["alanlar"]) & set(istenen))
    min_yil = int(job.get("min_deneyim") or 0)
    if min_yil <= 0:
        sure = 20
    else:
        oran = min(1.0, ilgili_ay / (min_yil * 12))
        sure = 20 * oran
        if oran >= 1:
            eslesen.append(f"Deneyim: {_yil_metni(ilgili_ay)} (istenen {min_yil} yıl)")
        else:
            eksik.append(f"Deneyim: {_yil_metni(ilgili_ay)} (istenen en az {min_yil} yıl)")

    # 3) Mezuniyet (15)
    mez = job.get("mezuniyet_alanlari") or []
    if not mez:
        mezuniyet = 15
    elif seeker["mezuniyet"] in mez:
        mezuniyet = 15
        eslesen.append("Mezuniyet alanı uygun")
    else:
        mezuniyet = 0
        eksik.append("Mezuniyet: " + " / ".join(mez))

    # 4) Şartlar: sürücü belgesi + askerlik (10)
    sartlar, karsilanan = 0, 0
    if job.get("surucu_belgesi"):
        sartlar += 1
        if seeker["surucu_belgesi"]:
            karsilanan += 1
            eslesen.append("Sürücü belgesi")
        else:
            eksik.append("Sürücü belgesi isteniyor")
    if job.get("askerlik_sarti") and seeker.get("cinsiyet") != "Kadın":
        sartlar += 1
        if seeker.get("askerlik") in ASKERLIK_UYGUN:
            karsilanan += 1
            eslesen.append(f"Askerlik: {seeker['askerlik']}")
        else:
            durum = seeker.get("askerlik") or "belirtilmedi"
            eksik.append(f"Askerlik yapılmış/muaf olmalı (sizde: {durum})")
    belge = 10 * karsilanan / sartlar if sartlar else 10

    # 5) İlçe (10)
    if not job.get("ilce") or not seeker["ilce"]:
        ilce = 5
    elif job["ilce"].casefold() == seeker["ilce"].casefold():
        ilce = 10
        eslesen.append(f"Aynı ilçe ({job['ilce']})")
    else:
        ilce = 0

    toplam = int(round(uzmanlik + sure + mezuniyet + belge + ilce))
    duzey = mezun.yetmeyen_duzey(job, [mezun.secenek_duzeyi(seeker["mezuniyet"])] if seeker["mezuniyet"] else [])
    if duzey:
        toplam = min(toplam, mezun.DUZEY_TAVANI)
        eksik.insert(0, f"Eğitim düzeyi: en az {mezun.DUZEY_ADI[duzey]} isteniyor")
    skor = max(0, min(100, toplam))
    ortak_var = not istenen or bool(set(istenen) & set(deneyim_ay))
    dokum = [("Uzmanlık", uzmanlik, 45), ("Deneyim", sure, 20), ("Mezuniyet", mezuniyet, 15),
             ("Şartlar", belge, 10), ("İlçe", ilce, 10)]
    return {"ilan": job, "skor": skor, "eslesen": eslesen, "eksik": eksik,  # deneyimsiz adayda ortak alan aranmaz
            "dokum": [(a, int(round(p)), m) for a, p, m in dokum], "tavan": bool(duzey),
            "uygun": not duzey and skor >= UYGUNLUK_SINIRI and (ortak_var or not deneyim_ay)}


def match(seeker, jobs):
    uygun = []
    for j in jobs:
        if j.get("il") and seeker["il"] and j["il"] != seeker["il"]:
            continue
        if seeker["sektor"] and j.get("sektor") and j["sektor"] != seeker["sektor"]:
            continue
        uygun.append(score(seeker, j))
    uygun.sort(key=lambda r: r["skor"], reverse=True)
    return uygun
