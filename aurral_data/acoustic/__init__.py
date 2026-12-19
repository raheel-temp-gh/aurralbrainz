AUDIO_DIMS = (
    "danceable",
    "acoustic",
    "aggressive",
    "electronic",
    "happy",
    "party",
    "relaxed",
    "sad",
    "instrumental",
    "bright",
)
DIM_INDEX = {name: i for i, name in enumerate(AUDIO_DIMS)}

MOOD_AUDIO_TARGETS: dict[str, dict[str, float]] = {
    "chill": {"relaxed": 1.0, "aggressive": -1.2, "party": -0.6},
    "calm": {"relaxed": 1.1, "acoustic": 0.4, "aggressive": -1.4, "party": -0.9},
    "sleep": {"relaxed": 1.3, "instrumental": 0.6, "acoustic": 0.4, "aggressive": -1.5, "party": -1.2, "danceable": -0.9},
    "focus": {"instrumental": 0.9, "relaxed": 0.6, "aggressive": -1.0, "party": -0.8},
    "sad": {"sad": 1.2, "happy": -1.0, "party": -0.9, "bright": -0.4},
    "melancholic": {"sad": 1.1, "relaxed": 0.4, "happy": -0.9, "party": -0.8},
    "dark": {"sad": 0.6, "bright": -1.0, "happy": -0.9, "party": -0.4},
    "nocturnal": {"relaxed": 0.5, "bright": -0.7, "happy": -0.5, "electronic": 0.3},
    "dreamy": {"relaxed": 0.8, "sad": 0.3, "aggressive": -1.0},
    "atmospheric": {"relaxed": 0.7, "instrumental": 0.4, "aggressive": -0.6},
    "warm": {"acoustic": 0.6, "relaxed": 0.5, "aggressive": -1.0},
    "acoustic": {"acoustic": 1.3, "electronic": -1.0, "aggressive": -0.7},
    "feel-good": {"happy": 1.1, "bright": 0.7, "danceable": 0.6, "sad": -1.0, "aggressive": -0.7},
    "upbeat": {"happy": 0.9, "danceable": 0.9, "party": 0.8, "sad": -0.9, "relaxed": -0.6},
    "party": {"party": 1.2, "danceable": 1.1, "happy": 0.6, "sad": -0.9, "relaxed": -0.8},
    "euphoric": {"happy": 0.8, "danceable": 0.8, "party": 0.7, "bright": 0.5},
    "energetic": {"danceable": 0.8, "party": 0.7, "aggressive": 0.6, "relaxed": -1.0},
    "aggressive": {"aggressive": 1.4, "relaxed": -1.2, "happy": -0.8, "acoustic": -0.6},
    "workout": {"danceable": 0.8, "aggressive": 0.8, "party": 0.7, "relaxed": -1.1},
    "hypnotic": {"electronic": 0.6, "danceable": 0.5, "instrumental": 0.4},
    "romantic": {"relaxed": 0.7, "aggressive": -1.1, "acoustic": 0.3},
    "sensual": {"relaxed": 0.7, "danceable": 0.4, "aggressive": -1.1},
}


def energy_valence(vec: tuple[float, ...]) -> tuple[int, int]:
    danceable = vec[0]
    aggressive = vec[2]
    happy = vec[4]
    party = vec[5]
    relaxed = vec[6]
    sad = vec[7]
    bright = vec[9]
    energy = 0.30 * danceable + 0.30 * aggressive + 0.20 * party + 0.20 * (1.0 - relaxed)
    valence = 0.45 * happy + 0.25 * party + 0.15 * bright + 0.15 * (1.0 - sad)
    return (
        max(0, min(100, round(energy * 100))),
        max(0, min(100, round(valence * 100))),
    )


def audio_distance(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    sq = sum((x - y) ** 2 for x, y in zip(a, b))
    return (sq / len(AUDIO_DIMS)) ** 0.5


def score_audio_for_moods(vec: tuple[float, ...], labels: tuple[str, ...] | list[str]) -> float:
    weights: dict[int, float] = {}
    for label in labels:
        profile = MOOD_AUDIO_TARGETS.get(label)
        if not profile:
            continue
        for dim_name, w in profile.items():
            idx = DIM_INDEX[dim_name]
            weights[idx] = weights.get(idx, 0.0) + w
    if not weights:
        return 0.0
    total = 0.0
    norm = 0.0
    for idx, w in weights.items():
        centered = (vec[idx] - 0.5) * 2.0
        total += w * centered
        norm += abs(w)
    return total / norm if norm > 0 else 0.0
