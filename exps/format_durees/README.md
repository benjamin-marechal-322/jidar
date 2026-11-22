# Expérience : durées de silence avec un point ou une virgule

But : depuis le 21 novembre 2026, le transcript écrit les durées de silence
avec une virgule (`[Silence 2,3 s]`), comme l'état présent de `<agir>`.
Les mesures de qualité de `exps/qualite_jeu` avaient été faites avec un
point. Ce changement modifie-t-il les décisions du modèle ?

## Lancer

Serveur lancé (`doc/serveurs.md`), depuis la racine du dépôt (ou par le
relais) :

```
python exps/format_durees/compare.py
```

Le script vide le cache du serveur avant les deux premiers passages : pas
pendant une partie.

## Ce qui est mesuré

Les tests de discipline (`exps/qualite_jeu/discipline.py`, textes de
référence de `data/`), joués trois fois, tout le reste identique :

1. durées écrites avec un point, cache de préfixe vidé avant ;
2. durées écrites avec une virgule, cache vidé avant ;
3. témoin : avec un point de nouveau, sans vider le cache, que le passage
   précédent a rempli.

Les probabilités dépendent de l'état du cache (`doc/service-llm.md` § 9) :
le témoin donne l'écart dû au seul cache, auquel comparer celui de la
virgule. Le script affiche, pour chacune des deux comparaisons au premier
passage, les lignes de résultat qui diffèrent (probabilité d'agir sur la
fenêtre, actions par frontière, frises des exercices minutés) et leur
nombre.

## Résultats

Mesuré le 23 novembre 2026 (Gemma 4 26B-A4B NVFP4, serveur de référence de
`doc/serveurs.md`, cache en fp8), sur 184 lignes de résultat :

| Comparaison au point, cache vidé | Lignes différentes |
| --- | --- |
| virgule, cache vidé | 61 |
| point, cache rempli (témoin) | 59 |

Les écarts de la virgule sont nombreux et parfois grands (D5 : Vera
interrompt avec 0,95 puis 0,06 ; D1b : Walter lève la main avec 0,11 puis
1,00), mais le témoin, sans rien changer au texte, en montre autant et
d'aussi grands (D1b : Walter 0,11 puis 0,99 ; D1d : Zorro 1,00 puis 0,79).
L'effet du format, s'il existe, se perd dans la dépendance au cache : rien
ne justifie de revenir au point. Une mesure plus fine demanderait le mode
déterministe du serveur (`doc/service-llm.md` § 9), bien plus lent.

Le passage avec la virgule a donné deux fois le même résultat (61 lignes,
les mêmes écarts) : à cache vidé, le jeu de tests est reproductible.
