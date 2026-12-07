from datetime import datetime, timezone

from jobs.ciclu_colectare import in_fereastra, mod_automat, status_rulare


def t(z, h, m=0):   # 7 dec 2026 = luni; iarna: România = UTC+2
    return datetime(2026, 12, z, h, m, tzinfo=timezone.utc)


def test_un_singur_cron_din_doua_nimeresc_fereastra_iarna_si_vara():
    # iarnă (UTC+2): vineri 19:00 RO = 17:00 UTC; cealaltă oră (16:00 UTC = 18:00 RO) nu rulează
    assert mod_automat(t(11, 17)) == "vineri" and mod_automat(t(11, 16)) is None
    # sâmbătă 10:30 RO = 08:30 UTC; 07:30 UTC = 09:30 RO e prea devreme
    assert mod_automat(t(12, 8, 30)) == "weekend" and mod_automat(t(12, 7, 30)) is None
    # luni 09:00 RO = 07:00 UTC; 06:00 UTC = 08:00 RO e prea devreme
    assert mod_automat(t(7, 7)) == "luni" and mod_automat(t(7, 6)) is None
    # vară (UTC+3): luni 09:00 RO = 06:00 UTC; 07:00 UTC = 10:00 RO e prea târziu
    v = lambda h: datetime(2026, 7, 6, h, tzinfo=timezone.utc)
    assert mod_automat(v(6)) == "luni" and mod_automat(v(7)) is None


def test_miercuri_si_zi_gresita():
    assert mod_automat(t(9, 7)) == "miercuri"
    assert not in_fereastra("luni", t(8, 7))   # marți


def test_status():
    crit = {"superbet"}
    assert status_rulare({"superbet": True, "unibet": True}, crit) == "ok"
    assert status_rulare({"superbet": True, "unibet": False}, crit) == "partial"
    assert status_rulare({"superbet": False, "unibet": True}, crit) == "esuat"
