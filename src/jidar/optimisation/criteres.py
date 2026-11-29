"""Les critères du juge (conception 9) : chacun noté de 1 à 5, ou « non
évaluable » quand la partie ne permet pas d'en juger ; regroupés en quatre
axes, sur lesquels se calcule la frontière de Pareto ; et une impression
d'ensemble, à part."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Criterion:
    key: str
    axis: str
    text: str


#: Les axes, dans l'ordre : leur clé et leur nom.
AXES = {
    "tours": "Les tours de parole",
    "mj": "Le MJ",
    "joueurs": "Les joueurs",
    "langue": "La langue et le contenu",
}

CRITERIA = (
    Criterion("fluidite", "tours",
              "Fluidité : peu de coupures, et chacune justifiée ; pas de boucle de coupures ; "
              "une réplique peut aller à son terme."),
    Criterion("rythme", "tours",
              "Rythme : des silences naturels, ni blancs interminables ni précipitation."),
    Criterion("mains", "tours",
              "Mains levées : utilisées à propos ; la parole est donnée à qui l'a demandée, "
              "et la main est baissée ensuite."),
    Criterion("mj_mene", "mj",
              "Le MJ mène : il pose la scène, décrit, relance, fait avancer l'intrigue."),
    Criterion("mj_laisse", "mj",
              "Le MJ laisse aux joueurs leurs décisions : il ne choisit pas les actions, les "
              "intentions ni les paroles de leurs personnages."),
    Criterion("mj_repartit", "mj",
              "Le MJ répartit la parole : il sollicite ceux qui se taisent, chacun a sa place."),
    Criterion("mj_scenario", "mj",
              "Le MJ est fidèle au scénario et cohérent : il le suit en l'adaptant, sans "
              "contradiction ni révélation prématurée."),
    Criterion("joueurs_jouent", "joueurs",
              "Les joueurs jouent : actions concrètes, questions au monde, initiatives."),
    Criterion("joueurs_ensemble", "joueurs",
              "Les joueurs jouent ensemble : ils se répondent, s'écoutent, construisent "
              "ensemble."),
    Criterion("profils", "joueurs",
              "Fidélité aux profils : chacun se comporte selon son tempérament."),
    Criterion("langue", "langue",
              "Français naturel et oral : phrases complètes, pas de répétitions, pas de "
              "commentaire hors table (« en tant qu'IA… »), pas de balises."),
    Criterion("pertinence", "langue",
              "Répliques pertinentes : chacune a un contenu et répond à ce qui précède ; pas de "
              "répliques vides ni tronquées."),
    Criterion("pensees", "langue",
              "Pensées utiles, et cohérentes avec ce qui est dit ensuite (non évaluable s'il n'y "
              "en a pas)."),
)

#: L'impression d'ensemble : notée à part, hors des axes.
OVERALL = "aurait-on envie de jouer à cette table ?"

KEYS = tuple(c.key for c in CRITERIA)
