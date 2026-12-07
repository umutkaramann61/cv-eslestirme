"""Veritabanı katmanı.

- DATABASE_URL ortam değişkeni varsa PostgreSQL (ör. Neon ücretsiz) kullanılır.
- Yoksa yerel SQLite dosyası (data/ilanlar.db) kullanılır.

İlan durumu (durum): 'bekliyor' (işletme gönderdi, onay bekliyor), 'yayinda', 'pasif'.
"""
import json
import os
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


def _run(sql, params=(), fetch=None):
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


def add_job(data, durum=None):
    d = _clean(data)
    if durum:
        d["durum"] = durum
    cols = ", ".join(NAMES + ["olusturma", "yayin_tarihi"])
    marks = ", ".join(["?"] * (len(NAMES) + 2))
    bugun = date.today().isoformat()
    _run(f"INSERT INTO {TABLE} ({cols}) VALUES ({marks})",
         [d[n] for n in NAMES] + [bugun, bugun if d["durum"] == "yayinda" else ""])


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
    _run(f"DELETE FROM {TABLE} WHERE id = ?", (job_id,))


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
    jobs = [_decode(j) for j in _run(sql, fetch="all")]
    if only_published:
        jobs = [j for j in jobs if (kalan_gun(j) or 0) >= 0]
    return jobs


def get_setting(key, default=""):
    row = _run("SELECT deger FROM ayarlar WHERE anahtar = ?", (key,), fetch="one")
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
