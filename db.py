"""Veritabanı katmanı.

- DATABASE_URL ortam değişkeni varsa PostgreSQL (ör. Neon ücretsiz) kullanılır.
- Yoksa yerel SQLite dosyası (data/ilanlar.db) kullanılır.

İlan durumu (durum): 'bekliyor' (işletme gönderdi, onay bekliyor), 'yayinda', 'pasif'.
"""
import json
import os
import threading
import time
import sqlite3
from datetime import date, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DATA_DIR = os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data"))
SQLITE_PATH = os.path.join(DATA_DIR, "ilanlar.db")
TABLE = "isletme_ilanlari"
ILAN_SURE_GUN = int(os.environ.get("ILAN_SURE_GUN", "90"))  # son başvuru tarihi girilmeyen ilanın yayında kalma süresi

# (alan adı, liste mi?)
FIELDS = [
    ("firma", False), ("iletisim", False), ("baslik", False), ("calisma_turu", False),
    ("il", False), ("ilce", False), ("sektor", False), ("mezuniyet_alanlari", True),
    ("uzmanliklar", True), ("robot_markalari", True), ("min_deneyim", False),
    ("surucu_belgesi", False), ("ilan_detayi", False), ("basvuru", False), ("son_tarih", False),
    ("durum", False), ("instagram", False), ("askerlik_sarti", False),
]
NAMES = [f for f, _ in FIELDS]
DURUMLAR = ("bekliyor", "yayinda", "pasif")


def _is_pg():
    return DATABASE_URL.startswith(("postgres://", "postgresql://"))


def _connect():
    if _is_pg():
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(DATABASE_URL, row_factory=dict_row)
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _q(sql):
    return sql.replace("?", "%s") if _is_pg() else sql


_yerel = threading.local()


def _pg_baglanti(yeni=False):
    """Her iş parçacığı için açık tutulan Postgres bağlantısı. Her sorguda yeni bağlantı açmak
    (sunucu ile veritabanı farklı kıtalarda) sayfa başına saniyeler kaybettiriyordu."""
    import psycopg
    from psycopg.rows import dict_row
    conn = getattr(_yerel, "pg", None)
    if yeni or conn is None or conn.closed:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=15,
                               keepalives=1, keepalives_idle=30, keepalives_interval=10, keepalives_count=3)
        _yerel.pg = conn
    return conn


def _pg_calistir(conn, sql, params, fetch):
    try:
        with conn.cursor() as cur:
            cur.execute(_q(sql), params)
            if fetch == "all":
                result = [dict(r) for r in cur.fetchall()]
            elif fetch == "one":
                row = cur.fetchone()
                result = dict(row) if row else None
            else:
                result = None
        conn.commit()
        return result
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise


# Sık okunan, nadiren değişen sorgular için kısa ömürlü bellek önbelleği (tek sunucu işlemi var).
# Veritabanına her yazışta tamamen temizlenir; yine de en fazla ONBELLEK_SN saniye eski kalabilir.
ONBELLEK_SN = 60
_onbellek, _onbellek_kilit = {}, threading.Lock()


def _onbellekli(anahtar, uret):
    simdi = time.monotonic()
    with _onbellek_kilit:
        kayit = _onbellek.get(anahtar)
        if kayit and simdi - kayit[0] < ONBELLEK_SN:
            return kayit[1]
    deger = uret()
    with _onbellek_kilit:
        _onbellek[anahtar] = (simdi, deger)
    return deger


def _run(sql, params=(), fetch=None):
    if not sql.lstrip().upper().startswith(("SELECT", "INSERT INTO ISLEM_KAYITLARI", "DELETE FROM ISLEM_KAYITLARI")):
        with _onbellek_kilit:
            _onbellek.clear()
    if _is_pg():
        import psycopg
        try:
            return _pg_calistir(_pg_baglanti(), sql, params, fetch)
        except (psycopg.OperationalError, psycopg.InterfaceError):
            # Veritabanı boşta kalınca bağlantıyı kapatmış olabilir: yeniden bağlan, bir kez daha dene
            return _pg_calistir(_pg_baglanti(yeni=True), sql, params, fetch)
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(_q(sql), params)
        result = None
        if fetch == "all":
            result = [dict(r) for r in cur.fetchall()]
        elif fetch == "one":
            row = cur.fetchone()
            result = dict(row) if row else None
        conn.commit()
        return result
    finally:
        conn.close()


def init_db(seed_file=None):
    id_col = "SERIAL PRIMARY KEY" if _is_pg() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    cols = ",\n".join(
        f"{n} INTEGER DEFAULT 0" if n in ("min_deneyim", "surucu_belgesi", "askerlik_sarti") else f"{n} TEXT DEFAULT ''"
        for n in NAMES
    )
    _run(f"CREATE TABLE IF NOT EXISTS {TABLE} (id {id_col}, {cols}, olusturma TEXT DEFAULT '')")
    # Sonradan eklenen sütunları mevcut tabloya ekle (veri kaybı olmadan)
    if _is_pg():
        mevcut = {r["column_name"] for r in _run(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ?", (TABLE,), fetch="all")}
    else:
        mevcut = {r["name"] for r in _run(f"PRAGMA table_info({TABLE})", fetch="all")}
    if "sahip_id" not in mevcut:  # üye işverenin verdiği ilan (0 = okulun eklediği ilan)
        _run(f"ALTER TABLE {TABLE} ADD COLUMN sahip_id INTEGER DEFAULT 0")
    if "yayin_tarihi" not in mevcut:
        _run(f"ALTER TABLE {TABLE} ADD COLUMN yayin_tarihi TEXT DEFAULT ''")
    for n in NAMES:
        if n not in mevcut:
            tip = "INTEGER DEFAULT 0" if n in ("min_deneyim", "surucu_belgesi", "askerlik_sarti") else "TEXT DEFAULT ''"
            _run(f"ALTER TABLE {TABLE} ADD COLUMN {n} {tip}")
    # Basit anahtar-değer ayarları (Instagram anahtarı, son kontrol zamanı vb.)
    _run("CREATE TABLE IF NOT EXISTS ayarlar (anahtar TEXT PRIMARY KEY, deger TEXT DEFAULT '')")
    if seed_file and os.path.exists(seed_file):
        row = _run(f"SELECT COUNT(*) AS n FROM {TABLE}", fetch="one")
        if row and int(row["n"]) == 0:
            with open(seed_file, encoding="utf-8") as f:
                for ilan in json.load(f):
                    add_job(ilan)


def _to_list(v):
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [s.strip() for s in str(v or "").split("|") if s.strip()]


def _clean(data):
    """Form (MultiDict) veya dict'ten veritabanı satırı üret."""
    getlist = getattr(data, "getlist", None)
    out = {}
    for name, is_list in FIELDS:
        if is_list:
            vals = getlist(name) if getlist else data.get(name, [])
            out[name] = "|".join(_to_list(vals))
        elif name in ("min_deneyim",):
            try:
                out[name] = max(0, int(data.get(name) or 0))
            except ValueError:
                out[name] = 0
        elif name in ("surucu_belgesi", "askerlik_sarti"):
            out[name] = 1 if data.get(name) in (1, True, "1", "on", "evet") else 0
        else:
            out[name] = str(data.get(name) or "").strip()
    if out["durum"] not in DURUMLAR:
        out["durum"] = "bekliyor"
    return out


def _decode(row):
    if not row:
        return row
    for name, is_list in FIELDS:
        if is_list:
            row[name] = _to_list(row.get(name))
    return row


def add_job(data, durum=None, sahip_id=0):
    d = _clean(data)
    if durum:
        d["durum"] = durum
    cols = ", ".join(NAMES + ["olusturma", "yayin_tarihi", "sahip_id"])
    marks = ", ".join(["?"] * (len(NAMES) + 3))
    bugun = date.today().isoformat()
    _run(f"INSERT INTO {TABLE} ({cols}) VALUES ({marks})",
         [d[n] for n in NAMES] + [bugun, bugun if d["durum"] == "yayinda" else "", int(sahip_id or 0)])
    row = _run(f"SELECT MAX(id) AS id FROM {TABLE}", fetch="one")
    return row["id"] if row else None


def update_job(job_id, data):
    d = _clean(data)
    sets = ", ".join(f"{n} = ?" for n in NAMES)
    _run(f"UPDATE {TABLE} SET {sets} WHERE id = ?", [d[n] for n in NAMES] + [job_id])


def set_status(job_id, durum):
    if durum in DURUMLAR:
        _run(f"UPDATE {TABLE} SET durum = ? WHERE id = ?", (durum, job_id))
    if durum == "yayinda":  # onaylanınca ya da uzatılınca süre baştan başlar
        _run(f"UPDATE {TABLE} SET yayin_tarihi = ? WHERE id = ?", (date.today().isoformat(), job_id))


def delete_job(job_id):
    _run("DELETE FROM basvurular WHERE ilan_id = ?", (job_id,))
    _run(f"DELETE FROM {TABLE} WHERE id = ?", (job_id,))
    _run("DELETE FROM favoriler WHERE ilan_id = ?", (job_id,))


def get_job(job_id):
    return _decode(_run(f"SELECT * FROM {TABLE} WHERE id = ?", (job_id,), fetch="one"))


def kalan_gun(job):
    """İlanın yayında kalacağı gün sayısı (negatifse süresi dolmuş); tarih okunamazsa None."""
    try:
        if job.get("son_tarih"):
            bitis = date.fromisoformat(job["son_tarih"])
        else:
            bitis = date.fromisoformat(job.get("yayin_tarihi") or job.get("olusturma") or "") + timedelta(days=ILAN_SURE_GUN)
    except ValueError:
        return None
    return (bitis - date.today()).days


def list_jobs(only_published=True):
    sql = f"SELECT * FROM {TABLE}"
    if only_published:
        sql += " WHERE durum = 'yayinda'"
    sql += " ORDER BY id DESC"
    jobs = [dict(j) for j in _onbellekli(("ilanlar", sql), lambda: [_decode(j) for j in _run(sql, fetch="all")])]
    if only_published:
        jobs = [j for j in jobs if (kalan_gun(j) or 0) >= 0]
    return jobs


def get_setting(key, default=""):
    row = _onbellekli(("ayar", key), lambda: _run("SELECT deger FROM ayarlar WHERE anahtar = ?", (key,), fetch="one"))
    return row["deger"] if row else default


def set_setting(key, value):
    _run("INSERT INTO ayarlar (anahtar, deger) VALUES (?, ?) "
         "ON CONFLICT (anahtar) DO UPDATE SET deger = excluded.deger", (key, str(value)))


def instagram_links():
    """Sistemde kayıtlı (silinmiş olsa bile görülmüş) Instagram gönderi linkleri."""
    rows = _run(f"SELECT instagram FROM {TABLE} WHERE instagram <> ''", fetch="all")
    links = {r["instagram"] for r in rows}
    links |= {x for x in get_setting("ig_gorulen").split("|") if x}
    return links


def export_jobs():
    return [{n: j.get(n) for n in NAMES} for j in list_jobs(only_published=False)]


# ================================================================ üyelik ve başvurular
KULLANICI_ALANLARI = ("eposta", "tur", "ad", "telefon", "firma", "onay", "olusturma", "cv_adi", "cv_tarih", "bildirim")


def init_uyelik():
    id_col = "SERIAL PRIMARY KEY" if _is_pg() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    _run(f"""CREATE TABLE IF NOT EXISTS kullanicilar (id {id_col}, eposta TEXT UNIQUE NOT NULL, tur TEXT NOT NULL,
             ad TEXT DEFAULT '', telefon TEXT DEFAULT '', firma TEXT DEFAULT '', onay TEXT DEFAULT 'onayli',
             olusturma TEXT DEFAULT '', cv_adi TEXT DEFAULT '', cv_veri TEXT DEFAULT '', cv_tarih TEXT DEFAULT '')""")
    _run(f"""CREATE TABLE IF NOT EXISTS basvurular (id {id_col}, ilan_id INTEGER NOT NULL, kullanici_id INTEGER NOT NULL,
             tarih TEXT DEFAULT '', durum TEXT DEFAULT 'yeni', UNIQUE (ilan_id, kullanici_id))""")
    _run(f"""CREATE TABLE IF NOT EXISTS favoriler (id {id_col}, ilan_id INTEGER NOT NULL, kullanici_id INTEGER NOT NULL,
             tarih TEXT DEFAULT '', UNIQUE (ilan_id, kullanici_id))""")
    _run(f"""CREATE TABLE IF NOT EXISTS ilan_bildirimleri (id {id_col}, ilan_id INTEGER NOT NULL, kullanici_id INTEGER NOT NULL,
             tarih TEXT DEFAULT '', puan INTEGER DEFAULT 0, UNIQUE (ilan_id, kullanici_id))""")
    if _is_pg():
        mevcut = {r["column_name"] for r in _run(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'kullanicilar'", fetch="all")}
    else:
        mevcut = {r["name"] for r in _run("PRAGMA table_info(kullanicilar)", fetch="all")}
    if "bildirim" not in mevcut:  # uygun yeni ilan e-postası (yalnız kişi açarsa: 1)
        _run("ALTER TABLE kullanicilar ADD COLUMN bildirim INTEGER DEFAULT 0")


def _kullanici(row):
    if row:
        row["cv_var"] = bool(row.pop("cv_veri", "") or row.get("cv_adi"))
    return row


def kullanici_bul(eposta=None, kid=None):
    alanlar = "id, " + ", ".join(KULLANICI_ALANLARI)
    if kid is not None:
        return _kullanici(_run(f"SELECT {alanlar} FROM kullanicilar WHERE id = ?", (kid,), fetch="one"))
    return _kullanici(_run(f"SELECT {alanlar} FROM kullanicilar WHERE eposta = ?", (eposta,), fetch="one"))


def kullanici_ekle(eposta, tur, ad, telefon, firma=""):
    onay = "bekliyor" if tur == "isveren" else "onayli"
    _run("INSERT INTO kullanicilar (eposta, tur, ad, telefon, firma, onay, olusturma) VALUES (?, ?, ?, ?, ?, ?, ?)",
         (eposta, tur, ad, telefon, firma, onay, date.today().isoformat()))
    return kullanici_bul(eposta=eposta)


def kullanici_guncelle(kid, ad, telefon, firma=None):
    if firma is None:
        _run("UPDATE kullanicilar SET ad = ?, telefon = ? WHERE id = ?", (ad, telefon, kid))
    else:
        _run("UPDATE kullanicilar SET ad = ?, telefon = ?, firma = ? WHERE id = ?", (ad, telefon, firma, kid))


def kullanici_tur(kid, tur):
    _run("UPDATE kullanicilar SET tur = ?, onay = 'onayli' WHERE id = ?", (tur, kid))


def kullanici_onay(kid, onay):
    _run("UPDATE kullanicilar SET onay = ? WHERE id = ? AND tur = 'isveren'", (onay, kid))


def kullanici_sil(kid):
    """Hesap ve bağlı veriler (favoriler, bildirim kayıtları dahil): başvurular silinir; işverenin ilanları yayından kalkar (sahipsiz kalır)."""
    _run("DELETE FROM basvurular WHERE kullanici_id = ?", (kid,))
    ilanlar = _run(f"SELECT id FROM {TABLE} WHERE sahip_id = ?", (kid,), fetch="all")
    for i in ilanlar:
        _run("DELETE FROM basvurular WHERE ilan_id = ?", (i["id"],))
    _run(f"UPDATE {TABLE} SET durum = 'pasif', sahip_id = 0 WHERE sahip_id = ?", (kid,))
    _run("DELETE FROM kullanicilar WHERE id = ?", (kid,))
    _run("DELETE FROM favoriler WHERE kullanici_id = ?", (kid,))
    _run("DELETE FROM ilan_bildirimleri WHERE kullanici_id = ?", (kid,))


def kullanicilar(tur=None):
    alanlar = "id, " + ", ".join(KULLANICI_ALANLARI)
    sql = f"SELECT {alanlar} FROM kullanicilar" + (" WHERE tur = ?" if tur else "") + " ORDER BY id DESC"
    return [_kullanici(r) for r in _run(sql, (tur,) if tur else (), fetch="all")]


def cv_kaydet(kid, dosya_adi, veri_b64):
    _run("UPDATE kullanicilar SET cv_adi = ?, cv_veri = ?, cv_tarih = ? WHERE id = ?",
         (dosya_adi, veri_b64, date.today().isoformat(), kid))


def cv_getir(kid):
    return _run("SELECT cv_adi, cv_veri FROM kullanicilar WHERE id = ?", (kid,), fetch="one")


def ilan_sahibi_ata(ilan_id, kid):
    _run(f"UPDATE {TABLE} SET sahip_id = ? WHERE id = ?", (int(kid or 0), ilan_id))


def sahip_ilanlari(kid):
    jobs = [_decode(j) for j in _run(f"SELECT * FROM {TABLE} WHERE sahip_id = ? ORDER BY id DESC", (kid,), fetch="all")]
    sayilar = {r["ilan_id"]: int(r["n"]) for r in _run(
        f"SELECT b.ilan_id, COUNT(*) AS n FROM basvurular b JOIN {TABLE} i ON i.id = b.ilan_id "
        "WHERE i.sahip_id = ? GROUP BY b.ilan_id", (kid,), fetch="all")}
    for j in jobs:
        j["basvuru_sayisi"] = sayilar.get(j["id"], 0)
        j["kalan"] = kalan_gun(j)
    return jobs


def basvur(ilan_id, kid):
    """Yeni başvuruysa True, daha önce başvurulmuşsa False."""
    if _run("SELECT id FROM basvurular WHERE ilan_id = ? AND kullanici_id = ?", (ilan_id, kid), fetch="one"):
        return False
    _run("INSERT INTO basvurular (ilan_id, kullanici_id, tarih) VALUES (?, ?, ?)", (ilan_id, kid, date.today().isoformat()))
    return True


def basvuru_geri_al(ilan_id, kid):
    _run("DELETE FROM basvurular WHERE ilan_id = ? AND kullanici_id = ?", (ilan_id, kid))


def basvurularim(kid):
    return _run(f"SELECT b.ilan_id, b.tarih, b.durum, i.baslik, i.firma, i.il, i.ilce, i.durum AS ilan_durum "
                f"FROM basvurular b LEFT JOIN {TABLE} i ON i.id = b.ilan_id WHERE b.kullanici_id = ? ORDER BY b.id DESC",
                (kid,), fetch="all")


def basvurulan_ilanlar(kid):
    return {r["ilan_id"] for r in _run("SELECT ilan_id FROM basvurular WHERE kullanici_id = ?", (kid,), fetch="all")}


def ilan_basvurulari(ilan_id):
    return _run("SELECT b.id, b.tarih, b.durum, k.id AS kid, k.ad, k.telefon, k.eposta, k.cv_adi "
                "FROM basvurular b JOIN kullanicilar k ON k.id = b.kullanici_id WHERE b.ilan_id = ? ORDER BY b.id DESC",
                (ilan_id,), fetch="all")


def basvuru_durum(ilan_id, kid, durum):
    _run("UPDATE basvurular SET durum = ? WHERE ilan_id = ? AND kullanici_id = ?", (durum, ilan_id, kid))


def isveren_gorebilir_mi(isveren_id, aday_id):
    """İşveren bu adayın CV'sini görebilir mi? (aday, işverenin bir ilanına başvurmuşsa)"""
    return bool(_run(f"SELECT b.id FROM basvurular b JOIN {TABLE} i ON i.id = b.ilan_id "
                     "WHERE i.sahip_id = ? AND b.kullanici_id = ?", (isveren_id, aday_id), fetch="one"))


def tum_basvurular():
    """Yönetim paneli: bütün başvurular (yeni önce)."""
    return _run(f"SELECT b.ilan_id, b.tarih, b.durum, k.id AS kid, k.ad, k.telefon, k.eposta, k.cv_adi, "
                f"i.baslik, i.firma, i.il, i.durum AS ilan_durum FROM basvurular b "
                f"JOIN kullanicilar k ON k.id = b.kullanici_id LEFT JOIN {TABLE} i ON i.id = b.ilan_id ORDER BY b.id DESC",
                fetch="all")


# ================================================================ tam yedek ve doluluk
def tam_yedek():
    """İlanlar, üyeler (CV'leriyle) ve başvurular."""
    ilanlar = _run(f"SELECT * FROM {TABLE} ORDER BY id", fetch="all")
    return {"surum": 2, "tarih": date.today().isoformat(), "ilanlar": ilanlar,
            "kullanicilar": _run("SELECT * FROM kullanicilar ORDER BY id", fetch="all"),
            "basvurular": _run("SELECT * FROM basvurular ORDER BY id", fetch="all")}


def tam_yedek_yukle(veri):
    """Tam yedeği geri yükler; zaten olan üye (e-posta) ve ilanlar (başlık+firma+tarih) tekrar eklenmez.
    Dönüş: (ilan, üye, başvuru) eklenen sayıları."""
    uye_no, ilan_no, sayilar = {}, {}, [0, 0, 0]
    for k in veri.get("kullanicilar", []):
        var = kullanici_bul(eposta=k["eposta"])
        if not var:
            _run("INSERT INTO kullanicilar (eposta, tur, ad, telefon, firma, onay, olusturma, cv_adi, cv_veri, cv_tarih) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 tuple(k.get(a, "") or "" for a in ("eposta", "tur", "ad", "telefon", "firma", "onay", "olusturma",
                                                     "cv_adi", "cv_veri", "cv_tarih")))
            var = kullanici_bul(eposta=k["eposta"])
            sayilar[1] += 1
        uye_no[k["id"]] = var["id"]
    mevcut = {(j["baslik"], j["firma"], j.get("olusturma")): j["id"] for j in
              _run(f"SELECT id, baslik, firma, olusturma FROM {TABLE}", fetch="all")}
    for j in veri.get("ilanlar", []):
        anahtar = (j.get("baslik"), j.get("firma"), j.get("olusturma"))
        if anahtar in mevcut:
            ilan_no[j["id"]] = mevcut[anahtar]
            continue
        yeni = add_job(_decode(dict(j)), durum=j.get("durum"), sahip_id=uye_no.get(j.get("sahip_id") or 0, 0))
        _run(f"UPDATE {TABLE} SET olusturma = ?, yayin_tarihi = ? WHERE id = ?",
             (j.get("olusturma", ""), j.get("yayin_tarihi", ""), yeni))
        ilan_no[j["id"]] = yeni
        sayilar[0] += 1
    for b in veri.get("basvurular", []):
        i, k = ilan_no.get(b["ilan_id"]), uye_no.get(b["kullanici_id"])
        if i and k and basvur(i, k):
            _run("UPDATE basvurular SET tarih = ?, durum = ? WHERE ilan_id = ? AND kullanici_id = ?",
                 (b.get("tarih", ""), b.get("durum", "yeni"), i, k))
            sayilar[2] += 1
    return tuple(sayilar)


def doluluk():
    """Veritabanı boyutu (MB) ve kayıtlı CV sayısı / boyutu."""
    cv = _run("SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(cv_veri)), 0) AS boyut FROM kullanicilar WHERE cv_veri <> ''", fetch="one")
    if _is_pg():
        toplam = int(_run("SELECT pg_database_size(current_database()) AS b", fetch="one")["b"])
    else:
        toplam = os.path.getsize(SQLITE_PATH) if os.path.exists(SQLITE_PATH) else 0
    return {"mb": round(toplam / 1048576, 1), "cv_sayi": int(cv["n"]), "cv_mb": round(int(cv["boyut"]) * 3 / 4 / 1048576, 1)}


# ================================================================ işlem kayıtları (kim, ne zaman, neye baktı / ne yaptı)
KAYIT_SAKLAMA_GUN = 730  # 2 yıl


def init_kayitlar():
    id_col = "SERIAL PRIMARY KEY" if _is_pg() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    _run(f"CREATE TABLE IF NOT EXISTS islem_kayitlari (id {id_col}, zaman TEXT NOT NULL, kim TEXT DEFAULT '', "
         "islem TEXT DEFAULT '', hedef TEXT DEFAULT '', ip TEXT DEFAULT '')")


def islem_kaydet(kim, islem, hedef="", ip=""):
    from datetime import datetime, timezone
    simdi = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    _run("INSERT INTO islem_kayitlari (zaman, kim, islem, hedef, ip) VALUES (?, ?, ?, ?, ?)",
         (simdi, kim[:200], islem[:200], hedef[:300], ip[:64]))
    if secrets_randbelow(200) == 0:  # ara sıra 2 yıldan eski kayıtları sil
        sinir = (date.today() - timedelta(days=KAYIT_SAKLAMA_GUN)).isoformat()
        _run("DELETE FROM islem_kayitlari WHERE zaman < ?", (sinir,))


def secrets_randbelow(n):
    import secrets
    return secrets.randbelow(n)


def islem_kayitlari(kim="", ara="", limit=500):
    sql, p = "SELECT * FROM islem_kayitlari WHERE 1=1", []
    if kim:
        sql += " AND kim = ?"
        p.append(kim)
    if ara:
        sql += " AND (LOWER(islem) LIKE ? OR LOWER(hedef) LIKE ?)"
        p += [f"%{ara.lower()}%"] * 2
    return _run(sql + f" ORDER BY id DESC LIMIT {int(limit)}", tuple(p), fetch="all")


def kayit_kisileri():
    return [r["kim"] for r in _run("SELECT kim, MAX(id) AS son FROM islem_kayitlari GROUP BY kim ORDER BY son DESC", fetch="all")]


# ================================================================ favoriler ve yeni ilan bildirimleri
def favori_degistir(kid, ilan_id):
    """İlan favorilerdeyse çıkarır, değilse ekler. Dönüş: şimdi favoride mi."""
    if _run("SELECT id FROM favoriler WHERE kullanici_id = ? AND ilan_id = ?", (kid, ilan_id), fetch="one"):
        _run("DELETE FROM favoriler WHERE kullanici_id = ? AND ilan_id = ?", (kid, ilan_id))
        return False
    _run("INSERT INTO favoriler (ilan_id, kullanici_id, tarih) VALUES (?, ?, ?)", (ilan_id, kid, date.today().isoformat()))
    return True


def favori_idleri(kid):
    return {r["ilan_id"] for r in _run("SELECT ilan_id FROM favoriler WHERE kullanici_id = ?", (kid,), fetch="all")}


def favorilerim(kid):
    return _run(f"SELECT f.ilan_id, f.tarih, i.baslik, i.firma, i.il, i.ilce, i.durum AS ilan_durum "
                f"FROM favoriler f LEFT JOIN {TABLE} i ON i.id = f.ilan_id WHERE f.kullanici_id = ? ORDER BY f.id DESC",
                (kid,), fetch="all")


def bildirim_ayarla(kid, acik):
    _run("UPDATE kullanicilar SET bildirim = ? WHERE id = ?", (1 if acik else 0, kid))


def bildirim_isteyenler():
    """Yeni ilan bildirimi açık ve CV'si olan iş arayanlar (CV'leriyle)."""
    return _run("SELECT id, eposta, ad, cv_adi, cv_veri FROM kullanicilar "
                "WHERE tur = 'isarayan' AND bildirim = 1 AND cv_veri <> ''", fetch="all")


def bildirim_kaydet(ilan_id, kid, puan):
    """Bu ilan için bu kişiye daha önce bildirim gitmediyse kaydeder ve True döner."""
    if _run("SELECT id FROM ilan_bildirimleri WHERE ilan_id = ? AND kullanici_id = ?", (ilan_id, kid), fetch="one"):
        return False
    _run("INSERT INTO ilan_bildirimleri (ilan_id, kullanici_id, tarih, puan) VALUES (?, ?, ?, ?)",
         (ilan_id, kid, date.today().isoformat(), int(puan)))
    return True


def bugun_bildirim_sayisi():
    return int(_run("SELECT COUNT(*) AS n FROM ilan_bildirimleri WHERE tarih = ?", (date.today().isoformat(),), fetch="one")["n"])
