# Help: first steps and common problems

[Po polsku](POMOC.md) · [Back to the main page](../README.md)

The interface is in Polish, so button names are given as you see them, with the English meaning.

## Your first show for your own music

For now the music folder goes into the settings file. There is no window for it yet.

1. Run `Uruchom.cmd` once, then close its black window. This makes the file `dane\ustawienia.json`.
2. Open that file in Notepad and find the line `"soundswitch": {}` at the end. Put your music folder above it, with double backslashes and a comma at the end:

   ```json
   "music": {"folders": ["D:\\Music"]},
   "soundswitch": {}
   ```

3. Save the file and start the program again.
4. In the editor click the track name at the top. A window called “Biblioteka VirtualDJ” (VirtualDJ library) opens. It always has that name, but tracks from your folder are there too. They appear as the program listens to them, about 3 seconds each.
5. Double-click a track. The program drafts a show for it.

Do you have VirtualDJ? Enter its database instead of a folder and the tempo will be more reliable:

```json
"virtualdj": {"databases": ["D:\\VirtualDJ\\database.xml"], "folder": "D:\\VirtualDJ", "midi_port": ""},
```

This replaces the `"virtualdj"` line that is already in the file. The program only reads VirtualDJ's files.

## It found no drop

It recognises a drop by the break before it. When it hears no break, it may mark only an intro and an outro, and the show stays calm to the end. It does not tell you. Fix it by hand:

1. Listen to the track and note the times where the drop starts and ends.
2. In the “Sekcje utworu” (track sections) panel click **Dodaj sekcję** (add section). The new one is a **Drop** already, but it lands in an arbitrary place: type its start in the “od” (from) field, for example `1:25`.
3. Add a second section where the drop ends and change its kind, for example to “Przerwa” (break) or “Groove”.
4. Click **Zapisz sekcje i przelicz pokaz** (save sections and recalculate the show). Your recordings stay.

If the lights miss the beat, fix the rhythm first, with the buttons under the sections: “Pół uderzenia dalej” (half a beat later), “Uderzenie dalej” (one beat later), “Tempo ×2” and “Tempo ÷2”.

## What happens to the lamps when the program ends

| What happened | Stage lamps |
|---|---|
| black window closed, Ctrl+C, an error in the program | the program sends darkness |
| USB cable pulled out | the program tries again every 2 seconds; what the lamp does meanwhile depends on the lamp |
| program killed in Task Manager, computer frozen, power cut | **nobody sends darkness** |
| computer goes to sleep | **nothing goes dark before sleep** |

In the last two cases a lamp may keep its last light, and a laser or a fog machine may keep running, because the program is what counts their time limits. We have not checked this on real lamps. So:

- turn off computer sleep while you play,
- wire the laser and the fog machine so that one switch within reach cuts them off,
- stop the program by closing its window, not in Task Manager.

After a start with `--lampy` the lamps glow dimly before the first track plays. That is intended.

## Common problems

| What you see | What to do |
|---|---|
| “Potrzebny jest Python 3.12 lub nowszy” (Python 3.12 or newer is needed) | Install [Python](https://www.python.org/downloads/), tick “Add python.exe to PATH” and run `Uruchom.cmd` again |
| “Port 8765 zajął inny program” (another program uses port 8765) | In PowerShell, in the program's folder: `.\Uruchom.cmd --port 8766` |
| “Lighting Director działa teraz jako sam symulator” (it is running as a simulator only) | Close the black window first, then start with `--lampy` |
| The black window disappeared | Start from PowerShell with `.\Uruchom.cmd`. The message then stays on the screen |
| A message about an error in the settings | Usually a missing comma or a single `\` in a path. Check with `.venv\Scripts\python -m lightshow.sprawdz` |
| No 3D picture | You need internet and hardware acceleration switched on in the browser |
| The 3D picture is very slow | The computer draws it without a graphics card. Switch on hardware acceleration in the browser. Without a card we measured about 1 frame per second |
| No timeline | Make the browser window larger. In a narrow one the timeline is lower, scroll down |
| A track is not in the library | Wait until the program has listened to it. It reads mp3, wav, flac, aiff and ogg |
| The USB interface is busy | Close SoundSwitch. Only one program can hold the interface |
| Hue stopped, but the live page says it plays | After the bridge restarts, start the program again. It does not notice by itself |
| The light froze after you closed the tab | Open the page again or close the program |
| The same track in another folder gets a different show | The automatic show depends on where the file is. Don't move music while you work on its show |

## Copies, and getting a show back

The program makes a copy **when it starts**, at most one a day, and keeps the last 30 in `dane\kopie`. Today's work may therefore not be in today's copy.

To go back to an older version:

1. Close the program and copy the whole `dane` folder somewhere safe.
2. Open the `pokazy-YYYY-MM-DD.zip` you want. The folders inside are laid out as in `dane`.
3. Copy what you want back into `dane`. Track shows are in `shows\tracks`, section fixes in `analysis`. The copy also holds `ustawienia.json`: don't overwrite yours if you want to keep the current settings.
4. Start the program.

## A new version of the program

Unpack it into a new folder and copy your `dane` folder there. Don't copy `.venv`, the program makes its own. Delete the old version only when the new one shows your shows.

## Reporting a problem

The program has no version number and no log file yet, so please write in [Issues](https://github.com/woitush/lighting-director/issues):

- when you downloaded it, and which Windows and browser you have,
- what you did and what you saw, best with a screenshot,
- the message from the black window, after starting from PowerShell.

For lamp problems the output of `.venv\Scripts\python -m lightshow.sprawdz` helps. It holds no keys, but it does hold lamp names and a path with your Windows user name, so read it before you paste it.

**Don't send the `dane` folder**: it can hold keys to your lights.
