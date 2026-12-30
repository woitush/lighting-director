<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/logo/logotyp.svg">
  <img src="docs/logo/logotyp-jasne-tlo.svg" alt="Lighting Director" width="420">
</picture>

# Lighting Director: DMX light shows for DJs, made from your music

[Po polsku](README.pl.md) · [Questions people ask](#questions-people-ask) · [Try it](#try-it)

**DMX lighting software for Windows that follows VirtualDJ.** It listens to a track, finds its breaks and drops, drafts a light show and lets you fix it on a timeline. Free for home and hobby use.

![The sample room in the 3D simulator, lit in red and blue, with the track's timeline below: intro, break, build, drop and outro](docs/zrzuty/edycja.jpg)

I wanted a SoundSwitch alternative without a subscription, so I started building one.

It **drafts a light show for a specific track and lets you fix it on a timeline**, like editing video. It looks for the intro, breaks and drops, picks colours and movement, and shows everything in a 3D simulator of your room. **You don't need any lamps to try it.**

- **One show for the stage and the room.** DMX lamps, Philips Hue, Govee and Home Assistant lights play together.
- **Your work stays on top.** The automatic show and your own recorded moves sit side by side. Undo takes back a whole recording in one step.
- **Follows VirtualDJ**, both decks, also in the middle of a mix.
- **A desk for playing live.** Blackout, strobe, lasers, UV and smoke by hand, groups of lamps muted with one click, and “quiet until the drop”: everything goes dark and comes back by itself when the drop hits. The same buttons work from the pads of a DJ controller (through a VirtualDJ pad page) and over a small local HTTP interface, for a Stream Deck for example.
- **One picture of the sound.** Bass below the line, voices, synths and hi-hats above it, so you see where a block should land.
- **Runs on your computer.** No account, no subscription, nothing uploaded.

This started as a program for one room and one set of lamps. It is a first public version: it works, but it is not a finished product. The interface is in Polish for now ([a short dictionary](#the-buttons-in-english) is below). The idea and the testing are mine; AI wrote the code.

*Unofficial. Not made, approved or supported by SoundSwitch.*

## Film

**Warning: flashing lights.**



https://github.com/user-attachments/assets/b0dff66b-f936-44b6-bdf0-01d15d87cfe6



The parts of this track were marked by hand; the program made the lights for them. Recorded in the simulator, no real lamps.

<sub>Music: “Massive Festival Big Room Drop” by [BudgetPixel AI](https://budgetpixel.com/background-music/massive-festival-big-room-drop-bffed546), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Shortened, faded out at the end. The track is not in this repository.</sub>

## Questions people ask

**Is there a VirtualDJ lighting plugin like SoundSwitch?** Lighting Director is a separate Windows program, not a plugin file. VirtualDJ tells it over MIDI what plays and where, so the lights follow your decks. The files for VirtualDJ are in [`vdj/`](vdj).

**Can I control DMX lights from VirtualDJ without a subscription?** Yes, at home. The program has no account and no fee. For the stage it uses a SoundSwitch Micro DMX interface or an Art-Net node.

**Does it make the show by itself?** Yes. It looks for intro, break, build, drop and outro, picks colours, movement and accents, and you change what you like. Your changes are kept for that track.

**Do DMX lamps and Philips Hue work in one show?** Yes: DMX lamps, Hue, Govee and lamps from Home Assistant play together.

**Can I try it without any lamps?** Yes. A 3D simulator of the room runs in the browser, and nothing is sent to a lamp until you allow it.

**Does it work with Serato, rekordbox or Engine DJ?** Not yet. Without VirtualDJ you can play your files in the editor.

## Coming from SoundSwitch?

| | |
|---|---|
| **Your SoundSwitch Micro DMX** | Supported. Close SoundSwitch first: only one program can hold it. The driver in this version has not lit a real lamp yet, see [what is not proven](#what-it-cannot-do-yet) |
| **Other interfaces** | Any Art-Net node (a small network-to-DMX box). Control One and other USB–DMX adapters: no |
| **Your DJ software** | VirtualDJ. Without it the editor plays music from your folders and finds the tempo itself |
| **Your fixtures** | About 490 models from the [Open Fixture Library](https://open-fixture-library.org) are built in; others you describe in a text file |
| **Your SoundSwitch shows** | There is an importer, but it needs numbers dug out of your project by hand. Brightness, colours and head positions come over; strobe, lasers, fog and gobos do not come over as they were |
| **Paid gigs** | Not covered by the free licence. [Ask first](#licence) |

If you need something proven for a paid night, stay with what you have. If you play at home and like tinkering, read on.

> [!WARNING]
> **Photosensitive epilepsy.** The program shows flashing light, on the screen too. Strobe is off at first, but the lights still pulse with the music. Strobe off does **not** make a show safe for a person with photosensitive epilepsy. Tell your guests before you start.
>
> **Laser.** A show laser can damage eyesight for good, also when reflected by a window, a mirror or a TV. Never aim it at eye level, at people, animals, cameras or the sky. The program does **not know** where a laser really points and does not replace shielding or a switch within reach.
>
> **Fog** can set off a smoke alarm and harm people with asthma. Air the room.

## Try it

You need Windows 10 or 11, [Python 3.12 or newer](https://www.python.org/downloads/) (tested on 3.13; tick “Add python.exe to PATH” when installing), a browser with 3D graphics, and an internet connection.

1. Download the repository: the green **Code → Download ZIP** button, then unpack it.
2. Double-click **`Uruchom.cmd`** (it means “Run”). The first time it downloads the libraries it needs and composes a sample track, so it takes longer.
3. The editor opens in your browser. Press **Space** or ▶.

The program runs as long as its black window is open. Close the window to stop it.

**Want your own music right away?** Click the track title in the editor and choose “Dodaj folder z muzyką” (Add a music folder). [Step by step](docs/HELP.md#your-first-show-for-your-own-music). Something wrong? See [common problems](docs/HELP.md#common-problems).

<details>
<summary>The same from the command line</summary>

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m lightshow.start
```

If port 8765 is taken: `.venv\Scripts\python -m lightshow.start --port 8766`.
</details>

The sample room, lamps and track in the pictures are made up. The program composes the music itself, so there are no other people's recordings here.

### The buttons in English

| Polish | English | |
|---|---|---|
| Edycja | Editor | the timeline; click it to jump, drag blocks to change them |
| Występ | Live | the desk: faders, live buttons, muted groups, blackout |
| Cisza do dropu | Quiet until the drop | only Hue stays on; the light comes back at the drop |
| Puść wszystko | Let go of everything | straight back to the show |
| Trzymam / Klikam | Hold / Click | how the live buttons work |
| Sam automat / Razem / Tylko moje | Automatic only / Together / Only mine | what plays |
| Styl automatu | Automatic style | bigroom, techno or disco |
| Kontrast, Czułość | Contrast, Sensitivity | how strong the show is and how much it follows the hits |
| Sekcje: Przerwa | Sections: Break | the other names are the same as in English |
| Głowy, Dym, Dom, Jasność | Moving heads, Fog, Home lights, Brightness | tracks on the timeline |
| Wycisz, Cofnij, Zapisano | Mute, Undo, Saved | |

With REC on, keys Q–I move the heads and 1–8 change colours while the music plays.

![The live page: faders for running the lights by hand](docs/zrzuty/wystep.jpg)

## Your own room and lamps

The first start makes a file, **`dane/ustawienia.json`**. It holds the size of your room, the furniture, the lamps, their DMX addresses and channels. You don't touch the code.

```json
"profiles": {
  "my_par": {"kind": "par", "channels": {"intensity": 1, "red": 2, "green": 3, "blue": 4}}
},
"lamps": [
  {"key": "par_window", "name": "PAR by the window", "profile": "my_par", "address": 1, "x": 0.5, "y": 0.0, "z": 2.4}
]
```

If your lamp is in the library, you don't need its channel table. Type its name and the program gives you the line to paste, with a free DMX address:

```powershell
.venv\Scripts\python -m lightshow.lampy intimidator spot
```

Then check the file. This lights nothing:

```powershell
.venv\Scripts\python -m lightshow.sprawdz
```

Every field, and how to connect VirtualDJ, Hue, Govee and Home Assistant, is described in [docs/USTAWIENIA.md](docs/USTAWIENIA.md). It is in Polish; a translator in your browser handles it well enough.

The `dane` folder is yours: settings, shows and keys to your lights. Once a day the program puts a copy of your shows in `dane/kopie`. Never send that folder to anyone.

## Real lamps

At first the program **sends nothing to any lamp**. It takes two things at once:

1. `true` next to what may light, in the `output` part of `dane/ustawienia.json`;
2. starting it with lamps, from PowerShell in the program's folder: `.\Uruchom.cmd --lampy`.

Strobe, lasers and fog are allowed separately, in the `allow` part. Until then they stay off, on the lamps and in the simulator, whatever the show says. A laser also needs a `laser_looks` entry with a setting you have checked yourself.

Before you let people in: stand by the power switch, start the program and check the lamps one by one.

**Stop the program by closing its window.** The lamps then get darkness. If you kill it in Task Manager, or the computer freezes or goes to sleep, nobody turns them off: the last light, even a laser or fog, may stay on. Turn off computer sleep and keep a power switch for the lamps within reach. [More](docs/HELP.md#what-happens-to-the-lamps-when-the-program-ends).

## What it cannot do yet

- **Stage output** goes through the SoundSwitch Micro DMX or an Art-Net node. No sACN, no other USB–DMX adapters.
- **Windows only.** VirtualDJ is the only DJ program it knows. Without it the editor plays music from your folders. The tempo it hears was right in 170 of 180 tracks of one private library, compared with VirtualDJ; tempo, beat and first bar together in 134. Buttons fix the rest.
- **It recognises a drop by the break before it.** When it hears no break, for example in a very short track, it finds no drop. We have not measured how often it is right on real music. You can fix the parts by hand.
- There can be one fog machine, and all lamps have to fit in one DMX universe. Lamps are entered in a text file, there is no wizard.
- There is no version number and no error log yet. Without a graphics card the 3D view almost stops (about 1 frame per second); ordinary laptops were not measured.
- Without internet the 3D view (three.js from jsDelivr and cdnjs) does not load. Shows, settings and music are never sent anywhere.
- **Not proven:** the live desk, controller pads and VirtualDJ's equaliser and stems following the lights are new and were checked with a pretend VirtualDJ only. Real lamps were driven in one room, by the version from before it was made configurable. This version was checked in the simulator. The first try of its DMX driver on a real interface failed with a write time-out, and the cause is not known yet. Art-Net was tested on one computer only, and nobody here has plugged in a lamp from the library. Hue, Govee, Home Assistant and VirtualDJ were not tested with anybody else's settings.

**Later, no dates:** a lamp wizard, an `.exe` installer, other DMX interfaces, an English interface, other DJ programs.

## Found a problem?

Look at the [help page](docs/HELP.md) first: your own music, a missing drop, common problems and getting a show back from a copy. If that doesn't help, open an issue and say what you did and what you saw. Please don't attach the `dane` folder: it can hold keys to your lights.

## For programmers

The Python server is in `lightshow/`, the pages in `sim/` (plain JavaScript, no build step), the sample room in `przyklad/`. Tests need no lamps, music or VirtualDJ:

```powershell
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
node --test (Get-ChildItem sim\*.test.mjs).FullName
```

Language models can propose shows through an MCP server, and you decide whether to take them: [docs/AGENT.md](docs/AGENT.md) (in Polish). The DMX driver is also a project of its own: [ssdmx](https://github.com/woitush/ssdmx).

## Licence

**Free for noncommercial use** under [PolyForm Noncommercial 1.0.0](LICENSE): at home, as a hobby, for study, in schools and charities. You may change it and pass it on under the same terms, with the `Required Notice` line from [NOTICE](NOTICE). The code is open to read, but this is not an open-source licence.

**Want to earn with it?** Selling it, a paid product or paid gigs need separate permission. Ask in Issues.

Built with the work of others: tempo detection, Art-Net and lamp import adapted from [dj-lights](https://github.com/gatordevin/dj-lights) (MIT), lamp descriptions from the [Open Fixture Library](https://github.com/OpenLightingProject/open-fixture-library) (MIT), the USB protocol from [QLC+ SoundSwitch Integration](https://github.com/jloops412/qlcplus-soundswitch-integration) (Apache-2.0). Thank you. Everything the program uses and on what terms: [CUDZE-MATERIALY.md](CUDZE-MATERIALY.md).

Art-Net™ Designed by and Copyright Artistic Licence.

This project is not connected with SoundSwitch, VirtualDJ, Philips Hue, Govee or Home Assistant. The names belong to their owners.
