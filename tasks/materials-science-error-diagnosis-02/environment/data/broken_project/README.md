# CP2K-style periodic site audit

Run `python reproduce.py --json /tmp/result.json`. Cell vectors are stored as rows and
Cartesian coordinates obey `cart = fractional @ cell`. The project is an extracted,
minimal reproduction of a periodic-coordinate regression.
