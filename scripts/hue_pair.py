"""Pair with the Hue bridge: waits until the round button on it is pressed, saves the key, lists the lamps.

It changes no lamp. The key stays out of the repository and is never printed.
Run:  python scripts/hue_pair.py ADDRESS-OF-THE-BRIDGE dane/prywatne/hue.json [minutes]
"""
import json, ssl, sys, time, urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
host, where, minutes = sys.argv[1], Path(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 else 15
if where.exists():
    sys.exit(f"Klucz już jest: {where}")
tls = ssl.create_default_context()        # the bridge signs its own certificate; it answers only at home
tls.check_hostname, tls.verify_mode = False, ssl.CERT_NONE


def ask(path, body=None, key=None):
    request = urllib.request.Request(f"https://{host}{path}", None if body is None else json.dumps(body).encode(),
                                     {"hue-application-key": key} if key else {})
    return json.loads(urllib.request.urlopen(request, timeout=5, context=tls).read())


bridge = ask("/api/config")
print("Mostek:", bridge["name"], bridge["modelid"], bridge["apiversion"], "- czekam na przycisk", flush=True)
until, got = time.time() + minutes * 60, None
while time.time() < until and not got:
    try:
        answer = ask("/api", {"devicetype": "lighting_director#pc", "generateclientkey": True})[0]
    except OSError as error:
        print("Mostek nie odpowiada:", error, flush=True); time.sleep(5); continue
    got = answer.get("success")
    if not got:
        if answer.get("error", {}).get("type") != 101:      # 101: the button has not been pressed yet
            sys.exit(f"Mostek odmówił: {answer}")
        time.sleep(1.5)
if not got:
    sys.exit("Nikt nie nacisnął przycisku, nic nie zapisano.")
where.parent.mkdir(parents=True, exist_ok=True)
where.write_text(json.dumps({"host": host, "bridge": bridge["bridgeid"], **got}), encoding="utf-8")
print("Sparowano, klucz zapisany.", flush=True)
for lamp in ask("/clip/v2/resource/light", key=got["username"])["data"]:
    print(lamp["metadata"]["name"], "| świeci" if lamp["on"]["on"] else "| zgaszona", "| kolor" if "color" in lamp else "| bez koloru", "|", lamp["id"])
for area in ask("/clip/v2/resource/entertainment_configuration", key=got["username"])["data"]:
    print("Strefa Entertainment:", area["metadata"]["name"], len(area["channels"]), "kanałów")
