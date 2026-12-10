"""Opening situation for the demo.

Places are real Chennai localities; stock, people and cover figures are
simulated. Replace these lists with live feeds to run on real data.
"""

# Units one person uses per hour.
USE_PER_PERSON_HOUR = {"water": 0.2, "food": 0.125, "medicine": 0.001}
UNIT = {"water": "L", "food": "packs", "medicine": "kits"}
ITEM_NAME = {"water": "water", "food": "food packs", "medicine": "medicine kits"}

# id, name, lon, lat, stock, trucks based there
SUPPLIERS = [
    ("koyambedu", "Koyambedu Market", 80.1948, 13.0694,
     {"water": 14000, "food": 16000, "medicine": 0}, 2),
    ("ambattur", "Ambattur Warehouse", 80.1620, 13.0980,
     {"water": 22000, "food": 9000, "medicine": 40}, 2),
    ("park-town", "Park Town Medical Store", 80.2740, 13.0815,
     {"water": 3000, "food": 0, "medicine": 160}, 2),
    ("guindy", "Guindy Depot", 80.2080, 13.0100,
     {"water": 12000, "food": 9000, "medicine": 60}, 2),
]

# id, name, lon, lat, people, hours of cover left
SHELTERS = [
    ("velachery", "Velachery School", 80.2200, 12.9790, 640,
     {"water": 3.0, "food": 8.0, "medicine": 12.0}),
    ("adyar", "Adyar Community Hall", 80.2560, 13.0040, 420,
     {"water": 7.0, "food": 3.5, "medicine": 9.0}),
    ("mylapore", "Mylapore Relief Camp", 80.2680, 13.0340, 380,
     {"water": 11.0, "food": 9.5, "medicine": 3.0}),
    ("royapuram", "Royapuram Shelter", 80.2930, 13.1100, 510,
     {"water": 5.0, "food": 10.0, "medicine": 8.0}),
    ("perambur", "Perambur Railway Hall", 80.2430, 13.1150, 350,
     {"water": 9.0, "food": 5.5, "medicine": 11.0}),
    ("thoraipakkam", "Thoraipakkam Camp", 80.2310, 12.9420, 460,
     {"water": 6.8, "food": 7.5, "medicine": 5.0}),
    ("saidapet", "Saidapet School", 80.2230, 13.0230, 300,
     {"water": 6.3, "food": 6.6, "medicine": 8.5}),
    ("kodambakkam", "Kodambakkam Hall", 80.2240, 13.0520, 330,
     {"water": 7.2, "food": 6.2, "medicine": 6.9}),
]

# Share of normal city speed a loaded truck manages in heavy rain.
RAIN_SPEED = 0.6

# Already under water when the demo opens: low ground beside Pallikaranai marsh.
OPENING_FLOOD = (
    "Pallikaranai marsh",
    [[80.2060, 12.9440], [80.2190, 12.9480], [80.2215, 12.9600],
     [80.2130, 12.9680], [80.2030, 12.9610]],
)

# One-click backup for the live demo, in case drawing by hand goes wrong.
ADYAR_FLOOD = (
    "Adyar river",
    [[80.2270, 13.0080], [80.2360, 13.0075], [80.2450, 13.0120],
     [80.2510, 13.0170], [80.2490, 13.0215], [80.2400, 13.0190],
     [80.2290, 13.0150]],
)

# Low ground that floods first: id, name, rain (mm over 24 h) likely to flood it, outline.
# The areas are real; the outlines and rain limits are our own estimates.
WATCH_AREAS = [
    ("velachery-lake", "Velachery lake", 115,
     [[80.2090, 12.9840], [80.2150, 12.9830], [80.2180, 12.9880],
      [80.2160, 12.9930], [80.2100, 12.9925], [80.2075, 12.9880]]),
    ("vyasarpadi", "Vyasarpadi", 140,
     [[80.2530, 13.1040], [80.2610, 13.1030], [80.2650, 13.1090],
      [80.2610, 13.1140], [80.2540, 13.1130], [80.2510, 13.1080]]),
    ("adyar", ADYAR_FLOOD[0], 165, ADYAR_FLOOD[1]),
    ("cooum", "Cooum river at Chetpet", 205,
     [[80.2340, 13.0710], [80.2420, 13.0690], [80.2480, 13.0720],
      [80.2470, 13.0765], [80.2400, 13.0770], [80.2345, 13.0755]]),
]
