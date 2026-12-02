"""Onaylanan maddeleri kullanıcının KENDİ CV dosyasına, CV'nin görünümünü bozmadan ekler.

- Word (.docx): "Beceriler / Yetkinlikler…" bölümü varsa maddeler oraya, mevcut maddelerin biçimi
  kopyalanarak eklenir. Yoksa CV'deki bir başlığın biçimi kopyalanarak yeni bölüm açılır.
- PDF: Sayfalar değiştirilmez. Son sayfada yeterli boşluk varsa ekler oraya, CV'nin sol hizasına
  yazılır; yoksa aynı boyutta bir ek sayfa eklenir.
- Metin (.txt): sona eklenir.
"""
import io
import os
import re
from copy import deepcopy

BASLIK = "Ek Beceriler ve Bilgiler"
BOLUM_KELIMELERI = ("beceri", "yetenek", "yetkinlik", "skills", "teknik bilgi", "bilgisayar bilgi",
                    "uzmanlık alan", "yeterlilik", "competenc")
MADDE_ON_EKI = re.compile(r"^\s*([•\-–▪●◦■*✓➢►]\s*)")
FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")


def _buyuk(s):
    """Türkçe'ye uygun büyük harf (i -> İ)."""
    return (s or "").replace("i", "İ").replace("ı", "I").upper()


def _kucuk(s):
    return (s or "").replace("İ", "i").replace("I", "ı").lower()


# ---------------------------------------------------------------- Word
def _w(etiket):
    from docx.oxml.ns import qn
    return qn(etiket)


def _metin(p_el):
    return "".join(t.text or "" for t in p_el.iter(_w("w:t")))


def _baslik_mi(p_el):
    metin = _metin(p_el).strip()
    if not metin or len(metin) > 45:
        return False
    stil = p_el.find(f"{_w('w:pPr')}/{_w('w:pStyle')}")
    if stil is not None and re.match(r"(heading|başlık|baslik|title)", (stil.get(_w("w:val")) or "").lower()):
        return True
    if metin.isupper() and len(metin) >= 3:
        return True
    kosular = [r for r in p_el.iter(_w("w:r")) if "".join(t.text or "" for t in r.iter(_w("w:t"))).strip()]
    return bool(kosular) and all(r.find(f"{_w('w:rPr')}/{_w('w:b')}") is not None for r in kosular)


def _tum_paragraflar(doc):
    return list(doc.element.body.iter(_w("w:p")))


def _metni_ayarla(p_el, yeni):
    """Paragrafın ilk metin koşusunun biçimini koruyarak metnini değiştir."""
    for etiket in ("w:bookmarkStart", "w:bookmarkEnd", "w:hyperlink", "w:fldSimple"):
        for e in list(p_el.iter(_w(etiket))):
            e.getparent().remove(e)
    kosular = [r for r in p_el.findall(_w("w:r"))]
    ilk = next((r for r in kosular if r.find(_w("w:t")) is not None), kosular[0] if kosular else None)
    for r in kosular:
        if r is not ilk:
            p_el.remove(r)
    if ilk is None:
        from docx.oxml import OxmlElement
        ilk = OxmlElement("w:r")
        p_el.append(ilk)
    for cocuk in list(ilk):
        if cocuk.tag != _w("w:rPr"):
            ilk.remove(cocuk)
    from docx.oxml import OxmlElement
    t = OxmlElement("w:t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = yeni
    ilk.append(t)


def _klonla(sablon, metin):
    yeni = deepcopy(sablon)
    on_ek = MADDE_ON_EKI.match(_metin(sablon))
    _metni_ayarla(yeni, (on_ek.group(1) if on_ek else "") + metin)
    return yeni


def docx_ekle(veri, ekler):
    import docx
    doc = docx.Document(io.BytesIO(veri))
    paragraflar = _tum_paragraflar(doc)

    # 1) Mevcut beceri bölümünü bul
    for p in paragraflar:
        if _baslik_mi(p) and any(k in _kucuk(_metin(p)) for k in BOLUM_KELIMELERI):
            maddeler, s = [], p.getnext()
            while s is not None and s.tag == _w("w:p") and not _baslik_mi(s):
                if _metin(s).strip():
                    maddeler.append(s)
                s = s.getnext()
            if maddeler:
                sablon, ref = maddeler[-1], maddeler[-1]
            else:
                sablon = next((x for x in paragraflar if _metin(x).strip() and not _baslik_mi(x)), None)
                ref = p
            if sablon is not None:
                for e in ekler:
                    yeni = _klonla(sablon, e)
                    ref.addnext(yeni)
                    ref = yeni
                return _kaydet(doc)

    # 2) Bölüm yok: CV'nin kendi başlık ve madde biçimiyle yeni bölüm aç
    govde = doc.element.body
    # Başlık şablonu: ad-soyad satırı değil, gerçek bir bölüm başlığı (Eğitim, Deneyim…) tercih edilir
    bolum = ("eğitim", "deneyim", "iş ", "hakkımda", "iletişim", "sertifika", "referans", "kişisel", "projeler",
             "education", "experience", "dil", "hobi", "kurs")
    adaylar = [x for i, x in enumerate(paragraflar) if i > 0 and _baslik_mi(x)]
    baslik_sablon = next((x for x in adaylar if any(k in _kucuk(_metin(x)) + " " for k in bolum)), None)
    if baslik_sablon is None and adaylar:
        baslik_sablon = adaylar[0]
    madde_sablon = None
    for kosul in (lambda x: x.find(f"{_w('w:pPr')}/{_w('w:numPr')}") is not None and _metin(x).strip(),
                  lambda x: MADDE_ON_EKI.match(_metin(x))):
        madde_sablon = next((x for x in paragraflar if kosul(x)), None)
        if madde_sablon is not None:
            break
    if madde_sablon is None:
        madde_sablon = next((x for x in reversed(paragraflar) if _metin(x).strip() and not _baslik_mi(x)), None)
    yeniler = []
    if baslik_sablon is not None:
        yeniler.append(_klonla(baslik_sablon, _buyuk(BASLIK) if _metin(baslik_sablon).strip().isupper() else BASLIK))
    for e in ekler:
        yeniler.append(_klonla(madde_sablon, e) if madde_sablon is not None else None)
    if baslik_sablon is None or madde_sablon is None:  # biçim kopyalanacak paragraf yok: Word'ün kendi stilleri
        try:
            doc.add_heading(BASLIK, level=2)
        except KeyError:
            doc.add_paragraph().add_run(BASLIK).bold = True
        for e in ekler:
            try:
                doc.add_paragraph(e, style="List Bullet")
            except KeyError:
                doc.add_paragraph("• " + e)
        return _kaydet(doc)
    son = govde[-1]
    for el in yeniler:
        if son.tag == _w("w:sectPr"):
            son.addprevious(el)
        else:
            govde.append(el)
    return _kaydet(doc)


def _kaydet(doc):
    b = io.BytesIO()
    doc.save(b)
    return b.getvalue()


# ---------------------------------------------------------------- PDF
BOLUM_BASLIKLARI = ("eğitim", "deneyim", "beceri", "yetenek", "yetkinlik", "proje", "sertifika", "hakkımda",
                    "iletişim", "referans", "dil", "kurs", "education", "experience", "skills", "profil", "özet")


def _parcalar(sayfa):
    """Sayfadaki yazı parçaları: (metin, x, y, boyut, kalın_mı, renk)."""
    sonuc, renk = [], (0.0, 0.0, 0.0)

    def islem(op, args, cm, tm):
        nonlocal renk
        try:
            if op == b"rg" and len(args) == 3:
                renk = tuple(float(a) for a in args)
            elif op == b"g" and len(args) == 1:
                renk = (float(args[0]),) * 3
            elif op == b"k" and len(args) == 4:
                c_, m_, y_, k_ = (float(a) for a in args)
                renk = ((1 - c_) * (1 - k_), (1 - m_) * (1 - k_), (1 - y_) * (1 - k_))
        except (TypeError, ValueError):
            pass

    def yazi(text, cm, tm, fd, fs):
        if not (text or "").strip():
            return
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        olcek = abs(tm[3] * cm[3]) or 1
        ad = str((fd or {}).get("/BaseFont", "")) if hasattr(fd, "get") else ""
        sonuc.append((text.strip(), x, y, round(float(fs or 0) * olcek, 1), "bold" in ad.lower(), renk))

    try:
        sayfa.extract_text(visitor_operand_before=islem, visitor_text=yazi)
    except Exception:
        pass
    return sonuc


def _pdf_stil(okuyucu):
    """CV'nin bölüm başlığı ve madde biçimini PDF'ten tahmin et."""
    parcalar = [p for s in okuyucu.pages for p in _parcalar(s)]
    stil = {"bas_boyut": 11.5, "bas_renk": (0.12, 0.16, 0.22), "bas_buyuk": True, "bas_x": None,
            "govde_boyut": 10.0, "govde_renk": (0.2, 0.2, 0.2), "madde_x": None, "metin_x": None}
    if not parcalar:
        return stil
    boyutlar = {}
    for p in parcalar:
        boyutlar[p[3]] = boyutlar.get(p[3], 0) + len(p[0])
    govde = max(boyutlar, key=boyutlar.get)
    stil["govde_boyut"] = max(7.0, min(govde, 12.0))
    govde_renkleri = [p[5] for p in parcalar if p[3] == govde]
    if govde_renkleri:
        stil["govde_renk"] = max(set(govde_renkleri), key=govde_renkleri.count)
    basliklar = [p for p in parcalar if len(p[0]) <= 40 and (p[3] > govde + 0.5 or p[4])
                 and any(k in _kucuk(p[0]) for k in BOLUM_BASLIKLARI)]
    if basliklar:
        b = basliklar[-1]
        stil.update(bas_boyut=max(8.0, min(b[3], 16.0)), bas_renk=b[5], bas_buyuk=b[0].isupper(), bas_x=b[1])
    maddeler = [p for p in parcalar if MADDE_ON_EKI.match(p[0])]
    if maddeler:
        stil["madde_x"] = maddeler[-1][1]
        sonraki = [p for p in parcalar if abs(p[2] - maddeler[-1][2]) < 1 and p[1] > maddeler[-1][1] + 1]
        stil["metin_x"] = min((p[1] for p in sonraki), default=None)
    return stil


def _yazi_alani(sayfa):
    """Sayfadaki yazıların en alt y'si ve en sol x'i (PDF koordinatı)."""
    p = _parcalar(sayfa)
    if not p:
        return None, None
    return min(x[2] for x in p), min(x[1] for x in p)


def _fontlar():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if "CVNormal" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("CVNormal", os.path.join(FONT_DIR, "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("CVKalin", os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")))


def pdf_ekle(veri, ekler):
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.colors import Color
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    _fontlar()
    okuyucu = PdfReader(io.BytesIO(veri))
    stil = _pdf_stil(okuyucu)
    yazici = PdfWriter()
    for s in okuyucu.pages:
        yazici.add_page(s)
    son = yazici.pages[-1]
    gen, yuk = float(son.mediabox.width), float(son.mediabox.height)
    en_alt, en_sol = _yazi_alani(son)

    sol = stil["bas_x"] if stil["bas_x"] is not None else (en_sol if en_sol is not None else 56.0)
    sol = max(30.0, min(sol, gen * 0.3))
    madde_x = stil["madde_x"] if stil["madde_x"] is not None else sol + 4
    metin_x = stil["metin_x"] if stil["metin_x"] is not None else madde_x + 10
    gb, bb = stil["govde_boyut"], stil["bas_boyut"]
    satir_ara = gb * 1.45
    genislik = gen - metin_x - 44
    satirlar = [simpleSplit(e, "CVNormal", gb, genislik) or [""] for e in ekler]
    gereken = bb * 2.6 + sum(len(p) * satir_ara for p in satirlar)

    if en_alt is not None and en_alt - bb * 2 - gereken > 36:
        ust, yeni_sayfa = en_alt - bb * 2, False
    else:
        ust, yeni_sayfa = yuk - 60, True

    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=(gen, yuk))
    bas_renk, govde_renk = Color(*stil["bas_renk"]), Color(*stil["govde_renk"])
    c.setFillColor(bas_renk)
    c.setFont("CVKalin", bb)
    c.drawString(sol, ust, _buyuk(BASLIK) if stil["bas_buyuk"] else BASLIK)
    c.setStrokeColor(bas_renk)
    c.setLineWidth(0.7)
    c.line(sol, ust - bb * 0.45, gen - 44, ust - bb * 0.45)
    y = ust - bb * 0.45 - satir_ara - 2
    c.setFillColor(govde_renk)
    c.setFont("CVNormal", gb)
    for parca in satirlar:
        c.drawString(madde_x, y, "•")
        for satir in parca:
            c.drawString(metin_x, y, satir)
            y -= satir_ara
    c.save()
    katman = PdfReader(io.BytesIO(b.getvalue())).pages[0]
    if yeni_sayfa:
        yazici.add_blank_page(width=gen, height=yuk)
        yazici.pages[-1].merge_page(katman)
    else:
        son.merge_page(katman)
    cikti = io.BytesIO()
    yazici.write(cikti)
    return cikti.getvalue()


# ---------------------------------------------------------------- TXT
def txt_ekle(veri, ekler):
    for kod in ("utf-8", "cp1254", "latin-1"):
        try:
            metin = veri.decode(kod)
            break
        except UnicodeDecodeError:
            continue
    metin = metin.rstrip() + "\n\n" + BASLIK.upper() + "\n" + "\n".join("- " + e for e in ekler) + "\n"
    return metin.encode("utf-8")


TURLER = {
    ".docx": (docx_ekle, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".pdf": (pdf_ekle, "application/pdf"),
    ".txt": (txt_ekle, "text/plain"),
}


def ekle(veri, dosya_adi, ekler):
    """Dönüş: (yeni_dosya_baytları, uzantı, mime)."""
    uzanti = os.path.splitext((dosya_adi or "").lower())[1]
    if uzanti not in TURLER:
        raise ValueError("Desteklenmeyen dosya türü")
    fonk, mime = TURLER[uzanti]
    return fonk(veri, ekler), uzanti, mime
