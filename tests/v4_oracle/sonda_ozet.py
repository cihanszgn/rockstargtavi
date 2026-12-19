import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
print(" ".join(k[:22] + "=" + ("RED" if v["izin"] else "green") for k, v in d.items()))
print({k: v for k, v in d.items() if k.startswith("DA10")})
