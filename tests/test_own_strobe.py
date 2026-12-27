"""The owner's own strobe has no longest time and no pause; the automation's and an agent's keep theirs."""
from lightshow.looks import Deck
from lightshow.operator import Operator
from lightshow.show import Item, validate
from lightshow.warden import Warden
from test_blocks import PATH, ed, record  # noqa: F401  (ed is a fixture)
from test_looks import SPB, STROBE, bank_with
from test_warden import live, mine, play, rises, show  # noqa: F401  (live is a fixture)

LAMPS = {"fixtures": ["par_rgb_a", "cob_1"], "hz": 10.0, "color": "#ffffff"}


def auto(a, b):
    return Item("auto", "strobe", a, b, dict(LAMPS))


def test_a_strobe_moves_next_to_the_automations_and_next_to_another(ed):
    ed.show(PATH).items.append(auto(60, 60.25))
    n, _ = record(ed, "c", 20, 20.5, "Rec 3"), record(ed, "c", 40, 40.5, "Rec 3")
    ed.move_item(PATH, n, 61, 61.5)
    ed.move_item(PATH, n, 40.5, 41)
    assert ed.show(PATH).items[n].start_bar == 40.5
    assert any(i.layer == "auto" and i.effect == "strobe" and i.start_bar == 60 for i in ed.show(PATH).items)


def test_a_strobe_is_as_long_as_you_make_it(ed):
    n = record(ed, "c", 20, 20.5, "Rec 3")
    ed.set_length(PATH, [n], 4)
    ed.move_item(PATH, n, 20, 30)
    assert not validate(ed.show(PATH), ed.live.rig)


def test_a_strobe_of_the_automation_or_an_agent_is_yours_once_you_move_it(ed):
    items = ed.show(PATH).items
    agents = Item("reczne", "strobe", 70, 70.25, LAMPS | {"lane": "Agent", "by": "agent"})
    items += [auto(60, 60.25), agents]
    n = items.index(agents)
    for k in (n - 1, n):
        ed.move_item(PATH, k, 90, 98)
        ed.move_items(PATH, [n], 1) if k == n else None
    assert not validate(ed.show(PATH), ed.live.rig)


def test_an_old_fault_elsewhere_does_not_hold_a_block_in_place(ed):
    ed.show(PATH).items.append(auto(60, 70))                 # far too long for the automation
    n = record(ed, "z", 20, 20.5, "Rec 3")
    ed.move_item(PATH, n, 21, 21.5)
    assert ed.show(PATH).items[n].start_bar == 21


def test_the_automation_and_an_agent_keep_the_limits(ed):
    rig = ed.live.rig
    assert any("strobo" in e for e in validate(show(auto(1, 9)), rig))
    assert any("strobo" in e for e in validate(show(mine("strobe", 1, 9, lane="Agent", by="agent", **LAMPS)), rig))
    assert not validate(show(mine("strobe", 1, 9, **LAMPS), mine("strobe", 9.5, 12, **LAMPS)), rig)


def test_your_long_strobe_reaches_the_lamps_and_the_automations_melts(live):
    from lightshow.effects import HEADS, PARS
    every = {"fixtures": [*PARS, *HEADS, "cob_1", "cob_2"], "hz": 10.0, "color": "#ffffff"}
    channel = live.rig.address("cob_1", "intensity") - 1
    live.show = show(mine("strobe", 1, 5, **every))
    assert rises(play(live, 8)[-3 * 40:], channel) > 20       # still flashing in the last three seconds
    live.warden = Warden()
    live.show = show(Item("auto", "strobe", 1, 5, every))
    assert rises(play(live, 8)[-3 * 40:], channel) == 0


def test_the_stage_button_and_a_pad_last_as_long_as_they_are_held():
    op, deck = Operator(2.0), Deck(bank_with(STROBE), SPB)
    assert op.press("strobe", 0.0) is None and deck.press("1", 0, now=0.0)
    for n in range(1, 100):
        op.keepalive("strobe", n / 5); deck.keepalive("1", 0, now=n / 5)
    assert "strobe" in op.active(19.9) and deck.status(19.9)["active"]
    held = op.status(19.9)["holds"]["strobe"]
    assert held["max_s"] is None and held["left_s"] is None and held["pause_s"] == 0
    op.release("strobe", 20.0); deck.release("1", 0, now=20.0)
    assert op.press("strobe", 20.1) is None and deck.press("1", 0, now=20.1)
    assert "strobe" not in op.active(20.8)                    # a page that went away lets it go
