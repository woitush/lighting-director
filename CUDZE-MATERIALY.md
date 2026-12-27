# Cudze materiały

## Pobierane przy instalacji lub otwieraniu strony (nie ma ich w repozytorium)

| Co | Do czego | Licencja |
|---|---|---|
| [NumPy](https://numpy.org) | obliczenia na dźwięku | BSD-3-Clause |
| [python-soundfile](https://github.com/bastibe/python-soundfile) z biblioteką libsndfile | czytanie plików muzycznych | BSD-3-Clause; libsndfile: LGPL-2.1 |
| [three.js](https://threejs.org) r128 z cdnjs i jsDelivr | widok 3D | MIT |
| Barlow, Big Shoulders, IBM Plex Sans z Google Fonts | kroje pisma | SIL OFL 1.1 |
| [pytest](https://pytest.org) | tylko testy | MIT |

## Użyte w kodzie

- `ssdmx.py`: stałe protokołu interfejsu SoundSwitch Micro DMX (identyfikatory USB, pakiety startowe, nagłówek klatki, numer wyjścia) pochodzą z projektu [QLC+ SoundSwitch Integration](https://github.com/jloops412/qlcplus-soundswitch-integration), pliki `soundswitchprotocol.h` i `soundswitchprotocol.cpp`, Copyright (c) 2026 QLC+ SoundSwitch Integration contributors, licencja [Apache-2.0](LICENSES/Apache-2.0.txt). Przepisane z C++ na Pythona. Reszta pliku jest własna.

- `sim/scene.js`: dwa znane krótkie wzory. Krzywa jasności obrazu to przybliżenie ACES Krzysztofa Narkowicza, a wzór szumu („interleaved gradient noise”) opublikował Jorge Jimenez.
- `lightshow/govee.py`: układ pakietu do kolorowania lamp po kawałku jest znany z innych otwartych projektów dla Govee. Kod jest własny.

## Zrobione dla tego projektu

- Modele lamp, mebli i pokoju to kształty rysowane w kodzie. Nie ma plików 3D ani zdjęć.
- Przykładowy utwór liczy program (`lightshow/example.py`).
- Ikona i strony.
- `lightshow/hearing_net.json`: mała sieć, która rozpoznaje śpiew. Uczona na prywatnej kolekcji nagrań. W pliku są tylko jej wagi (liczby), bez dźwięku i tytułów.
- `tests/data/voice_exam.npz`: pomiary widma półsekundowych kawałków nagrań, do sprawdzania tej sieci. Też same liczby, bez dźwięku i tytułów.
- `vdj/`: definicja urządzenia MIDI dla VirtualDJ, napisana od zera.

W repozytorium nie ma plików SoundSwitch ani VirtualDJ. Układ pliku pokazu SoundSwitch (`lightshow/ss_import.py`) ustalono na podstawie własnych pokazów.
