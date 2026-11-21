# Expérience : où le tokenizer place les espaces

But : savoir si le tokenizer du modèle servi attache l'espace au début du
token qui suit (« ▁mot », « Ġmot ») ou à la fin du précédent, pour choisir où
couper le pré-remplissage et les morceaux tokenisés à part (conception 7.3).

## Lancer

Serveur lancé (`doc/serveurs.md`), depuis la racine du dépôt :

```
python exps/tokenisation/espaces.py [--url http://localhost:30000]
```

## Ce qui est mesuré

Le découpage en tokens de quelques textes (avec ou sans espace finale, une
balise, un marqueur), par `/tokenize` et `/detokenize` du serveur.

## Résultat (13 novembre 2026, Gemma 4 26B A4B)

Le tokenizer attache l'espace au début du token (`'Je' | ' pense' | ' que'`) ;
« que » et « que » précédé d'une espace sont deux tokens différents, et un
texte qui finit par une espace se termine par un token espace isolé. Le
pré-remplissage finit donc à la fin d'un mot, sans espace, et le transcript
est tokenisé mot par mot, chaque mot avec les blancs qui le précèdent
(détail : `exps/qualite_jeu/README.md`, « Espaces »).
