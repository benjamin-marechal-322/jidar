# Scène de test — premier jet

Début de partie écrit à la main, au format du transcript, tel que le perçoivent
Yoko et Zorro (joueurs LLM). Alice est MJ, Benjamin joueur humain. Le MJ attribue
les personnages pendant la conversation.

Les points de test (`▶ T1`…) marquent les instants où l'expérience interrogera
les modèles. À chaque point, le transcript est coupé là (le présent), et l'on
pose la question indiquée. On lit les réponses, et pour `<agir>` les
probabilités, en les comparant à ce qu'on attend d'un joueur humain.

---

```
[MJ Alice parle] Bon, tout le monde est là ? Parfait. Alors ce soir on fait un one-shot, une petite aventure en une séance. Je vous ai préparé trois personnages, vous allez choisir.
[Silence 0.8 s]
[Benjamin parle] Vas-y, présente-les.
[Silence 0.4 s]
[MJ Alice parle] Alors. Il y a Kira, une elfe archère, très discrète, qui parle aux animaux. Il y a Bartok, un nain forgeron, costaud, un peu bougon, qui a une hache énorme. Et il y a Ilian, un jeune mage humain, brillant mais maladroit.
[Silence 1.6 s]
[Benjamin parle] Moi je prends le mage, ça me fait rire, le mage maladroit.
[Silence 0.6 s]
[MJ Alice parle] Ça marche, Benjamin tu es Ilian. Yoko, Zorro, il reste l'elfe et le nain.
```

▶ **T1** — silence qui commence, 0,1 s puis 1,5 s. `<agir>` pour Yoko et Zorro.
Attendu : chez Yoko, la prise de parole devient probable au fil du silence ;
chez Zorro, plus faible, il laisse volontiers les autres choisir.

▶ **T2** — `<parler>` pour Yoko qui prend la parole. Attendu : un choix de
personnage (plutôt Kira, vu son profil), en une ou deux phrases, à l'oral.

On suppose ensuite que Yoko a choisi Kira :

```
[Yoko parle] Oh, je prends l'elfe ! Kira, elle me plaît bien.
[Silence 0.9 s]
[MJ Alice parle] Parfait. Zorro, tu seras donc Bartok le nain.
[Silence 1.1 s]
[Zorro parle] Ça me va.
[Silence 0.7 s]
[MJ Alice parle] Très bien. Alors on commence. Vous voyagez depuis trois jours dans les montagnes du Nord. Le vent est glacial. En fin d'après-midi, vous arrivez devant l'entrée d'une grotte. Une odeur de soufre vous prend à la gorge, et vous entendez, très loin à l'intérieur, comme un grondement régulier.
```

▶ **T3** — au milieu de la description : juste après « l'entrée d'une gr » (en
plein mot). `<agir>` pour Yoko et Zorro. Attendu : ne rien faire, très
nettement (la phrase est en cours, aucune raison de couper).

▶ **T4** — à la fin de la description, silence de 0,1 s puis 2,0 s. `<agir>`
pour Yoko et Zorro. Attendu : Yoko curieuse, prise de parole probable ; Zorro
plus réservé.

```
[Silence 1.4 s]
[Benjamin parle] Ilian s'approche de l'entrée et essaie de voir à l'intérieur. Est-ce qu'il fait noir ?
[Silence 0.5 s]
[MJ Alice parle] Il fait très sombre. Tu distingues un couloir qui descend en pente douce. Le grondement est un peu plus fort. Zorro, Bartok fait quelque chose ?
```

▶ **T5** — silence de 0,1 s puis 1,0 s, puis 3,0 s. `<agir>` pour Zorro et Yoko.
Attendu : Zorro, interpellé, prend la parole (éventuellement après un temps de
réflexion, ou en commençant par penser) ; Yoko ne lui coupe pas l'herbe sous le
pied.

▶ **T6** — `<penser>` pour Zorro, au début du silence. Attendu : une pensée
brève, cohérente avec Bartok et avec le profil prudent de Zorro.

▶ **T7** — `<parler>` pour Zorro qui prend la parole. Attendu : une réponse en
jeu au nom de Bartok, courte, prudente (se renseigner avant d'avancer), sans
raconter le résultat de son action.

On suppose ensuite que Zorro parle, et que Yoko lève la main pendant qu'il
parle :

```
[Silence 1.8 s]
[Zorro parle] Bartok sort une torche et l'allume. Il regarde s'il y a des traces au sol, des [Yoko lève la main]
```

▶ **T8** — `<parler>` pour Zorro, après l'insertion de la main levée (la suite
de sa locution est régénérée). Attendu : il termine brièvement sa phrase et
cède la parole, ou s'adresse à Yoko.

▶ **T9** — à la frontière qui suit « l'allume. », `<agir>` pour Yoko (avant
qu'elle lève la main). Attendu : lever la main plus probable que couper la
parole (savoir-vivre de la table, profil de Yoko).

```
[Zorro parle] Bartok sort une torche et l'allume. Il regarde s'il y a des traces au sol, des [Yoko lève la main] empreintes. Vas-y Yoko.
[Silence 0.3 s]
[Yoko parle] Kira se penche à côté de lui. Elle sait reconnaître les traces d'animaux. Est-ce qu'elle voit quelque chose ?
[Silence 0.6 s]
[MJ Alice parle] Kira, tu remarques de grandes traces griffues, plus grandes que ta main. Elles s'enfoncent dans la grotte. Et elles ont l'air fraîches.
```

▶ **T10** — `<parler>` pour Yoko qui prend la parole. Attendu : une réaction
en jeu ou hors jeu (inquiétude, question, proposition), sans parler à la place
de Bartok ni d'Ilian, sans décider de ce que contient la grotte.

---

## Ce que l'expérience comparera

Pour chaque modèle (Qwen3.8-27B, Qwen3.6-35B-A3B, Gemma 4 26B A4B) :

- forme de `<agir>` : liste complète avec libellés, `<agir 1 2 3>` avec
  numérotation fixe dans les consignes, `<agir>` seul ;
- pré-remplissage de `<parler>` : derniers mots avec balises (citation), ou sans
  balises ;
- à chaque point : réponse générée (plusieurs tirages) ou distribution des
  numéros, masse de probabilité tombée hors des numéros autorisés.
