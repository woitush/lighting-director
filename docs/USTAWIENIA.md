# Plik ustawień

Wszystko, co dotyczy Twojego pokoju, jest w jednym pliku: `dane/ustawienia.json`. Powstaje przy pierwszym uruchomieniu jako kopia [przykładu](../przyklad/ustawienia.json). Edytuj go w Notatniku, zapisz i uruchom program od nowa.

Sprawdzenie bez zapalania czegokolwiek:

```powershell
.venv\Scripts\python -m lightshow.sprawdz
```

Polecenie wypisze, co program zrozumiał, albo powie, co i gdzie poprawić.

Zasady zapisu: nazwy i teksty w cudzysłowie, liczby z kropką (`2.5`), przecinek między wpisami, ale nie po ostatnim. `true` to tak, `false` to nie, oba bez cudzysłowu.

**Czego nie wpiszesz, to jest wyłączone.** Brak części `output` albo `allow` znaczy: nie wysyłaj nic do lamp, żadnego stroboskopu, laserów i dymu.

## Co wolno zapalić

```json
"output": {"stage": false, "hue": false, "govee": false, "home_assistant": false},
"allow": {"strobe": false, "lasers": false, "fog": false}
```

| Wpis | Znaczenie |
|---|---|
| `output.stage` | lampy sceny przez interfejs SoundSwitch Micro DMX |
| `output.hue`, `output.govee`, `output.home_assistant` | światła domowe |
| `allow.strobe` | stroboskop; bez zgody takie miejsca świecą bez migania, a gdy pokój albo pojedyncza lampa błyska szybciej niż 3 razy na sekundę, program przechodzi na stałe światło |
| `allow.lasers` | lasery; na prawdziwych dodatkowo potrzebny wpis w `laser_looks` |
| `allow.fog` | wytwornica dymu |

Same wpisy w `output` jeszcze niczego nie zapalają. Trzeba też uruchomić program przez `.\Uruchom.cmd --lampy`.

Przeczytaj najpierw [ostrzeżenia](../README.pl.md#lighting-director) o laserze, stroboskopie i dymie.

## Pokój

Wybierz ścianę A i stań do niej **przodem**. Jej lewy róg to punkt 0, 0. `x` biegnie w prawo wzdłuż ściany A, `y` od ściany A w Twoją stronę, a `z` w górę. Wszystko w metrach. Tak wygląda pokój z góry:

```
       0,0    ściana A (y = 0)
        ┌───────────────────────┐
   D    │                       │   B
(x = 0) │           ↑           │ (x = width_m)
        │      tu stoisz        │
        └───────────────────────┘
          ściana C (y = depth_m)
```

| Wpis | Znaczenie |
|---|---|
| `room` | `width_m` (wzdłuż ściany A), `depth_m`, `ceiling_m` |
| `crowd_zone` | prostokąt, w którym stoją ludzie: `x1`, `y1`, `x2`, `y2`; tam celują głowy |
| `dj_console` | miejsce DJ-a: `x`, `y` |
| `pipes` | rury na lampy pod sufitem, tylko do rysunku: `[[x1, y1], [x2, y2]]` |
| `furniture` | meble, tylko do rysunku: `kind` (`desk`, `table`, `sofa`, `speaker`, `cabinet`, `door`, `window`, `plant`), `x`, `y` i `turn`, czyli w którą stronę patrzy: 0 od ściany A, 90 od D, 180 od C, 270 od B |

## Lampy

Najpierw opisujesz typ lampy w `profiles`, potem każdą sztukę w `lamps`.

```json
"profiles": {
  "moj_par": {"kind": "par", "channels": {"intensity": 1, "red": 2, "green": 3, "blue": 4}}
},
"lamps": [
  {"key": "par_okno", "name": "PAR przy oknie", "profile": "moj_par", "address": 1, "x": 0.5, "y": 0.0, "z": 2.4}
]
```

Numery kanałów są w instrukcji lampy, w tabeli DMX. Tryb ustawiony na lampie musi mieć tyle samo kanałów. `address` to adres DMX ustawiony na lampie. Dwie lampy nie mogą mieć wspólnych kanałów.

| `kind` | Co to jest | Potrzebne kanały | Może mieć też |
|---|---|---|---|
| `par` | kolorowy reflektor | `red`, `green`, `blue` | `intensity` |
| `par_uv` | reflektor z UV | `red`, `green`, `blue`, `uv` | `intensity` |
| `head` | ruchoma głowa | `pan`, `tilt`, `dimmer` | `pan_fine`, `tilt_fine`, `shutter`, `color_wheel` albo `red`, `green`, `blue` |
| `cob` | biały blinder | `intensity` | `cell2` i dalsze komórki, `white` |
| `laser` | laser | żadne, ale bez nich musi być `width` | `width`: ile kanałów zajmuje cała lampa; `beam`: `green` albo `rgb`, tylko do rysunku |
| `fog` | wytwornica dymu | `smoke` | |

Inne kanały możesz wpisać pod dowolną nazwą. Program zostawi na nich 0, więc sprawdź w instrukcji, czy 0 jest tam bezpieczne.

`key` to krótka nazwa z liter bez polskich znaków, cyfr i `_`. Zapisane pokazy pamiętają lampy po `key`, dlatego później go nie zmieniaj. `name` zmieniaj dowolnie.

### Ruchome głowy

Wszystkie muszą być tego samego typu. Wspólne liczby są w części `head`:

| Wpis | Znaczenie |
|---|---|
| `pan_range_deg`, `tilt_range_deg` | zakres obrotu i pochylenia z instrukcji, zwykle 540 i 180–270 |
| `shutter_open` | wartość kanału `shutter`, przy której lampa świeci bez migania |
| `wheel` | wartości kanału kolorów: `white`, `red`, `orange`, `yellow`, `green`, `blue`, `magenta`, `cyan`; wpisz tylko te, które lampa ma |
| `pan_reversed` | `true`, gdy głowy obracają się w odwrotną stronę niż w symulatorze |
| `pan_offset_deg`, `tilt_zero_down` | zostaw, jak są: liczą się tylko dla głów bez `hang`, a program zawsze go uzupełnia |

Jak wisi konkretna głowa, mówi `hang` przy lampie:

- `axis_down_deg`: jak stromo w dół patrzy przy pochyleniu w połowie zakresu; 90 to głowa przykręcona do sufitu, 0 do ściany;
- `side_deg`: w którą stronę jest obrócona, 0 w prawo wzdłuż ściany A, 90 od ściany A w głąb pokoju;
- `pan_zero_deg`: poprawka obrotu. Gdy głowa celuje w złą stronę, zmieniaj tę liczbę po 90, a potem dokładniej.

### Laser

Program nie rozumie kanałów lasera. Odtwarza tylko gotowe ustawienia, które sam wybierzesz i sprawdzisz: każdy kanał z konkretną wartością.

```json
"laser_looks": [
  {"laser": "laser_green", "name": "nad głowami", "channels": {"1": 0, "2": 0, "3": 0}}
]
```

Zera w przykładzie to miejsca na Twoje liczby. Dobierz je według instrukcji lasera, przy pustym pokoju i z wyłącznikiem pod ręką. Obraz ma być nad głowami i nie może trafiać w szyby, lustra ani telewizor. Program zapala laser najwyżej na dwa takty naraz, ale to **nie** jest zabezpieczenie wzroku.

### Dym

`fog.on` to wartość kanału `smoke` przy pełnym dymie, zwykle 255. Tej części może nie być.

## Światła domowe

Część `home.lights` opisuje lampy, które grają w tle. `kind`: `spot`, `hexa` (panele), `glide` (belki), `strip` (listwa, z `path`, czyli punktami, przez które biegnie), `back` (za ekranem). W symulatorze działają od razu. `quick: true` mają lampy, które nadążają za rytmem.

| Wpis przy świetle | Znaczenie |
|---|---|
| `pos` | miejsce: `[x, y, z]` |
| `wall` | ściana, na której wisi panel albo belka: `A`, `B`, `C` lub `D` |
| `aim` | dokąd świeci spot, tylko do rysunku: `[x, y, z]` liczone od lampy |
| `lights` | miejsce, które lampa oświetla: `[x, y]`; bez `lights` program bierze miejsce, w którym lampa wisi |
| `as_one` | lampy z tą samą nazwą zawsze świecą jednakowo |
| `in_room` | `false`: pomiń tę lampę |
| `level_in_colour` | tylko Home Assistant: `true` dla lamp, które liczą zmianę jasności jako osobne polecenie |
| `per_minute`, `music_entity` | na zapas, dziś nic nie zmieniają |

**Philips Hue.** W aplikacji Hue zrób strefę Entertainment o nazwie z `hue_zone`. `name` spotów musi być takie samo jak w aplikacji. Klucz zapisze to polecenie, gdy naciśniesz okrągły przycisk na mostku:

```powershell
.venv\Scripts\python scripts\hue_pair.py ADRES-MOSTKA dane\prywatne\hue.json
```

**Govee.** Włącz w aplikacji Govee „LAN Control” i wpisz model w `govee`. Gdy komputer ma kilka sieci, podaj jego domowy adres w `home.my_address`.

**Home Assistant.** Wpisz nazwę encji w `entity` i najkrótszą przerwę między zmianami, w sekundach, w `every_s`. Klucz zapisze polecenie:

```powershell
.venv\Scripts\python -m lightshow.ha http://ADRES:8123
```

Program woła w Home Assistancie trzy skrypty, które musisz zrobić sam, i zapala wpisane lampy. Nazwy skryptów zaczynają się od wartości `home.scripts` (domyślnie `pokaz_swiatel`). Każdy oddaje odpowiedź (`response_variable`):

| Skrypt | Co ma zrobić | Odpowiedź |
|---|---|---|
| `pokaz_swiatel_start` | zapamiętać stan lamp | `gotowe: true` i `encje`: lista lamp, których wolno użyć |
| `pokaz_swiatel_sygnal` | wołany co 10 s; gdy ucichnie na 35 s, Home Assistant ma sam zakończyć pokaz | `trwa: true` |
| `pokaz_swiatel_stop` | przywrócić zapamiętany stan | `zakonczono: true` |

To część dla osób, które znają Home Assistanta. Bez niej reszta działa normalnie.

## VirtualDJ

```json
"virtualdj": {
  "databases": ["D:\\VirtualDJ\\database.xml"],
  "folder": "D:\\VirtualDJ",
  "midi_port": "VDJ2Lightshow"
}
```

W ścieżkach pisz podwójny ukośnik `\\`.

- `databases`: skąd brać utwory i ich tempo. VirtualDJ trzyma osobną bazę na każdym dysku z muzyką, możesz wpisać kilka. Program tylko czyta te pliki. Utwór musi być w VirtualDJ przeanalizowany.
- `folder`: skąd brać playlisty i historię.
- `midi_port`: żeby światła szły za tym, co gra VirtualDJ. Zainstaluj [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html), dodaj w nim port `VDJ2Lightshow`, a pliki z folderu `vdj` skopiuj do folderu VirtualDJ: `Lightshow.xml` do `Devices`, `Lightshow_mapper.xml` do `Mappers`.

Same bazy wystarczą, żeby układać i oglądać pokazy do swojej muzyki w Edycji.

## SoundSwitch

Część `soundswitch` pozwala wczytać własny pokaz z projektu SoundSwitcha (`python -m lightshow.ss_import`). Wymaga numerów układu i lamp z tego projektu, których program sam nie znajdzie, więc na razie jest dla dociekliwych: pola `project`, `venue`, `lamps` i `positions` opisuje początek pliku `lightshow/ss_import.py`.

## Gdzie co leży

| W folderze `dane` | |
|---|---|
| `ustawienia.json` | ten plik |
| `shows/` | Twoje pokazy, presety i wzory |
| `analysis/` | co program usłyszał w utworach; można skasować, z wyjątkiem plików `*.sections.json`, w których są Twoje poprawki sekcji |
| `prywatne/` | klucze do Hue i Home Assistanta; nikomu ich nie pokazuj |
| `przyklad/` | przykładowy utwór |

Inny folder zamiast `dane` wskazuje zmienna środowiskowa `LIGHTSHOW_DATA`.
