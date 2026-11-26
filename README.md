# GitTodo

Ce qu'il te reste à faire sur GitHub, dans la barre des menus macOS.

Dans la barre : la photo de ton compte, surmontée d'une pastille rouge qui compte ce qu'il y a à
faire. Un clic ouvre le détail, regroupé par nature d'action. Un clic sur une ligne ouvre la PR
au bon endroit.

L'app ne fait que lire. Elle n'écrit jamais rien sur GitHub.

```
  (photo) 9
  ┌──────────────────────────────────────────────────────────────┐
  │ ✉  ON ATTEND MA RÉPONSE (8)                                  │
  │      Ajoute la validation des paniers                        │
  │      backend#412 · @alice · depuis 3 h         ✉ 7   ✉ 1     │
  │ ◉  À REVIEWER (1)                                            │
  │      Expose les tarifs par transporteur                      │
  │      api#88 · @bob · depuis 1 h                ◉ 1           │
  │ ⑄  MES PR EN CONFLIT (1)                                     │
  │      Retire le code de compatibilité                         │
  │      front#210 · @moi · depuis 8 j             conflit       │
  │ ──────────────────────────────────────────────────────────── │
  │ ◷  MES PR EN ATTENTE DE REVIEW (1)                           │
  │ ✎  MES DRAFTS (3)                                            │
  │ ⑂  MES BRANCHES SANS PR (5)                                  │
  │ ──────────────────────────────────────────────────────────── │
  │ ↻  Actualiser   prochaine dans 14 s · 9 notification(s)      │
  │ ◉  Voir en tant que ▸                                        │
  │ ⚙  Réglages et mode d'emploi                                 │
  └──────────────────────────────────────────────────────────────┘
```

## Prérequis

- macOS 13 ou plus récent.
- Les outils de développement en ligne de commande : `xcode-select --install`. Sans eux, `make`
  n'est qu'un stub qui affiche une invite d'installation.
- Python 3.12 ou 3.13 installé par Homebrew (`brew install python@3.13`). PyObjC a besoin d'une
  installation *framework*, ce que fournit Homebrew.
- Un token GitHub avec les droits `repo` et `read:org` en lecture. Le plus simple est
  `brew install gh && gh auth login`, GitTodo réutilise alors le token de la CLI.
- Un compte administrateur, parce que l'installation écrit dans `/Applications`.
- Un dépôt sur `github.com`. GitHub Enterprise n'est pas géré, l'hôte de l'API est en dur dans
  `src/gittodo/github.py`.

Le `Makefile` cible `/opt/homebrew/bin/python3.13` par défaut. Sur une machine Intel, ou avec un
autre interpréteur, passe le chemin : `make install PYTHON=/usr/local/bin/python3.13`.

## Installation

```bash
make install
```

La cible construit `build/GitTodo.app`, le recopie dans `/Applications` et le lance. Le bundle
embarque ses dépendances Python et ne dépend plus du dépôt une fois installé, mais il embarque
aussi une copie de l'interpréteur, liée en dur au chemin exact de l'installation Homebrew qui l'a
construite, numéro de version compris. Deux conséquences : un `brew upgrade python@3.13` suivi
d'un `brew cleanup` casse l'app installée, il faut refaire `make install` ; et le bundle ne se
transporte pas d'un Mac à l'autre — non signé de surcroît, il serait mis en quarantaine ou se
fermerait aussitôt, sans rien afficher. Ce qui se donne, c'est le dépôt, et chaque poste refait
`make install`.

Forme du bundle, et pourquoi elle compte : l'exécutable principal **est** l'interpréteur Python,
et l'app démarre par une amorce `sitecustomize.py` posée dans ses paquets. Un exécutable qui
`exec` un autre binaire — script shell comme lanceur compilé — perd la place de son élément dans
la barre des menus sur macOS 26 : l'app tourne, sans erreur, et aucune icône n'apparaît. Trois
autres points sont nécessaires au démarrage, et le script de construction refuse de livrer sans
eux : l'exécutable re-signé sous l'identifiant du bundle, sans quoi Launch Services refuse le
lancement en erreur -54 ; `PYTHONPATH` dans l'`Info.plist`, parce que Launch Services démarre
l'interpréteur avec `argv=['']` et qu'il ne retrouve alors pas seul les paquets du venv ; et le
chemin d'installation cuit dans ce `PYTHONPATH`, ce qui veut dire que `build/*.app` n'est pas
lançable tel quel — c'est `make install` qui produit le bundle utilisable.

Pour que l'app démarre avec la session : menu **Lancer au démarrage**, qui écrit
`~/Library/LaunchAgents/fr.jsebire.gittodo.plist`.

Autres cibles du `Makefile` :

- `make print` : affiche en texte ce que le menu contiendrait, sans lancer d'interface.
- `make run` : lance depuis les sources, sans construire de bundle.
- `make restart`, `make stop` : relance ou arrête toute instance.
- `make uninstall` : retire l'app, le LaunchAgent, l'état local et le cache des photos.
- `make clean` : supprime `build/` et `.venv/`.

## Premier lancement

Le périmètre des recherches est vide par défaut, donc GitTodo interroge **tous** les dépôts que
ton token voit. Sur un compte qui en voit beaucoup, restreins-le : menu **Réglages et mode
d'emploi**, champ *Qualificateurs de recherche*, par exemple `org:mon-organisation`.

Deux réglages décident de ce que tu vois, et valent la peine d'un coup d'œil au premier
lancement. *Reviews nominatives seules*, actif par défaut : une review demandée à une équipe dont
tu fais partie n'entre pas dans « À reviewer », seules les demandes qui te nomment y vont.
*Qualificateurs de recherche* : sans `org:`, l'app n'a pas d'annuaire, donc « Voir en tant que »
n'a personne à proposer au-delà des gens croisés dans tes PR.

Le token est cherché dans cet ordre, au premier trouvé :

- le réglage `token_command`, une commande qui imprime un token sur sa sortie standard ;
- le trousseau macOS, service `gittodo` ;
- le fichier `~/.config/gittodo/token` ;
- la variable d'environnement `GITHUB_TOKEN`, sinon `GH_TOKEN` ;
- `gh auth token`, donc le compte de ton `gh auth login`.

Aucun token n'est stocké par l'app. Une PR dans un dépôt hors de portée du token n'existe pas
pour elle.

## Utilisation

- Clic sur une ligne : ouvre la PR ou le commentaire dans le navigateur.
- **⌥** maintenu : la ligne devient « Masquer », et l'élément disparaît jusqu'à sa prochaine
  activité sur GitHub. Le masquage est local, rien n'est écrit sur GitHub.
- **⌘** maintenu : la ligne devient « Copier le lien ».
- **⌘R** : actualise tout de suite.
- Une note douce de vibraphone sonne quand un compteur gagne un élément : une PR à traiter, une
  clôture faite par quelqu'un d'autre, et chaque nouveau message qui t'attend, même sur une PR
  déjà comptée. Une PR qui change seulement de section ou de couleur — mergée, fil résolu — ne
  sonne pas, ni une ligne qui s'efface un instant puis revient à l'identique, ni la première
  lecture. Le menu **Sons** la coupe. Le son est `src/gittodo/nouveau.wav`, fabriqué par
  `scripts/sons.py`.
- Le token peut se coller dans le champ **Token GitHub** de la fenêtre de réglages : ⌘V y
  fonctionne, le bouton au bout du champ le range dans le trousseau et l'essaie aussitôt, et le
  bandeau du bas dit le compte auquel il donne accès ou la raison du refus.
- Le point ● marque ce qui est arrivé depuis la dernière ouverture du menu.
- Le visage d'une ligne n'est pas toujours l'auteur de la PR : les métadonnées disent qui c'est et
  ce qu'il a fait, toujours sous la même forme — « créée par », « écrit par », « répondu par »,
  « refusée par », « approuvée par », « confiée à », « réponse attendue de », « mergée par »,
  « poussée par ». Tes propres PR disent « créée par @toi », comme les autres. Aucune ligne ne
  reste sans visage.
- Trois sortes de pastilles, et seulement trois. Chiffrée : elle prend la couleur de la ligne,
  rouge pour ce qu'il reste à faire, violet pour le suivi des PR clôturées et des fils résolus,
  grise sur une ligne informative — le nombre dit alors combien, pas quoi faire. État de la PR,
  sur toute ligne de PR : le glyphe, le mot et la couleur de GitHub, vert `ouverte`, gris `draft`,
  violet `mergée` ou rouge `fermée`, sans nombre. `prête`, en vert, remplace `ouverte` quand tu
  peux merger la PR (`mergeStateStatus` à `CLEAN`) : review du code owner rendue, contrôles
  obligatoires passés, sans conflit ni refus. Une review que tu peux contourner au merge — celle
  du front, que le ruleset « dev can bypass review » exige — n'est pas attendue : seul le REST du
  ruleset le dit (`current_user_can_bypass`), relu chaque heure. Drapeau d'état : gris, sans nombre.
- « Mes PR à merger » repose sur ce même verdict de GitHub. Une PR approuvée et verte que GitHub
  bloque encore passe dans « Mes PR approuvées mais bloquées » quand c'est à toi d'agir : un
  contrôle obligatoire jamais lancé sur son dernier commit — `e2e deployment` sur backend, par
  `/run-e2e` — ou une review manquante sans demande en cours, celle d'un code owner qui n'a que
  commenté par exemple.
- Le délai « depuis X » prend la couleur de la pastille de la ligne, et reste gris quand la ligne
  ne compte rien.
- Titre, métadonnées et trajet s'ajustent à une même largeur, mesurée en points. Dans les
  métadonnées, le dépôt, numéro de PR compris, et le délai passent toujours entiers. Les autres
  segments ont chacun un plancher et un plafond, et un ordre d'importance : la personne, l'état
  d'une branche, l'acteur d'une clôture, puis le texte libre des autres lignes (pannes, variantes
  ⌥ et ⌘). Un segment ne s'affiche que s'il a la place de son plancher, ou de tout son texte s'il est
  plus court. Les plus importants grandissent d'abord jusqu'à leur plafond, et la place qui reste
  encore va à ceux que leur plafond a coupés. L'acteur d'une clôture, que la pastille d'état dit
  déjà, ne vient qu'en complément : il n'entre que dans la place que les autres laissent une fois
  servis, sans jamais les rogner.
- Le bouclier jaune, devant le nom de la branche, marque une PR, ouverte ou clôturée, soumise à la
  review d'un code owner : une règle de la branche visée l'exige, et la PR touche un fichier que
  CODEOWNERS attribue. Plein tant qu'un fichier possédé n'a l'approbation d'aucun de ses
  propriétaires, vide et coché une fois que chacun l'a. Il tient cette ligne parce que la
  protection porte sur la branche visée. L'app rejoue CODEOWNERS sur les fichiers modifiés, une
  fois par commit : GitHub retire sa demande dès qu'un avis est rendu, et ne dit nulle part si un
  code owner a approuvé.
- Une review que tu peux contourner n'empêche pas `prête`, même quand une règle exige un code
  owner : si la PR ne touche aucun fichier possédé, cette exigence est tenue d'office. C'est le
  cas des PR d'integrations qui ne touchent ni `/framework` ni les autres chemins de paulfab.
- Après un merge sur sa branche cible, GitHub recalcule si une PR est en conflit, et si elle peut
  être mergée, et ne répond rien le temps du calcul. La PR garde alors son dernier état connu
  jusqu'au verdict : sans cela, « Mes PR en conflit » et « Mes PR à merger » clignotaient à chaque
  merge sur main.
- Une PR ne paraît qu'une fois, dans sa catégorie la plus forte — celle qui vient le plus haut
  dans le menu. Une PR en conflit dont un message attend ta réponse est *une* PR à traiter, pas
  deux : elle se lit dans « On attend ma réponse », et son étiquette rouge « conflit » l'y suit.
  Sans cette règle, elle compterait deux fois dans la pastille pour un seul geste. Seule
  exception, « Écrit dans des fils résolus » : sa ligne disparaît une fois lue, et la PR garde la
  sienne ailleurs pour ne pas partir avec elle.
- Dans un titre de section, un compte suivi d'un `+` est un plancher : la liste est écrêtée.
  Sans `+`, le compte est exact, même s'il tombe pile sur le plafond. La pastille de la barre, elle, ne porte jamais de `+` : elle donne le nombre, et c'est
  le menu qui nomme ce qui a été écrêté.
- Une ligne qui compte n'est jamais escamotée par l'écrêtage. Une section d'action n'est donc pas
  écrêtée du tout, puisque chacune de ses lignes compte. Seules les sections informatives sont
  bornées, et si l'une de leurs lignes compte encore, elle est rattrapée en fin de section, sous
  la ligne « N de plus, non affichés ». L'ordre des autres ne bouge pas.
- Un anneau se remplit autour de la photo, dans le sens horaire, jusqu'au prochain cycle : le
  délai avant la prochaine lecture se voit sans ouvrir le menu.
- Une pastille violette en bas à gauche de la photo suit ce que GitHub tient pour clos : les PR
  sorties du périmètre ouvert — messages restés sans réponse dessus, et clôtures faites par
  quelqu'un d'autre — et les messages non acquittés des fils résolus. Les clôtures, et les fils
  résolus des PR d'autrui, décomptent quand tu ouvres la ligne. La pastille rouge, en haut à
  droite, ne concerne que les PR ouvertes et les fils encore ouverts.
- Une clôture ne compte que tant qu'elle est joignable : au-delà de *Clôtures qui comptent*
  (sept jours par défaut), ou repoussée hors des lignes affichées par des clôtures plus récentes,
  elle reste dans l'histoire sans peser. Sans cette borne, un compte qu'aucune ligne visible ne
  porte plus ne pourrait plus s'éteindre.
- Un message resté sans réponse, lui, ne s'éteint pas avec le temps : une PR clôturée suit
  exactement les mêmes règles qu'une PR ouverte, la date du merge n'entrant pas en jeu. Une
  demande posée juste avant la clôture attend autant qu'une autre — c'est même celle qu'on manque.
  Une PR fermée qui en porte un reste lue au-delà de la fenêtre des clôturées : sortie des
  recherches faute d'activité, elle est relue directement, par son identifiant, jusqu'à
  l'acquittement. Une app neuve, ou dont l'état a été effacé, balaie une fois les clôturées des
  180 derniers jours pour retrouver celles qui étaient déjà sorties de la fenêtre (26 s, environ
  200 points, à part du cycle).
  Les gestes qui l'acquittent dépendent de l'endroit : sur un fil de code, répondre ou réagir d'un
  emoji ; dans la discussion générale, où il n'y a aucun fil à résoudre, réagir ou répondre **en
  citant** le message. Reprendre la parole sans citer n'acquitte rien : une liste
  plate ne dit pas à quoi on répond. Sur un fil de code, une réaction acquitte, comme une
  réponse, tout ce qui la précède : réagir au dernier message d'une salve suffit. Dans la
  discussion générale, elle n'acquitte que son message. Seuls 👍 et 👎 comptent par défaut
  (`acknowledge_reactions`) : un 👀 dit qu'on a vu, pas qu'on a tranché.
- Résoudre un fil le sort du rouge sans rien acquitter : GitHub ne date pas la résolution, donc
  rien ne dit qu'un message l'a précédée. Les messages d'autrui que rien n'acquitte depuis ta
  dernière intervention — tout le fil si tu n'y as jamais parlé — comptent en violet, dans
  « Écrit dans des fils résolus » : GitHub replie ces fils, un par un, et c'est là qu'un message
  passe inaperçu. Ce qui les éteint dépend de la PR. Sur celle d'un autre, les ouvrir suffit :
  l'auteur qui répond et résout a clos le point, ce n'est pas une question qui t'attend. Chaque
  clic ouvre le plus ancien pas encore ouvert et n'éteint que lui. Sur la tienne, il peut s'agir
  de quelque chose à traiter : seuls une réponse ou une réaction les éteignent, comme un message
  sur une PR clôturée. Réagir 👍 avant de résoudre t'évite l'un comme l'autre. Ce que tu as écrit
  en dernier dans un fil résolu, en revanche, n'attend plus personne.
- Un commentaire de review laissé en brouillon ne compte pas comme une réponse : tant que la revue
  n'est pas soumise, GitHub ne le montre qu'à toi. Le prendre pour de la parole ferait taire un
  fil où l'autre attend toujours.

Le menu se met à jour pendant qu'il est ouvert, sans qu'il faille le refermer.

Une seule instance tourne à la fois, garantie par un verrou sur
`~/Library/Application Support/GitTodo/gittodo.lock`.

## La couleur de l'app

GitTodo est violet, [LinearTodo](https://github.com/Joris-SEBIRE/lineartodo) est bleu. La couleur porte l'anneau du prochain
cycle, le compteur animé qui le remplace pendant une lecture, les titres de section — icône et
texte — et les titres de la fenêtre de réglages. Le suivi des PR clôturées et des fils résolus,
lui, prend le violet dont GitHub colore un merge : compte secondaire, nombres de la ligne et état
de la PR dans la même teinte. Le rouge dit l'urgence, sauf sur une PR fermée sans merge, où il dit
la fin de la PR comme GitHub le fait ; le vert d'une PR ouverte et le gris d'un draft ne servent
qu'à son état, comme sur GitHub. La section des pannes garde la couleur de son niveau : là,
l'alerte passe devant l'identité.

## Réglages

Menu **Réglages et mode d'emploi**. La fenêtre contient les deux : à gauche un formulaire pour
tous les réglages, à droite le mode d'emploi complet, alimenté par les valeurs de ton
installation.

Les réglages sont écrits dans `~/.config/gittodo/config.json`, relu à chaud. Le fichier se
complète seul quand une option apparaît.

**Chaque ligne s'enregistre seule.** Tant qu'elle vaut ce qui est sur le disque, elle ne porte
rien. Modifiée, un bouton paraît au bout de son champ, et la valeur enregistrée se rappelle en
dessous — ce qu'on s'apprête à remplacer. Enregistrée, un trait vert passe sous le champ et une
coche reste à sa place, jusqu'à la modification suivante. Le second bouton, à gauche, revient à la
valeur d'origine. À l'ouverture, la fenêtre montre le fichier, jamais un brouillon abandonné.

Le mode d'emploi de la fenêtre va plus loin que ce README : les vingt et une sections du menu une
par une, les règles de comptage et d'anti-doublon, le coût en quota de chaque requête, et les
valeurs réelles de ton installation.

## Ce que l'app écrit sur ta machine

- `~/.config/gittodo/config.json` : tes réglages.
- `~/Library/Application Support/GitTodo/state.json` : éléments masqués, vus et ouverts, PR de
  la dernière lecture, et PR fermées dont un message attend encore. L'effacer revient à une app
  neuve : les lignes masquées ou ouvertes reviennent, et le balayage des 180 derniers jours repart
  une fois.
- `~/Library/Application Support/GitTodo/status.json` : ce que la barre affiche, utile au
  diagnostic.
- `~/Library/Application Support/GitTodo/errors.log` : les pannes et leur pile.
- `~/Library/Caches/GitTodo/avatars/` : les photos de profil, gardées quatorze jours.
- `~/Library/LaunchAgents/fr.jsebire.gittodo.plist`, seulement si tu actives le lancement au
  démarrage.

`make uninstall` décharge le LaunchAgent puis retire l'app, le LaunchAgent, l'état local et le
cache des photos. Seul `~/.config/gittodo/` reste, pour ne pas perdre tes réglages.

## À qui l'app parle

- `api.github.com`, avec ton token : c'est la seule destination qui le reçoit.
- `avatars.githubusercontent.com`, sans token, pour les photos de profil.
- `www.githubstatus.com`, sans token, uniquement quand une requête a échoué, pour savoir si la
  panne vient de GitHub.

GitTodo n'émet aucune écriture sur GitHub : pas de mutation GraphQL, aucun verbe HTTP d'écriture.
Les seules requêtes sont des recherches de PR, la boîte des notifications, l'activité des dépôts
et les branches. Ouvrir une PR depuis le menu la marque lue côté GitHub, parce que c'est ton
navigateur qui la charge.

## Prudence avec une configuration reçue de quelqu'un d'autre

Deux réglages font exécuter un programme : `token_command`, la commande qui imprime un token, et
`gh_path`, le chemin de la CLI GitHub. N'importe quoi placé là sera exécuté avec tes droits. Ne
recopie pas un `config.json` venu d'ailleurs sans avoir lu ces deux champs.

## Quand ça va mal

- Un triangle d'avertissement apparaît en haut à gauche de la photo dès qu'une source ne répond
  plus, dans le coin que les deux comptes n'occupent pas : il ne masque donc jamais un nombre, il
  dit que ces nombres datent. Le menu
  ouvre alors une section qui nomme la source, l'erreur, depuis quand, et ce que cela fausse.
  Trois niveaux : jaune quand rien n'est cassé chez GitHub mais que l'app ne peut plus tout lire,
  orange quand une source échoue alors que l'API répond encore à une requête minimale — GitHub
  est lent, ou coupe une requête —, rouge quand GitHub annonce un incident majeur ou que l'API ne
  répond plus du tout.
- `make print` reproduit le contenu du menu en texte, sans interface.
- `PYTHONPATH=src .venv/bin/python -m gittodo --print --as <login>` montre ce que verrait un
  collègue.
- `errors.log` et `status.json` disent le reste. Ils contiennent les noms de tes dépôts et ton
  login GitHub : relis-les avant de les joindre à une issue publique.

Si l'icône disparaît de la barre alors que l'app tourne, c'est que macOS l'a reléguée hors écran
faute de place. Réduis sa largeur avec le réglage *Format de l'élément*, ou ⌘-glisse l'icône vers
la droite. `status.json` donne la géométrie réelle de l'élément, ce qui permet de trancher entre
une icône absente et une icône hors écran.

## Architecture

- `src/gittodo/app.py` : élément de barre, menu, minuteries, rendu.
- `src/gittodo/engine.py` : règles de déduction, à partir de l'état des PR.
- `src/gittodo/github.py` et `queries.py` : appels GitHub et requêtes GraphQL.
- `src/gittodo/models.py` : types, sections, ordre d'affichage.
- `src/gittodo/settings.py` et `help.py` : formulaire des réglages et mode d'emploi.
- `src/gittodo/branches.py` : branches distantes sans PR.
- `src/gittodo/state.py`, `config.py`, `avatars.py`, `formatting.py`, `launchagent.py` : état
  local, réglages, photos, mise en forme des durées, lancement au démarrage.

`engine.py` ne connaît ni AppKit ni le réseau : il transforme des PR en lignes à afficher, ce qui
permet de le vérifier avec `make print`.

## Support

Version 1.0.0. Interface en français uniquement. Le bundle n'est ni signé ni notarisé : il est
construit sur ta machine, donc macOS ne le met pas en quarantaine, mais il ne se distribue pas
tel quel.

## Marques

Projet personnel, sans aucun lien avec GitHub ni son approbation. « GitHub » et son logo
appartiennent à leur propriétaire ; ce dépôt n'utilise que son API publique, en lecture.

## Licence

MIT, voir `LICENSE`.
