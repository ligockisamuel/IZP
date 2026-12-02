#!/usr/bin/env python3
"""
Rozsireny testovaci skript pro IZP projekt figsearch (2026/27).

Spusteni ve slozce s figsearch.c:
    python3 test_full.py              # vse
    python3 test_full.py --quick      # mene nahodnych testu
    python3 test_full.py --no-valgrind --no-asan
    python3 test_full.py -v           # vypise i uspesne testy

Testuje jen hodnocene casti: test, hline, vline, square, --help a chybove stavy.
Ocekavane vysledky pocita nezavisle "orakulum" primo z definice v zadani
(hrubou silou). Rucne psane testy maji vysledek zapsany napevno a skript si
pred spustenim overi, ze s nim orakulum souhlasi.

Vlastni ./figsearch se neprepisuje: program se preklada do docasne slozky.
Vstupy neuspesnych testu se ulozi do ./test-full-results/.

Zavaznost:
    FAIL  = jasne porusuje zadani / oficialni test.sh / spadne
    WARN  = zadani to presne nerika (nejasne), jen upozorneni
"""
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

try:
    import resource
except ImportError:  # Windows python -> spoustet ve WSL
    sys.exit("Spoustej ve WSL/Linuxu: python3 test_full.py")

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "figsearch.c")
OUTDIR = os.path.join(HERE, "test-full-results")
OPTS = set(sys.argv[1:])
QUICK = "--quick" in OPTS
VERBOSE = "-v" in OPTS

TTY = sys.stdout.isatty()


def color(code, s):
    return f"\033[{code}m{s}\033[0m" if TTY else s


GREEN, RED, YELLOW, BOLD = "1;32", "1;31", "1;33", "1"

# ======================================================================
# Orakulum: primo z definic v zadani
# ======================================================================


def fmt(fig):
    return "Not found" if fig is None else "%d %d %d %d" % fig


def o_line(g, dr, dc):
    """Nejdelsi usecka ve smeru (dr, dc). Pri shode vyhraje usecka, jejiz
    zacatek (= pixel nejbliz levemu hornimu rohu) ma nejmensi radek, pak sloupec."""
    R, C = len(g), len(g[0])
    best, best_len = None, 0
    for r in range(R):
        for c in range(C):
            pr, pc = r - dr, c - dc
            if pr >= 0 and pc >= 0 and g[pr][pc]:
                continue  # neni zacatek usecky (stejna usecka zacina drive)
            L = 0
            while r + L * dr < R and c + L * dc < C and g[r + L * dr][c + L * dc]:
                L += 1
            if L > best_len:  # prochazeni po radcich + ostre > = spravna shoda
                best_len, best = L, (r, c, r + (L - 1) * dr, c + (L - 1) * dc)
    return best


def o_square_brute(g):
    """Vsechny ctverce (r, c, s), obvod cely cerny; max s, pri shode min (r, c)."""
    R, C = len(g), len(g[0])
    best, bs = None, 0
    for r in range(R):
        for c in range(C):
            for s in range(bs + 1, min(R - r, C - c) + 1):  # mensi/rovne nikdy nevyhraji
                if all(g[r][c + i] and g[r + s - 1][c + i] and g[r + i][c] and g[r + i][c + s - 1]
                       for i in range(s)):
                    bs, best = s, (r, c, r + s - 1, c + s - 1)
    return best


def o_square_fast(g):
    """Rychlejsi orakulum pro velke obrazky (overeno proti o_square_brute)."""
    R, C = len(g), len(g[0])
    right = [[0] * (C + 1) for _ in range(R + 1)]
    down = [[0] * (C + 1) for _ in range(R + 1)]
    for r in range(R - 1, -1, -1):
        gr, rr, dr_, dn = g[r], right[r], down[r], down[r + 1]
        for c in range(C - 1, -1, -1):
            if gr[c]:
                rr[c] = rr[c + 1] + 1
                dr_[c] = dn[c] + 1
    best, bs = None, 0
    for r in range(R):
        for c in range(C):
            m = min(right[r][c], down[r][c])
            for s in range(m, bs, -1):
                if right[r + s - 1][c] >= s and down[r][c + s - 1] >= s:
                    bs, best = s, (r, c, r + s - 1, c + s - 1)
                    break
    return best


def o_square(g):
    return o_square_brute(g) if len(g) * len(g[0]) <= 400 else o_square_fast(g)


ORACLE = {
    "hline": lambda g: o_line(g, 0, 1),
    "vline": lambda g: o_line(g, 1, 0),
    "square": o_square,
}

# ======================================================================
# Generovani bitmap
# ======================================================================


def G(s):
    """Matice z textu '0 1 1\\n1 0 0'."""
    return [[int(x) for x in line.split()] for line in s.strip().splitlines()]


def text(g):
    return f"{len(g)} {len(g[0])}\n" + "".join(
        " ".join("1" if x else "0" for x in row) + "\n" for row in g)


def text_ws(g, rng, ws):
    """Stejna bitmapa, ale cisla oddelena nahodnymi bilymi znaky z ws."""
    toks = [str(len(g)), str(len(g[0]))] + ["1" if x else "0" for row in g for x in row]
    out = [rng.choice(["", " ", "\n", "\t"])]
    for i, t in enumerate(toks):
        out.append(t)
        if i < len(toks) - 1 or rng.random() < 0.5:  # nekdy bez znaku na konci souboru
            out.append("".join(rng.choice(ws) for _ in range(rng.randint(1, 3))))
    return "".join(out)


def gen(R, C, f):
    return [[1 if f(r, c) else 0 for c in range(C)] for r in range(R)]


def rnd_grid(rng, R, C, p):
    return [[1 if rng.random() < p else 0 for _ in range(C)] for _ in range(R)]


def planted(rng, R, C):
    """Ridky sum + nekolik dutych/plnych ctvercu (vetsi ctverce jsou caste)."""
    g = rnd_grid(rng, R, C, rng.choice([0.0, 0.2, 0.4]))
    for _ in range(rng.randint(1, 4)):
        s = rng.randint(1, min(R, C))
        r, c = rng.randint(0, R - s), rng.randint(0, C - s)
        for i in range(s):
            g[r][c + i] = g[r + s - 1][c + i] = g[r + i][c] = g[r + i][c + s - 1] = 1
        if rng.random() < 0.3 and s > 2:  # obcas obvod prerus
            i = rng.randint(0, s - 1)
            g[rng.choice([r, r + s - 1])][c + i] = 0
    return g


def park_miller(R, C, D, seed):
    """Kopie gen_bitmap z oficialniho test.sh (verze z 2. 12. 2026)."""
    x = seed % 2147483647
    if x <= 0:
        x += 2147483646
    g = []
    for _ in range(R):
        row = []
        for _ in range(C):
            x = (x * 16807) % 2147483647
            row.append(1 if x % 100 < D * 10 else 0)
        g.append(row)
    return g


# ======================================================================
# Registrace testu
# ======================================================================

CASES = []
GROUP_TITLES = {}


def group(key, title):
    GROUP_TITLES[key] = title


def add(grp, name, args, kind, exp=None, inp=None, sev="FAIL", hint="",
        timeout=3, vmem=None, asan=True):
    CASES.append(dict(group=grp, name=name, args=args, kind=kind, exp=exp, inp=inp,
                      sev=sev, hint=hint, timeout=timeout, vmem=vmem, asan=asan))


def add_search(name, g, manual=None, cmds=("hline", "vline", "square"), hint="",
               timeout=3, asan=True, inp=None, grp=None, sev="FAIL"):
    manual = manual or {}
    for cmd in cmds:
        exp = fmt(ORACLE[cmd](g))
        if cmd in manual and manual[cmd] != exp:
            sys.exit(f"INTERNI CHYBA TESTU '{name}' ({cmd}): rucne '{manual[cmd]}', orakulum '{exp}'")
        add(grp or cmd, f"{cmd}: {name}", [cmd, "{}"], "ok", exp,
            inp if inp is not None else text(g), sev, hint.get(cmd, "") if isinstance(hint, dict) else hint,
            timeout, None, asan)


EXAMPLE = G("""
0 0 1 1 1
0 0 1 0 1
1 0 1 1 1
1 1 1 1 1""")
WHITE = gen(3, 4, lambda r, c: 0)

# ---------------------------------------------------------------- test
group("valid", "test: platne vstupy -> Valid")
V = lambda name, inp, hint="", sev="FAIL": add("valid", name, ["test", "{}"], "ok", "Valid", inp, sev, hint)
V("priklad ze zadani", text(EXAMPLE), "Valid na stdout, navratovy kod 0, prazdny stderr")
V("1x1 bily", "1 1\n0\n", "rozmer 1x1 je platny")
V("1x1 cerny", "1 1\n1\n")
V("jeden radek 1x5", "1 5\n0 1 1 1 0\n")
V("jeden sloupec 5x1", "5 1\n0\n1\n1\n1\n0\n")
V("cely bily obrazek", text(WHITE))
V("cely cerny obrazek", text(gen(3, 4, lambda r, c: 1)))
V("vse na jednom radku", "2 3 1 0 1 0 1 0\n", "radky obrazku urcuje pocet sloupcu, ne konec radku")
V("tabulatory a vic mezer, bez LF na konci", "2   3\t1 1\t1 0\n1   0",
  "cisla mohou oddelovat libovolne bile znaky (oficialni test 2)")
V("bez LF na konci souboru", "2 2\n1 0\n0 1")
V("prazdne radky vsude", "\n\n2 2\n\n\n1 0\n\n0 1\n\n\n")
V("bile znaky na zacatku souboru", "   \t\n2 2 1 1 1 1")
V("Windows konce radku CRLF", "2 2\r\n1 0\r\n0 1\r\n",
  "\\r je bily znak (fórum: 'libovolne bile znaky'); soubor z Windows musi projit")
V("kazde cislo na vlastnim radku", "2\n2\n1\n0\n0\n1\n")
V("radky souboru neodpovidaji radkum obrazku", "3 2\n1 0 1\n0 1 1\n",
  "6 pixelu je spravne i kdyz v souboru 'vypadaji' jako 2x3")
V("svisly tabulator a form feed (\\v \\f)", "2 2\v1\f0\n0 1\n",
  "isspace() je bere jako bile znaky, nekdo je nemusi cekat", sev="WARN")

# ---------------------------------------------------------------- invalid
group("invalid", "test: neplatne vstupy -> Invalid na stderr, prazdny stdout")
I = lambda name, inp, hint="", sev="FAIL", **kw: add("invalid", name, ["test", "{}"], "invalid", None, inp, sev, hint, **kw)
I("prazdny soubor", "", "chybi kontrola, ze fscanf nacetl rozmery (vraci EOF)")
I("jen bile znaky", "  \n\t\n")
I("jen jedno cislo", "3\n")
I("jen rozmery, zadne pixely", "2 2\n")
I("chybi posledni pixel", "3 3\n1 1 1\n1 0 1\n1 1\n", "kontrola, ze se nacetlo vsech radky*sloupce pixelu")
I("chybi pixely v 1x1", "1 1\n")
I("pixel 2", "2 2\n0 1\n2 0\n", "pixel smi byt jen 0 nebo 1")
I("pixel -1", "2 2\n0 1\n-1 0\n")
I("pixel 9", "2 2\n0 1\n1 9\n")
I("pixel 10", "2 2\n0 10\n1 1\n", "10 neni 0 ani 1 (nekdo cte po znacich a vezme jen '1')")
I("pixel 11", "2 2\n11 0\n1 1\n")
I("pismeno misto pixelu", "2 2\n0 1\nx 0\n", "kontrola navratove hodnoty fscanf")
I("pismeno za cislicemi '1x'", "2 2\n0 1\n1x 0\n")
I("desetinne cislo 0.5", "2 2\n0.5 1\n1 0\n")
I("desetinne cislo 1.0 uprostred", "2 2\n1.0 1\n1 0\n")
I("samotny znak minus", "2 2\n0 1\n- 0\n")
I("znak # mezi pixely", "2 2\n0 1 # 1 0\n")
I("pixel jako posledni token je pismeno", "2 2\n0 1\n1 a\n")
I("nulovy pocet radku", "0 3\n", "rozmery musi byt kladne")
I("nulovy pocet sloupcu", "3 0\n")
I("rozmery 0 0", "0 0\n")
I("zaporny pocet radku", "-2 2\n1 1\n1 1\n", "kontrola rozmeru pred alokaci")
I("zaporny pocet sloupcu", "2 -2\n1 1\n1 1\n")
I("oba rozmery zaporne", "-1 -1\n1\n")
I("rozmer neni cislo", "a 2\n1 1\n")
I("druhy rozmer neni cislo", "2 b\n1 1 1 1\n")
I("desetinny rozmer", "2.5 2\n1 1 1 1 1\n")
I("binarni smeti", "\x00\x7f\x01\x02", "nesmi spadnout ani na nesmyslnem souboru")
I("vice pixelu nez radky*sloupce", "2 2\n1 1\n1 1\n1\n",
  "zadani nerika vyslovne; vetsina implementaci kontroluje konec souboru", sev="WARN")
I("text za poslednim pixelem", "2 2\n1 1\n1 1\nabc\n", sev="WARN")
I("o radek vic pixelu", "2 2\n1 1\n1 1\n0 0\n", sev="WARN")

group("overflow", "velke a pretekajici rozmery (nesmi spadnout)")
O = lambda name, inp, args, kind, hint="", sev="FAIL", vmem=512 << 20, asan=True: add(
    "overflow", name, args, kind, None, inp, sev, hint, 5, vmem, asan)
O("65536x65536 (radky*sloupce pretece int na 0)", "65536 65536\n1 0 1\n", ["test", "{}"], "invalid_or_error",
  "soucin int*int pretece -> malloc(0) a zapis mimo pole; pocitej v size_t / kontroluj pred alokaci")
O("2147483647x2147483647", "2147483647 2147483647\n1\n", ["test", "{}"], "invalid_or_error")
O("65536x65536 pro hline", "65536 65536\n1 0 1\n", ["hline", "{}"], "error")
O("1000000x100 a malo pameti (oficialni test 57)", "1000000 100\n1 0 1\n", ["hline", "{}"], "error",
  "chybi kontrola navratove hodnoty malloc", vmem=50000 << 10, asan=False)
O("100000x100000 a malo pameti", "100000 100000\n1 0\n", ["square", "{}"], "error", asan=False)
O("100000x100000 test", "100000 100000\n1 0\n", ["test", "{}"], "invalid_or_error", asan=False)
O("rozmer pretece int (99999999999)", "99999999999 1\n1\n", ["test", "{}"], "invalid_or_error",
  "fscanf %d s pretecenim je UB; idealne odmitnout", sev="WARN")

# ---------------------------------------------------------------- errors
group("errors", "argumenty a chybove stavy")
E = lambda name, args, kind="error", inp=None, hint="", sev="FAIL": add("errors", name, args, kind, None, inp, sev, hint)
E("--help", ["--help"], "help", hint="napoveda, navratovy kod 0")
E("bez argumentu", [], hint="kontrola argc pred pristupem k argv[1]")
E("jen prikaz test", ["test"])
E("jen prikaz hline", ["hline"])
E("jen prikaz vline", ["vline"])
E("jen prikaz square", ["square"])
E("neznamy prikaz circle", ["circle", "{}"], inp=text(EXAMPLE))
E("prikaz velkymi pismeny HLINE", ["HLINE", "{}"], inp=text(EXAMPLE), hint="strcmp rozlisuje velikost pismen")
E("prikaz 'help' bez pomlcek", ["help", "{}"], inp=text(EXAMPLE))
E("prazdny prikaz", ["", "{}"], inp=text(EXAMPLE))
E("prefix prikazu 'hlin'", ["hlin", "{}"], inp=text(EXAMPLE), hint="strncmp porovnava jen prefix")
E("prodlouzeny prikaz 'hlines'", ["hlines", "{}"], inp=text(EXAMPLE))
E("soubor jako prvni argument", ["{}", "hline"], inp=text(EXAMPLE))
for cmd in ("hline", "vline", "square"):
    E(f"{cmd}: neexistujici soubor", [cmd, "{missing}"], hint="kontrola navratove hodnoty fopen")
E("test: neexistujici soubor", ["test", "{missing}"], "invalid_or_error")
E("hline: adresar misto souboru", ["hline", "{dir}"])
E("test: adresar misto souboru", ["test", "{dir}"], "invalid_or_error")
if os.geteuid() != 0:
    E("square: soubor bez prava cteni", ["square", "{noperm}"], inp=text(EXAMPLE))
for cmd in ("hline", "vline", "square"):
    E(f"{cmd}: neplatny obrazek (pixel 2)", [cmd, "{}"], inp="3 3\n1 1 1\n1 2 1\n1 1 1\n",
      hint="hledani na neplatnem obrazku musi skoncit chybou (oficialni test 56)")
    E(f"{cmd}: neplatny obrazek (chybi pixely)", [cmd, "{}"], inp="3 3\n1 1 1\n1 1\n")
    E(f"{cmd}: prazdny soubor", [cmd, "{}"], inp="")
    E(f"{cmd}: zaporny rozmer", [cmd, "{}"], inp="-3 3\n1 1 1\n")
E("prilis mnoho argumentu", ["hline", "{}", "navic"], inp=text(EXAMPLE),
  hint="zadani zna jen tvar PRIKAZ SOUBOR", sev="WARN")
E("--help s dalsim argumentem", ["--help", "navic"], "help_or_error", sev="WARN")

# ---------------------------------------------------------------- hline / vline / square
group("hline", "hline: nejdelsi vodorovna usecka")
group("vline", "vline: nejdelsi svisla usecka")
group("square", "square: nejvetsi ctverec (cerny obvod)")

add_search("priklad ze zadani", EXAMPLE, {"hline": "3 0 3 4", "vline": "0 2 3 2", "square": "0 2 2 4"})
add_search("1x1 cerny", G("1"), {"hline": "0 0 0 0", "vline": "0 0 0 0", "square": "0 0 0 0"},
           hint="jediny pixel je usecka delky 1 i ctverec 1x1")
add_search("1x1 bily", G("0"), {"hline": "Not found", "vline": "Not found", "square": "Not found"})
add_search("bily obrazek", WHITE, {c: "Not found" for c in ("hline", "vline", "square")},
           hint="Not found na stdout s kodem 0")
add_search("jeden radek 1x5", G("0 1 1 1 0"), {"hline": "0 1 0 3", "vline": "0 1 0 1", "square": "0 1 0 1"})
add_search("jeden sloupec 5x1", G("0\n1\n1\n1\n0"), {"hline": "1 0 1 0", "vline": "1 0 3 0", "square": "1 0 1 0"})
add_search("cerny 1x7", G("1 1 1 1 1 1 1"), {"hline": "0 0 0 6"})
add_search("cerny 6x1", G("1\n1\n1\n1\n1\n1"), {"vline": "0 0 5 0"})
add_search("cerny 3x4", gen(3, 4, lambda r, c: 1), {"hline": "0 0 0 3", "vline": "0 0 2 0", "square": "0 0 2 2"},
           hint={"square": "ctverec omezeny mensim rozmerem obrazku"})
add_search("cerny 4x3", gen(4, 3, lambda r, c: 1), {"square": "0 0 2 2"})

# hline
add_search("delsi usecka dal v radku", G("1 0 1 1 1"), {"hline": "0 2 0 4"}, cmds=("hline",))
add_search("delsi usecka v dalsim radku", G("1 1 0 0\n0 1 1 1"), {"hline": "1 1 1 3"}, cmds=("hline",))
add_search("shoda ve stejnem radku", G("1 1 0 1 1"), {"hline": "0 0 0 1"}, cmds=("hline",),
           hint="pri shode se nesmi prepsat (> misto >=)")
add_search("shoda: pozdejsi radek ma mensi sloupec", G("0 0 1 1\n1 1 0 0"), {"hline": "0 2 0 3"}, cmds=("hline",),
           hint="rozhoduje nejdriv radek, az pak sloupec")
add_search("usecka nepokracuje pres konec radku", G("0 1 1\n1 1 0\n0 0 0"), {"hline": "0 1 0 2"}, cmds=("hline",),
           hint="souvisle pole bez kontroly sloupce spoji konec radku se zacatkem dalsiho")
add_search("konec radku + zacatek dalsiho by byl nejdelsi", G("0 0 1\n1 1 0"), {"hline": "1 0 1 1"}, cmds=("hline",))
add_search("usecka v poslednim sloupci posledniho radku", G("0 0 0 0\n0 0 1 1"), {"hline": "1 2 1 3"}, cmds=("hline",),
           hint="usecka na konci radku se musi vyhodnotit i bez nasledujiciho bileho pixelu")
add_search("cely posledni radek", G("1 0 1\n1 1 1"), {"hline": "1 0 1 2"}, cmds=("hline",))
add_search("jiny pocet radku a sloupcu", G("0 0 0 0 0 0\n0 1 1 1 1 0"), {"hline": "1 1 1 4"}, cmds=("hline",),
           hint="zamenene radky a sloupce")
add_search("vic usecek v radku, nejdelsi uprostred", G("1 0 1 1 1 0 1 1 0 1"), {"hline": "0 2 0 4"}, cmds=("hline",))
add_search("jediny cerny pixel vpravo dole", G("0 0 0\n0 0 0\n0 0 1"), {"hline": "2 2 2 2", "vline": "2 2 2 2",
                                                                          "square": "2 2 2 2"})

# vline
add_search("shoda: prvni podle radku, ne sloupce", G("0 0 1\n1 0 1\n1 0 0\n1 0 0"), {"vline": "1 0 3 0"},
           cmds=("vline",))
add_search("shoda podle radku (oficialni varianta)", G("0 0 0 1\n1 0 0 1\n1 0 0 0"), {"vline": "0 3 1 3"},
           cmds=("vline",), hint="prochazeni po sloupcich najde nejdriv sloupec 0")
add_search("shoda ve stejnem radku", G("0 1 0 1\n0 1 0 1"), {"vline": "0 1 1 1"}, cmds=("vline",))
add_search("usecka konci v poslednim radku", G("1 0 0\n0 1 0\n0 1 1\n0 1 0"), {"vline": "1 1 3 1"}, cmds=("vline",))
add_search("usecka nepokracuje pres konec sloupce", G("0 1\n0 1\n1 0"), {"vline": "0 1 1 1"}, cmds=("vline",),
           hint="pri prochazeni po sloupcich se nesmi spojit konec sloupce se zacatkem dalsiho")
add_search("jiny pocet radku a sloupcu", G("0 1 0 0 1\n0 1 0 0 1"), {"vline": "0 1 1 1"}, cmds=("vline",))
add_search("delsi usecka zacina v pozdejsim radku", G("1 0 0\n1 0 1\n0 0 1\n0 0 1"), {"vline": "1 2 3 2"},
           cmds=("vline",))
add_search("jeden radek -> usecky delky 1", G("0 0 1 1"), {"vline": "0 2 0 2"}, cmds=("vline",))

# square
add_search("jediny pixel uprostred", G("0 0 0\n0 0 0\n0 1 0"), {"square": "2 1 2 1"}, cmds=("square",),
           hint="ctverec 1x1 se musi najit")
add_search("plny ctverec 3x3", G("0 0 0 0\n0 1 1 1\n0 1 1 1\n0 1 1 1"), {"square": "1 1 3 3"}, cmds=("square",),
           hint="rozhoduje obvod, vnitrek muze byt cerny")
add_search("duty ctverec 4x4 (mensi velikosti selzou)", G("1 1 1 1\n1 0 0 1\n1 0 0 1\n1 1 1 1"),
           {"square": "0 0 3 3"}, cmds=("square",),
           hint="nesmi se koncit pri prvni neuspesne velikosti: 2 a 3 selzou, 4 vyjde")
add_search("nemonotonie: 2 ano, 3 a 4 ne, 5 ano", G("1 1 1 1 1\n1 1 0 0 1\n1 1 0 0 1\n1 0 0 0 1\n1 1 1 1 1"),
           {"square": "0 0 4 4"}, cmds=("square",),
           hint="zvetsovani velikosti s koncem pri prvnim neuspechu najde jen 0 0 1 1")
add_search("preruseny horni okraj", G("1 1 0 1\n1 0 0 1\n1 0 0 1\n1 1 1 1"), {"square": "0 0 0 0"}, cmds=("square",),
           hint="kontroluji se vsechny 4 strany cele")
add_search("preruseny dolni okraj", G("1 1 1 1\n1 0 0 1\n1 0 0 1\n1 1 0 1"), {"square": "0 0 0 0"}, cmds=("square",))
add_search("preruseny levy okraj", G("1 1 1 1\n0 0 0 1\n1 0 0 1\n1 1 1 1"), {"square": "0 0 0 0"}, cmds=("square",))
add_search("preruseny pravy okraj", G("1 1 1 1\n1 0 0 1\n1 0 0 0\n1 1 1 1"), {"square": "0 0 0 0"}, cmds=("square",))
add_search("chybi pravy dolni roh", G("1 1 1\n1 0 1\n1 1 0"), {"square": "0 0 0 0"}, cmds=("square",),
           hint="rohy patri k obvodu")
add_search("chybi levy horni roh", G("0 1 1\n1 0 1\n1 1 1"), {"square": "0 1 0 1"}, cmds=("square",))
add_search("obvod obdelniku na sirku", G("1 1 1 1 1\n1 0 0 0 1\n1 1 1 1 1"), {"square": "0 0 0 0"}, cmds=("square",),
           hint="obdelnik neni ctverec")
add_search("obvod obdelniku na vysku", G("1 1 1\n1 0 1\n1 0 1\n1 0 1\n1 1 1"), {"square": "0 0 0 0"},
           cmds=("square",))
add_search("pismeno L", G("1 1 1\n1 0 0\n1 0 0"), {"square": "0 0 0 0"}, cmds=("square",),
           hint="kontroluje se jen horni a leva strana")
add_search("shoda ve stejnem radku", G("1 1 0 1 1\n1 1 0 1 1"), {"square": "0 0 1 1"}, cmds=("square",))
add_search("shoda: pozdejsi radek ma mensi sloupec", G("0 0 0 1 1\n1 1 0 1 1\n1 1 0 0 0"), {"square": "0 3 1 4"},
           cmds=("square",), hint="rozhoduje radek leveho horniho rohu, pak sloupec")
add_search("vetsi ctverec pozdeji v radku", G("1 1 0 1 1 1\n1 1 0 1 0 1\n0 0 0 1 1 1"), {"square": "0 3 2 5"},
           cmds=("square",))
add_search("vnoreny: velky ram s mensim ctvercem uvnitr", G("1 1 1 1 1\n1 1 1 0 1\n1 1 1 0 1\n1 0 0 0 1\n1 1 1 1 1"),
           {"square": "0 0 4 4"}, cmds=("square",))
add_search("ctverec vpravo dole, jiny pocet radku a sloupcu", G("0 0 0 0 0\n0 0 0 1 1\n0 0 0 1 1"),
           {"square": "1 3 2 4"}, cmds=("square",), hint="chybna mez cyklu u posledniho radku/sloupce")
add_search("ctverec u praveho okraje", G("1 1 0 0 1 1 1\n1 0 0 0 1 0 1\n0 0 0 0 1 1 1"), {"square": "0 4 2 6"},
           cmds=("square",))
add_search("ctverec na poslednich radcich (oficialni 38)", G("1 1 0\n1 0 0\n1 1 1\n1 1 1\n1 0 1\n1 1 1"),
           {"square": "3 0 5 2"}, cmds=("square",))
add_search("dva ctverce se spolecnou stranou", G("1 1 1 1 1\n1 0 1 0 1\n1 1 1 1 1"), {"square": "0 0 2 2"},
           cmds=("square",))
add_search("ctverec nezacina prvnim cernym pixelem", G("1 0 0 0 0\n0 1 1 1 0\n0 1 0 1 0\n0 1 1 1 0"),
           {"square": "1 1 3 3"}, cmds=("square",))
add_search("ctverec 2x2", G("0 0 0\n0 1 1\n0 1 1"), {"square": "1 1 2 2"}, cmds=("square",))
add_search("sachovnice 4x4", gen(4, 4, lambda r, c: (r + c) % 2 == 0), {"square": "0 0 0 0", "hline": "0 0 0 0",
                                                                        "vline": "0 0 0 0"})
add_search("sachovnice zacinajici bilou", gen(3, 4, lambda r, c: (r + c) % 2 == 1),
           {"square": "0 1 0 1", "hline": "0 1 0 1", "vline": "0 1 0 1"})
add_search("ctverec presahujici obrazek se nepocita", G("1 1 1\n1 0 1"), {"square": "0 0 0 0"}, cmds=("square",),
           hint="kontrola hranic: ctverec 3x3 by vyjel z obrazku 2x3")
add_search("ram celeho obrazku 6x6", gen(6, 6, lambda r, c: r in (0, 5) or c in (0, 5)),
           {"square": "0 0 5 5", "hline": "0 0 0 5", "vline": "0 0 5 0"})
add_search("ram s 'chlupy' venku", G("0 1 0 0 0 0\n1 1 1 1 1 1\n0 1 0 0 1 0\n0 1 0 0 1 0\n0 1 1 1 1 1\n0 0 0 0 0 0"),
           {"square": "1 1 4 4"}, cmds=("square",))

# ---------------------------------------------------------------- nahodne
group("random", "nahodne obrazky (porovnani s orakulem)")
rng = random.Random(2026)
N = 60 if QUICK else 250
for i in range(N):
    R, C = rng.randint(1, 9), rng.randint(1, 9)
    g = rnd_grid(rng, R, C, rng.choice([0.1, 0.3, 0.5, 0.7, 0.85, 0.95]))
    add_search(f"nahodny {R}x{C} #{i}", g, grp="random")
for i in range(N // 2):
    R, C = rng.randint(3, 18), rng.randint(3, 18)
    add_search(f"vlozene ctverce {R}x{C} #{i}", planted(rng, R, C), cmds=("square",), grp="random")
for i in range(N // 10):
    R, C = rng.randint(40, 80), rng.randint(40, 80)
    add_search(f"stredni {R}x{C} #{i}", rnd_grid(rng, R, C, rng.choice([0.8, 0.9, 0.95])), grp="random")

group("format", "nahodne formatovani bilymi znaky (Valid + hline)")
for i in range(N // 5):
    R, C = rng.randint(1, 6), rng.randint(1, 6)
    g = rnd_grid(rng, R, C, 0.5)
    inp = text_ws(g, rng, [" ", "\t", "\n", "\r\n", "  "])
    add("format", f"test: nahodne bile znaky {R}x{C} #{i}", ["test", "{}"], "ok", "Valid", inp,
        hint="cisla oddelena libovolnymi bilymi znaky vcetne \\r")
    add_search(f"nahodne bile znaky {R}x{C} #{i}", g, cmds=("hline",), inp=inp, grp="format")

group("mutace", "nahodne poskozene obrazky (Invalid / chyba)")
BAD = ["2", "-1", "x", "5", "#", "a1", "-", "9", "3", "z"]
for i in range(N // 5):
    R, C = rng.randint(1, 6), rng.randint(1, 6)
    g = rnd_grid(rng, R, C, 0.5)
    toks = [str(R), str(C)] + [str(x) for row in g for x in row]
    how = rng.choice(["drop", "bad", "rows+1", "cols+1"])
    if how == "drop":
        toks.pop()
    elif how == "bad":
        toks[rng.randint(2, len(toks) - 1)] = rng.choice(BAD)
    elif how == "rows+1":
        toks[0] = str(R + 1)
    else:
        toks[1] = str(C + 1)
    inp = " ".join(toks) + "\n"
    add("mutace", f"test: {how} {R}x{C} #{i}", ["test", "{}"], "invalid", None, inp)
    cmd = rng.choice(["hline", "vline", "square"])
    add("mutace", f"{cmd}: {how} {R}x{C} #{i}", [cmd, "{}"], "error", None, inp,
        hint="hledani na neplatnem obrazku musi skoncit chybou")

# ---------------------------------------------------------------- vykon a velke vstupy
group("perf", "velke obrazky a rychlost")


def big(name, g, manual, cmds=("hline", "vline", "square"), timeout=5, hint="", sev="FAIL"):
    add_search(name, g, manual, cmds=cmds, timeout=timeout, asan=False, grp="perf", hint=hint, sev=sev)


N1 = 1000
big("cerny 1000x1000", gen(N1, N1, lambda r, c: 1), {"hline": "0 0 0 999", "vline": "0 0 999 0", "square": "0 0 999 999"},
    hint="do 5 s (oficialni test 41): zkouset jen velikosti vetsi nez dosud nalezena")
big("bily 1000x1000", gen(N1, N1, lambda r, c: 0), {c: "Not found" for c in ("hline", "vline", "square")})
big("sachovnice 1000x1000", gen(N1, N1, lambda r, c: (r + c) % 2 == 0),
    {"hline": "0 0 0 0", "vline": "0 0 0 0", "square": "0 0 0 0"})
big("ram 1000x1000", gen(N1, N1, lambda r, c: r in (0, 999) or c in (0, 999)),
    {"hline": "0 0 0 999", "vline": "0 0 999 0", "square": "0 0 999 999"})
big("cerny bez [0,0]", gen(N1, N1, lambda r, c: r or c),
    {"hline": "1 0 1 999", "vline": "0 1 999 1", "square": "0 1 998 999"})
big("cerny bez [999,999]", gen(N1, N1, lambda r, c: r != 999 or c != 999), {"square": "0 0 998 998"},
    cmds=("square",))
big("1 x 1000000 cerny", [[1] * 1000000], {"hline": "0 0 0 999999", "vline": "0 0 0 0", "square": "0 0 0 0"},
    hint="velka sirka: staticke pole / int index")
big("1000000 x 1 cerny", [[1] for _ in range(1000000)],
    {"hline": "0 0 0 0", "vline": "0 0 999999 0", "square": "0 0 0 0"})
add("perf", "test: cerny 1000x1000 -> Valid", ["test", "{}"], "ok", "Valid", text(gen(N1, N1, lambda r, c: 1)),
    timeout=5, asan=False)
official_big = park_miller(512, 512, 9, 424242)
big("oficialni nahodny 512x512 (test 40)", official_big, {"square": "346 420 377 451"}, timeout=10)
for seed, d in ((1, 9), (7, 8), (12345, 9)):
    big(f"nahodny 512x512 seed {seed} hustota {d}", park_miller(512, 512, d, seed), None, timeout=10)
# Skryta sada muze mit vetsi obrazek "stejneho druhu" -> jen upozorneni.
SLOW = ("zkousi se kazda velikost od nejvetsi mozne; omez ji delkou cerneho useku doprava a dolu "
        "z leveho horniho rohu (horni a leva strana musi byt cele cerne)")
big("nahodny 1000x1000 hustota 9 do 10 s", park_miller(1000, 1000, 9, 2026), None, cmds=("square",),
    timeout=10, hint=SLOW, sev="WARN")
big("bila diagonala 1000x1000 do 10 s", gen(N1, N1, lambda r, c: r != c or r == 0), {"square": "0 500 499 999"},
    cmds=("square",), timeout=10, hint=SLOW, sev="WARN")


# ======================================================================
# Spousteni
# ======================================================================


def run(binary, args, timeout, vmem=None, env=None):
    def limits():
        if vmem:
            resource.setrlimit(resource.RLIMIT_AS, (vmem, vmem))
    t0 = time.time()
    try:
        p = subprocess.run([binary] + args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout, preexec_fn=limits, env=env)
        return p.returncode, p.stdout, p.stderr, time.time() - t0
    except subprocess.TimeoutExpired as e:
        return "timeout", e.stdout or b"", e.stderr or b"", timeout


def check(kind, exp, rc, out, err):
    """None = OK, jinak popis problemu."""
    if rc == "timeout":
        return "prekrocen casovy limit"
    if rc < 0:
        sig = {11: "SIGSEGV - pristup mimo pamet", 6: "SIGABRT", 8: "SIGFPE"}.get(-rc, "")
        return f"program spadl (signal {-rc} {sig})"
    has_msg = bool(err.strip())
    invalid_line = any(line.lower() == b"invalid" for line in err.splitlines())  # jako grep '^invalid$'
    if kind == "ok":
        if rc != 0:
            return f"navratovy kod {rc}, ocekavan 0"
        if has_msg:
            return "neprazdny stderr pri uspechu"
        if out.lower() != (exp + "\n").lower().encode():
            return "spatny vystup"
    elif kind == "invalid":
        if out:
            return "stdout neni prazdny"
        if not invalid_line:
            return "na stderr chybi radek 'Invalid'"
    elif kind == "error":
        if rc == 0:
            return "navratovy kod 0, ocekavana chyba (nenulovy kod)"
        if not has_msg:
            return "prazdny stderr (chybi chybova hlaska)"
        if any(b > 126 or (b < 32 and b not in (9, 10, 13)) for b in err):
            return "chybova hlaska obsahuje ne-ASCII znaky (oficialni test vyzaduje ASCII)"
    elif kind == "invalid_or_error":
        if out:
            return "stdout neni prazdny"
        if not has_msg:
            return "prazdny stderr"
    elif kind == "help":
        if rc != 0:
            return f"navratovy kod {rc}, ocekavan 0"
        if not out and not err:
            return "zadny text napovedy"
    elif kind == "help_or_error":
        if rc == 0 and not out and not err:
            return "zadny vystup"
    return None


def show(b, limit=300):
    s = b.decode("utf-8", "replace")
    s = s if len(s) <= limit else s[:limit] + f"... ({len(b)} B)"
    return repr(s)


def compile_all(tmp):
    bins, notes, fails = {}, [], []
    steps = [
        ("c23", ["cc", "-std=c23", "-Wall", "-Wextra", "-Werror", "-pedantic"], True,
         "prikaz ze zadani"),
        ("c11", ["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror"], True,
         "prikaz z oficialniho test.sh (bool bez stdbool.h, nullptr, constexpr... v C11 nejsou)"),
    ]
    if "--no-asan" not in OPTS:
        steps.append(("asan", ["cc", "-std=c23", "-g", "-O1", "-fsanitize=address,undefined",
                               "-fno-omit-frame-pointer"], False, "AddressSanitizer + UBSan"))
    for key, flags, required, desc in steps:
        out = os.path.join(tmp, "figsearch_" + key)
        p = subprocess.run(flags + [SRC, "-o", out, "-lm"], capture_output=True, text=True)
        if p.returncode == 0:
            bins[key] = out
        elif required:
            fails.append((key, desc, " ".join(flags), p.stderr.strip()))
        else:
            notes.append(f"{desc}: nelze prelozit, preskakuji ({p.stderr.strip().splitlines()[-1:]})")
    return bins, fails, notes


def materialize(case, tmp, idx):
    path = None
    if case["inp"] is not None:
        path = os.path.join(tmp, f"in{idx}.txt")
        data = case["inp"].encode() if isinstance(case["inp"], str) else case["inp"]
        with open(path, "wb") as f:
            f.write(data)
    args = []
    for a in case["args"]:
        if a == "{}":
            args.append(path)
        elif a == "{missing}":
            args.append(os.path.join(tmp, "neexistujici-soubor.txt"))
        elif a == "{dir}":
            args.append(tmp)
        elif a == "{noperm}":
            os.chmod(path, 0)
            args.append(path)
        else:
            args.append(a)
    return path, args


def save_failed(case, path, idx):
    if path is None:
        return None
    os.makedirs(OUTDIR, exist_ok=True)
    dst = os.path.join(OUTDIR, f"{case['group']}-{idx}.txt")
    try:
        os.chmod(path, 0o644)
        shutil.copyfile(path, dst)
    except OSError:
        return None
    return os.path.relpath(dst, HERE)


def self_check():
    """Orakula musi souhlasit mezi sebou a s oficialnim test.sh."""
    r = random.Random(1)
    for _ in range(300):
        g = rnd_grid(r, r.randint(1, 10), r.randint(1, 10), r.choice([0.5, 0.8, 0.95]))
        if o_square_brute(g) != o_square_fast(g):
            sys.exit("INTERNI CHYBA TESTU: orakula pro square se neshoduji")
    if fmt(o_square_fast(official_big)) != "346 420 377 451":
        sys.exit("INTERNI CHYBA TESTU: generator 512x512 neodpovida oficialnimu test.sh")


def main():
    if not os.path.isfile(SRC):
        sys.exit(f"Nenalezen {SRC}")
    self_check()
    shutil.rmtree(OUTDIR, ignore_errors=True)
    tmp = tempfile.mkdtemp(prefix="figsearch-test-")
    stats = {}  # group -> [pass, fail, warn]
    total_fail = total_warn = 0
    try:
        print(color(BOLD, "== preklad =="))
        bins, cfails, notes = compile_all(tmp)
        for key, desc, flags, err in cfails:
            print(color(RED, "✘") + f" preklad {key} ({desc}):\n    {flags} figsearch.c")
            for line in err.splitlines()[:8]:
                print("    " + line)
            total_fail += 1
        for key in ("c23", "c11"):
            if key in bins:
                print(color(GREEN, "✔") + f" preklad {key} bez varovani")
        for n in notes:
            print(color(YELLOW, "-") + " " + n)
        main_bin = bins.get("c23") or bins.get("c11")
        if not main_bin:
            print(color(RED, "\nProgram nejde prelozit, testy nelze spustit."))
            return 1

        current = None
        shown = {}
        order = list(GROUP_TITLES)
        for idx, case in sorted(enumerate(CASES), key=lambda ic: order.index(ic[1]["group"])):
            g = case["group"]
            if g != current:
                current = g
                print(color(BOLD, f"\n== {GROUP_TITLES[g]} =="))
            st = stats.setdefault(g, [0, 0, 0])
            path, args = materialize(case, tmp, idx)
            rc, out, err, dt = run(main_bin, args, case["timeout"], case["vmem"])
            problem = check(case["kind"], case["exp"], rc, out, err)
            if problem is None:
                st[0] += 1
                if VERBOSE:
                    print(color(GREEN, "✔") + f" {case['name']}  ({dt:.2f} s)")
                elif g == "perf":
                    print(color(GREEN, "✔") + f" {case['name']}  ({dt:.2f} s)")
                if path:
                    os.chmod(path, 0o644)
                    os.remove(path)
                continue
            warn = case["sev"] == "WARN"
            st[2 if warn else 1] += 1
            if warn:
                total_warn += 1
            else:
                total_fail += 1
            shown[g] = shown.get(g, 0) + 1
            if shown[g] > 8:
                if shown[g] == 9:
                    print("    ... dalsi chyby v teto skupine jen pocitam")
                continue
            saved = save_failed(case, path, idx)
            mark = color(YELLOW, "! WARN") if warn else color(RED, "✘")
            print(f"{mark} {case['name']}")
            print(f"    Problem: {problem}")
            if case["hint"]:
                print(f"    Mozna pricina: {case['hint']}")
            shown_args = [saved if (a == path and saved) else a for a in args]
            print("    Spusteni: ./figsearch " + " ".join(repr(a) if (not a or " " in a) else a for a in shown_args))
            if case["kind"] == "ok":
                print(f"    Ocekavano: {case['exp']!r}")
            else:
                print(f"    Ocekavano: {case['kind']}")
            print(f"    Stdout: {show(out)}   Stderr: {show(err)}   Kod: {rc}")
            if path:
                os.chmod(path, 0o644)

        # ASan / UBSan
        if "asan" in bins:
            print(color(BOLD, "\n== pamet: AddressSanitizer + UndefinedBehaviorSanitizer =="))
            env = dict(os.environ, ASAN_OPTIONS="detect_leaks=1:allocator_may_return_null=1:max_allocation_size_mb=1024",
                       UBSAN_OPTIONS="print_stacktrace=1")
            st = stats.setdefault("asan", [0, 0, 0])
            GROUP_TITLES["asan"] = "pamet: ASan/UBSan"
            bad = 0
            for idx, case in enumerate(CASES):
                if not case["asan"]:
                    continue
                path, args = materialize(case, tmp, idx)
                rc, out, err, _ = run(bins["asan"], args, 20, None, env)
                # jen skutecne chyby; "WARNING: AddressSanitizer failed to allocate" = spravne odmitnuty malloc
                found = [m for m in (b"ERROR: AddressSanitizer", b"ERROR: LeakSanitizer", b"runtime error:")
                         if m in err]
                if rc == "timeout" or (isinstance(rc, int) and rc < 0) or found:
                    st[1] += 1
                    total_fail += 1
                    bad += 1
                    if bad <= 6:
                        saved = save_failed(case, path, idx)
                        print(color(RED, "✘") + f" {case['name']}")
                        print("    Spusteni: ./figsearch " + " ".join(saved if a == path and saved else str(a) for a in args))
                        lines = [l for l in err.decode("utf-8", "replace").splitlines()
                                 if "ERROR" in l or "runtime error" in l or "SUMMARY" in l or " #0 " in l or " #1 " in l]
                        for l in lines[:5]:
                            print("    " + l.strip())
                else:
                    st[0] += 1
                if path:
                    os.chmod(path, 0o644)
            if bad == 0:
                print(color(GREEN, "✔") + f" {st[0]} behu bez chyb pameti, unikuu a nedefinovaneho chovani")
            elif bad > 6:
                print(f"    ... a dalsich {bad - 6} behu s chybou")
            print("    (prekladano s -g: v hlaseni je cislo radku figsearch.c)")

        # Valgrind
        if "--no-valgrind" not in OPTS:
            print(color(BOLD, "\n== pamet: valgrind (jako oficialni test 58) =="))
            GROUP_TITLES["valgrind"] = "pamet: valgrind"
            st = stats.setdefault("valgrind", [0, 0, 0])
            if not shutil.which("valgrind"):
                print(color(YELLOW, "-") + " valgrind neni nainstalovan: sudo apt install valgrind")
            else:
                files = {
                    "platny priklad": text(EXAMPLE), "1x1": "1 1\n1\n", "jeden radek": "1 4\n1 1 0 1\n",
                    "jeden sloupec": "4 1\n1\n1\n0\n1\n", "nahodny 7x9": text(rnd_grid(random.Random(5), 7, 9, 0.8)),
                    "bily": text(WHITE), "spatna hlavicka": "abc\n", "spatny pixel uprostred": "3 3\n1 1 1\n1 2 1\n1 1 1\n",
                    "chybi pixely": "3 3\n1 1 1\n1 1\n", "prazdny": "", "zaporny rozmer": "-3 3\n1\n",
                }
                runs = []
                for desc, inp in files.items():
                    p = os.path.join(tmp, "vg-" + desc.replace(" ", "_") + ".txt")
                    with open(p, "w") as f:
                        f.write(inp)
                    for cmd in ("test", "hline", "vline", "square"):
                        runs.append((f"{cmd} {desc}", [cmd, p], inp))
                runs += [("neexistujici soubor", ["hline", os.path.join(tmp, "nic.txt")], None),
                         ("bez argumentu", [], None), ("--help", ["--help"], None),
                         ("neznamy prikaz", ["circle", "x"], None)]
                bad = 0
                for desc, args, inp in runs:
                    log = os.path.join(tmp, "vg.log")
                    try:
                        p = subprocess.run(["valgrind", "-q", f"--log-file={log}", "--leak-check=full",
                                            "--show-leak-kinds=all", "--errors-for-leak-kinds=all",
                                            "--error-exitcode=99", main_bin] + args,
                                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
                        rc = p.returncode
                    except subprocess.TimeoutExpired:
                        rc = "timeout"
                    if rc == 99 or rc == "timeout":
                        st[1] += 1
                        total_fail += 1
                        bad += 1
                        print(color(RED, "✘") + f" {desc}")
                        if inp is not None:
                            os.makedirs(OUTDIR, exist_ok=True)
                            with open(os.path.join(OUTDIR, f"valgrind-{bad}.txt"), "w") as f:
                                f.write(inp)
                            print(f"    Vstup: test-full-results/valgrind-{bad}.txt")
                        with open(log, errors="replace") as f:
                            lines = [l.split("== ", 1)[-1].rstrip() for l in f
                                     if any(k in l for k in ("Invalid", "uninitialised", "Conditional", "lost",
                                                             "still reachable", "free(", "Mismatched", " at ", " by "))]
                        for l in lines[:5]:
                            print("    " + l)
                    else:
                        st[0] += 1
                if bad == 0:
                    print(color(GREEN, "✔") + f" {st[0]} behu bez chyb a unikuu pameti (vcetne chybovych cest)")

        # Souhrn
        print(color(BOLD, "\nSouhrn:"))
        for g, (ok, fail, warn) in stats.items():
            c = RED if fail else (YELLOW if warn else GREEN)
            extra = f", {warn} upozorneni" if warn else ""
            print(f"    {color(c, f'{ok:4d}/{ok + fail + warn:<4d}')} {GROUP_TITLES[g]}{extra}")
        print(f"\nChyby (FAIL): {total_fail}   Upozorneni (WARN): {total_warn}")
        if os.path.isdir(OUTDIR):
            print(f"Vstupy neuspesnych testu: {os.path.relpath(OUTDIR, HERE)}/")
        if total_fail == 0:
            print(color(GREEN, "Vse hodnocene proslo."))
        return 1 if total_fail else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
