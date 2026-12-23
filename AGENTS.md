# For AI agents

`README.md` says what this is. This file says how to install it for someone, and how to work on the code.

## Installing it for a person

Ask only what you cannot find out: which always-on machine to use and how to reach it. It must be in the same network
as the TV. Linux with systemd: use `install.sh`. Docker on Linux: use `compose.yaml` (commands in the README).

1. **Before you start,** ask the person to turn the TV on and stay near it with the remote. One step needs them.
2. Clone the repository to a permanent folder on that machine, as a normal user, not root.
3. Check that port 8080 is free (`ss -ltn`). If not, create `data/config.json` with `{"port": 8090}` first;
   setup keeps it.
4. Tell the person: "In a moment the TV will show a request. Press Accept." Then run `./install.sh`. It never asks
   questions in the terminal, waits up to 90 seconds for that press, and may ask for the sudo password.
   - Exit code 2 means the person or you must do something; the output says what. Several TVs found: ask which ones,
     then `./install.sh --all`, or `./install.sh --ip ADDRESS --name "Bedroom"` for each. Every TV asks for its own Accept. Not accepted in time: warn the person again and rerun. Rerunning is safe.
   - `sudo apt install python3-venv` if it says the venv module is missing.
5. Check the result, and do not report success without it:
   - `.venv/bin/python -m tuner check` prints the model and "settings read", exit code 0.
   - `curl -s http://localhost:8080/api/state` has `"online": true`.
6. Ask the person which model the TV is, and choose it at the bottom of the page ("TV model"), or:
   `curl -s -H 'Content-Type: application/json' -d '{"model": "C2"}' http://localhost:8080/api/model`. The names are the
   keys of `models` in `profiles/lg-oled.json`; `"none"` if it is not there. With several TVs, add `"tv": "tv2"`; the ids
   are in `tvs` of `/api/state`. This changes no picture setting.
7. Tell the person the address to open on the phone (`http://MACHINE_ADDRESS:8080`), that "Add to Home Screen" makes it
   open like an app, and that a fixed address for the TV in the router keeps it working.

Do not:
- change picture settings to test. Reading is enough; the person's settings are theirs;
- turn the TV off and on without asking: someone may be watching;
- open the port to the internet or set up a public tunnel: there is no password;
- print, copy or commit anything from `data/`: `keys.sqlite` lets its holder control the TV.

## Working on the code

- `tuner/tv.py`: the TV over one connection. `tuner/recommend.py`, `tuner/undo.py`: advice and taking it back.
  `tuner/app.py`: `App` joins them for one TV, `Home` holds
  the `App` of each TV. `tuner/setup.py`: finding, pairing and forgetting TVs. `tuner/server.py`: HTTP. `tuner/web/index.html`: the whole page, no build step.
- `profiles/lg-oled.json`: recommended values for every model. `years` holds what the guides of a year agree on, and may
  start from another year (`like`) with some values changed; `models` holds only what a model's own guide says differently;
  `null` removes a value. Keys and values are the TV's own (`"gamma": "high2"` is BT.1886, `"colorTemperature": -40` is
  Warm 40); the lists per model are in
  [bscpylgtv's docs](https://github.com/chros73/bscpylgtv/tree/master/docs), and `tuner/schema.py` has all that are allowed.
- To add a model: read a guide for it, add its link to `sources` and the model to `models` with what differs, run the
  tests. Each value must come from a source the file names. Do not add a value from memory.
- `identify` in `tuner/recommend.py` works out the model. Most TVs only tell the name of their board, which gives the
  year: a guess, shown as one until the person chooses.
- Newer firmware answers bscpylgtv's signature with "403 Pairing rejected: blacklisted certificate detected" and shows no
  request. Pairing then tries again without it (`connect_new` in `tuner/tv.py`) and keeps a mark next to the key. A TV paired without it may refuse to tell its firmware
  version (401); the model and all settings still work (seen on a G3).
- A TV closes new connections for a while (code 1008, "Try Again Later") when it is in standby or gets many of them. Retry
  rarely, with long pauses.
- TruMotion is written with `current_app`. On a C2 with HDR10 on HDMI 1 that write reached every HDR mode; with SDR on
  HDMI 3 it stayed in its mode. `set_picture_settings` for one named mode answers `returnValue: true` and changes nothing.
- Never apply advice by itself. The TV does not say whether a mode was adjusted (`pictureSettingModified` is refused on
  a C2 with webOS 7), so the page cannot know what it would overwrite.
- Every text a reader sees exists in English and Russian (`I18N` in the page).
- Python 3.9, standard library plus bscpylgtv. Tests need no TV: `.venv/bin/python -m unittest`.
- See the page with a pretend TV: `.venv/bin/python -m tuner --demo --port 8099`.
