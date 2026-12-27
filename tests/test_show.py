from lightshow.grid import Grid
from lightshow.show import Item, Show, load_show, save_show


def test_show_roundtrip(tmp_path):
    show = Show(track={"path": r"H:\a.mp3", "length_s": 12.5}, grid=Grid(128, 0.25),
                items=[Item("auto", "hit", 1, 2, {"fixtures": ["cob_1"], "level": 1.0})])
    path = tmp_path / "s.json"
    save_show(show, path)
    assert load_show(path) == show
