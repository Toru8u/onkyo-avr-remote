from enum import Enum

APP_VERSION = "0.2.0"

DEFAULT_MAX_VOLUME = 55

DIMMER_LEVELS = [
    ("00", "Bright"),
    ("01", "Dim"),
    ("02", "Dark"),
]

DYNAMIC_VOLUME_LEVELS = [
    ("00", "Off"),
    ("01", "Light"),
    ("02", "Med"),
    ("03", "Heavy"),
]

AUDYSSEY_MODES = [
    ("00", "Off"),
    ("01", "Movie"),
    ("02", "Music"),
]

LATE_NIGHT_MODES = [
    ("00", "Off"),
    ("01", "Low"),
    ("02", "High"),
]

SLEEP_OPTIONS = [0, 15, 30, 60, 90]

class ListeningMode(Enum):
    ALL_STEREO = "all-ch-stereo"
    STEREO = "stereo"
    DIRECT = "direct"
    MOVIE = "movie"
    FULL_MONO = "full-mono"
    AUTO = "auto"
    MUSIC = "music"
    GAME = "pliix-game"
    MONO = "mono"
    THEATER = "theater-dimensional"
    THX = "thx"
    THX_DTS = "dts-neural-x-thx-cinema"
    SURROUND = "surround"

    PLIIX_MOVIE = "pliix-movie"
    DOLBY_ATMOS = "dolby-atmos"
    
    PLII = "plii"
    PURE_AUDIO = "pure-audio"
    PLIX_MUSIC = "pliix-music"
    NEO_X_MUSIC = "neo-x-music"
    PLIX_THX_MUSIC = "pliix-thx-music"
    NEO_X_THX_MUSIC = "neo-x-thx-music"
    ORCHESTRA = "orchestra"
    UNPLUGGED = "unplugged"
    STUDIO_MIX = "studio-mix"


class Source(Enum):
    BD_DVD = "bd"
    CBL_SAT = "cbl"
    GAME = "game"
    PC = "pc"
    AUX = "aux1"
    TV_CD = "tv/cd"
    NET = "network"
    USB = "usb"
    TUNER = "fm"


SOURCE_LABELS = {
    Source.BD_DVD: "BD/DVD",
    Source.CBL_SAT: "CBL/SAT",
    Source.GAME: "GAME",
    Source.PC: "PC",
    Source.AUX: "AUX",
    Source.TV_CD: "TV/CD",
    Source.NET: "NET",
    Source.USB: "USB",
    Source.TUNER: "TUNER",
}

SOURCE_ALIASES = {
    Source.BD_DVD: ("bd", "dvd", "10"),
    Source.CBL_SAT: ("cbl", "sat", "video2", "01"),
    Source.GAME: ("game", "game/tv", "game1", "video3", "02"),
    Source.PC: ("pc", "video6", "05"),
    Source.AUX: ("aux", "aux1", "video4", "03"),
    Source.TV_CD: ("tv/cd", "cd", "23"),
    Source.NET: ("network", "net", "2b"),
    Source.USB: ("usb", "29", "2c"),
    Source.TUNER: ("fm", "am", "tuner", "24", "25", "26"),
}
