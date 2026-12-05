"""Built-in synonym dictionaries, grouped by domain.

This is a broad *seed* — deep coverage for automotive (including Toyota-
specific name variants), plus addresses (USPS-style), business suffixes,
and generic terms (numbers, measures, calendar, titles, US states).

Canonical = a short standard form; every alias folds to it so variants
compare equal ("chevy"~"chevrolet", "4X4"~"4WD", "CrewMax"~"crew cab").
Extend freely — and use the managed dictionary (~/.datavigil/synonyms.json)
for your own domain vocabulary.

domains lets callers enable a subset, e.g. auto-only matching skips the
address dictionary so "estate" resolves to "wagon" (car), not "est"
(place). Keys later in DOMAINS order win when all domains are on.
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# GENERIC — numbers, measures, calendar, titles, spelling variants
# ---------------------------------------------------------------------------
GENERIC_TOKENS: dict[str, str] = {
    # numbers / ordinals / roman numerals
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "ten": "10",
    "first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5",
    "sixth": "6", "seventh": "7", "eighth": "8", "ninth": "9", "tenth": "10",
    "1st": "1", "2nd": "2", "3rd": "3", "4th": "4", "5th": "5",
    "6th": "6", "7th": "7", "8th": "8", "9th": "9", "10th": "10",
    "ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7",
    "viii": "8", "ix": "9",
    # measures / units
    "feet": "ft", "foot": "ft", "inch": "in", "inches": "in",
    "meter": "m", "meters": "m", "metre": "m", "metres": "m",
    "kilometer": "km", "kilometers": "km", "kilometre": "km",
    "kilometres": "km", "kms": "km",
    "mile": "mi", "miles": "mi",
    "hour": "hr", "hours": "hr", "hrs": "hr",
    "minute": "min", "minutes": "min", "mins": "min",
    "second": "sec", "seconds": "sec", "secs": "sec",
    "liter": "l", "litre": "l", "liters": "l", "litres": "l",
    "gallon": "gal", "gallons": "gal", "gals": "gal",
    "pound": "lb", "pounds": "lb", "lbs": "lb",
    "kilogram": "kg", "kilograms": "kg", "kgs": "kg",
    "horsepower": "hp", "bhp": "hp",
    "kilowatt": "kw", "kilowatts": "kw",
    # calendar
    "january": "jan", "february": "feb", "march": "mar", "april": "apr",
    "june": "jun", "july": "jul", "august": "aug", "september": "sep",
    "sept": "sep", "october": "oct", "november": "nov", "december": "dec",
    "monday": "mon", "tuesday": "tue", "tues": "tue", "wednesday": "wed",
    "weds": "wed", "thursday": "thu", "thur": "thu", "thurs": "thu",
    "friday": "fri", "saturday": "sat", "sunday": "sun",
    # spelling variants / common words
    "colour": "color", "tyre": "tire", "tyres": "tire", "tires": "tire",
    "licence": "license", "catalogue": "catalog",
    "approximately": "approx", "maximum": "max", "minimum": "min",
    "average": "avg", "estimate": "est", "estimated": "est",
    "number": "no", "versus": "vs",
    # titles
    "mister": "mr", "doctor": "dr", "junior": "jr", "senior": "sr",
    # misc
    "and": "&", "the": "",
}

GENERIC_PHRASES: dict[str, str] = {}

# ---------------------------------------------------------------------------
# ADDRESS — USPS-style street suffixes, units, directionals, US states
# ---------------------------------------------------------------------------
ADDRESS_TOKENS: dict[str, str] = {
    # street suffixes
    "street": "st", "str": "st", "saint": "st",
    "avenue": "ave", "av": "ave", "aven": "ave",
    "boulevard": "blvd", "boul": "blvd",
    "road": "rd", "drive": "dr", "drv": "dr",
    "lane": "ln", "court": "ct", "place": "pl",
    "terrace": "ter", "terr": "ter", "circle": "cir",
    "highway": "hwy", "parkway": "pkwy", "square": "sq",
    "crossing": "xing", "alley": "aly", "annex": "anx", "anex": "anx",
    "bayou": "byu", "beach": "bch", "bend": "bnd",
    "bluff": "blf", "bluffs": "blf", "bottom": "btm",
    "branch": "br", "bridge": "brg", "brook": "brk",
    "burg": "bg", "canyon": "cyn", "cape": "cpe",
    "causeway": "cswy", "cliff": "clf", "cliffs": "clf",
    "club": "clb", "corner": "cor", "corners": "cor",
    "creek": "crk", "crescent": "cres", "dale": "dl",
    "dam": "dm", "divide": "dv", "estates": "est",
    "expressway": "expy", "extension": "ext", "falls": "fls",
    "ferry": "fry", "field": "fld", "fields": "fld",
    "flats": "flt", "ford": "frd", "forest": "frst",
    "forge": "frg", "fork": "frk", "forks": "frk",
    "garden": "gdn", "gardens": "gdns", "glen": "gln",
    "green": "grn", "grove": "grv", "harbor": "hbr", "harbour": "hbr",
    "haven": "hvn", "heights": "hts", "hollow": "holw",
    "inlet": "inlt", "island": "is", "islands": "is", "isle": "is",
    "knoll": "knl", "knolls": "knl", "lake": "lk", "lakes": "lk",
    "landing": "lndg", "light": "lgt", "lights": "lgt",
    "locks": "lck", "lodge": "ldg", "manor": "mnr",
    "meadow": "mdw", "meadows": "mdw", "mill": "ml", "mills": "ml",
    "mission": "msn", "mound": "mnd", "mountain": "mtn", "mtn": "mtn",
    "neck": "nck", "orchard": "orch", "pine": "pne", "pines": "pne",
    "plain": "pln", "plains": "pln", "point": "pt", "port": "prt",
    "prairie": "pr", "ranch": "rnch", "rapids": "rpds",
    "ridge": "rdg", "river": "riv", "shoal": "shl", "shoals": "shl",
    "shore": "shr", "shores": "shr", "spring": "spg", "springs": "spg",
    "spur": "spr", "stream": "strm", "summit": "smt",
    "trace": "trce", "track": "trk", "trail": "trl", "trailer": "trlr",
    "tunnel": "tunl", "turnpike": "tpke", "union": "un",
    "valley": "vly", "vista": "vis", "wells": "wls",
    "station": "sta", "township": "twp", "borough": "boro",
    "village": "vlg", "building": "bldg",
    # secondary units
    "suite": "ste", "suit": "ste", "apartment": "apt", "apart": "apt",
    "unit": "apt", "floor": "fl", "department": "dept", "room": "rm",
    "lot": "lot",
    # directionals
    "north": "n", "south": "s", "east": "e", "west": "w",
    "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
    # geographic / place names
    "mount": "mt", "fort": "ft", "junction": "jct",
    "usa": "us", "america": "us",
    # single-word US states -> USPS
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar",
    "california": "ca", "colorado": "co", "connecticut": "ct",
    "delaware": "de", "florida": "fl", "georgia": "ga", "hawaii": "hi",
    "idaho": "id", "illinois": "il", "indiana": "in", "iowa": "ia",
    "kansas": "ks", "kentucky": "ky", "louisiana": "la", "maine": "me",
    "maryland": "md", "massachusetts": "ma", "michigan": "mi",
    "minnesota": "mn", "mississippi": "ms", "missouri": "mo",
    "montana": "mt", "nebraska": "ne", "nevada": "nv",
    "ohio": "oh", "oklahoma": "ok", "oregon": "or", "pennsylvania": "pa",
    "tennessee": "tn", "texas": "tx", "utah": "ut", "vermont": "vt",
    "virginia": "va", "washington": "wa", "wisconsin": "wi",
    "wyoming": "wy",
    # common city abbreviations / nicknames (phrases below map the full names
    # to the same canonical short forms)
    "nyc": "ny", "vegas": "lv", "frisco": "sf", "philly": "philadelphia",
}

ADDRESS_PHRASES: dict[str, str] = {
    "po box": "pobox", "p o box": "pobox", "post office box": "pobox",
    "rural route": "rr", "county road": "cr", "county rd": "cr",
    "state route": "sr", "us highway": "ushwy", "us hwy": "ushwy",
    # multi-word US states / territories — longer phrases MUST precede shorter
    # prefixes they contain ("new york city" before "new york")
    "new york city": "ny",
    "new york": "ny", "new jersey": "nj", "new hampshire": "nh",
    "new mexico": "nm", "north carolina": "nc", "south carolina": "sc",
    "north dakota": "nd", "south dakota": "sd", "west virginia": "wv",
    "rhode island": "ri", "district of columbia": "dc",
    "puerto rico": "pr",
    # countries
    "united states": "us", "u s a": "us", "u s": "us",
    "united kingdom": "uk", "great britain": "uk",
    "united arab emirates": "uae",
    # city names -> canonical short forms (matching the tokens above)
    "los angeles": "la", "san francisco": "sf", "las vegas": "lv",
    "kansas city": "kc", "san fran": "sf", "washington dc": "dc",
    "salt lake city": "slc",
}

# ---------------------------------------------------------------------------
# BUSINESS — org suffixes & common company words
# ---------------------------------------------------------------------------
BUSINESS_TOKENS: dict[str, str] = {
    "incorporated": "inc", "corporation": "corp", "company": "co",
    "limited": "ltd", "proprietary": "pty",
    "manufacturing": "mfg", "international": "intl",
    "service": "svc", "services": "svc",
    "center": "ctr", "centre": "ctr",
    "associate": "assoc", "associates": "assoc", "brothers": "bros",
    "national": "natl", "enterprise": "ent", "enterprises": "ent",
    "technology": "tech", "technologies": "tech",
    "industry": "ind", "industries": "ind",
    "product": "prod", "products": "prod",
    "system": "sys", "systems": "sys",
    "solution": "sol", "solutions": "sol",
    "group": "grp", "holding": "hldgs", "holdings": "hldgs",
    "partner": "ptr", "partners": "ptr",
    "consulting": "consult", "consultants": "consult",
    "distribution": "dist", "distributors": "dist",
    "pharmacy": "pharm", "pharmaceutical": "pharm", "pharmaceuticals": "pharm",
    "laboratory": "lab", "laboratories": "lab",
    "hospital": "hosp", "medical": "med", "dental": "dent",
    "insurance": "ins", "financial": "fin",
    "communication": "comm", "communications": "comm",
    "electronics": "elec", "machinery": "mach", "equipment": "equip",
    "supplies": "supp", "furniture": "furn", "furnishings": "furn",
    "appliance": "appl", "appliances": "appl",
    "logistics": "log", "freight": "frt", "trucking": "trk",
    "realty": "rlty", "properties": "prop",
    "construction": "const", "contracting": "contr",
    "management": "mgmt", "administration": "admin",
    "engineering": "engr", "engineers": "engr",
    "development": "dev", "investment": "inv", "investments": "inv",
    "capital": "cap", "marketing": "mktg", "market": "mkt",
    "grocery": "groc", "shoppe": "shop",
    "institute": "inst", "institution": "inst", "academy": "acad",
    "university": "univ",
    "attorney": "atty", "attorneys": "atty", "legal": "leg",
    "physician": "phys", "physicians": "phys",
    "chiropractic": "chiro", "chiropractor": "chiro",
    "veterinary": "vet", "veterinarian": "vet",
}

BUSINESS_PHRASES: dict[str, str] = {}

# ---------------------------------------------------------------------------
# AUTO — makes, drivetrains, cabs, body styles, fuel/engine, features, and
# Toyota-specific model/name variants. Last in DOMAINS order so its
# canonical choices win when all domains are enabled.
# ---------------------------------------------------------------------------
AUTO_TOKENS: dict[str, str] = {
    # makes / brands (abbrev & slang)
    "chevy": "chevrolet", "vw": "volkswagen", "volks": "volkswagen",
    "benz": "mercedes", "merc": "mercedes",
    "bimmer": "bmw", "beemer": "bmw",
    "jag": "jaguar", "lambo": "lamborghini", "caddy": "cadillac",
    "olds": "oldsmobile", "subie": "subaru", "subbie": "subaru",
    "infinity": "infiniti",      # common misspelling
    "alfa": "alfaromeo", "aston": "astonmartin",
    # drivetrain
    "4x4": "4wd", "4x2": "2wd", "2x4": "2wd",
    "quattro": "awd", "4matic": "awd", "xdrive": "awd",
    "4motion": "awd", "syncro": "awd", "alltrac": "awd",
    "dually": "drw",
    # cab styles (single-word branded names)
    "crewmax": "crew cab", "supercrew": "crew cab",
    "supercab": "extended cab",
    # fuel / energy
    "gasoline": "gas", "petrol": "gas", "unleaded": "gas",
    "tdi": "diesel", "tdci": "diesel", "cdti": "diesel", "dci": "diesel",
    "hdi": "diesel", "jtd": "diesel", "jtdm": "diesel", "d4d": "diesel",
    "propane": "lpg", "ffv": "e85",
    "fcev": "h2", "hydrogen": "h2",
    "electric": "ev", "bev": "ev",
    "hev": "hybrid", "hsd": "hybrid",     # hsd = Toyota Hybrid Synergy Drive
    "mhev": "mhev",
    # engine / aspiration / transmission
    "turbocharged": "turbo", "biturbo": "twinturbo",
    "supercharger": "supercharged",
    "boxer": "flat", "wankel": "rotary",
    "automatic": "auto", "tiptronic": "auto",
    "gearbox": "trans", "transmission": "trans", "transaxle": "trans",
    "transmissions": "trans",
    "dsg": "dct", "pdk": "dct", "stronic": "dct", "dualclutch": "dct",
    "smg": "amt", "spd": "speed",
    "motor": "eng", "motors": "eng", "engine": "eng", "engines": "eng",
    # body styles
    "saloon": "sedan", "coupe": "coupe",
    "hatchback": "hatchback", "liftback": "liftback",
    "estate": "wagon", "avant": "wagon", "combi": "wagon",
    "sportwagon": "wagon", "sportwagen": "wagon",
    "cuv": "suv", "crossover": "suv",
    "minivan": "van", "mpv": "van",
    "pickup": "truck", "ute": "truck", "lorry": "truck",
    "cabriolet": "convertible", "cabrio": "convertible",
    "roadster": "convertible", "spyder": "convertible",
    "spider": "convertible",
    # doors
    "door": "dr", "doors": "dr",
    # features / equipment
    "moonroof": "sunroof",
    "gps": "nav", "navi": "nav", "navigation": "nav", "satnav": "nav",
    "bluetooth": "bt", "auxiliary": "aux",
    "fabric": "cloth",
    "alloys": "rims", "mags": "rims",
    "tinted": "tint", "tints": "tint",
    "xenon": "hid", "xenons": "hid", "hids": "hid",
    "pkg": "package",
    "esp": "esc", "vsc": "esc", "dsc": "esc", "vsa": "esc",
    "obdii": "obd2",
    "keyless": "keyless",
    # titles / condition / paperwork
    "cpo": "certified", "preowned": "preowned",
    "odometer": "odo", "rego": "reg", "registration": "reg",
    "exterior": "ext", "interior": "int",
    "remanufactured": "reman",
    # misc
    "humvee": "hmmwv", "lhd": "lhd", "rhd": "rhd",
    "swb": "swb", "lwb": "lwb", "srw": "srw", "drw": "drw",
    # Toyota model tokens
    "gt86": "gr86", "ft86": "gr86", "landcruiser": "landcruiser",
    "fjcruiser": "fjcruiser",
}

AUTO_PHRASES: dict[str, str] = {
    # drivetrain phrases
    "four wheel drive": "4wd", "4 wheel drive": "4wd",
    "four wheel": "4wd", "4 wheel": "4wd",
    "two wheel drive": "2wd", "2 wheel drive": "2wd",
    "all wheel drive": "awd", "all trac": "awd",
    "front wheel drive": "fwd", "rear wheel drive": "rwd",
    "symmetrical awd": "awd", "sh awd": "awd",
    "left hand drive": "lhd", "right hand drive": "rhd",
    "dual rear wheel": "drw", "dual rear wheels": "drw",
    "single rear wheel": "srw",
    "short wheelbase": "swb", "long wheelbase": "lwb",
    "pick up": "truck", "pickup truck": "truck", "semi truck": "semi",
    # cab styles
    "double cab": "crew cab", "mega cab": "crew cab",
    "quad cab": "crew cab", "dual cab": "crew cab",
    "extended cab": "extended cab", "ext cab": "extended cab",
    "king cab": "extended cab", "club cab": "extended cab",
    "access cab": "extended cab", "super cab": "extended cab",
    "extra cab": "extended cab", "space cab": "extended cab",
    "regular cab": "regular cab", "reg cab": "regular cab",
    "standard cab": "regular cab", "single cab": "regular cab",
    "short bed": "shortbed", "long bed": "longbed",
    "standard bed": "standardbed",
    # body styles
    "station wagon": "wagon", "shooting brake": "wagon",
    "sport wagon": "wagon", "people carrier": "van",
    "sport utility": "suv", "sport utility vehicle": "suv",
    "sun roof": "sunroof", "moon roof": "sunroof",
    # fuel / engine phrases
    "hybrid synergy drive": "hybrid", "plug in hybrid": "phev",
    "plug in": "phev", "battery electric": "ev", "mild hybrid": "mhev",
    "flex fuel": "e85", "fuel cell": "h2",
    "naturally aspirated": "na", "n a": "na",
    "twin turbo": "twinturbo", "dual clutch": "dct",
    "inline four": "i4", "inline 4": "i4",
    "inline six": "i6", "inline 6": "i6",
    "straight six": "i6", "straight 6": "i6",
    "flat four": "h4", "flat 4": "h4", "flat six": "h6", "flat 6": "h6",
    "automated manual": "amt", "semi automatic": "amt",
    "s tronic": "dct", "range extender": "rex",
    # features / packages
    "air conditioning": "ac", "air con": "ac", "a c": "ac",
    "power steering": "powersteering", "power windows": "powerwindows",
    "power locks": "powerlocks", "power seats": "powerseats",
    "power seat": "powerseats", "climate control": "climatecontrol",
    "traction control": "tractioncontrol",
    "stability control": "esc", "vehicle stability control": "esc",
    "anti lock brakes": "abs", "antilock brakes": "abs",
    "air bags": "airbags",
    "adaptive cruise": "acc", "adaptive cruise control": "acc",
    "cruise control": "cruise",
    "dual zone": "dualzone", "dual climate": "dualzone",
    "backup camera": "backupcam", "reverse camera": "backupcam",
    "rear camera": "backupcam", "rear view camera": "backupcam",
    "keyless entry": "keyless", "smart key": "keyless",
    "proximity key": "keyless",
    "push start": "pushstart", "push button start": "pushstart",
    "push to start": "pushstart",
    "remote start": "remotestart", "remote starter": "remotestart",
    "leather seats": "leather", "cloth seats": "cloth",
    "third row": "3row", "3rd row": "3row", "three row": "3row",
    "3 row": "3row",
    "running boards": "sidesteps", "side steps": "sidesteps",
    "nerf bars": "sidesteps",
    "bull bar": "bullbar", "brush guard": "bullbar",
    "grille guard": "bullbar", "roo bar": "bullbar",
    "push bar": "bullbar",
    "bed liner": "bedliner", "roof rack": "roofrack",
    "tow bar": "towbar", "tow hitch": "towbar",
    "alloy wheels": "rims", "mag wheels": "rims",
    "fog lights": "foglight", "fog lamps": "foglight",
    "window tint": "tint", "vinyl wrap": "wrap",
    "spare tire": "sparetire", "spare tyre": "sparetire",
    "car play": "carplay", "apple carplay": "carplay",
    "android auto": "androidauto", "sat nav": "nav",
    "lift kit": "liftkit", "suspension lift": "liftkit",
    "leveling kit": "levelkit",
    "tow package": "towpkg", "towing package": "towpkg",
    "trailer package": "towpkg",
    "sport package": "sportpkg", "premium package": "premiumpkg",
    "technology package": "techpkg", "tech package": "techpkg",
    "tonneau cover": "tonneau",
    # titles / condition / history
    "certified pre owned": "certified", "pre owned": "preowned",
    "one owner": "1owner", "single owner": "1owner", "1 owner": "1owner",
    "two owners": "2owners", "2 owners": "2owners",
    "clean title": "cleantitle", "salvage title": "salvagetitle",
    "rebuilt title": "rebuilttitle", "flood damage": "flooddamage",
    "accident free": "noaccident", "no accidents": "noaccident",
    "low miles": "lowmiles", "low mileage": "lowmiles",
    "high miles": "highmiles", "high mileage": "highmiles",
    "highway miles": "hwymiles",
    "service history": "servicehistory",
    "full service history": "servicehistory",
    "service records": "servicehistory",
    "as is": "asis", "or best offer": "obo",
    # makes — multi-word brand names -> single canonical token
    "mercedes benz": "mercedes", "alfa romeo": "alfaromeo",
    "aston martin": "astonmartin", "rolls royce": "rollsroyce",
    "harley davidson": "harleydavidson",
    "land rover": "landrover", "range rover": "rangerover",
    "bayerische motoren werke": "bmw",
    # model-name variants (spaced vs concatenated forms)
    "de soto": "desoto", "monte carlo": "montecarlo",
    "grand prix": "grandprix", "grand cherokee": "grandcherokee",
    "town & country": "townandcountry",
    "town and country": "townandcountry",
    # Toyota-specific variants
    "land cruiser": "landcruiser", "hilux surf": "4runner",
    "fj cruiser": "fjcruiser", "c hr": "chr",
    "mr 2": "mr2", "gr supra": "supra",
    "gt 86": "gr86", "gr 86": "gr86", "ft 86": "gr86",
    "hi lux": "hilux", "bz 4x": "bz4x",
    "grand highlander": "grandhighlander",
    "corolla cross": "corollacross", "crown signia": "crownsignia",
    "prius prime": "prius phev",      # Prius Prime IS the plug-in Prius
    "d 4d": "diesel",                 # "D-4D" folds to "d 4d"
}

# domain name -> (phrase map, token map). Later entries win on conflicts
# when everything is enabled — AUTO last is intentional.
DOMAINS: dict[str, tuple[dict, dict]] = {
    "generic": (GENERIC_PHRASES, GENERIC_TOKENS),
    "address": (ADDRESS_PHRASES, ADDRESS_TOKENS),
    "business": (BUSINESS_PHRASES, BUSINESS_TOKENS),
    "auto": (AUTO_PHRASES, AUTO_TOKENS),
}
