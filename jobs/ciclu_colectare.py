"""Colectarea programată a săptămânii (doar citire de pe site-uri publice → Supabase): `python -m jobs.ciclu_colectare vineri|weekend|luni|miercuri|auto`.

Aceleași momente ca înainte, dar cu o oră-două mai devreme, ca biletele (repo-ul privat) să găsească datele gata:
  vineri     19:00 ora României: program + cote (3 zile)           → biletele provizorii se fac la 20:00 (privat)
  weekend    10:30 sâmbătă/duminică: program + cote (1 zi)          → biletul final se face la 11:30 (privat)
  luni       09:00: rezultatele meciurilor terminate                → verificarea selecțiilor la 10:00 (privat)
  miercuri   09:00: rezultate + program și absențe (ține Supabase activ)
GitHub programează în UTC, ora României se schimbă (iarna UTC+2, vara UTC+3): workflow-ul are ambele ore, iar jobul
verifică ora României și iese dacă nu e momentul lui (`--forteaza` ocolește verificarea). Nu conține nicio logică de
model sau de bilet. Problemele tehnice merg în `alerts` (le vede doar adminul).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

RO = ZoneInfo("Europe/Bucharest")
# Ferestre de ora României (minute de la miezul nopții) în care un mod are voie să ruleze.
FERESTRE = {"vineri": (18 * 60 + 45, 19 * 60 + 45), "weekend": (10 * 60, 11 * 60),
            "luni": (8 * 60 + 45, 9 * 60 + 45), "miercuri": (8 * 60 + 45, 9 * 60 + 45)}
ZI_SAPT = {"vineri": (4,), "weekend": (5, 6), "luni": (0,), "miercuri": (2,)}  # Python: luni=0
CRITICE = {"vineri": {"superbet", "flashscore_program"}, "weekend": {"superbet", "flashscore_program"},
           "luni": {"flashscore_rezultate"}, "miercuri": {"flashscore_rezultate", "flashscore_program"}}
NUME = {"vineri": "colectare_vineri", "weekend": "colectare_weekend", "luni": "colectare_luni", "miercuri": "colectare_miercuri"}


# --- logică pură (testată) -----------------------------------------------------
def minute_ro(acum: datetime) -> int:
    l = acum.astimezone(RO)
    return l.hour * 60 + l.minute


def in_fereastra(mod: str, acum: datetime) -> bool:
    a, b = FERESTRE[mod]
    return acum.astimezone(RO).weekday() in ZI_SAPT[mod] and a <= minute_ro(acum) <= b


def mod_automat(acum: datetime) -> str | None:
    for mod in FERESTRE:
        if in_fereastra(mod, acum):
            return mod
    return None


def status_rulare(pasi: dict[str, bool], critice: set[str]) -> str:
    if all(pasi.values()):
        return "ok"
    return "esuat" if any(not ok for p, ok in pasi.items() if p in critice) else "partial"


# --- rulare pași -----------------------------------------------------------------
def ruleaza(modul: str, *args: str, timeout: int = 25 * 60) -> bool:
    print(f"\n=== python -m {modul} {' '.join(args)}", flush=True)
    try:
        return subprocess.run([sys.executable, "-m", modul, *args], timeout=timeout).returncode == 0
    except subprocess.TimeoutExpired:
        print(f"!!! {modul}: depășit {timeout // 60} min", flush=True)
        return False


def colecteaza(zile: int) -> dict[str, bool]:
    z = str(zile)
    return {"flashscore_program": ruleaza("jobs.flashscore_colectare", "program", "--zile", z),
            "superbet": ruleaza("jobs.superbet_colectare", "--zile", z),
            "pinnacle": ruleaza("jobs.pinnacle_colectare", "--zile", z),
            "unibet": ruleaza("jobs.unibet_colectare", "--zile", z),
            "netbet": ruleaza("jobs.netbet_colectare", "--zile", z)}


def pasi_mod(mod: str) -> dict[str, bool]:
    if mod == "vineri":
        return colecteaza(3)
    if mod == "weekend":
        return colecteaza(1)
    pasi = {"flashscore_rezultate": ruleaza("jobs.flashscore_colectare", "rezultate", "--durata-max", "40")}
    if mod == "miercuri":
        pasi["flashscore_program"] = ruleaza("jobs.flashscore_colectare", "program", "--zile", "5")
    return pasi


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mod", choices=[*FERESTRE, "auto"])
    ap.add_argument("--doar-ora", action="store_true", help="doar scrie în GITHUB_OUTPUT ce mod ar rula acum (pas rapid)")
    ap.add_argument("--forteaza", action="store_true", help="rulează chiar dacă nu e ora/ziua potrivită")
    a = ap.parse_args(argv)
    acum = datetime.now(timezone.utc)
    if a.mod == "auto":
        a.mod = mod_automat(acum) or ""
        if a.doar_ora:
            print(f"Mod pentru {acum.astimezone(RO):%a %H:%M} ora României: {a.mod or 'niciunul (ora/ziua nu se potrivește)'}")
            if os.environ.get("GITHUB_OUTPUT"):
                open(os.environ["GITHUB_OUTPUT"], "a").write(f"mod={a.mod}\n")
            return 0
        if not a.mod:
            print("Nu e momentul niciunui mod; ies.")
            return 0
    if not a.forteaza and not in_fereastra(a.mod, acum):
        print(f"Acum ({acum.astimezone(RO):%a %H:%M} ora României) nu e momentul pentru „{a.mod}”; ies (normal, din cauza orei de vară/iarnă).")
        return 0
    from db.store import SupabaseStore
    store = SupabaseStore()
    run_id = store.start_run(NUME[a.mod], {})
    try:
        pasi = pasi_mod(a.mod)
    except Exception as e:  # noqa: BLE001 - orice defect trebuie să ajungă la admin
        store.finish_run(run_id, "esuat", {"eroare": f"{type(e).__name__}: {e}"[:300]})
        store.alert(run_id, "eroare", f"Colectarea „{NUME[a.mod]}” s-a oprit cu eroare: {type(e).__name__}")
        raise
    status = status_rulare(pasi, CRITICE[a.mod])
    store.finish_run(run_id, status, {"pasi": pasi})
    for p, ok in pasi.items():
        if not ok:
            store.alert(run_id, "eroare" if p in CRITICE[a.mod] else "avertisment", f"Colectare {a.mod}: pasul „{p}” a eșuat.")
    print(f"\nRezultat „{NUME[a.mod]}”: {status} {pasi}", flush=True)
    return 1 if status == "esuat" else 0


if __name__ == "__main__":
    sys.exit(main())
