"""Metinden (CV, Instagram gönderisi) anahtar kelimeyle bilgi çıkaran ortak yardımcılar."""
import re

import secenekler as S


def kucuk(s):
    """Türkçe'ye uygun küçük harf."""
    return (s or "").replace("İ", "i").replace("I", "ı").lower()


def kelime_var(metin, kelime):
    """Kelime, bir kelimenin başında geçiyor mu? Kısa kelimeler (≤4 harf) tam kelime olmalı."""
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
    "Proje Mühendisliği": ["proje mühendis", "proje yönetim", "devreye alma"],
    "Satış Mühendisliği": ["satış mühendis", "teknik satış"],
    "Bakım Mühendisliği": ["bakım", "arıza", "maintenance", "kestirimci", "önleyici bakım", "periyodik bakım", "tpm"],
    "Pano Montajı": ["pano montaj", "kablaj", "pano kablo", "pano imalat"],
    "Kalite Birimi": ["kalite kontrol", "kalite güvence", "kalite birim", "kalite departman", "cmm", "iso 9001",
                      "ölçüm teknisyen", "spc", "fmea", "8d", "kalibrasyon"],
    "Talaşlı İmalat (CNC)": ["cnc", "talaşlı", "torna", "freze", "işleme merkezi", "g kodu", "g-kod", "mastercam",
                             "heidenhain", "sinumerik", "fanuc kontrol"],
    "Makina Montaj": ["makine montaj", "makina montaj", "mekanik montaj", "montaj resmi"],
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
}

# Mezuniyet seçeneği -> metinde aranacak kelimeler
MEZUNIYET_KELIMELERI = {
    "Endüstriyel Otomasyon Teknolojileri (Lise)": ["endüstriyel otomasyon"],
    "Elektrik - Elektronik Teknolojisi (Lise)": ["elektrik-elektronik", "elektrik elektronik", "elektrik - elektronik"],
    "Makine ve Tasarım Teknolojisi (Lise)": ["makine ve tasarım", "makine teknolojisi"],
    "Mekatronik (Önlisans)": ["mekatronik"],
    "Kontrol ve Otomasyon Teknolojisi (Önlisans)": ["kontrol ve otomasyon"],
    "Elektrik (Önlisans)": ["elektrik"],
    "Elektronik Teknolojisi (Önlisans)": ["elektronik"],
    "Mekatronik Mühendisliği": ["mekatronik mühendis"],
    "Elektrik - Elektronik Mühendisliği": ["elektrik-elektronik mühendis", "elektrik elektronik mühendis", "elektrik mühendis", "elektronik mühendis"],
    "Kontrol ve Otomasyon Mühendisliği": ["kontrol ve otomasyon mühendis", "otomasyon mühendis"],
    "Makine Mühendisliği": ["makine mühendis", "makina mühendis"],
    "Bilgisayar Mühendisliği": ["bilgisayar mühendis"],
    "Endüstri Mühendisliği": ["endüstri mühendis"],
}


def il_ilce_bul(m):
    """Küçük harfli metinden il/ilçe tahmini."""
    il, ilce = "", ""
    for x in S.ILLER:
        if kelime_var(m, kucuk(x)):
            il = x
            break
    for i, ilceler in S.ILCELER.items():
        for x in ilceler:
            if kelime_var(m, kucuk(x)):
                return il or i, x
    return il, ilce


def uzmanlik_bul(m):
    alanlar = [a for a, kel in UZMANLIK_KELIMELERI.items() if any(kelime_var(m, k) for k in kel)]
    markalar = [x for x in S.ROBOT_MARKALARI if kelime_var(m, kucuk(x))]
    return alanlar, markalar


def ehliyet_var(m):
    return "ehliyet" in m or "sürücü belgesi" in m or bool(re.search(r"\bb\s*sınıfı", m))


def beceri_bul(m):
    return [b for b, kel in BECERILER.items() if any(kelime_var(m, k) for k in kel)]
