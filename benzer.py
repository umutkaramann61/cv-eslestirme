"""Aynı ilanın iki kez eklenmesini yakalar: aynı firma + benzer başlık (+ aynı il)."""
import re

import anahtar

_EK = re.compile(r"\b(a\.?\s?ş|ltd|şti|san|sanayi|tic|ticaret|limited|şirketi|anonim|ve|ltd\.?şti)\b\.?")
_DOLGU = {"acil", "aranıyor", "yeni", "alınacaktır", "alınacak", "aranmaktadır", "ilanı", "ilan", "eleman", "personel", "için", "ve", "-"}


def _firma(s):
    s = _EK.sub(" ", anahtar.kucuk(s))
    return " ".join(re.findall(r"[a-zçğıöşü0-9]+", s))


def _kelimeler(s):
    return {k for k in re.findall(r"[a-zçğıöşü0-9]+", anahtar.kucuk(s)) if k not in _DOLGU and len(k) > 1}


def benzer_mi(a, b):
    if not a.get("baslik") or not b.get("baslik"):
        return False
    fa, fb = _firma(a.get("firma", "")), _firma(b.get("firma", ""))
    if not fa or not fb or not (fa == fb or fa in fb or fb in fa):
        return False
    if a.get("il") and b.get("il") and a["il"] != b["il"]:
        return False
    ka, kb = _kelimeler(a["baslik"]), _kelimeler(b["baslik"])
    if not ka or not kb:
        return False
    return len(ka & kb) / len(ka | kb) >= 0.75


def benzerleri_isaretle(ilanlar):
    """Her ilana, benzediği diğer ilanların id listesini 'benzer' olarak ekler (yayından kalkmışlar dahil)."""
    for j in ilanlar:
        j["benzer"] = []
    for i, a in enumerate(ilanlar):
        for b in ilanlar[i + 1:]:
            if benzer_mi(a, b):
                a["benzer"].append(b["id"])
                b["benzer"].append(a["id"])
    return ilanlar


def benzer_bul(yeni, ilanlar):
    return [j for j in ilanlar if j.get("id") != yeni.get("id") and benzer_mi(yeni, j)]
