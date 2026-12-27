"""The first 32 autoloops (4 banks × 8), built from the blocks in lightshow.autoloops.

    python -m lightshow.autoloops_bank      # writes them to autoloops.json in the data folder, to be changed there
"""

from __future__ import annotations

import json

from .settings import DATA

BANK_PATH = DATA / "autoloops.json"


def _h(position, motion="stop", cycle=2, size="medium", phase="together", step=False):
    return {"position": position, "motion": motion, "cycle": cycle, "step": step, "phase": phase, "size": size}


def _l(name, palette, pars, heads, palette_b=None, cob="off", strobe="off", pars_level=0.8, heads_level=0.7):
    loop = {"name": name, "palette": palette, "pars": pars, "pars_level": pars_level, "heads": heads,
            "heads_level": heads_level, "cob": cob, "strobe": strobe}
    if palette_b:
        loop["palette_b"] = palette_b
    return loop


def autoloop_bank() -> dict[str, list[dict]]:
    return {
        "dynamic": [
            _l("Chase Storm", "Red Blue Split", "chase", _h("center", "eight", 1, "large", "wave"), cob="hit1"),
            _l("Pink Fire", "Pink Teal Split", "pingpong", _h("crossed", "pan", 0.5, "large", "mirror"),
               palette_b="Violet Orange", cob="hit1"),
            _l("Strobe Drop", "Cyan White", "pulse", _h("fan", "circle", 1, "large", "wave"), cob="hit1", strobe="end16"),
            _l("Lime Rush", "Lime Magenta", "sparkle", _h("center", "circle", 0.5, "medium", "alternate"), cob="build"),
            _l("Amber Blaze", "Warm Amber", "alternate", _h("decenter", "pan", 0.5, "large", "alternate"),
               palette_b="Deep Red", cob="hit1"),
            _l("Ice Storm", "Ice Blue", "chase", _h("up", "circle", 1, "large", "wave"),
               palette_b="Cyan White", cob="build", strobe="end16"),
            _l("Red Alert", "Deep Red", "pulse", _h("down", "pan", 0.5, "large", "alternate", step=True),
               cob="hit1", pars_level=0.9),
            _l("Full Power", "Red Blue Split", "pulse", _h("center", "eight", 0.5, "large", "mirror"),
               palette_b="Pink Teal Split", cob="build", strobe="end16", pars_level=0.95, heads_level=0.85),
        ],
        "upbeat": [
            _l("Pink Pulse", "Pink Teal Split", "pulse", _h("center", "pan", 1, "medium", "mirror")),
            _l("Red Blue Bounce", "Red Blue Split", "pulse13", _h("crossed", "pan", 1, "medium", "alternate")),
            _l("Amber Beat", "Warm Amber", "pulse", _h("fan", "tilt", 1, "medium", "wave"), palette_b="Violet Orange"),
            _l("Cyan Chase", "Cyan White", "chase", _h("center", "circle", 2, "medium", "wave")),
            _l("Lime Jump", "Lime Magenta", "alternate", _h("decenter", "pan", 1, "medium", "mirror")),
            _l("Ice Step", "Ice Blue", "pulse", _h("center", "circle", 1, "medium", step=True)),
            _l("Violet Swing", "Violet Orange", "pingpong", _h("fan", "pan", 2, "medium", "mirror")),
            _l("Red Hit", "Deep Red", "pulse13", _h("down", "tilt", 1, "small"), palette_b="Red Blue Split", cob="hit1"),
        ],
        "smooth": [
            _l("Ice Drift", "Ice Blue", "breathe", _h("center", "circle", 4, "small"), pars_level=0.6, heads_level=0.5),
            _l("Amber Glow", "Warm Amber", "breathe", _h("fan", "pan", 4, "small", "mirror"), pars_level=0.6, heads_level=0.5),
            _l("Deep Red Calm", "Deep Red", "static", _h("down"), pars_level=0.45, heads_level=0.4),
            _l("Teal Waves", "Pink Teal Split", "breathe", _h("decenter", "tilt", 4, "small", "wave"), pars_level=0.6),
            _l("Violet Haze", "Violet Orange", "breathe", _h("up", "circle", 4, "small", "wave"), pars_level=0.55),
            _l("Cyan Float", "Cyan White", "static", _h("center", "eight", 4, "small"), pars_level=0.5, heads_level=0.5),
            _l("Slow Split", "Red Blue Split", "breathe", _h("crossed", "pan", 4, "small", "mirror"), palette_b="Ice Blue"),
            _l("Lime Mist", "Lime Magenta", "breathe", _h("fan", "tilt", 4, "small", "alternate"), pars_level=0.55),
        ],
        "random": [
            _l("Sparkle Teal", "Pink Teal Split", "sparkle", _h("fan", "tilt", 2, "medium", "wave")),
            _l("Mixed Split", "Violet Orange", "alternate", _h("crossed", "circle", 2, "medium", "alternate"),
               palette_b="Lime Magenta"),
            _l("Disco Ice", "Ice Blue", "sparkle", _h("center", "circle", 0.5, "small", "wave")),
            _l("Red Ping", "Red Blue Split", "pingpong", _h("left", "pan", 1, "medium", "mirror")),
            _l("Warm Sweep", "Warm Amber", "chase", _h("fan", "pan", 1, "large", "mirror")),
            _l("Cyan Steps", "Cyan White", "pulse13", _h("decenter", "circle", 1, "medium", "wave", step=True)),
            _l("Magenta Rain", "Lime Magenta", "sparkle", _h("down", "eight", 2, "medium", "alternate"),
               palette_b="Pink Teal Split", cob="hit1"),
            _l("Deep Pulse", "Deep Red", "breathe", _h("up", "pan", 2, "medium", "wave"), palette_b="Violet Orange"),
        ],
    }


def main() -> None:
    BANK_PATH.write_text(json.dumps({"banks": autoloop_bank()}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"zapisano {BANK_PATH}")


if __name__ == "__main__":
    main()
