# Mapping object_value -> thème + (optionnel) tag d’anomalie
# NB: ce mapping est heuristique et extensible selon tes besoins.

THEMES = {
    "Signalisation": {
        "values": {
            "object--traffic-sign",
            "object--traffic-sign-back",
            "object--traffic-light",
            "object--street-name-sign",
            "object--road-marking",
        },
        "anomalies": set(),  # pas de classe d’"absence" en détection brute
    },
    "Voirie": {
        "values": {
            "object--pothole",
            "object--curb",
            "object--crosswalk-plain",
            "object--drain",
            "object--speed-bump",
            "object--manhole",
            "object--crack",  # si dispo
        },
        "anomalies": {"object--pothole", "object--crack"},
    },
    "Propreté": {
        "values": {
            "object--trash-can",
            "object--waste-container",
            "object--garbage-bag",
            "object--litter",
            "object--dumpster",
        },
        "anomalies": {"object--garbage-bag", "object--litter"},
    },
    "Service Vert": {
        "values": {
            "object--tree",
            "object--bush",
            "object--vegetation",
            "object--grass",
            "object--plant",
        },
        "anomalies": set(),  # à spécialiser (débordements à inférer par règles spatiales)
    },
    "Mobilier urbain": {
        "values": {
            "object--bench",
            "object--bollard",
            "object--street-light",
            "object--pole",
            "object--bus-stop",
            "object--advertisement",
            "object--fence",
            "object--mailbox",
            "object--parking-meter",
        },
        "anomalies": set(),
    },
}

# Inverse map pour lookup rapide
OBJECT_TO_THEME = {}
for theme, cfg in THEMES.items():
    for v in cfg["values"]:
        OBJECT_TO_THEME[v] = theme

ANOMALY_VALUES = set()
for theme, cfg in THEMES.items():
    ANOMALY_VALUES |= cfg.get("anomalies", set())
