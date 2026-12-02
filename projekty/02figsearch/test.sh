#!/bin/sh
# Self-check for CRLF line endings; first crlf_probe=LF<LF> then single-line with if-statement checking it
crlf_probe=LF
if [ "$crlf_probe" != LF ]; then printf '%s\n' "POZOR: Skript $0 ma ukonceni radku CRLF (pravdepodobne prevzato z Windows)." "Nejprve prekonvertujte skript: dos2unix $0" "Potom ho opet spustte: sh $0" >&2; exit 1; fi # single line on purpose

# Test script for IZP 2026/27 proj2 (figsearch).
# Date: 2026-11-23
# Run: sh test.sh
export POSIXLY_CORRECT=y
export LC_ALL=C

cd -- "$(dirname -- "$0")" || exit 1

die()
{
    echo "$@" >&2
    exit 1
}

# Check if software under test exists.
if ! [ -f figsearch.c ]; then
    die "File figsearch.c not found. Place it in the same directory as $0."
fi

# Check required tools and compile SUT.
for tool in gcc timeout diff tr sed tail od head awk grep mktemp; do
    command -v "$tool" >/dev/null 2>&1 || die "Required tool not found: $tool"
done
gcc -std=c23 -Wall -Wextra -Werror -pedantic -o figsearch figsearch.c || die "Compilation failed."

# Keep files of failed tests for manual inspection and repeated execution.
# A separate directory prevents overwriting files from a previous run.
TESTDIR=$(mktemp -d ./test-results-XXXXXX) || die "Cannot create test directory."
passed=0
failed=0
skipped=0
points=0     # gained points in hundredths
maxpoints=0  # all points in hundredths
groups=
group=

# Limits of one execution: time in seconds, virtual memory in KiB (empty=no limit).
limit_time=3
limit_vmem=

# $1 file with expected stdout, or !error, !invalid, !help
# $2-... SUT arguments
# Result: 0=test passed, 1=test failed. Sets status for diagnostics.
run_test()
{
    local stdoutref="$1"
    shift

    (ulimit -f 128; [ -n "$limit_vmem" ] && ulimit -v "$limit_vmem"
     exec timeout -k 1s "$limit_time" ./figsearch "$@") \
        </dev/null >"$TESTDIR/test-stdout.tmp" 2>"$TESTDIR/test-stderr.tmp"
    status=$?

    # Reject timeout, execution failures and signals in all cases.
    [ "$status" -lt 124 ] || return 1

    case "$stdoutref" in
    '!error')
        # Nonzero exit status and an ASCII message on stderr. Do not compare stdout.
        [ "$status" -gt 0 ] || return 1
        local message
        local nonascii
        message=$(tr -d '[:space:]' <"$TESTDIR/test-stderr.tmp")
        nonascii=$(tr -d '\11\12\15\40-\176' <"$TESTDIR/test-stderr.tmp")
        [ -n "$message" ] && [ -z "$nonascii" ]
        return $?
        ;;
    '!invalid')
        # Invalid on stderr, nothing on stdout. Exit status is not specified.
        [ ! -s "$TESTDIR/test-stdout.tmp" ] || return 1
        grep -qi '^invalid$' "$TESTDIR/test-stderr.tmp"
        return $?
        ;;
    '!help')
        # Exit status 0 and some text (stdout or stderr).
        [ "$status" -eq 0 ] || return 1
        [ -s "$TESTDIR/test-stdout.tmp" ] || [ -s "$TESTDIR/test-stderr.tmp" ]
        return $?
        ;;
    esac

    [ "$status" -eq 0 ] && [ ! -s "$TESTDIR/test-stderr.tmp" ] || return 1

    # The output line must end with LF.
    local lastbyte
    lastbyte=$(tail -c 1 "$TESTDIR/test-stdout.tmp" | od -An -tu1 | tr -d '[:space:]')
    [ "$lastbyte" = 10 ] || return 1

    # Ignore ASCII letter case (Valid, Not found), but preserve spaces.
    tr 'A-Z' 'a-z' <"$stdoutref" >"$TESTDIR/test-expected-lower.tmp"
    tr 'A-Z' 'a-z' <"$TESTDIR/test-stdout.tmp" >"$TESTDIR/test-stdout-lower.tmp"
    diff "$TESTDIR/test-expected-lower.tmp" "$TESTDIR/test-stdout-lower.tmp" >/dev/null
}

# Colored terminal output.
GREEN=
RED=
YELLOW=
BOLD=
RESET=
if [ -t 1 ]; then
    GREEN="\033[1;32m"
    RED="\033[1;31m"
    YELLOW="\033[1;33m"
    BOLD="\033[1m"
    RESET="\033[0m"
fi

# $1 points in hundredths
# Result: points printed as a decimal number with two decimal places.
fmt_points()
{
    printf '%d.%02d' $(($1 / 100)) $(($1 % 100))
}

# $1 points as a decimal number (e.g. 0.25)
# Result: points in hundredths on stdout.
to_hundredths()
{
    awk -v p="$1" 'BEGIN { printf "%d", p * 100 + 0.5 }'
}

# $1 group id (one word)
# $2 group title
# Starts a group of test cases; points are summed per group.
test_group()
{
    group="$1"
    groups="$groups $1"
    eval "group_title_$1=\"\$2\" group_points_$1=0 group_max_$1=0"
    printf '\n%b== %s ==%b\n' "$BOLD" "$2" "$RESET"
}

# $1 points in hundredths gained
# $2 points in hundredths possible
add_points()
{
    points=$((points + $1))
    maxpoints=$((maxpoints + $2))
    eval "group_points_$group=\$((group_points_$group + $1))"
    eval "group_max_$group=\$((group_max_$group + $2))"
}

# $1 file to print (at most 12 lines of at most 72 characters)
show_file()
{
    head -n 12 "$1" | cut -c 1-72 | sed 's/^/        /'
    [ "$(wc -l <"$1")" -gt 12 ] && echo "        ..."
}

# $1 test id
# $2 points (e.g. 0.25)
# $3 test description
# $4 hint shown on failure: what is probably wrong
# $5 input content (with \n for line breaks), or @FILE for an existing file
# $6 expected output (with \n), or !error (nonzero exit status and a message
#    on stderr), !invalid (Invalid on stderr), !help (exit status 0 and a text)
# $7-... SUT arguments; {} is replaced with the input file name
# Result: 0=test passed, 1=test failed.
test_case()
{
    local id="$1"
    local pts
    pts=$(to_hundredths "$2")
    local desc="$3"
    local hint="$4"
    local inputfile="$TESTDIR/test-input-${id}.txt"
    local inputcontent="$5"
    local expectedfile="$TESTDIR/test-expected-${id}.tmp"
    local expectedcontent="$6"
    shift 6
    case "$inputcontent" in
    @*) inputfile=${inputcontent#@} ;;
    *) printf '%b' "$inputcontent" >"$inputfile" ;;
    esac

    # Replace {} with the input file name.
    local arg
    for arg do
        shift
        [ "$arg" = '{}' ] && arg="$inputfile"
        set -- "$@" "$arg"
    done

    case "$expectedcontent" in
    !*) run_test "$expectedcontent" "$@" ;;
    *)
        printf '%b' "$expectedcontent" >"$expectedfile"
        run_test "$expectedfile" "$@"
        ;;
    esac
    local result=$?

    if [ "$result" -eq 0 ]; then
        printf '%b✔%b [%s] %s\n' "$GREEN" "$RESET" "$(fmt_points "$pts")" "$desc"
        case "$inputfile" in "$TESTDIR"/*) rm -f "$inputfile" ;; esac
        rm -f "$expectedfile"
        passed=$((passed + 1))
        add_points "$pts" "$pts"
    else
        printf '%b✘%b [0.00/%s] %s\n' "$RED" "$RESET" "$(fmt_points "$pts")" "$desc"
        [ -n "$hint" ] && printf '    %bMozna pricina:%b %s\n' "$YELLOW" "$RESET" "$hint"
        case "$inputcontent" in
        @*)
            echo "    Input: $inputfile (generated)"
            head -n 1 "$inputfile" | sed 's/^/        /'
            echo "        ..."
            ;;
        *)
            echo "    Input: $inputfile"
            show_file "$inputfile"
            ;;
        esac
        printf '    Execution:\n        ./figsearch'
        for arg do printf " '%s'" "$arg"; done
        printf '\n    Expected:\n'
        case "$expectedcontent" in
        '!error') echo "        Nonzero exit status and an ASCII error message on stderr." ;;
        '!invalid') echo "        Invalid on stderr, empty stdout." ;;
        '!help') echo "        Exit status 0 and a help text." ;;
        *)
            sed 's/^/        /' <"$expectedfile"
            echo "        Exit status 0; empty stderr; the line ends with LF."
            ;;
        esac
        echo "    Actual stdout:"
        show_file "$TESTDIR/test-stdout.tmp"
        printf '\n    Actual stderr:\n'
        show_file "$TESTDIR/test-stderr.tmp"
        printf '\n    Exit status: %s' "$status"
        if [ "$status" -eq 124 ] || [ "$status" -eq 137 ]; then
            printf ' (time limit %s s exceeded)' "$limit_time"
        elif [ "$status" -gt 128 ]; then
            printf ' (killed by signal %s)' $((status - 128))
        fi
        echo
        mv "$TESTDIR/test-stdout.tmp" "$TESTDIR/test-stdout-${id}.tmp"
        mv "$TESTDIR/test-stderr.tmp" "$TESTDIR/test-stderr-${id}.tmp"
        failed=$((failed + 1))
        add_points 0 "$pts"
    fi
    rm -f "$TESTDIR/test-stdout.tmp" "$TESTDIR/test-stderr.tmp" \
        "$TESTDIR/test-expected-lower.tmp" "$TESTDIR/test-stdout-lower.tmp"
    return "$result"
}

# $1 test id
# $2 points (e.g. 0.25)
# $3 test description
# $4... input files; each one is run with test, hline, vline and square
# Runs valgrind (if available) and requires no memory errors and no leaks.
memcheck_case()
{
    local id="$1"
    local pts
    pts=$(to_hundredths "$2")
    local desc="$3"
    shift 3
    if ! command -v valgrind >/dev/null 2>&1; then
        printf '%b-%b [-/%s] %s (preskoceno: valgrind neni k dispozici)\n' \
            "$YELLOW" "$RESET" "$(fmt_points "$pts")" "$desc"
        skipped=$((skipped + 1))
        add_points 0 "$pts"
        return 0
    fi
    local log
    local file
    local cmd
    local rc
    local n=0
    local result=0
    local faillogs=
    for file do
        for cmd in test hline vline square; do
            n=$((n + 1))
            log="$TESTDIR/test-valgrind-${id}-${n}.log"
            timeout -k 1s 30s valgrind -q --log-file="$log" --leak-check=full \
                --show-leak-kinds=all --errors-for-leak-kinds=all --error-exitcode=99 \
                ./figsearch "$cmd" "$file" </dev/null >/dev/null 2>&1
            rc=$?
            if [ "$rc" -eq 99 ] || [ "$rc" -ge 124 ]; then
                result=1
                faillogs="$faillogs $log"
                printf '%s\n' "./figsearch $cmd $file" >"$log.cmd"
            else
                rm -f "$log"
            fi
        done
    done
    if [ "$result" -eq 0 ]; then
        printf '%b✔%b [%s] %s\n' "$GREEN" "$RESET" "$(fmt_points "$pts")" "$desc"
        passed=$((passed + 1))
        add_points "$pts" "$pts"
    else
        printf '%b✘%b [0.00/%s] %s\n' "$RED" "$RESET" "$(fmt_points "$pts")" "$desc"
        printf '    %bMozna pricina:%b %s\n' "$YELLOW" "$RESET" \
            "neuvolnena pamet, chybejici fclose, cteni mimo alokovane pole nebo neinicializovana hodnota"
        for log in $faillogs; do
            echo "    Execution: valgrind --leak-check=full --show-leak-kinds=all $(cat "$log.cmd")"
            echo "    Valgrind log: $log"
            grep -E 'Invalid (read|write)|uninitialised|Conditional jump|lost in loss|still reachable|Mismatched|free\(\)' "$log" \
                | sed 's/^==[0-9]*== */        /' | head -n 4
            rm -f "$log.cmd"
        done
        failed=$((failed + 1))
        add_points 0 "$pts"
    fi
    return "$result"
}

# $1 rows, $2 cols, $3 density 0-10, $4 seed
# Prints a pseudorandom bitmap.
# srand/rand differ between awk implementations (gawk, mawk, busybox), so the
# generator is a Park-Miller LCG; x * 16807 < 2^46 is exact in every awk.
gen_bitmap()
{
    awk -v R="$1" -v C="$2" -v D="$3" -v SEED="$4" 'BEGIN {
        print R, C
        x = SEED % 2147483647
        if (x <= 0)
            x += 2147483646
        for (i = 0; i < R; i++) {
            row = ""
            for (j = 0; j < C; j++) {
                x = (x * 16807) % 2147483647
                row = row (j == 0 ? "" : " ") (x % 100 < D * 10 ? 1 : 0)
            }
            print row
        }
    }'
}

# -----------------------------
# Test cases. The hidden test suite contains more cases of the same kind.
# Points only indicate what is missing; the final evaluation may differ.
# -----------------------------

EXAMPLE="4 5\n0 0 1 1 1\n0 0 1 0 1\n1 0 1 1 1\n1 1 1 1 1\n"
WHITE="3 4\n0 0 0 0\n0 0 0 0\n0 0 0 0\n"

test_group test "test: kontrola formatu obrazku"

test_case 1 0.25 "platny obrazek ze zadani" \
"Valid se tiskne na stdout a program konci s navratovym kodem 0" \
"$EXAMPLE" "Valid\n" test {}

test_case 2 0.25 "libovolne bile znaky (vse na jednom radku, tabulatory, bez LF na konci)" \
"radky obrazku nejsou dane koncem radku, ale poctem sloupcu; cteni po radcich nebo po znacich ' '" \
"2   3\t1 1\t1 0\n1   0" "Valid\n" test {}

test_case 3 0.25 "obrazek o jednom radku" \
"rozmer 1 je platny: obrazek muze mit jediny radek nebo sloupec" \
"1 5\n0 1 1 1 0\n" "Valid\n" test {}

test_case 4 0.25 "hodnota pixelu 2" \
"pixel smi byt jen 0 nebo 1" \
"2 2\n0 1\n2 0\n" "!invalid" test {}

test_case 5 0.25 "nenumericky znak mezi pixely" \
"chybi kontrola navratove hodnoty fscanf" \
"2 2\n0 1\nx 0\n" "!invalid" test {}

test_case 6 0.25 "chybejici pixely" \
"chybi kontrola, ze soubor obsahuje vsech radky*sloupce pixelu (EOF)" \
"3 3\n1 1 1\n1 0 1\n1 1\n" "!invalid" test {}

test_case 7 0.25 "zaporny rozmer" \
"chybi kontrola rozmeru pred alokaci" \
"-2 2\n1 1\n1 1\n" "!invalid" test {}

test_case 8 0.25 "prazdny soubor" \
"chybi kontrola, ze se podarilo nacist rozmery" \
"" "!invalid" test {}

test_group hline "hline: nejdelsi vodorovna usecka"

test_case 11 0.25 "priklad ze zadani" "" \
"$EXAMPLE" "3 0 3 4\n" hline {}

test_case 12 0.25 "vice stejne dlouhych usecek: prvni podle radku, pak sloupce" \
"pri shode delky se nalezena usecka nesmi prepsat (porovnani > misto >=)" \
"3 5\n0 0 0 1 1\n1 1 0 1 1\n0 0 0 0 0\n" "0 3 0 4\n" hline {}

test_case 13 0.25 "usecka konci v poslednim sloupci" \
"usecka na konci radku se nezapocita (zpracovani az po nalezeni bileho pixelu)" \
"3 4\n1 0 0 0\n0 1 1 1\n1 1 0 0\n" "1 1 1 3\n" hline {}

test_case 14 0.25 "usecka nepokracuje pres konec radku" \
"usecka se spojuje s pixely na zacatku dalsiho radku (souvisle pole bez kontroly sloupce)" \
"2 3\n0 1 1\n1 0 0\n" "0 1 0 2\n" hline {}

test_case 15 0.25 "obrazek s jinym poctem radku a sloupcu" \
"zamenene radky a sloupce (rozmery, indexy nebo poradi souradnic)" \
"2 5\n0 0 0 0 0\n0 1 1 1 1\n" "1 1 1 4\n" hline {}

test_case 16 0.25 "zadny cerny pixel" \
"obrazek bez cerneho pixelu: tiskne se Not found (na stdout, navratovy kod 0)" \
"$WHITE" "Not found\n" hline {}

test_group vline "vline: nejdelsi svisla usecka"

test_case 21 0.25 "priklad ze zadani" "" \
"$EXAMPLE" "0 2 3 2\n" vline {}

test_case 22 0.25 "vice stejne dlouhych usecek: prvni podle radku, pak sloupce" \
"prvni je usecka s nejmensim indexem radku, ne sloupce (prochazeni po sloupcich)" \
"3 4\n0 0 0 1\n1 0 0 1\n1 0 0 0\n" "0 3 1 3\n" vline {}

test_case 23 0.25 "usecka konci v poslednim radku" \
"usecka na konci sloupce se nezapocita (zpracovani az po nalezeni bileho pixelu)" \
"4 3\n1 0 0\n0 1 0\n0 1 1\n0 1 0\n" "1 1 3 1\n" vline {}

test_case 24 0.25 "usecka nepokracuje pres konec sloupce" \
"usecka se spojuje s pixely na zacatku dalsiho sloupce" \
"3 2\n0 1\n1 0\n1 0\n" "1 0 2 0\n" vline {}

test_case 25 0.25 "obrazek s jinym poctem radku a sloupcu" \
"zamenene radky a sloupce (rozmery, indexy nebo poradi souradnic)" \
"5 2\n0 0\n0 1\n0 1\n0 1\n0 1\n" "1 1 4 1\n" vline {}

test_case 26 0.25 "zadny cerny pixel" \
"obrazek bez cerneho pixelu: tiskne se Not found (na stdout, navratovy kod 0)" \
"$WHITE" "Not found\n" vline {}

test_group square "square: nejvetsi ctverec"

gen_bitmap 512 512 9 424242 >"$TESTDIR/test-input-big.txt"
awk 'BEGIN { n = 1000; print n, n
    for (i = 0; i < n; i++) { row = "1"; for (j = 1; j < n; j++) row = row " 1"; print row } }' \
    >"$TESTDIR/test-input-black.txt"

test_case 31 0.25 "priklad ze zadani" "" \
"$EXAMPLE" "0 2 2 4\n" square {}

test_case 32 0.25 "jediny cerny pixel je ctverec 1x1" \
"ctverec velikosti 1 se nehleda nebo se tiskne Not found" \
"3 3\n0 0 0\n0 0 1\n0 0 0\n" "1 2 1 2\n" square {}

test_case 33 0.25 "plny ctverec je ctverec (rozhoduje obvod, ne vnitrek)" \
"ctverec se hleda jen jako obvod s bilym vnitrkem" \
"6 8\n1 1 1 0 0 0 0 0\n1 0 1 0 1 1 1 1\n1 1 1 0 1 1 1 1\n0 0 0 0 1 1 1 1\n0 0 0 0 1 1 1 1\n0 0 0 0 0 0 0 0\n" "1 4 4 7\n" square {}

test_case 34 0.25 "castecne duty ctverec je ctverec" \
"ctverec se hleda jen s bilym vnitrkem nebo jen jako plne cerny" \
"7 7\n1 1 1 1 1 0 0\n1 0 1 0 1 0 0\n1 1 0 0 1 0 0\n1 0 0 1 1 0 0\n1 1 1 1 1 0 0\n0 0 0 0 0 1 1\n0 0 0 0 0 1 1\n" "0 0 4 4\n" square {}

test_case 35 0.25 "preruseny obvod neni ctverec" \
"kontroluji se jen nektere strany nebo rohy ctverce" \
"4 4\n1 1 1 1\n1 0 0 1\n1 0 0 1\n1 1 0 1\n" "0 0 0 0\n" square {}

test_case 36 0.25 "obvod obdelniku neni ctverec" \
"kontroluje se jen horni a leva strana nebo se hleda obdelnik" \
"3 5\n1 1 1 1 1\n1 0 0 0 1\n1 1 1 1 1\n" "0 0 0 0\n" square {}

test_case 37 0.25 "vice stejne velkych ctvercu: prvni podle radku, pak sloupce" \
"pri shode velikosti se nalezeny ctverec nesmi prepsat" \
"3 5\n0 0 0 1 1\n1 1 0 1 1\n1 1 0 0 0\n" "0 3 1 4\n" square {}

test_case 38 0.25 "ctverec na poslednim radku obrazku s jinym poctem radku a sloupcu" \
"chybna mez cyklu nebo pomocne pole prenasi informaci z konce radku na zacatek dalsiho" \
"6 3\n1 1 0\n1 0 0\n1 1 1\n1 1 1\n1 0 1\n1 1 1\n" "3 0 5 2\n" square {}

test_case 39 0.25 "zadny cerny pixel" \
"obrazek bez cerneho pixelu: tiskne se Not found (na stdout, navratovy kod 0)" \
"$WHITE" "Not found\n" square {}

keep_big=
keep_black=
limit_time=10
test_case 40 0.25 "velky nahodny obrazek 512x512" \
"staticke pole s omezenou velikosti, preteceni indexu nebo prilis pomaly algoritmus" \
"@$TESTDIR/test-input-big.txt" "346 420 377 451\n" square {} || keep_big=y

limit_time=5
test_case 41 0.25 "efektivita: cerny obrazek 1000x1000 do 5 s" \
"vyprsel-li cas: algoritmus zkousi vsechny velikosti ctvercu (O(n^4)), staci zkouset jen vetsi nez dosud nalezeny; jiny vysledek: viz test vyplneneho ctverce" \
"@$TESTDIR/test-input-black.txt" "0 0 999 999\n" square {} || keep_black=y
limit_time=3

test_group errors "chyby: chybove stavy a pamet"

test_case 51 0.10 "napoveda --help" \
"--help ma vytisknout napovedu a skoncit uspesne (i bez dalsich argumentu)" \
"" "!help" --help

test_case 52 0.10 "bez argumentu" \
"chybi kontrola poctu argumentu (argc)" \
"" "!error"

test_case 53 0.10 "neznamy prikaz" \
"neznamy prikaz se nehlasi jako chyba" \
"$EXAMPLE" "!error" circle {}

test_case 54 0.10 "chybi jmeno souboru" \
"chybi kontrola poctu argumentu (argc)" \
"" "!error" hline

test_case 55 0.20 "neexistujici soubor" \
"chybi kontrola navratove hodnoty fopen" \
"" "!error" hline "$TESTDIR/neexistujici-soubor.txt"

test_case 56 0.20 "hledani v neplatnem obrazku" \
"hline/vline/square na neplatnem obrazku musi skoncit chybou" \
"3 3\n1 1 1\n1 2 1\n1 1 1\n" "!error" square {}

limit_vmem=50000
test_case 57 0.20 "nedostatek pameti pro obrazek 1000000x100" \
"chybi kontrola navratove hodnoty malloc" \
"1000000 100\n1 0 1\n" "!error" hline {}
limit_vmem=

printf "$EXAMPLE" >"$TESTDIR/test-input-memcheck1.txt"
printf '3 3\n1 1 1\n1 2 1\n' >"$TESTDIR/test-input-memcheck2.txt"
memcheck_case 58 0.25 "valgrind: bez pametovych chyb a uniku (platny i neplatny obrazek)" \
    "$TESTDIR/test-input-memcheck1.txt" "$TESTDIR/test-input-memcheck2.txt" &&
    rm -f "$TESTDIR"/test-input-memcheck*.txt
[ -n "$keep_big" ] || rm -f "$TESTDIR/test-input-big.txt"
[ -n "$keep_black" ] || rm -f "$TESTDIR/test-input-black.txt"

# Summary per group shows which part of the project is missing or wrong.
printf '\n%bSouhrn:%b\n' "$BOLD" "$RESET"
for g in $groups; do
    eval "title=\$group_title_$g gp=\$group_points_$g gm=\$group_max_$g"
    color=$GREEN
    [ "$gp" -lt "$gm" ] && color=$RED
    printf '    %b%5s/%-5s%b %s\n' "$color" "$(fmt_points "$gp")" "$(fmt_points "$gm")" "$RESET" "$title"
done

# Return failure if any test failed, not only the last one.
printf '\nPassed: %s, failed: %s, skipped: %s\n' "$passed" "$failed" "$skipped"
printf 'Points: %s/%s\n' "$(fmt_points "$points")" "$(fmt_points "$maxpoints")"
if [ "$failed" -eq 0 ] && [ "$skipped" -eq 0 ]; then
    rmdir "$TESTDIR"
    exit 0
fi
printf 'Files of failed tests: %s\n' "$TESTDIR"
exit 1
