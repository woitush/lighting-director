import pytest

from lightshow.vdj_midi import DeckFeed


def cc(feed, number, value, t=0.0):
    feed.short(0xB0, number, value, t)


def send_ms(feed, base, ms):
    # VirtualDJ's order: highest part first, lowest last
    cc(feed, base + 2, ms // 16384)
    cc(feed, base + 1, (ms // 128) % 128)
    cc(feed, base, ms % 128)


def test_time_from_three_7bit_parts():
    feed = DeckFeed()
    send_ms(feed, 0x10, 192_053)
    assert feed.decks[1].time_ms == 192_053


def test_time_counts_only_when_the_lowest_part_arrives():
    feed = DeckFeed()
    send_ms(feed, 0x10, 16_383)
    cc(feed, 0x12, 1)                       # 16.384 s: high part already new, the rest still old
    assert feed.decks[1].time_ms == 16_383
    cc(feed, 0x11, 0)
    cc(feed, 0x10, 0)
    assert feed.decks[1].time_ms == 16_384


def test_bpm_and_position_deck2():
    feed = DeckFeed()
    cc(feed, 0x27, 14000 // 128)
    cc(feed, 0x26, 14000 % 128)
    cc(feed, 0x28, 64)
    assert feed.decks[2].bpm == pytest.approx(140.0)
    assert feed.decks[2].position == pytest.approx(64 / 127)


def test_play_and_audible_notes():
    feed = DeckFeed()
    feed.short(0x90, 0x10, 127, 1.0)
    feed.short(0x90, 0x21, 127, 1.0)
    assert feed.decks[1].playing and feed.decks[2].audible
    feed.short(0x80, 0x10, 0, 2.0)
    feed.short(0x90, 0x21, 0, 2.0)                 # note-on with velocity 0 = off
    assert not feed.decks[1].playing and not feed.decks[2].audible


def test_file_path_from_sysex():
    feed = DeckFeed()
    path = r"H:\Zespol Probny - Utwor (Remix).mp3"
    data = bytes([0xF0, 0x7D, 0x01]) + path.encode("ascii").ljust(120, b" ") + bytes([0xF7])
    feed.sysex(data, 0.0)
    assert feed.decks[1].path == path


def test_foreign_sysex_ignored():
    feed = DeckFeed()
    feed.sysex(bytes([0xF0, 0x47, 0x01, 0x41, 0xF7]), 0.0)
    assert feed.decks[1].path is None
