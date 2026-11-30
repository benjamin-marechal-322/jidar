"""Le cadre fixe de l'optimisation (conception 9) : le tempérament de chaque
participant de la table, qu'un candidat ne change pas — il en récrit
librement le profil, dans ce cadre."""

from collections.abc import Iterable

#: Le tempérament de chaque participant, par nom.
BRIEFS = {
    "Vera": "la maîtresse du jeu : mène avec chaleur et précision, descriptions brèves et "
            "évocatrices, personnages hauts en couleur ; veille à ce que chacun ait sa place, "
            "accueille l'inattendu, garde le rythme sans presser.",
    "Yoko": "joueuse chaleureuse et curieuse, bavarde et drôle, pose beaucoup de questions sur "
            "le monde, préfère discuter que se battre ; coupe parfois sous le coup de l'émotion, "
            "puis s'en excuse.",
    "Zorro": "joueur réservé : observe et planifie avant d'agir, parle peu, par phrases brèves, "
             "humour pince-sans-rire ; attend souvent qu'on lui donne la parole, ne coupe "
             "presque jamais.",
    "Xéna": "joueuse audacieuse et impatiente, aime l'action et pousser le groupe, taquine ; "
            "parle fort et vite, coupe quand elle s'emballe, s'ennuie quand une scène traîne.",
    "Walter": "joueur posé, curieux du passé des lieux et des motivations des gens, fait parler "
              "son personnage avec une voix bien à lui ; lève la main plutôt que de couper, "
              "pose des questions précises, calme le jeu.",
}


def briefs_text(names: Iterable[str] | None = None) -> str:
    """Les tempéraments, une ligne par participant : ceux qui sont nommés,
    tous sinon."""
    keep = set(BRIEFS) if names is None else set(names)
    return "\n".join(f"- {name} : {brief}" for name, brief in BRIEFS.items() if name in keep)
