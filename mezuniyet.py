"""CV metninden mezuniyet bilgisi: her düzeyden (lise, önlisans, lisans) EN FAZLA BİR bölüm.

Bölüm adı CV'nin herhangi bir yerinde geçtiği için değil, eğitim satırlarında geçtiği için sayılır;
"elektrik tesisatı yaptım" yazan biri Elektrik önlisans mezunu sayılmaz.
"""
import re

import secenekler as S

DUZEYLER = ("lise", "onlisans", "lisans")

_LISE = {"otomasyon": "Endüstriyel Otomasyon Teknolojileri (Lise)",
         "elektrik": "Elektrik - Elektronik Teknolojisi (Lise)",
         "makine": "Makine ve Tasarım Teknolojisi (Lise)"}
_ONLISANS = {"mekatronik": "Mekatronik (Önlisans)",
             "otomasyon": "Kontrol ve Otomasyon Teknolojisi (Önlisans)",
             "elektrik": "Elektrik (Önlisans)",
             "elektronik": "Elektronik Teknolojisi (Önlisans)"}
_LISANS = {"mekatronik": "Mekatronik Mühendisliği",
           "elektrik": "Elektrik - Elektronik Mühendisliği",
           "otomasyon": "Kontrol ve Otomasyon Mühendisliği",
           "makine": "Makine Mühendisliği",
           "bilgisayar": "Bilgisayar Mühendisliği",
           "endustri": "Endüstri Mühendisliği",
           "ogretmen": "Teknik Öğretmenlik (Elektrik / Elektronik / Makine / Mekatronik)"}
SECENEK = {
    "lise": {**_LISE, "kontrol": _LISE["otomasyon"], "mekatronik": _LISE["otomasyon"],
             "ee": _LISE["elektrik"], "elektronik": _LISE["elektrik"]},
    "onlisans": {**_ONLISANS, "kontrol": _ONLISANS["otomasyon"], "ee": _ONLISANS["elektrik"]},
    "lisans": {**_LISANS, "kontrol": _LISANS["otomasyon"], "ee": _LISANS["elektrik"], "elektronik": _LISANS["elektrik"]},
}

# Sıra önemli: özel olan önce
_BOLUM = [
    ("ogretmen", r"öğretmenliğ"),
    ("ee", r"elektrik\s*(?:[-–/&]|ve)?\s*elektronik|electrical"),
    ("mekatronik", r"mekatronik|mechatronic"),
    ("kontrol", r"kontrol\s*(?:ve\s*)?otomasyon|kontrol mühendis"),
    ("otomasyon", r"otomasyon|automation"),
    ("endustri", r"endüstri mühendis|industrial engineer"),
    ("bilgisayar", r"bilgisayar mühendis|computer engineer"),
    ("makine", r"makin[ea]|mechanical engineer"),
    ("elektrik", r"elektrik"),
    ("elektronik", r"elektronik"),
]
_BASLIK_EGITIM = re.compile(r"^\W*(?:eğitim|öğrenim|education|akademik)(?:\s*(?:ler|im|i)?\s*(?:bilgi\w*|durum\w*|geçmiş\w*|hayat\w*)?)\W*$")
_BASLIK_ATLA = ("deneyim", "tecrübe", "experience", "staj", "sertifika", "kurs", "seminer", "referans", "proje",
                "beceri", "yetenek", "yetkinlik", "skills", "ek bilgi", "yabancı dil", "hobi", "ilgi alan")
_BASLIK_SERBEST = ("hakkımda", "kişisel", "iletişim", "profil", "özet", "kariyer hedef", "summary")


def secenek_duzeyi(secenek):
    """Sitedeki mezuniyet seçeneğinin düzeyi: 'lise' / 'onlisans' / 'lisans' ('Diğer' için None)."""
    if secenek.endswith("(Lise)"):
        return "lise"
    if secenek.endswith("(Önlisans)"):
        return "onlisans"
    return None if secenek == "Diğer" else "lisans"


DUZEY_ADI = {"lise": "lise", "onlisans": "önlisans", "lisans": "lisans"}
DUZEY_TAVANI = 40  # eğitim düzeyi yetmeyen adayın alabileceği en yüksek puan


def yetmeyen_duzey(job, kisi_duzeyleri):
    """Kişinin en yüksek eğitimi ilanın istediği en düşük düzeyin altındaysa o düzey, değilse None.
    Kişinin mezuniyeti bilinmiyorsa karar verilmez."""
    sira = [DUZEYLER.index(d) for d in kisi_duzeyleri if d in DUZEYLER]
    if not sira:
        return None
    secenekler = job.get("mezuniyet_alanlari") or []
    istenen = [] if "Diğer" in secenekler else [DUZEYLER.index(secenek_duzeyi(x)) for x in secenekler if secenek_duzeyi(x)]
    en_az = min(istenen, default=0)
    if "öğretmen" in _kucuk(job.get("baslik")):  # öğretmenlik için en az önlisans gerekir
        en_az = max(en_az, DUZEYLER.index("onlisans"))
    return DUZEYLER[en_az] if max(sira) < en_az else None


def _kucuk(s):
    return (s or "").replace("İ", "i").replace("I", "ı").lower()


def _duzey(s):
    if re.search(r"yüksek lisans|master|doktora|\bmba\b", s):
        return "ust"  # yüksek lisans / doktora: lisans bölümü sayılmaz
    if re.search(r"(?<![a-zçğıöşü])lise|(?<![a-zçğıöşü])e?mtal(?![a-zçğıöşü])|high school", s):
        return "lise"
    if re.search(r"ön\s*lisans|(?<![a-zçğıöşü])myo(?![a-zçğıöşü])|meslek yüksek|yüksek\s*okul|associate", s):
        return "onlisans"
    if re.search(r"(?<![a-zçğıöşü])lisans|mühendisliğ|fakülte|öğretmenliğ|bachelor|engineering|üniversite|university", s):
        return "lisans"
    return None


def _bolum(s):
    for ad, desen in _BOLUM:
        if re.search(desen, s):
            return ad
    return None


def _varsayilan_duzey(s, bolum):
    """Düzey yazmıyorsa ifadeden tahmin ("… Alanı mezunu" -> lise, "… Programı" -> önlisans)."""
    if "alanı" in s or "teknolojileri" in s:
        return "lise"
    if "program" in s or "tekniker" in s:
        return "onlisans"
    if "mezun" in s and bolum in SECENEK["onlisans"]:
        return "onlisans"
    return None


def _bolumlere_ayir(satirlar):
    """Her satıra bölüm etiketi: 'egitim', 'atla' (deneyim, kurs…) veya 'serbest'."""
    durum, etiket = "serbest", []
    for s in satirlar:
        kisa = len(s) <= 40 and len(s.split()) <= 5 and not re.search(r"\d", s)
        baslik = False
        if kisa and _BASLIK_EGITIM.match(s):
            durum, baslik = "egitim", True
        elif kisa and not _duzey(s) and any(k in s for k in _BASLIK_ATLA):
            durum, baslik = "atla", True
        elif kisa and len(s.split()) <= 3 and any(k in s for k in _BASLIK_SERBEST):
            durum, baslik = "serbest", True
        etiket.append("baslik" if baslik else durum)
    return etiket


def bul(cv_metni):
    """Dönüş: {'lise': seçenek, 'onlisans': seçenek, 'lisans': seçenek} — yalnızca bulunan düzeyler."""
    satirlar = [x.strip() for x in _kucuk(cv_metni).splitlines() if x.strip()]
    satirlar = [p.strip() for s in satirlar for p in re.split(r"\s*[|;]\s*", s) if p.strip()]
    etiket = _bolumlere_ayir(satirlar)
    adaylar = {}  # düzey -> (puan, seçenek)

    def aday(duzey, secenek, puan):
        if duzey in DUZEYLER and secenek and puan > adaylar.get(duzey, (0, None))[0]:
            adaylar[duzey] = (puan, secenek)

    # 1) "Mezuniyet: Elektrik (Önlisans)" gibi, sitedeki seçeneğin aynısı (site tarafından eklenen satır dahil)
    for s in satirlar:
        if "mezuniyet" in s:
            for x in S.MEZUNIYET_ALANLARI:
                if re.search(re.escape(_kucuk(x)), s):
                    aday(secenek_duzeyi(x), x, 10)

    # 2) Eğitim bölümündeki satırlar
    egitim = [i for i, e in enumerate(etiket) if e == "egitim"]
    ilk = next((i for i in egitim if _duzey(satirlar[i]) or _bolum(satirlar[i])), None)
    # Önce okul adı, sonra bölüm mü yazılmış (ya da tersi)? Komşu satıra ona göre bakılır.
    once_okul = ilk is not None and _bolum(satirlar[ilk]) is None
    for i in egitim:
        s, b = satirlar[i], _bolum(satirlar[i])
        if not b:
            continue
        d, puan = _duzey(s), 5
        if d in (None,):
            for j in ((i - 1, i + 1) if once_okul else (i + 1, i - 1)):
                if j in egitim and _duzey(satirlar[j]) and not _bolum(satirlar[j]):
                    d, puan = _duzey(satirlar[j]), 4
                    break
        if d is None:
            d, puan = _varsayilan_duzey(s, b), 3
        aday(d, SECENEK.get(d, {}).get(b), puan)

    # 3) Eğitim başlığı yoksa (ya da oradan bir şey çıkmadıysa): kendi içinde okul/mezuniyet geçen satırlar
    if not adaylar:
        for puan, izinli in ((2, ("serbest",)), (1, ("atla",))):
            for s, e in zip(satirlar, etiket):
                b = _bolum(s)
                if e not in izinli or not b:
                    continue
                d = _duzey(s)
                if d is None and re.search(r"mezun|alanı|öğrenci|bölüm", s):
                    d = _varsayilan_duzey(s, b)
                if d is None and e == "serbest" and re.search(r"mühendisi(?![a-zçğıöşü])|mühendisiyim", s):
                    d = "lisans"
                # İş deneyimi satırında okul adı geçebilir ("… Lisesi'nde öğretmen"): yalnız mezuniyet belirtiyorsa say
                if e == "atla" and not re.search(r"mezun|bölüm|mühendisliğ", s):
                    continue
                aday(d, SECENEK.get(d, {}).get(b), puan)
            if adaylar:
                break
    return {d: adaylar[d][1] for d in DUZEYLER if d in adaylar}
