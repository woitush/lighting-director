<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo/logotyp.svg">
  <img src="docs/logo/logotyp-jasne-tlo.svg" alt="Lighting Director" width="420">
</picture>

# Lighting Director: pokazy świateł DMX do muzyki, dla DJ-ów

[In English](README.md) · [Częste pytania](#częste-pytania) · [Uruchomienie](#uruchomienie)

**Program do świateł DMX na Windowsa, który słucha VirtualDJ.** Darmowy do domu i hobby.

![Przykładowy pokój w symulatorze 3D z czerwonymi i niebieskimi światłami, pod nim oś czasu utworu z częściami intro, przerwa, build, drop i outro](docs/zrzuty/edycja.jpg)

Program na Windowsa, który **układa i odtwarza pokazy świateł do muzyki**. Słucha utworu, znajduje intro, przerwy i dropy, dobiera do nich kolory i ruch lamp, a Ty poprawiasz to na osi czasu jak w programie do montażu filmów. Wszystko widać w trójwymiarowym symulatorze pokoju, więc **do zabawy nie potrzeba żadnych lamp**.

*In short: free for noncommercial use; for commercial use please ask first. A Windows app that builds and plays light shows to music, with a timeline editor and a 3D room simulator. It starts as a simulator only; real lamps, strobe, lasers and fog are all off until you switch them on in the settings file. The interface and docs are in Polish. The idea and the testing are mine; AI wrote the code.*

To projekt powstały dla jednego pokoju i jednego zestawu lamp, przerobiony tak, żeby dało się opisać własne. Pomysł i testy moje, kod pisało AI. To pierwsza taka wersja: działa, ale nie jest gotowym produktem. Zobacz, [czego nie umie](#czego-program-nie-umie).

## Film

**Uwaga, migające światło. / Warning: flashing lights.**



https://github.com/user-attachments/assets/5dd38e15-f4de-4fef-9ea0-f45f1ab1fd7b



W tym utworze części zaznaczono ręcznie, a światła ułożył do nich program. Wszystko nagrano w symulatorze, bez prawdziwych lamp.

<sub>Muzyka: „Massive Festival Big Room Drop”, [BudgetPixel AI](https://budgetpixel.com/background-music/massive-festival-big-room-drop-bffed546), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Skrócona i wyciszona na końcu. Utworu nie ma w tym repozytorium.</sub>

> [!WARNING]
> **Padaczka światłoczuła.** Program pokazuje migające światło, także na ekranie. Stroboskop jest na początku wyłączony, ale światła i tak pulsują w rytm muzyki. Wyłączony stroboskop **nie** oznacza, że pokaz jest bezpieczny dla osoby z padaczką światłoczułą. Uprzedź gości, zanim włączysz pokaz na prawdziwych lampach.
>
> **Laser.** Promień lasera pokazowego może trwale uszkodzić wzrok, także odbity od szyby, lustra albo telewizora. Nigdy nie kieruj go na wysokość oczu, na ludzi, zwierzęta, aparaty ani w niebo. Program **nie wie**, dokąd laser naprawdę świeci, i nie zastąpi osłon ani wyłącznika pod ręką.
>
> **Dym** może włączyć czujkę pożarową i szkodzić osobom z astmą. Wietrz pokój.

## Częste pytania

**Czy jest wtyczka do świateł do VirtualDJ, taka jak SoundSwitch?** Lighting Director to osobny program na Windowsa, a nie plik wtyczki. VirtualDJ mówi mu przez MIDI, co gra i w którym miejscu, więc światła idą za deckami. Pliki dla VirtualDJ są w [`vdj/`](vdj).

**Czy można sterować światłami DMX z VirtualDJ bez abonamentu?** W domu tak. Nie ma konta ani opłat. Na scenę program wysyła przez interfejs SoundSwitch Micro DMX albo węzeł Art-Net.

**Czy sam układa pokaz?** Tak. Szuka intro, przerwy, buildu, dropu i outro, dobiera kolory, ruch i akcenty, a Ty zmieniasz, co chcesz. Poprawki zostają przy utworze.

**Czy lampy DMX i Philips Hue zagrają razem?** Tak: lampy DMX, Hue, Govee i lampy z Home Assistant grają w jednym pokazie.

**Czy da się spróbować bez lamp?** Tak, w symulatorze 3D pokoju w przeglądarce. Do lamp nic nie idzie, dopóki na to nie pozwolisz.

**Co jest na żywo?** Pult: blackout, strobo, lasery, UV i dym z ręki, wyciszanie grup lamp, „Cisza do dropu” i „Puść wszystko”. Te same przyciski działają z padów kontrolera (strona padów VirtualDJ) i przez małe lokalne HTTP, na przykład ze Stream Decka.

**A Serato, rekordbox, Engine DJ?** Jeszcze nie. Bez VirtualDJ zagrasz swoje pliki w Edycji.

## Uruchomienie

Potrzebujesz Windowsa 10 lub 11, [Pythona 3.12 lub nowszego](https://www.python.org/downloads/) (sprawdzone na 3.13; przy instalacji zaznacz „Add python.exe to PATH”), przeglądarki z obsługą 3D i internetu.

1. Pobierz repozytorium: zielony przycisk **Code → Download ZIP**, a potem rozpakuj plik.
2. Kliknij dwa razy **`Uruchom.cmd`**. Za pierwszym razem pobierze potrzebne biblioteki i złoży przykładowy utwór, więc potrwa to dłużej.
3. W przeglądarce otworzy się Edycja. Naciśnij **spację** albo ▶.

Program działa, dopóki otwarte jest jego czarne okno. Zamknięcie okna go wyłącza.

**Chcesz od razu swoją muzykę?** Kliknij tytuł utworu w Edycji i wybierz **Dodaj folder z muzyką**. [Krok po kroku](docs/POMOC.md#pierwszy-pokaz-do-własnej-muzyki). Coś nie działa? Zobacz [częste kłopoty](docs/POMOC.md#częste-kłopoty).

<details>
<summary>To samo z wiersza poleceń</summary>

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m lightshow.start
```

Gdy port 8765 jest zajęty: `.venv\Scripts\python -m lightshow.start --port 8766`.
</details>

### Co obejrzeć najpierw

- **Edycja**: oś czasu. Kliknij oś, żeby zobaczyć inne miejsce, zmień styl na „techno” albo „disco”, przesuń kontrast. Klawisze Q–I ruszają głowami, 1–8 zmieniają kolory; z włączonym REC nagrywają się na osi.
- **Występ**: pulpit na żywo z suwakami, błyskiem i natychmiastowym zgaszeniem wszystkiego (Blackout).
- **Autoloopy, Looki, Pozycje głów**: gotowe wzory, ustawienia i ruchy lamp.

![Występ: pulpit do prowadzenia świateł na żywo](docs/zrzuty/wystep.jpg)

Przykładowy pokój, lampy i utwór są wymyślone. Muzykę składa sam program przy pierwszym uruchomieniu, nie ma tu cudzych nagrań.

![Widok przykładowego pokoju z zewnątrz](docs/zrzuty/pokoj.jpg)

## Własny pokój i własne lampy

Przy pierwszym uruchomieniu powstaje plik **`dane/ustawienia.json`**. W nim opisujesz wymiary pokoju, meble, lampy, ich adresy DMX i kanały. Kodu nie trzeba ruszać.

```json
"profiles": {
  "moj_par": {"kind": "par", "channels": {"intensity": 1, "red": 2, "green": 3, "blue": 4}}
},
"lamps": [
  {"key": "par_okno", "name": "PAR przy oknie", "profile": "moj_par", "address": 1, "x": 0.5, "y": 0.0, "z": 2.4}
]
```

Nie musisz znać kanałów, jeśli Twoja lampa jest w bibliotece. Wpisz jej nazwę, a program poda gotową linię z wolnym adresem:

```powershell
.venv\Scripts\python -m lightshow.lampy intimidator spot
```

Potem sprawdź plik. To polecenie niczego nie zapala:

```powershell
.venv\Scripts\python -m lightshow.sprawdz
```

Każde pole, podłączenie VirtualDJ, Hue, Govee i Home Assistanta opisuje **[docs/USTAWIENIA.md](docs/USTAWIENIA.md)**.

Folder `dane` jest tylko Twój: są w nim ustawienia, pokazy i klucze do lamp. Raz dziennie program odkłada kopię pokazów do `dane/kopie`. Gdy przeniesiesz utwór i VirtualDJ zna już nowe miejsce, pokaz pójdzie za nim po ponownym włączeniu programu. Git go pomija. Nie wysyłaj go nikomu razem z programem.

## Prawdziwe lampy

Na początku program **nic nie wysyła do lamp**. Żeby świeciły, potrzebne są dwie rzeczy naraz:

1. w `dane/ustawienia.json`, w części `output`, wpisane `true` przy tym, co ma świecić;
2. uruchomienie z lampami, z PowerShella w folderze programu: `.\Uruchom.cmd --lampy`.

Stroboskop, lasery i dym włącza się osobno w części `allow`. Dopóki są wyłączone, nie działają ani na lampach, ani w symulatorze, bez względu na pokaz i wciśnięte klawisze. Laser potrzebuje dodatkowo wpisu `laser_looks` z ustawieniem, które sam sprawdzisz.

Zanim wpuścisz ludzi: stań przy wyłączniku, włącz program i sprawdź lampy po kolei.

**Wyłączaj program, zamykając jego okno.** Wtedy lampy dostają ciemność. Gdy zabijesz go w Menedżerze zadań albo komputer się zawiesi lub uśpi, nikt ich nie zgasi: ostatnie światło, a nawet laser lub dym, może zostać włączone. Wyłącz usypianie komputera i miej pod ręką wyłącznik prądu do lamp. [Więcej](docs/POMOC.md#co-się-dzieje-z-lampami-gdy-program-się-skończy).

## Czego program nie umie

- Lampy sceny obsługuje przez interfejs USB **SoundSwitch Micro DMX** albo urządzenie sieciowe **Art-Net**. Nie ma sACN ani popularnych przejściówek USB–DMX.
- Działa tylko na Windowsie.
- Z programów DJ-skich zna tylko VirtualDJ. Bez niego gra w Edycji muzykę z Twoich folderów, a tempo znajduje sam. Mniej więcej co czwarty utwór wymaga wtedy poprawienia rytmu przyciskiem.
- Drop poznaje po przerwie, która go poprzedza. Gdy jej nie usłyszy, na przykład w bardzo krótkim utworze, dropu nie znajdzie. Trafności na prawdziwej muzyce nie mierzyliśmy. Części utworu poprawisz ręcznie w Edycji.
- Wytwornica dymu może być jedna, a wszystkie lampy muszą zmieścić się w 512 kanałach.
- Lampy wpisujesz w pliku tekstowym. Biblioteka zna około 490 modeli i podaje gotową linię, ale nie ma okienek do ustawiania.
- Interfejs jest po polsku.
- Nie ma numeru wersji ani dziennika błędów.
- Bez karty graficznej podgląd 3D prawie stoi (około 1 klatki na sekundę). Zwykłych laptopów nie mierzyliśmy.
- Bez internetu nie wczyta się widok 3D (biblioteka three.js z jsDelivr i cdnjs). Pokazów, ustawień i muzyki program nigdzie nie wysyła.
- Na prawdziwych lampach był używany w jednym pokoju, w wersji sprzed przeróbki na ustawienia. Ta wersja była sprawdzana w symulatorze. Pierwsza próba jej sterownika DMX na prawdziwym interfejsie nie powiodła się (przekroczony czas zapisu), a przyczyna nie jest jeszcze znana. Art-Net sprawdzono tylko w testach na komputerze, a lamp z biblioteki nikt u nas nie podłączał. Hue, Govee, Home Assistant i VirtualDJ z cudzymi ustawieniami nie były sprawdzane.

### Później

Kreator lamp w okienkach, instalator `.exe`, inne interfejsy DMX, strona do sprawdzania lamp po kolei i celowania głowami, tłumaczenie, inne programy DJ-skie.

## Coś nie działa?

Zajrzyj do [pomocy](docs/POMOC.md): własna muzyka, brakujący drop, częste kłopoty i przywracanie pokazów z kopii. Jeśli to nie pomoże, napisz w Issues, co zrobiłeś i co zobaczyłeś. Nie dołączaj folderu `dane`, bo mogą w nim być klucze do Twoich świateł.

## Dla programistów

Serwer w Pythonie jest w `lightshow/`, strony w `sim/` (zwykły JavaScript bez budowania), przykładowy pokój w `przyklad/`. Testy nie potrzebują lamp, muzyki ani VirtualDJ:

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
node --test (Get-ChildItem sim\*.test.mjs).FullName
```

Modele językowe mogą proponować pokazy przez serwer MCP: [docs/AGENT.md](docs/AGENT.md).

## Licencja i cudze materiały

**Prywatnie za darmo**, na licencji [PolyForm Noncommercial 1.0.0](LICENSE): w domu, hobbystycznie, do nauki, w szkole i organizacji charytatywnej. Możesz program zmieniać i przekazywać dalej na tych samych zasadach, razem z linią `Required Notice` z pliku [NOTICE](NOTICE).

**Chcesz na tym zarabiać?** Sprzedaż, płatny produkt albo płatne imprezy wymagają osobnej zgody. Napisz w zakładce Issues.

Z czego program korzysta i na jakich zasadach, opisuje [CUDZE-MATERIALY.md](CUDZE-MATERIALY.md).

Projekt nie jest związany z SoundSwitch, VirtualDJ, Philips Hue, Govee ani Home Assistantem. Nazwy należą do ich właścicieli.
