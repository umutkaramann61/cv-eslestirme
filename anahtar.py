"""Metinden (CV, Instagram gönderisi) anahtar kelimeyle bilgi çıkaran ortak yardımcılar."""
import re

import secenekler as S


def kucuk(s):
    """Türkçe'ye uygun küçük harf."""
    return (s or "").replace("İ", "i").replace("I", "ı").lower()


def kelime_var(metin, kelime):
    """Kelime, bir kelimenin başında geçiyor mu? Kısa kelimeler (≤4 harf) tam kelime olmalı."""
    # "HMI", "SIEMENS", "TIA" Türkçe küçültmede "hmı", "sıemens", "tıa" olur: ı/i ayrımı yapılmaz
    metin, kelime = metin.replace("ı", "i"), kelime.replace("ı", "i")
    son = r"(?![a-zçğıöşü0-9])" if len(kelime) <= 4 else ""
    return re.search(r"(?<![a-zçğıöşü0-9])" + re.escape(kelime) + son, metin) is not None


# Uzmanlık alanı -> metinde aranacak kelimeler (küçük harfle)
# Kaynak: kariyer.net / eleman.net otomasyon, bakım, CNC ve kalite ilanlarında sık geçen ifadeler
UZMANLIK_KELIMELERI = {
    "PLC Programlama": ["plc", "tia portal", "step 7", "step7", "s7-1200", "s7-1500", "s7-300", "s7-400", "siemens",
                        "codesys", "omron", "mitsubishi", "allen bradley", "allen-bradley", "rockwell", "rslogix",
                        "studio 5000", "beckhoff", "twincat", "schneider", "delta plc", "gx works", "ladder"],
    "HMI Programlama": ["hmi", "operatör paneli", "wincc", "dokunmatik panel", "weintek", "proface", "kinco", "factorytalk view"],
    "SCADA Programlama": ["scada", "ignition", "citect", "wonderware", "zenon", "intouch"],
    "Mekanik Tasarım": ["mekanik tasarım", "solidworks", "autocad", "catia", "inventor", "creo", "siemens nx",
                        "fusion 360", "3d modelleme", "3 boyutlu tasarım"],
    "Robot Programlama": ["robot", "kuka", "fanuc", "abb", "yaskawa", "universal robots", "staubli", "kawasaki", "comau"],
    "Gömülü Sistem PCB Tasarım": ["gömülü", "pcb", "embedded", "mikrodenetleyici", "arduino", "stm32", "esp32",
                                  "altium", "proteus", "kicad", "pic programlama"],
    "Pano Tasarımı": ["pano tasarım", "eplan", "autocad electrical", "see electrical", "elektrik proje çizim"],
    "Proje Mühendisliği": ["proje mühendis", "proje yönetim"],
    "Satış Mühendisliği": ["satış mühendis", "teknik satış"],
    "Bakım Mühendisliği": ["bakım", "arıza", "maintenance", "kestirimci", "önleyici bakım", "periyodik bakım", "tpm"],
    "Pano Montajı": ["pano montaj", "kablaj", "pano kablo", "pano imalat"],
    "Kalite Birimi": ["kalite kontrol", "kalite güvence", "kalite birim", "kalite departman", "cmm", "iso 9001",
                      "ölçüm teknisyen", "spc", "fmea", "8d", "kalibrasyon"],
    "Talaşlı İmalat (CNC)": ["cnc", "talaşlı", "torna", "freze", "işleme merkezi", "g kodu", "g-kod", "mastercam",
                             "heidenhain", "sinumerik", "fanuc kontrol"],
    "Makina Montaj": ["makine montaj", "makina montaj", "mekanik montaj", "montaj resmi"],
    "Elektrik Tesisatı ve Saha Montajı": ["saha montaj", "elektrik tesisat", "saha tesisat", "saha bağlantı",
                                          "kablo çekimi", "kablolama"],
    "Teknik Servis ve Devreye Alma": ["teknik servis", "saha servis", "servis teknisyen", "devreye alma",
                                      "devreye almak", "kurulum ve servis", "commissioning"],
    "Hidrolik – Pnömatik Sistemler": ["pnömatik", "hidrolik", "elektropnömatik", "festo", "smc pnömatik"],
    "Zayıf Akım ve Yangın Algılama Sistemleri": ["yangın algılama", "zayıf akım", "yangın alarm", "cctv",
                                                 "kartlı geçiş", "güvenlik kamera", "anons sistem"],
    "Teknik Eğitim / Öğretmenlik": ["öğretmenlik", "öğretmen olarak", "öğretmeni olarak", "eğitmen", "teknik eğitim",
                                    "didaktik", "ders ver"],
}

# Uzmanlık alanından bağımsız, ilanlarda sık istenen teknik beceriler
BECERILER = {
    "Pnömatik": ["pnömatik", "festo", "elektropnömatik"],
    "Hidrolik": ["hidrolik"],
    "Sensörler": ["sensör", "endüktif", "kapasitif", "fotosel", "enkoder", "encoder"],
    "Servo / sürücü / inverter": ["servo", "inverter", "frekans konvertör", "hız kontrol cihaz", "motor sürücü"],
    "Endüstriyel haberleşme (Profinet, Profibus, Modbus)": ["profinet", "profibus", "modbus", "ethercat",
                                                            "ethernet/ip", "opc ua", "canbus", "can bus"],
    "Elektrik projesi okuma": ["elektrik proje", "proje okuma", "şema okuma", "devre şeması"],
    "Elektrik tesisatı / kumanda devreleri": ["elektrik tesisat", "kumanda devre", "motor bağlantı", "kablolama"],
    "Teknik resim okuma": ["teknik resim", "resim okuma"],
    "Hassas ölçü aletleri (kumpas, mikrometre)": ["kumpas", "mikrometre", "komparatör", "ölçü alet", "mihengir"],
    "Elektrik ölçü aletleri (multimetre, osiloskop)": ["multimetre", "osiloskop", "pens ampermetre", "megger"],
    "AutoCAD": ["autocad"],
    "SolidWorks": ["solidworks"],
    "EPLAN": ["eplan"],
    "Python": ["python"],
    "C / C++": ["c++", "c programlama", "c dili"],
    "Lehimleme": ["lehim"],
    "Kaynak (gazaltı / argon)": ["gazaltı", "argon kaynağı", "tig kaynağı", "mig kaynağı", "kaynakçı", "elektrik ark kaynağı"],
    "İş sağlığı ve güvenliği (İSG)": ["iş güvenliği", "isg", "iş sağlığı"],
    "Teknik İngilizce": ["ingilizce", "english"],
    "MS Office / Excel": ["excel", "ms office", "microsoft office"],
    "Forklift ehliyeti": ["forklift"],
}

# CV'ye eklenecek önerilen ifadeler (kullanıcı onaylar ve düzenleyebilir)
UZMANLIK_IFADE = {
    "PLC Programlama": "PLC programlama (Siemens S7-1200/1500, TIA Portal)",
    "HMI Programlama": "HMI / operatör paneli programlama (WinCC)",
    "SCADA Programlama": "SCADA sistemleri",
    "Mekanik Tasarım": "Mekanik tasarım (SolidWorks / AutoCAD)",
    "Robot Programlama": "Endüstriyel robot programlama",
    "Gömülü Sistem PCB Tasarım": "Gömülü sistemler ve PCB tasarımı (Arduino / STM32)",
    "Pano Tasarımı": "Elektrik pano tasarımı (EPLAN)",
    "Proje Mühendisliği": "Proje yürütme ve devreye alma",
    "Satış Mühendisliği": "Teknik satış",
    "Bakım Mühendisliği": "Makine bakım-onarım ve arıza tespiti",
    "Pano Montajı": "Elektrik pano montajı ve kablaj",
    "Kalite Birimi": "Kalite kontrol ve ölçüm",
    "Talaşlı İmalat (CNC)": "CNC torna / freze operatörlüğü",
    "Makina Montaj": "Makine montajı ve montaj resmi okuma",
    "Elektrik Tesisatı ve Saha Montajı": "Elektrik tesisatı, kablolama ve saha montajı",
    "Teknik Servis ve Devreye Alma": "Teknik servis, kurulum ve devreye alma",
    "Hidrolik – Pnömatik Sistemler": "Hidrolik ve pnömatik sistemler",
    "Zayıf Akım ve Yangın Algılama Sistemleri": "Zayıf akım ve yangın algılama sistemleri bakımı",
    "Teknik Eğitim / Öğretmenlik": "Teknik eğitim verme / öğretmenlik",
}


_ADRES = re.compile(r"adres|ikamet|yaşadığ|oturduğ|konum|lokasyon|şehir|address|location")
_BASKA_YER = re.compile(r"üniversite|university|fakülte|lise|mtal|myo|yüksekokul|okul|doğum|askerlik|ehliyet|"
                        r"referans|a\.ş|ltd|san\. |(?:19|20)\d{2}\s*[-–—]")


def il_ilce_bul(m):
    """Küçük harfli metinden yaşanılan il/ilçe. Adres satırı ve metnin başı öncelikli;
    okul, doğum yeri ve iş deneyimi satırlarındaki iller ancak başka bilgi yoksa sayılır."""
    en_iyi = None  # (puan, il, ilçe)
    satirlar = [x.strip() for x in m.splitlines() if x.strip()]
    for i, satir in enumerate(satirlar):
        iller = sorted((satir.find(kucuk(x)), x) for x in S.ILLER if kelime_var(satir, kucuk(x)))
        ilceler = [(il, x) for il, liste in S.ILCELER.items() for x in liste if kelime_var(satir, kucuk(x))]
        if not iller and not ilceler:
            continue
        il, ilce = (iller[0][1] if iller else ilceler[0][0]), ""
        for x_il, x in ilceler:  # satırda ilçesiyle birlikte yazılan il daha güvenilir
            if not iller or x_il in [y for _, y in iller]:
                il, ilce = x_il, x
                break
        puan = 0
        if _ADRES.search(satir) or (i and len(satirlar[i - 1]) < 25 and _ADRES.search(satirlar[i - 1])):
            puan += 10
        if iller and ilce:
            puan += 6
        if i < 8:
            puan += 4
        if not iller:
            puan -= 3 if i else 8  # yalnız ilçe adı; ilk satır genelde ad-soyaddır ("Fatih …")
        if _BASKA_YER.search(satir):
            puan -= 12
        if en_iyi is None or puan > en_iyi[0]:
            en_iyi = (puan, il, ilce)
    return en_iyi[1:] if en_iyi else ("", "")


def uzmanlik_bul(m):
    alanlar = [a for a, kel in UZMANLIK_KELIMELERI.items() if any(kelime_var(m, k) for k in kel)]
    markalar = [x for x in S.ROBOT_MARKALARI if kelime_var(m, kucuk(x))]
    return alanlar, markalar


def teknik_terimler(m):
    """Metinde geçen, sözlükteki teknik terimler (PLC, Profinet, kumpas…). Dernek, firma, ilan gibi kelimeler sayılmaz."""
    terimler = {k for sozluk in (UZMANLIK_KELIMELERI, BECERILER) for kel in sozluk.values() for k in kel}
    return sorted(k for k in terimler if kelime_var(m, k))


def ilan_uzmanliklari(job):
    """İlanın aradığı uzmanlıklar; işletme seçmediyse ilan başlığı ve metninden çıkarılır."""
    if job.get("uzmanliklar"):
        return job["uzmanliklar"]
    baslik = kucuk(job.get("baslik", ""))
    alanlar = uzmanlik_bul(baslik + "\n" + kucuk(job.get("ilan_detayi", "")))[0]
    if "öğretmen" in baslik and "Teknik Eğitim / Öğretmenlik" not in alanlar:
        alanlar.append("Teknik Eğitim / Öğretmenlik")
    return alanlar


# Türkiye'deki sürücü belgesi sınıfları (uzundan kısaya: önce "be", sonra "b" eşleşsin)
_SINIF = r"(?:c1e|d1e|a1|a2|b1|be|c1|ce|d1|de|m|a|b|c|d|f|g)"
_AYRAC = r"\s*(?:,|/|-|–|\+|&|ve|and)\s*"
_SINIF_LISTESI = _SINIF + r"(?:" + _AYRAC + _SINIF + r")*"
_SB = r"(?![a-zçğıöşü0-9])"  # kelime sonu
EHLIYET_KELIMELERI = ("ehliyet", "sürücü belgesi", "sürücü lisansı", "sürücü lisans", "driving licence",
                      "driving license", "driver licence", "driver license", "driver's license", "driver's licence",
                      "drivers license", "drivers licence", "driving permit", "führerschein")
ARABA_RESMI = ("car", "araba", "otomobil", "vehicle", "araç", "automobile", "sedan", "steering", "direksiyon",
               "driving", "driver", "ehliyet", "sürücü", "taxi")


def _sinif_temiz(x):
    return re.sub(_AYRAC, ", ", x.strip()).upper()


def ehliyet_bul(m):
    """Metinden sürücü belgesi bilgisini bul.
    Dönüş: None (bulunamadı) ya da sınıf metni ("B", "B, BE"); var ama sınıf yazmıyorsa ""."""
    # 1) "Ehliyet: B", "Sürücü belgesi (B sınıfı)", "Driving licence – B"
    kelime_var_mi = False
    for k in EHLIYET_KELIMELERI:
        i = m.find(k)
        if i >= 0:
            kelime_var_mi = True
            sonra = m[i + len(k): i + len(k) + 40]
            s = re.search(r"^[^\n]{0,15}?(?:sınıf[ıi]?|class|category|kategori)?\s*[:\-–(]?\s*(?<![a-zçğıöşü0-9])("
                          + _SINIF_LISTESI + r")" + _SB, sonra)
            if s:
                return _sinif_temiz(s.group(1))
            break
    # 2) "B sınıfı (ehliyet)", "Class B", "Category B"
    s = (re.search(r"(?<![a-zçğıöşü0-9-])(" + _SINIF_LISTESI + r")\s*sınıf", m)
         or re.search(r"(?:class|category|kategori)\s*(" + _SINIF_LISTESI + r")" + _SB, m))
    if s:
        return _sinif_temiz(s.group(1))
    if kelime_var_mi:
        return ""
    # 3) Resim/simge açıklamasında araba varsa (ör. Word simgesi "Car with solid fill"),
    #    ya da bir satırda tek başına sınıf harfi duruyorsa ("B", "B, BE", "B (2018)")
    satirlar = [x.strip(" \t•·-–:|") for x in m.splitlines()]
    araba = any(x.startswith("[görsel:") and any(a in x for a in ARABA_RESMI) for x in satirlar)
    for i, x in enumerate(satirlar):
        t = re.fullmatch(r"(" + _SINIF_LISTESI + r")\s*(?:\(\d{4}\)|\d{4})?", x)
        if not t:
            continue
        sinif = _sinif_temiz(t.group(1))
        zayif = sinif in ("A", "M", "F", "G", "C", "D")  # tek başına not/kısaltma olabilir
        komsu = " ".join(satirlar[max(0, i - 2): i + 3])
        if araba or any(k in komsu for k in ("ehliyet", "sürücü", "licen", "araç")) or not zayif:
            return sinif
    return "" if araba else None


def ehliyet_var(m):
    return ehliyet_bul(m) is not None


def beceri_bul(m):
    return [b for b, kel in BECERILER.items() if any(kelime_var(m, k) for k in kel)]
