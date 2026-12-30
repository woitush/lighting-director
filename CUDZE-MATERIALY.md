# Cudze materiały

## Pobierane przy instalacji lub otwieraniu strony (nie ma ich w repozytorium)

| Co | Do czego | Licencja |
|---|---|---|
| [NumPy](https://numpy.org) | obliczenia na dźwięku | BSD-3-Clause |
| [python-soundfile](https://github.com/bastibe/python-soundfile) z biblioteką libsndfile | czytanie plików muzycznych | BSD-3-Clause; libsndfile: LGPL-2.1 |
| [three.js](https://threejs.org) r128 z cdnjs i jsDelivr | widok 3D | MIT |
| [pytest](https://pytest.org) | tylko testy | MIT |

## Użyte w kodzie

- **[Inter](https://github.com/rsms/inter)**, Copyright 2016 The Inter Project Authors, licencja [SIL OFL 1.1](sim/kroje/OFL-Inter.txt): krój pisma programu (`sim/kroje/InterVariable.woff2`) i litery w logotypie.

- `ssdmx.py`: stałe protokołu interfejsu SoundSwitch Micro DMX (identyfikatory USB, pakiety startowe, nagłówek klatki, numer wyjścia) pochodzą z projektu [QLC+ SoundSwitch Integration](https://github.com/jloops412/qlcplus-soundswitch-integration), pliki `soundswitchprotocol.h` i `soundswitchprotocol.cpp`, Copyright (c) 2026 QLC+ SoundSwitch Integration contributors, licencja [Apache-2.0](LICENSES/Apache-2.0.txt). Przepisane z C++ na Pythona. Reszta pliku jest własna.

- **[dj-lights](https://github.com/gatordevin/dj-lights)**, Copyright (c) 2026 Devin Willis, licencja [MIT](LICENSES/MIT-dj-lights.txt). Przerobione na nasze potrzeby, zmiany opisuje początek każdego pliku:
  - `lightshow/tempo.py`: rozpoznawanie tempa i początku taktu (u nich `lighting/songmap.py`);
  - `lightshow/artnet.py`: pakiet Art-Net (`lighting/dmx.py`);
  - `lightshow/ofl.py`: czytanie opisów lamp (`lighting/ofl.py`);
  - `lightshow/lampy.py`: wolny adres i przełączniki DIP (`lighting/patch.py`).
- **[Open Fixture Library](https://github.com/OpenLightingProject/open-fixture-library)**, Copyright (c) 2017 Florian & Felix Edelmann, licencja [MIT](LICENSES/MIT-open-fixture-library.txt): `biblioteka/ofl.zip`, opisy 654 lamp bez zmian, stan z 27.12.2026. Autorów każdego opisu wymienia jego plik w środku.
- Art-Net™ Designed by and Copyright Artistic Licence.

- `sim/scene.js`: dwa znane krótkie wzory. Krzywa jasności obrazu to przybliżenie ACES Krzysztofa Narkowicza, a wzór szumu („interleaved gradient noise”) opublikował Jorge Jimenez.
- `lightshow/govee.py`: układ pakietu do kolorowania lamp po kawałku jest znany z innych otwartych projektów dla Govee. Kod jest własny.

## Dziękujemy

Devinowi Willisowi za dj-lights, autorom i wszystkim opisującym lampy w Open Fixture Library, autorom QLC+ SoundSwitch Integration oraz projektom [PanoramicData.Dmx](https://github.com/panoramicdata/PanoramicData.Dmx) i [QLC+](https://github.com/mcallegari/qlcplus), z których wiele się nauczyliśmy.

## Zrobione dla tego projektu

- Modele lamp, mebli i pokoju to kształty rysowane w kodzie. Nie ma plików 3D ani zdjęć.
- Przykładowy utwór liczy program (`lightshow/example.py`).
- Ikona i strony.
- `lightshow/hearing_net.json`: mała sieć, która rozpoznaje śpiew. Uczona na prywatnej kolekcji nagrań. W pliku są tylko jej wagi (liczby), bez dźwięku i tytułów.
- `tests/data/voice_exam.npz`: pomiary widma półsekundowych kawałków nagrań, do sprawdzania tej sieci. Też same liczby, bez dźwięku i tytułów.
- `vdj/`: definicja urządzenia MIDI dla VirtualDJ, napisana od zera.

W repozytorium nie ma plików SoundSwitch ani VirtualDJ. Układ pliku pokazu SoundSwitch (`lightshow/ss_import.py`) ustalono na podstawie własnych pokazów.
