#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <ctype.h>
#include <string.h>

typedef struct {
    /* Souradnice jsou vzdy v poradi radek, sloupec. */
    size_t radek;
    size_t sloupec;
} Souradnice;

typedef struct {
    size_t vyska;
    size_t sirka;
    /* Pixely jsou ulozene po radcich jako jedna souvisla oblast pameti. */
    unsigned char *pixely;
} Obrazek;

/* Alokace a uvolneni pixelu; obrazek musi byt prazdna struktura. */
static bool alokuj_obraz(Obrazek *obrazek, size_t vyska, size_t sirka);
static void uvolni_obraz(Obrazek *obrazek);

/* Nacteni bitmapy vcetne kontroly formatu souboru. */
static bool nacti_obraz(Obrazek *obrazek, const char *nazev_souboru);

/* Ziskani hodnoty pixelu na souradnicich radek, sloupec. */
static bool ziskej_pixel(const Obrazek *obrazek, size_t radek, size_t sloupec,
                         unsigned char *pixel);

/* Hledani utvaru; pri uspechu funkce ulozi krajni body do parametru. */
static bool najdi_vodorovnou_usecku(const Obrazek *obrazek,
                                    Souradnice *zacatek, Souradnice *konec);
static bool najdi_svislou_usecku(const Obrazek *obrazek, Souradnice *zacatek,
                                 Souradnice *konec);
static bool najdi_ctverec(const Obrazek *obrazek, Souradnice *zacatek,
                          Souradnice *konec);

static void vypis_napovedu(void);

static bool nacti_rozmer(FILE *soubor, size_t *rozmer);
static bool nacti_pixel(FILE *soubor, unsigned char *pixel);
static bool konec_souboru(FILE *soubor);
static size_t delka_cerneho_useku(const Obrazek *obrazek, size_t radek,
                                  size_t sloupec, size_t posun_radku,
                                  size_t posun_sloupce, size_t maximum);
static bool obvod_ctverce_je_cerny(const Obrazek *obrazek, size_t radek,
                                  size_t sloupec, size_t strana);

/* Preteceni vyska * sirka se kontroluje pred alokaci; calloc vynuluje
   pixely. */
static bool alokuj_obraz(Obrazek *obrazek, size_t vyska, size_t sirka)
{
    /* Pred nasobenim hlidame, ze pocet pixelu nepretece pres SIZE_MAX. */
    if (obrazek == NULL || vyska == 0 || sirka == 0 ||
        vyska > SIZE_MAX / sirka) {
        return false;
    }

    size_t pocet_pixelu = vyska * sirka;
    obrazek->pixely = calloc(pocet_pixelu, sizeof *obrazek->pixely);
    if (obrazek->pixely == NULL) {
        obrazek->vyska = 0;
        obrazek->sirka = 0;
        return false;
    }

    obrazek->vyska = vyska;
    obrazek->sirka = sirka;
    return true;
}

/* Po uvolneni nastavi ukazatel na NULL, opakovane volani je bezpecne. */
static void uvolni_obraz(Obrazek *obrazek)
{
    if (obrazek != NULL) {
        free(obrazek->pixely);
        obrazek->vyska = 0;
        obrazek->sirka = 0;
        obrazek->pixely = NULL;
    }
}

/* Pixely lezi po radcich v jednom poli: index = radek * sirka + sloupec. */
static bool ziskej_pixel(const Obrazek *obrazek, size_t radek, size_t sloupec,
                         unsigned char *pixel)
{
    /* Neplatna souradnice nesmi vest k pristupu mimo alokovane pole. */
    if (obrazek == NULL || obrazek->pixely == NULL || pixel == NULL ||
        radek >= obrazek->vyska || sloupec >= obrazek->sirka) {
        return false;
    }

    size_t index = radek * obrazek->sirka + sloupec;
    *pixel = obrazek->pixely[index];
    return true;
}

/* Prochazi po radcich; pri shode delky se nejlepsi neprepise (>),
   takze zustane usecka nejblize levemu hornimu rohu. */
static bool najdi_vodorovnou_usecku(const Obrazek *obrazek,
                                    Souradnice *zacatek, Souradnice *konec)
{
    if (obrazek == NULL || obrazek->pixely == NULL || zacatek == NULL ||
        konec == NULL || obrazek->vyska == 0 || obrazek->sirka == 0) {
        return false;
    }

    size_t nejdelsi_delka = 0;
    Souradnice nejlepsi_zacatek = {0};
    Souradnice nejlepsi_konec = {0};

    /* Po kazdem radku se aktualni usecka pocita znovu od nuly. */
    for (size_t radek = 0; radek < obrazek->vyska; radek++) {
        size_t aktualni_delka = 0;
        size_t zacatek_usecky = 0;

        for (size_t sloupec = 0; sloupec < obrazek->sirka; sloupec++) {
            unsigned char pixel;
            if (!ziskej_pixel(obrazek, radek, sloupec, &pixel)) {
                return false;
            }

            if (pixel == 1) {
                /* Prvni cerna bunka po bile urci zacatek aktualni usecky. */
                if (aktualni_delka == 0) {
                    zacatek_usecky = sloupec;
                }
                aktualni_delka++;

                /* Ukladame jen prisne delsi vysledek, aby zustala prvni shoda. */
                if (aktualni_delka > nejdelsi_delka) {
                    nejdelsi_delka = aktualni_delka;
                    nejlepsi_zacatek = (Souradnice){radek, zacatek_usecky};
                    nejlepsi_konec = (Souradnice){radek, sloupec};
                }
            } else {
                aktualni_delka = 0;
            }
        }
    }

    if (nejdelsi_delka == 0) {
        return false;
    }

    *zacatek = nejlepsi_zacatek;
    *konec = nejlepsi_konec;
    return true;
}

/* Stejny princip jako u vodorovne usecky, jen se prochazi po sloupcich. */
static bool najdi_svislou_usecku(const Obrazek *obrazek, Souradnice *zacatek,
                                 Souradnice *konec)
{
    if (obrazek == NULL || obrazek->pixely == NULL || zacatek == NULL ||
        konec == NULL || obrazek->vyska == 0 || obrazek->sirka == 0) {
        return false;
    }

    size_t nejdelsi_delka = 0;
    Souradnice nejlepsi_zacatek = {0};
    Souradnice nejlepsi_konec = {0};

    for (size_t sloupec = 0; sloupec < obrazek->sirka; sloupec++) {
        size_t aktualni_delka = 0;
        size_t zacatek_usecky = 0;

        for (size_t radek = 0; radek < obrazek->vyska; radek++) {
            unsigned char pixel;
            if (!ziskej_pixel(obrazek, radek, sloupec, &pixel)) {
                return false;
            }

            if (pixel == 1) {
                if (aktualni_delka == 0) {
                    zacatek_usecky = radek;
                }
                aktualni_delka++;

                /* Sloupce prochazime zleva doprava. Pri stejnem radku zacatku
                   je tedy aktualni usecka vzdy pozdejsi a nema prepsat shodu.
                   Pri stejne delce muze vyhrat jen usecka s mensim radkem. */
                bool lepsi_usecka =
                    aktualni_delka > nejdelsi_delka ||
                    (aktualni_delka == nejdelsi_delka &&
                     zacatek_usecky < nejlepsi_zacatek.radek);

                if (lepsi_usecka) {
                    nejdelsi_delka = aktualni_delka;
                    nejlepsi_zacatek = (Souradnice){zacatek_usecky, sloupec};
                    nejlepsi_konec = (Souradnice){radek, sloupec};
                }
            } else {
                aktualni_delka = 0;
            }
        }
    }

    if (nejdelsi_delka == 0) {
        return false;
    }

    *zacatek = nejlepsi_zacatek;
    *konec = nejlepsi_konec;
    return true;
}

/* Pocet cernych pixelu za sebou od [radek, sloupec] v danem smeru. */
static size_t delka_cerneho_useku(const Obrazek *obrazek, size_t radek,
                                  size_t sloupec, size_t posun_radku,
                                  size_t posun_sloupce, size_t maximum)
{
    size_t delka = 0;
    unsigned char pixel;
    /* Posun je 0 nebo 1; delka zaroven omezuje cteni na hranice obrazku. */
    while (delka < maximum &&
           ziskej_pixel(obrazek, radek + delka * posun_radku,
                        sloupec + delka * posun_sloupce, &pixel) &&
           pixel == 1) {
        delka++;
    }
    return delka;
}

/* Horni a dolni strana cela, z bocnich jen vnitrni pixely (rohy uz jsou
   zkontrolovane). */
static bool obvod_ctverce_je_cerny(const Obrazek *obrazek, size_t radek,
                                  size_t sloupec, size_t strana)
{
    size_t posledni_radek = radek + strana - 1;
    size_t posledni_sloupec = sloupec + strana - 1;

    /* Kontrolujeme horni a dolni hranu. Pro stranu 1 jde o stejny pixel. */
    for (size_t posun = 0; posun < strana; posun++) {
        unsigned char pixel;
        if (!ziskej_pixel(obrazek, radek, sloupec + posun, &pixel) ||
            pixel != 1) {
            return false;
        }

        if (strana > 1 &&
            (!ziskej_pixel(obrazek, posledni_radek, sloupec + posun, &pixel) ||
             pixel != 1)) {
            return false;
        }

        /* Rohy bocnich hran uz byly zkontrolovany jako soucast vodorovnych. */
        if (posun > 0 && posun + 1 < strana) {
            if (!ziskej_pixel(obrazek, radek + posun, sloupec, &pixel) ||
                pixel != 1 ||
                !ziskej_pixel(obrazek, radek + posun, posledni_sloupec,
                              &pixel) ||
                pixel != 1) {
                return false;
            }
        }
    }

    return true;
}

/* Levy horni roh po radcich, velikosti od nejvetsi; zkousi se jen ctverce
   vetsi nez dosud nalezeny, prvni uspech pro dany roh je nejlepsi. */
static bool najdi_ctverec(const Obrazek *obrazek, Souradnice *zacatek,
                          Souradnice *konec)
{
    if (obrazek == NULL || obrazek->pixely == NULL || zacatek == NULL ||
        konec == NULL || obrazek->vyska == 0 || obrazek->sirka == 0) {
        return false;
    }

    size_t nejlepsi_strana = 0;
    Souradnice nejlepsi_zacatek = {0};
    Souradnice nejlepsi_konec = {0};

    for (size_t radek = 0; radek < obrazek->vyska; radek++) {
        for (size_t sloupec = 0; sloupec < obrazek->sirka; sloupec++) {
            unsigned char pixel;
            if (!ziskej_pixel(obrazek, radek, sloupec, &pixel)) {
                return false;
            }
            if (pixel == 0) {
                continue;
            }

            size_t zbyvajici_radky = obrazek->vyska - radek;
            size_t zbyvajici_sloupce = obrazek->sirka - sloupec;
            /* Ctverec se musi vejit do obou rozmeru od leveho horniho rohu. */
            size_t nejvetsi_mozna_strana = zbyvajici_radky < zbyvajici_sloupce
                                                ? zbyvajici_radky
                                                : zbyvajici_sloupce;
            if (nejvetsi_mozna_strana <= nejlepsi_strana) {
                continue;
            }

            /* Horni a leva strana musi byt cele cerne, proto vetsi ctverec
               nez cerny usek doprava a dolu z rohu nema smysl zkouset. */
            size_t doprava = delka_cerneho_useku(obrazek, radek, sloupec, 0, 1,
                                                 nejvetsi_mozna_strana);
            size_t dolu = delka_cerneho_useku(obrazek, radek, sloupec, 1, 0,
                                              nejvetsi_mozna_strana);
            nejvetsi_mozna_strana = doprava < dolu ? doprava : dolu;

            /* Zkousime od nejvetsi strany dolu; prvni platny je pro roh nejvetsi.
               Strany mensi nebo rovne dosavadnimu vysledku nelze zlepsit. */
            for (size_t strana = nejvetsi_mozna_strana;
                 strana > nejlepsi_strana; strana--) {
                if (obvod_ctverce_je_cerny(obrazek, radek, sloupec, strana)) {
                    nejlepsi_strana = strana;
                    nejlepsi_zacatek = (Souradnice){radek, sloupec};
                    nejlepsi_konec = (Souradnice){radek + strana - 1,
                                                  sloupec + strana - 1};
                    break;
                }
            }
        }
    }

    if (nejlepsi_strana == 0) {
        return false;
    }

    *zacatek = nejlepsi_zacatek;
    *konec = nejlepsi_konec;
    return true;
}

/* Cte nezaporne cislo po znacich a hlida preteceni size_t (nulu odmitne
   az alokuj_obraz). Rozmer je cislo, proto je povoleno i "02". */
static bool nacti_rozmer(FILE *soubor, size_t *rozmer)
{
    int znak;
    /* Vstup muze pouzivat mezery, tabulatory i konce radku jako oddelovace. */
    do {
        znak = fgetc(soubor);
    } while (znak != EOF && isspace((unsigned char)znak));

    if (znak == EOF || rozmer == NULL) {
        return false;
    }

    if (znak < '0' || znak > '9') {
        return false;
    }

    size_t hodnota = 0;
    /* Cislo skladame zleva doprava; kontrola zabrani preteceni size_t. */
    do {
        size_t cifra = (size_t)(znak - '0');
        if (hodnota > (SIZE_MAX - cifra) / 10) {
            return false;
        }
        hodnota = hodnota * 10 + cifra;
        znak = fgetc(soubor);
    } while (znak >= '0' && znak <= '9');

    /* Za rozmerem musi byt oddelovac nebo konec souboru, ne napr. "12x". */
    if (znak != EOF && !isspace((unsigned char)znak)) {
        return false;
    }
    if (znak == EOF && ferror(soubor)) {
        return false;
    }

    *rozmer = hodnota;
    return true;
}

/* Pixel je jediny znak '0' nebo '1' a za nim bily znak nebo konec
   souboru, proto je "00" neplatne. */
static bool nacti_pixel(FILE *soubor, unsigned char *pixel)
{
    int znak;
    /* Pixel je jeden znak 0/1; kontrola oddelovace odhali napr. "10". */
    do {
        znak = fgetc(soubor);
    } while (znak != EOF && isspace((unsigned char)znak));

    if (znak != '0' && znak != '1') {
        return false;
    }

    /* Bez oddelovace by se sousedni cislice mohly tvarit jako dalsi pixel. */
    int oddelovac = fgetc(soubor);
    if (oddelovac != EOF && !isspace((unsigned char)oddelovac)) {
        return false;
    }
    if (oddelovac == EOF && ferror(soubor)) {
        return false;
    }

    *pixel = (unsigned char)(znak - '0');
    return true;
}

/* Za poslednim pixelem uz smi byt jen bile znaky. */
static bool konec_souboru(FILE *soubor)
{
    int znak;
    /* Po ocekavanem poctu pixelu uz muze zustat pouze bile misto. */
    while ((znak = fgetc(soubor)) != EOF) {
        if (!isspace((unsigned char)znak)) {
            return false;
        }
    }
    return !ferror(soubor);
}

/* Pri jakekoli chybe zavre soubor a uvolni pamet, volajici nic neuklizi. */
static bool nacti_obraz(Obrazek *obrazek, const char *nazev_souboru)
{
    if (obrazek == NULL || nazev_souboru == NULL) {
        return false;
    }

    obrazek->vyska = 0;
    obrazek->sirka = 0;
    obrazek->pixely = NULL;

    FILE *soubor = fopen(nazev_souboru, "r");
    if (soubor == NULL) {
        return false;
    }

    size_t vyska;
    size_t sirka;
    /* Nejdriv nacteme oba rozmery, potom alokujeme a nacteme vsechny pixely. */
    bool platny = nacti_rozmer(soubor, &vyska) &&
                  nacti_rozmer(soubor, &sirka) &&
                  alokuj_obraz(obrazek, vyska, sirka);

    if (platny) {
        size_t pocet_pixelu = vyska * sirka;
        for (size_t i = 0; i < pocet_pixelu; i++) {
            unsigned char pixel;
            if (!nacti_pixel(soubor, &pixel)) {
                platny = false;
                break;
            }
            obrazek->pixely[i] = pixel;
        }
    }

    /* Zkontrolujeme, ze bitmapa nema zadne dalsi hodnoty navic. */
    if (platny && !konec_souboru(soubor)) {
        platny = false;
    }

    if (fclose(soubor) != 0) {
        platny = false;
    }

    /* Pri chybe uvolnime i castecne nactenou bitmapu. */
    if (!platny) {
        uvolni_obraz(obrazek);
    }
    return platny;
}

/* Napoveda jde na stdout, program pak konci s kodem 0. */
static void vypis_napovedu(void)
{
    puts("Pouziti:");
    puts("  ./figsearch --help");
    puts("  ./figsearch test SOUBOR");
    puts("  ./figsearch hline SOUBOR");
    puts("  ./figsearch vline SOUBOR");
    puts("  ./figsearch square SOUBOR");
}

/* Nejdriv kontrola argumentu (bez otevirani souboru), pak nacteni obrazku
   a nakonec zvoleny prikaz. */
int main(int pocet_argumentu, char *argumenty[])
{
    /* --help je samostatny prikaz bez jmena souboru. */
    if (pocet_argumentu == 2 && strcmp(argumenty[1], "--help") == 0) {
        vypis_napovedu();
        return 0;
    }

    if (pocet_argumentu != 3) {
        fputs("Chybne argumenty. Pouzijte ./figsearch --help\n", stderr);
        return 1;
    }

    /* Pred otevrenim souboru overime prikaz a pocet argumentu. */
    bool test_rezim = strcmp(argumenty[1], "test") == 0;
    bool hledaci_rezim = strcmp(argumenty[1], "hline") == 0 ||
                         strcmp(argumenty[1], "vline") == 0 ||
                         strcmp(argumenty[1], "square") == 0;
    if (!test_rezim && !hledaci_rezim) {
        fputs("Neznamy prikaz. Pouzijte ./figsearch --help\n", stderr);
        return 1;
    }

    /* Nulova inicializace zajisti bezpecny stav i pri chybe pri nacteni. */
    Obrazek obrazek = {0};
    if (!nacti_obraz(&obrazek, argumenty[2])) {
        if (test_rezim) {
            fputs("Invalid\n", stderr);
            return 0;
        }
        fputs("Neplatny obrazek nebo chyba pri cteni souboru\n", stderr);
        return 1;
    }

    /* Testovaci rezim po overeni bitmapy pouze vypise stav. */
    if (test_rezim) {
        puts("Valid");
        uvolni_obraz(&obrazek);
        return 0;
    }

    /* Vysledkove body naplni zvolena hledaci funkce. */
    Souradnice zacatek;
    Souradnice konec;
    bool nalezen = false;

    if (strcmp(argumenty[1], "hline") == 0) {
        nalezen = najdi_vodorovnou_usecku(&obrazek, &zacatek, &konec);
    } else if (strcmp(argumenty[1], "vline") == 0) {
        nalezen = najdi_svislou_usecku(&obrazek, &zacatek, &konec);
    } else {
        nalezen = najdi_ctverec(&obrazek, &zacatek, &konec);
    }

    if (nalezen) {
        printf("%zu %zu %zu %zu\n", zacatek.radek, zacatek.sloupec,
               konec.radek, konec.sloupec);
    } else {
        puts("Not found");
    }

    uvolni_obraz(&obrazek);
    return 0;
}
