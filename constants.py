from enum import Enum

APP_VERSION = "0.1.0"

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
    THX = "dolby-surround-thx-cinema"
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
    GAME = "GAME"
    AUX = "aux"
    PC = "PC"
    TV_CD = "TV/CD"
    NET = "NETWORK"
    USB = "USB"
