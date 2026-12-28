"""Art-Net on this computer only (127.0.0.1): the packet, the darkness at both ends, the switch in the settings."""
import copy
import socket

import pytest

from conftest import EXAMPLE
from lightshow import settings
from lightshow.artnet import ArtNet, address, packet
from lightshow.stage_line import StageLine, reason

FRAME = bytes(n % 256 for n in range(512))


def test_the_packet_is_the_one_from_the_standard():
    made = packet(FRAME, universe=0x0123, number=7)
    assert made[:8] == b"Art-Net\x00" and made[8:10] == b"\x00\x50"       # OpDmx, low byte first
    assert made[10:12] == b"\x00\x0e" and made[12] == 7 and made[13] == 0
    assert made[14:16] == b"\x23\x01" and made[16:18] == b"\x02\x00"      # universe low first, length high first
    assert made[18:] == FRAME and len(made) == 530
    with pytest.raises(ValueError):
        packet(FRAME[:100])


def test_dark_first_then_the_frames_then_dark_again():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as node:
        node.bind(("127.0.0.1", 0)); node.settimeout(2)
        with ArtNet("127.0.0.1", port=node.getsockname()[1]) as lamps:
            lamps.send(FRAME)
        got = [node.recv(2000) for _ in range(5)]
    assert [g[18:] == bytes(512) for g in got] == [True, False, True, True, True]
    assert [g[12] for g in got] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("text", ["255.255.255.255", "192.168.1.255", "0.0.0.0", "239.255.0.1", "wezel.local", "", None])
def test_only_one_device_never_the_whole_network(text):
    with pytest.raises(ValueError):
        address(text)


def _with(**more):
    return copy.deepcopy(EXAMPLE) | more


def test_the_settings_say_where_and_nothing_is_on_by_itself():
    assert settings.check(_with())["output"]["artnet"] is False
    got = settings.check(_with(output={"artnet": True}, artnet={"host": "192.168.1.50", "universe": 2}))
    assert got["output"]["artnet"] and got["artnet"] == {"host": "192.168.1.50", "universe": 2}


@pytest.mark.parametrize("more, said", [
    ({"output": {"artnet": True}}, "artnet.host"),
    ({"output": {"artnet": True}, "artnet": {"host": "192.168.1.255"}}, "całej sieci"),
    ({"output": {"artnet": True}, "artnet": {"host": "192.168.1.5", "universe": -1}}, "universe"),
    ({"output": {"artnet": True, "stage": True}, "artnet": {"host": "192.168.1.5"}}, "jedno wyjście"),
])
def test_what_cannot_work_is_told(more, said):
    with pytest.raises(settings.SettingsError, match=said):
        settings.check(_with(**more))


@pytest.mark.parametrize("error, said", [
    (RuntimeError("SoundSwitch is running; close it first"), "SoundSwitch jest włączony"),
    (RuntimeError("no SoundSwitch DMX Micro Interface is plugged in"), "kabel USB"),
    (RuntimeError("WinUsb_WritePipe failed: Windows error 121 (x)"), "wyjmij go z USB"),
    (RuntimeError("opening the interface (is another program using it?) failed: Windows error 5 (x)"), "inny program"),
    (RuntimeError("WinUsb_Initialize (does the interface use the WinUSB driver?) failed: Windows error 1 (x)"), "sterownik"),
    (OSError(10065, "no route"), "sieć"),
])
def test_the_reason_is_the_real_one(error, said):
    assert said in reason(error)


def test_the_window_says_what_windows_said_once():
    said = []

    def broken():
        raise RuntimeError("WinUsb_WritePipe failed: Windows error 121 (limit czasu)")
    line = StageLine(broken, said.append, retry_s=0.01).start()
    import time
    time.sleep(0.2); line.close()
    assert len(said) == 1 and "121" in said[0] and "wyjmij go z USB" in line.why
