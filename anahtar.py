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
UZMANLIK_KELIMELERI = {
    "PLC Programlama": ["plc", "tia portal", "step 7", "step7", "s7-1200", "s7-1500", "s7-300", "siemens", "codesys", "omron", "mitsubishi plc"],
    "HMI Programlama": ["hmi", "operatör paneli", "wincc", "dokunmatik panel"],
    "SCADA Programlama": ["scada"],
    "Mekanik Tasarım": ["mekanik tasarım", "solidworks", "autocad", "catia", "inventor", "teknik resim", "3d modelleme"],
    "Robot Programlama": ["robot", "kuka", "fanuc", "abb", "yaskawa"],
    "Gömülü Sistem PCB Tasarım": ["gömülü", "pcb", "embedded", "mikrodenetleyici", "arduino", "stm32", "altium", "proteus"],
    "Pano Tasarımı": ["pano tasarım", "eplan"],
    "Proje Mühendisliği": ["proje mühendis"],
    "Satış Mühendisliği": ["satış mühendis"],
    "Bakım Mühendisliği": ["bakım", "arıza", "maintenance"],
    "Pano Montajı": ["pano montaj", "kablaj", "pano kablo"],
    "Kalite Birimi": ["kalite kontrol", "kalite güvence", "kalite birim", "kalite departman", "cmm", "iso 9001", "ölçüm teknisyen"],
    "Talaşlı İmalat (CNC)": ["cnc", "talaşlı", "torna", "freze", "işleme merkezi"],
    "Makina Montaj": ["makine montaj", "makina montaj", "mekanik montaj"],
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
