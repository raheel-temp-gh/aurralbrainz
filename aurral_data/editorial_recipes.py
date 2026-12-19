from dataclasses import dataclass

@dataclass(frozen=True)
class ChannelDef:
    key: str
    name: str
    genres: tuple[str, ...]
    fresh_name: str
    now_name: str
    rising_name: str


CHANNELS: tuple[ChannelDef, ...] = (
    ChannelDef("pop", "Pop", ("pop", "dance-pop", "electropop", "synth-pop", "art-pop", "indie-pop", "teen-pop", "k-pop", "j-pop", "alt-pop", "alternative-pop"), "Fresh Pop", "Pop Hits Now", "Rising Pop"),
    ChannelDef("rock", "Rock", ("rock", "classic-rock", "hard-rock", "pop-rock", "soft-rock", "blues-rock", "psychedelic-rock", "progressive-rock", "garage-rock", "glam-rock", "southern-rock", "heartland-rock", "arena-rock"), "Hot New Rock", "Rock Now", "Rising Rock"),
    ChannelDef("indie-alternative", "Indie & Alternative", ("indie-rock", "alternative-rock", "indie-pop", "post-punk", "shoegaze", "dream-pop", "britpop", "grunge", "emo", "midwest-emo", "post-punk-revival", "neo-psychedelia", "math-rock", "noise-pop", "bedroom-pop", "post-rock", "lo-fi-indie", "chamber-pop"), "New Alternative", "Indie Rock Now", "Alt Radar"),
    ChannelDef("hip-hop", "Hip-Hop", ("hip-hop", "pop-rap", "trap", "east-coast-hip-hop", "west-coast-hip-hop", "boom-bap", "hardcore-hip-hop", "gangsta-rap", "alternative-hip-hop", "southern-hip-hop", "conscious-hip-hop", "jazz-rap", "abstract-hip-hop", "uk-hip-hop", "drill", "grime"), "Fresh Rap", "Hot Urban", "New School Rap"),
    ChannelDef("r-b", "R&B", ("r-b", "contemporary-r-b", "alternative-r-b", "neo-soul", "quiet-storm", "new-jack-swing"), "Fresh R&B", "Hot R&B", "R&B New Gen"),
    ChannelDef("soul-funk", "Soul & Funk", ("soul", "funk", "neo-soul", "motown", "pop-soul", "psychedelic-soul", "disco", "p-funk", "deep-soul", "northern-soul", "boogie", "jazz-funk"), "Fresh Soul", "Soul & Funk Now", "Rising Soul"),
    ChannelDef("electronic", "Electronic", ("electronic", "electronica", "idm", "downtempo", "trip-hop", "synthwave", "ambient-techno", "breakbeat", "electro", "indietronica", "glitch", "uk-garage", "dubstep", "future-garage", "chillwave", "vaporwave"), "New Electronic", "Electropolis Now", "Beats of Tomorrow"),
    ChannelDef("dance-club", "Dance & Club", ("dance", "house", "deep-house", "tech-house", "techno", "melodic-techno", "hard-techno", "drum-and-bass", "jungle", "trance", "edm", "club", "nu-disco", "french-house", "eurodance", "afro-house", "acid-house", "progressive-house", "garage-house"), "New Dance", "Club Rush", "Rising Club"),
    ChannelDef("jazz", "Jazz", ("jazz", "cool-jazz", "hard-bop", "bebop", "post-bop", "modal-jazz", "jazz-fusion", "smooth-jazz", "acid-jazz", "nu-jazz", "vocal-jazz", "contemporary-jazz", "spiritual-jazz", "big-band", "swing", "bossa-nova", "latin-jazz", "free-jazz"), "Fresh Jazz", "Jazz Now", "Next Gen Jazz"),
    ChannelDef("folk-acoustic", "Folk & Acoustic", ("folk", "indie-folk", "contemporary-folk", "folk-rock", "folk-pop", "singer-songwriter", "chamber-folk", "americana", "bluegrass", "traditional-folk", "celtic-folk", "acoustic-rock"), "New Folk", "Folk Now", "Rising Folk"),
    ChannelDef("metal", "Metal", ("metal", "heavy-metal", "thrash-metal", "death-metal", "black-metal", "doom-metal", "progressive-metal", "metalcore", "nu-metal", "alternative-metal", "power-metal", "stoner-metal", "sludge-metal", "symphonic-metal", "folk-metal", "post-metal", "deathcore"), "Metal Radar", "Heavy League", "Rising Metal"),
    ChannelDef("punk-hardcore", "Punk & Hardcore", ("punk", "punk-rock", "pop-punk", "hardcore-punk", "post-hardcore", "skate-punk", "ska-punk", "melodic-hardcore", "garage-punk", "celtic-punk", "anarcho-punk", "noise-rock"), "Fresh Punk", "Punk! Now", "Rising Punk"),
    ChannelDef("country-americana", "Country & Americana", ("country", "americana", "alternative-country", "country-rock", "outlaw-country", "bluegrass", "country-pop", "honky-tonk", "contemporary-country", "alt-country"), "New Country", "Country Now", "Young Guns"),
    ChannelDef("blues", "Blues", ("blues", "blues-rock", "chicago-blues", "electric-blues", "delta-blues", "acoustic-blues", "soul-blues", "rhythm-and-blues"), "Fresh Blues", "Blues Today", "Rising Blues"),
    ChannelDef("classical", "Classical", ("classical", "modern-classical", "contemporary-classical", "baroque", "romantic", "minimalism", "orchestral", "opera", "chamber-music", "neoclassical"), "New Classical", "Classical Now", "NextGen Classical"),
    ChannelDef("latin", "Latin", ("latin", "reggaeton", "salsa", "cumbia", "latin-pop", "latin-rock", "bachata", "mpb", "bossa-nova", "samba", "corridos", "bolero", "latin-alternative", "tango", "merengue"), "Novedades", "Fuego Latino", "Nueva Ola"),
    ChannelDef("afro-global", "Afro & Global", ("afrobeats", "afrobeat", "amapiano", "afropop", "highlife", "desert-blues", "mbalax", "soukous", "ethio-jazz", "bhangra", "flamenco", "fado", "raï"), "New Afro", "Afro Hits", "Rising Afro"),
    ChannelDef("reggae-dub", "Reggae & Dub", ("reggae", "dub", "roots-reggae", "dancehall", "ska", "rocksteady", "lovers-rock"), "Fresh Reggae", "Reggae Now", "Rising Dub"),
    ChannelDef("ambient", "Ambient & Chill", ("ambient", "drone", "new-age", "ambient-pop", "dark-ambient", "space-ambient", "chillout", "lo-fi-hip-hop", "downtempo"), "Fresh Ambient", "Ambient Now", "Rising Ambient"),
    ChannelDef("soundtracks", "Film & Games", ("soundtrack", "film-score", "video-game-music", "anime", "musical", "television-music"), "New Scores", "On Screen Now", "Rising Scores"),
)

CHANNEL_BY_KEY = {c.key: c for c in CHANNELS}

GENRE_TO_CHANNELS: dict[str, list[str]] = {}
for _ch in CHANNELS:
    for _g in _ch.genres:
        GENRE_TO_CHANNELS.setdefault(_g, []).append(_ch.key)


def channels_for_genres(genre_keys: list[str], limit: int = 2) -> list[str]:
    counts: dict[str, int] = {}
    for g in genre_keys:
        for ch in GENRE_TO_CHANNELS.get(g, ()):
            counts[ch] = counts.get(ch, 0) + 1
    return [k for k, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]]


@dataclass(frozen=True)
class MoodRecipe:
    id: str
    name: str
    description: str
    archetype: str
    tier: int
    channels: tuple[str, ...]
    moods: tuple[str, ...]
    moments: tuple[str, ...]
    genres: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    exclude_genres: tuple[str, ...] = ()
    anchors: tuple[tuple[str, str], ...] = ()
    size: int = 50
    min_year: int | None = None
    max_year: int | None = None
    acoustic_only: bool = False
    instrumental_only: bool = False
    female_only: bool = False
    season: str | None = None
    cover_style: str = "mood"


MOOD_RECIPES: tuple[MoodRecipe, ...] = (
    MoodRecipe(
        "mood-cozy-coffeeshop", "Cozy Coffeeshop",
        "Warm acoustic folk and soft indie for slow mornings.",
        "moment", 1, ("folk-acoustic", "indie-alternative"), ("chill", "warm"), ("morning", "coffeehouse", "focus"),
        genres=("indie-folk", "contemporary-folk", "singer-songwriter", "chamber-folk", "folk-pop", "acoustic-rock"),
        tags=("acoustic", "cozy", "coffeehouse", "mellow", "warm", "chill", "relaxing"),
        anchors=(("Phoebe Bridgers", "Scott Street"), ("Novo Amor", "Anchor"), ("Bon Iver", "Holocene"), ("The Shins", "New Slang"), ("Fleet Foxes", "White Winter Hymnal")),
        size=75, cover_style="mood",
    ),
    MoodRecipe(
        "mood-super-sad", "super sad",
        "Sad but beautiful indie and alternative songs to stare at the ceiling to.",
        "mood", 1, ("indie-alternative", "pop"), ("sad", "melancholic"), ("late-night",),
        genres=("dream-pop", "indie-folk", "sadcore", "slowcore", "bedroom-pop", "ambient-pop", "indie-rock", "alternative-pop"),
        tags=("sad", "melancholic", "melancholy", "heartbreak", "bittersweet", "somber"),
        anchors=(("Beach House", "Space Song"), ("Lord Huron", "The Night We Met"), ("Radiohead", "No Surprises"), ("Cigarettes After Sex", "Apocalypse"), ("Phoebe Bridgers", "Funeral")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-sunday-morning", "Sunday Morning Vinyl",
        "Easy golden-hour soul, classic folk-rock, and zero alarms.",
        "moment", 1, ("soul-funk", "rock", "folk-acoustic"), ("feel-good", "warm"), ("morning", "chill"),
        genres=("soul", "soft-rock", "folk-rock", "pop-soul", "motown", "blue-eyed-soul", "singer-songwriter"),
        tags=("warm", "feel good", "mellow", "happy", "relaxing", "nostalgic"),
        anchors=(("Bill Withers", "Lovely Day"), ("Fleetwood Mac", "Dreams"), ("Van Morrison", "Brown Eyed Girl"), ("Al Green", "Let's Stay Together"), ("Stealers Wheel", "Stuck in the Middle With You")),
        size=60, max_year=1995, cover_style="mood",
    ),
    MoodRecipe(
        "mood-midnight-drive", "Midnight Highway",
        "Neon synths, rain on the windshield, and nowhere to be.",
        "moment", 1, ("electronic", "indie-alternative"), ("nocturnal", "dark"), ("late-night", "road-trip"),
        genres=("synthwave", "dream-pop", "dark-wave", "synth-pop", "chillwave", "coldwave", "retrowave"),
        tags=("nocturnal", "late night", "driving", "atmospheric", "dreamy", "dark"),
        anchors=(("Kavinsky", "Nightcall"), ("College", "A Real Hero"), ("Chromatics", "Tick of the Clock"), ("M83", "Midnight City"), ("HOME", "Resonance")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-deep-focus", "Deep Focus",
        "Wordless piano, warm electronics, and steady textures for getting lost in work.",
        "moment", 1, ("ambient", "classical", "electronic"), ("focus", "calm"), ("focus",),
        genres=("modern-classical", "ambient", "minimalism", "contemporary-classical", "post-rock", "ambient-techno", "downtempo"),
        tags=("focus", "study", "instrumental", "calm", "peaceful", "ambient", "minimal"),
        anchors=(("Nils Frahm", "Says"), ("Aphex Twin", "Avril 14th"), ("Max Richter", "On the Nature of Daylight"), ("Ólafur Arnalds", "20:17"), ("Brian Eno", "An Ending (Ascent)")),
        size=75, cover_style="mood",
    ),
    MoodRecipe(
        "mood-sleep-sequence", "Sleep Sequence",
        "Drift off with weightless ambient, soft tape loops, and quiet drones.",
        "moment", 1, ("ambient", "classical"), ("sleep", "calm"), ("sleep", "late-night"),
        genres=("ambient", "drone", "space-ambient", "new-age", "modern-classical", "ambient-pop"),
        tags=("sleep", "peaceful", "soothing", "calm", "relaxing", "meditation", "ambient"),
        exclude_genres=("metal", "punk", "hardcore-punk", "hip-hop", "thrash-metal", "techno"),
        anchors=(("Brian Eno", "Music for Airports 1/1"), ("Stars of the Lid", "Requiem for Dying Mothers, Part 2"), ("Grouper", "Poison Tree"), ("Aphex Twin", "#3"), ("William Basinski", "dlp 1.1")),
        size=75, cover_style="mood",
    ),
    MoodRecipe(
        "mood-chill-lofi", "chill lofi",
        "Dusty drums, warm Rhodes loops, and zero stress for studying or zoning out.",
        "mood", 1, ("hip-hop", "electronic", "ambient"), ("chill", "focus"), ("focus", "chill", "late-night"),
        genres=("lo-fi-hip-hop", "chillhop", "instrumental-hip-hop", "downtempo", "trip-hop", "boom-bap", "chillwave"),
        tags=("lo-fi", "lofi", "chill", "study", "focus", "relaxing", "instrumental"),
        anchors=(("Nujabes", "Feather"), ("J Dilla", "Don't Cry"), ("MF DOOM", "Coffin Nails"), ("Bonobo", "Cirrus"), ("Boards of Canada", "Roygbiv")),
        size=75, cover_style="mood",
    ),
    MoodRecipe(
        "mood-good-vibes", "Good Vibes Only",
        "Instant mood boosters and sunshine grooves from every corner of music.",
        "mood", 1, ("pop", "soul-funk", "indie-alternative"), ("feel-good", "upbeat"), ("morning", "road-trip", "party"),
        genres=("disco", "funk", "pop-soul", "indie-pop", "dance-pop", "nu-disco", "motown", "pop"),
        tags=("feel good", "happy", "upbeat", "uplifting", "summer", "danceable"),
        anchors=(("Earth, Wind & Fire", "September"), ("Electric Light Orchestra", "Mr. Blue Sky"), ("Daft Punk", "Get Lucky"), ("Stevie Wonder", "Signed, Sealed, Delivered I’m Yours"), ("OutKast", "Hey Ya!")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-crying-dancefloor", "Crying on the Dancefloor",
        "Heartbreak set to a four-on-the-floor beat and shimmering synths.",
        "mood", 1, ("pop", "dance-club", "electronic"), ("sad", "euphoric"), ("party", "late-night"),
        genres=("synth-pop", "dance-pop", "electropop", "nu-disco", "new-wave", "indietronica", "french-house"),
        tags=("melancholic", "bittersweet", "danceable", "heartbreak", "emotional"),
        anchors=(("Robyn", "Dancing on My Own"), ("New Order", "Blue Monday"), ("Pet Shop Boys", "West End Girls"), ("Lorde", "Green Light"), ("Carly Rae Jepsen", "Run Away With Me")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-dark-academia", "Dark Academia",
        "Rainy libraries, brooding strings, and candlelit chamber drama.",
        "mood", 1, ("classical", "indie-alternative"), ("dark", "focus"), ("focus", "late-night"),
        genres=("modern-classical", "classical", "baroque", "chamber-music", "chamber-pop", "neoclassical", "dark-cabaret", "romantic"),
        tags=("dark", "melancholic", "somber", "brooding", "atmospheric", "classical"),
        anchors=(("Max Richter", "On the Nature of Daylight"), ("Ludovico Einaudi", "Nuvole Bianche"), ("Yann Tiersen", "Comptine d'un autre été"), ("Andrew Bird", "Pulaski at Night"), ("Sufjan Stevens", "Mystery of Love")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-dinner-friends", "Dinner with Friends",
        "Warm grooves, tasteful jazz, and conversation-friendly classics.",
        "moment", 1, ("soul-funk", "jazz", "indie-alternative"), ("warm", "chill"), ("dinner", "chill"),
        genres=("neo-soul", "bossa-nova", "nu-jazz", "soul", "downtempo", "jazz-funk", "indie-pop", "smooth-jazz"),
        tags=("warm", "chill", "mellow", "relaxing", "romantic", "groovy"),
        anchors=(("Khruangbin", "Time (You and I)"), ("Tom Misch", "It Runs Through Me"), ("Stan Getz", "The Girl From Ipanema"), ("Sade", "Smooth Operator"), ("Air", "La Femme d'argent")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-main-character", "Main Character",
        "Big cinematic hooks for staring dramatically out a train window.",
        "mood", 1, ("indie-alternative", "pop"), ("euphoric", "nostalgic"), ("road-trip", "feel-good"),
        genres=("indie-pop", "art-pop", "dream-pop", "alternative-pop", "synth-pop", "shoegaze", "indie-rock"),
        tags=("nostalgic", "dreamy", "uplifting", "cinematic", "atmospheric"),
        anchors=(("M83", "Midnight City"), ("Lorde", "Ribs"), ("Lana Del Rey", "Young and Beautiful"), ("The 1975", "About You"), ("David Bowie", "Heroes")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-road-trip", "Windows Down",
        "Sing-along anthems and highway cruisers built for long miles.",
        "moment", 1, ("rock", "pop", "indie-alternative"), ("feel-good", "upbeat"), ("road-trip",),
        genres=("classic-rock", "heartland-rock", "pop-rock", "alternative-rock", "indie-rock", "folk-rock", "country-rock"),
        tags=("driving", "upbeat", "feel good", "nostalgic", "anthem"),
        anchors=(("Tom Petty", "Free Fallin'"), ("Fleetwood Mac", "Go Your Own Way"), ("The Killers", "Mr. Brightside"), ("Bruce Springsteen", "Born to Run"), ("Toto", "Africa")),
        size=75, cover_style="mood",
    ),
    MoodRecipe(
        "mood-gym-adrenaline", "Full Throttle",
        "Relentless riffs, pounding drums, and zero slowdowns.",
        "moment", 1, ("rock", "metal", "hip-hop"), ("aggressive", "energetic"), ("workout", "rage"),
        genres=("alternative-metal", "nu-metal", "hard-rock", "rap-rock", "industrial-metal", "hardcore-hip-hop", "big-beat"),
        tags=("workout", "energetic", "aggressive", "intense", "angry", "raw"),
        anchors=(("Rage Against the Machine", "Bulls on Parade"), ("The Prodigy", "Breathe"), ("Run the Jewels", "Legend Has It"), ("System of a Down", "Chop Suey!"), ("Beastie Boys", "Sabotage")),
        size=75, cover_style="mood",
    ),
    MoodRecipe(
        "mood-bedroom-haze", "Bedroom Haze",
        "Hazy guitars, tape hiss, and late-night daydreaming.",
        "mood", 1, ("indie-alternative",), ("dreamy", "chill"), ("late-night", "chill"),
        genres=("bedroom-pop", "dream-pop", "lo-fi-indie", "shoegaze", "slacker-rock", "indie-pop", "chillwave"),
        tags=("dreamy", "lo-fi", "chill", "nostalgic", "mellow", "hazy"),
        anchors=(("Mac DeMarco", "Chamber of Reflection"), ("Men I Trust", "Show Me How"), ("Clairo", "Bags"), ("TV Girl", "Lovers Rock"), ("Yot Club", "YKWIM?")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-after-dark", "After Dark",
        "Velvet shadows, brooding basslines, and smoky 2 AM atmospheres.",
        "mood", 1, ("indie-alternative", "electronic"), ("dark", "nocturnal"), ("late-night",),
        genres=("post-punk", "dark-wave", "trip-hop", "gothic-rock", "coldwave", "shoegaze", "industrial"),
        tags=("dark", "nocturnal", "late night", "brooding", "moody", "atmospheric"),
        anchors=(("Massive Attack", "Teardrop"), ("Portishead", "Glory Box"), ("Joy Division", "Disorder"), ("The Cure", "A Forest"), ("Depeche Mode", "Enjoy the Silence")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-love-slow-burn", "Midnight Love",
        "Warm slow jams, silky falsettos, and low-light romance.",
        "mood", 1, ("r-b", "soul-funk"), ("romantic", "sensual"), ("romance", "late-night"),
        genres=("neo-soul", "quiet-storm", "contemporary-r-b", "r-b", "soul", "alternative-r-b", "slow-jam"),
        tags=("romantic", "sensual", "love", "warm", "chill", "late night"),
        anchors=(("D'Angelo", "Untitled (How Does It Feel)"), ("Frank Ocean", "Pink + White"), ("Sade", "By Your Side"), ("Daniel Caesar", "Get You"), ("Erykah Badu", "Didn't Cha Know")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-female-rage", "Female Rage",
        "Cathartic screams, razor guitars, and zero apologies.",
        "mood", 1, ("rock", "indie-alternative", "punk-hardcore"), ("aggressive", "cathartic"), ("rage", "workout"),
        genres=("riot-grrrl", "grunge", "punk-rock", "alternative-rock", "indie-rock", "noise-rock", "art-punk", "pop-punk"),
        tags=("angry", "rage", "aggressive", "raw", "intense", "angst"),
        exclude_genres=("dream-pop", "bedroom-pop", "chamber-pop", "ambient-pop", "folk-pop", "electropop"),
        anchors=(("Hole", "Violet"), ("Bikini Kill", "Rebel Girl"), ("Alanis Morissette", "You Oughta Know"), ("Fiona Apple", "Criminal"), ("Paramore", "Misery Business")),
        size=50, female_only=True, cover_style="mood",
    ),
    MoodRecipe(
        "mood-rainy-day", "Rainy Sunday",
        "Soft gray skies, warm tea, and gently melancholic songs.",
        "moment", 1, ("indie-alternative", "folk-acoustic", "jazz"), ("melancholic", "chill"), ("chill", "morning"),
        genres=("indie-folk", "slowcore", "chamber-pop", "cool-jazz", "ambient-pop", "singer-songwriter", "dream-pop"),
        tags=("rainy", "melancholic", "calm", "mellow", "cozy", "chill"),
        anchors=(("Elliott Smith", "Between the Bars"), ("Nick Drake", "Pink Moon"), ("Norah Jones", "Come Away With Me"), ("Mazzy Star", "Fade Into You"), ("Chet Baker", "Almost Blue")),
        size=60, cover_style="mood",
    ),

    MoodRecipe(
        "mood-rock-chill", "Rock & Chill",
        "Take a breather with laid-back guitars and slow-burning rock.",
        "mood", 1, ("rock", "indie-alternative"), ("chill",), ("chill", "late-night"),
        genres=("soft-rock", "folk-rock", "classic-rock", "psychedelic-rock", "alternative-rock", "acoustic-rock", "heartland-rock"),
        tags=("chill", "mellow", "relaxing", "acoustic", "warm"),
        exclude_genres=("thrash-metal", "death-metal", "hardcore-punk", "black-metal"),
        anchors=(("Pink Floyd", "Wish You Were Here"), ("Tom Petty", "Wildflowers"), ("The Shins", "New Slang"), ("Dire Straits", "Brothers in Arms"), ("Crosby, Stills, Nash & Young", "Helplessly Hoping")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-rock-workout", "Rock Workout",
        "Big riffs and driving rhythms to push past the last rep.",
        "moment", 1, ("rock", "punk-hardcore"), ("energetic", "aggressive"), ("workout",),
        genres=("hard-rock", "alternative-rock", "garage-rock", "punk-rock", "stoner-rock", "arena-rock", "grunge"),
        tags=("workout", "energetic", "driving", "aggressive", "upbeat"),
        anchors=(("Queens of the Stone Age", "No One Knows"), ("Foo Fighters", "Everlong"), ("AC/DC", "Back in Black"), ("Royal Blood", "Figure It Out"), ("Muse", "Knights of Cydonia")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-feel-good-rock", "Feel Good Rock",
        "Windows-down guitar hooks and pure upbeat energy.",
        "mood", 1, ("rock",), ("feel-good", "upbeat"), ("road-trip", "feel-good"),
        genres=("classic-rock", "pop-rock", "power-pop", "garage-rock", "glam-rock", "britpop", "heartland-rock"),
        tags=("feel good", "happy", "upbeat", "uplifting", "party"),
        anchors=(("Queen", "Don't Stop Me Now"), ("Boston", "More Than a Feeling"), ("Electric Light Orchestra", "Mr. Blue Sky"), ("Thin Lizzy", "The Boys Are Back in Town"), ("Weezer", "Buddy Holly")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-divorced-dad-rock", "(Divorced) Dad Rock",
        "Zero irony, maximum volume, and every 90s/00s radio chorus you still know by heart.",
        "mood", 1, ("rock",), ("nostalgic", "energetic"), ("road-trip", "party"),
        genres=("post-grunge", "hard-rock", "alternative-rock", "grunge", "classic-rock", "arena-rock", "alternative-metal"),
        tags=("nostalgic", "anthem", "driving"),
        anchors=(("Creed", "Higher"), ("Pearl Jam", "Even Flow"), ("Nickelback", "How You Remind Me"), ("Alice in Chains", "Man in the Box"), ("Stone Temple Pilots", "Interstate Love Song")),
        size=50, min_year=1985, max_year=2012, cover_style="scene",
    ),
    MoodRecipe(
        "mood-acoustic-rock", "Acoustic Rock",
        "Unplugged guitars, raw vocals, and stripped-back rock favorites.",
        "mood", 1, ("rock", "folk-acoustic"), ("acoustic", "chill"), ("chill", "coffeehouse"),
        genres=("acoustic-rock", "folk-rock", "alternative-rock", "classic-rock", "singer-songwriter"),
        tags=("acoustic", "unplugged", "mellow", "warm"),
        anchors=(("Nirvana", "About a Girl"), ("Led Zeppelin", "Going to California"), ("Oasis", "Wonderwall"), ("R.E.M.", "Nightswimming"), ("Incubus", "Drive")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-planet-stoner", "Planet Stoner",
        "Fuzzed-out riffs, desert grooves, and heavy hypnotic jams.",
        "mood", 2, ("rock", "metal"), ("hypnotic", "dark"), ("late-night",),
        genres=("stoner-rock", "desert-rock", "stoner-metal", "psychedelic-rock", "doom-metal", "sludge-metal", "space-rock"),
        tags=("hypnotic", "heavy", "psychedelic", "fuzzy", "dark"),
        anchors=(("Kyuss", "Demon Cleaner"), ("Sleep", "Dragonaut"), ("Queens of the Stone Age", "Regular John"), ("Uncle Acid & the Deadbeats", "I'll Cut You Down"), ("Electric Wizard", "Funeralopolis")),
        size=50, cover_style="scene",
    ),

    MoodRecipe(
        "mood-lazy-indie", "Lazy Indie",
        "Unbothered guitars and warm grooves for doing absolutely nothing.",
        "mood", 1, ("indie-alternative",), ("chill", "warm"), ("chill", "morning"),
        genres=("indie-pop", "bedroom-pop", "dream-pop", "indie-rock", "slacker-rock", "jangle-pop", "indie-folk"),
        tags=("chill", "mellow", "relaxed", "warm", "lo-fi"),
        anchors=(("Mac DeMarco", "Salad Days"), ("Real Estate", "It's Real"), ("Men I Trust", "Lauren"), ("Kurt Vile", "Pretty Pimpin"), ("Alvvays", "Archie, Marry Me")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-indie-party", "Indie Party",
        "Sweaty dancefloors, disco basslines, and loud indie anthems.",
        "moment", 1, ("indie-alternative", "dance-club"), ("party", "upbeat"), ("party",),
        genres=("indie-dance", "indietronica", "dance-punk", "indie-pop", "new-rave", "post-punk-revival", "synth-pop"),
        tags=("party", "danceable", "upbeat", "energetic"),
        anchors=(("LCD Soundsystem", "Dance Yrself Clean"), ("MGMT", "Kids"), ("Two Door Cinema Club", "What You Know"), ("Phoenix", "1901"), ("Bloc Party", "Banquet")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-sunshine-indie", "Sunshine Indie",
        "Bright jangly pop and golden afternoon indie hooks.",
        "mood", 1, ("indie-alternative", "pop"), ("feel-good", "upbeat"), ("morning", "road-trip"),
        genres=("indie-pop", "twee-pop", "jangle-pop", "chamber-pop", "folk-pop", "indie-rock", "surf-pop"),
        tags=("happy", "feel good", "summer", "upbeat", "bright"),
        anchors=(("Vampire Weekend", "A-Punk"), ("Belle and Sebastian", "Another Sunny Day"), ("Alvvays", "Dreams Tonite"), ("Phoenix", "Lisztomania"), ("The Shins", "Australia")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-indie-running", "Alt Running",
        "Fast-tempo indie, punk energy, and crisp beats to lock your stride.",
        "moment", 2, ("indie-alternative", "punk-hardcore"), ("energetic",), ("workout",),
        genres=("post-punk-revival", "indie-rock", "dance-punk", "garage-rock-revival", "pop-punk", "britpop"),
        tags=("energetic", "upbeat", "driving", "workout"),
        anchors=(("The Strokes", "Reptilia"), ("Arctic Monkeys", "Brianstorm"), ("IDLES", "Danny Nedelko"), ("Fontaines D.C.", "Boys in the Better Land"), ("Franz Ferdinand", "Take Me Out")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-in-a-haze", "In a Haze",
        "Walls of reverb, shimmering guitars, and floating dream-pop melodies.",
        "mood", 1, ("indie-alternative",), ("dreamy", "atmospheric"), ("late-night", "chill"),
        genres=("shoegaze", "dream-pop", "noise-pop", "ethereal-wave", "ambient-pop", "nu-gaze"),
        tags=("dreamy", "ethereal", "atmospheric", "hazy"),
        anchors=(("My Bloody Valentine", "When You Sleep"), ("Slowdive", "Alison"), ("Cocteau Twins", "Heaven or Las Vegas"), ("Beach House", "Myth"), ("Alvvays", "Belinda Says")),
        size=50, cover_style="scene",
    ),
    MoodRecipe(
        "mood-gloom", "gloom",
        "Overcast post-punk, wintry folk, and beautifully bleak soundscapes.",
        "mood", 2, ("indie-alternative",), ("dark", "sad"), ("late-night",),
        genres=("slowcore", "post-punk", "dark-wave", "gothic-rock", "sadcore", "dark-folk", "ethereal-wave"),
        tags=("dark", "gloom", "somber", "melancholic", "brooding", "sad"),
        anchors=(("The Cure", "Plainsong"), ("Interpol", "PDA"), ("Low", "Lullaby"), ("Have a Nice Life", "Earthmover"), ("Mazzy Star", "Into Dust")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-cottagecore", "Cottagecore",
        "Soft acoustic storytelling, warm woodwinds, and quiet forest afternoons.",
        "mood", 2, ("folk-acoustic", "indie-alternative"), ("warm", "peaceful"), ("morning", "chill"),
        genres=("indie-folk", "chamber-folk", "contemporary-folk", "freak-folk", "folk-pop", "baroque-pop"),
        tags=("cozy", "peaceful", "acoustic", "warm", "whimsical", "pastoral"),
        anchors=(("Fleet Foxes", "Helplessness Blues"), ("Joanna Newsom", "Sprout and the Bean"), ("Vashti Bunyan", "Diamond Day"), ("Adrianne Lenker", "anything"), ("Sufjan Stevens", "Chicago")),
        size=50, cover_style="mood",
    ),

    MoodRecipe(
        "mood-chill-bars", "Chill Bars",
        "Laid-back flows, jazzy samples, and smooth beats for late nights.",
        "mood", 1, ("hip-hop",), ("chill", "warm"), ("chill", "late-night"),
        genres=("jazz-rap", "abstract-hip-hop", "boom-bap", "alternative-hip-hop", "conscious-hip-hop", "lo-fi-hip-hop"),
        tags=("chill", "mellow", "jazzy", "smooth", "relaxing"),
        anchors=(("A Tribe Called Quest", "Electric Relaxation"), ("MF DOOM", "Rapp Snitch Knishes"), ("Isaiah Rashad", "Heavenly Father"), ("Mac Miller", "Ladders"), ("Joey Bada$$", "Waves")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-rap-workout", "Grind Mode",
        "Heavy bass, hard bars, and relentless hip-hop energy.",
        "moment", 1, ("hip-hop",), ("aggressive", "energetic"), ("workout",),
        genres=("trap", "hardcore-hip-hop", "southern-hip-hop", "gangsta-rap", "drill", "grime", "east-coast-hip-hop"),
        tags=("workout", "energetic", "aggressive", "hype", "intense"),
        anchors=(("Kendrick Lamar", "HUMBLE."), ("Kanye West", "POWER"), ("Travis Scott", "SICKO MODE"), ("DMX", "X Gon' Give It to Ya"), ("Pusha T", "Numbers on the Boards")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-jazzy-hip-hop", "Jazzy Hip-Hop",
        "Warm horns, upright bass, and dusty jazz-soaked boom bap.",
        "mood", 1, ("hip-hop", "jazz"), ("chill", "warm"), ("focus", "chill", "dinner"),
        genres=("jazz-rap", "abstract-hip-hop", "instrumental-hip-hop", "boom-bap", "lo-fi-hip-hop"),
        tags=("jazzy", "chill", "warm", "smooth"),
        anchors=(("A Tribe Called Quest", "Award Tour"), ("Digable Planets", "Rebirth of Slick (Cool Like Dat)"), ("Nujabes", "Luv(sic.) pt3"), ("Madvillain", "Accordion"), ("De La Soul", "Stakes Is High")),
        size=60, cover_style="scene",
    ),
    MoodRecipe(
        "mood-sad-tape", "Sad Tape",
        "Late-night confessions, moody 808s, and introspective hip-hop.",
        "mood", 2, ("hip-hop", "r-b"), ("sad", "nocturnal"), ("late-night",),
        genres=("emo-rap", "cloud-rap", "alternative-hip-hop", "abstract-hip-hop", "conscious-hip-hop", "alternative-r-b"),
        tags=("sad", "melancholic", "introspective", "dark", "late night"),
        anchors=(("Kid Cudi", "Pursuit of Happiness"), ("Earl Sweatshirt", "Chum"), ("Mac Miller", "2009"), ("Frank Ocean", "Nights"), ("Kendrick Lamar", "PRIDE.")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-hip-hop-party", "Turn Up",
        "Club bangers, huge hooks, and instant house-party rap anthems.",
        "moment", 1, ("hip-hop",), ("party", "upbeat"), ("party",),
        genres=("pop-rap", "trap", "southern-hip-hop", "west-coast-hip-hop", "hip-hop", "hyphy", "crunk"),
        tags=("party", "danceable", "upbeat", "club", "energetic"),
        anchors=(("OutKast", "Ms. Jackson"), ("Missy Elliott", "Get Ur Freak On"), ("Dr. Dre", "The Next Episode"), ("50 Cent", "In da Club"), ("Playboi Carti", "Magnolia")),
        size=60, cover_style="mood",
    ),

    MoodRecipe(
        "mood-late-night-soul", "Late Night Soul",
        "Velvet neo-soul, warm keys, and unhurried after-hours grooves.",
        "mood", 1, ("soul-funk", "r-b"), ("chill", "nocturnal"), ("late-night", "dinner"),
        genres=("neo-soul", "alternative-r-b", "psychedelic-soul", "soul", "quiet-storm", "nu-jazz", "jazz-funk"),
        tags=("late night", "chill", "warm", "sensual", "smooth"),
        anchors=(("Tom Misch", "Nightrider"), ("Thundercat", "Them Changes"), ("Hiatus Kaiyote", "Red Room"), ("The Internet", "Hold On"), ("NxWorries", "Suede")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-chill-rnb", "Chill R&B",
        "Silky vocals and soft modern R&B for winding down.",
        "mood", 1, ("r-b",), ("chill", "romantic"), ("chill", "late-night"),
        genres=("alternative-r-b", "contemporary-r-b", "neo-soul", "r-b", "quiet-storm"),
        tags=("chill", "mellow", "smooth", "romantic", "relaxing"),
        anchors=(("SZA", "Snooze"), ("Frank Ocean", "Ivy"), ("Summer Walker", "Girls Need Love"), ("Steve Lacy", "Dark Red"), ("Kali Uchis", "After the Storm")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-funk-party", "What the Funk!",
        "Slap bass, tight brass, and pure dancefloor joy.",
        "mood", 1, ("soul-funk",), ("party", "feel-good"), ("party", "feel-good"),
        genres=("funk", "p-funk", "disco", "boogie", "jazz-funk", "electro-funk", "soul"),
        tags=("party", "groovy", "danceable", "upbeat", "feel good"),
        anchors=(("Parliament", "Flash Light"), ("Rick James", "Super Freak"), ("Chic", "Le Freak"), ("Stevie Wonder", "Superstition"), ("Vulfpeck", "Dean Town")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-soul-coffee", "Soul Coffee",
        "Warm vintage soul and easy-going grooves for your first cup.",
        "moment", 2, ("soul-funk",), ("warm", "chill"), ("morning", "coffeehouse"),
        genres=("soul", "neo-soul", "deep-soul", "pop-soul", "motown", "retro-soul", "blue-eyed-soul"),
        tags=("warm", "mellow", "morning", "chill", "feel good"),
        anchors=(("Otis Redding", "(Sittin' on) The Dock of the Bay"), ("Leon Bridges", "Coming Home"), ("Khruangbin", "White Gloves"), ("Bill Withers", "Ain't No Sunshine"), ("Curtis Mayfield", "Move On Up")),
        size=50, cover_style="mood",
    ),

    MoodRecipe(
        "mood-techno-tunnel", "Techno Tunnel",
        "Deep, dark warehouse techno built for strobe lights and 4 AM.",
        "mood", 1, ("dance-club", "electronic"), ("dark", "hypnotic"), ("party", "late-night"),
        genres=("techno", "melodic-techno", "hard-techno", "industrial-techno", "minimal-techno", "acid-techno", "detroit-techno", "dub-techno"),
        tags=("dark", "hypnotic", "club", "energetic", "intense"),
        anchors=(("Charlotte de Witte", "Selected"), ("Ben Klock", "Subzero"), ("Jeff Mills", "The Bells"), ("Bicep", "Glue"), ("Moderat", "Bad Kingdom")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-chill-house", "Chill House",
        "Sun-warmed deep house and floating poolside grooves.",
        "mood", 1, ("dance-club", "electronic"), ("chill", "warm"), ("chill", "dinner", "party"),
        genres=("deep-house", "lo-fi-house", "melodic-house", "organic-house", "balearic-beat", "tropical-house", "downtempo"),
        tags=("chill", "warm", "summer", "relaxing", "danceable"),
        anchors=(("Kaytranada", "10%"), ("Disclosure", "Latch"), ("Four Tet", "Baby"), ("Fred again..", "Delilah (pull me out of this)"), ("RÜFÜS DU SOL", "Innerbloom")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-selected-ambient", "Selected Ambient",
        "Spacious synth worlds and headphone electronics for drifting away.",
        "mood", 1, ("ambient", "electronic"), ("calm", "focus"), ("focus", "sleep", "late-night"),
        genres=("ambient", "ambient-techno", "idm", "dub-techno", "space-ambient", "electronica", "downtempo"),
        tags=("ambient", "atmospheric", "hypnotic", "calm", "focus"),
        anchors=(("Aphex Twin", "Xtal"), ("Boards of Canada", "Dayvan Cowboy"), ("Jon Hopkins", "Immunity"), ("Floating Points", "Silhouettes"), ("Four Tet", "Two Thousand and Seventeen")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-edm-workout", "Cardio Rush",
        "High-BPM club drops, drum & bass sprints, and unstoppable electronic momentum.",
        "moment", 1, ("dance-club", "electronic"), ("energetic", "party"), ("workout", "party"),
        genres=("drum-and-bass", "electro-house", "big-beat", "edm", "tech-house", "hardstyle", "uk-garage", "french-house"),
        tags=("workout", "energetic", "danceable", "party", "upbeat"),
        anchors=(("Daft Punk", "Around the World"), ("The Chemical Brothers", "Block Rockin' Beats"), ("Pendulum", "Propane Nightmares"), ("Justice", "Genesis"), ("Chase & Status", "Baddadan")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-afterhours", "Afterhours",
        "Subtle sub-bass, dub chords, and soft-glow sunrise electronics.",
        "moment", 1, ("electronic", "dance-club"), ("nocturnal", "chill"), ("late-night",),
        genres=("dub-techno", "microhouse", "minimal-techno", "future-garage", "deep-house", "uk-garage", "downtempo"),
        tags=("late night", "nocturnal", "hypnotic", "chill", "atmospheric"),
        anchors=(("Burial", "Archangel"), ("Nicolas Jaar", "Mi Mujer"), ("Overmono", "So U Kno"), ("Caribou", "Odessa"), ("Jamie xx", "Gosh")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-nu-disco-glitter", "Mirrorball",
        "Funky French touch, disco edits, and sleek synth dancefloors.",
        "mood", 1, ("dance-club", "soul-funk"), ("party", "feel-good"), ("party",),
        genres=("nu-disco", "french-house", "disco-house", "italo-disco", "disco", "synth-funk", "boogie"),
        tags=("party", "danceable", "groovy", "feel good", "upbeat"),
        anchors=(("Daft Punk", "One More Time"), ("Parcels", "Tieduprightnow"), ("Stardust", "Music Sounds Better With You"), ("Todd Terje", "Inspector Norse"), ("L'Impératrice", "Agitations tropicales")),
        size=50, cover_style="mood",
    ),

    MoodRecipe(
        "mood-jazz-coffee", "Jazz Coffee",
        "Warm horns, brushed drums, and cozy café jazz all morning long.",
        "moment", 1, ("jazz",), ("chill", "warm"), ("morning", "coffeehouse", "focus"),
        genres=("cool-jazz", "bossa-nova", "vocal-jazz", "modal-jazz", "hard-bop", "contemporary-jazz", "smooth-jazz"),
        tags=("chill", "warm", "relaxing", "coffeehouse", "mellow"),
        anchors=(("Bill Evans", "Peace Piece"), ("Miles Davis", "Blue in Green"), ("Chet Baker", "My Funny Valentine"), ("Stan Getz", "Desafinado"), ("Ahmad Jamal", "Poinciana")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-jazz-working", "Jazz for Working",
        "Steady instrumental grooves that keep your head clear and moving.",
        "moment", 1, ("jazz",), ("focus", "chill"), ("focus",),
        genres=("cool-jazz", "modal-jazz", "hard-bop", "nu-jazz", "contemporary-jazz", "jazz-fusion", "spiritual-jazz"),
        tags=("focus", "instrumental", "study", "calm", "groovy"),
        anchors=(("Miles Davis", "So What"), ("Herbie Hancock", "Maiden Voyage"), ("Grant Green", "Idle Moments"), ("Alfa Mist", "Keep On"), ("Yussef Dayes", "Black Classical Music")),
        size=75, cover_style="mood",
    ),
    MoodRecipe(
        "mood-piano-bar", "Piano Bar",
        "Dim lights, slow ballads, and midnight jazz standards.",
        "mood", 1, ("jazz",), ("nocturnal", "romantic"), ("late-night", "dinner", "romance"),
        genres=("vocal-jazz", "cool-jazz", "jazz-ballad", "swing", "traditional-pop", "jazz"),
        tags=("romantic", "late night", "piano", "mellow", "warm"),
        anchors=(("Bill Evans", "Waltz for Debby"), ("Nina Simone", "I Put a Spell on You"), ("Nat King Cole", "Unforgettable"), ("Chet Baker", "I Fall in Love Too Easily"), ("Thelonious Monk", "'Round Midnight")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-blues-roadtrip", "Blues Highway",
        "Gritty slide guitars and open-road blues classics.",
        "moment", 2, ("blues", "rock"), ("energetic", "raw"), ("road-trip",),
        genres=("blues-rock", "chicago-blues", "electric-blues", "blues", "delta-blues", "southern-rock"),
        tags=("driving", "raw", "guitar", "groovy"),
        anchors=(("B.B. King", "The Thrill Is Gone"), ("Stevie Ray Vaughan", "Pride and Joy"), ("Muddy Waters", "Mannish Boy"), ("Howlin' Wolf", "Smokestack Lightnin'"), ("Gary Clark Jr.", "Bright Lights")),
        size=50, cover_style="mood",
    ),

    MoodRecipe(
        "mood-metal-workout", "Moshpit Training",
        "Crushing breakdowns, twin-guitar shred, and pure PR fuel.",
        "moment", 1, ("metal",), ("aggressive", "energetic"), ("workout", "rage"),
        genres=("thrash-metal", "metalcore", "groove-metal", "heavy-metal", "death-metal", "nu-metal", "industrial-metal"),
        tags=("workout", "aggressive", "intense", "heavy", "energetic"),
        anchors=(("Metallica", "Master of Puppets"), ("Gojira", "Stranded"), ("Pantera", "Walk"), ("Slipknot", "Duality"), ("Slayer", "Raining Blood")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-sad-metal", "Sad Metal",
        "Crushing doom, atmospheric melancholy, and cathartic heaviness.",
        "mood", 2, ("metal",), ("sad", "dark"), ("late-night",),
        genres=("doom-metal", "post-metal", "atmospheric-black-metal", "gothic-metal", "blackgaze", "melodic-doom-metal", "progressive-metal"),
        tags=("melancholic", "dark", "sad", "atmospheric", "somber"),
        anchors=(("Deftones", "Sextape"), ("Katatonia", "My Twin"), ("Alcest", "Écailles de lune"), ("Opeth", "Windowpane"), ("Type O Negative", "Love You to Death")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-skatepark", "90s Skatepark",
        "Fast chords, snotty hooks, and concrete-scraped punk energy.",
        "mood", 1, ("punk-hardcore",), ("energetic", "upbeat"), ("workout", "road-trip"),
        genres=("skate-punk", "pop-punk", "ska-punk", "punk-rock", "melodic-hardcore", "hardcore-punk"),
        tags=("energetic", "fast", "upbeat", "raw"),
        anchors=(("Bad Religion", "American Jesus"), ("NOFX", "Linoleum"), ("Goldfinger", "Superman"), ("The Offspring", "The Kids Aren't Alright"), ("Millencolin", "No Cigar")),
        size=50, cover_style="scene",
    ),

    MoodRecipe(
        "mood-pop-party", "Pop Party",
        "Instant chorus bangers and dancefloor staples everyone sings along to.",
        "moment", 1, ("pop", "dance-club"), ("party", "feel-good"), ("party",),
        genres=("dance-pop", "pop", "electropop", "disco-pop", "synth-pop", "teen-pop"),
        tags=("party", "danceable", "happy", "upbeat", "feel good"),
        anchors=(("Dua Lipa", "Levitating"), ("Lady Gaga", "Bad Romance"), ("The Weeknd", "Blinding Lights"), ("Charli XCX", "360"), ("Kylie Minogue", "Can't Get You Out of My Head")),
        size=60, cover_style="mood",
    ),
    MoodRecipe(
        "mood-pop-chill", "Chill Hits",
        "Soft-focus pop and breezy melodies for cruising without rushing.",
        "mood", 1, ("pop",), ("chill", "warm"), ("chill", "morning"),
        genres=("alternative-pop", "indie-pop", "pop", "bedroom-pop", "dream-pop", "soft-pop", "sophisti-pop"),
        tags=("chill", "mellow", "relaxing", "warm", "dreamy"),
        anchors=(("Billie Eilish", "Birds of a Feather"), ("Lana Del Rey", "Video Games"), ("Harry Styles", "As It Was"), ("Sade", "No Ordinary Love"), ("The xx", "Intro")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-happy-folk", "Happy Folk",
        "Clapping rhythms, acoustic strum, and wide-open sunshine folk.",
        "mood", 2, ("folk-acoustic",), ("feel-good", "upbeat"), ("morning", "road-trip"),
        genres=("folk-pop", "indie-folk", "folk-rock", "bluegrass", "americana", "contemporary-folk"),
        tags=("happy", "feel good", "upbeat", "acoustic", "warm"),
        anchors=(("Edward Sharpe and the Magnetic Zeros", "Home"), ("Mumford & Sons", "Little Lion Man"), ("The Lumineers", "Ho Hey"), ("Paul Simon", "Me and Julio Down by the Schoolyard"), ("Vance Joy", "Riptide")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-americana-dreams", "Americana Dreams",
        "Dusty highways, pedal steel, and timeless roots storytelling.",
        "mood", 1, ("country-americana", "folk-acoustic"), ("warm", "nostalgic"), ("road-trip", "chill"),
        genres=("americana", "alternative-country", "country-rock", "outlaw-country", "folk-rock", "roots-rock"),
        tags=("warm", "nostalgic", "acoustic", "driving"),
        anchors=(("Jason Isbell", "Cover Me Up"), ("Sturgill Simpson", "Turtles All the Way Down"), ("Townes Van Zandt", "Pancho and Lefty"), ("Wilco", "Jesus, Etc."), ("Tyler Childers", "Feathered Indians")),
        size=50, cover_style="scene",
    ),
    MoodRecipe(
        "mood-classical-focus", "Calm Piano",
        "Gentle solo piano and minimalist pieces to clear your mind.",
        "mood", 1, ("classical", "ambient"), ("calm", "focus"), ("focus", "sleep", "morning"),
        genres=("modern-classical", "contemporary-classical", "classical", "minimalism", "neoclassical"),
        tags=("piano", "calm", "peaceful", "focus", "sleep", "relaxing", "instrumental"),
        anchors=(("Erik Satie", "Gymnopédie No. 1"), ("Claude Debussy", "Clair de lune"), ("Ludovico Einaudi", "Nuvole Bianche"), ("Yiruma", "River Flows in You"), ("Nils Frahm", "Ambre")),
        size=75, cover_style="mood",
    ),
    MoodRecipe(
        "mood-sunny-bossa", "Sunny Bossa Nova",
        "Breezy nylon guitars, soft percussion, and Rio afternoons.",
        "mood", 1, ("jazz", "latin"), ("chill", "warm"), ("morning", "dinner", "chill"),
        genres=("bossa-nova", "mpb", "samba-jazz", "latin-jazz", "samba"),
        tags=("warm", "chill", "summer", "relaxing", "acoustic"),
        anchors=(("Stan Getz", "The Girl From Ipanema"), ("Antônio Carlos Jobim", "Wave"), ("João Gilberto", "Chega de Saudade"), ("Elis Regina", "Águas de Março"), ("Astrud Gilberto", "Agua de Beber")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-chill-reggaeton", "Chill Reggaeton & Latin",
        "Smooth dembow, sultry Latin R&B, and warm coastal nights.",
        "mood", 2, ("latin",), ("chill", "romantic"), ("chill", "late-night"),
        genres=("reggaeton", "latin-pop", "latin-alternative", "bachata", "latin-r-b", "bolero"),
        tags=("chill", "romantic", "warm", "summer"),
        anchors=(("Bad Bunny", "Callaita"), ("Rosalía", "BESO"), ("Kali Uchis", "Telepatía"), ("C. Tangana", "Tú Me Dejaste de Querer"), ("Natalia Lafourcade", "Nunca es suficiente")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-afro-groove", "Afro Groove",
        "Hypnotic log drums, warm guitars, and feel-good Lagos-to-London rhythms.",
        "mood", 1, ("afro-global", "dance-club"), ("feel-good", "party"), ("party", "feel-good"),
        genres=("afrobeats", "amapiano", "afropop", "afrobeat", "highlife", "afro-house"),
        tags=("danceable", "upbeat", "feel good", "summer", "party"),
        anchors=(("Burna Boy", "Last Last"), ("Wizkid", "Essence"), ("Tems", "Free Mind"), ("Fela Kuti", "Zombie"), ("Rema", "Calm Down")),
        size=50, cover_style="mood",
    ),
    MoodRecipe(
        "mood-dub-chill", "Dub & Roots Haze",
        "Deep basslines, tape echo, and slow-motion Kingston sunshine.",
        "mood", 2, ("reggae-dub",), ("chill", "hypnotic"), ("chill", "late-night"),
        genres=("dub", "roots-reggae", "reggae", "lovers-rock", "rocksteady"),
        tags=("chill", "hypnotic", "relaxing", "warm", "summer"),
        anchors=(("Bob Marley & The Wailers", "Three Little Birds"), ("King Tubby", "King Tubby Meets Rockers Uptown"), ("Augustus Pablo", "Java"), ("Lee \"Scratch\" Perry", "Roast Fish & Cornbread"), ("Khruangbin", "August 10")),
        size=50, cover_style="mood",
    ),

    MoodRecipe(
        "season-summer-poolside", "Summer Poolside",
        "Breezy disco, sun-drenched indie, and warm grooves for hot afternoons.",
        "seasonal", 1, ("pop", "indie-alternative", "dance-club"), ("feel-good", "warm"), ("party", "chill"),
        genres=("nu-disco", "indie-pop", "chillwave", "bossa-nova", "french-house", "funk", "surf-pop", "tropical-house"),
        tags=("summer", "feel good", "warm", "upbeat", "chill"),
        anchors=(("Tame Impala", "Feels Like We Only Go Backwards"), ("Parcels", "Overnight"), ("Washed Out", "Feel It All Around"), ("Daft Punk", "Instant Crush"), ("Khruangbin", "Evan Finds the Third Room")),
        size=60, season="summer", cover_style="mood",
    ),
    MoodRecipe(
        "season-cozy-autumn", "Cozy Autumn",
        "Crisp air, acoustic guitars, and sweater-weather indie folk.",
        "seasonal", 1, ("folk-acoustic", "indie-alternative"), ("warm", "nostalgic"), ("morning", "chill"),
        genres=("indie-folk", "folk-rock", "chamber-folk", "singer-songwriter", "dream-pop", "soft-rock"),
        tags=("autumn", "cozy", "warm", "nostalgic", "acoustic", "melancholic"),
        anchors=(("Nick Drake", "Northern Sky"), ("Bon Iver", "Skinny Love"), ("Fleetwood Mac", "Landslide"), ("Elliott Smith", "Angeles"), ("Iron & Wine", "Flightless Bird, American Mouth")),
        size=60, season="autumn", cover_style="mood",
    ),
    MoodRecipe(
        "season-winter-fireplace", "Winter Fireplace",
        "Quiet piano, warm strings, and slow-burning snow-day songs.",
        "seasonal", 1, ("folk-acoustic", "classical", "ambient"), ("calm", "warm"), ("chill", "late-night"),
        genres=("modern-classical", "indie-folk", "ambient", "cool-jazz", "chamber-folk", "ambient-pop"),
        tags=("winter", "cozy", "calm", "peaceful", "warm", "piano"),
        anchors=(("Sigur Rós", "Svefn-g-englar"), ("Bon Iver", "re: Stacks"), ("Vince Guaraldi Trio", "Skating"), ("Nils Frahm", "Hammers"), ("Ólafur Arnalds", "Near Light")),
        size=50, season="winter", cover_style="mood",
    ),
    MoodRecipe(
        "season-spooky-night", "Everyday is Halloween",
        "Goth classics, spooky synths, and dark post-punk for October nights.",
        "seasonal", 1, ("indie-alternative", "rock", "electronic"), ("dark", "nocturnal"), ("party", "late-night"),
        genres=("gothic-rock", "dark-wave", "horror-punk", "post-punk", "deathrock", "synthwave", "industrial"),
        tags=("halloween", "dark", "spooky", "goth", "brooding"),
        anchors=(("Bauhaus", "Bela Lugosi's Dead"), ("Siouxsie and the Banshees", "Spellbound"), ("Misfits", "Hybrid Moments"), ("The Cramps", "Goo Goo Muck"), ("Type O Negative", "Black No. 1")),
        size=50, season="halloween", cover_style="mood",
    ),
    MoodRecipe(
        "season-christmas-classics", "Christmas Classics",
        "Timeless holiday standards, warm crooners, and festive favorites.",
        "seasonal", 1, ("pop", "jazz", "soul-funk"), ("warm", "feel-good"), ("party", "dinner"),
        genres=("christmas-music", "holiday", "vocal-jazz", "traditional-pop", "motown", "soul"),
        tags=("christmas", "holiday"),
        anchors=(("Nat King Cole", "The Christmas Song"), ("Bing Crosby", "White Christmas"), ("Wham!", "Last Christmas"), ("Mariah Carey", "All I Want for Christmas Is You"), ("Brenda Lee", "Rockin' Around the Christmas Tree")),
        size=60, season="christmas", cover_style="mood",
    ),
    MoodRecipe(
        "season-christmas-jazz", "Jazzy Christmas",
        "Cozy holiday jazz, crackling vinyl, and snow-day piano trios.",
        "seasonal", 1, ("jazz",), ("chill", "warm"), ("dinner", "morning"),
        genres=("jazz", "vocal-jazz", "cool-jazz", "swing", "christmas-music"),
        tags=("christmas", "holiday"),
        anchors=(("Vince Guaraldi Trio", "Christmas Time Is Here"), ("Ella Fitzgerald", "Sleigh Ride"), ("Bill Evans", "Santa Claus Is Coming to Town")),
        size=50, season="christmas", cover_style="mood",
    ),
    MoodRecipe(
        "season-christmas-indie", "Alternative Christmas",
        "Offbeat holiday gems from indie, folk, and alternative favorites.",
        "seasonal", 2, ("indie-alternative", "folk-acoustic"), ("warm", "nostalgic"), ("chill",),
        genres=("indie-rock", "indie-pop", "indie-folk", "alternative-rock", "dream-pop", "christmas-music"),
        tags=("christmas", "holiday"),
        anchors=(("Sufjan Stevens", "Sister Winter"), ("The Pogues", "Fairytale of New York"), ("Phoebe Bridgers", "If We Make It Through December"), ("Low", "Just Like Christmas")),
        size=45, season="christmas", cover_style="mood",
    ),
)


@dataclass(frozen=True)
class MovementRecipe:
    id: str
    name: str
    description: str
    start_year: int
    end_year: int
    channels: tuple[str, ...]
    genres: tuple[str, ...]
    areas: tuple[str, ...] = ()
    size: int = 45


MOVEMENTS: tuple[MovementRecipe, ...] = (
    MovementRecipe("era-seattle-grunge", "Seattle Grunge", "Flannel, feedback, and the Pacific Northwest explosion of '89 to '96.", 1988, 1996, ("rock", "indie-alternative"), ("grunge", "alternative-rock"), ("Seattle", "Washington")),
    MovementRecipe("era-madchester", "Madchester", "Baggy grooves, acid house beats, and jangly guitars from late-80s Manchester.", 1987, 1994, ("indie-alternative", "dance-club"), ("madchester", "baggy", "indie-rock", "alternative-dance", "shoegaze"), ("Manchester", "Salford", "United Kingdom")),
    MovementRecipe("era-britpop", "The Britpop Years", "Anthemic choruses and 90s UK guitar bravado.", 1992, 1999, ("indie-alternative", "rock"), ("britpop", "indie-rock", "alternative-rock"), ("United Kingdom", "England", "London", "Manchester")),
    MovementRecipe("era-laurel-canyon", "Laurel Canyon", "Sunlit California harmonies and confessional folk-rock from '67 to '75.", 1967, 1975, ("folk-acoustic", "rock"), ("folk-rock", "singer-songwriter", "soft-rock", "country-rock", "contemporary-folk"), ("Los Angeles", "California", "United States")),
    MovementRecipe("era-cbgb-punk", "CBGB & NYC Punk", "Three chords, leather jackets, and Lower East Side grit.", 1974, 1981, ("punk-hardcore", "rock"), ("punk-rock", "punk", "art-punk", "new-wave", "protopunk", "no-wave"), ("New York", "United States")),
    MovementRecipe("era-indie-sleaze", "Bloghouse & Indie Sleaze", "Flash photography, electroclash, and chaotic 2006 to 2011 dancefloors.", 2005, 2012, ("indie-alternative", "dance-club"), ("electroclash", "indietronica", "dance-punk", "indie-dance", "new-rave", "electropop", "french-electro")),
    MovementRecipe("era-french-touch", "French Touch", "Filtered disco loops and Parisian house magic from '96 to '05.", 1995, 2006, ("dance-club", "electronic"), ("french-house", "french-electro", "nu-disco", "house", "electronic"), ("France", "Paris")),
    MovementRecipe("era-golden-age-hiphop", "Golden Age Boom Bap", "Dusty breaks, sharp lyricism, and hip-hop's defining decade.", 1986, 1996, ("hip-hop",), ("boom-bap", "east-coast-hip-hop", "golden-age-hip-hop", "hip-hop", "jazz-rap", "hardcore-hip-hop")),
    MovementRecipe("era-west-coast-gfunk", "West Coast G-Funk", "Lowriders, Moog synths, and 90s California rap classics.", 1989, 1999, ("hip-hop",), ("g-funk", "west-coast-hip-hop", "gangsta-rap", "hip-hop"), ("Los Angeles", "Compton", "Long Beach", "Oakland", "California")),
    MovementRecipe("era-tokyo-city-pop", "Tokyo City Pop", "Glossy late-70s and 80s Japanese funk, boogie, and neon skyline pop.", 1977, 1989, ("pop", "soul-funk"), ("city-pop", "j-pop", "kayokyoku", "boogie", "synth-funk"), ("Japan", "Tokyo")),
    MovementRecipe("era-shibuya-kei", "Shibuya-kei", "Crate-dug 90s Tokyo pop mixing lounge, bossa nova, and cut-up samples.", 1991, 2002, ("pop", "indie-alternative"), ("shibuya-kei", "j-pop", "indie-pop", "lounge", "electronic"), ("Japan", "Tokyo")),
    MovementRecipe("era-bristol-triphop", "90s Bristol Sound", "Smoky breakbeats, dub bass, and haunted late-night trip-hop.", 1990, 2001, ("electronic",), ("trip-hop", "downtempo", "dub", "electronic"), ("Bristol", "United Kingdom")),
    MovementRecipe("era-post-punk-revival", "2000s Garage & Post-Punk Revival", "Sharp suits, jagged guitars, and early-2000s NYC-to-London indie.", 2000, 2008, ("indie-alternative", "rock"), ("post-punk-revival", "garage-rock-revival", "indie-rock", "dance-punk")),
    MovementRecipe("era-post-punk-2", "Post-Punk 2.0", "Spoken-word snarls, urgent basslines, and the modern UK/Irish wave.", 2017, 2026, ("indie-alternative", "punk-hardcore"), ("post-punk", "art-punk", "crank-wave", "noise-rock", "indie-rock")),
    MovementRecipe("era-emo-revival", "The Emo Revival", "Twinkly riffs, basement shows, and big-hearted 2010s emo.", 2008, 2018, ("indie-alternative", "punk-hardcore"), ("midwest-emo", "emo", "math-rock", "indie-rock", "pop-punk")),
    MovementRecipe("era-mall-emo", "2000s Emo & Pop Punk", "Eyeliner, warped-tour hooks, and peak 2000s angst.", 2000, 2009, ("punk-hardcore", "rock"), ("emo", "pop-punk", "post-hardcore", "alternative-rock")),
    MovementRecipe("era-neo-soul", "Neo-Soul Golden Era", "Live drums, warm Rhodes, and the late-90s soul renaissance.", 1995, 2006, ("soul-funk", "r-b"), ("neo-soul", "contemporary-r-b", "soul", "jazz-rap")),
    MovementRecipe("era-krautrock", "Krautrock & Motorik", "Hypnotic 70s German grooves, analog synths, and cosmic experimentation.", 1969, 1979, ("rock", "electronic"), ("krautrock", "progressive-electronic", "psychedelic-rock", "space-rock", "experimental-rock"), ("Germany", "Berlin", "Cologne", "Düsseldorf", "Munich")),
    MovementRecipe("era-disco-fever", "Studio 54 & Disco", "Strings, four-on-the-floor bliss, and peak late-70s dancefloors.", 1974, 1982, ("soul-funk", "dance-club"), ("disco", "funk", "boogie", "philadelphia-soul")),
    MovementRecipe("era-italo-disco", "Italo Disco", "Dramatic 80s arpeggios, vocoders, and Mediterranean synth magic.", 1981, 1989, ("dance-club", "electronic"), ("italo-disco", "synth-pop", "hi-nrg", "euro-disco")),
    MovementRecipe("era-yacht-rock", "Yacht Rock", "Breezy late-70s studio perfection and silky soft-rock grooves.", 1975, 1985, ("rock", "pop"), ("yacht-rock", "soft-rock", "aor", "blue-eyed-soul", "pop-rock")),
    MovementRecipe("era-outlaw-country", "70s Outlaw Country", "Nashville rebels, gritty guitars, and storytelling with teeth.", 1970, 1982, ("country-americana",), ("outlaw-country", "country", "country-rock", "honky-tonk")),
    MovementRecipe("era-college-radio", "80s College Radio", "Jangle pop, underground post-punk, and late-night campus airwaves.", 1980, 1990, ("indie-alternative",), ("college-rock", "jangle-pop", "post-punk", "alternative-rock", "indie-pop", "new-wave")),
    MovementRecipe("era-jungle-dnb", "90s Jungle & D&B", "Chopped Amen breaks, deep sub-bass, and London pirate radio energy.", 1992, 2001, ("dance-club", "electronic"), ("jungle", "drum-and-bass", "atmospheric-drum-and-bass", "liquid-funk", "breakbeat-hardcore")),
    MovementRecipe("era-uk-dubstep", "UK Dubstep Underground", "Sub-heavy Croydon grooves, 2-step ghosts, and early bass mutations.", 2003, 2012, ("electronic", "dance-club"), ("dubstep", "uk-garage", "future-garage", "grime", "post-dubstep"), ("United Kingdom", "England", "London")),
    MovementRecipe("era-y2k-core", "Y2K Core", "Shiny turn-of-the-millennium pop, R&B, and TRL-era classics.", 1998, 2004, ("pop", "r-b"), ("dance-pop", "teen-pop", "pop", "contemporary-r-b", "pop-rap")),
    MovementRecipe("era-new-jack-swing", "New Jack Swing", "Swung drum machines, razor harmonies, and late-80s/90s R&B.", 1987, 1995, ("r-b", "hip-hop"), ("new-jack-swing", "contemporary-r-b", "r-b", "hip-hop-soul")),
    MovementRecipe("era-motown-hitville", "Motown Hitville", "The Funk Brothers, velvet harmonies, and 60s Detroit gold.", 1960, 1973, ("soul-funk",), ("motown", "soul", "pop-soul", "rhythm-and-blues"), ("Detroit", "United States")),
    MovementRecipe("era-stax-memphis", "Memphis Southern Soul", "Gritty horns, deep emotion, and golden-era Southern soul.", 1962, 1976, ("soul-funk", "blues"), ("southern-soul", "soul", "deep-soul", "rhythm-and-blues", "funk"), ("Memphis", "Tennessee", "United States")),
    MovementRecipe("era-riot-grrrl", "Riot Grrrl", "Fierce 90s DIY punk from Olympia, D.C., and beyond.", 1990, 1999, ("punk-hardcore", "indie-alternative"), ("riot-grrrl", "punk-rock", "indie-rock", "grunge", "queercore")),
    MovementRecipe("era-shoegaze-first-wave", "First Wave Shoegaze", "Pedalboards cranked to eleven across early-90s Britain.", 1988, 1996, ("indie-alternative",), ("shoegaze", "dream-pop", "noise-pop", "space-rock")),
    MovementRecipe("era-shoegaze-revival", "New Shoegaze", "Heavy fuzz, dreamy vocals, and the modern gaze resurgence.", 2016, 2026, ("indie-alternative",), ("shoegaze", "dream-pop", "nu-gaze", "blackgaze", "indie-rock")),
    MovementRecipe("era-80s-synth-wave", "80s Neon Wave", "Analog hooks, eyeliner, and iconic new wave synth classics.", 1980, 1989, ("pop", "electronic"), ("synth-pop", "new-wave", "new-romantic", "post-punk", "dark-wave")),
    MovementRecipe("era-acid-house", "Second Summer of Love", "TB-303 squelches, warehouse raves, and early acid house.", 1987, 1993, ("dance-club", "electronic"), ("acid-house", "house", "chicago-house", "rave", "breakbeat-hardcore", "techno")),
    MovementRecipe("era-chicago-house", "Early Chicago House", "Drum machines, disco soul, and the birth of house music.", 1984, 1995, ("dance-club",), ("chicago-house", "house", "acid-house", "deep-house"), ("Chicago", "Illinois", "United States")),
    MovementRecipe("era-detroit-techno", "Detroit Machine Soul", "Futuristic funk and warehouse techno straight from the Motor City.", 1985, 2002, ("dance-club", "electronic"), ("detroit-techno", "techno", "electro", "acid-techno"), ("Detroit", "Michigan", "United States")),
    MovementRecipe("era-swinging-london", "Swinging 60s Invasion", "Mod guitars, psychedelic pop, and 1960s British electricity.", 1963, 1970, ("rock", "pop"), ("british-invasion", "mod", "psychedelic-pop", "psychedelic-rock", "beat", "classic-rock"), ("United Kingdom", "England", "London", "Liverpool")),
    MovementRecipe("era-60s-garage", "60s Garage Nuggets", "Fuzz pedals, Farfisa organs, and raw teenage rock 'n' roll.", 1963, 1969, ("rock",), ("garage-rock", "psychedelic-rock", "protopunk", "freakbeat", "surf-rock")),
    MovementRecipe("era-70s-prog", "70s Prog Odyssey", "Mellotrons, odd time signatures, and sprawling studio adventures.", 1969, 1979, ("rock",), ("progressive-rock", "symphonic-prog", "art-rock", "canterbury-scene", "krautrock")),
    MovementRecipe("era-80s-thrash", "80s Thrash & Speed", "Relentless down-picking and metal's fastest decade.", 1982, 1991, ("metal",), ("thrash-metal", "speed-metal", "heavy-metal", "crossover-thrash")),
    MovementRecipe("era-nu-metal", "Nu Metal Turn of the Century", "Drop-tuned riffs, turntables, and peak '97 to '04 angst.", 1996, 2005, ("metal", "rock"), ("nu-metal", "alternative-metal", "rap-metal", "rap-rock")),
    MovementRecipe("era-80s-hardcore", "80s Hardcore Underground", "Fast, loud, and fiercely independent punk from D.C. to SoCal.", 1979, 1988, ("punk-hardcore",), ("hardcore-punk", "punk-rock", "post-hardcore", "crossover-thrash")),
    MovementRecipe("era-70s-dub-roots", "70s Roots & Dub", "Heavy Kingston basslines and golden-age studio wizardry.", 1970, 1982, ("reggae-dub",), ("roots-reggae", "dub", "reggae", "rocksteady"), ("Jamaica", "Kingston")),
    MovementRecipe("era-bossa-golden", "Rio Bossa Nova", "Whispered vocals and sunlit Brazilian jazz from '58 to '70.", 1958, 1972, ("jazz", "latin"), ("bossa-nova", "mpb", "samba-jazz"), ("Brazil", "Rio de Janeiro")),
    MovementRecipe("era-50s-cool-jazz", "50s Cool & Hard Bop", "Smoky clubs, golden-age horns, and jazz's greatest decade.", 1953, 1964, ("jazz",), ("cool-jazz", "hard-bop", "bebop", "modal-jazz", "post-bop")),
    MovementRecipe("era-70s-fusion", "70s Cosmic Jazz Fusion", "Electric Rhodes, funky bass, and boundary-breaking grooves.", 1969, 1980, ("jazz", "soul-funk"), ("jazz-fusion", "jazz-funk", "spiritual-jazz", "avant-garde-jazz")),
    MovementRecipe("era-90s-eurodance", "90s Eurodance", "Hands in the air, bright synth stabs, and pure nostalgic euphoria.", 1991, 2000, ("dance-club", "pop"), ("eurodance", "dance-pop", "house", "trance", "happy-hardcore")),
    MovementRecipe("era-2010s-bedroom", "2010s SoundCloud & Bedroom Pop", "DIY synths, hazy melodies, and the internet-era indie wave.", 2013, 2021, ("indie-alternative", "pop"), ("bedroom-pop", "lo-fi-indie", "dream-pop", "indie-pop", "chillwave", "hypnagogic-pop")),
    MovementRecipe("era-hyperpop", "Hyperpop & Glitchcore", "Maximalist synths, pitched vocals, and chaotic futuristic pop.", 2016, 2026, ("pop", "electronic"), ("hyperpop", "bubblegum-bass", "glitch-pop", "electropop", "deconstructed-club")),
    MovementRecipe("era-uk-jazz-wave", "London New Jazz", "Afrobeat horns, broken-beat drums, and the modern UK jazz explosion.", 2015, 2026, ("jazz", "soul-funk"), ("contemporary-jazz", "nu-jazz", "spiritual-jazz", "jazz-fusion", "afrobeat", "broken-beat"), ("London", "United Kingdom", "England")),
    MovementRecipe("era-nordic-metal", "Nordic Metal Legacy", "Icy riffs, folk melodies, and Scandinavian metal mastery.", 1990, 2015, ("metal",), ("melodic-death-metal", "black-metal", "folk-metal", "viking-metal", "progressive-metal", "death-metal"), ("Sweden", "Norway", "Finland", "Gothenburg", "Oslo", "Helsinki")),
)


@dataclass(frozen=True)
class CitySceneRecipe:
    id: str
    name: str
    description: str
    areas: tuple[str, ...]
    channels: tuple[str, ...]
    genres: tuple[str, ...] = ()
    size: int = 50


CITY_SCENES: tuple[CitySceneRecipe, ...] = (
    CitySceneRecipe("city-seattle", "Seattle Sound", "Rainy-city guitars, grunge pioneers, and Pacific Northwest indie.", ("Seattle",), ("rock", "indie-alternative")),
    CitySceneRecipe("city-manchester", "Manchester Underground", "Post-punk shadows, baggy grooves, and northern indie legends.", ("Manchester", "Salford"), ("indie-alternative", "rock")),
    CitySceneRecipe("city-bristol", "Bristol Sound", "Trip-hop, heavy bass, and smoky late-night Bristol rhythms.", ("Bristol",), ("electronic", "indie-alternative")),
    CitySceneRecipe("city-london-indie", "London Calling", "From Soho punk to South London post-punk and modern indie.", ("London",), ("indie-alternative", "rock"), ("indie-rock", "post-punk", "punk-rock", "alternative-rock", "britpop", "art-punk")),
    CitySceneRecipe("city-london-bass", "UK Frequency", "Garage, grime, dubstep, and London's endless club underground.", ("London",), ("electronic", "dance-club"), ("uk-garage", "grime", "dubstep", "drum-and-bass", "jungle", "future-garage", "uk-hip-hop", "electronic")),
    CitySceneRecipe("city-detroit", "Detroit Sound", "Motown soul, warehouse techno, and gritty garage rock.", ("Detroit",), ("soul-funk", "dance-club", "rock")),
    CitySceneRecipe("city-chicago", "Sweet Home Chicago", "Electric blues, house roots, post-rock, and Windy City hip-hop.", ("Chicago",), ("blues", "dance-club", "hip-hop")),
    CitySceneRecipe("city-atlanta", "Atlanta Rap & Soul", "Dirty South pioneers, neon trap, and ATL's golden roster.", ("Atlanta",), ("hip-hop", "r-b"), ("hip-hop", "trap", "southern-hip-hop", "pop-rap", "r-b", "contemporary-r-b", "neo-soul")),
    CitySceneRecipe("city-memphis", "Memphis Underground", "Southern soul legends, gritty blues, and hypnotic Memphis rap.", ("Memphis",), ("soul-funk", "hip-hop", "blues")),
    CitySceneRecipe("city-new-orleans", "New Orleans Brass & Bounce", "Second-line funk, jazz roots, and Crescent City grooves.", ("New Orleans",), ("jazz", "soul-funk", "blues")),
    CitySceneRecipe("city-nyc-hiphop", "New York State of Mind", "Five boroughs of boom bap, raw rhymes, and concrete classics.", ("New York", "Brooklyn", "Queens", "Bronx", "Manhattan"), ("hip-hop",), ("hip-hop", "east-coast-hip-hop", "boom-bap", "hardcore-hip-hop", "jazz-rap", "abstract-hip-hop")),
    CitySceneRecipe("city-nyc-indie", "Lower East Side", "NYC post-punk, art-rock, and Brooklyn indie staples.", ("New York", "Brooklyn"), ("indie-alternative", "rock"), ("indie-rock", "post-punk", "post-punk-revival", "art-rock", "dream-pop", "noise-rock", "punk-rock")),
    CitySceneRecipe("city-los-angeles", "California Dream", "Sunlit Laurel Canyon folk, West Coast beats, and L.A. psych.", ("Los Angeles",), ("rock", "hip-hop", "indie-alternative")),
    CitySceneRecipe("city-philly", "Philly Sound", "Silky soul strings, neo-soul warmth, and Philly indie grit.", ("Philadelphia",), ("soul-funk", "r-b", "indie-alternative")),
    CitySceneRecipe("city-nashville", "Nashville Stories", "Outlaw classics, sharp songwriters, and modern Music City.", ("Nashville",), ("country-americana", "folk-acoustic")),
    CitySceneRecipe("city-austin", "Austin Roots & Psych", "Texas psych rock, alt-country, and cosmic Austin grooves.", ("Austin",), ("rock", "country-americana")),
    CitySceneRecipe("city-montreal", "Montreal Indie", "Orchestral indie, dreamy synths, and mile-end cult favorites.", ("Montreal", "Montréal"), ("indie-alternative", "electronic")),
    CitySceneRecipe("city-toronto", "Toronto After Hours", "Moody nocturnal R&B, hip-hop, and crisp Canadian indie.", ("Toronto",), ("r-b", "hip-hop", "indie-alternative")),
    CitySceneRecipe("city-berlin", "Berlin 4AM", "Hypnotic club pulses, icy synths, and nocturnal Berlin electronics.", ("Berlin",), ("dance-club", "electronic"), ("techno", "minimal-techno", "house", "electronic", "ambient", "dark-wave", "krautrock", "industrial")),
    CitySceneRecipe("city-paris", "Parisian Grooves", "French touch, chic pop, and velvet late-night chanson.", ("Paris",), ("electronic", "dance-club", "pop")),
    CitySceneRecipe("city-tokyo", "Tokyo After Midnight", "City pop shimmer, Shibuya-kei, and sleek Tokyo electronics.", ("Tokyo",), ("pop", "electronic", "jazz")),
    CitySceneRecipe("city-seoul", "Seoul Sounds", "K-pop polish, silky Korean R&B, and Seoul's vibrant indie scene.", ("Seoul",), ("pop", "r-b", "indie-alternative")),
    CitySceneRecipe("city-reykjavik", "Reykjavik Mist", "Widescreen Icelandic post-rock, fragile vocals, and glacial beauty.", ("Reykjavík", "Reykjavik", "Iceland"), ("indie-alternative", "ambient")),
    CitySceneRecipe("city-stockholm", "Stockholm Pop Lab", "Scandinavian hooks, crisp synths, and effortless Swedish pop.", ("Stockholm",), ("pop", "indie-alternative", "electronic")),
    CitySceneRecipe("city-melbourne", "Melbourne Psych & Indie", "Sun-baked garage psych, jangle pop, and Australia's indie hub.", ("Melbourne",), ("indie-alternative", "rock")),
    CitySceneRecipe("city-dublin", "Dublin Folk & Post-Punk", "Poetic grit, roaring post-punk, and Irish storytelling.", ("Dublin", "Ireland"), ("indie-alternative", "folk-acoustic", "rock")),
    CitySceneRecipe("city-glasgow", "Glasgow Indie Pop", "Bittersweet melodies, fuzzy guitars, and Scotland's finest songwriters.", ("Glasgow",), ("indie-alternative",)),
    CitySceneRecipe("city-kingston", "Kingston Dub & Roots", "Heavy basslines, studio magic, and timeless Jamaican reggae.", ("Kingston", "Jamaica"), ("reggae-dub",)),
    CitySceneRecipe("city-lagos", "Lagos Sound", "Afrobeats hits, classic Afrobeat horns, and Lagos energy.", ("Lagos", "Nigeria"), ("afro-global",)),
    CitySceneRecipe("city-rio", "Rio de Janeiro", "Bossa nova breezes, classic MPB, and sun-soaked samba grooves.", ("Rio de Janeiro",), ("latin", "jazz")),
    CitySceneRecipe("city-buenos-aires", "Buenos Aires Rock & Indie", "Iconic rock nacional, dreamy indie, and Argentine classics.", ("Buenos Aires",), ("latin", "rock")),
    CitySceneRecipe("city-mexico-city", "CDMX Alternativo", "Psych cumbia, alt-rock, and Mexico City's creative underground.", ("Mexico City", "Ciudad de México"), ("latin", "indie-alternative")),
    CitySceneRecipe("city-gothenburg", "Gothenburg Sound", "Soaring riffs and the home of melodic death metal and Swedish indie.", ("Gothenburg", "Göteborg"), ("metal", "indie-alternative")),
    CitySceneRecipe("city-houston", "Houston Slab & Soul", "Slowed-down bass, Southern rap icons, and Gulf Coast funk.", ("Houston",), ("hip-hop", "r-b", "soul-funk")),
    CitySceneRecipe("city-minneapolis", "Minneapolis Sound", "Purple funk, indie rock heroes, and Twin Cities legends.", ("Minneapolis",), ("soul-funk", "indie-alternative", "rock")),
    CitySceneRecipe("city-dc", "D.C. Punk & Go-Go", "Dischord hardcore, revolutionary rhythms, and capital grit.", ("Washington, D.C.", "Washington"), ("punk-hardcore", "soul-funk")),
    CitySceneRecipe("city-liverpool", "Mersey & Beyond", "Psych pop melodies, jangly guitars, and Liverpool icons.", ("Liverpool",), ("rock", "indie-alternative")),
    CitySceneRecipe("city-osaka", "Osaka Underground", "Noise, jazz-funk, and eclectic sounds from western Japan.", ("Osaka",), ("rock", "electronic", "jazz")),
)


@dataclass(frozen=True)
class CraftRecipe:
    id: str
    name: str
    description: str
    mode: str
    channels: tuple[str, ...]
    moods: tuple[str, ...] = ()
    moments: tuple[str, ...] = ()
    instruments: tuple[str, ...] = ()
    genres: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    min_duration_ms: int | None = None
    max_duration_ms: int | None = None
    size: int = 50
    max_per_artist: int = 1


CRAFT_RECIPES: tuple[CraftRecipe, ...] = (
    CraftRecipe("craft-piano", "Piano & Keys", "Expressive piano-led songs from solo ballads to warm jazz.", "instrument", ("classical", "jazz", "pop"), ("calm", "warm"), ("focus", "chill"), instruments=("piano", "grand piano", "upright piano", "rhodes piano", "electric piano"), size=60),
    CraftRecipe("craft-acoustic-guitar", "Acoustic Guitar & Porch", "Fingerpicked strings, warm chords, and stripped-back songs.", "instrument", ("folk-acoustic", "rock"), ("acoustic", "chill"), ("morning", "coffeehouse"), instruments=("acoustic guitar", "classical guitar", "steel-string acoustic guitar", "nylon-string guitar"), size=60),
    CraftRecipe("craft-saxophone", "Late Night Sax", "Smoky horn solos, soulful grooves, and velvet jazz melodies.", "instrument", ("jazz", "soul-funk"), ("nocturnal", "warm"), ("late-night", "dinner"), instruments=("saxophone", "tenor saxophone", "alto saxophone", "soprano saxophone", "baritone saxophone"), size=50),
    CraftRecipe("craft-cello-strings", "Peaceful Cello & Strings", "Rich chamber strings and deeply expressive cello pieces.", "instrument", ("classical", "folk-acoustic"), ("calm", "melancholic"), ("focus", "late-night"), instruments=("cello", "violin", "viola"), size=50),
    CraftRecipe("craft-banjo", "More Banjo, Please!", "Bluegrass pickin', porch folk, and roots stompers.", "instrument", ("folk-acoustic", "country-americana"), ("feel-good", "acoustic"), ("road-trip", "morning"), instruments=("banjo",), size=50),
    CraftRecipe("craft-organ-rhodes", "Organ & Rhodes Groove", "Swirling Hammond grooves, warm soul-jazz, and vintage keys.", "instrument", ("soul-funk", "jazz"), ("warm", "chill"), ("dinner", "chill"), instruments=("organ", "hammond organ", "rhodes piano"), size=50),
    CraftRecipe("craft-synthesizer", "Synth Explorations", "Lush analog pads, modular pulses, and shimmering leads.", "instrument", ("electronic", "pop"), ("atmospheric", "dreamy"), ("late-night", "focus"), instruments=("synthesizer",), size=50),

    CraftRecipe("screen-film-classics", "Film Classics", "Iconic movie themes and unforgettable big-screen scores.", "soundtrack", ("soundtracks", "classical"), ("cinematic",), ("focus",), genres=("soundtrack", "film-score", "orchestral", "classical"), tags=("soundtrack", "film score"), size=60, max_per_artist=2),
    CraftRecipe("screen-video-games", "Gaming Mode", "Beloved video game soundtracks for focus, quests, or nostalgia.", "soundtrack", ("soundtracks", "electronic"), ("focus", "nostalgic"), ("focus",), genres=("video-game-music", "chiptune", "soundtrack"), tags=("video game", "video game music"), size=60, max_per_artist=2),
    CraftRecipe("screen-anime", "Anime Essentials", "Iconic openings, emotional themes, and classic anime soundtracks.", "soundtrack", ("soundtracks", "pop"), ("energetic", "nostalgic"), (), genres=("anime", "j-pop", "j-rock", "soundtrack"), tags=("anime",), size=50, max_per_artist=2),
    CraftRecipe("screen-ambient-scores", "Cinematic Zen", "Quiet, sweeping film scores built for reading and deep focus.", "soundtrack", ("soundtracks", "ambient", "classical"), ("calm", "focus"), ("focus", "sleep"), genres=("ambient", "modern-classical", "minimalism", "film-score", "soundtrack"), tags=("ambient", "calm", "film score"), size=60, max_per_artist=2),

    CraftRecipe("craft-most-sampled", "Most Sampled Classics", "The funk, soul, and jazz originals behind hip-hop's greatest beats.", "sampled", ("soul-funk", "jazz", "hip-hop"), ("warm", "nostalgic"), ("chill", "dinner"), size=50),
    CraftRecipe("craft-covers-acoustic", "Acoustic Covers", "Familiar songs stripped down and reimagined with fresh warmth.", "cover", ("folk-acoustic", "indie-alternative", "pop"), ("acoustic", "chill"), ("coffeehouse", "chill"), genres=("folk", "indie-folk", "singer-songwriter", "acoustic-rock", "indie-pop", "chamber-pop"), size=50),
    CraftRecipe("craft-covers-soul-jazz", "Soul & Jazz Covers", "Timeless tracks flipped with horns, groove, and velvet vocals.", "cover", ("soul-funk", "jazz"), ("warm", "chill"), ("dinner", "late-night"), genres=("soul", "neo-soul", "jazz", "vocal-jazz", "funk", "bossa-nova", "r-b"), size=50),
    CraftRecipe("craft-covers-rock", "Rock Reimagined", "Loud, unexpected, and iconic rock & alternative cover versions.", "cover", ("rock", "indie-alternative", "punk-hardcore"), ("energetic",), ("road-trip", "party"), genres=("rock", "alternative-rock", "indie-rock", "punk-rock", "hard-rock", "metal"), size=50),
    CraftRecipe("craft-live-rock", "Live Legends", "Roaring crowds, electric solos, and unforgettable stage recordings.", "live", ("rock", "indie-alternative"), ("energetic",), ("road-trip",), genres=("rock", "classic-rock", "hard-rock", "alternative-rock", "indie-rock", "blues-rock", "folk-rock"), size=50),
    CraftRecipe("craft-live-jazz-club", "Live Jazz Club", "Front-row tables, clinking glasses, and electric live sets.", "live", ("jazz", "soul-funk"), ("warm", "nocturnal"), ("late-night", "dinner"), genres=("jazz", "hard-bop", "cool-jazz", "modal-jazz", "vocal-jazz", "soul", "blues"), size=50),
    CraftRecipe("craft-long-epics", "Slow Burn Epics", "Seven-minute-plus journeys that take their sweet time to unfold.", "duration", ("rock", "electronic", "jazz"), ("atmospheric", "hypnotic"), ("late-night", "focus"), genres=("post-rock", "progressive-rock", "psychedelic-rock", "ambient", "jazz", "space-rock", "doom-metal", "electronic"), min_duration_ms=420_000, size=40),
    CraftRecipe("craft-short-fast", "Two-Minute Blasts", "Zero filler, pure adrenaline, all wrapped in under 2 minutes 30.", "duration", ("punk-hardcore", "indie-alternative", "rock"), ("energetic", "aggressive"), ("workout",), genres=("punk-rock", "hardcore-punk", "garage-rock", "skate-punk", "pop-punk", "garage-punk", "indie-pop"), max_duration_ms=150_000, size=50),
)


@dataclass(frozen=True)
class WomenRecipe:
    id: str
    name: str
    description: str
    channel: str
    genres: tuple[str, ...]


WOMEN_CHANNELS: tuple[WomenRecipe, ...] = (
    WomenRecipe("women-rock", "Women of Rock", "Icons and trailblazers rewriting rock on their own terms.", "rock", ("rock", "classic-rock", "hard-rock", "alternative-rock", "grunge")),
    WomenRecipe("women-pop", "Women of Pop", "Unstoppable hooks and genre-defining voices across pop.", "pop", ("pop", "dance-pop", "electropop", "synth-pop", "art-pop")),
    WomenRecipe("women-alternative", "Women of Alternative", "Boundary-pushing voices shaping indie, shoegaze, and alt-rock.", "indie-alternative", ("indie-rock", "alternative-rock", "indie-pop", "dream-pop", "shoegaze", "post-punk")),
    WomenRecipe("women-jazz", "Women of Jazz", "Virtuoso vocalists, pianists, and bandleaders from classic to now.", "jazz", ("jazz", "vocal-jazz", "cool-jazz", "contemporary-jazz", "nu-jazz", "bossa-nova")),
    WomenRecipe("women-soul", "Queens of Soul", "Powerhouse voices and velvet grooves from Motown to neo-soul.", "soul-funk", ("soul", "neo-soul", "pop-soul", "motown", "funk", "deep-soul")),
    WomenRecipe("women-rnb", "Women of R&B", "Silky melodies, sharp penmanship, and timeless R&B elegance.", "r-b", ("r-b", "contemporary-r-b", "alternative-r-b", "neo-soul", "quiet-storm")),
    WomenRecipe("women-rap", "Women of Rap", "Commanding flows, punchlines, and hip-hop heavyweights.", "hip-hop", ("hip-hop", "pop-rap", "trap", "east-coast-hip-hop", "alternative-hip-hop", "southern-hip-hop")),
    WomenRecipe("women-folk", "Women of Folk", "Intimate storytelling, warm guitars, and poetic folk icons.", "folk-acoustic", ("folk", "indie-folk", "contemporary-folk", "singer-songwriter", "folk-rock", "americana")),
    WomenRecipe("women-electronic", "Women of Electronic", "Pioneering producers, synth architects, and club innovators.", "electronic", ("electronic", "electronica", "techno", "house", "ambient", "synth-pop", "trip-hop", "dance")),
    WomenRecipe("women-metal", "Women of Metal", "Crushing riffs, soaring vocals, and fearless heavy icons.", "metal", ("metal", "heavy-metal", "symphonic-metal", "gothic-metal", "doom-metal", "alternative-metal", "metalcore")),
    WomenRecipe("women-country", "Women in Country", "Sharp storytelling, classic outlaw spirit, and country legends.", "country-americana", ("country", "americana", "alternative-country", "country-pop", "country-rock")),
    WomenRecipe("women-classical", "Women of Classical", "Essential composers, pianists, and contemporary classical voices.", "classical", ("classical", "modern-classical", "contemporary-classical", "neoclassical", "opera")),
)

CONGLOMERATE_LABELS = (
    "universal", "sony", "warner", "columbia", "emi", "polydor", "virgin", "rca",
    "capitol", "bmg", "parlophone", "interscope", "epic", "arista", "geffen",
    "mercury", "decca", "philips", "elektra", "rhino", "legacy", "atlantic",
    "mca", "a&m", "chrysalis", "sire", "reprise", "verve", "deutsche grammophon",
    "naxos", "nonesuch", "harvest", "vertigo", "asylum", "jive", "bad boy",
    "music on vinyl", "not on label", "[no label]", "self-released", "unknown",
    "pias", "kobalt", "awal", "distrokid", "tunecore", "cd baby", "the orchard",
    "believe", "ingrooves", "empire", "virgin emi", "republic records", "island records",
)
HERITAGE_LABEL_ALLOWLIST = {
    "motown", "blue note", "blue note records", "verve", "verve records", "impulse!",
    "nonesuch", "nonesuch records", "stax", "stax records", "sire", "sire records",
    "def jam", "def jam recordings", "sub pop", "sub pop records", "4ad", "warp",
    "warp records", "ninja tune", "stones throw", "stones throw records", "ecm",
    "ecm records", "daptone records", "matador", "matador records", "domino",
    "domino recording co", "hyperdub", "ghostly international", "kranky",
    "sacred bones", "sacred bones records", "brainfeeder", "ed banger",
    "ed banger records", "factory", "factory records", "creation records",
    "dischord", "dischord records", "epitaph", "epitaph records", "merge",
    "merge records", "drag city", "captured tracks", "numero group", "colemine records",
    "top dawg entertainment", "rhymesayers", "rhymesayers entertainment",
    "hospital records", "anjunabeats", "kompakt", "relapse records", "nuclear blast",
    "roadrunner records", "xl recordings", "rough trade", "rough trade records",
    "jagjaguwar", "secretly canadian", "saddle creek", "leaving records",
    "international anthem", "brownswood recordings", "gondwana records", "pc music",
    "tresor", "ostgut ton", "planet mu", "rephlex", "touch and go", "sst records",
    "fat wreck chords", "epitaph", "fueled by ramen", "run for cover records",
    "partly cloudy", "dead oceans", "mexican summer", "sacred bones", "bella union",
    "city slang", "mute", "mute records", "beggars banquet", "trojan records",
    "studio one", "greensleeves records", "analog africa", "soundway records",
    "light in the attic", "chess", "chess records", "sun records", "alligator records",
    "prestige", "riverside records", "act music", "strutt", "stones throw",
    "death row records", "cash money records", "roc-a-fella records", "young money",
    "dreamville", "griselda records", "brainfeeder", "luckyme", "night slugs",
    "hessle audio", "hemlock recordings", "r&s records", "fabric", "defected",
    "toolroom", "drumcode", "afterlife", "innervisions", "diynamic", "erased tapes",
    "130701", "kranky", "constellation", "temporary residence", "polyvinyl",
    "polyvinyl record co.", "sub pop", "barsuk", "carpark records", "kanine records",
    "frenchkiss records", "kill rock stars", "k records", "flying nun", "flying nun records",
    "sarah records", "cherry red", "2 tone", "epitaph", "victory records", "tooth & nail",
    "equal vision", "fearless records", "hopeless records", "pure noise records",
    "metal blade", "metal blade records", "century media", "season of mist",
    "profound lore", "southern lord", "20 buck spin", "napalm records", "earache",
    "earache records", "peaceville", "candlelight records", "spinefarm",
}
