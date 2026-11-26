"""Règles de déduction : à partir de l'état des PR, ce qui me concerne et ce que je dois faire.

Deux axes. « Ça me concerne » : toutes les PR ouvertes où j'ai un rôle (auteur, reviewer
sollicité, ou simplement déjà intervenu). « J'ai une action » : ce qui attend un geste de ma
part — le reste est affiché en informatif, sous les actions, et ne compte pas dans le badge.

Ce qui ne me concerne plus est hors périmètre par construction : toutes les recherches sont
`is:open`, donc les PR mergées, fermées ou archivées ne remontent jamais. Le brouillon de
quelqu'un d'autre est écarté de la même façon, quoi qu'il contienne.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from .config import Config
from .formatting import segments, short_repo, since
from .models import GROUPS, ORDER, Closure, Comment, Item, Kind, PullRequest, parse_ts

CI_BROKEN = {"FAILURE", "ERROR"}
CI_OK = {"SUCCESS", None}
MERGE_READY = {"CLEAN", "HAS_HOOKS"}
# Règles qui ne bloquent pas un merge de PR : les contrôles obligatoires, eux, se lisent sur
# le dernier commit, où ils sont exigés qu'on puisse les contourner ou non.
HARMLESS_RULES = {"DELETION", "NON_FAST_FORWARD", "CREATION", "REQUIRED_STATUS_CHECKS"}
OWNERS_AWAITED, OWNERS_DONE = "attendue", "rendue"
MAX_CHIPS = 5
# Les quatre états d'une PR, dans le glyphe, le mot et la couleur que GitHub leur donne : le vert
# de l'ouverture, le gris du draft, le violet du merge, le rouge de la fermeture sans merge.
PR_STATUS = {
    "OPEN": ("arrow.triangle.pull", "ouverte", "githubOpenColor"),
    "READY": ("checkmark.circle", "prête", "githubOpenColor"),
    "DRAFT": ("pencil.line", "draft", "githubDraftColor"),
    "MERGED": ("arrow.triangle.merge", "mergée", "githubMergedColor"),
    "CLOSED": ("xmark.circle", "fermée", "githubClosedColor"),
}


def _status(pr: PullRequest) -> tuple[str, str, str]:
    if pr.state == "OPEN" and pr.is_draft:
        return PR_STATUS["DRAFT"]
    return PR_STATUS["READY" if _ready(pr) else pr.state]


def _ready(pr: PullRequest) -> bool:
    """Prête à merger : sans refus en cours, GitHub autorise le merge, ou ne le bloque que sur
    une review que je peux contourner.

    Le verdict de GitHub tient toutes les règles de la branche visée — review du code owner,
    contrôles obligatoires, conflits. Pendant un recalcul, c'est le verdict d'avant le dernier
    push qui est retenu : ce que montre le dernier commit lui-même, CI et contrôles obligatoires,
    passe donc devant. Un contrôle obligatoire est de la CI : il reste exigé, contournable ou non.
    """
    if pr.state != "OPEN" or pr.is_draft or pr.ci_state not in CI_OK or pr.missing_checks:
        return False
    if "CHANGES_REQUESTED" in pr.verdicts().values():
        return False
    return pr.merge_state in MERGE_READY or (
        pr.merge_state == "BLOCKED" and pr.mergeable == "MERGEABLE" and _review_bypassed(pr)
    )


def _review_bypassed(pr: PullRequest) -> bool:
    """GitHub ne bloque que sur une review que je peux contourner : toute autre règle est tenue.

    C'est le cas du front, où un ruleset exige une approbation que les devs peuvent contourner
    au merge. Une règle qu'on ne sait pas évaluer — review de code owner, fils à résoudre, type
    inconnu, protection classique — laisse le verdict à GitHub.
    """
    approvals = sum(1 for state in pr.verdicts().values() if state == "APPROVED")
    owners = _code_owners(pr) == OWNERS_DONE or (pr.owner_groups is not None and not _code_owners(pr))
    return any(rule.bypass and rule.kind == "PULL_REQUEST" for rule in pr.rules) and all(
        rule.bypass
        or rule.kind in HARMLESS_RULES
        or (
            rule.kind == "PULL_REQUEST" and approvals >= rule.approvals
            and (owners or not rule.code_owner) and not rule.unchecked
        )
        for rule in pr.rules
    )


def _code_owners(pr: PullRequest) -> str:
    """Où en est la review de code owner : rien quand aucune règle de la branche visée ne l'exige
    ou que la PR ne touche aucun fichier possédé, attendue tant qu'un fichier possédé n'a
    l'approbation d'aucun de ses propriétaires, rendue ensuite — PR ouverte ou clôturée.

    Faute d'avoir pu rejouer CODEOWNERS, les demandes `asCodeOwner` de GitHub tranchent.
    """
    if not any(rule.code_owner for rule in pr.rules):
        return ""
    if pr.owner_groups is None:
        return OWNERS_AWAITED if pr.code_owners and pr.state == "OPEN" else ""
    if not pr.owner_groups:
        return ""
    approved = {who for who, state in pr.verdicts().items() if state == "APPROVED"}
    return OWNERS_DONE if all(approved.intersection(group) for group in pr.owner_groups) else OWNERS_AWAITED


def _blocker(pr: PullRequest) -> str:
    """Ce qui bloque encore le merge d'une PR approuvée et verte, quand personne n'est sollicité.

    Un contrôle obligatoire jamais lancé se nomme. Sans demande de review en cours, un `BLOCKED`
    tient à une review que GitHub ne compte pas, celle d'un code owner qui n'a que commenté par
    exemple : la redemander est à moi. Une demande encore posée, elle, attend son reviewer.
    """
    if pr.missing_checks:
        return f"GitHub attend encore {', '.join(pr.missing_checks)}, jamais passé sur le dernier commit"
    if pr.merge_state == "BLOCKED" and not pr.reviewers:
        return "GitHub bloque encore le merge sans review demandée : il manque sans doute celle d'un code owner"
    return ""


def _humans(comments: tuple[Comment, ...], ignored: set[str]) -> list[Comment]:
    return [c for c in comments if not c.is_bot and c.author.lower() not in ignored]


CODE = re.compile(r"```.*?```|`[^`]*`", re.S)


COMMAND = re.compile(r"^/[a-z0-9][\w-]*(\s.*)?$", re.I)


def _is_command(body: str) -> bool:
    """Commentaire qui n'est qu'une commande adressée à un bot, `/run-e2e` par exemple.

    Ce n'est pas une prise de parole : le compter comme telle ferait passer pour traité tout
    ce qui précède, alors que personne n'a répondu à personne.
    """
    lines = [line.strip() for line in (body or "").splitlines() if line.strip()]
    return bool(lines) and all(COMMAND.match(line) for line in lines)


def _names(text: str, me: str) -> bool:
    """`@moi` dans un texte, sans attraper un login plus long qui commence pareil.

    Le code est retiré d'abord, parce que GitHub n'y crée pas de mention. Les citations, si :
    répondre en citant notifie de nouveau la personne citée, donc c'est bien une sollicitation.
    """
    plain = CODE.sub(" ", text or "")
    # Bornes des deux côtés : ni `@moi-bot` (login plus long), ni `contact@moi.fr` (adresse).
    return re.search(rf"(?<![\w@])@{re.escape(me)}(?![\w-])", plain, re.IGNORECASE) is not None


def _all_comments(pr: PullRequest) -> tuple[Comment, ...]:
    """Tous les messages de la PR, fils résolus compris : un fil résolu est un point traité."""
    return tuple(c for thread in pr.threads for c in thread.comments) + pr.comments


def _named_out_of_sight(pr: PullRequest, me: str, cfg: Config) -> bool:
    """On me nomme dans cette PR, mais nulle part où l'app puisse le montrer et le suivre.

    Deux cas restent : la description de la PR, et un message trop ancien pour la fenêtre
    récupérée. Dans un message visible, c'est la conversation qui porte la sollicitation, avec
    ses réponses et ses accusés de réception, et un fil résolu est un point déjà traité.

    « Être déjà intervenu » se juge sur les recherches GitHub plutôt que sur les messages
    chargés : elles voient toute la PR, la fenêtre non.
    """
    if not cfg.include_mentions or "mentioned" not in pr.sources:
        return False
    if pr.sources.intersection({"commented", "reviewed"}) or pr.my_last_review(me):
        return False
    everything = _all_comments(pr)
    # Bots compris : un robot qui me nomme rend la mention visible, donc suivie ailleurs.
    return not any(c.author == me or _names(c.body, me) for c in everything)


QUOTE = re.compile(r"^\s*(?:>\s*)+(.*)$")
# Les empreintes sont tronquées : au-delà, une ligne recopiée puis reformatée cesserait de
# correspondre à elle-même.
GIST_MAX = 60


def _gist(line: str) -> str:
    """Empreinte d'une ligne, espaces et casse normalisés."""
    return " ".join((line or "").split()).lower()[:GIST_MAX]


def _quoted(body: str) -> list[set[str]]:
    """Empreintes des lignes citées dans un message, chevrons retirés, bloc par bloc.

    Un bloc, ce sont des lignes citées qui se suivent : c'est ce que GitHub écrit à chaque
    « Quote reply ». Une réponse qui cite deux messages répond aux deux.
    """
    blocks: list[set[str]] = []
    current: set[str] | None = None
    for line in (body or "").splitlines():
        if found := QUOTE.match(line):
            if current is None:
                current = set()
                blocks.append(current)
            if gist := _gist(found.group(1)):
                current.add(gist)
        else:
            current = None
    return [block for block in blocks if block]


def _quoted_target(quotes: set[str], earlier: list[tuple[int, Comment]]) -> int | None:
    """Position du message que cette citation désigne, ou rien si elle en désigne plusieurs.

    On garde les candidats qui partagent le plus de lignes avec la citation : une réponse citée
    recopie tout le message, donc le bon candidat se détache presque toujours. Une seule
    correspondance suffit, même sur une ligne courte : c'est l'unicité qui identifie, pas la
    longueur. À égalité, on ne tranche pas et les messages concernés restent en attente, plutôt
    que d'acquitter le mauvais.
    """
    scores: dict[int, int] = {}
    for position, comment in earlier:
        lines = {_gist(line) for line in comment.body.splitlines()}
        if shared := len(lines & quotes):
            scores[position] = shared
    if not scores:
        return None
    best = max(scores.values())
    winners = [position for position, shared in scores.items() if shared == best]
    return winners[0] if len(winners) == 1 else None


def _unanswered(humans: list[Comment], me: str, acks: set[str], only_named: bool = False) -> list[Comment]:
    """Messages des autres qu'aucun de mes messages postérieurs ne cite.

    La discussion générale d'une PR est une liste plate, pas un fil : y reprendre la parole ne
    répond à rien en particulier, et la règle « depuis ma dernière intervention » laissait
    tomber tout ce qui précédait. La citation à chevrons, que GitHub écrit quand on répond
    vraiment à un message, est le seul signal explicite disponible. Une réaction reste
    l'autre façon d'acter un point.
    """
    answered: set[int] = set()
    for index, comment in enumerate(humans):
        if comment.author != me:
            continue
        earlier = [(position, c) for position, c in enumerate(humans[:index]) if c.author != me]
        for quotes in _quoted(comment.body):
            if (target := _quoted_target(quotes, earlier)) is not None:
                answered.add(target)
    return [
        comment
        for position, comment in enumerate(humans)
        if comment.author != me
        and position not in answered
        and not acks.intersection(comment.my_reactions)
        and (not only_named or _names(comment.body, me))
    ]


def _pending(humans: list[Comment], me: str, acks: set[str], from_mention: bool = False) -> list[Comment]:
    """Messages des autres depuis ma dernière intervention, réponse ou accusé de réception.

    Un 👍 posé sur un message vaut réponse : le point est acté, il n'y a plus à y revenir. Comme
    une réponse, il acquitte tout ce qui le précède dans le fil : on réagit au dernier message
    d'une salve, pas à chacun.
    Quand je n'entre dans la conversation que parce qu'on m'y nomme, elle ne me concerne qu'à
    partir de la mention : ce qui la précède ne m'attendait pas.
    """
    marks = [index for index, c in enumerate(humans) if c.author == me or acks.intersection(c.my_reactions)]
    after = humans[marks[-1] + 1 :] if marks else humans
    if from_mention:
        # Je n'ai jamais parlé dans le fil : seuls les messages qui me nomment m'attendent.
        # Compter tout ce qui suit gonflerait le badge d'un échange qui se poursuit sans moi.
        after = [c for c in after if _names(c.body, me)]
    return after


ON_CODE = "bubble.left.and.bubble.right"
IN_DISCUSSION = "text.bubble"


def _flags(pr: PullRequest) -> tuple[tuple[str, str], ...]:
    """Drapeaux d'état de la PR, sans nombre : ils ne comptent pas de notification."""
    verdicts = set(pr.verdicts().values())
    flags: list[tuple[str, str]] = []
    if pr.mergeable == "CONFLICTING":
        flags.append(("arrow.triangle.branch", ""))
    if pr.ci_state in CI_BROKEN:
        flags.append(("xmark.octagon", ""))
    elif pr.ci_state == "PENDING":
        flags.append(("clock", ""))
    if "CHANGES_REQUESTED" in verdicts:
        flags.append(("arrow.uturn.left", ""))
    if "APPROVED" in verdicts:
        flags.append(("checkmark.seal", ""))
    return tuple(flags)


def _item(
    pr: PullRequest, kind: Kind, key: str, at: datetime, url: str = "", counted: tuple = (),
    note: str = "", by: str = "", **extra
) -> Item:
    """Une ligne : titre de la PR en haut, métadonnées uniformes en dessous.

    Métadonnées toujours identiques — dépôt simplifié, la personne dont on voit le visage,
    délai depuis la dernière action — pour que l'œil trouve la même information à la même
    place partout.

    `by` nomme ce visage et dit ce qu'il a fait, toujours sous la même forme : un participe
    passé, puis la personne. « créée par @alice », « écrit par @bob », « refusée par @carol ».
    Sans lui, une photo de reviewer sur une ligne titrée d'une PR d'autrui ne se rattache à
    rien. À défaut, c'est l'auteur de la PR, qui est le visage par défaut — et il est nommé
    comme les autres, même quand c'est soi : une ligne ne change pas de grammaire selon la
    personne qu'elle montre.

    `counted` porte les pastilles chiffrées, celles qui décomposent la pastille rouge. Le
    poids en est déduit, ce qui garantit par construction que les nombres de la ligne
    s'additionnent jusqu'au badge. Sur une ligne informative, qui ne pèse rien par définition,
    ces nombres restent affichés mais en gris : ils disent combien, pas quoi faire. Une action sans décomposition compte pour elle-même,
    avec l'icône de sa catégorie. L'état de la PR — ouverte, draft, mergée ou fermée — vient
    juste après les nombres parce qu'il vaut pour toute la ligne. Les drapeaux d'état viennent
    après, sans nombre.
    """
    conflict = pr.mergeable == "CONFLICTING"
    # Une ligne compte si elle est actionnable, ou si elle relève du suivi des PR clôturées :
    # celle-là porte son propre badge, le violet.
    compte = GROUPS[kind].is_action or bool(extra.get("closed"))
    if compte and not counted:
        counted = ((GROUPS[kind].symbol, 1),)
    numbered = tuple((symbol, str(number)) for symbol, number in counted if number)
    taken = {symbol for symbol, _ in numbered}
    # L'étiquette « conflit » dit déjà tout : pas de drapeau ⑄ en plus.
    if conflict:
        taken.add("arrow.triangle.branch")
    flags = tuple(flag for flag in _flags(pr) if flag[0] not in taken)
    status = (_status(pr),)
    return Item(
        id=f"{kind.value}:{key}",
        kind=kind,
        title=pr.title,
        detail=segments(
            ("key", short_repo(pr.slug)),
            ("who", by or f"créée par @{pr.author}"),
            ("delay", since(at)),
            ("note", note),
        ),
        url=url or pr.url,
        at=at,
        fingerprint=f"{key}:{at.isoformat()}",
        repo=pr.repo,
        weight=sum(number for _, number in counted) if compte else 0,
        chips=(numbered + status + flags)[: MAX_CHIPS + len(status)],
        route=f"{pr.head} → {pr.base}" if pr.head and pr.base else "",
        guarded=_code_owners(pr),
        tag="conflit" if conflict else "",
        **extra,
    )


def _messages(pr: PullRequest, me: str, ignored: set[str], acks: set[str]) -> list[Item]:
    """Les messages de la PR, regroupés en une ligne par PR.

    Un commentaire de code et un commentaire général sont la même chose : un message. Il
    attend soit ma réponse, soit ma vérification quand c'est une réponse à ce que j'ai
    ouvert. Le troisième cas, j'ai parlé en dernier, est du suivi, pas une action.

    Une PR clôturée suit exactement les mêmes règles qu'une PR ouverte : une demande y attend
    toujours quelque chose de moi, et le merge ne l'annule pas. Seuls les acquittements
    l'éteignent, et ils ne sont pas les mêmes des deux côtés : sur un fil de code, répondre ou
    réagir ; dans la discussion générale, où il n'y a aucun fil à résoudre, réagir ou répondre
    en citant — reprendre la parole sans citer n'acquitte rien.

    Résoudre un fil le sort du rouge sans rien acquitter : GitHub ne date pas la résolution, et
    un message écrit après ma dernière intervention peut l'avoir suivie. Il compte en violet,
    puisque GitHub replie le fil et que rien d'autre ne le montrerait. Sur la PR d'autrui,
    l'ouvrir suffit : l'auteur qui répond et résout a clos le point. Sur la mienne, il peut
    s'agir de quelque chose à traiter : seuls une réponse ou une réaction l'éteignent.
    """
    mine = pr.author == me

    def speech(comments: tuple[Comment, ...]) -> list[Comment]:
        """Les messages humains, mes commandes de bot exclues : elles ne répondent à rien."""
        return [c for c in _humans(comments, ignored) if not (c.author == me and _is_command(c.body))]

    to_answer: list[tuple[Comment, bool]] = []
    to_check: list[tuple[Comment, bool]] = []
    to_read: list[tuple[Comment, bool]] = []
    awaited: dict[str, Comment] = {}
    # Mes messages restés sans retour, un par conversation, avec leur nature : de quoi les
    # compter comme on compte ceux qui m'attendent.
    unanswered_mine: list[tuple[Comment, bool]] = []

    def collect(humans: list[Comment], opener: str, on_code: bool = True, resolved: bool = False) -> None:
        last = humans[-1]
        speakers = {c.author for c in humans}
        # Me nommer me met dans la conversation : une question posée à moi attend une réponse
        # de moi, que je sois reviewer, simple spectateur, ou rien du tout.
        silent = me not in speakers and not mine
        if silent and not any(_names(c.body, me) for c in humans):
            return
        # Un fil de code est une conversation : y répondre répond au fil. La discussion générale
        # est une liste plate, où seule une citation dit à quoi on répond.
        pending = (
            _pending(humans, me, acks, silent) if on_code else _unanswered(humans, me, acks, silent)
        )
        if pending and resolved:
            to_read.extend((comment, on_code) for comment in pending)
        elif pending:
            # Le fil que j'ai ouvert est à moi de le clore : je lis la réponse puis je résous.
            (to_check if opener == me else to_answer).extend((comment, on_code) for comment in pending)
        elif last.author == me and not resolved:
            # On attend l'autre partie : l'auteur sur la PR d'autrui, le reviewer sur la mienne.
            # Tous ceux dont on attend une réponse, pas seulement le premier : la ligne montre
            # leurs visages, et l'infobulle les nomme.
            unanswered_mine.append((last, on_code))
            # Personne d'autre n'a parlé : sur la PR d'autrui c'est son auteur qu'on attend,
            # sur la mienne les reviewers sollicités — sans quoi ma question posée à un
            # reviewer muet ne serait suivie nulle part.
            others = sorted(speakers - {me}) or (
                [pr.author] if not mine else [r.lstrip("@") for r in pr.reviewers]
            )
            for other in others:
                awaited.setdefault(other, last)

    for thread in pr.threads:
        if humans := speech(thread.comments):
            collect(humans, thread.opener or humans[0].author, resolved=thread.resolved)
    if humans := speech(pr.comments):
        collect(humans, humans[0].author, on_code=False)

    items: list[Item] = []

    def add(kind: Kind, batch: list[tuple[Comment, bool]], verb: str, by: str, key: str = pr.id, **extra) -> None:
        if not batch:
            return
        comments = [comment for comment, _ in batch]
        oldest = min(comments, key=lambda comment: comment.created_at)
        # Une tête par personne concernée, dans l'ordre où elles ont pris la parole.
        speaking: dict[str, str] = {}
        for comment in sorted(comments, key=lambda comment: comment.created_at):
            speaking.setdefault(comment.author, comment.avatar)
        latest = max(comment.created_at for comment in comments)
        on_code = sum(1 for _, code in batch if code)
        general = len(batch) - on_code
        parts = [f"{on_code} sur le code"] if on_code else []
        if general:
            parts.append(f"{general} en discussion générale")
        who = ", ".join("@" + name for name in sorted({c.author for c in comments}))
        items.append(
            _item(
                pr, kind, key, latest, oldest.url,
                counted=((ON_CODE, on_code), (IN_DISCUSSION, general)),
                by=f"{by} {who}",
                avatar=oldest.avatar,
                faces=tuple(face for face in speaking.values() if face),
                hint=extra.pop("hint", f"{len(batch)} message(s) de {who} {verb} : {', '.join(parts)}"),
                messages=tuple(comment.url for comment in sorted(comments, key=lambda comment: comment.created_at)),
                **extra,
            )
        )

    add(Kind.MESSAGES_TO_ANSWER, to_answer, "en attente de ta réponse", "écrit par")
    add(Kind.REPLIES_TO_CHECK, to_check, "dans des fils que tu as ouverts, à vérifier puis résoudre", "répondu par")
    if awaited and not items:
        who, last = min(awaited.items(), key=lambda pair: pair[1].created_at)
        noms = ", ".join("@" + name for name in sorted(awaited))
        on_code = sum(1 for _, code in unanswered_mine if code)
        items.append(
            _item(
                pr, Kind.WAITING_REPLY, pr.id, last.created_at, last.url,
                # Les mêmes glyphes que les messages qui m'attendent, avec les mêmes nombres :
                # seule la couleur distingue, grise ici puisque rien n'est attendu de moi.
                counted=((ON_CODE, on_code), (IN_DISCUSSION, len(unanswered_mine) - on_code)),
                by=f"réponse attendue de {noms}",
                avatar=pr.portraits.get(who) or pr.avatar,
                faces=tuple(pr.portraits[name] for name in sorted(awaited) if pr.portraits.get(name)),
                hint=f"{len(unanswered_mine)} message(s) de toi sans retour, tu attends {noms}",
            )
        )
    # Sa propre clé : lu, il disparaît, et la ligne qu'il aurait évincée de la PR doit rester.
    who = ", ".join("@" + name for name in sorted({comment.author for comment, _ in to_read}))
    add(
        Kind.RESOLVED_THREADS, to_read, "", "écrit par", key=f"{pr.id}:resolved", closed=True, read_on_open=not mine,
        hint=(
            f"messages de {who} dans des fils résolus de ta PR : une réponse ou une réaction les acquitte"
            if mine
            else f"messages de {who} dans des fils résolus : chaque clic ouvre le plus ancien pas encore ouvert"
        ),
    )
    return items


def _mine_items(pr: PullRequest, me: str, cfg: Config, talk: list[Item]) -> list[Item]:
    """Ma PR : ce qui la bloque, et ce qu'il me reste à faire pour la sortir."""
    pending_talk = any(item.group.is_action for item in talk)
    live = not pr.is_draft or cfg.drafts_are_actionable
    items: list[Item] = []

    def add(
        kind: Kind, hint: str, urgent: bool | None = None, note: str = "",
        who: tuple = (), by: str = "", at: datetime | None = None,
    ) -> None:
        # Le visage suit `who` quand il est renseigné : ce sont eux qu'on voit, c'est donc eux
        # que la ligne doit nommer.
        named = f"{by} " + ", ".join("@" + name for name in who) if who and by else f"créée par @{pr.author}"
        # La photo principale est celle de la première personne nommée : sinon la ligne
        # affiche mon visage en disant « confiée à @alice », et se lit à l'envers.
        seen = next((pr.portraits[name] for name in who if pr.portraits.get(name)), pr.avatar)
        items.append(
            _item(
                pr, kind, pr.id, at or pr.updated_at, avatar=seen, urgent=urgent, hint=hint, note=note,
                by=named,
                faces=tuple(pr.portraits[name] for name in who if pr.portraits.get(name)),
            )
        )

    verdicts = pr.verdicts()
    approved = [who for who, state in verdicts.items() if state == "APPROVED"]
    refused = [who for who, state in verdicts.items() if state == "CHANGES_REQUESTED"]
    # Lui redemander sa review lui rend la main. GitHub retire la demande dès qu'un avis est posé :
    # une demande en cours chez qui a refusé est donc forcément postérieure au refus.
    to_fix = [who for who in refused if who not in pr.reviewers]
    if to_fix:
        add(
            Kind.CHANGES_REQUESTED,
            f"{', '.join('@' + who for who in to_fix)} demande des changements",
            who=tuple(to_fix),
            by="refusée par",
            at=pr.verdict_at(to_fix, "CHANGES_REQUESTED"),
        )
    # Un draft en conflit n'est pas une action : c'est un choix de le laisser en draft. Le
    # conflit est signalé sur sa ligne, dans la section Draft.
    if pr.mergeable == "CONFLICTING" and not pr.is_draft:
        add(Kind.CONFLICTS, f"conflits avec {pr.base or 'la branche cible'}")
    if live and pr.ci_state in CI_BROKEN:
        add(Kind.CI_FAILING, "la CI du dernier commit est rouge")
    # Merger avant d'avoir répondu aux messages n'aurait pas de sens.
    if live and _ready(pr) and not pending_talk:
        add(
            Kind.READY_TO_MERGE,
            (f"approuvée par {', '.join('@' + who for who in approved)}" if approved else "sans approbation")
            + (" : GitHub autorise le merge" if pr.merge_state in MERGE_READY else
               " : la review exigée est contournable, GitHub te laisse merger sans attendre"),
            who=tuple(approved),
            by="approuvée par",
            at=pr.verdict_at(approved, "APPROVED"),
        )
    # Approuvée et verte mais bloquée : sans cette ligne, elle n'apparaîtrait plus que comme
    # « reviewée », alors que le prochain geste est à moi. Un draft, lui, se bloque de lui-même.
    elif (
        not pr.is_draft and approved and not refused and not pending_talk
        and pr.ci_state in CI_OK and pr.mergeable == "MERGEABLE" and (blocker := _blocker(pr))
    ):
        add(
            Kind.MERGE_BLOCKED,
            f"approuvée, CI verte : {blocker}",
            who=tuple(approved),
            by="approuvée par",
            at=pr.verdict_at(approved, "APPROVED"),
        )
    # Solliciter une review n'est pas le prochain geste si la PR est déjà bloquée.
    if live and not pr.reviewers and not pr.reviews and not items:
        add(Kind.NO_REVIEWER, "personne n'a été sollicité et aucune review n'a été posée")
    if items or talk:
        return items  # déjà listée : ne pas la répéter en informatif
    # Rien à faire : la PR me concerne quand même, on la garde sous les yeux.
    if pr.is_draft:
        raisons = ["draft : rien n'est attendu de toi tant qu'il n'est pas ouvert"]
        if pr.mergeable == "CONFLICTING":
            raisons.append(f"mais il est en conflit avec {pr.base}")
        # Sur un draft, GitHub n'a encore rien demandé : c'est nous qui rejouons CODEOWNERS,
        # et le dire ici est utile puisque c'est au moment d'ouvrir la PR que ça compte.
        if pr.code_owners:
            noms = ", ".join("@" + owner.lstrip("@") for owner in pr.code_owners)
            raisons.append(f"et la review de {noms} sera obligatoire à l'ouverture")
        add(Kind.DRAFT, " — ".join(raisons))
    elif pr.reviewers:
        add(
            Kind.WAITING_REVIEW,
            "chez "
            + ", ".join(
                "@" + r.lstrip("@") + (" (obligatoire)" if r in pr.code_owners else "") for r in pr.reviewers
            ),
            who=tuple(r.lstrip("@") for r in pr.reviewers),
            by="confiée à",
        )
    elif pr.reviews:
        add(Kind.WAITING_REVIEW, "reviewée, aucun point ouvert")
    return items


def _others_items(pr: PullRequest, me: str, cfg: Config, talk: list[Item]) -> list[Item]:
    """PR de quelqu'un d'autre : à reviewer, ou déjà tranchée par moi."""
    verdict = pr.verdicts().get(me)
    my_review = pr.my_last_review(me)

    def add(kind: Kind, hint: str, by: str = "") -> Item:
        return _item(pr, kind, pr.id, pr.updated_at, avatar=pr.avatar, hint=hint, by=by)

    if verdict == "CHANGES_REQUESTED":
        pushed_since = bool(my_review and pr.last_commit_at and pr.last_commit_at > my_review.submitted_at)
        if pushed_since:
            return [add(Kind.REVIEW_AGAIN, "tu avais demandé des changements, l'auteur a poussé depuis")]
        return [add(Kind.CHANGES_REQUESTED_BY_ME, "tu as demandé des changements, rien de neuf depuis")]
    if verdict == "APPROVED":
        return [add(Kind.APPROVED_BY_ME, f"tu as approuvé : à @{pr.author} de merger")]
    # Un message en attente porte déjà l'action : ne pas la doubler d'un « à reviewer ».
    if any(item.group.is_action for item in talk):
        return []
    named = _named_out_of_sight(pr, me, cfg)
    if pr.mergeable == "CONFLICTING" and not named:
        # Rien à reviewer tant que l'auteur n'a pas rebasé. Une question posée à moi, elle,
        # n'attend pas le rebase : la mention passe devant.
        return [add(Kind.BLOCKED_FOR_AUTHOR, f"en conflit : à @{pr.author} de rebaser avant que tu reviewes")]
    if "toReview" in pr.sources:
        raison = "obligatoire, tu es code owner" if me in pr.code_owners else "demandée nommément"
        return [add(Kind.REVIEW_REQUESTED, f"review {raison} sur la PR de @{pr.author}")]
    if "assigned" in pr.sources:
        return [add(Kind.ASSIGNED, f"PR de @{pr.author} qui t'est assignée")]
    # Une review demandée ou une assignation dit déjà, et mieux, ce qu'on attend de moi : la
    # mention ne vient qu'après, sinon un « cc @moi » dans la description escamoterait la
    # sollicitation la plus forte.
    if named:
        return [add(Kind.MENTION, f"@{pr.author} t'a nommé dans cette PR")]
    # Ligne de repli seulement si aucune conversation n'est déjà listée pour cette PR.
    if not talk and (my_review or "commented" in pr.sources):
        return [add(Kind.WAITING_REPLY, "tu es déjà intervenu dans cette PR")]
    return []


def _mention_items(notifications: list[dict], known_urls: set[str], me: str) -> list[Item]:
    items: list[Item] = []
    for note in notifications:
        if note.get("reason") not in ("mention", "team_mention"):
            continue
        subject = note.get("subject") or {}
        if subject.get("type") not in ("PullRequest", "Issue"):
            continue
        repo = (note.get("repository") or {}).get("full_name") or ""
        url = _html_url(subject.get("url") or "", repo)
        if not url or url in known_urls:
            continue
        known_urls.add(url)
        extra = note.get("gittodo") or {}
        # Un sujet fermé ou mergé n'attend plus rien de personne, et le draft d'un autre ne me
        # concerne pas : les mêmes règles que pour les PR, que les recherches `is:open`
        # appliquent d'office.
        if (extra.get("state") or "OPEN") != "OPEN":
            continue
        if extra.get("draft") and extra.get("login") != me:
            continue
        # Sujet introuvable alors que le lot a répondu : supprimé, ou hors de portée du token.
        # Rien à y faire, donc rien à afficher. Une résolution en panne, elle, ne marque aucune
        # notification : tout reste alors visible, une mention perdue ne revenant jamais.
        if extra and not extra.get("resolved"):
            continue
        at = parse_ts(note.get("updated_at"))
        number = extra.get("number")
        author = extra.get("login")
        items.append(
            Item(
                id=f"{Kind.MENTION.value}:{note.get('id')}",
                kind=Kind.MENTION,
                title=subject.get("title") or "(sans titre)",
                detail=segments(
                    ("key", short_repo(repo) + (f"#{number}" if number else "")),
                    ("who", f"créée par @{author}" if author else ""),
                    ("delay", since(at)),
                ),
                avatar=extra.get("avatar") or "",
                url=url,
                at=at,
                fingerprint=f"{note.get('id')}:{note.get('updated_at')}",
                repo=repo,
                chips=((GROUPS[Kind.MENTION].symbol, "1"),),
                hint=(
                    f"@{author} t'a nommé dans {short_repo(repo)}"
                    if author
                    else f"tu es mentionné dans {short_repo(repo)}"
                ),
            )
        )
    return items


def branch_items(branches: list, portraits: dict[str, str] | None = None, me: str = "") -> list[Item]:
    """Mes branches sans PR ouverte, réparties selon ce qu'il en reste à faire.

    Soit il y a du travail propre dessus et il attend une PR, soit il n'y a plus rien à en
    tirer — PR mergée, PR abandonnée, ou aucun commit en avance — et elle encombre.

    Une branche n'a pas d'auteur au sens de GitHub, seulement le dernier à avoir poussé : son
    visage vient des PR déjà lues, où il figure presque toujours. À défaut, celui de la
    personne observée, puisque ce sont ses branches.
    """
    portraits = portraits or {}
    items = []
    for branch in branches:
        if branch.resolved:
            continue  # mergée et rien en avance : plus aucune décision à prendre
        kind = Kind.BRANCH_TO_DELETE if branch.obsolete else Kind.ORPHAN_BRANCH
        items.append(
            Item(
                id=f"{kind.value}:{branch.key}",
                kind=kind,
                title=branch.name,
                detail=segments(
                    ("key", short_repo(branch.repo)),
                    ("who", f"poussée par @{branch.author}" if branch.author else f"poussée par @{me}"),
                    ("delay", since(branch.at)),
                    ("note", branch.note),
                ),
                avatar=portraits.get(branch.author or me) or portraits.get(me, ""),
                url=branch.delete_url if branch.obsolete else branch.url,
                at=branch.at,
                fingerprint=f"{branch.key}:{branch.at.isoformat()}",
                repo=branch.repo,
                weight=0,
                chips=(("arrow.triangle.branch", ""),) if branch.status == "DIVERGED" else (),
                route=f"{branch.name} → {branch.base}" if branch.base else "",
                hint=(
                    f"{branch.note} — plus rien à en tirer, la supprimer"
                    if branch.obsolete
                    else f"branche poussée sans PR — {branch.note or 'à ouvrir en PR'}"
                ),
            )
        )
    return items


def _html_url(api_url: str, repo: str) -> str:
    tail = api_url.rsplit("/", 2)[-2:]
    if len(tail) != 2 or not tail[1].isdigit():
        return ""
    kind = "pull" if tail[0] == "pulls" else "issues"
    return f"https://github.com/{repo}/{kind}/{tail[1]}"


def closed_items(closures: list[Closure], me: str, cfg: Config) -> list[Item]:
    """Ce qui reste à faire, et ce qui s'est passé, sur les PR sorties du périmètre ouvert.

    Les messages repassent par `_messages()`, sans que la date de clôture n'entre en jeu : une
    demande posée juste avant un merge attend autant qu'une autre, et c'est précisément celle
    qu'on manque. Une clôture faite par quelqu'un d'autre devient une ligne d'histoire. Ce que
    j'ai clôturé moi-même s'affiche sans compter, puisque je le sais déjà.
    """
    ignored, acks = cfg.ignored(), cfg.acknowledged()
    # L'histoire est bornée par la fenêtre annoncée dans le titre de la section. Un message
    # tardif, lui, ne l'est pas : la recherche `involves:` porte sur la date de mise à jour, et
    # une question posée trois mois après un merge attend toujours une réponse.
    depuis = now() - timedelta(days=max(1, cfg.closed_days))
    compte_depuis = now() - timedelta(days=max(1, cfg.closed_count_days))
    actions: list[Item] = []
    histoire: list[Item] = []

    def pese(closure: Closure) -> bool:
        """Cette clôture entre-t-elle dans la pastille violette, ou n'est-elle que de l'histoire ?

        Trois conditions, et la troisième est mécanique : je sais déjà ce que j'ai clôturé
        moi-même ; passé quelques jours une clôture n'est plus une nouvelle ; et au-delà des
        lignes affichées elle n'est plus cliquable, donc un compte posé là ne pourrait plus
        s'éteindre et resterait allumé à vie.
        """
        return (
            closure.actor != me
            and closure.at >= compte_depuis
            and len(histoire) < max(1, cfg.closed_history_rows)
        )
    for closure in sorted(closures, key=lambda c: c.at, reverse=True):
        pr = closure.pr
        # Le mot vient de la pastille : une seule source, sinon le renommer ici laisserait
        # l'infobulle et les lignes d'action dire l'ancien terme.
        etat = _status(pr)
        par = f"{etat[1]} par @{closure.actor}" if closure.actor else etat[1]
        # « J'ai parlé en dernier » n'est pas une information sur une PR fermée : personne
        # n'y répondra plus.
        demandes = [i for i in _messages(pr, me, ignored, acks) if i.kind is not Kind.WAITING_REPLY]
        for item in demandes:
            actions.append(
                replace(item, closed=True, detail=item.detail + segments(("closure", par)))
            )
        if any(item.kind is not Kind.RESOLVED_THREADS for item in demandes):
            # Une PR ne paraît qu'une fois, dans la section la plus forte : la ligne d'action dit
            # déjà la clôture et son acteur, l'histoire ne ferait que la répéter plus bas. Un
            # message dans un fil résolu, lui, disparaît une fois lu : l'histoire doit lui survivre.
            continue
        if pr.author != me or closure.at < depuis:
            continue  # l'histoire, c'est celle de mes PR, dans la fenêtre annoncée
        histoire.append(
            _item(
                pr,
                Kind.RECENTLY_CLOSED,
                pr.id,
                closure.at,
                # Le visage est celui qui a clôturé : la ligne le nomme et dit son geste. Sans
                # acteur connu, la photo retombe sur l'auteur, et la ligne le dit aussi.
                by=par if closure.actor else f"PR de @{pr.author}",
                avatar=closure.actor_avatar or pr.avatar,
                hint=f"{par} le {closure.at:%d/%m à %H:%M}",
                closed=True,
                counted=((GROUPS[Kind.RECENTLY_CLOSED].symbol, 1 if pese(closure) else 0),),
            )
        )
    # Aucun écrêtage ici : le plafond est un plafond d'affichage, tenu par le menu, qui sait
    # alors dire qu'il en reste. Le compte, lui, porte tout ce qui est arrivé.
    return actions + histoire


def build_items(
    prs: list[PullRequest],
    notifications: list[dict],
    me: str,
    cfg: Config,
    branches: list | None = None,
    closures: list | None = None,
) -> list[Item]:
    ignored = cfg.ignored()
    items: list[Item] = []
    for pr in prs:
        # Le brouillon de quelqu'un d'autre ne me concerne pas, quoi qu'il contienne :
        # tant qu'il n'est pas ouvert à la review, rien n'est attendu de moi.
        if pr.is_draft and pr.author != me:
            continue
        talk = _messages(pr, me, ignored, cfg.acknowledged())
        # Ce qui s'écrit dans un fil résolu se lit sans rien retenir : la PR garde ses lignes.
        live = [item for item in talk if item.kind is not Kind.RESOLVED_THREADS]
        found = _mine_items(pr, me, cfg, live) if pr.author == me else _others_items(pr, me, cfg, live)
        items += talk + found
    if cfg.include_mentions:
        # Toutes les PR chargées, pas seulement celles qui ont produit une action : sinon la
        # boîte des non-lues rentre par la porte de service et ressuscite ce que les règles
        # ont écarté, un draft d'autrui ou un message déjà acquitté d'un 👍.
        covered = {i.url.split("#")[0] for i in items} | {pr.url for pr in prs}
        items += _mention_items(notifications, covered, me)
    if cfg.show_branches and branches:
        # Les visages croisés dans les PR servent aux branches, qui n'en portent aucun.
        portraits: dict[str, str] = {}
        for pr in prs:
            portraits.update(pr.portraits)
        items += branch_items(branches, portraits, me)
    if cfg.show_closed and closures:
        items += closed_items(closures, me, cfg)
    if not cfg.show_waiting:
        items = [i for i in items if i.group.is_action]
    # Deux invariants, un par badge : la somme des pastilles rouges vaut le badge rouge, celle
    # des violettes le badge violet. Une ligne informative ne compte dans aucun des deux, sauf
    # l'histoire des clôtures, qui porte son propre compte jusqu'à ce qu'on l'ouvre.
    items = [
        item if (item.group.is_action or item.closed) else replace(item, weight=0) for item in items
    ]
    rank = {kind: index for index, kind in enumerate(ORDER)}
    items.sort(key=lambda i: (rank[i.kind], -i.at.timestamp()))
    return _dedupe(items)


def _dedupe(items: list[Item]) -> list[Item]:
    """Une seule ligne par sujet, celle de sa catégorie la plus forte.

    La liste arrive triée dans l'ordre des sections, donc la première rencontrée est la plus
    importante. Une PR en conflit dont un message attend ma réponse n'est pas deux choses à
    faire : c'est une PR, et c'est la réponse qu'on attend d'abord. Sans cette règle elle
    compterait deux fois dans le badge, pour un seul geste. Rien n'est perdu au passage :
    l'étiquette « conflit » et les drapeaux d'état sont portés par toutes ses lignes.

    La clé est le sujet, pas la ligne : `id` vaut « catégorie:sujet », et c'est justement la
    catégorie qu'on veut voir varier. Les notifications, les branches et les messages écrits
    dans un fil résolu ont leur propre espace de clés : ces derniers disparaissent une fois
    lus, et la ligne de la PR qu'ils auraient évincée ne doit pas partir avec eux.
    `closed_items()` écarte déjà l'histoire d'une PR clôturée qui porte une demande, pour que
    son plafond de lignes ne compte pas des lignes vouées à disparaître ici.
    """
    seen: set[str] = set()
    unique: list[Item] = []
    for item in items:
        subject = item.id.split(":", 1)[-1]
        if subject in seen:
            continue
        seen.add(subject)
        unique.append(item)
    return unique


def summarize(items: list[Item]) -> tuple[int, bool]:
    """Somme des notifications actionnables sur PR ouvertes, et présence d'une urgence."""
    actions = [i for i in items if i.group.is_action and not i.closed]
    return sum(i.weight for i in actions), any(i.is_urgent for i in actions)


def unread_resolved(item: Item, unread: tuple[str, ...]) -> Item | None:
    """La ligne de fils résolus réduite à ses messages pas encore ouverts, ou rien s'il n'en reste pas.

    La ligne regroupe les fils d'une PR, mais GitHub replie chacun d'eux : un clic n'en montre
    qu'un. Elle pointe donc sur le plus ancien qui reste, et ne compte que ceux-là.
    """
    if not unread:
        return None
    chips = tuple(
        (name, str(len(unread)), *rest) if name == ON_CODE else (name, label, *rest)
        for name, label, *rest in item.chips
    )
    return replace(item, url=unread[0], weight=len(unread), chips=chips)


def summarize_closed(items: list[Item]) -> int:
    """Somme du suivi de ce que GitHub tient pour clos, PR fermées et fils résolus : c'est le badge violet."""
    return sum(i.weight for i in items if i.closed)


def now() -> datetime:
    return datetime.now(timezone.utc)
