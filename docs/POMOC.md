# Pomoc: pierwsze kroki i kłopoty

[In English](HELP.md) · [Wróć do opisu programu](../README.pl.md)

## Pierwszy pokaz do własnej muzyki

Na razie folder z muzyką wpisuje się w pliku ustawień. Okna do tego jeszcze nie ma.

1. Uruchom program raz przez `Uruchom.cmd`, a potem zamknij jego czarne okno. Powstanie plik `dane\ustawienia.json`.
2. Otwórz ten plik w Notatniku i znajdź na końcu linię `"soundswitch": {}`. Wpisz nad nią folder ze swoją muzyką, z podwójnymi ukośnikami i przecinkiem na końcu:

   ```json
   "music": {"folders": ["D:\\Muzyka"]},
   "soundswitch": {}
   ```

3. Zapisz plik i uruchom program od nowa.
4. W Edycji kliknij nazwę utworu u góry. Otworzy się okno „Biblioteka VirtualDJ”: nazywa się tak zawsze, ale Twoje utwory z folderu też tam są. Kolejne pojawiają się w miarę słuchania, około 3 sekund na utwór.
5. Kliknij utwór dwa razy. Program ułoży do niego pokaz.

Masz VirtualDJ? Wpisz zamiast folderu jego bazę, wtedy tempo będzie pewniejsze: [VirtualDJ w ustawieniach](USTAWIENIA.md#virtualdj).

## Program nie znalazł dropu

Drop poznaje po przerwie, która go poprzedza. Gdy jej nie usłyszy, zaznaczy na przykład samo intro i outro, a pokaz będzie spokojny do końca. Nie powie o tym sam. Popraw to ręcznie:

1. Posłuchaj utworu i zapisz, w której minucie drop się zaczyna i kończy.
2. W panelu „Sekcje utworu” kliknij **Dodaj sekcję**. Nowa ma od razu rodzaj **Drop**, ale pojawia się w przypadkowym miejscu: w polu „od” wpisz jej początek, na przykład `1:25`.
3. Dodaj drugą sekcję tam, gdzie drop się kończy, i zmień jej rodzaj, na przykład na „Przerwa” albo „Groove”.
4. Kliknij **Zapisz sekcje i przelicz pokaz**. Twoje nagrania zostają.

Gdy światła nie trafiają w uderzenia, najpierw popraw [rytm](USTAWIENIA.md#muzyka-bez-virtualdj), a dopiero potem sekcje.

## Co się dzieje z lampami, gdy program się skończy

| Co się stało | Lampy sceny |
|---|---|
| zamknięcie czarnego okna, Ctrl+C, błąd programu | program wysyła ciemność |
| wyjęty kabel USB | program próbuje połączyć się co 2 sekundy; co w tym czasie robi lampa, zależy od niej |
| program ubity w Menedżerze zadań, zawieszony komputer, brak prądu | **nikt nie wysyła ciemności** |
| uśpienie komputera | **przed snem nic nie gaśnie** |

W dwóch ostatnich przypadkach lampa może zostać z ostatnim światłem, a laser albo wytwornica dymu mogą dalej działać, bo ich limity czasu liczy program. Nie sprawdziliśmy tego na prawdziwych lampach. Dlatego:

- wyłącz usypianie komputera na czas grania,
- laser i dym podłącz tak, żeby dało się je odciąć jednym wyłącznikiem pod ręką,
- program wyłączaj, zamykając jego okno, a nie w Menedżerze zadań.

Po starcie z `--lampy` lampy świecą słabo, zanim zagra pierwszy utwór. Tak ma być.

## Częste kłopoty

| Objaw | Co zrobić |
|---|---|
| „Potrzebny jest Python 3.12 lub nowszy” | Zainstaluj [Pythona](https://www.python.org/downloads/), zaznacz „Add python.exe to PATH” i uruchom `Uruchom.cmd` jeszcze raz |
| „Port 8765 zajął inny program” | W PowerShellu, w folderze programu: `.\Uruchom.cmd --port 8766` |
| „Lighting Director działa teraz jako sam symulator” | Zamknij czarne okno programu i dopiero wtedy uruchom go z `--lampy` |
| Czarne okno zniknęło | Uruchom program z PowerShella: `.\Uruchom.cmd`. Komunikat zostanie wtedy na ekranie |
| Komunikat o błędzie w ustawieniach | Najczęściej brakuje przecinka albo jest pojedynczy `\` w ścieżce. Sprawdź: `.venv\Scripts\python -m lightshow.sprawdz` |
| Nie ma obrazu 3D | Potrzebny jest internet i włączone przyspieszanie sprzętowe w przeglądarce |
| Obraz 3D mocno tnie | Komputer rysuje go bez karty graficznej. Włącz przyspieszanie sprzętowe w ustawieniach przeglądarki. Bez karty zmierzyliśmy około 1 klatki na sekundę |
| Nie widać osi czasu | Powiększ okno przeglądarki. W wąskim oknie oś jest niżej, przewiń stronę |
| Utworu nie ma w bibliotece | Poczekaj, aż program go posłucha. Czyta mp3, wav, flac, aiff i ogg |
| Interfejs USB zajęty | Zamknij SoundSwitcha. Interfejs trzyma naraz jeden program |
| Hue przestało świecić, a „Występ” pokazuje, że gra | Po restarcie mostka uruchom program od nowa. Sam tego nie zauważy |
| Światło stanęło w miejscu po zamknięciu karty | Otwórz stronę ponownie albo zamknij program |
| Ten sam utwór w innym folderze ma inny pokaz | Automat zależy dziś od miejsca pliku. Nie przenoś muzyki w trakcie pracy nad pokazem |

## Kopie i przywracanie pokazów

Program robi kopię **przy starcie**, najwyżej jedną dziennie, i trzyma 30 ostatnich w `dane\kopie`. Dzisiejszej pracy w dzisiejszej kopii może więc nie być.

Żeby wrócić do starszej wersji:

1. Zamknij program i skopiuj cały folder `dane` w bezpieczne miejsce.
2. Otwórz wybrany plik `pokazy-RRRR-MM-DD.zip`. Foldery w środku są ułożone tak samo jak w `dane`.
3. Skopiuj z niego do `dane` to, co chcesz odzyskać. Pokazy utworów są w `shows\tracks`, a poprawki sekcji w `analysis`. W kopii jest też `ustawienia.json`: nie nadpisuj go, jeśli chcesz zostawić obecne ustawienia.
4. Uruchom program.

## Nowa wersja programu

Rozpakuj ją do nowego folderu i skopiuj tam swój folder `dane`. Folderu `.venv` nie kopiuj, program zrobi go sam. Starą wersję usuń dopiero, gdy nowa pokaże Twoje pokazy.

## Zgłoszenie błędu

Numeru wersji i dziennika program jeszcze nie ma, więc napisz w zakładce [Issues](https://github.com/woitush/lighting-director/issues):

- kiedy pobrałeś program, jaki masz Windows i przeglądarkę,
- co zrobiłeś i co zobaczyłeś, najlepiej ze zrzutem ekranu,
- treść komunikatu z czarnego okna, po uruchomieniu z PowerShella.

Przy kłopotach z lampami pomaga wynik `.venv\Scripts\python -m lightshow.sprawdz`. Nie ma w nim kluczy, ale są nazwy lamp i ścieżka z nazwą użytkownika Windows, więc przejrzyj go przed wklejeniem.

**Nie wysyłaj folderu `dane`**: mogą w nim być klucze do Twoich świateł.
