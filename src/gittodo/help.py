"""Panneau « Comment ça marche ? » : le mode d'emploi complet, dans l'app.

Le texte est volontairement autoportant. Quelqu'un qui n'a jamais vu GitTodo doit pouvoir
comprendre d'où viennent les informations, avec quel compte, et comment tout se règle. Les
valeurs propres à l'installation (compte, origine du token, périmètre, chemins) y sont
injectées, pour que le panneau décrive la réalité et pas un exemple.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import objc
from Cocoa import (
    NSAttributedString,
    NSBackingStoreBuffered,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSFontWeightRegular,
    NSFontWeightSemibold,
    NSForegroundColorAttributeName,
    NSMakeRect,
    NSMakeSize,
    NSMutableAttributedString,
    NSBox,
    NSBoxSeparator,
    NSMutableParagraphStyle,
    NSObject,
    NSParagraphStyleAttributeName,
    NSScrollView,
    NSTextView,
    NSView,
    NSViewHeightSizable,
    NSViewMaxXMargin,
    NSViewMinYMargin,
    NSViewWidthSizable,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
)

from . import IDENTITY_TINT, settings
from .config import CONFIG_PATH, STATE_PATH, Config
from .models import GROUPS, ORDER

# Deux volets : le formulaire tient dans une colonne étroite, le texte a besoin de largeur.
FORM_WIDTH = 380.0
DOC_WIDTH = 620.0
BAR_HEIGHT = 34.0
BAR_INSET = 14.0

TEXT = """
# GitTodo

Ce qu'il te reste à faire sur GitHub, dans la barre des menus. **Lecture seule** : aucune \
écriture sur GitHub.

## Cette installation

- Compte observé : {identity}
- Token fourni par : {token}
- Périmètre : {scope}
- Réglages : `{config}`
- État local : `{state}`
- Version {version}, code du {built}

## Compte et token

Aucun token n'est stocké. L'app en cherche un dans cet ordre, et s'arrête au premier trouvé.

- `token_command` : une commande qui imprime un token
- le trousseau macOS, service `{service}`
- le fichier `{token_file}`
- `GITHUB_TOKEN`, sinon `GH_TOKEN`
- `gh auth token`, donc le compte de ton `gh auth login`

Droits utilisés : `repo` et `read:org`, en lecture. Une PR dans un dépôt hors de portée du \
token n'existe pas pour l'app.

Pour en poser un sans passer par `gh`, colle-le dans le champ **Token GitHub** du formulaire, à \
gauche : ⌘V y fonctionne — cette fenêtre route elle-même les raccourcis d'édition, une app sans \
barre de menus n'en ayant pas d'autre moyen. Le bouton au bout du champ le range dans le \
trousseau, l'essaie aussitôt auprès de GitHub, et le bandeau du bas dit ce qui s'est passé : le \
compte auquel il donne accès, ou la raison du refus. La coche ne reste que si le token a été \
accepté. La lecture repart alors avec lui, sans relancer l'app ; le champ se vide après coup, et \
rien n'est écrit dans le fichier de réglages.

## Sources

- PR : six recherches `is:open is:pr`, une requête GraphQL chacune, lancées en parallèle, sur \
`author:`, `user-review-requested:`, `commenter:`, `reviewed-by:`, `assignee:` et `mentions:`, de \
`max_per_search` PR chacune. Groupées, elles se suivaient côté GitHub, et un jour où sa recherche \
est lente le total passait les dix secondes au-delà desquelles GitHub coupe une requête (502, \
504). La recherche rend aussi, ces jours-là, des listes partielles sans erreur : une recherche qui \
rend moins que le compte qu'elle annonce est relancée. Une PR de la lecture précédente qu'une \
recherche ne rend plus garde cette source si la PR elle-même la confirme : son auteur pour tes \
PR, la demande de review en cours pour « À reviewer » ; on ne cesse pas d'avoir commenté ou \
reviewé ; une assignation ou une mention tient trois lectures. Absente de toutes les recherches, \
elle est relue directement, par son identifiant ; fermée ou mergée, elle sort des PR ouvertes, et \
paraît aux clôturées à leur prochaine lecture si elle y a sa place. Une recherche qui déborde est lue au-delà dans une requête \
d'appoint, trente PR au plus toutes recherches confondues, les tiennes d'abord : elle ne coûte \
que les PR manquantes — deux points pour trois, vingt au pire — et rien quand aucune ne déborde. \
Triées par mise à jour, ce sont les PR en sommeil, un vieux draft par exemple, qui sortaient \
sinon du menu. Chaque PR remonte ses \
`reviewThreads` avec `isResolved`, ses `comments`, ses `reactionGroups`, ses `reviews`, plus \
`mergeable`, `statusCheckRollup`, `reviewRequests`, `headRefName` et `baseRefName`. Les fils \
viennent dans l'ordre de leur ouverture, trente par PR : au-delà, sur une PR très commentée, ce \
sont les derniers ouverts — une revue de la veille, quatorze fils d'un coup — et leur suite est \
lue à part, en ne demandant que les fils manquants (un point pour quatorze). Les revues \
sont lues loin — cinquante, et c'est gratuit : chaque commentaire en ligne en crée une, et une \
approbation poussée hors de la fenêtre ferait sortir la PR de « Mes PR à merger » sans que rien \
n'ait bougé. Au-delà, le menu le dit en bas
- Mentions : deux sources. La recherche `mentions:` porte les PR ouvertes et survit à la \
lecture, mais GitHub n'y indexe que la description et les commentaires généraux, pas les \
commentaires de revue en ligne. `GET /notifications` (raisons `mention` et `team_mention`) \
rattrape le reste : commentaires de revue, issues ouvertes, mentions d'équipe. Un sujet fermé \
ou mergé en est écarté comme partout ailleurs, ainsi que le draft de quelqu'un d'autre. Cette \
boîte est celle du token, donc rien en mode « voir en tant que », elle est lue sur cinq pages \
de cent au plus et le menu signale la troncature au-delà, et l'API ne donne ni auteur ni \
numéro : `resolve_mentions()` les complète en une requête d'alias pour tout le lot. Ouvrir la \
PR la marque lue côté GitHub et la retire de cette seconde source
- PR clôturées : deux recherches `is:closed`, sur `author:` pour l'histoire de tes PR et \
`involves:` pour ce qui s'y dit après, une requête chacune, lancées en parallèle et mesurées \
ensemble à 33 points pour cinquante de chaque, sur leur propre cadence. Une clôture absente \
d'une lecture est gardée tant qu'elle reste dans la fenêtre, la liste pouvant être partielle, et \
une PR fermée qui porte encore un message en attente est relue directement, par son identifiant, \
au-delà de la fenêtre et jusqu'à l'acquittement. Une app neuve, ou dont l'état a été effacé, \
balaie une fois les clôturées des 180 derniers jours, dans son propre fil, pour retrouver celles \
qui en étaient déjà sorties. Une demande restée ouverte sur une PR déjà mergée ne se voit \
nulle part ailleurs, et `involves:` étant triée par date de mise à jour, un message neuf ramène \
de lui-même sa PR dans la fenêtre. Les messages sont lus aussi loin que sur une PR ouverte, \
parce que c'est gratuit et que c'est là que ça se joue : une demande sans réponse se cachait au \
douzième message d'une discussion. Les fils de code, eux, coûtent deux points chacun, et les \
lire au-delà des quinze plus récents n'a rien trouvé de plus à la mesure : le quota vaut mieux \
ailleurs. Ce qui n'a pas été lu est dit en bas du menu, jamais escamoté. Elles portent déjà `mergedBy` et l'acteur de la fermeture, lu dans la timeline faute de \
`closedBy`, donc aucune requête de détail n'est nécessaire. `review-requested:` est écartée à la \
mesure : 357 PR fermées y remontent sur trente jours, presque toutes par du bruit administratif
- Branches : `GET /repos/{{dépôt}}/activity?actor=` donne qui a poussé, \
`refs(refPrefix: "refs/heads/")` énumère les branches, `pullRequests(headRefName:)` donne l'état \
de leurs PR, `Ref.compare` l'écart à la branche par défaut
- Photos de profil : cache disque de quatorze jours

## Rythme

`rateLimit` accorde 5 000 points par heure. La requête complète des PR en coûte une quarantaine.

- toutes les 20 s (`refresh_seconds`), une sonde à 1 point lit `id` et `updatedAt` de la \
première page des mêmes recherches. Rien de nouveau — ni PR inconnue, ni date qui bouge — et le \
cycle s'arrête là : une PR absente de la sonde ne compte pas, la liste pouvant être partielle. \
Une PR plus loin qui bouge remonte d'elle-même en tête, et la requête complète forcée relit le reste
- PR inconnue ou date qui bouge : requête complète
- toutes les 60 s au plus tard (`full_refresh_seconds`), requête complète forcée. Une réaction \
et un `isResolved` ne changent pas `updatedAt`, la sonde ne peut pas les voir
- chaque cycle revalide aussi l'affichage, branches comprises. Une branche supprimée sort en 20 s
- toutes les 5 min (`branch_refresh_seconds`), découverte des branches, dans son propre thread
- ⌘R relance tout, sans passer par la sonde : les PR, les non-lues, les branches et les \
clôturées. Ces trois dernières ont leur propre cadence, lente ; les réarmer est tout l'intérêt \
du bouton, puisqu'on appuie dessus juste après avoir répondu, résolu ou poussé
- sous 800 points restants, le rythme passe à 2 min et le menu le signale

Le menu se met à jour pendant qu'il est ouvert.

## Quand GitHub répond mal

Un triangle d'avertissement apparaît en haut à gauche de la photo, et une section en tête du menu \
dit quelle source ne répond pas, depuis quand, et ce que cela fausse. Les deux comptes restent \
affichés dans leurs coins, le rouge en haut à droite et le violet en bas à gauche : le triangle \
occupe le troisième coin, sans jamais en masquer un — c'est lui qui dit que les nombres datent. \
Chaque ligne ouvre `githubstatus.com`.

Trois niveaux, du plus bénin au plus grave, à la couleur du triangle et au titre de la section :

- jaune, « données incomplètes » : rien n'est cassé chez GitHub, mais l'app ne peut plus tout \
lire. Quota épuisé, ou droits refusés au token
- orange, « GitHub répond mal » : une source, celle des PR comprise, tombe en erreur serveur ou \
reste injoignable alors que l'API répond encore à une requête minimale, ou GitHub annonce un \
incident `minor`. Une recherche lente ou une requête coupée n'est pas une panne
- rouge, « GitHub en panne » : GitHub annonce un incident `major` ou `critical`, ou l'API ne \
répond plus du tout, même à une requête minimale

Le niveau croise nos propres échecs avec la gravité publiée par GitHub. Quand quelque chose \
échoue, et seulement dans ce cas, l'app lit `githubstatus.com/api/v2/status.json` au plus une \
fois toutes les deux minutes, sans jeton puisque c'est un autre hôte que l'API, et affiche la \
phrase officielle. Chaque nature d'échec a son remède : `quota épuisé` repart au réarmement \
horaire, `refusé` demande des droits au token, `erreur serveur` et `réseau injoignable` \
s'attendent. Une source auxiliaire qui tombe ne fait plus perdre le reste du cycle : les PR \
restent affichées, et le dernier balayage connu est conservé.

## Sections

Les premières attendent un geste et comptent dans la pastille rouge de la barre. Les suivantes \
non. Ce que GitHub tient pour clos, une PR sortie du périmètre ouvert ou un fil résolu, compte à \
part, dans la pastille violette : les deux sommes valent chacune leur badge, et ne se mélangent \
jamais.

### À faire

{actions}

### Pour information

{waiting}

## Règles

- un commentaire de code et un commentaire général sont un même objet, un message. Tous ceux \
d'une PR tiennent sur une ligne, sauf ceux des fils résolus, qui ont la leur dans « Écrit dans \
des fils résolus »
- un fil de code est une conversation : y répondre répond au fil, et ce qui suit ta dernière \
intervention reste en attente. La discussion générale est une liste plate : seule une citation \
à chevrons, celle que GitHub écrit avec « Quote reply », y marque un message comme traité. \
Reprendre la parole sans citer ne clôt rien, et une commande de bot comme `/run-e2e` n'est pas \
une prise de parole
- résoudre un fil le sort du rouge sans rien acquitter, parce que GitHub ne date pas la \
résolution : `PullRequestReviewThread` n'a pas de `resolvedAt`, et ni la timeline ni le flux \
d'événements ne la mentionnent. Rien ne dit donc qu'un message l'a précédée. Les messages \
d'autrui que rien n'acquitte depuis ta dernière intervention — tout le fil si tu n'y as jamais \
parlé — comptent en violet, dans « Écrit dans des fils résolus » : GitHub replie ces fils, un \
par un, et c'est là qu'un message passe inaperçu. Sur la PR d'un autre, les ouvrir suffit, \
l'auteur qui répond et résout ayant clos le point : chaque clic ouvre le plus ancien pas encore \
ouvert et n'éteint que lui. Sur la tienne, il peut s'agir de quelque chose à traiter : seuls une \
réponse ou une réaction les éteignent, comme sur une PR clôturée. Réagir 👍 avant de résoudre \
évite l'un comme l'autre. Ce que tu as écrit en dernier dans un fil résolu, en revanche, \
n'attend plus personne
- une citation désigne le message dont elle reprend le plus de lignes. Chaque bloc de lignes \
citées se lit à part : une réponse qui cite deux messages, l'un après l'autre, répond aux deux. \
Si deux messages \
correspondent autant l'un que l'autre, aucun n'est acquitté : mieux vaut deux lignes en attente \
qu'une demande effacée par erreur. Une réaction les départage
- être nommé met dans la conversation : un message qui écrit `@toi` attend ta réponse même si tu \
n'as jamais parlé dans cette PR. Seuls les messages qui te nomment comptent alors, pas la suite \
de l'échange, et un `@toi` dans un bloc de code ou dans une citation n'en est pas un
- une review demandée ou une assignation passe devant la mention : elle dit mieux ce qu'on \
attend. La section « On m'a nommé » ne garde que ce qu'aucune conversation visible ne porte, la \
description de la PR au premier chef
- une réaction posée sur un message le sort du compte : un point acté n'attend plus rien. Sur \
un fil de code, elle acquitte aussi tout ce qui la précède, comme une réponse : réagir au \
dernier message d'une salve suffit. `acknowledge_reactions` fixe lesquelles, 👍 et 👎 par défaut, parce qu'un refus est une réponse. \
Pas 👀, qui dit qu'on a vu et non qu'on a tranché
- un commentaire de review resté en brouillon n'est pas de la parole : tant que la revue n'est \
pas soumise, GitHub ne le montre qu'à son auteur. Le compter ferait taire un fil où quelqu'un \
attend toujours ma réponse, alors que personne n'a rien reçu
- après un merge sur la branche visée, GitHub recalcule `mergeable` et répond `UNKNOWN` le temps \
du calcul : la PR garde son dernier état connu, en conflit ou non, jusqu'au verdict. Sans cela, \
« Mes PR en conflit » et « Mes PR à merger » clignotaient à chaque merge sur la branche cible
- une PR ne paraît qu'une fois, dans sa catégorie la plus forte, celle qui vient le plus haut \
dans le menu. Une PR en conflit dont un message attend ta réponse est une PR, pas deux choses à \
faire : elle se lit dans « On attend ma réponse », et son étiquette rouge « conflit » l'y suit. \
Sans cette règle elle compterait deux fois dans la pastille pour un seul geste. Seule exception, \
« Écrit dans des fils résolus » : sa ligne disparaît une fois lue, et la PR garde la sienne \
ailleurs pour ne pas partir avec elle
- rien n'est compté deux fois. « À reviewer » cède devant un message en attente, un avis déjà \
rendu, ou `mergeable: CONFLICTING`. « Mes PR à merger » attend que les messages soient \
traités. « Mes PR sans reviewer » se tait sur une PR bloquée
- les pastilles chiffrées d'une ligne somment à sa pastille, les lignes au total de leur \
section, les sections d'action à la pastille de la barre. `_item()` déduit le poids de la \
décomposition
- le titre d'une section qui regarde une fenêtre de temps la porte, écrite comme les délais des \
lignes : deux plus grandes unités consécutives, donc « 1 mois » pour trente jours réglés
- dans un titre de section, un compte suivi d'un `+` est un plancher, pas un total : la liste est \
écrêtée. Sans `+`, le compte est exact, y compris \
quand il tombe pile sur le plafond. La pastille de la barre ne porte jamais de `+` : à sa taille \
il ne se lirait pas, et il resterait allumé en permanence dès que la boîte des non-lues est \
écrêtée. C'est le menu qui nomme la source écrêtée, en bas
- jamais affiché : une PR hors `is:open`, le draft d'un autre, une branche dont la PR est \
`MERGED` sans commit en avance, une branche avec une PR `OPEN`, la branche par défaut

## Une ligne

Photo de la personne concernée, ou l'icône de la section à défaut, surmontée du nombre de \
notifications. Toutes les vignettes font la même largeur, sinon les titres ne s'aligneraient \
plus d'une ligne à l'autre. Puis le titre de la PR. Puis des métadonnées constantes : dépôt et \
numéro, **qui est sur la photo et ce qu'il a fait**, délai, pastilles d'état. Puis \
`headRefName → baseRefName`, qui révèle les PR empilées. Les trois lignes s'ajustent à la même \
largeur. Dans les métadonnées, le dépôt, numéro de PR compris, et le délai passent entiers. Les \
autres ne s'affichent que s'ils ont la place de leur plancher, ou de tout leur texte s'il est \
plus court, puis grandissent par ordre d'importance — personne, état de la branche, acteur de la \
clôture — jusqu'à leur plafond, et au-delà s'il reste de la place. L'acteur de la clôture ne \
vient qu'en complément, dans la place que les autres laissent, sans les rogner.

Le visage n'est pas toujours celui de l'auteur, et la ligne le nomme toujours de la même façon : \
ce qui a été fait, puis par qui. « créée par » quand c'est l'auteur, y compris quand c'est toi ; \
« écrit par » pour un message qui attend ta réponse ; « répondu par » dans un fil que tu as \
ouvert ; « refusée par » et « approuvée par » pour les reviewers de tes PR ; « confiée à » pour \
celui dont tu attends la review ; « réponse attendue de » pour celui qui te doit un retour ; \
« mergée par » et « fermée par » sur une clôture ; « poussée par » sur une branche. Une ligne ne \
change pas de grammaire selon la personne qu'elle montre.

Aucune ligne ne reste sans visage : une branche, qui n'a pas d'auteur au sens de GitHub, prend \
celui du dernier à avoir poussé, retrouvé dans les PR déjà lues.

Le délai et les pastilles chiffrées prennent la couleur de la pastille de la ligne — rouge pour \
ce qu'il reste à faire, violet pour le suivi des PR clôturées et des fils résolus — et restent \
gris sur une ligne qui \
ne compte rien. Les drapeaux d'état, eux, ne comptent rien et gardent leur gris. Le délai est \
l'information qu'on cherche en premier sur une ligne qui attend ; les pastilles chiffrées disent \
de quoi son compte est fait.

Il y a donc trois sortes de pastilles, et seulement trois. Chiffrée : elle prend la couleur de \
la ligne, et reste grise sur une ligne informative — « 11 » messages sans retour se comptent \
comme les messages qui attendent ta réponse, avec les mêmes glyphes, mais rien n'est attendu de \
toi et le nombre ne va dans aucun badge. État de la PR, sur toute ligne de PR : le glyphe, le \
mot et la couleur que GitHub lui donne, vert `ouverte`, gris `draft`, violet `mergée` ou rouge \
`fermée`, sans nombre, parce qu'il dit où en est la PR et non ce qu'il reste à faire. `prête`, \
en vert, remplace `ouverte` quand tu peux la merger : review du code owner rendue, contrôles \
obligatoires passés, sans conflit ni refus — une review que tu peux contourner, comme celle du \
front, n'est pas attendue. Drapeau \
d'état : gris, sans nombre.

Le bouclier jaune, lui, n'est pas une pastille : il se dessine sur la troisième ligne, devant le nom \
de la branche, parce qu'une review obligatoire protège la branche visée et non la PR. Il marque \
toute PR, ouverte ou clôturée, soumise à la review d'un code owner : une règle de la branche \
visée l'exige (`requireCodeOwnerReview`), et la PR touche un fichier que CODEOWNERS attribue. \
Plein tant qu'un fichier possédé n'a l'approbation d'aucun de ses propriétaires, vide et coché \
une fois que chacun l'a. GitHub ne le dit pas lui-même — ses demandes `asCodeOwner` disparaissent \
dès qu'un avis est rendu, et `reviewDecision` reste vide sans protection de branche classique : \
l'app rejoue CODEOWNERS sur les fichiers modifiés, une fois par commit.

L'étiquette rouge `conflit` marque un `mergeable: CONFLICTING`. Le survol détaille le compte.

Clic : ouvrir au bon endroit. **⌥** : masquer jusqu'à la prochaine activité, en local. **⌘** : \
copier le lien. Le point ● marque ce qui est arrivé depuis la dernière ouverture.

## Voir en tant que

Les membres de l'org, les plus actifs en tête. Le token ne change pas, seules les recherches \
changent. Les mentions deviennent indisponibles. Tu ne vois que ce que ton token voit. Les \
éléments masqués sont mémorisés par identité.

## Réglages

À gauche. Chaque champ est écrit dans `{config}`, relu à chaud : l'enregistrement suffit, sans \
redémarrage. Le fichier se complète seul quand une option apparaît.

**Chaque ligne s'enregistre seule.** Tant qu'elle vaut ce qui est sur le disque, elle ne porte \
rien. Modifiée, un bouton paraît au bout de son champ, et la valeur enregistrée se rappelle en \
dessous — c'est ce qu'on s'apprête à remplacer. Enregistrée, un trait vert passe sous le champ et \
une coche reste à sa place, jusqu'à la modification suivante : on voit d'un coup d'œil ce qui est \
en attente et ce qui vient d'être écrit. Le second bouton, à gauche, revient à la valeur \
d'origine, et le bandeau du bas répète en clair ce qui a été écrit.

Rien ne se garde d'une fois sur l'autre : à l'ouverture, la fenêtre montre le fichier, jamais un \
brouillon abandonné. Les raccourcis d'édition — ⌘X, ⌘C, ⌘V, ⌘A, ⌘Z — fonctionnent dans les \
champs : une app d'accessoire n'a pas de menu Édition, donc cette fenêtre les route elle-même, \
sans quoi macOS ne les enverrait nulle part.

## Diagnostic

- `{status}` : ce que la barre affiche, avec la géométrie réelle de l'élément
- `{errors}` : les pannes et leur pile
- une seule instance à la fois. Sans donnée fraîche, l'icône passe en alerte et le pied du menu \
affiche « figé depuis »
- `python -m gittodo --print` en texte, `--as <login>` pour la vue d'un collègue

## La couleur de l'app

GitTodo est **violet**, LinearTodo est **bleu** : deux icônes voisines dans la barre, la même \
mise en page et le même vocabulaire dans les menus, il faut bien un signe pour savoir laquelle \
parle. Cette couleur ne dit rien de l'état, seulement *qui* affiche.

On la trouve à trois endroits : l'anneau du prochain cycle et le compteur animé qui le \
remplace, les titres de section — icône et texte — et les titres de cette fenêtre. Le suivi des \
PR clôturées et des fils résolus, lui, ne porte pas l'identité mais le violet de GitHub, celui \
d'un merge. Le rouge dit l'urgence, sauf sur une PR fermée sans merge, où il dit la fin de la PR \
comme GitHub le fait ; le vert d'une PR ouverte et le gris d'un draft ne servent qu'à son état, \
comme sur GitHub. Et la section des pannes garde la couleur de son niveau, jaune, orange ou \
rouge : là, l'alerte passe devant l'identité.

## Icône de la barre

Deux comptes, deux coins. La pastille rouge, en haut à droite, est ce qu'il reste à faire sur les \
PR ouvertes. La pastille violette, en bas à gauche, est le suivi de ce que GitHub tient pour \
clos : les messages restés sans réponse sur les PR sorties du périmètre ouvert, les clôtures \
faites par quelqu'un d'autre que toi, et les messages non acquittés des fils résolus. Les \
clôtures, et les fils résolus des PR d'autrui, s'éteignent quand tu ouvres la ligne. Le violet \
est la couleur dont GitHub colore une PR mergée.

Un message sur une PR clôturée suit exactement les mêmes règles qu'une PR ouverte : la date de la \
clôture n'entre pas en jeu, et une demande posée juste avant le merge attend autant qu'une autre. \
Sa PR reste lue même quand elle sort de la fenêtre des clôturées faute d'activité. \
Seuls les acquittements l'éteignent, et ils dépendent de l'endroit : sur un fil de code, répondre \
ou réagir d'un emoji — le résoudre le fait seulement passer dans « Écrit dans des fils résolus » ; \
dans la discussion générale, où il n'y a aucun fil à résoudre, réagir ou répondre **en citant** \
le message — reprendre la parole sans citer n'acquitte rien, parce qu'une liste plate ne dit pas \
à quoi on répond. La clôture, elle, s'éteint au clic et se périme, le message d'un fil résolu \
sur la PR d'autrui s'éteint au clic ; la demande, non, ni le message d'un fil résolu sur ta PR. Une section qui compte n'est jamais écrêtée, et dans \
l'histoire des clôturées, une ligne qui compte encore est rattrapée en fin de section plutôt \
qu'escamotée.

Une note douce de vibraphone sonne quand un compteur, rouge ou violet, gagne un élément. \
L'élément est la PR, pas sa ligne : une PR qui change de section ou passe du rouge au violet — \
mergée, fil résolu — ne sonne pas. Il faut qu'elle compte davantage qu'à la lecture précédente, \
avec une ligne jamais vue : un conflit qui s'efface le temps d'un recalcul chez GitHub puis \
revient à l'identique se tait. Un message, lui, se reconnaît à son adresse : chaque nouveau \
message qui t'attend sonne, même sur une PR déjà comptée, même quand il prend la place d'un \
conflit ou d'une review demandée sans changer le nombre. La première lecture et le passage à une autre identité ne sonnent \
jamais. `sounds` la coupe, aussi depuis le menu **Sons**.

Par défaut, la photo de l'identité observée, une pastille rouge, et un anneau qui se remplit \
dans le sens horaire jusqu'au prochain cycle. L'anneau s'efface pendant une lecture, où le \
compteur animé prend le relais ; il continue de tourner quand une source ne répond plus, \
puisqu'un nouvel essai est justement ce qu'on attend. `show_refresh_ring` l'éteint. `badge_style` accepte aussi \
`count`, `icon_count` et `icon`, plus étroits quand la barre des menus est saturée. \
⌘-glisser l'icône vers la droite la met à l'abri des masquages de macOS.
"""

def _sections(action: bool) -> str:
    lines = []
    for kind in ORDER:
        group = GROUPS[kind]
        if group.is_action is action:
            urgent = " ; urgente, passe l'icône de la barre en alerte" if group.urgent else ""
            lines.append(f"- **{group.label}** : {DESCRIPTIONS[kind.value]}{urgent}")
    return "\n".join(lines)


DESCRIPTIONS = {
    "review_requested": "`user-review-requested:` sur la PR d'un autre, et tu n'as rien posé dessus. Nominatif seulement : une review demandée à une équipe dont tu fais partie n'y entre pas, sauf si tu décoches « Reviews nominatives seules »",
    "review_again": "tu as demandé des changements, l'auteur a poussé depuis",
    "replies_to_check": "on a répondu dans un fil que tu as ouvert : à lire, puis à résoudre. \
Résolu sans réaction, le message passe dans « Écrit dans des fils résolus », le temps d'un clic \
sur la PR d'autrui, jusqu'à une réponse ou une réaction sur la tienne ; un 👍 avant de résoudre \
l'acquitte",
    "messages_to_answer": "des messages attendent ta réponse ; la pastille les compte",
    "resolved_threads": "un fil résolu porte un message d'autrui que rien n'acquitte depuis ta \
dernière intervention. Rien ne dit que la résolution l'a suivi : la ligne compte en violet, sans \
retenir les autres lignes de la PR. Sur la PR d'autrui, chaque clic ouvre le plus ancien pas \
encore ouvert et n'éteint que lui. Sur la tienne, seuls une réponse ou une réaction l'éteignent",
    "mention": "on t'a nommé et tu n'as pas encore répondu ; une mention dans un message \
compte comme un message à traiter, cette section porte le reste",
    "changes_requested": "un reviewer a posé `CHANGES_REQUESTED` sur ta PR, et tu ne lui as pas \
redemandé sa review depuis. Redemandée, la PR passe en attente de review : GitHub garde le refus \
jusqu'à son nouvel avis, mais la main est chez lui",
    "conflicts": "ta PR est `CONFLICTING` avec son `baseRefName`",
    "ci_failing": "`statusCheckRollup` du dernier commit de ta PR est rouge",
    "ready_to_merge": "ta PR n'a pas de refus en cours, son dernier commit a passé sa CI et ses \
contrôles obligatoires, aucun message n'attend ta réponse, et GitHub autorise le merge \
(`mergeStateStatus` à `CLEAN` ou `HAS_HOOKS` : review du code owner et absence de conflit \
compris) — ou ne le bloque que sur une review que tu peux contourner, comme l'approbation du \
front (`current_user_can_bypass` du ruleset, relu chaque heure)",
    "merge_blocked": "ta PR est approuvée sans refus en cours, sa CI est verte ou absente, sans \
conflit ni message qui attend ta réponse, mais GitHub bloque son merge et c'est à toi d'agir : un \
contrôle que les règles de la branche visée exigent n'a jamais tourné sur son dernier commit — \
`e2e deployment` sur backend, lancé par `/run-e2e` — ou aucune review n'est plus demandée alors \
qu'il en manque une, celle d'un code owner qui n'a que commenté par exemple",
    "no_reviewer": "ta PR est ouverte, aucun `reviewRequests`, aucune `reviews`, rien qui la bloque",
    "assigned": "`assignee:` toi sur la PR d'un autre",
    "waiting_review": "ta PR est chez ses `reviewRequests`, rien d'ouvert de ton côté",
    "blocked_for_author": "la PR d'un autre est `CONFLICTING` : à lui de rebaser avant ta relecture",
    "waiting_reply": "tu as parlé en dernier, ou tu es intervenu dans la PR",
    "approved_by_me": "tu as posé `APPROVED` : à son auteur de merger",
    "changes_requested_by_me": "tu as posé `CHANGES_REQUESTED`, rien de neuf depuis",
    "draft": "ta PR est en draft, c'est un choix ; un conflit y est signalé sans devenir une action",
    "orphan_branch": "une branche que tu as poussée porte du travail qu'aucune PR ne soumet",
    "branch_to_delete": "PR `MERGED`, PR `CLOSED` sans merge, ou aucun commit en avance sur la cible",
    "recently_closed": "une de tes PR est sortie du périmètre ouvert ; la ligne compte en violet \
tant que tu ne l'as pas ouverte, et jamais si c'est toi qui as clôturé. Passé `closed_count_days` \
jours, ou sortie des lignes affichées par des clôtures plus récentes, elle reste dans l'histoire \
sans plus peser : un compte qu'on ne peut plus atteindre pour l'éteindre resterait allumé à vie",
}


def built_at() -> str:
    """Date du code réellement exécuté, pour repérer un bundle installé resté en arrière.

    Le numéro de version ne bouge pas à chaque modification : une copie périmée afficherait
    la même. La date des sources chargées, elle, la trahit.
    """
    stamps = [source.stat().st_mtime for source in Path(__file__).parent.glob("*.py")]
    return datetime.fromtimestamp(max(stamps)).strftime("%d/%m/%Y à %H:%M") if stamps else "inconnue"


def document(context: dict) -> str:
    from . import VERSION
    from .github import KEYCHAIN_SERVICE, TOKEN_FILE

    identity = context.get("identity") or "inconnu"
    viewer = context.get("viewer") or "inconnu"
    scope = ", ".join(context.get("scope") or []) or "tous les dépôts accessibles"
    return TEXT.format(
        identity=f"@{identity}" + (f", observé avec le token de @{viewer}" if identity != viewer else ""),
        token=context.get("token") or "aucun token trouvé",
        scope=scope,
        config=CONFIG_PATH,
        state=STATE_PATH,
        status=STATE_PATH.with_name("status.json"),
        errors=STATE_PATH.with_name("errors.log"),
        token_file=TOKEN_FILE,
        service=KEYCHAIN_SERVICE,
        version=VERSION,
        built=built_at(),
        actions=_sections(True),
        waiting=_sections(False),
    )


BULLET = "•   "
_INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")


def _style(before: float = 0.0, indent: float = 0.0) -> NSMutableParagraphStyle:
    style = NSMutableParagraphStyle.alloc().init()
    style.setParagraphSpacingBefore_(before)
    style.setParagraphSpacing_(2.0)
    style.setLineSpacing_(2.0)
    if indent:
        style.setHeadIndent_(indent)
    return style


def _inline(line: str, size: float, weight: float, colour, style) -> NSMutableAttributedString:
    """Rend une ligne en gérant **gras** et `code`, le reste étant du texte courant."""
    out = NSMutableAttributedString.alloc().init()
    for piece in _INLINE.split(line):
        if not piece:
            continue
        font = NSFont.systemFontOfSize_weight_(size, weight)
        shade = colour
        if piece.startswith("**") and piece.endswith("**"):
            piece, font = piece[2:-2], NSFont.systemFontOfSize_weight_(size, NSFontWeightSemibold)
        elif piece.startswith("`") and piece.endswith("`"):
            piece = piece[1:-1]
            font = NSFont.monospacedSystemFontOfSize_weight_(size - 1.0, NSFontWeightRegular)
            shade = NSColor.secondaryLabelColor()
        out.appendAttributedString_(
            NSAttributedString.alloc().initWithString_attributes_(
                piece,
                {
                    NSFontAttributeName: font,
                    NSForegroundColorAttributeName: shade,
                    NSParagraphStyleAttributeName: style,
                },
            )
        )
    return out


def _identity():
    """Couleur de l'app, pour que la fenêtre se reconnaisse avant même d'être lue."""
    return getattr(NSColor, IDENTITY_TINT)()


def render(document_text: str) -> NSMutableAttributedString:
    body = NSMutableAttributedString.alloc().init()
    for raw in document_text.strip("\n").split("\n"):
        line = raw.rstrip()
        if not line:
            continue
        if line.startswith("# "):
            piece = _inline(line[2:], 22.0, NSFontWeightSemibold, _identity(), _style(2.0))
        elif line.startswith("## "):
            piece = _inline(line[3:], 15.0, NSFontWeightSemibold, _identity(), _style(22.0))
        elif line.startswith("### "):
            piece = _inline(line[4:], 12.5, NSFontWeightSemibold, NSColor.labelColor(), _style(14.0))
        elif line.startswith("- "):
            piece = _inline(BULLET + line[2:], 12.0, NSFontWeightRegular, NSColor.labelColor(), _style(3.0, 20.0))
        else:
            piece = _inline(line, 12.0, NSFontWeightRegular, NSColor.labelColor(), _style(8.0))
        body.appendAttributedString_(piece)
        body.appendAttributedString_(NSAttributedString.alloc().initWithString_("\n"))
    return body


class Panel(NSObject):
    """Fenêtre unique : le mode d'emploi à droite, les réglages modifiables à gauche.

    Les deux traitaient du même sujet dans deux endroits séparés, dont un fichier JSON à
    éditer à la main. Chaque ligne s'enregistre pour elle-même, au bout de son champ : rien
    n'attend un bouton lointain, et ce qui est écrit se voit là où on vient de le taper.
    """

    def initWithContext_(self, context):
        self = objc.super(Panel, self).init()
        if self is None:
            return None
        self.status = None
        self.form = settings.SettingsForm.alloc().initWithConfig_origin_onMessage_(
            Config.load(), context.get("token") or "", self.tell
        )
        self.form.apply_key = context.get("apply_token")
        self.window = self._window(context)
        return self

    @objc.python_method
    def refresh(self, context: dict) -> None:
        """Reprend le disque et le contexte à chaque ouverture.

        Une fenêtre gardée en mémoire montrerait sinon l'état de la dernière fois : les valeurs
        d'alors, et un brouillon jamais enregistré. On veut l'inverse — ce qui est enregistré,
        et rien d'autre.
        """
        self.form.apply_key = context.get("apply_token") or self.form.apply_key
        self.form.origin = context.get("token") or self.form.origin
        if self.form.secret is not None:
            self.form.secret.setPlaceholderString_(self.form.origin or "aucun token trouvé")
        self.form.reload()
        self.tell("")

    @objc.python_method
    def tell(self, message: str, trouble: bool = False) -> None:
        """Écrit dans le bandeau ce que la dernière action a produit."""
        if self.status is None:
            return
        self.status.setStringValue_(message)
        self.status.setTextColor_(NSColor.systemRedColor() if trouble else _identity())

    def windowWillClose_(self, notification):
        # Ce qui n'a pas été enregistré est perdu, et c'est voulu : à la réouverture, la fenêtre
        # doit montrer ce qui est sur le disque, pas un brouillon d'il y a trois jours.
        _ALIVE.pop("panel", None)

    @objc.python_method
    def _window(self, context: dict):
        frame = NSMakeRect(0, 0, FORM_WIDTH + DOC_WIDTH, 760)
        window = settings.EditableWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame,
            NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable,
            NSBackingStoreBuffered,
            False,
        )
        window.setTitle_("GitTodo, mode d'emploi et réglages")
        window.setReleasedWhenClosed_(False)
        window.setMinSize_(NSMakeSize(FORM_WIDTH + 320, 420))
        window.setDelegate_(self)

        content = NSView.alloc().initWithFrame_(frame)
        width, height = frame.size.width, frame.size.height
        bar = NSView.alloc().initWithFrame_(NSMakeRect(0, height - BAR_HEIGHT, width, BAR_HEIGHT))
        bar.setAutoresizingMask_(NSViewWidthSizable | NSViewMinYMargin)
        where = settings._label(
            str(CONFIG_PATH),
            NSMakeRect(BAR_INSET, 9.0, width - 2 * BAR_INSET - 40.0, 16.0),
            10.0,
            NSFontWeightRegular,
            NSColor.tertiaryLabelColor(),
        )
        where.setFont_(NSFont.monospacedSystemFontOfSize_weight_(9.5, NSFontWeightRegular))
        where.setFrame_(NSMakeRect(BAR_INSET, 9.0, 300.0, 16.0))
        # Largeur figée : sans cela le chemin s'étire avec la fenêtre et passe sous le message.
        where.setAutoresizingMask_(0)
        bar.addSubview_(where)
        self.status = settings._label(
            "",
            NSMakeRect(BAR_INSET + 310.0, 9.0, width - BAR_INSET * 2 - 310.0, 16.0),
            10.5,
            NSFontWeightSemibold,
            _identity(),
        )
        bar.addSubview_(self.status)
        content.addSubview_(bar)
        content.addSubview_(
            _rule(NSMakeRect(0, height - BAR_HEIGHT, width, 1.0), NSViewWidthSizable | NSViewMinYMargin)
        )

        body_height = height - BAR_HEIGHT
        left = _scroller(NSMakeRect(0, 0, FORM_WIDTH, body_height))
        left.setAutoresizingMask_(NSViewHeightSizable | NSViewMaxXMargin)
        left.setDocumentView_(self.form.build(FORM_WIDTH - 15.0))
        content.addSubview_(left)

        doc = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, width - FORM_WIDTH, body_height))
        doc.setEditable_(False)
        doc.setSelectable_(True)
        doc.setDrawsBackground_(False)
        doc.setTextContainerInset_(NSMakeSize(22.0, 22.0))
        doc.setHorizontallyResizable_(False)
        doc.setAutoresizingMask_(NSViewWidthSizable)
        doc.textContainer().setWidthTracksTextView_(True)
        doc.textStorage().setAttributedString_(render(document(context)))
        right = _scroller(NSMakeRect(FORM_WIDTH, 0, width - FORM_WIDTH, body_height))
        right.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
        right.setDocumentView_(doc)
        content.addSubview_(right)
        content.addSubview_(
            _rule(NSMakeRect(FORM_WIDTH - 1, 0, 1.0, body_height), NSViewHeightSizable | NSViewMaxXMargin)
        )

        window.setContentView_(content)
        window.center()
        return window


def _rule(box, mask):
    """Filet de séparation : sans lui, les deux volets et le bandeau flottent sans limite."""
    line = NSBox.alloc().initWithFrame_(box)
    line.setBoxType_(NSBoxSeparator)
    line.setAutoresizingMask_(mask)
    return line


def _scroller(box):
    scroll = NSScrollView.alloc().initWithFrame_(box)
    scroll.setHasVerticalScroller_(True)
    scroll.setAutohidesScrollers_(True)
    scroll.setDrawsBackground_(False)
    return scroll


# Le contrôleur doit survivre à l'appel : sans cette référence, il serait ramassé et les
# boutons n'auraient plus de cible.
_ALIVE: dict = {}


def panel(context: dict):
    """Fenêtre du mode d'emploi et des réglages, créée à la demande, relue à chaque ouverture."""
    live = _ALIVE.get("panel")
    if live is None:
        live = Panel.alloc().initWithContext_(context)
        _ALIVE["panel"] = live
    else:
        live.refresh(context)
    return live
