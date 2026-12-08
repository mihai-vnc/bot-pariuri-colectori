"""Câmpuri extinse din Flashscore pentru fiecare meci terminat (7 dec 2026): evenimente (goluri, cartonașe,
schimbări), formații cu note și indisponibili, formații tactice, stadion și spectatori, cote de referință,
statistici pe prima repriză.

Pur și simplu citește aceleași pagini publice ca `collectors/flashscore.py`. Funcțiile `parse_*` sunt pure
(testate pe text real); `citeste_extins` deschide paginile cu `FlashscoreBrowser`.
"""
from __future__ import annotations

import re

from collectors.flashscore import SEL, JS_STATS, page_url, parse_stats

PATH_REPRIZA1 = "sumar/statistici/repriza-1/"
PATH_GOLURI = "cote/peste-sub/"
PATH_JUCATORI = "sumar/statistici-jucator/"

# --- JavaScript: extrage datele brute din pagină (fără interpretare) ---------------------------------
JS_EVENTE = """() => [...document.querySelectorAll('ol.smv__period-list')].flatMap(ol =>
  [...ol.querySelectorAll('li.smv__participantRow')].map(li => {
    const ic = li.querySelector('[data-icon]');
    const hs = li.querySelector('.smv__incidentHomeScore'), as = li.querySelector('.smv__incidentAwayScore');
    const tb = li.querySelector('.smv__timeBox');
    return {period: ol.getAttribute('aria-label'),
            side: li.classList.contains('smv__homeParticipant') ? 'home' : 'away',
            minute: tb ? tb.innerText.trim() : null,
            icon: ic ? ic.getAttribute('data-icon') : null,
            score: (hs || as) ? ((hs || as).innerText.trim()) : null,
            lines: li.innerText.split('\\n').map(s => s.trim()).filter(Boolean)};
  }))"""

JS_INFO = """() => ({
  odds: [...document.querySelectorAll('[data-testid=wcl-oddsValue]')].map(e => e.innerText.trim()),
  info: (document.querySelector('[data-testid=wcl-summaryMatchInformation]') || {}).innerText || null})"""

JS_FORMATII = """() => ({
  groups: [...document.querySelectorAll('[data-testid=wcl-lineupsGroup]')].map(g => {
    const t = g.querySelector('[data-testid=wcl-headerSection-text]');
    return {title: t ? t.innerText.trim() : null,
            items: [...g.querySelectorAll('[data-testid^=wcl-lineupsParticipant]')].map(p => ({
              kind: p.getAttribute('data-testid'),
              name: (p.querySelector('a[href*="/jucator/"]') || {}).innerText || null,
              lines: p.innerText.split('\\n').map(s => s.trim()).filter(Boolean)}))};
  }),
  pitch: [...document.querySelectorAll('[data-testid=wcl-participantPitch]')].map(p =>
    p.innerText.split('\\n').map(s => s.trim()).filter(Boolean)),
  text: document.body.innerText})"""

JS_COTE = """() => ({
  odds: [...document.querySelectorAll('[data-testid=wcl-oddsValue]')].map(e => e.innerText.trim()),
  text: document.body.innerText.split('Cotele afișate')[0]})"""


# --- evenimente ---------------------------------------------------------------------------------------
def _minut(txt: str | None) -> tuple[int | None, int | None]:
    m = re.match(r"\s*(\d+)(?:\s*\+\s*(\d+))?", txt or "")
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2)) if m.group(2) else None


def tip_eveniment(icon: str | None) -> str:
    i = (icon or "").lower()
    if "goal" in i:
        return "gol"
    if "yellow" in i and "red" in i:
        return "galben_al_doilea"
    if "yellow" in i:
        return "galben"
    if "red" in i:
        return "rosu"
    if "subst" in i:
        return "schimbare"
    if "var" in i:
        return "var"
    if "penalty" in i:
        return "penalty"
    return "altele"


def _perioada(label: str | None) -> str | None:
    l = (label or "").lower()
    if "1" in l and "repriza" in l:
        return "r1"
    if "2" in l and "repriza" in l:
        return "r2"
    if "prelungir" in l:
        return "prelungiri"
    if "penalt" in l or "lovituri" in l:
        return "penalty"
    return l or None


def parse_evenimente(items: list[dict]) -> list[dict]:
    """Rânduri pentru `match_events` din ce întoarce JS_EVENTE."""
    out = []
    for seq, it in enumerate(items):
        minute, extra = _minut(it.get("minute"))
        lines = [l for l in it.get("lines") or []
                 if l != it.get("minute") and not re.fullmatch(r"\d+\s*-\s*\d+", l) and not re.fullmatch(r"\d+'", l)]
        score_h = score_a = None
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", (it.get("score") or "").strip())
        if m:
            score_h, score_a = int(m.group(1)), int(m.group(2))
        typ = tip_eveniment(it.get("icon"))
        player = lines[0] if lines else None
        rest = [re.sub(r"^\((.*)\)$", r"\1", l) for l in lines[1:]]
        detail = " | ".join(rest) or None
        if typ == "schimbare" and len(lines) >= 2:
            detail = f"ieșit: {lines[1]}"
        out.append({"seq": seq, "period": _perioada(it.get("period")), "minute": minute, "minute_extra": extra,
                    "side": it.get("side"), "event_type": typ, "icon": it.get("icon"), "player": player,
                    "detail": detail, "score_home": score_h, "score_away": score_a})
    return out


# --- stadion, spectatori, cote 1X2 ---------------------------------------------------------------------
def parse_info(info_text: str | None) -> dict:
    """'STADION:\\nAmex Stadium\\n (Brighton)\\nCAPACITATE:\\n31 876\\nSPECTATORI:\\n31 729' -> stadion și spectatori."""
    out = {"stadium": None, "attendance": None}
    if not info_text:
        return out
    m = re.search(r"stadion:\s*\n?\s*([^\n]+)", info_text, re.I)
    if m:
        out["stadium"] = m.group(1).strip() or None
    m = re.search(r"spectatori:\s*\n?\s*([\d\s.]+)", info_text, re.I)
    if m:
        digits = re.sub(r"\D", "", m.group(1))
        out["attendance"] = int(digits) if digits else None
    return out


def _pret(s: str) -> float | None:
    try:
        v = float(s.replace(",", "."))
    except ValueError:
        return None
    return v if v > 1 else None


def parse_cote_1x2(valori: list[str]) -> list[dict]:
    """Primele 3 valori ale blocului de cote din sumar = 1, X, 2."""
    p = [_pret(v) for v in valori[:3]]
    if len(p) < 3 or any(x is None for x in p):
        return []
    return [{"market": "1x2", "line": 0, "outcome": o, "price": x} for o, x in zip(("1", "X", "2"), p)]


# --- formații -----------------------------------------------------------------------------------------
_ROLURI = (("titular", "titular"), ("rezerv", "rezerva"), ("înlocui", "inlocuit"), ("inlocui", "inlocuit"),
           ("indisponibil", "indisponibil"), ("nu joacă", "indisponibil"), ("improbabil", "indisponibil"),
           ("incert", "indisponibil"))
_FORMATIE = re.compile(r"^\d(?:\s*-\s*\d){1,4}$")
_NOTA = re.compile(r"^(?:10|\d)\.\d$")


def _rol(title: str | None) -> str | None:
    t = (title or "").strip().lower()
    for cheie, rol in _ROLURI:
        if cheie in t:
            return rol
    return None  # antrenori etc.


def _pune(randuri: dict, r: dict) -> None:
    """Adaugă un rând; dacă jucătorul e deja acolo (același rol), completează doar câmpurile goale."""
    k = (r["is_home"], r["role"], r["player_name"])
    if k not in randuri:
        randuri[k] = r
        return
    for c, v in r.items():
        if randuri[k].get(c) in (None, False) and v not in (None, False):
            randuri[k][c] = v


def parse_formatii(raw: dict) -> dict:
    """raw = JS_FORMATII -> {'randuri': [...pentru match_lineups], 'formatii': (gazde, oaspeți), 'antrenori': (g, o)}."""
    # note: din terenul de joc (număr, nume, notă), primii 11 = gazde, ceilalți = oaspeți
    note: dict[tuple[bool, str], float] = {}
    pitch = raw.get("pitch") or []
    for i, lines in enumerate(pitch):
        nota = next((float(l) for l in lines if _NOTA.match(l)), None)
        nume = next((l for l in lines if not re.fullmatch(r"\d+", l) and not _NOTA.match(l)), None)
        if nota is not None and nume:
            note[(i < len(pitch) / 2, nume)] = nota
    randuri, antrenori, schimbari = {}, {}, []
    for g in raw.get("groups") or []:
        title = (g.get("title") or "")
        rol = _rol(title)
        if "antrenor" in title.lower():
            for it in g.get("items") or []:
                is_home = "left" in (it.get("kind") or "")
                nume = it.get("name") or (it.get("lines") or [None])[0]
                if nume:
                    antrenori.setdefault(is_home, nume)
            continue
        if not rol:
            continue
        for it in g.get("items") or []:
            kind = it.get("kind") or ""
            is_home = "left" in kind
            lines = it.get("lines") or []
            if "Substitution" in kind:
                # [intrat, (notă), ieșit, minut']
                if len(lines) < 2:
                    continue
                intrat = lines[0]
                nota = next((float(l) for l in lines if _NOTA.match(l)), None)
                minut = next((int(m.group(1)) for l in lines if (m := re.match(r"^(\d+)(?:\+\d+)?'$", l))), None)
                rest = [l for l in lines[1:] if not _NOTA.match(l) and not re.match(r"^\d+(?:\+\d+)?'$", l)]
                iesit = rest[0] if rest else None
                _pune(randuri, {
                    "is_home": is_home, "role": "rezerva", "player_name": intrat, "shirt_number": None,
                    "rating": nota, "minute_change": minut, "replaced_by": None, "reason": None,
                    "is_captain": False, "is_goalkeeper": False})
                if iesit:
                    schimbari.append((is_home, iesit, intrat, minut))
                continue
            nume = it.get("name") or next((l for l in lines if not re.fullmatch(r"\d+", l) and not _NOTA.match(l)
                                           and l not in ("(C)", "(P)")), None)
            if not nume:
                continue
            nr = next((int(l) for l in lines if re.fullmatch(r"\d{1,2}", l)), None)
            motiv = None
            if rol == "indisponibil":
                rest = [l for l in lines if l != nume and not re.fullmatch(r"\d+", l)]
                motiv = rest[0] if rest else None
            _pune(randuri, {
                "is_home": is_home, "role": "titular" if rol == "inlocuit" else rol, "player_name": nume,
                "shirt_number": nr, "rating": None, "minute_change": None, "replaced_by": None, "reason": motiv,
                "is_captain": "(C)" in lines, "is_goalkeeper": "(P)" in lines})
    for is_home, iesit, intrat, minut in schimbari:  # cine a ieșit și în locul cui (grupul vine înaintea titularilor)
        prev = randuri.get((is_home, "titular", iesit))
        if prev:
            prev["minute_change"], prev["replaced_by"] = minut, intrat
    for (is_home, rol, nume), r in randuri.items():
        if r["rating"] is None:
            r["rating"] = next((v for (h, n), v in note.items() if h == is_home and (n == nume or nume.endswith(n)
                                or n in nume)), None)
    text = raw.get("text") or ""
    formatii = [l.strip().replace(" ", "") for l in text.splitlines() if _FORMATIE.match(l.strip())]
    return {"randuri": list(randuri.values()),
            "formatii": (formatii[0] if len(formatii) > 0 else None, formatii[1] if len(formatii) > 1 else None),
            "antrenori": (antrenori.get(True), antrenori.get(False))}


# --- cote goluri peste/sub ----------------------------------------------------------------------------
def parse_cote_goluri(raw: dict) -> list[dict]:
    """Din pagina `cote/peste-sub/`. Textul are rânduri de forma: linie, peste, sub, „CASĂ DE PARIURI”
    (ex. '2.5', '1.80', '2.00', 'CASĂ DE PARIURI'); un preț lipsă apare ca '-'. Fără ancora „CASĂ DE PARIURI”
    nu recunoaștem rândul (nu inventăm)."""
    lines = [l.strip() for l in (raw.get("text") or "").splitlines() if l.strip()]
    out = []
    for i in range(len(lines) - 3):
        if lines[i + 3].upper() != "CASĂ DE PARIURI" or not re.fullmatch(r"\d+(?:\.\d+)?", lines[i]):
            continue
        line = float(lines[i])
        if line > 10:
            continue
        for outcome, tok in (("peste", lines[i + 1]), ("sub", lines[i + 2])):
            p = _pret(tok)
            if p:
                out.append({"market": "goluri", "line": line, "outcome": outcome, "price": p})
    return out


# --- statistici pe jucători ----------------------------------------------------------------------------
JS_JUCATORI = """() => ({
  head: [...document.querySelectorAll('[data-testid=wcl-tableHeadCell]')].map(e => e.innerText.trim()),
  rows: [...document.querySelectorAll('[data-testid=wcl-tableBodyRow]')].map(r =>
    [...r.querySelectorAll('[data-testid=wcl-tableBodyCell]')].map(c => c.innerText.split('\\n').map(x => x.trim()).filter(Boolean)))})"""

_COLOANE = {"rating": "rating", "total șuturi": "shots_total", "goluri așteptate (xg)": "xg",
            "atingeri în careul advers": "touches_box"}


def _num(txt: str | None):
    m = re.match(r"^-?\d+(?:[.,]\d+)?", (txt or "").strip())
    if not m:
        return None
    v = float(m.group(0).replace(",", "."))
    return int(v) if v.is_integer() and "." not in m.group(0) and "," not in m.group(0) else v


def parse_jucatori(raw: dict) -> list[dict]:
    """Tabelul „Statistici jucători” (fila General) -> rânduri pentru `match_player_stats`.
    Coloanele se recunosc după antet (nu după poziție); ce nu recunoaștem merge în `extra`."""
    head = [h.strip() for h in raw.get("head") or [] if h.strip()]
    n_val = max((len(c) - 1 for c in raw.get("rows") or []), default=0)
    if len(head) == n_val + 1:  # prima celulă de antet e selectorul de echipă („TOATE”)
        head = head[1:]
    out = []
    for cells in raw.get("rows") or []:
        if not cells or not cells[0]:
            continue
        nume = cells[0][0]
        poz = cells[0][1] if len(cells[0]) > 1 else None
        vals = [" ".join(c) for c in cells[1:]]
        row = {"player_name": nume, "position": poz, "rating": None, "shots_total": None, "xg": None,
               "touches_box": None, "extra": {}}
        for h, v in zip(head, vals):
            col = _COLOANE.get(h.lower())
            if col:
                row[col] = _num(v)
            elif v and v != "-":
                row["extra"][h] = v
        out.append(row)
    return out


def citeste_jucatori(fs, match_url: str, mid: str) -> list[dict] | None:
    """None = pagina nu există sau n-are tabel (meci fără statistici pe jucători)."""
    try:
        fs._goto(page_url(match_url, mid, PATH_JUCATORI))
        fs.page.wait_for_selector("[data-testid=wcl-tableBodyRow]", timeout=12000)
        fs.page.wait_for_timeout(300)
        rows = parse_jucatori(fs.page.evaluate(JS_JUCATORI))
        return rows or None
    except Exception:
        return None


# --- browser ------------------------------------------------------------------------------------------
def citeste_extins(fs, match_url: str, mid: str, sumar_deja: bool = False) -> dict:
    """Citește paginile extinse ale unui meci terminat. Pagina de sumar trebuie deschisă ultima oară (se
    redeschide aici ca să luăm evenimentele și cotele). Întoarce date brute interpretate; un câmp lipsă = None."""
    out: dict = {"evenimente": None, "info": {}, "cote": [], "formatii": None, "repriza1": None, "goluri": []}
    # 1) sumar: evenimente + stadion + cote 1X2 (dacă pagina e deja deschisă de `match_details`, nu o redeschidem)
    if not sumar_deja:
        fs._goto(page_url(match_url, mid))
        fs.page.wait_for_selector("[data-testid=wcl-summaryWidgetContainer], .smv__verticalSections", timeout=15000)
    try:  # cotele din pagină se încarcă după restul
        fs.page.wait_for_selector("[data-testid=wcl-oddsValue]", timeout=4000)
    except Exception:
        pass
    try:
        out["evenimente"] = parse_evenimente(fs.page.evaluate(JS_EVENTE))
        info = fs.page.evaluate(JS_INFO)
        out["info"] = parse_info(info.get("info"))
        out["cote"] = parse_cote_1x2(info.get("odds") or [])
    except Exception:
        out["evenimente"] = None
    # 2) formații
    try:
        fs._goto(page_url(match_url, mid, "sumar/echipele-de-start/"))
        fs.page.wait_for_selector(SEL["lineup_group"], timeout=15000)
        out["formatii"] = parse_formatii(fs.page.evaluate(JS_FORMATII))
    except Exception:
        out["formatii"] = None
    # 3) statistici prima repriză
    try:
        fs._goto(page_url(match_url, mid, PATH_REPRIZA1))
        fs.page.wait_for_selector(SEL["stat_row"], timeout=15000)
        fs.page.wait_for_timeout(300)
        rows = fs.page.evaluate(JS_STATS, SEL)
        out["repriza1"] = parse_stats(rows) if rows else None
    except Exception:
        out["repriza1"] = None
    # 4) cote goluri peste/sub
    try:
        fs._goto(page_url(match_url, mid, PATH_GOLURI))
        fs.page.wait_for_timeout(1500)
        out["goluri"] = parse_cote_goluri(fs.page.evaluate(JS_COTE))
    except Exception:
        out["goluri"] = []
    return out
