# Mapping object_value -> thème + (optionnel) tag d’anomalie
# NB: ce mapping est heuristique et extensible selon tes besoins.
# Valeurs typiques Mapillary (ex: 'traffic_sign', 'bench', 'bollard', 'trash_can', 'street_light', 'bus_stop', 'advertisement', 'manhole', 'bicycle_parking', 'crosswalk', ...)
NORMALIZE = {
    "traffic-sign": "traffic_sign",
    "traffic_sign": "traffic_sign",
    "sign": "traffic_sign",
    "bench": "bench",
    "bollard": "bollard",
    "trashcan": "trash_can",
    "trash_can": "trash_can",
    "litter": "trash",
    "street_light": "street_light",
    "lamp": "street_light",
    "bus_stop": "bus_stop",
    "advertisement": "advertisement",
    "bicycle_parking": "bicycle_parking",
    "manhole": "manhole",
    "crosswalk": "crosswalk",
}

# Thèmes -> classes *normalisées*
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
        "anomalies": {
            "object--garbage-bag", 
            "object--litter",
            "object--waste-container",
            "object--dumpster",
            "object--trash-can",  
        },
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

# Inverse map pour lookup rapide (robuste même si un thème n’a pas 'values')
OBJECT_TO_THEME = {
    v: theme
    for theme, cfg in THEMES.items()
    for v in cfg.get("values", set())
}

# Ensemble des valeurs considérées comme anomalies
ANOMALY_VALUES = set().union(*(cfg.get("anomalies", set()) for cfg in THEMES.values()))
